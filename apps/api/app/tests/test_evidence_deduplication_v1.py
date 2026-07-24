from app.domain.agent_run.execution_result import BusinessRecord, BusinessRecordsPayload
from app.domain.evidence.deduplication import deduplicate_evidence
from app.tests._evidence_bundle_fixtures import admit
from app.tests._evidence_ingress_fixtures import result


def _record_envelope(
    *, call: str, node: str, requirement: str, source_id: str = "sales-smoke"
):
    return result(
        payload=BusinessRecordsPayload(
            columns=("order_no", "amount"),
            records=(
                BusinessRecord(
                    record_id="row-1",
                    values={"order_no": "SAFE-001", "amount": "12.30"},
                ),
            ),
        ),
        tool_call_id=call,
        node_id=node,
        capability_id="business_lookup",
        source_kind="governed_database",
        source_id=source_id,
        requirement_id=requirement,
        evidence_kind="business_record",
        subject_refs=("company-1",),
    )


def test_semantic_duplicates_are_retained_once_and_fully_accounted() -> None:
    admission = admit(
        _record_envelope(call="call-1", node="node-1", requirement="record-required"),
        _record_envelope(call="call-2", node="node-2", requirement="record-required"),
    )

    deduplicated = deduplicate_evidence(admission.items)

    assert len(admission.items) == 2
    assert len(deduplicated.retained_items) == 1
    assert len(deduplicated.duplicate_groups) == 1
    group = deduplicated.duplicate_groups[0]
    assert group.representative_evidence_id == deduplicated.retained_items[0].evidence_id
    assert len(group.duplicate_evidence_ids) == 1


def test_equal_content_for_different_requirements_is_not_collapsed() -> None:
    admission = admit(
        _record_envelope(call="call-1", node="node-1", requirement="requirement-a"),
        _record_envelope(call="call-2", node="node-2", requirement="requirement-b"),
    )

    deduplicated = deduplicate_evidence(admission.items)

    assert len(deduplicated.retained_items) == 2
    assert deduplicated.duplicate_groups == ()


def test_equal_values_from_different_provenance_are_retained_as_corroboration() -> None:
    admission = admit(
        _record_envelope(
            call="call-1",
            node="node-1",
            requirement="record-required",
            source_id="sales-primary",
        ),
        _record_envelope(
            call="call-2",
            node="node-2",
            requirement="record-required",
            source_id="sales-audit-copy",
        ),
    )

    deduplicated = deduplicate_evidence(admission.items)

    assert len(deduplicated.retained_items) == 2
    assert deduplicated.duplicate_groups == ()
