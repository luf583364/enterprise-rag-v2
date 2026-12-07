# 最终正文：源码对照、链路定位与模型实验

2026-11-11。范围是最终正文的自然表达和桌面阅读。Markdown 指正文中按需出现的表格、代码和流程图；文件交付是独立能力。连接状态和附件识别另见[第一批记录](2026-11-11-answer-presentation-batch-1.md)。

**结论：**普通聊天原文的组织主要由模型决定；文档核验会影响候选如何修订，Delivery 决定已核验内容的顺序和显示形态；前端决定已有结构是否容易扫读。一个同模型的三题对照没有证明全局加表达提示能改善阅读。一个真实附件样例则明确定位到模型在核验修订时把核心段扩成材料介绍，后续交付照实保留。两种问题宜分别修。

## 三个上游项目的已读源码

源码固定在 DSH `fcc0ad462172522aaf5c93a7b2e01f6b9f0b0159`、PI `473515f9c297c75cf2c3ebb3ba027049ed836d27`、RAGFlow `b65b7ec3ece1a52ae71f1d967b9142fa90fa8383`。以下只描述所查入口和配置。

### DSH（DeepSeek Harness）

- **生成前：**[system-prompt](https://github.com/deepseek-ai/deepseek-harness/blob/fcc0ad462172522aaf5c93a7b2e01f6b9f0b0159/packages/core/system-prompt/src/index.ts#L437) 默认加入 Harness 身份和运行环境，persona 前后缀由宿主选择；[SDK preset](https://github.com/deepseek-ai/deepseek-harness/blob/fcc0ad462172522aaf5c93a7b2e01f6b9f0b0159/packages/bundle/sdk-app/cordis.patch.yml#L1) 使用 coding agent 身份。[文件交付指引](https://github.com/deepseek-ai/deepseek-harness/blob/fcc0ad462172522aaf5c93a7b2e01f6b9f0b0159/packages/deliverables/deliverable-file-references/src/index.ts#L12) 对接入这个插件的宿主明确说：优先在最终回答中展示主要结果和简短解释；便于独立使用时才用 present 发布文件。这条指导通过系统提示词注册，发生在生成前。
- **生成及内容协议：**[assistant-stream](https://github.com/deepseek-ai/deepseek-harness/blob/fcc0ad462172522aaf5c93a7b2e01f6b9f0b0159/packages/core/agent-loop/src/assistant-stream.ts#L117) 组装内容块，文本、推理和工具块各有语义；[agent loop](https://github.com/deepseek-ai/deepseek-harness/blob/fcc0ad462172522aaf5c93a7b2e01f6b9f0b0159/packages/core/agent-loop/src/agent.ts#L566) 将这些块组成并保存为 assistant message，无待执行工具时完成该轮。所查默认核心路径未见统一正文润色调用。
- **后处理及渲染：**[助手节点](https://github.com/deepseek-ai/deepseek-harness/blob/fcc0ad462172522aaf5c93a7b2e01f6b9f0b0159/packages/client/ui-chat/src/client/conversation-nodes/assistant.ts#L178) 将收到的 assistant 内容转换为界面块。[GFM / CJK parser](https://github.com/deepseek-ai/deepseek-harness/blob/fcc0ad462172522aaf5c93a7b2e01f6b9f0b0159/packages/client/ui-primitives/src/markdown/parse.ts#L26) 与 [增量 Markdown 渲染](https://github.com/deepseek-ai/deepseek-harness/blob/fcc0ad462172522aaf5c93a7b2e01f6b9f0b0159/packages/client/ui-primitives/src/markdown/MarkdownText.tsx#L70) 保留段落、列表和表格等语义；完成态额外支持数学。[AST 到 React](https://github.com/deepseek-ai/deepseek-harness/blob/fcc0ad462172522aaf5c93a7b2e01f6b9f0b0159/packages/client/ui-primitives/src/markdown/render.tsx#L1) 处理呈现，不补写用户答案。
- **证据边界：**默认插件组合和代码行为有依据。此前本机 DSH 会话记录没有完整有效系统提示词，不能推定它和该公开版本逐字相同，也不能推断任何宿主都开启文件交付。

### PI

- **生成前：**[coding-agent 提示词](https://github.com/earendil-works/pi/blob/473515f9c297c75cf2c3ebb3ba027049ed836d27/packages/coding-agent/src/core/system-prompt.ts#L88) 包含具体基础规则 `Be concise in your responses`，允许工具、项目上下文、技能和调用配置补充指导。所查规则不规定统一回答目录。
- **生成及内容协议：**[agent loop](https://github.com/earendil-works/pi/blob/473515f9c297c75cf2c3ebb3ba027049ed836d27/packages/agent/src/agent-loop.ts#L251) 流式生成，工具请求进入工具循环，结果回到下一步；`finishTurn` 是可选扩展。[消息类型](https://github.com/earendil-works/pi/blob/473515f9c297c75cf2c3ebb3ba027049ed836d27/packages/ai/src/types.ts#L430) 用 TextContent、ThinkingContent、ToolCall 等区分同一助手消息的组成，不要求普通文本先成为报告事实 DTO。
- **后处理及渲染：**[终端助手组件](https://github.com/earendil-works/pi/blob/473515f9c297c75cf2c3ebb3ba027049ed836d27/packages/coding-agent/src/modes/interactive/components/assistant-message.ts#L1) 分开呈现文本和推理，正文交给 [TUI Markdown](https://github.com/earendil-works/pi/blob/473515f9c297c75cf2c3ebb3ba027049ed836d27/packages/tui/src/components/markdown.ts#L600)，其段落、代码、列表、表格各有渲染分支。所查代码没有通用后置改写正文的默认步骤。终端支持这些结构不等于所有 PI 宿主都支持图表或独立文件预览。

### RAGFlow

- **生成前：**知识库 Ask 入口采用 [ask_summary](https://github.com/infiniflow/ragflow/blob/b65b7ec3ece1a52ae71f1d967b9142fa90fa8383/internal/rag/prompts/ask_summary.md#L1)：根据知识回答、数字不能编造、部分相关要说明差异并给出最接近的信息、用用户语言输出 Markdown。[Ask 接线](https://github.com/infiniflow/ragflow/blob/b65b7ec3ece1a52ae71f1d967b9142fa90fa8383/internal/service/ask_service.go#L205) 注入检索结果并调用模型，专用 Ask 入口关闭 thinking；这是该入口的设置。常规聊天 [chat pipeline](https://github.com/infiniflow/ragflow/blob/b65b7ec3ece1a52ae71f1d967b9142fa90fa8383/internal/service/chat_pipeline.go#L932) 则用 Chat 配置的 system 模板注入知识，按需加入引用提示；[引用提示](https://github.com/infiniflow/ragflow/blob/b65b7ec3ece1a52ae71f1d967b9142fa90fa8383/internal/rag/prompts/citation_prompt.md#L1) 规定来源标记及粒度。画布 LLM/Agent 使用节点自身配置。
- **生成及内容协议：**[Chat 结果合同](https://github.com/infiniflow/ragflow/blob/b65b7ec3ece1a52ae71f1d967b9142fa90fa8383/internal/service/chat_pipeline.go#L91) 分离 answer、参考来源、流结束等信号；流式和非流式都能形成最终结果。画布 [LLM 内容输出](https://github.com/infiniflow/ragflow/blob/b65b7ec3ece1a52ae71f1d967b9142fa90fa8383/internal/agent/component/llm.go#L995) 分开输出 content、thinking、model 等；普通内容保留，显式 JSON / OutputStructure 才清理围栏等。仅 OutputStructure 校验预期顶层键，并在失败时最多重试一次；源码明确没有深层类型或事实保证。
- **后处理及渲染：**知识库 Ask 和 [Chat 引用装饰](https://github.com/infiniflow/ragflow/blob/b65b7ec3ece1a52ae71f1d967b9142fa90fa8383/internal/service/chat_pipeline.go#L2970) 可补引用和参考信息。画布 [可选 Citation Plus](https://github.com/infiniflow/ragflow/blob/b65b7ec3ece1a52ae71f1d967b9142fa90fa8383/internal/agent/component/agent.go#L656) 可额外调用模型加引用，作用与通用润色不同。[Message 节点](https://github.com/infiniflow/ragflow/blob/b65b7ec3ece1a52ae71f1d967b9142fa90fa8383/internal/agent/component/message.go#L232) 求值已配置的模板；[格式和附件渲染](https://github.com/infiniflow/ragflow/blob/b65b7ec3ece1a52ae71f1d967b9142fa90fa8383/internal/agent/component/render.go#L96) 区分 Markdown、HTML、纯文本，Markdown 主体保留，可附下载入口。[Web Markdown 组件](https://github.com/infiniflow/ragflow/blob/b65b7ec3ece1a52ae71f1d967b9142fa90fa8383/web/src/components/markdown-content/index.tsx#L93) 用 react-markdown、插件、净化和自定义组件展示正文与来源。
- **证据边界：**这些是所查 Go 及 Web 代码。没有运行 RAGFlow 私有部署或比较多个模型。不同入口有不同强度的输出约束，不能把工作流 Message 模板说成所有聊天都使用的固定排版。

**可借鉴的机制（推论）：**生成前只告诉模型与当前任务相关的表达和约束；生成后让结构完整地走到用户界面。普通解释可用段落或列表，真正有共同维度的比较可用正文表格，有先后或分支的任务可用步骤或流程图。独立文件按用户意图交付。源码能说明这种分工，不能证明三个系统在相同问题上自然程度一定更高，也不能把模型本身、上下文质量和随机性排除。

## 本系统的因果核对

| 路径 | 具体实现与证据 | 对当前问题的解释 |
| --- | --- | --- |
| 普通聊天、改写、解释 | `api/chat.py:818` 在旗标和活动 run 存在时接入 BoundedChatAgent，若干确定性路径仍直接执行旧 handler。 `application/orchestration/bounded_chat_agent.py:80` 的现行系统提示词约 5,349 字符，已要求非执行性问题直接回答，同时无条件包含附件表达段。无来源/业务操作的末尾分支 `:1619` 取模型最后一条文本发 `answer_delta`。 | 三题模型对照的长段落、结尾重复在原始返回里已经存在。该路径的纯文本分支不重写正文；全量附件规则是否挤占普通聊天表达，尚未单独验证。 |
| 受控附件总结 | `submit_attachment_analysis` 提交草稿，事实与需求覆盖核验通过后才可交付。未通过的候选可做定向修订。`application/delivery/delivery_planner_v1.py:200` 按已核验文档内容决定摘要、表格和发现顺序；`answer_view_projector_v1.py:416` 投影标题、正文、项目和说明，兼容 Markdown 自 `:453` 生成。 | 本次有明确样例证明生成阶段写了重复铺垫、核验触发重写、程序保留内容并加标签。程序对结构仍有影响，例如文档 `items` 投影时统一用无序项目；普通 Markdown 中直接生成的有序列表另当别论。 |
| 知识库 AnswerService 的文本生成路径 | `application/orchestration/answer_service.py:717` 组装证据后调用 `domain/generation/grounded_prompt.py:17`。该 prompt 明文要求以“结论：”开头，举“文件概览／核心发现／行动建议”为栏目示例；分析类正则命中时还要求先写分析框架。非流式正文只在证据冲突或覆盖不足等分支替换或追加受控内容（`answer_service.py:279`）。 | 这是实际存在的模板压力，足以解释该入口为什么倾向固定目录。没有把它当成本轮普通问答或附件案例的生效提示词，也没有认定每个知识库请求都从该入口通过。 |
| 前端 | `stores/dialogue.ts:1248` 和 `stores/chat.ts:360` 分别接收正文和视图事件。`components/MessageBubble.vue:285` 优先展示受控视图，否则在 `:323` 渲染 Markdown。`components/delivery/DeliveryNarrativeBlock.vue:162` 展示受控叙述，业务表走表格组件。 | 第一批实测确认原 CSS 吞掉粗体视觉区别，原 parser 丢 Mermaid 语言；已修。前端能削弱阅读层次，但无法解释上面那个已出现在模型修订中的段落。 |

### 附件同一请求的证据链

使用 11 月 10 日隔离验收的真实模型请求和合成材料，不调用模型重跑。问题要求比较三种样品、逐批给待办、回答保修和负责人，并区分登记事实和文档建议。

1. 模型第一次提交已经复述批次状态和两个缺口；结论候选被核验以 `ATTACHMENT_SEMANTIC_NOT_ENTAILED` 拒绝。覆盖反馈显示：虽然候选写了总结，核验后该要求没有可交付内容。
2. 模型在 `revise_attachment_analysis` 的第 0 条修订中写入“文档按适用范围、样品试用条件表、交接步骤……”并再次写入后文已有的批次和缺口。不能由此推断核验器要求罗列章节；这是这次模型修订选择的写法。
3. 该修订正文加上程序投影的“核心结论：”，逐字等于存储草稿、已核验 claim、视图 summary，以及 SSE 正文开头。拼接 57 个 `answer_delta` 后的 1,687 字符全文与已持久化 assistant 正文完全一致；`answer_view` 与历史结构也完全一致。该历史请求没有复跑浏览器；使用当前消费代码和第一批的浏览器验证补足渲染证据，不把它当作此次同一请求的截图。

[首稿、修订稿和核对数据](final-answer-20261111/attachment-trace.json) · [历史最终原文](final-answer-20261111/attachment-answer.md)。当前工作区配置显示相关旗标开启；共享服务是否加载这份源码未在本轮确认。

## 真实模型对照

用已发布 `deepseek-flash` 的同一连接和配置走发布模型生成入口。A 使用当前 BoundedChatAgent 系统提示词；B 仅插入一段通用表达要求：开头有用、按问题组织、避免复述、表格和步骤按需、保留限定与事实归属。两臂实际请求除该段外一致。三对各采样一次，没有挂工具、走知识库、附件核验或业务数据链。以下不以字符更少为验收目标。

| 问题 | A → B（字符） | 阅读结果 |
| --- | --- | --- |
| 为什么文字很多却抓不住重点？ | 1,151 → 792 | 开头更聚焦，篇幅少 31%；原版可扫的编号被压成两个长段，六个原因和五个检查点挤在一起，阅读层次退步。 |
| 把一段讨论整理成一段自然总结 | 142 → 161 | 两版都保留决策、差异和数字核对要求，也都自然成段。未观察到改善。 |
| 比较只改排版、只加“请简洁”、排查完整链路 | 867 → 934 | 两版都自发选择三行比较表，也给了建议。B 少了部分标题，仍更长。未观察到稳定改善。 |

[三组前后完整模型原文](final-answer-20261111/model-answers.md) · [调用用量](final-answer-20261111/model-usage.json)。

两次前置试跑和六次正式对照共 8 次、31,788 token。试跑输出上限为 1,536 token，其中 B 有一次额度全记为推理 token，没有可比较的正文；正式两臂统一 4,096，均完成。只发送经同意的两版提示词、编写的问题及合成讨论，未发送企业文件和业务数据，未修改共享发布配置。请求均在批准窗口内结清。小样本不能给全局风格改动背书；候选未接入生产。

## 可复用的最小下一步

1. **优先改有证据的附件生成和修订要求。** 在现有文档指导段和结论修订入口共用同一条规则：用户给了重点时，首段给能影响判断的结论；材料性质、章节和流程说明只有能改变结论时才提；后文已经逐项说明的内容，首段只点最重要的差异。不要求每个任务都写概览。既有覆盖和事实核验继续工作；若需要补足某个结论，反馈绑定其实际缺口，不能把通过核验等同于增加章节背景。回归检查这份三类样品题、短文档直接问法和要求全量的长总结，核验数字、限制和未确认项与原材料一致。
2. **普通问答和整理保留现在的直接返回。** 不上线本次通用候选，也不按“字数少”通过验收。解释题有多项并列时保留可扫的列表；用户要一段话就写一段；可比较维度真实存在才用正文表格。知识库旧路径若复现模板症状，只删除固定栏目示例及无条件分析框架要求；保持证据、引用、拒答和口径规则，使用该入口的真实问题单独复验。
3. **前端保持已有结构。** 第一批桌面可读性和 Markdown 表格、流程图方案已经落地并在隔离实例验证。接下来如观察到“正文有结构、页面才丢了”的同请求证据，修共享渲染器；业务列表、表格、完整数据和 Excel 继续用同一已核验结果。不要用前端自由文本推断字段、权限或计算，不新增统一目录、额外模型调用或第二条交付链。

本轮交付调研、因果记录和真实对照，未改后端生产提示词。未验证用户截图的原请求、共享部署装载、真实月度订单与 Excel 全链路；这些不计为已通过。

