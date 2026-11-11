from datetime import timedelta

import pytest

from app.application.analysis.analysis_handoff_service import AnalysisHandoffService
from app.application.analysis.analysis_handoff_state_projector import (
    project_analysis_handoff_state,
)
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV1
from app.tests._evidence_ingress_fixtures import NOW
from app.tests.test_analysis_contract_v1 import (
    _budget,
    _bundle,
    _decision,
    _directive,
)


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
def test_projection_maps_handoff_to_portable_next_action(
    include_missing: bool,
    remaining_calls: int,
    lifecycle: str,
    action: str,
) -> None:
    bundle = _bundle(include_missing=include_missing)
    request = AnalysisHandoffRequestV1(
        idempotency_key="handoff:req-1:revision-1",
        evidence=bundle,
        sufficiency_decision=_decision(bundle, remaining_calls=remaining_calls),
        directive=_directive(),
        budget=_budget(),
        handoff_at=NOW + timedelta(seconds=2),
    )
    result = AnalysisHandoffService().prepare(request)

    projection = project_analysis_handoff_state(result)
    replay = project_analysis_handoff_state(result)

    assert projection.target_lifecycle == lifecycle
    assert projection.next_action.action == action
    assert projection.projection_hash == replay.projection_hash
    assert projection.model_dump(mode="json") == replay.model_dump(mode="json")
    assert (projection.analysis_input_ref is not None) == (lifecycle == "ready_for_analysis")
    checkpoint_safe_fields = type(projection).model_fields
    assert "evidence" not in checkpoint_safe_fields
    assert "analysis_input" not in checkpoint_safe_fields
    assert "directive" not in checkpoint_safe_fields
