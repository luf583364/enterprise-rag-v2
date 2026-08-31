"""Batched, read-only control-plane snapshot for Batch 6 Access Review.

The reader intentionally returns facts rather than an authorization decision.
It loads every review relation in a fixed number of queries so the application
service never performs one resolver/database round trip per user.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select

from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    AuthorizationStateRow,
    DepartmentRow,
    KnowledgeBaseAccessGrantRow,
    KnowledgeBaseRow,
    RoleCapabilityRow,
    RoleRow,
    UserDepartmentMembershipRow,
    UserRoleAssignmentRow,
    UserRow,
)


@dataclass(frozen=True, slots=True)
class AccessReviewSnapshot:
    evaluated_at: datetime
    authorization_revision: int
    users: tuple[UserRow, ...]
    departments: tuple[DepartmentRow, ...]
    memberships: tuple[UserDepartmentMembershipRow, ...]
    grants: tuple[KnowledgeBaseAccessGrantRow, ...]
    knowledge_bases: tuple[KnowledgeBaseRow, ...]
    roles: tuple[RoleRow, ...]
    role_capabilities: tuple[RoleCapabilityRow, ...]
    role_assignments: tuple[UserRoleAssignmentRow, ...]


class SqliteAccessReviewReader:
    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions

    def load(self, *, evaluated_at: datetime | None = None) -> AccessReviewSnapshot:
        now = _utc(evaluated_at)
        with self._sessions() as session:
            state = session.get(AuthorizationStateRow, 1)
            return AccessReviewSnapshot(
                evaluated_at=now,
                authorization_revision=int(state.revision) if state is not None else 0,
                users=tuple(session.scalars(select(UserRow).order_by(UserRow.user_id)).all()),
                departments=tuple(
                    session.scalars(select(DepartmentRow).order_by(DepartmentRow.department_id)).all()
                ),
                memberships=tuple(
                    session.scalars(
                        select(UserDepartmentMembershipRow).order_by(
                            UserDepartmentMembershipRow.membership_id
                        )
                    ).all()
                ),
                grants=tuple(
                    session.scalars(
                        select(KnowledgeBaseAccessGrantRow).order_by(
                            KnowledgeBaseAccessGrantRow.grant_id
                        )
                    ).all()
                ),
                knowledge_bases=tuple(
                    session.scalars(select(KnowledgeBaseRow).order_by(KnowledgeBaseRow.kb_id)).all()
                ),
                roles=tuple(session.scalars(select(RoleRow).order_by(RoleRow.role_id)).all()),
                role_capabilities=tuple(
                    session.scalars(
                        select(RoleCapabilityRow).order_by(
                            RoleCapabilityRow.role_id, RoleCapabilityRow.capability_key
                        )
                    ).all()
                ),
                role_assignments=tuple(
                    session.scalars(
                        select(UserRoleAssignmentRow).order_by(
                            UserRoleAssignmentRow.assignment_id
                        )
                    ).all()
                ),
            )


def _utc(value: datetime | None) -> datetime:
    current = value or datetime.now(UTC)
    return current.replace(tzinfo=UTC) if current.tzinfo is None else current.astimezone(UTC)
