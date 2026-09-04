# Governed Effect Foundation P4-A V1

- Status: Accepted for P4-A foundation only
- Date: 2026-09-03
- Decision owner: repository owner
- Runtime status: contract-only, no effect traffic

## Context

P3 has established one controlled read-only route:
`Skill -> ExecutionPlan -> PlanValidator -> PlanExecutor -> Evidence -> Analysis -> Delivery`.
P3.5 remains deferred because no real systemic Bad Case currently proves that a
read-only PlanAmendment is required. P4 may start independently, but accepted
D-09 blocks E1/E2 traffic until approval, durable effect, idempotency,
Outbox/Inbox, compensation, reconciliation, audit and rollback controls exist.

The owner approved starting P4-A as a governance foundation. The owner has not
yet selected a concrete write capability or approved Todo ownership, lifecycle,
retention or compensation semantics. P4-A therefore must be useful without
inventing those semantics or creating a latent write path.

## Decision

1. P4-A is split into explicit sub-gates:
   - **P4-A1**: immutable Effect Intent, target, approval and durable-record
     contracts plus a pure fail-closed admission validator;
   - **P4-A2**: durable stores, database uniqueness and transactional
     Outbox/Inbox, requiring a separately reviewed Alembic migration;
   - **P4-A3**: compensation/reconciliation services, audit projections and
     operational runbooks, still without enabling a business capability.
2. This batch implements P4-A1 only. It adds no API route, database model,
   migration, Tool, provider, scheduler, retryer, SSE event, chat integration or
   feature-flagged runtime selection.
3. An Effect Intent is a sealed, versioned authorization closure over the exact
   request, ExecutionPlan revision/hash, ScopeGrant, runtime lineage, operation
   manifest, target binding, parameter hash, idempotency key and expiry.
4. The contract supports only `E1_REVERSIBLE_USER_WRITE` and
   `E2_SHARED_OR_EXTERNAL_WRITE`. E3 is unrepresentable and is also rejected by
   stable admission reason code. Existing Skill manifests remain E0-only.
5. E1 target ownership must match the requesting actor. E2 must bind a one-shot
   approval receipt to the exact intent, request, plan, ScopeGrant, target,
   parameter hash, idempotency key, policy, approver and expiry. Approval does
   not add authority and cannot repair a missing or mismatched ScopeGrant.
6. Admission is a pure decision. It checks current request/plan/grant/runtime
   refs, exact versions, time bounds, target ownership, budget reservation,
   idempotency binding and approval replay state. Any failed check returns one
   stable reason code and the caller must perform zero Tool calls.
7. Durable Effect records in P4-A1 are descriptive contracts only. They do not
   imply that persistence, dispatch, recovery, compensation or reconciliation
   is implemented. `outcome_unknown` is explicit; ambiguous writes must never
   be blindly retried.
8. `PlanExecutor` remains the only future execution entry. Before P4-B traffic,
   an approved write node must be part of a validated ExecutionPlan and the
   Effect admission gate must run inside that existing execution boundary.

## Macro/Micro Boundary

- FiveLayerRuntime/AgentRunState owns lifecycle and layer transitions.
- ExecutionPlan/PlanValidator/PlanExecutor owns the capability DAG and budget.
- Governed Effect admission is an Execution control, not another scheduler.
- Evidence owns normalized outcome evidence and sufficiency.
- Analysis owns evidence-bound interpretation.
- Delivery owns presentation and never performs an Effect.

P4-A does not put approval UI, delivery rendering, arbitrary model calls,
cross-layer state, compensation workflows or reconciliation scheduling inside
ExecutionPlan.

## Alternatives Considered

### Persistence-first

Rejected for this batch. It would force database schema and operational choices
before the immutable authority closure and idempotency semantics are reviewable.

### Todo-first

Rejected until the owner defines Todo ownership, lifecycle, retention,
approval, compensation and recovery semantics. AgentRun task progress remains a
read-only projection and is not a business Todo.

### Generic provider command envelope

Rejected. Arbitrary payloads, URLs, SQL, credentials, Tool names or provider
commands would create an alternate execution surface and weaken capability
allowlisting.

## Consequences

### Positive

- P4 can advance without depending on P3.5 or enabling writes.
- Approval and effect artifacts have exact hashes and auditable lineage before
  persistence is designed.
- E3, stale policy, expired authority, approval replay, idempotency conflict and
  missing budget fail closed with stable codes.

### Negative

- No user-visible feature or real write is delivered by P4-A1.
- Replay protection is evaluated from caller-supplied trusted store state until
  P4-A2 provides durable atomic consumption.
- Durable effect state transitions cannot be claimed crash-safe yet.

## Rollback

P4-A1 is inert. Rollback is removal of the unreferenced contract module and its
tests/docs. Existing E0 manifests, runtime factories, routes, logs, SSE and
five-layer behavior remain unchanged. No feature flag is added because no
runtime capability is wired; the first runtime integration must add a complete
default-off `FF_V2_*` switch and synchronized configuration.

## Exit Gate

P4-A1 is complete only when contract tests prove strict/frozen/hash-sealed
models, exact version binding, E1 ownership, E2 approval, expiry/replay,
idempotency, budget and stable denial codes, while source-boundary tests prove
there is no Tool, database, filesystem, network or alternate executor access.

P4-A as a whole remains incomplete until P4-A2 and P4-A3 are separately
approved and implemented. P4-B cannot start until the owner approves one
concrete E1 capability and all D-09 prerequisites are green.

The follow-on P4-A2 design is proposed, not accepted or implemented, in
`docs/decisions/2026-09-03-governed-effect-durable-store-p4-a2-proposed-v1.md`.

## References

- `docs/decisions/2026-09-01-effect-class-boundary-v1.md`
- `docs/decisions/2026-09-01-business-todo-deferred-e1-capability-v1.md`
- `docs/decisions/2026-09-01-skill-execution-plan-entry-v1.md`
- `docs/api/governed_effect_foundation_v1.md`
