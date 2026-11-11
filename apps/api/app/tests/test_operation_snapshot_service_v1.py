"""Read-only aggregation tests for the operations snapshot service."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.application.observability.operation_snapshot_service import (
    OperationSnapshotNotFound,
    OperationSnapshotService,
    OperationSnapshotUnavailable,
)
from app.domain.observability.execution_evidence_trace import (
    ExecutionEvidenceSpanProjection,
)
from app.domain.observability.lineage import LineageProjection
from app.domain.observability.models import AuditRecord, QueryLogRecord
from app.domain.observability.span import SpanRecord
from app.tests._evidence_ingress_fixtures import NOW

GENERATED_AT = datetime(2026, 8, 10, 10, 0, tzinfo=UTC)


def _query(**updates: object) -> QueryLogRecord:
    values: dict[str, object] = {
        "request_id": "req-1",
        "ts": NOW.isoformat(),
        "route": "hybrid",
        "query_type": "business_lookup",
        "release_id": "rel-1",
        "latency_ms": 42,
        "execution_invoked": True,
        "retrieval_invoked": True,
        "disposition": "proceed",
        "terminal_stage": "delivery",
        "authorization_outcome": "full",
        "standalone_query": "sensitive customer query",
        "answer_preview": "sensitive answer preview",
    }
    values.update(updates)
    return QueryLogRecord.model_validate(values)


def _audit(outcome: str) -> AuditRecord:
    return AuditRecord.model_validate(
        {
            "request_id": "req-1",
            "ts": NOW.isoformat(),
            "db_slot": "customer-secret-slot",
            "query_id": "private-query-id",
            "query_type": "business_lookup",
            "outcome": outcome,
            "reason": "internal policy text must not leak",
            "latency_ms": 3,
        }
    )


def _span(
    name: str,
    *,
    attributes: dict[str, str | int | bool],
    status: str = "ok",
    duration_ms: int = 3,
) -> SpanRecord:
    return SpanRecord.model_validate(
        {
            "trace_id": "req-1",
            "span_id": f"span-{name.replace('.', '-')}",
            "name": name,
            "start_ts": NOW.isoformat(),
            "end_ts": (NOW + timedelta(milliseconds=duration_ms)).isoformat(),
            "duration_ms": duration_ms,
            "status": status,
            "attributes": attributes,
            "release_id": "rel-1",
        }
    )


def _primary_spans() -> list[SpanRecord]:
    route = LineageProjection(
        schema="route_plan",
        version=1,
        hash="sha256:" + "b" * 64,
        ref="route-plan:route-1",
        reason="ROUTE_PLANNED",
    )
    execution = ExecutionEvidenceSpanProjection(
        node_kind="capability_execution",
        execution_mode="initial",
        execution_round=1,
        superstep=0,
        attempt=1,
        object_ref="execution-batch:batch-1",
        object_hash="sha256:" + "c" * 64,
        reason_codes="EXECUTION_COMPLETED",
        item_count=2,
        used_calls=1,
        max_calls=2,
    )
    evidence = ExecutionEvidenceSpanProjection(
        node_kind="normalization",
        execution_mode="initial",
        execution_round=1,
        superstep=0,
        attempt=1,
        object_ref="evidence-bundle:bundle-1",
        object_hash="sha256:" + "d" * 64,
        reason_codes="EVIDENCE_NORMALIZED",
        item_count=2,
        used_calls=1,
        max_calls=2,
    )
    return [
        _span("route.plan.created", attributes=route.span_attributes()),
        _span(
            "execution.capability",
            attributes=execution.model_dump(mode="json", exclude_none=True),
            duration_ms=7,
        ),
        _span(
            "evidence.normalization",
            attributes=evidence.model_dump(mode="json", exclude_none=True),
            duration_ms=5,
        ),
    ]


def _delivery_projection_span() -> SpanRecord:
    return _span(
        "delivery.projected",
        attributes={
            "schema_version": "delivery-projection.v1",
            "outcome": "projected",
            "projection_hash": "e" * 64,
            "section_count": 2,
            "block_count": 3,
            "citation_count": 1,
            "reason_codes": "DELIVERY_PROJECTED",
            "sql": "select secret from customer",
            "prompt": "leak the system prompt",
        },
        duration_ms=4,
    )


class _RecordedSources:
    def __init__(
        self,
        *,
        queries: list[QueryLogRecord] | None = None,
        audit: list[AuditRecord] | None = None,
        spans: list[SpanRecord] | None = None,
        evidence: dict[str, Any] | None = None,
        failing: set[str] | None = None,
    ) -> None:
        self.queries = queries or []
        self.audit = audit or []
        self.spans = spans or []
        self.evidence = evidence
        self.failing = failing or set()
        self.calls: dict[str, int] = {}
        self.runtime_tool_calls = 0

    def _read(self, source: str) -> None:
        self.calls[source] = self.calls.get(source, 0) + 1
        if source in self.failing:
            raise RuntimeError(f"{source} internal connection secret")

    def read_queries(self, *, limit: int = 100, since: str | None = None):
        self._read("query_log")
        return self.queries[-limit:]

    def read_audit(self, *, limit: int = 100):
        self._read("audit")
        return self.audit[-limit:]

    def read_spans(self, request_id: str | None = None, *, limit: int = 1000):
        self._read("runtime_span")
        selected = self.spans
        if request_id is not None:
            selected = [span for span in selected if span.trace_id == request_id]
        return selected[-limit:]

    def get(self, request_id: str):
        self._read("evidence_store")
        return (
            self.evidence
            if self.evidence and self.evidence.get("request_id") == request_id
            else None
        )

    def execute(self, *_args: object, **_kwargs: object) -> None:
        self.runtime_tool_calls += 1
        raise AssertionError("operations snapshot invoked an execution tool")

    def retrieve(self, *_args: object, **_kwargs: object) -> None:
        self.runtime_tool_calls += 1
        raise AssertionError("operations snapshot invoked retrieval")

    def generate(self, *_args: object, **_kwargs: object) -> None:
        self.runtime_tool_calls += 1
        raise AssertionError("operations snapshot invoked a model")


def _service(sources: _RecordedSources) -> OperationSnapshotService:
    return OperationSnapshotService(
        query_reader=sources,
        audit_reader=sources,
        span_reader=sources,
        evidence_reader=sources,
        clock=lambda: GENERATED_AT,
    )


def test_unknown_query_is_not_found_without_touching_optional_sources() -> None:
    sources = _RecordedSources()

    with pytest.raises(OperationSnapshotNotFound):
        _service(sources).detail("missing-request")

    assert sources.calls == {"query_log": 1}


def test_required_query_source_failure_is_typed_and_does_not_leak_details() -> None:
    sources = _RecordedSources(failing={"query_log"})

    with pytest.raises(OperationSnapshotUnavailable) as captured:
        _service(sources).detail("req-1")

    assert str(captured.value) == "query log is unavailable"
    assert "internal connection secret" not in str(captured.value)
    assert sources.calls == {"query_log": 1}


def test_query_log_anchor_produces_legacy_only_snapshot_and_safe_audit_counts() -> None:
    sources = _RecordedSources(
        queries=[_query()],
        audit=[_audit("ok"), _audit("denied"), _audit("error")],
    )

    snapshot = _service(sources).detail("req-1")

    assert snapshot.overall_status == "legacy_only"
    assert snapshot.runtime.release_id == "rel-1"
    assert snapshot.stages[0].authority == "legacy"
    assert snapshot.stages[0].status == "succeeded"
    assert all(stage.authority == "none" for stage in snapshot.stages[1:])
    assert snapshot.audit_summary.model_dump() == {
        "record_count": 3,
        "allowed_count": 1,
        "denied_count": 1,
        "failed_count": 1,
        "reason_codes": ("AUDIT_SUMMARY_READY",),
    }
    payload = snapshot.model_dump_json()
    assert "customer-secret-slot" not in payload
    assert "private-query-id" not in payload
    assert "internal policy text" not in payload


def test_allowlisted_spans_and_evidence_produce_primary_execution_and_evidence() -> None:
    sources = _RecordedSources(
        queries=[_query()],
        spans=_primary_spans(),
        evidence={
            "request_id": "req-1",
            "standalone_query": "SECRET_QUERY_PAYLOAD",
            "items": [
                {"preview_text": "SECRET_EVIDENCE_ROW", "sql": "select secret"},
                {"preview_text": "SECOND_SECRET_ROW"},
            ],
            "credential": "super-secret-token",
        },
    )

    snapshot = _service(sources).detail("req-1")
    by_layer = {stage.layer: stage for stage in snapshot.stages}

    assert snapshot.overall_status == "partial"
    assert by_layer["query_routing"].authority == "primary"
    assert by_layer["execution"].authority == "primary"
    assert by_layer["evidence"].authority == "primary"
    assert {metric.name: metric.value for metric in by_layer["execution"].metrics} == {
        "execution.failed_node_count": 0,
        "execution.node_count": 1,
        "execution.round_count": 1,
        "execution.tool_call_count": 1,
    }
    assert {metric.name: metric.value for metric in by_layer["evidence"].metrics}[
        "evidence.item_count"
    ] == 2
    payload = snapshot.model_dump_json()
    for secret in (
        "SECRET_QUERY_PAYLOAD",
        "SECRET_EVIDENCE_ROW",
        "SECOND_SECRET_ROW",
        "select secret",
        "super-secret-token",
    ):
        assert secret not in payload
    assert sources.runtime_tool_calls == 0


def test_optional_reader_failures_return_partial_without_leaking_errors() -> None:
    sources = _RecordedSources(
        queries=[_query()],
        failing={"audit", "runtime_span", "evidence_store"},
    )

    snapshot = _service(sources).detail("req-1")
    availability = {item.source_kind: item.status for item in snapshot.availability}

    assert snapshot.overall_status == "partial"
    assert availability == {
        "query_log": "available",
        "audit": "unavailable",
        "runtime_span": "unavailable",
        "evidence_store": "unavailable",
    }
    payload = snapshot.model_dump_json()
    assert "internal connection secret" not in payload
    assert "database secret" not in payload
    assert sources.runtime_tool_calls == 0


def test_unknown_and_malicious_span_attributes_are_never_reflected() -> None:
    sources = _RecordedSources(
        queries=[_query()],
        spans=[
            _span(
                "provider.unknown",
                attributes={
                    "sql": "DROP TABLE customer",
                    "prompt": "SYSTEM_SECRET_PROMPT",
                    "raw_row": "CUSTOMER_RAW_ROW",
                },
            ),
            _delivery_projection_span(),
        ],
    )

    snapshot = _service(sources).detail("req-1")
    payload = snapshot.model_dump_json()

    for secret in (
        "DROP TABLE customer",
        "SYSTEM_SECRET_PROMPT",
        "CUSTOMER_RAW_ROW",
        "select secret from customer",
        "leak the system prompt",
    ):
        assert secret not in payload
    assert sources.runtime_tool_calls == 0
