"""Supervisor -> actual Routing/Execution/Evidence/Analysis/Delivery, synthetic SQL."""

from functools import partial
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

pytest.importorskip("deepagents", reason="requires the pinned Supervisor environment")

from app.application.conversation.chat_service import run_chat_stream
from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
from app.domain.agent_run.understanding import SubjectMentionV1
from app.domain.db.lf_order_detail import DETAIL_GOAL_RULES, SALES_DETAIL, SHIPMENT_DETAIL
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.query_envelope import RequestedResources
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore, SUPERVISOR_RUNNER
from app.schemas.chat import ChatRequest
from app.tests import test_multi_goal_route_entry_v1 as entry
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_bounded_chat_agent import Adapter
from app.tests.test_lf_order_detail import facts
from app.tests.test_lf_detail_chat import synthetic_detail_runtime
from app.tests.test_multi_goal_scope_issuance import _query_context
from app.tests.test_route_plan_cutover import _answer_text, _enable_shared_context


@pytest.mark.anyio
@pytest.mark.parametrize(
    "scenario",
    [
        "matched",
        "empty_sales",
        "failed_logistics",
        "revoked_at_delivery",
        "simple",
        "repeated_sales",
        "out_of_order",
        "resume_after_sales",
        "resume_source_changed",
        "resume_permission_denied",
        "named_specialists",
        "named_no_progress",
    ],
)
async def test_supervisor_one_plan_sales_receipt_drives_logistics(
    tmp_path, monkeypatch, facts, scenario
):
    parts = [("查测试买方2025年6月的销售订单", "business.customer_orders")]
    if scenario != "simple":
        parts.append(("逐单列出这些订单关联的运单，保留没有匹配的订单", "business.order_shipments"))
    candidate, envelope, packet = _query_context(tuple(parts))
    goals = list(candidate.goal_candidates)
    goals[0] = goals[0].model_copy(
        update={
            "subject_mentions": (SubjectMentionV1(subject_id="buyer", label="测试买方"),),
        }
    )
    if len(goals) > 1:
        goals[1] = goals[1].model_copy(
            update={"depends_on_candidate_ids": (goals[0].candidate_id,)}
        )
    candidate = candidate.model_copy(update={"goal_candidates": tuple(goals)})
    envelope = envelope.model_copy(
        update={"requested_resources": RequestedResources(selection_mode="auto")}
    )
    monkeypatch.setattr(entry, "_case", lambda: (candidate, envelope, packet))
    registry = GoalRegistry(
        registry_version="fixture-detail.v1",
        goals=tuple(
            GoalDefinition(
                goal_type=goal_type,
                domain="business",
                required_evidence_kinds=("business_record",),
                allowed_evidence_kinds=("business_record",),
                blocking_slot_types=("time_scope",) if rule == SALES_DETAIL else (),
            )
            for goal_type, rule in DETAIL_GOAL_RULES.items()
        ),
    )
    monkeypatch.setattr(entry, "_GOAL_REGISTRY", registry)
    routing, plans, _, _, _, _ = entry._runtime(tmp_path, enabled=True)
    plans._multi_goal_execution_enabled = True
    if scenario == "empty_sales":
        facts.execute("DELETE FROM DISSUSER.LF_CESHI")
    runtime, reader, calls = synthetic_detail_runtime(facts, routing, monkeypatch, NOW, scenario)
    _enable_shared_context(monkeypatch)
    import app.application.conversation.chat_service as chat_service

    if scenario == "matched":
        from app.application.orchestration import bounded_chat_agent

        settings = chat_service.get_settings()
        enabled = settings.model_copy(
            update={"flags": settings.flags.model_copy(update={"execution_progress_sse_v1": True})}
        )
        monkeypatch.setattr(chat_service, "get_settings", lambda: enabled)
        monkeypatch.setattr(bounded_chat_agent, "get_settings", lambda: enabled)
    monkeypatch.setattr(chat_service, "LineageProjection", lambda **kwargs: None)
    monkeypatch.setattr(chat_service, "_record_lineage", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        "app.application.orchestration.supervisor_task_plan.datetime",
        chat_service.datetime,
    )
    routing_calls, memory_calls = [], []
    monkeypatch.setattr(
        chat_service.ConversationContextTool,
        "build_packet",
        lambda self, **kwargs: memory_calls.append(kwargs) or packet,
    )
    original_plan = plans.plan

    def counted_plan(**kwargs):
        routing_calls.append(kwargs)
        return original_plan(**kwargs)

    monkeypatch.setattr(plans, "plan", counted_plan)
    chat = ChatRequest(
        message=packet.envelope.raw_query,
        session_id=envelope.conversation_context.conversation_session_id,
        client_correlation_id="supervisor-chain",
        expected_session_revision=0,
        execution_progress_version="execution-task-progress.v2",
    )
    store = AgentRunStore(tmp_path / "r")
    state, _ = store.bind(envelope.actor_context.actor_id, chat, 300, runner_id=SUPERVISOR_RUNNER)
    observations = []
    interrupted = False

    def selections():
        nonlocal interrupted
        yield "execute_plan_goals", {}
        if scenario == "out_of_order":
            original = store.read(state["run_id"])["supervisor_plan"]["planning"][
                "multi_goal_handoff"
            ]["route"]["goals"]
            shipment = next(
                goal["goal_id"]
                for goal in original
                if goal["goal_type"] == "business.order_shipments"
            )
            yield "execute_plan_goals", {"goal_ids": [shipment]}
        repeated = False
        selected = None
        while True:
            observation = json.loads(
                next(
                    message["content"]
                    for message in reversed(provider.inputs[-1]["messages"])
                    if message["role"] == "tool"
                )
            )
            observations.append(observation)
            if scenario == "named_no_progress" and observation["completed"]:
                for _ in range(2):
                    yield "task", {"subagent_type": "sales", "description": selected}
                raise AssertionError("unchanged repeated delegation should have stopped")
            if scenario.startswith("resume_") and observation["completed"] and not interrupted:
                interrupted = True
                yield None, RuntimeError("synthetic coordinator disconnect after sales")
                continue
            if scenario == "repeated_sales" and observation["completed"] and not repeated:
                repeated = True
                yield "execute_plan_goals", {"goal_ids": [selected]}
                continue
            ready = observation["ready_goals"]
            assert ready
            selected = ready[0]["goal_id"]
            if scenario in {"named_specialists", "named_no_progress"}:
                yield "task", {"subagent_type": ready[0]["specialist"], "description": selected}
            else:
                yield "execute_plan_goals", {"goal_ids": [selected]}

    provider = Adapter([] if scenario == "simple" else selections())
    legacy = partial(
        run_chat_stream,
        query_envelope=envelope,
        route_plan_service=plans,
        goal_orchestration_runtime=runtime,
        lf_detail_execution=reader,
    )
    agent = BoundedChatAgent(
        store=store,
        run_id=state["run_id"],
        runner_id=SUPERVISOR_RUNNER,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
    )
    events = [
        event
        async for event in agent.stream(
            chat,
            runtime=SimpleNamespace(resolve=lambda *_: provider),
            sources=None,
            legacy=legacy,
            query_envelope=envelope,
            request_id_override=envelope.request_context.request_id,
        )
    ]
    if scenario == "named_no_progress":
        operations = store.read(state["run_id"])["execution_progress"]["operations"]
        assert len([op for op in operations if op.get("actor") == "sales"]) == 1
        assert any(
            op.get("tool_name") == "task" and "复用此前" in (op["detail"] or "")
            for op in operations
        )
        assert [call.query_id for call in calls] == [SALES_DETAIL]
        assert len(provider.inputs) == 4
        assert any(event.type == "error" and event.code == "AGENT_NO_PROGRESS" for event in events)
        task_calls = [
            call for call in store.read(state["run_id"])["tool_calls"] if call["name"] == "task"
        ]
        assert [call["outcome"] for call in task_calls] == [
            "entered",
            "goals_ready",
            "returned",
            "reused",
        ]
        assert sum(event.type == "done" for event in events) == 1 and events[-1].type == "done"
        return
    if scenario.startswith("resume_"):
        assert [call.query_id for call in calls] == [SALES_DETAIL]
        assert any(event.type == "error" for event in events)
        saved = store.read(state["run_id"])["supervisor_goal_execution"]
        assert len(saved["results"]) == saved["used_calls"] == 1 and not saved["in_flight"]
        (tmp_path / "before-resume.json").write_text(
            json.dumps([event.model_dump(mode="json") for event in events], ensure_ascii=False),
            encoding="utf-8",
        )
        resumed_runtime, resumed_reader, resumed_calls = synthetic_detail_runtime(
            facts,
            routing,
            monkeypatch,
            NOW,
            "denied" if scenario == "resume_permission_denied" else None,
        )
        if scenario == "resume_source_changed":
            resumed_reader.closure.detail_source_versions = lambda *args: {"profile": "changed"}
        legacy = partial(
            run_chat_stream,
            query_envelope=envelope,
            route_plan_service=plans,
            goal_orchestration_runtime=resumed_runtime,
            lf_detail_execution=resumed_reader,
        )

        class ResumeAdapter(Adapter):
            def complete_tool_turn(self, payload, **kwargs):
                result = super().complete_tool_turn(payload, **kwargs)
                for call in result["choices"][0]["message"].get("tool_calls", ()):
                    call["id"] = "resumed-" + call["id"]
                return result

        provider = ResumeAdapter(selections())
        prior_state = store.read(state["run_id"])
        store.update(
            state["run_id"],
            resume=True,
            error=None,
            attempt=prior_state["attempt"] + 1,
            attempt_start=len(prior_state["events"]),
        )
        events = [
            event
            async for event in agent.stream(
                chat,
                runtime=SimpleNamespace(resolve=lambda *_: provider),
                sources=None,
                legacy=legacy,
                query_envelope=envelope,
                request_id_override=envelope.request_context.request_id,
            )
        ]
        (tmp_path / "after-resume.json").write_text(
            json.dumps([event.model_dump(mode="json") for event in events], ensure_ascii=False),
            encoding="utf-8",
        )
        calls.extend(resumed_calls)
        if scenario != "resume_after_sales":
            assert not resumed_calls
            statuses = [event.progress.status for event in events if event.type == "task_progress"]
            assert statuses[-1] == "refused" and "failed" not in statuses
            assert any(
                event.type == "route" and event.reason == "MULTI_GOAL_EXECUTION_REFUSED"
                for event in events
            )
            assert "WB01" not in _answer_text(events) and "2025-06-30" not in _answer_text(events)
            assert len(routing_calls) == len(memory_calls) == 1
            return
        assert not any(event.type == "error" for event in events)
        assert [call.query_id for call in resumed_calls] == [SHIPMENT_DETAIL]
        assert (
            store.read(state["run_id"])["supervisor_goal_execution"]["started_at"]
            == saved["started_at"]
        )
    answer = _answer_text(events).replace("\\-", "-")
    if scenario == "named_specialists":
        operations = store.read(state["run_id"])["execution_progress"]["operations"]
        by_id = {op["operation_id"]: op for op in operations}
        workers = [op for op in operations if op.get("actor") in {"sales", "logistics"}]
        assert [op["actor"] for op in workers] == ["sales", "logistics"]
        assert [op["tool_name"] for op in workers] == [SALES_DETAIL, SHIPMENT_DETAIL]
        assert all(op["status"] == "completed" and "执行回执" in op["detail"] for op in workers)
        assert all(by_id[op["parent_operation_id"]]["tool_name"] == "task" for op in workers)
    assert len(routing_calls) == len(memory_calls) == 1, [event.model_dump() for event in events]
    assert "supervisor_plan" in store.read(state["run_id"])
    assert sum(event.type == "done" for event in events) == 1 and events[-1].type == "done"
    if scenario in {"simple", "empty_sales"}:
        assert [call.query_id for call in calls] == [SALES_DETAIL], [
            event.model_dump() for event in events
        ]
        assert len(provider.inputs) == (0 if scenario == "simple" else 2)
        if scenario == "empty_sales":
            assert "没有符合条件的销售订单" in answer
    else:
        assert [call.query_id for call in calls] == [SALES_DETAIL, SHIPMENT_DETAIL]
        assert set(calls[1].params) >= {"A", "B"} and "C" not in calls[1].params
        if scenario in {
            "matched",
            "repeated_sales",
            "out_of_order",
            "resume_after_sales",
            "named_specialists",
        }:
            assert all(
                value in answer for value in ("WB01", "WB02", "未出库", "本次可见范围内无匹配")
            )
        elif scenario == "failed_logistics":
            assert "未能核实" in answer and "2025-06-30" in answer
        elif scenario == "revoked_at_delivery":
            assert "WB01" not in answer and "2025-06-01" not in answer
    if scenario != "simple":
        checkpoint = store.read(state["run_id"])["supervisor_goal_execution"]
        assert not checkpoint["in_flight"]
        assert checkpoint["used_calls"] == len(calls)
        if scenario == "named_specialists":
            delegated = [
                call
                for call in store.read(state["run_id"])["tool_calls"]
                if call["name"] == "task" and call["outcome"] == "returned"
            ]
            assert [call["arguments"]["subagent_type"] for call in delegated] == [
                "sales",
                "logistics",
            ]
            assert len(provider.inputs) == 3
        assert observations[0]["ready_goals"][0]["specialist"] == "sales"
        if scenario not in {"empty_sales"}:
            assert observations[1]["ready_goals"][0]["specialist"] == "logistics"
            assert observations[1]["completed"][0]["status"] == "ok"
        if scenario == "repeated_sales":
            assert len(provider.inputs) == 4
            assert any(
                call["name"] == "execute_plan_goals" and call["outcome"] == "reused"
                for call in store.read(state["run_id"])["tool_calls"]
            )
        if scenario == "out_of_order":
            assert len(provider.inputs) == 4
            assert observations[0]["status"] == "invalid_parameters"
            assert not observations[0]["completed"]
    if scenario == "matched":
        snapshot = store.read(state["run_id"])["execution_progress"]
        observed = [op["observation"] for op in snapshot["operations"] if op.get("observation")]
        assert [(obs["kind"], obs["count"]) for obs in observed] == [
            ("orders", 2),
            ("shipments", 2),
            ("matches", 1),
        ]
        assert observed[-1]["unmatched"] == 1
        assert any(
            "2025-06-01" in op["label"] and "2025-06-30" in op["label"]
            for op in snapshot["operations"]
        )
        assert "WB01" not in json.dumps(snapshot)
        assert any(op.get("record_only") for op in snapshot["operations"])
        assert not any(
            op.get("record_only") and op.get("observation") for op in snapshot["operations"]
        )
        from fastapi import HTTPException
        from app.api import bounded_agent as agent_api
        from app.application.orchestration import bounded_agent_online as online

        principal = SimpleNamespace(
            user_id=envelope.actor_context.actor_id, session_id="current-auth"
        )
        identities = SimpleNamespace(
            store=SimpleNamespace(
                get_session=lambda _: SimpleNamespace(
                    revoked_at=None, expires_at=datetime.now(UTC) + timedelta(hours=1)
                )
            ),
            authorization=SimpleNamespace(
                resolve=lambda _: SimpleNamespace(
                    authorization_revision=envelope.actor_context.authorization_revision
                )
            ),
        )
        container = SimpleNamespace(lf_order_detail_execution=reader)
        monkeypatch.setattr(
            online, "sessions", lambda *args: SimpleNamespace(current_revision=lambda _: 0)
        )
        monkeypatch.setattr(agent_api, "get_settings", lambda: SimpleNamespace())
        monkeypatch.setattr(agent_api, "get_container", lambda: container)
        monkeypatch.setattr(agent_api, "get_identity_service", lambda _: identities)
        monkeypatch.setattr(agent_api, "store_for", lambda _: store)
        for event in events:
            if event.type not in {"task_progress", "start"}:
                store.append(state["run_id"], event.model_dump(mode="json"))
        assert agent_api.get_run(state["run_id"], principal)["run_id"] == state["run_id"]
        history = agent_api.events(state["run_id"], principal=principal)
        with monkeypatch.context() as revoked:

            def deny(*args, **kwargs):
                raise PermissionError("synthetic rule revoked")

            revoked.setattr(reader.access, "require_detail", deny)
            with pytest.raises(HTTPException) as denied:
                agent_api.get_run(state["run_id"], principal)
            assert denied.value.status_code == 403
            protected_tail = "".join([chunk async for chunk in history.body_iterator])
            assert "WB01" not in protected_tail and "2025-06-30" not in protected_tail
            assert "agent_scope_changed" in protected_tail
        with monkeypatch.context() as changed:
            changed.setattr(
                reader.closure, "detail_source_versions", lambda *args: {"profile": "changed"}
            )
            with pytest.raises(HTTPException) as invalidated:
                agent_api.events(state["run_id"], principal=principal)
            assert invalidated.value.status_code == 409
        assert [call.query_id for call in calls] == [SALES_DETAIL, SHIPMENT_DETAIL]
