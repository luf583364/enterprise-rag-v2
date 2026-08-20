# ADR: Document Primary is the only online data path

- Status: Accepted
- Date: 2026-08-20
- Decision owner: repository owner

## Context

The governed document path already runs Query Routing -> Execution -> Evidence -> Analysis ->
Delivery with request-level knowledge-base snapshot pinning. Older database, hybrid, business
analytics, and on-demand report-generation paths remained independently reachable from chat,
workspace routing, AgentRun tool registration, and REST/UI entry points. Those paths did not share
the complete document-primary evidence and delivery closure.

Keeping them behind flags was insufficient: local configuration enabled both Document Primary and
DB, and legacy routing could still select DB or hybrid for requests without a pinned knowledge-base
snapshot.

## Decision

Document Primary is the only online data path.

1. Query Routing exposes executable goals only for `knowledge.question_answer` and resource-free
   conversation. Business lookup, descriptive/comparative analytics, hybrid, and independent report
   request intents remain understood but are not executable.
2. The execution adapter maps only document retrieval and conversation. Removed goals fail closed
   with `GOAL_MAPPING_NOT_AVAILABLE`; no mapping to `db`, `hybrid`, or `business` exists.
3. The process-wide `PlanExecutor` registers only `KnowledgeSearchTool`. DB and analytics services
   are not constructed by the application container.
4. Chat accepts only `auto` or `knowledge` workspace preferences. A legacy route outside
   `doc`/`chat`/`clarify` is converted to a bounded `DOCUMENT_PRIMARY_ONLY` clarification without
   invoking any data tool.
5. `/api/business/analytics*`, `/api/workspace/route`, the `/business` UI, and
   `POST /api/reports/generate` are removed.
6. Report persistence, preview, HTML/PDF/XLSX/CSV export, and retrieval remain Delivery concerns.
   They may consume an already verified Document Primary AnswerView/ReportSnapshot but may not
   query a database or start a second analysis flow.

## Consequences

- Order lookup and analytics wording no longer query business databases. They return a typed,
  bounded clarification/refusal instead of silently falling back to a partial document answer.
- Existing immutable report snapshots remain readable and exportable.
- Rollback is a code rollback reviewed by the owner. A feature flag must not re-enable the removed
  data paths because that would restore an ungoverned second orchestration chain.
- Historical DB/business/report domain modules may remain temporarily for migration history or
  offline tooling, but application wiring and public contracts cannot reach them. Further physical
  deletion is ordinary dead-code cleanup and must not recreate a compatibility route.

## Verification

- Contract tests cover the reduced intent/goal allowlist.
- Adapter tests assert removed goal sets fail closed.
- Chat tests assert DB/hybrid-shaped requests emit no table, DB citation, retrieval, or partial result.
- Boundary tests assert removed REST and UI entry points are absent.
