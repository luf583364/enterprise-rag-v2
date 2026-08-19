"""Read-only validation adapter for legacy knowledge-base content baselines."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime

from sqlalchemy import func, select

from app.domain.knowledge_base.baseline import (
    BaselineImportItemV1,
    BaselineImportPlanV1,
    KnowledgeBaseBaselineError,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    DocumentRevisionRow,
    IndexVersionRow,
    IngestionJobRow,
    KnowledgeBaseActivationEventRow,
    KnowledgeBaseChangeJobRow,
    KnowledgeBaseContentVersionRow,
    KnowledgeBaseDocumentRow,
    KnowledgeBaseProfileDraftRow,
    KnowledgeBaseProfileIndexMemberRow,
    KnowledgeBaseProfileVersionRow,
    KnowledgeBaseReleaseRow,
    KnowledgeBaseRow,
    KnowledgeBaseTableFactIndexVersionRow,
)
from app.infrastructure.storage.file_store import FileStore


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class SqliteLegacyKnowledgeBaseBaselineSource:
    """Produces a safe plan only when every current legacy source is provable."""

    def __init__(self, sessions: SessionFactory, files: FileStore) -> None:
        self._sessions = sessions
        self._files = files

    def inspect(self, kb_id: str, *, inspected_at: datetime) -> BaselineImportPlanV1:
        with self._sessions() as session:
            kb = session.get(KnowledgeBaseRow, kb_id)
            if kb is None or kb.status != "active":
                raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_KB_NOT_ACTIVE")
            if kb.emergency_disabled:
                raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_KB_EMERGENCY_DISABLED")
            if (
                kb.migration_state != "legacy"
                or kb.active_release_id is not None
                or _has_versioned_lineage(session, kb_id)
            ):
                raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_ALREADY_VERSIONED")
            rows = session.scalars(
                select(IngestionJobRow)
                .where(IngestionJobRow.kb_id == kb_id)
                .order_by(IngestionJobRow.file_id)
            ).all()
            row_version = kb.row_version

        if not rows:
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_SOURCE_EMPTY")
        expected_paths = []
        items: list[BaselineImportItemV1] = []
        seen_stems: set[str] = set()
        for row in rows:
            if row.status != "ready" or row.enabled is not True:
                raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_JOB_NOT_READY")
            if (
                not isinstance(row.content_hash, str)
                or _SHA256_RE.fullmatch(row.content_hash) is None
            ):
                raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_HASH_MISSING")
            path = self._files.path_for_file(kb_id, row.file_id)
            if path is None:
                raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_RAW_MISSING")
            if path.stem in seen_stems:
                raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_RAW_AMBIGUOUS")
            seen_stems.add(path.stem)
            try:
                payload = path.read_bytes()
            except OSError as exc:
                raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_RAW_UNREADABLE") from exc
            if hashlib.sha256(payload).hexdigest() != row.content_hash:
                raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_HASH_MISMATCH")
            expected_paths.append(path)
            items.append(
                BaselineImportItemV1(
                    job_id=row.job_id,
                    document_id=row.file_id,
                    display_name=row.file_name,
                    media_type=row.content_type or "application/octet-stream",
                    content_hash=row.content_hash,
                    byte_size=len(payload),
                    source_updated_at=_aware_source_time(row.updated_at or row.created_at),
                )
            )

        actual_paths = self._files.list_legacy_files(kb_id)
        if {path.resolve() for path in actual_paths} != {path.resolve() for path in expected_paths}:
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_ORPHAN_RAW")
        return BaselineImportPlanV1(
            kb_id=kb_id,
            expected_kb_row_version=row_version,
            inspected_at=inspected_at,
            items=tuple(items),
        )

    def read_document(self, kb_id: str, document_id: str) -> bytes:
        payload = self._files.read(kb_id, document_id)
        if payload is None:
            raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_RAW_MISSING")
        return payload


def _has_versioned_lineage(session: object, kb_id: str) -> bool:
    scoped_types = (
        KnowledgeBaseDocumentRow,
        DocumentRevisionRow,
        KnowledgeBaseContentVersionRow,
        KnowledgeBaseTableFactIndexVersionRow,
        KnowledgeBaseProfileDraftRow,
        KnowledgeBaseProfileVersionRow,
        KnowledgeBaseReleaseRow,
        KnowledgeBaseActivationEventRow,
        KnowledgeBaseChangeJobRow,
    )
    for row_type in scoped_types:
        count = session.scalar(
            select(func.count()).select_from(row_type).where(row_type.kb_id == kb_id)
        )
        if int(count or 0) > 0:
            return True
    document_indexes = session.scalar(
        select(func.count())
        .select_from(IndexVersionRow)
        .where(
            IndexVersionRow.kb_id == kb_id,
            IndexVersionRow.schema_version == "knowledge-base-document-index-version.v1",
        )
    )
    profile_members = session.scalar(
        select(func.count())
        .select_from(KnowledgeBaseProfileIndexMemberRow)
        .where(KnowledgeBaseProfileIndexMemberRow.kb_id == kb_id)
    )
    return int(document_indexes or 0) > 0 or int(profile_members or 0) > 0


def _aware_source_time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_SOURCE_TIME_INVALID") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise KnowledgeBaseBaselineError("KNOWLEDGE_BASE_BASELINE_SOURCE_TIME_INVALID")
    return parsed
