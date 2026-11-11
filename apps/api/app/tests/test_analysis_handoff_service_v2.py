from datetime import timedelta

import pytest

from app.application.analysis.analysis_handoff_service import AnalysisHandoffServiceV2
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV2
from app.domain.agent_run.analysis_ports import AnalysisHandoffPortV2
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.agent_run.sufficiency import (
    EvidenceSufficiencyJudge,
    SufficiencyEvaluationContext,
)
from app.tests._evidence_ingress_fixtures import NOW
from app.tests.test_analysis_contract_v1 import (
    _bundle,
    _bundle_ref,
    _decision,
)
from app.tests.test_analysis_handoff_contract_v2 import _ready_directive_decision
from app.tests.test_analysis_handoff_service import _request as _request_v1


def _request_v2(
    bundle,
    decision,
    *,
    handoff_at=NOW + timedelta(seconds=2),
    limitations=(),
) -> AnalysisHandoffRequestV2:
    request_v1 = _request_v1(
        bundle,
        decision,
        handoff_at=handoff_at,
        limitations=limitations,
    )
    return AnalysisHandoffRequestV2.create(
        handoff_request_id="analysis-handoff-request-v2-service",
        idempotency_key=request_v1.idempotency_key,
        evidence=bundle,
        sufficiency_decision=decision,
        directive_decision=_ready_directive_decision(request_v1),
        directive=request_v1.directive,
        budget=request_v1.budget,
        limitations=limitations,
        handoff_at=handoff_at,
    )


def test_v2_service_is_a_replaceable_port_and_deterministic() -> None:
    bundle = _bundle()
    request = _request_v2(bundle, _decision(bundle))
    service = AnalysisHandoffServiceV2()

    first = service.prepare(request)
    replay = service.prepare(request)

    assert isinstance(service, AnalysisHandoffPortV2)
    assert first == replay
    assert first.content_hash == replay.content_hash
    assert first.handoff_request_ref == request.to_ref()
    assert first.decision.handoff_request_ref == request.to_ref()
    assert first.decision.directive_decision_ref == request.directive_decision.to_ref()
    assert first.decision.directive_ref == request.directive.to_ref()
    assert first.decision.outcome == "accepted"
    assert first.analysis_input is not None
    assert first.analysis_input.handoff_mode == "full"
    assert first.decision.analysis_input_ref == ArtifactRef(
        artifact_id=first.analysis_input.analysis_input_id,
        revision=1,
        artifact_hash=first.analysis_input.analysis_input_hash,
    )


@pytest.mark.parametrize(
    ("include_missing", "remaining_calls", "expected_outcome", "expected_mode"),
    [
        (True, 0, "accepted_with_limitations", "limited"),
        (True, 1, "not_ready", None),
    ],
)
def test_v2_service_preserves_sufficiency_control_branches(
    include_missing: bool,
    remaining_calls: int,
    expected_outcome: str,
    expected_mode: str | None,
) -> None:
    bundle = _bundle(include_missing=include_missing)
    request = _request_v2(
        bundle,
        _decision(bundle, remaining_calls=remaining_calls),
        limitations=("Only supported dimensions may be analysed.",),
    )

    result = AnalysisHandoffServiceV2().prepare(request)

    assert result.decision.outcome == expected_outcome
    assert (
        result.analysis_input.handoff_mode if result.analysis_input is not None else None
    ) == expected_mode


def test_v2_service_preserves_governance_refusal() -> None:
    bundle = _bundle(include_missing=True)
    refused = EvidenceSufficiencyJudge().judge(
        bundle,
        SufficiencyEvaluationContext(
            expected_bundle_ref=_bundle_ref(bundle),
            request_ref=bundle.request_ref.model_copy(update={"actor_id": "other-user"}),
            plan_ref=bundle.plan_ref,
            scope_grant_ref=bundle.scope_grant_ref,
            runtime_ref=bundle.runtime_ref,
            assessed_at=NOW + timedelta(seconds=1),
            delta_attempts_used=0,
            remaining_calls=1,
            remaining_elapsed_ms=500,
        ),
    )

    result = AnalysisHandoffServiceV2().prepare(_request_v2(bundle, refused))

    assert result.decision.outcome == "refused"
    assert result.analysis_input is None
    assert "ANALYSIS_HANDOFF_REFUSED" in result.decision.reason_codes


def test_v2_service_refuses_expired_scope_before_building_analysis_input() -> None:
    bundle = _bundle()
    result = AnalysisHandoffServiceV2().prepare(
        _request_v2(
            bundle,
            _decision(bundle),
            handoff_at=bundle.scope_grant_ref.expires_at,
        )
    )

    assert result.decision.outcome == "refused"
    assert result.decision.reason_codes == ("ANALYSIS_SCOPE_GRANT_EXPIRED",)
    assert result.analysis_input is None
