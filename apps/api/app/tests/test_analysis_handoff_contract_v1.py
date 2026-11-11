from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.application.analysis.analysis_handoff_service import AnalysisHandoffService
from app.domain.agent_run.analysis_handoff import AnalysisHandoffResultV1
from app.tests._evidence_ingress_fixtures import NOW
from app.tests.test_analysis_contract_v1 import (
    _budget,
    _bundle,
    _decision,
    _directive,
)


def _request(*, include_missing: bool = False, remaining_calls: int = 1):
    from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV1

    bundle = _bundle(include_missing=include_missing)
    return AnalysisHandoffRequestV1(
        idempotency_key="handoff:req-1:revision-1",
        evidence=bundle,
        sufficiency_decision=_decision(bundle, remaining_calls=remaining_calls),
        directive=_directive(),
        budget=_budget(),
        handoff_at=NOW + timedelta(seconds=2),
    )


def test_handoff_contract_round_trips_as_framework_state_data() -> None:
    request = _request()
    restored_request = type(request).model_validate(request.model_dump(mode="json"))
    result = AnalysisHandoffService().prepare(restored_request)
    restored_result = AnalysisHandoffResultV1.model_validate(result.model_dump(mode="json"))

    assert restored_request.request_hash == request.request_hash
    assert restored_result.result_hash == result.result_hash
    assert restored_result.analysis_input is not None


def test_result_closure_requires_input_only_for_accepted_outcome() -> None:
    result = AnalysisHandoffService().prepare(_request())
    assert result.decision.outcome == "accepted"

    with pytest.raises(ValidationError, match="requires exactly one Analysis input"):
        AnalysisHandoffResultV1(
            **{
                **result.model_dump(exclude={"schema_version", "analysis_input"}),
                "analysis_input": None,
            }
        )

    delta = AnalysisHandoffService().prepare(_request(include_missing=True, remaining_calls=1))
    assert delta.decision.outcome == "not_ready"
    assert delta.analysis_input is None
    assert delta.decision.analysis_input_ref is None


def test_handoff_request_rejects_mismatched_bundle_decision() -> None:
    request = _request()
    other_bundle = _bundle(include_missing=True)

    with pytest.raises(
        ValidationError,
        match="must reference the handed-off Bundle",
    ):
        type(request)(
            **{
                **request.model_dump(exclude={"schema_version"}),
                "evidence": other_bundle,
            }
        )
