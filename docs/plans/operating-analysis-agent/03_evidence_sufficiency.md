# Plan Executor、工具结果与 Evidence Bundle 实施计划

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 按 ExecutionPlan 调度单一或复合工具调用，把所有结果标准化为 Tool Result Envelopes，再装配为权限与时效可验证的 Evidence Bundle。

**Architecture:** Scheduler 只执行已通过 Validator 的节点，独立节点可并行、依赖节点串行。三个工具 adapter 复用现有分析、受控业务查询和检索服务；任何工具都不能直接生成最终回答。Evidence Assembler 保持数据事实与文档证据分离。

**Tech Stack:** anyio、Pydantic v2、`BusinessService`、`DbService`、Retrieval、`CitationItem`、pytest。

---

## 冻结模型

```python
class ToolResultEnvelope(BaseModel):
    tool_call_id: str
    node_id: str
    tool_name: str
    status: Literal["ok", "empty", "denied", "failed", "timeout"]
    source_versions: dict[str, str]
    data_as_of: datetime | None
    permission_scope: str
    payload: dict | None
    error_code: str | None

class EvidenceBundle(BaseModel):
    bundle_id: str
    plan_id: str
    items: list[EvidenceItem]
    requirement_coverage: dict[str, str]
    tool_call_ids: list[str]
```

## Task 1: Executor/Scheduler 与 Tool adapters

**Files:**
- Create: `apps/api/app/application/plan_executor.py`
- Create: `apps/api/app/application/agent_tools.py`
- Modify: `apps/api/app/application/business_service.py:233`
- Modify: `apps/api/app/application/db_service.py`
- Modify: `apps/api/app/application/retrieval_service.py`
- Test: `apps/api/app/tests/test_plan_executor.py`, `apps/api/app/tests/test_agent_tools.py`

1. 写失败测试：single 只调用一个 tool；composite 的无依赖节点并行、依赖节点等待；取消/失败/超时不绕过预算。
2. 实现受控 `descriptive_analytics`、`business_lookup`、`knowledge_search` adapter；各自只能调用现有服务和 Policy/Catalog。
3. `report_generate` 不在此时访问源库，只在 Batch 4 的 verified snapshot 后启用。
4. 每次调用都返回 Envelope，包含 source version/data_as_of/permission/error；禁止返回 SQL、连接、原始未脱敏行。

## Task 2: Evidence Assembler 与 Bundle

**Files:**
- Create: `apps/api/app/domain/agent_run/evidence.py`
- Create: `apps/api/app/application/evidence_assembler.py`
- Modify: `apps/api/app/domain/retrieval/evidence.py:19`
- Modify: `apps/api/app/domain/analytics/enrichment.py:46`
- Test: `apps/api/app/tests/test_evidence_assembler.py`

1. 测试：analytics 结果生成 `fact_payload`；knowledge 结果保留 Citation/excerpt；无权限、无 data_as_of、无 Citation、跨实体/期间项不进入 Bundle。
2. 每项带 requirement id、source version、entity refs、period、scope、freshness 和 content hash。
3. 不能将总体/局部或不同期间的数值拼成同一事实；不把文档文本伪装为数据事实。

## Gate、报告与回滚

- Gate：DAG 调度顺序、并发、取消和预算可回归；每个 Evidence item 有来源/权限/时间；工具结果 0 次直出用户回答。
- 报告：`docs/reports/operating-analysis-agent/03_execution_evidence_gate.md`。
- 禁止：工具接收 SQL/table/column/path/connection/user role；不得改 `data/legacy_backup/`。
- 回滚：关闭 Executor flag，保留已有各服务的独立入口。
## 共享上下文补充

`ToolResultEnvelope` 必须关联 `agent_run_id` 和 `context_packet_id`。`knowledge_search` 的 Adapter 仅接收 `RagConversationContextAdapter` 输出及该引用；它不得选择、压缩或改写会话记忆。

为此写 spy 测试：完整单一或复合 DAG 内，同一 `agent_run_id` 的 selector 调用数严格为 1，Knowledge Search 子链为 0；RAG Tool 的 `effective_query`、检索请求、CitationItem 和既有 QueryLog/Span/SSE 契约与基线相同。若不相同，禁止将 Adapter 接到 Executor。
