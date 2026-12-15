from __future__ import annotations

import json

from app.application.analysis.analysis_handoff_service import AnalysisHandoffServiceV2
from app.application.analysis.attachment_targeted_analysis_strategy import (
    AttachmentTargetedAnalysisStrategy,
)
from app.tests.test_attachment_targeted_analysis import _request


class _InvalidCompletion:
    provider_id = "invalid-targeted-answer"
    provider_version = "v1"

    def complete(self, request) -> str:
        return json.dumps({"claims": [{"text": "unbound", "evidence_ids": ["foreign"]}]})


def test_targeted_strategy_refuses_provider_claims_outside_selected_evidence() -> None:
    request = _request()
    analysis_input = AnalysisHandoffServiceV2().prepare(request).analysis_input
    assert analysis_input is not None

    candidates = AttachmentTargetedAnalysisStrategy(_InvalidCompletion()).propose(analysis_input)

    assert candidates.outcome == "unsupported"
    assert candidates.reason_codes == ("ATTACHMENT_TARGETED_ANSWER_EVIDENCE_OUT_OF_SCOPE",)


def test_targeted_strategy_keeps_no_hit_as_non_factual_terminal_candidate() -> None:
    request = _request(no_hit=True)
    analysis_input = AnalysisHandoffServiceV2().prepare(request).analysis_input
    assert analysis_input is not None

    candidates = AttachmentTargetedAnalysisStrategy().propose(analysis_input)

    assert candidates.outcome == "unsupported"
    assert candidates.claims == ()
    assert candidates.reason_codes == ("ATTACHMENT_TARGETED_RETRIEVAL_NO_HIT",)
