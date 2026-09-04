from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.domain.agent_run.execution_result import (
    AttachmentChunkFactV1,
    AttachmentChunkFactsPayloadV1,
    ToolResultEnvelope,
)
from app.domain.evidence.candidates import AttachmentChunkSupportContentV1
from app.domain.evidence.normalizers import EvidenceNormalizationError, default_normalizer_registry
from app.tests._evidence_ingress_fixtures import batch, result


def _payload() -> AttachmentChunkFactsPayloadV1:
    return AttachmentChunkFactsPayloadV1(
        excerpts=(
            AttachmentChunkFactV1(
                chunk_id="att-a:chunk:1:abc",
                segment_id="paragraph:12",
                attachment_ref="att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                file_name="manual.docx",
                text="全文中的第一段。",
                content_hash="a" * 64,
                source_content_hash="b" * 64,
                manifest_hash="c" * 64,
                manifest_schema_version="attachment-analysis-manifest.v1",
                chunk_manifest_hash="d" * 64,
                parser_name="python-docx",
                parser_version="1.1.2",
                chunker_version="attachment-structural-chunker.v1",
                chunk_target_tokens=2_000,
                processing_status="processed",
                token_estimate=8,
                page=7,
                heading_path=("核心内容",),
                source_span="paragraph:12",
                char_start=0,
                char_end=8,
            ),
        ),
        manifest_set_hash="b" * 64,
        chunk_manifest_hashes=("d" * 64,),
        total_chunks=1,
        processed_chunks=1,
    )


def _result(
    payload: AttachmentChunkFactsPayloadV1 | None = None,
    *,
    subjects=None,
    status: str = "ok",
):
    attachment_ref = "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    value = payload or _payload()
    envelope = result(
        payload=value,
        tool_call_id="call-attachment",
        node_id="attachment-analysis",
        capability_id="attachment_full_text_analysis.v1",
        source_kind="temporary_attachment",
        source_id="temporary-chat-attachment-store-v1",
        requirement_id="attachment-full-text",
        evidence_kind="temporary_attachment",
        subject_refs=(attachment_ref,) if subjects is None else subjects,
        status="failed" if status == "timeout" else status,
    )
    if status != "timeout":
        return envelope
    values = envelope.model_dump(mode="python")
    values["status"] = "timeout"
    values["execution_metrics"]["timed_out"] = True
    return ToolResultEnvelope.model_validate(values)


def test_attachment_payload_round_trips_without_changing_existing_document_contract() -> None:
    payload = _payload()

    restored = AttachmentChunkFactsPayloadV1.model_validate(payload.model_dump(mode="json"))

    assert restored == payload
    assert restored.payload_kind == "attachment_chunk_facts.v1"
    assert restored.excerpts[0].page == 7
    assert restored.excerpts[0].heading_path == ("核心内容",)


def test_attachment_payload_rejects_inconsistent_coverage_and_locator_ranges() -> None:
    with pytest.raises(ValidationError, match="processed attachment chunks"):
        AttachmentChunkFactsPayloadV1.model_validate(
            {**_payload().model_dump(), "processed_chunks": 2}
        )
    with pytest.raises(ValidationError, match="character locator"):
        AttachmentChunkFactV1.model_validate({**_payload().excerpts[0].model_dump(), "char_end": 0})


def test_attachment_normalizer_produces_native_attachment_evidence() -> None:
    envelope = _result()

    candidates = default_normalizer_registry().normalize(envelope, batch(envelope))

    assert len(candidates) == 1
    content = candidates[0].content
    assert isinstance(content, AttachmentChunkSupportContentV1)
    assert content.attachment_ref == "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    assert content.page == 7
    assert content.source_span == "paragraph:12"
    assert content.manifest_set_hash == "b" * 64
    assert content.chunk_manifest_hash == "d" * 64
    assert content.coverage_status == "complete"
    assert content.processing_status == "processed"
    assert content.text == "全文中的第一段。"
    assert candidates[0].normalizer_key == "attachment_chunk_facts@v1"


def test_attachment_normalizer_fails_closed_on_subject_scope_mismatch() -> None:
    envelope = _result(subjects=("att_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",))

    with pytest.raises(EvidenceNormalizationError) as caught:
        default_normalizer_registry().normalize(envelope, batch(envelope))

    assert caught.value.code == "ATTACHMENT_SUBJECT_BINDING_MISMATCH"


@pytest.mark.parametrize(
    ("updates", "expected_code"),
    [
        ({"total_chunks": 2, "failed_chunks": 1}, "ATTACHMENT_CHUNKS_FAILED"),
        (
            {"total_chunks": 2, "timed_out_chunks": 1},
            "ATTACHMENT_CHUNKS_TIMED_OUT",
        ),
        (
            {"total_chunks": 2, "unprocessed_chunks": 1},
            "ATTACHMENT_CHUNKS_UNPROCESSED",
        ),
        ({"source_truncated": True}, "ATTACHMENT_SOURCE_TRUNCATED"),
    ],
)
def test_attachment_normalizer_marks_incomplete_manifest_as_limited(
    updates: dict[str, object],
    expected_code: str,
) -> None:
    payload = _payload().model_copy(update=updates)
    envelope = _result(payload)

    candidates = default_normalizer_registry().normalize(envelope, batch(envelope))

    assert len(candidates) == 1
    content = candidates[0].content
    assert isinstance(content, AttachmentChunkSupportContentV1)
    assert content.coverage_status == "limited"
    assert expected_code in candidates[0].limitation_codes


def test_attachment_normalizer_requires_every_authorized_attachment_subject() -> None:
    envelope = _result(
        subjects=(
            "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "att_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        )
    )

    with pytest.raises(EvidenceNormalizationError) as caught:
        default_normalizer_registry().normalize(envelope, batch(envelope))

    assert caught.value.code == "ATTACHMENT_SUBJECT_COVERAGE_MISMATCH"
