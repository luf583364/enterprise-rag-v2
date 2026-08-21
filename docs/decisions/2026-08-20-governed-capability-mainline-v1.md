# ADR: Consolidate governed capabilities on the v0.3.0 mainline

- Status: Accepted
- Date: 2026-08-20
- Decision owner: repository owner

## Context

The repository contained short-lived branches for immutable knowledge-base
releases, request-pinned multi-library retrieval, entity governance, business
lookup and analytics, report delivery, and runtime cleanup. A temporary
Document-Primary-only decision removed the database, business, hybrid, workspace,
and report-generation entry points. Before the `v0.3.0` release, the owner chose
to consolidate the active branch capabilities on `main` instead of publishing
that reduced product surface.

## Decision

1. `/api/chat` remains the single ordinary-user ingress. QueryEnvelope,
   server-owned memory, GoalRouting, ScopeGrant, and RoutePlan continue to decide
   the trusted request boundary before capability execution.
2. Document RAG remains the reference five-layer closed path: Query Routing ->
   Execution -> Evidence -> Analysis -> Delivery, with immutable release/index
   lineage and request-level snapshot pinning.
3. Governed database lookup, descriptive business analytics, workspace routing,
   report APIs, and the existing hybrid adapter remain available. They must use
   the current authorization, read-only data-access, audit, and output contracts.
4. Hybrid and other legacy adapters are compatibility seams, not a second
   top-level intent router. Their status must remain explicit in the operating
   guide until they are migrated to the same typed five-layer closure.
5. Client resource selections are requested preferences only. The server owns
   authorization, eligible knowledge-base resolution, exact pinned targets, and
   bounded multi-library retrieval.
6. This decision does not restore retired Shadow, Comparison, experiment
   management, RoutePlan observation, context-budget cutover, or Canary sidecars.
7. Missing Entity Registry field mappings and production connector bindings
   remain fail-closed extension points; models and clients cannot invent physical
   tables, columns, SQL, authorization, or filter values.

## Consequences

- `v0.3.0` retains a broader product surface than the temporary
  Document-Primary-only implementation.
- Document RAG is the only path currently described as a complete five-layer
  evidence and delivery closure. Business/database/hybrid seams must not be
  represented as equally migrated until their contracts and integration gates
  prove it.
- Future migration may replace compatibility adapters behind typed extension
  points, but must preserve ScopeGrant, release provenance, evidence/citation
  integrity, rollback, and disabled-path behavior.
- The system operating guide is the runtime truth for which paths are primary,
  compatible, control-plane-only, disabled, or not implemented.

## Verification

- Backend contract and integration suites cover Query Routing, authorization,
  document pinning, database lookup, business analytics, hybrid compatibility,
  report APIs, and failure behavior.
- Frontend tests cover the unified chat flow, business workspace, table views,
  report interactions, and SSE compatibility.
- Release metadata, Alembic state, offline evaluation, formatting, and build
  gates must pass before the annotated `v0.3.0` tag is created.
