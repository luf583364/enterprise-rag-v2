"""Free model text must pass the existing governed completion path."""

from functools import partial
from types import SimpleNamespace

import pytest

from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
from app.application.conversation.chat_service import run_chat_stream
from app.application.conversation.legacy_execution_intent_adapter import (
    LegacyExecutionIntentAdapter,
)
from app.domain.context.query_plan import QueryPlan
from app.schemas.chat import ChatTurn
from app.schemas.events import AnswerDeltaEvent, DoneEvent, RouteEvent
from app.tests.test_bounded_chat_agent import Adapter, request, setup
from app.tests.test_direct_answer_no_tools_v1 import (
    _CountingGenerator,
    _FixedRoutePlanService,
    _ForbiddenAnswerService,
    _ForbiddenBusinessService,
    _ForbiddenDbService,
    _ForbiddenDocumentRuntime,
    _ForbiddenResourceRouting,
    _direct_answer_plan,
    _enable_direct_context,
)
from app.tests.test_route_plan_fixtures import NOW, _env, _validator


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def collect(tmp_path, req, candidate, legacy, **kwargs):
    store, run_id = setup(tmp_path, req)
    adapter = Adapter([(None, {"content": candidate})])
    agent = BoundedChatAgent(
        store=store,
        run_id=run_id,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda ref: None,
    )
    events = [
        event
        async for event in agent.stream(
            req,
            runtime=SimpleNamespace(resolve=lambda *args: adapter),
            sources=None,
            legacy=legacy,
            request_id_override="request-1",
            **kwargs,
        )
    ]
    return store.read(run_id), adapter.inputs, events


@pytest.mark.anyio
@pytest.mark.parametrize(
    "query",
    [
        "查询订单 RD202501010001 的实际发货状态，请给依据。",
        "RD202501010001 是否已发货？",
        "请核实公司这张订单 RD202501010001 的交付进展。",
    ],
)
async def test_ungrounded_order_candidate_is_replaced_by_governed_result(tmp_path, query):
    req = request().model_copy(update={"message": query})
    calls = []
    candidate = "订单 RD202501010001 已于 2025 年 1 月 6 日发货。"

    async def governed(received, **kwargs):
        calls.append(received)
        yield RouteEvent(route="db", reason="GOVERNED_ORDER_LOOKUP")
        yield AnswerDeltaEvent(content="当前受管来源无法确认发货状态。")
        yield DoneEvent(request_id=kwargs["request_id_override"], latency_ms=1)

    state, inputs, events = await collect(tmp_path, req, candidate, governed)
    answer = "".join(event.content for event in events if event.type == "answer_delta")
    assert candidate not in answer
    assert answer == "当前受管来源无法确认发货状态。"
    assert calls == [req] and calls[0] is req
    assert len(inputs) == 1 and state["tool_calls"] == []
    assert state["delegation"] == "runtime"
    assert sum(event.type == "done" for event in events) == 1


@pytest.mark.anyio
@pytest.mark.parametrize(
    "query",
    [
        "你好",
        "解释一下同比和环比的区别。",
        "把这段我提供的文字概括成一点：先列任务，再按优先级处理。",
    ],
)
async def test_plain_request_uses_real_zero_tool_runtime_without_data_permissions(
    tmp_path,
    monkeypatch,
    query,
):
    _enable_direct_context(monkeypatch)
    generator = _CountingGenerator()
    envelope = _env("request-1")
    runtime = partial(
        run_chat_stream,
        query_envelope=envelope,
        route_plan_service=_FixedRoutePlanService(_direct_answer_plan(query)),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(),
            clock=lambda: NOW,
        ),
        generator=generator,
        answer_service=_ForbiddenAnswerService(),
        db_service=_ForbiddenDbService(),
        business_service=_ForbiddenBusinessService(),
        authorized_resource_routing_service=_ForbiddenResourceRouting(),
        document_rag_primary_runtime=_ForbiddenDocumentRuntime(),
    )
    req = request().model_copy(update={"message": query})
    candidate = "尚未通过受管路由的候选。"
    state, _, events = await collect(
        tmp_path,
        req,
        candidate,
        runtime,
        query_envelope=envelope,
    )
    assert not any(event.type == "error" for event in events)
    route = next(event for event in events if event.type == "route")
    assert "DIRECT_ANSWER_NO_TOOLS" in route.reason
    assert route.flags["retrieval_skipped"] is True
    assert generator.calls == 1 and generator.evidence_sizes == [0]
    assert "基础 flowchart、graph、sequenceDiagram" in generator.prompts[0]
    assert "$$...$$" in generator.prompts[0]
    assert "submit_attachment_analysis" not in generator.prompts[0]
    assert candidate not in "".join(
        event.content for event in events if event.type == "answer_delta"
    )
    assert state["tool_calls"] == [] and state["rules"] == {}


@pytest.mark.anyio
async def test_free_candidate_handoff_preserves_history_context_and_runtime_kwargs(tmp_path):
    query = "那它现在完成了吗？"
    req = request().model_copy(
        update={
            "message": query,
            "history": [
                ChatTurn(role="user", content="核实订单 RD202501010001 的发货状态。"),
                ChatTurn(role="assistant", content="现有记录尚未确认发货。"),
            ],
        }
    )
    plan = QueryPlan(
        raw_query=query,
        action="rewrite",
        relation_type="recent_context_followup",
        effective_query="订单 RD202501010001 现在是否完成发货？",
        history_scope="recent",
    )
    envelope = _env("request-1")
    seen = []

    async def bound_runtime(received, *, query_envelope, query_plan_override, **kwargs):
        seen.append((received, query_envelope, query_plan_override, kwargs))
        yield AnswerDeltaEvent(content="仍需当前受管记录确认。")
        yield DoneEvent(request_id=kwargs["request_id_override"], latency_ms=1)

    runtime = partial(bound_runtime, query_envelope=envelope)
    state, inputs, events = await collect(
        tmp_path,
        req,
        "它已经完成。",
        runtime,
        query_envelope=envelope,
        query_plan_override=plan,
        root_span_id="span-original",
    )
    assert len(seen) == 1
    received, actual_envelope, actual_plan, kwargs = seen[0]
    assert received is req and received.history == req.history
    assert actual_envelope is envelope and actual_plan is plan
    assert kwargs["root_span_id"] == "span-original"
    assert kwargs["request_id_override"] == "request-1"
    assert any(
        "RD202501010001" in (message.get("content") or "") for message in inputs[0]["messages"]
    )
    assert not any(event.type == "error" for event in events)
    assert state["delegation"] == "runtime"


@pytest.mark.anyio
async def test_governed_permission_refusal_does_not_become_candidate_success(tmp_path):
    req = request().model_copy(update={"message": "核实订单 RD202501010001 的发货情况。"})

    async def denied(received, **kwargs):
        yield RouteEvent(
            route="db", reason="SCOPE_NOT_AVAILABLE", flags={"route_plan_disposition": "reject"}
        )
        yield AnswerDeltaEvent(content="当前账号没有该数据源的查询权限。")
        yield DoneEvent(request_id=kwargs["request_id_override"], latency_ms=1)

    state, _, events = await collect(tmp_path, req, "已发货。", denied)
    assert "".join(event.content for event in events if event.type == "answer_delta") == (
        "当前账号没有该数据源的查询权限。"
    )
    assert state["execution_progress"]["status"] == "failed"
    assert not any(
        event.progress.status == "completed" for event in events if event.type == "task_progress"
    )
    assert state["operations"] == {} and state["files"] == []


@pytest.mark.anyio
async def test_governed_runtime_failure_cannot_release_unverified_candidate(tmp_path):
    req = request().model_copy(update={"message": "查询订单 RD202501010001 的当前状态。"})

    async def unavailable(*args, **kwargs):
        raise RuntimeError("synthetic governed runtime unavailable")
        yield

    state, _, events = await collect(tmp_path, req, "已发货。", unavailable)
    assert not any(event.type == "answer_delta" for event in events)
    assert any(event.type == "error" for event in events)
    assert state["execution_progress"]["status"] == "failed"
