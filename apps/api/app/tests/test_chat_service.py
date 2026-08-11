import asyncio
from pathlib import Path

from app.application.answer_service import (
    AnswerResult,
    AnswerStream,
    AuthorizedResourceRetrievalError,
)
from app.application.chat_service import run_chat, run_chat_stream
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.schemas.chat import ChatRequest, ChatTurn
from app.schemas.events import (
    AnswerDeltaEvent,
    CitationsEvent,
    ContextEvent,
    DoneEvent,
    ErrorEvent,
    RetrievalEvent,
    RouteEvent,
    StartEvent,
)


def _collect(request: ChatRequest) -> list:
    async def _run():
        return [event async for event in run_chat_stream(request)]

    return asyncio.run(_run())


def test_stream_event_order_start_first_done_last():
    events = _collect(ChatRequest(message="complete question", stream=True))

    assert isinstance(events[0], StartEvent)
    assert isinstance(events[-1], DoneEvent)
    assert isinstance(events[1], ContextEvent)
    assert isinstance(events[2], RouteEvent)
    assert events[2].route == "chat"
    assert any(isinstance(e, RetrievalEvent) for e in events)
    assert any(isinstance(e, AnswerDeltaEvent) for e in events)
    assert any(isinstance(e, CitationsEvent) for e in events)


def test_stream_answer_is_chunked_before_citations():
    events = _collect(ChatRequest(message="complete question", stream=True))

    delta_indexes = [i for i, event in enumerate(events) if isinstance(event, AnswerDeltaEvent)]
    citation_index = next(i for i, event in enumerate(events) if isinstance(event, CitationsEvent))

    assert len(delta_indexes) > 1
    assert max(delta_indexes) < citation_index


def test_clarify_route_skips_citations():
    events = _collect(ChatRequest(message="x", stream=True))

    route_event = next(e for e in events if isinstance(e, RouteEvent))
    assert route_event.route == "clarify"
    assert not any(isinstance(e, CitationsEvent) for e in events)
    assert any(isinstance(e, AnswerDeltaEvent) for e in events)


def test_greeting_routes_to_chat():
    events = _collect(ChatRequest(message="你好", stream=True))

    route_event = next(e for e in events if isinstance(e, RouteEvent))
    assert route_event.route == "chat"
    assert any(isinstance(e, CitationsEvent) for e in events)


def test_greeting_with_kb_routes_to_chat_without_retrieval():
    """Bound KB must not drag greetings into the doc route — the resolver's
    must_retrieve=False now reaches the router (CHAT_GREETING_NO_RETRIEVAL)."""

    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="你好啊", kb_id="kb1", stream=True),
                answer_service=_BoomAnswerService(),
            )
        ]

    events = asyncio.run(_run())

    route_event = next(e for e in events if isinstance(e, RouteEvent))
    assert route_event.route == "chat"
    assert "CHAT_GREETING_NO_RETRIEVAL" in route_event.reason
    citations = next(e for e in events if isinstance(e, CitationsEvent))
    assert citations.items == []


class _BoomAnswerService:
    def answer(self, *args, **kwargs):
        raise AssertionError("retrieval must not run for greetings")


def test_non_stream_buffers_same_orchestration():
    request = ChatRequest(message="complete question", stream=False)
    response = asyncio.run(run_chat(request))

    assert response.route == "chat"
    assert response.answer
    assert response.request_id


def test_stream_error_event_is_followed_by_done(monkeypatch):
    async def fail_generation(_resolution):
        raise RuntimeError("forced failure")
        yield ""  # pragma: no cover

    monkeypatch.setattr("app.application.chat_service._generate_reply", fail_generation)
    events = _collect(ChatRequest(message="complete question", stream=True))

    error_index = next(i for i, event in enumerate(events) if isinstance(event, ErrorEvent))
    assert isinstance(events[-1], DoneEvent)
    assert events[error_index].code == "chat_pipeline_error"
    assert events[error_index].message == "请求处理失败，请稍后重试并向管理员提供请求 ID。"
    assert "forced failure" not in events[error_index].message
    assert not any(isinstance(event, AnswerDeltaEvent) for event in events[error_index + 1 :])


def test_all_authorized_resources_unavailable_emits_safe_error_then_done(
    tmp_path: Path,
) -> None:
    class UnavailableAnswerService:
        def stream_answer(self, *_args, **_kwargs):
            raise AuthorizedResourceRetrievalError(
                failed_resource_ids=("kb-a", "kb-b"),
                failure_types=("EmbeddingError", "EmbeddingError"),
            )

    sink = JsonlSink(tmp_path)

    async def collect():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="采购制度有哪些要求", kb_id="kb-a", stream=True),
                answer_service=UnavailableAnswerService(),
                emit_retrieval_progress=False,
                observability_sink=sink,
            )
        ]

    events = asyncio.run(collect())
    failure = next(event for event in events if isinstance(event, ErrorEvent))

    assert failure.code == "authorized_resource_retrieval_unavailable"
    assert failure.message == "授权知识资源暂时无法检索，请稍后重试。"
    assert isinstance(events[-1], DoneEvent)
    assert not any(isinstance(event, CitationsEvent) for event in events)
    retrieval_span = next(span for span in sink.read_spans() if span.name == "chat.retrieval")
    assert retrieval_span.status == "error"
    assert retrieval_span.attributes["failure_code"] == (
        "AUTHORIZED_RESOURCE_RETRIEVAL_UNAVAILABLE"
    )
    assert retrieval_span.attributes["failed_resource_count"] == 2
    assert "AUTHORIZED_RESOURCE_RETRIEVAL_UNAVAILABLE" in sink.read_queries()[0].reason_codes


def test_chat_route_prompt_uses_latest_five_effective_rounds_only():
    generator = _CapturingGenerator()
    history = _mixed_history()

    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="current plain question", history=history, stream=True),
                generator=generator,
            )
        ]

    events = asyncio.run(_run())
    prompt = generator.prompt

    assert any(isinstance(event, DoneEvent) for event in events)
    assert prompt is not None
    assert prompt.count("user: ") == 6
    assert prompt.count("assistant: ") == 5
    for label in ("valid-04", "valid-05", "valid-06", "valid-07", "valid-08"):
        assert f"user: {label} question" in prompt
        assert f"assistant: {label} answer" in prompt
    assert "user: current plain question" in prompt
    assert "valid-03 question" not in prompt
    assert "hello-greeting" not in prompt
    assert "zaima-greeting" not in prompt
    assert "hi-greeting" not in prompt


def test_doc_route_resolves_context_with_windowed_history(monkeypatch):
    from app.application import chat_service

    captured = []
    original_resolve_context = chat_service.resolve_context

    def spy_resolve_context(query, history):
        captured.append(list(history))
        return original_resolve_context(query, history)

    monkeypatch.setattr(chat_service, "resolve_context", spy_resolve_context)
    history = _mixed_history()

    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="current document question",
                    kb_id="kb1",
                    history=history,
                    stream=True,
                ),
                answer_service=_DocAnswerService(),
            )
        ]

    events = asyncio.run(_run())

    assert any(isinstance(event, DoneEvent) for event in events)
    assert len(captured) == 1
    assert [turn.content for turn in captured[0] if turn.role == "user"] == [
        "valid-04 question",
        "valid-05 question",
        "valid-06 question",
        "valid-07 question",
        "valid-08 question",
    ]


def test_doc_route_emits_visible_progress_before_retrieval_result():
    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="介绍一下东华能源",
                    kb_id="kb1",
                    stream=True,
                ),
                answer_service=_DocAnswerService(),
            )
        ]

    events = asyncio.run(_run())
    route_index = next(i for i, event in enumerate(events) if isinstance(event, RouteEvent))
    retrieval_index = next(i for i, event in enumerate(events) if isinstance(event, RetrievalEvent))
    progress = events[route_index + 1]

    assert isinstance(progress, AnswerDeltaEvent)
    assert "正在检索知识库" in progress.content
    assert route_index < retrieval_index


def _evidence_pack(query: str, text: str) -> EvidencePack:
    return EvidencePack(
        query=query,
        items=[
            EvidenceItem(
                text=text,
                score=0.9,
                source_type="chunk",
                kb_id="kb1",
                file_id="f1",
                source_span="span:1",
            )
        ],
        vector_hits=1,
    )


class _TwoQuestionDecomposer:
    def decompose(self, query: str) -> list[str]:
        return ["永成新材有哪些型号", "永成新材有哪些牌号"]


class _MappedAnswerService:
    """Returns a distinct non-empty answer per sub-question."""

    def answer(self, query: str, kb_id: str, *, company: str | None = None) -> AnswerResult:
        text = "YC7/YC8" if "型号" in query else "GM3035/QZ6026"
        return AnswerResult(answer=text, evidence=_evidence_pack(query, text), refused=False)


class _RecordingAnswerService:
    """Captures the exact retrieval queries the pipeline hands over."""

    def __init__(self) -> None:
        self.queries: list[str] = []

    def answer(self, query: str, kb_id: str, *, company: str | None = None) -> AnswerResult:
        self.queries.append(query)
        return AnswerResult(answer="回答。", evidence=_evidence_pack(query, "证据"), refused=False)


class _FakeRewriter:
    """Records rewrite calls; returns a fixed rewrite / None / raises."""

    def __init__(self, result: str | None | Exception = None) -> None:
        self._result = result
        self.calls: list[str] = []

    def rewrite(self, query: str, history: list) -> str | None:
        self.calls.append(query)
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


_TORAY_HISTORY = [
    ChatTurn(role="user", content="日本东丽主要生产哪些产品"),
    ChatTurn(role="assistant", content="日本东丽主要生产T300-T1100, M30-M60。"),
]


def _run_with_rewriter(message: str, rewriter, history=None, answer_service=None):
    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message=message,
                    kb_id="kb1",
                    history=history or [],
                    stream=True,
                ),
                answer_service=answer_service,
                query_rewriter=rewriter,
            )
        ]

    return asyncio.run(_run())


def test_llm_rewriter_recovers_lost_topic():
    # 2026-07-08 screenshot: "在建产能有多少" matches no deterministic follow-up
    # rule, so only the LLM rewriter can restore the 日本东丽 topic.
    rewriter = _FakeRewriter("日本东丽在建产能有多少")
    answers = _RecordingAnswerService()
    events = _run_with_rewriter(
        "在建产能有多少", rewriter, history=_TORAY_HISTORY, answer_service=answers
    )

    assert rewriter.calls == ["在建产能有多少"]
    assert answers.queries == ["日本东丽在建产能有多少"]
    context = next(e for e in events if isinstance(e, ContextEvent))
    assert context.dialogue_act == "follow_up"
    assert context.standalone_query == "日本东丽在建产能有多少"
    assert context.inherits_previous_turn is True


def test_llm_rewriter_skipped_when_rules_already_inherit():
    rewriter = _FakeRewriter("不应被调用")
    answers = _RecordingAnswerService()
    history = [
        ChatTurn(role="user", content="永成新材生产哪些型号的碳纤维产品"),
        ChatTurn(role="assistant", content="YC7/YC8 系列。"),
    ]
    _run_with_rewriter("分别有哪些型号", rewriter, history=history, answer_service=answers)

    assert rewriter.calls == []  # deterministic ladder already inherited
    assert any("永成新材" in query for query in answers.queries)


def test_llm_rewriter_skipped_for_explicit_db_slot():
    # An explicit order number must never be sent to the LLM for rewriting
    # (iron law #5) — the raw slot routes straight to db.
    rewriter = _FakeRewriter("不应被调用")
    events = _run_with_rewriter("查一下订单RD1731801090025的信息", rewriter, history=_TORAY_HISTORY)

    assert rewriter.calls == []
    route = next(e for e in events if isinstance(e, RouteEvent))
    assert route.route in ("db", "hybrid")  # kb bound + slot → hybrid; slot still wins


def test_llm_rewriter_skipped_without_history():
    rewriter = _FakeRewriter("不应被调用")
    answers = _RecordingAnswerService()
    _run_with_rewriter("在建产能有多少", rewriter, history=[], answer_service=answers)

    assert rewriter.calls == []
    assert answers.queries == ["在建产能有多少"]


class _FailingDbService:
    """Executor/connection failure surfaced the db_service way: warning code,
    zero rows (the 2026-07-09 oracle_execution_failed screenshot)."""

    def query(self, query: str, *, role=None, request_id=None):
        from app.domain.db.models import DbResultDTO

        return DbResultDTO(warnings=["oracle_execution_failed"], query_meta={"query_id": "q1"})


class _NetworkFailingDbService:
    """Oracle thick client loaded, but the listener port is not reachable."""

    def query(self, query: str, *, role=None, request_id=None):
        from app.domain.db.models import DbResultDTO

        return DbResultDTO(warnings=["oracle_network_unreachable"], query_meta={"query_id": "q1"})


def test_db_execution_failure_not_reported_as_no_match():
    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="查一下订单RD1731801090025的相关信息", stream=True),
                db_service=_FailingDbService(),
            )
        ]

    events = asyncio.run(_run())
    answer = "".join(e.content for e in events if isinstance(e, AnswerDeltaEvent))

    assert "未查到匹配记录" not in answer  # a dead connection must not claim "no match"
    assert "数据库查询失败" in answer


def test_db_network_failure_reports_listener_layer():
    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="查一下订单RD1731801090025的相关信息", stream=True),
                db_service=_NetworkFailingDbService(),
            )
        ]

    events = asyncio.run(_run())
    answer = "".join(e.content for e in events if isinstance(e, AnswerDeltaEvent))

    assert "未查到匹配记录" not in answer
    assert "数据库监听端口不可达" in answer


def test_llm_rewriter_failure_falls_back_to_original_query():
    rewriter = _FakeRewriter(RuntimeError("llm down"))
    answers = _RecordingAnswerService()
    events = _run_with_rewriter(
        "在建产能有多少", rewriter, history=_TORAY_HISTORY, answer_service=answers
    )

    assert answers.queries == ["在建产能有多少"]  # degraded, not broken
    assert not any(isinstance(e, ErrorEvent) for e in events)
    context = next(e for e in events if isinstance(e, ContextEvent))
    assert context.inherits_previous_turn is False


class _EmptyAnswerService:
    """Evidence exists but generation returns empty text (the screenshot bug)."""

    def answer(self, query: str, kb_id: str, *, company: str | None = None) -> AnswerResult:
        return AnswerResult(answer="", evidence=_evidence_pack(query, "证据片段A"), refused=False)


class _EmptyRefusalStreamService:
    """A compatible provider may refuse without yielding a text chunk."""

    def stream_answer(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        query_type: str = "unknown",
    ) -> AnswerStream:
        return AnswerStream(
            evidence=EvidencePack(query=query, items=[]),
            chunks=iter(()),
            refused=True,
        )


def test_multi_question_produces_labeled_sections_and_merged_citations():
    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="永成新材的应用领域，以及公司规模如何",
                    kb_id="kb1",
                    stream=True,
                ),
                answer_service=_MappedAnswerService(),
                question_decomposer=_TwoQuestionDecomposer(),
            )
        ]

    events = asyncio.run(_run())
    answer = "".join(e.content for e in events if isinstance(e, AnswerDeltaEvent))

    assert "问题1：永成新材有哪些型号" in answer
    assert "问题2：永成新材有哪些牌号" in answer
    assert "YC7/YC8" in answer
    assert "GM3035/QZ6026" in answer
    citations = next(e for e in events if isinstance(e, CitationsEvent))
    assert len(citations.items) == 2


def test_empty_generation_falls_back_to_evidence_summary():
    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="永成新材有哪些型号的产品", kb_id="kb1", stream=True),
                answer_service=_EmptyAnswerService(),
            )
        ]

    events = asyncio.run(_run())
    answer = "".join(e.content for e in events if isinstance(e, AnswerDeltaEvent))

    assert answer.strip()  # no longer empty
    assert "证据片段A" in answer
    citations = next(e for e in events if isinstance(e, CitationsEvent))
    assert len(citations.items) == 1


def test_empty_refusal_stream_emits_displayable_refusal_text():
    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="不存在的知识", kb_id="kb1", stream=True),
                answer_service=_EmptyRefusalStreamService(),
            )
        ]

    events = asyncio.run(_run())
    answer = "".join(e.content for e in events if isinstance(e, AnswerDeltaEvent))

    assert "未在知识库中找到相关信息" in answer
    citations = next(e for e in events if isinstance(e, CitationsEvent))
    assert citations.items == []


class _GradeTableAnswerService:
    """Empty generation over table-fact evidence carrying 型号/牌号 in row_text."""

    _ROWS = [
        ("YC7系列", "YC7S"),
        ("YC7系列", "YC7G"),
        ("YC8系列", "YC8S"),
        ("YC8系列", "YC8T"),
    ]

    def answer(self, query: str, kb_id: str, *, company: str | None = None) -> AnswerResult:
        items = [
            EvidenceItem(
                text=f"永成新材; 型号={model}; 牌号={grade}; 规格=12K",
                score=0.9,
                source_type="table_fact",
                kb_id="kb1",
                file_id="f1",
                source_span=f"row:{grade}",
            )
            for model, grade in self._ROWS
        ]
        return AnswerResult(
            answer="",
            evidence=EvidencePack(query=query, items=items, table_fact_hits=len(items)),
            refused=False,
        )


def test_model_grade_enumeration_renders_full_table():
    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="永成新材有哪些型号和牌号", kb_id="kb1", stream=True),
                answer_service=_GradeTableAnswerService(),
            )
        ]

    events = asyncio.run(_run())
    answer = "".join(e.content for e in events if isinstance(e, AnswerDeltaEvent))

    # Complete coverage rendered as a markdown table (client renders a real table).
    assert "| 型号 | 牌号 |" in answer
    assert "| --- | --- |" in answer
    assert "| YC7系列 | YC7S、YC7G |" in answer
    assert "| YC8系列 | YC8S、YC8T |" in answer
    assert "永成新材" in answer
    citations = next(e for e in events if isinstance(e, CitationsEvent))
    assert len(citations.items) == 4


class _SpecTableAnswerService:
    """Empty generation over table-fact evidence carrying 型号/规格 in row_text."""

    _ROWS = [
        ("SCF35", "60K"),
        ("SCF35", "120K"),
        ("SCF35S", "3K"),
        ("SCF35S", "12K"),
        ("SCF35S", "24K"),
        ("SCF35S", "48K"),
        ("SCF35S", "60K"),
        ("SCF35S", "96K"),
        ("SCF35S", "120K"),
        ("SCF40S", "3K"),
        ("SCF40S", "12K"),
        ("SCF40S", "24K"),
        ("SCF40S", "48K"),
        ("SCF40S", "60K"),
        ("SCF40S", "96K"),
        ("SCF40S", "120K"),
        ("SCF45S", "12K"),
        ("SCF45S", "24K"),
        ("SCF45S", "48K"),
        ("SCF45S", "60K"),
        ("SCF45S", "96K"),
        ("SCF45S", "120K"),
        ("SCF45M", "48K"),
        ("SCF45M", "60K"),
        ("SCF45M", "96K"),
        ("SCF45M", "120K"),
        ("SCF50S", "12K"),
        ("SCF50S", "24K"),
        ("SCF50S", "48K"),
        ("SCF50S", "60K"),
        ("SCF50S", "96K"),
        ("SCF50S", "120K"),
        ("SCF50M", "24K"),
        ("SCF50M", "48K"),
        ("SCF50M", "60K"),
        ("SCF50M", "120K"),
        ("SCF55M", "12K"),
        ("SCF55M", "16K"),
        ("SCF55ML", "24K"),
        ("SCF40H35", "12K"),
        ("SCF40HL35", "24K"),
        ("SCF40JL", "12K"),
        ("SCF40JL", "24K"),
        ("SCF35J", "12K"),
        ("SCF40J", "12K"),
        ("SCF40X", "12K"),
        ("SCF46J", "12K"),
    ]

    def answer(self, query: str, kb_id: str, *, company: str | None = None) -> AnswerResult:
        items = [
            EvidenceItem(
                text=f"上海石化; 型号={model}; 规格={spec}; 拉伸强度 MPa=3500",
                score=0.9,
                source_type="table_fact",
                kb_id="kb1",
                file_id="f1",
                source_span=f"row:{model}:{spec}",
            )
            for model, spec in self._ROWS
        ]
        return AnswerResult(
            answer="",
            evidence=EvidencePack(query=query, items=items, table_fact_hits=len(items)),
            refused=False,
        )


def test_model_spec_enumeration_renders_complete_table():
    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="上海石化生产多少种型号的碳纤维产品，分别有哪些型号和规格啊？",
                    kb_id="kb1",
                    stream=True,
                ),
                answer_service=_SpecTableAnswerService(),
            )
        ]

    events = asyncio.run(_run())
    answer = "".join(e.content for e in events if isinstance(e, AnswerDeltaEvent))

    assert "上海石化共 16 种型号" in answer
    assert "| 型号 | 规格 |" in answer
    assert "| SCF35 | 60K、120K |" in answer
    assert "| SCF46J | 12K |" in answer
    assert "\n4" not in answer.rstrip()
    citations = next(e for e in events if isinstance(e, CitationsEvent))
    assert len(citations.items) == 47


def test_model_grade_enumeration_skips_decomposition():
    """A 型号+牌号 compound question is answered by one table, not two sections."""

    class _Decomp:
        called = False

        def decompose(self, query: str) -> list[str]:
            _Decomp.called = True
            return ["a", "b"]

    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(
                    message="永成新材生产哪些型号的碳纤维产品，分别有哪些牌号",
                    kb_id="kb1",
                    stream=True,
                ),
                answer_service=_GradeTableAnswerService(),
                question_decomposer=_Decomp(),
            )
        ]

    events = asyncio.run(_run())
    answer = "".join(e.content for e in events if isinstance(e, AnswerDeltaEvent))
    assert _Decomp.called is False  # enumeration bypasses decomposition
    assert "问题1：" not in answer  # single unlabeled table
    assert "| 型号 | 牌号 |" in answer


def test_single_question_without_decomposer_is_unlabeled():
    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="永成新材有哪些型号的产品", kb_id="kb1", stream=True),
                answer_service=_MappedAnswerService(),
            )
        ]

    events = asyncio.run(_run())
    answer = "".join(e.content for e in events if isinstance(e, AnswerDeltaEvent))
    assert "问题1：" not in answer


class _CapturingGenerator:
    def __init__(self) -> None:
        self.prompt: str | None = None

    def generate(self, prompt, _evidence):
        self.prompt = prompt
        return "captured"


class _DocAnswerService:
    def answer(self, query: str, kb_id: str, *, company: str | None = None) -> AnswerResult:
        return AnswerResult(answer="empty doc", evidence=EvidencePack(query=query), refused=True)


def _mixed_history():
    entries = [
        _round("valid-01"),
        _round("valid-02"),
        _round("valid-03"),
        _round("hello-greeting", user_text="你好"),
        _round("valid-04"),
        _round("valid-05"),
        _round("zaima-greeting", user_text="在吗"),
        _round("valid-06"),
        _round("valid-07"),
        _round("hi-greeting", user_text="hi"),
        _round("valid-08"),
        _round("hey-greeting", user_text="hey"),
    ]
    return [turn for pair in entries for turn in pair]


def _round(label: str, *, user_text: str | None = None):
    return [
        ChatTurn(role="user", content=user_text or f"{label} question"),
        ChatTurn(role="assistant", content=f"{label} answer"),
    ]
