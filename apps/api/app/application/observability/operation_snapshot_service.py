"""Read-only projection of recorded runtime facts into ``OperationSnapshotV1``."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Protocol

from app.domain.observability.execution_evidence_trace import (
    ExecutionEvidenceSpanProjection,
)
from app.domain.observability.lineage import LINEAGE_STAGE_ORDER, LineageProjection
from app.domain.observability.models import AuditRecord, QueryLogRecord
from app.domain.observability.operation_snapshot import (
    AuditSummaryV1,
    AvailabilityStatus,
    AvailabilityV1,
    OperationLayer,
    OperationSnapshotV1,
    OperationStageV1,
    RuntimeVersionProjectionV1,
    SafeArtifactRefV1,
    SafeMetricV1,
    SourceKind,
    StageStatus,
)
from app.domain.observability.span import SpanRecord
from app.application.observability.operation_span_projection import recorded_stages, elapsed_union

_READ_LIMIT = 1_000
_MAX_DURATION_MS = 86_400_000
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@+-]{0,255}$")

_TRACE_NODE_KIND_BY_NAME = {
    "execution.plan_validation": "plan_validation",
    "execution.capability": "capability_execution",
    "execution.batch_sealing": "batch_sealing",
    "evidence.validation": "evidence_validation",
    "evidence.normalization": "normalization",
    "evidence.deduplication": "deduplication",
    "evidence.conflict_detection": "conflict_detection",
    "evidence.coverage": "coverage",
    "evidence.sufficiency": "sufficiency",
    "execution.delta_planning": "delta_planning",
    "analysis.handoff": "analysis_handoff",
}
_EXECUTION_KINDS = {
    "plan_validation",
    "capability_execution",
    "batch_sealing",
    "delta_planning",
}
_EVIDENCE_KINDS = {
    "evidence_validation",
    "normalization",
    "deduplication",
    "conflict_detection",
    "coverage",
    "sufficiency",
}
_ARTIFACT_TYPE_BY_PREFIX = {
    "query-envelope": "query_envelope",
    "route-plan": "route_plan",
    "execution-plan": "execution_plan",
    "execution-batch": "execution_batch",
    "evidence-bundle": "evidence_bundle",
    "analysis-output": "analysis_output",
    "delivery-plan": "delivery_plan",
    "answer-view": "answer_view",
}
_ARTIFACT_TYPE_BY_LINEAGE_SCHEMA = {
    "query_envelope": "query_envelope",
    "route_plan": "route_plan",
}
_SOURCE_ORDER: tuple[SourceKind, ...] = (
    "query_log",
    "audit",
    "runtime_span",
    "evidence_store",
)
_AUTHORITY_PRIORITY = {"none": 0, "legacy": 1, "primary": 2}
_STATUS_PRIORITY = {
    "not_recorded": 0,
    "not_applicable": 0,
    "succeeded": 1,
    "limited": 2,
    "clarification_required": 3,
    "rejected": 4,
    "failed": 5,
}


class QueryLogReader(Protocol):
    def read_queries(
        self,
        *,
        limit: int = 100,
        since: str | None = None,
    ) -> Sequence[QueryLogRecord]: ...


class AuditReader(Protocol):
    def read_audit(self, *, limit: int = 100) -> Sequence[AuditRecord]: ...


class SpanReader(Protocol):
    def read_spans(
        self,
        request_id: str | None = None,
        *,
        limit: int = 1_000,
    ) -> Sequence[SpanRecord]: ...


class EvidenceReader(Protocol):
    def get(self, request_id: str) -> Mapping[str, object] | None: ...


class OperationSnapshotNotFound(LookupError):
    """The required Query Log anchor is outside the readable window."""


class OperationSnapshotUnavailable(RuntimeError):
    """The required Query Log source could not be read safely."""


class OperationSnapshotService:
    """Aggregate existing stores without invoking any runtime capability."""

    def __init__(
        self,
        *,
        query_reader: QueryLogReader,
        audit_reader: AuditReader | None = None,
        span_reader: SpanReader | None = None,
        evidence_reader: EvidenceReader | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._query_reader = query_reader
        self._audit_reader = audit_reader
        self._span_reader = span_reader
        self._evidence_reader = evidence_reader
        self._clock = clock or (lambda: datetime.now(UTC))

    def detail(self, request_id: str) -> OperationSnapshotV1:
        query = self._query_anchor(request_id)
        audit, audit_status = self._audit(request_id)
        spans, span_status = self._spans(request_id)
        evidence, evidence_status = self._evidence(request_id)

        stages = {layer: _empty_stage(layer) for layer in _layers()}
        stages["query_routing"] = _merge_stage(stages["query_routing"], _legacy_route(query))

        routing, execution, evidence_trace, analysis = _primary_span_stages(spans)
        for candidate in (routing, execution, evidence_trace, analysis):
            if candidate is not None:
                stages[candidate.layer] = _merge_stage(stages[candidate.layer], candidate)

        evidence_stage = _evidence_stage(evidence)
        if evidence_stage is not None:
            stages["evidence"] = _merge_stage(stages["evidence"], evidence_stage)

        from app.application.observability.operation_span_projection import query_terminal_stages

        for candidate in (*recorded_stages(query, spans), *query_terminal_stages(query)):
            current = stages[candidate.layer]
            if (
                candidate.source_kinds == ("query_log",)
                and current.authority != "none"
                and candidate.status == "limited"
            ):
                continue
            # Explicit boundary outcomes outrank a handoff/normalization sub-operation.
            if candidate.authority == "primary" or current.authority != "primary":
                if candidate.authority == current.authority == "primary":
                    metrics = {m.name: m for m in (*current.metrics, *candidate.metrics)}
                    candidate = candidate.model_copy(
                        update={
                            "artifact_refs": _unique_artifacts(
                                (*current.artifact_refs, *candidate.artifact_refs)
                            ),
                            "metrics": tuple(metrics.values()),
                        }
                    )
                stages[candidate.layer] = candidate
            elif candidate.status in {"failed", "rejected"}:
                stages[candidate.layer] = current.model_copy(
                    update={
                        "status": candidate.status,
                        "reason_codes": tuple(
                            dict.fromkeys((*current.reason_codes, *candidate.reason_codes))
                        ),
                    }
                )
            elif candidate.layer == "query_routing":
                stages[candidate.layer] = current.model_copy(
                    update={
                        "status": current.status
                        if current.status in {"failed", "rejected"}
                        else candidate.status,
                        "duration_ms": candidate.duration_ms,
                        "reason_codes": tuple(
                            dict.fromkeys((*current.reason_codes, *candidate.reason_codes))
                        ),
                    }
                )

        if (
            query.disposition in {"reject", "clarify"}
            and query.terminal_stage in {"routing", "authorization"}
            and "execution_invoked" in query.model_fields_set
            and not query.execution_invoked
        ):
            for layer in ("execution", "evidence", "analysis"):
                if stages[layer].status == "not_recorded":
                    stages[layer] = OperationStageV1(
                        layer=layer,
                        status="not_applicable",
                        authority="legacy",
                        source_kinds=("query_log",),
                        reason_codes=("STOPPED_BEFORE_EXECUTION",),
                    )

        if "REQUEST_OUTCOME_PENDING" in query.reason_codes:
            # An unfinished append is not proof of success, failure, or process death.
            for layer, stage in stages.items():
                stages[layer] = stage.model_copy(
                    update={
                        "status": "limited"
                        if stage.status in {"succeeded", "not_recorded"}
                        else stage.status,
                        "reason_codes": tuple(
                            dict.fromkeys(("REQUEST_OUTCOME_PENDING", *stage.reason_codes))
                        ),
                    }
                )

        availability = (
            _availability("query_log", "available"),
            _availability("audit", audit_status),
            _availability("runtime_span", span_status),
            _availability("evidence_store", evidence_status),
        )
        ordered_stages = tuple(stages[layer] for layer in _layers())
        return OperationSnapshotV1(
            request_id=query.request_id,
            trace_id=query.request_id,
            generated_at=self._clock(),
            overall_status=_overall_status(query, ordered_stages, availability),
            runtime=_runtime_projection(query, spans),
            stages=ordered_stages,
            availability=availability,
            audit_summary=_audit_summary(audit, audit_status),
        )

    def _query_anchor(self, request_id: str) -> QueryLogRecord:
        try:
            direct = getattr(self._query_reader, "read_query", None)
            if callable(direct):
                record = direct(request_id=request_id)
                records = [record] if record is not None else []
            else:
                records = self._query_reader.read_queries(limit=_READ_LIMIT)
        except Exception as exc:
            raise OperationSnapshotUnavailable("query log is unavailable") from exc
        record = next((item for item in reversed(records) if item.request_id == request_id), None)
        if record is None:
            raise OperationSnapshotNotFound(request_id)
        return record

    def _audit(self, request_id: str) -> tuple[list[AuditRecord], AvailabilityStatus]:
        if self._audit_reader is None:
            return [], "disabled"
        try:
            direct = getattr(self._audit_reader, "read_request_audit", None)
            records = [
                item
                for item in (
                    direct(request_id)
                    if callable(direct)
                    else self._audit_reader.read_audit(limit=_READ_LIMIT)
                )
                if item.request_id == request_id
            ]
        except Exception:
            return [], "unavailable"
        return records, ("available" if records else "not_recorded")

    def _spans(self, request_id: str) -> tuple[list[SpanRecord], AvailabilityStatus]:
        if self._span_reader is None:
            return [], "disabled"
        try:
            direct = getattr(self._span_reader, "read_request_spans", None)
            records = [
                item
                for item in (
                    direct(request_id)
                    if callable(direct)
                    else self._span_reader.read_spans(request_id, limit=_READ_LIMIT)
                )
                if item.trace_id == request_id
            ]
        except Exception:
            return [], "unavailable"
        return records, ("available" if records else "not_recorded")

    def _evidence(self, request_id: str) -> tuple[Mapping[str, object] | None, AvailabilityStatus]:
        if self._evidence_reader is None:
            return None, "disabled"
        try:
            pack = self._evidence_reader.get(request_id)
        except Exception:
            return None, "unavailable"
        if pack is None:
            return None, "not_recorded"
        if not isinstance(pack.get("items"), list):
            return None, "rejected"
        return pack, "available"


def _layers() -> tuple[OperationLayer, ...]:
    return ("query_routing", "execution", "evidence", "analysis", "delivery")


def _empty_stage(layer: OperationLayer) -> OperationStageV1:
    return OperationStageV1(
        layer=layer,
        status="not_recorded",
        authority="none",
        reason_codes=("SOURCE_NOT_RECORDED",),
    )


def _legacy_route(query: QueryLogRecord) -> OperationStageV1:
    status: StageStatus = {
        "proceed": "succeeded",
        "clarify": "clarification_required",
        "reject": "rejected",
    }[query.disposition]
    if (
        query.disposition != "proceed"
        and "terminal_stage" in query.model_fields_set
        and query.terminal_stage not in {"routing", "authorization"}
    ):
        status = "limited"
    return OperationStageV1(
        layer="query_routing",
        status=status,
        authority="legacy",
        source_kinds=("query_log",),
        reason_codes=("LEGACY_QUERY_LOG_ANCHOR",),
    )


def _primary_span_stages(
    spans: Sequence[SpanRecord],
) -> tuple[
    OperationStageV1 | None,
    OperationStageV1 | None,
    OperationStageV1 | None,
    OperationStageV1 | None,
]:
    routing_spans: list[tuple[SpanRecord, LineageProjection]] = []
    typed_spans: list[tuple[SpanRecord, ExecutionEvidenceSpanProjection]] = []
    for span in spans:
        if span.name in LINEAGE_STAGE_ORDER and span.name not in {
            "legacy.execution.adapted",
            "replay.snapshot.created",
        }:
            try:
                projection = LineageProjection.model_validate(
                    {
                        **span.attributes,
                        "status": span.status,
                        "duration_ms": span.duration_ms,
                    }
                )
            except Exception:
                continue
            routing_spans.append((span, projection))
            continue
        expected_kind = _TRACE_NODE_KIND_BY_NAME.get(span.name)
        if expected_kind is None:
            continue
        try:
            projection = ExecutionEvidenceSpanProjection.model_validate(span.attributes)
        except Exception:
            continue
        if projection.node_kind != expected_kind:
            continue
        typed_spans.append((span, projection))

    routing = _routing_stage(routing_spans)
    execution = _typed_stage(
        "execution",
        [item for item in typed_spans if item[1].node_kind in _EXECUTION_KINDS],
    )
    evidence = _typed_stage(
        "evidence",
        [item for item in typed_spans if item[1].node_kind in _EVIDENCE_KINDS],
    )
    analysis = _typed_stage(
        "analysis",
        [item for item in typed_spans if item[1].node_kind == "analysis_handoff"],
    )
    return routing, execution, evidence, analysis


def _routing_stage(
    items: Sequence[tuple[SpanRecord, LineageProjection]],
) -> OperationStageV1 | None:
    if not items:
        return None
    artifacts = tuple(
        artifact
        for _, projection in items
        if (artifact := _lineage_artifact(projection)) is not None
    )
    return OperationStageV1(
        layer="query_routing",
        status=_span_status([span for span, _ in items]),
        authority="primary",
        source_kinds=("runtime_span",),
        duration_ms=None,  # Lineage events prove identity, not layer elapsed time.
        artifact_refs=_unique_artifacts(artifacts),
        metrics=tuple(
            [
                _metric(
                    "routing.goal_count",
                    max(
                        p.count
                        for s, p in items
                        if s.name == "route.plan.created"
                        and p.schema_name == "route_plan"
                        and p.object_hash is not None
                        and p.count is not None
                    ),
                )
            ]
            if any(
                s.name == "route.plan.created"
                and p.schema_name == "route_plan"
                and p.object_hash is not None
                and p.count is not None
                for s, p in items
            )
            else []
        ),
        reason_codes=("ROUTING_RUNTIME_SPAN_RECORDED",),
    )


def _typed_stage(
    layer: OperationLayer,
    items: Sequence[tuple[SpanRecord, ExecutionEvidenceSpanProjection]],
) -> OperationStageV1 | None:
    if not items:
        return None
    spans = [span for span, _ in items]
    projections = [projection for _, projection in items]
    metrics: list[SafeMetricV1] = []
    if layer == "execution":
        metrics.extend(
            (
                _metric("execution.node_count", len(items)),
                _metric(
                    "execution.failed_node_count",
                    sum(span.status in {"error", "denied"} for span in spans),
                ),
                _metric(
                    "execution.round_count",
                    len({projection.execution_round for projection in projections}),
                ),
                _metric(
                    "execution.tool_call_count",
                    sum(
                        projection.node_kind == "capability_execution" for projection in projections
                    ),
                ),
            )
        )
    elif layer == "evidence":
        metrics.append(_metric("evidence.item_count", max(p.item_count for p in projections)))
        conflict_count = max(
            (p.item_count for p in projections if p.node_kind == "conflict_detection"),
            default=0,
        )
        if conflict_count:
            metrics.append(_metric("evidence.conflict_count", conflict_count))
    artifacts = tuple(
        artifact
        for projection in projections
        if (artifact := _trace_artifact(projection)) is not None
    )
    reason = {
        "execution": "EXECUTION_RUNTIME_SPAN_RECORDED",
        "evidence": "EVIDENCE_RUNTIME_SPAN_RECORDED",
        "analysis": "ANALYSIS_HANDOFF_RECORDED",
        "query_routing": "ROUTING_RUNTIME_SPAN_RECORDED",
        "delivery": "DELIVERY_RUNTIME_SPAN_RECORDED",
    }[layer]
    return OperationStageV1(
        layer=layer,
        status=(
            "limited"
            if layer == "analysis" and _span_status(spans) == "succeeded"
            else _span_status(spans)
        ),
        authority="primary",
        source_kinds=("runtime_span",),
        duration_ms=elapsed_union(spans),
        artifact_refs=_unique_artifacts(artifacts),
        metrics=tuple(metrics),
        reason_codes=(("ANALYSIS_HANDOFF_ONLY",) if layer == "analysis" else (reason,)),
    )


def _evidence_stage(pack: Mapping[str, object] | None) -> OperationStageV1 | None:
    if pack is None:
        return None
    items = pack.get("items")
    if not isinstance(items, list):
        return None
    count = min(len(items), 1_000_000_000)
    return OperationStageV1(
        layer="evidence",
        status="succeeded" if count else "limited",
        authority="primary",
        source_kinds=("evidence_store",),
        metrics=(_metric("evidence.item_count", count),),
        reason_codes=("EVIDENCE_STORE_AVAILABLE" if count else "EVIDENCE_STORE_EMPTY",),
    )


def _merge_stage(current: OperationStageV1, candidate: OperationStageV1) -> OperationStageV1:
    current_priority = _AUTHORITY_PRIORITY[current.authority]
    candidate_priority = _AUTHORITY_PRIORITY[candidate.authority]
    if candidate_priority < current_priority:
        return current
    if candidate_priority > current_priority:
        return candidate
    status = max((current.status, candidate.status), key=_STATUS_PRIORITY.__getitem__)
    duration_values = [
        value for value in (current.duration_ms, candidate.duration_ms) if value is not None
    ]
    metrics = _merge_metrics((*current.metrics, *candidate.metrics))
    return OperationStageV1(
        layer=current.layer,
        status=status,
        authority=current.authority,
        source_kinds=_ordered_sources((*current.source_kinds, *candidate.source_kinds)),
        duration_ms=(max(duration_values) if duration_values else None),
        artifact_refs=_unique_artifacts((*current.artifact_refs, *candidate.artifact_refs)),
        metrics=metrics,
        reason_codes=tuple(dict.fromkeys((*current.reason_codes, *candidate.reason_codes))),
    )


def _runtime_projection(
    query: QueryLogRecord,
    spans: Sequence[SpanRecord],
) -> RuntimeVersionProjectionV1:
    versions = []
    for span in spans:
        if span.name != "operation.runtime_bound":
            continue
        payload = span.attributes.get("runtime_versions")
        if not isinstance(payload, str) or len(payload) > 32768:
            continue
        try:
            version = RuntimeVersionProjectionV1.model_validate_json(payload)
        except ValueError:
            continue
        if version.release_id == query.release_id:
            versions.append(version)
    if versions and all(version == versions[0] for version in versions):
        return versions[0]
    primary_release = next(
        (
            safe
            for span in spans
            if span.name in LINEAGE_STAGE_ORDER or span.name in _TRACE_NODE_KIND_BY_NAME
            if (safe := _safe_id(span.release_id)) is not None
        ),
        None,
    )
    return RuntimeVersionProjectionV1(
        release_id=primary_release or _safe_id(query.release_id),
        capability_registry_version=None,
        data_profile_version=None,
        source_binding_version=None,
        policy_snapshot_version=None,
    )


def _audit_summary(
    records: Sequence[AuditRecord],
    status: AvailabilityStatus,
) -> AuditSummaryV1:
    reason = {
        "available": "AUDIT_SUMMARY_READY",
        "not_recorded": "AUDIT_NOT_RECORDED",
        "disabled": "AUDIT_SOURCE_DISABLED",
        "unavailable": "AUDIT_SOURCE_UNAVAILABLE",
        "rejected": "AUDIT_SOURCE_REJECTED",
        "expired": "AUDIT_SOURCE_EXPIRED",
    }[status]
    return AuditSummaryV1(
        record_count=len(records),
        allowed_count=sum(item.outcome == "ok" for item in records),
        denied_count=sum(item.outcome == "denied" for item in records),
        failed_count=sum(item.outcome == "error" for item in records),
        reason_codes=(reason,),
    )


def _overall_status(
    query: QueryLogRecord,
    stages: Sequence[OperationStageV1],
    availability: Sequence[AvailabilityV1],
) -> str:
    if "REQUEST_OUTCOME_PENDING" in query.reason_codes:
        return "partial"
    if any(stage.authority != "none" and stage.status == "failed" for stage in stages):
        return "failed"
    if query.disposition == "reject":
        return "refused"
    if query.disposition == "clarify":
        return "clarification_required"
    if any(item.status in {"unavailable", "rejected"} for item in availability):
        return "partial"
    if all(stage.authority == "primary" and stage.status == "succeeded" for stage in stages):
        return "complete"
    authorities = {stage.authority for stage in stages if stage.authority != "none"}
    if authorities and authorities <= {"legacy"}:
        return "legacy_only"
    return "partial"


def _availability(source: SourceKind, status: AvailabilityStatus) -> AvailabilityV1:
    reason = f"{source.upper()}_{status.upper()}"
    return AvailabilityV1(source_kind=source, status=status, reason_codes=(reason,))


def _metric(name: str, value: int) -> SafeMetricV1:
    return SafeMetricV1.model_validate({"name": name, "value": value, "unit": "count"})


def _merge_metrics(metrics: Sequence[SafeMetricV1]) -> tuple[SafeMetricV1, ...]:
    by_name: dict[str, SafeMetricV1] = {}
    for metric in metrics:
        existing = by_name.get(metric.name)
        if existing is None or metric.value > existing.value:
            by_name[metric.name] = metric
    return tuple(by_name[name] for name in sorted(by_name))


def _span_status(spans: Sequence[SpanRecord]) -> StageStatus:
    statuses = {span.status for span in spans}
    if "error" in statuses:
        return "failed"
    if "denied" in statuses:
        return "rejected"
    if "skipped" in statuses:
        return "limited"
    return "succeeded"


def _duration(values: Sequence[int]) -> int:
    return min(sum(values), _MAX_DURATION_MS)


def _lineage_artifact(projection: LineageProjection) -> SafeArtifactRefV1 | None:
    artifact_type = _ARTIFACT_TYPE_BY_LINEAGE_SCHEMA.get(projection.schema_name)
    if artifact_type is None or projection.object_ref is None:
        return None
    return SafeArtifactRefV1.model_validate(
        {
            "artifact_type": artifact_type,
            "artifact_id": projection.object_ref,
            "artifact_hash": _hash_value(projection.object_hash),
        }
    )


def _trace_artifact(
    projection: ExecutionEvidenceSpanProjection,
) -> SafeArtifactRefV1 | None:
    if projection.object_ref is None:
        return None
    prefix = projection.object_ref.split(":", 1)[0]
    artifact_type = _ARTIFACT_TYPE_BY_PREFIX.get(prefix)
    if artifact_type is None:
        return None
    return SafeArtifactRefV1.model_validate(
        {
            "artifact_type": artifact_type,
            "artifact_id": projection.object_ref,
            "artifact_hash": _hash_value(projection.object_hash),
        }
    )


def _unique_artifacts(
    artifacts: Sequence[SafeArtifactRefV1],
) -> tuple[SafeArtifactRefV1, ...]:
    by_key = {(item.artifact_type, item.artifact_id, item.revision): item for item in artifacts}
    return tuple(by_key[key] for key in sorted(by_key))


def _ordered_sources(sources: Sequence[SourceKind]) -> tuple[SourceKind, ...]:
    selected = set(sources)
    return tuple(source for source in _SOURCE_ORDER if source in selected)


def _hash_value(value: str | None) -> str | None:
    if value is None:
        return None
    return value.removeprefix("sha256:")


def _safe_id(value: str | None) -> str | None:
    if value is None or _SAFE_ID.fullmatch(value) is None:
        return None
    return value
