# 企业智能助手 V2：技术交流版

整理日期：2026-11-09。适合向 Agent 开发者介绍设计、实现和当前边界，建议交流时长 25–40 分钟。

本版以 2026-11-09 工作区的源码和根配置为依据。仓库 HEAD 为 `266cb23b`，所读源码包含未提交实现。主要路径按页面、API、容器装配、业务执行和结果消费者串起来核对。本文的开发状态区分**源码已接线、根配置开启、依赖与授权满足、运行验收通过**。本次结论覆盖前两项，后两项需要目标实例和真实请求的证据。逐功能的源码索引已同步到运行手册。 [源码接线与开发状态](../architecture/system_operating_guide.md#2026-11-09-源码接线与开发状态)

## 1. 可以直接用于开场的项目介绍

我们开发的是企业知识与业务数据助手。用户通过对话访问已授权的知识库、上传文件、查询销售和物流数据，并按需要得到文字、表格或文件。管理员管理数据源、查询规则、知识发布、模型用途、技能、授权和运行质量。

技术核心是把模型的语义理解和工具选择，接到一个有明确权限、来源版本和交付边界的执行系统上。模型可以提出操作和分析候选，但不能自行决定数据权限、数据库查询范围或哪些内容已经得到验证。

可以把本项目介绍为**具有 Agentic Search 能力的企业助手，采用自研五层业务运行时**。在这个项目里，Agentic Search 描述系统如何理解任务、在授权内选择工具、根据实际结果推进，以及在证据不足时补读、澄清或交付已确认的部分。五层架构规定这些决定和动作由谁负责。LangChain 和 LangGraph 提供其中两处运行机制，分别用于普通流式对话的模型与工具循环，以及固定知识问答 E0 路径的状态推进。

这里将 Agentic Search 用作架构和能力描述。源码中的具体组件名是 `BoundedChatAgent`、`CurrentOrchestrationRuntime`、`PlanExecutor` 等。普通知识问答目前的取证路径和逐知识目标循环的配置边界见第 6 节。 [聊天入口](../../apps/api/app/api/chat.py) · [组件装配](../../apps/api/app/application/container.py)

## 2. 产品功能全景与实现入口

下表覆盖当前主要产品功能域，不把每个内部接口当成独立产品能力。

| 功能域       | 用户或管理员实际操作               | 主要实现方式                                     | 交流时要说清的边界                           |
| --------- | ------------------------ | ------------------------------------------ | ----------------------------------- |
| 工作台与智能对话  | 提问、继续历史话题、切换模型、查看执行进度    | Vue 会话页面、服务端历史、统一 Chat API、任务事件            | 页面显示运行中不等于任务已成功；历史显示与可再次作为模型输入的内容不同 |
| 企业知识库     | 上传、解析、分类、检查、发布、授权查询      | 解析器、结构化片段、索引、知识库画像、版本化发布及授权快照              | 上传成功不代表已发布或已有查询授权                   |
| 知识问答      | 按问题寻找资料并附来源              | 授权选库、表格事实/向量检索、多库融合、可选重排、证据与分析             | 资料不足、版本失效和权限不足应分别呈现                 |
| 聊天附件与个人附件 | 上传原件，在消息中看缩略图或文档摘录、打开预览、分析或继续问 | 两步上传处理、消息附件卡片、原件与解析版本、会话目录及分段取证 | 预览随格式变化，分析另查来源权限和外发许可 |
| 表格与办公任务   | 从资料制表、处理已有表格、按明确用途生成办公文件 | 普通 Agent 的受控表格工具，以及独立注册的 Office 能力         | 两条能力范围不同；不承诺任意格式、任意操作都已打通           |
| 销售数据库     | 查看批准指标、期间趋势，查询已开放明细      | 注册查询规则、固定参数化 SQL、来源绑定、业务 Evidence/Analysis | 只支持已登记口径，不能把自然语言理解等同任意 SQL          |
| 物流数据库     | 查看批准物流指标、按订单查询运单         | 只读查询、已验证订单集合依赖、独立授权                        | 无匹配、查询失败、没有权限是三个不同结果                |
| 外贸数据库     | 查看采购记录分组、候选采购方与离线观察      | 管理员读取预处理快照并校验哈希                            | 当前 API 不会在点击刷新时采集最新源站数据             |
| 报告导出      | 查看报告、预览并下载受支持格式          | 已核验结果/报告快照、HTML/PDF/XLSX/CSV 渲染器           | 一份聊天表格不自动等于正式报告或全量导出                |
| 定时报告与报告通知 | 预览并激活计划，查看生成和接收结果 | API 启动后台扫描，协调器检查到期和数据就绪，复用受管报告链，按接收者站内投递 | 标准报告及定时根配置均开启。运行依赖分析主链、后台 worker、活动计划和有效权限 |
| 全局通知      | 查看个人结果通知、管理员发布公告         | 独立通知控制面、账号隔离与已读状态                          | 公告和业务报告通知不同；打开报告仍重验权限               |
| 企业技能      | 导入/登记技能、检查、试跑、发布、授权      | 固定版本和内容哈希、注册适配器、不同技能发布规则                   | 导入说明文件不赋予脚本执行权；技能不是权限绕过入口           |
| 数据服务与平台配置 | 管理来源、查询目录、字典、字段/实体绑定     | 控制面注册、审批、版本化发布、运行消费者                       | 候选映射或配置发布不等于真实联动已通过                 |
| 模型与网络配置   | 配置服务和型号、探针、用途分配、发布       | 草稿/发布分离、模型适配器、凭据管理、目的地与用途绑定                | 连接探针只能证明对应连接行为，不能证明复杂任务质量           |
| 组织与权限     | 用户、角色、部门、资源授权、外发许可       | 能力权限、资源范围、授权版本和逐次检查                        | 超级管理员身份不自动代替所有资料外发许可                |
| 运行与质量     | 请求诊断、反馈、Bad Case、审计追踪    | request/trace、操作阶段、证据/核验记录、受控诊断导出          | 诊断展示已发生事实，不重新执行请求或自动修复答案            |

前端入口证据：[主路由](../../apps/web/src/router/index.ts)、[控制台路由](../../apps/web/src/modules/console/routes.ts)。后端路由装配：[main.py](../../apps/api/app/main.py)。

## 3. 技术栈与部署形态

| 部分 | 当前源码依据 | 在项目中的职责 |
|---|---|---|
| 前端 | Vue 3、TypeScript、Pinia、Vue Router、Vite、ECharts | 会话、管理控制台、业务看板、结构化结果与图表 |
| API | Python ≥3.11、FastAPI、Pydantic、AnyIO | HTTP/SSE、输入校验、异步任务边界与依赖装配 |
| 任务编排与取证 | 项目自身的 Query Routing、Goal 编译、PlanExecutor、Evidence、Analysis、Delivery | 确定任务目标和权限，安排工具与依赖，校验来源，决定交付 |
| 普通流式工具循环 | LangChain 1.0.0 的 `create_agent`，配合 LangGraph 1.0.4 与 SQLite checkpointer 3.0.0 | 承载模型消息、工具回执及运行检查点，执行项目定义的中间件和工具 |
| 固定知识问答 E0 | `CurrentFiveLayerRuntime` 或 `LangGraphFiveLayerRuntime` | 对符合 E0 条件的请求推进已定义的层间状态，沿用项目自己的节点、校验与工具调度 |
| 应用数据 | SQLAlchemy、Alembic，SQLite 持久化实现 | 账号、会话、发布配置、授权、任务等应用状态；不是所有原始业务数据的替代库 |
| 业务数据访问 | Oracle / MySQL 驱动、注册查询与只读执行器 | 读取已授权的业务来源和字段 |
| 文件处理 | DOCX/XLSX/PDF 等解析器，python-docx、openpyxl、PyMuPDF 等 | 原件读取、结构提取、表格与文件处理；可选 OCR 需实际依赖和配置 |
| 报告输出 | Jinja2、图表渲染、Playwright PDF 等 | 从已核验数据生成可预览和下载的产物 |
| 桌面入口 | Electron 开发壳 | 启动既有 FastAPI/Vite 并显示网页；目前不是完整生产安装包 |

依赖版本是仓库声明，不是本轮现场安装核对。源码：[API 依赖](../../apps/api/pyproject.toml)、[Web 依赖](../../apps/web/package.json)、[桌面说明](../../apps/desktop/README.md)。

## 4. 五层到底如何分工

```mermaid
flowchart TD
    U[用户问题、附件、会话] --> Q[Query Routing：理解与授权范围]
    Q --> X[Execution：计划、工具与执行]
    X --> E[Evidence：来源、版本、覆盖与缺口]
    E --> A[Analysis：候选、计算、核验与可交付判定]
    A --> D[Delivery：阅读顺序、展示块与产物呈现]
    D --> W[前端：正文、表格、引用、文件与状态]
    E -. 类型化缺口 .-> X
    A -. 经编排器补证或修订 .-> X
    C[贯穿控制：身份、授权、版本、审计、取消、预算] --- Q
    C --- X
    C --- E
    C --- A
    C --- D
```

图中的反馈表示设计允许经编排器把已识别的缺口转成下一步动作。运行中的实际动作取决于具体路径，有些只允许特定故障恢复，有些允许同一附件补读，有些直接交付部分结果。Evidence 和 Analysis 将反馈交回编排器，由 Execution 执行获准的取证动作。

| 层 | 接收什么、产生什么 | 为什么这样拆 |
|---|---|---|
| Query Routing | 用户原话与一次服务端上下文 → 类型化目标、槽位、澄清、RoutePlan | 将“用户要什么”和“能访问什么”固定下来，后续不各自重新理解和读取记忆 |
| Execution | 原计划与授权 → 工具结果、来源及执行状态 | 统一工具调度、依赖、超时、取消和重试；模型没有直接数据库权限 |
| Evidence | 异构结果 → 统一证据、引用、版本、覆盖和缺口 | 防止丢失来源、把空结果误作失败或把旧资料当新资料 |
| Analysis | 获准证据 → 候选事实/计算/推断/建议及核验结果 | 决定内容是否有依据，区分“已经回应”与“答案是否确定” |
| Delivery | 已核验结果 → 展示计划、视图、格式与交付状态 | 排版不再创造事实；前端不用从任意自然语言猜业务结构 |

关键传递概念：`QueryEnvelope → RoutePlan → ExecutionPlan → ToolResult → EvidenceBundle → VerifiedAnalysis → DeliveryPlan / AnswerViewModel`。具体接口有多个历史版本，应按调用链核对，不能假定所有分支均使用一个同名 DTO。

架构权威：[五层 ADR](../decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md)。

### 4.1 同一个聊天入口里的实际运行分支

```mermaid
flowchart TD
    H["POST /api/chat"] --> B{"符合普通流式 Agent 的入口条件"}
    B -->|"符合"| R["BoundedChatAgent<br/>模型选择注册工具，读取工具回执"]
    B -->|"其他入口或明确路由"| G["原受管聊天运行时"]
    R -->|"附件分段读取与候选提交"| F["附件 Evidence / Analysis"]
    R -->|"知识委派或完整请求委派"| G
    G -->|"按已形成的路由计划"| P{"选用受管能力"}
    P -->|"多目标请求"| M["Goal 编译与 PlanExecutor<br/>按依赖执行注册工具"]
    P -->|"固定知识问答 E0"| S["五层状态运行器<br/>按配置使用 LangGraph StateGraph"]
    P -->|"文档知识问答主链"| K["授权检索与 DocumentRagPrimaryRuntime"]
    M --> E["各路径按自己的合同组织证据并核验"]
    S --> E
    K --> E
    F --> E
    E --> D["Delivery 和客户端呈现"]
```

图展示调度关系。权限、来源版本和证据合同贯穿每条路径。普通流式入口的 Agent 包装受配置及请求条件控制，显式技能与部分澄清续接进入原入口，已识别的逐单牌号也有直达原路径的处理。框架选择发生在这些明确的接线点上。 [HTTP 入口与分派](../../apps/api/app/api/chat.py:133) · [聊天运行分支](../../apps/api/app/application/chat_service.py)

两处 LangGraph 接线的状态粒度不同。聊天工具循环把消息和工具反馈写入 `AsyncSqliteSaver`。E0 的 `StateGraph` 按项目的 `next_action` 推进请求内状态，图编译时关闭 checkpointer。两处都调用项目定义的运行逻辑。多目标请求另由 `CurrentOrchestrationRuntime` 接收路由交接、编译并调用 `PlanExecutor`，调度、依赖、预算和恢复策略由项目代码实现。 [工具循环](../../apps/api/app/application/bounded_chat_agent.py:1137) · [E0 图适配器](../../apps/api/app/infrastructure/orchestration/langgraph_five_layer_runtime.py:29) · [多目标运行时](../../apps/api/app/application/current_orchestration_runtime.py:128)

### 4.2 一次请求的状态分别存在哪里

| 状态 | 谁写入，谁消费 | 恢复时的约束 |
|---|---|---|
| 会话消息及本轮上下文 | 服务端记忆准备逻辑调用 `begin_turn`。会话消息服务记录消息及结构化结果，路由消费本轮上下文 | 用当前账号、会话与消息版本对齐本轮，历史展示和本轮模型输入按各自规则读取 |
| Agent 模型与工具状态 | 普通 Agent 图写每个任务的 SQLite checkpoint，宿主保存运行状态与工具执行记录 | 恢复受原任务、会话版本、当前授权、原件及产物版本约束。已执行动作有重放判断 |
| 任务事件与浏览器状态 | 宿主追加运行事件，观察 API 提供事件序号。前端按会话管理运行状态，可恢复正在观察的任务 | `task_progress`、已核验内容与完成状态分别消费。当前日志存储适用单进程 |
| 等待补充的信息 | 路由层持久化 pending task，前端取得等待状态与恢复凭据 | 恢复的是具体未完成目标，和恢复模型图属于两种不同的路径 |
| 最终回答与产物 | Delivery 产生视图和登记文件，消息历史与任务文件接口消费相应记录 | 下载重新核对访问权及文件摘要，产物与原 run、会话和来源绑定 |

代码入口。 [记忆准备](../../apps/api/app/application/server_memory_service.py:82) · [运行与事件](../../apps/api/app/application/bounded_agent_online.py:99) · [运行持久化](../../apps/api/app/infrastructure/storage/bounded_agent_runs.py) · [会话状态](../../apps/api/app/api/sessions.py:619) · [前端恢复](../../apps/web/src/stores/dialogue.ts)

### 4.3 项目自己的 Agent 运行机制

前面的技术栈表回答了用了什么依赖。这一节从调用方出发，说明项目实现了哪些运行行为，以及对应的入口和启用条件。机制相似可以用来做技术对照，来源归属以有明确记录的借鉴或直接接入为准。

| 机制 | 实现和实际接线 | 当前范围 |
|---|---|---|
| **动态分析 Step Loop** | Execution 节点在满足开关与请求条件时进入 `DynamicAnalysisExecutionLoopV1`。规划器读取已完成步骤的安全观察和剩余预算，提出下一步。宿主验证计划，再用现有工具调度器执行。 [Execution 入口](../../apps/api/app/application/governed_analytics_five_layer_nodes_v4.py:127) · [循环](../../apps/api/app/application/dynamic_analysis_execution_loop.py:56) | 受控业务分析已有接线，`FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1=false`。普通附件走聊天工具循环。 |
| **工具上下文按用途投影** | 发模型请求前调用 `project_tool_context`。修订模式下，较早的附件读取结果可换成引用回执。超出输入预算时，还能压缩更早且成对完成的工具调用和结果，保留最新观察。完整图检查点保留，模型可按 `call_id` 恢复归档观察。 [模型适配](../../apps/api/app/infrastructure/llm/bounded_agent_model.py:72) · [投影与恢复](../../apps/api/app/domain/agent_run/context_retention.py) | 已接入普通流式 Agent。下一步可用实测找仍重复发送的正文或回执。 |
| **工具重放与无进展控制** | 工具中间件比较调用签名和宿主记录的实际进展。等价调用可复用旧回执，反复复用无进展时停止。已成功的写操作按同一机制处理重放。 [工具中间件](../../apps/api/app/application/bounded_chat_agent.py:951) · [重放判定](../../apps/api/app/domain/agent_run/context_retention.py:220) | 普通 Agent 已接线。检查点恢复、实时观察和业务动作重放分别处理。 |
| **附件缺项驱动补读与修订** | 复核结果标出缺失的用户要求、被拒的候选或表格行，以及允许读取的附件。宿主把反馈送回同一 Agent 图。补读需要具体范围及缺口说明，修订按候选或行定位，合并后再次核验。 [复核结果](../../apps/api/app/application/attachment_draft_review.py:27) · [修订补读限制](../../apps/api/app/application/bounded_chat_agent.py:989) · [反馈接续](../../apps/api/app/application/bounded_chat_agent.py:1264) | 已接线。现阶段重点是实际命中缺项后的正确率、最终覆盖及核验成本。 |
| **证据核验与任务覆盖分开** | Claim 核验区分精确摘录、标量、计算和需语义判断的内容。附件需求覆盖另记该要求是否有实质回应、事实是否能确定，以及支持该回应的候选是否还留在最终结果中。 [事实核验](../../apps/api/app/application/claim_verifier_v2.py:543) · [需求覆盖](../../apps/api/app/domain/agent_run/attachment_request_coverage.py:78) | 允许表达“已经回应，但资料无法确认”。模型语义判断仍需用真实样本检验。 |
| **跨工具结果依赖** | Goal 编译器把批准的结果关系及其内容摘要绑定到计划。调度器等前置节点结束后，再按节点和类型验证结果引用。比如物流工具消费获准的订单集合。 [依赖编译](../../apps/api/app/application/multi_goal_execution_plan_compiler.py:165) · [依赖调度](../../apps/api/app/application/plan_executor.py:624) | Goal 结果绑定根配置开启。通用关联管理独立受开关约束，当前根配置关闭。 |
| **核验完成后逐段交付** | 附件主分析装配已核验段落消费者，Analysis 可交付的段落走 `verified_section`。最终视图的展示分块另走 `delivery_chunk`。 [附件分析接线](../../apps/api/app/application/attachment_full_text_primary_runtime.py:152) · [已核验段落消费者](../../apps/api/app/application/verified_section_delivery.py:104) | 两种事件开关已开启，实际输出取决于执行分支、协议及内容是否通过。 |
| **DSH Office 直接集成** | Office 专用路径选择 `DshOfficeExecutor`。容器按固定版本运行，worker 调用 `DeepSeekHarness.run`。模型调用由宿主侧接入受管模型。 [Office 入口](../../apps/api/app/application/office_skill_chat.py:399) · [容器执行](../../apps/api/app/infrastructure/office_dsh_executor.py:449) · [DSH 调用](../../scripts/skills_v1_dsh_agent_worker.py:568) | Office 根配置开启，仍需技能版本、授权和运行资源。它是注册办公能力的执行实现。 |

以附件分析为例，实际的反馈链是 `读取片段 → 提交候选 → 事实和覆盖核验 → 将缺项及证据定位回传原图 → 局部补读或修订 → 合并复核 → 交付`。后续优化应先用同条件基线确认哪一步仍产生重复输入、错误判断或遗漏，再修对应的接缝。

## 5. 模型怎样调用工具

普通流式 Agent 的实现位置是 `bounded_chat_agent.py`。它用 `create_agent` 注册工具，配合 `AsyncSqliteSaver` 保存检查点，模型经过项目自己的 `BoundedAgentModel` 和受管模型传输层调用供应商。

一次典型循环如下：

1. 宿主准备本次问题、已验证上下文和可用工具声明。
2. 模型返回工具名、调用 ID 和参数，而非自己执行 Python/SQL。
3. 宿主校验完整协议、工具参数、当前身份、来源版本、许可、取消状态等。
4. 合法调用进入注册工具；工具返回读取结果、结果引用、状态或可纠正错误。
5. 结果作为对应 ToolMessage 回到原循环，模型决定补读、提交候选或委派。
6. 提交候选后进入已有核验和交付路径。“提交成功”不等于“最终回答成功”。

现有工具包含附件读取、历史已交付表格读取、摘录写 Excel、分析候选提交、表格修订、固定月度查询、企业知识查询、恢复旧工具观察、委派原 runtime。工具是否真正可用仍受本轮来源与配置约束。

当前模型适配器调用 `complete_tool_turn`，并设置 `parallel_tool_calls=False`。这条工具回合接收完整回包后执行，不是 Pi 式增量接收工具参数的实现。但网页进度可以独立通过任务事件实时更新。供应商工具流、工具执行并发、已核验正文流是三个不同问题。

现有实现没有必要靠固定“三次模型调用”结束所有任务；还存在取消、版本失效、供应商超时、无进展及重复动作约束。运行记录继续计量调用。恢复检查点不等于重新获得授权，也不应重复已发生的写文件动作。

源码：[主循环](../../apps/api/app/application/bounded_chat_agent.py)、[模型适配](../../apps/api/app/infrastructure/llm/bounded_agent_model.py)、[工具与运行合同](../api/bounded_chat_agent_v1.md)。

## 6. 知识库问答如何实现

知识入库与用户问答是两个阶段。

**入库阶段**：保存原件与元数据，按格式解析文本、段落和表格，必要时采用已配置 OCR；生成片段、表格事实和相应索引；通过知识库画像、检查与发布流程形成可运行版本。发布、索引就绪、分类和查询授权都影响可检索性。

**问答阶段**：从当前用户获准且可运行的知识库中确定目标，固定请求所用版本；检索表格事实和文本，按能力采用向量检索、跨库融合和可选重排；保留来源位置并形成 Evidence；Analysis 根据证据回答；Delivery 和前端保留同一引用身份。

检索源码明确包含 table-fact-first / vector-fallback、可选重排和多库处理。不能只因为系统是 RAG 就宣称已使用某个独立向量数据库或所有热门检索组件。

### 6.1 系统在哪些地方会根据结果采取下一步

| 机制 | 由谁决策 | 当前源码与根配置 |
|---|---|---|
| 目标拆解和工具依赖 | 项目的 Query Routing 形成目标，编译器和调度器消费原目标及已授权输入 | 多目标入口、执行和结果绑定配置为 true。后续节点按合同消费前置结果，例如订单集合或明确绑定的文档选择 |
| 检索失败后的受控恢复 | `PlanExecutor` 检查错误类型、剩余预算和恢复策略 | Goal feedback 和 adaptive recovery 配置为 true。调度先保留初始调用预算，有余量才允许一次恢复。合格的知识搜索失败可切换到逐资源串行读取 |
| 同一附件定位和补读 | 外层 Agent 根据实际读到的片段和覆盖状态选择后续工具 | 普通流式 Agent 配置为 true。已有分页和指定片段读取，分析修订受原文件、范围和核验合同约束 |
| 模型逐个执行原计划的知识目标 | 外层 Agent 选择已有 `goal_ids`，宿主返回已核验引用、缺口和待执行目标 | 代码已实现，`FF_V2_BOUNDED_GOAL_SELECTION_V1=false`。开启时仍需原计划和权限，禁止通过更换 query 或 gap 扩展、改写或重复已处理的目标 |
| 证据不全时交付可确认部分 | Evidence 评估覆盖，Analysis 核验事实与需求覆盖，Delivery 明示部分结果 | 普通知识问答的部分事实交付配置为 true。能否交付取决于具体路径、准入、证据和 Analysis 指令 |

配置为 true 表示从当前根配置启动并满足前置条件时会启用相应分支。运行进程是否加载此配置及工作区代码，本次未核对。 [Goal 调度与恢复](../../apps/api/app/application/plan_executor.py:658) · [知识工具](../../apps/api/app/application/goal_knowledge_search_tool.py:416) · [目标选择合同](../api/goal_selection_v1.md)

以“某项制度规定几天，以及怎样申请”为例。在目标选择关闭的配置下，外层 Agent 首次调用企业知识工具且尚无局部结果时，会委派完整原请求。原运行时负责确认目标和授权版本、执行知识检索，再由 Evidence 和 Analysis 检查资料是否覆盖天数和申请流程。如果只查到有依据的天数，且该路径允许部分交付，可以给出天数并说明流程缺口。如果外层已有局部操作或能力结果，关闭状态下会保留已有结果并标明限制，避免重放整份请求。 [关闭分支与完整委派](../../apps/api/app/application/bounded_chat_agent.py:721) · [Goal 交付路径](../../apps/api/app/application/chat_service.py:1225)

因此，技术交流可以用 Agentic Search 概括按任务选路、调用工具并根据结果推进的架构。若对方问的是“知识模型是否已经可以默认根据每轮检索内容自由改写查询并持续搜索”，需要按上表说明具体能力。当前普通知识链以授权计划执行为主，故障恢复、已知范围补读与模型逐目标检索分别有各自的实现和启用条件。

关键防错：表头和数据行要对应；重排分数与原检索分数不能混用；跨库资料不能在融合中丢权限与版本；“没有结果”“读取失败”“无权读取”不能合并成一句未找到。

源码：[解析目录](../../apps/api/app/domain/ingestion/parsers)、[检索服务](../../apps/api/app/application/retrieval_service.py)、[知识发布 API](../../apps/api/app/api/knowledge_base_releases.py)。

## 7. 上传文件以后发生什么

**上传、消息展示与读取**。页面先保存原件，再按原件引用启动处理。发出消息后，`MessageBubble` 按附件引用渲染 `MessageAttachments`。卡片进入视野才请求预览，图片显示缩略图，支持的文档显示解析文本摘录。分析读取独立走会话附件及解析 manifest，按实际片段分页或定位补读，记录覆盖并校验原件和解析版本。 [原件及任务 API](../../apps/api/app/api/chat_attachment_originals.py:102) · [消息附件卡片](../../apps/web/src/components/dialogue/MessageAttachments.vue) · [会话附件读取](../../apps/api/app/api/bounded_agent.py:74)

**根据用户目的组织候选**：用户只上传不提要求时，源码设计是保留文件状态并提示用途，而非自动发送固定报告请求。总结、回答某个问题、制表、筛选和写正文分别尊重当次要求；候选栏目是可选组织元素，不是每份文件必填的报告模板。

**核验与修订**：候选事实绑定实际读到的来源；计算、推断、建议采用相应语义。核验拒绝和协议错误应给出不同反馈。可以定位的内容问题进入既有修订或同源补读；技术失败不能被当成允许自由改写事实。

**持续交付**。当前配置同时开启已核验片段与视图分块，实际发送取决于协议与执行分支。`verified_section` 传递分析期间可交付的核验片段，`delivery_chunk` 传送已组装视图的展示块，`answer_view` 给出最终结构化结果。执行进度另走 `task_progress`。前端解析器校验事件次序，按任务与会话消费 `agent_files`。因此技术汇报应分别讨论模型工具回包、任务事件、分析中间交付和最终视图。 [API 流接线](../../apps/api/app/api/chat.py:853) · [视图发送](../../apps/api/app/application/delivery_view_stream_v1.py) · [事件解析](../../apps/web/src/utils/sseParser.ts)

**多轮表格**：后续需要基于已交付工作簿操作时，服务端重新读取实际文件并校验哈希、行列及来源。不能只凭聊天中一句“已生成表格”当作文件输入。

**Office 路径**：明确的办公技能通过注册能力接入 Execution；已有 DSH 适配实现，确定性解析、转换、重算、预览等作为工具使用。实际支持范围由适配器、版本、试跑与授权决定，普通聊天表格工具不等于完整 Office 环境。

源码中有事实、需求覆盖和修订的处理路径。它们能约束协议、来源与可交付条件。当前工作区在真实文档上的语义准确性、完整性，以及“分析 → 制表 → 筛选或补列 → 据表成文”连续完成的情况，本轮没有进行运行验收。

源码入口。 [附件主分析](../../apps/api/app/application/attachment_full_text_analysis.py) · [草稿复核](../../apps/api/app/application/attachment_draft_review.py) · [历史表格复用](../../apps/api/app/api/bounded_agent.py:88) · [DSH Office 适配](../../apps/api/app/application/office_skill_chat.py:399)

## 8. 销售、物流、产品关联如何运行

业务查询采用批准的规则和固定参数化 SQL。模型帮助理解对象、期间和目的；实际来源、字段、行范围和只读执行由服务器控制，不让模型自行生成任意 SQL 执行。

“先查客户订单，再查这些订单的运单”是真依赖：先执行销售节点，把已验证订单集合和来源证明传给物流节点。两个独立总数查询并不等价于这种关联。无匹配保留主订单，空前置集合可跳过后续，失败必须说明未核实。

**看板与对话入口**。销售、物流页面共用 `SalesBiView`，从可用规则接口读取当前授权，提交规则和时间条件。查询 API 核对规则定义，冻结请求运行快照，调用受控数据服务，返回前重查授权和规则修订。对话中的月度工具与多目标明细则使用对应的能力入口。 [看板](../../apps/web/src/views/SalesBiView.vue) · [结构化查询](../../apps/api/app/api/data_platform.py:180) · [受控查询](../../apps/api/app/application/controlled_data_query_service.py)

**受保护明细**。固定目录分别注册客户订单、运单和牌号。源码的分页大小是 100，运单查询每批绑定订单的上限是 16。来源与规则两项授权都必须来自受保护的超级管理员角色。司机联系方式走单独的私有 HTTP 响应，按当前运单、会话、授权和来源复查并审计。 [目录与分页](../../apps/api/app/domain/db/lf_order_detail.py:11) · [规则保护](../../apps/api/app/application/data_query_rule_service.py:15) · [司机联系方式](../../apps/api/app/api/data_platform.py:116)

**产品联动与通用关联**。本机根配置开启产品联动，关闭通用关联。容器默认读受控配置中的产品知识绑定，通用关联启用后才切换到已发布实体注册和关联解析器。依赖式知识查询会精确匹配上游牌号，并检查对应知识库属于该 Goal 的授权范围。关联管理已有文档预览、发现、校验、草稿及发布接线。实际能关联哪些资料取决于当前发布、映射和资料权限。 [产品装配](../../apps/api/app/application/container.py:1813) · [依赖取证](../../apps/api/app/application/goal_knowledge_search_tool.py:416) · [关联 API](../../apps/api/app/api/entity_registry.py:96)

当前根配置可见 Agent、逐单查询、续接和产品联动开关为 true，知识子目标选择开关为 false。这只证明配置文件内容，不证明进程已加载或每个对象都有有效映射。

附件和物流并列时，聊天路径可先输出附件摘要。缺订单号时返回待补状态，页面恢复会话后读取待补任务，用户补号继续查询。该分支分别消费附件视图与物流结果。 [混合交付](../../apps/api/app/application/chat_service.py:2499) · [待补恢复](../../apps/api/app/api/sessions.py:619)

## 9. 外贸、报告、技能与管理面

**外贸**。页面“刷新快照”重新请求快照 GET。服务端读取当前版本指针，核对载荷大小、SHA-256 与快照版本，并复查权限和审计。离线预处理脚本已有按版本复用。浏览器刷新仍停在读取阶段，源码未把源站采集或离线生成接到这个按钮。 [刷新入口](../../apps/web/src/views/ForeignTradeView.vue:66) · [快照 API](../../apps/api/app/api/foreign_trade.py) · [离线版本复用](../../scripts/foreign_trade/preprocess.py:190)

**报告和定时执行**。手动报告有生成、预览、导出、任务状态与按请求找回。定时计划可预览、激活、暂停、恢复及查看运行。正式 API 入口允许启动后台 worker，在标准报告和定时开关开启且容器依赖齐备时，worker 每 60 秒扫描到期计划。协调器重验权限和数据就绪，调用受管报告运行时，生成后走接收者站内投递。两者分别留状态。当前根配置同时开启标准报告和定时报告。 [报告 API](../../apps/api/app/api/reports.py) · [后台启动](../../apps/api/app/main.py:89) · [调度器装配](../../apps/api/app/application/container.py:2739) · [站内投递](../../apps/api/app/application/report_in_app_delivery.py:47)

**技能**：技能包是可发布的能力入口或指令资源，工具是实际执行动作，权限由控制面决定。文本指令技能与 Office 技能的发布门槛不同；固定 commit/hash 和适配器不能被 `latest` 或任意上传脚本替代。[技能合同](../api/managed_skills_v1.md)

**模型与外发**。模型管理提供连接草稿、探针、目录、校验、发布与回滚。会话绑定选择本轮模型和网络模式，模型请求解析已发布用途及接收服务。附件预授权匹配当前可读的原件及规则限定用途，文件解析和发给模型分别受检查。业务明细和经过批准的汇总投影走各自的发送规则。 [模型管理](../../apps/api/app/api/model_access.py) · [会话绑定](../../apps/api/app/api/sessions.py:409) · [外发判定](../../apps/api/app/domain/network_policy/policy.py)

**运行治理**：请求诊断聚合问题、执行步骤、证据和核验；质量反馈与 Bad Case 形成受控改进输入。自动收集不自动变成训练真值，冻结评测不得随实现结果改答案。

## 10. 一次请求中，哪些信息必须持续保留

| 信息 | 用途 | 丢失后的典型错误 |
|---|---|---|
| 原始要求与子目标 | 判定是否答全 | 写了很多内容，却漏掉用户要的结论或表格 |
| request / trace / run / session 绑定 | 关联过程、历史、恢复与交付 | 将别的任务进度或结果显示到当前消息 |
| 当前身份、授权范围与版本 | 保证读取和交付合法 | 撤权后仍下载；工具重试扩大范围 |
| source / revision / hash / locator | 核对来源与实际读到的内容 | 把旧文件或标题预览当本次全文 |
| 工具结果及依赖引用 | 决定下一步使用什么 | 不用上游实际订单，改查整月物流 |
| 候选 ID 与证据 ID | 定位事实及修订 | 修掉一处却改变其它已通过内容 |
| 完成度与信息确定性 | 区分答复完成和事实未知 | “无法确认当前状态”被当成已确认当前状态 |
| 已交付块与产物身份 | 实时、刷新、复制和下载一致 | 实时有内容，历史缺段；链接指向另一轮文件 |

这张表是项目与技术同行最值得逐项讨论的接缝。框架只提供循环和状态设施，业务正确性取决于这些信息是否在真实路径中被保留并消费。

## 11. 当前成熟度与讨论重点

项目已有业务应用的完整横向结构：用户入口、模型接入、知识与业务能力、办公扩展、授权、发布和诊断。它不是只有聊天框的演示；但功能域广不等于所有能力都已通过统一生产验收。

建议把技术交流收束为四个可检验问题：

1. **正确性**：如何降低事实扩写误放行、建议误拒；独立证据和业务对照怎样进入验收，而不是让生成模型自行证明正确。
2. **完整性**：原要求、子目标、候选、核验与最终交付能否一一追踪；部分完成、未知和技术失败是否分开。
3. **效率**：分别测首个真实进度、首次已核验内容、总完成时间、模型调用和输入/输出 token；拆分主循环、重复上下文、核验与修订成本后再优化。
4. **通用性**：受批准的结果依赖和资料范围能否复用到同类新任务，避免每个问法增加固定工作流；同时保持现有五层和权限边界。

不要承诺零幻觉、无限自主执行、任意文件操作或所有数据实时同步。也不宜在没有同输入对照的情况下，仅凭框架名字或总耗时决定整体换框架。

## 12. 给技术同行的快速阅读顺序

1. [五层架构 ADR](../decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md)：先理解责任和不可绕过边界。
2. 看当前主请求怎样进入模型与工具循环、委派或直达原运行时。 [Chat 入口](../../apps/api/app/api/chat.py) · [普通 Agent](../../apps/api/app/application/bounded_chat_agent.py)
3. 对照多目标调度、固定知识问答状态图与底层检索各自负责的部分。 [计划执行器](../../apps/api/app/application/plan_executor.py) · [E0 图适配器](../../apps/api/app/infrastructure/orchestration/langgraph_five_layer_runtime.py) · [检索服务](../../apps/api/app/application/retrieval_service.py)
4. [附件 Analysis](../../apps/api/app/application/attachment_full_text_analysis.py)与[Delivery](../../apps/api/app/application/attachment_full_text_delivery.py)：看候选到交付的接缝。
5. [前端视图渲染](../../apps/web/src/components/delivery/AnswerViewRenderer.vue)与[事件解析](../../apps/web/src/utils/sseParser.ts)：看协议如何到达实时页面。
6. [系统运行手册](../architecture/system_operating_guide.md)和对应日期的验收记录：逐项区分源码、配置、加载与用户结果。

本次仅整理技术材料，没有更改应用、调用模型、查询业务数据或运行发布验收。未逐函数审计全仓，也未证明当前实例与所读工作区完全一致。
