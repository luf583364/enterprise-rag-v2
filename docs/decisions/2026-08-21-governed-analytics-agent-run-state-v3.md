# Governed Analytics AgentRun State V3

- Status: Accepted
- Date: 2026-08-21
- Type: implementation clarification
- Parent decision: `2026-08-21-sales-logistics-analytics-five-layer-primary-v1.md`

## Context

The accepted governed sales analytics ADR requires `VersionedArtifactRefV1`
and `RuntimeLineageRefV1` to remain closed across Execution, Evidence,
Analysis, Delivery, Answer View, and Report Snapshot. `AgentRunStateV2`
predates those contracts. It stores unversioned `ArtifactRef` values and the
single-profile `RuntimeRef` whose contract literal is `tool-result.v1`.

Putting V2 analytics artifacts into that state through a lossy adapter or an
`ArtifactRef | VersionedArtifactRefV1` union would erase schema identity and
permit two runtime provenance models in one checkpoint. This clarification
therefore publishes a new checkpoint schema without changing the accepted
five-layer state machine.

## Decision

Publish `agent-run-state.v3` and `agent-run-state-patch.v3` with these rules:

1. The lifecycle, next-action mapping, terminal states, execution budget,
   cancellation state, one bounded Delta, revision increments, idempotent
   patch replay, and node field ownership retain V2 semantics.
2. Every full artifact field is a `VersionedArtifactRefV1`. V3 never accepts a
   legacy `ArtifactRef` and never uses a union adapter.
3. `runtime_lineage_ref: RuntimeLineageRefV1` is the only runtime provenance
   field. V3 has no `RuntimeRef` field.
4. Query Routing owns adjacent `AnalysisDirectiveDecisionV2` and
   `AnalysisDirectiveV2` refs. They are required together after a governed
   route becomes ready.
5. Evidence owns the `EvidenceCitationCatalogV2` ref. It is required together
   with the governed Evidence Bundle and Analysis Input before Analysis.
6. Execution owns adjacent refs for the exact
   `GovernedMonthlySalesExecutionInputV1` and `ExecutionControlContextV2` used
   with its `ExecutionPlan`. All three refs are required from `executing`
   onward and advance together during the single bounded Delta.
7. Delivery owns the `ReportSnapshotV2` ref. It is required with the Delivery
   Plan and Answer View from `delivery_ready` onward and cannot be overwritten
   within one AgentRun.
8. Nodes remain artifact-first and patch-second: resolve inputs, produce and
   store the immutable output, validate the returned versioned ref, then emit
   a revision-bound patch.
9. `AgentRunStateV2` and its current runtime entry remain unchanged. V3 is not
   a V2 parser, a V2-to-V3 adapter, or a second macro orchestrator.

## Capacity and recovery gate

This contract does not authorize runtime cutover. The current request-scoped
resolver is non-durable and cannot resume after process restart. It also has a
2 MiB per-artifact and 8 MiB per-run default while the approved 120-month/720-
fact analytics chain produces artifacts above 22 MiB. A later resolver/runtime
batch must close capacity, encrypted durable storage, authorization-before-read,
TTL, deletion, and restart recovery before production checkpoint claims.

## Failure semantics

- Wrong artifact schema, revision, hash lineage, request lineage, runtime
  lineage, or node ownership fails closed before a state revision is created.
- A stale patch is rejected. Replaying the same idempotency key and patch hash
  returns the current state; reusing the key for a different patch is rejected.
- A second bounded Delta, scope expansion, budget expansion, cancellation
  rewind, or artifact overwrite is rejected.
- ExecutionPlan, governed Execution input, and Execution control context cannot
  be mixed across revisions. Delivery cannot patch a Report Snapshot before
  its immutable artifact has been stored and validated.
- No failure falls back to legacy refs, another data profile, another source,
  or a second scheduler.

## Scope of this clarification

This batch publishes only the ADR, API contract, domain state, patch reducer,
and contract tests. It does not modify `CurrentFiveLayerRuntime`, the Artifact
Resolver, the container, ChatService, configuration, feature flags, SSE, or
traffic routing.
