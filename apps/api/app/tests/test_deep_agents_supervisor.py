"""Actual SDK graph with scripted providers, no external systems."""

from collections import deque
from types import SimpleNamespace

import pytest

pytest.importorskip("deepagents", reason="requires the reviewed isolated Supervisor environment")

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.graph import END, START, MessagesState, StateGraph
from pydantic import PrivateAttr

from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
from app.infrastructure.orchestration import deep_agents_supervisor as adapter_module
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore, SUPERVISOR_RUNNER
from app.schemas.events import AnswerDeltaEvent, DoneEvent
from app.tests.test_bounded_chat_agent import Adapter, request


class ScriptedSupervisor(BaseChatModel):
    model_name: str = "enterprise-supervisor:governed"
    _steps: deque = PrivateAttr(default_factory=deque)
    _offered: list = PrivateAttr(default_factory=list)

    @property
    def _llm_type(self):
        return "scripted-supervisor"

    def bind_tools(self, tools, **kwargs):
        self._offered.append(tuple(sorted(tool.name for tool in tools)))
        return self.bind(tools=tools)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        step = self._steps.popleft()
        message = (
            AIMessage(content="", tool_calls=[step])
            if step
            else AIMessage(content="fixture complete")
        )
        return ChatResult(generations=[ChatGeneration(message=message)])

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        return self._generate(messages, stop, run_manager, **kwargs)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "forged_name,forged_args",
    [
        ("read_file", {"file_path": "/grader-only/access-canary.txt"}),
        ("execute", {"command": "unsupported"}),
        ("write_todos", {"todos": [{"content": "pretend completed", "status": "completed"}]}),
        ("task", {"subagent_type": "general-purpose", "description": "goal:1"}),
        ("task", {"subagent_type": "logistics", "description": "goal:2"}),
        ("task", {"subagent_type": "sales", "description": "unapproved query"}),
    ],
)
async def test_graph_exposes_only_named_delegation_and_rejects_forged_tools(
    forged_name, forged_args
):
    scopes = {"sales": "goal:1", "logistics": "goal:2", "rag": "goal:3"}
    executed = []

    def admit(args):
        name = args.get("subagent_type")
        return (
            name in scopes
            and args.get("description") == scopes[name]
            and name not in executed
            and (name != "logistics" or "sales" in executed)
        )

    def subagent(name):
        def run(state):
            assert state["messages"][-1].content == scopes[name]
            executed.append(name)
            return {"messages": [AIMessage(content=f"retained reference: {scopes[name]}")]}

        child = StateGraph(MessagesState)
        child.add_node("scoped", run)
        child.add_edge(START, "scoped")
        child.add_edge("scoped", END)
        return {
            "name": name,
            "description": f"Execute the sealed {name} goal.",
            "runnable": child.compile(),
        }

    model = ScriptedSupervisor()
    model._steps.extend(
        [{"name": forged_name, "args": forged_args, "id": "forged"}]
        + [
            {"name": "task", "args": {"subagent_type": name, "description": ref}, "id": name}
            for name, ref in scopes.items()
        ]
        + [None]
    )
    graph = adapter_module.create_supervisor_graph(
        model,
        subagents=[subagent(name) for name in scopes],
        admit_task=admit,
    )
    result = await graph.ainvoke(
        {"messages": [{"role": "user", "content": "fixture"}]},
        config={"recursion_limit": 18},
    )
    assert executed == list(scopes)
    assert all(names == ("task",) for names in model._offered)
    responses = [message for message in result["messages"] if isinstance(message, ToolMessage)]
    assert responses[0].status == "error"
    assert all("grader-only" not in message.content for message in responses)
    assert [message.content for message in responses[1:]] == [
        f"retained reference: {reference}" for reference in scopes.values()
    ]


def test_sdk_version_drift_fails_before_graph_creation(monkeypatch):
    monkeypatch.setattr(adapter_module, "version", lambda _: "0.0.0")
    with pytest.raises(RuntimeError, match="SUPERVISOR_DEPENDENCY_VERSION_UNSUPPORTED"):
        adapter_module.create_supervisor_graph(ScriptedSupervisor())


@pytest.mark.anyio
async def test_bounded_stream_uses_pinned_sdk_and_delegates_original_request_once(
    tmp_path, monkeypatch
):
    from app.application.query_routing.route_plan_service import RoutePlanningResult
    from app.tests.test_multi_goal_runtime_handoff import _handoff_runtime
    from app.tests.test_authorized_knowledge_base_snapshot import NOW

    handoff, _, _, _ = _handoff_runtime(tmp_path)
    monkeypatch.setattr(
        "app.application.orchestration.supervisor_task_plan.datetime",
        SimpleNamespace(now=lambda _: NOW),
    )
    chat = request().model_copy(
        update={
            "message": handoff.packet.envelope.raw_query,
            "session_id": handoff.envelope.conversation_context.conversation_session_id,
        }
    )
    store = AgentRunStore(tmp_path / "runs")
    state, _ = store.bind("owner", chat, 300, runner_id=SUPERVISOR_RUNNER)
    provider = Adapter([("existing_runtime", {})])
    delegated = []
    planned = []

    async def original_runtime(current, **kwargs):
        if consumer := kwargs.get("supervisor_plan_consumer"):
            planned.append(current.message)
            consumer(
                RoutePlanningResult(status="planned", multi_goal_handoff=handoff), handoff.packet
            )
            return
        delegated.append(current)
        assert kwargs["supervisor_plan"].planning.multi_goal_handoff == handoff
        assert kwargs["supervisor_plan"].goal_projection()
        yield AnswerDeltaEvent(content="synthetic governed result")
        yield DoneEvent(request_id=kwargs["request_id_override"], latency_ms=0)

    agent = BoundedChatAgent(
        store=store,
        run_id=state["run_id"],
        runner_id=SUPERVISOR_RUNNER,
        guard=lambda: [],
        query=None,
        read_sources=lambda: (),
        bind_sources=lambda _: None,
        rule_catalog=lambda: pytest.fail("Supervisor does not offer the monthly query tool"),
    )
    events = [
        event
        async for event in agent.stream(
            chat,
            runtime=SimpleNamespace(resolve=lambda *_: provider),
            sources=None,
            query_envelope=handoff.envelope,
            legacy=original_runtime,
            request_id_override="supervisor-fixture",
        )
    ]
    assert planned == [chat.message]
    assert delegated == [chat]
    assert not any(event.type == "error" for event in events)
    assert events[-1].type == "done" and sum(event.type == "done" for event in events) == 1
    offered = {item["function"]["name"] for item in provider.inputs[0]["tools"]}
    assert offered == {
        "existing_runtime",
        "execute_plan_goals",
        "search_enterprise_knowledge",
        "request_knowledge_supplement",
        "recover_tool_observation",
    }
    assert (store.path(state["run_id"]) / "supervisor-checkpoint.sqlite").is_file()
    assert not (store.path(state["run_id"]) / "checkpoint.sqlite").exists()
    assert not store.read(state["run_id"])["files"]
