# Unified Query Routing Fix Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Make identifier lookups, knowledge retrieval, governed database queries, and composite requests route by validated user intent without source-specific or instance-specific branches.

**Architecture:** Keep the five-layer runtime chain unchanged. Query Routing will adjudicate untrusted model goals using deterministic slots and query-shape evidence; Execution will bind the approved semantic goal to an authorized source capability; terminal clarification and rejection outcomes will preserve their original reason instead of being relabeled as configuration failures.

**Tech Stack:** Python 3.11+, FastAPI application services, Pydantic v2, pytest, existing RoutePlan/ScopeGrant contracts.

---

### Batch A: Goal routing and terminal semantics

1. Add generic goal-adjudication regression tests for identifier field lookups, explicit analytics, and true compound requests.
2. Implement a pure Query Routing goal adjudicator; remove unsupported analytics candidates only when the query contains no independent analytics evidence, while preserving legitimate knowledge and compound goals.
3. Correct the sales interlock so it applies only to executable governed analytics plans; preserve clarify/reject reason codes and messages.
4. Run focused routing and gate tests; stop for review if any existing compound-query contract regresses.

### Batch B: Source capability binding

1. Audit the existing scope/source registry for text, structured-file, and database capabilities.
2. Add or tighten typed source-capability matching without changing the top-level runtime chain.
3. Add multi-knowledge-base and mixed-source tests with authorization and release isolation.

#### Batch B implementation checkpoint (2026-08-25)

- `SourceRegistration` now exposes typed source capabilities with a safe
  legacy projection (`knowledge_text_search` for knowledge sources and
  governed database capabilities for analytics sources).
- `ResourceDescriptor v2` carries capability IDs; release-backed resources expose
  `structured_file_lookup` only through the existing table-fact retrieval seam.
- An explicit knowledge-base/document/attachment scope plus
  `business.order.lookup` is authorized as a structured-file lookup and is
  routed to the document execution path. An unscoped order lookup remains on
  the governed database path.
- Authorization still intersects requested resources with enabled sources and
  release eligibility; no source or knowledge-base expansion was added.
- Focused source, scope, catalog, routing, and adapter tests pass. The two
  registry tests were blocked only by the host pytest temporary-directory
  permission error.

### Batch C: Composite evidence and rollout

1. Verify DAG execution for document plus structured-data requests.
2. Verify evidence IDs, table output, citations, and typed terminal errors.
3. Run the frozen evaluation matrix and the full backend/frontend regression gates before enabling any new flag.

#### Batch C validation checkpoint (2026-08-25)

- Explicitly scoped structured-file lookups remain on the existing document
  execution path: retrieved table facts enter the canonical knowledge evidence
  pack and are delivered through the existing typed table and citation view
  model. No second query or presentation chain was introduced.
- Focused document/table/citation tests and the frozen evaluation matrix passed
  (`117 passed, 31 skipped`).
- Frontend regression and production build passed (`80` test files / `315`
  tests, plus `vue-tsc -b && vite build`).
- The backend full suite was rerun with a project-local pytest temporary
  directory after the host temporary directory denied access. It exposed 12
  unrelated pre-existing failures in operation review/snapshot authorization
  test doubles and role/account-lifecycle invariants. None invoke the changed
  routing, authorized-resource, structured-file, or evidence-delivery path;
  they remain a separate repository gate before a human approves cutover.
