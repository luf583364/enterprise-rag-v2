"""Exercise the registered detail statements with synthetic LF tables only."""

from datetime import date
import sqlite3

import pytest

from app.tests._configuration_surface_fixtures import configuration_surface_path
from app.domain.db.lf_order_detail import (
    GRADE_DETAIL,
    PAGE_SIZE,
    customer_orders_query,
    detail_catalog,
    enabled_detail_rules,
    order_grade_query,
    order_shipments_query,
    read_detail_page,
)
from app.domain.db.sql_builder import require_catalog_compiled_query


def test_detail_flags_default_off_and_require_existing_controls(monkeypatch):
    from pathlib import Path
    import yaml
    from pydantic import ValidationError
    from app.core.config import FeatureFlags
    from app.tests._configuration_surface_fixtures import local_application_config

    root = Path(__file__).resolve().parents[4]
    for name in (
        "lf_order_shipment_detail_v1",
        "lf_order_grade_detail_v1",
        "attachment_shipment_continuation_v1",
        "product_linkage_v1",
    ):
        env = "FF_V2_" + name.upper()
        monkeypatch.delenv(env, raising=False)
        assert not getattr(FeatureFlags(_env_file=None), name)
        with pytest.raises(ValidationError):
            FeatureFlags(_env_file=None, **{name: True})
        for path in (
            "apps/api/config/application.example.yaml",
            "apps/api/config/application.local.yaml",
        ):
            lines = configuration_surface_path(root, path).read_text(encoding="utf-8").splitlines()
            assert name in yaml.safe_load("\n".join(lines))["feature_flags"]
            index = next(i for i, line in enumerate(lines) if line.strip().startswith(name + ":"))
            assert lines[index - 1].lstrip().startswith("#") and "依赖" in lines[index - 1]
        lines = (root / ".env.example").read_text(encoding="utf-8").splitlines()
        index = next(i for i, line in enumerate(lines) if line.startswith(env + "="))
        assert lines[index].endswith("=false") and lines[index - 1].startswith("#")
    values = local_application_config(root)["feature_flags"]
    values.update(
        lf_order_shipment_detail_v1=True,
        lf_order_grade_detail_v1=True,
        attachment_shipment_continuation_v1=True,
        product_linkage_v1=True,
    )
    flags = FeatureFlags(_env_file=None, **values)
    assert flags.attachment_shipment_continuation_v1
    assert GRADE_DETAIL in enabled_detail_rules(flags)
    assert GRADE_DETAIL not in enabled_detail_rules(
        flags.model_copy(update={"lf_order_grade_detail_v1": False})
    )
    from app.domain.db.lf_order_detail import PRODUCT_TREND

    assert PRODUCT_TREND in enabled_detail_rules(flags)
    assert PRODUCT_TREND not in enabled_detail_rules(
        flags.model_copy(update={"product_linkage_v1": False})
    )


@pytest.fixture
def facts():
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.executescript("""
        ATTACH ':memory:' AS DISSUSER;
        ATTACH ':memory:' AS EXPUSER;
        CREATE TABLE DISSUSER.LF_CESHI(ORDER_NUM, ORDER_DATE, ORDER_TYPE, STATE_NAME,
                                       BUY_COMPANY_NAME, TOTAL_AMOUNT, REAL_TOTAL_PRICE);
        CREATE TABLE EXPUSER.LF_CESHI(EXPRESS_NUM, ORDER_NUM, TRANSPORT_TONNE, LEAVE_OUT_DATE,
                                      EXP_COMPANY, EXP_FREIGHT, STATE_NAME);
        INSERT INTO DISSUSER.LF_CESHI VALUES
            ('A','2025-06-01','合同','登记','测试买方',100,90),
            ('B','2025-06-30','合同','已完结','测试买方',100,90),
            ('C','2025-06-11','合同','登记','另一买方',700,700),
            ('D','2025-07-01','合同','登记','测试买方',300,300);
        INSERT INTO EXPUSER.LF_CESHI VALUES
            ('WB01','A',1,NULL,NULL,NULL,'未出库'),
            ('WB02','A',1,'2025-06-28',NULL,NULL,'已送达'),
            ('WB02','A',1,'2025-06-28',NULL,NULL,'已送达'),
            ('WB03','C',1,NULL,NULL,NULL,'登记');
    """)
    db.create_function("TO_DATE", 2, lambda value, fmt: value)
    db.create_function("TO_CHAR", 2, lambda value, fmt: value)
    yield db
    db.close()


def read(db, query):
    catalog = detail_catalog()
    require_catalog_compiled_query(query, catalog)
    # SQLite uses LIMIT for the same ordered page. Everything else is the compiled catalog SQL.
    sql = query.sql.replace("%s", "?").replace(
        f") WHERE ROWNUM<={PAGE_SIZE + 1}", f") LIMIT {PAGE_SIZE + 1}"
    )
    return read_detail_page(db.execute(sql, query.params).fetchall(), width=len(query.columns))


def orders(buyer="测试买方", **kwargs):
    return customer_orders_query(
        detail_catalog(), buyer, date(2025, 6, 1), date(2025, 7, 1), **kwargs
    )


def test_detail_preserves_registered_states_and_uses_only_selected_order_keys(facts):
    sales = read(facts, orders())
    assert sales.rows == (("A", "2025-06-01", "登记"), ("B", "2025-06-30", "已完结"))
    ids = tuple(row[0] for row in sales.rows)
    shipments = read(facts, order_shipments_query(detail_catalog(), ids))
    assert shipments.rows == (("WB01", "A", "未出库"), ("WB02", "A", "已送达"))
    assert read(facts, order_shipments_query(detail_catalog(), ("B",))).rows == ()
    assert read(facts, orders("测试买方' OR 1=1 --")).rows == ()
    with pytest.raises(ValueError, match="ORDER_SET_INVALID"):
        order_shipments_query(detail_catalog(), ())


def test_keyset_paging_does_not_treat_a_full_page_as_all_orders(facts):
    facts.executemany(
        "INSERT INTO DISSUSER.LF_CESHI VALUES (?,'2025-06-07','合同','登记','多单',1,1)",
        [(f"test-{n:03}",) for n in range(PAGE_SIZE + 1)],
    )
    first = read(facts, orders("多单"))
    assert len(first.rows) == PAGE_SIZE and first.next_key == first.rows[-1][0]
    second = read(facts, orders("多单", after=first.next_key))
    assert second.next_key is None and second.rows[0][0] == f"test-{PAGE_SIZE:03}"


def test_conflicting_keys_do_not_become_empty_results(facts):
    facts.execute("INSERT INTO EXPUSER.LF_CESHI VALUES ('WB01','C',1,NULL,NULL,NULL,'未出库')")
    with pytest.raises(ValueError, match="QUALITY_UNVERIFIED"):
        read(facts, order_shipments_query(detail_catalog(), ("A",)))
    facts.execute(
        "INSERT INTO DISSUSER.LF_CESHI VALUES ('A','2025-07-01','合同','登记','另一买方',100,90)"
    )
    with pytest.raises(ValueError, match="QUALITY_UNVERIFIED"):
        read(facts, orders())


def test_order_grade_uses_exact_sales_order_and_preserves_empty_null_and_conflict(facts):
    facts.execute("ALTER TABLE DISSUSER.LF_CESHI ADD COLUMN PRODUCT_NAME")
    facts.execute("UPDATE DISSUSER.LF_CESHI SET PRODUCT_NAME=' GRADE-A ' WHERE ORDER_NUM='A'")
    catalog = detail_catalog()
    assert read(facts, order_grade_query(catalog, "A")).rows == (("A", "GRADE-A"),)
    assert read(facts, order_grade_query(catalog, "B")).rows == (("B", None),)
    assert read(facts, order_grade_query(catalog, "missing")).rows == ()
    facts.execute("INSERT INTO DISSUSER.LF_CESHI (ORDER_NUM, PRODUCT_NAME) VALUES ('A','GRADE-B')")
    with pytest.raises(ValueError, match="QUALITY_UNVERIFIED"):
        read(facts, order_grade_query(catalog, "A"))


def test_order_grade_reference_does_not_cross_topics_or_infer_a_grade_lookup_for_performance():
    from app.domain.query_routing.order_grade import is_order_grade_request, order_grade_identifiers
    from app.schemas.chat import ChatTurn

    history = [ChatTurn(role="user", content="查订单 RD0000000123 的物流信息")]
    assert order_grade_identifiers("那这笔订单的牌号呢", history) == ("RD0000000123",)
    assert not is_order_grade_request("这个牌号的性能是什么？", history)
    history.append(ChatTurn(role="user", content="公司的请假制度是什么样的？"))
    assert not is_order_grade_request("它是什么牌号的", history)
    assert order_grade_identifiers("这笔订单的牌号呢", history) == ()
