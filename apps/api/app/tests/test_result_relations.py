"""Synthetic identities and grains, independent of LF orders, grades and months."""

from decimal import Decimal

import pytest

from app.domain.agent_run.execution_result import BusinessRecord, BusinessRecordsPayload
from app.domain.entity_registry.relations import (
    ResultRelationV1,
    relation_inputs,
    select_result_relation,
    verify_relation_result,
)
from app.domain.analytics.fact_measure import sum_at_fact_grain


def records(*rows):
    return BusinessRecordsPayload(
        columns=tuple(rows[0]) if rows else (),
        records=tuple(
            BusinessRecord(record_id=f"record-{i}", values=row) for i, row in enumerate(rows)
        ),
    )


def relation(**changes):
    return ResultRelationV1(
        **(
            dict(
                relation_id="test.invoice.payments",
                version="1",
                status="approved",
                approval_ref="synthetic-only",
                source_capability="invoice_read",
                target_capability="payment_read",
                entity_namespace="test.invoice",
                source_fields=("company_id", "invoice_id"),
                target_fields=("company_id", "invoice_ref"),
                source_grain=("company_id", "invoice_id"),
                target_grain=("company_id", "payment_id"),
                cardinality="one_to_many",
                max_keys=10,
            )
            | changes
        )
    )


def test_composite_identity_preserves_unmatched_and_never_joins_on_display_name():
    source = records(
        dict(company_id="c1", invoice_id=12, name="同名客户"),
        dict(company_id="c2", invoice_id=12, name="同名客户"),
    )
    target = records(
        dict(company_id="c1", invoice_ref=12, payment_id="p1"),
        dict(company_id="c1", invoice_ref=12, payment_id="p2"),
    )
    assert verify_relation_result(relation(), source, target) == (
        ("record-0", ("record-0", "record-1")),
        ("record-1", ()),
    )
    with pytest.raises(ValueError, match="OUTSIDE_INPUT"):
        verify_relation_result(
            relation(), source, records(dict(company_id="c1", invoice_ref="12", payment_id="p1"))
        )


@pytest.mark.parametrize("status", ["candidate", "disabled"])
def test_unverified_relations_cannot_be_selected_even_with_identical_field_names(status):
    with pytest.raises(ValueError, match="NOT_APPROVED"):
        select_result_relation((relation(status=status),), "invoice_read", "payment_read")


def test_multiple_approved_relations_require_selection_not_first_match():
    with pytest.raises(ValueError, match="AMBIGUOUS"):
        select_result_relation(
            (relation(), relation(relation_id="other")), "invoice_read", "payment_read"
        )
    assert relation(version="2").content_hash != relation().content_hash


def test_many_to_many_requires_explicit_bridge_identity_and_supports_next_hop():
    assignments = relation(
        source_capability="equipment_read",
        target_capability="assignment_read",
        source_fields=("equipment_id",),
        target_fields=("equipment_id",),
        source_grain=("equipment_id",),
        target_grain=("equipment_id", "technician_id"),
        cardinality="many_to_many",
    )
    equipment = records(dict(equipment_id="e1"), dict(equipment_id="e2"))
    bridge = records(
        dict(equipment_id="e1", technician_id="t1"),
        dict(equipment_id="e1", technician_id="t2"),
        dict(equipment_id="e2", technician_id="t1"),
    )
    assert verify_relation_result(assignments, equipment, bridge) == (
        ("record-0", ("record-0", "record-1")),
        ("record-1", ("record-2",)),
    )
    next_hop = relation(
        source_capability="assignment_read",
        target_capability="qualification_read",
        source_fields=("technician_id",),
        target_fields=("technician_id",),
        source_grain=("equipment_id", "technician_id"),
        target_grain=("technician_id", "qualification_id"),
        cardinality="many_to_many",
    )
    assert relation_inputs(next_hop, bridge) == {
        ("t1",): ("record-0", "record-2"),
        ("t2",): ("record-1",),
    }
    qualifications = records(dict(technician_id="t1", qualification_id="q1"))
    assert verify_relation_result(next_hop, bridge, qualifications)[1] == ("record-1", ())


def test_cardinality_and_conflicting_grains_are_not_silently_deduplicated():
    source = records(dict(company_id="c", invoice_id="i"))
    target = records(
        dict(company_id="c", invoice_ref="i", payment_id="p1"),
        dict(company_id="c", invoice_ref="i", payment_id="p2"),
    )
    with pytest.raises(ValueError, match="CARDINALITY"):
        verify_relation_result(relation(cardinality="one_to_one"), source, target)
    with pytest.raises(ValueError, match="SOURCE_IDENTITY_CONFLICT"):
        relation_inputs(
            relation(),
            records(
                dict(company_id="c", invoice_id="i", amount=10),
                dict(company_id="c", invoice_id="i", amount=20),
            ),
        )


@pytest.mark.parametrize("bad_id", [None, "", True])
def test_incomplete_identity_is_not_guessed(bad_id):
    with pytest.raises(ValueError, match="KEY_MISSING"):
        relation_inputs(relation(), records(dict(company_id="c", invoice_id=bad_id)))


def test_batch_and_time_are_part_of_the_declared_key_not_dropped():
    contract = relation(
        source_fields=("batch_id", "valid_on"),
        target_fields=("batch_id", "valid_on"),
        source_grain=("batch_id", "valid_on"),
        target_grain=("batch_id", "valid_on", "event_id"),
    )
    source = records(dict(batch_id="b1", valid_on="2025-04-01"))
    with pytest.raises(ValueError, match="OUTSIDE_INPUT"):
        verify_relation_result(
            contract, source, records(dict(batch_id="b1", valid_on="2025-04-02", event_id="e"))
        )


def test_fact_grain_counts_each_invoice_once_after_payment_fanout():
    payload = records(
        dict(invoice_id="i1", payment_id="p1", quantity=10, unit="kg"),
        dict(invoice_id="i1", payment_id="p2", quantity=10, unit="kg"),
        dict(invoice_id="i2", payment_id=None, quantity=3, unit="kg"),
    )
    assert sum_at_fact_grain(
        payload, grain_fields=("invoice_id",), value_field="quantity", unit_field="unit"
    ) == (Decimal(13), "kg")


@pytest.mark.parametrize(
    "rows, error",
    [
        ((dict(id="a", value=10, unit="kg"), dict(id="a", value=12, unit="kg")), "FACT_CONFLICT"),
        (
            (dict(id="a", value=10, unit="kg"), dict(id="b", value=12, unit="tonne")),
            "UNIT_AMBIGUOUS",
        ),
        ((dict(id="a", value="unknown", unit="kg"),), "VALUE_OR_UNIT_UNKNOWN"),
        ((dict(id="a", value=10, unit=None),), "VALUE_OR_UNIT_UNKNOWN"),
    ],
)
def test_unknown_units_and_conflicts_never_become_zero_or_automatic_conversions(rows, error):
    with pytest.raises(ValueError, match=error):
        sum_at_fact_grain(
            records(*rows), grain_fields=("id",), value_field="value", unit_field="unit"
        )


def test_measure_requires_declared_fact_identity():
    with pytest.raises(ValueError, match="FACT_GRAIN_REQUIRED"):
        sum_at_fact_grain(
            records(dict(value=10)), grain_fields=(), value_field="value", unit_code="tonne"
        )


@pytest.mark.parametrize("change", [None, "links", "parent_hash", "draft"])
def test_relation_proof_cannot_lose_or_reassign_parent_records(change):
    from datetime import datetime, timezone
    from app.domain.entity_registry.relations import ResultRelationProofV1
    from app.domain.evidence.goal_business_records import (
        GoalBusinessEvidenceEntryV1,
        GoalBusinessEvidenceBatchV1,
    )
    from app.domain.evidence.citation_mapper import canonical_citations_from_business_records
    from app.domain.query_routing.hashing import canonical_sha256

    source = records(dict(company_id="c", invoice_id="i1"), dict(company_id="c", invoice_id="i2"))
    target = records(dict(company_id="c", invoice_ref="i1", payment_id="p1"))
    contract = relation()
    proof = ResultRelationProofV1(
        relation=contract,
        source_goal_id="g1",
        source_result_hash="a" * 64,
        record_links=verify_relation_result(contract, source, target),
    )
    if change == "links":
        proof = proof.model_copy(update={"record_links": (("record-1", ("record-0",)),)})
    elif change == "parent_hash":
        proof = proof.model_copy(update={"source_result_hash": "b" * 64})
    elif change == "draft":
        proof = proof.model_copy(
            update={"relation": contract.model_copy(update={"status": "candidate"})}
        )

    def entry(ordinal, payload, query_id, proofs=()):
        goal = f"g{ordinal}"
        return GoalBusinessEvidenceEntryV1(
            ordinal=ordinal,
            goal_id=goal,
            requirement_id=f"r{ordinal}",
            node_id=f"n{ordinal}",
            result_hash="a" * 64,
            node_scope_hash="a" * 64,
            query_id=query_id,
            db_slot="synthetic",
            catalog_hash="a" * 64,
            outcome="ready",
            payload=payload,
            evidence_ids=tuple(
                "order-evidence:"
                + canonical_sha256(
                    {"goal": goal, "result": "a" * 64, "record": row.model_dump(mode="json")}
                )[:32]
                for row in payload.records
            ),
            citations=tuple(
                canonical_citations_from_business_records(
                    payload, citation_namespace="goal:" + canonical_sha256(goal)[:16]
                )
            ),
            relation_proofs=proofs,
        )

    values = dict(
        request_id="request",
        trace_id="trace",
        actor_id="actor",
        release_id="release",
        route_hash="a" * 64,
        grant_hash="a" * 64,
        batch_hash="a" * 64,
        entries=(entry(1, source, "invoice_read"), entry(2, target, "payment_read", (proof,))),
        assessed_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
    )
    if change:
        with pytest.raises(ValueError, match="RELATION_"):
            GoalBusinessEvidenceBatchV1.build(**values)
    else:
        batch = GoalBusinessEvidenceBatchV1.build(**values)
        assert type(batch).model_validate(batch.model_dump(mode="json")) == batch
        assert batch.entries[1].relation_proofs[0].record_links[-1] == ("record-1", ())
