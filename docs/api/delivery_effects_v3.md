# Delivery Effects V3 API

Status: implemented domain contract; no external I/O is wired.

## Schemas

```text
persisted-delivery-receipt.v1
delivery-emission.v1
```

Both are frozen Pydantic boundary contracts with `extra="forbid"`.  All full
artifact refs use `VersionedArtifactRefV1`; runtime provenance is exactly one
`RuntimeLineageRefV1`.

## PersistedDeliveryReceiptV1

```text
schema_version = persisted-delivery-receipt.v1
persisted_delivery_receipt_id
revision = 1
request_ref: RequestRef
scope_grant_ref: ScopeGrantRef
runtime_lineage_ref: RuntimeLineageRefV1
report_snapshot_ref: VersionedArtifactRefV1  # report-snapshot.v2 only
store_contract = report-snapshot-store.v1
idempotency_key
closure_hash
persisted_at: aware datetime
content_hash
```

`persisted_at` must be inside the referenced ScopeGrant validity interval.
`closure_hash` covers request, scope, runtime, Report Snapshot, and the store
contract.  `content_hash` covers the complete payload.

## DeliveryEmissionV1

```text
schema_version = delivery-emission.v1
emission_id
revision = 1
request_ref: RequestRef
scope_grant_ref: ScopeGrantRef
runtime_lineage_ref: RuntimeLineageRefV1
report_snapshot_ref: VersionedArtifactRefV1       # report-snapshot.v2 only
answer_view_ref: VersionedArtifactRefV1           # answer-view-model.v2 only
persisted_delivery_ref: VersionedArtifactRefV1    # persisted-delivery-receipt.v1 only
event_contract = answer-view-event.v1
persisted_at: aware datetime
idempotency_key
closure_hash
accepted_at: aware datetime
content_hash
```

`create()` consumes a fully validated `PersistedDeliveryReceiptV1` and derives
its request, scope, runtime, report, persisted ref, and `persisted_at`.  The
caller supplies only the exact Answer View ref, emission identity,
idempotency key, and acceptance time.  `accepted_at` must not predate
`persisted_at` and must remain inside ScopeGrant validity.

## Reference and checkpoint rules

`to_ref()` returns a base `VersionedArtifactRefV1` whose schema, ID, revision,
and artifact hash exactly match the sealed artifact.  State V3 accepts only:

```text
persisted_delivery_ref.artifact_schema_version == persisted-delivery-receipt.v1
emission_ref.artifact_schema_version == delivery-emission.v1
```

The governed codec registry permits:

```text
persist_delivery: produce persisted receipt
emit_delivery:    consume persisted receipt; produce/resolve emission
```

Codec construction additionally requires artifact request, ScopeGrant, and
runtime lineage to equal the resolver's orchestrator-owned access context.

## Payload prohibition

Neither effect artifact may contain report text, facts, metrics, matrices,
table rows, Answer View blocks, Evidence items, or citations.  Consumers must
resolve the exact upstream refs; they must not reconstruct presentation or
create a second citation mapping.

## Delivery semantics

`delivery-emission.v1` records idempotent acceptance by the emission port.  It
is not a client/TCP acknowledgement.  Delivery is at least once at the port
boundary and exactly idempotent by `(idempotency_key, closure_hash)`; conflicting
reuse fails closed.  Durable storage/outbox and restart recovery remain
mandatory before production cutover.
