from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import yaml
import pytest

from app.application.conversation.chat_service import run_chat_stream
from app.application.conversation.legacy_execution_intent_adapter import (
    LegacyExecutionIntentAdapter,
)
from app.core import config
from app.core.config import FeatureFlags
from app.domain.context.agent import ConversationQueryAgent
from app.domain.context.current_time import render_current_time_reply
from app.schemas.chat import ChatRequest, ChatTurn
from app.schemas.events import AnswerDeltaEvent, ErrorEvent
from app.tests.test_direct_answer_no_tools_v1 import (
    _CountingGenerator,
    _FixedRoutePlanService,
    _ForbiddenAnswerService,
    _ForbiddenBusinessService,
    _ForbiddenDbService,
    _direct_answer_plan,
    _enable_direct_context,
)
from app.tests.test_route_plan_fixtures import NOW, _env, _validator
from app.tests._configuration_surface_fixtures import configuration_surface_path


@pytest.mark.parametrize(
    "query",
    [
        "换个话题，只回答当前年份的四位数字。",
        "按当前日期写一个通用提醒，不查询企业资料。",
    ],
)
def test_ordinary_model_prompt_has_frozen_server_time_without_replacing_user_intent(
    monkeypatch, query
):
    _enable_direct_context(monkeypatch)
    generator = _CountingGenerator()
    envelope = _env("request-1")
    asyncio.run(
        _collect(
            ChatRequest(message=query),
            query_envelope=envelope,
            route_plan_service=_FixedRoutePlanService(_direct_answer_plan(query)),
            legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
                _validator(), clock=lambda: NOW
            ),
            generator=generator,
            answer_service=_ForbiddenAnswerService(),
            db_service=_ForbiddenDbService(),
            business_service=_ForbiddenBusinessService(),
        )
    )
    assert generator.calls == 1 and generator.evidence_sizes == [0]
    assert envelope.request_context.received_at.isoformat() in generator.prompts[0]
    assert envelope.query_input.timezone in generator.prompts[0]
    assert generator.prompts[0].endswith(f"user: {query}")


def test_current_time_reply_uses_request_time_in_shanghai_across_midnight() -> None:
    reply = render_current_time_reply(
        "今天是几号啊？",
        received_at=datetime(2026, 7, 20, 16, 5, tzinfo=UTC),
    )

    assert reply == "今天是2026年7月21日，星期二（中国标准时间）。"


def test_current_time_reply_does_not_claim_business_queries() -> None:
    assert (
        render_current_time_reply(
            "查询今天的订单数量",
            received_at=datetime(2026, 7, 20, 16, 5, tzinfo=UTC),
        )
        is None
    )


def test_current_time_direct_answer_bypasses_model_with_request_timestamp(monkeypatch) -> None:
    monkeypatch.setenv("FF_V2_CURRENT_TIME_DIRECT_ANSWER_V1", "true")
    monkeypatch.setattr(
        "app.application.conversation.chat_service._shared_context_tool_enabled", lambda: True
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )
    config.get_settings.cache_clear()
    generator = _CountingGenerator()
    planned = _direct_answer_plan("今天是几号啊")

    events = asyncio.run(
        _collect(
            ChatRequest(message="今天是几号啊", workspace_mode="business", kb_id="kb-default"),
            query_envelope=_env("request-1"),
            route_plan_service=_FixedRoutePlanService(planned),
            legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
                _validator(), clock=lambda: NOW
            ),
            generator=generator,
        )
    )

    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    assert answer == "今天是2026年7月21日，星期二（中国标准时间）。"
    assert generator.calls == 0


def test_current_time_direct_answer_rolls_back_to_plain_chat_when_disabled(monkeypatch) -> None:
    monkeypatch.setenv("FF_V2_CURRENT_TIME_DIRECT_ANSWER_V1", "false")
    monkeypatch.setattr(
        "app.application.conversation.chat_service._shared_context_tool_enabled", lambda: True
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_service._conversation_memory_actions_enabled",
        lambda: True,
    )
    config.get_settings.cache_clear()
    generator = _CountingGenerator()
    planned = _direct_answer_plan("今天是几号啊")

    asyncio.run(
        _collect(
            ChatRequest(message="今天是几号啊", workspace_mode="business", kb_id="kb-default"),
            query_envelope=_env("request-1"),
            route_plan_service=_FixedRoutePlanService(planned),
            legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
                _validator(), clock=lambda: NOW
            ),
            generator=generator,
        )
    )

    assert generator.calls == 1


def test_clock_shortcut_does_not_replace_current_feedback_requirements(monkeypatch) -> None:
    _enable_direct_context(monkeypatch)
    monkeypatch.setenv("FF_V2_CURRENT_TIME_DIRECT_ANSWER_V1", "true")
    config.get_settings.cache_clear()
    previous = "今天是几号啊？"
    current = "只用四位数字回答年份，这个答案准确吗？"
    history = [
        ChatTurn(role="user", content=previous),
        ChatTurn(role="assistant", content="今天是2026年7月21日，星期二（中国标准时间）。"),
    ]
    plan = ConversationQueryAgent().plan(current, history, history)
    assert plan.conversation_action == "verify_previous_answer"
    assert plan.effective_query == previous
    generator = _CountingGenerator()
    events = asyncio.run(
        _collect(
            ChatRequest(message=current, history=history),
            query_plan_override=plan,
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
    assert previous in generator.prompts[0]
    assert generator.prompts[0].endswith(f"user: {current}")


def test_current_time_flag_defaults_off_and_configuration_surfaces_are_synced() -> None:
    assert FeatureFlags(_env_file=None).current_time_direct_answer_v1 is False
    root = Path(__file__).resolve().parents[4]
    example_env = (root / ".env.example").read_text(encoding="utf-8")
    local_env = (configuration_surface_path(root, ".env")).read_text(encoding="utf-8")
    example_yaml = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )
    local_yaml = yaml.safe_load(
        (configuration_surface_path(root, "apps/api/config/application.local.yaml")).read_text(
            encoding="utf-8"
        )
    )

    assert "FF_V2_CURRENT_TIME_DIRECT_ANSWER_V1=false" in example_env
    assert "FF_V2_CURRENT_TIME_DIRECT_ANSWER_V1=true" in local_env
    assert example_yaml["feature_flags"]["current_time_direct_answer_v1"] is False
    assert local_yaml["feature_flags"]["current_time_direct_answer_v1"] is True


async def _collect(request: ChatRequest, **kwargs) -> list:
    return [event async for event in run_chat_stream(request, **kwargs)]
