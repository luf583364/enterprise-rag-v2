# ADR: Evidence → Analysis Handoff v2

## Status

Accepted for EA-01 contracts and EA-02 pure boundary components on 2026-07-26.

EA-02 now provides an unregistered pure service, refs-only state projector, and
disposable current-runtime adapter. This decision still does not approve
container registration, main-chain invocation, a graph framework, SSE changes,
frontend changes, or an authoritative chat-path cutover.

## Context

The v1 handoff already closes the Evidence Bundle, Sufficiency Decision,
Analysis Directive, Analysis Budget, and resulting `AnalysisInputV1`. It is
framework-neutral and remains valid for the current Shadow-compatible path.

The review found two gaps that must be closed before the handoff becomes the
formal five-layer boundary:

1. Routing validates an `AnalysisDirectiveDecision`, but the formal v1
   Handoff Request carries only the resulting Directive. The downstream
   contract therefore cannot prove which Routing decision authorized the
   Directive.
2. `AnalysisHandoffResultV1` carries a naked `request_hash`. Deserializing the
   Result cannot prove that this hash resolves to a particular, intact Handoff
   Request artifact.

These are lineage and authority defects, not reasons to replace
`AnalysisInputV1` or to add a second orchestration chain.

## Decision

Introduce an additive v2 handoff:

```text
GovernedEvidenceBundle v1
+ EvidenceSufficiencyDecision v1
+ AnalysisDirectiveDecision v1
+ AnalysisDirective v1
+ AnalysisBudget v1
-> AnalysisHandoffRequest v2 (self-hashed Artifact)
-> AnalysisHandoffDecision v2
-> AnalysisHandoffResult v2 (self-hashed Artifact)
-> AnalysisHandoffStateProjection v2 (refs only)
```

`AnalysisInputV1` remains the accepted Analysis payload. V2 changes the
authority and artifact envelope around that payload; it does not silently
change Analysis input semantics.

## Authority closure

`AnalysisHandoffRequestV2` is valid only when:

- the Routing decision outcome is `ready`;
- its RoutePlan ID and revision match the sealed Evidence Bundle;
- its Directive ref exactly matches the embedded Directive;
- the Sufficiency Decision resolves to the embedded Bundle revision and hash;
- all time and limitation invariants from v1 continue to hold; and
- the Request content hash matches the complete serialized payload.

The Routing decision is exposed downstream as an
`AnalysisDirectiveDecisionRef`, containing its ID, deterministic hash, and
RoutePlan ID/revision plus the authorized Directive ref. Analysis may verify
this authority but may not alter it.

## Artifact closure

Both the Handoff Request and Handoff Result are first-class, revisioned
artifacts:

```text
ArtifactRef {
  artifact_id
  revision = 1
  artifact_hash = content_hash
}
```

The Result binds to the complete Handoff Request ArtifactRef. A naked,
unresolvable `request_hash` is not used in v2. The Result also validates all
Request, Plan, ScopeGrant, Runtime, Directive, Evidence, Sufficiency, and
Analysis Input references before it can be accepted.

## LangGraph-ready boundary

The domain contract contains no `StateGraph`, `Command`, `Send`, checkpoint,
node, or framework-private state type.

A future graph adapter may map:

| Domain object | Future graph role |
|---|---|
| `AnalysisHandoffRequestV2` | request-local node input |
| handoff service port | injected node dependency |
| `AnalysisHandoffResultV2` | request-local node output |
| `AnalysisHandoffStateProjectionV2` | checkpoint-safe reducer update |
| ArtifactRefs and reason codes | replay and transition validation |

Full Evidence, the Directive, and `AnalysisInputV1` must not be placed in an
ordinary checkpoint. The v2 State Projection carries only stable references,
the lifecycle, the next action, and safe reason codes.

## Compatibility

- V1 classes and schemas remain unchanged.
- Existing v1 services, adapters, and Shadow tests continue to operate.
- V2 uses the existing `AnalysisInputV1`.
- EA-01 adds no runtime code path and needs no feature flag or process restart.
- EA-02 provides a v2 service/projector and an unregistered explicit runtime
  adapter. The first batch that registers or invokes that adapter must use a
  separately approved, default-off rollout boundary.

## EA-02 implementation boundary

`AnalysisHandoffServiceV2` is deterministic and depends only on immutable
domain contracts. It preserves the v1 sufficiency branches and creates a
self-verifying Result bound to the Request, Routing decision, Directive,
Evidence, Sufficiency Decision, and optional `AnalysisInputV1`.

`project_analysis_handoff_state_v2` maps the Result to refs-only state. Ready
transitions target the Analysis Input artifact; delta/refusal transitions
target the Evidence Bundle artifact. It does not embed governed payloads.

`ExecutionEvidenceAnalysisAdapterV2` resolves exactly one Bundle from the
current Execution/Evidence result and requires the caller to supply the
already-authorized `AnalysisDirectiveDecision`. Contract validation rejects
RoutePlan or Directive authority mismatches. The adapter cannot call Routing,
Execution, Evidence, Analysis, a database, a vector store, a tool, or a model.

None of these components is registered in the application container or invoked
by the authoritative chat path. Therefore EA-02 adds no active runtime
capability, configuration switch, restart requirement, or behavior change.

## Rejected alternatives

### Add the decision fields directly to v1

Rejected because it would be a silent contract change and invalidate stored or
replayed v1 payloads.

### Keep only a request hash

Rejected because a naked hash does not identify the artifact, revision, or
retrieval authority required to revalidate it.

### Rebuild `AnalysisInput` as v2

Rejected because the audited defect is in handoff authority and artifact
lineage, not in the existing Analysis payload.

### Put LangGraph types in the contract

Rejected because framework state must adapt to domain contracts, never become
the domain contract.

## Verification gate

EA-01 is complete only when:

- v2 Request/Result JSON round trips preserve hashes;
- tampered Request and Result hashes are rejected;
- non-ready Routing decisions are rejected;
- RoutePlan and Directive mismatches are rejected;
- v2 Results use Handoff Request ArtifactRefs;
- v2 State Projections contain refs only;
- v1 compatibility tests remain green; and
- the Analysis domain remains free of orchestration-framework imports.

## References

- `docs/api/analysis_handoff_v2.md`
- `docs/api/analysis_handoff_v1.md`
- `docs/api/analysis_input_v1.md`
- `docs/decisions/2026-07-24-evidence-analysis-boundary-v1.md`
- `docs/decisions/2026-07-24-analysis-handoff-runtime-neutral-v1.md`
- `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`
