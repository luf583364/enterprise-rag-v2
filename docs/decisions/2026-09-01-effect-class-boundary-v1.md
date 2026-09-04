# Effect Class Boundary V1

- Status: Accepted
- Date: 2026-09-01
- Decision owner: repository owner
- Source review: `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md` (`D-09`)

## Context

The first Skill Runtime contracts are deliberately limited to built-in
`E0_READ_ONLY` declarations. A write-capable Skill would affect user, shared, or
external state and cannot safely reuse the read-only rollout assumptions.

## Decision

1. `E0_READ_ONLY` is the only Effect Class eligible for future autonomous Skill
   execution, and only after the separately approved ExecutionPlan/PlanExecutor
   runtime path, ScopeGrant, evidence, and rollout gates are complete.
2. `E1_REVERSIBLE_USER_WRITE` remains deferred. It requires an explicit user
   request, exact ownership semantics, idempotency, durable effect recording,
   bounded server-side compensation, audit, and rollback before execution.
3. `E2_SHARED_OR_EXTERNAL_WRITE` remains deferred. It additionally requires an
   exact effect preview and one-shot, fail-closed approval bound to the actor,
   plan hash, scope, target summary, idempotency key, expiry, and current policy.
4. `E3_PRIVILEGED_OR_IRREVERSIBLE` is prohibited from model autonomy. It cannot
   be enabled by a Skill manifest, approval receipt, feature flag, or fallback;
   any future human-operated process requires a separate owner-approved design.
5. Approval never supplies missing authority or expands ScopeGrant. All effect
   classes retain the existing ExecutionPlan/PlanExecutor and control-plane
   boundaries; no UI, agent, or provider may execute an effect directly.

## Consequences

- Current contracts remain E0-only and do not create a latent write path.
- P4 is blocked until Approval Receipt, Durable Effect, Outbox/Inbox, idempotency,
  compensation, reconciliation, audit, and rollback contracts are complete.
- Business Todo and Durable Objective work remain subject to their independent
  accepted deferrals and cannot be used to introduce E1/E2 behavior early.

## Verification

- Contract tests must reject non-E0 manifests until a later owner-approved effect
  release intentionally expands the type boundary.
- Before E1/E2 traffic, tests must cover approval binding/replay/expiry, ownership,
  authorization, ambiguous timeout, duplicate delivery, cancellation, recovery,
  compensation, audit, and disabled rollback.
- E3 must remain rejected from every model-driven execution path.

## References

- `apps/api/app/domain/skill_runtime/manifest.py`
- `docs/decisions/2026-09-01-business-todo-deferred-e1-capability-v1.md`
- `docs/decisions/2026-09-01-durable-objective-deferred-until-job-foundation-v1.md`
- `docs/decisions/2026-09-01-skill-execution-plan-entry-v1.md`
