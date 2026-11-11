import asyncio
from types import SimpleNamespace

from app.application.orchestration.answer_service import AnswerResult
from app.application.conversation.chat_service import run_chat_stream
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.schemas.chat import ChatRequest, ChatTurn
from app.schemas.events import CitationsEvent, DoneEvent, StartEvent


class _Rewriter:
    def rewrite(self, _query: str, _history: list[ChatTurn]) -> str:
        return "日本东丽的在建产能有多少"


class _AnswerService:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def answer(self, query: str, kb_id: str, *, company: str | None = None) -> AnswerResult:
        del company
        self.queries.append(query)
        return AnswerResult(
            answer="固定回答",
            evidence=EvidencePack(
                query=query,
                items=[
                    EvidenceItem(
                        text="固定证据",
                        score=0.9,
                        source_type="chunk",
                        kb_id=kb_id,
                        file_id="f1",
                    )
                ],
                vector_hits=1,
            ),
        )


def test_shared_context_keeps_rag_memory_log_and_event_contract(monkeypatch, tmp_path) -> None:
    from app.application.conversation import chat_service
    from app.api.citations import citation_items_from_evidence
    from app.application.conversation.legacy_execution_intent_adapter import (
        LegacyExecutionIntentAdapter,
    )
    from app.domain.context import tool as context_tool
    from app.tests.test_route_plan_cutover import _planned_proceed
    from app.tests.test_route_plan_fixtures import NOW, _env, _validator

    original_selector = context_tool.select_working_memory
    selector_calls = 0

    def spy_selector(*args, **kwargs):
        nonlocal selector_calls
        selector_calls += 1
        return original_selector(*args, **kwargs)

    monkeypatch.setattr(context_tool, "select_working_memory", spy_selector)
    monkeypatch.setattr(
        chat_service,
        "get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                shared_context_tool=True,
                conversation_memory_actions=True,
                sales_logistics_analytics_v1=False,
            )
        ),
    )
    service = _AnswerService()
    sink = JsonlSink(tmp_path)

    class _Primary:
        def run(self, observation, **_kwargs):
            return SimpleNamespace(
                view_model=SimpleNamespace(status="ready"),
                compatibility_text="固定回答",
                citations=tuple(citation_items_from_evidence(observation.result.items)),
            )

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="在建产能有多少",
                    kb_id="kb1",
                    history=[
                        ChatTurn(role="user", content="日本东丽主要生产哪些产品"),
                        ChatTurn(role="assistant", content="日本东丽生产 T300。"),
                    ],
                ),
                query_rewriter=_Rewriter(),
                answer_service=service,
                observability_sink=sink,
                emit_retrieval_progress=False,
                query_envelope=_env("request-1"),
                route_plan_service=SimpleNamespace(plan=lambda **_kwargs: _planned_proceed()),
                legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
                    _validator(),
                    clock=lambda: NOW,
                ),
                document_rag_primary_runtime=_Primary(),
            )
        ]

    events = asyncio.run(collect())

    assert selector_calls == 1
    assert service.queries == ["日本东丽的在建产能有多少"]
    assert [event.type for event in events] == [
        "start",
        "context",
        "route",
        "retrieval",
        "answer_delta",
        "citations",
        "done",
    ]
    assert next(event for event in events if isinstance(event, CitationsEvent)).items
    record = sink.read_queries()[0]
    memory_span = next(span for span in sink.read_spans() if span.name == "chat.memory")
    assert record.working_memory_total_turns == 1
    assert record.working_memory_selected_turns == 1
    assert memory_span.attributes["selection_mode"] == "recent"


def test_shared_context_is_passed_to_business_before_workspace_execution(monkeypatch) -> None:
    from app.application.conversation import chat_service

    class _BusinessService:
        def __init__(self) -> None:
            self.packet = None

        async def stream(self, _request, *, role="system", context_packet=None, request_id=None):
            del role
            self.packet = context_packet
            request_id = request_id or "business-1"
            yield StartEvent(request_id=request_id, session_id="default", timestamp="now")
            yield DoneEvent(request_id=request_id, latency_ms=1)

    service = _BusinessService()
    monkeypatch.setattr(
        chat_service,
        "get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                shared_context_tool=True,
                conversation_memory_actions=True,
                sales_logistics_analytics_v1=False,
            )
        ),
    )

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="查询销售额", workspace_mode="business"),
                business_service=service,
            )
        ]

    events = asyncio.run(collect())

    assert service.packet is not None
    assert service.packet.envelope.workspace_mode == "business"
    assert [event.type for event in events] == ["start", "done"]


def test_conversation_memory_actions_need_their_own_explicit_gate(monkeypatch) -> None:
    from app.application.conversation import chat_service

    monkeypatch.setattr(
        chat_service,
        "get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                shared_context_tool=True,
                conversation_memory_actions=False,
                sales_logistics_analytics_v1=False,
            )
        ),
    )

    assert chat_service._shared_context_tool_enabled() is True
    assert chat_service._conversation_memory_actions_enabled() is False


def test_disabled_memory_actions_keep_business_on_the_legacy_context_path(monkeypatch) -> None:
    from app.application.conversation import chat_service

    class _BusinessService:
        def __init__(self) -> None:
            self.packet = "not-called"

        async def stream(self, _request, *, role="system", context_packet=None, request_id=None):
            del role
            self.packet = context_packet
            request_id = request_id or "business-legacy"
            yield StartEvent(request_id=request_id, session_id="default", timestamp="now")
            yield DoneEvent(request_id=request_id, latency_ms=1)

    service = _BusinessService()
    monkeypatch.setattr(
        chat_service,
        "get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(
                shared_context_tool=True,
                conversation_memory_actions=False,
                sales_logistics_analytics_v1=False,
            )
        ),
    )

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="查询销售额", workspace_mode="business"),
                business_service=service,
            )
        ]

    events = asyncio.run(collect())

    assert service.packet is None
    assert [event.type for event in events] == ["start", "done"]
