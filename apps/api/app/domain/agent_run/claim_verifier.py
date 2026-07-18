"""Deterministic Claim verification against a frozen Evidence Bundle."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field

from app.domain.agent_run.claims import AnalysisClaim
from app.domain.agent_run.evidence import EvidenceBundle, EvidenceBundleItem

_CAUSAL_TOKENS = ("导致", "造成", "原因", "因为", "促进", "使得")


class ClaimVerificationResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    verified_claims: list[AnalysisClaim] = Field(default_factory=list)
    rejected_claims: list[AnalysisClaim] = Field(default_factory=list)
    hypothesis_claims: list[AnalysisClaim] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class ClaimBuilder:
    """Build minimal numeric claims from fact evidence; no natural-language inference."""

    def from_evidence(self, bundle: EvidenceBundle) -> list[AnalysisClaim]:
        claims: list[AnalysisClaim] = []
        for item in bundle.items:
            for metric_id, value in _metric_values(item):
                claims.append(
                    AnalysisClaim(
                        claim_type="numeric_fact",
                        text=f"{metric_id}为{value}",
                        metric_id=metric_id,
                        numeric_value=float(value),
                        evidence_ids=[item.item_id],
                        entity_refs=item.entity_refs,
                        period_start=item.period_start,
                        period_end=item.period_end,
                        data_as_of=item.data_as_of,
                    )
                )
        return claims


class ClaimVerifier:
    def verify(
        self, claims: list[AnalysisClaim], bundle: EvidenceBundle
    ) -> ClaimVerificationResult:
        evidence = {item.item_id: item for item in bundle.items}
        verified: list[AnalysisClaim] = []
        rejected: list[AnalysisClaim] = []
        hypotheses: list[AnalysisClaim] = []
        limitations: list[str] = []
        for claim in claims:
            if any(token in claim.text for token in _CAUSAL_TOKENS):
                hypotheses.append(
                    claim.model_copy(
                        update={"status": "hypothesis", "reason_code": "CAUSAL_CLAIM_UNSUPPORTED"}
                    )
                )
                limitations.append("因果性结论缺少受控实验或额外证据，已降级为待验证假设。")
                continue
            referenced = [evidence.get(item_id) for item_id in claim.evidence_ids]
            if not claim.evidence_ids or any(item is None for item in referenced):
                rejected.append(
                    claim.model_copy(
                        update={"status": "rejected", "reason_code": "EVIDENCE_REFERENCE_MISSING"}
                    )
                )
                continue
            items = [item for item in referenced if item is not None]
            if any(not _scope_matches(claim, item) for item in items):
                rejected.append(
                    claim.model_copy(update={"status": "rejected", "reason_code": "SCOPE_MISMATCH"})
                )
                continue
            if claim.claim_type == "numeric_fact" and not _numeric_value_is_backed(claim, items):
                rejected.append(
                    claim.model_copy(
                        update={"status": "rejected", "reason_code": "NUMERIC_VALUE_NOT_BACKED"}
                    )
                )
                continue
            verified.append(claim.model_copy(update={"status": "verified", "reason_code": None}))
        return ClaimVerificationResult(
            verified_claims=verified,
            rejected_claims=rejected,
            hypothesis_claims=hypotheses,
            limitations=list(dict.fromkeys(limitations)),
        )


def _scope_matches(claim: AnalysisClaim, item: EvidenceBundleItem) -> bool:
    return (
        claim.entity_refs == item.entity_refs
        and claim.period_start == item.period_start
        and claim.period_end == item.period_end
        and claim.data_as_of == item.data_as_of
    )


def _numeric_value_is_backed(claim: AnalysisClaim, items: list[EvidenceBundleItem]) -> bool:
    if claim.metric_id is None or claim.numeric_value is None:
        return False
    expected = _decimal(claim.numeric_value)
    return any(
        metric_id == claim.metric_id and _decimal(value) == expected
        for item in items
        for metric_id, value in _metric_values(item)
    )


def _metric_values(item: EvidenceBundleItem) -> list[tuple[str, object]]:
    result = item.content.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("kpis"), list):
        return []
    return [
        (str(kpi["id"]), kpi["value"])
        for kpi in result["kpis"]
        if isinstance(kpi, dict) and "id" in kpi and "value" in kpi
    ]


def _decimal(value: object) -> Decimal | None:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
