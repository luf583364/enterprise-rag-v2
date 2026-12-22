"""Payload-free projections at existing typed stage completion boundaries."""

from __future__ import annotations
from typing import TYPE_CHECKING
import re

if TYPE_CHECKING:
    from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1
    from app.domain.agent_run.goal_analysis_result import GoalAnalysisBatchV1
    from app.domain.agent_run.goal_delivery import GoalDeliveryProjectionV1
    from app.domain.evidence.goal_governance import GoalDocumentGovernanceV1
from app.domain.observability.operation_snapshot import (
    OperationStageV1,
    SafeMetricV1,
    RuntimeVersionProjectionV1,
    SafeArtifactRefV1,
)
from app.domain.observability.span import SpanRecord
from app.domain.observability.models import utc_now_iso


def stage_result(layer, outcome, metrics=(), *, authority="primary") -> OperationStageV1:
    status = {
        "ok": "succeeded",
        "ready": "succeeded",
        "verified": "succeeded",
        "sufficient": "succeeded",
        "partial": "limited",
        "insufficient": "limited",
        "refused": "rejected",
        "denied": "rejected",
        "failed": "failed",
        "cancelled": "failed",
        "timeout": "failed",
        "blocked": "limited",
    }.get(outcome, "limited")
    return OperationStageV1(
        layer=layer,
        status=status,
        authority=authority,
        source_kinds=("runtime_span",),
        metrics=tuple(
            SafeMetricV1(name=name, value=value, unit="count") for name, value in metrics
        ),
        reason_codes=(f"{layer.upper()}_RESULT_{status.upper()}",),
    )


def with_result_reference(stage: OperationStageV1, result) -> OperationStageV1:
    """Use the contract's fingerprint; never hash or retain arbitrary result text."""
    kind = {
        "execution": "execution_batch",
        "evidence": "evidence_bundle",
        "analysis": "analysis_output",
        "delivery": "delivery_plan",
    }.get(stage.layer)
    digest = getattr(result, "content_hash", None)
    if kind and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest):
        ref = SafeArtifactRefV1(
            artifact_type=kind, artifact_id=f"{kind}:{digest}", artifact_hash=digest
        )
        stage = stage.model_copy(update={"artifact_refs": (*stage.artifact_refs, ref)})
    reasons = list(stage.reason_codes)
    for item in (result, *getattr(result, "entries", ()), *getattr(result, "results", ())):
        codes = (*getattr(item, "reason_codes", ()), getattr(item, "error_code", None))
        reasons.extend(
            code
            for code in codes
            if isinstance(code, str) and re.fullmatch(r"[A-Z][A-Z0-9_.|-]{0,127}", code)
        )
    stage = stage.model_copy(update={"reason_codes": tuple(dict.fromkeys(reasons))[:64]})
    return stage


def state_artifact_refs(state, layer) -> tuple[SafeArtifactRefV1, ...]:
    fields = {
        "query_routing": ("query_envelope", "route_plan"),
        "execution": ("execution_plan", "execution_batch"),
        "evidence": ("execution_batch", "evidence_bundle"),
        "analysis": ("evidence_bundle", "analysis_output"),
        "delivery": ("analysis_output", "delivery_plan", "answer_view"),
    }[layer]
    refs = []
    for kind in fields:
        values = (
            getattr(state, "execution_batch_refs", ())
            if kind == "execution_batch"
            else (getattr(state, f"{kind}_ref", None),)
        )
        for value in values:
            if value is not None:
                refs.append(
                    SafeArtifactRefV1(
                        artifact_type=kind,
                        artifact_id=value.artifact_id,
                        artifact_hash=getattr(value, "artifact_hash", None),
                        revision=getattr(value, "revision", None),
                    )
                )
    return tuple(refs[-64:])


def goal_execution(result: GoalExecutionBatchV1) -> OperationStageV1:
    return stage_result(
        "execution",
        result.disposition,
        (
            ("execution.node_count", len(result.results)),
            (
                "execution.failed_node_count",
                sum(r.status not in {"ok", "empty"} for r in result.results),
            ),
            ("execution.tool_call_count", result.used_calls),
        ),
    )


def goal_evidence(result: GoalDocumentGovernanceV1) -> OperationStageV1:
    # V2 splits some requirements by subject. Unmapped requirements have no coverage row.
    requirements = {item.requirement_id for item in result.requirement_coverage}
    requirements.update(item.requirement_id for item in getattr(result, "subject_coverage", ()))
    unresolved = set(result.unresolved_requirement_ids)
    return stage_result(
        "evidence",
        result.sufficiency,
        (
            ("evidence.item_count", len(result.retained_evidence_ids)),
            ("evidence.requirement_count", len(requirements | unresolved)),
            ("evidence.covered_requirement_count", len(requirements - unresolved)),
            ("evidence.conflict_count", len(result.conflicts)),
        ),
    )


def goal_analysis(result: GoalAnalysisBatchV1) -> OperationStageV1:
    verified = sum(len(entry.verified_claims) for entry in result.entries)
    rejected = sum(len(entry.rejected_claims) for entry in result.entries)
    return stage_result(
        "analysis",
        result.outcome,
        (
            ("analysis.verified_claim_count", verified),
            ("analysis.rejected_claim_count", rejected),
            ("analysis.candidate_claim_count", verified + rejected),
        ),
    )


def goal_delivery(result: GoalDeliveryProjectionV1) -> OperationStageV1:
    # Goal entries are not rendered layout blocks; do not invent block counts.
    return stage_result(
        "delivery", result.outcome, (("delivery.citation_count", len(result.citation_catalog)),)
    )


def entry_batch_outcome(result) -> str:
    outcomes = {entry.outcome for entry in result.entries}
    outcome = next(
        (value for value in ("failed", "refused", "blocked", "uncovered") if value in outcomes),
        "ready",
    )
    if outcome == "ready" and any(
        getattr(entry, "has_known_gaps", False) for entry in result.entries
    ):
        outcome = "partial"
    return outcome


def goal_entry_analysis(result) -> OperationStageV1:
    return stage_result("analysis", entry_batch_outcome(result))


def goal_catalog_evidence(result) -> OperationStageV1:
    return stage_result(
        "evidence",
        entry_batch_outcome(result),
        (("evidence.item_count", sum(len(entry.documents) for entry in result.entries)),),
    )


def goal_business_evidence(result) -> OperationStageV1:
    return stage_result(
        "evidence",
        "ready",
        (
            (
                "evidence.item_count",
                len({eid for entry in result.entries for eid in entry.evidence_ids}),
            ),
        ),
    )


def goal_evidence_status(result) -> OperationStageV1:
    return stage_result(
        "evidence",
        result.outcome,
        (
            ("evidence.requirement_count", len(result.entries)),
            (
                "evidence.covered_requirement_count",
                sum(entry.outcome == "ready" for entry in result.entries),
            ),
        ),
    )


def record_runtime_versions(sink, envelope) -> None:
    """Retain frozen request provenance, never credentials or current config on read."""
    try:
        values = envelope.runtime_snapshot.model_dump(mode="json")
        version = RuntimeVersionProjectionV1.model_validate(
            {
                key: value
                for key, value in values.items()
                if key in RuntimeVersionProjectionV1.model_fields
            }
        )
        now = utc_now_iso()
        sink.record_span(
            SpanRecord(
                trace_id=envelope.request_context.request_id,
                name="operation.runtime_bound",
                start_ts=now,
                end_ts=now,
                release_id=version.release_id,
                attributes={"runtime_versions": version.model_dump_json()},
            )
        )
    except Exception:
        pass  # Optional diagnostics never change the already-authorized request.
