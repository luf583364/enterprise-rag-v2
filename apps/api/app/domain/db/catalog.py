"""Governed Query Catalog.

The catalog is the allowlist of business DB capabilities. It replaces ad-hoc
SQL templates: slot extraction chooses intent, the catalog chooses an approved
query, and the builder only binds parameters.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.core.app_config import AppConfig, QueryCatalogItemConfig, get_app_config
from app.domain.db.slots import DbQueryType, DbSlots

_FORBIDDEN_SQL_RE = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|merge|call|exec)\b",
    re.IGNORECASE,
)
_SELECT_STAR_RE = re.compile(r"\bselect\s+\*", re.IGNORECASE)
_OUTER_SELECT_STAR_RE = re.compile(r"^\s*select\s+\*\s+from\s*\(", re.IGNORECASE | re.DOTALL)
_LIMIT_RE = re.compile(r"\blimit\b", re.IGNORECASE)


@dataclass(frozen=True)
class QueryCatalogItem:
    id: str
    query_type: DbQueryType
    db_slot: str
    description: str
    required_slots: tuple[str, ...]
    optional_slots: tuple[str, ...]
    roles: tuple[str, ...]
    max_rows: int
    sql: str
    result_fields: tuple[str, ...]
    sensitive_fields: tuple[str, ...]
    row_filters: dict[str, str]
    role_fields: dict[str, tuple[str, ...]]
    enum_labels: dict[str, dict[str, str]]
    presentation_title: str
    field_labels: dict[str, str]
    field_formats: dict[str, str]


class QueryCatalog:
    def __init__(self, items: list[QueryCatalogItem]) -> None:
        self._items = items

    def match(self, slots: DbSlots) -> QueryCatalogItem | None:
        for item in self._items:
            if item.query_type == slots.query_type:
                return item
        return None

    def all(self) -> list[QueryCatalogItem]:
        return list(self._items)


def build_query_catalog(config: AppConfig | None = None) -> QueryCatalog:
    source = config or get_app_config()
    items = [_item_from_config(item, source) for item in source.governed_query.catalog]
    return QueryCatalog(items)


def _item_from_config(item: QueryCatalogItemConfig, config: AppConfig) -> QueryCatalogItem:
    _validate_catalog_sql(item, config)
    return QueryCatalogItem(
        id=item.id,
        query_type=_coerce_query_type(item.query_type),
        db_slot=item.db_slot,
        description=item.description,
        required_slots=tuple(item.required_slots),
        optional_slots=tuple(item.optional_slots),
        roles=tuple(item.roles),
        max_rows=max(1, int(item.max_rows)),
        sql=item.sql.strip(),
        result_fields=tuple(item.result_fields),
        sensitive_fields=tuple(item.sensitive_fields),
        row_filters={role: fragment.strip() for role, fragment in item.row_filters.items()},
        role_fields={role: tuple(fields) for role, fields in item.role_fields.items()},
        enum_labels={key.upper(): value for key, value in config.enum_labels.items()},
        presentation_title=item.presentation_title.strip(),
        field_labels={key.upper(): value for key, value in item.field_labels.items()},
        field_formats={key.upper(): value for key, value in item.field_formats.items()},
    )


def _coerce_query_type(value: str) -> DbQueryType:
    allowed: set[str] = {
        "sales_order",
        "express_order",
        "express_by_order",
        "express_by_driver",
        "order_info",
        "brand_info",
        "order_by_brand",
        "unknown",
    }
    if value not in allowed:
        raise ValueError(f"unsupported query_type in catalog: {value}")
    return value  # type: ignore[return-value]


def _validate_catalog_sql(item: QueryCatalogItemConfig, config: AppConfig) -> None:
    sql = item.sql.strip()
    lowered = sql.lower()
    if not lowered.startswith("select"):
        raise ValueError(f"catalog query must be SELECT-only: {item.id}")
    if ";" in sql:
        raise ValueError(f"catalog query must not contain semicolons: {item.id}")
    if _FORBIDDEN_SQL_RE.search(sql):
        raise ValueError(f"catalog query contains forbidden SQL verb: {item.id}")
    select_star_matches = list(_SELECT_STAR_RE.finditer(sql))
    if select_star_matches and not (
        len(select_star_matches) == 1 and _OUTER_SELECT_STAR_RE.match(sql)
    ):
        raise ValueError(f"catalog query must not use SELECT *: {item.id}")
    db_slot = config.databases.get(item.db_slot)
    if db_slot and db_slot.driver == "oracle+oracledb" and _LIMIT_RE.search(sql):
        raise ValueError(f"oracle catalog query must use ROWNUM/FETCH FIRST, not LIMIT: {item.id}")
    if not item.result_fields:
        raise ValueError(f"catalog query must declare result_fields: {item.id}")
    missing = [slot for slot in item.required_slots if f":{slot}" not in sql]
    if missing:
        raise ValueError(f"catalog query missing required placeholders {missing}: {item.id}")
    _validate_declared_placeholders(sql, item, item.id)
    for role, fragment in item.row_filters.items():
        _validate_row_filter(role, fragment, item)
    result_field_set = set(item.result_fields)
    normalized_result_fields = {field.upper() for field in item.result_fields}
    unknown_presentation_fields = sorted(
        (
            {field.upper() for field in item.field_labels}
            | {field.upper() for field in item.field_formats}
        )
        - normalized_result_fields
    )
    if unknown_presentation_fields:
        raise ValueError(
            "catalog presentation references unknown fields "
            f"{unknown_presentation_fields}: {item.id}"
        )
    for role, fields in item.role_fields.items():
        unknown = [field for field in fields if field not in result_field_set]
        if unknown:
            raise ValueError(
                f"catalog role_fields reference unknown fields {unknown}: {item.id}/{role}"
            )


def _validate_row_filter(role: str, fragment: str, item: QueryCatalogItemConfig) -> None:
    fragment = fragment.strip()
    if not fragment:
        raise ValueError(f"catalog row_filter must not be empty: {item.id}/{role}")
    if ";" in fragment:
        raise ValueError(f"catalog row_filter must not contain semicolons: {item.id}/{role}")
    if _FORBIDDEN_SQL_RE.search(fragment):
        raise ValueError(f"catalog row_filter contains forbidden SQL verb: {item.id}/{role}")
    _validate_declared_placeholders(fragment, item, f"{item.id}/{role}")


def _validate_declared_placeholders(sql: str, item: QueryCatalogItemConfig, label: str) -> None:
    declared = set(item.required_slots) | set(item.optional_slots)
    placeholders = set(re.findall(r":([A-Za-z_][A-Za-z0-9_]*)", sql))
    undeclared = sorted(placeholders - declared)
    if undeclared:
        raise ValueError(f"catalog SQL references undeclared placeholders {undeclared}: {label}")
