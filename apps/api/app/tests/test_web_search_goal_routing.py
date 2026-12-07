from datetime import UTC, date, datetime

import pytest

from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.query_routing.goal_routing_service import GoalRoutingService
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.query_routing.route_plan_service import RoutePlanService
from app.application.access.resource_authorization_runtime_service import (
    ResourceAuthorizationRuntimeService,
)
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.registry import AgentRunRegistry, RolePolicy, SourceRegistration
from app.domain.agent_run.resolver import ResolvedUnderstanding
from app.domain.agent_run.understanding import SemanticUnderstanding, UnderstandingCandidate
from app.domain.context.query_plan import QueryPlan
from app.domain.network_policy.contracts import ResolvedNetworkContextV1
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.query_envelope import (
    QUERY_ENVELOPE_V3_SCHEMA_VERSION,
    ActorContext,
    ConversationContext,
    DeliveryPreference,
    QueryEnvelopeV3,
    QueryInput,
    ReplayPolicy,
    RequestContext,
    RequestedResources,
    RuntimeSnapshot,
)

NOW = datetime(2026, 9, 17, 8, 30, tzinfo=UTC)


class _FailingModel:
    def __init__(self) -> None:
        self.calls = 0

    def generate(self, query: str, memory: list) -> str:
        del query, memory
        self.calls += 1
        raise AssertionError("web search routing must not call semantic understanding")


def _source(source_id: str, *, status: str = "enabled") -> SourceRegistration:
    return SourceRegistration(
        source_id=source_id,
        source_type="public_web",
        status=status,
        capabilities=frozenset({"web_search"}),
    )


def _registry(*sources: SourceRegistration) -> AgentRunRegistry:
    return AgentRunRegistry(
        roles={"searcher": RolePolicy(capabilities={"web.search"})},
        sources=list(sources),
    )


def _envelope(
    query: str,
    *,
    requested_resources: RequestedResources | None = None,
) -> QueryEnvelopeV3:
    runtime = RuntimeSnapshot(
        release_id="release-1",
        configuration_version="config-v1",
        capability_registry_version="capability-v1",
        standard_business_model_version="business-v1",
        data_profile_version="profile-v1",
        source_binding_version="binding-v1",
    )
    return QueryEnvelopeV3(
        schema_version=QUERY_ENVELOPE_V3_SCHEMA_VERSION,
        request_context=RequestContext(
            request_id="req-1",
            trace_id="req-1",
            root_span_id="root-1",
            received_at=NOW,
        ),
        actor_context=ActorContext(
            actor_id="actor-1",
            role="searcher",
            auth_session_id="auth-1",
            identity_version="identity-v1",
        ),
        conversation_context=ConversationContext(
            conversation_session_id="session-1",
            message_store_revision=1,
        ),
        query_input=QueryInput(raw_query=query, locale="zh-CN", timezone="Asia/Shanghai"),
        workspace_preference="knowledge",
        requested_resources=requested_resources or RequestedResources(),
        delivery_preference=DeliveryPreference(mode="answer", stream=True),
        runtime_snapshot=runtime,
        replay_policy=ReplayPolicy(
            trace_detail_level="standard",
            restricted_snapshot_enabled=True,
        ),
        network_context=ResolvedNetworkContextV1(
            schema_version="resolved-network-context.v1",
            request_id="req-1",
            trace_id="req-1",
            actor_id="actor-1",
            auth_session_id="auth-1",
            workspace_id="workspace-1",
            conversation_session_id="session-1",
            network_binding_revision=1,
            answer_method="web_search",
            recipient_set_hash="a" * 64,
            release_id=runtime.release_id,
            data_profile_version=runtime.data_profile_version,
            source_binding_version=runtime.source_binding_version,
            model_access_release_id="model-access-1",
            authorization_revision=0,
            network_policy_revision=1,
        ),
    )


def _packet(raw_query: str, effective_query: str) -> ContextPacket:
    return ContextPacket(
        context_packet_id="context-1",
        envelope=AgentRunEnvelope(
            agent_run_id="run-1",
            request_id="req-1",
            session_id="session-1",
            workspace_mode="knowledge",
            raw_query=raw_query,
            release_id="release-1",
        ),
        effective_query=effective_query,
        query_plan=QueryPlan(
            raw_query=raw_query,
            action="rewrite",
            relation_type="recent_context_followup",
            effective_query=effective_query,
            history_scope="recent",
        ),
    )


def _service(
    registry: AgentRunRegistry,
    model: _FailingModel,
    *,
    resource_authorization_runtime: ResourceAuthorizationRuntimeService | None = None,
) -> GoalRoutingService:
    return GoalRoutingService(
        goal_registry=GoalRegistry(
            registry_version="test-v1",
            goals=(
                GoalDefinition(
                    goal_type="web.search",
                    domain="knowledge",
                    allowed_evidence_kinds=("public_web",),
                    required_evidence_kinds=("public_web",),
                ),
            ),
        ),
        agent_registry=registry,
        semantic_understanding=SemanticUnderstanding(model),
        reference_date=date(2026, 9, 17),
        goal_routing_enabled=True,
        authorized_scope_enabled=True,
        resource_authorization_runtime=resource_authorization_runtime,
        clock=lambda: NOW,
        grant_id_factory=lambda: "grant-web-search",
    )


def test_web_search_grant_binds_current_formal_authorization_revision() -> None:
    model = _FailingModel()
    envelope = _envelope("今天南京的天气是什么样的啊？")
    envelope = envelope.model_copy(
        update={
            "actor_context": envelope.actor_context.model_copy(
                update={"authorization_revision": 44}
            ),
            "network_context": envelope.network_context.model_copy(
                update={"authorization_revision": 44}
            ),
        }
    )

    result = _service(
        _registry(_source("public-search")),
        model,
        resource_authorization_runtime=ResourceAuthorizationRuntimeService(mode="legacy"),
    ).route(
        packet=_packet(envelope.query_input.raw_query, envelope.query_input.raw_query),
        envelope=envelope,
    )

    assert result.status == "proceed"
    assert result.grant is not None
    assert result.grant.authorization_mode == "legacy"
    assert result.grant.authorization_revision == 44


def test_web_search_method_routes_one_effective_query_to_one_public_source() -> None:
    model = _FailingModel()
    result = _service(_registry(_source("public-search")), model).route(
        packet=_packet("继续查一下", "当前有效搜索词"),
        envelope=_envelope("继续查一下"),
    )

    assert result.status == "proceed"
    assert model.calls == 0
    assert len(result.goals) == 1
    assert result.goals[0].goal_type == "web.search"
    assert result.goals[0].standalone_query == "当前有效搜索词"
    assert tuple(item.evidence_kind for item in result.goals[0].evidence_requirements) == (
        "public_web",
    )
    assert result.grant is not None
    assert result.grant.scope_outcome == "full"
    assert result.grant.workspace == "knowledge"
    assert result.grant.authorized_goal_types == ("web.search",)
    assert result.grant.authorized_capability_ids == ("web.search",)
    assert result.grant.authorized_source_ids == ("public-search",)
    assert result.grant.knowledge_base_ids == ()
    assert result.grant.document_ids == ()
    assert result.grant.attachment_refs == ()


@pytest.mark.parametrize("enabled,expected", [(True, "proceed"), (False, "reject")])
def test_feedback_entry_preserves_the_existing_pure_web_capability(enabled, expected):
    model = _FailingModel()
    service = _service(_registry(_source("public-search")), model)
    service._multi_goal_route_entry_enabled = True
    service._goal_execution_feedback_enabled = enabled
    result = service.route(
        packet=_packet("搜索行业资料", "搜索行业资料"), envelope=_envelope("搜索行业资料")
    )
    assert result.status == expected
    if enabled:
        assert result.grant.authorized_source_ids == ("public-search",)
        assert result.grant.knowledge_base_ids == ()
    assert model.calls == 0


def test_feedback_web_entry_forms_a_valid_plan_for_the_existing_executor():
    model = _FailingModel()
    service = _service(_registry(_source("public-search")), model)
    service._multi_goal_route_entry_enabled = True
    service._goal_execution_feedback_enabled = True
    validator = RoutePlanValidator(service._goal_registry)
    envelope = _envelope("搜索行业资料")
    planned = RoutePlanService(
        goal_routing=service,
        validator=validator,
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
        multi_goal_route_entry_enabled=True,
        multi_goal_execution_enabled=True,
    ).plan(packet=_packet("搜索行业资料", "搜索行业资料"), envelope=envelope)

    assert planned.status == "planned"
    assert planned.plan is not None and planned.plan.disposition == "proceed"
    assert planned.multi_goal_handoff is None
    resolution = GoalExecutionResolver(validator, clock=lambda: NOW).resolve(
        plan=planned.plan,
        grant=planned.grant,
        envelope=envelope,
    )
    assert resolution.target == "web_search"
    assert model.calls == 0


@pytest.mark.parametrize(
    "resources",
    [
        RequestedResources(selection_mode="scoped", knowledge_base_ids=("kb-private",)),
        RequestedResources(selection_mode="scoped", attachment_refs=("attachment-private",)),
    ],
)
def test_feedback_does_not_mix_web_search_with_private_resources(resources):
    model = _FailingModel()
    service = _service(_registry(_source("public-search")), model)
    service._multi_goal_route_entry_enabled = True
    service._goal_execution_feedback_enabled = True
    result = service.route(
        packet=_packet("搜索", "搜索"), envelope=_envelope("搜索", requested_resources=resources)
    )
    assert result.status == "reject"
    assert result.grant is not None and result.grant.scope_outcome == "denied"
    assert result.grant.authorized_source_ids == ()
    assert model.calls == 0


@pytest.mark.parametrize(
    "requested_resources",
    [
        RequestedResources(selection_mode="scoped", knowledge_base_ids=("kb-1",)),
        RequestedResources(selection_mode="scoped", document_ids=("doc-1",)),
        RequestedResources(selection_mode="scoped", attachment_refs=("att-1",)),
        RequestedResources(selection_mode="all_authorized"),
    ],
)
def test_web_search_method_rejects_internal_resource_scope(
    requested_resources: RequestedResources,
) -> None:
    model = _FailingModel()
    result = _service(_registry(_source("public-search")), model).route(
        packet=_packet("搜索", "只搜索当前问题"),
        envelope=_envelope("搜索", requested_resources=requested_resources),
    )

    assert result.status == "reject"
    assert result.grant is not None
    assert result.grant.scope_outcome == "denied"
    assert result.grant.authorized_source_ids == ()
    assert model.calls == 0


@pytest.mark.parametrize(
    "sources",
    [
        (),
        (_source("public-search", status="disabled"),),
        (_source("public-search-1"), _source("public-search-2")),
    ],
)
def test_web_search_scope_fails_closed_without_one_enabled_public_source(
    sources: tuple[SourceRegistration, ...],
) -> None:
    model = _FailingModel()
    result = _service(_registry(*sources), model).route(
        packet=_packet("搜索", "当前有效搜索词"),
        envelope=_envelope("搜索"),
    )

    assert result.status == "reject"
    assert result.grant is not None
    assert result.grant.scope_outcome == "denied"
    assert result.grant.authorized_source_ids == ()
    assert model.calls == 0


def test_scope_authorizer_cannot_bypass_public_source_uniqueness() -> None:
    grant = AuthorizedScopeService(
        _registry(_source("public-search-1"), _source("public-search-2"))
    ).authorize(
        envelope=_envelope("搜索"),
        goal_types=("web.search",),
        resolved=ResolvedUnderstanding(candidate=UnderstandingCandidate.empty()),
        grant_id="grant-direct",
        issued_at=NOW,
    )

    assert grant.scope_outcome == "denied"
    assert grant.authorized_source_ids == ()
