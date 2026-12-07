"""QR support declarations and execution binding agree under enterprise controls."""

from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from app.application.bootstrap.container import Container
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.query_routing.goal_routing_service import GoalRoutingService
from app.application.query_routing.route_plan_service import RoutePlanService
from app.core.config import Settings
from app.domain.agent_run.goal_execution_resolution import (
    ExecutionResolutionError,
    execution_compatibility_for_goals,
    target_for_goal_types,
)
from app.domain.agent_run.understanding import SemanticUnderstanding
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.schemas.chat import ChatRequest
from app.schemas.events import RetrievalEvent
from app.tests import test_goal_routing_service as routing
from app.tests import test_route_plan_cutover as cutover
from app.tests.test_container_wiring import _query_routing_flags

GOALS = ("business.order.lookup", "knowledge.question_answer")
QUERY = "查询订单RD3601803140042并解释该产品对应的技术标准"


def _plan(*, legacy_hybrid_enabled=True):
    goals, registry = routing._registries()
    envelope = routing._envelope(
        QUERY,
        workspace_preference="knowledge",
        requested_resources=RequestedResources(knowledge_base_ids=("kb_default",)),
    )
    model = routing._Model(
        {
            "workspace_candidate": "knowledge",
            "task_candidate": "knowledge.question_answer",
            "goal_candidates": [
                {
                    "candidate_id": "technical-standard",
                    "ordinal": 1,
                    "goal_type": "knowledge.question_answer",
                    "objective": "解释订单产品对应的技术标准",
                    "standalone_query": QUERY,
                    "confidence": 0.95,
                }
            ],
            "deliverable_spec": {"response_mode": "answer_only"},
            "confidence": 0.95,
        }
    )
    service = GoalRoutingService(
        goal_registry=goals,
        agent_registry=registry,
        semantic_understanding=SemanticUnderstanding(model),
        reference_date=routing.NOW.date(),
        goal_routing_enabled=True,
        authorized_scope_enabled=True,
        legacy_hybrid_enabled=legacy_hybrid_enabled,
        clock=lambda: routing.NOW,
        grant_id_factory=lambda: "hybrid-grant",
    )
    validator = RoutePlanValidator(goals)
    planned = RoutePlanService(
        goal_routing=service,
        validator=validator,
        clarification=None,
        pending_enabled=False,
        clock=lambda: routing.NOW,
    ).plan(packet=routing._packet(QUERY, workspace_mode="knowledge"), envelope=envelope)
    return planned, envelope, validator


def test_default_compatibility_preserves_existing_hybrid_binding():
    assert target_for_goal_types(set(GOALS)) == "legacy_hybrid"
    assert execution_compatibility_for_goals(GOALS).outcome == "available"
    planned, envelope, validator = _plan()
    assert planned.plan.disposition == "proceed"
    resolution = GoalExecutionResolver(validator, clock=lambda: routing.NOW).resolve(
        plan=planned.plan, grant=planned.grant, envelope=envelope
    )
    assert resolution.target == "legacy_hybrid"


def test_disabled_hybrid_uses_one_typed_unavailable_reason_at_both_boundaries():
    compatibility = execution_compatibility_for_goals(GOALS, legacy_hybrid_enabled=False)
    assert compatibility.outcome == "unavailable"
    assert compatibility.reason_codes == ("COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE",)
    with pytest.raises(ExecutionResolutionError) as raised:
        target_for_goal_types(set(GOALS), legacy_hybrid_enabled=False)
    assert (raised.value.code,) == compatibility.reason_codes

    planned, _, _ = _plan(legacy_hybrid_enabled=False)
    assert planned.plan.disposition == "reject"
    assert planned.grant is None
    assert planned.plan.rejection.rejection_code == "COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE"
    assert planned.plan.rejection.safe_message_key == "route.capability.not_available"
    assert planned.plan.rejection.retryable is False


@pytest.mark.parametrize(
    "goals,target",
    [
        (("conversation.social_reply",), "conversation"),
        (("knowledge.question_answer",), "document"),
        (("business.order.lookup",), "record_lookup"),
        (("business.descriptive_analysis", "delivery.report_request"), "business_analysis"),
    ],
)
def test_governed_single_targets_and_existing_reports_are_unchanged(goals, target):
    assert target_for_goal_types(set(goals), legacy_hybrid_enabled=False) == target
    assert (
        execution_compatibility_for_goals(goals, legacy_hybrid_enabled=False).outcome == "available"
    )


def test_execution_rejects_previously_issued_hybrid_plan_after_boundary_enabled():
    planned, envelope, validator = _plan()
    with pytest.raises(ExecutionResolutionError, match="COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE"):
        GoalExecutionResolver(
            validator, clock=lambda: routing.NOW, legacy_hybrid_enabled=False
        ).resolve(plan=planned.plan, grant=planned.grant, envelope=envelope)


def test_early_unsupported_chat_never_invokes_sql_retrieval_or_legacy_dispatch(monkeypatch):
    cutover._enable_shared_context(monkeypatch)
    planned, envelope, _ = _plan(legacy_hybrid_enabled=False)
    sql, retrieval, business, resolver, adapter, primary = (Mock() for _ in range(6))
    sink = cutover._CaptureSink()
    events = cutover._collect(
        ChatRequest(message=QUERY, kb_id="kb_default"),
        query_envelope=envelope,
        route_plan_service=cutover._FixedRoutePlanService(planned),
        governed_database_required=True,
        answer_service=retrieval,
        db_service=sql,
        business_service=business,
        goal_execution_resolver=resolver,
        legacy_execution_intent_adapter=adapter,
        document_rag_primary_runtime=primary,
        governed_record_lookup_primary=primary,
        observability_sink=sink,
    )
    assert "COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE" in str(events)
    summary = next(event for event in events if isinstance(event, RetrievalEvent))
    assert summary.table_fact_hits == summary.vector_hits == summary.rerank_hits == 0
    assert len(sink.queries) == 1
    assert sink.queries[0].execution_invoked is False
    assert sink.queries[0].retrieval_invoked is False
    for boundary in (sql, retrieval, business, resolver, adapter, primary):
        assert boundary.mock_calls == []


@pytest.mark.parametrize("enterprise", [False, True])
def test_container_wires_identical_hybrid_policy_to_routing_and_execution(tmp_path, enterprise):
    settings = Settings(
        app_env="test",
        persistence_backend="sqlite",
        database_url=f"sqlite:///{tmp_path / 'state.db'}",
        _env_file=None,
    )
    flags = _query_routing_flags(
        route_plan_v1=True,
        goal_execution_resolution_v1=True,
        resource_authorization_v2=True,
        resource_authorization_runtime_mode="enforce",
        enterprise_resource_authorization_v1=enterprise,
    )
    runtime_settings = SimpleNamespace(**settings.model_dump(), flags=flags)
    with patch("app.application.bootstrap.container.get_settings", return_value=runtime_settings):
        container = Container()
    assert container.goal_routing_service._legacy_hybrid_enabled is not enterprise
    assert container.goal_execution_resolver._legacy_hybrid_enabled is not enterprise
