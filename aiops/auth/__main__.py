"""Account administration (there is no sign-up page on purpose).

    python -m aiops.auth create-user --email alice@example.com --role engineer [--name "Alice"]
    python -m aiops.auth set-password --email alice@example.com
    python -m aiops.auth set-role     --email bob@example.com --role viewer
    python -m aiops.auth disable      --email bob@example.com      # also signs out every session
    python -m aiops.auth enable       --email bob@example.com
    python -m aiops.auth list

Passwords are read with a hidden prompt (twice). For scripts: --password-stdin
reads one line from standard input; --generate-password creates a random one
and prints it once. Uses the database selected by DATABASE_URL.
"""
from __future__ import annotations

import argparse
import getpass
import secrets
import sys
from datetime import datetime

from sqlalchemy import select

from aiops.auth import service
from aiops.db.models import UserRow
from aiops.db.session import session_scope


def _read_password(args) -> str:
    if getattr(args, "generate_password", False):
        pw = secrets.token_urlsafe(15)
        print(f"Generated password (shown once, store it safely): {pw}")
        return pw
    if getattr(args, "password_stdin", False):
        return sys.stdin.readline().rstrip("\r\n")
    pw = getpass.getpass("Password: ")
    if pw != getpass.getpass("Repeat password: "):
        raise ValueError("passwords do not match")
    return pw


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m aiops.auth", description="Manage dashboard accounts.")
    sub = p.add_subparsers(dest="cmd", required=True)

    def pw_flags(sp):
        g = sp.add_mutually_exclusive_group()
        g.add_argument("--password-stdin", action="store_true", help="read the password from standard input")
        g.add_argument("--generate-password", action="store_true", help="generate a random password and print it once")

    c = sub.add_parser("create-user", help="create an account")
    c.add_argument("--email", required=True)
    c.add_argument("--role", choices=service.ROLES, default="engineer")
    c.add_argument("--name", help="display name (default: part of the e-mail before @)")
    pw_flags(c)
    sp = sub.add_parser("set-password", help="change a password (signs the account out everywhere)")
    sp.add_argument("--email", required=True)
    pw_flags(sp)
    r = sub.add_parser("set-role", help="change an account's role")
    r.add_argument("--email", required=True)
    r.add_argument("--role", choices=service.ROLES, required=True)
    for name in ("disable", "enable"):
        sub.add_parser(name, help=f"{name} an account").add_argument("--email", required=True)
    sub.add_parser("list", help="list accounts")
    args = p.parse_args(argv)

    try:
        if args.cmd == "list":
            with session_scope() as s:
                rows = list(s.scalars(select(UserRow).order_by(UserRow.email)))
                if not rows:
                    print("No accounts yet. Create one with: python -m aiops.auth create-user --email ...")
                for u in rows:
                    last = datetime.fromtimestamp(u.last_login_at).strftime("%Y-%m-%d %H:%M") if u.last_login_at else "never"
                    print(f"{u.email:40} {u.role:9} {'active' if u.is_active else 'DISABLED':9} last sign-in {last}")
            return 0
        if args.cmd in ("create-user", "set-password"):
            pw = _read_password(args)
            with session_scope() as s:
                if args.cmd == "create-user":
                    u = service.create_user(s, args.email, pw, role=args.role, display_name=args.name)
                    print(f"Created {u.role} account {u.email}.")
                else:
                    service.set_password(s, args.email, pw)
                    print(f"Password changed for {service.normalize_email(args.email)}; existing sessions were signed out.")
            return 0
        with session_scope() as s:
            if args.cmd == "set-role":
                service.set_role(s, args.email, args.role)
            else:
                service.set_active(s, args.email, args.cmd == "enable")
        print(f"{args.cmd}: done for {service.normalize_email(args.email)}.")
        return 0
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
