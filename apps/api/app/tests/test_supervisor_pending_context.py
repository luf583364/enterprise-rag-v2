"""Pending-reply context must survive planning, sealing and real chat execution."""

from dataclasses import replace

import pytest

from app.application.orchestration.supervisor_task_plan import SupervisorTaskPlanV1
from app.domain.query_routing.pending_state import PendingRouteResume
from app.infrastructure.persistence.sqlite_goal_continuation_store import (
    SqliteGoalContinuationStore,
)
from app.schemas.chat import ChatTurn
from app.tests.supervisor_delivery_evidence import read_chat_delivery
from app.tests.test_multi_goal_original_context_store import _Secrets
from app.tests.test_multi_goal_slot_continuation import _reply, _runtime
from app.tests.test_semantic_task_context import decision, proposal
from app.tests.test_supervisor_sales_http import (
    _events,
    chat_harness,
    configured,
    harness,
    online,
    provider,
    routed,
    sales_http,
)


@pytest.mark.parametrize(
    "action, reply",
    [
        ("supplement", "2024年1月"),
        ("new_question", "另外请算一下2024年3月的销售额。"),
        ("cancel", "不用了，取消查询。"),
    ],
)
def test_supervisor_binds_final_routing_context(sales_http, action, reply, monkeypatch):
    h, body, sales, model, scripted = sales_http
    # Bootstrap shares the same store between Routing and Execution for resumed goals.
    monkeypatch.setattr(
        h.container.goal_orchestration_runtime,
        "_goal_continuations",
        h.container.route_plan_service._goal_continuation_references,
    )
    first = "请帮我统计一下销售额。"
    body.update(message=first, workspace_mode="auto")
    model.tasks = iter([proposal(first, "business.descriptive_analysis", output="summary")])
    response = h.client.post("/api/chat", json=body)
    initial = read_chat_delivery(h, body, response)
    initial.require_completed()
    assert "时间" in initial.text and not sales
    (pending,) = (e["clarification"] for e in _events(response.text) if e.get("clarification"))
    body.update(
        message=reply,
        client_correlation_id="next-query",
        expected_session_revision=2,
        clarification_resume={
            name: pending[name] for name in ("resume_token", "pending_route_state_id")
        },
    )
    model.replies = iter([decision(action)])
    if action == "new_question":
        model.tasks = iter([proposal(reply, "business.descriptive_analysis", output="summary")])
    model.calls.clear()
    response = h.client.post("/api/chat", json=body)
    result = read_chat_delivery(h, body, response)
    run = online.store_for(h.settings).read(response.headers["x-agent-run-id"])
    plan = SupervisorTaskPlanV1.model_validate(run["supervisor_plan"])
    packet = plan.packet
    assert packet.envelope.raw_query == reply
    assert packet.envelope.request_id == plan.envelope.request_context.request_id
    assert not packet.selected_turns and not packet.recent_window and not packet.memory_summary
    assert not scripted.inputs
    assert "pending-reply-decision.v1" in model.calls[0]
    if action == "cancel":
        assert plan.planning.multi_goal_handoff is None
        assert plan.planning.plan.disposition == "reject"
        assert packet.query_plan.conversation_action == "new_question"
        assert "已取消" in result.text and not result.citations and not sales
        assert len(model.calls) == 1
        return
    result.require_completed()
    handoff = plan.planning.multi_goal_handoff
    assert handoff.packet == packet
    assert handoff.route.request_ref.context_packet_id == packet.context_packet_id
    if action == "new_question":
        assert handoff.previous_pending_state is None
        assert packet.query_plan.conversation_action == "new_question"
        assert packet.query_plan.history_scope == "none"
        assert first not in model.calls[-1]
        assert sales == [("sales_amount_total_by_month", ("2024-03-01", "2024-04-01"))]
        assert "955 CNY" in result.text
    else:
        assert len(model.calls) == 1
        assert handoff.previous_pending_state.pending_state_id == pending["pending_route_state_id"]
        assert sales == [("sales_amount_total_by_month", ("2024-01-01", "2024-02-01"))]
        assert "887 CNY" in result.text


def test_changed_continuation_context_cannot_be_sealed(tmp_path):
    service, _, _, _, sessions, envelope, packet = _runtime(tmp_path)
    service._multi_goal_execution_enabled = True
    service._goal_continuation_references = SqliteGoalContinuationStore(
        sessions, _Secrets(), enabled=True
    )
    first = service.plan(envelope=envelope, packet=packet)
    resume = PendingRouteResume(
        pending_route_state_id=first.clarification.pending_route_state_ref,
        resume_token=first.clarification.resume_token,
    )
    result = _reply(service, envelope, packet, first, request_id="req:resume", text="2021年")
    handoff = result.multi_goal_handoff
    assert result.status == "clarify" and handoff.previous_pending_state is not None
    preflight = packet.model_copy(
        update={
            "envelope": packet.envelope.model_copy(
                update={
                    "request_id": "req:resume",
                    "session_id": envelope.conversation_context.conversation_session_id,
                    "raw_query": "2021年",
                }
            )
        }
    )
    assert result.context_after_reply(preflight, resume) == handoff.packet
    for field in ("pending_route_state_id", "resume_token"):
        forged = resume.model_copy(update={field: "invalid-credential" * 2})
        with pytest.raises(ValueError, match="CONTINUATION_PACKET_MISMATCH"):
            result.context_after_reply(preflight, forged)
    for field in type(packet.envelope).model_fields:
        changed_envelope = handoff.packet.envelope.model_copy(update={field: "changed"})
        changed = replace(
            handoff, packet=handoff.packet.model_copy(update={"envelope": changed_envelope})
        )
        with pytest.raises(ValueError, match="CONTINUATION_PACKET_MISMATCH"):
            result.model_copy(update={"multi_goal_handoff": changed}).context_after_reply(
                preflight, resume
            )
    for field, value in (
        ("context_packet_id", "different-packet"),
        ("effective_query", "another request"),
        (
            "query_plan",
            handoff.packet.query_plan.model_copy(update={"conversation_action": "recall_user"}),
        ),
        (
            "query_plan",
            handoff.packet.query_plan.model_copy(update={"relation_type": "history_recall"}),
        ),
        ("recent_window", [ChatTurn(role="user", content="private")]),
        ("selected_turns", [ChatTurn(role="user", content="private")]),
        ("memory_summary", "private"),
    ):
        changed = replace(handoff, packet=handoff.packet.model_copy(update={field: value}))
        with pytest.raises(ValueError, match="CONTINUATION_PACKET_MISMATCH"):
            result.model_copy(update={"multi_goal_handoff": changed}).context_after_reply(
                preflight, resume
            )
