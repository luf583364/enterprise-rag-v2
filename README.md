# enterprise-rag-v2

V2 of the enterprise AI customer-service / RAG backend. Clean rebuild of V1
(`E:/TraeWorkStation/AICustomerService/demo`, frozen at tag `v1-baseline`).

- **Governance & rules:** [AGENTS.md](AGENTS.md) — read first.
- **Plan & problem inventory:** Obsidian `东华能源智能客服与知识库管理系统/V2版本_1.md`
  (整合计划 + 三方分工) and `V2版本_2.md` (实战问题统计 + 修复包).
- **Status:** Phase 0 skeleton. Backend health check + frontend shell run; the
  chat pipeline, retrieval, DB and observability are stubs filled in P1–P4.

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
