from concurrent.futures import ThreadPoolExecutor
from threading import Lock

import pytest
from pydantic import ValidationError

from app.domain.agent_run.budget import (
    BudgetExceededError,
    ExecutionBudgetController,
    ExecutionCancellation,
)
from app.domain.agent_run.planning import AgentExecutionBudget, MAX_EXECUTION_ELAPSED_MS
from app.domain.db.executor import SqlCancellationToken


def test_reservation_is_atomic_and_enforces_total_and_tool_limits() -> None:
    controller = ExecutionBudgetController(
        AgentExecutionBudget(
            max_calls=2,
            max_elapsed_ms=1_000,
            max_calls_by_tool={"descriptive_analytics": 1},
        ),
        now_ms=lambda: 100,
    )

    controller.reserve("descriptive_analytics")
    with pytest.raises(BudgetExceededError, match="tool call limit"):
        controller.reserve("descriptive_analytics")
    controller.reserve("knowledge_search")
    with pytest.raises(BudgetExceededError, match="total call limit"):
        controller.reserve("knowledge_search")


def test_execution_elapsed_budget_uses_the_shared_bounded_maximum() -> None:
    assert (
        AgentExecutionBudget(max_calls=1, max_elapsed_ms=MAX_EXECUTION_ELAPSED_MS).max_elapsed_ms
        == MAX_EXECUTION_ELAPSED_MS
    )
    with pytest.raises(ValidationError):
        AgentExecutionBudget(max_calls=1, max_elapsed_ms=MAX_EXECUTION_ELAPSED_MS + 1)


def test_timeout_and_cancellation_are_terminal_without_implicit_retry() -> None:
    clock = [100]
    controller = ExecutionBudgetController(
        AgentExecutionBudget(max_calls=2, max_elapsed_ms=100),
        now_ms=lambda: clock[0],
    )

    reservation = controller.reserve("knowledge_search")
    controller.complete(reservation)
    clock[0] = 201
    with pytest.raises(BudgetExceededError, match="elapsed budget"):
        controller.reserve("knowledge_search")

    cancelled = ExecutionBudgetController(
        AgentExecutionBudget(max_calls=1, max_elapsed_ms=100), now_ms=lambda: 100
    )
    cancelled.cancel("USER_CANCELLED")
    with pytest.raises(BudgetExceededError, match="USER_CANCELLED"):
        cancelled.reserve("knowledge_search")
    assert cancelled.snapshot().reason_code == "USER_CANCELLED"


def test_completed_reservation_cannot_be_completed_twice() -> None:
    controller = ExecutionBudgetController(
        AgentExecutionBudget(max_calls=1, max_elapsed_ms=100), now_ms=lambda: 100
    )
    reservation = controller.reserve("knowledge_search")
    controller.complete(reservation)

    with pytest.raises(BudgetExceededError, match="already completed"):
        controller.complete(reservation)


def test_restored_calls_and_elapsed_time_do_not_reset_the_original_limits():
    now = [1_050]
    controller = ExecutionBudgetController(
        AgentExecutionBudget(max_calls=2, max_elapsed_ms=100),
        now_ms=lambda: now[0],
        started_at_ms=1_000,
        initial_calls_by_tool={"knowledge_search": 1},
    )
    assert controller.snapshot().total_calls == 1 and controller.snapshot().elapsed_ms == 50
    controller.complete(controller.reserve("knowledge_search"))
    with pytest.raises(BudgetExceededError):
        controller.reserve("knowledge_search")
    assert controller.snapshot().total_calls == 2


@pytest.mark.parametrize(
    "prior",
    [
        {"knowledge_search": -1},
        {"knowledge_search": True},
        {"knowledge_search": 3},
        {"not_a_tool": 1},
    ],
)
def test_invalid_prior_calls_cannot_create_a_restored_budget(prior):
    with pytest.raises(ValueError):
        ExecutionBudgetController(AgentExecutionBudget(max_calls=2), initial_calls_by_tool=prior)


def test_execution_cancellation_is_idempotent_and_first_reason_wins() -> None:
    cancellation = ExecutionCancellation()

    cancellation.cancel("OWNER_CANCELLED")
    cancellation.cancel("LATE_TIMEOUT")

    assert cancellation.is_cancelled is True
    assert cancellation.reason_code == "OWNER_CANCELLED"
    with pytest.raises(ValueError, match="must not be blank"):
        ExecutionCancellation().cancel("  ")


def test_execution_cancellation_structurally_satisfies_sql_token_and_callbacks_once() -> None:
    cancellation = ExecutionCancellation()
    callback_lock = Lock()
    callback_count = 0

    def callback() -> None:
        nonlocal callback_count
        with callback_lock:
            callback_count += 1

    cancellation.register_cancel_callback(callback)
    with ThreadPoolExecutor(max_workers=8) as pool:
        tuple(pool.map(cancellation.cancel, (f"REASON_{index}" for index in range(32))))

    assert isinstance(cancellation, SqlCancellationToken)
    assert cancellation.is_cancelled is True
    assert callback_count == 1


def test_execution_cancellation_late_registration_is_immediate_and_safe() -> None:
    cancellation = ExecutionCancellation()
    calls: list[str] = []
    cancellation.cancel("OWNER_CANCELLED")

    unregister = cancellation.register_cancel_callback(lambda: calls.append("called"))

    def failed_callback() -> None:
        calls.append("failed")
        raise RuntimeError("private callback failure")

    unregister_failed = cancellation.register_cancel_callback(failed_callback)
    unregister()
    unregister()
    unregister_failed()

    assert calls == ["called", "failed"]


def test_execution_cancellation_unregister_prevents_callback() -> None:
    cancellation = ExecutionCancellation()
    calls: list[str] = []
    unregister = cancellation.register_cancel_callback(lambda: calls.append("called"))

    unregister()
    unregister()
    cancellation.cancel()

    assert calls == []


def test_execution_cancellation_callback_failure_does_not_block_other_callbacks() -> None:
    cancellation = ExecutionCancellation()
    calls: list[str] = []

    def failed_callback() -> None:
        calls.append("failed")
        raise RuntimeError("private callback failure")

    cancellation.register_cancel_callback(failed_callback)
    cancellation.register_cancel_callback(lambda: calls.append("completed"))

    cancellation.cancel("OWNER_CANCELLED")

    assert cancellation.is_cancelled is True
    assert cancellation.reason_code == "OWNER_CANCELLED"
    assert calls == ["failed", "completed"]


def test_explicit_start_keeps_elapsed_before_controller_construction() -> None:
    controller = ExecutionBudgetController(
        AgentExecutionBudget(max_calls=1, max_elapsed_ms=1000),
        now_ms=lambda: 1000,
        started_at_ms=700,
    )
    assert controller.snapshot().elapsed_ms == 300
    controller.reserve("knowledge_search")


@pytest.mark.parametrize("started_at", [1001, True, 1.5, "900"])
def test_explicit_start_rejects_future_or_non_integer_origins(started_at) -> None:
    with pytest.raises(ValueError):
        ExecutionBudgetController(
            AgentExecutionBudget(max_calls=1, max_elapsed_ms=1000),
            now_ms=lambda: 1000,
            started_at_ms=started_at,
        )


def test_public_limit_is_terminal_and_first_reason_wins() -> None:
    controller = ExecutionBudgetController(
        AgentExecutionBudget(max_calls=1, max_elapsed_ms=1000),
        now_ms=lambda: 1000,
    )
    original = controller.limit("MODEL_STEP_LIMIT_EXHAUSTED")
    assert original.state == "limited"
    assert controller.limit("LATE_LIMIT").reason_code == original.reason_code
    assert controller.cancel("LATE_CANCEL").state == "limited"
    with pytest.raises(BudgetExceededError):
        controller.reserve("knowledge_search")


def test_public_limit_preserves_cancellation_and_rejects_blank_reason() -> None:
    controller = ExecutionBudgetController(
        AgentExecutionBudget(max_calls=1, max_elapsed_ms=1000),
        now_ms=lambda: 1000,
    )
    with pytest.raises(ValueError):
        controller.limit("  ")
    assert controller.snapshot().state == "active"
    controller.cancel("OWNER_CANCELLED")
    assert controller.limit("LATE_LIMIT").state == "cancelled"
    assert controller.snapshot().reason_code == "OWNER_CANCELLED"


def test_expired_explicit_start_refuses_dispatch_and_keeps_actual_elapsed() -> None:
    controller = ExecutionBudgetController(
        AgentExecutionBudget(max_calls=1, max_elapsed_ms=1000),
        now_ms=lambda: 2000,
        started_at_ms=700,
    )
    with pytest.raises(BudgetExceededError):
        controller.reserve("knowledge_search")
    value = controller.snapshot()
    assert value.state == "limited" and value.total_calls == 0
    assert value.elapsed_ms == 1300
