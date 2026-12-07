import json
from datetime import date
from decimal import Decimal

from app.api.citations import (
    citation_items_from_db_result,
    citation_items_from_document_excerpts,
    citation_items_from_evidence,
)
from app.application.execution.tool_payload_adapters import evidence_pack_to_document_excerpts
from app.domain.evidence.citation_mapper import canonical_citations_from_evidence
from app.domain.db.models import DbResultDTO
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.schemas.events import CitationsEvent, sse


def _items() -> list[EvidenceItem]:
    return [
        EvidenceItem(
            text="  第一段   安全摘录  " + "长" * 200,
            score=0.912345,
            source_type="chunk",
            kb_id="kb-1",
            file_id="file-1",
            file_name="manual.pdf",
            page=2,
            table_id="table-1",
            source_span="p2:c1",
        )
    ]


def test_api_delegates_to_the_canonical_citation_projection() -> None:
    canonical = canonical_citations_from_evidence(_items())
    wire = citation_items_from_evidence(_items())

    assert [item.model_dump() for item in wire] == [item.model_dump() for item in canonical]
    assert wire[0].citation_id == "c1"
    assert wire[0].score == 0.9123
    assert len(wire[0].preview_text or "") == 160


def test_citation_projection_does_not_leak_retrieval_only_fields() -> None:
    serialized = canonical_citations_from_evidence(_items())[0].model_dump()

    assert "kb_id" not in serialized
    assert "row_id" not in serialized
    assert "sheet_name" not in serialized


def test_legacy_and_typed_rag_paths_share_identical_citation_projection() -> None:
    items = _items()
    payload = evidence_pack_to_document_excerpts(
        EvidencePack(query="never copied", items=items),
        expected_knowledge_base_id="kb-1",
    )

    legacy = citation_items_from_evidence(items)
    typed = citation_items_from_document_excerpts(payload)

    assert [item.model_dump() for item in typed] == [item.model_dump() for item in legacy]


def test_db_citation_uses_the_same_governed_typed_projection() -> None:
    result = DbResultDTO(
        columns=["order_no", "sale_date", "amount"],
        rows=[["SAFE-001", date(2020, 3, 5), Decimal("12.30")]],
        query_meta={
            "query_type": "order_lookup",
            "sql": "must-not-cross-the-citation-contract",
        },
    )

    citations = citation_items_from_db_result(result)

    assert [item.model_dump() for item in citations] == [
        {
            "citation_id": "db:order_lookup:1",
            "source_type": "db_row",
            "file_id": None,
            "file_name": None,
            "page": None,
            "table_id": None,
            "score": None,
            "source_span": "row:1",
            "preview_text": "order_no=SAFE-001; sale_date=2020-03-05; amount=12.30",
        }
    ]
    assert "sql" not in citations[0].model_dump_json().lower()


def test_legacy_citation_sse_omits_null_shipment_and_preserves_logistics_number() -> None:
    result = DbResultDTO(
        columns=["express_num", "order_num", "state_name"],
        rows=[["SHIP-001", "ORDER-001", "delivered"]],
        query_meta={"query_type": "logistics_lookup"},
    )
    [shipment] = citation_items_from_db_result(result)
    [document] = citation_items_from_evidence(_items())
    legacy_document = document.model_dump() | {"shipment_number": None}
    event = CitationsEvent.model_validate({"items": [legacy_document, shipment.model_dump()]})

    payload = json.loads(sse(event).split("data: ", 1)[1])
    assert payload["items"][0] == document.model_dump()
    assert "shipment_number" not in payload["items"][0]
    assert payload["items"][1]["shipment_number"] == "SHIP-001"
