# 端到端评测、客户数据库试点与发布实施计划

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 用 AgentRun 全链路黄金问题、客户预生产只读对拍、金丝雀、白名单试点和可验证回滚，将最终架构安全交付给客户。

**Architecture:** 评测覆盖 Context Packet、理解/策略、single/composite plan、调度、Evidence、Claim、VAS、DeliveryBundle 和异步报告；发布路径是匿名/Smoke → 客户预生产只读视图 → 内部金丝雀 → 客户白名单试点。RAG LoRA Shadow 不是本批前置条件。

**Tech Stack:** pytest、Vitest、tests/evaluation、feature flags、私有部署、Oracle/MySQL governed-query seam。

---

## Task 1: AgentRun E2E 黄金评测

**Files:**
- Modify: `tests/evaluation/README.md`
- Modify: `tests/evaluation/test_regression_v2.py`
- Create: `tests/evaluation/test_agent_run_e2e.py`
- Modify: `tests/evaluation/operating_analysis_golden_cases.jsonl`

1. 每例包含 query/history、expected context mode、workspace/task/policy、single/composite shape、DeliverableSpec、required evidence、allowed claims、limitations 与禁止模式。
2. 指标至少覆盖：理解/路由、澄清、计划覆盖和冗余、DAG 正确性、工具成功/数值、时效/冲突、claim support、过推断、VAS/inline/report 一致性、report_running/partial_ready、P95、replan/恢复。
3. 阈值由业主基于人工评审签字；未签字前只报告观测值。

## Task 2: 客户预生产只读接入与对拍

**Files:**
- Create: `docs/runbooks/customer-db-pilot-readiness.md`
- Create: `docs/reports/operating-analysis-agent/customer-pilot-readiness-template.md`
- Modify: `apps/api/config/application.example.yaml`
- Modify: `apps/api/app/core/app_config.py:28`
- Modify: `apps/api/app/domain/db/catalog.py:98`
- Test: `apps/api/app/tests/test_customer_db_readiness_config.py`, `apps/api/app/tests/test_db_catalog_policy.py`

1. DBA/业务/安全签字：只读专用账号、最小化视图、网络、TLS/钱包、Catalog、字段/指标/时效、RBAC/row/field policy、索引和超时。
2. 预生产对每条 Catalog 与复合计划抽样对拍，确认脱敏、行列权限、data_as_of、执行计划与资源上限；结果不提交仓库。
3. 演练凭据撤销、断库、超时、权限拒绝、schema 漂移、失败工具节点和 feature flag 回退；全部 fail closed。

## Task 3: 金丝雀、试点与回滚

**Files:**
- Modify: `apps/api/app/core/config.py:18`
- Modify: `apps/api/app/core/flags.py`
- Create: `docs/runbooks/operating-analysis-agent-rollout.md`
- Test: `apps/api/app/tests/test_agent_run_flags.py`

1. 默认关闭 Context/AgentRun/Planner/Executor/Delivery/Pilot flags；每层可独立关闭回退既有功能。
2. 金丝雀仅限内部角色/有限 workspace，与人工结果对拍；试点仅限白名单用户、签字 Catalog 和有限问题集。
3. P0 回归、安全/权限事件、数字对拍失败、持续 source unavailable 任一触发，立即关闭 pilot 并回退既有链路。

## 正式试点 Gate

- [ ] 基线脏改动归属，后端/前端/评测全绿。
- [ ] AgentRun 全链路 golden/holdout 和 P0 守护达到业主签字阈值。
- [ ] 客户数据库、语义映射、权限、时效、脱敏、审计和部署安全签字且预生产对拍通过。
- [ ] 单一与复合 DAG、缺证据 stop、断库/超时/撤权/回滚均演练通过；报告 Job 失败不重跑分析且 inline 结果可用。
- [ ] LLM 运行在客户私有受控环境，或已有书面数据出境授权。
- [ ] RAG LoRA Shadow 明确为后置独立事项，不影响试点开关或验收。

## 回滚

关闭顺序：Pilot → Delivery → Executor → Planner → Context/AgentRun；系统回退已有 Knowledge、Business 与 Report 服务。不得写客户源库，不删除客户审计或历史快照。
## 共享上下文试点评估补充

每条 E2E golden case 必须包含：query/history、预期 selector 调用次数（恒为 1）、预期 `effective_query`/`QueryPlan`，以及 RAG 回答、引用、历史召回、`QueryLog.working_memory_*`、`chat.memory` Span、SSE 事件类型/顺序/字段的冻结基线。

正式试点新增不可豁免 gate：同一 AgentRun 的短期记忆选择恰好一次；共享 ContextPacket 下的 RAG 功能和日志与基线等价。任一不等价、P0、权限事件、数字对拍失败或持续 source unavailable，立即关闭共享上下文/Pilot flag，回到既有 Knowledge、Business、Report 链路，不删除客户审计和历史快照。
