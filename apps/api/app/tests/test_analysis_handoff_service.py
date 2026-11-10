from datetime import timedelta

from app.application.analysis.analysis_handoff_service import AnalysisHandoffService
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV1
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.agent_run.sufficiency import (
    EvidenceSufficiencyJudge,
    SufficiencyEvaluationContext,
)
from app.tests._evidence_ingress_fixtures import NOW
from app.tests.test_analysis_contract_v1 import (
    _budget,
    _bundle,
    _bundle_ref,
    _decision,
    _directive,
)


def _request(
    bundle,
    decision,
    *,
    handoff_at=NOW + timedelta(seconds=2),
    limitations=(),
) -> AnalysisHandoffRequestV1:
    return AnalysisHandoffRequestV1(
        idempotency_key="handoff:req-1:revision-1",
        evidence=bundle,
        sufficiency_decision=decision,
        directive=_directive(),
        budget=_budget(),
        limitations=limitations,
        handoff_at=handoff_at,
    )


def test_sufficient_evidence_builds_deterministic_full_analysis_input() -> None:
    bundle = _bundle()
    request = _request(bundle, _decision(bundle))
    service = AnalysisHandoffService()

    first = service.prepare(request)
    replay = service.prepare(request)

    assert first == replay
    assert first.result_hash == replay.result_hash
    assert first.decision.outcome == "accepted"
    assert first.analysis_input is not None
    assert first.analysis_input.analysis_input_id == "analysis-input-d34101e2ba319b516ed0fc3e"
    assert first.analysis_input.handoff_mode == "full"
    assert first.analysis_input.scope_grant_ref.authorization_revision == 0
    assert first.analysis_input.scope_grant_ref.authorization_revalidate_at is None
    assert first.decision.analysis_input_ref == ArtifactRef(
        artifact_id=first.analysis_input.analysis_input_id,
        revision=1,
        artifact_hash=first.analysis_input.analysis_input_hash,
    )


def test_limited_evidence_builds_explicit_limited_analysis_input() -> None:
    bundle = _bundle(include_missing=True)
    request = _request(
        bundle,
        _decision(bundle, remaining_calls=0),
        limitations=("Only the supported performance dimensions may be compared.",),
    )

    result = AnalysisHandoffService().prepare(request)

    assert result.decision.outcome == "accepted_with_limitations"
    assert result.analysis_input is not None
    assert result.analysis_input.handoff_mode == "limited"
    assert result.analysis_input.limitations == (
        *request.limitations,
        "DELTA_BUDGET_UNAVAILABLE",
    )


def test_delta_is_not_ready_instead_of_policy_refusal() -> None:
    bundle = _bundle(include_missing=True)
    result = AnalysisHandoffService().prepare(
        _request(bundle, _decision(bundle, remaining_calls=1))
    )

    assert result.decision.outcome == "not_ready"
    assert result.analysis_input is None
    assert "ANALYSIS_HANDOFF_NOT_READY" in result.decision.reason_codes


def test_governance_refusal_remains_a_typed_refusal() -> None:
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

    result = AnalysisHandoffService().prepare(_request(bundle, refused))

    assert result.decision.outcome == "refused"
    assert result.analysis_input is None
    assert "ANALYSIS_HANDOFF_REFUSED" in result.decision.reason_codes


def test_expired_scope_grant_is_refused_before_analysis_input_construction() -> None:
    bundle = _bundle()
    result = AnalysisHandoffService().prepare(
        _request(
            bundle,
            _decision(bundle),
            handoff_at=bundle.scope_grant_ref.expires_at,
        )
    )

    assert result.decision.outcome == "refused"
    assert result.decision.reason_codes == ("ANALYSIS_SCOPE_GRANT_EXPIRED",)
    assert result.analysis_input is None
