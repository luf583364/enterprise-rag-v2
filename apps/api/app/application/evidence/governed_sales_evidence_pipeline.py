"""Pure DA-5 handoff for the first governed monthly-sales execution slice.

This coordinator does not execute a query or interpret values.  It revalidates
one already-sealed ExecutionResultBatchV2 and uses the existing Evidence and
Analysis contracts to preserve the six P0 observations end to end.
"""

from __future__ import annotations

from dataclasses import dataclass
from calendar import monthrange
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from app.application.execution.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
)
from app.application.execution.governed_monthly_sales_execution import (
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
    AnalyticsReportWindowV2,
    ExecutionResultBatchV2,
    ToolResultEnvelopeV2,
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
_STANDARD_SALES_METRIC_IDS = (
    "sales_order_count",
    "sales_amount_total",
    "sales_actual_payable_total",
)
_OPTIONAL_REPORT_REASON = {
    "trend": "REPORT_SECTION_TREND_OMITTED_MISSING_EVIDENCE",
    "year_over_year": "REPORT_SECTION_YEAR_OVER_YEAR_OMITTED_MISSING_EVIDENCE",
    "previous_period": "REPORT_SECTION_PREVIOUS_PERIOD_OMITTED_MISSING_EVIDENCE",
    "auxiliary": "REPORT_SECTION_ACTUAL_PAYABLE_OMITTED_MISSING_EVIDENCE",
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


@dataclass(frozen=True, slots=True)
class GovernedSalesOmittedSection:
    section_id: Literal["trend", "year_over_year", "previous_period", "auxiliary"]
    reason_code: str


@dataclass(frozen=True, slots=True)
class GovernedStandardSalesEvidenceResult:
    metric_results: tuple[GovernedSalesEvidencePipelineResult, ...]
    omitted_sections: tuple[GovernedSalesOmittedSection, ...]


GovernedStandardEvidenceResult = GovernedStandardSalesEvidenceResult


def build_governed_standard_sales_evidence_pipelines(
    *,
    pipeline_id: str,
    execution_batch: ExecutionResultBatchV2,
    execution_inputs: tuple[GovernedAnalyticsExecutionInputV2, ...],
    execution_plan: ExecutionPlan,
    analysis_budget: AnalysisBudget,
    coordinated_at: datetime,
) -> GovernedStandardSalesEvidenceResult:
    """Normalize one standard sales report DAG into three metric Analysis inputs."""

    return build_governed_standard_evidence_pipelines(
        pipeline_id=pipeline_id,
        execution_batch=execution_batch,
        execution_inputs=execution_inputs,
        execution_plan=execution_plan,
        analysis_budget=analysis_budget,
        coordinated_at=coordinated_at,
        core_metric_ids=_STANDARD_SALES_METRIC_IDS,
    )


def build_governed_standard_evidence_pipelines(
    *,
    pipeline_id: str,
    execution_batch: ExecutionResultBatchV2,
    execution_inputs: tuple[GovernedAnalyticsExecutionInputV2, ...],
    execution_plan: ExecutionPlan,
    analysis_budget: AnalysisBudget,
    coordinated_at: datetime,
    core_metric_ids: tuple[str, ...],
) -> GovernedStandardSalesEvidenceResult:
    """Normalize one approved independent report family without changing closure rules."""

    inputs = tuple(
        GovernedAnalyticsExecutionInputV2.model_validate(item.model_dump())
        for item in execution_inputs
    )
    batch = ExecutionResultBatchV2.model_validate(execution_batch.model_dump())
    plan = validate_execution_plan_structure(
        ExecutionPlan.model_validate(execution_plan.model_dump())
    )
    budget = AnalysisBudget.model_validate(analysis_budget.model_dump())
    if not inputs:
        raise ValueError("standard sales Evidence requires compiled report inputs")
    _validate_standard_report_batch(
        inputs,
        batch,
        plan,
        core_metric_ids=core_metric_ids,
        coordinated_at=coordinated_at,
    )

    node_ids = tuple(node.node_id for node in plan.nodes)
    envelope_by_node = {item.node_ref.node_id: item for item in batch.results}
    input_by_node = dict(zip(node_ids, inputs, strict=True))
    first_window = inputs[0].report_window
    assert first_window is not None
    is_v2 = isinstance(first_window, AnalyticsReportWindowV2)
    optional_roles = (
        ("trend", "year_over_year") if first_window.period_type == "month" else ("trend",)
    )
    if is_v2:
        optional_roles = ("trend",) + (
            ()
            if first_window.comparison == "none"
            else (
                "year_over_year"
                if first_window.comparison == "year_over_year"
                else "previous_period",
            )
        )
    present_roles = {
        item.report_window.window_role for item in inputs if item.report_window is not None
    }
    omitted_roles = {
        role
        for role in optional_roles
        if role not in present_roles
        or any(
            envelope_by_node[node_id].status != "ok"
            for node_id, item in input_by_node.items()
            if item.report_window is not None and item.report_window.window_role == role
        )
    }
    admitted_roles = {"primary", "previous_period", *optional_roles} - omitted_roles
    omitted = tuple(
        GovernedSalesOmittedSection(role, _OPTIONAL_REPORT_REASON[role])
        for role in optional_roles
        if role in omitted_roles
    )
    active_metric_ids = core_metric_ids
    if is_v2 and any(
        item.query_spec.metric_ids == ("sales_actual_payable_total",)
        and envelope_by_node[node_id].status != "ok"
        for node_id, item in input_by_node.items()
    ):
        active_metric_ids = tuple(
            metric for metric in core_metric_ids if metric != "sales_actual_payable_total"
        )
        omitted = (
            *omitted,
            GovernedSalesOmittedSection("auxiliary", _OPTIONAL_REPORT_REASON["auxiliary"]),
        )
    metric_results = tuple(
        _build_standard_metric_evidence(
            pipeline_id=f"{pipeline_id}:{metric_id}",
            metric_id=metric_id,
            batch=batch,
            plan=plan,
            node_inputs=input_by_node,
            envelopes=envelope_by_node,
            admitted_roles=admitted_roles,
            omitted=omitted,
            budget=budget,
            coordinated_at=coordinated_at,
        )
        for metric_id in active_metric_ids
    )
    return GovernedStandardSalesEvidenceResult(
        metric_results=metric_results,
        omitted_sections=omitted,
    )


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


def _validate_standard_report_batch(
    inputs: tuple[GovernedAnalyticsExecutionInputV2, ...],
    batch: ExecutionResultBatchV2,
    plan: ExecutionPlan,
    *,
    core_metric_ids: tuple[str, ...],
    coordinated_at: datetime,
) -> None:
    first = inputs[0]
    first_window = first.report_window
    if first_window is None:
        raise ValueError("standard sales Evidence requires exact report windows")
    if (
        plan.shape != "composite"
        or len(inputs) != len(plan.nodes)
        or len(batch.results) != len(plan.nodes)
    ):
        raise ValueError("standard sales Evidence must close the complete compiled DAG")
    if (
        batch.plan_ref.execution_plan_id != plan.execution_id
        or batch.plan_ref.execution_plan_revision != plan.revision
        or batch.plan_ref.execution_plan_hash != canonical_sha256(plan)
    ):
        raise ValueError("standard sales Evidence plan does not match the sealed batch")
    if coordinated_at.tzinfo is None or coordinated_at.utcoffset() is None:
        raise ValueError("pipeline coordination timestamp must be timezone-aware")
    if coordinated_at < batch.completed_at or coordinated_at >= batch.scope_grant_ref.expires_at:
        raise ValueError("pipeline coordination must follow Execution and precede expiry")
    node_ids = tuple(node.node_id for node in plan.nodes)
    if {item.node_ref.node_id for item in batch.results} != set(node_ids):
        raise ValueError("standard sales batch must close each planned node exactly once")

    slot_metrics: dict[tuple[str, int], set[str]] = {}
    for node, execution_input in zip(plan.nodes, inputs, strict=True):
        window = execution_input.report_window
        if window is None:
            raise ValueError("standard sales Evidence requires exact report windows")
        metric_ids = _metric_ids(execution_input)
        metric_id = metric_ids[0]
        expected_requirement = (
            f"report:{window.window_role}:{window.point_index}:metric:{metric_id}"
        )
        expected_inputs = {
            "execution_input_id": execution_input.execution_input_id,
            "execution_input_hash": execution_input.content_hash,
            "report_request_plan_id": window.report_request_plan_ref.artifact_id,
            "report_request_plan_hash": window.report_request_plan_ref.artifact_hash,
            "report_window_role": window.window_role,
            "report_period_type": window.period_type,
            "report_point_index": str(window.point_index),
            "report_point_count": str(window.point_count),
            "period_start_at": window.start_at.isoformat(),
            "period_end_at_exclusive": window.end_at_exclusive.isoformat(),
        }
        if (
            tuple(node.requirement_ids) != (expected_requirement,)
            or plan.requirement_types.get(expected_requirement) != _EVIDENCE_KIND
            or node.inputs != expected_inputs
        ):
            raise ValueError("standard sales node does not match its exact report input")
        if (
            execution_input.scope_grant != first.scope_grant
            or execution_input.query_envelope_ref != first.query_envelope_ref
            or execution_input.route_plan_ref != first.route_plan_ref
            or execution_input.runtime_lineage != first.runtime_lineage
            or execution_input.data_profile != first.data_profile
            or execution_input.source_binding != first.source_binding
            or window.report_request_plan_ref != first_window.report_request_plan_ref
            or window.period_type != first_window.period_type
            or window.timezone != first_window.timezone
        ):
            raise ValueError("standard sales inputs must share one authorized runtime closure")
        slot_metrics.setdefault((window.window_role, window.point_index), set()).add(metric_id)
    is_v2 = isinstance(first_window, AnalyticsReportWindowV2)
    if any(
        metrics != ({"sales_amount_total"} if is_v2 and role == "trend" else set(core_metric_ids))
        for (role, _), metrics in slot_metrics.items()
    ):
        raise ValueError("every standard report point requires its complete core KPI set")
    for role in {role for role, _ in slot_metrics}:
        role_inputs = tuple(
            item
            for item in inputs
            if item.report_window.window_role == role  # type: ignore[union-attr]
        )
        windows = {
            (
                item.report_window.point_index,
                item.report_window.point_count,
                item.report_window.start_at,
                item.report_window.end_at_exclusive,
            )
            for item in role_inputs
            if item.report_window is not None
        }
        counts = {count for _, count, _, _ in windows}
        if len(counts) != 1:
            raise ValueError("standard sales report role point counts conflict")
        point_count = next(iter(counts))
        if {index for index, _, _, _ in windows} != set(range(point_count)):
            raise ValueError("standard sales report role windows are incomplete")
        if len(windows) != point_count:
            raise ValueError("standard sales KPI windows are not aligned")
    for node, execution_input in zip(plan.nodes, inputs, strict=True):
        envelope = next(item for item in batch.results if item.node_ref.node_id == node.node_id)
        window = execution_input.report_window
        assert window is not None
        is_v2 = isinstance(window, AnalyticsReportWindowV2)
        if is_v2 and envelope.status in {"denied", "cancelled", "skipped"}:
            raise ValueError("standard report control failure cannot degrade into partial Evidence")
        if (
            is_v2
            and envelope.status in {"failed", "timeout"}
            and (
                envelope.error is None
                or envelope.error.code
                not in {"TOOL_TIMEOUT", "GOVERNED_ANALYTICS_EXECUTION_FAILED"}
            )
        ):
            raise ValueError("unverified report failure cannot degrade into partial Evidence")
        required = (
            window.window_role == "primary"
            and execution_input.query_spec.metric_ids != ("sales_actual_payable_total",)
            if is_v2
            else window.window_role in {"primary", "previous_period"}
        )
        if required and envelope.status != "ok":
            raise ValueError("standard sales core period Evidence must succeed")


def _build_standard_metric_evidence(
    *,
    pipeline_id: str,
    metric_id: str,
    batch: ExecutionResultBatchV2,
    plan: ExecutionPlan,
    node_inputs: dict[str, GovernedAnalyticsExecutionInputV2],
    envelopes: dict[str, ToolResultEnvelopeV2],
    admitted_roles: set[str],
    omitted: tuple[GovernedSalesOmittedSection, ...],
    budget: AnalysisBudget,
    coordinated_at: datetime,
) -> GovernedSalesEvidencePipelineResult:
    selected = []
    for node in plan.nodes:
        execution_input = node_inputs[node.node_id]
        window = execution_input.report_window
        if (
            window is not None
            and execution_input.query_spec.metric_ids == (metric_id,)
            and window.window_role in admitted_roles
        ):
            selected.append((node, execution_input, envelopes[node.node_id]))
    if not selected:
        raise ValueError("standard sales core metric Evidence is missing")
    directive = selected[0][1].analysis_directive
    if any(item.analysis_directive != directive for _, item, _ in selected):
        raise ValueError("standard sales metric points must share one Analysis Directive")

    query_specs = []
    items: list[GovernedEvidenceItemV2] = []
    coverages: list[RequirementCoverageV2] = []
    citations: list[EvidenceSafeCitationV2] = []
    omission_codes = tuple(item.reason_code for item in omitted)
    if isinstance(selected[0][1].report_window, AnalyticsReportWindowV2):
        omission_codes = (*omission_codes, "REPORT_SECTION_SOURCE_READ_CONSISTENCY_UNPROVEN")
    for selected_index, (node, execution_input, raw_envelope) in enumerate(selected):
        envelope = raw_envelope
        if envelope.status != "ok":
            raise ValueError("admitted standard sales Evidence must succeed")
        payload = envelope.payload
        if not isinstance(payload, AnalyticsDataViewPayloadV1) or len(payload.observations) != 1:
            raise ValueError("one standard sales node must return exactly one observation")
        if payload.require_resolved_query_spec(execution_input.query_spec) != (
            execution_input.semantic_closure
        ):
            raise ValueError("standard sales payload semantic closure mismatch")
        observation = payload.observations[0]
        window = execution_input.report_window
        assert window is not None
        expected_requirement = node.requirement_ids[0]
        bindings = {item.requirement_id: item for item in envelope.requirement_bindings}
        binding = bindings.get(expected_requirement)
        if (
            len(bindings) != 1
            or binding is None
            or binding.evidence_kind != _EVIDENCE_KIND
            or binding.subject_refs != directive.subject_refs
        ):
            raise ValueError("standard sales result requirement binding mismatch")
        if (
            observation.report_window != window
            or observation.metric_id != metric_id
            or observation.source_query_ref != execution_input.query_spec.to_ref()
            or envelope.freshness.status != "known"
            or envelope.freshness.data_as_of != execution_input.data_profile.data_as_of
            or envelope.temporal_scope.period_start != observation.period_start
            or envelope.temporal_scope.period_end != observation.period_end
            or envelope.temporal_scope.timezone != window.timezone
        ):
            raise ValueError("standard sales observation does not match its report window")
        expected_limitations = _expected_observation_limitations(
            execution_input=execution_input,
            observation=observation,
        )
        if observation.limitation_codes != expected_limitations:
            raise ValueError("standard sales observation limitations are not governed")
        if len(envelope.provenance) != 1:
            raise ValueError("standard sales Evidence requires one exact provenance record")
        provenance = envelope.provenance[0]
        profile = execution_input.data_profile
        if (
            provenance.source_id != execution_input.query_spec.source_id
            or provenance.source_version != profile.profile_version
            or provenance.release_id != execution_input.runtime_lineage.release_id
            or provenance.snapshot_id != profile.profile_id
            or provenance.data_profile_id != profile.profile_id
            or provenance.data_profile_version != profile.profile_version
            or observation.source_provenance_refs != (provenance.provenance_hash,)
        ):
            raise ValueError("standard sales source version or provenance mismatch")
        request = EvidenceCandidateNormalizationRequest(
            observation_id=observation.observation_id,
            requirement_id=expected_requirement,
            candidate_id=f"{pipeline_id}:candidate:{window.window_role}:{window.point_index}",
        )
        (candidate,) = EvidenceCandidateV2.normalize_many_from_execution(
            batch=batch,
            envelope=envelope,
            query_spec=execution_input.query_spec,
            requests=(request,),
        )
        evidence_id = f"{pipeline_id}:evidence:{window.window_role}:{window.point_index}"
        admission_limitations = tuple(
            sorted(
                {
                    *candidate.warning_codes,
                    *candidate.limitation_codes,
                    *(omission_codes if selected_index == 0 else ()),
                }
            )
        )
        item = _admit_candidate(
            candidate=candidate,
            evidence_id=evidence_id,
            admission_limitation_codes=admission_limitations,
        )
        items.append(item)
        citations.append(
            EvidenceSafeCitationV2(
                citation_id=f"{pipeline_id}:citation:{window.window_role}:{window.point_index}",
                evidence_id=evidence_id,
                source_label_key=_source_label_key(execution_input),
            )
        )
        limited_codes = tuple(
            sorted(
                {
                    *candidate.warning_codes,
                    *candidate.limitation_codes,
                    *observation.limitation_codes,
                    *admission_limitations,
                }
            )
        )
        limited = bool(limited_codes)
        coverages.append(
            RequirementCoverageV2.from_candidate(
                candidate=candidate,
                coverage_id=f"{pipeline_id}:coverage:{window.window_role}:{window.point_index}",
                required_period_start=observation.period_start,
                required_period_end=observation.period_end,
                required_timezone=observation.timezone,
                required_distinct_items=1,
                status="limited" if limited else "covered",
                matching_item_ids=(evidence_id,),
                qualified_item_ids=() if limited else (evidence_id,),
                limited_item_ids=(evidence_id,) if limited else (),
                reason_codes=limited_codes or ("EVIDENCE_REQUIREMENT_COVERED",),
            )
        )
        query_specs.append(execution_input.query_spec)

    bundle = GovernedEvidenceBundleV2(
        bundle_id=f"{pipeline_id}:bundle",
        execution_batch=batch,
        execution_batch_ref=_batch_ref(batch),
        execution_envelope_hashes=tuple(item.envelope_hash for item in batch.results),
        request_ref=batch.request_ref,
        plan_ref=batch.plan_ref,
        scope_grant_ref=batch.scope_grant_ref,
        runtime_lineage_ref=batch.runtime_lineage_ref,
        directive_ref=directive.to_ref(),
        query_specs=tuple(query_specs),
        items=tuple(items),
        requirement_coverage=tuple(coverages),
        built_at=coordinated_at,
    )
    unresolved = tuple(item.requirement_id for item in coverages if item.status != "covered")
    limitation_codes = tuple(
        sorted(
            {code for item in coverages if item.status != "covered" for code in item.reason_codes}
        )
    )
    outcome = "stop_with_limitations" if unresolved else "sufficient"
    reasons = limitation_codes or ("EVIDENCE_REQUIREMENTS_SUFFICIENT",)
    decision = EvidenceSufficiencyDecisionV2.from_bundle(
        decision_id=f"{pipeline_id}:sufficiency",
        bundle=bundle,
        outcome=outcome,
        unresolved_requirement_ids=unresolved,
        reason_codes=reasons,
        next_action=NextAction(
            action="continue_to_analysis_limited" if unresolved else "continue_to_analysis",
            reason_code=reasons[0],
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
        directive_ref=directive.to_ref(),
        directive=directive,
        evidence_bundle_ref=bundle.to_ref(),
        evidence=bundle,
        sufficiency_decision_ref=decision_ref,
        sufficiency_decision=decision,
        handoff_mode="limited" if unresolved else "full",
        limitations=limitation_codes,
        budget=budget,
        handoff_at=coordinated_at,
    )
    return GovernedSalesEvidencePipelineResult(bundle, decision, catalog, analysis_input)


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
    admission_limitation_codes: tuple[str, ...] = (),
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
        admission_limitation_codes=admission_limitation_codes,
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
    "GovernedSalesOmittedSection",
    "GovernedStandardSalesEvidenceResult",
    "GovernedStandardEvidenceResult",
    "build_governed_sales_evidence_pipeline",
    "build_governed_standard_evidence_pipelines",
    "build_governed_standard_sales_evidence_pipelines",
]
