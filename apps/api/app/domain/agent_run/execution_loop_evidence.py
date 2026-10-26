"""Closed original-source handoff for the approved analytics Evidence adapter."""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING, Literal

from pydantic import Field, model_validator

from app.domain.agent_run.execution_result import PlanRef, RequestRef, ScopeGrantRef
from app.domain.agent_run.governed_analytics_query_spec import GovernedAnalyticsQuerySpecV2
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.analysis_directive_v2 import (
    AnalysisDirectiveRefV2,
    AnalysisDirectiveV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel

EXECUTION_LOOP_EVIDENCE_INPUT_V1_SCHEMA_VERSION = "execution-loop-evidence-input.v1"
LOOP_QUERY_SPEC_WINDOW_FIELDS_V1 = frozenset(
    {
        "spec_id",
        "revision",
        "parent_spec_ref",
        "content_hash",
        "parameter_bindings_ref",
        "parameters_hash",
        "period_start",
        "period_end_exclusive",
    }
)

if TYPE_CHECKING:
    from app.domain.agent_run.execution_loop import ExecutionLoopReceiptV1


class ExecutionLoopEvidenceNodeBindingV1(ContractModel):
    node_id: ContractId
    execution_input_ref: VersionedArtifactRefV1
    query_spec_ref: VersionedArtifactRefV1
    control_context_ref: VersionedArtifactRefV1

    @model_validator(mode="after")
    def _schemas_are_exact(self) -> "ExecutionLoopEvidenceNodeBindingV1":
        for ref, schema in (
            (self.execution_input_ref, "governed-analytics-execution-input.v2"),
            (self.query_spec_ref, "governed-analytics-query-spec.v2"),
            (self.control_context_ref, "execution-control-context.v2"),
        ):
            if ref.artifact_schema_version != schema:
                raise ValueError("node source reference schema mismatch")
        return self


class ExecutionLoopEvidenceChildBindingV1(ContractModel):
    step_receipt_ref: VersionedArtifactRefV1
    plan_ref: PlanRef
    batch_ref: VersionedArtifactRefV1
    node_bindings: tuple[ExecutionLoopEvidenceNodeBindingV1, ...] = Field(
        min_length=1, max_length=64
    )
    reused_step_receipt_refs: tuple[VersionedArtifactRefV1, ...] = Field(default=(), max_length=64)

    @model_validator(mode="after")
    def _child_sources_are_unique(self) -> "ExecutionLoopEvidenceChildBindingV1":
        if (
            self.step_receipt_ref.artifact_schema_version != "execution-step-receipt.v1"
            or self.batch_ref.artifact_schema_version != "execution-result-batch.v2"
            or any(
                ref.artifact_schema_version != "execution-step-receipt.v1"
                for ref in self.reused_step_receipt_refs
            )
        ):
            raise ValueError("child receipt or Batch reference schema mismatch")
        groups = (
            tuple(node.node_id for node in self.node_bindings),
            tuple(node.execution_input_ref.ref_hash for node in self.node_bindings),
            tuple(node.query_spec_ref.ref_hash for node in self.node_bindings),
            tuple(node.control_context_ref.ref_hash for node in self.node_bindings),
            tuple(ref.ref_hash for ref in (self.step_receipt_ref, *self.reused_step_receipt_refs)),
        )
        if any(len(values) != len(set(values)) for values in groups):
            raise ValueError("child sources must be unique")
        return self


class ExecutionLoopEvidenceInputV1(ContractModel):
    schema_version: Literal[EXECUTION_LOOP_EVIDENCE_INPUT_V1_SCHEMA_VERSION] = (
        EXECUTION_LOOP_EVIDENCE_INPUT_V1_SCHEMA_VERSION
    )
    artifact_id: ContractId
    revision: Literal[1] = 1
    request_ref: RequestRef
    plan_ref: PlanRef
    execution_input_ref: VersionedArtifactRefV1
    root_query_spec_ref: VersionedArtifactRefV1
    directive_ref: AnalysisDirectiveRefV2
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    loop_receipt_ref: VersionedArtifactRefV1
    child_bindings: tuple[ExecutionLoopEvidenceChildBindingV1, ...] = Field(
        min_length=1, max_length=64
    )

    @model_validator(mode="after")
    def _root_and_child_shapes_are_closed(self) -> "ExecutionLoopEvidenceInputV1":
        for ref, schema in (
            (self.execution_input_ref, "governed-analytics-execution-input.v2"),
            (self.root_query_spec_ref, "governed-analytics-query-spec.v2"),
            (self.directive_ref, "analysis-directive.v2"),
            (self.loop_receipt_ref, "execution-loop-receipt.v1"),
        ):
            if ref.artifact_schema_version != schema:
                raise ValueError("root source reference schema mismatch")
        plan = self.plan_ref
        groups = (
            tuple(child.step_receipt_ref.ref_hash for child in self.child_bindings),
            tuple(child.batch_ref.ref_hash for child in self.child_bindings),
            tuple(canonical_sha256(child.plan_ref) for child in self.child_bindings),
            tuple(
                ref.ref_hash
                for child in self.child_bindings
                for ref in (child.step_receipt_ref, *child.reused_step_receipt_refs)
            ),
        )
        if any(len(values) != len(set(values)) for values in groups):
            raise ValueError("manifest actual sources must be unique")
        for child in self.child_bindings:
            ExecutionLoopEvidenceChildBindingV1.model_validate(child.model_dump())
            if (
                child.plan_ref.route_plan_id,
                child.plan_ref.route_plan_revision,
                child.plan_ref.route_plan_hash,
            ) != (
                plan.route_plan_id,
                plan.route_plan_revision,
                plan.route_plan_hash,
            ):
                raise ValueError("child source escaped the original RoutePlan")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.artifact_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=canonical_sha256(self),
        )


def require_manifest_receipt_v1(
    manifest: ExecutionLoopEvidenceInputV1,
    receipt: ExecutionLoopReceiptV1,
) -> None:
    """Every actual successful Step and every reuse retains its original identity."""
    from app.domain.agent_run.execution_loop import ExecutionLoopReceiptV1

    manifest = ExecutionLoopEvidenceInputV1.model_validate(manifest.model_dump())
    receipt = ExecutionLoopReceiptV1.model_validate(receipt.model_dump())
    anchor = receipt.anchor
    if (
        receipt.stop_reason != "completed"
        or not receipt.steps
        or any(step.status not in {"executed", "reused"} for step in receipt.steps)
    ):
        raise ValueError("only a completed successful loop can hand off Evidence sources")
    if (
        manifest.loop_receipt_ref != receipt.to_ref()
        or manifest.request_ref != anchor.request_ref
        or manifest.plan_ref != anchor.root_plan_ref
        or manifest.directive_ref.ref_hash != anchor.directive_ref.ref_hash
        or manifest.scope_grant_ref != anchor.scope_grant_ref
        or manifest.runtime_lineage_ref != anchor.runtime_lineage_ref
    ):
        raise ValueError("manifest must retain the exact original loop anchor and receipt")
    executed = tuple(step for step in receipt.steps if step.status == "executed")
    if len(manifest.child_bindings) != len(executed):
        raise ValueError("manifest must include every actual executed Step exactly once")
    for child, step in zip(manifest.child_bindings, executed, strict=True):
        aliases = tuple(
            value.to_ref()
            for value in receipt.steps
            if value.status == "reused" and value.reused_step_index == step.step_index
        )
        if (
            child.step_receipt_ref != step.to_ref()
            or child.plan_ref != step.plan_ref
            or child.batch_ref != step.batch_ref
            or child.reused_step_receipt_refs != aliases
        ):
            raise ValueError(
                "manifest changed actual Step order, source identity or reuse references"
            )


def require_same_loop_query_spec_v1(
    root_spec: GovernedAnalyticsQuerySpecV2,
    child_spec: GovernedAnalyticsQuerySpecV2,
) -> None:
    """Only artifact identity, bound parameter identity and a narrower month window may differ."""
    root = GovernedAnalyticsQuerySpecV2.model_validate(root_spec.model_dump())
    child = GovernedAnalyticsQuerySpecV2.model_validate(child_spec.model_dump())
    if root.model_dump(exclude=LOOP_QUERY_SPEC_WINDOW_FIELDS_V1) != child.model_dump(
        exclude=LOOP_QUERY_SPEC_WINDOW_FIELDS_V1
    ):
        raise ValueError("child QuerySpec changed the original governed source or semantics")
    boundaries = (
        root.period_start,
        root.period_end_exclusive,
        child.period_start,
        child.period_end_exclusive,
    )
    if any(type(value) is not date or value.day != 1 for value in boundaries) or not (
        root.period_start
        <= child.period_start
        < child.period_end_exclusive
        <= root.period_end_exclusive
    ):
        raise ValueError("child QuerySpec requires a whole-month window inside the original root")


def require_same_loop_query_scope_v1(
    root_spec: GovernedAnalyticsQuerySpecV2,
    child_spec: GovernedAnalyticsQuerySpecV2,
    *,
    directive: AnalysisDirectiveV2,
) -> None:
    require_same_loop_query_spec_v1(root_spec, child_spec)
    directive = AnalysisDirectiveV2.model_validate(directive.model_dump())
    root_spec.require_analysis_directive(directive)
    child_spec.require_analysis_directive(directive)
    try:
        start, end = (
            date.fromisoformat(value) for value in (directive.time_scope or "").split("/")
        )
        end_exclusive = end + timedelta(days=1)
    except (ValueError, OverflowError) as exc:
        raise ValueError("loop sources require the original explicit Directive time scope") from exc
    if not start <= child_spec.period_start < child_spec.period_end_exclusive <= end_exclusive:
        raise ValueError("child QuerySpec exceeds the original Directive time scope")
