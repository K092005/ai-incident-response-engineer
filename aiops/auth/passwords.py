"""Password hashing with scrypt (memory-hard, Python standard library).

Stored format: ``scrypt$<n>$<r>$<p>$<salt b64>$<hash b64>``, so the cost
parameters can be raised later without breaking existing hashes.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from aiops import config

N, R, P, DKLEN = 2 ** 14, 8, 1, 32      # ~16 MB and ~50 ms per hash on the dev laptop
MAX_PASSWORD_LENGTH = 256               # bounds hashing cost for oversized input

_b64 = lambda b: base64.b64encode(b).decode("ascii")


def _derive(password: str, salt: bytes, n: int, r: int, p: int, dklen: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=dklen,
                          maxmem=256 * 1024 * 1024)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${N}${R}${P}${_b64(salt)}${_b64(_derive(password, salt, N, R, P, DKLEN))}"


def verify_password(password: str, stored: str) -> bool:
    """Constant-time comparison; False (never an exception) for malformed hashes."""
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        if algo != "scrypt":
            return False
        expected = base64.b64decode(digest)
        got = _derive(password, base64.b64decode(salt), int(n), int(r), int(p), len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, expected)


# Verified against when the account does not exist, so a wrong e-mail address
# costs the same time as a wrong password (no account enumeration by timing).
DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def password_problems(password: str, email: str = "") -> list[str]:
    """Policy for new passwords (checked by the CLI; login accepts any stored password)."""
    problems = []
    if len(password) < config.PASSWORD_MIN_LENGTH:
        problems.append(f"must be at least {config.PASSWORD_MIN_LENGTH} characters")
    if len(password) > MAX_PASSWORD_LENGTH:
        problems.append(f"must be at most {MAX_PASSWORD_LENGTH} characters")
    if not password.strip():
        problems.append("must not be blank")
    if email and password.strip().lower() == email.strip().lower():
        problems.append("must not be the e-mail address")
    return problems
