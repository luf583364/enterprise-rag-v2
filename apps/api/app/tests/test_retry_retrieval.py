import asyncio

import pytest

from app.application.orchestration.answer_service import AnswerStream
from app.application.conversation.chat_service import run_chat_stream
from app.domain.context.resolver import references_previous_output, resolve_context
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


@pytest.mark.parametrize(
    "query",
    [
        "回到上面对《视频总结.docx》的完整分析，把其中的可执行原文方法和补充建议一并整理成 Excel 行动清单。包含主题、行动建议、具体做法、来源类型四列，来源类型区分“原文明确”和“补充建议”。给我可下载的文件。",
        "请根据刚才针对设备维护的详细结论，列出待办。",
        "先回到前面关于预算评审的完整回答。",
        "请把上一轮对 A.pdf 的详细建议整理为清单。",
        "将前一轮关于研发目标的综合分析压缩为摘要。",
        "换种格式；根据前述对培训方案的完整输出写成表格。",
        "请你先把上述针对季度目标的详细行动建议导出。",
        "把上面的行动建议整理为表格。",
        "其余列和格式保留。",
    ],
)
def test_named_previous_output_reference_is_shared_context_signal(query):
    assert references_previous_output(query)
    resolved = resolve_context(query, _history("分析已有材料"))
    assert resolved.dialogue_act == "follow_up"
    assert resolved.inherited_context == {"previous_query": "分析已有材料"}


@pytest.mark.parametrize(
    "query",
    [
        "文档上面对项目的完整分析是否准确？",
        "请查看接口上面对错误码的详细分析。",
        "根据文档上面对项目的完整分析，计算成本。",
        "请把接口上面对配置的详细说明整理成表格。",
        "根据上面对项目。另一份材料的完整分析写结论。",
        "根据上面对项目. 另一份材料的完整分析写结论。",
        "根据上面对项目\n另一份材料的完整分析写结论。",
        "根据上面对项目；另一个话题的完整分析写结论。",
        "根据上面对" + "长" * 161 + "的完整分析写结论。",
        "请对当前附件进行完整分析。",
    ],
)
def test_named_output_reference_does_not_guess_spatial_or_cross_sentence_context(query):
    assert not references_previous_output(query)


def test_actual36_reference_uses_deterministic_query_plan_without_rewriter():
    from app.domain.context.agent import ConversationQueryAgent

    query = "回到上面对《视频总结.docx》的完整分析，把其中的可执行原文方法和补充建议一并整理成 Excel 行动清单。包含主题、行动建议、具体做法、来源类型四列，来源类型区分“原文明确”和“补充建议”。给我可下载的文件。"
    history = _history(
        "请分析文件《视频总结.docx》。请先给出结论，再按文件概览、核心发现和行动建议清晰排版。区分材料原有观点与你提出的补充建议。",
        "把上面的行动建议整理成一个 Excel 行动清单。包含主题、行动建议、具体做法、来源类型四列；来源类型区分“原文明确”和“补充建议”。给我可下载的文件。",
    )
    rewriter = _FailIfCalledRewriter()
    plan = ConversationQueryAgent(rewriter).plan(query, history, history)
    assert plan.rule_hit == "resolver_context"
    assert plan.relation_type == "recent_context_followup"
    assert plan.conversation_action == "continue_topic"
    assert query in plan.effective_query
    assert "llm_called" not in plan.reason_tags
    assert rewriter.calls == []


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
