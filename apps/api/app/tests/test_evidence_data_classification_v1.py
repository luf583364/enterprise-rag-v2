from app.application.evidence_assembler import EvidenceAssembler
from app.domain.agent_run.execution_result import BusinessRecord, BusinessRecordsPayload
from app.domain.evidence.decisions import (
    EvidenceAdmissionPolicy,
    default_admission_policy,
)
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.normalizers import default_normalizer_registry
from app.tests._evidence_ingress_fixtures import NOW, batch, ingress_context, result


def _processing(classification: str):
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
        tool_call_id=f"call-{classification}",
        node_id=f"node-{classification}",
        capability_id="business_lookup",
        source_kind="governed_database",
        source_id="sales-smoke",
        requirement_id="record-required",
        evidence_kind="business_record",
        data_classification=classification,  # type: ignore[arg-type]
    )
    execution = batch(envelope)
    return EvidenceAssembler(default_normalizer_registry()).ingest(
        execution,
        ingress_context(execution),
    )


def _with_maximum(
    policy: EvidenceAdmissionPolicy,
    maximum: str,
) -> EvidenceAdmissionPolicy:
    payload = policy.model_dump()
    payload["maximum_data_classification"] = maximum
    return EvidenceAdmissionPolicy.model_validate(payload)


def test_internal_and_confidential_are_admitted_under_confidential_ceiling() -> None:
    for classification in ("internal", "confidential"):
        processing = _processing(classification)
        result_value = EvidenceAdmissionGate(
            default_admission_policy(policy_snapshot_version="policy-v1")
        ).admit(processing, assessed_at=NOW)

        assert result_value.decisions[0].outcome == "accepted"
        assert len(result_value.items) == 1


def test_confidential_is_rejected_under_internal_ceiling_with_audit() -> None:
    processing = _processing("confidential")
    policy = _with_maximum(
        default_admission_policy(policy_snapshot_version="policy-v1"),
        "internal",
    )

    result_value = EvidenceAdmissionGate(policy).admit(processing, assessed_at=NOW)

    assert result_value.items == ()
    assert result_value.decisions[0].outcome == "rejected"
    assert "EVIDENCE_DATA_CLASSIFICATION_NOT_ALLOWED" in (
        result_value.decisions[0].reason_codes
    )
    assert result_value.audit_records[0].outcome == "rejected"


def test_restricted_inline_candidate_always_requires_restricted_path() -> None:
    processing = _processing("restricted")

    result_value = EvidenceAdmissionGate(
        default_admission_policy(policy_snapshot_version="policy-v1")
    ).admit(processing, assessed_at=NOW)

    assert result_value.items == ()
    assert result_value.decisions[0].outcome == "rejected"
    assert "RESTRICTED_EVIDENCE_REQUIRES_RESTRICTED_PATH" in (
        result_value.decisions[0].reason_codes
    )
    serialized_audit = result_value.audit_records[0].model_dump_json()
    assert "SAFE-001" not in serialized_audit
    assert "order_no" not in serialized_audit


def test_policy_snapshot_mismatch_is_rejected_and_audited() -> None:
    processing = _processing("internal")

    result_value = EvidenceAdmissionGate(
        default_admission_policy(policy_snapshot_version="other-policy")
    ).admit(processing, assessed_at=NOW)

    assert result_value.items == ()
    assert result_value.decisions[0].outcome == "rejected"
    assert "EVIDENCE_POLICY_SNAPSHOT_MISMATCH" in (
        result_value.decisions[0].reason_codes
    )
    assert result_value.audit_records[0].policy_snapshot_version == "policy-v1"
