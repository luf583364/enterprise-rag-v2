# Initial Enterprise Skill Scope: E0 Read-Only V1

- Status: Accepted
- Date: 2026-09-01
- Decision owner: repository owner
- Source review: `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md` (`D-04`)

## Context

The first production-facing Skill slice needs to demonstrate governed discovery,
selection, validation, execution planning, evidence handling, and safe progress
without introducing irreversible business effects or durable task scheduling.

The current runtime already has mature controls for request-scoped, read-only
knowledge retrieval and governed data operations. General write approval,
idempotent effects, outbox/inbox, compensation, durable workers, formal tenant
authority, and third-party Skill supply-chain governance are not complete.

## Decision

1. The first Enterprise Skill release is limited to curated, repository-owned,
   built-in `E0_READ_ONLY` Skills.
2. An E0 Skill may only perform operations already authorized by the actor and
   ScopeGrant, such as knowledge retrieval, controlled business lookup,
   approved descriptive analysis, or a request that remains governed by the
   existing Evidence, Analysis, and Delivery boundaries.
3. The first release excludes all business/external writes, user-created or
   third-party Skill installation, runtime code loading, arbitrary shell/network
   use, cross-session durable objectives, and multi-tenant SaaS claims.
4. An E0 Skill must not mutate a knowledge base, data source, role/grant,
   release, task record, connector configuration, or any external system.
5. The release remains default-off and subject to the later accepted execution,
   rollout, and test gates; E0 does not mean “uncontrolled” or “always enabled.”

## Consequences

- The first usable result is a safe autonomous read-only assistant, not a
  general-purpose operations bot.
- No approval UI, idempotency/outbox, compensation, durable scheduler, or
  third-party marketplace is needed in this initial implementation batch.
- Subsequent E1/E2 effects and durable objectives require separate owner
  decisions and contracts; they cannot be smuggled in as E0 behavior.

## Verification

- Catalog validation rejects any Skill whose declared effect class is not E0.
- Runtime tests confirm E0 selections produce no mutation-capable adapter,
  database write, external request, grant/release update, or task-state write.
- Disabled-path tests prove the existing query behavior remains unchanged when
  the future E0 Skill feature boundary is off.

## References

- `docs/plans/2026-09-01-dsh-inspired-enterprise-skill-runtime-design.md`
- `docs/decisions/2026-09-01-model-proposes-server-validates-skill-selection-v1.md`
- `docs/decisions/2026-08-20-governed-capability-mainline-v1.md`
- `docs/decisions/2026-08-21-governed-delivery-effects-v3.md`
