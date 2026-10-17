"""Deterministic cross-KB rank fusion over governed evidence atoms."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from math import ceil

from app.domain.retrieval.evidence import EvidenceItem

RRF_K = 60


@dataclass
class _FusedEvidence:
    item: EvidenceItem
    score: float
    resource_order: int
    local_rank: int
    identity: tuple[str, ...]
    protected: bool


def reciprocal_rank_fusion(
    resource_rankings: Sequence[tuple[str, Sequence[EvidenceItem]]],
    *,
    max_items: int,
    require_lineage: bool = False,
    protected_identities: Collection[tuple[str, ...]] = (),
) -> list[EvidenceItem]:
    """Fuse per-resource ranks without comparing provider-specific raw scores.

    The input group order is the already-governed routing order. A dynamic
    per-resource quota is applied before the global limit. Unused capacity is
    then filled from the remaining governed candidates in stable rank order.
    """

    if max_items <= 0:
        raise ValueError("max_items must be positive")
    if not resource_rankings:
        return []

    resource_ids = tuple(resource_id.strip() for resource_id, _ in resource_rankings)
    if any(not resource_id for resource_id in resource_ids):
        raise ValueError("resource id is required for rank fusion")
    if len(resource_ids) != len(set(resource_ids)):
        raise ValueError("rank fusion resource ids must be unique")

    per_resource_quota = ceil(max_items / len(resource_rankings))
    protected = frozenset(protected_identities)
    fused_by_identity: dict[tuple[str, ...], _FusedEvidence] = {}
    overflow_by_identity: dict[tuple[str, ...], _FusedEvidence] = {}
    for resource_order, (resource_id, items) in enumerate(resource_rankings):
        seen_in_resource: set[tuple[str, ...]] = set()
        accepted = 0
        for local_rank, item in enumerate(items, start=1):
            if require_lineage and item.kb_id != resource_id:
                raise ValueError("evidence KB does not match its resource ranking")
            identity = evidence_identity_key(item, require_lineage=require_lineage)
            if identity in seen_in_resource:
                continue
            seen_in_resource.add(identity)
            is_protected = identity in protected
            within_quota = is_protected or accepted < per_resource_quota
            if within_quota and not is_protected:
                accepted += 1
            pool = fused_by_identity if within_quota else overflow_by_identity
            contribution = 1 / (RRF_K + local_rank)
            existing = pool.get(identity)
            if existing is None:
                pool[identity] = _FusedEvidence(
                    item=item,
                    score=contribution,
                    resource_order=resource_order,
                    local_rank=local_rank,
                    identity=identity,
                    protected=is_protected,
                )
            else:
                existing.score += contribution
                existing.protected = existing.protected or is_protected
                if (resource_order, local_rank) < (
                    existing.resource_order,
                    existing.local_rank,
                ):
                    existing.item = item
                    existing.resource_order = resource_order
                    existing.local_rank = local_rank

    fair_identities = frozenset(fused_by_identity)
    if len(fused_by_identity) < max_items:
        for identity, candidate in overflow_by_identity.items():
            fused_by_identity.setdefault(identity, candidate)
    ordered = sorted(
        fused_by_identity.values(),
        key=lambda value: (
            value.identity not in fair_identities,
            not value.protected,
            -value.score,
            value.resource_order,
            value.local_rank,
            value.identity,
        ),
    )
    return [value.item.model_copy(update={"score": value.score}) for value in ordered[:max_items]]


def evidence_identity_key(
    item: EvidenceItem,
    *,
    require_lineage: bool = False,
) -> tuple[str, ...]:
    """Return the immutable source-atom identity used for fusion deduplication."""

    lineage = item.knowledge_base_lineage
    if lineage is not None:
        return (
            lineage.kb_id,
            lineage.kb_release_id,
            lineage.content_version_id,
            lineage.document_index_version_id,
            lineage.document_id,
            lineage.document_revision_id,
            lineage.source_kind,
            lineage.chunk_id or "",
            lineage.table_fact_index_version_id or "",
            lineage.table_fact_id or "",
            lineage.content_hash,
        )
    if require_lineage:
        raise ValueError("pinned evidence requires complete knowledge base lineage")

    # Legacy resources do not have immutable Release lineage. Keep their
    # compatibility identity explicit and local; pinned callers never use it.
    return (
        item.kb_id,
        item.file_id,
        str(item.page) if item.page is not None else "",
        item.sheet_name or "",
        item.table_id or "",
        item.row_id or "",
        item.source_span or "",
        item.text,
        item.source_type,
        item.index_version or "",
    )
