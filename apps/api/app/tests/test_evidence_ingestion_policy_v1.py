from datetime import timedelta

import pytest

from app.application.evidence_assembler import EvidenceAssembler
from app.domain.agent_run.execution_result import (
    BusinessRecord,
    BusinessRecordsPayload,
    DocumentExcerpt,
    DocumentExcerptsPayload,
    Freshness,
)
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionError, EvidenceAdmissionGate
from app.domain.evidence.normalizers import default_normalizer_registry
from app.tests._evidence_ingress_fixtures import NOW, batch, ingress_context, result


def _business_processing(*, records: int = 1):
    envelope = result(
        payload=BusinessRecordsPayload(
            columns=("order_no", "amount"),
            records=tuple(
                BusinessRecord(
                    record_id=f"row-{index}",
                    values={"order_no": f"SAFE-{index}", "amount": "12.30"},
                )
                for index in range(1, records + 1)
            ),
        ),
        tool_call_id="call-db",
        node_id="node-db",
        capability_id="business_lookup",
        source_kind="governed_database",
        source_id="sales-smoke",
        requirement_id="records-required",
        evidence_kind="business_record",
        freshness=Freshness(status="known", data_as_of=NOW),
    )
    execution = batch(envelope)
    return EvidenceAssembler(default_normalizer_registry()).ingest(
        execution,
        ingress_context(execution),
    )


def _document_processing():
    envelope = result(
        payload=DocumentExcerptsPayload(
            excerpts=(
                DocumentExcerpt(
                    excerpt_id="excerpt-1",
                    source_type="chunk",
                    text="document excerpt with unknown cutoff",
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
    execution = batch(envelope)
    return EvidenceAssembler(default_normalizer_registry()).ingest(
        execution,
        ingress_context(execution),
    )


def test_admission_accounts_for_every_candidate_and_emits_payload_free_audit() -> None:
    processing = _business_processing(records=2)
    admitted = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=processing.runtime_ref.policy_snapshot_version
        )
    ).admit(processing, assessed_at=NOW)

    assert len(admitted.candidate_ids) == 2
    assert len(admitted.items) == 2
    assert len(admitted.decisions) == 2
    assert len(admitted.audit_records) == 2
    assert {item.outcome for item in admitted.decisions} == {"accepted"}
    assert {item.candidate_id for item in admitted.decisions} == set(
        admitted.candidate_ids
    )
    audit_json = "".join(item.model_dump_json() for item in admitted.audit_records)
    assert "SAFE-" not in audit_json
    assert "values" not in audit_json
    assert "order_no" not in audit_json


def test_admission_retains_empty_and_failed_call_refs_without_fabricating_decisions() -> None:
    empty = result(
        payload=None,
        tool_call_id="call-empty",
        node_id="node-empty",
        capability_id="knowledge_search",
        source_kind="knowledge_document",
        source_id="kb-default",
        requirement_id="document-required",
        evidence_kind="document_support",
        status="empty",
    )
    failed = result(
        payload=None,
        tool_call_id="call-failed",
        node_id="node-failed",
        capability_id="business_lookup",
        source_kind="governed_database",
        source_id="sales-smoke",
        requirement_id="record-required",
        evidence_kind="business_record",
        status="failed",
    )
    execution = batch(empty, failed)
    processing = EvidenceAssembler(default_normalizer_registry()).ingest(
        execution,
        ingress_context(execution),
    )

    admitted = EvidenceAdmissionGate(
        default_admission_policy(policy_snapshot_version="policy-v1")
    ).admit(processing, assessed_at=NOW)

    assert admitted.items == ()
    assert admitted.decisions == ()
    assert admitted.audit_records == ()
    assert admitted.empty_tool_call_ids == ("call-empty",)
    assert admitted.non_candidate_tool_call_ids == ("call-failed",)


def test_document_unknown_freshness_is_kept_with_explicit_limitation() -> None:
    processing = _document_processing()

    admitted = EvidenceAdmissionGate(
        default_admission_policy(policy_snapshot_version="policy-v1")
    ).admit(processing, assessed_at=NOW)

    assert len(admitted.items) == 1
    assert admitted.decisions[0].outcome == "accepted_with_limitation"
    assert "FRESHNESS_UNKNOWN_NOT_COVERED" in admitted.decisions[0].reason_codes
    assert "coverage" not in admitted.model_dump()


def test_admission_revalidates_processing_refs_before_any_decision() -> None:
    processing = _business_processing()
    candidate = processing.candidates[0]
    other_request = candidate.request_ref.model_copy(update={"actor_id": "other-user"})
    tampered_candidate = candidate.model_copy(update={"request_ref": other_request})
    tampered = processing.model_copy(update={"candidates": (tampered_candidate,)})

    with pytest.raises(EvidenceAdmissionError) as caught:
        EvidenceAdmissionGate(
            default_admission_policy(policy_snapshot_version="policy-v1")
        ).admit(tampered, assessed_at=NOW)

    assert caught.value.code == "MALFORMED_EVIDENCE_PROCESSING_RESULT"


def test_expired_scope_grant_is_rejected_with_a_payload_free_audit() -> None:
    processing = _business_processing()

    admitted = EvidenceAdmissionGate(
        default_admission_policy(policy_snapshot_version="policy-v1")
    ).admit(processing, assessed_at=NOW + timedelta(minutes=10))

    assert admitted.items == ()
    assert admitted.decisions[0].outcome == "rejected"
    assert "SCOPE_GRANT_EXPIRED_AT_ADMISSION" in admitted.decisions[0].reason_codes
    assert admitted.audit_records[0].outcome == "rejected"
    assert admitted.decisions[0].audit_ref == admitted.audit_records[0].audit_id
