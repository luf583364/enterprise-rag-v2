"""Real PDF/DOCX bytes through the original scoped full-revision executor."""

from io import BytesIO
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile, ZIP_DEFLATED

import docx
import fitz
import pytest

from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.evidence.goal_revision_full_text_evidence import (
    build_goal_revision_full_text_evidence,
)
from app.domain.evidence.goal_revision_full_text import (
    GoalRevisionBlobProofV2,
    GoalRevisionBlobProofV3,
    GoalRevisionFullTextEvidenceBatchV1,
)
from app.domain.knowledge_base.business_date_review import DocumentBusinessDateReviewV1
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.domain.agent_run.knowledge_revision_full_text import (
    KnowledgeRevisionFullTextPayloadV1,
    KnowledgeRevisionFullTextV2,
)
from app.tests.test_knowledge_revision_full_text import _case

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.mark.parametrize(
    "status,capability,code,expected",
    [
        (
            "failed",
            "knowledge_document_full_text",
            "KNOWLEDGE_FULLTEXT_ENCRYPTED PRIVATE_DETAILS",
            "GOAL_EXECUTION_FAILED",
        ),
        ("failed", "other_tool", "KNOWLEDGE_FULLTEXT_ENCRYPTED", "GOAL_EXECUTION_FAILED"),
        (
            "timeout",
            "knowledge_document_full_text",
            "KNOWLEDGE_FULLTEXT_ENCRYPTED",
            "GOAL_EXECUTION_TIMEOUT",
        ),
        (
            "cancelled",
            "knowledge_document_full_text",
            "KNOWLEDGE_FULLTEXT_ENCRYPTED",
            "GOAL_EXECUTION_CANCELLED",
        ),
    ],
)
def test_raw_tool_errors_are_not_promoted_to_document_failure_messages(
    status, capability, code, expected
):
    from app.application.evidence.goal_evidence_status import _status_for_goal

    result = SimpleNamespace(status=status, capability_id=capability, error_code=code)
    assert _status_for_goal(
        SimpleNamespace(goal_type="knowledge.question_answer"), "scheduled", result, None, ()
    ) == ("failed", expected)


def pdf_bytes(*, encrypted=False, scanned=False, mixed=False, table=False):
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 50), "Policy document: approval required for all requests.")
        if table:
            for x in (50, 200, 350):
                page.draw_line((x, 90), (x, 150))
            for y in (90, 120, 150):
                page.draw_line((50, y), (350, y))
            page.insert_text((60, 110), "Item")
            page.insert_text((210, 110), "Condition")
            page.insert_text((60, 140), "Travel")
            page.insert_text((210, 140), "Approval")
        if mixed or scanned:
            page = pdf.new_page() if mixed else page
            image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20), False)
            image.clear_with(255)
            page.insert_image(fitz.Rect(50, 50, 150, 150), pixmap=image)
        elif not encrypted:
            page = pdf.new_page()
            page.insert_text(
                (50, 50), "Last-important-condition: written manager approval is mandatory."
            )
        return (
            pdf.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="test")
            if encrypted
            else pdf.tobytes()
        )


def docx_bytes(*, nested=False, merged=False, header=False, footer=False, picture=False):
    document = docx.Document()
    document.add_paragraph("Policy document: approval required for all requests.")
    table = document.add_table(rows=2, cols=2)
    for row, values in zip(table.rows, (("Item", "Condition"), ("Travel", "Approval"))):
        for cell, value in zip(row.cells, values):
            cell.text = value
    if nested:
        table.cell(1, 1).add_table(rows=1, cols=1).cell(0, 0).text = "nested condition"
    if merged:
        table.cell(0, 0).merge(table.cell(0, 1))
    if header:
        document.sections[0].header.paragraphs[0].text = "Critical header exception"
    if footer:
        document.sections[0].footer.paragraphs[0].text = "Critical footer exception"
    if picture:
        image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 20, 20), False)
        document.add_picture(BytesIO(image.tobytes("png")))
    document.add_paragraph("Last-important-condition: written manager approval is mandatory.")
    output = BytesIO()
    document.save(output)
    return output.getvalue()


@pytest.mark.anyio
@pytest.mark.parametrize("features", [{"header": True, "footer": True}, {"merged": True}])
async def test_native_docx_stories_and_rectangular_merges_are_preserved(features):
    handoff, runtime, _, _, _, _ = _case(
        docx_bytes(**features), name="policy.docx", media_type=DOCX_TYPE, binary_enabled=True
    )
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    result = outcome.batch.results[0]
    assert result.status == "ok", result.error_code
    document = result.typed_payload.documents[0]
    text = "".join(part.text for part in document.chunks)
    if features.get("header"):
        assert "Critical header exception" in text and "Critical footer exception" in text
        assert any("word/header" in part.location.source_span for part in document.chunks)
        assert any("word/footer" in part.location.source_span for part in document.chunks)
    else:
        import json

        table = next(part for part in document.chunks if part.location.table_id)
        assert json.loads(table.text)["merged_ranges"] == [
            {"row_start": 0, "row_end": 0, "col_start": 0, "col_end": 1}
        ]


@pytest.mark.anyio
async def test_pdf_parser_cannot_drop_a_text_page_and_claim_complete():
    handoff, runtime, _, _, reader, _ = _case(
        pdf_bytes(), name="policy.pdf", media_type="application/pdf", binary_enabled=True
    )
    parser = reader._binary_parser.__self__
    original = parser._pdf

    def drop_page(path, **kwargs):
        parsed = original.parse(path, **kwargs)
        parsed.blocks = parsed.blocks[:1]
        return parsed

    parser._pdf = SimpleNamespace(parse=drop_page)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    assert outcome.batch.results[0].error_code == "KNOWLEDGE_FULLTEXT_DOCUMENT_INCOMPLETE"
    assert outcome.revision_read_receipts == ()


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["pdf", "docx"])
async def test_real_binary_revision_preserves_last_unit_tables_and_receipt(kind):
    raw = pdf_bytes(table=True) if kind == "pdf" else docx_bytes()
    handoff, runtime, blobs, _, _, access = _case(
        raw,
        name="policy." + kind,
        media_type="application/pdf" if kind == "pdf" else DOCX_TYPE,
        binary_enabled=True,
    )
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    result = outcome.batch.results[0]
    assert result.status == "ok", result.error_code
    document = result.typed_payload.documents[0]
    assert type(document) is KnowledgeRevisionFullTextV2
    assert (
        type(
            KnowledgeRevisionFullTextPayloadV1.model_validate_json(
                result.typed_payload.model_dump_json()
            ).documents[0]
        )
        is KnowledgeRevisionFullTextV2
    )
    text = "".join(part.text for part in document.chunks)
    assert "Last-important-condition" in text and '"raw_cells"' in text
    assert "Approval" in text and "Travel" in text
    assert {part.location.unit_index for part in document.chunks} == set(
        range(1, document.unit_count + 1)
    )
    assert any(part.location.table_id for part in document.chunks)
    assert all(part.location.page is not None for part in document.chunks) is (kind == "pdf")
    assert outcome.revision_read_receipts[0].document_manifest_hashes == (document.manifest_hash,)
    assert blobs.calls == 1 and access.calls == []
    for change in ({"chunks": document.chunks[:-1]}, {"unit_count": document.unit_count + 1}):
        with pytest.raises(ValueError):
            KnowledgeRevisionFullTextV2.model_validate(
                document.model_copy(update=change).model_dump(mode="json")
            )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "kind,options,error",
    [
        ("pdf", {"encrypted": True}, "KNOWLEDGE_FULLTEXT_ENCRYPTED"),
        ("pdf", {"scanned": True}, "KNOWLEDGE_FULLTEXT_NEEDS_OCR"),
        ("pdf", {"mixed": True}, "KNOWLEDGE_FULLTEXT_NEEDS_OCR"),
        ("docx", {"nested": True}, "KNOWLEDGE_FULLTEXT_DOCUMENT_STRUCTURE_UNSUPPORTED"),
        ("docx", {"picture": True}, "KNOWLEDGE_FULLTEXT_DOCUMENT_STRUCTURE_UNSUPPORTED"),
        ("pdf", {"broken": True}, "KNOWLEDGE_FULLTEXT_PARSE_FAILED"),
        ("docx", {"broken": True}, "KNOWLEDGE_FULLTEXT_PARSE_FAILED"),
    ],
)
async def test_incomplete_binary_source_has_no_payload_or_read_receipt(kind, options, error):
    raw = (
        b"broken source"
        if options.get("broken")
        else pdf_bytes(**options)
        if kind == "pdf"
        else docx_bytes(**options)
    )
    handoff, runtime, _, _, _, _ = _case(
        raw,
        name="policy." + kind,
        media_type="application/pdf" if kind == "pdf" else DOCX_TYPE,
        binary_enabled=True,
    )
    result = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    assert result.batch.results[0].error_code == error
    assert result.batch.results[0].typed_payload is None and result.revision_read_receipts == ()


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["pdf", "docx"])
async def test_binary_flag_off_and_version_change_keep_original_controls(kind):
    raw = pdf_bytes() if kind == "pdf" else docx_bytes()
    for enabled in (False, True):
        handoff, runtime, blobs, source, reader, _ = _case(
            raw,
            name="policy." + kind,
            media_type="application/pdf" if kind == "pdf" else DOCX_TYPE,
            binary_enabled=enabled,
        )
        if enabled:
            original = reader._binary_parser

            def revoke(*args, **kwargs):
                parsed = original(*args, **kwargs)
                source.records = ()
                return parsed

            reader._binary_parser = revoke
            with pytest.raises(ExecutionScopeViolation):
                await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
        else:
            result = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
            assert (
                result.batch.results[0].error_code
                == "KNOWLEDGE_FULLTEXT_PARSER_COMPLETENESS_UNAVAILABLE"
            )
            assert blobs.calls == 0


@pytest.mark.anyio
async def test_docx_decompression_budget_stops_before_parsing():
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", b"x" * (17 * 1024 * 1024))
    handoff, runtime, _, _, _, _ = _case(
        stream.getvalue(), name="policy.docx", media_type=DOCX_TYPE, binary_enabled=True
    )
    result = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    assert result.batch.results[0].error_code == "KNOWLEDGE_FULLTEXT_STRUCTURE_LIMIT"


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["pdf", "docx"])
@pytest.mark.parametrize("content_only", [False, True])
async def test_binary_evidence_revalidates_locations_complete_manifest_and_temp_cleanup(
    kind, content_only
):
    handoff, runtime, _, source, reader, _ = _case(
        pdf_bytes(table=True) if kind == "pdf" else docx_bytes(),
        name="policy." + kind,
        media_type="application/pdf" if kind == "pdf" else DOCX_TYPE,
        binary_enabled=True,
        document_answer_purpose="document_content" if content_only else None,
    )
    seen_paths = []
    parser = reader._binary_parser.__self__
    original_parser = parser._pdf if kind == "pdf" else parser._docx

    def parse(path, **kwargs):
        seen_paths.append(Path(path))
        return original_parser.parse(path, **kwargs)

    if kind == "pdf":
        parser._pdf = SimpleNamespace(parse=parse)
    else:
        parser._docx = SimpleNamespace(parse=parse)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=1, max_elapsed_ms=20_000)
    assert seen_paths and all(not path.exists() for path in seen_paths)

    def date_review(identity, _ref):
        if content_only:
            return None
        return DocumentBusinessDateReviewV1(
            document_id=identity.document_id,
            revision_id=identity.revision_id,
            content_hash=identity.content_hash,
            effective_date=NOW.date(),
            reviewed_by="test",
            reviewed_at=NOW,
        ), "d" * 64

    evidence = build_goal_revision_full_text_evidence(
        handoff,
        outcome,
        AuthorizedKnowledgeBaseSnapshotService(source, clock=lambda: NOW + timedelta(seconds=3)),
        SimpleNamespace(active_date_review_for_identity=date_review),
        NOW + timedelta(seconds=2),
        clock=lambda: NOW + timedelta(seconds=4),
        undated_content_enabled=content_only,
    )
    assert evidence.eligible_goal_ids == (handoff.route.goals[0].goal_id,)
    assert all(
        type(item.revision_blob_proof)
        is (GoalRevisionBlobProofV3 if content_only else GoalRevisionBlobProofV2)
        for item in evidence.items
    )
    assert (
        GoalRevisionFullTextEvidenceBatchV1.model_validate_json(evidence.model_dump_json())
        == evidence
    )
    item = evidence.items[0]
    data = item.model_dump(mode="json")
    data["revision_blob_proof"]["location"]["source_span"] = "fabricated:position"
    with pytest.raises(ValueError, match="GOAL_FULLTEXT_EVIDENCE_ITEM_MISMATCH"):
        type(item).model_validate(data)
    kept = evidence.items[:-1]
    entries = (
        evidence.entries[0].model_copy(update={"evidence_ids": tuple(i.evidence_id for i in kept)}),
    )
    values = {
        name: getattr(evidence, name)
        for name in type(evidence).model_fields
        if name not in {"schema_version", "content_hash", "items", "entries", "decisions"}
    }
    with pytest.raises(ValueError, match="GOAL_FULLTEXT_EVIDENCE_DOCUMENT_INCOMPLETE"):
        GoalRevisionFullTextEvidenceBatchV1.build(
            **values,
            items=kept,
            entries=entries,
            decisions=tuple(
                d for d in evidence.decisions if d.candidate_id in {i.candidate_id for i in kept}
            ),
        )
