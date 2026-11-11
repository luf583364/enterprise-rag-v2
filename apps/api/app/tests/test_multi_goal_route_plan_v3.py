"""The explicit v3 route proof is source- and instance-bound, not executable."""

from __future__ import annotations

from copy import deepcopy

import pytest

from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import (
    GoalSpecV2,
    PolicySummary,
    QueryResolution,
    RequestRef,
    RoutePlanV3,
    RouteScopeV3,
    ScopeIntent,
)
from app.domain.query_routing.route_plan_validator import (
    RoutePlanValidationError,
    RoutePlanValidator,
)
from app.tests.test_multi_goal_document_authorization import _case, _issue
from app.tests.test_multi_goal_scope_issuance import _GOAL_REGISTRY, _resolved


GOAL_IDS = {"g1": "goal:1", "g2": "goal:2"}


def _proof():
    candidate, envelope, packet = _case()
    decision, _, _ = _issue()
    grant = decision.grant
    goals = tuple(
        GoalSpecV2(
            goal_id=GOAL_IDS[item.candidate_id],
            ordinal=item.ordinal,
            domain="knowledge",
            goal_type=item.goal_type,
            objective=item.objective,
            standalone_query=item.standalone_query,
            requirement_id=item.candidate_id,
            requirement_span_ref=item.requirement_span.model_dump(),
            output_intent=item.output_intent,
            confidence=item.confidence,
        )
        for item in candidate.goal_candidates
    )
    plan = RoutePlanV3(
        route_plan_id="route:v3",
        revision=1,
        disposition="proceed",
        request_ref=RequestRef(
            request_id=envelope.request_context.request_id,
            trace_id=envelope.request_context.trace_id,
            query_envelope_hash=canonical_sha256(envelope),
            context_packet_id=packet.context_packet_id,
            context_packet_revision=1,
        ),
        query_resolution=QueryResolution(
            effective_query=packet.effective_query,
            dialogue_act="request_information",
            conversation_action="new_query",
            relation_type="standalone",
        ),
        goals=goals,
        scope=RouteScopeV3(
            scope_intent=ScopeIntent(
                requested_resource_refs=envelope.requested_resources,
                derivation="explicit_user_selection",
            ),
            authorized_scope_grant_ref=grant.to_route_ref_v3(),
            scope_outcome="full",
        ),
        delivery_intent=envelope.delivery_preference,
        policy_summary=PolicySummary(
            semantic_confidence=0.95,
            goal_registry_version=_GOAL_REGISTRY.registry_version,
            slot_schema_version="slot-schema.v1",
            policy_snapshot_version=envelope.runtime_snapshot.configuration_version,
        ),
    )
    return plan, grant, envelope, packet, _resolved(candidate, (None, None)), decision


def _validate(plan, grant, envelope, packet, resolved, decision):
    return MultiGoalRoutePlanValidator(_GOAL_REGISTRY).validate_v3(
        plan,
        grant=grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids=GOAL_IDS,
        document_decision=decision,
    )


def test_v3_route_proves_two_distinct_goal_instances_without_opening_old_path() -> None:
    plan, grant, envelope, packet, resolved, decision = _proof()
    assert _validate(plan, grant, envelope, packet, resolved, decision) == plan
    with pytest.raises(RoutePlanValidationError, match="ROUTE_PLAN_VERSION_UNSUPPORTED"):
        RoutePlanValidator(_GOAL_REGISTRY).validate(plan, grant=grant)
    with pytest.raises(ValueError, match="execution binding unavailable"):
        grant.to_execution_ref()


@pytest.mark.parametrize(
    "mutate,code",
    [
        (lambda data: data["goals"][1].update(goal_id="goal:1"), "goal ids must be unique"),
        (lambda data: data["goals"][1].update(standalone_query="伪造查询"), "GOAL_SOURCE_MISMATCH"),
        (
            lambda data: data["goals"][1].update(output_intent="document_catalog"),
            "GOAL_SOURCE_MISMATCH",
        ),
        (lambda data: data["goals"][1].update(requirement_id="forged"), "GOAL_SOURCE_MISMATCH"),
        (
            lambda data: data["request_ref"].update(query_envelope_hash="f" * 64),
            "REQUEST_CONTEXT_MISMATCH",
        ),
        (
            lambda data: data["scope"]["authorized_scope_grant_ref"].update(grant_hash="f" * 64),
            "INSTANCE_GRANT_MISMATCH",
        ),
        (
            lambda data: data["scope"]["scope_intent"]["requested_resource_refs"].update(
                document_ids=["doc-a"]
            ),
            "REQUEST_CONTEXT_MISMATCH",
        ),
        (
            lambda data: data["goals"][0].update(
                constraint_refs=[
                    {
                        "kind": "time",
                        "resolved_ref": "slot:time:forged",
                        "origin_requirement_id": "g1",
                    }
                ]
            ),
            "GOAL_SOURCE_MISMATCH",
        ),
    ],
)
def test_forged_route_projections_fail_closed(mutate, code: str) -> None:
    plan, grant, envelope, packet, resolved, decision = _proof()
    data = deepcopy(plan.model_dump(mode="json"))
    mutate(data)
    with pytest.raises((RoutePlanValidationError, ValueError)) as caught:
        _validate(data, grant, envelope, packet, resolved, decision)
    assert code in str(caught.value)


def test_document_route_requires_the_issuer_lineage_receipt() -> None:
    plan, grant, envelope, packet, resolved, _ = _proof()
    with pytest.raises(RoutePlanValidationError, match="DOCUMENT_LINEAGE_MISMATCH"):
        _validate(plan, grant, envelope, packet, resolved, None)
