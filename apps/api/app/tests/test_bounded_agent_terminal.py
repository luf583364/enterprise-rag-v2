"""One terminal event after cleanup and durable outcome, without live services."""

import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from fastapi.responses import StreamingResponse

from app.application.orchestration import bounded_agent_online as online
from app.application.orchestration.bounded_agent_progress import publish_progress
from app.tests.test_bounded_chat_agent import setup, request


@pytest.fixture
def anyio_backend():
    return "asyncio"


def wire(event):
    return "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"


def evidence(name, events, expected):
    target = os.environ.get("AGENT_TERMINAL_EVIDENCE_DIR")
    if target:
        root = Path(target)
        root.mkdir(parents=True, exist_ok=True)
        (root / (name + ".json")).write_text(
            json.dumps({"events": events, "expected": expected}, ensure_ascii=False),
            encoding="utf8",
        )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "mode",
    [
        "normal",
        "limited",
        "refused",
        "error",
        "after_error",
        "missing_done",
        "after_done",
        "commit_once",
        "commit_always",
        "commit_after_write",
        "close_error",
        "lease_error",
        "memory_error",
        "progress_error",
        "cancel",
    ],
)
async def test_terminal_waits_for_cleanup_and_commit(tmp_path, monkeypatch, mode):
    store, run = setup(tmp_path, request(execution_progress_version="execution-task-progress.v2"))
    original_write = store._write
    faults = []

    def write(state):
        terminal = state["status"] in {"completed", "failed", "cancelled"}
        if terminal and mode == "commit_always":
            raise OSError("synthetic persistent storage failure")
        if not faults:
            if terminal and mode in {"commit_once", "commit_after_write"}:
                faults.append(mode)
                if mode == "commit_after_write":
                    original_write(state)
                raise OSError("synthetic terminal write failure")
            if (
                mode == "progress_error"
                and state.get("execution_progress", {}).get("status") == "completed"
            ):
                faults.append(mode)
                raise OSError("synthetic progress write failure")
        return original_write(state)

    monkeypatch.setattr(store, "_write", write)
    revisions = []

    def revision(_):
        revisions.append(1)
        if mode == "memory_error" and len(revisions) == 2:
            raise OSError("synthetic revision read failure")
        return 0

    service = NS(
        current_revision=revision,
        fail_turn=lambda *a, **kw: None,
        _renew_agent_turn_lease=lambda *a, **kw: True,
    )
    if mode == "lease_error":

        async def lease(service, state, stop, seconds):
            await stop.wait()
            raise OSError("synthetic lease completion failure")

        monkeypatch.setattr(online, "_renew_agent_turn_lease", lease)
    held = asyncio.Event()

    async def body():
        yield wire(
            dict(
                type="start",
                request_id="terminal",
                session_id="owned-session",
                timestamp="2026-11-14T00:00:00Z",
            )
        )
        yield wire(publish_progress(store, run, "terminal", "execution").model_dump(mode="json"))
        yield wire(dict(type="answer_delta", content="已核验的中文内容。"))
        if mode in {"limited", "refused"}:
            yield wire(
                publish_progress(store, run, "terminal", "delivery", mode).model_dump(mode="json")
            )
        if mode in {"error", "after_error"}:
            yield wire(dict(type="error", code="SYNTHETIC_FAILURE", message="本次未完成"))
        if mode == "after_error":
            yield wire(dict(type="answer_delta", content="invalid late output"))
        if mode == "missing_done":
            return
        yield wire(dict(type="done", request_id="terminal", latency_ms=1))
        if mode == "after_done":
            yield wire(dict(type="answer_delta", content="invalid late output"))
        if mode == "cancel":
            held.set()
            await asyncio.Event().wait()

    closed = []

    class Body:
        def __init__(self):
            self.stream = body()

        def __aiter__(self):
            return self

        async def __anext__(self):
            return await anext(self.stream)

        async def aclose(self):
            closed.append(1)
            await self.stream.aclose()
            if mode == "close_error":
                raise OSError("synthetic close failure")

    async def invoke():
        return StreamingResponse(Body())

    task = asyncio.create_task(online.execute(store, run, invoke, lambda: None, service, False))
    online.JOBS[run] = task
    if mode == "cancel":
        await asyncio.wait_for(held.wait(), 5)
        before_cancel = list(store.read(run)["events"])
        task.cancel()
    if mode == "commit_always":
        with pytest.raises(OSError):
            await task
    else:
        await task
    state = store.read(run)
    events = state["events"][state["attempt_start"] :]
    successful = mode in {"normal", "limited", "commit_after_write"}
    evidence(mode, events, "success" if successful else "failed")
    assert run not in online.JOBS and closed == [1]
    if mode == "commit_always":
        assert not any(e["type"] == "done" for e in events)
        assert online.view(state)["status"] == "interrupted"
        return
    assert events[-1]["type"] == "done"
    assert sum(e["type"] == "done" for e in events) == 1
    assert state["status"] == (
        "completed" if successful else "cancelled" if mode == "cancel" else "failed"
    )
    assert any(e["type"] == "error" for e in events) != successful
    if not successful:
        assert events[-2]["type"] == "error"
    if mode == "error":
        assert events[-2]["code"] == "SYNTHETIC_FAILURE" and events[-2]["message"] == "本次未完成"
    if mode == "limited":
        assert state["execution_progress"]["status"] == "limited"
    if mode == "refused":
        assert state["execution_progress"]["status"] == "refused"
    if mode in {"after_done", "after_error"}:
        assert not any(e.get("content") == "invalid late output" for e in events)
    if mode == "cancel":
        assert not any(e["type"] == "done" for e in before_cancel)


@pytest.mark.anyio
@pytest.mark.parametrize("fail_commit", [False, True])
async def test_real_agent_and_sse_wrappers_keep_done_last(tmp_path, monkeypatch, fail_commit):
    from app.tests.test_bounded_chat_agent import Adapter
    from app.tests.test_bounded_query_delivery import question, args, old_query
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
    from app.application.observability.query_log_stream import QueryLogStream
    from app.application.delivery.sse import chat_event_stream
    from app.domain.observability.sink import NullSink
    from app.schemas.events import StartEvent

    req = question("查询2025年前两个月订单数，请用表格展示")
    store, run = setup(tmp_path, req)
    agent = BoundedChatAgent(
        store=store,
        run_id=run,
        guard=lambda: [{"rule_id": "sales_order_count", "display_name": "订单数"}],
        query=old_query,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
    )
    adapter = Adapter([("fixed_monthly_query", args()), (None, {"content": "done"})])
    original = store._write
    faults = []

    def write(state):
        if fail_commit and state["status"] == "completed" and not faults:
            faults.append(1)
            raise OSError("synthetic terminal write failure")
        return original(state)

    monkeypatch.setattr(store, "_write", write)

    async def legacy(*a, **kw):
        raise AssertionError("unexpected delegation")
        yield

    async def invoke():
        events = agent.stream(
            req,
            runtime=NS(resolve=lambda *a: adapter),
            sources=None,
            legacy=legacy,
            request_id_override="graph",
        )
        logs = QueryLogStream(
            NullSink(), request=req, principal=None, release_id="audit", request_id="graph"
        )
        return chat_event_stream(
            logs.wrap_stream(events, progress_text="正在处理"),
            initial_start=StartEvent(
                request_id="graph", session_id=req.session_id, timestamp="2026-11-14T00:00:00Z"
            ),
        )

    service = NS(
        current_revision=lambda _: 0,
        fail_turn=lambda *a, **kw: None,
        _renew_agent_turn_lease=lambda *a, **kw: True,
    )
    await online.execute(store, run, invoke, lambda: None, service, False)
    state = store.read(run)
    events = state["events"]
    evidence(
        "graph-failed" if fail_commit else "graph-normal",
        events,
        "failed" if fail_commit else "success",
    )
    assert state["status"] == ("failed" if fail_commit else "completed")
    assert events[-1]["type"] == "done" and sum(e["type"] == "done" for e in events) == 1


@pytest.mark.anyio
@pytest.mark.parametrize("split", ["whole", "event", "byte"])
@pytest.mark.parametrize("late", [False, True])
async def test_upstream_chunking_does_not_change_terminal_outcome(tmp_path, split, late):
    store, run = setup(tmp_path, request())
    events = [
        dict(
            type="start",
            request_id="chunks",
            session_id="owned-session",
            timestamp="2026-11-14T00:00:00Z",
        ),
        dict(type="answer_delta", content="中文交付"),
        dict(type="done", request_id="chunks", latency_ms=1),
    ]
    if late:
        events.append(dict(type="answer_delta", content="invalid late output"))
    chunks = [wire(e).encode("utf8") for e in events]
    if split == "whole":
        chunks = [b"".join(chunks)]
    if split == "byte":
        chunks = [bytes([b]) for chunk in chunks for b in chunk]

    async def body():
        for chunk in chunks:
            yield chunk

    async def invoke():
        return StreamingResponse(body())

    service = NS(
        current_revision=lambda _: 0,
        fail_turn=lambda *a, **kw: None,
        _renew_agent_turn_lease=lambda *a, **kw: True,
    )
    await online.execute(store, run, invoke, lambda: None, service, False)
    state = store.read(run)
    assert state["status"] == ("failed" if late else "completed")
    assert [e["type"] for e in state["events"]] == (
        ["start", "answer_delta", "error", "done"] if late else ["start", "answer_delta", "done"]
    )
    assert state["events"][1]["content"] == "中文交付"
    assert state["error"] == ("ValueError" if late else None)
