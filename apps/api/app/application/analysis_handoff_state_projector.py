"""Project a handoff result into portable orchestration state data."""

from __future__ import annotations

from app.domain.agent_run.analysis_handoff import (
    AnalysisHandoffResultV1,
    AnalysisHandoffStateProjectionV1,
)
from app.domain.agent_run.state import NextAction


def project_analysis_handoff_state(
    result: AnalysisHandoffResultV1,
) -> AnalysisHandoffStateProjectionV1:
    """Return a reducer-friendly value with no framework checkpoint objects."""

    decision = result.decision
    lifecycle, action = {
        "accepted": ("ready_for_analysis", "continue_to_analysis"),
        "accepted_with_limitations": (
            "ready_for_analysis",
            "continue_to_analysis_limited",
        ),
        "not_ready": ("delta_required", "request_bounded_delta"),
        "refused": ("refused", "refuse"),
    }[decision.outcome]
    return AnalysisHandoffStateProjectionV1(
        idempotency_key=result.idempotency_key,
        handoff_result_hash=result.result_hash,
        target_lifecycle=lifecycle,
        next_action=NextAction(
            action=action,
            reason_code=decision.reason_codes[0],
            target_ref=decision.evidence_bundle_ref.artifact_id,
        ),
        evidence_bundle_ref=decision.evidence_bundle_ref,
        sufficiency_decision_ref=decision.sufficiency_decision_ref,
        analysis_input_ref=decision.analysis_input_ref,
        reason_codes=decision.reason_codes,
    )
