# AnalysisDirective v1

## Purpose

`AnalysisDirective v1` is the versioned semantic artifact published by Query
Routing for the Analysis layer. It declares what may be analysed; it does not
select a tool, execute SQL, retrieve documents, inspect Evidence, invoke a
model or compose a final answer.

The runtime transition is:

```text
RoutePlan v1
  -> AnalysisDirectiveDecision v1
  -> request-local AnalysisDirective v1 artifact
  -> Execution / Evidence
  -> Analysis Handoff
```

`RoutePlan v1` remains unchanged. The adjacent decision carries only an
`AnalysisDirectiveRef` with ID and SHA-256 hash.

## Contracts

### AnalysisDirectiveRef

- `directive_id`
- `directive_hash`

### AnalysisDirectiveDecision

- `route_plan_id`
- `route_plan_revision`
- `outcome`: `ready | not_required | clarify | rejected`
- `directive_ref`
- `missing_requirements`
- `reason_codes`

Only `ready` may carry a Directive ref. `clarify` must carry bounded typed
missing requirements.

### AnalysisDirective

- `analysis_kind`
- `resolved_query`
- `goal_refs`
- `subject_refs`
- `dimension_ids`
- `dimension_requirements`
- `comparison_spec`
- `time_scope`
- `requested_output_shapes`
- `completeness_policy`
- `analysis_budget_ref`
- `derivation`
- `reason_codes`

The full Directive is request-local. Ordinary Trace, persistence and future
graph checkpoints use the safe state projection only.

## Comparison semantics

For a bounded `knowledge.question_answer` query explicitly asking which documents are
indexed across 2–5 named topics, Routing may use `dimension_ids` as ordered topic
labels and add `KNOWLEDGE_DOCUMENT_INVENTORY_FACETS` to `reason_codes`. This is
only a request-local document-inventory interpretation; it does not authorize
new sources, imply Evidence coverage, or change comparison semantics. If the
topics cannot be parsed unambiguously, the ordinary grounded-answer directive
remains unchanged.

An explicit comparison can use `dimension_ids`. When the user asks to compare
all relevant/common indicators without naming each indicator, Routing emits a
dimension requirement with:

```text
selector = shared_available
```

This is a declared selection policy, not an Evidence-layer guess. Analysis may
then select only typed dimensions that are present for every requested subject
in the already-admitted `GovernedEvidenceBundle`.

- dimensions present for only one subject are not silently included;
- ambiguous multi-subject Evidence does not establish a shared dimension;
- no Evidence result may add or remove requested subjects;
- missing explicit dimensions remain visible as missing;
- an empty shared set returns a typed unsupported/limited outcome.

## Trust and safety

- Routing never reads Evidence or invokes an Execution capability.
- Analysis never parses the original query to repair a Directive.
- A ready decision and full Directive must match by ID/hash and RoutePlan
  ID/revision.
- Deterministic slots and governed entity refs outrank model candidates.
- The Directive cannot broaden ScopeGrant, resource bindings or data profile.
- The Shadow fallback is allowed only when no AN-05 decision exists.
- A non-ready formal decision must not silently fall back.

## State projection

`analysis-directive-state.v1` contains only:

- decision ID/outcome;
- Directive ref/hash;
- analysis kind;
- subject count;
- dimension-requirement count;
- reason codes.

It intentionally excludes resolved query text, subject IDs, dimension IDs,
authorization resources, Evidence payloads and provider details.

## Rollout

Feature flag:

```text
FF_V2_ANALYSIS_DIRECTIVE_V1
```

Dependencies:

- `FF_V2_QUERY_ENVELOPE_V1`
- `FF_V2_GOAL_ROUTING_V1`
- `FF_V2_ROUTE_PLAN_V1`

Turning the flag off removes the adjacent Directive artifact. RoutePlan,
Legacy execution, answer, citations, SSE and Query Log remain unchanged; AN-04
uses the explicitly labelled compatibility fallback.


## 2026-12-18 逐目标分析绑定

逐目标 build_for_goal_v2 校验已绑定的 selection 与期间。build_v2 的文本选择仅保留给原有入口。详见 [RoutePlan v6](route_plan_v6.md)。
