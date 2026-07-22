# Governed Table Presentation v1

## Status

Accepted by owner on 2026-07-21 for local verification.

## Context

Governed database lookup results currently reach the browser as physical column
names and complete row arrays. The data is already row-limited, role-projected,
masked and enum-enriched, but the answer-facing table can expose duplicate raw
and label columns and appears all at once. The owner requires readable tables,
progressive filling, rollback, full trace compatibility and no loss of data
control before customer database pilots.

## Decision

Add one optional presentation stage after `apply_result_policy` and before the
SSE delivery boundary. It consumes only the already-authorized `DbResultDTO`.
Catalog-owned metadata supplies the table title, Chinese field labels and
deterministic date/decimal formats. Existing governed enum labels replace their
raw code only in the answer-facing projection; masked values remain masked.

`TableEvent.presentation` is optional and versioned. When present, the frontend
renders the table shell immediately and reveals already-received verified rows
in bounded batches. This is presentation streaming, not a streaming database
cursor. Absence of the metadata preserves the legacy complete-table behavior.

The runtime gate is `FF_V2_TABLE_PRESENTATION_V1`. Turning it off bypasses the
presenter and emits the prior `TableEvent` shape and values. Query execution,
citations, audit records, release provenance and data policies are unchanged.

## Consequences

### Positive

- Users see one readable table with stable labels and deterministic values.
- No LLM or browser code interprets raw business codes.
- Existing SSE clients remain compatible because metadata is optional.
- Rollback is one flag and does not change database access or logs.

### Negative

- Every customer query catalog needs owner-reviewed presentation metadata.
- The first version only creates a progressive visual reveal; true row-batch
  network streaming remains a separate contract and feature flag.

## Alternatives considered

- Frontend-only field dictionaries were rejected because they duplicate
  business semantics and can drift from backend policy.
- LLM-generated labels and value transformations were rejected because they
  are non-deterministic and could alter factual database values.
- Database cursor streaming was deferred because current lookup limits are
  small and it adds transaction, cancellation and backpressure complexity.

## Failure and security rules

- Missing presentation metadata falls back to the governed legacy table.
- Unknown formats preserve the governed value; they never guess.
- Masked values are never reformatted or unmasked.
- Presentation cannot add columns, rows or data sources.
