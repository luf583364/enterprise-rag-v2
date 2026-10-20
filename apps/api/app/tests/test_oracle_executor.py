from __future__ import annotations

from types import SimpleNamespace
from datetime import UTC, date, datetime

import pytest

from app.domain.db.executor import (
    RoutingSqlExecutor,
    SqlCancellationToken,
    SqlExecutionError,
)
from app.domain.db.catalog import (
    P0_SALES_MONTHLY_QUERY_ID,
    QueryCatalog,
    QueryCatalogItem,
    build_p0_sales_analytics_catalog,
)
from app.domain.db.sql_builder import (
    DEFAULT_LOOKUP_QUERY_BYTE_BUDGET,
    DEFAULT_LOOKUP_QUERY_TIMEOUT_MS,
    SqlQuery,
    compile_analytics_query,
)
from app.infrastructure.db.oracle_executor import (
    OracleCancellationToken,
    OracleConfig,
    OracleSqlExecutor,
    _to_oracle_binds,
)


class _DriverConnection:
    def __init__(self) -> None:
        self.call_timeout = 0
        self.cancel_count = 0

    def cancel(self) -> None:
        self.cancel_count += 1


def test_oracle_bind_conversion_ignores_colons_inside_format_literals() -> None:
    sql, params = _to_oracle_binds(
        "SELECT TO_TIMESTAMP(%s, 'YYYY-MM-DD\"T\"HH24:MI:SS.FF6') FROM dual",
        ("2025-12-01T00:00:00.000000+08:00",),
    )

    assert "TO_TIMESTAMP(:p0, 'YYYY-MM-DD\"T\"HH24:MI:SS.FF6')" in sql
    assert params == {"p0": "2025-12-01T00:00:00.000000+08:00"}
    with pytest.raises(SqlExecutionError, match="named binds"):
        _to_oracle_binds("SELECT :caller_bind FROM dual", ())


def test_oracle_bind_conversion_only_replaces_unquoted_positional_tokens() -> None:
    sql = (
        "SELECT '%sales%' AS pattern, 'it''s :literal and %safe' AS text, "
        '"quoted:%s" AS quoted_identifier, %s AS bound_value FROM dual'
    )

    converted, params = _to_oracle_binds(sql, ("value",))

    assert converted == sql.replace("%s AS bound_value", ":p0 AS bound_value")
    assert params == {"p0": "value"}


class _Result:
    def __init__(self, rows=(), *, columns=("ORDERID",), on_fetch=None) -> None:
        self._rows = list(rows)
        self._offset = 0
        self.fetch_sizes: list[int] = []
        self.cursor = SimpleNamespace(description=tuple((item,) for item in columns))
        self._on_fetch = on_fetch

    def fetchmany(self, size: int):
        self.fetch_sizes.append(size)
        if self._on_fetch is not None:
            callback, self._on_fetch = self._on_fetch, None
            callback()
        rows = self._rows[self._offset : self._offset + size]
        self._offset += len(rows)
        return rows

    def fetchone(self):
        return self._rows[0] if self._rows else None


class _Connection:
    def __init__(self, result: _Result | None = None, *, error: Exception | None = None) -> None:
        self.driver = _DriverConnection()
        self.connection = SimpleNamespace(driver_connection=self.driver)
        self.result = result or _Result()
        self.error = error
        self.calls: list[tuple[str, object | None]] = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def exec_driver_sql(self, sql: str, params=None):
        self.calls.append((sql, params))
        if self.error is not None and sql != "SET TRANSACTION READ ONLY":
            raise self.error
        if sql == "SET TRANSACTION READ ONLY":
            return _Result(columns=())
        return self.result


class _Engine:
    def __init__(self, connection: _Connection) -> None:
        self.connection = connection

    def connect(self):
        return self.connection


def _catalog(
    *,
    sql: str = "SELECT ORDERID FROM OR_ORDER WHERE ORDERID=:order_id",
) -> QueryCatalog:
    return QueryCatalog(
        [
            QueryCatalogItem(
                id="order-by-id",
                query_type="order_info",
                db_slot="sales_db",
                description="governed order lookup",
                required_slots=("order_id",),
                optional_slots=(),
                roles=("system",),
                max_rows=2,
                sql=sql,
                result_fields=("ORDERID",),
                sensitive_fields=(),
                row_filters={},
                role_fields={"system": ("ORDERID",)},
                enum_labels={},
                presentation_title="",
                field_labels={},
                field_formats={},
            )
        ]
    )


def _executor(
    connection: _Connection,
    *,
    timeout: int = 7,
    catalog: QueryCatalog | None = None,
) -> OracleSqlExecutor:
    return OracleSqlExecutor(
        OracleConfig(user="readonly", dsn="test", query_timeout=timeout),
        catalog=catalog or _catalog(),
        engine=_Engine(connection),
    )


def _query(sql: str = "SELECT ORDERID FROM OR_ORDER WHERE ORDERID=%s", **updates):
    values = {
        "sql": sql,
        "params": ("order-1",),
        "columns": ["ORDERID"],
        "allowed_fields": ["ORDERID"],
        "query_type": "order_info",
        "query_id": "order-by-id",
        "db_slot": "sales_db",
        "result_limit": 2,
    }
    values.update(updates)
    return SqlQuery(**values)


def test_execute_sets_read_only_timeout_and_named_binds_before_streaming() -> None:
    connection = _Connection(_Result((("order-1",), ("order-2",))))
    rows = _executor(connection).execute(_query())

    assert rows == [["order-1"], ["order-2"]]
    assert connection.calls == [
        ("SET TRANSACTION READ ONLY", None),
        ("SELECT ORDERID FROM OR_ORDER WHERE ORDERID=:p0", {"p0": "order-1"}),
    ]
    assert connection.driver.call_timeout == DEFAULT_LOOKUP_QUERY_TIMEOUT_MS
    assert connection.result.fetch_sizes == [3, 1]


@pytest.mark.parametrize(
    "sql",
    (
        "UPDATE OR_ORDER SET TOTALAMOUNT=%s",
        "SELECT ORDERID FROM OR_ORDER -- hidden",
        "SELECT ORDERID FROM OR_ORDER /* hidden */",
        "SELECT ORDERID FROM OR_ORDER; DELETE FROM OR_ORDER",
        "SELECT ORDERID INTO leaked FROM OR_ORDER",
        "SELECT ORDERID FROM OR_ORDER FOR UPDATE",
        "SELECT PHONE FROM EVIL.USERS WHERE ID=%s",
    ),
)
def test_executor_rejects_non_select_comments_and_multiple_statements(sql: str) -> None:
    connection = _Connection()
    with pytest.raises(SqlExecutionError) as caught:
        _executor(connection).execute(_query(sql))
    assert caught.value.code == "oracle_catalog_rejected"
    assert connection.calls == []


def test_bind_count_must_match_and_values_never_interpolate() -> None:
    connection = _Connection()
    with pytest.raises(SqlExecutionError) as caught:
        _executor(connection).execute(_query(params=()))
    assert caught.value.code == "oracle_catalog_rejected"
    assert connection.calls == []

    with pytest.raises(SqlExecutionError) as named:
        _executor(connection).execute(
            _query("SELECT ORDERID FROM OR_ORDER WHERE ORDERID=:order_id", params=())
        )
    assert named.value.code == "oracle_catalog_rejected"


def test_row_cap_uses_fetchmany_and_rejects_instead_of_truncating() -> None:
    result = _Result(((1,), (2,), (3,), (4,)))
    connection = _Connection(result)
    with pytest.raises(SqlExecutionError) as caught:
        _executor(connection).execute(_query())
    assert caught.value.code == "oracle_row_limit_exceeded"
    assert result.fetch_sizes == [3]
    assert not hasattr(result, "fetchall")


def test_byte_cap_fails_closed_without_returning_a_truncated_result() -> None:
    oversized = "x" * (DEFAULT_LOOKUP_QUERY_BYTE_BUDGET + 1)
    result = _Result(((oversized,),))
    with pytest.raises(SqlExecutionError) as caught:
        _executor(_Connection(result)).execute(_query())
    assert caught.value.code == "oracle_byte_budget_exceeded"
    assert result.fetch_sizes == [3]


def test_cancellation_token_calls_driver_cancel_and_fails_closed() -> None:
    token = OracleCancellationToken()
    result = _Result(((1,),), on_fetch=token.cancel)
    connection = _Connection(result)
    with pytest.raises(SqlExecutionError) as caught:
        _executor(connection).execute(_query(), cancellation_token=token)
    assert caught.value.code == "oracle_cancelled"
    assert connection.driver.cancel_count >= 1


def test_routing_forwards_token_to_selected_slot_without_changing_query() -> None:
    class _CaptureExecutor:
        def __init__(self, rows: list[list]) -> None:
            self.rows = rows
            self.calls: list[tuple[SqlQuery, SqlCancellationToken | None]] = []

        def execute(
            self,
            query: SqlQuery,
            *,
            cancellation_token: SqlCancellationToken | None = None,
        ) -> list[list]:
            self.calls.append((query, cancellation_token))
            return self.rows

    sales = _CaptureExecutor([["sales"]])
    express = _CaptureExecutor([["express"]])
    router = RoutingSqlExecutor({"sales_db": sales, "express_db": express})
    query = _query()
    token = OracleCancellationToken()
    token.db_slot = "express_db"

    assert isinstance(token, SqlCancellationToken)
    assert router.execute(query, cancellation_token=token) == [["sales"]]
    assert sales.calls == [(query, token)]
    assert express.calls == []
    assert query.db_slot == "sales_db"


def test_routing_preserves_legacy_one_argument_executor_calls() -> None:
    class _LegacyExecutor:
        def __init__(self) -> None:
            self.queries: list[SqlQuery] = []

        def execute(self, query: SqlQuery) -> list[list]:
            self.queries.append(query)
            return [["legacy"]]

    executor = _LegacyExecutor()
    router = RoutingSqlExecutor({"sales_db": executor})
    query = _query()

    assert router.execute(query) == [["legacy"]]
    assert executor.queries == [query]


def test_routed_pre_cancelled_oracle_query_is_normalized_before_connection() -> None:
    token = OracleCancellationToken()
    token.cancel()
    connection = _Connection()
    router = RoutingSqlExecutor({"sales_db": _executor(connection)})

    with pytest.raises(SqlExecutionError) as caught:
        router.execute(_query(), cancellation_token=token)

    assert caught.value.code == "oracle_cancelled"
    assert str(caught.value) == "Oracle query was cancelled"
    assert connection.calls == []


def test_completed_query_unregisters_cancel_callback_before_pool_reuse() -> None:
    token = OracleCancellationToken()
    connection = _Connection(_Result(((1,),)))
    assert _executor(connection).execute(_query(), cancellation_token=token) == [[1]]
    token.cancel()
    assert connection.driver.cancel_count == 0


def test_cancel_request_does_not_leak_driver_callback_failure() -> None:
    token = OracleCancellationToken()

    def failed_driver_cancel() -> None:
        raise RuntimeError("provider details must not escape")

    token.register_cancel_callback(failed_driver_cancel)
    token.cancel()

    assert token.is_cancelled is True

    already_cancelled = OracleCancellationToken()
    already_cancelled.cancel()
    already_cancelled.register_cancel_callback(failed_driver_cancel)


def test_timeout_and_driver_errors_are_normalized_without_raw_details() -> None:
    timeout = _Connection(error=RuntimeError("DPY-4024 secret-password SELECT hidden"))
    with pytest.raises(SqlExecutionError) as caught:
        _executor(timeout).execute(_query())
    assert caught.value.code == "oracle_statement_timeout"
    assert caught.value.message == "Oracle statement timed out"
    assert "secret-password" not in str(caught.value)

    generic = _Connection(error=RuntimeError("password=leaked"))
    with pytest.raises(SqlExecutionError) as caught_generic:
        _executor(generic).execute(_query())
    assert caught_generic.value.code == "oracle_execution_failed"
    assert "leaked" not in str(caught_generic.value)


def test_result_fields_must_exactly_match_declared_allowlist() -> None:
    connection = _Connection(_Result(((1,),), columns=("PHONE",)))
    with pytest.raises(SqlExecutionError) as caught:
        _executor(connection).execute(_query())
    assert caught.value.code == "oracle_field_not_allowed"

    with pytest.raises(SqlExecutionError) as missing:
        _executor(_Connection()).execute(
            _query(columns=[], allowed_fields=[], query_id="governed-order-lookup")
        )
    assert missing.value.code == "oracle_catalog_rejected"

    with pytest.raises(SqlExecutionError) as anonymous:
        _executor(_Connection()).execute(_query(query_id="", columns=[]))
    assert anonymous.value.code == "oracle_catalog_rejected"

    with pytest.raises(SqlExecutionError) as widened:
        _executor(_Connection()).execute(_query(allowed_fields=["PHONE"]))
    assert widened.value.code == "oracle_catalog_rejected"

    with pytest.raises(SqlExecutionError) as removed:
        _executor(_Connection()).execute(_query(allowed_fields=[]))
    assert removed.value.code == "oracle_catalog_rejected"


def test_health_check_uses_short_timeout_and_returns_safe_boolean() -> None:
    healthy = _Connection(_Result(((1,),), columns=("1",)))
    executor = _executor(healthy)
    assert executor.health_check() is True
    assert healthy.driver.call_timeout == 5000
    assert healthy.calls == [("SELECT 1 FROM DUAL", None)]

    unhealthy = _Connection(error=RuntimeError("ORA-12541 password=hidden"))
    assert _executor(unhealthy).health_check() is False


def test_catalog_owned_query_budget_cannot_be_tampered_or_exceed_slot_timeout() -> None:
    for update in (
        {"timeout_ms": DEFAULT_LOOKUP_QUERY_TIMEOUT_MS + 1},
        {"byte_budget": DEFAULT_LOOKUP_QUERY_BYTE_BUDGET + 1},
    ):
        with pytest.raises(SqlExecutionError) as caught:
            _executor(_Connection()).execute(_query(**update))
        assert caught.value.code == "oracle_catalog_rejected"

    with pytest.raises(SqlExecutionError) as slot_limit:
        _executor(_Connection(), timeout=4).execute(_query())
    assert slot_limit.value.code == "oracle_query_budget_exceeded"


def test_controlled_cte_is_allowed_when_its_exact_catalog_shape_matches() -> None:
    template = (
        "WITH selected AS (SELECT ORDERID FROM OR_ORDER WHERE ORDERID=:order_id) "
        "SELECT ORDERID FROM selected"
    )
    query = _query(
        "WITH selected AS (SELECT ORDERID FROM OR_ORDER WHERE ORDERID=%s) "
        "SELECT ORDERID FROM selected"
    )
    connection = _Connection(_Result((("order-1",),)))
    assert _executor(connection, catalog=_catalog(sql=template)).execute(query) == [["order-1"]]


def test_explicit_cancel_normalizes_driver_interruption_as_cancelled() -> None:
    token = OracleCancellationToken()

    def cancel_then_interrupt() -> None:
        token.cancel()
        raise RuntimeError("ORA-01013 user requested cancel; secret SQL")

    connection = _Connection(_Result(((1,),), on_fetch=cancel_then_interrupt))
    with pytest.raises(SqlExecutionError) as caught:
        _executor(connection).execute(_query(), cancellation_token=token)
    assert caught.value.code == "oracle_cancelled"
    assert str(caught.value) == "Oracle query was cancelled"


def test_connect_timeout_is_passed_to_python_oracledb(monkeypatch) -> None:
    captured = {}

    def fake_create_engine(*_args, **kwargs):
        captured.update(kwargs)
        return _Engine(_Connection())

    monkeypatch.setattr("app.infrastructure.db.oracle_executor.create_engine", fake_create_engine)
    executor = OracleSqlExecutor(
        OracleConfig(user="readonly", dsn="test", connect_timeout=9),
        catalog=_catalog(),
    )
    assert captured == {}
    executor.health_check()
    assert captured["connect_args"]["tcp_connect_timeout"] == 9


def test_native_client_failure_is_lazy_safe_and_retryable(monkeypatch) -> None:
    from app.infrastructure.db import oracle_executor as module

    attempts = []

    def fail_init(_path):
        attempts.append(_path)
        raise RuntimeError("DPI-1072 password=private-driver-detail")

    monkeypatch.setattr(module, "_init_oracle_client", fail_init)
    executor = OracleSqlExecutor(
        OracleConfig(user="readonly", dsn="test", oracle_client_lib_dir="unavailable"),
        catalog=_catalog(),
    )
    assert attempts == []
    with pytest.raises(SqlExecutionError) as rejected:
        executor.execute(_query("DELETE FROM OR_ORDER"))
    assert rejected.value.code == "oracle_catalog_rejected"
    assert attempts == []
    with pytest.raises(SqlExecutionError) as failed:
        executor.execute(_query())
    assert failed.value.code == "oracle_execution_failed"
    assert "private-driver-detail" not in str(failed.value)
    assert executor.health_check() is False
    with pytest.raises(SqlExecutionError):
        with executor.readonly_metadata_connection():
            pytest.fail("Unavailable Oracle must never yield a metadata connection")
    assert len(attempts) == 3  # One attempt per call, no hidden retry loop.

    monkeypatch.setattr(module, "_init_oracle_client", lambda _path: None)
    connection = _Connection(_Result((("order-1",),)))
    monkeypatch.setattr(module, "create_engine", lambda *_args, **_kwargs: _Engine(connection))
    assert executor.execute(_query()) == [["order-1"]]
    assert connection.calls[0] == ("SET TRANSACTION READ ONLY", None)


def test_concurrent_slots_initialize_one_native_client_and_one_engine_per_slot(monkeypatch) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    import time
    import oracledb
    from app.infrastructure.db import oracle_executor as module

    starts = Barrier(8)
    native_calls = []
    engines = []

    def init(**kwargs):
        native_calls.append(kwargs)
        time.sleep(0.02)  # Let concurrent callers reach the initialization boundary.

    def engine(*_args, **_kwargs):
        result = _Engine(_Connection(_Result(((1,),))))
        engines.append(result)
        return result

    monkeypatch.setattr(module, "_ORACLE_CLIENT_INITIALIZED", False)
    monkeypatch.setattr(oracledb, "init_oracle_client", init)
    monkeypatch.setattr(module, "create_engine", engine)
    slots = [
        OracleSqlExecutor(
            OracleConfig(user="readonly", dsn="test", oracle_client_lib_dir="client"),
            catalog=_catalog(),
        )
        for _ in range(2)
    ]

    def probe(index):
        starts.wait(timeout=5)
        return slots[index % 2].health_check()

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert all(pool.map(probe, range(8)))
    assert len(native_calls) == 1
    assert len(engines) == 2


def test_p0_catalog_compile_and_oracle_execution_close_dates_shape_and_fields() -> None:
    from app.tests.test_governed_sales_analytics_catalog_p0 import _grant, _profile

    profile = _profile()
    catalog = build_p0_sales_analytics_catalog(profile=profile, grant=_grant(profile))
    query = compile_analytics_query(
        catalog,
        P0_SALES_MONTHLY_QUERY_ID,
        {
            "period_end_exclusive": date(2022, 7, 1),
            "period_start": date(2022, 6, 1),
        },
    )
    assert query.params == ("2022-06-01", "2022-07-01")
    assert query.db_slot == "sales_db"
    assert query.timeout_ms == catalog.resolve_analytics(query.query_id).budget.timeout_ms
    assert query.byte_budget == catalog.resolve_analytics(query.query_id).budget.byte_budget
    assert query.sql.count("TO_DATE(%s, 'YYYY-MM-DD')") == 2
    item = catalog.resolve_analytics(query.query_id)
    assert item.dimension_ids == ("sales_month",)
    assert tuple(query.columns) == catalog.execution_result_aliases(query.query_id)
    assert tuple(query.allowed_fields) == tuple(query.columns)
    assert tuple(query.columns) != item.result_fields
    assert all(len(value.encode("ascii")) <= 30 for value in query.columns)
    assert "locked_sales_actual_payable_total" not in query.sql

    columns = tuple(field.upper() for field in query.columns)
    connection = _Connection(_Result((("2022-06", 2, 100, 90, 1, 50, 45),), columns=columns))
    oracle = _executor(connection, catalog=catalog, timeout=20)
    rows = RoutingSqlExecutor({"sales_db": oracle}).execute(query)
    assert rows == [["2022-06", 2, 100, 90, 1, 50, 45]]
    assert connection.driver.call_timeout == query.timeout_ms
    executed_sql, executed_params = connection.calls[1]
    assert "DISSUSER.OR_ORDER" in executed_sql
    assert "TO_DATE(:p0, 'YYYY-MM-DD')" in executed_sql
    assert "TO_DATE(:p1, 'YYYY-MM-DD')" in executed_sql
    assert "WHERE ROWNUM <= 120" in executed_sql
    assert "FETCH FIRST" not in executed_sql
    assert executed_params == {"p0": "2022-06-01", "p1": "2022-07-01"}


def test_p0_compile_and_executor_reject_extra_missing_forged_or_unsafe_inputs() -> None:
    from app.tests.test_governed_sales_analytics_catalog_p0 import _grant, _profile

    profile = _profile()
    catalog = build_p0_sales_analytics_catalog(profile=profile, grant=_grant(profile))
    values = {"period_start": date(2022, 6, 1), "period_end_exclusive": date(2022, 7, 1)}
    with pytest.raises(ValueError, match="exactly match"):
        compile_analytics_query(
            catalog, P0_SALES_MONTHLY_QUERY_ID, {"period_start": values["period_start"]}
        )
    with pytest.raises(ValueError, match="exactly match"):
        compile_analytics_query(catalog, P0_SALES_MONTHLY_QUERY_ID, {**values, "table": "EVIL"})
    with pytest.raises(ValueError, match="requires a date"):
        compile_analytics_query(
            catalog, P0_SALES_MONTHLY_QUERY_ID, {**values, "period_start": "2022-06-01"}
        )

    query = compile_analytics_query(catalog, P0_SALES_MONTHLY_QUERY_ID, values)
    for forged in (
        query.model_copy(update={"sql": query.sql.replace("DISSUSER.OR_ORDER", "EVIL.SECRET")}),
        query.model_copy(update={"columns": [*query.columns, "PHONE"]}),
        query.model_copy(update={"columns": list(reversed(query.columns))}),
        query.model_copy(update={"sql": query.sql.replace("%s", ":period_start", 1)}),
        query.model_copy(update={"params": ("2022-99-99", "2022-07-01")}),
        query.model_copy(update={"query_id": "analytics.unregistered.v1"}),
        query.model_copy(update={"timeout_ms": query.timeout_ms + 1}),
        query.model_copy(update={"byte_budget": query.byte_budget + 1}),
    ):
        with pytest.raises(SqlExecutionError) as caught:
            _executor(_Connection(), catalog=catalog).execute(forged)
        assert caught.value.code == "oracle_catalog_rejected"

    for actual_columns in (
        tuple(reversed(query.columns)),
        tuple(query.columns[:-1]),
        (*query.columns[:-1], "UNKNOWN_ALIAS"),
        (*query.columns[:-1], query.columns[0]),
    ):
        result = _Result((tuple(range(len(actual_columns))),), columns=actual_columns)
        with pytest.raises(SqlExecutionError) as caught:
            _executor(_Connection(result), catalog=catalog, timeout=20).execute(query)
        assert caught.value.code == "oracle_field_not_allowed"


@pytest.mark.parametrize(
    "query_id",
    [
        "sales_order_count_by_month",
        "sales_amount_total_by_month",
        "sales_actual_payable_by_month",
        "shipment_count_by_outbound_month",
        "delivery_quantity_total_by_outbound_month",
    ],
)
@pytest.mark.parametrize("precise", [False, True], ids=["date", "aware-datetime"])
def test_fixed_lf_oracle_fallback_accepts_only_compiled_time_shapes(query_id, precise) -> None:
    from app.tests.test_lf_acceptance_query_catalog import _catalog as lf_catalog

    start, end = date(2025, 6, 1), date(2025, 7, 1)
    if precise:
        start, end = datetime(2025, 6, 1, tzinfo=UTC), datetime(2025, 7, 1, tzinfo=UTC)
    query = compile_analytics_query(
        lf_catalog(), query_id, {"period_start": start, "period_end_exclusive": end}
    )
    connection = _Connection(_Result((("2025-06", 3),), columns=tuple(query.columns)))
    executor = _executor(connection, catalog=QueryCatalog([]), timeout=20)

    assert RoutingSqlExecutor({query.db_slot: executor}).execute(query) == [["2025-06", 3]]
    assert connection.calls[0] == ("SET TRANSACTION READ ONLY", None)
    assert connection.calls[1][1] == {"p0": query.params[0], "p1": query.params[1]}
    assert connection.driver.call_timeout == query.timeout_ms


def test_fixed_lf_oracle_fallback_rejects_tampered_precise_query_before_connection() -> None:
    from app.tests.test_lf_acceptance_query_catalog import _catalog as lf_catalog

    query = compile_analytics_query(
        lf_catalog(),
        "sales_amount_total_by_month",
        {
            "period_start": datetime(2025, 6, 1, tzinfo=UTC),
            "period_end_exclusive": datetime(2025, 7, 1, tzinfo=UTC),
        },
    )
    for changes in (
        {"query_id": "unregistered"},
        {"db_slot": "other"},
        {"sql": query.sql + " UNION SELECT 1, 2 FROM dual"},
        {"params": ("2025-06-01T00:00:00.000000", query.params[1])},
        {"params": ("2025-06-01", query.params[1])},
        {"params": (query.params[0],)},
        {"columns": ["PHONE"]},
        {"allowed_fields": ["PHONE"]},
        {"result_limit": 121},
        {"timeout_ms": 15001},
        {"byte_budget": 1048577},
        {"sensitive_fields": ["PHONE"]},
        {"query_type": "order_info"},
    ):
        connection = _Connection()
        with pytest.raises(SqlExecutionError) as caught:
            _executor(connection, catalog=QueryCatalog([]), timeout=20).execute(
                query.model_copy(update=changes)
            )
        assert caught.value.code == "oracle_catalog_rejected"
        assert connection.calls == []
