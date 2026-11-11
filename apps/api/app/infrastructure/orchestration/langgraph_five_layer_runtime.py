"""Request-local graph adapter; all layer guards and Tool scheduling stay in Application."""

from __future__ import annotations

from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from app.application.orchestration.current_five_layer_runtime import (
    CurrentFiveLayerRuntime,
    FiveLayerRuntimeError,
    FiveLayerTransitionLimitExceeded,
    PatchT,
    StateT,
    _ACTION_TO_NODE,
    _DispatchMode,
    _DispatchState,
)
from app.application.orchestration.five_layer_runtime import FiveLayerRunOptions


class _GraphState(TypedDict):
    # AgentRun DTOs contain only control state and authorized artifact references.
    current: _DispatchState
    transitions: int


class LangGraphFiveLayerRuntime(CurrentFiveLayerRuntime):
    runtime_id = "langgraph-five-layer-runtime.v1"

    async def _dispatch(
        self,
        state: StateT,
        options: FiveLayerRunOptions,
        mode: _DispatchMode[StateT, PatchT],
    ) -> StateT:
        if options.thread_id != state.agent_run_id:
            raise FiveLayerRuntimeError("thread_id must equal agent_run_id")

        def route(value: _GraphState) -> str:
            node = self._next_node(value["current"], options, mode)
            if node is None:
                return END
            if value["transitions"] >= options.max_transitions:
                raise FiveLayerTransitionLimitExceeded(
                    f"five-layer run exceeded {options.max_transitions} transitions"
                )
            return node

        async def advance(value: _GraphState) -> _GraphState:
            node = self._next_node(value["current"], options, mode)
            if node is None:
                return value
            return {
                "current": await self._step(value["current"], node, mode),
                "transitions": value["transitions"] + 1,
            }

        graph = StateGraph(_GraphState)
        nodes = tuple(dict.fromkeys(_ACTION_TO_NODE.values()))
        destinations = {node: node for node in (*nodes, END)}
        for node in nodes:
            graph.add_node(node, advance)
            graph.add_conditional_edges(node, route, destinations)
        graph.add_conditional_edges(START, route, destinations)
        # No checkpointer/store/cache, ToolNode, automatic retries or remote tracing.
        with tracing_context(enabled=False):
            result = await graph.compile(checkpointer=False).ainvoke(
                {"current": state, "transitions": 0},
                config={"recursion_limit": options.max_transitions + 2, "callbacks": []},
            )
        return result["current"]
