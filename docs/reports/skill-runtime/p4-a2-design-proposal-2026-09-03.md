# P4-A2 Durable Effect Store Design Gate

- Date: 2026-09-03
- Status: `PROPOSED / OWNER_REVIEW_REQUIRED / NOT IMPLEMENTED`
- Runtime traffic: none

## Outcome

P4-A1's repository gate is green. P4-A2 now has a reviewable ADR, internal
contract proposal and staged implementation plan. No DTO, ORM row, Alembic
revision, Store, feature flag, route, Tool, provider or worker was added.

The proposal selects one independent governed-Effect persistence aggregate in
the existing application database. One short transaction will eventually bind
the encrypted authority artifacts, HMAC idempotency identity, optional one-shot
receipt, `prepared` record, non-executable Outbox reference and safe audit.

## Key Boundaries

- Existing `observability_outbox` is not broadened or reused for Effect commands.
- Outbox is a durable acceptance fact, not a scheduler or retry queue.
- P4-A2 persists only `prepared`; all later transitions remain P4-A3.
- Plaintext idempotency keys and business/provider parameters are prohibited.
- No dispatch after ScopeGrant expiry is authorized by this proposal.
- The next Alembic revision is allocated only after Owner acceptance and a
  stable-head check.
- Downgrade refuses once Effect history exists.

## Verification Evidence

- Analysis handoff focused regression: 5 passed.
- P4-A1 + Analysis handoff final focused regression: 17 passed.
- Configuration synchronization subset: 11 passed.
- Stable-tree backend full suite: completed at 100%, exit code 0.
- Ruff on affected Python files: passed.
- `git diff --check`: passed.

## Owner Gate

Implementation must not start until the Owner accepts or amends:

1. six-table aggregate and separate Effect Outbox;
2. AES-256-GCM artifacts and purpose/version-bound idempotency HMAC;
3. `prepared`-only P4-A2 lifecycle;
4. indefinite retention/no GC during P4-A2;
5. fail-closed dispatch after grant expiry until a P4-B decision;
6. empty-only downgrade and no deletion rollback.

Acceptance of this design authorizes only P4-A2 contract/migration/Store work.
It does not authorize P4-A3, P4-B or real E1/E2 traffic.
