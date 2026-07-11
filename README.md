# enterprise-rag-v2

**v0.1.0** · Enterprise AI customer-service / RAG platform. Clean rebuild of V1
(`E:/TraeWorkStation/AICustomerService/demo`, frozen at tag `v1-baseline`).

- **Governance & rules:** [AGENTS.md](AGENTS.md) — read first.
- **Changelog:** [CHANGELOG.md](CHANGELOG.md) — what's in each release.
- **Plan & problem inventory:** Obsidian `东华能源智能客服与知识库管理系统/V2版本_1.md`
  (整合计划 + 三方分工) and `V2版本_2.md` (实战问题统计 + 修复包).
- **Status:** phases P0–P9 landed, plus a 5-batch answer-quality architecture
  pass (token/retrieval budgets, working-memory selection, answer strategies).
  Chat pipeline, ingestion, DB governance, observability, and the admin console
  are all live; see [CHANGELOG.md](CHANGELOG.md) for the full breakdown and
  known limitations.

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
