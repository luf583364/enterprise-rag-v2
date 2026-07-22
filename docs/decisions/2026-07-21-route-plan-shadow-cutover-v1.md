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
- `FF_V2_ROUTE_PLAN_V1` enables `LegacyExecutionIntentAdapter` at the Execution
  seam. The adapter accepts only `proceed`, revalidates the complete plan and
  matching unexpired Grant, and uses an explicit Goal-set allowlist.
- `clarify`, `reject`, unknown Goals, lossy composites, and Grant mismatches stop
  before any RAG, database, analytics, or report tool.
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

## Rollback

Set `FF_V2_ROUTE_PLAN_V1=false` and restart the API to restore the old router as
authority. Shadow may remain enabled for observation or be disabled separately.
Further rollback proceeds Pending → Goal/Grant → QueryEnvelope → Server Memory.
No rollback step bypasses authentication, data policies, read-only enforcement,
evidence verification, audit, or trace controls.
