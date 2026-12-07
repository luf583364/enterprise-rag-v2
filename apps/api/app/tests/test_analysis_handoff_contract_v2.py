import pytest
from pydantic import ValidationError

from app.application.analysis.analysis_handoff_service import AnalysisHandoffService
from app.domain.agent_run.analysis_handoff import (
    AnalysisHandoffDecisionV2,
    AnalysisHandoffRequestV2,
    AnalysisHandoffResultV2,
    AnalysisHandoffStateProjectionV2,
)
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.agent_run.state import NextAction
from app.domain.query_routing.analysis_directive import AnalysisDirectiveDecision
from app.tests.test_analysis_contract_v1 import _bundle_ref
from app.tests.test_analysis_handoff_contract_v1 import _request as _request_v1


def _ready_directive_decision(request_v1) -> AnalysisDirectiveDecision:
    plan_ref = request_v1.evidence.plan_ref
    return AnalysisDirectiveDecision(
        decision_id="analysis-directive-decision-1",
        route_plan_id=plan_ref.route_plan_id,
        route_plan_revision=plan_ref.route_plan_revision,
        outcome="ready",
        directive_ref=request_v1.directive.to_ref(),
        reason_codes=("ANALYSIS_DIRECTIVE_ROUTING_READY",),
    )


def _request_v2() -> AnalysisHandoffRequestV2:
    request_v1 = _request_v1()
    return AnalysisHandoffRequestV2.create(
        handoff_request_id="analysis-handoff-request-2",
        idempotency_key=request_v1.idempotency_key,
        evidence=request_v1.evidence,
        sufficiency_decision=request_v1.sufficiency_decision,
        directive_decision=_ready_directive_decision(request_v1),
        directive=request_v1.directive,
        budget=request_v1.budget,
        limitations=request_v1.limitations,
        handoff_at=request_v1.handoff_at,
    )


def _accepted_result_v2() -> AnalysisHandoffResultV2:
    request_v1 = _request_v1()
    request_v2 = _request_v2()
    analysis_input = AnalysisHandoffService().prepare(request_v1).analysis_input
    assert analysis_input is not None
    input_ref = ArtifactRef(
        artifact_id=analysis_input.analysis_input_id,
        revision=1,
        artifact_hash=analysis_input.analysis_input_hash,
    )
    bundle = request_v2.evidence
    decision = AnalysisHandoffDecisionV2(
        handoff_decision_id="analysis-handoff-decision-2",
        handoff_request_ref=request_v2.to_ref(),
        request_ref=bundle.request_ref,
        plan_ref=bundle.plan_ref,
        scope_grant_ref=bundle.scope_grant_ref,
        runtime_ref=bundle.runtime_ref,
        directive_decision_ref=request_v2.directive_decision.to_ref(),
        directive_ref=request_v2.directive.to_ref(),
        evidence_bundle_ref=_bundle_ref(bundle),
        sufficiency_decision_ref=analysis_input.sufficiency_decision_ref,
        analysis_input_ref=input_ref,
        outcome="accepted",
        reason_codes=("ANALYSIS_HANDOFF_ACCEPTED",),
        decided_at=request_v2.handoff_at,
    )
    return AnalysisHandoffResultV2.create(
        handoff_result_id="analysis-handoff-result-2",
        idempotency_key=request_v2.idempotency_key,
        handoff_request_ref=request_v2.to_ref(),
        decision=decision,
        analysis_input=analysis_input,
    )


def test_v2_request_closes_routing_authority_and_round_trips() -> None:
    request = _request_v2()
    restored = AnalysisHandoffRequestV2.model_validate(request.model_dump(mode="json"))

    assert restored == request
    assert restored.to_ref() == ArtifactRef(
        artifact_id=request.handoff_request_id,
        revision=1,
        artifact_hash=request.content_hash,
    )
    assert restored.directive_decision.directive_ref == restored.directive.to_ref()
    assert restored.directive_decision.to_ref().decision_hash == (
        restored.directive_decision.decision_hash
    )
    assert restored.directive_decision.to_ref().directive_ref == restored.directive.to_ref()


def test_v2_request_rejects_non_ready_routing_decision() -> None:
    request_v1 = _request_v1()
    plan_ref = request_v1.evidence.plan_ref
    clarify = AnalysisDirectiveDecision(
        decision_id="analysis-directive-decision-clarify",
        route_plan_id=plan_ref.route_plan_id,
        route_plan_revision=plan_ref.route_plan_revision,
        outcome="clarify",
        missing_requirements=("analysis_subject",),
        reason_codes=("ANALYSIS_DIRECTIVE_CLARIFY",),
    )

    with pytest.raises(ValidationError, match="ready Routing directive decision"):
        AnalysisHandoffRequestV2.create(
            handoff_request_id="analysis-handoff-request-clarify",
            idempotency_key=request_v1.idempotency_key,
            evidence=request_v1.evidence,
            sufficiency_decision=request_v1.sufficiency_decision,
            directive_decision=clarify,
            directive=request_v1.directive,
            budget=request_v1.budget,
            handoff_at=request_v1.handoff_at,
        )


def test_v2_request_rejects_route_plan_or_directive_mismatch() -> None:
    request_v1 = _request_v1()
    decision = _ready_directive_decision(request_v1)

    with pytest.raises(ValidationError, match="RoutePlan"):
        AnalysisHandoffRequestV2.create(
            handoff_request_id="analysis-handoff-request-wrong-plan",
            idempotency_key=request_v1.idempotency_key,
            evidence=request_v1.evidence,
            sufficiency_decision=request_v1.sufficiency_decision,
            directive_decision=decision.model_copy(update={"route_plan_id": "other-plan"}),
            directive=request_v1.directive,
            budget=request_v1.budget,
            handoff_at=request_v1.handoff_at,
        )

    with pytest.raises(ValidationError, match="Directive ref"):
        AnalysisHandoffRequestV2.create(
            handoff_request_id="analysis-handoff-request-wrong-directive",
            idempotency_key=request_v1.idempotency_key,
            evidence=request_v1.evidence,
            sufficiency_decision=request_v1.sufficiency_decision,
            directive_decision=decision.model_copy(
                update={
                    "directive_ref": decision.directive_ref.model_copy(
                        update={"directive_hash": "f" * 64}
                    )
                }
            ),
            directive=request_v1.directive,
            budget=request_v1.budget,
            handoff_at=request_v1.handoff_at,
        )


def test_v2_request_content_hash_is_self_verifying() -> None:
    request = _request_v2()
    tampered = request.model_dump(mode="json")
    tampered["content_hash"] = "0" * 64

    with pytest.raises(ValidationError, match="request content hash mismatch"):
        AnalysisHandoffRequestV2.model_validate(tampered)


def test_v2_result_uses_artifact_ref_instead_of_unverifiable_request_hash() -> None:
    result = _accepted_result_v2()
    restored = AnalysisHandoffResultV2.model_validate(result.model_dump(mode="json"))

    assert restored == result
    assert "request_hash" not in type(restored).model_fields
    assert restored.handoff_request_ref == restored.decision.handoff_request_ref
    assert restored.to_ref() == ArtifactRef(
        artifact_id=result.handoff_result_id,
        revision=1,
        artifact_hash=result.content_hash,
    )


def test_v2_result_rejects_request_ref_or_content_hash_tampering() -> None:
    result = _accepted_result_v2()
    wrong_ref = result.handoff_request_ref.model_copy(update={"artifact_hash": "f" * 64})
    wrong_decision = result.decision.model_copy(update={"handoff_request_ref": wrong_ref})

    with pytest.raises(ValidationError, match="Handoff Request ref mismatch"):
        AnalysisHandoffResultV2.create(
            handoff_result_id="analysis-handoff-result-wrong-request",
            idempotency_key=result.idempotency_key,
            handoff_request_ref=result.handoff_request_ref,
            decision=wrong_decision,
            analysis_input=result.analysis_input,
        )

    tampered = result.model_dump(mode="json")
    tampered["content_hash"] = "0" * 64
    with pytest.raises(ValidationError, match="result content hash mismatch"):
        AnalysisHandoffResultV2.model_validate(tampered)


def test_v2_state_projection_is_checkpoint_safe_and_closed() -> None:
    result = _accepted_result_v2()
    projection = AnalysisHandoffStateProjectionV2(
        idempotency_key=result.idempotency_key,
        handoff_request_ref=result.handoff_request_ref,
        handoff_result_ref=result.to_ref(),
        target_lifecycle="ready_for_analysis",
        next_action=NextAction(
            action="continue_to_analysis",
            reason_code="ANALYSIS_HANDOFF_ACCEPTED",
            target_ref=result.decision.analysis_input_ref.artifact_id,
        ),
        evidence_bundle_ref=result.decision.evidence_bundle_ref,
        sufficiency_decision_ref=result.decision.sufficiency_decision_ref,
        directive_decision_ref=result.decision.directive_decision_ref,
        analysis_input_ref=result.decision.analysis_input_ref,
        reason_codes=result.decision.reason_codes,
    )

    fields = type(projection).model_fields
    assert "evidence" not in fields
    assert "directive" not in fields
    assert "analysis_input" not in fields
    assert projection.projection_hash == projection.projection_hash

    with pytest.raises(ValidationError, match="lifecycle does not match NextAction"):
        AnalysisHandoffStateProjectionV2(
            **{
                **projection.model_dump(exclude={"schema_version", "next_action"}),
                "next_action": NextAction(
                    action="request_bounded_delta",
                    reason_code="ANALYSIS_HANDOFF_ACCEPTED",
                ),
            }
        )


def test_v1_contract_remains_compatible_during_v2_rollout() -> None:
    request = _request_v1()
    restored = type(request).model_validate(request.model_dump(mode="json"))

    assert restored == request
    assert restored.request_hash == request.request_hash
