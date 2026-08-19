"""Canonical department and user-membership domain contracts for P0."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class DepartmentStatus(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class MembershipStatus(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


@dataclass(frozen=True, slots=True)
class Department:
    department_id: str
    department_code: str
    display_name: str
    status: DepartmentStatus
    revision: int
    created_at: datetime
    updated_at: datetime
    created_by: str
    updated_by: str


@dataclass(frozen=True, slots=True)
class DepartmentReference:
    """Safe canonical department projection for identity responses."""

    department_id: str
    department_code: str
    display_name: str
    status: DepartmentStatus


@dataclass(frozen=True, slots=True)
class UserDepartmentMembership:
    membership_id: str
    user_id: str
    department_id: str
    is_primary: bool
    status: MembershipStatus
    revision: int
    created_at: datetime
    updated_at: datetime
    created_by: str
    updated_by: str


class DepartmentIdentityError(ValueError):
    """Typed, safe failure emitted by the canonical department boundary."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class DepartmentCodeConflictError(DepartmentIdentityError):
    def __init__(self) -> None:
        super().__init__("department_code_conflict")


class DepartmentRevisionConflictError(DepartmentIdentityError):
    def __init__(self) -> None:
        super().__init__("department_revision_conflict")


class DepartmentNotFoundError(DepartmentIdentityError):
    def __init__(self) -> None:
        super().__init__("department_not_found")


class DepartmentUnavailableError(DepartmentIdentityError):
    def __init__(self) -> None:
        super().__init__("department_inactive")


class UserNotFoundError(DepartmentIdentityError):
    def __init__(self) -> None:
        super().__init__("user_not_found")


class DepartmentMembershipIntegrityError(DepartmentIdentityError):
    pass


def normalize_department_code(value: str) -> str:
    normalized = str(value or "").strip().casefold()
    if not normalized:
        raise ValueError("department_code_required")
    return normalized


def normalize_department_display_name(value: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError("department_display_name_required")
    return normalized
