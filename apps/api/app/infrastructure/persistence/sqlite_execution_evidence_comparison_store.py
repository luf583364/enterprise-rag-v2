"""SQLite implementation of the payload-free EE-11 comparison store."""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import delete, select

from app.domain.observability.execution_evidence_comparison import (
    ComparisonVerdict,
    ExecutionEvidenceComparisonPage,
    ExecutionEvidenceComparisonRecord,
    ExecutionEvidenceComparisonSummary,
)
from app.domain.observability.execution_evidence_trace import OrchestrationGraphView
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import ExecutionEvidenceComparisonRow


class ComparisonRecordConflict(RuntimeError):
    pass


class SqliteExecutionEvidenceComparisonStore:
    def __init__(
        self,
        sessions: SessionFactory,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._sessions = sessions
        self._clock = clock or (lambda: datetime.now(UTC))

    def append(
        self,
        record: ExecutionEvidenceComparisonRecord,
        *,
        graph: OrchestrationGraphView | None = None,
    ) -> ExecutionEvidenceComparisonRecord:
        if graph is not None and (
            record.graph_ref != graph.graph_id or record.graph_hash != graph.graph_hash
        ):
            raise ValueError("comparison graph does not match record ref/hash")
        with self._sessions.begin() as session:
            existing = session.get(ExecutionEvidenceComparisonRow, record.comparison_id)
            if existing is not None:
                if existing.record_hash != record.record_hash:
                    raise ComparisonRecordConflict(
                        "comparison id already exists with different content"
                    )
                return ExecutionEvidenceComparisonRecord.model_validate(
                    existing.record_json
                )
            session.add(
                ExecutionEvidenceComparisonRow(
                    comparison_id=record.comparison_id,
                    request_id=record.request_ref.request_id,
                    trace_id=record.request_ref.trace_id,
                    agent_run_id=record.request_ref.agent_run_id,
                    verdict=record.verdict,
                    comparability=record.comparability,
                    release_id=record.v1.lineage.runtime_ref.release_id,
                    runtime_data_profile_id=(
                        record.v1.lineage.runtime_ref.runtime_data_profile_id
                    ),
                    capability_ids_json=list(record.capability_ids),
                    data_control_block_count=(
                        record.v1.governance.data_control_block_count
                    ),
                    latency_delta_ms=record.latency_delta_ms,
                    record_hash=record.record_hash,
                    record_json=record.model_dump(mode="json"),
                    graph_json=(graph.model_dump(mode="json") if graph else None),
                    created_at=_utc_iso(record.created_at),
                    expires_at=_utc_iso(record.expires_at),
                )
            )
        return record

    def get(self, comparison_id: str) -> ExecutionEvidenceComparisonRecord | None:
        now = self._utc_now().isoformat()
        with self._sessions() as session:
            row = session.scalar(
                select(ExecutionEvidenceComparisonRow).where(
                    ExecutionEvidenceComparisonRow.comparison_id == comparison_id,
                    ExecutionEvidenceComparisonRow.expires_at > now,
                )
            )
        return (
            ExecutionEvidenceComparisonRecord.model_validate(row.record_json)
            if row is not None
            else None
        )

    def get_graph(self, comparison_id: str) -> OrchestrationGraphView | None:
        now = self._utc_now().isoformat()
        with self._sessions() as session:
            row = session.scalar(
                select(ExecutionEvidenceComparisonRow).where(
                    ExecutionEvidenceComparisonRow.comparison_id == comparison_id,
                    ExecutionEvidenceComparisonRow.expires_at > now,
                )
            )
        if row is None or row.graph_json is None:
            return None
        return OrchestrationGraphView.model_validate(row.graph_json)

    def list_page(
        self,
        *,
        page: int,
        page_size: int,
        verdict: ComparisonVerdict | None = None,
        capability_id: str | None = None,
    ) -> ExecutionEvidenceComparisonPage:
        if page < 1 or not 1 <= page_size <= 200:
            raise ValueError("comparison pagination is out of bounds")
        now = self._utc_now().isoformat()
        statement = select(ExecutionEvidenceComparisonRow).where(
            ExecutionEvidenceComparisonRow.expires_at > now
        )
        if verdict is not None:
            statement = statement.where(
                ExecutionEvidenceComparisonRow.verdict == verdict
            )
        statement = statement.order_by(
            ExecutionEvidenceComparisonRow.created_at.desc(),
            ExecutionEvidenceComparisonRow.comparison_id.desc(),
        )
        with self._sessions() as session:
            rows = list(session.scalars(statement))
        if capability_id is not None:
            rows = [item for item in rows if capability_id in item.capability_ids_json]
        total = len(rows)
        offset = (page - 1) * page_size
        selected = rows[offset : offset + page_size]
        return ExecutionEvidenceComparisonPage(
            items=tuple(
                ExecutionEvidenceComparisonRecord.model_validate(item.record_json)
                for item in selected
            ),
            page=page,
            page_size=page_size,
            total=total,
            pages=math.ceil(total / page_size) if total else 0,
        )

    def aggregate(self) -> ExecutionEvidenceComparisonSummary:
        page = self.list_page(page=1, page_size=200)
        items = list(page.items)
        next_page = 2
        while len(items) < page.total:
            items.extend(
                self.list_page(page=next_page, page_size=200).items
            )
            next_page += 1
        verdicts = {name: 0 for name in _VERDICTS}
        for item in items:
            verdicts[item.verdict] += 1
        comparable = sum(item.comparability == "comparable" for item in items)
        deltas = sorted(item.latency_delta_ms for item in items)
        p95 = deltas[max(math.ceil(len(deltas) * 0.95) - 1, 0)] if deltas else 0
        return ExecutionEvidenceComparisonSummary(
            total=len(items),
            comparable=comparable,
            match=verdicts["match"],
            expected_governance_delta=verdicts["expected_governance_delta"],
            mismatch=verdicts["mismatch"],
            incomplete=verdicts["incomplete"],
            comparison_error=verdicts["comparison_error"],
            data_control_blocks=sum(
                item.v1.governance.data_control_block_count for item in items
            ),
            match_rate=(
                (
                    verdicts["match"]
                    + verdicts["expected_governance_delta"]
                )
                / comparable
                if comparable
                else 0.0
            ),
            p95_latency_delta_ms=p95,
            updated_at=max((item.created_at for item in items), default=None),
        )

    def purge_expired(self, *, limit: int = 1000) -> int:
        if not 1 <= limit <= 10_000:
            raise ValueError("comparison purge limit is out of bounds")
        now = self._utc_now().isoformat()
        with self._sessions.begin() as session:
            ids = list(
                session.scalars(
                    select(ExecutionEvidenceComparisonRow.comparison_id)
                    .where(ExecutionEvidenceComparisonRow.expires_at <= now)
                    .order_by(ExecutionEvidenceComparisonRow.expires_at)
                    .limit(limit)
                )
            )
            if ids:
                session.execute(
                    delete(ExecutionEvidenceComparisonRow).where(
                        ExecutionEvidenceComparisonRow.comparison_id.in_(ids)
                    )
                )
        return len(ids)

    def _utc_now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("comparison store clock must be timezone-aware")
        return value.astimezone(UTC)


_VERDICTS = (
    "match",
    "expected_governance_delta",
    "mismatch",
    "incomplete",
    "comparison_error",
)


def _utc_iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("comparison timestamps must be timezone-aware")
    return value.astimezone(UTC).isoformat()
