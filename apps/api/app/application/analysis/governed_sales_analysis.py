"""Single-chain Analysis coordinator for the governed P0 monthly sales slice."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal, Protocol

from app.application.data_services.lf_analytics_request import is_lf_two_month_comparison_request
from app.domain.agent_run.analysis_candidates import (
    AnalysisCandidateSetV2,
    CandidateFactV2,
)
from app.domain.agent_run.analysis_input_v3 import AnalysisInput
from app.domain.agent_run.analysis_output import AnalysisLimitationV1, VerifiedDataColumnV1
from app.domain.agent_run.analysis_output_v2 import (
    AnalysisOutputEnvelopeV2,
    VerifiedDataCellV2,
    VerifiedDataRowV2,
    VerifiedDataViewV2,
)
from app.domain.agent_run.analysis_verification import (
    AnalysisSnapshotBuildResultV3,
    AnalysisVerificationResultV3,
)
from app.domain.agent_run.claims_v3 import (
    CalculationLineageV3,
    PERIOD_ABSOLUTE_CHANGE_FORMULA_ID,
    PERIOD_PERCENT_CHANGE_FORMULA_ID,
    PERIOD_PERCENT_CHANGE_UNDEFINED_ZERO_BASELINE,
    VerifiedAnalysisSnapshotV3,
)
from app.domain.agent_run.evidence_v2 import GovernedEvidenceItemV2
from app.domain.agent_run.governed_analytics_policy import (
    P0_SALES_DIMENSION_IDS,
    P0_SALES_METRIC_IDS,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.analytics.monthly_summary import monthly_statistics, calendar_half_statistics
from app.domain.agent_run.monthly_delivery_narrative import calculation_finding_claims

_SALES_MONTH = "sales_month"
_MISSING_OBSERVATION = "ANALYSIS_OBSERVATION_VALUE_MISSING"

__all__ = [
    "GovernedAggregateAnalysisCoordinator",
    "GovernedSalesAnalysisCoordinator",
    "calculate_two_period_change",
    "with_period_sum_calculation",
    "with_two_month_comparison",
]


class _AnalysisStrategyV2(Protocol):
    def propose_v2(self, analysis_input: AnalysisInput) -> AnalysisCandidateSetV2: ...


class _ClaimVerifierV2(Protocol):
    def verify_v2(
        self,
        analysis_input: AnalysisInput,
        candidates: AnalysisCandidateSetV2,
    ) -> AnalysisVerificationResultV3: ...


class _SnapshotBuilderV3(Protocol):
    def build_v3(
        self,
        analysis_input: AnalysisInput,
        candidates: AnalysisCandidateSetV2,
        verification: AnalysisVerificationResultV3,
    ) -> AnalysisSnapshotBuildResultV3: ...


class GovernedSalesAnalysisCoordinator:
    """Close one Evidence-bound P0 input into the existing Analysis output contract."""

    def __init__(
        self,
        *,
        strategy: _AnalysisStrategyV2,
        verifier: _ClaimVerifierV2,
        snapshot_builder: _SnapshotBuilderV3,
    ) -> None:
        self._strategy = strategy
        self._verifier = verifier
        self._snapshot_builder = snapshot_builder

    def analyze(
        self,
        analysis_input: AnalysisInput,
        *,
        produced_at: datetime,
        monthly_summary: bool = False,
        adaptive_delivery: bool = False,
    ) -> AnalysisOutputEnvelopeV2:
        if produced_at.tzinfo is None or produced_at.utcoffset() is None:
            raise ValueError("Analysis output produced_at must be timezone-aware")
        if produced_at < analysis_input.handoff_at:
            raise ValueError("Analysis output cannot predate the Analysis handoff")
        if not (
            analysis_input.scope_grant_ref.issued_at
            <= produced_at
            < analysis_input.scope_grant_ref.expires_at
        ):
            raise ValueError("Analysis output requires an active ScopeGrant")

        candidates = self._strategy.propose_v2(analysis_input)
        verification = self._verifier.verify_v2(analysis_input, candidates)
        snapshot_result = self._snapshot_builder.build_v3(
            analysis_input,
            candidates,
            verification,
        )
        if snapshot_result.verification_result_ref != verification.to_ref():
            raise ValueError("Analysis Snapshot result does not bind the supplied Verification")
        if snapshot_result.outcome != "built":
            return _terminal_output(
                analysis_input,
                candidates,
                verification,
                snapshot_result,
                produced_at=produced_at,
            )

        snapshot = snapshot_result.snapshot
        if snapshot is None:
            raise ValueError("built Analysis Snapshot result requires a Snapshot")
        if snapshot.analysis_input_ref != analysis_input.to_ref():
            raise ValueError("Analysis Snapshot input ref does not match the coordinator input")
        if snapshot.candidate_set.to_ref() != candidates.to_ref():
            raise ValueError("Analysis Snapshot Candidate Set does not match the proposed artifact")
        if snapshot.verification_result_ref != verification.to_ref():
            raise ValueError("Analysis Snapshot does not bind the supplied Verification")
        report_windows = tuple(
            item.candidate.content.observation.report_window
            for item in analysis_input.evidence.items
        )
        if any(item is not None for item in report_windows):
            if any(item is None for item in report_windows):
                raise ValueError("standard report Analysis cannot mix report and legacy Evidence")
            metric_refs = analysis_input.directive.metric_refs
            if len(metric_refs) != 1:
                raise ValueError("standard report Analysis requires one core metric input")
            metric_id = metric_refs[0].metric_id
            snapshot = with_period_sum_calculation(
                snapshot,
                metric_id=metric_id,
                window_role="primary",
            )
            for role in ("previous_period", "year_over_year"):
                if (
                    role == "year_over_year"
                    and getattr(report_windows[0], "schema_version", None)
                    != "analytics-report-window.v2"
                ):
                    continue
                if any(window.window_role == role for window in report_windows):
                    snapshot = with_period_sum_calculation(
                        snapshot, metric_id=metric_id, window_role=role
                    )
            if (
                getattr(report_windows[0], "schema_version", None) == "analytics-report-window.v2"
                and any(
                    window.window_role in {"previous_period", "year_over_year"}
                    for window in report_windows
                )
                and all(
                    item.candidate.content.observation.unit_semantics_status != "unconfirmed"
                    for item in analysis_input.evidence.items
                )
            ):
                snapshot = with_two_month_comparison(snapshot, metric_id=metric_id)
            data_views = _build_standard_report_metric_views(snapshot, metric_id=metric_id)
            limitations = _build_limitations(snapshot, data_views)
            return _deliverable_output(
                snapshot,
                candidates,
                verification,
                data_views=data_views,
                limitations=limitations,
                produced_at=produced_at,
            )
        is_p0_sales = (
            tuple(item.metric_id for item in analysis_input.directive.metric_refs)
            == P0_SALES_METRIC_IDS
        )
        if is_p0_sales:
            data_view = _build_monthly_sales_view(snapshot)
        else:
            metric_refs = analysis_input.directive.metric_refs
            if len(metric_refs) != 1:
                raise ValueError("governed LF Analysis requires exactly one approved metric")
            metric_id = metric_refs[0].metric_id
            if analysis_input.directive.period_comparison == "calendar_halves":
                if not adaptive_delivery:
                    raise ValueError("calendar half comparison requires adaptive Delivery")
                snapshot = with_monthly_summary(
                    with_period_sum_calculation(snapshot, metric_id=metric_id)
                )
            elif is_lf_two_month_comparison_request(analysis_input.directive.resolved_query):
                snapshot = with_two_month_comparison(snapshot, metric_id=metric_id)
            else:
                snapshot = with_period_sum_calculation(snapshot, metric_id=metric_id)
                if monthly_summary:
                    snapshot = with_monthly_summary(snapshot)
            data_view = _build_monthly_metric_view(snapshot)
        data_views = (data_view,)
        if adaptive_delivery and not is_p0_sales:
            data_views += _build_calculation_metric_views(snapshot)
        limitations = _build_limitations(snapshot, data_views)
        limited = bool(limitations)
        identity = {
            "analysis_input_ref": analysis_input.to_ref().model_dump(mode="json"),
            "candidate_set_ref": candidates.to_ref().model_dump(mode="json"),
            "verification_ref": verification.to_ref().model_dump(mode="json"),
            "snapshot_ref": snapshot.to_ref().model_dump(mode="json"),
            "data_view_hash": data_view.content_hash,
            **(
                {"metric_view_hashes": tuple(view.content_hash for view in data_views[1:])}
                if adaptive_delivery
                else {}
            ),
            "produced_at": produced_at.isoformat(),
        }
        return AnalysisOutputEnvelopeV2.create_from_verified_snapshot(
            verified_snapshot=snapshot,
            analysis_output_id=_stable_id("analysis-output", identity),
            revision=1,
            outcome="deliverable_with_limitations" if limited else "deliverable",
            verified_data_views=data_views,
            findings=calculation_finding_claims(snapshot) if adaptive_delivery else (),
            limitations=limitations,
            reason_codes=(
                "ANALYSIS_V2_OUTPUT_VERIFIED_WITH_LIMITATIONS"
                if limited
                else "ANALYSIS_V2_OUTPUT_VERIFIED",
            ),
            produced_at=produced_at,
        )


GovernedAggregateAnalysisCoordinator = GovernedSalesAnalysisCoordinator


def _build_calculation_metric_views(
    snapshot: VerifiedAnalysisSnapshotV3,
) -> tuple[VerifiedDataViewV2, ...]:
    """Project verified calculations, preserving their metric and exact lineage."""
    evidence = {item.evidence_id: item for item in snapshot.analysis_input.evidence.items}
    (metric,) = snapshot.analysis_input.directive.metric_refs
    views = []
    for calculation in snapshot.calculations:
        observations = tuple(
            evidence[key].candidate.content.observation for key in calculation.input_evidence_ids
        )
        subjects = tuple(
            dict.fromkeys(
                subject
                for key in calculation.input_evidence_ids
                for subject in evidence[key].candidate.subject_refs
            )
        )
        views.append(
            VerifiedDataViewV2.create(
                data_view_id=_stable_id(
                    "analysis-calculation-view",
                    {
                        "snapshot": snapshot.content_hash,
                        "calculation": calculation.calculation_id,
                    },
                ),
                kind="metric_set",
                title_key="analysis.summary." + calculation.formula_id,
                subject_refs=subjects,
                columns=(
                    VerifiedDataColumnV1(
                        column_id=calculation.formula_id,
                        semantic_field_id=metric.metric_id,
                        label_key=f"metric.{metric.metric_id}",
                        value_type="decimal",
                        unit=calculation.unit,
                        sensitivity="internal",
                    ),
                ),
                rows=(
                    VerifiedDataRowV2(
                        row_id=calculation.calculation_id,
                        subject_ref=subjects[0] if len(subjects) == 1 else None,
                        cells=(
                            VerifiedDataCellV2(
                                column_id=calculation.formula_id,
                                value_type="decimal",
                                value=calculation.result_decimal,
                                status="supported",
                                evidence_ids=calculation.input_evidence_ids,
                                calculation_id=calculation.calculation_id,
                                metric_id=metric.metric_id,
                                metric_definition_version=metric.definition_version,
                                period_start=min(item.period_start for item in observations),
                                period_end=max(item.period_end for item in observations),
                            ),
                        ),
                    ),
                ),
                source_calculation_ids=(calculation.calculation_id,),
            )
        )
    return tuple(views)


def _deliverable_output(
    snapshot: VerifiedAnalysisSnapshotV3,
    candidates: AnalysisCandidateSetV2,
    verification: AnalysisVerificationResultV3,
    *,
    data_views: tuple[VerifiedDataViewV2, ...],
    limitations: tuple[AnalysisLimitationV1, ...],
    produced_at: datetime,
) -> AnalysisOutputEnvelopeV2:
    limited = bool(limitations)
    identity = {
        "analysis_input_ref": snapshot.analysis_input.to_ref().model_dump(mode="json"),
        "candidate_set_ref": candidates.to_ref().model_dump(mode="json"),
        "verification_ref": verification.to_ref().model_dump(mode="json"),
        "snapshot_ref": snapshot.to_ref().model_dump(mode="json"),
        "data_view_hashes": tuple(item.content_hash for item in data_views),
        "produced_at": produced_at.isoformat(),
    }
    return AnalysisOutputEnvelopeV2.create_from_verified_snapshot(
        verified_snapshot=snapshot,
        analysis_output_id=_stable_id("analysis-output", identity),
        revision=1,
        outcome="deliverable_with_limitations" if limited else "deliverable",
        verified_data_views=data_views,
        limitations=limitations,
        reason_codes=(
            "ANALYSIS_V2_OUTPUT_VERIFIED_WITH_LIMITATIONS"
            if limited
            else "ANALYSIS_V2_OUTPUT_VERIFIED",
        ),
        produced_at=produced_at,
    )


def with_period_sum_calculation(
    snapshot: VerifiedAnalysisSnapshotV3,
    *,
    metric_id: str,
    window_role: Literal["primary", "previous_period", "year_over_year"] | None = None,
) -> VerifiedAnalysisSnapshotV3:
    """Add one exact sum over a legacy month range or one verified report role."""

    resolved = VerifiedAnalysisSnapshotV3.model_validate(
        snapshot.model_dump(mode="python", round_trip=True)
    )
    evidence_by_id = {item.evidence_id: item for item in resolved.analysis_input.evidence.items}
    if window_role is None:
        if any(item.formula_id == metric_id for item in resolved.calculations):
            raise ValueError("period_sum metric calculation already exists")
        coverage = tuple(
            item
            for item in resolved.analysis_input.evidence.requirement_coverage
            if item.metric_id == metric_id
        )
        if len(coverage) != 1:
            raise ValueError("period_sum requires exactly one requested metric coverage")
        try:
            ordered = tuple(
                sorted(
                    (evidence_by_id[item] for item in coverage[0].matching_item_ids),
                    key=lambda item: (
                        item.candidate.content.observation.period_start,
                        item.candidate.content.observation.observation_id,
                    ),
                )
            )
        except KeyError as exc:
            raise ValueError("period_sum Evidence does not resolve in the governed Bundle") from exc
    else:
        ordered = tuple(
            sorted(
                (
                    item
                    for item in resolved.analysis_input.evidence.items
                    if item.candidate.content.observation.metric_id == metric_id
                    and item.candidate.content.observation.report_window is not None
                    and item.candidate.content.observation.report_window.window_role == window_role
                ),
                key=lambda item: item.candidate.content.observation.report_window.point_index,
            )
        )
        if any(
            calculation.formula_id == metric_id
            and calculation.input_evidence_ids == tuple(item.evidence_id for item in ordered)
            for calculation in resolved.calculations
        ):
            raise ValueError("period_sum report role calculation already exists")
    if not ordered:
        raise ValueError("period_sum requires requested monthly Evidence")
    observations = tuple(item.candidate.content.observation for item in ordered)
    if any(item.value_decimal is None for item in observations):
        raise ValueError("period_sum requires present Decimal monthly observations")
    observation_kinds = {item.observation_kind for item in observations}
    if len(observation_kinds) != 1:
        raise ValueError("period_sum inputs must share one observation kind")
    result = sum(
        (item.value_decimal for item in observations if item.value_decimal is not None),
        Decimal("0"),
    )
    input_evidence_ids = tuple(item.evidence_id for item in ordered)
    input_observation_refs = tuple(item.observation_id for item in observations)
    input_observation_hashes = tuple(item.candidate.observation_member_hash for item in ordered)
    calculation_identity = {
        "calculation_kind": "period_sum",
        "formula_id": metric_id,
        "input_evidence_ids": input_evidence_ids,
        "input_observation_refs": input_observation_refs,
        "input_observation_hashes": input_observation_hashes,
        "result_decimal": str(result),
        "window_role": window_role,
    }
    source_unit = observations[0].unit_code
    unit = (
        None
        if metric_id in {"sales_amount_total", "sales_actual_payable_total"}
        and source_unit == "UNCONFIRMED"
        else source_unit
    )
    calculation = CalculationLineageV3(
        calculation_id=_stable_id("period-sum", calculation_identity),
        calculation_kind="period_sum",
        formula_id=metric_id,
        input_evidence_ids=input_evidence_ids,
        input_observation_refs=input_observation_refs,
        input_observation_kind=next(iter(observation_kinds)),
        input_observation_hashes=input_observation_hashes,
        result_decimal=result,
        unit=unit,
    )
    payload = resolved.model_dump(
        mode="python",
        round_trip=True,
        exclude={"schema_version", "content_hash", "verified_snapshot_id", "calculations"},
    )
    return VerifiedAnalysisSnapshotV3.create(
        **payload,
        verified_snapshot_id=_stable_id(
            "verified-analysis-period-sum",
            {
                "source_snapshot_ref": resolved.to_ref().model_dump(mode="json"),
                "calculation": calculation.model_dump(mode="json"),
            },
        ),
        calculations=(*resolved.calculations, calculation),
    )


def with_monthly_summary(snapshot: VerifiedAnalysisSnapshotV3) -> VerifiedAnalysisSnapshotV3:
    """Extend the existing verified period sum without reading another source."""
    (anchor,) = snapshot.calculations
    evidence = {item.evidence_id: item for item in snapshot.analysis_input.evidence.items}
    points = tuple(
        (
            evidence[key].candidate.content.observation.period_start,
            evidence[key].candidate.content.observation.value_decimal,
        )
        for key in anchor.input_evidence_ids
    )
    statistics = monthly_statistics(points, unit=anchor.unit)
    if snapshot.analysis_input.directive.period_comparison == "calendar_halves":
        statistics += calendar_half_statistics(points, unit=anchor.unit)
    calculations = tuple(
        CalculationLineageV3(
            calculation_id=_stable_id(
                "monthly-summary", {"anchor": anchor.calculation_id, "formula": item.formula_id}
            ),
            formula_id=item.formula_id,
            input_evidence_ids=anchor.input_evidence_ids,
            result_decimal=item.value,
            unit=item.unit,
        )
        for item in statistics
    )
    payload = snapshot.model_dump(
        mode="python",
        round_trip=True,
        exclude={"schema_version", "content_hash", "verified_snapshot_id", "calculations"},
    )
    return VerifiedAnalysisSnapshotV3.create(
        **payload,
        verified_snapshot_id=_stable_id(
            "verified-monthly-summary", {"source": snapshot.content_hash}
        ),
        calculations=(*snapshot.calculations, *calculations),
    )


def calculate_two_period_change(
    baseline: Decimal,
    current: Decimal,
) -> tuple[Decimal, Decimal | None]:
    """Return exact absolute change and a four-place HALF_UP percentage."""

    if not isinstance(baseline, Decimal) or not isinstance(current, Decimal):
        raise TypeError("period comparison values must be Decimal")
    if not baseline.is_finite() or not current.is_finite():
        raise ValueError("period comparison values must be finite")
    absolute = current - baseline
    if baseline == 0:
        return absolute, None
    percent = (absolute / baseline * Decimal("100")).quantize(
        Decimal("0.0001"),
        rounding=ROUND_HALF_UP,
    )
    return absolute, percent


def with_two_month_comparison(
    snapshot: VerifiedAnalysisSnapshotV3,
    *,
    metric_id: str,
) -> VerifiedAnalysisSnapshotV3:
    """Freeze an exact same-governance comparison over two natural months."""

    resolved = VerifiedAnalysisSnapshotV3.model_validate(
        snapshot.model_dump(mode="python", round_trip=True)
    )
    is_report_v2 = all(
        getattr(item.candidate.content.observation.report_window, "schema_version", None)
        == "analytics-report-window.v2"
        for item in resolved.analysis_input.evidence.items
    )
    if resolved.calculations and not is_report_v2:
        raise ValueError("two-month comparison requires an uncalculated source snapshot")
    evidence = tuple(
        sorted(
            (
                item
                for item in resolved.analysis_input.evidence.items
                if item.candidate.content.observation.metric_id == metric_id
                and (
                    not is_report_v2
                    or item.candidate.content.observation.report_window.window_role
                    in {"primary", "previous_period", "year_over_year"}
                )
            ),
            key=lambda item: (
                item.candidate.content.observation.period_start,
                item.candidate.content.observation.observation_id,
            ),
        )
    )
    if len(evidence) != 2:
        raise ValueError("two-month comparison requires exactly two monthly observations")
    observations = tuple(item.candidate.content.observation for item in evidence)
    if any(item.value_decimal is None for item in observations):
        raise ValueError("two-month comparison requires present Decimal observations")
    baseline = observations[0].value_decimal
    current = observations[1].value_decimal
    assert baseline is not None
    assert current is not None
    absolute, percent = calculate_two_period_change(baseline, current)
    evidence_ids = tuple(item.evidence_id for item in evidence)
    amount_metric = metric_id in {"sales_amount_total", "sales_actual_payable_total"}
    absolute_unit = (
        None
        if amount_metric and observations[0].unit_code == "UNCONFIRMED"
        else observations[0].unit_code
    )
    absolute_calculation = CalculationLineageV3(
        calculation_id=_stable_id(
            "period-absolute-change",
            {
                "source_snapshot_ref": resolved.to_ref().model_dump(mode="json"),
                "metric_id": metric_id,
                "evidence_ids": evidence_ids,
                "result": str(absolute),
            },
        ),
        calculation_kind="registered_formula",
        formula_id=PERIOD_ABSOLUTE_CHANGE_FORMULA_ID,
        input_evidence_ids=evidence_ids,
        result_decimal=absolute,
        unit=absolute_unit,
    )
    calculations = [absolute_calculation]
    if percent is not None:
        calculations.append(
            CalculationLineageV3(
                calculation_id=_stable_id(
                    "period-percent-change",
                    {
                        "source_snapshot_ref": resolved.to_ref().model_dump(mode="json"),
                        "metric_id": metric_id,
                        "evidence_ids": evidence_ids,
                        "result": str(percent),
                    },
                ),
                calculation_kind="registered_formula",
                formula_id=PERIOD_PERCENT_CHANGE_FORMULA_ID,
                input_evidence_ids=evidence_ids,
                result_decimal=percent,
                unit="percent",
            )
        )
    limitations = resolved.limitations
    if percent is None:
        limitations = tuple(
            dict.fromkeys(
                (
                    *limitations,
                    PERIOD_PERCENT_CHANGE_UNDEFINED_ZERO_BASELINE,
                )
            )
        )
    payload = resolved.model_dump(
        mode="python",
        round_trip=True,
        exclude={
            "schema_version",
            "content_hash",
            "verified_snapshot_id",
            "calculations",
            "limitations",
        },
    )
    return VerifiedAnalysisSnapshotV3.create(
        **payload,
        verified_snapshot_id=_stable_id(
            "verified-analysis-period-comparison",
            {
                "source_snapshot_ref": resolved.to_ref().model_dump(mode="json"),
                "calculations": tuple(item.model_dump(mode="json") for item in calculations),
            },
        ),
        calculations=(*resolved.calculations, *calculations),
        limitations=limitations,
    )


def _terminal_output(
    analysis_input: AnalysisInput,
    candidates: AnalysisCandidateSetV2,
    verification: AnalysisVerificationResultV3,
    snapshot_result: AnalysisSnapshotBuildResultV3,
    *,
    produced_at: datetime,
) -> AnalysisOutputEnvelopeV2:
    if snapshot_result.snapshot is not None:
        raise ValueError("terminal Analysis Snapshot result cannot carry a Snapshot")
    outcome = "not_ready" if snapshot_result.outcome == "not_ready" else "refused"
    reason_codes = tuple(dict.fromkeys(snapshot_result.reason_codes))
    identity = {
        "analysis_input_ref": analysis_input.to_ref().model_dump(mode="json"),
        "candidate_set_ref": candidates.to_ref().model_dump(mode="json"),
        "verification_ref": verification.to_ref().model_dump(mode="json"),
        "snapshot_build_hash": snapshot_result.build_result_hash,
        "outcome": outcome,
        "produced_at": produced_at.isoformat(),
    }
    return AnalysisOutputEnvelopeV2.create(
        analysis_output_id=_stable_id("analysis-output", identity),
        revision=1,
        request_ref=analysis_input.request_ref,
        plan_ref=analysis_input.plan_ref,
        scope_grant_ref=analysis_input.scope_grant_ref,
        runtime_ref=analysis_input.runtime_lineage_ref,
        outcome=outcome,
        reason_codes=reason_codes,
        produced_at=produced_at,
    )


def _build_monthly_sales_view(snapshot: VerifiedAnalysisSnapshotV3) -> VerifiedDataViewV2:
    analysis_input = snapshot.analysis_input
    metric_versions = {
        item.metric_id: item.definition_version for item in analysis_input.directive.metric_refs
    }
    dimension_versions = {
        item.dimension_id: item.definition_version
        for item in analysis_input.directive.dimension_refs
    }
    if tuple(metric_versions) != P0_SALES_METRIC_IDS:
        raise ValueError("Analysis output requires the exact P0 sales metric set and order")
    if tuple(dimension_versions) != P0_SALES_DIMENSION_IDS:
        raise ValueError("Analysis output requires the exact P0 sales dimension set")
    if len(analysis_input.directive.subject_refs) != 1:
        raise ValueError("the P0 monthly sales view requires one governed subject")
    subject_ref = analysis_input.directive.subject_refs[0]

    facts_by_evidence = {
        item.evidence_ref.evidence_id: item for item in snapshot.candidate_set.facts
    }
    verified_claim_ids = {item.claim_id for item in snapshot.verified_claims}
    months: dict[
        str,
        dict[str, tuple[GovernedEvidenceItemV2, CandidateFactV2 | None]],
    ] = {}
    month_periods: dict[str, tuple[date, date]] = {}
    for evidence in analysis_input.evidence.items:
        if evidence.candidate.subject_refs != (subject_ref,):
            raise ValueError("P0 monthly Evidence must bind the governed sales subject")
        observation = evidence.candidate.content.observation
        metric_id = observation.metric_id
        if metric_id not in metric_versions:
            raise ValueError("Analysis Evidence contains a metric outside the P0 output scope")
        if observation.metric_definition_version != metric_versions[metric_id]:
            raise ValueError("Analysis Evidence metric version does not match the Directive")
        coordinates = tuple(
            item
            for item in observation.dimension_coordinates
            if item.dimension_id == _SALES_MONTH
            and item.dimension_definition_version == dimension_versions[_SALES_MONTH]
        )
        if len(coordinates) != 1:
            raise ValueError("each P0 observation requires one exact sales_month coordinate")
        month = coordinates[0].coordinate_value
        period = (observation.period_start, observation.period_end)
        if month in month_periods and month_periods[month] != period:
            raise ValueError("one sales_month coordinate cannot describe multiple periods")
        month_periods[month] = period
        slots = months.setdefault(month, {})
        if metric_id in slots:
            raise ValueError("P0 monthly output cannot contain duplicate metric observations")
        fact = facts_by_evidence.get(evidence.evidence_id)
        if observation.null_state == "present":
            if fact is None or fact.claim_id not in verified_claim_ids:
                raise ValueError("present P0 observation requires one verified fact")
        elif fact is not None:
            raise ValueError("non-present P0 observation cannot carry a verified fact")
        slots[metric_id] = (evidence, fact)

    if not months:
        raise ValueError("P0 monthly output requires governed observations")
    expected_metrics = set(P0_SALES_METRIC_IDS)
    if any(set(slots) != expected_metrics for slots in months.values()):
        raise ValueError("each sales_month row requires exactly the six P0 metrics")

    columns = (
        VerifiedDataColumnV1(
            column_id=_SALES_MONTH,
            semantic_field_id=_SALES_MONTH,
            label_key=f"dimension.{_SALES_MONTH}",
            value_type="string",
            unit=None,
            sensitivity="internal",
        ),
        *(
            VerifiedDataColumnV1(
                column_id=metric_id,
                semantic_field_id=metric_id,
                label_key=f"metric.{metric_id}",
                value_type="decimal",
                unit=_metric_unit(months, metric_id),
                sensitivity="internal",
            )
            for metric_id in P0_SALES_METRIC_IDS
        ),
    )
    rows = tuple(
        _build_month_row(
            month,
            months[month],
            month_periods[month],
            dimension_version=dimension_versions[_SALES_MONTH],
            subject_ref=subject_ref,
        )
        for month in sorted(months, key=lambda value: (month_periods[value][0], value))
    )
    identity = {
        "snapshot_ref": snapshot.to_ref().model_dump(mode="json"),
        "months": tuple(month for month in sorted(months)),
        "metric_ids": P0_SALES_METRIC_IDS,
    }
    return VerifiedDataViewV2.create(
        data_view_id=_stable_id("analysis-data-view", identity),
        kind="time_series",
        title_key="analysis.p0_monthly_sales",
        subject_refs=(subject_ref,),
        columns=columns,
        rows=rows,
    )


def _build_monthly_metric_view(snapshot: VerifiedAnalysisSnapshotV3) -> VerifiedDataViewV2:
    analysis_input = snapshot.analysis_input
    metric_refs = analysis_input.directive.metric_refs
    dimension_refs = analysis_input.directive.dimension_refs
    if len(metric_refs) != 1 or len(dimension_refs) != 1:
        raise ValueError("governed LF Analysis requires one metric and one month dimension")
    metric_ref = metric_refs[0]
    dimension_ref = dimension_refs[0]
    if metric_ref.metric_id not in {
        "sales_order_count",
        "sales_amount_total",
        "sales_actual_payable_total",
        "shipment_count",
        "delivery_quantity_total",
    }:
        raise ValueError("governed LF Analysis metric is not approved")
    facts_by_evidence = {
        item.evidence_ref.evidence_id: item for item in snapshot.candidate_set.facts
    }
    verified_claim_ids = {item.claim_id for item in snapshot.verified_claims}
    monthly: list[tuple[str, GovernedEvidenceItemV2, CandidateFactV2]] = []
    for evidence in analysis_input.evidence.items:
        observation = evidence.candidate.content.observation
        if (
            observation.metric_id != metric_ref.metric_id
            or observation.metric_definition_version != metric_ref.definition_version
        ):
            raise ValueError("governed LF Evidence metric exceeds the Directive")
        coordinates = tuple(
            item
            for item in observation.dimension_coordinates
            if item.dimension_id == dimension_ref.dimension_id
            and item.dimension_definition_version == dimension_ref.definition_version
        )
        if len(coordinates) != 1 or not isinstance(coordinates[0].coordinate_value, str):
            raise ValueError("governed LF observation requires one month coordinate")
        fact = facts_by_evidence.get(evidence.evidence_id)
        if (
            fact is None
            or fact.claim_id not in verified_claim_ids
            or observation.null_state != "present"
            or observation.value_decimal is None
        ):
            raise ValueError("governed LF monthly observation requires one verified Decimal fact")
        monthly.append((coordinates[0].coordinate_value, evidence, fact))
    monthly.sort(
        key=lambda item: (
            item[1].candidate.content.observation.period_start,
            item[0],
        )
    )
    if not monthly or len({item[0] for item in monthly}) != len(monthly):
        raise ValueError("governed LF month coordinates must be present and unique")
    amount_metric = metric_ref.metric_id in {
        "sales_amount_total",
        "sales_actual_payable_total",
    }
    units = {item[1].candidate.content.observation.unit_code for item in monthly}
    if len(units) != 1:
        raise ValueError("one governed LF metric cannot mix units across months")
    source_unit = next(iter(units))
    metric_unit = None if amount_metric and source_unit == "UNCONFIRMED" else source_unit
    columns = (
        VerifiedDataColumnV1(
            column_id=dimension_ref.dimension_id,
            semantic_field_id=dimension_ref.dimension_id,
            label_key=f"dimension.{dimension_ref.dimension_id}",
            value_type="string",
            unit=None,
            sensitivity="internal",
        ),
        VerifiedDataColumnV1(
            column_id=metric_ref.metric_id,
            semantic_field_id=metric_ref.metric_id,
            label_key=f"metric.{metric_ref.metric_id}",
            value_type="decimal",
            unit=metric_unit,
            sensitivity="internal",
        ),
    )
    rows = tuple(
        VerifiedDataRowV2(
            row_id=_stable_id(
                "analysis-data-row",
                {
                    "dimension_id": dimension_ref.dimension_id,
                    "month": month,
                    "evidence_id": evidence.evidence_id,
                },
            ),
            subject_ref=(
                evidence.candidate.subject_refs[0]
                if len(evidence.candidate.subject_refs) == 1
                else None
            ),
            cells=(
                VerifiedDataCellV2(
                    column_id=dimension_ref.dimension_id,
                    value_type="string",
                    value=month,
                    status="supported",
                    evidence_ids=(evidence.evidence_id,),
                    dimension_id=dimension_ref.dimension_id,
                    dimension_definition_version=dimension_ref.definition_version,
                    period_start=fact.period_start,
                    period_end=fact.period_end,
                ),
                VerifiedDataCellV2(
                    column_id=metric_ref.metric_id,
                    value_type="decimal",
                    value=fact.value_decimal,
                    status="supported",
                    evidence_ids=(evidence.evidence_id,),
                    metric_id=metric_ref.metric_id,
                    metric_definition_version=metric_ref.definition_version,
                    period_start=fact.period_start,
                    period_end=fact.period_end,
                ),
            ),
        )
        for month, evidence, fact in monthly
    )
    identity = {
        "snapshot_ref": snapshot.to_ref().model_dump(mode="json"),
        "metric_id": metric_ref.metric_id,
        "dimension_id": dimension_ref.dimension_id,
    }
    subject_refs = tuple(
        dict.fromkeys(
            subject
            for evidence in analysis_input.evidence.items
            for subject in evidence.candidate.subject_refs
        )
    )
    return VerifiedDataViewV2.create(
        data_view_id=_stable_id("analysis-data-view", identity),
        kind="time_series",
        title_key=f"analysis.{metric_ref.metric_id}_by_month",
        subject_refs=subject_refs,
        columns=columns,
        rows=rows,
    )


def _build_month_row(
    month: str,
    slots: dict[str, tuple[GovernedEvidenceItemV2, CandidateFactV2 | None]],
    period: tuple[date, date],
    *,
    dimension_version: str,
    subject_ref: str,
) -> VerifiedDataRowV2:
    period_start, period_end = period
    month_evidence_ids = tuple(slots[metric_id][0].evidence_id for metric_id in P0_SALES_METRIC_IDS)
    cells: list[VerifiedDataCellV2] = [
        VerifiedDataCellV2(
            column_id=_SALES_MONTH,
            value_type="string",
            value=month,
            status="supported",
            evidence_ids=month_evidence_ids,
            dimension_id=_SALES_MONTH,
            dimension_definition_version=dimension_version,
            period_start=period_start,
            period_end=period_end,
        )
    ]
    for metric_id in P0_SALES_METRIC_IDS:
        evidence, fact = slots[metric_id]
        observation = evidence.candidate.content.observation
        if fact is None:
            cells.append(
                VerifiedDataCellV2(
                    column_id=metric_id,
                    value_type="decimal",
                    status="missing",
                    metric_id=metric_id,
                    metric_definition_version=observation.metric_definition_version,
                    period_start=observation.period_start,
                    period_end=observation.period_end,
                    reason_code=_MISSING_OBSERVATION,
                )
            )
            continue
        cells.append(
            VerifiedDataCellV2(
                column_id=metric_id,
                value_type="decimal",
                value=fact.value_decimal,
                status="supported",
                evidence_ids=(fact.evidence_ref.evidence_id,),
                metric_id=fact.metric_id,
                metric_definition_version=fact.metric_definition_version,
                period_start=fact.period_start,
                period_end=fact.period_end,
            )
        )
    return VerifiedDataRowV2(
        row_id=_stable_id(
            "analysis-data-row",
            {
                "sales_month": month,
                "period_start": period_start.isoformat(),
                "period_end": period_end.isoformat(),
            },
        ),
        subject_ref=subject_ref,
        cells=tuple(cells),
    )


def _build_standard_report_metric_views(
    snapshot: VerifiedAnalysisSnapshotV3,
    *,
    metric_id: str,
) -> tuple[VerifiedDataViewV2, ...]:
    evidence_by_id = {item.evidence_id: item for item in snapshot.analysis_input.evidence.items}
    metric_ref = snapshot.analysis_input.directive.metric_refs[0]
    subject_refs = tuple(
        dict.fromkeys(
            subject
            for item in snapshot.analysis_input.evidence.items
            for subject in item.candidate.subject_refs
        )
    )
    views: list[VerifiedDataViewV2] = []
    for role in ("primary", "previous_period", "year_over_year"):
        matching = tuple(
            item
            for item in snapshot.calculations
            if item.formula_id == metric_id
            and item.input_evidence_ids
            and evidence_by_id[
                item.input_evidence_ids[0]
            ].candidate.content.observation.report_window.window_role
            == role
        )
        if not matching and role != "primary":
            continue
        if len(matching) != 1:
            raise ValueError("standard report requires one verified sum for each core period")
        calculation = matching[0]
        observations = tuple(
            evidence_by_id[item].candidate.content.observation
            for item in calculation.input_evidence_ids
        )
        views.append(
            VerifiedDataViewV2.create(
                data_view_id=_stable_id(
                    "analysis-report-summary",
                    {"snapshot_ref": snapshot.to_ref().model_dump(mode="json"), "role": role},
                ),
                kind="metric_set",
                title_key=f"analysis.report.{role}",
                subject_refs=subject_refs,
                columns=(
                    VerifiedDataColumnV1(
                        column_id=metric_id,
                        semantic_field_id=metric_id,
                        label_key=f"metric.{metric_id}",
                        value_type="decimal",
                        unit=calculation.unit,
                        sensitivity="internal",
                    ),
                ),
                rows=(
                    VerifiedDataRowV2(
                        row_id=_stable_id(
                            "analysis-report-summary-row",
                            {"calculation_id": calculation.calculation_id},
                        ),
                        subject_ref=subject_refs[0] if len(subject_refs) == 1 else None,
                        cells=(
                            VerifiedDataCellV2(
                                column_id=metric_id,
                                value_type="decimal",
                                value=calculation.result_decimal,
                                status="supported",
                                evidence_ids=calculation.input_evidence_ids,
                                calculation_id=calculation.calculation_id,
                                metric_id=metric_ref.metric_id,
                                metric_definition_version=metric_ref.definition_version,
                                period_start=min(item.period_start for item in observations),
                                period_end=max(item.period_end for item in observations),
                            ),
                        ),
                    ),
                ),
                source_calculation_ids=(calculation.calculation_id,),
            )
        )
    for role in ("trend", "year_over_year"):
        if role == "year_over_year" and any(
            view.title_key == "analysis.report.year_over_year" for view in views
        ):
            continue
        evidence = tuple(
            sorted(
                (
                    item
                    for item in snapshot.analysis_input.evidence.items
                    if item.candidate.content.observation.report_window is not None
                    and item.candidate.content.observation.report_window.window_role == role
                ),
                key=lambda item: item.candidate.content.observation.report_window.point_index,
            )
        )
        if not evidence:
            continue
        unit = evidence[0].candidate.content.observation.unit_code
        views.append(
            VerifiedDataViewV2.create(
                data_view_id=_stable_id(
                    "analysis-report-series",
                    {"snapshot_ref": snapshot.to_ref().model_dump(mode="json"), "role": role},
                ),
                kind="time_series",
                title_key=f"analysis.report.{role}",
                subject_refs=subject_refs,
                columns=(
                    VerifiedDataColumnV1(
                        column_id=metric_id,
                        semantic_field_id=metric_id,
                        label_key=f"metric.{metric_id}",
                        value_type="decimal",
                        unit=unit,
                        sensitivity="internal",
                    ),
                ),
                rows=tuple(
                    VerifiedDataRowV2(
                        row_id=_stable_id(
                            "analysis-report-series-row",
                            {"evidence_id": item.evidence_id},
                        ),
                        subject_ref=(
                            item.candidate.subject_refs[0]
                            if len(item.candidate.subject_refs) == 1
                            else None
                        ),
                        cells=(
                            VerifiedDataCellV2(
                                column_id=metric_id,
                                value_type="decimal",
                                value=item.candidate.content.observation.value_decimal,
                                status="supported",
                                evidence_ids=(item.evidence_id,),
                                metric_id=metric_ref.metric_id,
                                metric_definition_version=metric_ref.definition_version,
                                period_start=item.candidate.content.observation.period_start,
                                period_end=item.candidate.content.observation.period_end,
                            ),
                        ),
                    )
                    for item in evidence
                ),
            )
        )
    return tuple(views)


def _metric_unit(
    months: dict[
        str,
        dict[str, tuple[GovernedEvidenceItemV2, CandidateFactV2 | None]],
    ],
    metric_id: str,
) -> str:
    units = {
        slots[metric_id][0].candidate.content.observation.unit_code for slots in months.values()
    }
    if len(units) != 1:
        raise ValueError("one P0 metric column cannot mix units across months")
    return next(iter(units))


def _build_limitations(
    snapshot: VerifiedAnalysisSnapshotV3,
    data_views: tuple[VerifiedDataViewV2, ...],
) -> tuple[AnalysisLimitationV1, ...]:
    facts = snapshot.candidate_set.facts
    evidence_items = snapshot.analysis_input.evidence.items
    limitations = []
    for code in snapshot.limitations:
        if code.startswith("REPORT_SECTION_"):
            limitations.append(
                AnalysisLimitationV1(
                    limitation_id=_stable_id("analysis-limitation", {"code": code}),
                    code=code,
                    message=code,
                    severity="warning",
                    related_claim_ids=(),
                    related_data_view_ids=(),
                    evidence_ids=(),
                )
            )
            continue
        related_facts = tuple(item for item in facts if code in item.limitation_codes)
        evidence_ids = {item.evidence_ref.evidence_id for item in related_facts}
        for evidence in evidence_items:
            observation = evidence.candidate.content.observation
            upstream_codes = {
                *evidence.candidate.warning_codes,
                *evidence.candidate.limitation_codes,
                *evidence.admission_limitation_codes,
                *observation.limitation_codes,
            }
            if code in upstream_codes or (
                code == _MISSING_OBSERVATION and observation.null_state != "present"
            ):
                evidence_ids.add(evidence.evidence_id)
        limitations.append(
            AnalysisLimitationV1(
                limitation_id=_stable_id(
                    "analysis-limitation",
                    {"snapshot_ref": snapshot.to_ref().model_dump(mode="json"), "code": code},
                ),
                code=code,
                message=code,
                severity="warning",
                related_claim_ids=_bounded_complete_refs(item.claim_id for item in related_facts),
                related_data_view_ids=tuple(item.data_view_id for item in data_views),
                evidence_ids=_bounded_complete_refs(evidence_ids),
            )
        )
    return tuple(limitations)


def _stable_id(prefix: str, value: object) -> str:
    return f"{prefix}-{canonical_sha256(value)[:24]}"


def _bounded_complete_refs(values: Iterable[str]) -> tuple[str, ...]:
    """Keep a complete bounded relation or defer its full closure to the Snapshot."""

    resolved = tuple(sorted(set(values)))
    return resolved if len(resolved) <= 256 else ()
