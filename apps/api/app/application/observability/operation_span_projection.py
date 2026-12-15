"""Read current and compatibility spans without promoting partial work to success."""

from datetime import datetime
from collections import defaultdict
import re

from app.domain.observability.models import QueryLogRecord
from app.domain.observability.operation_snapshot import OperationStageV1
from app.domain.observability.span import SpanRecord

# Exact producers only: never infer a layer from arbitrary provider names.
STAGE_SPANS = {
    "chat.query_routing": "query_routing",
    "fixed_e0.query_routing": "query_routing",
    "chat.retrieval": "execution",
    "db.query": "execution",
    "retrieval.request": "execution",
    "retrieval.resource": "execution",
    "retrieval.local": "execution",
    "retrieval.raw": "execution",
    "execution.goal_batch": "execution",
    "chat.goal_evidence_ingestion": "evidence",
    "chat.goal_evidence_governance": "evidence",
    "retrieval.evidence_fusion": "evidence",
    "chat.goal_analysis": "analysis",
    "fixed_e0.analysis": "analysis",
    "chat.answer": "analysis",
    "chat.goal_delivery": "delivery",
    "fixed_e0.delivery": "delivery",
    "chat.delivery_transport": "delivery",
    "evidence.goal_business": "evidence",
    "evidence.goal_status": "evidence",
    "evidence.goal_catalog": "evidence",
    "analysis.goal_business": "analysis",
    "analysis.goal_catalog": "analysis",
    "delivery.goal_business": "delivery",
    "delivery.goal_catalog": "delivery",
    "delivery.goal_composite": "delivery",
    **{
        f"operation.{layer}": layer
        for layer in (
            "query_routing",
            "execution",
            "evidence",
            "analysis",
            "delivery",
        )
    },
}
_STATUS_ORDER = {
    "not_recorded": 0,
    "not_applicable": 0,
    "succeeded": 1,
    "limited": 2,
    "clarification_required": 3,
    "rejected": 4,
    "failed": 5,
}


def terminal_query_status(query: QueryLogRecord) -> str:
    if query.disposition == "clarify":
        return "clarification_required"
    if query.authorization_outcome == "denied" or any(
        code in {"ATTACHMENT_SOURCE_EGRESS_DENIED", "egress_source_denied", "source_not_readable"}
        for code in query.reason_codes
    ):
        return "rejected"
    if any(
        code in {"STEP_TIMEOUT", "STEP_FAILED", "STEP_CANCELLED", "ATTACHMENT_INTERNAL_ERROR"}
        or re.fullmatch(
            r"ATTACHMENT_[A-Z_]+_(?:FAILED|TIMEOUT|RESPONSE_INVALID|PROVIDER_UNAVAILABLE)", code
        )
        or code.startswith("MODEL_SOURCE_")
        and code.endswith(("_LIMIT_EXCEEDED", "_INVALID"))
        for code in query.reason_codes
    ):
        return "failed"
    return "rejected"


def query_terminal_stages(query: QueryLogRecord) -> list[OperationStageV1]:
    """Recover explicit recorded facts; no timing or success is inferred from invocation."""
    if (
        query.disposition not in {"reject", "clarify"}
        or "terminal_stage" not in query.model_fields_set
        or "REQUEST_OUTCOME_PENDING" in query.reason_codes
    ):
        return []
    layer = {"routing": "query_routing", "authorization": "query_routing"}.get(
        query.terminal_stage,
        query.terminal_stage,
    )
    reasons = tuple(
        dict.fromkeys(
            code for code in query.reason_codes if re.fullmatch(r"[A-Z][A-Z0-9_.|-]{0,127}", code)
        )
    )[:63]
    result = [
        OperationStageV1(
            layer=layer,
            status=terminal_query_status(query),
            authority="legacy",
            source_kinds=("query_log",),
            reason_codes=(*reasons, "QUERY_LOG_TERMINAL_RECORDED"),
        )
    ]
    if query.execution_invoked and layer not in {"execution", "query_routing"}:
        result.append(
            OperationStageV1(
                layer="execution",
                status="limited",
                authority="legacy",
                source_kinds=("query_log",),
                reason_codes=("EXECUTION_INVOKED_OUTCOME_NOT_RECORDED",),
            )
        )
    return result


def elapsed_union(spans: list[SpanRecord]) -> int | None:
    """Union of measured intervals: neither nested nor parallel work is added twice."""
    intervals = []
    for span in {s.span_id: s for s in spans}.values():
        try:
            start = datetime.fromisoformat(span.start_ts)
            if start.tzinfo is None or span.duration_ms < 0:
                continue
            begin = start.timestamp() * 1000
            intervals.append((begin, begin + span.duration_ms))
        except (ValueError, OverflowError):
            continue
    if not intervals:
        return None
    total = 0.0
    begin, end = sorted(intervals)[0]
    for left, right in sorted(intervals)[1:]:
        if left > end:
            total += end - begin
            begin, end = left, right
        else:
            end = max(end, right)
    return min(86_400_000, max(0, round(total + end - begin)))


def recorded_stages(query: QueryLogRecord, spans: list[SpanRecord]) -> list[OperationStageV1]:
    groups = defaultdict(list)
    # Start and completion share identity; the append order selects the latest fact.
    for span in {s.span_id: s for s in spans}.values():
        layer = STAGE_SPANS.get(
            str(span.attributes.get("stage_name"))
            if span.name == "operation.started"
            else span.name
        )
        if layer:
            groups[layer].append(span)
    stages = []
    for layer, items in groups.items():
        typed = []
        artifacts = {}
        invalid = any(s.attributes.get("projection_rejected") is True for s in items)
        for span in items:
            value = span.attributes.get("operation_stage")
            if value is None:
                continue
            try:
                if not isinstance(value, str) or len(value) > 32768:
                    raise ValueError("invalid projection")
                stage = OperationStageV1.model_validate_json(value)
                if stage.layer != layer or stage.source_kinds != ("runtime_span",):
                    raise ValueError("projection identity mismatch")
                typed.append((span, stage))
            except (ValueError, TypeError):
                invalid = True
        if typed:
            # A terminal outcome outranks compatibility timing, never the reverse.
            primary = [(s, p) for s, p in typed if p.authority == "primary"]
            selected = primary or typed
            status = max((p.status for _, p in selected), key=_STATUS_ORDER.__getitem__)
            reasons = list(dict.fromkeys(r for _, p in selected for r in p.reason_codes))
            metrics = {}
            for _, projection in typed:
                for ref in projection.artifact_refs:
                    artifacts[(ref.artifact_type, ref.artifact_id, ref.revision)] = ref
            for _, projection in selected:
                for metric in projection.metrics:
                    if metric.name not in metrics or metric.value > metrics[metric.name].value:
                        metrics[metric.name] = metric
            authority = "primary" if primary else selected[-1][1].authority
            timed = [s for s in items if s.name != "chat.delivery_transport"]
        else:
            status = "limited"
            reasons = ["RECORDED_OPERATION_WITHOUT_LAYER_OUTCOME"]
            metrics = {}
            authority = "legacy"
            timed = items
            if layer == "query_routing":
                status = (
                    {
                        "proceed": "succeeded",
                        "clarify": "clarification_required",
                        "reject": "rejected",
                    }[query.disposition]
                    if query.terminal_stage in {"routing", "authorization"}
                    else "succeeded"
                )
                reasons = ["ROUTING_OPERATION_RECORDED"]
            if any(s.name == "chat.answer" for s in items):
                reasons.append("COMPATIBILITY_ANSWER_NOT_VERIFIED_ANALYSIS")
        # Transport failure or thrown exception must not be hidden by a successful sub-operation.
        if any(s.status == "error" for s in items):
            status = "failed"
            reasons.append("RECORDED_OPERATION_FAILED")
            reasons.extend(
                str(s.attributes["reason_code"])
                for s in items
                if s.attributes.get("reason_code")
                in {"STEP_CANCELLED", "STEP_TIMEOUT", "STEP_FAILED"}
            )
        elif any(s.status == "denied" for s in items):
            status = "rejected"
            reasons.append("RECORDED_OPERATION_DENIED")
        if invalid:
            reasons.append("STAGE_PROJECTION_REJECTED")
            if status == "succeeded":
                status = "limited"
        pending = any(s.attributes.get("operation_pending") is True for s in items)
        if pending:
            if status == "succeeded":
                status = "limited"
            reasons.insert(0, "STEP_OUTCOME_PENDING")
        inactive = status in {"not_recorded", "not_applicable"}
        stages.append(
            OperationStageV1(
                layer=layer,
                status=status,
                authority=authority,
                source_kinds=("runtime_span",),
                duration_ms=None if inactive or pending else elapsed_union(timed),
                artifact_refs=tuple(artifacts.values())[:64],
                metrics=() if inactive else tuple(metrics.values()),
                reason_codes=tuple(dict.fromkeys(reasons)),
            )
        )
    # A recorded no-tool decision is evidence of non-applicability, not a missing success.
    no_tools = any(
        s.name == "chat.route"
        and s.attributes.get("route") == "chat"
        and s.attributes.get("retrieval_skipped") is True
        for s in spans
    )
    if no_tools:
        for layer in ("execution", "evidence"):
            if layer not in groups:
                stages.append(
                    OperationStageV1(
                        layer=layer,
                        status="not_applicable",
                        authority="legacy",
                        source_kinds=("runtime_span",),
                        reason_codes=("NO_TOOL_CHAT_RECORDED",),
                    )
                )
    if "delivery" not in groups and any(s.name == "chat.answer" for s in spans):
        stages.append(
            OperationStageV1(
                layer="delivery",
                status="limited",
                authority="legacy",
                source_kinds=("runtime_span",),
                reason_codes=("COMPATIBILITY_ANSWER_RECORDED_TRANSPORT_UNOBSERVED",),
            )
        )
    # A transport receipt cannot certify a file or answer rejected by an owning layer.
    refused = any(
        s.authority == "primary" and s.status in {"rejected", "failed"}
        for s in stages
        if s.layer != "delivery"
    )
    if refused:
        stages = [
            s.model_copy(
                update={
                    "status": "limited",
                    "reason_codes": ("OUTPUT_COMPLETED_WITHOUT_VERIFIED_DELIVERY",),
                }
            )
            if s.layer == "delivery" and s.authority != "primary" and s.status == "succeeded"
            else s
            for s in stages
        ]
    # Only an explicit terminal main-chain decision proves later layers were skipped.
    layers = ("query_routing", "execution", "evidence", "analysis", "delivery")
    stopped = [
        s
        for s in spans
        if s.name in {f"operation.{layer}" for layer in layers}
        and s.attributes.get("run_lifecycle")
        in {"refused", "failed", "cancelled", "clarification_required"}
    ]
    stop_layer = stopped[-1].name.removeprefix("operation.") if stopped else None
    query_stop = {"routing": "query_routing", "authorization": "query_routing"}.get(
        query.terminal_stage, query.terminal_stage
    )
    if (
        stop_layer is None
        and query.disposition in {"reject", "clarify"}
        and query_stop in layers
        and "REQUEST_OUTCOME_PENDING" not in query.reason_codes
    ):
        stop_layer = query_stop
    if stop_layer is not None:
        for layer in layers[layers.index(stop_layer) + 1 :]:
            if any(s.name != "chat.delivery_transport" for s in groups.get(layer, ())):
                continue
            stages = [s for s in stages if s.layer != layer]
            stages.append(
                OperationStageV1(
                    layer=layer,
                    status="not_applicable",
                    authority="primary" if stopped else "legacy",
                    source_kinds=("runtime_span",) if stopped else ("query_log",),
                    reason_codes=(f"STOPPED_AFTER_{stop_layer.upper()}",),
                )
            )
    return stages
