# Five-Layer Runtime V3

Status: implemented application adapter; not wired to runtime traffic.

## Public ports

```text
FiveLayerRunControlV3
  agent_run_id: ContractId
  cancellation: ExecutionCancellation

FiveLayerNodeV3.run(
  state: AgentRunStateV3,
  artifacts: BoundArtifactResolverV3,
  *,
  cancellation: ExecutionCancellation,
) -> AgentRunStatePatchV3

CurrentFiveLayerRuntime.run_v3(
  state: AgentRunStateV3,
  options: FiveLayerRunOptions,
  *,
  control: FiveLayerRunControlV3,
) -> AgentRunStateV3

CurrentFiveLayerRuntime.release_v3(
  agent_run_id,
  *,
  runtime_lineage_ref: RuntimeLineageRefV1,
) -> None
```

`FiveLayerRunControlV3` is request-scoped runtime control. It is frozen but is
not a Pydantic DTO, has no `model_dump`, and must never be persisted in an
AgentRun checkpoint.

## Entry closure

V3 versioned Artifact access starts after Query Routing. A runnable state must
therefore have the State V3 `route_ready` closure:

```text
RequestRef
QueryEnvelope ref
ContextPacket ref
RoutePlan ref
AnalysisDirectiveDecisionV2 ref
AnalysisDirectiveV2 ref
active ScopeGrantRef
RuntimeLineageRefV1
next_action = execute_plan
```

A terminal State V3 returns unchanged without binding a resolver or invoking a
node. A non-terminal pre-Routing state fails closed; the adapter does not run a
second Query Routing implementation and does not use the V2 resolver.

## Binding and dispatch

For each transition the single macro dispatcher:

1. checks terminal and cancellation state;
2. resolves the owner from `next_action`;
3. checks the active ScopeGrant for all post-Routing nodes;
4. creates `ArtifactAccessContextV3` from the current state and selected stage;
5. calls `ArtifactResolverV3.bind_v3`;
6. passes the bound resolver and the same cancellation object to the node;
7. verifies `patch.source_node` and applies `apply_state_patch_v3`.

The node receives no unbound Resolver V3 and no access-context argument. It
cannot widen request, scope, runtime lineage, or stage through the node port.

## Cancellation

- The single macro predicate recognizes `EXECUTION_CANCELLED`,
  `OWNER_CANCELLED`, and `USER_CANCELLED` as owner/run cancellation.
- If either State control or `ExecutionCancellation` already carries one of
  those reasons, dispatch stops before resolver binding and node invocation.
- State cancellation synchronizes its already-governed safe reason to the
  request-local token.
- If owner/run cancellation becomes visible while a node runs, a normal
  success patch is rejected before application.
- A cancelled revision is accepted only when the node returns a legal
  `AgentRunStatePatchV3` whose lifecycle/control/action closure passes the V3
  reducer. The runtime does not infer or rewrite the reason.
- `TOOL_TIMEOUT` and `LATE_TIMEOUT` are not owner/run cancellation. A node may
  use the same cooperative token for those local outcomes and return its
  existing typed failed/timeout patch without the macro runtime rewriting it.
- Unknown reason codes are also not guessed into a macro terminal. The node and
  State reducer remain responsible for a legal typed outcome; malformed output
  still fails closed.

State V3 currently allows only Execution and the Orchestrator to mutate
`control_state`. Cancellation first observed in another layer therefore fails
closed before a late success can be written, but requires a later
orchestrator-owned terminal patch. This adapter does not silently broaden node
ownership.

## Compatibility

V2 `run(state, options)` and `release(agent_run_id, runtime_ref=...)` are
unchanged. V2 and V3 share `_dispatch` but retain separate typed modes,
reducers, resolvers, and release lineage. Missing V3 configuration raises a
typed runtime error and never falls back to V2.

This API does not define durable resume, traffic selection, feature flags,
concrete nodes, Container wiring, Chat integration, SSE, or frontend changes.
