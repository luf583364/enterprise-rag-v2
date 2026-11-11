"""Evidence ingress for original loop sources, using the existing monthly admission gates."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.application.orchestration.artifact_resolver import BoundArtifactResolverV3
from app.application.execution.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
)
from app.application.evidence.governed_sales_evidence_pipeline import (
    _admit_candidate,
    _expected_observation_limitations,
    _expected_request_months,
    _metric_definition,
    _metric_ids,
    _monthly_dimension,
    _observations_by_metric,
    _source_label_key,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_input_v3 import AnalysisInputV3
from app.domain.agent_run.evidence_v2 import (
    EvidenceCandidateNormalizationRequest,
    EvidenceCandidateV2,
    EvidenceSafeCitationV2,
)
from app.domain.agent_run.evidence_v3 import (
    EvidenceCitationCatalogV3,
    EvidenceSufficiencyDecisionV3,
    GovernedEvidenceBundleV3,
    build_root_requirement_coverage_v3,
    select_original_facts_v3,
)
from app.domain.agent_run.execution_loop import (
    ExecutionLoopReceiptV1,
    ExecutionStepReceiptV1,
    require_step_batch,
)
from app.domain.agent_run.execution_loop_evidence import (
    ExecutionLoopEvidenceInputV1,
    require_manifest_receipt_v1,
    require_same_loop_query_scope_v1,
)
from app.domain.agent_run.execution_plan import ExecutionPlan, validate_execution_plan_structure
from app.domain.agent_run.execution_result import PlanRef
from app.domain.agent_run.execution_result_v2 import (
    AnalyticsDataViewPayloadV1,
    ExecutionResultBatchV2,
)
from app.domain.agent_run.state import NextAction
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2


@dataclass(frozen=True, slots=True)
class ExecutionLoopEvidencePipelineResultV3:
    evidence_bundle: GovernedEvidenceBundleV3
    sufficiency_decision: EvidenceSufficiencyDecisionV3
    citation_catalog: EvidenceCitationCatalogV3
    analysis_input: AnalysisInputV3 | None


def build_execution_loop_evidence_pipeline_v3(
    *,
    pipeline_id: str,
    source_manifest_ref: VersionedArtifactRefV1,
    artifacts: BoundArtifactResolverV3,
    analysis_budget: AnalysisBudget,
    coordinated_at: datetime,
) -> ExecutionLoopEvidencePipelineResultV3:
    """No tools, Control reads, narrowed root goal or synthetic freshness promotion."""
    budget = AnalysisBudget.model_validate(analysis_budget.model_dump())
    manifest = artifacts.resolve(
        source_manifest_ref,
        expected_kind="execution-loop-evidence-input.v1",
        expected_type=ExecutionLoopEvidenceInputV1,
    )
    root = artifacts.resolve(
        manifest.execution_input_ref,
        expected_kind="governed-analytics-execution-input.v2",
        expected_type=GovernedAnalyticsExecutionInputV2,
    )
    root_plan = validate_execution_plan_structure(
        artifacts.resolve(
            _plan_ref(manifest.plan_ref),
            expected_kind="execution-plan.v1",
            expected_type=ExecutionPlan,
        )
    )
    directive = artifacts.resolve(
        VersionedArtifactRefV1.model_validate(manifest.directive_ref.model_dump()),
        expected_kind="analysis-directive.v2",
        expected_type=AnalysisDirectiveV2,
    )
    receipt = artifacts.resolve(
        manifest.loop_receipt_ref,
        expected_kind="execution-loop-receipt.v1",
        expected_type=ExecutionLoopReceiptV1,
    )
    require_manifest_receipt_v1(manifest, receipt)
    grant, request = root.scope_grant, manifest.request_ref
    metric_ids = _metric_ids(root)
    root_requirements = tuple(f"metric:{value}" for value in metric_ids)
    if (
        root.report_window is not None
        or root.analysis_directive != directive
        or root.scope_grant.to_execution_ref() != manifest.scope_grant_ref
        or root.runtime_lineage != manifest.runtime_lineage_ref
        or root.query_envelope_ref.artifact_hash != request.query_envelope_hash
        or (request.request_id, request.trace_id, request.actor_id, request.workspace)
        != (grant.request_id, grant.trace_id, grant.actor_id, grant.workspace)
        or (
            root.route_plan_ref.artifact_id,
            root.route_plan_ref.revision,
            root.route_plan_ref.artifact_hash,
        )
        != (
            manifest.plan_ref.route_plan_id,
            manifest.plan_ref.route_plan_revision,
            manifest.plan_ref.route_plan_hash,
        )
        or tuple(root_plan.required_evidence_ids) != root_requirements
        or root_plan.requirement_types
        != {value: "analytics_observation" for value in root_requirements}
    ):
        raise ValueError(
            "Evidence handoff root request, Plan, Directive, scope or lineage mismatch"
        )
    if (
        coordinated_at.tzinfo is None
        or coordinated_at.utcoffset() is None
        or not max(grant.issued_at, receipt.anchor.started_at)
        <= coordinated_at
        < min(grant.expires_at, receipt.anchor.deadline_at)
        or grant.authorization_revalidate_at is not None
        and coordinated_at >= grant.authorization_revalidate_at
    ):
        raise ValueError(
            "Evidence handoff requires current authorization and the original deadline"
        )
    _expected_request_months(root)
    original_items, batches, specs = [], [], []
    by_step = {step.to_ref().ref_hash: step for step in receipt.steps}
    for child_index, child in enumerate(manifest.child_bindings):
        plan = validate_execution_plan_structure(
            artifacts.resolve(
                _plan_ref(child.plan_ref),
                expected_kind="execution-plan.v1",
                expected_type=ExecutionPlan,
            )
        )
        batch = artifacts.resolve(
            child.batch_ref,
            expected_kind="execution-result-batch.v2",
            expected_type=ExecutionResultBatchV2,
        )
        step = by_step[child.step_receipt_ref.ref_hash]
        actual_step = artifacts.resolve(
            child.step_receipt_ref,
            expected_kind="execution-step-receipt.v1",
            expected_type=ExecutionStepReceiptV1,
        )
        if actual_step != step:
            raise ValueError("Evidence child Step differs from its original loop receipt")
        require_step_batch(
            step,
            batch,
            previous_budget=receipt.steps[step.step_index - 2].budget
            if step.step_index > 1
            else None,
        )
        if (
            tuple(node.node_id for node in plan.nodes)
            != tuple(node.node_id for node in child.node_bindings)
            or tuple(result.node_ref.node_id for result in batch.results)
            != tuple(node.node_id for node in plan.nodes)
            or batch.plan_ref != child.plan_ref
            or batch.execution_round != 1
            or batch.superstep != step.step_index - 1
            or batch.completed_at > coordinated_at
            or tuple(plan.required_evidence_ids) != root_requirements
            or plan.requirement_types != root_plan.requirement_types
        ):
            raise ValueError("Evidence child Batch must close every original planned node")
        batches.append(batch)
        for node_index, (node, binding, envelope) in enumerate(
            zip(plan.nodes, child.node_bindings, batch.results, strict=True)
        ):
            source = artifacts.resolve(
                binding.execution_input_ref,
                expected_kind="governed-analytics-execution-input.v2",
                expected_type=GovernedAnalyticsExecutionInputV2,
            )
            spec = source.query_spec
            require_same_loop_query_scope_v1(root.query_spec, spec, directive=directive)
            if (
                source.report_window is not None
                or source.query_spec.to_ref() != binding.query_spec_ref
                or source.scope_grant != grant
                or source.runtime_lineage != root.runtime_lineage
                or source.query_envelope_ref != root.query_envelope_ref
                or source.route_plan_ref != root.route_plan_ref
                or source.analysis_directive != directive
                or source.timezone != root.timezone
                or node.inputs
                != {
                    "execution_input_id": source.execution_input_id,
                    "execution_input_hash": source.content_hash,
                }
                or node.tool_name != "descriptive_analytics"
                or node.capability_id != spec.capability_id
                or tuple(node.requirement_ids) != root_requirements
                or tuple(node.source_ids) != (spec.source_id,)
                or tuple(node.entity_refs) != tuple(sorted(grant.authorized_entity_ids))
                or envelope.status != "ok"
                or envelope.freshness.status != "known"
                or envelope.freshness.data_as_of != source.data_profile.data_as_of
            ):
                raise ValueError(
                    "Evidence child source, node input, scope or known watermark mismatch"
                )
            expected_bindings = {value: "analytics_observation" for value in node.requirement_ids}
            if {
                value.requirement_id: value.evidence_kind for value in envelope.requirement_bindings
            } != expected_bindings or any(
                value.subject_refs != directive.subject_refs
                for value in envelope.requirement_bindings
            ):
                raise ValueError("Evidence result requirement and subject bindings mismatch")
            payload = envelope.payload
            if (
                not isinstance(payload, AnalyticsDataViewPayloadV1)
                or payload.require_resolved_query_spec(spec) != source.semantic_closure
            ):
                raise ValueError(
                    "Evidence result must preserve the original query semantic closure"
                )
            dimension_id, dimension_version = _monthly_dimension(source)
            _observations_by_metric(
                payload,
                expected_months=_expected_request_months(source),
                metric_ids=_metric_ids(source),
                dimension_id=dimension_id,
                dimension_version=dimension_version,
                time_role_id=spec.time_role_ref.time_role_id,
                time_role_version=spec.time_role_ref.definition_version,
                expected_filter_policy_refs=spec.filter_policy_refs,
            )
            for observation in payload.observations:
                if (
                    observation.limitation_codes
                    != _expected_observation_limitations(
                        execution_input=source, observation=observation
                    )
                    or observation.unit_semantics_status
                    != _metric_definition(
                        source, observation.metric_id
                    ).unit_semantics_status.lower()
                ):
                    raise ValueError(
                        "Evidence observation limitations or units violate the original admission rules"
                    )
            prefix = f"{pipeline_id}:s{child_index}:n{node_index}"
            normalized = EvidenceCandidateV2.normalize_many_from_execution(
                batch=batch,
                envelope=envelope,
                query_spec=spec,
                requests=tuple(
                    EvidenceCandidateNormalizationRequest(
                        observation_id=observation.observation_id,
                        requirement_id=f"metric:{observation.metric_id}",
                        candidate_id=f"{prefix}:candidate:{index}",
                    )
                    for index, observation in enumerate(payload.observations)
                ),
            )
            original_items.extend(
                _admit_candidate(candidate=candidate, evidence_id=f"{prefix}:evidence:{index}")
                for index, candidate in enumerate(normalized)
            )
            specs.append(spec)
    for index, step in enumerate(receipt.steps):
        if step.status == "reused":
            artifacts.resolve(
                step.to_ref(),
                expected_kind="execution-step-receipt.v1",
                expected_type=ExecutionStepReceiptV1,
            )
            batch = next(batch for batch in batches if batch.batch_id == step.batch_ref.artifact_id)
            require_step_batch(step, batch, previous_budget=receipt.steps[index - 1].budget)
    envelopes = tuple(result for batch in batches for result in batch.results)
    selections = select_original_facts_v3(
        tuple(original_items), envelopes=envelopes, root_query_spec=root.query_spec
    )
    by_id = {item.evidence_id: item for item in original_items}
    coverages = tuple(
        build_root_requirement_coverage_v3(
            coverage_id=f"{pipeline_id}:coverage:{metric_id}",
            root_query_spec=root.query_spec,
            query_specs=tuple(specs),
            original_items=tuple(original_items),
            fact_selections=selections,
            metric_id=metric_id,
        )
        for metric_id in metric_ids
    )
    bundle = GovernedEvidenceBundleV3(
        bundle_id=f"{pipeline_id}:bundle",
        source_manifest_ref=source_manifest_ref,
        source_manifest=manifest,
        root_query_spec=root.query_spec,
        execution_batches=tuple(batches),
        execution_envelope_hashes=tuple(envelope.envelope_hash for envelope in envelopes),
        request_ref=request,
        plan_ref=manifest.plan_ref,
        scope_grant_ref=manifest.scope_grant_ref,
        runtime_lineage_ref=manifest.runtime_lineage_ref,
        directive_ref=directive.to_ref(),
        query_specs=tuple(specs),
        original_items=tuple(original_items),
        items=tuple(by_id[value.selected_evidence_id] for value in selections),
        fact_selections=selections,
        requirement_coverage=coverages,
        built_at=coordinated_at,
    )
    complete = all(
        value.status in {"covered", "limited"}
        and len(value.matching_item_ids) == value.required_distinct_items
        for value in coverages
    )
    unresolved = tuple(value.requirement_id for value in coverages if value.status != "covered")
    outcome = "refused" if not complete else "stop_with_limitations" if unresolved else "sufficient"
    action = {
        "refused": "refuse",
        "stop_with_limitations": "continue_to_analysis_limited",
        "sufficient": "continue_to_analysis",
    }[outcome]
    reasons = tuple(dict.fromkeys(code for coverage in coverages for code in coverage.reason_codes))
    decision = EvidenceSufficiencyDecisionV3.from_bundle(
        decision_id=f"{pipeline_id}:sufficiency",
        bundle=bundle,
        outcome=outcome,
        unresolved_requirement_ids=unresolved,
        reason_codes=reasons,
        next_action=NextAction(action=action, reason_code=reasons[0], target_ref=bundle.bundle_id),
        assessed_at=coordinated_at,
    )
    catalog = EvidenceCitationCatalogV3.create(
        catalog_id=f"{pipeline_id}:citations",
        bundle_ref=bundle.to_ref(),
        bundle=bundle,
        citations=tuple(
            EvidenceSafeCitationV2(
                citation_id=f"{item.evidence_id}:citation",
                evidence_id=item.evidence_id,
                source_label_key=_source_label_key(root),
            )
            for item in bundle.items
        ),
    )
    analysis_input = None
    if complete:
        analysis_input = AnalysisInputV3.create(
            analysis_input_id=f"{pipeline_id}:analysis-input",
            request_ref=request,
            plan_ref=manifest.plan_ref,
            scope_grant_ref=manifest.scope_grant_ref,
            runtime_lineage_ref=manifest.runtime_lineage_ref,
            directive_ref=directive.to_ref(),
            directive=directive,
            evidence_bundle_ref=bundle.to_ref(),
            evidence=bundle,
            sufficiency_decision_ref=VersionedArtifactRefV1(
                artifact_id=decision.decision_id,
                artifact_schema_version=decision.schema_version,
                revision=1,
                artifact_hash=decision.decision_hash,
            ),
            sufficiency_decision=decision,
            handoff_mode="limited" if unresolved else "full",
            limitations=tuple(
                dict.fromkeys(
                    (
                        *bundle.upstream_limitation_codes,
                        *(decision.reason_codes if outcome == "stop_with_limitations" else ()),
                    )
                )
            ),
            budget=budget,
            handoff_at=coordinated_at,
        )
    return ExecutionLoopEvidencePipelineResultV3(bundle, decision, catalog, analysis_input)


def _plan_ref(plan: PlanRef) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=plan.execution_plan_id,
        artifact_schema_version="execution-plan.v1",
        revision=plan.execution_plan_revision,
        artifact_hash=plan.execution_plan_hash,
    )
