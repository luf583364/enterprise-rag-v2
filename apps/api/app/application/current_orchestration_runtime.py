"""Current service-based implementation of the neutral orchestration protocol."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from weakref import WeakValueDictionary

import anyio

from app.application.agent_tools import ToolExecutionContext
from app.application.execution_result_validator import (
    ExecutionResultValidationError,
    ExecutionResultValidator,
)
from app.application.orchestration_runtime import ExecutionRunOptions
from app.application.plan_executor import PlanExecutor
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import ExecutionResultBatch


@dataclass(frozen=True)
class _CachedBatch:
    batch: ExecutionResultBatch
    expires_at: datetime


class CurrentOrchestrationRuntime:
    """Run the current DAG scheduler with bounded, request-scoped idempotent replay."""

    runtime_id = "current-service-runtime.v1"

    def __init__(
        self,
        executor: PlanExecutor,
        *,
        validator: ExecutionResultValidator | None = None,
        clock: Callable[[], datetime] | None = None,
        replay_ttl_seconds: int = 300,
        replay_max_entries: int = 128,
    ) -> None:
        if replay_ttl_seconds <= 0 or replay_max_entries <= 0:
            raise ValueError("replay TTL and capacity must be positive")
        self._executor = executor
        self._validator = validator or ExecutionResultValidator()
        self._clock = clock or (lambda: datetime.now(UTC))
        self._replay_ttl_seconds = replay_ttl_seconds
        self._replay_max_entries = replay_max_entries
        self._replay: dict[str, _CachedBatch] = {}
        # Active callers keep a strong reference. Inactive keys cannot turn the
        # idempotency guard into an unbounded second persistence store.
        self._locks: WeakValueDictionary[str, anyio.Lock] = WeakValueDictionary()

    async def execute(
        self,
        plan: ExecutionPlan,
        context: ToolExecutionContext,
        options: ExecutionRunOptions,
        *,
        cancellation: ExecutionCancellation | None = None,
    ) -> ExecutionResultBatch:
        if options.expected_plan_revision != plan.revision:
            raise ExecutionResultValidationError("STALE_PLAN_REVISION")
        lock = self._locks.setdefault(options.idempotency_key, anyio.Lock())
        async with lock:
            now = _aware(self._clock())
            self._purge(now)
            cached = self._replay.get(options.idempotency_key)
            if cached is not None:
                return self._validator.validate_replay(
                    cached.batch,
                    control=context.control,
                    options=options,
                )
            batch = await self._executor.execute(
                plan,
                context,
                idempotency_key=options.idempotency_key,
                execution_round=options.execution_round,
                superstep=options.superstep,
                cancellation=cancellation,
            )
            validated = self._validator.validate(
                batch,
                control=context.control,
                options=options,
            )
            self._store(validated, now=now)
            return validated

    def release(self, agent_run_id: str) -> None:
        keys = [
            key
            for key, cached in self._replay.items()
            if cached.batch.request_ref.agent_run_id == agent_run_id
        ]
        for key in keys:
            self._replay.pop(key, None)
            self._locks.pop(key, None)

    def _store(self, batch: ExecutionResultBatch, *, now: datetime) -> None:
        if len(self._replay) >= self._replay_max_entries:
            oldest_key = min(
                self._replay,
                key=lambda key: self._replay[key].expires_at,
            )
            self._replay.pop(oldest_key, None)
        expires_at = min(
            now + timedelta(seconds=self._replay_ttl_seconds),
            batch.scope_grant_ref.expires_at,
        )
        self._replay[batch.idempotency_key] = _CachedBatch(
            batch=batch,
            expires_at=expires_at,
        )

    def _purge(self, now: datetime) -> None:
        expired = [key for key, value in self._replay.items() if value.expires_at <= now]
        for key in expired:
            self._replay.pop(key, None)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("orchestration clock must return a timezone-aware datetime")
    return value
