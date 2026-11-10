import asyncio
from datetime import timedelta

import pytest

from app.application.orchestration.current_five_layer_runtime import (
    CurrentFiveLayerRuntime,
    FiveLayerCancellationRequested,
    FiveLayerRuntimeError,
    FiveLayerScopeExpired,
    FiveLayerTransitionLimitExceeded,
)
from app.application.orchestration.five_layer_runtime import FiveLayerRunOptions
from app.domain.agent_run.state_v2 import AgentRunControlStateV2, AgentRunNextActionV2
from app.infrastructure.orchestration.langgraph_five_layer_runtime import LangGraphFiveLayerRuntime
from app.tests.test_five_layer_runtime import NOW, _Resolver, _artifact, _grant, _nodes, _state


def test_graph_and_current_have_identical_transitions_and_safe_result():
    results, calls = [], []
    for runtime_type in (CurrentFiveLayerRuntime, LangGraphFiveLayerRuntime):
        observed = []
        runtime = runtime_type(nodes=_nodes(observed), artifacts=_Resolver(), clock=lambda: NOW)
        results.append(asyncio.run(runtime.run(_state(), FiveLayerRunOptions(thread_id="run-1"))))
        calls.append(observed)
    assert results[0] == results[1]
    assert calls[0] == calls[1]
    assert results[1].lifecycle == "completed"


@pytest.mark.parametrize("stop", ["persist_delivery", None])
def test_graph_bounds_transitions_without_retrying_nodes(stop):
    calls = []
    runtime = LangGraphFiveLayerRuntime(
        nodes=_nodes(calls), artifacts=_Resolver(), clock=lambda: NOW
    )
    with pytest.raises(FiveLayerTransitionLimitExceeded):
        asyncio.run(
            runtime.run(
                _state(),
                FiveLayerRunOptions(
                    thread_id="run-1",
                    max_transitions=1,
                    stop_before_action=stop,
                ),
            )
        )
    assert calls == ["query_routing"]


def test_graph_stops_before_side_effects():
    calls = []
    runtime = LangGraphFiveLayerRuntime(
        nodes=_nodes(calls), artifacts=_Resolver(), clock=lambda: NOW
    )
    state = asyncio.run(
        runtime.run(
            _state(),
            FiveLayerRunOptions(
                thread_id="run-1",
                stop_before_action="persist_delivery",
            ),
        )
    )
    assert state.lifecycle == "delivery_ready"
    assert "persist_delivery" not in calls
    assert "emit_delivery" not in calls


@pytest.mark.parametrize("case", ["expired", "cancelled", "foreign_run"])
def test_graph_control_failure_invokes_no_node(case):
    calls = []
    state = _state()
    expected = FiveLayerRuntimeError
    if case == "expired":
        state = _state(
            lifecycle="route_ready",
            context_packet_ref=_artifact("context-1", seed="2"),
            route_plan_ref=_artifact("route-1", seed="3"),
            scope_grant_ref=_grant(expires_at=NOW + timedelta(seconds=1)),
            next_action=AgentRunNextActionV2(action="execute_plan", reason_code="ROUTE_READY"),
        )
        expected = FiveLayerScopeExpired
    elif case == "cancelled":
        state = _state(
            control_state=AgentRunControlStateV2(
                cancellation_requested=True,
                cancellation_reason_code="USER_CANCELLED",
            )
        )
        expected = FiveLayerCancellationRequested
    runtime = LangGraphFiveLayerRuntime(
        nodes=_nodes(calls),
        artifacts=_Resolver(),
        clock=lambda: NOW + timedelta(seconds=2),
    )
    with pytest.raises(expected):
        asyncio.run(
            runtime.run(
                state,
                FiveLayerRunOptions(
                    thread_id="other" if case == "foreign_run" else "run-1",
                ),
            )
        )
    assert calls == []
