"""C5 isolation tests with separate current authorization and approved evidence."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.domain.analytics.order_reconciliation import reconcile_orders, verify_reconciliation
from app.domain.analytics.sales_investigation import (
    InvestigationApproval,
    SalesClause,
    investigate_sales,
    require_brief_access,
)
from app.domain.analytics.sales_provider import SalesMonth, SalesReceipt, sales_scope_ref
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.test_order_reconciliation import reconciliation_case


def case(prior="2400000", latest="2100000"):
    scope, attachment, system = reconciliation_case()
    result = reconcile_orders(attachment, system, current=scope)
    verify_reconciliation(result, attachment, system, current=scope)
    return result, *evidence_for(result, prior, latest)


def evidence_for(result, prior="2400000", latest="2100000"):
    scope = result.scope
    sales = SalesReceipt(
        request_id=scope.request_id,
        receipt_id="monthly",
        scope_ref=scope.scope_ref,
        selection=scope.selection.model_copy(update={"period_start": date(2026, 6, 1)}),
        data_as_of=datetime(2026, 8, 1, tzinfo=UTC),
        unit="CNY",
        months=(
            SalesMonth(month="2026-06", state="value", value=prior),
            SalesMonth(month="2026-07", state="value", value=latest),
        ),
    )
    text = "月结前逐笔复核订单差异。"
    clause = SalesClause(
        evidence_id="clause",
        locator="第三条",
        text=text,
        effective_from=date(2026, 7, 1),
        effective_until_exclusive=date(2026, 8, 1),
        scope_ref=scope.scope_ref,
        lineage=KnowledgeBaseEvidenceLineageV1(
            source_kind="chunk",
            kb_id="demo",
            kb_release_id="release",
            content_version_id="content",
            document_index_version_id="index",
            document_id="doc",
            document_revision_id="v1",
            chunk_id="chunk",
            content_hash=canonical_sha256(text),
        ),
    )
    current = InvestigationApproval(
        scope=scope,
        permitted=True,
        readers=frozenset({"manager"}),
        verified_reconciliation_hash=result.result_hash,
        receipt_hash=canonical_sha256(sales),
        applicable_clause_hash=canonical_sha256(clause),
    )
    return sales, clause, current


def test_equal_order_totals_do_not_hide_exceptions_or_establish_causation():
    result, sales, clause, grant = case()
    brief = investigate_sales(result, sales, clause, current=grant)
    assert (brief.current_cny, brief.previous_cny) == (2100000, 2400000)
    assert brief.change_cny == -300000 and brief.rate_percent == Decimal("-12.5")
    assert brief.gap_cny == 0 and brief.exception_keys == 4
    assert brief.receipt_id == sales.receipt_id and brief.clause == clause
    assert brief.attachment_coverage_id == result.attachment_coverage_id
    assert brief.system_coverage_id == result.system_coverage_id
    assert all(line.order_id not in brief.model_dump_json() for line in result.lines)


@pytest.mark.parametrize("baseline", ["0", "-100"])
def test_no_rate_for_nonpositive_base(baseline):
    result, sales, clause, grant = case(prior=baseline)
    brief = investigate_sales(result, sales, clause, current=grant)
    assert brief.rate_percent is None and brief.change_cny == 2100000 - Decimal(baseline)


@pytest.mark.parametrize(
    "source",
    [
        "scope_ref",
        "request_id",
        "data_version",
        "definition_hash",
        "source_id",
        "binding_version",
        "period",
        "empty",
        "total",
    ],
)
def test_independently_pinned_receipt_still_must_match_details(source):
    result, sales, clause, grant = case()
    if source == "empty":
        sales = sales.model_copy(
            update={"months": (SalesMonth(month="2026-06", state="empty"), sales.months[1])}
        )
    elif source == "total":
        sales = sales.model_copy(
            update={
                "months": (
                    sales.months[0],
                    sales.months[1].model_copy(update={"value": "2100000.01"}),
                )
            }
        )
    elif source in {"scope_ref", "request_id"}:
        sales = sales.model_copy(update={source: "9" * 64})
    else:
        update = {"period_start": date(2026, 5, 1)} if source == "period" else {source: "9" * 64}
        sales = sales.model_copy(update={"selection": sales.selection.model_copy(update=update)})
    grant = grant.model_copy(update={"receipt_hash": canonical_sha256(sales)})
    with pytest.raises((ValueError, PermissionError), match="INVESTIGATION_"):
        investigate_sales(result, sales, clause, current=grant)


@pytest.mark.parametrize(
    "update",
    [
        {"effective_from": date(2026, 7, 2)},
        {"effective_until_exclusive": date(2026, 7, 31)},
        {"scope_ref": "a" * 64},
        {"evidence_id": "monthly"},
    ],
)
def test_clause_must_cover_month_scope_and_have_distinct_identity(update):
    result, sales, clause, grant = case()
    clause = clause.model_copy(update=update)
    grant = grant.model_copy(update={"applicable_clause_hash": canonical_sha256(clause)})
    with pytest.raises((ValueError, PermissionError), match="INVESTIGATION_"):
        investigate_sales(result, sales, clause, current=grant)


def test_updated_clause_needs_new_approval_and_creates_new_revision():
    result, sales, clause, grant = case()
    prior = investigate_sales(result, sales, clause, current=grant)
    changed = clause.model_copy(
        update={"lineage": clause.lineage.model_copy(update={"kb_release_id": "new"})}
    )
    with pytest.raises(PermissionError):
        investigate_sales(result, sales, changed, current=grant)
    updated = grant.model_copy(update={"applicable_clause_hash": canonical_sha256(changed)})
    fresh = investigate_sales(result, sales, changed, current=updated)
    assert prior.binding_hash != fresh.binding_hash
    with pytest.raises(PermissionError):
        require_brief_access(
            prior, current=updated, reader="manager", verified_hash=canonical_sha256(prior)
        )


def test_reader_change_can_reuse_verified_summary_without_reopening_rows():
    result, sales, clause, grant = case()
    brief = investigate_sales(result, sales, clause, current=grant)
    digest = canonical_sha256(brief)
    revised = grant.model_copy(update={"readers": frozenset({"other"})})
    require_brief_access(brief, current=revised, reader="other", verified_hash=digest)
    with pytest.raises(PermissionError):
        require_brief_access(brief, current=revised, reader="manager", verified_hash=digest)
    with pytest.raises(PermissionError):
        require_brief_access(
            brief.model_copy(update={"gap_cny": Decimal(2)}),
            current=grant,
            reader="manager",
            verified_hash=digest,
        )


@pytest.mark.parametrize(
    "change", ["revoked", "narrower", "updated_receipt", "unverified", "no_readers", "substring"]
)
def test_access_is_rechecked_for_generation_and_download(change):
    result, sales, clause, grant = case()
    brief = investigate_sales(result, sales, clause, current=grant)
    update = {
        "revoked": {"permitted": False},
        "narrower": {"scope": grant.scope.model_copy(update={"scope_ref": "7" * 64})},
        "updated_receipt": {"receipt_hash": "3" * 64},
        "unverified": {"verified_reconciliation_hash": "4" * 64},
        "no_readers": {"readers": frozenset()},
        "substring": {"readers": "other-manager"},
    }[change]
    changed = grant.model_copy(update=update)
    with pytest.raises(PermissionError):
        investigate_sales(result, sales, clause, current=changed)
    with pytest.raises(PermissionError):
        require_brief_access(
            brief, current=changed, reader="manager", verified_hash=canonical_sha256(brief)
        )


@pytest.mark.parametrize("amount", ["NaN", "1E10", "0.00001"])
def test_restored_invalid_money_cannot_affect_comparison(amount):
    result, sales, clause, grant = case()
    baseline = sales.months[0].model_copy(update={"value": amount})
    sales = sales.model_copy(update={"months": (baseline, sales.months[1])})
    grant = grant.model_copy(update={"receipt_hash": canonical_sha256(sales)})
    with pytest.raises(ValueError, match="INVESTIGATION_INVALID_RECEIPT"):
        investigate_sales(result, sales, clause, current=grant)


def test_missing_detail_is_not_a_zero_sales_month():
    scope, attachment, system = reconciliation_case()
    system = system.model_copy(update={"rows": (), "expected_count": 0, "expected_total_fen": 0})
    result = reconcile_orders(attachment, system, current=scope)
    sales, clause, grant = evidence_for(result, latest="0")
    with pytest.raises(ValueError, match="INVESTIGATION_MISSING_DETAIL"):
        investigate_sales(result, sales, clause, current=grant)


def test_narrower_region_requires_new_projections_and_new_monthly_comparison():
    result, sales, clause, grant = case()
    previous = investigate_sales(result, sales, clause, current=grant)
    scope, attachment, system = reconciliation_case()
    east = scope.model_copy(
        update={
            "scope_ref": sales_scope_ref("sales", ["customer_sales_region=华东"], ["sales_amount"]),
            "joint_grant_ref": "c" * 64,
            "authorization_revision": 2,
        }
    )

    # The two authorized projections independently cover S07 and S08 only.
    def narrow(snapshot, amount):
        return snapshot.model_copy(
            update={
                "scope": east,
                "rows": snapshot.rows[:2],
                "expected_count": 2,
                "expected_total_fen": amount,
                "coverage_id": snapshot.coverage_id + "-east",
            }
        )

    left, right = narrow(attachment, 101_000_000), narrow(system, 100_000_000)
    reduced = reconcile_orders(left, right, current=east)
    verify_reconciliation(reduced, left, right, current=east)
    months, rule, updated = evidence_for(reduced, prior="1400000", latest="1000000")
    with pytest.raises(PermissionError):
        require_brief_access(
            previous, current=updated, reader="manager", verified_hash=canonical_sha256(previous)
        )
    with pytest.raises(PermissionError):
        investigate_sales(reduced, sales, rule, current=updated)
    brief = investigate_sales(reduced, months, rule, current=updated)
    assert (brief.current_cny, brief.change_cny, brief.gap_cny, brief.exception_keys) == (
        1000000,
        -400000,
        10000,
        1,
    )
    require_brief_access(
        brief, current=updated, reader="manager", verified_hash=canonical_sha256(brief)
    )
