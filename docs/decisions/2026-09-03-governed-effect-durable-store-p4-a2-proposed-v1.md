# Governed Effect Durable Store P4-A2 V1

- Status: Proposed — Owner review required before schema or Store implementation
- Date: 2026-09-03
- Decision owner: repository owner
- Runtime status: design only; no Effect traffic

## Context

P4-A1 supplies immutable Effect Intent, Approval Request/Receipt, Durable Effect
Record and admission-decision contracts. It is intentionally process-local and
cannot arbitrate concurrent idempotency or one-shot approval use. D-09 therefore
still blocks every E1/E2 business operation.

P4-A2 must make the acceptance facts durable without creating a second
executor. It must also remain useful before a concrete Todo or provider action
is selected. P3.5, write-capable Skill manifests, approval UI, provider calls,
background recovery and cross-session resume remain out of scope.

The repository already has `observability_outbox`, but that table is restricted
to audit, release and trace-export delivery. Its Store opens and commits its own
transaction. Reusing it for Effect commands would broaden an unrelated contract
and prevent atomic commit with Effect, idempotency and approval-consumption
facts.

## Decision Proposal

### 1. One acceptance transaction, no execution

P4-A2 introduces one internal `prepare_once` persistence boundary. Before the
transaction, the caller must revalidate the P4-A1 contracts and obtain an
`EffectAdmissionDecisionV1(decision="admitted")` against the current exact
RequestRef, PlanRef, ScopeGrantRef, RuntimeLineageRef and reserved existing
PlanExecutor budget.

The Store then performs one short transaction:

1. validate sealed hashes and exact refs again;
2. compute a purpose/version-bound HMAC of the idempotency key in memory;
3. detect replay or conflict from the durable binding;
4. store the encrypted recovery artifacts;
5. bind the idempotency digest to the exact intent/admission fingerprint;
6. consume an E2 receipt by inserting its unique binding;
7. append the `prepared` Durable Effect record;
8. append one non-executable pending Effect Outbox record;
9. append one safe audit event;
10. commit all rows or none.

No Tool, model, SQL supplied by a model, provider, filesystem or network call is
allowed inside this transaction. A committed `prepared` row means only that an
exact command was durably accepted. It does not mean the business effect ran.

### 2. Separate Effect persistence aggregate

Use six additive tables, all under the existing application database and
`SessionFactory`:

| Table | Purpose |
| --- | --- |
| `governed_effect_artifacts` | Authenticated-encrypted P4-A artifacts and their exact schema/id/revision/hash metadata. |
| `governed_effect_commands` | One durable acceptance root, idempotency binding and optional one-shot receipt consumption. |
| `governed_effect_records` | Append-only `DurableEffectRecordV1` revisions. P4-A2 writes only revision 1 / `prepared`. |
| `governed_effect_outbox` | One pending dispatch authorization reference per accepted Effect; no Tool name or provider payload. |
| `governed_effect_inbox` | Deduplicated, hash-only external observations for later P4-A3/P4-B use. |
| `governed_effect_audit_events` | Append-only safe control-plane events for prepare/replay/conflict/integrity outcomes. |

This is not a new Agent Loop, DAG, scheduler or retry queue. P4-A2 exposes no
polling worker and no `pending()` execution API. A later P4-B adapter may read
one exact Outbox record only while executing its already-validated node through
the existing PlanExecutor. Retry and timeout budgets remain PlanExecutor-owned.

### 3. Data minimization and cryptographic boundary

- Plaintext idempotency keys are never persisted or logged. Persist
  `HMAC-SHA-256(key_version, namespace + supplied_key)` and the key version.
- The full Intent/Approval artifacts are encrypted with AES-256-GCM using a
  dedicated Effect key purpose. Do not reuse the Restricted Replay key name,
  retention policy or access API.
- AAD binds table kind, schema, artifact id/revision/hash, request id, actor,
  PlanRef hash, ScopeGrant hash, runtime-lineage hash, key version and creation
  time. Nonce+ciphertext receive a separate SHA-256 integrity hash.
- Queryable columns contain only exact refs/hashes, status, safe reason codes
  and bounded timestamps. No raw business parameters, URLs, SQL, credentials,
  filesystem paths, model prompts, Tool names or provider payloads are stored.
- P4-A2 has no generic parameter capsule. P4-B must introduce one
  owner-approved, operation-specific typed parameter artifact before any
  dispatch can be enabled.

### 4. Database invariants

The migration must enforce, at minimum:

- primary or unique key on `(artifact_id, schema_version, revision)` and unique
  artifact content hash;
- unique Effect command identity and admission fingerprint;
- unique `(workspace, actor_id, operation_id, idempotency_key_version,
  idempotency_key_digest)`;
- unique non-null approval receipt identity across Effect commands;
- unique `(effect_record_id, revision)` and exact revision 1 for P4-A2 prepare;
- unique Outbox dispatch fingerprint and at most one P4-A2 Outbox row per Effect;
- unique Inbox observation fingerprint;
- `CHECK` constraints for exact hash lengths, allowed statuses, non-negative
  attempts and ordered aware timestamp text;
- `FOREIGN KEY ... ON DELETE RESTRICT` throughout; no cascading deletion of
  approval, Effect, Outbox, Inbox or audit facts.

SQLite uses `BEGIN IMMEDIATE` for the short acceptance transaction. A future
PostgreSQL adapter may use row locks, but P4-A2 does not introduce `SKIP LOCKED`
or queue claiming because no dispatcher is in scope.

### 5. Idempotency and receipt arbitration

- First use of a key inserts the command binding and optional receipt identity.
- Same namespace/key + same intent hash + same admission fingerprint returns
  the existing prepared result without adding records, Outbox rows or audits
  that claim a second execution.
- Same namespace/key + different closure returns
  `EFFECT_IDEMPOTENCY_CONFLICT` and rolls back.
- A receipt already bound to another Effect returns
  `EFFECT_APPROVAL_REPLAYED` and rolls back.
- A database uniqueness race is reread and classified into replay or conflict;
  it is never treated as permission to perform another action.

### 6. Lifecycle boundary

P4-A2 persists only `prepared`. It does not implement `dispatching`, terminal,
compensation or reconciliation transitions. Those transitions, crash windows
and ambiguous-timeout handling belong to P4-A3 and require a separate accepted
state-transition table and operational runbook.

An Outbox row in P4-A2 is therefore an acceptance fact, not an autonomous work
item. Grant expiry after preparation does not authorize dispatch. The first
P4-B capability must define whether an exact sealed command may continue after
expiry; until then dispatch fails closed.

### 7. Migration and rollback

- Allocate the next available Alembic revision only after this ADR is accepted
  and the then-current head is stable; do not assume `0036` while the worktree
  is receiving concurrent changes.
- The revision is additive and must support upgrade, empty downgrade and
  re-upgrade tests.
- Downgrade must refuse when any governed Effect row exists. Operational
  rollback is the future runtime feature flag, not deletion of audit history.
- Schema-only P4-A2 remains runtime-inert and therefore adds no feature flag.
  The first route/factory/PlanExecutor integration must add a complete
  default-off `FF_V2_*` flag and all configuration mirrors.

## Alternatives Considered

### Reuse `observability_outbox`

Rejected. Its kinds, payload and independent-commit behavior do not provide the
Effect acceptance transaction or one-shot receipt constraint.

### One mutable Effect row

Rejected. Mutating receipt consumption and lifecycle in place weakens sealed
history and makes concurrent replay harder to audit. P4-A2 uses one immutable
acceptance root plus append-only records.

### Store plaintext JSON and idempotency keys

Rejected. Restart recovery does not justify exposing authority closures or
stable user-supplied keys in database dumps and logs.

### Add a background Outbox worker now

Rejected. It would create another execution/retry entry before a business
operation, compensation semantics and PlanExecutor integration are approved.

## Security and Failure Semantics

- Missing key, unknown key version, invalid AAD, hash/ref mismatch, expired
  admission closure, uniqueness ambiguity or database error fails closed.
- A failed prepare transaction leaves zero command, consumption, record,
  Outbox and success-audit rows.
- Audit failure is transaction failure; success cannot be returned without its
  safe audit fact.
- Reads require an internal capability and actor/request projection. P4-A2 adds
  no HTTP API or general list endpoint.
- Error text never contains plaintext idempotency keys, encrypted payloads,
  business parameters or provider responses.

## Acceptance Gate

Implementation may begin only after Owner acceptance of this proposal. P4-A2
is green only when migration/store tests prove atomicity, concurrent replay,
receipt one-shot use, HMAC/encryption integrity, restart readback, zero-row
rollback, safe audit, empty downgrade/re-upgrade and no runtime/tool boundary.

P4-A2 green still does not authorize P4-A3, P4-B, Skill E1/E2 manifests or real
write traffic.

## References

- `docs/decisions/2026-09-01-effect-class-boundary-v1.md`
- `docs/decisions/2026-09-03-governed-effect-foundation-p4-a-v1.md`
- `docs/api/governed_effect_foundation_v1.md`
- `docs/decisions/2026-07-20-restricted-replay-v1.md`
- `apps/api/app/infrastructure/observability/outbox.py`
