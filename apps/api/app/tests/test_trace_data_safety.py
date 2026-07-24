from __future__ import annotations

import asyncio
import json

import pytest
from pydantic import ValidationError

from app.application.chat_service import run_chat_stream
from app.domain.observability.lineage import LineageProjection, TraceLineageRecorder
from app.domain.observability.execution_evidence_trace import (
    ExecutionEvidenceSpanProjection,
)
from app.domain.observability.span import SpanRecord
from app.infrastructure.observability.jsonl_sink import JsonlSink
from app.schemas.chat import ChatRequest


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("query", "查询客户手机号"),
        ("history", [{"role": "user", "content": "secret"}]),
        ("token", "bearer-secret"),
        ("cookie", "v2_session=secret"),
        ("password", "p@ssword"),
        ("dsn", "oracle://user:pass@customer-db"),
        ("sql", "SELECT * FROM customer_orders"),
        ("rows", [["customer-a", "13800138000"]]),
        ("unauthorized_field", "margin_rate"),
    ],
)
def test_lineage_projection_forbids_sensitive_or_unknown_fields(field: str, value) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        LineageProjection.model_validate(
            {"schema": "request", "reason": "STARTED", field: value}
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("ref", "customer phone 13800138000"),
        ("ref", "dsn:oracle://user:pass@host"),
        ("hash", "13800138000"),
        ("reason", "SELECT * FROM customer_orders"),
        ("schema", "raw_query"),
    ],
)
def test_lineage_projection_rejects_free_form_values_in_allowed_fields(
    field: str, value: str
) -> None:
    payload = {"schema": "request", "reason": "STARTED", field: value}
    with pytest.raises(ValidationError):
        LineageProjection.model_validate(payload)


def test_recorder_refuses_arbitrary_dict_even_when_keys_look_safe() -> None:
    recorder = TraceLineageRecorder(_Sink(), request_id="request-typed")

    with pytest.raises(TypeError, match="LineageProjection"):
        recorder.record(  # type: ignore[arg-type]
            "request.received",
            {"schema": "request", "reason": "STARTED"},
        )


def test_direct_lineage_span_construction_cannot_bypass_projection_validation() -> None:
    with pytest.raises(ValidationError):
        SpanRecord(
            trace_id="request-bypass",
            name="request.received",
            start_ts="2026-07-20T00:00:00+00:00",
            end_ts="2026-07-20T00:00:00+00:00",
            attributes={"query": "客户原始问题"},
        )


def test_persisted_lineage_contains_only_safe_projection_and_span_metadata() -> None:
    sink = _Sink()
    recorder = TraceLineageRecorder(sink, request_id="request-safe")
    recorder.record(
        "context.packet.created",
        LineageProjection(
            schema="context_packet",
            version=1,
            hash="sha256:" + "a" * 64,
            ref="context:packet-1",
            count=3,
            reason="CONTEXT_BUILT",
            duration_ms=9,
        ),
    )

    payload = sink.spans[0].model_dump(mode="json")
    assert set(payload["attributes"]) == {"schema", "version", "hash", "ref", "count", "reason"}
    serialized = json.dumps(payload, ensure_ascii=False).lower()
    for forbidden in (
        "raw_query",
        "history",
        "bearer",
        "cookie",
        "password",
        "oracle://",
        "select *",
        "customer_orders",
        "13800138000",
    ):
        assert forbidden not in serialized


def test_live_chat_span_file_contains_no_raw_query_or_sensitive_payload(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("FF_V2_OBSERVABILITY", "true")
    monkeypatch.setenv("FF_V2_TRACE_LINEAGE", "true")
    monkeypatch.setenv("FF_V2_SHARED_CONTEXT_TOOL", "false")
    sink = JsonlSink(tmp_path)
    raw_query = "客户手机号13800138000 password=secret SELECT * FROM customer_orders"

    async def run() -> None:
        async for _event in run_chat_stream(
            ChatRequest(message=raw_query, session_id="session-safe"),
            observability_sink=sink,
            role="analyst",
        ):
            pass

    asyncio.run(run())

    spans = (tmp_path / "spans.jsonl").read_text(encoding="utf-8").lower()
    for forbidden in (
        raw_query.lower(),
        "13800138000",
        "password=secret",
        "select * from customer_orders",
    ):
        assert forbidden not in spans


class _Sink:
    def __init__(self) -> None:
        self.spans = []

    def record_span(self, record) -> None:
        self.spans.append(record)

    def record_query(self, _record) -> None:
        return None

    def record_audit(self, _record) -> None:
        return None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("query", "customer phone 13800138000"),
        ("rows", [["customer-a", "secret-margin"]]),
        ("sql", "SELECT * FROM customer_orders"),
        ("provider", "oracle"),
        ("document_text", "full document content"),
        ("scope_grant", {"all": True}),
    ],
)
def test_execution_evidence_span_forbids_payload_and_provider_fields(
    field: str,
    value,
) -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        ExecutionEvidenceSpanProjection.model_validate(
            {
                "node_kind": "capability_execution",
                "execution_mode": "initial",
                "execution_round": 1,
                "superstep": 0,
                "attempt": 1,
                field: value,
            }
        )


def test_direct_execution_span_construction_cannot_bypass_projection_validation() -> None:
    with pytest.raises(ValidationError):
        SpanRecord(
            trace_id="request-execution-bypass",
            name="execution.capability",
            start_ts="2026-07-22T00:00:00+00:00",
            end_ts="2026-07-22T00:00:00+00:00",
            attributes={
                "node_kind": "capability_execution",
                "execution_mode": "initial",
                "execution_round": 1,
                "superstep": 0,
                "attempt": 1,
                "rows": [["customer-a", "secret-margin"]],
            },
        )
