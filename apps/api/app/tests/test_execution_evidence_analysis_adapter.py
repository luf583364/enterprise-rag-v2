from datetime import timedelta

from app.application.orchestration.execution_evidence_analysis_adapter import (
    ExecutionEvidenceAnalysisAdapter,
)
from app.application.orchestration.execution_evidence_orchestrator import (
    ExecutionEvidenceRunResult,
)
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_result import (
    AggregateMetric,
    AggregateMetricsPayload,
)
from app.tests._evidence_bundle_fixtures import admit, assembler
from app.tests._evidence_ingress_fixtures import NOW, batch, result
from app.tests.test_analysis_contract_v1 import _budget, _decision, _directive


def test_current_runtime_adapter_emits_only_the_stable_handoff_contract() -> None:
    envelope = result(
        payload=AggregateMetricsPayload(
            metrics=(AggregateMetric(metric_id="strength", value=3500, unit="MPa"),),
            row_count=1,
        ),
        tool_call_id="call-performance",
        node_id="descriptive-analytics",
        capability_id="descriptive_analytics",
        source_kind="analytics_snapshot",
        source_id="carbon-performance-snapshot",
        requirement_id="performance-required",
        evidence_kind="metric_observation",
        subject_refs=("GQ3522", "GM3035"),
    )
    admission = admit(envelope)
    bundle = assembler().assemble_bundle(
        admission,
        (
            EvidenceRequirementSpec(
                requirement_id="performance-required",
                evidence_kind="metric_observation",
                subject_refs=("GQ3522", "GM3035"),
                minimum_distinct_items=1,
            ),
        ),
        built_at=NOW,
    )
    decision = _decision(bundle)
    run_result = ExecutionEvidenceRunResult(
        runtime_id="current-service-runtime.v1",
        execution_batches=(batch(envelope),),
        admissions=(admission,),
        bundles=(bundle,),
        sufficiency_decisions=(decision,),
        final_decision=decision,
    )

    handoff = ExecutionEvidenceAnalysisAdapter.build_request(
        run_result,
        directive=_directive(),
        budget=_budget(),
        idempotency_key="handoff:req-1:revision-1",
        handoff_at=NOW + timedelta(seconds=2),
    )

    assert handoff.evidence == bundle
    assert handoff.sufficiency_decision == decision
    assert "execution_batches" not in type(handoff).model_fields
    assert "runtime_id" not in type(handoff).model_fields
