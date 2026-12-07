from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.analysis.governed_sales_analysis import with_period_sum_calculation
from app.application.analysis.structural_analysis_strategy import StructuralAnalysisStrategy
from app.application.analysis.verified_snapshot_builder_v2 import VerifiedSnapshotBuilderV2
from app.domain.agent_run.claims import (
    ClaimScopeV2,
    EvidenceReferenceV2,
    VerifiedAnalysisSnapshotV2,
    VerifiedClaimV2,
)
from app.domain.agent_run.claims_v3 import (
    ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION,
    EVIDENCE_SUFFICIENCY_DECISION_V2_SCHEMA_VERSION,
    GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
    VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION,
    CalculationLineageV3,
    VerifiedAnalysisSnapshotV3,
)
from app.domain.agent_run.analysis_input_v2 import AnalysisInputV2
from app.domain.agent_run.execution_result import PlanRef, RequestRef
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.test_analysis_input_contract_v2 import _values as _analysis_input_values
from app.tests.test_governed_analytics_execution_v2 import _standard_report_compilation
from app.tests.test_governed_sales_evidence_pipeline import _standard_result

NOW = datetime(2026, 8, 21, 9, 0, tzinfo=timezone.utc)


def test_report_period_sum_accepts_only_complete_primary_or_previous_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    compilation, *_ = _standard_report_compilation(monkeypatch, "week")
    analysis_input = _standard_result(compilation).metric_results[0].analysis_input
    candidates = StructuralAnalysisStrategy().propose_v2(analysis_input)
    verification = ClaimVerifierV2().verify_v2(analysis_input, candidates)
    base = (
        VerifiedSnapshotBuilderV2()
        .build_v3(
            analysis_input,
            candidates,
            verification,
        )
        .snapshot
    )
    assert base is not None

    valid = with_period_sum_calculation(
        base,
        metric_id="sales_order_count",
        window_role="primary",
    )
    assert len(valid.calculations[0].input_evidence_ids) == 7
    with pytest.raises(ValueError, match="only primary or previous_period"):
        with_period_sum_calculation(
            base,
            metric_id="sales_order_count",
            window_role="trend",  # type: ignore[arg-type]
        )

    calculation = valid.calculations[0]
    incomplete = calculation.model_copy(
        update={
            "input_evidence_ids": calculation.input_evidence_ids[:-1],
            "input_observation_refs": calculation.input_observation_refs[:-1],
            "input_observation_hashes": calculation.input_observation_hashes[:-1],
        }
    )
    payload = valid.model_dump(
        mode="python",
        round_trip=True,
        exclude={"schema_version", "content_hash", "verified_snapshot_id", "calculations"},
    )
    with pytest.raises(ValueError, match="every report point"):
        VerifiedAnalysisSnapshotV3.create(
            **payload,
            verified_snapshot_id="snapshot:incomplete-report-role",
            calculations=(incomplete,),
        )


def _request_ref() -> RequestRef:
    return RequestRef(
        request_id="request-sales-analysis",
        trace_id="request-sales-analysis",
        agent_run_id="agent-run-sales-analysis",
        actor_id="owner-1",
        workspace="business",
        query_envelope_hash="1" * 64,
        context_packet_id="context-sales-analysis",
        context_packet_revision=1,
    )


def _plan_ref() -> PlanRef:
    return PlanRef(
        route_plan_id="route-plan-sales-analysis",
        route_plan_revision=2,
        route_plan_hash="2" * 64,
        execution_plan_id="execution-plan-sales-analysis",
        execution_plan_revision=3,
        execution_plan_hash="3" * 64,
    )


def _artifact_ref(
    artifact_id: str,
    artifact_schema_version: str,
    artifact_hash: str,
) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=artifact_schema_version,
        revision=1,
        artifact_hash=artifact_hash,
    )


def _evidence_ref(evidence_id: str = "evidence-sales-total") -> EvidenceReferenceV2:
    analysis_input = AnalysisInputV2.create(**_analysis_input_values())
    for item in analysis_input.evidence.items:
        if item.evidence_id == evidence_id:
            return EvidenceReferenceV2(
                evidence_id=item.evidence_id,
                evidence_hash=item.evidence_hash,
                requirement_id=item.candidate.requirement_id,
            )
    return EvidenceReferenceV2(
        evidence_id=evidence_id,
        evidence_hash="7" * 64,
        requirement_id="requirement-sales-total",
    )


def _fact_claim(evidence: EvidenceReferenceV2) -> VerifiedClaimV2:
    return VerifiedClaimV2(
        claim_id="claim-sales-total",
        statement_kind="fact",
        text="有效销售订单金额存在经验证汇总值。",
        scope=ClaimScopeV2(data_as_of=NOW),
        evidence_refs=(evidence,),
    )


def _snapshot_values(**updates: object) -> dict[str, object]:
    analysis_input = AnalysisInputV2.create(**_analysis_input_values())
    candidates = StructuralAnalysisStrategy(monotonic_clock_ns=lambda: 0).propose_v2(analysis_input)
    verification = ClaimVerifierV2().verify_v2(analysis_input, candidates)
    values: dict[str, object] = {
        "verified_snapshot_id": "verified-analysis-sales-v3",
        "revision": 4,
        "request_ref": analysis_input.request_ref,
        "plan_ref": analysis_input.plan_ref,
        "scope_grant_ref": analysis_input.scope_grant_ref,
        "runtime_lineage_ref": analysis_input.runtime_lineage_ref,
        "analysis_input_ref": analysis_input.to_ref(),
        "analysis_input": analysis_input,
        "candidate_set": candidates,
        "verification_result_ref": verification.to_ref(),
        "evidence_bundle_ref": analysis_input.evidence_bundle_ref,
        "sufficiency_decision_ref": analysis_input.sufficiency_decision_ref,
        "analysis_directive_ref": analysis_input.directive_ref,
        "verified_claims": verification.verified_claims,
        "rejected_claims": verification.rejected_claims,
        "evidence_refs": verification.evidence_refs,
        "limitations": verification.limitations,
        "data_as_of": verification.data_as_of,
    }
    values.update(updates)
    return values


def test_v3_hash_revision_and_versioned_artifact_ref_are_closed() -> None:
    snapshot = VerifiedAnalysisSnapshotV3.create(**_snapshot_values())
    same = VerifiedAnalysisSnapshotV3.create(**_snapshot_values())

    assert snapshot.schema_version == VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION
    assert snapshot.revision == 4
    assert snapshot.content_hash == same.content_hash
    assert snapshot.snapshot_hash == canonical_sha256(snapshot)
    assert snapshot.to_ref() == VersionedArtifactRefV1(
        artifact_id=snapshot.verified_snapshot_id,
        artifact_schema_version=VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION,
        revision=snapshot.revision,
        artifact_hash=snapshot.content_hash,
    )


def test_v3_create_from_analysis_input_derives_scope_runtime_and_evidence_identity() -> None:
    analysis_input = AnalysisInputV2.create(**_analysis_input_values())
    candidates = StructuralAnalysisStrategy().propose_v2(analysis_input)
    verification = ClaimVerifierV2().verify_v2(analysis_input, candidates)
    snapshot = VerifiedAnalysisSnapshotV3.create_from_analysis_input(
        analysis_input=analysis_input,
        candidates=candidates,
        verification_result_ref=verification.to_ref(),
        verified_snapshot_id="verified-analysis-from-input",
        revision=2,
    )

    assert snapshot.analysis_input_ref == analysis_input.to_ref()
    assert snapshot.scope_grant_ref == analysis_input.scope_grant_ref
    assert snapshot.runtime_lineage_ref == analysis_input.runtime_lineage_ref
    assert snapshot.evidence_refs == verification.evidence_refs


def test_v3_rejects_bundle_hash_tamper_and_disabled_fulfillment_formula() -> None:
    evidence = _evidence_ref()
    forged = evidence.model_copy(update={"evidence_hash": "0" * 64})
    with pytest.raises(ValidationError, match="deterministic verification"):
        VerifiedAnalysisSnapshotV3.create(**_snapshot_values(evidence_refs=(forged,)))

    disabled_calculation = CalculationLineageV3(
        calculation_id="calculation-fulfillment-disabled",
        formula_id="fulfillment_ratio",
        input_evidence_ids=(evidence.evidence_id,),
        result_decimal=Decimal("1"),
    )
    with pytest.raises(ValidationError, match="fact-only"):
        VerifiedAnalysisSnapshotV3.create(**_snapshot_values(calculations=(disabled_calculation,)))


@pytest.mark.parametrize(
    ("field", "expected_schema", "message"),
    [
        (
            "evidence_bundle_ref",
            GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
            "Evidence Bundle ref schema version",
        ),
        (
            "sufficiency_decision_ref",
            EVIDENCE_SUFFICIENCY_DECISION_V2_SCHEMA_VERSION,
            "Evidence Sufficiency Decision ref schema version",
        ),
        (
            "analysis_directive_ref",
            ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION,
            "Analysis Directive ref schema version",
        ),
    ],
)
def test_v3_rejects_wrong_upstream_artifact_schema(
    field: str,
    expected_schema: str,
    message: str,
) -> None:
    wrong = _artifact_ref("wrong-artifact", f"{expected_schema}-wrong", "8" * 64)

    with pytest.raises(ValidationError, match=message):
        VerifiedAnalysisSnapshotV3.create(**_snapshot_values(**{field: wrong}))


def test_v3_rejects_undeclared_evidence_without_forking_v2_claim_rules() -> None:
    missing = _evidence_ref("evidence-missing")
    claim = _fact_claim(missing)

    with pytest.raises(ValidationError, match="deterministic verification"):
        VerifiedAnalysisSnapshotV3.create(**_snapshot_values(verified_claims=(claim,)))


def test_v3_rejects_undeclared_calculation_lineage() -> None:
    evidence = _evidence_ref()
    calculation_claim = VerifiedClaimV2(
        claim_id="claim-calculated-sales",
        statement_kind="calculation",
        text="明细销售金额为计算值。",
        scope=ClaimScopeV2(data_as_of=NOW),
        evidence_refs=(evidence,),
        calculation_ref="calculation-missing",
    )

    with pytest.raises(ValidationError, match="deterministic verification"):
        VerifiedAnalysisSnapshotV3.create(**_snapshot_values(verified_claims=(calculation_claim,)))


def test_v3_fact_only_slice_rejects_calculation_lineage() -> None:
    evidence = _evidence_ref()
    calculation = CalculationLineageV3(
        calculation_id="calculation-line-sales",
        formula_id="sales_order_count",
        input_evidence_ids=(evidence.evidence_id,),
        result_decimal=Decimal("100.000"),
        unit="UNCONFIRMED",
    )
    with pytest.raises(ValidationError, match="fact-only"):
        VerifiedAnalysisSnapshotV3.create(**_snapshot_values(calculations=(calculation,)))


def test_v3_calculation_value_object_preserves_decimal_and_rejects_float() -> None:
    evidence = _evidence_ref()
    calculation = CalculationLineageV3(
        calculation_id="calculation-exact",
        formula_id="sales_order_count",
        input_evidence_ids=(evidence.evidence_id,),
        result_decimal=Decimal("100.123456789012345678900"),
        unit="UNCONFIRMED",
    )
    restored = CalculationLineageV3.model_validate(calculation.model_dump(mode="json"))

    assert restored.result_decimal == Decimal("100.123456789012345678900")
    assert isinstance(restored.result_decimal, Decimal)

    with pytest.raises(ValidationError, match="Decimal, not float"):
        CalculationLineageV3(
            calculation_id="calculation-float",
            formula_id="sales_order_count",
            input_evidence_ids=(evidence.evidence_id,),
            result_decimal=100.1,
        )


def test_v3_rejects_undeclared_premise_claim() -> None:
    evidence = _evidence_ref()
    inference = VerifiedClaimV2(
        claim_id="claim-inference",
        statement_kind="inference",
        text="销售表现可能受季节因素影响。",
        scope=ClaimScopeV2(data_as_of=NOW),
        evidence_refs=(evidence,),
        premise_claim_ids=("claim-missing",),
    )

    with pytest.raises(ValidationError, match="deterministic verification"):
        VerifiedAnalysisSnapshotV3.create(**_snapshot_values(verified_claims=(inference,)))


def test_v3_content_hash_detects_tampering() -> None:
    snapshot = VerifiedAnalysisSnapshotV3.create(**_snapshot_values())
    payload = snapshot.model_dump(mode="json")
    payload["content_hash"] = "0" * 64

    with pytest.raises(ValidationError, match="v3 content hash mismatch"):
        VerifiedAnalysisSnapshotV3.model_validate(payload)


def test_v2_parser_rejects_v3_snapshot() -> None:
    snapshot = VerifiedAnalysisSnapshotV3.create(**_snapshot_values())

    with pytest.raises(ValidationError):
        VerifiedAnalysisSnapshotV2.model_validate(snapshot.model_dump(mode="json"))
