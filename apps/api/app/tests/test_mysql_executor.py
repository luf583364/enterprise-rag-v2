import pytest

from app.domain.db.sql_builder import SqlQuery
from app.infrastructure.db.mysql_executor import MySqlConfig, MySqlSqlExecutor


def test_mysql_executor_rejects_root_when_require_non_root():
    config = MySqlConfig(
        host="127.0.0.1",
        port=3306,
        user="root",
        password="",
        database="testdb",
        require_non_root=True,
    )

    with pytest.raises(ValueError, match="root"):
        MySqlSqlExecutor(config, engine=_FakeEngine([]))


def test_mysql_executor_executes_parameterized_query_without_interpolation():
    rows = [["RD0792504250068", "T700"]]
    engine = _FakeEngine(rows)
    executor = MySqlSqlExecutor(
        MySqlConfig(
            host="127.0.0.1",
            port=3306,
            user="readonly",
            password="secret",
            database="testdb",
        ),
        engine=engine,
    )
    query = SqlQuery(
        sql="SELECT * FROM testlink WHERE `订单号`=%s",
        params=("RD0792504250068",),
        columns=["订单号", "商品牌号"],
        query_type="order_info",
    )

    assert executor.execute(query) == rows
    assert engine.connection.calls == [(query.sql, query.params)]


class _FakeEngine:
    def __init__(self, rows):
        self.connection = _FakeConnection(rows)

    def connect(self):
        return self.connection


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
