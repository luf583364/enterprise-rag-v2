"""P3 DB guardrails and two-stage routing."""

from app.application.data_services.db_service import DbService
from app.core.app_config import AppConfig, GovernedQueryConfig, QueryCatalogItemConfig
from app.domain.db.catalog import QueryCatalog, build_query_catalog
from app.domain.db.executor import InMemorySqlExecutor
from app.domain.db.models import DbResultDTO
from app.domain.db.result_formatter import format_result
from app.domain.db.result_policy import apply_result_policy
from app.domain.db.slots import extract_slots
from app.domain.db.sql_builder import (
    DEFAULT_LOOKUP_QUERY_BYTE_BUDGET,
    DEFAULT_LOOKUP_QUERY_TIMEOUT_MS,
    SqlQuery,
    build_query,
)
from app.domain.routing.router import decide_route
from app.tests.audit_fakes import RecordingAuditSink

_ORDER = "RD0792504250068"
_EXPRESS = "EP1971811080110"


def test_extract_rd_order_routes_to_sales_order():
    slots = extract_slots(f"\u8ba2\u5355 {_ORDER} \u8be6\u60c5")

    assert slots.order_number == _ORDER
    assert slots.query_type == "sales_order"
    assert slots.filters == [("ORDERNUM", _ORDER)]
    assert slots.has_valid_slot is True


def test_extract_ep_order_routes_to_express_order():
    slots = extract_slots(f"\u8fd0\u5355 {_EXPRESS} \u8be6\u60c5")

    assert slots.express_no == _EXPRESS
    assert slots.query_type == "express_order"
    assert slots.filters == [("EXPRESSNUM", _EXPRESS)]
    assert slots.has_valid_slot is True


def test_extract_rd_with_logistics_keyword_routes_to_express_by_order():
    slots = extract_slots(f"\u8ba2\u5355 {_ORDER} \u7269\u6d41\u5230\u54ea\u4e86")

    assert slots.order_number == _ORDER
    assert slots.query_type == "express_by_order"
    assert slots.filters == [("ORDERNUMS", _ORDER)]


def test_extract_cjk_brand_number_stays_mysql_seam():
    slots = extract_slots("\u67e5\u8be2\u5546\u54c1\u724c\u53f7\u4e2d\u7b80ZT7H\u7684\u5e93\u5b58")

    assert slots.brand_number == "\u4e2d\u7b80ZT7H"
    assert slots.query_type == "brand_info"
    assert slots.has_valid_slot is True


def test_no_slot_query_has_no_valid_slot():
    slots = extract_slots("\u968f\u4fbf\u95ee\u95ee\u78b3\u7ea4\u7ef4")

    assert slots.has_valid_slot is False
    assert slots.query_type == "unknown"


def test_db_intent_without_slot_is_marked_but_not_valid_slot():
    slots = extract_slots("\u8ba2\u5355\u8be6\u60c5")

    assert slots.has_valid_slot is False
    assert slots.query_type == "sales_order"


def test_build_query_is_parameterized_no_injection():
    q = build_query(extract_slots(_ORDER), _test_catalog())

    assert q is not None
    assert q.query_type == "sales_order"
    assert q.params == (_ORDER,)
    assert "%s" in q.sql
    assert _ORDER not in q.sql
    assert q.timeout_ms == DEFAULT_LOOKUP_QUERY_TIMEOUT_MS == 5_000
    assert q.byte_budget == DEFAULT_LOOKUP_QUERY_BYTE_BUDGET == 1_048_576


def test_build_query_binds_express_number():
    q = build_query(extract_slots(_EXPRESS), _test_catalog())

    assert q is not None
    assert q.query_type == "express_order"
    assert q.params == (_EXPRESS,)


def test_build_query_returns_none_without_slot():
    assert (
        build_query(extract_slots("\u6ca1\u6709\u4efb\u4f55\u69fd\u4f4d"), _test_catalog()) is None
    )


def test_formatter_reports_missing_field_not_guess():
    q = SqlQuery(
        sql="x",
        params=("a",),
        columns=["ORDERNUM", "USERNAME"],
        query_type="sales_order",
    )

    dto = format_result(q, [["o1", "c1"]], requested_fields=["PRODUCTION_BASE"])

    assert dto.missing_fields == ["PRODUCTION_BASE"]


def test_formatter_dedupes_rows():
    q = SqlQuery(sql="x", params=("a",), columns=["ORDERNUM"], query_type="sales_order")

    dto = format_result(q, [["o1"], ["o1"], ["o2"]])

    assert dto.rows == [["o1"], ["o2"]]


def test_db_service_refuses_without_slot():
    dto = DbService(
        InMemorySqlExecutor(), catalog=_test_catalog(), observability_sink=RecordingAuditSink()
    ).query("chat only")

    assert dto.warnings == ["no_db_slots"]
    assert dto.rows == []


def test_db_service_executes_with_valid_sales_order_slot():
    executor = InMemorySqlExecutor({("sales_order", _ORDER): [[_ORDER, "5", "2"]]})

    dto = DbService(
        executor, catalog=_test_catalog(), observability_sink=RecordingAuditSink()
    ).query(f"\u8ba2\u5355 {_ORDER} \u8be6\u60c5")

    assert dto.rows and dto.rows[0][0] == _ORDER
    assert dto.columns[:3] == ["ORDERNUM", "ORDERSTATE", "ORDERTYPE"]


def test_result_policy_masks_sensitive_fields_and_adds_enum_labels():
    query = SqlQuery(
        sql="SELECT ORDERNUM, ORDERSTATE, ORDERTYPE, CELLPHONE, TOTALAMOUNT FROM DISSUSER.OR_ORDER WHERE ORDERNUM=%s",
        params=(_ORDER,),
        columns=["ORDERNUM", "ORDERSTATE", "ORDERTYPE", "CELLPHONE", "TOTALAMOUNT"],
        query_type="sales_order",
        query_id="sales_order_detail",
        db_slot="sales_db",
        result_limit=1,
        sensitive_fields=["CELLPHONE", "TOTALAMOUNT"],
        enum_labels={
            "OR_ORDER.ORDERSTATE": {"5": "completed"},
            "OR_ORDER.ORDERTYPE": {"2": "retail_order"},
        },
    )
    result = DbResultDTO(
        columns=["ORDERNUM", "ORDERSTATE", "ORDERTYPE", "CELLPHONE", "TOTALAMOUNT"],
        rows=[[_ORDER, "5", "2", "13900000000", "1000.00"]],
    )

    protected = apply_result_policy(result, query)

    assert protected.columns == [
        "ORDERNUM",
        "ORDERSTATE",
        "ORDERTYPE",
        "CELLPHONE",
        "TOTALAMOUNT",
        "ORDERSTATE_label",
        "ORDERTYPE_label",
    ]
    assert protected.rows == [[_ORDER, "5", "2", "***", "***", "completed", "retail_order"]]
    assert protected.query_meta["db_slot"] == "sales_db"


def test_router_db_slot_wins_with_reason_code():
    decision = decide_route(
        _ORDER, kb_id="kb1", slots=extract_slots(_ORDER), dialogue_act="new_question"
    )

    assert decision.route == "hybrid"
    assert "DB_ORDER_ID_FOUND" in decision.reason_codes
    assert "DOC_KB_BOUND" in decision.reason_codes


def test_router_express_slot_reason_code():
    decision = decide_route(
        _EXPRESS, kb_id=None, slots=extract_slots(_EXPRESS), dialogue_act="new_question"
    )

    assert decision.route == "db"
    assert decision.reason_codes == ["DB_EXPRESS_ID_FOUND"]


def test_router_doc_when_kb_no_slot():
    query = "\u78b3\u7ea4\u7ef4\u7528\u9014"
    decision = decide_route(
        query, kb_id="kb1", slots=extract_slots(query), dialogue_act="new_question"
    )

    assert decision.route == "doc"
    assert decision.reason_codes == ["DOC_KB_BOUND"]


def test_router_doc_kb_wins_over_missing_slot_db_intent():
    query = "\u65b0\u521b\u78b3\u8c37\u751f\u4ea7\u4ec0\u4e48\u578b\u53f7"
    decision = decide_route(
        query, kb_id="kb1", slots=extract_slots(query), dialogue_act="new_question"
    )

    assert decision.route == "doc"
    assert decision.reason_codes == ["DOC_KB_BOUND"]


def test_router_clarify_and_chat_fallback():
    clarify = decide_route(
        "\u5b83\u5462",
        kb_id=None,
        slots=extract_slots("\u5b83\u5462"),
        dialogue_act="clarify",
    )
    chat = decide_route(
        "\u4f60\u597d",
        kb_id=None,
        slots=extract_slots("\u4f60\u597d"),
        dialogue_act="new_question",
    )

    assert clarify.route == "clarify"
    assert chat.route == "chat"
    assert chat.reason_codes == ["CHAT_FALLBACK_NO_SLOT_NO_KB"]


def test_router_db_intent_without_slot_routes_to_db_guard():
    query = "\u8ba2\u5355\u8be6\u60c5"

    decision = decide_route(
        query, kb_id=None, slots=extract_slots(query), dialogue_act="new_question"
    )

    assert decision.route == "db"
    assert decision.reason_codes == ["DB_INTENT_MISSING_SLOT"]


def test_router_greeting_stays_chat_even_with_kb():
    """Resolver-declared no-retrieval turns (greetings) must not become doc
    just because a KB is bound - retrieving neighbours for a greeting only
    manufactures meaningless citations."""
    query = "\u4f60\u597d\u554a"
    decision = decide_route(
        query,
        kb_id="kb1",
        slots=extract_slots(query),
        dialogue_act="new_question",
        must_retrieve=False,
    )

    assert decision.route == "chat"
    assert decision.reason_codes == ["CHAT_GREETING_NO_RETRIEVAL"]


def test_router_db_slot_outranks_greeting_short_circuit():
    """Iron law #5: a business slot wins even if the resolver said
    no-retrieval - the greeting branch sits after the slot checks."""
    decision = decide_route(
        _ORDER,
        kb_id="kb1",
        slots=extract_slots(_ORDER),
        dialogue_act="new_question",
        must_retrieve=False,
    )

    assert decision.route == "hybrid"
    assert "DB_ORDER_ID_FOUND" in decision.reason_codes


def _test_catalog() -> QueryCatalog:
    return build_query_catalog(
        AppConfig(
            governed_query=GovernedQueryConfig(
                catalog=[
                    QueryCatalogItemConfig(
                        id="sales_order_detail",
                        query_type="sales_order",
                        db_slot="sales_db",
                        required_slots=["order_no"],
                        roles=["system"],
                        max_rows=1,
                        sql=(
                            "SELECT ORDERNUM, ORDERSTATE, ORDERTYPE "
                            "FROM DISSUSER.OR_ORDER WHERE ORDERNUM = :order_no AND ROWNUM <= 1"
                        ),
                        result_fields=["ORDERNUM", "ORDERSTATE", "ORDERTYPE"],
                    ),
                    QueryCatalogItemConfig(
                        id="express_order_detail",
                        query_type="express_order",
                        db_slot="express_db",
                        required_slots=["express_no"],
                        roles=["system"],
                        max_rows=1,
                        sql=(
                            "SELECT EXPRESSNUM, STATE FROM EXPUSER.EP_EXPRESSORDER "
                            "WHERE EXPRESSNUM = :express_no AND ROWNUM <= 1"
                        ),
                        result_fields=["EXPRESSNUM", "STATE"],
                    ),
                    QueryCatalogItemConfig(
                        id="express_by_sales_order",
                        query_type="express_by_order",
                        db_slot="express_db",
                        required_slots=["order_no"],
                        roles=["system"],
                        max_rows=20,
                        sql=(
                            "SELECT EXPRESSNUM, ORDERNUMS FROM EXPUSER.EP_EXPRESSORDER "
                            "WHERE ORDERNUMS = :order_no AND ROWNUM <= 20"
                        ),
                        result_fields=["EXPRESSNUM", "ORDERNUMS"],
                    ),
                ]
            )
        )
    )


class _BoomExecutor:
    """Deliberately violates the executor contract (raises a bare RuntimeError)."""

    def execute(self, query):
        raise RuntimeError("driver exploded outside the SqlExecutionError contract")


class _SpySink:
    def __init__(self):
        self.audits = []

    def record_audit(self, record):
        self.audits.append(record)


def test_db_service_audits_unwrapped_executor_failure():
    """Audit boundary (2026-07-07 smoke finding): a driver exception that is NOT
    SqlExecutionError must still produce an error audit and a refusal-shaped
    result — never a zero-trace pipeline crash."""
    sink = _SpySink()
    service = DbService(_BoomExecutor(), observability_sink=sink)

    result = service.query(f"订单 {_ORDER} 详情", role="system", request_id="req-boom")

    assert result.warnings == ["executor_failure"]
    assert result.rows == []
    assert len(sink.audits) == 1
    audit = sink.audits[0]
    assert audit.request_id == "req-boom"
    assert audit.outcome == "error"
    assert audit.reason == "executor_failure"
    assert audit.query_id == "sales_order_detail"
    assert audit.slot_keys == ["order_no"]
    assert _ORDER not in "".join(audit.slot_keys)  # keys only, never values


def test_oracle_executor_wraps_driver_exceptions():
    import pytest

    from app.domain.db.executor import SqlExecutionError
    from app.infrastructure.db.oracle_executor import OracleConfig, OracleSqlExecutor

    class _BoomEngine:
        def connect(self):
            raise RuntimeError("no route to host")

    catalog = build_query_catalog(
        AppConfig(
            governed_query=GovernedQueryConfig(
                catalog=[
                    QueryCatalogItemConfig(
                        id="dual-probe",
                        query_type="order_info",
                        db_slot="business_db_1",
                        required_slots=["probe"],
                        roles=["system"],
                        max_rows=1,
                        sql="SELECT VALUE FROM DUAL WHERE VALUE = :probe",
                        result_fields=["VALUE"],
                    )
                ]
            )
        )
    )
    executor = OracleSqlExecutor(
        OracleConfig(host="h", user="u", service_name="s"),
        catalog=catalog,
        engine=_BoomEngine(),
    )
    with pytest.raises(SqlExecutionError) as err:
        executor.execute(
            SqlQuery(
                sql="SELECT VALUE FROM DUAL WHERE VALUE = %s",
                params=("x",),
                columns=["VALUE"],
                query_type="order_info",
                query_id="dual-probe",
                db_slot="business_db_1",
                result_limit=1,
            )
        )
    assert err.value.code == "oracle_execution_failed"


def test_mysql_executor_wraps_driver_exceptions():
    import pytest

    from app.domain.db.executor import SqlExecutionError
    from app.infrastructure.db.mysql_executor import MySqlConfig, MySqlSqlExecutor

    class _BoomEngine:
        def connect(self):
            raise RuntimeError("connection refused")

    executor = MySqlSqlExecutor(
        MySqlConfig(host="h", port=3306, user="u", password="p", database="d"),
        engine=_BoomEngine(),
    )
    with pytest.raises(SqlExecutionError) as err:
        executor.execute(SqlQuery(sql="SELECT 1 WHERE A = %s", params=("x",)))
    assert err.value.code == "mysql_execution_failed"
