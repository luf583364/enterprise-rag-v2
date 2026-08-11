# Delivery Plan Result Shape

Emit a structure that maps to the existing `DeliveryPlanResultV1`. This reference does not define a new DTO.

## Canonical shape

```yaml
schema_version: "delivery-plan-result.v1"
result_id: "stable ID"
outcome: "planned | planned_degraded | not_deliverable | refused"
plan:
  schema_version: "delivery-plan.v1"
  delivery_plan_id: "stable ID"
  analysis_output_ref: "copied exactly"
  analysis_output_hash: "copied exactly"
  request_ref: "copied exactly"
  surface: "chat | artifact | report_preview | export"
  format: "view_model | html | pdf | xlsx | csv"
  detail_level: "concise | standard | detailed"
  locale: "copied exactly"
  timezone: "copied exactly"
  sections:
    - section_id: "stable ID"
      kind: "approved section kind"
      label_key: "controlled localization key"
      order: 0
      binding:
        claim_ids: []
        data_view_ids: []
        comparison_matrix_ids: []
        calculation_ids: []
        limitation_ids: []
        evidence_ids: []
      options: "complete contract-approved discriminated option object; never an open or empty dict"
  citation_ids: []
  artifact_policy: "governed policy"
  created_at: "caller-supplied aware datetime"
  content_hash: "canonical hash"
reason_codes: []
```

For `not_deliverable` and `refused`, `plan` is null. Do not return partial claim-bearing sections.

## Outcome rules

- `planned`: all bindings, lineage, authorization, and requested presentation are valid.
- `planned_degraded`: only optional presentation or export capability is unavailable; reason codes make the degradation explicit.
- `not_deliverable`: Analysis outcome is `not_ready` or otherwise cannot enter Delivery.
- `refused`: ref/hash, scope, runtime, Artifact, binding, or Citation closure fails.

## Stable reason codes

- `DELIVERY_ANALYSIS_NOT_DELIVERABLE`
- `DELIVERY_ANALYSIS_REF_HASH_MISMATCH`
- `DELIVERY_SCOPE_INVALID`
- `DELIVERY_BINDING_NOT_CLOSED`
- `DELIVERY_CITATION_NOT_CLOSED`
- `DELIVERY_CHART_DEGRADED_TO_TABLE`
- `DELIVERY_EXPORT_CAPABILITY_UNAVAILABLE`

Use repository-defined reason codes when runtime integration is approved; do not silently publish these incubation examples as a new enum.

## Final checks

1. Analysis outcome is deliverable and resolved Snapshot lineage is valid.
2. Every section kind and option belongs to the Delivery contract allowlist.
3. Every included section has its complete required discriminated options; no `{}` or open dictionary is allowed.
4. Every binding ID exists in the resolved Analysis artifacts.
5. Every selected Citation ID is mapped from an included Evidence ID by the supplied Catalog.
6. No section changes fact type, value, unit, period, entity, scope, confidence, limitation, or recommendation strength.
7. Chart type is contract-approved and has an accessible table; otherwise it is removed with explicit degradation.
8. Surface, format, detail, locale, timezone, limits, and timestamps are copied from deterministic inputs.
9. Identical inputs produce identical ordering and content hash.
10. No raw customer row, credential, unrestricted metadata, SQL, Prompt, or provider DTO appears.
11. The result does not claim that preview persistence, binary rendering, download, Feature Flag, or LangGraph execution occurred.
