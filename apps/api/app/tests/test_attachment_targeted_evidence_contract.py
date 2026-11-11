from __future__ import annotations

import pytest

from app.application.evidence.evidence_citation_catalog_v1 import EvidenceCitationCatalogBuilderV1
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.domain.agent_run.execution_result import (
    AttachmentRetrievedChunkFactV1,
    AttachmentTargetedRetrievalPayloadV1,
    SourceProvenance,
    ToolResultEnvelope,
)
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.evidence.candidates import AttachmentRetrievedChunkSupportContentV1
from app.domain.evidence.normalizers import EvidenceNormalizationError, default_normalizer_registry
from app.tests._evidence_bundle_fixtures import admit
from app.tests._evidence_ingress_fixtures import NOW, batch, result


ATTACHMENT_A = "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
ATTACHMENT_B = "att_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
MANIFEST_SET_HASH = "b" * 64
UNIVERSE_HASH = "e" * 64
INDEX_HASH = "f" * 64


def _payload(
    *, attachment_refs: tuple[str, ...] = (ATTACHMENT_A, ATTACHMENT_B)
) -> AttachmentTargetedRetrievalPayloadV1:
    return AttachmentTargetedRetrievalPayloadV1(
        excerpts=(
            AttachmentRetrievedChunkFactV1(
                chunk_id="att-a:chunk:8:abc",
                segment_id="paragraph:8",
                attachment_ref=ATTACHMENT_A,
                file_name="contract.docx",
                text="The eighth clause requires written notice.",
                content_hash="a" * 64,
                source_content_hash="c" * 64,
                manifest_hash="d" * 64,
                manifest_schema_version="attachment-analysis-manifest.v1",
                chunk_manifest_hash="1" * 64,
                parser_name="python-docx",
                parser_version="1.1.2",
                chunker_version="attachment-structural-chunker.v1",
                chunk_target_tokens=2_000,
                token_estimate=8,
                page=8,
                source_span="paragraph:8",
                char_start=0,
                char_end=42,
                retrieval_rank=1,
                match_kind="exact_locator",
                fused_score=1.0,
                retrieval_universe_hash=UNIVERSE_HASH,
                index_content_hash=INDEX_HASH,
                protected_locator_match=True,
            ),
        ),
        retrieval_universe_hash=UNIVERSE_HASH,
        manifest_set_hash=MANIFEST_SET_HASH,
        attachment_refs=attachment_refs,
    )


def _envelope(
    *,
    payload: AttachmentTargetedRetrievalPayloadV1 | None = None,
    subjects: tuple[str, ...] = (ATTACHMENT_A, ATTACHMENT_B),
    include_index_lineage: bool = True,
) -> ToolResultEnvelope:
    value = payload or _payload()
    base = result(
        payload=value,
        tool_call_id="call-attachment-targeted",
        node_id="attachment-targeted-retrieval",
        capability_id="attachment_targeted_retrieval.v1",
        source_kind="temporary_attachment",
        source_id="temporary-chat-attachment-store-v1",
        requirement_id="attachment-targeted-question",
        evidence_kind="temporary_attachment_targeted",
        subject_refs=subjects,
    )
    runtime = base.runtime_ref
    versions: list[tuple[str, str | None]] = [
        (MANIFEST_SET_HASH, None),
        (UNIVERSE_HASH, None),
        (value.retrieval_policy_version, None),
    ]
    if include_index_lineage:
        versions.append(("attachment-index:att-a", INDEX_HASH))
    values = base.model_dump(mode="python")
    values["provenance"] = tuple(
        SourceProvenance(
            source_kind="temporary_attachment",
            source_id="temporary-chat-attachment-store-v1",
            source_version=source_version,
            release_id=runtime.release_id,
            index_version=index_version,
            connector_id="attachment-targeted-test-adapter",
            connector_version="v1",
            data_profile_id=runtime.runtime_data_profile_id,
            data_profile_version=runtime.runtime_data_profile_version,
            retrieved_at=NOW,
        )
        for source_version, index_version in versions
    )
    return ToolResultEnvelope.model_validate(values)


def test_targeted_normalizer_keeps_request_universe_and_actual_hit_separate() -> None:
    envelope = _envelope()

    candidates = default_normalizer_registry().normalize(envelope, batch(envelope))

    assert len(candidates) == 1
    candidate = candidates[0]
    content = candidate.content
    assert isinstance(content, AttachmentRetrievedChunkSupportContentV1)
    assert content.retrieval_scope_attachment_refs == (ATTACHMENT_A, ATTACHMENT_B)
    assert content.attachment_ref == ATTACHMENT_A
    assert content.retrieval_universe_hash == UNIVERSE_HASH
    assert content.index_content_hash == INDEX_HASH
    assert not hasattr(content, "total_chunks")
    assert not hasattr(content, "coverage_status")
    assert candidate.normalizer_key == "attachment_targeted_retrieval@v1"


def test_targeted_normalizer_requires_exact_authorized_universe_closure() -> None:
    envelope = _envelope(subjects=(ATTACHMENT_A,))

    with pytest.raises(EvidenceNormalizationError) as caught:
        default_normalizer_registry().normalize(envelope, batch(envelope))

    assert caught.value.code == "ATTACHMENT_TARGETED_SUBJECT_COVERAGE_MISMATCH"


def test_targeted_normalizer_fails_closed_without_per_index_provenance() -> None:
    envelope = _envelope(include_index_lineage=False)

    with pytest.raises(EvidenceNormalizationError) as caught:
        default_normalizer_registry().normalize(envelope, batch(envelope))

    assert caught.value.code == "ATTACHMENT_TARGETED_INDEX_LINEAGE_MISMATCH"


def test_targeted_evidence_is_admitted_and_projects_a_safe_locator_citation() -> None:
    admission = admit(_envelope())

    assert len(admission.items) == 1
    assert admission.decisions[0].outcome == "accepted"
    bundle = EvidenceAssembler(default_normalizer_registry()).assemble_bundle(
        admission,
        (
            EvidenceRequirementSpec(
                requirement_id="attachment-targeted-question",
                evidence_kind="temporary_attachment_targeted",
                subject_refs=(ATTACHMENT_A, ATTACHMENT_B),
                minimum_distinct_items=1,
            ),
        ),
        built_at=NOW,
    )
    citation = EvidenceCitationCatalogBuilderV1().build(bundle).items[0]
    assert citation.source_type == "temporary_attachment"
    assert citation.file_id == ATTACHMENT_A
    assert citation.page == 8
    assert citation.source_span == "paragraph:8 | chars:0-42"
    assert citation.score == 1.0
