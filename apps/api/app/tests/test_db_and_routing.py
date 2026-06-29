"""P3 framework: DB three-layer (slot guard / parameterized build / formatter)
and the two-stage router with reason_codes."""

from app.application.db_service import DbService
from app.domain.db.executor import InMemorySqlExecutor
from app.domain.db.result_formatter import format_result
from app.domain.db.slots import extract_slots
from app.domain.db.sql_builder import SqlQuery, build_query
from app.domain.routing.router import decide_route

_ORDER = "RD0792504250068"


# --- slots ---------------------------------------------------------------------
def test_extract_order_number_slot():
    slots = extract_slots(f"订单 {_ORDER} 什么时候提货")
    assert slots.order_number == _ORDER
    assert slots.query_type == "order_info"
    assert slots.has_valid_slot is True


def test_extract_cjk_brand_number_slot():
    slots = extract_slots("查询商品牌号中简ZT7H的库存")

    assert slots.brand_number == "中简ZT7H"
    assert slots.query_type == "brand_info"
    assert slots.has_valid_slot is True


def test_no_slot_query_has_no_valid_slot():
    slots = extract_slots("随便问问碳纤维")
    assert slots.has_valid_slot is False
    assert slots.query_type == "unknown"


def test_db_intent_without_slot_is_marked_but_not_valid_slot():
    slots = extract_slots("订单详情")

    assert slots.has_valid_slot is False
    assert slots.query_type == "order_info"


# --- builder: parameterized + guard --------------------------------------------
def test_build_query_is_parameterized_no_injection():
    q = build_query(extract_slots(f"{_ORDER}"))
    assert q is not None
    assert q.params == (_ORDER,)
    assert "%s" in q.sql
    assert _ORDER not in q.sql  # value binds as a param, never interpolated


def test_build_query_returns_none_without_slot():
    assert build_query(extract_slots("没有任何槽位")) is None


# --- formatter: no guess, dedupe -----------------------------------------------
def test_formatter_reports_missing_field_not_guess():
    q = SqlQuery(sql="x", params=("a",), columns=["订单号", "客户名称"], query_type="order_info")
    dto = format_result(q, [["o1", "c1"]], requested_fields=["生产基地"])
    assert dto.missing_fields == ["生产基地"]  # never fabricated


def test_formatter_dedupes_rows():
    q = SqlQuery(sql="x", params=("a",), columns=["订单号"], query_type="order_info")
    dto = format_result(q, [["o1"], ["o1"], ["o2"]])
    assert dto.rows == [["o1"], ["o2"]]


# --- db service: slot guard end to end -----------------------------------------
def test_db_service_refuses_without_slot():
    dto = DbService(InMemorySqlExecutor()).query("聊聊天气")
    assert dto.warnings == ["no_db_slots"]
    assert dto.rows == []  # never an unfiltered scan


def test_db_service_executes_with_valid_slot():
    executor = InMemorySqlExecutor(
        {("order_info", _ORDER): [["o1", "PP", "T700", "1000", "客户A", "5", "2026-06-01"]]}
    )
    dto = DbService(executor).query(f"订单 {_ORDER} 详情")
    assert dto.rows and dto.rows[0][0] == "o1"
    assert "订单号" in dto.columns


# --- router: reason codes + business-slot precedence ---------------------------
def test_router_db_slot_wins_with_reason_code():
    decision = decide_route(
        f"{_ORDER}", kb_id="kb1", slots=extract_slots(_ORDER), dialogue_act="new_question"
    )
    assert decision.route == "hybrid"  # db slot never dropped even with a kb
    assert "DB_ORDER_ID_FOUND" in decision.reason_codes
    assert "DOC_KB_BOUND" in decision.reason_codes


def test_router_doc_when_kb_no_slot():
    decision = decide_route(
        "碳纤维用途", kb_id="kb1", slots=extract_slots("碳纤维用途"), dialogue_act="new_question"
    )
    assert decision.route == "doc"
    assert decision.reason_codes == ["DOC_KB_BOUND"]


def test_router_doc_kb_wins_over_missing_slot_db_intent():
    decision = decide_route(
        "新创碳谷生产什么型号",
        kb_id="kb1",
        slots=extract_slots("新创碳谷生产什么型号"),
        dialogue_act="new_question",
    )

    assert decision.route == "doc"
    assert decision.reason_codes == ["DOC_KB_BOUND"]


def test_router_clarify_and_chat_fallback():
    clarify = decide_route("它呢", kb_id=None, slots=extract_slots("它呢"), dialogue_act="clarify")
    assert clarify.route == "clarify"
    chat = decide_route(
        "你好", kb_id=None, slots=extract_slots("你好"), dialogue_act="new_question"
    )
    assert chat.route == "chat"
    assert chat.reason_codes == ["CHAT_FALLBACK_NO_SLOT_NO_KB"]


def test_router_db_intent_without_slot_routes_to_db_guard():
    decision = decide_route(
        "订单详情", kb_id=None, slots=extract_slots("订单详情"), dialogue_act="new_question"
    )

    assert decision.route == "db"
    assert decision.reason_codes == ["DB_INTENT_MISSING_SLOT"]
