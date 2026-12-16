"""Pure comparison of two pre-authorized, complete order evidence projections.

This module neither authorizes a grant nor reads either source. The caller supplies
a freshly checked joint scope and independently attested controls for each input.
"""

from collections import defaultdict
from datetime import date
from typing import Literal

from pydantic import ConfigDict, Field, ValidationError

from app.domain.analytics.query_budget import QueryBudget
from app.domain.analytics.sales_provider import Digest, SalesSelection
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel


class ReconciliationError(ValueError):
    """No comparison or partial disclosure is permitted for these inputs."""


class _Projection(ContractModel):
    model_config = ConfigDict(strict=True)


class ReconciliationScope(_Projection):
    """Scope shared by both sources. The joint grant must bind both row/field policies."""

    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    session_id: ContractId
    workspace: Literal["hybrid"]
    profile_version: ContractId
    authorization_revision: int = Field(ge=0)
    scope_ref: Digest
    selection: SalesSelection
    attachment_ref: ContractId
    attachment_hash: Digest
    joint_grant_ref: Digest
    authorized: bool
    max_rows: int = Field(ge=1, le=QueryBudget().max_result_rows)


class OrderRow(_Projection):
    # Never normalize the business key or round a source amount during matching.
    order_id: str = Field(pattern=r"^[^\s\x00-\x1f\x7f]{1,128}$")
    sale_date: date
    amount_fen: int
    evidence_id: ContractId


class OrderSnapshot(_Projection):
    source: Literal["attachment", "system"]
    scope: ReconciliationScope
    unit: Literal["CNY"]
    complete: bool
    coverage_id: ContractId
    expected_count: int = Field(ge=0)
    expected_total_fen: int
    rows: tuple[OrderRow, ...]


class ReconciliationLine(_Projection):
    order_id: str
    status: Literal["matched", "amount_mismatch", "attachment_only", "system_only", "ambiguous"]
    attachment: tuple[OrderRow, ...]
    system: tuple[OrderRow, ...]
    delta_fen: int | None

    @property
    def evidence_ids(self) -> tuple[str, ...]:
        return tuple(row.evidence_id for row in self.attachment + self.system)


class OrderReconciliation(_Projection):
    scope: ReconciliationScope
    attachment_count: int
    system_count: int
    attachment_total_fen: int
    system_total_fen: int
    attachment_coverage_id: ContractId
    system_coverage_id: ContractId
    lines: tuple[ReconciliationLine, ...]

    @property
    def difference_count(self) -> int:
        return sum(line.status != "matched" for line in self.lines)

    @property
    def evidence_ids(self) -> tuple[str, ...]:
        return (self.attachment_coverage_id, self.system_coverage_id) + tuple(
            ref for line in self.lines for ref in line.evidence_ids
        )

    @property
    def result_hash(self) -> str:
        return canonical_sha256(self)


def _index(snapshot: OrderSnapshot, seen: set[str]) -> dict[str, list[OrderRow]]:
    # A restored projection may have been rebuilt with model_copy(update=...),
    # which bypasses Pydantic's currency, period and integer constraints.
    try:
        snapshot = OrderSnapshot.model_validate(snapshot.model_dump(warnings=False), strict=True)
    except ValidationError:
        raise ReconciliationError("ORDER_PROJECTION_INVALID") from None
    if snapshot.complete is not True or len(snapshot.rows) != snapshot.expected_count:
        raise ReconciliationError("ORDER_COVERAGE_INCOMPLETE")
    if sum(r.amount_fen for r in snapshot.rows) != snapshot.expected_total_fen:
        raise ReconciliationError("ORDER_CONTROL_TOTAL_MISMATCH")
    period = snapshot.scope.selection
    grouped = defaultdict(list)
    for row in snapshot.rows:
        if not period.period_start <= row.sale_date < period.period_end_exclusive:
            raise ReconciliationError("ORDER_OUTSIDE_PERIOD")
        if row.evidence_id in seen:
            raise ReconciliationError("ORDER_EVIDENCE_COLLISION")
        seen.add(row.evidence_id)
        grouped[row.order_id].append(row)
    return grouped


def _line(key: str, left: list[OrderRow], right: list[OrderRow]) -> ReconciliationLine:
    delta = None
    if len(left) > 1 or len(right) > 1:
        status = "ambiguous"
    elif not left:
        status = "system_only"
    elif not right:
        status = "attachment_only"
    else:
        delta = left[0].amount_fen - right[0].amount_fen
        status = "amount_mismatch" if delta else "matched"
    return ReconciliationLine(
        order_id=key,
        status=status,
        attachment=tuple(sorted(left, key=lambda row: row.evidence_id)),
        system=tuple(sorted(right, key=lambda row: row.evidence_id)),
        delta_fen=delta,
    )


def reconcile_orders(
    attachment: OrderSnapshot, system: OrderSnapshot, *, current: ReconciliationScope
) -> OrderReconciliation:
    """Compare exact order keys. Neither missing rows nor duplicates imply zero amounts."""
    if current.authorized is not True or attachment.scope != current or system.scope != current:
        raise ReconciliationError("ORDER_JOINT_SCOPE_DENIED")
    if (attachment.source, system.source) != ("attachment", "system"):
        raise ReconciliationError("ORDER_SOURCE_MISMATCH")
    if len(attachment.rows) + len(system.rows) > current.max_rows:
        raise ReconciliationError("ORDER_BUDGET_EXCEEDED")
    seen = {attachment.coverage_id, system.coverage_id}
    if len(seen) != 2:
        raise ReconciliationError("ORDER_EVIDENCE_COLLISION")
    left = _index(attachment, seen)
    right = _index(system, seen)
    return OrderReconciliation(
        scope=current,
        attachment_count=attachment.expected_count,
        system_count=system.expected_count,
        attachment_total_fen=attachment.expected_total_fen,
        system_total_fen=system.expected_total_fen,
        attachment_coverage_id=attachment.coverage_id,
        system_coverage_id=system.coverage_id,
        lines=tuple(
            _line(key, left.get(key, []), right.get(key, []))
            for key in sorted(left.keys() | right.keys())
        ),
    )


def verify_reconciliation(
    result: OrderReconciliation,
    attachment: OrderSnapshot,
    system: OrderSnapshot,
    *,
    current: ReconciliationScope,
) -> None:
    """Replay against the authoritative projections before disclosing a prior comparison."""
    if reconcile_orders(attachment, system, current=current).result_hash != result.result_hash:
        raise ReconciliationError("ORDER_RECONCILIATION_CHANGED")
