from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.domain.agent_run.analysis import (
    AnalysisBudget,
    AnalysisDirective,
    AnalysisInputV1,
    SufficiencyDecisionRef,
)
from app.domain.agent_run.claims import (
    ClaimScopeV2,
    ComparisonCellV2,
    ComparisonMatrixV2,
    EvidenceReferenceV2,
    VerifiedAnalysisSnapshotV2,
    VerifiedClaimV2,
)
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_result import (
    AggregateMetric,
    AggregateMetricsPayload,
    ArtifactRef,
)
from app.domain.agent_run.sufficiency import (
    EvidenceSufficiencyDecision,
    EvidenceSufficiencyJudge,
    SufficiencyEvaluationContext,
)
from app.tests._evidence_bundle_fixtures import admit, assembler
from app.tests._evidence_ingress_fixtures import NOW, result


def _bundle(*, include_missing: bool = False):
    envelope = result(
        payload=AggregateMetricsPayload(
            metrics=(AggregateMetric(metric_id="strength", value=3500, unit="MPa"),),
            row_count=1,
        ),
        tool_call_id="call-performance",
        node_id="descriptive-analytics",
        capability_id="descriptive_analytics",
        source_kind="analytics_snapshot",
        source_id="carbon-performance-snapshot",
        requirement_id="performance-required",
        evidence_kind="metric_observation",
        subject_refs=("GQ3522", "GM3035"),
    )
    requirements = [
        EvidenceRequirementSpec(
            requirement_id="performance-required",
            evidence_kind="metric_observation",
            subject_refs=("GQ3522", "GM3035"),
            minimum_distinct_items=1,
        )
    ]
    if include_missing:
        requirements.append(
            EvidenceRequirementSpec(
                requirement_id="route-required",
                evidence_kind="document_support",
                minimum_distinct_items=1,
            )
        )
    service = assembler()
    return service.assemble_bundle(
        admit(envelope),
        tuple(requirements),
        built_at=NOW,
    )


def _decision(bundle, *, remaining_calls: int = 1) -> EvidenceSufficiencyDecision:
    return EvidenceSufficiencyJudge().judge(
        bundle,
        SufficiencyEvaluationContext(
            expected_bundle_ref=_bundle_ref(bundle),
            request_ref=bundle.request_ref,
            plan_ref=bundle.plan_ref,
            scope_grant_ref=bundle.scope_grant_ref,
            runtime_ref=bundle.runtime_ref,
            assessed_at=NOW + timedelta(seconds=1),
            delta_attempts_used=0,
            remaining_calls=remaining_calls,
            remaining_elapsed_ms=500 if remaining_calls else 0,
        ),
    )


def _directive() -> AnalysisDirective:
    return AnalysisDirective(
        directive_id="analysis-directive-1",
        analysis_kind="comparison",
        resolved_query="对比GQ3522和GM3035两个型号的性能指标",
        subject_refs=("GQ3522", "GM3035"),
        dimension_ids=("strength",),
        requested_output_shapes=("answer", "table"),
    )


def _budget() -> AnalysisBudget:
    return AnalysisBudget(
        max_claims=32,
        max_comparison_cells=64,
        max_output_tokens=8192,
        max_duration_ms=15_000,
    )


def _input_values(bundle, decision, **updates):
    values = {
        "analysis_input_id": "analysis-input-1",
        "request_ref": bundle.request_ref,
        "plan_ref": bundle.plan_ref,
        "scope_grant_ref": bundle.scope_grant_ref,
        "runtime_ref": bundle.runtime_ref,
        "evidence_bundle_ref": _bundle_ref(bundle),
        "evidence_bundle_hash": bundle.bundle_hash,
        "sufficiency_decision_ref": SufficiencyDecisionRef(
            decision_id=decision.decision_id,
            decision_hash=decision.decision_hash,
        ),
        "sufficiency_decision": decision,
        "directive": _directive(),
        "evidence": bundle,
        "handoff_mode": ("limited" if decision.outcome == "stop_with_limitations" else "full"),
        "limitations": (
            ("部分分析要求缺少合格证据。",) if decision.outcome == "stop_with_limitations" else ()
        ),
        "budget": _budget(),
        "handoff_at": NOW + timedelta(seconds=2),
    }
    values.update(updates)
    return values


def _bundle_ref(bundle) -> ArtifactRef:
    return ArtifactRef(
        artifact_id=bundle.bundle_id,
        revision=bundle.revision,
        artifact_hash=bundle.bundle_hash,
    )


def test_analysis_input_accepts_only_closed_sufficient_evidence() -> None:
    bundle = _bundle()
    analysis_input = AnalysisInputV1(**_input_values(bundle, _decision(bundle)))

    assert analysis_input.handoff_mode == "full"
    assert analysis_input.evidence.bundle_hash == bundle.bundle_hash
    assert analysis_input.analysis_input_hash == analysis_input.analysis_input_hash

    with pytest.raises(ValidationError):
        analysis_input.handoff_mode = "limited"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        AnalysisInputV1(
            **_input_values(bundle, _decision(bundle)),
            unexpected_tool_result={"sql": "SELECT 1"},
        )


def test_limited_analysis_requires_explicit_limitations() -> None:
    bundle = _bundle(include_missing=True)
    decision = _decision(bundle, remaining_calls=0)

    assert decision.outcome == "stop_with_limitations"
    accepted = AnalysisInputV1(**_input_values(bundle, decision))
    assert accepted.handoff_mode == "limited"

    with pytest.raises(ValidationError, match="limited Analysis handoff requires limitations"):
        AnalysisInputV1(**_input_values(bundle, decision, limitations=()))


def test_refused_or_delta_decision_cannot_enter_analysis() -> None:
    bundle = _bundle(include_missing=True)
    delta = _decision(bundle)
    refused = EvidenceSufficiencyJudge().judge(
        bundle,
        SufficiencyEvaluationContext(
            expected_bundle_ref=_bundle_ref(bundle),
            request_ref=bundle.request_ref.model_copy(update={"actor_id": "other-user"}),
            plan_ref=bundle.plan_ref,
            scope_grant_ref=bundle.scope_grant_ref,
            runtime_ref=bundle.runtime_ref,
            assessed_at=NOW + timedelta(seconds=1),
            delta_attempts_used=0,
            remaining_calls=1,
            remaining_elapsed_ms=500,
        ),
    )

    assert delta.outcome == "delta_required"
    assert refused.outcome == "refused"
    with pytest.raises(ValidationError, match="cannot enter Analysis"):
        AnalysisInputV1(**_input_values(bundle, delta))
    with pytest.raises(ValidationError, match="cannot enter Analysis"):
        AnalysisInputV1(**_input_values(bundle, refused))


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("evidence_bundle_hash", "f" * 64, "Evidence Bundle ref or hash mismatch"),
        (
            "request_ref",
            None,
            "Analysis request ref must match Evidence Bundle",
        ),
        ("plan_ref", None, "Analysis plan ref must match Evidence Bundle"),
        (
            "scope_grant_ref",
            None,
            "Analysis ScopeGrant ref must match Evidence Bundle",
        ),
        ("runtime_ref", None, "Analysis runtime ref must match Evidence Bundle"),
    ],
)
def test_analysis_input_rejects_cross_boundary_reference_mismatch(
    field: str,
    value,
    message: str,
) -> None:
    bundle = _bundle()
    decision = _decision(bundle)
    replacements = {
        "request_ref": bundle.request_ref.model_copy(update={"actor_id": "other-user"}),
        "plan_ref": bundle.plan_ref.model_copy(update={"execution_plan_revision": 2}),
        "scope_grant_ref": bundle.scope_grant_ref.model_copy(update={"grant_id": "other-grant"}),
        "runtime_ref": bundle.runtime_ref.model_copy(update={"release_id": "other-release"}),
    }
    actual = replacements.get(field, value)

    with pytest.raises(ValidationError, match=message):
        AnalysisInputV1(**_input_values(bundle, decision, **{field: actual}))


def test_analysis_input_requires_an_unexpired_scope_grant() -> None:
    bundle = _bundle()
    decision = _decision(bundle)

    with pytest.raises(ValidationError, match="unexpired ScopeGrant"):
        AnalysisInputV1(
            **_input_values(
                bundle,
                decision,
                handoff_at=bundle.scope_grant_ref.expires_at,
            )
        )


def test_comparison_subjects_must_be_declared_by_evidence_requirements() -> None:
    bundle = _bundle()
    decision = _decision(bundle)
    expanded = _directive().model_copy(update={"subject_refs": ("GQ3522", "GM3035", "QM4040")})

    with pytest.raises(ValidationError, match="declared by Evidence requirements"):
        AnalysisInputV1(
            **_input_values(
                bundle,
                decision,
                directive=expanded,
            )
        )


def _snapshot(bundle) -> VerifiedAnalysisSnapshotV2:
    evidence = bundle.items[0]
    evidence_ref = EvidenceReferenceV2(
        evidence_id=evidence.evidence_id,
        evidence_hash=evidence.evidence_hash,
        requirement_id=evidence.candidate.requirement_binding.requirement_id,
    )
    matrix = ComparisonMatrixV2(
        matrix_id="matrix-1",
        subject_refs=("GQ3522", "GM3035"),
        dimension_ids=("strength",),
        cells=(
            ComparisonCellV2(
                subject_ref="GQ3522",
                dimension_id="strength",
                value=3500,
                unit="MPa",
                status="supported",
                evidence_ids=(evidence.evidence_id,),
            ),
            ComparisonCellV2(
                subject_ref="GM3035",
                dimension_id="strength",
                value=3000,
                unit="MPa",
                status="supported",
                evidence_ids=(evidence.evidence_id,),
            ),
        ),
    )
    return VerifiedAnalysisSnapshotV2.create(
        verified_snapshot_id="verified-analysis-1",
        request_ref=bundle.request_ref,
        plan_ref=bundle.plan_ref,
        evidence_bundle_ref=_bundle_ref(bundle),
        sufficiency_decision_ref=SufficiencyDecisionRef(
            decision_id="sufficiency-1",
            decision_hash="e" * 64,
        ),
        directive_id="analysis-directive-1",
        verified_claims=(
            VerifiedClaimV2(
                claim_id="claim-1",
                statement_kind="comparison",
                text="GQ3522与GM3035的拉伸强度指标不同。",
                scope=ClaimScopeV2(subject_refs=("GQ3522", "GM3035")),
                evidence_refs=(evidence_ref,),
                comparison_matrix_ref="matrix-1",
            ),
        ),
        comparison_matrices=(matrix,),
        evidence_refs=(evidence_ref,),
        data_as_of=NOW,
    )


def test_comparison_matrix_requires_every_subject_dimension_cell() -> None:
    with pytest.raises(ValidationError, match="complete subject/dimension grid"):
        ComparisonMatrixV2(
            matrix_id="matrix-incomplete",
            subject_refs=("GQ3522", "GM3035"),
            dimension_ids=("strength",),
            cells=(
                ComparisonCellV2(
                    subject_ref="GQ3522",
                    dimension_id="strength",
                    value=3500,
                    status="supported",
                    evidence_ids=("evidence-1",),
                ),
            ),
        )


def test_snapshot_references_only_declared_evidence_and_hashes_deterministically() -> None:
    bundle = _bundle()
    snapshot = _snapshot(bundle)

    assert snapshot.snapshot_hash == snapshot.snapshot_hash

    missing = snapshot.verified_claims[0].model_copy(
        update={
            "evidence_refs": (
                EvidenceReferenceV2(
                    evidence_id="missing",
                    evidence_hash="a" * 64,
                    requirement_id="performance-required",
                ),
            )
        }
    )
    with pytest.raises(ValidationError, match="undeclared Evidence"):
        VerifiedAnalysisSnapshotV2.create(
            **{
                **snapshot.model_dump(exclude={"schema_version", "content_hash"}),
                "verified_claims": (missing,),
            }
        )

    with pytest.raises(ValidationError, match="content hash mismatch"):
        VerifiedAnalysisSnapshotV2(
            **{
                **snapshot.model_dump(),
                "content_hash": "0" * 64,
            }
        )


def test_snapshot_rejects_cyclic_interpretation_premises() -> None:
    bundle = _bundle()
    evidence = bundle.items[0]
    evidence_ref = EvidenceReferenceV2(
        evidence_id=evidence.evidence_id,
        evidence_hash=evidence.evidence_hash,
        requirement_id=evidence.candidate.requirement_binding.requirement_id,
    )
    first = VerifiedClaimV2(
        claim_id="inference-1",
        statement_kind="inference",
        text="Inference one",
        scope=ClaimScopeV2(subject_refs=("GQ3522",)),
        evidence_refs=(evidence_ref,),
        premise_claim_ids=("inference-2",),
    )
    second = VerifiedClaimV2(
        claim_id="inference-2",
        statement_kind="inference",
        text="Inference two",
        scope=ClaimScopeV2(subject_refs=("GM3035",)),
        evidence_refs=(evidence_ref,),
        premise_claim_ids=("inference-1",),
    )

    with pytest.raises(ValidationError, match="premise graph must be acyclic"):
        VerifiedAnalysisSnapshotV2.create(
            verified_snapshot_id="verified-analysis-cycle",
            request_ref=bundle.request_ref,
            plan_ref=bundle.plan_ref,
            evidence_bundle_ref=_bundle_ref(bundle),
            sufficiency_decision_ref=SufficiencyDecisionRef(
                decision_id="sufficiency-1",
                decision_hash="e" * 64,
            ),
            directive_id="analysis-directive-1",
            verified_claims=(first, second),
            evidence_refs=(evidence_ref,),
            data_as_of=NOW,
        )


def test_snapshot_requires_limitation_when_data_as_of_is_unknown() -> None:
    snapshot = _snapshot(_bundle())
    values = snapshot.model_dump(
        exclude={"schema_version", "content_hash", "data_as_of", "limitations"}
    )

    with pytest.raises(ValidationError, match="requires an explicit limitation"):
        VerifiedAnalysisSnapshotV2.create(
            **values,
            data_as_of=None,
            limitations=(),
        )

    accepted = VerifiedAnalysisSnapshotV2.create(
        **values,
        data_as_of=None,
        limitations=("ANALYSIS_DATA_AS_OF_UNKNOWN",),
    )
    assert accepted.data_as_of is None
