from datetime import UTC, date, datetime

from app.application.verified_snapshot_builder import VerifiedSnapshotBuilder
from app.domain.agent_run.claim_verifier import ClaimVerificationResult
from app.domain.agent_run.claims import AnalysisClaim
from app.domain.agent_run.evidence import EvidenceBundle, EvidenceBundleItem


def _bundle() -> EvidenceBundle:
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
    return EvidenceBundle(plan_id="plan-1", items=[item], requirement_coverage={"sales": "covered"})


def _claim(claim_id: str = "claim-1") -> AnalysisClaim:
    return AnalysisClaim(
        claim_id=claim_id,
        claim_type="numeric_fact",
        text="销售额为100",
        metric_id="sales",
        numeric_value=100,
        evidence_ids=["evidence-1"],
        entity_refs=["customer-1"],
        period_start=date(2020, 1, 1),
        period_end=date(2020, 12, 31),
        data_as_of=datetime(2020, 12, 31, tzinfo=UTC),
    )


def test_verified_snapshot_is_immutable_and_excludes_rejected_claims() -> None:
    verification = ClaimVerificationResult(
        verified_claims=[_claim()],
        rejected_claims=[_claim("rejected")],
        limitations=["缺少项目资料"],
    )

    snapshot = VerifiedSnapshotBuilder().build(_bundle(), verification)

    assert [claim.claim_id for claim in snapshot.verified_claims] == ["claim-1"]
    assert snapshot.evidence_item_ids == ["evidence-1"]
    assert snapshot.limitations == ["缺少项目资料"]
    assert snapshot.content_hash
