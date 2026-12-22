import asyncio
import json
from time import perf_counter
import traceback
from types import SimpleNamespace

import pytest

pytest.importorskip("deepagents", reason="requires the pinned Supervisor environment")

from app.application.conversation import chat_service
from app.application.conversation.server_memory_service import ServerMemoryService
from app.application.conversation.session_message_service import SessionMessageService
from app.core.config import Settings
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_session_message_store import SqliteSessionMessageStore
from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
from app.application.orchestration.knowledge_agent_exchange import KnowledgeAgentExchange
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore, SUPERVISOR_RUNNER
from app.tests.test_bounded_chat_agent import Adapter
from app.tests.test_knowledge_agent_materials import prepare, proposals, _chat
from app.tests.test_goal_feedback_knowledge_runtime import _setup, _Completion, NOW
from app.tests.test_route_plan_cutover import _FixedRoutePlanService, _answer_text
from app.tests.test_semantic_task_context import proposal
from app.schemas.chat import ChatRequest


@pytest.mark.anyio
@pytest.mark.parametrize("case", ["repair", "stop", "supplement", "single_fact"])
async def test_supervisor_reviews_planned_overview_before_delivery(tmp_path, monkeypatch, case):
    # Change one factor per pair. The supplement control retains the same incomplete parent.
    control = "stop" if case == "supplement" else case
    variants = [("B", control), ("C", case)] if case == "supplement" else [("A", case), ("B", case)]
    if case == "single_fact":
        variants.insert(0, ("native", case))
    observations = {}
    for path, scenario in variants:
        with monkeypatch.context() as isolated:
            folder = tmp_path / path
            folder.mkdir()
            observations[path] = await _overview_run(folder, isolated, scenario, path)
    baseline = observations["B" if case == "supplement" else "A"]
    candidate = observations["C" if case == "supplement" else "B"]
    assert baseline["parent"] == candidate["parent"]
    if case == "supplement":
        assert candidate["searches"] == baseline["searches"] + 1
        assert candidate["facts"] == baseline["facts"] + 1
    else:
        assert baseline["answer"] == candidate["answer"]
        assert baseline["citations"] == candidate["citations"]
        assert baseline["rag"] == 0 < candidate["rag"]
    if "native" in observations:
        assert observations["native"]["scope"] == baseline["scope"]
        assert observations["native"]["answer"] == baseline["answer"]
        assert observations["native"]["citations"] == baseline["citations"]


@pytest.mark.anyio
@pytest.mark.parametrize("change", ["in_flight", "resume", "revoked"])
async def test_premature_answer_cannot_restart_or_override_revoked_goal(
    tmp_path, monkeypatch, change
):
    handoff, runtime, retrieval, request, completion = prepare(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "app.application.orchestration.supervisor_task_plan.datetime", chat_service.datetime
    )
    monkeypatch.setattr(
        chat_service.ConversationContextTool, "build_packet", lambda self, **kwargs: handoff.packet
    )
    monkeypatch.setattr(chat_service, "LineageProjection", lambda **kwargs: None)
    monkeypatch.setattr(chat_service, "_record_lineage", lambda *args, **kwargs: None)
    store = AgentRunStore(tmp_path / "runs")
    state, _ = store.bind(handoff.grant.actor_id, request, 300, runner_id=SUPERVISOR_RUNNER)
    run_id = state["run_id"]
    revoked = False

    async def legacy(candidate, **kwargs):
        async for event in _chat(
            handoff,
            runtime,
            completion,
            request=candidate,
            entry=chat_service.run_chat_stream,
            **kwargs,
        ):
            yield event

    def guard():
        if revoked:
            raise PermissionError("revoked")

    def turns():
        nonlocal revoked
        if change == "in_flight":
            store.update(run_id, supervisor_goal_execution={"in_flight": ["pending-node"]})
        elif change == "resume":
            store.update(run_id, resume=True)
        else:
            revoked = True
        yield None, {"content": "未核验结论"}

    adapter = Adapter(turns())
    agent = BoundedChatAgent(
        store=store,
        run_id=run_id,
        runner_id=SUPERVISOR_RUNNER,
        guard=guard,
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
        knowledge_exchange_factory=KnowledgeAgentExchange,
    )
    events = [
        event
        async for event in agent.stream(
            request,
            runtime=SimpleNamespace(resolve=lambda *_: adapter),
            sources=None,
            legacy=legacy,
            query_envelope=handoff.envelope,
            request_id_override=handoff.grant.request_id,
        )
    ]
    assert not retrieval.calls and not store.read(run_id)["tool_calls"]
    assert not any(e.type in {"answer_delta", "answer_view", "citations"} for e in events)
    assert [e.code for e in events if e.type == "error"] == [
        "PermissionError" if change == "revoked" else "SUPERVISOR_GOALS_NOT_EXECUTED"
    ]


@pytest.mark.anyio
@pytest.mark.parametrize("history", ["empty", "cited", "changed"])
async def test_supervisor_grounds_premature_single_goal_answer(tmp_path, monkeypatch, history):
    if history != "empty":
        from app.application.access.conversation_knowledge_access import conversation_history_turn
        from app.tests import test_goal_feedback_knowledge_runtime as fixture

        original = fixture._query_context

        def cited_context(parts):
            candidate, envelope, packet = original(parts)
            prior = conversation_history_turn(
                SimpleNamespace(
                    role="assistant",
                    content="样本设备公司从事生产。",
                    citations=[{"file_id": "previous-only-document"}],
                    structured_result=None,
                )
            )
            assert prior._knowledge_citations
            return (
                candidate,
                envelope,
                packet.model_copy(
                    update={
                        "selected_turns": [prior],
                        "recent_window": [prior],
                        "selected_count": 1,
                        "total_turns": 1,
                    }
                ),
            )

        monkeypatch.setattr(fixture, "_query_context", cited_context)
    if history == "changed":
        restore = KnowledgeAgentExchange.restore

        def changed_history(exchange, envelope, request):
            planning = restore(exchange, envelope, request)
            if planning is not None:
                planning.multi_goal_handoff.packet.selected_turns[0].content = "另一条历史消息"
            return planning

        monkeypatch.setattr(KnowledgeAgentExchange, "restore", changed_history)
        await _overview_run(
            tmp_path,
            monkeypatch,
            "single_fact",
            "premature",
            expected_error="SUPERVISOR_PLAN_KNOWLEDGE_CONFLICT",
        )
        return
    result = await _overview_run(tmp_path, monkeypatch, "single_fact", "premature")
    assert result["searches"] == result["citations"] == 1
    assert result["supervisor"] == 2
    assert "2010年" in result["answer"] and "1998年" not in result["answer"]


async def _overview_run(tmp_path, monkeypatch, case, path, *, expected_error=None):
    name = "样本设备公司"
    question = f"介绍一下{name}" if case != "single_fact" else f"{name}哪年上市？"
    business = f"{name}生产计量设备。" if case != "single_fact" else f"{name}于2010年上市。"
    footprint = f"{name}在苏州设有生产基地。"
    unsupported = f"{name}在海外运营工厂。"
    points = ["主要业务与产品", "业务布局"]
    planned = proposal(question, "knowledge.question_answer", output="answer")
    planned["requirements"][0].update(
        subjects=[{"subject_id": "company", "label": name}],
        overview_points=points,
        document_answer_purpose="document_content",
    )
    source = business + (footprint if case == "repair" else "")
    handoff, runtime, retrieval = _setup(
        tmp_path, monkeypatch, question, source, compact_candidates=[planned], workspace="auto"
    )
    if case == "supplement":
        initial_read = retrieval.retrieve_raw

        def retrieve(query, kb, **kwargs):
            result = initial_read(question, kb, **kwargs)
            if query == question:
                return result
            assert query.startswith(question) and query.endswith(points[1])
            items = [
                item.model_copy(
                    update={
                        "text": footprint,
                        "knowledge_base_lineage": item.knowledge_base_lineage.model_copy(
                            update={"chunk_id": "new-footprint"}
                        ),
                    }
                )
                for item in result.pack.items
            ]
            return SimpleNamespace(
                kb_id=kb, pack=result.pack.model_copy(update={"query": query, "items": items})
            )

        monkeypatch.setattr(retrieval, "retrieve_raw", retrieve)
    runtime._business_date_reader = SimpleNamespace(active_date_for=lambda _: NOW.date())
    runtime._knowledge_content_topic_match_v1 = True
    assert list(handoff.route.goals[0].overview_points) == (points if case != "single_fact" else [])
    settings = chat_service.get_settings()
    monkeypatch.setattr(
        chat_service,
        "get_settings",
        lambda: SimpleNamespace(
            flags=settings.flags.model_copy(update={"goal_analysis_quality_v1": True})
        ),
    )
    monkeypatch.setattr(_FixedRoutePlanService, "subject_clarification_enabled", True)
    monkeypatch.setattr(
        "app.application.orchestration.supervisor_task_plan.datetime", chat_service.datetime
    )
    monkeypatch.setattr(
        "app.application.orchestration.knowledge_agent_exchange.datetime", chat_service.datetime
    )
    monkeypatch.setattr(
        chat_service.ConversationContextTool, "build_packet", lambda self, **kwargs: handoff.packet
    )
    monkeypatch.setattr(chat_service, "LineageProjection", lambda **kwargs: None)
    monkeypatch.setattr(chat_service, "_record_lineage", lambda *args, **kwargs: None)
    request = ChatRequest(
        message=question,
        session_id=handoff.envelope.conversation_context.conversation_session_id,
        client_correlation_id="overview-review",
        expected_session_revision=0,
    )
    for name in ("SERVER_SESSION_MEMORY", "SHARED_CONTEXT_TOOL", "CONVERSATION_MEMORY_ACTIONS"):
        monkeypatch.setenv("FF_V2_" + name, "true")
    engine = make_engine(f"sqlite:///{(tmp_path / 'history.db').as_posix()}")
    init_db(engine)

    def sessions():
        return SessionMessageService(
            SqliteSessionMessageStore(make_session_factory(engine)),
            owned_mode=True,
            actor_id=handoff.grant.actor_id,
        )

    history = sessions()
    history.create_session(session_type="dialogue", session_id=request.session_id, title="知识对照")
    memory = ServerMemoryService(
        history, Settings(server_session_memory_mode="primary", _env_file=None)
    )
    prepared = memory.prepare(request)
    request = prepared.request
    store = AgentRunStore(tmp_path / "runs")
    state, _ = store.bind(handoff.grant.actor_id, request, 300, runner_id=SUPERVISOR_RUNNER)
    run_id = state["run_id"]
    completion = _Completion(source)
    parents = []
    checkpoints = []
    commit = store.change

    def observe_commit(key, change):
        current = commit(key, change)
        supplement = current.get("knowledge_material", {}).get("supplement")
        if supplement:
            checkpoints.append(
                (
                    current.get("knowledge_supplement_batch") == supplement["batch"],
                    current.get("knowledge_supplement_action") == supplement["batch"]["supplement"],
                )
            )
        return current

    if case == "supplement":
        monkeypatch.setattr(store, "change", observe_commit)

    def verify(call):
        completion.operations.append(call.operation)
        payload = json.loads(call.prompt.splitlines()[-1])
        if call.operation == "knowledge_answer":
            assert case == "supplement" or path == "native"
            if path == "native":
                assert [e["text"] for e in payload["EVIDENCE"]] == [source]
            return json.dumps(
                {
                    "answer_kind": "direct_answer",
                    "missing_conditions": [],
                    "claims": [
                        {
                            "text": item["text"],
                            "subject_id": "company",
                            "evidence_ids": [item["evidence_id"]],
                            "risk_level": "low",
                        }
                        for item in payload["EVIDENCE"]
                    ],
                }
            )
        claims = payload["CLAIMS"]
        if "ANSWER_COVERAGE" not in call.prompt:
            decisions = []
            for claim in claims:
                text = "".join(claim["parts"]) if "parts" in claim else claim["text"]
                rejected = unsupported in text
                decisions.append(
                    {
                        "claim_id": claim["claim_id"],
                        "relevance": "answers_question",
                        "outcome": "unsupported" if rejected else "supported",
                        "evidence_ids": [] if rejected else claim["evidence_ids"],
                        **(
                            {
                                "checks": [
                                    "unsupported" if unsupported in part else "supported"
                                    for part in claim["parts"]
                                ]
                            }
                            if "parts" in claim
                            else {}
                        ),
                    }
                )
            return json.dumps({"decisions": decisions})
        ids = [c["claim_id"] for c in claims]
        if case == "single_fact":
            assert "OVERVIEW_POINTS" not in payload
            return json.dumps({"outcome": "complete", "claim_ids": ids})
        assert payload["OVERVIEW_POINTS"] == points
        support = {
            points[0]: ids[:1],
            points[1]: [c["claim_id"] for c in claims if footprint in c["text"]],
        }
        result = {"outcome": "complete", "claim_ids": ids, "overview_support": support}
        if not support[points[1]] and not store.read(run_id).get("knowledge_revision_attempted"):
            result["outcome"] = "incomplete"
            checked = [item["evidence_id"] for item in payload["RETAINED_EVIDENCE"]]
            result["evidence_assessment"] = {
                "assessment": "supported" if case == "repair" else "missing_in_retained_material",
                "checked_evidence_ids": checked,
                "supporting_evidence_ids": checked[:1] if case == "repair" else [],
            }
        return json.dumps(result)

    completion.complete = verify

    async def legacy(candidate, **kwargs):
        async for event in _chat(
            handoff,
            runtime,
            completion,
            request=candidate,
            goal_fact_partial_delivery_enabled=True,
            subject_clarification=True,
            entry=chat_service.run_chat_stream,
            **kwargs,
        ):
            yield event

    def turns():
        if path == "premature":
            yield None, {"content": "根据上一轮，该公司于1998年上市。"}
        else:
            yield "execute_plan_goals", {}
            yield "execute_plan_goals", {"goal_ids": [handoff.route.goals[0].goal_id]}
        snapshot = store.read(run_id)["knowledge_material"]
        plan = snapshot["outcome"]["compilation"]["plan"]
        parents.append(
            (
                plan["max_calls"],
                plan["max_elapsed_ms"],
                [(e["text"], e["source_revision"]) for e in snapshot["material"]["evidence"]],
            )
        )
        for attempt in range(1 if case == "single_fact" else 2):
            if attempt:
                review = json.loads(store.read(run_id)["knowledge_revision_feedback"]["content"])
                assert review["coverage_gaps"][0]["missing_dimension_ids"] == [points[1]]
                assert review["issues"][0]["reason_code"] == "KNOWLEDGE_SEMANTIC_NOT_ENTAILED"
                assert review["evidence_gaps"][0]["classification"] == (
                    "supported" if case == "repair" else "missing_in_retained_material"
                )
                if case == "supplement":
                    gap = review["evidence_gaps"][0]
                    yield (
                        "request_knowledge_supplement",
                        {k: gap[k] for k in ("goal_id", "requirement_id", "subject_id")},
                    )
                    return
            if path in {"B", "C"}:
                yield "task", {"subagent_type": "rag", "description": snapshot["content_hash"]}
            drafts = proposals(snapshot, text=business)
            claims = drafts[0]["answer"]["claims"]
            if case != "single_fact" and (not attempt or case == "repair"):
                claims.append({**claims[0], "text": footprint if attempt else unsupported})
            yield (
                "submit_knowledge_answer",
                {"material_ref": snapshot["content_hash"], "drafts": drafts},
            )

    adapter = Adapter(turns())
    agent = BoundedChatAgent(
        store=store,
        run_id=run_id,
        runner_id=SUPERVISOR_RUNNER,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
        knowledge_exchange_factory=KnowledgeAgentExchange,
        knowledge_orchestration_runtime=runtime,
    )
    started = perf_counter()
    stream = (
        legacy(request)
        if path == "native"
        else agent.stream(
            request,
            runtime=SimpleNamespace(resolve=lambda *_: adapter),
            sources=None,
            legacy=legacy,
            query_envelope=handoff.envelope,
            request_id_override=handoff.grant.request_id,
        )
    )
    events = [
        event
        async for event in memory.wrap_stream(stream, prepared, retrieval_progress_text="检索中")
    ]
    elapsed_ms = round((perf_counter() - started) * 1000)
    saved = sessions().list_messages(request.session_id)[-1]
    engine.dispose()
    if expected_error:
        assert [e.code for e in events if e.type == "error"] == [expected_error]
        assert not _answer_text(events)
        return
    assert not [e for e in events if e.type == "error"], [e for e in events if e.type == "error"]
    answer = _answer_text(events)
    assert business in answer and unsupported not in answer
    assert retrieval.attempts == (2 if case == "supplement" else 1)
    assert (footprint in answer) == (case in {"repair", "supplement"})
    assert ("尚未核实业务布局" in answer) == (case == "stop")
    final = store.read(run_id)
    if path == "premature":
        assert "previous-only-document" not in json.dumps(final["supervisor_plan"])
        assert "previous-only-document" not in json.dumps(final["knowledge_material"])
        first = next(m for m in final["transcript"] if m["type"] == "ai")
        intervention = first["response_metadata"]["intervention"]
        assert intervention["reason_code"] == "SUPERVISOR_KNOWLEDGE_EVIDENCE_REQUIRED"
        (dispatched,) = first["tool_calls"]
        assert dispatched["id"] == intervention["executed_tool_call_id"]
        assert dispatched["name"] == "execute_plan_goals"
        assert dispatched["args"] == {"goal_ids": [handoff.route.goals[0].goal_id]}
        assert "1998年" not in json.dumps(adapter.inputs[-1], ensure_ascii=False)
    assert bool(final.get("knowledge_revision_attempted")) == (case != "single_fact")
    if case == "supplement":
        assert checkpoints and all(
            has_batch and has_action for has_batch, has_action in checkpoints
        )
        restored = KnowledgeAgentExchange(snapshot=final["knowledge_material"])
        restored.restore(handoff.envelope, request)
        projection = restored.finalized_delivery()
        assert projection.outcome == "ready"
        assert {item.text for item in projection.entries[0].claims} == {business, footprint}
        assert len(projection.citation_catalog) == 2
    assert events[-1].type == "done" and sum(e.type == "done" for e in events) == 1
    citations = [item.citation_id for e in events if e.type == "citations" for item in e.items]
    assert len(set(citations)) == len(citations) == retrieval.attempts
    assert saved.delivery_status == "complete" and saved.request_id == events[-1].request_id
    assert saved.content == answer
    assert saved.citations == [
        item.model_dump(mode="json") for e in events if e.type == "citations" for item in e.items
    ]
    calls = final["model_measurements"]
    rag = sum(m.get("agent_name") == "rag" for m in calls)
    assert rag == sum(
        t["name"] == "task" and t["outcome"] == "entered" for t in final["tool_calls"]
    )
    if path != "native":
        assert len(parents) == 1
        assert final["supervisor_goal_execution"]["used_calls"] == retrieval.attempts
    metrics = dict(
        case=case,
        path=path,
        supervisor=len(calls) - rag,
        rag=rag,
        generate=completion.operations.count("knowledge_answer"),
        verify=completion.operations.count("knowledge_verify"),
        searches=retrieval.attempts,
        citations=len(citations),
        facts=1 + int(footprint in answer),
        elapsed_ms=elapsed_ms,
    )
    print("delegation", json.dumps(metrics))
    # Each independent run has its own grant ID. Compare the complete signed scope inputs.
    scope = handoff.grant.model_dump(mode="json", exclude={"grant_id"})
    return dict(metrics, parent=(scope, parents), scope=scope, answer=answer)


@pytest.mark.anyio
async def test_client_sees_planning_while_supervisor_is_waiting_for_route(tmp_path, monkeypatch):
    from app.application.orchestration import bounded_agent_online as online
    from app.application.orchestration import bounded_chat_agent
    from app.application.delivery.sse import chat_event_stream

    handoff, _, _, request, _ = prepare(tmp_path, monkeypatch)
    request = request.model_copy(
        update={"execution_progress_version": "execution-task-progress.v2"}
    )
    monkeypatch.setattr(
        bounded_chat_agent,
        "get_settings",
        lambda: SimpleNamespace(flags=SimpleNamespace(execution_progress_sse_v1=True)),
    )
    store = AgentRunStore(tmp_path / "r")
    state, _ = store.bind(
        handoff.envelope.actor_context.actor_id, request, 300, runner_id=SUPERVISOR_RUNNER
    )
    run_id = state["run_id"]
    agent = BoundedChatAgent(
        store=store,
        run_id=run_id,
        runner_id=SUPERVISOR_RUNNER,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
    )
    routing, release = asyncio.Event(), asyncio.Event()

    async def hold_route(candidate, **kwargs):
        assert kwargs["supervisor_plan_consumer"]
        routing.set()
        await release.wait()
        yield None  # The planner exits without admitting a plan.

    async def invoke():
        return chat_event_stream(
            agent.stream(
                request,
                runtime=SimpleNamespace(),
                sources=None,
                legacy=hold_route,
                query_envelope=handoff.envelope,
                request_id_override=handoff.envelope.request_context.request_id,
            )
        )

    def authorize(snapshot=None):
        return store.read(run_id) if snapshot is None else snapshot

    sessions = SimpleNamespace(current_revision=lambda _: 0, fail_turn=lambda *args, **kwargs: None)
    task = online.JOBS[run_id] = asyncio.create_task(
        online.execute(store, run_id, invoke, authorize, sessions, False)
    )
    reader = online.observe(store, run_id, authorize)
    try:
        await asyncio.wait_for(routing.wait(), timeout=10)
        assert "event: start" in await anext(reader)
        frame = await anext(reader)
        progress = json.loads(frame.split("data: ", 1)[1])["progress"]
        (operation,) = progress["operations"]
        assert operation["label"] == "确认任务范围与计划" and operation["status"] == "running"
        assert progress["supervisor_plan"] is None
    finally:
        release.set()
        await reader.aclose()
        await task
    events = store.read(run_id)["events"]
    snapshots = [e["progress"] for e in events if e["type"] == "task_progress"]
    assert [p["sequence"] for p in snapshots] == sorted({p["sequence"] for p in snapshots})
    assert snapshots[-1]["operations"][0]["status"] == "failed"
    assert [e["type"] for e in events[-2:]] == ["error", "done"]


@pytest.mark.anyio
@pytest.mark.parametrize("resume", [False, True])
@pytest.mark.parametrize("specialist", [False, True])
async def test_pinned_supervisor_knowledge_reaches_verified_answer_without_retrieval_replay(
    tmp_path,
    monkeypatch,
    resume,
    specialist,
):
    handoff, runtime, retrieval, request, completion = prepare(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "app.application.orchestration.supervisor_task_plan.datetime",
        chat_service.datetime,
    )
    memory_reads = []
    monkeypatch.setattr(
        chat_service.ConversationContextTool,
        "build_packet",
        lambda self, **kwargs: memory_reads.append(kwargs) or handoff.packet,
    )
    monkeypatch.setattr(chat_service, "LineageProjection", lambda **kwargs: None)
    monkeypatch.setattr(chat_service, "_record_lineage", lambda *args, **kwargs: None)
    store = AgentRunStore(tmp_path / "r")
    state, _ = store.bind(
        handoff.envelope.actor_context.actor_id,
        request,
        300,
        runner_id=SUPERVISOR_RUNNER,
    )
    run_id = state["run_id"]

    async def legacy(candidate, **kwargs):
        try:
            async for event in _chat(
                handoff,
                runtime,
                completion,
                request=candidate,
                entry=chat_service.run_chat_stream,
                **kwargs,
            ):
                yield event
        except Exception:
            (tmp_path / "legacy-failure.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise

    def turns():
        yield "execute_plan_goals", {}
        observation = json.loads(
            next(
                item["content"]
                for item in reversed(adapter.inputs[-1]["messages"])
                if item["role"] == "tool"
            )
        )
        assert observation["ready_goals"][0]["specialist"] == "rag"
        assert not retrieval.calls
        yield (
            "execute_plan_goals",
            {
                "goal_ids": [item["goal_id"] for item in observation["ready_goals"]],
            },
        )
        snapshot = store.read(run_id)["knowledge_material"]
        if resume:
            yield None, RuntimeError("synthetic interruption after governed knowledge material")
        if specialist:
            yield "task", {"subagent_type": "rag", "description": snapshot["content_hash"]}
        drafts = proposals(snapshot)
        if specialist and not resume:
            for draft in drafts:
                (claim,) = draft["answer"]["claims"]
                del claim["text"]
                claim.update(columns=["公司", "主营业务"], cells=["样本设备公司", "制造计量设备"])
        yield (
            "submit_knowledge_answer",
            {
                "material_ref": snapshot["content_hash"],
                "drafts": drafts,
            },
        )

    adapter = Adapter(turns())
    agent = BoundedChatAgent(
        store=store,
        run_id=run_id,
        runner_id=SUPERVISOR_RUNNER,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
        knowledge_exchange_factory=KnowledgeAgentExchange,
    )

    async def attempt():
        return [
            event
            async for event in agent.stream(
                request,
                runtime=SimpleNamespace(resolve=lambda *_: adapter),
                sources=None,
                legacy=legacy,
                query_envelope=handoff.envelope,
                request_id_override=handoff.envelope.request_context.request_id,
            )
        ]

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

        resumed_turns = (
            [("task", {"subagent_type": "rag", "description": snapshot["content_hash"]})]
            if specialist
            else []
        )
        adapter = ResumeAdapter(
            [
                *resumed_turns,
                (
                    "submit_knowledge_answer",
                    {
                        "material_ref": snapshot["content_hash"],
                        "drafts": proposals(snapshot),
                    },
                ),
            ]
        )
        store.update(
            run_id,
            resume=True,
            error=None,
            attempt=before["attempt"] + 1,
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
    decisions = [
        op
        for op in actions
        if op["label"] in {"理解请求与选择操作", "根据工具结果选择后续操作"}
        and op["status"] == "completed"
    ]
    assert decisions and all(
        op["detail"] == "模型已提出工具请求，等待执行检查。" for op in decisions
    )
    plan_steps = [op for op in actions if op.get("tool_name") == "execute_plan_goals"]
    assert [op["actor"] for op in plan_steps] == ["supervisor", "supervisor"]
    assert (
        plan_steps[0]["label"] == "查看原计划的就绪目标"
        and "累计调用 0 次" in plan_steps[0]["detail"]
    )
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
        child_input = next(
            payload
            for payload in adapter.inputs
            if {tool["function"]["name"] for tool in payload["tools"]}
            == {"submit_knowledge_answer"}
        )
        schema = child_input["tools"][0]["function"]["parameters"]
        assert '"columns"' in json.dumps(schema) and '"cells"' in json.dumps(schema)
        if not resume:
            assert "| 样本设备公司 | 制造计量设备 |" in _answer_text(events)
        assert not any(message["role"] == "assistant" for message in child_input["messages"])
        assert "evidence_ready" in child_input["messages"][-1]["content"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "scenario",
    [
        "revise",
        "resume",
        "still_missing",
        "invalid_span",
        "evidence_supported",
        "evidence_missing",
        "evidence_unknown",
    ],
)
@pytest.mark.parametrize("specialist", [False, True])
async def test_supervisor_coverage_gap_revises_once_using_retained_evidence(
    tmp_path,
    monkeypatch,
    scenario,
    specialist,
):
    first_fact = "样本设备公司提供计量设备服务。"
    exception_fact = "例外条件：紧急维修不受常规预约要求限制。"
    question = "说明样本设备公司的业务及例外条件"
    unresolved = scenario in {"still_missing", "evidence_missing", "evidence_unknown"}
    source = (
        first_fact
        if scenario in {"evidence_missing", "evidence_unknown"}
        else first_fact + exception_fact
    )
    handoff, runtime, retrieval = _setup(
        tmp_path,
        monkeypatch,
        question,
        source,
    )
    settings = chat_service.get_settings()
    monkeypatch.setattr(
        chat_service,
        "get_settings",
        lambda: SimpleNamespace(
            flags=settings.flags.model_copy(update={"goal_analysis_quality_v1": True})
        ),
    )
    monkeypatch.setattr(
        "app.application.orchestration.supervisor_task_plan.datetime",
        chat_service.datetime,
    )
    from app.application.orchestration import knowledge_agent_exchange as exchange_module

    monkeypatch.setattr(exchange_module, "datetime", chat_service.datetime)
    monkeypatch.setattr(
        chat_service.ConversationContextTool,
        "build_packet",
        lambda self, **kwargs: handoff.packet,
    )
    monkeypatch.setattr(chat_service, "LineageProjection", lambda **kwargs: None)
    monkeypatch.setattr(chat_service, "_record_lineage", lambda *args, **kwargs: None)
    request = ChatRequest(
        message=question,
        session_id=handoff.envelope.conversation_context.conversation_session_id,
        client_correlation_id="coverage-revision",
        expected_session_revision=0,
    )
    store = AgentRunStore(tmp_path / "r")
    state, _ = store.bind(
        handoff.envelope.actor_context.actor_id,
        request,
        300,
        runner_id=SUPERVISOR_RUNNER,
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
        return json.dumps(
            {
                "outcome": "complete" if covered else "incomplete",
                "claim_ids": [claim["claim_id"] for claim in payload["CLAIMS"]],
                **(
                    {
                        "missing_aspects": [
                            "企业纳税记录" if scenario == "invalid_span" else "例外条件"
                        ]
                    }
                    if not covered
                    else {}
                ),
                **(
                    {
                        "evidence_assessment": {
                            "assessment": assessment,
                            "checked_evidence_ids": evidence_ids,
                            "supporting_evidence_ids": evidence_ids[:1]
                            if assessment == "supported"
                            else [],
                        }
                    }
                    if not covered and assessment is not None
                    else {}
                ),
            },
            ensure_ascii=False,
        )

    completion.complete = complete

    async def legacy(candidate, **kwargs):
        async for event in _chat(
            handoff,
            runtime,
            completion,
            request=candidate,
            entry=chat_service.run_chat_stream,
            **kwargs,
        ):
            yield event

    def corrected(snapshot):
        drafts = proposals(snapshot, text=first_fact.rstrip("。") if unresolved else first_fact)
        if not unresolved:
            drafts[0]["answer"]["claims"].append(
                {
                    **drafts[0]["answer"]["claims"][0],
                    "text": exception_fact,
                }
            )
        return drafts

    def turns():
        yield "execute_plan_goals", {}
        observation = json.loads(
            next(
                item["content"]
                for item in reversed(adapter.inputs[-1]["messages"])
                if item["role"] == "tool"
            )
        )
        yield (
            "execute_plan_goals",
            {
                "goal_ids": [item["goal_id"] for item in observation["ready_goals"]],
            },
        )
        snapshot = store.read(run_id)["knowledge_material"]
        if specialist:
            yield "task", {"subagent_type": "rag", "description": snapshot["content_hash"]}
        yield (
            "submit_knowledge_answer",
            {
                "material_ref": snapshot["content_hash"],
                "drafts": proposals(snapshot, text=first_fact),
            },
        )
        if scenario == "invalid_span":
            return
        feedback = json.loads(
            next(
                item["content"]
                for item in reversed(adapter.inputs[-1]["messages"])
                if item["role"] == "tool"
            )
        )
        assert feedback["status"] == "revision_required" and len(feedback["coverage_gaps"]) == 1
        gap = feedback["coverage_gaps"][0]
        assert gap["kind"] == "answer_coverage" and gap["missing_aspects"] == ["例外条件"]
        assert gap["grant_hash"] == handoff.grant.grant_hash
        if scenario.startswith("evidence_"):
            assert len(feedback["evidence_gaps"]) == 1
            assert (
                feedback["evidence_gaps"][0]["classification"]
                == {
                    "evidence_supported": "supported",
                    "evidence_missing": "missing_in_retained_material",
                    "evidence_unknown": "unknown",
                }[scenario]
            )
        assert retrieval.attempts == 1
        if scenario == "resume":
            yield None, RuntimeError("synthetic interruption after bounded coverage feedback")
        if specialist:
            yield "task", {"subagent_type": "rag", "description": snapshot["content_hash"]}
        yield (
            "submit_knowledge_answer",
            {
                "material_ref": snapshot["content_hash"],
                "drafts": corrected(snapshot),
            },
        )

    adapter = Adapter(turns())
    agent = BoundedChatAgent(
        store=store,
        run_id=run_id,
        runner_id=SUPERVISOR_RUNNER,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
        knowledge_exchange_factory=KnowledgeAgentExchange,
    )

    async def attempt():
        return [
            event
            async for event in agent.stream(
                request,
                runtime=SimpleNamespace(resolve=lambda *_: adapter),
                sources=None,
                legacy=legacy,
                query_envelope=handoff.envelope,
                request_id_override=handoff.envelope.request_context.request_id,
            )
        ]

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

        resumed_turns = (
            [("task", {"subagent_type": "rag", "description": snapshot["content_hash"]})]
            if specialist
            else []
        )
        adapter = ResumeAdapter(
            [
                *resumed_turns,
                (
                    "submit_knowledge_answer",
                    {
                        "material_ref": snapshot["content_hash"],
                        "drafts": corrected(snapshot),
                    },
                ),
            ]
        )
        store.update(
            run_id,
            resume=True,
            error=None,
            attempt=prior["attempt"] + 1,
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
        assert not any(
            call["name"] == "task" and call["outcome"] == "replay_blocked"
            for call in saved["tool_calls"]
        )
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
