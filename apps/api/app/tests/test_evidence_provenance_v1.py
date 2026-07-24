from datetime import timedelta

from app.application.evidence_assembler import EvidenceAssembler
from app.domain.agent_run.execution_result import (
    BusinessRecord,
    BusinessRecordsPayload,
    DocumentExcerpt,
    DocumentExcerptsPayload,
    Freshness,
)
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.evidence.provenance import assess_provenance, default_provenance_policy
from app.tests._evidence_ingress_fixtures import NOW, batch, ingress_context, result


def _candidate(*, document: bool = False):
    if document:
        envelope = result(
            payload=DocumentExcerptsPayload(
                excerpts=(
                    DocumentExcerpt(
                        excerpt_id="excerpt-1",
                        source_type="chunk",
                        text="governed document excerpt",
                        knowledge_base_id="kb-default",
                        file_id="file-1",
                    ),
                )
            ),
            tool_call_id="call-rag",
            node_id="node-rag",
            capability_id="knowledge_search",
            source_kind="knowledge_document",
            source_id="kb-default",
            requirement_id="document-required",
            evidence_kind="document_support",
            freshness=Freshness(status="unknown", reason_code="DOCUMENT_DATE_UNKNOWN"),
        )
    else:
        envelope = result(
            payload=BusinessRecordsPayload(
                columns=("order_no",),
                records=(
                    BusinessRecord(
                        record_id="row-1",
                        values={"order_no": "SAFE-001"},
                    ),
                ),
            ),
            tool_call_id="call-db",
            node_id="node-db",
            capability_id="business_lookup",
            source_kind="governed_database",
            source_id="sales-smoke",
            requirement_id="record-required",
            evidence_kind="business_record",
        )
    execution = batch(envelope)
    processing = EvidenceAssembler(default_normalizer_registry()).ingest(
        execution,
        ingress_context(execution),
    )
    return processing.candidates[0]


def test_provenance_verifies_runtime_bound_database_and_document_lineage() -> None:
    policy = default_provenance_policy()

    business = assess_provenance(_candidate(), policy, assessed_at=NOW)
    document = assess_provenance(_candidate(document=True), policy, assessed_at=NOW)

    assert business.status == "verified"
    assert document.status == "verified"
    assert business.reason_codes == ("PROVENANCE_VERIFIED",)
    assert document.source_refs[0].startswith(
        "knowledge_document:kb-default@kb-default-v1#"
    )


def test_provenance_rejects_release_profile_and_source_kind_mismatch() -> None:
    candidate = _candidate()
    source = candidate.provenance[0].model_copy(
        update={
            "release_id": "other-release",
            "data_profile_id": "other-profile",
            "source_kind": "knowledge_document",
        }
    )
    tampered = candidate.model_copy(update={"provenance": (source,)})

    assessment = assess_provenance(
        tampered,
        default_provenance_policy(),
        assessed_at=NOW,
    )

    assert assessment.status == "rejected"
    assert set(assessment.reason_codes) >= {
        "PROVENANCE_RELEASE_MISMATCH",
        "PROVENANCE_DATA_PROFILE_MISMATCH",
        "PROVENANCE_SOURCE_KIND_NOT_ALLOWED",
    }


def test_provenance_rejects_missing_required_version_and_future_retrieval() -> None:
    candidate = _candidate(document=True)
    source = candidate.provenance[0].model_copy(
        update={
            "index_version": None,
            "retrieved_at": NOW + timedelta(minutes=1),
        }
    )
    tampered = candidate.model_copy(update={"provenance": (source,)})

    assessment = assess_provenance(
        tampered,
        default_provenance_policy(),
        assessed_at=NOW,
    )

    assert assessment.status == "rejected"
    assert set(assessment.reason_codes) == {
        "PROVENANCE_INDEX_VERSION_REQUIRED",
        "PROVENANCE_RETRIEVED_AT_IN_FUTURE",
    }
