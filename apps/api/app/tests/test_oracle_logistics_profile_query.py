from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

import pytest

from app.application.data_services.oracle_logistics_profile_query import (
    OracleLogisticsProfileObservationV1,
    OracleLogisticsProfileQueryAdapter,
    OracleLogisticsProfileQueryError,
)
from app.application.data_services.analytics_data_profile_registry import (
    FileSystemAnalyticsDataProfileRegistry,
)
from app.domain.db.catalog import (
    ORACLE_LOGISTICS_PROFILE_QUERY_ID,
    ORACLE_LOGISTICS_PROFILE_RESULT_FIELDS,
    QueryCatalog,
    build_oracle_logistics_profile_query_catalog,
)
from app.domain.db.sql_builder import SqlQuery

REPO_ROOT = Path(__file__).resolve().parents[4]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.profile_oracle_logistics import profile_oracle_logistics  # noqa: E402

OBSERVED_AT = datetime(2026, 8, 21, 12, tzinfo=UTC)
MINIMUM_DATE = datetime(2022, 1, 1)
MAXIMUM_DATE = datetime(2022, 6, 6)
SCHEMA_DESCRIPTOR = "\x1e".join(
    (
        "1\x1fEXPRESSORDERID\x1fVARCHAR2\x1f64\x1f~\x1f~\x1fN",
        "2\x1fSTATE\x1fNUMBER\x1f22\x1f10\x1f0\x1fY",
        "3\x1fLEAVEOUTDATE\x1fDATE\x1f7\x1f~\x1f~\x1fY",
        "4\x1fTRANSPORTTONNE\x1fNUMBER\x1f22\x1f18\x1f4\x1fY",
        "5\x1fDELIVERYTIME\x1fDATE\x1f7\x1f~\x1f~\x1fY",
        "6\x1fEXPFREIGHT\x1fNUMBER\x1f22\x1f18\x1f4\x1fY",
    )
)
SCHEMA_FINGERPRINT = sha256(SCHEMA_DESCRIPTOR.encode("utf-8")).hexdigest()


class _ExecutorFake:
    def __init__(self, rows: list[list[object]]) -> None:
        self.rows = rows
        self.queries: list[SqlQuery] = []

    def execute(self, query: SqlQuery) -> list[list[object]]:
        self.queries.append(query)
        return self.rows


def _row(
    *,
    row_count: int = 10,
    distinct_count: int = 10,
    null_count: int = 0,
    duplicate_count: int = 0,
    outbound_count: int = 6,
    tonne_count: int = 6,
    min_date: object = MINIMUM_DATE,
    max_date: object = MAXIMUM_DATE,
    min_tonne: object = Decimal("1.2500"),
    max_tonne: object = Decimal("8.5000"),
    schema_descriptor: object = SCHEMA_DESCRIPTOR,
) -> list[object]:
    return [
        row_count,
        distinct_count,
        null_count,
        duplicate_count,
        outbound_count,
        min_date if outbound_count else None,
        max_date if outbound_count else None,
        tonne_count,
        min_tonne if tonne_count else None,
        max_tonne if tonne_count else None,
        schema_descriptor,
    ]


def _adapter(
    rows: list[list[object]] | None = None,
) -> tuple[OracleLogisticsProfileQueryAdapter, _ExecutorFake]:
    executor = _ExecutorFake([_row()] if rows is None else rows)
    return (
        OracleLogisticsProfileQueryAdapter(
            catalog=build_oracle_logistics_profile_query_catalog(),
            executor=executor,
        ),
        executor,
    )


def _profile(adapter: OracleLogisticsProfileQueryAdapter):
    return profile_oracle_logistics(
        adapter,
        profile_id="profile:ep-logistics-observed-20260821",
        revision=1,
        profile_version="ep-logistics-observed.2026-08-21.1",
        observed_at=OBSERVED_AT,
    )


def test_catalog_adapter_and_executor_produce_aggregate_only_logistics_profile() -> None:
    adapter, executor = _adapter()

    profile = _profile(adapter)

    assert len(executor.queries) == 1
    query = executor.queries[0]
    assert query.query_id == ORACLE_LOGISTICS_PROFILE_QUERY_ID
    assert query.params == ()
    assert query.columns == list(ORACLE_LOGISTICS_PROFILE_RESULT_FIELDS)
    assert query.db_slot == "express_db"
    assert query.result_limit == 1
    normalized = " ".join(query.sql.upper().split())
    actual_outbound = "E.STATE IN (6, 7, 8) AND E.LEAVEOUTDATE IS NOT NULL"
    assert normalized.startswith("SELECT ")
    assert "FROM EXPUSER.EP_EXPRESSORDER E" in normalized
    assert normalized.count(actual_outbound) == 6
    assert "COUNT(DISTINCT E.EXPRESSORDERID)" in normalized
    assert "DELIVERYTIME" not in normalized.split("FROM EXPUSER.EP_EXPRESSORDER E")[0]
    for forbidden in (
        " INSERT ",
        " UPDATE ",
        " DELETE ",
        " MERGE ",
        " ORDERNUMS ",
        " DRIVER ",
        " VEHICLE ",
        " OR_ORDER ",
    ):
        assert forbidden not in f" {normalized} "

    assert profile.source_system == "ep-logistics-operational"
    assert profile.source_role == "logistics"
    assert profile.row_count == 10
    assert profile.date_ranges[0].time_role_id == "shipment_leave_out_period"
    assert profile.date_ranges[0].non_null_row_count == 6
    assert profile.data_as_of == MAXIMUM_DATE.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    assert profile.schema_fingerprint == SCHEMA_FINGERPRINT
    assert profile.schema_fingerprint != profile.content_fingerprint
    assert "CARRIER_FREIGHT_RAW_SEMANTICS_UNCONFIRMED" in profile.limitations
    serialized = profile.model_dump_json()
    assert SCHEMA_DESCRIPTOR not in serialized
    assert "schema_descriptor" not in serialized
    assert "ORDERNUMS" not in serialized
    assert "DELIVERYTIME" not in serialized
    assert "schema_descriptor" not in OracleLogisticsProfileObservationV1.model_fields


@pytest.mark.parametrize(
    "rows",
    (
        [],
        [_row(), _row()],
        [[10, 10]],
        [["10", 10, 0, 0, 6, MINIMUM_DATE, MAXIMUM_DATE, 6, 1, 8, SCHEMA_DESCRIPTOR]],
        [[10, 10, 0, 0, 6, "2022-01-01", MAXIMUM_DATE, 6, 1, 8, SCHEMA_DESCRIPTOR]],
        [[10, 10, 0, 0, 6, MINIMUM_DATE, MAXIMUM_DATE, 6, 1.0, 8, SCHEMA_DESCRIPTOR]],
    ),
)
def test_adapter_rejects_empty_multiple_wrong_shape_and_wrong_types(
    rows: list[list[object]],
) -> None:
    adapter, _ = _adapter(rows)

    with pytest.raises(OracleLogisticsProfileQueryError) as invalid:
        adapter.execute_profile_observation(
            query_id=ORACLE_LOGISTICS_PROFILE_QUERY_ID,
            readonly=True,
            observed_at=OBSERVED_AT,
        )
    assert invalid.value.code == "ORACLE_LOGISTICS_PROFILE_RESULT_INVALID"


def test_adapter_rejects_catalog_tampering_before_execution() -> None:
    approved = build_oracle_logistics_profile_query_catalog().resolve(
        ORACLE_LOGISTICS_PROFILE_QUERY_ID
    )
    tampered_items = (
        replace(approved, result_fields=(*approved.result_fields[:-1], "order_nums")),
        replace(approved, sql=f"{approved.sql} WHERE 1 = 1"),
        replace(approved, db_slot="sales_db"),
    )
    for item in tampered_items:
        executor = _ExecutorFake([_row()])
        adapter = OracleLogisticsProfileQueryAdapter(
            catalog=QueryCatalog([item]),
            executor=executor,
        )
        with pytest.raises(OracleLogisticsProfileQueryError) as invalid:
            adapter.execute_profile_observation(
                query_id=ORACLE_LOGISTICS_PROFILE_QUERY_ID,
                readonly=True,
                observed_at=OBSERVED_AT,
            )
        assert invalid.value.code == "ORACLE_LOGISTICS_PROFILE_QUERY_NOT_APPROVED"
        assert executor.queries == []


def test_profile_preserves_transport_tonne_failures_for_quality_gate() -> None:
    missing = _profile(_adapter([_row(tonne_count=5)])[0])
    negative = _profile(_adapter([_row(min_tonne=Decimal("-0.25"), max_tonne=Decimal("8"))])[0])

    assert "ACTUAL_OUTBOUND_TRANSPORT_TONNE_NULL" in missing.limitations
    assert "ACTUAL_OUTBOUND_TRANSPORT_TONNE_NEGATIVE" in negative.limitations
    assert (
        next(
            item
            for item in missing.data_quality
            if item.quality_metric_id == "actual_outbound_transport_tonne_valid_ratio"
        ).status
        == "fail"
    )
    assert next(
        item
        for item in negative.data_quality
        if item.quality_metric_id == "actual_outbound_transport_tonne_negative_presence"
    ).value == Decimal("1")


def test_1900_naive_oracle_date_roundtrips_and_first_registry_publish_succeeds(
    tmp_path: Path,
) -> None:
    adapter, _ = _adapter([_row(min_date=datetime(1900, 1, 1))])

    observation = adapter.execute_profile_observation(
        query_id=ORACLE_LOGISTICS_PROFILE_QUERY_ID,
        readonly=True,
        observed_at=OBSERVED_AT,
    )
    restored_observation = OracleLogisticsProfileObservationV1.model_validate_json(
        observation.model_dump_json()
    )

    assert observation.min_leave_out_date is not None
    assert observation.min_leave_out_date.replace(tzinfo=None) == datetime(1900, 1, 1)
    assert observation.min_leave_out_date.utcoffset() == timedelta(hours=8)
    assert observation.min_leave_out_date.isoformat() == "1900-01-01T00:00:00+08:00"
    assert observation.min_leave_out_date.utcoffset().total_seconds() % 60 == 0
    assert restored_observation == observation

    profile = _profile(_adapter([_row(min_date=datetime(1900, 1, 1))])[0])
    registry = FileSystemAnalyticsDataProfileRegistry(tmp_path / "profiles")
    profile_ref = registry.publish(profile)
    restored_profile = registry.load(
        profile_ref,
        expected_profile_family=profile.profile_family,
        expected_source_system=profile.source_system,
        expected_source_binding_version=profile.source_binding_version,
    )

    assert restored_profile == profile
    assert restored_profile.date_ranges[0].range_start.replace(tzinfo=None) == datetime(1900, 1, 1)


def test_empty_keyless_no_outbound_and_future_date_fail_closed() -> None:
    cases = (
        (
            _row(
                row_count=0,
                distinct_count=0,
                outbound_count=0,
                tonne_count=0,
            ),
            "ORACLE_LOGISTICS_PROFILE_EMPTY",
        ),
        (
            _row(
                distinct_count=0,
                null_count=10,
                outbound_count=6,
                tonne_count=6,
            ),
            "ORACLE_LOGISTICS_PROFILE_KEY_UNAVAILABLE",
        ),
        (
            _row(outbound_count=0, tonne_count=0),
            "ORACLE_LOGISTICS_PROFILE_DATE_UNAVAILABLE",
        ),
    )
    for row, code in cases:
        with pytest.raises(OracleLogisticsProfileQueryError) as invalid:
            _profile(_adapter([[*row]])[0])
        assert invalid.value.code == code

    future = OBSERVED_AT + timedelta(days=1)
    future_row = _row()
    future_row[6] = future
    with pytest.raises(OracleLogisticsProfileQueryError) as invalid:
        _profile(_adapter([future_row])[0])
    assert invalid.value.code == "ORACLE_LOGISTICS_PROFILE_RESULT_INVALID"


def test_unknown_query_and_non_readonly_fail_before_executor() -> None:
    adapter, executor = _adapter()
    for query_id, readonly, code in (
        (
            "analytics.logistics_shipment.unregistered.v1",
            True,
            "ORACLE_LOGISTICS_PROFILE_QUERY_NOT_APPROVED",
        ),
        (
            ORACLE_LOGISTICS_PROFILE_QUERY_ID,
            False,
            "ORACLE_LOGISTICS_PROFILE_READONLY_REQUIRED",
        ),
    ):
        with pytest.raises(OracleLogisticsProfileQueryError) as invalid:
            adapter.execute_profile_observation(
                query_id=query_id,
                readonly=readonly,
                observed_at=OBSERVED_AT,
            )
        assert invalid.value.code == code
    assert executor.queries == []
