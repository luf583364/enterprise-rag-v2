---
name: deliver-enterprise-report
description: Plan a governed enterprise report presentation from an existing deliverable AnalysisOutputEnvelopeV1, its resolved VerifiedAnalysisSnapshotV2, a deterministic DeliveryRequestV1, and the Evidence-layer CitationCatalogV1. Use at the enterprise-rag-v2 Delivery layer for report preview or approved HTML, PDF, XLSX, or CSV delivery after Analysis verification. Do not use for initial report requests, retrieval, analysis, calculation, authorization, Citation creation, or inputs whose Analysis outcome is not deliverable.
---

# Deliver Enterprise Report

Use this capability-incubation Skill only to exercise the **Delivery** rules. Plan how verified content is presented; never decide what is true.

The production `DeliveryPlannerPort` remains synchronous, deterministic, and free of LLM or IO dependencies. This Skill validates the intended behavior but is not the runtime planner.

## Read the References

Read [references/report-blocks.md](references/report-blocks.md) before selecting ordered sections.

Read [references/output-shape.md](references/output-shape.md) before emitting a result. Map to the existing `DeliveryPlanResultV1` semantics.

## Enforce the Input Gate

Require:

- `AnalysisOutputEnvelopeV1` with outcome `deliverable` or `deliverable_with_limitations`;
- the exactly referenced and hash-valid `VerifiedAnalysisSnapshotV2`;
- a deterministic `DeliveryRequestV1` containing surface, format, detail level, locale, timezone, and limits;
- `CitationCatalogV1` from Evidence, with a valid Evidence-to-Citation mapping;
- matching request, plan, scope, runtime, release, and Artifact lineage.

Do not guess locale, timezone, permissions, format, scope, or business meaning. Outcomes `not_ready` and `refused` are not deliverable.

## Plan the Report

1. Verify lineage, Artifact ref/hash, Analysis outcome, authorization validity, and all cross-Artifact ID closures.
2. Select populated section kinds in the stable order defined in `references/report-blocks.md`.
3. Bind every section only to existing Claim, Data View, Comparison Matrix, Calculation, Limitation, and Evidence IDs.
4. Resolve display Citation IDs only through the supplied `CitationCatalogV1`. Never create, renumber as identity, or infer Citation mappings.
5. Select a chart type only from the contract allowlist and only when the verified Data View shape supports it deterministically.
6. Require an accessible table representation for every chart. If a chart is not expressible, remove it and retain the verified table with `planned_degraded`.
7. Preserve every material limitation and keep it visible near affected content.
8. Produce a preview/export plan that uses the same ordered, governed content. Do not render or requery data in this Skill.

## Keep Layer Ownership Strict

Never:

- call a database, vector store, search engine, tool, Artifact backend, or session memory;
- add or alter a fact, number, entity, period, unit, calculation, comparison, inference, recommendation, permission, or scope;
- recompute a metric, resolve an Evidence conflict, recover masked values, or fill missing cells;
- create a Citation ID or source locator, or expose unrestricted metadata;
- emit arbitrary HTML/JavaScript, provider DTOs, Vue component names, CSS, SQL, or executable chart code;
- create another orchestration chain or return to a data layer directly.

Requests for new data return an orchestrator handoff to Execution. Requests for new claims, calculations, or interpretations return a handoff to Analysis. Delivery itself never calls those layers.

## Outcome Rules

- `planned`: the plan is complete and every binding is closed.
- `planned_degraded`: optional presentation cannot be expressed, but the remaining plan is faithful and all degradation is explicit.
- `not_deliverable`: the Analysis outcome is not eligible for Delivery.
- `refused`: authorization, lineage, hash, binding, or Citation closure is unsafe.

Only `planned` and `planned_degraded` carry a Delivery Plan.

## Incubation Constraint

Use this Skill for offline/manual validation only. Do not claim it is registered, Feature-Flagged, connected to the report exporter, or executed by LangGraph. Runtime adoption requires a separate approved capability boundary and the repository rollout gates.
