from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import DeliveryPreference, RequestedResources
from app.domain.query_routing.route_plan import (
    AuthorizedScopeGrantRef,
    ClarificationRequest,
    EvidenceRequirement,
    GoalSpec,
    PolicySummary,
    QueryResolution,
    RejectionDecision,
    RequestRef,
    RoutePlan,
    RoutePlanLineage,
    RouteScope,
    ScopeIntent,
)

NOW = datetime(2026, 7, 20, 8, 30, tzinfo=UTC)


def _goal(
    goal_id: str = "goal-1",
    *,
    ordinal: int = 1,
    depends_on_goal_ids: list[str] | None = None,
) -> GoalSpec:
    return GoalSpec(
        goal_id=goal_id,
        ordinal=ordinal,
        domain="business",
        goal_type="business.shipment.status",
        objective="确认发货状态",
        standalone_query="查询订单 RD12345678 的发货状态",
        entity_refs=["entity:order:RD12345678"],
        resolved_slot_refs=["slot:order_id:1"],
        evidence_requirements=[
            EvidenceRequirement(
                requirement_id=f"requirement-{goal_id}",
                evidence_kind="business_record",
                subject_refs=["entity:order:RD12345678"],
                required=True,
                must_cite=True,
            )
        ],
        depends_on_goal_ids=depends_on_goal_ids or [],
        confidence=0.98,
        reason_codes=["ORDER_ID_DETERMINISTIC"],
    )


def _scope(*, outcome: str = "full", limitation_codes: list[str] | None = None) -> RouteScope:
    return RouteScope(
        scope_intent=ScopeIntent(
            requested_resource_refs=RequestedResources(),
            inferred_entity_refs=["entity:order:RD12345678"],
            time_scope=None,
            metadata_filter_candidates=[],
            derivation="deterministic_slot",
        ),
        authorized_scope_grant_ref=AuthorizedScopeGrantRef(
            grant_id="grant-1",
            grant_version="grant.v1",
            grant_hash="a" * 64,
            expires_at=NOW + timedelta(minutes=5),
        ),
        scope_outcome=outcome,  # type: ignore[arg-type]
        limitation_codes=limitation_codes or [],
    )


def _plan(**overrides: object) -> RoutePlan:
    payload: dict[str, object] = {
        "schema_version": "route-plan.v1",
        "route_plan_id": "route-plan-1",
        "revision": 1,
        "disposition": "proceed",
        "request_ref": RequestRef(
            request_id="req-1",
            trace_id="req-1",
            query_envelope_hash="b" * 64,
            context_packet_id="context-1",
            context_packet_revision=3,
        ),
        "query_resolution": QueryResolution(
            effective_query="查询订单 RD12345678 的发货状态",
            dialogue_act="request_information",
            conversation_action="new_query",
            relation_type="standalone",
            memory_selection_ref="memory-selection-1",
        ),
        "goals": [_goal()],
        "scope": _scope(),
        "delivery_intent": DeliveryPreference(mode="answer", stream=True),
        "policy_summary": PolicySummary(
            semantic_confidence=0.98,
            deterministic_rule_hits=["order_id"],
            candidate_conflicts=[],
            missing_requirements=[],
            authorization_reason_codes=["SCOPE_FULL"],
            goal_registry_version="goal-registry-1",
            slot_schema_version="slot-schema-1",
            policy_snapshot_version="policy-1",
        ),
        "clarification": None,
        "rejection": None,
        "lineage": RoutePlanLineage(),
    }
    payload.update(overrides)
    return RoutePlan.model_validate(payload)


def test_proceed_route_plan_is_frozen_strict_and_hash_stable() -> None:
    plan = _plan()
    equivalent = RoutePlan.model_validate(plan.model_dump(mode="json"))
    revision_two = _plan(
        revision=2,
        lineage=RoutePlanLineage(
            previous_route_plan_id="route-plan-1",
            previous_route_plan_revision=1,
        ),
    )

    with pytest.raises(ValidationError):
        plan.revision = 2  # type: ignore[misc]
    assert isinstance(plan.goals, tuple)
    assert canonical_sha256(plan) == canonical_sha256(equivalent)
    assert canonical_sha256(plan) != canonical_sha256(revision_two)

    payload = plan.model_dump(mode="json")
    payload["execution_plan"] = {"tool": "knowledge_search"}
    with pytest.raises(ValidationError):
        RoutePlan.model_validate(payload)


@pytest.mark.parametrize("field", ["tool_id", "sql", "connector", "top_k", "model_name"])
def test_goal_rejects_execution_fields(field: str) -> None:
    payload = _goal().model_dump(mode="json")
    payload[field] = "forbidden"

    with pytest.raises(ValidationError):
        GoalSpec.model_validate(payload)


def test_proceed_requires_goals_authorized_scope_and_no_terminal_payloads() -> None:
    with pytest.raises(ValidationError, match="proceed requires at least one goal"):
        _plan(goals=[])

    with pytest.raises(ValidationError, match="proceed requires an authorized scope grant"):
        _plan(scope=_scope().model_copy(update={"authorized_scope_grant_ref": None}))

    with pytest.raises(ValidationError, match="proceed scope must be full or partial"):
        _plan(scope=_scope().model_copy(update={"scope_outcome": "denied"}))

    with pytest.raises(ValidationError, match="proceed cannot include clarification or rejection"):
        _plan(
            rejection=RejectionDecision(
                rejection_code="POLICY_DENIED",
                safe_message_key="request_not_available",
                retryable=False,
                audit_ref="audit-1",
                internal_reason_ref="replay-1",
            )
        )


def test_partial_scope_requires_a_safe_limitation_code() -> None:
    with pytest.raises(ValidationError, match="partial scope requires limitation codes"):
        _plan(scope=_scope(outcome="partial"))

    plan = _plan(scope=_scope(outcome="partial", limitation_codes=["AUTHORIZED_SCOPE_LIMITED"]))
    assert plan.scope.scope_outcome == "partial"


def test_clarify_requires_pending_state_and_blocking_requirement() -> None:
    clarification = ClarificationRequest(
        clarification_id="clarification-1",
        pending_route_state_ref="pending-1",
        missing_requirements=["time_range"],
        safe_question="请补充要分析的时间范围。",
        safe_options=["本月", "上月"],
        attempt=1,
        max_attempts=2,
        expires_at=NOW + timedelta(minutes=10),
        resume_token="opaque-token",
    )
    plan = _plan(
        disposition="clarify",
        scope=_scope().model_copy(update={"authorized_scope_grant_ref": None}),
        policy_summary=_plan().policy_summary.model_copy(
            update={"missing_requirements": ("time_range",)}
        ),
        clarification=clarification,
    )
    assert plan.clarification is not None

    with pytest.raises(ValidationError, match="clarify requires a clarification payload"):
        _plan(disposition="clarify")

    with pytest.raises(ValidationError, match="clarify requires blocking missing requirements"):
        _plan(disposition="clarify", clarification=clarification)

    with pytest.raises(
        ValidationError,
        match="clarification requirements must match policy requirements",
    ):
        _plan(
            disposition="clarify",
            clarification=clarification,
            policy_summary=_plan().policy_summary.model_copy(
                update={"missing_requirements": ("company",)}
            ),
        )


def test_reject_requires_safe_rejection_and_excludes_clarification() -> None:
    rejection = RejectionDecision(
        rejection_code="POLICY_DENIED",
        safe_message_key="request_not_available",
        retryable=False,
        audit_ref="audit-1",
        internal_reason_ref="replay-1",
    )
    plan = _plan(disposition="reject", rejection=rejection)
    assert plan.rejection == rejection

    with pytest.raises(ValidationError, match="reject requires a rejection payload"):
        _plan(disposition="reject")

    with pytest.raises(ValidationError, match="reject cannot include clarification"):
        _plan(
            disposition="reject",
            rejection=rejection,
            clarification=ClarificationRequest(
                clarification_id="clarification-1",
                pending_route_state_ref="pending-1",
                missing_requirements=["time_range"],
                safe_question="请补充时间范围。",
                attempt=1,
                max_attempts=2,
                expires_at=NOW + timedelta(minutes=10),
                resume_token="opaque-token",
            ),
        )


def test_goal_dependencies_must_be_local_unique_and_acyclic() -> None:
    with pytest.raises(ValidationError, match="unknown goal"):
        _plan(goals=[_goal(depends_on_goal_ids=["goal-missing"])])

    with pytest.raises(ValidationError, match="goal ids must be unique"):
        _plan(goals=[_goal(), _goal(ordinal=2)])

    with pytest.raises(ValidationError, match="goal dependency graph must be acyclic"):
        _plan(
            goals=[
                _goal("goal-1", ordinal=1, depends_on_goal_ids=["goal-2"]),
                _goal("goal-2", ordinal=2, depends_on_goal_ids=["goal-1"]),
            ]
        )


def test_goal_ordinals_are_positive_unique_and_ordered() -> None:
    with pytest.raises(ValidationError, match="goal ordinals must be unique"):
        _plan(goals=[_goal("goal-1"), _goal("goal-2")])

    with pytest.raises(ValidationError, match="goals must be ordered by ordinal"):
        _plan(goals=[_goal("goal-2", ordinal=2), _goal("goal-1", ordinal=1)])


def test_route_plan_revisions_require_complete_lineage() -> None:
    with pytest.raises(
        ValidationError,
        match="later route plan revisions require previous revision lineage",
    ):
        _plan(revision=2)

    with pytest.raises(
        ValidationError,
        match="first route plan revision cannot reference a previous revision",
    ):
        _plan(
            lineage=RoutePlanLineage(
                previous_route_plan_id="route-plan-0",
                previous_route_plan_revision=1,
            )
        )
