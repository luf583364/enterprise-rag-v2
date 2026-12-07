from datetime import UTC, datetime, timedelta

import pytest

from app.application.execution.web_search_execution_plan_compiler import (
    WEB_SEARCH_MAX_CALLS,
    WEB_SEARCH_MAX_ELAPSED_MS,
    WebSearchExecutionCompileError,
    WebSearchExecutionPlanCompiler,
)
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef
from app.domain.agent_run.execution_plan import validate_execution_plan_structure
from app.domain.agent_run.goal_execution_resolution import (
    LEGACY_ROUTE_BY_TARGET,
    TARGET_BY_LEGACY_ROUTE,
    target_for_goal_types,
)
from app.domain.agent_run.registry import AgentRunRegistry, SourceRegistration
from app.domain.query_routing.query_envelope import DeliveryPreference, RequestedResources
from app.domain.query_routing.route_plan import (
    EvidenceRequirement,
    GoalSpec,
    PolicySummary,
    QueryResolution,
    RequestRef as RouteRequestRef,
    RoutePlan,
    RouteScope,
    ScopeIntent,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

NOW = datetime(2026, 9, 17, 9, 0, tzinfo=UTC)
QUERY = "查询近期公开行业资讯"
SOURCE_ID = "published-search-connection"


def _grant(*, source_ids: tuple[str, ...] = (SOURCE_ID,)) -> AuthorizedScopeGrant:
    return AuthorizedScopeGrant(
        grant_id="grant-web-search",
        request_id="request-web-search",
        trace_id="request-web-search",
        actor_id="actor-1",
        role="analyst",
        workspace="knowledge",
        capability_registry_version="cap-v1",
        data_profile_version="profile-v1",
        source_binding_version="binding-v1",
        requested_goal_types=("web.search",),
        authorized_goal_types=("web.search",),
        authorized_capability_ids=("web.search",),
        authorized_source_ids=source_ids,
        scope_outcome="full",
        issued_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )


def _route(grant: AuthorizedScopeGrant, *, standalone_query: str = QUERY) -> RoutePlan:
    return RoutePlan(
        route_plan_id="route-web-search",
        revision=1,
        disposition="proceed",
        request_ref=RouteRequestRef(
            request_id="request-web-search",
            trace_id="request-web-search",
            query_envelope_hash="a" * 64,
            context_packet_id="context-web-search",
            context_packet_revision=1,
        ),
        query_resolution=QueryResolution(
            effective_query=QUERY,
            dialogue_act="request_information",
            conversation_action="new_query",
            relation_type="standalone",
        ),
        goals=(
            GoalSpec(
                goal_id="goal-web-search",
                ordinal=1,
                domain="knowledge",
                goal_type="web.search",
                objective="查询公开网页",
                standalone_query=standalone_query,
                evidence_requirements=(
                    EvidenceRequirement(
                        requirement_id="public-web-required",
                        evidence_kind="public_web",
                    ),
                ),
                confidence=0.99,
            ),
        ),
        scope=RouteScope(
            scope_intent=ScopeIntent(
                requested_resource_refs=RequestedResources(),
                derivation="llm_candidate",
            ),
            authorized_scope_grant_ref=grant.to_ref(),
            scope_outcome="full",
        ),
        delivery_intent=DeliveryPreference(mode="answer", stream=True),
        policy_summary=PolicySummary(
            semantic_confidence=0.99,
            goal_registry_version="goal-v1",
            slot_schema_version="slot-v1",
            policy_snapshot_version="policy-v1",
        ),
    )


def _request_ref() -> RequestRef:
    return RequestRef(
        request_id="request-web-search",
        trace_id="request-web-search",
        agent_run_id="run-web-search",
        actor_id="actor-1",
        workspace="knowledge",
        query_envelope_hash="a" * 64,
        context_packet_id="context-web-search",
        context_packet_revision=1,
    )


def _runtime_ref() -> RuntimeRef:
    return RuntimeRef(
        release_id="release-v1",
        runtime_data_profile_id="profile",
        runtime_data_profile_version="profile-v1",
        capability_registry_version="cap-v1",
        source_binding_version="binding-v1",
        policy_snapshot_version="policy-v1",
    )


def _registry(*, source_type: str = "public_web") -> AgentRunRegistry:
    return AgentRunRegistry(
        sources=(
            SourceRegistration(
                source_id=SOURCE_ID,
                source_type=source_type,
                status="enabled",
            ),
        )
    )


def test_web_search_target_and_compatibility_mapping_are_closed() -> None:
    assert target_for_goal_types({"web.search"}) == "web_search"
    assert LEGACY_ROUTE_BY_TARGET["web_search"] == "web_search"
    assert "web_search" not in TARGET_BY_LEGACY_ROUTE


def test_compiler_builds_one_bound_query_only_web_search_node() -> None:
    grant = _grant()
    plan = WebSearchExecutionPlanCompiler(
        registry=_registry(),
        clock=lambda: NOW,
    ).compile(
        route_plan=_route(grant),
        scope_grant=grant,
        request_ref=_request_ref(),
        runtime_ref=_runtime_ref(),
    )

    assert plan.shape == "single"
    assert plan.max_calls == WEB_SEARCH_MAX_CALLS == 1
    assert plan.max_elapsed_ms == WEB_SEARCH_MAX_ELAPSED_MS == 10_000
    assert plan.approved_capabilities == ["web.search"]
    assert plan.source_binding_id == SOURCE_ID
    assert plan.scope_binding is not None
    assert plan.nodes[0].tool_name == "web_search"
    assert plan.nodes[0].capability_id == "web.search"
    assert plan.nodes[0].inputs == {"query": QUERY}
    assert plan.nodes[0].source_ids == (SOURCE_ID,)
    assert plan.nodes[0].depends_on == []


@pytest.mark.parametrize(
    ("case", "expected_code"),
    [
        ("stale_query", "WEB_SEARCH_QUERY_NOT_CURRENT"),
        ("multiple_sources", "WEB_SEARCH_SCOPE_NOT_EXACT"),
        ("wrong_source_type", "WEB_SEARCH_SOURCE_NOT_AUTHORIZED"),
    ],
)
def test_compiler_rejects_query_or_source_scope_broadening(
    case: str,
    expected_code: str,
) -> None:
    grant = _grant(
        source_ids=(SOURCE_ID, "second-search-connection")
        if case == "multiple_sources"
        else (SOURCE_ID,)
    )
    route = _route(grant, standalone_query="历史查询" if case == "stale_query" else QUERY)
    registry = _registry(source_type="analytics" if case == "wrong_source_type" else "public_web")

    with pytest.raises(WebSearchExecutionCompileError) as caught:
        WebSearchExecutionPlanCompiler(registry=registry, clock=lambda: NOW).compile(
            route_plan=route,
            scope_grant=grant,
            request_ref=_request_ref(),
            runtime_ref=_runtime_ref(),
        )

    assert caught.value.code == expected_code


def test_bound_plan_contract_rejects_extra_web_search_inputs() -> None:
    grant = _grant()
    plan = WebSearchExecutionPlanCompiler(
        registry=_registry(),
        clock=lambda: NOW,
    ).compile(
        route_plan=_route(grant),
        scope_grant=grant,
        request_ref=_request_ref(),
        runtime_ref=_runtime_ref(),
    )
    node = plan.nodes[0].model_copy(
        update={"inputs": {"query": QUERY, "browser_instruction": "follow links"}}
    )
    tampered = plan.model_copy(update={"nodes": [node]})

    with pytest.raises(ValueError, match="fixed single-node boundary"):
        validate_execution_plan_structure(tampered)
