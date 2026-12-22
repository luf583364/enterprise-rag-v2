"""Deterministic SSE wait tests with the real single-worker run journal."""

import asyncio
import threading
from types import SimpleNamespace

import pytest

from app.application.orchestration import bounded_agent_online as online
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore
from app.schemas.chat import ChatRequest


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def active_run(tmp_path, monkeypatch):
    store = AgentRunStore(tmp_path)
    state, _ = store.bind(
        "owner",
        ChatRequest(
            message="hello",
            session_id="owned",
            client_correlation_id="one",
            expected_session_revision=0,
        ),
        300,
    )
    run = state["run_id"]
    monkeypatch.setattr(online, "JOBS", {run: object()})
    return store, run


@pytest.mark.anyio
async def test_quiet_wait_checks_periodically_and_drains_writer_tail(monkeypatch, active_run):
    store, run = active_run
    elapsed = 0.0
    checks = []
    loop_thread = threading.get_ident()
    checking_threads = set()

    async def advance(delay):
        nonlocal elapsed
        elapsed = round(elapsed + delay, 6)
        if elapsed >= 20:
            store.append(run, {"type": "answer_delta", "content": "result"})
            store.append(run, {"type": "done"})
            online.JOBS.pop(run)

    def authorize(snapshot=None):
        checks.append(elapsed)
        checking_threads.add(threading.get_ident())
        return store.read(run) if snapshot is None else snapshot

    monkeypatch.setattr(online, "time", SimpleNamespace(monotonic=lambda: elapsed))
    monkeypatch.setattr(
        online, "asyncio", SimpleNamespace(sleep=advance, to_thread=asyncio.to_thread)
    )
    frames = [frame async for frame in online.observe(store, run, authorize)]
    assert len(frames) == 3 and frames[0] == ": keep-alive\n\n"
    assert "id: 1\nevent: answer_delta" in frames[1] and "id: 2\nevent: done" in frames[2]
    assert checks[0] == 0 and checks[-2:] == [elapsed, elapsed]
    assert max(b - a for a, b in zip(checks, checks[1:])) <= 1.01
    assert len(checks) <= 23
    assert loop_thread not in checking_threads


@pytest.mark.anyio
@pytest.mark.parametrize("revoked", [True, False])
async def test_active_writer_wakes_observer_and_rechecks_before_sending(
    monkeypatch, active_run, revoked
):
    store, run = active_run
    writer = AgentRunStore(store.root)
    writer.append(run, {"type": "start"})
    waits = []
    audits = []

    async def advance(delay):
        waits.append(delay)
        if len(waits) == 1:
            writer.append(run, {"type": "answer_delta", "content": "protected"})
        else:
            online.JOBS.pop(run, None)

    def authorize():
        if revoked and waits:
            raise PermissionError
        return store.read(run)

    monkeypatch.setattr(
        online, "asyncio", SimpleNamespace(sleep=advance, to_thread=asyncio.to_thread)
    )
    stream = online.observe(
        store, run, authorize, after=1, record_denial=lambda: audits.append(run)
    )
    frame = await anext(stream)
    assert len(waits) == 1 and waits[0] <= 0.1
    if revoked:
        assert "agent_scope_changed" in frame and "protected" not in frame
        assert audits == [run]
    else:
        assert "id: 2\nevent: answer_delta" in frame and "protected" in frame
        assert not audits
    await stream.aclose()


@pytest.mark.anyio
@pytest.mark.parametrize("missing_hint", [False, True])
async def test_unchanged_or_missing_hint_cannot_hide_corruption(
    monkeypatch, active_run, missing_hint
):
    store, run = active_run
    store.append(run, {"type": "start"})
    journal = store.path(run) / "events.jsonl"
    if missing_hint:
        monkeypatch.setattr(store, "event_journal_hint", lambda _: None)
    elapsed = 0.0

    async def advance(delay):
        nonlocal elapsed
        if not elapsed:
            journal.write_bytes(b"x" * journal.stat().st_size)
        elapsed = round(elapsed + delay, 6)
        if elapsed > 1:
            online.JOBS.pop(run, None)

    monkeypatch.setattr(online, "time", SimpleNamespace(monotonic=lambda: elapsed))
    monkeypatch.setattr(
        online, "asyncio", SimpleNamespace(sleep=advance, to_thread=asyncio.to_thread)
    )
    frames = [frame async for frame in online.observe(store, run, lambda: store.read(run), after=1)]
    assert elapsed == (0.15 if missing_hint else 1.0)
    assert len(frames) == 1 and "agent_scope_changed" in frames[0]
