import asyncio
import inspect
from datetime import UTC, datetime, timedelta

import pytest

from app.application.orchestration.current_five_layer_runtime import (
    CurrentFiveLayerRuntime,
    FiveLayerCancellationRequested,
    FiveLayerScopeExpired,
    FiveLayerTransitionLimitExceeded,
)
from app.application.orchestration.five_layer_runtime import (
    FiveLayerRunOptions,
    FiveLayerRuntime,
)
from app.domain.agent_run.execution_result import (
    ArtifactRef,
    RequestRef,
    RuntimeRef,
    ScopeGrantRef,
)
from app.domain.agent_run.state import ExecutionBudgetState
from app.domain.agent_run.state_v2 import (
    AgentRunControlStateV2,
    AgentRunNextActionV2,
    AgentRunStatePatchV2,
    AgentRunStateV2,
)

NOW = datetime(2026, 7, 31, 11, 0, tzinfo=UTC)


def _artifact(name: str, *, seed: str, revision: int = 1) -> ArtifactRef:
    return ArtifactRef(
        artifact_id=name,
        revision=revision,
        artifact_hash=seed * 64,
    )


def _request() -> RequestRef:
    return RequestRef(
        request_id="req-1",
        trace_id="req-1",
        agent_run_id="run-1",
        actor_id="user-1",
        workspace="knowledge",
        query_envelope_hash="1" * 64,
        context_packet_id="context-1",
        context_packet_revision=1,
    )


def _runtime_ref() -> RuntimeRef:
    return RuntimeRef(
        release_id="release-1",
        runtime_data_profile_id="validation",
        runtime_data_profile_version="validation-v1",
        capability_registry_version="cap-v1",
        source_binding_version="source-v1",
        policy_snapshot_version="policy-v1",
    )


def _grant(*, expires_at: datetime | None = None) -> ScopeGrantRef:
    return ScopeGrantRef(
        grant_id="grant-1",
        grant_version="v1",
        grant_hash="2" * 64,
        scope_outcome="full",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=expires_at or NOW + timedelta(minutes=5),
    )


def _state(**updates) -> AgentRunStateV2:
    payload = dict(
        state_id="state-run-1",
        agent_run_id="run-1",
        revision=1,
        lifecycle="created",
        request_ref=_request(),
        query_envelope_ref=_artifact("query-1", seed="1"),
        runtime_ref=_runtime_ref(),
        budget_state=ExecutionBudgetState(
            max_calls=2,
            used_calls=0,
            max_elapsed_ms=5_000,
            elapsed_ms=0,
        ),
        next_action=AgentRunNextActionV2(
            action="route_request",
            reason_code="RUN_CREATED",
        ),
        reason_codes=("RUN_CREATED",),
        created_at=NOW,
        updated_at=NOW,
    )
    payload.update(updates)
    return AgentRunStateV2(**payload)


class _Resolver:
    def __init__(self) -> None:
        self.released: list[str] = []

    def release(self, agent_run_id: str, *, runtime_ref: RuntimeRef) -> None:
        self.released.append(f"{agent_run_id}:{runtime_ref.release_id}")


class _Node:
    def __init__(self, node_id: str, observed: list[str]) -> None:
        self.node_id = node_id
        self._observed = observed

    async def run(self, state, artifacts):
        del artifacts
        self._observed.append(self.node_id)
        values = _next_values(state)
        return AgentRunStatePatchV2(
            agent_run_id=state.agent_run_id,
            expected_revision=state.revision,
            source_node=self.node_id,
            idempotency_key=f"{state.agent_run_id}:{self.node_id}:{state.revision}",
            append_reason_codes=(values.pop("reason"),),
            updated_at=NOW + timedelta(seconds=state.revision),
            **values,
        )


def _next_values(state: AgentRunStateV2) -> dict:
    common = {
        "created": dict(
            lifecycle="routing",
            next_action=AgentRunNextActionV2(
                action="route_request",
                reason_code="ROUTING_STARTED",
            ),
            reason="ROUTING_STARTED",
        ),
        "routing": dict(
            lifecycle="route_ready",
            context_packet_ref=_artifact("context-1", seed="2"),
            route_plan_ref=_artifact("route-1", seed="3"),
            scope_grant_ref=_grant(),
            next_action=AgentRunNextActionV2(
                action="execute_plan",
                reason_code="ROUTE_READY",
            ),
            reason="ROUTE_READY",
        ),
        "route_ready": dict(
            lifecycle="executing",
            execution_plan_ref=_artifact("execution-plan-1", seed="4"),
            next_action=AgentRunNextActionV2(
                action="execute_plan",
                reason_code="EXECUTION_STARTED",
            ),
            reason="EXECUTION_STARTED",
        ),
        "executing": dict(
            lifecycle="execution_ready",
            append_execution_batch_refs=(_artifact("batch-1", seed="5"),),
            budget_state=ExecutionBudgetState(
                max_calls=2,
                used_calls=1,
                max_elapsed_ms=5_000,
                elapsed_ms=100,
            ),
            next_action=AgentRunNextActionV2(
                action="process_evidence",
                reason_code="EXECUTION_READY",
            ),
            reason="EXECUTION_READY",
        ),
        "execution_ready": dict(
            lifecycle="evidence_processing",
            next_action=AgentRunNextActionV2(
                action="process_evidence",
                reason_code="EVIDENCE_PROCESSING",
            ),
            reason="EVIDENCE_PROCESSING",
        ),
        "evidence_processing": dict(
            lifecycle="evidence_ready",
            evidence_bundle_ref=_artifact("evidence-1", seed="6"),
            analysis_input_ref=_artifact("analysis-input-1", seed="7"),
            next_action=AgentRunNextActionV2(
                action="run_analysis",
                reason_code="EVIDENCE_READY",
            ),
            reason="EVIDENCE_READY",
        ),
        "evidence_ready": dict(
            lifecycle="analyzing",
            next_action=AgentRunNextActionV2(
                action="run_analysis",
                reason_code="ANALYSIS_STARTED",
            ),
            reason="ANALYSIS_STARTED",
        ),
        "analyzing": dict(
            lifecycle="analysis_ready",
            analysis_output_ref=_artifact("analysis-output-1", seed="8"),
            next_action=AgentRunNextActionV2(
                action="plan_delivery",
                reason_code="ANALYSIS_READY",
            ),
            reason="ANALYSIS_READY",
        ),
        "analysis_ready": dict(
            lifecycle="delivery_planning",
            next_action=AgentRunNextActionV2(
                action="plan_delivery",
                reason_code="DELIVERY_PLANNING",
            ),
            reason="DELIVERY_PLANNING",
        ),
        "delivery_planning": dict(
            lifecycle="delivery_ready",
            delivery_plan_ref=_artifact("delivery-plan-1", seed="9"),
            answer_view_ref=_artifact("answer-view-1", seed="a"),
            next_action=AgentRunNextActionV2(
                action="persist_delivery",
                reason_code="DELIVERY_READY",
            ),
            reason="DELIVERY_READY",
        ),
        "delivery_ready": dict(
            lifecycle="persisting",
            next_action=AgentRunNextActionV2(
                action="persist_delivery",
                reason_code="PERSISTING",
            ),
            reason="PERSISTING",
        ),
        "persisting": dict(
            lifecycle="persisted",
            persisted_delivery_ref=_artifact("persisted-delivery-1", seed="b"),
            next_action=AgentRunNextActionV2(
                action="emit_delivery",
                reason_code="PERSISTED",
            ),
            reason="PERSISTED",
        ),
        "persisted": dict(
            lifecycle="emitting",
            next_action=AgentRunNextActionV2(
                action="emit_delivery",
                reason_code="EMITTING",
            ),
            reason="EMITTING",
        ),
        "emitting": dict(
            lifecycle="completed",
            emission_ref=_artifact("emission-1", seed="c"),
            next_action=AgentRunNextActionV2(
                action="complete",
                reason_code="RUN_COMPLETED",
            ),
            reason="RUN_COMPLETED",
        ),
    }
    return dict(common[state.lifecycle])


def _nodes(observed: list[str]) -> tuple[_Node, ...]:
    return tuple(
        _Node(node_id, observed)
        for node_id in (
            "query_routing",
            "execution",
            "evidence",
            "analysis",
            "delivery",
            "persist_delivery",
            "emit_delivery",
        )
    )


def test_current_macro_runtime_executes_one_explicit_five_layer_chain() -> None:
    observed: list[str] = []
    resolver = _Resolver()
    runtime = CurrentFiveLayerRuntime(
        nodes=_nodes(observed),
        artifacts=resolver,
        clock=lambda: NOW,
    )

    result = asyncio.run(
        runtime.run(
            _state(),
            FiveLayerRunOptions(thread_id="run-1", max_transitions=20),
        )
    )

    assert isinstance(runtime, FiveLayerRuntime)
    assert result.lifecycle == "completed"
    assert observed == [
        "query_routing",
        "query_routing",
        "execution",
        "execution",
        "evidence",
        "evidence",
        "analysis",
        "analysis",
        "delivery",
        "delivery",
        "persist_delivery",
        "persist_delivery",
        "emit_delivery",
        "emit_delivery",
    ]
    runtime.release("run-1", runtime_ref=_runtime_ref())
    assert resolver.released == ["run-1:release-1"]


def test_current_macro_runtime_bounds_transitions() -> None:
    runtime = CurrentFiveLayerRuntime(
        nodes=_nodes([]),
        artifacts=_Resolver(),
        clock=lambda: NOW,
    )

    with pytest.raises(FiveLayerTransitionLimitExceeded):
        asyncio.run(
            runtime.run(
                _state(),
                FiveLayerRunOptions(thread_id="run-1", max_transitions=1),
            )
        )


def test_current_macro_runtime_revalidates_scope_before_execution() -> None:
    observed: list[str] = []
    state = _state(
        lifecycle="route_ready",
        context_packet_ref=_artifact("context-1", seed="2"),
        route_plan_ref=_artifact("route-1", seed="3"),
        scope_grant_ref=_grant(expires_at=NOW + timedelta(seconds=1)),
        next_action=AgentRunNextActionV2(
            action="execute_plan",
            reason_code="ROUTE_READY",
        ),
    )
    runtime = CurrentFiveLayerRuntime(
        nodes=_nodes(observed),
        artifacts=_Resolver(),
        clock=lambda: NOW + timedelta(seconds=2),
    )

    with pytest.raises(FiveLayerScopeExpired):
        asyncio.run(
            runtime.run(
                state,
                FiveLayerRunOptions(thread_id="run-1"),
            )
        )
    assert observed == []


def test_current_macro_runtime_stops_before_a_cancelled_run_dispatches() -> None:
    observed: list[str] = []
    runtime = CurrentFiveLayerRuntime(
        nodes=_nodes(observed),
        artifacts=_Resolver(),
        clock=lambda: NOW,
    )
    state = _state(
        control_state=AgentRunControlStateV2(
            cancellation_requested=True,
            cancellation_reason_code="USER_CANCELLED",
        )
    )

    with pytest.raises(FiveLayerCancellationRequested):
        asyncio.run(
            runtime.run(
                state,
                FiveLayerRunOptions(thread_id="run-1"),
            )
        )
    assert observed == []


def test_macro_contract_and_current_runtime_are_framework_neutral() -> None:
    from app.application.orchestration import current_five_layer_runtime
    from app.application.orchestration import five_layer_runtime
    from app.domain.agent_run import state_v2

    source = "\n".join(
        inspect.getsource(module)
        for module in (state_v2, five_layer_runtime, current_five_layer_runtime)
    ).lower()

    assert "langgraph" not in source
    assert "langchain" not in source
    assert "app.schemas.events" not in source


def test_v2_public_run_and_release_signatures_remain_unchanged() -> None:
    assert str(inspect.signature(CurrentFiveLayerRuntime.run)) == (
        "(self, state: 'AgentRunStateV2', options: 'FiveLayerRunOptions') -> 'AgentRunStateV2'"
    )
    assert str(inspect.signature(CurrentFiveLayerRuntime.release)) == (
        "(self, agent_run_id: 'str', *, runtime_ref: 'RuntimeRef') -> 'None'"
    )
