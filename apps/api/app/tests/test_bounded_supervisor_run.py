import json
from types import SimpleNamespace

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
import pytest

from app.api import bounded_agent as api
from app.api import chat
from app.application.orchestration import bounded_agent_online as online
from app.application.orchestration.bounded_agent_online import require_runner_execution
from app.infrastructure.storage.bounded_agent_runs import (
    AgentRunStore,
    LEGACY_RUNNER,
    SUPERVISOR_RUNNER,
    run_runner,
)
from app.tests.test_bounded_agent_online import harness, request as online_request
from app.tests.test_bounded_chat_agent import request


@pytest.mark.parametrize(
    "initial,subsequent",
    [
        (LEGACY_RUNNER, SUPERVISOR_RUNNER),
        (SUPERVISOR_RUNNER, LEGACY_RUNNER),
    ],
)
def test_run_retains_runner_across_toggle_and_store_reopen(tmp_path, initial, subsequent):
    store = AgentRunStore(tmp_path / "runs")
    state, fresh = store.bind("owner", request(), 300, runner_id=initial)
    assert fresh
    reopened = AgentRunStore(store.root)
    rebound, fresh = reopened.bind("owner", request(), 300, runner_id=subsequent)
    assert not fresh and run_runner(rebound) == initial
    assert (
        reopened.find_for_turn("owner", request().session_id, request().client_correlation_id)
        == rebound
    )
    with pytest.raises(ValueError, match="agent_runner_binding_changed"):
        reopened.update(state["run_id"], runner_id=subsequent)
    assert run_runner(reopened.read(state["run_id"])) == initial


def test_old_journal_without_runner_keeps_original_format_and_identity(tmp_path):
    store = AgentRunStore(tmp_path / "runs")
    state, _ = store.bind("owner", request(), 300)
    store.change(state["run_id"], lambda current: current.pop("runner_id"))
    restored, fresh = store.bind("owner", request(), 300, runner_id=SUPERVISOR_RUNNER)
    assert not fresh and "runner_id" not in restored and run_runner(restored) == LEGACY_RUNNER


def test_unknown_runner_cannot_create_a_run(tmp_path):
    store = AgentRunStore(tmp_path / "runs")
    with pytest.raises(ValueError, match="agent_runner_version_unsupported"):
        store.bind("owner", request(), 300, runner_id="unknown")
    assert not store.root.exists()


@pytest.mark.parametrize("enabled", [False, True])
def test_emergency_stop_blocks_pinned_supervisor_without_changing_runner(enabled):
    state = {"runner_id": SUPERVISOR_RUNNER}
    flags = SimpleNamespace(bounded_supervisor_v1=enabled, bounded_supervisor_stop_v1=False)
    require_runner_execution(state, flags)
    flags.bounded_supervisor_stop_v1 = True
    with pytest.raises(HTTPException) as stopped:
        require_runner_execution(state, flags)
    assert stopped.value.status_code == 503
    assert stopped.value.detail == "agent_supervisor_stopped"
    assert run_runner(state) == SUPERVISOR_RUNNER
    require_runner_execution({"runner_id": LEGACY_RUNNER}, flags)


@pytest.mark.anyio
async def test_submit_binds_runner_once_and_replays_after_flag_change(harness):
    settings, principal, _ = harness
    settings.flags = SimpleNamespace(bounded_supervisor_v1=True, bounded_supervisor_stop_v1=False)
    calls = []

    async def invoke():
        calls.append("execute")

        async def events():
            yield "data: " + json.dumps({"type": "start", "request_id": "supervised"}) + "\n\n"
            yield (
                "data: "
                + json.dumps({"type": "done", "request_id": "supervised", "latency_ms": 1})
                + "\n\n"
            )

        return StreamingResponse(events())

    original = online_request()
    response = await online.submit(original, principal, None, settings, None, invoke)
    run_id = response.headers["x-agent-run-id"]
    await online.JOBS[run_id]
    store = online.store_for(settings)
    assert run_runner(store.read(run_id)) == SUPERVISOR_RUNNER
    settings.flags.bounded_supervisor_v1 = False
    replay = await online.submit(original, principal, None, settings, None, invoke)
    assert replay.headers["x-agent-run-id"] == run_id
    assert run_runner(store.read(run_id)) == SUPERVISOR_RUNNER
    assert calls == ["execute"]
    assert "supervised" in "".join([part async for part in replay.body_iterator])
    next_turn = original.model_copy(update={"client_correlation_id": "next"})
    next_response = await online.submit(next_turn, principal, None, settings, None, invoke)
    next_run = next_response.headers["x-agent-run-id"]
    await online.JOBS[next_run]
    assert run_runner(store.read(next_run)) == LEGACY_RUNNER
    assert calls == ["execute", "execute"]


@pytest.mark.anyio
async def test_emergency_stop_blocks_new_run_and_resume_but_preserves_read(harness, monkeypatch):
    settings, principal, service = harness
    settings.flags = SimpleNamespace(bounded_supervisor_v1=True, bounded_supervisor_stop_v1=True)
    principal.role = SimpleNamespace(value="employee")
    called = []

    async def invoke():
        called.append("execute")
        raise AssertionError("stopped run must not execute")

    with pytest.raises(HTTPException) as stopped:
        await online.submit(online_request(), principal, None, settings, None, invoke)
    assert stopped.value.status_code == 503
    store = online.store_for(settings)
    assert not store.list(principal.user_id, online_request().session_id)

    state, _ = store.bind(principal.user_id, online_request(), 300, runner_id=SUPERVISOR_RUNNER)
    store.update(state["run_id"], status="failed", error="agent_interrupted")
    run_id = state["run_id"]
    monkeypatch.setattr(
        api, "owned", lambda *args: (store, lambda: store.read(run_id), store.read(run_id))
    )
    monkeypatch.setattr(api, "get_container", lambda: None)
    monkeypatch.setattr(api, "get_settings", lambda: settings)
    monkeypatch.setattr(api, "sessions", lambda *args: service)
    monkeypatch.setattr(chat, "_chat", invoke)
    with pytest.raises(HTTPException) as resumed:
        await api.resume(run_id, None, principal)
    assert resumed.value.status_code == 503
    assert api.get_run(run_id, principal)["status"] == "failed"
    assert not called and run_id not in online.JOBS


@pytest.mark.anyio
@pytest.mark.parametrize("runner_id,enabled", [(SUPERVISOR_RUNNER, False), (LEGACY_RUNNER, True)])
async def test_resume_uses_pinned_runner_after_normal_toggle(
    harness, monkeypatch, runner_id, enabled
):
    settings, principal, service = harness
    settings.flags = SimpleNamespace(
        bounded_supervisor_v1=enabled, bounded_supervisor_stop_v1=False
    )
    principal.role = SimpleNamespace(value="employee")
    store = online.store_for(settings)
    state, _ = store.bind(principal.user_id, online_request(), 300, runner_id=runner_id)
    run_id = state["run_id"]
    store.update(run_id, status="failed", error="agent_interrupted")
    observed = []

    async def invoke(*args):
        observed.append(run_runner(store.read(run_id)))

        async def events():
            yield "data: " + json.dumps({"type": "start", "request_id": "resumed"}) + "\n\n"
            yield (
                "data: "
                + json.dumps({"type": "done", "request_id": "resumed", "latency_ms": 1})
                + "\n\n"
            )

        return StreamingResponse(events())

    monkeypatch.setattr(
        api, "owned", lambda *args: (store, lambda: store.read(run_id), store.read(run_id))
    )
    monkeypatch.setattr(api, "get_container", lambda: None)
    monkeypatch.setattr(api, "get_settings", lambda: settings)
    monkeypatch.setattr(api, "sessions", lambda *args: service)
    monkeypatch.setattr(chat, "_chat", invoke)
    await api.resume(run_id, None, principal)
    await online.JOBS[run_id]
    final = store.read(run_id)
    assert final["status"] == "completed" and final["run_id"] == run_id
    assert run_runner(final) == runner_id and observed == [runner_id]
