"""Execute one scope-bound plan and emit a canonical ExecutionResultBatch v1."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from time import monotonic

import anyio
from pydantic import BaseModel, ConfigDict

from app.application.agent_tools import AgentTool, ToolExecutionContext, ToolResultEnvelope
from app.application.execution_control_context import ExecutionScopeViolation
from app.domain.agent_run.budget import (
    BudgetExceededError,
    ExecutionBudgetController,
    ExecutionCancellation,
)
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import (
    BudgetUsage,
    CapabilityRef,
    DependencySummary,
    ExecutionMetrics,
    ExecutionResultBatch,
    Freshness,
    NodeRef,
    PayloadDescriptor,
    PolicyProof,
    RequirementBinding,
    SafeToolError,
    SourceProvenance,
    TemporalScope,
    ToolResultEnvelope as CanonicalToolResultEnvelope,
    derive_batch_status,
    describe_inline_payload,
    summarize_content,
    summarize_failures,
)
from app.domain.agent_run.planning import AgentExecutionBudget
from app.domain.query_routing.hashing import canonical_sha256


class PlanExecutionResult(BaseModel):
    """Temporary legacy projection retained only until EE-06 migrates Evidence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    execution_id: str
    envelopes: list[ToolResultEnvelope]


CanonicalPlanExecutionResult = ExecutionResultBatch


class PlanExecutor:
    """DAG scheduler with explicit dependency, budget and cancellation gates."""

    def __init__(
        self,
        tools: Iterable[AgentTool],
        *,
        clock: Callable[[], datetime] | None = None,
        monotonic_ms: Callable[[], int] | None = None,
    ) -> None:
        self._tools = {tool.tool_name: tool for tool in tools}
        self._clock = clock or (lambda: datetime.now(UTC))
        self._monotonic_ms = monotonic_ms or _monotonic_ms

    async def execute(
        self,
        plan: ExecutionPlan,
        context: ToolExecutionContext,
        *,
        idempotency_key: str | None = None,
        execution_round: int = 1,
        superstep: int = 0,
        cancellation: ExecutionCancellation | None = None,
    ) -> ExecutionResultBatch:
        if plan != context.control.plan:
            raise ValueError("execution plan does not match the scope-bound control context")
        if execution_round < 1 or superstep < 0:
            raise ValueError("execution round/superstep is out of range")
        batch_key = idempotency_key or (
            f"{context.agent_run_id}:{plan.execution_id}:round-{execution_round}:step-{superstep}"
        )
        started_at = _aware(self._clock())
        if started_at >= context.control.binding.scope_grant_ref.expires_at:
            raise ExecutionScopeViolation("SCOPE_GRANT_EXPIRED")
        budget = ExecutionBudgetController(
            AgentExecutionBudget(
                max_calls=plan.max_calls,
                max_elapsed_ms=plan.max_elapsed_ms,
            ),
            now_ms=self._monotonic_ms,
        )
        cancellation = cancellation or ExecutionCancellation()
        remaining = {node.node_id: node for node in plan.nodes}
        completed: dict[str, ToolResultEnvelope] = {}
        max_parallel_nodes = 1
        while remaining:
            ready = [
                node
                for node in remaining.values()
                if all(dependency in completed for dependency in node.depends_on)
            ]
            if not ready:
                raise ValueError("validated ExecutionPlan contains unschedulable dependencies")
            if cancellation.is_cancelled:
                for node in ready:
                    completed[node.node_id] = _cancelled(
                        node,
                        context,
                        cancellation.reason_code or "EXECUTION_CANCELLED",
                    )
                    del remaining[node.node_id]
                continue
            runnable = [
                node
                for node in ready
                if all(
                    completed[dependency].status in {"ok", "empty"}
                    for dependency in node.depends_on
                )
            ]
            for node in ready:
                if node not in runnable:
                    completed[node.node_id] = _denied(
                        node, context, "DEPENDENCY_UNAVAILABLE"
                    )
                    del remaining[node.node_id]
            if runnable:
                max_parallel_nodes = max(max_parallel_nodes, len(runnable))
                batch_results = await self._execute_ready(
                    runnable,
                    context,
                    budget,
                    cancellation=cancellation,
                    max_elapsed_ms=plan.max_elapsed_ms,
                )
                for envelope in batch_results:
                    completed[envelope.node_id] = envelope
                    del remaining[envelope.node_id]

        completed_at = _aware(self._clock())
        canonical = tuple(
            _to_canonical_result(
                completed[node.node_id],
                node=node,
                plan=plan,
                context=context,
                batch_idempotency_key=batch_key,
                execution_round=execution_round,
                superstep=superstep,
                batch_started_at=started_at,
                batch_completed_at=completed_at,
            )
            for node in plan.nodes
        )
        budget_snapshot = budget.snapshot()
        failure_summary = summarize_failures(canonical)
        content_summary = summarize_content(canonical)
        return ExecutionResultBatch(
            batch_id=f"batch-{canonical_sha256(batch_key)[:24]}",
            revision=1,
            idempotency_key=batch_key,
            request_ref=context.control.binding.request_ref,
            plan_ref=context.control.plan_ref,
            scope_grant_ref=context.control.binding.scope_grant_ref,
            runtime_ref=context.control.binding.runtime_ref,
            execution_round=execution_round,
            execution_mode=("initial" if execution_round == 1 else "bounded_delta"),
            superstep=superstep,
            status=derive_batch_status(canonical),
            results=canonical,
            dependency_summary=DependencySummary(
                total_nodes=len(canonical),
                terminal_nodes=len(canonical),
                dependency_blocked_nodes=sum(
                    item.error is not None
                    and item.error.code == "DEPENDENCY_UNAVAILABLE"
                    for item in canonical
                ),
                max_parallel_nodes=max_parallel_nodes,
            ),
            budget_usage=BudgetUsage(
                max_calls=plan.max_calls,
                used_calls=budget_snapshot.total_calls,
                max_elapsed_ms=plan.max_elapsed_ms,
                elapsed_ms=min(budget_snapshot.elapsed_ms, plan.max_elapsed_ms),
                exhausted=budget_snapshot.state != "active",
                reason_code=(
                    budget_snapshot.reason_code
                    if budget_snapshot.state != "active"
                    else None
                ),
            ),
            failure_summary=failure_summary,
            content_summary=content_summary,
            started_at=started_at,
            completed_at=max(started_at, completed_at),
        )

    async def _execute_ready(
        self,
        nodes: list[ExecutionNode],
        context: ToolExecutionContext,
        budget: ExecutionBudgetController,
        *,
        cancellation: ExecutionCancellation,
        max_elapsed_ms: int,
    ) -> list[ToolResultEnvelope]:
        results: dict[str, ToolResultEnvelope] = {}

        async def dispatch(node: ExecutionNode) -> None:
            results[node.node_id] = await self._invoke(
                node,
                context,
                budget,
                cancellation=cancellation,
                max_elapsed_ms=max_elapsed_ms,
            )

        async with anyio.create_task_group() as task_group:
            for node in nodes:
                task_group.start_soon(dispatch, node)
        return [results[node.node_id] for node in nodes]

    async def _invoke(
        self,
        node: ExecutionNode,
        context: ToolExecutionContext,
        budget: ExecutionBudgetController,
        *,
        cancellation: ExecutionCancellation,
        max_elapsed_ms: int,
    ) -> ToolResultEnvelope:
        started_ms = self._monotonic_ms()
        started_at = _aware(self._clock())
        if cancellation.is_cancelled:
            return _with_duration(
                _cancelled(
                    node,
                    context,
                    cancellation.reason_code or "EXECUTION_CANCELLED",
                ),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        tool = self._tools.get(node.tool_name)
        if tool is None:
            return _with_duration(
                _denied(node, context, "TOOL_NOT_REGISTERED"),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        try:
            # Cross-cutting authorization is enforced here even when a future
            # tool implementation forgets its own defense-in-depth check.
            context.assert_node_authorized(node, at=_aware(self._clock()))
        except ExecutionScopeViolation as exc:
            return _with_duration(
                _denied(node, context, exc.code),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        try:
            reservation = budget.reserve(node.tool_name)
        except BudgetExceededError as exc:
            return _with_duration(
                _denied(node, context, _budget_error_code(exc)),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        try:
            remaining_seconds = max(
                0.001,
                (max_elapsed_ms - budget.snapshot().elapsed_ms) / 1000,
            )
            with anyio.fail_after(remaining_seconds):
                envelope = await tool.execute(node, context)
            if cancellation.is_cancelled:
                reason_code = cancellation.reason_code or "EXECUTION_CANCELLED"
                budget.cancel(reason_code)
                return _with_duration(
                    _cancelled(node, context, reason_code),
                    started_ms,
                    self._monotonic_ms,
                    started_at,
                    self._clock,
                )
            budget.complete(reservation)
            return _with_duration(
                envelope,
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        except TimeoutError:
            budget.cancel("TOOL_TIMEOUT")
            return _with_duration(
                _failed(node, context, "TOOL_TIMEOUT", status="timeout"),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        except BudgetExceededError as exc:
            return _with_duration(
                _denied(node, context, _budget_error_code(exc)),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        except ExecutionScopeViolation as exc:
            return _with_duration(
                _denied(node, context, exc.code),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        except Exception:
            return _with_duration(
                _failed(node, context, "TOOL_EXECUTION_FAILED"),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )


def _to_canonical_result(
    legacy: ToolResultEnvelope,
    *,
    node: ExecutionNode,
    plan: ExecutionPlan,
    context: ToolExecutionContext,
    batch_idempotency_key: str,
    execution_round: int,
    superstep: int,
    batch_started_at: datetime,
    batch_completed_at: datetime,
) -> CanonicalToolResultEnvelope:
    capability_id = node.capability_id or _capability_for_tool(node.tool_name)
    payload = legacy.typed_payload if legacy.status == "ok" else None
    status = legacy.status
    error_code = legacy.error_code
    source_id = _source_id(node, plan, context)
    if status == "ok" and payload is None:
        status = "failed"
        error_code = "TYPED_PAYLOAD_REQUIRED"
    if status == "ok" and (not legacy.source_versions or source_id is None):
        status = "failed"
        payload = None
        error_code = "SOURCE_PROVENANCE_REQUIRED"

    payload_kind = _payload_kind(node.tool_name)
    descriptor = (
        describe_inline_payload(payload, item_count=_payload_count(payload))
        if payload is not None
        else PayloadDescriptor(
            payload_kind=payload_kind,
            storage_mode="none",
            data_classification="confidential",
            item_count=0,
            content_hash=canonical_sha256(None),
        )
    )
    provenance = (
        tuple(
            SourceProvenance(
                source_kind=_source_kind(node.tool_name),
                source_id=source_id,
                source_version=str(version),
                release_id=context.control.binding.runtime_ref.release_id,
                snapshot_id=(
                    str(version)
                    if node.tool_name in {"business_lookup", "descriptive_analytics"}
                    else None
                ),
                index_version=(
                    str(version) if node.tool_name == "knowledge_search" else None
                ),
                connector_id=f"legacy-{node.tool_name}-connector",
                connector_version="v1",
                data_profile_id=(
                    context.control.binding.runtime_ref.runtime_data_profile_id
                ),
                data_profile_version=(
                    context.control.binding.runtime_ref.runtime_data_profile_version
                ),
                retrieved_at=legacy.completed_at or batch_completed_at,
            )
            for version in legacy.source_versions.values()
        )
        if status in {"ok", "empty"} and source_id is not None
        else ()
    )
    freshness = (
        Freshness(status="known", data_as_of=legacy.data_as_of)
        if legacy.data_as_of is not None
        else Freshness(
            status=("unknown" if status in {"ok", "empty"} else "not_applicable"),
            reason_code=(
                "SOURCE_FRESHNESS_NOT_EXPOSED" if status in {"ok", "empty"} else None
            ),
        )
    )
    safe_error = (
        SafeToolError(
            code=_safe_code(error_code or f"TOOL_{status.upper()}"),
            message_key=f"execution.tool.{_safe_code(error_code or status).lower()}",
            retryable=status in {"failed", "timeout"},
        )
        if status not in {"ok", "empty"}
        else None
    )
    return CanonicalToolResultEnvelope(
        tool_call_id=legacy.tool_call_id,
        idempotency_key=(
            f"{batch_idempotency_key}:{node.node_id}:attempt-1"
        ),
        request_ref=context.control.binding.request_ref,
        plan_ref=context.control.plan_ref,
        scope_grant_ref=context.control.binding.scope_grant_ref,
        runtime_ref=context.control.binding.runtime_ref,
        node_ref=NodeRef(
            node_id=node.node_id,
            attempt=1,
            execution_round=execution_round,
            superstep=superstep,
        ),
        capability_ref=CapabilityRef(
            capability_id=capability_id,
            capability_version="v1",
            adapter_id=f"legacy-{node.tool_name}-adapter",
            adapter_version="v1",
        ),
        status=status,
        requirement_bindings=tuple(
            RequirementBinding(
                requirement_id=requirement_id,
                evidence_kind=plan.requirement_types.get(requirement_id, "unspecified"),
                subject_refs=tuple(node.entity_refs or context.entity_refs),
            )
            for requirement_id in node.requirement_ids
        ),
        policy_proof=PolicyProof(
            grant_id=context.control.binding.scope_grant_ref.grant_id,
            grant_version=context.control.binding.scope_grant_ref.grant_version,
            grant_hash=context.control.binding.scope_grant_ref.grant_hash,
            authorized_capability_id=capability_id,
            authorized_source_ids=context.control.binding.authorized_source_ids,
            authorized_entity_refs=context.control.binding.authorized_entity_ids,
            decision=(
                "filtered"
                if context.control.binding.row_policy_refs
                or context.control.binding.field_policy_refs
                else "allowed"
            ),
            row_policy_refs=context.control.binding.row_policy_refs,
            field_policy_refs=context.control.binding.field_policy_refs,
            redacted_field_count=None,
            removed_row_count=None,
            output_classification=descriptor.data_classification,
            policy_snapshot_version=(
                context.control.binding.runtime_ref.policy_snapshot_version
            ),
        ),
        provenance=provenance,
        entity_refs=tuple(legacy.entity_refs),
        knowledge_base_ids=(
            (context.knowledge_base_id,)
            if node.tool_name == "knowledge_search" and context.knowledge_base_id
            else node.knowledge_base_ids
        ),
        document_ids=node.document_ids,
        temporal_scope=TemporalScope(
            period_start=legacy.period_start,
            period_end=legacy.period_end,
        ),
        freshness=freshness,
        payload_descriptor=descriptor,
        payload=payload,
        limitation_codes=(
            ("POLICY_FILTER_COUNTS_UNAVAILABLE",)
            if context.control.binding.row_policy_refs
            or context.control.binding.field_policy_refs
            else ()
        ),
        error=safe_error,
        execution_metrics=ExecutionMetrics(
            started_at=legacy.started_at or batch_started_at,
            completed_at=legacy.completed_at or batch_completed_at,
            duration_ms=legacy.duration_ms,
            timed_out=status == "timeout",
            cancellation_observed=status == "cancelled",
        ),
    )


def _denied(
    node: ExecutionNode, context: ToolExecutionContext, error_code: str
) -> ToolResultEnvelope:
    return ToolResultEnvelope(
        agent_run_id=context.agent_run_id,
        context_packet_id=context.context_packet_id,
        node_id=node.node_id,
        tool_name=node.tool_name,
        status="denied",
        permission_scope=context.role,
        error_code=_safe_code(error_code),
    )


def _cancelled(
    node: ExecutionNode, context: ToolExecutionContext, error_code: str
) -> ToolResultEnvelope:
    return ToolResultEnvelope(
        agent_run_id=context.agent_run_id,
        context_packet_id=context.context_packet_id,
        node_id=node.node_id,
        tool_name=node.tool_name,
        status="cancelled",
        permission_scope=context.role,
        error_code=_safe_code(error_code),
    )


def _failed(
    node: ExecutionNode,
    context: ToolExecutionContext,
    error_code: str,
    *,
    status: str = "failed",
) -> ToolResultEnvelope:
    return ToolResultEnvelope(
        agent_run_id=context.agent_run_id,
        context_packet_id=context.context_packet_id,
        node_id=node.node_id,
        tool_name=node.tool_name,
        status=status,  # type: ignore[arg-type]
        permission_scope=context.role,
        error_code=_safe_code(error_code),
    )


def _with_duration(
    envelope: ToolResultEnvelope,
    started_ms: int,
    now_ms: Callable[[], int],
    started_at: datetime,
    clock: Callable[[], datetime],
) -> ToolResultEnvelope:
    completed_at = max(started_at, _aware(clock()))
    return envelope.model_copy(
        update={
            "duration_ms": max(0, now_ms() - started_ms),
            "started_at": started_at,
            "completed_at": completed_at,
        }
    )


def _source_id(
    node: ExecutionNode,
    plan: ExecutionPlan,
    context: ToolExecutionContext,
) -> str | None:
    if context.source_ids:
        return context.source_ids[0]
    if node.source_ids:
        return node.source_ids[0]
    if node.tool_name == "knowledge_search" and context.knowledge_base_id:
        return context.knowledge_base_id
    return plan.source_binding_id


def _source_kind(tool_name: str) -> str:
    return {
        "business_lookup": "governed_database",
        "descriptive_analytics": "analytics_snapshot",
        "knowledge_search": "vector_index",
        "report_generate": "governed_api",
    }[tool_name]


def _payload_kind(tool_name: str) -> str:
    return {
        "business_lookup": "business_records.v1",
        "descriptive_analytics": "aggregate_metrics.v1",
        "knowledge_search": "document_excerpts.v1",
        "report_generate": "aggregate_metrics.v1",
    }[tool_name]


def _payload_count(payload) -> int:
    if hasattr(payload, "records"):
        return len(payload.records)
    if hasattr(payload, "metrics"):
        return len(payload.metrics)
    if hasattr(payload, "excerpts"):
        return len(payload.excerpts)
    if hasattr(payload, "selected_turn_refs"):
        return len(payload.selected_turn_refs)
    return 0


def _capability_for_tool(tool_name: str) -> str:
    return "report_generation" if tool_name == "report_generate" else tool_name


def _budget_error_code(error: BudgetExceededError) -> str:
    return _safe_code(str(error))


def _safe_code(value: str) -> str:
    return "_".join(value.upper().replace(":", " ").split())


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("execution clock must return a timezone-aware datetime")
    return value


def _monotonic_ms() -> int:
    return int(monotonic() * 1000)
