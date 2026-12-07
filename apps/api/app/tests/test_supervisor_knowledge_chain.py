import asyncio
import json
import traceback
from types import SimpleNamespace

import pytest

pytest.importorskip("deepagents", reason="requires the pinned Supervisor environment")

from app.application.conversation import chat_service
from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
from app.application.orchestration.knowledge_agent_exchange import KnowledgeAgentExchange
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore, SUPERVISOR_RUNNER
from app.tests.test_bounded_chat_agent import Adapter
from app.tests.test_knowledge_agent_materials import prepare, proposals, _chat
from app.tests.test_goal_feedback_knowledge_runtime import _setup, _Completion
from app.tests.test_route_plan_cutover import _answer_text
from app.schemas.chat import ChatRequest


@pytest.mark.anyio
async def test_client_sees_planning_while_supervisor_is_waiting_for_route(tmp_path, monkeypatch):
    from app.application.orchestration import bounded_agent_online as online
    from app.application.orchestration import bounded_chat_agent
    from app.application.delivery.sse import chat_event_stream

    handoff, _, _, request, _ = prepare(tmp_path, monkeypatch)
    request = request.model_copy(update={'execution_progress_version': 'execution-task-progress.v2'})
    monkeypatch.setattr(bounded_chat_agent, 'get_settings',
                        lambda: SimpleNamespace(flags=SimpleNamespace(execution_progress_sse_v1=True)))
    store = AgentRunStore(tmp_path / 'r')
    state, _ = store.bind(handoff.envelope.actor_context.actor_id, request, 300, runner_id=SUPERVISOR_RUNNER)
    run_id = state['run_id']
    agent = BoundedChatAgent(store=store, run_id=run_id, runner_id=SUPERVISOR_RUNNER,
        guard=lambda: [], query=None, read_sources=lambda: (), bind_sources=lambda _: None)
    routing, release = asyncio.Event(), asyncio.Event()

    async def hold_route(candidate, **kwargs):
        assert kwargs['supervisor_plan_consumer']
        routing.set()
        await release.wait()
        yield None  # The planner exits without admitting a plan.

    async def invoke():
        return chat_event_stream(agent.stream(request, runtime=SimpleNamespace(), sources=None,
            legacy=hold_route, query_envelope=handoff.envelope,
            request_id_override=handoff.envelope.request_context.request_id))

    authorize = lambda snapshot=None: store.read(run_id) if snapshot is None else snapshot
    sessions = SimpleNamespace(current_revision=lambda _: 0, fail_turn=lambda *args, **kwargs: None)
    task = online.JOBS[run_id] = asyncio.create_task(online.execute(store, run_id, invoke, authorize, sessions, False))
    reader = online.observe(store, run_id, authorize)
    try:
        await asyncio.wait_for(routing.wait(), timeout=10)
        assert 'event: start' in await anext(reader)
        frame = await anext(reader)
        progress = json.loads(frame.split('data: ', 1)[1])['progress']
        operation, = progress['operations']
        assert operation['label'] == '确认任务范围与计划' and operation['status'] == 'running'
        assert progress['supervisor_plan'] is None
    finally:
        release.set()
        await reader.aclose()
        await task
    events = store.read(run_id)['events']
    snapshots = [e['progress'] for e in events if e['type'] == 'task_progress']
    assert [p['sequence'] for p in snapshots] == sorted({p['sequence'] for p in snapshots})
    assert snapshots[-1]['operations'][0]['status'] == 'failed'
    assert [e['type'] for e in events[-2:]] == ['error', 'done']


@pytest.mark.anyio
@pytest.mark.parametrize("resume", [False, True])
@pytest.mark.parametrize("specialist", [False, True])
async def test_pinned_supervisor_knowledge_reaches_verified_answer_without_retrieval_replay(
    tmp_path, monkeypatch, resume, specialist,
):
    handoff, runtime, retrieval, request, completion = prepare(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "app.application.orchestration.supervisor_task_plan.datetime", chat_service.datetime,
    )
    memory_reads = []
    monkeypatch.setattr(
        chat_service.ConversationContextTool, "build_packet",
        lambda self, **kwargs: memory_reads.append(kwargs) or handoff.packet,
    )
    monkeypatch.setattr(chat_service, "LineageProjection", lambda **kwargs: None)
    monkeypatch.setattr(chat_service, "_record_lineage", lambda *args, **kwargs: None)
    store = AgentRunStore(tmp_path / "r")
    state, _ = store.bind(
        handoff.envelope.actor_context.actor_id, request, 300, runner_id=SUPERVISOR_RUNNER,
    )
    run_id = state["run_id"]

    async def legacy(candidate, **kwargs):
        try:
            async for event in _chat(
                handoff, runtime, completion, request=candidate, entry=chat_service.run_chat_stream,
                **kwargs,
            ):
                yield event
        except Exception:
            (tmp_path / "legacy-failure.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise

    def turns():
        yield "execute_plan_goals", {}
        observation = json.loads(next(
            item["content"] for item in reversed(adapter.inputs[-1]["messages"])
            if item["role"] == "tool"
        ))
        assert observation["ready_goals"][0]["specialist"] == "rag"
        assert not retrieval.calls
        yield "execute_plan_goals", {
            "goal_ids": [item["goal_id"] for item in observation["ready_goals"]],
        }
        snapshot = store.read(run_id)["knowledge_material"]
        if resume:
            yield None, RuntimeError("synthetic interruption after governed knowledge material")
        if specialist:
            yield "task", {"subagent_type": "rag", "description": snapshot["content_hash"]}
        yield "submit_knowledge_answer", {
            "material_ref": snapshot["content_hash"], "drafts": proposals(snapshot),
        }

    adapter = Adapter(turns())
    agent = BoundedChatAgent(
        store=store, run_id=run_id, runner_id=SUPERVISOR_RUNNER,
        guard=lambda: [], query=None, read_sources=lambda: (), bind_sources=lambda _: None,
        knowledge_exchange_factory=KnowledgeAgentExchange,
    )

    async def attempt():
        return [event async for event in agent.stream(
            request, runtime=SimpleNamespace(resolve=lambda *_: adapter), sources=None,
            legacy=legacy, query_envelope=handoff.envelope,
            request_id_override=handoff.envelope.request_context.request_id,
        )]

    events = await attempt()
    (tmp_path / "first-events.json").write_text(
        json.dumps([event.model_dump(mode="json") for event in events], ensure_ascii=False),
        encoding="utf-8",
    )
    if resume:
        assert any(event.type == "error" for event in events)
        before = store.read(run_id)
        snapshot = before["knowledge_material"]
        calls = list(retrieval.calls)
        assert not completion.operations

        class ResumeAdapter(Adapter):
            def complete_tool_turn(self, payload, **kwargs):
                result = super().complete_tool_turn(payload, **kwargs)
                for call in result["choices"][0]["message"].get("tool_calls", ()):
                    call["id"] = "resumed-" + call["id"]
                return result

        resumed_turns = ([("task", {"subagent_type": "rag", "description": snapshot["content_hash"]})]
                         if specialist else [])
        adapter = ResumeAdapter([*resumed_turns, ("submit_knowledge_answer", {
            "material_ref": snapshot["content_hash"], "drafts": proposals(snapshot),
        })])
        store.update(
            run_id, resume=True, error=None, attempt=before["attempt"] + 1,
            attempt_start=len(before["events"]),
        )
        events = await attempt()
        assert retrieval.calls == calls
    assert not any(event.type == "error" for event in events), [
        event.model_dump(mode="json") for event in events
    ]
    assert "制造计量设备" in _answer_text(events)
    assert completion.operations == ["knowledge_verify"]
    assert retrieval.attempts == 1
    assert len(memory_reads) == 1
    assert any(event.type == "citations" and event.items for event in events)
    assert events[-1].type == "done" and sum(event.type == "done" for event in events) == 1
    saved = store.read(run_id)["supervisor_goal_execution"]
    assert saved["used_calls"] == 1 and len(saved["membership_receipts"]) == 1
    actions = store.read(run_id)["execution_progress"]["operations"]
    decisions = [op for op in actions if op['label'] in {'理解请求与选择操作', '根据工具结果选择后续操作'}
                 and op['status'] == 'completed']
    assert decisions and all(op['detail'] == '模型已提出工具请求，等待执行检查。' for op in decisions)
    plan_steps = [op for op in actions if op.get("tool_name") == "execute_plan_goals"]
    assert [op["actor"] for op in plan_steps] == ["supervisor", "supervisor"]
    assert plan_steps[0]["label"] == "查看原计划的就绪目标" and "累计调用 0 次" in plan_steps[0]["detail"]
    assert plan_steps[1]["label"] == "取得知识检索证据"
    assert "条证据" in plan_steps[1]["detail"] and "检索累计 1 次" in plan_steps[1]["detail"]
    submission = next(op for op in actions if op.get("tool_name") == "submit_knowledge_answer")
    assert submission["actor"] == ("rag" if specialist else "supervisor")
    if specialist:
        by_id = {op["operation_id"]: op for op in actions}
        child = by_id[submission["parent_operation_id"]]
        assert child["actor"] == "rag" and child["status"] == "completed"
        delegate = by_id[child["parent_operation_id"]]
        assert delegate["actor"] == "supervisor" and delegate["tool_name"] == "task"
        measurements = store.read(run_id)["model_measurements"]
        assert sum(item.get("agent_name") == "rag" for item in measurements) == 1
        child_input = next(payload for payload in adapter.inputs
                           if {tool["function"]["name"] for tool in payload["tools"]} == {"submit_knowledge_answer"})
        assert not any(message["role"] == "assistant" for message in child_input["messages"])
        assert "evidence_ready" in child_input["messages"][-1]["content"]


@pytest.mark.anyio
@pytest.mark.parametrize("scenario", [
    "revise", "resume", "still_missing", "invalid_span",
    "evidence_supported", "evidence_missing", "evidence_unknown",
])
@pytest.mark.parametrize("specialist", [False, True])
async def test_supervisor_coverage_gap_revises_once_using_retained_evidence(
    tmp_path, monkeypatch, scenario, specialist,
):
    first_fact = "样本设备公司提供计量设备服务。"
    exception_fact = "例外条件：紧急维修不受常规预约要求限制。"
    question = "说明样本设备公司的业务及例外条件"
    unresolved = scenario in {"still_missing", "evidence_missing", "evidence_unknown"}
    source = first_fact if scenario in {"evidence_missing", "evidence_unknown"} else first_fact + exception_fact
    handoff, runtime, retrieval = _setup(
        tmp_path, monkeypatch, question, source,
    )
    settings = chat_service.get_settings()
    monkeypatch.setattr(
        chat_service, "get_settings",
        lambda: SimpleNamespace(flags=settings.flags.model_copy(update={"goal_analysis_quality_v1": True})),
    )
    monkeypatch.setattr(
        "app.application.orchestration.supervisor_task_plan.datetime", chat_service.datetime,
    )
    from app.application.orchestration import knowledge_agent_exchange as exchange_module
    monkeypatch.setattr(exchange_module, "datetime", chat_service.datetime)
    monkeypatch.setattr(
        chat_service.ConversationContextTool, "build_packet", lambda self, **kwargs: handoff.packet,
    )
    monkeypatch.setattr(chat_service, "LineageProjection", lambda **kwargs: None)
    monkeypatch.setattr(chat_service, "_record_lineage", lambda *args, **kwargs: None)
    request = ChatRequest(
        message=question, session_id=handoff.envelope.conversation_context.conversation_session_id,
        client_correlation_id="coverage-revision", expected_session_revision=0,
    )
    store = AgentRunStore(tmp_path / "r")
    state, _ = store.bind(
        handoff.envelope.actor_context.actor_id, request, 300, runner_id=SUPERVISOR_RUNNER,
    )
    run_id = state["run_id"]
    completion = _Completion(first_fact + exception_fact)
    base_complete = completion.complete

    def complete(call):
        if "ANSWER_COVERAGE" not in call.prompt:
            return base_complete(call)
        completion.operations.append(call.operation)
        payload = json.loads(call.prompt.splitlines()[-1])
        covered = any(exception_fact in claim["text"] for claim in payload["CLAIMS"])
        assessment = {
            "evidence_supported": "supported",
            "evidence_missing": "missing_in_retained_material",
            "evidence_unknown": "unknown",
        }.get(scenario)
        evidence_ids = [item["evidence_id"] for item in payload["RETAINED_EVIDENCE"]]
        return json.dumps({
            "outcome": "complete" if covered else "incomplete",
            "claim_ids": [claim["claim_id"] for claim in payload["CLAIMS"]],
            **({"missing_aspects": ["企业纳税记录" if scenario == "invalid_span" else "例外条件"]}
               if not covered else {}),
            **({"evidence_assessment": {
                "assessment": assessment, "checked_evidence_ids": evidence_ids,
                "supporting_evidence_ids": evidence_ids[:1] if assessment == "supported" else [],
            }} if not covered and assessment is not None else {}),
        }, ensure_ascii=False)

    completion.complete = complete

    async def legacy(candidate, **kwargs):
        async for event in _chat(
            handoff, runtime, completion, request=candidate, entry=chat_service.run_chat_stream,
            **kwargs,
        ):
            yield event

    def corrected(snapshot):
        drafts = proposals(snapshot, text=first_fact.rstrip("。") if unresolved else first_fact)
        if not unresolved:
            drafts[0]["answer"]["claims"].append({
                **drafts[0]["answer"]["claims"][0], "text": exception_fact,
            })
        return drafts

    def turns():
        yield "execute_plan_goals", {}
        observation = json.loads(next(
            item["content"] for item in reversed(adapter.inputs[-1]["messages"])
            if item["role"] == "tool"
        ))
        yield "execute_plan_goals", {
            "goal_ids": [item["goal_id"] for item in observation["ready_goals"]],
        }
        snapshot = store.read(run_id)["knowledge_material"]
        if specialist:
            yield "task", {"subagent_type": "rag", "description": snapshot["content_hash"]}
        yield "submit_knowledge_answer", {
            "material_ref": snapshot["content_hash"], "drafts": proposals(snapshot, text=first_fact),
        }
        if scenario == "invalid_span":
            return
        feedback = json.loads(next(
            item["content"] for item in reversed(adapter.inputs[-1]["messages"])
            if item["role"] == "tool"
        ))
        assert feedback["status"] == "revision_required" and len(feedback["coverage_gaps"]) == 1
        gap = feedback["coverage_gaps"][0]
        assert gap["kind"] == "answer_coverage" and gap["missing_aspects"] == ["例外条件"]
        assert gap["grant_hash"] == handoff.grant.grant_hash
        if scenario.startswith("evidence_"):
            assert len(feedback["evidence_gaps"]) == 1
            assert feedback["evidence_gaps"][0]["classification"] == {
                "evidence_supported": "supported",
                "evidence_missing": "missing_in_retained_material",
                "evidence_unknown": "unknown",
            }[scenario]
        assert retrieval.attempts == 1
        if scenario == "resume":
            yield None, RuntimeError("synthetic interruption after bounded coverage feedback")
        if specialist:
            yield "task", {"subagent_type": "rag", "description": snapshot["content_hash"]}
        yield "submit_knowledge_answer", {
            "material_ref": snapshot["content_hash"], "drafts": corrected(snapshot),
        }

    adapter = Adapter(turns())
    agent = BoundedChatAgent(
        store=store, run_id=run_id, runner_id=SUPERVISOR_RUNNER, guard=lambda: [], query=None,
        read_sources=lambda: (), bind_sources=lambda _: None,
        knowledge_exchange_factory=KnowledgeAgentExchange,
    )

    async def attempt():
        return [event async for event in agent.stream(
            request, runtime=SimpleNamespace(resolve=lambda *_: adapter), sources=None,
            legacy=legacy, query_envelope=handoff.envelope,
            request_id_override=handoff.envelope.request_context.request_id,
        )]

    events = await attempt()
    if scenario == "resume":
        assert any(event.type == "error" for event in events)
        prior = store.read(run_id)
        snapshot = prior["knowledge_material"]
        original_calls = list(retrieval.calls)

        class ResumeAdapter(Adapter):
            def complete_tool_turn(self, payload, **kwargs):
                result = super().complete_tool_turn(payload, **kwargs)
                for call in result["choices"][0]["message"].get("tool_calls", ()):
                    call["id"] = "resumed-" + call["id"]
                return result

        resumed_turns = ([("task", {"subagent_type": "rag", "description": snapshot["content_hash"]})]
                         if specialist else [])
        adapter = ResumeAdapter([*resumed_turns, ("submit_knowledge_answer", {
            "material_ref": snapshot["content_hash"], "drafts": corrected(snapshot),
        })])
        store.update(
            run_id, resume=True, error=None, attempt=prior["attempt"] + 1,
            attempt_start=len(prior["events"]),
        )
        events = await attempt()
        assert retrieval.calls == original_calls
    (tmp_path / "coverage-events.json").write_text(
        json.dumps([event.model_dump(mode="json") for event in events], ensure_ascii=False),
        encoding="utf-8",
    )
    saved = store.read(run_id)
    assert retrieval.attempts == saved["supervisor_goal_execution"]["used_calls"] == 1
    assert sum(event.type == "done" for event in events) == 1 and events[-1].type == "done"
    if specialist:
        assert sum(item.get("agent_name") == "rag" for item in saved["model_measurements"]) == (
            1 if scenario == "invalid_span" else 2
        )
        assert not any(call["name"] == "task" and call["outcome"] == "replay_blocked"
                       for call in saved["tool_calls"])
    if scenario in {"revise", "resume", "evidence_supported"}:
        assert not any(event.type == "error" for event in events)
        assert first_fact in _answer_text(events) and exception_fact in _answer_text(events)
        assert saved["knowledge_revision_attempted"] is True
        assert not saved["knowledge_coverage_feedback"]
        assert completion.operations == ["knowledge_verify"] * 4
    elif unresolved:
        assert saved["knowledge_revision_attempted"] is True
        assert len(saved["knowledge_coverage_feedback"]) == 1
        assert "本次任务已完成" not in _answer_text(events)
        assert exception_fact not in _answer_text(events)
        assert completion.operations == ["knowledge_verify"] * 4
        if scenario in {"evidence_missing", "evidence_unknown"}:
            assert len(saved["knowledge_evidence_gaps"]) == 1
    else:
        assert not saved.get("knowledge_revision_attempted")
        assert not saved["knowledge_coverage_feedback"]
        assert completion.operations == ["knowledge_verify"] * 2
