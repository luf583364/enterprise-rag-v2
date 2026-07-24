from __future__ import annotations

from datetime import timedelta

from app.domain.observability.execution_evidence_comparison import (
    ComparisonLineageProjection,
    ComparisonSideProjection,
    EvidenceGovernanceProjection,
    ExecutionEvidenceComparisonInput,
    SafeResultDimensionProjection,
)
from app.domain.observability.execution_evidence_trace import (
    ExecutionEvidenceTraceRecorder,
    OrchestrationGraphView,
)
from app.tests._evidence_ingress_fixtures import NOW, refs


def comparison_input(
    *,
    legacy_fingerprint: str = "1" * 64,
    v1_fingerprint: str = "1" * 64,
    legacy_accesses: int = 1,
    v1_accesses: int = 1,
    legacy_memory_reads: int = 1,
    v1_memory_reads: int = 1,
    lineage_mismatch: bool = False,
    graph: OrchestrationGraphView | None = None,
    restricted_replay_ref: str | None = None,
    created_at=NOW,
) -> ExecutionEvidenceComparisonInput:
    request, _, grant, runtime = refs()
    legacy_lineage = ComparisonLineageProjection(
        scope_grant_ref=grant,
        runtime_ref=runtime,
        source_snapshot_hashes=("a" * 64,),
    )
    v1_lineage = legacy_lineage.model_copy(
        update={
            "source_snapshot_hashes": (
                ("b" * 64,) if lineage_mismatch else ("a" * 64,)
            )
        }
    )
    return ExecutionEvidenceComparisonInput(
        request_ref=request,
        capability_ids=("descriptive_analytics",),
        legacy=side(
            "legacy",
            lineage=legacy_lineage,
            fingerprint=legacy_fingerprint,
            data_access_count=legacy_accesses,
            memory_read_count=legacy_memory_reads,
        ),
        v1=side(
            "v1",
            lineage=v1_lineage,
            fingerprint=v1_fingerprint,
            data_access_count=v1_accesses,
            memory_read_count=v1_memory_reads,
        ),
        graph_ref=graph.graph_id if graph else None,
        graph_hash=graph.graph_hash if graph else None,
        restricted_replay_ref=restricted_replay_ref,
        created_at=created_at,
    )


def side(
    pipeline: str,
    *,
    lineage: ComparisonLineageProjection,
    fingerprint: str,
    data_access_count: int,
    memory_read_count: int,
) -> ComparisonSideProjection:
    return ComparisonSideProjection(
        pipeline=pipeline,
        lineage=lineage,
        result_status="completed",
        data_access_count=data_access_count,
        memory_read_count=memory_read_count,
        duration_ms=20 if pipeline == "legacy" else 27,
        dimensions=(
            SafeResultDimensionProjection(
                dimension="analytics_projection",
                status="observed",
                fingerprint=fingerprint,
                item_count=2,
                semantic_ids=("metric.order_count", "metric.sales_amount"),
            ),
            SafeResultDimensionProjection(
                dimension="db_projection",
                status="not_applicable",
            ),
        ),
        governance=(
            EvidenceGovernanceProjection(applied=False)
            if pipeline == "legacy"
            else EvidenceGovernanceProjection(
                applied=True,
                accepted_count=2,
                covered_requirement_count=2,
                sufficiency_outcome="sufficient",
            )
        ),
    )


def graph_view() -> OrchestrationGraphView:
    request, _, _, runtime = refs()
    recorder = ExecutionEvidenceTraceRecorder(
        _Sink(),
        request_ref=request,
        orchestration_runtime="current",
        release_id=runtime.release_id,
    )
    recorder.record_stage(
        "plan_validation",
        started_at=NOW,
        completed_at=NOW + timedelta(milliseconds=3),
        duration_ms=3,
        object_ref="execution-plan:exec-1.1",
        object_hash="c" * 64,
    )
    return recorder.build_graph(state_revision=1)


class _Sink:
    def record_span(self, _record) -> None:
        return None

    def record_query(self, _record) -> None:
        return None

    def record_audit(self, _record) -> None:
        return None
