"""Read-only aggregation tests for the operations snapshot service."""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.application.execution_evidence_comparison_service import (
    ExecutionEvidenceComparisonEngine,
)
from app.application.operation_snapshot_service import (
    OperationSnapshotNotFound,
    OperationSnapshotService,
    OperationSnapshotUnavailable,
)
from app.domain.observability.analysis_shadow import (
    AnalysisShadowComparisonRecord,
    AnalysisShadowEvidenceProjection,
    AnalysisShadowLegacyProjection,
    AnalysisShadowOutputProjection,
    AnalysisShadowStageProjection,
)
from app.domain.observability.execution_evidence_comparison import (
    ExecutionEvidenceComparisonPage,
    ExecutionEvidenceComparisonRecord,
)
from app.domain.observability.execution_evidence_trace import (
    ExecutionEvidenceSpanProjection,
)
from app.domain.observability.lineage import LineageProjection
from app.domain.observability.models import AuditRecord, QueryLogRecord
from app.domain.observability.span import SpanRecord
from app.tests._evidence_ingress_fixtures import NOW, refs
from app.tests._execution_evidence_comparison_fixtures import comparison_input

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


def _delivery_shadow_span() -> SpanRecord:
    return _span(
        "delivery.shadow",
        attributes={
            "schema_version": "delivery-shadow-projection.v1",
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


def _analysis_shadow_record() -> AnalysisShadowComparisonRecord:
    request, _, _, _ = refs()
    return AnalysisShadowComparisonRecord(
        comparison_id="analysis-comparison-1",
        request_ref=request,
        legacy=AnalysisShadowLegacyProjection(
            capability_id="descriptive_analytics",
            result_status="completed",
            item_count=2,
            data_access_count=1,
            dimension_count=1,
            result_fingerprint="1" * 64,
        ),
        evidence=AnalysisShadowEvidenceProjection(
            bundle_id="bundle-1",
            bundle_revision=1,
            bundle_hash="2" * 64,
            requirement_count=2,
            evidence_item_count=2,
            covered_requirement_count=1,
            limited_requirement_count=1,
            missing_requirement_count=0,
            duplicate_group_count=0,
            conflict_count=0,
            subject_count=1,
            dimension_count=1,
            sufficiency_outcome="stop_with_limitations",
        ),
        shadow=AnalysisShadowOutputProjection(
            outcome="budget_exceeded",
            verified_claim_count=1,
            rejected_claim_count=2,
            limitation_count=1,
            reason_codes=("ANALYSIS_BUDGET_EXCEEDED",),
        ),
        stages=(
            AnalysisShadowStageProjection(
                stage="candidate",
                status="limited",
                duration_ms=6,
                item_count=3,
                reason_codes=("ANALYSIS_CANDIDATES_LIMITED",),
            ),
        ),
        verdict="budget_exceeded",
        created_at=NOW,
        expires_at=NOW + timedelta(days=30),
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


class _ComparisonReader:
    def __init__(
        self,
        records: list[ExecutionEvidenceComparisonRecord] | None = None,
        *,
        failing: bool = False,
    ) -> None:
        self.records = records or []
        self.failing = failing

    def list_page(
        self,
        *,
        page: int,
        page_size: int,
        verdict=None,
        capability_id: str | None = None,
    ) -> ExecutionEvidenceComparisonPage:
        if self.failing:
            raise RuntimeError("comparison database secret")
        total = len(self.records)
        offset = (page - 1) * page_size
        return ExecutionEvidenceComparisonPage(
            items=tuple(self.records[offset : offset + page_size]),
            page=page,
            page_size=page_size,
            total=total,
            pages=math.ceil(total / page_size) if total else 0,
        )


class _ShadowReader:
    def __init__(
        self,
        records: list[AnalysisShadowComparisonRecord] | None = None,
        *,
        failing: bool = False,
    ) -> None:
        self.records = records or []
        self.failing = failing

    def list_records(self, *, verdict=None, analysis_kind=None, capability_id=None):
        if self.failing:
            raise RuntimeError("analysis shadow database secret")
        return list(self.records)


def _service(
    sources: _RecordedSources,
    *,
    comparison_reader: _ComparisonReader | None = None,
    shadow_reader: _ShadowReader | None = None,
) -> OperationSnapshotService:
    return OperationSnapshotService(
        query_reader=sources,
        audit_reader=sources,
        span_reader=sources,
        evidence_reader=sources,
        comparison_reader=comparison_reader,
        shadow_reader=shadow_reader,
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


def test_comparison_analysis_and_delivery_can_only_enrich_as_shadow() -> None:
    comparison = ExecutionEvidenceComparisonEngine().compare(comparison_input())
    sources = _RecordedSources(
        queries=[_query()],
        spans=[_delivery_shadow_span()],
    )

    snapshot = _service(
        sources,
        comparison_reader=_ComparisonReader([comparison]),
        shadow_reader=_ShadowReader([_analysis_shadow_record()]),
    ).detail("req-1")
    by_layer = {stage.layer: stage for stage in snapshot.stages}

    assert snapshot.overall_status == "partial"
    assert by_layer["query_routing"].authority == "legacy"
    for layer in ("execution", "evidence", "analysis", "delivery"):
        assert by_layer[layer].authority == "shadow"
        assert by_layer[layer].status == "shadow_only"
    assert snapshot.runtime.capability_registry_version == "cap-v1"
    assert snapshot.runtime.data_profile_version == "smoke-v1"
    payload = snapshot.model_dump_json()
    assert "select secret from customer" not in payload
    assert "leak the system prompt" not in payload


def test_optional_reader_failures_return_partial_without_leaking_errors() -> None:
    sources = _RecordedSources(
        queries=[_query()],
        failing={"audit", "runtime_span", "evidence_store"},
    )

    snapshot = _service(
        sources,
        comparison_reader=_ComparisonReader(failing=True),
        shadow_reader=_ShadowReader(failing=True),
    ).detail("req-1")
    availability = {item.source_kind: item.status for item in snapshot.availability}

    assert snapshot.overall_status == "partial"
    assert availability == {
        "query_log": "available",
        "audit": "unavailable",
        "runtime_span": "unavailable",
        "evidence_store": "unavailable",
        "execution_evidence_comparison": "unavailable",
        "analysis_shadow": "unavailable",
        "delivery_shadow": "unavailable",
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
            _delivery_shadow_span(),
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
