"""Persist and finalize one governed report Answer View at the Delivery boundary."""

from __future__ import annotations

from app.application.reporting.report_service import ReportService, ReportSnapshotConflict
from app.domain.agent_run.answer_view_model import (
    ActionsBlockV1,
    AnswerViewModelV1,
    ArtifactBlockV1,
    DeliveryCapabilityV1,
)
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.observability.models import AuditRecord
from app.domain.observability.sink import ObservabilitySink


class ReportDeliveryFinalizerV1:
    """Own report persistence and the pending -> ready/failed contract transition."""

    def __init__(
        self,
        report_service: ReportService,
        *,
        observability_sink: ObservabilitySink,
        release_id: str | None,
        pdf_enabled: bool,
    ) -> None:
        self._reports = report_service
        self._sink = observability_sink
        self._release_id = release_id
        self._pdf_enabled = pdf_enabled

    def finalize(
        self,
        view_model: AnswerViewModelV1,
        *,
        created_by: str,
        created_by_role: str,
    ) -> AnswerViewModelV1:
        if not any(item.kind == "report" for item in view_model.artifacts):
            return view_model
        try:
            snapshot = self._reports.save_from_answer_view(
                view_model,
                created_by=created_by,
                created_by_role=created_by_role,
            )
        except ReportSnapshotConflict:
            reason = "DELIVERY_REPORT_IDENTITY_CONFLICT"
            self._record_failure(view_model, reason)
            return _failed_view(view_model, reason)
        except Exception:
            reason = "DELIVERY_REPORT_PERSISTENCE_FAILED"
            self._record_failure(view_model, reason)
            return _failed_view(view_model, reason)
        return _ready_view(view_model, snapshot, pdf_enabled=self._pdf_enabled)

    def _record_failure(self, view_model: AnswerViewModelV1, reason: str) -> None:
        try:
            artifact_id = next(
                item.artifact_id for item in view_model.artifacts if item.kind == "report"
            )
            self._sink.record_audit(
                AuditRecord(
                    request_id=view_model.request_id,
                    workspace_trace_id=view_model.trace_id,
                    db_slot="report_store",
                    query_id=artifact_id,
                    release_id=self._release_id,
                    query_type="delivery_report_persist",
                    outcome="error",
                    reason=reason,
                    latency_ms=0,
                )
            )
        except Exception:
            # Observability is fire-and-forget and may never break Delivery.
            return


def _ready_view(view_model, snapshot, *, pdf_enabled: bool) -> AnswerViewModelV1:
    report_ref = ArtifactRef(
        artifact_id=snapshot.report_id,
        revision=1,
        artifact_hash=snapshot.content_hash,
    )
    formats = ("html", "pdf", "xlsx", "csv") if pdf_enabled else ("html", "xlsx", "csv")
    values = _values(view_model)
    values["artifacts"] = tuple(
        item.model_copy(
            update={
                "version": "report-snapshot.v1",
                "status": "ready",
                "snapshot_ref": report_ref,
                "available_formats": formats,
            }
        )
        if item.kind == "report"
        else item
        for item in view_model.artifacts
    )
    values["blocks"] = tuple(
        item.model_copy(update={"status": "ready"})
        if isinstance(item, ArtifactBlockV1)
        else item.model_copy(
            update={
                "actions": tuple(
                    action
                    if action.action_type == "view_evidence"
                    else action.model_copy(
                        update={
                            "enabled": False,
                            "disabled_reason": "DELIVERY_PDF_RUNTIME_DISABLED",
                        }
                    )
                    if action.action_type == "export_pdf" and not pdf_enabled
                    else action.model_copy(update={"enabled": True, "disabled_reason": None})
                    for action in item.actions
                )
            }
        )
        if isinstance(item, ActionsBlockV1)
        else item
        for item in view_model.blocks
    )
    values["capabilities"] = _capabilities(
        view_model,
        DeliveryCapabilityV1(capability_id="report_runtime", enabled=True),
    )
    return AnswerViewModelV1.create(**values)


def _failed_view(view_model: AnswerViewModelV1, reason: str) -> AnswerViewModelV1:
    values = _values(view_model)
    values["status"] = "partial"
    values["artifacts"] = tuple(
        item.model_copy(
            update={
                "version": "report-snapshot.v1-planned",
                "status": "failed",
                "available_formats": (),
            }
        )
        if item.kind == "report"
        else item
        for item in view_model.artifacts
    )
    values["blocks"] = tuple(
        item.model_copy(update={"status": "failed"})
        if isinstance(item, ArtifactBlockV1)
        else item.model_copy(
            update={
                "actions": tuple(
                    action
                    if action.action_type == "view_evidence"
                    else action.model_copy(update={"enabled": False, "disabled_reason": reason})
                    for action in item.actions
                )
            }
        )
        if isinstance(item, ActionsBlockV1)
        else item
        for item in view_model.blocks
    )
    values["capabilities"] = _capabilities(
        view_model,
        DeliveryCapabilityV1(
            capability_id="report_runtime",
            enabled=False,
            disabled_reason=reason,
        ),
    )
    values["reason_codes"] = tuple(dict.fromkeys((*view_model.reason_codes, reason)))
    return AnswerViewModelV1.create(**values)


def _values(view_model: AnswerViewModelV1) -> dict:
    return view_model.model_dump(exclude={"schema_version", "content_hash"})


def _capabilities(view_model, replacement) -> tuple[DeliveryCapabilityV1, ...]:
    return (
        *(item for item in view_model.capabilities if item.capability_id != "report_runtime"),
        replacement,
    )
