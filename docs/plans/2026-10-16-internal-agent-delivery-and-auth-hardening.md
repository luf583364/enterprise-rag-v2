# 企业 Agent 交付与认证加固 Implementation Plan

## 2026-10-17 Delivery 修订执行方案：承接 Analysis，参考 DSH / OpenClaw

状态：负责人已要求开始实施，并明确保留当前气泡答案排版；首批实现与验证见本节末尾记录。
本节细化最后交付环节，不改变下文分析、执行、认证任务的已完成/待完成状态。
目标：企业用户能直接读懂回答、可用记录、缺项及下一步；部分回答不冒充任务完整，
刷新/取消/切换会话不重复或串联消息。仅 PC，无对照组，不新增模型润色或另一套 Agent 编排。

### 1. 本轮依据与源码取舍

本地检查基线 HEAD `0b04d77c6391f05d0178342b1406df5c9974a900`，包含当前未提交改动；
HEAD 本身不代表全部被审查代码。上游复用前次调查的固定提交，本轮重新下载具体源码，
不声称是最新版本、不执行上游软件。文件、提交及 SHA256 清单在
`logs/delivery-source-study-20261017/sources.json`，不是以 README 或历史报告替代源码证据。

| 源码机制 | 本轮核对位置 | 本项目落点与边界 |
| --- | --- | --- |
| DSH 的规范结果、模型内容、UI 展示投影分开 | [S1] `ToolOutputDefinition.schema/render/presentationMeta`、`presentResult` | 复用已核验 Analysis 和既有 Delivery 投影；UI 不直读原始工具返回，不把工具成功当事实已通过 |
| DSH 对话过程与最终回答位置分别建模 | [S2] `ChatTurnProcessProjector.derivePresentation`、`compactAnswer`；[S3] assistant blocks | 复用 ExecutionTaskProgress 与回答主体；过程默认精简，正文不插入调度、核验日志；不展示模型内部 reasoning |
| OpenClaw 将运行终态绑定消息/会话身份 | [S4] `rememberAuthoritativeTerminal`、`reconcileAuthoritativeTerminalHistory` | 复用现有 request/session/message/run 绑定与历史恢复；权威历史到达后去掉同次临时显示，不按文本相似度去重 |
| OpenClaw 协调临时输出与最终消息 | [S5] `appendTerminalAssistantMessage` 等；[S6] `ToolStreamEntry.resultReceived` | 区分接收完工具结果、回答完成和流结束；空结果也可终结，迟到事件不能覆盖取消/已结束的另一请求 |

这些是源码机制，不证明上游已具备本项目的权限、逐结论核验或企业数据完整性保证。
不移植 Cordis、React/Solid、Gateway、工具循环、持久化事件仓库或任意工具结果渲染器。

### 2. 以当前 Analysis 接口为准，不设计理想化的统一 JSON

| 当前输入 | 实际字段/语义 | Delivery 可以做什么 | 不能推断什么 |
| --- | --- | --- | --- |
| `GoalAnalysisBatchV1/V2/V3` | `entries`、`verified_claims`、`output_intent`、`subject_ids`、依赖、`outcome`、`reason_codes`、`limitation_codes`；V3 有 `subject_results` | 经原 `build_goal_delivery_request* → project_goal_delivery` 验证后，按原 Goal/主体顺序排版已核验结论 | `verified` 不等于问题答全；rejected claims 不能作为事实或调试正文输出 |
| 知识部分回答 | `KNOWLEDGE_ANSWER_INCOMPLETE`；strict 缺项可为 failed，allow_limited 可有 verified claims | 按已有判定保留允许交付的结论并标明部分回答 | 不因希望“友好”把 strict failed/refused 降格为普通提示；独立目标是否可交付由原合成器决定 |
| `GoalBusinessAnalysisBatchV1/V2` | `payload`、原 `citations`、`limitation_codes`、`has_known_gaps`；V2 支持 `OrderRangeRecordsPayloadV1` | 展示已批准字段与缺字段说明，区分单表和订单头/明细 | `has_known_gaps=false` 不是全集证明；不能由无截断标记推断完整 |
| 范围记录结果 | `headers/items`、查询/profile/catalog 证明、`missing_fields`；原结果带 count/质量验证 | 每订单头一次、对应明细表；金额原值与原引用保持一致 | 不在 UI 汇总重复订单头，不补币种、单位、采购价、成交方式，不跨源补结果 |
| 文档 summary/comparison | 当前是 grounded claims，经 V2 主链联合分析；不是标准化比较矩阵 | 使用原已核验结论及其多文档引用，保留来源归属 | 不从正文猜比较轴、优劣排名、未提供的数字或比较单元格 |
| 已有结构化分析/附件路径 | `AnalysisOutputEnvelopeV1/V2`、`VerifiedAnalysisSnapshotV2/V3`、DeliveryPlan、引用目录 | 继续使用现有 projector、`AnswerViewModelV1/V2` 和 block 组件 | 不伪造 Goal 所没有的 snapshot/data_view/calculation ID 来强行适配 |

上述适配必须保留 request/trace/actor/release/grant 和内容 hash 校验，不能重新读记忆、SQL 或证据源。
已核验 Claim 文本首批保持原文，只改变段落、顺序内的呈现及固定提示；标题来自已有主体/意图/安全模板。
自然语言是否答得好归 Analysis；Delivery 不另调模型改写后跳过核验。

### 3. 当前接线的真实限制与首批选择

`chat_service.py` 的 Goal 主路径目前把 `GoalDeliveryProjection` 或
`GoalCompositeDeliveryProjection.text` 输出为 `answer_delta → citations → task_progress? → done`。
这里没有统一发出 AnswerView。已有 `DeterministicAnswerViewProjectorV1.project` 则要求
DeliveryPlanResult、AnalysisOutputEnvelope、VerifiedAnalysisSnapshot 和引用目录，不能直接接 GoalAnalysisBatch。

因此首批采用确定方案：**保留两类已有输入合同，统一用户阅读规则，分别修复各自既有投影。**
Goal 路径用服务端确定性 Markdown 表达段落、表格、限制与引用；前端只做安全语法渲染，
不从文本提取业务结构。已有 AnswerView 路径继续使用块式渲染，两者不得同时展示重复正文。
本轮不为视觉一致性制造新的 Analysis 数据、统一中间 DTO 或第二个消息存储。

“所有 Goal 也输出同一种结构化 answer_view”明确列为后续合同增量，不能宣称首批已完成。
若后续业务确实需要逐字段交互表格或完整比较矩阵，先在原 Delivery 扩展点定稿版本化适配与绑定，
列清缺少的 Analysis 字段，再按根 AGENTS 的跨层 ADR/负责人审查规则实施。
本节不要求负责人为既有合同内的排版、文案和状态修复重复审批。

### 4. 执行顺序、调用方与验收

| 批次 | 实施内容与最小改动范围 | 完成标准 |
| --- | --- | --- |
| DV-0 接口样本锁定 | 从现有测试夹具取得知识 v2/v3、目录/业务组合、业务 v1/v2、已有 AnswerView 和失败结果；记录实际启用路径。测试中替换相邻层，不改上游输出 | 每类样本有输入版本、结论/记录/引用 ID、允许交付内容和预期状态；未实现接口不进入依赖 |
| DV-1 自然回答与安全状态文案 | `application/goal_delivery_projection.py`、`goal_composite_delivery_projection.py` 及目录 renderer；检查所有调用方和封口 validator | 单一介绍问题直接呈现已核验回答，不重复完整问句当大标题；多目标按用户请求顺序分段。缺项只说明已知缺口；系统错误显示安全原因，不把每次失败都称“治理核验未通过” |
| DV-2 业务记录与现有块呈现 | `domain/agent_run/goal_business_delivery.py`、`AnswerViewRenderer.vue` 和既有 narrative/table/citation 组件；两种载荷分别适配，不新增业务推断 | 订单头显示一次，商品明细表紧随其后；缺失字段可见；null 不显示为 0；未知单位/币种不补齐；已有结构化表、报告及附件版式不退化 |
| DV-3 引用、复制与恢复一致 | `MessageBubble.vue`、`CitationBadges`、`DeliveryCitationBlock`、`stores/chat.ts`、`stores/dialogue.ts` 及原历史序列化入口 | 引用沿原 ID/编号对应到结论或行；详情展开不新造引用。实时、刷新恢复与复制结果同义，包含必要限制，金额不变；有 AnswerView 时不再重复显示兼容正文 |
| DV-4 过程/流式/终态对齐 | `ExecutionTaskProgress.vue`、`useStreamingText`、两处 store、`sseParser.ts`、`delivery_view_stream_v1.py` 及服务端调用方 | 过程与正文分开；传输结束不等于业务成功；重复/迟到事件不串会话，取消后不再追加内容。结构化视图不可用时只保留已允许交付的兼容内容并显式降级 |
| DV-5 PC 阅读与完整验收 | 复用字体、样式变量、安全 Markdown、表格滚动与复制能力；不整体重做控制台 | 聊天正文沿已确认 16px，辅助信息适当降级；宽表在回答内部横向滚动；键盘/引用操作正常。1440/1920 及当前高分屏验证；不做手机适配 |

每批先复现实际缺口，再修改共享入口；已有行为满足标准则只保留验证，不重写。
上游和前端仍有其它窗口改动，执行时核对最新差异，不整文件覆盖或重复修复已解决项。

### 5. 状态与显示规则（复用既有判断，不在前端重算）

| 真实条件 | 正文与状态 |
| --- | --- |
| Analysis/Delivery 允许完整交付 | 直接给结果；不强制显示“已验证交付”或内部阶段汇总 |
| 允许有限回答/已知字段缺失或截断 | 简短“部分结果”说明 + 可用内容 + 具体限制；关键限制不可藏到折叠区 |
| 授权查询返回空集 | “本次查询范围内未返回记录”；保留已确认筛选条件，不扩大为“公司没有记录” |
| 资料不足/strict 未覆盖 | 用既有安全原因说明本次不能完成什么；不显示被拒绝结论，也不启动隐式补检索 |
| 权限拒绝/版本或证据核验失败 | 保持原拒绝语义，不泄漏未授权来源/字段存在性；只显示已有允许公开的提示 |
| timeout/error/cancelled | 区分失败与已停止；是否保留内容完全遵循原交付许可，不以 UI 想保留为理由放开事实 |
| 网络流已 done，但业务为 partial/failed | 结束加载状态，保留真实业务结果状态，不能覆盖成“全部完成” |

`DoneEvent` 目前只有 request_id/latency_ms，不能当业务结果 DTO。
没有可靠 outcome 的历史兼容消息只能表示“消息接收完成”，不补造业务成功标记。
流程说明只来自现有安全 `task_progress` 等事件；不把模型 reasoning、SQL、内部策略和候选正文送给用户。
澄清仍消费 Routing 的原问题/token/有效期，Delivery 不再生成一轮意图判断或擅自续接任务。

### 6. 流式、历史与失败检查点

1. 已核验 Goal 回答当前是在分析结束后分块发送，这是“渐进展示”，不能宣称已实时展示模型思考。
   保留服务端验证门禁，复用现有渐进渲染，不再叠加第二套打字机。
2. 逐项验证 `start` 先、`done` 后；`error` 后不发 answer_delta/answer_view/task_progress。
   `answer_view` 最多一次且先于 done；collector 收到冲突或错误后的行为与 parser 必须一致。
   当前 collector 和 parser 分散管理终态，需先用错误后已缓存 view 的用例核对，不能只检查 happy path。
3. 引用先完成来源与身份校验，最终显示不把临时编号映射保存成第二个引用真值。
   分块时未闭合 Markdown/表格安全显示，完成后不丢行、不重复挂载正文。
4. 覆盖切换会话后旧回调、重复终态、快速连续发送、断线、取消后的迟到结果和历史刷新。
   本轮保障显示/已有恢复机制的一致性，不凭空实现断点继续、自动重发 SQL 或自动重跑模型。
5. 历史已签名投影的 `content_hash` 与既有 validator 必须兼容；改 renderer 前查验证是否重算 text。
   不能直接改历史字节后重新签名。若旧投影的布局参与封口且缺少区分版本，先保留旧 renderer，
   必要的版本合同单列审查，不用前端字符串替换规避封口。

### 7. 测试、开关、交付门禁

复用已有测试，不为了计划新增重复测试框架：

- 后端：`test_goal_partial_delivery_v3.py`、`test_goal_business_evidence_completeness.py`、
  `test_governed_order_range_lookup.py`、`test_goal_catalog_partial_delivery.py`、
  `test_goal_catalog_dependent_delivery.py` 及现有 delivery/SSE/报告兼容测试。
- 前端：`AnswerViewRenderer.test.ts`、`DeliveryBlocks.test.ts`、`MessageBubble.test.ts`、
  `chat.delivery-view.test.ts`、`chat.error-delivery.test.ts`、`dialogue.business.test.ts`、
  `sseParser.test.ts`、`sseParser.progress.test.ts`、`useStreamingText.test.ts` 和现有恢复测试。
- 必要的跨层断言：Claim 文本与 ID、数值精度、行数、双粒度、missing_fields、限制及 Citation
  的身份/归属不变；修改的是表现，不能“更好看但少了限制/证据”。
- 真实场景：公司介绍；产品优势资料不足；两份获准文档比较；订单字段缺失与多明细；
  两个目标部分成功；拒绝/超时/取消；刷新后引用。用常规测试与真实验收，不做 A/B 对照。
  文档范围派生或原始销售库未就绪的场景标为上游阻塞；可先用真实合同夹具验收展示，
  但不得把夹具通过写成业务闭环完成。

首批只改既有呈现/状态缺陷，不增加运行能力或新开关；保留已有
`FF_V2_DELIVERY_VIEW_SSE_V1` 的真实边界及关闭兼容测试，不通过开关绕过证据核验。
若执行中发现需要新增 Goal→AnswerView 适配能力，另列默认 false 的类型化开关，补齐
`.env` 中文说明、`.env.example`、两份 YAML、依赖/开关测试及回退；计划阶段不创建空开关。
后端改动重启后才能运行验收，前端按现有构建/部署方式生效。按差异块回退，保留原安全检查；
上线前跑所影响后端、前端、冻结评测回归与合同检查，按仓库门禁，不直接发布整个脏工作区。

方案制定阶段仅产出方案和源码留证，未改运行代码、权限、配置或服务，未跑业务回归；后续实施见下节。
负责人已确认要承接 Analysis 接口和复用五层；对“事实通过、任务完整、传输完成”三者区别的独立理解未验证。
原定执行顺序为 DV-0→DV-5，优先用“有可用结论但明确缺项”的样例验证展示状态不被抹平。

### 8. 首批实施：保持现有气泡与答案排版

负责人后续明确“最好保持我现在的气泡回答答案的排版规则，其他的依据这次的执行规则，开始执行”。
据此收窄 DV-1/DV-5：沿用当前标题、段落、表格、折叠区、字体及布局，不实施前文建议的标题/排序调整。
没有改写已核验 Claim、重排 AnswerView blocks 或修改历史封口/hash。

已复现并修复的系统性缺陷：

1. **错误后的结构化视图。** `DeliveryViewCollectorV1` 原来缓存 view 后，无论流中是否发生 error，
   都会在尾部发布 answer_view；违反前端 error 后不接收 answer_view 的既有规则。
   修复后错误终态不发布缓存视图或降级提示，保留 error/done；done 后再有事件明确拒绝。
   既有成功视图仍去重并先于 done，内部 consumer 在源 done 后 accept 的用法仍兼容。
2. **完成与成功混淆。** 普通聊天只凭 done 封为 complete，两个历史入口只看 delivery_status。
   因此持久化传输完成的 failed/refused AnswerView 会被恢复为成功。复用 `chatHistory.chatMessageStatus`
   将既有 AnswerView.status 纳入判断；两处 store 都使用它，partial/ready 保留原状态。
3. **错误抹掉已有回答。** `api/business.ts` 遇后续 error 用错误文字覆盖已收到正文。
   现在保留原正文和限制，结果仍为 failed；未收到正文才使用服务端安全错误说明，错误码继续留在诊断。
4. **所见与所复制不一致。** 原 Footer 总是复制 message.content，结构化视图可以展示另一份内容。
   现在通过原 renderer 读取已经渲染的答案；临时离屏副本展开折叠内容，保留限制，去掉按钮/弹窗，
   读取后立即移除。原 DOM 不被展开或重排，不重新投影 Analysis/表格/Citation，也不回写消息。
   纯文本复制仍原样使用 message.content。仅有 AnswerView 的回答也可复制。

范围与必要性：沿现有 SSE collector、两个 store、共享状态/复制 helper 和三个现有组件修改；
没有新运行模块、依赖、公开 DTO、事件、数据库表或能力开关。新增
`scripts/verify_delivery_consistency.mjs` 仅为本机隔离浏览器验收，复用项目现有 Vite/Playwright 模式，
所有业务与外网请求阻断，不用于运行时。

DV 状态：DV-0 用现有知识 v2/v3、业务 v1/v2/范围、目录/组合及结构化视图测试锁定输入；
DV-1 保留当前排版，仅修状态与安全正文；DV-2 不改变原双粒度/缺项/空值呈现，以相邻回归验收；
DV-3 完成复制及实时/历史状态一致；DV-4 修复 collector 并复验现有取消/迟到事件隔离；
DV-5 已做 1440/1920/3840 真组件合成页面验证。真实业务闭环、原始库接入及后续 Goal→统一 AnswerView
合同增量仍单列，不以本轮展示修复替代。

验证记录在 `logs/delivery-implementation-20261017/`：后端修复前复现 2 项失败见 `before.xml`；
前端先复现实时状态/正文覆盖 3 项失败和两个历史入口 4 项失败，再修改共享逻辑。
最终前端 140 文件/1023 项通过，`npm run build`（含 vue-tsc）通过。
后端 150 项通过、无失败/跳过，覆盖交付流、分析完整性、业务范围、目录依赖、原记忆与冻结评测，结果在 `backend.xml`。
浏览器 `browser.json` 验证原金额字符串、0 值、折叠限制、纯视图复制、纯文本复制和原 DOM 保持一致，
三个 PC 宽度均通过，无页面错误/业务请求；截图是合成数据，不是生产业务回答。
相关 Python Ruff 和差异检查通过；未执行全仓后端或真实模型/Oracle 查询。

运行与回退：无新配置，复用 `FF_V2_DELIVERY_VIEW_SSE_V1` 等原启用/关闭路径；
本轮未改 `.env`、重启共享 API、部署、提交或推送。前端构建完成不代表已发布。
后端需按既有发布方式重启加载。回退只撤销本节涉及的差异块，不整文件撤回其它窗口的修改。
没有更改历史消息与签名投影，回退不会删除消息或数据。

协作收尾：本批解决错误后继续发布、失败被显示为成功、错误覆盖部分正文及复制内容不一致。
负责人已明确保留现有排版；尚未确认其能独立解释传输终态与业务终态的区别。
下一步用同一真实会话在刷新前后核对失败/部分回答及原引用，完成真实业务验收。

### 9. 真实文档回答的连贯性：已实施，真实模型验收待完成

负责人提供两张真实页面截图：单篇全文归纳和两篇文档内容比较已能给出引用，但存在重复完整问句标题、
逐条重复完整文件名、每条横跨多个主题、引用聚集及全文扁平列表的问题。
本次继续保留气泡、字体、间距和安全渲染规则；需要改变的是分析结果的组织与交付投影，
不能把上一节“状态和复制一致性完成”写成自然文档表达已经完成。

**已验证的代码依据。**

- `knowledge_semantic_analysis.py` 的 DOCUMENT_TASK 提示明确要求每个 statement 都用
  `exact file_name inside 《》` 归属来源，因而生成端主动重复完整文件名。
- `goal_delivery_projection.render_goal_delivery_entry` 将完整 standalone_query 用作标题，
  并对每条 claim 固定追加 `- ` 和该 Claim 的全部引用；不消费已有 dimension_id 来组织阅读。
- 当前接口已保留 `output_intent`、`dimension_id`、Claim/Evidence/Citation IDs；但泛化文档综合
  没有稳定的“章节、段落、原文摘录”版式合同，不能宣称仅调 CSS 即可得到连贯文章。

**上游源码的可复用机制。** DSH `AssistantMarkdown.tsx` 将 text block 原文交给 MarkdownText，
没有把每条 text 自动变为事实项目列表；OpenClaw `chat-message-markdown-view.tsx` 使用
displayMarkdown/message Markdown，工具过程和正文分开。它们支持段落、标题等内容结构，
不能据此推断有某个通用“文档比较模板”或企业核验能力。
固定提交与文件 SHA256 保存在 `logs/delivery-source-study-20261017/narrative-sources.json`。

**目标输出规则。** 按已确认 output_intent 选择内容组织，不按文件名或该次业务特殊分支：

| 类型 | 结构 | 引用与限制 |
| --- | --- | --- |
| 单篇全文归纳 | 简短概述；按请求主题分节；节内短段落，明确并列内容才使用列表；必要的原文摘录紧随对应结论 | 开头交代资料身份一次；正文保留来源归属与就近引用；关键限制继续可见 |
| 多文档比较 | 先概括最主要区别；按请求维度分别对比；需要时用紧凑表格；不同类型文档允许分段说明各自内容 | 比较各方来源分别绑定，跨文档判断核验全部来源；“未提及”不能写成否定或冲突 |
| 明细记录 | 保持原表格与粒度 | 不把归纳版式套进订单，不重算金额或移除缺项 |

负责人随后授权按本方案实施，保留原气泡并复用 Analysis 接口。本次实际改动如下：

1. `knowledge_semantic_analysis` 在原 DOCUMENT_TASK 分支要求先概括、按用户主题或比较维度
   组织短 Claim；允许 Claim.text 内的三级主题标题和独立 `>` 摘录，不再要求每条重复完整文件名。
   来源仍须明确，文件名完整出现时继续使用《完整文件名》，保留原元数据/正文数值检查。
   标题和正文一起经过原事实、语义、来源及完整性核验，不增加第二次润色模型。
2. 原文摘录仅允许空白规范化后逐字存在于该 Claim 实际引用的正文中；改写、插入省略号或
   从另一份未引用资料借用摘录均拒绝，返回固定原因 `KNOWLEDGE_DOCUMENT_QUOTE_UNSUPPORTED`。
3. Delivery 复用 output_intent、dimension_id 和原 Claim/Citation。归纳/比较使用简短标题和段落，
   已确认的同维度 Claim 按首次出现顺序聚合；没有维度就保留分析顺序，不按关键词猜主题。
   每条 Claim 的引用完整紧随该结论，既有日期、部分回答及覆盖限制继续可见。
   没有已核验矩阵时不新造比较表格；现有业务明细、普通问答和逐主体表格保持原路。
4. 复合交付先校验原 sealed projection，再纯投影生成聊天正文；原 canonical text/hash、历史
   校验和 Citation 编号不变。不新增 DTO、SSE、配置项或前端分组推断，未改气泡、CSS 和解析器。
   二级主标题/三级主题标题使用现有安全 Markdown 能力，避免生成当前不支持的四级标题。

复用 `FF_V2_GOAL_DOCUMENT_SYNTHESIS_V1`：根 `.env` 和 local YAML 为 true，typed/example
为 false，依赖 `FF_V2_GOAL_ANALYSIS_QUALITY_V1` 与 `FF_V2_KB_DOCUMENT_FULL_TEXT_GOAL_V1`。
API 重启后加载；关闭综合开关并重启恢复原 summary/禁用 comparison，不改变权限或数据。
旧历史回答保持原正文，需要重新发送任务才会使用新生成规则。
19:08:12 已通过原启动器重启本仓库 API；healthz、readyz 和 Web/login 均 200，
未执行数据库迁移，安全记录见 `runtime-health.json`。服务就绪不代表真实模型表达已验收。

验证证据保存在 `logs/document-narrative-20261017/`：最终后端 `completed.xml` 为 197 项通过、
0 失败/错误/跳过；受影响六个 Python 文件 Ruff 检查/格式与 `git diff --check` 通过（既有 CRLF 提示保留）。
前端全套 `frontend.json` 为 140 文件/1023 项通过；真实 MessageBubble 合成浏览器检查在
1440/1920/3840 三种 PC 宽度覆盖归纳和比较，`narrative-browser.json` 六例通过，
包含段落/标题/摘录及复制一致性，零页面错误/接口访问。浏览器脚本与截图同目录归档。
合成生成器覆盖不同文件名、归纳/比较、双来源引用及伪造/错来源摘录；原主链回归继续覆盖
日期/权限/来源/预算、全文、部分回答、订单、目录及冻结评估，不用测试数量代表表达质量。

尚未用新规则重读用户两份 Word 或调用真实模型，未完成两个新单篇归纳和两组多文档比较的
真实验收；页面合成截图也不证明业务结论正确。不把原截图中的法律/技术内容当作已核验事实。
负责人已确认实施范围，但尚未确认能独立解释“为何在核验前组织段落”；下一步用一次真实
请求核对主题连贯性、所引版本、逐段出处与部分回答限制，不新增学习台账。

[S1]: https://github.com/deepseek-ai/deepseek-harness/blob/1517a4dbca0a2789ff1d41ba439600f8547d23fa/packages/core/tools/src/index.ts#L213
[S2]: https://github.com/deepseek-ai/deepseek-harness/blob/1517a4dbca0a2789ff1d41ba439600f8547d23fa/packages/client/ui-chat/src/client/conversation-nodes/turn-process-presentation.ts#L31
[S3]: https://github.com/deepseek-ai/deepseek-harness/blob/1517a4dbca0a2789ff1d41ba439600f8547d23fa/packages/client/ui-chat/src/client/conversation-nodes/assistant.ts#L31
[S4]: https://github.com/openclaw/openclaw/blob/1c6ed448c1fb88e0f1b85a1b39cb9c51d8f61bda/ui/src/pages/chat/terminal-message-identity.ts#L60
[S5]: https://github.com/openclaw/openclaw/blob/1c6ed448c1fb88e0f1b85a1b39cb9c51d8f61bda/ui/src/pages/chat/stream-reconciliation.ts#L102
[S6]: https://github.com/openclaw/openclaw/blob/1c6ed448c1fb88e0f1b85a1b39cb9c51d8f61bda/ui/src/pages/chat/tool-stream-contract.ts#L35

## 2026-10-17 分析层修订清单实施

本轮依据负责人对[分析层审查](../reports/2026-10-17-analysis-layer-interface-review.md)的执行授权，
复核另一窗口 A0 接线，在原目录治理器修复 empty 无载荷终态；复用 Analysis 模块完成
A1 完整性、A5 调用预算/取消前提和 A3 一次格式修正，A6 故障与相邻测试随批运行。
不重造执行器；不改原始问题、授权、Evidence 或 Citation。

新增 `FF_V2_GOAL_ANALYSIS_QUALITY_V1`，本地 `.env`/local YAML true，typed/default/example false，
依赖原知识语义分析。关闭并重启恢复旧分析路径。已编写的本地代码不代表进程已加载或业务验收通过。
当前测试产物位于 `logs/analysis-quality-20261017/`，最终结果以报告收尾记录为准。

负责人选择 A2 首批为已选文档的内容比较与归纳，已接入原完整文本版本主 Goal 链；
新增 `FF_V2_GOAL_DOCUMENT_SYNTHESIS_V1` 本地 true，依赖全文读取和分析质量，关闭恢复旧 summary/禁用 comparison。
只消费获准全文证据，复用原引用，不接数值计算口径。二进制文档及临时多附件不在首批支持范围。
**A2 总体状态：部分完成，不能关闭。** TXT/Markdown 接线完成不代表常见企业文档比较已完成；
基础 PDF/DOCX 与指定 Word 验收状态见下方 A2.1；复杂结构/OCR 等扩展入口继续保留未完成。
剩余：A4 成功检索后的补证仍需相邻合同实际支持；
现有 Delta 保持父输入且禁止重复成功 fingerprint，不能冒充已有新检索补证能力。
完整性模型准确率、误拒绝与真实业务体验独立验收，不做对照组，不替换冻结评估标签。

负责人已确认优先完整实现、保持五层与 PC 范围；尚未验证其能独立解释完整性/核验的区别。
下一步用三个要求只支持两个、两个独立目标一项失败来核对可观察终态和引用。

### A2.1 常见企业文档完整比较（基础解析、范围与指定 Word 真实交付完成；扩展入口继续保留）

2026-10-17 负责人询问继续还是暂停，并明确担心后续任务增多导致遗漏。本条复用原实施计划，
作为后续窗口的续接入口。随后负责人已要求执行，当前代码/测试与待验收事项分别标记如下。

实际问题：用户选择 PDF/DOCX 后，希望直接归纳及比较正文和表格；当前全文读取器仅支持 UTF-8 文本。
建议先补齐已有可提取正文的 PDF/DOCX，再完成真实聊天验收；复杂扫描件/OCR 的支持状态单列保留。

- [x] 核对并复用 `apps/api/app/domain/ingestion/parsers/pdf_parser.py`、`docx_parser.py` 及解析路由，
  明确正文、表格、页码或段落位置、图片/扫描内容缺失的实际输出；不把解析成功等同于完整读取。
- [x] 扩展原 `application/knowledge_revision_full_text.py` 及其已声明的类型接口，
  将解析结果绑定到原文件哈希、活动版本和解析器版本；沿原 Execution → Evidence → Analysis 链传递。
  具体 DTO/版本变化先写入原 ADR 和接口文档，保持权限、来源及 Citation 单一真值。
- [x] 隔离验证 PDF↔PDF、DOCX↔DOCX、PDF↔DOCX 的比较和归纳（外部模型使用替身）；正文/表格结论能定位原文，
  两份文件均被覆盖。损坏、加密、扫描缺页、解析丢内容、超预算、权限或版本变化必须明确停止或标示限制，
  不能将局部片段冒充整篇比较；保留 TXT/Markdown 及关闭开关的回退验证。
- [x] 负责人已登录并允许两份指定 Word 发往智谱 AI（glm-5.1）；原问题的归纳及双文档比较已实际交付。
  最终请求 c29421d2-dce1-4868-b59d-b3a74a04d868、576e9cb9-62e9-499f-935b-6b9bb27b2d5a
  均到达 Delivery，refused=false、GOAL_COMPOSITE_DELIVERY_PARTIAL，明确保留业务日期限制与原文引用。
  以下是已解决的历史阻塞，不再作为本项未完成理由：
  已复现普通入口不触发文档绑定，并修复其共享条件；随后确认生产是库级 QUERY Grant，
  缺少向请求内精确文档 Grant 派生的合同。不能以全局 registry 填文档 ID 或放宽逐库守卫代替。
  [具体范围证明合同](../decisions/2026-10-17-analysis-quality-and-bounded-calls-v1.md#负责人已批准请求内文档范围派生合同)
  已获负责人批准并完成请求内派生、Execution/Evidence 复核及原 v4/v5 续答接线；
  真实请求已跨过原范围阻塞进入 Evidence。随后补齐单文档归纳的“文档主体/内容主题”区别，
  统一逐文档证明，错误主体先澄清，不在读正文后冒充覆盖。真实回答/引用通过前不关闭 A2.1。
- [x] 已批准的请求内文档范围派生、精确配对与旧显式过滤/关闭路径完成接线及回归。
  原双文档问题 `f7fbfb64-6840-4019-9510-1de3820f9bb2` 无需重复文件名，已执行并到达 Evidence，
  现以 `DOCUMENT_BUSINESS_DATE_UNKNOWN` 停止；没有改变日期审核或全局权限。
- [x] 内容归纳/比较与业务时效分离：[已批准增量](../decisions/2026-10-17-analysis-quality-and-bounded-calls-v1.md#已批准增量完整版本的内容复述与业务时效分离)。
  原语义理解器输出用途并保留原片段；Evidence proof V3 日期保持 unknown，Analysis/Delivery 复核并保留限制。
  来源名称与业务条件按原文片段分开，正文数值与引用来源元数据分别核验，不改日期词规则、不编造审核。
  现行/当前用途、正式时间条件、目的不明及关闭开关保持严格；合成结果为 partial，不满足完整报告前提。
- [ ] 扫描件/OCR、复杂图表、临时多附件、目录→全文依赖：分别核对已有能力和接口，保留未完成状态；
  不把本条基础 PDF/DOCX 完成视为这些入口也已完成。

续接依据：[分析质量与文档比较 ADR](../decisions/2026-10-17-analysis-quality-and-bounded-calls-v1.md)、
[本批实现与测试记录](../reports/2026-10-17-analysis-layer-interface-review.md)。
本条完成标准是可观察的真实文档比较及引用闭环，不以测试数量或开关设为 true 代替。

本批接线：`FF_V2_KB_DOCUMENT_BINARY_FULL_TEXT_V1` 本地 true，依赖原全文开关；关闭并重启恢复纯文本。
初次 92 项后端通过、2 项可选 PDF/OCR 跳过；前端兼容 78 项通过。真实来源只读解析为两份 Word 成功，
一份 PDF 需 OCR、一份 Word 有未支持结构；不等于真实模型已验收。结果在
`logs/binary-document-comparison-20261017/`，接口/限制/回退见上方 ADR 的 A2.1。
最后补齐加密等来源失败在 Evidence 的安全投影，取消/超时保持优先，14:18 已重新加载 API；
最终状态与冻结路由回归见 `final-status.xml`，不与初次测试数量累加。
最终保留代码回归更新为 `restored-final.xml` 的 160 项通过、0 失败/跳过，与前次数量重叠不累加。
不兼容的全局目录投影实验已撤回，14:54 已重启 API，healthz/readyz 200；
未修改资料、日期审核、授权或发布。上述为范围合同批准前记录；最终基础能力状态以上方清单及报告 18:19 接续为准，扩展入口未完成。
后续真实两文档比较误选业务指标比较的问题，已补齐共享来源语义与紧凑菜单；未按文件名写路由特例。
该批 `document-comparison-intent.xml` 145 项通过，与 `restored-final.xml` 去重共 292 项通过；
15:00 已重启加载，健康/就绪 200。范围证明提案随后已获批准，不重复申请文档发送许可。
同题真实请求 `492f42f4-d5c5-4f71-9a26-0844783dc43d` 已正确走知识 Goal、不再追问比较基准，
仍停在范围准入；分类修正与整体验收分别记录，不能关闭本项。

---

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 按负责人确认的顺序，先改善现有 Agent 的对话与任务完成能力，再单独加固认证；两阶段分别验收。

**Architecture:** 保留 Query Routing → Execution → Evidence → Analysis → Delivery。历史与澄清复用现有服务；执行复用 PlanExecutor 和已存在的 LangGraph 适配，不引入 DSH/RuoYi runtime、Java、第二个记忆库或编排器。认证阶段仍使用现有 Python 身份与授权边界。

**Tech Stack:** FastAPI、Pydantic、SQLAlchemy、Vue/Pinia、pytest/Vitest；不新增依赖。

## 已确认的范围与验收

目标为公司内部真实用户稳定使用。原始问题包括意图理解、多轮补充/更正/切换任务，以及工具失败后的恢复。认证缺口另批处理，当前不建设租户套餐、计费、插件市场或通用低代码平台。

2026-10-16 负责人补充：本次只做 PC，不开发移动适配，不设对照组或开展 A/B 优化实验；
直接完成功能，保留必要的正确性、安全、失败和开关回退测试。已授权继续实现 C 的恢复协议，
不再把重复确认作为开工条件。具体冻结合同见 `docs/api/pending_task_recovery_v1.md`。

当前基线 `df502a55`。本地覆盖备份 `logs/github-overwrite-20261016-202814/manifest.json` 说明此前切换远端代码时保存了未提交变更；根 `.env` 的两个 true 开关在当前 FeatureFlags 中不存在。旧快照只能作为差异与合同来源，不整包恢复、不把旧测试记录当新验收。

修改前检查所有调用方；每批新增行为先以合成回归复现，再修复。运行测试使用原 API 虚拟环境，但在隔离 worktree 内导入被测源码。所有恢复保留默认关闭、开关关闭回退、授权/来源/版本/预算/取消与无载荷失败，不依赖真实业务数据或模型来替代合同验证。

## 第一阶段：对话与任务执行

### A. 运行基线与已批准执行反馈恢复（当前批次）

**依据：** 当前类型配置不声明 `goal_execution_feedback_v1`；原执行反馈独立补丁及测试仍在 `.pytest_cache/executor-feedback-20261016/`。补丁对当前大多数调用方可应用，chat_service、local YAML、操作手册需手工对照。

**修改：** `apps/api/app/core/config.py`、`application/{goal_routing_service,multi_goal_execution_plan_compiler,current_orchestration_runtime,container,plan_executor,chat_service,goal_execution_resolver,goal_evidence_status,goal_delivery_projection,goal_knowledge_search_tool,goal_business_lookup_tool}.py`、`domain/retrieval/errors.py`、`.env.example` 和两个 YAML 镜像。恢复原反馈合同/ADR；更新 operating guide，不覆盖已有改动。

**测试：** 原 `test_goal_execution_feedback.py`、`test_goal_feedback_knowledge_runtime.py`、`test_web_search_goal_routing.py`、配置 fixture 与调用方回归。

1. 只恢复两个缺失测试文件和联网入口用例，运行证明当前缺口。
2. 逐段核对已有补丁，恢复既有接口内的能力准入、显式暂时错误一次恢复和安全错误投影；有冲突的调用方手工适配。
3. 默认关闭；本地验证配置采用负责人现有 true 意图，示例 false，完整镜像及依赖检查。
4. 验证启用、关闭、超时/预算、取消、权限/版本变更与失败结果不泄漏；冻结评估不得改动。
5. 输出任务独立补丁和实测结果，未通过门禁不推进下一批。

### B. 已批准任务上下文恢复与澄清闭环

**依据：** 先读归档中的 `semantic_task_context_v1` 合同、ADR、模块与测试，与当前 `goal_routing_service`、`route_clarification_service`、`server_memory_service`、`rewriter` 的真实调用核对，不直接替换整文件。

**完成标准：** 用户补充、纠正、切换话题、取消可被区分；原实体/需求字段保留，确定性槽位与授权优先。覆盖不同 Goal 和非日期条件，不绑定某个牌号或日期句式。运行版本与有效开关一致，格式失败不冒充用户语义不清。

### C. 待办展示与刷新恢复

复用现有 session/pending 持久化，先明确需要恢复的安全状态与授权读取方式；前端只渲染任务摘要、真实缺项与状态。不得持久化 bearer resume_token 到浏览器存储，不解析气泡当协议，不自动重跑查询。

已有合同不能表达的部分先形成具体 DTO/ADR 和测试方案供 Owner 审查，再实现；任何 SSE 字段改变同步所有既有合同来源与 parser。不要为恢复按钮另建会话系统。完成标准包含刷新、断线、会话切换、过期、撤权和版本变化。

**现有证据：** `sessions.py:list_messages` 只返回消息；`dialogue.ts:hydrateMessages` 不恢复 pending；
`SqlitePendingRouteStore.find_open` 已能按 actor/session 查唯一开放待办并处理过期；
`pending_state.py` 明确只保存 `resume_token_hash`。因此不能通过读取数据库找回原令牌，
也不能仅保存 pending ID 就视为续接授权。

**本批已按负责人授权实施的合同：**

| 边界 | 候选行为 | 必须保持的限制 |
| --- | --- | --- |
| 读取待办 | 原 session API 增加版本化投影，返回 none/awaiting_input/unavailable、非 bearer 的待办引用、版本、Goal 序号与名称、真实 missing requirements、原 expires_at | 查询前核验会话归属和能力；任务名称由 Goal 目录生成，不为展示解封原文，不返回 Grant、数据源内部信息或令牌哈希；响应 no-store |
| 恢复续接 | 用户点击“继续补充”，以当前登录会话对上述引用和版本请求换发一次凭据；经原 QR 服务与 store 的 CAS 完成，回复原 ClarificationResume 形状 | 当前 actor/auth-session/identity、授权与运行版本均须有效；换发废止旧令牌，不增加 attempt、不延长 TTL、不创建新任务、Grant 或查询；冲突返回重新读取，不自动重试覆盖 |
| 前端消费 | 当前 Pinia 会话内保存新凭据；显示目标、缺项和剩余有效状态，下一条用户输入走原聊天接口 | 不写 localStorage/sessionStorage，不解析消息文本，不因刷新重跑工具；会话切换不能串用凭据，身份改变立即清理 |
| 故障 | 过期/取消/已完成不换发，授权或版本不符安全拒绝，状态服务不可用明确显示暂不可恢复 | 不能把“状态未知”显示成无任务或成功；多标签页只有一代凭据有效，原 CAS 保持权威 |

实施前 store 没有“不消耗澄清次数的凭据换发”操作，不能冒用 `advance_goals` 造成刷新耗尽
澄清次数。本批已在原 Query Routing pending 协议内增加凭据 CAS 换发及同事务审计，不增加状态库。
普通 GET 不换发凭据；恢复 POST 需要同源请求约束和现有交互身份，不走部署管理员 API-key
兼容入口。实现已同步 `docs/api/`、shared-types、前端 API 类型，增加默认关闭开关及完整
四面配置。该合同不承诺恢复正在执行的工具；独立运行对象/事件续传需先证明现有记录不足。

验收至少覆盖：刷新后的有效待办、同账户其它会话、其它用户、重新登录、撤权、配置/发布变化、
过期、重复读取不续期、双标签页换发冲突、真实 ErrorEvent，以及换发/读取均不执行工具。

### D. 公司内部真实任务验收

使用负责人确认的脱敏任务与真实获准来源，分别验证目标理解、槽位提取、澄清续接、工具完成、引用对应、失败解释与延迟；直接验证功能，不设对照组或 A/B 实验，门槛由 Owner 决定。企业/产品介绍、记录查询及多轮补条件、纠正/切换任务、无资料/无权均须覆盖。

工具结果依赖字段只有业务语义明确后才绑定。前序“介绍企业/产品优势”示例不能据此发明跨工具字段。业务助手配置和外部 MCP 只在明确业务需要时另开有界批次。

## 第二阶段：认证加固（第一阶段验收后）

1. 校准现有 scrypt 参数与服务器资源，设计旧哈希登录后渐进升级及兼容验证；不批量重置密码。
2. 核验 HTTPS/代理/Cookie Secure、CSRF/Origin 与状态变更接口；覆盖合法同源、跨源拒绝及本地开发兼容。
3. 收紧部署 API-key 管理兼容面，保留当前受控 MCP/运维调用方；不能直接删 key 导致已有工具中断。
4. 公司已存在统一身份平台时，再明确 OIDC/SSO 与 MFA 接入，保留本地身份绑定、Capability、ScopeGrant；不引入 Java 或第二套授权。

第二阶段不因该计划而自动开启 SSO、替换身份库或改变现有数据权限。认证细节和相关回归在进入该阶段前单独核实。

## 交付与回退

工作区 `.tmp/p1`、分支 `codex/agent-delivery-phase1-20261016` 隔离实施；不自动 commit、push、合并或切流。每批先提供代码与验证结果，按 Owner 门禁推进。回退仅撤销该批增量并同步既有开关；保留备份、资料、索引、凭据与其他工作。

负责人已明确顺序及不新增框架/重复职责，尚未确认可独立解释具体执行恢复边界。首个待理解点：暂时检索故障可在原权限和预算内重试，缺业务条件、证据不足或权限拒绝不能靠重试解决。

## 本次实施状态（2026-10-16，隔离工作区）

- 已完成 A/B 的代码恢复与当前调用方适配，没有整包恢复备份。恢复前执行测试 28 项失败，
  语义任务测试因模块缺失无法收集；恢复后的执行反馈 43 项、相邻执行 108 项、
  语义/配置/原记录续接/会话/来源回归 133 项均通过。
- 理解、确定性 resolver、旧路由、澄清和冻结评测组合共 384 项：353 通过、31 按现有阶段
  门禁跳过，无失败；跳过不表示相应业务能力完成。冻结数据与标签未修改。
- 前端全量 133 个文件、900 项通过；TypeScript 检查通过。取消、真实错误优先及续答暂时
  故障后保留凭据在共享调用方中统一处理；处理详情不把取消标为工具失败或证据完成。
- 改动 Python 文件的 Ruff 检查通过；真实根 `.env` 的两个布尔开关及运行依赖校验通过，
  只构造配置、未创建模型或数据库 provider。新增文件与原来格式合规的修改文件已格式化，
  AST 对比确认逻辑不变；14 个基线文件原有的格式债务未混入本批清理，不能声称全仓格式门禁通过。
- 证据位于根仓库 `logs/agent-delivery-phase1-20261016/` 的本次 XML/日志；历史备份测试记录
  未复用为当前验收。C 仅为上述合同候选，D 未做真实模型、资料、浏览器或并发验收。
- 本轮未切换或重启 API，未 commit/push/合并；第二阶段认证加固未开始。产品仍不能宣称
  已完成刷新恢复、真实任务验收或内部稳定交付。下一判断是审查 C 的凭据换发边界并完成 D，
  第一阶段通过后再进入认证改造。

### 验证期间发生的主工作区变化

本轮没有修改主工作区后端源码。验证期间，根工作区 HEAD 从 `df502a55` 变为 `4d9fec0a`，
出现 188 个已跟踪文件的未提交变化；其中已恢复语义任务及执行反馈。来源的具体外部操作
不作推断。逐文件比较确认核心任务模块、路由续接与执行器采用同一机制，不能再次整包叠加。
差异证据：`logs/agent-delivery-phase1-20261016/parallel-source-overlap.json`。

旧隔离组合上的全量后端运行因此停止，日志保留、不计通过；没有给旧组合出具全量绿灯。
随后只读验证恢复后的主工作区关键聊天、语义、反馈和进度接线，使用源码前后摘要检查漂移；
结果单独存为 `current-root.xml`：115 项通过；前后全部后端 Python 源码摘要一致。
这不能代替其它未提交改动的全量验收。

处理详情的取消显示修复已生成独立两文件补丁 `logs/agent-delivery-phase1-20261016/panel-cancellation.patch`，
对当前根工作区 `git apply --check` 通过后已独立应用；它不要求再次恢复整套语义/执行代码。
恢复版本的前端全量 138 个文件、961 项通过，TypeScript 检查通过。
后续以负责人保留的恢复版本去重核对，保留界面、附件、模型和进度改动；未核对的组合不切流。
隔离分支保留为恢复差异与测试来源，不能整分支合入覆盖当前恢复版本。本轮主工作区交付仅为
这两文件 UI 修复及本计划；原有大批恢复代码不归为本轮新开发成果。

### 2026-10-16 本批 C 实施与接入

- 已在 `codex/pending-task-recovery-20261016` / `.tmp/pending` 完成原 pending 的摘要读取与
  原位凭据换发，以及 PC 对话待办提示。无新状态库、编排器、依赖、数据库 schema 或 SSE 字段。
- 通过逐文件摘要及换行核对，将 C 的 27 文件增量接回主工作区；追加共享追问状态展示 3 文件，
  认证接入后本轮合计 41 个文件。原未提交修改保留，接入前文件
  备份和 SHA256 见 `logs/pending-task-recovery-20261016/{before-integration,integration.json}`。
  该备份不含根 `.env`，未 commit/push/整分支合并。
- 本批后端相邻链路及冻结评估共 271 项通过、无跳过；专项覆盖 V2 条件、V3/V4/V5 文档与 V6
  主体续接、身份/版本失效、CAS 冲突、期限/次数不变、密文不变和审计失败回滚。
  真实验收发现正常追问也显示失败进度，现由共享消息组件消费 typed route=clarify 显示等待补充，
  真正 Error 仍优先；修复前 2 项复现，修复后组件 33 项通过。最终主工作区前端全量
  970 项、TypeScript 检查、PC 构建与 Ruff 检查通过，不改 SSE 合同。
  证据为同目录下本批 XML 和日志，不代表全仓后端测试或生产发布门禁。
- 根 `FF_V2_PENDING_TASK_RECOVERY_V1=true`，示例 false，两面 YAML 完整同步，实际根配置依赖
  校验通过。21:59 本地 API 已由原启动器重启，readyz 通过；没有执行数据库迁移或索引操作。
  回退为将根此开关改 false、local YAML 同步并重启，保留原实时聊天续接和既有任务。
- D 已使用负责人手动登录的交互身份验收两条原业务示例：企业介绍请求
  `b4b24a20-34e6-41a1-a9d2-124ee1f12934`（50.671s）与碳纤维优势介绍
  `eba9f2f2-7eae-480b-9d7e-0326e5154f4b`（57.703s）均走 doc、未拒绝、带来源引用和业务日期局限。
- 原记录查询 `d1073c72-f2e0-43a3-8f6c-e5f9f519f51b` 先追问日期，刷新后同一待办/期限保留；
  显式恢复后回复“7月份”，`720f38c5-7b0f-4f07-b561-375c7283cbf6` 仅追问年份，均未执行/检索。
  明确以“2026年”作为测试输入后，`b7c22b06-6372-4c50-89e0-67c67e0f0af5` 进入执行/检索，
  但因资料缺订单/销售日期字段安全拒绝，不能宣称已查得订单。没有猜测年份或以交期代替订单日期。
  实际 trace 未记录合并后的 standalone_query，因此不能用该字段证明逐字段绑定；合同回归覆盖原任务保留。
- 探索性“比较两份文档”请求 `8a14247b-4e78-4f92-9e61-4a30b2b0c63a` 被既有准入拒绝、未执行；
  注册能力与授权映射仍需另行核实，不能声称任意文档比较已完成。本轮未放宽规则、补实例分支、
  标注训练数据或修改冻结评估。这不是数据查询成功样本。
- 第二阶段已按原计划实现：scrypt N=16384/r=8/p=5 正确登录后渐进升级；凭据 CAS、成功记录和
  session 同事务，密码重置窗口拒绝旧凭据；Cookie 写与登录/退出统一 Origin 核验；
  staging/prod 强制 Secure/HTTPS 来源；部署 key 限定六项内容与运维能力。没有新增可关闭的安全绕过开关。
  单次核心内存约 16 MiB，8 次串行中位数 144.9ms，4 并发单次 145–148ms；
  `auth-scrypt-calibration.json` 是所选参数硬件校准，不是 A/B 实验。
- 认证主回归 197 项通过、1 项因宿主无符号链接权限跳过。Cookie 调用方 220 项首轮发现一处测试
  客户端的无正文 DELETE 缺 Origin；按真实浏览器请求补齐后，部门/新认证/恢复 33 项复验通过。
  各次 XML 按 testcase 身份去重并以最后一次覆盖：635 通过、0 未解决失败、1 跳过；
  见 `verification-summary.json`，它是相关套件证据汇总，不是一次全仓 pytest 运行。
- 认证 14 文件增量独立核对后接入，备份为 `before-auth-integration/`，清单为
  `auth-integration.json`。22:29 本地 API 已再次重启，readyz 通过；原登录会话 `/api/auth/me=200`，
  同源普通聊天成功，只读 MCP 实际读取 7 个目录条目，无迁移、重置密码或索引操作。
  真实 HTTPS/代理、企业 SSO/MFA 和生产负载未验收，SSO/MFA 未擅自接入。
- 本次已确认的负责人判断仅为 PC 优先、直接完成功能、复用五层和现有后端；尚未确认能独立
  解释凭据换发/版本失效。仍依赖 AI 的点是判断“进入执行”和“查得可信数据”的区别；
  下一步用带已审核订单/销售日期的真实资料验收数据结果，并核实文档比较的能力准入边界。

## 2026-10-17 续作清单：先 Query Routing，后 Execution

负责人要求重新整理剩余优化项，重点完善 Query/Router，再参考既有 DSH/OpenClaw
源码对标完善 Executor。先完成实现与自动验证，再安排真实业务验收；不把每个开发步骤
转交负责人手工试错。继续只考虑 PC、不做对照组，保留五层架构及现有授权、证据和回退门禁。
本节是后续实施清单，不表示所列能力已经实现或验收通过。

### 已有实现与本轮边界

- 复用已有紧凑语义候选、注册 Goal 语义目录、确定性 resolver、五类续答动作、
  服务端 pending 和刷新恢复；不再新增分类器、记忆库或顶层 Router。
- 当前 `PendingReplyDecisionV1` 只表达当前目标的一项条件更新。多条件更正、追加输出字段、
  指定修改其它目标和部分取消仍受 v1 合同限制；这是待补能力，不将其假称为已完成。
- 文档比较曾返回 `MULTI_GOAL_AUTHORIZATION_DENIED`。2026-10-17 已沿同一请求查明：
  无所选附件的请求被候选分配为 `knowledge.attachment_targeted_question`，随后被授权拒绝。
  普通请求暴露附件专用 Goal 是已复现的共享缺陷；不降低授权校验，先修复模型菜单与候选准入。
- 当前恢复只覆盖等待澄清的任务；正在执行工具的断线续跑没有由此获得保证。
- 订单/销售日期缺失属于资料/绑定和证据问题，不能由 Query 改写补造，也不能用交期替代。

### QR-1：理解、注册能力与准入闭环（首先定位并修复）

**调用方与文件：** `domain/query_routing/semantic_task_context.py`、
`domain/query_routing/goal_registry.py`、`application/goal_routing_service.py`、
`application/route_plan_service.py`、`application/authorized_scope_service.py`、
`application/goal_execution_resolver.py` 及原 Goal 编译器。

沿同一请求核对模型可见目录、语义候选、确定性解析、授权结果、执行能力绑定。
区分知识内容比较与业务指标比较、现有明细与统计、多输出字段与多个独立目标；
以成组失败用例确定共享缺陷后修改。缺主体/文档则沿现有选择续接，权限拒绝不回退到其它来源，
未支持能力不改写成问答。保留语义目录与运行能力的职责区分。

**验证：** 复用 `test_semantic_task_context.py`、`test_multi_goal_document_authorization.py`、
`test_multi_goal_document_clarification.py`、`test_goal_execution_resolver.py` 和
`test_goal_execution_feedback.py`；覆盖知识/业务比较、否定、显式资源选择、无能力及无权限。
完成标准是已支持且获授权的目标可准确交接，未满足前提的请求得到正确状态和下一步。

### QR-2：通用多轮任务更新（在原 Query Routing 内补齐）

复用原始需求与当前条件的服务端状态，明确支持同一回复中的多条件补充/更正、
追加输出字段、明确目标的修改与部分取消。模型提出结构化变更，原文片段与服务器目标身份
约束其作用范围；确定性 resolver 和原授权上界逐项核验。
先校验整组变更，再原子提交当前状态；出现歧义或不合法变更时不得静默应用部分内容，
明确失效的旧条件也不能继续用于执行。继续保留原始问题、其它目标、TTL、CAS 和审计。

**合同与文件：** 先在 `docs/api/semantic_task_context_v1.md` 和对应 ADR 中冻结版本兼容方案，
实现落在现有 `semantic_task_context.py`、`rewriter.py`、`goal_routing_service.py`、
`route_plan_service.py`、`route_clarification_service.py` 与原 pending store。
如需改变相邻层合同，先给出 ADR 与具体差异供负责人审查；不隐式扩展执行或授权责任。
只投影必要的受治理任务摘要，复用唯一 ContextPacket，不把全部历史重新发送给续答模型。

**验证：** 扩展语义任务、pending 与持久化测试，至少覆盖不同 Goal、非日期字段、
多目标隔离、多条件更新、字段追加、部分取消、冲突、撤权、版本变化、过期、模型故障与关闭回退。
至少一条复合更新经五层交付核对字段和引用；替身链路通过不等于真实模型业务验收通过。

**2026-10-17 审查后拆批：** 上述范围不能作为一次提示词改动完成，现有 v1 的
`target_ordinal / slot_type / value_span` 只能表达当前目标的一项条件动作。

1. **QR-2a：当前目标多条件更新。** 先冻结内部版本兼容和变更集合；原文片段逐项校验，
   同槽冲突不猜取值、校验完成后一次 CAS 提交。保留 TTL、原始需求、旧状态读取和单项回退。
   明确区分无效输入未提交、明确更正使旧值失效、并发提交失败；不靠循环调用单项接口假装原子性。
2. **QR-2b：输出字段追加。** 先核对已有字段合同、字段权限和执行消费者，明确可追加的字段身份。
   模型输出字段名称不是字段绑定；没有绑定的字段说明限制，不默默删除或扩权。
3. **QR-2c：指定其它目标及部分取消。** 先定义服务端目标身份匹配、依赖目标处理及终态投影，
   再修改原 pending 状态流；被取消目标不能继续执行，依赖它的目标不得偷偷脱离依赖执行。

以上逐批完成合同、失败/隔离回归和关闭回退；不新增会话编排器，也不把尚未实现的多动作称为可用。

### QR-3：失败下一步与可核对的决策记录（随上述修复完成）

通过现有 reason codes / trace 区分语义不确定、候选格式、缺条件、能力未支持、权限、
资源不可用与证据不足。用户提示说明可执行的下一步，真实系统故障不要求用户反复换问法。
沿原 request/trace 记录目标、缺项、动作、绑定与停止阶段；补齐多目标/续答路径的诊断一致性。
诊断默认只保留固定原因码、种类和受控标识，不为了填充 standalone_query 记录私有正文；
敏感参数核对沿原受限审计/回放边界。前端只消费类型化状态，不从气泡重新推断业务语义。

### EX-1～EX-3：Query Routing 自动门禁通过后继续 Execution

1. **执行合同与参数闭环。** 对照 DSH/OpenClaw 已研究的 schema 校验与 call/result 关联，
   核查原 Goal 编译器、resolver、工具发布清单和工具实际参数消费。
   已有依赖准入继续复用；不以 capability 同名或 `supports_goal_dependencies=true`
   代替工具确实读取依赖结果的证明。
2. **结果驱动的有界恢复。** 先保留当前知识检索一次原样重试。
   对确需修正参数或查询方法的失败，明确允许的错误类型、变更字段、总预算和停止条件，
   再沿原 Execution 扩展点实现；每次重验原授权、来源、实体、行列范围和版本。
   空结果、权限、缺业务条件和证据失败不得套用暂时故障重试；不引入自由模型工具循环。
3. **工具结果依赖与部分失败。** 只绑定已有输入/输出 DTO 明确定义的字段，
   验证前后步骤的身份、请求、版本、范围、结果有效期和实际消费。
   上游失败阻止依赖步骤，独立步骤保留可交付结果；取消和预算耗尽停止执行。
   未定义的业务字段先记为具体缺口，不根据企业介绍例子发明字段语义。

**复用文件与测试：** `plan_executor.py`、`multi_goal_execution_plan_compiler.py`、
`goal_execution_resolver.py`、实际注册工具，以及 `test_goal_execution_feedback.py`、
`test_goal_feedback_knowledge_runtime.py` 和原 DAG/工具契约测试。
新增运行行为先落实内部合同、真实开关、四面配置、审计、失败与关闭回退，
不重复建设调度器或放宽 Evidence/Analysis 核验。

### 验证及交付顺序

每批先复现成组失败、最小修复、相邻调用方回归、开关/失败/隔离验证，再更新操作手册。
Query Routing 的技术门禁通过后推进 Executor 代码；生产切流与阶段发布仍由负责人决定。
涉及公开 DTO/SSE 时同步全部合同来源与解析器；不修改冻结评测或把跳过算通过。
最终交付已完成/受限/未实现清单与一次业务验收脚本。
负责人届时核对真实问题含义、查询字段口径、原始记录和最终答案；AI 负责代码接线、
故障注入、回归和 trace 定位。资料缺字段等外部前提单列，不要求靠改变问法试过。

### 2026-10-17 计划审查与首批推进

审查基线：工作区 HEAD `0b04d77c`，其上另有前端及文档未提交修改；本批保留这些修改。
昨日测试汇总是历史相关套件证据，不能代表合并后的当前工作区全绿。整合报告中的冻结评测
仍有 1 个聚合失败（内部 3 个知识库变更用例）；发布门禁不能据此标为完成。

| 项目 | 当前事实 | 接下来 |
| --- | --- | --- |
| 基础理解和澄清 | 已有紧凑候选、一次修正、当前目标单项更正/取消/换题、服务端 pending 恢复 | 保留；推进 QR-2a，不重做分类器或记忆 |
| QR-1 资源前提 | 普通请求可误选附件 Goal，已复现并修复共享菜单 | 相邻路由/附件/授权回归；真实模型仍需验收 |
| QR-1 比较完整能力 | 附件误选根因已查明，不代表文档比较已能端到端交付 | 继续核对文档选择、知识内容与业务指标比较的映射和证据能力 |
| QR-2 多项任务更新 | v1 合同无法完整表达，尚未实现 | 按 2a/2b/2c 分批，不只增加提示词 |
| QR-3 诊断 | 已有候选校验及授权分阶段 trace，可定位本次问题 | 保持安全字段；不补录私有正文来填空 |
| EX-1～3 | 本轮负责人明确要求推进，已接入依赖类型合同、串行方法恢复、目录字段串联及部分失败隔离 | 在既定范围内验证；QR 剩余工作和整体发布门禁仍未完成 |
| 认证 | 昨日已接入基础加固，并非尚未开始 | 企业 SSO/MFA、真实代理/HTTPS及生产负载不在本批完成声明内 |

**本批依据与修改范围：** 请求 `8a14247b-4e78-4f92-9e61-4a30b2b0c63a` 的
query log 显示授权拒绝、未调用执行/检索；同 trace 的 `routing.goal_resolution`
显示附件定向问答 Goal。根因记录在此，不修改冻结评测或晋升训练标签。
三个合成问题类型 × 两个附件目标 × 修正成功/失败，共 12 个用例在修改前复现失败，
显式附件的 4 个开关兼容用例通过。修改仅在 `GoalRoutingService._prepare_candidate`
的普通理解分支收窄语义目录，复用原常量和候选校验；无需新增模块、配置、依赖或公开 DTO。
候选修正由模型重新生成且仍验原文，不能把非法附件候选直接改写成知识问答。

**本批验证结果：** 10 个相关后端测试文件共 289 项通过；最终语义测试和两份未修改的
冻结路由评测共 86 项通过。两次按 testcase 身份去重为 317 项通过、0 失败、0 跳过，
其中新增 19 项覆盖三类错误输入、两种附件目标、一次修正边界、正常业务/知识目标及附件开关兼容。
Ruff 检查、格式检查和 `git diff --check` 通过。证据位于
`logs/query-router-plan-review-20261017/{before,regression,semantic-evaluation}.xml`。
首次执行曾受 Windows 临时目录权限阻断，后改用本任务独立临时目录完整复跑通过；
不把环境错误或修复前失败计作通过。

另直接复跑知识库首次新增/替换/删除三个既有失败，仍全部失败：首次新增停留 `running`，
后两项缺已创建 revision。证据为同目录 `kb-baseline.xml`；本批没有更改知识库业务逻辑。
未重跑全量后端、前端及完整冻结套件，未完成真实模型/文档比较端到端验收，因此仅标记
QR-1 的附件菜单缺陷已修复，不能将 QR-1 全部、QR-2 或 EX 阶段标为完成。

**配置与回退：** 复用 `FF_V2_SEMANTIC_TASK_CONTEXT_V1`，核对根 `.env=true`；
依赖既有 Goal Routing、v2 理解、多目标入口及授权配置，完整依赖见语义 ADR。
本批没有重启 API、切流或提交合并；需 API 重启才加载代码。
关闭原旗并重启可回到兼容路径，但会一并停用原语义上下文能力；若只回退本次修复，
仅撤销普通菜单筛选补丁，保留当前工作区其它改动。两种回退均不改变数据或授权门禁。

当前仍需 AI 结合候选、授权及执行结果定位失败层；负责人独立判断这些边界的掌握程度尚未确认。
待理解点：模型候选错误、权限拒绝和执行失败为何要从同一 request 的相邻阶段分别核对。

### 2026-10-17 Executor 清单实施

负责人在本轮明确要求执行 Executor 清单，优先顺序据此调整。此授权允许在既有 Execution 内
推进，不表示 Query Routing 的剩余事项或发布门禁已完成。技术决策见
[Execution ADR](../decisions/2026-10-17-goal-execution-contract-recovery-binding-v1.md)。

| 清单 | 本批已接入行为 | 保留限制 |
| --- | --- | --- |
| EX-1 执行合同 | 编译逐边核对工具实际接受的载荷类型，请求绑定工具不能改发布声明；调用前重验结果身份、trace、载荷 hash 和消费者文档范围 | 只有明确定义并由生产工具消费的输入类型可串联 |
| EX-2 有界恢复 | 知识检索暂时故障在原一次恢复中可改用串行资料源读取；共用原查询、授权、版本、期限和总预算，串行读取间也检查取消 | 不对空结果、读取失败、权限/业务缺项/证据失败重试，不自由改写业务 Query 或换源 |
| EX-3 结果绑定 | 文档目录中的明确身份转为后一步真实 file_id 过滤；版本/身份不符、上游空或失败阻止依赖，独立成功结果保留 | 当前每库只支持一个精确文档；多个文档明确报不支持，任意 SQL/订单业务字段串联尚无合同 |

本批修改范围是现有 PlanExecutor、Goal 编译/调用上下文、知识工具、容器接线及开关；
没有新增运行框架、调度器、记忆存储、数据库结构或公开 Chat/SSE 字段。
保留本轮开始前的 Query/Router、认证、前端等其它工作区修改。

两项新增开关：`FF_V2_GOAL_EXECUTION_ADAPTIVE_RECOVERY_V1` 与
`FF_V2_GOAL_RESULT_BINDING_V1`，代码默认关闭，根 `.env` 和 local YAML 已明确为 true，
example 两面为 false 并附中文说明。前者依赖原执行反馈；后者还依赖文档目录。
本批尚未重启 API，因此运行进程不能据此视为已加载新代码。重启后生效；分别关闭并重启，
可回退到原样重试和独立知识查询，不删除资料、密钥、索引或 pending。

验证使用合成资料/模型和独立临时数据库，实际运行生产适配器及调度器。
覆盖逐边类型、发布声明、身份/hash/版本、默认关闭及四面配置、原预算/取消/失败停止、
目录字段真实消费、上游失败阻止依赖和独立结果保留。自适应恢复另经过真实代码中的
Evidence、Analysis 和引用交付链；这不代表真实提供商准确率或公司资料业务验收通过。
本地证据目录为 `logs/executor-contract-recovery-20261017/`。

本批最终验证：新增验收文件 36 项通过；相关后端、容器/配置和冻结执行/路由评测的各次
XML 按 classname/name 去重并采用最后结果，共 308 项通过、0 失败、0 跳过。
这是受影响套件汇总，不是一次全仓 pytest。前端 Vitest 为 140 文件、1006 项通过；
本批 13 个 Python 文件 Ruff 检查及格式检查、`git diff --check` 通过。
最终新能力证据为 `completed.xml`；其它证据为 `regression.xml`、`evaluation.xml`、
`wiring.xml`、`final.xml`、`last-boundary.xml`、`cancel-final.xml`、`cardinality.xml`。
开发中合成快照/时钟/临时目录问题已修正并复跑；不修改冻结标签或降低失败门槛。

当前仍未运行全量后端/完整冻结验收，上一批已确认的三个知识库变更失败没有由本批修复；
不可据此宣称整体可发布。真实业务验收可集中检查：普通企业问答、单文档目录→依据该文档
回答的串联、多个独立目标中的局部失败；按同一 request 核对实际工具、范围、证据和引用。
负责人已明确要求这三项 Executor 优化；其对“上游授权结果不能扩大消费者权限”的独立判断
尚未确认。下一步用一个跨文档越界的故障 trace 核对该边界。

### 2026-10-17 Executor 审查后收尾

负责人授权继续，并明确批准目录依赖的 Evidence/Analysis 交接 ADR。本批实际补齐：

- 共享检索三个授权等待返回后的取消检查，覆盖串行和并发；不另建取消机制。
- 目录→精确检索→Evidence→声明核验→带引用回答的显式版本交接，保留原依赖与授权。
  交付前复核当前目录；时间推进不构成身份变化，撤权/版本变化仍抑制结果。
- 共享业务 Delivery 对既有 missing_fields 的缺项提示，覆盖订单、复合结果与报告。

本批相关测试去重 427 项通过；最终目录套件为 27 项，业务套件 56 项；完整范围与证据见
[审查报告接续](../reports/2026-10-17-tool-invocation-chain-audit.md)。
这只完成当前 EX 批次的已批准实现及相关自动验证，不代表整个计划或生产验收完成。
QR-2 与数据库范围参数继续保留未完成标记，不修改冻结基线或掩盖既有知识库变更失败。

负责人已提供销售 Oracle 字段核对。原始源和 LF_CESHI 必须隔离；订单日期归期已确认，
成交方式、采购价/额、交期和单位/币种尚不能擅填。订单头总额不能按商品明细重复累加。
已据此形成[具体数据库范围合同提案](../decisions/2026-10-17-governed-order-range-parameters-v1.md)，
待跨层合同审查；没有将原数据库范围 unavailable 守卫直接放开。

本批复用结果绑定开关（本地 true / 示例 false）及原反馈、目录依赖；重启后加载，
关闭结果绑定并重启回退至独立查询。未重启、提交、合并或切换流量。

### 2026-10-17：范围合同批准后的实施接续

负责人已明确批准 `2026-10-17-governed-order-range-parameters-v1.md`。产品/订单日期参数、
固定 SQL、请求字段投影、双粒度结果和业务 Evidence/Analysis/Delivery v2 已接入原五层链。
复用原执行器、只读控制、授权、取消、审计和引用；新旗本地 true，示例 false。
此前“范围参数等待 ADR 审查”的状态已更新，QR-2 多条件更正仍未在本批扩展。

实际配置核对：validation_snapshot + 空 Query Catalog，原始范围能力保持不可用。
原始源档案/目录准入及真实 Oracle/已登录页面验收仍待完成；没有自动切源或宣告上线。
测试及运行前提详见 [范围查询合同](../api/governed_order_range_v1.md) 与调用链审查报告末尾。
