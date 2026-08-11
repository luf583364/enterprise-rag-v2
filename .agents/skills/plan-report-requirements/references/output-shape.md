# Report Requirement Planning Shape

Emit one structured Execution-planning result. This is an incubation shape, not a published runtime DTO.

The shape below is a closed output contract for this Skill. Emit these field names and this nesting exactly. Do not invent `schema_version`, an outer result wrapper, alternate status values, `authorized_scope`, `clarification_questions`, `planning_decision`, or any other sibling field.

The exact allowed top-level key set is:

```text
artifact_type, status, request_ref, route_plan_ref, scope_grant_ref, runtime_ref,
report_goal, delivery_preferences, requirements, unresolved_items, omissions,
budget_projection, reason_codes
```

Do not flatten `report_goal` into top-level subject/metric/dimension/time keys. Do not use aliases such as `report_requirements`, `missing_inputs`, `requested_output`, or `sealed_budget`.

## Canonical shape

```yaml
artifact_type: "report_requirement_plan_incubation_v1"
status: "planned | not_ready | refused"
request_ref: "copied exactly"
route_plan_ref: "copied exactly"
scope_grant_ref: "copied exactly"
runtime_ref: "copied exactly"
report_goal:
  goal_refs: []
  subject_refs: []
  dimension_ids: []
  metric_ids: []
  time_range: "governed value"
  requested_output_shapes: ["report"]
delivery_preferences:
  surface: "copied when supplied"
  format: "view_model | html | pdf | xlsx | csv"
requirements:
  - requirement_id: "stable ID"
    evidence_kind: "governed kind"
    subject_refs: []
    semantic_metric_ids: []
    dimension_ids: []
    time_range: "bounded value"
    freshness: "governed requirement"
    minimum_distinct_items: 1
    priority: "P0 | P1 | P2"
    depends_on_requirement_ids: []
    acceptance_conditions: []
unresolved_items:
  - code: "stable reason code"
    owner: "query_routing | human_owner | execution_policy"
    related_requirement_ids: []
omissions: []
budget_projection:
  max_calls: "copied sealed limit"
  max_duration_ms: "copied sealed limit"
reason_codes: []
```

## Exact `not_ready` pattern

Use this pattern when required semantics are missing; substitute only copied references and governed values:

```yaml
artifact_type: "report_requirement_plan_incubation_v1"
status: "not_ready"
request_ref: "copied exactly"
route_plan_ref: "copied exactly"
scope_grant_ref: "copied exactly"
runtime_ref: "copied exactly"
report_goal:
  goal_refs: []
  subject_refs: []
  dimension_ids: []
  metric_ids: []
  time_range: "copied governed value or null"
  requested_output_shapes: ["report"]
delivery_preferences:
  surface: null
  format: "pdf"
requirements: []
unresolved_items:
  - code: "REPORT_EVIDENCE_KIND_REQUIRED"
    owner: "query_routing"
    related_requirement_ids: []
omissions: []
budget_projection:
  max_calls: "copied sealed limit"
  max_duration_ms: "copied sealed limit"
reason_codes: ["REPORT_EVIDENCE_KIND_REQUIRED"]
```

Repeat `unresolved_items` entries for every missing required semantic. Do not add a free-form diagnostic field.

## Status rules

- `planned`: every P0 requirement is bounded, semantically resolved, authorized, and budget-feasible.
- `not_ready`: required business meaning or a P0 requirement is unresolved, but no control-plane failure exists.
- `refused`: authorization, scope, runtime, lineage, or contract integrity is invalid.

For `not_ready` and `refused`, do not emit an executable plan or tool choice. A partially listed requirement is descriptive only and must not be executed.

When status is `not_ready` or `refused`, keep the canonical keys. Use empty lists or copied opaque references where applicable; do not replace the canonical shape with a diagnostic document. Missing-input prompts are represented by `unresolved_items[].code` and `unresolved_items[].owner`, never by free-form questions.

## Stable reason codes

- `REPORT_TIME_RANGE_REQUIRED`
- `REPORT_SUBJECT_BINDING_REQUIRED`
- `REPORT_METRIC_SEMANTICS_REQUIRED`
- `REPORT_OUTPUT_SHAPE_REQUIRED`
- `REPORT_EVIDENCE_KIND_REQUIRED`
- `REPORT_FRESHNESS_RULE_REQUIRED`
- `REPORT_AGGREGATION_SEMANTICS_REQUIRED`
- `REPORT_P0_REQUIREMENT_OVER_BUDGET`
- `REPORT_SCOPE_EXCEEDED`
- `REPORT_SCOPE_GRANT_INVALID`
- `REPORT_RUNTIME_BINDING_INVALID`
- `REPORT_LINEAGE_MISMATCH`

## Invariants

1. Copy request, route, scope, and runtime references exactly.
2. Use semantic registry IDs, never physical columns or customer-specific connector fields.
3. Keep every subject, metric, dimension, time range, source class, and purpose within the original grant.
4. Do not include `tool_name`, `capability_id`, SQL, provider, connector, physical table, DSN, vector collection, credentials, or raw customer data.
5. Keep requirements deterministic for identical normalized inputs.
6. Keep `requested_output_shapes` within `answer | table | chart | report`; preserve PDF/XLSX/CSV only as copy-only Delivery preferences.
7. Do not infer an Evidence kind, freshness rule, aggregation, or provider from a metric name.
8. Do not claim Evidence sufficiency, Analysis deliverability, or Delivery readiness.
9. Status is an enum: `planned | not_ready | refused`. Any other value is invalid.
10. `request_ref`, `route_plan_ref`, `scope_grant_ref`, and `runtime_ref` are opaque copy-only references. Never expand them into scope grants, identities, policy rules, or customer data.
