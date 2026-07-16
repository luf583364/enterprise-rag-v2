import asyncio
from pathlib import Path

from fastapi import HTTPException, status
from fastapi.testclient import TestClient

from app.application.chat_service import run_chat_stream
from app.application.answer_service import AnswerStream
from app.application.container import Container, get_container
from app.application.db_service import DbService
from app.core.app_config import AppConfig, GovernedQueryConfig, QueryCatalogItemConfig
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.db.catalog import build_query_catalog
from app.domain.db.executor import InMemorySqlExecutor, SqlExecutionError
from app.domain.observability.badcase import BadCaseStore, IsolationBlocked
from app.domain.observability.models import EVIDENCE_ANSWER_CONTRADICTION, QueryLogRecord
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.main import app
from app.schemas.chat import ChatRequest
from app.schemas.events import DoneEvent

client = TestClient(app)

_ORDER = "RD0792504250068"
_API_KEY = "obs-test-key"


def test_obs01_query_log_is_written_after_done_without_sse_contract_change(tmp_path: Path):
    sink = JsonlSink(tmp_path)

    async def _run():
        return [
            event
            async for event in run_chat_stream(
                ChatRequest(message="complete question", stream=True),
                observability_sink=sink,
            )
        ]

    events = asyncio.run(_run())

    assert isinstance(events[-1], DoneEvent)
    records = sink.read_queries()
    assert len(records) == 1
    record = records[0]
    assert record.request_id == events[-1].request_id
    assert record.route == "chat"
    assert record.standalone_query == "complete question"
    assert record.latency_ms == events[-1].latency_ms
    assert record.schema_version == 2
    assert "evidence" not in record.answer_preview.lower()


def test_query_log_record_accepts_legacy_rows_without_standalone_query():
    record = QueryLogRecord.model_validate(
        {
            "request_id": "legacy-r1",
            "route": "chat",
            "query_type": "chat",
            "latency_ms": 1,
            "answer_preview": "ok",
        }
    )

    assert record.standalone_query == ""


def test_obs02_db_audit_records_slot_keys_without_raw_pii(tmp_path: Path):
    sink = JsonlSink(tmp_path)
    service = DbService(
        InMemorySqlExecutor({("sales_order", _ORDER): [[_ORDER, "5"]]}),
        catalog=_sales_catalog(),
        observability_sink=sink,
    )

    ok = service.query(f"\u8ba2\u5355 {_ORDER} \u8be6\u60c5")
    denied = service.query("\u8ba2\u5355\u8be6\u60c5")
    error_service = DbService(
        _FailingSqlExecutor(),
        catalog=_sales_catalog(),
        observability_sink=sink,
    )
    failed = error_service.query(f"\u8ba2\u5355 {_ORDER} \u8be6\u60c5")

    assert ok.rows == [[_ORDER, "5"]]
    assert denied.warnings == ["no_db_slots"]
    assert failed.warnings == ["db_error"]
    records = sink.read_audit()
    assert [record.outcome for record in records] == ["ok", "denied", "error"]
    assert records[0].query_id == "sales_order_detail"
    assert records[0].db_slot == "sales_db"
    assert records[0].slot_keys == ["order_no"]
    assert records[0].row_count == 1
    assert records[1].reason == "no_db_slots"
    assert records[2].reason == "db_error"
    raw_json = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert _ORDER not in raw_json


def test_obs03_badcase_promote_blocks_overlap_and_api_lists_records(tmp_path: Path, monkeypatch):
    sink = JsonlSink(tmp_path)
    sink.record_query(
        _query_record(
            request_id="r1",
            route="db",
            query_type="sales_order",
            db_query_id="sales_order_detail",
        )
    )
    store = BadCaseStore()
    badcase = store.capture_pending("same frozen eval query", label="owner_review")
    container = Container()
    container.observability_sink = sink
    container.badcase_store = store
    monkeypatch.setattr(
        "app.api.observability._load_frozen_eval_inputs",
        lambda: ["same frozen eval query"],
    )

    _enable_observability(container)
    try:
        queries = client.get("/api/observability/queries").json()
        badcases = client.get("/api/observability/badcases?status=pending").json()
        promoted = client.post(
            f"/api/observability/badcases/{badcase.case_id}/promote",
            headers={"X-API-Key": _API_KEY},
        )

        assert queries[0]["request_id"] == "r1"
        assert badcases[0]["case_id"] == badcase.case_id
        assert promoted.status_code == 409
        assert promoted.json()["detail"]["code"] == "isolation_overlap"
    finally:
        app.dependency_overrides.clear()


def test_badcase_store_blocks_exact_or_high_jaccard_overlap():
    store = BadCaseStore()
    exact = store.capture_pending("orders by customer", label="owner_review")
    similar = store.capture_pending("alpha beta gamma delta", label="owner_review")

    for case_id, frozen in [
        (exact.case_id, ["orders by customer"]),
        (similar.case_id, ["alpha beta gamma delta epsilon"]),
    ]:
        try:
            store.promote(case_id, frozen_eval_texts=frozen)
        except IsolationBlocked:
            pass
        else:  # pragma: no cover - assertion message is clearer than bare fail.
            raise AssertionError("overlapping bad-case promotion must be blocked")


def test_evidence_answer_conflict_is_auto_captured_as_pending_review(tmp_path: Path):
    sink = JsonlSink(tmp_path)
    store = BadCaseStore()

    async def _run() -> None:
        async for _event in run_chat_stream(
            ChatRequest(message="介绍一下东华能源", kb_id="kb1", stream=True),
            answer_service=_ConflictAnswerService(),
            observability_sink=sink,
            badcase_store=store,
            emit_retrieval_progress=False,
        ):
            pass

    asyncio.run(_run())

    record = sink.read_queries()[0]
    pending = store.list(status="pending")
    assert EVIDENCE_ANSWER_CONTRADICTION in record.reason_codes
    assert len(pending) == 1
    assert pending[0].label == "evidence_answer_conflict"
    assert pending[0].metadata["source_request_id"] == record.request_id
    assert pending[0].metadata["requires_human_review"] is True


class _ConflictAnswerService:
    def stream_answer(self, query, kb_id, **_kwargs):
        evidence = EvidencePack(
            query=query,
            items=[
                EvidenceItem(
                    text="东华能源拥有三大生产基地。",
                    score=0.9,
                    source_type="chunk",
                    kb_id=kb_id,
                    file_id="file-1",
                )
            ],
            vector_hits=1,
        )
        return AnswerStream(
            evidence=evidence,
            chunks=iter(["根据知识库证据，东华能源拥有三大生产基地。"]),
            evidence_answer_conflict=True,
        )


def _sales_catalog():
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
                            "SELECT ORDERNUM, ORDERSTATE FROM DISSUSER.OR_ORDER "
                            "WHERE ORDERNUM = :order_no AND ROWNUM <= 1"
                        ),
                        result_fields=["ORDERNUM", "ORDERSTATE"],
                    )
                ]
            )
        )
    )


def _query_record(**overrides):
    data = {
        "request_id": "r0",
        "route": "chat",
        "query_type": "unknown",
        "latency_ms": 1,
        "table_fact_hits": 0,
        "vector_hits": 0,
        "rerank_hits": 0,
        "refused": False,
        "reason_codes": [],
        "answer_preview": "ok",
    }
    data.update(overrides)
    return QueryLogRecord(**data)


class _FailingSqlExecutor:
    def execute(self, _query):
        raise SqlExecutionError("db_error", "forced")


def _enable_observability(container: Container) -> None:
    def _disabled_chat() -> None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="feature disabled: FF_V2_CHAT_API",
        )

    app.dependency_overrides[require_flag("observability")] = lambda: None
    app.dependency_overrides[require_flag("chat_api")] = _disabled_chat
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_key=_API_KEY, admin_role="admin", _env_file=None
    )
