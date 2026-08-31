"""Identity domain types kept independent from HTTP and database dialects."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any, Literal

from app.domain.identity.departments import DepartmentReference


class UserRole(str, Enum):
    ADMIN = "admin"
    ANALYST = "analyst"
    VIEWER = "viewer"


class UserStatus(str, Enum):
    ACTIVE = "ACTIVE"
    DISABLED = "DISABLED"
    ARCHIVED = "ARCHIVED"


@dataclass(frozen=True, slots=True)
class StoredUser:
    user_id: str
    username: str
    display_name: str
    email: str | None
    department: str | None
    role: UserRole
    password_hash: str
    is_active: bool
    must_change_password: bool
    failed_login_count: int
    locked_until: datetime | None
    last_login_at: datetime | None
    created_at: datetime
    updated_at: datetime
    created_by: str | None
    phone: str | None = None
    position: str | None = None
    timezone: str = "Asia/Shanghai"
    language: str = "zh-CN"
    primary_department_id: str | None = None
    primary_department: DepartmentReference | None = None
    status: UserStatus = UserStatus.ACTIVE
    status_changed_at: datetime | None = None
    status_changed_by: str | None = None


@dataclass(frozen=True, slots=True)
class StoredSession:
    session_id: str
    user_id: str
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    last_seen_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class UserActivity:
    activity_id: int
    user_id: str
    username: str
    action: str
    module: str
    outcome: str
    detail: str
    ip_address: str | None
    created_at: datetime
    actor_user_id: str | None = None
    previous_status: UserStatus | None = None
    new_status: UserStatus | None = None
    reason: str | None = None
    metadata: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class UserPreferences:
    """Defaults match the behaviour a user gets before they ever save, so an
    absent row and a freshly created row are indistinguishable to callers."""

    user_id: str
    default_kb_id: str | None = None
    page_size: int = 20
    streaming_output: bool = True
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class IdentityPrincipal:
    user_id: str
    username: str
    display_name: str
    email: str | None
    department: str | None
    role: UserRole
    must_change_password: bool
    session_id: str
    expires_at: datetime
    credential_kind: Literal["auth_session", "legacy_api_key"] = "auth_session"
    primary_department_id: str | None = None
    primary_department: DepartmentReference | None = None
    status: UserStatus = UserStatus.ACTIVE


@dataclass(frozen=True, slots=True)
class PurgeBlocker:
    code: str
    message: str
    count: int | None = None
    transferable: bool = False


@dataclass(frozen=True, slots=True)
class PurgeEligibility:
    eligible: bool
    target_user_id: str
    current_status: UserStatus
    blockers: tuple[PurgeBlocker, ...]


@dataclass(frozen=True, slots=True)
class UserDirectory:
    users: tuple[StoredUser, ...]
    total: int
    page: int
    page_size: int
    status_counts: dict[UserStatus, int]
    active_admin_count: int
    locked_count: int


@dataclass(frozen=True, slots=True)
class PurgeResult:
    target_user_id: str
    audit_activity_id: int


@dataclass(frozen=True, slots=True)
class LifecycleAvailability:
    allowed: bool
    code: str | None = None
    reason: str | None = None


def normalize_username(value: str) -> str:
    return str(value or "").strip().casefold()
