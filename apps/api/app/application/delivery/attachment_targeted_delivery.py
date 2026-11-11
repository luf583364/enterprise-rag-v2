"""Delivery coordination for exact-question temporary-attachment retrieval.

This module is intentionally independent from the full-text attachment
Delivery coordinator.  A targeted retrieval result proves only the cited hit
subset within the authorized attachment universe; it must never be presented
as a document-wide review.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from pydantic import ValidationError

from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.delivery.delivery_planner_v1 import DeterministicDeliveryPlannerV1
from app.application.evidence.evidence_citation_catalog_v1 import EvidenceCitationCatalogBuilderV1
from app.domain.agent_run.analysis_output import AnalysisOutputEnvelopeV1
from app.domain.agent_run.answer_view_model import (
    AnswerViewModelV1,
    LimitationItemV1,
    LimitationsBlockV1,
    RefusalBlockV1,
)
from app.domain.agent_run.attachment_targeted_analysis import AttachmentTargetedVerifiedAnalysisV1
from app.domain.agent_run.delivery_v1 import (
    CitationCatalogV1,
    ContentBindingV1,
    DeliveryPlanRequestV1,
    DeliveryPlanResultV1,
    DeliveryPlanV1,
    DeliveryRequestV1,
    DeliverySectionSpecV1,
    RefusalOptionsV1,
)
from app.domain.agent_run.evidence import GovernedEvidenceBundle
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.evidence.candidates import AttachmentRetrievedChunkSupportContentV1
from app.domain.query_routing.hashing import canonical_sha256


ATTACHMENT_TARGETED_SCOPE_LIMITATION_CODE = "ATTACHMENT_TARGETED_RETRIEVAL_PARTIAL_COVERAGE"
ATTACHMENT_TARGETED_SCOPE_LIMITATION_MESSAGE = "仅覆盖与问题相关的召回片段，不代表全文审查"

AttachmentTargetedDeliveryOutcome = Literal["delivered_with_limitations", "refused"]
AttachmentTargetedDeliveryFailureCode = Literal[
    "ATTACHMENT_TARGETED_DELIVERY_INPUT_CONTRACT_INVALID",
    "ATTACHMENT_TARGETED_DELIVERY_TIME_INVALID",
    "ATTACHMENT_TARGETED_DELIVERY_SCOPE_GRANT_INACTIVE",
    "ATTACHMENT_TARGETED_DELIVERY_ANALYSIS_LINEAGE_MISMATCH",
    "ATTACHMENT_TARGETED_DELIVERY_EVIDENCE_NOT_TARGETED",
    "ATTACHMENT_TARGETED_DELIVERY_REQUESTED_UNIVERSE_MISMATCH",
    "ATTACHMENT_TARGETED_DELIVERY_HIT_SUBSET_MISMATCH",
    "ATTACHMENT_TARGETED_DELIVERY_EVIDENCE_REFERENCE_MISMATCH",
    "ATTACHMENT_TARGETED_DELIVERY_CITATION_CATALOG_FAILED",
    "ATTACHMENT_TARGETED_DELIVERY_CITATION_CATALOG_INVALID",
    "ATTACHMENT_TARGETED_DELIVERY_PLAN_REJECTED",
    "ATTACHMENT_TARGETED_DELIVERY_PROJECTION_FAILED",
    "ATTACHMENT_TARGETED_DELIVERY_SCOPE_LIMITATION_NOT_VISIBLE",
    "ATTACHMENT_TARGETED_DELIVERY_REFUSAL_INPUT_INVALID",
    "ATTACHMENT_TARGETED_RETRIEVAL_NO_HIT",
    "ATTACHMENT_TARGETED_LOW_CONFIDENCE",
]

_TERMINAL_RETRIEVAL_REASONS = frozenset(
    {"ATTACHMENT_TARGETED_RETRIEVAL_NO_HIT", "ATTACHMENT_TARGETED_LOW_CONFIDENCE"}
)


class _CitationCatalogBuilder(Protocol):
    def build(self, bundle: GovernedEvidenceBundle) -> CitationCatalogV1: ...


class _DeliveryPlanner(Protocol):
    def plan(self, request: DeliveryPlanRequestV1, snapshot) -> DeliveryPlanResultV1: ...


class _AnswerViewProjector(Protocol):
    def project(
        self,
        result: DeliveryPlanResultV1,
        analysis_output: AnalysisOutputEnvelopeV1,
        snapshot,
        citation_catalog: CitationCatalogV1,
    ) -> AnswerViewModelV1: ...


@dataclass(frozen=True)
class AttachmentTargetedDeliveryRunResult:
    """Public targeted Delivery projection with no raw retrieval artifacts."""

    outcome: AttachmentTargetedDeliveryOutcome
    answer_view: AnswerViewModelV1 | None
    plan_result: DeliveryPlanResultV1 | None
    citation_catalog: CitationCatalogV1 | None
    delivery_plan_ref: ArtifactRef | None
    failure_code: AttachmentTargetedDeliveryFailureCode | None
    reason_codes: tuple[str, ...]

    def __post_init__(self) -> None:
        delivered = self.outcome == "delivered_with_limitations"
        artifacts_present = (
            self.answer_view is not None
            and self.plan_result is not None
            and self.plan_result.plan is not None
            and self.citation_catalog is not None
            and self.delivery_plan_ref == self.plan_result.plan.to_ref()
        )
        if delivered != artifacts_present:
            raise ValueError("targeted delivered result requires complete Delivery artifacts")
        if delivered and self.failure_code is not None:
            raise ValueError("targeted delivered result cannot carry a failure code")
        if not self.reason_codes:
            raise ValueError("targeted Delivery result requires a stable reason code")


class AttachmentTargetedDeliveryCoordinator:
    """Deliver verified hit-only answers through existing AnswerView/Citation surfaces.

    The coordinator neither reopens the attachment store nor runs retrieval.
    Its only profile-specific presentation rule is the mandatory scope
    limitation, which makes the requested universe and actual cited-hit subset
    impossible to confuse with full-text coverage.
    """

    def __init__(
        self,
        *,
        catalog_builder: _CitationCatalogBuilder | None = None,
        planner: _DeliveryPlanner | None = None,
        projector: _AnswerViewProjector | None = None,
    ) -> None:
        self._catalog_builder = catalog_builder or EvidenceCitationCatalogBuilderV1()
        self._planner = planner or DeterministicDeliveryPlannerV1()
        self._projector = projector or DeterministicAnswerViewProjectorV1()

    def deliver(
        self,
        evidence: GovernedEvidenceBundle,
        analysis: AttachmentTargetedVerifiedAnalysisV1,
        *,
        locale: str,
        timezone: str,
        observed_at: datetime,
    ) -> AttachmentTargetedDeliveryRunResult:
        try:
            resolved_evidence = GovernedEvidenceBundle.model_validate(
                evidence.model_dump(mode="python")
            )
            resolved_analysis = AttachmentTargetedVerifiedAnalysisV1.model_validate(
                analysis.model_dump(mode="python")
            )
        except (ValidationError, ValueError, TypeError):
            return _refused("ATTACHMENT_TARGETED_DELIVERY_INPUT_CONTRACT_INVALID")

        validation_failure = _validate_deliverable_inputs(
            resolved_evidence,
            resolved_analysis,
            locale=locale,
            timezone=timezone,
            observed_at=observed_at,
        )
        if validation_failure is not None:
            return _refused(validation_failure)

        try:
            catalog = self._catalog_builder.build(resolved_evidence)
        except Exception:
            return _refused("ATTACHMENT_TARGETED_DELIVERY_CITATION_CATALOG_FAILED")
        if not _catalog_is_closed(catalog, resolved_evidence):
            return _refused("ATTACHMENT_TARGETED_DELIVERY_CITATION_CATALOG_INVALID")

        snapshot = resolved_analysis.snapshot_result.snapshot
        assert snapshot is not None
        output = resolved_analysis.analysis_output
        fingerprint = {
            "analysis_artifact_ref": resolved_analysis.to_ref().model_dump(mode="json"),
            "evidence_bundle_hash": resolved_evidence.bundle_hash,
            "catalog": catalog.model_dump(mode="json"),
            "locale": locale.strip(),
            "timezone": timezone.strip(),
            "observed_at": observed_at.isoformat(),
        }
        request_hash = canonical_sha256(fingerprint)
        try:
            delivery_request = DeliveryRequestV1(
                delivery_request_id=f"attachment-targeted-delivery-request-{request_hash[:24]}",
                request_ref=output.request_ref,
                surface="chat",
                format="view_model",
                detail_level="standard",
                locale=locale.strip(),
                timezone=timezone.strip(),
                requested_at=observed_at,
            )
            plan_request = DeliveryPlanRequestV1(
                idempotency_key=f"attachment-targeted-delivery:{request_hash}",
                analysis_output=output,
                analysis_output_ref=output.to_ref(),
                delivery_request=delivery_request,
                citation_catalog=catalog,
            )
        except (ValidationError, ValueError, TypeError):
            return _refused("ATTACHMENT_TARGETED_DELIVERY_INPUT_CONTRACT_INVALID")

        try:
            plan_result = self._planner.plan(plan_request, snapshot)
        except Exception:
            return _refused("ATTACHMENT_TARGETED_DELIVERY_PLAN_REJECTED")
        if plan_result.plan is None or plan_result.outcome not in {"planned", "planned_degraded"}:
            return _refused(
                "ATTACHMENT_TARGETED_DELIVERY_PLAN_REJECTED",
                reason_codes=(
                    "ATTACHMENT_TARGETED_DELIVERY_PLAN_REJECTED",
                    *plan_result.reason_codes,
                ),
            )

        try:
            projected_view = self._projector.project(plan_result, output, snapshot, catalog)
            answer_view = _with_targeted_scope_limitation(projected_view, output)
        except Exception:
            return _refused("ATTACHMENT_TARGETED_DELIVERY_PROJECTION_FAILED")
        if not _scope_limitation_is_visible(answer_view):
            return _refused("ATTACHMENT_TARGETED_DELIVERY_SCOPE_LIMITATION_NOT_VISIBLE")

        selected_evidence_ids = set(resolved_analysis.selected_evidence_ids)
        if {item.evidence_id for item in answer_view.citations} != selected_evidence_ids:
            return _refused("ATTACHMENT_TARGETED_DELIVERY_EVIDENCE_REFERENCE_MISMATCH")
        return AttachmentTargetedDeliveryRunResult(
            outcome="delivered_with_limitations",
            answer_view=answer_view,
            plan_result=plan_result,
            citation_catalog=catalog,
            delivery_plan_ref=plan_result.plan.to_ref(),
            failure_code=None,
            reason_codes=tuple(
                dict.fromkeys(
                    (
                        "ATTACHMENT_TARGETED_DELIVERY_COMPLETED_WITH_LIMITATIONS",
                        *plan_result.reason_codes,
                    )
                )
            ),
        )

    def project_refusal(
        self,
        analysis_output: AnalysisOutputEnvelopeV1,
        *,
        locale: str,
        timezone: str,
        observed_at: datetime,
        reason_codes: tuple[str, ...] | None = None,
    ) -> AttachmentTargetedDeliveryRunResult:
        """Project a terminal no-hit/low-confidence result without citations.

        The terminal Analysis output is used only for trusted request/scope
        lineage.  It cannot become evidence, and no attachment text is read.
        """

        try:
            output = AnalysisOutputEnvelopeV1.model_validate(
                analysis_output.model_dump(mode="python")
            )
        except (ValidationError, ValueError, TypeError):
            return _refused("ATTACHMENT_TARGETED_DELIVERY_REFUSAL_INPUT_INVALID")
        terminal_reasons = tuple(dict.fromkeys(reason_codes or output.reason_codes))
        if (
            output.outcome not in {"refused", "not_ready"}
            or not _terminal_retrieval_reason(terminal_reasons)
            or observed_at.tzinfo is None
            or observed_at.utcoffset() is None
            or not locale.strip()
            or not timezone.strip()
            or not output.scope_grant_ref.issued_at
            <= observed_at
            < output.scope_grant_ref.expires_at
        ):
            return _refused("ATTACHMENT_TARGETED_DELIVERY_REFUSAL_INPUT_INVALID")

        failure_code = next(
            reason for reason in terminal_reasons if reason in _TERMINAL_RETRIEVAL_REASONS
        )
        plan = _refusal_plan(
            output,
            locale=locale.strip(),
            timezone=timezone.strip(),
            observed_at=observed_at,
            failure_code=failure_code,
        )
        answer_view = _refusal_view(plan, output, failure_code=failure_code)
        return AttachmentTargetedDeliveryRunResult(
            outcome="refused",
            answer_view=answer_view,
            plan_result=None,
            citation_catalog=None,
            delivery_plan_ref=plan.to_ref(),
            failure_code=failure_code,
            reason_codes=tuple(
                dict.fromkeys(("ATTACHMENT_TARGETED_DELIVERY_REFUSED", *terminal_reasons))
            ),
        )


def _validate_deliverable_inputs(
    evidence: GovernedEvidenceBundle,
    analysis: AttachmentTargetedVerifiedAnalysisV1,
    *,
    locale: str,
    timezone: str,
    observed_at: datetime,
) -> AttachmentTargetedDeliveryFailureCode | None:
    if (
        observed_at.tzinfo is None
        or observed_at.utcoffset() is None
        or not locale.strip()
        or not timezone.strip()
        or observed_at < analysis.created_at
    ):
        return "ATTACHMENT_TARGETED_DELIVERY_TIME_INVALID"
    if not evidence.scope_grant_ref.issued_at <= observed_at < evidence.scope_grant_ref.expires_at:
        return "ATTACHMENT_TARGETED_DELIVERY_SCOPE_GRANT_INACTIVE"

    output = analysis.analysis_output
    snapshot = analysis.snapshot_result.snapshot
    assert snapshot is not None
    if (
        output.request_ref != evidence.request_ref
        or output.plan_ref != evidence.plan_ref
        or output.scope_grant_ref != evidence.scope_grant_ref
        or output.runtime_ref != evidence.runtime_ref
        or snapshot.evidence_bundle_ref
        != ArtifactRef(
            artifact_id=evidence.bundle_id,
            revision=evidence.revision,
            artifact_hash=evidence.bundle_hash,
        )
    ):
        return "ATTACHMENT_TARGETED_DELIVERY_ANALYSIS_LINEAGE_MISMATCH"

    requested_refs = tuple(analysis.requested_attachment_refs)
    required_refs = {
        subject_ref
        for requirement in evidence.requirements
        for subject_ref in requirement.subject_refs
    }
    if required_refs != set(requested_refs):
        return "ATTACHMENT_TARGETED_DELIVERY_REQUESTED_UNIVERSE_MISMATCH"

    bundle_items = {item.evidence_id: item for item in evidence.items}
    selected_items = {
        evidence_id: bundle_items[evidence_id]
        for evidence_id in analysis.selected_evidence_ids
        if evidence_id in bundle_items
    }
    if set(selected_items) != set(analysis.selected_evidence_ids):
        return "ATTACHMENT_TARGETED_DELIVERY_EVIDENCE_REFERENCE_MISMATCH"
    for item in evidence.items:
        content = item.candidate.content
        if (
            not isinstance(content, AttachmentRetrievedChunkSupportContentV1)
            or item.candidate.candidate_kind != "attachment_retrieved_chunk_support"
            or item.candidate.subject_refs != requested_refs
            or content.retrieval_scope_attachment_refs != requested_refs
            or content.attachment_ref not in requested_refs
            or any(
                source.source_kind != "temporary_attachment" for source in item.candidate.provenance
            )
        ):
            return "ATTACHMENT_TARGETED_DELIVERY_EVIDENCE_NOT_TARGETED"

    selected_hit_refs = {
        item.candidate.content.attachment_ref
        for item in selected_items.values()
        if isinstance(item.candidate.content, AttachmentRetrievedChunkSupportContentV1)
    }
    if selected_hit_refs != set(analysis.hit_attachment_refs):
        return "ATTACHMENT_TARGETED_DELIVERY_HIT_SUBSET_MISMATCH"
    snapshot_refs = {reference.evidence_id: reference for reference in snapshot.evidence_refs}
    if set(snapshot_refs) != set(analysis.selected_evidence_ids) or any(
        snapshot_refs[evidence_id].evidence_hash != selected_items[evidence_id].evidence_hash
        for evidence_id in selected_items
    ):
        return "ATTACHMENT_TARGETED_DELIVERY_EVIDENCE_REFERENCE_MISMATCH"
    return None


def _catalog_is_closed(catalog: CitationCatalogV1, evidence: GovernedEvidenceBundle) -> bool:
    return (
        catalog.evidence_bundle_ref
        == ArtifactRef(
            artifact_id=evidence.bundle_id,
            revision=evidence.revision,
            artifact_hash=evidence.bundle_hash,
        )
        and {item.evidence_id for item in catalog.items}
        == {item.evidence_id for item in evidence.items}
        and all(item.source_type == "temporary_attachment" for item in catalog.items)
    )


def _with_targeted_scope_limitation(
    view: AnswerViewModelV1,
    output: AnalysisOutputEnvelopeV1,
) -> AnswerViewModelV1:
    limitation_ids = {
        item.limitation_id
        for item in output.limitations
        if item.message == ATTACHMENT_TARGETED_SCOPE_LIMITATION_CODE
        or item.code == ATTACHMENT_TARGETED_SCOPE_LIMITATION_CODE
    }
    if not limitation_ids:
        raise ValueError("targeted scope limitation is absent from Analysis output")
    blocks = tuple(
        block.model_copy(
            update={
                "items": tuple(
                    LimitationItemV1(
                        limitation_id=item.limitation_id,
                        code=item.code,
                        message=(
                            ATTACHMENT_TARGETED_SCOPE_LIMITATION_MESSAGE
                            if item.limitation_id in limitation_ids
                            else item.message
                        ),
                        severity=item.severity,
                    )
                    for item in block.items
                )
            }
        )
        if isinstance(block, LimitationsBlockV1)
        else block
        for block in view.blocks
    )
    return AnswerViewModelV1.create(
        **view.model_dump(
            mode="python",
            exclude={"schema_version", "content_hash", "blocks", "reason_codes"},
        ),
        blocks=blocks,
        reason_codes=tuple(
            dict.fromkeys(("ATTACHMENT_TARGETED_SCOPE_LIMITATION_VISIBLE", *view.reason_codes))
        ),
    )


def _scope_limitation_is_visible(view: AnswerViewModelV1) -> bool:
    return any(
        item.message == ATTACHMENT_TARGETED_SCOPE_LIMITATION_MESSAGE
        for block in view.blocks
        if isinstance(block, LimitationsBlockV1)
        for item in block.items
    )


def _terminal_retrieval_reason(reason_codes: tuple[str, ...]) -> bool:
    return any(reason in _TERMINAL_RETRIEVAL_REASONS for reason in reason_codes)


def _refusal_plan(
    output: AnalysisOutputEnvelopeV1,
    *,
    locale: str,
    timezone: str,
    observed_at: datetime,
    failure_code: str,
) -> DeliveryPlanV1:
    fingerprint = canonical_sha256(
        {
            "analysis_output_ref": output.to_ref().model_dump(mode="json"),
            "locale": locale,
            "timezone": timezone,
            "observed_at": observed_at.isoformat(),
            "failure_code": failure_code,
        }
    )
    return DeliveryPlanV1.create(
        delivery_plan_id=f"attachment-targeted-refusal-plan-{fingerprint[:24]}",
        analysis_output_ref=output.to_ref(),
        analysis_output_hash=output.content_hash,
        request_ref=output.request_ref,
        surface="chat",
        format="view_model",
        detail_level="standard",
        locale=locale,
        timezone=timezone,
        sections=(
            DeliverySectionSpecV1(
                section_id=f"attachment-targeted-refusal-{failure_code.lower()}",
                kind="refusal",
                label_key="delivery.refusal",
                order=0,
                binding=ContentBindingV1(),
                options=RefusalOptionsV1(recoverable=True),
            ),
        ),
        citation_ids=(),
        created_at=observed_at,
    )


def _refusal_view(
    plan: DeliveryPlanV1,
    output: AnalysisOutputEnvelopeV1,
    *,
    failure_code: AttachmentTargetedDeliveryFailureCode,
) -> AnswerViewModelV1:
    low_confidence = failure_code == "ATTACHMENT_TARGETED_LOW_CONFIDENCE"
    title = "检索结果置信度不足" if low_confidence else "未找到可确认的相关内容"
    message = (
        "当前召回片段不足以可靠回答该问题，请提供更具体的条款、页码、标题或关键词。"
        if low_confidence
        else "在当前附件范围内未找到可确认的相关片段，请提供更具体的条款、页码、标题或关键词。"
    )
    reason_codes = ("ATTACHMENT_TARGETED_DELIVERY_REFUSED", failure_code)
    return AnswerViewModelV1.create(
        view_model_id=f"attachment-targeted-refusal-view-{canonical_sha256({'plan': plan.to_ref().model_dump(mode='json'), 'reason': failure_code})[:24]}",
        delivery_plan_ref=plan.to_ref(),
        request_id=plan.request_ref.request_id,
        trace_id=plan.request_ref.trace_id,
        status="refused",
        locale=plan.locale,
        timezone=plan.timezone,
        blocks=(
            RefusalBlockV1(
                block_id=f"attachment-targeted-refusal-block-{failure_code.lower()}",
                label="定向检索",
                order=0,
                binding=ContentBindingV1(),
                title=title,
                message=message,
                reason_code=failure_code,
                recoverable=True,
                suggested_actions=("请提供更具体的条款、页码、标题或关键词。",),
            ),
        ),
        citations=(),
        reason_codes=reason_codes,
        created_at=plan.created_at,
    )


def _refused(
    failure_code: AttachmentTargetedDeliveryFailureCode,
    *,
    reason_codes: tuple[str, ...] | None = None,
) -> AttachmentTargetedDeliveryRunResult:
    return AttachmentTargetedDeliveryRunResult(
        outcome="refused",
        answer_view=None,
        plan_result=None,
        citation_catalog=None,
        delivery_plan_ref=None,
        failure_code=failure_code,
        reason_codes=reason_codes or (failure_code,),
    )


__all__ = [
    "ATTACHMENT_TARGETED_SCOPE_LIMITATION_CODE",
    "ATTACHMENT_TARGETED_SCOPE_LIMITATION_MESSAGE",
    "AttachmentTargetedDeliveryCoordinator",
    "AttachmentTargetedDeliveryFailureCode",
    "AttachmentTargetedDeliveryOutcome",
    "AttachmentTargetedDeliveryRunResult",
]
