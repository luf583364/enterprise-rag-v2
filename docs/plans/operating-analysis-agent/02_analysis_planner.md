# Analysis Planner、ExecutionPlan 与预算实施计划

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 把已批准的路由理解编译为可验证的单一计划或复合 DAG，并在执行前冻结工具权限、依赖和预算。

**Architecture:** `AnalysisPlanner` 接收 Batch 1 的 `RoutingDecision` 与已解析实体/时间；LLM 可提出受 schema 限制的步骤候选，但模板编译器和 Plan Validator 才能生成可执行计划。`ExecutionBudgetController` 在调度前保留预算、在调度中原子扣减。

**Tech Stack:** Pydantic v2、既有 `AnalyticsPlanner`、Metric/Dimension Registry、ProductIdentity、Query Catalog、pytest。

---

## 冻结模型

```python
class AnalysisPlan(BaseModel):
    plan_id: str
    goal: AnalysisGoal
    evidence_requirements: list[EvidenceRequirement]
    steps: list[AnalysisStep]
    budget: AgentExecutionBudget

class ExecutionPlan(BaseModel):
    execution_id: str
    shape: Literal["single", "composite"]
    nodes: list[ExecutionNode]
    dependencies: dict[str, list[str]]
    approved_capabilities: list[str]

class ExecutionNode(BaseModel):
    node_id: str
    tool_name: Literal["descriptive_analytics", "business_lookup", "knowledge_search", "report_generate"]
    inputs: dict
    depends_on: list[str]
    requirement_ids: list[str]
```

`single` 仅当一个已允许工具能覆盖所有 required evidence 时成立；否则是 `composite`。LLM 不得输出 SQL、表/列、role、连接信息或未注册 tool。

## Task 1: AnalysisGoal、需求与模板计划

**Files:**
- Create: `apps/api/app/domain/agent_run/planning.py`
- Modify: `apps/api/app/domain/analytics/planner.py:51`
- Modify: `apps/api/app/domain/analytics/product_identity.py`
- Test: `apps/api/app/tests/test_agent_analysis_planner.py`

1. 先写失败测试：产品表现、同比/环比、区域/客户贡献、解释性分析、报告生成、无时间/实体澄清。
2. 从 `RoutingDecision` 建立 `AnalysisGoal` 和 `EvidenceRequirement`；复用现有 metric/dimension/time/product registry，不复制业务口径。
3. 只允许已签字 template 生成步骤；LLM 候选只能选择 template/已注册 capability，未知值退澄清。

## Task 2: Single/Composite 判定与 Plan Validator

**Files:**
- Create: `apps/api/app/domain/agent_run/execution_plan.py`
- Create: `apps/api/app/domain/agent_run/plan_validator.py`
- Modify: `apps/api/app/application/operating_analysis_service.py`
- Test: `apps/api/app/tests/test_execution_plan_validator.py`

1. 测试：单一聚合分析→single；销量贡献+同期项目资料→composite；报告必须依赖 verified snapshot；环依赖、未允许工具、跨权限数据源均拒绝。
2. 编译 DAG；只允许无依赖节点并行，后续节点必须等待依赖成功/可接受失败状态。
3. Validator 检查 DAG、capability、RBAC、Catalog、entity/time/source binding、requirement 覆盖、max calls 与 elapsed budget。

## Task 3: Execution Budget Controller 与兼容接线

**Files:**
- Create: `apps/api/app/domain/agent_run/budget.py`
- Modify: `apps/api/app/application/container.py`
- Modify: `apps/api/app/api/chat.py:35`
- Test: `apps/api/app/tests/test_execution_budget_controller.py`

1. 测试预算 reservation、并行节点原子扣减、超时、取消、分类调用上限和拒绝原因。
2. 预算只记录 token/调用数/时延/类别，不记录客户数据；超预算后进入 limitation，不触发隐式重试。
3. feature flag 关闭时保持既有 Business/Knowledge/Report 行为。

## Gate、报告与回滚

- Gate：所有计划 shape 可解释；复合 DAG 无环；单一/复合 golden cases 通过；0 个未批准工具节点。
- 报告：`docs/reports/operating-analysis-agent/02_planning_gate.md`。
- 禁止：自由 SQL、客户真实配置、隐式工具循环、未列出的数据库 schema 改动。
- 回滚：关闭 AgentRun planner flag，回退既有 `BusinessService`/Knowledge 流程。
## 共享上下文约束

Planner、Plan Validator 与 Delta Replanner 只接收上游的 `context_packet_id`、Resolved Understanding 和脱敏摘要。它们不得调用 `select_memory_window`、`select_working_memory`、`ConversationQueryAgent` 或任何 RAG 专用记忆入口；补证据时复用原包，不生成第二份会话上下文。
