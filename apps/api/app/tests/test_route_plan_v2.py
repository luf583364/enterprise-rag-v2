from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.domain.query_routing.query_envelope import (
    AnalysisOutputArtifactRefV2,
    DeliveryPreference,
    RequestedResources,
)
from app.domain.query_routing.route_plan import (
    AuthorizedScopeGrantRefV2,
    ClarificationRequest,
    GoalSpec,
    PolicySummary,
    QueryResolution,
    RejectionDecision,
    RequestRef,
    RoutePlanV2,
    RouteScopeV2,
    ScopeIntentV2,
)

NOW = datetime(2026, 9, 8, 8, 0, tzinfo=UTC)


def _analysis_ref() -> AnalysisOutputArtifactRefV2:
    return AnalysisOutputArtifactRefV2(
        artifact_id="analysis-output-42",
        artifact_schema_version="analysis-output-envelope.v2",
        revision=3,
        artifact_hash="a" * 64,
    )


def _scope(*, outcome: str = "full") -> RouteScopeV2:
    return RouteScopeV2(
        scope_intent=ScopeIntentV2(
            requested_resource_refs=RequestedResources(),
            inferred_entity_refs=(),
            metadata_filter_candidates=(),
            derivation="explicit_user_selection",
            resolved_analysis_output_ref=_analysis_ref(),
        ),
        authorized_scope_grant_ref=(
            AuthorizedScopeGrantRefV2(
                grant_id="grant-42",
                grant_hash="b" * 64,
                expires_at=NOW + timedelta(minutes=5),
            )
            if outcome != "denied"
            else None
        ),
        scope_outcome=outcome,
    )


def _report_goal(goal_id: str = "goal-report") -> GoalSpec:
    return GoalSpec(
        goal_id=goal_id,
        ordinal=1,
        domain="business",
        goal_type="delivery.report_request",
        objective="Generate a report from selected analysis",
        standalone_query="Generate a report from the selected analysis",
        resolved_slot_refs=("slot:report_scope:42",),
        confidence=1.0,
    )


def _policy(*, missing: tuple[str, ...] = ()) -> PolicySummary:
    return PolicySummary(
        semantic_confidence=1.0,
        missing_requirements=missing,
        authorization_reason_codes=("SCOPE_FULL",) if not missing else (),
        goal_registry_version="goal-registry-v1",
        slot_schema_version="slot-schema-v1",
        policy_snapshot_version="policy-v1",
    )


def _plan(**overrides: object) -> RoutePlanV2:
    payload: dict[str, object] = {
        "route_plan_id": "route-plan-42",
        "revision": 1,
        "disposition": "proceed",
        "request_ref": RequestRef(
            request_id="req-42",
            trace_id="req-42",
            query_envelope_hash="c" * 64,
            context_packet_id="context-42",
            context_packet_revision=1,
        ),
        "query_resolution": QueryResolution(
            effective_query="Generate a report from the selected analysis",
            dialogue_act="request_report",
            conversation_action="new_query",
            relation_type="standalone",
        ),
        "goals": (_report_goal(),),
        "scope": _scope(),
        "delivery_intent": DeliveryPreference(mode="report", stream=True),
        "policy_summary": _policy(),
    }
    payload.update(overrides)
    return RoutePlanV2.model_validate(payload)


def test_route_plan_v2_preserves_resolved_ref_and_v2_grant_binding() -> None:
    plan = _plan()
    restored = RoutePlanV2.model_validate_json(plan.model_dump_json())

    assert restored == plan
    assert restored.schema_version == "route-plan.v2"
    assert restored.scope.scope_intent.resolved_analysis_output_ref == _analysis_ref()
    assert restored.scope.authorized_scope_grant_ref.grant_version == "authorized-scope-grant.v2"


def test_route_plan_v2_fails_closed_on_delivery_or_report_goal_mismatch() -> None:
    with pytest.raises(ValidationError, match="requires report delivery"):
        _plan(delivery_intent=DeliveryPreference(mode="analysis", stream=True))

    non_report_goal = _report_goal().model_copy(
        update={"goal_type": "business.descriptive_analysis"}
    )
    with pytest.raises(ValidationError, match="exactly one report request goal"):
        _plan(goals=(non_report_goal,))


def test_scope_intent_v2_rejects_an_llm_authoritative_artifact_ref() -> None:
    with pytest.raises(ValidationError, match="requires deterministic derivation"):
        ScopeIntentV2(
            requested_resource_refs=RequestedResources(),
            derivation="llm_candidate",
            resolved_analysis_output_ref=_analysis_ref(),
        )


def test_route_plan_v2_treats_authorization_denial_as_rejection() -> None:
    clarification = ClarificationRequest(
        clarification_id="clarification-42",
        pending_route_state_ref="pending-42",
        missing_requirements=("report_scope",),
        safe_question="Which report scope should be used?",
        attempt=1,
        max_attempts=2,
        expires_at=NOW + timedelta(minutes=5),
        resume_token="resume-42",
    )
    with pytest.raises(ValidationError, match="authorization denial must reject"):
        _plan(
            disposition="clarify",
            scope=_scope(outcome="denied"),
            policy_summary=_policy(missing=("report_scope",)),
            clarification=clarification,
        )

    rejected = _plan(
        disposition="reject",
        scope=_scope(outcome="denied"),
        policy_summary=_policy(),
        rejection=RejectionDecision(
            rejection_code="ANALYSIS_OUTPUT_NOT_AUTHORIZED",
            safe_message_key="report.analysis_output_not_authorized",
            retryable=False,
            audit_ref="audit-42",
            internal_reason_ref="reason-42",
        ),
    )
    assert rejected.disposition == "reject"


def test_route_plan_v2_rejects_a_v1_scope_grant_ref() -> None:
    payload = _scope().model_dump(mode="json")
    payload["authorized_scope_grant_ref"]["grant_version"] = "authorized-scope-grant.v1"

    with pytest.raises(ValidationError):
        RouteScopeV2.model_validate(payload)
