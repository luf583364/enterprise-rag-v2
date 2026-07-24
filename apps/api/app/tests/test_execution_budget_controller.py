import pytest

from app.domain.agent_run.budget import (
    BudgetExceededError,
    ExecutionBudgetController,
    ExecutionCancellation,
)
from app.domain.agent_run.planning import AgentExecutionBudget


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


def test_execution_cancellation_is_idempotent_and_first_reason_wins() -> None:
    cancellation = ExecutionCancellation()

    cancellation.cancel("OWNER_CANCELLED")
    cancellation.cancel("LATE_TIMEOUT")

    assert cancellation.is_cancelled is True
    assert cancellation.reason_code == "OWNER_CANCELLED"
    with pytest.raises(ValueError, match="must not be blank"):
        ExecutionCancellation().cancel("  ")
