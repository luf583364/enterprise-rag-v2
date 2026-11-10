"""Build deterministic admin review projections from already-recorded facts."""

from __future__ import annotations

import re
import math
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Protocol

from app.application.observability.operation_snapshot_service import (
    OperationSnapshotNotFound,
    OperationSnapshotService,
    OperationSnapshotUnavailable,
    QueryLogReader,
)
from app.domain.observability.badcase import BadCaseRecord
from app.domain.observability.models import (
    EVIDENCE_ANSWER_CONTRADICTION,
    QueryLogRecord,
)
from app.domain.observability.operation_review import (
    AnswerQualityReviewV1,
    EvidencePreviewV1,
    ExecutionComparisonV1,
    LinkedBadCaseV1,
    OperationComparisonRowV1,
    OperationQuerySummaryV1,
    OperationReviewV1,
    QualityCheckV1,
)
from app.domain.observability.operation_snapshot import OperationSnapshotV1, OperationStageV1

_READ_LIMIT = 1_000
_EVIDENCE_LIMIT = 20
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@+-]{0,255}$")


class EvidenceReader(Protocol):
    def get(self, request_id: str) -> Mapping[str, object] | None: ...


class BadCaseReader(Protocol):
    def list(self, *, status: str | None = None) -> Sequence[BadCaseRecord]: ...


class OperationReviewService:
    """Read-only aggregate; it never invokes retrieval, tools, or a model."""

    def __init__(
        self,
        *,
        snapshot_service: OperationSnapshotService,
        query_reader: QueryLogReader,
        evidence_reader: EvidenceReader | None = None,
        badcase_reader: BadCaseReader | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._snapshot_service = snapshot_service
        self._query_reader = query_reader
        self._evidence_reader = evidence_reader
        self._badcase_reader = badcase_reader
        self._clock = clock or (lambda: datetime.now(UTC))

    def detail(self, request_id: str) -> OperationReviewV1:
        snapshot = self._snapshot_service.detail(request_id)
        query = self._query_anchor(request_id)
        evidence = self._evidence(request_id)
        linked_bad_case = self._linked_bad_case(request_id)
        return OperationReviewV1(
            request_id=request_id,
            generated_at=self._clock(),
            query=_query_summary(query),
            comparison=_comparison(snapshot),
            quality=_quality_review(query, snapshot, evidence, linked_bad_case),
        )

    def _query_anchor(self, request_id: str) -> QueryLogRecord:
        try:
            records = self._query_reader.read_queries(limit=_READ_LIMIT)
        except Exception as exc:
            raise OperationSnapshotUnavailable("query log is unavailable") from exc
        record = next((item for item in reversed(records) if item.request_id == request_id), None)
        if record is None:
            raise OperationSnapshotNotFound(request_id)
        return record

    def _evidence(self, request_id: str) -> Mapping[str, object] | None:
        if self._evidence_reader is None:
            return None
        try:
            value = self._evidence_reader.get(request_id)
        except Exception:
            return None
        return value if isinstance(value, Mapping) else None

    def _linked_bad_case(self, request_id: str) -> BadCaseRecord | None:
        if self._badcase_reader is None:
            return None
        try:
            records = self._badcase_reader.list()
        except Exception:
            return None
        return next(
            (
                record
                for record in reversed(tuple(records))
                if record.metadata.get("source_request_id") == request_id
            ),
            None,
        )


def _query_summary(query: QueryLogRecord) -> OperationQuerySummaryV1:
    return OperationQuerySummaryV1(
        route=query.route[:1_000],
        query_type=query.query_type[:1_000],
        standalone_query=query.standalone_query[:1_000],
        answer_preview=query.answer_preview[:1_000],
        latency_ms=min(max(query.latency_ms, 0), 86_400_000),
        disposition=query.disposition,
        terminal_stage=query.terminal_stage,
        refused=query.refused,
        execution_invoked=query.execution_invoked,
        retrieval_invoked=query.retrieval_invoked,
        reason_codes=tuple(_safe_reason_codes(query.reason_codes)),
    )


def _assessment(stage: OperationStageV1) -> str:
    if stage.status in {"failed", "rejected"}:
        return "failure"
    if stage.authority == "none" or stage.status in {"not_recorded", "not_applicable"}:
        return "missing"
    if stage.authority == "primary" and stage.status == "succeeded":
        return "match"
    return "warning"


def _comparison(snapshot: OperationSnapshotV1) -> ExecutionComparisonV1:
    verdict = {
        "complete": "aligned",
        "legacy_only": "legacy_only",
        "failed": "failed",
        "refused": "failed",
        "clarification_required": "partial",
        "partial": "partial",
    }[snapshot.overall_status]
    return ExecutionComparisonV1(
        verdict=verdict,
        rows=tuple(
            OperationComparisonRowV1(
                layer=stage.layer,
                actual_status=stage.status,
                actual_authority=stage.authority,
                assessment=_assessment(stage),
                duration_ms=stage.duration_ms,
                metric_count=len(stage.metrics),
                artifact_count=len(stage.artifact_refs),
                reason_codes=stage.reason_codes,
            )
            for stage in snapshot.stages
        ),
        reason_codes=(f"FIVE_LAYER_{verdict.upper()}",),
    )


def _quality_review(
    query: QueryLogRecord,
    snapshot: OperationSnapshotV1,
    evidence_pack: Mapping[str, object] | None,
    bad_case: BadCaseRecord | None,
) -> AnswerQualityReviewV1:
    evidence = _evidence_previews(evidence_pack)
    raw_items = evidence_pack.get("items") if evidence_pack is not None else None
    evidence_count = len(raw_items) if isinstance(raw_items, list) else 0
    citation_count = len({item.citation_id for item in evidence})
    contradiction = EVIDENCE_ANSWER_CONTRADICTION in query.reason_codes
    audit_blocked = snapshot.audit_summary.denied_count + snapshot.audit_summary.failed_count > 0
    audit_availability = next(
        (item.status for item in snapshot.availability if item.source_kind == "audit"),
        "not_recorded",
    )

    answer_status = (
        "fail" if query.refused else ("pass" if query.answer_preview.strip() else "warning")
    )
    evidence_status = (
        "pass" if evidence_count else ("warning" if query.retrieval_invoked else "not_recorded")
    )
    citation_status = (
        "pass" if citation_count else ("warning" if evidence_count else "not_recorded")
    )
    checks = (
        QualityCheckV1(
            check_id="answer_available",
            label="回答可用性",
            status=answer_status,
            detail=(
                "请求处理失败，未形成可交付回答"
                if snapshot.overall_status == "failed"
                else
                "请求已拒绝或需要澄清"
                if query.refused
                else ("已记录回答摘要" if query.answer_preview.strip() else "未记录回答摘要")
            ),
        ),
        QualityCheckV1(
            check_id="evidence_available",
            label="证据可用性",
            status=evidence_status,
            detail=(
                f"已记录 {evidence_count} 条证据"
                if evidence_count
                else (
                    "执行过检索但未读取到证据包" if query.retrieval_invoked else "该请求未调用检索"
                )
            ),
        ),
        QualityCheckV1(
            check_id="citations_available",
            label="引用完整性",
            status=citation_status,
            detail=(
                f"已绑定 {citation_count} 个引用"
                if citation_count
                else ("证据存在但缺少可展示引用" if evidence_count else "无证据引用需要检查")
            ),
        ),
        QualityCheckV1(
            check_id="conflict_free",
            label="证据冲突",
            status=("fail" if contradiction else "pass"),
            detail=("检测到证据与回答矛盾" if contradiction else "未记录证据与回答矛盾"),
        ),
        QualityCheckV1(
            check_id="audit_clean",
            label="审计结果",
            status=(
                "fail"
                if audit_blocked
                else ("pass" if audit_availability == "available" else "not_recorded")
            ),
            detail=(
                f"存在 {snapshot.audit_summary.denied_count} 条拒绝、{snapshot.audit_summary.failed_count} 条失败"
                if audit_blocked
                else (
                    "审计记录中没有拒绝或失败"
                    if audit_availability == "available"
                    else f"审计来源状态：{audit_availability}"
                )
            ),
        ),
        QualityCheckV1(
            check_id="five_layer_complete",
            label="五层闭合",
            status=(
                "pass"
                if snapshot.overall_status == "complete"
                else ("fail" if snapshot.overall_status in {"failed", "refused"} else "warning")
            ),
            detail=(
                "五层均有 Primary 成功记录"
                if snapshot.overall_status == "complete"
                else f"当前快照状态：{snapshot.overall_status}"
            ),
        ),
    )
    statuses = {item.status for item in checks}
    if query.refused or contradiction or audit_blocked or "fail" in statuses:
        verdict = "blocked"
    elif bad_case is not None or "warning" in statuses:
        verdict = "review"
    elif all(item.status == "not_recorded" for item in checks):
        verdict = "not_assessable"
    else:
        verdict = "pass"
    reason_codes = [f"ANSWER_QUALITY_{verdict.upper()}"]
    if bad_case is not None:
        reason_codes.append("BAD_CASE_LINKED")
    return AnswerQualityReviewV1(
        verdict=verdict,
        checks=checks,
        evidence_count=min(evidence_count, 1_000_000_000),
        citation_count=citation_count,
        evidence=evidence,
        linked_bad_case=(
            LinkedBadCaseV1(
                case_id=bad_case.case_id,
                status=bad_case.status,
                label=bad_case.label[:1_000],
            )
            if bad_case is not None
            else None
        ),
        reason_codes=tuple(reason_codes),
    )


def _evidence_previews(pack: Mapping[str, object] | None) -> tuple[EvidencePreviewV1, ...]:
    raw_items = pack.get("items") if pack is not None else None
    if not isinstance(raw_items, list):
        return ()
    previews: list[EvidencePreviewV1] = []
    for index, raw in enumerate(raw_items[:_EVIDENCE_LIMIT], start=1):
        if not isinstance(raw, Mapping):
            continue
        citation_id = _safe_id(raw.get("citation_id")) or f"citation-{index}"
        source_type = _safe_id(raw.get("source_type")) or "unknown"
        file_id = _safe_id(raw.get("file_id"))
        page = raw.get("page")
        score = raw.get("score")
        previews.append(
            EvidencePreviewV1(
                citation_id=citation_id,
                source_type=source_type,
                file_id=file_id,
                file_name=_text(raw.get("file_name")),
                page=(
                    page
                    if isinstance(page, int)
                    and not isinstance(page, bool)
                    and 0 < page <= 10_000_000
                    else None
                ),
                score=(
                    float(score)
                    if isinstance(score, (int, float))
                    and not isinstance(score, bool)
                    and math.isfinite(float(score))
                    and 0 <= float(score) <= 1_000_000_000
                    else None
                ),
                preview_text=_text(raw.get("preview_text")),
            )
        )
    return tuple(previews)


def _safe_id(value: object) -> str | None:
    return value if isinstance(value, str) and _SAFE_ID.fullmatch(value) else None


def _text(value: object) -> str:
    return value.strip()[:1_000] if isinstance(value, str) else ""


def _safe_reason_codes(values: Sequence[str]) -> list[str]:
    return [
        value for value in dict.fromkeys(values) if re.fullmatch(r"[A-Z][A-Z0-9_.|-]{0,127}", value)
    ][:64]
