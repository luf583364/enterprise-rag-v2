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
import time
from collections.abc import Callable
from dataclasses import dataclass

from app.domain.generation.evidence_table import (
    spreadsheet_section_anchor,
    spreadsheet_section_for_row,
)
from app.domain.knowledge_base.documents import ContentVersionManifestItem
from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError
from app.domain.knowledge_base.snapshots import KnowledgeBaseSnapshotRef
from app.domain.retrieval.evidence import (
    EvidenceItem,
    EvidencePack,
    KnowledgeBaseEvidenceLineageV1,
)
from app.domain.retrieval.identifiers import MAX_IDENTIFIER_MATCHES
from app.domain.retrieval.business_terms import search_terms
from app.domain.retrieval.metadata_filter import matches_vector_metadata
from app.domain.retrieval.request_context import RetrievalRequestContext
from app.domain.retrieval.table_text_renderer import has_repeated_caption_headers
from app.domain.table_facts.models import TableFact
from app.domain.table_facts.repository import TableFactRepository
from app.domain.retrieval.vector_store_port import ScoredRecord, VectorStore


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
        require_pinned_artifacts: bool = False,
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
        self._require_pinned_artifacts = require_pinned_artifacts

    def plan(
        self,
        query: str,
        kb_id: str,
        *,
        company: str | None = None,
        top_k: int = 5,
        metadata_filter: dict[str, object] | None = None,
        index_binding: RetrievalIndexBinding | None = None,
        document_chunk_ids: tuple[str, ...] | None = None,
        table_facts: tuple[TableFact, ...] | None = None,
        snapshot_ref: KnowledgeBaseSnapshotRef | None = None,
        content_version_manifest: tuple[ContentVersionManifestItem, ...] | None = None,
        request_context: RetrievalRequestContext | None = None,
    ) -> EvidencePack:
        started = time.monotonic()
        if request_context is not None:
            request_context.require_query(query)
        pinned_inputs = (
            index_binding,
            document_chunk_ids,
            table_facts,
            snapshot_ref,
            content_version_manifest,
        )
        if any(item is not None for item in pinned_inputs) and not all(
            item is not None for item in pinned_inputs
        ):
            raise ValueError(
                "pinned document, table-fact, snapshot and manifest artifacts "
                "must be supplied together"
            )
        if self._require_pinned_artifacts and index_binding is None:
            raise ValueError("pinned retrieval artifacts are required")
        pinned = index_binding is not None
        candidate_facts = tuple(table_facts or ()) if pinned else ()
        manifest_by_document: dict[str, ContentVersionManifestItem] = {}
        if pinned:
            assert snapshot_ref is not None
            assert content_version_manifest is not None
            assert index_binding is not None
            assert document_chunk_ids is not None
            if (
                snapshot_ref.kb_id != kb_id
                or snapshot_ref.content_version_id == ""
                or index_binding.index_version != snapshot_ref.document_index_version_id
            ):
                raise ValueError("pinned evidence lineage binding mismatch")
            manifest_by_document = {item.document_id: item for item in content_version_manifest}
            if (
                document_chunk_ids != tuple(sorted(set(document_chunk_ids)))
                or len(manifest_by_document) != len(content_version_manifest)
                or any(not item.enabled for item in content_version_manifest)
                or any(
                    fact.kb_id != kb_id or fact.file_id not in manifest_by_document
                    for fact in candidate_facts
                )
            ):
                raise ValueError("pinned evidence lineage binding mismatch")
            if snapshot_ref.excluded_document_ids:
                excluded = set(snapshot_ref.excluded_document_ids)
                if not excluded < manifest_by_document.keys():
                    raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_DOCUMENT_SCOPE_UNAVAILABLE")
                candidate_facts = tuple(
                    fact for fact in candidate_facts if fact.file_id not in excluded
                )
        vector_only = request_context is not None and request_context.vector_only
        detected = (
            None
            if vector_only
            else company
            or self._detect_company(
                query,
                kb_id,
                facts=candidate_facts if pinned else None,
            )
        )

        items: list[EvidenceItem] = []
        table_fact_hits = 0
        if detected and not metadata_filter:
            facts = (
                [
                    fact
                    for fact in candidate_facts
                    if fact.company == detected
                    and fact.product_model
                    and self._fact_is_available(fact, kb_id)
                ]
                if pinned
                else [
                    fact
                    for fact in self._repo.query_by_company(kb_id, detected)
                    if self._fact_is_available(fact, kb_id)
                ]
            )
            items.extend(
                _evidence_from_fact(
                    fact,
                    lineage=(
                        _lineage_for_document(
                            snapshot_ref,
                            manifest_by_document,
                            document_id=fact.file_id,
                            source_kind="table_fact",
                            table_fact_index_version_id=(snapshot_ref.table_fact_index_version_id),
                            table_fact_id=fact.fact_id,
                        )
                        if snapshot_ref is not None
                        else None
                    ),
                )
                for fact in facts
            )
            table_fact_hits = len(facts)

        where: dict[str, object] = {"kb_id": kb_id, "enabled": True}
        where.update(_validated_metadata_filter(metadata_filter))
        if pinned and snapshot_ref.excluded_document_ids:
            allowed = tuple(doc for doc in manifest_by_document if doc not in excluded)
            if "file_id_in" in where:
                allowed = tuple(doc for doc in allowed if doc in where["file_id_in"])
            where["file_id_in"] = allowed
        resolved_index_binding = index_binding or self._resolve_index_binding(kb_id)
        exact: list[ScoredRecord] = []
        lexical_latency_ms = 0
        use_keyword_rules = self._identifier_hybrid_enabled and not vector_only
        if use_keyword_rules:
            lexical_started = time.monotonic()
            identifier_options = {}
            if request_context is not None and request_context.diversify_identifier_sources:
                identifier_options["diversify_sources"] = True
            exact = self._available_records(
                self._vector.query_identifiers(
                    resolved_index_binding.collection,
                    query,
                    top_k=max(top_k, MAX_IDENTIFIER_MATCHES),
                    where=where,
                    **identifier_options,
                ),
                kb_id,
                strict_identity=pinned,
            )
            exact.sort(key=_identifier_source_order_key)
            lexical_latency_ms = max(0, int((time.monotonic() - lexical_started) * 1000))
        dense_latency_ms = 0
        if exact:
            scored = exact
        else:
            dense_started = time.monotonic()
            vector_query = (
                self._vector.query_prepared(
                    resolved_index_binding.collection,
                    query,
                    request_context,
                    top_k=top_k,
                    where=where,
                )
                if request_context is not None
                else self._vector.query(
                    resolved_index_binding.collection,
                    query,
                    top_k=top_k,
                    where=where,
                )
            )
            scored = self._available_records(
                vector_query,
                kb_id,
                strict_identity=pinned,
            )
            dense_latency_ms = max(0, int((time.monotonic() - dense_started) * 1000))
            terms = search_terms(query, kb_id) if use_keyword_rules else ()
            if terms:
                lexical_started = time.monotonic()
                lexical_hits = self._vector.query_terms(
                    resolved_index_binding.collection,
                    query,
                    terms,
                    where=where,
                    top_k=min(2, max(1, top_k // 2)),
                )
                extra = self._available_records(lexical_hits, kb_id, strict_identity=pinned)
                # Keep dense candidates from the original question alongside exact terminology.
                by_id = {hit.record.id: hit for hit in scored}
                matched_ids = {hit.record.id for hit in extra}
                scored = (
                    [by_id.get(hit.record.id, hit) for hit in extra]
                    + [hit for hit in scored if hit.record.id not in matched_ids]
                )[:top_k]
                lexical_latency_ms += max(0, int((time.monotonic() - lexical_started) * 1000))
        if (metadata_filter or "file_id_in" in where) and any(
            not matches_vector_metadata(hit.record.metadata, where) for hit in scored
        ):
            raise ValueError("retrieval result violates requested metadata scope")
        if pinned:
            allowed_chunk_ids = set(document_chunk_ids or ())
            if any(item.record.id not in allowed_chunk_ids for item in scored):
                raise ValueError("pinned evidence chunk is outside the document index artifact")
        items.extend(
            _evidence_from_chunk(
                item,
                lineage=(
                    _lineage_for_scored_record(
                        snapshot_ref,
                        manifest_by_document,
                        item,
                    )
                    if snapshot_ref is not None
                    else None
                ),
            )
            for item in scored
        )

        return EvidencePack(
            query=query,
            index_version=resolved_index_binding.index_version,
            items=items,
            table_fact_hits=table_fact_hits,
            vector_hits=len(scored),
            detected_company=detected,
            embedding_fingerprint=(
                request_context.embedding_fingerprint if request_context is not None else ""
            ),
            embedding_call_count=(
                request_context.embedding_call_count if request_context is not None else 0
            ),
            embedding_latency_ms=(
                request_context.embedding_latency_ms if request_context is not None else 0
            ),
            dense_latency_ms=dense_latency_ms,
            lexical_latency_ms=lexical_latency_ms,
            hybrid_latency_ms=max(0, int((time.monotonic() - started) * 1000)),
        )

    def prepare_request_context(self, query: str) -> RetrievalRequestContext:
        """Compute the query embedding once before parallel per-KB recall."""

        return self._vector.prepare_query(query)

    def table_start_context(
        self,
        items: list[EvidenceItem],
        *,
        index_binding: RetrievalIndexBinding,
        document_chunk_ids: tuple[str, ...],
        snapshot_ref: KnowledgeBaseSnapshotRef,
        content_version_manifest: tuple[ContentVersionManifestItem, ...],
        metadata_filter: dict[str, object] | None = None,
    ) -> dict[tuple[str, str], list[EvidenceItem]]:
        """Read bounded original starting rows for malformed legacy table text.

        Uses the same immutable collection and scope as the semantic read. No
        query rewrite, re-embedding, active-release resolution or inferred header.
        """
        targets = {
            (item.file_id, item.table_id)
            for item in items
            if item.source_type == "chunk"
            and item.table_id
            and item.row_id
            and has_repeated_caption_headers(item.text)
        }
        if not targets:
            return {}
        if len(targets) > 4:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_TABLE_CONTEXT_BUDGET_EXCEEDED")
        if index_binding.index_version != snapshot_ref.document_index_version_id:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_TABLE_CONTEXT_BINDING_MISMATCH")
        manifest = {
            item.document_id: item
            for item in content_version_manifest
            if item.enabled and item.document_id not in snapshot_ref.excluded_document_ids
        }
        allowed = set(document_chunk_ids)
        where: dict[str, object] = {"kb_id": snapshot_ref.kb_id, "enabled": True}
        where.update(_validated_metadata_filter(metadata_filter))
        context: dict[tuple[str, str], list[EvidenceItem]] = {}
        for file_id in sorted({file_id for file_id, _ in targets}):
            if file_id not in manifest or not self._is_file_enabled(snapshot_ref.kb_id, file_id):
                raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_TABLE_CONTEXT_UNAVAILABLE")
            # The extra row detects overflow without ever fetching a whole file.
            records = self._vector.list_by_file(
                index_binding.collection, file_id, kb_id=snapshot_ref.kb_id, limit=513
            )
            if len(records) > 512:
                raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_TABLE_CONTEXT_BUDGET_EXCEEDED")
            if any(
                record.id not in allowed
                or record.metadata.get("file_id") != file_id
                or record.metadata.get("kb_id") != snapshot_ref.kb_id
                for record in records
            ):
                raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_TABLE_CONTEXT_BINDING_MISMATCH")
            for key in sorted(targets):
                if key[0] != file_id:
                    continue
                rows = [
                    ScoredRecord(record=record, score=0.0)
                    for record in records
                    if record.metadata.get("table_id") == key[1]
                    and record.metadata.get("chunk_type") == "table_text"
                    and record.metadata.get("row_id")
                ]
                rows.sort(key=_identifier_source_order_key)
                first_row_ids = list(dict.fromkeys(row.record.metadata["row_id"] for row in rows))[
                    :2
                ]
                rows = [row for row in rows if row.record.metadata["row_id"] in first_row_ids]
                if any(not matches_vector_metadata(row.record.metadata, where) for row in rows):
                    # Do not replace a filtered header with a later ordinary row.
                    raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_TABLE_CONTEXT_UNAVAILABLE")
                rows = self._available_records(rows, snapshot_ref.kb_id, strict_identity=True)
                if not rows:
                    raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_TABLE_CONTEXT_UNAVAILABLE")
                context[key] = [
                    _evidence_from_chunk(
                        row, lineage=_lineage_for_scored_record(snapshot_ref, manifest, row)
                    )
                    for row in rows
                ]
        return context

    def spreadsheet_section_context(
        self,
        anchors: list[EvidenceItem],
        *,
        index_binding: RetrievalIndexBinding,
        document_chunk_ids: tuple[str, ...],
        snapshot_ref: KnowledgeBaseSnapshotRef,
        content_version_manifest: tuple[ContentVersionManifestItem, ...],
        metadata_filter: dict[str, object] | None = None,
    ) -> dict[tuple[str, ...], list[EvidenceItem]]:
        if index_binding.index_version != snapshot_ref.document_index_version_id:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_TABLE_CONTEXT_BINDING_MISMATCH")
        manifest = {
            item.document_id: item
            for item in content_version_manifest
            if item.enabled and item.document_id not in snapshot_ref.excluded_document_ids
        }
        allowed = set(document_chunk_ids)
        targets = {}
        for anchor in anchors:
            section = spreadsheet_section_anchor(anchor)
            lineage = anchor.knowledge_base_lineage
            if (
                section is None
                or lineage is None
                or not anchor.table_id
                or not anchor.row_id
                or anchor.file_id not in manifest
            ):
                continue
            prefix = f"{anchor.file_id}:{anchor.table_id}:table_text:"
            if lineage.chunk_id != prefix + anchor.row_id or lineage.chunk_id not in allowed:
                continue
            record_id = prefix + section[1]
            if record_id in allowed:
                targets[record_id] = anchor
        if not targets:
            return {}
        where = {"kb_id": snapshot_ref.kb_id, "enabled": True, "source_type": "xlsx"}
        where.update(_validated_metadata_filter(metadata_filter))
        context = {}
        records = self._vector.list_by_ids(
            index_binding.collection, tuple(targets), kb_id=snapshot_ref.kb_id
        )
        for record in records:
            anchor = targets.get(record.id)
            if anchor is None or record.metadata.get("chunk_type") != "table_text":
                raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_TABLE_CONTEXT_BINDING_MISMATCH")
            if not matches_vector_metadata(record.metadata, where):
                continue
            scored = ScoredRecord(record=record, score=anchor.score)
            if not self._available_records([scored], snapshot_ref.kb_id, strict_identity=True):
                continue
            data = _evidence_from_chunk(
                scored, lineage=_lineage_for_scored_record(snapshot_ref, manifest, scored)
            )
            if spreadsheet_section_for_row(anchor, data) is not None:
                key = (anchor.kb_id, anchor.file_id, anchor.table_id or "", anchor.row_id or "")
                context[key] = [anchor, data]
        return context

    def _detect_company(
        self,
        query: str,
        kb_id: str,
        *,
        facts: tuple[TableFact, ...] | None = None,
    ) -> str | None:
        companies = {
            fact.company
            for fact in (facts if facts is not None else tuple(self._repo.all(kb_id)))
            if fact.company and self._fact_is_available(fact, kb_id)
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

    def _available_records(
        self,
        records: list[ScoredRecord],
        requested_kb_id: str,
        *,
        strict_identity: bool = False,
    ) -> list[ScoredRecord]:
        """Recheck mutable document availability after backend retrieval.

        Vector metadata is only a stale, derived hint.  A tombstone or emergency
        disable committed after indexing must therefore win even while the old
        vector remains physically present and still carries ``enabled=true``.
        Missing or cross-KB identity is denied before the callback is invoked.
        Callback failures deliberately propagate so governed callers fail closed.
        """

        available: list[ScoredRecord] = []
        for item in records:
            metadata = item.record.metadata
            kb_id = metadata.get("kb_id")
            file_id = metadata.get("file_id")
            if not isinstance(kb_id, str) or not isinstance(file_id, str):
                if strict_identity:
                    raise ValueError("pinned evidence lineage binding mismatch")
                continue
            if kb_id != requested_kb_id or not file_id.strip():
                if strict_identity:
                    raise ValueError("pinned evidence lineage binding mismatch")
                continue
            if self._is_file_enabled(kb_id, file_id) is True:
                available.append(item)
        return available

    def _fact_is_available(self, fact: TableFact, requested_kb_id: str) -> bool:
        if (
            fact.kb_id != requested_kb_id
            or not isinstance(fact.file_id, str)
            or not fact.file_id.strip()
        ):
            return False
        return self._is_file_enabled(fact.kb_id, fact.file_id) is True


_ALLOWED_METADATA_FILTERS = {
    "file_id_in",
    "source_span_in",
    "revision_content_hash",
    "revision_id",
    "file_id",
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
    source_row = str(metadata.get("row_id") or metadata.get("source_span") or item.record.id)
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
    if "file_id_in" in value and (
        not isinstance(value["file_id_in"], tuple)
        or not value["file_id_in"]
        or any(not isinstance(doc, str) or not doc.strip() for doc in value["file_id_in"])
    ):
        raise ValueError("invalid document selection")
    if "source_span_in" in value and (
        not isinstance(value["source_span_in"], (list, tuple))
        or not value["source_span_in"]
        or any(not isinstance(s, str) or not s.strip() for s in value["source_span_in"])
    ):
        raise ValueError("invalid source span selection")
    return {key: item for key, item in value.items() if item is not None}


def _evidence_from_fact(
    fact: TableFact,
    *,
    lineage: KnowledgeBaseEvidenceLineageV1 | None = None,
) -> EvidenceItem:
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
        index_version=(lineage.document_index_version_id if lineage is not None else None),
        knowledge_base_lineage=lineage,
    )


def _evidence_from_chunk(
    scored: ScoredRecord,
    *,
    lineage: KnowledgeBaseEvidenceLineageV1 | None = None,
) -> EvidenceItem:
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
        index_version=(lineage.document_index_version_id if lineage is not None else None),
        knowledge_base_lineage=lineage,
    )


def _lineage_for_scored_record(
    snapshot_ref: KnowledgeBaseSnapshotRef,
    manifest_by_document: dict[str, ContentVersionManifestItem],
    scored: ScoredRecord,
) -> KnowledgeBaseEvidenceLineageV1:
    metadata = scored.record.metadata
    document_id = metadata.get("document_id")
    file_id = metadata.get("file_id")
    item = manifest_by_document.get(str(document_id or ""))
    if (
        not isinstance(document_id, str)
        or not isinstance(file_id, str)
        or document_id != file_id
        or item is None
        or metadata.get("kb_id") != snapshot_ref.kb_id
        or metadata.get("revision_id") != item.revision_id
        or metadata.get("revision_content_hash") != item.content_hash
        or metadata.get("content_version_id") != snapshot_ref.content_version_id
        or not scored.record.id.strip()
    ):
        raise ValueError("pinned evidence lineage binding mismatch")
    return _lineage_for_document(
        snapshot_ref,
        manifest_by_document,
        document_id=document_id,
        source_kind="chunk",
        chunk_id=scored.record.id,
    )


def _lineage_for_document(
    snapshot_ref: KnowledgeBaseSnapshotRef,
    manifest_by_document: dict[str, ContentVersionManifestItem],
    *,
    document_id: str,
    source_kind: str,
    chunk_id: str | None = None,
    table_fact_index_version_id: str | None = None,
    table_fact_id: str | None = None,
) -> KnowledgeBaseEvidenceLineageV1:
    item = manifest_by_document.get(document_id)
    if item is None:
        raise ValueError("pinned evidence lineage binding mismatch")
    return KnowledgeBaseEvidenceLineageV1(
        source_kind=source_kind,
        kb_id=snapshot_ref.kb_id,
        kb_release_id=snapshot_ref.release_id,
        content_version_id=snapshot_ref.content_version_id,
        document_index_version_id=snapshot_ref.document_index_version_id,
        document_id=item.document_id,
        document_revision_id=item.revision_id,
        chunk_id=chunk_id,
        table_fact_index_version_id=table_fact_index_version_id,
        table_fact_id=table_fact_id,
        content_hash=item.content_hash,
    )
