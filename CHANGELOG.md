# Changelog

All notable changes to this project are documented here. Format loosely follows
[Keep a Changelog](https://keepachangelog.com/); versioning follows
[SemVer](https://semver.org/) (pre-1.0: breaking changes may land on any minor bump).

## [0.1.0] — 2026-07-10

First tagged release. Clean rebuild of V1 (`AICustomerService/demo`, frozen at
`v1-baseline`) — everything below was rebuilt or newly designed in this repo,
phases P0 through P9 plus a 5-batch answer-quality architecture pass.

### Chat & retrieval pipeline
- Single-contract `/api/chat` (SSE + non-stream), frozen event schema.
- Two-stage routing: `doc` / `db` / `hybrid` / `chat` / `clarify`, reason-coded.
- Deterministic Context Resolution (`resolve_context`) for verify / correction /
  continuation / subject-less follow-up detection, with an LLM fallback rewriter
  for shapes the rule ladder can't generalize (bounded, guarded, degrades safely).
- Compound-question decomposition (splits "A的X，以及B的Y" into independently
  answerable sub-questions).
- Table-fact-first retrieval planner + vector fallback; grounded prompt
  construction with mandatory evidence citation; refusal when no evidence.
- Working-memory relevance selection: only entity/topic/pronoun-relevant recent
  turns are folded into context (not a mechanical last-N window), with tiered
  compaction so long prior answers don't re-enter the prompt whole.

### Document ingestion & knowledge base
- Async upload pipeline with content-hash dedup, rename, and explicit replace.
- Table Fact Index: auto-infer table mapping → confidence gate → review-once →
  registry, covering structured spec/model/grade tables.
- Text-first ingestion (TXT/MD/DOCX/XLSX parsers) plus an advanced-PDF seam
  (pdfplumber table extraction + RapidOCR), off by default behind an extra.
- Chunk quality gate, ingestion fixtures, and a migration regression skeleton.
- Per-KB index versioning (rebuild → validate → activate; legacy KBs keep
  reading the default collection; old collections remain rollback assets).

### Governed database access
- NL2Query DB layer: catalog, slot extraction, Result/Access Policy, row
  filters, field matrix, SecretProvider — no free-text SQL reaches the DB.
- Real Oracle/MySQL executors with driver-exception wrapping so a connection
  failure is always audited (never silently "no rows").
- Enum-label mapping for order/state/type fields, owner-verified against the
  live schema.

### Observability & governance
- QueryLog, Audit, Evidence store, and execution Spans, all with a
  restricted/core read split (admin vs. non-admin redaction).
- Bad-case loop: auto-screened candidates → capture → review → promote to the
  frozen regression set, with an isolation gate against the eval corpus.
- Offline experiment platform with real retrieval-parameter passthrough (top_k,
  reranker) and IR metrics, structurally isolated from live audit (a leaked
  experiment run cannot pollute production `audit.jsonl`).
- Release snapshots with a stamped `release_id` on every live QueryLog/Audit
  record (reproducibility, not just a manifest file).
- Admin console: overview KPIs, live trace, bad-case review, model experiments,
  retrieval analysis, release management, query catalog, datasource/dictionary
  governance views.

### Answer-quality architecture (token & retrieval budgets)
A 5-batch pass replacing every fixed heuristic (`top_k=10`, `max_tokens=2048`,
char-based `_shrink`) with query-type-aware, token-accounted, observable budgets:
- **Batch 1** — heuristic token estimator (GLM-usage-calibrated, ±15%) and a
  deterministic semantic query classifier (11 types: single_fact, comparison,
  list, table_aggregation, summary, …).
- **Batch 2** — per-query-type retrieval budgets (`candidate_k`/`rerank_top_n`/
  `context_top_n`) and coverage-aware context selection, so a correct table row
  ranked below a fixed cutoff is no longer silently dropped.
- **Batch 3** — dynamic output-token budgets clamped to the model's context
  window, plus real GLM `usage`/`finish_reason` capture — a truncated answer
  (`finish_reason=length`) is now an observable fact instead of looking like a
  clean completion.
- **Batch 4** — working-memory relevance selection (above) + long-answer
  compaction.
- **Batch 5** — deterministic answer-strategy routing: very large structured
  result sets get a summary + "export the full result" pointer instead of a
  truncated dump; everything else is unchanged one-shot behavior.

Root-caused and fixed in the same effort: GLM 5.x thinking-mode silently
consuming the output-token budget (answers were truncating mid-sentence);
Oracle thin-mode incompatibility masquerading as "no matching record" instead
of a connection error.

### Known limitations
- **Map-reduce long-document summarization** (answer-budget Batch 6) lands
  after this tag — implemented behind `answer_strategy.map_reduce_enabled`,
  default `false`.
- The cross-encoder reranker and query-rewrite shadow path are config-gated;
  the shipped `application.example.yaml` ships them conservative/off — tune
  per deployment.
- V1↔V2 shadow-compare (`docs/release/v1_v2_comparison.md`) is a report shape;
  it has not been run against live mirrored traffic yet — no cutover has
  happened.
- No automated CI pipeline yet (tests are run manually before every commit;
  see `AGENTS.md` review gates).

### Where to read more
- `docs/reports/p0_report.md` … `p9_report.md` — phase-by-phase evidence.
- `docs/decisions/answer_budget_master_plan.md` — the 6-batch architecture plan.
- `docs/learning/engineering-memory.md` — deep-dive writeups of the core
  architectural decisions, with verification evidence.
- `docs/learning/troubleshooting-playbook.md` — real production bugs, root
  causes, and reusable fixes.
