"""Bind a request-local draft to current governed Evidence without reproposing it."""

from app.application.analysis.attachment_semantic_analysis_strategy import (
    _ProposedClaim,
    _analysis_input_ref,
    _candidate_claims,
    _validated_attachment_input,
)
from app.domain.agent_run.analysis import AnalysisInputV1
from app.domain.agent_run.analysis_candidates import (
    AnalysisBudgetUsageV1,
    AnalysisCandidateSetV1,
    AnalysisStrategyRefV1,
)
from app.domain.agent_run.attachment_analysis_draft import (
    AttachmentAnalysisDraftV1,
    ATTACHMENT_SELECTED_RANGE_ONLY,
)
from app.domain.agent_run.attachment_document_proposal import (
    AttachmentDocumentProposalV1,
    AttachmentRecordCandidateV1,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.tokens.estimator import estimate_tokens


def selected_draft_evidence_ids(claim, items, row_index=None):
    """One binding predicate for proposing and reviewing this request's draft."""
    by_source = {}
    for item in items:
        for ref in item.candidate.subject_refs:
            by_source.setdefault(ref, []).append(item.evidence_id)
    if not set(claim.source_refs) <= by_source.keys():
        raise ValueError("ATTACHMENT_DRAFT_SOURCE_OUT_OF_SCOPE")
    ids = tuple(dict.fromkeys(eid for ref in claim.source_refs for eid in by_source[ref]))
    selection = claim.source_chunk_ids if row_index is None else claim.chunks_for_row(row_index)
    if selection is not None:
        wanted = set(selection)
        allowed = set(ids)
        selected = tuple(
            item
            for item in items
            if item.evidence_id in allowed
            and item.candidate.content.attachment_ref in claim.source_refs
            and item.candidate.content.chunk_id in wanted
        )
        if (
            len(selected) != len(wanted)
            or {item.candidate.content.chunk_id for item in selected} != wanted
            or {item.candidate.content.attachment_ref for item in selected}
            != set(claim.source_refs)
        ):
            raise ValueError("ATTACHMENT_DRAFT_CHUNK_OUT_OF_SCOPE")
        ids = tuple(item.evidence_id for item in selected)
    return ids


def record_rows_with_evidence(claim, items):
    by_selection = {}
    if claim.source_chunk_ids is not None:
        by_selection[claim.source_chunk_ids] = selected_draft_evidence_ids(claim, items)
    for index, row in enumerate(claim.record_set.rows):
        selection = claim.chunks_for_row(index)
        if selection not in by_selection:
            by_selection[selection] = selected_draft_evidence_ids(claim, items, index)
        yield row, by_selection[selection]


class AttachmentDraftStrategy:
    strategy_id = "attachment-request-draft"
    strategy_version = "v2"

    def __init__(self, draft: AttachmentAnalysisDraftV1):
        self.draft = draft

    def propose(self, analysis_input: AnalysisInputV1) -> AnalysisCandidateSetV1:
        return self.propose_document(analysis_input).candidates

    def propose_document(self, analysis_input: AnalysisInputV1) -> AttachmentDocumentProposalV1:
        items = _validated_attachment_input(analysis_input)
        proposed = []
        for claim in self.draft.claims:
            role = (
                {
                    "conclusion": "overview",
                    "overview": "overview",
                    "finding": "finding",
                    "recommendation": "action",
                }[claim.document.slot]
                if claim.document
                else "finding"
                if claim.statement_kind == "fact"
                else "action"
            )
            if claim.record_set is not None:
                for row, ids in record_rows_with_evidence(claim, items):
                    proposed.append(
                        _ProposedClaim(
                            role=role,
                            evidence_ids=ids,
                            record_set=claim.record_set.model_copy(update={"rows": (row,)}),
                        )
                    )
            else:
                ids = selected_draft_evidence_ids(claim, items)
                proposed.append(
                    _ProposedClaim(role=role, evidence_ids=ids, document=claim.document)
                )
        selected_evidence_ids = {eid for item in proposed for eid in item.evidence_ids}
        bounded_selection = any(
            claim.source_chunk_ids or claim.row_source_chunk_ids for claim in self.draft.claims
        )
        claims, dropped = _candidate_claims(
            analysis_input,
            tuple(proposed),
            evidence_by_id={
                item.evidence_id: item
                for item in items
                if not bounded_selection or item.evidence_id in selected_evidence_ids
            },
            complete_source_premises=True,
        )
        if dropped:
            raise ValueError("ATTACHMENT_DRAFT_PREMISE_UNAVAILABLE")
        # Each submitted row is an independent verification unit. Keep repeated
        # rows as distinct occurrences instead of losing them to claim deduplication.
        by_content = {(claim.text, tuple(sorted(claim.evidence_ids))): claim for claim in claims}
        proposed_keys = {
            (item.verification_text, tuple(sorted(item.evidence_ids))) for item in proposed
        }
        kept = [
            claim
            for claim in claims
            if (claim.text, tuple(sorted(claim.evidence_ids))) not in proposed_keys
        ]
        records = []
        emitted = set()
        for item in proposed:
            original = by_content[(item.verification_text, tuple(sorted(item.evidence_ids)))]
            if item.record_set is not None:
                claim_id = f"attachment-record-row-{canonical_sha256([original.claim_id, len(records)])[:24]}"
                kept.append(original.model_copy(update={"claim_id": claim_id}))
                records.append(
                    AttachmentRecordCandidateV1(claim_id=claim_id, record_set=item.record_set)
                )
            elif original.claim_id not in emitted:
                kept.append(original)
                emitted.add(original.claim_id)
        claims = tuple(kept)
        # Exact premises are server-bound copies of admitted input Evidence, not
        # newly proposed output. They still count as Claims and remain complete
        # for exact verification and the semantic verifier's input/context cap.
        output_tokens = sum(estimate_tokens(item.verification_text) for item in proposed)
        if (
            len(claims) > analysis_input.budget.max_claims
            or output_tokens > analysis_input.budget.max_output_tokens
        ):
            raise ValueError("ATTACHMENT_DRAFT_BUDGET_EXCEEDED")
        fingerprint = canonical_sha256(
            {
                "input": analysis_input.analysis_input_hash,
                "draft": self.draft.model_dump(mode="json"),
            }
        )
        limitations = analysis_input.limitations
        if bounded_selection and selected_evidence_ids != {item.evidence_id for item in items}:
            limitations = tuple(dict.fromkeys((*limitations, ATTACHMENT_SELECTED_RANGE_ONLY)))
        candidates = AnalysisCandidateSetV1(
            candidate_set_id=f"attachment-draft-{fingerprint[:24]}",
            analysis_input_ref=_analysis_input_ref(analysis_input),
            analysis_input_hash=analysis_input.analysis_input_hash,
            strategy_ref=AnalysisStrategyRefV1(
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                strategy_kind="model_proposed_attachment_semantics",
                implementation_revision="v1",
            ),
            outcome="ready_with_limitations" if limitations else "ready",
            claims=claims,
            budget_usage=AnalysisBudgetUsageV1(
                required_claims=len(claims),
                produced_claims=len(claims),
                required_comparison_cells=0,
                produced_comparison_cells=0,
                elapsed_ms=0,
            ),
            limitations=limitations,
            reason_codes=("ATTACHMENT_DRAFT_CANDIDATES_READY",),
        )
        return AttachmentDocumentProposalV1(candidates=candidates, records=tuple(records))
