# AgentRun 上下文、语义理解与主路由实施计划

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 在所有工作区之前形成统一的 AgentRun 上下文，使自由用户问题经过可复用短期记忆、LLM 语义理解和确定性策略验证后，进入主层级路由、澄清或历史回忆。

**Architecture:** 从现有 `select_memory_window`、`select_working_memory`、`ConversationQueryAgent` 和 `ConversationHistoryExecutor` 中抽取 `ConversationContextTool`，但不复制算法。LLM 只生成 `UnderstandingCandidate`；实体、时间、期间、来源绑定和权限/能力验证由确定性组件完成。现有 `WorkspaceIntentRouter` 与知识 Router 是兼容 fallback。

**Tech Stack:** Pydantic v2、现有 context/working-memory/rewriter seam、FastAPI、SQLite persistence seam、pytest。

---

## 冻结 DTO 边界

```python
class AgentRunEnvelope(BaseModel):
    agent_run_id: str
    request_id: str
    session_id: str | None
    workspace_mode: str | None
    release_id: str
    model_version: str | None
    entity_refs: list[str] = []

class ContextPacket(BaseModel):
    effective_query: str
    selected_turns: list[ChatTurn]
    memory_summary: str
    context_hints: dict[str, str]
    mode: Literal["normal", "history_recall", "clarification"]

class UnderstandingCandidate(BaseModel):
    workspace_candidate: Literal["knowledge", "business", "hybrid", "general_chat", "clarify"]
    task_candidate: str
    capability_candidates: list[str]
    entity_mentions: list[str]
    time_expression: str | None
    desired_output: Literal["answer", "analysis", "report"]
    deliverable_spec: DeliverableSpec
    missing_information: list[str]
    confidence: float
```

```python
class DeliverableSpec(BaseModel):
    response_mode: Literal["answer_only", "inline_analysis", "report_only", "analysis_and_report"]
    inline_components: list[Literal["summary", "kpi", "chart", "table_preview", "citations", "limitations"]]
    report_mode: Literal["none", "offer", "auto"]
    report_type: str | None = None
    report_detail: Literal["summary", "full"] = "summary"
    export_formats: list[Literal["pdf", "xlsx"]] = []

class EvaluationFrame(BaseModel):
    current_period: TimeRange
    benchmarks: list[Literal["previous_period", "year_over_year", "business_target"]]
    evaluation_rule: str
```

理解候选 schema 禁止 SQL、表名、列名、连接串、角色、权限和工具参数。`ContextPacket` 不含原始数据工具结果；历史回忆只引用 Session Message Store，不进入主路由。

## Task 1: AgentRun、Session Store port 与可复用 Context Tool

**Files:**
- Create: `apps/api/app/domain/agent_run/models.py`
- Create: `apps/api/app/domain/context/tool.py`
- Create: `apps/api/app/domain/context/session_store.py`
- Modify: `apps/api/app/domain/context/working_memory.py`
- Modify: `apps/api/app/domain/context/agent.py`
- Modify: `apps/api/app/application/chat_service.py:171`
- Test: `apps/api/app/tests/test_conversation_context_tool.py`, `apps/api/app/tests/test_agent_run_envelope.py`

1. 写失败测试：knowledge、business、report 三种请求都在工作区分流前构造同一个 `AgentRunEnvelope/ContextPacket`；历史回忆返回原文且没有工具调用。
2. 定义 `SessionMessageStore` port；以当前 `ChatRequest.history` 实现兼容 adapter，不改变已有 session 持久化事实来源。
3. 将现有窗口、相关性选择、压缩和 fail-safe 包装在 `ConversationContextTool.build_packet()`；保留 `ConversationHistoryExecutor` 的全历史只读分支。
4. 让 `chat_service` 在 business 分流前调用 Context Tool；关闭 feature flag 时保留原路径。
5. 运行 working memory、context window、conversation agent/history executor、business chat 回归。

## Task 2: 语义理解、确定性解析与澄清状态

**Files:**
- Create: `apps/api/app/domain/agent_run/understanding.py`
- Create: `apps/api/app/domain/agent_run/resolver.py`
- Create: `apps/api/app/domain/agent_run/clarification.py`
- Modify: `apps/api/app/domain/context/rewriter.py`
- Modify: `apps/api/app/application/container.py`
- Modify: `apps/api/app/schemas/events.py`
- Modify: `packages/shared-types/src/events.ts`
- Modify: `apps/web/src/types/events.ts`
- Modify: `apps/web/src/utils/sseParser.ts`
- Test: `apps/api/app/tests/test_understanding_resolver.py`, `apps/api/app/tests/test_pending_route_state_v1.py`, `apps/api/app/tests/test_route_clarification_resume.py`, `apps/web/src/utils/sseParser.test.ts`

1. 写失败测试：自由表述、别名、相对时间、追问、模糊问题、LLM 超时/坏 JSON/低置信度，以及“只画图/分析并提供报告/明确生成报告”；模型输出不得直接改变权限或执行。
2. 复用既有 LLM seam 实现一次 `understand()`；严格 Pydantic 解析，失败返回空候选而非编造。
3. 实现 `DeterministicResolver`：canonical entity、time/period、source binding 和 `EvaluationFrame` 只从已批准 registry 得出；“卖得好坏”必须声明环比/同比/目标等基准，没有目标不得产生“经营优秀”语义。
4. 复用 QR-09 的规范 `PendingRouteState`：每轮澄清生成不可变修订，只保存安全引用、缺失项、actor/session 绑定和 token 摘要，不保存原始查询、历史或敏感工具结果；客户端显式提交一次性续问凭据后，在同一 session 延续 route plan lineage。
5. 若 SSE 合同有变更，五处同步并运行事件回归。

## Task 3: Understanding Policy、主层级路由与 RouterInputSnapshot

**Files:**
- Create: `apps/api/app/domain/agent_run/policy.py`
- Create: `apps/api/app/domain/agent_run/router.py`
- Modify: `apps/api/app/domain/workspace/intent_router.py:121`
- Modify: `apps/api/app/application/workspace_routing_service.py`
- Modify: `apps/api/app/application/chat_service.py:171`
- Test: `apps/api/app/tests/test_understanding_policy.py`, `apps/api/app/tests/test_main_hierarchical_router.py`

1. 测试顺序：显式 workspace → RBAC/能力 allowlist → entity/time/source 可解析性 → 必需槽位 → 澄清/回退；缺订单号不能全表查询，但允许已授权聚合问题继续。
2. `UnderstandingPolicy` 产出批准、澄清、历史回忆或 fallback；不得使用 LLM 自报角色。
3. 生成 `RouterInputSnapshot`，只含 effective query、脱敏实体、上下文摘要 hash、版本；Main Router 产出 `workspace/task_type/execution_policy`。
4. 现有规则路由仅作为候选低置信度/故障兼容 fallback；RAG LoRA 不在本 Batch 加载或调用。

## Gate、报告与回滚

- Gate：自由表述 golden cases 可理解；Context Tool 三工作区复用；LLM 故障 fail-safe；0 次越权工具调用；历史回忆 0 次 RAG/DB 调用。
- 报告：`docs/reports/operating-analysis-agent/01_context_router_gate.md`。
- 禁止：`data/legacy_backup/`、模型权重/LoRA、客户凭据、原始客户数据、未列工具/报告模块。
- 回滚：关闭 Context/AgentRun flags，使用原 chat/business 分流；不删除 session/audit 数据。
## 共享记忆迁移补充（覆盖 Task 1 的实现顺序）

### 约束与 DTO

`AgentRunEnvelope` 只保存运行身份与请求元数据；不得在它中预填 LLM 推断的实体。`ContextPacket` 才是一次上下文计算的不可变输出，最低字段如下：

```python
class AgentRunEnvelope(BaseModel):
    agent_run_id: str
    request_id: str
    session_id: str | None
    workspace_mode: str | None
    raw_query: str
    release_id: str
    model_version: str | None

class ContextPacket(BaseModel):
    context_packet_id: str
    effective_query: str
    query_plan: QueryPlan
    selected_turns: list[ChatTurn]
    memory_summary: str
    selection_mode: str
    relevance_reason: str
    total_turns: int
    selected_count: int
    memory_tokens: int
    mode: Literal["normal", "history_recall", "clarification"]
```

### Task 1A：先冻结旧 RAG 行为，再接入共享上下文

**Files:**

- Create: `apps/api/app/domain/context/rag_adapter.py`
- Create: `apps/api/app/tests/test_rag_context_adapter.py`
- Create: `apps/api/app/tests/test_chat_memory_compatibility.py`
- Modify: `apps/api/app/domain/context/tool.py`
- Modify: `apps/api/app/application/chat_service.py:171`
- Do not change in this task: `apps/api/app/domain/context/window.py`, the selection predicates/compression rules in `working_memory.py`, or existing QueryLog/SSE field names.

1. 为当前知识问答写特征化测试：无历史、代词追问、实体延续、长历史压缩、`history_recall`、空结果和异常 fallback；固定每例的 `effective_query`、`QueryPlan`、selected turn 顺序、引用、QueryLog `working_memory_*`、`chat.memory` span 及 SSE 事件序列。
2. `ConversationContextTool.build_packet()` 只能委托既有窗口、选择、QueryAgent/HistoryExecutor 逻辑；用 spy 断言每个 AgentRun 恰好调用一次 selector。不得把原算法复制一份。
3. `RagConversationContextAdapter` 只能将预计算包转换为旧 RAG 的输入对象；断言 Adapter 路径对 selector、压缩器和 QueryAgent 的调用次数为零。
4. 在 `chat_service` 的任何 workspace 分流之前创建包。Business/Report 获得同一包；RAG 使用 Adapter。`history_recall` 仍提前返回，且没有 RAG/DB 调用。
5. 为 `FF_V2_SHARED_CONTEXT_TOOL` 实现双路径：关闭时字节级保持旧控制流；开启时仅使用共享包。shadow 对比限于测试或非生产，生产请求绝不双算。
6. 同一 PR 内运行后端回归与前端 SSE parser 回归；如果新增事件，再遵守仓库五处 SSE 契约更新，但本迁移优先不改既有事件。

### Task 1B：语义与路由只消费包

`Semantic Understanding` 读取 `ContextPacket.effective_query`、摘要和已选轮次，不得再次触发 `ConversationQueryAgent` 或 `select_working_memory`。下游只传 `context_packet_id` 和必要的脱敏解析结果；`UnderstandingCandidate` 仍不能包含权限、SQL、表列、连接信息或工具参数。

### 替代 Gate

- 每个 AgentRun：selector 调用数严格等于 1；RAG Adapter 路径严格等于 0。
- 全部既有 RAG 回归：回答、引用、`effective_query`、历史召回结果、QueryLog、Span、SSE 事件类型/顺序/字段保持等价。
- 发生不等价、超时或观测写入异常：自动关闭共享上下文 flag，回到既有 RAG 路径；不得删除任何 session、QueryLog 或审计记录。
