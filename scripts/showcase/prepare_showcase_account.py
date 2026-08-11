"""Create or verify a dedicated local administrator for the showcase.

The script is intentionally idempotent and never resets an existing password.
Supply credentials only through ``SHOWCASE_USERNAME`` and
``SHOWCASE_PASSWORD`` in the process environment.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.showcase.shared import API_ROOT, credentials_from_environment  # noqa: E402


class ExistingAccountCredentialsInvalid(RuntimeError):
    """An existing account must be repaired explicitly, never overwritten."""


def decide_account_action(*, account_exists: bool, credentials_valid: bool) -> str:
    if not account_exists:
        return "create"
    if credentials_valid:
        return "reuse"
    raise ExistingAccountCredentialsInvalid(
        "existing showcase account does not match the supplied credentials; refusing to overwrite it"
    )


def prepare_account() -> dict[str, str]:
    username, password = credentials_from_environment()
    if not username.startswith("showcase_"):
        raise RuntimeError("SHOWCASE_USERNAME must start with 'showcase_' to protect ordinary accounts")

    sys.path.insert(0, str(API_ROOT))
    try:
        from app.application.identity_service import IdentityService
        from app.core.config import get_settings
        from app.domain.identity.models import UserRole
        from app.domain.identity.passwords import verify_password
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
        existing = store.get_user_by_username(username)
        credentials_valid = bool(
            existing
            and verify_password(password, existing.password_hash)
            and existing.is_active
            and existing.role is UserRole.ADMIN
            and not existing.must_change_password
        )
        action = decide_account_action(
            account_exists=existing is not None,
            credentials_valid=credentials_valid,
        )
        if action == "create":
            service.bootstrap_admin(
                username=username,
                display_name=os.environ.get("SHOWCASE_DISPLAY_NAME", "admin").strip() or "admin",
                password=password,
            )
        engine.dispose()
        return {"schema": "showcase-account.v1", "action": action, "username": username, "role": "admin"}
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
