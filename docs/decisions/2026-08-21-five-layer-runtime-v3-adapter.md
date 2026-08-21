# Five-Layer Runtime V3 Adapter

- Status: Accepted
- Date: 2026-08-21
- Type: implementation clarification
- Parent decisions:
  - `2026-07-26-five-layer-runtime-delivery-boundary-v1.md`
  - `2026-08-21-governed-analytics-agent-run-state-v3.md`

## Context

`AgentRunStateV3` closes governed analytics artifacts with
`VersionedArtifactRefV1` and closes runtime provenance with
`RuntimeLineageRefV1`. The current runtime previously accepted only V2 state
and an unbound V2 Artifact Resolver. Project policy prohibits solving that
version gap with a lossy V3-to-V2 projection, an artifact-ref union, or a
second orchestration loop.

The V3 Artifact Resolver now exposes an orchestrator-only `bind_v3` operation.
Its `ArtifactAccessContextV3` requires one exact Request, active ScopeGrant,
RuntimeLineage, and stage. Versioned access deliberately begins only after
Query Routing has produced the authorized `route_ready` closure.

## Decision

1. `CurrentFiveLayerRuntime` remains the one macro orchestrator. V2 `run` and
   `release` retain their existing signatures and behavior. V3 adds thin
   `run_v3` and `release_v3` entry points on the same object.
2. Both versions construct a version-specific dispatch mode and enter one
   private `_dispatch` implementation. That function owns the only transition
   loop, terminal check, action-to-node dispatch, scope check, patch-owner
   check, transition bound, and reducer invocation.
3. No runtime branch uses `AgentRunStateV2 | AgentRunStateV3`, `isinstance`
   projection, schema guessing, or silent conversion. Each mode invokes its
   exact reducer: `apply_state_patch_v2` or `apply_state_patch_v3`.
4. `FiveLayerRunControlV3` carries only the exact `agent_run_id` and one
   `ExecutionCancellation`. It is an application-local frozen dataclass, not a
   Pydantic contract and not checkpoint serializable.
5. Every V3 node invocation receives the same cancellation object and a new
   `BoundArtifactResolverV3`. The runtime constructs the binding from the
   current State V3 Request, ScopeGrant, RuntimeLineage, and selected node. A
   node cannot supply or replace that access context.
6. V3 begins at an authorized post-Routing state. A non-terminal V3
   `route_request` fails closed before resolver binding or node invocation.
   Query Routing continues to own request interpretation and the Directive
   sidecar; this adapter does not parse language or build another router.
7. The single public owner/run cancellation predicate contains
   `EXECUTION_CANCELLED`, `OWNER_CANCELLED`, and `USER_CANCELLED`. One of those
   reasons observed before dispatch results in zero resolver and node calls.
   If one occurs while a node is running, an ordinary success patch is rejected
   before reduction. Only a node-produced, reducer-valid cancelled patch may
   advance the checkpoint; the runtime does not invent a cancellation reason
   or terminal patch.
8. V3 configuration is explicit. Calling `run_v3` or `release_v3` without both
   V3 nodes and a V3 Resolver fails closed and never falls back to V2.
9. `release_v3` forwards the exact AgentRun ID and full RuntimeLineage ref. It
   never reduces lineage to a release ID or legacy RuntimeRef.

## Failure and audit semantics

- Thread/AgentRun, control owner, patch owner, active scope, missing node,
  transition budget, and resolver bindings are validated before a revision is
  accepted.
- The V3 reducer remains the authority for revision, idempotency, field
  ownership, budget/control monotonicity, ref schema, and lineage closure.
- Auditable outputs are the immutable State V3 parent/patch chain, applied
  patch refs, runtime lineage, and resolver-bound artifact refs. This adapter
  does not add a second audit store or payload-bearing log.
- Resolver, node, and reducer errors propagate fail closed. There is no
  compatibility fallback or guessed terminal state.
- `TOOL_TIMEOUT` and `LATE_TIMEOUT` are tool-local execution outcomes, not
  owner/run cancellation. They may share the cooperative token, but the macro
  runtime defers their typed failed/timeout result to the owning node and State
  reducer. An unknown token reason follows the same non-guessing policy: the
  macro runtime neither marks the run cancelled nor accepts an invalid patch.

## Compatibility and rollout boundary

This change does not connect Container, ChatService, feature flags, concrete
sales nodes, or traffic. It does not make the request-scoped in-memory store a
durable resume mechanism. Capacity, persistence, encryption, restart recovery,
real node registration, configuration mirrors, and rollout gates remain
separate prerequisites before production cutover.

State V3 currently permits only Execution and the Orchestrator to write
`control_state`. Consequently, a cancellation first observed inside Evidence,
Analysis, Delivery, persistence, or emission cannot be self-terminalized by
that node without violating State ownership. The adapter still rejects its
late success patch. A later coordinator/state decision must define the
orchestrator-owned cancelled revision; this adapter does not widen State field
ownership or synthesize that patch.
