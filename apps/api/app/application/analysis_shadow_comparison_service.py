"""Read/write application service for Analysis Shadow comparisons."""

from __future__ import annotations

from app.domain.agent_run.analysis import AnalysisKind
from app.domain.observability.analysis_shadow import (
    AnalysisShadowComparisonPage,
    AnalysisShadowComparisonRecord,
    AnalysisShadowComparisonStore,
    AnalysisShadowComparisonSummary,
    AnalysisShadowVerdict,
)


class AnalysisShadowComparisonNotFound(LookupError):
    pass


class AnalysisShadowComparisonService:
    def __init__(self, store: AnalysisShadowComparisonStore) -> None:
        self._store = store

    def record_best_effort(
        self, record: AnalysisShadowComparisonRecord
    ) -> AnalysisShadowComparisonRecord | None:
        try:
            return self._store.append(record)
        except Exception:
            return None

    def detail(self, comparison_id: str) -> AnalysisShadowComparisonRecord:
        record = self._store.get(comparison_id)
        if record is None:
            raise AnalysisShadowComparisonNotFound(comparison_id)
        return record

    def list_page(
        self,
        *,
        page: int,
        page_size: int,
        verdict: AnalysisShadowVerdict | None = None,
        analysis_kind: AnalysisKind | None = None,
        capability_id: str | None = None,
    ) -> AnalysisShadowComparisonPage:
        if page < 1 or not 1 <= page_size <= 200:
            raise ValueError("Analysis Shadow pagination is out of bounds")
        records = self._store.list_records(
            verdict=verdict,
            analysis_kind=analysis_kind,
            capability_id=capability_id,
        )
        return AnalysisShadowComparisonPage.build(
            records,
            page=page,
            page_size=page_size,
        )

    def summary(self) -> AnalysisShadowComparisonSummary:
        records = self._store.list_records()
        return AnalysisShadowComparisonSummary(
            total=len(records),
            verified=sum(item.verdict == "shadow_verified" for item in records),
            limited=sum(
                item.verdict == "shadow_verified_with_limitations"
                for item in records
            ),
            routing_gaps=sum(item.verdict == "routing_gap" for item in records),
            evidence_gaps=sum(item.verdict == "evidence_gap" for item in records),
            analysis_gaps=sum(
                item.verdict in {"analysis_gap", "budget_exceeded", "not_comparable"}
                for item in records
            ),
            errors=sum(item.verdict == "shadow_error" for item in records),
            updated_at=max((item.created_at for item in records), default=None),
        )

    def purge_expired(self, *, limit: int = 1000) -> int:
        return self._store.purge_expired(limit=limit)

