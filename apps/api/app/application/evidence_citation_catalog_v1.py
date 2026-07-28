"""Evidence-owned projection of governed items into the Delivery citation catalog."""

from __future__ import annotations

from app.domain.agent_run.delivery_v1 import (
    CitationCatalogItemV1,
    CitationCatalogV1,
)
from app.domain.agent_run.evidence import GovernedEvidenceBundle, GovernedEvidenceItem
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.evidence.candidates import (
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
        items = tuple(
            item
            for governed_item in sorted(bundle.items, key=lambda value: value.evidence_id)
            if (item := _catalog_item(governed_item)) is not None
        )
        return CitationCatalogV1(
            evidence_bundle_ref=ArtifactRef(
                artifact_id=bundle.bundle_id,
                revision=bundle.revision,
                artifact_hash=bundle.bundle_hash,
            ),
            items=items,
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


def _primary_source_id(item: GovernedEvidenceItem) -> str:
    return sorted(
        item.candidate.provenance,
        key=lambda value: (
            value.source_kind,
            value.source_id,
            value.source_version,
        ),
    )[0].source_id
