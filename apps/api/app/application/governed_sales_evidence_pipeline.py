"""Pure DA-5 handoff for the first governed monthly-sales execution slice.

This coordinator does not execute a query or interpret values.  It revalidates
one already-sealed ExecutionResultBatchV2 and uses the existing Evidence and
Analysis contracts to preserve the six P0 observations end to end.
"""

from __future__ import annotations

from dataclasses import dataclass
from calendar import monthrange
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.application.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
)
from app.application.governed_monthly_sales_execution import (
    PARTIAL_PERIOD_DATA_AS_OF,
    GovernedMonthlySalesExecutionInputV1,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_input_v2 import AnalysisInputV2
from app.domain.agent_run.evidence_v2 import (
    EvidenceCandidateV2,
    EvidenceCandidateNormalizationRequest,
    EvidenceCitationCatalogV2,
    EvidenceSafeCitationV2,
    EvidenceSufficiencyDecisionV2,
    GovernedEvidenceBundleV2,
    GovernedEvidenceItemV2,
    RequirementCoverageV2,
)
from app.domain.agent_run.execution_plan import (
    ExecutionPlan,
    validate_execution_plan_structure,
)
from app.domain.agent_run.execution_result_v2 import (
    AnalyticsDataViewPayloadV1,
    AnalyticsObservationV1,
    ExecutionResultBatchV2,
)
from app.domain.agent_run.governed_analytics_policy import P0_SALES_METRIC_IDS
from app.domain.agent_run.state import NextAction
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.metric_registry import SOURCE_CURRENCY_UNCONFIRMED_LIMITATION
from app.domain.query_routing.analysis_directive_v2 import AnalysisDirectiveV2
from app.domain.query_routing.hashing import canonical_sha256

_EVIDENCE_KIND = "analytics_observation"
_LIMITED_AMOUNT_METRICS = frozenset(
    {
        "sales_amount_total",
        "sales_actual_payable_total",
        "locked_sales_amount_total",
        "locked_sales_actual_payable_total",
    }
)
_APPROVED_V2_QUERY_METRICS = {
    "sales_order_count_by_month": "sales_order_count",
    "sales_amount_total_by_month": "sales_amount_total",
    "sales_actual_payable_by_month": "sales_actual_payable_total",
    "shipment_count_by_outbound_month": "shipment_count",
    "delivery_quantity_total_by_outbound_month": "delivery_quantity_total",
}
_SOURCE_LABEL_BY_GRAIN = {
    "sales_order_head": "sales_order_analytics",
    "logistics_shipment": "logistics_shipment_analytics",
}

GovernedEvidenceExecutionInput = (
    GovernedMonthlySalesExecutionInputV1 | GovernedAnalyticsExecutionInputV2
)


@dataclass(frozen=True, slots=True)
class GovernedSalesEvidencePipelineResult:
    """Non-artifact application return; every member is an existing contract."""

    evidence_bundle: GovernedEvidenceBundleV2
    sufficiency_decision: EvidenceSufficiencyDecisionV2
    citation_catalog: EvidenceCitationCatalogV2
    analysis_input: AnalysisInputV2


def build_governed_sales_evidence_pipeline(
    *,
    pipeline_id: str,
    execution_batch: ExecutionResultBatchV2,
    execution_input: GovernedEvidenceExecutionInput,
    execution_plan: ExecutionPlan,
    analysis_directive: AnalysisDirectiveV2,
    analysis_budget: AnalysisBudget,
    coordinated_at: datetime,
) -> GovernedSalesEvidencePipelineResult:
    """Seal Execution -> Evidence -> limited Analysis without copying values."""

    resolved_input = _resolve_execution_input(execution_input)
    resolved_directive = AnalysisDirectiveV2.model_validate(analysis_directive.model_dump())
    resolved_batch = ExecutionResultBatchV2.model_validate(execution_batch.model_dump())
    resolved_plan = validate_execution_plan_structure(
        ExecutionPlan.model_validate(execution_plan.model_dump())
    )
    resolved_budget = AnalysisBudget.model_validate(analysis_budget.model_dump())
    envelope = _validate_pipeline_ingress(
        execution_input=resolved_input,
        directive=resolved_directive,
        batch=resolved_batch,
        plan=resolved_plan,
        coordinated_at=coordinated_at,
    )

    payload = envelope.payload
    assert isinstance(payload, AnalyticsDataViewPayloadV1)  # proved by ingress
    expected_months = _expected_request_months(resolved_input)
    metric_ids = _metric_ids(resolved_input)
    dimension_id, dimension_version = _monthly_dimension(resolved_input)
    observations = _observations_by_metric(
        payload,
        expected_months=expected_months,
        metric_ids=metric_ids,
        dimension_id=dimension_id,
        dimension_version=dimension_version,
        time_role_id=resolved_input.query_spec.time_role_ref.time_role_id,
        time_role_version=resolved_input.query_spec.time_role_ref.definition_version,
        expected_filter_policy_refs=(
            resolved_input.query_spec.filter_policy_refs
            if isinstance(resolved_input, GovernedAnalyticsExecutionInputV2)
            else None
        ),
    )
    required_period_start = expected_months[0]
    required_period_end = _next_month(expected_months[-1]) - timedelta(days=1)
    items: list[GovernedEvidenceItemV2] = []
    coverages: list[RequirementCoverageV2] = []
    citations: list[EvidenceSafeCitationV2] = []
    normalization_requests = tuple(
        EvidenceCandidateNormalizationRequest(
            observation_id=observation.observation_id,
            requirement_id=_requirement_id(metric_id),
            candidate_id=(f"{pipeline_id}:candidate:{metric_id}:{observation.period_start:%Y-%m}"),
        )
        for metric_id in metric_ids
        for observation in observations[metric_id]
    )
    candidates_by_observation_id = {
        candidate.content.observation.observation_id: candidate
        for candidate in EvidenceCandidateV2.normalize_many_from_execution(
            batch=resolved_batch,
            envelope=envelope,
            query_spec=resolved_input.query_spec,
            requests=normalization_requests,
        )
    }
    source_label_key = _source_label_key(resolved_input)
    for metric_id in metric_ids:
        metric_observations = observations[metric_id]
        metric_candidates: list[EvidenceCandidateV2] = []
        metric_evidence_ids: list[str] = []
        qualified_evidence_ids: list[str] = []
        limited_evidence_ids: list[str] = []
        metric_limitation_codes: set[str] = set()
        for observation in metric_observations:
            month_key = f"{observation.period_start:%Y-%m}"
            evidence_id = f"{pipeline_id}:evidence:{metric_id}:{month_key}"
            candidate = candidates_by_observation_id[observation.observation_id]
            items.append(_admit_candidate(candidate=candidate, evidence_id=evidence_id))
            citations.append(
                EvidenceSafeCitationV2(
                    citation_id=f"{pipeline_id}:citation:{metric_id}:{month_key}",
                    evidence_id=evidence_id,
                    source_label_key=source_label_key,
                )
            )
            metric_candidates.append(candidate)
            metric_evidence_ids.append(evidence_id)
            if observation.limitation_codes:
                limited_evidence_ids.append(evidence_id)
                metric_limitation_codes.update(observation.limitation_codes)
            else:
                qualified_evidence_ids.append(evidence_id)
        limited = bool(limited_evidence_ids)
        coverage = RequirementCoverageV2.from_candidate(
            candidate=metric_candidates[0],
            coverage_id=f"{pipeline_id}:coverage:{metric_id}",
            required_period_start=required_period_start,
            required_period_end=required_period_end,
            required_timezone=metric_observations[0].timezone,
            required_distinct_items=len(expected_months),
            status="limited" if limited else "covered",
            matching_item_ids=tuple(metric_evidence_ids),
            qualified_item_ids=tuple(qualified_evidence_ids),
            limited_item_ids=tuple(limited_evidence_ids),
            reason_codes=(
                tuple(sorted(metric_limitation_codes))
                if limited
                else ("EVIDENCE_REQUIREMENT_COVERED",)
            ),
        )
        coverages.append(coverage)

    bundle = GovernedEvidenceBundleV2(
        bundle_id=f"{pipeline_id}:bundle",
        execution_batch=resolved_batch,
        execution_batch_ref=_batch_ref(resolved_batch),
        execution_envelope_hashes=tuple(item.envelope_hash for item in resolved_batch.results),
        request_ref=resolved_batch.request_ref,
        plan_ref=resolved_batch.plan_ref,
        scope_grant_ref=resolved_batch.scope_grant_ref,
        runtime_lineage_ref=resolved_batch.runtime_lineage_ref,
        directive_ref=resolved_directive.to_ref(),
        query_specs=(resolved_input.query_spec,),
        items=tuple(items),
        requirement_coverage=tuple(coverages),
        built_at=coordinated_at,
    )
    unresolved = tuple(
        coverage.requirement_id for coverage in coverages if coverage.status != "covered"
    )
    decision_limitations = tuple(
        sorted(
            {
                code
                for coverage in coverages
                if coverage.status != "covered"
                for code in coverage.reason_codes
            }
        )
    )
    analysis_limitations = tuple(
        sorted(
            {
                *decision_limitations,
                *(
                    code
                    for item in bundle.items
                    for code in (
                        *item.candidate.warning_codes,
                        *item.candidate.limitation_codes,
                        *item.admission_limitation_codes,
                        *item.candidate.content.observation.limitation_codes,
                    )
                ),
            }
        )
    )
    decision_outcome = "stop_with_limitations" if unresolved else "sufficient"
    decision_reasons = decision_limitations or ("EVIDENCE_REQUIREMENTS_SUFFICIENT",)
    decision = EvidenceSufficiencyDecisionV2.from_bundle(
        decision_id=f"{pipeline_id}:sufficiency",
        bundle=bundle,
        outcome=decision_outcome,
        unresolved_requirement_ids=unresolved,
        reason_codes=decision_reasons,
        next_action=NextAction(
            action=("continue_to_analysis_limited" if unresolved else "continue_to_analysis"),
            reason_code=decision_reasons[0],
            target_ref=bundle.bundle_id,
        ),
        assessed_at=coordinated_at,
    )
    catalog = EvidenceCitationCatalogV2.create(
        catalog_id=f"{pipeline_id}:citations",
        bundle_ref=bundle.to_ref(),
        bundle=bundle,
        citations=tuple(citations),
    )
    decision_ref = VersionedArtifactRefV1(
        artifact_id=decision.decision_id,
        artifact_schema_version=decision.schema_version,
        revision=1,
        artifact_hash=decision.decision_hash,
    )
    analysis_input = AnalysisInputV2.create(
        analysis_input_id=f"{pipeline_id}:analysis-input",
        request_ref=bundle.request_ref,
        plan_ref=bundle.plan_ref,
        scope_grant_ref=bundle.scope_grant_ref,
        runtime_lineage_ref=bundle.runtime_lineage_ref,
        directive_ref=resolved_directive.to_ref(),
        directive=resolved_directive,
        evidence_bundle_ref=bundle.to_ref(),
        evidence=bundle,
        sufficiency_decision_ref=decision_ref,
        sufficiency_decision=decision,
        handoff_mode="limited" if unresolved else "full",
        limitations=analysis_limitations,
        budget=resolved_budget,
        handoff_at=coordinated_at,
    )
    return GovernedSalesEvidencePipelineResult(
        evidence_bundle=bundle,
        sufficiency_decision=decision,
        citation_catalog=catalog,
        analysis_input=analysis_input,
    )


def _resolve_execution_input(
    execution_input: GovernedEvidenceExecutionInput,
) -> GovernedEvidenceExecutionInput:
    if isinstance(execution_input, GovernedAnalyticsExecutionInputV2):
        return GovernedAnalyticsExecutionInputV2.model_validate(execution_input.model_dump())
    return GovernedMonthlySalesExecutionInputV1.model_validate(execution_input.model_dump())


def _metric_ids(execution_input: GovernedEvidenceExecutionInput) -> tuple[str, ...]:
    metric_ids = tuple(item.metric_id for item in execution_input.query_spec.metric_refs)
    if isinstance(execution_input, GovernedAnalyticsExecutionInputV2):
        expected_metric = _APPROVED_V2_QUERY_METRICS.get(execution_input.query_spec.query_id)
        if expected_metric is None or metric_ids != (expected_metric,):
            raise ValueError("InputV2 Evidence supports exactly one approved metric/query")
        return metric_ids
    if metric_ids != P0_SALES_METRIC_IDS:
        raise ValueError("V1 Evidence path requires the exact P0 sales metric set")
    return metric_ids


def _monthly_dimension(execution_input: GovernedEvidenceExecutionInput) -> tuple[str, str]:
    dimensions = execution_input.query_spec.dimension_refs
    if len(dimensions) != 1:
        raise ValueError("monthly Evidence requires exactly one governed dimension")
    return dimensions[0].dimension_id, dimensions[0].definition_version


def _metric_definition(execution_input: GovernedEvidenceExecutionInput, metric_id: str):
    definitions = tuple(
        item
        for item in execution_input.semantic_closure.metric_definitions
        if item.metric_id == metric_id
    )
    if len(definitions) != 1:
        raise ValueError("Evidence metric definition must resolve exactly once")
    return definitions[0]


def _source_label_key(execution_input: GovernedEvidenceExecutionInput) -> str:
    try:
        return _SOURCE_LABEL_BY_GRAIN[execution_input.query_spec.expected_fact_grain]
    except KeyError as exc:
        raise ValueError("monthly Evidence source grain has no safe Citation label") from exc


def _validate_pipeline_ingress(
    *,
    execution_input: GovernedEvidenceExecutionInput,
    directive: AnalysisDirectiveV2,
    batch: ExecutionResultBatchV2,
    plan: ExecutionPlan,
    coordinated_at: datetime,
):
    if directive != execution_input.analysis_directive:
        raise ValueError("pipeline Directive must equal the Execution input Directive")
    if batch.scope_grant_ref != execution_input.scope_grant.to_execution_ref():
        raise ValueError("pipeline ScopeGrant does not match the Execution input")
    if batch.runtime_lineage_ref != execution_input.runtime_lineage:
        raise ValueError("pipeline runtime lineage does not match the Execution input")
    grant = execution_input.scope_grant
    request = batch.request_ref
    if (
        request.request_id != grant.request_id
        or request.trace_id != grant.trace_id
        or request.actor_id != grant.actor_id
        or request.workspace != grant.workspace
    ):
        raise ValueError("pipeline request identity does not match the authorized grant")
    if coordinated_at.tzinfo is None or coordinated_at.utcoffset() is None:
        raise ValueError("pipeline coordination timestamp must be timezone-aware")
    if coordinated_at < batch.completed_at or coordinated_at >= batch.scope_grant_ref.expires_at:
        raise ValueError("pipeline coordination time must follow Execution and precede expiry")
    if (
        batch.plan_ref.execution_plan_id != plan.execution_id
        or batch.plan_ref.execution_plan_revision != plan.revision
        or batch.plan_ref.execution_plan_hash != canonical_sha256(plan)
    ):
        raise ValueError("pipeline ExecutionPlan does not match the sealed batch PlanRef")
    metric_ids = _metric_ids(execution_input)
    expected_requirements = tuple(_requirement_id(value) for value in metric_ids)
    expected_plan_requirements = set(expected_requirements)
    if isinstance(execution_input, GovernedAnalyticsExecutionInputV2) and plan.shape == "composite":
        fixed_requirements = {
            "metric:sales_order_count",
            "metric:sales_amount_total",
            "metric:sales_actual_payable_total",
        }
        if (
            len(plan.nodes) != 3
            or set(plan.required_evidence_ids) != fixed_requirements
            or set(plan.requirement_types) != fixed_requirements
            or any(plan.requirement_types[item] != _EVIDENCE_KIND for item in fixed_requirements)
            or any(len(node.requirement_ids) != 1 for node in plan.nodes)
            or {node.requirement_ids[0] for node in plan.nodes} != fixed_requirements
        ):
            raise ValueError("fixed sales report requires exactly three planned metric nodes")
    elif tuple(plan.required_evidence_ids) != expected_requirements or plan.requirement_types != {
        value: _EVIDENCE_KIND for value in expected_requirements
    }:
        raise ValueError("pipeline requires one typed requirement per governed metric")
    selected_nodes = tuple(
        node for node in plan.nodes if set(node.requirement_ids) == expected_plan_requirements
    )
    if len(selected_nodes) != 1:
        raise ValueError("pipeline metric must resolve to exactly one planned node")
    selected_node = selected_nodes[0]
    if selected_node.capability_id != execution_input.query_spec.capability_id:
        raise ValueError("pipeline plan capability does not match QuerySpec")
    planned_node_ids = {node.node_id for node in plan.nodes}
    if (
        len(batch.results) != len(plan.nodes)
        or {item.node_ref.node_id for item in batch.results} != planned_node_ids
    ):
        raise ValueError("pipeline batch must close every planned result node exactly once")
    selected_envelopes = tuple(
        item for item in batch.results if item.node_ref.node_id == selected_node.node_id
    )
    if len(selected_envelopes) != 1:
        raise ValueError("pipeline result must resolve the selected planned node exactly once")
    if any(item.status != "ok" for item in batch.results):
        raise ValueError("pipeline requires every planned result node to succeed")
    envelope = selected_envelopes[0]
    if envelope.status != "ok" or envelope.node_ref.node_id != selected_node.node_id:
        raise ValueError("pipeline result must be the successful planned node")
    if (
        envelope.freshness.status != "known"
        or envelope.freshness.data_as_of != execution_input.data_profile.data_as_of
    ):
        raise ValueError("pipeline freshness must match the resolved DataProfile watermark")
    bindings = {item.requirement_id: item for item in envelope.requirement_bindings}
    if set(bindings) != set(expected_requirements) or any(
        item.evidence_kind != _EVIDENCE_KIND or item.subject_refs != directive.subject_refs
        for item in bindings.values()
    ):
        raise ValueError("pipeline envelope must bind each metric to its exact Evidence kind")
    payload = envelope.payload
    if not isinstance(payload, AnalyticsDataViewPayloadV1):
        raise ValueError("pipeline requires an inline analytics data view")
    if payload.require_resolved_query_spec(execution_input.query_spec) != (
        execution_input.semantic_closure
    ):
        raise ValueError("pipeline payload semantic closure does not match Execution input")
    _observations_by_metric(
        payload,
        expected_months=_expected_request_months(execution_input),
        metric_ids=metric_ids,
        dimension_id=_monthly_dimension(execution_input)[0],
        dimension_version=_monthly_dimension(execution_input)[1],
        time_role_id=execution_input.query_spec.time_role_ref.time_role_id,
        time_role_version=execution_input.query_spec.time_role_ref.definition_version,
        expected_filter_policy_refs=(
            execution_input.query_spec.filter_policy_refs
            if isinstance(execution_input, GovernedAnalyticsExecutionInputV2)
            else None
        ),
    )
    for observation in payload.observations:
        expected_limitations = _expected_observation_limitations(
            execution_input=execution_input,
            observation=observation,
        )
        if observation.limitation_codes != expected_limitations:
            raise ValueError("pipeline observation limitations do not match owner P0 semantics")
        definition = _metric_definition(execution_input, observation.metric_id)
        if observation.unit_semantics_status != definition.unit_semantics_status.lower():
            raise ValueError("pipeline observation unit semantics must match the metric definition")
    return envelope


def _expected_observation_limitations(
    *,
    execution_input: GovernedEvidenceExecutionInput,
    observation: AnalyticsObservationV1,
) -> tuple[str, ...]:
    if isinstance(execution_input, GovernedAnalyticsExecutionInputV2):
        limitations = _metric_definition(
            execution_input,
            observation.metric_id,
        ).limitation_codes
    else:
        limitations = (
            (SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,)
            if observation.metric_id in _LIMITED_AMOUNT_METRICS
            else ()
        )
    data_as_of_date = execution_input.data_profile.data_as_of.astimezone(
        ZoneInfo(execution_input.timezone)
    ).date()
    if observation.period_end > data_as_of_date:
        limitations = (*limitations, PARTIAL_PERIOD_DATA_AS_OF)
    return limitations


def _observations_by_metric(
    payload: AnalyticsDataViewPayloadV1,
    *,
    expected_months: tuple[date, ...],
    metric_ids: tuple[str, ...],
    dimension_id: str,
    dimension_version: str,
    time_role_id: str,
    time_role_version: str,
    expected_filter_policy_refs: tuple[object, ...] | None,
) -> dict[str, tuple[AnalyticsObservationV1, ...]]:
    if payload.row_count != len(expected_months):
        raise ValueError("monthly row count must equal the governed request month count")
    if len(payload.observations) != len(metric_ids) * payload.row_count:
        raise ValueError("monthly observations must contain every requested metric per month")
    by_month: dict[date, dict[str, AnalyticsObservationV1]] = {}
    for observation in payload.observations:
        if observation.metric_id not in metric_ids:
            raise ValueError("pipeline contains an extra metric observation")
        if len(observation.dimension_coordinates) != 1:
            raise ValueError("monthly observation requires one governed month coordinate")
        coordinate = observation.dimension_coordinates[0]
        expected_period_end = date(
            observation.period_start.year,
            observation.period_start.month,
            monthrange(observation.period_start.year, observation.period_start.month)[1],
        )
        if (
            coordinate.dimension_id != dimension_id
            or coordinate.dimension_definition_version != dimension_version
            or coordinate.coordinate_value != f"{observation.period_start:%Y-%m}"
            or observation.period_start.day != 1
            or observation.period_end != expected_period_end
            or observation.time_role_id != time_role_id
            or observation.time_role_definition_version != time_role_version
            or (
                expected_filter_policy_refs is not None
                and observation.filter_policy_refs != expected_filter_policy_refs
            )
        ):
            raise ValueError(
                "month coordinate, time role and status policies must match the governed query"
            )
        month = by_month.setdefault(observation.period_start, {})
        if observation.metric_id in month:
            raise ValueError("monthly sales metric/period observations must be unique")
        month[observation.metric_id] = observation
    if set(by_month) != set(expected_months):
        raise ValueError("monthly sales periods must exactly match the governed request months")
    if len(by_month) != payload.row_count or any(
        set(values) != set(metric_ids) for values in by_month.values()
    ):
        raise ValueError("every observed month must contain every requested metric")
    return {
        metric_id: tuple(by_month[month][metric_id] for month in sorted(by_month))
        for metric_id in metric_ids
    }


def _expected_request_months(
    execution_input: GovernedEvidenceExecutionInput,
) -> tuple[date, ...]:
    parameter_values = {
        item.parameter_name: item.value for item in execution_input.parameter_bindings.parameters
    }
    period_start = parameter_values["period_start"]
    period_end_exclusive = parameter_values["period_end_exclusive"]
    months: list[date] = []
    current = period_start
    while current < period_end_exclusive:
        months.append(current)
        if len(months) > 120:
            raise ValueError("monthly sales request exceeds the 120-month Evidence bound")
        current = _next_month(current)
    if not months or current != period_end_exclusive:
        raise ValueError("monthly sales request must contain whole calendar months")
    return tuple(months)


def _next_month(value: date) -> date:
    if value.month == 12:
        return date(value.year + 1, 1, 1)
    return date(value.year, value.month + 1, 1)


def _admit_candidate(
    *,
    candidate: EvidenceCandidateV2,
    evidence_id: str,
) -> GovernedEvidenceItemV2:
    return GovernedEvidenceItemV2(
        evidence_id=evidence_id,
        candidate=candidate,
        admission_decision_ref=f"{evidence_id}:admission",
        admission_decision_hash=canonical_sha256(
            {"candidate_hash": candidate.candidate_hash, "decision": "admit"}
        ),
        provenance_assessment_ref=f"{evidence_id}:provenance",
        provenance_assessment_hash=canonical_sha256(
            {
                "policy_proof_hash": candidate.policy_proof_hash,
                "source_provenance_refs": (candidate.content.observation.source_provenance_refs),
            }
        ),
        freshness_assessment_ref=f"{evidence_id}:freshness",
        freshness_assessment_hash=canonical_sha256(
            {
                "period_end": candidate.content.observation.period_end.isoformat(),
                "source_query_ref": candidate.content.semantic_closure.query_spec_ref.model_dump(
                    mode="json", round_trip=True
                ),
            }
        ),
    )


def _requirement_id(metric_id: str) -> str:
    return f"metric:{metric_id}"


def _batch_ref(batch: ExecutionResultBatchV2) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=batch.batch_id,
        artifact_schema_version=batch.schema_version,
        revision=batch.revision,
        artifact_hash=batch.batch_hash,
    )


__all__ = [
    "GovernedSalesEvidencePipelineResult",
    "build_governed_sales_evidence_pipeline",
]
