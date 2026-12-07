# ReAct 视角的系统设计审查

日期：2026-11-05（北京时间）。状态：链路审查、受控复现和相关回归完成；生产修复与真实业务验收未执行。

**核心结论：系统已具备不少受治理的执行、补证、核验与交付能力，但普通聊天的外层 Agent 没有完整承接这些能力的输入、反馈和完成条件。切换能力时会丢失结果，最终回答规则也因分支而异。这是当前复杂任务表现不稳定的重要结构原因。**

本轮确认五项应优先修复的正确性/可用性问题；另记录四项结构风险、一项知识库运行状态问题、一项能力兼容边界和一项验收缺口。不建议为此重建编排体系。

## 1. 审查范围与证据边界

覆盖普通聊天和显式技能、请求与历史、工具循环、RAG、附件、业务查询、数据分析、报表、Evidence/Analysis/Delivery、权限、取消恢复、上下文及运行资产。沿真实调用方检查，源码目录不等于运行分层。

- 当前分支 `codex/enterprise-rag-v2-snapshot-20261026`；开工时已有 244 项已跟踪变更、未跟踪成果和多个 worktree。本轮保留它们。
- 只新增本报告目录中的文档、证据及复现脚本；未修改生产源码、配置、权限、数据库、索引和历史结果，未进行 Git 变更、服务重启、发布或切流。
- 四项探针使用真实 `create_agent` 图和合成提供方，另检查实际任务列表函数及传输 DTO。它们证明系统接受什么行为，不能证明真实模型出现这些行为的频率。
- 使用已有只读管理接口读取 7 个知识库的目录元数据，没有读取企业文档正文或业务行。
- DSH 仅检查当前安装包，没有启动、读取凭据或运行真实任务。
- 本轮真实模型请求和业务数据库查询均为 **0**；不复用上一轮已关闭的外发窗口。
- 收尾核对探针记录的 8 个核心源码 SHA256，与取证时一致。

证据标签：**受控复现**＝实际代码、合成依赖；**源码/合同**＝调用路径及实现分析；**运行元数据**＝管理 API 返回；**待真实验证**＝没有本轮线上任务证据。

## 2. ReAct 对本项目的启示

ReAct 让行动取得的观察参与下一步决策；长任务可采用稀疏推理。论文也记录了重复行动、无信息检索和推理错误。CoT-SC/ReAct 两种切换顺序的效果随基准而变，不能推出企业系统应采用固定先后顺序。[ReAct 原论文，第 2–4 节及附录](https://arxiv.org/html/2210.03629v3)

Self-consistency 通过多次生成比较答案一致性；一致性本身不验证企业事实或授权。[Self-Consistency 原论文](https://arxiv.org/abs/2203.11171)

本项目应根据**缺少什么信息、现有证据支持什么、用户要求哪些交付**选择下一步，复用现有请求计划和 AnalysisDirective：

| 任务例子 | 合理执行方式 | 完成依据 |
| --- | --- | --- |
| 解释同比怎么计算 | 直接解释，无需查企业数据库 | 不冒充企业实际指标，覆盖问题 |
| 某订单实际发货了吗 | 确定性槽位、授权、查询，然后回答 | 获准的订单证据支持结论 |
| 依据制度判断某做法 | 先读适用条款，再分析；有缺口时定向补读 | 条款、适用范围、事实与判断可追溯 |
| 比较销售变化，结合政策解释，给 Excel | 按依赖查询/检索，汇合核验，再交付正文和文件 | 每项要求均有结果或明确限制，文件实际存在 |
| 材料不足，先告诉我还差什么 | 明确缺口；在已有权限内补证或提问 | 不用模型常识补造公司事实 |

这些是验收情景，不新增五套固定分支。继续按已明确的选择：**先整理单次决策、按需工具和反馈接续，CoT-SC 留作按需实验。** 对用户展示行动计划、证据与判断依据，不要求展示模型内部思维链。

## 3. 实际接线与覆盖矩阵

普通流式请求、无显式技能且开关开启时，由 [chat.py:139](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/chat.py:139) 提交任务，在 [chat.py:773](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/chat.py:773) 包装原聊天执行器。外层取得 QueryEnvelope，但原执行器的完整路由/分析逻辑需要进入委托分支才会运行。

```mermaid
flowchart TD
  U[用户请求与历史] --> Q[请求上下文与授权]
  Q --> B[普通流式聊天：外层 Agent]
  Q --> O[显式技能或兼容入口]
  B --> F[无工具：模型最终文本直接输出]
  B --> M[月度查询：既有受管查询]
  M --> T[适配器仅保留表格数据]
  T --> BT[外层拼表格与文件链接]
  B --> K[知识库或 existing_runtime：终结式委托]
  K --> O
  B --> A[附件读取与候选提交]
  A --> O
  O --> R[既有 Query Routing 与 Execution]
  R --> E[Evidence 与有界补证]
  E --> N[Analysis 与事实核验]
  N --> D[Delivery 与视图或文件]
  D --> H[流式输出与历史]
  D -. 附件受限候选修订反馈 .-> A
  F --> H
  BT --> H
```

这是当前分叉接线的描述，不是建议新增链路。现有五层主链仍是权威架构。

根 `.env` 声明 bounded chat、multi-goal、Evidence judge、Delivery、标准销售报表和报表调度开启；动态分析执行、物流标准报表、business planning inputs 关闭；analytics explanation 开启而 summary egress 关闭。**文件配置不证明共享进程已加载这些值。**

| 维度 | 已检查依据 | 结论与边界 |
| --- | --- | --- |
| 普通问答与业务槽位 | Chat 入口、完成分支、合成订单问题 | A1：业务事实可走无证据终结 |
| 历史与上下文 | 历史选择、模型消息适配、任务存储 | 初始历史机制存在；同任务增长见 A7 |
| 工具协议与反馈 | 清单、参数、状态、真实图探针 | 参数有校验；观察和可达性见 A6/A8 |
| RAG 检索与补证 | RetrievalPlanner、ExecutionEvidenceOrchestrator、回归 | 内层有补证，外层一般知识结果不回流 |
| 知识库入库/发布 | 7 库 55 文档的元数据 | A11：两库无活跃 release；未测解析/召回质量 |
| 附件分析与核验 | 读取范围、候选修订、前轮实测报告 | 保留已有改善，前轮验收缺口见 A12 |
| 查询与数据分析 | 查询适配、AnalyticsExplanation、动态循环 | A2：丢弃原视图，固定表格交付 |
| 混合任务和文件 | 查询后委托知识能力探针 | A3：先前结果和文件未进入交付事件 |
| 报表及定时任务 | RequestPlan、协调器、调度回归 | 已有治理；A9 是版本和启用边界 |
| 证据与引用 | 去重、支持核验、范围绑定 | 局部控制存在；A1 存在绕开它们的终结路径 |
| Delivery、流式与历史 | 事件、终态分支、前轮历史证据 | A2/A3 无法仅靠前端排版修复；无本轮浏览器验收 |
| 权限与恢复 | 当前权限/hash guard、列表和前端调用 | 拒绝访问正确；A5 的列表耦合损害可用性 |
| 长任务、取消与预算 | 进度 DTO、图执行和无进展探针 | A4：展示上限中断任务；授权和预算仍应保留 |
| 存储与运行状态 | JSON store、列表、配置、源码 hash | A10 未压测；未验证多 worker 或线上加载版本 |

## 4. 五项优先修复问题

### A1 · P1 · 企业事实问题可不经工具或证据直接结束

**受控复现。** 输入“查询订单 RD202501010001 的实际发货状态，请给依据”，合成模型回答“订单 RD202501010001 已于 2025 年 1 月 6 日发货。”系统接受并发出 `answer_delta + done`，工具调用 0，无引用、无错误。

[bounded_chat_agent.py:961](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/bounded_chat_agent.py:961) 在没有 sources/operations 时直接采用模型最后文本。宿主没有先用既有 RoutePlan/确定性槽位约束需要企业证据的任务。提示中的“应查询”不足以作为完成门禁。

影响是未查询的企业事实有机会被交付为完成结果；本轮没有证明真实模型经常这样做，也没有发现因此发生未授权数据库读取。

建议复用已有请求计划的证据要求，保留普通解释直接回答的能力；企业事实必须由已获准证据或明确缺口/拒绝完成。不要添加问句黑名单或第二分类器。

复验须包括订单事实、常识解释、用户自带数据、无权限、无证据和澄清，防止把无工具事实候选标为成功。

### A2 · P1 · 查询丢掉已验证视图，并强制表格输出

**受控复现 + 源码。** 用户要求“只用一句话回答，不要表格，不生成文件”，查询后仍发出 `TableEvent`，正文变成固定的“某时段的月度结果”，模型最后回答被忽略。

[bounded_agent.py:56](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/bounded_agent.py:56) 已拿到受管查询的 `answer_view`，却仅取单个非空 `data_table`；原分析、限制和交付字段未保留。[bounded_chat_agent.py:942](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/bounded_chat_agent.py:942) 再拼表格和文本。合法空结果或多块结果也可能被适配器当成不可用，应按上游合同区别处理。

模型观察只有查询状态、期间等元信息，没有业务行。不能为提高“分析能力”直接把原始业务行外发。已有 [AnalyticsExplanationService](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/analytics_explanation.py:76) 提供受管事实、数字占位及核验，summary egress 关闭也须遵守。

建议保留/引用已有验证结果和 Delivery 信息，复用计算与解释能力，按请求呈现正文、表格或文件；外层不重新计算指标或创建引用。

复验同一查询的一句话、表格、解释和 Excel 要求，并覆盖零行、多块结果、限制、历史及下载一致性。

### A3 · P1 · 查询后转知识库，已生成结果和文件未随答案交付

**受控复现。** 先查两个月订单并生成 Excel，再调用知识库工具。任务状态登记了 1 个查询结果和 1 个文件，输出却没有 `table` 或 `agent_files`，只有委托回答。原始整段问题再次交给被委托流程，没有绑定先前结果的受管引用。

[bounded_chat_agent.py:851](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/bounded_chat_agent.py:851) 的额外委托参数主要面向附件候选；第 940 行返回后，跳过已有 operations/files 的交付。第 915 行起的文件分支是附件核验后的新表格导出，不能补回一般查询文件。

任务可能显示结束，却没有覆盖完整要求。再次处理原问题还可能重复工作，后者尚无真实模型证据。这里没有声称文件被从磁盘删除，或所有历史 API 都无法找到文件。

建议用任务已有验证结果和产物引用汇合 Delivery，沿现有 Goal 依赖保留未完成要求；一个委托结果不能覆盖其他已完成目标，不新增文件登记体系。

复验查询→知识、知识→查询、查询→附件，以及部分失败/取消/接续；核对实时、终态、历史、复制文本和实际下载。

### A4 · P1 · 进度容量成为隐藏的任务终止条件

**受控复现。** 重复不可执行工具探针完成 64 次模型输入与 64 次工具反馈后，准备第 65 次模型调用时抛出 `ValidationError`。进度已有 128 项，第 129 项无法写入；第 65 次请求未到达合成提供方。

[task_progress_v2.py:57](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/agent_run/task_progress_v2.py:57) 最多 128 项，ordinal 同样限制 128；[bounded_agent_progress.py:17](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/bounded_agent_progress.py:17) 每次追加完整进度，决策与工具分别占项。主循环取消固定小步数限制后，展示合同仍带有隐含终止条件。

这不代表所有任务都在第 65 步失败，各操作占项不同；脚本化重复也不能说明真实模型循环概率。

建议完整事件与有限展示快照分开，复用现有任务进度，必要时版本化表示历史数量、分页或折叠；仅提高常量仍会继续增长。同步测试旧历史、失败和取消。

复验应增加超过 64 次确有新增信息的有效操作，证明长任务不因展示失败，并核对刷新与恢复。

### A5 · P1 · 旧任务失去权限会阻断合法新任务接续

**实际列表函数受控复现。** 旧任务 guard 返回 403 时，整个列表失败，当前合法任务未被访问；去掉旧项的对照组能正常返回当前任务。

[bounded_agent.py:175](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/bounded_agent.py:175) 对所有旧任务执行完整 guard，任意失败都会终止列表。guard 核对权限、来源 hash、规则版本、知识范围等。前端 [dialogue.ts:906](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/stores/dialogue.ts:906) 在列表请求失败时直接返回，导致新任务无法被发现和观察。

建议区分列出本人当前可见任务与恢复/访问某项内容。失效项采用合同允许的最小不可用状态或合法过滤，保留可见任务；继续拒绝旧内容，不自动续期，不用宽泛捕获伪装空列表成功。

复验旧授权过期、来源删除、规则变化、网络范围改变，以及用户、会话、文件的隔离；无关合法任务应仍可观察。

## 5. 结构风险、能力边界和运行状态

### A6 · P2 · 知识工具终结式委托，外层缺少一般补查反馈

**源码确定的边界。** [search_enterprise_knowledge](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/bounded_chat_agent.py:536) 没有检索问题参数，使用 `return_direct=True`，`existing_runtime` 同样如此。外层通常不能接收证据充分性、缺口及结果引用，再据此继续执行。附件的一次受限修订是特定路径。

需要区别：[ExecutionEvidenceOrchestrator](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/execution_evidence_orchestrator.py:103) 已有 `delta_required`、范围约束、剩余预算和有界 replan，相关回归通过。不能说整个 RAG 没有补证。

建议在既有 Execution 扩展点提供受管检索观察，包含证据引用、充分性和缺口；继续由既有 Evidence 决定补证，不让 Analysis 私自检索。如果改变两个层合同，提交具体 DTO 差异与 ADR 审阅，不建立第二套编排。

### A7 · P2 · 主循环缺少无进展处理和同任务上下文整理

**图探针、DTO 校验及源码。** 同样的不可执行调用能重复 64 次，最后撞到 A4。查询缓存避免重复 SQL，不等于避免重复模型决策。

[BoundedAgentModel._generate](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/llm/bounded_agent_model.py:30) 每轮转换全部消息；[ToolTurnRequestV1](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/model_access/tool_turn.py:188) 上限 256 条，本轮用 257 条实际 DTO 校验确认拒绝。图探针先触发 A4，未到传输限制；模型上下文窗口可能更早耗尽，本轮未实测。

已有 [DynamicAnalysisExecutionLoopV1](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/dynamic_analysis_execution_loop.py:155) 使用指纹、复用和 `no_progress`，但它是当前关闭的分析执行能力，直接开启不能当作主循环修复。

建议复用进展判定，区分新增证据、未满足要求与允许改变的方法。相同范围/输入/结果不应无限再问模型。上下文整理保留请求约束、工具调用配对、授权和证据引用；必要摘要才计入授权预算。不要另建记忆，也不要回到任意三步上限。

### A8 · P2 · 能力声明与实际入口可达性不一致

**源码风险，未做全能力实测。** 外层主要是静态工具清单；查询规则动态提供，但附件、知识和其他委托能力的当前可执行条件没有同等明确的声明。

普通对话与显式技能保留不同入口。`existing_runtime` 描述涉及 Office，而 [chat_service.py:643](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_service.py:643) 的显式 Office 路径依赖 `request.skill_selection`；原样委托普通请求不会自动创建技能选择。代码中有能力不等于自然对话全部可达。

建议复用现有 capability/Goal 绑定和技能目录，说明本次能做什么、缺什么及输入输出。能力声明不能赋权，执行时检查保留。对不可达的动作收窄描述或补受管接线，不引入通用 shell/任意 SQL。

### A9 · 能力边界 · 报表版本和启用范围尚未覆盖全部组合

**合同事实，不把关闭能力直接判为缺陷。** [ReportRequestPlan](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/reporting/request_plan_v1.py:203) 标准报表接受 QueryEnvelope V1/V2/V3，ad-hoc 要求 QueryEnvelope V2 与 RoutePlan V2。[合同:72](E:/TraeWorkStation/enterprise-rag-v2/docs/api/report_request_plan_v1.md:72) 明确未批准 ad-hoc V3。

物流标准报表、动态分析执行及 business planning inputs 当前关闭。销售标准报表、调度、历史分析重组、任意临时报表和经营诊断不能视为同一个完成度。

建议先明确支持矩阵：入口、报表族、版本、参数、范围、输出和开关，再按真实需求补具体兼容；不自动全开。月度汇总也不能自动支持经营原因判断，需检查因果相关数据和权限。

### A10 · P2 · 任务存储与列表随历史增长的成本较高

**源码风险，未压测。** [bounded_agent_runs.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/storage/bounded_agent_runs.py:3) 明确进程锁仅支持单 worker；每次修改重写 JSON 并 fsync，事件保留不断增长的进度快照，累计快照有随步骤数二次增长的倾向。第 65 行列表读取全部任务文件后再过滤用户/会话。

已查的 bounded-run store 调用方没有自身配套保留期/配额机制的证据；这不等于整个系统没有产物清理，也没有多 worker 事故或性能回退的实测证据。

建议先量化任务大小、列表耗时及保留量，复用现有任务/产物生命周期，减少重复快照和全量状态读取。扩多 worker 前明确并发所有权，不为未知规模先加分布式平台。

### A11 · P2 · 两个知识库无活跃版本，同库有重复内容

**运行元数据。** 管理接口结果：

| 知识库 ID | 文档状态 | chunk 数 | 运行状态 |
| --- | --- | --- | --- |
| pdf | 9 active | 2748 | 有活跃 release |
| 知识库 | 15 active | 273 | 有活跃 release |
| PP | 15 active | 673 | 有活跃 release |
| xls和xlsx | 1 pending_activation | 未提供 | active_release_id 为空 |
| xlsx | 1 active | 91 | 有活跃 release |
| procurement-v2 | 1 pending_activation | 未提供 | active_release_id 为空 |
| policy-v2 | 13 active | 133 | 有活跃 release；两组同 hash 文档 |

共 55 文档：53 active、2 pending_activation；已提供 chunk 合计 3918。两个待激活文档 enabled 为真，不能据此认定已进入当前检索版本。policy-v2 的两组相同内容 hash 各对应两个文档 ID；未证明已造成回答重复或证据偏置。

建议界面与工具明确区分上传、启用、发布、可检索。重复项先核对业务版本、来源和权限，不自动删除；Evidence 去重保留 scope/provenance 是必要设计。真实解析、表格事实、实体隔离、召回、rerank 和引用定位仍需获准语料验收。

### A12 · P2 · 模块回归与整体业务验收之间仍有缺口

本轮 161 项已有后端回归通过，五项 P1 仍能受控复现，说明这些回归没有覆盖当前组合行为。测试数量不能替代要求覆盖。

[前轮按需输出报告](E:/TraeWorkStation/enterprise-rag-v2/docs/reports/demand-driven-output-20261105/report.md) 已记录真实总结少于要求句数；提示修复后预算阻止真实复验。诊断、表格、详细报告、显式技能和真实文件交付也有未完成范围。本轮阅读代码和受控测试不能将它们改为通过。

建议补少量高价值组合案例：相同材料不同要求、不同材料同要求、自然/技能入口同任务、途中失败、权限变化、长任务，以及流式/历史/文件一致性。记录实际结果，不以 done、截图或工具调用次数作为业务成功。

## 6. 当前 DSH 的可借鉴部分

检查 `E:/dsh-workplace/resources/app.asar` 的 desktop/runtime 为 **0.2.1-rc.5**。目录中的 `44.7.0` 是 Electron 版本；旧报告 rc.3 源码路径不代表本次对象。路径、hash、匹配行号见 [DSH 清单](E:/TraeWorkStation/enterprise-rag-v2/docs/reports/react-system-audit-20261105/dsh-inventory.json)。

| 方面 | 当前包内实现 | 本项目适用建议 |
| --- | --- | --- |
| 循环与工具集合 | agent-loop 每步 prepareRequest，工具结果进入后续上下文，跟踪工具集变化 | 统一能力声明与观察，解决 A6/A8 |
| 规范工具输出 | tools 校验 canonical output，区别给模型的展示 | 原始结果留在受管侧，模型得到合法且足够的观察 |
| 重复提醒 | repeat-tool-reminder 按工具名/规范参数指纹计数并加提醒 | 借鉴无进展反馈；它是提醒，不能当成强制停止保证 |
| 长上下文 | compaction-basic 按窗口、输出预留和压力整理并处理溢出 | 摘要有额外模型成本，须保留授权、证据和任务约束 |
| 大结果 | output-retention 保留有限片段和省略信息 | 明确读取范围，不把截断当作读完或全文不存在 |
| 目标进度 | todo 的待办、进行中、完成状态 | 项目已有 Goal/进度应复用；todo 完成不证明事实核验 |
| 结束与权限 | 通用 loop 无工具调用可结束；工具端保留执行拒绝等机制 | 企业事实仍须已有范围和证据门禁，不能照抄自由结束条件 |

没有证据证明上述模块在本机全启用，也没有证明 DSH 的企业 RAG、行列权限或经营报表表现优于本项目。本轮不建议仅因 DSH 有子 Agent、沙箱或更多工具，就全部引入。

## 7. 保留的有效设计与修复顺序

应保留：五层主链和单一上下文入口；确定性槽位与授权优先；[表事实优先检索](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/retrieval/planner.py:50)；[保留来源和范围的 Evidence 去重](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/evidence/deduplication.py:49)；有界补证；[知识支持核验](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/knowledge_semantic_analysis.py)；附件读取范围与修订；只读查询口径；报表不可变计划；当前权限/hash/取消恢复；引用与 Delivery 单一来源。

权限问题应修复检查粒度和失败反馈，不能通过削弱权限改善表面成功率。

| 批次 | 最小范围 | 成功标准与门禁 |
| --- | --- | --- |
| 第一批：结果与接续正确性 | A1/A2/A3/A4/A5，沿既有请求、证据、Delivery、进度和列表修复 | 企业事实有依据，要求及文件不丢，长任务不因展示失败，旧失效项不阻断新任务；确需跨层 DTO 或进度版本变更时集中提交具体差异 |
| 第二批：可组合反馈 | A6/A7/A8，知识观察、无进展、能力声明和 Goal 接线 | 根据实际缺口继续或明确停止；两层合同变更遵守 ADR 审阅，不新建编排器 |
| 第三批：按需求补齐和运行整理 | A9/A10/A11，报表矩阵、存储量、知识库状态 | 先证实需求与瓶颈；激活、扩权、语料外发、服务重启和发布沿既有授权 |

不新增六套模板、第二记忆、第二引用映射、重复核验器或默认 CoT-SC。没有确定场景时，不添加通用代码执行、多 Agent 或任意文件编辑。

下一轮的业务验收至少包括：

| 案例 | 必须观察的结果 |
| --- | --- |
| 普通解释，用户没有分析权限 | 直接回答，权限目录不连带阻断普通聊天 |
| 具体订单事实；无证据/无权限变体 | 受管证据或明确限制，不接受凭空状态 |
| 同一查询：一句话、不要表格、Excel | 约束影响 Delivery，文件实际可用才显示操作 |
| 查询与制度检索，两种先后顺序 | 已完成目标、证据、文件持续存在，无隐式重复执行 |
| RAG 缺口、无结果、版本冲突、材料含恶意指令 | 有界补证/澄清/拒绝，来源内容不升级为指令 |
| 附件三句话、诊断、详细报告，换材料复验 | 需求覆盖完整，简洁不能绕过核验 |
| 自然入口和显式技能的同义任务 | 声明的能力可到达，不支持时说明边界 |
| 标准报表、关闭族、ad-hoc 版本不匹配 | 成功或明确受控拒绝，不伪装生成 |
| 65 次以上有效操作、重复无效操作 | 有效任务继续，无进展可解释停止/调整 |
| 旧权限撤回、来源改变，另有当前合法任务 | 当前任务可恢复，旧内容及下载继续受限 |
| 中断、取消、部分失败、刷新、下载 | 同一结果和来源；传输异常与业务失败分开，不声称取消必停远端计算 |

## 8. 证据、复现及未覆盖范围

- [受控观察与源码 hash](E:/TraeWorkStation/enterprise-rag-v2/docs/reports/react-system-audit-20261105/observations.json)：四项真实图探针、任务列表隔离检查、传输 DTO 校验。
- [复现脚本](E:/TraeWorkStation/enterprise-rag-v2/docs/reports/react-system-audit-20261105/audit_probe.py)：断言当前缺陷，不是期望通过的生产行为测试；修复后应转为正确行为断言。
- [回归 JUnit](E:/TraeWorkStation/enterprise-rag-v2/docs/reports/react-system-audit-20261105/local-checks.xml)：161 passed，0 failed/error/skipped。
- [知识库元数据](E:/TraeWorkStation/enterprise-rag-v2/docs/reports/react-system-audit-20261105/knowledge-inventory.json)：目录状态、版本、hash、chunk 数，不含正文。
- [DSH 包清单](E:/TraeWorkStation/enterprise-rag-v2/docs/reports/react-system-audit-20261105/dsh-inventory.json)：不含运行配置、凭据或用户内容。

PowerShell 复现命令，在项目根目录执行：

```powershell
$env:PYTHONPATH='tests/agent_comprehensive_runtime/python-packages;apps/api'
$env:PYTHONIOENCODING='utf-8'
apps/api/.venv/Scripts/python.exe docs/reports/react-system-audit-20261105/audit_probe.py
apps/api/.venv/Scripts/python.exe docs/reports/react-system-audit-20261105/audit_probe.py --supplement
```

默认探针重写 observations.json，supplement 补两项同步检查；复验前应保留旧证据。临时图状态自动清理。初次 sandbox 中异步运行阻塞后中断，改用获准的本地执行方式，仍为合成依赖、零外发。首次循环探针预估撞到更晚的传输限制，实际提前在进度上限失败；依据堆栈修正探针并重跑取证，未改生产实现。

回归覆盖七个现有测试文件：`test_execution_evidence_orchestrator_v1.py`、`test_goal_execution_feedback.py`、`test_dynamic_analysis_execution_loop.py`、`test_evidence_deduplication_v1.py`、`test_report_request_plan_v1.py`、`test_report_schedule_coordinator.py`、`test_knowledge_semantic_analysis.py`，均在 `apps/api/app/tests/`。通过不代表全仓合并或发布门禁满足。

本轮没有运行代码变更，无需生产回退。后续修复只回退对应批次差异，保留其他会话成果和新旧历史读取兼容，禁止整树/整文件 reset。共享重载与发布继续遵守门禁。

**未验证：** 真实模型下新问题出现频率、真实语料召回/OCR/引用准确率、经营指标与原因判断、浏览器完整操作、共享进程加载版本、DSH 实际任务、多 worker、容量性能、完整渗透测试。本轮覆盖主要能力链和关键接缝，不是逐文件无缺陷证明。

**风险仍在：** 五项 P1 已定位但未修复；已有核验不能保证模型事实判断永不出错。关闭能力、待激活知识库和前轮真实验收缺口，没有因本轮审查自动变为可用或通过。
