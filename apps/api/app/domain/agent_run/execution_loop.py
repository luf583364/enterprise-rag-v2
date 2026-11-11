"""Frozen Execution loop contracts, not a registered planner or runtime.

Candidates carry no authority. Existing Plan/Batch/Grant validators still apply
to every dispatch; a loop receipt preserves child plans instead of forging a
single root BatchV2. No model purpose or data egress is enabled by these DTOs.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal, Protocol

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.budget import (
    ExecutionBudgetController,
    ExecutionBudgetSnapshot,
    ExecutionCancellation,
)
from app.domain.agent_run.execution_result import (
    PlanRef,
    RequestRef,
    ScopeGrantRef,
    ToolResultStatus,
)
from app.domain.agent_run.execution_result_v2 import ExecutionResultBatchV2
from app.domain.agent_run.planning import MAX_EXECUTION_CALLS, AgentExecutionBudget
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.analytics.semantic_refs import DimensionRefV2, MetricRefV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

PLANNING_MODEL_PURPOSE = "analysis_planning"
EXECUTION_LOOP_FEATURE_FLAG = "FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1"
PLANNING_METRIC_IDS = frozenset({"sales_amount_total", "sales_order_count"})
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class ExecutionPlanningErrorV1(RuntimeError):
    """Payload-free planner failure shared through the Execution port."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class _LoopArtifact(ContractModel):
    schema_version: str
    artifact_id: ContractId
    revision: Literal[1] = 1

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.artifact_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=canonical_sha256(self),
        )


class _WholeMonthWindow(ContractModel):
    period_start: date
    period_end_exclusive: date

    @field_validator("period_start", "period_end_exclusive", mode="before")
    @classmethod
    def _date_only(cls, value: object) -> object:
        if (
            not isinstance(value, (date, str))
            or isinstance(value, datetime)
            or isinstance(value, str)
            and len(value) != 10
        ):
            raise ValueError("window boundaries must be calendar dates")
        return value

    @model_validator(mode="after")
    def _whole_month_window(self) -> "_WholeMonthWindow":
        if (
            self.period_start >= self.period_end_exclusive
            or self.period_start.day != 1
            or self.period_end_exclusive.day != 1
        ):
            raise ValueError("requires an ordered whole-month window")
        return self


class GovernedQueryCandidateV1(_WholeMonthWindow):
    """Untrusted logical selection; registry/scope resolution is server-owned."""

    candidate_id: ContractId
    operation: Literal["aggregate", "timeseries"]
    metric_ref: MetricRefV2
    dimension_ref: DimensionRefV2


class ExecutionStepProposalV1(_LoopArtifact):
    schema_version: Literal["execution-step-proposal.v1"] = "execution-step-proposal.v1"
    step_index: int = Field(ge=1, le=MAX_EXECUTION_CALLS)
    action: Literal["execute", "finish", "clarify"]
    observation_refs: tuple[VersionedArtifactRefV1, ...] = Field(default=(), max_length=64)
    queries: tuple[GovernedQueryCandidateV1, ...] = Field(default=(), max_length=64)
    missing_slots: tuple[Literal["metric", "time_scope", "comparison_baseline"], ...] = ()

    @model_validator(mode="after")
    def _only_next_step(self) -> "ExecutionStepProposalV1":
        _refs(self.observation_refs, "safe-tool-observation.v1")
        if (self.step_index == 1) != (not self.observation_refs):
            raise ValueError("later proposals must identify the observations actually presented")
        if (self.action == "execute") != bool(self.queries):
            raise ValueError("only execute proposals may carry queries, and require them")
        if (self.action == "clarify") != bool(self.missing_slots):
            raise ValueError("only clarify proposals carry required missing slots")
        _unique(tuple(q.candidate_id for q in self.queries))
        _unique(self.missing_slots)
        return self


class ObservationMetricPointV1(_WholeMonthWindow):
    metric_ref: MetricRefV2
    value_decimal: Decimal | None
    unit_code: NonEmptyStr

    @field_validator("value_decimal", mode="before")
    @classmethod
    def _exact_value(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError("observation values must not use float")
        return value

    @field_validator("value_decimal")
    @classmethod
    def _finite_value(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and not value.is_finite():
            raise ValueError("observation values must be finite")
        return value


class SafeToolObservationV1(_LoopArtifact):
    """Server projection, not Evidence; synthetic labels are not egress permits."""

    schema_version: Literal["safe-tool-observation.v1"] = "safe-tool-observation.v1"
    model_purpose: Literal["analysis_planning"] = PLANNING_MODEL_PURPOSE
    step_index: int = Field(ge=1, le=MAX_EXECUTION_CALLS)
    result_ref: VersionedArtifactRefV1
    status: ToolResultStatus
    data_origin: Literal["synthetic", "governed_business"]
    points: tuple[ObservationMetricPointV1, ...] = Field(default=(), max_length=120)

    @model_validator(mode="after")
    def _no_business_value_egress(self) -> "SafeToolObservationV1":
        _refs((self.result_ref,), "tool-result.v2")
        if self.data_origin == "governed_business" and self.points:
            raise ValueError("business observations cannot carry values under the V1 contract")
        if self.status != "ok" and self.points:
            raise ValueError("only successful observations may carry points")
        _unique(
            tuple(
                (
                    p.metric_ref.metric_id,
                    p.metric_ref.definition_version,
                    p.period_start,
                    p.period_end_exclusive,
                )
                for p in self.points
            )
        )
        return self


class BusinessPlanningObservationV1(ContractModel):
    """Local-only model projection, separate from the value-free Loop V1 artifact.

    This transient DTO is neither Evidence nor permission to call a model.
    Physical result identifiers and source metadata remain on the server.
    """

    schema_version: Literal["business-planning-observation.v1"] = "business-planning-observation.v1"
    observation_ref: VersionedArtifactRefV1
    result_hash: Sha256
    status: ToolResultStatus
    points: tuple[ObservationMetricPointV1, ...] = Field(default=(), max_length=120)

    @model_validator(mode="after")
    def _approved_shape(self) -> "BusinessPlanningObservationV1":
        _refs((self.observation_ref,), "safe-tool-observation.v1")
        if self.status != "ok" and self.points:
            raise ValueError("only successful results carry business planning points")
        if any(p.metric_ref.metric_id not in PLANNING_METRIC_IDS for p in self.points):
            raise ValueError("unsupported business planning metric")
        _unique(tuple((p.metric_ref, p.period_start, p.period_end_exclusive) for p in self.points))
        return self


class ExecutionLoopAnchorV1(_LoopArtifact):
    schema_version: Literal["execution-loop-anchor.v1"] = "execution-loop-anchor.v1"
    request_ref: RequestRef
    root_plan_ref: PlanRef
    directive_ref: VersionedArtifactRefV1
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    execution_budget: AgentExecutionBudget
    max_model_steps: int = Field(ge=1, le=MAX_EXECUTION_CALLS)
    max_parallel_tools: int = Field(ge=1, le=MAX_EXECUTION_CALLS)
    max_evidence_replans: Literal[0, 1]
    started_at: datetime
    deadline_at: datetime

    @model_validator(mode="after")
    def _server_limits(self) -> "ExecutionLoopAnchorV1":
        _refs((self.directive_ref,), "analysis-directive.v2")
        for value in (self.started_at, self.deadline_at):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("loop times must be timezone-aware")
        if (
            not self.scope_grant_ref.issued_at <= self.started_at < self.deadline_at
            or self.deadline_at > self.scope_grant_ref.expires_at
            or self.deadline_at - self.started_at
            > timedelta(milliseconds=self.execution_budget.max_elapsed_ms)
        ):
            raise ValueError("loop deadline exceeds its original grant or budget")
        if self.max_parallel_tools > self.execution_budget.max_calls:
            raise ValueError("parallel limit exceeds total tool call budget")
        return self


class ExecutionLoopBudgetSnapshotV1(ContractModel):
    execution: ExecutionBudgetSnapshot
    model_steps_used: int = Field(ge=0)
    evidence_replans_used: int = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _counts_are_closed(self) -> "ExecutionLoopBudgetSnapshotV1":
        value = self.execution
        if (
            value.total_calls < 0
            or value.elapsed_ms < 0
            or any(count < 0 for count in value.calls_by_tool.values())
            or sum(value.calls_by_tool.values()) != value.total_calls
            or value.state not in {"active", "limited", "cancelled"}
        ):
            raise ValueError("loop budget snapshot has inconsistent counters")
        return self


class ExecutionPlannerRequestV1(ContractModel):
    """Execution-owned input; refs are resolved through existing authorization."""

    schema_version: Literal["execution-planner-request.v1"] = "execution-planner-request.v1"
    model_purpose: Literal["analysis_planning"] = PLANNING_MODEL_PURPOSE
    anchor_ref: VersionedArtifactRefV1
    directive_ref: VersionedArtifactRefV1
    catalog_entry_refs: tuple[VersionedArtifactRefV1, ...] = Field(default=(), max_length=64)
    step_index: int = Field(ge=1, le=MAX_EXECUTION_CALLS)
    observations: tuple[SafeToolObservationV1, ...] = Field(default=(), max_length=64)
    budget: ExecutionLoopBudgetSnapshotV1

    @model_validator(mode="after")
    def _actual_previous_observations(self) -> "ExecutionPlannerRequestV1":
        _refs((self.anchor_ref,), "execution-loop-anchor.v1")
        _refs((self.directive_ref,), "analysis-directive.v2")
        _refs(self.catalog_entry_refs, "governed-analytics-query-catalog-entry.v1")
        _refs(tuple(o.to_ref() for o in self.observations), "safe-tool-observation.v1")
        if (self.step_index == 1) != (not self.observations):
            raise ValueError("planner requires observations after the first step")
        if self.observations and (
            max(o.step_index for o in self.observations) != self.step_index - 1
            or any(o.step_index >= self.step_index for o in self.observations)
        ):
            raise ValueError("planner observations must include the latest completed step")
        if self.budget.execution.state != "active":
            raise ValueError("terminal budget cannot start another planner request")
        return self


class ExecutionStepReceiptV1(_LoopArtifact):
    schema_version: Literal["execution-step-receipt.v1"] = "execution-step-receipt.v1"
    step_index: int = Field(ge=1, le=MAX_EXECUTION_CALLS)
    proposal_ref: VersionedArtifactRefV1
    plan_ref: PlanRef
    batch_ref: VersionedArtifactRefV1
    request_ref: RequestRef
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    query_fingerprints: tuple[Sha256, ...] = Field(min_length=1, max_length=64)
    status: Literal["executed", "reused", "failed", "cancelled", "denied"]
    reused_step_index: int | None = Field(default=None, ge=1)
    budget: ExecutionLoopBudgetSnapshotV1

    @model_validator(mode="after")
    def _step_refs(self) -> "ExecutionStepReceiptV1":
        _refs((self.proposal_ref,), "execution-step-proposal.v1")
        _refs((self.batch_ref,), "execution-result-batch.v2")
        _unique(self.query_fingerprints)
        if (self.status == "reused") != (self.reused_step_index is not None):
            raise ValueError("only reused steps require an original step index")
        return self


class ExecutionLoopReceiptV1(_LoopArtifact):
    schema_version: Literal["execution-loop-receipt.v1"] = "execution-loop-receipt.v1"
    anchor: ExecutionLoopAnchorV1
    steps: tuple[ExecutionStepReceiptV1, ...] = Field(default=(), max_length=64)
    budget: ExecutionLoopBudgetSnapshotV1
    stop_reason: Literal[
        "completed",
        "clarification_required",
        "no_authorized_tools",
        "budget_exhausted",
        "cancelled",
        "authorization_revoked",
        "no_progress",
        "planner_unavailable",
        "invalid_proposal",
        "tool_failed",
    ]

    @model_validator(mode="after")
    def _one_scope_and_cumulative_budget(self) -> "ExecutionLoopReceiptV1":
        previous: ExecutionLoopBudgetSnapshotV1 | None = None
        _unique(tuple(s.artifact_id for s in self.steps))
        for index, step in enumerate(self.steps, 1):
            if previous is not None and previous.execution.state != "active":
                raise ValueError("terminal budget cannot start another step")
            if (
                step.step_index != index
                or step.request_ref != self.anchor.request_ref
                or step.scope_grant_ref != self.anchor.scope_grant_ref
                or step.runtime_lineage_ref != self.anchor.runtime_lineage_ref
                or _route(step.plan_ref) != _route(self.anchor.root_plan_ref)
            ):
                raise ValueError("step order, request, grant or runtime escaped the root anchor")
            _budget(self.anchor, step.budget, previous)
            if step.budget.model_steps_used < index:
                raise ValueError("each proposed step consumes a model step")
            if step.status == "reused":
                original_index = step.reused_step_index
                if original_index is None or original_index >= index:
                    raise ValueError("reuse must identify an earlier executed step")
                original = self.steps[original_index - 1]
                if (
                    original.status != "executed"
                    or step.plan_ref != original.plan_ref
                    or step.batch_ref != original.batch_ref
                    or step.query_fingerprints != original.query_fingerprints
                    or step.budget.execution.total_calls
                    != (previous.execution.total_calls if previous else 0)
                ):
                    raise ValueError("reuse changed query identity or spent another tool call")
            previous = step.budget
        _budget(self.anchor, self.budget, previous)
        if self.budget.execution.total_calls != (previous.execution.total_calls if previous else 0):
            raise ValueError("final budget includes tool calls missing from step receipts")
        if self.budget.execution.state != "active" and self.stop_reason in {
            "completed",
            "clarification_required",
        }:
            raise ValueError("terminal budget cannot report successful completion")
        return self


class ExecutionStepPlannerV1(Protocol):
    def propose_next(
        self,
        request: ExecutionPlannerRequestV1,
        *,
        cancellation: ExecutionCancellation,
    ) -> ExecutionStepProposalV1: ...


class ExecutionLoopBudgetPortV1(Protocol):
    """One instance for all steps and Delta; the existing controller owns calls."""

    @property
    def execution(self) -> ExecutionBudgetController: ...

    def reserve_model_step(self) -> None: ...

    def remaining_elapsed_ms(self) -> int: ...

    def snapshot(self) -> ExecutionLoopBudgetSnapshotV1: ...


def require_planner_response(
    request: ExecutionPlannerRequestV1,
    proposal: ExecutionStepProposalV1,
) -> None:
    if proposal.step_index != request.step_index or proposal.observation_refs != tuple(
        o.to_ref() for o in request.observations
    ):
        raise ValueError("proposal does not match the observations actually presented")


def require_step_batch(
    step: ExecutionStepReceiptV1,
    batch: ExecutionResultBatchV2,
    *,
    previous_budget: ExecutionLoopBudgetSnapshotV1 | None = None,
) -> None:
    """Resolve then validate original child identity; never rewrite plan_ref."""
    batch = ExecutionResultBatchV2.model_validate(batch.model_dump())
    expected = VersionedArtifactRefV1(
        artifact_id=batch.batch_id,
        artifact_schema_version=batch.schema_version,
        revision=batch.revision,
        artifact_hash=batch.batch_hash,
    )
    if (
        step.batch_ref != expected
        or step.plan_ref != batch.plan_ref
        or step.request_ref != batch.request_ref
        or step.scope_grant_ref != batch.scope_grant_ref
        or step.runtime_lineage_ref != batch.runtime_lineage_ref
        or step.status in {"executed", "reused"}
        and batch.status != "completed"
    ):
        raise ValueError("step receipt does not match its exact child batch")
    if (step.step_index == 1) != (previous_budget is None):
        raise ValueError("later batch checks require the previous cumulative budget")
    used_calls = step.budget.execution.total_calls - (
        previous_budget.execution.total_calls if previous_budget is not None else 0
    )
    expected_calls = 0 if step.status == "reused" else batch.budget_usage.used_calls
    if used_calls != expected_calls:
        raise ValueError("cumulative call delta does not match actual child dispatch usage")


def _route(plan: PlanRef) -> tuple[str, int, str]:
    return plan.route_plan_id, plan.route_plan_revision, plan.route_plan_hash


def _unique(values: tuple) -> None:
    if len(values) != len(set(values)):
        raise ValueError("loop identities must be unique")


def _refs(values: tuple[VersionedArtifactRefV1, ...], schema: str) -> None:
    _unique(tuple(ref.artifact_id for ref in values))
    if any(ref.artifact_schema_version != schema for ref in values):
        raise ValueError("loop artifact reference has an unexpected schema")


def _budget(
    anchor: ExecutionLoopAnchorV1,
    current: ExecutionLoopBudgetSnapshotV1,
    previous: ExecutionLoopBudgetSnapshotV1 | None,
) -> None:
    limits, used = anchor.execution_budget, current.execution
    deadline_ms = (anchor.deadline_at - anchor.started_at) // timedelta(milliseconds=1)
    if (
        used.total_calls > limits.max_calls
        or used.state == "active"
        and used.elapsed_ms >= deadline_ms
        or current.model_steps_used > anchor.max_model_steps
        or current.evidence_replans_used > anchor.max_evidence_replans
        or any(
            count > limits.max_calls_by_tool.get(tool, limits.max_calls)
            for tool, count in used.calls_by_tool.items()
        )
    ):
        raise ValueError("loop exhausted the original shared budget")
    if previous is not None and (
        used.total_calls < previous.execution.total_calls
        or used.elapsed_ms < previous.execution.elapsed_ms
        or current.model_steps_used < previous.model_steps_used
        or current.evidence_replans_used < previous.evidence_replans_used
        or any(
            used.calls_by_tool.get(tool, 0) < count
            for tool, count in previous.execution.calls_by_tool.items()
        )
    ):
        raise ValueError("loop cumulative budget cannot reset between steps")
    if (
        previous is not None
        and previous.execution.state != "active"
        and (
            used.total_calls != previous.execution.total_calls
            or current.model_steps_used != previous.model_steps_used
            or current.evidence_replans_used != previous.evidence_replans_used
            or used.state != previous.execution.state
        )
    ):
        raise ValueError("terminal budget cannot reserve calls or become active again")
