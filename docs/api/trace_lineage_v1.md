# Trace Lineage v1 internal contract

Status: QR-04 owner-approved implementation contract. This is an internal
control-plane contract and does not add or change an SSE event.

## Extension point

Each real main-chain stage may append one `SpanRecord` through
`TraceLineageRecorder`. The recorder depends only on `ObservabilitySink`; it
does not import a retrieval, database, evidence, or analysis implementation.

All records for one request preserve the SSE `request_id` as `trace_id`.
`span_id` is unique, and every record after the first points to the last real
record through `parent_span_id`. Stages are unique and monotonic according to:

```text
request.received
identity.resolved
session.validated
runtime.snapshot.bound
query.envelope.created
context.packet.created
understanding.candidate.created
slots.resolved
scope.authorized
route.plan.created
route.shadow.compared
legacy.execution.adapted
```

Skipping a stage is valid when that stage did not execute. Reversing or
rewriting a stage is invalid. A failed/denied stage is terminal and attaches to
the last completed real parent.

## Safe projection

Calling code must pass a `LineageProjection` instance, never an arbitrary
mapping. Its serialized attribute keys are limited to:

```text
schema, version, hash, ref, count, reason
```

`status` and `duration_ms` are stored in the corresponding typed `SpanRecord`
fields. Schema and reason are closed enums; hash and ref use bounded token
formats. Extra fields are forbidden. Raw query/history, tokens, cookies,
passwords, DSNs, SQL, customer rows and unauthorized fields are prohibited.

## Failure and compatibility

- Sink failure never changes route, answer, citations, or SSE.
- `FF_V2_TRACE_LINEAGE=false` emits no v1 lineage and preserves all legacy
  `chat.*` spans and logs.
- Enabling lineage additionally requires `FF_V2_OBSERVABILITY=true`.
- The capability performs no new data read and grants no data permission.
- Restricted replay and external export are separate contracts and flags.
