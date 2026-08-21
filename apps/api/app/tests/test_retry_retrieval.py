import asyncio

from app.application.answer_service import AnswerStream
from app.application.chat_service import run_chat_stream
from app.domain.context.resolver import resolve_context
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.schemas.chat import ChatRequest, ChatTurn
from app.schemas.events import ContextEvent, DoneEvent, ErrorEvent, RetrievalEvent


def _history(*queries: str) -> list[ChatTurn]:
    turns: list[ChatTurn] = []
    for query in queries:
        turns.extend(
            [
                ChatTurn(role="user", content=query),
                ChatTurn(role="assistant", content="历史回答"),
            ]
        )
    return turns


def test_bare_retry_reuses_latest_substantive_query() -> None:
    result = resolve_context("重新查一下资料", _history("介绍一下东华能源"))

    assert result.dialogue_act == "follow_up"
    assert result.standalone_query == "介绍一下东华能源"
    assert result.must_retrieve is True
    assert result.must_cite is True


def test_retry_with_joined_payload_executes_new_query() -> None:
    result = resolve_context(
        "重新查资料介绍一下东华能源",
        _history("介绍一下其他公司"),
    )

    assert result.dialogue_act == "follow_up"
    assert result.standalone_query == "介绍一下东华能源"
    assert result.inherited_context == {"previous_query": "介绍一下其他公司"}


def test_repeated_retry_skips_prior_retry_turns() -> None:
    result = resolve_context(
        "再查一遍",
        _history("介绍一下东华能源", "你好啊", "重新查一下资料"),
    )

    assert result.standalone_query == "介绍一下东华能源"


def test_retry_without_history_clarifies() -> None:
    result = resolve_context("重新检索一下资料", [])

    assert result.dialogue_act == "clarify"
    assert result.must_retrieve is False
    assert result.must_cite is False


class _FailIfCalledRewriter:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def rewrite(self, query: str, history: list[ChatTurn]) -> str | None:
        self.calls.append(query)
        raise AssertionError("deterministic retry must not call the LLM rewriter")


class _RecordingAnswerService:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def stream_answer(self, query: str, kb_id: str, *, company: str | None = None) -> AnswerStream:
        del company
        self.queries.append(query)
        evidence = EvidencePack(
            query=query,
            items=[
                EvidenceItem(
                    text="东华能源企业介绍",
                    score=0.9,
                    source_type="chunk",
                    kb_id=kb_id,
                    file_id="intro-1",
                )
            ],
            vector_hits=1,
        )
        return AnswerStream(evidence=evidence, chunks=iter(["重新检索完成"]), refused=False)


def test_retry_preserves_query_without_reviving_legacy_doc_chain() -> None:
    rewriter = _FailIfCalledRewriter()
    answers = _RecordingAnswerService()

    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="重新查一下资料",
                    kb_id="test-database",
                    history=_history("介绍一下东华能源"),
                    stream=True,
                ),
                answer_service=answers,
                query_rewriter=rewriter,
                emit_retrieval_progress=False,
            )
        ]

    events = asyncio.run(_run())
    context = next(event for event in events if isinstance(event, ContextEvent))

    assert context.standalone_query == "介绍一下东华能源"
    assert answers.queries == ["介绍一下东华能源"]
    assert rewriter.calls == []
    assert not any(isinstance(event, RetrievalEvent) for event in events)
    assert next(event for event in events if isinstance(event, ErrorEvent)).code == (
        "document_rag_primary_runtime_missing"
    )
    assert isinstance(events[-1], DoneEvent)
