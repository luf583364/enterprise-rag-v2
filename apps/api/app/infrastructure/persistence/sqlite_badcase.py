"""SQLite-backed bad-case store (P0-4 skeleton).

Contract owner: Claude (docs/decisions/p0_p4_alignment_plan.md §P0-4).
Implementation: Codex — replace NotImplementedError bodies, keep signatures.

Drop-in for domain.observability.badcase.BadCaseStore (same 3 public methods).
The isolation gate stays in the domain: promote() MUST call
domain.observability.badcase.assert_isolated(query, frozen_eval_texts) and let
IsolationBlocked propagate — persistence must not weaken iron law #6 (frozen
eval isolation, Jaccard >= 0.8 blocks).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select, update

from app.domain.observability.badcase import (
    BadCaseNotPending,
    BadCaseRecord,
    BadCaseReviewConflict,
    apply_governed_review,
    assert_isolated,
    require_governed_review_revision,
)
from app.domain.observability.badcase_review_link import BadCaseReviewLinkV1
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import BadCaseRow


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SqliteBadCaseStore:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def capture_pending(
        self, query: str, *, label: str = "", metadata: dict | None = None
    ) -> BadCaseRecord:
        """Insert a pending BadCaseRow (uuid case_id, created_at now, status
        pending). Return the pydantic record — same shape as the in-memory
        store so /api/observability/badcases needs no changes."""
        record = BadCaseRecord(
            case_id=str(uuid.uuid4()),
            query=query,
            label=label,
            metadata=metadata or {},
            created_at=_now_iso(),
        )
        with self._sessions() as session:
            session.add(
                BadCaseRow(
                    case_id=record.case_id,
                    status=record.status,
                    query=record.query,
                    label=record.label,
                    metadata_json=record.metadata,
                    created_at=record.created_at,
                    promoted_at=record.promoted_at,
                )
            )
            session.commit()
        return record

    def list(self, *, status: str | None = None) -> list[BadCaseRecord]:
        """Newest first; optional status filter (pending|promoted)."""
        with self._sessions() as session:
            statement = select(BadCaseRow)
            if status is not None:
                statement = statement.where(BadCaseRow.status == status)
            rows = session.scalars(statement.order_by(BadCaseRow.created_at.desc())).all()
            return [_to_record(row) for row in rows]

    def get(self, case_id: str) -> BadCaseRecord | None:
        with self._sessions() as session:
            row = session.get(BadCaseRow, case_id)
            return _to_record(row) if row is not None else None

    def update_review(
        self,
        case_id: str,
        *,
        label: str | None = None,
        metadata: dict | None = None,
    ) -> BadCaseRecord:
        with self._sessions() as session:
            row = session.get(BadCaseRow, case_id)
            if row is None:
                raise KeyError(case_id)
            if row.status != "pending":
                raise BadCaseNotPending(case_id, row.status)
            if label is not None:
                row.label = label
            if metadata:
                next_metadata = dict(row.metadata_json or {})
                next_metadata.update(metadata)
                row.metadata_json = next_metadata
            session.commit()
            return _to_record(row)

    def save_governed_review(
        self,
        case_id: str,
        *,
        review: BadCaseReviewLinkV1,
        expected_revision: int | None,
    ) -> BadCaseRecord:
        with self._sessions() as session:
            row = session.get(BadCaseRow, case_id)
            if row is None:
                raise KeyError(case_id)
            record = _to_record(row)
            reviewed = apply_governed_review(
                record,
                review=review,
                expected_revision=expected_revision,
            )
            result = session.execute(
                update(BadCaseRow)
                .where(
                    BadCaseRow.case_id == case_id,
                    BadCaseRow.status == "pending",
                    BadCaseRow.metadata_json == record.metadata,
                )
                .values(label=reviewed.label, metadata_json=reviewed.metadata)
            )
            if result.rowcount != 1:
                session.rollback()
                raise BadCaseReviewConflict(
                    case_id,
                    expected_revision=expected_revision,
                    current_revision=None,
                    reason="concurrent_write",
                )
            session.commit()
            return reviewed

    def promote(self, case_id: str, *, frozen_eval_texts: list[str]) -> BadCaseRecord:
        """assert_isolated first (IsolationBlocked propagates untouched), then
        flip status→promoted + set promoted_at. KeyError when case_id absent
        (matches in-memory store, which the route maps to 404); BadCaseNotPending
        when the case already left the pending state (route maps to 409)."""
        with self._sessions() as session:
            row = session.get(BadCaseRow, case_id)
            if row is None:
                raise KeyError(case_id)
            if row.status != "pending":
                raise BadCaseNotPending(case_id, row.status)
            assert_isolated(row.query, frozen_eval_texts)
            row.status = "promoted"
            row.promoted_at = _now_iso()
            session.commit()
            return _to_record(row)

    def reject(self, case_id: str) -> BadCaseRecord:
        """Terminal, no isolation check. KeyError when case_id absent;
        BadCaseNotPending when already promoted/rejected."""
        with self._sessions() as session:
            row = session.get(BadCaseRow, case_id)
            if row is None:
                raise KeyError(case_id)
            if row.status != "pending":
                raise BadCaseNotPending(case_id, row.status)
            row.status = "rejected"
            session.commit()
            return _to_record(row)

    def promote_governed(
        self,
        case_id: str,
        *,
        expected_review_revision: int,
        frozen_eval_texts: list[str],
    ) -> BadCaseRecord:
        with self._sessions() as session:
            row = session.get(BadCaseRow, case_id)
            if row is None:
                raise KeyError(case_id)
            record = _to_record(row)
            if record.status != "pending":
                raise BadCaseNotPending(case_id, record.status)
            require_governed_review_revision(record, expected_review_revision)
            assert_isolated(record.query, frozen_eval_texts)
            promoted_at = _now_iso()
            result = session.execute(
                update(BadCaseRow)
                .where(
                    BadCaseRow.case_id == case_id,
                    BadCaseRow.status == "pending",
                    BadCaseRow.metadata_json == record.metadata,
                )
                .values(status="promoted", promoted_at=promoted_at)
            )
            if result.rowcount != 1:
                session.rollback()
                raise BadCaseReviewConflict(
                    case_id,
                    expected_revision=expected_review_revision,
                    current_revision=None,
                    reason="concurrent_write",
                )
            session.commit()
            return record.model_copy(update={"status": "promoted", "promoted_at": promoted_at})

    def reject_governed(
        self,
        case_id: str,
        *,
        expected_review_revision: int,
    ) -> BadCaseRecord:
        with self._sessions() as session:
            row = session.get(BadCaseRow, case_id)
            if row is None:
                raise KeyError(case_id)
            record = _to_record(row)
            if record.status != "pending":
                raise BadCaseNotPending(case_id, record.status)
            require_governed_review_revision(record, expected_review_revision)
            result = session.execute(
                update(BadCaseRow)
                .where(
                    BadCaseRow.case_id == case_id,
                    BadCaseRow.status == "pending",
                    BadCaseRow.metadata_json == record.metadata,
                )
                .values(status="rejected")
            )
            if result.rowcount != 1:
                session.rollback()
                raise BadCaseReviewConflict(
                    case_id,
                    expected_revision=expected_review_revision,
                    current_revision=None,
                    reason="concurrent_write",
                )
            session.commit()
            return record.model_copy(update={"status": "rejected"})


def _to_record(row: BadCaseRow) -> BadCaseRecord:
    return BadCaseRecord(
        case_id=row.case_id,
        status=row.status,
        query=row.query,
        label=row.label,
        metadata=dict(row.metadata_json or {}),
        created_at=row.created_at,
        promoted_at=row.promoted_at,
    )
