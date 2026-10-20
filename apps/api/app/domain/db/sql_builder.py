"""Build parameterized SQL from an approved Query Catalog item.

No user text is ever concatenated into SQL. User-derived slot values only become
bound params; SQL shape, tables, columns, limits, and DB slot come from the
catalog allowlist.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from hashlib import sha256
import re

from pydantic import BaseModel, Field

from app.domain.db.catalog import (
    DEFAULT_LOOKUP_QUERY_BYTE_BUDGET,
    DEFAULT_LOOKUP_QUERY_TIMEOUT_MS,
    LF_ACCEPTANCE_EXECUTION_RESULT_MAP,
    LF_ACCEPTANCE_PARAMETER_NAMES,
    AnalyticsQueryParameter,
    QueryCatalog,
    build_query_catalog,
    lf_acceptance_execution_shape,
)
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
    timeout_ms: int = Field(default=DEFAULT_LOOKUP_QUERY_TIMEOUT_MS, gt=0)
    byte_budget: int = Field(default=DEFAULT_LOOKUP_QUERY_BYTE_BUDGET, gt=0)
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

    return compile_lookup_parameters(item, _slot_params(slots), role=role)


def compile_lookup_parameters(item, params_by_name: Mapping[str, str], *, role: str | None):
    """Compile a catalog-selected lookup with the same role and result policy."""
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
        timeout_ms=item.timeout_ms,
        byte_budget=item.byte_budget,
        sensitive_fields=list(item.sensitive_fields),
        allowed_fields=allowed_fields,
        enum_labels=item.enum_labels,
        presentation=DbPresentationSpec(
            title=item.presentation_title or None,
            field_labels=item.field_labels,
            field_formats=item.field_formats,
        ),
    )


def compile_registered_readonly_query(
    catalog: QueryCatalog,
    query_id: str,
    parameters: Mapping[str, str],
) -> SqlQuery:
    """Compile a server-selected catalog item, including parameter-free probes."""

    item = catalog.resolve(query_id)
    if item.row_filters:
        raise ValueError("server-selected readonly query cannot choose a role row filter")
    placeholders = tuple(_PARAM_RE.findall(item.sql))
    expected_names = set(item.required_slots) | set(item.optional_slots)
    if set(placeholders) != expected_names or set(parameters) != expected_names:
        raise ValueError("readonly query parameters must exactly match the catalog schema")
    if any(not isinstance(value, str) or not value.strip() for value in parameters.values()):
        raise ValueError("readonly query parameters must be non-empty strings")
    ordered_values: list[str] = []

    def bind(match: re.Match[str]) -> str:
        name = match.group(1)
        ordered_values.append(parameters[name])
        return "%s"

    compiled_sql = _PARAM_RE.sub(bind, item.sql)
    query = SqlQuery(
        sql=compiled_sql,
        params=tuple(ordered_values),
        columns=list(item.result_fields),
        query_type=item.query_type,
        query_id=item.id,
        db_slot=item.db_slot,
        result_limit=item.max_rows,
        timeout_ms=item.timeout_ms,
        byte_budget=item.byte_budget,
        sensitive_fields=list(item.sensitive_fields),
        # Server-owned probes are consumed by a typed application adapter, not
        # projected directly to an actor role.  The adapter validates the
        # exact result schema before constructing its aggregate observation.
        allowed_fields=[],
    )
    require_catalog_compiled_query(query, catalog)
    return query


def compile_analytics_query(
    catalog: QueryCatalog,
    query_id: str,
    parameters: Mapping[str, object],
) -> SqlQuery:
    """Compile one registered analytics template without accepting SQL input."""

    item = catalog.resolve_analytics(query_id)
    expected_names = tuple(parameter.name for parameter in item.parameters)
    if set(parameters) != set(expected_names) or len(parameters) != len(expected_names):
        raise ValueError("analytics parameters must exactly match the registered schema")
    template = catalog.execution_sql_template(query_id)
    if sha256(template.encode("utf-8")).hexdigest() != item.sql_template_hash:
        raise ValueError("analytics SQL template hash mismatch")
    parameter_types = {
        name: "datetime" if isinstance(value, datetime) else "date"
        for name, value in parameters.items()
    }
    sql, ordered_names = _compile_analytics_template(
        template,
        item.parameters,
        parameter_types=parameter_types,
    )
    execution_aliases = catalog.execution_result_aliases(query_id)
    values = tuple(
        _serialize_analytics_parameter(
            next(parameter for parameter in item.parameters if parameter.name == name),
            parameters[name],
        )
        for name in ordered_names
    )
    return SqlQuery(
        sql=sql,
        params=values,
        columns=list(execution_aliases),
        query_type="unknown",
        query_id=item.id,
        db_slot=catalog.execution_db_slot(query_id),
        result_limit=item.budget.row_limit,
        timeout_ms=item.budget.timeout_ms,
        byte_budget=item.budget.byte_budget,
        allowed_fields=list(execution_aliases),
    )


def require_catalog_compiled_query(query: SqlQuery, catalog: QueryCatalog) -> None:
    """Resolve and verify a compiled lookup or analytics query exactly."""

    try:
        item = catalog.resolve(query.query_id)
    except ValueError:
        _require_compiled_analytics_query(query, catalog)
        return

    candidates = (item.sql,) + tuple(
        _and_row_filter(item.sql, fragment) for fragment in item.row_filters.values()
    )
    compiled_shapes = tuple(_PARAM_RE.sub("%s", candidate) for candidate in candidates)
    if query.sql not in compiled_shapes:
        raise ValueError("compiled lookup SQL does not match its registered catalog shape")
    expected_param_counts = {
        len(_PARAM_RE.findall(candidate))
        for candidate, compiled in zip(candidates, compiled_shapes, strict=True)
        if compiled == query.sql
    }
    if len(query.params) not in expected_param_counts or any(
        not isinstance(value, str) or not value.strip() for value in query.params
    ):
        raise ValueError("compiled lookup parameters do not match the registered schema")
    if (
        tuple(query.columns) != item.result_fields
        or query.query_type != item.query_type
        or query.db_slot != item.db_slot
        or query.result_limit != item.max_rows
        or query.timeout_ms != item.timeout_ms
        or query.byte_budget != item.byte_budget
        or tuple(query.sensitive_fields) != item.sensitive_fields
    ):
        raise ValueError("compiled lookup metadata does not match the registered catalog item")
    allowed_projections = {tuple(fields) for fields in item.role_fields.values()}
    if any(role not in item.role_fields for role in item.roles):
        allowed_projections.add(())
    if tuple(query.allowed_fields) not in allowed_projections:
        raise ValueError("compiled lookup field projection is not registered")


def _require_compiled_analytics_query(query: SqlQuery, catalog: QueryCatalog) -> None:
    item = catalog.resolve_analytics(query.query_id)
    template = catalog.execution_sql_template(query.query_id)
    if sha256(template.encode("utf-8")).hexdigest() != item.sql_template_hash:
        raise ValueError("analytics SQL template hash mismatch")
    expected_date_sql, ordered_names = _compile_analytics_template(template, item.parameters)
    expected_datetime_sql, datetime_ordered_names = _compile_analytics_template(
        template,
        item.parameters,
        parameter_types={item.name: "datetime" for item in item.parameters},
    )
    execution_aliases = catalog.execution_result_aliases(query.query_id)
    if query.sql not in {expected_date_sql, expected_datetime_sql}:
        raise ValueError("compiled analytics SQL does not match its registered catalog shape")
    parameter_kind = "datetime" if query.sql == expected_datetime_sql else "date"
    if ordered_names != datetime_ordered_names:
        raise ValueError("compiled analytics parameter order mismatch")
    if len(query.params) != len(ordered_names):
        raise ValueError("compiled analytics parameters do not match the registered schema")
    declarations = {parameter.name: parameter for parameter in item.parameters}
    for name, value in zip(ordered_names, query.params, strict=True):
        _validate_serialized_analytics_parameter(
            declarations[name], value, parameter_kind=parameter_kind
        )
    if (
        tuple(query.columns) != execution_aliases
        or tuple(query.allowed_fields) != execution_aliases
        or query.query_type != "unknown"
        or query.db_slot != catalog.execution_db_slot(query.query_id)
        or query.result_limit != item.budget.row_limit
        or query.timeout_ms != item.budget.timeout_ms
        or query.byte_budget != item.budget.byte_budget
        or query.sensitive_fields
    ):
        raise ValueError("compiled analytics metadata does not match the registered catalog item")


def require_fixed_lf_compiled_query(query: SqlQuery) -> None:
    """Verify a request-local LF query against its immutable server-owned shape."""
    template, db_slot = lf_acceptance_execution_shape(query.query_id)
    declarations = tuple(
        AnalyticsQueryParameter(name=name, value_type="date")
        for name in LF_ACCEPTANCE_PARAMETER_NAMES
    )
    date_sql, ordered_names = _compile_analytics_template(template, declarations)
    datetime_sql, _ = _compile_analytics_template(
        template, declarations, parameter_types={name: "datetime" for name in ordered_names}
    )
    aliases = tuple(alias for _, alias in LF_ACCEPTANCE_EXECUTION_RESULT_MAP)
    if (
        query.sql not in {date_sql, datetime_sql}
        or query.db_slot != db_slot
        or tuple(query.columns) != aliases
        or tuple(query.allowed_fields) != aliases
        or query.query_type != "unknown"
        or query.result_limit != 120
        or query.timeout_ms != 15_000
        or query.byte_budget != 1_048_576
        or query.sensitive_fields
        or len(query.params) != len(ordered_names)
    ):
        raise ValueError("fixed LF query shape mismatch")
    by_name = {parameter.name: parameter for parameter in declarations}
    for name, value in zip(ordered_names, query.params, strict=True):
        _validate_serialized_analytics_parameter(
            by_name[name],
            value,
            parameter_kind="datetime" if query.sql == datetime_sql else "date",
        )


def _compile_analytics_template(
    template: str,
    declarations: tuple[AnalyticsQueryParameter, ...],
    *,
    parameter_types: Mapping[str, str] | None = None,
) -> tuple[str, tuple[str, ...]]:
    by_name = {parameter.name: parameter for parameter in declarations}
    ordered: list[str] = []

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        declaration = by_name.get(name)
        if declaration is None:
            raise ValueError("analytics SQL template contains an undeclared parameter")
        ordered.append(name)
        if declaration.value_type == "date":
            if parameter_types is not None and parameter_types.get(name) == "datetime":
                return "TO_TIMESTAMP(SUBSTR(%s, 1, 26), 'YYYY-MM-DD\"T\"HH24:MI:SS.FF6')"
            return "TO_DATE(%s, 'YYYY-MM-DD')"
        raise ValueError("analytics parameter type is not supported")

    compiled = _PARAM_RE.sub(replace, template)
    required = {parameter.name for parameter in declarations if parameter.required}
    if set(ordered) != required:
        raise ValueError("analytics SQL template does not close its parameter schema")
    return compiled, tuple(ordered)


def _serialize_analytics_parameter(declaration: AnalyticsQueryParameter, value: object) -> str:
    if declaration.value_type == "date":
        if isinstance(value, datetime):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(
                    f"analytics parameter {declaration.name} requires an aware datetime"
                )
            return value.isoformat(timespec="microseconds")
        if not isinstance(value, date):
            raise ValueError(f"analytics parameter {declaration.name} requires a date")
        return value.isoformat()
    raise ValueError("analytics parameter type is not supported")


def _validate_serialized_analytics_parameter(
    declaration: AnalyticsQueryParameter,
    value: str,
    *,
    parameter_kind: str = "date",
) -> None:
    if declaration.value_type != "date":
        raise ValueError("analytics parameter type is not supported")
    if parameter_kind == "datetime":
        try:
            parsed_datetime = datetime.fromisoformat(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"analytics parameter {declaration.name} is not an ISO datetime"
            ) from exc
        if (
            parsed_datetime.tzinfo is None
            or parsed_datetime.utcoffset() is None
            or parsed_datetime.isoformat(timespec="microseconds") != value
        ):
            raise ValueError(
                f"analytics parameter {declaration.name} is not a canonical aware datetime"
            )
        return
    try:
        parsed_date = date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"analytics parameter {declaration.name} is not an ISO date") from exc
    if parsed_date.isoformat() != value:
        raise ValueError(f"analytics parameter {declaration.name} is not a canonical ISO date")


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
