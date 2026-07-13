import pytest

from app.domain.db.executor import SqlExecutionError
from app.domain.db.sql_builder import SqlQuery
from app.infrastructure.db.oracle_executor import OracleConfig, OracleSqlExecutor


def test_oracle_executor_rejects_system_when_require_non_root():
    config = OracleConfig(
        host="127.0.0.1",
        port=1521,
        user="SYSTEM",
        password="",
        service_name="ORCLPDB1",
        require_non_root=True,
    )

    with pytest.raises(ValueError, match="SYS/SYSTEM"):
        OracleSqlExecutor(config, engine=_FakeEngine([]))


def test_oracle_executor_converts_positional_binds_to_named_binds():
    rows = [["RD0792504250068", "T700"]]
    engine = _FakeEngine(rows)
    executor = OracleSqlExecutor(
        OracleConfig(
            host="127.0.0.1",
            port=1521,
            user="readonly",
            password="secret",
            service_name="ORCLPDB1",
        ),
        engine=engine,
    )
    query = SqlQuery(
        sql="SELECT order_no, product_model FROM orders WHERE order_no=%s AND product_model=%s",
        params=("RD0792504250068", "T700"),
        columns=["order_no", "product_model"],
        query_type="order_info",
    )

    assert executor.execute(query) == rows
    assert engine.connection.calls == [
        (
            "SELECT order_no, product_model FROM orders WHERE order_no=:p0 AND product_model=:p1",
            {"p0": "RD0792504250068", "p1": "T700"},
        )
    ]


def test_oracle_executor_classifies_listener_permission_error():
    engine = _FailingEngine("(oracledb.exceptions.DatabaseError) ORA-12546: TNS:permission denied")
    executor = OracleSqlExecutor(
        OracleConfig(
            host="127.0.0.1",
            port=1521,
            user="readonly",
            password="secret",
            service_name="ORCLPDB1",
        ),
        engine=engine,
    )

    with pytest.raises(SqlExecutionError) as err:
        executor.execute(SqlQuery(sql="SELECT 1 FROM DUAL", params=()))

    assert getattr(err.value, "code", "") == "oracle_network_unreachable"
    assert "ORA-12546" in str(err.value)


class _FakeEngine:
    def __init__(self, rows):
        self.connection = _FakeConnection(rows)

    def connect(self):
        return self.connection


class _FailingEngine:
    def __init__(self, message: str):
        self._message = message

    def connect(self):
        raise RuntimeError(self._message)


class _FakeConnection:
    def __init__(self, rows):
        self._rows = rows
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return None

    def exec_driver_sql(self, sql, params=()):
        self.calls.append((sql, params))
        return _FakeResult(self._rows)


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows
