"""Pure, bounded hybrid retrieval for temporary chat attachments.

This module deliberately has no store, embedding-provider, execution, or
Evidence dependency.  Callers supply only chunks already closed by an
actor/session-bound retrieval universe and, where available, the query and
chunk vectors.  That keeps the ranking policy deterministic and independently
testable while the owning Execution capability enforces authorization and
index freshness.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from math import isfinite
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.context.attachment_analysis import AttachmentSourceLocatorV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.tokens.estimator import estimate_tokens


ATTACHMENT_TARGETED_RETRIEVAL_POLICY_VERSION = "attachment-targeted-retrieval-policy.v1"
ATTACHMENT_RETRIEVAL_UNIVERSE_SCHEMA_VERSION = "attachment-retrieval-universe.v1"
RRF_K = 60
LEXICAL_CANDIDATE_LIMIT = 32
SEMANTIC_CANDIDATE_LIMIT = 32
FINAL_EVIDENCE_CHUNK_LIMIT = 8
MAX_CONTEXT_TOKENS = 12_000

_CJK_RE = re.compile(r"[\u3400-\u9fff]{2,}")
_WORD_RE = re.compile(r"[a-z0-9][a-z0-9._/-]{1,}", re.IGNORECASE)
_CLAUSE_RE = re.compile(
    r"(?:第\s*([一二三四五六七八九十百千万零〇\d]+)\s*(?:条|款|项|章|节))|"
    r"(?:(?:article|clause|section)\s*([0-9]+))",
    re.IGNORECASE,
)
_PAGE_RE = re.compile(
    r"(?:第\s*([一二三四五六七八九十百千万零〇\d]+)\s*页)|(?:page\s*([0-9]+))", re.IGNORECASE
)
_TABLE_RE = re.compile(
    r"(?:表\s*([一二三四五六七八九十百千万零〇\d]+))|(?:table\s*([a-z0-9_-]+))", re.IGNORECASE
)
_ROW_RE = re.compile(
    r"(?:第\s*([一二三四五六七八九十百千万零〇\d]+)\s*(?:行|列))|(?:row\s*([0-9]+))", re.IGNORECASE
)
_HEADING_RE = re.compile(r"(?:标题|章节|小节|heading)\s*[：:\\s]+([^，。；;？?]+)", re.IGNORECASE)
_QUERY_NOISE = frozenset(
    {
        "请问",
        "请",
        "帮我",
        "一下",
        "怎么",
        "如何",
        "什么",
        "规定",
        "附件",
        "文件",
        "内容",
        "这个",
        "那个",
    }
)


class AttachmentRetrievalUniverseMemberV1(BaseModel):
    """One ordered, version-pinned attachment index in a request universe."""

    model_config = ConfigDict(frozen=True)

    attachment_ref: str = Field(min_length=1)
    attachment_order: int = Field(ge=0)
    manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    chunk_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    index_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class AttachmentRetrievalUniverseV1(BaseModel):
    """Non-persisted closure over the exact attachment indexes ranked together."""

    model_config = ConfigDict(frozen=True)

    schema_version: Literal["attachment-retrieval-universe.v1"] = (
        ATTACHMENT_RETRIEVAL_UNIVERSE_SCHEMA_VERSION
    )
    members: tuple[AttachmentRetrievalUniverseMemberV1, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _members_are_unique_and_ordered(self) -> "AttachmentRetrievalUniverseV1":
        refs = tuple(member.attachment_ref for member in self.members)
        orders = tuple(member.attachment_order for member in self.members)
        if len(refs) != len(set(refs)):
            raise ValueError("retrieval universe attachment refs must be unique")
        if orders != tuple(range(len(self.members))):
            raise ValueError("retrieval universe attachment order must be contiguous from zero")
        return self

    @property
    def universe_hash(self) -> str:
        return canonical_sha256(self)

    @property
    def attachment_order_by_ref(self) -> dict[str, int]:
        return {member.attachment_ref: member.attachment_order for member in self.members}


class AttachmentTargetedChunkV1(BaseModel):
    """Authorized, manifest-bound chunk material supplied to the pure ranker."""

    model_config = ConfigDict(frozen=True)

    attachment_ref: str = Field(min_length=1)
    chunk_id: str = Field(min_length=1)
    ordinal: int = Field(ge=1)
    text: str = Field(min_length=1)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    token_estimate: int = Field(ge=1)
    locator: AttachmentSourceLocatorV1
    vector: tuple[float, ...] | None = None

    @model_validator(mode="after")
    def _vector_is_finite(self) -> "AttachmentTargetedChunkV1":
        if self.vector is not None and (
            not self.vector or not all(isfinite(value) for value in self.vector)
        ):
            raise ValueError("chunk vector must contain finite values")
        return self


class AttachmentTargetedRetrievalPolicyV1(BaseModel):
    """Versioned, bounded policy.  Values intentionally default to the approved V1 limits."""

    model_config = ConfigDict(frozen=True)

    policy_version: Literal["attachment-targeted-retrieval-policy.v1"] = (
        ATTACHMENT_TARGETED_RETRIEVAL_POLICY_VERSION
    )
    lexical_candidate_limit: int = Field(default=LEXICAL_CANDIDATE_LIMIT, ge=1, le=128)
    semantic_candidate_limit: int = Field(default=SEMANTIC_CANDIDATE_LIMIT, ge=1, le=128)
    final_evidence_chunk_limit: int = Field(default=FINAL_EVIDENCE_CHUNK_LIMIT, ge=1, le=32)
    max_context_tokens: int = Field(default=MAX_CONTEXT_TOKENS, ge=1, le=32_000)
    rrf_k: int = Field(default=RRF_K, ge=1, le=1_000)
    min_semantic_similarity: float = Field(default=0.10, ge=-1.0, le=1.0)
    min_confidence: float = Field(default=0.01, ge=0.0, le=1.0)


class AttachmentTargetedRankedChunkV1(BaseModel):
    """Ranker output with safe score metadata; raw text remains the authorized chunk text."""

    model_config = ConfigDict(frozen=True)

    chunk: AttachmentTargetedChunkV1
    rank: int = Field(ge=1)
    fused_score: float = Field(ge=0.0)
    lexical_score: float = Field(ge=0.0, le=1.0)
    semantic_score: float | None = Field(default=None, ge=-1.0, le=1.0)
    protected_exact_match: bool = False
    neighbor_of_chunk_id: str | None = None


class AttachmentTargetedRetrievalDecisionV1(BaseModel):
    """A result is explicit about no-hit and low-confidence states."""

    model_config = ConfigDict(frozen=True)

    outcome: Literal["hits", "empty", "low_confidence"]
    reason_codes: tuple[str, ...]
    universe_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_version: Literal["attachment-targeted-retrieval-policy.v1"] = (
        ATTACHMENT_TARGETED_RETRIEVAL_POLICY_VERSION
    )
    chunks: tuple[AttachmentTargetedRankedChunkV1, ...] = ()
    context_tokens: int = Field(default=0, ge=0)


@dataclass(frozen=True)
class _RankedCandidate:
    chunk: AttachmentTargetedChunkV1
    attachment_order: int
    lexical_score: float
    semantic_score: float | None
    fused_score: float
    protected_exact_match: bool


def rank_attachment_targeted_chunks(
    *,
    query: str,
    universe: AttachmentRetrievalUniverseV1,
    chunks: Sequence[AttachmentTargetedChunkV1],
    query_vector: Sequence[float] | None = None,
    allow_exact_locator_without_semantic: bool = False,
    policy: AttachmentTargetedRetrievalPolicyV1 | None = None,
) -> AttachmentTargetedRetrievalDecisionV1:
    """Rank a sealed attachment universe without IO or provider calls.

    Exact structural locator hits are protected ahead of lexical/semantic
    candidates.  Otherwise lexical and semantic rankings are fused by fixed
    RRF.  ``allow_exact_locator_without_semantic`` is deliberately default-off:
    Execution may set it only after it has verified the complete single-block
    manifest conditions required for the documented exact-match fast path.
    Results are closed to the supplied universe, deduplicated by chunk identity,
    expanded by one same-attachment neighbour on each side, then cut by the
    context budget with stable ties.
    """

    effective_policy = policy or AttachmentTargetedRetrievalPolicyV1()
    normalized_query = _normalize(query)
    if not normalized_query:
        return _decision("empty", ("ATTACHMENT_TARGETED_EMPTY_QUERY",), universe, effective_policy)

    materialized = _validate_and_deduplicate_chunks(chunks, universe)
    if not materialized:
        return _decision(
            "empty", ("ATTACHMENT_TARGETED_NO_AUTHORIZED_CHUNKS",), universe, effective_policy
        )

    exact_ids = _exact_locator_chunk_ids(query, materialized)
    if query_vector is None:
        if exact_ids and allow_exact_locator_without_semantic:
            return _exact_only_decision(exact_ids, materialized, universe, effective_policy)
        return _decision(
            "low_confidence",
            (
                "ATTACHMENT_TARGETED_SEMANTIC_REQUIRED"
                if not exact_ids
                else "ATTACHMENT_TARGETED_EXACT_MATCH_NOT_AUTHORIZED_FOR_SEMANTIC_BYPASS",
            ),
            universe,
            effective_policy,
        )
    lexical_scores = {chunk.chunk_id: lexical_score(query, chunk.text) for chunk in materialized}
    semantic_scores = _semantic_scores(query_vector, materialized)
    lexical_ranking = _sorted_ranking(
        materialized,
        score_of=lambda chunk: lexical_scores[chunk.chunk_id],
        attachment_orders=universe.attachment_order_by_ref,
        limit=effective_policy.lexical_candidate_limit,
        minimum=0.0,
    )
    semantic_ranking = _sorted_ranking(
        materialized,
        score_of=lambda chunk: semantic_scores.get(chunk.chunk_id, -1.0),
        attachment_orders=universe.attachment_order_by_ref,
        limit=effective_policy.semantic_candidate_limit,
        minimum=effective_policy.min_semantic_similarity,
    )
    if not exact_ids and not lexical_ranking and not semantic_ranking:
        return _decision(
            "low_confidence", ("ATTACHMENT_TARGETED_LOW_CONFIDENCE",), universe, effective_policy
        )

    fused_scores = _rrf_scores((lexical_ranking, semantic_ranking), rrf_k=effective_policy.rrf_k)
    candidates = [
        _RankedCandidate(
            chunk=chunk,
            attachment_order=universe.attachment_order_by_ref[chunk.attachment_ref],
            lexical_score=lexical_scores[chunk.chunk_id],
            semantic_score=semantic_scores.get(chunk.chunk_id),
            fused_score=fused_scores.get(chunk.chunk_id, 0.0),
            protected_exact_match=chunk.chunk_id in exact_ids,
        )
        for chunk in materialized
        if chunk.chunk_id in exact_ids or chunk.chunk_id in fused_scores
    ]
    ordered = sorted(
        candidates,
        key=lambda item: (
            not item.protected_exact_match,
            -item.fused_score,
            item.attachment_order,
            item.chunk.ordinal,
            item.chunk.chunk_id,
        ),
    )
    if not ordered or (not exact_ids and ordered[0].fused_score < effective_policy.min_confidence):
        return _decision(
            "low_confidence", ("ATTACHMENT_TARGETED_LOW_CONFIDENCE",), universe, effective_policy
        )

    primary = ordered[: effective_policy.final_evidence_chunk_limit]
    selected = _expand_neighbours(primary, materialized, universe.attachment_order_by_ref)
    bounded = _apply_context_budget(selected, effective_policy.max_context_tokens)
    if not bounded:
        return _decision(
            "low_confidence",
            ("ATTACHMENT_TARGETED_CONTEXT_BUDGET_EXHAUSTED",),
            universe,
            effective_policy,
        )

    ranked = tuple(
        AttachmentTargetedRankedChunkV1(
            chunk=item.chunk,
            rank=rank,
            fused_score=item.fused_score,
            lexical_score=item.lexical_score,
            semantic_score=item.semantic_score,
            protected_exact_match=item.protected_exact_match,
            neighbor_of_chunk_id=item.neighbor_of_chunk_id,
        )
        for rank, item in enumerate(bounded, start=1)
    )
    return AttachmentTargetedRetrievalDecisionV1(
        outcome="hits",
        reason_codes=(
            "ATTACHMENT_TARGETED_EXACT_LOCATOR_MATCH"
            if exact_ids
            else "ATTACHMENT_TARGETED_HYBRID_RETRIEVAL",
        ),
        universe_hash=universe.universe_hash,
        policy_version=effective_policy.policy_version,
        chunks=ranked,
        context_tokens=sum(item.chunk.token_estimate for item in ranked),
    )


def lexical_score(query: str, text: str) -> float:
    """Return a deterministic [0,1] lexical score without language services."""

    query_terms = _lexical_terms(query)
    text_terms = _lexical_terms(text)
    if not query_terms or not text_terms:
        return 0.0
    overlap = len(query_terms & text_terms)
    if not overlap:
        return 0.0
    # Sørensen-Dice avoids favouring an otherwise irrelevant long chunk.
    return (2.0 * overlap) / (len(query_terms) + len(text_terms))


def normalize_attachment_locator(value: str) -> str:
    """Normalize query/locator comparisons using one deterministic representation."""

    normalized = unicodedata.normalize("NFKC", value or "").casefold()
    return re.sub(r"[\s\W_]+", "", normalized, flags=re.UNICODE)


def _normalize(value: str) -> str:
    return unicodedata.normalize("NFKC", value or "").strip()


def _validate_and_deduplicate_chunks(
    chunks: Sequence[AttachmentTargetedChunkV1],
    universe: AttachmentRetrievalUniverseV1,
) -> list[AttachmentTargetedChunkV1]:
    attachment_orders = universe.attachment_order_by_ref
    unique: dict[str, AttachmentTargetedChunkV1] = {}
    for chunk in chunks:
        if chunk.attachment_ref not in attachment_orders:
            raise ValueError("retrieval chunk is outside the sealed universe")
        existing = unique.get(chunk.chunk_id)
        if existing is not None and existing != chunk:
            raise ValueError("duplicate retrieval chunk id has divergent content")
        unique.setdefault(chunk.chunk_id, chunk)
    return sorted(
        unique.values(),
        key=lambda chunk: (attachment_orders[chunk.attachment_ref], chunk.ordinal, chunk.chunk_id),
    )


def _exact_locator_chunk_ids(query: str, chunks: Sequence[AttachmentTargetedChunkV1]) -> set[str]:
    normalized_query = normalize_attachment_locator(query)
    clause_targets = {_number_to_int(a or b) for a, b in _CLAUSE_RE.findall(_normalize(query))}
    page_targets = {_number_to_int(a or b) for a, b in _PAGE_RE.findall(_normalize(query))}
    table_targets = {
        normalize_attachment_locator(a or b) for a, b in _TABLE_RE.findall(_normalize(query))
    }
    row_targets = {_number_to_int(a or b) for a, b in _ROW_RE.findall(_normalize(query))}
    heading_targets = {
        normalize_attachment_locator(value)
        for value in _HEADING_RE.findall(_normalize(query))
        if normalize_attachment_locator(value)
    }
    matched: set[str] = set()
    for chunk in chunks:
        locator = chunk.locator
        normalized_text = normalize_attachment_locator(chunk.text)
        clause_match = any(
            _contains_clause_number(normalized_text, target)
            for target in clause_targets
            if target is not None
        )
        page_match = locator.page is not None and locator.page in page_targets
        table_match = bool(
            locator.table_id
            and any(
                target and target in normalize_attachment_locator(locator.table_id)
                for target in table_targets
            )
        )
        row_match = locator.row_start is not None and locator.row_start in row_targets
        heading_value = normalize_attachment_locator(" ".join(locator.heading_path))
        heading_match = bool(
            heading_value and any(target and target in heading_value for target in heading_targets)
        )
        if clause_match or page_match or table_match or row_match or heading_match:
            matched.add(chunk.chunk_id)
    # A query that literally names a heading is also a deterministic match.
    if not matched and len(normalized_query) >= 4:
        for chunk in chunks:
            heading_value = normalize_attachment_locator(" ".join(chunk.locator.heading_path))
            if heading_value and heading_value in normalized_query:
                matched.add(chunk.chunk_id)
    return matched


def _contains_clause_number(normalized_text: str, target: int) -> bool:
    numeral = _int_to_chinese(target)
    return f"第{target}条" in normalized_text or f"第{numeral}条" in normalized_text


def _number_to_int(value: str) -> int | None:
    value = normalize_attachment_locator(value)
    if value.isdigit():
        return int(value)
    values = {
        "零": 0,
        "〇": 0,
        "一": 1,
        "二": 2,
        "三": 3,
        "四": 4,
        "五": 5,
        "六": 6,
        "七": 7,
        "八": 8,
        "九": 9,
    }
    if value in values:
        return values[value]
    if "十" in value:
        left, _, right = value.partition("十")
        tens = values.get(left, 1 if not left else -1000)
        ones = values.get(right, 0 if not right else -1000)
        if tens >= 0 and ones >= 0:
            return tens * 10 + ones
    return None


def _int_to_chinese(value: int) -> str:
    numerals = "零一二三四五六七八九"
    if 0 <= value < 10:
        return numerals[value]
    if 10 <= value < 20:
        return "十" + (numerals[value % 10] if value % 10 else "")
    if 20 <= value < 100:
        return numerals[value // 10] + "十" + (numerals[value % 10] if value % 10 else "")
    return str(value)


def _lexical_terms(value: str) -> set[str]:
    normalized = _normalize(value).casefold()
    terms = {term for term in _WORD_RE.findall(normalized) if term not in _QUERY_NOISE}
    for run in _CJK_RE.findall(normalized):
        for size in range(2, min(len(run), 6) + 1):
            terms.update(run[index : index + size] for index in range(len(run) - size + 1))
    return {term for term in terms if term not in _QUERY_NOISE}


def _semantic_scores(
    query_vector: Sequence[float] | None,
    chunks: Sequence[AttachmentTargetedChunkV1],
) -> dict[str, float]:
    if query_vector is None:
        return {}
    values = tuple(float(value) for value in query_vector)
    if not values or not all(isfinite(value) for value in values):
        raise ValueError("query vector must contain finite values")
    scores: dict[str, float] = {}
    for chunk in chunks:
        if chunk.vector is None:
            continue
        if len(chunk.vector) != len(values):
            raise ValueError("query and chunk vector dimensions must match")
        score = _cosine_similarity(values, chunk.vector)
        scores[chunk.chunk_id] = score
    return scores


def _cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = sum(value * value for value in left) ** 0.5
    right_norm = sum(value * value for value in right) ** 0.5
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)


def _sorted_ranking(
    chunks: Sequence[AttachmentTargetedChunkV1],
    *,
    score_of,
    attachment_orders: dict[str, int],
    limit: int,
    minimum: float,
) -> list[AttachmentTargetedChunkV1]:
    scored = [(chunk, score_of(chunk)) for chunk in chunks]
    return [
        chunk
        for chunk, _ in sorted(
            (entry for entry in scored if entry[1] > minimum),
            key=lambda entry: (
                -entry[1],
                attachment_orders[entry[0].attachment_ref],
                entry[0].ordinal,
                entry[0].chunk_id,
            ),
        )[:limit]
    ]


def _rrf_scores(
    rankings: Iterable[Sequence[AttachmentTargetedChunkV1]], *, rrf_k: int
) -> dict[str, float]:
    fused: dict[str, float] = {}
    for ranking in rankings:
        for rank, chunk in enumerate(ranking, start=1):
            fused[chunk.chunk_id] = fused.get(chunk.chunk_id, 0.0) + 1.0 / (rrf_k + rank)
    return fused


@dataclass(frozen=True)
class _ExpandedCandidate:
    chunk: AttachmentTargetedChunkV1
    attachment_order: int
    lexical_score: float
    semantic_score: float | None
    fused_score: float
    protected_exact_match: bool
    neighbor_of_chunk_id: str | None = None


def _expand_neighbours(
    primary: Sequence[_RankedCandidate],
    chunks: Sequence[AttachmentTargetedChunkV1],
    attachment_orders: dict[str, int],
) -> list[_ExpandedCandidate]:
    by_attachment_ordinal = {(chunk.attachment_ref, chunk.ordinal): chunk for chunk in chunks}
    selected: dict[str, _ExpandedCandidate] = {
        item.chunk.chunk_id: _ExpandedCandidate(
            chunk=item.chunk,
            attachment_order=item.attachment_order,
            lexical_score=item.lexical_score,
            semantic_score=item.semantic_score,
            fused_score=item.fused_score,
            protected_exact_match=item.protected_exact_match,
        )
        for item in primary
    }
    for item in primary:
        for ordinal in (item.chunk.ordinal - 1, item.chunk.ordinal + 1):
            neighbour = by_attachment_ordinal.get((item.chunk.attachment_ref, ordinal))
            if neighbour is None or neighbour.chunk_id in selected:
                continue
            selected[neighbour.chunk_id] = _ExpandedCandidate(
                chunk=neighbour,
                attachment_order=attachment_orders[neighbour.attachment_ref],
                lexical_score=0.0,
                semantic_score=None,
                fused_score=0.0,
                protected_exact_match=False,
                neighbor_of_chunk_id=item.chunk.chunk_id,
            )
    # Keep primary relevance order, then put each context chunk at its natural source position.
    return sorted(
        selected.values(),
        key=lambda item: (
            item.neighbor_of_chunk_id is not None,
            not item.protected_exact_match,
            -item.fused_score,
            item.attachment_order,
            item.chunk.ordinal,
            item.chunk.chunk_id,
        ),
    )


def _apply_context_budget(
    candidates: Sequence[_ExpandedCandidate],
    max_context_tokens: int,
) -> list[_ExpandedCandidate]:
    selected: list[_ExpandedCandidate] = []
    used = 0
    for item in candidates:
        cost = item.chunk.token_estimate or max(estimate_tokens(item.chunk.text), 1)
        if used + cost > max_context_tokens:
            continue
        selected.append(item)
        used += cost
    return selected


def _decision(
    outcome: Literal["empty", "low_confidence"],
    reason_codes: tuple[str, ...],
    universe: AttachmentRetrievalUniverseV1,
    policy: AttachmentTargetedRetrievalPolicyV1,
) -> AttachmentTargetedRetrievalDecisionV1:
    return AttachmentTargetedRetrievalDecisionV1(
        outcome=outcome,
        reason_codes=reason_codes,
        universe_hash=universe.universe_hash,
        policy_version=policy.policy_version,
    )


def _exact_only_decision(
    exact_ids: set[str],
    chunks: Sequence[AttachmentTargetedChunkV1],
    universe: AttachmentRetrievalUniverseV1,
    policy: AttachmentTargetedRetrievalPolicyV1,
) -> AttachmentTargetedRetrievalDecisionV1:
    attachment_orders = universe.attachment_order_by_ref
    primary = [
        _RankedCandidate(
            chunk=chunk,
            attachment_order=attachment_orders[chunk.attachment_ref],
            lexical_score=lexical_score("", chunk.text),
            semantic_score=None,
            fused_score=1.0,
            protected_exact_match=True,
        )
        for chunk in chunks
        if chunk.chunk_id in exact_ids
    ]
    primary.sort(key=lambda item: (item.attachment_order, item.chunk.ordinal, item.chunk.chunk_id))
    selected = _expand_neighbours(
        primary[: policy.final_evidence_chunk_limit],
        chunks,
        attachment_orders,
    )
    bounded = _apply_context_budget(selected, policy.max_context_tokens)
    if not bounded:
        return _decision(
            "low_confidence",
            ("ATTACHMENT_TARGETED_CONTEXT_BUDGET_EXHAUSTED",),
            universe,
            policy,
        )
    ranked = tuple(
        AttachmentTargetedRankedChunkV1(
            chunk=item.chunk,
            rank=rank,
            fused_score=item.fused_score,
            lexical_score=item.lexical_score,
            semantic_score=item.semantic_score,
            protected_exact_match=item.protected_exact_match,
            neighbor_of_chunk_id=item.neighbor_of_chunk_id,
        )
        for rank, item in enumerate(bounded, start=1)
    )
    return AttachmentTargetedRetrievalDecisionV1(
        outcome="hits",
        reason_codes=("ATTACHMENT_TARGETED_EXACT_MATCH_SEMANTIC_NOT_REQUIRED",),
        universe_hash=universe.universe_hash,
        policy_version=policy.policy_version,
        chunks=ranked,
        context_tokens=sum(item.chunk.token_estimate for item in ranked),
    )
