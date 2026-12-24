from __future__ import annotations

import asyncio

import pytest

from app.application.conversation.chat_service import run_chat_stream
from app.application.query_routing.goal_routing_service import GoalRoutingResult
from app.application.conversation.legacy_execution_intent_adapter import (
    LegacyExecutionIntentAdapter,
)
from app.application.query_routing.route_plan_service import RoutePlanService
from app.domain.context.query_plan import QueryPlan
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan import GoalSpec, ScopeIntent
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.network_policy.errors import EgressPolicyDenied
from app.infrastructure.llm.generator import LLMGenerationError
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.schemas.chat import ChatRequest
from app.schemas.events import (
    AnswerDeltaEvent,
    CitationsEvent,
    DoneEvent,
    ErrorEvent,
    RetrievalEvent,
    RouteEvent,
    sse,
)
from app.tests.test_route_plan_fixtures import (
    NOW,
    _FakeGoalRouting,
    _env,
    _packet,
    _validator,
)


class _CountingGenerator:
    def __init__(self) -> None:
        self.calls = 0
        self.evidence_sizes: list[int] = []
        self.prompts: list[str] = []

    def stream_generate(self, prompt, evidence):
        self.calls += 1
        self.evidence_sizes.append(len(evidence.items))
        self.prompts.append(prompt)
        yield "这是一次不调用业务工具的直接回答。"


class _ForbiddenAnswerService:
    def answer(self, *_args, **_kwargs):
        raise AssertionError("knowledge retrieval must not run")


class _ForbiddenDbService:
    def query(self, *_args, **_kwargs):
        raise AssertionError("database must not run")


class _ForbiddenBusinessService:
    def stream(self, *_args, **_kwargs):
        raise AssertionError("business analysis must not run")


class _ForbiddenResourceRouting:
    def select(self, *_args, **_kwargs):
        raise AssertionError("authorized resource routing must not run")

    def bind_answer_service(self, *_args, **_kwargs):
        raise AssertionError("knowledge service binding must not run")


class _ForbiddenDocumentRuntime:
    def run(self, *_args, **_kwargs):
        raise AssertionError("document RAG must not run")


@pytest.mark.parametrize(
    "query",
    [
        "你好",
        "解释一下牛顿第一定律",
        "给我20条提高办公效率的通用建议",
        "给我5条会议建议，用表格展示",
    ],
)
def test_direct_answer_calls_only_the_plain_generator(monkeypatch, tmp_path, query: str) -> None:
    monkeypatch.setattr(
        "app.application.conversation.chat_service._shared_context_tool_enabled", lambda: True
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )
    generator = _CountingGenerator()
    planned = _direct_answer_plan(query)
    sink = JsonlSink(tmp_path)

    events = asyncio.run(
        _collect(
            ChatRequest(message=query, workspace_mode="business", kb_id="kb-default"),
            query_envelope=_env("request-1"),
            route_plan_service=_FixedRoutePlanService(planned),
            legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
                _validator(), clock=lambda: NOW
            ),
            generator=generator,
            observability_sink=sink,
            answer_service=_ForbiddenAnswerService(),
            db_service=_ForbiddenDbService(),
            business_service=_ForbiddenBusinessService(),
            authorized_resource_routing_service=_ForbiddenResourceRouting(),
            document_rag_primary_runtime=_ForbiddenDocumentRuntime(),
        )
    )

    route = next(event for event in events if isinstance(event, RouteEvent))
    retrieval = next(event for event in events if isinstance(event, RetrievalEvent))
    citations = next(event for event in events if isinstance(event, CitationsEvent))
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))

    assert route.route == "chat"
    assert "DIRECT_ANSWER_NO_TOOLS" in route.reason
    assert route.flags["retrieval_skipped"] is True
    assert generator.calls == 1
    assert generator.evidence_sizes == [0]
    assert len(generator.prompts) == 1
    assert query in generator.prompts[0]
    assert "这是本轮的执行策略，不代表整个系统缺少这些能力" in generator.prompts[0]
    assert "不得声称自己无法调用知识库、数据库或读取文件" in generator.prompts[0]
    assert "用户主动上传到当前会话的受支持文件" in generator.prompts[0]
    assert "不能任意读取用户设备、未上传文件或未授权的外部位置" in generator.prompts[0]
    assert retrieval.planner == "direct_answer_no_tools"
    assert retrieval.table_fact_hits == retrieval.vector_hits == retrieval.rerank_hits == 0
    assert citations.items == []
    assert answer == "这是一次不调用业务工具的直接回答。"
    (record,) = sink.read_queries()
    assert not record.retrieval_invoked and not record.execution_invoked


@pytest.mark.parametrize(
    "query, conversation_action",
    [
        ("你刚才列举了多少条办公建议？只回答数量。", "verify_previous_answer"),
        ("把刚才的建议概括成3点。", "continue_topic"),
        ("刚才的建议不够简洁，请只保留5条。", "correct_previous_answer"),
    ],
)
def test_direct_answer_preserves_current_request_after_context_rewrite(
    monkeypatch, query, conversation_action
):
    _enable_direct_context(monkeypatch)
    previous = "给我20条提高办公效率的建议"
    generator = _CountingGenerator()
    events = asyncio.run(
        _collect(
            ChatRequest(
                message=query,
                history=[
                    {"role": "user", "content": previous},
                    {"role": "assistant", "content": "1. 列任务。2. 明确优先级。"},
                ],
            ),
            query_plan_override=QueryPlan(
                raw_query=query,
                action="rewrite",
                relation_type="recent_context_followup",
                conversation_action=conversation_action,
                effective_query=previous,
                history_scope="recent",
            ),
            query_envelope=_env("request-1"),
            route_plan_service=_FixedRoutePlanService(_direct_answer_plan(previous)),
            legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
                _validator(), clock=lambda: NOW
            ),
            generator=generator,
            answer_service=_ForbiddenAnswerService(),
            db_service=_ForbiddenDbService(),
            business_service=_ForbiddenBusinessService(),
        )
    )

    assert not any(isinstance(event, ErrorEvent) for event in events)
    assert generator.calls == 1
    assert generator.evidence_sizes == [0]
    prompt = generator.prompts[0]
    assert previous in prompt
    assert prompt.endswith(f"user: {query}")
    assert "以用户本轮原文的要求为准" in prompt


class _InterruptedGenerator:
    def __init__(self, *, emit_partial=False):
        self.emit_partial = emit_partial
        self.calls = 0

    def stream_generate(self, *_args):
        self.calls += 1
        if self.emit_partial:
            yield "synthetic permitted partial"
        raise LLMGenerationError("MODEL_STREAM_INCOMPLETE") from RuntimeError(
            "SYNTHETIC_PRIVATE_PROVIDER_DETAIL"
        )


def _enable_direct_context(monkeypatch):
    monkeypatch.setattr(
        "app.application.conversation.chat_service._shared_context_tool_enabled", lambda: True
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )


def _direct_stream(request, generator, **kwargs):
    return run_chat_stream(
        request,
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(_direct_answer_plan(request.message)),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(),
            clock=lambda: NOW,
        ),
        generator=generator,
        answer_service=_ForbiddenAnswerService(),
        db_service=_ForbiddenDbService(),
        business_service=_ForbiddenBusinessService(),
        **kwargs,
    )


@pytest.mark.parametrize(
    "query",
    [
        "你是谁",
        "你好，你是谁啊？",
        "介绍一下自己吧",
        "请介绍一下你自己。",
        "你叫什么名字？",
        "你都能做什么？",
        "您能帮我做些什么？",
        "你是谁？你有哪些功能？",
    ],
)
def test_assistant_introduction_uses_a_fixed_reply(monkeypatch, query):
    _enable_direct_context(monkeypatch)
    generator = _CountingGenerator()

    async def collect():
        return [event async for event in _direct_stream(ChatRequest(message=query), generator)]

    events = asyncio.run(collect())
    answer = "".join(e.content for e in events if isinstance(e, AnswerDeltaEvent))
    assert answer.startswith("我是东华能源的专属智能助手。")
    assert generator.calls == 0
    assert isinstance(events[-1], DoneEvent) and not any(isinstance(e, ErrorEvent) for e in events)


@pytest.mark.parametrize(
    "query",
    [
        "我是谁？",
        "你是什么模型？",
        "你能查物流吗？",
        "你是谁？再查一下上个月的销售额。",
        "请介绍一下东华能源。",
        "把“你是谁”翻译成英文。",
        "请用一句话介绍你自己。",
    ],
)
def test_specific_or_quoted_request_is_not_replaced_by_the_introduction(monkeypatch, query):
    _enable_direct_context(monkeypatch)
    generator = _CountingGenerator()

    async def collect():
        return [event async for event in _direct_stream(ChatRequest(message=query), generator)]

    events = asyncio.run(collect())
    assert generator.calls == 1 and generator.prompts[0].endswith(f"user: {query}")
    assert not any(isinstance(e, ErrorEvent) for e in events)


@pytest.mark.parametrize("emit_partial", [False, True])
def test_direct_stream_failure_is_typed_before_done_without_failure_text_deltas(
    monkeypatch,
    emit_partial,
    caplog,
):
    _enable_direct_context(monkeypatch)
    generator = _InterruptedGenerator(emit_partial=emit_partial)

    async def collect():
        return [event async for event in _direct_stream(ChatRequest(message="你好"), generator)]

    events = asyncio.run(collect())
    (error,) = [event for event in events if isinstance(event, ErrorEvent)]
    assert generator.calls == 1
    assert error.code == "chat_pipeline_error"
    assert isinstance(events[-1], DoneEvent)
    assert events.index(error) < len(events) - 1
    assert not any(
        isinstance(event, AnswerDeltaEvent) for event in events[events.index(error) + 1 :]
    )
    assert [event.content for event in events if isinstance(event, AnswerDeltaEvent)] == (
        ["synthetic permitted partial"] if emit_partial else []
    )
    assert "SYNTHETIC_PRIVATE_PROVIDER_DETAIL" not in "".join(sse(event) for event in events)
    assert "SYNTHETIC_PRIVATE_PROVIDER_DETAIL" not in caplog.text
    records = [record for record in caplog.records if "chat pipeline failed" in record.message]
    assert len(records) == 1
    assert records[0].exc_info is None
    assert "error_type=LLMGenerationError" in records[0].message


@pytest.mark.parametrize("code", ["egress_source_denied", "network_context_changed"])
def test_direct_generate_keeps_policy_denial_as_a_safe_error(monkeypatch, tmp_path, code):
    _enable_direct_context(monkeypatch)

    class Denied:
        calls = 0

        def generate(self, *_args):
            self.calls += 1
            raise EgressPolicyDenied(code)

    generator = Denied()
    sink = JsonlSink(tmp_path)

    async def collect():
        return [
            event
            async for event in _direct_stream(
                ChatRequest(message="你好"), generator, observability_sink=sink
            )
        ]

    events = asyncio.run(collect())
    (error,) = [event for event in events if isinstance(event, ErrorEvent)]
    assert generator.calls == 1
    assert error.code == code
    if code == "network_context_changed":
        assert "回答方式或模型配置已变化" in error.message
    assert not any(isinstance(event, AnswerDeltaEvent) for event in events)
    assert isinstance(events[-1], DoneEvent)
    assert events.index(error) < len(events) - 1
    (record,) = sink.read_queries()
    assert record.terminal_stage == "authorization"
    assert record.disposition == "reject"


def test_direct_stream_failure_never_persists_a_complete_assistant(tmp_path, monkeypatch):
    from app.application.conversation.server_memory_service import ServerMemoryService
    from app.core.config import Settings
    from app.tests.test_server_memory_primary import _enable_memory_flags, _service

    _enable_memory_flags(monkeypatch)
    _enable_direct_context(monkeypatch)
    sessions = _service(tmp_path)
    sessions.create_session(session_type="qa", title="Synthetic", session_id="session-1")
    memory = ServerMemoryService(
        sessions,
        Settings(server_session_memory_mode="primary", _env_file=None),
    )
    prepared = memory.prepare(
        ChatRequest(
            message="你好",
            session_id="session-1",
            client_correlation_id="synthetic-failed",
            expected_session_revision=0,
        )
    )
    generator = _InterruptedGenerator(emit_partial=True)

    async def collect():
        return [
            event
            async for event in memory.wrap_stream(
                _direct_stream(prepared.request, generator),
                prepared,
                retrieval_progress_text="progress",
            )
        ]

    events = asyncio.run(collect())
    assert generator.calls == 1
    assert any(isinstance(event, ErrorEvent) for event in events)
    assert isinstance(events[-1], DoneEvent)
    messages = sessions.list_messages("session-1")
    assert len(messages) == 1 and messages[0].role == "user"
    assert messages[0].delivery_status == "failed"
    assert messages[0].error_code == "chat_pipeline_error"
    assert not sessions.turn_state("session-1").active


class _FixedRoutePlanService:
    def __init__(self, result) -> None:
        self._result = result

    def plan(self, **_kwargs):
        return self._result


async def _collect(request: ChatRequest, **kwargs) -> list:
    return [event async for event in run_chat_stream(request, **kwargs)]


def _direct_answer_plan(query: str):
    goal = GoalSpec(
        goal_id="goal-social",
        ordinal=1,
        domain="conversation",
        goal_type="conversation.social_reply",
        objective="直接回答，不调用业务工具",
        standalone_query=query,
        evidence_requirements=(),
        confidence=0.99,
    )
    grant = AuthorizedScopeGrant(
        grant_id="grant-request-1",
        request_id="request-1",
        trace_id="request-1",
        actor_id="actor-1",
        role="analyst",
        workspace="conversation",
        capability_registry_version="cap-v1",
        data_profile_version="profile-v1",
        source_binding_version="binding-v1",
        requested_goal_types=("conversation.social_reply",),
        authorized_goal_types=("conversation.social_reply",),
        authorized_capability_ids=(),
        authorized_source_ids=(),
        scope_outcome="full",
        issued_at=NOW,
        expires_at=NOW.replace(hour=2),
    )
    routed = GoalRoutingResult(
        status="proceed",
        handling_action="direct_answer_no_tools",
        goals=(goal,),
        scope_intent=ScopeIntent(
            requested_resource_refs=RequestedResources(),
            derivation="llm_candidate",
        ),
        grant=grant,
        reason_codes=("DIRECT_ANSWER_NO_TOOLS",),
    )
    return RoutePlanService(
        goal_routing=_FakeGoalRouting(routed),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet(query, "request-1"), envelope=_env("request-1"))
