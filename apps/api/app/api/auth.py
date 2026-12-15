"""Database session authentication with a temporary API-key compatibility seam."""

from __future__ import annotations

import re
import secrets
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, Header, HTTPException, Request, status

from app.application.access.effective_capability_service import (
    AuthorizationContext,
    CapabilityDenied,
    CapabilityNotRegistered,
)
from app.application.access.identity_service import IdentityService
from app.core.config import (
    Settings,
    deployment_api_key_configured,
    get_settings,
)
from app.domain.authorization.capabilities import (
    DEPLOYMENT_API_KEY_CAPABILITIES,
    KNOWLEDGE_QUERY_CAPABILITY,
    PLATFORM_MANAGEMENT_CAPABILITY,
    capabilities_for_roles,
    is_registered_capability,
)
from app.application.access.legacy_authorization_policy_adapter import LEGACY_AUTHORIZATION_POLICY
from app.domain.identity.models import IdentityPrincipal, UserRole, UserStatus
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore


_MCP_READ_PATH = re.compile(
    r"/api/(?:knowledge-bases|admin/knowledge-base-operations/"
    r"(?:kb/[^/]+/documents|jobs(?:/[^/]+/[^/]+)?))"
)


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
    if request.cookies.get(settings.auth_cookie_name) and request.method not in {
        "GET",
        "HEAD",
        "OPTIONS",
    }:
        require_trusted_origin(request, settings)
    _check_mcp_key_scope(request, request.headers.get("X-API-Key", ""), settings)
    principal = identity_service.authenticate(request.cookies.get(settings.auth_cookie_name))
    if principal is not None:
        request.state.authorization_audit_actor_id = principal.user_id
    return principal


def require_trusted_origin(request: Request, settings: Settings) -> None:
    """Reject cross-site cookie writes; JSON-only clients without browser headers remain supported."""
    if _requires_https_auth(settings) and request.url.scheme != "https":
        raise HTTPException(403, detail={"code": "https_required"})
    origin = request.headers.get("origin")
    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site == "cross-site":
        raise HTTPException(403, detail={"code": "untrusted_origin"})
    if origin is None:
        if (
            fetch_site is None
            and request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
            == "application/json"
        ):
            return
        raise HTTPException(403, detail={"code": "origin_required"})

    candidate = _normalized_origin(origin)
    allowed = {
        _normalized_origin(str(request.base_url)),
        *(_normalized_origin(url) for url in settings.cors_origin_list),
    }
    if candidate is None or candidate not in allowed:
        raise HTTPException(403, detail={"code": "untrusted_origin"})


def _normalized_origin(value: str) -> tuple[str, str, int] | None:
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            return None
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
            return None
        return (
            parsed.scheme,
            parsed.hostname.lower(),
            parsed.port if parsed.port is not None else (443 if parsed.scheme == "https" else 80),
        )
    except ValueError:
        return None


def _requires_https_auth(settings: Settings) -> bool:
    return settings.app_env.lower() in {"staging", "prod", "production"}


def validate_auth_configuration(settings: Settings) -> None:
    origins = tuple(_normalized_origin(value) for value in settings.cors_origin_list)
    if any(value is None for value in origins):
        raise RuntimeError("credentialed CORS requires explicit HTTP(S) origins")
    if _requires_https_auth(settings):
        if (
            not settings.auth_cookie_secure
            or not origins
            or any(value[0] != "https" for value in origins)
        ):
            raise RuntimeError(
                "production authentication requires Secure cookies and explicit HTTPS origins"
            )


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
    principal = optional_principal(request, settings, identity_service)
    if principal is None and _is_valid_api_key(x_api_key, settings):
        principal = _legacy_admin_principal(settings)
    if principal is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required"
        )
    context = _authorization_context(request, principal, identity_service)
    if context.has_capability(PLATFORM_MANAGEMENT_CAPABILITY):
        return principal
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="administrator role required")


def get_authorization_context(
    request: Request,
    principal: IdentityPrincipal = Depends(require_authenticated),
    identity_service: IdentityService = Depends(get_identity_service),
) -> AuthorizationContext:
    return _authorization_context(request, principal, identity_service)


def get_authorization_context_or_api_key(
    request: Request,
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
    identity_service: IdentityService = Depends(get_identity_service),
) -> AuthorizationContext:
    """Resolve formal authorization for routes that retain the API-key seam."""

    return _authorization_context(request, principal, identity_service)


def optional_authorization_context_or_api_key(
    request: Request,
    principal: IdentityPrincipal | None = Depends(optional_authenticated_or_api_key),
    identity_service: IdentityService = Depends(get_identity_service),
) -> AuthorizationContext | None:
    """Resolve formal authorization when credentials are present, else remain anonymous."""

    if principal is None:
        return None
    return _authorization_context(request, principal, identity_service)


def require_capability(capability_key: str):
    def dependency(
        request: Request,
        principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
        identity_service: IdentityService = Depends(get_identity_service),
    ) -> AuthorizationContext:
        context = _authorization_context(request, principal, identity_service)
        try:
            return identity_service.authorization.require(context, capability_key)
        except (CapabilityDenied, CapabilityNotRegistered):
            raise _capability_denied(capability_key) from None

    return dependency


def require_session_capability(capability_key: str):
    """Require one formal Capability from an interactive authenticated session.

    Some identity and governance operations intentionally exclude the legacy
    deployment API-key seam.  Keep that transport boundary explicit instead of
    reconstructing an administrator role check in each route.
    """

    def dependency(
        request: Request,
        principal: IdentityPrincipal = Depends(require_authenticated),
        identity_service: IdentityService = Depends(get_identity_service),
    ) -> AuthorizationContext:
        context = _authorization_context(request, principal, identity_service)
        if context.credential_kind != "auth_session":
            raise _capability_denied(capability_key)
        try:
            return identity_service.authorization.require(context, capability_key)
        except (CapabilityDenied, CapabilityNotRegistered):
            raise _capability_denied(capability_key) from None

    return dependency


def require_any_capability(*capability_keys: str):
    keys = tuple(capability_keys)

    def dependency(
        request: Request,
        principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
        identity_service: IdentityService = Depends(get_identity_service),
    ) -> AuthorizationContext:
        context = _authorization_context(request, principal, identity_service)
        try:
            return identity_service.authorization.require_any(context, keys)
        except (CapabilityDenied, CapabilityNotRegistered):
            raise _capability_denied_many(keys) from None

    return dependency


def require_all_capabilities(*capability_keys: str):
    keys = tuple(capability_keys)

    def dependency(
        request: Request,
        principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
        identity_service: IdentityService = Depends(get_identity_service),
    ) -> AuthorizationContext:
        context = _authorization_context(request, principal, identity_service)
        try:
            return identity_service.authorization.require_all(context, keys)
        except (CapabilityDenied, CapabilityNotRegistered):
            raise _capability_denied_many(keys) from None

    return dependency


def enforce_capability(
    context: AuthorizationContext,
    capability_key: str,
) -> AuthorizationContext:
    if (
        context.user_status is not UserStatus.ACTIVE
        or not is_registered_capability(capability_key)
        or not context.has_capability(capability_key)
    ):
        raise _capability_denied(capability_key)
    return context


def require_api_key(
    request: Request,
    x_api_key: str = Header(default="", alias="X-API-Key"),
    settings: Settings = Depends(get_settings),
    identity_service: IdentityService = Depends(get_identity_service),
) -> IdentityPrincipal:
    """Compatibility dependency: accept an admin session or the legacy deployment key."""
    return require_admin(request, x_api_key, settings, identity_service)


require_knowledge_query = require_session_capability(KNOWLEDGE_QUERY_CAPABILITY)


def resolve_role(
    actor: AuthorizationContext = Depends(require_knowledge_query),
) -> str:
    """Deprecated strict compatibility projection for the legacy chat path.

    Unlike the historical helper, this never returns a default role: identity
    and ``knowledge.query.execute`` are mandatory before projection.
    """

    return LEGACY_AUTHORIZATION_POLICY.legacy_role(actor)


def _is_valid_api_key(x_api_key: str, settings: Settings) -> bool:
    expected = _normalize_key(settings.api_key)
    provided = _normalize_key(x_api_key)
    if not deployment_api_key_configured(expected) or not provided:
        return False
    return secrets.compare_digest(provided, expected)


def _check_mcp_key_scope(request: Request, raw_key: str, settings: Settings) -> bool:
    provided = _normalize_key(raw_key)
    flags = getattr(settings, "flags", None)
    if not provided or not getattr(flags, "mcp_readonly_v1", False):
        return False
    key = _normalize_key(settings.mcp_readonly_api_key.get_secret_value())
    if not (
        deployment_api_key_configured(key)
        and key != _normalize_key(settings.api_key)
        and secrets.compare_digest(provided, key)
    ):
        return False
    request.state.authorization_audit_actor_id = "mcp-readonly"
    if request.method != "GET" or not _MCP_READ_PATH.fullmatch(request.url.path):
        raise HTTPException(
            403, detail="MCP credential is restricted to catalog and ChangeJob reads"
        )
    request.state.mcp_readonly_authenticated = True
    return True


def _normalize_key(value: str) -> str:
    return str(value or "").strip()


def _authenticated_or_api_key_principal(
    *,
    request: Request,
    x_api_key: str,
    settings: Settings,
    identity_service: IdentityService,
) -> IdentityPrincipal | None:
    principal = optional_principal(request, settings, identity_service)
    if principal is not None:
        return principal
    if _is_valid_api_key(x_api_key, settings):
        return _legacy_admin_principal(settings)
    if getattr(request.state, "mcp_readonly_authenticated", False):
        return _legacy_admin_principal(settings)
    return None


def _authorization_context(
    request: Request,
    principal: IdentityPrincipal,
    identity_service: IdentityService,
) -> AuthorizationContext:
    cached = getattr(request.state, "authorization_context", None)
    if isinstance(cached, AuthorizationContext) and cached.actor_id == principal.user_id:
        return cached
    authorization = getattr(identity_service, "authorization", None)
    if authorization is None:
        # Compatibility for legacy dependency overrides that expose only the
        # server-authenticated principal. The production IdentityService always
        # owns an EffectiveCapabilityService and therefore re-reads persistence.
        role_keys = (principal.role.value,)
        capabilities = (
            capabilities_for_roles(role_keys)
            if principal.status is UserStatus.ACTIVE
            else frozenset()
        )
        if principal.credential_kind == "legacy_api_key":
            capabilities &= DEPLOYMENT_API_KEY_CAPABILITIES
        context = AuthorizationContext(
            actor_id=principal.user_id,
            actor_username=principal.username,
            user_status=principal.status,
            role_keys=role_keys,
            capability_keys=capabilities,
            authorization_revision=1,
            credential_kind=principal.credential_kind,
        )
    else:
        context = authorization.resolve(principal)
    request.state.authorization_context = context
    return context


def _capability_denied(capability_key: str) -> HTTPException:
    detail: dict[str, object] = {
        "code": "CAPABILITY_DENIED",
        "message": "the requested operation is not permitted",
    }
    if is_registered_capability(capability_key):
        detail["required_capability"] = capability_key
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def _capability_denied_many(capability_keys: tuple[str, ...]) -> HTTPException:
    registered = [key for key in capability_keys if is_registered_capability(key)]
    detail: dict[str, object] = {
        "code": "CAPABILITY_DENIED",
        "message": "the requested operation is not permitted",
    }
    if len(registered) == len(capability_keys) and registered:
        detail["required_capabilities"] = registered
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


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
