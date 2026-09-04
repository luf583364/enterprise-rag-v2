# Governed Effect Persistence V1 — P4-A2 Contract Proposal

Status: Proposed. No DTO, Store, migration, route or runtime integration is
implemented by this document.

## Boundary

This contract is an internal Execution-layer persistence boundary. It consumes
only already-sealed P4-A1 artifacts and records durable acceptance. It cannot
invoke a Capability or Tool, select a Skill, broaden ScopeGrant, schedule work,
retry a provider, create Evidence, perform Analysis or render Delivery.

## Proposed Contracts

All contracts use the repository frozen `ContractModel` with `extra=forbid`,
aware timestamps and exact versioned refs. No field accepts `latest`.

### EffectPrepareRequestV1

- `schema_version = governed-effect-prepare-request.v1`
- `prepare_request_id`
- `effect_intent: GovernedEffectIntentV1`
- `admission_decision: EffectAdmissionDecisionV1`
- optional `approval_request: EffectApprovalRequestV1`
- optional `approval_receipt: EffectApprovalReceiptV1`
- `current_request_ref`
- `current_plan_ref`
- `current_scope_grant_ref`
- `current_runtime_lineage_ref`
- `budget_reservation_ref` with exact id/revision/hash
- `prepared_at`

The request hash seals all fields. For E2, both approval artifacts are required.
For E1, neither is accepted. The admission decision must be `admitted`, must
reference the exact intent and its fingerprint must recompute from the same
current closure.

### PreparedEffectSnapshotV1

- `schema_version = prepared-effect-snapshot.v1`
- `effect_command_id`
- exact Intent and optional Receipt refs
- `effect_record_ref`
- `effect_outbox_ref`
- `request_ref`, `plan_ref`, `scope_grant_ref`, `runtime_lineage_ref`
- `effect_class`, exact `operation_ref` and target snapshot hash
- `admission_fingerprint`
- `status = prepared`
- `prepared_at`
- `snapshot_hash`

It contains no plaintext idempotency key, business parameters, Tool name or
provider payload.

### EffectPrepareResultV1

- `schema_version = governed-effect-prepare-result.v1`
- `outcome: prepared | replayed | denied`
- `reason_code`
- optional `snapshot`
- `evaluated_at`
- `result_hash`

`prepared` and `replayed` return the same snapshot for the same closure. A
denied result contains no durable Effect refs.

### EffectOutboxRecordV1

- `schema_version = governed-effect-outbox.v1`
- `outbox_id`, `revision = 1`
- exact Effect command, Intent and `prepared` record refs
- exact operation-manifest ref
- `dispatch_fingerprint`
- `status = pending`
- `created_at`
- `content_hash`

This record is intentionally non-executable in P4-A2. It contains no callable,
Tool ID, URL, SQL, arbitrary parameters, retry policy or lease. A P4-B
operation-specific adapter must be approved before a PlanExecutor node may
consume it.

### EffectInboxObservationV1

- `schema_version = governed-effect-inbox-observation.v1`
- `observation_id`, `revision = 1`
- exact Effect command/Intent refs
- `source_system_ref` as an exact approved artifact ref
- `provider_correlation_hash`
- `observation_kind: accepted | rejected | succeeded | failed | unknown`
- `observation_hash`
- `observed_at`, `received_at`
- `content_hash`

Only hashes and safe status are admitted. Provider bodies, credentials and raw
errors are excluded. Duplicate `observation_hash` is an idempotent replay, not
a second lifecycle transition. No Inbox observation is converted into Evidence
until a later typed P4-B normalizer is approved.

### EffectPersistenceAuditEventV1

- `schema_version = governed-effect-persistence-audit.v1`
- `audit_event_id`
- `event_kind: prepare_started | prepared | replayed | denied | integrity_failed`
- request/trace/actor refs
- optional Effect command/Intent/Receipt refs
- safe `reason_code`
- `occurred_at`
- `event_hash`

Audit payloads contain no secrets, plaintext idempotency keys, parameters or
provider content.

## Store Protocol

The proposed `GovernedEffectStoreV1` exposes only:

```python
prepare_once(request: EffectPrepareRequestV1) -> EffectPrepareResultV1
get_prepared(effect_command_id: str, *, expected_snapshot_hash: str) -> PreparedEffectSnapshotV1
record_inbox_once(observation: EffectInboxObservationV1) -> InboxRecordResultV1
```

There is deliberately no `execute`, `dispatch`, `retry`, `drain`, `poll`,
`schedule`, `compensate`, `reconcile`, arbitrary query or list-all method.

## Stable Persistence Reason Codes

| Code | Outcome |
| --- | --- |
| `EFFECT_PREPARED` | First atomic acceptance committed. |
| `EFFECT_PREPARE_REPLAYED` | Same durable idempotency closure returned. |
| `EFFECT_IDEMPOTENCY_CONFLICT` | Same key namespace is bound to another closure. |
| `EFFECT_APPROVAL_REPLAYED` | One-shot receipt is bound to another Effect. |
| `EFFECT_PREPARE_CONTRACT_INVALID` | Strict request/artifact validation failed. |
| `EFFECT_PREPARE_ADMISSION_MISMATCH` | Admission decision does not bind the current closure. |
| `EFFECT_PREPARE_AUTHORITY_EXPIRED` | Intent or ScopeGrant expired before commit. |
| `EFFECT_PERSISTENCE_INTEGRITY_FAILED` | Ref/hash/AAD/ciphertext validation failed. |
| `EFFECT_PERSISTENCE_CONCURRENCY_CONFLICT` | A uniqueness race could not classify as replay/conflict. |
| `EFFECT_PERSISTENCE_UNAVAILABLE` | Transaction could not complete. |
| `EFFECT_INBOX_RECORDED` | First safe observation committed. |
| `EFFECT_INBOX_REPLAYED` | The same observation hash already exists. |
| `EFFECT_INBOX_BINDING_MISMATCH` | Observation does not bind the exact Effect. |

Validation failure before or during prepare produces zero Tool/provider calls
and no partial success rows. Database exceptions are mapped to stable codes;
raw SQL/driver text is not returned.

## Cryptographic Indexing

The Store, never the caller, computes:

```text
namespace = schema_version | workspace | actor_id | operation_id
idempotency_digest = HMAC-SHA-256(secret identified by key_version, namespace | key)
```

The exact intent hash and admission fingerprint determine replay versus
conflict. Rotation retains the key-version column; old bindings remain
comparable only while their key version is available. Missing keys fail closed.

## Deferred

- ORM rows and Alembic revision;
- concrete Store and encryption implementation;
- Outbox consumption and lifecycle transitions after `prepared`;
- provider adapters, Tool registration and operation-specific parameters;
- retry, compensation, reconciliation and cross-process resume;
- HTTP/SSE/UI surfaces and runtime feature flag;
- E1/E2 Skill manifests and all real write traffic.
