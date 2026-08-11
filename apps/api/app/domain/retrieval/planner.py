"""Retrieval planner (P3): structured table-facts first, vector as fallback.

The plan order encodes the C-row / D5 layering: a "company → models" question is
answered from the exact `TableFactRepository` (never vector-similar to another
company), and vector chunk retrieval supplements/falls back. Company detection is
deterministic — an exact substring match against the companies that actually
exist in the table-fact store — never an LLM guess and never a fabricated
company. Pure orchestration over the existing repo + vector store; no business
semantics invented here.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.domain.retrieval.identifiers import MAX_IDENTIFIER_MATCHES
from app.domain.table_facts.models import TableFact
from app.domain.table_facts.repository import TableFactRepository
from app.infrastructure.vector.base import ScoredRecord, VectorStore


@dataclass(frozen=True)
class RetrievalIndexBinding:
    """One request-local collection/version resolution."""

    collection: str
    index_version: str | None

    def __post_init__(self) -> None:
        if not self.collection.strip():
            raise ValueError("retrieval index collection is required")
        if self.index_version is not None and not self.index_version.strip():
            raise ValueError("retrieval index version must be non-empty when present")


class RetrievalPlanner:
    def __init__(
        self,
        table_fact_repo: TableFactRepository,
        vector_store: VectorStore,
        *,
        collection: str,
        collection_resolver: Callable[[str | None], str] | None = None,
        index_binding_resolver: (Callable[[str | None], RetrievalIndexBinding] | None) = None,
        is_file_enabled: Callable[[str, str], bool] | None = None,
        identifier_hybrid_enabled: bool = False,
    ) -> None:
        if collection_resolver is not None and index_binding_resolver is not None:
            raise ValueError("configure one retrieval index resolver")
        self._repo = table_fact_repo
        self._vector = vector_store
        self._collection = collection
        self._collection_resolver = collection_resolver
        self._index_binding_resolver = index_binding_resolver
        self._is_file_enabled = is_file_enabled or (lambda _kb_id, _file_id: True)
        self._identifier_hybrid_enabled = identifier_hybrid_enabled

    def plan(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        top_k: int = 5,
        metadata_filter: dict[str, object] | None = None,
    ) -> EvidencePack:
        detected = company or self._detect_company(query, kb_id)

        items: list[EvidenceItem] = []
        table_fact_hits = 0
        if detected and not metadata_filter:
            facts = [
                fact
                for fact in self._repo.query_by_company(kb_id, detected)
                if self._is_file_enabled(fact.kb_id, fact.file_id)
            ]
            items.extend(_evidence_from_fact(f) for f in facts)
            table_fact_hits = len(facts)

        where: dict[str, object] = {"kb_id": kb_id, "enabled": True}
        where.update(_validated_metadata_filter(metadata_filter))
        index_binding = self._resolve_index_binding(kb_id)
        exact: list[ScoredRecord] = []
        if self._identifier_hybrid_enabled:
            exact = self._vector.query_identifiers(
                index_binding.collection,
                query,
                top_k=max(top_k, MAX_IDENTIFIER_MATCHES),
                where=where,
            )
            exact.sort(key=_identifier_source_order_key)
        scored = exact or self._vector.query(
            index_binding.collection,
            query,
            top_k=top_k,
            where=where,
        )
        items.extend(_evidence_from_chunk(s) for s in scored)

        return EvidencePack(
            query=query,
            index_version=index_binding.index_version,
            items=items,
            table_fact_hits=table_fact_hits,
            vector_hits=len(scored),
            detected_company=detected,
        )

    def _detect_company(self, query: str, kb_id: str) -> str | None:
        companies = {
            fact.company
            for fact in self._repo.all(kb_id)
            if fact.company and self._is_file_enabled(fact.kb_id, fact.file_id)
        }
        # longest match first so "宝武碳业" wins over a substring "宝武"
        for company in sorted(companies, key=len, reverse=True):
            if company in query:
                return company
        return None

    def _resolve_collection(self, kb_id: str | None) -> str:
        if self._collection_resolver is None:
            return self._collection
        return self._collection_resolver(kb_id)

    def _resolve_index_binding(self, kb_id: str | None) -> RetrievalIndexBinding:
        if self._index_binding_resolver is not None:
            return self._index_binding_resolver(kb_id)
        return RetrievalIndexBinding(
            collection=self._resolve_collection(kb_id),
            index_version=None,
        )


_ALLOWED_METADATA_FILTERS = {
    "product_master_id",
    "document_validity_status",
    "confidentiality_level",
    "file_name_contains_any",
    "document_date_range",
}

_NATURAL_PART_RE = re.compile(r"(\d+)")


def _identifier_source_order_key(item: ScoredRecord) -> tuple[object, ...]:
    """Keep equally exact structured matches in deterministic source-row order."""

    metadata = item.record.metadata
    source_row = str(
        metadata.get("row_id") or metadata.get("source_span") or item.record.id
    )
    return (
        -item.score,
        str(metadata.get("file_id") or ""),
        str(metadata.get("table_id") or ""),
        _natural_key(source_row),
        item.record.id,
    )


def _natural_key(value: str) -> tuple[tuple[int, int | str], ...]:
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in _NATURAL_PART_RE.split(value.casefold())
        if part
    )


def _validated_metadata_filter(value: dict[str, object] | None) -> dict[str, object]:
    if not value:
        return {}
    unknown = set(value) - _ALLOWED_METADATA_FILTERS
    if unknown:
        raise ValueError(f"unsupported retrieval metadata filters: {sorted(unknown)}")
    return {key: item for key, item in value.items() if item is not None}


def _evidence_from_fact(fact: TableFact) -> EvidenceItem:
    # row_text carries the *complete* row (型号 + 牌号 + all spec columns);
    # product_model/specification alone drop 牌号, which then never reaches the
    # generator or the citation preview. Prefer row_text; fall back to the
    # assembled form only when a fact predates row_text capture.
    if fact.row_text.strip():
        text = "; ".join(p for p in (fact.company, fact.row_text.strip()) if p)
    else:
        spec = "; ".join(f"{k}={v}" for k, v in fact.specification.items())
        text = "; ".join(p for p in (fact.company, fact.product_model, spec) if p)
    return EvidenceItem(
        text=text,
        score=fact.confidence,
        retrieval_score=fact.confidence,
        source_type="table_fact",
        kb_id=fact.kb_id,
        file_id=fact.file_id,
        page=fact.page,
        sheet_name=fact.sheet_name,
        table_id=fact.table_id,
        row_id=fact.row_id,
        source_span=fact.source_span,
    )


def _evidence_from_chunk(scored: ScoredRecord) -> EvidenceItem:
    meta = scored.record.metadata
    return EvidenceItem(
        text=scored.record.text,
        score=scored.score,
        retrieval_score=scored.score,
        source_type="chunk",
        kb_id=str(meta.get("kb_id", "")),
        file_id=str(meta.get("file_id", "")),
        file_name=meta.get("file_name"),
        page=meta.get("page"),
        sheet_name=meta.get("sheet_name"),
        table_id=meta.get("table_id"),
        row_id=meta.get("row_id"),
        source_span=meta.get("source_span"),
    )
