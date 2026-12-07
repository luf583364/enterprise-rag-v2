from app.application.analysis.structural_analysis_strategy import StructuralAnalysisStrategy
from app.tests._analysis_v2_fixtures import (
    attachment_input,
    comparison_input,
    metric_envelope,
    requirement,
)


def test_attachment_chunk_becomes_an_exact_excerpt_candidate() -> None:
    analysis_input = attachment_input()
    evidence_item = analysis_input.evidence.items[0]

    candidates = StructuralAnalysisStrategy().propose(analysis_input)

    assert candidates.outcome == "ready"
    assert len(candidates.claims) == 1
    claim = candidates.claims[0]
    assert claim.text == evidence_item.candidate.content.text
    assert claim.evidence_ids == (evidence_item.evidence_id,)
    assert claim.verification_mode == "exact_excerpt"
    assert claim.scope.subject_refs == ("att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",)


def test_comparison_builds_every_requested_subject_dimension_cell() -> None:
    analysis_input = comparison_input(
        envelopes=(
            metric_envelope(
                suffix="gq",
                subjects=("GQ3522",),
                requirement_id="req-gq",
                metric_id="strength",
                value=3500,
                unit="MPa",
            ),
            metric_envelope(
                suffix="gm",
                subjects=("GM3035",),
                requirement_id="req-gm",
                metric_id="strength",
                value=3000,
                unit="MPa",
            ),
        ),
        requirements=(
            requirement("req-gq", ("GQ3522",)),
            requirement("req-gm", ("GM3035",)),
        ),
    )

    candidates = StructuralAnalysisStrategy().propose(analysis_input)
    matrix = candidates.comparison_matrices[0]

    assert candidates.outcome == "ready"
    assert [(cell.subject_ref, cell.status, cell.value) for cell in matrix.cells] == [
        ("GQ3522", "supported", 3500),
        ("GM3035", "supported", 3000),
    ]


def test_missing_subject_remains_an_explicit_matrix_cell() -> None:
    analysis_input = comparison_input(
        envelopes=(
            metric_envelope(
                suffix="gq",
                subjects=("GQ3522",),
                requirement_id="req-gq",
                metric_id="strength",
                value=3500,
                unit="MPa",
            ),
        ),
        requirements=(
            requirement("req-gq", ("GQ3522",)),
            requirement("req-gm", ("GM3035",)),
        ),
    )

    matrix = StructuralAnalysisStrategy().propose(analysis_input).comparison_matrices[0]

    assert len(matrix.cells) == 2
    assert matrix.cells[1].subject_ref == "GM3035"
    assert matrix.cells[1].status == "missing"
    assert matrix.cells[1].reason_code == "ANALYSIS_COMPARISON_VALUE_MISSING"


def test_one_value_bound_to_multiple_subjects_is_never_copied() -> None:
    analysis_input = comparison_input(
        envelopes=(
            metric_envelope(
                suffix="ambiguous",
                subjects=("GQ3522", "GM3035"),
                requirement_id="req-both",
                metric_id="strength",
                value=3500,
                unit="MPa",
            ),
        ),
        requirements=(requirement("req-both", ("GQ3522", "GM3035")),),
    )

    matrix = StructuralAnalysisStrategy().propose(analysis_input).comparison_matrices[0]

    assert [cell.status for cell in matrix.cells] == [
        "ambiguous_subject",
        "ambiguous_subject",
    ]
    assert all(cell.value is None for cell in matrix.cells)


def test_comparison_budget_excess_returns_no_partial_matrix() -> None:
    analysis_input = comparison_input(
        envelopes=(
            metric_envelope(
                suffix="ambiguous",
                subjects=("GQ3522", "GM3035"),
                requirement_id="req-both",
                metric_id="strength",
                value=3500,
            ),
        ),
        requirements=(requirement("req-both", ("GQ3522", "GM3035")),),
        dimensions=("strength", "modulus"),
        max_cells=1,
    )

    candidates = StructuralAnalysisStrategy().propose(analysis_input)

    assert candidates.outcome == "budget_exceeded"
    assert candidates.comparison_matrices == ()
    assert candidates.budget_usage.required_comparison_cells == 4
    assert candidates.budget_usage.produced_comparison_cells == 0


def test_distinct_values_for_one_subject_remain_conflicted() -> None:
    analysis_input = comparison_input(
        envelopes=(
            metric_envelope(
                suffix="gq-a",
                subjects=("GQ3522",),
                requirement_id="req-gq",
                metric_id="strength",
                value=3500,
                unit="MPa",
            ),
            metric_envelope(
                suffix="gq-b",
                subjects=("GQ3522",),
                requirement_id="req-gq",
                metric_id="strength",
                value=3600,
                unit="MPa",
            ),
        ),
        requirements=(
            requirement(
                "req-gq",
                ("GQ3522",),
                minimum_distinct_items=2,
            ),
            requirement("req-gm", ("GM3035",)),
        ),
    )

    matrix = StructuralAnalysisStrategy().propose(analysis_input).comparison_matrices[0]

    assert matrix.cells[0].status == "conflicted"
    assert matrix.cells[0].value is None
    assert len(matrix.cells[0].evidence_ids) == 2
    assert matrix.cells[1].status == "missing"
