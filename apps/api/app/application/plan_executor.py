"""Execute one scope-bound plan through the shared V1/V2 DAG scheduler."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from typing import Protocol, cast

import anyio
from pydantic import BaseModel, ConfigDict, ValidationError

from app.application.agent_tools import (
    AgentTool,
    AgentToolV2,
    ToolExecutionContext,
    ToolExecutionContextV2,
    ToolResultEnvelope,
)
from app.application.execution_control_context import ExecutionScopeViolation
from app.application.execution_progress import observe_node, observe_plan
from app.application.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
)
from app.domain.agent_run.budget import (
    BudgetExceededError,
    ExecutionBudgetController,
    ExecutionCancellation,
)
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import (
    BudgetUsage,
    AttachmentTargetedRetrievalPayloadV1,
    CapabilityRef,
    DependencySummary,
    DocumentExcerptsPayload,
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
from app.domain.agent_run.execution_result_v2 import (
    EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
    ExecutionResultBatchV2,
    PayloadDescriptorV2,
    ToolResultEnvelopeV2,
    derive_batch_status_v2,
    summarize_content_v2,
    summarize_failures_v2,
)
from app.domain.agent_run.planning import AgentExecutionBudget
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel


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
        tools_v2: Iterable[AgentToolV2] = (),
        clock: Callable[[], datetime] | None = None,
        monotonic_ms: Callable[[], int] | None = None,
    ) -> None:
        self._tools = {tool.tool_name: tool for tool in tools}
        self._tools_v2 = {tool.tool_name: tool for tool in tools_v2}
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
        cancellation = cancellation or ExecutionCancellation()
        mode = _V1ExecutionMode(tools=self._tools, context=context)
        outcome = await self._run_scheduler(
            plan,
            context,
            mode,
            cancellation=cancellation,
        )
        completed = {
            node_id: cast(ToolResultEnvelope, envelope)
            for node_id, envelope in outcome.completed.items()
        }

        completed_at = _aware(self._clock())
        canonical = tuple(
            _to_canonical_result(
                completed[node.node_id],
                node=node,
                plan=plan,
                context=context.for_node(node),
                batch_idempotency_key=batch_key,
                execution_round=execution_round,
                superstep=superstep,
                batch_started_at=started_at,
                batch_completed_at=completed_at,
            )
            for node in plan.nodes
        )
        budget_snapshot = outcome.budget.snapshot()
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
                    item.error is not None and item.error.code == "DEPENDENCY_UNAVAILABLE"
                    for item in canonical
                ),
                max_parallel_nodes=outcome.max_parallel_nodes,
            ),
            budget_usage=BudgetUsage(
                max_calls=plan.max_calls,
                used_calls=budget_snapshot.total_calls,
                max_elapsed_ms=plan.max_elapsed_ms,
                elapsed_ms=min(budget_snapshot.elapsed_ms, plan.max_elapsed_ms),
                exhausted=budget_snapshot.state != "active",
                reason_code=(
                    budget_snapshot.reason_code if budget_snapshot.state != "active" else None
                ),
            ),
            failure_summary=failure_summary,
            content_summary=content_summary,
            started_at=started_at,
            completed_at=max(started_at, completed_at),
        )

    async def execute_v2(
        self,
        plan: ExecutionPlan,
        context: ToolExecutionContextV2,
        node_inputs: Mapping[str, ContractModel],
        runtime_lineage_ref: RuntimeLineageRefV1,
        *,
        idempotency_key: str | None = None,
        execution_round: int = 1,
        superstep: int = 0,
        cancellation: ExecutionCancellation | None = None,
    ) -> ExecutionResultBatchV2:
        """Execute native V2 tools through the same scheduler used by V1."""

        if not isinstance(context, ToolExecutionContextV2):
            raise TypeError("execute_v2 requires ToolExecutionContextV2")
        if plan != context.control.plan:
            raise ValueError("execution plan does not match the scope-bound control context")
        if execution_round < 1 or superstep < 0:
            raise ValueError("execution round/superstep is out of range")
        runtime_lineage_ref = _require_runtime_lineage(context, runtime_lineage_ref)
        inputs = _require_node_inputs(
            plan,
            node_inputs,
            context=context,
            runtime_lineage_ref=runtime_lineage_ref,
        )
        batch_key = idempotency_key or (
            f"{context.agent_run_id}:{plan.execution_id}:round-{execution_round}:step-{superstep}"
        )
        started_at = _aware(self._clock())
        if started_at >= context.control.binding.scope_grant_ref.expires_at:
            raise ExecutionScopeViolation("SCOPE_GRANT_EXPIRED")
        cancellation = cancellation or ExecutionCancellation()
        mode = _V2ExecutionMode(
            tools=self._tools_v2,
            context=context,
            node_inputs=inputs,
            runtime_lineage_ref=runtime_lineage_ref,
            batch_idempotency_key=batch_key,
            execution_round=execution_round,
            superstep=superstep,
            clock=self._clock,
        )
        outcome = await self._run_scheduler(
            plan,
            context,
            mode,
            cancellation=cancellation,
        )
        completed_at = _aware(self._clock())
        results = tuple(
            cast(ToolResultEnvelopeV2, outcome.completed[node.node_id]) for node in plan.nodes
        )
        budget_snapshot = outcome.budget.snapshot()
        return ExecutionResultBatchV2(
            batch_id=(
                "batch-v2-"
                + canonical_sha256(
                    {
                        "schema_version": EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
                        "idempotency_key": batch_key,
                        "runtime_lineage_hash": runtime_lineage_ref.lineage_hash,
                        "node_input_hashes": {
                            node_id: canonical_sha256(value)
                            for node_id, value in sorted(inputs.items())
                        },
                    }
                )[:24]
            ),
            revision=1,
            idempotency_key=batch_key,
            request_ref=context.control.binding.request_ref,
            plan_ref=context.control.binding.plan_ref,
            scope_grant_ref=context.control.binding.scope_grant_ref,
            runtime_lineage_ref=runtime_lineage_ref,
            execution_round=execution_round,
            execution_mode=("initial" if execution_round == 1 else "bounded_delta"),
            superstep=superstep,
            status=derive_batch_status_v2(results),
            results=results,
            dependency_summary=DependencySummary(
                total_nodes=len(results),
                terminal_nodes=len(results),
                dependency_blocked_nodes=sum(
                    item.error is not None and item.error.code == "DEPENDENCY_UNAVAILABLE"
                    for item in results
                ),
                max_parallel_nodes=outcome.max_parallel_nodes,
            ),
            budget_usage=BudgetUsage(
                max_calls=plan.max_calls,
                used_calls=budget_snapshot.total_calls,
                max_elapsed_ms=plan.max_elapsed_ms,
                elapsed_ms=min(budget_snapshot.elapsed_ms, plan.max_elapsed_ms),
                exhausted=budget_snapshot.state != "active",
                reason_code=(
                    budget_snapshot.reason_code if budget_snapshot.state != "active" else None
                ),
            ),
            failure_summary=summarize_failures_v2(results),
            content_summary=summarize_content_v2(results),
            started_at=started_at,
            completed_at=max(started_at, completed_at),
        )

    async def _run_scheduler(
        self,
        plan: ExecutionPlan,
        context: "_SchedulerToolExecutionContext",
        mode: "_ExecutionMode",
        *,
        cancellation: ExecutionCancellation,
    ) -> "_ScheduleOutcome":
        """The one DAG ready/dependency/budget/timeout/cancellation loop."""

        budget = ExecutionBudgetController(
            AgentExecutionBudget(
                max_calls=plan.max_calls,
                max_elapsed_ms=plan.max_elapsed_ms,
            ),
            now_ms=self._monotonic_ms,
        )
        observe_plan(plan, context.control.binding.request_ref.request_id, context.agent_run_id)
        remaining = {node.node_id: node for node in plan.nodes}
        completed: dict[str, _ScheduledEnvelope] = {}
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
                    completed[node.node_id] = mode.cancelled(
                        node,
                        cancellation.reason_code or "EXECUTION_CANCELLED",
                    )
                    observe_node(node.node_id, "cancelled")
                    del remaining[node.node_id]
                continue
            runnable = [
                node
                for node in ready
                if all(
                    mode.status(completed[dependency]) in {"ok", "empty"}
                    for dependency in node.depends_on
                )
            ]
            for node in ready:
                if node not in runnable:
                    completed[node.node_id] = mode.denied(node, "DEPENDENCY_UNAVAILABLE")
                    observe_node(node.node_id, "blocked")
                    del remaining[node.node_id]
            if runnable:
                max_parallel_nodes = max(max_parallel_nodes, len(runnable))
                batch_results = await self._execute_ready(
                    runnable,
                    context,
                    mode,
                    budget,
                    cancellation=cancellation,
                    max_elapsed_ms=plan.max_elapsed_ms,
                )
                for envelope in batch_results:
                    node_id = mode.node_id(envelope)
                    completed[node_id] = envelope
                    del remaining[node_id]
        return _ScheduleOutcome(
            completed=completed,
            max_parallel_nodes=max_parallel_nodes,
            budget=budget,
        )

    async def _execute_ready(
        self,
        nodes: list[ExecutionNode],
        context: "_SchedulerToolExecutionContext",
        mode: "_ExecutionMode",
        budget: ExecutionBudgetController,
        *,
        cancellation: ExecutionCancellation,
        max_elapsed_ms: int,
    ) -> list["_ScheduledEnvelope"]:
        results: dict[str, _ScheduledEnvelope] = {}

        async def dispatch(node: ExecutionNode) -> None:
            results[node.node_id] = await self._invoke(
                node,
                context,
                mode,
                budget,
                cancellation=cancellation,
                max_elapsed_ms=max_elapsed_ms,
            )
            status = mode.status(results[node.node_id])
            observe_node(
                node.node_id,
                "completed"
                if status in {"ok", "empty"}
                else ("cancelled" if status == "cancelled" else "failed"),
            )

        async with anyio.create_task_group() as task_group:
            for node in nodes:
                task_group.start_soon(dispatch, node)
        return [results[node.node_id] for node in nodes]

    async def _invoke(
        self,
        node: ExecutionNode,
        context: "_SchedulerToolExecutionContext",
        mode: "_ExecutionMode",
        budget: ExecutionBudgetController,
        *,
        cancellation: ExecutionCancellation,
        max_elapsed_ms: int,
    ) -> "_ScheduledEnvelope":
        started_ms = self._monotonic_ms()
        started_at = _aware(self._clock())
        if cancellation.is_cancelled:
            return mode.with_duration(
                mode.cancelled(node, cancellation.reason_code or "EXECUTION_CANCELLED"),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        availability_error = mode.availability_error(node)
        if availability_error is not None:
            return mode.with_duration(
                mode.denied(node, availability_error),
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
            return mode.with_duration(
                mode.denied(node, exc.code),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        try:
            reservation = budget.reserve(node.tool_name)
        except BudgetExceededError as exc:
            return mode.with_duration(
                mode.denied(node, _budget_error_code(exc)),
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
            observe_node(node.node_id, "running")
            with anyio.fail_after(remaining_seconds):
                envelope = await mode.invoke(node, cancellation)
            if cancellation.is_cancelled:
                reason_code = cancellation.reason_code or "EXECUTION_CANCELLED"
                budget.cancel(reason_code)
                return mode.with_duration(
                    mode.cancelled(node, reason_code),
                    started_ms,
                    self._monotonic_ms,
                    started_at,
                    self._clock,
                )
            accepted = mode.validate_result(node, envelope)
            budget.complete(reservation)
            return mode.with_duration(
                accepted,
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        except TimeoutError:
            cancellation.cancel("TOOL_TIMEOUT")
            budget.cancel("TOOL_TIMEOUT")
            return mode.with_duration(
                mode.failed(node, "TOOL_TIMEOUT", status="timeout"),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        except BudgetExceededError as exc:
            return mode.with_duration(
                mode.denied(node, _budget_error_code(exc)),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        except ExecutionScopeViolation as exc:
            return mode.with_duration(
                mode.denied(node, exc.code),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        except _ToolResultValidationError:
            return mode.with_duration(
                mode.failed(node, "TOOL_RESULT_VALIDATION_FAILED"),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        except Exception as exc:
            if cancellation.is_cancelled:
                reason_code = cancellation.reason_code or "EXECUTION_CANCELLED"
                budget.cancel(reason_code)
                return mode.with_duration(
                    mode.cancelled(node, reason_code),
                    started_ms,
                    self._monotonic_ms,
                    started_at,
                    self._clock,
                )
            safe_code = getattr(exc, "code", "TOOL_EXECUTION_FAILED")
            if not isinstance(safe_code, str) or not safe_code.startswith("GOVERNED_"):
                safe_code = "TOOL_EXECUTION_FAILED"
            return mode.with_duration(
                mode.failed(node, safe_code),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )


_ScheduledEnvelope = ToolResultEnvelope | ToolResultEnvelopeV2


class _SchedulerToolExecutionContext(Protocol):
    entity_refs: tuple[str, ...]

    def assert_node_authorized(
        self,
        node: ExecutionNode,
        *,
        at: datetime | None = None,
    ) -> None: ...


@dataclass(frozen=True)
class _ScheduleOutcome:
    completed: dict[str, _ScheduledEnvelope]
    max_parallel_nodes: int
    budget: ExecutionBudgetController


class _ExecutionMode(Protocol):
    def availability_error(self, node: ExecutionNode) -> str | None: ...

    async def invoke(
        self,
        node: ExecutionNode,
        cancellation: ExecutionCancellation,
    ) -> _ScheduledEnvelope: ...

    def validate_result(
        self,
        node: ExecutionNode,
        envelope: _ScheduledEnvelope,
    ) -> _ScheduledEnvelope: ...

    def status(self, envelope: _ScheduledEnvelope) -> str: ...

    def node_id(self, envelope: _ScheduledEnvelope) -> str: ...

    def denied(self, node: ExecutionNode, error_code: str) -> _ScheduledEnvelope: ...

    def cancelled(self, node: ExecutionNode, error_code: str) -> _ScheduledEnvelope: ...

    def failed(
        self,
        node: ExecutionNode,
        error_code: str,
        *,
        status: str = "failed",
    ) -> _ScheduledEnvelope: ...

    def with_duration(
        self,
        envelope: _ScheduledEnvelope,
        started_ms: int,
        now_ms: Callable[[], int],
        started_at: datetime,
        clock: Callable[[], datetime],
    ) -> _ScheduledEnvelope: ...


@dataclass(frozen=True)
class _V1ExecutionMode:
    tools: dict[str, AgentTool]
    context: ToolExecutionContext

    def availability_error(self, node: ExecutionNode) -> str | None:
        return None if node.tool_name in self.tools else "TOOL_NOT_REGISTERED"

    async def invoke(
        self,
        node: ExecutionNode,
        cancellation: ExecutionCancellation,
    ) -> ToolResultEnvelope:
        del cancellation
        return await self.tools[node.tool_name].execute(node, self.context.for_node(node))

    def validate_result(
        self,
        node: ExecutionNode,
        envelope: _ScheduledEnvelope,
    ) -> ToolResultEnvelope:
        del node
        if not isinstance(envelope, ToolResultEnvelope):
            raise _ToolResultValidationError
        return envelope

    def status(self, envelope: _ScheduledEnvelope) -> str:
        return cast(ToolResultEnvelope, envelope).status

    def node_id(self, envelope: _ScheduledEnvelope) -> str:
        return cast(ToolResultEnvelope, envelope).node_id

    def denied(self, node: ExecutionNode, error_code: str) -> ToolResultEnvelope:
        return _denied(node, self.context, error_code)

    def cancelled(self, node: ExecutionNode, error_code: str) -> ToolResultEnvelope:
        return _cancelled(node, self.context, error_code)

    def failed(
        self,
        node: ExecutionNode,
        error_code: str,
        *,
        status: str = "failed",
    ) -> ToolResultEnvelope:
        return _failed(node, self.context, error_code, status=status)

    def with_duration(
        self,
        envelope: _ScheduledEnvelope,
        started_ms: int,
        now_ms: Callable[[], int],
        started_at: datetime,
        clock: Callable[[], datetime],
    ) -> ToolResultEnvelope:
        return _with_duration(
            cast(ToolResultEnvelope, envelope),
            started_ms,
            now_ms,
            started_at,
            clock,
        )


@dataclass(frozen=True)
class _V2ExecutionMode:
    tools: dict[str, AgentToolV2]
    context: ToolExecutionContextV2
    node_inputs: dict[str, ContractModel]
    runtime_lineage_ref: RuntimeLineageRefV1
    batch_idempotency_key: str
    execution_round: int
    superstep: int
    clock: Callable[[], datetime]

    def availability_error(self, node: ExecutionNode) -> str | None:
        tool = self.tools.get(node.tool_name)
        if tool is None:
            return "TOOL_NOT_REGISTERED"
        if tool.capability_ref.capability_id != (
            node.capability_id or _capability_for_tool(node.tool_name)
        ):
            return "TOOL_CAPABILITY_MISMATCH"
        typed_input = self.node_inputs[node.node_id]
        if (
            isinstance(typed_input, GovernedAnalyticsExecutionInputV2)
            and typed_input.report_window is not None
            and getattr(tool, "supports_timezone_aware_datetime_parameters", None) is False
        ):
            return "PRECISE_DATETIME_UNAVAILABLE"
        return None

    async def invoke(
        self,
        node: ExecutionNode,
        cancellation: ExecutionCancellation,
    ) -> ToolResultEnvelopeV2:
        return await self.tools[node.tool_name].execute_v2(
            node,
            self.context,
            self.node_inputs[node.node_id],
            self.runtime_lineage_ref,
            cancellation,
            idempotency_key=self.batch_idempotency_key,
            execution_round=self.execution_round,
            superstep=self.superstep,
        )

    def validate_result(
        self,
        node: ExecutionNode,
        envelope: _ScheduledEnvelope,
    ) -> ToolResultEnvelopeV2:
        if not isinstance(envelope, ToolResultEnvelopeV2):
            raise _ToolResultValidationError
        try:
            accepted = ToolResultEnvelopeV2.model_validate(envelope.model_dump())
        except ValidationError as exc:
            raise _ToolResultValidationError from exc
        binding = self.context.control.binding
        expected_node_ref = NodeRef(
            node_id=node.node_id,
            attempt=1,
            execution_round=self.execution_round,
            superstep=self.superstep,
        )
        expected_idempotency_key = f"{self.batch_idempotency_key}:{node.node_id}:attempt-1"
        typed_input = self.node_inputs[node.node_id]
        expected_subject_refs = (
            typed_input.analysis_directive.subject_refs
            if isinstance(typed_input, GovernedAnalyticsExecutionInputV2)
            else None
        )
        expected_requirements = _expected_requirement_bindings(
            node,
            self.context.control.plan,
            self.context,
            subject_refs=expected_subject_refs,
        )
        proof = accepted.policy_proof
        scope_ref = binding.scope_grant_ref
        row_policy_ids = tuple(item.artifact_id for item in binding.row_policy_refs)
        field_policy_ids = tuple(item.artifact_id for item in binding.field_policy_refs)
        exact = (
            accepted.request_ref == binding.request_ref
            and accepted.plan_ref == self.context.control.binding.plan_ref
            and accepted.scope_grant_ref == scope_ref
            and accepted.runtime_lineage_ref == self.runtime_lineage_ref
            and accepted.node_ref == expected_node_ref
            and accepted.capability_ref == self.tools[node.tool_name].capability_ref
            and accepted.requirement_bindings == expected_requirements
            and accepted.idempotency_key == expected_idempotency_key
            and proof.grant_id == scope_ref.grant_id
            and proof.grant_version == scope_ref.grant_version
            and proof.grant_hash == scope_ref.grant_hash
            and proof.authorized_source_ids == binding.authorized_source_ids
            and proof.authorized_entity_refs == binding.authorized_entity_ids
            and proof.decision
            == ("filtered" if binding.row_policy_refs or binding.field_policy_refs else "allowed")
            and proof.row_policy_refs == row_policy_ids
            and proof.field_policy_refs == field_policy_ids
            and proof.policy_snapshot_version == self.runtime_lineage_ref.policy_snapshot_version
        )
        if not exact:
            raise _ToolResultValidationError
        return accepted

    def status(self, envelope: _ScheduledEnvelope) -> str:
        return cast(ToolResultEnvelopeV2, envelope).status

    def node_id(self, envelope: _ScheduledEnvelope) -> str:
        return cast(ToolResultEnvelopeV2, envelope).node_ref.node_id

    def denied(self, node: ExecutionNode, error_code: str) -> ToolResultEnvelopeV2:
        return self._terminal(node, error_code, status="denied")

    def cancelled(self, node: ExecutionNode, error_code: str) -> ToolResultEnvelopeV2:
        return self._terminal(node, error_code, status="cancelled")

    def failed(
        self,
        node: ExecutionNode,
        error_code: str,
        *,
        status: str = "failed",
    ) -> ToolResultEnvelopeV2:
        return self._terminal(node, error_code, status=status)

    def with_duration(
        self,
        envelope: _ScheduledEnvelope,
        started_ms: int,
        now_ms: Callable[[], int],
        started_at: datetime,
        clock: Callable[[], datetime],
    ) -> ToolResultEnvelopeV2:
        accepted = cast(ToolResultEnvelopeV2, envelope)
        completed_at = max(started_at, _aware(clock()))
        metrics = accepted.execution_metrics.model_copy(
            update={
                "started_at": started_at,
                "completed_at": completed_at,
                "duration_ms": max(0, now_ms() - started_ms),
                "timed_out": accepted.status == "timeout",
                "cancellation_observed": accepted.status == "cancelled",
            }
        )
        return ToolResultEnvelopeV2.model_validate(
            accepted.model_copy(update={"execution_metrics": metrics}).model_dump()
        )

    def _terminal(
        self,
        node: ExecutionNode,
        error_code: str,
        *,
        status: str,
    ) -> ToolResultEnvelopeV2:
        tool = self.tools.get(node.tool_name)
        expected_capability_id = node.capability_id or _capability_for_tool(node.tool_name)
        capability_ref = (
            tool.capability_ref
            if tool is not None and tool.capability_ref.capability_id == expected_capability_id
            else CapabilityRef(
                capability_id=expected_capability_id,
                capability_version="unregistered",
                adapter_id="plan-executor",
                adapter_version="v2",
            )
        )
        binding = self.context.control.binding
        scope_ref = binding.scope_grant_ref
        filtered = bool(binding.row_policy_refs or binding.field_policy_refs)
        now = _aware(self.clock())
        safe_code = _safe_code(error_code)
        return ToolResultEnvelopeV2(
            tool_call_id=(
                "call-v2-"
                + canonical_sha256(
                    {
                        "idempotency_key": self.batch_idempotency_key,
                        "node_id": node.node_id,
                        "status": status,
                        "error_code": safe_code,
                    }
                )[:24]
            ),
            idempotency_key=(f"{self.batch_idempotency_key}:{node.node_id}:attempt-1"),
            request_ref=binding.request_ref,
            plan_ref=self.context.control.binding.plan_ref,
            scope_grant_ref=scope_ref,
            runtime_lineage_ref=self.runtime_lineage_ref,
            node_ref=NodeRef(
                node_id=node.node_id,
                attempt=1,
                execution_round=self.execution_round,
                superstep=self.superstep,
            ),
            capability_ref=capability_ref,
            status=status,
            requirement_bindings=_expected_requirement_bindings(
                node,
                self.context.control.plan,
                self.context,
            ),
            policy_proof=PolicyProof(
                grant_id=scope_ref.grant_id,
                grant_version=scope_ref.grant_version,
                grant_hash=scope_ref.grant_hash,
                authorized_capability_id=capability_ref.capability_id,
                authorized_source_ids=binding.authorized_source_ids,
                authorized_entity_refs=binding.authorized_entity_ids,
                decision="filtered" if filtered else "allowed",
                row_policy_refs=tuple(item.artifact_id for item in binding.row_policy_refs),
                field_policy_refs=tuple(item.artifact_id for item in binding.field_policy_refs),
                output_classification="confidential",
                policy_snapshot_version=self.runtime_lineage_ref.policy_snapshot_version,
            ),
            freshness=Freshness(status="not_applicable"),
            payload_descriptor=PayloadDescriptorV2(
                payload_kind=_payload_kind_v2(node.tool_name),
                storage_mode="none",
                data_classification="confidential",
                item_count=0,
                content_hash=canonical_sha256(None),
            ),
            limitation_codes=("POLICY_FILTER_COUNTS_UNAVAILABLE",) if filtered else (),
            execution_metrics=ExecutionMetrics(
                started_at=now,
                completed_at=now,
                duration_ms=0,
                timed_out=status == "timeout",
                cancellation_observed=status == "cancelled",
            ),
            error=SafeToolError(
                code=safe_code,
                message_key=f"execution.tool.{safe_code.lower()}",
                retryable=status in {"failed", "timeout"},
            ),
        )


class _ToolResultValidationError(ValueError):
    pass


def _require_node_inputs(
    plan: ExecutionPlan,
    node_inputs: Mapping[str, ContractModel],
    *,
    context: ToolExecutionContextV2,
    runtime_lineage_ref: RuntimeLineageRefV1,
) -> dict[str, ContractModel]:
    expected = {node.node_id for node in plan.nodes}
    if set(node_inputs) != expected:
        raise ValueError("node input keys must exactly match the execution plan nodes")
    if tuple(node_inputs) != tuple(node.node_id for node in plan.nodes):
        raise ValueError("node inputs must preserve the execution plan order")
    accepted: dict[str, ContractModel] = {}
    report_input_ids: set[str] = set()
    report_input_hashes: set[str] = set()
    report_plan_refs: set[VersionedArtifactRefV1] = set()
    nodes_by_id = {node.node_id: node for node in plan.nodes}
    for node_id, value in node_inputs.items():
        if not isinstance(value, ContractModel):
            raise ValueError(f"node input {node_id!r} must be a frozen ContractModel")
        if type(value).model_config.get("frozen") is not True:
            raise ValueError(f"node input {node_id!r} must be a frozen ContractModel")
        try:
            accepted[node_id] = type(value).model_validate(value.model_dump())
        except ValidationError as exc:
            raise ValueError(f"node input {node_id!r} failed contract validation") from exc
        resolved = accepted[node_id]
        if isinstance(resolved, GovernedAnalyticsExecutionInputV2) and (
            resolved.report_window is not None
        ):
            from app.application.lf_runtime_closure import (
                require_lf_execution_policy_scope,
            )

            require_lf_execution_policy_scope(
                query_id=resolved.query_spec.query_id,
                source_id=resolved.data_profile.source_system,
                row_policy_refs=resolved.row_policy_refs,
                field_policy_refs=resolved.field_policy_refs,
                metric_ids=tuple(item.metric_id for item in resolved.query_spec.metric_refs),
                dimension_ids=tuple(
                    item.dimension_id for item in resolved.query_spec.dimension_refs
                ),
            )
            node = nodes_by_id[node_id]
            window = resolved.report_window
            expected_metadata = {
                "execution_input_id": resolved.execution_input_id,
                "execution_input_hash": resolved.content_hash,
                "report_request_plan_id": window.report_request_plan_ref.artifact_id,
                "report_request_plan_hash": window.report_request_plan_ref.artifact_hash,
                "report_window_role": window.window_role,
                "report_period_type": window.period_type,
                "report_point_index": str(window.point_index),
                "report_point_count": str(window.point_count),
                "period_start_at": window.start_at.isoformat(),
                "period_end_at_exclusive": window.end_at_exclusive.isoformat(),
            }
            binding = context.control.binding
            request_ref = binding.request_ref
            if (
                node.inputs != expected_metadata
                or resolved.scope_grant.to_execution_ref() != binding.scope_grant_ref
                or resolved.runtime_lineage != runtime_lineage_ref
                or resolved.data_profile.to_ref() not in binding.data_profile_refs
                or resolved.query_spec.data_profile_refs != binding.data_profile_refs
                or resolved.source_binding.to_ref() not in binding.source_binding_refs
                or resolved.query_spec.source_binding_refs != binding.source_binding_refs
                or resolved.query_spec.capability_id not in binding.authorized_capability_ids
                or resolved.row_policy_refs != binding.row_policy_refs
                or resolved.query_spec.row_policy_refs != binding.row_policy_refs
                or resolved.field_policy_refs != binding.field_policy_refs
                or resolved.query_spec.field_policy_refs != binding.field_policy_refs
                or resolved.query_envelope_ref.artifact_id != request_ref.request_id
                or resolved.query_envelope_ref.artifact_hash != request_ref.query_envelope_hash
                or resolved.route_plan_ref.artifact_id != binding.plan_ref.route_plan_id
                or resolved.route_plan_ref.revision != binding.plan_ref.route_plan_revision
                or resolved.route_plan_ref.artifact_hash != binding.plan_ref.route_plan_hash
            ):
                raise ValueError(f"node input {node_id!r} report period or scope mismatch")
            if (
                resolved.execution_input_id in report_input_ids
                or resolved.content_hash in report_input_hashes
            ):
                raise ValueError("report node inputs must be unique")
            report_input_ids.add(resolved.execution_input_id)
            report_input_hashes.add(resolved.content_hash)
            report_plan_refs.add(window.report_request_plan_ref)
    if len(report_plan_refs) > 1:
        raise ValueError("report node inputs must bind one ReportRequestPlan")
    return accepted


def _require_runtime_lineage(
    context: ToolExecutionContextV2,
    runtime_lineage_ref: RuntimeLineageRefV1,
) -> RuntimeLineageRefV1:
    try:
        accepted = RuntimeLineageRefV1.model_validate(runtime_lineage_ref.model_dump())
    except ValidationError as exc:
        raise ValueError("runtime lineage failed contract validation") from exc
    if accepted != context.control.binding.runtime_ref:
        raise ValueError("runtime lineage does not exactly match the scope-bound context")
    return accepted


def _expected_requirement_bindings(
    node: ExecutionNode,
    plan: ExecutionPlan,
    context: _SchedulerToolExecutionContext,
    *,
    subject_refs: tuple[str, ...] | None = None,
) -> tuple[RequirementBinding, ...]:
    return tuple(
        RequirementBinding(
            requirement_id=requirement_id,
            evidence_kind=plan.requirement_types.get(requirement_id, "unspecified"),
            subject_refs=(
                subject_refs
                if subject_refs is not None
                else _requirement_subject_refs(node, context)
            ),
        )
        for requirement_id in node.requirement_ids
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
    document_lineages = _document_lineages(payload)
    result_document_ids = tuple(sorted({item.document_id for item in document_lineages})) or tuple(
        node.document_ids
    )
    if (
        result_document_ids
        and context.control.binding.document_ids
        and not set(result_document_ids) <= set(context.control.binding.document_ids)
    ):
        status = "failed"
        payload = None
        document_lineages = ()
        result_document_ids = ()
        error_code = "DOCUMENT_SCOPE_MISMATCH"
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
                source_kind="vector_index",
                source_id=(source_id if context.knowledge_scope is not None else lineage.kb_id),
                source_version=f"kb-release:{lineage.kb_release_id}",
                release_id=context.control.binding.runtime_ref.release_id,
                snapshot_id=lineage.content_version_id,
                index_version=(
                    lineage.document_index_version_id
                    if lineage.source_kind == "chunk"
                    else lineage.table_fact_index_version_id
                ),
                document_id=lineage.document_id,
                connector_id=f"legacy-{node.tool_name}-connector",
                connector_version="v1",
                data_profile_id=context.control.binding.runtime_ref.runtime_data_profile_id,
                data_profile_version=(
                    context.control.binding.runtime_ref.runtime_data_profile_version
                ),
                retrieved_at=legacy.completed_at or batch_completed_at,
            )
            for lineage in document_lineages
        )
        if status in {"ok", "empty"} and document_lineages
        else tuple(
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
                index_version=(str(version) if node.tool_name == "knowledge_search" else None),
                connector_id=f"legacy-{node.tool_name}-connector",
                connector_version="v1",
                data_profile_id=(context.control.binding.runtime_ref.runtime_data_profile_id),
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
    # Several chunks from one document share a source-level provenance row;
    # excerpt-level lineage remains intact in the payload.
    if document_lineages:
        provenance = tuple({item.provenance_hash: item for item in provenance}.values())
    if (
        status in {"ok", "empty"}
        and node.tool_name == "attachment_targeted_retrieval"
        and isinstance(payload, AttachmentTargetedRetrievalPayloadV1)
        and source_id is not None
    ):
        provenance = _targeted_attachment_provenance(
            payload=payload,
            source_id=source_id,
            context=context,
            legacy=legacy,
            retrieved_at=batch_completed_at,
        )
    freshness = (
        Freshness(status="known", data_as_of=legacy.data_as_of)
        if legacy.data_as_of is not None
        else Freshness(
            status="not_applicable",
            reason_code="ATTACHMENT_CONTENT_FRESHNESS_NOT_APPLICABLE",
        )
        if status in {"ok", "empty"}
        and node.tool_name
        in {
            "attachment_full_text_analysis",
            "attachment_targeted_retrieval",
        }
        else Freshness(
            status=("unknown" if status in {"ok", "empty"} else "not_applicable"),
            reason_code=("SOURCE_FRESHNESS_NOT_EXPOSED" if status in {"ok", "empty"} else None),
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
        idempotency_key=(f"{batch_idempotency_key}:{node.node_id}:attempt-1"),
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
                subject_refs=_requirement_subject_refs(node, context),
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
            policy_snapshot_version=(context.control.binding.runtime_ref.policy_snapshot_version),
        ),
        provenance=provenance,
        entity_refs=tuple(legacy.entity_refs),
        knowledge_base_ids=(
            (context.knowledge_base_id,)
            if node.tool_name == "knowledge_search" and context.knowledge_base_id
            else node.knowledge_base_ids
        ),
        document_ids=result_document_ids,
        temporal_scope=TemporalScope(
            period_start=legacy.period_start,
            period_end=legacy.period_end,
        ),
        freshness=freshness,
        payload_descriptor=descriptor,
        payload=payload,
        limitation_codes=(
            ("POLICY_FILTER_COUNTS_UNAVAILABLE",)
            if context.control.binding.row_policy_refs or context.control.binding.field_policy_refs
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
        "attachment_full_text_analysis": "temporary_attachment",
        "attachment_targeted_retrieval": "temporary_attachment",
        "report_generate": "governed_api",
    }[tool_name]


def _payload_kind(tool_name: str) -> str:
    return {
        "business_lookup": "business_records.v1",
        "descriptive_analytics": "aggregate_metrics.v1",
        "knowledge_search": "document_excerpts.v1",
        "attachment_full_text_analysis": "attachment_chunk_facts.v1",
        "attachment_targeted_retrieval": "attachment_targeted_retrieval.v1",
        "report_generate": "aggregate_metrics.v1",
    }[tool_name]


def _payload_kind_v2(tool_name: str) -> str:
    return {
        "business_lookup": "business_records.v1",
        "descriptive_analytics": "analytics_data_view.v1",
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


def _requirement_subject_refs(
    node: ExecutionNode,
    context: ToolExecutionContext | ToolExecutionContextV2,
) -> tuple[str, ...]:
    if node.tool_name in {"attachment_full_text_analysis", "attachment_targeted_retrieval"}:
        return tuple(node.attachment_refs or context.attachment_refs)
    return tuple(node.entity_refs or context.entity_refs)


def _targeted_attachment_provenance(
    *,
    payload: AttachmentTargetedRetrievalPayloadV1,
    source_id: str,
    context: ToolExecutionContext,
    legacy: ToolResultEnvelope,
    retrieved_at: datetime,
) -> tuple[SourceProvenance, ...]:
    """Preserve targeted retrieval universe and every selected-index identity."""

    common = {
        "source_kind": "temporary_attachment",
        "source_id": source_id,
        "release_id": context.control.binding.runtime_ref.release_id,
        "connector_id": "legacy-attachment_targeted_retrieval-connector",
        "connector_version": "v1",
        "data_profile_id": context.control.binding.runtime_ref.runtime_data_profile_id,
        "data_profile_version": context.control.binding.runtime_ref.runtime_data_profile_version,
        "retrieved_at": legacy.completed_at or retrieved_at,
    }
    versions = (
        payload.manifest_set_hash,
        payload.retrieval_universe_hash,
        payload.retrieval_policy_version,
    )
    indexes = tuple(sorted({item.index_content_hash for item in payload.excerpts}))
    return tuple(
        SourceProvenance(source_version=version, index_version=None, **common)
        for version in versions
    ) + tuple(
        SourceProvenance(
            source_version=payload.retrieval_universe_hash,
            index_version=index_version,
            **common,
        )
        for index_version in indexes
    )


def _document_lineages(payload: object) -> tuple[KnowledgeBaseEvidenceLineageV1, ...]:
    if not isinstance(payload, DocumentExcerptsPayload):
        return ()
    unique = {}
    for excerpt in payload.excerpts:
        lineage = excerpt.knowledge_base_lineage
        if lineage is None:
            continue
        key = (
            lineage.kb_id,
            lineage.document_id,
            lineage.source_kind,
            lineage.chunk_id,
            lineage.table_fact_id,
        )
        unique.setdefault(key, lineage)
    return tuple(unique[key] for key in sorted(unique))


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
