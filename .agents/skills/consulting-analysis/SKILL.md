---
name: consulting-analysis
description: Produce evidence-bound consulting analysis candidates for enterprise-rag-v2 from a valid AnalysisInputV1 whose governed Evidence is sufficient or explicitly limited. Use at the Analysis layer for report, comparison, descriptive, market, financial, industry, consumer, or strategic analysis after Execution and Evidence have completed. Do not use for initial report requests, retrieval or data planning, database or tool access, Citation creation, report layout, chart rendering, preview, or export.
---

# Governed Consulting Analysis

Use this capability-incubation Skill only as an **AnalysisStrategy**. Generate candidates for deterministic verification; never claim that model output is already verified or deliverable.

## Read the References

Read [references/analysis-frameworks.md](references/analysis-frameworks.md) when selecting an analytical method.

Read [references/output-shape.md](references/output-shape.md) before emitting candidates. Follow the official `AnalysisCandidateSetV1` semantics described there.

## Enforce the Input Gate

Accept only an `AnalysisInputV1` with:

- exact request, plan, `ScopeGrantRef`, `RuntimeRef`, Evidence Bundle ref/hash, and Sufficiency Decision bindings;
- sufficiency outcome `sufficient` or `stop_with_limitations`;
- an `AnalysisDirectiveV1` whose `analysis_kind` and requested output shapes include the requested work;
- a sealed `AnalysisBudgetV1`;
- governed Evidence that remains inside the authorized subject, entity, period, field, and purpose scope.

Reject mismatched, expired, or malformed lineage. Do not analyze `delta_required` or `refused`; preserve those outcomes for the orchestrator. Do not turn missing formal input into an informal analysis.

## Build Analysis Candidates

1. Restate the directive, governed subjects, dimensions, period, data freshness, and limitations without changing them.
2. Select the smallest evidence-feasible analytical method from `references/analysis-frameworks.md`. Prefer one or two complementary methods over framework stacking.
3. Construct candidate facts, registered calculations, comparisons, inferences, and recommendations separately.
4. Bind every candidate to Evidence IDs and requirement IDs. Use only values, units, periods, entities, and semantic fields present in the governed input.
5. Declare the required verification mode for each candidate. Never mark a candidate verified.
6. For comparison, require explicit governed axes and build the complete requested `subject_refs × dimension_ids` matrix. A cell must bind the exact subject, metric/dimension, and period represented by its value. Never collapse multiple periods into one generic dimension or use a one-cell matrix to support a cross-period claim. Preserve `missing`, `conflicted`, and `ambiguous_subject` cells; never copy one value across subjects.
7. For calculations, reference a registered `formula_id` and input Evidence IDs. Never emit executable expressions, SQL, or code.
8. For inference and recommendation, bind already supported premises and keep the statement kind explicit. Do not present an inference as a fact.
9. Preserve upstream limitations and add analysis limitations when data freshness, coverage, ambiguity, or framework preconditions are insufficient.
10. Enforce sealed claim, comparison-cell, duration, and output budgets. Budget failure returns no partial candidate payload.

## Keep Layer Ownership Strict

Never:

- retrieve, search, browse, query a database or vector store, call a tool, or request credentials;
- design an Execution plan, choose a provider, broaden scope, refresh authorization, or create a second memory mechanism;
- admit, deduplicate, reconcile, or judge Evidence sufficiency;
- create a Citation ID or source locator, renumber references, or copy raw locator metadata into Analysis;
- create report sections, Markdown/HTML, chart files, presentation blocks, preview, export plans, or binaries;
- bypass `ClaimVerifierV2`, `VerifiedSnapshotBuilderV2`, or the typed Analysis outcome closure.

The downstream deterministic path is:

```text
AnalysisCandidateSetV1
  -> ClaimVerifierV2
  -> AnalysisVerificationResultV2
  -> VerifiedAnalysisSnapshotV2
  -> AnalysisOutputEnvelopeV1
```

Only the verified downstream artifacts may enter Delivery.

## Failure Semantics

- Unsupported method or missing framework preconditions: `unsupported`, with no partial Claim, Matrix, or Calculation payload.
- Sealed budget exceeded: `budget_exceeded`, with no partial payload.
- Limited but usable Evidence: `ready_with_limitations`, with explicit limitations attached to affected candidates.
- Evidence conflict: preserve the conflict and prohibit a definite value or claim.
- Comparison axes or period coordinates incomplete: omit the comparison candidate, retain any independently supported scalar candidates, and add an explicit limitation.
- Semantic or calculation verification unavailable: request the corresponding verifier; never self-certify.
- Authorization, scope, runtime, ref/hash, or lineage failure: fail closed and emit no analysis candidates.

## Incubation Constraint

Use this Skill for offline/manual capability validation only. It is not a production capability, published DTO, LangGraph node, or alternate orchestration chain. Runtime adoption requires an approved ADR, stable capability ID, versioned Port, default-off `FF_V2_*` boundary, compatibility tests, and owner gate.

## Provenance

This Skill is adapted from ByteDance DeerFlow's `consulting-analysis` workflow. Project-specific five-layer boundaries and governed Evidence rules take precedence. See [NOTICE.md](NOTICE.md).
