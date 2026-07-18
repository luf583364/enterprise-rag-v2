from datetime import UTC, date, datetime

from app.domain.agent_run.claim_verifier import ClaimVerifier
from app.domain.agent_run.claims import AnalysisClaim
from app.domain.agent_run.evidence import EvidenceBundle, EvidenceBundleItem


def _evidence() -> EvidenceBundle:
    item = EvidenceBundleItem(
        item_id="evidence-1",
        requirement_id="sales",
        item_type="fact_payload",
        tool_call_id="call-1",
        node_id="analytics",
        source_versions={"analytics": "v1"},
        data_as_of=datetime(2020, 12, 31, tzinfo=UTC),
        permission_scope="analyst",
        entity_refs=["customer-1"],
        period_start=date(2020, 1, 1),
        period_end=date(2020, 12, 31),
        content={"result": {"kpis": [{"id": "sales", "value": 100}]}},
        content_hash="hash-1",
    )
    return EvidenceBundle(
        plan_id="plan-1",
        items=[item],
        requirement_coverage={"sales": "covered"},
        tool_call_ids=["call-1"],
    )


def _claim(*, value: float = 100, text: str = "销售额为100", evidence_ids=None, period_end=None):
    return AnalysisClaim(
        claim_id="claim-1",
        claim_type="numeric_fact",
        text=text,
        metric_id="sales",
        numeric_value=value,
        evidence_ids=evidence_ids or ["evidence-1"],
        entity_refs=["customer-1"],
        period_start=date(2020, 1, 1),
        period_end=period_end or date(2020, 12, 31),
        data_as_of=datetime(2020, 12, 31, tzinfo=UTC),
    )


def test_verifier_accepts_only_exactly_backed_numeric_claims() -> None:
    result = ClaimVerifier().verify([_claim()], _evidence())

    assert [claim.claim_id for claim in result.verified_claims] == ["claim-1"]
    assert result.rejected_claims == []


def test_verifier_rejects_unbacked_numbers_and_downgrades_causal_language() -> None:
    unbacked = ClaimVerifier().verify([_claim(value=101)], _evidence())
    causal = ClaimVerifier().verify([_claim(text="销售额增长是促销导致的")], _evidence())

    assert unbacked.verified_claims == []
    assert unbacked.rejected_claims[0].reason_code == "NUMERIC_VALUE_NOT_BACKED"
    assert causal.verified_claims == []
    assert causal.hypothesis_claims[0].reason_code == "CAUSAL_CLAIM_UNSUPPORTED"


def test_verifier_rejects_claim_with_mismatched_period_or_evidence_reference() -> None:
    mismatch = ClaimVerifier().verify([_claim(period_end=date(2019, 12, 31))], _evidence())
    missing_ref = ClaimVerifier().verify([_claim(evidence_ids=["missing"])], _evidence())

    assert mismatch.rejected_claims[0].reason_code == "SCOPE_MISMATCH"
    assert missing_ref.rejected_claims[0].reason_code == "EVIDENCE_REFERENCE_MISSING"
