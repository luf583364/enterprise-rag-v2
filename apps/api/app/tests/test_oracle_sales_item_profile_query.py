from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256

import pytest
from pydantic import ValidationError

from app.application.data_services.oracle_sales_item_profile_query import (
    OracleSalesItemProfileObservationV1,
    OracleSalesItemProfileQueryAdapter,
    OracleSalesItemProfileQueryError,
)
from app.domain.db.catalog import (
    ORACLE_SALES_ITEM_PROFILE_QUERY_ID,
    ORACLE_SALES_ITEM_PROFILE_RESULT_FIELDS,
    QueryCatalog,
    _validate_oracle_sales_item_profile_sql,
    build_oracle_sales_item_profile_query_catalog,
)
from app.domain.db.sql_builder import SqlQuery

OBSERVED_AT = datetime(2026, 8, 24, 12, tzinfo=UTC)
MINIMUM_DATE = datetime(2022, 1, 1)
MAXIMUM_DATE = datetime(2022, 6, 6)
ITEM_SCHEMA_DESCRIPTOR = "\x1e".join(
    (
        "1\x1fORDERPRODUCTID\x1fVARCHAR2\x1f64\x1f~\x1f~\x1fN",
        "2\x1fORDERID\x1fVARCHAR2\x1f64\x1f~\x1f~\x1fY",
        "3\x1fSALECOUNT\x1fNUMBER\x1f22\x1f18\x1f4\x1fY",
    )
)
PARENT_SCHEMA_DESCRIPTOR = "\x1e".join(
    (
        "1\x1fORDERID\x1fVARCHAR2\x1f64\x1f~\x1f~\x1fN",
        "2\x1fORDERDATE\x1fDATE\x1f7\x1f~\x1f~\x1fY",
    )
)


class _ExecutorFake:
    def __init__(self, rows: list[list[object]]) -> None:
        self.rows = rows
        self.queries: list[SqlQuery] = []

    def execute(self, query: SqlQuery) -> list[list[object]]:
        self.queries.append(query)
        return self.rows


def _row() -> list[object]:
    return [
        10,
        9,
        1,
        0,
        1,
        8,
        1,
        1,
        7,
        MINIMUM_DATE,
        MAXIMUM_DATE,
        1,
        1,
        ITEM_SCHEMA_DESCRIPTOR,
        PARENT_SCHEMA_DESCRIPTOR,
    ]


def _adapter(
    rows: list[list[object]] | None = None,
) -> tuple[OracleSalesItemProfileQueryAdapter, _ExecutorFake]:
    executor = _ExecutorFake([_row()] if rows is None else rows)
    return (
        OracleSalesItemProfileQueryAdapter(
            catalog=build_oracle_sales_item_profile_query_catalog(),
            executor=executor,
        ),
        executor,
    )


def _observe(adapter: OracleSalesItemProfileQueryAdapter) -> OracleSalesItemProfileObservationV1:
    return adapter.execute_profile_observation(
        query_id=ORACLE_SALES_ITEM_PROFILE_QUERY_ID,
        readonly=True,
        observed_at=OBSERVED_AT,
    )


def test_catalog_adapter_produce_candidate_aggregate_observation_only() -> None:
    adapter, executor = _adapter()

    observation = _observe(adapter)

    assert len(executor.queries) == 1
    query = executor.queries[0]
    assert query.params == ()
    assert query.columns == list(ORACLE_SALES_ITEM_PROFILE_RESULT_FIELDS)
    assert query.db_slot == "sales_db"
    assert query.result_limit == 1
    normalized = " ".join(query.sql.upper().split())
    assert normalized.startswith("WITH ITEM_SOURCE AS (")
    assert normalized.count("FROM DISSUSER.OR_ORDERPRODUCT P") == 1
    assert normalized.count("FROM DISSUSER.OR_ORDER O") == 1
    assert normalized.count("FROM ALL_TAB_COLUMNS") == 2
    assert "NVL(SUM(" in normalized
    assert observation.row_count == 10
    assert observation.data_as_of.isoformat() == "2022-06-06T00:00:00+08:00"
    assert (
        observation.item_schema_fingerprint
        == sha256(ITEM_SCHEMA_DESCRIPTOR.encode("utf-8")).hexdigest()
    )
    assert (
        observation.parent_order_schema_fingerprint
        == sha256(PARENT_SCHEMA_DESCRIPTOR.encode("utf-8")).hexdigest()
    )
    serialized = observation.model_dump_json()
    assert ITEM_SCHEMA_DESCRIPTOR not in serialized
    assert PARENT_SCHEMA_DESCRIPTOR not in serialized
    assert "schema_descriptor" not in serialized
    assert "profile_id" not in OracleSalesItemProfileObservationV1.model_fields
    assert "source_binding" not in OracleSalesItemProfileObservationV1.model_fields


def test_empty_table_observation_uses_sql_contract_zero_counts() -> None:
    empty = [0, 0, 0, 0, 0, 0, 0, 0, 0, None, None, 0, 0]
    observation = _observe(
        _adapter([[*empty, ITEM_SCHEMA_DESCRIPTOR, PARENT_SCHEMA_DESCRIPTOR]])[0]
    )

    assert observation.row_count == 0
    assert observation.data_as_of is None
    assert observation.min_parent_order_date is None
    assert observation.max_parent_order_date is None


def test_observation_rejects_a_data_horizon_not_bound_to_parent_order_date() -> None:
    observation = _observe(_adapter()[0])
    values = observation.model_dump()
    values["data_as_of"] = datetime(2022, 6, 5, tzinfo=UTC)

    with pytest.raises(ValidationError, match="must equal the observed parent ORDERDATE maximum"):
        OracleSalesItemProfileObservationV1.model_validate(values)


def test_missing_parent_dates_do_not_substitute_observation_time() -> None:
    row = _row()
    row[8:11] = [0, None, None]

    observation = _observe(_adapter([row])[0])

    assert observation.row_count == 10
    assert observation.data_as_of is None


@pytest.mark.parametrize(
    "rows",
    (
        [],
        [_row(), _row()],
        [[10, 9]],
        [[None, *_row()[1:]]],
        [[True, *_row()[1:]]],
        [["10", *_row()[1:]]],
        [[*_row()[:9], "2022-01-01", *_row()[10:]]],
    ),
)
def test_adapter_rejects_wrong_result_shape_and_types(rows: list[list[object]]) -> None:
    with pytest.raises(OracleSalesItemProfileQueryError) as invalid:
        _observe(_adapter(rows)[0])

    assert invalid.value.code == "ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID"


@pytest.mark.parametrize(
    ("index", "value"),
    (
        (1, 10),
        (3, 1),
        (5, 9),
        (7, 9),
        (8, 8),
        (11, 11),
        (12, 10),
    ),
)
def test_adapter_rejects_non_closing_aggregate_counts(index: int, value: int) -> None:
    row = _row()
    row[index] = value

    with pytest.raises(OracleSalesItemProfileQueryError) as invalid:
        _observe(_adapter([row])[0])

    assert invalid.value.code == "ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID"


@pytest.mark.parametrize(
    "mutation",
    (
        lambda row: row.__setitem__(9, None),
        lambda row: row.__setitem__(10, datetime(2027, 1, 1)),
        lambda row: row.__setitem__(13, "bad descriptor"),
        lambda row: row.__setitem__(14, "1\x1fORDERID\x1fVARCHAR2\x1f0\x1f~\x1f~\x1fN"),
    ),
)
def test_adapter_rejects_invalid_dates_and_schema_descriptors(mutation: object) -> None:
    row = _row()
    mutation(row)  # type: ignore[operator]

    with pytest.raises(OracleSalesItemProfileQueryError) as invalid:
        _observe(_adapter([row])[0])

    assert invalid.value.code == "ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID"


def test_adapter_rejects_catalog_tampering_before_execution() -> None:
    approved = build_oracle_sales_item_profile_query_catalog().resolve(
        ORACLE_SALES_ITEM_PROFILE_QUERY_ID
    )
    tampered_items = (
        replace(approved, result_fields=(*approved.result_fields[:-1], "sale_price")),
        replace(approved, sql=f"{approved.sql}\n-- comment"),
        replace(approved, db_slot="express_db"),
        replace(approved, roles=("admin",)),
    )
    for item in tampered_items:
        executor = _ExecutorFake([_row()])
        adapter = OracleSalesItemProfileQueryAdapter(
            catalog=QueryCatalog([item]),
            executor=executor,
        )

        with pytest.raises(OracleSalesItemProfileQueryError) as invalid:
            _observe(adapter)

        assert invalid.value.code == "ORACLE_SALES_ITEM_PROFILE_QUERY_NOT_APPROVED"
        assert executor.queries == []


@pytest.mark.parametrize(
    "mutate_sql",
    (
        lambda sql: f"{sql}; DELETE FROM DISSUSER.OR_ORDERPRODUCT",
        lambda sql: f"{sql}\n-- comment",
        lambda sql: f"{sql}\n/* comment */",
        lambda sql: sql.replace("p.SALECOUNT AS sale_quantity", "p.SALEPRICE AS sale_quantity"),
        lambda sql: sql.replace(
            "FROM DISSUSER.OR_ORDERPRODUCT p",
            "FROM DISSUSER.OR_ORDERPRODUCT p JOIN DISSUSER.SECRET s ON 1 = 1",
        ),
    ),
)
def test_validator_rejects_writes_comments_extra_tables_and_columns(mutate_sql: object) -> None:
    approved_sql = (
        build_oracle_sales_item_profile_query_catalog()
        .resolve(ORACLE_SALES_ITEM_PROFILE_QUERY_ID)
        .sql
    )

    with pytest.raises(ValueError):
        _validate_oracle_sales_item_profile_sql(mutate_sql(approved_sql))  # type: ignore[operator]


def test_adapter_requires_exact_query_readonly_and_aware_observation_time() -> None:
    adapter, executor = _adapter()

    cases = (
        ("not-approved", True, OBSERVED_AT, "ORACLE_SALES_ITEM_PROFILE_QUERY_NOT_APPROVED"),
        (
            ORACLE_SALES_ITEM_PROFILE_QUERY_ID,
            False,
            OBSERVED_AT,
            "ORACLE_SALES_ITEM_PROFILE_READONLY_REQUIRED",
        ),
        (
            ORACLE_SALES_ITEM_PROFILE_QUERY_ID,
            True,
            OBSERVED_AT.replace(tzinfo=None),
            "ORACLE_SALES_ITEM_PROFILE_RESULT_INVALID",
        ),
    )
    for query_id, readonly, observed_at, expected_code in cases:
        with pytest.raises(OracleSalesItemProfileQueryError) as invalid:
            adapter.execute_profile_observation(
                query_id=query_id,
                readonly=readonly,
                observed_at=observed_at,
            )
        assert invalid.value.code == expected_code
    assert executor.queries == []
