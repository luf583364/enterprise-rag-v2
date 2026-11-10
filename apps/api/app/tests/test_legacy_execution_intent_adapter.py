from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.application.conversation.legacy_execution_intent_adapter import (
    LegacyExecutionIntentAdapter,
    LegacyExecutionIntentDenied,
    legacy_route_for_goal_types,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan import GoalSpec
from app.tests.test_route_plan_cutover import _planned_proceed
from app.tests.test_route_plan_fixtures import NOW, _env, _validator


@pytest.mark.parametrize(
    ("goal_types", "expected"),
    [
        ({"knowledge.question_answer"}, "doc"),
        ({"business.order.lookup"}, "db"),
        ({"knowledge.question_answer", "business.order.lookup"}, "hybrid"),
        ({"business.descriptive_analysis"}, "business"),
        ({"business.comparison"}, "business"),
        ({"delivery.report_request"}, "business"),
        ({"business.descriptive_analysis", "delivery.report_request"}, "business"),
        ({"conversation.social_reply"}, "chat"),
        ({"conversation.history_recall"}, "chat"),
    ],
)
def test_canonical_goal_allowlist_covers_every_supported_legacy_route(goal_types, expected) -> None:
    assert legacy_route_for_goal_types(goal_types) == expected


def test_explicit_resource_scope_selects_structured_file_execution_for_order_lookup() -> None:
    assert (
        legacy_route_for_goal_types(
            {"business.order.lookup"},
            structured_file_lookup=True,
        )
        == "doc"
    )
    assert legacy_route_for_goal_types({"business.order.lookup"}) == "db"


@pytest.mark.parametrize(
    "goal_types",
    [
        set(),
        {"unknown.goal"},
        {"conversation.social_reply", "knowledge.question_answer"},
        {"business.order.lookup", "delivery.report_request"},
    ],
)
def test_canonical_goal_allowlist_rejects_lossy_or_unknown_sets(goal_types) -> None:
    with pytest.raises(LegacyExecutionIntentDenied):
        legacy_route_for_goal_types(goal_types)


def test_lossy_known_composite_has_stable_reason_code() -> None:
    with pytest.raises(LegacyExecutionIntentDenied) as exc_info:
        legacy_route_for_goal_types({"business.order.lookup", "delivery.report_request"})

    assert exc_info.value.code == "COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE"


def test_direct_answer_ignores_preselected_resources_without_tool_scope() -> None:
    result = _planned_proceed()
    envelope = _env("request-1").model_copy(
        update={"requested_resources": RequestedResources(knowledge_base_ids=("kb-default",))}
    )
    goal = GoalSpec(
        goal_id="goal-social",
        ordinal=1,
        domain="conversation",
        goal_type="conversation.social_reply",
        objective="Reply conversationally",
        standalone_query="hello",
        confidence=0.99,
    )
    grant = result.grant.model_copy(
        update={
            "workspace": "conversation",
            "requested_goal_types": ("conversation.social_reply",),
            "authorized_goal_types": ("conversation.social_reply",),
            "authorized_capability_ids": (),
            "authorized_source_ids": (),
        }
    )
    plan = result.plan.model_copy(
        update={
            "request_ref": result.plan.request_ref.model_copy(
                update={"query_envelope_hash": canonical_sha256(envelope)}
            ),
            "goals": (goal,),
            "scope": result.plan.scope.model_copy(
                update={
                    "scope_intent": result.plan.scope.scope_intent.model_copy(
                        update={"requested_resource_refs": RequestedResources()}
                    ),
                    "authorized_scope_grant_ref": grant.to_ref(),
                }
            ),
        }
    )

    intent = _adapter().adapt(plan=plan, grant=grant, envelope=envelope)

    assert intent.route == "chat"
    assert "DIRECT_ANSWER_NO_TOOLS" in intent.reason_codes
    assert intent.authorized_capability_ids == ()
    assert intent.authorized_source_ids == ()
    assert intent.knowledge_base_ids == ()


def test_adapter_binds_the_actual_query_envelope_and_control_plane_versions() -> None:
    result = _planned_proceed()
    intent = _adapter().adapt(
        plan=result.plan,
        grant=result.grant,
        envelope=_env("request-1"),
    )

    assert intent.request_id == intent.trace_id == "request-1"
    assert intent.actor_id == "actor-1"
    assert intent.role == "analyst"
    assert intent.workspace == "knowledge"
    assert intent.release_id == "release-1"


def test_adapter_preserves_route_plan_time_scope_for_live_execution() -> None:
    result = _planned_proceed()
    time_scope = "2026-07-22/2026-07-22"
    goal = result.plan.goals[0]
    requirement = goal.evidence_requirements[0].model_copy(update={"time_scope": time_scope})
    plan = result.plan.model_copy(
        update={
            "goals": (goal.model_copy(update={"evidence_requirements": (requirement,)}),),
            "scope": result.plan.scope.model_copy(
                update={
                    "scope_intent": result.plan.scope.scope_intent.model_copy(
                        update={"time_scope": time_scope}
                    )
                }
            ),
        }
    )

    intent = _adapter().adapt(
        plan=plan,
        grant=result.grant,
        envelope=_env("request-1"),
    )

    assert intent.period_start == date(2026, 7, 22)
    assert intent.period_end == date(2026, 7, 22)
    assert intent.capability_registry_version == "cap-v1"
    assert intent.data_profile_version == "profile-v1"
    assert intent.source_binding_version == "binding-v1"


def test_adapter_rejects_a_route_plan_from_another_envelope() -> None:
    result = _planned_proceed()
    wrong_ref = result.plan.request_ref.model_copy(update={"query_envelope_hash": "0" * 64})
    plan = result.plan.model_copy(update={"request_ref": wrong_ref})

    with pytest.raises(LegacyExecutionIntentDenied, match="QUERY_ENVELOPE_HASH_MISMATCH"):
        _adapter().adapt(
            plan=plan,
            grant=result.grant,
            envelope=_env("request-1"),
        )


@pytest.mark.parametrize(
    ("updates", "expected_code"),
    [
        (
            {"request_id": "other-request", "trace_id": "other-request"},
            "SCOPE_GRANT_REQUEST_MISMATCH",
        ),
        ({"actor_id": "other-actor"}, "SCOPE_GRANT_ACTOR_MISMATCH"),
        ({"role": "viewer"}, "SCOPE_GRANT_ROLE_MISMATCH"),
        (
            {"capability_registry_version": "cap-v2"},
            "CAPABILITY_REGISTRY_VERSION_MISMATCH",
        ),
        ({"data_profile_version": "profile-v2"}, "DATA_PROFILE_VERSION_MISMATCH"),
        ({"source_binding_version": "binding-v2"}, "SOURCE_BINDING_VERSION_MISMATCH"),
        ({"workspace": "business"}, "SCOPE_GRANT_WORKSPACE_MISMATCH"),
    ],
)
def test_adapter_rejects_identity_runtime_or_workspace_drift(updates, expected_code) -> None:
    result = _planned_proceed()
    grant = result.grant.model_copy(update=updates)
    plan = _bind_grant_ref(result.plan, grant)

    with pytest.raises(LegacyExecutionIntentDenied, match=expected_code):
        _adapter().adapt(plan=plan, grant=grant, envelope=_env("request-1"))


def test_adapter_rejects_a_grant_that_is_not_yet_valid() -> None:
    result = _planned_proceed()
    grant = result.grant.model_copy(
        update={
            "issued_at": NOW + timedelta(minutes=1),
            "expires_at": NOW + timedelta(minutes=6),
        }
    )
    plan = _bind_grant_ref(result.plan, grant)

    with pytest.raises(LegacyExecutionIntentDenied, match="SCOPE_GRANT_NOT_YET_VALID"):
        _adapter().adapt(plan=plan, grant=grant, envelope=_env("request-1"))


def test_adapter_requires_the_complete_authorized_goal_set() -> None:
    result = _planned_proceed()
    grant = result.grant.model_copy(
        update={
            "workspace": "hybrid",
            "requested_goal_types": (
                "business.order.lookup",
                "knowledge.question_answer",
            ),
            "authorized_goal_types": (
                "business.order.lookup",
                "knowledge.question_answer",
            ),
        }
    )
    plan = _bind_grant_ref(result.plan, grant)

    with pytest.raises(LegacyExecutionIntentDenied, match="SCOPE_GRANT_GOAL_MISMATCH"):
        _adapter().adapt(plan=plan, grant=grant, envelope=_env("request-1"))


def test_adapter_requires_every_goal_capability_to_be_authorized() -> None:
    result = _planned_proceed()
    grant = result.grant.model_copy(update={"authorized_capability_ids": ()})
    plan = _bind_grant_ref(result.plan, grant)

    with pytest.raises(LegacyExecutionIntentDenied, match="SCOPE_GRANT_CAPABILITY_MISMATCH"):
        _adapter().adapt(plan=plan, grant=grant, envelope=_env("request-1"))


def test_adapter_rejects_goal_entities_outside_the_grant() -> None:
    result = _planned_proceed()
    goal = result.plan.goals[0].model_copy(update={"entity_refs": ("entity:secret",)})
    plan = result.plan.model_copy(update={"goals": (goal,)})

    with pytest.raises(LegacyExecutionIntentDenied, match="SCOPE_GRANT_ENTITY_MISMATCH"):
        _adapter().adapt(
            plan=plan,
            grant=result.grant,
            envelope=_env("request-1"),
        )


def test_adapter_rejects_resource_intent_drift_from_the_envelope() -> None:
    result = _planned_proceed()
    plan_scope = result.plan.scope.model_copy(
        update={
            "scope_intent": result.plan.scope.scope_intent.model_copy(
                update={
                    "requested_resource_refs": RequestedResources(knowledge_base_ids=("kb-secret",))
                }
            )
        }
    )
    plan = result.plan.model_copy(update={"scope": plan_scope})

    with pytest.raises(
        LegacyExecutionIntentDenied,
        match="ROUTE_PLAN_RESOURCE_INTENT_MISMATCH",
    ):
        _adapter().adapt(
            plan=plan,
            grant=result.grant,
            envelope=_env("request-1"),
        )


def test_adapter_rejects_explicit_resources_outside_the_grant() -> None:
    result = _planned_proceed()
    resources = RequestedResources(knowledge_base_ids=("kb-secret",))
    envelope = _env("request-1").model_copy(update={"requested_resources": resources})
    request_ref = result.plan.request_ref.model_copy(
        update={"query_envelope_hash": canonical_sha256(envelope)}
    )
    plan_scope = result.plan.scope.model_copy(
        update={
            "scope_intent": result.plan.scope.scope_intent.model_copy(
                update={"requested_resource_refs": resources}
            )
        }
    )
    plan = result.plan.model_copy(update={"request_ref": request_ref, "scope": plan_scope})

    with pytest.raises(LegacyExecutionIntentDenied, match="SCOPE_GRANT_RESOURCE_MISMATCH"):
        _adapter().adapt(plan=plan, grant=result.grant, envelope=envelope)


def test_adapter_requires_scope_outcome_and_limitations_to_match_the_grant() -> None:
    result = _planned_proceed()
    grant = result.grant.model_copy(
        update={"scope_outcome": "partial", "limitation_codes": ("SOURCE_LIMITED",)}
    )
    plan = _bind_grant_ref(result.plan, grant)

    with pytest.raises(LegacyExecutionIntentDenied, match="SCOPE_GRANT_PROJECTION_MISMATCH"):
        _adapter().adapt(plan=plan, grant=grant, envelope=_env("request-1"))


def test_adapter_converts_route_plan_validation_failures_to_a_stable_denial() -> None:
    result = _planned_proceed()
    invalid_goal = result.plan.goals[0].model_copy(update={"goal_type": "unknown.goal"})
    invalid_plan = result.plan.model_copy(update={"goals": (invalid_goal,)})

    with pytest.raises(LegacyExecutionIntentDenied, match="ROUTE_PLAN_INVALID"):
        _adapter().adapt(
            plan=invalid_plan,
            grant=result.grant,
            envelope=_env("request-1"),
        )


def _adapter() -> LegacyExecutionIntentAdapter:
    return LegacyExecutionIntentAdapter(_validator(), clock=lambda: NOW)


def _bind_grant_ref(plan, grant):
    return plan.model_copy(
        update={
            "scope": plan.scope.model_copy(update={"authorized_scope_grant_ref": grant.to_ref()})
        }
    )
