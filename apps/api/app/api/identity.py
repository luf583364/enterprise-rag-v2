"""Username/password login and administrator user-management routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from app.api.auth import (
    get_identity_service,
    require_admin,
    require_authenticated,
)
from app.application.identity_service import (
    AdministratorRequired,
    DuplicateUsername,
    IdentityService,
    InvalidCredentials,
    LastAdminRequired,
    SelfDeactivationForbidden,
    InvalidPreference,
    SelfEditForbidden,
    SessionNotFound,
    UserNotFound,
)
from app.core.config import Settings, get_settings
from app.domain.identity.models import IdentityPrincipal
from app.schemas.identity import (
    ChangePasswordRequest,
    CreateUserRequest,
    LoginRequest,
    LoginResponse,
    ActivityResponse,
    MessageResponse,
    PreferencesResponse,
    ResetPasswordRequest,
    RevokeSessionsResponse,
    SessionResponse,
    UpdateOwnProfileRequest,
    UpdatePreferencesRequest,
    UpdateUserRequest,
    UserResponse,
)


def _client_ip(request: Request) -> str | None:
    """Trust the first X-Forwarded-For hop when present (the app sits behind a
    reverse proxy in deployment), else the direct peer."""

    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64] or None
    return request.client.host[:64] if request.client else None


router = APIRouter(prefix="/api/auth", tags=["identity"])
admin_router = APIRouter(prefix="/api/admin/users", tags=["identity-admin"])


@router.post("/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    service: IdentityService = Depends(get_identity_service),
    settings: Settings = Depends(get_settings),
) -> LoginResponse:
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
    service.logout(request.cookies.get(settings.auth_cookie_name))
    response.delete_cookie(settings.auth_cookie_name, path="/", samesite="lax")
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


@admin_router.get("", response_model=list[UserResponse])
def list_users(
    principal: IdentityPrincipal = Depends(require_admin),
    service: IdentityService = Depends(get_identity_service),
) -> list[UserResponse]:
    return [UserResponse.from_user(user) for user in service.list_users(actor=principal)]


@admin_router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: CreateUserRequest,
    principal: IdentityPrincipal = Depends(require_admin),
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
    principal: IdentityPrincipal = Depends(require_admin),
    service: IdentityService = Depends(get_identity_service),
) -> UserResponse:
    changes = payload.model_dump(exclude_unset=True)
    try:
        return UserResponse.from_user(
            service.update_user(actor=principal, user_id=user_id, **changes)
        )
    except IdentityApiErrors as exc:
        raise _http_error(exc) from None


@admin_router.delete("/{user_id}", response_model=UserResponse)
def deactivate_user(
    user_id: str,
    principal: IdentityPrincipal = Depends(require_admin),
    service: IdentityService = Depends(get_identity_service),
) -> UserResponse:
    try:
        return UserResponse.from_user(service.deactivate_user(actor=principal, user_id=user_id))
    except IdentityApiErrors as exc:
        raise _http_error(exc) from None


@admin_router.post("/{user_id}/reset-password", response_model=UserResponse)
def reset_password(
    user_id: str,
    payload: ResetPasswordRequest,
    principal: IdentityPrincipal = Depends(require_admin),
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
    UserNotFound,
)


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, UserNotFound):
        return HTTPException(status_code=404, detail="user not found")
    if isinstance(exc, AdministratorRequired):
        return HTTPException(status_code=403, detail="administrator role required")
    return HTTPException(status_code=409, detail=str(exc))
