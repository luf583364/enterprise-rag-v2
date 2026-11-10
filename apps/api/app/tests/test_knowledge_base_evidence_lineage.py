from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.application.orchestration.artifact_resolver import (
    KnowledgeBaseSnapshotDocumentLineageInspection,
    ResolvedKnowledgeBaseRetrievalArtifacts,
)
from app.application.orchestration.answer_service import merge_evidence_packs
from app.application.conversation.chat_service import _merge_document_evidence
from app.application.evidence.evidence_citation_catalog_v1 import (
    EvidenceCitationCatalogBuilderV1,
)
from app.application.knowledge_base.knowledge_base_snapshot_artifact_resolver import (
    DescriptorKnowledgeBaseSnapshotArtifactResolver,
)
from app.application.evidence.knowledge_base_evidence_membership import (
    ExactKnowledgeBaseEvidenceMembershipVerifier,
    KnowledgeBaseEvidenceMembershipDenied,
)
from app.application.knowledge_base.retrieval_service import RetrievalService
from app.application.execution.tool_payload_adapters import evidence_pack_to_document_excerpts
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.orchestration.execution_evidence_shadow import (
    ExecutionEvidenceShadow,
    capture_capability_result,
)
from app.application.access.knowledge_base_access_guard import KnowledgeBaseSourceBinding
from app.domain.agent_run.execution_result import (
    DocumentExcerpt,
    DocumentExcerptsPayload,
    RuntimeRef,
    ToolResultEnvelope,
    describe_inline_payload,
)
from app.domain.evidence.candidates import DocumentSupportContent
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.evidence.provenance import assess_provenance, default_provenance_policy
from app.domain.knowledge_base.documents import ContentVersionManifestItem
from app.domain.knowledge_base.documents import KnowledgeBaseContentVersion
from app.domain.knowledge_base.releases import KnowledgeBaseRelease
from app.domain.knowledge_base.snapshots import KnowledgeBaseSnapshotRef
from app.domain.retrieval.evidence import (
    EvidenceItem,
    EvidencePack,
    KnowledgeBaseEvidenceLineageV1,
)
from app.domain.retrieval.planner import RetrievalIndexBinding, RetrievalPlanner
from app.domain.table_facts.models import TableFact
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.infrastructure.vector.base import ScoredRecord, VectorRecord, VectorStore
from app.domain.observability.sink import NullSink
from app.tests._evidence_ingress_fixtures import NOW, batch, result
from app.tests.test_route_plan_cutover import _planned_proceed
from app.tests.test_route_plan_fixtures import _env, _packet
from app.tests.test_analysis_handoff_contract_v2 import _accepted_result_v2

HASH = "a" * 64
CONTENT_HASH = "b" * 64


def _snapshot_ref() -> KnowledgeBaseSnapshotRef:
    return KnowledgeBaseSnapshotRef(
        kb_id="kb-1",
        release_id="kb-release-7",
        release_number=7,
        content_version_id="content-version-7",
        document_index_version_id="document-index-7",
        table_fact_index_version_id="table-index-7",
        profile_version_id="profile-7",
        profile_index_version_id="profile-index-7",
        release_manifest_hash=HASH,
        captured_row_version=7,
    )


def _manifest() -> tuple[ContentVersionManifestItem, ...]:
    return (
        ContentVersionManifestItem(
            document_id="doc-1",
            revision_id="revision-3",
            revision_number=3,
            content_hash=CONTENT_HASH,
            display_name="manual.pdf",
            enabled=True,
        ),
    )


def _lineage(**updates: object) -> KnowledgeBaseEvidenceLineageV1:
    values = {
        "source_kind": "chunk",
        "kb_id": "kb-1",
        "kb_release_id": "kb-release-7",
        "content_version_id": "content-version-7",
        "document_index_version_id": "document-index-7",
        "document_id": "doc-1",
        "document_revision_id": "revision-3",
        "chunk_id": "chunk-1",
        "content_hash": CONTENT_HASH,
    }
    values.update(updates)
    return KnowledgeBaseEvidenceLineageV1(**values)


def _membership_lineage(
    kb_id: str,
    ordinal: int,
    *,
    source_kind: str = "table_fact",
    **updates: object,
) -> KnowledgeBaseEvidenceLineageV1:
    values: dict[str, object] = {
        "source_kind": source_kind,
        "kb_id": kb_id,
        "kb_release_id": f"release-{ordinal}",
        "content_version_id": f"content-{ordinal}",
        "document_index_version_id": f"document-index-{ordinal}",
        "document_id": f"doc-{ordinal}",
        "document_revision_id": f"revision-{ordinal}",
        "content_hash": (f"{ordinal:x}" * 64)[:64],
    }
    if source_kind == "chunk":
        values["chunk_id"] = f"chunk-{ordinal}"
    else:
        values["table_fact_index_version_id"] = f"table-index-{ordinal}"
        values["table_fact_id"] = f"fact-{ordinal}"
    values.update(updates)
    return KnowledgeBaseEvidenceLineageV1(**values)


def test_lineage_contract_is_frozen_complete_and_rejects_unknown_fields() -> None:
    lineage = _lineage()

    assert lineage.kb_release_id != "application-release"
    with pytest.raises(ValidationError, match="chunk lineage requires chunk_id"):
        KnowledgeBaseEvidenceLineageV1.model_validate(
            {key: value for key, value in lineage.model_dump().items() if key != "chunk_id"}
        )
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        KnowledgeBaseEvidenceLineageV1.model_validate(
            {**lineage.model_dump(), "backend_ref": "private-collection"}
        )
    with pytest.raises(ValidationError, match="frozen"):
        lineage.chunk_id = "other"  # type: ignore[misc]


def test_table_fact_lineage_never_claims_fact_id_is_a_document_chunk_id() -> None:
    lineage = _lineage(
        source_kind="table_fact",
        chunk_id=None,
        table_fact_index_version_id="table-index-7",
        table_fact_id="fact-1",
    )

    assert lineage.chunk_id is None
    assert lineage.table_fact_id == "fact-1"
    assert lineage.table_fact_index_version_id == "table-index-7"
    with pytest.raises(ValidationError, match="table-fact lineage forbids chunk_id"):
        _lineage(
            source_kind="table_fact",
            chunk_id="fact-1",
            table_fact_index_version_id="table-index-7",
            table_fact_id="fact-1",
        )


def test_retrieval_adapter_and_normalizer_preserve_lineage_losslessly() -> None:
    lineage = _lineage()
    pack = EvidencePack(
        query="制度",
        index_version=lineage.document_index_version_id,
        items=[
            EvidenceItem(
                text="governed excerpt",
                score=0.95,
                source_type="chunk",
                kb_id=lineage.kb_id,
                file_id=lineage.document_id,
                knowledge_base_lineage=lineage,
            )
        ],
    )
    payload = evidence_pack_to_document_excerpts(
        pack,
        expected_knowledge_base_id=lineage.kb_id,
    )
    legacy_payload = DocumentExcerptsPayload(
        excerpts=tuple(
            excerpt.model_copy(update={"knowledge_base_lineage": None})
            for excerpt in payload.excerpts
        ),
        embedding_fingerprint=payload.embedding_fingerprint,
    )
    envelope = result(
        payload=legacy_payload,
        tool_call_id="call-rag-lineage",
        node_id="node-rag-lineage",
        capability_id="knowledge_search",
        source_kind="knowledge_document",
        source_id=lineage.kb_id,
        requirement_id="document-required",
        evidence_kind="document_support",
    )
    source = envelope.provenance[0].model_copy(
        update={
            "index_version": lineage.document_index_version_id,
            "document_id": lineage.document_id,
        }
    )
    envelope = ToolResultEnvelope.model_validate(
        {
            **envelope.model_dump(),
            "payload": payload,
            "payload_descriptor": describe_inline_payload(payload, item_count=1),
            "provenance": (source,),
            "knowledge_base_ids": (lineage.kb_id,),
            "document_ids": (lineage.document_id,),
        }
    )
    execution = batch(envelope)

    candidate = default_normalizer_registry().normalize(envelope, execution)[0]

    assert payload.excerpts[0].knowledge_base_lineage == lineage
    assert candidate.content.knowledge_base_lineage == lineage
    assert candidate.runtime_ref.release_id == "rel-1"
    assert candidate.runtime_ref.release_id != lineage.kb_release_id
    assert (
        assess_provenance(
            candidate,
            default_provenance_policy(),
            assessed_at=NOW,
        ).status
        == "verified"
    )

    wrong_source = candidate.provenance[0].model_copy(
        update={"index_version": "document-index-other"}
    )
    with pytest.raises(ValidationError, match="lineage provenance mismatch"):
        type(candidate).model_validate({**candidate.model_dump(), "provenance": (wrong_source,)})
    tampered = candidate.model_copy(update={"provenance": (wrong_source,)})
    assessment = assess_provenance(
        tampered,
        default_provenance_policy(),
        assessed_at=NOW,
    )
    assert assessment.status == "rejected"
    assert "KNOWLEDGE_BASE_LINEAGE_PROVENANCE_MISMATCH" in assessment.reason_codes


def test_document_contracts_reject_partial_or_wrong_lineage_bindings() -> None:
    lineage = _lineage()
    with pytest.raises(ValidationError, match="knowledge base lineage document mismatch"):
        DocumentExcerpt(
            excerpt_id="excerpt-1",
            source_type="chunk",
            text="text",
            knowledge_base_id=lineage.kb_id,
            file_id="doc-other",
            knowledge_base_lineage=lineage,
        )
    with pytest.raises(ValidationError, match="all document excerpts must carry lineage together"):
        DocumentExcerptsPayload(
            excerpts=(
                DocumentExcerpt(
                    excerpt_id="excerpt-1",
                    source_type="chunk",
                    text="text",
                    knowledge_base_id=lineage.kb_id,
                    file_id=lineage.document_id,
                    knowledge_base_lineage=lineage,
                ),
                DocumentExcerpt(
                    excerpt_id="excerpt-2",
                    source_type="chunk",
                    text="legacy text",
                    knowledge_base_id=lineage.kb_id,
                    file_id=lineage.document_id,
                ),
            )
        )


def test_pinned_vector_and_table_fact_retrieval_emit_complete_lineage() -> None:
    snapshot_ref = _snapshot_ref()
    vector = _VectorStore(
        [
            ScoredRecord(
                record=VectorRecord(
                    id="chunk-1",
                    text="vector evidence",
                    metadata={
                        "kb_id": "kb-1",
                        "file_id": "doc-1",
                        "document_id": "doc-1",
                        "revision_id": "revision-3",
                        "revision_content_hash": CONTENT_HASH,
                        "content_version_id": "content-version-7",
                        "enabled": True,
                    },
                ),
                score=0.9,
            )
        ]
    )
    fact = TableFact(
        fact_id="fact-1",
        kb_id="kb-1",
        file_id="doc-1",
        table_id="table-1",
        row_id="row-1",
        company="Acme",
        product_model="P-1",
        row_text="model=P-1",
        confidence=1.0,
    )
    retrieval = RetrievalService(
        RetrievalPlanner(
            InMemoryTableFactRepository(),
            vector,
            collection="kb_default",
            require_pinned_artifacts=True,
        ),
        knowledge_base_artifact_resolver=_Resolver(snapshot_ref, (fact,)),
    )

    pack = retrieval.retrieve("Acme 产品", "kb-1", snapshot_ref=snapshot_ref)

    assert {item.source_type for item in pack.items} == {"chunk", "table_fact"}
    by_type = {item.source_type: item.knowledge_base_lineage for item in pack.items}
    assert by_type["chunk"] == _lineage(chunk_id="chunk-1")
    assert by_type["table_fact"] == _lineage(
        source_kind="table_fact",
        chunk_id=None,
        table_fact_index_version_id="table-index-7",
        table_fact_id="fact-1",
    )


def test_pinned_retrieval_rejects_incomplete_or_misbound_vector_metadata() -> None:
    snapshot_ref = _snapshot_ref()
    vector = _VectorStore(
        [
            ScoredRecord(
                record=VectorRecord(
                    id="chunk-1",
                    text="unsafe incomplete evidence",
                    metadata={
                        "kb_id": "kb-1",
                        "file_id": "doc-1",
                        "document_id": "doc-1",
                        "revision_id": "revision-other",
                        "revision_content_hash": CONTENT_HASH,
                        "content_version_id": "content-version-7",
                        "enabled": True,
                    },
                ),
                score=0.9,
            )
        ]
    )
    retrieval = RetrievalService(
        RetrievalPlanner(
            InMemoryTableFactRepository(),
            vector,
            collection="kb_default",
            require_pinned_artifacts=True,
        ),
        knowledge_base_artifact_resolver=_Resolver(snapshot_ref, ()),
    )

    with pytest.raises(ValueError, match="pinned evidence lineage binding mismatch"):
        retrieval.retrieve("制度", "kb-1", snapshot_ref=snapshot_ref)


def test_pinned_retrieval_rejects_chunk_outside_exact_document_index() -> None:
    snapshot_ref = _snapshot_ref()
    vector = _VectorStore(
        [
            ScoredRecord(
                record=VectorRecord(
                    id="chunk-outside",
                    text="otherwise valid but foreign chunk",
                    metadata={
                        "kb_id": "kb-1",
                        "file_id": "doc-1",
                        "document_id": "doc-1",
                        "revision_id": "revision-3",
                        "revision_content_hash": CONTENT_HASH,
                        "content_version_id": "content-version-7",
                        "enabled": True,
                    },
                ),
                score=0.9,
            )
        ]
    )
    retrieval = RetrievalService(
        RetrievalPlanner(
            InMemoryTableFactRepository(),
            vector,
            collection="kb_default",
            require_pinned_artifacts=True,
        ),
        knowledge_base_artifact_resolver=_Resolver(snapshot_ref, ()),
    )

    with pytest.raises(ValueError, match="outside the document index artifact"):
        retrieval.retrieve("policy", "kb-1", snapshot_ref=snapshot_ref)


def test_staged_lineage_inspection_does_not_open_physical_index_artifacts() -> None:
    snapshot_ref = _snapshot_ref()
    content_version = KnowledgeBaseContentVersion(
        content_version_id=snapshot_ref.content_version_id,
        kb_id=snapshot_ref.kb_id,
        version=7,
        status="ready",
        manifest=_manifest(),
        created_at=datetime(2026, 8, 16, 10, 0, tzinfo=UTC),
        retain_until=datetime(2026, 8, 16, 10, 0, tzinfo=UTC) + timedelta(days=360),
    )
    resolver = DescriptorKnowledgeBaseSnapshotArtifactResolver(
        _ExplodingArtifactReader(),
        _ContentVersionReader(content_version),
    )

    inspection = resolver.inspect_snapshot_document_lineage(snapshot_ref)

    assert inspection == KnowledgeBaseSnapshotDocumentLineageInspection(
        snapshot_ref=snapshot_ref,
        content_manifest_hash=content_version.manifest_hash,
        content_version_manifest=_manifest(),
    )


def test_runtime_ref_release_id_remains_the_application_release() -> None:
    runtime = RuntimeRef(
        release_id="application-release",
        runtime_data_profile_id="profile",
        runtime_data_profile_version="profile-v1",
        capability_registry_version="cap-v1",
        source_binding_version="source-v1",
        policy_snapshot_version="policy-v1",
    )

    assert runtime.release_id == "application-release"
    assert "kb_release_id" not in RuntimeRef.model_fields


def test_real_execution_evidence_path_preserves_mixed_document_lineage() -> None:
    now = datetime.now(UTC)
    planned = _planned_proceed()
    grant = planned.grant.model_copy(
        update={
            "knowledge_base_ids": ("kb-empty", "kb_default"),
            "issued_at": now - timedelta(seconds=1),
            "expires_at": now + timedelta(minutes=5),
        }
    )
    plan = planned.plan.model_copy(
        update={
            "scope": planned.plan.scope.model_copy(
                update={"authorized_scope_grant_ref": grant.to_ref()}
            )
        }
    )
    chunk_lineage = _lineage(
        kb_id="kb_default",
        document_id="doc-1",
        document_revision_id="revision-1",
        chunk_id="chunk-1",
    )
    fact_lineage = _lineage(
        source_kind="table_fact",
        kb_id="kb_default",
        document_id="doc-2",
        document_revision_id="revision-2",
        chunk_id=None,
        table_fact_index_version_id="table-index-7",
        table_fact_id="fact-2",
        content_hash="c" * 64,
    )
    pack = EvidencePack(
        query="采购制度",
        index_version="document-index-7",
        items=[
            EvidenceItem(
                text="chunk evidence",
                score=0.9,
                source_type="chunk",
                kb_id="kb_default",
                file_id="doc-1",
                index_version="document-index-7",
                knowledge_base_lineage=chunk_lineage,
            ),
            EvidenceItem(
                text="table fact evidence",
                score=0.8,
                source_type="table_fact",
                kb_id="kb_default",
                file_id="doc-2",
                index_version="document-index-7",
                knowledge_base_lineage=fact_lineage,
            ),
        ],
        searched_resource_ids=["kb-empty", "kb_default"],
        hit_resource_ids=["kb_default"],
    )
    events: list[str] = []
    guard = _RecordingAccessGuard(events=events)
    membership = _RecordingMembershipVerifier(events)
    execution = ExecutionEvidenceShadow(
        evidence_assembler=_RecordingEvidenceAssembler(events),
        allowed_capability_ids=("knowledge_search",),
        source_ids_by_capability={"knowledge_search": "kb_default"},
        runtime_data_profile_id="validation_snapshot",
        observability_sink=NullSink(),
        knowledge_base_access_guard=guard,
        require_knowledge_base_access_guard=True,
        knowledge_base_evidence_membership_verifier=membership,
        require_knowledge_base_evidence_membership=True,
    )

    run = execution.run(
        capture_capability_result(
            "knowledge_search",
            pack,
            duration_ms=7,
            completed_at=now,
        ),
        envelope=_env("request-1"),
        route_plan=plan,
        grant=grant,
        context_packet=_packet("采购制度", "request-1"),
        orchestration_runtime="document-rag-primary.v1",
        knowledge_base_source_bindings=(
            KnowledgeBaseSourceBinding(source_id="kb_default", kb_id="kb-empty"),
            KnowledgeBaseSourceBinding(source_id="kb_default", kb_id="kb_default"),
        ),
        auth_session_id="session-1",
        identity_version="identity.v1",
    )

    assert run is not None
    candidates = tuple(item.candidate for item in run.evidence.items)
    assert {item.content.knowledge_base_lineage for item in candidates} == {
        chunk_lineage,
        fact_lineage,
    }
    for candidate in candidates:
        lineage = candidate.content.knowledge_base_lineage
        assert lineage is not None
        expected_index = (
            lineage.document_index_version_id
            if lineage.source_kind == "chunk"
            else lineage.table_fact_index_version_id
        )
        assert any(
            provenance.document_id == lineage.document_id
            and provenance.index_version == expected_index
            for provenance in candidate.provenance
        )
    assert guard.stages == ["evidence_ingress"]
    assert events == [
        "guard:evidence_ingress",
        "membership:verify",
        "assembler:ingest",
    ]
    assert {(target.kb_id, target.document_id) for target in guard.targets} == {
        ("kb-empty", None),
        ("kb_default", "doc-1"),
        ("kb_default", "doc-2"),
    }


@pytest.mark.parametrize(
    "invalid_lineage",
    [
        _membership_lineage("kb-1", 7, kb_release_id="release-outside"),
        _membership_lineage("kb-1", 7, content_version_id="content-outside"),
        _membership_lineage(
            "kb-1", 7, source_kind="chunk", document_index_version_id="index-outside"
        ),
        _membership_lineage("kb-1", 7, table_fact_index_version_id="table-outside"),
        _membership_lineage(
            "kb-1", 7, source_kind="chunk", document_revision_id="revision-outside"
        ),
        _membership_lineage("kb-1", 7, source_kind="chunk", content_hash="d" * 64),
        _membership_lineage("kb-1", 7, source_kind="chunk", chunk_id="chunk-outside"),
        _membership_lineage(
            "kb-1",
            7,
            table_fact_id="fact-outside",
        ),
    ],
)
def test_membership_verifier_rejects_valid_shaped_lineage_outside_exact_artifacts(
    invalid_lineage: KnowledgeBaseEvidenceLineageV1,
) -> None:
    verifier = ExactKnowledgeBaseEvidenceMembershipVerifier(
        version_reader=_MembershipVersionReader((_membership_release("kb-1", 7),)),
        artifact_resolver=_MembershipArtifactResolver(),
    )

    with pytest.raises(KnowledgeBaseEvidenceMembershipDenied) as denied:
        verifier.require_membership((invalid_lineage,))

    assert denied.value.code == "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_INVALID"


def test_membership_verifier_accepts_exact_chunk_and_table_fact_members() -> None:
    verifier = ExactKnowledgeBaseEvidenceMembershipVerifier(
        version_reader=_MembershipVersionReader((_membership_release("kb-1", 7),)),
        artifact_resolver=_MembershipArtifactResolver(),
    )

    verifier.require_membership(
        (
            _membership_lineage("kb-1", 7, source_kind="chunk"),
            _membership_lineage("kb-1", 7),
        )
    )


def test_membership_verifier_rejects_entire_multi_kb_batch_when_one_member_is_invalid() -> None:
    verifier = ExactKnowledgeBaseEvidenceMembershipVerifier(
        version_reader=_MembershipVersionReader(
            (
                _membership_release("kb-a", 1),
                _membership_release("kb-b", 2),
            )
        ),
        artifact_resolver=_MembershipArtifactResolver(),
    )
    valid = _membership_lineage("kb-a", 1)
    invalid = _membership_lineage("kb-b", 2).model_copy(update={"table_fact_id": "fact-outside"})

    with pytest.raises(KnowledgeBaseEvidenceMembershipDenied) as denied:
        verifier.require_membership((valid, invalid))

    assert denied.value.code == "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_INVALID"


def test_membership_verifier_sanitizes_dependency_failures() -> None:
    secret = "C:/customer/private/artifact.json"

    class _ExplodingVersionReader:
        def get_release(self, *_args):
            raise OSError(secret)

    verifier = ExactKnowledgeBaseEvidenceMembershipVerifier(
        version_reader=_ExplodingVersionReader(),
        artifact_resolver=_MembershipArtifactResolver(),
    )

    with pytest.raises(KnowledgeBaseEvidenceMembershipDenied) as denied:
        verifier.require_membership((_membership_lineage("kb-1", 7),))

    assert denied.value.code == "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_UNAVAILABLE"
    assert secret not in str(denied.value)


def test_pack_merges_never_deduplicate_distinct_kb_source_atoms() -> None:
    chunk_one = _lineage(chunk_id="chunk-1")
    chunk_two = _lineage(chunk_id="chunk-2")
    table_fact = _lineage(
        source_kind="table_fact",
        chunk_id=None,
        table_fact_index_version_id="table-index-7",
        table_fact_id="fact-1",
    )

    def pack(lineage: KnowledgeBaseEvidenceLineageV1) -> EvidencePack:
        return EvidencePack(
            query="same",
            index_version=lineage.document_index_version_id,
            items=[
                EvidenceItem(
                    text="same governed text",
                    score=0.9,
                    source_type=lineage.source_kind,
                    kb_id=lineage.kb_id,
                    file_id=lineage.document_id,
                    source_span="same-span",
                    index_version=lineage.document_index_version_id,
                    knowledge_base_lineage=lineage,
                )
            ],
        )

    packs = (pack(chunk_one), pack(chunk_two), pack(table_fact))
    merged_resources = merge_evidence_packs(
        "same",
        tuple((f"resource-{index}", value) for index, value in enumerate(packs)),
    )
    merged_questions = _merge_document_evidence("same", list(packs))

    for merged in (merged_resources, merged_questions):
        assert len(merged.items) == 3
        assert {item.knowledge_base_lineage for item in merged.items} == {
            chunk_one,
            chunk_two,
            table_fact,
        }


def test_server_citation_catalog_binds_public_citation_to_exact_lineage() -> None:
    bundle = _governed_document_bundle((_lineage(),))

    catalog = EvidenceCitationCatalogBuilderV1().build_server_catalog(bundle)

    assert len(catalog.entries) == 1
    entry = catalog.entries[0]
    assert entry.citation == catalog.public_catalog.items[0]
    assert entry.knowledge_base_lineage == _lineage()
    assert entry.citation.evidence_id == bundle.items[0].evidence_id
    assert "knowledge_base_lineage" not in catalog.public_catalog.model_dump(mode="json")
    assert catalog.created_at.tzinfo is not None
    assert catalog.retain_until >= catalog.created_at + timedelta(days=360)


def test_lineaged_catalog_fails_closed_on_missing_or_misbound_document_lineage() -> None:
    lineage = _lineage()
    partial = _governed_document_bundle((lineage, None))
    with pytest.raises(ValueError, match="every document citation requires exact lineage"):
        EvidenceCitationCatalogBuilderV1().build_server_catalog(partial)

    wrong_content = _governed_document_bundle((lineage,))
    governed = wrong_content.items[0]
    content = governed.candidate.content
    assert isinstance(content, DocumentSupportContent)
    tampered_content = content.model_copy(update={"file_id": "doc-other"})
    tampered_candidate = governed.candidate.model_copy(update={"content": tampered_content})
    tampered_bundle = wrong_content.model_copy(
        update={"items": (governed.model_copy(update={"candidate": tampered_candidate}),)}
    )
    with pytest.raises(ValueError, match="lineage document binding mismatch"):
        EvidenceCitationCatalogBuilderV1().build_server_catalog(tampered_bundle)


def test_pinned_catalog_requires_lineage_even_for_a_single_legacy_document() -> None:
    legacy_bundle = _governed_document_bundle((None,))

    with pytest.raises(ValueError, match="every document citation requires exact lineage"):
        EvidenceCitationCatalogBuilderV1().build_server_catalog(
            legacy_bundle,
            require_knowledge_base_lineage=True,
        )


def _governed_document_bundle(
    lineages: tuple[KnowledgeBaseEvidenceLineageV1 | None, ...],
):
    base = _accepted_result_v2().analysis_input
    assert base is not None
    base_bundle = base.evidence
    base_governed = base_bundle.items[0]
    governed_items = []
    for index, lineage in enumerate(lineages, start=1):
        pack = EvidencePack(
            query="policy",
            index_version=(
                lineage.document_index_version_id if lineage is not None else "legacy-index"
            ),
            items=[
                EvidenceItem(
                    text=f"governed document evidence {index}",
                    score=0.9,
                    source_type="chunk",
                    kb_id="kb-1",
                    file_id="doc-1",
                    index_version=(
                        lineage.document_index_version_id if lineage is not None else "legacy-index"
                    ),
                    knowledge_base_lineage=lineage,
                )
            ],
        )
        payload = evidence_pack_to_document_excerpts(pack, expected_knowledge_base_id="kb-1")
        legacy_payload = DocumentExcerptsPayload(
            excerpts=tuple(
                excerpt.model_copy(update={"knowledge_base_lineage": None})
                for excerpt in payload.excerpts
            ),
            embedding_fingerprint=payload.embedding_fingerprint,
        )
        envelope = result(
            payload=legacy_payload,
            tool_call_id=f"call-catalog-{index}",
            node_id=f"node-catalog-{index}",
            capability_id="knowledge_search",
            source_kind="knowledge_document",
            source_id="kb-1",
            requirement_id="document-required",
            evidence_kind="document_support",
        )
        provenance = envelope.provenance[0].model_copy(
            update={
                "index_version": (
                    lineage.document_index_version_id if lineage is not None else "legacy-index"
                ),
                "document_id": "doc-1",
            }
        )
        envelope = ToolResultEnvelope.model_validate(
            {
                **envelope.model_dump(),
                "payload": payload,
                "payload_descriptor": describe_inline_payload(payload, item_count=1),
                "provenance": (provenance,),
                "knowledge_base_ids": ("kb-1",),
                "document_ids": ("doc-1",),
            }
        )
        candidate = default_normalizer_registry().normalize(envelope, batch(envelope))[0]
        governed_items.append(
            base_governed.model_copy(
                update={
                    "evidence_id": f"evidence-catalog-{index}",
                    "candidate": candidate,
                }
            )
        )
    return base_bundle.model_copy(update={"items": tuple(governed_items)})


class _Resolver:
    def __init__(
        self,
        snapshot_ref: KnowledgeBaseSnapshotRef,
        table_facts: tuple[TableFact, ...],
    ) -> None:
        self._snapshot_ref = snapshot_ref
        self._table_facts = table_facts

    def inspect_snapshot_document_lineage(
        self,
        snapshot_ref: KnowledgeBaseSnapshotRef,
    ) -> KnowledgeBaseSnapshotDocumentLineageInspection:
        return KnowledgeBaseSnapshotDocumentLineageInspection(
            snapshot_ref=snapshot_ref,
            content_manifest_hash="c" * 64,
            content_version_manifest=_manifest(),
        )

    def resolve_knowledge_base_snapshot(
        self,
        snapshot_ref: KnowledgeBaseSnapshotRef,
    ) -> ResolvedKnowledgeBaseRetrievalArtifacts:
        assert snapshot_ref == self._snapshot_ref
        return ResolvedKnowledgeBaseRetrievalArtifacts(
            snapshot_ref=snapshot_ref,
            document_index_binding=RetrievalIndexBinding(
                collection="immutable-release-7",
                index_version=snapshot_ref.document_index_version_id,
            ),
            document_chunk_ids=("chunk-1",),
            table_fact_index_version_id=snapshot_ref.table_fact_index_version_id,
            table_facts=self._table_facts,
            content_version_manifest=_manifest(),
        )


class _VectorStore(VectorStore):
    def __init__(self, records: list[ScoredRecord]) -> None:
        self._records = records

    def query(self, collection, text, *, top_k=5, where=None):
        return list(self._records)

    def query_identifiers(self, collection, text, *, top_k=5, where=None):
        return []

    def upsert(self, collection, records):
        raise NotImplementedError

    def replace_by_file(self, collection, file_id, records, *, kb_id=None):
        raise NotImplementedError

    def delete_by_file(self, collection, file_id, *, kb_id=None):
        raise NotImplementedError

    def update_file_name(self, collection, file_id, file_name, *, kb_id=None):
        raise NotImplementedError

    def set_file_enabled(self, collection, file_id, enabled, *, kb_id=None):
        raise NotImplementedError

    def count(self, collection):
        return len(self._records)

    def list_by_file(self, collection, file_id, *, kb_id=None):
        return []

    def inspect_collection(self, collection):
        raise NotImplementedError

    def collections(self):
        return {}

    def clear(self, collection=None):
        return 0


class _ExplodingArtifactReader:
    def __getattr__(self, name):
        raise AssertionError(f"physical artifact reader must not be opened: {name}")


class _ContentVersionReader:
    def __init__(self, content_version: KnowledgeBaseContentVersion) -> None:
        self._content_version = content_version

    def get_content_version(self, kb_id, content_version_id):
        return self._content_version


class _RecordingAccessGuard:
    def __init__(self, *, events: list[str] | None = None) -> None:
        self.stages: list[str] = []
        self.targets = ()
        self._events = events

    def require_access(self, **kwargs):
        self.stages.append(kwargs["stage"])
        if self._events is not None:
            self._events.append(f"guard:{kwargs['stage']}")
        self.targets = kwargs["targets"]
        return object()


class _RecordingMembershipVerifier:
    def __init__(self, events: list[str]) -> None:
        self._events = events
        self.lineages: tuple[KnowledgeBaseEvidenceLineageV1, ...] = ()

    def require_membership(
        self,
        lineages: tuple[KnowledgeBaseEvidenceLineageV1, ...],
    ) -> None:
        self._events.append("membership:verify")
        self.lineages = lineages


class _RecordingEvidenceAssembler:
    def __init__(self, events: list[str]) -> None:
        self._events = events
        self._delegate = EvidenceAssembler(default_normalizer_registry())

    def ingest(self, *args, **kwargs):
        self._events.append("assembler:ingest")
        return self._delegate.ingest(*args, **kwargs)

    def __getattr__(self, name: str):
        return getattr(self._delegate, name)


def _membership_release(kb_id: str, ordinal: int) -> KnowledgeBaseRelease:
    created_at = datetime(2026, 8, 16, 10, 0, tzinfo=UTC)
    return KnowledgeBaseRelease(
        release_id=f"release-{ordinal}",
        kb_id=kb_id,
        release_number=ordinal,
        status="ready",
        content_version_id=f"content-{ordinal}",
        document_index_version_id=f"document-index-{ordinal}",
        table_fact_index_version_id=f"table-index-{ordinal}",
        profile_version_id=f"profile-{ordinal}",
        profile_index_version_id=f"profile-index-{ordinal}",
        created_at=created_at,
        ready_at=created_at,
        retain_until=created_at + timedelta(days=360),
    )


class _MembershipVersionReader:
    def __init__(self, releases: tuple[KnowledgeBaseRelease, ...]) -> None:
        self._releases = {(item.kb_id, item.release_id): item for item in releases}

    def get_release(self, kb_id: str, release_id: str) -> KnowledgeBaseRelease | None:
        return self._releases.get((kb_id, release_id))


class _MembershipArtifactResolver:
    def resolve_knowledge_base_snapshot(
        self,
        snapshot_ref: KnowledgeBaseSnapshotRef,
    ) -> ResolvedKnowledgeBaseRetrievalArtifacts:
        ordinal = snapshot_ref.release_number
        content_hash = (f"{ordinal:x}" * 64)[:64]
        manifest = (
            ContentVersionManifestItem(
                document_id=f"doc-{ordinal}",
                revision_id=f"revision-{ordinal}",
                revision_number=ordinal,
                content_hash=content_hash,
                display_name=f"document-{ordinal}.pdf",
                enabled=True,
            ),
        )
        fact = TableFact(
            fact_id=f"fact-{ordinal}",
            kb_id=snapshot_ref.kb_id,
            file_id=f"doc-{ordinal}",
            table_id=f"table-{ordinal}",
            row_id=f"row-{ordinal}",
            company="Acme",
            product_model=f"P-{ordinal}",
            row_text=f"model=P-{ordinal}",
            confidence=1.0,
        )
        return ResolvedKnowledgeBaseRetrievalArtifacts(
            snapshot_ref=snapshot_ref,
            document_index_binding=RetrievalIndexBinding(
                collection=f"immutable-{ordinal}",
                index_version=snapshot_ref.document_index_version_id,
            ),
            document_chunk_ids=(f"chunk-{ordinal}",),
            table_fact_index_version_id=snapshot_ref.table_fact_index_version_id,
            table_facts=(fact,),
            content_version_manifest=manifest,
        )
