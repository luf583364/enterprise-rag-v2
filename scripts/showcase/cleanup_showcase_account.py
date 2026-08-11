"""Deactivate the dedicated local account created for one showcase run.

The account remains as an auditable inactive row, while every live session is
revoked. Only ``showcase_*`` usernames from the process environment are
accepted.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.showcase.shared import API_ROOT  # noqa: E402


def showcase_username_from_environment(environment: Mapping[str, str] | None = None) -> str:
    source = os.environ if environment is None else environment
    username = str(source.get("SHOWCASE_USERNAME") or "").strip().casefold()
    if not username.startswith("showcase_"):
        raise RuntimeError("SHOWCASE_USERNAME must start with 'showcase_'")
    return username


def deactivate_account() -> dict[str, str]:
    username = showcase_username_from_environment()
    sys.path.insert(0, str(API_ROOT))
    engine = None
    try:
        from app.core.config import get_settings
        from app.infrastructure.persistence.db import make_engine, make_session_factory
        from app.infrastructure.persistence.identity_store import IdentityStore

        engine = make_engine(get_settings().database_url)
        store = IdentityStore(make_session_factory(engine))
        existing = store.get_user_by_username(username)
        if existing is None:
            return {
                "schema": "showcase-account-cleanup.v1",
                "action": "absent",
                "username": username,
            }
        store.revoke_user_sessions(existing.user_id)
        if existing.is_active:
            store.update_user(existing.user_id, is_active=False)
            action = "deactivate"
        else:
            action = "already_inactive"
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
