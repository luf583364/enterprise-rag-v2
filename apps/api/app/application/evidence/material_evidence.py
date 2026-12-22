"""Admit only complete receipts, version-bound facts and authorized source references."""

import re
from decimal import Decimal

from app.domain.agent_run.material_lookup import (
    METRICS,
    PROPERTIES,
    MaterialFailure,
    MaterialRange,
    MaterialRecord,
    MaterialResult,
    Metric,
)
from app.domain.query_routing.query_envelope import ContractModel
from app.schemas.events import CitationItem


class MaterialEvidence(ContractModel):
    result: MaterialResult
    citations: tuple[CitationItem, ...]


def _require(ok):
    if not ok:
        raise MaterialFailure("INVALID", "evidence")


def _interval(m: Metric | None, r: MaterialRange) -> bool:
    if not m or m.op != "=" or m.method != METRICS[r.key][2] or m.unit != r.unit:
        return False
    if r.key.startswith("impact"):
        if m.condition not in ("缺口（中文页注明）", "缺口（英文页注明）"):
            return False
    elif m.condition:
        return False
    n = Decimal(m.value)
    return (r.min is None or (n > Decimal(r.min) if r.open_min else n >= Decimal(r.min))) and (
        r.max is None or (n < Decimal(r.max) if r.open_max else n <= Decimal(r.max))
    )


def _verify_record(row: MaterialRecord, result: MaterialResult):
    filters = result.plan.filters
    _require(row.base in result.scope.bases and row.base not in (filters.excluded_bases or ()))
    _require(not filters.bases or row.base in filters.bases)
    _require(not filters.grades or row.grade in filters.grades)
    _require(set(filters.uses or ()).issubset(row.uses))
    metrics = {m.key: m for m in row.metrics}
    _require(len(metrics) == len(row.metrics))
    for m in row.metrics:
        _require(
            m.key in result.scope.fields and m.key in result.plan.fields and m.key in PROPERTIES
        )
        _require(m.source_ref == row.source_ref and m.unit == PROPERTIES[m.key][1])
        _require(re.fullmatch(r"(GB|HG)/T [0-9]+(\.[0-9]+)?-[0-9]{4}", m.method or ""))
        _require(
            m.condition
            in (None, "缺口（中文页注明）", "缺口（英文页注明）", "0.45 MPa（英文页注明）")
        )
    _require(all(_interval(metrics.get(r.key), r) for r in filters.ranges or ()))


def admit_materials(
    result: MaterialResult, previous: MaterialEvidence | None = None
) -> MaterialEvidence:
    receipt, query = result.receipt, result.selection
    _require(
        receipt.request_id == result.request_id and receipt.scope_ref == result.scope.scope_ref
    )
    _require(
        receipt.selection == query
        and query.fields == result.plan.readable_fields(result.scope.fields)
    )
    _require((receipt.release_id, receipt.rules_version) == (query.release_id, query.rules_version))
    _require(receipt.rules_version == "pp1")
    if receipt.next_cursor is not None:
        raise MaterialFailure("NARROW", "evidence")
    ids = tuple(r.record_id for r in receipt.items)
    _require(
        receipt.total == len(ids) == len(set(ids)) and (receipt.status == "empty") == (not ids)
    )
    sources = {s.ref: s for s in receipt.sources}
    _require(len(sources) == len(receipt.sources) == len(ids))
    _require(set(sources) == {r.source_ref for r in receipt.items})
    if previous is None:
        _require(query.operation == "search" and query.filters == result.plan.filters)
        _require(ids == tuple(sorted(ids)))
    else:
        prior = previous.result
        _require(
            prior.plan == result.plan
            and prior.scope == result.scope
            and prior.trace_id == result.trace_id
        )
        _require(
            prior.receipt.release_id == receipt.release_id
            and prior.receipt.receipt_id != receipt.receipt_id
        )
        _require(query.operation == result.plan.operation and ids == query.record_ids)
        _require(all(row in prior.receipt.items for row in receipt.items))
        _require(all(src in prior.receipt.sources for src in receipt.sources))
    citations = []
    for i, row in enumerate(receipt.items, 1):
        _verify_record(row, result)
        src = sources[row.source_ref]
        citations.append(
            CitationItem(
                citation_id=f"M{i}",
                source_type="table_fact",
                file_name=src.title,
                page=src.page,
                source_span=f"{row.base} · {row.grade}",
            )
        )
    return MaterialEvidence(result=result, citations=tuple(citations))
