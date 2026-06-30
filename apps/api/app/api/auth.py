"""API-key auth seam for P4-B.

`/api/chat` stays open, but can resolve a stronger role when a valid key is
provided. Admin mutations use `require_api_key` and fail closed if the key is
unset or still the placeholder.
"""

from __future__ import annotations

import secrets

from fastapi import Depends, Header, HTTPException, status

from app.core.app_config import get_app_config
from app.core.config import Settings, get_settings

_PLACEHOLDER_API_KEY = "change_me"


def require_api_key(
    x_api_key: str = Header(default="", alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
) -> None:
    if not _is_valid_api_key(x_api_key, settings):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid api key",
        )


def resolve_role(
    x_api_key: str = Header(default="", alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
) -> str:
    if _is_valid_api_key(x_api_key, settings):
        return settings.admin_role
    return get_app_config().governed_query.default_role or "system"


def _is_valid_api_key(x_api_key: str, settings: Settings) -> bool:
    expected = _normalize_key(settings.api_key)
    provided = _normalize_key(x_api_key)
    if not expected or expected == _PLACEHOLDER_API_KEY or not provided:
        return False
    return secrets.compare_digest(provided, expected)


def _normalize_key(value: str) -> str:
    return str(value or "").strip()
