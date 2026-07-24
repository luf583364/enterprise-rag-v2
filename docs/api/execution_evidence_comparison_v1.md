# Execution / Evidence Comparison v1

Status: EE-11 backend and EE-12 admin workbench implemented. It is not connected
to live Shadow traffic until EE-13 and is not an Analysis or answer contract.

The EE-12 frontend consumes these routes without a mock fallback. Empty Store
means no real Shadow comparison has been recorded yet; it is not replaced with
sample data. Filtering and pagination remain server-side, graph timing comes
from `OrchestrationGraphView`, and restricted reads remain separately audited.

## Purpose

This contract compares Legacy and v1 projections produced from the **same
already-authorized execution result**. The comparison engine performs no tool,
database, vector-store, model, memory, or customer API call.

```text
one authorized result
  -> LegacySafeProjection
  -> V1SafeProjection
  -> ExecutionEvidenceComparisonInput
  -> deterministic engine
  -> SQLite application control store
  -> admin read API
```

If request, ScopeGrant, Runtime Data Profile, release, or source snapshot
lineage differs, the result is `not_comparable` / `incomplete`; it must not be
reported as a product mismatch.

## Contract

`schema_version = execution-evidence-comparison.v1`

The ordinary record contains only:

- request/trace/AgentRun IDs and hashes;
- capability IDs;
- ScopeGrant and Runtime refs/hashes/versions;
- sorted source snapshot hashes;
- result status, duration, data-access count and memory-read count;
- caller-declared applicable result dimensions represented by fingerprint,
  item count and governed semantic IDs;
- Evidence admission/dedup/conflict/coverage/sufficiency/Delta counts;
- verdict, dimension reason codes, graph ref/hash and optional encrypted replay
  ref;
- creation/expiry timestamps.

It has no field for raw query, history, rows, scalar business values, SQL,
document text, prompts, provider metadata, connector configuration, DSN,
credentials, full ScopeGrant, or arbitrary metadata. Pydantic contracts use
`extra=forbid` and the SQLite store persists the same validated projection.

## Verdicts

```text
match
expected_governance_delta
mismatch
incomplete
comparison_error
```

- `match`: all applicable safe result dimensions, pipeline status and control counts match.
- `expected_governance_delta`: result dimensions match, while v1 applies
  Evidence governance that Legacy did not own.
- `mismatch`: comparable lineage, but a result fingerprint, count, applicable
  semantic ID set, memory-read count, or data-access count differs.
- `incomplete`: a required dimension is unavailable/missing, or the two sides
  are not comparable.
- `comparison_error`: at least one comparable pipeline projection failed.

`not_comparable` is a comparability state and dimension outcome, not an overall
verdict. Its overall verdict is `incomplete`.

## Store and retention

`ExecutionEvidenceComparisonStore` exposes:

```text
append / get / get_graph / list_page / aggregate / purge_expired
```

The local implementation writes only to the application SQLite control
database. It never writes to a customer business database. Expired records are
immediately excluded from get/list/summary before bounded physical cleanup.
Default retention is 30 days.

Append is idempotent for the same `comparison_id` and content hash. Reusing an
ID with different content fails closed. A declared graph must be supplied and
must match its request/ref/hash.

## Management API

All routes require the feature flag and an authenticated administrator:

```text
GET  /api/admin/execution-evidence-comparisons/summary
GET  /api/admin/execution-evidence-comparisons?page=&page_size=&verdict=&capability_id=
GET  /api/admin/execution-evidence-comparisons/{comparison_id}
GET  /api/admin/execution-evidence-comparisons/{comparison_id}/graph
GET  /api/admin/execution-evidence-comparisons/{comparison_id}/restricted-view?purpose=
POST /api/admin/execution-evidence-comparisons/maintenance/purge-expired?limit=
```

Pagination and filtering are performed by the backend over real Store rows.
The API has no demonstration or mock fallback.

Summary `match_rate` treats exact `match` plus `expected_governance_delta` as
consistent among comparable records; genuine mismatch/incomplete/error remain
outside the numerator.

The restricted view returns only `ExecutionEvidenceReplayControl`, never query
or history. It reuses AES-GCM Restricted Replay and enforces capability,
purpose, TTL, integrity, key availability, and audit-before-disclosure. Missing
or failed Audit returns no decrypted control data.

## Configuration and rollback

Runtime source of truth:

```text
FF_V2_EXECUTION_EVIDENCE_COMPARISON
EXECUTION_EVIDENCE_COMPARISON_RETENTION_DAYS
```

Enabled mode requires SQLite persistence, Observability and typed Trace.
Turning the flag off stops all comparison API reads and future comparison
writes. It does not change chat, Query Routing, Execution, Evidence, Citation,
SSE, existing logs, or stored records. Rollback does not replay requests,
delete data, change sources, or broaden permissions.

EE-11 deliberately does not create unwired Shadow or authoritative-v1 flags.
Those flags belong to EE-13 when real runtime boundaries exist.
