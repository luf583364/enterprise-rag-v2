# Long-term memory boundary v1

- Status: Proposed
- Date: 2026-09-08
- Owners: Human owner / Query Routing
- Decision scope: candidate long-term memory boundary only

## Context

The current short-term-memory path is already server-owned and bounded. Query
Routing reads one actor/session-bound history snapshot, builds one
`context-packet.v1`, and passes that packet downstream. Execution, Evidence,
Analysis, Delivery, and frontend code do not own conversation memory.

Long-term memory may later help with stable preferences or previously confirmed
facts, but the business meaning, retention policy, deletion behavior, provider,
and authorization model have not been approved. Implementing storage before
those decisions would create a second memory source and weaken the existing
trust boundary.

## Proposed boundary

If approved, long-term memory attaches only to Query Routing as an optional
candidate source. It may return typed candidates with provenance, version,
authorization scope, and deletion state. Query Routing decides whether a
candidate can enter the same `ContextPacket`; downstream layers continue to
receive only that packet and never receive a provider or storage handle.

Short-term session history remains the authoritative source for the active
conversation. Long-term candidates cannot override deterministic business
slots, current authorization facts, requested resource scope, server session
revision, or current release/data-profile bindings.

## Owner decisions required

1. Which fact classes may be remembered, and which are forbidden?
2. Is memory scoped to actor, organization, workspace, session type, or a
   narrower combination?
3. What evidence and user action are required before a candidate is written?
4. What are the retention, expiry, correction, deletion, and audit rules?
5. How are authorization changes and deleted source records propagated?
6. Which provider and data location satisfy isolation and operational needs?
7. What typed candidate contract, confidence gate, budget, failure behavior,
   feature flag, and rollback path are required?

## Implementation gate

No provider selection, package installation, database table, migration, API,
SSE event, frontend field, background job, or feature flag is authorized by
this ADR while its status is `Proposed`. Implementation requires owner approval
of the questions above, a versioned contract under `docs/api/` and
`packages/shared-types/` where applicable, and a separate executable plan.

## Failure and rollback requirements

An unavailable optional provider must produce a typed, observable fallback to
short-term memory without broadening scope. Authorization, isolation, deletion,
or provenance failures must fail closed. Disabling the eventual capability must
restore the current one-snapshot `ContextPacket` path without changing SSE or
downstream contracts.
