"""Build parameterized SQL from an approved Query Catalog item.

No user text is ever concatenated into SQL. User-derived slot values only become
bound params; SQL shape, tables, columns, limits, and DB slot come from the
catalog allowlist.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from app.domain.db.catalog import QueryCatalog, build_query_catalog
from app.domain.db.models import DbPresentationSpec
from app.domain.db.slots import DbQueryType, DbSlots

_PARAM_RE = re.compile(r":([A-Za-z_][A-Za-z0-9_]*)")


class SqlQuery(BaseModel):
    sql: str
    params: tuple[str, ...] = ()
    columns: list[str] = Field(default_factory=list)
    query_type: DbQueryType = "unknown"
    query_id: str = ""
    db_slot: str = ""
    result_limit: int = 20
    sensitive_fields: list[str] = Field(default_factory=list)
    allowed_fields: list[str] = Field(default_factory=list)
    enum_labels: dict[str, dict[str, str]] = Field(default_factory=dict)
    presentation: DbPresentationSpec | None = None


def build_query(
    slots: DbSlots, catalog: QueryCatalog | None = None, *, role: str | None = None
) -> SqlQuery | None:
    if not slots.has_valid_slot:
        return None  # never an unfiltered scan
    active_catalog = catalog or build_query_catalog()
    item = active_catalog.match(slots)
    if item is None:
        return None

    params_by_name = _slot_params(slots)
    if any(slot not in params_by_name for slot in item.required_slots):
        return None

    sql = item.sql
    row_filter = item.row_filters.get(role or "") if role else None
    if row_filter:
        sql = _and_row_filter(sql, row_filter)

    bound = _bind_catalog_sql(sql, params_by_name)
    if bound is None:
        return None

    sql, params = bound
    allowed_fields = list(item.role_fields.get(role or (), ())) if role else []
    return SqlQuery(
        sql=sql,
        params=params,
        columns=list(item.result_fields),
        query_type=item.query_type,
        query_id=item.id,
        db_slot=item.db_slot,
        result_limit=item.max_rows,
        sensitive_fields=list(item.sensitive_fields),
        allowed_fields=allowed_fields,
        enum_labels=item.enum_labels,
        presentation=DbPresentationSpec(
            title=item.presentation_title or None,
            field_labels=item.field_labels,
            field_formats=item.field_formats,
        ),
    )


def _slot_params(slots: DbSlots) -> dict[str, str]:
    params: dict[str, str] = {}
    if slots.order_number:
        params["order_no"] = slots.order_number
        params["ORDERNUM"] = slots.order_number
    if slots.express_no:
        params["express_no"] = slots.express_no
        params["EXPRESSNUM"] = slots.express_no
    if slots.brand_number:
        params["brand_number"] = slots.brand_number
        params["product_model"] = slots.brand_number
    if slots.driver_name:
        params["driver_name"] = slots.driver_name
    return params


def _bind_catalog_sql(
    sql: str, params_by_name: dict[str, str]
) -> tuple[str, tuple[str, ...]] | None:
    ordered_params: list[str] = []

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        value = params_by_name.get(name)
        if value is None:
            raise _MissingParam
        ordered_params.append(value)
        return "%s"

    try:
        bound_sql = _PARAM_RE.sub(replace, sql)
    except _MissingParam:
        return None
    return bound_sql, tuple(ordered_params)


def _and_row_filter(sql: str, fragment: str) -> str:
    connector = " AND " if re.search(r"\bwhere\b", sql, re.IGNORECASE) else " WHERE "
    return f"{sql.strip()}{connector}({fragment.strip()})"


class _MissingParam(Exception):
    pass
