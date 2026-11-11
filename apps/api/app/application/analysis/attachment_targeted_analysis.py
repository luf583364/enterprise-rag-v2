"""Analysis coordinator for exact-scope targeted attachment retrieval."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from app.application.analysis.analysis_handoff_service import AnalysisHandoffServiceV2
from app.application.analysis.analysis_output_adapter_v1 import AnalysisOutputAdapterV1
from app.application.analysis.attachment_targeted_analysis_strategy import (
    AttachmentTargetedAnalysisStrategy,
)
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.analysis.attachment_full_text_analysis import attachment_verification_deadline
from app.domain.agent_run.verified_section import VerifiedSectionConsumerFactory
from app.application.analysis.verified_snapshot_builder_v2 import VerifiedSnapshotBuilderV2
from app.domain.agent_run.analysis_candidates import AnalysisCandidateSetV1
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV2
from app.domain.agent_run.analysis_output import AnalysisOutputEnvelopeV1
from app.domain.agent_run.analysis_strategy_ports import AnalysisStrategyPort
from app.domain.agent_run.analysis_verification import (
    AnalysisSnapshotBuildResultV2,
    AnalysisVerificationResultV2,
)
from app.domain.agent_run.attachment_targeted_analysis import AttachmentTargetedVerifiedAnalysisV1
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.evidence.candidates import AttachmentRetrievedChunkSupportContentV1
from app.domain.query_routing.hashing import canonical_sha256


@dataclass(frozen=True)
class AttachmentTargetedAnalysisRunResult:
    outcome: Literal["verified", "not_ready", "refused"]
    artifact: AttachmentTargetedVerifiedAnalysisV1 | None
    analysis_output: AnalysisOutputEnvelopeV1 | None
    reason_codes: tuple[str, ...]


class AttachmentTargetedAnalysisCoordinator:
    """Run the shared Analysis chain without importing a store or tool.

    This profile is intentionally separate from full-text Analysis.  It closes
    the requested attachment universe at the Evidence boundary but carries
    only actual retrieval hits into Claim verification and the final Snapshot.
    """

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
        self._strategy = strategy or AttachmentTargetedAnalysisStrategy()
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
    ) -> AttachmentTargetedAnalysisRunResult:
        started_ns = self._clock()
        requested_refs = _validate_targeted_request(request)
        if produced_at.tzinfo is None or produced_at.utcoffset() is None:
            raise ValueError("targeted attachment Analysis produced_at must be timezone-aware")
        if produced_at < request.handoff_at:
            raise ValueError("targeted attachment Analysis cannot predate its handoff")
        if produced_at >= request.evidence.scope_grant_ref.expires_at:
            raise ValueError("targeted attachment Analysis requires an active ScopeGrant")

        handoff = self._handoff_service.prepare(request)
        if handoff.analysis_input is None:
            return AttachmentTargetedAnalysisRunResult(
                outcome="not_ready" if handoff.decision.outcome == "not_ready" else "refused",
                artifact=None,
                analysis_output=None,
                reason_codes=handoff.decision.reason_codes,
            )

        analysis_input = handoff.analysis_input
        candidates = self._strategy.propose(analysis_input)
        _validate_candidate_claim_closure(analysis_input, candidates)
        verification = self._verifier.verify(
            analysis_input,
            candidates,
            deadline_ns=attachment_verification_deadline(
                started_ns,
                analysis_input,
                produced_at,
                published_limits=self._published_verification_limits,
            ),
            section_consumer=self._section_consumer_factory(analysis_input)
            if self._section_consumer_factory
            else None,
        )
        snapshot_result = self._snapshot_builder.build(analysis_input, verification)
        analysis_output = self._output_adapter.adapt(
            handoff,
            snapshot_result,
            produced_at=produced_at,
        )
        if snapshot_result.outcome != "built":
            return AttachmentTargetedAnalysisRunResult(
                outcome="not_ready" if snapshot_result.outcome == "not_ready" else "refused",
                artifact=None,
                analysis_output=analysis_output,
                reason_codes=_non_deliverable_reason_codes(
                    snapshot_result.reason_codes,
                    (
                        *verification.reason_codes,
                        *(claim.reason_code for claim in verification.rejected_claims),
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
            requested_refs=requested_refs,
            retrieval_universe_hash=_retrieval_universe_hash(analysis_input),
            created_at=produced_at,
        )
        return AttachmentTargetedAnalysisRunResult(
            outcome="verified",
            artifact=artifact,
            analysis_output=analysis_output,
            reason_codes=analysis_output.reason_codes,
        )


def _validate_targeted_request(request: AnalysisHandoffRequestV2) -> tuple[str, ...]:
    directive = request.directive
    # The primary ingress binds this instance ID to the targeted RoutePlan goal.
    # Handoff V2 retains that authority via directive hash and Evidence plan ref.
    if directive.analysis_kind != "grounded_answer" or len(directive.goal_refs) != 1:
        raise ValueError(
            "targeted attachment Analysis requires only the targeted grounded-answer Goal"
        )
    requirements = tuple(
        requirement
        for requirement in request.evidence.requirements
        if requirement.evidence_kind == "temporary_attachment"
    )
    if len(requirements) != len(request.evidence.requirements) or not requirements:
        raise ValueError(
            "targeted attachment Analysis accepts only temporary_attachment requirements"
        )
    requested_refs = tuple(
        sorted(
            {
                subject_ref
                for requirement in requirements
                for subject_ref in requirement.subject_refs
            }
        )
    )
    if not requested_refs or tuple(sorted(directive.subject_refs)) != requested_refs:
        raise ValueError("targeted attachment Analysis requested-universe mismatch")

    universe_hashes: set[str] = set()
    for item in request.evidence.items:
        content = item.candidate.content
        if not isinstance(content, AttachmentRetrievedChunkSupportContentV1):
            raise ValueError("targeted attachment Analysis accepts only targeted-hit Evidence")
        if item.candidate.scope_grant_ref != request.evidence.scope_grant_ref:
            raise ValueError("targeted attachment Evidence ScopeGrant mismatch")
        if item.candidate.subject_refs != requested_refs:
            raise ValueError("targeted attachment Evidence requested-universe mismatch")
        if content.retrieval_scope_attachment_refs != requested_refs:
            raise ValueError("targeted attachment Evidence retrieval universe mismatch")
        if content.attachment_ref not in requested_refs:
            raise ValueError("targeted attachment hit exceeds the requested universe")
        universe_hashes.add(content.retrieval_universe_hash)
    if len(universe_hashes) > 1:
        raise ValueError("targeted attachment Evidence retrieval universe hashes diverge")
    return requested_refs


def _non_deliverable_reason_codes(
    snapshot_reason_codes: tuple[str, ...],
    verification_reason_codes: tuple[str, ...],
) -> tuple[str, ...]:
    """Preserve typed Verification causes when Delivery cannot be reached."""

    return tuple(dict.fromkeys((*snapshot_reason_codes, *verification_reason_codes)))


def _retrieval_universe_hash(analysis_input) -> str:
    hashes = {
        item.candidate.content.retrieval_universe_hash
        for item in analysis_input.evidence.items
        if isinstance(item.candidate.content, AttachmentRetrievedChunkSupportContentV1)
    }
    if len(hashes) != 1:
        raise ValueError("targeted attachment Analysis requires one sealed retrieval universe")
    return next(iter(hashes))


def _validate_candidate_claim_closure(analysis_input, candidates: AnalysisCandidateSetV1) -> None:
    """Prevent a candidate from assigning an uncited attachment to a Claim."""

    target_evidence = {
        item.evidence_id: item.candidate.content
        for item in analysis_input.evidence.items
        if isinstance(item.candidate.content, AttachmentRetrievedChunkSupportContentV1)
    }
    for claim in candidates.claims:
        if not claim.evidence_ids:
            raise ValueError("targeted attachment Claims require cited Evidence")
        if not set(claim.evidence_ids) <= set(target_evidence):
            raise ValueError("targeted attachment Claim references non-targeted Evidence")
        expected_subjects = tuple(
            sorted(
                {target_evidence[evidence_id].attachment_ref for evidence_id in claim.evidence_ids}
            )
        )
        if claim.scope.subject_refs != expected_subjects:
            raise ValueError("targeted attachment Claim subject scope exceeds cited hits")


def _build_artifact(
    *,
    analysis_input_id: str,
    analysis_input_hash: str,
    candidates: AnalysisCandidateSetV1,
    verification: AnalysisVerificationResultV2,
    snapshot_result: AnalysisSnapshotBuildResultV2,
    analysis_output: AnalysisOutputEnvelopeV1,
    requested_refs: tuple[str, ...],
    retrieval_universe_hash: str,
    created_at: datetime,
) -> AttachmentTargetedVerifiedAnalysisV1:
    snapshot = snapshot_result.snapshot
    if snapshot is None:
        raise ValueError("targeted attachment artifact requires a Snapshot")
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
    selected_evidence_ids = tuple(reference.evidence_id for reference in snapshot.evidence_refs)
    # The hit subject set is derived from *cited Claims*, not from the request
    # universe or all retrieved items.  This keeps multi-file partial answers
    # accurately scoped even when a semantic verifier approves one hit only.
    hit_attachment_refs = tuple(
        sorted(
            {
                subject_ref
                for claim in snapshot.verified_claims
                for subject_ref in claim.scope.subject_refs
            }
        )
    )
    if not hit_attachment_refs:
        raise ValueError("targeted attachment artifact requires cited hit subjects")
    identity = {
        "analysis_input_ref": analysis_input_ref.model_dump(mode="json"),
        "candidate_set_ref": candidate_set_ref.model_dump(mode="json"),
        "verification_result_ref": verification_result_ref.model_dump(mode="json"),
        "analysis_output_ref": analysis_output.to_ref().model_dump(mode="json"),
        "requested_refs": requested_refs,
        "hit_refs": hit_attachment_refs,
        "retrieval_universe_hash": retrieval_universe_hash,
    }
    return AttachmentTargetedVerifiedAnalysisV1(
        analysis_artifact_id=(f"attachment-targeted-analysis-{canonical_sha256(identity)[:24]}"),
        analysis_input_ref=analysis_input_ref,
        candidate_set_ref=candidate_set_ref,
        verification_result_ref=verification_result_ref,
        snapshot_result=snapshot_result,
        analysis_output=analysis_output,
        requested_attachment_refs=requested_refs,
        hit_attachment_refs=hit_attachment_refs,
        retrieval_universe_hash=retrieval_universe_hash,
        selected_evidence_ids=selected_evidence_ids,
        created_at=created_at,
    )


__all__ = [
    "AttachmentTargetedAnalysisCoordinator",
    "AttachmentTargetedAnalysisRunResult",
]
