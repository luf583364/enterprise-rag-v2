# Business Todo Deferred to an E1 Capability V1

- Status: Accepted
- Date: 2026-09-01
- Decision owner: repository owner
- Source review: `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md` (`D-07`)

## Context

Agent task progress and a user-owned business Todo have different semantics.
Progress is derived from an execution run and cannot be edited. A business Todo
creates, changes, completes, assigns, or exposes business records, which is a
write effect with ownership, lifecycle, and audit requirements.

## Decision

1. The current Skill Runtime scope does not include personal or business Todo
   creation, mutation, completion, assignment, or synchronization.
2. A future business Todo is an independent `E1` reversible-write Capability. It
   must not be represented by `AgentRunState`, `ExecutionPlan` nodes, or the
   read-only Task Progress projection.
3. Before any business Todo implementation, the owner must approve its domain
   semantics, actor/record ownership, effect policy, approval requirement,
   idempotency, audit events, rollback/compensation, retention, and recovery
   behavior.
4. A future Todo Capability may execute only through the accepted controlled
   ExecutionPlan/PlanExecutor path after E1 effect prerequisites are complete.
   It cannot use a UI action, Skill text, or agent memory as an authorization
   substitute.

## Consequences

- The first Skill Runtime release remains limited to curated `E0_READ_ONLY`
  behavior and does not acquire a hidden write path.
- D-06 progress stays trustworthy because it cannot be confused with or mutate
  a business workflow record.
- Data model, API, frontend, database migration, approval flow, feature flag,
  and connector work are explicitly deferred rather than implicitly created.

## Verification

- No current route, Tool, Skill manifest, or progress projection exposes a
  business-Todo write operation.
- Any future E1 Todo proposal must ship its typed contracts, authorization and
  approval tests, idempotency/retry tests, audit/recovery tests, and an explicit
  disabled rollback path before traffic is enabled.

## References

- `docs/decisions/2026-09-01-agent-run-task-progress-projection-v1.md`
- `docs/decisions/2026-09-01-skill-execution-plan-entry-v1.md`
- `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md`
