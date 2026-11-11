"""Bounded DA validation runner over the one current five-layer runtime."""

from __future__ import annotations

from app.application.orchestration.current_five_layer_runtime import CurrentFiveLayerRuntime
from app.application.orchestration.five_layer_runtime import (
    FiveLayerRunControlV3,
    FiveLayerRunOptions,
)
from app.domain.agent_run.state_v4 import AgentRunStateV4


class GovernedAnalyticsValidationRunner:
    """Run V4 only until Delivery is ready for, but before, persistence."""

    def __init__(self, runtime: CurrentFiveLayerRuntime) -> None:
        self._runtime = runtime

    async def run(
        self,
        state: AgentRunStateV4,
        *,
        control: FiveLayerRunControlV3,
        max_transitions: int = 16,
    ) -> AgentRunStateV4:
        result = await self._runtime.run_v4(
            state,
            FiveLayerRunOptions(
                thread_id=state.agent_run_id,
                max_transitions=max_transitions,
                stop_before_action="persist_delivery",
            ),
            control=control,
        )
        if result.lifecycle not in {"delivery_ready", "delivery_ready_degraded"}:
            raise ValueError("validation run did not produce a delivery-ready state")
        if result.next_action.action != "persist_delivery":
            raise ValueError("validation run crossed or missed the persistence boundary")
        if any(
            value is None
            for value in (
                result.delivery_plan_ref,
                result.answer_view_ref,
                result.report_snapshot_ref,
            )
        ):
            raise ValueError("validation run requires the complete Delivery artifact closure")
        return result


__all__ = ["GovernedAnalyticsValidationRunner"]
