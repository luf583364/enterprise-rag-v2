from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.responses import StreamingResponse

from app.application.conversation.server_memory_service import ServerMemoryService
from app.application.orchestration import bounded_agent_online as online
from app.core.config import FeatureFlags, Settings
from app.domain.agent_run.task_progress_v2 import ExecutionTaskProgressV2
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_session_message_store import (
    SqliteSessionMessageStore,
)
from app.application.conversation.session_message_service import SessionMessageService
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, DoneEvent, StartEvent, TaskProgressEvent, sse


def test_supervisor_http_sse_server_memory_history_bridge(tmp_path, monkeypatch):
    flags = FeatureFlags(_env_file=None).model_copy(
        update={
            "server_session_memory": True,
            "shared_context_tool": True,
            "conversation_memory_actions": True,
            "bounded_chat_agent_v1": True,
            "multi_goal_route_entry_v1": True,
            "goal_execution_resolution_v1": True,
            "multi_goal_execution_v1": True,
            "query_envelope_v1": True,
            "goal_routing_v1": True,
            "authorized_scope_grant": True,
            "route_plan_v1": True,
            "pending_route_state": True,
            "knowledge_base_snapshot_pinning": True,
            "document_rag_primary_v1": True,
            "analysis_directive_v1": True,
            "knowledge_semantic_analysis_v1": True,
            "bounded_supervisor_v1": True,
            "bounded_supervisor_stop_v1": False,
        }
    )
    monkeypatch.setattr(Settings, "flags", property(lambda _settings: flags))

    engine = make_engine(f"sqlite:///{(tmp_path / 'server-memory.db').as_posix()}")
    init_db(engine)
    message_store = SqliteSessionMessageStore(make_session_factory(engine))
    sessions = SessionMessageService(message_store, owned_mode=True, actor_id="memory-actor")
    sessions.create_session(
        session_type="dialogue",
        title="Supervisor memory bridge",
        session_id="supervisor-memory-session",
    )

    settings = Settings(server_session_memory_mode="primary", _env_file=None)
    settings.office_artifact_root = tmp_path / "office"
    principal = SimpleNamespace(user_id="memory-actor", session_id="auth-memory")
    container = SimpleNamespace(session_message_store=message_store)
    request = ChatRequest(
        message="受控 Supervisor 历史回放",
        session_id="supervisor-memory-session",
        client_correlation_id="supervisor-memory-turn",
        expected_session_revision=0,
        execution_progress_version="execution-task-progress.v2",
        stream=True,
    )
    memory = ServerMemoryService(sessions, settings)
    prepared = memory.prepare(request)
    monkeypatch.setattr(online, "guard", lambda store, run_id, *_args: store.read(run_id))
    online.JOBS.clear()

    async def invoke():
        active = online.CURRENT_RUN.get()
        assert active is not None
        run_id = active[1]
        request_id = "supervisor-memory-request"
        progress = ExecutionTaskProgressV2(
            request_id=request_id,
            agent_run_id=run_id,
            sequence=1,
            plan_revision=1,
            phase="delivery",
            status="completed",
        )

        async def upstream():
            yield StartEvent(
                request_id=request_id,
                session_id=request.session_id,
                timestamp="2026-11-18T00:00:00+00:00",
            )
            yield TaskProgressEvent(progress=progress)
            yield AnswerDeltaEvent(content="已通过受控 Supervisor 历史链路。")
            yield DoneEvent(request_id=request_id, latency_ms=1)

        return StreamingResponse(
            (
                sse(event)
                async for event in memory.wrap_stream(
                    upstream(),
                    prepared,
                    retrieval_progress_text="",
                )
            ),
            media_type="text/event-stream",
        )

    async def run():
        response = await online.submit(
            request,
            principal,
            container,
            settings,
            None,
            invoke,
        )
        run_id = response.headers["x-agent-run-id"]
        body = "".join([chunk async for chunk in response.body_iterator])
        # Completed jobs remove themselves before the response iterator closes.
        if job := online.JOBS.get(run_id):
            await job
        return run_id, body

    run_id, body = asyncio.run(run())
    store = online.store_for(settings)
    state = store.read(run_id)
    history = sessions.list_messages(request.session_id)
    assistant = history[-1]

    observed = [
        json.loads(
            "\n".join(
                line.removeprefix("data: ")
                for line in block.splitlines()
                if line.startswith("data: ")
            )
        )
        for block in body.split("\n\n")
        if any(line.startswith("data: ") for line in block.splitlines())
    ]
    assert [event["type"] for event in observed] == [
        "start",
        "task_progress",
        "answer_delta",
        "done",
    ]
    assert state["runner_id"] == "deep-agents-supervisor.v1"
    assert state["status"] == "completed"
    assert [event["type"] for event in state["events"]] == [
        "start",
        "task_progress",
        "answer_delta",
        "done",
    ]
    assert assistant.delivery_status == "complete"
    assert assistant.content == "已通过受控 Supervisor 历史链路。"
    assert assistant.structured_result["execution_progress"]["request_id"] == (
        "supervisor-memory-request"
    )

    receipt_dir = Path(".tmp/verification/supervisor-mainline/server-memory-bridge")
    receipt_dir.mkdir(parents=True, exist_ok=True)
    (receipt_dir / "supervisor-server-memory-receipt.json").write_text(
        json.dumps(
            {
                "schema_version": "supervisor-server-memory-bridge-receipt.v1",
                "status": "passed",
                "runner_id": state["runner_id"],
                "run_id": run_id,
                "event_types": [event["type"] for event in state["events"]],
                "run_status": state["status"],
                "history": {
                    "message_count": len(history),
                    "assistant_delivery_status": assistant.delivery_status,
                    "assistant_content": assistant.content,
                    "execution_progress_request_id": assistant.structured_result[
                        "execution_progress"
                    ]["request_id"],
                },
                "real_model_or_business_system": False,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (receipt_dir / "supervisor-server-memory-replay.json").write_text(
        json.dumps(
            {
                "name": "supervisor-server-memory-history-bridge",
                "expected": "success",
                "events": observed,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
