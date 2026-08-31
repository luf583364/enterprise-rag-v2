"""Formal RBAC fixtures for focused application tests.

These helpers deliberately seed the compatibility ``users.role`` projection as
``viewer`` while all authorization derives from the persisted role assignment.
They make it impossible for a test to accidentally prove a legacy-role path.
"""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy import select

from app.application.effective_capability_service import AuthorizationContext
from app.domain.identity.models import UserStatus
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.tables import RoleRow, UserRoleAssignmentRow, UserRow


def create_formal_actor(
    *,
    sessions: object,
    identities: IdentityStore,
    username: str,
    formal_role_key: str,
    now: datetime,
    department: str | None = None,
) -> AuthorizationContext:
    """Persist a user plus a formal builtin RoleAssignment and resolve it."""

    user_id = str(uuid4())
    with sessions.begin() as session:
        role = session.scalar(
            select(RoleRow).where(RoleRow.role_key == formal_role_key)
        )
        if role is None:
            raise AssertionError(f"formal role is not seeded: {formal_role_key}")
        session.add(
            UserRow(
                user_id=user_id,
                username=username,
                display_name=username,
                email=None,
                department=department,
                # Compatibility-only projection. Formal RoleAssignment below is
                # the authorization source under test.
                role="viewer",
                password_hash="test-only",
                status=UserStatus.ACTIVE.value,
                is_active=True,
                status_changed_at=now,
                status_changed_by="test",
                must_change_password=False,
                failed_login_count=0,
                created_at=now,
                updated_at=now,
                created_by="test",
            )
        )
        session.flush()
        session.add(
            UserRoleAssignmentRow(
                assignment_id=str(uuid4()),
                user_id=user_id,
                role_id=role.role_id,
                valid_from=None,
                valid_until=None,
                assigned_by="test",
                assign_reason="Focused formal authorization fixture",
                created_at=now,
                updated_at=now,
            )
        )

    resolved = identities.roles.resolve_user_authorization(user_id, now)
    return AuthorizationContext(
        actor_id=user_id,
        actor_username=username,
        user_status=UserStatus.ACTIVE,
        role_keys=resolved.role_keys,
        capability_keys=resolved.capability_keys,
        authorization_revision=resolved.authorization_revision,
    )
