"""Offline candidate for a sales brief. No connectors, runtime grants or model calls."""

from datetime import date, timedelta
from decimal import Decimal, localcontext

from pydantic import AwareDatetime, Field, ValidationError

from app.domain.analytics.monthly_summary import monthly_statistics
from app.domain.analytics.order_reconciliation import OrderReconciliation, ReconciliationScope
from app.domain.analytics.sales_provider import Digest, SalesReceipt
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel


class SalesClause(ContractModel):
    """The exact reviewed passage, already admitted for the selected scope."""

    evidence_id: ContractId
    lineage: KnowledgeBaseEvidenceLineageV1
    scope_ref: Digest
    locator: ContractId
    text: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    effective_from: date
    effective_until_exclusive: date | None = None


class InvestigationApproval(ContractModel):
    """Trusted input from the fixture. Pins are supplied independently of the draft."""

    scope: ReconciliationScope
    verified_reconciliation_hash: Digest
    receipt_hash: Digest
    applicable_clause_hash: Digest
    readers: frozenset[ContractId]
    permitted: bool = Field(strict=True)


class SalesInvestigation(ContractModel):
    """Aggregate facts only. No order IDs, customers or source rows for readers."""

    binding_hash: Digest
    month: date
    previous_month: date
    data_as_of: AwareDatetime
    current_cny: Decimal
    previous_cny: Decimal
    change_cny: Decimal
    rate_percent: Decimal | None
    attachment_cny: Decimal
    gap_cny: Decimal
    exception_keys: int
    receipt_id: ContractId
    attachment_coverage_id: ContractId
    system_coverage_id: ContractId
    clause: SalesClause


def _binding(approval: InvestigationApproval) -> str:
    if (
        approval.permitted is not True
        or approval.scope.authorized is not True
        or not isinstance(approval.readers, frozenset)
        or not approval.readers
    ):
        raise PermissionError("INVESTIGATION_ACCESS_DENIED")
    # Audience membership is checked on every read, independently of fact identity.
    return canonical_sha256(approval.model_dump(mode="json", exclude={"readers"}))


def investigate_sales(
    comparison: OrderReconciliation,
    receipt: SalesReceipt,
    clause: SalesClause,
    *,
    current: InvestigationApproval,
) -> SalesInvestigation:
    """Use an independently verified reconciliation and exactly two authorized months."""
    binding = _binding(current)
    # A restored receipt can bypass Money validation via model_copy.
    try:
        receipt = SalesReceipt.model_validate(
            receipt.model_dump(exclude_unset=True, warnings=False), strict=True
        )
    except ValidationError:
        raise ValueError("INVESTIGATION_INVALID_RECEIPT") from None
    scope = current.scope
    selection = scope.selection
    month = selection.period_start
    previous = (month - timedelta(days=1)).replace(day=1)
    if (
        comparison.scope != scope
        or comparison.result_hash != current.verified_reconciliation_hash
        or canonical_sha256(receipt) != current.receipt_hash
        or canonical_sha256(clause) != current.applicable_clause_hash
    ):
        raise PermissionError("INVESTIGATION_SOURCE_CHANGED")
    if (
        receipt.request_id != scope.request_id
        or receipt.scope_ref != scope.scope_ref
        or clause.scope_ref != scope.scope_ref
        or receipt.selection != selection.model_copy(update={"period_start": previous})
    ):
        raise PermissionError("INVESTIGATION_SCOPE_MISMATCH")
    if (
        clause.lineage.source_kind != "chunk"
        or clause.effective_from > month
        or (
            clause.effective_until_exclusive is not None
            and clause.effective_until_exclusive < selection.period_end_exclusive
        )
    ):
        raise ValueError("INVESTIGATION_CLAUSE_NOT_APPLICABLE")
    references = (receipt.receipt_id, clause.evidence_id, *comparison.evidence_ids)
    if len(set(references)) != len(references):
        raise ValueError("INVESTIGATION_AMBIGUOUS_EVIDENCE")
    if selection.months() != [month.strftime("%Y-%m")] or any(
        m.state != "value" for m in receipt.months
    ):
        raise ValueError("INVESTIGATION_MONTHS_INCOMPLETE")
    prior, amount = (Decimal(m.value) for m in receipt.months)
    if not comparison.system_count or not comparison.attachment_count:
        raise ValueError("INVESTIGATION_MISSING_DETAIL")
    with localcontext() as ctx:
        ctx.prec = 50
        if amount != Decimal(comparison.system_total_fen).scaleb(-2):
            raise ValueError("INVESTIGATION_TOTAL_MISMATCH")
        attachment = Decimal(comparison.attachment_total_fen).scaleb(-2)
        rate = None
        if prior > 0:
            stats = monthly_statistics(((previous, prior), (month, amount)), unit="CNY")
            rate = next(s.value for s in stats if s.formula_id == "monthly_summary.latest_change")
        return SalesInvestigation(
            binding_hash=binding,
            month=month,
            previous_month=previous,
            data_as_of=receipt.data_as_of,
            current_cny=amount,
            previous_cny=prior,
            change_cny=amount - prior,
            rate_percent=rate,
            attachment_cny=attachment,
            gap_cny=attachment - amount,
            exception_keys=comparison.difference_count,
            receipt_id=receipt.receipt_id,
            attachment_coverage_id=comparison.attachment_coverage_id,
            system_coverage_id=comparison.system_coverage_id,
            clause=clause,
        )


def require_brief_access(
    brief: SalesInvestigation, *, current: InvestigationApproval, reader: str, verified_hash: str
) -> None:
    """Check the approved snapshot digest again before sharing, reopening or retrying."""
    if (
        _binding(current) != brief.binding_hash
        or reader not in current.readers
        or canonical_sha256(brief) != verified_hash
    ):
        raise PermissionError("INVESTIGATION_BRIEF_NOT_AVAILABLE")
