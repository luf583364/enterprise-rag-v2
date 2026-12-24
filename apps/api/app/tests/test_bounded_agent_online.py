import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from app.api import bounded_agent as api
from app.application.orchestration import bounded_agent_online as online
from app.schemas.chat import ChatRequest


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def harness(tmp_path, monkeypatch):
    settings = SimpleNamespace(
        office_artifact_root=tmp_path / "office", session_memory_turn_lease_seconds=300
    )
    service = SimpleNamespace(
        current_revision=lambda _: 0,
        fail_turn=lambda *a, **k: None,
        _renew_agent_turn_lease=lambda *a, **k: True,
    )
    monkeypatch.setattr(online, "sessions", lambda *a: service)
    monkeypatch.setattr(online, "guard", lambda store, run, *a: store.read(run))
    online.JOBS.clear()
    return settings, SimpleNamespace(user_id="owner"), service


def request():
    return ChatRequest(
        message="hello",
        session_id="owned",
        client_correlation_id="one",
        expected_session_revision=0,
    )


def test_unavailable_attachment_gives_the_same_recovery_without_identifying_owner(harness):
    settings, principal, sessions = harness
    store = online.store_for(settings)
    state, _ = store.bind(principal.user_id, request(), 300)
    run = state["run_id"]
    store.append(run, {"type": "start", "request_id": "one"})
    code = "attachment_delivery_source_unavailable"
    online.finalize(store, run, state, sessions, status="failed", done=None, error=code)
    final = store.read(run)
    assert final["status"] == "failed" and final["error"] == code
    assert final["events"][-2] == {
        "type": "error",
        "code": code,
        "message": "当前附件不可用，无法核对文件内容。请重新上传或选择可读取的附件。",
    }


def wire(event):
    return "data: " + json.dumps(event) + "\n\n"


@pytest.mark.parametrize(
    "reason,expected",
    [
        (
            "LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE",
            "LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE",
        ),
        ("LF_ANALYTICS_PREFLIGHT_TIMEOUT", "LF_ANALYTICS_PREFLIGHT_TIMEOUT"),
        ("unregistered", "AGENT_DELIVERY_NOT_COMPLETED"),
    ],
)
def test_failed_agent_retains_registered_execution_reason(harness, reason, expected):
    settings, principal, sessions = harness
    store = online.store_for(settings)
    state, _ = store.bind(principal.user_id, request(), 300)
    run = state["run_id"]
    store.append(run, {"type": "start", "request_id": "one"})
    store.append(
        run,
        {
            "type": "route",
            "terminal_stage": "execution",
            "reason": reason,
            "flags": {"route_plan_disposition": "reject"},
        },
    )
    online.finalize(
        store,
        run,
        state,
        sessions,
        status="failed",
        done=None,
        error="AGENT_DELIVERY_NOT_COMPLETED",
    )
    final = store.read(run)
    assert final["error"] == final["events"][-2]["code"] == expected


@pytest.mark.anyio
async def test_quiet_active_observer_sends_transport_comments_and_rechecks_access(monkeypatch):
    run = "synthetic-quiet"
    monkeypatch.setattr(online, "JOBS", {run: object()})
    now = [0.0]
    monkeypatch.setattr(online.time, "monotonic", lambda: now[0])

    async def tick(_):
        now[0] += 15

    monkeypatch.setattr(online.asyncio, "sleep", tick)
    state = {"status": "running", "events": []}
    checks = []

    def authorize():
        checks.append(1)
        if len(checks) > 2:
            raise PermissionError("revoked")
        return state

    stream = online.observe(None, run, authorize)
    assert await anext(stream) == ": keep-alive\n\n"
    assert state["events"] == []
    assert "agent_scope_changed" in await anext(stream)
    with pytest.raises(StopAsyncIteration):
        await anext(stream)


@pytest.mark.anyio
@pytest.mark.parametrize("snapshot_status", ["running", "completed"])
async def test_observer_drains_tail_written_while_previous_snapshot_is_yielding(
    monkeypatch, snapshot_status
):
    run = "synthetic-drain"
    monkeypatch.setattr(online, "JOBS", {run: object()})
    events = [{"type": "answer_delta", "content": "first"}]
    calls = []
    revalidated = []

    def authorize(snapshot=None):
        if snapshot is not None:
            revalidated.append(snapshot)
            return snapshot
        calls.append(1)
        return {
            "status": snapshot_status if len(calls) == 1 else "completed",
            "events": list(events),
        }

    stream = online.observe(None, run, authorize)
    assert "first" in await anext(stream)
    events.extend(
        [{"type": "answer_delta", "content": "tail"}, {"type": "done", "request_id": "synthetic"}]
    )
    online.JOBS.pop(run)
    rest = "".join([part async for part in stream])
    assert "tail" in rest and "event: done" in rest and len(calls) == 2
    (checked,) = revalidated
    assert checked["events"] == events


@pytest.mark.anyio
@pytest.mark.parametrize(
    "sources",
    [
        {"recalled_knowledge_documents": ["doc-b"]},
        {"knowledge_scope": {"kb_ids": ["kb-b"]}},
    ],
)
async def test_revoke_after_first_frame_drops_already_buffered_protected_tail(sources):
    run = "synthetic-revocation"
    state = {
        **sources,
        "events": [
            {"type": "start", "request_id": "original-chat"},
            {"type": "answer_delta", "content": "protected body"},
            {"type": "citations", "items": [{"citation_id": "protected source"}]},
            {"type": "done", "request_id": "original-chat"},
        ],
    }
    revoked = False
    audits = []

    def authorize(snapshot=None):
        if revoked:
            assert snapshot is state
            raise PermissionError("revoked")
        return state

    stream = online.response(
        None,
        run,
        authorize,
        request_id="observer-request",
        record_denial=lambda: audits.append("observer-request"),
    )
    assert stream.headers["x-request-id"] == "observer-request"
    assert "event: start" in await anext(stream.body_iterator)
    revoked = True
    tail = "".join([frame async for frame in stream.body_iterator])
    assert "agent_scope_changed" in tail
    assert "protected" not in tail and "event: done" not in tail
    assert audits == ["observer-request"]


@pytest.mark.anyio
@pytest.mark.parametrize("change", ["rule_grant", "attachment", "session"])
async def test_observer_rechecks_live_authority_before_delivering_the_next_frame(
    tmp_path, monkeypatch, change
):
    from datetime import UTC, datetime, timedelta
    from hashlib import sha256

    from fastapi import HTTPException, Request

    from app.api.authorization_audit import stream_authorization_audit
    from app.infrastructure.observability.jsonl_sink import JsonlSink
    from app.infrastructure.storage.bounded_agent_runs import AgentRunStore

    store = AgentRunStore(tmp_path / "runs")
    state, _ = store.bind("owner", request(), 300)
    run_id = state["run_id"]
    principal = SimpleNamespace(user_id="owner", session_id="auth")
    auth = SimpleNamespace(revoked_at=None, expires_at=datetime.now(UTC) + timedelta(minutes=1))
    identities = SimpleNamespace(
        store=SimpleNamespace(get_session=lambda _: auth),
        authorization=SimpleNamespace(resolve=lambda _: principal),
    )
    revoked = False

    def require_rule(*, actor, rule_id):
        assert actor is principal and rule_id == "monthly-sales"
        if revoked:
            raise PermissionError("rule grant revoked")
        return SimpleNamespace(definition_hash="pinned-rule")

    def read_original(ref, *, actor_id, session_id):
        assert (ref, actor_id, session_id) == ("source", "owner", "owned")
        return SimpleNamespace(created_at="pinned-version"), b"changed" if revoked else b"synthetic"

    container = SimpleNamespace(
        data_query_rule_service=SimpleNamespace(require_query=require_rule),
        chat_attachment_store=SimpleNamespace(read_owned_original=read_original),
        observability_sink=JsonlSink(tmp_path / "audit"),
        release_id="runtime-version",
    )
    rules = {"monthly-sales": "pinned-rule"} if change == "rule_grant" else {}
    sources = (
        {
            "source": {
                "content_sha256": sha256(b"synthetic").hexdigest(),
                "source_version": "pinned-version",
            }
        }
        if change == "attachment"
        else {}
    )
    store.update(
        run_id,
        rules=rules,
        sources=sources,
        status="completed",
        events=[
            {"type": "start", "request_id": "original-chat"},
            {"type": "answer_delta", "content": "private result"},
            {"type": "done", "request_id": "original-chat"},
        ],
    )
    monkeypatch.setattr(
        online, "sessions", lambda *_: SimpleNamespace(current_revision=lambda _: 0)
    )

    def authorize(snapshot=None):
        return online.guard(store, run_id, principal, container, identities, snapshot=snapshot)

    http = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/chat/agent-runs/test/events",
            "headers": [],
            "state": {"authorization_audit_request_id": "observer-request"},
        }
    )
    response = online.response(
        store, run_id, authorize, **stream_authorization_audit(http, container, "owner")
    )
    assert response.headers["x-request-id"] == "observer-request"
    first_frame = await anext(response.body_iterator)
    assert "event: start" in first_frame
    revoked = True
    if change == "session":
        auth.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    with pytest.raises(HTTPException):
        authorize()
    tail = "".join([frame async for frame in response.body_iterator])
    (tmp_path / f"{change}.sse").write_text(first_frame + tail, encoding="utf-8", newline="\n")
    assert "agent_scope_changed" in tail
    assert "private result" not in tail and "event: done" not in tail
    (record,) = [
        json.loads(line) for line in (tmp_path / "audit/audit.jsonl").read_text().splitlines()
    ]
    assert (record["request_id"], record["actor_id"], record["outcome"], record["reason"]) == (
        "observer-request",
        "owner",
        "denied",
        "agent_scope_changed",
    )


@pytest.mark.anyio
async def test_observer_disconnect_and_repeated_submit_do_not_repeat_execution(harness):
    settings, principal, _ = harness
    release = asyncio.Event()
    calls = []

    async def invoke():
        calls.append("invoke")

        async def events():
            yield wire({"type": "start", "request_id": "one"})
            await release.wait()
            yield wire({"type": "answer_delta", "content": "done"})
            yield wire({"type": "done", "request_id": "one", "latency_ms": 1})

        return StreamingResponse(events())

    first = await online.submit(request(), principal, None, settings, None, invoke)
    run = first.headers["x-agent-run-id"]
    await asyncio.sleep(0.02)
    assert "start" in await anext(first.body_iterator)
    await first.body_iterator.aclose()
    second = await online.submit(request(), principal, None, settings, None, invoke)
    assert second.headers["x-agent-run-id"] == run
    with pytest.raises(HTTPException, match="agent_session_run_in_progress") as conflict:
        await online.submit(
            request().model_copy(update={"client_correlation_id": "two"}),
            principal,
            None,
            settings,
            None,
            invoke,
        )
    assert conflict.value.status_code == 409
    release.set()
    result = "".join([chunk async for chunk in second.body_iterator])
    assert "done" in result and calls == ["invoke"]
    state = online.store_for(settings).read(run)
    assert state["status"] == "completed"
    replay = await online.submit(request(), principal, None, settings, None, invoke)
    assert "answer_delta" in "".join([chunk async for chunk in replay.body_iterator])
    assert calls == ["invoke"]


@pytest.mark.anyio
@pytest.mark.parametrize("prior_status", ["failed", "interrupted"])
async def test_same_question_starts_a_new_turn_after_failure(
    harness, tmp_path, monkeypatch, prior_status
):
    from fastapi import Request, Response
    from app.api.sessions import list_messages
    from app.application.conversation.session_message_service import SessionMessageService
    from app.application.orchestration.bounded_agent_progress import publish_progress
    from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
    from app.infrastructure.persistence.sqlite_session_message_store import (
        SqliteSessionMessageStore,
    )

    settings, principal, _ = harness
    settings.flags = SimpleNamespace(
        resource_authorization_runtime_mode="off", bounded_chat_agent_v1=True
    )
    engine = make_engine(f"sqlite:///{(tmp_path / 'sessions.db').as_posix()}")
    init_db(engine)
    service = SessionMessageService(
        SqliteSessionMessageStore(make_session_factory(engine)),
        owned_mode=True,
        actor_id=principal.user_id,
    )
    monkeypatch.setattr(online, "sessions", lambda *a: service)
    original = request()
    service.create_session(session_type="dialogue", title="Test", session_id=original.session_id)

    def begin(question):
        return service.begin_turn(
            question.session_id,
            correlation_id=question.client_correlation_id,
            role="user",
            content=question.message,
            expected_revision=question.expected_session_revision,
            lease_seconds=300,
        )

    store = online.store_for(settings)
    state, _ = store.bind(principal.user_id, original, 300)
    old_id = state["run_id"]
    begin(original)
    store.update(old_id, status="running", attempt=1)
    store.append(old_id, {"type": "start", "request_id": "old-request"})
    publish_progress(store, old_id, "old-request", "execution")
    error = "agent_interrupted" if prior_status == "interrupted" else "egress_source_denied"
    if prior_status == "failed":
        online.finalize(store, old_id, state, service, status="failed", done=None, error=error)
    assert online.view(store.read(old_id))["status"] == prior_status
    assert service.turn_state(original.session_id).active == (prior_status == "interrupted")

    def read_history():
        return list_messages(
            original.session_id,
            Request({"type": "http"}),
            Response(),
            limit=10,
            service=service,
            principal=principal,
            settings=settings,
            container=None,
        )

    if prior_status == "interrupted":
        with monkeypatch.context() as live:
            live.setattr(online, "JOBS", {old_id: object()})
            assert read_history()[0].delivery_status == "pending"
    (old_message,) = read_history()
    assert (old_message.delivery_status, old_message.error_code) == ("failed", error)
    assert store.read(old_id)["attempt"] == 1
    assert service.turn_state(original.session_id).active == (prior_status == "interrupted")
    new = original.model_copy(
        update={
            "client_correlation_id": "two",
            "expected_session_revision": service.current_revision(original.session_id),
        }
    )

    async def invoke():
        turn = begin(new)
        assert not turn.idempotent_retry
        assert turn.user_message.message_id != old_message.message_id
        service.complete_turn(
            new.session_id,
            correlation_id=new.client_correlation_id,
            content="fresh answer",
            citations=None,
            request_id="new-request",
            expected_revision=turn.session_revision,
        )

        async def events():
            yield wire({"type": "start", "request_id": "new-request"})
            yield wire({"type": "answer_delta", "content": "fresh answer"})
            yield wire({"type": "done", "request_id": "new-request", "latency_ms": 1})

        return StreamingResponse(events())

    response = await online.submit(new, principal, None, settings, None, invoke)
    new_id = response.headers["x-agent-run-id"]
    assert new_id != old_id
    assert online.JOBS.get(new_id) is not None
    await online.JOBS[new_id]
    assert store.read(new_id)["status"] == "completed", store.read(new_id)["error"]
    assert "fresh answer" in "".join([chunk async for chunk in response.body_iterator])
    old = store.read(old_id)
    assert (old["status"], old["attempt"], old["error"]) == ("failed", 1, error)
    assert [e["type"] for e in old["events"]][-3:] == ["task_progress", "error", "done"]
    assert old["execution_progress"]["status"] == "failed"
    history = service.list_messages(new.session_id)
    assert [(m.content, m.delivery_status) for m in history] == [
        (original.message, "failed"),
        (new.message, "complete"),
        ("fresh answer", "complete"),
    ]
    assert not service.turn_state(new.session_id).active


@pytest.mark.anyio
async def test_cancel_retains_failure_and_prevents_late_answer(harness):
    settings, principal, _ = harness
    ready = asyncio.Event()

    async def invoke():
        async def events():
            yield wire({"type": "start", "request_id": "one"})
            ready.set()
            await asyncio.sleep(20)
            yield wire({"type": "answer_delta", "content": "must not publish"})

        return StreamingResponse(events())

    response = await online.submit(request(), principal, None, settings, None, invoke)
    run = response.headers["x-agent-run-id"]
    await ready.wait()
    task = online.JOBS[run]
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    state = online.store_for(settings).read(run)
    assert state["status"] == "cancelled"
    assert [e["type"] for e in state["events"]] == ["start", "error", "done"]
    assert state["events"][0]["request_id"] == state["events"][-1]["request_id"]


def test_run_view_never_exposes_sources_or_snapshots(harness):
    settings, principal, _ = harness
    store = online.store_for(settings)
    state, _ = store.bind(principal.user_id, request(), 300)
    from app.schemas.bounded_agent import BoundedAgentRunViewV1

    public = BoundedAgentRunViewV1.model_validate(online.view(state)).model_dump()
    assert public["status"] == "interrupted"
    assert public["deadline"] is None
    assert not {"payload", "sources", "rules", "transcript", "files"} & public.keys()


def test_knowledge_receipt_uses_bound_execution_and_committed_citations(monkeypatch):
    from datetime import UTC, datetime
    from app.domain.agent_run.goal_execution_result import GoalToolResultV1
    from app.domain.agent_run.supervisor_progress import (
        SupervisorTaskStateProjectionV1,
        SupervisorGoalStateProjectionV1,
    )
    from app.schemas.bounded_agent import KnowledgeExecutionReceipt

    now = datetime.now(UTC)
    result = GoalToolResultV1.build(
        node_id="node",
        goal_id="goal",
        requirement_id="r",
        request_id="req",
        trace_id="trace",
        actor_id="owner",
        release_id="runtime",
        parent_grant_hash="a" * 64,
        node_scope_hash="b" * 64,
        capability_id="knowledge_search",
        tool_name="knowledge_search",
        status="ok",
        started_at=now,
        completed_at=now,
        duration_ms=0,
        source_versions={"kb:one": "private-hash", "kb:two": "private-hash"},
        typed_payload=dict(
            payload_kind="document_excerpts.v1",
            excerpts=[
                dict(
                    excerpt_id="excerpt",
                    source_type="chunk",
                    text="private",
                    knowledge_base_id="one",
                    file_id="doc",
                    knowledge_base_lineage=dict(
                        source_kind="chunk",
                        kb_id="one",
                        kb_release_id="private-release",
                        content_version_id="private-content",
                        document_index_version_id="private-index",
                        document_id="doc",
                        document_revision_id="private-revision",
                        chunk_id="private-chunk",
                        content_hash="a" * 64,
                    ),
                )
            ],
        ),
    )
    supervisor = SupervisorTaskStateProjectionV1.build(
        request_id="req",
        agent_run_id="a" * 64,
        attempt=1,
        plan_hash="d" * 64,
        evidence_status="completed",
        analysis_status="completed",
        delivery_status="completed",
        goals=(
            SupervisorGoalStateProjectionV1(
                ordinal=1,
                goal_id="goal",
                requirement_id="r",
                goal_type="knowledge.question_answer",
                status="completed",
                result_hash=result.content_hash,
            ),
        ),
    )
    state = dict(
        status="completed",
        actor_id="owner",
        run_id="a" * 64,
        attempt=1,
        attempt_start=1,
        events=[
            dict(type="citations", items=[]),
            dict(type="start", request_id="req"),
            dict(
                type="citations", items=[dict(citation_id="c", file_id="doc", source_type="chunk")]
            ),
        ],
        knowledge_scope=dict(
            kb_ids=["one", "two", "unused"], releases={"one": "private-release", "two": "b"}
        ),
        knowledge_documents=[dict(kb_id="one", document_id="doc")],
        supervisor_goal_execution=dict(
            grant_hash="a" * 64, results={"node": result.model_dump(mode="json")}
        ),
    )
    monkeypatch.setattr(api, "owned", lambda run_id, principal: (None, None, state))
    monkeypatch.setattr(api, "view", lambda state: {"supervisor_state": supervisor})
    receipt = api.get_run(state["run_id"], "owner")["knowledge_receipt"]
    assert KnowledgeExecutionReceipt.model_validate(receipt).model_dump() == {
        "selected_kb_ids": ["one", "two"],
        "citations": [{"citation_id": "c", "file_id": "doc", "kb_id": "one"}],
    }
    for change in (
        dict(actor_id="other"),
        dict(attempt=2),
        dict(status="failed"),
        dict(knowledge_documents=[]),
        dict(
            knowledge_documents=state["knowledge_documents"]
            + [dict(kb_id="two", document_id="doc")]
        ),
        dict(knowledge_scope=dict(kb_ids=["one", "two"], releases={"one": "changed", "two": "b"})),
        dict(knowledge_scope=dict(kb_ids=["one"], releases={"one": "private-release", "two": "b"})),
    ):
        assert online.knowledge_execution_receipt(state | change, supervisor) is None
    state["supervisor_goal_execution"]["results"]["node"]["source_versions"].pop("kb:two")
    assert online.knowledge_execution_receipt(state, supervisor) is None


def test_run_view_exposes_only_public_supervisor_plan_progress():
    from app.domain.agent_run.supervisor_progress import SupervisorTaskPlanProjectionV1
    from app.domain.agent_run.task_progress_v2 import ExecutionTaskProgressV2
    from app.schemas.bounded_agent import BoundedAgentRunViewV1

    projection = SupervisorTaskPlanProjectionV1(
        plan_hash="a" * 64,
        goals=(
            {
                "ordinal": 1,
                "goal_id": "sales",
                "requirement_id": "sales-requirement",
                "goal_type": "business.customer_orders",
                "depends_on_goal_ids": (),
            },
        ),
    )
    progress = ExecutionTaskProgressV2(
        request_id="request",
        agent_run_id="b" * 64,
        sequence=1,
        plan_revision=1,
        phase="planning",
        supervisor_plan=projection,
    )
    public = BoundedAgentRunViewV1.model_validate(
        online.view(
            {
                "schema_version": "bounded-chat-run.v1",
                "run_id": "b" * 64,
                "session_id": "session",
                "status": "running",
                "created_at": 1.0,
                "updated_at": 1.0,
                "deadline": None,
                "attempt": 1,
                "model_calls": 0,
                "error": None,
                "attempt_start": 0,
                "events": [],
                "files": [],
                "execution_progress": progress.model_dump(mode="json"),
            }
        )
    ).model_dump()
    assert public["supervisor_plan"]["plan_hash"] == "a" * 64
    assert public["execution_progress"]["supervisor_plan"]["goals"][0]["goal_id"] == "sales"
    assert "content" not in public["supervisor_plan"]["goals"][0]


def test_finalize_projects_partial_answer_as_limited_supervisor_delivery(
    monkeypatch,
):
    from app.application.orchestration import bounded_agent_online as online

    class Store:
        def __init__(self):
            self.state = {
                "run_id": "b" * 64,
                "session_id": "session",
                "status": "running",
                "attempt": 1,
                "attempt_start": 0,
                "created_at": 1.0,
                "updated_at": 1.0,
                "memory_revision": 1,
                "error": None,
                "events": [
                    {
                        "type": "start",
                        "request_id": "request-1",
                        "session_id": "session",
                        "timestamp": "2026-11-18T00:00:00Z",
                    },
                    {
                        "type": "answer_view",
                        "view_model": {
                            "status": "partial",
                            "content_hash": "a" * 64,
                        },
                    },
                ],
                "execution_progress": {
                    "schema_version": "execution-task-progress.v2",
                    "request_id": "request-1",
                    "agent_run_id": "b" * 64,
                    "sequence": 1,
                    "plan_revision": 1,
                    "phase": "analysis",
                    "status": "running",
                    "nodes": [],
                },
                "supervisor_plan": {
                    "plan_id": "plan-1",
                    "plan_revision": 1,
                    "content_hash": "c" * 64,
                    "packet": {
                        "request_id": "request-1",
                        "session_id": "session",
                        "trace_id": "trace-1",
                        "actor_id": "actor-1",
                    },
                    "planning": {
                        "requirements": [
                            {
                                "requirement_id": "requirement-1",
                                "text": "partial",
                                "goal_type": "business.customer_orders",
                                "depends_on": [],
                            }
                        ],
                        "multi_goal_handoff": None,
                    },
                },
                "supervisor_goal_execution": {
                    "results": {},
                    "in_flight": [],
                    "in_flight_goals": {},
                },
                "rules": {},
                "sources": {},
            }

        def read(self, run_id):
            assert run_id == self.state["run_id"]
            return self.state

        def change(self, run_id, callback):
            assert run_id == self.state["run_id"]
            callback(self.state)
            return self.state

    class Sessions:
        def current_revision(self, session_id):
            assert session_id == "session"
            return 1

    store = Store()
    published = []

    def publish(store, run_id, request_id, phase, status="running", **kwargs):
        published.append((phase, status))
        return None

    monkeypatch.setattr(
        "app.application.orchestration.bounded_agent_progress.publish_progress",
        publish,
    )
    online.finalize(
        store,
        store.state["run_id"],
        store.state.copy(),
        Sessions(),
        status="completed",
        done={"type": "done", "request_id": "request-1", "latency_ms": 1},
    )

    assert published == [("delivery", "limited")]


@pytest.mark.parametrize("model_calls", [4, 18, 200])
def test_task_list_and_detail_return_high_call_counts_without_private_state(
    harness, monkeypatch, model_calls
):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    settings, principal, service = harness
    store = online.store_for(settings)
    state, _ = store.bind(principal.user_id, request(), 300)
    store.update(state["run_id"], model_calls=model_calls, status="completed")
    monkeypatch.setattr(api, "get_settings", lambda: settings)
    monkeypatch.setattr(api, "get_container", lambda: None)
    monkeypatch.setattr(api, "get_identity_service", lambda *args: None)
    monkeypatch.setattr(api, "sessions", lambda *args: service)
    monkeypatch.setattr(api, "guard", lambda store, run_id, *args: store.read(run_id))
    monkeypatch.setattr(api, "owned", lambda run_id, actor: (store, None, store.read(run_id)))
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.require_authenticated] = lambda: principal
    app.dependency_overrides[api.router.dependencies[0].dependency] = lambda: None
    with TestClient(app) as client:
        listed = client.get(api.router.prefix, params={"session_id": "owned"})
        detail = client.get(f"{api.router.prefix}/{state['run_id']}")
    assert listed.status_code == detail.status_code == 200
    assert listed.json()[0] == detail.json()
    assert detail.json()["model_calls"] == model_calls
    assert not {"payload", "sources", "rules", "transcript", "files"} & detail.json().keys()


@pytest.mark.anyio
async def test_existing_delivery_failure_is_not_reported_as_completed(harness):
    settings, principal, _ = harness

    async def invoke():
        async def events():
            for event in [
                {"type": "start", "request_id": "one"},
                {"type": "task_progress", "progress": {"status": "failed"}},
                {"type": "answer_delta", "content": "Insufficient verified facts"},
                {"type": "done", "request_id": "one", "latency_ms": 1},
            ]:
                yield wire(event)

        return StreamingResponse(events())

    response = await online.submit(request(), principal, None, settings, None, invoke)
    run = response.headers["x-agent-run-id"]
    await online.JOBS[run]
    state = online.store_for(settings).read(run)
    assert state["status"] == "failed"
    assert [e["type"] for e in state["events"]][-3:] == ["answer_delta", "error", "done"]


@pytest.mark.anyio
async def test_legacy_request_deadline_cancels_work_and_preserves_failure(harness):
    import time

    settings, principal, service = harness
    store = online.store_for(settings)
    state, _ = store.bind(principal.user_id, request(), 300)
    run = state["run_id"]
    store.update(run, deadline=time.time() + 0.03)

    async def invoke():
        await asyncio.sleep(10)
        raise AssertionError("deadline must interrupt execution")

    await online.execute(store, run, invoke, lambda: None, service, False)
    state = online.store_for(settings).read(run)
    assert state["status"] == "failed" and state["error"] == "agent_deadline"
    assert state["events"][-1]["type"] == "done" and state["files"] == []
    assert [e["type"] for e in state["events"]] == ["start", "error", "done"]


@pytest.mark.anyio
async def test_new_request_execution_is_not_limited_by_session_lease_duration(harness):
    settings, principal, _ = harness
    settings.session_memory_turn_lease_seconds = 0.01

    async def invoke():
        await asyncio.sleep(0.03)

        async def events():
            yield wire({"type": "start", "request_id": "one"})
            yield wire({"type": "answer_delta", "content": "complete"})
            yield wire({"type": "done", "request_id": "one", "latency_ms": 30})

        return StreamingResponse(events())

    response = await online.submit(request(), principal, None, settings, None, invoke)
    run = response.headers["x-agent-run-id"]
    await online.JOBS[run]
    state = online.store_for(settings).read(run)
    assert state["deadline"] is None and state["status"] == "completed"
    assert not any(event["type"] == "error" for event in state["events"])


@pytest.mark.anyio
async def test_running_agent_renews_at_configured_lease_interval_and_stops_on_done(harness):
    settings, principal, service = harness
    settings.session_memory_turn_lease_seconds = 0.06
    renewed = []
    ready = asyncio.Event()
    loop = asyncio.get_running_loop()

    def renew(session_id, *, correlation_id):
        renewed.append((session_id, correlation_id))
        if len(renewed) == 2:
            loop.call_soon_threadsafe(ready.set)
        return True

    service._renew_agent_turn_lease = renew

    async def invoke():
        async def events():
            yield wire({"type": "start", "request_id": "one"})
            await asyncio.wait_for(ready.wait(), 1)
            yield wire({"type": "done", "request_id": "one", "latency_ms": 1})

        return StreamingResponse(events())

    response = await online.submit(request(), principal, None, settings, None, invoke)
    run = response.headers["x-agent-run-id"]
    await online.JOBS[run]
    count = len(renewed)
    await asyncio.sleep(0.03)
    assert len(renewed) == count and count >= 2
    assert set(renewed) == {("owned", "one")}
    assert online.store_for(settings).read(run)["status"] == "completed"


@pytest.mark.anyio
@pytest.mark.parametrize("condition", ["unlimited", "legacy_live", "legacy_expired", "cancelled"])
async def test_resume_reuses_original_run_and_respects_legacy_deadline(
    harness, monkeypatch, condition
):
    import time
    from fastapi import HTTPException
    from app.api import chat

    settings, principal, service = harness
    principal.role = SimpleNamespace(value="employee")
    store = online.store_for(settings)
    state, _ = store.bind(principal.user_id, request(), 300)
    run = state["run_id"]
    deadline = (
        time.time() + 60
        if condition == "legacy_live"
        else time.time() - 60
        if condition == "legacy_expired"
        else None
    )
    store.append(run, {"type": "start", "request_id": "first-attempt"})
    store.append(run, {"type": "done", "request_id": "first-attempt", "latency_ms": 1})
    store.update(
        run,
        status="cancelled" if condition == "cancelled" else "failed",
        deadline=deadline,
        model_calls=18,
        attempt=1,
    )
    calls = []

    async def invoke(*args):
        calls.append(args[0])

        async def events():
            yield wire({"type": "start", "request_id": "second-attempt"})
            yield wire({"type": "done", "request_id": "second-attempt", "latency_ms": 1})

        return StreamingResponse(events())

    monkeypatch.setattr(api, "owned", lambda *a: (store, lambda: store.read(run), store.read(run)))
    monkeypatch.setattr(api, "get_container", lambda: None)
    monkeypatch.setattr(api, "get_settings", lambda: settings)
    monkeypatch.setattr(api, "sessions", lambda *a: service)
    monkeypatch.setattr(chat, "_chat", invoke)
    if condition in {"legacy_expired", "cancelled"}:
        with pytest.raises(HTTPException) as exc:
            await api.resume(run, None, principal)
        assert exc.value.status_code == 409 and not calls
    else:
        await api.resume(run, None, principal)
        await online.JOBS[run]
        final = store.read(run)
        assert final["status"] == "completed" and final["deadline"] == deadline
        assert final["run_id"] == run and final["input_hash"] == state["input_hash"]
        assert final["created_at"] == state["created_at"] and final["model_calls"] == 18
        assert len(calls) == 1 and calls[0].client_correlation_id == request().client_correlation_id
        assert api.get_run(run, principal)["request_id"] == "second-attempt"
        stream = api.events(run, principal=principal)
        replay = "".join([chunk async for chunk in stream.body_iterator])
        assert "second-attempt" in replay and "first-attempt" not in replay


@pytest.mark.anyio
async def test_authorization_failure_before_start_releases_background_job(harness):
    settings, principal, service = harness
    store = online.store_for(settings)
    state, _ = store.bind(principal.user_id, request(), 300)

    def denied():
        raise PermissionError("revoked")

    async def invoke():
        raise AssertionError("must not execute")

    run = state["run_id"]
    task = asyncio.create_task(online.execute(store, run, invoke, denied, service, False))
    online.JOBS[run] = task
    await task
    assert run not in online.JOBS and store.read(run)["status"] == "failed"


@pytest.mark.parametrize("change", ["revision", "expired", "removed_kb", "disabled_document"])
def test_replay_revalidates_knowledge_authority_and_document_state(tmp_path, monkeypatch, change):
    from datetime import UTC, datetime, timedelta
    import time
    from app.infrastructure.storage.bounded_agent_runs import AgentRunStore

    store = AgentRunStore(tmp_path / "runs")
    state, _ = store.bind("owner", request(), 300)
    store.update(
        state["run_id"],
        knowledge_scope={
            "kb_ids": ["policy"],
            "authorization_revision": 2,
            "expires_at": time.time() - 1 if change == "expired" else time.time() + 300,
        },
        knowledge_documents=[{"kb_id": "policy", "document_id": "doc"}],
    )
    principal = SimpleNamespace(user_id="owner", session_id="auth")
    identities = SimpleNamespace(
        store=SimpleNamespace(
            get_session=lambda _: SimpleNamespace(
                revoked_at=None, expires_at=datetime.now(UTC) + timedelta(hours=1)
            )
        ),
        authorization=SimpleNamespace(
            resolve=lambda _: SimpleNamespace(
                authorization_revision=3 if change == "revision" else 2
            )
        ),
    )
    container = SimpleNamespace(
        knowledge_base_change_store=SimpleNamespace(
            get_document=lambda *a: SimpleNamespace(
                emergency_disabled=change == "disabled_document", tombstoned_at=None
            )
        )
    )
    monkeypatch.setattr(
        online, "sessions", lambda *a: SimpleNamespace(current_revision=lambda _: 0)
    )
    with pytest.raises(PermissionError):
        online._guard(
            store,
            state["run_id"],
            principal,
            container,
            identities,
            lambda actor: {"kb_ids": [] if change == "removed_kb" else ["policy"]},
        )
