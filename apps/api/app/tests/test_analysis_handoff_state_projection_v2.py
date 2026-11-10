import pytest

from app.application.analysis.analysis_handoff_service import AnalysisHandoffServiceV2
from app.application.analysis.analysis_handoff_state_projector import (
    project_analysis_handoff_state_v2,
)
from app.tests.test_analysis_contract_v1 import _bundle, _decision
from app.tests.test_analysis_handoff_service_v2 import _request_v2


@pytest.mark.parametrize(
    ("include_missing", "remaining_calls", "lifecycle", "action"),
    [
        (False, 1, "ready_for_analysis", "continue_to_analysis"),
        (
            True,
            0,
            "ready_for_analysis",
            "continue_to_analysis_limited",
        ),
        (True, 1, "delta_required", "request_bounded_delta"),
    ],
)
def test_v2_projection_maps_result_to_checkpoint_safe_refs(
    include_missing: bool,
    remaining_calls: int,
    lifecycle: str,
    action: str,
) -> None:
    bundle = _bundle(include_missing=include_missing)
    request = _request_v2(
        bundle,
        _decision(bundle, remaining_calls=remaining_calls),
        limitations=("Only supported dimensions may be analysed.",),
    )
    result = AnalysisHandoffServiceV2().prepare(request)

    projection = project_analysis_handoff_state_v2(result)
    replay = project_analysis_handoff_state_v2(result)

    assert projection.target_lifecycle == lifecycle
    assert projection.next_action.action == action
    assert projection.handoff_request_ref == request.to_ref()
    assert projection.handoff_result_ref == result.to_ref()
    assert projection.directive_decision_ref == request.directive_decision.to_ref()
    assert projection.projection_hash == replay.projection_hash
    assert projection.model_dump(mode="json") == replay.model_dump(mode="json")
    assert (projection.analysis_input_ref is not None) == (lifecycle == "ready_for_analysis")
    expected_target = (
        result.decision.analysis_input_ref.artifact_id
        if result.decision.analysis_input_ref is not None
        else result.decision.evidence_bundle_ref.artifact_id
    )
    assert projection.next_action.target_ref == expected_target
    checkpoint_safe_fields = type(projection).model_fields
    assert "evidence" not in checkpoint_safe_fields
    assert "analysis_input" not in checkpoint_safe_fields
    assert "directive" not in checkpoint_safe_fields
    assert "directive_decision" not in checkpoint_safe_fields
