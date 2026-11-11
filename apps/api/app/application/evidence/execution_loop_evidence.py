"""Seal real Execution sources; Evidence admission and calculations remain downstream."""

from __future__ import annotations

from datetime import datetime

from app.application.orchestration.artifact_resolver import BoundArtifactResolverV3
from app.application.orchestration.dynamic_analysis_execution_loop import DynamicExecutionOutcomeV1
from app.application.execution.execution_control_context import ExecutionControlContextV2
from app.application.execution.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
)
from app.application.execution.governed_analytics_execution_v2 import (
    governed_analytics_query_fingerprint_v1,
)
from app.domain.agent_run.execution_loop import (
    ExecutionLoopAnchorV1,
    ExecutionLoopReceiptV1,
    ExecutionStepProposalV1,
    ExecutionStepReceiptV1,
    require_step_batch,
)
from app.domain.agent_run.execution_loop_evidence import (
    ExecutionLoopEvidenceChildBindingV1,
    ExecutionLoopEvidenceInputV1,
    ExecutionLoopEvidenceNodeBindingV1,
    require_manifest_receipt_v1,
    require_same_loop_query_scope_v1,
)
from app.domain.agent_run.execution_plan import ExecutionPlan, validate_execution_plan_structure
from app.domain.agent_run.execution_result import PlanRef
from app.domain.agent_run.execution_result_v2 import (
    AnalyticsDataViewPayloadV1,
    ExecutionResultBatchV2,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1


def build_execution_loop_evidence_input_v1(
    *,
    outcome: DynamicExecutionOutcomeV1,
    anchor: ExecutionLoopAnchorV1,
    root_input: GovernedAnalyticsExecutionInputV2,
    artifacts: BoundArtifactResolverV3,
    artifact_id: str,
    checked_at: datetime,
) -> ExecutionLoopEvidenceInputV1:
    """Read exact request-owned originals, without granting Evidence access to Control."""
    anchor = ExecutionLoopAnchorV1.model_validate(anchor.model_dump())
    receipt = artifacts.resolve(
        outcome.receipt_ref,
        expected_kind="execution-loop-receipt.v1",
        expected_type=ExecutionLoopReceiptV1,
    )
    if (
        receipt != ExecutionLoopReceiptV1.model_validate(outcome.receipt.model_dump())
        or receipt.anchor != anchor
    ):
        raise ValueError("outcome receipt does not match its actual stored loop anchor")
    stored_anchor = artifacts.resolve(
        anchor.to_ref(),
        expected_kind="execution-loop-anchor.v1",
        expected_type=ExecutionLoopAnchorV1,
    )
    if stored_anchor != anchor:
        raise ValueError("loop anchor does not match its original artifact")
    if (
        receipt.stop_reason != "completed"
        or not receipt.steps
        or any(step.status not in {"executed", "reused"} for step in receipt.steps)
    ):
        raise ValueError("only a completed successful loop can hand off Evidence sources")
    root = artifacts.resolve(
        root_input.to_ref(),
        expected_kind="governed-analytics-execution-input.v2",
        expected_type=GovernedAnalyticsExecutionInputV2,
    )
    if root != GovernedAnalyticsExecutionInputV2.model_validate(root_input.model_dump()):
        raise ValueError("root input does not match its original artifact")
    grant, request = root.scope_grant, anchor.request_ref
    if (
        root.report_window is not None
        or root.analysis_directive.to_ref().ref_hash != anchor.directive_ref.ref_hash
        or root.scope_grant.to_execution_ref() != anchor.scope_grant_ref
        or root.runtime_lineage != anchor.runtime_lineage_ref
        or root.query_envelope_ref.artifact_hash != request.query_envelope_hash
        or (request.request_id, request.trace_id, request.actor_id, request.workspace)
        != (grant.request_id, grant.trace_id, grant.actor_id, grant.workspace)
        or (
            root.route_plan_ref.artifact_id,
            root.route_plan_ref.revision,
            root.route_plan_ref.artifact_hash,
        )
        != (
            anchor.root_plan_ref.route_plan_id,
            anchor.root_plan_ref.route_plan_revision,
            anchor.root_plan_ref.route_plan_hash,
        )
    ):
        raise ValueError("root input escaped its original request, scope, Directive or runtime")
    if (
        checked_at.tzinfo is None
        or checked_at.utcoffset() is None
        or not grant.issued_at <= checked_at < min(grant.expires_at, anchor.deadline_at)
        or grant.authorization_revalidate_at is not None
        and checked_at >= grant.authorization_revalidate_at
    ):
        raise ValueError("Evidence source handoff requires current authorization and loop deadline")
    artifacts.resolve(
        _plan_ref(anchor.root_plan_ref),
        expected_kind="execution-plan.v1",
        expected_type=ExecutionPlan,
    )
    executed = tuple(step for step in receipt.steps if step.status == "executed")
    if len(outcome.step_artifacts) != len(executed):
        raise ValueError("handoff must retain every actual executed Step source group")
    children = []
    seen_fingerprints: set[str] = set()
    for step, refs in zip(executed, outcome.step_artifacts, strict=True):
        children.append(
            _child_binding(
                step=step,
                refs=refs,
                receipt=receipt,
                root=root,
                artifacts=artifacts,
                checked_at=checked_at,
                seen_fingerprints=seen_fingerprints,
            )
        )
    manifest = ExecutionLoopEvidenceInputV1(
        artifact_id=artifact_id,
        request_ref=request,
        plan_ref=anchor.root_plan_ref,
        execution_input_ref=root.to_ref(),
        root_query_spec_ref=root.query_spec.to_ref(),
        directive_ref=root.analysis_directive.to_ref(),
        scope_grant_ref=anchor.scope_grant_ref,
        runtime_lineage_ref=anchor.runtime_lineage_ref,
        loop_receipt_ref=outcome.receipt_ref,
        child_bindings=tuple(children),
    )
    require_manifest_receipt_v1(manifest, receipt)
    # Reuse is not a second physical source, but still must close its actual cumulative budget.
    for index, step in enumerate(receipt.steps):
        batch = artifacts.resolve(
            step.batch_ref,
            expected_kind="execution-result-batch.v2",
            expected_type=ExecutionResultBatchV2,
        )
        require_step_batch(
            step, batch, previous_budget=receipt.steps[index - 1].budget if index else None
        )
        artifacts.resolve(
            step.to_ref(),
            expected_kind="execution-step-receipt.v1",
            expected_type=ExecutionStepReceiptV1,
        )
    return manifest


def _child_binding(
    *,
    step: ExecutionStepReceiptV1,
    refs: tuple[VersionedArtifactRefV1, ...],
    receipt: ExecutionLoopReceiptV1,
    root: GovernedAnalyticsExecutionInputV2,
    artifacts: BoundArtifactResolverV3,
    checked_at: datetime,
    seen_fingerprints: set[str],
) -> ExecutionLoopEvidenceChildBindingV1:
    refs = tuple(VersionedArtifactRefV1.model_validate(ref.model_dump()) for ref in refs)
    if len({ref.ref_hash for ref in refs}) != len(refs):
        raise ValueError("Step source refs must be unique")
    fixed = (_plan_ref(step.plan_ref), step.batch_ref, step.to_ref())
    if not {ref.ref_hash for ref in fixed} <= {ref.ref_hash for ref in refs}:
        raise ValueError("Step source group lost its original Plan, Batch or receipt")
    input_refs = tuple(
        ref
        for ref in refs
        if ref.artifact_schema_version == "governed-analytics-execution-input.v2"
    )
    control_refs = tuple(
        ref for ref in refs if ref.artifact_schema_version == "execution-control-context.v2"
    )
    if len(refs) != len(fixed) + len(input_refs) + len(control_refs):
        raise ValueError("Step source group contains an unexpected artifact")
    plan = validate_execution_plan_structure(
        artifacts.resolve(
            fixed[0],
            expected_kind="execution-plan.v1",
            expected_type=ExecutionPlan,
        )
    )
    batch = artifacts.resolve(
        step.batch_ref,
        expected_kind="execution-result-batch.v2",
        expected_type=ExecutionResultBatchV2,
    )
    artifacts.resolve(
        step.to_ref(),
        expected_kind="execution-step-receipt.v1",
        expected_type=ExecutionStepReceiptV1,
    )
    proposal = artifacts.resolve(
        step.proposal_ref,
        expected_kind="execution-step-proposal.v1",
        expected_type=ExecutionStepProposalV1,
    )
    if (
        proposal.action != "execute"
        or proposal.step_index != step.step_index
        or len(plan.nodes) != len(input_refs)
        or len(plan.nodes) != len(control_refs)
        or len(plan.nodes) != len(proposal.queries)
        or len(batch.results) != len(plan.nodes)
        or {result.node_ref.node_id for result in batch.results}
        != {node.node_id for node in plan.nodes}
        or batch.execution_round != 1
        or batch.superstep != step.step_index - 1
        or batch.completed_at > checked_at
        or any(result.status != "ok" for result in batch.results)
    ):
        raise ValueError("Step must close every actual planned node and successful result")
    inputs = tuple(
        artifacts.resolve(
            ref,
            expected_kind="governed-analytics-execution-input.v2",
            expected_type=GovernedAnalyticsExecutionInputV2,
        )
        for ref in input_refs
    )
    controls = tuple(
        artifacts.resolve(
            ref,
            expected_kind="execution-control-context.v2",
            expected_type=ExecutionControlContextV2,
        )
        for ref in control_refs
    )
    nodes, fingerprints = [], []
    for node, candidate in zip(plan.nodes, proposal.queries, strict=True):
        matches = tuple(
            source
            for source in inputs
            if node.inputs
            == {
                "execution_input_id": source.execution_input_id,
                "execution_input_hash": source.content_hash,
            }
        )
        if len(matches) != 1:
            raise ValueError("planned node must identify its exact original input")
        source = matches[0]
        spec = source.query_spec
        require_same_loop_query_scope_v1(root.query_spec, spec, directive=root.analysis_directive)
        if (
            source.report_window is not None
            or source.execution_input_id == root.execution_input_id
            or source.scope_grant != root.scope_grant
            or source.runtime_lineage != root.runtime_lineage
            or source.query_envelope_ref != root.query_envelope_ref
            or source.route_plan_ref != root.route_plan_ref
            or source.analysis_directive != root.analysis_directive
            or source.timezone != root.timezone
            or spec.metric_refs != (candidate.metric_ref,)
            or spec.dimension_refs != (candidate.dimension_ref,)
            or spec.period_start != candidate.period_start
            or spec.period_end_exclusive != candidate.period_end_exclusive
            or node.tool_name != "descriptive_analytics"
            or node.capability_id != spec.capability_id
        ):
            raise ValueError("child input escaped the original bounded proposal and root scope")
        selected_controls = tuple(control for control in controls if control.query_spec == spec)
        if len(selected_controls) != 1:
            raise ValueError("every node requires its original exact ControlContext")
        control = selected_controls[0]
        if (
            control.plan != plan
            or control.binding.plan_ref != step.plan_ref
            or control.binding.request_ref != receipt.anchor.request_ref
            or control.grant != source.scope_grant
            or control.binding.runtime_ref != source.runtime_lineage
            or control.data_profiles != (source.data_profile,)
            or control.source_bindings != (source.source_binding,)
            or control.binding.row_policy_refs != source.row_policy_refs
            or control.binding.field_policy_refs != source.field_policy_refs
        ):
            raise ValueError("node ControlContext does not bind its actual input and Plan")
        control.assert_can_invoke(
            node,
            source_ids=(spec.source_id,),
            entity_refs=source.resolved_policies.entity_ids,
            at=checked_at,
        )
        result = next(result for result in batch.results if result.node_ref.node_id == node.node_id)
        if (
            result.freshness.status != "known"
            or result.freshness.data_as_of != source.data_profile.data_as_of
        ):
            raise ValueError("source watermark must be known and equal its original DataProfile")
        if (
            not isinstance(result.payload, AnalyticsDataViewPayloadV1)
            or result.payload.require_resolved_query_spec(spec) != source.semantic_closure
        ):
            raise ValueError("result payload must retain the original query semantic closure")
        fingerprints.append(governed_analytics_query_fingerprint_v1(source))
        nodes.append(
            ExecutionLoopEvidenceNodeBindingV1(
                node_id=node.node_id,
                execution_input_ref=source.to_ref(),
                query_spec_ref=spec.to_ref(),
                control_context_ref=control.to_ref(),
            )
        )
    if tuple(fingerprints) != step.query_fingerprints or seen_fingerprints.intersection(
        fingerprints
    ):
        raise ValueError("Step query fingerprints changed or repeated an actual source")
    seen_fingerprints.update(fingerprints)
    return ExecutionLoopEvidenceChildBindingV1(
        step_receipt_ref=step.to_ref(),
        plan_ref=step.plan_ref,
        batch_ref=step.batch_ref,
        node_bindings=tuple(nodes),
        reused_step_receipt_refs=tuple(
            value.to_ref()
            for value in receipt.steps
            if value.status == "reused" and value.reused_step_index == step.step_index
        ),
    )


def _plan_ref(plan: PlanRef) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=plan.execution_plan_id,
        artifact_schema_version="execution-plan.v1",
        revision=plan.execution_plan_revision,
        artifact_hash=plan.execution_plan_hash,
    )
