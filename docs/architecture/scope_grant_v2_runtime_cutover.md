# ScopeGrant V2 Runtime Cutover (Batch 5)

## Runtime configuration

The runtime selector is independent from the Batch 4 management flag:

```text
FF_V2_RESOURCE_AUTHORIZATION_V2=true|false
FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE=legacy|shadow|enforce
```

`FF_V2_RESOURCE_AUTHORIZATION_V2` enables the Resource Authorization V2
control-plane and resolver. It is not itself a normal-chat cutover switch.
`FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE` selects the ordinary `USER_QUERY`
authorization truth. The API refuses to start when the mode is `shadow` or
`enforce` while the V2 flag is false; it never silently falls back to `legacy`.

The current private local configuration is `shadow`, with V2 enabled. The safe
template is `legacy`, with V2 disabled. A process restart is required after
any change because settings are loaded at process initialization.

## Three modes

| Mode | Normal USER_QUERY authorization truth | V2 work | owner/shared fallback |
| --- | --- | --- | --- |
| `legacy` | V1 | none | preserved only as existing legacy compatibility |
| `shadow` | V1 | sidecar V1/V2 compare and observability | preserved; V2 does not alter scope, snapshot, retrieval, or delivery |
| `enforce` | V2 only | ScopeGrant records V2 resources, lineage, revision and revalidation boundary | forbidden as an authorization source or fallback |

`enforce` must fail closed for unavailable V2 authorization, inactive actors,
missing `knowledge.query.execute`, revision mismatch, a reached revalidation
boundary, and a requested resource outside the immutable ScopeGrant. It must
not reconstruct a V1 scope after failure.

## Shadow trace contract

`shadow` adds one `route.shadow.compared` Trace projection after
`scope.authorized` and before route-plan creation. It is aggregate-only:
`authorization_mode`, the authorization revision, V1/V2 resource counts,
`same_count`, `v2_only_count`, `legacy_only_count`, and bounded difference
reason codes. The Trace already carries the actor and request/trace identity.
It never exposes Grant IDs, membership IDs, internal KB IDs, or the comparison
to ordinary chat delivery. If sidecar resolution fails it records
`SHADOW_AUTHORIZATION_ERROR` and continues with the unchanged V1 scope.

## ScopeGrant V2 boundary

In `enforce`, the request-level immutable ScopeGrant is the single resource
authorization snapshot. It records actor identity, authorization mode,
authorization revision, required functional capability result, authorized KB
IDs and actions, controlled source lineage, `issued_at`, and
`authorization_revalidate_at`.

Revision is insufficient on its own: membership and Grant validity windows can
change without a write. The resolver supplies the next relevant time boundary;
at or after it, execution must recalculate V2 authorization and may only
retain/intersect the original resource set. It may never expand an existing
request plan.

Authorization precedes availability processing:

```text
Resource Authorization -> ScopeGrant -> authorized-resource filtering
-> release/snapshot availability -> ResourceSelectionPlan -> execution guard
```

An unauthorized KB therefore never becomes a snapshot candidate. An authorized
KB with no usable release is reported as unavailable, not as newly authorized.

## Boundaries retained

This applies only to ordinary `USER_QUERY` resource authorization. Release,
build, backup/recovery, offline experiment, and other explicit administrative
or contract-scoped paths retain their own Capability and explicit-resource
boundaries. It does not add ABAC, DENY, row/field controls, access review,
break-glass, or owner/shared data cleanup.

## Batch 5.1 cutover-readiness decision (2026-08-26)

The real environment remains `shadow`; V1 is still the final ordinary-query
truth. The real comparator found a single active `ORGANIZATION` QUERY grant
for `organization-default` on `pdf`, which produces four `LEGACY_ONLY`
outcomes because V2 deliberately has no Organization-derived predicate.

`ORGANIZATION: UNRESOLVED`. The repository has a canonical-organization
configuration value and a supported V1 management endpoint, but no formal
Organization identity or membership authority. Batch 5.1 therefore does not
add Organization to the V2 formula, copy this grant, create memberships, or
switch the real environment to `enforce`. Any later cutover requires an
owner-approved Organization policy decision and a new read-only preflight.

This historical hold was partially resolved on 2026-09-04: the owner confirmed
that the configured canonical Organization represents all ACTIVE, enabled
users, and V2 now includes that exact predicate with `ORGANIZATION_GRANT`
provenance. Department-membership differences and the full production gate
remain open; this historical paragraph must not be used as the current
Organization policy.
