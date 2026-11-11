from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import getcontext
from hashlib import sha256
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

import pytest

from app.application.data_services.oracle_sales_profile_query import (
    OracleSalesProfileObservationV1,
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
SCHEMA_DESCRIPTOR = "\x1e".join(
    (
        "1\x1fORDERID\x1fVARCHAR2\x1f64\x1f~\x1f~\x1fN",
        "2\x1fORDERDATE\x1fDATE\x1f7\x1f~\x1f~\x1fY",
        "3\x1fTOTALAMOUNT\x1fNUMBER\x1f22\x1f18\x1f2\x1fY",
    )
)
SCHEMA_FINGERPRINT = sha256(SCHEMA_DESCRIPTOR.encode("utf-8")).hexdigest()


class _ExecutorFake:
    def __init__(self, rows: list[list]) -> None:
        self.rows = rows
        self.queries: list[SqlQuery] = []

    def execute(self, query: SqlQuery) -> list[list]:
        self.queries.append(query)
        return self.rows


def _row(*, schema_descriptor: object = SCHEMA_DESCRIPTOR) -> list[object]:
    return [10, 10, 0, 0, 10, MINIMUM, MAXIMUM, schema_descriptor]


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
    catalog_item = build_oracle_sales_profile_query_catalog().resolve(ORACLE_SALES_PROFILE_QUERY_ID)
    assert query.query_id == ORACLE_SALES_PROFILE_QUERY_ID
    assert query.params == ()
    assert query.columns == list(ORACLE_SALES_PROFILE_RESULT_FIELDS)
    assert query.db_slot == "sales_db"
    assert query.result_limit == 1
    assert catalog_item.timeout_ms == query.timeout_ms == 5_000
    assert catalog_item.byte_budget == query.byte_budget == 1_048_576
    normalized = f" {query.sql.upper()} "
    normalized_shape = " ".join(normalized.split())
    assert normalized.lstrip().startswith("SELECT ")
    assert "FROM ALL_TAB_COLUMNS" in normalized
    assert "WITHIN GROUP (ORDER BY COLUMN_ID)" in normalized
    assert "STANDARD_HASH(" not in normalized
    assert "MAX(SCHEMA.SCHEMA_DESCRIPTOR) AS SCHEMA_DESCRIPTOR" in normalized
    assert "FROM DISSUSER.OR_ORDER O" in normalized
    assert normalized_shape.count(" CROSS JOIN ") == 1
    assert normalized_shape.count(" JOIN ") == 1
    for schema_field in (
        "COLUMN_NAME",
        "DATA_TYPE",
        "DATA_LENGTH",
        "DATA_PRECISION",
        "DATA_SCALE",
        "NULLABLE",
    ):
        assert schema_field in normalized
    for forbidden in (
        " INSERT ",
        " UPDATE ",
        " DELETE ",
        " MERGE ",
        " INNER JOIN ",
        " LEFT JOIN ",
        " RIGHT JOIN ",
        " FULL JOIN ",
        " NATURAL JOIN ",
        "CELLPHONE",
        "ADDRESS",
        "DRIVER",
        "VEHICLE",
    ):
        assert forbidden not in normalized
    assert profile.row_count == 10
    assert profile.data_as_of == MAXIMUM.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    assert profile.source_observed_at == OBSERVED_AT
    assert query.columns[-1] == "schema_descriptor"
    assert profile.schema_fingerprint == SCHEMA_FINGERPRINT
    assert profile.schema_fingerprint != profile.content_fingerprint
    profile_json = profile.model_dump_json()
    profile_ref_json = profile.to_ref().model_dump_json()
    assert SCHEMA_DESCRIPTOR not in profile_json
    assert SCHEMA_DESCRIPTOR not in profile_ref_json
    assert "schema_descriptor" not in profile_json
    assert "schema_descriptor" not in OracleSalesProfileObservationV1.model_fields
    assert "ORDERID" not in profile_json


@pytest.mark.parametrize(
    "rows",
    (
        [],
        [_row(), _row()],
        [[10, 10]],
        [["10", 10, 0, 0, 10, MINIMUM, MAXIMUM, SCHEMA_DESCRIPTOR]],
        [[10, 10, 0, 0, 10, "2020-01-01", MAXIMUM, SCHEMA_DESCRIPTOR]],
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
        "app.application.data_services.oracle_sales_profile_query.compile_registered_readonly_query",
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


@pytest.mark.parametrize(
    "schema_descriptor",
    (
        None,
        "",
        "x" * 4_001,
        SCHEMA_DESCRIPTOR + "\x1e",
        SCHEMA_DESCRIPTOR.replace("\x1fY", "\x1fM"),
        SCHEMA_DESCRIPTOR.replace("2\x1fORDERDATE", "1\x1fORDERDATE"),
        SCHEMA_DESCRIPTOR.replace("VARCHAR2", "VARCHAR2\n"),
    ),
)
def test_empty_overlong_or_malformed_schema_descriptor_fails_closed(
    schema_descriptor: object,
) -> None:
    adapter, _ = _adapter([_row(schema_descriptor=schema_descriptor)])

    with pytest.raises(OracleSalesProfileQueryError) as invalid:
        _profile(adapter)
    assert invalid.value.code == "ORACLE_SALES_PROFILE_RESULT_INVALID"


def test_observed_schema_fingerprint_changes_profile_identity() -> None:
    changed_descriptor = SCHEMA_DESCRIPTOR.replace("NUMBER\x1f22", "NUMBER\x1f24")
    first = _profile(_adapter([_row(schema_descriptor=SCHEMA_DESCRIPTOR)])[0])
    second = _profile(_adapter([_row(schema_descriptor=changed_descriptor)])[0])

    assert first.schema_fingerprint == sha256(SCHEMA_DESCRIPTOR.encode("utf-8")).hexdigest()
    assert second.schema_fingerprint == sha256(changed_descriptor.encode("utf-8")).hexdigest()
    assert first.content_hash != second.content_hash
    assert changed_descriptor not in second.model_dump_json()


def test_empty_table_all_null_key_and_future_date_fail_closed_without_division() -> None:
    cases = (
        ([0, 0, 0, 0, 0, None, None, SCHEMA_DESCRIPTOR], "ORACLE_SALES_PROFILE_EMPTY"),
        (
            [10, 0, 10, 0, 10, MINIMUM, MAXIMUM, SCHEMA_DESCRIPTOR],
            "ORACLE_SALES_PROFILE_KEY_UNAVAILABLE",
        ),
    )
    for row, code in cases:
        adapter, _ = _adapter([row])
        with pytest.raises(OracleSalesProfileQueryError) as invalid:
            _profile(adapter)
        assert invalid.value.code == code

    future = MAXIMUM.replace(tzinfo=UTC) + timedelta(days=365)
    adapter, _ = _adapter([[10, 10, 0, 0, 10, MINIMUM, future, SCHEMA_DESCRIPTOR]])
    with pytest.raises(OracleSalesProfileQueryError) as invalid:
        _profile(adapter)
    assert invalid.value.code == "ORACLE_SALES_PROFILE_RESULT_INVALID"


def test_profile_ratios_and_hash_ignore_process_decimal_context() -> None:
    original_precision = getcontext().prec
    try:
        getcontext().prec = 6
        first_adapter, _ = _adapter([[7, 5, 1, 1, 6, MINIMUM, MAXIMUM, SCHEMA_DESCRIPTOR]])
        first = _profile(first_adapter)
        getcontext().prec = 50
        second_adapter, _ = _adapter([[7, 5, 1, 1, 6, MINIMUM, MAXIMUM, SCHEMA_DESCRIPTOR]])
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
