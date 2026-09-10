# enterprise-rag-v2 当前结构与数据流（Archify 审阅）

> 首次生成：2026-09-01；架构全景最后更新：2026-09-09。
> 依据：仓库当前代码、`system_operating_guide.md`、五层运行时 ADR 与现有接口/服务边界。
> 图中的“层”是运行时职责，不等同于 Python/Vue 的目录层级。
> 本次更新既有架构全景 JSON 和 HTML；查询时序图、知识库发布数据流图仍是 2026-09-01 版本。

## 一句话结论

当前项目的正确主干不是“多个互相竞争的 RAG/业务/报告流程”，而是一条统一运行时链路：

`Query Routing → Execution → Evidence → Analysis → Delivery`

文档检索、业务 SQL、描述性分析和未来工具都应该作为 Execution 的受控能力接入；认证、授权、数据范围、只读策略、审计和 Release 血缘是贯穿全链路的控制面。

## 三张图分别解决什么问题

1. [当前架构全景](./diagrams/enterprise-rag-v2-current.architecture.html)
   - 看系统有哪些主要责任模块。
   - 看前端、五层运行时、授权控制面、知识库、业务库和交付制品如何连接。
   - 适合做架构评审和新功能归属判断。

2. [智能对话查询数据流](./diagrams/chat-query-current.sequence.html)
   - 看一次用户问题从 `/api/chat` 进入后，身份、Goal、ScopeGrant、检索、证据、分析和 SSE 返回的先后顺序。
   - 适合排查“谁决定知识库”“谁能读业务数据”“引用在哪里生成”等问题。

3. [知识库文件到独立 Release](./diagrams/knowledge-base-release-current.dataflow.html)
   - 看上传或更新文件后，Revision、ContentVersion、画像、索引、Release、激活和查询快照如何变化。
   - 适合排查知识库串数据、文件更新不生效、画像过期和发布状态混乱。

## 2026-09-09 架构全景更新

原文件位置保持不变：[可编辑 JSON](./diagrams/enterprise-rag-v2-current.architecture.json)、[交互 HTML](./diagrams/enterprise-rag-v2-current.architecture.html)。全景包含 12 个主要节点、13 条关系、5 个引导视图，保留唯一五层运行时链。

| 更新点 | 当前实现与边界 | 核对依据 |
| --- | --- | --- |
| 交互工作台 | Vue 页面由浏览器或 Electron 开发壳承载；消费服务端交付模型与真实执行进度 | `apps/web/src`、`apps/desktop`、[执行进度契约](../api/execution_task_progress_v2.md) |
| 记忆与路由 | 普通对话只在 Query Routing 读取一次短期记忆；RoutePlanService 决策后，GoalExecutionResolver 绑定执行目标，不重新路由。长期记忆仅有 Proposed 边界文档，尚未接入运行时 | [系统运行指南](./system_operating_guide.md)、[记忆边界 ADR](../decisions/2026-09-08-long-term-memory-boundary-v1.md) |
| 固定计划执行 | 固定 E0 使用 LangGraph 适配层串联五层步骤；PlanExecutor 仍是唯一执行器，知识库固定计划支持 1–3 个已选目标。没有动态模型 Planner | [受控执行规划 ADR](../decisions/2026-09-08-controlled-execution-planning-v1.md)、`apps/api/app/infrastructure/orchestration/langgraph_five_layer_runtime.py` |
| 会话附件 | SQLite 保存目录元数据，文件与索引沿用现有存储。只汇总当前用户现存会话；删除会话同步撤销并清理附件。首版支持查找、预览、下载、删除，不跨会话复用。上传准备进度与问答执行进度分离 | [系统运行指南的任务 3、4 说明](./system_operating_guide.md) |
| 统一报表 | 标准报表走同一五层链；临时报表复用精确已验证分析闭包。Delivery 冻结 ReportSnapshotV4 和 HTML，PDF/XLSX/CSV 从同一渲染模型按需导出；兼容 V3 不因该图省略而消失 | [统一报表 ADR](../decisions/2026-09-08-unified-governed-reporting-v1.md)、`apps/api/app/application/container.py` |
| 周期触发 | ReportScheduleWorker/Coordinator 属于控制面；重新鉴权、检查数据就绪后提交服务端请求，路由做确定性校验，不读取对话记忆。请求内执行继续复用五层链，不建立第二个执行器 | `apps/api/app/application/report_schedule_coordinator.py`、`report_schedule_worker.py`、`apps/api/app/main.py` |

全景的箭头是主要运行时依赖与交付关系，不枚举附件 CRUD、管理接口或所有持久化读写。控制面到接入/路由的两条示意箭头也不意味着权限、隔离、审计仅在这两处生效。

本地 `.env` 定向核对：`FF_V2_EXECUTION_LANGGRAPH_V1`、`FF_V2_EXECUTION_PROGRESS_SSE_V1`、`FF_V2_GOAL_EXECUTION_RESOLUTION_V1`、`FF_V2_GOVERNED_STANDARD_REPORTS_V1`、`FF_V2_GOVERNED_REPORT_SCHEDULES_V1`、`FF_V2_GOVERNED_REPORT_NARRATIVES_V1` 均为 `true`；`FF_V2_GOVERNED_LOGISTICS_REPORTS_V1=false`。因此删除原图“受治理报告叙事仍关闭”的过时结论。物流已有实现，但本地开关保持关闭；这些值不是服务已加载配置或 Owner 已放量的证明。

本次只校验架构图，不运行应用全量回归，不修改业务代码、配置、数据库或服务进程。图反映 2026-09-09 工作区代码与配置，不能等同于某个已发布 Git 提交。

### 图表检查与交付凭据

- Archify `architecture` / `showcase`：**9/9**，composition **0 errors / 0 warnings**。
- 桌面包含性：1440×900、1600×1000、1920×1080、2048×1320 均无横向或纵向页面溢出。
- 人工查看 1440×900 与 2048×1320 的浅色、深色共 4 张截图：标签与节点无重叠，连线归属清楚，大屏主图与说明卡片分布均衡。`visual_review: passed`，`correction_rounds: 0`（指截图审阅后的修正次数）。
- 定向交互：5 个引导视图、附件节点搜索、聚焦及详情关闭通过；SVG 导出包含全部 12 个节点标签，XML 有效，无脚本和浏览器查看器控件；无页面脚本错误。
- [视觉自动检查与截图索引](./diagrams/enterprise-rag-v2-current.architecture.visual-check.json)、[截图对照页](./diagrams/enterprise-rag-v2-current.architecture.visual-check.html)、[交互检查记录](./diagrams/enterprise-rag-v2-current.architecture.interaction-check.json)。自动视觉凭据中的 `visualReview: pending` 按工具原样保留，人工结论单独记录在本页。

以下 SHA-256 来自同一次成功的 `deliver`，绑定此处检查过的源文件和 HTML：

```text
diagram_type: architecture
output: E:/TraeWorkStation/enterprise-rag-v2/docs/architecture/diagrams/enterprise-rag-v2-current.architecture.html
specification_sha256: 34741d256678e9b6007a0dfa37c5637e7678611f44b6a2211aad787e5c450481
artifact_sha256: 6291d61d6c10d338ba484245f13ccef6468da7fba664fb73b92ee1b751a50f65
validation: 9/9 showcase, 0 errors, 0 warnings
visual_review: passed
correction_rounds: 0
```

## 代码目录怎么理解

| 目录 | 主要作用 | 注意事项 |
| --- | --- | --- |
| `apps/web/src` | Vue 前端、页面、组件、状态与 SSE 消费 | 前端只渲染服务端交付模型，不重新推断权限、引用或业务结构 |
| `apps/api/app/api` | FastAPI 路由和认证后的接口入口 | 路由负责 DTO 与依赖，不应承载跨层业务编排 |
| `apps/api/app/application` | 当前主要应用编排与五层能力服务 | 目录名不是运行时层；需按 DTO/协议判断实际职责 |
| `apps/api/app/domain` | 领域对象、规则与协议 | 不应依赖具体数据库、向量库或前端实现 |
| `apps/api/app/infrastructure` | 数据库、模型、检索和外部提供方适配 | 只能通过协议被上层调用，不能反向控制主链 |
| `apps/api/app/schemas` | API、SSE 与内部边界 DTO | 契约变化必须同步 shared-types、前端类型和 SSE 解析器 |
| `packages/shared-types` | 前后端共享类型真值 | 防止同一字段在多处产生不同解释 |

## 一次智能对话实际怎么走

1. Vue 前端把问题提交给 `POST /api/chat`。
2. 接入层认证身份，服务端构造 `QueryEnvelope` 与 `RuntimeSnapshot`；不接受客户端角色作为可信授权依据。
3. Query Routing 只读取一次短期记忆，生成 `ContextPacket`，完成语义理解、确定性槽位、Goal 和请求范围闭合。
4. 授权服务把身份、能力、部门/资源/行列策略收敛为 `AuthorizedScopeGrant`。
5. Execution 根据 `RoutePlan` 及执行目标绑定调用固定计划中的文档检索、附件读取、参数化只读 SQL 或其他注册能力，重试不得扩大授权范围；固定 E0 的 LangGraph 适配层不替代 `PlanExecutor`。
6. 所有结果统一进入 Evidence，完成来源/Release 血缘、去重、冲突、覆盖度、充分性和唯一 `CitationCatalog`。
7. Analysis 只能基于证据形成事实、计算、推断与建议；无 Evidence ID 的关键结论必须删除或拒答。
8. Delivery 把已验证结果组织为 Chat、Artifact、Report 或 Export，并生成 `AnswerViewModel`。
9. API 通过 SSE 返回 `answer_delta` 和同一套 canonical citations；前端不做第二次引用映射。协商 `execution-task-progress.v2` 的已接入路径还返回 `task_progress`，工具完成不等于答案已验证完成。

## 文档问答里的知识库选择

当前正确逻辑是：

`用户/部门有效 QUERY Grant ∩ 已激活 KnowledgeBaseRelease → EligibleKnowledgeBaseSet → RetrievalTargets`

- 前端传入的知识库参数不能直接充当授权。
- 每个目标知识库在一次请求内最多执行一次。
- 多知识库结果用全局 RRF 合并，不能直接比较不同向量索引的原始余弦分数。
- 请求开始后冻结知识库、Release、文档修订和索引制品血缘，避免请求中途漂移。
- 画像语义 Top-N 路由目前保持关闭，因此画像不是当前线上授权或检索范围的替代品。

## 知识库是否真正独立

从当前架构契约看，知识库应当是独立的逻辑数据仓：

- 文件、不可变 Revision、ContentVersion、ProfileVersion、索引和 KnowledgeBaseRelease 都以 `kb_id` 为本地边界。
- 向量库可以共享物理 collection，但记录身份必须包含 `(collection, kb_id, record_id)`；物理复用不等于状态互通。
- 上传、更新、删除、重建、启停、发布、回滚和查询都必须携带 `kb_id`。
- 一个知识库的文件变化只能创建该知识库的新候选 manifest 和 Release，不能修改其他知识库的候选或活动指针。
- 只有 `active_release_id` 指向的 Release 才能参与新请求；`pending_activation` 不能被当作已经上线。

因此，真正需要持续回归的不是“是否共享一个 collection”，而是每条知识库本地读写路径是否遗漏 `kb_id`，以及是否存在绕过 `active_release_id` 直接读取候选制品的路径。

## 文件、画像和发布为什么必须绑定

正确绑定关系是：

`ContentVersion ID + manifest hash → ProfileVersion → Index Versions → KnowledgeBaseRelease`

- AI 可以根据候选文件生成画像草稿，但管理员确认的是一个精确候选版本。
- 管理员核查后只要文件再次变化，旧画像和 readiness 必须失效。
- DocumentIndexVersion 与 TableFactIndexVersion 必须从原始内容重新构建，不能复制旧派生索引。
- Release 构建成功只代表候选可发布；显式激活后才更新在线运行时真值。

## 当前架构中最重要的四条边界

1. **没有身份不执行**：未认证返回 401；有身份但无能力返回 403；不再回退到 `system/admin`。
2. **授权先于数据访问**：ScopeGrant 在 Execution 调用检索或 SQL 之前确定，模型输出不能扩大范围。
3. **证据是唯一引用真值**：引用身份从 Evidence 贯穿 Analysis、Delivery、SSE 和前端。
4. **候选与在线版本分离**：文件变化、画像和索引先进入候选链，只有显式激活的 Release 影响查询。

## 用这些图做后续检查

后续新增功能时，可以用全景图先回答三个问题：

1. 它属于五层中的哪一层，还是控制面/前端？
2. 它消费和输出的类型化契约是什么？
3. 关闭或失败时，是否仍能保持身份、ScopeGrant、Release 和 Citation 血缘？

若一个功能需要同时直接访问数据库、生成结论并排版前端，说明它跨越了现有边界，应先拆分或补 ADR，而不是再增加一条隐藏主链。
