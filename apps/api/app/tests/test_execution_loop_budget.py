"""Local budget checks only; no model, business data or loop acceptance."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from app.application.execution.execution_loop_budget import ExecutionLoopBudgetV1
from app.domain.agent_run.budget import BudgetExceededError, ExecutionCancellation
from app.domain.agent_run.execution_loop import ExecutionLoopAnchorV1
from app.tests.test_execution_loop_contract_v1 import NOW, _anchor


def _case(*, age_ms=0, deadline_ms=15000, **updates):
    anchor = ExecutionLoopAnchorV1.model_validate(
        _anchor().model_dump()
        | {
            "deadline_at": NOW + timedelta(milliseconds=deadline_ms),
        }
        | updates
    )
    monotonic = [100000]
    wall_clock = [NOW + timedelta(milliseconds=age_ms)]
    cancellation = ExecutionCancellation()
    budget = ExecutionLoopBudgetV1(
        anchor,
        cancellation=cancellation,
        clock=lambda: wall_clock[0],
        monotonic_ms=lambda: monotonic[0],
    )
    return budget, cancellation, monotonic, wall_clock


def test_tool_counts_share_the_original_controller_across_steps_retries_and_delta():
    budget, _, _, _ = _case()
    original = budget.execution
    first = original.reserve("descriptive_analytics")
    original.complete(first)
    budget.reserve_model_step()
    # Failed dispatches keep their reservation, like a retry or later Delta.
    original.reserve("descriptive_analytics")
    budget.reserve_evidence_replan()
    assert budget.execution is original
    third = budget.execution.reserve("knowledge_search")
    budget.execution.complete(third)
    value = budget.snapshot()
    assert value.execution.total_calls == 3
    assert value.execution.calls_by_tool == {"descriptive_analytics": 2, "knowledge_search": 1}
    assert value.model_steps_used == 1 and value.evidence_replans_used == 1
    with pytest.raises(BudgetExceededError):
        budget.execution.reserve("knowledge_search")
    assert budget.snapshot().execution.state == "limited"


def test_original_per_tool_limit_is_preserved_without_a_second_counter():
    limits = _anchor().execution_budget.model_dump() | {
        "max_calls_by_tool": {"descriptive_analytics": 1},
    }
    budget, _, _, _ = _case(execution_budget=limits)
    budget.execution.reserve("descriptive_analytics")
    with pytest.raises(BudgetExceededError):
        budget.execution.reserve("descriptive_analytics")
    budget.execution.reserve("knowledge_search")
    assert budget.snapshot().execution.total_calls == 2


def test_mutating_the_callers_anchor_cannot_widen_the_bound_tool_budget():
    anchor = _anchor().model_copy(
        update={
            "execution_budget": _anchor().execution_budget.model_copy(
                update={
                    "max_calls_by_tool": {"descriptive_analytics": 1},
                }
            ),
        }
    )
    budget = ExecutionLoopBudgetV1(
        anchor,
        cancellation=ExecutionCancellation(),
        clock=lambda: NOW,
        monotonic_ms=lambda: 100,
    )
    anchor.execution_budget.max_calls_by_tool["descriptive_analytics"] = 3
    budget.execution.reserve("descriptive_analytics")
    with pytest.raises(BudgetExceededError):
        budget.execution.reserve("descriptive_analytics")
    assert budget.snapshot().execution.total_calls == 1


def test_late_construction_keeps_original_elapsed_and_deadline():
    budget, _, monotonic, _ = _case(age_ms=4000, deadline_ms=10000)
    assert budget.execution.snapshot().elapsed_ms == 4000
    assert budget.remaining_elapsed_ms() == 6000
    monotonic[0] += 2500
    assert budget.snapshot().execution.elapsed_ms == 6500
    assert budget.remaining_elapsed_ms() == 3500


def test_elapsed_time_uses_monotonic_clock_after_anchor_binding():
    budget, _, monotonic, wall_clock = _case()
    wall_clock[0] += timedelta(days=365)
    monotonic[0] += 500
    assert budget.remaining_elapsed_ms() == 14500
    wall_clock[0] -= timedelta(days=730)
    monotonic[0] += 500
    assert budget.remaining_elapsed_ms() == 14000


@pytest.mark.parametrize(
    "method", ["remaining_elapsed_ms", "snapshot", "reserve_model_step", "reserve_evidence_replan"]
)
def test_shorter_absolute_deadline_closes_every_wrapper_entry(method):
    budget, _, monotonic, _ = _case(deadline_ms=1000)
    monotonic[0] += 1000
    call = getattr(budget, method)
    if method.startswith("reserve"):
        with pytest.raises(BudgetExceededError):
            call()
    else:
        call()
    value = budget.snapshot()
    assert value.execution.state == "limited"
    assert value.execution.reason_code == "ELAPSED_BUDGET_EXHAUSTED"
    assert value.model_steps_used == value.evidence_replans_used == 0
    with pytest.raises(BudgetExceededError):
        budget.execution.reserve("descriptive_analytics")


def test_timeout_keeps_honest_elapsed_without_clamping_or_reopening():
    budget, _, monotonic, _ = _case(deadline_ms=1000)
    monotonic[0] += 1800
    assert budget.remaining_elapsed_ms() == 0
    assert budget.snapshot().execution.elapsed_ms == 1800
    monotonic[0] += 500
    assert budget.snapshot().execution.elapsed_ms == 2300
    assert budget.snapshot().execution.state == "limited"


def test_already_expired_anchor_starts_terminal_without_new_calls():
    budget, _, _, _ = _case(age_ms=2000, deadline_ms=1000)
    assert budget.remaining_elapsed_ms() == 0
    assert budget.snapshot().execution.state == "limited"
    assert budget.snapshot().execution.elapsed_ms == 2000
    with pytest.raises(BudgetExceededError):
        budget.reserve_model_step()


def test_model_reservations_are_atomic_and_failed_calls_are_not_refunded():
    budget, _, _, _ = _case(max_model_steps=2)

    def attempt(_):
        try:
            budget.reserve_model_step()
            return True
        except BudgetExceededError:
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        accepted = list(pool.map(attempt, range(16)))
    assert sum(accepted) == 2
    value = budget.snapshot()
    assert value.model_steps_used == 2 and value.execution.total_calls == 0
    assert value.execution.state == "limited"
    assert value.execution.reason_code == "MODEL_STEP_LIMIT_EXHAUSTED"
    with pytest.raises(BudgetExceededError):
        budget.execution.reserve("descriptive_analytics")


@pytest.mark.parametrize("allowed", [0, 1])
def test_evidence_replan_never_exceeds_original_zero_or_one_limit(allowed):
    budget, _, _, _ = _case(max_evidence_replans=allowed)

    def attempt(_):
        try:
            budget.reserve_evidence_replan()
            return True
        except BudgetExceededError:
            return False

    with ThreadPoolExecutor(max_workers=4) as pool:
        accepted = list(pool.map(attempt, range(4)))
    assert sum(accepted) == allowed
    value = budget.snapshot()
    assert value.evidence_replans_used == allowed
    assert value.execution.state == "limited"
    assert value.execution.reason_code == "EVIDENCE_REPLAN_LIMIT_EXHAUSTED"


def test_cancellation_immediately_closes_the_exposed_controller_and_all_reservations():
    budget, cancellation, _, _ = _case()
    budget.reserve_model_step()
    cancellation.cancel("OWNER_CANCELLED")
    assert budget.execution.snapshot().state == "cancelled"
    assert budget.execution.snapshot().reason_code == "OWNER_CANCELLED"
    for call in (
        budget.reserve_model_step,
        budget.reserve_evidence_replan,
        lambda: budget.execution.reserve("descriptive_analytics"),
    ):
        with pytest.raises(BudgetExceededError):
            call()
    assert budget.remaining_elapsed_ms() == 0
    assert budget.snapshot().model_steps_used == 1
    assert budget.snapshot().evidence_replans_used == 0


def test_already_cancelled_token_binds_terminal_controller():
    token = ExecutionCancellation()
    token.cancel("OWNER_CANCELLED")
    budget = ExecutionLoopBudgetV1(
        _anchor(),
        cancellation=token,
        clock=lambda: NOW,
        monotonic_ms=lambda: 100,
    )
    assert budget.snapshot().execution.state == "cancelled"
    assert budget.remaining_elapsed_ms() == 0


def test_first_terminal_reason_is_not_changed_by_late_cancellation_or_timeout():
    budget, token, monotonic, _ = _case(max_model_steps=1)
    budget.reserve_model_step()
    with pytest.raises(BudgetExceededError):
        budget.reserve_model_step()
    token.cancel("OWNER_CANCELLED")
    monotonic[0] += 20000
    value = budget.snapshot()
    assert value.execution.state == "limited"
    assert value.execution.reason_code == "MODEL_STEP_LIMIT_EXHAUSTED"
    assert value.model_steps_used == 1 and value.execution.elapsed_ms == 20000


def test_copied_invalid_anchor_is_revalidated():
    forged = _anchor().model_copy(update={"max_model_steps": 0})
    with pytest.raises(ValueError):
        ExecutionLoopBudgetV1(
            forged,
            cancellation=ExecutionCancellation(),
            clock=lambda: NOW,
            monotonic_ms=lambda: 100,
        )


@pytest.mark.parametrize("now", [NOW.replace(tzinfo=None), NOW - timedelta(milliseconds=1)])
def test_naive_clock_or_future_anchor_is_rejected(now):
    with pytest.raises(ValueError):
        ExecutionLoopBudgetV1(
            _anchor(),
            cancellation=ExecutionCancellation(),
            clock=lambda: now,
            monotonic_ms=lambda: 100,
        )
