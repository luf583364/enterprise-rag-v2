"""Deterministic comparison and read service for EE-11."""

from __future__ import annotations

from datetime import timedelta

from app.application.replay_service import ReplayAccessService
from app.domain.observability.execution_evidence_comparison import (
    ComparisonDimensionResult,
    ComparisonSideProjection,
    ComparisonVerdict,
    ExecutionEvidenceComparisonInput,
    ExecutionEvidenceComparisonPage,
    ExecutionEvidenceComparisonRecord,
    ExecutionEvidenceComparisonStore,
    ExecutionEvidenceComparisonSummary,
    SafeResultDimensionProjection,
)
from app.domain.observability.execution_evidence_trace import OrchestrationGraphView
from app.domain.observability.replay import (
    ExecutionEvidenceReplayControl,
    ReplayAccessPurpose,
    ReplayReadPrincipal,
    ReplayReadRequest,
)
from app.domain.query_routing.hashing import canonical_sha256


class ExecutionEvidenceComparisonEngine:
    """Compare only safe projections from one already-executed result."""

    def compare(
        self, source: ExecutionEvidenceComparisonInput
    ) -> ExecutionEvidenceComparisonRecord:
        lineage = _compare_lineage(source.legacy, source.v1)
        dimensions: list[ComparisonDimensionResult] = [lineage]
        comparable = lineage.outcome != "not_comparable"
        if comparable:
            dimensions.extend(
                (
                    _status_dimension(source.legacy, source.v1),
                    _count_dimension(
                        "data_access_count",
                        source.legacy.data_access_count,
                        source.v1.data_access_count,
                    ),
                    _count_dimension(
                        "memory_read_count",
                        source.legacy.memory_read_count,
                        source.v1.memory_read_count,
                    ),
                )
            )
            dimensions.extend(_compare_result_dimensions(source.legacy, source.v1))
            dimensions.append(_compare_governance(source.legacy, source.v1))

        verdict = _overall_verdict(
            comparable=comparable,
            legacy=source.legacy,
            v1=source.v1,
            dimensions=tuple(dimensions),
        )
        fingerprint = canonical_sha256(
            {
                "request_ref": source.request_ref.model_dump(mode="json"),
                "capability_ids": source.capability_ids,
                "legacy": source.legacy.model_dump(mode="json"),
                "v1": source.v1.model_dump(mode="json"),
                "graph_ref": source.graph_ref,
                "graph_hash": source.graph_hash,
                "restricted_replay_ref": source.restricted_replay_ref,
            }
        )
        return ExecutionEvidenceComparisonRecord(
            comparison_id=f"comparison-{fingerprint[:24]}",
            request_ref=source.request_ref,
            capability_ids=source.capability_ids,
            legacy=source.legacy,
            v1=source.v1,
            comparability="comparable" if comparable else "not_comparable",
            verdict=verdict,
            dimensions=tuple(dimensions),
            graph_ref=source.graph_ref,
            graph_hash=source.graph_hash,
            restricted_replay_ref=source.restricted_replay_ref,
            latency_delta_ms=source.v1.duration_ms - source.legacy.duration_ms,
            created_at=source.created_at,
            expires_at=source.created_at + timedelta(days=source.retention_days),
        )


class ComparisonNotFound(LookupError):
    pass


class ComparisonGraphNotFound(LookupError):
    pass


class ComparisonRestrictedViewUnavailable(LookupError):
    pass


class ExecutionEvidenceComparisonService:
    def __init__(
        self,
        store: ExecutionEvidenceComparisonStore,
        *,
        engine: ExecutionEvidenceComparisonEngine | None = None,
        replay_access: ReplayAccessService | None = None,
        retention_days: int = 30,
    ) -> None:
        if not 1 <= retention_days <= 365:
            raise ValueError("comparison retention days must be between 1 and 365")
        self._store = store
        self._engine = engine or ExecutionEvidenceComparisonEngine()
        self._replay_access = replay_access
        self._retention_days = retention_days

    def record(
        self,
        source: ExecutionEvidenceComparisonInput,
        *,
        graph: OrchestrationGraphView | None = None,
    ) -> ExecutionEvidenceComparisonRecord:
        governed_source = source.model_copy(
            update={"retention_days": self._retention_days}
        )
        record = self._engine.compare(governed_source)
        if graph is not None:
            if graph.request_ref != source.request_ref:
                raise ValueError("comparison graph request lineage mismatch")
            if source.graph_ref != graph.graph_id or source.graph_hash != graph.graph_hash:
                raise ValueError("comparison graph ref/hash mismatch")
        elif source.graph_ref is not None:
            raise ValueError("comparison declaring a graph must provide the graph snapshot")
        return self._store.append(record, graph=graph)

    def record_best_effort(
        self,
        source: ExecutionEvidenceComparisonInput,
        *,
        graph: OrchestrationGraphView | None = None,
    ) -> ExecutionEvidenceComparisonRecord | None:
        """Shadow-only boundary: comparison failure can never alter the caller result."""

        try:
            return self.record(source, graph=graph)
        except Exception:
            return None

    def summary(self) -> ExecutionEvidenceComparisonSummary:
        return self._store.aggregate()

    def list_page(
        self,
        *,
        page: int,
        page_size: int,
        verdict: ComparisonVerdict | None = None,
        capability_id: str | None = None,
    ) -> ExecutionEvidenceComparisonPage:
        return self._store.list_page(
            page=page,
            page_size=page_size,
            verdict=verdict,
            capability_id=capability_id,
        )

    def detail(self, comparison_id: str) -> ExecutionEvidenceComparisonRecord:
        record = self._store.get(comparison_id)
        if record is None:
            raise ComparisonNotFound(comparison_id)
        return record

    def graph(self, comparison_id: str) -> OrchestrationGraphView:
        if self._store.get(comparison_id) is None:
            raise ComparisonNotFound(comparison_id)
        graph = self._store.get_graph(comparison_id)
        if graph is None:
            raise ComparisonGraphNotFound(comparison_id)
        return graph

    def restricted_control(
        self,
        comparison_id: str,
        *,
        actor_id: str,
        purpose: ReplayAccessPurpose,
    ) -> ExecutionEvidenceReplayControl:
        record = self.detail(comparison_id)
        if record.restricted_replay_ref is None or self._replay_access is None:
            raise ComparisonRestrictedViewUnavailable(comparison_id)
        snapshot = self._replay_access.read(
            ReplayReadRequest(
                snapshot_ref=record.restricted_replay_ref,
                purpose=purpose,
            ),
            principal=ReplayReadPrincipal(
                actor_id=actor_id,
                capabilities={"restricted_replay.read"},
            ),
        )
        control = snapshot.payload.execution_evidence_control
        if control is None:
            raise ComparisonRestrictedViewUnavailable(comparison_id)
        return control

    def purge_expired(self, *, limit: int = 1000) -> int:
        return self._store.purge_expired(limit=limit)


def _compare_lineage(
    legacy: ComparisonSideProjection,
    v1: ComparisonSideProjection,
) -> ComparisonDimensionResult:
    if legacy.lineage == v1.lineage:
        return _dimension("lineage", "match", "LINEAGE_MATCH")
    return _dimension("lineage", "not_comparable", "LINEAGE_NOT_COMPARABLE")


def _count_dimension(
    dimension: str,
    legacy: int,
    v1: int,
) -> ComparisonDimensionResult:
    if legacy == v1:
        return _dimension(dimension, "match", f"{dimension.upper()}_MATCH")
    return _dimension(dimension, "mismatch", f"{dimension.upper()}_MISMATCH")


def _status_dimension(
    legacy: ComparisonSideProjection,
    v1: ComparisonSideProjection,
) -> ComparisonDimensionResult:
    if legacy.result_status == v1.result_status:
        return _dimension("pipeline_status", "match", "PIPELINE_STATUS_MATCH")
    return _dimension("pipeline_status", "mismatch", "PIPELINE_STATUS_MISMATCH")


def _compare_result_dimensions(
    legacy: ComparisonSideProjection,
    v1: ComparisonSideProjection,
) -> tuple[ComparisonDimensionResult, ...]:
    legacy_items = {item.dimension: item for item in legacy.dimensions}
    v1_items = {item.dimension: item for item in v1.dimensions}
    results = []
    for dimension in sorted(set(legacy_items) | set(v1_items)):
        left = legacy_items.get(dimension)
        right = v1_items.get(dimension)
        if left is None or right is None:
            results.append(_dimension(dimension, "incomplete", "DIMENSION_MISSING"))
        else:
            results.append(_compare_result_dimension(left, right))
    return tuple(results)


def _compare_result_dimension(
    legacy: SafeResultDimensionProjection,
    v1: SafeResultDimensionProjection,
) -> ComparisonDimensionResult:
    dimension = legacy.dimension
    if legacy.status == "unavailable" or v1.status == "unavailable":
        return _dimension(dimension, "incomplete", "DIMENSION_UNAVAILABLE")
    if legacy.status != v1.status:
        return _dimension(dimension, "mismatch", "DIMENSION_APPLICABILITY_MISMATCH")
    if legacy.status == "not_applicable":
        return _dimension(dimension, "match", "DIMENSION_NOT_APPLICABLE")
    if (
        legacy.fingerprint == v1.fingerprint
        and legacy.item_count == v1.item_count
        and legacy.semantic_ids == v1.semantic_ids
    ):
        return _dimension(dimension, "match", "DIMENSION_FINGERPRINT_MATCH")
    return _dimension(dimension, "mismatch", "DIMENSION_FINGERPRINT_MISMATCH")


def _compare_governance(
    legacy: ComparisonSideProjection,
    v1: ComparisonSideProjection,
) -> ComparisonDimensionResult:
    if not legacy.governance.applied and v1.governance.applied:
        return _dimension(
            "evidence_governance",
            "expected_governance_delta",
            "V1_EVIDENCE_GOVERNANCE_APPLIED",
        )
    if legacy.governance == v1.governance:
        return _dimension("evidence_governance", "match", "GOVERNANCE_MATCH")
    return _dimension("evidence_governance", "mismatch", "GOVERNANCE_MISMATCH")


def _overall_verdict(
    *,
    comparable: bool,
    legacy: ComparisonSideProjection,
    v1: ComparisonSideProjection,
    dimensions: tuple[ComparisonDimensionResult, ...],
) -> ComparisonVerdict:
    if not comparable:
        return "incomplete"
    if legacy.result_status == "failed" or v1.result_status == "failed":
        return "comparison_error"
    outcomes = {item.outcome for item in dimensions}
    if "mismatch" in outcomes:
        return "mismatch"
    if "incomplete" in outcomes:
        return "incomplete"
    if "expected_governance_delta" in outcomes:
        return "expected_governance_delta"
    return "match"


def _dimension(
    dimension: str,
    outcome: str,
    reason_code: str,
) -> ComparisonDimensionResult:
    return ComparisonDimensionResult(
        dimension=dimension,
        outcome=outcome,
        reason_codes=(reason_code,),
    )
