"""Thread-safe, data-free execution budgets for one precompiled AgentRun plan."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from threading import Lock, RLock
from time import monotonic
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.domain.agent_run.planning import AgentExecutionBudget, ToolName


class BudgetExceededError(RuntimeError):
    """The plan has reached a terminal scheduling limit; callers must not retry implicitly."""


class _CancellationCallback:
    """One callback registration with an unregister/invoke race boundary."""

    def __init__(self, callback: Callable[[], None]) -> None:
        self._callback = callback
        self._lock = RLock()
        self._active = True
        self._invoked = False

    def unregister(self) -> None:
        with self._lock:
            self._active = False

    def invoke(self) -> None:
        # Keep the per-registration lock while invoking. An unregister call
        # that returns is therefore guaranteed not to be followed by a future
        # callback invocation. RLock also permits a callback to unregister itself.
        with self._lock:
            if not self._active or self._invoked:
                return
            self._invoked = True
            try:
                self._callback()
            except Exception:
                # Provider callback details must not escape cancellation or
                # prevent the remaining registered callbacks from running.
                pass


class ExecutionCancellation:
    """Thread-safe cooperative cancellation without framework-specific types."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._cancelled = False
        self._reason_code: str | None = None
        self._callbacks: list[_CancellationCallback] = []

    def cancel(self, reason_code: str = "EXECUTION_CANCELLED") -> None:
        if not reason_code.strip():
            raise ValueError("cancellation reason code must not be blank")
        with self._lock:
            if self._cancelled:
                return
            self._cancelled = True
            self._reason_code = reason_code
            callbacks = tuple(self._callbacks)
            self._callbacks.clear()
        for callback in callbacks:
            callback.invoke()

    def register_cancel_callback(self, callback: Callable[[], None]) -> Callable[[], None]:
        registration = _CancellationCallback(callback)
        with self._lock:
            invoke_immediately = self._cancelled
            if not invoke_immediately:
                self._callbacks.append(registration)
        if invoke_immediately:
            registration.invoke()

        def unregister() -> None:
            registration.unregister()
            with self._lock:
                if registration in self._callbacks:
                    self._callbacks.remove(registration)

        return unregister

    @property
    def is_cancelled(self) -> bool:
        with self._lock:
            return self._cancelled

    @property
    def reason_code(self) -> str | None:
        with self._lock:
            return self._reason_code


class BudgetReservation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    reservation_id: str = Field(default_factory=lambda: str(uuid4()))
    tool_name: ToolName
    reserved_at_ms: int


class ExecutionBudgetSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    total_calls: int
    calls_by_tool: dict[ToolName, int]
    elapsed_ms: int
    state: str
    reason_code: str | None = None


class ExecutionBudgetController:
    """Reserve calls before dispatch and make every terminal decision explicit.

    It deliberately stores only tool categories, counts, and monotonic timing;
    query text, arguments, results, and customer data remain outside this object.
    """

    def __init__(
        self,
        budget: AgentExecutionBudget,
        *,
        now_ms: Callable[[], int] | None = None,
        started_at_ms: int | None = None,
        initial_calls_by_tool: Mapping[ToolName, int] | None = None,
    ) -> None:
        self._budget = budget
        self._now_ms = now_ms or _monotonic_ms
        current_ms = self._now_ms()
        if started_at_ms is not None and (
            type(started_at_ms) is not int or started_at_ms > current_ms
        ):
            raise ValueError("execution start must be an integer no later than now")
        self._started_at_ms = current_ms if started_at_ms is None else started_at_ms
        self._lock = Lock()
        self._state = "active"
        self._reason_code: str | None = None
        prior = dict(initial_calls_by_tool or {})
        if (
            any(type(count) is not int or count < 0 for count in prior.values())
            or sum(prior.values()) > budget.max_calls
            or any(
                count > budget.max_calls_by_tool.get(tool, budget.max_calls)
                for tool, count in prior.items()
            )
        ):
            raise ValueError("invalid prior execution calls")
        if prior:
            ExecutionBudgetSnapshot.model_validate(
                {
                    "total_calls": sum(prior.values()),
                    "calls_by_tool": prior,
                    "elapsed_ms": 0,
                    "state": "active",
                },
                strict=True,
            )
        self._calls_by_tool: dict[ToolName, int] = prior
        self._reservations: set[str] = set()
        self._completed: set[str] = set()

    def reserve(self, tool_name: ToolName) -> BudgetReservation:
        with self._lock:
            self._assert_active()
            self._assert_within_elapsed()
            total_calls = sum(self._calls_by_tool.values())
            if total_calls >= self._budget.max_calls:
                self._limit("TOTAL_CALL_LIMIT_EXHAUSTED")
                raise BudgetExceededError("total call limit exhausted")
            tool_calls = self._calls_by_tool.get(tool_name, 0)
            tool_limit = self._budget.max_calls_by_tool.get(tool_name)
            if tool_limit is not None and tool_calls >= tool_limit:
                raise BudgetExceededError(f"tool call limit exhausted: {tool_name}")

            reservation = BudgetReservation(tool_name=tool_name, reserved_at_ms=self._now_ms())
            self._calls_by_tool[tool_name] = tool_calls + 1
            self._reservations.add(reservation.reservation_id)
            return reservation

    def complete(self, reservation: BudgetReservation) -> ExecutionBudgetSnapshot:
        with self._lock:
            if reservation.reservation_id not in self._reservations:
                raise BudgetExceededError("unknown reservation")
            if reservation.reservation_id in self._completed:
                raise BudgetExceededError("reservation already completed")
            self._assert_active()
            self._assert_within_elapsed()
            self._completed.add(reservation.reservation_id)
            return self._snapshot_unlocked()

    def cancel(self, reason_code: str = "CANCELLED") -> ExecutionBudgetSnapshot:
        with self._lock:
            if self._state == "active":
                self._state = "cancelled"
                self._reason_code = reason_code
            return self._snapshot_unlocked()

    def limit(self, reason_code: str) -> ExecutionBudgetSnapshot:
        """Close the existing authority for a surrounding run's bounded limit."""
        if not reason_code.strip():
            raise ValueError("limit reason code must not be blank")
        with self._lock:
            if self._state == "active":
                self._limit(reason_code)
            return self._snapshot_unlocked()

    def snapshot(self) -> ExecutionBudgetSnapshot:
        with self._lock:
            return self._snapshot_unlocked()

    def _assert_active(self) -> None:
        if self._state != "active":
            raise BudgetExceededError(self._reason_code or self._state.upper())

    def _assert_within_elapsed(self) -> None:
        if self._elapsed_ms() >= self._budget.max_elapsed_ms:
            self._limit("ELAPSED_BUDGET_EXHAUSTED")
            raise BudgetExceededError("elapsed budget exhausted")

    def _limit(self, reason_code: str) -> None:
        self._state = "limited"
        self._reason_code = reason_code

    def _elapsed_ms(self) -> int:
        return max(0, self._now_ms() - self._started_at_ms)

    def _snapshot_unlocked(self) -> ExecutionBudgetSnapshot:
        return ExecutionBudgetSnapshot(
            total_calls=sum(self._calls_by_tool.values()),
            calls_by_tool=dict(self._calls_by_tool),
            elapsed_ms=self._elapsed_ms(),
            state=self._state,
            reason_code=self._reason_code,
        )


def _monotonic_ms() -> int:
    return int(monotonic() * 1000)
