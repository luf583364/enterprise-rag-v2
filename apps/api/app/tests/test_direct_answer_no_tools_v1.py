from __future__ import annotations

import asyncio

import pytest

from app.application.chat_service import run_chat_stream
from app.application.goal_routing_service import GoalRoutingResult
from app.application.legacy_execution_intent_adapter import LegacyExecutionIntentAdapter
from app.application.route_plan_service import RoutePlanService
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan import GoalSpec, ScopeIntent
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, CitationsEvent, RetrievalEvent, RouteEvent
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


@pytest.mark.parametrize("query", ["你好", "解释一下牛顿第一定律"])
def test_direct_answer_calls_only_the_plain_generator(monkeypatch, query: str) -> None:
    monkeypatch.setattr("app.application.chat_service._shared_context_tool_enabled", lambda: True)
    monkeypatch.setattr(
        "app.application.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )
    generator = _CountingGenerator()
    planned = _direct_answer_plan(query)

    events = asyncio.run(
        _collect(
            ChatRequest(message=query, workspace_mode="business", kb_id="kb-default"),
            query_envelope=_env("request-1"),
            route_plan_service=_FixedRoutePlanService(planned),
            legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
                _validator(), clock=lambda: NOW
            ),
            generator=generator,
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
    assert "这是本轮的执行策略，不代表整个系统缺少这些能力" in generator.prompts[0]
    assert "不得声称自己无法调用知识库、数据库或读取文件" in generator.prompts[0]
    assert "用户主动上传到当前会话的受支持文件" in generator.prompts[0]
    assert "不能任意读取用户设备、未上传文件或未授权的外部位置" in generator.prompts[0]
    assert retrieval.planner == "direct_answer_no_tools"
    assert retrieval.table_fact_hits == retrieval.vector_hits == retrieval.rerank_hits == 0
    assert citations.items == []
    assert answer == "这是一次不调用业务工具的直接回答。"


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
