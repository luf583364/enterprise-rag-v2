"""Current service-based implementation of the neutral orchestration protocol."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from weakref import WeakValueDictionary

import anyio

from app.application.agent_tools import ToolExecutionContext, ToolExecutionContextV2
from app.application.execution_result_validator import (
    ExecutionResultValidationError,
    ExecutionResultValidator,
)
from app.application.orchestration_runtime import ExecutionRunOptions
from app.application.plan_executor import PlanExecutor
from app.domain.agent_run.budget import ExecutionCancellation
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result import ExecutionResultBatch
from app.domain.agent_run.execution_result_v2 import (
    EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
    ExecutionResultBatchV2,
)
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel


@dataclass(frozen=True)
class _CachedBatch:
    batch: ExecutionResultBatch
    expires_at: datetime


@dataclass(frozen=True)
class _CachedBatchV2:
    batch: ExecutionResultBatchV2
    closure_hash: str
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
        self._replay_v2: dict[str, _CachedBatchV2] = {}
        # Active callers keep a strong reference. Inactive keys cannot turn the
        # idempotency guard into an unbounded second persistence store.
        self._locks: WeakValueDictionary[str, anyio.Lock] = WeakValueDictionary()
        self._locks_v2: WeakValueDictionary[str, anyio.Lock] = WeakValueDictionary()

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

    async def execute_v2(
        self,
        plan: ExecutionPlan,
        context: ToolExecutionContextV2,
        options: ExecutionRunOptions,
        node_inputs: Mapping[str, ContractModel],
        runtime_lineage_ref: RuntimeLineageRefV1,
        *,
        cancellation: ExecutionCancellation | None = None,
    ) -> ExecutionResultBatchV2:
        """Run native V2 tools with a schema/hash-isolated replay namespace."""

        if not isinstance(context, ToolExecutionContextV2):
            raise TypeError("execute_v2 requires ToolExecutionContextV2")
        if options.expected_plan_revision != plan.revision:
            raise ExecutionResultValidationError("STALE_PLAN_REVISION")
        closure_hash = _v2_closure_hash(
            plan,
            context,
            options,
            node_inputs,
            runtime_lineage_ref,
        )
        replay_key = options.idempotency_key
        lock = self._locks_v2.setdefault(replay_key, anyio.Lock())
        async with lock:
            now = _aware(self._clock())
            self._purge(now)
            cached = self._replay_v2.get(replay_key)
            if cached is not None:
                if cached.closure_hash != closure_hash:
                    raise ExecutionResultValidationError("IDEMPOTENCY_CONFLICT")
                return _validate_v2_batch(
                    cached.batch,
                    context=context,
                    options=options,
                    runtime_lineage_ref=runtime_lineage_ref,
                )
            batch = await self._executor.execute_v2(
                plan,
                context,
                node_inputs,
                runtime_lineage_ref,
                idempotency_key=options.idempotency_key,
                execution_round=options.execution_round,
                superstep=options.superstep,
                cancellation=cancellation,
            )
            validated = _validate_v2_batch(
                batch,
                context=context,
                options=options,
                runtime_lineage_ref=runtime_lineage_ref,
            )
            self._store_v2(
                replay_key,
                closure_hash,
                validated,
                now=now,
            )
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
        v2_keys = [
            key
            for key, cached in self._replay_v2.items()
            if cached.batch.request_ref.agent_run_id == agent_run_id
        ]
        for key in v2_keys:
            self._replay_v2.pop(key, None)
            self._locks_v2.pop(key, None)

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

    def _store_v2(
        self,
        replay_key: str,
        closure_hash: str,
        batch: ExecutionResultBatchV2,
        *,
        now: datetime,
    ) -> None:
        if len(self._replay_v2) >= self._replay_max_entries:
            oldest_key = min(
                self._replay_v2,
                key=lambda key: self._replay_v2[key].expires_at,
            )
            self._replay_v2.pop(oldest_key, None)
        expires_at = min(
            now + timedelta(seconds=self._replay_ttl_seconds),
            batch.scope_grant_ref.expires_at,
        )
        self._replay_v2[replay_key] = _CachedBatchV2(
            batch=batch,
            closure_hash=closure_hash,
            expires_at=expires_at,
        )

    def _purge(self, now: datetime) -> None:
        expired = [key for key, value in self._replay.items() if value.expires_at <= now]
        for key in expired:
            self._replay.pop(key, None)
        expired_v2 = [key for key, value in self._replay_v2.items() if value.expires_at <= now]
        for key in expired_v2:
            self._replay_v2.pop(key, None)


def _v2_closure_hash(
    plan: ExecutionPlan,
    context: ToolExecutionContextV2,
    options: ExecutionRunOptions,
    node_inputs: Mapping[str, ContractModel],
    runtime_lineage_ref: RuntimeLineageRefV1,
) -> str:
    input_closure = {}
    for node_id, value in sorted(node_inputs.items()):
        if not isinstance(value, ContractModel):
            raise ValueError(f"node input {node_id!r} must be a frozen ContractModel")
        input_closure[node_id] = {
            "contract_type": f"{type(value).__module__}.{type(value).__qualname__}",
            "schema_hash": canonical_sha256(type(value).model_json_schema()),
            "value_hash": canonical_sha256(value),
        }
    return canonical_sha256(
        {
            "schema_version": EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
            "request_ref": context.control.binding.request_ref.model_dump(mode="json"),
            "plan_ref": context.control.binding.plan_ref.model_dump(mode="json"),
            "scope_grant_ref": context.control.binding.scope_grant_ref.model_dump(mode="json"),
            "runtime_lineage_ref": runtime_lineage_ref.model_dump(mode="json"),
            "execution_round": options.execution_round,
            "superstep": options.superstep,
            "plan_hash": canonical_sha256(plan),
            "context_hash": canonical_sha256(context),
            "node_inputs": input_closure,
        }
    )


def _validate_v2_batch(
    batch: ExecutionResultBatchV2,
    *,
    context: ToolExecutionContextV2,
    options: ExecutionRunOptions,
    runtime_lineage_ref: RuntimeLineageRefV1,
) -> ExecutionResultBatchV2:
    try:
        accepted = ExecutionResultBatchV2.model_validate(batch.model_dump())
    except Exception as exc:
        raise ExecutionResultValidationError("INVALID_V2_RESULT_BATCH") from exc
    exact = (
        accepted.idempotency_key == options.idempotency_key
        and accepted.request_ref == context.control.binding.request_ref
        and accepted.plan_ref == context.control.binding.plan_ref
        and accepted.scope_grant_ref == context.control.binding.scope_grant_ref
        and accepted.runtime_lineage_ref == runtime_lineage_ref
        and accepted.execution_round == options.execution_round
        and accepted.superstep == options.superstep
    )
    if not exact:
        raise ExecutionResultValidationError("INVALID_V2_RESULT_BATCH")
    return accepted


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("orchestration clock must return a timezone-aware datetime")
    return value
