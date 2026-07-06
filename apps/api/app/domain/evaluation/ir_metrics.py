"""Doc-level binary IR metrics for retrieval experiments.

Relevance judgments are annotated at the *document* level (`relevant_files`
by file_name — stable across re-uploads, unlike file_id/chunk ids which are
regenerated every ingest). A ranked retrieval item counts as relevant when it
comes from an annotated file. Metrics are computed over the item ranking the
user would actually see, so a smaller top_k genuinely truncates recall@10 and
nDCG@10 — that sensitivity is the point (the experiment platform varies top_k
and must observe different numbers).

nDCG@k uses binary gains with an all-relevant ideal (IDCG@k = sum over k
positions). That ideal is attainable here because every annotated file yields
far more than k chunks, so "every returned slot relevant" is a real ceiling,
not an inflated one. A truncated result list (top_k < k) is penalized against
the same fixed ideal by design.
"""

from __future__ import annotations

import math


def doc_recall_at_k(ranked_files: list[str], relevant_files: list[str], k: int) -> float:
    """Fraction of annotated files that appear within the first k ranked items."""
    relevant = _clean_set(relevant_files)
    if not relevant:
        return 0.0
    found = {name for name in ranked_files[: max(0, k)] if name in relevant}
    return len(found) / len(relevant)


def mrr(ranked_files: list[str], relevant_files: list[str]) -> float:
    """Reciprocal rank of the first item that comes from an annotated file."""
    relevant = _clean_set(relevant_files)
    for index, name in enumerate(ranked_files, start=1):
        if name in relevant:
            return 1.0 / index
    return 0.0


def ndcg_at_k(ranked_files: list[str], relevant_files: list[str], k: int = 10) -> float:
    """Binary-gain nDCG@k against the all-relevant ideal (see module docstring)."""
    relevant = _clean_set(relevant_files)
    if not relevant or k <= 0:
        return 0.0
    dcg = sum(
        1.0 / math.log2(index + 1)
        for index, name in enumerate(ranked_files[:k], start=1)
        if name in relevant
    )
    ideal = sum(1.0 / math.log2(index + 1) for index in range(1, k + 1))
    return dcg / ideal if ideal else 0.0


def _clean_set(names: list[str]) -> set[str]:
    return {str(name) for name in names if str(name).strip()}
