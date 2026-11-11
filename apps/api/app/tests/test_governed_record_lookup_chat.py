"""Chat transport must consume the governed record result without a second query."""

import asyncio
from types import SimpleNamespace

import pytest

from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.conversation.chat_service import run_chat_stream
from app.application.orchestration.governed_record_lookup_primary import (
    GovernedRecordLookupPrimaryError,
)
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, CitationsEvent, DoneEvent, ErrorEvent
from app.tests.test_governed_record_lookup_primary import ORDER, QUERY, _request, _runtime
from app.tests.test_route_plan_cutover import _CaptureSink


class _ForbiddenLegacy:
    def __init__(self):
        self.calls = []

    def query(self, *args, **kwargs):
        self.calls.append("database")
        raise AssertionError("governed Chat must not use the legacy DB path")

    def answer(self, *args, **kwargs):
        self.calls.append("document")
        raise AssertionError("governed DB Chat must not retrieve documents")

    stream_answer = answer


class _RoutePlan:
    def __init__(self, request):
        self.request = request

    def plan(self, *, packet, **kwargs):
        # Routing is the adjacent fake. All subsequent DB/Evidence/Analysis/
        # Delivery stages are real in the success test.
        route = self.request["route_plan"]
        route = route.model_copy(
            update={
                "request_ref": route.request_ref.model_copy(
                    update={"context_packet_id": packet.context_packet_id}
                )
            }
        )
        sidecar = AnalysisDirectiveService().build(route)
        return RoutePlanningResult(
            status="planned",
            plan=route,
            grant=self.request["grant"],
            analysis_directive=sidecar.directive,
            analysis_directive_decision=sidecar.decision,
            reason_codes=(),
        )


class _ExecutionBinding:
    def __init__(self, route="db"):
        self.route = route

    def resolve(self, *, plan, grant, envelope):
        assert plan.scope.authorized_scope_grant_ref == grant.to_ref()
        assert grant.actor_id == envelope.actor_context.actor_id
        return SimpleNamespace(
            route=self.route,
            role=grant.role,
            reason_codes=("GOAL_EXECUTION_BOUND",),
            period_start=None,
            period_end=None,
        )


class _CountedPrimary:
    def __init__(self, runtime=None, error=None):
        self.runtime = runtime
        self.error = error
        self.calls = []
        self.result = None

    async def run(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        self.result = await self.runtime.run(**kwargs)
        return self.result


@pytest.fixture(autouse=True)
def _isolated_chat_flags(monkeypatch):
    monkeypatch.setattr(
        "app.application.conversation.chat_service._shared_context_tool_enabled", lambda: True
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._sales_logistics_primary_interlock_required",
        lambda _: False,
    )


def _chat(primary, *, required=True, route="db", consumer=None):
    request = _request()
    legacy = _ForbiddenLegacy()
    sink = _CaptureSink()

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message=QUERY),
                answer_service=legacy,
                db_service=legacy,
                governed_record_lookup_primary=primary,
                governed_database_required=required,
                query_envelope=request["envelope"],
                request_id_override="request-1",
                route_plan_service=_RoutePlan(request),
                goal_execution_resolver=_ExecutionBinding(route),
                delivery_view_consumer=consumer,
                observability_sink=sink,
                emit_retrieval_progress=False,
            )
        ]

    return asyncio.run(collect()), legacy, sink


@pytest.mark.parametrize("structured_consumer", [True, False])
def test_db_chat_executes_once_and_projects_verified_view_with_citation_identity(
    structured_consumer,
):
    runtime, executor, _, factory = _runtime([[ORDER, 12, "已完成"], [ORDER, 3, "待发货"]])
    primary = _CountedPrimary(runtime)
    views = []
    events, legacy, _ = _chat(primary, consumer=views.append if structured_consumer else None)

    assert not [event for event in events if isinstance(event, ErrorEvent)]
    assert len(primary.calls) == len(executor.calls) == factory.binds == 1
    assert legacy.calls == []
    assert views == ([primary.result.view_model] if structured_consumer else [])
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    assert answer == primary.result.compatibility_text
    assert ORDER in answer and "已完成" in answer and "待发货" in answer
    citation_events = [event for event in events if isinstance(event, CitationsEvent)]
    assert len(citation_events) == 1
    assert [item.citation_id for item in citation_events[0].items] == [
        item.citation_id for item in primary.result.citations
    ]
    assert {item.source_type for item in citation_events[0].items} == {"db_row"}
    assert len([event for event in events if isinstance(event, DoneEvent)]) == 1


def test_required_db_primary_missing_cannot_reach_legacy_sql():
    events, legacy, sink = _chat(None)
    assert legacy.calls == []
    assert [event.code for event in events if isinstance(event, ErrorEvent)] == [
        "governed_record_lookup_runtime_missing"
    ]
    assert not [event for event in events if isinstance(event, AnswerDeltaEvent)]
    assert sink.queries[-1].refused
    assert "GOVERNED_RECORD_LOOKUP_RUNTIME_MISSING" in sink.queries[-1].reason_codes


@pytest.mark.parametrize("required", [True, False])
def test_configured_db_primary_failure_cannot_retry_old_sql_or_document_sources(required):
    primary = _CountedPrimary(
        error=GovernedRecordLookupPrimaryError(
            "GOVERNED_RECORD_ANALYSIS_NOT_DELIVERABLE", reason_codes=("TEST_VERIFIER_REJECTED",)
        )
    )
    events, legacy, sink = _chat(primary, required=required)
    assert len(primary.calls) == 1
    assert legacy.calls == []
    assert not [event for event in events if isinstance(event, (AnswerDeltaEvent, CitationsEvent))]
    assert [event.code for event in events if isinstance(event, ErrorEvent)] == [
        "governed_record_analysis_not_deliverable"
    ]
    assert "TEST_VERIFIER_REJECTED" in sink.queries[-1].reason_codes


def test_enterprise_required_rejects_legacy_hybrid_before_either_source_executes():
    primary = _CountedPrimary(error=AssertionError("single-record primary cannot accept hybrid"))
    events, legacy, _ = _chat(primary, route="hybrid")
    assert primary.calls == []
    assert legacy.calls == []
    assert [event.code for event in events if isinstance(event, ErrorEvent)] == [
        "governed_record_lookup_composite_unavailable"
    ]


def test_delivery_consumer_failure_cannot_emit_compatible_rows_or_retry_sql():
    runtime, executor, _, _ = _runtime([[ORDER, 12, "已完成"]])
    primary = _CountedPrimary(runtime)

    def reject_view(_):
        raise RuntimeError("delivery consumer unavailable")

    events, legacy, _ = _chat(primary, consumer=reject_view)
    assert len(primary.calls) == len(executor.calls) == 1
    assert legacy.calls == []
    assert any(isinstance(event, ErrorEvent) for event in events)
    assert not [event for event in events if isinstance(event, (AnswerDeltaEvent, CitationsEvent))]
