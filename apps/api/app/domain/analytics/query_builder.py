"""Governed Smoke SQL construction backed by the P9 catalog validator."""

from __future__ import annotations

from collections.abc import Iterable

from app.core.app_config import AppConfig, QueryCatalogItemConfig
from app.domain.analytics.dimension_registry import dimension_by_id
from app.domain.analytics.planner import AnalyticsQueryPlan, comparison_time_range
from app.domain.db.catalog import _validate_catalog_sql
from app.domain.db.sql_builder import SqlQuery, _PARAM_RE

_RAW_COLUMNS = (
    "sale_date",
    "order_id",
    "sales_amount",
    "order_status",
    "currency",
    "company_id",
    "customer_id",
    "customer_name",
    "product_id",
    "product_name",
    "product_series",
    "quantity",
    "quantity_unit",
    "unit_price",
    "region",
    "salesperson",
    "cost_amount",
    "gross_profit",
    "channel",
    "warehouse_id",
)
_ALL_SMOKE_METRICS = {
    "sales_amount_total",
    "sales_quantity_total",
    "order_count",
    "avg_order_value",
}
_ALL_SMOKE_DIMENSIONS = {"customer", "product", "region", "time"}
_ROLE_METRICS = {
    "admin": _ALL_SMOKE_METRICS,
    "system": _ALL_SMOKE_METRICS,
    "sales": _ALL_SMOKE_METRICS,
    "analyst": _ALL_SMOKE_METRICS,
    "viewer": {"order_count"},
}
_ROLE_DIMENSIONS = {
    "admin": _ALL_SMOKE_DIMENSIONS,
    "system": _ALL_SMOKE_DIMENSIONS,
    "sales": _ALL_SMOKE_DIMENSIONS,
    "analyst": _ALL_SMOKE_DIMENSIONS,
    "viewer": {"time"},
}


class AnalyticsAccessDenied(PermissionError):
    def __init__(self, message: str, *, denied_fields: Iterable[str]) -> None:
        super().__init__(message)
        self.denied_fields = tuple(sorted(set(denied_fields)))


def restrict_plan_for_role(
    plan: AnalyticsQueryPlan, *, role: str
) -> tuple[AnalyticsQueryPlan, tuple[str, ...]]:
    allowed_metrics = _ROLE_METRICS.get(role, set())
    allowed_dimensions = _ROLE_DIMENSIONS.get(role, set())
    permitted_metrics = [metric for metric in plan.metric_ids if metric in allowed_metrics]
    denied = tuple(metric for metric in plan.metric_ids if metric not in allowed_metrics)
    denied_dimensions = tuple(
        dimension for dimension in plan.dimension_ids if dimension not in allowed_dimensions
    )
    if denied_dimensions:
        raise AnalyticsAccessDenied(
            f"role {role!r} cannot access requested dimensions",
            denied_fields=denied_dimensions,
        )
    if not permitted_metrics:
        raise AnalyticsAccessDenied(
            f"role {role!r} cannot access requested metrics",
            denied_fields=denied or plan.metric_ids,
        )
    return plan.model_copy(
        update={"metric_ids": permitted_metrics, "requested_by_role": role}
    ), denied


def build_analytics_query(plan: AnalyticsQueryPlan) -> SqlQuery:
    comparison = comparison_time_range(plan)
    selected_start = min(
        plan.time_range.start,
        comparison.start if comparison is not None else plan.time_range.start,
    )
    selected_end = max(
        plan.time_range.end,
        comparison.end if comparison is not None else plan.time_range.end,
    )
    params: dict[str, str] = {
        "status": "completed",
        "start_date": selected_start.isoformat(),
        "end_date": selected_end.isoformat(),
    }
    predicates = [
        "order_status = :status",
        "sale_date >= :start_date",
        "sale_date <= :end_date",
    ]
    for index, (dimension_id, value) in enumerate(sorted(plan.filters.items())):
        source_field = dimension_by_id(dimension_id).source_field
        parameter_name = f"filter_{index}"
        predicates.append(f"{source_field} = :{parameter_name}")
        params[parameter_name] = value
    if plan.source_product_ids:
        product_parameters: list[str] = []
        for index, product_id in enumerate(plan.source_product_ids):
            parameter_name = f"source_product_{index}"
            product_parameters.append(f":{parameter_name}")
            params[parameter_name] = product_id
        predicates.append(f"product_id IN ({', '.join(product_parameters)})")

    template = (
        f"SELECT {', '.join(_RAW_COLUMNS)} FROM sales_orders "
        f"WHERE {' AND '.join(predicates)} ORDER BY sale_date, order_id"
    )
    validate_governed_template(
        template,
        parameter_names=params,
        result_fields=_RAW_COLUMNS,
        query_id=plan.plan_id,
    )
    sql, ordered_params = _bind_sqlite_params(template, params)
    return SqlQuery(
        sql=sql,
        params=ordered_params,
        columns=list(_RAW_COLUMNS),
        query_type="unknown",
        query_id=plan.plan_id,
        db_slot="sales_smoke",
        result_limit=1000,
    )


def build_lookup_query(identifier: str, *, role: str) -> SqlQuery:
    columns = (
        "order_id",
        "sale_date",
        "order_status",
        "company_id",
        "customer_name",
        "product_name",
        "quantity",
        "quantity_unit",
        "sales_amount",
        "currency",
    )
    template = (
        f"SELECT {', '.join(columns)} FROM sales_orders "
        "WHERE order_id = :identifier ORDER BY order_id"
    )
    validate_governed_template(
        template,
        parameter_names={"identifier": identifier},
        result_fields=columns,
        query_id="sales_smoke_lookup",
    )
    sql, params = _bind_sqlite_params(template, {"identifier": identifier})
    allowed_fields = list(columns)
    if role == "viewer":
        allowed_fields = ["order_id", "sale_date", "order_status", "company_id"]
    elif role not in _ROLE_METRICS:
        raise AnalyticsAccessDenied(
            f"role {role!r} cannot access business lookup",
            denied_fields=columns,
        )
    return SqlQuery(
        sql=sql,
        params=params,
        columns=list(columns),
        query_type="unknown",
        query_id="sales_smoke_lookup",
        db_slot="sales_smoke",
        result_limit=20,
        allowed_fields=allowed_fields,
    )


def validate_governed_template(
    sql: str,
    *,
    parameter_names: Iterable[str],
    result_fields: Iterable[str],
    query_id: str = "analytics_validation",
) -> None:
    """Delegate all SQL safety decisions to the existing P9 validator."""

    item = QueryCatalogItemConfig(
        id=query_id,
        query_type="unknown",
        db_slot="sales_smoke",
        required_slots=list(parameter_names),
        roles=["system", "admin", "sales", "analyst", "viewer"],
        max_rows=1000,
        sql=sql,
        result_fields=list(result_fields),
    )
    _validate_catalog_sql(item, AppConfig())


def _bind_sqlite_params(template: str, params: dict[str, str]) -> tuple[str, tuple[str, ...]]:
    ordered: list[str] = []

    def replace(match) -> str:
        ordered.append(params[match.group(1)])
        return "?"

    return _PARAM_RE.sub(replace, template), tuple(ordered)
