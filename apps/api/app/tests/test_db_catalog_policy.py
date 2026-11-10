import pytest

from app.application.data_services.db_service import DbService
from app.core.app_config import (
    AppConfig,
    DatabaseSlotConfig,
    GovernedQueryConfig,
    QueryCatalogItemConfig,
)
from app.domain.db.catalog import build_query_catalog
from app.domain.db.executor import InMemorySqlExecutor
from app.domain.db.result_policy import apply_result_policy
from app.domain.db.sql_builder import SqlQuery
from app.domain.db.models import DbResultDTO
from app.tests.audit_fakes import RecordingAuditSink


def test_catalog_rejects_select_star():
    config = _config_with_catalog(
        QueryCatalogItemConfig(
            id="unsafe",
            query_type="order_info",
            db_slot="business_db_1",
            required_slots=["order_no"],
            roles=["system"],
            sql="SELECT * FROM orders WHERE order_no = :order_no",
            result_fields=["order_no"],
        )
    )

    with pytest.raises(ValueError, match=r"SELECT \*"):
        build_query_catalog(config)


def test_db_service_denies_role_before_executor_runs():
    service = DbService(
        _ExplodingExecutor(),
        catalog=build_query_catalog(_config_with_catalog(_order_catalog_item(roles=["admin"]))),
        default_role="sales",
        observability_sink=RecordingAuditSink(),
    )

    result = service.query("订单 RD0792504250068 详情")

    assert result.rows == []
    assert result.warnings == ["access_denied"]


def test_result_policy_limits_rows_and_masks_sensitive_fields():
    query = SqlQuery(
        sql="SELECT order_no, customer_phone FROM orders WHERE order_no=%s",
        params=("RD0792504250068",),
        columns=["order_no", "customer_phone"],
        query_type="order_info",
        query_id="order_detail",
        db_slot="business_db_1",
        result_limit=1,
        sensitive_fields=["customer_phone"],
    )
    result = DbResultDTO(
        columns=["order_no", "customer_phone"],
        rows=[["RD0792504250068", "13900000000"], ["RD0792504250069", "13900000001"]],
    )

    protected = apply_result_policy(result, query)

    assert protected.rows == [["RD0792504250068", "***"]]
    assert "result_truncated" in protected.warnings
    assert protected.query_meta["db_slot"] == "business_db_1"


def test_db_service_uses_configured_catalog_query():
    service = DbService(
        InMemorySqlExecutor({("sales_order", "RD0792504250068"): [["RD0792504250068"]]}),
        catalog=build_query_catalog(_config_with_catalog(_order_catalog_item())),
        observability_sink=RecordingAuditSink(),
    )

    result = service.query("订单 RD0792504250068 详情")

    assert result.rows == [["RD0792504250068"]]
    assert result.columns == ["ORDERNUM"]
    assert result.query_meta["query_id"] == "order_detail"
    assert result.query_meta["db_slot"] == "sales_db"


def test_oracle_catalog_rejects_limit():
    config = AppConfig(
        databases={
            "sales_db": DatabaseSlotConfig(
                driver="oracle+oracledb",
                host="127.0.0.1",
                service_name="ORCLPDB1",
                user="readonly",
            )
        },
        governed_query=GovernedQueryConfig(
            catalog=[
                QueryCatalogItemConfig(
                    id="bad_oracle_limit",
                    query_type="sales_order",
                    db_slot="sales_db",
                    required_slots=["order_no"],
                    roles=["system"],
                    sql="SELECT ORDERNUM FROM DISSUSER.OR_ORDER WHERE ORDERNUM = :order_no LIMIT 1",
                    result_fields=["ORDERNUM"],
                )
            ]
        ),
    )

    with pytest.raises(ValueError, match="LIMIT"):
        build_query_catalog(config)


def test_catalog_allows_outer_select_star_rownum_wrapper():
    config = _config_with_catalog(
        QueryCatalogItemConfig(
            id="express_by_sales_order",
            query_type="express_by_order",
            db_slot="express_db",
            required_slots=["order_no"],
            roles=["system"],
            sql=(
                "SELECT * FROM (SELECT EXPRESSNUM, ORDERNUMS "
                "FROM EXPUSER.EP_EXPRESSORDER WHERE ORDERNUMS = :order_no) "
                "WHERE ROWNUM <= 20"
            ),
            result_fields=["EXPRESSNUM", "ORDERNUMS"],
        )
    )

    assert build_query_catalog(config).all()[0].id == "express_by_sales_order"


def _config_with_catalog(*items: QueryCatalogItemConfig) -> AppConfig:
    return AppConfig(governed_query=GovernedQueryConfig(catalog=list(items)))


def _order_catalog_item(roles: list[str] | None = None) -> QueryCatalogItemConfig:
    return QueryCatalogItemConfig(
        id="order_detail",
        query_type="sales_order",
        db_slot="sales_db",
        required_slots=["order_no"],
        roles=roles or ["system"],
        max_rows=1,
        sql="SELECT ORDERNUM FROM DISSUSER.OR_ORDER WHERE ORDERNUM = :order_no AND ROWNUM <= 1",
        result_fields=["ORDERNUM"],
    )


class _ExplodingExecutor:
    def execute(self, _query):
        raise AssertionError("policy failure must not execute SQL")
