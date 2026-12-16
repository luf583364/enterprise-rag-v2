"""SQLite authority for knowledge-base governance and P0 QUERY grants."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Iterator
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.orm import Session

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
    ResourceType,
)
from app.domain.knowledge_base.registry import (
    KnowledgeBase,
    KnowledgeBaseClassificationStatus,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.role_store import RoleStore
from app.infrastructure.persistence.sqlite_registry import _to_kb
from app.infrastructure.persistence.tables import (
    DepartmentRow,
    KnowledgeBaseAccessGrantRow,
    KnowledgeBaseRow,
    ResourceGrantAuditRow,
    UserRow,
)


class SqliteKnowledgeBaseGovernanceStore:
    def __init__(
        self,
        session_factory: SessionFactory,
        *,
        canonical_organization_id: str,
        database_source_ids: tuple[str, ...] = (),
        data_query_rule_ids: tuple[str, ...] = (),
    ) -> None:
        organization_id = str(canonical_organization_id or "").strip()
        if not organization_id:
            raise ValueError("canonical_organization_id_required")
        self._sessions = session_factory
        self._canonical_organization_id = organization_id
        self._roles = RoleStore(session_factory)
        self._database_source_ids = frozenset(database_source_ids)
        self._data_query_rule_ids = frozenset(data_query_rule_ids)

    def get_knowledge_base(self, kb_id: str) -> KnowledgeBase | None:
        with self._sessions() as session:
            row = session.get(KnowledgeBaseRow, kb_id)
            return _to_kb(row) if row is not None and row.status == "active" else None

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
            if row is None or row.status != "active":
                raise KnowledgeBaseNotFoundError()
            if owner_id is not None and session.get(DepartmentRow, owner_id) is None:
                raise KnowledgeBaseGrantSubjectError()
            result = session.execute(
                update(KnowledgeBaseRow)
                .where(
                    KnowledgeBaseRow.kb_id == kb_id,
                    KnowledgeBaseRow.status == "active",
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

    def list_grants(
        self, kb_id: str, *, resource_type: ResourceType = ResourceType.KNOWLEDGE_BASE
    ) -> tuple[KnowledgeBaseAccessGrant, ...]:
        with self._sessions() as session:
            self._validate_resource(session, kb_id, resource_type)
            rows = session.scalars(
                select(KnowledgeBaseAccessGrantRow)
                .where(_resource_filter(kb_id, resource_type))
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
        valid_from: datetime | None = None,
        valid_until: datetime | None = None,
        grant_reason: str | None = None,
        resource_type: ResourceType = ResourceType.KNOWLEDGE_BASE,
        expected_revision: int | None = None,
    ) -> KnowledgeBaseAccessGrant:
        subject_kind = GrantSubjectType(subject_type)
        grant_status = GrantStatus(status)
        normalized_subject_id = str(subject_id or "").strip()
        normalized_actor_id = _required_actor(actor_id)
        start, end = _validity_window(valid_from, valid_until)
        if subject_kind is GrantSubjectType.USER and end is None:
            raise KnowledgeBaseGovernanceValidationError("user_grant_valid_until_required")
        reason = _grant_reason(grant_reason, required=subject_kind is GrantSubjectType.USER)
        now = datetime.now(UTC)
        with self._serialized_write() as session:
            self._validate_resource(session, kb_id, resource_type)
            self._validate_subject(session, subject_kind, normalized_subject_id)
            row = session.scalars(
                select(KnowledgeBaseAccessGrantRow).where(
                    KnowledgeBaseAccessGrantRow.subject_type == subject_kind.value,
                    KnowledgeBaseAccessGrantRow.subject_id == normalized_subject_id,
                    _resource_filter(kb_id, resource_type),
                    KnowledgeBaseAccessGrantRow.capability == GrantCapability.QUERY.value,
                )
            ).first()
            if expected_revision is not None and expected_revision != (row.revision if row else -1):
                raise KnowledgeBaseGrantRevisionConflictError()
            if row is None:
                row = KnowledgeBaseAccessGrantRow(
                    grant_id=f"grant-{uuid4()}",
                    subject_type=subject_kind.value,
                    subject_id=normalized_subject_id,
                    knowledge_base_id=kb_id
                    if resource_type is ResourceType.KNOWLEDGE_BASE
                    else None,
                    database_source_id=kb_id
                    if resource_type is ResourceType.DATABASE_SOURCE
                    else None,
                    query_rule_id=kb_id if resource_type is ResourceType.DATA_QUERY_RULE else None,
                    resource_type=resource_type.value,
                    capability=GrantCapability.QUERY.value,
                    status=grant_status.value,
                    valid_from=start,
                    valid_until=end,
                    grant_reason=reason,
                    revoked_at=now if grant_status is GrantStatus.REVOKED else None,
                    revoked_by=normalized_actor_id if grant_status is GrantStatus.REVOKED else None,
                    revision=0,
                    created_at=now,
                    created_by=normalized_actor_id,
                    updated_at=now,
                    updated_by=normalized_actor_id,
                )
                session.add(row)
                action = "RESOURCE_GRANT_CREATED"
                authorization_changed = True
                previous: dict[str, object] = {}
            else:
                previous = _grant_value(row)
                authorization_changed = any(
                    (
                        row.status != grant_status.value,
                        _optional_as_utc(row.valid_from) != start,
                        _optional_as_utc(row.valid_until) != end,
                    )
                )
                reason_changed = row.grant_reason != reason
                if resource_type is ResourceType.DATA_QUERY_RULE and reason_changed:
                    authorization_changed = True
                row.status = grant_status.value
                row.valid_from = start
                row.valid_until = end
                row.grant_reason = reason
                row.revoked_at = now if grant_status is GrantStatus.REVOKED else None
                row.revoked_by = (
                    normalized_actor_id if grant_status is GrantStatus.REVOKED else None
                )
                if authorization_changed or not reason_changed:
                    # Preserve the established V1 no-op grant revision behaviour,
                    # while keeping audit-only reason edits out of authorization state.
                    row.revision += 1
                    row.updated_at = now
                    row.updated_by = normalized_actor_id
                action = (
                    "RESOURCE_GRANT_REVOKED"
                    if grant_status is GrantStatus.REVOKED
                    else "RESOURCE_GRANT_UPDATED"
                )
            session.flush()
            if authorization_changed:
                self._audit_grant(
                    session,
                    row=row,
                    actor_id=normalized_actor_id,
                    action=action,
                    reason=reason,
                    previous=previous,
                    now=now,
                )
            return _to_grant(row)

    def set_grant_status(
        self,
        kb_id: str,
        grant_id: str,
        *,
        status: GrantStatus,
        expected_revision: int,
        actor_id: str,
        resource_type: ResourceType = ResourceType.KNOWLEDGE_BASE,
    ) -> KnowledgeBaseAccessGrant:
        normalized_actor_id = _required_actor(actor_id)
        grant_status = GrantStatus(status)
        now = datetime.now(UTC)
        with self._serialized_write() as session:
            self._validate_resource(session, kb_id, resource_type)
            row = session.get(KnowledgeBaseAccessGrantRow, grant_id)
            if (
                row is None
                or row.resource_type != resource_type.value
                or (
                    row.knowledge_base_id
                    if resource_type is ResourceType.KNOWLEDGE_BASE
                    else row.database_source_id
                    if resource_type is ResourceType.DATABASE_SOURCE
                    else row.query_rule_id
                )
                != kb_id
            ):
                raise KnowledgeBaseGrantNotFoundError()
            previous = _grant_value(row)
            revoked_at = now if grant_status is GrantStatus.REVOKED else None
            revoked_by = normalized_actor_id if grant_status is GrantStatus.REVOKED else None
            result = session.execute(
                update(KnowledgeBaseAccessGrantRow)
                .where(
                    KnowledgeBaseAccessGrantRow.grant_id == grant_id,
                    _resource_filter(kb_id, resource_type),
                    KnowledgeBaseAccessGrantRow.revision == expected_revision,
                )
                .values(
                    status=grant_status.value,
                    revoked_at=revoked_at,
                    revoked_by=revoked_by,
                    revision=KnowledgeBaseAccessGrantRow.revision + 1,
                    updated_at=now,
                    updated_by=normalized_actor_id,
                )
            )
            if result.rowcount != 1:
                raise KnowledgeBaseGrantRevisionConflictError()
            updated = session.get(KnowledgeBaseAccessGrantRow, grant_id)
            assert updated is not None
            self._audit_grant(
                session,
                row=updated,
                actor_id=normalized_actor_id,
                action=(
                    "RESOURCE_GRANT_REVOKED"
                    if grant_status is GrantStatus.REVOKED
                    else "RESOURCE_GRANT_UPDATED"
                ),
                reason=updated.grant_reason,
                previous=previous,
                now=now,
            )
            return _to_grant(updated)

    def _validate_resource(
        self, session: Session, resource_id: str, resource_type: ResourceType
    ) -> None:
        if resource_type is ResourceType.KNOWLEDGE_BASE:
            kb = session.get(KnowledgeBaseRow, resource_id)
            if kb is None or kb.status != "active":
                raise KnowledgeBaseNotFoundError()
        elif resource_type is ResourceType.DATABASE_SOURCE:
            if resource_id not in self._database_source_ids:
                raise KnowledgeBaseGovernanceValidationError("database_source_not_registered")
        elif resource_type is ResourceType.DATA_QUERY_RULE:
            if resource_id not in self._data_query_rule_ids:
                raise KnowledgeBaseGovernanceValidationError("data_query_rule_not_registered")
        else:
            raise KnowledgeBaseGovernanceValidationError("resource_type_unsupported")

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
        if subject_type is GrantSubjectType.USER:
            if session.get(UserRow, subject_id) is None:
                raise KnowledgeBaseGrantSubjectError()
            return
        if session.get(DepartmentRow, subject_id) is None:
            raise KnowledgeBaseGrantSubjectError()

    def _audit_grant(
        self,
        session: Session,
        *,
        row: KnowledgeBaseAccessGrantRow,
        actor_id: str,
        action: str,
        reason: str,
        previous: dict[str, object],
        now: datetime,
    ) -> None:
        authorization_revision = self._roles.increment_revision_in_session(
            session,
            actor_user_id=actor_id,
            reason=reason,
            now=now,
        )
        session.add(
            ResourceGrantAuditRow(
                audit_id=f"resource-grant-audit-{uuid4()}",
                grant_id=row.grant_id,
                actor_user_id=actor_id,
                subject_type=row.subject_type,
                subject_id=row.subject_id,
                resource_type=row.resource_type,
                knowledge_base_id=row.knowledge_base_id,
                database_source_id=row.database_source_id,
                query_rule_id=row.query_rule_id,
                capability=row.capability,
                action=action,
                valid_from=row.valid_from,
                valid_until=row.valid_until,
                reason=reason,
                authorization_revision=authorization_revision,
                previous_value_json=previous,
                new_value_json=_grant_value(row),
                created_at=now,
            )
        )
        session.flush()

    @contextmanager
    def _serialized_write(self) -> Iterator[Session]:
        session = self._sessions()
        try:
            if session.get_bind().dialect.name == "sqlite":
                session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            else:
                session.connection(execution_options={"isolation_level": "SERIALIZABLE"})
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


def _required_actor(actor_id: str) -> str:
    normalized = str(actor_id or "").strip()
    if not normalized:
        raise ValueError("actor_id_required")
    return normalized


def _grant_reason(value: str | None, *, required: bool) -> str:
    normalized = str(value or "").strip()
    if not normalized and required:
        raise KnowledgeBaseGovernanceValidationError("user_grant_reason_required")
    return (normalized or "Resource grant managed")[:256]


def _validity_window(
    valid_from: datetime | None,
    valid_until: datetime | None,
) -> tuple[datetime | None, datetime | None]:
    start = _as_utc(valid_from) if valid_from is not None else None
    end = _as_utc(valid_until) if valid_until is not None else None
    if start is not None and end is not None and end <= start:
        raise KnowledgeBaseGovernanceValidationError("invalid_grant_validity_window")
    return start, end


def _to_grant(row: KnowledgeBaseAccessGrantRow) -> KnowledgeBaseAccessGrant:
    return KnowledgeBaseAccessGrant(
        grant_id=row.grant_id,
        subject_type=GrantSubjectType(row.subject_type),
        subject_id=row.subject_id,
        knowledge_base_id=row.knowledge_base_id,
        database_source_id=row.database_source_id,
        query_rule_id=row.query_rule_id,
        capability=GrantCapability(row.capability),
        status=GrantStatus(row.status),
        revision=row.revision,
        created_at=_as_utc(row.created_at),
        created_by=row.created_by,
        updated_at=_as_utc(row.updated_at),
        updated_by=row.updated_by,
        resource_type=ResourceType(row.resource_type),
        valid_from=_as_utc(row.valid_from) if row.valid_from is not None else None,
        valid_until=_as_utc(row.valid_until) if row.valid_until is not None else None,
        grant_reason=row.grant_reason,
        revoked_at=_as_utc(row.revoked_at) if row.revoked_at is not None else None,
        revoked_by=row.revoked_by,
    )


def _grant_value(row: KnowledgeBaseAccessGrantRow) -> dict[str, object]:
    return {
        "subject_type": row.subject_type,
        "subject_id": row.subject_id,
        "knowledge_base_id": row.knowledge_base_id,
        "database_source_id": row.database_source_id,
        "query_rule_id": row.query_rule_id,
        "resource_type": row.resource_type,
        "action": row.capability,
        "status": row.status,
        "valid_from": _as_utc(row.valid_from).isoformat() if row.valid_from else None,
        "valid_until": _as_utc(row.valid_until).isoformat() if row.valid_until else None,
        "reason": row.grant_reason,
        "revoked_at": _as_utc(row.revoked_at).isoformat() if row.revoked_at else None,
        "revoked_by": row.revoked_by,
        "revision": int(row.revision),
    }


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _resource_filter(resource_id: str, resource_type: ResourceType):
    column = (
        KnowledgeBaseAccessGrantRow.knowledge_base_id
        if resource_type is ResourceType.KNOWLEDGE_BASE
        else KnowledgeBaseAccessGrantRow.database_source_id
        if resource_type is ResourceType.DATABASE_SOURCE
        else KnowledgeBaseAccessGrantRow.query_rule_id
    )
    return (KnowledgeBaseAccessGrantRow.resource_type == resource_type.value) & (
        column == resource_id
    )


def _optional_as_utc(value: datetime | None) -> datetime | None:
    return _as_utc(value) if value is not None else None
