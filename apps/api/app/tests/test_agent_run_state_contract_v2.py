from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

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
    SafeRunErrorV2,
    apply_state_patch_v2,
)

NOW = datetime(2026, 7, 31, 9, 0, tzinfo=UTC)


def _artifact(name: str, *, revision: int = 1, seed: str = "a") -> ArtifactRef:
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


def _runtime() -> RuntimeRef:
    return RuntimeRef(
        release_id="release-1",
        runtime_data_profile_id="validation",
        runtime_data_profile_version="validation-v1",
        capability_registry_version="cap-v1",
        source_binding_version="source-v1",
        policy_snapshot_version="policy-v1",
    )


def _grant(*, grant_hash: str = "2" * 64) -> ScopeGrantRef:
    return ScopeGrantRef(
        grant_id="grant-1",
        grant_version="v1",
        grant_hash=grant_hash,
        scope_outcome="full",
        issued_at=NOW - timedelta(minutes=1),
        expires_at=NOW + timedelta(minutes=10),
    )


def _state(**updates) -> AgentRunStateV2:
    payload = dict(
        state_id="state-run-1",
        agent_run_id="run-1",
        revision=1,
        lifecycle="created",
        request_ref=_request(),
        query_envelope_ref=_artifact("query-1", seed="1"),
        runtime_ref=_runtime(),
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


def _advance(
    state: AgentRunStateV2,
    *,
    source_node: str,
    lifecycle: str,
    action: str,
    reason: str,
    **updates,
) -> AgentRunStateV2:
    patch = AgentRunStatePatchV2(
        agent_run_id=state.agent_run_id,
        expected_revision=state.revision,
        source_node=source_node,
        idempotency_key=f"{state.agent_run_id}:{source_node}:{state.revision}",
        lifecycle=lifecycle,
        next_action=AgentRunNextActionV2(action=action, reason_code=reason),
        append_reason_codes=(reason,),
        updated_at=NOW + timedelta(seconds=state.revision),
        **updates,
    )
    return apply_state_patch_v2(state, patch)


def test_state_v2_closes_the_five_layer_and_side_effect_lifecycle() -> None:
    state = _state()
    state = _advance(
        state,
        source_node="query_routing",
        lifecycle="routing",
        action="route_request",
        reason="ROUTING_STARTED",
    )
    state = _advance(
        state,
        source_node="query_routing",
        lifecycle="route_ready",
        action="execute_plan",
        reason="ROUTE_READY",
        context_packet_ref=_artifact("context-1", seed="2"),
        route_plan_ref=_artifact("route-1", seed="3"),
        scope_grant_ref=_grant(),
    )
    state = _advance(
        state,
        source_node="execution",
        lifecycle="executing",
        action="execute_plan",
        reason="EXECUTION_STARTED",
        execution_plan_ref=_artifact("execution-plan-1", seed="4"),
    )
    state = _advance(
        state,
        source_node="execution",
        lifecycle="execution_ready",
        action="process_evidence",
        reason="EXECUTION_READY",
        append_execution_batch_refs=(_artifact("batch-1", seed="5"),),
        budget_state=ExecutionBudgetState(
            max_calls=2,
            used_calls=1,
            max_elapsed_ms=5_000,
            elapsed_ms=100,
        ),
    )
    state = _advance(
        state,
        source_node="evidence",
        lifecycle="evidence_processing",
        action="process_evidence",
        reason="EVIDENCE_PROCESSING",
    )
    state = _advance(
        state,
        source_node="evidence",
        lifecycle="evidence_ready",
        action="run_analysis",
        reason="EVIDENCE_READY",
        evidence_bundle_ref=_artifact("evidence-1", seed="6"),
        analysis_input_ref=_artifact("analysis-input-1", seed="7"),
    )
    state = _advance(
        state,
        source_node="analysis",
        lifecycle="analyzing",
        action="run_analysis",
        reason="ANALYSIS_STARTED",
    )
    state = _advance(
        state,
        source_node="analysis",
        lifecycle="analysis_ready",
        action="plan_delivery",
        reason="ANALYSIS_READY",
        analysis_output_ref=_artifact("analysis-output-1", seed="8"),
    )
    state = _advance(
        state,
        source_node="delivery",
        lifecycle="delivery_planning",
        action="plan_delivery",
        reason="DELIVERY_PLANNING",
    )
    state = _advance(
        state,
        source_node="delivery",
        lifecycle="delivery_ready",
        action="persist_delivery",
        reason="DELIVERY_READY",
        delivery_plan_ref=_artifact("delivery-plan-1", seed="9"),
        answer_view_ref=_artifact("answer-view-1", seed="a"),
    )
    state = _advance(
        state,
        source_node="persist_delivery",
        lifecycle="persisting",
        action="persist_delivery",
        reason="PERSISTING",
    )
    state = _advance(
        state,
        source_node="persist_delivery",
        lifecycle="persisted",
        action="emit_delivery",
        reason="PERSISTED",
        persisted_delivery_ref=_artifact("persisted-delivery-1", seed="b"),
    )
    state = _advance(
        state,
        source_node="emit_delivery",
        lifecycle="emitting",
        action="emit_delivery",
        reason="EMITTING",
    )
    state = _advance(
        state,
        source_node="emit_delivery",
        lifecycle="completed",
        action="complete",
        reason="RUN_COMPLETED",
        emission_ref=_artifact("emission-1", seed="c"),
    )

    assert state.lifecycle == "completed"
    assert state.next_action.action == "complete"
    assert state.revision == 15
    assert state.parent_revision_ref is not None
    assert state.parent_revision_ref.artifact_hash
    assert len(state.control_state.applied_patch_refs) == 14


def test_state_v2_checkpoint_projection_contains_only_safe_refs() -> None:
    state = _state()
    restored = AgentRunStateV2.model_validate(state.model_dump(mode="json"))
    serialized = state.model_dump_json().lower()

    assert restored.state_hash == state.state_hash
    assert all(
        token not in serialized
        for token in (
            "raw_query",
            "document_text",
            "evidence_text",
            "prompt",
            "sql_text",
            "credential",
            "rows",
        )
    )
    with pytest.raises(ValidationError):
        AgentRunStateV2.model_validate(
            {
                **state.model_dump(),
                "raw_query": "不应进入 checkpoint",
            }
        )


def test_state_v2_binds_context_packet_ref_revision_to_request_ref() -> None:
    with pytest.raises(ValidationError, match="id/revision"):
        _state(
            lifecycle="route_ready",
            context_packet_ref=_artifact("context-1", revision=2, seed="2"),
            route_plan_ref=_artifact("route-1", seed="3"),
            scope_grant_ref=_grant(),
            next_action=AgentRunNextActionV2(
                action="execute_plan",
                reason_code="ROUTE_READY",
            ),
        )


def test_state_v2_rejects_cross_layer_jump_budget_expansion_and_scope_overwrite() -> None:
    with pytest.raises(ValueError, match="illegal lifecycle transition"):
        _advance(
            _state(),
            source_node="analysis",
            lifecycle="analysis_ready",
            action="plan_delivery",
            reason="SKIPPED_LAYERS",
            analysis_output_ref=_artifact("analysis-output-1", seed="8"),
        )

    routed = _advance(
        _state(),
        source_node="query_routing",
        lifecycle="routing",
        action="route_request",
        reason="ROUTING_STARTED",
    )
    routed = _advance(
        routed,
        source_node="query_routing",
        lifecycle="route_ready",
        action="execute_plan",
        reason="ROUTE_READY",
        context_packet_ref=_artifact("context-1", seed="2"),
        route_plan_ref=_artifact("route-1", seed="3"),
        scope_grant_ref=_grant(),
    )
    with pytest.raises(ValueError, match="does not own patch fields: scope_grant_ref"):
        _advance(
            routed,
            source_node="execution",
            lifecycle="executing",
            action="execute_plan",
            reason="EXECUTION_STARTED",
            execution_plan_ref=_artifact("execution-plan-1", seed="4"),
            scope_grant_ref=_grant(grant_hash="f" * 64),
        )
    with pytest.raises(ValueError, match="cannot increase max_calls"):
        _advance(
            routed,
            source_node="execution",
            lifecycle="executing",
            action="execute_plan",
            reason="EXECUTION_STARTED",
            execution_plan_ref=_artifact("execution-plan-1", seed="4"),
            budget_state=ExecutionBudgetState(
                max_calls=3,
                used_calls=0,
                max_elapsed_ms=5_000,
                elapsed_ms=0,
            ),
        )


def test_state_v2_patch_is_revision_bound_idempotent_and_collision_safe() -> None:
    state = _state()
    patch = AgentRunStatePatchV2(
        agent_run_id="run-1",
        expected_revision=1,
        source_node="query_routing",
        idempotency_key="run-1:routing",
        lifecycle="routing",
        next_action=AgentRunNextActionV2(
            action="route_request",
            reason_code="ROUTING_STARTED",
        ),
        append_reason_codes=("ROUTING_STARTED",),
        updated_at=NOW + timedelta(seconds=1),
    )
    updated = apply_state_patch_v2(state, patch)

    assert apply_state_patch_v2(updated, patch) == updated
    with pytest.raises(ValueError, match="different patch"):
        apply_state_patch_v2(
            updated,
            patch.model_copy(
                update={
                    "append_reason_codes": ("DIFFERENT",),
                }
            ),
        )
    with pytest.raises(ValueError, match="stale"):
        apply_state_patch_v2(
            updated,
            patch.model_copy(
                update={
                    "idempotency_key": "run-1:stale",
                    "updated_at": NOW + timedelta(seconds=2),
                }
            ),
        )


def test_state_v2_allows_one_bounded_delta_without_replacing_scope() -> None:
    state = _state(
        revision=8,
        parent_revision_ref=_artifact("state-run-1", revision=7, seed="d"),
        lifecycle="evidence_processing",
        context_packet_ref=_artifact("context-1", seed="2"),
        route_plan_ref=_artifact("route-1", seed="3"),
        execution_plan_ref=_artifact("execution-plan-1", seed="4"),
        scope_grant_ref=_grant(),
        execution_batch_refs=(_artifact("batch-1", seed="5"),),
        evidence_bundle_ref=_artifact("evidence-1", seed="6"),
        budget_state=ExecutionBudgetState(
            max_calls=2,
            used_calls=1,
            max_elapsed_ms=5_000,
            elapsed_ms=100,
        ),
        next_action=AgentRunNextActionV2(
            action="process_evidence",
            reason_code="EVIDENCE_PROCESSING",
        ),
        control_state=AgentRunControlStateV2(),
        updated_at=NOW + timedelta(seconds=7),
    )
    state = _advance(
        state,
        source_node="evidence",
        lifecycle="delta_required",
        action="request_bounded_delta",
        reason="DELTA_REQUIRED",
        delta_requirement_ref=_artifact("delta-requirement-1", seed="9"),
    )
    state = _advance(
        state,
        source_node="execution",
        lifecycle="executing",
        action="execute_plan",
        reason="DELTA_EXECUTION_STARTED",
        execution_plan_ref=_artifact("execution-plan-1", revision=2, seed="e"),
        control_state=AgentRunControlStateV2(
            execution_round=2,
            superstep=1,
            bounded_replans_used=1,
            applied_patch_refs=state.control_state.applied_patch_refs,
        ),
    )
    state = _advance(
        state,
        source_node="execution",
        lifecycle="execution_ready",
        action="process_evidence",
        reason="DELTA_EXECUTION_READY",
        append_execution_batch_refs=(_artifact("batch-2", seed="f"),),
        budget_state=ExecutionBudgetState(
            max_calls=2,
            used_calls=2,
            max_elapsed_ms=5_000,
            elapsed_ms=200,
        ),
    )
    state = _advance(
        state,
        source_node="evidence",
        lifecycle="evidence_processing",
        action="process_evidence",
        reason="DELTA_EVIDENCE_PROCESSING",
    )
    state = _advance(
        state,
        source_node="evidence",
        lifecycle="evidence_ready_limited",
        action="run_analysis_limited",
        reason="DELTA_LIMIT_REACHED",
        evidence_bundle_ref=_artifact("evidence-1", revision=2, seed="0"),
        analysis_input_ref=_artifact("analysis-input-1", seed="7"),
    )

    assert state.scope_grant_ref == _grant()
    assert state.execution_plan_ref is not None
    assert state.execution_plan_ref.revision == 2
    assert state.evidence_bundle_ref is not None
    assert state.evidence_bundle_ref.revision == 2
    assert state.control_state.bounded_replans_used == 1
    assert len(state.execution_batch_refs) == 2


def test_state_v2_models_clarification_without_fabricating_a_scope_grant() -> None:
    state = _advance(
        _state(),
        source_node="query_routing",
        lifecycle="routing",
        action="route_request",
        reason="ROUTING_STARTED",
    )
    state = _advance(
        state,
        source_node="query_routing",
        lifecycle="clarification_required",
        action="request_clarification",
        reason="ROUTE_CLARIFICATION_REQUIRED",
        context_packet_ref=_artifact("context-1", seed="2"),
        route_plan_ref=_artifact("route-clarify-1", seed="3"),
        pending_route_state_ref=_artifact("pending-route-1", seed="4"),
    )

    assert state.lifecycle == "clarification_required"
    assert state.scope_grant_ref is None
    with pytest.raises(ValueError, match="terminal state"):
        _advance(
            state,
            source_node="query_routing",
            lifecycle="route_ready",
            action="execute_plan",
            reason="ILLEGAL_RESUME",
        )


def test_state_v2_rejects_noop_patch_unsafe_reason_and_second_delta() -> None:
    state = _state()
    with pytest.raises(ValueError, match="no semantic change"):
        apply_state_patch_v2(
            state,
            AgentRunStatePatchV2(
                agent_run_id="run-1",
                expected_revision=1,
                source_node="query_routing",
                idempotency_key="run-1:noop",
                next_action=state.next_action,
                append_reason_codes=("RUN_CREATED",),
                updated_at=NOW + timedelta(seconds=1),
            ),
        )
    with pytest.raises(ValidationError):
        AgentRunNextActionV2(
            action="route_request",
            reason_code="客户原始问题不能进入这里",
        )

    exhausted = _state(
        revision=9,
        parent_revision_ref=_artifact("state-run-1", revision=8, seed="d"),
        lifecycle="evidence_processing",
        context_packet_ref=_artifact("context-1", seed="2"),
        route_plan_ref=_artifact("route-1", seed="3"),
        execution_plan_ref=_artifact("execution-plan-1", revision=2, seed="e"),
        scope_grant_ref=_grant(),
        execution_batch_refs=(
            _artifact("batch-1", seed="5"),
            _artifact("batch-2", seed="f"),
        ),
        evidence_bundle_ref=_artifact("evidence-1", revision=2, seed="0"),
        delta_requirement_ref=_artifact("delta-requirement-1", seed="9"),
        budget_state=ExecutionBudgetState(
            max_calls=2,
            used_calls=2,
            max_elapsed_ms=5_000,
            elapsed_ms=200,
        ),
        control_state=AgentRunControlStateV2(
            execution_round=2,
            bounded_replans_used=1,
        ),
        next_action=AgentRunNextActionV2(
            action="process_evidence",
            reason_code="EVIDENCE_PROCESSING",
        ),
        updated_at=NOW + timedelta(seconds=8),
    )
    with pytest.raises(ValueError, match="already exhausted"):
        _advance(
            exhausted,
            source_node="evidence",
            lifecycle="delta_required",
            action="request_bounded_delta",
            reason="SECOND_DELTA_REQUIRED",
        )


def test_state_v2_allows_superstep_reset_only_when_delta_advances_round() -> None:
    state = _state(
        revision=8,
        parent_revision_ref=_artifact("state-run-1", revision=7, seed="d"),
        lifecycle="delta_required",
        context_packet_ref=_artifact("context-1", seed="2"),
        route_plan_ref=_artifact("route-1", seed="3"),
        execution_plan_ref=_artifact("execution-plan-1", seed="4"),
        scope_grant_ref=_grant(),
        execution_batch_refs=(_artifact("batch-1", seed="5"),),
        evidence_bundle_ref=_artifact("evidence-1", seed="6"),
        delta_requirement_ref=_artifact("delta-requirement-1", seed="9"),
        control_state=AgentRunControlStateV2(
            execution_round=1,
            superstep=3,
        ),
        next_action=AgentRunNextActionV2(
            action="request_bounded_delta",
            reason_code="DELTA_REQUIRED",
        ),
        updated_at=NOW + timedelta(seconds=7),
    )
    state = _advance(
        state,
        source_node="execution",
        lifecycle="executing",
        action="execute_plan",
        reason="DELTA_EXECUTION_STARTED",
        execution_plan_ref=_artifact("execution-plan-1", revision=2, seed="e"),
        control_state=AgentRunControlStateV2(
            execution_round=2,
            superstep=0,
            bounded_replans_used=1,
            applied_patch_refs=state.control_state.applied_patch_refs,
        ),
    )

    assert state.control_state.execution_round == 2
    assert state.control_state.superstep == 0


def test_state_v2_rejects_execution_round_advance_outside_delta() -> None:
    routed = _state(
        revision=3,
        parent_revision_ref=_artifact("state-run-1", revision=2, seed="d"),
        lifecycle="route_ready",
        context_packet_ref=_artifact("context-1", seed="2"),
        route_plan_ref=_artifact("route-1", seed="3"),
        scope_grant_ref=_grant(),
        next_action=AgentRunNextActionV2(
            action="execute_plan",
            reason_code="ROUTE_READY",
        ),
        updated_at=NOW + timedelta(seconds=2),
    )

    with pytest.raises(ValueError, match="only when Delta resumes Execution"):
        _advance(
            routed,
            source_node="execution",
            lifecycle="executing",
            action="execute_plan",
            reason="EXECUTION_STARTED",
            execution_plan_ref=_artifact("execution-plan-1", seed="4"),
            control_state=AgentRunControlStateV2(
                execution_round=2,
                applied_patch_refs=routed.control_state.applied_patch_refs,
            ),
        )


def test_state_v2_requires_a_new_execution_plan_when_delta_resumes() -> None:
    delta = _state(
        revision=8,
        parent_revision_ref=_artifact("state-run-1", revision=7, seed="d"),
        lifecycle="delta_required",
        context_packet_ref=_artifact("context-1", seed="2"),
        route_plan_ref=_artifact("route-1", seed="3"),
        execution_plan_ref=_artifact("execution-plan-1", seed="4"),
        scope_grant_ref=_grant(),
        execution_batch_refs=(_artifact("batch-1", seed="5"),),
        evidence_bundle_ref=_artifact("evidence-1", seed="6"),
        delta_requirement_ref=_artifact("delta-requirement-1", seed="9"),
        next_action=AgentRunNextActionV2(
            action="request_bounded_delta",
            reason_code="DELTA_REQUIRED",
        ),
        updated_at=NOW + timedelta(seconds=7),
    )

    with pytest.raises(ValueError, match="new ExecutionPlan revision"):
        _advance(
            delta,
            source_node="execution",
            lifecycle="executing",
            action="execute_plan",
            reason="DELTA_EXECUTION_STARTED",
            control_state=AgentRunControlStateV2(
                execution_round=2,
                bounded_replans_used=1,
                applied_patch_refs=delta.control_state.applied_patch_refs,
            ),
        )


def test_state_v2_rejects_delta_requirement_outside_delta_transition() -> None:
    processing = _state(
        revision=7,
        parent_revision_ref=_artifact("state-run-1", revision=6, seed="d"),
        lifecycle="evidence_processing",
        context_packet_ref=_artifact("context-1", seed="2"),
        route_plan_ref=_artifact("route-1", seed="3"),
        execution_plan_ref=_artifact("execution-plan-1", seed="4"),
        scope_grant_ref=_grant(),
        execution_batch_refs=(_artifact("batch-1", seed="5"),),
        next_action=AgentRunNextActionV2(
            action="process_evidence",
            reason_code="EVIDENCE_PROCESSING",
        ),
        updated_at=NOW + timedelta(seconds=6),
    )

    with pytest.raises(ValueError, match="only when entering Delta"):
        _advance(
            processing,
            source_node="evidence",
            lifecycle="evidence_ready",
            action="run_analysis",
            reason="EVIDENCE_READY",
            evidence_bundle_ref=_artifact("evidence-1", seed="6"),
            delta_requirement_ref=_artifact("delta-requirement-1", seed="9"),
            analysis_input_ref=_artifact("analysis-input-1", seed="7"),
        )


def test_state_v2_rejects_safe_error_source_spoofing() -> None:
    with pytest.raises(ValueError, match="safe error owned by another layer"):
        apply_state_patch_v2(
            _state(),
            AgentRunStatePatchV2(
                agent_run_id="run-1",
                expected_revision=1,
                source_node="query_routing",
                idempotency_key="run-1:query-error",
                lifecycle="failed",
                next_action=AgentRunNextActionV2(
                    action="fail",
                    reason_code="ROUTING_FAILED",
                ),
                append_reason_codes=("ROUTING_FAILED",),
                append_safe_errors=(
                    SafeRunErrorV2(
                        error_id="error-1",
                        code="EXECUTION_FAILED",
                        source_node="execution",
                    ),
                ),
                updated_at=NOW + timedelta(seconds=1),
            ),
        )
