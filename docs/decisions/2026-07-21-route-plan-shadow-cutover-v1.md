# ADR: RoutePlan shadow and legacy-execution cutover v1

## Status

Implemented; QR-10 comparison threshold and QR-12 customer-pilot owner gates
remain pending.

## Context

The governed top-level contract expresses Goals and scope, while the existing
mature execution chain accepts `doc/db/hybrid/chat/business`. Replacing that
execution chain in the same change would mix layer responsibilities and remove
a reliable rollback path.

## Decision

- `RoutePlanService` composes and validates the immutable semantic plan.
- `FF_V2_ROUTE_PLAN_SHADOW` builds the plan and writes only a safe comparison
  projection. Shadow output never selects execution and comparison failures are
  isolated from the user answer.
- Shadow-only clarification planning uses a non-persisting Pending provider.
  It may build a contract-valid `clarify` snapshot for comparison, but it never
  creates, resumes, supersedes, or closes an authoritative pending state. When
  the main path is enabled, QR-09's authoritative clarification service remains
  the only Pending writer.
- `FF_V2_ROUTE_PLAN_V1` enables `LegacyExecutionIntentAdapter` at the Execution
  seam. The adapter accepts only `proceed`, revalidates the complete plan, and
  binds it to the current server-built `QueryEnvelope` by request/trace and
  canonical hash. It rejects missing, not-yet-valid, expired, or mismatched
  Grants before legacy execution.
- The adapter requires exact Goal-set equality with the Grant, validates the
  required capabilities, entity/resource scope, runtime-profile and binding
  versions, and verifies that the plan's scope outcome/limitations are the
  exact safe projection of the Grant. Its compatibility intent preserves the
  actor, role, workspace, release, authorized scope, policy references, and
  version provenance needed by the existing executors.
- The Goal-set to legacy-route allowlist is one canonical function shared by
  the shadow comparator and the execution adapter. Unsupported composites are
  recorded as explicit mismatches rather than approximated by a second shadow
  heuristic.
- `clarify`, `reject`, unknown Goals, lossy composites, and Grant mismatches stop
  before any RAG, database, analytics, or report tool.
- Both typed adapter denials and unexpected adapter failures produce a stable
  terminal SSE sequence with zero tool calls. They never fall back to the old
  router; the external request role is not reused after a governed intent has
  been created.
- The old router remains available for comparison and rollback but cannot
  override a valid authoritative RoutePlan.
- No SSE field was added. Existing terminal events carry a bounded disposition
  flag and zero-hit retrieval guard, preserving frontend compatibility.

## Observability and data control

The formal plan and comparison share the request/trace. Ordinary trace stores
only schema/ref/hash/count/reason/status/duration projections. Comparison JSONL
cannot contain query, history, candidate payload, SQL, DSN, token, or customer
rows. Restricted content remains inside the separately authorized encrypted
Replay mechanism.

Each JSONL line is validated as the complete versioned comparison contract,
including request/trace equality, goal-count consistency, bounded identifier
metadata, and valid error/degraded combinations. The pilot gate rejects missing,
extra, contradictory, duplicate, or unsafe records and aggregates only validated
outcomes and stable reason codes. A line is appended with one write operation to
reduce partial-line risk.

## Rollback

Set `FF_V2_ROUTE_PLAN_V1=false` and restart the API to restore the old router as
authority. Shadow may remain enabled for observation or be disabled separately.
Further rollback proceeds Pending → Goal/Grant → QueryEnvelope → Server Memory.
No rollback step bypasses authentication, data policies, read-only enforcement,
evidence verification, audit, or trace controls.
