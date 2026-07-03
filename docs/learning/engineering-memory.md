## 2026-07-03 P1-P8 platform spine from skeletons to verifiable behavior

### Problem Solved
- After P0, V2 still had many 501/skeleton platform capabilities: upload pipeline, session persistence, observability reads, offline experiments, governance exports, release stamping, reliable audit, evidence storage, and index versioning.

### What Changed
- P1-P4 completed async upload, session/message persistence, observability read APIs, badcase reject, offline experiments, retrieval analysis, release snapshots, query catalog, datasources, and exports.
- P6 extended release manifests and stamped `release_id` onto live QueryLog/Audit records.
- P7 added outbox, evidence store, restricted/core read split, retention, and execution spans.
- P8 added per-KB collection resolver, `IndexVersionRegistry`, rebuild service, and real active index version ids in release `index_map`.

### Why This Design
- Gate tests use real flows instead of placeholder bodies so API shape cannot pass without behavior.
- `release_id` is pinned at process startup, trading hot-switch convenience for immutable request-level reproducibility.
- Outbox is limited to audit/release operations that must not be lost; fire-and-forget telemetry stays lightweight.
- P8 avoids vector migration: legacy KBs fall back to `kb_default`, new versions write new collections, and old collections remain rollback assets.

### Key Files
- `apps/api/app/application/ingestion_service.py`: upload/parse/chunk/index flow and P8 collection resolution.
- `apps/api/app/application/chat_service.py`: chat path, `release_id`, evidence, and spans.
- `apps/api/app/application/db_service.py`: DB query path and audit records.
- `apps/api/app/infrastructure/observability/outbox.py`: reliable audit outbox.
- `apps/api/app/infrastructure/observability/evidence_store.py`: persisted CitationItem-shaped evidence.
- `apps/api/app/domain/knowledge_base/index_registry.py`: index version lifecycle and active collection lookup.
- `apps/api/app/application/index_rebuild_service.py`: rebuild raw KB files into a new collection and produce validation JSON.
- `scripts/release/snapshot.py`: release manifest writer; after P8, `index_map` uses active index version ids.
- `docs/reports/p1_report.md` through `docs/reports/p8_report.md`: phase evidence.

### Verification Evidence
- P1 gate: 5 passed.
- P2 gate: 6 passed.
- P3/P4 gate: 9 passed.
- P6 gate: 5 passed.
- P7 gate: 7 passed.
- P8 gate: 5 passed.
- Latest P8 closeout: backend full suite `217 passed, 12 skipped`; ruff format/check green; frontend `vue-tsc`, `eslint`, `vitest`, and build green.
- P7/P8 reports include manual transcripts and confirm the SSE event schema was not changed.

### Technical Points I Must Understand
- Contract pins cannot be weakened; only pure placeholder bodies may be replaced with real tests based on their docstrings.
- Reproducibility requires live-path `release_id`, not just a manifest file.
- Outbox is a reliability boundary for must-not-lose events, not a universal logging mechanism.
- Index versioning must create a new collection per version; activation changes registry state and does not delete old assets.

### Current Boundaries And Risks
- P3 Recall/MRR/nDCG still lack relevance judgments; placeholder values are not retrieval-quality metrics.
- P8 rebuild/activate has no HTTP write route yet; future work needs permission, audit, and operation-state design.
- The worktree includes concurrent frontend redesign changes, so phase ownership must be separated before review/commit.

### 60-Second Interview Version
> We took a RAG V2 platform that still had many contract skeletons and made the core platform spine verifiable phase by phase. P1-P4 delivered upload, sessions, observability, experiments, and governance reads. P6 connected release manifests to the live request path by stamping `release_id`. P7 added reliable audit outbox, evidence, and spans. P8 added per-KB index versioning: each rebuild writes a new collection, activation only flips registry state, legacy KBs keep reading `kb_default`, and old collections remain rollback assets. Every phase was backed by gate tests, full gates, and manual transcripts.
