"""Database session authentication with a temporary API-key compatibility seam."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from fastapi import Depends, Header, HTTPException, Request, status

from app.application.identity_service import IdentityService
from app.core.app_config import get_app_config
from app.core.config import (
    Settings,
    deployment_api_key_configured,
    get_settings,
)
from app.domain.identity.models import IdentityPrincipal, UserRole
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore


def get_identity_service(settings: Settings = Depends(get_settings)) -> IdentityService:
    return _identity_service(
        settings.database_url,
        settings.auth_session_ttl_seconds,
        settings.auth_max_login_attempts,
        settings.auth_lockout_seconds,
    )


@lru_cache
def _identity_service(
    database_url: str,
    session_ttl_seconds: int,
    max_login_attempts: int,
    lockout_seconds: int,
) -> IdentityService:
    if database_url.startswith("sqlite:///"):
        path = Path(database_url[len("sqlite:///") :])
        if str(path) != ":memory:":
            path.parent.mkdir(parents=True, exist_ok=True)
    engine = make_engine(database_url)
    init_db(engine)
    return IdentityService(
        IdentityStore(make_session_factory(engine)),
        session_ttl_seconds=session_ttl_seconds,
        max_login_attempts=max_login_attempts,
        lockout_seconds=lockout_seconds,
    )


def optional_principal(
    request: Request,
    settings: Settings = Depends(get_settings),
    identity_service: IdentityService = Depends(get_identity_service),
) -> IdentityPrincipal | None:
    return identity_service.authenticate(request.cookies.get(settings.auth_cookie_name))


def require_authenticated(
    principal: IdentityPrincipal | None = Depends(optional_principal),
) -> IdentityPrincipal:
    if principal is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required"
        )
    return principal


def require_authenticated_or_api_key(
    request: Request,
    x_api_key: str = Header(default="", alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
    identity_service: IdentityService = Depends(get_identity_service),
) -> IdentityPrincipal:
    """Resolve one server-authenticated identity, preserving the legacy admin seam."""

    principal = _authenticated_or_api_key_principal(
        request=request,
        x_api_key=x_api_key,
        settings=settings,
        identity_service=identity_service,
    )
    if principal is not None:
        return principal
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="authentication required",
    )


def optional_authenticated_or_api_key(
    request: Request,
    x_api_key: str = Header(default="", alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
    identity_service: IdentityService = Depends(get_identity_service),
) -> IdentityPrincipal | None:
    """Resolve a trusted principal without forcing legacy flag-off routes closed."""

    return _authenticated_or_api_key_principal(
        request=request,
        x_api_key=x_api_key,
        settings=settings,
        identity_service=identity_service,
    )


def require_admin(
    request: Request,
    x_api_key: str = Header(default="", alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
    identity_service: IdentityService = Depends(get_identity_service),
) -> IdentityPrincipal:
    principal = identity_service.authenticate(request.cookies.get(settings.auth_cookie_name))
    if principal is not None and principal.role is UserRole.ADMIN:
        return principal
    if _is_valid_api_key(x_api_key, settings):
        return _legacy_admin_principal(settings)
    if principal is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required"
        )
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="administrator role required")


def require_api_key(
    request: Request,
    x_api_key: str = Header(default="", alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
    identity_service: IdentityService = Depends(get_identity_service),
) -> IdentityPrincipal:
    """Compatibility dependency: accept an admin session or the legacy deployment key."""
    return require_admin(request, x_api_key, settings, identity_service)


def resolve_role(
    request: Request,
    x_api_key: str = Header(default="", alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
    identity_service: IdentityService = Depends(get_identity_service),
) -> str:
    principal = identity_service.authenticate(request.cookies.get(settings.auth_cookie_name))
    if principal is not None:
        return principal.role.value
    if _is_valid_api_key(x_api_key, settings):
        return settings.admin_role
    return get_app_config().governed_query.default_role or "system"


def _is_valid_api_key(x_api_key: str, settings: Settings) -> bool:
    expected = _normalize_key(settings.api_key)
    provided = _normalize_key(x_api_key)
    if not deployment_api_key_configured(expected) or not provided:
        return False
    return secrets.compare_digest(provided, expected)


def _normalize_key(value: str) -> str:
    return str(value or "").strip()


def _authenticated_or_api_key_principal(
    *,
    request: Request,
    x_api_key: str,
    settings: Settings,
    identity_service: IdentityService,
) -> IdentityPrincipal | None:
    principal = identity_service.authenticate(request.cookies.get(settings.auth_cookie_name))
    if principal is not None:
        return principal
    if _is_valid_api_key(x_api_key, settings):
        return _legacy_admin_principal(settings)
    return None


def _legacy_admin_principal(settings: Settings) -> IdentityPrincipal:
    return IdentityPrincipal(
        user_id="legacy-api-key",
        username="deployment-admin",
        display_name="Deployment administrator",
        email=None,
        department=None,
        role=UserRole.ADMIN,
        must_change_password=False,
        session_id="legacy-api-key",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
        credential_kind="legacy_api_key",
        primary_department_id=None,
        primary_department=None,
    )
