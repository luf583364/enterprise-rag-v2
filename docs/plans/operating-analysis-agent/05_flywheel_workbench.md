# AgentRun Trace、审核工作台与 RAG Shadow 后置准入计划

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 让每个 AgentRun 从理解、路由、计划、工具、证据、结论到交付可审计、可人工复核；保留 RAG LoRA Shadow 的最终架构接口，但不让它阻塞或影响客户试点。

**Architecture:** 复用 QueryLog/Span/Audit/BadCaseStore/DatasetRegistry，新增 AgentRun Trace 关联而不是第二套观测系统。RAG LoRA Shadow 只在未来独立准入后读取 RouterInputSnapshot、预测并停止，写入 Comparison Record；它不触发工具、不改 Main Router 结果。

**Tech Stack:** SQLAlchemy/Alembic、Pydantic v2、Vue console、pytest/Vitest。

---

## Task 1: AgentRun Trace 与安全采集

**Files:**
- Create: `apps/api/app/domain/agent_run/trace.py`
- Modify: `apps/api/app/domain/observability/models.py:36`
- Modify: `apps/api/app/infrastructure/persistence/tables.py`
- Create: `apps/api/alembic/versions/<revision>_agent_run_trace.py`
- Test: `apps/api/app/tests/test_agent_run_trace.py`

1. 记录 agent_run/request/session、context mode、understanding/policy/router/plan versions、tool call ids、coverage、replan、stop reason、claim count、delivery mode、VAS id、report job/status、release、latency。
2. 只保存 hash、reason code、计数与版本；禁止完整 query、memory、原始 DB rows、全文档、Secret、chain-of-thought。
3. Trace/Audit 写入失败不能影响用户回答或执行预算清理。

## Task 2: Bad Case 审核与回归资产

**Files:**
- Modify: `apps/api/app/domain/observability/badcase.py:42`
- Modify: `apps/api/app/api/observability.py`
- Modify: `apps/api/app/schemas/console.py`
- Modify: `apps/web/src/modules/console/pages/BadCasesPage.vue`
- Create: `apps/web/src/modules/console/pages/AgentRunTracePage.vue`
- Create: `tests/evaluation/operating_analysis_golden_cases.jsonl`
- Test: `apps/api/app/tests/test_agent_run_badcase.py`, `apps/web/src/modules/console/pages/AgentRunTracePage.test.ts`

1. 支持 understanding/routing/planning/tool/evidence/claim/delivery/report 错误类型；审查者可给 expected outcome 和 repair class。
2. golden/holdout 仅用于评测，隔离校验 exact/normalized/Jaccard；客户数据不得导出到仓库或 prompt example。
3. 控制台展示脱敏 trace 和证据覆盖，普通用户不可访问内部审核面。

## Task 3: RAG LoRA Shadow 的后置准入（不在客户试点前实施）

**Files:**
- Reuse after approval: `docs/plans/router-shadow-flywheel/`
- Future create only after owner approval: `apps/api/app/application/rag_router_shadow_service.py`, `apps/api/app/domain/agent_run/router_comparison.py`
- Future test: `apps/api/app/tests/test_rag_router_shadow.py`

1. 前置条件：模型/基座/标签映射/提示词版本/超时/数据集/holdout 由业主确认，且 RAG 域标签与主 Router 五值可映射。
2. 只读取 `RouterInputSnapshot`；输出 `RouterComparisonRecord`，不得调用 Analytics、DB、Knowledge、Report 工具。
3. 任何模型失败/超时/OOM fail-open；主路由与客户回答字节级不受影响。是否启用 Shadow、是否训练或晋升，均为试点后独立业主决策。

## Gate、报告与回滚

- Gate：AgentRun 可端到端关联；审计零敏感明文；审核 RBAC 与 holdout 隔离通过。Shadow 无实施 gate，不阻塞 Batch 6。
- 报告：`docs/reports/operating-analysis-agent/05_trace_review_gate.md`；若未来 Shadow 获准，另出 comparison 报告。
- 回滚：关闭 Trace/Review flag 不影响主链；未来 Shadow 只需关独立 flag。
## 共享上下文追踪补充

Trace 增加 `context_packet_id`、context mode、选择轮次计数/模式/token 计数和上下文实现版本；只存计数、hash、reason code 与版本，禁止保存记忆明文、原始 DB rows、完整文档或 chain-of-thought。

Bad Case 新增 `memory_selection_count_error` 与 `rag_context_parity_error`。Trace 可关联同一份 ContextPacket，但不得替换 QueryLog、Span、Audit 的既有字段或事件名称；trace 写入失败不得影响 RAG 回答或预算清理。
