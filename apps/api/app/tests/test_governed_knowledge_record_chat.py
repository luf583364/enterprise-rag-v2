"""Chat uses the real Goal resolver and one governed composite data execution."""

import asyncio
from types import SimpleNamespace

import pytest

from app.application.execution.authorized_resource_routing_service import (
    AuthorizedResourceRoutingService,
    ResourceRoutingDecision,
)
from app.application.conversation.chat_service import run_chat_stream
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.access.knowledge_base_access_guard import KnowledgeBaseSourceBinding
from app.domain.agent_run.resource_selection import (
    ResourceSelectionCandidate,
    ResourceSelectionPlan,
)
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, CitationsEvent, DoneEvent, ErrorEvent
from app.tests.test_goal_routing_service import _registries
from app.tests.test_governed_knowledge_record_composite_primary import ORDER, RULE, _runtime
from app.tests.test_governed_record_lookup_chat import _CountedPrimary, _ForbiddenLegacy, _RoutePlan
from app.tests.test_route_plan_cutover import _CaptureSink, _enable_shared_context


def _decision(request):
    scope = request["knowledge_scope"]
    grant, route = request["grant"], request["route_plan"]
    return ResourceRoutingDecision(
        selection_mode="all_authorized",
        selected_resource_names=("Policy",),
        duration_ms=1,
        plan=ResourceSelectionPlan(
            selection_plan_id="selected-policy",
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            route_plan_id=route.route_plan_id,
            route_plan_revision=route.revision,
            scope_grant_id=grant.grant_id,
            scope_grant_hash=grant.grant_hash,
            catalog_hash="c" * 64,
            strategy="bounded_authorized_fanout",
            outcome="selected",
            hard_scope_applied=False,
            eligible_resource_ids=("policy",),
            selected_resource_ids=("policy",),
            max_selected=3,
            candidates=(
                ResourceSelectionCandidate(
                    resource_id="policy",
                    source_id="policy",
                    rank=1,
                    score=1,
                    priority=1,
                ),
            ),
        ),
        knowledge_base_snapshot=scope.snapshot,
        scope_grant=grant,
        selected_source_bindings=tuple(
            KnowledgeBaseSourceBinding(**source.model_dump()) for source in scope.sources
        ),
        auth_session_id=scope.auth_session_id,
        identity_version=scope.identity_version,
    )


def _chat(
    monkeypatch,
    *,
    enabled=True,
    missing=None,
    tamper_scope=False,
    failure=None,
    consumer_failure=False,
    revoke=None,
):
    _enable_shared_context(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service._sales_logistics_primary_interlock_required",
        lambda _: False,
    )
    runtime, request, sql, retrieval, completion, audit, state = _runtime(
        failure=failure, revoke=revoke
    )
    registry = _registries()[0]
    route = request["route_plan"]
    request["route_plan"] = route.model_copy(
        update={
            "policy_summary": route.policy_summary.model_copy(
                update={
                    "goal_registry_version": registry.registry_version,
                }
            ),
            "goals": tuple(
                goal.model_copy(
                    update={
                        "resolved_slot_refs": ("slot:business_identifier:synthetic-order",),
                    }
                )
                if goal.goal_type == "business.order.lookup"
                else goal
                for goal in route.goals
            ),
        }
    )
    decision = _decision(request)
    if tamper_scope:
        decision = decision.model_copy(update={"auth_session_id": "another-session"})
    primary, legacy, sink, views, resolutions, selections = (
        _CountedPrimary(runtime),
        _ForbiddenLegacy(),
        _CaptureSink(),
        [],
        [],
        [],
    )
    resolver = GoalExecutionResolver(
        RoutePlanValidator(registry),
        clock=lambda: state.now,
        legacy_hybrid_enabled=False,
        knowledge_record_enabled=enabled,
    )

    def resolve(**kwargs):
        result = resolver.resolve(**kwargs)
        resolutions.append(result)
        return result

    def select(**kwargs):
        selections.append(kwargs)
        return decision

    def consume(view):
        if consumer_failure:
            raise RuntimeError("view transport unavailable")
        views.append(view)

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message=request["envelope"].query_input.raw_query),
                request_id_override=request["grant"].request_id,
                query_envelope=request["envelope"],
                route_plan_service=_RoutePlan(request),
                goal_execution_resolver=SimpleNamespace(resolve=resolve),
                authorized_resource_routing_service=None
                if missing == "selection"
                else SimpleNamespace(
                    select=select,
                    bind_answer_service=AuthorizedResourceRoutingService.bind_answer_service,
                ),
                answer_service=legacy,
                db_service=legacy,
                governed_database_required=True,
                governed_knowledge_record_primary=None if missing == "primary" else primary,
                observability_sink=sink,
                delivery_view_consumer=consume,
                emit_retrieval_progress=False,
            )
        ]

    events = asyncio.run(collect())
    return SimpleNamespace(
        events=events,
        primary=primary,
        legacy=legacy,
        sink=sink,
        views=views,
        resolutions=resolutions,
        selections=selections,
        sql=sql,
        retrieval=retrieval,
        completion=completion,
        audit=audit,
        request=request,
    )


def test_real_execution_resolution_enters_composite_once_with_sealed_knowledge_scope(monkeypatch):
    result = _chat(monkeypatch)
    assert [item.target for item in result.resolutions] == ["knowledge_record"]
    assert not [event for event in result.events if isinstance(event, ErrorEvent)]
    assert len(result.primary.calls) == len(result.sql.calls) == len(result.retrieval.calls) == 1
    assert result.legacy.calls == [] and len(result.selections) == 1
    call = result.primary.calls[0]
    assert call["knowledge_scope"] == result.request["knowledge_scope"]
    assert call["knowledge_scope"].grant is call["grant"]
    assert call["analysis_directive_decision"].directive_ref == call["analysis_directive"].to_ref()
    text = "".join(event.content for event in result.events if isinstance(event, AnswerDeltaEvent))
    assert RULE in text and ORDER in text
    assert result.views == [result.primary.result.view_model]
    citations = [event for event in result.events if isinstance(event, CitationsEvent)]
    assert len(citations) == 1
    assert {item.source_type for item in citations[0].items} == {"db_row", "chunk"}
    assert [item.citation_id for item in citations[0].items] == [
        item.citation_id for item in result.primary.result.citations
    ]
    assert len([event for event in result.events if isinstance(event, DoneEvent)]) == 1
    assert len(result.sink.queries) == 1 and not result.sink.queries[0].refused


@pytest.mark.parametrize("missing", ["primary", "selection"])
def test_missing_composite_dependency_never_dispatches_legacy(monkeypatch, missing):
    result = _chat(monkeypatch, missing=missing)
    assert (
        result.primary.calls
        == result.sql.calls
        == result.retrieval.calls
        == result.legacy.calls
        == []
    )
    assert [event.code for event in result.events if isinstance(event, ErrorEvent)] == [
        "governed_composite_runtime_missing",
    ]
    assert result.sink.queries[0].refused
    assert result.sink.queries[0].terminal_stage == "execution"
    assert result.sink.queries[0].disposition == "reject"
    assert not result.sink.queries[0].execution_invoked


def test_changed_selected_scope_is_typed_authorization_failure_before_either_backend(monkeypatch):
    result = _chat(monkeypatch, tamper_scope=True)
    assert (
        result.primary.calls
        == result.sql.calls
        == result.retrieval.calls
        == result.legacy.calls
        == []
    )
    assert [event.code for event in result.events if isinstance(event, ErrorEvent)] == [
        "resource_routing_scope_mismatch",
    ]
    assert result.sink.queries[0].refused and result.sink.queries[0].disposition == "reject"
    assert result.sink.queries[0].terminal_stage == "authorization"
    assert "RESOURCE_ROUTING_SCOPE_MISMATCH" in result.sink.queries[0].reason_codes
    assert not result.sink.queries[0].execution_invoked


def test_disabled_composite_rejects_old_plan_before_selector_or_primary(monkeypatch):
    result = _chat(monkeypatch, enabled=False)
    assert result.resolutions == result.selections == result.primary.calls == []
    assert result.sql.calls == result.retrieval.calls == result.legacy.calls == []
    assert len(result.sink.queries) == 1 and result.sink.queries[0].refused
    assert "COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE" in result.sink.queries[0].reason_codes
    assert not result.sink.queries[0].execution_invoked


def test_required_knowledge_failure_ends_chat_without_partial_rows_or_legacy_retry(monkeypatch):
    result = _chat(monkeypatch, failure="timeout")
    assert len(result.primary.calls) == len(result.sql.calls) == len(result.retrieval.calls) == 1
    assert result.legacy.calls == result.completion.requests == result.views == []
    assert not [
        event for event in result.events if isinstance(event, (AnswerDeltaEvent, CitationsEvent))
    ]
    assert len([event for event in result.events if isinstance(event, ErrorEvent)]) == 1
    assert len([event for event in result.events if isinstance(event, DoneEvent)]) == 1
    assert result.sink.queries[0].refused and result.sink.queries[0].disposition == "reject"
    assert result.sink.queries[0].terminal_stage == "execution"


def test_view_consumer_failure_does_not_emit_or_reexecute_either_source(monkeypatch):
    result = _chat(monkeypatch, consumer_failure=True)
    assert len(result.primary.calls) == len(result.sql.calls) == len(result.retrieval.calls) == 1
    assert result.legacy.calls == result.views == []
    assert not [
        event for event in result.events if isinstance(event, (AnswerDeltaEvent, CitationsEvent))
    ]
    assert result.sink.queries[0].refused and result.sink.queries[0].disposition == "reject"
    assert result.sink.queries[0].terminal_stage == "delivery"


@pytest.mark.parametrize(
    "stage,terminal,invoked",
    [
        ("backend_read", "authorization", False),
        ("delivery", "delivery", True),
    ],
)
def test_primary_revocation_audit_keeps_actual_stage_and_execution_state(
    monkeypatch,
    stage,
    terminal,
    invoked,
):
    result = _chat(monkeypatch, revoke=stage)
    assert len(result.primary.calls) == 1
    assert len(result.sql.calls) == int(invoked)
    assert result.legacy.calls == result.views == []
    assert not [
        event for event in result.events if isinstance(event, (AnswerDeltaEvent, CitationsEvent))
    ]
    assert [event.code for event in result.events if isinstance(event, ErrorEvent)] == [
        "knowledge_base_access_revoked",
    ]
    query = result.sink.queries[0]
    assert query.refused and query.disposition == "reject"
    assert query.terminal_stage == terminal
    assert query.execution_invoked is invoked
    assert query.retrieval_invoked is invoked
