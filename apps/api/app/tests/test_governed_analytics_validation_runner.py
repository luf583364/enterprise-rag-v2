from __future__ import annotations

import pytest

from app.application.orchestration.current_five_layer_runtime import CurrentFiveLayerRuntime
from app.application.orchestration.five_layer_runtime import FiveLayerRunControlV3
from app.application.orchestration.governed_analytics_validation_runner import (
    GovernedAnalyticsValidationRunner,
)
from app.domain.agent_run.artifact_schema_versions import (
    GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.state_v4 import AgentRunStatePatchV4, AgentRunStateV4
from app.tests.test_five_layer_runtime_v3 import (
    NOW,
    _ResolverV3,
    _V2Resolver,
    _next_values_v3,
    _ref,
    _route_ready_state,
)


class _NodeV4:
    def __init__(self, node_id: str, calls: list[str]) -> None:
        self.node_id = node_id
        self._calls = calls

    async def run(self, state, artifacts, *, cancellation):
        del artifacts, cancellation
        self._calls.append(self.node_id)
        values = _next_values_v3(state)
        if state.lifecycle == "route_ready":
            values["execution_input_ref"] = _ref(
                "execution-input-v4-runtime",
                GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION,
                seed="9",
            )
        reason = values.pop("reason")
        return AgentRunStatePatchV4(
            agent_run_id=state.agent_run_id,
            expected_revision=state.revision,
            source_node=self.node_id,
            idempotency_key=f"{state.agent_run_id}:{self.node_id}:{state.revision}",
            append_reason_codes=(reason,),
            updated_at=NOW.replace(microsecond=state.revision),
            **values,
        )


@pytest.mark.anyio
async def test_validation_runner_stops_before_persistence_without_effects() -> None:
    calls: list[str] = []
    resolver = _ResolverV3()
    nodes = tuple(
        _NodeV4(node_id, calls)
        for node_id in (
            "execution",
            "evidence",
            "analysis",
            "delivery",
            "persist_delivery",
        )
    )
    runtime = CurrentFiveLayerRuntime(
        nodes=(),
        artifacts=_V2Resolver(),
        nodes_v4=nodes,
        artifacts_v4=resolver,
        clock=lambda: NOW,
    )
    initial = _route_ready_state().model_dump()
    initial["schema_version"] = "agent-run-state.v4"
    state = AgentRunStateV4.model_validate(initial)

    result = await GovernedAnalyticsValidationRunner(runtime).run(
        state,
        control=FiveLayerRunControlV3(
            agent_run_id=state.agent_run_id,
            cancellation=ExecutionCancellation(),
        ),
    )

    assert result.lifecycle == "delivery_ready"
    assert result.next_action.action == "persist_delivery"
    assert result.delivery_plan_ref is not None
    assert result.answer_view_ref is not None
    assert result.report_snapshot_ref is not None
    assert "persist_delivery" not in calls
    assert calls == [
        "execution",
        "execution",
        "evidence",
        "evidence",
        "analysis",
        "analysis",
        "delivery",
        "delivery",
    ]
    assert [item.stage for item in resolver.bindings] == calls


def test_stop_boundary_is_default_off_for_existing_runtime_callers() -> None:
    from app.application.orchestration.five_layer_runtime import FiveLayerRunOptions

    assert FiveLayerRunOptions(thread_id="run-existing").stop_before_action is None
