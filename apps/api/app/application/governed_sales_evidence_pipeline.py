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
_COUNT_METRICS = frozenset(P0_SALES_METRIC_IDS) - _LIMITED_AMOUNT_METRICS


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
    execution_input: GovernedMonthlySalesExecutionInputV1,
    execution_plan: ExecutionPlan,
    analysis_directive: AnalysisDirectiveV2,
    analysis_budget: AnalysisBudget,
    coordinated_at: datetime,
) -> GovernedSalesEvidencePipelineResult:
    """Seal Execution -> Evidence -> limited Analysis without copying values."""

    resolved_input = GovernedMonthlySalesExecutionInputV1.model_validate(
        execution_input.model_dump()
    )
    resolved_directive = AnalysisDirectiveV2.model_validate(analysis_directive.model_dump())
    resolved_batch = ExecutionResultBatchV2.model_validate(execution_batch.model_dump())
    resolved_plan = validate_execution_plan_structure(
        ExecutionPlan.model_validate(execution_plan.model_dump())
    )
    resolved_budget = AnalysisBudget.model_validate(analysis_budget.model_dump())
    _validate_pipeline_ingress(
        execution_input=resolved_input,
        directive=resolved_directive,
        batch=resolved_batch,
        plan=resolved_plan,
        coordinated_at=coordinated_at,
    )

    envelope = resolved_batch.results[0]
    payload = envelope.payload
    assert isinstance(payload, AnalyticsDataViewPayloadV1)  # proved by ingress
    expected_months = _expected_request_months(resolved_input)
    observations = _observations_by_metric(payload, expected_months=expected_months)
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
        for metric_id in P0_SALES_METRIC_IDS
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
    for metric_id in P0_SALES_METRIC_IDS:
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
                    source_label_key="sales_order_analytics",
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
        execution_envelope_hashes=(envelope.envelope_hash,),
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
    decision = EvidenceSufficiencyDecisionV2.from_bundle(
        decision_id=f"{pipeline_id}:sufficiency",
        bundle=bundle,
        outcome="stop_with_limitations",
        unresolved_requirement_ids=unresolved,
        reason_codes=decision_limitations,
        next_action=NextAction(
            action="continue_to_analysis_limited",
            reason_code=decision_limitations[0],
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
        handoff_mode="limited",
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


def _validate_pipeline_ingress(
    *,
    execution_input: GovernedMonthlySalesExecutionInputV1,
    directive: AnalysisDirectiveV2,
    batch: ExecutionResultBatchV2,
    plan: ExecutionPlan,
    coordinated_at: datetime,
) -> None:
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
    expected_requirements = tuple(_requirement_id(value) for value in P0_SALES_METRIC_IDS)
    if tuple(plan.required_evidence_ids) != expected_requirements or plan.requirement_types != {
        value: _EVIDENCE_KIND for value in expected_requirements
    }:
        raise ValueError("pipeline requires one typed requirement per P0 metric")
    if len(plan.nodes) != 1 or set(plan.nodes[0].requirement_ids) != set(expected_requirements):
        raise ValueError("pipeline plan node must bind every metric requirement exactly once")
    if plan.nodes[0].capability_id != execution_input.query_spec.capability_id:
        raise ValueError("pipeline plan capability does not match QuerySpec")
    if len(batch.results) != 1:
        raise ValueError("monthly sales first slice requires exactly one result envelope")
    envelope = batch.results[0]
    if envelope.status != "ok" or envelope.node_ref.node_id != plan.nodes[0].node_id:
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
    )
    for observation in payload.observations:
        expected_limitations = _expected_observation_limitations(
            execution_input=execution_input,
            observation=observation,
        )
        if observation.limitation_codes != expected_limitations:
            raise ValueError("pipeline observation limitations do not match owner P0 semantics")
        if observation.metric_id in _COUNT_METRICS and observation.unit_semantics_status != (
            "confirmed"
        ):
            raise ValueError("pipeline count observations require confirmed unit semantics")


def _expected_observation_limitations(
    *,
    execution_input: GovernedMonthlySalesExecutionInputV1,
    observation: AnalyticsObservationV1,
) -> tuple[str, ...]:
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
) -> dict[str, tuple[AnalyticsObservationV1, ...]]:
    if payload.row_count != len(expected_months):
        raise ValueError("monthly sales row count must equal the governed request month count")
    if len(payload.observations) != len(P0_SALES_METRIC_IDS) * payload.row_count:
        raise ValueError("monthly sales observations must contain six items per month")
    by_month: dict[date, dict[str, AnalyticsObservationV1]] = {}
    for observation in payload.observations:
        if observation.metric_id not in P0_SALES_METRIC_IDS:
            raise ValueError("pipeline contains an extra metric observation")
        if len(observation.dimension_coordinates) != 1:
            raise ValueError("monthly sales observation requires one sales_month coordinate")
        coordinate = observation.dimension_coordinates[0]
        expected_period_end = date(
            observation.period_start.year,
            observation.period_start.month,
            monthrange(observation.period_start.year, observation.period_start.month)[1],
        )
        if (
            coordinate.dimension_id != "sales_month"
            or coordinate.dimension_definition_version != "v1"
            or coordinate.coordinate_value != f"{observation.period_start:%Y-%m}"
            or observation.period_start.day != 1
            or observation.period_end != expected_period_end
        ):
            raise ValueError("sales_month coordinate must match the observation calendar period")
        month = by_month.setdefault(observation.period_start, {})
        if observation.metric_id in month:
            raise ValueError("monthly sales metric/period observations must be unique")
        month[observation.metric_id] = observation
    if set(by_month) != set(expected_months):
        raise ValueError("monthly sales periods must exactly match the governed request months")
    if len(by_month) != payload.row_count or any(
        set(values) != set(P0_SALES_METRIC_IDS) for values in by_month.values()
    ):
        raise ValueError("every observed month must contain all six P0 metrics")
    return {
        metric_id: tuple(by_month[month][metric_id] for month in sorted(by_month))
        for metric_id in P0_SALES_METRIC_IDS
    }


def _expected_request_months(
    execution_input: GovernedMonthlySalesExecutionInputV1,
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
