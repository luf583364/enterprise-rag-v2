"""Safety and correctness tests for the Oracle sales/logistics audit tool."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from app.core.app_config import DatabaseSlotConfig


def _load_audit_module() -> ModuleType:
    script = Path(__file__).resolve().parents[4] / "scripts" / "audit_sales_logistics_readonly.py"
    spec = importlib.util.spec_from_file_location("sales_logistics_readonly_audit", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


audit = _load_audit_module()


def _slot(**overrides: object) -> DatabaseSlotConfig:
    values: dict[str, object] = {
        "enabled": True,
        "driver": "oracle+oracledb",
        "host": "db.internal",
        "port": 1521,
        "service_name": "service",
        "user": "readonly_user",
        "password": "secret",
        "readonly": True,
    }
    values.update(overrides)
    return DatabaseSlotConfig.model_validate(values)


class _FakeCursor:
    def __init__(self, calls: list[str], *, fail: bool = False) -> None:
        self.calls = calls
        self.fail = fail

    def execute(self, sql: str) -> None:
        self.calls.append(sql)
        if self.fail:
            raise RuntimeError("cannot set read-only")

    def close(self) -> None:
        return


class _FakeConnection:
    def __init__(self, *, fail: bool = False, cursor_fail: bool = False) -> None:
        self.calls: list[str] = []
        self.rolled_back = False
        self.closed = False
        self.fail = fail
        self.cursor_fail = cursor_fail

    def cursor(self) -> _FakeCursor:
        if self.cursor_fail:
            raise RuntimeError("cannot create cursor")
        return _FakeCursor(self.calls, fail=self.fail)

    def rollback(self) -> None:
        self.rolled_back = True

    def close(self) -> None:
        self.closed = True


@pytest.mark.parametrize(
    ("overrides", "message"),
    (
        ({"enabled": False}, "disabled"),
        ({"driver": "mysql+pymysql", "database": "db"}, "not Oracle"),
        ({"readonly": False}, "readonly=true"),
        ({"password": ""}, "incomplete"),
        ({"user": "SYSTEM"}, "privileged"),
    ),
)
def test_slot_validation_fails_closed(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(RuntimeError, match=message):
        audit.validate_audit_slot("source", _slot(**overrides))


def test_identifier_validation_accepts_dictionary_names_only() -> None:
    assert audit.checked_identifier("lf_ceshi") == "LF_CESHI"
    with pytest.raises(ValueError, match="unsafe Oracle dictionary identifier"):
        audit.checked_identifier('LF_CESHI" WHERE 1=1 --')


def test_dictionary_shape_builder_excludes_whole_unsafe_objects() -> None:
    rows = (
        ("DISSUSER", "LF_CESHI", "ORDER_NUM", "VARCHAR2", "Y", 1),
        ("DISSUSER", "LF_CESHI", "ORDER_DATE", "DATE", "Y", 2),
        ("DISSUSER", "QUOTED_TABLE", "ORDER_NUM", "VARCHAR2", "Y", 1),
        ("DISSUSER", "QUOTED_TABLE", "mixed case", "VARCHAR2", "Y", 2),
        ("DISSUSER", "BIN$unsafe+name", "ORDER_NUM", "VARCHAR2", "Y", 1),
    )

    shapes = audit.table_shapes_from_rows(rows)

    assert [(shape.owner, shape.name) for shape in shapes] == [("DISSUSER", "LF_CESHI")]


def test_readonly_session_sets_transaction_and_always_rolls_back() -> None:
    connection = _FakeConnection()

    with pytest.raises(RuntimeError, match="stop"):
        with audit.ReadOnlyOracleSession(connection):
            raise RuntimeError("stop")

    assert connection.calls == ["SET TRANSACTION READ ONLY"]
    assert connection.rolled_back is True
    assert connection.closed is True


def test_readonly_session_closes_when_readonly_setup_fails() -> None:
    connection = _FakeConnection(fail=True)

    with pytest.raises(RuntimeError, match="cannot set read-only"):
        with audit.ReadOnlyOracleSession(connection):
            pytest.fail("body must not run")

    assert connection.rolled_back is True
    assert connection.closed is True


def test_readonly_session_closes_when_cursor_creation_fails() -> None:
    connection = _FakeConnection(cursor_fail=True)

    with pytest.raises(RuntimeError, match="cannot create cursor"):
        with audit.ReadOnlyOracleSession(connection):
            pytest.fail("body must not run")

    assert connection.rolled_back is True
    assert connection.closed is True


def test_connector_closes_when_timeout_configuration_fails() -> None:
    class TimeoutFailureConnection(_FakeConnection):
        @property
        def call_timeout(self) -> int:
            return 0

        @call_timeout.setter
        def call_timeout(self, _value: int) -> None:
            raise RuntimeError("cannot configure timeout")

    connection = TimeoutFailureConnection()

    class FakeOracleDb:
        @staticmethod
        def connect(**_kwargs: object) -> TimeoutFailureConnection:
            return connection

    with pytest.raises(RuntimeError, match="cannot configure timeout"):
        audit.connect_readonly(FakeOracleDb(), _slot())

    assert connection.rolled_back is True
    assert connection.closed is True


def _shape(name: str, columns: set[str]) -> object:
    return audit.TableShape(
        owner="DISSUSER",
        name=name,
        columns=tuple(
            audit.ColumnShape(column, "VARCHAR2", True, index)
            for index, column in enumerate(sorted(columns), start=1)
        ),
    )


def test_table_discovery_uses_signatures_and_rejects_equal_candidates() -> None:
    signature = audit.ROLE_SIGNATURES["sales"]
    selected = _shape("SELECTED", set(signature.required))
    partial = _shape("PARTIAL", set(signature.required - {"REAL_TOTAL_PRICE"}))

    assert audit.select_table((partial, selected), "sales").name == "SELECTED"

    second = _shape("SECOND", set(signature.required | {"PRODUCT_NAME"}))
    with pytest.raises(RuntimeError, match="ambiguous sales table candidates"):
        audit.select_table((selected, second), "sales")


def test_profile_reports_join_risk_without_exposing_business_keys() -> None:
    sales_rows = (
        ("ORDER-SECRET-A", "2025-01-01"),
        ("ORDER-SECRET-B", "2025-01-02"),
        ("ORDER-SECRET-C", "2025-01-03"),
    )
    empty_dates = (None,) * len(audit._DATE_FIELDS)
    logistics_rows = (
        ("SHIPMENT-SECRET-1", "ORDER-SECRET-A", *empty_dates),
        ("SHIPMENT-SECRET-2", "ORDER-SECRET-A", *empty_dates),
        ("SHIPMENT-SECRET-2", "ORDER-SECRET-A", *empty_dates),
        ("SHIPMENT-SECRET-3", "ORDER-SECRET-B", *empty_dates),
        ("SHIPMENT-SECRET-4", "ORDER-LOGISTICS-ONLY", *empty_dates),
    )

    profile = audit.build_profile(sales_rows, logistics_rows)

    assert profile["sales"]["row_count"] == 3
    assert profile["logistics"]["unique_shipment_count"] == 4
    assert profile["logistics"]["duplicate_shipment_group_count"] == 1
    assert profile["order_shipment_bridge"]["distinct_pair_count"] == 4
    assert profile["order_shipment_bridge"]["orders_with_multiple_shipments"] == 1
    assert profile["order_shipment_bridge"]["shipments_with_multiple_orders"] == 0
    assert profile["join_risk"] == {
        "shared_order_key_count": 2,
        "matched_sales_row_count": 2,
        "unmatched_sales_row_count": 1,
        "matched_logistics_row_count": 4,
        "unmatched_logistics_row_count": 1,
        "direct_join_row_count": 4,
        "max_order_head_raw_row_amplification": 3,
        "max_order_head_distinct_shipment_amplification": 2,
    }
    serialized = json.dumps(profile)
    assert "ORDER-SECRET" not in serialized
    assert "SHIPMENT-SECRET" not in serialized


def test_profile_counts_sales_rows_with_null_order_keys() -> None:
    profile = audit.build_profile(
        ((None, "2025-01-01"), ("ORDER-A", "2025-01-02")),
        (("SHIP-1", "ORDER-A", *((None,) * len(audit._DATE_FIELDS))),),
    )

    assert profile["sales"]["row_count"] == 2
    assert profile["sales"]["non_null_order_count"] == 1
    assert profile["join_risk"]["unmatched_sales_row_count"] == 1


def test_timestamp_profile_has_bounded_formats_and_invalid_count() -> None:
    profile = audit.timestamp_profile(("2025-01-01", "2025-01-02 03:04", "bad", None, " "))

    assert profile == {
        "valid_count": 2,
        "null_count": 2,
        "invalid_count": 1,
        "minimum": "2025-01-01 00:00:00",
        "maximum": "2025-01-02 03:04:00",
    }


def test_cli_has_no_mutation_or_freeform_query_mode() -> None:
    parser = audit.build_parser()
    assert parser.parse_args(["profile"]).mode == "profile"
    with pytest.raises(SystemExit):
        parser.parse_args(["apply"])
    with pytest.raises(SystemExit):
        parser.parse_args(["profile", "--sql", "select 1 from dual"])
    with pytest.raises(ValueError, match="unsupported audit mode"):
        audit.run_audit("apply")
