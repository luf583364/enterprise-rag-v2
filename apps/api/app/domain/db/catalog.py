"""Governed Query Catalog.

The catalog is the allowlist of business DB capabilities. It replaces ad-hoc
SQL templates: slot extraction chooses intent, the catalog chooses an approved
query, and the builder only binds parameters.
"""

from __future__ import annotations

from collections.abc import Iterable
from hashlib import sha256
import re
from dataclasses import dataclass

from app.core.app_config import AppConfig, QueryCatalogItemConfig, get_app_config
from app.domain.agent_run.execution_result import ScopeGrantRef
from app.domain.agent_run.governed_analytics_query_spec import QueryExecutionBudgetV1
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.analytics.data_profile import (
    OR_EP_OPERATIONAL_PROFILE_FAMILY,
    SingleSourceDataProfileV1,
)
from app.domain.analytics.dimension_registry import P0_FIRST_SLICE_DIMENSION_IDS
from app.domain.analytics.metric_registry import (
    LOCKED_SALES_ORDER_ONLY_V1,
    SALES_ORDER_METRIC_VALIDITY_V1,
    SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,
)
from app.domain.analytics.source_binding import P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2
from app.domain.db.slots import DbQueryType, DbSlots
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

_FORBIDDEN_SQL_RE = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|merge|call|exec)\b",
    re.IGNORECASE,
)
_SELECT_STAR_RE = re.compile(r"\bselect\s+\*", re.IGNORECASE)
_OUTER_SELECT_STAR_RE = re.compile(r"^\s*select\s+\*\s+from\s*\(", re.IGNORECASE | re.DOTALL)
_LIMIT_RE = re.compile(r"\blimit\b", re.IGNORECASE)
_QUERY_START_RE = re.compile(r"^\s*(?:select|with)\b", re.IGNORECASE)

P0_SALES_MONTHLY_QUERY_ID = "analytics.sales_order.monthly_summary.v1"
P0_SALES_MONTHLY_QUERY_VERSION = "v1"
P0_SALES_SOURCE_ID = "or-sales-operational"
P0_SALES_DEFAULT_METRIC_IDS = (
    "sales_order_count",
    "sales_amount_total",
    "sales_actual_payable_total",
)
P0_SALES_LOCKED_COMPANION_METRIC_IDS = (
    "locked_sales_order_count",
    "locked_sales_amount_total",
    "locked_sales_actual_payable_total",
)
P0_SALES_METRIC_IDS = (
    *P0_SALES_DEFAULT_METRIC_IDS,
    *P0_SALES_LOCKED_COMPANION_METRIC_IDS,
)
P0_SALES_RESULT_FIELDS = (
    "period_month",
    *P0_SALES_METRIC_IDS,
)
_P0_SALES_EXECUTION_RESULT_MAP = (
    ("period_month", "p0_month"),
    ("sales_order_count", "p0_m01"),
    ("sales_amount_total", "p0_m02"),
    ("sales_actual_payable_total", "p0_m03"),
    ("locked_sales_order_count", "p0_m04"),
    ("locked_sales_amount_total", "p0_m05"),
    ("locked_sales_actual_payable_total", "p0_m06"),
)
P0_SALES_LOCKED_RESULT_FIELDS = P0_SALES_LOCKED_COMPANION_METRIC_IDS
P0_SALES_PARAMETER_NAMES = ("period_start", "period_end_exclusive")
P0_SALES_DIMENSION_IDS = ("sales_month",)
ORACLE_SALES_PROFILE_QUERY_ID = "analytics.sales_order.profile_observation.v1"
ORACLE_SALES_PROFILE_RESULT_FIELDS = (
    "row_count",
    "distinct_order_id_count",
    "null_order_id_count",
    "duplicate_order_id_count",
    "non_null_order_date_count",
    "min_order_date",
    "max_order_date",
    "schema_descriptor",
)

# Server-owned, owner-reviewed Oracle template. It is kept outside the public
# catalog descriptor so Routing/model-facing consumers cannot observe physical
# tables or columns. Runtime wiring is intentionally deferred to a later batch.
_P0_SALES_MONTHLY_SQL = """
SELECT p0_month,
       p0_m01,
       p0_m02,
       p0_m03,
       p0_m04,
       p0_m05,
       p0_m06
FROM (
    SELECT TO_CHAR(order_month, 'YYYY-MM') AS p0_month,
           SUM(CASE WHEN order_state IN (4, 5) THEN 1 ELSE 0 END) AS p0_m01,
           SUM(CASE WHEN order_state IN (4, 5) THEN total_amount ELSE 0 END) AS p0_m02,
           SUM(CASE WHEN order_state IN (4, 5) THEN actual_payable_amount ELSE 0 END) AS p0_m03,
           SUM(CASE WHEN order_state = 7 THEN 1 ELSE 0 END) AS p0_m04,
           SUM(CASE WHEN order_state = 7 THEN total_amount ELSE 0 END) AS p0_m05,
           SUM(CASE WHEN order_state = 7 THEN actual_payable_amount ELSE 0 END) AS p0_m06
    FROM (
        SELECT source_order_id,
               TRUNC(order_date, 'MM') AS order_month,
               order_state,
               total_amount,
               actual_payable_amount
        FROM (
            SELECT o.ORDERID AS source_order_id,
                   o.ORDERDATE AS order_date,
                   o.ORDERSTATE AS order_state,
                   o.TOTALAMOUNT AS total_amount,
                   o.REALTOTALPRICE AS actual_payable_amount,
                   ROW_NUMBER() OVER (
                       PARTITION BY o.ORDERID
                       ORDER BY o.ORDERDATE DESC NULLS LAST
                   ) AS dedupe_rank
            FROM DISSUSER.OR_ORDER o
            WHERE o.ORDERSTATE IN (4, 5, 7)
              AND o.ORDERDATE >= :period_start
              AND o.ORDERDATE < :period_end_exclusive
        )
        WHERE dedupe_rank = 1
    )
    GROUP BY order_month
    ORDER BY order_month
)
WHERE ROWNUM <= 120
""".strip()
_P0_SALES_EXECUTION_DB_SLOT = "sales_db"
_ORACLE_SALES_PROFILE_SQL = """
SELECT COUNT(*) AS row_count,
       COUNT(DISTINCT o.ORDERID) AS distinct_order_id_count,
       SUM(CASE WHEN o.ORDERID IS NULL THEN 1 ELSE 0 END) AS null_order_id_count,
       COUNT(o.ORDERID) - COUNT(DISTINCT o.ORDERID) AS duplicate_order_id_count,
       COUNT(o.ORDERDATE) AS non_null_order_date_count,
       MIN(o.ORDERDATE) AS min_order_date,
       MAX(o.ORDERDATE) AS max_order_date,
       MAX(schema.schema_descriptor) AS schema_descriptor
FROM DISSUSER.OR_ORDER o
CROSS JOIN (
    SELECT LISTAGG(
        TO_CHAR(COLUMN_ID, 'TM9') || CHR(31) ||
        COLUMN_NAME || CHR(31) ||
        DATA_TYPE || CHR(31) ||
        TO_CHAR(DATA_LENGTH, 'TM9') || CHR(31) ||
        NVL(TO_CHAR(DATA_PRECISION, 'TM9'), '~') || CHR(31) ||
        NVL(TO_CHAR(DATA_SCALE, 'TM9'), '~') || CHR(31) ||
        NULLABLE,
        CHR(30)
    ) WITHIN GROUP (ORDER BY COLUMN_ID) AS schema_descriptor
    FROM ALL_TAB_COLUMNS
    WHERE OWNER = 'DISSUSER'
      AND TABLE_NAME = 'OR_ORDER'
) schema
""".strip()
ORACLE_SALES_PROFILE_SQL_TEMPLATE_HASH = sha256(
    _ORACLE_SALES_PROFILE_SQL.encode("utf-8")
).hexdigest()


@dataclass(frozen=True)
class AnalyticsQueryParameter:
    """Logical parameter declaration; never a physical predicate fragment."""

    name: str
    value_type: str
    required: bool = True


@dataclass(frozen=True)
class GovernedAnalyticsQueryCatalogItem:
    """Safe public descriptor for one Execution-owned catalog entry.

    The actual SQL is deliberately stored only in ``QueryCatalog``'s private
    execution-template map. This value may be logged or projected to a planner
    without exposing Oracle identifiers.
    """

    id: str
    query_version: str
    capability_id: str
    authorized_source_id: str
    metric_ids: tuple[str, ...]
    dimension_ids: tuple[str, ...]
    time_role_id: str
    status_policy_refs: tuple[str, ...]
    included_statuses: tuple[int, ...]
    separately_reported_statuses: tuple[int, ...]
    separate_status_result_fields: tuple[str, ...]
    fact_grain: str
    dedupe_key_refs: tuple[str, ...]
    parameters: tuple[AnalyticsQueryParameter, ...]
    result_fields: tuple[str, ...]
    source_binding_ref: VersionedArtifactRefV1
    data_profile_ref: VersionedArtifactRefV1
    scope_grant_ref: ScopeGrantRef
    row_policy_refs: tuple[str, ...]
    field_policy_refs: tuple[str, ...]
    budget: QueryExecutionBudgetV1
    limitation_codes: tuple[str, ...]
    sql_template_hash: str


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
    def __init__(
        self,
        items: list[QueryCatalogItem],
        *,
        analytics_items: tuple[GovernedAnalyticsQueryCatalogItem, ...] = (),
        analytics_sql_templates: dict[str, str] | None = None,
        analytics_execution_db_slots: dict[str, str] | None = None,
        analytics_execution_result_maps: dict[str, tuple[tuple[str, str], ...]] | None = None,
    ) -> None:
        self._items = items
        item_ids = tuple(item.id for item in items)
        if len(item_ids) != len(set(item_ids)):
            raise ValueError("lookup query IDs must be unique")
        analytics_ids = tuple(item.id for item in analytics_items)
        if len(analytics_ids) != len(set(analytics_ids)):
            raise ValueError("analytics query IDs must be unique")
        if set(item_ids) & set(analytics_ids):
            raise ValueError("lookup and analytics query IDs must not overlap")
        self._analytics_items = {item.id: item for item in analytics_items}
        self._analytics_sql_templates = dict(analytics_sql_templates or {})
        self._analytics_execution_db_slots = dict(analytics_execution_db_slots or {})
        self._analytics_execution_result_maps = dict(analytics_execution_result_maps or {})
        if set(self._analytics_sql_templates) != set(self._analytics_items):
            raise ValueError("analytics descriptors and execution templates must match")
        if set(self._analytics_execution_db_slots) != set(self._analytics_items):
            raise ValueError("analytics descriptors and execution DB slots must match")
        if set(self._analytics_execution_result_maps) != set(self._analytics_items):
            raise ValueError("analytics descriptors and execution result maps must match")
        if any(not slot.strip() for slot in self._analytics_execution_db_slots.values()):
            raise ValueError("analytics execution DB slots must be non-empty")
        for query_id, item in self._analytics_items.items():
            _validate_analytics_execution_result_map(
                item,
                self._analytics_sql_templates[query_id],
                self._analytics_execution_result_maps[query_id],
            )

    def match(self, slots: DbSlots) -> QueryCatalogItem | None:
        for item in self._items:
            if item.query_type == slots.query_type:
                return item
        return None

    def all(self) -> list[QueryCatalogItem]:
        return list(self._items)

    def resolve(self, query_id: str) -> QueryCatalogItem:
        for item in self._items:
            if item.id == query_id:
                return item
        raise ValueError("lookup query is not registered")

    def analytics_all(self) -> tuple[GovernedAnalyticsQueryCatalogItem, ...]:
        return tuple(self._analytics_items[key] for key in sorted(self._analytics_items))

    def resolve_analytics(self, query_id: str) -> GovernedAnalyticsQueryCatalogItem:
        try:
            return self._analytics_items[query_id]
        except KeyError as exc:
            raise ValueError("analytics query is not registered") from exc

    def require_analytics_result_fields(
        self,
        query_id: str,
        requested_fields: Iterable[str],
    ) -> tuple[str, ...]:
        item = self.resolve_analytics(query_id)
        fields = tuple(requested_fields)
        if not fields or len(fields) != len(set(fields)):
            raise ValueError("analytics result fields must be non-empty and unique")
        if not set(fields) <= set(item.result_fields):
            raise ValueError("analytics result field is not registered")
        return fields

    def require_analytics_metric_ids(
        self,
        query_id: str,
        requested_metric_ids: Iterable[str],
    ) -> tuple[str, ...]:
        item = self.resolve_analytics(query_id)
        metric_ids = tuple(requested_metric_ids)
        if not metric_ids or len(metric_ids) != len(set(metric_ids)):
            raise ValueError("analytics metric IDs must be non-empty and unique")
        if not set(metric_ids) <= set(item.metric_ids):
            raise ValueError("analytics metric ID is not registered")
        return metric_ids

    def require_analytics_parameter_names(
        self,
        query_id: str,
        parameter_names: Iterable[str],
    ) -> tuple[str, ...]:
        item = self.resolve_analytics(query_id)
        names = tuple(parameter_names)
        expected = tuple(parameter.name for parameter in item.parameters if parameter.required)
        if names != expected:
            raise ValueError("analytics parameters must exactly match the registered schema")
        return names

    def execution_sql_template(self, query_id: str) -> str:
        """Execution-only access to a fixed server-owned SQL template."""

        self.resolve_analytics(query_id)
        return self._analytics_sql_templates[query_id]

    def execution_db_slot(self, query_id: str) -> str:
        """Execution-only server-owned route for a registered analytics query."""

        self.resolve_analytics(query_id)
        return self._analytics_execution_db_slots[query_id]

    def execution_result_aliases(self, query_id: str) -> tuple[str, ...]:
        """Return fixed Oracle-safe aliases for Execution/driver verification only."""

        item = self.resolve_analytics(query_id)
        result_map = self._analytics_execution_result_maps[query_id]
        _validate_analytics_execution_result_map(
            item,
            self._analytics_sql_templates[query_id],
            result_map,
        )
        return tuple(alias for _, alias in result_map)


def build_query_catalog(config: AppConfig | None = None) -> QueryCatalog:
    source = config or get_app_config()
    items = [_item_from_config(item, source) for item in source.governed_query.catalog]
    return QueryCatalog(items)


def build_oracle_sales_profile_query_catalog() -> QueryCatalog:
    """Return the fixed aggregate-only bootstrap query in the same catalog type."""

    _validate_oracle_sales_profile_sql(_ORACLE_SALES_PROFILE_SQL)
    item = QueryCatalogItem(
        id=ORACLE_SALES_PROFILE_QUERY_ID,
        query_type="unknown",
        db_slot=_P0_SALES_EXECUTION_DB_SLOT,
        description="Observe aggregate OR sales profile quality without detail rows.",
        required_slots=(),
        optional_slots=(),
        roles=("system",),
        max_rows=1,
        sql=_ORACLE_SALES_PROFILE_SQL,
        result_fields=ORACLE_SALES_PROFILE_RESULT_FIELDS,
        sensitive_fields=(),
        row_filters={},
        role_fields={},
        enum_labels={},
        presentation_title="",
        field_labels={},
        field_formats={},
    )
    return QueryCatalog([item])


def build_p0_sales_analytics_catalog(
    *,
    profile: SingleSourceDataProfileV1,
    grant: AuthorizedScopeGrant,
) -> QueryCatalog:
    """Publish the P0 OR_ORDER entry from resolved profile and scope artifacts.

    This is a pure catalog factory. It performs no database access and is not
    connected to the runtime container in this batch.
    """

    resolved_profile = SingleSourceDataProfileV1.model_validate(profile.model_dump())
    _require_p0_sales_profile(resolved_profile)
    _require_p0_sales_scope(grant, resolved_profile)
    binding = P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.publish(
        profile=resolved_profile,
        status="enabled",
    )
    if P0_SALES_DIMENSION_IDS != P0_FIRST_SLICE_DIMENSION_IDS:
        raise ValueError("P0 catalog dimensions must match the canonical registry slice")
    if SALES_ORDER_METRIC_VALIDITY_V1.included_statuses != (
        4,
        5,
    ) or SALES_ORDER_METRIC_VALIDITY_V1.separately_reported_statuses != (7,):
        raise ValueError("P0 catalog status buckets must match the canonical registry policy")
    if (
        LOCKED_SALES_ORDER_ONLY_V1.included_statuses != (7,)
        or LOCKED_SALES_ORDER_ONLY_V1.separately_reported_statuses
        or set(P0_SALES_LOCKED_RESULT_FIELDS) != set(P0_SALES_LOCKED_COMPANION_METRIC_IDS)
        or P0_SALES_RESULT_FIELDS != ("period_month", *P0_SALES_METRIC_IDS)
    ):
        raise ValueError("P0 locked companion metrics must close the locked-only policy")
    _validate_p0_sales_sql(
        _P0_SALES_MONTHLY_SQL,
        row_limit=120,
        execution_aliases=tuple(alias for _, alias in _P0_SALES_EXECUTION_RESULT_MAP),
    )
    item = GovernedAnalyticsQueryCatalogItem(
        id=P0_SALES_MONTHLY_QUERY_ID,
        query_version=P0_SALES_MONTHLY_QUERY_VERSION,
        capability_id="descriptive_analytics",
        authorized_source_id=P0_SALES_SOURCE_ID,
        metric_ids=P0_SALES_METRIC_IDS,
        dimension_ids=P0_SALES_DIMENSION_IDS,
        time_role_id="sales_order_period",
        status_policy_refs=(
            "sales_order_metric_validity.v1",
            "locked_sales_order_only.v1",
        ),
        included_statuses=(4, 5),
        separately_reported_statuses=(7,),
        separate_status_result_fields=P0_SALES_LOCKED_RESULT_FIELDS,
        fact_grain="sales_order_head",
        dedupe_key_refs=("source_order_id",),
        parameters=(
            AnalyticsQueryParameter(name="period_start", value_type="date"),
            AnalyticsQueryParameter(name="period_end_exclusive", value_type="date"),
        ),
        result_fields=P0_SALES_RESULT_FIELDS,
        source_binding_ref=binding.to_ref(),
        data_profile_ref=resolved_profile.to_ref(),
        scope_grant_ref=grant.to_execution_ref(),
        row_policy_refs=grant.row_policy_refs,
        field_policy_refs=grant.field_policy_refs,
        budget=QueryExecutionBudgetV1(
            timeout_ms=15_000,
            row_limit=120,
            byte_budget=1_048_576,
        ),
        limitation_codes=(SOURCE_CURRENCY_UNCONFIRMED_LIMITATION,),
        sql_template_hash=sha256(_P0_SALES_MONTHLY_SQL.encode("utf-8")).hexdigest(),
    )
    return QueryCatalog(
        [],
        analytics_items=(item,),
        analytics_sql_templates={item.id: _P0_SALES_MONTHLY_SQL},
        analytics_execution_db_slots={item.id: _P0_SALES_EXECUTION_DB_SLOT},
        analytics_execution_result_maps={item.id: _P0_SALES_EXECUTION_RESULT_MAP},
    )


def _require_p0_sales_profile(profile: SingleSourceDataProfileV1) -> None:
    if (
        profile.source_system != P0_SALES_SOURCE_ID
        or profile.profile_family != OR_EP_OPERATIONAL_PROFILE_FAMILY
        or profile.source_role != "sales"
        or profile.source_binding_version != P0_OR_ORDER_SOURCE_BINDING_TEMPLATE_V2.binding_version
    ):
        raise ValueError("P0 analytics requires the resolved OR sales DataProfile")
    keys = {observation.semantic_key_id: observation for observation in profile.key_uniqueness}
    order_key = keys.get("source_order_id")
    if order_key is None or not order_key.is_non_null or not order_key.is_unique:
        raise ValueError("P0 analytics requires a unique, non-null source_order_id observation")
    if "sales_order_period" not in {item.time_role_id for item in profile.date_ranges}:
        raise ValueError("P0 analytics requires the sales_order_period observation")


def _require_p0_sales_scope(
    grant: AuthorizedScopeGrant,
    profile: SingleSourceDataProfileV1,
) -> None:
    if grant.scope_outcome == "denied" or grant.workspace not in {"business", "hybrid"}:
        raise ValueError("P0 analytics requires an authorized business scope")
    if "business.descriptive_analysis" not in grant.authorized_goal_types:
        raise ValueError("P0 analytics goal is not authorized")
    if "descriptive_analytics" not in grant.authorized_capability_ids:
        raise ValueError("P0 analytics capability is not authorized")
    if P0_SALES_SOURCE_ID not in grant.authorized_source_ids:
        raise ValueError("P0 OR sales source is not authorized")
    if grant.data_profile_version != profile.profile_version:
        raise ValueError("ScopeGrant DataProfile version does not match the resolved profile")
    if grant.source_binding_version != profile.source_binding_version:
        raise ValueError("ScopeGrant source binding version does not match the resolved profile")
    if not grant.row_policy_refs or not grant.field_policy_refs:
        raise ValueError("P0 analytics requires row and field policy refs")


def _validate_p0_sales_sql(
    sql: str,
    *,
    row_limit: int,
    execution_aliases: tuple[str, ...],
) -> None:
    normalized = " ".join(sql.upper().split())
    required_fragments = (
        "FROM DISSUSER.OR_ORDER",
        "O.ORDERSTATE IN (4, 5, 7)",
        "PARTITION BY O.ORDERID",
        "WHERE DEDUPE_RANK = 1",
        "TRUNC(ORDER_DATE, 'MM')",
        "SUM(CASE WHEN ORDER_STATE IN (4, 5) THEN 1 ELSE 0 END) AS P0_M01",
        "SUM(CASE WHEN ORDER_STATE IN (4, 5) THEN TOTAL_AMOUNT ELSE 0 END) AS P0_M02",
        "SUM(CASE WHEN ORDER_STATE IN (4, 5) THEN ACTUAL_PAYABLE_AMOUNT ELSE 0 END) AS P0_M03",
        "SUM(CASE WHEN ORDER_STATE = 7 THEN 1 ELSE 0 END) AS P0_M04",
        "SUM(CASE WHEN ORDER_STATE = 7 THEN TOTAL_AMOUNT ELSE 0 END) AS P0_M05",
        "SUM(CASE WHEN ORDER_STATE = 7 THEN ACTUAL_PAYABLE_AMOUNT ELSE 0 END) AS P0_M06",
        ":PERIOD_START",
        ":PERIOD_END_EXCLUSIVE",
        f"WHERE ROWNUM <= {row_limit}",
    )
    if any(fragment not in normalized for fragment in required_fragments):
        raise ValueError("P0 analytics SQL template does not match approved semantics")
    if any(
        token in normalized
        for token in (
            " JOIN ",
            "OR_ORDERPRODUCT",
            "EP_EXPRESSORDER",
            "CELLPHONE",
            "SHIPTO",
            "ADDRESS",
            "DRIVER",
            "VEHICLE",
        )
    ):
        raise ValueError("P0 analytics SQL template exceeds the approved source or field scope")
    if ";" in sql or _FORBIDDEN_SQL_RE.search(sql):
        raise ValueError("P0 analytics SQL template must remain SELECT-only")
    expected_projection = "SELECT " + ", ".join(alias.upper() for alias in execution_aliases)
    rownum_matches = re.findall(r"\bROWNUM\b", normalized)
    group_position = normalized.rfind("GROUP BY ORDER_MONTH")
    order_position = normalized.rfind("ORDER BY ORDER_MONTH")
    rownum_position = normalized.rfind(f"WHERE ROWNUM <= {row_limit}")
    if (
        not normalized.startswith(f"{expected_projection} FROM (")
        or not normalized.endswith(f") WHERE ROWNUM <= {row_limit}")
        or normalized.count("SELECT ") != 4
        or len(rownum_matches) != 1
        or not 0 <= group_position < order_position < rownum_position
        or "FETCH FIRST" in normalized
        or re.search(r"\bLIMIT\b", normalized) is not None
    ):
        raise ValueError(
            "P0 analytics row cap must be the unique outer wrapper after grouped ordering"
        )
    declared_aliases = tuple(
        match.upper() for match in re.findall(r"\bAS\s+([A-Za-z][A-Za-z0-9_$#]*)", sql)
    )
    if declared_aliases[: len(execution_aliases)] != tuple(
        alias.upper() for alias in execution_aliases
    ):
        raise ValueError("P0 analytics SQL result alias order does not match the execution map")


def _validate_analytics_execution_result_map(
    item: GovernedAnalyticsQueryCatalogItem,
    sql_template: str,
    result_map: tuple[tuple[str, str], ...],
) -> None:
    logical_fields = tuple(logical for logical, _ in result_map)
    aliases = tuple(alias for _, alias in result_map)
    if logical_fields != item.result_fields:
        raise ValueError("analytics execution result map must match logical result field order")
    if len(aliases) != len(set(alias.upper() for alias in aliases)):
        raise ValueError("analytics execution result aliases must be unique")
    if any(
        len(alias.encode("ascii", errors="ignore")) != len(alias)
        or len(alias.encode("ascii")) > 30
        or re.fullmatch(r"[A-Za-z][A-Za-z0-9_$#]*", alias, flags=re.ASCII) is None
        for alias in aliases
    ):
        raise ValueError("analytics execution result alias is not Oracle-safe")
    declared = tuple(
        match.upper() for match in re.findall(r"\bAS\s+([A-Za-z][A-Za-z0-9_$#]*)", sql_template)
    )
    if declared[: len(aliases)] != tuple(alias.upper() for alias in aliases):
        raise ValueError("analytics SQL result aliases do not match the fixed execution map")


def _validate_oracle_sales_profile_sql(sql: str) -> None:
    normalized = " ".join(sql.upper().split())
    required_fragments = (
        "COUNT(*) AS ROW_COUNT",
        "COUNT(DISTINCT O.ORDERID) AS DISTINCT_ORDER_ID_COUNT",
        "SUM(CASE WHEN O.ORDERID IS NULL THEN 1 ELSE 0 END) AS NULL_ORDER_ID_COUNT",
        "COUNT(O.ORDERID) - COUNT(DISTINCT O.ORDERID) AS DUPLICATE_ORDER_ID_COUNT",
        "COUNT(O.ORDERDATE) AS NON_NULL_ORDER_DATE_COUNT",
        "MIN(O.ORDERDATE) AS MIN_ORDER_DATE",
        "MAX(O.ORDERDATE) AS MAX_ORDER_DATE",
        "MAX(SCHEMA.SCHEMA_DESCRIPTOR) AS SCHEMA_DESCRIPTOR",
        "LISTAGG(",
        "COLUMN_NAME",
        "DATA_TYPE",
        "DATA_LENGTH",
        "DATA_PRECISION",
        "DATA_SCALE",
        "NULLABLE",
        "WITHIN GROUP (ORDER BY COLUMN_ID)",
        "FROM ALL_TAB_COLUMNS",
        "OWNER = 'DISSUSER'",
        "TABLE_NAME = 'OR_ORDER'",
        "WITHIN GROUP (ORDER BY COLUMN_ID) AS SCHEMA_DESCRIPTOR",
        "FROM DISSUSER.OR_ORDER O CROSS JOIN ( SELECT LISTAGG(",
        ") SCHEMA",
    )
    if any(fragment not in normalized for fragment in required_fragments):
        raise ValueError("Oracle sales profile query does not match the approved aggregate shape")
    if any(
        token in normalized
        for token in (
            " INNER JOIN ",
            " LEFT JOIN ",
            " RIGHT JOIN ",
            " FULL JOIN ",
            " NATURAL JOIN ",
            "OR_ORDERPRODUCT",
            "EP_EXPRESSORDER",
            "CELLPHONE",
            "SHIPTO",
            "ADDRESS",
            "DRIVER",
            "VEHICLE",
        )
    ):
        raise ValueError("Oracle sales profile query exceeds the approved source or field scope")
    if normalized.count(" CROSS JOIN ") != 1 or normalized.count(" JOIN ") != 1:
        raise ValueError("Oracle sales profile query must contain only the approved schema join")
    if ":" in sql or ";" in sql or _FORBIDDEN_SQL_RE.search(sql):
        raise ValueError("Oracle sales profile query must remain parameter-free and SELECT-only")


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
    if not _QUERY_START_RE.match(sql) or "select" not in sql.lower():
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
