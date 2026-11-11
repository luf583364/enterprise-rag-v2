"""Safely archive explicitly selected accounts; dry-run is the default."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from sqlalchemy.engine import make_url

REPO_ROOT = Path(__file__).resolve().parents[2]
API_ROOT = REPO_ROOT / "apps" / "api"
for import_root in (REPO_ROOT, API_ROOT):
    if str(import_root) not in sys.path:
        sys.path.insert(0, str(import_root))

from app.application.access.identity_service import IdentityError, IdentityService  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.domain.identity.models import StoredUser, UserStatus  # noqa: E402
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory  # noqa: E402
from app.infrastructure.persistence.identity_store import IdentityStore  # noqa: E402

OPERATOR_USERNAME_ENV = "ACCOUNT_MAINTENANCE_USERNAME"
OPERATOR_PASSWORD_ENV = "ACCOUNT_MAINTENANCE_PASSWORD"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="按明确前缀筛选账号并通过正式身份服务归档（默认仅预览）"
    )
    parser.add_argument("--prefix", required=True, help="账号前缀，例如 showcase_")
    parser.add_argument(
        "--status",
        action="append",
        choices=(UserStatus.ACTIVE.value, UserStatus.DISABLED.value),
        dest="statuses",
        help="可重复；默认匹配 ACTIVE 和 DISABLED",
    )
    parser.add_argument("--environment", required=True, help="必须与 APP_ENV 完全一致")
    parser.add_argument("--reason", default="受控清理历史演示或测试账号")
    parser.add_argument("--apply", action="store_true", help="显式执行归档；不提供时仅 dry-run")
    parser.add_argument(
        "--allow-production",
        action="store_true",
        help="APP_ENV=production/prod 时执行 --apply 的第二重确认",
    )
    return parser


def select_candidates(
    users: Sequence[StoredUser], *, prefix: str, statuses: set[UserStatus]
) -> list[StoredUser]:
    normalized_prefix = prefix.strip().casefold()
    if not normalized_prefix:
        raise ValueError("prefix must not be empty")
    return sorted(
        (
            user
            for user in users
            if user.username.startswith(normalized_prefix) and user.status in statuses
        ),
        key=lambda user: user.username,
    )


def run(argv: Sequence[str] | None = None) -> dict[str, object]:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    actual_environment = settings.app_env.strip()
    if not actual_environment or args.environment != actual_environment:
        raise RuntimeError(
            f"environment mismatch: requested={args.environment!r}, actual={actual_environment!r}"
        )
    if (
        args.apply
        and actual_environment.casefold() in {"prod", "production"}
        and not args.allow_production
    ):
        raise RuntimeError("production apply requires --allow-production")
    operator_username = os.environ.get(OPERATOR_USERNAME_ENV, "").strip()
    operator_password = os.environ.get(OPERATOR_PASSWORD_ENV, "")
    if not operator_username or not operator_password:
        raise RuntimeError(
            f"{OPERATOR_USERNAME_ENV} and {OPERATOR_PASSWORD_ENV} must both be provided"
        )

    engine = make_engine(settings.database_url)
    try:
        init_db(engine)
        store = IdentityStore(make_session_factory(engine))
        service = IdentityService(
            store,
            session_ttl_seconds=settings.auth_session_ttl_seconds,
            max_login_attempts=settings.auth_max_login_attempts,
            lockout_seconds=settings.auth_lockout_seconds,
        )
        operator_login = service.login(operator_username, operator_password)
        try:
            statuses = {UserStatus(value) for value in (args.statuses or ["ACTIVE", "DISABLED"])}
            candidates = select_candidates(
                service.list_users(actor=operator_login.principal),
                prefix=args.prefix,
                statuses=statuses,
            )
            processable: list[dict[str, str]] = []
            blocked: list[dict[str, str]] = []
            applied: list[dict[str, str]] = []
            for user in candidates:
                preview = service.check_archive_availability(
                    actor=operator_login.principal,
                    user_id=user.user_id,
                )
                if not preview.allowed:
                    blocked.append(
                        {
                            "user_id": user.user_id,
                            "username": user.username,
                            "code": preview.code or "BLOCKED",
                            "reason": preview.reason or "账号不可归档",
                        }
                    )
                    continue
                processable.append(
                    {
                        "user_id": user.user_id,
                        "username": user.username,
                        "status": user.status.value,
                    }
                )
                if args.apply:
                    archived = service.archive_user(
                        actor=operator_login.principal,
                        user_id=user.user_id,
                        reason=args.reason,
                    )
                    applied.append(
                        {
                            "user_id": archived.user_id,
                            "username": archived.username,
                            "status": archived.status.value,
                        }
                    )
        finally:
            service.logout(operator_login.token)
    finally:
        engine.dispose()

    return {
        "schema": "account-archive-maintenance.v1",
        "mode": "apply" if args.apply else "dry-run",
        "environment": actual_environment,
        "database": make_url(settings.database_url).render_as_string(hide_password=True),
        "filters": {
            "prefix": args.prefix.strip().casefold(),
            "statuses": sorted(status.value for status in statuses),
        },
        "matched": len(candidates),
        "processable": processable,
        "blocked": blocked,
        "applied": applied,
    }


def main(argv: Sequence[str] | None = None) -> int:
    try:
        result = run(argv)
    except (IdentityError, RuntimeError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
