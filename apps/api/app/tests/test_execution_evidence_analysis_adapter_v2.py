from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.application.orchestration.execution_evidence_analysis_adapter import (
    ExecutionEvidenceAnalysisAdapterV2,
)
from app.application.orchestration.execution_evidence_orchestrator import (
    ExecutionEvidenceRunResult,
)
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_result import (
    AggregateMetric,
    AggregateMetricsPayload,
)
from app.domain.query_routing.analysis_directive import AnalysisDirectiveDecision
from app.tests._evidence_bundle_fixtures import admit, assembler
from app.tests._evidence_ingress_fixtures import NOW, batch, result
from app.tests.test_analysis_contract_v1 import _budget, _decision, _directive


def _run_result():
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
    return (
        ExecutionEvidenceRunResult(
            runtime_id="current-service-runtime.v1",
            execution_batches=(batch(envelope),),
            admissions=(admission,),
            bundles=(bundle,),
            sufficiency_decisions=(decision,),
            final_decision=decision,
        ),
        bundle,
    )


def _routing_decision(bundle, directive) -> AnalysisDirectiveDecision:
    return AnalysisDirectiveDecision(
        decision_id="analysis-directive-decision-adapter-v2",
        route_plan_id=bundle.plan_ref.route_plan_id,
        route_plan_revision=bundle.plan_ref.route_plan_revision,
        outcome="ready",
        directive_ref=directive.to_ref(),
        reason_codes=("ANALYSIS_DIRECTIVE_ROUTING_READY",),
    )


def test_current_runtime_adapter_builds_self_verifying_v2_request() -> None:
    run_result, bundle = _run_result()
    directive = _directive()
    directive_decision = _routing_decision(bundle, directive)

    handoff = ExecutionEvidenceAnalysisAdapterV2.build_request(
        run_result,
        handoff_request_id="analysis-handoff-request-adapter-v2",
        directive_decision=directive_decision,
        directive=directive,
        budget=_budget(),
        idempotency_key="handoff:req-1:revision-1",
        handoff_at=NOW + timedelta(seconds=2),
    )
    replay = ExecutionEvidenceAnalysisAdapterV2.build_request(
        run_result,
        handoff_request_id="analysis-handoff-request-adapter-v2",
        directive_decision=directive_decision,
        directive=directive,
        budget=_budget(),
        idempotency_key="handoff:req-1:revision-1",
        handoff_at=NOW + timedelta(seconds=2),
    )

    assert handoff == replay
    assert handoff.evidence == bundle
    assert handoff.sufficiency_decision == run_result.final_decision
    assert handoff.directive_decision == directive_decision
    assert handoff.directive == directive
    assert handoff.to_ref().artifact_hash == handoff.content_hash
    assert "execution_batches" not in type(handoff).model_fields
    assert "runtime_id" not in type(handoff).model_fields


def test_current_runtime_adapter_cannot_override_routing_authority() -> None:
    run_result, bundle = _run_result()
    directive = _directive()
    wrong_plan = _routing_decision(bundle, directive).model_copy(
        update={"route_plan_id": "other-route-plan"}
    )

    with pytest.raises(ValidationError, match="RoutePlan"):
        ExecutionEvidenceAnalysisAdapterV2.build_request(
            run_result,
            handoff_request_id="analysis-handoff-request-wrong-plan",
            directive_decision=wrong_plan,
            directive=directive,
            budget=_budget(),
            idempotency_key="handoff:req-1:revision-1",
            handoff_at=NOW + timedelta(seconds=2),
        )
