"""SQLite persistence for admin-safe Analysis Shadow comparisons."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import delete, select

from app.domain.agent_run.analysis import AnalysisKind
from app.domain.observability.analysis_shadow import (
    AnalysisShadowComparisonRecord,
    AnalysisShadowComparisonStore,
    AnalysisShadowVerdict,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import AnalysisShadowComparisonRow


class AnalysisShadowRecordConflict(RuntimeError):
    pass


class SqliteAnalysisShadowComparisonStore(AnalysisShadowComparisonStore):
    def __init__(
        self,
        sessions: SessionFactory,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._sessions = sessions
        self._clock = clock or (lambda: datetime.now(UTC))

    def append(
        self, record: AnalysisShadowComparisonRecord
    ) -> AnalysisShadowComparisonRecord:
        with self._sessions.begin() as session:
            existing = session.get(AnalysisShadowComparisonRow, record.comparison_id)
            if existing is not None:
                if existing.record_hash != record.record_hash:
                    raise AnalysisShadowRecordConflict(
                        "Analysis Shadow id already exists with different content"
                    )
                return AnalysisShadowComparisonRecord.model_validate(
                    existing.record_json
                )
            session.add(
                AnalysisShadowComparisonRow(
                    comparison_id=record.comparison_id,
                    request_id=record.request_ref.request_id,
                    trace_id=record.request_ref.trace_id,
                    agent_run_id=record.request_ref.agent_run_id,
                    analysis_kind=record.analysis_kind,
                    capability_id=record.legacy.capability_id,
                    verdict=record.verdict,
                    record_hash=record.record_hash,
                    record_json=record.model_dump(mode="json"),
                    created_at=_utc_iso(record.created_at),
                    expires_at=_utc_iso(record.expires_at),
                )
            )
        return record

    def get(self, comparison_id: str) -> AnalysisShadowComparisonRecord | None:
        now = self._utc_now().isoformat()
        with self._sessions() as session:
            row = session.scalar(
                select(AnalysisShadowComparisonRow).where(
                    AnalysisShadowComparisonRow.comparison_id == comparison_id,
                    AnalysisShadowComparisonRow.expires_at > now,
                )
            )
        return (
            AnalysisShadowComparisonRecord.model_validate(row.record_json)
            if row is not None
            else None
        )

    def list_records(
        self,
        *,
        verdict: AnalysisShadowVerdict | None = None,
        analysis_kind: AnalysisKind | None = None,
        capability_id: str | None = None,
    ) -> list[AnalysisShadowComparisonRecord]:
        now = self._utc_now().isoformat()
        statement = select(AnalysisShadowComparisonRow).where(
            AnalysisShadowComparisonRow.expires_at > now
        )
        if verdict is not None:
            statement = statement.where(AnalysisShadowComparisonRow.verdict == verdict)
        if analysis_kind is not None:
            statement = statement.where(
                AnalysisShadowComparisonRow.analysis_kind == analysis_kind
            )
        if capability_id is not None:
            statement = statement.where(
                AnalysisShadowComparisonRow.capability_id == capability_id
            )
        statement = statement.order_by(
            AnalysisShadowComparisonRow.created_at.desc(),
            AnalysisShadowComparisonRow.comparison_id.desc(),
        )
        with self._sessions() as session:
            rows = list(session.scalars(statement))
        return [
            AnalysisShadowComparisonRecord.model_validate(row.record_json)
            for row in rows
        ]

    def purge_expired(self, *, limit: int = 1000) -> int:
        if not 1 <= limit <= 10_000:
            raise ValueError("Analysis Shadow purge limit is out of bounds")
        now = self._utc_now().isoformat()
        with self._sessions.begin() as session:
            ids = list(
                session.scalars(
                    select(AnalysisShadowComparisonRow.comparison_id)
                    .where(AnalysisShadowComparisonRow.expires_at <= now)
                    .order_by(AnalysisShadowComparisonRow.expires_at)
                    .limit(limit)
                )
            )
            if ids:
                session.execute(
                    delete(AnalysisShadowComparisonRow).where(
                        AnalysisShadowComparisonRow.comparison_id.in_(ids)
                    )
                )
        return len(ids)

    def _utc_now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Analysis Shadow store clock must be timezone-aware")
        return value.astimezone(UTC)


def _utc_iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Analysis Shadow timestamps must be timezone-aware")
    return value.astimezone(UTC).isoformat()

