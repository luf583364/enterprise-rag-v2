import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api import chat as chat_api
from app.api import bounded_agent as bounded_agent_api
from app.api import sessions as sessions_api
from app.application.conversation.session_message_service import SessionMessageService
from app.application.orchestration import bounded_agent_online as online
from app.core.config import FeatureFlags
from app.core.flags import require_flag
from app.domain.agent_run.answer_view_model import (
    AnswerViewModelV1,
    CitationItemV2,
    SummaryBlockV1,
)
from app.domain.agent_run.supervisor_progress import SupervisorTaskPlanProjectionV1
from app.domain.agent_run.task_progress_v2 import ExecutionTaskProgressV2
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_session_message_store import (
    SqliteSessionMessageStore,
)
from app.main import app
from app.schemas.events import (
    AnswerDeltaEvent,
    AnswerViewEvent,
    DoneEvent,
    StartEvent,
    TaskProgressEvent,
)
from app.tests._delivery_contract_fixtures import NOW, delivery_plan, order_binding


def _events(body: str) -> list[dict]:
    parsed = []
    for block in body.split("\n\n"):
        data = "\n".join(
            line.removeprefix("data: ") for line in block.splitlines() if line.startswith("data: ")
        )
        if data:
            parsed.append(json.loads(data))
    return parsed


def test_supervisor_http_sse_bridge_persists_one_run_and_one_event_tail(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{(tmp_path / 'primary-memory.db').as_posix()}")
    init_db(engine)
    (tmp_path / "bounded-chat-runs").mkdir()
    session_store = SqliteSessionMessageStore(make_session_factory(engine))
    session_service = SessionMessageService(
        session_store,
        owned_mode=True,
        actor_id="supervisor-http-actor",
    )
    session_service.create_session(
        session_type="qa",
        title="Supervisor HTTP bridge",
        session_id="supervisor-http-session",
    )
    principal = SimpleNamespace(user_id="supervisor-http-actor", session_id="auth-session")
    flags = FeatureFlags.model_construct()
    flags = flags.model_copy(
        update={
            "bounded_chat_agent_v1": True,
            "bounded_supervisor_v1": True,
            "shared_context_tool": True,
            "conversation_memory_actions": True,
            "server_session_memory": True,
            "resource_authorization_runtime_mode": "legacy",
        }
    )
    settings = SimpleNamespace(
        canonical_organization_id="test-org",
        office_artifact_root=tmp_path / "office",
        session_memory_max_tokens=4096,
        session_memory_turn_lease_seconds=300,
        session_memory_max_turns=20,
        server_session_memory_mode="primary",
        normalized_chat_response_mode="stream",
        flags=flags,
    )
    container = SimpleNamespace(
        answer_service=None,
        chat_attachment_store=None,
        db_service=None,
        generator=None,
        release_id="offline-supervisor-http",
        observability_sink=SimpleNamespace(record_audit=lambda _record: None),
        outbox=None,
        session_message_store=session_store,
    )

    class SessionService:
        def current_revision(self, _session_id):
            return 0

        def fail_turn(self, *_args, **_kwargs):
            return None

        async def _renew_agent_turn_lease(self, *_args, **_kwargs):
            return True

    service = SessionService()

    def answer_view() -> AnswerViewModelV1:
        plan = delivery_plan()
        return AnswerViewModelV1.create(
            view_model_id="supervisor-http-answer",
            delivery_plan_ref=plan.to_ref(),
            request_id="supervisor-http-request",
            trace_id="supervisor-http-request",
            status="ready",
            locale="zh-CN",
            timezone="Asia/Shanghai",
            data_as_of=NOW,
            blocks=(
                SummaryBlockV1(
                    block_id="supervisor-http-summary",
                    order=0,
                    binding=order_binding(),
                    body="offline governed supervisor result",
                ),
            ),
            citations=(
                CitationItemV2(
                    citation_id="citation-1",
                    evidence_id="evidence-1",
                    source_type="db_row",
                    table_id="sales-order",
                ),
            ),
            reason_codes=("DELIVERY_READY",),
            created_at=NOW,
        )

    class FakeAgent:
        async def stream(self, *_args, **_kwargs):
            current_run = online.CURRENT_RUN.get()
            run_id = current_run[1] if current_run is not None else "supervisor-http-run"
            yield StartEvent(
                request_id="supervisor-http-request",
                session_id="supervisor-http-session",
                timestamp="2026-11-18T00:00:00+00:00",
            )
            yield TaskProgressEvent(
                progress=ExecutionTaskProgressV2(
                    request_id="supervisor-http-request",
                    agent_run_id=run_id,
                    sequence=1,
                    plan_revision=1,
                    phase="delivery",
                    status="completed",
                    supervisor_plan=SupervisorTaskPlanProjectionV1(plan_hash="a" * 64),
                )
            )
            yield AnswerViewEvent(view_model=answer_view())
            yield AnswerDeltaEvent(content="offline governed supervisor result")
            yield DoneEvent(request_id="supervisor-http-request", latency_ms=1)

    monkeypatch.setattr(online, "sessions", lambda *_args: service)
    monkeypatch.setattr(online, "guard", lambda store, run_id, *_args: store.read(run_id))
    monkeypatch.setattr(bounded_agent_api, "build_agent", lambda *_args: FakeAgent())
    monkeypatch.setattr(bounded_agent_api, "get_settings", lambda: settings)
    monkeypatch.setattr(bounded_agent_api, "get_container", lambda: container)
    monkeypatch.setattr(bounded_agent_api, "get_identity_service", lambda _: None)
    monkeypatch.setattr(bounded_agent_api, "guard", lambda store, run_id, *_: store.read(run_id))
    monkeypatch.setattr(chat_api, "get_identity_service", lambda _settings: None)
    app.dependency_overrides[chat_api.get_container] = lambda: container
    app.dependency_overrides[chat_api.get_settings] = lambda: settings
    app.dependency_overrides[chat_api.resolve_chat_memory_principal] = lambda: principal
    app.dependency_overrides[chat_api.resolve_role] = lambda: "system"
    app.dependency_overrides[require_flag("chat_api")] = lambda: None
    app.dependency_overrides[require_flag("bounded_chat_agent_v1")] = lambda: None
    app.dependency_overrides[bounded_agent_api.require_authenticated] = lambda: principal
    app.dependency_overrides[sessions_api.resolve_session_principal] = lambda: principal
    app.dependency_overrides[sessions_api.get_session_message_service] = lambda: session_service

    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/chat",
                json={
                    "message": "offline supervisor HTTP bridge",
                    "session_id": "supervisor-http-session",
                    "client_correlation_id": "supervisor-http-turn",
                    "expected_session_revision": 0,
                    "stream": True,
                },
            )
            assert response.status_code == 200
            run_id = response.headers["x-agent-run-id"]
            detail = client.get(f"/api/chat/agent-runs/{run_id}")
            tail = client.get(f"/api/chat/agent-runs/{run_id}/events?after=2")
            history = client.get("/api/sessions/supervisor-http-session/messages")
            assert detail.status_code == tail.status_code == history.status_code == 200

        assert response.headers["content-type"].startswith("text/event-stream")
        observed = _events(response.text)
        assert [event["type"] for event in observed] == [
            "start",
            "task_progress",
            "answer_view",
            "answer_delta",
            "done",
        ], observed
        assert observed[1]["progress"]["supervisor_plan"]["plan_hash"] == "a" * 64
        task = detail.json()
        saved = history.json()[-1]
        assert task["status"] == "completed" and saved["delivery_status"] == "complete"
        assert task["run_id"] == run_id == observed[1]["progress"]["agent_run_id"]
        assert task["session_id"] == saved["session_id"] == observed[0]["session_id"]
        assert task["request_id"] == saved["request_id"] == observed[-1]["request_id"]
        assert _events(tail.text) == observed[2:]
        assert saved["content"] == observed[3]["content"]
        restored = saved["structured_result"]["answer_view_model"]
        assert restored["content_hash"] == observed[2]["view_model"]["content_hash"]
        assert restored["citations"] == observed[2]["view_model"]["citations"]

        state = online.store_for(settings).read(response.headers["x-agent-run-id"])
        assert state["runner_id"] == "deep-agents-supervisor.v1"
        assert state["status"] == "completed"
        assert [event["type"] for event in state["events"]] == [
            "start",
            "task_progress",
            "answer_view",
            "answer_delta",
            "done",
        ]
        messages = session_service.list_messages("supervisor-http-session")
        assert [(message.role, message.delivery_status) for message in messages] == [
            ("user", "complete"),
            ("assistant", "complete"),
        ]
        assert messages[-1].request_id == "supervisor-http-request"
        assert messages[-1].content == "offline governed supervisor result"
        assert session_service.current_revision("supervisor-http-session") == 2

        receipt_path = tmp_path / "supervisor-http-sse-receipt.json"
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt_path.write_text(
            json.dumps(
                {
                    "schema_version": "supervisor-http-sse-bridge-receipt.v1",
                    "status": "passed",
                    "transport": "FastAPI TestClient",
                    "upstream": "deterministic local stream substitute",
                    "runner_id": state["runner_id"],
                    "run_id": state["run_id"],
                    "event_types": [event["type"] for event in state["events"]],
                    "plan_hash": observed[1]["progress"]["supervisor_plan"]["plan_hash"],
                    "final_status": state["status"],
                    "history": {
                        "session_id": "supervisor-http-session",
                        "message_count": len(messages),
                        "assistant_request_id": messages[-1].request_id,
                        "assistant_delivery_status": messages[-1].delivery_status,
                        "session_revision": session_service.current_revision(
                            "supervisor-http-session"
                        ),
                    },
                    "real_model_or_business_system": False,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        replay_dir = receipt_path.parent / "frontend-replay"
        replay_dir.mkdir(parents=True, exist_ok=True)
        (replay_dir / "supervisor-http-sse-replay.json").write_text(
            json.dumps(
                {
                    "name": "supervisor-http-sse-replay",
                    "expected": "success",
                    "events": observed,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    finally:
        app.dependency_overrides.clear()
        online.JOBS.clear()
