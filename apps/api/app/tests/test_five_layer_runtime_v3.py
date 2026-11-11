import asyncio
import inspect
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import BaseModel

from app.application.orchestration.artifact_resolver import ArtifactAccessContextV3
from app.application.orchestration.current_five_layer_runtime import (
    CurrentFiveLayerRuntime,
    FiveLayerCancellationRequested,
    FiveLayerRuntimeError,
    FiveLayerRuntimeV3NotConfigured,
    FiveLayerRuntimeV3RoutingNotClosed,
    FiveLayerScopeExpired,
    FiveLayerTransitionLimitExceeded,
)
from app.application.orchestration.five_layer_runtime import (
    FiveLayerRunControlV3,
    FiveLayerRunOptions,
    FiveLayerRuntimeV3,
    OWNER_RUN_CANCELLATION_REASON_CODES,
    is_owner_run_cancellation_reason,
)
from app.domain.agent_run.analysis_input_v2 import ANALYSIS_INPUT_V2_SCHEMA_VERSION
from app.domain.agent_run.analysis_output_v2 import ANALYSIS_OUTPUT_ENVELOPE_V2
from app.domain.agent_run.answer_view_model_v2 import ANSWER_VIEW_MODEL_V2
from app.domain.agent_run.artifact_schema_versions import (
    EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION,
    GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION,
)
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.delivery_v2 import DELIVERY_PLAN_V2
from app.domain.agent_run.delivery_effects_v3 import (
    DELIVERY_EMISSION_V1_SCHEMA_VERSION,
    PERSISTED_DELIVERY_RECEIPT_V1_SCHEMA_VERSION,
)
from app.domain.agent_run.evidence_v2 import (
    EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION,
    GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
)
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef, ScopeGrantRef
from app.domain.agent_run.execution_result_v2 import EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION
from app.domain.agent_run.state import ExecutionBudgetState
from app.domain.agent_run.state_v2 import AgentRunNextActionV2, SafeRunErrorV2
from app.domain.agent_run.state_v3 import (
    CONTEXT_PACKET_V1_SCHEMA_VERSION,
    EXECUTION_PLAN_V1_SCHEMA_VERSION,
    AgentRunStatePatchV3,
    AgentRunStateV3,
)
from app.domain.agent_run.versioned_refs import (
    SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION,
    RuntimeLineageRefV1,
    VersionedArtifactRefV1,
)
from app.domain.query_routing.analysis_directive_v2 import (
    ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION,
    ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION,
)
from app.domain.query_routing.query_envelope import QUERY_ENVELOPE_SCHEMA_VERSION
from app.domain.query_routing.route_plan import ROUTE_PLAN_SCHEMA_VERSION
from app.domain.reporting.snapshot_v2 import REPORT_SNAPSHOT_V2_SCHEMA_VERSION

NOW = datetime(2026, 8, 21, 12, 0, tzinfo=UTC)


def _ref(
    artifact_id: str,
    schema: str,
    *,
    seed: str,
    revision: int = 1,
) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema,
        revision=revision,
        artifact_hash=seed * 64,
    )


def _request() -> RequestRef:
    return RequestRef(
        request_id="request-v3-runtime",
        trace_id="request-v3-runtime",
        agent_run_id="run-v3-runtime",
        actor_id="owner-v3",
        workspace="business",
        query_envelope_hash="1" * 64,
        context_packet_id="context-v3-runtime",
        context_packet_revision=1,
    )


def _grant(*, expires_at: datetime | None = None) -> ScopeGrantRef:
    return ScopeGrantRef(
        grant_id="grant-v3-runtime",
        grant_version="v3",
        grant_hash="2" * 64,
        scope_outcome="full",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=expires_at or NOW + timedelta(hours=1),
    )


def _lineage() -> RuntimeLineageRefV1:
    return RuntimeLineageRefV1.build(
        release_id="release-v3-runtime",
        runtime_data_profile_refs=(
            _ref(
                "profile-v3-runtime",
                SINGLE_SOURCE_DATA_PROFILE_V1_SCHEMA_VERSION,
                seed="3",
            ),
        ),
        capability_registry_version="capability-registry.v3",
        source_binding_versions=("source-binding.v3",),
        policy_snapshot_version="policy-snapshot.v3",
    )


def _next(action: str, reason: str) -> AgentRunNextActionV2:
    return AgentRunNextActionV2(action=action, reason_code=reason)


def _route_ready_state(**updates: object) -> AgentRunStateV3:
    values: dict[str, object] = {
        "state_id": "state-v3-runtime",
        "agent_run_id": "run-v3-runtime",
        "revision": 1,
        "lifecycle": "route_ready",
        "request_ref": _request(),
        "query_envelope_ref": _ref(
            "query-v3-runtime",
            QUERY_ENVELOPE_SCHEMA_VERSION,
            seed="1",
        ),
        "context_packet_ref": _ref(
            "context-v3-runtime",
            CONTEXT_PACKET_V1_SCHEMA_VERSION,
            seed="4",
        ),
        "route_plan_ref": _ref(
            "route-v3-runtime",
            ROUTE_PLAN_SCHEMA_VERSION,
            seed="5",
        ),
        "analysis_directive_decision_ref": _ref(
            "directive-decision-v3-runtime",
            ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION,
            seed="6",
        ),
        "analysis_directive_ref": _ref(
            "directive-v3-runtime",
            ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION,
            seed="7",
        ),
        "scope_grant_ref": _grant(),
        "runtime_lineage_ref": _lineage(),
        "budget_state": ExecutionBudgetState(
            max_calls=3,
            used_calls=0,
            max_elapsed_ms=10_000,
            elapsed_ms=0,
        ),
        "next_action": _next("execute_plan", "ROUTE_READY"),
        "reason_codes": ("ROUTE_READY",),
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(updates)
    return AgentRunStateV3(**values)


def _execution_refs() -> dict[str, VersionedArtifactRefV1]:
    return {
        "execution_plan_ref": _ref(
            "execution-plan-v3-runtime",
            EXECUTION_PLAN_V1_SCHEMA_VERSION,
            seed="8",
        ),
        "execution_input_ref": _ref(
            "execution-input-v3-runtime",
            GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION,
            seed="9",
        ),
        "execution_control_context_ref": _ref(
            "execution-control-v3-runtime",
            EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION,
            seed="a",
        ),
    }


def _next_values_v3(state: AgentRunStateV3) -> dict[str, object]:
    values = {
        "route_ready": {
            "lifecycle": "executing",
            **_execution_refs(),
            "next_action": _next("execute_plan", "EXECUTION_STARTED"),
            "reason": "EXECUTION_STARTED",
        },
        "executing": {
            "lifecycle": "execution_ready",
            "append_execution_batch_refs": (
                _ref(
                    "batch-v3-runtime",
                    EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
                    seed="b",
                ),
            ),
            "budget_state": ExecutionBudgetState(
                max_calls=3,
                used_calls=1,
                max_elapsed_ms=10_000,
                elapsed_ms=100,
            ),
            "next_action": _next("process_evidence", "EXECUTION_READY"),
            "reason": "EXECUTION_READY",
        },
        "execution_ready": {
            "lifecycle": "evidence_processing",
            "next_action": _next("process_evidence", "EVIDENCE_PROCESSING"),
            "reason": "EVIDENCE_PROCESSING",
        },
        "evidence_processing": {
            "lifecycle": "evidence_ready",
            "evidence_bundle_ref": _ref(
                "evidence-v3-runtime",
                GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
                seed="c",
            ),
            "citation_catalog_ref": _ref(
                "catalog-v3-runtime",
                EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION,
                seed="d",
            ),
            "analysis_input_ref": _ref(
                "analysis-input-v3-runtime",
                ANALYSIS_INPUT_V2_SCHEMA_VERSION,
                seed="e",
            ),
            "next_action": _next("run_analysis", "EVIDENCE_READY"),
            "reason": "EVIDENCE_READY",
        },
        "evidence_ready": {
            "lifecycle": "analyzing",
            "next_action": _next("run_analysis", "ANALYSIS_STARTED"),
            "reason": "ANALYSIS_STARTED",
        },
        "analyzing": {
            "lifecycle": "analysis_ready",
            "analysis_output_ref": _ref(
                "analysis-output-v3-runtime",
                ANALYSIS_OUTPUT_ENVELOPE_V2,
                seed="f",
            ),
            "next_action": _next("plan_delivery", "ANALYSIS_READY"),
            "reason": "ANALYSIS_READY",
        },
        "analysis_ready": {
            "lifecycle": "delivery_planning",
            "next_action": _next("plan_delivery", "DELIVERY_PLANNING"),
            "reason": "DELIVERY_PLANNING",
        },
        "delivery_planning": {
            "lifecycle": "delivery_ready",
            "delivery_plan_ref": _ref(
                "delivery-plan-v3-runtime",
                DELIVERY_PLAN_V2,
                seed="1",
            ),
            "answer_view_ref": _ref(
                "answer-view-v3-runtime",
                ANSWER_VIEW_MODEL_V2,
                seed="2",
            ),
            "report_snapshot_ref": _ref(
                "report-v3-runtime",
                REPORT_SNAPSHOT_V2_SCHEMA_VERSION,
                seed="3",
            ),
            "next_action": _next("persist_delivery", "DELIVERY_READY"),
            "reason": "DELIVERY_READY",
        },
        "delivery_ready": {
            "lifecycle": "persisting",
            "next_action": _next("persist_delivery", "PERSISTING"),
            "reason": "PERSISTING",
        },
        "persisting": {
            "lifecycle": "persisted",
            "persisted_delivery_ref": _ref(
                "persisted-v3-runtime",
                PERSISTED_DELIVERY_RECEIPT_V1_SCHEMA_VERSION,
                seed="4",
            ),
            "next_action": _next("emit_delivery", "PERSISTED"),
            "reason": "PERSISTED",
        },
        "persisted": {
            "lifecycle": "emitting",
            "next_action": _next("emit_delivery", "EMITTING"),
            "reason": "EMITTING",
        },
        "emitting": {
            "lifecycle": "completed",
            "emission_ref": _ref(
                "emission-v3-runtime",
                DELIVERY_EMISSION_V1_SCHEMA_VERSION,
                seed="5",
            ),
            "next_action": _next("complete", "RUN_COMPLETED"),
            "reason": "RUN_COMPLETED",
        },
    }
    return dict(values[state.lifecycle])


class _V2Resolver:
    def release(self, agent_run_id: str, *, runtime_ref: RuntimeRef) -> None:
        del agent_run_id, runtime_ref


class _BoundV3:
    def __init__(self, access: ArtifactAccessContextV3) -> None:
        self.access = access


class _ResolverV3:
    def __init__(self) -> None:
        self.bindings: list[ArtifactAccessContextV3] = []
        self.released: list[tuple[str, RuntimeLineageRefV1]] = []

    def bind_v3(self, access: ArtifactAccessContextV3) -> _BoundV3:
        self.bindings.append(access)
        return _BoundV3(access)

    def release_v3(
        self,
        agent_run_id: str,
        *,
        runtime_lineage_ref: RuntimeLineageRefV1,
    ) -> None:
        self.released.append((agent_run_id, runtime_lineage_ref))


class _NodeV3:
    def __init__(
        self,
        node_id: str,
        observed: list[tuple[str, ExecutionCancellation, ArtifactAccessContextV3]],
        *,
        source_node: str | None = None,
        cancel_with_success: bool = False,
        cancel_with_patch: bool = False,
    ) -> None:
        self.node_id = node_id
        self._observed = observed
        self._source_node = source_node or node_id
        self._cancel_with_success = cancel_with_success
        self._cancel_with_patch = cancel_with_patch

    async def run(self, state, artifacts, *, cancellation):
        self._observed.append((self.node_id, cancellation, artifacts.access))
        if self._cancel_with_success:
            cancellation.cancel("OWNER_CANCELLED")
        if self._cancel_with_patch:
            cancellation.cancel("OWNER_CANCELLED")
            return AgentRunStatePatchV3(
                agent_run_id=state.agent_run_id,
                expected_revision=state.revision,
                source_node=self.node_id,
                idempotency_key="cancelled-by-node-v3-runtime",
                lifecycle="cancelled",
                control_state=state.control_state.model_copy(
                    update={
                        "cancellation_requested": True,
                        "cancellation_reason_code": "OWNER_CANCELLED",
                    }
                ),
                next_action=_next("cancel", "OWNER_CANCELLED"),
                append_reason_codes=("OWNER_CANCELLED",),
                updated_at=NOW + timedelta(seconds=state.revision),
            )
        values = _next_values_v3(state)
        return AgentRunStatePatchV3(
            agent_run_id=state.agent_run_id,
            expected_revision=state.revision,
            source_node=self._source_node,
            idempotency_key=f"{state.agent_run_id}:{self.node_id}:{state.revision}",
            append_reason_codes=(values.pop("reason"),),
            updated_at=NOW + timedelta(seconds=state.revision),
            **values,
        )


class _FailedExecutionNodeV3:
    node_id = "execution"

    def __init__(self, reason_code: str, observed: list[str]) -> None:
        self._reason_code = reason_code
        self._observed = observed

    async def run(self, state, artifacts, *, cancellation):
        del artifacts
        self._observed.append(self._reason_code)
        cancellation.cancel(self._reason_code)
        return AgentRunStatePatchV3(
            agent_run_id=state.agent_run_id,
            expected_revision=state.revision,
            source_node=self.node_id,
            idempotency_key=f"failed-execution:{self._reason_code}",
            lifecycle="failed",
            next_action=_next("fail", self._reason_code),
            append_reason_codes=(self._reason_code,),
            append_safe_errors=(
                SafeRunErrorV2(
                    error_id=f"error:{self._reason_code}",
                    code=self._reason_code,
                    source_node=self.node_id,
                ),
            ),
            updated_at=NOW + timedelta(seconds=state.revision),
        )


def _nodes_v3(
    observed: list[tuple[str, ExecutionCancellation, ArtifactAccessContextV3]],
) -> tuple[_NodeV3, ...]:
    return tuple(
        _NodeV3(node_id, observed)
        for node_id in (
            "execution",
            "evidence",
            "analysis",
            "delivery",
            "persist_delivery",
            "emit_delivery",
        )
    )


def _runtime_v3(
    *,
    nodes_v3,
    resolver_v3: _ResolverV3 | None = None,
    clock=lambda: NOW,
) -> tuple[CurrentFiveLayerRuntime, _ResolverV3]:
    resolver = resolver_v3 or _ResolverV3()
    return (
        CurrentFiveLayerRuntime(
            nodes=(),
            artifacts=_V2Resolver(),
            nodes_v3=nodes_v3,
            artifacts_v3=resolver,
            clock=clock,
        ),
        resolver,
    )


def test_v3_runtime_executes_post_routing_chain_with_exact_bound_context() -> None:
    observed: list[tuple[str, ExecutionCancellation, ArtifactAccessContextV3]] = []
    runtime, resolver = _runtime_v3(nodes_v3=_nodes_v3(observed))
    cancellation = ExecutionCancellation()
    state = _route_ready_state()

    result = asyncio.run(
        runtime.run_v3(
            state,
            FiveLayerRunOptions(thread_id=state.agent_run_id, max_transitions=20),
            control=FiveLayerRunControlV3(
                agent_run_id=state.agent_run_id,
                cancellation=cancellation,
            ),
        )
    )

    assert isinstance(runtime, FiveLayerRuntimeV3)
    assert result.lifecycle == "completed"
    assert [item[0] for item in observed] == [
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
    assert all(item[1] is cancellation for item in observed)
    assert tuple(item[2] for item in observed) == tuple(resolver.bindings)
    assert all(access.request_ref == state.request_ref for access in resolver.bindings)
    assert all(access.scope_grant_ref == state.scope_grant_ref for access in resolver.bindings)
    assert all(
        access.runtime_lineage_ref == state.runtime_lineage_ref for access in resolver.bindings
    )
    assert [access.stage for access in resolver.bindings] == [item[0] for item in observed]


def test_v3_control_is_request_local_and_not_a_serializable_contract() -> None:
    control = FiveLayerRunControlV3(
        agent_run_id="run-v3-runtime",
        cancellation=ExecutionCancellation(),
    )

    assert not isinstance(control, BaseModel)
    assert not hasattr(control, "model_dump")


def test_v3_runtime_fails_closed_when_not_configured_or_routing_not_closed() -> None:
    state = _route_ready_state()
    runtime = CurrentFiveLayerRuntime(nodes=(), artifacts=_V2Resolver(), clock=lambda: NOW)
    control = FiveLayerRunControlV3(
        agent_run_id=state.agent_run_id,
        cancellation=ExecutionCancellation(),
    )
    with pytest.raises(FiveLayerRuntimeV3NotConfigured):
        asyncio.run(
            runtime.run_v3(
                state,
                FiveLayerRunOptions(thread_id=state.agent_run_id),
                control=control,
            )
        )

    created = AgentRunStateV3(
        state_id="created-v3-runtime",
        agent_run_id=state.agent_run_id,
        revision=1,
        lifecycle="created",
        request_ref=state.request_ref,
        query_envelope_ref=state.query_envelope_ref,
        runtime_lineage_ref=state.runtime_lineage_ref,
        budget_state=state.budget_state,
        next_action=_next("route_request", "RUN_CREATED"),
        reason_codes=("RUN_CREATED",),
        created_at=NOW,
        updated_at=NOW,
    )
    observed = []
    runtime, resolver = _runtime_v3(
        nodes_v3=(_NodeV3("query_routing", observed),),
    )
    with pytest.raises(FiveLayerRuntimeV3RoutingNotClosed):
        asyncio.run(
            runtime.run_v3(
                created,
                FiveLayerRunOptions(thread_id=created.agent_run_id),
                control=FiveLayerRunControlV3(
                    agent_run_id=created.agent_run_id,
                    cancellation=ExecutionCancellation(),
                ),
            )
        )
    assert observed == []
    assert resolver.bindings == []


def test_v3_runtime_rejects_owner_control_and_scope_mismatches() -> None:
    state = _route_ready_state()
    observed = []
    runtime, _ = _runtime_v3(nodes_v3=_nodes_v3(observed))
    with pytest.raises(FiveLayerRuntimeError, match="control"):
        asyncio.run(
            runtime.run_v3(
                state,
                FiveLayerRunOptions(thread_id=state.agent_run_id),
                control=FiveLayerRunControlV3(
                    agent_run_id="another-run",
                    cancellation=ExecutionCancellation(),
                ),
            )
        )
    assert observed == []

    with pytest.raises(FiveLayerRuntimeError, match="thread_id"):
        asyncio.run(
            runtime.run_v3(
                state,
                FiveLayerRunOptions(thread_id="another-run"),
                control=FiveLayerRunControlV3(
                    agent_run_id=state.agent_run_id,
                    cancellation=ExecutionCancellation(),
                ),
            )
        )
    assert observed == []

    expired = _route_ready_state(scope_grant_ref=_grant(expires_at=NOW + timedelta(seconds=1)))
    runtime, resolver = _runtime_v3(
        nodes_v3=_nodes_v3(observed),
        clock=lambda: NOW + timedelta(seconds=2),
    )
    with pytest.raises(FiveLayerScopeExpired):
        asyncio.run(
            runtime.run_v3(
                expired,
                FiveLayerRunOptions(thread_id=expired.agent_run_id),
                control=FiveLayerRunControlV3(
                    agent_run_id=expired.agent_run_id,
                    cancellation=ExecutionCancellation(),
                ),
            )
        )
    assert observed == []
    assert resolver.bindings == []


def test_v3_runtime_rejects_cross_layer_patch_and_bounds_transitions() -> None:
    state = _route_ready_state()
    observed = []
    runtime, _ = _runtime_v3(
        nodes_v3=(_NodeV3("execution", observed, source_node="evidence"),),
    )
    with pytest.raises(FiveLayerRuntimeError, match="another layer"):
        asyncio.run(
            runtime.run_v3(
                state,
                FiveLayerRunOptions(thread_id=state.agent_run_id),
                control=FiveLayerRunControlV3(
                    agent_run_id=state.agent_run_id,
                    cancellation=ExecutionCancellation(),
                ),
            )
        )

    runtime, _ = _runtime_v3(nodes_v3=_nodes_v3([]))
    with pytest.raises(FiveLayerTransitionLimitExceeded):
        asyncio.run(
            runtime.run_v3(
                state,
                FiveLayerRunOptions(thread_id=state.agent_run_id, max_transitions=1),
                control=FiveLayerRunControlV3(
                    agent_run_id=state.agent_run_id,
                    cancellation=ExecutionCancellation(),
                ),
            )
        )


def test_v3_runtime_stops_terminal_and_pre_cancelled_runs_before_binding() -> None:
    observed = []
    runtime, resolver = _runtime_v3(nodes_v3=_nodes_v3(observed))
    cancellation = ExecutionCancellation()
    cancellation.cancel("OWNER_CANCELLED")
    state = _route_ready_state()
    with pytest.raises(FiveLayerCancellationRequested):
        asyncio.run(
            runtime.run_v3(
                state,
                FiveLayerRunOptions(thread_id=state.agent_run_id),
                control=FiveLayerRunControlV3(
                    agent_run_id=state.agent_run_id,
                    cancellation=cancellation,
                ),
            )
        )
    assert observed == []
    assert resolver.bindings == []

    state_cancelled = _route_ready_state(
        control_state={
            "cancellation_requested": True,
            "cancellation_reason_code": "USER_CANCELLED",
        }
    )
    state_token = ExecutionCancellation()
    with pytest.raises(FiveLayerCancellationRequested):
        asyncio.run(
            runtime.run_v3(
                state_cancelled,
                FiveLayerRunOptions(thread_id=state_cancelled.agent_run_id),
                control=FiveLayerRunControlV3(
                    agent_run_id=state_cancelled.agent_run_id,
                    cancellation=state_token,
                ),
            )
        )
    assert state_token.reason_code == "USER_CANCELLED"
    assert observed == []
    assert resolver.bindings == []

    completed_observed = []
    complete_runtime, complete_resolver = _runtime_v3(nodes_v3=_nodes_v3(completed_observed))
    full_result = asyncio.run(
        runtime.run_v3(
            state,
            FiveLayerRunOptions(thread_id=state.agent_run_id, max_transitions=20),
            control=FiveLayerRunControlV3(
                agent_run_id=state.agent_run_id,
                cancellation=ExecutionCancellation(),
            ),
        )
    )
    terminal = asyncio.run(
        complete_runtime.run_v3(
            full_result,
            FiveLayerRunOptions(thread_id=full_result.agent_run_id),
            control=FiveLayerRunControlV3(
                agent_run_id=full_result.agent_run_id,
                cancellation=ExecutionCancellation(),
            ),
        )
    )
    assert terminal is full_result
    assert completed_observed == []
    assert complete_resolver.bindings == []


def test_v3_inflight_cancellation_rejects_late_success_without_applying_patch() -> None:
    state = _route_ready_state()
    observed = []
    runtime, resolver = _runtime_v3(
        nodes_v3=(_NodeV3("execution", observed, cancel_with_success=True),),
    )
    cancellation = ExecutionCancellation()

    with pytest.raises(FiveLayerCancellationRequested, match="during"):
        asyncio.run(
            runtime.run_v3(
                state,
                FiveLayerRunOptions(thread_id=state.agent_run_id),
                control=FiveLayerRunControlV3(
                    agent_run_id=state.agent_run_id,
                    cancellation=cancellation,
                ),
            )
        )

    assert state.revision == 1
    assert state.lifecycle == "route_ready"
    assert cancellation.reason_code == "OWNER_CANCELLED"
    assert len(observed) == len(resolver.bindings) == 1


def test_v3_inflight_cancellation_accepts_only_node_owned_cancelled_patch() -> None:
    state = _route_ready_state()
    observed = []
    runtime, _ = _runtime_v3(
        nodes_v3=(_NodeV3("execution", observed, cancel_with_patch=True),),
    )
    cancellation = ExecutionCancellation()

    result = asyncio.run(
        runtime.run_v3(
            state,
            FiveLayerRunOptions(thread_id=state.agent_run_id),
            control=FiveLayerRunControlV3(
                agent_run_id=state.agent_run_id,
                cancellation=cancellation,
            ),
        )
    )

    assert result.lifecycle == "cancelled"
    assert result.control_state.cancellation_reason_code == "OWNER_CANCELLED"
    assert result.revision == 2


@pytest.mark.parametrize("reason_code", ["TOOL_TIMEOUT", "PROVIDER_ABORTED"])
def test_v3_tool_local_or_unknown_cancellation_defers_terminal_state_to_node(
    reason_code: str,
) -> None:
    state = _route_ready_state()
    observed: list[str] = []
    runtime, _ = _runtime_v3(
        nodes_v3=(_FailedExecutionNodeV3(reason_code, observed),),
    )
    cancellation = ExecutionCancellation()

    result = asyncio.run(
        runtime.run_v3(
            state,
            FiveLayerRunOptions(thread_id=state.agent_run_id),
            control=FiveLayerRunControlV3(
                agent_run_id=state.agent_run_id,
                cancellation=cancellation,
            ),
        )
    )

    assert result.lifecycle == "failed"
    assert result.safe_errors[0].code == reason_code
    assert cancellation.reason_code == reason_code
    assert observed == [reason_code]


def test_owner_run_cancellation_predicate_is_the_single_macro_boundary() -> None:
    assert OWNER_RUN_CANCELLATION_REASON_CODES == frozenset(
        {"EXECUTION_CANCELLED", "OWNER_CANCELLED", "USER_CANCELLED"}
    )
    assert all(
        is_owner_run_cancellation_reason(reason) for reason in OWNER_RUN_CANCELLATION_REASON_CODES
    )
    assert not is_owner_run_cancellation_reason("TOOL_TIMEOUT")
    assert not is_owner_run_cancellation_reason("LATE_TIMEOUT")
    assert not is_owner_run_cancellation_reason("PROVIDER_ABORTED")
    assert not is_owner_run_cancellation_reason(None)


def test_v3_release_uses_exact_runtime_lineage_and_dispatch_loop_is_unique() -> None:
    from app.application.orchestration import current_five_layer_runtime

    state = _route_ready_state()
    runtime, resolver = _runtime_v3(nodes_v3=_nodes_v3([]))
    runtime.release_v3(state.agent_run_id, runtime_lineage_ref=state.runtime_lineage_ref)

    assert resolver.released == [(state.agent_run_id, state.runtime_lineage_ref)]
    source = inspect.getsource(current_five_layer_runtime)
    assert source.count("for _ in range(options.max_transitions)") == 1
    assert "AgentRunStateV2 | AgentRunStateV3" not in source
    assert "isinstance(state" not in source
