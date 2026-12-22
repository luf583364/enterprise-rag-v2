"""Read-only Department/Organization QUERY authorization resolution."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import select

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.scope_registry_provider import (
    KnowledgeScopeAuthorizationSnapshot,
    ScopeRegistryContext,
    ScopeRegistryVersionUnavailable,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    AuthSessionRow,
    AuthorizationStateRow,
    DepartmentRow,
    KnowledgeBaseAccessGrantRow,
    KnowledgeBaseRow,
    UserDepartmentMembershipRow,
    UserRow,
)


class SqliteKnowledgeScopeAuthorizationReader:
    """Resolve current grants from one exact authenticated identity snapshot."""

    def __init__(
        self,
        sessions: SessionFactory,
        *,
        canonical_organization_id: str,
        clock: Callable[[], datetime] | None = None,
        expected_identity_version: str = "identity.v1",
    ) -> None:
        organization_id = canonical_organization_id.strip()
        if not organization_id:
            raise ValueError("canonical organization id is required")
        self._sessions = sessions
        self._canonical_organization_id = organization_id
        self._clock = clock or (lambda: datetime.now(UTC))
        self._expected_identity_version = expected_identity_version

    def read_authorized_scope(
        self,
        context: ScopeRegistryContext,
    ) -> KnowledgeScopeAuthorizationSnapshot:
        if (
            not context.auth_session_id
            or context.identity_version != self._expected_identity_version
        ):
            raise ScopeRegistryVersionUnavailable("exact identity context is unavailable")
        checked_at = _aware_utc(self._clock())
        with self._sessions() as session:
            auth_session = session.get(AuthSessionRow, context.auth_session_id)
            user = session.get(UserRow, context.actor_id)
            authorization_state = session.get(AuthorizationStateRow, 1)
            if not _identity_is_current(
                auth_session,
                user,
                actor_id=context.actor_id,
                authorization_revision=context.authorization_revision,
                current_authorization_revision=(
                    int(authorization_state.revision) if authorization_state is not None else None
                ),
                checked_at=checked_at,
            ):
                raise ScopeRegistryVersionUnavailable("current identity is unavailable")

            primary_rows = session.execute(
                select(UserDepartmentMembershipRow, DepartmentRow)
                .join(
                    DepartmentRow,
                    DepartmentRow.department_id == UserDepartmentMembershipRow.department_id,
                )
                .where(
                    UserDepartmentMembershipRow.user_id == context.actor_id,
                    UserDepartmentMembershipRow.is_primary.is_(True),
                    UserDepartmentMembershipRow.status == "ACTIVE",
                    DepartmentRow.status == "ACTIVE",
                )
                .order_by(UserDepartmentMembershipRow.membership_id)
            ).all()
            if len(primary_rows) > 1:
                raise ScopeRegistryVersionUnavailable("multiple active primary departments")
            primary_membership = primary_rows[0][0] if primary_rows else None
            primary_department = primary_rows[0][1] if primary_rows else None
            resolved_department_id = (
                primary_department.department_id if primary_department is not None else None
            )
            if context.primary_department_id != resolved_department_id:
                raise ScopeRegistryVersionUnavailable("primary department binding changed")

            predicates = [
                (KnowledgeBaseAccessGrantRow.subject_type == "ORGANIZATION")
                & (KnowledgeBaseAccessGrantRow.subject_id == self._canonical_organization_id)
            ]
            if resolved_department_id is not None:
                predicates.append(
                    (KnowledgeBaseAccessGrantRow.subject_type == "DEPARTMENT")
                    & (KnowledgeBaseAccessGrantRow.subject_id == resolved_department_id)
                )
            grants = session.scalars(
                select(KnowledgeBaseAccessGrantRow)
                .join(
                    KnowledgeBaseRow,
                    KnowledgeBaseAccessGrantRow.knowledge_base_id == KnowledgeBaseRow.kb_id,
                )
                .where(
                    KnowledgeBaseRow.status == "active",
                    KnowledgeBaseAccessGrantRow.status == "ACTIVE",
                    KnowledgeBaseAccessGrantRow.capability == "QUERY",
                    _or_all(predicates),
                )
                .order_by(
                    KnowledgeBaseAccessGrantRow.subject_type,
                    KnowledgeBaseAccessGrantRow.subject_id,
                    KnowledgeBaseAccessGrantRow.knowledge_base_id,
                    KnowledgeBaseAccessGrantRow.grant_id,
                )
            ).all()

        knowledge_base_ids = tuple(sorted({grant.knowledge_base_id for grant in grants}))
        fingerprint = "knowledge-scope.sha256:" + canonical_sha256(
            {
                "actor_id": context.actor_id,
                "authorization_revision": context.authorization_revision,
                "auth_session_id": context.auth_session_id,
                "identity_version": context.identity_version,
                "primary_department": (
                    {
                        "department_id": primary_department.department_id,
                        "department_revision": primary_department.revision,
                        "membership_id": primary_membership.membership_id,
                        "membership_revision": primary_membership.revision,
                    }
                    if primary_department is not None and primary_membership is not None
                    else None
                ),
                "grants": [
                    {
                        "grant_id": grant.grant_id,
                        "subject_type": grant.subject_type,
                        "subject_id": grant.subject_id,
                        "knowledge_base_id": grant.knowledge_base_id,
                        "capability": grant.capability,
                        "status": grant.status,
                        "revision": grant.revision,
                    }
                    for grant in grants
                ],
            }
        )
        return KnowledgeScopeAuthorizationSnapshot(
            knowledge_base_ids=knowledge_base_ids,
            authorization_fingerprint=fingerprint,
        )


def _or_all(predicates):
    expression = predicates[0]
    for predicate in predicates[1:]:
        expression = expression | predicate
    return expression


def _identity_is_current(
    auth_session,
    user,
    *,
    actor_id: str,
    authorization_revision: int,
    current_authorization_revision: int | None,
    checked_at: datetime,
) -> bool:
    return bool(
        auth_session is not None
        and user is not None
        and auth_session.user_id == actor_id
        and auth_session.revoked_at is None
        and _aware_utc(auth_session.expires_at) > checked_at
        and user.user_id == actor_id
        and user.is_active is True
        and user.status == "ACTIVE"
        and current_authorization_revision is not None
        # A zero revision is retained only for compatibility callers that
        # predate the formal snapshot field; it never reintroduces users.role
        # as identity authority. New QueryEnvelope paths always pin revision.
        and (
            authorization_revision == 0 or authorization_revision == current_authorization_revision
        )
    )


def _aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
