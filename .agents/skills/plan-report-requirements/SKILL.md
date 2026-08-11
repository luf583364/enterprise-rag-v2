---
name: plan-report-requirements
description: Convert an authorized initial request to generate a business, management, analytical, or research report into bounded, provider-neutral evidence requirements for the enterprise-rag-v2 Execution layer. Use when the user asks to create a new report and Query Routing has already normalized the report goal and governed scope. Do not use for ordinary lookup or question answering, for exporting an existing verified report, or when authorization and deterministic business slots are unresolved.
---

# Plan Report Requirements

Use this capability-incubation Skill only for the **Execution** planning boundary. Produce requirements that the existing planner and capability registry could later consume; do not execute them.

## Apply the Hard Output Gate

Before returning any result, read [references/output-shape.md](references/output-shape.md) and validate the object against its closed key set. `artifact_type` MUST equal the literal `report_requirement_plan_incubation_v1`. The only status literals are `planned`, `not_ready`, and `refused`. The only top-level keys are `artifact_type`, `status`, `request_ref`, `route_plan_ref`, `scope_grant_ref`, `runtime_ref`, `report_goal`, `delivery_preferences`, `requirements`, `unresolved_items`, `omissions`, `budget_projection`, and `reason_codes`.

Never flatten `report_goal`, rename keys, replace `unresolved_items` with `missing_inputs`, replace `budget_projection` with `sealed_budget`, or abbreviate the fixed `artifact_type`. An output that violates this gate is invalid even if its narrative meaning is correct.

## Enforce Preconditions

Require these governed inputs before planning:

- a normalized report goal and requested output shape from Query Routing;
- request and trace identity;
- a valid `ScopeGrantRef` and `RuntimeRef`;
- resolved deterministic business slots, including governed subjects, time range, semantic metrics, dimensions, evidence kinds, aggregation semantics, and freshness requirements;
- sealed call, duration, and result budgets.

Return `not_ready` when a required business slot is absent or ambiguous. Return `refused` when authorization, scope, runtime binding, or contract integrity is invalid. Never turn an empty scope into unrestricted access.

## Plan Bounded Requirements

1. Restate the report goal without changing its business meaning. Keep Analysis output shapes (`answer`, `table`, `chart`, `report`) separate from Delivery format preferences (`view_model`, `html`, `pdf`, `xlsx`, `csv`).
2. Decompose the goal into the smallest non-overlapping evidence requirements needed to support the requested report.
3. Bind each requirement to governed semantic IDs, subjects, time range, freshness, priority, and acceptance conditions.
4. Express requirements without naming a provider, tool, SQL statement, physical table, vector collection, model, or connector.
5. Deduplicate equivalent requirements and preserve stable ordering.
6. Verify that every requirement stays within the original `ScopeGrant`, runtime profile, purpose, and sealed budget.
7. Emit exactly the canonical incubation shape defined in [references/output-shape.md](references/output-shape.md). Treat its field names, nesting, and status vocabulary as closed; do not add an alternate schema, wrapper, decision object, or clarification-question field.

Use `P0` only for evidence without which the report cannot make its principal claims. Use `P1` for important supporting analysis and `P2` for optional enrichment. Priority never authorizes extra scope.

## Keep Layer Ownership Strict

Never:

- query a database, vector store, document index, web source, API, or tool;
- select a concrete capability or provider implementation;
- broaden tenant, workspace, role, source, entity, row, field, document, time, or purpose scope;
- invent a metric definition, aggregation, denominator, business mapping, or default time range;
- generate `ToolResultEnvelope`, Evidence, Claim, Calculation, Citation, analysis conclusion, report chapter, chart, preview, or export file;
- create a second orchestration path, retry policy, memory store, or Citation mapping.

Tool selection, DAG construction, timeouts, retries, cancellation, and invocation remain owned by the existing Execution planner and `PlanExecutor`. Evidence admission and sufficiency remain owned by Evidence.

## Handle Gaps Deterministically

- Missing deterministic slot, Evidence kind, freshness rule, aggregation rule, or owner-defined semantic binding: `not_ready`, with an explicit unresolved item owned by Query Routing, the governing registry, or the human owner.
- Requested scope exceeds the grant: `refused`; do not shrink or broaden silently.
- Required evidence cannot fit the sealed budget: `not_ready`, with the uncovered P0 requirements listed.
- Optional evidence cannot fit the budget: retain the feasible plan, record the omission, and do not promote P1/P2 to P0.
- Authorization, runtime, or lineage mismatch: `refused`, fail closed.

For every terminal result, use only `planned`, `not_ready`, or `refused`. Record missing semantics only in `unresolved_items` and `reason_codes`. Do not rename `not_ready` to `clarification_required`, emit prose questions, expose raw authorized-scope contents, or add a separate `planning_decision`. Copy only the four opaque reference fields required by the canonical shape.

## Incubation Constraint

This Skill is for offline/manual validation only. Do not claim it is a published runtime DTO, registered capability, Feature-Flagged path, or LangGraph node. Runtime adoption requires a separately approved ADR, versioned contract, real `FF_V2_*` boundary, compatibility tests, and owner gate.
