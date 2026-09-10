"""Select normalized document candidates using the existing cross-KB RRF."""

from app.domain.evidence.candidates import DocumentSupportContent
from app.domain.evidence.ports import EvidenceProcessingResult
from app.domain.evidence.rank_fusion import evidence_identity_key, reciprocal_rank_fusion
from app.domain.retrieval.evidence import EvidenceItem


def fuse_knowledge_candidates(
    processing: EvidenceProcessingResult,
    selected_kb_ids: tuple[str, ...],
    *,
    max_items: int = 20,
) -> EvidenceProcessingResult:
    rankings: dict[str, list[EvidenceItem]] = {kb: [] for kb in selected_kb_ids}
    candidates_by_identity = {}
    for candidate in processing.candidates:
        content = candidate.content
        if (
            not isinstance(content, DocumentSupportContent)
            or content.knowledge_base_id not in rankings
        ):
            raise ValueError("knowledge Skill Evidence is outside its selected scope")
        item = EvidenceItem(
            text=content.text,
            score=content.retrieval_score or 0.0,
            source_type=content.source_type,
            kb_id=content.knowledge_base_id,
            file_id=content.file_id,
            knowledge_base_lineage=content.knowledge_base_lineage,
        )
        identity = evidence_identity_key(item, require_lineage=True)
        rankings[item.kb_id].append(item)
        candidates_by_identity.setdefault(identity, []).append(candidate)
    fused = reciprocal_rank_fusion(
        tuple(rankings.items()), max_items=max_items, require_lineage=True
    )
    # Retain original candidates, IDs, scores and provenance. RRF only chooses
    # the bounded evidence set; it never rewrites an observed backend result.
    candidates = tuple(
        candidate
        for item in fused
        for candidate in candidates_by_identity[evidence_identity_key(item, require_lineage=True)]
    )
    return EvidenceProcessingResult.model_validate(
        processing.model_copy(update={"candidates": candidates}).model_dump()
    )
