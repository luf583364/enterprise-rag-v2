import asyncio
from pathlib import Path

from app.application.answer_service import AnswerResult
from app.application.chat_service import run_chat_stream
from app.domain.context import working_memory
from app.domain.context.working_memory import select_working_memory
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.domain.tokens.estimator import estimate_tokens
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.schemas.chat import ChatRequest, ChatTurn
from app.schemas.events import ContextEvent


CONFIG = {
    "adaptive_selection": True,
    "max_memory_tokens": 4000,
    "summary_threshold_tokens": 800,
    "long_answer_summary_threshold_tokens": 2000,
}


def test_entity_overlap_selects_only_matching_substantive_rounds() -> None:
    history = _scenario_history()

    result = select_working_memory(
        "日本东丽和东邦谁的产能更高",
        history,
        config=CONFIG,
    )

    selected = " ".join(turn.content for turn in result.selected_turns)
    assert result.selection_mode == "entity"
    assert result.total_turns == 4
    assert result.selected_count == 2
    assert "日本东丽主要生产哪些产品" in selected
    assert "日本东丽的产能有多少" in selected
    assert "永成新材" not in selected
    assert "YC8S拉伸强度" not in selected
    assert "你好" not in result.memory_summary


def test_pronoun_selects_latest_substantive_round() -> None:
    result = select_working_memory("它呢", _scenario_history(), config=CONFIG)

    assert result.selection_mode == "pronoun"
    assert result.selected_count == 1
    assert result.selected_turns[0].content == "YC8S拉伸强度是多少"


def test_ambiguous_capacity_followup_conservatively_keeps_toray_round() -> None:
    history = _round("日本东丽主要生产哪些产品", "日本东丽有多条碳纤维产线。")

    result = select_working_memory("在建产能有多少", history, config=CONFIG)

    assert result.selection_mode in {"recent", "continuation"}
    assert result.selected_turns
    assert "日本东丽" in " ".join(turn.content for turn in result.selected_turns)


def test_self_contained_new_subject_is_topic_switch() -> None:
    history = _round("日本东丽主要生产哪些产品", "日本东丽生产T300。")

    result = select_working_memory(
        "贵州能源生产什么型号的碳纤维？",
        history,
        config=CONFIG,
    )

    assert result.selection_mode == "topic_switch"
    assert result.selected_turns == []


def test_long_latest_round_is_compressed_with_identifiers_preserved() -> None:
    long_answer = (
        "日本东丽长答案开始。"
        + "中" * 10670
        + " 型号YC8S，牌号QZ6026，订单RD1731801090025。"
    )
    history = _round("日本东丽的在建产能有多少", long_answer)

    result = select_working_memory("具体有多少", history, config=CONFIG)

    selected = " ".join(turn.content for turn in result.selected_turns)
    assert estimate_tokens(long_answer) > 8000
    assert result.memory_tokens <= 4000
    assert estimate_tokens(selected) <= 4000
    assert "日本东丽" in selected
    assert "YC8S" in selected
    assert "QZ6026" in selected
    assert "RD1731801090025" in selected


def test_non_switch_short_followups_never_drop_all_memory() -> None:
    history = _round("日本东丽主要生产哪些产品", "日本东丽生产T300。")

    for query in ("产能呢", "具体说说", "有多少", "再详细一点"):
        result = select_working_memory(query, history, config=CONFIG)
        assert result.selected_turns, query
        assert result.selection_mode not in {"none", "topic_switch"}


def test_internal_error_returns_full_window(monkeypatch) -> None:
    history = _round("日本东丽主要生产哪些产品", "日本东丽生产T300。")

    def fail(*_args, **_kwargs):
        raise RuntimeError("forced selector failure")

    monkeypatch.setattr(working_memory, "_select_relevant_rounds", fail)
    result = select_working_memory("在建产能有多少", history, config=CONFIG)

    assert result.selection_mode == "all"
    assert result.selected_turns == history


def test_empty_window_returns_none() -> None:
    result = select_working_memory("任何问题", [], config=CONFIG)

    assert result.selection_mode == "none"
    assert result.selected_turns == []
    assert result.total_turns == 0


def test_chat_rewriter_receives_selected_toray_memory() -> None:
    rewriter = _RecordingRewriter("日本东丽在建产能有多少")
    events = _run_chat(
        ChatRequest(
            message="在建产能有多少",
            kb_id="kb1",
            history=_round("日本东丽主要生产哪些产品", "日本东丽生产T300。"),
            stream=True,
        ),
        query_rewriter=rewriter,
        answer_service=_DocAnswerService(),
    )

    assert rewriter.histories
    assert "日本东丽" in " ".join(turn.content for turn in rewriter.histories[0])
    context = next(event for event in events if isinstance(event, ContextEvent))
    assert context.standalone_query == "日本东丽在建产能有多少"


def test_chat_topic_switch_passes_empty_memory_to_resolver(monkeypatch) -> None:
    from app.application import chat_service

    captured: list[list[ChatTurn]] = []
    original = chat_service.resolve_context

    def spy(query: str, history: list[ChatTurn]):
        captured.append(list(history))
        return original(query, history)

    monkeypatch.setattr(chat_service, "resolve_context", spy)
    events = _run_chat(
        ChatRequest(
            message="贵州能源生产什么型号的碳纤维？",
            kb_id="kb1",
            history=_round("日本东丽主要生产哪些产品", "日本东丽生产T300。"),
            stream=True,
        ),
        answer_service=_DocAnswerService(),
    )

    assert captured == [[]]
    context = next(event for event in events if isinstance(event, ContextEvent))
    assert context.dialogue_act == "new_question"
    assert context.inherits_previous_turn is False


def test_chat_memory_observability_and_sse_contract(tmp_path: Path) -> None:
    sink = JsonlSink(tmp_path)
    rewriter = _RecordingRewriter("日本东丽在建产能有多少")
    events = _run_chat(
        ChatRequest(
            message="在建产能有多少",
            kb_id="kb1",
            history=_round("日本东丽主要生产哪些产品", "日本东丽生产T300。"),
            stream=True,
        ),
        query_rewriter=rewriter,
        answer_service=_DocAnswerService(),
        observability_sink=sink,
    )

    record = sink.read_queries()[0]
    memory_span = next(span for span in sink.read_spans() if span.name == "chat.memory")
    assert record.working_memory_total_turns == 1
    assert record.working_memory_selected_turns == 1
    assert record.working_memory_selection_mode == "recent"
    assert record.working_memory_tokens > 0
    assert memory_span.attributes["total_turns"] == 1
    assert memory_span.attributes["selected_turns"] == 1
    assert memory_span.attributes["selection_mode"] == "recent"
    assert memory_span.attributes["memory_tokens"] > 0
    assert [event.type for event in events] == [
        "start",
        "context",
        "route",
        "retrieval",
        "answer_delta",
        "citations",
        "done",
    ]


def test_chat_uses_configured_max_effective_turns(monkeypatch) -> None:
    from app.application import chat_service

    captured: list[list[ChatTurn]] = []
    original = chat_service.resolve_context

    def spy(query: str, history: list[ChatTurn]):
        captured.append(list(history))
        return original(query, history)

    monkeypatch.setattr(chat_service, "resolve_context", spy)
    monkeypatch.setattr(
        chat_service,
        "_working_memory_config",
        lambda: {"max_effective_turns": 2, "adaptive_selection": False},
    )
    history = [
        *_round("第一轮资料问题", "第一轮回答"),
        *_round("第二轮资料问题", "第二轮回答"),
        *_round("第三轮资料问题", "第三轮回答"),
    ]

    _run_chat(
        ChatRequest(
            message="当前资料问题",
            kb_id="kb1",
            history=history,
            stream=True,
        ),
        answer_service=_DocAnswerService(),
    )

    assert [turn.content for turn in captured[0] if turn.role == "user"] == [
        "第二轮资料问题",
        "第三轮资料问题",
    ]


class _RecordingRewriter:
    def __init__(self, result: str) -> None:
        self.result = result
        self.histories: list[list[ChatTurn]] = []

    def rewrite(self, _query: str, history: list[ChatTurn]) -> str:
        self.histories.append(list(history))
        return self.result


class _DocAnswerService:
    def answer(self, query: str, kb_id: str, *, company: str | None = None) -> AnswerResult:
        del company
        evidence = EvidencePack(
            query=query,
            items=[
                EvidenceItem(
                    text="固定证据",
                    score=0.9,
                    source_type="chunk",
                    kb_id=kb_id,
                    file_id="memory-doc",
                )
            ],
            vector_hits=1,
        )
        return AnswerResult(answer="固定回答", evidence=evidence)


def _run_chat(request: ChatRequest, **services):
    async def run():
        return [
            event
            async for event in run_chat_stream(
                request,
                emit_retrieval_progress=False,
                **services,
            )
        ]

    return asyncio.run(run())


def _scenario_history() -> list[ChatTurn]:
    return [
        *_round("日本东丽主要生产哪些产品", "日本东丽生产T300、T700。"),
        *_round("日本东丽的产能有多少", "日本东丽现有产能数据。"),
        *_round("你好", "您好。"),
        *_round("永成新材生产哪些型号", "永成新材生产YC7。"),
        *_round("YC8S拉伸强度是多少", "YC8S拉伸强度为4900MPa。"),
    ]


def _round(user: str, assistant: str) -> list[ChatTurn]:
    return [
        ChatTurn(role="user", content=user),
        ChatTurn(role="assistant", content=assistant),
    ]
