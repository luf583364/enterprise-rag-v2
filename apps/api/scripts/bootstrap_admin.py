"""Interactively create the first administrator account.

Run from ``apps/api`` with::

    .venv/Scripts/python.exe scripts/bootstrap_admin.py --username admin

The password is read without echo and is never accepted as a command-line
argument, so it does not leak into shell history or process listings.
"""

from __future__ import annotations

import argparse
import getpass
import sys

from app.api.auth import _identity_service
from app.application.access.identity_service import DuplicateUsername
from app.core.config import get_settings


def main() -> int:
    parser = argparse.ArgumentParser(description="Create the first administrator account")
    parser.add_argument("--username", required=True, help="3-64 lowercase letters/numbers/._-")
    parser.add_argument("--display-name", default="admin")
    args = parser.parse_args()

    password = getpass.getpass("管理员密码（至少 8 位）: ")
    confirmation = getpass.getpass("再次输入密码: ")
    if password != confirmation:
        print("两次输入的密码不一致。", file=sys.stderr)
        return 2

    settings = get_settings()
    service = _identity_service(
        settings.database_url,
        settings.auth_session_ttl_seconds,
        settings.auth_max_login_attempts,
        settings.auth_lockout_seconds,
    )
    try:
        user = service.bootstrap_admin(
            username=args.username,
            display_name=args.display_name,
            password=password,
        )
    except (DuplicateUsername, ValueError) as exc:
        print(f"创建失败：{exc}", file=sys.stderr)
        return 1

    print(f"管理员已创建：{user.username}（{user.display_name}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
