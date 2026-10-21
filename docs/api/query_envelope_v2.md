# QueryEnvelope v2 contract

## Status and scope

`query-envelope.v2` is an additive contract for one case: a report request that
selects one historical AnalysisOutput artifact. Ordinary answer, analysis, and
standard-report requests use the V1 contract unless admitted through the later
network-bound V3 ingress. Standard reports preserve that V3 reference under the
[approved compatibility decision](../decisions/2026-10-20-standard-report-network-v3-compatibility-proposal.md);
this does not extend the V2 ad-hoc authorization chain to V3.

This contract defines no runtime cutover. It adds no routing, authorization,
execution, evidence, analysis, or delivery responsibility to QueryEnvelope.

## Shape

`QueryEnvelopeV2` inherits every frozen V1 field and adds exactly one required
field:

```text
requested_analysis_output_ref
  artifact_id
  artifact_schema_version
  revision >= 1
  artifact_hash: lowercase sha256
```

The reference is an untrusted client request. Its four members identify the
exact revision the client selected, but they do not prove that the artifact
exists, is an AnalysisOutput, belongs to this request context, has a valid
transitive closure, or is authorized for the actor.

`delivery_preference.mode` must be `report`. A client cannot attach the new
field to an answer or analysis request. Unknown fields remain forbidden and
the complete envelope remains immutable.

## Trust and sequencing

The server performs these steps in order:

1. Build the authenticated V2 envelope while preserving the selected exact ref.
2. Resolve the ref against the server artifact catalog and verify its structure.
3. Place the resulting `resolved_analysis_output_ref` in `ScopeIntentV2`.
4. Ask authorization to evaluate that exact ref.

Resolution in step 2 is structural only. It must never label the artifact as
authorized. Missing or ambiguous structure is handled before authorization;
authorization denial is a rejection and never a clarification.

The neutral reference deliberately accepts a non-empty
`artifact_schema_version`. The server-owned resolver is the single authority
that validates the supported AnalysisOutput schema family. Query Routing does
not import an Analysis-layer implementation type or duplicate that schema
registry.

## Compatibility

- `QueryEnvelope` and `query-envelope.v1` are unchanged.
- V1 readers reject the additive historical-selection field.
- V2 requires the historical ref and does not replace V1 for standard reports.
- `query_envelope_hash` downstream binds the full V2 request, including the
  exact artifact reference.
