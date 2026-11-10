"""Deterministic Delivery coordinator for verified temporary attachments."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import logging
import traceback
from typing import Literal, Protocol

from pydantic import ValidationError

from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.delivery.delivery_planner_v1 import (
    DeterministicDeliveryPlannerV1,
    is_non_material_attachment_limitation,
)
from app.application.evidence.evidence_citation_catalog_v1 import EvidenceCitationCatalogBuilderV1
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.attachment_document_template import (
    ATTACHMENT_TEMPLATE_VERSION,
    ATTACHMENT_OUTPUT_POLICY_VERSION,
    ATTACHMENT_OUTPUT_POLICY_REVISION,
)
from app.domain.agent_run.attachment_analysis_draft import (
    ATTACHMENT_CITATION_SCOPE_INFO,
    ATTACHMENT_SELECTED_RANGE_ONLY,
)
from app.domain.agent_run.attachment_request_coverage import citation_scope_is_informational
from app.domain.agent_run.attachment_full_text_analysis import (
    AttachmentFullTextVerifiedAnalysisV1,
)
from app.domain.agent_run.delivery_v1 import (
    CitationCatalogV1,
    DeliveryPlanRequestV1,
    DeliveryPlanResultV1,
    DeliveryRequestV1,
)
from app.domain.agent_run.evidence import GovernedEvidenceBundle
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.evidence.candidates import AttachmentChunkSupportContentV1
from app.domain.query_routing.hashing import canonical_sha256


AttachmentFullTextDeliveryOutcome = Literal[
    "delivered",
    "delivered_with_limitations",
    "refused",
]

_logger = logging.getLogger(__name__)


def presented_attachment_claim_ids(view) -> set[str]:
    return {
        claim_id
        for block in view.blocks
        if block.kind in {"summary", "key_findings", "data_table"}
        for claim_id in block.binding.claim_ids
    }


AttachmentFullTextDeliveryFailureCode = Literal[
    "ATTACHMENT_DELIVERY_INPUT_CONTRACT_INVALID",
    "ATTACHMENT_DELIVERY_TIME_INVALID",
    "ATTACHMENT_DELIVERY_SCOPE_GRANT_INACTIVE",
    "ATTACHMENT_DELIVERY_ANALYSIS_LINEAGE_MISMATCH",
    "ATTACHMENT_DELIVERY_EVIDENCE_NOT_ATTACHMENT",
    "ATTACHMENT_DELIVERY_ATTACHMENT_SCOPE_MISMATCH",
    "ATTACHMENT_DELIVERY_EVIDENCE_REFERENCE_MISMATCH",
    "ATTACHMENT_DELIVERY_CITATION_CATALOG_FAILED",
    "ATTACHMENT_DELIVERY_CITATION_CATALOG_INVALID",
    "ATTACHMENT_DELIVERY_PLAN_REJECTED",
    "ATTACHMENT_DELIVERY_PROJECTION_FAILED",
    "ATTACHMENT_DELIVERY_LIMITATION_NOT_VISIBLE",
    "ATTACHMENT_DELIVERY_REQUIREMENT_NOT_PRESENTED",
]


class _CitationCatalogBuilder(Protocol):
    def build(self, bundle: GovernedEvidenceBundle) -> CitationCatalogV1: ...


class _DeliveryPlanner(Protocol):
    def plan(
        self,
        request: DeliveryPlanRequestV1,
        snapshot,
    ) -> DeliveryPlanResultV1: ...


class _AnswerViewProjector(Protocol):
    def project(
        self,
        result: DeliveryPlanResultV1,
        analysis_output,
        snapshot,
        citation_catalog: CitationCatalogV1,
    ) -> AnswerViewModelV1: ...


@dataclass(frozen=True)
class AttachmentFullTextDeliveryRunResult:
    outcome: AttachmentFullTextDeliveryOutcome
    answer_view: AnswerViewModelV1 | None
    plan_result: DeliveryPlanResultV1 | None
    citation_catalog: CitationCatalogV1 | None
    failure_code: AttachmentFullTextDeliveryFailureCode | None
    reason_codes: tuple[str, ...]

    def __post_init__(self) -> None:
        delivered = self.outcome in {"delivered", "delivered_with_limitations"}
        artifacts_present = (
            self.answer_view is not None
            and self.plan_result is not None
            and self.plan_result.plan is not None
            and self.citation_catalog is not None
        )
        if delivered != artifacts_present:
            raise ValueError("delivered attachment result requires complete Delivery artifacts")
        if delivered == (self.failure_code is not None):
            raise ValueError("only refused attachment Delivery may carry a failure code")
        if not self.reason_codes:
            raise ValueError("attachment Delivery result requires a stable reason code")


class AttachmentFullTextDeliveryCoordinator:
    """Project a closed attachment Analysis artifact through the standard Delivery path.

    The coordinator is deliberately IO-free. It receives admitted Evidence and
    a verified Analysis artifact, creates only the public citation catalog, and
    never reopens the temporary attachment store or invokes a model.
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
        analysis: AttachmentFullTextVerifiedAnalysisV1,
        *,
        locale: str,
        timezone: str,
        observed_at: datetime,
    ) -> AttachmentFullTextDeliveryRunResult:
        try:
            resolved_evidence = GovernedEvidenceBundle.model_validate(
                evidence.model_dump(mode="python")
            )
            resolved_analysis = AttachmentFullTextVerifiedAnalysisV1.model_validate(
                analysis.model_dump(mode="python")
            )
        except (ValidationError, ValueError, TypeError):
            return _refused("ATTACHMENT_DELIVERY_INPUT_CONTRACT_INVALID")

        validation_failure = _validate_inputs(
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
            return _refused("ATTACHMENT_DELIVERY_CITATION_CATALOG_FAILED")
        if not _catalog_is_closed(catalog, resolved_evidence):
            return _refused("ATTACHMENT_DELIVERY_CITATION_CATALOG_INVALID")

        snapshot = resolved_analysis.snapshot_result.snapshot
        assert snapshot is not None
        output = resolved_analysis.analysis_output
        fingerprint = {
            "analysis_artifact_ref": resolved_analysis.to_ref().model_dump(mode="json"),
            "evidence_bundle_hash": resolved_evidence.bundle_hash,
            "catalog": catalog.model_dump(mode="json"),
            "locale": locale.strip(),
            "timezone": timezone.strip(),
            "template_version": ATTACHMENT_TEMPLATE_VERSION,
            "output_policy": ATTACHMENT_OUTPUT_POLICY_VERSION,
            "output_policy_revision": ATTACHMENT_OUTPUT_POLICY_REVISION,
        }
        request_hash = canonical_sha256(fingerprint)
        try:
            delivery_request = DeliveryRequestV1(
                delivery_request_id=f"attachment-delivery-request-{request_hash[:24]}",
                request_ref=output.request_ref,
                surface="chat",
                format="view_model",
                detail_level="standard",
                max_inline_blocks=32,
                locale=locale.strip(),
                timezone=timezone.strip(),
                requested_at=resolved_analysis.created_at,
            )
            plan_request = DeliveryPlanRequestV1(
                idempotency_key=f"attachment-delivery:{request_hash}",
                analysis_output=output,
                analysis_output_ref=output.to_ref(),
                delivery_request=delivery_request,
                citation_catalog=catalog,
            )
        except (ValidationError, ValueError, TypeError):
            return _refused("ATTACHMENT_DELIVERY_INPUT_CONTRACT_INVALID")

        try:
            plan_result = self._planner.plan(plan_request, snapshot)
        except Exception:
            return _refused("ATTACHMENT_DELIVERY_PLAN_REJECTED")
        if plan_result.plan is None or plan_result.outcome not in {
            "planned",
            "planned_degraded",
        }:
            return _refused(
                "ATTACHMENT_DELIVERY_PLAN_REJECTED",
                reason_codes=(
                    "ATTACHMENT_DELIVERY_PLAN_REJECTED",
                    *plan_result.reason_codes,
                ),
            )

        try:
            answer_view = self._projector.project(
                plan_result,
                output,
                snapshot,
                catalog,
            )
        except Exception as exc:
            # Pydantic messages/inputs and arbitrary exception text may contain
            # document bodies. Record only bounded structural diagnostics.
            issues = (
                tuple(
                    (
                        item["type"],
                        tuple(
                            part
                            if isinstance(part, int)
                            else (
                                part
                                if part
                                in {
                                    "blocks",
                                    "items",
                                    "text",
                                    "body",
                                    "citations",
                                    "citation_ids",
                                    "evidence_ids",
                                    "binding",
                                    "claim_ids",
                                    "reason_codes",
                                    "label",
                                    "preview_text",
                                    "content_hash",
                                    "order",
                                    "status",
                                }
                                else "field"
                            )
                            for part in item["loc"]
                        ),
                    )
                    for item in exc.errors(
                        include_url=False, include_context=False, include_input=False
                    )[:8]
                )
                if isinstance(exc, ValidationError)
                else ()
            )
            frames = tuple(
                (frame.name, frame.lineno) for frame in traceback.extract_tb(exc.__traceback__)[-6:]
            )
            _logger.error(
                "attachment Delivery projection failed request_id=%s exception_type=%s issues=%s frames=%s",
                output.request_ref.request_id,
                type(exc).__name__,
                issues,
                frames,
            )
            return _refused("ATTACHMENT_DELIVERY_PROJECTION_FAILED")

        if resolved_analysis.request_coverage is not None:
            verified_ids = {claim.claim_id for claim in snapshot.verified_claims}
            presented_ids = presented_attachment_claim_ids(answer_view)
            if any(
                item.responds
                and set(item.claim_ids) <= verified_ids
                and (
                    not set(item.claim_ids) <= presented_ids
                    or any(
                        "".join(quote.text.split())
                        not in "".join(
                            "".join(text.split())
                            for block in answer_view.blocks
                            if quote.claim_id in block.binding.claim_ids
                            for text in _presented_answer_texts(block, quote.claim_id)
                        )
                        for quote in (
                            *(
                                q
                                for comparison in item.comparisons
                                for q in comparison.answer_quotes
                            ),
                            *(q for q in (item.uncertainty, item.resolution) if q is not None),
                        )
                    )
                )
                for item in resolved_analysis.request_coverage.items
            ):
                return _refused("ATTACHMENT_DELIVERY_REQUIREMENT_NOT_PRESENTED")

        material_limitations = tuple(
            item for item in output.limitations if not is_non_material_attachment_limitation(item)
        )
        if material_limitations and not any(
            block.kind == "limitations" for block in answer_view.blocks
        ):
            return _refused("ATTACHMENT_DELIVERY_LIMITATION_NOT_VISIBLE")

        citation_note_only = bool(material_limitations) and all(
            item.code == ATTACHMENT_CITATION_SCOPE_INFO for item in material_limitations
        )
        limited = plan_result.outcome == "planned_degraded" or (
            output.outcome == "deliverable_with_limitations" and not citation_note_only
        )
        return AttachmentFullTextDeliveryRunResult(
            outcome="delivered_with_limitations" if limited else "delivered",
            answer_view=answer_view,
            plan_result=plan_result,
            citation_catalog=catalog,
            failure_code=None,
            reason_codes=tuple(
                dict.fromkeys(
                    (
                        "ATTACHMENT_DELIVERY_COMPLETED_WITH_LIMITATIONS"
                        if limited
                        else "ATTACHMENT_DELIVERY_COMPLETED",
                        *plan_result.reason_codes,
                    )
                )
            ),
        )


def _validate_inputs(
    evidence: GovernedEvidenceBundle,
    analysis: AttachmentFullTextVerifiedAnalysisV1,
    *,
    locale: str,
    timezone: str,
    observed_at: datetime,
) -> AttachmentFullTextDeliveryFailureCode | None:
    if (
        observed_at.tzinfo is None
        or observed_at.utcoffset() is None
        or not locale.strip()
        or not timezone.strip()
        or observed_at < analysis.created_at
    ):
        return "ATTACHMENT_DELIVERY_TIME_INVALID"

    output = analysis.analysis_output
    grant = evidence.scope_grant_ref
    if not grant.issued_at <= observed_at < grant.expires_at:
        return "ATTACHMENT_DELIVERY_SCOPE_GRANT_INACTIVE"
    if (
        not evidence.requirements
        or not evidence.items
        or any(item.evidence_kind != "temporary_attachment" for item in evidence.requirements)
        or any(
            not isinstance(item.candidate.content, AttachmentChunkSupportContentV1)
            or item.candidate.candidate_kind != "attachment_chunk_support"
            or item.candidate.requirement_binding.evidence_kind != "temporary_attachment"
            or any(
                source.source_kind != "temporary_attachment" for source in item.candidate.provenance
            )
            for item in evidence.items
        )
    ):
        return "ATTACHMENT_DELIVERY_EVIDENCE_NOT_ATTACHMENT"

    if (
        output.request_ref != evidence.request_ref
        or output.plan_ref != evidence.plan_ref
        or output.scope_grant_ref != evidence.scope_grant_ref
        or output.runtime_ref != evidence.runtime_ref
    ):
        return "ATTACHMENT_DELIVERY_ANALYSIS_LINEAGE_MISMATCH"

    snapshot = analysis.snapshot_result.snapshot
    assert snapshot is not None
    expected_bundle_ref = ArtifactRef(
        artifact_id=evidence.bundle_id,
        revision=evidence.revision,
        artifact_hash=evidence.bundle_hash,
    )
    if snapshot.evidence_bundle_ref != expected_bundle_ref:
        return "ATTACHMENT_DELIVERY_ANALYSIS_LINEAGE_MISMATCH"

    authorized_refs = set(analysis.attachment_refs)
    required_refs = {
        subject_ref
        for requirement in evidence.requirements
        for subject_ref in requirement.subject_refs
    }
    content_refs = {
        item.candidate.content.attachment_ref
        for item in evidence.items
        if isinstance(item.candidate.content, AttachmentChunkSupportContentV1)
    }
    if (
        required_refs != authorized_refs
        or content_refs != authorized_refs
        or any(not set(item.candidate.subject_refs) <= authorized_refs for item in evidence.items)
    ):
        return "ATTACHMENT_DELIVERY_ATTACHMENT_SCOPE_MISMATCH"

    bundle_items = {item.evidence_id: item for item in evidence.items}
    snapshot_refs = {reference.evidence_id: reference for reference in snapshot.evidence_refs}
    if set(snapshot_refs) < set(bundle_items):
        scope_code = ATTACHMENT_SELECTED_RANGE_ONLY
        if ATTACHMENT_CITATION_SCOPE_INFO in snapshot.limitations:
            if not citation_scope_is_informational(
                evidence,
                analysis.request_coverage,
                {claim.claim_id for claim in snapshot.verified_claims},
                snapshot.rejected_claims,
            ):
                return "ATTACHMENT_DELIVERY_EVIDENCE_REFERENCE_MISMATCH"
            scope_code = ATTACHMENT_CITATION_SCOPE_INFO
        if scope_code not in snapshot.limitations or not any(
            item.code == scope_code for item in output.limitations
        ):
            return "ATTACHMENT_DELIVERY_EVIDENCE_REFERENCE_MISMATCH"
    # A verified answer may cite a bounded selection of this same governed
    # bundle. Keep identity/hash/requirement closure for every selected item.
    if (
        not snapshot_refs
        or not set(snapshot_refs) <= set(bundle_items)
        or any(
            (item := bundle_items.get(reference.evidence_id)) is None
            or item.evidence_hash != reference.evidence_hash
            or item.candidate.requirement_binding.requirement_id != reference.requirement_id
            for reference in snapshot.evidence_refs
        )
    ):
        return "ATTACHMENT_DELIVERY_EVIDENCE_REFERENCE_MISMATCH"
    return None


def _catalog_is_closed(
    catalog: CitationCatalogV1,
    evidence: GovernedEvidenceBundle,
) -> bool:
    expected_ref = ArtifactRef(
        artifact_id=evidence.bundle_id,
        revision=evidence.revision,
        artifact_hash=evidence.bundle_hash,
    )
    evidence_ids = {item.evidence_id for item in evidence.items}
    return (
        catalog.evidence_bundle_ref == expected_ref
        and {item.evidence_id for item in catalog.items} == evidence_ids
        and all(item.source_type == "temporary_attachment" for item in catalog.items)
    )


def _presented_answer_texts(block, claim_id: str) -> tuple[str, ...]:
    if block.kind == "summary":
        return (block.body,)
    if block.kind == "key_findings":
        return tuple(item.text for item in block.items if item.claim_id == claim_id)
    if block.kind == "data_table":
        return tuple(
            cell.formatted_value
            for row in block.rows
            for cell in row.cells
            if cell.formatted_value is not None
        )
    return ()


def _refused(
    failure_code: AttachmentFullTextDeliveryFailureCode,
    *,
    reason_codes: tuple[str, ...] | None = None,
) -> AttachmentFullTextDeliveryRunResult:
    return AttachmentFullTextDeliveryRunResult(
        outcome="refused",
        answer_view=None,
        plan_result=None,
        citation_catalog=None,
        failure_code=failure_code,
        reason_codes=reason_codes or (failure_code,),
    )
