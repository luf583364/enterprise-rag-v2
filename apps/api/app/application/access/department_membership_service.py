"""Administrator-only management of canonical departments and memberships."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.identity.departments import (
    Department,
    DepartmentReference,
    DepartmentStatus,
    MembershipStatus,
    MembershipType,
    UserDepartmentMembership,
)
from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.identity.ports import DepartmentMembershipStorePort


class DepartmentAdministrationForbidden(PermissionError):
    """The caller is not a current browser-session administrator."""


@dataclass(frozen=True, slots=True)
class PrimaryDepartmentAssignment:
    user_id: str
    primary_department: DepartmentReference | None
    membership: UserDepartmentMembership | None


class DepartmentMembershipService:
    def __init__(self, store: DepartmentMembershipStorePort) -> None:
        self.store = store

    def create_department(
        self,
        *,
        actor: AuthorizationContext,
        department_code: str,
        display_name: str,
        status: DepartmentStatus = DepartmentStatus.ACTIVE,
        parent_id: str | None = None,
        sort_order: int = 0,
    ) -> Department:
        self._require_session_capability(actor, "identity.department.manage")
        return self.store.create_department(
            department_code=department_code,
            display_name=display_name,
            status=status,
            parent_id=parent_id,
            sort_order=sort_order,
            created_by=actor.actor_id,
        )

    def list_departments(
        self,
        *,
        actor: AuthorizationContext,
        status: DepartmentStatus | None = None,
    ) -> tuple[Department, ...]:
        self._require_session_capability(actor, "identity.department.read")
        return self.store.list_departments(status=status)

    def update_department(
        self,
        department_id: str,
        *,
        actor: AuthorizationContext,
        expected_revision: int,
        department_code: str | None = None,
        display_name: str | None = None,
        status: DepartmentStatus | None = None,
        parent_id: str | None = None,
        set_parent: bool = False,
        sort_order: int | None = None,
    ) -> Department:
        self._require_session_capability(actor, "identity.department.manage")
        updated = self.store.update_department(
            department_id,
            expected_revision=expected_revision,
            department_code=department_code,
            display_name=display_name,
            status=status,
            parent_id=parent_id,
            set_parent=set_parent,
            sort_order=sort_order,
            updated_by=actor.actor_id,
        )
        if updated is None:  # pragma: no cover - concrete stores return a typed error
            from app.domain.identity.departments import DepartmentNotFoundError

            raise DepartmentNotFoundError()
        return updated

    def set_primary_department(
        self,
        *,
        actor: AuthorizationContext,
        user_id: str,
        department_id: str,
    ) -> PrimaryDepartmentAssignment:
        self._require_session_capability(actor, "identity.department.assign")
        membership = self.store.set_primary_department(
            user_id=user_id,
            department_id=department_id,
            updated_by=actor.actor_id,
        )
        return PrimaryDepartmentAssignment(
            user_id=user_id,
            primary_department=self.store.get_assigned_primary_department(user_id),
            membership=membership,
        )

    def clear_primary_department(
        self,
        *,
        actor: AuthorizationContext,
        user_id: str,
    ) -> PrimaryDepartmentAssignment:
        self._require_session_capability(actor, "identity.department.assign")
        membership = self.store.clear_primary_department(
            user_id=user_id,
            updated_by=actor.actor_id,
        )
        return PrimaryDepartmentAssignment(
            user_id=user_id,
            primary_department=None,
            membership=membership,
        )

    def list_memberships(
        self, *, actor: AuthorizationContext, user_id: str
    ) -> tuple[UserDepartmentMembership, ...]:
        self._require_session_capability(actor, "identity.department.read")
        return self.store.list_memberships(user_id)

    def list_effective_memberships(
        self, *, actor: AuthorizationContext, user_id: str
    ) -> tuple[UserDepartmentMembership, ...]:
        self._require_session_capability(actor, "identity.department.read")
        return self.store.list_effective_memberships(user_id)

    def assign_membership(
        self,
        *,
        actor: AuthorizationContext,
        user_id: str,
        department_id: str,
        membership_type: MembershipType,
        access_enabled: bool,
        valid_from=None,
        valid_until=None,
        assign_reason: str,
    ) -> UserDepartmentMembership:
        self._require_session_capability(actor, "identity.department.assign")
        return self.store.assign_membership(
            user_id=user_id,
            department_id=department_id,
            membership_type=membership_type,
            access_enabled=access_enabled,
            valid_from=valid_from,
            valid_until=valid_until,
            assigned_by=actor.actor_id,
            assign_reason=assign_reason,
        )

    def update_membership(
        self,
        membership_id: str,
        *,
        actor: AuthorizationContext,
        expected_revision: int,
        membership_type: MembershipType | None = None,
        access_enabled: bool | None = None,
        status: MembershipStatus | None = None,
        valid_from=None,
        valid_until=None,
        valid_from_set: bool = False,
        valid_until_set: bool = False,
        assign_reason: str | None = None,
    ) -> UserDepartmentMembership:
        self._require_session_capability(actor, "identity.department.assign")
        updated = self.store.update_membership(
            membership_id,
            expected_revision=expected_revision,
            updated_by=actor.actor_id,
            membership_type=membership_type,
            access_enabled=access_enabled,
            status=status,
            valid_from=valid_from,
            valid_until=valid_until,
            valid_from_set=valid_from_set,
            valid_until_set=valid_until_set,
            assign_reason=assign_reason,
        )
        if updated is None:
            from app.domain.identity.departments import DepartmentMembershipNotFoundError

            raise DepartmentMembershipNotFoundError()
        return updated

    def revoke_membership(
        self,
        membership_id: str,
        *,
        actor: AuthorizationContext,
        expected_revision: int,
        reason: str,
    ) -> UserDepartmentMembership:
        self._require_session_capability(actor, "identity.department.assign")
        revoked = self.store.revoke_membership(
            membership_id,
            expected_revision=expected_revision,
            updated_by=actor.actor_id,
            reason=reason,
        )
        if revoked is None:
            from app.domain.identity.departments import DepartmentMembershipNotFoundError

            raise DepartmentMembershipNotFoundError()
        return revoked

    @staticmethod
    def _require_session_capability(actor: AuthorizationContext, capability: str) -> None:
        if actor.credential_kind != "auth_session" or not actor.has_capability(capability):
            raise DepartmentAdministrationForbidden("session Capability required")
