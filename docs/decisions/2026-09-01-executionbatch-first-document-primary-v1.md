# ExecutionBatch-first Document Primary V1

- Status: Accepted (D-13); P3 internal technical gate passed, production cutover deferred
- Date: 2026-09-01
- Decision owner: repository owner

## Context

The historical document compatibility path receives a pre-execution raw
`EvidencePack` and reconstructs a plan/batch through components named
`*Shadow*`. It cannot be the P3 path: it breaks the P2 `ExecutionPlan` lineage
and would make Evidence consume data that did not come from the only executor.

## Decision

P3 introduces a narrow `ExecutionBatch-first` adapter for the one reviewed
`knowledge.answer-policy@1.0.0` E0 Skill only.

1. `FixedE0PrimaryContextPacketV1` closes the exact P2 compile request,
   compilation, RoutePlan identity/hash, Routing-owned Analysis Directive and
   Decision, ScopeGrant, runtime, evidence requirements, locale and timezone.
2. `CurrentFiveLayerRuntime` remains the macro lifecycle authority. The P3
   adapter supplies only Execution, Evidence, Analysis and Delivery nodes; it
   creates no independent loop, scheduler, retryer or capability graph.
3. Its Execution node constructs server-derived `ToolExecutionContext` from
   the sealed P2 plan and calls the existing `OrchestrationRuntime`. That
   runtime is the only route to `PlanExecutor`, and exactly one initial batch
   is accepted for this P3 run.
4. Evidence consumes only that sealed `ExecutionResultBatch`, through the
   existing ingress, admission and sufficiency contracts. P3 sets remaining
   retrieval calls to zero: incomplete evidence becomes an explicit limited
   outcome and never triggers a delta, replan or second batch.
5. Analysis consumes the sealed Routing authority, governed Evidence bundle
   and sufficiency decision through the existing V2 handoff contract;
   Delivery consumes verified Analysis plus Evidence-owned citation identity.
   Neither can retrieve or call a Tool.
6. `TaskProgressViewV1` is a read-only projection of sealed
   `ExecutionPlan + ExecutionResultBatch + AgentRunStateV2` facts. It has no
   endpoint or SSE in this batch and cannot schedule, retry or resume work.

## Consequences

- `FF_V2_SKILL_FIXED_E0_PRIMARY_V1` is the default-off kill switch for primary
  construction. `FF_V2_TASK_PROGRESS_VIEW_V1` separately gates construction of
  the read-only progress projector. Both are on only in the owner's local
  verification `.env` and require API restart.
- P3 does not yet connect the adapter to chat, persistence, SSE, a public API,
  a database migration, general dynamic plans, writes, LangGraph or DSH.
- Existing document primary/Shadow compatibility components remain untouched;
  turning both P3 flags off leaves existing paths unchanged.

## Rejected alternatives

- Rehydrate raw `EvidencePack` from the P2 batch: it would bypass the Evidence
  ingress contract and provenance closure.
- Let a Skill call `KnowledgeSearchTool`, SQL, a KB, filesystem or network:
  it would create an authorization and audit bypass.
- Reuse `ExecutionEvidenceOrchestrator`: its bounded delta behavior belongs to
  P3.5 and is intentionally not enabled in P3.
- Add an independent document DAG or framework loop: the existing
  `ExecutionPlan`/`PlanExecutor` and `CurrentFiveLayerRuntime` already own
  those responsibilities.

## Verification and rollback

- Contract tests validate exact P2/RoutePlan closure, immutability and hashes.
- Runtime tests prove a failing execution yields one call and a terminal,
  stable refusal without retry.
- Evidence, Analysis and Delivery integration tests must be green before any
  later chat/API cutover. No feature flag may bypass ScopeGrant, plan
  validation, admission, evidence sufficiency, analysis verification or
  citation construction.
- The 2026-09-02 positive contract test uses the real
  `CurrentOrchestrationRuntime -> PlanExecutor` path and reaches
  `delivery_ready` with one governed Tool call. Replay assertions bind the
  exact plan revision/hash, Skill/catalog versions, ScopeGrant/runtime,
  budget, invocation fingerprint, policy proof, Evidence provenance and
  Evidence-owned citation identity. Authorization and stale-version failures
  prove zero Tool calls. Full-suite results are recorded in the dated P3
  prerequisite gate report rather than inferred from focused tests.
- Roll back by setting both P3 flags to `false` and restarting the API. This
  only disables new construction/projection; no stored data or existing chat
  behavior is changed.
