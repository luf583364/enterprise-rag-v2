"""Delivery selection over a VAS; report work never re-enters the execution DAG."""

from __future__ import annotations

from typing import Any

from app.application.delivery.answer_composer import AnswerComposer
from app.application.delivery.inline_presentation_builder import InlinePresentationBuilder
from app.domain.agent_run.delivery import (
    DeliveryAction,
    DeliveryBundle,
    InlinePresentation,
    ReportReference,
)
from app.domain.agent_run.snapshot import VerifiedAnalysisSnapshot
from app.domain.agent_run.understanding import DeliverableSpec


class DeliveryPlanner:
    def __init__(
        self,
        *,
        report_service: Any | None = None,
        inline_builder: InlinePresentationBuilder | None = None,
        answer_composer: AnswerComposer | None = None,
    ) -> None:
        self._report_service = report_service
        self._inline_builder = inline_builder or InlinePresentationBuilder()
        self._answer_composer = answer_composer or AnswerComposer()

    def plan(self, snapshot: VerifiedAnalysisSnapshot, spec: DeliverableSpec) -> DeliveryBundle:
        inline = self._inline(snapshot, spec)
        if spec.report_mode == "auto":
            return self._create_report(snapshot, spec, inline)
        actions = (
            [DeliveryAction(verified_snapshot_id=snapshot.verified_snapshot_id)]
            if spec.report_mode == "offer"
            else []
        )
        return DeliveryBundle(status="ready", inline=inline, actions=actions)

    def _inline(
        self, snapshot: VerifiedAnalysisSnapshot, spec: DeliverableSpec
    ) -> InlinePresentation | None:
        if spec.response_mode == "report_only":
            return None
        if spec.response_mode == "answer_only":
            return InlinePresentation(
                summary=self._answer_composer.compose(snapshot),
                claim_texts=[claim.text for claim in snapshot.verified_claims],
                limitations=snapshot.limitations,
            )
        return self._inline_builder.build(snapshot)

    def _create_report(
        self,
        snapshot: VerifiedAnalysisSnapshot,
        spec: DeliverableSpec,
        inline: InlinePresentation | None,
    ) -> DeliveryBundle:
        if self._report_service is None:
            return DeliveryBundle(status="partial_ready" if inline else "failed", inline=inline)
        try:
            job = self._report_service.create_verified_job(
                snapshot,
                report_type=spec.report_type or "analysis_result",
            )
        except Exception:
            return DeliveryBundle(
                status="partial_ready" if inline else "failed",
                inline=inline,
                report=ReportReference(
                    job_id="unavailable", status="failed", error_code="REPORT_JOB_CREATE_FAILED"
                ),
            )
        return DeliveryBundle(
            status="report_running",
            inline=inline,
            report=ReportReference(job_id=job.job_id, status=job.status, report_id=job.report_id),
        )
