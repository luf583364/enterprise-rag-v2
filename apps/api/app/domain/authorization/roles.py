"""Domain contracts for persisted roles and effective role authorization."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from typing import Literal

RoleLifecycleOperation = Literal["archive", "restore", "delete"]


class RoleType(str, Enum):
    BUILTIN = "BUILTIN"
    CUSTOM = "CUSTOM"


class RoleStatus(str, Enum):
    ACTIVE = "ACTIVE"
    DISABLED = "DISABLED"


@dataclass(frozen=True, slots=True)
class Role:
    role_id: str
    key: str
    name: str
    description: str
    role_type: RoleType
    status: RoleStatus
    protected: bool
    version: int
    created_by: str
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None = None
    deleted_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class RoleCapability:
    role_id: str
    capability_key: str
    assigned_by: str
    assigned_at: datetime


@dataclass(frozen=True, slots=True)
class UserRoleAssignment:
    assignment_id: str
    user_id: str
    role_id: str
    valid_from: datetime | None
    valid_until: datetime | None
    assigned_by: str
    reason: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ResolvedRoleAuthorization:
    roles: tuple[Role, ...]
    capability_keys: frozenset[str]
    authorization_revision: int

    @property
    def role_keys(self) -> tuple[str, ...]:
        return tuple(role.key for role in self.roles)


def assignment_is_effective(
    assignment: UserRoleAssignment,
    role: Role,
    user_status: object,
    now: datetime,
) -> bool:
    """Return the formal, fail-closed assignment validity decision."""

    status_value = getattr(user_status, "value", user_status)
    if (
        str(status_value) != "ACTIVE"
        or role.status is not RoleStatus.ACTIVE
        or role.archived_at is not None
        or role.deleted_at is not None
    ):
        return False
    current = _utc(now)
    if assignment.valid_from is not None and current < _utc(assignment.valid_from):
        return False
    return assignment.valid_until is None or current < _utc(assignment.valid_until)


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
