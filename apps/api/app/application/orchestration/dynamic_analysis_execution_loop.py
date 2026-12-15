"""Execution-owned result-driven loop; no Evidence, analysis, delivery or SQL here."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from uuid import uuid4

import anyio

from app.application.execution.agent_tools import ToolExecutionContextV2
from app.application.orchestration.artifact_resolver import BoundArtifactResolverV3
from app.application.execution.execution_loop_budget import ExecutionLoopBudgetV1
from app.domain.agent_run.artifact_schema_versions import (
    EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION,
)
from app.domain.agent_run.state_v3 import EXECUTION_PLAN_V1_SCHEMA_VERSION
from app.application.orchestration.orchestration_runtime import (
    ExecutionRunOptions,
    OrchestrationRuntimeV2,
)
from app.domain.agent_run.budget import BudgetExceededError, ExecutionCancellation
from app.domain.agent_run.execution_loop import (
    ExecutionLoopAnchorV1,
    ExecutionLoopReceiptV1,
    ExecutionPlannerRequestV1,
    ExecutionPlanningErrorV1,
    ExecutionStepPlannerV1,
    ExecutionStepProposalV1,
    ExecutionStepReceiptV1,
    SafeToolObservationV1,
    require_planner_response,
    require_step_batch,
)
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.execution_result_v2 import (
    EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
    ExecutionResultBatchV2,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.query_envelope import ContractModel


@dataclass(frozen=True)
class PreparedExecutionStepV1:
    """A server compiler's current step, never a future model-authored DAG."""

    plan: ExecutionPlan
    context: ToolExecutionContextV2
    node_inputs: Mapping[str, ContractModel]
    node_contexts: Mapping[str, ToolExecutionContextV2] | None = None


@dataclass(frozen=True)
class DynamicExecutionOutcomeV1:
    receipt: ExecutionLoopReceiptV1
    receipt_ref: VersionedArtifactRefV1
    # Exact originals stay available for the separately governed Evidence handoff.
    step_artifacts: tuple[tuple[VersionedArtifactRefV1, ...], ...]


class DynamicAnalysisExecutionLoopV1:
    def __init__(
        self,
        *,
        anchor: ExecutionLoopAnchorV1,
        artifacts: BoundArtifactResolverV3,
        planner: ExecutionStepPlannerV1,
        budget: ExecutionLoopBudgetV1,
        runtime: OrchestrationRuntimeV2,
        compile_step: Callable[[ExecutionStepProposalV1], PreparedExecutionStepV1],
        validate_step: Callable[
            [PreparedExecutionStepV1, ExecutionStepProposalV1], tuple[str, ...]
        ],
        observe: Callable[..., SafeToolObservationV1],
        authorize: Callable[[], None],
        catalog_entry_refs: tuple[VersionedArtifactRefV1, ...],
    ) -> None:
        self._anchor = ExecutionLoopAnchorV1.model_validate(anchor.model_dump())
        self._artifacts = artifacts
        self._anchor_ref = artifacts.put("execution-loop-anchor.v1", self._anchor)
        self._planner, self._budget, self._runtime = planner, budget, runtime
        self._compile, self._observe, self._authorize = compile_step, observe, authorize
        self._validate_step = validate_step
        self._catalog = catalog_entry_refs
        self._started = False

    async def run(self, *, cancellation: ExecutionCancellation) -> DynamicExecutionOutcomeV1:
        if self._started:
            raise ValueError("an execution loop cannot be restarted or run concurrently")
        self._budget.require_anchor(self._anchor, cancellation)
        self._started = True
        initial = self._budget.snapshot()
        if (
            initial.execution.total_calls
            or initial.model_steps_used
            or initial.evidence_replans_used
        ):
            raise ValueError("a new loop requires its original unused run budget")
        steps: list[ExecutionStepReceiptV1] = []
        step_artifacts: list[tuple[VersionedArtifactRefV1, ...]] = []
        observations: list[SafeToolObservationV1] = []
        executed: dict[tuple[str, ...], tuple[ExecutionStepReceiptV1, ExecutionResultBatchV2]] = {}
        seen_queries: set[str] = set()

        def finish(reason: str) -> DynamicExecutionOutcomeV1:
            value = self._budget.snapshot()
            if cancellation.is_cancelled:
                reason = "cancelled"
            elif value.execution.state != "active":
                reason = "budget_exhausted"
            receipt = ExecutionLoopReceiptV1(
                artifact_id="execution-loop:" + uuid4().hex,
                anchor=self._anchor,
                steps=tuple(steps),
                budget=value,
                stop_reason=reason,
            )
            ref = self._artifacts.put("execution-loop-receipt.v1", receipt)
            return DynamicExecutionOutcomeV1(receipt, ref, tuple(step_artifacts))

        try:
            while True:
                if cancellation.is_cancelled:
                    return finish("cancelled")
                if self._budget.remaining_elapsed_ms() <= 0:
                    return finish("budget_exhausted")
                try:
                    self._authorize()
                except PermissionError:
                    return finish("authorization_revoked")
                request = ExecutionPlannerRequestV1(
                    anchor_ref=self._anchor_ref,
                    directive_ref=self._anchor.directive_ref,
                    catalog_entry_refs=self._catalog,
                    step_index=len(steps) + 1,
                    observations=tuple(observations),
                    budget=self._budget.snapshot(),
                )
                try:
                    # Keep the existing request model scope while allowing transport cancellation.
                    proposal = await self._propose_next(request, cancellation)
                    proposal = ExecutionStepProposalV1.model_validate(proposal.model_dump())
                    require_planner_response(request, proposal)
                except BudgetExceededError:
                    return finish("budget_exhausted")
                except ExecutionPlanningErrorV1 as exc:
                    reason = {
                        "DYNAMIC_PLANNER_CANCELLED": "cancelled",
                        "DYNAMIC_PLANNER_BUDGET_EXHAUSTED": "budget_exhausted",
                        "DYNAMIC_PLANNER_INPUT_INVALID": "invalid_proposal",
                        "DYNAMIC_PLANNER_RESPONSE_INVALID": "invalid_proposal",
                    }.get(exc.code, "planner_unavailable")
                    return finish(reason)
                except ValueError:
                    return finish("invalid_proposal")
                if cancellation.is_cancelled:
                    return finish("cancelled")
                if self._budget.remaining_elapsed_ms() <= 0:
                    return finish("budget_exhausted")
                proposal_ref = self._artifacts.put("execution-step-proposal.v1", proposal)
                try:
                    # Recheck after the model wait and before compilation, dispatch or reuse.
                    self._authorize()
                except PermissionError:
                    return finish("authorization_revoked")
                if proposal.action != "execute":
                    return finish(
                        "completed" if proposal.action == "finish" else "clarification_required"
                    )
                try:
                    prepared = self._compile(proposal)
                    fingerprints = self._require_prepared(prepared, proposal)
                except PermissionError:
                    return finish("authorization_revoked")
                except ValueError:
                    return finish("invalid_proposal")
                previous = steps[-1].budget if steps else None
                if fingerprints in executed:
                    original, batch = executed[fingerprints]
                    step = ExecutionStepReceiptV1(
                        artifact_id="execution-step:" + uuid4().hex,
                        step_index=request.step_index,
                        proposal_ref=proposal_ref,
                        plan_ref=original.plan_ref,
                        batch_ref=original.batch_ref,
                        request_ref=self._anchor.request_ref,
                        scope_grant_ref=self._anchor.scope_grant_ref,
                        runtime_lineage_ref=self._anchor.runtime_lineage_ref,
                        query_fingerprints=fingerprints,
                        status="reused",
                        reused_step_index=original.step_index,
                        budget=self._budget.snapshot(),
                    )
                    require_step_batch(step, batch, previous_budget=previous)
                    self._artifacts.put("execution-step-receipt.v1", step)
                    steps.append(step)
                    # Do not invent a newer Observation for an old physical ToolResult.
                    return finish("no_progress")
                if seen_queries.intersection(fingerprints):
                    return finish("no_progress")
                refs = self._store_prepared(prepared)
                options = ExecutionRunOptions(
                    idempotency_key=f"dynamic:{self._anchor_ref.artifact_hash}:{request.step_index}",
                    expected_plan_revision=prepared.plan.revision,
                    execution_round=1,
                    superstep=request.step_index - 1,
                )
                batch = await self._runtime.execute_v2(
                    prepared.plan,
                    prepared.context,
                    options,
                    prepared.node_inputs,
                    self._anchor.runtime_lineage_ref,
                    cancellation=cancellation,
                    loop_budget=self._budget,
                    **(
                        {"node_contexts": prepared.node_contexts}
                        if prepared.node_contexts is not None
                        else {}
                    ),
                )
                batch_ref = self._artifacts.put(EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION, batch)
                status = (
                    "executed"
                    if batch.status == "completed"
                    else ("cancelled" if cancellation.is_cancelled else "failed")
                )
                step = ExecutionStepReceiptV1(
                    artifact_id="execution-step:" + uuid4().hex,
                    step_index=request.step_index,
                    proposal_ref=proposal_ref,
                    plan_ref=batch.plan_ref,
                    batch_ref=batch_ref,
                    request_ref=self._anchor.request_ref,
                    scope_grant_ref=self._anchor.scope_grant_ref,
                    runtime_lineage_ref=self._anchor.runtime_lineage_ref,
                    query_fingerprints=fingerprints,
                    status=status,
                    budget=self._budget.snapshot(),
                )
                require_step_batch(step, batch, previous_budget=previous)
                self._artifacts.put("execution-step-receipt.v1", step)
                steps.append(step)
                step_artifacts.append((*refs, batch_ref, step.to_ref()))
                if status != "executed":
                    reason = (
                        "authorization_revoked"
                        if any(r.status == "denied" for r in batch.results)
                        else "tool_failed"
                    )
                    return finish(reason)
                executed[fingerprints] = (step, batch)
                seen_queries.update(fingerprints)
                for result in batch.results:
                    observation = self._observe(result, step_index=request.step_index)
                    if (
                        observation.result_ref != result.to_ref()
                        or observation.step_index != request.step_index
                    ):
                        raise ValueError(
                            "observation does not describe its actual completed tool result"
                        )
                    self._artifacts.put("safe-tool-observation.v1", observation)
                    observations.append(observation)
        except BaseException:
            # Never fabricate a receipt if validation fails after a physical dispatch.
            cancellation.cancel("EXECUTION_CANCELLED")
            raise

    async def _propose_next(
        self,
        request: ExecutionPlannerRequestV1,
        cancellation: ExecutionCancellation,
    ) -> ExecutionStepProposalV1:
        # Provider timeouts are not the authority for the enclosing run's lifetime.
        task = asyncio.create_task(
            anyio.to_thread.run_sync(
                partial(self._planner.propose_next, request, cancellation=cancellation),
                abandon_on_cancel=True,
            )
        )
        loop = asyncio.get_running_loop()
        unregister = cancellation.register_cancel_callback(
            lambda: loop.call_soon_threadsafe(task.cancel)
        )
        deadline = asyncio.timeout(self._budget.remaining_elapsed_ms() / 1000)
        try:
            async with deadline:
                return await task
        except asyncio.CancelledError:
            if cancellation.is_cancelled:
                raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_CANCELLED") from None
            raise
        except TimeoutError:
            if not deadline.expired():
                raise
            self._budget.execution.limit("ELAPSED_BUDGET_EXHAUSTED")
            raise ExecutionPlanningErrorV1("DYNAMIC_PLANNER_BUDGET_EXHAUSTED") from None
        finally:
            unregister()

    def _require_prepared(
        self,
        prepared: PreparedExecutionStepV1,
        proposal: ExecutionStepProposalV1,
    ) -> tuple[str, ...]:
        plan, context, anchor = prepared.plan, prepared.context, self._anchor
        binding = context.control.binding
        if (
            plan != context.control.plan
            or binding.request_ref != anchor.request_ref
            or binding.scope_grant_ref != anchor.scope_grant_ref
            or binding.runtime_ref != anchor.runtime_lineage_ref
            or (
                binding.plan_ref.route_plan_id,
                binding.plan_ref.route_plan_revision,
                binding.plan_ref.route_plan_hash,
            )
            != (
                anchor.root_plan_ref.route_plan_id,
                anchor.root_plan_ref.route_plan_revision,
                anchor.root_plan_ref.route_plan_hash,
            )
            or tuple(prepared.node_inputs) != tuple(node.node_id for node in plan.nodes)
        ):
            raise ValueError("compiled step changed its original request, scope or current queries")
        fingerprints = self._validate_step(prepared, proposal)
        if len(fingerprints) != len(plan.nodes) or any(
            len(value) != 64 or any(char not in "0123456789abcdef" for char in value)
            for value in fingerprints
        ):
            raise ValueError("compiled step requires one exact physical fingerprint per tool call")
        if len(set(fingerprints)) != len(fingerprints):
            raise ValueError("a step cannot dispatch the same physical query twice")
        return tuple(fingerprints)

    def _store_prepared(
        self, prepared: PreparedExecutionStepV1
    ) -> tuple[VersionedArtifactRefV1, ...]:
        return (
            self._artifacts.put(EXECUTION_PLAN_V1_SCHEMA_VERSION, prepared.plan),
            *(
                self._artifacts.put(EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION, context.control)
                for context in (
                    prepared.node_contexts.values()
                    if prepared.node_contexts is not None
                    else (prepared.context,)
                )
            ),
            *(
                self._artifacts.put(value.schema_version, value)
                for value in prepared.node_inputs.values()
            ),
        )
