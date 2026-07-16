"""Deterministic Decimal-only descriptive statistics for canonical sales rows."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Literal

from pydantic import BaseModel, field_validator

from app.domain.analytics.analysis_trace import AnalysisTrace
from app.domain.analytics.dimension_registry import (
    UNKNOWN_CUSTOMER,
    UNKNOWN_PRODUCT,
    UNKNOWN_REGION,
)
from app.domain.analytics.enrichment import KnowledgeEnrichment
from app.domain.analytics.metric_registry import metric_by_id
from app.domain.analytics.planner import (
    AnalysisType,
    AnalyticsQueryPlan,
    comparison_time_range,
)
from app.domain.analytics.presentation import PresentationSpec, build_presentation
from app.domain.analytics.sales_model import CanonicalSalesRecord, QuantityAggregationScope
from app.domain.analytics.time_model import TimeGranularity
from app.domain.db.models import DbResultDTO
from app.domain.db.result_policy import apply_result_policy
from app.domain.db.sql_builder import SqlQuery

_MONEY_QUANTUM = Decimal("0.01")
_QUANTITY_QUANTUM = Decimal("0.001")
_PERCENT_QUANTUM = Decimal("0.01")


class ChartPayload(BaseModel):
    chart_type: Literal["line", "bar", "pie", "table"]
    series: list[dict[str, Any]]


class StructuredAnalysisResult(BaseModel):
    plan_id: str
    generated_at: datetime
    data_as_of: datetime
    kpis: list[dict[str, Any]]
    charts: list[ChartPayload]
    tables: list[dict[str, Any]]
    row_count: int
    source_query_ids: list[str]
    narrative_facts: dict[str, Any]
    presentation: PresentationSpec | None = None
    knowledge_enrichment: KnowledgeEnrichment | None = None
    analysis_trace: AnalysisTrace | None = None

    @field_validator("kpis", "tables", "narrative_facts", mode="before")
    @classmethod
    def _reject_float_values(cls, value: Any) -> Any:
        _assert_no_float(value)
        return value


def analyze_rows(
    plan: AnalyticsQueryPlan,
    *,
    columns: list[str],
    rows: list[list[Any]],
    source_query_id: str,
    generated_at: datetime | None = None,
    data_as_of: datetime | None = None,
) -> StructuredAnalysisResult:
    timestamp = generated_at or datetime.now(timezone.utc)
    as_of = data_as_of or timestamp
    records = [CanonicalSalesRecord.model_validate(dict(zip(columns, row))) for row in rows]
    current = _records_in_range(records, plan.time_range.start, plan.time_range.end)
    comparison = comparison_time_range(plan)
    previous = (
        _records_in_range(records, comparison.start, comparison.end)
        if comparison is not None
        else []
    )

    if plan.analysis_type == AnalysisType.total:
        kpis, tables, charts = _total_result(plan, current, previous)
    elif plan.analysis_type == AnalysisType.trend:
        kpis, tables, charts = _trend_result(
            plan,
            current,
            data_cutoff=min(plan.time_range.end, as_of.date()),
        )
    elif plan.analysis_type == AnalysisType.ranking:
        kpis, tables, charts = _ranking_result(plan, current, previous)
    elif plan.analysis_type in {AnalysisType.distribution, AnalysisType.contribution}:
        kpis, tables, charts = _distribution_result(plan, current)
    else:
        kpis, tables, charts = _listing_result(plan, current)

    missing_time_buckets = sum(
        any(value is None for value in row[1:])
        for table in tables
        if table.get("columns", [None])[0] == "period"
        for row in table.get("rows", [])
    )
    facts = {
        "data_range": {
            "start": plan.time_range.start.isoformat(),
            "end": plan.time_range.end.isoformat(),
            "timezone": plan.time_range.timezone,
        },
        "kpis": kpis,
        "tables": tables,
        "data_as_of": as_of.isoformat(),
        "source_query_ids": [source_query_id],
        "result_state": "no_data" if not current else "ok",
        "missing_time_buckets": missing_time_buckets,
        "unknown_customer_rows": sum(record.customer_name is None for record in current),
        "unknown_product_rows": sum(record.product_name is None for record in current),
        "unknown_region_rows": sum(record.region is None for record in current),
        "quantity_missing_unit_rows": sum(
            record.quantity is not None and record.quantity_unit is None for record in current
        ),
    }
    result = StructuredAnalysisResult(
        plan_id=plan.plan_id,
        generated_at=timestamp,
        data_as_of=as_of,
        kpis=kpis,
        charts=charts,
        tables=tables,
        row_count=len(current),
        source_query_ids=[source_query_id],
        narrative_facts=facts,
    )
    return result.model_copy(update={"presentation": build_presentation(plan, result)})


def apply_structured_result_policy(
    result: StructuredAnalysisResult,
    *,
    plan: AnalyticsQueryPlan,
    role: str,
) -> StructuredAnalysisResult:
    """Apply the existing P9 result policy before structured data leaves the backend."""

    protected_tables: list[dict[str, Any]] = []
    for index, table in enumerate(result.tables):
        columns = list(table.get("columns", []))
        rows = [list(row) for row in table.get("rows", [])]
        allowed_fields = columns
        if role == "viewer":
            allowed_fields = [
                column
                for column in columns
                if column
                in {
                    "period",
                    "order_count",
                    "previous_value",
                    "current_value",
                    "delta",
                    "delta_pct",
                }
            ]
        query = SqlQuery(
            sql="",
            columns=columns,
            query_type="unknown",
            query_id=f"{plan.plan_id}:result:{index}",
            db_slot="sales_smoke",
            result_limit=100,
            allowed_fields=allowed_fields,
        )
        protected = apply_result_policy(
            DbResultDTO(columns=columns, rows=rows, query_meta={}), query
        )
        protected_tables.append(
            {
                **table,
                "columns": protected.columns,
                "rows": protected.rows,
                "warnings": protected.warnings,
            }
        )
    facts = {**result.narrative_facts, "tables": protected_tables}
    return result.model_copy(update={"tables": protected_tables, "narrative_facts": facts})


def _total_result(
    plan: AnalyticsQueryPlan,
    current: list[CanonicalSalesRecord],
    previous: list[CanonicalSalesRecord],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[ChartPayload]]:
    kpis: list[dict[str, Any]] = []
    row: list[Any] = []
    for metric_id in plan.metric_ids:
        value = _display_metric_value(metric_id, current)
        item: dict[str, Any] = {"metric_id": metric_id, "value": value}
        if value is None:
            item["missing_reason"] = "no_matching_rows"
        if plan.comparison.value != "none":
            previous_value = _display_metric_value(metric_id, previous)
            delta = (
                _quantize_for_metric(metric_id, value - previous_value)
                if value is not None and previous_value is not None
                else None
            )
            item.update(
                {
                    "previous_value": previous_value,
                    "delta": delta,
                    "delta_pct": (
                        _percent_change(value, previous_value)
                        if value is not None and previous_value is not None
                        else None
                    ),
                }
            )
            if previous_value is None:
                item["previous_missing_reason"] = "no_matching_rows"
        kpis.append(item)
        row.append(value)
    table = {"columns": list(plan.metric_ids), "rows": [row], "title": "核心指标"}
    return kpis, [table], [ChartPayload(chart_type="table", series=kpis)]


def _trend_result(
    plan: AnalyticsQueryPlan,
    current: list[CanonicalSalesRecord],
    *,
    data_cutoff: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[ChartPayload]]:
    granularity = plan.granularity or TimeGranularity.month
    periods: dict[str, list[CanonicalSalesRecord]] = defaultdict(list)
    for record in current:
        periods[_period_key(record.sale_date, granularity)].append(record)
    rows = [
        [
            period,
            *[
                _metric_value(metric_id, periods[period]) if periods.get(period) else None
                for metric_id in plan.metric_ids
            ],
        ]
        for period in _period_sequence(plan.time_range.start, data_cutoff, granularity)
    ]
    kpis = [
        {"metric_id": metric_id, "value": _metric_value(metric_id, current)}
        for metric_id in plan.metric_ids
    ]
    table = {
        "columns": ["period", *plan.metric_ids],
        "rows": rows,
        "title": "时间趋势",
    }
    series = [
        {
            "metric_id": metric_id,
            "data": [[row[0], row[index + 1]] for row in rows],
        }
        for index, metric_id in enumerate(plan.metric_ids)
    ]
    return kpis, [table], [ChartPayload(chart_type="line", series=series)]


def _ranking_result(
    plan: AnalyticsQueryPlan,
    current: list[CanonicalSalesRecord],
    previous: list[CanonicalSalesRecord],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[ChartPayload]]:
    dimension_id = _require_single_dimension(plan)
    metric_id = plan.metric_ids[0]
    current_groups = _group_records(current, dimension_id)
    if previous:
        previous_groups = _group_records(previous, dimension_id)
        keys = set(current_groups) | set(previous_groups)
        ranked = []
        for key in keys:
            current_value = _metric_value(metric_id, current_groups.get(key, []))
            previous_value = _metric_value(metric_id, previous_groups.get(key, []))
            ranked.append(
                [
                    *key,
                    previous_value,
                    current_value,
                    _quantize_for_metric(metric_id, current_value - previous_value),
                ]
            )
        ranked.sort(key=lambda row: (row[-1], *[str(value) for value in row[:-3]]))
        rows = ranked[: plan.top_n or 10]
        columns = [
            *_dimension_columns(dimension_id),
            "previous_value",
            "current_value",
            "delta",
        ]
    else:
        ranked = [[*key, _metric_value(metric_id, group)] for key, group in current_groups.items()]
        ranked.sort(key=lambda row: (-row[-1], *[str(value) for value in row[:-1]]))
        rows = ranked[: plan.top_n or 10]
        columns = [*_dimension_columns(dimension_id), metric_id]
    table = {"columns": columns, "rows": rows, "title": "排名"}
    kpis = [{"metric_id": metric_id, "value": _metric_value(metric_id, current)}]
    return kpis, [table], [ChartPayload(chart_type="bar", series=[{"data": rows}])]


def _distribution_result(
    plan: AnalyticsQueryPlan, current: list[CanonicalSalesRecord]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[ChartPayload]]:
    metric_id = plan.metric_ids[0]
    if metric_id == "sales_quantity_total" and not plan.dimension_ids:
        groups: dict[tuple[str], list[CanonicalSalesRecord]] = defaultdict(list)
        for record in current:
            if record.quantity is not None and record.quantity_unit is not None:
                groups[(record.quantity_unit,)].append(record)
        rows = [
            [unit[0], _metric_value(metric_id, group)] for unit, group in sorted(groups.items())
        ]
        table = {
            "columns": ["quantity_unit", metric_id],
            "rows": rows,
            "title": "数量按单位分组",
        }
        kpis: list[dict[str, Any]] = []
        return kpis, [table], [ChartPayload(chart_type="bar", series=[{"data": rows}])]

    dimension_id = _require_single_dimension(plan)
    groups = _group_records(current, dimension_id)
    values = {key: _metric_value(metric_id, group) for key, group in groups.items()}
    total = sum(values.values(), Decimal("0"))
    rows = [[*key, value, _share(value, total)] for key, value in sorted(values.items())]
    table = {
        "columns": [*_dimension_columns(dimension_id), metric_id, "share_pct"],
        "rows": rows,
        "title": "排名和分布",
    }
    kpis = [{"metric_id": metric_id, "value": _metric_value(metric_id, current)}]
    return kpis, [table], [ChartPayload(chart_type="pie", series=[{"data": rows}])]


def _listing_result(
    plan: AnalyticsQueryPlan, current: list[CanonicalSalesRecord]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[ChartPayload]]:
    columns = ["sale_date", "order_id", *plan.metric_ids]
    rows = [
        [
            record.sale_date.isoformat(),
            record.order_id,
            *[_metric_value(metric_id, [record]) for metric_id in plan.metric_ids],
        ]
        for record in current[: plan.top_n or 20]
    ]
    table = {"columns": columns, "rows": rows, "title": "明细"}
    return [], [table], [ChartPayload(chart_type="table", series=[{"data": rows}])]


def _metric_value(metric_id: str, records: list[CanonicalSalesRecord]) -> Decimal:
    definition = metric_by_id(metric_id)
    if definition.aggregation == "derived":
        if definition.formula is None:
            raise ValueError(f"derived metric has no formula: {metric_id}")
        numerator = _metric_value(definition.formula.numerator_metric_id, records)
        denominator = _metric_value(definition.formula.denominator_metric_id, records)
        if denominator == 0:
            return Decimal("0").quantize(Decimal(definition.formula.quantize))
        return (numerator / denominator).quantize(
            Decimal(definition.formula.quantize), rounding=ROUND_HALF_UP
        )
    if metric_id == "sales_amount_total":
        return sum((record.sales_amount for record in records), Decimal("0")).quantize(
            _MONEY_QUANTUM
        )
    if metric_id == "order_count":
        return Decimal(len({record.order_id for record in records}))
    if metric_id == "sales_quantity_total":
        scoped = [
            record
            for record in records
            if record.quantity is not None and record.quantity_unit is not None
        ]
        QuantityAggregationScope(
            quantity_units=tuple(record.quantity_unit or "" for record in scoped)
        )
        return sum((record.quantity or Decimal("0") for record in scoped), Decimal("0")).quantize(
            _QUANTITY_QUANTUM
        )
    raise ValueError(f"unsupported metric: {metric_id}")


def _display_metric_value(
    metric_id: str,
    records: list[CanonicalSalesRecord],
) -> Decimal | None:
    if metric_id == "avg_order_value" and not records:
        return None
    return _metric_value(metric_id, records)


def _period_key(value: date, granularity: TimeGranularity) -> str:
    if granularity == TimeGranularity.day:
        return value.isoformat()
    if granularity == TimeGranularity.week:
        iso_year, iso_week, _ = value.isocalendar()
        return f"{iso_year}-W{iso_week:02d}"
    if granularity == TimeGranularity.quarter:
        return f"{value.year}-Q{((value.month - 1) // 3) + 1}"
    if granularity == TimeGranularity.year:
        return str(value.year)
    return value.strftime("%Y-%m")


def _period_sequence(start: date, end: date, granularity: TimeGranularity) -> list[str]:
    if end < start:
        return []
    values: list[str] = []
    if granularity == TimeGranularity.day:
        current = start
        while current <= end:
            values.append(_period_key(current, granularity))
            current += timedelta(days=1)
        return values
    if granularity == TimeGranularity.week:
        current = start - timedelta(days=start.weekday())
        while current <= end:
            values.append(_period_key(current, granularity))
            current += timedelta(days=7)
        return values
    if granularity == TimeGranularity.year:
        return [str(year) for year in range(start.year, end.year + 1)]
    if granularity == TimeGranularity.quarter:
        year = start.year
        quarter = (start.month - 1) // 3 + 1
        end_marker = (end.year, (end.month - 1) // 3 + 1)
        while (year, quarter) <= end_marker:
            values.append(f"{year}-Q{quarter}")
            quarter += 1
            if quarter == 5:
                year += 1
                quarter = 1
        return values

    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        values.append(f"{year}-{month:02d}")
        month += 1
        if month == 13:
            year += 1
            month = 1
    return values


def _records_in_range(records, start, end) -> list[CanonicalSalesRecord]:
    return [record for record in records if start <= record.sale_date <= end]


def _group_records(
    records: list[CanonicalSalesRecord], dimension_id: str
) -> dict[tuple[str, ...], list[CanonicalSalesRecord]]:
    groups: dict[tuple[str, ...], list[CanonicalSalesRecord]] = defaultdict(list)
    for record in records:
        if dimension_id == "customer":
            key = (record.customer_id or "", record.customer_name or UNKNOWN_CUSTOMER)
        elif dimension_id == "product":
            key = (record.product_id or "", record.product_name or UNKNOWN_PRODUCT)
        elif dimension_id == "region":
            key = (record.region or UNKNOWN_REGION,)
        elif dimension_id == "time":
            key = (record.sale_date.isoformat(),)
        else:
            raise ValueError(f"unsupported dimension: {dimension_id}")
        groups[key].append(record)
    return groups


def _dimension_columns(dimension_id: str) -> list[str]:
    if dimension_id == "customer":
        return ["customer_id", "customer_name"]
    if dimension_id == "product":
        return ["product_id", "product_name"]
    return [dimension_id]


def _require_single_dimension(plan: AnalyticsQueryPlan) -> str:
    if len(plan.dimension_ids) != 1:
        raise ValueError(f"{plan.analysis_type.value} requires exactly one dimension")
    return plan.dimension_ids[0]


def _percent_change(current: Decimal, previous: Decimal) -> Decimal | None:
    if previous == 0:
        return None
    return (
        ((current / previous) - Decimal("1"))
        .scaleb(2)
        .quantize(_PERCENT_QUANTUM, rounding=ROUND_HALF_UP)
    )


def _share(value: Decimal, total: Decimal) -> Decimal:
    if total == 0:
        return Decimal("0.00")
    return (value / total).scaleb(2).quantize(_PERCENT_QUANTUM, rounding=ROUND_HALF_UP)


def _quantize_for_metric(metric_id: str, value: Decimal) -> Decimal:
    if metric_id == "sales_quantity_total":
        return value.quantize(_QUANTITY_QUANTUM)
    if metric_id == "order_count":
        return value.quantize(Decimal("1"))
    return value.quantize(_MONEY_QUANTUM)


def _assert_no_float(value: Any) -> None:
    if isinstance(value, float):
        raise ValueError("structured analysis values must not contain float")
    if isinstance(value, dict):
        for item in value.values():
            _assert_no_float(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _assert_no_float(item)
