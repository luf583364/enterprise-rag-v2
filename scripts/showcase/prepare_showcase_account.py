"""Idempotently prepare one stable showcase administrator.

An existing active administrator performs every mutation through
``IdentityService``. Target and operator credentials come only from the
process environment and are never printed.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
from collections.abc import Sequence
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.showcase.shared import (  # noqa: E402
    API_ROOT,
    credentials_from_environment,
    operator_credentials_from_environment,
)


def prepare_account() -> dict[str, str]:
    username, password = credentials_from_environment()
    operator_username, operator_password = operator_credentials_from_environment()
    if not username.startswith("showcase_"):
        raise RuntimeError(
            "SHOWCASE_USERNAME must start with 'showcase_' to protect ordinary accounts"
        )
    if username.casefold() == operator_username.casefold():
        raise RuntimeError("showcase target and operator accounts must be different")

    sys.path.insert(0, str(API_ROOT))
    try:
        from app.application.access.identity_service import IdentityService
        from app.core.config import get_settings
        from app.domain.identity.models import UserRole, UserStatus
        from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
        from app.infrastructure.persistence.identity_store import IdentityStore

        settings = get_settings()
        engine = make_engine(settings.database_url)
        init_db(engine)
        store = IdentityStore(make_session_factory(engine))
        service = IdentityService(
            store,
            session_ttl_seconds=settings.auth_session_ttl_seconds,
            max_login_attempts=settings.auth_max_login_attempts,
            lockout_seconds=settings.auth_lockout_seconds,
        )
        operator = service.login(operator_username, operator_password).principal
        existing = store.get_user_by_username(username)
        staging_password = secrets.token_urlsafe(32) + "!Aa1"
        if existing is None:
            existing = service.create_user(
                actor=operator,
                username=username,
                display_name=os.environ.get("SHOWCASE_DISPLAY_NAME", "admin").strip() or "admin",
                password=staging_password,
                role=UserRole.ADMIN,
            )
            action = "create"
        else:
            action = "reuse"
            if existing.status is UserStatus.ARCHIVED:
                existing = service.restore_user(
                    actor=operator,
                    user_id=existing.user_id,
                    reason="浏览器演示账号准备：恢复归档",
                )
            if existing.status is UserStatus.DISABLED:
                existing = service.reactivate_user(
                    actor=operator,
                    user_id=existing.user_id,
                    reason="浏览器演示账号准备：重新启用",
                )
            if existing.role is not UserRole.ADMIN:
                existing = service.update_user(
                    actor=operator,
                    user_id=existing.user_id,
                    role=UserRole.ADMIN,
                )
            service.reset_password(
                actor=operator,
                user_id=existing.user_id,
                new_password=staging_password,
            )
        target_login = service.login(username, staging_password)
        service.change_password(
            actor=target_login.principal,
            current_password=staging_password,
            new_password=password,
        )
        engine.dispose()
        return {
            "schema": "showcase-account.v1",
            "action": action,
            "username": username,
            "role": "admin",
        }
    finally:
        try:
            sys.path.remove(str(API_ROOT))
        except ValueError:
            pass


def main(_argv: Sequence[str] | None = None) -> int:
    try:
        result = prepare_account()
    except (RuntimeError, ValueError) as exc:
        print(
            json.dumps(
                {"schema": "showcase-account.v1", "ok": False, "error": str(exc)},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1
    print(json.dumps({**result, "ok": True}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
