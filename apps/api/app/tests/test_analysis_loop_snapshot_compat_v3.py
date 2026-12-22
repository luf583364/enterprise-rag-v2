"""Synthetic V3 source compatibility in the existing Analysis chain, no model/data I/O."""

from decimal import Decimal

import pytest

from app.application.analysis.governed_sales_analysis import (
    calculate_two_period_change,
    with_period_sum_calculation,
)
from app.application.analysis.structural_analysis_strategy import StructuralAnalysisStrategy
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.analysis_input_v3 import AnalysisInputV3
from app.domain.agent_run.analysis_verification_v3 import verify_analysis_facts_v3
from app.domain.agent_run.claims_v3 import CalculationLineageV3, VerifiedAnalysisSnapshotV3
from app.tests.test_analysis_input_contract_v3 import _input
from app.tests.test_verified_analysis_snapshot_v3 import _snapshot_values


def _snapshot(analysis_input):
    candidates = StructuralAnalysisStrategy(monotonic_clock_ns=lambda: 0).propose_v2(analysis_input)
    verification = verify_analysis_facts_v3(analysis_input, candidates)
    return VerifiedAnalysisSnapshotV3.create_from_analysis_input(
        analysis_input=analysis_input,
        candidates=candidates,
        verification_result_ref=verification.to_ref(),
        verified_snapshot_id="snapshot:multi-source",
    )


def _replace(snapshot, **updates):
    return VerifiedAnalysisSnapshotV3.create(
        **(snapshot.model_dump(exclude={"schema_version", "content_hash"}) | updates)
    )


def _comparison(snapshot):
    # The existing approved two-period Decimal kernel supplies values, never a model.
    evidence = snapshot.analysis_input.evidence.items[5:7]
    baseline, current = (item.candidate.content.observation for item in evidence)
    absolute, percent = calculate_two_period_change(baseline.value_decimal, current.value_decimal)
    ids = tuple(item.evidence_id for item in evidence)
    calculations = (
        CalculationLineageV3(
            calculation_id="change:absolute",
            formula_id="period_absolute_change",
            input_evidence_ids=ids,
            result_decimal=absolute,
            unit=baseline.unit_code,
        ),
        CalculationLineageV3(
            calculation_id="change:percent",
            formula_id="period_percent_change",
            input_evidence_ids=ids,
            result_decimal=percent,
            unit="percent",
        ),
    )
    return _replace(snapshot, calculations=calculations)


@pytest.fixture(scope="module")
def loop_snapshot():
    with pytest.MonkeyPatch.context() as patch:
        return _snapshot(_input(patch))


@pytest.fixture(scope="module")
def summed_snapshot(loop_snapshot):
    return with_period_sum_calculation(loop_snapshot, metric_id="sales_order_count")


def test_legacy_snapshot_bytes_hash_and_ref_are_unchanged():
    snapshot = VerifiedAnalysisSnapshotV3.create(**_snapshot_values())
    assert (
        snapshot.content_hash == "4d722e245bdf2c3c663edf68b55775a1c87712bd4c8268fc105dedf7a89150c1"
    )
    assert (
        snapshot.snapshot_hash == "468feeb92a11f07b65377aaddfea64c2e97ffd51e7fc487caef3646494611256"
    )
    assert snapshot.to_ref().artifact_hash == snapshot.content_hash
    assert VerifiedAnalysisSnapshotV3.model_validate_json(snapshot.model_dump_json()) == snapshot


def test_v3_input_reuses_structural_facts_verifier_snapshot_and_output(monkeypatch):
    analysis_input = _input(monkeypatch)
    snapshot = _snapshot(analysis_input)
    assert snapshot.analysis_input == analysis_input
    assert len(snapshot.verified_claims) == len(snapshot.evidence_refs) == 12
    assert snapshot.analysis_input_ref == analysis_input.to_ref()
    assert snapshot.evidence_bundle_ref == analysis_input.evidence.to_ref()
    assert snapshot.sufficiency_decision_ref == analysis_input.sufficiency_decision_ref
    assert VerifiedAnalysisSnapshotV3.model_validate_json(snapshot.model_dump_json()) == snapshot
    output = AnalysisOutputEnvelopeV2.create_from_verified_snapshot(
        verified_snapshot=snapshot,
        analysis_output_id="output:multi-source",
        outcome="deliverable",
        reason_codes=("SYNTHETIC_ANALYSIS_VERIFIED",),
        produced_at=analysis_input.handoff_at,
    )
    assert output.schema_version == "analysis-output-envelope.v2"
    assert output.analysis_input_ref == analysis_input.to_ref()
    assert output.verified_snapshot_ref == snapshot.to_ref()
    assert AnalysisOutputEnvelopeV2.model_validate_json(output.model_dump_json()) == output


@pytest.mark.parametrize("windows", [((1, 7), (7, 13)), ((1, 13), (10, 11))])
def test_period_sum_consumes_each_selected_original_fact_once(monkeypatch, windows):
    snapshot = _snapshot(_input(monkeypatch, windows=windows))
    result = with_period_sum_calculation(snapshot, metric_id="sales_order_count")
    (calculation,) = result.calculations
    items = result.analysis_input.evidence.items
    assert calculation.result_decimal == Decimal("78")
    assert len(calculation.input_evidence_ids) == 12
    assert calculation.input_evidence_ids == tuple(item.evidence_id for item in items)
    assert calculation.input_observation_hashes == tuple(
        item.candidate.observation_member_hash for item in items
    )
    assert calculation.input_observation_refs == tuple(
        item.candidate.content.observation.observation_id for item in items
    )
    assert VerifiedAnalysisSnapshotV3.model_validate_json(result.model_dump_json()) == result


def test_period_comparison_accepts_two_exact_members_of_verified_source_group(monkeypatch):
    snapshot = _snapshot(_input(monkeypatch))
    result = _comparison(snapshot)
    assert tuple(item.result_decimal for item in result.calculations) == (
        Decimal("1"),
        Decimal("16.6667"),
    )
    items = result.analysis_input.evidence.items[5:7]
    assert (
        items[0].candidate.content.observation.source_query_ref
        != items[1].candidate.content.observation.source_query_ref
    )
    assert all(
        item.input_evidence_ids == tuple(source.evidence_id for source in items)
        for item in result.calculations
    )
    assert VerifiedAnalysisSnapshotV3.model_validate_json(result.model_dump_json()) == result


@pytest.mark.parametrize("schema", ["analysis-input.v2", "analysis-input.v99"])
def test_snapshot_rejects_mixed_or_unknown_embedded_input(loop_snapshot, schema):
    payload = loop_snapshot.analysis_input.model_dump() | {"schema_version": schema}
    with pytest.raises(ValueError):
        _replace(loop_snapshot, analysis_input=payload)


@pytest.mark.parametrize(
    "field,schema",
    [
        ("analysis_input_ref", "analysis-input.v2"),
        ("evidence_bundle_ref", "governed-evidence-bundle.v2"),
        ("sufficiency_decision_ref", "evidence-sufficiency-decision.v2"),
    ],
)
def test_snapshot_rejects_individually_valid_wrong_version_refs(loop_snapshot, field, schema):
    ref = getattr(loop_snapshot, field)
    with pytest.raises(ValueError):
        _replace(
            loop_snapshot, **{field: ref.model_copy(update={"artifact_schema_version": schema})}
        )


def test_all_input_consumers_deeply_revalidate_copied_v3_models(loop_snapshot):
    original = loop_snapshot.analysis_input
    bad = original.model_copy(update={"limitations": ("UNVERIFIED_NEW_LIMITATION",)})
    candidates = loop_snapshot.candidate_set
    with pytest.raises(ValueError):
        StructuralAnalysisStrategy().propose_v2(bad)
    with pytest.raises(ValueError):
        verify_analysis_facts_v3(bad, candidates)
    with pytest.raises(ValueError):
        VerifiedAnalysisSnapshotV3.create_from_analysis_input(
            analysis_input=bad,
            candidates=candidates,
            verification_result_ref=loop_snapshot.verification_result_ref,
            verified_snapshot_id="snapshot:copied-input-rejected",
        )
    with pytest.raises(ValueError):
        _replace(loop_snapshot, analysis_input=bad)


def test_resealed_source_group_cannot_omit_an_original_spec(loop_snapshot):
    value = loop_snapshot.analysis_input
    coverage = value.evidence.requirement_coverage[0]
    altered = coverage.model_copy(update={"source_query_refs": coverage.source_query_refs[:1]})
    bundle = value.evidence.model_copy(update={"requirement_coverage": (altered,)})
    with pytest.raises(ValueError):
        AnalysisInputV3.create(
            **(value.model_dump() | {"evidence": bundle, "evidence_bundle_ref": bundle.to_ref()})
        )


@pytest.mark.parametrize(
    "mutation", ["missing_month", "member_hash", "unit", "value", "order", "duplicate"]
)
def test_period_sum_keeps_member_month_decimal_and_unit_checks(summed_snapshot, mutation):
    (original,) = summed_snapshot.calculations
    values = original.model_dump()
    member_fields = ("input_evidence_ids", "input_observation_refs", "input_observation_hashes")
    if mutation == "missing_month":
        values.update({field: getattr(original, field)[:-1] for field in member_fields})
    elif mutation == "member_hash":
        values["input_observation_hashes"] = ("f" * 64, *original.input_observation_hashes[1:])
    elif mutation == "unit":
        values["unit"] = "kg"
    elif mutation == "value":
        values["result_decimal"] = Decimal("79")
    elif mutation == "order":
        values.update({field: tuple(reversed(getattr(original, field))) for field in member_fields})
    else:
        values.update(
            {
                field: (getattr(original, field)[0], *getattr(original, field)[:-1])
                for field in member_fields
            }
        )
    with pytest.raises(ValueError):
        _replace(summed_snapshot, calculations=(values,))


def test_overlap_alias_cannot_replace_selected_original_calculation_member(monkeypatch):
    snapshot = _snapshot(_input(monkeypatch, windows=((1, 13), (10, 11))))
    summed = with_period_sum_calculation(snapshot, metric_id="sales_order_count")
    (calculation,) = summed.calculations
    alias = snapshot.analysis_input.evidence.fact_selections[9].alias_evidence_ids[0]
    replaced = (*calculation.input_evidence_ids[:9], alias, *calculation.input_evidence_ids[10:])
    with pytest.raises(ValueError):
        _replace(
            summed, calculations=(calculation.model_copy(update={"input_evidence_ids": replaced}),)
        )


@pytest.mark.parametrize("mutation", ["value", "order", "unit"])
def test_comparison_keeps_exact_decimal_order_and_unit_checks(loop_snapshot, mutation):
    comparison = _comparison(loop_snapshot)
    absolute, percent = comparison.calculations
    if mutation == "value":
        absolute = absolute.model_copy(update={"result_decimal": Decimal("2")})
    elif mutation == "unit":
        absolute = absolute.model_copy(update={"unit": "CNY"})
    else:
        ids = tuple(reversed(absolute.input_evidence_ids))
        absolute = absolute.model_copy(update={"input_evidence_ids": ids})
        percent = percent.model_copy(update={"input_evidence_ids": ids})
    with pytest.raises(ValueError):
        _replace(comparison, calculations=(absolute, percent))


@pytest.mark.parametrize("schema", ["analysis-input.v2", "analysis-input.v99"])
def test_output_rejects_ref_version_outside_exact_embedded_snapshot(loop_snapshot, schema):
    values = {
        "analysis_output_id": "output:mixed-ref",
        "outcome": "deliverable",
        "reason_codes": ("SYNTHETIC_REF_REJECTION",),
        "produced_at": loop_snapshot.analysis_input.handoff_at,
    }
    output = AnalysisOutputEnvelopeV2.create_from_verified_snapshot(
        verified_snapshot=loop_snapshot, **values
    )
    ref = output.analysis_input_ref.model_copy(update={"artifact_schema_version": schema})
    with pytest.raises(ValueError):
        AnalysisOutputEnvelopeV2.create(**(output.model_dump() | {"analysis_input_ref": ref}))
