from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.domain.agent_run.execution_result import ArtifactRef, PlanRef, RequestRef, RuntimeRef, ScopeGrantRef
from app.domain.agent_run.state import (
    AgentRunControlState,
    AgentRunState,
    AgentRunStatePatch,
    ExecutionBudgetState,
    NextAction,
    apply_state_patch,
)

NOW = datetime(2026, 7, 22, tzinfo=UTC)


def _state(**updates) -> AgentRunState:
    payload = dict(
        state_id="state-run-1",
        agent_run_id="run-1",
        revision=1,
        lifecycle="plan_validated",
        request_ref=RequestRef(
            request_id="req-1",
            trace_id="req-1",
            agent_run_id="run-1",
            actor_id="user-1",
            workspace="business",
            query_envelope_hash="a" * 64,
            context_packet_id="packet-1",
            context_packet_revision=1,
        ),
        plan_ref=PlanRef(
            route_plan_id="route-1",
            route_plan_revision=1,
            route_plan_hash="b" * 64,
            execution_plan_id="exec-1",
            execution_plan_revision=1,
            execution_plan_hash="c" * 64,
        ),
        scope_grant_ref=ScopeGrantRef(
            grant_id="grant-1",
            grant_version="v1",
            grant_hash="d" * 64,
            scope_outcome="full",
            issued_at=NOW,
            expires_at=NOW + timedelta(minutes=5),
        ),
        runtime_ref=RuntimeRef(
            release_id="rel-1",
            runtime_data_profile_id="smoke",
            runtime_data_profile_version="smoke-v1",
            capability_registry_version="cap-v1",
            source_binding_version="binding-v1",
            policy_snapshot_version="policy-v1",
        ),
        budget_state=ExecutionBudgetState(
            max_calls=3,
            used_calls=0,
            max_elapsed_ms=1000,
            elapsed_ms=0,
        ),
        next_action=NextAction(action="execute_ready_nodes", reason_code="PLAN_READY"),
        created_at=NOW,
        updated_at=NOW,
    )
    payload.update(updates)
    return AgentRunState(**payload)


def _patch(**updates) -> AgentRunStatePatch:
    payload = dict(
        agent_run_id="run-1",
        expected_revision=1,
        source_node="current-runtime",
        idempotency_key="run-1:patch-1",
        lifecycle="executing",
        append_execution_batch_refs=(
            ArtifactRef(artifact_id="batch-1", revision=1, artifact_hash="e" * 64),
        ),
        next_action=NextAction(action="execute_ready_nodes", reason_code="RUNNING"),
        updated_at=NOW + timedelta(seconds=1),
    )
    payload.update(updates)
    return AgentRunStatePatch(**payload)


def test_state_is_immutable_hash_stable_and_contains_only_safe_refs() -> None:
    state = _state()
    restored = AgentRunState.model_validate(state.model_dump(mode="json"))

    assert restored.state_hash == state.state_hash
    serialized = state.model_dump_json().lower()
    assert all(
        token not in serialized
        for token in ("raw_query", "rows", "document_text", "sql", "history")
    )
    with pytest.raises(ValidationError):
        state.lifecycle = "failed"  # type: ignore[misc]


def test_patch_is_revision_bound_hash_stable_idempotent_and_additive() -> None:
    state = _state()
    patch = _patch()
    restored = AgentRunStatePatch.model_validate(patch.model_dump(mode="json"))

    updated = apply_state_patch(state, patch)

    assert restored.patch_hash == patch.patch_hash
    assert updated.revision == 2
    assert updated.parent_revision_ref is not None
    assert updated.parent_revision_ref.artifact_hash == state.state_hash
    assert updated.execution_batch_refs[0].artifact_id == "batch-1"
    assert updated.control_state.applied_patch_refs[0].patch_hash == patch.patch_hash
    assert apply_state_patch(updated, patch) == updated


def test_patch_rejects_stale_revision_and_idempotency_key_collision() -> None:
    state = _state()
    patch = _patch()
    updated = apply_state_patch(state, patch)

    with pytest.raises(ValueError, match="different patch"):
        apply_state_patch(
            updated,
            patch.model_copy(
                update={
                    "lifecycle": "execution_completed",
                    "updated_at": NOW + timedelta(seconds=2),
                }
            ),
        )
    with pytest.raises(ValueError, match="stale"):
        apply_state_patch(
            updated,
            _patch(
                idempotency_key="run-1:patch-2",
                updated_at=NOW + timedelta(seconds=2),
            ),
        )


@pytest.mark.parametrize(
    "budget",
    [
        ExecutionBudgetState(max_calls=4, used_calls=0, max_elapsed_ms=1000, elapsed_ms=0),
        ExecutionBudgetState(max_calls=3, used_calls=0, max_elapsed_ms=1100, elapsed_ms=0),
    ],
)
def test_patch_cannot_expand_budget(budget: ExecutionBudgetState) -> None:
    with pytest.raises(ValueError, match="cannot increase"):
        apply_state_patch(
            _state(),
            _patch(
                lifecycle=None,
                append_execution_batch_refs=(),
                budget_state=budget,
            ),
        )


@pytest.mark.parametrize(
    "budget",
    [
        ExecutionBudgetState(
            max_calls=3, used_calls=1, max_elapsed_ms=1000, elapsed_ms=200
        ),
        ExecutionBudgetState(
            max_calls=3, used_calls=2, max_elapsed_ms=1000, elapsed_ms=100
        ),
    ],
)
def test_patch_cannot_rewind_consumed_budget(budget: ExecutionBudgetState) -> None:
    current = _state(
        budget_state=ExecutionBudgetState(
            max_calls=3, used_calls=2, max_elapsed_ms=1000, elapsed_ms=200
        )
    )
    with pytest.raises(ValueError, match="cannot decrease"):
        apply_state_patch(
            current,
            _patch(
                lifecycle=None,
                append_execution_batch_refs=(),
                budget_state=budget,
            ),
        )


def test_patch_cannot_rewind_control_or_overwrite_evidence() -> None:
    current = _state(
        control_state=AgentRunControlState(execution_round=2, superstep=3),
        evidence_bundle_ref=ArtifactRef(
            artifact_id="bundle-1", revision=1, artifact_hash="f" * 64
        ),
    )
    with pytest.raises(ValueError, match="decrease execution_round"):
        apply_state_patch(
            current,
            _patch(
                lifecycle=None,
                append_execution_batch_refs=(),
                control_state=AgentRunControlState(execution_round=1, superstep=0),
            ),
        )
    with pytest.raises(ValueError, match="cannot be overwritten"):
        apply_state_patch(
            current,
            _patch(
                lifecycle=None,
                append_execution_batch_refs=(),
                evidence_bundle_ref=ArtifactRef(
                    artifact_id="bundle-2", revision=1, artifact_hash="1" * 64
                ),
            ),
        )


def test_patch_cannot_clear_cancellation_or_rewind_time() -> None:
    current = _state(
        control_state=AgentRunControlState(
            cancellation_requested=True,
        )
    )
    with pytest.raises(ValueError, match="cannot clear cancellation"):
        apply_state_patch(
            current,
            _patch(
                lifecycle=None,
                append_execution_batch_refs=(),
                control_state=AgentRunControlState(),
            ),
        )
    with pytest.raises(ValueError, match="cannot move backwards"):
        apply_state_patch(
            _state(updated_at=NOW + timedelta(seconds=2)),
            _patch(updated_at=NOW + timedelta(seconds=1)),
        )
def test_illegal_lifecycle_terminal_patch_and_missing_error_fail_closed() -> None:
    with pytest.raises(ValueError, match="illegal lifecycle"):
        apply_state_patch(_state(), _patch(lifecycle="evidence_ready"))
    with pytest.raises(ValidationError, match="requires an error ref"):
        _state(lifecycle="failed")
    failed = _state(
        lifecycle="failed",
        error_refs=("error-1",),
        next_action=NextAction(action="fail", reason_code="EXECUTION_FAILED"),
    )
    with pytest.raises(ValueError, match="terminal state"):
        apply_state_patch(failed, _patch())


def test_state_rejects_cross_run_cancel_without_reason_and_terminal_action_mismatch() -> None:
    with pytest.raises(ValidationError, match="must match request_ref"):
        _state(agent_run_id="run-other")
    with pytest.raises(ValidationError, match="recorded cancellation reason"):
        _state(
            lifecycle="cancelled",
            next_action=NextAction(action="cancel", reason_code="OWNER_CANCELLED"),
        )
    with pytest.raises(ValidationError, match="does not match next action"):
        _state(
            lifecycle="failed",
            error_refs=("error-1",),
            next_action=NextAction(action="refuse", reason_code="WRONG_ACTION"),
        )


def test_empty_patch_and_naive_timestamps_fail_closed() -> None:
    with pytest.raises(ValidationError, match="at least one change"):
        AgentRunStatePatch(
            agent_run_id="run-1",
            expected_revision=1,
            source_node="runtime",
            idempotency_key="empty",
            updated_at=NOW,
        )
    with pytest.raises(ValidationError, match="timezone-aware"):
        _patch(updated_at=datetime(2026, 7, 22))
