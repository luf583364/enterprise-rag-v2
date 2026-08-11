# Analysis Candidate Output Shape

Emit a structure that maps to the existing `AnalysisCandidateSetV1`. This Skill produces candidates only; it does not emit `VerifiedAnalysisSnapshotV2` or `AnalysisOutputEnvelopeV1`.

## Canonical shape

```yaml
candidate_set_id: "stable ID"
analysis_input_ref: "copied exactly"
analysis_input_hash: "copied exactly"
strategy_ref: "consulting-analysis plus version"
outcome: "ready | ready_with_limitations | budget_exceeded | unsupported"
claims:
  - claim_id: "stable ID"
    statement_kind: "fact | calculation | comparison | inference | recommendation"
    statement: "candidate text"
    verification_mode: "exact_scalar | exact_excerpt | comparison_cell | registered_calculation | semantic_entailment | premise_bound_interpretation"
    evidence_ids: []
    requirement_ids: []
    premise_claim_ids: []
    calculation_id: null
    comparison_matrix_id: null
comparison_matrices:
  - matrix_id: "stable ID"
    subject_refs: []
    dimension_ids: []
    cells:
      - subject_ref: "governed subject"
        dimension_id: "governed dimension"
        status: "supported | missing | conflicted | ambiguous_subject"
        value: null
        unit: null
        evidence_ids: []
        reason_code: null
calculations:
  - calculation_id: "stable ID"
    formula_id: "registered formula ID"
    input_evidence_ids: []
    candidate_result: "scalar"
    unit: "governed unit"
budget_usage:
  required_claims: 0
  produced_claims: 0
  required_comparison_cells: 0
  produced_comparison_cells: 0
limitations: []
reason_codes: []
```

Use the repository's exact runtime DTO fields when runtime integration is later approved. Do not silently add this incubation example as a new contract.

## Closure rules

1. Copy Analysis Input ref/hash exactly.
2. Bind every candidate Claim to allowed Evidence, calculation, matrix, or premise references required by its statement kind.
3. Keep premise references acyclic.
4. Cover the full requested subject-by-dimension Cartesian product.
5. Bind each matrix cell to one exact governed comparison coordinate. Do not collapse multiple periods or metrics into one generic cell, and do not emit a comparison Claim whose compared coordinates are absent from its referenced matrix.
6. A `supported` cell has a value and Evidence; `missing` has no value; `conflicted` has no definite value and at least two Evidence refs.
7. Use only registered `formula_id` values and governed units.
8. Match budget usage to actual Claim and cell counts.
9. For `budget_exceeded` or `unsupported`, emit no Claims, matrices, or calculations.
10. Do not include Citation IDs, source locators, report blocks, HTML/Markdown, chart files, or export instructions.
11. Never mark any candidate `verified`, `deliverable`, or safe for Delivery.

## Downstream interpretation

- `ready` and `ready_with_limitations` proceed to deterministic verification.
- `budget_exceeded` returns `not_ready` through the Analysis state transition.
- `unsupported` stops this strategy; any fallback must be explicitly selected by the orchestrator without broadening scope.
- Only verifier and snapshot-builder outputs may later map to Analysis outcomes `deliverable`, `deliverable_with_limitations`, `not_ready`, or `refused`.
