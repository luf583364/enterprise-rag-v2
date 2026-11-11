"""All unsupported requirements remain source-backed, nonexecuting terminal entries."""

import json

import pytest

from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.query_routing.multi_goal_route_plan_validator import (
    validate_unmapped_rejection,
)
from app.domain.agent_run.understanding import parse_understanding_candidate_v2
from app.domain.query_routing.route_plan import RoutePlan, RoutePlanV3
from app.schemas.chat import ChatRequest
from app.schemas.events import CitationsEvent, DoneEvent, RouteEvent
from app.tests.test_multi_goal_route_entry_v1 import _runtime
from app.tests.test_multi_goal_scope_issuance import _query_context
from app.tests.test_route_plan_cutover import (
    _CaptureSink,
    _ForbiddenTool,
    _answer_text,
    _collect,
    _enable_shared_context,
)


def _forbidden(*_args, **_kwargs):
    raise AssertionError("unsupported routing must not issue scope or call a tool")


class _ForbiddenRuntime:
    execute_goal_handoff = _forbidden
    adapt = _forbidden


def _case(tmp_path, monkeypatch, *, count=2, enabled=True):
    candidate, envelope, packet = _query_context(
        tuple(
            (f"执行尚未批准的第{ordinal}项需求", f"unapproved.purpose_{ordinal}")
            for ordinal in range(1, count + 1)
        )
    )
    # Real semantic parser preserves dependencies before unknown purposes are retained.
    payload = candidate.model_dump(mode="json")
    if count > 1:
        payload["goal_candidates"][-1]["depends_on_candidate_ids"] = ["g1"]
    candidate = parse_understanding_candidate_v2(
        json.dumps(payload), effective_query=packet.effective_query
    )
    _, service, model, store, _, _ = _runtime(tmp_path, enabled=enabled)
    model.response = candidate.model_dump(mode="json")
    service._document_available = _forbidden
    service._knowledge_snapshot_service = _ForbiddenRuntime()
    for name in (
        "authorize_goal_instances",
        "authorize_goal_document_subjects_v2",
        "authorize_goal_document_clarification_v2",
        "authorize_goal_document_instances",
    ):
        monkeypatch.setattr(AuthorizedScopeService, name, _forbidden)
    return service, model, store, envelope, packet


@pytest.mark.parametrize("count", [1, 2, 8])
def test_native_grant_free_rejection_retains_all_requirements_and_serializes(
    tmp_path, monkeypatch, count
):
    service, model, store, envelope, packet = _case(tmp_path, monkeypatch, count=count)
    planned = service.plan(packet=packet, envelope=envelope)
    assert planned.status == "planned", planned.reason_codes
    assert type(planned.plan) is RoutePlanV3
    assert planned.grant is None and planned.multi_goal_handoff is None
    assert planned.plan.disposition == "reject" and not planned.plan.goals
    assert planned.plan.scope.scope_outcome == "denied"
    assert planned.plan.scope.authorized_scope_grant_ref is None
    entries = planned.plan.unmapped_requirements
    assert tuple(item.ordinal for item in entries) == tuple(range(1, count + 1))
    assert tuple(item.requirement_id for item in entries) == tuple(
        f"g{i}" for i in range(1, count + 1)
    )
    assert all(item.safe_reason_code == "UNREGISTERED_GOAL" for item in entries)
    if count > 1:
        assert entries[-1].blocked_by_requirement_ids == ("g1",)
    assert (
        validate_unmapped_rejection(planned.plan, packet=packet, envelope=envelope) == planned.plan
    )
    dumped = planned.model_dump(mode="json")
    assert dumped["plan"]["schema_version"] == "route-plan.v3"
    assert len(dumped["plan"]["unmapped_requirements"]) == count
    assert type(type(planned).model_validate(dumped).plan) is RoutePlanV3
    assert len(model.calls) == 1
    assert (
        store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=service._clock(),
        )
        is None
    )


@pytest.mark.parametrize("count", [2, 8])
def test_all_unmapped_chat_preserves_each_ordinal_without_facts_or_tools(
    tmp_path, monkeypatch, count
):
    _enable_shared_context(monkeypatch)
    service, model, _, envelope, _ = _case(tmp_path, monkeypatch, count=count)
    sink = _CaptureSink()
    events = _collect(
        ChatRequest(message=envelope.query_input.raw_query),
        query_envelope=envelope,
        route_plan_service=service,
        goal_orchestration_runtime=_ForbiddenRuntime(),
        legacy_execution_intent_adapter=_ForbiddenRuntime(),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        observability_sink=sink,
    )
    answer = _answer_text(events)
    assert all(answer.count(f"{ordinal}. ") == 1 for ordinal in range(1, count + 1))
    assert answer.count("该需求的能力尚未就绪") == count
    assert envelope.query_input.raw_query not in answer
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))
    route = next(event for event in events if isinstance(event, RouteEvent))
    assert "NO_EXECUTABLE_GOAL" in route.reason
    assert isinstance(events[-1], DoneEvent) and len(model.calls) == 1
    assert len(sink.queries) == 1
    assert sink.queries[0].standalone_query == "" and sink.queries[0].answer_preview == ""
    assert not sink.queries[0].execution_invoked and not sink.queries[0].retrieval_invoked


def test_disabled_entry_keeps_legacy_nonexecuting_rejection(tmp_path, monkeypatch):
    service, model, _, envelope, packet = _case(tmp_path, monkeypatch, enabled=False)
    planned = service.plan(packet=packet, envelope=envelope)
    assert type(planned.plan) is RoutePlan
    assert planned.plan.disposition == "reject"
    assert planned.grant is None and planned.multi_goal_handoff is None
    assert "MULTI_GOAL_ROUTE_PLAN_UNAVAILABLE" in planned.reason_codes
    assert len(model.calls) == 1


@pytest.mark.parametrize("tamper", ["envelope", "span", "dependency"])
def test_unmapped_rejection_source_tamper_cannot_enter_chat(tmp_path, monkeypatch, tamper):
    _enable_shared_context(monkeypatch)
    service, _, _, envelope, _ = _case(tmp_path, monkeypatch)

    class AlteredRouteService:
        def plan(self, **kwargs):
            planned = service.plan(**kwargs)
            payload = planned.plan.model_dump(mode="json")
            if tamper == "envelope":
                payload["request_ref"]["query_envelope_hash"] = "0" * 64
            elif tamper == "span":
                payload["unmapped_requirements"][0]["requirement_span_ref"]["text_sha256"] = (
                    "0" * 64
                )
            else:
                payload["unmapped_requirements"][1]["blocked_by_requirement_ids"] = ["not-original"]
            return planned.model_copy(update={"plan": RoutePlanV3.model_validate(payload)})

    events = _collect(
        ChatRequest(message=envelope.query_input.raw_query),
        query_envelope=envelope,
        route_plan_service=AlteredRouteService(),
        goal_orchestration_runtime=_ForbiddenRuntime(),
        legacy_execution_intent_adapter=_ForbiddenRuntime(),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
    )
    assert "该需求的能力尚未就绪" not in _answer_text(events)
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))
    assert "UNMAPPED_REJECTION_SOURCE_MISMATCH" in next(
        event.reason for event in events if isinstance(event, RouteEvent)
    )
    assert isinstance(events[-1], DoneEvent)
