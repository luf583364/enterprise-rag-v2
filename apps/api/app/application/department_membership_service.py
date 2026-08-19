"""Administrator-only management of canonical departments and memberships."""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.identity.departments import (
    Department,
    DepartmentReference,
    DepartmentStatus,
    UserDepartmentMembership,
)
from app.domain.identity.models import IdentityPrincipal, UserRole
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
        actor: IdentityPrincipal,
        department_code: str,
        display_name: str,
        status: DepartmentStatus = DepartmentStatus.ACTIVE,
    ) -> Department:
        self._require_session_admin(actor)
        return self.store.create_department(
            department_code=department_code,
            display_name=display_name,
            status=status,
            created_by=actor.user_id,
        )

    def list_departments(
        self,
        *,
        actor: IdentityPrincipal,
        status: DepartmentStatus | None = None,
    ) -> tuple[Department, ...]:
        self._require_session_admin(actor)
        return self.store.list_departments(status=status)

    def update_department(
        self,
        department_id: str,
        *,
        actor: IdentityPrincipal,
        expected_revision: int,
        department_code: str | None = None,
        display_name: str | None = None,
        status: DepartmentStatus | None = None,
    ) -> Department:
        self._require_session_admin(actor)
        updated = self.store.update_department(
            department_id,
            expected_revision=expected_revision,
            department_code=department_code,
            display_name=display_name,
            status=status,
            updated_by=actor.user_id,
        )
        if updated is None:  # pragma: no cover - concrete stores return a typed error
            from app.domain.identity.departments import DepartmentNotFoundError

            raise DepartmentNotFoundError()
        return updated

    def set_primary_department(
        self,
        *,
        actor: IdentityPrincipal,
        user_id: str,
        department_id: str,
    ) -> PrimaryDepartmentAssignment:
        self._require_session_admin(actor)
        membership = self.store.set_primary_department(
            user_id=user_id,
            department_id=department_id,
            updated_by=actor.user_id,
        )
        return PrimaryDepartmentAssignment(
            user_id=user_id,
            primary_department=self.store.get_assigned_primary_department(user_id),
            membership=membership,
        )

    def clear_primary_department(
        self,
        *,
        actor: IdentityPrincipal,
        user_id: str,
    ) -> PrimaryDepartmentAssignment:
        self._require_session_admin(actor)
        membership = self.store.clear_primary_department(
            user_id=user_id,
            updated_by=actor.user_id,
        )
        return PrimaryDepartmentAssignment(
            user_id=user_id,
            primary_department=None,
            membership=membership,
        )

    def list_memberships(
        self, *, actor: IdentityPrincipal, user_id: str
    ) -> tuple[UserDepartmentMembership, ...]:
        self._require_session_admin(actor)
        return self.store.list_memberships(user_id)

    @staticmethod
    def _require_session_admin(actor: IdentityPrincipal) -> None:
        if actor.role is not UserRole.ADMIN or actor.credential_kind != "auth_session":
            raise DepartmentAdministrationForbidden("session administrator required")
