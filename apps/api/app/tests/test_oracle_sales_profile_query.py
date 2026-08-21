from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import getcontext
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

import pytest

from app.application.oracle_sales_profile_query import (
    OracleSalesProfileQueryAdapter,
    OracleSalesProfileQueryError,
)
from app.domain.db.catalog import (
    ORACLE_SALES_PROFILE_QUERY_ID,
    ORACLE_SALES_PROFILE_RESULT_FIELDS,
    QueryCatalog,
    build_oracle_sales_profile_query_catalog,
)
from app.domain.db.sql_builder import SqlQuery

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.profile_oracle_sales import profile_oracle_sales  # noqa: E402

OBSERVED_AT = datetime(2026, 8, 21, 12, tzinfo=UTC)
MINIMUM = datetime(2020, 1, 1)
MAXIMUM = datetime(2026, 8, 1)


class _ExecutorFake:
    def __init__(self, rows: list[list]) -> None:
        self.rows = rows
        self.queries: list[SqlQuery] = []

    def execute(self, query: SqlQuery) -> list[list]:
        self.queries.append(query)
        return self.rows


def _row() -> list[object]:
    return [10, 10, 0, 0, 10, MINIMUM, MAXIMUM]


def _adapter(
    rows: list[list] | None = None,
) -> tuple[OracleSalesProfileQueryAdapter, _ExecutorFake]:
    executor = _ExecutorFake([_row()] if rows is None else rows)
    return (
        OracleSalesProfileQueryAdapter(
            catalog=build_oracle_sales_profile_query_catalog(),
            executor=executor,
        ),
        executor,
    )


def _profile(adapter: OracleSalesProfileQueryAdapter):
    return profile_oracle_sales(
        adapter,
        profile_id="profile:or-sales-observed-20260821",
        revision=1,
        profile_version="or-sales-observed.2026-08-21.1",
        observed_at=OBSERVED_AT,
    )


def test_catalog_to_adapter_to_executor_produces_real_profile_observation() -> None:
    adapter, executor = _adapter()

    profile = _profile(adapter)

    assert len(executor.queries) == 1
    query = executor.queries[0]
    assert query.query_id == ORACLE_SALES_PROFILE_QUERY_ID
    assert query.params == ()
    assert query.columns == list(ORACLE_SALES_PROFILE_RESULT_FIELDS)
    assert query.db_slot == "sales_db"
    assert query.result_limit == 1
    assert query.timeout_ms > 0
    assert query.byte_budget > 0
    normalized = f" {query.sql.upper()} "
    assert normalized.lstrip().startswith("SELECT ")
    for forbidden in (
        " INSERT ",
        " UPDATE ",
        " DELETE ",
        " MERGE ",
        " JOIN ",
        "CELLPHONE",
        "ADDRESS",
        "DRIVER",
        "VEHICLE",
    ):
        assert forbidden not in normalized
    assert profile.row_count == 10
    assert profile.data_as_of == MAXIMUM.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    assert profile.source_observed_at == OBSERVED_AT
    assert profile.schema_fingerprint != profile.content_fingerprint


@pytest.mark.parametrize(
    "rows",
    (
        [],
        [_row(), _row()],
        [[10, 10]],
        [["10", 10, 0, 0, 10, MINIMUM, MAXIMUM]],
        [[10, 10, 0, 0, 10, "2020-01-01", MAXIMUM]],
    ),
)
def test_adapter_rejects_empty_multiple_wrong_shape_and_wrong_types(rows: list[list]) -> None:
    adapter, _ = _adapter(rows)

    with pytest.raises(OracleSalesProfileQueryError) as invalid:
        adapter.execute_profile_observation(
            query_id=ORACLE_SALES_PROFILE_QUERY_ID,
            readonly=True,
            observed_at=OBSERVED_AT,
        )
    assert invalid.value.code == "ORACLE_SALES_PROFILE_RESULT_INVALID"


def test_adapter_rejects_catalog_field_and_sql_tampering_before_execution() -> None:
    approved = build_oracle_sales_profile_query_catalog().resolve(ORACLE_SALES_PROFILE_QUERY_ID)
    tampered_items = (
        replace(approved, result_fields=(*approved.result_fields[:-1], "phone")),
        replace(approved, sql=f"{approved.sql} WHERE 1 = 1"),
        replace(approved, db_slot="express_db"),
    )
    for item in tampered_items:
        executor = _ExecutorFake([_row()])
        adapter = OracleSalesProfileQueryAdapter(
            catalog=QueryCatalog([item]),
            executor=executor,
        )
        with pytest.raises(OracleSalesProfileQueryError) as invalid:
            adapter.execute_profile_observation(
                query_id=ORACLE_SALES_PROFILE_QUERY_ID,
                readonly=True,
                observed_at=OBSERVED_AT,
            )
        assert invalid.value.code == "ORACLE_SALES_PROFILE_QUERY_NOT_APPROVED"
        assert executor.queries == []


def test_adapter_rejects_compiled_query_db_slot_tampering(monkeypatch) -> None:
    catalog = build_oracle_sales_profile_query_catalog()
    executor = _ExecutorFake([_row()])
    from app.domain.db.sql_builder import compile_registered_readonly_query

    approved = compile_registered_readonly_query(catalog, ORACLE_SALES_PROFILE_QUERY_ID, {})
    monkeypatch.setattr(
        "app.application.oracle_sales_profile_query.compile_registered_readonly_query",
        lambda *_args, **_kwargs: approved.model_copy(update={"db_slot": "express_db"}),
    )
    adapter = OracleSalesProfileQueryAdapter(catalog=catalog, executor=executor)

    with pytest.raises(OracleSalesProfileQueryError) as invalid:
        adapter.execute_profile_observation(
            query_id=ORACLE_SALES_PROFILE_QUERY_ID,
            readonly=True,
            observed_at=OBSERVED_AT,
        )
    assert invalid.value.code == "ORACLE_SALES_PROFILE_QUERY_NOT_APPROVED"
    assert executor.queries == []


def test_empty_table_all_null_key_and_future_date_fail_closed_without_division() -> None:
    cases = (
        ([0, 0, 0, 0, 0, None, None], "ORACLE_SALES_PROFILE_EMPTY"),
        ([10, 0, 10, 0, 10, MINIMUM, MAXIMUM], "ORACLE_SALES_PROFILE_KEY_UNAVAILABLE"),
    )
    for row, code in cases:
        adapter, _ = _adapter([row])
        with pytest.raises(OracleSalesProfileQueryError) as invalid:
            _profile(adapter)
        assert invalid.value.code == code

    future = MAXIMUM.replace(tzinfo=UTC) + timedelta(days=365)
    adapter, _ = _adapter([[10, 10, 0, 0, 10, MINIMUM, future]])
    with pytest.raises(OracleSalesProfileQueryError) as invalid:
        _profile(adapter)
    assert invalid.value.code == "ORACLE_SALES_PROFILE_RESULT_INVALID"


def test_profile_ratios_and_hash_ignore_process_decimal_context() -> None:
    original_precision = getcontext().prec
    try:
        getcontext().prec = 6
        first_adapter, _ = _adapter([[7, 5, 1, 1, 6, MINIMUM, MAXIMUM]])
        first = _profile(first_adapter)
        getcontext().prec = 50
        second_adapter, _ = _adapter([[7, 5, 1, 1, 6, MINIMUM, MAXIMUM]])
        second = _profile(second_adapter)
    finally:
        getcontext().prec = original_precision

    assert first.data_quality == second.data_quality
    assert first.content_hash == second.content_hash


def test_unknown_query_and_non_readonly_invocation_fail_before_executor() -> None:
    adapter, executor = _adapter()
    for query_id, readonly, code in (
        ("analytics.sales_order.unregistered.v1", True, "ORACLE_SALES_PROFILE_QUERY_NOT_APPROVED"),
        (ORACLE_SALES_PROFILE_QUERY_ID, False, "ORACLE_SALES_PROFILE_READONLY_REQUIRED"),
    ):
        with pytest.raises(OracleSalesProfileQueryError) as invalid:
            adapter.execute_profile_observation(
                query_id=query_id,
                readonly=readonly,
                observed_at=OBSERVED_AT,
            )
        assert invalid.value.code == code
    assert executor.queries == []
