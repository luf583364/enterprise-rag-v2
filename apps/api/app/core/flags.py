"""Feature-flag gating for routes. Single source of truth: `Settings.flags`
(env-prefixed `FF_V2_*`, see core/config.py). A disabled route 503s instead of
running — old behavior is never removed until a flag's rollout completes."""

from __future__ import annotations

from functools import lru_cache
from typing import Callable

from fastapi import Depends, HTTPException, status

from app.core.config import Settings, get_settings


@lru_cache
def require_flag(flag_name: str) -> Callable[..., None]:
    """FastAPI dependency factory, cached per flag name so the same callable
    object is reused (lets tests target it via `app.dependency_overrides`).

    Usage: `router = APIRouter(dependencies=[Depends(require_flag("chat_api"))])`
    """

    def _check(settings: Settings = Depends(get_settings)) -> None:
        if not getattr(settings.flags, flag_name, False):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"feature disabled: FF_V2_{flag_name.upper()}",
            )

    return _check
