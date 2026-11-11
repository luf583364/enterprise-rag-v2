"""Inject audit persistence/delivery failures without business DB or model I/O."""

import asyncio
import logging

import pytest

from app.application.data_services.db_service import DbService
from app.application.execution.agent_tools import BusinessLookupTool
from app.application.observability.outbox_worker import drain
from app.application.execution.plan_executor import PlanExecutor
from app.domain.agent_run.execution_plan import ExecutionNode
from app.domain.db.catalog import build_query_catalog
from app.domain.db.executor import InMemorySqlExecutor
from app.domain.observability.sink import AuditPersistenceError, NullSink
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.infrastructure.observability.outbox import SqliteOutboxStore
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.tests.audit_fakes import RecordingAuditSink
from app.tests._execution_control_fixtures import NOW, bound_plan, tool_context
from app.tests.test_db_catalog_policy import _config_with_catalog, _order_catalog_item

ORDER = "RD0792504250068"
QUERY = f"查询订单 {ORDER}"


def _service(*, sink=None, outbox=None):
    return DbService(
        InMemorySqlExecutor({("sales_order", ORDER): [[ORDER]]}),
        catalog=build_query_catalog(
            _config_with_catalog(_order_catalog_item(roles=["system", "analyst"]))
        ),
        observability_sink=sink,
        outbox=outbox,
        release_id="audit-test-release",
    )


def _outbox(path):
    engine = make_engine(f"sqlite:///{path}")
    init_db(engine)
    return SqliteOutboxStore(make_session_factory(engine))


class _BrokenSink(RecordingAuditSink):
    def record_audit(self, record):
        raise OSError("secret connection string and raw business rows")


class _BrokenEnqueue:
    def enqueue(self, kind, payload):
        raise OSError("secret local path")


class _InheritedNullSink(NullSink):
    pass


@pytest.mark.parametrize("query", [QUERY, "查询订单详情"])
def test_enqueue_failure_blocks_result_and_does_not_switch_audit_source(query, caplog):
    sink = RecordingAuditSink()
    with pytest.raises(AuditPersistenceError, match="audit_persistence_unavailable"):
        _service(sink=sink, outbox=_BrokenEnqueue()).query(query, request_id="req-enqueue")
    assert sink.records == []
    assert "req-enqueue" in caplog.text
    assert "secret local path" not in caplog.text


@pytest.mark.parametrize("sink", [None, NullSink(), _InheritedNullSink(), _BrokenSink()])
def test_missing_noop_or_broken_direct_audit_sink_never_releases_result(sink, caplog):
    with pytest.raises(AuditPersistenceError) as error:
        _service(sink=sink).query(QUERY, request_id="req-direct")
    assert error.value.code == "audit_persistence_unavailable"
    assert "req-direct" in caplog.text
    assert ORDER not in caplog.text
    assert "secret connection string" not in caplog.text


def test_direct_audit_retains_release_request_and_outcome_before_return():
    sink = RecordingAuditSink()
    result = _service(sink=sink).query(QUERY, request_id="req-ok")
    assert result.rows == [[ORDER]]
    assert len(sink.records) == 1
    audit = sink.records[0]
    assert (audit.request_id, audit.release_id, audit.row_count, audit.outcome) == (
        "req-ok",
        "audit-test-release",
        1,
        "ok",
    )
    assert ORDER not in audit.model_dump_json()


@pytest.mark.parametrize("sink", [_BrokenSink(), NullSink(), _InheritedNullSink()])
def test_committed_outbox_survives_sink_failure_restart_and_retry(tmp_path, caplog, sink):
    path = tmp_path / "audit.db"
    outbox = _outbox(path)
    with caplog.at_level(logging.WARNING):
        result = _service(sink=sink, outbox=outbox).query(QUERY, request_id="req-retained")
    assert result.rows == [[ORDER]]
    pending = outbox.pending()
    assert len(pending) == 1
    assert pending[0]["payload"]["request_id"] == "req-retained"
    assert pending[0]["attempts"] == 1
    assert "record retained" in caplog.text
    assert "secret connection string" not in caplog.text
    assert "secret connection string" not in pending[0]["last_error"]

    restarted = _outbox(path)
    working_sink = JsonlSink(tmp_path / "logs")
    assert drain(restarted, working_sink) == 1
    assert restarted.pending() == []
    assert working_sink.read_audit()[0].request_id == "req-retained"
    assert drain(restarted, working_sink) == 0


@pytest.mark.parametrize("method", ["pending", "mark_failed", "mark_delivered"])
def test_committed_outbox_survives_worker_store_failure(tmp_path, monkeypatch, caplog, method):
    path = tmp_path / "audit.db"
    outbox = _outbox(path)

    def fail(*args, **kwargs):
        raise OSError("private store detail")

    sink = _BrokenSink() if method == "mark_failed" else RecordingAuditSink()
    monkeypatch.setattr(outbox, method, fail)
    result = _service(sink=sink, outbox=outbox).query(QUERY, request_id="req-worker")
    assert result.rows == [[ORDER]]
    assert "durable outbox retained request_id=req-worker" in caplog.text
    assert "private store detail" not in caplog.text
    assert len(_outbox(path).pending()) == 1


def test_jsonl_fsync_failure_blocks_direct_delivery_but_preserves_outbox(tmp_path, monkeypatch):
    def fail_fsync(fd):
        raise OSError("sync unavailable")

    monkeypatch.setattr("app.infrastructure.observability.jsonl_sink.os.fsync", fail_fsync)
    sink = JsonlSink(tmp_path / "logs")
    with pytest.raises(AuditPersistenceError):
        _service(sink=sink).query(QUERY)
    outbox = _outbox(tmp_path / "audit.db")
    assert _service(sink=sink, outbox=outbox).query(QUERY).rows == [[ORDER]]
    assert len(outbox.pending()) == 1


def test_optional_query_and_span_telemetry_remain_noop():
    sink = NullSink()
    assert sink.record_query(None) is None
    assert sink.record_span(None) is None


def test_audit_failure_crosses_plan_executor_as_explicit_failure_without_payload():
    node = ExecutionNode(
        node_id="lookup",
        tool_name="business_lookup",
        requirement_ids=["data"],
        source_ids=("sales_db",),
    )
    plan = bound_plan([node], source_ids=("sales_db",))
    context = tool_context(plan, source_ids=("sales_db",)).model_copy(
        update={"effective_query": QUERY}
    )
    executor = PlanExecutor([BusinessLookupTool(_service(sink=_BrokenSink()))], clock=lambda: NOW)
    batch = asyncio.run(executor.execute(plan, context))
    result = batch.results[0]
    assert result.status == "failed"
    assert result.error.code == "AUDIT_PERSISTENCE_UNAVAILABLE"
    assert result.payload is None
    assert result.payload_descriptor.item_count == 0
    assert ORDER not in result.model_dump_json()
    assert "secret connection string" not in result.model_dump_json()
