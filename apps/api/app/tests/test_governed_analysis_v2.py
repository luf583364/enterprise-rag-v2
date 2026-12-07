from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.analysis.structural_analysis_strategy import StructuralAnalysisStrategy
from app.application.analysis.verified_snapshot_builder_v2 import VerifiedSnapshotBuilderV2
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_output import VerifiedDataColumnV1
from app.domain.agent_run.analysis_output_v2 import (
    VerifiedDataCellV2,
    VerifiedDataRowV2,
    VerifiedDataViewV2,
)
from app.domain.agent_run.analysis_candidates import (
    AnalysisCandidateSetV2,
    AnalysisStrategyRefV1,
)
from app.domain.agent_run.analysis_input_v2 import AnalysisInputV2
from app.domain.agent_run.claims_v3 import VerifiedAnalysisSnapshotV3
from app.domain.agent_run.execution_result import Freshness
from app.tests.test_governed_monthly_sales_execution import _compiled, _row
from app.tests.test_governed_sales_evidence_pipeline import (
    _batch,
    _payload,
    _provenance,
    _run,
)
from app.tests.test_analysis_output_contract_v2 import _output


def _shift_month(value: date, offset: int) -> date:
    month_index = value.year * 12 + value.month - 1 + offset
    return date(month_index // 12, month_index % 12 + 1, 1)


def _analysis_input(*, months: int = 1, budget: AnalysisBudget | None = None) -> AnalysisInputV2:
    period_start = date(2022, 6, 1) if months <= 2 else date(2012, 7, 1)
    period_end = _shift_month(period_start, months)
    compiled = _compiled(
        period_start=period_start,
        period_end_exclusive=period_end,
    )
    provenance = _provenance(compiled)
    rows = tuple(
        _row(
            period_month=_shift_month(period_start, offset),
            sales_actual_payable_total=Decimal("100.1234567890123456789"),
        )
        for offset in range(months)
    )
    payload = _payload(compiled, provenance, rows=rows)
    compiled, plan, batch = _batch(compiled=compiled, payload=payload)
    result = _run(compiled, plan, batch)
    analysis_input = result.analysis_input
    if budget is None:
        return analysis_input
    values = analysis_input.model_dump(
        mode="python",
        round_trip=True,
        exclude={"schema_version", "content_hash", "budget"},
    )
    return AnalysisInputV2.create(**values, budget=budget)


def test_v2_fact_chain_preserves_six_decimal_observations_and_builds_v3() -> None:
    analysis_input = _analysis_input()
    candidates = StructuralAnalysisStrategy().propose_v2(analysis_input)

    assert candidates.outcome == "ready_with_limitations"
    assert len(candidates.facts) == 6
    assert {item.metric_id for item in candidates.facts} == {
        item.metric_id for item in analysis_input.directive.metric_refs
    }
    assert all(item.value_decimal.__class__ is Decimal for item in candidates.facts)
    assert all(
        "unit_semantics[unconfirmed]" in item.text
        for item in candidates.facts
        if item.unit_semantics_status == "unconfirmed"
    )

    verification = ClaimVerifierV2().verify_v2(analysis_input, candidates)
    built = VerifiedSnapshotBuilderV2().build_v3(
        analysis_input,
        candidates,
        verification,
    )

    assert verification.outcome == "verified_with_limitations"
    assert len(verification.verified_claims) == 6
    assert built.outcome == "built"
    assert built.snapshot is not None
    assert built.snapshot.data_as_of == analysis_input.evidence_data_as_of()
    assert set(analysis_input.limitations) <= set(built.snapshot.limitations)
    assert not built.snapshot.calculations
    assert not built.snapshot.comparison_matrices
    assert {item.statement_kind for item in built.snapshot.verified_claims} == {"fact"}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("value_decimal", Decimal("999")),
        ("observation_member_hash", "0" * 64),
        ("metric_definition_version", "v999"),
        ("timezone", "UTC"),
    ],
)
def test_v2_verifier_refuses_tampered_fact_closure(field: str, value: object) -> None:
    analysis_input = _analysis_input()
    candidates = StructuralAnalysisStrategy().propose_v2(analysis_input)
    tampered_fact = candidates.facts[0].model_copy(update={field: value})
    tampered = AnalysisCandidateSetV2.model_validate(
        {
            **candidates.model_dump(mode="python", round_trip=True),
            "facts": (tampered_fact, *candidates.facts[1:]),
        }
    )

    verification = ClaimVerifierV2().verify_v2(analysis_input, tampered)

    assert verification.outcome == "refused"
    assert not verification.verified_claims
    assert verification.reason_codes == ("ANALYSIS_V2_FACT_VERIFICATION_FAILED",)


def test_v2_verifier_refuses_period_tamper_even_when_candidate_scope_matches() -> None:
    analysis_input = _analysis_input()
    candidates = StructuralAnalysisStrategy().propose_v2(analysis_input)
    original = candidates.facts[0]
    tampered_fact = original.model_copy(
        update={
            "period_end": date(2022, 7, 1),
            "scope": original.scope.model_copy(update={"period_end": date(2022, 7, 1)}),
        }
    )
    tampered = AnalysisCandidateSetV2.model_validate(
        {
            **candidates.model_dump(mode="python", round_trip=True),
            "facts": (tampered_fact, *candidates.facts[1:]),
        }
    )

    assert ClaimVerifierV2().verify_v2(analysis_input, tampered).outcome == "refused"


def test_v2_verifier_refuses_two_claims_for_one_observation() -> None:
    analysis_input = _analysis_input()
    candidates = StructuralAnalysisStrategy().propose_v2(analysis_input)
    duplicated = candidates.facts[0].model_copy(
        update={"claim_id": "analysis-fact-duplicated-observation"}
    )
    expanded = AnalysisCandidateSetV2.model_validate(
        {
            **candidates.model_dump(mode="python", round_trip=True),
            "facts": (*candidates.facts, duplicated),
            "budget_usage": candidates.budget_usage.model_copy(
                update={
                    "required_claims": len(candidates.facts) + 1,
                    "produced_claims": len(candidates.facts) + 1,
                    "required_output_tokens": (
                        candidates.budget_usage.required_output_tokens
                        + candidates.budget_usage.required_output_tokens // len(candidates.facts)
                    ),
                    "produced_output_tokens": (
                        candidates.budget_usage.produced_output_tokens
                        + candidates.budget_usage.produced_output_tokens // len(candidates.facts)
                    ),
                }
            ),
        }
    )

    verification = ClaimVerifierV2().verify_v2(analysis_input, expanded)

    assert verification.outcome == "refused"
    assert not verification.verified_claims


def test_v2_budget_claim_token_and_deadline_fail_without_partial_facts() -> None:
    claim_limited = _analysis_input(
        budget=AnalysisBudget(
            max_claims=5,
            max_comparison_cells=1,
            max_output_tokens=2_048,
            max_duration_ms=5_000,
        )
    )
    claim_result = StructuralAnalysisStrategy().propose_v2(claim_limited)
    assert claim_result.outcome == "budget_exceeded"
    assert not claim_result.facts
    assert claim_result.budget_usage.required_claims == 6

    token_limited = _analysis_input(
        months=2,
        budget=AnalysisBudget(
            max_claims=24,
            max_comparison_cells=1,
            max_output_tokens=256,
            max_duration_ms=5_000,
        ),
    )
    token_result = StructuralAnalysisStrategy().propose_v2(token_limited)
    assert token_result.outcome == "budget_exceeded"
    assert not token_result.facts
    assert token_result.budget_usage.required_output_tokens > 256

    ticks = iter((0, 6_000_000_000))
    deadline_result = StructuralAnalysisStrategy(monotonic_clock_ns=lambda: next(ticks)).propose_v2(
        _analysis_input()
    )
    assert deadline_result.outcome == "budget_exceeded"
    assert not deadline_result.facts


def test_v2_candidate_identity_is_stable_across_runtime_elapsed_time() -> None:
    analysis_input = _analysis_input()
    first_ticks = iter((0, 1_000_000))
    second_ticks = iter((0, 2_000_000))

    first = StructuralAnalysisStrategy(monotonic_clock_ns=lambda: next(first_ticks)).propose_v2(
        analysis_input
    )
    second = StructuralAnalysisStrategy(monotonic_clock_ns=lambda: next(second_ticks)).propose_v2(
        analysis_input
    )

    assert first.budget_usage.elapsed_ms == second.budget_usage.elapsed_ms == 0
    assert first.candidate_set_hash == second.candidate_set_hash
    assert first.to_ref() == second.to_ref()


def test_v2_fact_chain_closes_120_months_and_720_decimal_facts() -> None:
    sufficient_budget = AnalysisBudget(
        max_claims=720,
        max_comparison_cells=1,
        max_output_tokens=65_536,
        max_duration_ms=3_600_000,
    )
    analysis_input = _analysis_input(months=120, budget=sufficient_budget)
    candidates = StructuralAnalysisStrategy().propose_v2(analysis_input)
    verification = ClaimVerifierV2().verify_v2(analysis_input, candidates)
    built = VerifiedSnapshotBuilderV2().build_v3(
        analysis_input,
        candidates,
        verification,
    )

    assert len(analysis_input.evidence.items) == 720
    assert candidates.outcome == "ready_with_limitations"
    assert len(candidates.facts) == 720
    assert all(type(item.value_decimal) is Decimal for item in candidates.facts)
    assert len(verification.verified_claims) == 720
    assert built.outcome == "built"
    assert built.snapshot is not None
    assert len(built.snapshot.verified_claims) == 720
    assert not built.snapshot.calculations
    assert not built.snapshot.comparison_matrices
    assert {item.statement_kind for item in built.snapshot.verified_claims} == {"fact"}

    limited_values = analysis_input.model_dump(
        mode="python",
        round_trip=True,
        exclude={"schema_version", "content_hash", "budget"},
    )
    limited_input = AnalysisInputV2.create(
        **limited_values,
        budget=AnalysisBudget(
            max_claims=719,
            max_comparison_cells=1,
            max_output_tokens=65_536,
            max_duration_ms=3_600_000,
        ),
    )
    limited = StructuralAnalysisStrategy().propose_v2(limited_input)

    assert limited.outcome == "budget_exceeded"
    assert limited.budget_usage.required_claims == 720
    assert limited.budget_usage.produced_claims == 0
    assert not limited.facts


def test_v3_snapshot_rejects_arbitrary_data_as_of_and_dropped_limitations() -> None:
    analysis_input = _analysis_input()
    candidates = StructuralAnalysisStrategy().propose_v2(analysis_input)
    verification = ClaimVerifierV2().verify_v2(analysis_input, candidates)

    snapshot = (
        VerifiedSnapshotBuilderV2().build_v3(analysis_input, candidates, verification).snapshot
    )
    assert snapshot is not None
    with pytest.raises(ValidationError, match="deterministic verification"):
        VerifiedAnalysisSnapshotV3.create(
            **{
                **snapshot.model_dump(exclude={"schema_version", "content_hash"}),
                "data_as_of": analysis_input.evidence_data_as_of() + timedelta(days=1),
            }
        )
    with pytest.raises(ValidationError, match="deterministic verification"):
        VerifiedAnalysisSnapshotV3.create(
            **{
                **snapshot.model_dump(exclude={"schema_version", "content_hash"}),
                "limitations": (),
            }
        )


def test_v2_data_as_of_rejects_tampered_or_inconsistent_envelope_freshness() -> None:
    analysis_input = _analysis_input()
    original = analysis_input.evidence.execution_batch.results[0]
    tampered_envelope = original.model_copy(
        update={
            "freshness": Freshness(
                status="known",
                data_as_of=analysis_input.evidence_data_as_of() + timedelta(days=1),
            )
        }
    )
    tampered_batch = analysis_input.evidence.execution_batch.model_copy(
        update={"results": (tampered_envelope,)}
    )
    tampered_bundle = analysis_input.evidence.model_copy(update={"execution_batch": tampered_batch})
    tampered_input = analysis_input.model_copy(update={"evidence": tampered_bundle})

    with pytest.raises(ValidationError):
        ClaimVerifierV2().verify_v2(
            tampered_input,
            StructuralAnalysisStrategy().propose_v2(analysis_input),
        )

    second_envelope = original.model_copy(
        update={
            "tool_call_id": "call:p0-sales-evidence:second",
            "freshness": Freshness(
                status="known",
                data_as_of=analysis_input.evidence_data_as_of() + timedelta(days=1),
            ),
        }
    )
    second_candidate = analysis_input.evidence.items[1].candidate.model_copy(
        update={
            "candidate_id": "candidate:second-watermark",
            "tool_call_id": second_envelope.tool_call_id,
            "envelope_ref": second_envelope.to_ref(),
        }
    )
    second_item = analysis_input.evidence.items[1].model_copy(
        update={
            "evidence_id": "evidence:second-watermark",
            "candidate": second_candidate,
        }
    )
    inconsistent_batch = analysis_input.evidence.execution_batch.model_copy(
        update={"results": (original, second_envelope)}
    )
    inconsistent_bundle = analysis_input.evidence.model_copy(
        update={
            "execution_batch": inconsistent_batch,
            "items": (analysis_input.evidence.items[0], second_item),
        }
    )
    inconsistent_input = analysis_input.model_copy(update={"evidence": inconsistent_bundle})

    with pytest.raises(ValueError, match="must be identical"):
        inconsistent_input.evidence_data_as_of()


def test_v3_snapshot_recomputes_verification_and_rejects_forged_claim_text() -> None:
    analysis_input = _analysis_input()
    candidates = StructuralAnalysisStrategy().propose_v2(analysis_input)
    verification = ClaimVerifierV2().verify_v2(analysis_input, candidates)
    forged_claim = verification.verified_claims[0].model_copy(
        update={"text": "forged verified business claim"}
    )
    snapshot = (
        VerifiedSnapshotBuilderV2().build_v3(analysis_input, candidates, verification).snapshot
    )
    assert snapshot is not None

    forged_verification = verification.model_copy(
        update={
            "verified_claims": (
                forged_claim,
                *verification.verified_claims[1:],
            )
        }
    )
    with pytest.raises(ValueError, match="Verification ref mismatch"):
        VerifiedSnapshotBuilderV2().build_v3(
            analysis_input,
            candidates,
            forged_verification,
        )

    with pytest.raises(ValidationError, match="deterministic verification"):
        VerifiedAnalysisSnapshotV3.create(
            **{
                **snapshot.model_dump(exclude={"schema_version", "content_hash"}),
                "verified_claims": (
                    forged_claim,
                    *verification.verified_claims[1:],
                ),
            }
        )


def test_v3_builder_rejects_forged_candidate_facts_and_refs() -> None:
    analysis_input = _analysis_input()
    candidates = StructuralAnalysisStrategy().propose_v2(analysis_input)
    verification = ClaimVerifierV2().verify_v2(analysis_input, candidates)
    forged_fact = candidates.facts[0].model_copy(update={"value_decimal": Decimal("999")})
    forged_candidates = AnalysisCandidateSetV2.model_validate(
        {
            **candidates.model_dump(mode="python", round_trip=True),
            "facts": (forged_fact, *candidates.facts[1:]),
        }
    )
    snapshot = (
        VerifiedSnapshotBuilderV2().build_v3(analysis_input, candidates, verification).snapshot
    )
    assert snapshot is not None

    assert (
        VerifiedSnapshotBuilderV2()
        .build_v3(
            analysis_input,
            forged_candidates,
            ClaimVerifierV2().verify_v2(analysis_input, forged_candidates),
        )
        .outcome
        == "refused"
    )
    wrong_candidate_ref = verification.model_copy(
        update={
            "candidate_set_ref": verification.candidate_set_ref.model_copy(
                update={"artifact_hash": "0" * 64}
            )
        }
    )
    with pytest.raises(ValueError, match="Candidate Set ref mismatch"):
        VerifiedSnapshotBuilderV2().build_v3(
            analysis_input,
            candidates,
            wrong_candidate_ref,
        )
    with pytest.raises(ValidationError, match="Verification ref mismatch"):
        VerifiedAnalysisSnapshotV3.create(
            **{
                **snapshot.model_dump(exclude={"schema_version", "content_hash"}),
                "verification_result_ref": snapshot.verification_result_ref.model_copy(
                    update={"artifact_hash": "0" * 64}
                ),
            }
        )


def test_v2_verifier_rejects_wrong_strategy_and_candidate_input_ref() -> None:
    analysis_input = _analysis_input()
    candidates = StructuralAnalysisStrategy().propose_v2(analysis_input)
    wrong_strategy = candidates.model_copy(
        update={
            "strategy_ref": AnalysisStrategyRefV1(
                strategy_id="unapproved-analysis-strategy",
                strategy_version="v2",
                strategy_kind="deterministic_analytics_facts",
                implementation_revision="v1",
            )
        }
    )
    wrong_input_ref = candidates.model_copy(
        update={
            "analysis_input_ref": candidates.analysis_input_ref.model_copy(
                update={"artifact_hash": "0" * 64}
            )
        }
    )

    with pytest.raises(ValueError, match="strategy ref is not approved"):
        ClaimVerifierV2().verify_v2(analysis_input, wrong_strategy)
    with pytest.raises(ValueError, match="input ref mismatch"):
        ClaimVerifierV2().verify_v2(analysis_input, wrong_input_ref)


def test_v2_sales_month_cell_closes_same_month_six_metric_evidence() -> None:
    analysis_input = _analysis_input(months=2)
    candidates = StructuralAnalysisStrategy().propose_v2(analysis_input)
    verification = ClaimVerifierV2().verify_v2(analysis_input, candidates)
    snapshot = (
        VerifiedSnapshotBuilderV2()
        .build_v3(
            analysis_input,
            candidates,
            verification,
        )
        .snapshot
    )
    assert snapshot is not None

    period_start = analysis_input.evidence.items[0].candidate.content.observation.period_start
    month_items = tuple(
        item
        for item in analysis_input.evidence.items
        if item.candidate.content.observation.period_start == period_start
    )
    assert len(month_items) == 6
    observation = month_items[0].candidate.content.observation
    coordinate = next(
        item for item in observation.dimension_coordinates if item.dimension_id == "sales_month"
    )
    column = VerifiedDataColumnV1(
        column_id="sales_month",
        semantic_field_id="sales_month",
        label_key="dimension.sales_month",
        value_type="string",
        unit=None,
        sensitivity="internal",
    )
    cell = VerifiedDataCellV2(
        column_id="sales_month",
        value_type="string",
        value=f"{period_start:%Y-%m}",
        status="supported",
        evidence_ids=tuple(item.evidence_id for item in month_items),
        dimension_id="sales_month",
        dimension_definition_version=coordinate.dimension_definition_version,
        period_start=observation.period_start,
        period_end=observation.period_end,
    )

    def _view(month_cell: VerifiedDataCellV2) -> VerifiedDataViewV2:
        return VerifiedDataViewV2.create(
            data_view_id="sales-month-series",
            kind="time_series",
            title_key="delivery.sales_month",
            columns=(column,),
            rows=(
                VerifiedDataRowV2(
                    row_id="sales-month-row",
                    subject_ref=None,
                    cells=(month_cell,),
                ),
            ),
        )

    output = _output(verified_snapshot=snapshot, verified_data_views=(_view(cell),))
    assert output.verified_data_views[0].rows[0].cells[0] == cell

    other_month_item = next(
        item
        for item in analysis_input.evidence.items
        if item.candidate.content.observation.period_start != period_start
    )
    tampered = cell.model_copy(
        update={"evidence_ids": (*cell.evidence_ids[:-1], other_month_item.evidence_id)}
    )
    with pytest.raises(ValidationError, match="must equal Evidence or Analysis result"):
        _output(verified_snapshot=snapshot, verified_data_views=(_view(tampered),))
