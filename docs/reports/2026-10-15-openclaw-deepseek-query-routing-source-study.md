# OpenClaw / DeepSeek Harness：查询理解与路由源码溯源

调查日期：2026-10-15。范围：官方开源仓库的用户输入、会话上下文、能力选择、执行分发、澄清和错误反馈；不修改 enterprise-rag-v2 业务代码。

方法：按 `reverse-engineer-anything` 的源码目标规则，直接读取官方仓库，沿输入与状态变化追踪调用关系。没有安装或执行目标软件，没有进行真实模型准确率测量。搜索结果只用于定位；下列核心结论已重新读取固定提交中的源码，不能将静态代码核对称为运行观察。

| 项目 | 官方仓库与固定提交 |
| --- | --- |
| OpenClaw | [openclaw/openclaw @ 1c6ed448c1fb](https://github.com/openclaw/openclaw/tree/1c6ed448c1fb88e0f1b85a1b39cb9c51d8f61bda) |
| DeepSeek Harness | [deepseek-ai/deepseek-harness @ 86a402200d95](https://github.com/deepseek-ai/deepseek-harness/tree/86a402200d95fecef4529d969836f1fe13c6cb0d) |

## 结论与证据边界

两者被核对的主链都把自然语言决策交给拿到上下文与能力说明的 LLM，再由运行时校验和执行调用。没有发现一个位于这些主链之前、保证把任意输入准确归为固定意图标签的必经模块。插件和其它运行模式可以扩展行为，此结论不表示整个仓库中不存在任何分类器。

“看起来理解得好”不能直接证明其意图识别准确率高于本项目。可由源码确认的是它们如何组织模型输入、候选动作和反馈；描述质量、模型能力及该机制对具体业务的效果仍需实验验证。

先区分三个不同问题：

| 问题 | 决定者 | 对业务 Agent 的含义 |
| --- | --- | --- |
| 消息属于哪个用户、会话、Agent | 配置与身份/会话规则 | 防止上下文和权限串用 |
| 用户想完成什么、下一步需要哪种能力 | LLM，依据任务、会话和能力说明 | 提出语义候选；仍可能误解 |
| 该候选能否执行、调用哪个实现 | 注册表、参数校验、权限和业务前提 | 确定性执行分发；模型不能授予权限 |

因此，“意图正确”“路由正确”“能力可用”“结果正确”是四项不同的验收。

## OpenClaw 的真实链路

### 1. 文档中的多 Agent 路由主要解决消息归属

`ResolveAgentRouteInput` 接收 channel、account、peer、guild、team、roles 等，没有用户自然语言正文。`resolveAgentRoute` 按匹配层级和配置顺序选择归属。这不能直接替代企业业务中的“订单查询还是制度问答”判断。

证据：[路由输入合同 L42](https://github.com/openclaw/openclaw/blob/1c6ed448c1fb88e0f1b85a1b39cb9c51d8f61bda/src/routing/resolve-route.ts#L42)、[绑定匹配 L406](https://github.com/openclaw/openclaw/blob/1c6ed448c1fb88e0f1b85a1b39cb9c51d8f61bda/src/routing/resolve-route.ts#L406)。

### 2. 模型看到的是当前输入所属的会话及可用能力

`Agent.runPromptMessages` 将 systemPrompt、已有 messages 和当前 tools 送入同一个 loop。`streamAgentResponse` 转换消息后构造同样三部分的模型上下文。会话 SDK 会恢复已有消息，因此短续答通常有机会与前文一起被理解，而非每条输入都独立重新分类。这是输入机制，不是续答一定正确的保证。

证据：[loop 输入 L551](https://github.com/openclaw/openclaw/blob/1c6ed448c1fb88e0f1b85a1b39cb9c51d8f61bda/packages/agent-core/src/agent.ts#L551)、[模型上下文 L149](https://github.com/openclaw/openclaw/blob/1c6ed448c1fb88e0f1b85a1b39cb9c51d8f61bda/packages/agent-core/src/agent-stream-response.ts#L149)、[恢复会话消息 L338](https://github.com/openclaw/openclaw/blob/1c6ed448c1fb88e0f1b85a1b39cb9c51d8f61bda/src/agents/sessions/sdk.ts#L338)。

### 3. Skills 提供语义清晰的工作流入口，并按需读取

提示词要求模型扫描 Skill 目录，根据名称/描述选择合适工作流，再读取完整指令；多个匹配先选更具体的，最初最多读取一个。配置了 Skill 搜索时，可按任务目标和特征词查找已安装能力。这里的选择主要由模型完成，目录与描述是其决策输入。

可借鉴之处是让模型知道“某能力何时适用、需要什么”，以及按需加载详细规则。不能由此推断关键词匹配已经消失，或模型一定选择正确。

证据：[Skill 选择与加载规则 L15](https://github.com/openclaw/openclaw/blob/1c6ed448c1fb88e0f1b85a1b39cb9c51d8f61bda/src/agents/system-prompt-skills.ts#L15)。

### 4. 模型提出调用，代码验证并消费工具结果

loop 接收模型返回的 `toolCall`，执行相应工具，汇集结果后决定是否继续模型步骤。工具绑定按名称进行；参数验证失败会形成明确错误结果。它允许后续步骤利用真实执行反馈，但不能将重试理解为错误必然被修好。

证据：[模型响应与工具循环 L273](https://github.com/openclaw/openclaw/blob/1c6ed448c1fb88e0f1b85a1b39cb9c51d8f61bda/packages/agent-core/src/agent-loop.ts#L273)、[调用参数校验 L1009](https://github.com/openclaw/openclaw/blob/1c6ed448c1fb88e0f1b85a1b39cb9c51d8f61bda/packages/agent-core/src/agent-loop.ts#L1009)。

### 5. 澄清有宿主状态，但业务必填条件需要另行定义

`ask_user` 注册问题，再等待对应答案；问题绑定运行、会话、Agent 等身份，处理取消和超时。它解决答案归属，并不自动知道订单必须按哪种业务日期筛选。其通用工具描述在 `no_answer` 时允许模型自行判断；这条策略不适用于本项目已确认的必填订单日期。

证据：[问题注册/等待 L561](https://github.com/openclaw/openclaw/blob/1c6ed448c1fb88e0f1b85a1b39cb9c51d8f61bda/src/agents/tools/ask-user-tool.ts#L561)、[通用追问策略 L176](https://github.com/openclaw/openclaw/blob/1c6ed448c1fb88e0f1b85a1b39cb9c51d8f61bda/src/agents/tool-description-presets.ts#L176)。

## DeepSeek Harness 的真实链路

### 1. 默认循环按 step 组装上下文和工具，而非强制先分类

模型请求从 session log 派生 messages，附上 toolHistory 和本次可见 tools。模型响应没有工具调用时，当前步骤可完成；有工具调用时执行并将结果交回后续步骤。provider/model 的配置解析是运行配置选择，不能与用户业务意图判断混为一谈。

证据：[请求上下文 L688](https://github.com/deepseek-ai/deepseek-harness/blob/86a402200d95fecef4529d969836f1fe13c6cb0d/packages/core/agent-loop/src/agent.ts#L688)、[响应分支 L549](https://github.com/deepseek-ai/deepseek-harness/blob/86a402200d95fecef4529d969836f1fe13c6cb0d/packages/core/agent-loop/src/agent.ts#L549)。

### 2. 工具的语义说明和参数结构直接成为模型输入

`schemas(scope)` 只投影当前可见工具；`schemaOf` 输出 name、description、parameters 等模型侧字段，排除实现回调。模型根据这些描述提出调用，运行时再将具体名字解析到当前作用域中的实现。

这与“模型输出一个字符串，再用字符串包含关系选择数据库/知识库”有明显区别：模型面对的是可选能力及其输入合同。不过 schema 合法仍不等于业务意图正确。

证据：[模型侧工具投影 L1262](https://github.com/deepseek-ai/deepseek-harness/blob/86a402200d95fecef4529d969836f1fe13c6cb0d/packages/core/tools/src/index.ts#L1262)、[精确调用分发 L1572](https://github.com/deepseek-ai/deepseek-harness/blob/86a402200d95fecef4529d969836f1fe13c6cb0d/packages/core/tools/src/index.ts#L1572)。

### 3. 参数错误能够成为下一步可见的反馈

`defineTool` 根据参数 schema 校验 arguments，错误时在进入工具业务实现之前抛出参数错误。工具注册表将普通调用异常转换为错误结果，call/result 以关联事件记入同一会话。后续模型可以根据错误重新提出动作；取消、策略失败或模型请求失败有各自终态，不能概括为任何失败都会自动无限重试。

证据：[参数校验 L554](https://github.com/deepseek-ai/deepseek-harness/blob/86a402200d95fecef4529d969836f1fe13c6cb0d/packages/core/tools/src/schema.ts#L554)、[结果与原调用关联 L263](https://github.com/deepseek-ai/deepseek-harness/blob/86a402200d95fecef4529d969836f1fe13c6cb0d/packages/core/agent-loop/src/tool-calls.ts#L263)。

### 4. 缺信息可调用专门的提问能力

`ask_user_question` 的用途明确包括确认、选择和缺失信息。问题结构包含 ID、问题文本和可选答案；宿主的用户提问服务负责交互。框架没有在这里内建本公司的订单日期、牌号语义或数据库列映射。

证据：[提问工具描述与 schema L31](https://github.com/deepseek-ai/deepseek-harness/blob/86a402200d95fecef4529d969836f1fe13c6cb0d/packages/interaction/tool-ask-user/src/index.ts#L31)。

### 5. Skills 与插件配置不是同一种路由

Skill 目录向模型提供名称和描述，并要求匹配时通过 `skill` 工具读取完整内容；目录摘要不是完整指令。插件树负责注册/替换模型、工具和循环，属于装配机制。不能把“Everything is a Plugin”本身当作提高意图识别准确率的算法。

证据：[Skill 目录注入 L256](https://github.com/deepseek-ai/deepseek-harness/blob/86a402200d95fecef4529d969836f1fe13c6cb0d/packages/skill/tool-skill/src/index.ts#L256)。

## 对本项目最有价值的对应关系

本节是基于源码与本地既有失败证据的工程建议，不是两个项目已经实现了本项目的业务能力。

| 框架中的机制 | enterprise-rag-v2 中应落的位置 | 完成标准 |
| --- | --- | --- |
| 同一会话上下文进入决策 | Query Routing 的唯一 ContextPacket/服务端 pending | 短回复可绑定原目标，不再次猜测原请求 |
| 清楚的能力描述和参数合同 | 现有语义 Goal 与能力注册表的模型可见投影 | 能区分查记录、统计、文档问答；不能只给抽象标签 |
| 模型提出候选，代码检查 | 理解 DTO → deterministic resolver → RoutePlan | 模型不能修改权限、必填槽位或物理绑定 |
| 结构化提问及答案关联 | 既有 PendingRouteState 和槽位续接 | 追问明确，部分值保存，补充只影响目标缺项 |
| 工具结果进入后续决策 | 现有 Execution / Evidence 的有界重规划接口 | 格式错误可修；权限拒绝、无资料和不支持能力有不同处理 |
| call/result 可回溯 | 同 request/trace 下的阶段原因码 | 分清理解错、合同错、路由错、来源不可用及证据不足 |

应继续保持现有五层主链，不把开源框架的通用工具循环直接塞进 Analysis，也不让模型自由访问 SQL 或绕过 Evidence。可以采用其上下文、能力描述、反馈组织方式，而无需新增第二个 Router 或记忆服务。

### 已核对的本地事实

1. 本项目已有 LLM 语义理解，不是尚未接入模型。入口见 `SemanticUnderstanding.understand` 和 `LlmSemanticUnderstander.generate`。
2. 已记录的原 T03 请求正确进入过 `business.order.lookup/order_by_brand`，缺时间时未执行工具。后续真实失败还涉及候选枚举非法、来源接线和历史依赖预检；不能全部归为“识别错意图”。具体 request 及原因码保留在[既有修复报告](2026-10-15-record-range-query-repair.md)。
3. 本地无模型调用测量：原例51个 Unicode 字符、空历史，当前 v2 理解 prompt 为8291字符；理解 DTO 顶层13字段、每 Goal 14字段。测量对象是 `build_understanding_prompt(..., contract_version='v2', record_range_lookup_v1=True)`。字符数不是 token 数，也不能仅凭该数字认定模型失误原因。
4. 当前模型适配器可请求 `json_object`，不等同于将完整候选 JSON Schema 提交给支持受约束生成的 provider。后处理解析和修正仍承担重要职责。

据此，优先改进方向应是减少模型必须同时完成的独立判断、明确能力之间的语义边界、保留可信任务状态，并让错误反馈有层次。不能持续增加单例措辞、调整置信度门槛后就宣称识别更准。

可在既有合同边界内评估：模型侧只承担必要语义字段；可派生的分类/交付信息由已批准映射生成；保留原文与证据绑定。是否缩减候选 schema 或改为 provider 原生受约束输出，需要独立方案和真实模型 A/B，不能在本研究中静默改合同。

## 从 T03 抽象出的通用验收

下表是建议的人工确认用例，不是自动标注训练数据，也不代表已经在这两个框架中执行。

| 输入或续答 | 应验证的判断 |
| --- | --- |
| 查询某牌号的订单记录，列出多个字段 | 一个记录查询目标；输出字段不误拆成多个任务 |
| 不查订单，解释某牌号的产品指标 | 否定语义生效，不能被牌号关键词强拉入订单路由 |
| 同一业务对象，分别要求明细与统计 | 依据独立完成条件保留目标，不能仅按实体合并 |
| 先回月份，再回年份 | 保存部分条件，归属原目标，不猜年份或扩全年 |
| 改成另一个月份 | 更正指定条件，原字段和其它目标条件保留 |
| 在追问中切换为另一个问题 | 识别任务切换，不把整条新请求当作某个日期/编号 |
| 解释不了主体简称，或一个名称对应多个对象 | 澄清主体，不能凭模型印象选一个 |
| 工具参数格式不合法 | 有界修正后重验；记录与语义不确定不同的原因 |
| 数据源没有所需日期列或范围模板 | 明确能力/数据不足，不反复让用户换问法 |
| 当前用户无权访问相应数据 | 确定性拒绝，不因模型换工具扩大权限 |

评估至少分开统计：目标识别正确率、条件提取正确率、多轮续接成功率、澄清有效性、路由正确率，以及合法执行率。格式通过率和模型自报 confidence 都不能代替这些指标；相同样本、相同模型条件下才适合比较方案。

## 本次交付与未验证项

已完成两个固定版本的主路径源码核对及与本地现有链路的对照，只新增本研究文档，没有修改业务代码、配置、索引或数据库，也没有重启服务。

负责人已明确要求解决共性机制；尚未通过实际交流确认其能独立区分入口归属路由、语义能力选择和执行分发。建议下一步以一条失败请求解释“哪一步做出了什么决定”，再对照 request/trace；不需要逐行掌握实现。

仍依赖 AI 的点是将跨文件调用与真实模型行为对应。验证方法是固定模型与用例，在隔离环境记录模型可见上下文、可用能力、候选、拒绝原因和最终动作，并由负责人确认语义标签。这里没有实测两个项目的准确率、业务数据可用性或用户安装版本行为。
