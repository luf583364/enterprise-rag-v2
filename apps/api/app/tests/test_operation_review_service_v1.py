"""Read-only aggregation tests for OperationReview v1."""

from __future__ import annotations

from datetime import UTC, datetime

from app.application.observability.operation_review_service import OperationReviewService
from app.domain.observability.badcase import BadCaseStore
from app.domain.observability.models import QueryLogRecord
from app.domain.observability.operation_snapshot import (
    OPERATION_STAGE_LAYERS,
    AuditSummaryV1,
    OperationSnapshotV1,
    OperationStageV1,
    RuntimeVersionProjectionV1,
)

NOW = datetime(2026, 8, 21, 9, 0, tzinfo=UTC)


def _query(**updates: object) -> QueryLogRecord:
    values: dict[str, object] = {
        "request_id": "req-review-1",
        "ts": NOW.isoformat(),
        "route": "hybrid",
        "query_type": "business_lookup",
        "release_id": "rel-1",
        "latency_ms": 48,
        "execution_invoked": True,
        "retrieval_invoked": True,
        "disposition": "proceed",
        "terminal_stage": "delivery",
        "authorization_outcome": "full",
        "standalone_query": "查询一月销量",
        "answer_preview": "一月销量为 10 吨。",
    }
    values.update(updates)
    return QueryLogRecord.model_validate(values)


def _snapshot(*, overall_status: str = "partial") -> OperationSnapshotV1:
    stages = tuple(
        OperationStageV1(
            layer=layer,
            status=(
                "succeeded"
                if layer in {"query_routing", "execution", "evidence"}
                else "not_recorded"
            ),
            authority=(
                "primary" if layer in {"query_routing", "execution", "evidence"} else "none"
            ),
            source_kinds=(
                ("runtime_span",) if layer in {"query_routing", "execution", "evidence"} else ()
            ),
            reason_codes=(
                (f"{layer.upper()}_RECORDED",)
                if layer in {"query_routing", "execution", "evidence"}
                else ("SOURCE_NOT_RECORDED",)
            ),
        )
        for layer in OPERATION_STAGE_LAYERS
    )
    return OperationSnapshotV1(
        request_id="req-review-1",
        trace_id="req-review-1",
        generated_at=NOW,
        overall_status=overall_status,
        runtime=RuntimeVersionProjectionV1(release_id="rel-1"),
        stages=stages,
        audit_summary=AuditSummaryV1(
            record_count=1,
            allowed_count=1,
            denied_count=0,
            failed_count=0,
            reason_codes=("AUDIT_SUMMARY_READY",),
        ),
    )


class _SnapshotService:
    def detail(self, _request_id: str) -> OperationSnapshotV1:
        return _snapshot()


class _Sources:
    def __init__(self) -> None:
        self.query = _query()
        self.runtime_calls = 0

    def read_queries(self, *, limit: int = 100, since: str | None = None):
        return [self.query]

    def get(self, request_id: str):
        assert request_id == "req-review-1"
        return {
            "request_id": request_id,
            "items": [
                {
                    "citation_id": "citation-1",
                    "source_type": "document",
                    "file_id": "file-1",
                    "file_name": "销量月报.pdf",
                    "page": 2,
                    "score": 0.9,
                    "preview_text": "一月销量为 10 吨。",
                    "sql": "select secret from customer",
                    "credential": "do-not-leak",
                }
            ],
            "raw_row": {"customer_secret": "hidden"},
        }

    def execute(self) -> None:
        self.runtime_calls += 1
        raise AssertionError("review invoked runtime execution")


def test_review_compares_fixed_five_layers_and_exposes_safe_quality_evidence() -> None:
    sources = _Sources()
    badcases = BadCaseStore()
    badcase = badcases.capture_pending(
        "查询一月销量",
        label="citation_review",
        metadata={"source_request_id": "req-review-1"},
    )
    service = OperationReviewService(
        snapshot_service=_SnapshotService(),  # type: ignore[arg-type]
        query_reader=sources,
        evidence_reader=sources,
        badcase_reader=badcases,
        clock=lambda: NOW,
    )

    review = service.detail("req-review-1")

    assert review.schema_version == "operation-review.v1"
    assert tuple(row.layer for row in review.comparison.rows) == OPERATION_STAGE_LAYERS
    assert [row.assessment for row in review.comparison.rows] == [
        "match",
        "match",
        "match",
        "missing",
        "missing",
    ]
    assert review.comparison.verdict == "partial"
    assert review.quality.verdict == "review"
    assert review.quality.evidence_count == 1
    assert review.quality.citation_count == 1
    assert review.quality.evidence[0].preview_text == "一月销量为 10 吨。"
    assert review.quality.linked_bad_case is not None
    assert review.quality.linked_bad_case.case_id == badcase.case_id
    payload = review.model_dump_json()
    assert "select secret" not in payload
    assert "do-not-leak" not in payload
    assert "customer_secret" not in payload
    assert sources.runtime_calls == 0


def test_direct_answer_without_retrieval_does_not_fail_evidence_checks() -> None:
    sources = _Sources()
    sources.query = _query(
        route="general_conversation",
        query_type="general_conversation",
        execution_invoked=False,
        retrieval_invoked=False,
    )
    sources.get = lambda _request_id: None  # type: ignore[method-assign]
    service = OperationReviewService(
        snapshot_service=_SnapshotService(),  # type: ignore[arg-type]
        query_reader=sources,
        evidence_reader=sources,
        clock=lambda: NOW,
    )

    review = service.detail("req-review-1")
    checks = {check.check_id: check.status for check in review.quality.checks}

    assert checks["evidence_available"] == "not_recorded"
    assert checks["citations_available"] == "not_recorded"
    assert review.quality.verdict == "review"  # five-layer telemetry remains partial
