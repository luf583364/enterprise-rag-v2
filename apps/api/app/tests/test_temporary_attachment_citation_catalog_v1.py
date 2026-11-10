from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.application.evidence.evidence_citation_catalog_v1 import EvidenceCitationCatalogBuilderV1
from app.domain.agent_run.answer_view_model import CitationItemV2
from app.domain.agent_run.delivery_v1 import CitationCatalogItemV1
from app.schemas.events import CitationItem
from app.tests.test_attachment_full_text_analysis import _request


def test_attachment_evidence_projects_to_native_temporary_attachment_citation() -> None:
    bundle = _request().evidence
    builder = EvidenceCitationCatalogBuilderV1()

    catalog = builder.build_server_catalog(bundle)
    replay = builder.build_server_catalog(bundle)

    assert catalog == replay
    assert len(catalog.entries) == 1
    entry = catalog.entries[0]
    citation = entry.citation
    assert entry.knowledge_base_lineage is None
    assert citation.source_type == "temporary_attachment"
    assert citation.file_id == "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    assert citation.file_name == "manual.docx"
    assert citation.page == 7
    assert citation.source_span == "paragraph:12 | chars:0-8"
    assert citation.preview_text

    public_payload = catalog.public_catalog.model_dump(mode="json")
    serialized = str(public_payload)
    assert "manifest_hash" not in serialized
    assert "parser_name" not in serialized
    assert "chunker_version" not in serialized


def test_existing_citation_shapes_do_not_gain_new_null_fields() -> None:
    catalog_item = CitationCatalogItemV1(
        evidence_id="evidence-document",
        citation_id="citation-document",
        source_type="chunk",
        file_id="file-document",
    )
    answer_item = CitationItemV2.model_validate(
        {**catalog_item.model_dump(mode="json"), "schema_version": "citation-item.v2"}
    )
    legacy_item = CitationItem(
        citation_id="citation-document",
        source_type="chunk",
        file_id="file-document",
    )
    assert "attachment_ref" not in catalog_item.model_dump(mode="json")
    assert "attachment_ref" not in answer_item.model_dump(mode="json")
    assert "attachment_ref" not in legacy_item.model_dump(mode="json")


@pytest.mark.parametrize("model", [CitationCatalogItemV1, CitationItemV2])
def test_temporary_attachment_citation_requires_nonempty_file_locator(model: type) -> None:
    values = {
        "citation_id": "citation-attachment",
        "evidence_id": "evidence-attachment",
        "source_type": "temporary_attachment",
    }

    with pytest.raises(ValidationError, match="requires file_id locator"):
        model.model_validate(values)
