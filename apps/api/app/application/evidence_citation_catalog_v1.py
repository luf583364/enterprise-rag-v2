"""Evidence-owned projection of governed items into the Delivery citation catalog."""

from __future__ import annotations

from app.domain.agent_run.delivery_ports import (
    SERVER_CITATION_RETENTION,
    ServerCitationCatalogEntryV1,
    ServerCitationCatalogV1,
)
from app.domain.agent_run.delivery_v1 import (
    CitationCatalogItemV1,
    CitationCatalogV1,
)
from app.domain.agent_run.evidence import GovernedEvidenceBundle, GovernedEvidenceItem
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.evidence.candidates import (
    AttachmentChunkSupportContentV1,
    AttachmentRetrievedChunkSupportContentV1,
    BusinessRecordContent,
    DocumentSupportContent,
    MetricObservationContent,
)
from app.domain.query_routing.hashing import canonical_sha256


class EvidenceCitationCatalogBuilderV1:
    """Publish citation-safe locators without rebuilding Evidence in Delivery.

    Context references intentionally have no answer-facing citation shape.  A
    verified claim that depends on one therefore remains unclosed and is
    refused by the Delivery planner instead of being mislabeled as a document
    or database citation.
    """

    def build(self, bundle: GovernedEvidenceBundle) -> CitationCatalogV1:
        """Compatibility projection for consumers that only need public locators."""

        return self.build_server_catalog(bundle).public_catalog

    def build_server_catalog(
        self,
        bundle: GovernedEvidenceBundle,
        *,
        require_knowledge_base_lineage: bool = False,
    ) -> ServerCitationCatalogV1:
        """Build the public and private catalogs in one deterministic pass.

        A bundle becomes lineaged when any document item carries immutable KB
        lineage.  Mixed lineaged/legacy document results are rejected, because
        a missing lineage would otherwise look like an approved legacy
        citation.  The explicit requirement closes the same gap for a pinned
        request whose only document item was maliciously stripped.
        """

        ordered = tuple(sorted(bundle.items, key=lambda value: value.evidence_id))
        document_items = tuple(
            item for item in ordered if isinstance(item.candidate.content, DocumentSupportContent)
        )
        lineaged = require_knowledge_base_lineage or any(
            item.candidate.content.knowledge_base_lineage is not None for item in document_items
        )
        entries: list[ServerCitationCatalogEntryV1] = []
        for governed_item in ordered:
            content = governed_item.candidate.content
            if isinstance(content, DocumentSupportContent):
                lineage = content.knowledge_base_lineage
                if lineaged and lineage is None:
                    raise ValueError("every document citation requires exact lineage")
                if lineage is not None:
                    _validate_document_lineage(governed_item)
            else:
                lineage = None
            citation = _catalog_item(governed_item)
            if citation is not None:
                entries.append(
                    ServerCitationCatalogEntryV1(
                        citation=citation,
                        knowledge_base_lineage=lineage,
                    )
                )
        public_catalog = CitationCatalogV1(
            evidence_bundle_ref=ArtifactRef(
                artifact_id=bundle.bundle_id,
                revision=bundle.revision,
                artifact_hash=bundle.bundle_hash,
            ),
            items=tuple(entry.citation for entry in entries),
        )
        return ServerCitationCatalogV1(
            public_catalog=public_catalog,
            entries=tuple(entries),
            created_at=bundle.built_at,
            retain_until=bundle.built_at + SERVER_CITATION_RETENTION,
        )


def _catalog_item(item: GovernedEvidenceItem) -> CitationCatalogItemV1 | None:
    content = item.candidate.content
    source_type: str
    fields: dict[str, object | None]

    if isinstance(content, DocumentSupportContent):
        source_type = content.source_type
        fields = {
            "file_id": content.file_id,
            "file_name": content.file_name,
            "page": content.page,
            "table_id": content.table_id,
            "source_span": content.source_span,
            "preview_text": content.text[:1_000],
            "score": content.retrieval_score,
        }
    elif isinstance(content, BusinessRecordContent):
        source_type = "db_row"
        fields = {
            "table_id": _primary_source_id(item),
            "source_span": f"record:{content.record_id}",
        }
    elif isinstance(content, MetricObservationContent):
        source_type = "analytics_snapshot"
        fields = {
            "table_id": _primary_source_id(item),
            "source_span": f"metric:{content.metric_id}",
        }
    elif isinstance(
        content,
        (AttachmentChunkSupportContentV1, AttachmentRetrievedChunkSupportContentV1),
    ):
        source_type = "temporary_attachment"
        fields = {
            "file_id": content.attachment_ref,
            "file_name": content.file_name,
            "page": content.page,
            "table_id": content.table_id,
            "source_span": _attachment_source_span(content),
            "preview_text": content.text[:1_000],
            "score": (
                content.fused_score
                if isinstance(content, AttachmentRetrievedChunkSupportContentV1)
                else None
            ),
        }
    else:
        return None

    citation_id = (
        "citation-"
        + canonical_sha256(
            {
                "evidence_id": item.evidence_id,
                "evidence_hash": item.evidence_hash,
                "source_type": source_type,
                "locator": fields,
            }
        )[:24]
    )
    return CitationCatalogItemV1(
        evidence_id=item.evidence_id,
        citation_id=citation_id,
        source_type=source_type,
        **fields,
    )


def _attachment_source_span(
    content: AttachmentChunkSupportContentV1 | AttachmentRetrievedChunkSupportContentV1,
) -> str:
    parts = [content.source_span or f"segment:{content.segment_id}"]
    if content.sheet_name is not None:
        parts.append(f"sheet:{content.sheet_name}")
    if content.row_start is not None and content.row_end is not None:
        parts.append(f"rows:{content.row_start}-{content.row_end}")
    if content.char_start is not None and content.char_end is not None:
        parts.append(f"chars:{content.char_start}-{content.char_end}")
    return " | ".join(parts)


def _primary_source_id(item: GovernedEvidenceItem) -> str:
    return sorted(
        item.candidate.provenance,
        key=lambda value: (
            value.source_kind,
            value.source_id,
            value.source_version,
        ),
    )[0].source_id


def _validate_document_lineage(item: GovernedEvidenceItem) -> None:
    content = item.candidate.content
    if not isinstance(content, DocumentSupportContent):
        raise TypeError("document lineage validation requires document support")
    lineage = content.knowledge_base_lineage
    if lineage is None:
        raise ValueError("every document citation requires exact lineage")
    if content.knowledge_base_id != lineage.kb_id:
        raise ValueError("server Citation lineage KB binding mismatch")
    if content.file_id != lineage.document_id:
        raise ValueError("server Citation lineage document binding mismatch")
    if content.source_type != lineage.source_kind:
        raise ValueError("server Citation lineage source binding mismatch")
    expected_index_version = (
        lineage.document_index_version_id
        if lineage.source_kind == "chunk"
        else lineage.table_fact_index_version_id
    )
    if not any(
        source.document_id == lineage.document_id and source.index_version == expected_index_version
        for source in item.candidate.provenance
    ):
        raise ValueError("server Citation lineage provenance binding mismatch")
