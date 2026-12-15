# Changelog

All notable changes to this project are documented here. Format loosely follows
[Keep a Changelog](https://keepachangelog.com/); versioning follows
[SemVer](https://semver.org/) (pre-1.0: breaking changes may land on any minor bump).

## [0.5.2] — 2026-12-15

### Fixed

- Model configuration now detects version changes on a stable model ID and updates generated names while retaining administrator-defined aliases. Search supports IDs, names and versions.
- Added version checks against previous catalog results and explicit draft recording. Optional public metadata supplements account results without granting access or publishing configuration.
- Retained the standalone workbook copy checks and the regression test for metadata changes when integrating the updated Office workflow.

### Added and changed

- Consolidated the recent Supervisor workflow, delegated report tasks, traceable evidence and verified answer delivery.
- Updated sales and logistics period-snapshot queries, knowledge-base publication and recovery, model configuration feedback, and the shared workspace UI.
- Expanded the browser-local showcase with two searchable knowledge bases, synthetic sales, logistics and trade records, step-by-step execution replay, and simulated model selection and purpose assignment.

The public showcase uses synthetic data and its model forms store a temporary browser draft. It does not connect to business data sources or model providers.

## Integration history since v0.5.1

### Main branch

| Date | Change and impact | Source |
| --- | --- | --- |
| 2026-10-10 | Made the browser test locate the chat input by its accessible label so it follows the current interface. | [`56003534`](https://github.com/luf583364/enterprise-rag-v2/commit/56003534) |
| 2026-10-17 | Displayed environment-provided models in settings, simplified the conversation home and sidebar, and integrated order-range query updates. | [PR #2](https://github.com/luf583364/enterprise-rag-v2/pull/2) |
| 2026-10-21 | Integrated authorized sales and logistics querying, an offline trade dashboard for administrators, and chat and identity updates. Routed general trend questions to the trend view and hardened immutable document publishing on Windows long paths. | [PR #3](https://github.com/luf583364/enterprise-rag-v2/pull/3) |
| 2026-11-11 | Integrated Supervisor task resumption, attachment reading and verification feedback, governed business queries, and related data. Updated the chat workspace, administration console, and desktop launcher, and synchronized API consumers with the backend package layout. | [PR #4](https://github.com/luf583364/enterprise-rag-v2/pull/4) |
| 2026-11-12 | Fixed intermittent navigation test failures by observing the animation before asserting its final state. | [PR #5](https://github.com/luf583364/enterprise-rag-v2/pull/5) |
| 2026-12-10 to 2026-12-11 | Added the public demo link to the repository homepage and documented which synthetic conversations, reports, and model settings visitors can try. | [Demo link](https://github.com/luf583364/enterprise-rag-v2/commit/644c6a35) · [Homepage guide](https://github.com/luf583364/enterprise-rag-v2/commit/24e1ef96) |
| 2026-12-11 | Made workbook-copy test fixtures independent of save timestamps and added a regression check for unapproved metadata edits. The API, Web, and end-to-end workflows passed on the fix. | [`810804fd`](https://github.com/luf583364/enterprise-rag-v2/commit/810804fd) · [API run](https://github.com/luf583364/enterprise-rag-v2/actions/runs/48716733865) |

[Compare v0.5.1 with main](https://github.com/luf583364/enterprise-rag-v2/compare/v0.5.1...main).

### v0.5.2 candidate

| Date | Change and impact | Source |
| --- | --- | --- |
| 2026-12-10 | Synchronized application source for an offline Vue demo that uses synthetic data. | [`51356f1a`](https://github.com/luf583364/enterprise-rag-v2/commit/51356f1a) |
| 2026-12-11 | Consolidated Supervisor workflows, delegated reports, evidence-linked answers, sales and logistics snapshot queries, knowledge-base publishing and recovery, and model configuration feedback. | [`dd20fce3`](https://github.com/luf583364/enterprise-rag-v2/commit/dd20fce3) |
| 2026-12-11 | Expanded synthetic sales, logistics, trade, and knowledge data. Verified that simulated model-purpose drafts survive a reload within the same browser tab and added scenarios for cross-library Q&A, report delegation, and clarification. | [`adc7f4e0`](https://github.com/luf583364/enterprise-rag-v2/commit/adc7f4e0) |

The candidate includes the October and November integrations above. The December
homepage and workbook test commits are tracked on `main`.
[Candidate source](https://github.com/luf583364/enterprise-rag-v2/tree/codex/v0.5.2-integration) ·
[Compare v0.5.1 with the candidate](https://github.com/luf583364/enterprise-rag-v2/compare/v0.5.1...adc7f4e0).

## [0.5.1] — 2026-10-10

Development release consolidating the recent governed runtime, attachment,
frontend and diagnostic work. This tag records the source state; it does not
approve a production cutover or claim real-model answer accuracy.

### Added and changed
- Governed multi-goal execution and delivery, attachment capability recovery,
  reviewed Skill package inspection, and a default-off AIHOT read adapter.
- An authorized Skill shortcut menu in chat, Thinking Orb progress beside the
  assistant label, clickable processing details, and clearer workspace,
  knowledge-base access and administration interfaces.
- Unified API, web and desktop package/lockfile versions at **0.5.1**.
- Updated contracts, operating guidance, regression cases and troubleshooting
  records; local databases and temporary agent plans remain excluded.

### Fixed
- Attachment/context artifact revision binding, presentation requests being
  misclassified as standalone reports, and default knowledge-source selection.
- Network/source-policy denials being mislabeled as routing failures, incorrect
  early terminal stages and elapsed time, and unsafe exception-detail logging.

### Verification and known limits
- Release checks and exact results are recorded in
  `docs/reports/2026-10-10-v0.5.1-release.md`.
- The latest real company-introduction retest passed the approved source-purpose
  checks, then stopped at model destination validation (`egress_destination_denied`):
  the GLM domain still resolved to Fake-IP. Network modifications are paused at
  the owner's request; this release does not resolve that environmental blocker.
- Production business-query registration and business-date evidence review
  remain separate acceptance requirements. Credentials, local grants, databases,
  uploads and local runtime configuration are not published.

## [0.5.0] — 2026-09-10

Consolidated development release for the attachment workspace, governed
reporting, routing/execution improvements and security fixes accumulated since
0.4.0. This tag records the source state; it does not expand production
permissions or approve a rollout gate.

### Added
- **Attachment workspace**: asynchronous upload/parse jobs, session-owned
  attachment catalog, find/preview/download/delete flows and execution progress.
  Deleting a conversation removes its attachments; the catalog aggregates
  surviving conversations.
- **Fixed attachment analysis template**: conclusion, document overview, core
  findings and audience-grouped actions, with notices at the end. Each
  recommendation is verified separately against its actual factual premises.
  Completed analysis can be reused for the same authorized inputs and template
  version; an explicit reanalysis action refreshes it.
- **Governed reporting**: versioned report request/snapshot/delivery contracts,
  standard report periods, historical-analysis reuse, recurring schedule control,
  report notifications and consistent HTML/PDF/XLSX/CSV delivery.
- **Administration and diagnostics**: revised overview dashboard, account-filtered
  question/answer diagnostics and an audited recovery script for missing query logs.
- Updated API/architecture decisions, interactive architecture diagram sources,
  implementation plans, synthetic report examples and verification records.

### Changed
- Consolidated query routing, authoritative conversation context and bounded
  execution planning on the existing five-layer runtime chain.
- Tightened selected knowledge-skill scope, typed evidence/analysis/delivery
  contracts and failure/progress propagation.
- Aligned API, web and desktop package versions at **0.5.0**. Added local artifact
  exclusions for test databases, uploads, backups and real business report exports.

### Fixed
- Account/session isolation races, missing stream completion handling, synchronous
  I/O blocking, clarification continuity and misleading partial-failure outcomes.
- Attachment summaries losing recommendation groups after one statement fails
  verification; fixed template output preserves only individually verified content.
- Desktop startup/database readiness handling and Oracle initialization isolation.
- Query logging gaps in the primary chat path and report export/preview integrity.

### Upgrade and verification
- The migration chain now includes **0036–0042**, with a single head
  `20260909_0042`. Back up an existing database before applying `alembic upgrade head`.
- New capability switches retain safe disabled defaults in `.env.example`;
  local credentials, `.env` and the local YAML configuration are not published.
  See the operating guide for dependencies and rollback behavior.
- Release checks: **294 backend**, **219 frontend**, **86 affected evaluation**
  and **17 desktop** tests passed; web build passed. No new full regression run.
  Details: `docs/reports/2026-09-10-v0.5.0-release.md`.
- **Known limitation:** the latest real GLM attachment proposal checks timed out
  at 60 seconds. Local template/reuse tests pass, but real-model end-to-end
  acceptance remains unverified. Production rollout and broader user access
  remain separate owner decisions.

## [0.4.0] — 2026-08-31

Development release that consolidates the governed analytics work and the
authorization / knowledge-base hardening work for continued verification.

### Governed analytics and delivery
- Completed the sales-and-logistics analytics contracts, source bindings,
  execution, evidence, analysis, delivery, and ordinary-chat integration.
- Added reproducible read-only data observations, governed metric vocabulary,
  profile-driven quality gates, versioned artifacts, and delivery receipts.

### Authorization and knowledge-base hardening
- Added formal RBAC, department membership, resource authorization, effective
  access explanation, API-boundary capability checks, access review, and
  guarded legacy adapters.
- Added knowledge-base isolation, readable-catalog controls, profile drafting,
  release lifecycle work, related administration views, API contracts, tests,
  and operational documentation.

### Release note
- This is a development release. Resource-authorization enforcement remains
  subject to the documented P0/P1 security remediation and human cutover gate.

## [0.3.0] — 2026-08-20

Major governed-runtime and knowledge-base release. This version makes
knowledge-base content immutable and request-pinned, moves authorization and
resource selection to the server, and consolidates the active development
branches on `main`.

### Knowledge-base release and snapshot lifecycle
- Added immutable document revisions, content versions, profile/index
  artifacts, knowledge-base releases, validation, CAS activation, rollback,
  retention planning, recovery controls, and Alembic-backed persistence.
- Added request-level authorized knowledge-base snapshots so retrieval stays on
  the exact release and index versions selected at request start, including
  access revalidation before retrieval, Evidence admission, and Delivery.
- Added versioned document enable/disable operations through candidate release
  construction instead of mutating an active index in place.

### Server-owned authorization and cross-library retrieval
- Added canonical department/organization query grants and request-time scope
  projection; ownership and client-supplied resource identifiers never become
  implicit authorization.
- Added eligible knowledge-base resolution, exact pinned targets, bounded
  concurrent retrieval across up to ten authorized libraries, RRF evidence
  fusion, deterministic provenance, and fail-closed partial-failure handling.
- Removed ordinary-user manual knowledge-base selection from the primary chat
  flow. The server now owns the authorized candidate set and exact retrieval
  targets; semantic profile reranking remains separately feature-gated.

### Query, entity, business, and delivery capabilities
- Integrated GLM structured query understanding with controlled goals,
  clarification, direct-answer-without-tools, and deterministic business-slot
  precedence.
- Added versioned Entity Registry contracts, persistence, administration,
  runtime publication, matching, and execution-filter extension points without
  hard-coding customer database mappings.
- Restored the governed database lookup, descriptive business analytics,
  hybrid compatibility, workspace-routing, report APIs, and corresponding web
  views on the unified chat ingress. Document RAG remains the only path with a
  complete Execution -> Evidence -> Analysis -> Delivery closure; compatibility
  paths and unfinished production connectors are explicitly identified in the
  operating guide.

### Engineering and release consolidation
- Reconciled every local development branch into `main`, including
  patch-equivalent and duplicate cleanup histories, without reintroducing the
  retired Shadow/Comparison/Canary sidecars.
- Updated the system operating guide, architecture views, release/runbook
  references, engineering memory, troubleshooting guidance, shared contracts,
  and frontend tests for the consolidated runtime.

## [0.2.4] — 2026-08-13

Maintenance and delivery release. This version retires redundant experimental
and comparison sidecars, strengthens governed document ingestion and report
delivery, and records the next Query Routing upgrade boundary.

### Capability simplification
- Removed the model-experiment, retrieval-evaluation, execution/evidence
  comparison, analysis-shadow review, route-plan shadow, context-budget and
  quality-cutover capability families together with their console entries,
  APIs, persistence stores, tests, and documentation.
- Kept the live governed five-layer runtime and its authorization, evidence,
  citation, audit, and rollback controls intact while removing the retired
  sidecars.

### Document and report delivery hardening
- Improved text-first ingestion, spreadsheet normalization, evidence building,
  index publishing, and retrieval verification with typed boundaries and
  migration coverage.
- Added governed report-narrative persistence and finalization, and refined
  HTML, PDF, XLSX, and visual-audit report artifacts.
- Updated the operating guide, migration handoffs, configuration mirrors, and
  regression coverage to reflect the live runtime boundaries.

### Next routing milestone
- Added the owner-approved Query Understanding Brain V1 design and execution
  plan: GLM-5.1 structured understanding at Query Routing, six first-stage
  intent families, compound goals, controlled clarification/refusal, and no
  LangGraph migration in this release.

## [0.2.3] — 2026-07-25

Third post-0.2.0 development release. This release closes the governed
four-layer baseline through Analysis Shadow, adds an auditable human evaluation
gate, and freezes the next Analysis-to-Delivery contract before the future
LangGraph migration.

### Governed four-layer runtime baseline
- Completed the Query Routing QR-09 through QR-12 review cycle, including
  authoritative pending clarification state, RoutePlan shadow comparison,
  compatibility cutover controls, owner-gated pilot checks, and deterministic
  rollback behavior.
- Stabilized the Query Routing-to-Execution boundary with trusted
  `QueryEnvelope`, bounded goals, authorized-scope grants, runtime profile and
  release bindings, fail-closed prerequisites, and restricted replay.
- Added the Execution-to-Evidence shadow boundary with typed capability
  invocation, source provenance, sufficiency and conflict decisions, comparison
  records, safe database-slot controls, and pilot-gate documentation.
- Added runtime-neutral Analysis directives, verified snapshots, claim/evidence
  closure, Analysis Shadow comparison, and an administrator console that keeps
  the legacy answer path authoritative during evaluation.

### Analysis Shadow evaluation and review gate
- Added deterministic `AnalysisShadowEvaluation` contracts and service logic
  for routing, evidence, analysis, and delivery diagnostics without invoking an
  LLM or customer data source.
- Added SQLite-backed, revision-controlled administrator reviews with
  better/equivalent/worse judgements, layer attribution, retention, audit-first
  writes, and an Alembic migration.
- Added versioned shared types and protected admin APIs for evaluation summary,
  filtering, detail inspection, and review updates.
- Extended the Analysis Shadow console with Chinese review terminology,
  automatic diagnostics, layer metrics, review filters, concurrency-safe edits,
  and truthful disabled/degraded states.
- Added an owner-threshold, read-only pilot gate that returns PASS, INCOMPLETE,
  or FAIL and never promotes samples to train/golden data automatically.
- Added `FF_V2_ANALYSIS_SHADOW_REVIEW_V1`; safe templates default to `false`,
  the local full-verification profile is explicitly enabled, and disabling the
  flag removes only evaluation/review APIs.

### Delivery and frontend contract design
- Published proposed, LangGraph-ready contracts for
  `AnalysisOutputEnvelopeV1`, `DeliveryPlanV1`, and `AnswerViewModelV1`.
- Defined evidence-bound data views, deterministic delivery planning, typed
  frontend blocks, artifact references, reducer invariants, checkpoint-safe
  graph projections, accessibility states, and report/export consistency.
- Kept Delivery as an Analysis-owned delivery boundary rather than introducing
  a fifth data-processing chain; these documents freeze the next implementation
  boundary but do not switch the live answer path in this release.

### Frontend, reliability, and operating guidance
- Restored live streamed answer rendering and added the management narrative
  report template on top of the governed context/analysis pipeline.
- Added the Analysis Shadow console, tightened dense workbench layouts, and
  documented the project-adapted enterprise UI design and accessibility rules.
- Expanded configuration synchronization, SQLite persistence, API, domain,
  console, pilot-gate, rollback, and architecture coverage.
- Updated the system operating guide, current-runtime architecture, migration
  handoffs, pilot checklists, and daily engineering record.

> Version note: `v0.2.1` and `v0.2.2` were internal untagged development
> milestones. The repository advances directly from public `v0.2.0` to
> `v0.2.3`; no historical tag is retroactively attached to an ambiguous commit.

## [0.2.0] — 2026-07-17

Second tagged release. This release turns the V2 retrieval foundation into a
private-deployment business workspace that combines governed enterprise
knowledge retrieval, deterministic descriptive analytics, immutable business
reports, and an operator-facing observability console.

### Unified workspace and governed analytics
- Consolidated knowledge retrieval, governed business analytics, and ordinary
  dialogue behind one workspace with deterministic routing first and a bounded
  LLM fallback.
- Added session-aware query planning, history recall, explicit workspace mode,
  selectable knowledge bases, and hybrid knowledge/data answer paths.
- Added the sales semantic layer, deterministic descriptive analytics, golden
  validation cases, Decimal-preserving API contracts, and real LF_CESHI
  validation-snapshot support without enabling a default production DB path.
- Added structured KPI, chart, table, detail-pagination, narrative, evidence,
  and processing-stage output for business questions.

### Identity, frontend, and operations
- Replaced API-key-only entry with username/password sessions, first-admin
  bootstrap, user administration, lockout controls, and SQLite-backed identity
  persistence ready for a later MySQL adapter.
- Refined the unified dialogue layout, streaming/thinking feedback, citation
  drawer, processing trace, knowledge-base controls, report preview, and
  administrator console views.
- Connected overview, live trace, bad-case, knowledge-health, and audit views
  to persisted runtime data and improved trace ordering and bounded scrolling.

### Report service and export rendering
- Added six-period report generation, immutable versioned ReportSnapshot
  persistence, report preview contracts, and governed snapshot access.
- Added Markdown, HTML, CSV, and business-oriented multi-sheet XLSX exports
  generated only from frozen snapshot content.
- Added formal HTML/CSS report templates with KPI, chart, table, narrative, and
  paginated detail sections sharing one ReportRenderModel.
- Added feature-gated asynchronous PDF export through Playwright Chromium with
  SQLite artifact states, idempotent reuse, atomic persistence, hash checks,
  network isolation, timeout/concurrency/size limits, audit records, health
  checks, frontend polling, retries, and download support.
- PDF remains disabled by default and requires explicitly provisioned Chromium;
  application startup never downloads browser binaries.

### Reliability and release readiness
- Completed retrieval reliability, answer-budget, map-reduce persistence, and
  answer-strategy workflows while preserving the frozen SSE and citation
  contracts.
- Expanded backend, frontend, migration, renderer, permission, persistence,
  smoke, and regression coverage, including a real Chromium 2019-vs-2020
  HTML/PDF/XLSX consistency run.
- Added deployment, architecture, implementation-report, engineering-memory,
  troubleshooting, and next-stage operating-analysis-agent planning documents.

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
- The V1↔V2 shadow-compare was only an unconnected report shape, was never run
  against live mirrored traffic, and was retired with its gray-release skeleton
  in v0.2.4.
- No automated CI pipeline yet (tests are run manually before every commit;
  see `AGENTS.md` review gates).

### Where to read more
- `docs/reports/p0_report.md` … `p9_report.md` — phase-by-phase evidence.
- `docs/decisions/answer_budget_master_plan.md` — the 6-batch architecture plan.
- `docs/learning/engineering-memory.md` — deep-dive writeups of the core
  architectural decisions, with verification evidence.
- `docs/learning/troubleshooting-playbook.md` — real production bugs, root
  causes, and reusable fixes.

[0.5.1]: https://github.com/luf583364/enterprise-rag-v2/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/luf583364/enterprise-rag-v2/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/luf583364/enterprise-rag-v2/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/luf583364/enterprise-rag-v2/compare/v0.2.4...v0.3.0
[0.2.4]: https://github.com/luf583364/enterprise-rag-v2/compare/v0.2.3...v0.2.4
[0.2.3]: https://github.com/luf583364/enterprise-rag-v2/compare/v0.2.0...v0.2.3
[0.2.0]: https://github.com/luf583364/enterprise-rag-v2/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/luf583364/enterprise-rag-v2/tree/v0.1.0
