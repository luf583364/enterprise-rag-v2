# Trace Lineage v1 internal contract

Status: QR-04 + EE-10 implemented internal control-plane contract. It does not
add or change an SSE event and remains non-authoritative until the owner gate.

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

### Local build correlation

An API worker started with `V2_RUNTIME_IDENTITY_FILE` writes a local startup
identity and stamps the same `build_id` on spans persisted by its JSONL sink.
The identifier is an optional top-level `sha256:<64 lowercase hex digits>`
field, separate from the closed lineage attributes. The protected span read
endpoint preserves the field when present and omits it for older records.
SSE frames and the public health response keep their existing fields.

## EE-10 Execution → Evidence graph extension

Query Routing remains one monotonic linear lineage. Execution/Evidence is a
real DAG and therefore uses typed `ExecutionEvidenceSpanProjection` records
with a primary parent plus optional `linked_parent_span_ids` for additional
dependencies. Linear QR spans are forbidden from carrying linked parents.

Allowed node kinds are closed:

```text
plan_validation | capability_execution | batch_sealing
evidence_validation | normalization | deduplication
conflict_detection | coverage | sufficiency
delta_planning | analysis_handoff
```

Every execution/evidence span contains only:

```text
schema_version / node_kind / execution_mode
execution_round / superstep / attempt
object_ref / sha256 object_hash / safe reason_codes
item_count / used_calls / max_calls
```

It never contains query/history, rows, field values, SQL, document text,
provider/connector configuration, DSN, credentials or a complete ScopeGrant.
Direct `SpanRecord` construction revalidates this typed projection so callers
cannot bypass the recorder.

Capability spans use the real `ToolResultEnvelope.execution_metrics`; Batch
spans use real Batch timestamps. Application stages are timed around the actual
call with a monotonic clock. Retry, Resume and bounded Delta are separate
`execution_mode` values. Delta nodes can link to successful dependency spans
from the previous round rather than pretending that a reused dependency ran
again.

`OrchestrationGraphView v1` is built from persisted typed spans and contains
real nodes, all internal control/dependency edges, per-round start/end/duration
and a server-calculated critical path. The frontend must not estimate stage
durations from total latency. External Query Routing parent IDs may remain as
the Execution graph root handoff, while every internal graph edge must resolve
to a known node.

Sink failure is fire-and-forget: it cannot change Execution, Evidence,
Sufficiency, the legacy answer, Citation or SSE. A malformed typed projection
is rejected before persistence, and the optional orchestrator integration
swallows observability-only failures.

## Restricted Replay v4 extension

Replay schema v4 adds the optional, separately authorized
`execution_evidence_control` field. It may contain request/plan/ScopeGrant/
runtime refs, an encrypted identifier-level authorized-scope projection,
Batch/Bundle refs, Sufficiency decision hashes, Delta fingerprint/status and
Graph ref/hash. It has no field for customer rows, SQL, full document text,
provider metadata or credentials.

Projection happens before encryption. Without the explicit
`execution_evidence_control` visible-field permission, this control proof is
removed before it reaches AES-GCM persistence. Reads still require
`restricted_replay.read`, a declared purpose and a successfully committed audit
record before plaintext can be disclosed. Default retention remains seven
days; missing keys, tampering, expiry and audit failure all fail closed.
