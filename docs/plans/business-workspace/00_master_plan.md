# Business Workspace 主计划

> 状态：**规划阶段（Batch 0）——只读审计，未实现任何代码**。
> 审计基准：`HEAD=4416250e357a0c206512fefdfae6fdc6f69ffc5b`（分支 `main`，标签 `v0.1.0` 打在 `5782bda`，早于本 HEAD）。
> 审计日期：2026-07-13。审计方式：4 个只读 Explore 子代理并行审计 + 本人直接读码交叉核实 + 本地全量 `pytest` 实测。
> 本文件是 `docs/plans/business-workspace/` 目录下 8 份文件的唯一总纲；批次工单见
> `01_workspace_foundation.md` … `07_rag_enrichment_release.md`。

---

## 1. Executive Summary

Knowledge Context Engineering（答案预算/检索/工作记忆改造，6 批）已于 2026-07-10 完成并验收，详见
`docs/decisions/answer_budget_master_plan.md`（本次审计对其关键结论逐条重新核实，发现文档所记的
"类" 命名与真实代码有出入——真实实现里 `WorkingMemorySelector`/`QueryClassifier`/
`ContextBudget`/`AnswerStrategyRouter`/`TokenEstimator` 都不是独立的类，而是同名模块里的**函数**
（详见 §5、§6）。这不影响功能结论，但意味着后续任何计划都必须以真实代码符号为准，不能照抄旧文档的
类名）。

当前系统是**单一 Knowledge Workspace**：`/qa`（`ChatView.vue`）与 `/dialogue`（`DialogueView.vue`）
两个前端页面，共用同一个后端路由 `POST /api/chat`（`apps/api/app/api/chat.py`），仅靠
`kb_id`/`session_type` 参数区分"检索问答"和"普通对话"，语义上都是 Knowledge-first RAG。**不存在
任何 workspace/business 概念的代码痕迹**（对 `workspace|business_unit|tenant` 的全仓 grep 结果为
0 命中，`SessionType` 只有 `"dialogue" | "qa"` 两个值，`apps/web/src/types/sessions.ts`）。

数据侧的关键发现（2026-07-13 按业主确认修订，见 §11、§12）：P9 DB 治理框架（Query Catalog /
参数化 SQL / row_filters / role_fields / SecretProvider / denied audit）代码层面完整且有测试覆盖，
真实连接的是 **Oracle**（`apps/api/config/application.local.yaml`，两个只读 db_slot：`sales_db`、
`express_db`）。但 Query Catalog 里目前只登记了 3 条查询——`sales_order_detail`、
`express_order_detail`、`express_by_sales_order`——分别对应 `DISSUSER.OR_ORDER`（订单明细表）和
`EXPUSER.EP_EXPRESSORDER`（运单明细表），且 `sales_order_detail`/`express_order_detail` 的
`max_rows=1`（单号查详情），`express_by_sales_order` 的 `max_rows=20`；`row_filters`/`role_fields`
当前**未在生产配置启用**（只在测试里出现过合成字段）。**当前应用的受控访问链路只暴露"按单号查详情"
能力**——本审计只能看到 catalog SQL 投影出的少数字段，看不到 `OR_ORDER` 完整表结构；业主已确认
（2026-07-13）：**数量、产品、区域等分析所需数据在源库中实际存在**，早前"源表缺字段"的推断是把
"catalog 未投影"误读成了"数据不存在"。因此问题重新定义为 **Database Analytics Readiness**：
"生产数据库中已有数据，但当前应用尚未建立面向描述性分析的受控访问路径、标准字段映射和业务指标
语义。"（本计划各处禁止再表述为"描述性分析没有可用的生产数据源"。）Batch 2 在字段映射与业务口径
确认前，先用 Smoke Dataset 把架构和契约打通；生产数据经轨道 B 的生产启用 Gate 全绿后再行绑定。

导出能力现状（§22）：后端已有 `openpyxl`、`python-docx`、`PyMuPDF`（`pdfplumber` 为可选 extra），
前端已有 `echarts`/`vue-echarts`，但**没有 pandas、reportlab、weasyprint、xlsxwriter，前端没有
jspdf/exceljs**。"业务报表导出"目前**完全不存在**——observability 的 `/queries`/`/audit`/`/badcases`
导出（`apps/api/app/api/observability.py`）只是 JSON 数组接口，不是文件下载；P11 脱敏投影器
（`trace_export.py`、`export_adapters.py`）仍是 `NotImplementedError` 骨架；`domain/` 下不存在任何
`Report*` 类；唯一的 Job 状态表 `IngestionJobRow`（`infrastructure/persistence/tables.py`）是摄取专用，
不能直接复用为通用 Report/Export Job 表。

**结论**：Batch 1（Workspace Foundation）和 Batch 3 的路由器/契约骨架、Batch 4 的前端组件复用、
Batch 5/6 的报表与导出架构，都可以在**不依赖业主口径确认**的前提下把骨架和 Smoke Dataset 打通；
但凡涉及"真实销售数据进入分析结果"的部分（Batch 2 的生产数据接入、Batch 3 的真实指标计算、Batch 7
的知识补充）必须先过 §12 Owner Decision Matrix。建议 **7 个批次**（不含 Batch 0 本身），依赖顺序
见 §27。

当前工作区有 13 个文件处于未提交的脏状态（见 §2），经核实与本任务无关，是另一个并发会话在做的
向量库去重/替换相关改动（`vector/base.py`/`memory_store.py`/`sqlite_store.py`/`planner.py`/
`admin.py`/`documents.py`/`container.py`/`ingestion_service.py` + 对应测试 + `KnowledgeView.vue`），
本次审计**未触碰、未暂存、未提交**这些文件，也未基于它们做任何假设。

---

## 2. Current State Audit

| 项 | 值 |
|---|---|
| HEAD | `4416250e357a0c206512fefdfae6fdc6f69ffc5b` |
| 分支 | `main` |
| 最新 tag | `v0.1.0`（`5782bda`，早于当前 HEAD 4 个提交） |
| 脏工作区 | 13 个文件 `M`（见下），全部经核实与本任务无关 |
| 后端测试基线 | `apps/api/.venv/Scripts/python.exe -m pytest -q` 全量跑通：**0 failed / 0 error**，
若干 `s`（skip）标记，`.venv\Lib\site-packages\fastapi\testclient.py` 有一条 `StarletteDeprecationWarning`
（httpx 建议迁移到 httpx2，非阻塞）。注意：仓库根 `python`（`E:\python3.12.8\python.exe`）**不含**
`fitz`/`openpyxl` 等依赖，必须用 `apps/api/.venv` 才能跑通，Codex 各批的测试步骤须显式使用该 venv。 |
| 脏工作区文件清单 | `apps/api/app/api/admin.py`、`documents.py`、`application/container.py`、
`application/ingestion_service.py`、`domain/retrieval/planner.py`、`infrastructure/vector/base.py`、
`memory_store.py`、`sqlite_store.py`、对应测试 `test_admin.py`/`test_persistence_sqlite.py`/
`test_retrieval_answer.py`、`apps/web/src/views/KnowledgeView.vue`/`.test.ts`。diff 规模 13 文件
160 行插入/34 行删除，语义上是向量库去重/替换能力（与 `docs/decisions/file_dedup_replace_plan.md`
命名吻合），**与 Business Workspace 无关**。 |

---

## 3. Product Scope

按业主 §2 原文冻结为两个工作区：

1. **Knowledge Workspace（智能问答）**——继续沿用现有 RAG 全链路（`chat_service.py` doc/db/hybrid
   路由），不改变任何现有行为。
2. **Business Workspace（智能对话）**——新增，第一阶段仅做：`business_lookup`（精确业务数据查询）、
   `descriptive_analytics`（描述性分析）、`report_generation`（周期报表 + 快照 + 导出）、
   `general_chat`（业务闲聊/澄清）。

未来能力（ERP/MES/WMS Adapter、Analytics+RAG Fusion、MCP、Agent、诊断性/预测性分析、自动决策）
**不在本次范围**，本计划只允许为它们预留清晰接口边界（例如 `BusinessCapability` 留可扩展枚举位、
`ComparisonType`/`AnalysisType` 留字面量扩展空间），禁止实现空壳类或大批 `NotImplementedError`
占位——这一点在真实代码里已经有反面案例（`TraceExportProjector.enabled()/project()`、
`FileAdapter.emit()/health()` 均为 `NotImplementedError`，见
[`trace_export.py:46-54`](../../../apps/api/app/application/trace_export.py)、
[`export_adapters.py:40-51`](../../../apps/api/app/infrastructure/export_adapters.py)），本计划的
Batch 划分要吸取这个教训：每个 Batch 交付的必须是端到端可用的最小闭环，而不是空接口。

---

## 4. Descriptive Analytics Boundary

业主 §3 原文全部冻结为硬边界，摘要如下（完整定义见业主原文，不重复抄录）：

- 只计算数据库里**已有**的数据，只引用知识库里**已有**的证据；不预测、不做因果诊断、不给经营建议。
- 允许：总量、统计值（均值/极值）、时间趋势（日/周/月/季/半年/年 + 同比/环比/累计）、Top N/占比/
  贡献度、数据变化描述（只描述分布，不下因果结论）。
- 禁止：因果解释、预测、流失预测、定价/生产/库存建议、自动改价/下单、LLM 自由生成 SQL、直接暴露
  DB schema。
- 用户问"为什么"时的固定话术已冻结（见业主原文），必须原样落进 `03_descriptive_analytics.md` 的
  Narrative Policy 里，不得改写语气。

这一边界会在 §18/§19 的 Narrative Policy 里转成可测试的禁用词表和模板结构。

---

## 5. Current `/qa` Flow（`ChatView.vue` → `POST /api/chat`）

前端：[`apps/web/src/views/ChatView.vue`](../../../apps/web/src/views/ChatView.vue) 驱动
[`apps/web/src/stores/chat.ts:51-375`](../../../apps/web/src/stores/chat.ts) 的 `useChatStore`，
比 dialogue 多一个 `kbId`（绑定检索知识库，第 55 行）和 `trace`（route/retrieval/context 追踪
状态，第 36-46 行）。请求体 `ChatRequest`（`packages/shared-types/src/chat.ts`，后端镜像见 §9）
带 `kb_id`。

后端入口 [`apps/api/app/api/chat.py:22`](../../../apps/api/app/api/chat.py) `chat()`，全部编排逻辑
在 `apps/api/app/application/chat_service.py` 的 `run_chat_stream`（第 133 行）：

1. `select_memory_window`（[`domain/context/window.py:9`](../../../apps/api/app/domain/context/window.py)）
   ——截取最近 N 轮，只跳短寒暄。
2. `select_working_memory`（[`domain/context/working_memory.py:54`](../../../apps/api/app/domain/context/working_memory.py)，
   返回 `WorkingMemorySelection`，第 38 行）——**函数**，不是类。
3. `resolve_context`（[`domain/context/resolver.py:92`](../../../apps/api/app/domain/context/resolver.py)）
   + 可选 `_rewrite_with_context`（`chat_service.py:994`，调用 `QueryRewriter.rewrite`）。
4. `classify_query`（[`domain/query/classifier.py:72`](../../../apps/api/app/domain/query/classifier.py)，
   返回 `QueryClass`，第 27 行）——**函数**。
5. `decide_route`（[`domain/routing/router.py:30`](../../../apps/api/app/domain/routing/router.py)，
   返回 `RouteDecision`，第 25 行）——产出 `route ∈ {doc, db, chat, hybrid, clarify}`
   （`RouteEvent.route` 字面量，`schemas/events.py:71`）。
6. 按 route 分支进入 `_run_doc_answer`/`_run_db_answer`/`_run_hybrid_answer`
   （`chat_service.py:635/1068/1117`），内部经 `AnswerService.stream_answer`/`answer`
   （`application/answer_service.py:41`）→ `RetrievalService.retrieve`
   （`application/retrieval_service.py:20,48`）。
7. `RetrievalPolicy.for_query`（[`domain/retrieval/policy.py:29,43`](../../../apps/api/app/domain/retrieval/policy.py)，
   返回 `RetrievalBudget`，含 `max_context_tokens` 字段，第 14 行——**没有独立 `ContextBudget` 类，
   budget 就是 `RetrievalBudget`**）与 `CoverageSelector.for_rerank/for_context`
   （`domain/retrieval/selection.py:23`）。
8. `decide_answer_strategy`（[`domain/generation/strategy.py:28`](../../../apps/api/app/domain/generation/strategy.py)，
   返回 `AnswerStrategyDecision`，第 21 行）——**函数**；`map_reduce` 分支走 `_run_map_reduce_answer`
   （`chat_service.py:889`）→ `run_map_reduce`（`domain/generation/map_reduce.py:28`，内部用
   `estimate_tokens`，`domain/tokens/estimator.py:17`——**函数**，不是 `TokenEstimator` 类）。
9. 生成器调用在 `AnswerService` 内完成，`chat_service.py` 只消费 stream。

`db` 路由分支会走到 §11 的 P9 DB 治理栈（`extract_slots` → `DbService.query` → `QueryCatalog` →
`SqlExecutor`）。

---

## 6. Current `/dialogue` Flow（`DialogueView.vue` → `POST /api/chat`）

前端：[`apps/web/src/views/DialogueView.vue`](../../../apps/web/src/views/DialogueView.vue)，三栏
布局（SessionRail + ChatContainer + DialogueComposer），驱动
[`apps/web/src/stores/dialogue.ts:14-240`](../../../apps/web/src/stores/dialogue.ts) 的
`useDialogueStore`，state 有 `sessionId`/`messagesBySession`/`isStreaming`，action `sendMessage`
调 `streamChat`（`apps/web/src/api/chat.ts:3`）。**与 `/qa` 共用同一个后端 `run_chat_stream`
管线**，区别仅在于前端不传 `kb_id`（更偏"聊天优先"）且 `useSessionsStore` 里
`SessionType`（[`apps/web/src/types/sessions.ts:13`](../../../apps/web/src/types/sessions.ts)）
标记为 `"dialogue"` 而非 `"qa"`。后端**不区分** `session_type` 做任何路由决策——`session_type`
只用于持久化和前端列表分组。这意味着：**当前后端没有任何"工作区/业务模式"的路由能力**，
Business Workspace 需要的 `workspace_mode` 分发点必须新建（Batch 1）。

---

## 7. Shared Platform Core

以下能力后续 Business Workspace 必须**复用**，不得重复实现：

| 能力 | 位置 |
|---|---|
| Session/Message 持久化 | `SessionRow`（`infrastructure/persistence/tables.py:136`，字段
`session_id,session_type,title,created_at,updated_at`）、`MessageRow`（同文件:149，字段
`message_id,session_id,role,content,citations_json,request_id,created_at`）。DTO：
`schemas/sessions.py`（`SessionDTO:15`, `MessageDTO:36`, `session_type=Literal["dialogue","qa"]`）。 |
| SSE 事件契约 | `apps/api/app/schemas/events.py`（**FROZEN 2026-06-26**，见 §9 全量摘录），
`EventType` 十种事件，`sse()` 序列化函数（第 119 行）。 |
| LLM Provider / Generator | `infrastructure/llm/generator.py`（GLM，`usage`/`finish_reason` 观测
已接线，`thinking_type=disabled` 修复已落地）。 |
| TokenEstimator | `domain/tokens/estimator.py:17` `estimate_tokens()`（函数）。 |
| WorkingMemorySelector | `domain/context/working_memory.py:54` `select_working_memory()`（函数）。 |
| Context/Output Budget | `domain/retrieval/policy.py`（`RetrievalBudget`）+
`domain/generation/strategy.py`（`AnswerStrategyDecision`）。 |
| Trace | `domain/observability/span.py`（`SpanRecord`），`chat_service.py:566` `_start_span`/`_finish_span`。 |
| Audit | `AuditRecord`（`domain/observability/models.py:89`），写入路径见 §11 第 5 条。 |
| Evidence | `EvidenceRow`（`tables.py:199`）+ `SqliteEvidenceStore`（`infrastructure/observability/evidence_store.py:43`，
`content_hash`/`result_hash` 函数第 32/39 行）。 |
| Outbox | `OutboxRow`（`tables.py:182`）+ `SqliteOutboxStore`（`infrastructure/observability/outbox.py:24`）。 |
| Auth | `apps/api/app/api/auth.py`（未逐行核实细节，够用即可，**未核实**具体角色模型是否已支持
"业务角色" vs "知识库角色"之分——列入 Owner Decision Matrix §12 第 9 项）。 |
| Release / Index Version | `application/release_service.py`（`current_release_id:72`,
`list_releases:47`, `compute_manifest_hash:38`）；`IndexVersionRow`（`tables.py:218`）+
`IndexVersionRegistry`（`domain/knowledge_base/index_registry.py:35`）。 |
| SecretProvider | `infrastructure/secrets.py:16-27`，`EnvSecretProvider`，只从进程环境变量读取。 |
| DB Governance | 见 §11。 |
| Container 装配 | `application/container.py:83` `Container.__init__`，顺序见 §8 引用；单例
`get_container()`（第 236 行，`@lru_cache`）。 |

**硬约束**：以上任何一项的接口签名/事件 schema 在本计划任何批次都不得修改，除非工单显式点名并给出
镜像清单（前端 `packages/shared-types` + `apps/web/src/types/events.ts` + 测试）。

---

## 8. Target Architecture

```
前端
  ↓
Workspace Dispatcher（新，Batch 1；只按 workspace_mode 分发，不做第二个 Router）
  ├─ Knowledge Workspace
  │    └─ 现有 chat_service.run_chat_stream（doc/db/hybrid，零改动）
  │
  └─ Business Workspace（新）
       └─ Business Capability Router（新，Batch 3）
            ├─ business_lookup      → 复用 P9 DB 治理栈（extract_slots 扩展 / Query Catalog 新条目）
            ├─ descriptive_analytics → Analytics Planner → AnalyticsQueryPlan → Governed Query Builder
            ├─ report_generation     → ReportService（Batch 5/6）
            ├─ general_chat          → 复用现有 Generator，走确定性话术优先
            └─ clarify               → 复用现有 clarify 路由话术模式
```

`Container`（`application/container.py:83`）装配顺序已固定为：`observability_sink →
embedding_provider → parser_router/file_store/secret_provider → (persistence_backend 分支：
outbox/evidence_store/index_registry/kb_registry/vector_store/badcase_store/jobs/
file_quality_stats/experiment_store) → release_id → mapping_registry/review_store/
table_fact_repo → retrieval_planner → reranker → retrieval_service → generator/
question_decomposer/query_rewriter → answer_service → sql_executor → query_catalog →
db_service → drain(outbox) → ingestion_service`（第 83-149+ 行）。Business Workspace 的新服务
（`AnalyticsService`、`ReportService`、`ExportService`）应作为**同一个 Container** 里新增的
成员，在 `db_service`/`query_catalog` 之后装配，复用同一个 `sql_executor`/`query_catalog`/
`outbox`/`release_id`，**不新建第二套容器或第二套配置加载**。

`workspace_mode` 不是权限边界——鉴权仍走现有 `auth.py` + P9 `role_fields`/`row_filters`，
`workspace_mode` 只决定进哪个 Capability Router。

---

## 9. Workspace Contract

冻结的领域契约（命名可在实现时微调，但概念必须覆盖，§9 编号对应业主原文 §9）：

```python
# apps/api/app/domain/workspace/models.py（新文件，Batch 1）
WorkspaceMode = Literal["knowledge", "business"]

BusinessCapability = Literal[
    "business_lookup", "descriptive_analytics", "report_generation",
    "general_chat", "clarify",
]
```

前端契约镜像：`packages/shared-types/src/workspace.ts`（新）+ `apps/web/src/types/workspace.ts`
（若前端另有本地类型文件模式，以 `apps/web/src/types/events.ts`/`sessions.ts` 现有模式为准）。

`ChatRequest`（`apps/api/app/schemas/chat.py:15-21`）目前字段为
`message, session_id="default", kb_id, collection_name, history, stream=True`，**没有
`workspace_mode` 字段**。Batch 1 需要新增 `workspace_mode: WorkspaceMode = "knowledge"`
（默认值保证旧前端/旧测试零改动——这是"业务行为零变化"验收门的关键：老请求不带该字段时，
Pydantic 默认值落到 `"knowledge"`，`chat_service.py` 现有分支完全不受影响）。同步镜像：
`packages/shared-types/src/chat.ts`、`ChatResponse`（`schemas/chat.py:24-32`）视情况加
`workspace_mode` 回显字段。

SSE 事件契约（**FROZEN 2026-06-26**，`schemas/events.py:1-14`）本批**不修改**；
`RouteEvent.route`（第 71 行）字面量 `Literal["doc","db","chat","hybrid","clarify"]`
在 Batch 3 若要新增 business 路由结果展示，需要新增字段而非侵入这个已冻结字面量——具体方案
留给 `03_descriptive_analytics.md` 定夺，本文件只标注"这是一处硬边界，改动需专项 PR + 全部
四处镜像"。

---

## 10. Business Capability Matrix

| Capability | 输入信号 | 输出 | 复用/新建 |
|---|---|---|---|
| `business_lookup` | 单号/客户名/产品名等精确标识 | 单条/少量行详情 | 复用 `extract_slots`
（`domain/db/slots.py`）模式扩展 + Query Catalog 新条目 |
| `descriptive_analytics` | 总量/统计/趋势/排名/分布/变化描述类问题 | `StructuredAnalysisResult`
+ 自然语言摘要 | 新建 Analytics Planner/Query Builder（Batch 3） |
| `report_generation` | "生成本月销售月报"类请求 | `ReportSnapshot` + 预览 + 导出入口 | 新建
`ReportService`（Batch 5） |
| `general_chat` | 寒暄/闲聊/边界外问题 | 确定性话术优先，兜底 LLM | 复用现有 Generator |
| `clarify` | 歧义/缺关键槽位 | 澄清追问 | 复用现有 clarify 路由话术模式（`decide_route` 已有
`clarify` 分支，`RouteEvent.route` 已含该字面量） |

Router 判定逻辑（规则优先、LLM 仅兜底歧义，与答案预算改造的"设计不变量"一致，
`docs/decisions/answer_budget_master_plan.md:71`）留给 `03_descriptive_analytics.md` 细化。

---

## 11. Sales Data Readiness Audit

**核心结论（2026-07-13 修订）：Database Analytics Readiness——生产数据库中已有数据，但当前应用
尚未建立面向描述性分析的受控访问路径、标准字段映射和业务指标语义。** 当前受控链路只暴露"按单号查
详情"能力；业主已确认 `OR_ORDER` 源库中存在数量、产品、区域等分析所需数据。下列审计事实描述的都是
**应用侧访问限制**，不是源数据缺失：

- Query Catalog（[`domain/db/catalog.py:26-60`](../../../apps/api/app/domain/db/catalog.py)
  `QueryCatalogItem`/`QueryCatalog`/`build_query_catalog()`）是 allowlist，从
  `AppConfig.governed_query.catalog` 构建，`_validate_catalog_sql`（第 98 行起）强制
  SELECT-only、禁 DML、禁 `SELECT *`、禁分号、占位符必须声明。
- 真实登记（[`apps/api/config/application.example.yaml:332-464`](../../../apps/api/config/application.example.yaml)）
  仅 3 条：
  - `sales_order_detail`（335 行，`query_type=sales_order`，`db_slot=sales_db`）→
    `DISSUSER.OR_ORDER`，字段 `ORDERNUM/ORDERSTATE/PAYSTATE/TOTALAMOUNT/BUYCOMPANYNAME/
    SELLERCOMPANYNAME/SHIPTO` 等（357-385 行），**`max_rows=1`**（356 行）——按单号查一行详情。
  - `express_order_detail`（387 行，`express_order`，`db_slot=express_db`）→
    `EXPUSER.EP_EXPRESSORDER`（运单表），`max_rows=1`（399 行）。
  - `express_by_sales_order`（433 行，`express_by_order`，`db_slot=express_db`）→按订单号反查
    运单列表，`max_rows=20`（445 行）。
  - `slots.py` 里 `order_info`/`brand_info`/`order_by_brand` 是合法枚举值（`catalog.py:83-95`），
    但 example.yaml **没有登记对应 catalog 条目**，目前不可用；`slots.py:33` 注释明确写
    "V1 MySQL seam only. Do not map brand/model queries to the Oracle order tables."。
- `row_filters`/`role_fields`（`QueryCatalogItem.row_filters/role_fields`，`catalog.py:38-39`）
  当前**生产配置未启用**——`application.example.yaml:347-355` 只是注释掉的示例，真正生效的用例
  只在 `test_gate_p9.py`（合成字段 `TENANT_ORDER`/`REGION`）里出现。
- 真实连接：[`apps/api/config/application.local.yaml`](../../../apps/api/config/application.local.yaml)
  第 1-29 行，`sales_db`/`express_db` 均 `enabled: true, readonly: true`，指向内网 Oracle
  （host/port/service_name 属敏感配置，本文档不复述具体值，直接看该文件；密码经
  `SecretProvider` 从 `.env` 读取，未打印）。执行器实现：`infrastructure/db/oracle_executor.py`
  （SQLAlchemy + python-oracledb）、`mysql_executor.py`（SQLAlchemy + pymysql），**没有 SQLite
  执行器**——DB 路由分支永远打真实 Oracle/MySQL，仅 `app_env=="test"` 时切 `InMemorySqlExecutor`
  （`infrastructure/db/factory.py:29-30`）。
- `max_rows` 默认值 `QueryCatalogItemConfig.max_rows=20`（`core/app_config.py:67`），各条目可覆盖
  （见上）。
- `result_formatter.py:16-35 format_result()` 只做列裁剪/去重/缺失字段标记，明确禁止"猜字段"
  （文件头注释）；`policy.py:15-17 enforce_query_policy()` 只做角色白名单，不做行列过滤；真正的
  行列脱敏在 `result_policy.py:11-48 apply_result_policy()`（按 `result_limit` 截断+警告、
  `sensitive_fields` 打码、`allowed_fields` 裁剪、`enum_labels` 追加 `_label` 列）。

**访问限制层清单（Batch 2 轨道 B 的审计对象，逐层核实"字段是在哪一层被挡住的"）**：
① catalog SQL 只投影少数字段（`application.example.yaml:357-385`）；② `result_fields` 未声明的列
不返回（`result_formatter.py` 列裁剪）；③ `role_fields` 裁剪与 ④ `row_filters`（机制就绪、生产未
配置）；⑤ `max_rows=1`（`example.yaml:356`）；⑥ executor/fetch 上限（`max_rows` 默认 20，
`core/app_config.py:67`）；⑦ API DTO 行列脱敏（`result_policy.py`）；⑧ 前端 TypeScript 映射。
`OR_ORDER` 完整表结构（真实列名/类型）仍需业主/DBA 通过轨道 B 的**字段映射调查表**逐项确认。

是否存在 BI 库/数仓/销售汇总表：**业主已决策（2026-07-13）——不作为 MVP 阻塞**，列为后续性能与
数据架构优化项；MVP 使用经审核的只读查询或只读视图即可（业主原文 §7 的"生产 ERP → 只读 View/
Adapter/Query Catalog → Canonical Sales Model → Analytics Service"分层不变）。**生产数据绑定的
真正阻塞项是业务口径与字段映射确认（§12），它不阻塞 Batch 2-6 在 Smoke Dataset 上的全量开发与
验收。**

---

## 12. Owner Decision Matrix

每项给出：当前代码/数据中的可选值、推荐默认值、风险、阻塞的 Batch。**未经业主确认前，Batch 2 起
禁止在真实 Oracle 数据上落地任何聚合分析结果**——只能用 Smoke Dataset（§26）验证架构正确性。

| # | 决策项 | 当前代码/数据事实 | 推荐默认 | 风险 | 阻塞 |
|---|---|---|---|---|---|
| 1 | 销售额金额字段 | catalog 已投影的唯一金额字段是 `OR_ORDER.TOTALAMOUNT`（含税/不含税未标注）；
业主提示源库可能还有合同额/开票额/实付额/出库金额等多个金额字段，需调查表确认 | 先按 `TOTALAMOUNT`
原样呈现，报告显式标注"口径待业主确认" | 口径选错则历史报告口径全错 | 生产启用 Gate（不阻塞 Smoke） |
| 2 | 统计用业务日期字段 | 业主确认源库有可用业务日期；具体字段（下单/审核/出库/开票/回款）未经调查
表确认——当前 catalog **未投影任何日期列**（这是访问链路限制，不是源库缺日期） | 调查表确认后选定
**单一**业务日期字段作 `sale_date` | 日期口径选错→趋势/同比/环比全失真 | 生产启用 Gate |
| 3 | 有效订单状态 | `ORDERSTATE`/`PAYSTATE` 已投影，具体枚举值**未核实** | 待业主给出状态码表；
推荐默认排除明确的"已取消/已退款" | 状态误判→总量虚高或虚低 | 生产启用 Gate |
| 4 | 数量单位与换算 | 业主确认（2026-07-13）源库存在数量数据；具体列名/单位字段尚未经受控链路暴露 |
第一版只开放单一稳定单位的数量聚合；跨单位（吨/件/千克）必须有业主换算表，否则**拒绝聚合** |
单位混算会产生错误总量 | 生产启用 Gate |
| 5 | 客户归并 | catalog 已投影 `BUYCOMPANYNAME`/`SELLERCOMPANYNAME` 文本；源库是否有客户主键列
待调查表确认 | 第一版按公司名称原样分组，unknown/同名归并限制写进报告限制说明 | Top N 客户可能因
名称不一致失真 | 生产启用 Gate |
| 6 | 产品维度 | 业主确认（2026-07-13）源库存在产品数据；**跨库（MySQL 品牌/型号）能力明确后置，
不作为 Batch 2 或分析 MVP 的硬阻塞**（`slots.py:33` "V1 MySQL seam only" 注释维持现状） | 第一版
只开放主数据库能稳定提供的产品维度 | 产品名不规范→Top N 失真（normalized 归并后置） | 生产启用 Gate |
| 7 | 区域维度 | 业主确认源库存在区域数据；结构化程度（省/市独立列还是 `SHIPTO` 文本）待调查表确认 |
有结构化字段则直接用；仅有自由文本则第一版将无法解析的行归入 unknown bucket | 区域解析错误→占比失真 |
生产启用 Gate |
| 8 | 数据时效 | 实时直连/同步库/T+1 **待业主确认**（业主 2026-07-13 明确列为待确认项） | 先按
"实时只读直连"假定，`data_as_of`=查询发起时刻 | 若实际有同步延迟，`data_as_of` 会误导用户 |
生产启用 Gate（影响报告口径标注） |
| 9 | 权限（价格/客户/区域/销售人员/明细导出） | `role_fields`/`row_filters` 机制已就绪但生产未配置
（§11） | 复用 P9 现有角色体系；价格/客户默认仅管理角色可见；导出需额外权限位；**配置缺失时默认
拒绝** | 默认放行违反 P9 设计初衷 | Batch 6 生产启用（Smoke 用测试角色） |

**已决策项（2026-07-13 业主拍板，冻结，不再列为待确认）**：

- `OR_ORDER` 源库存在数量/产品/区域等分析所需数据；问题定义统一为 Database Analytics Readiness（§11）。
- BI 库/数仓/销售汇总表：**不作为 MVP 开发阻塞**，保留为后续性能与数据架构优化项；MVP 用经审核的
  只读查询或只读视图。
- MySQL 品牌/型号跨库补充：**后置**，第一版只开放主数据库稳定提供的产品维度。
- PDF 导出：**不作为第一版硬要求**（第一版=页面预览+CSV+XLSX），选型为后续独立决策（§22），不得
  阻塞描述性分析与 Report Snapshot。
- ERP API 集成 / ERPAdapter 真实实现 / MES / WMS / MCP / Agent / 多数据源联邦分析 / 诊断性分析 /
  预测性分析 / 自动建议与决策 / 业务数据写入：当前阶段一律不开发（§30）。

业主原文的金额/时间细分口径（合同额 vs 开票额 vs 实付额 vs 出库金额，下单/审核/出库/开票/回款时间）
在**当前受控访问链路中均未暴露对应列**（不代表源库没有）——全部进入轨道 B 的字段映射调查表，由业主/
DBA 对照真实表结构填写。上表第 1-8 项统一阻塞的是"生产数据绑定"（轨道 B 生产启用 Gate，见
`02_sales_semantic_layer.md` §7），**不阻塞任何批次在 Smoke Dataset 上的开发与验收**。

---

## 13. Metric Registry Design

```python
class DerivedFormula(BaseModel):
    numerator_metric_id: str
    denominator_metric_id: str
    quantize: str = "0.01"              # Decimal 量化精度（展示层再做本地化格式）

class MetricDefinition(BaseModel):
    metric_id: str                      # e.g. "sales_amount_total"
    display_name: str
    value_kind: Literal["money","quantity","count","ratio"]
    unit: str | None                    # quantity 的计量单位；money 的币种由记录 currency 表达
    aggregation: Literal["sum","avg","count","min","max","count_distinct","derived"]
    source_field: str | None            # 简单聚合：Canonical 字段名（非原始 DB 列名）；derived 时为 None
    formula: DerivedFormula | None = None       # 仅 aggregation="derived" 时使用
    validity_filter_ref: str | None     # 有效订单口径引用（哪些 order_status 计入），口径本身待业主确认
    requires_role: str | None = None    # None = 无额外权限要求
    status: Literal["ready","pending_owner_confirmation"]
    owner_decision_ref: str | None = None       # 关联 §12 决策项编号，标明解锁条件
```

计算规则（2026-07-13 修订，与 §17 序列化纪律配套）：

- **money/quantity 全程 `Decimal`**，禁止 float 参与金额/数量运算；ratio 由 Decimal 计算后按
  `quantize` 量化。
- **quantity 类指标聚合前必须同单位**：跨单位（吨/件/千克）在没有业主换算表时**拒绝聚合**，绝不
  隐式相加——单位是 `CanonicalSalesRecord.quantity_unit` 独立字段（见 `02` §4）。
- **`avg_order_value` 必须是 `derived`**（`sum(sales_amount) / count_distinct(order_id)`），不得用
  `aggregation="avg"` 对行取平均——多行一单时按行平均是错的。
- 有效订单默认口径（Smoke 推荐默认：排除 `cancelled`）经 `validity_filter_ref` 显式引用；生产口径
  待 §12 第 3 项签字。

`MetricDefinition` 只描述"怎么算"，不含 SQL 字符串——真正的 SQL 由 Governed Query Builder
（Batch 3）按 `AnalyticsQueryPlan` + Query Catalog 现有的参数化模式拼装，延续"禁止拼接自由 SQL"
的 P9 铁律。Smoke 侧第一批指标（`sales_amount_total`/`sales_quantity_total`/`order_count`/
`avg_order_value`）全部 `status="ready"`（针对 Smoke 字段）；**生产绑定侧一律
`pending_owner_confirmation`**，直到轨道 B 字段映射调查表 + §12 口径签字后由独立小批次补齐
（不阻塞架构）。

---

## 14. Dimension Registry Design

```python
class DimensionDefinition(BaseModel):
    dimension_id: str                   # e.g. "region", "product", "customer"
    display_name: str
    source_field: str
    grain: Literal["exact","normalized"] # normalized = 需要别名映射(如客户名归并)
```

第一批只登记 `customer`（按公司名原样分组，`grain="exact"`，附带已知限制说明，见 §12 第 5 项）；
`region`/`product` 对生产绑定标记 `pending_owner_confirmation`（Smoke 侧 `ready`），架构预留但不接
生产字段。维度值为空的行进入统一 **unknown bucket**（"未知客户/未知产品/未知区域"），照常参与占比/
排名计算，并在 narrative 限制说明里披露 unknown 占比——空值处理规则在 `02_sales_semantic_layer.md`
§4 冻结。

---

## 15. Time / Period Semantics

冻结规则（业主原文 §4，逐项落地）：

- **周**：周一为一周起始（ISO 8601，Python `date.isocalendar()` 原生支持，零额外依赖）。
- **时区**：`Asia/Shanghai`（固定，不做多时区支持——当前系统未见任何时区处理代码，属新增能力，
  第一版硬编码即可，`待业主确认`是否需要可配置）。
- **季度**：自然季度（Q1=1-3月），**待业主确认**是否存在财务季度差异；若无特殊说明按自然季度实现。
- **半年**：H1=1-6月，H2=7-12月（自然半年）；**待业主确认**是否有财务半年周期。
- **年度**：自然年（1月1日-12月31日）；**待业主确认**是否有财务年度。
- **`data_as_of`**：查询发起时刻的时间戳（推荐默认；数据时效实时/同步/T+1 待业主确认，见 §12
  第 8 项——若确认为 T+1，需在报告限制说明中标注数据延迟），随 `ReportSnapshot` 持久化。
- **补录数据影响**：已生成的 `ReportSnapshot` 是**内容快照**，补录不改变历史快照（见 §21）；
  只有重新生成才会看到补录后的数据，且会生成**新版本**，不覆盖旧版本。

```python
class TimeRange(BaseModel):
    period_type: Literal["day","week","month","quarter","half_year","year","custom"]
    start: date
    end: date
    timezone: str = "Asia/Shanghai"

class ComparisonType(str, Enum):
    none = "none"
    previous_period = "previous_period"
    yoy = "yoy"
    mom = "mom"
```

`PeriodResolver`（Batch 5）是把 `period_type` + 锚点日期解析成 `TimeRange` + 对比基准
`TimeRange` 的纯函数，无状态、可单测，边界日期（月末/闰年/跨年同比）必须有专项用例。

---

## 16. AnalyticsQueryPlan

```python
class AnalysisType(str, Enum):
    total = "total"; trend = "trend"; ranking = "ranking"
    distribution = "distribution"; contribution = "contribution"; listing = "listing"

class AnalyticsQueryPlan(BaseModel):
    plan_id: str
    analysis_type: AnalysisType
    metric_ids: list[str]
    dimension_ids: list[str] = []
    time_range: TimeRange
    comparison: ComparisonType = ComparisonType.none
    top_n: int | None = None
    filters: dict[str, str] = {}        # dimension_id -> value，走 row_filters 同款参数化通道
    requested_by_role: str
```

`AnalyticsQueryPlan` 由 Analytics Planner（规则优先，参照答案预算改造"规则优先、LLM 仅用于歧义"
的既定不变量）从自然语言问题产出，再交给 Governed Query Builder 翻译成参数化 SQL——**复用**
`domain/db/catalog.py` 的 SELECT-only/禁 DML/禁 `SELECT *`/占位符校验逻辑，不新建一套校验规则。

---

## 17. StructuredAnalysisResult

```python
class ChartPayload(BaseModel):
    chart_type: Literal["line","bar","pie","table"]
    series: list[dict]                  # 与 ChartPanel.vue 现有 option 透传模式对齐（见 §23）

class StructuredAnalysisResult(BaseModel):
    plan_id: str
    generated_at: datetime
    data_as_of: datetime
    kpis: list[dict]                    # {metric_id, value, delta, delta_pct}
    charts: list[ChartPayload]
    tables: list[dict]                  # {columns, rows} 与 TableEvent 结构呼应（events.py:89-93）
    row_count: int
    source_query_ids: list[str]         # 对应 Query Catalog item id，供 Audit 使用
    narrative_facts: dict               # 只含数值事实，供 LLM 组织语言（§18 边界）
```

**序列化纪律（2026-07-13）**：`kpis`/`tables` 中的金额、数量等 `Decimal` 值在 API JSON 里一律序列化
为**字符串**（保留精度，避免 IEEE754 浮点误差）；比率按 `DerivedFormula.quantize` 量化后同样以字符串
输出。前端只做展示格式化，不得 `parseFloat` 后再参与任何计算——Batch 3 实现、Batch 4 类型镜像共同
遵守。

---

## 18. Numerical Calculation Boundary

业主原文 §10 全部冻结：SQL/Python 负责一切数值计算（SUM/COUNT/AVG/MIN/MAX/GROUP BY/同比/环比/
占比/排名/贡献度）；LLM **只**把 `StructuredAnalysisResult.narrative_facts` 组织成自然语言，
不得修改数值、不得新增结构化结果之外的事实。第一版评估三种narrative 生成方式（确定性模板 / 模板+LLM
润色 / 纯 LLM narrative）留给 `03_descriptive_analytics.md` 给出对比实验设计和验收指标（准确性/
延迟/成本/数值一致性/可测试性），本文件只冻结边界，不预设实验结论。

---

## 19. Narrative Policy

输出结构固定为业主原文 §10 第 5 条七段式：数据范围 / 核心指标 / 趋势 / 排名和分布 / 数据变化描述 /
数据截止时间 / 数据来源 / 限制说明。禁用词表（导致/原因是/必须/建议立即/预测/风险很高）作为
`03_descriptive_analytics.md` 的自动化测试断言项（正则扫描 narrative 输出），除非对应结论有明确
证据字段来源并标注来源，否则测试直接 fail——这是把业主的边界要求转成可执行 Gate，而不是停留在文档
约定层面。

---

## 20. Report Service Design

```
ReportRequest → PeriodResolver → ReportTemplateRegistry → 调用多个 AnalyticsQueryPlan
  → ReportSnapshot → ExportRenderer
```

`ReportTemplateRegistry` 把六种周期统一成"由 period_type + 指标组合 + 章节模板 + 图表粒度 +
明细层级决定"的单一 `ReportService`，**不做六套独立服务**（业主原文 §4 硬约束）。第一版只支持
"用户按需点击生成"，不接入任何调度器/Celery/Redis/MQ——耗时任务如需异步，复用现有
FastAPI `BackgroundTasks` + 新建一张 SQLite `report_jobs` 表（模式参照
`IngestionJobRow`/`SqliteIngestionJobStore`，但**不复用**同一张表，因为语义不同——摄取任务和
报表生成任务的生命周期字段不一样，混用会污染两边的查询）。

---

## 21. Report Snapshot Design

字段（业主原文 §11 全量冻结，补充实现细节）：

`report_id, report_type, period_type, period_start, period_end, data_as_of, template_id,
template_version, metrics_snapshot, charts_snapshot, tables_snapshot, narrative,
source_query_ids, release_id, workspace_mode, created_at, created_by, created_by_role, status,
export_artifacts, content_hash, is_latest`

- `content_hash`：对 `metrics_snapshot + charts_snapshot + tables_snapshot + narrative` 做
  确定性序列化后 SHA-256，用于"页面预览与导出内容一致性"校验（导出时重新计算 hash 与快照比对，
  不一致直接拒绝导出并审计）。
- 重新生成同周期报告：新建一行，`is_latest=true`，旧行 `is_latest=false`（不删除、不覆盖）；
  `release_id` 沿用 §7 的 `current_release_id`，保证可追溯到当时的索引/配置版本。
- 补录数据后旧报告内容**不变**（快照即定稿），只有点"重新生成"才会看到新数据，新版本的
  `data_as_of` 会晚于旧版本。

---

## 22. Export Design

依赖现状（已核实，见 §1、下表）：

| 依赖 | 是否已有 | 用途 | 许可证 | 备注 |
|---|---|---|---|---|
| `openpyxl>=3.1` | ✅ 已有（`apps/api/pyproject.toml`） | XLSX 读写 | MIT | 可直接用于 Batch 6 |
| `python-docx>=1.1` | ✅ 已有 | Word 生成 | MIT | 本计划不做 Word 导出，暂不用 |
| `PyMuPDF>=1.24` | ✅ 已有 | PDF 处理（现有仅用于摄取解析） | AGPL-3.0（⚠️ 商业分发需注意，
仅内部使用风险低，若产品对外分发需法务复核） | 可复用做 PDF 生成，但需先确认许可证合规性 |
| `pdfplumber` | 可选 extra | PDF 表格提取 | MIT | 与导出无关 |
| pandas | ❌ 未见 | — | — | 第一版不引入，用标准库 `csv` + `openpyxl` 足够 |
| reportlab/weasyprint | ❌ 未见 | — | — | 若选 PDF 正式报告格式，二选一需要新增依赖，见下 |
| echarts/vue-echarts | ✅ 已有（前端） | 图表渲染 | Apache-2.0 | 复用 `ChartPanel.vue` |
| exceljs/jspdf | ❌ 未见 | — | — | 第一版导出走后端生成，前端不需要 |

**第一版格式建议**（业主 §5 分层要求的落地）：

1. 页面预览（Markdown/HTML 快照）——**零新增依赖**，用 Jinja2 风格的简单字符串模板即可（标准库
   `string.Template` 或已有依赖里若无模板引擎，第一版用 f-string 拼装，避免引入新依赖）。
2. CSV 明细导出——标准库 `csv`，零新增依赖。
3. **XLSX**（推荐优先于 PDF）——已有 `openpyxl`，零新增依赖，多 Sheet（摘要/KPI/趋势/区域/产品/
   客户/明细）实现成本最低。
4. PDF——**业主已决策（2026-07-13）：后置，不作为第一版硬要求**。第一版 = 页面预览 + CSV + XLSX
   （已满足业主 §5 分层的"预览 + CSV + 至少一种正式报告格式"最低要求）。PyMuPDF（AGPL、职责混用）
   vs 新增 `reportlab`（BSD 类）的选型作为**后续独立决策 + 独立小批次**，决策前 Batch 6 不含 PDF、
   不新增任何 PDF 依赖，PDF 也不得阻塞描述性分析与 Report Snapshot。上表两方案对比保留供未来决策
   参考（届时倾向方案 B）。

导出治理（业主原文 §5 硬约束）：复用 `row_filters`/`role_fields`/`SecretProvider`；记录审计
（复用 `AuditRecord`/Outbox）；不泄露 Secret；不输出无权限列（复用 `apply_result_policy`）；
设最大行数（复用 `max_rows` 模式）和最大文件大小（新增配置项）；导出内容必须与
`ReportSnapshot.content_hash` 一致，**不得在导出时重新查询**——`ExportRenderer` 只读
`ReportSnapshot` 里已经落盘的 `metrics_snapshot`/`tables_snapshot`，不接触 `sql_executor`。

---

## 23. Frontend Contract

已核实可直接复用的组件（无需新造，避免与现有设计系统冲突）：

- [`ChartPanel.vue`](../../../apps/web/src/modules/console/components/ChartPanel.vue)（1-130 行）
  ——基于 echarts/vue-echarts 封装，props `title/subtitle/unit/timeRange/option/height/loading/empty`，
  已内置统一配色（第 61 行）和 loading/empty 态，已 `use([BarChart,LineChart,PieChart,...])`
  （18-32 行）——折线/柱状/占比图直接复用。
- [`MetricCard.vue`](../../../apps/web/src/modules/console/components/MetricCard.vue)（1-34 行）
  ——KPI 卡片，props `icon/label/value/delta/deltaUp/tone`，直接复用做分析结果摘要。
- [`DynamicResultTable.vue`](../../../apps/web/src/components/DynamicResultTable.vue)（1-53 行）
  ——通用结果表格，props `title?/columns:string[]/rows:unknown[][]`，已在 chat/dialogue 场景使用，
  Top N 表格/明细表直接复用。

**需要新建**（业主 §12 要求，不得与现有冲突）：

- 一级路由 + 导航（当前 [`router/index.ts:9-27`](../../../apps/web/src/router/index.ts) 是扁平
  路由表，`/`、`/dialogue`、`/qa`、`/knowledge`、`...consoleRoutes`，**没有 workspace 切换器/
  dispatcher 组件**，需要新增）。
- 分析消息卡（KPI 卡片 + 图表 + Top N 表格 + 明细表 + 数据截止时间 + 数据来源 + 导出按钮的组合容器）。
- 报表页面/报表消息卡（类型/周期/状态/生成时间/data_as_of/预览/下载/历史版本）。
- 空状态推荐问题列表（业主原文 §12 第 4 条六个示例问题）。

[`ExportsPage.vue`](../../../apps/web/src/modules/console/pages/ExportsPage.vue)（1-89 行）是
**纯静态占位页**，`tasks` 硬编码数组，无事件绑定，**未对接任何 API**——不能假设它已有能力，
Batch 6 需要从零接线。`ReleasesPage.vue`（第 8 行注释明确"展示用静态数据，未接后端"）、
`AuditLogPage.vue`（无 API 导入）同样是占位；`QueryCatalogPage.vue`/`DatasourcesPage.vue` 是
**真实接线**（`getQueryCatalog`/`getDatasources` → `/api/admin/query-catalog`/`/api/admin/
datasources`，受 `VITE_AI_CONSOLE_MOCK` 开关控制走 mock 兜底，`modules/console/api/index.ts:174-188`）。

Chat/Sessions 请求体契约（`packages/shared-types/src/chat.ts:9-16`）：`ChatRequest{message,
session_id?,kb_id?,collection_name?,history?,stream?}`，**当前无 workspace 字段**（与后端一致，
见 §9）。SSE 事件类型（`packages/shared-types/src/events.ts:5-15,93-103`）10 种，与后端
`schemas/events.py` 一一对应，**FROZEN**。

Knowledge Workspace 现有布局/能力**不得因本计划回归**——Batch 4 的验收门必须包含对
`/qa`、`/dialogue`、`/knowledge` 三个现有页面的手工回归。

---

## 24. Security / Governance

复用清单（不新建平行体系）：Query Catalog、参数化 SQL、row_filters、role_fields、
SecretProvider、Audit（`AuditRecord`+Outbox）、Result Policy（`apply_result_policy`）、
data classification（`sensitive_fields`/`enum_labels`，见 §11 最后一条）。

硬禁止：任意 NL2SQL、`execute_sql(sql)` 工具、`SELECT *`（已有 `_validate_catalog_sql` 强制）、
直接暴露生产表、写入 ERP/MES、使用高权限账号、无权限导出客户/价格/订单明细。

---

## 25. Observability

Trace/Audit 新增记录字段（业主原文 §13 全量冻结）：`workspace_mode, business_capability,
analytics_plan_id, metric_ids, dimension_ids, filter keys(不含值), period_start/end, comparison,
analysis_type, row_count, data_as_of, report_id, export_format, latency, outcome, release_id`。
复用现有 `SpanRecord`/`AuditRecord`/Outbox 通道，**不新建第二套观测管线**；`_record_audit`
（`application/db_service.py:187-202`）的 denied-audit 模式（`outcome="denied", reason=...`）
直接套用到 Business Workspace 的权限拒绝场景。

---

## 26. Smoke Dataset

因当前应用尚未建立面向分析的受控访问路径、且业务口径未经业主签字（§11 Database Analytics
Readiness、§12），**Batch 2 必须先造一份独立的销售 Smoke Dataset**，业主原文 §7 的全部要求
（≥24 个月、多区域/产品/客户、含取消订单、含空值边界、可重复 seed、独立 SQLite、脚本可重建）
作为 Batch 2 工单的核心交付物，字段命名采用 Canonical Sales Model（`sale_date, order_id,
customer_id, customer_name, product_id, product_name, product_series, quantity, quantity_unit,
unit_price, sales_amount, region, salesperson, company_id, order_status`，可选 `cost_amount,
gross_profit, currency, channel, warehouse_id`；金额/数量为 `Decimal`，类型与空值规则见 §13 与
`02` §4）。Smoke 数据须包含**多计量单位样本**（如吨/件并存）与各维度空值行，使单位纪律和
unknown bucket 都有黄金验证覆盖。
黄金问题清单直接采用业主原文 §7 示例（本月销售额/订单数、12 个月趋势、同比环比、Top 10 客户、
区域占比、环比下降产品、生成/导出月报）。

**这份 Smoke Dataset 的字段名会和未来真实业务字段名不同**（因为业主口径尚未确认），Batch 2
工单必须显式声明 Canonical Sales Model 与真实 Oracle `OR_ORDER` 之间**没有**自动映射关系——
映射经 `SalesSourceBinding`/`SourceFieldMapping` 纯契约（`02` §4，轨道 B）描述，只有 §12 口径
签字 + 轨道 B 生产启用 Gate 全绿后，才由独立小批次落地真实绑定（经审核的 catalog 条目/只读视图 →
Canonical Model），Analytics/Report 上层代码不因此变动。

---

## 27. Batch Dependency Graph

```
Batch 1 Workspace Foundation（无阻塞，可立即开始）
   │
   ▼
Batch 2 Sales Semantic Layer + Database Analytics Readiness
        （架构+Smoke Dataset 无阻塞；生产数据绑定阻塞于 §12 口径 + 轨道 B 生产启用 Gate）
   │
   ▼
Batch 3 Descriptive Analytics Core（依赖 Batch 1+2；Smoke Dataset 上可全量验收，生产数据验收阻塞于 §12）
   │
   ▼
Batch 4 Business Workspace Frontend（依赖 Batch 3 API 契约冻结）
   │
   ▼
Batch 5 Report Service（依赖 Batch 3 的 AnalyticsQueryPlan 可被多次调用）
   │
   ▼
Batch 6 On-demand Export（依赖 Batch 5 的 ReportSnapshot）
   │
   ▼
Batch 7 Optional RAG Enrichment + Release（依赖 Batch 1-6 全部完成，且是本计划范围内最后一批）
```

Batch 2、3 的 Smoke Dataset 路径与真实数据路径**解耦**——真实数据路径可以在业主确认口径后随时
并入，不阻塞其余批次先在 Smoke Dataset 上把架构、前端、报表、导出全部跑通。

---

## 28. Version Plan

沿用现有 `v0.1.0` 之后的 SemVer 递增节奏（参照 `docs/release/v2_cutover.md` 已有模式，
**未逐条核实**该文件当前内容是否仍适用，标注"待核实"）。建议 Batch 1-3 落地后打一个
`v0.2.0-business-alpha` 预发布标签（内部验证用，不对外），Batch 4-6 完成后视 §12 决策解决情况
决定是否打正式 `v0.2.0`；若 §12 待确认项（金额字段、业务日期、有效订单状态、数量单位与换算、
数据时效、权限配置）到 Batch 6 仍未签字，版本号止步于 alpha，真实业务数据不上线（Smoke 链路的
功能验收与发布准备不受影响）。

---

## 29. Risks and Rollback

| 风险 | 缓解 |
|---|---|
| Owner Decision Matrix 长期未决，Analytics 停留在 Smoke Dataset 阶段 | 架构与前端仍可交付并验收，
标注"待接入真实数据"，不阻塞其余工作 |
| `workspace_mode` 默认值处理不当导致老前端请求路由异常 | Batch 1 Gate 强制回归现有 `/qa`/`/dialogue`
全部测试 + 手工验证，默认值必须是 `"knowledge"` |
| PDF 后置后被遗忘，用户误以为第一版含 PDF | §22 与 Batch 6 工单已冻结"第一版=预览+CSV+XLSX"；
PDF 作为独立后续决策项写入 Batch 7 发布准备清单复查 |
| "源库有数据"被误读为"可以直连生产" | 轨道 B 生产启用 Gate（§12 口径签字 + 字段映射确认 + DBA
只读账号与查询代价评估 + catalog/只读视图经 P9 校验入目录 + 生产抽样对拍）全绿前，任何默认配置
不得让分析读到生产数据 |
| 每批 Codex 实现偏离契约 | Claude 每批独立复核 diff + 跑 Gate 测试后才 stage/commit，Codex 不自行提交 |
| 真实 Oracle 库压力（聚合查询可能是全表扫描） | Batch 2 真实数据接入时必须先让业主/DBA 确认索引情况，
禁止在没有 `max_rows`/查询超时保护的情况下对生产库跑聚合 SQL |

回滚：每个 Batch 都是独立提交，出问题可 `git revert` 单个 Batch 的提交而不影响前序 Batch（前提是
后续 Batch 严格只加不改前序契约——这是 Batch 工单里"允许修改文件"清单要严格限定的原因）。

---

## 30. Non-goals

业主原文 §3、§15 列出的全部非目标原样冻结：诊断性分析、预测性分析、自动建议、自动决策、定时报表、
ERP/MES/WMS 写入、MCP、Agent/Multi-Agent、微服务、消息队列、真实多租户、复杂权限体系重建。

2026-07-13 业主追加确认的当前非目标：**ERP API 集成与 ERPAdapter 真实实现**（连纸面骨架也不做，
只保留 `SalesSourceBinding` 纯映射契约）、**多数据源联邦分析**、**跨库（MySQL）品牌/型号维度补充**
（后置）、**BI 库/数仓/销售汇总表建设**（后续性能优化项）、**PDF 导出**（第一版不含，选型后置）、
**业务数据写入**。

---

## 附：本次审计方法论说明

- 4 个只读 Explore 子代理并行核实：(a) 答案预算核心与平台契约、(b) DB 治理与数据源现状、
  (c) 前端 Workspace 与可复用组件、(d) 依赖清单与导出能力现状；本人直接读取
  `schemas/chat.py`、`schemas/events.py`、`core/config.py`、`domain/db/slots.py`、
  `application/container.py` 交叉核实子代理结论。
- 全量后端测试通过 `apps/api/.venv/Scripts/python.exe -m pytest -q` 实际跑通验证（0 failed/error）。
- 未发现的能力一律写"仓库中未找到"，未确认的业务口径一律写"待业主确认"，不臆测。
