"""Material statements retain the metric, comparison sign and its own citation."""

from typing import Literal

from app.application.evidence.material_evidence import MaterialEvidence
from app.domain.agent_run.material_lookup import Metric
from app.domain.query_routing.query_envelope import ContractModel
from app.schemas.events import CitationItem


class MaterialFact(ContractModel):
    grade: str
    base: str
    citation: CitationItem
    measurements: tuple[Metric | None, ...]


class MaterialAnalysis(ContractModel):
    schema_version: Literal["material-analysis.v1"] = "material-analysis.v1"
    outcome: Literal["ok", "empty", "ambiguous", "incomplete"]
    fields: tuple[str, ...]
    facts: tuple[MaterialFact, ...]


def analyze_materials(
    evidence: MaterialEvidence, outcome: str, candidates: set[str] | None = None
) -> MaterialAnalysis:
    result = evidence.result
    fields = tuple(
        k
        for k in result.selection.fields
        if len(result.selection.fields) == 1
        or any(m.key == k for row in result.receipt.items for m in row.metrics)
    )
    facts = []
    for row, citation in zip(result.receipt.items, evidence.citations, strict=True):
        if candidates is not None and row.record_id not in candidates:
            continue
        values = {m.key: m for m in row.metrics}
        facts.append(
            MaterialFact(
                grade=row.grade,
                base=row.base,
                citation=citation,
                measurements=tuple(values.get(k) for k in fields),
            )
        )
    return MaterialAnalysis(outcome=outcome, fields=fields, facts=tuple(facts))
