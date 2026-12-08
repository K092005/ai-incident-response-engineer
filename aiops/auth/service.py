"""Accounts and server-side sessions.

The browser holds a random 256-bit token in an HttpOnly cookie; the database
stores only its SHA-256, so a leaked database cannot be replayed as cookies.
A session ends at logout (revoked), after SESSION_HOURS (absolute) or after
SESSION_IDLE_MINUTES without requests (idle).
"""
from __future__ import annotations

import hashlib
import re
import secrets
import time
from dataclasses import dataclass

from sqlalchemy import select, update

from aiops import config
from aiops.auth.passwords import DUMMY_HASH, MAX_PASSWORD_LENGTH, hash_password, password_problems, verify_password
from aiops.db.models import AuthSessionRow, UserRow

ROLES = ("viewer", "engineer")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]+$")
TOUCH_EVERY_SEC = 60          # write last_seen_at at most once a minute


def normalize_email(email: str) -> str:
    return email.strip().lower()


def valid_email(email: str) -> bool:
    return len(email) <= 254 and bool(EMAIL_RE.match(email))


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class CurrentUser:
    id: int
    email: str
    display_name: str
    role: str
    csrf_token: str
    session_hash: str

    def public(self) -> dict:
        return {"email": self.email, "display_name": self.display_name, "role": self.role}


# ------------------------------------------------------------------ accounts (CLI)
def create_user(s, email: str, password: str, role: str = "engineer", display_name: str | None = None) -> UserRow:
    email = normalize_email(email)
    if not valid_email(email):
        raise ValueError("not a valid e-mail address")
    if role not in ROLES:
        raise ValueError(f"role must be one of {', '.join(ROLES)}")
    if problems := password_problems(password, email):
        raise ValueError("password " + "; ".join(problems))
    if s.scalar(select(UserRow).where(UserRow.email == email)) is not None:
        raise ValueError(f"an account for {email} already exists")
    user = UserRow(email=email, display_name=(display_name or email.split("@")[0])[:128],
                   password_hash=hash_password(password), role=role, is_active=True, created_at=time.time())
    s.add(user)
    s.flush()
    return user


def get_user(s, email: str) -> UserRow | None:
    return s.scalar(select(UserRow).where(UserRow.email == normalize_email(email)))


def revoke_all_sessions(s, user_id: int) -> int:
    res = s.execute(update(AuthSessionRow).where(AuthSessionRow.user_id == user_id, AuthSessionRow.revoked_at.is_(None))
                    .values(revoked_at=time.time()))
    return res.rowcount or 0


def set_password(s, email: str, password: str) -> None:
    user = get_user(s, email)
    if user is None:
        raise ValueError(f"no account for {email}")
    if problems := password_problems(password, user.email):
        raise ValueError("password " + "; ".join(problems))
    user.password_hash = hash_password(password)
    revoke_all_sessions(s, user.id)          # a password change signs out every device


class PasswordChangeError(ValueError):
    """User-facing reason a self-service password change was refused."""


def change_own_password(s, user_id: int, current: str, new: str, keep_session_hash: str) -> None:
    """A signed-in user changes their own password. The current password must be
    right; every other session of the account is signed out, the one making the
    change stays signed in."""
    user = s.get(UserRow, user_id)
    if user is None or not user.is_active:
        raise PasswordChangeError("This account cannot change its password.")
    if len(current) > MAX_PASSWORD_LENGTH or not verify_password(current, user.password_hash):
        raise PasswordChangeError("Your current password is not correct.")
    if new == current:
        raise PasswordChangeError("The new password must be different from the current one.")
    if problems := password_problems(new, user.email):
        raise PasswordChangeError("The new password " + "; ".join(problems) + ".")
    user.password_hash = hash_password(new)
    s.execute(update(AuthSessionRow).where(AuthSessionRow.user_id == user.id, AuthSessionRow.revoked_at.is_(None),
                                           AuthSessionRow.token_hash != keep_session_hash).values(revoked_at=time.time()))


def set_active(s, email: str, active: bool) -> None:
    user = get_user(s, email)
    if user is None:
        raise ValueError(f"no account for {email}")
    user.is_active = active
    if not active:
        revoke_all_sessions(s, user.id)


def set_role(s, email: str, role: str) -> None:
    if role not in ROLES:
        raise ValueError(f"role must be one of {', '.join(ROLES)}")
    user = get_user(s, email)
    if user is None:
        raise ValueError(f"no account for {email}")
    user.role = role


# ------------------------------------------------------------------ sign-in
def authenticate(s, email: str, password: str) -> UserRow | None:
    """The user, or None. Unknown accounts, disabled accounts and wrong passwords
    are indistinguishable to the caller (same result, comparable time)."""
    if len(password) > MAX_PASSWORD_LENGTH:
        return None
    user = get_user(s, email)
    ok = verify_password(password, user.password_hash if user else DUMMY_HASH)
    if user is None or not ok or not user.is_active:
        return None
    return user


def start_session(s, user: UserRow) -> tuple[str, AuthSessionRow]:
    token = secrets.token_urlsafe(32)
    now = time.time()
    row = AuthSessionRow(token_hash=token_hash(token), user_id=user.id, csrf_token=secrets.token_urlsafe(32),
                         created_at=now, last_seen_at=now, expires_at=now + config.SESSION_HOURS * 3600)
    s.add(row)
    user.last_login_at = now
    return token, row


class SessionInvalid(Exception):
    """reason: 'missing' | 'unknown' | 'expired' | 'revoked' | 'disabled'"""
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def resolve_session(s, token: str | None, now: float | None = None) -> CurrentUser:
    if not token or len(token) > 128:
        raise SessionInvalid("missing" if not token else "unknown")
    now = time.time() if now is None else now
    row = s.get(AuthSessionRow, token_hash(token))
    if row is None:
        raise SessionInvalid("unknown")
    if row.revoked_at is not None:
        raise SessionInvalid("revoked")
    if now >= row.expires_at or now - row.last_seen_at >= config.SESSION_IDLE_MINUTES * 60:
        raise SessionInvalid("expired")
    user = row.user
    if user is None or not user.is_active:
        raise SessionInvalid("disabled")
    if now - row.last_seen_at >= TOUCH_EVERY_SEC:
        row.last_seen_at = now
    return CurrentUser(id=user.id, email=user.email, display_name=user.display_name, role=user.role,
                       csrf_token=row.csrf_token, session_hash=row.token_hash)


def end_session(s, session_hash: str) -> None:
    row = s.get(AuthSessionRow, session_hash)
    if row is not None and row.revoked_at is None:
        row.revoked_at = time.time()


def purge_expired_sessions(s, now: float | None = None) -> int:
    """Delete sessions that ended more than a day ago (housekeeping)."""
    now = time.time() if now is None else now
    old = list(s.scalars(select(AuthSessionRow).where(AuthSessionRow.expires_at < now - 86400)))
    for r in old:
        s.delete(r)
    return len(old)
