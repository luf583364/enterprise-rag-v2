"""Username/password login and administrator user-management routes."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.api.auth import (
    enforce_capability,
    get_authorization_context,
    get_identity_service,
    require_capability,
    require_authenticated,
    require_trusted_origin,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.identity_service import (
    AdministratorRequired,
    DuplicateUsername,
    IdentityService,
    InvalidCredentials,
    LifecycleTransitionForbidden,
    LastAdminRequired,
    PurgeBlocked,
    PurgeConfirmationMismatch,
    SelfDeactivationForbidden,
    InvalidPreference,
    SelfEditForbidden,
    SessionNotFound,
    UserNotFound,
)
from app.core.config import Settings, get_settings
from app.domain.identity.models import IdentityPrincipal, StoredUser, UserStatus
from app.schemas.identity import (
    ChangePasswordRequest,
    AccessContextResponse,
    CreateUserRequest,
    LoginRequest,
    LoginResponse,
    LifecycleActionRequest,
    ActivityResponse,
    MessageResponse,
    PreferencesResponse,
    PurgeEligibilityResponse,
    PurgeResultResponse,
    PurgeUserRequest,
    ResetPasswordRequest,
    RevokeSessionsResponse,
    SessionResponse,
    UpdateOwnProfileRequest,
    UpdatePreferencesRequest,
    UpdateUserRequest,
    UserActionAvailability,
    UserDirectoryItemResponse,
    UserDirectoryResponse,
    UserResponse,
    UserStatusCountsResponse,
)
from app.schemas.authorization import RoleReferenceResponse


def _client_ip(request: Request) -> str | None:
    """Trust the first X-Forwarded-For hop when present (the app sits behind a
    reverse proxy in deployment), else the direct peer."""

    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64] or None
    return request.client.host[:64] if request.client else None


router = APIRouter(prefix="/api/auth", tags=["identity"])
admin_router = APIRouter(prefix="/api/admin/users", tags=["identity-admin"])

require_user_read = require_capability("identity.user.read")
require_user_create = require_capability("identity.user.create")
require_user_edit = require_capability("identity.user.edit")
require_user_deactivate = require_capability("identity.user.deactivate")
require_user_reactivate = require_capability("identity.user.reactivate")
require_user_archive = require_capability("identity.user.archive")
require_user_restore = require_capability("identity.user.restore")
require_user_purge = require_capability("identity.user.purge")
require_user_reset_password = require_capability("identity.user.reset_password")


@router.post("/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    service: IdentityService = Depends(get_identity_service),
    settings: Settings = Depends(get_settings),
) -> LoginResponse:
    require_trusted_origin(request, settings)
    ip_address = _client_ip(request)
    try:
        result = service.login(payload.username, payload.password)
    except InvalidCredentials:
        # A failed sign-in is exactly the event a user needs to see in their
        # trail, so record it against the attempted account when it resolves.
        attempted = service.store.get_user_by_username(payload.username)
        if attempted is not None:
            service.record_activity(
                user_id=attempted.user_id,
                username=attempted.username,
                action="login",
                module="用户认证",
                outcome="denied",
                detail="登录失败：凭据无效",
                ip_address=ip_address,
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid username or password",
        ) from None
    service.record_activity(
        user_id=result.principal.user_id,
        username=result.principal.username,
        action="login",
        module="用户认证",
        detail="登录系统",
        ip_address=ip_address,
    )
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=result.token,
        max_age=settings.auth_session_ttl_seconds,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/",
    )
    return LoginResponse(user=UserResponse.from_principal(result.principal))


@router.get("/me", response_model=UserResponse)
def me(
    principal: IdentityPrincipal = Depends(require_authenticated),
    service: IdentityService = Depends(get_identity_service),
) -> UserResponse:
    """The principal carries only session-scoped fields, so read the stored user
    to expose `last_login_at`/`is_active`/`created_at`. The legacy deployment-key
    principal has no stored row and keeps the principal-only projection."""

    try:
        response = UserResponse.from_user(service.get_user(principal.user_id))
        return response.model_copy(
            update={
                "department": principal.department,
                "primary_department_id": principal.primary_department_id,
                "primary_department": (UserResponse.from_principal(principal).primary_department),
            }
        )
    except UserNotFound:
        return UserResponse.from_principal(principal)


@router.get("/me/access-context", response_model=AccessContextResponse)
def access_context(
    context: AuthorizationContext = Depends(get_authorization_context),
) -> AccessContextResponse:
    return AccessContextResponse.from_domain(context)


@router.patch("/me", response_model=UserResponse)
def update_me(
    payload: UpdateOwnProfileRequest,
    request: Request,
    principal: IdentityPrincipal = Depends(require_authenticated),
    service: IdentityService = Depends(get_identity_service),
) -> UserResponse:
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="no profile fields supplied")
    try:
        updated = UserResponse.from_user(service.update_own_profile(actor=principal, **changes))
        service.record_activity(
            user_id=principal.user_id,
            username=principal.username,
            action="profile_update",
            module="个人中心",
            detail=f"修改资料：{'、'.join(sorted(changes))}",
            ip_address=_client_ip(request),
        )
        return updated
    except SelfEditForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except UserNotFound:
        raise HTTPException(status_code=404, detail="user not found") from None


@router.get("/me/activity", response_model=list[ActivityResponse])
def list_my_activity(
    limit: int = Query(default=50, ge=1, le=200),
    principal: IdentityPrincipal = Depends(require_authenticated),
    service: IdentityService = Depends(get_identity_service),
) -> list[ActivityResponse]:
    return [
        ActivityResponse.from_activity(item)
        for item in service.list_own_activity(actor=principal, limit=limit)
    ]


@router.get("/me/preferences", response_model=PreferencesResponse)
def get_my_preferences(
    principal: IdentityPrincipal = Depends(require_authenticated),
    service: IdentityService = Depends(get_identity_service),
) -> PreferencesResponse:
    return PreferencesResponse.from_preferences(service.get_own_preferences(actor=principal))


@router.put("/me/preferences", response_model=PreferencesResponse)
def update_my_preferences(
    payload: UpdatePreferencesRequest,
    request: Request,
    principal: IdentityPrincipal = Depends(require_authenticated),
    service: IdentityService = Depends(get_identity_service),
) -> PreferencesResponse:
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="no preference fields supplied")
    try:
        updated = service.update_own_preferences(actor=principal, **changes)
        service.record_activity(
            user_id=principal.user_id,
            username=principal.username,
            action="preference_update",
            module="个人中心",
            detail=f"修改偏好：{'、'.join(sorted(changes))}",
            ip_address=_client_ip(request),
        )
    except InvalidPreference as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except UserNotFound:
        raise HTTPException(status_code=404, detail="user not found") from None
    return PreferencesResponse.from_preferences(updated)


@router.get("/me/sessions", response_model=list[SessionResponse])
def list_my_sessions(
    principal: IdentityPrincipal = Depends(require_authenticated),
    service: IdentityService = Depends(get_identity_service),
) -> list[SessionResponse]:
    return [
        SessionResponse.from_session(item, current_session_id=principal.session_id)
        for item in service.list_own_sessions(actor=principal)
    ]


@router.delete("/me/sessions/{session_id}", response_model=MessageResponse)
def revoke_my_session(
    session_id: str,
    response: Response,
    principal: IdentityPrincipal = Depends(require_authenticated),
    service: IdentityService = Depends(get_identity_service),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    try:
        service.revoke_own_session(actor=principal, session_id=session_id)
    except SessionNotFound:
        raise HTTPException(status_code=404, detail="session not found") from None
    if session_id == principal.session_id:
        response.delete_cookie(settings.auth_cookie_name, path="/", samesite="lax")
        return MessageResponse(detail="current session signed out")
    return MessageResponse(detail="session signed out")


@router.post("/me/sessions/revoke-others", response_model=RevokeSessionsResponse)
def revoke_my_other_sessions(
    request: Request,
    principal: IdentityPrincipal = Depends(require_authenticated),
    service: IdentityService = Depends(get_identity_service),
) -> RevokeSessionsResponse:
    revoked = service.revoke_other_sessions(actor=principal)
    service.record_activity(
        user_id=principal.user_id,
        username=principal.username,
        action="session_revoke",
        module="账号安全",
        detail=f"注销其他会话 {revoked} 个",
        ip_address=_client_ip(request),
    )
    return RevokeSessionsResponse(revoked=revoked, detail=f"signed out {revoked} other session(s)")


@router.post("/logout", response_model=MessageResponse)
def logout(
    request: Request,
    response: Response,
    service: IdentityService = Depends(get_identity_service),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    require_trusted_origin(request, settings)
    service.logout(request.cookies.get(settings.auth_cookie_name))
    response.delete_cookie(
        settings.auth_cookie_name,
        path="/",
        samesite="lax",
        secure=settings.auth_cookie_secure,
        httponly=True,
    )
    return MessageResponse(detail="signed out")


@router.post("/change-password", response_model=MessageResponse)
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    principal: IdentityPrincipal = Depends(require_authenticated),
    service: IdentityService = Depends(get_identity_service),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    ip_address = _client_ip(request)
    try:
        service.change_password(
            actor=principal,
            current_password=payload.current_password,
            new_password=payload.new_password,
        )
    except InvalidCredentials:
        service.record_activity(
            user_id=principal.user_id,
            username=principal.username,
            action="password_change",
            module="账号安全",
            outcome="denied",
            detail="修改密码失败：当前密码错误",
            ip_address=ip_address,
        )
        raise HTTPException(status_code=401, detail="invalid username or password") from None
    service.record_activity(
        user_id=principal.user_id,
        username=principal.username,
        action="password_change",
        module="账号安全",
        detail="修改密码，已注销全部会话",
        ip_address=ip_address,
    )
    response.delete_cookie(settings.auth_cookie_name, path="/", samesite="lax")
    return MessageResponse(detail="password changed; sign in again")


@admin_router.get("", response_model=UserDirectoryResponse)
def list_users(
    status_filter: Literal["ALL", "ACTIVE", "DISABLED", "ARCHIVED"] = Query(
        default="ALL", alias="status"
    ),
    query: str = Query(default="", alias="q", max_length=128),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    principal: AuthorizationContext = Depends(require_user_read),
    service: IdentityService = Depends(get_identity_service),
) -> UserDirectoryResponse:
    statuses = (
        (UserStatus.ACTIVE, UserStatus.DISABLED)
        if status_filter == "ALL"
        else (UserStatus(status_filter),)
    )
    directory = service.list_user_directory(
        actor=principal,
        statuses=statuses,
        query=query,
        page=page,
        page_size=page_size,
    )
    role_by_id = {role.role_id: role for role in service.store.roles.list_roles()}
    assignments_by_user = service.store.roles.list_user_role_assignments_for_users(
        [user.user_id for user in directory.users]
    )
    active_manager_ids = set(service.store.roles.active_platform_manager_ids())
    return UserDirectoryResponse(
        items=[
            _directory_item(
                user,
                actor_user_id=principal.user_id,
                last_platform_manager=(
                    user.user_id in active_manager_ids and len(active_manager_ids) <= 1
                ),
                roles=tuple(
                    role_by_id[item.role_id]
                    for item in assignments_by_user.get(user.user_id, ())
                    if item.role_id in role_by_id
                ),
            )
            for user in directory.users
        ],
        total=directory.total,
        page=directory.page,
        page_size=directory.page_size,
        status_counts=UserStatusCountsResponse(
            active=directory.status_counts[UserStatus.ACTIVE],
            disabled=directory.status_counts[UserStatus.DISABLED],
            archived=directory.status_counts[UserStatus.ARCHIVED],
        ),
        active_admin_count=directory.active_admin_count,
        locked_count=directory.locked_count,
    )


@admin_router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: CreateUserRequest,
    principal: AuthorizationContext = Depends(require_user_create),
    service: IdentityService = Depends(get_identity_service),
) -> UserResponse:
    try:
        user = service.create_user(actor=principal, **payload.model_dump())
    except DuplicateUsername:
        raise HTTPException(status_code=409, detail="username already exists") from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    return UserResponse.from_user(user)


@admin_router.patch("/{user_id}", response_model=UserResponse)
def update_user(
    user_id: str,
    payload: UpdateUserRequest,
    principal: AuthorizationContext = Depends(require_user_edit),
    service: IdentityService = Depends(get_identity_service),
) -> UserResponse:
    changes = payload.model_dump(exclude_unset=True)
    if "role" in changes:
        enforce_capability(principal, "identity.role.assign")
    try:
        return UserResponse.from_user(
            service.update_user(actor=principal, user_id=user_id, **changes)
        )
    except IdentityApiErrors as exc:
        raise _http_error(exc) from None


@admin_router.post("/{user_id}/deactivate", response_model=UserResponse)
def deactivate_user(
    user_id: str,
    payload: LifecycleActionRequest,
    request: Request,
    principal: AuthorizationContext = Depends(require_user_deactivate),
    service: IdentityService = Depends(get_identity_service),
) -> UserResponse:
    try:
        return UserResponse.from_user(
            service.deactivate_user(
                actor=principal,
                user_id=user_id,
                reason=payload.reason,
                ip_address=_client_ip(request),
            )
        )
    except IdentityApiErrors as exc:
        _record_lifecycle_denial(
            service, principal, request, user_id=user_id, action="USER_DEACTIVATE_DENIED", exc=exc
        )
        raise _http_error(exc) from None


@admin_router.post("/{user_id}/reactivate", response_model=UserResponse)
def reactivate_user(
    user_id: str,
    payload: LifecycleActionRequest,
    request: Request,
    principal: AuthorizationContext = Depends(require_user_reactivate),
    service: IdentityService = Depends(get_identity_service),
) -> UserResponse:
    try:
        return UserResponse.from_user(
            service.reactivate_user(
                actor=principal,
                user_id=user_id,
                reason=payload.reason,
                ip_address=_client_ip(request),
            )
        )
    except IdentityApiErrors as exc:
        _record_lifecycle_denial(
            service, principal, request, user_id=user_id, action="USER_REACTIVATE_DENIED", exc=exc
        )
        raise _http_error(exc) from None


@admin_router.post("/{user_id}/archive", response_model=UserResponse)
def archive_user(
    user_id: str,
    payload: LifecycleActionRequest,
    request: Request,
    principal: AuthorizationContext = Depends(require_user_archive),
    service: IdentityService = Depends(get_identity_service),
) -> UserResponse:
    try:
        return UserResponse.from_user(
            service.archive_user(
                actor=principal,
                user_id=user_id,
                reason=payload.reason,
                ip_address=_client_ip(request),
            )
        )
    except IdentityApiErrors as exc:
        _record_lifecycle_denial(
            service, principal, request, user_id=user_id, action="USER_ARCHIVE_DENIED", exc=exc
        )
        raise _http_error(exc) from None


@admin_router.post("/{user_id}/restore", response_model=UserResponse)
def restore_user(
    user_id: str,
    payload: LifecycleActionRequest,
    request: Request,
    principal: AuthorizationContext = Depends(require_user_restore),
    service: IdentityService = Depends(get_identity_service),
) -> UserResponse:
    try:
        return UserResponse.from_user(
            service.restore_user(
                actor=principal,
                user_id=user_id,
                reason=payload.reason,
                ip_address=_client_ip(request),
            )
        )
    except IdentityApiErrors as exc:
        _record_lifecycle_denial(
            service, principal, request, user_id=user_id, action="USER_RESTORE_DENIED", exc=exc
        )
        raise _http_error(exc) from None


@admin_router.get(
    "/{user_id}/purge-eligibility",
    response_model=PurgeEligibilityResponse,
)
def purge_eligibility(
    user_id: str,
    principal: AuthorizationContext = Depends(require_user_purge),
    service: IdentityService = Depends(get_identity_service),
) -> PurgeEligibilityResponse:
    try:
        return PurgeEligibilityResponse.from_domain(
            service.check_purge_eligibility(actor=principal, user_id=user_id)
        )
    except IdentityApiErrors as exc:
        raise _http_error(exc) from None


@admin_router.delete("/{user_id}", response_model=PurgeResultResponse)
def purge_user(
    user_id: str,
    payload: PurgeUserRequest,
    request: Request,
    principal: AuthorizationContext = Depends(require_user_purge),
    service: IdentityService = Depends(get_identity_service),
) -> PurgeResultResponse:
    try:
        return PurgeResultResponse.from_domain(
            service.purge_user(
                actor=principal,
                user_id=user_id,
                username_confirmation=payload.username_confirmation,
                reason=payload.reason,
                ip_address=_client_ip(request),
            )
        )
    except IdentityApiErrors as exc:
        _record_lifecycle_denial(
            service, principal, request, user_id=user_id, action="USER_PURGE_DENIED", exc=exc
        )
        raise _http_error(exc) from None


@admin_router.post("/{user_id}/reset-password", response_model=UserResponse)
def reset_password(
    user_id: str,
    payload: ResetPasswordRequest,
    principal: AuthorizationContext = Depends(require_user_reset_password),
    service: IdentityService = Depends(get_identity_service),
) -> UserResponse:
    try:
        return UserResponse.from_user(
            service.reset_password(
                actor=principal,
                user_id=user_id,
                new_password=payload.new_password,
            )
        )
    except IdentityApiErrors as exc:
        raise _http_error(exc) from None


IdentityApiErrors = (
    AdministratorRequired,
    LastAdminRequired,
    SelfDeactivationForbidden,
    LifecycleTransitionForbidden,
    PurgeBlocked,
    PurgeConfirmationMismatch,
    UserNotFound,
)


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, UserNotFound):
        return HTTPException(status_code=404, detail="user not found")
    if isinstance(exc, AdministratorRequired):
        return HTTPException(status_code=403, detail="administrator role required")
    if isinstance(exc, LifecycleTransitionForbidden):
        return HTTPException(
            status_code=409,
            detail={"code": exc.code, "message": str(exc)},
        )
    if isinstance(exc, PurgeBlocked):
        eligibility = PurgeEligibilityResponse.from_domain(exc.eligibility)
        return HTTPException(
            status_code=409,
            detail={
                "code": "PURGE_BLOCKED",
                "message": str(exc),
                "eligibility": eligibility.model_dump(mode="json"),
            },
        )
    if isinstance(exc, PurgeConfirmationMismatch):
        return HTTPException(
            status_code=409,
            detail={"code": "PURGE_CONFIRMATION_MISMATCH", "message": str(exc)},
        )
    return HTTPException(status_code=409, detail=str(exc))


def _record_lifecycle_denial(
    service: IdentityService,
    principal: IdentityPrincipal | AuthorizationContext,
    request: Request,
    *,
    user_id: str,
    action: str,
    exc: Exception,
) -> None:
    code = getattr(exc, "code", type(exc).__name__)
    service.record_activity(
        user_id=principal.user_id,
        username=(
            principal.actor_username
            if isinstance(principal, AuthorizationContext)
            else principal.username
        ),
        action=action,
        module="人员管理",
        outcome="denied",
        detail=str(code)[:64],
        ip_address=_client_ip(request),
        actor_user_id=principal.user_id,
        metadata={"target_user_id": user_id, "error_code": str(code)},
    )


def _directory_item(
    user: StoredUser,
    *,
    actor_user_id: str,
    last_platform_manager: bool,
    roles: tuple,
) -> UserDirectoryItemResponse:
    current_user = user.user_id == actor_user_id
    last_admin = last_platform_manager

    def availability(allowed: bool, reason: str | None = None) -> UserActionAvailability:
        return UserActionAvailability(allowed=allowed, reason=None if allowed else reason)

    status_value = user.status
    actions = {
        "edit": availability(status_value is not UserStatus.ARCHIVED, "归档账号需先恢复"),
        "reset_password": availability(
            status_value is not UserStatus.ARCHIVED,
            "归档账号需先恢复",
        ),
        "deactivate": availability(
            status_value is UserStatus.ACTIVE and not current_user and not last_admin,
            "这是当前登录账号"
            if current_user
            else "这是最后一个有效平台管理员"
            if last_admin
            else "当前状态不可停用",
        ),
        "reactivate": availability(
            status_value is UserStatus.DISABLED,
            "只有已停用账号可以重新启用",
        ),
        "archive": availability(
            status_value in {UserStatus.ACTIVE, UserStatus.DISABLED}
            and not current_user
            and not last_admin,
            "这是当前登录账号"
            if current_user
            else "这是最后一个有效平台管理员"
            if last_admin
            else "当前状态不可归档",
        ),
        "restore": availability(
            status_value is UserStatus.ARCHIVED,
            "只有已归档账号可以恢复",
        ),
        "purge": availability(
            status_value is UserStatus.ARCHIVED and not current_user,
            "这是当前登录账号" if current_user else "账号必须先归档",
        ),
    }
    return UserDirectoryItemResponse(
        **UserResponse.from_user(user).model_dump(),
        roles=[RoleReferenceResponse.from_domain(role) for role in roles],
        actions=actions,
    )
