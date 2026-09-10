# AuthorizedScopeGrant v2 contract

## Status and purpose

`authorized-scope-grant.v2` extends the server-only V1 authorization snapshot
for one exact historical AnalysisOutput used by a report request. It is the
authorization result; neither QueryEnvelope nor ScopeIntent grants access.

## Additive shape

```text
AuthorizedScopeGrantV2
  schema_version = authorized-scope-grant.v2
  grant_version = authorized-scope-grant.v2
  ...all AuthorizedScopeGrant v1 fields
  resolved_analysis_output_ref
    artifact_id
    artifact_schema_version
    revision
    artifact_hash
  authorized_analysis_output_ref?
    artifact_id
    artifact_schema_version
    revision
    artifact_hash
```

`resolved_analysis_output_ref` records the exact structurally valid
authorization subject. `authorized_analysis_output_ref` is present only when
the grant authorizes `delivery.report_request`, and it must equal the resolved
ref in every member. Hash equality alone cannot substitute for ID, schema, and
revision equality.

## Outcomes

- `full`: the report Goal is authorized and the exact authorized ref is present.
- `partial`: the exact ref is present only if the report Goal remains in
  `authorized_goal_types`; a partial grant that authorizes other Goals leaves
  it null.
- `denied`: authorized Goals/resources and the authorized ref are empty, and a
  safe denial reason is required by the inherited V1 contract.

An authorization denial is consumed as a RoutePlan rejection. It does not
reopen structural parsing and cannot become a clarification.

## Hashing, retries, and downstream use

The grant hash covers both new fields. `AuthorizedScopeGrantRefV2` pins the V2
grant version, hash, expiry, and authorization revision. On retry or bounded
replan, the resolved artifact cannot change. An already absent authorized ref
cannot appear later, while an authorized ref may be removed when scope narrows.

Only after this grant succeeds may a report sidecar call the exact value
`authorized_analysis_output_ref`. This contract does not materialize that
sidecar or perform artifact loading.

## Compatibility

`AuthorizedScopeGrant`, its V1 serializer, and existing V1 callers are
unchanged. The V2 class is additive and is required only for the historical
AnalysisOutput path.
