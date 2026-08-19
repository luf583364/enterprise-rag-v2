"""Framework-neutral persistence port for canonical departments."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from app.domain.identity.departments import (
    Department,
    DepartmentReference,
    DepartmentStatus,
    UserDepartmentMembership,
)


class DepartmentMembershipStorePort(Protocol):
    def create_department(
        self,
        *,
        department_code: str,
        display_name: str,
        created_by: str,
        department_id: str | None = None,
        status: DepartmentStatus = DepartmentStatus.ACTIVE,
        now: datetime | None = None,
    ) -> Department: ...

    def list_departments(
        self, *, status: DepartmentStatus | None = None
    ) -> tuple[Department, ...]: ...

    def update_department(
        self,
        department_id: str,
        *,
        expected_revision: int,
        updated_by: str,
        department_code: str | None = None,
        display_name: str | None = None,
        status: DepartmentStatus | None = None,
        now: datetime | None = None,
    ) -> Department | None: ...

    def set_primary_department(
        self,
        *,
        user_id: str,
        department_id: str,
        updated_by: str,
        now: datetime | None = None,
    ) -> UserDepartmentMembership: ...

    def clear_primary_department(
        self,
        *,
        user_id: str,
        updated_by: str,
        now: datetime | None = None,
    ) -> UserDepartmentMembership | None: ...

    def get_assigned_primary_department(self, user_id: str) -> DepartmentReference | None: ...

    def get_primary_department(self, user_id: str) -> DepartmentReference | None: ...

    def list_memberships(self, user_id: str) -> tuple[UserDepartmentMembership, ...]: ...
