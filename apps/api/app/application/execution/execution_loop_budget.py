"""Run-local model/Delta limits around the existing tool budget authority."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from threading import Lock
from time import monotonic

from app.domain.agent_run.budget import (
    BudgetExceededError,
    ExecutionBudgetController,
    ExecutionBudgetSnapshot,
    ExecutionCancellation,
)
from app.domain.agent_run.execution_loop import (
    ExecutionLoopAnchorV1,
    ExecutionLoopBudgetSnapshotV1,
)


class ExecutionLoopBudgetV1:
    """One instance per run, shared by planner, child dispatches and Delta.

    The controller alone counts tools. Call remaining_elapsed_ms before each
    dispatch to enforce an Anchor deadline shorter than its tool budget.
    """

    def __init__(
        self,
        anchor: ExecutionLoopAnchorV1,
        *,
        cancellation: ExecutionCancellation,
        clock: Callable[[], datetime] | None = None,
        monotonic_ms: Callable[[], int] | None = None,
    ) -> None:
        anchor = ExecutionLoopAnchorV1.model_validate(anchor.model_dump())
        self._anchor_ref = anchor.to_ref()
        now = (clock or (lambda: datetime.now(UTC)))()
        if now.tzinfo is None or now.utcoffset() is None or now < anchor.started_at:
            raise ValueError("loop budget requires an aware clock no earlier than its anchor")
        now_ms = monotonic_ms or (lambda: int(monotonic() * 1000))
        started_at_ms = now_ms() - (now - anchor.started_at) // timedelta(milliseconds=1)
        self._execution = ExecutionBudgetController(
            anchor.execution_budget,
            now_ms=now_ms,
            started_at_ms=started_at_ms,
        )
        self._deadline_elapsed_ms = (anchor.deadline_at - anchor.started_at) // timedelta(
            milliseconds=1
        )
        self._model_limit = anchor.max_model_steps
        self._replan_limit = anchor.max_evidence_replans
        self._models_used = 0
        self._replans_used = 0
        self._cancellation = cancellation
        self._lock = Lock()
        controller, lock = self._execution, self._lock

        def cancel() -> None:
            with lock:
                controller.cancel(cancellation.reason_code or "EXECUTION_CANCELLED")

        cancellation.register_cancel_callback(cancel)
        with self._lock:
            self._refresh_unlocked()

    def require_anchor(
        self, anchor: ExecutionLoopAnchorV1, cancellation: ExecutionCancellation
    ) -> None:
        if anchor.to_ref() != self._anchor_ref or cancellation is not self._cancellation:
            raise ValueError("loop budget belongs to another anchor or cancellation token")

    @property
    def execution(self) -> ExecutionBudgetController:
        with self._lock:
            self._refresh_unlocked()
            return self._execution

    def reserve_model_step(self) -> None:
        with self._lock:
            self._require_active_unlocked()
            if self._models_used >= self._model_limit:
                self._execution.limit("MODEL_STEP_LIMIT_EXHAUSTED")
                raise BudgetExceededError("MODEL_STEP_LIMIT_EXHAUSTED")
            self._models_used += 1

    def reserve_evidence_replan(self) -> None:
        with self._lock:
            self._require_active_unlocked()
            if self._replans_used >= self._replan_limit:
                self._execution.limit("EVIDENCE_REPLAN_LIMIT_EXHAUSTED")
                raise BudgetExceededError("EVIDENCE_REPLAN_LIMIT_EXHAUSTED")
            self._replans_used += 1

    def remaining_elapsed_ms(self) -> int:
        with self._lock:
            value = self._refresh_unlocked()
            if value.state != "active":
                return 0
            return max(0, self._deadline_elapsed_ms - value.elapsed_ms)

    def snapshot(self) -> ExecutionLoopBudgetSnapshotV1:
        with self._lock:
            return ExecutionLoopBudgetSnapshotV1(
                execution=self._refresh_unlocked(),
                model_steps_used=self._models_used,
                evidence_replans_used=self._replans_used,
            )

    def _require_active_unlocked(self) -> None:
        value = self._refresh_unlocked()
        if value.state != "active":
            raise BudgetExceededError(value.reason_code or "EXECUTION_BUDGET_TERMINAL")

    def _refresh_unlocked(self) -> ExecutionBudgetSnapshot:
        if self._cancellation.is_cancelled:
            return self._execution.cancel(
                self._cancellation.reason_code or "EXECUTION_CANCELLED",
            )
        value = self._execution.snapshot()
        if value.state == "active" and value.elapsed_ms >= self._deadline_elapsed_ms:
            return self._execution.limit("ELAPSED_BUDGET_EXHAUSTED")
        return value
