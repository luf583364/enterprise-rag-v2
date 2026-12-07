import asyncio

from app.application.conversation.chat_service import run_chat_stream
from app.application.orchestration.answer_service import AnswerResult
from app.domain.context.agent import ConversationQueryAgent
from app.domain.context.query_plan import QueryPlan
from app.domain.observability.models import AuditRecord, QueryLogRecord
from app.domain.observability.badcase import BadCaseStore
from app.domain.observability.span import SpanRecord
from app.domain.retrieval.evidence import EvidencePack
from app.schemas.chat import ChatRequest, ChatTurn
from app.schemas.events import (
    AnswerDeltaEvent,
    CitationsEvent,
    ContextEvent,
    RetrievalEvent,
    RouteEvent,
)


def _collect(request: ChatRequest) -> list:
    async def run() -> list:
        return [event async for event in run_chat_stream(request)]

    return asyncio.run(run())


def test_history_recall_uses_full_history_and_skips_router_and_retrieval():
    history = [
        turn
        for index in range(20)
        for turn in (
            ChatTurn(role="user", content=f"问题 {index}"),
            ChatTurn(role="assistant", content=f"回答 {index}"),
        )
    ]
    events = _collect(ChatRequest(message="我第一个问题是什么？", kb_id="kb1", history=history))

    context = next(event for event in events if isinstance(event, ContextEvent))
    route = next(event for event in events if isinstance(event, RouteEvent))
    retrieval = next(event for event in events if isinstance(event, RetrievalEvent))
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    citations = next(event for event in events if isinstance(event, CitationsEvent))

    assert context.dialogue_act == "follow_up"
    assert context.inherits_previous_turn is True
    assert route.route == "chat"
    assert route.reason == "CHAT_HISTORY_RECALL"
    assert route.flags["execution_mode"] == "conversation_history"
    assert route.flags["retrieval_skipped"] is True
    assert retrieval.table_fact_hits == retrieval.vector_hits == retrieval.rerank_hits == 0
    assert "问题 0" in answer
    assert citations.items == []


def test_previous_question_defensively_excludes_current_message():
    history = [
        ChatTurn(role="user", content="上一轮真实问题"),
        ChatTurn(role="assistant", content="上一轮回答"),
        ChatTurn(role="user", content="上个问题我问了什么？"),
    ]
    events = _collect(ChatRequest(message="上个问题我问了什么？", history=history))
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))

    assert "上一轮真实问题" in answer
    assert "上个问题我问了什么？" not in answer


class _CapturingAnswerService:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def answer(self, query: str, kb_id: str, *, company: str | None = None) -> AnswerResult:
        self.queries.append(query)
        return AnswerResult(answer="文档答案", evidence=EvidencePack(query=query), refused=False)


class _LegacyRewriter:
    def __init__(self, rewritten: str) -> None:
        self.rewritten = rewritten
        self.calls = 0

    def rewrite(self, query: str, history: list[ChatTurn]) -> str:
        self.calls += 1
        return self.rewritten


class _PlanProvider:
    def __init__(self, plan: QueryPlan) -> None:
        self.result = plan
        self.calls = 0

    def plan(self, query: str, history: list[ChatTurn]) -> QueryPlan:
        self.calls += 1
        return self.result


class _CaptureSink:
    def __init__(self) -> None:
        self.spans: list[SpanRecord] = []

    def record_span(self, record: SpanRecord) -> None:
        self.spans.append(record)

    def record_query(self, record: QueryLogRecord) -> None:
        return None

    def record_audit(self, record: AuditRecord) -> None:
        return None


def test_recent_followup_rewrite_is_the_single_router_query():
    answers = _CapturingAnswerService()
    rewriter = _LegacyRewriter("产品A有哪些主要功能")
    history = [
        ChatTurn(role="user", content="产品A是哪家公司开发的"),
        ChatTurn(role="assistant", content="产品A由甲公司开发。"),
    ]

    async def run() -> list:
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="它有哪些主要功能", kb_id="kb1", history=history),
                answer_service=answers,
                query_rewriter=rewriter,
            )
        ]

    events = asyncio.run(run())
    context = next(event for event in events if isinstance(event, ContextEvent))

    assert rewriter.calls == 1
    assert context.standalone_query == "产品A有哪些主要功能"
    assert answers.queries == ["产品A有哪些主要功能"]


def test_distant_followup_uses_full_scope_plan_and_effective_query():
    answers = _CapturingAnswerService()
    provider = _PlanProvider(
        QueryPlan(
            raw_query="placeholder",
            action="rewrite",
            relation_type="distant_context_followup",
            effective_query="产品A有哪些型号",
            history_scope="full",
            reason_tags=["llm_called"],
        )
    )
    agent = ConversationQueryAgent(provider)
    history = [
        ChatTurn(role="user", content="产品A是哪家公司开发的"),
        ChatTurn(role="assistant", content="甲公司。"),
        *[
            turn
            for index in range(8)
            for turn in (
                ChatTurn(role="user", content=f"后续问题{index}"),
                ChatTurn(role="assistant", content=f"后续回答{index}"),
            )
        ],
    ]

    async def run() -> list:
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="我最开始问的那个产品有哪些型号",
                    kb_id="kb1",
                    history=history,
                ),
                answer_service=answers,
                query_agent=agent,
            )
        ]

    asyncio.run(run())

    assert provider.calls == 1
    assert answers.queries == ["产品A有哪些型号"]


def test_ambiguous_pronoun_clarifies_without_router_or_citations():
    events = _collect(
        ChatRequest(
            message="它呢？",
            kb_id="kb1",
            history=[
                ChatTurn(role="user", content="产品A和产品B有什么区别"),
                ChatTurn(role="assistant", content="两者不同。"),
            ],
        )
    )
    route = next(event for event in events if isinstance(event, RouteEvent))

    assert route.route == "clarify"
    assert route.flags["router_required"] is False
    assert not any(isinstance(event, RetrievalEvent) for event in events)
    assert not any(isinstance(event, CitationsEvent) for event in events)


def test_db_slot_outranks_history_recall_and_complete_new_question_still_routes_doc():
    db_events = _collect(ChatRequest(message="我第一个订单 RD1731801090025 的状态是什么"))
    db_route = next(event for event in db_events if isinstance(event, RouteEvent))
    assert db_route.route == "db"
    assert db_route.flags["execution_mode"] == "normal"

    answers = _CapturingAnswerService()

    async def run_doc() -> list:
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="东华能源的退货政策是什么", kb_id="kb1"),
                answer_service=answers,
            )
        ]

    doc_events = asyncio.run(run_doc())
    doc_route = next(event for event in doc_events if isinstance(event, RouteEvent))
    assert doc_route.route == "doc"
    assert answers.queries == ["东华能源的退货政策是什么"]


def test_history_recall_observability_attributes_are_persistable_scalars():
    sink = _CaptureSink()

    async def run() -> list:
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="我第一个问题是什么？",
                    history=[ChatTurn(role="user", content="首问")],
                ),
                observability_sink=sink,
            )
        ]

    asyncio.run(run())
    context_span = next(span for span in sink.spans if span.name == "chat.context")
    route_span = next(span for span in sink.spans if span.name == "chat.route")

    assert context_span.attributes["selected_turn_indices"] == "0"
    assert context_span.attributes["history_scope"] == "full"
    assert route_span.attributes["retrieval_skipped"] is True


def test_correction_retrieves_the_previous_question_and_enters_badcase_review_queue():
    answers = _CapturingAnswerService()
    badcases = BadCaseStore()
    history = [
        ChatTurn(role="user", content="日本东丽有哪些主要产品？"),
        ChatTurn(role="assistant", content="此前回答。"),
    ]

    async def run() -> list:
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="答案不正确", kb_id="kb1", history=history),
                answer_service=answers,
                badcase_store=badcases,
            )
        ]

    events = asyncio.run(run())
    context = next(event for event in events if isinstance(event, ContextEvent))

    assert context.dialogue_act == "correction"
    assert answers.queries == ["日本东丽有哪些主要产品？"]
    records = badcases.list(status="pending")
    assert len(records) == 1
    assert records[0].label == "user_reported_incorrect_answer"
    assert records[0].metadata["feedback"] == "答案不正确"
