# ADR: PendingRouteState v1

## Status

Implemented behind `FF_V2_PENDING_ROUTE_STATE`; owner pilot gate pending.

## Context

Query Routing must ask for missing blocking information without guessing and
must safely continue on the next request. Storing a full query, history, model
candidate, or reusable authorization would create an unnecessary sensitive
second memory store.

## Decision

- Persist only actor/session/request/trace references, immutable RoutePlan
  revision references, safe slot/requirement references, ScopeIntent, optional
  Grant reference, attempt counters, expiry, status, and a resume-token hash.
- Bind resume to both actor and conversation session. Use constant-time hash
  comparison and expose the plaintext token only in the immediate response.
- Expire after the configured TTL and allow at most three clarification rounds.
  The 2026-08-13 query-understanding upgrade raised the default from two so
  object, time and comparison-basis blockers can be resolved in deterministic
  order; deployments may still configure a lower bounded value.
- Re-run Goal resolution and authorization for every new request. A prior Grant
  reference is evidence of lineage, never authority for the new request.
- Each continuation creates a new RoutePlan revision; old plans/states are not
  mutated into a different semantic decision.
- The route response carries the one-time state ID/token and the next
  `ChatRequest.clarification_resume` returns them. Actor/session heuristics
  without that credential never resume a chain.
- Every continuation appends a new Pending snapshot ID linked by
  `previous_pending_state_id`. SQLite head changes run under `BEGIN IMMEDIATE`;
  the old row's issued JSON/hash remain immutable while lifecycle columns mark
  it resumed, closed, or expired.
- Each Pending revision records its own current request/trace, so
  `caused_by_trace_id` points to the immediately preceding request rather than
  always pointing to the first request.
- Use Alembic revision `20260721_0016`; `0015` was already allocated to
  Restricted Replay when this package was implemented.

## Failure and rollback

Unauthorized, expired, closed, tampered, and missing states share a bounded
unavailable error. Clarification never invokes a data tool. Turning the flag
off stops new PendingRouteState use and returns to the existing clarification
behavior without deleting stored audit state or changing RAG/SSE/log contracts.
The plaintext resume token is ephemeral frontend state: it is not persisted in
messages, citations, ordinary trace, Replay projections, or Pending rows.
