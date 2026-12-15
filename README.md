# enterprise-rag-v2

[打开交互演示](https://trade-desk-rag-lab-261210.shuker001.chatgpt.site/login?v=0.5.2) · 点击「进入工作台」，在智能对话中选择一个合成场景。展开回答上方的处理记录，可以查看自动选库、引用、主 Agent 派工与子 Agent 执行。

| 场景 | 可以体验的功能 |
| --- | --- |
| 跨库知识问答 | 从两座已发布的知识库自动选库，查看回答依据和引用原文 |
| 多 Agent 生成报告 | 销售、物流与知识子任务分工，报表子助手汇总经营报告 |
| 业务指标比较与澄清 | 核对季度数据和口径，补齐时间条件后继续查询 |
| 模型选择与用途分配 | 切换模拟回答模型和推理等级，在配置页调整临时草稿 |

演示数据在浏览器内运行，覆盖 336 笔订单、420 票发运、168 条外贸记录和两座知识库。业务看板、知识库试检索及管理页面也可体验。详见 [演示说明](apps/web/showcase/README.md)。

**Current release: `v0.5.2`** · Enterprise AI assistant for governed RAG,
business-data lookup, descriptive analytics, and report delivery. Clean rebuild
of V1 (`E:/TraeWorkStation/AICustomerService/demo`, frozen at tag
`v1-baseline`).

- **Governance & rules:** [AGENTS.md](AGENTS.md) — read first.
- **Changelog:** [CHANGELOG.md](CHANGELOG.md) — what's in each release.
- **Plan & problem inventory:** Obsidian `东华能源智能客服与知识库管理系统/V2版本_1.md`
  (整合计划 + 三方分工) and `V2版本_2.md` (实战问题统计 + 修复包).
- **Status:** the governed
  `Query Routing -> Execution -> Evidence -> Analysis -> Delivery` architecture
  is the authoritative main chain. The current release consolidates the attachment
  workspace, governed Skill ingress, assistant UI, routing and execution diagnostics,
  while retaining immutable knowledge-base releases, request-pinned multi-KB
  retrieval, server-owned authorization and resource selection. Per-capability cutover status is recorded in the
  operating guide and must not be inferred from the five-layer architecture
  definition alone.
- **Release policy:** public tags, internal version milestones, and their
  cumulative feature summaries are appended below. Full details and limitations
  remain in [CHANGELOG.md](CHANGELOG.md).

## Version history

[Browse the GitHub version tags](https://github.com/luf583364/enterprise-rag-v2/tags) ·
[Integration history since v0.5.1](CHANGELOG.md#integration-history-since-v051).

### v0.5.2 — 2026-12-15 · current public release

- Adds Supervisor task orchestration, delegated report generation, and traceable answer evidence.
- Updates sales and logistics snapshot queries, knowledge-base publishing and recovery, and model configuration.
- Expands the public demo with cross-library Q&A, multi-agent reports, and simulated model selection.
- Refreshes model names when the official version changes, keeps custom names and supports search by version.
- [Release tag](https://github.com/luf583364/enterprise-rag-v2/tree/v0.5.2) · [Changes since v0.5.1](https://github.com/luf583364/enterprise-rag-v2/compare/v0.5.1...v0.5.2)

### Main branch integration milestones since v0.5.1

- **2026-10-17** · Made environment-provided models visible in settings and simplified the conversation home and sidebar. [PR #2](https://github.com/luf583364/enterprise-rag-v2/pull/2)
- **2026-10-21** · Integrated authorized sales and logistics queries, an offline trade dashboard for administrators, and chat and identity updates. [PR #3](https://github.com/luf583364/enterprise-rag-v2/pull/3)
- **2026-11-11** · Integrated Agent task resumption, attachment reading and verification, governed business queries, and updates to the chat, admin, and desktop workspaces. [PR #4](https://github.com/luf583364/enterprise-rag-v2/pull/4)
- **2026-11-12 to 2026-12-11** · Stabilized navigation and workbook regression tests and added the public demo entry to the project homepage. [Changes and verification](CHANGELOG.md#main-branch)

### v0.5.1 — 2026-10-10

- Added reviewed Skill-package ingress and a default-off read-only AIHOT adapter.
- Added authorized chat Skill shortcuts, Thinking Orb beside the assistant label,
  clickable processing details, and knowledge-permission and console UI updates.
- Fixed attachment routing and context-artifact revisions, and clarified network
  and source-permission refusal diagnostics without bypassing data controls.
- Records the current source state; live model connectivity remains blocked by
  Fake-IP resolution, and the owner has paused network fixes. See the
  [release checks](docs/reports/2026-10-10-v0.5.1-release.md) for validation and limitations.

### v0.5.0 — 2026-09-10 · public release

- Added the session-owned attachment workspace, asynchronous parsing, fixed
  analysis template, authorized result reuse, and explicit reanalysis.
- Consolidated governed report generation, recurring schedules, notifications,
  and HTML/PDF/XLSX/CSV delivery.
- Improved routing, bounded execution, administration, and account-filtered
  question/answer diagnostics while preserving the five-layer control chain.
- Records the existing development release; production permissions and rollout
  gates remain separate. See the changelog for its full scope and limitations.

### v0.4.0 — 2026-08-31 · public release

- Completed the governed sales-and-logistics analytics contracts, execution,
  evidence, analysis, delivery, and ordinary-chat integration.
- Added formal RBAC, department membership, resource authorization, effective
  access explanation, API capability checks, and access-review operations.
- Strengthened knowledge-base isolation, readable-catalog controls, profile
  drafting, release lifecycle administration, and related regression coverage.
- Retains resource-authorization enforcement behind the documented P0/P1
  remediation and owner-controlled cutover gate.

### v0.3.0 — 2026-08-20 · public release

- Added immutable document revisions, content/profile/index versions,
  knowledge-base releases, CAS activation/rollback, and request-level snapshot
  pinning.
- Added department/organization query grants, eligible knowledge-base
  resolution, exact multi-KB targets, bounded concurrent retrieval, RRF
  evidence fusion, and server-owned automatic resource selection.
- Integrated structured GLM query understanding and versioned entity-registry
  control contracts, and restored governed database, business analytics,
  hybrid compatibility, workspace-routing, and report interfaces on the single
  chat ingress.
- Kept Document RAG as the only fully closed five-layer data path; the operating
  guide explicitly labels the remaining compatibility and control-plane seams.

### v0.2.4 — 2026-08-13 · public release

- Retired redundant model-experiment, retrieval-evaluation, comparison,
  shadow-review, context-budget, and quality-cutover capability families.
- Strengthened governed document ingestion and report delivery while keeping
  the live data-control boundaries intact.
- Recorded the owner-approved Query Understanding Brain V1 boundary without a
  LangGraph migration in this release.

### v0.2.3 — 2026-07-25 · public release

- Closed the governed four-layer runtime baseline through Analysis Shadow.
- Added deterministic Analysis Shadow evaluation, SQLite-backed administrator
  review, audit-first writes, concurrency control, and owner-gated pilot checks.
- Published the proposed LangGraph-ready `AnalysisOutputEnvelopeV1`,
  `DeliveryPlanV1`, and `AnswerViewModelV1` contracts without switching the
  live answer path.

### v0.2.2 — 2026-07-24 · internal milestone, not tagged

- Completed the QR-09 through QR-12 review cycle and the
  Execution-to-Evidence compatibility baseline.
- Added Analysis directives, verified snapshot/claim closure, Analysis Shadow
  comparison, and the operator comparison console.

### v0.2.1 — 2026-07-18 · internal milestone, not tagged

- Integrated governed context and analysis foundations on `main`.
- Added management narrative reporting and restored live streamed answer
  rendering after the runtime refactor.

### v0.2.0 — 2026-07-17 · public release

- Unified enterprise knowledge retrieval, governed business analytics, report
  snapshots/exports, identity, and the administrator observability workspace.
- Added immutable release/data provenance and the initial production-readiness
  regression baseline.

### v0.1.0 — 2026-07-10 · public release

- Established the clean V2 rebuild with chat/RAG, document ingestion,
  governed database access, citations, observability, and the offline bad-case
  flywheel.

## What's here

- **Chat**: SSE-streamed multi-turn Q&A over documents and governed business
  data, with deterministic context resolution, an LLM follow-up rewriter,
  compound-question decomposition, and query-type-aware retrieval/output
  budgets (see "Answer-quality architecture" in the changelog).
- **Knowledge base**: async document ingestion (PDF/DOCX/XLSX/TXT/MD, optional
  OCR), a table-fact index for structured spec/model data, per-KB index
  versioning.
- **Governed DB access**: natural-language-to-query over a fixed catalog —
  no free-text SQL reaches the database, every query is audited.
- **Observability & governance**: query trace, execution spans, a bad-case
  review loop feeding a frozen regression set, offline experiments with real
  IR metrics, release snapshots with reproducible `release_id` stamping.
- **Admin console**: overview KPIs, live trace, bad-case review, model
  experiments, retrieval analysis, release management, governance views.

## Layout

```
apps/api     FastAPI backend (app/{api,schemas,application,domain,infrastructure,core,tests})
apps/web     Vue 3 + Vite frontend shell
apps/desktop Electron development shell for the existing FastAPI + Vite stack
packages/shared-types   Canonical TS types (SSE event contract, chat DTOs)
data         raw_documents (copy) · migrated · evaluation · legacy_backup · generated_indexes (rebuilt)
scripts      migration · rebuild · maintenance
deploy       compose · nginx · docker
docs         architecture · migration · api · decisions
tests        integration · e2e · evaluation
```

## Quick start

Backend:
```powershell
cd apps\api
python -m venv .venv; .\.venv\Scripts\pip install -e .
copy ..\..\.env.example ..\..\.env
.\.venv\Scripts\python -m app.main          # or: uvicorn app.main:app --port 5100
# health: http://127.0.0.1:5100/healthz
```

Frontend:
```powershell
cd apps\web
npm install
npm run dev                                  # http://127.0.0.1:5173
```

Development desktop client (Windows):
```powershell
cd apps\desktop
npm install                                  # first run only
cd ..\..
.\start-desktop-dev.ps1
```

The desktop entry verifies local Node.js, npm, and Electron dependencies, then
opens the existing Vue application in Electron while FastAPI and Vite remain in
development mode. It does not install dependencies automatically, require
administrator rights, build an installer, or create a desktop shortcut. See
[apps/desktop/README.md](apps/desktop/README.md) for screenshots, developer
tools, logs, and process ownership behavior.
