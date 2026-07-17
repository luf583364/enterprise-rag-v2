# Evidence Judge、Delta Replan 与 Verified Snapshot 实施计划

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 判断复合执行产生的证据是否足够，缺什么只补什么；只把验证过的 Claim 固化为唯一 Verified Analysis Snapshot，并基于它规划所有前端与报告交付。

**Architecture:** Sufficiency Judge 是确定性函数，检查 requirement 覆盖、权限、实体/时间、时效、冲突与新增证据。Delta Replanner 只能针对缺失 requirement 生成最小 DAG 增量。Claim Verifier 后由 Snapshot Builder 创建 immutable VAS；Delivery Planner 读取 VAS 与 DeliverableSpec，构建 inline、异步 report 或 action，最终合流为 DeliveryBundle。

**Tech Stack:** Pydantic v2、现有 QueryBudget、Reporting、pytest。

---

## Task 1: Sufficiency Judge 与 Delta Replanner

**Files:**
- Create: `apps/api/app/domain/agent_run/sufficiency.py`
- Create: `apps/api/app/domain/agent_run/delta_replanner.py`
- Modify: `apps/api/app/application/operating_analysis_service.py`
- Test: `apps/api/app/tests/test_evidence_sufficiency.py`, `apps/api/app/tests/test_delta_replanner.py`

1. 先写失败测试：缺 customer contribution 只补 analytics 节点；缺同期项目资料只补 knowledge 节点；无新增证据、冲突、权限拒绝、超预算必须停止。
2. Judge 输出 `sufficient|requery|clarify|conflict|stop_with_limitations` 和逐 requirement coverage。
3. Delta Replanner 不能重跑完整计划、不能新增未批准工具、最多执行冻结的 replan 次数。

## Task 2: Claim Builder、Verifier 与 Verified Snapshot Builder

**Files:**
- Create: `apps/api/app/domain/agent_run/claims.py`
- Create: `apps/api/app/domain/agent_run/claim_verifier.py`
- Create: `apps/api/app/application/verified_snapshot_builder.py`
- Test: `apps/api/app/tests/test_claim_verifier.py`, `apps/api/app/tests/test_verified_snapshot_builder.py`

1. `AnalysisClaim` 必须有 evidence ids、数字、entity/period/data_as_of、类型和验证状态。
2. Verifier 检查数字回指、实体/时间、freshness/conflict、权限与禁止因果措辞；不支持结论降级 hypothesis/limitation。
3. Snapshot Builder 固化 verified claims、Evidence refs、KPI、Chart Specs、表格预览、limitations、data_as_of、版本和 hash；LLM 润色只能消费该投影。

## Task 3: Delivery Planner、Report Job 与 DeliveryBundle

**Files:**
- Create: `apps/api/app/domain/agent_run/snapshot.py`
- Create: `apps/api/app/domain/agent_run/delivery.py`
- Create: `apps/api/app/application/delivery_planner.py`
- Create: `apps/api/app/application/inline_presentation_builder.py`
- Create: `apps/api/app/application/answer_composer.py`
- Modify: `apps/api/app/application/report_service.py:80`
- Modify: `apps/api/app/domain/reporting/snapshot.py:33`
- Test: `apps/api/app/tests/test_delivery_planner.py`, `apps/api/app/tests/test_delivery_bundle.py`, `apps/api/app/tests/test_report_service.py`

1. Delivery Planner 按 `DeliverableSpec` 决定 `answer_only`、`inline_analysis`、`report_only`、`analysis_and_report`；只有明确“报告/报表”才 `report_mode=auto`，趋势/分析默认 `offer`，只画图不创建 Report Job。
2. Inline Presentation Builder 和 Answer Composer 只读 VAS；Report Generator 只读 VAS 并创建可异步完成的 Report Job，不能重新查询/补证据。
3. `DeliveryBundle` 合并 inline response、report reference、actions 与 `ready|partial_ready|report_running|failed` 状态；前端以它为唯一渲染输入。
4. “生成完整报告” action 必须携带 `verified_snapshot_id` 回到 Delivery Planner；报表失败只令 bundle `partial_ready`，保留已展示分析且不得重跑 DAG。
5. 测试 rejected claim、未引用数字或冲突事实都不能进入任何交付；测试显式报表先显示 inline 后异步 ready。

## Gate、报告与回滚

- Gate：required evidence 不足时不强答；replan 最小化；每个输出数字可回指；同一 VAS 驱动 inline、ReportSnapshot 与导出；报告失败不影响 inline 分析。
- 报告：`docs/reports/operating-analysis-agent/04_judge_claim_snapshot_gate.md`。
- 禁止：自由重规划、未验证 claim 输出、报告重新访问客户源库。
- 回滚：关闭 AgentRun delivery flag，使用既有回答/ReportSnapshot 路径。
## 共享上下文边界

Evidence Sufficiency Judge、Delta Replanner、Claim Builder、Verified Analysis Snapshot Builder 与 Delivery Planner 不读取会话历史，也不得调用任何记忆选择器。它们只沿用 `agent_run_id`、`context_packet_id`、ExecutionPlan 与 Evidence Bundle；因此补计划、生成报告或重试交付均不会重新计算记忆，亦不会改变已经冻结的 RAG 行为和日志。
