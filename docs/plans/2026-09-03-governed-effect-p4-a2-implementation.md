# P4-A2 Governed Effect Persistence — Implementation Plan

> Status: proposed plan; do not execute until the Owner accepts the P4-A2 ADR.

**Goal:** add a durable, atomic and runtime-inert acceptance store for P4-A1
Effect artifacts, idempotency and one-shot approval consumption.

**Architecture:** one additive migration and one Store behind an internal
protocol. The Store writes an encrypted artifact, command binding, prepared
record, non-executable Outbox and safe audit in one transaction. It never calls
a Tool or provider and adds no worker.

## Batch A2.0 — Owner gate

1. Review and accept or amend:
   `docs/decisions/2026-09-03-governed-effect-durable-store-p4-a2-proposed-v1.md`.
2. Freeze the internal DTO names and stable reason codes in
   `docs/api/governed_effect_persistence_v1_proposal.md`.
3. Confirm that indefinite retention/no GC is the safe P4-A2 default and that
   dispatch after ScopeGrant expiry remains prohibited until P4-B decides it.
4. Re-read the current Alembic head after all concurrent work lands.

Gate: no code or schema work before explicit Owner acceptance.

## Batch A2.1 — Contracts and cryptographic seams

Files:

- create `apps/api/app/domain/agent_run/governed_effect_persistence.py`;
- create `apps/api/app/tests/test_governed_effect_persistence_contract_v1.py`.

Steps:

1. Write red tests for frozen/extra-forbid models, exact refs, E1/E2 approval
   shape, admission binding, timestamp bounds, hash sealing and stable codes.
2. Add the proposed DTOs and an internal Store protocol only.
3. Add purpose-separated encryption/HMAC protocols; do not copy Replay's key
   name or expose plaintext values.
4. Run focused tests and Ruff.

Gate: pure contracts only; source test forbids application runtime, Tool,
network, filesystem and provider imports.

## Batch A2.2 — Additive migration and ORM mapping

Files:

- create the next available `apps/api/alembic/versions/*_governed_effect_store.py`;
- update `apps/api/app/infrastructure/persistence/tables.py`;
- update the schema head in `apps/api/app/infrastructure/persistence/db.py`;
- create `apps/api/app/tests/test_governed_effect_store_migration.py`.

Steps:

1. Write migration tests first: previous-head upgrade, table/column/index/FK/
   CHECK inspection, empty downgrade, re-upgrade and downgrade refusal with
   Effect history.
2. Add six tables from the ADR with `ON DELETE RESTRICT`, exact uniqueness and
   no plaintext parameter/idempotency columns.
3. Add create-all parity tests for ephemeral SQLite.
4. Verify migration failure rolls back without a partial schema.

Gate: migration tests green on SQLite; no data backfill and no runtime wiring.

## Batch A2.3 — SQLite Store TDD

Files:

- create `apps/api/app/infrastructure/persistence/sqlite_governed_effect_store.py`;
- create `apps/api/app/tests/test_sqlite_governed_effect_store.py`.

Steps:

1. Test first acceptance commits all required rows.
2. Test same-key/same-closure replay returns the identical snapshot and creates
   no duplicate record, Outbox or success audit.
3. Test same-key/different-closure conflict and cross-Effect receipt replay.
4. Test concurrent calls with separate sessions; use `BEGIN IMMEDIATE`, reread
   after `IntegrityError`, and classify deterministically.
5. Inject failure after each staged insert and prove transaction rollback leaves
   zero accepted rows.
6. Test AES-GCM/AAD/ciphertext/hash/key-version tampering and HMAC key absence.
7. Test restart readback and exact contract reconstruction.
8. Test Inbox first insert/replay/binding mismatch without lifecycle mutation.
9. Test audit payload allowlist and absence of plaintext keys/parameters.

Gate: all focused persistence, migration, security and concurrency tests green.

## Batch A2.4 — Repository regression and documentation

1. Run P4-A1/P4-A2, PlanValidator, PlanExecutor, Skill Runtime, Evidence and
   Analysis/Delivery affected regressions.
2. Run configuration synchronization tests; no P4 flag should exist because
   runtime remains inert.
3. Run backend full `pytest`, affected evaluation and `ruff`.
4. Update the ADR/API/operating guide with exact implemented versus deferred
   status and a dated gate report.

Gate: Owner reviews results. Do not enter P4-A3 or P4-B automatically.

## Rollback

- Before any rows exist: downgrade the additive migration to its previous head.
- After any row exists: downgrade refuses. Keep the inert schema and remove or
  disable only future runtime wiring.
- No rollback path may delete Effect, approval, Outbox, Inbox or audit history.

## Explicit Non-goals

- no chat/API/SSE/UI;
- no Tool/provider call;
- no Outbox worker, retryer or scheduler;
- no status transition beyond `prepared`;
- no compensation/reconciliation or persistent AgentRun checkpoint;
- no P3.5, LangGraph or DSH Runtime;
- no Skill manifest expansion and no real E1/E2 action.
