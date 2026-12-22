"""Atomic SQLite adapter for knowledge-base content changes."""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from functools import wraps
from typing import ParamSpec, TypeVar

from sqlalchemy import and_, func, inspect, select
from sqlalchemy.exc import IntegrityError, OperationalError

from app.domain.knowledge_base.change_jobs import (
    AddDocumentChange,
    DeleteDocumentChange,
    KnowledgeBaseChangeJob,
    KnowledgeBaseChangeJobLease,
    RenameDocumentChange,
    ReplaceDocumentChange,
    RestoreDocumentChange,
    SafeChangeJobError,
    SetDocumentEnabledChange,
)
from app.domain.knowledge_base.documents import (
    ContentVersionManifestItem,
    DeletedKnowledgeBaseFile,
    DocumentRevision,
    KnowledgeBaseContentVersion,
    KnowledgeBaseDocument,
)
from app.domain.knowledge_base.errors import (
    KnowledgeBaseBaselineRequiredError,
    KnowledgeBaseChangeConflict,
    KnowledgeBaseChangeIdempotencyConflict,
    KnowledgeBaseChangeTemporaryError,
    KnowledgeBaseEmergencyDisabledError,
    KnowledgeBaseNotFoundError,
    KnowledgeBaseOperationsError,
    KnowledgeBaseDuplicateContentError,
    KnowledgeBaseStateTransitionError,
)
from app.domain.knowledge_base.ports import (
    KnowledgeBaseAdmissionState,
    KnowledgeBaseChangeCommit,
    KnowledgeBaseChangeHead,
    KnowledgeBaseDocumentAdmissionState,
)
from app.domain.ingestion.models import IngestionStatus
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    DocumentRevisionRow,
    IngestionJobRow,
    KnowledgeBaseChangeJobRow,
    KnowledgeBaseContentManifestItemRow,
    KnowledgeBaseContentVersionRow,
    KnowledgeBaseDocumentRow,
    KnowledgeBaseFilePurgeRow,
    KnowledgeBaseReleaseRow,
    KnowledgeBaseRow,
    OutboxRow,
)


_REQUEST_FINGERPRINT_KEY = "_request_fingerprint_sha256"
_OPERATIONS_LEASE_KEY = "_operations_lease_v1"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_P = ParamSpec("_P")
_R = TypeVar("_R")


def _translate_operational_failure(
    operation: Callable[_P, _R],
) -> Callable[_P, _R]:
    """Keep SQL statements, paths, and driver text behind the adapter boundary."""

    @wraps(operation)
    def wrapped(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        try:
            return operation(*args, **kwargs)
        except OperationalError as exc:
            raise KnowledgeBaseChangeTemporaryError() from exc

    return wrapped


def disabled_document_ids(kb_id: str):
    """A completed disable narrows an older active release pending publication."""
    version = KnowledgeBaseContentVersionRow
    item = KnowledgeBaseContentManifestItemRow
    head = (
        select(version.content_version_id)
        .where(version.kb_id == kb_id, version.status == "ready")
        .order_by(version.version.desc())
        .limit(1)
        .scalar_subquery()
    )
    return select(item.document_id).where(
        item.kb_id == kb_id, item.content_version_id == head, item.enabled.is_(False)
    )


class SqliteKnowledgeBaseChangeStore:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    @_translate_operational_failure
    def resolve_document_owners(self, document_ids: set[str]) -> dict[str, str]:
        """Resolve historical file locators against every KB, including disabled ones."""
        with self._sessions() as session:
            documents = session.execute(
                select(KnowledgeBaseDocumentRow.document_id, KnowledgeBaseDocumentRow.kb_id).where(
                    KnowledgeBaseDocumentRow.document_id.in_(document_ids)
                )
            ).all()
            legacy = session.execute(
                select(IngestionJobRow.file_id, IngestionJobRow.kb_id).where(
                    IngestionJobRow.file_id.in_(document_ids)
                )
            ).all()
        owners: dict[str, set[str]] = {}
        for document_id, kb_id in (*documents, *legacy):
            owners.setdefault(document_id, set()).add(kb_id)
        return {key: next(iter(value)) for key, value in owners.items() if len(value) == 1}

    @_translate_operational_failure
    def readable_document_locations(self, document_ids: set[str]) -> set[tuple[str, str]]:
        """Current live manifest membership, with the pre-release ingestion seam."""
        with self._sessions() as session:
            released = session.execute(
                select(KnowledgeBaseDocumentRow.kb_id, KnowledgeBaseDocumentRow.document_id)
                .join(KnowledgeBaseRow, KnowledgeBaseDocumentRow.kb_id == KnowledgeBaseRow.kb_id)
                .join(
                    KnowledgeBaseReleaseRow,
                    and_(
                        KnowledgeBaseReleaseRow.kb_id == KnowledgeBaseRow.kb_id,
                        KnowledgeBaseReleaseRow.release_id == KnowledgeBaseRow.active_release_id,
                    ),
                )
                .join(
                    KnowledgeBaseContentManifestItemRow,
                    and_(
                        KnowledgeBaseContentManifestItemRow.kb_id == KnowledgeBaseDocumentRow.kb_id,
                        KnowledgeBaseContentManifestItemRow.document_id
                        == KnowledgeBaseDocumentRow.document_id,
                        KnowledgeBaseContentManifestItemRow.content_version_id
                        == KnowledgeBaseReleaseRow.content_version_id,
                    ),
                )
                .where(
                    KnowledgeBaseDocumentRow.document_id.in_(document_ids),
                    KnowledgeBaseRow.status == "active",
                    KnowledgeBaseRow.migration_state == "release_v1",
                    KnowledgeBaseRow.emergency_disabled.is_(False),
                    KnowledgeBaseDocumentRow.emergency_disabled.is_(False),
                    KnowledgeBaseDocumentRow.tombstoned_at.is_(None),
                    KnowledgeBaseReleaseRow.status == "ready",
                    KnowledgeBaseContentManifestItemRow.enabled.is_(True),
                )
            ).all()
            legacy = session.execute(
                select(IngestionJobRow.kb_id, IngestionJobRow.file_id)
                .join(KnowledgeBaseRow, IngestionJobRow.kb_id == KnowledgeBaseRow.kb_id)
                .where(
                    IngestionJobRow.file_id.in_(document_ids),
                    KnowledgeBaseRow.status == "active",
                    KnowledgeBaseRow.migration_state == "legacy",
                    KnowledgeBaseRow.emergency_disabled.is_(False),
                    IngestionJobRow.status == IngestionStatus.ready.value,
                    IngestionJobRow.enabled.is_(True),
                )
            ).all()
        return {tuple(item) for item in (*released, *legacy)}

    @_translate_operational_failure
    def inspect_head(self, kb_id: str) -> KnowledgeBaseChangeHead:
        with self._sessions() as session:
            kb = session.get(KnowledgeBaseRow, kb_id)
            if kb is None or kb.status != "active":
                raise KnowledgeBaseNotFoundError()
            if kb.emergency_disabled:
                raise KnowledgeBaseEmergencyDisabledError()
            row = session.scalars(
                select(KnowledgeBaseContentVersionRow)
                .where(
                    KnowledgeBaseContentVersionRow.kb_id == kb_id,
                    KnowledgeBaseContentVersionRow.status == "ready",
                )
                .order_by(KnowledgeBaseContentVersionRow.version.desc())
                .limit(1)
            ).first()
            max_version = int(
                session.scalar(
                    select(func.max(KnowledgeBaseContentVersionRow.version)).where(
                        KnowledgeBaseContentVersionRow.kb_id == kb_id
                    )
                )
                or 0
            )
            legacy_count = int(
                session.scalar(
                    select(func.count())
                    .select_from(IngestionJobRow)
                    .where(IngestionJobRow.kb_id == kb_id)
                )
                or 0
            )
            return KnowledgeBaseChangeHead(
                kb_id=kb_id,
                migration_state=kb.migration_state,
                has_legacy_documents=legacy_count > 0,
                content_version=_to_content_version(session, row) if row is not None else None,
                next_content_version_number=max_version + 1,
            )

    @_translate_operational_failure
    def inspect_knowledge_base_admission_state(self, kb_id: str) -> KnowledgeBaseAdmissionState:
        """Return current KB safety state without reading its active Release."""

        with self._sessions() as session:
            kb = session.get(KnowledgeBaseRow, kb_id)
            if kb is None:
                return KnowledgeBaseAdmissionState(
                    kb_id=kb_id,
                    kb_status=None,
                    migration_state=None,
                    kb_emergency_disabled=False,
                )
            return KnowledgeBaseAdmissionState(
                kb_id=kb_id,
                kb_status=kb.status,
                migration_state=kb.migration_state,
                kb_emergency_disabled=bool(kb.emergency_disabled),
            )

    @_translate_operational_failure
    def inspect_document_admission_state(
        self, kb_id: str, document_id: str
    ) -> KnowledgeBaseDocumentAdmissionState:
        """Return raw admission inputs without converting denial into absence.

        This method intentionally makes no allow decision. The runtime boundary
        must explicitly allowlist migration/status combinations and deny on any
        adapter exception.
        """

        with self._sessions() as session:
            kb = session.get(KnowledgeBaseRow, kb_id)
            if kb is None:
                return KnowledgeBaseDocumentAdmissionState(
                    kb_id=kb_id,
                    document_id=document_id,
                    kb_status=None,
                    migration_state=None,
                    kb_emergency_disabled=False,
                    document_status="missing",
                    document_emergency_disabled=False,
                )
            document = session.get(KnowledgeBaseDocumentRow, (kb_id, document_id))
            return KnowledgeBaseDocumentAdmissionState(
                kb_id=kb_id,
                document_id=document_id,
                kb_status=kb.status,
                migration_state=kb.migration_state,
                kb_emergency_disabled=bool(kb.emergency_disabled),
                document_status=(
                    "missing"
                    if document is None
                    else "tombstoned"
                    if document.tombstoned_at is not None
                    else "disabled"
                    if kb.migration_state == "release_v1"
                    and session.scalar(
                        disabled_document_ids(kb_id).where(
                            KnowledgeBaseContentManifestItemRow.document_id == document_id
                        )
                    )
                    is not None
                    else "active"
                ),
                document_emergency_disabled=(
                    bool(document.emergency_disabled) if document is not None else False
                ),
            )

    @_translate_operational_failure
    def list_deleted_files(
        self,
        kb_id: str,
        *,
        offset: int,
        limit: int,
    ) -> tuple[DeletedKnowledgeBaseFile, ...]:
        with self._sessions() as session:
            query = _deleted_files_query(kb_id)
            receipt = KnowledgeBaseFilePurgeRow
            if inspect(session.connection()).has_table(receipt.__tablename__):
                query = (
                    query.outerjoin(
                        receipt,
                        and_(
                            receipt.kb_id == kb_id,
                            receipt.document_id == query.selected_columns.document_id,
                        ),
                    )
                    .where(receipt.completed_at.is_(None))
                    .add_columns(receipt.document_id.is_not(None).label("purging"))
                )
            rows = session.execute(query.offset(offset).limit(limit)).mappings()
            return tuple(DeletedKnowledgeBaseFile.model_validate(row) for row in rows)

    @_translate_operational_failure
    def get_deleted_file(self, kb_id: str, document_id: str) -> DeletedKnowledgeBaseFile | None:
        with self._sessions() as session:
            if _file_purge_started(session, kb_id, document_id):
                return None
            row = session.execute(_deleted_files_query(kb_id, document_id)).mappings().one_or_none()
            return DeletedKnowledgeBaseFile.model_validate(row) if row is not None else None

    @_translate_operational_failure
    def get_document(self, kb_id: str, document_id: str) -> KnowledgeBaseDocument | None:
        with self._sessions() as session:
            row = session.get(KnowledgeBaseDocumentRow, (kb_id, document_id))
            return _to_document(row) if row is not None else None

    @_translate_operational_failure
    def get_revision(self, kb_id: str, revision_id: str) -> DocumentRevision | None:
        with self._sessions() as session:
            row = session.get(DocumentRevisionRow, (kb_id, revision_id))
            return _to_revision(row) if row is not None else None

    @_translate_operational_failure
    def get_content_version(
        self, kb_id: str, content_version_id: str
    ) -> KnowledgeBaseContentVersion | None:
        with self._sessions() as session:
            row = session.get(KnowledgeBaseContentVersionRow, (kb_id, content_version_id))
            return _to_content_version(session, row) if row is not None else None

    @_translate_operational_failure
    def create(self, kb_id: str, job: KnowledgeBaseChangeJob) -> KnowledgeBaseChangeJob:
        if kb_id != job.kb_id:
            raise ValueError("explicit kb_id does not match the DTO kb_id")
        existing = self.get(kb_id, job.change_job_id)
        by_key = self.get_by_idempotency_key(kb_id, job.idempotency_key)
        if existing is not None or by_key is not None:
            resolved = existing or by_key
            if resolved == job:
                return job
            raise KnowledgeBaseChangeIdempotencyConflict()
        with self._sessions() as session:
            session.add(_job_row(job))
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                resolved = self.get_by_idempotency_key(kb_id, job.idempotency_key)
                if resolved == job:
                    return job
                raise KnowledgeBaseChangeIdempotencyConflict() from exc
        return job

    @_translate_operational_failure
    def create_bound(
        self,
        kb_id: str,
        job: KnowledgeBaseChangeJob,
        *,
        request_fingerprint: str,
    ) -> KnowledgeBaseChangeJob:
        if kb_id != job.kb_id:
            raise ValueError("explicit kb_id does not match the DTO kb_id")
        request_fingerprint = _validated_request_fingerprint(request_fingerprint)
        with self._sessions() as session:
            _begin_immediate(session)
            existing_row = session.scalars(
                select(KnowledgeBaseChangeJobRow).where(
                    KnowledgeBaseChangeJobRow.kb_id == kb_id,
                    KnowledgeBaseChangeJobRow.idempotency_key == job.idempotency_key,
                )
            ).first()
            if existing_row is not None:
                existing_fingerprint = existing_row.change_json.get(_REQUEST_FINGERPRINT_KEY)
                if (
                    existing_fingerprint is not None
                    and _validated_request_fingerprint(existing_fingerprint) == request_fingerprint
                ):
                    resolved = _to_job(existing_row)
                    session.rollback()
                    return resolved
                session.rollback()
                raise KnowledgeBaseChangeIdempotencyConflict()

            kb = session.get(KnowledgeBaseRow, kb_id)
            if kb is None or kb.status != "active":
                session.rollback()
                raise KnowledgeBaseNotFoundError()
            if kb.emergency_disabled:
                session.rollback()
                raise KnowledgeBaseEmergencyDisabledError()
            ready_head_id = session.scalar(
                select(KnowledgeBaseContentVersionRow.content_version_id)
                .where(
                    KnowledgeBaseContentVersionRow.kb_id == kb_id,
                    KnowledgeBaseContentVersionRow.status == "ready",
                )
                .limit(1)
            )
            if ready_head_id is None:
                legacy_count = int(
                    session.scalar(
                        select(func.count())
                        .select_from(IngestionJobRow)
                        .where(IngestionJobRow.kb_id == kb_id)
                    )
                    or 0
                )
                if legacy_count > 0:
                    session.rollback()
                    raise KnowledgeBaseBaselineRequiredError()

            session.add(_job_row(job, request_fingerprint=request_fingerprint))
            session.add(
                OutboxRow(
                    kind="release_op",
                    payload_json=_audit_payload(
                        request_id=job.change_job_id,
                        ts=job.created_at,
                        query_id="knowledge_base_change_request_bound",
                        source_version=request_fingerprint,
                        row_count=0,
                        outcome="ok",
                        reason="IDEMPOTENCY_REQUEST_BOUND",
                        slot_keys=["kb_id", "idempotency_key_hash", "request_fingerprint"],
                    ),
                    created_at=job.created_at.isoformat(),
                    attempts=0,
                )
            )
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                existing = self.get_by_idempotency_key(kb_id, job.idempotency_key)
                if (
                    existing is not None
                    and self.get_request_fingerprint(kb_id, existing.change_job_id)
                    == request_fingerprint
                ):
                    return existing
                raise KnowledgeBaseChangeIdempotencyConflict() from exc
        return job

    @_translate_operational_failure
    def get_request_fingerprint(self, kb_id: str, change_job_id: str) -> str | None:
        with self._sessions() as session:
            row = session.get(KnowledgeBaseChangeJobRow, (kb_id, change_job_id))
            if row is None:
                return None
            value = row.change_json.get(_REQUEST_FINGERPRINT_KEY)
            if value is not None:
                return _validated_request_fingerprint(value)
        return None

    @_translate_operational_failure
    def get(self, kb_id: str, change_job_id: str) -> KnowledgeBaseChangeJob | None:
        with self._sessions() as session:
            row = session.get(KnowledgeBaseChangeJobRow, (kb_id, change_job_id))
            return _to_job(row) if row is not None else None

    @_translate_operational_failure
    def get_by_idempotency_key(
        self, kb_id: str, idempotency_key: str
    ) -> KnowledgeBaseChangeJob | None:
        with self._sessions() as session:
            row = session.scalars(
                select(KnowledgeBaseChangeJobRow).where(
                    KnowledgeBaseChangeJobRow.kb_id == kb_id,
                    KnowledgeBaseChangeJobRow.idempotency_key == idempotency_key,
                )
            ).first()
            return _to_job(row) if row is not None else None

    @_translate_operational_failure
    def list_jobs(
        self,
        *,
        kb_id: str | None,
        status: str | None,
        limit: int,
    ) -> tuple[KnowledgeBaseChangeJob, ...]:
        with self._sessions() as session:
            query = select(KnowledgeBaseChangeJobRow)
            if kb_id is not None:
                query = query.where(KnowledgeBaseChangeJobRow.kb_id == kb_id)
            if status is not None:
                query = query.where(KnowledgeBaseChangeJobRow.status == status)
            rows = session.scalars(
                query.order_by(
                    KnowledgeBaseChangeJobRow.created_at,
                    KnowledgeBaseChangeJobRow.kb_id,
                    KnowledgeBaseChangeJobRow.change_job_id,
                ).limit(limit)
            ).all()
            return tuple(_to_job(row) for row in rows)

    @_translate_operational_failure
    def claim_next(
        self,
        *,
        kb_id: str | None,
        worker_id: str,
        lease_id: str,
        claimed_at: datetime,
        expires_at: datetime,
        stale_before: datetime,
    ) -> KnowledgeBaseChangeJobLease | None:
        if expires_at <= claimed_at:
            raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_CHANGE_LEASE_CONFLICT")
        with self._sessions() as session:
            _begin_immediate(session)
            query = select(KnowledgeBaseChangeJobRow).where(
                KnowledgeBaseChangeJobRow.status.in_(("queued", "running"))
            )
            if kb_id is not None:
                query = query.where(KnowledgeBaseChangeJobRow.kb_id == kb_id)
            rows = session.scalars(
                query.order_by(
                    KnowledgeBaseChangeJobRow.created_at,
                    KnowledgeBaseChangeJobRow.kb_id,
                    KnowledgeBaseChangeJobRow.change_job_id,
                )
            ).all()
            for row in rows:
                if row.status == "running" and not _lease_expired(
                    row,
                    occurred_at=claimed_at,
                    stale_before=stale_before,
                ):
                    continue
                if row.attempt_count >= row.max_attempts:
                    _mark_retry_exhausted(row, occurred_at=claimed_at)
                    _append_job_audit(
                        session,
                        row,
                        occurred_at=claimed_at,
                        query_id="knowledge_base_change_claim",
                        outcome="error",
                        reason="KNOWLEDGE_BASE_CHANGE_RETRY_EXHAUSTED",
                    )
                    continue
                row.status = "running"
                row.attempt_count += 1
                row.started_at = row.started_at or claimed_at.isoformat()
                row.updated_at = claimed_at.isoformat()
                row.completed_at = None
                row.error_json = None
                row.result_content_version_id = None
                _set_lease(
                    row,
                    worker_id=worker_id,
                    lease_id=lease_id,
                    fencing_token=row.attempt_count,
                    claimed_at=claimed_at,
                    expires_at=expires_at,
                )
                _append_job_audit(
                    session,
                    row,
                    occurred_at=claimed_at,
                    query_id="knowledge_base_change_claim",
                    outcome="ok",
                    reason="CHANGE_JOB_LEASED",
                )
                session.commit()
                job = _to_job(row)
                return KnowledgeBaseChangeJobLease(
                    lease_id=lease_id,
                    worker_id=worker_id,
                    job=job,
                    fencing_token=row.attempt_count,
                    claimed_at=claimed_at,
                    expires_at=expires_at,
                )
            session.commit()
            return None

    @_translate_operational_failure
    def release_for_retry(
        self,
        kb_id: str,
        change_job_id: str,
        *,
        worker_id: str,
        lease_id: str,
        fencing_token: int,
        occurred_at: datetime,
    ) -> KnowledgeBaseChangeJob:
        with self._sessions() as session:
            _begin_immediate(session)
            row = session.get(KnowledgeBaseChangeJobRow, (kb_id, change_job_id))
            if (
                row is None
                or row.status != "running"
                or not _lease_matches(
                    row,
                    worker_id=worker_id,
                    lease_id=lease_id,
                    fencing_token=fencing_token,
                    occurred_at=occurred_at,
                )
            ):
                session.rollback()
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_CHANGE_LEASE_CONFLICT")
            if row.attempt_count >= row.max_attempts:
                _mark_retry_exhausted(row, occurred_at=occurred_at)
                reason = "KNOWLEDGE_BASE_CHANGE_RETRY_EXHAUSTED"
                outcome = "error"
            else:
                _requeue(row, occurred_at=occurred_at)
                reason = "CHANGE_JOB_REQUEUED"
                outcome = "ok"
            _append_job_audit(
                session,
                row,
                occurred_at=occurred_at,
                query_id="knowledge_base_change_retry",
                outcome=outcome,
                reason=reason,
            )
            session.commit()
            return _to_job(row)

    @_translate_operational_failure
    def cancel_job(
        self,
        kb_id: str,
        change_job_id: str,
        *,
        actor_id: str,
        occurred_at: datetime,
    ) -> KnowledgeBaseChangeJob:
        with self._sessions() as session:
            _begin_immediate(session)
            row = session.get(KnowledgeBaseChangeJobRow, (kb_id, change_job_id))
            if row is None:
                session.rollback()
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_CHANGE_JOB_NOT_FOUND")
            if row.status == "cancelled":
                session.rollback()
                return _to_job(row)
            if row.status in {"succeeded", "failed"}:
                session.rollback()
                raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_CHANGE_JOB_CONFLICT")
            row.status = "cancelled"
            row.updated_at = occurred_at.isoformat()
            row.completed_at = occurred_at.isoformat()
            row.result_content_version_id = None
            row.error_json = None
            _clear_lease(row)
            _append_job_audit(
                session,
                row,
                occurred_at=occurred_at,
                query_id="knowledge_base_change_cancel",
                outcome="ok",
                reason="CHANGE_JOB_CANCELLED",
                extra_slot_keys=["authenticated_actor" if actor_id else "actor_missing"],
            )
            session.commit()
            return _to_job(row)

    @_translate_operational_failure
    def recover_expired(
        self,
        *,
        kb_id: str | None,
        occurred_at: datetime,
        stale_before: datetime,
        limit: int,
    ) -> tuple[KnowledgeBaseChangeJob, ...]:
        with self._sessions() as session:
            _begin_immediate(session)
            query = select(KnowledgeBaseChangeJobRow).where(
                KnowledgeBaseChangeJobRow.status == "running"
            )
            if kb_id is not None:
                query = query.where(KnowledgeBaseChangeJobRow.kb_id == kb_id)
            rows = session.scalars(
                query.order_by(
                    KnowledgeBaseChangeJobRow.updated_at,
                    KnowledgeBaseChangeJobRow.kb_id,
                    KnowledgeBaseChangeJobRow.change_job_id,
                )
            ).all()
            recovered: list[KnowledgeBaseChangeJob] = []
            for row in rows:
                if len(recovered) >= limit:
                    break
                if not _lease_expired(
                    row,
                    occurred_at=occurred_at,
                    stale_before=stale_before,
                ):
                    continue
                if row.attempt_count >= row.max_attempts:
                    _mark_retry_exhausted(row, occurred_at=occurred_at)
                    outcome = "error"
                    reason = "KNOWLEDGE_BASE_CHANGE_RETRY_EXHAUSTED"
                else:
                    _requeue(row, occurred_at=occurred_at)
                    outcome = "ok"
                    reason = "CHANGE_JOB_CRASH_RECOVERED"
                _append_job_audit(
                    session,
                    row,
                    occurred_at=occurred_at,
                    query_id="knowledge_base_change_recovery",
                    outcome=outcome,
                    reason=reason,
                )
                recovered.append(_to_job(row))
            session.commit()
            return tuple(recovered)

    @_translate_operational_failure
    def begin_attempt(
        self,
        kb_id: str,
        change_job_id: str,
        *,
        occurred_at: datetime,
    ) -> KnowledgeBaseChangeJob:
        with self._sessions() as session:
            _begin_immediate(session)
            row = session.get(KnowledgeBaseChangeJobRow, (kb_id, change_job_id))
            if row is None:
                session.rollback()
                raise KnowledgeBaseChangeConflict()
            if row.status in {"succeeded", "failed", "cancelled"}:
                session.rollback()
                return _to_job(row)
            lease = _read_lease(row)
            if lease is not None:
                if _parse_aware_datetime(lease["expires_at"]) > occurred_at:
                    session.rollback()
                    raise KnowledgeBaseChangeConflict()
                _clear_lease(row)
            if row.status not in {"queued", "running"} or row.attempt_count >= row.max_attempts:
                session.rollback()
                raise KnowledgeBaseStateTransitionError("KNOWLEDGE_BASE_CHANGE_NOT_RETRYABLE")
            row.status = "running"
            row.attempt_count += 1
            row.started_at = row.started_at or occurred_at.isoformat()
            row.updated_at = occurred_at.isoformat()
            session.commit()
            return _to_job(row)

    @_translate_operational_failure
    def commit_success(self, change: KnowledgeBaseChangeCommit) -> KnowledgeBaseChangeJob:
        with self._sessions() as session:
            _begin_immediate(session)
            kb = session.get(KnowledgeBaseRow, change.kb_id)
            if kb is None or kb.status != "active":
                session.rollback()
                raise KnowledgeBaseNotFoundError()
            if kb.emergency_disabled:
                session.rollback()
                raise KnowledgeBaseEmergencyDisabledError()
            job = session.get(
                KnowledgeBaseChangeJobRow,
                (change.kb_id, change.change_job_id),
            )
            if (
                job is None
                or job.status != "running"
                or job.attempt_count != change.expected_attempt_count
            ):
                session.rollback()
                raise KnowledgeBaseChangeConflict()
            if not _commit_envelope_matches_job(change, _to_job(job)):
                session.rollback()
                raise KnowledgeBaseChangeConflict()
            current_head = session.scalars(
                select(KnowledgeBaseContentVersionRow)
                .where(
                    KnowledgeBaseContentVersionRow.kb_id == change.kb_id,
                    KnowledgeBaseContentVersionRow.status == "ready",
                )
                .order_by(KnowledgeBaseContentVersionRow.version.desc())
                .limit(1)
            ).first()
            current_head_id = current_head.content_version_id if current_head is not None else None
            if current_head_id != change.expected_head_content_version_id:
                session.rollback()
                raise KnowledgeBaseChangeConflict()
            persisted_job = _to_job(job)
            if isinstance(persisted_job.change, RestoreDocumentChange):
                request = persisted_job.change
                deleted = (
                    session.execute(_deleted_files_query(change.kb_id, request.document_id))
                    .mappings()
                    .one_or_none()
                )
                document = session.get(
                    KnowledgeBaseDocumentRow, (change.kb_id, request.document_id)
                )
                if (
                    deleted is None
                    or deleted["source_content_version_id"] != request.source_content_version_id
                    or document is None
                    or document.emergency_disabled
                    or _file_purge_started(session, change.kb_id, request.document_id)
                ):
                    raise KnowledgeBaseChangeConflict()
                previous = session.get(
                    KnowledgeBaseContentManifestItemRow,
                    (
                        change.kb_id,
                        request.source_content_version_id,
                        request.document_id,
                    ),
                )
                restored = next(
                    item
                    for item in change.content_version.manifest
                    if item.document_id == request.document_id
                )
                if (
                    previous is None
                    or restored
                    != ContentVersionManifestItem.model_validate(previous, from_attributes=True)
                    or current_head is None
                    or tuple(item for item in change.content_version.manifest if item != restored)
                    != _to_content_version(session, current_head).manifest
                ):
                    raise KnowledgeBaseChangeConflict()
                document.tombstoned_at = None
            if isinstance(persisted_job.change, AddDocumentChange) and current_head is not None:
                duplicate = session.scalars(
                    select(KnowledgeBaseContentManifestItemRow)
                    .where(
                        KnowledgeBaseContentManifestItemRow.kb_id == change.kb_id,
                        KnowledgeBaseContentManifestItemRow.content_version_id
                        == current_head.content_version_id,
                        KnowledgeBaseContentManifestItemRow.content_hash
                        == persisted_job.change.content_hash,
                    )
                    .limit(1)
                ).first()
                if duplicate is not None:
                    session.rollback()
                    raise KnowledgeBaseDuplicateContentError()
            if current_head is None:
                legacy_count = int(
                    session.scalar(
                        select(func.count())
                        .select_from(IngestionJobRow)
                        .where(IngestionJobRow.kb_id == change.kb_id)
                    )
                    or 0
                )
                if legacy_count > 0:
                    session.rollback()
                    raise KnowledgeBaseBaselineRequiredError()
            max_version = int(
                session.scalar(
                    select(func.max(KnowledgeBaseContentVersionRow.version)).where(
                        KnowledgeBaseContentVersionRow.kb_id == change.kb_id
                    )
                )
                or 0
            )
            if change.content_version.version != max_version + 1:
                session.rollback()
                raise KnowledgeBaseChangeConflict()

            if change.document is not None:
                if (
                    session.get(
                        KnowledgeBaseDocumentRow,
                        (change.kb_id, change.document.document_id),
                    )
                    is not None
                ):
                    session.rollback()
                    raise KnowledgeBaseChangeConflict()
                session.add(_document_row(change.document))
                session.flush()
            if change.revision is not None:
                session.add(_revision_row(change.revision))
                session.flush()

            version = change.content_version
            version_row = KnowledgeBaseContentVersionRow(
                kb_id=version.kb_id,
                content_version_id=version.content_version_id,
                schema_version=version.schema_version,
                version=version.version,
                status="building",
                manifest_hash=version.manifest_hash,
                created_at=version.created_at.isoformat(),
                retain_until=version.retain_until.isoformat(),
                failure_code=None,
            )
            session.add(version_row)
            session.flush()
            for ordinal, item in enumerate(version.manifest):
                session.add(
                    KnowledgeBaseContentManifestItemRow(
                        kb_id=version.kb_id,
                        content_version_id=version.content_version_id,
                        document_id=item.document_id,
                        revision_id=item.revision_id,
                        revision_number=item.revision_number,
                        content_hash=item.content_hash,
                        display_name=item.display_name,
                        enabled=item.enabled,
                        ordinal=ordinal,
                    )
                )
            session.flush()
            version_row.status = "ready"

            if change.tombstoned_at is not None:
                document_id = job.change_json.get("document_id")
                document = session.get(
                    KnowledgeBaseDocumentRow,
                    (change.kb_id, document_id),
                )
                if document is None or document.tombstoned_at is not None:
                    session.rollback()
                    raise KnowledgeBaseChangeConflict()
                document.tombstoned_at = change.tombstoned_at.isoformat()

            completed_at = version.created_at.isoformat()
            job.status = "succeeded"
            job.result_content_version_id = version.content_version_id
            job.completed_at = completed_at
            job.updated_at = completed_at
            job.error_json = None
            _clear_lease(job)
            self._before_success_commit()
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise KnowledgeBaseChangeConflict() from exc
            return _to_job(job)

    @_translate_operational_failure
    def record_attempt_failure(
        self,
        kb_id: str,
        change_job_id: str,
        *,
        expected_attempt_count: int,
        occurred_at: datetime,
        error: SafeChangeJobError,
        worker_id: str | None = None,
        lease_id: str | None = None,
        fencing_token: int | None = None,
    ) -> KnowledgeBaseChangeJob:
        with self._sessions() as session:
            _begin_immediate(session)
            row = session.get(KnowledgeBaseChangeJobRow, (kb_id, change_job_id))
            if (
                row is None
                or row.status != "running"
                or row.attempt_count != expected_attempt_count
                or not _attempt_failure_lease_matches(
                    row,
                    worker_id=worker_id,
                    lease_id=lease_id,
                    fencing_token=fencing_token,
                    occurred_at=occurred_at,
                )
            ):
                session.rollback()
                raise KnowledgeBaseChangeConflict()
            terminal = not error.retryable or row.attempt_count >= row.max_attempts
            row.updated_at = occurred_at.isoformat()
            _clear_lease(row)
            if terminal:
                row.status = "failed"
                row.completed_at = occurred_at.isoformat()
                row.error_json = error.model_dump(mode="json")
            else:
                # Owner-frozen rule: intermediate failures are audit-only.
                row.completed_at = None
                row.error_json = None
            session.add(
                OutboxRow(
                    kind="release_op",
                    payload_json=_audit_payload(
                        request_id=change_job_id,
                        ts=occurred_at,
                        query_id="knowledge_base_change_attempt",
                        source_version=error.internal_error_ref,
                        row_count=row.attempt_count,
                        outcome="error",
                        reason=error.code,
                        slot_keys=[
                            "kb_id",
                            "attempt_count",
                            "retryable" if error.retryable else "nonretryable",
                            "terminal" if terminal else "intermediate",
                            error.message_key,
                        ],
                    ),
                    created_at=occurred_at.isoformat(),
                    attempts=0,
                )
            )
            session.commit()
            return _to_job(row)

    def _before_success_commit(self) -> None:
        """Deterministic fault seam used only by transaction rollback tests."""


def _file_purge_started(session, kb_id, document_id):
    receipt = KnowledgeBaseFilePurgeRow
    return (
        inspect(session.connection()).has_table(receipt.__tablename__)
        and session.get(receipt, (kb_id, document_id)) is not None
    )


def _deleted_files_query(kb_id: str, document_id: str | None = None):
    doc, item, version = (
        KnowledgeBaseDocumentRow,
        KnowledgeBaseContentManifestItemRow,
        KnowledgeBaseContentVersionRow,
    )
    candidates = (
        select(
            doc.document_id,
            doc.tombstoned_at.label("deleted_at"),
            item.display_name,
            item.content_version_id.label("source_content_version_id"),
            func.row_number()
            .over(partition_by=doc.document_id, order_by=version.version.desc())
            .label("rank"),
        )
        .select_from(doc)
        .join(item, and_(item.kb_id == doc.kb_id, item.document_id == doc.document_id))
        .join(
            version,
            and_(
                version.kb_id == item.kb_id, version.content_version_id == item.content_version_id
            ),
        )
        .where(doc.kb_id == kb_id, doc.tombstoned_at.is_not(None), version.status == "ready")
    )
    if document_id is not None:
        candidates = candidates.where(doc.document_id == document_id)
    latest = candidates.subquery().c
    return (
        select(
            latest.document_id,
            latest.display_name,
            latest.deleted_at,
            latest.source_content_version_id,
        )
        .where(latest.rank == 1)
        .order_by(latest.deleted_at.desc(), latest.document_id)
    )


def _commit_envelope_matches_job(
    change: KnowledgeBaseChangeCommit,
    job: KnowledgeBaseChangeJob,
) -> bool:
    """Validate every nested write against the scoped, persisted Job."""

    if (
        change.kb_id != job.kb_id
        or change.change_job_id != job.change_job_id
        or change.content_version.kb_id != change.kb_id
    ):
        return False
    if change.document is not None and change.document.kb_id != change.kb_id:
        return False
    if change.revision is not None and (
        change.revision.kb_id != change.kb_id
        or (
            change.document is not None
            and change.revision.document_id != change.document.document_id
        )
    ):
        return False

    request = job.change
    if isinstance(request, AddDocumentChange):
        return bool(
            job.base_content_version_id is None
            and change.document is not None
            and change.revision is not None
            and change.tombstoned_at is None
            and change.document.document_id == request.document_id
            and change.revision.document_id == request.document_id
            and change.revision.revision_id == request.revision_id
            and change.revision.content_hash == request.content_hash
            and _manifest_revision_matches(
                change.content_version,
                change.revision,
                expected_display_name=request.display_name,
            )
        )
    if isinstance(request, ReplaceDocumentChange):
        return bool(
            job.base_content_version_id == change.expected_head_content_version_id
            and change.document is None
            and change.revision is not None
            and change.tombstoned_at is None
            and change.revision.document_id == request.document_id
            and change.revision.revision_id == request.revision_id
            and change.revision.content_hash == request.content_hash
            and _manifest_revision_matches(change.content_version, change.revision)
        )
    if isinstance(request, RenameDocumentChange):
        item = next(
            (
                item
                for item in change.content_version.manifest
                if item.document_id == request.document_id
            ),
            None,
        )
        return bool(
            job.base_content_version_id == change.expected_head_content_version_id
            and change.document is None
            and change.revision is None
            and change.tombstoned_at is None
            and item is not None
            and item.display_name == request.display_name
        )
    if isinstance(request, SetDocumentEnabledChange):
        item = next(
            (
                item
                for item in change.content_version.manifest
                if item.document_id == request.document_id
            ),
            None,
        )
        return bool(
            job.base_content_version_id == change.expected_head_content_version_id
            and change.document is None
            and change.revision is None
            and change.tombstoned_at is None
            and item is not None
            and item.enabled is request.enabled
        )
    if isinstance(request, RestoreDocumentChange):
        return (
            job.base_content_version_id == change.expected_head_content_version_id
            and change.document is None
            and change.revision is None
            and change.tombstoned_at is None
            and any(
                item.document_id == request.document_id for item in change.content_version.manifest
            )
        )
    if isinstance(request, DeleteDocumentChange):
        return bool(
            job.base_content_version_id == change.expected_head_content_version_id
            and change.document is None
            and change.revision is None
            and change.tombstoned_at is not None
            and all(
                item.document_id != request.document_id for item in change.content_version.manifest
            )
        )
    return False


def _manifest_revision_matches(
    version: KnowledgeBaseContentVersion,
    revision: DocumentRevision,
    *,
    expected_display_name: str | None = None,
) -> bool:
    item = next(
        (item for item in version.manifest if item.document_id == revision.document_id),
        None,
    )
    return bool(
        item is not None
        and item.revision_id == revision.revision_id
        and item.revision_number == revision.revision_number
        and item.content_hash == revision.content_hash
        and (expected_display_name is None or item.display_name == expected_display_name)
    )


def _to_document(row: KnowledgeBaseDocumentRow) -> KnowledgeBaseDocument:
    return KnowledgeBaseDocument(
        schema_version=row.schema_version,
        document_id=row.document_id,
        kb_id=row.kb_id,
        created_at=row.created_at,
        tombstoned_at=row.tombstoned_at,
        emergency_disabled=row.emergency_disabled,
    )


def _to_revision(row: DocumentRevisionRow) -> DocumentRevision:
    return DocumentRevision(
        schema_version=row.schema_version,
        revision_id=row.revision_id,
        document_id=row.document_id,
        kb_id=row.kb_id,
        revision_number=row.revision_number,
        content_hash=row.content_hash,
        byte_size=row.byte_size,
        media_type=row.media_type,
        storage_ref=row.storage_ref,
        created_at=row.created_at,
        retain_until=row.retain_until,
    )


def _to_content_version(
    session: object,
    row: KnowledgeBaseContentVersionRow,
) -> KnowledgeBaseContentVersion:
    items = session.scalars(
        select(KnowledgeBaseContentManifestItemRow)
        .where(
            KnowledgeBaseContentManifestItemRow.kb_id == row.kb_id,
            KnowledgeBaseContentManifestItemRow.content_version_id == row.content_version_id,
        )
        .order_by(KnowledgeBaseContentManifestItemRow.ordinal)
    ).all()
    version = KnowledgeBaseContentVersion(
        schema_version=row.schema_version,
        content_version_id=row.content_version_id,
        kb_id=row.kb_id,
        version=row.version,
        status=row.status,
        manifest=tuple(
            ContentVersionManifestItem(
                document_id=item.document_id,
                revision_id=item.revision_id,
                revision_number=item.revision_number,
                content_hash=item.content_hash,
                display_name=item.display_name,
                enabled=item.enabled,
            )
            for item in items
        ),
        created_at=row.created_at,
        retain_until=row.retain_until,
        failure_code=row.failure_code,
    )
    if version.manifest_hash != row.manifest_hash:
        raise KnowledgeBaseChangeConflict()
    return version


def _document_row(document: KnowledgeBaseDocument) -> KnowledgeBaseDocumentRow:
    return KnowledgeBaseDocumentRow(
        kb_id=document.kb_id,
        document_id=document.document_id,
        schema_version=document.schema_version,
        created_at=document.created_at.isoformat(),
        tombstoned_at=(document.tombstoned_at.isoformat() if document.tombstoned_at else None),
        emergency_disabled=document.emergency_disabled,
    )


def _revision_row(revision: DocumentRevision) -> DocumentRevisionRow:
    return DocumentRevisionRow(
        kb_id=revision.kb_id,
        revision_id=revision.revision_id,
        document_id=revision.document_id,
        schema_version=revision.schema_version,
        revision_number=revision.revision_number,
        content_hash=revision.content_hash,
        byte_size=revision.byte_size,
        media_type=revision.media_type,
        storage_ref=revision.storage_ref,
        created_at=revision.created_at.isoformat(),
        retain_until=revision.retain_until.isoformat(),
    )


def _job_row(
    job: KnowledgeBaseChangeJob,
    *,
    request_fingerprint: str | None = None,
) -> KnowledgeBaseChangeJobRow:
    change_json = job.change.model_dump(mode="json")
    if request_fingerprint is not None:
        change_json[_REQUEST_FINGERPRINT_KEY] = _validated_request_fingerprint(request_fingerprint)
    return KnowledgeBaseChangeJobRow(
        kb_id=job.kb_id,
        change_job_id=job.change_job_id,
        schema_version=job.schema_version,
        idempotency_key=job.idempotency_key,
        status=job.status,
        change_json=change_json,
        attempt_count=job.attempt_count,
        max_attempts=job.max_attempts,
        base_content_version_id=job.base_content_version_id,
        result_content_version_id=job.result_content_version_id,
        created_at=job.created_at.isoformat(),
        updated_at=job.updated_at.isoformat(),
        started_at=_iso(job.started_at),
        completed_at=_iso(job.completed_at),
        error_json=job.error.model_dump(mode="json") if job.error else None,
    )


def _to_job(row: KnowledgeBaseChangeJobRow) -> KnowledgeBaseChangeJob:
    change_json = dict(row.change_json)
    change_json.pop(_REQUEST_FINGERPRINT_KEY, None)
    change_json.pop(_OPERATIONS_LEASE_KEY, None)
    return KnowledgeBaseChangeJob(
        schema_version=row.schema_version,
        change_job_id=row.change_job_id,
        kb_id=row.kb_id,
        idempotency_key=row.idempotency_key,
        status=row.status,
        change=change_json,
        attempt_count=row.attempt_count,
        max_attempts=row.max_attempts,
        base_content_version_id=row.base_content_version_id,
        result_content_version_id=row.result_content_version_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
        started_at=row.started_at,
        completed_at=row.completed_at,
        error=row.error_json,
    )


def _read_lease(row: KnowledgeBaseChangeJobRow) -> dict[str, object] | None:
    raw = row.change_json.get(_OPERATIONS_LEASE_KEY)
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) != {
        "worker_id",
        "lease_id",
        "fencing_token",
        "claimed_at",
        "expires_at",
    }:
        raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
    if (
        not isinstance(raw["worker_id"], str)
        or not raw["worker_id"]
        or not isinstance(raw["lease_id"], str)
        or not raw["lease_id"]
        or not isinstance(raw["fencing_token"], int)
        or raw["fencing_token"] != row.attempt_count
        or not isinstance(raw["claimed_at"], str)
        or not isinstance(raw["expires_at"], str)
    ):
        raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
    claimed_at = _parse_aware_datetime(raw["claimed_at"])
    expires_at = _parse_aware_datetime(raw["expires_at"])
    if expires_at <= claimed_at:
        raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
    return raw


def _set_lease(
    row: KnowledgeBaseChangeJobRow,
    *,
    worker_id: str,
    lease_id: str,
    fencing_token: int,
    claimed_at: datetime,
    expires_at: datetime,
) -> None:
    payload = dict(row.change_json)
    payload[_OPERATIONS_LEASE_KEY] = {
        "worker_id": worker_id,
        "lease_id": lease_id,
        "fencing_token": fencing_token,
        "claimed_at": claimed_at.isoformat(),
        "expires_at": expires_at.isoformat(),
    }
    row.change_json = payload


def _clear_lease(row: KnowledgeBaseChangeJobRow) -> None:
    if _OPERATIONS_LEASE_KEY not in row.change_json:
        return
    payload = dict(row.change_json)
    payload.pop(_OPERATIONS_LEASE_KEY, None)
    row.change_json = payload


def _lease_matches(
    row: KnowledgeBaseChangeJobRow,
    *,
    worker_id: str,
    lease_id: str,
    fencing_token: int,
    occurred_at: datetime,
) -> bool:
    lease = _read_lease(row)
    return bool(
        lease is not None
        and lease["worker_id"] == worker_id
        and lease["lease_id"] == lease_id
        and lease["fencing_token"] == fencing_token
        and row.attempt_count == fencing_token
        and _parse_aware_datetime(lease["expires_at"]) > occurred_at
    )


def _attempt_failure_lease_matches(
    row: KnowledgeBaseChangeJobRow,
    *,
    worker_id: str | None,
    lease_id: str | None,
    fencing_token: int | None,
    occurred_at: datetime,
) -> bool:
    """Require either no lease or the complete current lease identity."""

    lease_identity = (worker_id, lease_id, fencing_token)
    if all(value is None for value in lease_identity):
        return _read_lease(row) is None
    if any(value is None for value in lease_identity):
        return False
    assert worker_id is not None
    assert lease_id is not None
    assert fencing_token is not None
    return _lease_matches(
        row,
        worker_id=worker_id,
        lease_id=lease_id,
        fencing_token=fencing_token,
        occurred_at=occurred_at,
    )


def _lease_expired(
    row: KnowledgeBaseChangeJobRow,
    *,
    occurred_at: datetime,
    stale_before: datetime,
) -> bool:
    lease = _read_lease(row)
    if lease is not None:
        return _parse_aware_datetime(lease["expires_at"]) <= occurred_at
    return _parse_aware_datetime(row.updated_at) <= stale_before


def _requeue(row: KnowledgeBaseChangeJobRow, *, occurred_at: datetime) -> None:
    row.status = "queued"
    row.updated_at = occurred_at.isoformat()
    row.started_at = None
    row.completed_at = None
    row.result_content_version_id = None
    row.error_json = None
    _clear_lease(row)


def _mark_retry_exhausted(
    row: KnowledgeBaseChangeJobRow,
    *,
    occurred_at: datetime,
) -> None:
    row.status = "failed"
    row.updated_at = occurred_at.isoformat()
    row.completed_at = occurred_at.isoformat()
    row.result_content_version_id = None
    row.error_json = SafeChangeJobError(
        code="KNOWLEDGE_BASE_CHANGE_TEMPORARY_FAILURE",
        message_key="knowledge_base.change.retry_exhausted",
        retryable=True,
    ).model_dump(mode="json")
    _clear_lease(row)


def _append_job_audit(
    session: object,
    row: KnowledgeBaseChangeJobRow,
    *,
    occurred_at: datetime,
    query_id: str,
    outcome: str,
    reason: str,
    extra_slot_keys: list[str] | None = None,
) -> None:
    session.add(
        OutboxRow(
            kind="release_op",
            payload_json=_audit_payload(
                request_id=row.change_job_id,
                ts=occurred_at,
                query_id=query_id,
                source_version=None,
                row_count=row.attempt_count,
                outcome=outcome,
                reason=reason,
                slot_keys=["kb_id", "attempt_count", *(extra_slot_keys or [])],
            ),
            created_at=occurred_at.isoformat(),
            attempts=0,
        )
    )


def _parse_aware_datetime(value: object) -> datetime:
    if not isinstance(value, str):
        raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise KnowledgeBaseOperationsError("KNOWLEDGE_BASE_OPERATION_UNAVAILABLE")
    return parsed


def _begin_immediate(session: object) -> None:
    session.connection().exec_driver_sql("BEGIN IMMEDIATE")


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _audit_payload(
    *,
    request_id: str,
    ts: datetime,
    query_id: str,
    source_version: str | None,
    row_count: int,
    outcome: str,
    reason: str,
    slot_keys: list[str],
) -> dict[str, object]:
    # Shape is intentionally the existing AuditRecord contract consumed by
    # outbox_worker for kind=release_op. No filename, media type, bytes, path,
    # exception text, idempotency key, or secret is persisted.
    return {
        "request_id": request_id,
        "workspace_trace_id": None,
        "ts": ts.isoformat(),
        "db_slot": "knowledge_base_control_plane",
        "query_id": query_id,
        "release_id": None,
        "source_version": source_version,
        "query_type": "release_op",
        "slot_keys": slot_keys,
        "row_count": row_count,
        "outcome": outcome,
        "reason": reason,
        "latency_ms": 0,
        "schema_version": 1,
    }


def _validated_request_fingerprint(value: object) -> str:
    if not isinstance(value, str) or _SHA256_RE.fullmatch(value) is None:
        raise KnowledgeBaseChangeConflict()
    return value
