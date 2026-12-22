from contextvars import copy_context
from copy import deepcopy
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage

from app.application.orchestration import bounded_chat_agent
from app.application.orchestration.bounded_agent_progress import publish_progress
from app.schemas.events import AnswerDeltaEvent, DoneEvent
from app.tests.test_bounded_chat_agent import request, setup


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.parametrize("cancelled", [False, True])
async def test_late_model_measurement_keeps_reserved_attempt_and_operation(
    tmp_path,
    monkeypatch,
    cancelled,
):
    store, run_id = setup(tmp_path)
    calls = []
    stale = {}

    def complete(model, step_id):
        model.record_call(
            {
                "step_id": step_id,
                "seconds": 0.01,
                "status": "completed",
                "usage": {},
            }
        )

    def graph_factory(model, **kwargs):
        class Graph:
            async def ainvoke(self, graph_input, *, config):
                model.before_call()
                if not calls:
                    stale.update(model=model, context=copy_context())
                else:
                    before = deepcopy(store.read(run_id))
                    stale["context"].run(complete, stale["model"], "old-step")
                    after = store.read(run_id)
                    assert before["events"] == after["events"]
                    assert before["execution_progress"] == after["execution_progress"]
                    if cancelled:
                        store.update(run_id, status="cancelled")
                        publish_progress(store, run_id, "test-request", "execution", "cancelled")
                        terminal = deepcopy(store.read(run_id)["events"])
                        complete(model, "cancelled-step")
                        assert store.read(run_id)["events"] == terminal
                        raise RuntimeError("AGENT_CANCELLED")
                    complete(model, "new-step")
                calls.append(model)
                return {"messages": [AIMessage(content="source-free fixture")]}

        return Graph()

    monkeypatch.setattr(bounded_chat_agent, "create_agent", graph_factory)
    agent = bounded_chat_agent.BoundedChatAgent(
        store=store,
        run_id=run_id,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
    )

    async def legacy(*args, **kwargs):
        yield AnswerDeltaEvent(content="source-free fixture")
        yield DoneEvent(request_id="test-request", latency_ms=0)

    async def attempt():
        return [
            event
            async for event in agent.stream(
                request(),
                runtime=SimpleNamespace(resolve=lambda *_: None),
                sources=None,
                legacy=legacy,
                request_id_override="test-request",
            )
        ]

    first = await attempt()
    assert first[-1].type == "done" and store.read(run_id)["model_calls"] == 1
    store.update(run_id, attempt=1, error=None, status="running")
    second = await attempt()
    saved = store.read(run_id)
    assert saved["model_calls"] == 2
    old, current = saved["model_measurements"]
    assert old["attempt"] == 0 and old["late"] is True
    assert current["attempt"] == 1 and current["late"] is cancelled
    assert old["operation_id"] != current["operation_id"]
    assert second[-1].type == "done"
    if cancelled:
        assert saved["status"] == "cancelled"
        assert saved["execution_progress"]["status"] == "cancelled"
    else:
        assert saved["execution_progress"]["status"] == "completed"


def test_late_expected_attempt_tool_receipt_cannot_pollute_resumed_attempt(tmp_path):
    store, run_id = setup(tmp_path)
    agent = bounded_chat_agent.BoundedChatAgent(
        store=store,
        run_id=run_id,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
    )
    agent.record_tool(
        "task", {"subagent_type": "rag", "description": "old"}, "entered", expected_attempt=0
    )
    store.update(run_id, attempt=1, status="recovering")
    before = deepcopy(store.read(run_id))

    with pytest.raises(RuntimeError, match="^AGENT_ATTEMPT_CHANGED$"):
        agent.record_tool(
            "task", {"subagent_type": "rag", "description": "old"}, "returned", expected_attempt=0
        )

    after = store.read(run_id)
    assert after["tool_calls"] == before["tool_calls"]
    assert after["events"] == before["events"]
