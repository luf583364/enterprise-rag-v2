"""HTTP contracts for account authentication and administrator user management."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.authorization.roles import RoleType
from app.domain.identity.models import (
    IdentityPrincipal,
    PurgeEligibility,
    PurgeResult,
    StoredSession,
    StoredUser,
    UserActivity,
    UserPreferences,
    UserRole,
    UserStatus,
)
from app.schemas.departments import DepartmentReferenceResponse
from app.schemas.authorization import RoleReferenceResponse


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class UserResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    user_id: str
    username: str
    display_name: str
    email: str | None = None
    department: str | None = None
    primary_department_id: str | None = None
    primary_department: DepartmentReferenceResponse | None = None
    phone: str | None = None
    position: str | None = None
    timezone: str = "Asia/Shanghai"
    language: str = "zh-CN"
    role: UserRole
    status: UserStatus = UserStatus.ACTIVE
    is_active: bool = True
    status_changed_at: datetime | None = None
    status_changed_by: str | None = None
    must_change_password: bool = False
    failed_login_count: int = 0
    locked_until: datetime | None = None
    last_login_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @classmethod
    def from_user(cls, user: StoredUser) -> "UserResponse":
        return cls(
            user_id=user.user_id,
            username=user.username,
            display_name=user.display_name,
            email=user.email,
            department=user.department,
            primary_department_id=user.primary_department_id,
            primary_department=(
                DepartmentReferenceResponse.from_domain(user.primary_department)
                if user.primary_department is not None
                else None
            ),
            phone=user.phone,
            position=user.position,
            timezone=user.timezone,
            language=user.language,
            role=user.role,
            status=user.status,
            is_active=user.status is UserStatus.ACTIVE,
            status_changed_at=user.status_changed_at,
            status_changed_by=user.status_changed_by,
            must_change_password=user.must_change_password,
            failed_login_count=user.failed_login_count,
            locked_until=user.locked_until,
            last_login_at=user.last_login_at,
            created_at=user.created_at,
            updated_at=user.updated_at,
        )

    @classmethod
    def from_principal(cls, principal: IdentityPrincipal) -> "UserResponse":
        return cls(
            user_id=principal.user_id,
            username=principal.username,
            display_name=principal.display_name,
            email=principal.email,
            department=principal.department,
            primary_department_id=principal.primary_department_id,
            primary_department=(
                DepartmentReferenceResponse.from_domain(principal.primary_department)
                if principal.primary_department is not None
                else None
            ),
            role=principal.role,
            status=principal.status,
            is_active=principal.status is UserStatus.ACTIVE,
            must_change_password=principal.must_change_password,
        )


class LoginResponse(BaseModel):
    user: UserResponse


class AccessContextRoleResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    key: str
    name: str
    type: RoleType


class AccessContextResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    user_id: str
    status: UserStatus
    roles: list[AccessContextRoleResponse]
    capabilities: list[str]
    authorization_revision: int

    @classmethod
    def from_domain(cls, context: AuthorizationContext) -> "AccessContextResponse":
        return cls(
            user_id=context.actor_id,
            status=context.user_status,
            roles=(
                [
                    AccessContextRoleResponse(
                        key=role.key,
                        name=role.name,
                        type=role.role_type,
                    )
                    for role in context.role_details
                ]
                if context.role_details
                else [
                    AccessContextRoleResponse(
                        key=key,
                        name={
                            "admin": "管理员",
                            "analyst": "分析人员",
                            "viewer": "只读用户",
                        }.get(key, key),
                        type=RoleType.BUILTIN,
                    )
                    for key in context.role_keys
                ]
            ),
            capabilities=sorted(context.capability_keys),
            authorization_revision=context.authorization_revision,
        )


class MessageResponse(BaseModel):
    ok: bool = True
    detail: str = ""


class CreateUserRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=64)
    display_name: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=10, max_length=128)
    role: UserRole = UserRole.VIEWER
    email: str | None = Field(default=None, max_length=254)

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str | None) -> str | None:
        normalized = str(value or "").strip()
        if not normalized:
            return None
        if "@" not in normalized or normalized.startswith("@") or normalized.endswith("@"):
            raise ValueError("invalid email address")
        return normalized


class UpdateUserRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    role: UserRole | None = None
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=32)
    position: str | None = Field(default=None, max_length=128)


class LifecycleActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=256)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        return value.strip()


class PurgeUserRequest(LifecycleActionRequest):
    username_confirmation: str = Field(min_length=3, max_length=64)


class PurgeBlockerResponse(BaseModel):
    code: str
    message: str
    count: int | None = None
    transferable: bool = False


class PurgeEligibilityResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    eligible: bool
    target_user_id: str
    current_status: UserStatus
    blockers: list[PurgeBlockerResponse]

    @classmethod
    def from_domain(cls, value: PurgeEligibility) -> "PurgeEligibilityResponse":
        return cls(
            eligible=value.eligible,
            target_user_id=value.target_user_id,
            current_status=value.current_status,
            blockers=[
                PurgeBlockerResponse(
                    code=blocker.code,
                    message=blocker.message,
                    count=blocker.count,
                    transferable=blocker.transferable,
                )
                for blocker in value.blockers
            ],
        )


class PurgeResultResponse(BaseModel):
    purged: bool = True
    target_user_id: str
    audit_activity_id: int

    @classmethod
    def from_domain(cls, value: PurgeResult) -> "PurgeResultResponse":
        return cls(
            target_user_id=value.target_user_id,
            audit_activity_id=value.audit_activity_id,
        )


class UserActionAvailability(BaseModel):
    allowed: bool
    reason: str | None = None


class UserDirectoryItemResponse(UserResponse):
    roles: list[RoleReferenceResponse] = Field(default_factory=list)
    actions: dict[str, UserActionAvailability]


class UserStatusCountsResponse(BaseModel):
    active: int
    disabled: int
    archived: int


class UserDirectoryResponse(BaseModel):
    items: list[UserDirectoryItemResponse]
    total: int
    page: int
    page_size: int
    status_counts: UserStatusCountsResponse
    active_admin_count: int
    locked_count: int


class ActivityResponse(BaseModel):
    activity_id: int
    action: str
    module: str
    outcome: str
    detail: str
    ip_address: str | None = None
    created_at: datetime
    actor_user_id: str | None = None
    previous_status: UserStatus | None = None
    new_status: UserStatus | None = None
    reason: str | None = None

    @classmethod
    def from_activity(cls, activity: UserActivity) -> "ActivityResponse":
        return cls(
            activity_id=activity.activity_id,
            action=activity.action,
            module=activity.module,
            outcome=activity.outcome,
            detail=activity.detail,
            ip_address=activity.ip_address,
            created_at=activity.created_at,
            actor_user_id=activity.actor_user_id,
            previous_status=activity.previous_status,
            new_status=activity.new_status,
            reason=activity.reason,
        )


class PreferencesResponse(BaseModel):
    default_kb_id: str | None = None
    page_size: int = 20
    streaming_output: bool = True
    updated_at: datetime | None = None

    @classmethod
    def from_preferences(cls, preferences: UserPreferences) -> "PreferencesResponse":
        return cls(
            default_kb_id=preferences.default_kb_id,
            page_size=preferences.page_size,
            streaming_output=preferences.streaming_output,
            updated_at=preferences.updated_at,
        )


class UpdatePreferencesRequest(BaseModel):
    default_kb_id: str | None = Field(default=None, max_length=64)
    page_size: int | None = Field(default=None, ge=1, le=200)
    streaming_output: bool | None = None


class SessionResponse(BaseModel):
    """A live browser session. `token_hash` is deliberately absent — the digest
    never leaves the server."""

    session_id: str
    created_at: datetime
    expires_at: datetime
    last_seen_at: datetime | None = None
    is_current: bool = False

    @classmethod
    def from_session(cls, session: StoredSession, *, current_session_id: str) -> "SessionResponse":
        return cls(
            session_id=session.session_id,
            created_at=session.created_at,
            expires_at=session.expires_at,
            last_seen_at=session.last_seen_at,
            is_current=session.session_id == current_session_id,
        )


class RevokeSessionsResponse(BaseModel):
    revoked: int
    detail: str


class UpdateOwnProfileRequest(BaseModel):
    """Self-service profile fields. `role`/`is_active` are absent by design —
    privilege changes stay on the administrator routes only."""

    display_name: str | None = Field(default=None, min_length=1, max_length=128)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=32)
    position: str | None = Field(default=None, max_length=128)
    timezone: str | None = Field(default=None, max_length=64)
    language: str | None = Field(default=None, max_length=16)

    @model_validator(mode="before")
    @classmethod
    def reject_legacy_department_edit(cls, value: object) -> object:
        if isinstance(value, dict) and "department" in value:
            raise ValueError("department must be managed by an administrator")
        return value


class ResetPasswordRequest(BaseModel):
    new_password: str = Field(min_length=10, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)
