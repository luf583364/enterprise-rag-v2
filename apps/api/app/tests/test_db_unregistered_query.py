"""An unsupported registered-query lookup must not ask for an already supplied slot."""

import pytest

from app.application.conversation.chat_service import _db_answer_text
from app.application.data_services.db_service import DbService
from app.application.conversation.legacy_capability_projector import _db_status
from app.domain.db.catalog import build_query_catalog
from app.domain.observability.sink import NullSink
from app.tests.test_db_catalog_policy import _config_with_catalog, _order_catalog_item


class _UncalledExecutor:
    def __init__(self):
        self.calls = 0

    def execute(self, query):
        self.calls += 1
        raise AssertionError("an unregistered or incomplete query cannot execute SQL")


class _AuditSink(NullSink):
    def __init__(self):
        self.records = []

    def record_audit(self, record):
        self.records.append(record)


def _service(*items):
    executor, sink = _UncalledExecutor(), _AuditSink()
    service = DbService(
        executor,
        catalog=build_query_catalog(_config_with_catalog(*items)),
        observability_sink=sink,
        release_id="test-release",
    )
    return service, executor, sink


@pytest.mark.parametrize(
    ("query", "query_type"),
    [
        ("查询牌号 T03 的订单/销售记录，输出数量和销售总额。", "order_by_brand"),
        ("型号 GQ60 的产品规格是什么？", "brand_info"),
        ("查询订单 RD0792504250068", "sales_order"),
    ],
)
def test_recognized_slot_without_registered_query_has_distinct_answer_and_audit(query, query_type):
    service, executor, sink = _service()
    result = service.query(query, request_id="missing-query-1")

    assert executor.calls == 0
    assert result.rows == []
    assert result.warnings == ["query_not_registered"]
    assert result.query_meta == {
        "reason": "query_not_registered",
        "query_type": query_type,
        "query_id": "",
        "db_slot": "",
    }
    assert _db_answer_text(result) == "已识别查询条件，但当前数据源尚未配置对应查询能力。"
    assert _db_status(result) == ("failed", 0)
    assert len(sink.records) == 1
    audit = sink.records[0]
    assert audit.request_id == "missing-query-1"
    assert audit.query_type == query_type
    assert audit.reason == "query_not_registered"
    assert audit.outcome == "denied"
    assert audit.release_id == "test-release"
    assert query not in audit.model_dump_json()


@pytest.mark.parametrize("query", ["查询订单详情", "查询商品牌号", "你好"])
def test_actually_missing_slots_keep_the_existing_clarification(query):
    service, executor, sink = _service(_order_catalog_item())
    result = service.query(query)
    assert executor.calls == 0
    assert result.warnings == ["no_db_slots"]
    assert sink.records[0].reason == "no_db_slots"
    assert _db_answer_text(result) == "缺少查询条件，请提供订单号或商品牌号。"


def test_registered_query_keeps_role_authorization_before_execution():
    service, executor, sink = _service(_order_catalog_item(roles=["admin"]))
    result = service.query("查询订单 RD0792504250068", role="viewer")
    assert executor.calls == 0
    assert result.warnings == ["access_denied"]
    assert sink.records[0].reason == "access_denied"
    assert _db_answer_text(result) == "当前权限不允许执行该查询。"
