# Governed Delivery Effects V3

- Status: Accepted
- Date: 2026-08-21
- Type: implementation clarification
- Parent decision: `2026-08-21-sales-logistics-analytics-five-layer-primary-v1.md`
- State clarification: `2026-08-21-governed-analytics-agent-run-state-v3.md`

## Context

`AgentRunStateV3` requires `persist_delivery -> emit_delivery -> completed`, but
the two effect refs previously had no published artifact schemas.  Treating an
untyped database row ID or transport acknowledgement as the ref would lose the
request, authorization, runtime, and exact upstream artifact closure.  Copying
the report, Answer View, facts, tables, or citations into a second effect DTO
would create a second presentation or citation truth.

This clarification publishes effect receipts only.  It does not connect a
ReportService, database, outbox, Chat endpoint, SSE stream, container, runtime
node, or feature flag.

## Decision

Publish two immutable, self-verifying artifacts:

```text
persisted-delivery-receipt.v1
delivery-emission.v1
```

Both artifacts contain only exact request, ScopeGrant, runtime-lineage, and
upstream artifact refs plus a fixed port contract, idempotency input closure,
typed effect timestamps, and canonical hashes.  They never embed facts,
numbers, tables, report blocks, Answer View content, or citations.

The persisted receipt closes over one `report-snapshot.v2` ref and the fixed
`report-snapshot-store.v1` port contract.  The emission closes over the same
Report Snapshot, one `answer-view-model.v2` ref, the exact persisted receipt
ref, and the fixed `answer-view-event.v1` port contract.  Emission construction
derives request, scope, runtime, report, and persistence lineage from the
resolved persisted receipt; callers cannot supply a parallel lineage.

Each artifact has two hashes:

- `closure_hash` identifies the stable effect input.  It excludes the receipt
  ID, idempotency key, and effect completion time.  The emission closure does
  include the exact persisted receipt ref and its `persisted_at` value.
- `content_hash` covers the complete artifact payload, including artifact ID,
  revision, idempotency key, and typed result timestamps.

Artifact revision is fixed at `1`.  Effects are immutable outcomes; a retry
returns the same artifact and does not revise it in place.

## State and resolver boundary

`AgentRunStateV3` and `AgentRunStatePatchV3` accept only the published schemas:

```text
persisted_delivery_ref -> persisted-delivery-receipt.v1
emission_ref           -> delivery-emission.v1
```

The authoritative governed artifact registry assigns these stages:

| Artifact | Producer | Consumer |
|---|---|---|
| persisted Delivery receipt | `persist_delivery` | `emit_delivery` |
| Delivery emission | `emit_delivery` | `emit_delivery` |

The codec checks that the artifact's request, ScopeGrant, and runtime lineage
equal the orchestrator-bound resolver context.  Cross-request, cross-scope, or
cross-runtime writes fail before a ref can be patched into state.  Nodes remain
artifact-first and patch-second.

## Idempotency and completion semantics

The future persistence and emission ports must provide at-least-once delivery
with exact idempotency:

1. Atomically bind an `idempotency_key` to one `closure_hash`.
2. A first key/closure executes the effect and stores its sealed receipt.
3. The same key and closure returns the exact stored receipt without repeating
   the logical effect.
4. The same key with a different closure fails closed as an idempotency
   conflict.  It must not overwrite the first result.
5. Only after the sealed artifact is durable may the node patch AgentRun state.

For this state machine, `completed` means that the governed emission port has
idempotently accepted the exact emission.  It does **not** mean that a TCP
client, browser tab, SSE subscriber, or human recipient acknowledged receipt.
Transport disconnect and client replay are downstream projection concerns and
must reuse the same emission identity rather than manufacture another fact or
citation mapping.

## Failure and authorization semantics

- Wrong dependency schema, canonical hash, request/scope/runtime binding, or
  effect time outside the ScopeGrant validity fails closed.
- Emission cannot predate the persisted effect.
- A failed or timed-out port call does not create a success artifact or advance
  state.  A retry uses the same idempotency key and closure.
- No failure falls back to a legacy Report path, recomputes Analysis, re-reads
  the database, or rebuilds citations.

## Production cutover blocker

These domain artifacts and request-scoped codecs do not provide durable effect
storage.  Production cutover remains blocked until an owner-reviewed durable,
encrypted store/outbox closes atomic idempotency, authorization-before-read,
restart recovery, retry scheduling, retention, audit, and deletion.  The
current in-memory request-scoped resolver is not that store.

