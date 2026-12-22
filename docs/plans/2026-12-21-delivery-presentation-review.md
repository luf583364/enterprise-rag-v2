# Delivery 专项审查与优化方案

2026-12-21 · 方案待评审 · 桌面对话优先

**先保证同一份结果在接收、完成、重开和复制时保留相同的业务信息，再按用户要求决定正文、表格、图表和报告的主次。** 简单问答直接给答案。只有确实存在多个层次时才加标题。过程归 Trace，依据跟随事实，交付物单独提供。

## 证据范围

基线为 `codex/supervisor-delivery-b` 的 `e7662586` 加审查时的工作区改动。以下是源码和现有合同、测试的静态核对。行号指审查时的工作区。未运行新测试、真实请求、外部模型、数据库或导出任务，未验证运行进程已加载的开关。条件性风险需用同一请求的事件、最终视图和历史响应复核。此次仅编写方案。

截图来自对比演示，生成器 `.tmp/verification/trace-compare/20261221/after.mjs:67` 用通用的 `compare-*` 和 `summary` 标识构造单块，未提供标题。它能触发前端默认样式，不能代表实际知识问答。后续演示应复用真实投影器产生的脱敏合成样本，并醒目标明样本性质。

## 一、已有能力及边界

| 范围 | 已有实现 | 继续沿用 |
| --- | --- | --- |
| 知识与复合问答 | [问答合同](../api/answer_view_model_v1.md)、[知识块](../../apps/api/app/application/delivery/knowledge_answer_blocks.py#L301)、[复合投影](../../apps/api/app/application/delivery/goal_composite_delivery_projection.py#L104) | 已有短答、按主体分节、去重、核验结论前置、表格逐行来源。保留步骤顺序与例外，不按句长重新推断业务含义。 |
| 附件和资料范围 | [全文](../../apps/api/app/application/delivery/attachment_full_text_delivery.py#L135)、[定向范围](../../apps/api/app/application/delivery/attachment_targeted_delivery.py#L405)、[访问复核](../../apps/api/app/application/delivery/attachment_delivery_access.py) | 按请求呈现已有能力声明，旧文档保留兼容。定向片段、全文分析、仅预览行必须可区分。 |
| 分析和查数 | [分析投影](../../apps/api/app/application/delivery/governed_sales_delivery.py#L327)、[装配](../../apps/api/app/application/bootstrap/container.py#L1830)、[聊天兼容表格](../../apps/api/app/application/conversation/chat_service.py#L6028) | 已有按请求选择简答、指标、图、表的分支。区分聊天组合开关、结构化查询入口和兼容文字路径。 |
| 流、回看与复用 | [事件合同](../api/delivery_stream_v1.md)、[解析器](../../apps/web/src/utils/sseParser.ts#L169)、[会话读取](../../apps/api/app/api/sessions.py#L309)、[复用](../../apps/api/app/application/delivery/presentation_reuse.py#L124) | 保留请求身份、内容哈希、权限、事件顺序、终态与历史兼容。旧日期提示允许按合同重排，原结果不改写。 |
| 报告和文件 | [标准报告](../../apps/api/app/application/delivery/report_snapshot_v4_export.py#L70)、[旧报告投影](../../apps/api/app/application/delivery/report_delivery_snapshot_v1.py#L243)、[复合目标 HTML](../../apps/api/app/application/delivery/goal_report_html.py#L8)、[工作簿范围](../../apps/api/app/application/delivery/bounded_agent_delivery.py#L102) | 标准 V4 已基于同一快照生成 HTML、PDF、XLSX、CSV。其他路径有各自的合同。保留版本、权限、限制、下载状态和失败重试。 |

## 二、最值得先解决的问题

**先分清两种“流式”。** [视图收集器](../../apps/api/app/application/delivery/delivery_view_stream_v1.py#L47)暂存完成事件，在收齐上游事件和完整视图后才按条件拆块发送。这一路主要改善分段阅读，不能提前拿到首条业务结论。[已核验章节](../../apps/api/app/application/delivery/goal_verified_section_delivery.py#L35)可以在授权复核后提前交付，已经发出章节时收集器会跳过重复拆块。优化体验时分别测量首条真实进度、首段可读答案和完整结果到达的时间。不要靠延长打字动画模拟提速。

### P0 · 同一结果的业务信息可能随呈现路径改变

**1. 报告核心指标在分块交付时可能消失。** [后端构造](../../apps/api/app/application/delivery/governed_sales_delivery.py#L1070)在 V4 且非仅报告时可以附带独立的 `report_summary`。它和普通 `blocks` 是两个字段。[分块发送](../../apps/api/app/application/delivery/delivery_incremental_stream_v1.py#L14)只拆普通内容块。[对话状态](../../apps/web/src/stores/dialogue.ts#L1247)收到分块时清空当前视图，最终视图到达后仍可能保留草稿。[消息分支](../../apps/web/src/components/MessageBubble.vue#L343)对多数已有草稿的回答继续使用 [草稿渲染器](../../apps/web/src/components/delivery/DeliveryDraftRenderer.vue#L131)，最终视图只提供资源。[报告指标区](../../apps/web/src/components/delivery/AnswerViewRenderer.vue#L303)又要求非资源模式。

触发条件为有独立报告摘要、有可拆正文、增量协商成功且实际发出分块。风险是报告摘要中的专属指标、质量与限制在当前页缺席，重开后出现。普通块可能含相同的部分数字。仅报告、无可拆块、已输出核验章节或关闭增量的情况应分开测。尚未复现实际线上丢失。

**2. 数据截止时间和进度显示耦合。** [消息组件](../../apps/web/src/components/MessageBubble.vue#L348)在桌面对话传入外部状态，[最终视图](../../apps/web/src/components/delivery/AnswerViewRenderer.vue#L284)把截止时间放进受该开关控制的标题区。[草稿](../../apps/web/src/components/delivery/DeliveryDraftRenderer.vue#L140)却单独显示它。[历史读取](../../apps/web/src/stores/dialogue.ts#L1448)只还原最终视图。对带 `data_as_of` 且其他位置无等价说明的答案，回看可能缺少业务时点。应把截止时间从执行状态中独立出来，避免重复和缺失，区分消息时间、报告生成时间与数据截止时间。

**3. 复制结果依赖当前页面结构。** [复制工具](../../apps/web/src/utils/copyPlainText.ts#L22)克隆 DOM，展开所有折叠、去掉状态和按钮、恢复 Markdown，再以引用 ID 追加目录。[消息组件](../../apps/web/src/components/MessageBubble.vue#L79)仅在错误时另补状态。收起的明细可能全部进入剪贴板，仅出现于状态区的限制可能遗漏，正文序号和来源 ID 也未必一致。应优先从已核验视图按阅读顺序复制，保留必要限制、单位、时点、已引用来源及原编号。多表与长明细另提供“复制表格”。中断时只复制已接收内容并明确未完成。

### P1 · 让回答符合用户提问的形式

**4. 简短答案会套用报告标题。** [桌面入口](../../apps/web/src/views/DialogueView.vue#L1192)统一开启 `report-mode`。它同时影响对话外观、状态和内容装饰。[后端通用规划](../../apps/api/app/application/delivery/delivery_planner_v1.py#L307)可显式给出 `delivery.summary`，由[投影器](../../apps/api/app/application/delivery/answer_view_projector_v1.py#L848)翻译。即使未提供标题，[前端通用分支](../../apps/web/src/components/delivery/DeliveryNarrativeBlock.vue#L175)也会补“摘要”，[图标映射](../../apps/web/src/components/delivery/DeliveryNarrativeBlock.vue#L33)默认使用统计图。因而只删一个字符串解决不了两条路径。

现有[知识问答专用分支](../../apps/web/src/components/delivery/DeliveryNarrativeBlock.vue#L161)已经支持无标题正文。[测试](../../apps/web/src/components/delivery/AnswerViewRenderer.test.ts#L28)明确覆盖这一点。建议把桌面布局和报告内容样式分开，普通短答不补标题及装饰。保留用户要求的摘要、正式报告章节和真实业务小标题。

**5. 明确要求表格时，表格仍可能折叠。** [分析投影](../../apps/api/app/application/delivery/governed_sales_delivery.py#L418)在聊天组合生效时识别表格和图表请求，随后[统一将明细表标为 details](../../apps/api/app/application/delivery/governed_sales_delivery.py#L458)。[前端](../../apps/web/src/components/delivery/AnswerViewRenderer.vue#L160)会折叠该表。建议表格为主时直接展示合规预览，图表为主时折叠支撑明细，图表无法生成时露出可用的表。保留预算、超限与数据不全提示。不要从自然语言再次猜测用户意图。

**6. 查依据要额外找一次。** [知识正文](../../apps/web/src/components/chat-home/SafeInlineText.vue#L16)把编号排成上标。[段落按钮](../../apps/web/src/components/delivery/DeliveryNarrativeBlock.vue#L164)显示 N 项但定位到第一项。[底部](../../apps/web/src/components/AnswerFooter.vue#L43)按来源分组，多项进入处理详情。已有[表格单元格](../../apps/web/src/components/delivery/DeliveryTableBlock.vue#L66)能直接定位指定引用。建议正文也可键盘直达已验证编号，按段查看时列出本段依据，底部仅保留全答来源。资料份数与引用处数分开计。只使用已有引用目录和块绑定，用户文字、代码、非法编号不自动变链接。

**7. 覆盖范围和主张来源有精度风险。** [通用规划](../../apps/api/app/application/delivery/delivery_planner_v1.py#L244)的摘要绑定可能包含全答证据，[投影器](../../apps/api/app/application/delivery/answer_view_projector_v1.py#L112)先取该绑定的引用，再截取允许展示的主张。全答目录可以完整保留，但要单独验证摘要的局部依据范围。无法证明逐句映射时只展示段落或全答来源，不能按关键词猜引用。

### P2 · 降低后续维护成本

**8. 展示规则散布在标识、中文标题和组件内。** [知识正文判定](../../apps/web/src/components/delivery/blockRegistry.ts#L11)、[核验章节](../../apps/web/src/components/delivery/VerifiedSectionsRenderer.vue#L46)、[知识表格](../../apps/web/src/components/delivery/DeliveryTableBlock.vue#L14)分别读取不同 ID 前缀。叙述组件还靠“一句话结论”等显示文字选图标和底色。先集中已有判定并补兼容测试。若现有字段无法表达作用，再评审显式类型或能力声明，保留旧版读取。禁止用文案、标题长度或首行内容推断业务类型。

**9. 兼容回答与报告需要单独验收。** [消息模板](../../apps/web/src/components/MessageBubble.vue#L342)还支持核验章节、业务卡片、纯 Markdown、独立表格和文件。复合目标 HTML 也有独立样式与引用格式。应统一用户可见的标题层级、时间、单位、缺口和来源规则，保留不同载体各自的排版。未发现足以认定导出数值错误的证据。

## 三、四个参考产品怎样用到本项目

| 一手资料 | 可核对的做法 | 项目落点 |
| --- | --- | --- |
| [Codex App Server](https://developers.openai.com/codex/app-server/) | 区分过程消息、可继续的回答和最终回答，消息增量与工具进度有独立事件。 | 保留现有行内 Trace。完成后可展开过程，答案不复述执行步骤。不能根据进度完成提前宣布业务结果完整。 |
| [Claude Code 输出风格](https://code.claude.com/docs/en/output-styles)、[交互模式](https://code.claude.com/docs/en/interactive-mode) | 可选 Concise 风格让结果先出现，详细执行记录按需查看。 | 默认短问短答，解释型任务再分节。影响结论的限制必须保持可见。 |
| [DSH 消息组件](https://github.com/deepseek-ai/deepseek-harness/blob/841f76d3c51966375ebed9b25512ebce4ac02079/packages/client/ui-chat/src/client/chat/AssistantMarkdown.tsx)、[架构](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md) | 正文组件接受流式状态，区分实时流和持久化结果。 | 同一阅读区域连续更新，块身份稳定。最终结果核对后补齐业务信息，重开无需重新播放。 |
| [RAGFlow 正文与引用源码](https://github.com/infiniflow/ragflow/blob/main/web/src/components/markdown-content/index.tsx)、[快速入门](https://github.com/infiniflow/ragflow/blob/main/docs/quickstart.mdx) | 正文标记关联证据片段，支持预览和打开原文。 | 使用现有 CitationItem 与授权预览。先提供准确跳转，再评估悬停预览，避免堆叠来源按钮。 |

以上为文档与源码对照。没有对四款产品做并排实机测试。借鉴交互方式，继续遵守本项目的证据核验、数据权限和发布版本约束。

## 四、建议的桌面阅读效果

| 用户请求 | 首屏 | 需要时再打开 |
| --- | --- | --- |
| 问候、写作、改写 | 直接回复或交付改写正文 | 有实际执行记录才提供过程 |
| 单一事实 | 一句结论，引用紧随事实 | 对应原文、版本和定位 |
| 制度、办理流程 | 适用条件与有序步骤，关键例外紧邻步骤 | 背景材料 |
| 多文档或多主体对照 | 可比较时用表，单位和缺项在对应位置 | 每一行的依据 |
| 查一个数 | 数值、单位、期间和必要的范围限制 | 明细、计算口径 |
| 查清单、明确要表 | 直接看到表头和首批行，标出预览与总量 | 更多行、可用导出 |
| 趋势分析 | 核验结论和图，缺少图时优先用合规表格 | 支撑明细 |
| 附件摘录或全文分析 | 按用户要求的内容排列，片段分析标明范围 | 原件与定位 |
| 正式报告 | 仅报告模式给文件状态与操作。带解读模式保留规定的核心指标、质量与限制 | 报告预览、可用格式、失败重试 |
| 部分完成、拒绝、无结果、中断 | 说明已得到什么、缺什么、可以怎么做。区分零值、无记录、无权限和未完成 | 技术诊断和请求编号 |

## 五、实施顺序与验收

1. **先建立可核对样本。** 从现有后端投影生成脱敏合成视图，保留请求形态、引用目录、分块、最终视图与历史 DTO。先复现截图中的通用块，再与实际知识块并排。新案例放入常规测试，冻结评测不动。
2. **第一批收口核心信息和短答。** 复用现有 Vue 组件，把时点、报告指标与资源状态从正文草稿分支中独立出来，确保只展示一次。正文使用已验证块稳定更新，不在结束时粗暴重挂整条消息。对通用短答同步调整规划与渲染。第一轮交付前后对照，先看知识短答、表格请求、带摘要报告。
3. **第二批处理引用、表格和复制。** 依照既有形态、块顺序和可见性决定首屏。正文与表格共用现有来源打开逻辑。复制按同一份视图输出，保留关键限制，避免加入按钮、Trace 与未交付内容。
4. **第三批检查兼容入口与导出。** 对照业务卡片、旧会话、附件、复合报告和四种标准报告格式。优先复用现有字段。只有明确证据表明无法表达语义时，另行评审合同变更，同步 Python、共享类型、解析器、历史兼容及回退。

| 回归组 | 最低验收条件 |
| --- | --- |
| 普通聊天与知识 | 旧通用块、真实结构的知识块、用户明确要求摘要三组分开测。前两组无强加图标和标题，第三组保留有意义的栏目。 |
| 交付过程 | 分别验证无增量、分块、核验章节、报告预告、停止、断流。结果只出现一次，滚动位置、选区、已展开明细稳定，未完成结果不能正式导出。 |
| 报告与时间 | 同一 V4 样本分别跑非仅报告、仅报告、无正文、文件失败。逐项比对核心指标、质量、限制、截止时间与可用操作。区分“有分析，文件失败”和“整个回答失败”。 |
| 引用 | 两份资料三处引用、首个可见编号非 1、同源不同页、表格、权限撤回。检查鼠标与键盘定位、目录顺序、复制后可核对性和越权拒绝。 |
| 业务结果 | 明确要表、仅要图、图不可用、超行预算、缺失月份、零基数、单位未知。核对主结果首屏可见，未知值不变成零。 |
| 历史和导出 | 从同一快照逐项对照桌面完成态、重开、复制、预览、HTML、PDF、XLSX、CSV。按格式核对相应数值、单位、行数和范围，避免要求所有载体排版相同。 |

**约束与回退。** 不新增模型改写、第二条编排链或第二套引用目录。保持五层职责。前两批优先不改协议，按相互独立的展示与投影变更回退。历史结果、快照、审计与用户数据保持原样。真实环境验收前确认实际加载版本、功能开关和授权范围，独立记录合成回放与真实业务结果。
