"""Business-side reader for an explicitly approved, whole-source LF period grant."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from app.application.data_services.analytics_data_profile_registry import (
    FileSystemAnalyticsDataProfileRegistry,
)
from app.application.data_services.analytics_data_quality_gate_registry import (
    FileSystemAnalyticsDataQualityGateRegistry,
)
from app.application.data_services.analytics_source_binding_registry import (
    FileSystemAnalyticsSourceBindingRegistry,
)
from app.application.data_services.lf_runtime_closure import (
    ExactLfRuntimeClosureProvider,
    LfOracleSchemaFingerprintPreflight,
    lf_runtime_versions_for_source,
)
from app.core.app_config import get_app_config
from app.domain.analytics.period_dataset import (
    PERIOD_RULES,
    PeriodBucket,
    PeriodDataset,
    PeriodObservation,
)
from app.domain.analytics.sales_provider import SalesProviderError
from app.domain.db.catalog import LF_SALES_SOURCE_ID
from app.domain.db.period_aggregate import period_aggregate_sql
from app.infrastructure.db.factory import build_sales_publication_executor


@lru_cache(maxsize=2)
def _reader(source_id):
    config = get_app_config()
    slot = "sales_db" if source_id == LF_SALES_SOURCE_ID else "express_db"
    executor = build_sales_publication_executor(config, slot_name=slot)
    root = Path(__file__).resolve().parents[3] / "data/analytics-runtime/lf-acceptance"
    closure = ExactLfRuntimeClosureProvider(
        profile_registry=FileSystemAnalyticsDataProfileRegistry(root / "data-profiles"),
        source_binding_registry=FileSystemAnalyticsSourceBindingRegistry(root / "source-bindings"),
        data_quality_gate_registry=FileSystemAnalyticsDataQualityGateRegistry(
            root / "quality-gates"
        ),
        schema_preflight=LfOracleSchemaFingerprintPreflight(
            readonly_connection_for_source=lambda _: executor.readonly_metadata_connection()
        ),
    )
    return executor, closure


def read_live_period(query, selection, grant, request_id, deadline):
    import oracledb

    _, source, _, unit = PERIOD_RULES[query.rule_id]
    if (
        selection["entities"]
        or selection["timezone"] != "Asia/Shanghai"
        or (selection["profile_version"], selection["source_binding_version"])
        != lf_runtime_versions_for_source(source)
    ):
        raise SalesProviderError("SCOPE_UNSUPPORTED", status=403)
    if (
        query.period_start < grant.coverage_start
        or query.period_end_exclusive > grant.coverage_end_exclusive
    ):
        raise SalesProviderError("PERIOD_OUTSIDE_COVERAGE", status=422)
    executor, closure = _reader(source)
    closure.detail_source_versions(source, request_id)
    is_sales = source == LF_SALES_SOURCE_ID
    profile = closure.published_profile(
        "sales_order_count_by_month" if is_sales else "shipment_count_by_outbound_month"
    )
    time_role = "sales_order_period" if is_sales else "shipment_leave_out_period"
    covered = next(
        (r for r in profile.date_ranges if r.time_role_id == time_role and r.non_null_row_count),
        None,
    )
    if (
        covered is None
        or query.period_start < covered.range_start.date()
        or query.period_end_exclusive - timedelta(days=1) > covered.range_end.date()
    ):
        raise SalesProviderError("PERIOD_OUTSIDE_COVERAGE", status=422)
    buckets = {}
    cursor_day = query.period_start
    while cursor_day < query.period_end_exclusive:
        buckets[cursor_day] = []
        cursor_day = (
            (cursor_day.replace(day=28) + timedelta(days=4)).replace(day=1)
            if query.granularity == "month"
            else cursor_day + timedelta(days=1)
        )

    def remaining_ms():
        remaining = int((deadline - datetime.now(UTC)).total_seconds() * 1000)
        if remaining < 1:
            raise SalesProviderError("PROVIDER_QUERY_TIMEOUT", status=504)
        return remaining

    def exact_numbers(cursor, metadata):
        if metadata.type_code == oracledb.DB_TYPE_NUMBER:
            return cursor.var(str, arraysize=cursor.arraysize, outconverter=Decimal)

    with executor.readonly_metadata_connection() as connection, connection.cursor() as db:
        connection.call_timeout = remaining_ms()
        observed_at = datetime.now(UTC)
        db.outputtypehandler = exact_numbers
        db.execute(
            period_aggregate_sql(query.rule_id, query.granularity == "month"),
            period_start=query.period_start,
            period_end=query.period_end_exclusive,
        )
        for index, (stamp, grade, value, shipments, bad) in enumerate(db):
            connection.call_timeout = remaining_ms()
            if (
                index >= 8192
                or bad != 0
                or not isinstance(stamp, datetime)
                or stamp.date() not in buckets
                or not isinstance(value, Decimal)
                or shipments is not None
                and shipments != int(shipments)
            ):
                raise SalesProviderError("PERIOD_DATA_UNVERIFIED", status=409)
            buckets[stamp.date()].append(
                PeriodObservation(
                    grade=grade,
                    value=format(value, "f"),
                    shipments=int(shipments) if shipments is not None else None,
                )
            )
    data = PeriodDataset(
        unit=unit, buckets=tuple(PeriodBucket(start=d, rows=r) for d, r in buckets.items())
    )
    return data.normalized(query), observed_at
