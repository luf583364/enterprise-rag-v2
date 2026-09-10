# 系统运行机制操作手册（当前仓库真值）

> 2026-09-10 固定模板 V2 与重复分析复用：已用明确的 conclusion/overview/finding/recommendation 内容 profile 固定四章节，支持嵌套条目、独立备注、原位材料表和按受众分组的逐条建议。HR 建议不再整组核验；只绑定本条建议的实际 finding 前提。相同已核验结果重复交付保持 view/hash/正文一致。新增 `FF_V2_ATTACHMENT_ANALYSIS_REUSE_V1`（本地 true、example false），依赖全文分析、`FF_V2_ATTACHMENT_DOCUMENT_TEMPLATE_V1` 和 primary 会话模式；复用既有持久化会话结果，每次重查权限/附件版本，显式“重新分析”绕过复用，同 correlation 的传输重试仍复用。开关变更重启 API 后生效，关闭复用开关恢复每次分析。真实 GLM 复验两次请求超时，尚未通过真实端到端验收；生产预算保留原 60 秒。以下旧模板段落为前一版本记录，HR 整组删除问题以本次逐条实现为准。见 [V2 决策](../decisions/2026-09-10-attachment-fixed-template-and-reuse-v2.md)、[接口约定](../api/attachment_document_template_v2.md)、[验证报告](../reports/2026-09-10-attachment-fixed-template-and-reuse-v2.md)。

> 2026-09-10 附件模板更新：结论、概览、主题列表/证明材料表格、对象分组建议依次交付，限制/状态/日期与断流提示后置。Analysis 内部表格整体核验后复用现有 VerifiedDataView 与 AnswerView，不增加检索或引用映射。`FF_V2_ATTACHMENT_DOCUMENT_TEMPLATE_V1` 本地 `.env`/local YAML=true，类型与 example 默认 false；依赖现有附件全文、GLM、Delivery。重启 API、刷新前端后生效，关闭并重启恢复此前提案结构；父级全文关闭不构造该链。86 后端/38 前端定向检查通过，无全量回归。真实模型仍有 HR 整组建议被拒绝，未宣告稳定 1:1 复刻；既有候选组核验不会因排版需求绕过。详情见 [模板 ADR](../decisions/2026-09-10-attachment-document-template-v1.md) 与 [执行报告](../reports/2026-09-10-attachment-document-template.md)。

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

## 2026-09-08 知识问答 Skill 的已选范围接线

本地 `FF_V2_SKILL_KNOWLEDGE_SELECTED_SCOPE_V1=true`，重启 API 后生效。
`knowledge.answer-policy@1.1.0` 接收授权选库服务已经选好的 1–3 个库；
原 ScopeGrant 保持为授权上限，每个执行节点只访问对应的已选库。
“授权多个库但只需查询其中一个库”不再因为授权集合大于选中集合而失败。

链路为：授权选库 → V2 Skill 编译请求（固定选中集合与快照）→ 既有 PlanExecutor
逐库并行调用 → Evidence RRF/准入/充分性 → Analysis → Delivery → 交付前访问复查。
每库一次调用，总执行预算 10 秒。任一所选库的读取失败或权限/版本校验失败会明确终止，
不会伪装成问题不明确；本批不交付部分后端成功结果。

开关默认 false；关闭并重启恢复旧 Fixed E0 单库适配。无需数据库迁移或知识库重建。
详情与契约见 [已选范围 ADR](../decisions/2026-09-08-knowledge-skill-selected-scope-v1.md)。

## 2026-08-31 P0 API 边界鉴权（CURRENT）


`/api/chat`、`/api/workspace/route`、业务分析和全局观测/Bad Case 接口现按
“交互式登录会话 -> `AuthorizationContext` -> Capability -> 业务服务”的顺序执行。
部署 API Key 不再自动获得这些入口的管理员身份。全局观测只向 `system.audit.read` 开放，
不提供普通用户按 `request_id` 猜测读取的路径。2026-09-10 起，统一聊天出口通过
`QueryLogStream` 记录服务端身份、会话和最终诊断，新主链成功路径也会写入全局日志。
请求诊断可筛选各提问账号，并按可信 actor/session/request 绑定读取已保存的完整问答；
无可靠归属的旧日志仍标记未知。历史补录不计入耗时或成功率统计。
接口、补录和回滚说明见 [管理员问答诊断记录](../api/observability_conversations.md)。
路由矩阵、401/403 语义、0035 数据迁移和回滚边界见
[`API 边界鉴权加固 v1`](api_boundary_authorization_hardening_v1.md)。

---

## Batch 2.5 authorization convergence (CURRENT)

Functional permissions are resolved from the server-side formal
`AuthorizationContext`. Legacy `users.role`, ActorContext `role`, and
ScopeRegistry `role` are compatibility metadata only and cannot enlarge an
authorization outcome. The existing Department-to-KB QUERY Grant path remains
Resource Authorization V1; platform-management capability does not create
business KB query scope. See `legacy_role_security_convergence_v1.md` for the
audited disposition and the sole fail-closed legacy data-policy adapter.

## Batch 4 Resource Authorization V2 (SHADOW / PRE-CUTOVER)

`FF_V2_RESOURCE_AUTHORIZATION_V2=true` enables only the administrative Resource
Authorization V2 API, server-side preview, and V1/V2 comparator.  It does not
replace the normal-chat `AuthorizedScopeGrant`, eligible-KB, snapshot, release,
routing, or owner/shared compatibility paths.  The frozen V1 reader remains
the active runtime authority: exactly one active primary membership plus active
Department/Organization `QUERY` grants.

V2 independently reads the existing `knowledge_base_access_grants` table and
returns source-aware candidates for an active user. The configured canonical
Organization Grant applies to every ACTIVE, enabled user. An effective `PRIMARY` or
`SECONDARY` membership (active Department, membership window, and
`access_enabled=true`) may contribute an active, in-window Department
`KNOWLEDGE_BASE/QUERY` grant; an active, in-window direct `USER` grant is an
additional source.  V2 aggregates all sources per KB, but is diagnostic-only
until an approved later cutover.  Direct user grants require both a reason and
an expiry.  The `resource_grant_audit` history and `authorization_revision`
are written together for changes that affect effective access; natural expiry
and reason-only corrections do not increment the revision.  See
[`Resource Authorization V2`](resource_authorization_v2.md) and
[`Resource Authorization API V2`](../api/resource_authorization_v2.md).

`FF_V2_KNOWLEDGE_BASE_READ_VIEW=true` additionally enables a bounded
current-user UI projection at `GET /api/knowledge-bases/accessible`. For an
ordinary user it intersects formal read/query capabilities, the selected
runtime authorization truth, and a valid ready Active Release so the user sees
only queryable published knowledge spaces. With
`FF_V2_PLATFORM_MANAGER_ALL_PUBLISHED_KB_READ=true`, an active actor that also
has `system.platform.manage` sees every valid published Release in this
**read-only catalog only**; the response marks it with
`catalog_visibility=platform_manager`. This does not modify chat retrieval,
ScopeGrant, row/field policy, or ordinary resource authorization. Empty grants
return an honest empty catalog; authorization or lineage integrity failures
fail closed. The response excludes owner/shared compatibility fields,
candidates, tasks, paths, and management controls. See
[`Readable Knowledge Base Catalog v1`](../api/readable_knowledge_base_catalog_v1.md).

## 0. 当前运行真值

### 0.1 审计基线

| 项目 | 当前值 |
|---|---|
| 审计时间 | 2026-08-25 +08:00 |
| 统一报表状态刷新 | 2026-09-09 +08:00 |
| Git 分支 | `codex/da2-sales-logistics-contracts` |
| Git HEAD | `8a1d29b285484076fff653eb802b0ce6aebf94d5` |
| 工作区 | 审计开始前已存在未提交修改；Sales & Logistics Analytics V1 变更尚未提交 |
| Alembic 代码 head / `data/app.db` revision | `20260909_0042` / `20260909_0042`；备份、演练和完整性证据见[本地迁移记录](../reports/2026-09-09-governed-reporting-local-migration.md) |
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

短期记忆只在 Query Routing 组装一次。`primary` 模式通过 `begin_turn` 同时
取得受 actor/session/revision 约束的请求前历史快照，并以它替换不可信的客户端
`history`；`shadow` 模式只读取一次服务端快照用于安全比对，继续使用客户端历史且
不写入；`disabled` 模式保持兼容请求不变。随后生成的 `ContextPacket` 固定为
`context-packet.v1`，并携带选择模式与原因。Execution、Evidence、Analysis、
Delivery 以及 RAG 兼容适配只消费同一个 packet 或其纯投影，不再读取会话存储。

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

当前本地正式验收环境 `FF_V2_DELIVERY_VIEW_SSE_V1=true`，普通聊天发布受控
`answer_view` SSE；安全示例配置仍为 `false`。

### 0.3 当前主要开关

- QueryEnvelope、Query Understanding Brain、GoalRouting、ScopeGrant、RoutePlan、统一聊天入口：均为 `true`，状态 `CURRENT_PRIMARY`。
- 动态 Grant 目录、授权资源路由、KB Release pipeline、请求级 Snapshot、Document RAG Primary：均为 `true`，状态 `CURRENT_PRIMARY`。
- Profile 语义选库：根 `.env=true`，状态 `CURRENT_PRIMARY`；在授权且可运行的候选快照内选择最多 3 个 KB。
- Delivery View Model 与 Delivery View SSE：本地均为 `true`，状态 `CURRENT_PRIMARY`；示例配置默认关闭。
- Governed Report Narratives：`true`，状态 `CURRENT_PRIMARY`（仅消费已核验 AnswerView/ReportSnapshot）。
- Entity Registry：`true`，但无活动发布和字段映射，状态 `CONTROL_PLANE_ONLY`。

### 0.4 当前真实数据摘要

- Knowledge Base：10 条，其中 8 条 active、2 条 deleted。
- ACTIVE QUERY Grant：1 条，`Organization organization-default -> KB pdf`；没有 Department QUERY Grant。
- Active KB Release：1 条，属于 `policy-v2`；但该 KB 为 `PENDING` 且没有 QUERY Grant。
- 被授权的 `pdf` 为 `CONFIRMED`，但仍是 `legacy` 且没有 Active Release。
- 当前 Grant、分类、Release 与 artifact 条件的交集为 **0 个 Eligible Knowledge Base**。
- Entity Registry：0 draft、0 release、无 runtime pointer、0 active entity；LF 分析不依赖该通用实体目录，而使用 Owner 批准的精确 Profile/Binding/Gate 闭包。
- 销售物流分析正式源为只读 Oracle：销售 `DISSUSER.LF_CESHI`（2024-01-02..2025-12-31），物流 `EXPUSER.LF_CESHI`（2024-01-01..2025-12-31）。SQLite 快照只保留 validation-only，不能进入 LF runtime selection。
- 报表：26 个 snapshot，其中 2 个为 `report-snapshot.v3`；0 个当前 job。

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

一键发布的 readiness 会返回精确候选 `ContentVersion ID + manifest hash`。管理员核查的画像和最终 publish 请求都必须绑定这一组合；文件在核查期间发生变化时，旧画像自动失效，服务端在产物创建前再次 fail closed。

向量存储从 Alembic `20260828_0034` 起使用 `(collection, kb_id, record_id)` 作为物理身份。共享 collection 只是基础设施复用，不代表状态互通；所有 KB-local 读、改、删都显式携带 `kb_id`，metadata 归属缺失或冲突不能由请求上下文补齐。历史派生数据仅可通过 `scripts/maintenance/knowledge_base_vector_hygiene.py` 按显式 KB dry-run 巡检；执行还需逐库二次确认，任何被 index、ContentVersion、Document 或当前 ingestion job 引用的记录都受保护。

文件“检索”开关在 Release 模式下创建 `set_document_enabled` ChangeJob，只改变候选 ContentVersion manifest；只有后续 Release 构建、验证并激活后才影响新请求。

Release 模式关闭后的即时 raw/vector/TableFact 摄入状态为 `LEGACY_COMPATIBILITY`。Markdown 结构化、XLSX 增强、PDF 噪声过滤和 GLM OCR 当前开启。TableFact 表格映射不等于 Entity Registry 的业务数据库字段映射。

### 1.2 文档知识问答

状态：`CURRENT_PRIMARY`。

1. 前端普通聊天不提交 `kb_id`、`resource_ids`、`resource_scope_mode` 或 `collection_name`。
2. `/api/chat` 从认证 principal、owned session 和活动应用 Release 构建可信 `QueryEnvelope`；旧客户端资源字段也只是 requested scope，不是授权。
3. Query Routing 只读取一次共享上下文。Query Understanding Brain 只输出不可执行候选，确定性订单号、时间、实体和授权事实优先。
4. `GoalRoutingService` 产生 Goal，`AuthorizedScopeService` 签发 `ScopeGrant`，`RoutePlanService` 产生并校验 `RoutePlan`。
5. knowledge Goal 先固定全部 Eligible 候选快照，再按精确 ProfileIndex/ProfileVersion 绑定做 Profile Top-3 语义选择。
6. `AnswerService` 对每个固定 target 最多检索一次；跨库 RRF 比较 rank，不比较不同索引的 raw cosine score。
7. 只有通过 KB、Release、Document/Revision 和 artifact lineage 校验的结果进入一个 `EvidencePack`。
8. `DocumentRagPrimaryRuntime` 把同一次结果收口为 Execution、Evidence、Verified Analysis 和 Answer View，不进行第二次隐藏检索。
9. Citation 从同一 Evidence/Citation Catalog 投影，前端不重建引用。

普通常识或闲聊走 `general_conversation -> direct_answer_no_tools`，只调用回答 Generator，不进入知识检索、数据库或业务工具。这里的“no tools”只描述当前请求的执行策略，不代表系统缺少知识库、受治理业务数据或当前会话附件能力；助手不得把本轮未调用表述为全局无法调用。状态：`CURRENT_PRIMARY`。

当专用语义理解 Provider 超时、连接失败、返回空响应/非法 JSON，或候选低于受理置信度且没有安全的确定性 Goal 兜底时，Query Routing 返回可重试的 `SEMANTIC_UNDERSTANDING_UNAVAILABLE` 拒绝。Delivery 对用户显示“语义理解服务暂时不可用，请稍后重试”，不创建 Pending 澄清状态，也不得把系统故障描述为用户任务不明确。该请求在路由阶段终止，不进入授权、检索或执行。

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
| `RetrievalTargets` | 稳定排序、去重的精确候选集合；最多 10 个 | 语义选库启用后不代表全部执行 |
| `AuthorizedKnowledgeBaseSnapshot` | 只固定精确 targets 的 Release、内容、文档索引、TableFact 索引、Profile 和 ProfileIndex | 不捕获整个 ScopeGrant |

硬边界：

- 普通主链最多固定 10 个候选 targets；第 11 个明确拒绝，不静默截断。
- 语义选库从候选快照中选择最多 3 个 KB；检索最大并发数仍为 3。
- 完成先后不改变 Evidence 顺序，结果按受治理 route order 合并。
- 不同 KB 可以固定不同 `ProfileIndexVersion`；联合搜索要求这些 artifact 使用同一 embedding fingerprint，并逐 KB 校验精确 ProfileVersion。
- 语义开关关闭并重启后，主链恢复执行全部 1–10 个 Eligible KB。
- 普通用户页面没有知识库选择器，也没有 scoped/all-authorized 手工范围选择。
- Snapshot 前、检索前、Evidence ingress 和 Delivery/Citation 前重验授权与 lineage；撤权、会话撤销、emergency 或错绑均 fail closed。

### 1.4 会话附件持久化与用户入口

状态：`CURRENT_PRIMARY`（受 `FF_V2_CHAT_ATTACHMENTS_V1` 保护）。

附件原文件、提取文本、分析清单和安全元数据保存在私有
`data/chat_attachments/<attachment_ref>/` 目录，因此 API 服务重启不会清空附件。
智能对话页的“会话附件”抽屉只调用 actor/session 双重校验后的列表、原文件读取和删除接口，
不读取提取文本，也不把附件解释为知识库文档。切换会话会重新读取该会话列表；上传和删除后
数量即时刷新。删除 owned session 后同步删除该 actor/session 的附件目录；跨账号、跨会话和
不存在的引用统一不可见。

当前生命周期文案为“随会话保留”。自动 TTL 仍未配置，因为保留天数属于 Owner 决策；未来
引入 TTL 时必须保持相同授权边界、审计和回滚语义。

附件上传传输另有 `FF_V2_CHAT_ATTACHMENT_ASYNC_JOBS` 控制的异步作业路径。启用时，前端先
读取当前会话的 capability，再以 `client_correlation_id` 创建作业，并轮询 actor/session 双重
校验后的安全状态；上传字节进度最多显示 99%，之后只显示校验、解析和保存阶段。作业状态与
状态转换事件保存在 SQLite，原始文件字节仍只交给既有 `ChatAttachmentService`，不进入作业表。
作业 deadline 为 120 秒、状态保留 24 小时；只有 `ready` 返回 `attachment_ref`，失败只返回
安全错误码。关闭开关并重启后 capability 返回 `sync_v1`，前端继续使用原有 HTTP 201 同步
上传接口，已完成附件不受影响。完整合同见
[`chat_attachment_job_v1.md`](../api/chat_attachment_job_v1.md)。

长文本附件的五层基础链已经具备独立的范围授权、全清单 Execution、Evidence 闭包、
exact-excerpt Analysis、`temporary_attachment` Citation 和确定性 Delivery seam。附件 Citation
只进入受治理的 `AnswerViewModelV1.citations`，使用既有 `file_id` 承载附件引用；旧
`CitationsEvent` 形状与知识库引用语义不变，附件预览也不写入长期 Citation catalog。

当前状态仍是“内部语义 Analysis/Delivery 已实现、生产聊天未切换”。语义候选会覆盖全部
受治理片段，并由独立 verifier 按 Claim 引用的 Evidence 逐项验证；未通过的候选不会进入
Delivery。因此即使本地 `FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1=true`，GoalRouting/chat
入口仍未绑定这条新链。在线请求继续走原 20,000 字/文件、48,000 字/请求的稳定兼容路径。
下一阶段只做单主链 facade/chat/SSE 切换、非流式行为定案和 flag-off 回滚验收。

### 1.5 DB 与业务分析

#### 精确 DB 查询

状态：`CURRENT_PRIMARY`。

`RoutePlan -> db -> DbService -> QueryCatalog -> RoutingSqlExecutor` 是当前精确订单/运单查询路径。无确定性槽位时拒绝全表扫描；SQL 参数绑定，并由 role/source/row/field policy 约束结果。

`application.local.yaml` 配置了两个只读 Oracle slot（销售、物流），均要求非 root。MySQL executor 已实现但当前没有启用 MySQL slot；`InMemorySqlExecutor` 只在测试环境使用。

| 路径 | 状态 | 当前含义 |
|---|---|---|
| Oracle sales/express | `CURRENT_PRIMARY` | 本地配置选中的只读 executor；已完成 schema fingerprint 与真实聚合对账 |
| MySQL | `IMPLEMENTED_DISABLED` | 实现存在，但当前无 enabled source slot |
| InMemory | `IMPLEMENTED_DISABLED` | 只在 `app_env=test` 使用，不是业务数据源 |

#### 描述性经营分析

状态：`CURRENT_PRIMARY`。

LF 销售物流分析的当前主链由 `RoutePlan` 进入既有多节点 Execution 能力，并通过精确
DataProfile / SourceBinding / DQ Gate 闭包访问只读 Oracle。SQLite validation snapshot
仅保留给通用旧分析路径和验证用途，禁止进入 LF runtime selection，也不能作为 2024—2025
正式验收来源。

`BusinessService` 内部能力路由器只在已经确定的 business Goal 内分派 descriptive analytics、business lookup 和报告请求，不再拥有顶层 Query Routing 权限。

#### Hybrid 与通用运行时基础

- `hybrid` 适配到 `_run_hybrid_answer`，状态 `LEGACY_COMPATIBILITY`；尚未进入 Document RAG Primary 的完整 Evidence/Analysis 闭环。
- Container 已构造通用 `PlanExecutor`、Evidence assembler、sufficiency judge、verified snapshot builder 和 delivery planner；LF 指标与固定销售月报已使用该五层闭环，其他通用 business/db/hybrid 分支仍为 `CONTROL_PLANE_ONLY`。
- 当前五层权威边界是 `Query Routing -> Execution -> Evidence -> Analysis -> Delivery`；Delivery 是独立第五层，只消费已验证 Analysis 输出和 Evidence 拥有的 Citation 身份，不是可绕过 Evidence 的数据访问层。

### 1.6 报表与 Delivery

独立 `/api/reports` 状态为 `CURRENT_PRIMARY`：生成 job、读取 snapshot、预览、HTML 预览、导出状态、下载和列表均已接线。Report Store 按 `schema_version` 分派 `ReportSnapshotV4`、`ReportSnapshotV3` 与更早 Snapshot；统一受治理新写入使用 V4，旧记录继续按原格式只读。

报告读取额外经过逐行完整性隔离：先认证与校验 `report.read` / `report.export`，再以不解析正文的元数据执行所有权过滤，最后才校验不可变 payload。合法历史 V3 由显式只读历史模型验证；真正异常的行保留在库中但不会拖垮列表，也不能进入详情、预览或导出。普通用户只收到统一安全的 409，具有 `system.audit.read` 的管理调用方可从列表响应头取得受控异常数量。完整契约、哈希规则和恢复流程见 `docs/api/report_snapshot_integrity_v1.md`。

关闭 `FF_V2_GOVERNED_STANDARD_REPORTS_V1` 时，固定销售月报仍由普通 `/api/chat` 的专用兼容协调路径触发。它复用现有五层组件，分别处理三个现有单指标
节点，再把同请求验证结果冻结为一个 `ReportSnapshotV3`；当前并不是统一的报告级五层 run。
HTML/PDF/XLSX/CSV 均消费同一 Snapshot 与 ReportRenderModel，不在导出时查询 Oracle、调用模型、
重新计算指标或重新解析时间。真实 Chromium PDF renderer 已完成验收。

当前标准报表 Delivery 使用 `report-renderer-2.4.1`，销售模板为
`sales_analysis_v1@2.6.1`，物流模板为 `logistics_operations_v1@1.0.1`。新生成的 V4
展示快照从已冻结 KPI 标签/显示值和 typed period 生成摘要与时间列，将内部
`title_key` 确定性映射为中文展示名。HTML/PDF 的结构页按每页最多两张表拆页，
全部冻结表均会进入展示，不合并或重算其数值。这些改动只影响新冻结的
presentation；原 `Claim` / `Calculation` / `Limitation` 内容、引用和哈希不变，
旧 V4 restore 仍读取它自己的 frozen presentation，不静默重算。

统一受治理销售日报、周报、月报的按需主链、精确历史 Analysis 临时转报、周期计划管理、站内通知和独立物流报表 family 已实现并通过定向门禁。新链只沿
`Query Routing -> Execution -> Evidence -> Analysis -> Delivery` 扩展：
`QueryEnvelopeV2`、`RoutePlanV2` 和 `AuthorizedScopeGrantV2` 只为显式历史
`AnalysisOutput` 增加精确 versioned ref；`ReportRequestPlanV1` 是相邻请求 artifact，不是第二个
顶层执行计划。标准销售报表复用既有三个 LF metric capabilities、`ExecutionPlan`、
`PlanExecutor` 和同一 Evidence/Analysis/Delivery 闭包，最终冻结 additive `ReportSnapshotV4`。
临时转报从持久化的精确 `AnalysisOutputEnvelope`、Verified Analysis、Citation 和 Delivery 闭包生成 V4，不重新执行查询；读取、路由、预览、导出和打开均按当前 actor 与 scope 重验。
V3 和更早的 legacy 报表合同没有原地放宽，继续只读兼容。详见
[`统一受治理报表 v1`](../decisions/2026-09-08-unified-governed-reporting-v1.md)。

当前状态标签含义如下：`IMPLEMENTED` 说明代码和合同已落盘；`FOCUSED_GREEN` 说明计划列出的
定向门禁通过；`TECHNICAL_GATE_GREEN` 说明最终冻结源码、真实产物和全量回归已闭合；
`PENDING_OWNER_ROLLOUT` 表示尚未获准对目标用户或更广流量放量。技术通过不会自动触发放量。

| Task | 当前状态 | 已闭合边界或剩余项 |
|---:|---|---|
| 1 | `IMPLEMENTED` | 五层主链、Report/Analysis 边界、标准/临时报告和调度控制面 ADR 已接受 |
| 2 | `IMPLEMENTED / FOCUSED_GREEN` | V2 请求/路由/授权 ref、`ReportRequestPlanV1`、`ReportSnapshotV4` 均为 additive 合同 |
| 3 | `IMPLEMENTED / FOCUSED_GREEN` | report kind/family/period/mode/analysis ref 仅为不可信候选；模型不能生成授权或模板 |
| 4 | `IMPLEMENTED / FOCUSED_GREEN` | Phase 1 标准销售报表开关及依赖、默认关闭镜像和 V3 回滚边界已同步 |
| 5 | `IMPLEMENTED / FOCUSED_GREEN` | Asia/Shanghai 与组织时区下 completed/current-to-date/exact 的 aware half-open 窗口已确定化 |
| 6 | `IMPLEMENTED / FOCUSED_GREEN` | 显式标准请求执行、模糊请求最小澄清、历史 Analysis 精确授权和 exact historical Analysis→V4 已闭合；ad hoc 保持 typed `no_execution`，不会重查数据 |
| 7 | `IMPLEMENTED / FOCUSED_GREEN` | 标准报表把三个既有 LF capability 编译进同一 ExecutionPlan；ad hoc 的 `no_execution` handoff 直接进入 Delivery/V4 |
| 8 | `IMPLEMENTED / FOCUSED_GREEN` | 三 KPI 的 Evidence/Analysis、窗口角色、可选趋势/同比 limitation 与核心失败拒绝已闭合 |
| 9 | `IMPLEMENTED / FOCUSED_GREEN` | V4 冻结 verified presentation；renderer 2.4.1 和销售 2.6.1/物流 1.0.1 模板显式版本化 Delivery 改动，四格式仍来自同一 snapshot/render hash，frozen Claim 不变 |
| 10 | `IMPLEMENTED / FOCUSED_GREEN` | V4 稳定 series/幂等、不可变 revision/supersession、durable canonical HTML、0042 request→snapshot 精确恢复关联、archive 与恢复读取已闭合 |
| 11 | `IMPLEMENTED / FOCUSED_GREEN` | 普通 chat 已接 V4 report-level coordinator；三个核心 KPI 均进入绑定 Snapshot ref 的 inline summary；SSE 断线后后台继续冻结，并可按 request_id 恢复；flag-off 回到固定月报 V3 |
| 12 | `IMPLEMENTED / FOCUSED_GREEN` | Report Center 的 V4 列表、版本、预览、导出、归档和逐动作实时 scope 重验已闭合 |
| 13 | `FOCUSED_GREEN / TECHNICAL_GATE_GREEN / PENDING_OWNER_ROLLOUT` | 冻结报告/query-understanding 门禁及 exact historical Analysis→V4 已通过；renderer 2.4.1 上的销售/物流真实四格式和逐页视觉复核已通过 |
| 14 | `IMPLEMENTED / FOCUSED_GREEN` | definition/schedule/run/recipient/delivery 的不可变合同已落盘 |
| 15 | `IMPLEMENTED / FOCUSED_GREEN` | 调度开关、`20260908_0039` 控制面和 `20260908_0040` 审计关联迁移已落盘；非空控制面拒绝有损 downgrade |
| 16 | `IMPLEMENTED / FOCUSED_GREEN` | 纯调度协调器、租约、ready deadline、latest-only backfill、durable failure，以及生产 current-auth/readiness 接线已验证 |
| 17 | `IMPLEMENTED / FOCUSED_GREEN` | 站内投递、纠正版、retention/purge audit 与通知 HTML 的 open-time 重验已验证 |
| 18 | `IMPLEMENTED / FOCUSED_GREEN` | definition draft/publish/retire、不可变修订、schedule lifecycle、后台 worker、计划/运行/通知 API 与 Report Center 已闭合；flag-off 保留历史只读并拒绝变更 |
| 19 | `FOCUSED_GREEN / TECHNICAL_GATE_GREEN / PENDING_OWNER_ROLLOUT` | 生产 worker 使用持久身份 current-auth、LF readiness、真实 Coordinator 和站内 Delivery；核心证据失败不投递；真实 worker 的 300 秒隔离 SQLite stop/restart smoke 已通过；尚未批准目标用户或 broad rollout |
| 20 | `IMPLEMENTED / FOCUSED_GREEN / TECHNICAL_GATE_GREEN / PENDING_OWNER_ROLLOUT` | 独立物流日/周/月复用同一请求、执行、Evidence、Analysis、V4、调度、投递和四格式链；LF 业务闭包已获批准，renderer 2.4.1 四格式已完成真实工程验证；开关保持 false，正式权限、重启、rollout/cutover 与正式 EP 扩展仍由 Owner 决定 |
| 21 | `TECHNICAL_GATE_GREEN / PENDING_OWNER_ROLLOUT` | 最终冻结源码后端全量 `4369 collected / 4361 passed / 8 skipped / 0 failed/errors`，evaluation `145 passed / 31 skipped / 0 failed/errors`；两族真实四格式及视觉复核已通过。目标用户权限、正式物流开关、重启、rollout/cutover 和最终 merge 仍由 Owner 决定 |

`Container` 现已注入生产 `CurrentScheduledReportAuthorization`、`SalesLfDataReadinessPort`、持久收件人授权、共享五层 runtime 和站内 Delivery。模块级应用 lifespan 会启动 `ReportScheduleWorker`，关闭时停止并取消 worker；定义管理负责 idempotent 销售定义 bootstrap 和 draft→published→retired 不可变生命周期。开关值仍只表示本地配置意图，不等于目标用户或 broad rollout 已获批准。

2026-09-08 的只读 Oracle 对账使用同一受治理闭包。以 `2025-12-01` 为锚点的 completed
day/week/month 全部与源查询匹配，其中日报三个核心 KPI 均为零；以 `2025-11-25` 为锚点的
非零日报也全部匹配，按“销售订单数 / 销售金额 / 实际应付”顺序为
`76 / 45508950 / 45508950`。两次记录 hash 分别为
`862323c1c37c47bf5ce835844ff2cbeb838fb5808be3cca725b32841f83f1799` 和
`2dbe9be15dc7d84561fe0d41e8aa8c51c634ec76e2f070ef801c1b34528dee9d`。闭包为：

- profile `profile:sales-lf-2024-2025`，`single-source-data-profile.v1` rev 1，hash `7c3bc6436f39abed25d7c6d8d7b2dc20d545885585006a8de8e8f4b93ca5ea40`，profile version `sales-lf-2024-2025.2026-08-24.v1`；
- binding `sales-lf-2024-2025-sales-order`，`sales-logistics-source-binding.v2` rev 1，hash `b92710d7fdd9b81833d5099bec0fe2829ea3c69ed59de564e17c83dd166358c4`，binding version `sales-lf-2024-2025-sales-order.v1`；
- DQ gate `data-quality-gate:sales-lf-2024-2025` rev 1，hash `d0dbfcbaeda05424f0662985757d49db2979b7b5a36a59b2ebd95dfcf53c6f69`；
- release `rel-20260721-073257`，manifest `sha256:8cca8bfcb59904727ad713ef606b5db7c4e53faf0073fec7ce1809052ea15e0a`。

Owner 决策 `DA-LF-2024-2025-2026-08-24` 已固定物流验收源 `logistics_lf_2024_2025` / `EXPUSER.LF_CESHI`、shipment grain、状态 6/7/8、有效且非 `1900-01-01` 的 `LEAVE_OUT_DATE`、tonne，以及 revision-1 Profile/Binding/DQ。`lf_runtime_closure.py` 使用同一组 exact refs 并禁止 discovery/fallback；正式 `EP_EXPRESSORDER` 扩展仍在旧 DA-7B 提案范围内待审，不能与 LF 混用。该 LF 闭包的只读核对以 `2025-12-01T08:00:00+08:00` 为锚点，completed 日/周/月以及各自上期的运单数、配送吨数均与独立核对 SQL 一致。当前期依次为日报 `135 / 3901.5`、周报 `1104 / 32346.9`、月报 `5437 / 157191.4`，记录 hash 为 `8112f6afd4cf2635647fe11c190bba9710ba08531214c28cd4a30c059cb564ea`。`FF_V2_GOVERNED_LOGISTICS_REPORTS_V1=false` 表示物流报表 rollout/cutover 尚未批准，不表示 LF 业务语义仍待批准。

同日的真实 LF 物流月报生成连续两次在 Evidence 前返回 `TOOL_TIMEOUT`。诊断将问题定位为复合计划把单查询的 15,000ms 误作整张 30 节点 DAG 的总预算；生产编译器代码现已修正。每条 Query Catalog 查询的 15,000ms 限制保持不变，复合报表总预算按 `min(sum(source_plan.max_elapsed_ms), 120_000)` 合成，120,000ms 与 `AgentExecutionBudget` 共用 `MAX_EXECUTION_ELAPSED_MS` 上限；计划身份同时记录 `bounded-sum-cap-v1` 策略和实际总预算。该修正不放宽单查询、只读、行数、字节或授权控制。

最终物流月报在 renderer 2.4.1 上重新执行 30 个只读 Oracle 节点，执行用时 18,403.383ms。四格式共享 V4 content hash `47b8dc4d6577eb011b6f639680d429fb912b4d0870eb80d352560bf0de933c6a`、render input hash `ec4e8acc03de4a4adc2c9e559956fd5f4627fc291e9d8fa38cbf0c9cd9fd2a06` 和 manifest hash `3a0cbb522352adfeb9dfdd29e44b133cad10bb0c627aeb1c1de6a6ab3a8f5da5`。8 张冻结表、30 行、60 单元格的 HTML/CSV/XLSX 精确闭包通过，HTML 8 个逻辑页与 PDF 8 个物理页一致，逐页视觉复核无溢页、截断、空白或乱码。完整证据见[物流真实四格式记录](../reports/governed-standard-logistics-real-2025-12-01/README.md)。

最终销售月报在 renderer 2.4.1 上重新执行 45 个只读 Oracle 节点，执行用时 15,073.813ms。四格式共享 V4 content hash `16342837fc551f95a037e143fc15f7b93df714888b8fe458a814afa937056735`、render input hash `e7cdaa5b1d1b7da890180b98ebef63a6d419a613f1be38bacbe65f16dffd7f8f` 和 manifest hash `2b85adaea21276df8b31b6115a305c89ae1b9d9997c1e09f6a541c3b3b030ee4`。12 张冻结表、45 行、90 单元格的 HTML/CSV/XLSX 精确闭包通过，HTML 10 个逻辑页与 PDF 10 个物理页一致，逐页视觉复核无溢页、截断、空白或乱码。完整证据见[销售真实四格式记录](../reports/governed-standard-sales-real-2025-12-01/README.md)。

统一报表控制审计从 `20260908_0040` 起保存可空的 `request_id`、`trace_id` 和非空 `outcome`，兼容旧行。`20260909_0041` 持久化 exact historical Analysis 闭包，`20260909_0042` 增加 actor/request→V4 snapshot 的原子精确关联；当前唯一 Alembic head 为 `20260909_0042`。请求解析/拒绝、执行提交/完成/失败、快照创建/复用/替代，以及计划、投递、打开和清理动作都写入同一控制面；计划版本、投递状态和 purge 与对应审计在同一事务提交。

预算与 Delivery 修正前的后端全量基线共 4350 项，结果为 `4342 passed, 8 skipped, 0 failed/errors, 139 warnings`，用时 `3155.58s`（`52:35`），JUnit 位于 `apps/api/.pt-f2-0909.xml`，运行时唯一 Alembic head 为 `20260909_0042`。该基线不覆盖 `bounded-sum-cap-v1`、renderer 2.4.1、新模板版本或逐表分页，不能作为当前代码的最终门禁；最后冻结代码已通过后端全量：`4361 passed / 8 skipped / 0 failed/errors / 139 warnings in 1917.89s`，JUnit `apps/api/.pt-f4-0909.xml`，共 4369 项。当前为 `TECHNICAL_GATE_GREEN / PENDING_OWNER_ROLLOUT`。跳过分类和完整记录见 [`2026-09-09 统一受治理报表最终测试记录`](../reports/2026-09-09-governed-reporting-test-run.md)。

最终冻结代码上的完整 evaluation 为 `145 passed, 31 skipped, 0 failed/errors`，用时 `89.70s`，JUnit 为根目录 `.pt-evaluation-final2fix-0909.xml`（176 tests）。前端最终全量为 `108 files / 551 tests passed`；生产 build 通过，lint 为 `0 errors, 9 warnings`；Ruff check 和 format check 通过。renderer 2.4.1 的两族真实四格式已通过，最终后端全量仍在运行。目标用户权限、正式物流开关、重启、rollout/cutover 和最终 merge 仍由 Owner 决定。

Task 19 的本地长时间证据使用真实 `ReportScheduleWorker.run()`、真实 Coordinator 和迁移到 0042 的隔离 SQLite，两个 worker 在 stop/restart 边界累计运行 `300.016s`，只保留一个生成 run；取消和核心失败均未调用 fixture delivery。授权、readiness、report runtime 与 delivery 为测试 fixture，因此该证据不是生产端到端或用户放量证明。详见[调度 worker 长时间 smoke](../reports/2026-09-09-report-schedule-worker-smoke.md)。

| 能力 | 状态 | 当前行为 |
|---|---|---|
| 文档 RAG 内部 `AnswerViewModel` | `CURRENT_PRIMARY` | 生成唯一视图，再投影兼容文本和 Citation |
| `answer_view` SSE | `CURRENT_PRIMARY`（本地验收） | 根 `.env` 为 `true`；示例配置为 `false` |
| 固定销售月报 Artifact 自动落库 | `CURRENT_PRIMARY` | 复用已开启的受治理叙事投影，不重新查询或计算 |
| Governed Report Narratives | `CURRENT_PRIMARY` | `FF_V2_GOVERNED_REPORT_NARRATIVES_V1=true`；只投影已核验内容 |
| 统一销售日/周/月 | `IMPLEMENTED / FOCUSED_GREEN / PENDING_OWNER_GATE` | 标准报表 V4 写入、三个 KPI inline、断线恢复与 renderer 2.4.1 真实四格式已闭合；未 broad rollout |
| 临时 Analysis 转报 | `IMPLEMENTED / FOCUSED_GREEN / PENDING_OWNER_GATE` | exact historical Analysis 闭包以 typed `no_execution` 进入 Delivery/V4，不重新查询；当前 scope 重验覆盖读、预览、导出和打开 |
| 周期计划与站内投递 | `IMPLEMENTED / FOCUSED_GREEN / PENDING_OWNER_GATE` | 0039/0040、definition/schedule lifecycle、生产 current-auth/readiness、worker、真实站内投递、管理 UI 和 recurring gate 已闭合 |
| 独立物流日/周/月 | `IMPLEMENTED / FOCUSED_GREEN / PENDING_OWNER_GATE` | 与销售共享同一五层链和 Delivery；LF exact mapping/Profile/Binding/DQ、真实三周期对账与 renderer 2.4.1 真实四格式已绿；开关保持 false，正式权限、重启、rollout/cutover 和 EP 扩展仍由 Owner 决定 |
| BusinessService 的 `report_generation` | `NOT_IMPLEMENTED` | 明确返回 capability not ready |
| 通用 AgentRun Delivery planner | `CONTROL_PLANE_ONLY` | 已装配，未成为普通 business/db/hybrid 主链 |

### 1.7 人员账号生命周期

状态：`CURRENT_PRIMARY`，属于不可绕过的身份控制面，不使用 Feature Flag。

`users.status` 是唯一生命周期真值：`ACTIVE / DISABLED / ARCHIVED`。`is_active` 暂时保留为受数据库约束的兼容投影，只能等于 `status == ACTIVE`。普通用户编辑接口不再接受这两个字段；全部转换进入 `IdentityService`：

```text
ACTIVE -> DISABLED -> ACTIVE
ACTIVE|DISABLED -> ARCHIVED -> DISABLED
```

恢复归档账号只回到 `DISABLED`，必须再次显式 reactivate 才能登录。停用或归档与 session 撤销在同一事务完成；鉴权每次联查 `users.status=ACTIVE`，所以旧 cookie 不能继续访问。当前没有 JWT、Refresh Token 或用户绑定 API Key。无持久用户身份的 legacy deployment API Key 不能执行危险生命周期和 purge。

人员目录由服务端执行搜索、状态筛选、统计和分页。`status=ALL` 默认只返回 ACTIVE+DISABLED；ARCHIVED 必须显式查询。前端操作列使用“编辑 / 重置密码 / 更多”文字动作，危险操作需要原因；永久清除先展示结构化 blockers，再要求输入账号名确认。

`DELETE /api/admin/users/{id}` 已从旧“软停用”语义改为真实、受控 purge；停用使用 `POST /{id}/deactivate`。仓库内未发现外部兼容承诺，所有内部调用均迁移。purge 只允许已归档且从未登录、无 session/偏好/部门历史、无正式 RoleAssignment、无非生命周期审计、无当前所有权、无历史引用、未创建其他用户的账号；检查和删除在串行化事务内重新执行。直接 FK 行必须为零，不依赖 `ON DELETE CASCADE` 清历史。成功后保留 SHA-256 账号摘要墓碑并匿名化该账号的生命周期审计标识。

当前账号与最后一个 ACTIVE 平台管理员在后端受保护。判定依据是正式角色聚合后的最终 `system.platform.manage`，不是角色名；任意授权变更完成后还必须保留至少一个 ACTIVE、且有非过期管理角色锚点的用户。SQLite 使用 `BEGIN IMMEDIATE` 串行化 RBAC/管理员状态变更；其他方言使用行锁或 SERIALIZABLE 防止并发消除最后管理能力与 purge 幻读。

Batch 2 已落地正式 RBAC：`roles`、`role_capabilities`、`user_role_assignments` 与 `authorization_state` 是持久化真值。`admin / analyst / viewer` 是只读 BUILTIN 角色；CUSTOM 角色可以更新元数据、状态和 Capability 集合，但不能删除。人员读取、角色管理、角色分配和全部生命周期入口继续使用既有细粒度 Capability Guard；赋权变更、版本检查、审计与 revision 递增在同一串行化事务完成。

Capability Catalog 仍由代码权威定义，数据库只保存角色到已注册 Capability key 的绑定；admin 的 V1 快照显式固定为当前 35 个 key，不会自动继承未来新增 key。请求从服务端身份批量加载全部 ACTIVE 且有效的正式角色并聚合一次 `AuthorizationContext`；非 ACTIVE、未知角色、未注册 key、过期 assignment 均 fail closed。`GET /api/auth/me/access-context` 投影角色对象、Capability 和独立 `authorization_revision`，不返回 Resource Grant。`require_admin` 保留为兼容 seam，但内部统一检查 `system.platform.manage`；该能力不授予任何业务 KB 或数据源。

这套控制属于不可绕过的身份/授权控制面，因此和账号生命周期一样不设可关闭的 Feature Flag。`authorization_state` 独立维护 effective-access revision；只有角色 Capability、角色启停、assignment 新增/撤销/有效期变化，以及会改变访问结果的账号生命周期变化才递增。`users.role` 仅保留为旧客户端的确定性兼容投影，多角色真值不得从该字段反推。成员关系/Resource Grant/ScopeGrant revision 仍属于后续批次，详见 [`RBAC Role Model v1`](rbac_role_model_v1.md)、[`Authorization Model v1`](authorization_model_v1.md) 与 [`Authorization API v1`](../api/authorization_api_v1.md)。

测试隔离沿用仓库 autouse fixture：`APP_ENV=test`、`PERSISTENCE_BACKEND=memory`、`DATABASE_URL=sqlite:///:memory:`。浏览器演示污染来源已改为每阶段稳定账号 `showcase_<target>`；准备和收尾必须提供独立 operator，全部调用正式身份服务。历史账号不会自动归档或删除；受控工具 `scripts/maintenance/archive_accounts.py` 默认 dry-run，只支持显式筛选后的归档，不提供批量 purge。完整接口与 blocker 见 [`User Account Lifecycle v1`](../api/user_account_lifecycle_v1.md)。

### 1.8 知识库运行健康控制台

状态：`CURRENT_PRIMARY`，由 `FF_V2_UI` 与 `FF_V2_KB_RUNTIME_CONSOLE` 共同控制。

`GET /api/admin/knowledge-bases/runtime` 从注册表、摄取任务、受管向量集合和索引版本生成
一个后端权威只读快照。交互式页面必须通过 Session 持有 `system.runtime.read`；
`knowledge.kb.read` 只负责当前账号获授权知识库的工作区视图，不能进入系统运行控制台。
部署 API key 仍保留兼容入口，但进入与 Session 相同的 Capability 校验，不能形成第二套授权语义。

前端只把后端原始 health 收敛为“可检索、处理中、部分可检索、待处理”四个显示组，
不重算 `retrievable` 或健康真值。Chunk、集合、模型和存储字段默认放在“技术详情”；
权限不足、服务错误和空数据分别展示。`knowledge.kb.manage` 只控制新建和导入按钮。
详细契约见 [`KnowledgeBaseRuntimeSnapshot v1`](../api/knowledge_base_runtime_snapshot_v1.md)。

---

## 2. 当前核心 DTO 和层间边界

| DTO / 边界 | 产生方 -> 消费方 | 当前约束 | 状态 |
|---|---|---|---|
| `ChatIngressRequest` | `/api/chat` adapter -> builder | 客户端资源输入不是授权 | `CURRENT_PRIMARY` |
| `RuntimeSnapshot` / `QueryEnvelope` | 服务端身份/session/release -> Query Routing | 固定 actor、session revision、release、registry/data profile/source binding | `CURRENT_PRIMARY` |
| `ContextPacket` | 单次 context assembly -> GoalRouting | `context-packet.v1`；保留 selection mode/reason；下游不得读取会话存储或建立第二套对话记忆 | `CURRENT_PRIMARY` |
| `UnderstandingCandidate` | GLM brain -> deterministic resolver | 不可执行，不能含 SQL、工具或授权结论 | `CURRENT_PRIMARY` |
| Goal / `AuthorizedScopeGrant` / `RoutePlan` | Query Routing -> Execution adapter | 计划校验后才可执行，旧 router 不能覆盖 | `CURRENT_PRIMARY` |
| `EligibleKnowledgeBaseSet` | resolver -> target builder | 只含当前可运行的授权 KB | `CURRENT_PRIMARY` |
| `RetrievalTargets` | builder -> snapshot/AnswerService | 精确、稳定、去重，最多 10 个 | `CURRENT_PRIMARY` |
| `AuthorizedKnowledgeBaseSnapshot` | snapshot service -> retrieval/guards | 只固定 targets；每 KB 保留自己的 lineage | `CURRENT_PRIMARY` |
| `ResourceSelectionPlan` | resource router -> AnswerService | 语义开启时 selected 是候选快照的授权子集，最多 3 个 | `CURRENT_PRIMARY` |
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
| 1–10 候选 targets、最多选择/并发 3 | `CURRENT_PRIMARY` | 10 是候选上限，3 是语义选择和并发上限 |
| Profile 语义选库 | `CURRENT_PRIMARY` | `.env=true`，按请求快照精确绑定联合排序 |
| 文档 RAG + RRF + Evidence + Analysis + Delivery + Citation | `CURRENT_PRIMARY` | 当前唯一完整五层数据闭环 |
| 精确 DB lookup | `CURRENT_PRIMARY` | 当前配置选用只读 Oracle slots |
| 五项 LF 销售物流指标、月度趋势 | `CURRENT_PRIMARY` | 普通 `/api/chat` 运行精确 LF Profile/Binding/Gate 与只读 Oracle 五层链 |
| 两个完整自然月同口径比较 | `CURRENT_PRIMARY` | 同来源、同指标、同状态桶；内部变化率 4 位，普通展示 2 位 |
| hybrid | `LEGACY_COMPATIBILITY` | RoutePlan 后的现有组合执行 |
| 既有 Report REST API / PDF flag | `CURRENT_PRIMARY` | 既有 snapshot 下载仍可用；真实 Chromium PDF renderer 已实测可用 |
| 聊天自动报告叙事 | `CURRENT_PRIMARY` | 只投影已核验 AnswerView/ReportSnapshot |
| LF 固定销售月报 | `CURRENT_PRIMARY` | 同一 request 的三个既有单指标 Execution 节点收口为 V3，并复用四格式下载 |
| 销售物流双源并列报告 | `DEFERRED_MULTI_SOURCE_CONTRACT` | V1 不修改单 Profile/Binding/RuntimeLineage 授权闭包 |
| Entity Registry API/UI/版本存储 | `CONTROL_PLANE_ONLY` | 无活动发布、批准字段或 connector binding |
| LF 销售/物流精确 SourceBinding | `CURRENT_PRIMARY` | 只绑定两个 LF 正式源；不依赖文本模糊映射 |
| 通用 business/db/hybrid 五层 runtime | `CONTROL_PLANE_ONLY` | 五层服务基础已构造，未成为这些分支主链 |
| Release 候选写入与 activate | `CURRENT_PRIMARY` | 当前管理写路径 |
| legacy 即时摄入 | `LEGACY_COMPATIBILITY` | release pipeline flag-off 回滚路径 |
| Answer View SSE | `CURRENT_PRIMARY`（本地验收） | 当前发布安全的业务视图；管理员 Trace 保留技术 lineage |
| 管理端请求诊断 / 五层链路对比 / 答案质量复核 | `CURRENT_PRIMARY` | `OperationSnapshotV1` 保持 payload-free；`OperationReviewV1` 只读聚合 QueryLog、五层记录、Evidence/Citation、Audit 与 Bad Case，不重新执行请求 |
| Shadow / Canary / 双链模型与检索评测 | `SUPERSEDED` | 旧 sidecar 已退役；当前“对比”只比较权威五层期望与已记录事实 |

---

## 4. 当前 Feature Flag 真值表

根 `.env` 是运行源。`.env.example` 与 `application.example.yaml` 的全部 V2 开关均为安全默认 `false`。除明确差异外，`application.local.yaml` 与根 `.env` 同为 `true`；YAML 只是镜像。

| 能力组 | `.env` | local YAML | example | 当前解释 |
|---|---:|---:|---:|---|
| `CHAT_API`, `CHAT_ATTACHMENTS_V1`, `UI` | true | true | false | `CURRENT_PRIMARY` |
| `QUERY_ENVELOPE_V1`, `QUERY_UNDERSTANDING_BRAIN_V1`, `GOAL_ROUTING_V1`, `AUTHORIZED_SCOPE_GRANT`, `PENDING_ROUTE_STATE`, `ROUTE_PLAN_V1`, `UNIFIED_CHAT_INGRESS_V1` | true | true | false | 顶层路由 `CURRENT_PRIMARY` |
| `CONTEXT`, `SHARED_CONTEXT_TOOL`, `CONVERSATION_MEMORY_ACTIONS`, `SERVER_SESSION_MEMORY`, `CONTEXT_BUDGET_ASSEMBLY` | true | true | false | 当前开启；server memory mode=`primary`，服务端是会话单写与历史唯一真值；回滚为 `shadow` |
| `DYNAMIC_KB_SCOPE_CATALOG`, `AUTHORIZED_RESOURCE_ROUTING`, `KNOWLEDGE_BASE_RELEASE_PIPELINE`, `KNOWLEDGE_BASE_SNAPSHOT_PINNING`, `DOCUMENT_RAG_PRIMARY_V1` | true | true | false | 知识主链 `CURRENT_PRIMARY` |
| `KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1` | **true** | **true** | false | `CURRENT_PRIMARY`；关闭并重启恢复全部 Eligible targets |
| `TABLE_FACTS`, `IDENTIFIER_HYBRID_RETRIEVAL`, `MARKDOWN_STRUCTURAL_INGESTION`, `ENHANCED_XLSX_NORMALIZATION`, `PDF_LAYOUT_NOISE_FILTER`, `GLM_OCR_INGESTION` | true | true | false | 当前摄入/检索开启 |
| `DB`, `TABLE_PRESENTATION_V1`, `DRIVER_WAYBILL_LOOKUP_V1`, `COMPACT_DATE_RANGE_V1`, `RELATIVE_TIME_V1` | true | true | false | 当前 DB/业务开关开启 |
| `OBSERVABILITY`, `TRACE_LINEAGE`, `RESTRICTED_REPLAY` | true | true | false | 当前观测/回放开启；管理员 Operation Snapshot/Review 复用 UI + Observability 边界 |
| `ANALYSIS_DIRECTIVE_V1`, `DELIVERY_VIEW_MODEL_V1` | true | true | false | 文档 Primary 在用 |
| `DELIVERY_VIEW_SSE_V1` | true | false | false | 本地正式验收启用；示例安全默认关闭 |
| `GOVERNED_REPORT_NARRATIVES_V1` | **true** | **true** | false | `CURRENT_PRIMARY`；只投影已核验内容 |
| `SALES_LOGISTICS_ANALYTICS_V1`, `GOVERNED_STANDARD_REPORTS_V1` | **true** | **true** | false | 销售标准报表本地定向验收；仍为 `PENDING_OWNER_GATE`，不表示 broad rollout |
| `GOVERNED_REPORT_SCHEDULES_V1` | **true** | **true** | false | 生产 current-auth/readiness 与 worker 已接线；当前值仅为本地验证意图，目标用户运行仍需 rollout 门禁 |
| `GOVERNED_LOGISTICS_REPORTS_V1` | false | false | false | LF 业务语义已批准；物流报表 rollout/cutover 尚未批准，正式 EP 扩展不在当前 LF 范围，保持关闭 |
| `REPORT_PDF` | true | true | false | API 已启用，健康依赖 renderer |
| `ENTITY_REGISTRY_V1` | true | true | false | `CONTROL_PLANE_ONLY` |
| `AGENT_RUN_PLANNER`, `EXECUTOR`, `EVIDENCE_BUNDLE`, `EVIDENCE_JUDGE`, `VERIFIED_SNAPSHOT`, `AGENT_RUN_DELIVERY` | true | true | false | 文档 Primary 使用专用闭环；通用链为 `CONTROL_PLANE_ONLY` |
| `KB_RUNTIME_CONSOLE` | true | true | false | 管理运行态读模型开启 |

修改根 `.env` 后必须重启 API；只改 YAML 不改变运行行为。
本轮只完成定向测试和只读 Oracle 对账，未以服务重启或目标用户流量验证这两个新报表开关。

---

## 5. 当前真实数据与资源状态

### 5.1 Knowledge Base、Grant 与 Active Release

只读审计对象：`data/app.db`。

| KB ID | 名称 | 状态 | 分类 | 迁移状态 | Active Release | Eligible |
|---|---|---|---|---|---|---|
| `PP` | 数据相关 | active | CONFIRMED | release_v1 | `release-c92fa2d5ba5f48f8aa601d2a25ce559c` ready | 销售部门 active 用户 |
| `kb1` | Gate KB | deleted | PENDING | legacy | 无 | 否 |
| `pdf` | 测试 | active | CONFIRMED | release_v1 | `release-a511091c0c2e4e9c9b06e5df8523a1cf` ready | 销售部门 active 用户 |
| `policy-v2` | 企业制度知识库 V2 | active | CONFIRMED | release_v1 | `release-2c88d55c170149d4b287b5b4bcaf27b6` ready | 组织内 active 用户 |
| `procurement-v2` | 采购款知识库 V2 | active | PENDING | legacy | 无 | 否 |
| `xlsx` | 采购款 | active | CONFIRMED | release_v1 | `release-5682f7ba9aba476d820b3c95d2c42843` ready | 销售部门 active 用户 |
| `xls和xlsx` | PP发货 | active | PENDING | legacy | 无 | 否 |
| `知识库` | 知识库 | active | PENDING | release_v1 | ready | 无有效 Grant 且分类未确认，否 |
| `smoke` | — | deleted | EXCLUDED | legacy | 无 | 否 |
| `word` | — | deleted | EXCLUDED | legacy | 无 | 否 |

当前共有 10 个 KB（7 active、3 deleted）、4 条 ACTIVE QUERY Grant 和 5 个 Active Release 指针。销售部门 Grant 覆盖 `PP`、`pdf`、`xlsx`；Organization Grant 覆盖 `policy-v2`。因此 Eligible 集合按 actor 不同：组织内 active 用户至少可查询 `policy-v2`，具备 active 销售主成员关系的用户还可查询前述 3 个销售部门 KB。旧的 `Organization -> pdf` Grant 已是 INACTIVE，不能作为授权来源。名称、表名和文件名只作记录标识，本文不据此推断业务语义。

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
| `data/app.db` | 当前主状态库，已迁移到代码 head | SQLite 文件已通过先备份、后演练、再执行的流程从 `20260908_0037` 升级到唯一 head `20260909_0042`。58 个原有表的内容 hash 与行数前后一致，`PRAGMA quick_check=ok`，当前 `init_db` schema guard 通过；证据见[本地迁移记录](../reports/2026-09-09-governed-reporting-local-migration.md)。迁移新增 0038 V4、0039 调度、0040 审计、0041 历史 Analysis、0042 request→snapshot 关联；V3/legacy 行继续只读兼容 |
| `apps/api/data/lf_ceshi_analytics.db` | validation-only | 不得进入 LF 正式 runtime selection |
| `sales_db` Oracle slot | `CURRENT_PRIMARY` | 精确绑定 `sales_lf_2024_2025`；只读可达并完成 2024、2025、2025-06 对账 |
| `express_db` Oracle slot | `CURRENT_PRIMARY` | 精确绑定 `logistics_lf_2024_2025`；只读可达并完成 2024、2025、2025-06 对账 |
| MySQL | 无 enabled slot | executor 已实现但未被本地选择 |
| InMemory | test-only | 不代表本地或生产数据 |

ReportSnapshot 为 26 个，其中 2 个是 `report-snapshot.v3`；ReportJob 为 0。应用 Release
`rel-20260721-073257` 的 Git commit 早于当前 HEAD；Container 只在进程启动时读取一次。

---

## 6. 当前未闭合项和下一阶段入口

以下是缺口，不是本轮新增实施计划：

1. 知识主链已有按 actor 计算的 Eligible targets；`procurement-v2`、`xls和xlsx` 与 `知识库` 仍因分类、发布或 Grant 闭包不完整而不进入运行检索，不能恢复前端选库绕过。
2. 通用 Entity Registry 没有活动发布；LF 销售物流分析已单独使用 Owner 批准的精确 Profile/Binding/Gate，不得据此扩展其他业务字段。
3. 销售物流双源并列报告为 `DEFERRED_MULTI_SOURCE_CONTRACT`；不得在 V1 中扩展多 SourceBinding、ScopeGrant、RuntimeLineage 或运行时合同。
4. 销量、履约率、物流成本保持 `DISABLED_PENDING_SEMANTICS`；客户/产品分析为 `V2_BACKLOG`。
5. Profile 语义选库与 Governed Report Narratives 已在本地完整验证环境切为 Primary；安全示例仍默认关闭。
6. PDF renderer、普通 Chat V3 快照生成、HTML 预览及 PDF/XLSX/CSV 下载均已完成真实用户验收。
7. active 应用 Release manifest 的 Git commit 与当前 HEAD 不一致；是否生成新 manifest需发布责任人确认，本轮不发布。
8. local YAML 与 `.env` 在 semantic routing、governed narratives 上均为 `true`；example 配置保持 `false`。
9. 人员账号仍保留 `is_active` 和单角色 `users.role` 兼容投影；正式多角色已落地，但可靠 account type/provisioning source、SSO/service-account 分类尚未实现。
10. RBAC 已使用独立 `authorization_state` revision；成员关系、Resource Grant 与 ScopeGrant revision 接入必须等待后续 Batch 单独验收。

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
| 运行与质量诊断 | `api/operations.py` / `operation_snapshot_service.py` / `operation_review_service.py` / `apps/web/src/modules/console/pages/TracesPage.vue` |
| 人员生命周期 / 受控清理 | `api/identity.py` / `application/identity_service.py` / `infrastructure/persistence/identity_store.py` / `scripts/maintenance/archive_accounts.py` |
| Capability / Access Context | `domain/authorization/capabilities.py` / `application/effective_capability_service.py` / [`Authorization API`](../api/authorization_api_v1.md) |
| 核心合同 | [`QueryEnvelope`](../api/query_envelope_v1.md)、[`RoutePlan`](../api/route_plan_v1.md)、[`KB Snapshot`](../api/knowledge_base_release_snapshot_v1.md)、[`Operation Snapshot`](../api/operation_snapshot_v1.md)、[`Operation Review`](../api/operation_review_v1.md) |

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

状态：`CURRENT_PRIMARY`。`FF_V2_KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1=true`。当前主线先固定全部 Eligible 候选，再精确重开每个 Snapshot 绑定的 ProfileIndex，校验统一 embedding fingerprint 和 ProfileVersion 后选择最多 3 个 KB。关闭并重启后恢复全部候选检索。

### B.2 Governed Report Narratives

状态：`CURRENT_PRIMARY`。`FF_V2_GOVERNED_REPORT_NARRATIVES_V1=true`。聊天 Report Artifact 自动落库和受治理叙事只消费已核验 AnswerView；独立 Report REST API 保持原路径。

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

状态：`Sales & Logistics Analytics V1 = COMPLETED`（2026-08-25）。当前主功能包括五项
已批准指标、销售/物流月度趋势、两个完整自然月的同口径比较，以及固定销售月报。销售物流
双源并列报告已由 Owner 决定为 `DEFERRED_MULTI_SOURCE_CONTRACT`，不阻塞 V1 完成。

普通 `/api/chat` 与 `/dialogue` 对批准问题使用唯一主链：

`QueryEnvelope → GoalRouting → RoutePlan → ScopeGrant → PlanExecutor`
`→ OracleReadOnlyExecutor → GovernedEvidenceBundleV2 → VerifiedAnalysisSnapshotV3`
`→ AnswerViewModelV2 / ReportSnapshotV3`

正式运行选择只接受以下精确来源闭包，任一版本、hash、DQ Gate 或 schema fingerprint
不匹配均 fail closed，且不得回退 `OR_ORDER`、`EP_EXPRESSORDER` 或 SQLite validation
snapshot：

- 销售：`sales_lf_2024_2025`，`profile:sales-lf-2024-2025@1`，
  `sales-lf-2024-2025-sales-order@1`，
  `data-quality-gate:sales-lf-2024-2025@1`。
- 物流：`logistics_lf_2024_2025`，`profile:logistics-lf-2024-2025@1`，
  `logistics-lf-2024-2025-logistics-shipment@1`，
  `data-quality-gate:logistics-lf-2024-2025@1`。

固定 Query Catalog 只开放销售订单数、销售总额、实际应付金额、物流运单数和实际出库吨数。
允许年度、单个完整月、按月趋势，以及两个完整自然月的同来源、同指标、同状态桶比较。
变化率内部保留 4 位小数并使用 `ROUND_HALF_UP`，普通展示保留 2 位。

### D.1 固定销售月报

`sales_monthly_v1` 复用既有多节点 Execution：一个 report request 声明三个依赖 Goal，
ExecutionPlan 形成三个节点，每个节点仍严格使用一个现有 `GovernedAnalyticsExecutionInputV2`
和一个单指标 QuerySpec。三个节点必须共享 request、actor、ScopeGrant、RuntimeLineage、销售
source 和 report period；Evidence 只接收计划精确声明的节点，不接受计划外节点或其他来源。

Analysis 不重新查询或重算原始数据，而是把三个已验证单指标结果收口为一个
`VerifiedAnalysisSnapshotV3`。Delivery 冻结为 `ReportSnapshotV3`，内容固定为统计期间、
data_as_of、三项指标、与上月比较、月度趋势及数据限制说明。金额不附加未经批准的币种。

2025-06 真实普通用户验收值：

| 指标 | 冻结值 |
|---|---:|
| 销售订单数 | 2,107 |
| 销售总额 | 1,133,068,677.50 |
| 实际应付金额 | 1,133,068,677.50 |

同一快照同时包含 2025-05 → 2025-06 的同口径比较和销售月度趋势。

### D.2 V3 持久化与四格式交付

Alembic `20260825_0030` 只在既有 `report_snapshots` 表新增 nullable
`schema_version VARCHAR(64)` 与 `snapshot_payload_json JSON`。旧记录两列为 NULL 并按旧
Snapshot 读取；V3 写入完整规范 payload，读取时重新验证 content hash。没有新增报告表、
Artifact Store、Outbox、后台任务、Runtime、Orchestrator 或 State 版本。

真实验收已从普通 Chat 创建 V3，并由同一个 ReportRenderModel 完成 HTML 预览及
PDF/XLSX/CSV 下载。四格式的期间、data_as_of、指标、limitations、snapshot content hash
一致；导出过程不查询 Oracle、不调用模型、不重新计算指标、不重新解析自然语言时间。

普通用户视图和四种文件不显示内部 limitation code、Evidence/Citation ID、Trace、
Query/Artifact hash、metric/source ID 或 Oracle 表名；管理员 Trace 继续保存完整技术 lineage。

### D.3 冻结边界

- `sales_logistics_combined_report = DEFERRED_MULTI_SOURCE_CONTRACT`
- `fulfillment_rate = DISABLED_PENDING_SEMANTICS`
- `logistics_cost = DISABLED_PENDING_SEMANTICS`
- `sales_quantity = DISABLED_PENDING_SEMANTICS`
- `customer_product_analysis = V2_BACKLOG`

不得为双源报告修改 ScopeGrant 多源语义、AuthorizedScopeService、ExecutionControlContext、
RuntimeLineage、AgentRunState、QuerySpec、ExecutionInput、Evidence 版本、Runtime 或 Orchestrator。

运行开关为 `FF_V2_SALES_LOGISTICS_ANALYTICS_V1` 与
`FF_V2_DELIVERY_VIEW_SSE_V1`；根 `.env` 用于本地正式验收，示例配置保持默认关闭。关闭
任一开关即回滚到原有非 LF 行为，但数据控制面与禁止旧源回退的约束不变；修改 `.env`
后需要重启 API。

## 附录 E：Batch 5 资源授权运行模式

普通 `USER_QUERY` 的资源授权模式由根 `.env` 中独立的
`FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE` 控制，可取 `legacy`、`shadow`
或 `enforce`。这不是 Batch 4 的 V2 管理/诊断开关；当模式为 `shadow` 或
`enforce` 时，`FF_V2_RESOURCE_AUTHORIZATION_V2` 必须为 `true`，否则 API
在配置加载阶段失败，禁止静默回退到 legacy。

- `legacy`：V1 是普通聊天的生产资源授权真值，保留既有兼容路径。
- `shadow`：V1 仍是最终真值；V2 仅作 sidecar 计算和差异观测，不能改变
  ScopeGrant、Snapshot、检索或交付结果。
- `enforce`：V2 是普通 `USER_QUERY` 唯一资源授权真值；禁止 V1 与
  owner/shared 授权 fallback，V2 异常必须 fail-closed。

当前私有 `.env` 为 `enforce`，安全示例为 `legacy`；修改后必须重启 API。
enforce 的人工切换、验收和回滚步骤见
[`resource_authorization_v2_cutover.md`](../runbooks/resource_authorization_v2_cutover.md)。

## E. Chat attachment full-text analysis

Status: `CURRENT_PRIMARY / CHAT_CUTOVER_COMPLETE` when
`FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1=true`.

Uploads now persist a private `attachment-analysis-manifest.v1` beside the
compatibility `content.txt`. The manifest is derived from the parser's blocks and
tables, capped by the existing 200,000-character storage limit, and preserves
page, heading, sheet, table, row, source-span, and character-range locators.
`attachment-structural-chunker.v1` deterministically produces token-bounded chunks
with stable hashes and order. Parser/version, manifest hash, chunker/version,
target-token budget, segment ID, locator, ordinal, and chunk hash remain bound in
the Execution output. Ownership-mismatched reads still look identical to missing
data, and neither manifest text nor chunk text is exposed by upload DTOs.

The control-plane path now includes the semantic attachment Goal, actor/session
dynamic ScopeGrant, `AttachmentFullTextExecutionRequestV1`, and a deterministic
single-node compiler. The compiler recomputes the RoutePlan hash, re-resolves the
owned manifest set, binds exact attachment refs to the existing
`bind_execution_plan` boundary, and fixes budgets at one call, one parallel node,
and 60 seconds. The same PlanExecutor owns invocation, timeout, cancellation, and
result sealing; no attachment-specific scheduler exists.

The Execution result now enters the ordinary Evidence chain as one atomic item
per processed chunk. Manifest/parser/chunker hashes and safe locators remain in
the Evidence-owned content; incomplete, failed, timed-out, unprocessed, or
truncated manifests carry explicit limitations. Uploaded-content freshness is
`not_applicable`, and multi-attachment scope must close exactly.

The Analysis seam reuses the ordinary Evidence handoff, claim verifier,
verified Snapshot, and output adapter. Its
`AttachmentFullTextVerifiedAnalysisV1` artifact contains only closed artifact
refs and verified output—not attachment-store access. The attachment-only
semantic strategy processes every governed chunk in bounded proposal groups,
then a separate verifier checks each semantic Claim against all Evidence cited
by that Claim in one bounded prompt. Oversized or unsupported verification is a
typed refusal. Bounded exact-excerpt sentinels keep the Snapshot closed over the
full Evidence bundle; Delivery hides these internal sentinels and shows only
verified overview/findings/actions with their supporting citations.

This is not a second answer path. With the flag enabled, production GoalRouting
receives the private resolver and emits only the attachment Goal. The primary
facade runs the single `Execution -> Evidence -> Analysis -> Delivery` chain
after the exact RoutePlan/ScopeGrant; the API does not construct the bounded
preview or call legacy ingress for that request. The current SSE vocabulary
remains unchanged: Delivery's `AnswerView` carries attachment citations while a
deterministic Delivery-owned compatibility projection supports non-stream and
older answer consumers. Any primary failure is terminal and cannot fall back to
preview text. With the flag disabled, the original 20,000-character-per-file and
48,000-character-per-request preview path remains unchanged for new requests.

The generic typed Execution binding is used because it already closes
`attachment_refs`, capability/source scope, RoutePlan hash, and ScopeGrant hash.
The separately named `ExecutionScopeBindingV2` remains analytics-specific and is
not supplied with fabricated QuerySpec, DataProfile, or row/field policy artifacts.

Feature switch: `FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1`; local `.env` is
`true`, safe example configuration is `false`. Configuration changes require an
API restart. Setting the switch to `false` removes compiler/tool construction and
keeps the bounded compatibility path; it never bypasses ownership or ScopeGrant.

### E.1 Batch 5.1 cutover hold

2026-09-04 负责人确认 `organization-default` 代表所有 ACTIVE 且未禁用用户；
V2 已按该动态用户集合解析规范 Organization Grant，并记录
`ORGANIZATION_GRANT` 来源，不再依赖虚构的 Organization membership。
负责人随后确认 `dhe04750` 的 ACTIVE 销售主成员关系承载知识库访问；受治理
更新将其 `access_enabled` 设为 true，授权修订升至 28。真实数据 V1/V2 对比
全部为 `SAME`，本地资源授权已切至 `enforce`。生产发布仍需独立通过 Release、
部署与认证冒烟门禁。

### E.1 Chat attachment targeted retrieval

Status: `IMPLEMENTED / DEFAULT_OFF / ROLLOUT_PENDING` when
`FF_V2_CHAT_ATTACHMENT_TARGETED_RETRIEVAL_V1=true` and the existing full-text
attachment primary remains enabled.

This is an additive profile for a bounded, specific attachment question—not a
replacement for full-document analysis. Query Routing selects
`knowledge.attachment_targeted_question` only for an explicit clause, page,
table row, heading, or bounded topic. Full-document, composite, and ambiguous
requests retain `knowledge.attachment_full_text_analysis`. A validated Goal is
then sent to the neutral attachment-primary dispatcher exactly once; Chat only
projects the resulting Delivery view and cannot inspect attachment contents,
retrieve chunks, or choose another profile.

The targeted Execution capability builds or reuses a private, actor/session
owned `retrieval_index.json` for each exact attachment. The index is bound to
the manifest/chunk-manifest hash, chunker and embedding fingerprint and stores
only derived vectors, chunk identities and hashes. A request creates a
non-persisted ordered universe over those exact attachment indices. Ranking is
deterministic: protected exact locator hit, lexical and semantic rankings, RRF
fusion, one same-file neighbour on each side, stable tie-break, and a 12,000
estimated-token cap. A stale, corrupt, foreign, expired or fingerprint-mismatched
index is rebuilt or refused; it is never reused.

Targeted Evidence is a distinct retrieved-hit contract and proves only its
actual cited subset, never whole-document coverage. Analysis accepts only that
Evidence and verifies each claim. Delivery reuses the existing AnswerView and
CitationItem surfaces, always displays “仅覆盖与问题相关的召回片段，不代表全文审查”, and
keeps attachment citations out of the frozen legacy CitationsEvent. No hit, low
confidence, provider failure, timeout, tampering, missing profile, or a
targeted plan resumed after rollback produces a terminal typed refusal; no path
falls back to full-text, preview, legacy execution, old RAG, or KB retrieval.

Turning off only the targeted flag before routing returns all attachment
requests to the current full-text primary. Setting targeted on while full-text
is off is a startup refusal. The root `.env` stays false until the synthetic
targeted evaluation, full-text regression, API/SSE privacy checks and manual
DOCX/XLSX/PDF cited-answer review are accepted; every configuration change
requires an API restart.

## Appendix F: Enterprise Skill P3 internal runtime and Resolver Shadow

Status: `DEFAULT-OFF / FIXED SINGLE-RESOURCE E0 CHAT VALIDATION ONLY`.

The only P3 execution path is:

```text
fixed Skill pin + authorized snapshot
  -> FixedE0SkillPlanCompiler
  -> versioned and scope-bound ExecutionPlan
  -> CurrentOrchestrationRuntime
  -> PlanValidator
  -> the single PlanExecutor
  -> sealed ExecutionResultBatch
  -> Evidence ingress/admission/sufficiency
  -> verified Analysis
  -> Delivery with Evidence-owned citation identity
  -> existing Chat AnswerView + Citation SSE projection
```

The existing intelligent-chat cockpit is the only P3 exposure. It does not add
a page or a second SSE protocol: the existing five-layer trace, answer and
citation panel display the Delivery result, with the marker `固定知识问答 · E0
只读`. Entry requires exactly one `knowledge.question_answer` goal and exactly
one server-authorized source binding / knowledge base. A multi-resource request
is not silently selected or expanded. The adapter has no Tool or executor
handle; only the sealed P2 plan reaches the existing `PlanExecutor`.

The positive P3 contract test uses this real runtime/executor composition and
one registered read-only `knowledge_search` tool. It does not use a successful
fake runtime. Rejected authorization, stale plan revision, or invalid binding
ends before Tool invocation. Evidence insufficiency is terminal in P3: there is
no delta, amendment, second execution batch, hidden retry, or second DAG.

`SkillResolverShadowV1` is independent of that Primary path. It may receive an
already-produced safe `SkillSelectionCandidateV1`, apply the same deterministic
server validator, and append a frozen hash-sealed audit record. It does not call
a model, Tool, SQL, knowledge base, filesystem, or network; it does not compile
or execute a plan and cannot change routing or the five-layer result. Audit sink
failure is contained.

Feature switches:

- `FF_V2_SKILL_RESOLVER_SHADOW_V1`: local verification `false`, safe example
  `false`; the passive observer is not part of Primary execution. Enabling it
  only restores a hash-sealed audit record and cannot change routing or Tool execution.
- `FF_V2_SKILL_FIXED_E0_COMPILATION_V1`: local verification `true`, safe
  example `false`; disabling refuses before plan construction.
- `FF_V2_SKILL_FIXED_E0_PRIMARY_V1`: local verification `true`, safe example
  `false`; disabling prevents internal P3 Primary construction.
- `FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1`: local verification `true`, safe
  example `false`; disabling leaves the previous document-chat route and SSE
  contract unchanged.
- `FF_V2_TASK_PROGRESS_VIEW_V1`: local verification `true`, safe example
  `false`; disabling prevents the read-only projection.

All changes require an API restart. None of these flags can bypass RBAC,
ScopeGrant, PlanValidator, PlanExecutor, Evidence, Analysis, Delivery, or
citation governance. The current checkpoint does not implement
`PlanAmendment`, connect chat/SSE, add persistence, or authorize P3.5.

## Appendix G: P4-A1 governed Effect foundation

Status: `IMPLEMENTED / FOCUSED_GATE_GREEN / REPOSITORY_GATE_GREEN / NO EFFECT TRAFFIC`.

P4-A1 adds only immutable Execution-layer contracts and a pure admission
decision. A future effect candidate must bind the exact RequestRef, PlanRef
(including ExecutionPlan revision/hash), ScopeGrantRef, RuntimeLineageRef,
server-published operation ref, logical target snapshot, parameter hash,
idempotency key and expiry. E1 is restricted to the requesting actor's own
logical target; E2 additionally requires one exact, unexpired, one-shot approval
receipt. E3 remains unrepresentable and prohibited.

The current code does not call this validator from chat, a route, a Skill
compiler or PlanExecutor. It has no database, Tool, provider, filesystem,
network, Outbox, Inbox, retry, compensation or reconciliation dependency. Its
`admitted` result is an inert contract decision and cannot cause a write.
Existing E0 behavior and feature switches are unchanged, so P4-A1 needs no
runtime feature flag. Any later construction boundary must add a complete
default-off `FF_V2_*` switch and disabled rollback tests.

`P4-A2` (durable atomic storage and Outbox/Inbox) now has a design proposal but
no DTO, migration, Store or runtime implementation. The proposal keeps one
short acceptance transaction and treats its Outbox as a non-executable durable
fact; it adds no worker, scheduler or retryer. `P4-A3`
(compensation/reconciliation/audit) and `P4-B` (one Owner-approved business
effect) are not implemented. Business Todo semantics remain deferred. P3.5 is
still independently deferred and no PlanAmendment exists.

P4-A2 proposal:
`docs/decisions/2026-09-03-governed-effect-durable-store-p4-a2-proposed-v1.md`.

## 本地启动与 Oracle 故障隔离（2026-09-05）

`/healthz` 仅检查 API 进程存活；启动器等待 `/readyz` 实际完成共享服务容器装配。
就绪响应增加 `checks.runtime`；装配失败返回 503，不公开异常、路径或连接信息。
就绪成功不代表所有外部数据库和模型在线。

Oracle 客户端和连接池在该 slot 第一次执行查询、元数据访问或显式健康检查时初始化。
初始化失败会在原 SQL 执行错误合同内终止该调用，不影响 SQLite 历史会话和临时附件。
多个 slot 的 native client 初始化串行化；查询目录、只读事务、授权及预算继续生效。
如果页面出现“历史会话未加载”，先检查 `/readyz` 与会话接口状态，再查看
`logs/desktop-runtime` 的当前 API 日志；不要清空会话库或删除附件来尝试恢复。

修复范围、故障用例及回滚见
`docs/decisions/2026-09-05-oracle-initialization-isolation.md`。

附件分析已完成但最终显示“附件全文分析暂时无法完成”时，需继续检查 Delivery
兼容文本投影，而不只检查上传接口。摘要 headline 与区块 label 可以为空；
显示适配必须保留合同的可空语义。相关回归与现场验证边界见
`docs/decisions/2026-09-05-attachment-null-title-regression.md`。开发服务重载提示不等于
新 worker 已启动，应确认服务实际重启后再进行页面重试。

全文分析与定点检索的兼容文本统一由现有 Delivery 模块
`answer_view_projector_v1.attachment_compatibility_text` 投影；两条主路径复用该实现，
包含摘要空标题、发现/建议列表、限制与拒答。知识库问答仍保留自身的投影规则。

## 附件回答的阅读样式（2026-09-05，09-09 更新）

纯临时附件的 AnswerView v1 采用连贯文档样式：隐藏正常结果的状态徽章和重复分类标签，
保留真正的失败/部分交付、限制与来源。普通业务与混合来源视图不变。
新分析不再生成固定套话式“文件概览”，也不将缺失的结论替换成任意一条事实；
当前已有角色按“结论—文件概览—核心发现—行动建议”展示，有已验证内容才出现对应章节。
文件概览与结论可来自同一已验证摘要的两个段落，Delivery 只划分原文并保持同一证据绑定，
不补写文件事实；旧的单章节计划保留完整原文。发现/建议保持快照中的阅读顺序。
历史内容不重写；新排版可用于原有视图，新内容要求需重新发起分析。
行内粗体/代码继续使用安全组件；仅无标记的短冒号前导自动强调，文档正文空白保持原样。
提示词的纯文本要求不构成 DTO 对 Markdown 的禁止，不能据此移除历史视图的安全渲染支持。
9 月 9 日修复将每条候选上限恢复至 1200 字符、最多 1 概述/8 发现/4 建议，单次生成上限
4096 token，累计生成上限仍为 8192 token。全文附件的独立核验最多并发 4 项，依赖事实
验证后才核验概述/建议，各任务仍共用生成与核验的 60 秒截止时间。partial 不再因缺少
旧 table 事件被前端误判 failed；真实 error/流中断保留失败状态。详见
[附件总结退化排查与修复](../reports/2026-09-09-attachment-summary-regression.md)。
现有类型化表格能力与数据控制边界不变。9 月 5 日的历史修复背景见
`docs/decisions/2026-09-05-attachment-document-reading.md`。

## 已发现问题的安全修复（2026-09-05）

本次针对系统审计 F01–F09 修复现有边界，不增加能力开关，不改变 `.env`、
知识库授权、数据库权限或版本，不引入第二条执行主线。

- 浏览器身份代次改变时，同步清空会话、消息、追踪和澄清凭证，并使旧异步响应失效。
  一次发送始终绑定发起时的身份和会话；准备期间也锁定重复发送，删除目标会话会取消请求。
  旧会话发送失败不能把其草稿或附件恢复到当前会话。后端授权仍是数据访问的权威。
- SSE 只有收到既有 `done` 才能视为完成；正常 EOF 和网络读取失败若缺少完成事件，
  保留已经收到的正文，标记中断并显示提示。已收到的结构化 AnswerView 不能遮住传输失败。
  用户主动取消与异常中断区分处理。普通对话使用既有 `clarification_resume` 续接澄清。
- 附件解释、结论和建议中的新事实不能仅凭“前提已验证”进入正式结果；它们也必须经过
  独立语义核验，且支持证据不能超出已验证前提。核验服务不可用、超时或预算不足时，
  不放行待核验文本；保留可交付的已验证内容及核验未完成说明。
- 知识源部分故障在 Execution → Evidence → Analysis → Delivery 间保留类型化限制。
  可交付的子集显示 `partial`，全失败不能当成“正常无命中”；权限拒绝和取消优先于部分成功。
  附件和知识问答的部分交付使用既有 `warning` 事件提醒，不新增 SSE 字段或重新生成引用。
  仅缺来源新鲜度等展示元数据时保留说明，但不据此误报内容失败。
- 同步选库、检索、数据库调用及同步回答迭代在有界工作线程池中运行，不占用聊天事件循环。
  当前同步调用仍受原有超时和预算控制；取消不会强杀驱动线程，而是在同步边界结束后
  阻止输出、Delivery 回调和下一步骤。提前关闭回答流时显式关闭底层生成器。
- 选库服务故障、没有可用候选、授权过期/拒绝、版本不可用分别说明，任何失败均不得
  回退到未授权资源。中文知识库逻辑 ID 遵循正式 `KnowledgeBaseId` 合同；物理制品文件名
  继续单独限制，不能借支持中文 ID 放开路径穿越。

这些修复随代码生效：需要部署/重启 API 并更新前端资源、刷新页面。历史回答不被改写，
必须重新提问才能验证新行为。当前自动化回归不等同于真实模型、真实数据库和线上账号的验收。
逐项证据、验证命令与发布边界见 `docs/reports/2026-09-05-system-security-remediation.md`。

## 2026-09-08：个人附件目录（任务 4）

“会话附件”抽屉新增“我的附件”入口，页面地址 `/attachments`。它汇总当前账号的现存会话，支持文件名、来源会话、日期和状态筛选，以及预览、下载、删除。删除来源会话会同时撤销所属附件访问，首版不能把附件绑定到另一个会话提问。

元数据进入 SQLite `chat_attachment_catalog`，原文件、文本、清单和检索索引继续保存在原附件目录。容器为所有附件调用方装配同一个目录门面；BlobStore 与 IndexStore 可分别替换，目录不引入知识库所有权或另一条问答链。新目录列表使用 SQLite 分页，不扫描整个文件根目录。

上传先暂存，完整保存后发布；异步上传的 job ready 与目录 ready 在同一事务提交。会话删除事务先撤权，再在事务外删除文件。文件清理失败会保留 `delete_pending`，不会恢复访问。写入中的文件有 10 分钟保护租约，避免清理与仍在执行的写入互相覆盖；过期暂存和待清理记录通过下列有界命令恢复。

```powershell
Set-Location E:/TraeWorkStation/enterprise-rag-v2
python scripts/maintenance/chat_attachment_catalog.py backfill --dry-run --limit 100 --report .tmp-attachment-backfill.json
python scripts/maintenance/chat_attachment_catalog.py cleanup --dry-run --limit 100 --report .tmp-attachment-cleanup.json
```

确认目标数据库/附件根及报告后，将 `--dry-run` 改为 `--apply` 才执行写入。`backfill` 报告如有 `next_after`，下批使用 `--after` 继续。迁移/对账期间必须暂停附件上传与会话删除；不移动或自动删除隔离记录，不自动重新解析缺失清单，不复制索引。数据源数据库/文件系统不可用时不能跳过授权直接读磁盘。

该任务在 2026-09-08 执行时的本地状态快照中，schema 已升级到当时的 head `20260908_0037`；23 个旧附件已回填，复跑无新增，原有 81 个文件校验一致。其中 11 个早期附件没有分析清单，原文件仍可管理和下载；该历史状态不保证原会话可以使用后来新增的全文/定向分析能力。当前数据库 revision 见本文 0.1 与 5.4，不用这段历史记录判断当前 head。

开关 `FF_V2_CHAT_ATTACHMENT_CATALOG` 当前本地 `.env=true`、本地 YAML 镜像 true；示例和类型默认 false。依赖 SQLite、原附件能力、自有会话（以及原附件要求的聊天入口、QueryEnvelope、server session memory）。启动/重启 API 并刷新前端后读取新能力。关闭 flag 并重启会隐藏目录入口，恢复原会话操作入口；上传目录登记、撤权和清理仍保留。不可通过删除目录表回滚，非空表 downgrade 会被拒绝。

本轮仅做定向验证，未执行全量回归或全项目构建。实际用例、备份位置和原生浏览器预览说明见 [执行记录](E:/TraeWorkStation/enterprise-rag-v2/docs/plans/2026-09-08-task-4-chat-attachment-asset-catalog.md)、[目录合同](E:/TraeWorkStation/enterprise-rag-v2/docs/api/chat_attachment_catalog_v1.md) 与 [边界 ADR](E:/TraeWorkStation/enterprise-rag-v2/docs/decisions/2026-09-08-chat-attachment-asset-boundary-v1.md)。

## 2026-09-08：Query Routing 分批收敛（任务 5）

普通聊天继续只由 RoutePlanService 产出正式决策。有效 RoutePlan 不再额外调用旧 `decide_route`；澄清、拒绝和绑定失败保持原终态。GoalRoutingService 先准备语义候选，再经过原确定性裁决、Goal 构造和授权，不增加历史读取或模型调用。

`GoalExecutionResolver` 将已批准的 Goal 绑定为 `goal-execution-resolution.v1`：携带实际 goal_ids、target 以及原有请求、身份、scope、版本和时间边界。新入口按 target 调度既有服务；`doc/db/chat/business/hybrid` 继续作为旧 API、SSE 和日志投影。LegacyExecutionIntentAdapter 与新入口使用同一完整校验实现，不存在两套 grant 校验规则。附件、fixed-E0、sales/logistics primary 继续在同一个聊天入口使用原有 compiler/binding/失败守卫，不绕回该兼容族适配器。

LF 的五个指标含义及固定月报识别规则放在语义目录，query ID、查询执行方式和输出能力仍属于 Execution。授权服务使用既有 source policy 固定 profile/binding 版本；六个定向样例验证版本及来源保持一致。Execution 不能换源扩权或重新签发 grant，QR 不再依赖执行 query ID。

新增开关 `FF_V2_GOAL_EXECUTION_RESOLUTION_V1` 本地 `.env=true`、local YAML=true；类型、example env/YAML 默认 false。依赖 QueryEnvelope、GoalRouting、ScopeGrant、RoutePlan 及其原有记忆/pending/SQLite 条件。重启 API 后生效；本轮未重启现有服务。关闭该开关并重启只恢复旧投影接线，不关闭授权和原生附件/fixed-E0 路径，无数据库迁移。

无运行消费者的 V2 LoRA 配置和容器预留路由实例已清理。`/api/workspace/route` 仍保持认证与 DTO，属于兼容建议接口；普通聊天不以它为权威。旧类/冻结映射和 hybrid 仍有登记用途，具体退出条件见 [迁移 ADR](../decisions/2026-09-08-query-routing-consolidation-v1.md)。通用复合规划属于任务 6。

本任务完成 181 个去重定向 pytest 节点、改动文件 Ruff 和新增 TS 合同单文件检查；没有执行全量回归、真实模型/Oracle 验收或流量切换。详见 [任务 5 执行记录](../plans/2026-09-08-task-5-query-routing-consolidation.md)。

### 报告阅读结构：问题驱动候选（2026-09-08）

`sales_analysis_v1@2.6.0` 继续消费既有 ReportRenderModel。首条已验证叙事作为分析页主结论和导语，后续叙事说明含义；不重新计算或生成结论。封面不变，HTML/PDF/XLSX 继续同源。`packages/report-skills/report-generate-governed/` 保存问题驱动的填写规范和合成演示脚本；当前五页示例不是固定页数，也未在线注册 Skill。共享模板变更未执行服务重启或流量切换，详见 [问题驱动报告决定](../decisions/2026-09-08-report-analysis-first-layout.md)。

## 2026-09-08：固定阶段适配与真实执行进度（任务 6 部分实施）

知识问答 fixed-E0 的既有 `FiveLayerRuntime` 扩展点新增 LangGraph 适配器，容器按开关选择 Current/Graph。它复用原阶段调用、授权和版本化 patch 校验；工具仍由唯一 PlanExecutor 执行。`knowledge.answer-policy@1.1.0`、原选中 1–3 KB 模板和共享预算不变，固定请求不新增规划模型调用。附件全文和定向检索继续使用原生编排，未改成另一条图调度链。

三个入口均可通过请求字段 `execution_progress_version=execution-task-progress.v2` 协商进度。执行器在计划校验、授权和预算预留后通知真实步骤状态；Evidence/Analysis/Delivery 通知实际阶段；聊天消息显示可折叠步骤和当前处理阶段。工具全部完成后仍须核验答案，交付的完整/局限/拒绝/失败分别投影。普通旧客户端未协商时不发新事件，既有引用和答案传输保持原合同。

观察器只保存当前请求的最新安全快照，中间事件可合并，不存原文、Tool 参数或第二份引用。异步流关闭会取消并等待内部任务；已经进入同步线程的模型调用不能物理强杀，仍受原期限约束。前端取消/切会话/退出后拒绝迟到进度。无历史进度存储、checkpoint、跨进程续跑或断线自动重放。

`FF_V2_EXECUTION_LANGGRAPH_V1` 本地 `.env`/local YAML=true，依赖 fixed-E0 chat primary；关闭并重启恢复 Current。`FF_V2_EXECUTION_PROGRESS_SSE_V1` 本地同为 true，依赖知识问答、附件全文或定向检索任一原生入口；关闭并重启只恢复原事件。两者类型与 example env/YAML 默认 false，中文配置说明同步。**本轮未重启 API，前端也需更新资源/刷新；配置值不代表运行中的进程已重载。** 切换前处理在途请求，不能换运行器重跑；没有数据库迁移或索引重建。

模型动态规划、组合 Skill 合同、动态补充节点仍待业务样例落实，未创建动态开关。原 V1 delta 的一次补充和范围限制保持，不能把进度的 revision 字段理解为任意动态重规划已实现。替换/停用宏观适配只改既有 Runtime 工厂；停用观察机制不改变原执行、Evidence 或强制审计。

152 个去重后端定向用例、62 个前端用例、共享类型检查、Ruff 和单页合成浏览器检查通过；未全量回归、未真实模型端到端验收。详见 [执行记录](../reports/2026-09-08-task-6-execution-baseline.md)、[进度合同](../api/execution_task_progress_v2.md)、[边界 ADR](../decisions/2026-09-08-controlled-execution-planning-v1.md)。

同日启动环境修复：桌面脚本实际使用 `apps/api/.venv/Scripts/python.exe`，系统 Python 有依赖不代表这个 venv 可用。曾因缺少 LangGraph 导致 liveness 正常而 readiness=503；已在项目 venv 补齐声明版本与依赖，并完成 20 项定向复验，实际 API/前端均返回 200、启动流程 READY。以后新增依赖须在该解释器下安装并验证真实容器和 `/readyz`；不能用延长启动等待或跳过 readiness 代替修复。详情见上述执行记录末节。
