"""Deactivate the stable showcase account through the production service."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.showcase.shared import API_ROOT, operator_credentials_from_environment  # noqa: E402


def showcase_username_from_environment(environment: Mapping[str, str] | None = None) -> str:
    source = os.environ if environment is None else environment
    username = str(source.get("SHOWCASE_USERNAME") or "").strip().casefold()
    if not username.startswith("showcase_"):
        raise RuntimeError("SHOWCASE_USERNAME must start with 'showcase_'")
    return username


def deactivate_account() -> dict[str, str]:
    username = showcase_username_from_environment()
    operator_username, operator_password = operator_credentials_from_environment()
    if username == operator_username.strip().casefold():
        raise RuntimeError("showcase target and operator accounts must be different")
    sys.path.insert(0, str(API_ROOT))
    engine = None
    try:
        from app.application.access.identity_service import IdentityService
        from app.core.config import get_settings
        from app.domain.identity.models import UserStatus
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
        if existing is None:
            return {
                "schema": "showcase-account-cleanup.v1",
                "action": "absent",
                "username": username,
            }
        if existing.status is UserStatus.ACTIVE:
            service.deactivate_user(
                actor=operator,
                user_id=existing.user_id,
                reason="浏览器演示结束：停用稳定演示账号",
            )
            action = "deactivate"
        else:
            action = f"already_{existing.status.value.casefold()}"
        return {
            "schema": "showcase-account-cleanup.v1",
            "action": action,
            "username": username,
        }
    finally:
        if engine is not None:
            engine.dispose()
        try:
            sys.path.remove(str(API_ROOT))
        except ValueError:
            pass


def main(_argv: Sequence[str] | None = None) -> int:
    try:
        result = deactivate_account()
    except (RuntimeError, ValueError) as exc:
        print(
            json.dumps(
                {"schema": "showcase-account-cleanup.v1", "ok": False, "error": str(exc)},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1
    print(json.dumps({**result, "ok": True}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
