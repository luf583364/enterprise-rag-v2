"""Analysis-stage coordinator for admitted temporary-attachment Evidence."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from app.application.analysis.analysis_handoff_service import AnalysisHandoffServiceV2
from app.application.analysis.analysis_output_adapter_v1 import AnalysisOutputAdapterV1
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.domain.agent_run.verified_section import VerifiedSectionConsumerFactory
from app.application.analysis.structural_analysis_strategy import StructuralAnalysisStrategy
from app.application.analysis.verified_snapshot_builder_v2 import VerifiedSnapshotBuilderV2
from app.domain.agent_run.analysis_candidates import AnalysisCandidateSetV1
from app.domain.agent_run.attachment_document_proposal import (
    AttachmentDocumentStrategyPort,
    verified_attachment_record_views,
)
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV2
from app.domain.agent_run.analysis_output import AnalysisOutputEnvelopeV1
from app.domain.agent_run.analysis_strategy_ports import (
    AnalysisStrategyPort,
    CalculationVerifierPort,
)
from app.domain.agent_run.analysis_verification import (
    AnalysisSnapshotBuildResultV2,
    AnalysisVerificationResultV2,
)
from app.domain.agent_run.attachment_full_text_analysis import (
    AttachmentFullTextVerifiedAnalysisV1,
)
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.evidence.candidates import AttachmentChunkSupportContentV1
from app.domain.query_routing.hashing import canonical_sha256

logger = logging.getLogger(__name__)


def attachment_verification_deadline(started_ns, analysis_input, produced_at, *, published_limits):
    # Keep the real authorization expiry; legacy completion also has its own
    # configured Analysis time allowance.
    scope_ns = int((analysis_input.scope_grant_ref.expires_at - produced_at).total_seconds() * 1e9)
    return started_ns + (
        scope_ns
        if published_limits
        else min(scope_ns, analysis_input.budget.max_duration_ms * 1_000_000)
    )


@dataclass(frozen=True)
class AttachmentFullTextAnalysisRunResult:
    outcome: Literal["verified", "not_ready", "refused"]
    artifact: AttachmentFullTextVerifiedAnalysisV1 | None
    analysis_output: AnalysisOutputEnvelopeV1 | None
    reason_codes: tuple[str, ...]


class AttachmentFullTextAnalysisCoordinator:
    """Reuse the standard handoff/candidate/verifier/Snapshot/output sequence."""

    def __init__(
        self,
        *,
        handoff_service: AnalysisHandoffServiceV2 | None = None,
        strategy: AnalysisStrategyPort | None = None,
        verifier: ClaimVerifierV2 | None = None,
        snapshot_builder: VerifiedSnapshotBuilderV2 | None = None,
        output_adapter: AnalysisOutputAdapterV1 | None = None,
        monotonic_clock_ns: Callable[[], int] = time.monotonic_ns,
        section_consumer_factory: VerifiedSectionConsumerFactory | None = None,
        published_verification_limits: bool = False,
    ) -> None:
        self._handoff_service = handoff_service or AnalysisHandoffServiceV2()
        self._strategy = strategy or StructuralAnalysisStrategy()
        self._verifier = verifier or ClaimVerifierV2()
        self._snapshot_builder = snapshot_builder or VerifiedSnapshotBuilderV2()
        self._output_adapter = output_adapter or AnalysisOutputAdapterV1()
        self._clock = monotonic_clock_ns
        self._section_consumer_factory = section_consumer_factory
        self._published_verification_limits = published_verification_limits

    def analyze(
        self,
        request: AnalysisHandoffRequestV2,
        *,
        produced_at: datetime,
        strategy: AnalysisStrategyPort | None = None,
        calculation_verifier: CalculationVerifierPort | None = None,
    ) -> AttachmentFullTextAnalysisRunResult:
        started_ns = self._clock()
        attachment_refs = _validate_attachment_request(request)
        if produced_at.tzinfo is None or produced_at.utcoffset() is None:
            raise ValueError("attachment Analysis produced_at must be timezone-aware")
        if produced_at < request.handoff_at:
            raise ValueError("attachment Analysis cannot predate its handoff")
        if produced_at >= request.evidence.scope_grant_ref.expires_at:
            raise ValueError("attachment Analysis requires an active ScopeGrant")

        handoff = self._handoff_service.prepare(request)
        if handoff.analysis_input is None:
            return AttachmentFullTextAnalysisRunResult(
                outcome="not_ready" if handoff.decision.outcome == "not_ready" else "refused",
                artifact=None,
                analysis_output=None,
                reason_codes=handoff.decision.reason_codes,
            )

        analysis_input = handoff.analysis_input
        strategy = strategy or self._strategy
        document_proposal = (
            strategy.propose_document(analysis_input)
            if isinstance(strategy, AttachmentDocumentStrategyPort)
            else None
        )
        candidates = (
            document_proposal.candidates if document_proposal else strategy.propose(analysis_input)
        )
        verifier = (
            ClaimVerifierV2(calculation_verifier=calculation_verifier)
            if calculation_verifier
            else self._verifier
        )
        verification = verifier.verify(
            analysis_input,
            candidates,
            attachment_records=document_proposal.records if document_proposal else (),
            require_request_coverage=(
                candidates.strategy_ref.strategy_kind == "model_proposed_attachment_semantics"
            ),
            deadline_ns=attachment_verification_deadline(
                started_ns,
                analysis_input,
                produced_at,
                published_limits=self._published_verification_limits,
            ),
            # A document's overview, tables and findings share one reading order;
            # verification completion order is not a partial document layout.
            section_consumer=(
                self._section_consumer_factory(analysis_input)
                if self._section_consumer_factory and document_proposal is None
                else None
            ),
        )
        if verification.rejected_claims:
            logger.warning(
                "attachment analysis candidates rejected request_id=%s rejected_count=%s reasons=%s",
                analysis_input.request_ref.request_id,
                len(verification.rejected_claims),
                tuple((item.claim_id, item.reason_code) for item in verification.rejected_claims),
                extra={"request_id": analysis_input.request_ref.request_id},
            )
        snapshot_result = self._snapshot_builder.build(analysis_input, verification)
        analysis_output = self._output_adapter.adapt(
            handoff,
            snapshot_result,
            verified_data_views=verified_attachment_record_views(document_proposal, verification)
            if document_proposal
            else (),
            produced_at=produced_at,
        )
        if snapshot_result.outcome != "built":
            return AttachmentFullTextAnalysisRunResult(
                outcome="not_ready" if snapshot_result.outcome == "not_ready" else "refused",
                artifact=None,
                analysis_output=analysis_output,
                reason_codes=_non_deliverable_reason_codes(
                    candidate_reason_codes=candidates.reason_codes,
                    snapshot_reason_codes=snapshot_result.reason_codes,
                    verification_reason_codes=verification.reason_codes,
                    rejected_claim_reason_codes=tuple(
                        item.reason_code for item in verification.rejected_claims
                    ),
                ),
            )

        artifact = _build_artifact(
            analysis_input_id=analysis_input.analysis_input_id,
            analysis_input_hash=analysis_input.analysis_input_hash,
            candidates=candidates,
            verification=verification,
            snapshot_result=snapshot_result,
            analysis_output=analysis_output,
            attachment_refs=attachment_refs,
            created_at=produced_at,
        )
        return AttachmentFullTextAnalysisRunResult(
            outcome="verified",
            artifact=artifact,
            analysis_output=analysis_output,
            reason_codes=analysis_output.reason_codes,
        )


def _validate_attachment_request(request: AnalysisHandoffRequestV2) -> tuple[str, ...]:
    if request.directive.analysis_kind != "document_analysis":
        raise ValueError("attachment Analysis requires document_analysis")
    requirements = tuple(
        requirement
        for requirement in request.evidence.requirements
        if requirement.evidence_kind == "temporary_attachment"
    )
    if len(requirements) != len(request.evidence.requirements) or not requirements:
        raise ValueError("attachment Analysis accepts only temporary_attachment requirements")
    attachment_refs = tuple(
        dict.fromkeys(
            subject_ref for requirement in requirements for subject_ref in requirement.subject_refs
        )
    )
    if not attachment_refs or set(request.directive.subject_refs) != set(attachment_refs):
        raise ValueError("attachment Analysis subject closure mismatch")
    if any(
        not isinstance(item.candidate.content, AttachmentChunkSupportContentV1)
        or not set(item.candidate.subject_refs) <= set(attachment_refs)
        for item in request.evidence.items
    ):
        raise ValueError("attachment Analysis accepts only attachment chunk Evidence")
    return attachment_refs


def _non_deliverable_reason_codes(
    *,
    candidate_reason_codes: tuple[str, ...],
    snapshot_reason_codes: tuple[str, ...],
    verification_reason_codes: tuple[str, ...],
    rejected_claim_reason_codes: tuple[str, ...],
) -> tuple[str, ...]:
    """Retain the Analysis rejection cause beside its Snapshot projection.

    Candidate, rejected-claim, Verification and Snapshot codes are all safe,
    typed values. Keeping the deepest cause first lets traces distinguish a
    transient provider failure from a legitimate evidence/scope refusal
    without exposing attachment content.
    """

    return tuple(
        dict.fromkeys(
            (
                *candidate_reason_codes,
                *rejected_claim_reason_codes,
                *verification_reason_codes,
                *snapshot_reason_codes,
            )
        )
    )


def _build_artifact(
    *,
    analysis_input_id: str,
    analysis_input_hash: str,
    candidates: AnalysisCandidateSetV1,
    verification: AnalysisVerificationResultV2,
    snapshot_result: AnalysisSnapshotBuildResultV2,
    analysis_output: AnalysisOutputEnvelopeV1,
    attachment_refs: tuple[str, ...],
    created_at: datetime,
) -> AttachmentFullTextVerifiedAnalysisV1:
    analysis_input_ref = ArtifactRef(
        artifact_id=analysis_input_id,
        revision=1,
        artifact_hash=analysis_input_hash,
    )
    candidate_set_ref = ArtifactRef(
        artifact_id=candidates.candidate_set_id,
        revision=1,
        artifact_hash=candidates.candidate_set_hash,
    )
    verification_result_ref = ArtifactRef(
        artifact_id=verification.verification_result_id,
        revision=1,
        artifact_hash=verification.verification_result_hash,
    )
    identity = {
        "analysis_input_ref": analysis_input_ref.model_dump(mode="json"),
        "candidate_set_ref": candidate_set_ref.model_dump(mode="json"),
        "verification_result_ref": verification_result_ref.model_dump(mode="json"),
        "analysis_output_ref": analysis_output.to_ref().model_dump(mode="json"),
        "attachment_refs": attachment_refs,
    }
    return AttachmentFullTextVerifiedAnalysisV1(
        analysis_artifact_id=(f"attachment-full-text-analysis-{canonical_sha256(identity)[:24]}"),
        analysis_input_ref=analysis_input_ref,
        candidate_set_ref=candidate_set_ref,
        verification_result_ref=verification_result_ref,
        snapshot_result=snapshot_result,
        request_coverage=verification.request_coverage,
        analysis_output=analysis_output,
        attachment_refs=attachment_refs,
        created_at=created_at,
    )
