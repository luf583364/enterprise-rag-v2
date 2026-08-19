"""SQLite authority for knowledge-base governance and P0 QUERY grants."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select, update

from app.domain.knowledge_base.access_grants import (
    GrantCapability,
    GrantStatus,
    GrantSubjectType,
    KnowledgeBaseAccessGrant,
    KnowledgeBaseGovernanceRevisionConflictError,
    KnowledgeBaseGovernanceValidationError,
    KnowledgeBaseGrantNotFoundError,
    KnowledgeBaseGrantRevisionConflictError,
    KnowledgeBaseGrantSubjectError,
    KnowledgeBaseNotFoundError,
)
from app.domain.knowledge_base.registry import (
    KnowledgeBase,
    KnowledgeBaseClassificationStatus,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.sqlite_registry import _to_kb
from app.infrastructure.persistence.tables import (
    DepartmentRow,
    KnowledgeBaseAccessGrantRow,
    KnowledgeBaseRow,
)


class SqliteKnowledgeBaseGovernanceStore:
    def __init__(
        self,
        session_factory: SessionFactory,
        *,
        canonical_organization_id: str,
    ) -> None:
        organization_id = str(canonical_organization_id or "").strip()
        if not organization_id:
            raise ValueError("canonical_organization_id_required")
        self._sessions = session_factory
        self._canonical_organization_id = organization_id

    def get_knowledge_base(self, kb_id: str) -> KnowledgeBase | None:
        with self._sessions() as session:
            row = session.get(KnowledgeBaseRow, kb_id)
            return _to_kb(row) if row is not None else None

    def update_governance(
        self,
        kb_id: str,
        *,
        owner_department_id: str | None,
        classification_status: KnowledgeBaseClassificationStatus,
        expected_revision: int,
        actor_id: str,
    ) -> KnowledgeBase:
        owner_id = str(owner_department_id).strip() if owner_department_id is not None else None
        if owner_id == "":
            owner_id = None
        status = KnowledgeBaseClassificationStatus(classification_status)
        if status is KnowledgeBaseClassificationStatus.CONFIRMED and owner_id is None:
            raise KnowledgeBaseGovernanceValidationError("confirmed_owner_department_required")
        _required_actor(actor_id)
        with self._sessions() as session:
            row = session.get(KnowledgeBaseRow, kb_id)
            if row is None:
                raise KnowledgeBaseNotFoundError()
            if owner_id is not None and session.get(DepartmentRow, owner_id) is None:
                raise KnowledgeBaseGrantSubjectError()
            result = session.execute(
                update(KnowledgeBaseRow)
                .where(
                    KnowledgeBaseRow.kb_id == kb_id,
                    KnowledgeBaseRow.governance_revision == expected_revision,
                )
                .values(
                    owner_department_id=owner_id,
                    classification_status=status.value,
                    governance_revision=KnowledgeBaseRow.governance_revision + 1,
                )
            )
            if result.rowcount != 1:
                raise KnowledgeBaseGovernanceRevisionConflictError()
            session.commit()
            updated = session.get(KnowledgeBaseRow, kb_id)
            assert updated is not None
            return _to_kb(updated)

    def list_grants(self, kb_id: str) -> tuple[KnowledgeBaseAccessGrant, ...]:
        with self._sessions() as session:
            if session.get(KnowledgeBaseRow, kb_id) is None:
                raise KnowledgeBaseNotFoundError()
            rows = session.scalars(
                select(KnowledgeBaseAccessGrantRow)
                .where(KnowledgeBaseAccessGrantRow.knowledge_base_id == kb_id)
                .order_by(
                    KnowledgeBaseAccessGrantRow.created_at,
                    KnowledgeBaseAccessGrantRow.grant_id,
                )
            ).all()
            return tuple(_to_grant(row) for row in rows)

    def upsert_grant(
        self,
        kb_id: str,
        *,
        subject_type: GrantSubjectType,
        subject_id: str,
        status: GrantStatus,
        actor_id: str,
    ) -> KnowledgeBaseAccessGrant:
        subject_kind = GrantSubjectType(subject_type)
        grant_status = GrantStatus(status)
        normalized_subject_id = str(subject_id or "").strip()
        normalized_actor_id = _required_actor(actor_id)
        now = datetime.now(UTC)
        with self._sessions() as session:
            if session.get(KnowledgeBaseRow, kb_id) is None:
                raise KnowledgeBaseNotFoundError()
            self._validate_subject(session, subject_kind, normalized_subject_id)
            row = session.scalars(
                select(KnowledgeBaseAccessGrantRow).where(
                    KnowledgeBaseAccessGrantRow.subject_type == subject_kind.value,
                    KnowledgeBaseAccessGrantRow.subject_id == normalized_subject_id,
                    KnowledgeBaseAccessGrantRow.knowledge_base_id == kb_id,
                    KnowledgeBaseAccessGrantRow.capability == GrantCapability.QUERY.value,
                )
            ).first()
            if row is None:
                row = KnowledgeBaseAccessGrantRow(
                    grant_id=f"grant-{uuid4()}",
                    subject_type=subject_kind.value,
                    subject_id=normalized_subject_id,
                    knowledge_base_id=kb_id,
                    capability=GrantCapability.QUERY.value,
                    status=grant_status.value,
                    revision=0,
                    created_at=now,
                    created_by=normalized_actor_id,
                    updated_at=now,
                    updated_by=normalized_actor_id,
                )
                session.add(row)
            else:
                row.status = grant_status.value
                row.revision += 1
                row.updated_at = now
                row.updated_by = normalized_actor_id
            session.commit()
            return _to_grant(row)

    def set_grant_status(
        self,
        kb_id: str,
        grant_id: str,
        *,
        status: GrantStatus,
        expected_revision: int,
        actor_id: str,
    ) -> KnowledgeBaseAccessGrant:
        normalized_actor_id = _required_actor(actor_id)
        grant_status = GrantStatus(status)
        with self._sessions() as session:
            if session.get(KnowledgeBaseRow, kb_id) is None:
                raise KnowledgeBaseNotFoundError()
            row = session.get(KnowledgeBaseAccessGrantRow, grant_id)
            if row is None or row.knowledge_base_id != kb_id:
                raise KnowledgeBaseGrantNotFoundError()
            result = session.execute(
                update(KnowledgeBaseAccessGrantRow)
                .where(
                    KnowledgeBaseAccessGrantRow.grant_id == grant_id,
                    KnowledgeBaseAccessGrantRow.knowledge_base_id == kb_id,
                    KnowledgeBaseAccessGrantRow.revision == expected_revision,
                )
                .values(
                    status=grant_status.value,
                    revision=KnowledgeBaseAccessGrantRow.revision + 1,
                    updated_at=datetime.now(UTC),
                    updated_by=normalized_actor_id,
                )
            )
            if result.rowcount != 1:
                raise KnowledgeBaseGrantRevisionConflictError()
            session.commit()
            updated = session.get(KnowledgeBaseAccessGrantRow, grant_id)
            assert updated is not None
            return _to_grant(updated)

    def _validate_subject(
        self,
        session: object,
        subject_type: GrantSubjectType,
        subject_id: str,
    ) -> None:
        if not subject_id:
            raise KnowledgeBaseGrantSubjectError()
        if subject_type is GrantSubjectType.ORGANIZATION:
            if subject_id != self._canonical_organization_id:
                raise KnowledgeBaseGrantSubjectError()
            return
        if session.get(DepartmentRow, subject_id) is None:
            raise KnowledgeBaseGrantSubjectError()


def _required_actor(actor_id: str) -> str:
    normalized = str(actor_id or "").strip()
    if not normalized:
        raise ValueError("actor_id_required")
    return normalized


def _to_grant(row: KnowledgeBaseAccessGrantRow) -> KnowledgeBaseAccessGrant:
    return KnowledgeBaseAccessGrant(
        grant_id=row.grant_id,
        subject_type=GrantSubjectType(row.subject_type),
        subject_id=row.subject_id,
        knowledge_base_id=row.knowledge_base_id,
        capability=GrantCapability(row.capability),
        status=GrantStatus(row.status),
        revision=row.revision,
        created_at=_as_utc(row.created_at),
        created_by=row.created_by,
        updated_at=_as_utc(row.updated_at),
        updated_by=row.updated_by,
    )


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
