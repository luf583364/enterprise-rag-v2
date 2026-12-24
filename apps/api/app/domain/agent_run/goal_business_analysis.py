"""Exact scalar Analysis over policy-protected per-order Evidence."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
import operator
from app.domain.agent_run.claims_v3 import _complete_month_periods, _period_sum_unit
from app.domain.query_routing.analysis_binding import (
    ANALYSIS_GOALS,
    AnalysisAnswerV1,
    AnalysisPeriodV1,
    SALES_AMOUNT,
    REVIEW_MONTHS,
)
from app.domain.analytics.monthly_summary import SALES_METRICS
from app.domain.analytics.time_model import recent_complete_months
from app.domain.observability.sink import observe_result
from app.domain.observability.operation_result_projection import goal_entry_analysis


from datetime import datetime, timedelta
from typing import Literal

from pydantic import Field, model_validator, model_serializer
from app.domain.agent_run.product_trend_analysis import analyze_product_trend
from app.domain.entity_registry.relations import ResultRelationProofV1

from app.domain.agent_run.execution_result import (
    AggregateMetricsPayload,
    BusinessRecordsPayload,
    OrderRangeRecordsPayloadV1,
)
from app.domain.db.lf_order_detail import DETAIL_GOAL_RULES
from app.domain.evidence.citation_mapper import CitationProjection
from app.domain.evidence.goal_business_records import (
    GoalBusinessEvidenceBatchV1,
    GoalBusinessEvidenceBatchV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.route_plan import RoutePlanV3
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3


def matches_business_payload(
    goal_type: str,
    payload: BusinessRecordsPayload | OrderRangeRecordsPayloadV1 | AggregateMetricsPayload | None,
) -> bool:
    """Keep the Evidence → Analysis and Analysis → Delivery goal families identical."""
    if goal_type in ANALYSIS_GOALS:
        return payload is None or isinstance(payload, AggregateMetricsPayload)
    if isinstance(payload, OrderRangeRecordsPayloadV1):
        return goal_type == "business.order.lookup"
    return (goal_type == "business.order.lookup" or goal_type in DETAIL_GOAL_RULES) and (
        payload is None or isinstance(payload, BusinessRecordsPayload)
    )


def _review_insights(payload, period):
    """Only compare verified, consecutive monthly sales amounts in the offered scope."""
    if period is None:
        return ()
    window = recent_complete_months(period.end_exclusive, REVIEW_MONTHS)
    if period.start != window.start or not isinstance(payload, AggregateMetricsPayload):
        raise ValueError("SALES_REVIEW_SCOPE_INVALID")
    expected = [
        recent_complete_months(period.end_exclusive, n).start.strftime("%Y-%m")
        for n in range(REVIEW_MONTHS, 0, -1)
    ]
    if not payload.metrics or payload.metrics[0].metric_id != SALES_AMOUNT:
        raise ValueError("SALES_REVIEW_METRIC_INVALID")
    total, *months = payload.metrics
    keys = [f"{SALES_AMOUNT}@{label}" for label in expected]
    ids = [item.metric_id for item in months]
    if any(key not in keys for key in ids) or any(m.unit != "CNY" for m in payload.metrics):
        raise ValueError("SALES_REVIEW_EVIDENCE_INVALID")
    if ids != [key for key in keys if key in ids]:
        raise ValueError("SALES_REVIEW_ORDER_INVALID")
    covered = {item.metric_id for item in months if item.value is not None}
    missing = [period for key, period in zip(keys, expected, strict=True) if key not in covered]
    if missing:
        return (
            f"月份数据不完整，缺少{'、'.join(missing)}，仅列出已有金额，无法判断整个期间的变化。",
        )
    if total.value is None:
        raise ValueError("SALES_REVIEW_TOTAL_MISMATCH")
    with localcontext() as arithmetic:
        arithmetic.prec = 50
        first, previous, last = (Decimal(str(m.value)) for m in months)
        if first + previous + last != Decimal(str(total.value)):
            raise ValueError("SALES_REVIEW_TOTAL_MISMATCH")

        def change(base, label):
            delta = last - base
            if not delta:
                return f"与{label}持平"
            direction = "增加" if delta > 0 else "减少"
            amount = abs(delta)
            amount_text = f"{amount / 10000:f} 万元" if amount % 10000 == 0 else f"{amount:,f} 元"
            if base <= 0:
                return f"比{label}{direction} {amount_text}，基数非正，不计算变化率"
            rate = f"{abs(delta / base) * 100:.2f}".rstrip("0").rstrip(".")
            return f"比{label}{direction} {amount_text}，{'上升' if delta > 0 else '下降'} {rate}%"

        movement = (
            "先升后降"
            if first < previous > last
            else "先降后升"
            if first > previous < last
            else "逐月上升"
            if first < previous < last
            else "逐月下降"
            if first > previous > last
            else "有月份持平"
        )
        return (
            f"销售额{movement}。{expected[2]} {change(previous, expected[1])}，"
            f"{change(first, expected[0])}。",
        )


class VerifiedMonthlyAnswerV1(ContractModel):
    request: AnalysisAnswerV1
    threshold_reply_ref: ContractId | None = Field(default=None, exclude_if=lambda v: v is None)
    period: AnalysisPeriodV1
    metric_id: ContractId
    missing: tuple[str, ...] = ()
    mean: str | None = None
    satisfied: bool | None = None
    monthly_satisfied: tuple[bool, ...] | None = Field(default=None, exclude_if=lambda v: v is None)
    threshold_shortfall: str | None = Field(default=None, exclude_if=lambda v: v is None)


def _monthly_answer(
    request, period, metric_id, query, payload, *, threshold_reply_ref=None, include_shortfall=True
):
    if not isinstance(payload, AggregateMetricsPayload) or not payload.metrics:
        raise ValueError("LF_ANSWER_EVIDENCE_MISSING")
    total, *rows = payload.metrics
    if total.metric_id != metric_id or not total.unit or total.previous_value is not None:
        raise ValueError("LF_ANSWER_METRIC_MISMATCH")
    if _period_sum_unit(metric_id, total.unit) is None:
        raise ValueError("LF_ANSWER_UNIT_UNCONFIRMED")
    periods = _complete_month_periods(period.start, period.end_exclusive - timedelta(days=1))
    expected = [start.strftime("%Y-%m") for start, _ in periods]
    by_month = {row.metric_id: row for row in rows}
    ids = [f"{metric_id}@{month}" for month in expected]
    if (
        len(rows) != len(by_month)
        or list(by_month) != [k for k in ids if k in by_month]
        or any(row.unit != total.unit for row in rows)
    ):
        raise ValueError("LF_ANSWER_MONTH_MISMATCH")
    missing = tuple(
        month
        for month, key in zip(expected, ids, strict=True)
        if key not in by_month or by_month[key].value is None
    )
    result = dict(
        request=request,
        period=period,
        metric_id=metric_id,
        missing=missing,
        threshold_reply_ref=threshold_reply_ref,
    )
    if missing:
        return VerifiedMonthlyAnswerV1(**result)
    with localcontext() as arithmetic:
        arithmetic.prec = 50
        arithmetic.rounding = ROUND_HALF_EVEN
        values = tuple(Decimal(str(row.value)) for row in rows)
        amount = sum(values)
        if total.value is None or not amount.is_finite() or amount != Decimal(str(total.value)):
            raise ValueError("LF_ANSWER_TOTAL_MISMATCH")
        if request.operation == "monthly_mean":
            result["mean"] = format(amount / len(expected), ".2f")
        if request.threshold is not None or request.needs_threshold:
            limit = request.limit(query, metric_id, reply_ref=threshold_reply_ref)
            compare = {
                "ge": operator.ge,
                "gt": operator.gt,
                "le": operator.le,
                "lt": operator.lt,
            }[request.operator]
            if request.per_month_threshold:
                result["monthly_satisfied"] = tuple(compare(value, limit) for value in values)
            else:
                # Compare the numerator before division or display rounding.
                divisor = len(values) if request.operation == "monthly_mean" else 1
                result["satisfied"] = compare(amount, limit * divisor)
                if (
                    include_shortfall
                    and request.operation == "threshold"
                    and request.operator == "ge"
                    and not result["satisfied"]
                    and metric_id in SALES_METRICS
                    and (
                        total.unit != "count"
                        or limit == limit.to_integral_value()
                        and amount == amount.to_integral_value()
                    )
                ):
                    result["threshold_shortfall"] = format((limit - amount).normalize(), "f")
    return VerifiedMonthlyAnswerV1(**result)


class GoalBusinessAnalysisEntryV1(ContractModel):
    monthly_answer: VerifiedMonthlyAnswerV1 | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    comparison_display: AnalysisAnswerV1 | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    review_period: AnalysisPeriodV1 | None = Field(default=None, exclude_if=lambda v: v is None)
    ordinal: int = Field(ge=1, le=32)
    goal_id: ContractId
    requirement_id: ContractId
    standalone_query: NonEmptyStr
    outcome: Literal["ready", "empty"]
    payload: BusinessRecordsPayload | AggregateMetricsPayload | None = None
    evidence_ids: tuple[ContractId, ...] = ()
    citations: tuple[CitationProjection, ...] = ()
    limitation_codes: tuple[ContractId, ...] = ()
    trend_insights: tuple[str, ...] = ()
    relation_proofs: tuple[ResultRelationProofV1, ...] = ()

    @model_serializer(mode="wrap")
    def _compatible_dump(self, handler):
        data = handler(self)
        if not self.trend_insights:
            data.pop("trend_insights", None)
        if not self.relation_proofs:
            data.pop("relation_proofs", None)
        return data

    @property
    def comparison_incomplete(self) -> bool:
        """Only an explicit missing operand marks a comparison incomplete."""
        if not isinstance(self.payload, AggregateMetricsPayload) or not self.payload.metrics:
            return False
        total = self.payload.metrics[0]
        return total.previous_missing_reason is not None or (
            total.previous_value is not None and total.missing_reason is not None
        )

    @property
    def comparison_change(self) -> tuple[str, Decimal] | None:
        """Derive the direction only from the checked primary-minus-baseline delta."""
        if not self.comparison_display or self.comparison_incomplete:
            return None
        delta = Decimal(str(self.payload.metrics[0].delta))
        return ("增加" if delta > 0 else "减少" if delta < 0 else "持平", delta.copy_abs())

    @property
    def has_known_gaps(self) -> bool:
        """Available records do not imply complete requested fields or rows."""
        missing = bool(
            isinstance(self.payload, BusinessRecordsPayload) and self.payload.missing_fields
        )
        return (
            missing
            or self.comparison_incomplete
            or bool(self.monthly_answer and self.monthly_answer.missing)
            or (
                bool(
                    {"RESULT_TRUNCATED", "LF_ORDER_GRADE_UNREGISTERED"}.intersection(
                        self.limitation_codes
                    )
                )
            )
        )

    def _check_comparison_display(self):
        if (
            self.monthly_answer
            or self.review_period
            or "RESULT_TRUNCATED" in self.limitation_codes
            or not self.comparison_display.is_comparison_display(self.standalone_query)
            or not isinstance(self.payload, AggregateMetricsPayload)
            or not self.payload.metrics
        ):
            raise ValueError("LF_ANSWER_MISMATCH")
        total = self.payload.metrics[0]
        if total.metric_id not in SALES_METRICS or not _period_sum_unit(
            total.metric_id, total.unit
        ):
            raise ValueError("LF_ANSWER_METRIC_MISMATCH")
        if self.comparison_incomplete:
            if total.delta is not None or total.delta_pct is not None:
                raise ValueError("LF_ANSWER_COMPARISON_MISMATCH")
            return
        try:
            with localcontext() as arithmetic:
                arithmetic.prec = 50
                current, previous, delta = (
                    Decimal(str(value))
                    for value in (total.value, total.previous_value, total.delta)
                )
                if not delta.is_finite() or current - previous != delta:
                    raise ValueError("LF_ANSWER_COMPARISON_MISMATCH")
        except InvalidOperation as exc:
            raise ValueError("LF_ANSWER_COMPARISON_MISMATCH") from exc

    @model_validator(mode="after")
    def _closed(self):
        if isinstance(self.payload, AggregateMetricsPayload):
            count = len(self.payload.metrics)
            expected_trend = _review_insights(self.payload, self.review_period)
        else:
            count = len(self.payload.records) if self.payload is not None else 0
            expected_trend = analyze_product_trend(self.payload)
        if self.comparison_display:
            self._check_comparison_display()
        answer = self.monthly_answer
        if answer and (
            self.review_period
            or "RESULT_TRUNCATED" in self.limitation_codes
            or answer
            != _monthly_answer(
                answer.request,
                answer.period,
                answer.metric_id,
                self.standalone_query,
                self.payload,
                threshold_reply_ref=answer.threshold_reply_ref,
                # Replaying a sealed legacy result must not change its claims or hash.
                include_shortfall=answer.threshold_shortfall is not None,
            )
        ):
            raise ValueError("LF_ANSWER_MISMATCH")
        if self.trend_insights != expected_trend:
            raise ValueError("PRODUCT_TREND_ANALYSIS_MISMATCH")
        if (
            (self.outcome == "ready")
            != (bool(count) or isinstance(self.payload, OrderRangeRecordsPayloadV1))
            or count != len(self.evidence_ids)
            or count != len(self.citations)
            or len(set(self.evidence_ids)) != count
            or any(citation.source_type != "db_row" for citation in self.citations)
        ):
            raise ValueError("business Analysis record correspondence mismatch")
        return self


class GoalBusinessAnalysisBatchV1(ContractModel):
    schema_version: Literal["goal-business-analysis-batch.v1"] = "goal-business-analysis-batch.v1"
    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    release_id: ContractId
    route_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    batch_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    entries: tuple[GoalBusinessAnalysisEntryV1, ...] = Field(min_length=1, max_length=32)
    analyzed_at: datetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _sealed(self):
        if (
            self.analyzed_at.tzinfo is None
            or self.analyzed_at.utcoffset() is None
            or len({entry.goal_id for entry in self.entries}) != len(self.entries)
            or tuple(entry.ordinal for entry in self.entries)
            != tuple(sorted(entry.ordinal for entry in self.entries))
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("business Analysis seal mismatch")
        return self


class GoalBusinessAnalysisEntryV2(GoalBusinessAnalysisEntryV1):
    payload: BusinessRecordsPayload | OrderRangeRecordsPayloadV1 | None = None


class GoalBusinessAnalysisBatchV2(GoalBusinessAnalysisBatchV1):
    schema_version: Literal["goal-business-analysis-batch.v2"] = "goal-business-analysis-batch.v2"
    entries: tuple[GoalBusinessAnalysisEntryV2, ...] = Field(min_length=1, max_length=32)


@observe_result("analysis.goal_business", goal_entry_analysis)
def analyze_goal_business(
    evidence: GoalBusinessEvidenceBatchV1,
    route: RoutePlanV3,
    grant: AuthorizedScopeGrantV3,
    *,
    analyzed_at: datetime,
):
    if type(evidence) not in {GoalBusinessEvidenceBatchV1, GoalBusinessEvidenceBatchV2}:
        raise ValueError("GOAL_BUSINESS_EVIDENCE_VERSION_UNSUPPORTED")
    evidence = type(evidence).model_validate(evidence.model_dump(mode="json"))
    entry_type = (
        GoalBusinessAnalysisEntryV2
        if type(evidence) is GoalBusinessEvidenceBatchV2
        else GoalBusinessAnalysisEntryV1
    )
    batch_type = (
        GoalBusinessAnalysisBatchV2
        if type(evidence) is GoalBusinessEvidenceBatchV2
        else GoalBusinessAnalysisBatchV1
    )
    route = type(route).model_validate(route.model_dump(mode="json"))
    grant = AuthorizedScopeGrantV3.model_validate(grant.model_dump(mode="json"))
    if (
        (
            evidence.request_id,
            evidence.trace_id,
            evidence.actor_id,
            evidence.release_id,
            evidence.route_hash,
            evidence.grant_hash,
        )
        != (
            grant.request_id,
            grant.trace_id,
            grant.actor_id,
            grant.release_id,
            canonical_sha256(route),
            grant.grant_hash,
        )
        or route.scope.authorized_scope_grant_ref != grant.to_route_ref_v3()
        or analyzed_at.tzinfo is None
        or analyzed_at.utcoffset() is None
        or not grant.issued_at
        <= evidence.assessed_at
        <= analyzed_at
        < min(
            filter(
                None,
                (
                    grant.expires_at,
                    grant.authorization_revalidate_at,
                ),
            )
        )
    ):
        raise ValueError("GOAL_BUSINESS_ANALYSIS_LINEAGE_MISMATCH")
    goals = {goal.goal_id: goal for goal in route.goals}
    entries = []
    for entry in evidence.entries:
        goal = goals.get(entry.goal_id)
        if (
            goal is None
            or not matches_business_payload(goal.goal_type, entry.payload)
            or (goal.ordinal, goal.requirement_id) != (entry.ordinal, entry.requirement_id)
        ):
            raise ValueError("GOAL_BUSINESS_ANALYSIS_GOAL_MISMATCH")
        if isinstance(entry.payload, OrderRangeRecordsPayloadV1) and (
            entry.payload.query.goal_id != goal.goal_id
            or entry.payload.query.query_hash != canonical_sha256(goal.standalone_query)
            or entry.payload.query.resolved_slot_refs != goal.resolved_slot_refs
            or entry.payload.query.data_profile_version != grant.data_profile_version
        ):
            raise ValueError("ORDER_RANGE_ANALYSIS_PARAMETER_MISMATCH")
        binding = goal.analysis_binding
        review = (
            binding.primary_period
            if binding
            and binding.origin == "confirmed_proposal"
            and isinstance(entry.payload, AggregateMetricsPayload)
            else None
        )
        entries.append(
            entry_type(
                ordinal=entry.ordinal,
                goal_id=entry.goal_id,
                requirement_id=entry.requirement_id,
                standalone_query=goal.standalone_query,
                outcome=entry.outcome,
                payload=entry.payload,
                evidence_ids=entry.evidence_ids,
                citations=entry.citations,
                limitation_codes=entry.limitation_codes,
                review_period=review,
                comparison_display=(
                    goal.analysis_answer
                    if binding and binding.comparison_period and entry.outcome == "ready"
                    else None
                ),
                monthly_answer=(
                    _monthly_answer(
                        goal.analysis_answer,
                        binding.primary_period,
                        binding.metric_id,
                        goal.standalone_query,
                        entry.payload,
                        threshold_reply_ref=goal.threshold_reply_ref,
                    )
                    if goal.analysis_answer
                    and binding
                    and not binding.comparison_period
                    and entry.outcome == "ready"
                    else None
                ),
                trend_insights=(
                    analyze_product_trend(entry.payload)
                    if isinstance(entry.payload, BusinessRecordsPayload)
                    else _review_insights(entry.payload, review)
                ),
                relation_proofs=entry.relation_proofs,
            )
        )
    return batch_type.build(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        actor_id=grant.actor_id,
        release_id=grant.release_id,
        route_hash=evidence.route_hash,
        grant_hash=grant.grant_hash,
        evidence_hash=evidence.content_hash,
        batch_hash=evidence.batch_hash,
        entries=tuple(entries),
        analyzed_at=analyzed_at,
    )
