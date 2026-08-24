# 系统运行机制操作手册（当前仓库真值）

> 本文只描述 `enterprise-rag-v2` 当前仓库和当前本地配置的真实运行状态。审计依据依次为真实 API 调用方、Container 装配、Service 调用链、领域约束、回归测试和只读数据库状态；类名、注释和历史 Batch 只作辅助证据。

统一状态标签：

| 标签 | 含义 |
|---|---|
| `CURRENT_PRIMARY` | 当前配置下的权威运行主链 |
| `IMPLEMENTED_DISABLED` | 已有实现，但当前根 `.env` 关闭 |
| `CONTROL_PLANE_ONLY` | 控制面或合同基础已完成，尚未进入对应业务执行 |
| `LEGACY_COMPATIBILITY` | 仍可运行或被适配器调用，但只承担兼容职责 |
| `SUPERSEDED` | 已被新机制替代，不再拥有当前决策权 |
| `NOT_IMPLEMENTED` | 尚无可用实现或当前入口明确返回未就绪 |

---

## 0. 当前运行真值

### 0.1 审计基线

| 项目 | 当前值 |
|---|---|
| 审计时间 | 2026-08-20 15:18:16 +08:00 |
| Git 分支 | `codex/batch-knowledge-base-release-snapshot` |
| Git HEAD | `7093829bb4ea6bc42f1242981c16ed9d9806617f` |
| 工作区 | 审计开始前已存在未提交修改；本轮只修改本文档，不归并或覆盖其他文件 |
| Alembic 代码 head / `data/app.db` revision | `20260819_0028` / `20260819_0028` |
| 持久化 | `sqlite`，主状态库为 `data/app.db` |
| 当前应用 Release manifest | `rel-20260721-073257`，hash 有效且 `active=true`；记录的 Git commit 是 `90a60d5e...`，不是当前 HEAD |
| 配置优先级 | 根 `.env` 是运行真值；YAML 仅为审计镜像，不能单独启用能力 |

### 0.2 当前 Primary 路径

当前架构权威状态为 `CURRENT_PRIMARY`：唯一运行时责任链是
`Query Routing -> Execution -> Evidence -> Analysis -> Delivery`。这里的
“五层”描述职责与合同边界，不等于所有能力都已经完成五层切流；以下各路径仍按真实接线
分别标记 `CURRENT_PRIMARY`、`CONTROL_PLANE_ONLY` 或 `LEGACY_COMPATIBILITY`。
Frontend 是 Delivery 输出的消费端，不是第六层。

普通聊天的唯一真实入口状态为 `CURRENT_PRIMARY`：

```text
Vue 智能对话
  -> runBusinessTurn / streamChat
  -> POST /api/chat
  -> LegacyChatIngressAdapter（受控输入适配）
  -> QueryEnvelope + RuntimeSnapshot
  -> 单次 ContextPacket
  -> GLM UnderstandingCandidate
  -> 确定性槽位/策略/授权收口
  -> GoalRouting
  -> AuthorizedScopeGrant
  -> RoutePlan
  -> LegacyExecutionIntentAdapter
  -> doc / db / business / hybrid / direct_answer_no_tools
```

`decide_route` 仍会为兼容或观测而计算，但有效 `RoutePlan` 存在时不能覆盖计划；旧 `kb_id` 路由表不再是普通聊天总入口。

文档知识问答的当前主链状态为 `CURRENT_PRIMARY`：

```text
knowledge Goal + ScopeGrant
  -> Department / Organization ACTIVE QUERY Grants
  -> EligibleKnowledgeBaseSet
  -> RetrievalTargets（1–10 个，稳定排序）
  -> 精确 AuthorizedKnowledgeBaseSnapshot
  -> AnswerService（执行全部 targets，同时最多 3 个任务）
  -> 每库检索结果 -> 全局 RRF -> 一个 EvidencePack
  -> DocumentRagPrimaryRuntime
  -> ExecutionResultBatch -> Governed Evidence + Sufficiency
  -> Verified Analysis -> Delivery Plan / AnswerViewModel
  -> 兼容 answer_delta + canonical citations
```

当前 `FF_V2_DELIVERY_VIEW_SSE_V1=false`，所以内部 `AnswerViewModel` 投影为现有 SSE 文本和引用，不发布 `answer_view` SSE。

### 0.3 当前主要开关

- QueryEnvelope、Query Understanding Brain、GoalRouting、ScopeGrant、RoutePlan、统一聊天入口：均为 `true`，状态 `CURRENT_PRIMARY`。
- 动态 Grant 目录、授权资源路由、KB Release pipeline、请求级 Snapshot、Document RAG Primary：均为 `true`，状态 `CURRENT_PRIMARY`。
- Profile 语义选库：根 `.env=false`，状态 `IMPLEMENTED_DISABLED`；普通 `all_authorized` 主链也不调用该选择器。
- Delivery View Model：`true`；Delivery View SSE：`false`，状态 `IMPLEMENTED_DISABLED`。
- Governed Report Narratives：`false`，状态 `IMPLEMENTED_DISABLED`。
- Entity Registry：`true`，但无活动发布和字段映射，状态 `CONTROL_PLANE_ONLY`。

### 0.4 当前真实数据摘要

- Knowledge Base：10 条，其中 8 条 active、2 条 deleted。
- ACTIVE QUERY Grant：1 条，`Organization organization-default -> KB pdf`；没有 Department QUERY Grant。
- Active KB Release：1 条，属于 `policy-v2`；但该 KB 为 `PENDING` 且没有 QUERY Grant。
- 被授权的 `pdf` 为 `CONFIRMED`，但仍是 `legacy` 且没有 Active Release。
- 当前 Grant、分类、Release 与 artifact 条件的交集为 **0 个 Eligible Knowledge Base**。
- Entity Registry：0 draft、0 release、无 runtime pointer、0 active entity；不存在真实销售/物流字段映射。
- 经营分析快照：`apps/api/data/lf_ceshi_analytics.db`，`sales_orders` 13,736 行，日期范围 2018-01-02 至 2020-08-17；它是只读验证快照，不是 Oracle 实时查询。
- 报表：24 个 ready snapshot、0 个当前 job。

---

## 1. 当前权威运行链

### 1.1 摄入

状态：`CURRENT_PRIMARY`。

根 `.env` 开启 `FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE=true`。上传、替换、重命名、检索启停和删除先进入 `KnowledgeBaseChangeService`，形成不可变 Revision、候选 ContentVersion 和 ChangeJob，不直接改写在线 Release。

```text
管理端文档变更
  -> 安全校验与内容 hash
  -> 不可变 Document Revision
  -> 候选 ContentVersion / ChangeJob
  -> 人工批准 ProfileVersion
  -> 离线构建 DocumentIndexVersion + TableFactIndexVersion
  -> 构建 ProfileIndexVersion
  -> 构建并验证 KnowledgeBaseRelease
  -> 显式 activate / rollback CAS
  -> active_release_id
```

管理 API 位于 `/api/admin/knowledge-base-operations`。`pending_activation` 只表示候选被冻结，不表示在线检索已经切换。

文件“检索”开关在 Release 模式下创建 `set_document_enabled` ChangeJob，只改变候选 ContentVersion manifest；只有后续 Release 构建、验证并激活后才影响新请求。

Release 模式关闭后的即时 raw/vector/TableFact 摄入状态为 `LEGACY_COMPATIBILITY`。Markdown 结构化、XLSX 增强、PDF 噪声过滤和 GLM OCR 当前开启。TableFact 表格映射不等于 Entity Registry 的业务数据库字段映射。

### 1.2 文档知识问答

状态：`CURRENT_PRIMARY`。

1. 前端普通聊天不提交 `kb_id`、`resource_ids`、`resource_scope_mode` 或 `collection_name`。
2. `/api/chat` 从认证 principal、owned session 和活动应用 Release 构建可信 `QueryEnvelope`；旧客户端资源字段也只是 requested scope，不是授权。
3. Query Routing 只读取一次共享上下文。Query Understanding Brain 只输出不可执行候选，确定性订单号、时间、实体和授权事实优先。
4. `GoalRoutingService` 产生 Goal，`AuthorizedScopeService` 签发 `ScopeGrant`，`RoutePlanService` 产生并校验 `RoutePlan`。
5. knowledge Goal 使用全部 Eligible targets，不做 Profile Top-N 语义选择。
6. `AnswerService` 对每个固定 target 最多检索一次；跨库 RRF 比较 rank，不比较不同索引的 raw cosine score。
7. 只有通过 KB、Release、Document/Revision 和 artifact lineage 校验的结果进入一个 `EvidencePack`。
8. `DocumentRagPrimaryRuntime` 把同一次结果收口为 Execution、Evidence、Verified Analysis 和 Answer View，不进行第二次隐藏检索。
9. Citation 从同一 Evidence/Citation Catalog 投影，前端不重建引用。

普通常识或闲聊走 `general_conversation -> direct_answer_no_tools`，只调用回答 Generator，不进入知识检索、数据库或业务工具。状态：`CURRENT_PRIMARY`。

当前 Eligible 集为空，所以知识问答会在生成前得到安全的无候选结果；这不是前端选库问题，而是 Grant 与 Active Release 没有形成可运行交集。

### 1.3 部门授权多知识库检索

状态：`CURRENT_PRIMARY`。

```text
认证 actor/session
  -> 恰好一个 ACTIVE primary Department
  -> Department ACTIVE QUERY Grants
  + canonical Organization ACTIVE QUERY Grants
  -> 稳定去重授权 KB 集合
```

admin、analyst、viewer 的普通聊天都经过同一规则。管理员身份、KB owner、`owner_actor_id=NULL`、KB 名称和前端参数都不会创建授权。`owner_actor_id=NULL` 不再代表正式公共知识库。

| 对象 | 当前职责 | 明确不负责 |
|---|---|---|
| `AuthorizedScopeGrant` | 固定 capability/source/KB/document/row/field 最大授权边界及版本/hash | 不保证每个 KB 可检索 |
| `EligibleKnowledgeBaseSet` | 在 Grant 内检查 CONFIRMED、非 emergency、`release_v1`、ready Active Release 和 artifacts | 不固定本次读取版本 |
| `RetrievalTargets` | 稳定排序、去重的精确执行集合；最多 10 个 | 不代表同时并发 10 个 |
| `AuthorizedKnowledgeBaseSnapshot` | 只固定精确 targets 的 Release、内容、文档索引、TableFact 索引、Profile 和 ProfileIndex | 不捕获整个 ScopeGrant |

硬边界：

- 普通 `all_authorized` 主链最多 10 个 targets；第 11 个明确拒绝，不静默截断。
- 最大并发数是 3；这是同时运行的任务数，不是“最多查询 3 个库”。1–10 个 targets 都会进入队列。
- 完成先后不改变 Evidence 顺序，结果按受治理 route order 合并。
- 不同 KB 可以固定不同 `ProfileIndexVersion`；当前主链不要求共用一个版本。
- 普通 `all_authorized` 主链不调用 Profile 语义选库，也不做 Top 3 截断。
- 普通用户页面没有知识库选择器，也没有 scoped/all-authorized 手工范围选择。
- Snapshot 前、检索前、Evidence ingress 和 Delivery/Citation 前重验授权与 lineage；撤权、会话撤销、emergency 或错绑均 fail closed。

### 1.4 DB 与业务分析

#### 精确 DB 查询

状态：`CURRENT_PRIMARY`。

`RoutePlan -> db -> DbService -> QueryCatalog -> RoutingSqlExecutor` 是当前精确订单/运单查询路径。无确定性槽位时拒绝全表扫描；SQL 参数绑定，并由 role/source/row/field policy 约束结果。

`application.local.yaml` 配置了两个只读 Oracle slot（销售、物流），均要求非 root。MySQL executor 已实现但当前没有启用 MySQL slot；`InMemorySqlExecutor` 只在测试环境使用。

| 路径 | 状态 | 当前含义 |
|---|---|---|
| Oracle sales/express | `CURRENT_PRIMARY` | 本地配置选中的 executor；本次未连接远端验证可达性 |
| MySQL | `IMPLEMENTED_DISABLED` | 实现存在，但当前无 enabled source slot |
| InMemory | `IMPLEMENTED_DISABLED` | 只在 `app_env=test` 使用，不是业务数据源 |

#### 描述性经营分析

状态：`CURRENT_PRIMARY`。

`RoutePlan -> business -> BusinessService -> 本地只读 SQLite validation snapshot` 是当前描述性分析路径。数据只在同步脚本刷新后变化，不能冒充 Oracle 实时分析或已批准的生产指标口径。

`BusinessService` 内部能力路由器只在已经确定的 business Goal 内分派 descriptive analytics、business lookup 和报告请求，不再拥有顶层 Query Routing 权限。

#### Hybrid 与通用运行时基础

- `hybrid` 适配到 `_run_hybrid_answer`，状态 `LEGACY_COMPATIBILITY`；尚未进入 Document RAG Primary 的完整 Evidence/Analysis 闭环。
- Container 已构造通用 `PlanExecutor`、Evidence assembler、sufficiency judge、verified snapshot builder 和 delivery planner，但普通 business/db/hybrid 聊天没有调用整套编排，状态 `CONTROL_PLANE_ONLY`。
- 当前五层权威边界是 `Query Routing -> Execution -> Evidence -> Analysis -> Delivery`；Delivery 是独立第五层，只消费已验证 Analysis 输出和 Evidence 拥有的 Citation 身份，不是可绕过 Evidence 的数据访问层。

### 1.5 报表与 Delivery

独立 `/api/reports` 状态为 `CURRENT_PRIMARY`：生成 job、读取 snapshot、预览、HTML 预览、导出状态、下载和列表均已接线。`POST /api/business/analytics/{detail_id}/report` 可把已冻结的 Business Analysis detail 保存为 ReportSnapshot。

`/api/reports/generate` 读取同一 validation snapshot，不是客户 Oracle 实时报告。HTML、Markdown/CSV/XLSX 导出已实现；PDF 开关为 `true`，但本次只读审计没有启动 renderer，所以 Chromium/PDF 健康仍需环境确认。

| 能力 | 状态 | 当前行为 |
|---|---|---|
| 文档 RAG 内部 `AnswerViewModel` | `CURRENT_PRIMARY` | 生成唯一视图，再投影兼容文本和 Citation |
| `answer_view` SSE | `IMPLEMENTED_DISABLED` | `FF_V2_DELIVERY_VIEW_SSE_V1=false` |
| Governed Report Narratives / 聊天报告 Artifact 自动落库 | `IMPLEMENTED_DISABLED` | `FF_V2_GOVERNED_REPORT_NARRATIVES_V1=false` |
| BusinessService 的 `report_generation` | `NOT_IMPLEMENTED` | 明确返回 capability not ready |
| 通用 AgentRun Delivery planner | `CONTROL_PLANE_ONLY` | 已装配，未成为普通 business/db/hybrid 主链 |

---

## 2. 当前核心 DTO 和层间边界

| DTO / 边界 | 产生方 -> 消费方 | 当前约束 | 状态 |
|---|---|---|---|
| `ChatIngressRequest` | `/api/chat` adapter -> builder | 客户端资源输入不是授权 | `CURRENT_PRIMARY` |
| `RuntimeSnapshot` / `QueryEnvelope` | 服务端身份/session/release -> Query Routing | 固定 actor、session revision、release、registry/data profile/source binding | `CURRENT_PRIMARY` |
| `ContextPacket` | 单次 context assembly -> GoalRouting | 下游不得建立第二套对话记忆 | `CURRENT_PRIMARY` |
| `UnderstandingCandidate` | GLM brain -> deterministic resolver | 不可执行，不能含 SQL、工具或授权结论 | `CURRENT_PRIMARY` |
| Goal / `AuthorizedScopeGrant` / `RoutePlan` | Query Routing -> Execution adapter | 计划校验后才可执行，旧 router 不能覆盖 | `CURRENT_PRIMARY` |
| `EligibleKnowledgeBaseSet` | resolver -> target builder | 只含当前可运行的授权 KB | `CURRENT_PRIMARY` |
| `RetrievalTargets` | builder -> snapshot/AnswerService | 精确、稳定、去重，最多 10 个 | `CURRENT_PRIMARY` |
| `AuthorizedKnowledgeBaseSnapshot` | snapshot service -> retrieval/guards | 只固定 targets；每 KB 保留自己的 lineage | `CURRENT_PRIMARY` |
| `ResourceSelectionPlan` | resource router -> AnswerService | 当前 mainline selected 必须等于 targets | `CURRENT_PRIMARY` |
| `EvidencePack` | Retrieval/RRF -> Document Primary/Citation | 保留 KB、Release、index、Document/Revision provenance | `CURRENT_PRIMARY` |
| `ExecutionResultBatch` | document adapter -> Evidence | payload 与 provenance/policy proof 一起封口 | `CURRENT_PRIMARY`（文档） |
| Governed Evidence / Sufficiency | Evidence -> Analysis | Evidence 不调用工具 | `CURRENT_PRIMARY`（文档） |
| Verified Analysis | Analysis -> Delivery | Claim/Calculation/Limitation 必须绑定 Evidence | `CURRENT_PRIMARY`（文档） |
| Delivery Plan / `AnswerViewModel` | Delivery -> SSE/frontend | 只组织已验证内容和既有 Citation，不新增事实 | `CURRENT_PRIMARY`（文档） |
| `CitationItem[]` | canonical mapper -> SSE/frontend | 端到端唯一映射，前端不二次组装 | `CURRENT_PRIMARY` |

---

## 3. 当前能力状态矩阵

| 能力 | 状态 | 当前权威说明 |
|---|---|---|
| Vue 普通聊天唯一提交入口 | `CURRENT_PRIMARY` | 只提交 `/api/chat`，没有浏览器侧 workspace 预检拦截 |
| QueryEnvelope / GoalRouting / RoutePlan | `CURRENT_PRIMARY` | 当前顶层理解与总路由 |
| `decide_route` 作为总入口 | `SUPERSEDED` | 只保留比较、观测和 flag-off 兼容 |
| 旧客户端 KB 参数决定检索范围 | `SUPERSEDED` | 普通前端不发送，后端也不当授权 |
| Department / Organization QUERY Grant | `CURRENT_PRIMARY` | 普通用户与 admin 统一授权来源 |
| `owner_actor_id=NULL` 公共库语义 | `SUPERSEDED` | 不产生授权 |
| Eligible / targets / exact snapshot | `CURRENT_PRIMARY` | 授权、可运行集合、执行集合和固定版本分层 |
| 1–10 targets、最大并发 3 | `CURRENT_PRIMARY` | 3 是并发数，不是库数上限 |
| Profile 语义选库 | `IMPLEMENTED_DISABLED` | `.env=false`，all_authorized 不调用 |
| 文档 RAG + RRF + Evidence + Analysis + Delivery + Citation | `CURRENT_PRIMARY` | 当前唯一完整五层数据闭环 |
| 精确 DB lookup | `CURRENT_PRIMARY` | 当前配置选用只读 Oracle slots |
| 描述性 business analytics | `CURRENT_PRIMARY` | 读取本地 SQLite validation snapshot |
| hybrid | `LEGACY_COMPATIBILITY` | RoutePlan 后的现有组合执行 |
| Report REST API / PDF flag | `CURRENT_PRIMARY` | 已接线；PDF renderer 健康未实测 |
| 聊天自动报告叙事 | `IMPLEMENTED_DISABLED` | governed narratives 关闭 |
| Business chat `report_generation` | `NOT_IMPLEMENTED` | capability not ready |
| Entity Registry API/UI/版本存储 | `CONTROL_PLANE_ONLY` | 无活动发布、批准字段或 connector binding |
| 销售/物流真实 Entity 映射 | `NOT_IMPLEMENTED` | 当前数据库中不存在 |
| 通用 business/db/hybrid 五层 runtime | `CONTROL_PLANE_ONLY` | 五层服务基础已构造，未成为这些分支主链 |
| Release 候选写入与 activate | `CURRENT_PRIMARY` | 当前管理写路径 |
| legacy 即时摄入 | `LEGACY_COMPATIBILITY` | release pipeline flag-off 回滚路径 |
| Answer View SSE | `IMPLEMENTED_DISABLED` | 当前仍发兼容 SSE |

---

## 4. 当前 Feature Flag 真值表

根 `.env` 是运行源。`.env.example` 与 `application.example.yaml` 的全部 V2 开关均为安全默认 `false`。除明确差异外，`application.local.yaml` 与根 `.env` 同为 `true`；YAML 只是镜像。

| 能力组 | `.env` | local YAML | example | 当前解释 |
|---|---:|---:|---:|---|
| `CHAT_API`, `CHAT_ATTACHMENTS_V1`, `UI` | true | true | false | `CURRENT_PRIMARY` |
| `QUERY_ENVELOPE_V1`, `QUERY_UNDERSTANDING_BRAIN_V1`, `GOAL_ROUTING_V1`, `AUTHORIZED_SCOPE_GRANT`, `PENDING_ROUTE_STATE`, `ROUTE_PLAN_V1`, `UNIFIED_CHAT_INGRESS_V1` | true | true | false | 顶层路由 `CURRENT_PRIMARY` |
| `CONTEXT`, `SHARED_CONTEXT_TOOL`, `CONVERSATION_MEMORY_ACTIONS`, `SERVER_SESSION_MEMORY`, `CONTEXT_BUDGET_ASSEMBLY` | true | true | false | 当前开启；server memory mode=`shadow` |
| `DYNAMIC_KB_SCOPE_CATALOG`, `AUTHORIZED_RESOURCE_ROUTING`, `KNOWLEDGE_BASE_RELEASE_PIPELINE`, `KNOWLEDGE_BASE_SNAPSHOT_PINNING`, `DOCUMENT_RAG_PRIMARY_V1` | true | true | false | 知识主链 `CURRENT_PRIMARY` |
| `KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1` | **false** | **true** | false | `IMPLEMENTED_DISABLED`；镜像冲突 |
| `TABLE_FACTS`, `IDENTIFIER_HYBRID_RETRIEVAL`, `MARKDOWN_STRUCTURAL_INGESTION`, `ENHANCED_XLSX_NORMALIZATION`, `PDF_LAYOUT_NOISE_FILTER`, `GLM_OCR_INGESTION` | true | true | false | 当前摄入/检索开启 |
| `DB`, `TABLE_PRESENTATION_V1`, `DRIVER_WAYBILL_LOOKUP_V1`, `COMPACT_DATE_RANGE_V1`, `RELATIVE_TIME_V1` | true | true | false | 当前 DB/业务开关开启 |
| `OBSERVABILITY`, `TRACE_LINEAGE`, `RESTRICTED_REPLAY` | true | true | false | 当前观测/回放开启 |
| `ANALYSIS_DIRECTIVE_V1`, `DELIVERY_VIEW_MODEL_V1` | true | true | false | 文档 Primary 在用 |
| `DELIVERY_VIEW_SSE_V1` | false | false | false | `IMPLEMENTED_DISABLED` |
| `GOVERNED_REPORT_NARRATIVES_V1` | **false** | **true** | false | `IMPLEMENTED_DISABLED`；镜像冲突 |
| `REPORT_PDF` | true | true | false | API 已启用，健康依赖 renderer |
| `ENTITY_REGISTRY_V1` | true | true | false | `CONTROL_PLANE_ONLY` |
| `AGENT_RUN_PLANNER`, `EXECUTOR`, `EVIDENCE_BUNDLE`, `EVIDENCE_JUDGE`, `VERIFIED_SNAPSHOT`, `AGENT_RUN_DELIVERY` | true | true | false | 文档 Primary 使用专用闭环；通用链为 `CONTROL_PLANE_ONLY` |
| `KB_RUNTIME_CONSOLE` | true | true | false | 管理运行态读模型开启 |

修改根 `.env` 后必须重启 API；只改 YAML 不改变运行行为。

---

## 5. 当前真实数据与资源状态

### 5.1 Knowledge Base、Grant 与 Active Release

只读审计对象：`data/app.db`。

| KB ID | 名称 | 状态 | 分类 | 迁移状态 | Active Release | Eligible |
|---|---|---|---|---|---|---|
| `PP` | 数据相关 | active | PENDING | legacy | 无 | 否 |
| `kb1` | Gate KB | active | PENDING | legacy | 无 | 否 |
| `pdf` | 测试 | active | CONFIRMED | legacy | 无 | 已授权但否 |
| `policy-v2` | 企业制度知识库 V2 | active | PENDING | release_v1 | `release-0313b7afdf934836a6570a9e9f9b5e98` ready | 无 Grant 且未确认，否 |
| `procurement-v2` | 采购款知识库 V2 | active | PENDING | legacy | 无 | 否 |
| `xlsx` | 采购款 | active | PENDING | legacy | 无 | 否 |
| `xls和xlsx` | PP发货 | active | PENDING | legacy | 无 | 否 |
| `知识库` | 知识库 | active | PENDING | legacy | 无 | 否 |
| `smoke` | — | deleted | EXCLUDED | legacy | 无 | 否 |
| `word` | — | deleted | EXCLUDED | legacy | 无 | 否 |

当前唯一 ACTIVE QUERY Grant 是 `Organization organization-default -> pdf`。当前唯一 ready Active KB Release 属于 `policy-v2`。二者无交集，RetrievalTargets 为空。名称、表名和文件名只作记录标识，本文不据此推断业务语义。

### 5.2 部门与成员

- active departments：`administration`（行政部）、`finance`（财务部）、`hr`（人事部）、`logistics`（物流部）、`sales`（销售部）。
- 当前成员记录包括 1 个 primary `sales` membership 和 1 个非 primary `logistics` membership。
- 普通聊天只使用当前 actor 的 active primary Department 与 canonical Organization Grants；没有 role/admin 绕过。

### 5.3 Entity Registry

| 项目 | 当前值 |
|---|---:|
| Draft / Release / Active entity | 0 / 0 / 0 |
| Runtime pointer | 无 |
| 已批准逻辑字段目录 | deny-all |
| 销售/物流 connector 字段绑定 | 0 |

“Entity Registry 开关已开”只说明控制面已装配，不表示系统已知道 PP、产品、订单或物流字段如何映射到数据库。

### 5.4 业务数据源与报表

| 数据源 | 当前状态 | 真实边界 |
|---|---|---|
| `data/app.db` | 当前主状态库 | SQLite，Alembic `20260819_0028` |
| `apps/api/data/lf_ceshi_analytics.db` | 描述性分析/报表验证快照 | 13,736 行，2018-01-02..2020-08-17，只读、非实时 |
| sales / express Oracle slots | 配置 enabled | 精确 DbService 查询；本次未验证远端可达性 |
| MySQL | 无 enabled slot | executor 已实现但未被本地选择 |
| InMemory | test-only | 不代表本地或生产数据 |

ReportSnapshot 为 24 个 ready，ReportJob 为 0。应用 Release `rel-20260721-073257` 的 Git commit 早于当前 HEAD；Container 只在进程启动时读取一次。

---

## 6. 当前未闭合项和下一阶段入口

以下是缺口，不是本轮新增实施计划：

1. 知识主链没有 Eligible target；需由 owner 决定给已发布且 CONFIRMED 的 KB 配 Grant，或为已授权 KB 完成 release-v1/Active Release，不能恢复前端选库绕过。
2. Entity Registry 没有活动发布、批准字段或 connector 绑定；销售/物流语义必须由 owner 审核，不能从表名猜测。
3. 描述性分析仍用 validation snapshot；生产实时口径、字段、状态和 row policy 尚未确认。
4. Oracle slots 已配置，但本次未连接远端；可达性、只读权限和 schema 需运行环境确认。
5. business/db/hybrid 未切入通用 Execution-Evidence-Analysis 闭环；只有文档 RAG 是完整闭环。
6. Profile 语义选库、Governed Report Narratives、Answer View SSE 当前关闭。
7. Business chat 的 `report_generation` 未实现；当前权威入口是 Report REST API 与冻结分析端点。
8. PDF flag 已开，但 renderer 健康未在本次只读审计中验证。
9. active 应用 Release manifest 的 Git commit 与当前 HEAD 不一致；是否生成新 manifest需发布责任人确认，本轮不发布。
10. local YAML 与 `.env` 在 semantic routing、governed narratives 上不一致；真实值均以 `.env=false` 为准。

---

## 7. 快速导航

| 想确认什么 | 当前权威位置 |
|---|---|
| 普通聊天 API / 编排 | `apps/api/app/api/chat.py` / `application/chat_service.py` |
| 总装配与数据源 | `apps/api/app/application/container.py` |
| QueryEnvelope / RuntimeSnapshot | `query_envelope_service.py` / `runtime_snapshot_provider.py` |
| GoalRouting / ScopeGrant / RoutePlan | `goal_routing_service.py` / `authorized_scope_service.py` / `route_plan_service.py` |
| Grant 读取 | `infrastructure/persistence/sqlite_knowledge_scope_authorization_reader.py` |
| Eligible / targets / snapshot | `eligible_knowledge_base_resolver.py` / `authorized_knowledge_base_snapshot_service.py` |
| 授权资源路由 / 并行检索 | `authorized_resource_routing_service.py` / `answer_service.py` |
| Document RAG Primary | `document_rag_primary_runtime.py` |
| DB / Business / Report | `db_service.py` / `business_service.py` / `api/reports.py` |
| Release 管理 | `api/knowledge_base_releases.py` / `knowledge_base_operations_service.py` |
| 普通聊天前端 | `apps/web/src/api/business.ts`、`api/chat.ts`、`components/dialogue/DialogueWorkspaceSettings.vue` |
| 核心合同 | [`QueryEnvelope`](../api/query_envelope_v1.md)、[`RoutePlan`](../api/route_plan_v1.md)、[`KB Snapshot`](../api/knowledge_base_release_snapshot_v1.md) |

---

## 附录 A：Legacy / Superseded 路径

| 历史路径 | 状态 | 当前保留原因 |
|---|---|---|
| 前端 `/api/workspace/route` 预检 | `SUPERSEDED` | 浏览器不应在后端理解前拦截 |
| 普通用户手工选 KB、scoped/all-authorized | `SUPERSEDED` | 服务端 Grant、Eligible 和 targets 已接管 |
| KB 参数作为授权 | `SUPERSEDED` | 旧字段只可表达 requested scope |
| `decide_route` 作为总路由 | `SUPERSEDED` | RoutePlan 成功后不能覆盖计划 |
| `owner_actor_id=NULL` 作为公共库 | `SUPERSEDED` | 公共/组织范围只来自 Organization QUERY Grant |
| legacy 即时摄入与原地启停 | `LEGACY_COMPATIBILITY` | release pipeline flag-off 回滚 |
| 单 KB legacy retrieval binding | `LEGACY_COMPATIBILITY` | Snapshot/授权资源路由 flag-off 回滚 |
| `_run_hybrid_answer` | `LEGACY_COMPATIBILITY` | 当前 hybrid 执行桥 |
| `BusinessCapabilityRouter` 作为顶层意图路由 | `SUPERSEDED` | 只在 business Goal 内分派 |
| 静态 AgentRun YAML 给普通聊天 KB 范围 | `LEGACY_COMPATIBILITY` | 动态 Grant catalog 关闭时的兼容目录 |

---

## 附录 B：Implemented but Disabled 能力

### B.1 Profile 语义选库

状态：`IMPLEMENTED_DISABLED`。`FF_V2_KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1=false`。当前 `all_authorized` 直接使用全部 1–10 个 exact targets。语义分支曾要求同一语义 ProfileIndex；当前 Snapshot 则允许每个 KB 固定不同 ProfileIndexVersion。

### B.2 Governed Report Narratives

状态：`IMPLEMENTED_DISABLED`。`FF_V2_GOVERNED_REPORT_NARRATIVES_V1=false`。聊天 Report Artifact 自动落库和受治理叙事不运行；独立 Report REST API 不受影响。

### B.3 Answer View SSE

状态：`LOCAL_VERIFICATION_ENABLED`。本地正式验收环境使用
`FF_V2_DELIVERY_VIEW_SSE_V1=true`，安全示例仍保持 `false`。文档 RAG 继续投影
`AnswerViewModelV1`；批准的 LF 销售物流分析投影 `AnswerViewModelV2`，两者复用同一个
`answer_view` SSE 事件。

### B.4 当前未选择的 DB executor

MySQL 与 InMemory 均为 `IMPLEMENTED_DISABLED`：前者当前无 enabled slot，后者只由测试环境选择。

---

## 附录 C：历史 Batch 与专项文档索引

以下文档解释设计与历史，不自动代表当前开关或接线：

- [`2026-07-26-five-layer-runtime-delivery-boundary-v1.md`](../decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md)（`CURRENT_PRIMARY` 架构权威）
- [`2026-07-20-four-layer-ragflow-capability-alignment.md`](../decisions/2026-07-20-four-layer-ragflow-capability-alignment.md)（运行时层级与 Delivery 归属已 `SUPERSEDED`）
- [`2026-07-20-query-envelope-runtime-v1.md`](../decisions/2026-07-20-query-envelope-runtime-v1.md)
- [`query_envelope_v1.md`](../api/query_envelope_v1.md)
- [`route_plan_v1.md`](../api/route_plan_v1.md)
- [`knowledge_base_release_snapshot_v1.md`](../api/knowledge_base_release_snapshot_v1.md)
- [`knowledge_base_release_snapshot_audit.md`](knowledge_base_release_snapshot_audit.md)
- [`ingestion_textfirst_audit.md`](ingestion_textfirst_audit.md)
- [`2026-08-13-versioned-entity-registry-v1.md`](../decisions/2026-08-13-versioned-entity-registry-v1.md)
- [`2026-08-14-versioned-entity-registry-v1-handoff.md`](../migration/2026-08-14-versioned-entity-registry-v1-handoff.md)
- [`2026-08-18-authorized-semantic-kb-routing-v1.md`](../decisions/2026-08-18-authorized-semantic-kb-routing-v1.md)
- [`2026-08-20-governed-capability-mainline-v1.md`](../decisions/2026-08-20-governed-capability-mainline-v1.md)
- [`2026-08-20-document-primary-only-runtime.md`](../decisions/2026-08-20-document-primary-only-runtime.md)（已被取代，保留为决策历史）
- [`execution_evidence_compatibility_ledger.md`](../migration/execution_evidence_compatibility_ledger.md)
- [`report_delivery_snapshot_v1.md`](../api/report_delivery_snapshot_v1.md)
- [`v1_v2_capability_ledger.md`](../migration/v1_v2_capability_ledger.md)
- [`knowledge_base_backup_recovery_v1.md`](../runbooks/knowledge_base_backup_recovery_v1.md)

维护规则：主文档只更新当前真值；未来变更必须重新核对根 `.env`、Container、调用方、数据库与回归测试，不能只改标签。

---

## 附录 D：LF 销售物流普通聊天 V1

状态：`LOCAL_VERIFICATION_ENABLED`（2026-08-24）。本批没有增加 Runtime、Orchestrator、
State、Artifact Store、Outbox 或数据库迁移。

普通 `/api/chat` 与 `/dialogue` 对批准问题使用唯一主链：

`QueryEnvelope → GoalRouting → RoutePlan → ScopeGrant → CurrentFiveLayerRuntime`
`→ AgentRunStateV4 → OracleReadOnlyExecutor → Evidence → VerifiedAnalysisSnapshotV3`
`→ AnswerViewModelV2`

运行在生成 AnswerView 后、`persist_delivery` 之前明确停止；聊天消息仅复用现有
`structured_result_json` 保存 V2，不增加持久化合同。SSE 顺序保持现有合同：
`start → context → route → answer_view → citations → done`。非 LF 文档问答仍使用
原有 V1 投影和 RAG 路径。

正式运行选择只接受以下精确来源闭包，任一版本、hash、DQ Gate 或 schema
fingerprint 不匹配均 fail closed，且不得回退旧数据源：

- 销售：`sales_lf_2024_2025`，`profile:sales-lf-2024-2025@1`，
  `sales-lf-2024-2025-sales-order@1`，
  `data-quality-gate:sales-lf-2024-2025@1`。
- 物流：`logistics_lf_2024_2025`，`profile:logistics-lf-2024-2025@1`，
  `logistics-lf-2024-2025-logistics-shipment@1`，
  `data-quality-gate:logistics-lf-2024-2025@1`。

固定 Query Catalog 仅开放销售订单数、销售总额、实际应付金额、物流运单数和实际
出库吨数五项月度查询；年度结果由 Analysis 对 12 个月 evidence 做 `period_sum`。
允许年度、单个完整月和按月趋势。比较、TopN、数量履约、物流成本、因果分析与报表
仍未开放。

运行开关为 `FF_V2_SALES_LOGISTICS_ANALYTICS_V1` 与
`FF_V2_DELIVERY_VIEW_SSE_V1`；根 `.env` 和 local YAML 用于本地正式验收，示例配置
保持默认关闭。关闭任一开关即回滚到原有非 LF 行为，但数据控制面与禁止旧源回退的
约束不变；修改 `.env` 后需要重启 API。
