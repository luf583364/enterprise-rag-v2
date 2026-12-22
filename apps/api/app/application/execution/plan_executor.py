"""Execute scope-bound plans through one shared DAG scheduler."""

from __future__ import annotations

import logging

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Literal, Protocol, cast

import anyio
from pydantic import ValidationError

from app.application.execution.agent_tools import (
    AgentTool,
    AgentToolV2,
    ToolExecutionContext,
    ToolExecutionContextV2,
    ToolResultEnvelope,
)
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.execution.goal_execution_control import GoalExecutionControl
from app.domain.agent_run.knowledge_supplement import (
    GoalKnowledgeSupplementBatchV1,
    KnowledgeSupplementRequestV1,
)
from app.application.conversation.goal_continuation_service import restore_completed_goals
from app.application.execution.multi_goal_execution_context import (
    BoundGoalDependency,
    GoalAgentTool,
    GoalResultReadmissionTool,
    GoalToolExecutionContext,
)
from app.application.execution.execution_progress import observe_node, observe_plan
from app.application.execution.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
)
from app.domain.agent_run.budget import (
    BudgetExceededError,
    BudgetReservation,
    ExecutionBudgetController,
    ExecutionCancellation,
)
from app.domain.agent_run.execution_loop import ExecutionLoopBudgetPortV1
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.analytics.data_profile import LfPeriodCoverageV1
from app.domain.agent_run.goal_execution_result import (
    GoalExecutionBatchV1,
    GoalResultRefV1,
    GoalToolResponseV1,
    GoalToolResultV1,
)
from app.domain.agent_run.goal_selection import (
    GoalSelectionRequestV1,
    GoalExecutionSelectionBatchV1,
)
from app.domain.agent_run.goal_continuation import (
    GoalContinuationCheckpointV1,
    GoalContinuationCheckpointV2,
    GoalExecutionBatchV2,
)
from app.domain.agent_run.execution_result import (
    BudgetUsage,
    AttachmentTargetedRetrievalPayloadV1,
    CapabilityRef,
    DependencySummary,
    DocumentExcerptsPayload,
    DocumentCatalogPayloadV1,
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
from app.domain.skill_runtime.knowledge_retrieval_contract import KNOWLEDGE_MULTI_KB_RETRIEVAL_V1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.skill_runtime.external_news import NEWS_FAILURE_CODES
from app.domain.observability.sink import observe_stage, observe_result
from app.domain.observability.operation_result_projection import goal_execution
from app.domain.retrieval.errors import RetrievalOperationalError


logger = logging.getLogger(__name__)


_SAFE_DIAGNOSTIC_CODES = frozenset(
    {
        "MODEL_CONFIG_INVALID",
        "MODEL_INPUT_INVALID",
        "MODEL_INPUT_TOO_LARGE",
        "MODEL_PROVIDER_REJECTED",
        "MODEL_PROVIDER_TIMEOUT",
        "MODEL_REQUEST_TOO_LARGE",
        "MODEL_RESPONSE_TOO_LARGE",
        "MODEL_SECRET_UNAVAILABLE",
        "RETRIEVAL_BACKEND_UNAVAILABLE",
        "RETRIEVAL_READ_FAILURE",
        "RETRIEVAL_TIMEOUT",
    }
)


def _safe_exception_code(exc: BaseException) -> str:
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code in _SAFE_DIAGNOSTIC_CODES:
        return code
    if len(exc.args) == 1 and isinstance(exc.args[0], str):
        candidate = exc.args[0]
        if candidate in _SAFE_DIAGNOSTIC_CODES:
            return candidate
    return "unavailable"


def _safe_exception_chain(exc: Exception) -> str:
    values = []
    current: BaseException | None = exc
    visited: set[int] = set()
    while current is not None and id(current) not in visited and len(values) < 5:
        visited.add(id(current))
        values.append(f"{type(current).__name__}:{_safe_exception_code(current)}")
        current = current.__cause__ or current.__context__
    return ">".join(values)


def _safe_exception_origin(exc: Exception) -> tuple[str, str, int]:
    """Return code location without serializing exception text or request data."""

    selected = (type(exc).__module__, "unknown", 0)
    traceback = exc.__traceback__
    while traceback is not None:
        frame = traceback.tb_frame
        module = str(frame.f_globals.get("__name__") or "unknown")
        candidate = (module, frame.f_code.co_name, traceback.tb_lineno)
        if module.startswith("app."):
            selected = candidate
        traceback = traceback.tb_next
    return selected


class PlanExecutor:
    """DAG scheduler with explicit dependency, budget and cancellation gates."""

    def __init__(
        self,
        tools: Iterable[AgentTool],
        *,
        tools_v2: Iterable[AgentToolV2] = (),
        goal_tools: Iterable[GoalAgentTool] = (),
        goal_execution_enabled: bool = False,
        goal_feedback_enabled: bool = False,
        goal_adaptive_recovery_enabled: bool = False,
        goal_result_binding_enabled: bool = False,
        goal_selection_enabled: bool = False,
        clock: Callable[[], datetime] | None = None,
        monotonic_ms: Callable[[], int] | None = None,
        budget_type: type[AgentExecutionBudget] = AgentExecutionBudget,
    ) -> None:
        self._tools = {tool.tool_name: tool for tool in tools}
        self._tools_v2 = {tool.tool_name: tool for tool in tools_v2}
        published = tuple(goal_tools)
        if len({tool.tool_name for tool in published}) != len(published) or (
            len({tool.capability_id for tool in published}) != len(published)
        ):
            raise ValueError("PUBLISHED_GOAL_TOOL_DUPLICATE")
        self._goal_tools = {tool.tool_name: tool for tool in published}
        self._goal_execution_enabled = goal_execution_enabled
        self._goal_feedback_enabled = goal_feedback_enabled
        self._goal_adaptive_recovery_enabled = goal_adaptive_recovery_enabled
        self._goal_result_binding_enabled = goal_result_binding_enabled
        self._goal_selection_enabled = goal_selection_enabled
        self._clock = clock or (lambda: datetime.now(UTC))
        self._monotonic_ms = monotonic_ms or _monotonic_ms
        self._budget_type = budget_type

    @property
    def published_goal_tools(self) -> tuple[GoalAgentTool, ...]:
        return tuple(self._goal_tools.values())

    def goal_selection_budget(self, compilation, *, max_calls=None, max_elapsed_ms=None):
        if not self._goal_selection_enabled:
            raise ExecutionScopeViolation("GOAL_SELECTION_DISABLED")
        plan = compilation.plan
        if plan is None:
            raise ExecutionScopeViolation("GOAL_SELECTION_PLAN_UNAVAILABLE")
        return ExecutionBudgetController(
            self._budget_type(
                max_calls=plan.max_calls if max_calls is None else max_calls,
                max_elapsed_ms=plan.max_elapsed_ms if max_elapsed_ms is None else max_elapsed_ms,
            ),
            now_ms=self._monotonic_ms,
        )

    @property
    def goal_feedback_enabled(self) -> bool:
        return self._goal_feedback_enabled

    @property
    def goal_result_binding_enabled(self) -> bool:
        return self._goal_result_binding_enabled

    def require_goal_execution_enabled(self) -> None:
        if not self._goal_execution_enabled:
            raise ExecutionScopeViolation("MULTI_GOAL_EXECUTION_DISABLED")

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
        loop_budget: ExecutionLoopBudgetPortV1 | None = None,
        node_contexts: Mapping[str, ToolExecutionContextV2] | None = None,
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
        contexts = _require_node_contexts(
            plan,
            node_contexts,
            context=context,
            node_inputs=inputs,
            runtime_lineage_ref=runtime_lineage_ref,
            at=_aware(self._clock()),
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
            node_contexts=contexts,
        )
        outcome = await self._run_scheduler(
            plan,
            context,
            mode,
            cancellation=cancellation,
            loop_budget=loop_budget,
        )
        completed_at = _aware(self._clock())
        results = tuple(
            cast(ToolResultEnvelopeV2, outcome.completed[node.node_id]) for node in plan.nodes
        )
        budget_snapshot = outcome.budget.snapshot()
        dispatch = outcome.dispatch_usage
        reason_code = (
            budget_snapshot.reason_code
            if budget_snapshot.state != "active"
            else (dispatch.reason_code if dispatch is not None else None)
        )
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
                used_calls=(
                    len(dispatch.reservations)
                    if dispatch is not None
                    else budget_snapshot.total_calls
                ),
                max_elapsed_ms=plan.max_elapsed_ms,
                elapsed_ms=min(
                    max(0, self._monotonic_ms() - dispatch.started_at_ms)
                    if dispatch is not None
                    else budget_snapshot.elapsed_ms,
                    plan.max_elapsed_ms,
                ),
                exhausted=reason_code is not None,
                reason_code=reason_code,
            ),
            failure_summary=summarize_failures_v2(results),
            content_summary=summarize_content_v2(results),
            started_at=started_at,
            completed_at=max(started_at, completed_at),
        )

    @observe_result("execution.goal_batch", goal_execution)
    async def execute_goals(
        self,
        context: GoalToolExecutionContext,
        *,
        cancellation: ExecutionCancellation | None = None,
        continuation: GoalContinuationCheckpointV1 | GoalContinuationCheckpointV2 | None = None,
        original_request_id: str = "",
        conversation_session_id: str = "",
        current_source_versions: Mapping[str, Mapping[str, str]] | None = None,
        bound_tools: tuple[GoalAgentTool, ...] | None = None,
        selection: GoalSelectionRequestV1 | None = None,
        dependency_results: tuple[GoalToolResultV1, ...] = (),
        selection_budget: ExecutionBudgetController | None = None,
        goal_control: GoalExecutionControl | None = None,
        supplement: KnowledgeSupplementRequestV1 | None = None,
    ) -> (
        GoalExecutionBatchV1
        | GoalExecutionBatchV2
        | GoalExecutionSelectionBatchV1
        | GoalKnowledgeSupplementBatchV1
        | None
    ):
        """Run v3 Goal nodes through the same scheduler, without a legacy Grant cast."""

        self.require_goal_execution_enabled()
        if selection is not None and not self._goal_selection_enabled:
            raise ExecutionScopeViolation("GOAL_SELECTION_DISABLED")
        if goal_control is not None and selection is not None:
            raise ExecutionScopeViolation("GOAL_CONTROL_SELECTION_CONFLICT")
        if goal_control is not None and continuation is not None:
            raise ExecutionScopeViolation("GOAL_CONTROL_CONTINUATION_CONFLICT")
        if supplement is not None and (
            goal_control is None or selection is not None or continuation is not None
        ):
            raise ExecutionScopeViolation("KNOWLEDGE_SUPPLEMENT_CONTROL_REQUIRED")
        if supplement is not None and (
            getattr(getattr(goal_control, "action", None), "content_hash", None)
            != supplement.content_hash
        ):
            raise ExecutionScopeViolation("KNOWLEDGE_SUPPLEMENT_CONTROL_MISMATCH")
        if supplement is not None and cancellation is not None and cancellation.is_cancelled:
            raise ExecutionScopeViolation("GOAL_EXECUTION_CANCELLED")
        if continuation is not None and cancellation is not None and cancellation.is_cancelled:
            raise ValueError("GOAL_CONTINUATION_CANCELLED")
        plan = context.compilation.plan
        if plan is None:
            raise ValueError("GOAL_EXECUTION_PLAN_EMPTY")
        started_at = _aware(self._clock())
        if started_at < context.grant.issued_at or started_at >= min(
            filter(
                None,
                (
                    context.grant.expires_at,
                    context.grant.authorization_revalidate_at,
                ),
            )
        ):
            raise ExecutionScopeViolation("SCOPE_GRANT_EXPIRED")
        for node in plan.nodes:
            context.assert_node_authorized(node, at=started_at)
        if selection is not None:
            if continuation is not None:
                raise ExecutionScopeViolation("GOAL_SELECTION_CONTINUATION_UNSUPPORTED")
            try:
                selection.require_matches(context.route, context.grant, context.compilation)
            except ValueError as exc:
                raise ExecutionScopeViolation(str(exc)) from exc
        seeds, continuation_refs = (
            ({}, ())
            if continuation is None
            else restore_completed_goals(
                continuation,
                context,
                original_request_id=original_request_id,
                conversation_session_id=conversation_session_id,
                current_source_versions=current_source_versions or {},
                now=started_at,
            )
        )
        tools = self._goal_tools
        if bound_tools is not None:
            tools = {tool.tool_name: tool for tool in bound_tools}
            if (
                len(tools) != len(bound_tools)
                or set(tools) != set(self._goal_tools)
                or any(
                    (tool.capability_id, tool.output_type)
                    != (
                        self._goal_tools[name].capability_id,
                        self._goal_tools[name].output_type,
                    )
                    for name, tool in tools.items()
                )
                or self._goal_feedback_enabled
                and any(
                    (getattr(tool, "supports_goal_dependencies", False) is True)
                    != (
                        getattr(self._goal_tools[name], "supports_goal_dependencies", False) is True
                    )
                    for name, tool in tools.items()
                )
                or (self._goal_adaptive_recovery_enabled or self._goal_result_binding_enabled)
                and any(
                    (
                        getattr(tool, "dependency_input_types", ()),
                        getattr(tool, "supports_serial_recovery", False),
                    )
                    != (
                        getattr(self._goal_tools[name], "dependency_input_types", ()),
                        getattr(self._goal_tools[name], "supports_serial_recovery", False),
                    )
                    for name, tool in tools.items()
                )
            ):
                raise ExecutionScopeViolation("GOAL_TOOL_PUBLICATION_MISMATCH")
        mode = _GoalExecutionMode(
            tools=tools,
            context=context,
            clock=self._clock,
            adaptive_recovery_enabled=self._goal_adaptive_recovery_enabled,
            result_binding_enabled=self._goal_result_binding_enabled,
        )
        selected_nodes = None
        if selection is not None:
            selected_nodes = frozenset(
                scope.node_id
                for scope in context.compilation.node_scopes
                if scope.goal_id in selection.selected_goal_ids
            )
            try:
                dependency_results = tuple(
                    GoalToolResultV1.model_validate(
                        item.model_dump(mode="json") if isinstance(item, GoalToolResultV1) else item
                    )
                    for item in dependency_results
                )
            except ValueError as exc:
                raise ExecutionScopeViolation("GOAL_SELECTION_DEPENDENCY_INVALID") from exc
            by_result = {item.node_id: item for item in dependency_results}
            if len(by_result) != len(dependency_results) or set(by_result) != {
                ref.source_node_id for ref in selection.dependency_result_refs
            }:
                raise ExecutionScopeViolation("GOAL_SELECTION_DEPENDENCY_REF_MISMATCH")
            for ref in selection.dependency_result_refs:
                if ref.source_node_id not in {
                    dependency
                    for node in plan.nodes
                    if node.node_id in selected_nodes
                    for dependency in node.depends_on
                }:
                    raise ExecutionScopeViolation("GOAL_SELECTION_DEPENDENCY_NOT_DECLARED")
                result = by_result[ref.source_node_id]
                scope = context.scope_for(ref.source_node_id)
                try:
                    type(result).model_validate(result.model_dump(mode="json"))
                    expected = GoalResultRefV1.from_result(result, expires_at=ref.expires_at)
                except ValueError as exc:
                    raise ExecutionScopeViolation("GOAL_SELECTION_DEPENDENCY_INVALID") from exc
                if (
                    ref != expected
                    or result.request_id != context.request_id
                    or result.trace_id != context.grant.trace_id
                    or result.actor_id != context.grant.actor_id
                    or result.release_id != context.grant.release_id
                    or result.parent_grant_hash != context.grant.grant_hash
                    or result.node_scope_hash != scope.content_hash
                    or result.goal_id != scope.goal_id
                    or ref.expires_at > scope.expires_at
                    or started_at >= ref.expires_at
                    or not result.source_versions
                    or result.source_versions != (current_source_versions or {}).get(result.goal_id)
                ):
                    raise ExecutionScopeViolation("GOAL_SELECTION_DEPENDENCY_BINDING_CHANGED")
                seeds[result.node_id] = result
            for node in plan.nodes:
                if node.node_id in selected_nodes and any(
                    dependency not in selected_nodes and dependency not in seeds
                    for dependency in node.depends_on
                ):
                    seeds[node.node_id] = mode.denied(node, "DEPENDENCY_UNAVAILABLE")
        if goal_control is not None:
            resumed = goal_control.restore(context, current_source_versions or {}, at=started_at)
            if supplement is not None and resumed is None:
                raise ExecutionScopeViolation("KNOWLEDGE_SUPPLEMENT_PARENT_REQUIRED")
            if resumed is not None:
                nodes = {node.node_id: node for node in plan.nodes}
                for result in resumed.results:
                    node = nodes.get(result.node_id)
                    if node is None or result.node_id in seeds:
                        raise ExecutionScopeViolation("GOAL_CONTROL_RESUME_NODE_INVALID")
                    try:
                        seeds[node.node_id] = mode.validate_result(node, result)
                    except _ToolResultValidationError as exc:
                        raise ExecutionScopeViolation("GOAL_CONTROL_RESUME_RESULT_INVALID") from exc
                    scope = context.scope_for(node.node_id)
                    if (
                        result.typed_payload is not None
                        and result.typed_payload.payload_kind != scope.output_type
                    ):
                        raise ExecutionScopeViolation("GOAL_CONTROL_RESUME_RESULT_INVALID")
                    if result.capability_id == "knowledge_search" and result.status == "ok":
                        tool = tools[node.tool_name]
                        receipt = resumed.membership_receipts.get(node.node_id)
                        if receipt is None or not isinstance(tool, GoalResultReadmissionTool):
                            raise ExecutionScopeViolation("SUPERVISOR_RESULT_READMISSION_REQUIRED")
                        if cancellation is not None and cancellation.is_cancelled:
                            raise ExecutionScopeViolation("GOAL_EXECUTION_CANCELLED")
                        await tool.readmit_result(result, receipt)
                        context.assert_node_authorized(node, at=_aware(self._clock()))
                if supplement is not None:
                    supplement.require_execution(
                        context.compilation,
                        context.grant,
                        tuple(seeds.values()),
                    )
                    if sum(resumed.calls_by_tool.values()) < supplement.parent_batch.used_calls:
                        raise ExecutionScopeViolation("KNOWLEDGE_SUPPLEMENT_BUDGET_CHANGED")
                    selected_nodes = frozenset((supplement.node_id,))
                    mode.supplement = supplement
                    del seeds[supplement.node_id]
                    if resumed.supplement_result is not None:
                        node = nodes[supplement.node_id]
                        result = mode.validate_result(node, resumed.supplement_result)
                        if (
                            result.status in {"ok", "empty"}
                            and result.source_versions
                            != (current_source_versions or {}).get(result.goal_id)
                            or result.completed_at > started_at
                        ):
                            raise ExecutionScopeViolation("SUPERVISOR_RESULT_SOURCE_CHANGED")
                        if result.status == "ok":
                            tool = tools[node.tool_name]
                            receipt = resumed.supplement_membership_receipt
                            if receipt is None or not isinstance(tool, GoalResultReadmissionTool):
                                raise ExecutionScopeViolation(
                                    "SUPERVISOR_RESULT_READMISSION_REQUIRED"
                                )
                            await tool.readmit_result(result, receipt)
                            context.assert_node_authorized(node, at=_aware(self._clock()))
                        seeds[node.node_id] = result
                elapsed_ms = int((started_at - resumed.started_at).total_seconds() * 1000)
                if elapsed_ms < 0:
                    raise ExecutionScopeViolation("GOAL_CONTROL_RESUME_TIME_INVALID")
                if len(seeds) < len(nodes) and elapsed_ms >= plan.max_elapsed_ms:
                    raise ExecutionScopeViolation("GOAL_CONTROL_RESUME_BUDGET_EXHAUSTED")
                selection_budget = ExecutionBudgetController(
                    self._budget_type(max_calls=plan.max_calls, max_elapsed_ms=plan.max_elapsed_ms),
                    now_ms=self._monotonic_ms,
                    started_at_ms=self._monotonic_ms() - elapsed_ms,
                    initial_calls_by_tool=resumed.calls_by_tool,
                )
        outcome = await self._run_scheduler(
            plan,
            context,
            mode,
            cancellation=cancellation or ExecutionCancellation(),
            initial_completed=seeds,
            selected_node_ids=selected_nodes,
            budget_override=selection_budget,
            goal_control=goal_control,
        )
        results = tuple(
            cast(GoalToolResultV1, outcome.completed[node.node_id])
            for node in plan.nodes
            if selected_nodes is None or node.node_id in selected_nodes
        )
        global_denial = next(
            (
                result.error_code
                for result in results
                if result.status == "denied" and _is_global_goal_denial(result.error_code)
            ),
            None,
        )
        if global_denial is not None:
            raise ExecutionScopeViolation(global_denial)
        budget = outcome.budget.snapshot()
        if selection is not None and not results:
            return None
        batch_type = GoalExecutionBatchV2 if continuation_refs else GoalExecutionBatchV1
        extra = {}
        if selection is not None:
            from app.domain.agent_run.goal_selection import GoalExecutionSelectionBatchV1

            batch_type = GoalExecutionSelectionBatchV1
            extra = dict(
                selection_ref=selection.selection_ref,
                selected_goal_ids=selection.selected_goal_ids,
                deferred_goal_ids=tuple(
                    goal.goal_id
                    for goal in context.route.goals
                    if goal.goal_id not in selection.selected_goal_ids
                ),
            )
        if supplement is not None:
            batch_type = GoalKnowledgeSupplementBatchV1
            extra = dict(supplement=supplement)
        return batch_type.build(
            compilation_hash=context.compilation.content_hash,
            request_id=context.request_id,
            trace_id=context.grant.trace_id,
            actor_id=context.grant.actor_id,
            release_id=context.grant.release_id,
            parent_grant_hash=context.grant.grant_hash,
            results=results,
            max_calls=plan.max_calls,
            used_calls=budget.total_calls,
            max_elapsed_ms=plan.max_elapsed_ms,
            elapsed_ms=min(budget.elapsed_ms, plan.max_elapsed_ms),
            max_parallel_nodes=outcome.max_parallel_nodes,
            **({"continuation_refs": continuation_refs} if continuation_refs else {}),
            **extra,
        )

    async def _run_scheduler(
        self,
        plan: ExecutionPlan,
        context: "_SchedulerToolExecutionContext",
        mode: "_ExecutionMode",
        *,
        cancellation: ExecutionCancellation,
        initial_completed: Mapping[str, "_ScheduledEnvelope"] | None = None,
        loop_budget: ExecutionLoopBudgetPortV1 | None = None,
        selected_node_ids: frozenset[str] | None = None,
        budget_override: ExecutionBudgetController | None = None,
        goal_control: GoalExecutionControl | None = None,
    ) -> "_ScheduleOutcome":
        """The one DAG ready/dependency/budget/timeout/cancellation loop."""

        dispatch_usage = None
        if loop_budget is None:
            budget = budget_override or ExecutionBudgetController(
                self._budget_type(
                    max_calls=plan.max_calls,
                    max_elapsed_ms=plan.max_elapsed_ms,
                ),
                now_ms=self._monotonic_ms,
            )
        else:
            dispatch_usage = _DispatchUsage(self._monotonic_ms(), plan.max_calls)
            loop_budget.remaining_elapsed_ms()
            budget = loop_budget.execution
        observe_plan(plan, context.request_id, context.agent_run_id)
        completed: dict[str, _ScheduledEnvelope] = dict(initial_completed or {})
        if not set(completed).issubset(node.node_id for node in plan.nodes):
            raise ValueError("completed nodes must belong to this execution plan")
        remaining = {
            node.node_id: node
            for node in plan.nodes
            if node.node_id not in completed
            and (selected_node_ids is None or node.node_id in selected_node_ids)
        }
        # Reserve every initial invocation before spending the caller's spare allowance.
        recovery_available = (
            self._goal_feedback_enabled
            and plan.max_calls - budget.snapshot().total_calls > len(remaining)
        )

        def claim_recovery() -> bool:
            nonlocal recovery_available
            allowed = recovery_available
            recovery_available = False
            return allowed

        max_parallel_nodes = 1
        while remaining:
            newly_completed = []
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
                    newly_completed.append(completed[node.node_id])
                    del remaining[node.node_id]
                if goal_control is not None:
                    goal_control.record_results(
                        context,
                        tuple(newly_completed),
                        budget=budget.snapshot(),
                        membership_receipts={},
                    )
                continue
            runnable = []
            for node in ready:
                statuses = {mode.status(completed[parent]) for parent in node.depends_on}
                if statuses - {"ok", "empty"}:
                    reason = "DEPENDENCY_UNAVAILABLE"
                elif isinstance(mode, _GoalExecutionMode) and "empty" in statuses:
                    # A catalog requires its typed snapshot even to prove a zero count.
                    context.assert_node_authorized(node, at=_aware(self._clock()))
                    reason = "DEPENDENCY_INPUT_EMPTY"
                    for parent in node.depends_on:
                        result = completed[parent]
                        if result.status == "empty" and (
                            not result.source_versions
                            or mode.context.scope_for(parent).output_type == "document_catalog.v1"
                        ):
                            reason = "DEPENDENCY_RESULT_INVALID"
                            break
                else:
                    runnable.append(node)
                    continue
                completed[node.node_id] = mode.denied(node, reason)
                observe_node(node.node_id, "blocked")
                newly_completed.append(completed[node.node_id])
                del remaining[node.node_id]
            if runnable:
                if goal_control is not None:
                    selected = await goal_control.select_ready(
                        context,
                        tuple(runnable),
                        tuple(completed.values()),
                    )
                    ready_goals = {context.scope_for(node.node_id).goal_id for node in runnable}
                    if (
                        not isinstance(selected, tuple)
                        or not selected
                        or any(not isinstance(identity, str) for identity in selected)
                        or len(set(selected)) != len(selected)
                        or not set(selected).issubset(ready_goals)
                    ):
                        raise ExecutionScopeViolation("GOAL_CONTROL_SELECTION_INVALID")
                    runnable = [
                        node
                        for node in runnable
                        if context.scope_for(node.node_id).goal_id in selected
                    ]
                mode.prepare_ready(completed)
                if goal_control is not None:
                    goal_control.dispatching(context, tuple(runnable))
                max_parallel_nodes = max(
                    max_parallel_nodes,
                    len(runnable) if loop_budget is None else 1,
                )
                batch_results = await self._execute_ready(
                    runnable,
                    context,
                    mode,
                    budget,
                    cancellation=cancellation,
                    max_elapsed_ms=plan.max_elapsed_ms,
                    claim_recovery=claim_recovery,
                    loop_budget=loop_budget,
                    dispatch_usage=dispatch_usage,
                )
                for envelope in batch_results:
                    node_id = mode.node_id(envelope)
                    completed[node_id] = envelope
                    newly_completed.append(envelope)
                    del remaining[node_id]
            if goal_control is not None and newly_completed:
                receipts = {
                    result.node_id: mode.tools[result.tool_name].membership_receipt_for(result)
                    for result in newly_completed
                    if result.status == "ok"
                    and result.capability_id == "knowledge_search"
                    and isinstance(mode.tools[result.tool_name], GoalResultReadmissionTool)
                }
                goal_control.record_results(
                    context,
                    tuple(newly_completed),
                    budget=budget.snapshot(),
                    membership_receipts=receipts,
                )
        return _ScheduleOutcome(
            completed=completed,
            max_parallel_nodes=max_parallel_nodes,
            budget=budget,
            dispatch_usage=dispatch_usage,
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
        claim_recovery: Callable[[], bool],
        loop_budget: ExecutionLoopBudgetPortV1 | None = None,
        dispatch_usage: "_DispatchUsage | None" = None,
    ) -> list["_ScheduledEnvelope"]:
        results: dict[str, _ScheduledEnvelope] = {}

        async def dispatch(node: ExecutionNode) -> None:
            node_context = mode.context_for(node) if isinstance(mode, _V2ExecutionMode) else context
            result = await self._invoke(
                node,
                node_context,
                mode,
                budget,
                cancellation=cancellation,
                max_elapsed_ms=max_elapsed_ms,
                loop_budget=loop_budget,
                dispatch_usage=dispatch_usage,
            )
            if (
                self._goal_feedback_enabled
                and isinstance(result, GoalToolResultV1)
                and isinstance(mode, _GoalExecutionMode)
                and mode.can_recover(node, result)
                and not cancellation.is_cancelled
                and claim_recovery()
            ):
                with observe_stage(
                    "execution.goal_recovery",
                    node_id=node.node_id,
                    reason_code=result.error_code,
                    attempt=2,
                    retrieval_mode=mode.retrieval_mode(node, 2)
                    if isinstance(mode, _GoalExecutionMode)
                    else "default",
                ):
                    await anyio.sleep(0.1)
                    result = await self._invoke(
                        node,
                        context,
                        mode,
                        budget,
                        cancellation=cancellation,
                        max_elapsed_ms=max_elapsed_ms,
                        loop_budget=loop_budget,
                        dispatch_usage=dispatch_usage,
                    )
            results[node.node_id] = result
            status = mode.status(results[node.node_id])
            if (
                isinstance(context, GoalToolExecutionContext)
                and status == "denied"
                and _is_global_goal_denial(results[node.node_id].error_code)
            ):
                cancellation.cancel("GOAL_EXECUTION_PERMISSION_DENIED")
            observe_node(
                node.node_id,
                "completed"
                if status in {"ok", "empty"}
                else ("cancelled" if status == "cancelled" else "failed"),
            )

        if loop_budget is not None:
            for node in nodes:
                await dispatch(node)
        else:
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
        loop_budget: ExecutionLoopBudgetPortV1 | None = None,
        dispatch_usage: "_DispatchUsage | None" = None,
    ) -> "_ScheduledEnvelope":
        with observe_stage(
            "execution.tool", node_id=node.node_id, tool_name=node.tool_name
        ) as observed:
            result = await self._invoke_result(
                node,
                context,
                mode,
                budget,
                cancellation=cancellation,
                max_elapsed_ms=max_elapsed_ms,
                loop_budget=loop_budget,
                dispatch_usage=dispatch_usage,
            )
            observed["outcome"] = mode.status(result)
            if isinstance(result, GoalToolResultV1):
                observed["result_hash"] = result.content_hash
                observed["goal_id"] = result.goal_id
            else:
                observed["tool_call_id"] = result.tool_call_id
                if isinstance(result, ToolResultEnvelopeV2):
                    observed["result_hash"] = result.envelope_hash
            error = (
                result.error_code
                if isinstance(result, (GoalToolResultV1, ToolResultEnvelope))
                else (result.error.code if result.error else None)
            )
            if error:
                observed["reason_code"] = error
            return result

    async def _invoke_result(
        self,
        node: ExecutionNode,
        context: "_SchedulerToolExecutionContext",
        mode: "_ExecutionMode",
        budget: ExecutionBudgetController,
        *,
        cancellation: ExecutionCancellation,
        max_elapsed_ms: int,
        loop_budget: ExecutionLoopBudgetPortV1 | None = None,
        dispatch_usage: "_DispatchUsage | None" = None,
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
            if isinstance(mode, _V2ExecutionMode) and mode.node_contexts is not None:
                revalidate_at = context.control.grant.authorization_revalidate_at
                if revalidate_at is not None and _aware(self._clock()) >= revalidate_at:
                    raise ExecutionScopeViolation("SCOPE_GRANT_REVALIDATION_REQUIRED")
        except ExecutionScopeViolation as exc:
            return mode.with_duration(
                mode.denied(node, exc.code),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        try:
            if loop_budget is not None:
                if dispatch_usage is None:
                    raise ValueError("shared dispatch usage is required")
                if len(dispatch_usage.reservations) >= dispatch_usage.max_calls:
                    dispatch_usage.reason_code = "DISPATCH_CALL_LIMIT_EXHAUSTED"
                    raise BudgetExceededError(dispatch_usage.reason_code)
                if loop_budget.remaining_elapsed_ms() <= 0:
                    raise BudgetExceededError(
                        budget.snapshot().reason_code or "ELAPSED_BUDGET_EXHAUSTED",
                    )
                if self._monotonic_ms() - dispatch_usage.started_at_ms >= max_elapsed_ms:
                    dispatch_usage.reason_code = "DISPATCH_ELAPSED_BUDGET_EXHAUSTED"
                    raise BudgetExceededError(dispatch_usage.reason_code)
            reservation = budget.reserve(node.tool_name)
            if dispatch_usage is not None:
                dispatch_usage.reservations.append(reservation)
        except BudgetExceededError as exc:
            return mode.with_duration(
                (mode.failed if isinstance(context, GoalToolExecutionContext) else mode.denied)(
                    node,
                    _budget_error_code(exc),
                ),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        try:
            if loop_budget is not None and dispatch_usage is not None:
                remaining_ms = min(
                    max_elapsed_ms - (self._monotonic_ms() - dispatch_usage.started_at_ms),
                    loop_budget.remaining_elapsed_ms(),
                )
                if remaining_ms <= 0:
                    dispatch_usage.reason_code = (
                        budget.snapshot().reason_code or "DISPATCH_ELAPSED_BUDGET_EXHAUSTED"
                    )
                    raise BudgetExceededError(dispatch_usage.reason_code)
                remaining_seconds = remaining_ms / 1000
            else:
                remaining_seconds = max(
                    0.001,
                    (max_elapsed_ms - budget.snapshot().elapsed_ms) / 1000,
                )
            observe_node(node.node_id, "running")
            with anyio.fail_after(remaining_seconds) as call_timeout:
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
            if loop_budget is not None:
                loop_budget.remaining_elapsed_ms()
                if dispatch_usage is not None and (
                    self._monotonic_ms() - dispatch_usage.started_at_ms >= max_elapsed_ms
                ):
                    dispatch_usage.reason_code = (
                        budget.snapshot().reason_code or "DISPATCH_ELAPSED_BUDGET_EXHAUSTED"
                    )
                    raise BudgetExceededError(dispatch_usage.reason_code)
            budget.complete(reservation)
            return mode.with_duration(
                accepted,
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )
        except TimeoutError:
            # Provider timeouts are node failures. Only exhaustion of the shared
            # deadline cancels independent Goals; legacy modes keep their semantics.
            if (
                not isinstance(context, GoalToolExecutionContext)
                or call_timeout.cancel_called
                or (budget.snapshot().elapsed_ms >= max_elapsed_ms)
            ):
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
                (mode.failed if isinstance(context, GoalToolExecutionContext) else mode.denied)(
                    node,
                    _budget_error_code(exc),
                ),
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
            from app.domain.analytics.sales_provider import PROVIDER_ERROR_MESSAGES

            if (
                self._goal_feedback_enabled
                and isinstance(context, GoalToolExecutionContext)
                and isinstance(exc, RetrievalOperationalError)
            ):
                safe_code = exc.code
            elif not isinstance(safe_code, str) or not (
                safe_code.startswith("GOVERNED_")
                or safe_code in NEWS_FAILURE_CODES
                or (
                    node.tool_name == "descriptive_analytics"
                    and safe_code in PROVIDER_ERROR_MESSAGES
                )
            ):
                safe_code = "TOOL_EXECUTION_FAILED"
            origin_module, origin_function, origin_line = _safe_exception_origin(exc)
            logger.warning(
                "tool execution raised outside its public result contract "
                "node_id=%s tool_name=%s exception_type=%s "
                "origin_module=%s origin_function=%s origin_line=%s cause_chain=%s",
                node.node_id,
                node.tool_name,
                type(exc).__name__,
                origin_module,
                origin_function,
                origin_line,
                _safe_exception_chain(exc),
            )
            return mode.with_duration(
                mode.failed(node, safe_code),
                started_ms,
                self._monotonic_ms,
                started_at,
                self._clock,
            )


_ScheduledEnvelope = ToolResultEnvelope | ToolResultEnvelopeV2 | GoalToolResultV1


class _SchedulerToolExecutionContext(Protocol):
    entity_refs: tuple[str, ...]
    request_id: str
    agent_run_id: str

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
    dispatch_usage: "_DispatchUsage | None" = None


@dataclass
class _DispatchUsage:
    """Actual reservations for this child receipt, not another budget authority."""

    started_at_ms: int
    max_calls: int
    reservations: list[BudgetReservation] = field(default_factory=list)
    reason_code: str | None = None


class _ExecutionMode(Protocol):
    def prepare_ready(self, completed: dict[str, _ScheduledEnvelope]) -> None: ...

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

    def prepare_ready(self, completed: dict[str, _ScheduledEnvelope]) -> None:
        del completed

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
    node_contexts: dict[str, ToolExecutionContextV2] | None = None

    def context_for(self, node: ExecutionNode) -> ToolExecutionContextV2:
        return self.context if self.node_contexts is None else self.node_contexts[node.node_id]

    def prepare_ready(self, completed: dict[str, _ScheduledEnvelope]) -> None:
        del completed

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
        ):
            capability = getattr(tool, "supports_timezone_aware_datetime_parameters", None)
            supported = (capability(typed_input) is True) if callable(capability) else capability
            if supported is False:
                return "PRECISE_DATETIME_UNAVAILABLE"
        return None

    async def invoke(
        self,
        node: ExecutionNode,
        cancellation: ExecutionCancellation,
    ) -> ToolResultEnvelopeV2:
        return await self.tools[node.tool_name].execute_v2(
            node,
            self.context_for(node),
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
        context = self.context_for(node)
        binding = context.control.binding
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
            context.control.plan,
            context,
            subject_refs=expected_subject_refs,
        )
        proof = accepted.policy_proof
        scope_ref = binding.scope_grant_ref
        row_policy_ids = tuple(item.artifact_id for item in binding.row_policy_refs)
        field_policy_ids = tuple(item.artifact_id for item in binding.field_policy_refs)
        exact = (
            accepted.request_ref == binding.request_ref
            and accepted.plan_ref == binding.plan_ref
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
        context = self.context_for(node)
        binding = context.control.binding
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
            plan_ref=binding.plan_ref,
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
                context.control.plan,
                context,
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


@dataclass
class _GoalExecutionMode:
    tools: dict[str, GoalAgentTool]
    context: GoalToolExecutionContext
    clock: Callable[[], datetime]
    adaptive_recovery_enabled: bool = False
    result_binding_enabled: bool = False
    attempts: dict[str, int] = field(default_factory=dict)
    supplement: KnowledgeSupplementRequestV1 | None = None

    def can_recover(self, node, result) -> bool:
        if self.supplement is not None:
            return False
        from app.domain.agent_run.goal_recovery import GoalRecoveryPolicyV1

        policy = getattr(self.tools[node.tool_name], "recovery_policy", None)
        if policy is None and node.capability_id == "knowledge_search":
            # Preserve the already-published retrieval retry contract for older adapters.
            policy = GoalRecoveryPolicyV1(
                retryable_error_codes=tuple(
                    sorted({*RetrievalOperationalError.RETRYABLE_CODES, "TOOL_TIMEOUT"})
                )
            )
        return isinstance(policy, GoalRecoveryPolicyV1) and policy.permits(
            result, self.attempts.get(node.node_id, 0)
        )

    def retrieval_mode(
        self, node: ExecutionNode, attempt: int
    ) -> Literal["default", "serial_resources"]:
        return (
            "serial_resources"
            if (
                attempt == 2
                and self.adaptive_recovery_enabled
                and node.capability_id == "knowledge_search"
                and getattr(self.tools[node.tool_name], "supports_serial_recovery", False) is True
            )
            else "default"
        )

    def prepare_ready(self, completed: dict[str, _ScheduledEnvelope]) -> None:
        if any(
            isinstance(result, GoalToolResultV1)
            and result.status == "denied"
            and _is_global_goal_denial(result.error_code)
            for result in completed.values()
        ):
            raise ExecutionScopeViolation("GOAL_EXECUTION_PERMISSION_DENIED")
        now = _aware(self.clock())
        if now >= min(
            filter(
                None,
                (
                    self.context.grant.expires_at,
                    self.context.grant.authorization_revalidate_at,
                ),
            )
        ):
            raise ExecutionScopeViolation("SCOPE_GRANT_EXPIRED")
        self._completed = completed.copy()
        self._bound_inputs: dict[str, dict[str, BoundGoalDependency]] = {}

    def availability_error(self, node: ExecutionNode) -> str | None:
        tool = self.tools.get(node.tool_name)
        scope = self.context.scope_for(node.node_id)
        if tool is None:
            return "TOOL_NOT_REGISTERED"
        if tool.capability_id != scope.capability_id or tool.output_type != scope.output_type:
            return "TOOL_CAPABILITY_MISMATCH"
        bound: dict[str, BoundGoalDependency] = {}
        declared = tuple(
            item
            for item in self.context.compilation.result_inputs
            if item.consumer_node_id == node.node_id
        )
        if len(declared) != len(node.depends_on):
            return "DEPENDENCY_RESULT_INVALID"
        for item in declared:
            accepted_types = getattr(tool, "dependency_input_types", ())
            if self.result_binding_enabled and (
                getattr(tool, "supports_goal_dependencies", False) is not True
                or not isinstance(accepted_types, tuple)
                or item.output_type not in accepted_types
            ):
                return "DEPENDENCY_RESULT_TYPE_UNSUPPORTED"
            source = self._completed.get(item.source_node_id)
            if not isinstance(source, GoalToolResultV1):
                return "DEPENDENCY_RESULT_INVALID"
            try:
                accepted = GoalToolResultV1.model_validate(source.model_dump())
                source_scope = self.context.scope_for(item.source_node_id)
                ref = GoalResultRefV1.from_result(
                    accepted,
                    expires_at=source_scope.expires_at,
                )
            except (ValueError, ValidationError, ExecutionScopeViolation):
                return "DEPENDENCY_RESULT_INVALID"
            if (
                ref.source_node_id != item.source_node_id
                or accepted.trace_id != self.context.grant.trace_id
                or accepted.capability_id != source_scope.capability_id
                or accepted.tool_name
                != next(
                    source_node.tool_name
                    for source_node in self.context.compilation.plan.nodes
                    if source_node.node_id == item.source_node_id
                )
                or ref.source_goal_id != item.source_goal_id
                or ref.request_id != self.context.request_id
                or ref.actor_id != self.context.grant.actor_id
                or ref.release_id != self.context.grant.release_id
                or ref.parent_grant_hash != self.context.grant.grant_hash
                or ref.node_scope_hash != source_scope.content_hash
                or ref.output_type != item.output_type
                or _aware(self.clock()) >= ref.expires_at
                or accepted.typed_payload is None
            ):
                return "DEPENDENCY_RESULT_INVALID"
            if self.result_binding_enabled and isinstance(
                accepted.typed_payload, DocumentCatalogPayloadV1
            ):
                consumer = scope.goal_grant
                if any(
                    item.identity.kb_id not in consumer.knowledge_base_ids
                    or consumer.document_ids
                    and item.identity.document_id not in consumer.document_ids
                    for item in accepted.typed_payload.items
                ):
                    return "DEPENDENCY_RESULT_OUTSIDE_SCOPE"
            bound[item.input_name] = BoundGoalDependency(
                ref=ref,
                typed_payload=accepted.typed_payload,
                source_versions=accepted.source_versions,
            )
        self._bound_inputs[node.node_id] = bound
        return None

    async def invoke(
        self,
        node: ExecutionNode,
        cancellation: ExecutionCancellation,
    ) -> GoalToolResultV1:
        invocation = self.context.for_node(node, at=_aware(self.clock()))
        attempt = self.attempts.get(node.node_id, 0) + 1
        self.attempts[node.node_id] = attempt
        invocation = replace(invocation, retrieval_mode=self.retrieval_mode(node, attempt))
        if self.supplement is not None:
            if node.node_id != self.supplement.node_id:
                raise ExecutionScopeViolation("KNOWLEDGE_SUPPLEMENT_NODE_MISMATCH")
            invocation = replace(invocation, query=self.supplement.query)
        response = await self.tools[node.tool_name].execute_goal(
            invocation,
            self._bound_inputs[node.node_id],
            cancellation,
        )
        if not isinstance(response, GoalToolResponseV1):
            raise _ToolResultValidationError
        try:
            accepted = GoalToolResponseV1.model_validate(response.model_dump())
        except ValidationError as exc:
            raise _ToolResultValidationError from exc
        if accepted.typed_payload is not None and (
            accepted.typed_payload.payload_kind != invocation.scope.output_type
        ):
            raise _ToolResultValidationError
        return self._result(
            node,
            status=(
                "blocked"
                if accepted.status == "failed"
                and (accepted.error_code or "").startswith("DEPENDENCY_")
                else accepted.status
            ),
            typed_payload=accepted.typed_payload,
            source_versions=accepted.source_versions,
            error_code=accepted.error_code,
            limitation_codes=accepted.limitation_codes,
            period_coverage=accepted.period_coverage,
        )

    def validate_result(
        self,
        node: ExecutionNode,
        envelope: _ScheduledEnvelope,
    ) -> GoalToolResultV1:
        if not isinstance(envelope, GoalToolResultV1):
            raise _ToolResultValidationError
        try:
            accepted = GoalToolResultV1.model_validate(envelope.model_dump())
        except ValidationError as exc:
            raise _ToolResultValidationError from exc
        scope = self.context.scope_for(node.node_id)
        if (
            accepted.node_id != node.node_id
            or accepted.goal_id != scope.goal_id
            or accepted.requirement_id != scope.requirement_id
            or accepted.request_id != self.context.request_id
            or accepted.trace_id != self.context.grant.trace_id
            or accepted.actor_id != self.context.grant.actor_id
            or accepted.release_id != self.context.grant.release_id
            or accepted.parent_grant_hash != self.context.grant.grant_hash
            or accepted.node_scope_hash != scope.content_hash
            or accepted.capability_id != scope.capability_id
            or accepted.tool_name != node.tool_name
        ):
            raise _ToolResultValidationError
        return accepted

    def status(self, envelope: _ScheduledEnvelope) -> str:
        return cast(GoalToolResultV1, envelope).status

    def node_id(self, envelope: _ScheduledEnvelope) -> str:
        return cast(GoalToolResultV1, envelope).node_id

    def denied(self, node: ExecutionNode, error_code: str) -> GoalToolResultV1:
        status = "blocked" if error_code.startswith("DEPENDENCY_") else "denied"
        return self._result(node, status=status, error_code=error_code)

    def cancelled(self, node: ExecutionNode, error_code: str) -> GoalToolResultV1:
        return self._result(node, status="cancelled", error_code=error_code)

    def failed(
        self,
        node: ExecutionNode,
        error_code: str,
        *,
        status: str = "failed",
    ) -> GoalToolResultV1:
        return self._result(node, status=status, error_code=error_code)

    def with_duration(
        self,
        envelope: _ScheduledEnvelope,
        started_ms: int,
        now_ms: Callable[[], int],
        started_at: datetime,
        clock: Callable[[], datetime],
    ) -> GoalToolResultV1:
        accepted = cast(GoalToolResultV1, envelope)
        fields = accepted.model_dump(exclude={"content_hash"})
        fields.update(
            started_at=started_at,
            completed_at=max(started_at, _aware(clock())),
            duration_ms=max(0, now_ms() - started_ms),
        )
        return GoalToolResultV1.build(**fields)

    def _result(
        self,
        node: ExecutionNode,
        *,
        status: str,
        typed_payload=None,
        source_versions: dict[str, str] | None = None,
        error_code: str | None = None,
        limitation_codes: tuple[str, ...] = (),
        period_coverage: LfPeriodCoverageV1 | None = None,
    ) -> GoalToolResultV1:
        scope = self.context.scope_for(node.node_id)
        now = _aware(self.clock())
        return GoalToolResultV1.build(
            node_id=node.node_id,
            goal_id=scope.goal_id,
            requirement_id=scope.requirement_id,
            request_id=self.context.request_id,
            trace_id=self.context.grant.trace_id,
            actor_id=self.context.grant.actor_id,
            release_id=self.context.grant.release_id,
            parent_grant_hash=self.context.grant.grant_hash,
            node_scope_hash=scope.content_hash,
            capability_id=scope.capability_id,
            tool_name=node.tool_name,
            status=status,
            typed_payload=typed_payload,
            source_versions=source_versions or {},
            error_code=error_code,
            limitation_codes=limitation_codes,
            period_coverage=period_coverage,
            started_at=now,
            completed_at=now,
            duration_ms=0,
        )


class _ToolResultValidationError(ValueError):
    pass


def _require_node_contexts(
    plan: ExecutionPlan,
    node_contexts: Mapping[str, ToolExecutionContextV2] | None,
    *,
    context: ToolExecutionContextV2,
    node_inputs: Mapping[str, ContractModel],
    runtime_lineage_ref: RuntimeLineageRefV1,
    at: datetime,
) -> dict[str, ToolExecutionContextV2] | None:
    """Bind each monthly input to its own existing control over one shared plan."""
    if node_contexts is None:
        return None
    context = ToolExecutionContextV2.model_validate(context.model_dump())
    expected = {node.node_id for node in plan.nodes}
    if set(node_contexts) != expected or set(node_inputs) != expected:
        raise ValueError("node context/input keys must exactly match the execution plan nodes")
    shared_fields = (
        "request_ref",
        "plan_ref",
        "scope_grant_ref",
        "runtime_ref",
        "actor_id",
        "role",
        "workspace",
        "authorized_capability_ids",
        "authorized_source_ids",
        "authorized_entity_ids",
        "knowledge_base_ids",
        "document_ids",
        "attachment_refs",
        "data_profile_refs",
        "source_binding_refs",
        "source_binding_versions",
        "row_policy_refs",
        "field_policy_refs",
    )
    root_binding = context.control.binding
    shared_hash = canonical_sha256(root_binding.model_dump(mode="json", include=set(shared_fields)))
    accepted: dict[str, ToolExecutionContextV2] = {}
    directive_hash = None
    for node in plan.nodes:
        value = node_contexts[node.node_id]
        typed_input = node_inputs[node.node_id]
        if (
            type(value) is not ToolExecutionContextV2
            or type(typed_input) is not GovernedAnalyticsExecutionInputV2
        ):
            raise ValueError("per-node contexts require governed monthly analytics inputs")
        scoped = ToolExecutionContextV2.model_validate(value.model_dump())
        source = GovernedAnalyticsExecutionInputV2.model_validate(typed_input.model_dump())
        binding, spec = scoped.control.binding, source.query_spec
        current_directive_hash = canonical_sha256(source.analysis_directive.to_ref())
        if directive_hash is None:
            directive_hash = current_directive_hash
        request, route = binding.request_ref, binding.plan_ref
        if (
            source.report_window is not None
            or node.inputs
            != {
                "execution_input_id": source.execution_input_id,
                "execution_input_hash": source.content_hash,
            }
            or scoped.control.plan != plan
            or canonical_sha256(binding.model_dump(mode="json", include=set(shared_fields)))
            != shared_hash
            or scoped.control.grant != context.control.grant
            or canonical_sha256(binding.query_spec_ref) != canonical_sha256(spec.to_ref())
            or source.scope_grant.to_execution_ref() != binding.scope_grant_ref
            or source.runtime_lineage != runtime_lineage_ref
            or binding.runtime_ref != runtime_lineage_ref
            or source.query_envelope_ref.artifact_id != request.request_id
            or source.query_envelope_ref.artifact_hash != request.query_envelope_hash
            or (
                source.route_plan_ref.artifact_id,
                source.route_plan_ref.revision,
                source.route_plan_ref.artifact_hash,
            )
            != (route.route_plan_id, route.route_plan_revision, route.route_plan_hash)
            or spec.data_profile_refs != binding.data_profile_refs
            or spec.source_binding_refs != binding.source_binding_refs
            or source.row_policy_refs != binding.row_policy_refs
            or source.field_policy_refs != binding.field_policy_refs
            or current_directive_hash != directive_hash
            or node.tool_name != "descriptive_analytics"
            or (node.capability_id or node.tool_name) != spec.capability_id
            or node.source_ids != (spec.source_id,)
            or scoped.source_ids != node.source_ids
            or node.entity_refs != source.resolved_policies.entity_ids
            or scoped.entity_refs != node.entity_refs
            or (scoped.knowledge_base_id, scoped.document_ids, scoped.attachment_refs)
            != (context.knowledge_base_id, context.document_ids, context.attachment_refs)
            or scoped.period_start != spec.period_start
            or scoped.period_end != spec.period_end_exclusive - timedelta(days=1)
        ):
            raise ValueError(
                f"node context {node.node_id!r} does not match its exact input and original scope"
            )
        scoped.assert_node_authorized(node, at=at)
        revalidate_at = scoped.control.grant.authorization_revalidate_at
        if revalidate_at is not None and at >= revalidate_at:
            raise ExecutionScopeViolation("SCOPE_GRANT_REVALIDATION_REQUIRED")
        accepted[node.node_id] = scoped
    return accepted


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
            from app.application.data_services.lf_runtime_closure import (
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
    if document_lineages:
        provenance = tuple({item.provenance_hash: item for item in provenance}.values())
    if (
        status in {"ok", "empty"}
        and node.tool_name == "knowledge_search"
        and node.inputs.get("knowledge_retrieval_contract") == KNOWLEDGE_MULTI_KB_RETRIEVAL_V1
    ):
        scope = context.knowledge_scope
        if scope is None:
            raise ExecutionScopeViolation("MULTI_KB_SCOPE_UNAVAILABLE")
        sources = {item.kb_id: item.source_id for item in scope.sources}
        snapshots = {item.kb_id: item for item in scope.snapshot.knowledge_bases}
        if document_lineages:
            if not {item.kb_id for item in document_lineages} <= sources.keys():
                raise ExecutionScopeViolation("MULTI_KB_EVIDENCE_SCOPE_MISMATCH")
            provenance = tuple(
                {
                    item.provenance_hash: item
                    for item in (
                        SourceProvenance(
                            source_kind="vector_index",
                            source_id=sources[lineage.kb_id],
                            source_version=f"kb-release:{lineage.kb_release_id}",
                            release_id=context.control.binding.runtime_ref.release_id,
                            snapshot_id=lineage.content_version_id,
                            index_version=(
                                lineage.document_index_version_id
                                if lineage.source_kind == "chunk"
                                else lineage.table_fact_index_version_id
                            ),
                            document_id=lineage.document_id,
                            connector_id="legacy-knowledge_search-connector",
                            connector_version="v1",
                            data_profile_id=context.control.binding.runtime_ref.runtime_data_profile_id,
                            data_profile_version=context.control.binding.runtime_ref.runtime_data_profile_version,
                            retrieved_at=legacy.completed_at or batch_completed_at,
                        )
                        for lineage in document_lineages
                    )
                }.values()
            )
        else:
            provenance = tuple(
                SourceProvenance(
                    source_kind="vector_index",
                    source_id=source.source_id,
                    source_version=f"kb-release:{snapshots[source.kb_id].release_id}",
                    release_id=context.control.binding.runtime_ref.release_id,
                    snapshot_id=snapshots[source.kb_id].content_version_id,
                    index_version=snapshots[source.kb_id].document_index_version_id,
                    connector_id="legacy-knowledge_search-connector",
                    connector_version="v1",
                    data_profile_id=context.control.binding.runtime_ref.runtime_data_profile_id,
                    data_profile_version=context.control.binding.runtime_ref.runtime_data_profile_version,
                    retrieved_at=legacy.completed_at or batch_completed_at,
                )
                for source in scope.sources
            )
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
        limitation_codes=tuple(
            sorted(
                set(legacy.limitation_codes)
                | set(
                    ("POLICY_FILTER_COUNTS_UNAVAILABLE",)
                    if context.control.binding.row_policy_refs
                    or context.control.binding.field_policy_refs
                    else ()
                )
            )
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
        "web_search": "public_web",
    }[tool_name]


def _payload_kind(tool_name: str) -> str:
    return {
        "business_lookup": "business_records.v1",
        "descriptive_analytics": "aggregate_metrics.v1",
        "knowledge_search": "document_excerpts.v1",
        "attachment_full_text_analysis": "attachment_chunk_facts.v1",
        "attachment_targeted_retrieval": "attachment_targeted_retrieval.v1",
        "report_generate": "aggregate_metrics.v1",
        "web_search": "public_web_results.v1",
    }[tool_name]


def _payload_kind_v2(tool_name: str) -> str:
    return {
        "external_news_read": "external_news_results.v1",
        "business_lookup": "business_records.v1",
        "descriptive_analytics": "analytics_data_view.v1",
        "knowledge_search": "document_excerpts.v1",
        "report_generate": "aggregate_metrics.v1",
        "web_search": "public_web_results.v1",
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
    if hasattr(payload, "results"):
        return len(payload.results)
    return 0


def _capability_for_tool(tool_name: str) -> str:
    return "report_generation" if tool_name == "report_generate" else tool_name


def _requirement_subject_refs(
    node: ExecutionNode,
    context: ToolExecutionContext | ToolExecutionContextV2,
) -> tuple[str, ...]:
    if node.tool_name == "external_news_read":
        return tuple(node.source_ids)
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


def _is_global_goal_denial(error_code: str | None) -> bool:
    return error_code in {
        "ACTOR_SCOPE_MISMATCH",
        "REQUEST_SCOPE_MISMATCH",
        "WORKSPACE_SCOPE_MISMATCH",
        "SCOPE_GRANT_EXPIRED",
        "SCOPE_GRANT_REVALIDATION_REQUIRED",
        "GOAL_EXECUTION_LINEAGE_MISMATCH",
        "EXECUTION_PLAN_HASH_MISMATCH",
        "EXECUTION_BINDING_HASH_MISMATCH",
    }


def _safe_code(value: str) -> str:
    return "_".join(value.upper().replace(":", " ").split())


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("execution clock must return a timezone-aware datetime")
    return value


def _monotonic_ms() -> int:
    return int(monotonic() * 1000)
