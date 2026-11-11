"""Cross-boundary regressions for the 2026-09-05 system security audit."""

import asyncio
import threading
import time
from types import SimpleNamespace

import pytest
import anyio

from app.application.orchestration.answer_service import AnswerStream
from app.application.execution.authorized_resource_routing_service import (
    AuthorizedResourceRoutingError,
)
from app.application.conversation.chat_service import (
    _answer_events_from_chunks,
    _generate_reply,
    _merge_document_evidence,
    _run_db_answer,
    _run_doc_answer,
    _run_hybrid_answer,
    run_chat_stream,
)
from app.application.conversation.legacy_execution_intent_adapter import (
    LegacyExecutionIntentAdapter,
)
from app.domain.context.resolver import resolve_context
from app.domain.db.models import DbResultDTO
from app.domain.query.classifier import classify_query
from app.domain.retrieval.evidence import EvidencePack
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, DoneEvent, RouteEvent, WarningEvent
from app.tests.test_route_plan_cutover import (
    _ExplodingAdapter,
    _enable_shared_context,
    _planned_proceed,
)
from app.tests.test_route_plan_fixtures import NOW, _env, _validator


@pytest.mark.parametrize(
    "path",
    [
        "retrieval",
        "document_primary",
        "db",
        "hybrid_retrieval",
        "hybrid_db",
        "answer_chunks",
        "chat_stream_creation",
        "chat_stream_iteration",
        "resource_selection",
    ],
)
def test_blocking_chat_calls_never_run_on_event_loop(path, monkeypatch):
    event_thread = threading.get_ident()
    worker_threads = []

    def slow_call():
        worker_threads.append(threading.get_ident())
        time.sleep(0.025)

    query = "采购制度有哪些要求"
    request = ChatRequest(message=query, kb_id="kb-1")
    resolution = resolve_context(query, [])

    def retrieve(*_args, **_kwargs):
        if path in {"retrieval", "hybrid_retrieval"}:
            slow_call()
        return AnswerStream(
            evidence=EvidencePack(query=query), chunks=iter(["no evidence"]), refused=True
        )

    def primary(*_args):
        if path == "document_primary":
            slow_call()
        return SimpleNamespace(compatibility_text="governed answer", citations=())

    def db_query(*_args, **_kwargs):
        if path in {"db", "hybrid_db"}:
            slow_call()
        return DbResultDTO(warnings=["no_db_slots"])

    def slow_chunks():
        slow_call()
        yield "synthetic chunk"

    def stream_generate(*_args):
        if path == "chat_stream_creation":
            slow_call()
            return iter(["synthetic answer"])
        return slow_chunks()

    def select(**_kwargs):
        slow_call()
        raise AuthorizedResourceRoutingError("KNOWLEDGE_BASE_SEMANTIC_SELECTION_UNAVAILABLE")

    monkeypatch.setattr(
        "app.application.conversation.chat_service._shared_context_tool_enabled", lambda: True
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )

    async def collect():
        if path in {"retrieval", "document_primary"}:
            stream = _run_doc_answer(
                resolution,
                request,
                answer_service=SimpleNamespace(stream_answer=retrieve),
                query_class=classify_query(query),
                document_primary_consumer=primary,
            )
        elif path == "db":
            stream = _run_db_answer(query, db_service=SimpleNamespace(query=db_query))
        elif path.startswith("hybrid_"):
            stream = _run_hybrid_answer(
                resolution,
                request,
                answer_service=SimpleNamespace(stream_answer=retrieve),
                db_service=SimpleNamespace(query=db_query),
                query_class=classify_query(query),
            )
        elif path == "answer_chunks":
            stream = _answer_events_from_chunks(slow_chunks())
        elif path.startswith("chat_stream_"):
            stream = _generate_reply(
                resolution, generator=SimpleNamespace(stream_generate=stream_generate)
            )
        else:
            stream = run_chat_stream(
                request,
                query_envelope=_env("request-1"),
                route_plan_service=SimpleNamespace(plan=lambda **_kwargs: _planned_proceed()),
                legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
                    _validator(), clock=lambda: NOW
                ),
                authorized_resource_routing_service=SimpleNamespace(select=select),
            )
        return [event async for event in stream]

    asyncio.run(collect())
    assert worker_threads, f"The {path} fixture must actually exercise its slow seam"
    assert event_thread not in worker_threads, f"{path} blocks the async worker"


@pytest.mark.parametrize(
    ("code", "expected_text"),
    [
        ("KNOWLEDGE_BASE_SEMANTIC_SELECTION_UNAVAILABLE", "选库服务暂时不可用"),
        ("MODEL_RESOURCE_SELECTION_UNAVAILABLE", "选库服务暂时不可用"),
        ("RESOURCE_ROUTING_SEMANTIC_UNAVAILABLE", "选库服务暂时不可用"),
        ("RESOURCE_ROUTING_NO_CANDIDATE", "没有可用的知识库"),
        ("REQUESTED_RESOURCE_OUTSIDE_AUTHORIZED_SCOPE", "不在当前授权范围内"),
        ("RESOURCE_ROUTING_GRANT_EXPIRED", "授权状态已变化或过期"),
        ("RESOURCE_ROUTING_INDEX_VERSION_UNAVAILABLE", "知识库版本暂时不可用"),
        ("RESOURCE_ROUTING_REQUEST_BINDING_MISMATCH", "安全校验未通过"),
        ("RESOURCE_ROUTING_AUTHORIZATION_UNAVAILABLE", "授权校验服务暂时不可用"),
    ],
)
def test_resource_routing_failure_explains_cause_without_retrieval(
    code, expected_text, monkeypatch
):
    monkeypatch.setattr(
        "app.application.conversation.chat_service._shared_context_tool_enabled", lambda: True
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )

    def unavailable(**_kwargs):
        raise AuthorizedResourceRoutingError(code)

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="采购制度有哪些要求", kb_id="kb-1"),
                query_envelope=_env("request-1"),
                route_plan_service=SimpleNamespace(plan=lambda **_kwargs: _planned_proceed()),
                legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
                    _validator(), clock=lambda: NOW
                ),
                authorized_resource_routing_service=SimpleNamespace(select=unavailable),
                answer_service=SimpleNamespace(),  # no retrieval method: must fail closed first
            )
        ]

    events = asyncio.run(collect())
    route = next(event for event in events if isinstance(event, RouteEvent))
    assert route.reason == code
    assert route.flags["route_plan_disposition"] == "reject"
    assert route.flags["retrieval_skipped"] is True
    text = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    assert expected_text in text
    assert isinstance(events[-1], DoneEvent)


def test_document_evidence_merge_preserves_partial_without_double_counting_failed_kb():
    packs = [
        EvidencePack(
            query="synthetic",
            searched_resource_ids=["kb-a", "kb-b"],
            failed_resource_ids=["kb-b"],
            partial_result=True,
            unavailable_source_count=1,
        )
        for _ in range(2)
    ]
    merged = _merge_document_evidence("synthetic", packs)
    assert merged.failed_resource_ids == ["kb-b"]
    assert merged.partial_result is True
    assert merged.unavailable_source_count == 1


def test_document_evidence_merge_preserves_count_only_failure_metadata():
    merged = _merge_document_evidence(
        "synthetic",
        [
            EvidencePack(query="a", partial_result=True, unavailable_source_count=1),
            EvidencePack(query="b"),
        ],
    )
    assert merged.partial_result is True
    assert merged.unavailable_source_count == 1


def test_stream_iterator_is_closed_after_consumer_stops():
    closed = []

    def chunks():
        try:
            yield "first"
            yield "must not be consumed"
        finally:
            closed.append(True)

    async def consume():
        source = chunks()
        stream = _answer_events_from_chunks(source)
        assert (await anext(stream)).content == "first"
        await stream.aclose()
        assert closed == [True]  # must close explicitly, not only during GC

    asyncio.run(consume())
    assert closed == [True]


@pytest.mark.parametrize("path", ["db", "chunks", "retrieval", "primary", "plain_generate"])
def test_cancelled_sync_work_never_delivers_or_starts_next_step(path):
    started = threading.Event()
    release = threading.Event()
    emitted = []
    primary_calls = []
    delivered = []

    def blocking():
        started.set()
        assert release.wait(2), "test must release the bounded worker"

    def db_query(*_args, **_kwargs):
        blocking()
        return DbResultDTO(warnings=["no_db_slots"])

    def chunks():
        blocking()
        yield "must not be delivered after cancellation"

    def retrieval(*_args, **_kwargs):
        if path == "retrieval":
            blocking()
        return AnswerStream(evidence=EvidencePack(query="synthetic"), chunks=iter(()))

    def primary(*args):
        primary_calls.append(args)
        blocking()
        return SimpleNamespace(view_model=SimpleNamespace(status="ready"))

    def generate(*_args):
        blocking()
        return "must not be delivered after cancellation"

    async def consume():
        if path == "db":
            stream = _run_db_answer("synthetic", db_service=SimpleNamespace(query=db_query))
        elif path == "chunks":
            stream = _answer_events_from_chunks(chunks())
        elif path == "plain_generate":
            stream = _generate_reply(
                resolve_context("你好", []), generator=SimpleNamespace(generate=generate)
            )
        else:
            stream = _run_doc_answer(
                resolve_context("synthetic", []),
                ChatRequest(message="synthetic"),
                answer_service=SimpleNamespace(stream_answer=retrieval),
                query_class=classify_query("synthetic"),
                document_primary_consumer=primary,
                delivery_view_consumer=delivered.append,
            )
        async for event in stream:
            emitted.append(event)

    async def consume_until_cancelled():
        await consume()
        pytest.fail("stream completed before the bounded worker was cancelled")

    async def scenario():
        async with anyio.create_task_group() as group:
            group.start_soon(consume_until_cancelled)
            try:
                assert await anyio.to_thread.run_sync(started.wait, 2, abandon_on_cancel=True), (
                    "worker did not start within two seconds"
                )
                group.cancel_scope.cancel()
            finally:
                release.set()

    anyio.run(scenario)
    assert emitted == []
    assert len(primary_calls) == (1 if path == "primary" else 0)
    assert delivered == []


@pytest.mark.parametrize("status", ["ready", "partial"])
def test_document_partial_view_is_visible_on_sse(status):
    query = "synthetic"

    async def scenario():
        return [
            event
            async for event in _run_doc_answer(
                resolve_context(query, []),
                ChatRequest(message=query),
                answer_service=SimpleNamespace(
                    stream_answer=lambda *_args, **_kwargs: AnswerStream(
                        evidence=EvidencePack(query=query),
                        chunks=iter(()),
                    )
                ),
                query_class=classify_query(query),
                document_primary_consumer=lambda *_args: SimpleNamespace(
                    view_model=SimpleNamespace(status=status),
                    compatibility_text="verified text",
                    citations=(),
                ),
            )
        ]

    events = asyncio.run(scenario())
    warnings = [event for event in events if isinstance(event, WarningEvent)]
    assert len(warnings) == (1 if status == "partial" else 0)
    if warnings:
        assert warnings[0].code == "document_answer_partial"
        assert events.index(warnings[0]) < next(
            index for index, event in enumerate(events) if isinstance(event, AnswerDeltaEvent)
        )


@pytest.mark.parametrize("status", ["ready", "partial"])
@pytest.mark.parametrize(
    "goal_type",
    [
        "knowledge.attachment_full_text_analysis",
        "knowledge.attachment_targeted_question",
    ],
)
def test_attachment_partial_view_is_visible_on_sse(status, goal_type, monkeypatch):
    _enable_shared_context(monkeypatch)
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                chat_attachment_full_text_analysis_v1=True,
                sales_logistics_analytics_v1=False,
            )
        ),
    )
    base = _planned_proceed()
    goal = base.plan.goals[0].model_copy(update={"goal_type": goal_type})
    planned = base.model_copy(update={"plan": base.plan.model_copy(update={"goals": (goal,)})})
    delivered = []

    async def dispatch(**kwargs):
        assert kwargs["route_plan"] == planned.plan
        return SimpleNamespace(
            view_model=SimpleNamespace(status=status),
            compatibility_text="verified attachment text",
        )

    async def scenario():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="分析已上传附件", kb_id="kb-1"),
                query_envelope=_env("request-1"),
                route_plan_service=SimpleNamespace(plan=lambda **_kwargs: planned),
                legacy_execution_intent_adapter=_ExplodingAdapter(),
                attachment_primary_dispatcher=SimpleNamespace(dispatch=dispatch),
                delivery_view_consumer=delivered.append,
            )
        ]

    events = asyncio.run(scenario())
    assert len(delivered) == 1
    warnings = [event for event in events if isinstance(event, WarningEvent)]
    assert len(warnings) == (1 if status == "partial" else 0)
    if warnings:
        assert warnings[0].code == "attachment_analysis_partial"
        assert events.index(warnings[0]) < next(
            index for index, event in enumerate(events) if isinstance(event, AnswerDeltaEvent)
        )
    assert isinstance(events[-1], DoneEvent)


@pytest.mark.parametrize("path", ["greeting", "chat", "hybrid"])
def test_closing_outer_chat_stream_immediately_closes_provider(path):
    closed = []

    def chunks():
        try:
            yield "synthetic first chunk"
            yield "must not be consumed"
        finally:
            closed.append(True)

    source = chunks()
    generator = SimpleNamespace(stream_generate=lambda *_args: source)

    async def scenario():
        if path == "greeting":
            stream = _generate_reply(resolve_context("你好", []), generator=generator)
        elif path == "chat":
            stream = run_chat_stream(ChatRequest(message="你好"), generator=generator)
        else:
            stream = _run_hybrid_answer(
                resolve_context("synthetic", []),
                ChatRequest(message="synthetic"),
                answer_service=SimpleNamespace(
                    stream_answer=lambda *_args, **_kwargs: AnswerStream(
                        evidence=EvidencePack(query="synthetic"),
                        chunks=source,
                        refused=True,
                    )
                ),
                db_service=SimpleNamespace(query=lambda *_args, **_kwargs: DbResultDTO()),
                query_class=classify_query("synthetic"),
            )
        async for event in stream:
            if (
                event == "synthetic first chunk"
                or getattr(event, "content", None) == "synthetic first chunk"
            ):
                break
        await stream.aclose()
        assert closed == [True]

    asyncio.run(scenario())
