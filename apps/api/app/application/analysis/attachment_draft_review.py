"""Project server verification failures into bounded, source-preserving repair targets."""

from app.application.analysis.attachment_draft_strategy import (
    selected_draft_evidence_ids,
    record_rows_with_evidence,
)
from app.domain.agent_run.attachment_analysis_draft import (
    AttachmentAnalysisDraftV1,
    AttachmentDraftRejectedDocumentV1,
    AttachmentDraftRejectedRecordV1,
    AttachmentDraftRequirementProgressV1,
    AttachmentDraftReviewV1,
)
from app.domain.agent_run.attachment_full_text_analysis import AttachmentFullTextVerifiedAnalysisV1
from app.domain.agent_run.evidence import GovernedEvidenceBundle
from app.domain.query_routing.hashing import canonical_sha256


# These failures may coexist with a semantic repair, but are never repair
# targets or successful decisions. The unchanged candidates are reverified in
# subsequent Analysis passes under the original scope and budgets.
_COEXISTING_LOCAL_FAILURES = frozenset(
    {
        "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID",
        "ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INCOMPLETE",
        "ATTACHMENT_SEMANTIC_VERIFIER_OUTPUT_BUDGET_EXCEEDED",
        # A provider invocation timeout is not the orchestrator's global deadline.
        # It grants no content-edit target; independently established semantic
        # failures may still be revised within that deadline.
        "ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT",
    }
)


def attachment_draft_review(
    draft: AttachmentAnalysisDraftV1,
    artifact: AttachmentFullTextVerifiedAnalysisV1,
    evidence: GovernedEvidenceBundle,
) -> AttachmentDraftReviewV1 | None:
    snapshot = artifact.snapshot_result.snapshot
    if (
        snapshot is None
        or snapshot.request_ref != evidence.request_ref
        or snapshot.evidence_bundle_ref.artifact_hash != evidence.bundle_hash
    ):
        raise ValueError("ATTACHMENT_DRAFT_REVIEW_LINEAGE_MISMATCH")
    rejected = snapshot.rejected_claims
    verified_ids = {item.claim_id for item in snapshot.verified_claims}
    coverage = artifact.request_coverage
    if (
        coverage is not None
        and coverage.failure_code is not None
        and coverage.failure_code not in _COEXISTING_LOCAL_FAILURES
    ):
        return None
    missing = ()
    if coverage is not None and coverage.failure_code is None:
        # Technical failures may remove coverage, but do not authorize content edits.
        initial_missing = {item.requirement_id for item in coverage.items if item.is_incomplete}
        semantic_rejected = {
            item.claim_id
            for item in rejected
            if item.reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
        }
        missing = tuple(
            gap
            for gap in coverage.missing(verified_ids)
            if gap.requirement_id in initial_missing
            or set(gap.candidate_claim_ids) & semantic_rejected
        )
    # Only semantic failures invite content edits. A bounded protocol failure
    # or invocation timeout in another candidate must not suppress those edits;
    # all other failure classes (scope, permission, global budget/deadline) stop.
    if (
        not missing
        and not any(item.reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED" for item in rejected)
        or any(
            item.reason_code != "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
            and item.reason_code not in _COEXISTING_LOCAL_FAILURES
            for item in rejected
        )
    ):
        return None
    matched = set()
    targets = []
    record_targets = []
    record_locations = {}
    coverage_indices = []
    missing_claim_ids = {cid for gap in missing for cid in gap.candidate_claim_ids}
    # A missing comparison locates its deficient answer, not every row mentioned by the request.
    coverage_record_ids = (
        {
            quote.claim_id
            for item in coverage.items
            if item.is_incomplete
            for comparison in item.comparisons
            if comparison.outcome == "missing"
            for quote in comparison.answer_quotes
        }
        if coverage and not coverage.failure_code
        else set()
    )
    for index, claim in enumerate(draft.claims):
        if claim.record_set is not None:
            for row_index, (row, ids) in enumerate(
                record_rows_with_evidence(claim, evidence.items)
            ):
                text = claim.record_set.model_copy(update={"rows": (row,)}).claim_text
                key = (text, frozenset(ids), claim.statement_kind)
                record_locations.setdefault(key, []).append((index, row_index))
            continue
        ids = set(selected_draft_evidence_ids(claim, evidence.items))
        if any(
            item.claim_id in missing_claim_ids
            and item.text == claim.document.claim_text
            and {ref.evidence_id for ref in item.evidence_refs} == ids
            for item in snapshot.verified_claims
        ):
            coverage_indices.append(index)
        matches = [
            item
            for item in rejected
            if item.text == claim.document.claim_text and set(item.evidence_ids) == ids
        ]
        if matches:
            matched.update(item.claim_id for item in matches)
            semantic = [
                item for item in matches if item.reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
            ]
            if not semantic:
                continue
            targets.append(
                AttachmentDraftRejectedDocumentV1(
                    candidate_index=index,
                    slot=claim.document.slot,
                    reason_code="ATTACHMENT_SEMANTIC_NOT_ENTAILED",
                    unsupported_summary=semantic[0].unsupported_summary,
                )
            )
    for item in rejected:
        if item.claim_id in matched:
            continue
        locations = record_locations.get(
            (item.text, frozenset(item.evidence_ids), item.statement_kind), []
        )
        # Snapshot Claim IDs distinguish repeated rows, but do not expose their
        # original positions. Never guess which identical occurrence was rejected.
        if len(locations) != 1:
            return None
        index, row_index = locations[0]
        matched.add(item.claim_id)
        if item.reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED":
            record_targets.append(
                AttachmentDraftRejectedRecordV1(
                    candidate_index=index,
                    row_index=row_index,
                    reason_code="ATTACHMENT_SEMANTIC_NOT_ENTAILED",
                    unsupported_summary=item.unsupported_summary,
                )
            )
    # Every rejection, including a preserved protocol failure, must bind to this
    # exact draft and source selection rather than a rendered view.
    if matched != {item.claim_id for item in rejected}:
        return None
    if len({(item.candidate_index, item.row_index) for item in record_targets}) != len(
        record_targets
    ):
        return None
    coverage_records = set()
    for item in snapshot.verified_claims:
        if item.claim_id not in coverage_record_ids:
            continue
        locations = record_locations.get(
            (
                item.text,
                frozenset(ref.evidence_id for ref in item.evidence_refs),
                item.statement_kind,
            ),
            [],
        )
        if len(locations) == 1:
            coverage_records.add(locations[0])
    technical = {
        item.reason_code for item in rejected if item.reason_code in _COEXISTING_LOCAL_FAILURES
    }
    if coverage is not None and coverage.failure_code in _COEXISTING_LOCAL_FAILURES:
        technical.add(coverage.failure_code)
    return AttachmentDraftReviewV1(
        request_id=evidence.request_ref.request_id,
        draft_hash=canonical_sha256(draft),
        rejected_documents=tuple(targets),
        rejected_records=tuple(
            sorted(record_targets, key=lambda item: (item.candidate_index, item.row_index))
        ),
        missing_requirements=missing,
        coverage_document_indices=tuple(coverage_indices),
        coverage_record_coordinates=tuple(sorted(coverage_records)),
        requirements=tuple(
            AttachmentDraftRequirementProgressV1.from_coverage(item, verified_ids)
            for item in coverage.items
            if not item.is_context
        )
        if coverage
        else (),
        technical_failures=tuple(sorted(technical)),
        allowed_source_refs=tuple(
            sorted({ref for item in evidence.items for ref in item.candidate.subject_refs})
        )
        if missing
        else (),
    )
