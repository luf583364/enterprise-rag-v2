"""Submit must share an idle-session scan without reusing it after recovery."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, HTTPException

from app.application.orchestration import bounded_agent_online as online
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore
from app.tests.test_bounded_agent_online import harness, request


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_submit_verifies_each_prior_journal_once_and_rejects_corruption(harness, monkeypatch):
    settings, principal, _ = harness
    store = online.store_for(settings)
    old, _ = store.bind(principal.user_id, request(), 300)
    run_id = old["run_id"]
    store.append(run_id, {"type": "done", "request_id": "previous"})
    store.update(run_id, status="completed")
    scans, reads = [], []
    list_runs, read = AgentRunStore.list, AgentRunStore.read

    def track_list(self, actor, session):
        scans.append((actor, session))
        return list_runs(self, actor, session)

    def track_read(self, key):
        if key == run_id:
            reads.append(key)
        return read(self, key)

    async def execute(*args, **kwargs):
        return None

    monkeypatch.setattr(AgentRunStore, "list", track_list)
    monkeypatch.setattr(AgentRunStore, "read", track_read)
    monkeypatch.setattr(online, "execute", execute)
    monkeypatch.setattr(online, "JOBS", {})
    current = request().model_copy(update={"client_correlation_id": "next"})
    response = await online.submit(current, principal, None, settings, None, None)
    new_id = response.headers["x-agent-run-id"]
    await online.JOBS.pop(new_id)
    assert scans == [(principal.user_id, current.session_id)]
    assert reads == [run_id]
    store.update(new_id, status="completed")
    (store.path(run_id) / "events.jsonl").write_bytes(b"bad")
    later = current.model_copy(update={"client_correlation_id": "later"})
    with pytest.raises(HTTPException, match="agent_event_journal_changed") as rejected:
        await online.submit(later, principal, None, settings, None, None)
    assert rejected.value.status_code == 409
    assert store.find_for_turn(principal.user_id, later.session_id, "later") is None


@pytest.mark.anyio
async def test_recovery_releases_store_lock_then_rechecks_other_writer(harness, monkeypatch):
    settings, principal, _ = harness
    store = online.store_for(settings)
    old, _ = store.bind(principal.user_id, request(), 300)
    store.update(old["run_id"], deadline=1)
    finalize = online.finalize
    competing = request().model_copy(update={"client_correlation_id": "competing"})

    def recover(*args, **kwargs):
        finalize(*args, **kwargs)
        other = AgentRunStore(store.root)
        result = pool.submit(other.bind, principal.user_id, competing, 300)
        assert result.result(timeout=5)[1]

    monkeypatch.setattr(online, "finalize", recover)
    current = request().model_copy(update={"client_correlation_id": "next"})
    with ThreadPoolExecutor(max_workers=1) as pool:
        with pytest.raises(HTTPException, match="agent_session_run_in_progress") as conflict:
            await online.submit(current, principal, None, settings, None, None)
    assert conflict.value.status_code == 409
    assert store.read(old["run_id"])["error"] == "agent_deadline"
    assert store.find_for_turn(principal.user_id, current.session_id, "next") is None
    assert (
        store.find_for_turn(principal.user_id, current.session_id, "competing")["status"]
        == "accepted"
    )


@pytest.mark.anyio
async def test_restart_finalizes_before_stop_and_allows_only_matching_replay(harness):
    settings, principal, _ = harness
    settings.flags = SimpleNamespace(bounded_supervisor_v1=True, bounded_supervisor_stop_v1=True)
    store = online.store_for(settings)
    old, _ = store.bind(principal.user_id, request(), 300)
    current = request().model_copy(update={"client_correlation_id": "next"})
    with pytest.raises(HTTPException, match="agent_supervisor_stopped") as stopped:
        await online.submit(current, principal, None, settings, None, None)
    assert stopped.value.status_code == 503
    assert store.read(old["run_id"])["error"] == "agent_interrupted"
    replay = await online.submit(request(), principal, None, settings, None, None)
    assert replay.headers["x-agent-run-id"] == old["run_id"]
    changed = request().model_copy(update={"message": "different"})
    with pytest.raises(HTTPException, match="agent_request_input_conflict"):
        await online.submit(changed, principal, None, settings, None, None)


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["manifest", "recovery"])
async def test_submit_never_returns_unexpected_storage_or_recovery_diagnostics(harness, failure):
    settings, principal, service = harness
    store = online.store_for(settings)
    old, _ = store.bind(principal.user_id, request(), 300)
    if failure == "manifest":
        (store.path(old["run_id"]) / "state.json").write_text("bad manifest", encoding="utf-8")
    else:

        def fail_turn(*args, **kwargs):
            raise ValueError("agent_session_run_in_progress private diagnostics")

        service.fail_turn = fail_turn

    app = FastAPI()

    @app.post("/submit")
    async def submit():
        return await online.submit(request(), principal, None, settings, None, None)

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test", trust_env=False
    ) as client:
        response = await client.post("/submit")
    assert response.status_code == 500
    assert response.text == "Internal Server Error"
