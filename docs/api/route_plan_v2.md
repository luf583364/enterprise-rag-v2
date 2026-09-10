# RoutePlan v2 contract

## Status and scope

`route-plan.v2` is the minimal Query Routing output for a V2 request that
selects historical analysis for report delivery. It remains a RoutePlan; it is
not a report plan, execution plan, or second orchestration chain.

## Additive shape

`RoutePlanV2` inherits the V1 route contract and narrows `scope` to
`RouteScopeV2`:

```text
RoutePlanV2
  schema_version = route-plan.v2
  ...all RoutePlan v1 fields
  scope: RouteScopeV2
    scope_intent: ScopeIntentV2
      ...all ScopeIntent v1 fields
      resolved_analysis_output_ref
        artifact_id
        artifact_schema_version
        revision
        artifact_hash
    authorized_scope_grant_ref: AuthorizedScopeGrantRefV2?
      grant_version = authorized-scope-grant.v2
```

The resolved ref is the exact catalog-validated value derived from
`QueryEnvelopeV2.requested_analysis_output_ref`. It is still an authorization
request, not an authorization result. A proceeding plan carries only a
hash-bound V2 grant reference; the full authorized artifact stays in the
server-only grant.

## Invariants

- `delivery_intent.mode` is `report`.
- A proceeding plan contains exactly one `delivery.report_request` Goal.
- The resolved historical ref uses `explicit_user_selection` or
  `deterministic_slot` derivation. An `llm_candidate` can propose a candidate
  but cannot become the resolved authorization subject.
- A proceeding plan references `authorized-scope-grant.v2` and has `full` or
  `partial` scope, as required by the inherited V1 invariants.
- A structurally resolved artifact with `scope_outcome=denied` cannot produce
  `clarify`; it produces `reject` with a safe rejection payload.
- Clarification remains available for structural missing requirements before
  authorization. It cannot be used to conceal an authorization failure.
- The contract contains no tool, capability selection, SQL, report sections,
  metrics, template, comparison window, or execution node.

Consumers must validate the request/trace identity, the QueryEnvelope hash,
the complete resolved artifact ref, and the referenced ScopeGrant hash before
materializing any downstream report sidecar.

## Compatibility

`RoutePlan`, `RouteScope`, `ScopeIntent`, and `route-plan.v1` are unchanged.
Ordinary V1 requests keep their existing serialization and validation behavior.
