"""Framework-neutral persistence port for canonical departments."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from app.domain.identity.departments import (
    Department,
    DepartmentReference,
    DepartmentStatus,
    MembershipStatus,
    MembershipType,
    UserDepartmentMembership,
)
from app.domain.identity.resource_authorization import (
    ResourceAuthorizationComparison,
    ResourceAuthorizationPreview,
    ResourceAuthorizationResult,
)


class ResourceAuthorizationStorePort(Protocol):
    """Candidate-only resource authorization read/diagnostic boundary."""

    def resolve(
        self,
        *,
        actor_id: str,
        evaluated_at: datetime | None = None,
    ) -> ResourceAuthorizationResult: ...

    def compare_v1_and_v2(
        self,
        *,
        actor_id: str,
        evaluated_at: datetime | None = None,
    ) -> ResourceAuthorizationComparison: ...

    def preview_grant(
        self,
        *,
        subject_type: str,
        subject_id: str,
        knowledge_base_id: str,
        valid_from: datetime | None,
        valid_until: datetime | None,
        evaluated_at: datetime | None = None,
    ) -> ResourceAuthorizationPreview: ...


class DepartmentMembershipStorePort(Protocol):
    def create_department(
        self,
        *,
        department_code: str,
        display_name: str,
        created_by: str,
        department_id: str | None = None,
        status: DepartmentStatus = DepartmentStatus.ACTIVE,
        parent_id: str | None = None,
        set_parent: bool = False,
        sort_order: int = 0,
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
        parent_id: str | None = None,
        sort_order: int | None = None,
        now: datetime | None = None,
    ) -> Department | None: ...

    def set_primary_department(
        self,
        *,
        user_id: str,
        department_id: str,
        updated_by: str,
        assign_reason: str = "Primary department assigned",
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

    def assign_membership(
        self,
        *,
        user_id: str,
        department_id: str,
        membership_type: MembershipType,
        access_enabled: bool,
        valid_from: datetime | None,
        valid_until: datetime | None,
        assigned_by: str,
        assign_reason: str,
        now: datetime | None = None,
    ) -> UserDepartmentMembership: ...

    def update_membership(
        self,
        membership_id: str,
        *,
        expected_revision: int,
        updated_by: str,
        membership_type: MembershipType | None = None,
        access_enabled: bool | None = None,
        status: MembershipStatus | None = None,
        valid_from: datetime | None = None,
        valid_until: datetime | None = None,
        valid_from_set: bool = False,
        valid_until_set: bool = False,
        assign_reason: str | None = None,
        now: datetime | None = None,
    ) -> UserDepartmentMembership | None: ...

    def revoke_membership(
        self,
        membership_id: str,
        *,
        expected_revision: int,
        updated_by: str,
        reason: str,
        now: datetime | None = None,
    ) -> UserDepartmentMembership | None: ...

    def list_effective_memberships(
        self,
        user_id: str,
        *,
        now: datetime | None = None,
    ) -> tuple[UserDepartmentMembership, ...]: ...
