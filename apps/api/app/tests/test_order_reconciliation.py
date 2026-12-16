"""Independent full-coverage synthetic order projections. No database or live grants."""

from datetime import date

import pytest
from pydantic import ValidationError

from app.domain.analytics.order_reconciliation import (
    OrderRow,
    OrderSnapshot,
    ReconciliationError,
    ReconciliationScope,
    reconcile_orders,
    verify_reconciliation,
)
from app.domain.analytics.sales_provider import SalesSelection, sales_scope_ref
from app.domain.query_routing.hashing import canonical_sha256


def reconciliation_case():
    """Equal source totals conceal four different discrepancies in the order keys."""
    selection = SalesSelection(
        rule_id="sales_amount_total",
        rule_version="1",
        definition_hash=canonical_sha256(
            {"key": "order_id", "tax": "included", "credits": "signed", "unit": "exact_fen"}
        ),
        source_id="sales",
        binding_version="binding-1",
        data_version="d" * 64,
        period_start=date(2026, 7, 1),
        period_end_exclusive=date(2026, 8, 1),
        granularity="month",
    )
    scope = ReconciliationScope(
        request_id="request-1",
        trace_id="request-1",
        actor_id="actor-a",
        session_id="session-1",
        workspace="hybrid",
        profile_version="profile-1",
        authorization_revision=1,
        scope_ref=sales_scope_ref("sales", ["visible"], ["sales_amount"]),
        selection=selection,
        attachment_ref="att_" + "a" * 32,
        attachment_hash="a" * 64,
        joint_grant_ref="e" * 64,
        authorized=True,
        max_rows=8,
    )

    def snapshot(source, orders):
        return OrderSnapshot(
            scope=scope,
            source=source,
            unit="CNY",
            complete=True,
            coverage_id=f"{source}-coverage",
            expected_count=len(orders),
            expected_total_fen=210_000_000,
            rows=tuple(
                OrderRow(
                    order_id=key,
                    sale_date=date(2026, 7, day),
                    amount_fen=amount,
                    evidence_id=f"{source}-{i}",
                )
                for i, (key, day, amount) in enumerate(orders)
            ),
        )

    attachment = snapshot(
        "attachment",
        (
            ("S07", 10, 50_000_000),
            ("S08", 11, 51_000_000),
            ("S10", 1, 100_000_000),
            ("S11", 31, 4_000_000),
            ("S11", 31, 5_000_000),
        ),
    )
    system = snapshot(
        "system", (("S07", 10, 50_000_000), ("S08", 11, 50_000_000), ("S09", 12, 110_000_000))
    )
    return scope, attachment, system


def test_equal_totals_are_not_a_match_and_every_row_has_one_reference():
    scope, attachment, system = reconciliation_case()
    result = reconcile_orders(attachment, system, current=scope)
    assert result.attachment_total_fen == result.system_total_fen == 210_000_000
    assert (result.attachment_count, result.system_count, result.difference_count) == (5, 3, 4)
    assert [(line.order_id, line.status, line.delta_fen) for line in result.lines] == [
        ("S07", "matched", 0),
        ("S08", "amount_mismatch", 1_000_000),
        ("S09", "system_only", None),
        ("S10", "attachment_only", None),
        ("S11", "ambiguous", None),
    ]
    assert result.lines[-1].evidence_ids == ("attachment-3", "attachment-4")
    assert sorted(result.evidence_ids) == sorted(
        [attachment.coverage_id, system.coverage_id]
        + [row.evidence_id for row in attachment.rows + system.rows]
    )
    verify_reconciliation(result, attachment, system, current=scope)
    reverse = attachment.model_copy(update={"rows": attachment.rows[::-1]})
    assert reconcile_orders(reverse, system, current=scope).result_hash == result.result_hash


@pytest.mark.parametrize(
    "change",
    [
        {"actor_id": "foreign"},
        {"session_id": "other"},
        {"request_id": "next"},
        {"trace_id": "foreign"},
        {"profile_version": "other"},
        {"authorized": False},
        {"authorization_revision": 2},
        {"scope_ref": "1" * 64},
        {"attachment_ref": "different"},
        {"attachment_hash": "2" * 64},
        {"joint_grant_ref": "3" * 64},
    ],
)
def test_reauthorization_and_replay_require_the_original_scope(change):
    scope, attachment, system = reconciliation_case()
    result = reconcile_orders(attachment, system, current=scope)
    other = scope.model_copy(update=change)
    with pytest.raises(ReconciliationError):
        verify_reconciliation(result, attachment, system, current=other)
    with pytest.raises(ReconciliationError):
        reconcile_orders(attachment.model_copy(update={"scope": other}), system, current=scope)


@pytest.mark.parametrize(
    "change",
    [
        {"period_end_exclusive": date(2026, 9, 1)},
        {"source_id": "other"},
        {"binding_version": "binding-2"},
        {"data_version": "b" * 64},
        {"definition_hash": "f" * 64},
    ],
)
def test_different_basis_prevents_comparison(change):
    scope, attachment, system = reconciliation_case()
    changed = scope.model_copy(update={"selection": scope.selection.model_copy(update=change)})
    with pytest.raises(ReconciliationError):
        reconcile_orders(attachment, system.model_copy(update={"scope": changed}), current=scope)


@pytest.mark.parametrize(
    "change",
    [
        {"complete": False},
        {"coverage_id": "attachment-coverage"},
        {"expected_total_fen": 210_000_001},
        {"expected_count": 4},
        {"rows": ()},
    ],
)
def test_a_partial_or_inconsistent_source_cannot_create_unmatched_orders(change):
    scope, attachment, system = reconciliation_case()
    with pytest.raises(ReconciliationError):
        reconcile_orders(attachment, system.model_copy(update=change), current=scope)


@pytest.mark.parametrize("change", [{"authorized": False}, {"max_rows": 7}])
def test_even_matching_snapshots_must_be_authorized_and_within_joint_budget(change):
    scope, attachment, system = reconciliation_case()
    current = scope.model_copy(update=change)
    with pytest.raises(ReconciliationError):
        reconcile_orders(
            attachment.model_copy(update={"scope": current}),
            system.model_copy(update={"scope": current}),
            current=current,
        )


@pytest.mark.parametrize(
    "change",
    [
        {"sale_date": date(2026, 8, 1)},
        {"sale_date": date(2026, 6, 30)},
        {"evidence_id": "system-coverage"},
        {"evidence_id": "system-1"},
        {"evidence_id": "attachment-0"},
    ],
)
def test_scope_and_provenance_of_each_admitted_row(change):
    scope, attachment, system = reconciliation_case()
    rows = (system.rows[0].model_copy(update=change), *system.rows[1:])
    with pytest.raises(ReconciliationError):
        reconcile_orders(attachment, system.model_copy(update={"rows": rows}), current=scope)


def test_inputs_are_strict_and_not_interchangeable():
    scope, attachment, system = reconciliation_case()
    with pytest.raises(ReconciliationError):
        reconcile_orders(system, attachment, current=scope)
    with pytest.raises(ValidationError):
        OrderSnapshot.model_validate({**system.model_dump(), "unit": "USD"})
    with pytest.raises(ValidationError):
        scope.authorized = False
    for change in ({"amount_fen": 10.0}, {"amount_fen": True}, {"order_id": " A"}, {"secret": 1}):
        with pytest.raises(ValidationError):
            OrderRow.model_validate({**attachment.rows[0].model_dump(), **change})


def test_unvalidated_copy_cannot_substitute_currency_or_float_for_exact_fen():
    scope, attachment, system = reconciliation_case()
    amount = system.rows[0].amount_fen
    copied = system.rows[0].model_copy(update={"amount_fen": float(amount)})
    for change in ({"unit": "USD"}, {"rows": (copied, *system.rows[1:])}):
        with pytest.raises(ReconciliationError):
            reconcile_orders(attachment, system.model_copy(update=change), current=scope)


def test_confirmed_empty_is_distinct_from_incomplete():
    scope, attachment, system = reconciliation_case()
    empty = {"rows": (), "expected_count": 0, "expected_total_fen": 0}
    result = reconcile_orders(attachment.model_copy(update=empty), system, current=scope)
    assert result.difference_count == 3
    assert all(line.status == "system_only" for line in result.lines)
    both = reconcile_orders(
        attachment.model_copy(update=empty), system.model_copy(update=empty), current=scope
    )
    assert both.lines == () and both.evidence_ids == (attachment.coverage_id, system.coverage_id)


def test_matched_orders_survive_round_trip_but_changed_evidence_requires_recalculation():
    scope, attachment, system = reconciliation_case()
    rows = tuple(
        row.model_copy(update={"evidence_id": f"sheet-{index}"})
        for index, row in enumerate(system.rows)
    )
    sheet = attachment.model_copy(update={"expected_count": len(rows), "rows": rows})
    result = reconcile_orders(sheet, system, current=scope)
    assert result.difference_count == 0 and len(result.lines) == 3
    restored = type(result).model_validate_json(result.model_dump_json())
    verify_reconciliation(restored, sheet, system, current=scope)
    changed = (rows[0].model_copy(update={"evidence_id": "other-line"}), *rows[1:])
    with pytest.raises(ReconciliationError):
        verify_reconciliation(
            restored, sheet.model_copy(update={"rows": changed}), system, current=scope
        )


def test_duplicate_against_single_match_is_never_collapsed():
    scope, attachment, system = reconciliation_case()
    changed = system.rows[0].model_copy(update={"order_id": "S11"})
    system = system.model_copy(update={"rows": (changed, *system.rows[1:])})
    line = reconcile_orders(attachment, system, current=scope).lines[-1]
    assert line.status == "ambiguous" and line.delta_fen is None
    assert (len(line.attachment), len(line.system)) == (2, 1)


def test_signed_amounts_keep_one_fen_beyond_float_precision():
    scope, attachment, system = reconciliation_case()

    def single(snapshot, amount):
        row = snapshot.rows[0].model_copy(update={"amount_fen": amount})
        return snapshot.model_copy(
            update={"rows": (row,), "expected_count": 1, "expected_total_fen": amount}
        )

    attachment = single(attachment, -(2**54 + 1))
    system = single(system, -(2**54))
    result = reconcile_orders(attachment, system, current=scope)
    assert result.lines[0].delta_fen == -1
    with pytest.raises(ReconciliationError):
        verify_reconciliation(
            result.model_copy(update={"lines": ()}), attachment, system, current=scope
        )
    with pytest.raises(ReconciliationError):
        verify_reconciliation(result, attachment, single(system, -(2**54 + 1)), current=scope)
