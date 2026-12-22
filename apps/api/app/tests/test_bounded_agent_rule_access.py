"""Composed run guards revalidate pinned rules without listing every monthly metric."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.api import bounded_agent as api
from app.application.orchestration import bounded_agent_online as online
from app.infrastructure.storage.bounded_agent_runs import (
    LEGACY_RUNNER,
    SUPERVISOR_RUNNER,
    AgentRunStore,
)
from app.schemas.events import AnswerDeltaEvent, DoneEvent
from app.tests.test_bounded_chat_agent import Adapter, request


@pytest.fixture
def anyio_backend():
    return "asyncio"


def _compose(tmp_path, monkeypatch, runner):
    chat = request()
    store = AgentRunStore(tmp_path / "runs")
    state, _ = store.bind("owner", chat, 300, runner_id=runner)
    principal = SimpleNamespace(session_id="test-session", user_id="owner")
    actor = SimpleNamespace(
        authorization_revision=1,
        has_capability=lambda capability: capability == "business.analytics.execute",
    )
    session = SimpleNamespace(revoked_at=None, expires_at=datetime.now(UTC) + timedelta(days=1))
    identities = SimpleNamespace(
        store=SimpleNamespace(get_session=lambda _: session),
        authorization=SimpleNamespace(resolve=lambda _: actor),
    )
    settings = SimpleNamespace(flags=SimpleNamespace(bounded_supervisor_stop_v1=False))
    monkeypatch.setattr(
        online, "sessions", lambda *_: SimpleNamespace(current_revision=lambda _: 0)
    )
    monkeypatch.setattr(api, "get_identity_service", lambda _: identities)
    monkeypatch.setattr(api, "get_settings", lambda: settings)
    rule = SimpleNamespace(
        rule_id="sales_order_count",
        metric_id="sales_order_count",
        display_name="订单数",
        can_execute=True,
        definition_hash="a" * 64,
    )
    rules = SimpleNamespace(
        list_rules=Mock(return_value=[rule]), require_query=Mock(return_value=rule)
    )
    agent = api.build_agent(
        (store, state["run_id"]),
        chat,
        principal,
        SimpleNamespace(data_query_rule_service=rules),
        settings,
        SimpleNamespace(bind_agent_attachment=lambda _: None),
    )
    return agent, rules, rule, settings.flags


def test_supervisor_rechecks_bound_rule_and_stop_without_enumerating_catalog(tmp_path, monkeypatch):
    agent, rules, rule, flags = _compose(tmp_path, monkeypatch, SUPERVISOR_RUNNER)
    agent.store.update(agent.run_id, rules={rule.rule_id: rule.definition_hash})
    reads = Mock(wraps=agent.store.read)
    monkeypatch.setattr(agent.store, "read", reads)
    for _ in range(20):
        agent.check()
    # One live-state read and one independent authorization snapshot per check.
    assert reads.call_count == 40
    assert rules.require_query.call_count == 20
    assert rules.list_rules.call_count == 0

    flags.bounded_supervisor_stop_v1 = True
    with pytest.raises(HTTPException) as stopped:
        agent.check()
    assert stopped.value.detail == "agent_supervisor_stopped"
    flags.bounded_supervisor_stop_v1 = False
    rule.definition_hash = "b" * 64
    with pytest.raises(HTTPException) as changed:
        agent.check()
    assert changed.value.detail == "agent_rule_changed"


@pytest.mark.anyio
async def test_legacy_lists_only_for_prompt_and_rechecks_catalog_before_query(
    tmp_path, monkeypatch
):
    agent, rules, rule, _ = _compose(tmp_path, monkeypatch, LEGACY_RUNNER)
    rules.list_rules.side_effect = lambda **_: [rule] if rules.list_rules.call_count == 1 else []
    adapter = Adapter(
        [
            (
                "fixed_monthly_query",
                {
                    "rule_id": rule.rule_id,
                    "period_start": "2025-01-01",
                    "period_end_exclusive": "2025-02-01",
                },
            ),
            (None, {"content": "当前没有可执行的查询。"}),
        ]
    )

    async def governed(*args, **kwargs):
        yield AnswerDeltaEvent(content="当前没有可执行的查询。")
        yield DoneEvent(request_id=kwargs["request_id_override"], latency_ms=0)

    events = [
        event
        async for event in agent.stream(
            request(),
            runtime=SimpleNamespace(resolve=lambda *_: adapter),
            sources=None,
            legacy=governed,
            request_id_override="test-rule-catalog",
        )
    ]
    assert rules.list_rules.call_count == 2
    assert rule.display_name in adapter.inputs[0]["messages"][0]["content"]
    result = next(message for message in adapter.inputs[1]["messages"] if message["role"] == "tool")
    assert json.loads(result["content"])["reason_code"] == "AGENT_QUERY_NOT_AVAILABLE"
    rules.require_query.assert_not_called()
    assert [event for event in events if event.type == "error"] == []
