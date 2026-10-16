# DSH / RuoYi-AI 与当前系统：公司内部交付差距

调查日期：2026-10-16。负责人确认目标为“公司内部真实用户稳定使用”，保留自己的业务后端。本轮只读源码、公开文档和类型化配置，不修改业务代码，不安装或运行上游项目，不访问客户资料或调用模型。

## 结论

建议保留 enterprise-rag-v2 五层主链，借鉴 DSH 的会话与交互机制、RuoYi-AI 的应用配置和运行管理方式。当前优先项是版本配置一致、真实任务可完成、澄清与断线后可继续，以及数据与引用可信。整体换成 RuoYi-AI 不会自动解决这些问题，还会引入 Java 后端及另一套认证、会话、编排与接口。

“移植对话能力”要分开评估：视觉渲染可以参考组件；发送、停止、队列与恢复需要服务端状态协议；理解意图和使用工具则需要上下文、模型与执行反馈。只替换气泡和前端无法保证后二者正确。反过来，为改善对话也不需要移植通用编码 Agent 的 shell、文件写入与任意插件运行权限。

## 调查对象与证据边界

同名 RuoYi-AI 不止一个。本次以 `ageerle/ruoyi-ai` 为主，不混用 `ryu-shen/ruoyi-ai` 的功能描述。DSH 指 DeepSeek Harness。

| 对象 | 固定提交 |
| --- | --- |
| 本地当前源码 | `d821e5536f8e0a35f5c9da5596d0a55d73d406df` |
| [RuoYi-AI 后端][ry] | `8ab36380129db655d7c960713839e151b5747ce7` |
| [RuoYi 用户端][rw] | `834fd3dedeb297681e74425040b19821ea332319` |
| [RuoYi 管理端][ra] | `77284c806cd1d3f13176eb0503d177666aaddb0e` |
| [DSH][dsh] | `1517a4dbca0a2789ff1d41ba439600f8547d23fa` |

上游仓库通过 GitHub API 固定版本，沿具体入口读取源码。三个 RuoYi 仓库各自固定提交，不把它们视为已验证兼容的同一发布。README 只用于定位，源码存在不等于实际部署可用，更不能据此比较准确率、稳定性或安全优劣。按照 reverse-engineer-anything 的源码目标规则，没有启动 REA 二进制/运行时分析。

## RuoYi-AI 的实际能力与路径

### 普通聊天、智能体、工作流是不同执行入口

[`ChatController`][chat-controller] 的 `/chat/send` 进入 [`ChatServiceFacade`][facade]。`sseChat` 检查会话归属，区分请求指定的 workflow 与 agent 模式，二者互斥；普通模式按模型提供商构建流式模型。这种入口分派不是“识别所有用户真实意图”的统一语义分类器。

智能体模式构建 Supervisor 与搜索、SQL、图表、闲聊等专业 Agent。决策依赖模型、Agent 描述、任务与历史输入；这里采用 `SupervisorResponseStrategy.LAST`，并不是本项目的 Evidence → Analysis 逐声明核验。知识库增强在进入 Supervisor 前进行，最终结果另行保存。语义选择机制有参考价值，但不能直接替代本项目的授权、业务前提或证据合同。

上下文来自系统提示、数据库历史和当前消息，使用有消息数量上限的 memory；传给 Supervisor 的历史被格式化为文本。特别注意：[`PersistentChatMemoryStore.updateMessages`][memory] 没有实际写入，消息保存另走聊天服务；不能仅凭类名断言所有记忆更新已经持久化。

### 应用配置与扩展生态

管理端 [`agent/data.tsx`][agent-form] 配置名称、模型、MCP 工具、Skills、知识库和系统提示；后端 [`AgentServiceImpl`][agent-service] 保存并解析这些绑定。这是本项目可借鉴的“业务助手配置”方式。

[`LangChain4jMcpToolProviderService`][mcp] 按指定工具构建 provider，支持远端与 STDIO 客户端，包含健康状态和临时停用处理。它属于消费外部工具的能力；本项目现有 MCP server 对外提供受控查询，两者方向不同。

也不能把配置界面等同于所有执行路径都支持 Skills：当前 `ChatServiceFacade.handleAgentChat` 明确停用旧 shell-backed Skills，指向独立 Coding Harness。复制一个“关联技能”选择框无法接通其执行机制。

### RAG、工作流与运行管理

[`KnowledgeRetrievalServiceImpl`][retrieval] 实现向量/关键词混合检索、RRF、重排及检索缓存。存在回退逻辑，但本轮没有验证其对特定资料的效果或所有隔离边界。本项目已有检索、重排和治理，不应据此整体重做 RAG。

管理端有可视化流程设计器；后端 [`WorkflowEngine`][workflow]、[`WorkflowGraphBuilder`][graph-builder] 组织节点、边、变量与流式运行。这是另一类可配置工作流产品，不是自然语言理解能力的直接证明。

独立 [`CodingHarnessController`][harness-api] 提供 session/run、事件读取及流、输入队列、取消、resume、工具审批和计划审批。事件流支持 `afterSequence` 与 `Last-Event-ID`；[`CodingHarnessApplicationService`][harness-service] 经 owner、session/run 和版本处理状态，调用 store 保存并调度。其 [`HarnessEventHub`][event-hub] 使用先持久化再发布的事件机制，并限制订阅者、处理慢连接。它的“运行是一等对象”比笼统增加多 Agent 更值得内部交付借鉴，但不能宣称普通聊天也具有相同恢复保证。

系统还有用户、角色和租户管理；[`SysTenantController`][tenant] 有明确角色与权限限制。仓库提供容器部署文件与镜像发布流水线。本轮未部署，也不将示例部署配置当作生产安全基线。

## DSH 的对话能力为什么需要后端配合

1. **语义与动作循环。** [`agent.ts`][loop] 从会话派生 messages、toolHistory 和可见 tools；模型有工具调用时执行并继续，无工具调用时结束该步骤。准确性仍受模型、能力描述、资料与任务约束影响，不是前端的效果。
2. **问题与回答有身份。** [`ui-user-questions`][questions] 按 session/call ID 管理卡片，从服务端 userQuestions 与 inbox 投影协调待答状态，并调用对应 RPC 回答。可以借鉴同一待办在重连后重新投影的做法，而不是靠读取上一条气泡推测缺什么。
3. **队列由权威状态驱动。** [`QueueDock`][queue] 结合服务端 inbox 与 request ID 关联的本地提交回显，区分已接收和正在提交。已有队列不会因为界面换了就自动具备这套语义。
4. **连接恢复是显式机制。** [`connection.ts`][connection] 管理连接代次、取消和退避重连。输入与会话 UI 还依赖会话控制器、投影、RPC、附件和插件服务。
5. **组件不是可直接替换的 Vue 外壳。** [`ui-chat/package.json`][ui-package] 使用 React 并依赖多项 DSH workspace 包。建议在当前 Vue/Pinia 与受控 DTO 内实现所需交互，而不是为复刻界面引入第二套完整 DSH runtime。

适合借鉴：任务摘要、与原目标绑定的结构化澄清、真实步骤状态、停止/队列语义、服务端状态恢复、结果驱动的有界下一步。暂不需要：通用编码工具、任意 shell、全面插件内核或无限模型循环。

## 当前系统的资产与具体差距

下表“已有”指源码和接口已有，不宣称本轮完成真实业务验收。

| 能力 | 当前证据与差距 | 公司内部优先级 |
| --- | --- | --- |
| 意图与上下文 | `goal_routing_service.py`、`understanding.py`、`server_memory_service.py` 已有语义候选、上下文与服务端历史。需真实任务集验证目标识别、补条件和改条件的成功率；不是“没有记忆”，也不是再叠一个分类器即可。 | 高 |
| 多轮澄清 | `route_clarification_service.py` 与 pending/continuation 合同已有目标绑定、次数及过期控制；公开 `RouteClarification` 主要是续接凭据及 subject-choice，没有通用缺项表单。需保留原目标并提供清楚的待补项视图。 | 高 |
| 刷新/断线恢复 | `dialogue.ts` 的 pending 与队列在 Pinia 内存中；`hydrateMessages` 读取历史消息，没有恢复这些待办。`events.ts` 明确澄清凭据不作为历史数据持久化。需服务端授权的待办/运行状态投影，不能把凭据塞入 localStorage。 | 高 |
| 执行与工具链 | 已有 `PlanExecutor`、DAG、预算、取消与类型化结果。编译器能生成 Goal 依赖，不代表每个生产工具消费了前序输出；当前源码不能证明具备通用字段绑定、受限重新规划或完整恢复循环。要沿具体工具及合同验收。 | 高，按业务必要性分批 |
| Graph | 已有 `LangGraphFiveLayerRuntime`，本地 `.env` 有执行开关。源码明确 `compile(checkpointer=False)`，不提供持久化 checkpoint/自动重试。不能再把“引入 graph”当作缺失状态恢复的解决方案。 | 复用，不重建 |
| 知识、数据与可信交付 | 已有受控知识库版本、来源/实体/行列权限、查询目录、证据核验和引用。它们是企业场景资产。要验收实际资料覆盖、字段口径、查询模板和引用对应；“没有可执行数据能力”不能继续伪装成问法不清。 | 高 |
| Skills / MCP | 已有 Skill catalog、审核与固定 E0 执行接缝，以及对外 MCP server。尚不能据此宣称有 RuoYi 式任意外部 MCP 消费、应用配置后台或通用 Skill 运行市场。真正接入新工具时沿原 Execution 注册表。 | 中；只接真实需要的工具 |
| 业务助手配置 | 当前模型用途配置、知识范围选择已有；本次前端路由未发现 RuoYi 式完整 Agent CRUD 配置页。可按真实部门需求提供模型/提示/资料/能力的受控组合，避免先做市场或重复编排链。 | 中 |
| 运维与质量 | 已有 CI、Docker/生产 compose、health/readiness、日志/trace、知识库备份恢复测试与评测脚本。缺口是本轮尚无真实任务成功率、P95、并发与恢复演练的验收证据；不能说完全没有运维，也不能以测试数证明生产可用。 | 高 |
| 多租户平台化 | 已有 workspace/data-profile 与权限隔离，和租户开通、套餐、计费是不同范围。RuoYi 有完整平台管理界面，当前内部交付无需照单补齐。 | 暂缓 |

### 当前版本一致性必须先核对

在上述本地提交下，根 `.env` 仍有 `FF_V2_SEMANTIC_TASK_CONTEXT_V1=true` 与 `FF_V2_GOAL_EXECUTION_FEEDBACK_V1=true`。但当前 `FeatureFlags.model_fields` 没有这两个字段，源码也没有相应接线；`FeatureFlags` 配置 `extra="ignore"`。因此这两个环境变量不能启用早前记录的机制。

这是当前检出源码与本地配置/早前记录的不一致，不能仅凭“某个文件曾改过”或“开关写 true”声称修复已生效。实际运行进程是否正使用此提交，本轮没有验证。先核对提交、未合入改动、类型化配置、镜像配置、启动版本与真实 trace，再决定恢复哪个已经批准的增量；不能不经核对就补回旧代码或修改业务规则。

原始本地字段检查、所选布尔配置及关键文件 SHA256：`logs/professionalization-source-20261016/local-source-snapshot.json`。未输出或保存密钥。

## 建议执行顺序与完成标准

1. **固定可解释的运行基线。** 对齐代码版本、有效配置和启动版本，核对早前修复是否包含在内。交付一个可复现的当前状态，不继续基于旧报告叠加修复。
2. **先打通代表性真实任务。** 从公司现有问题挑选并人工确认一批用例：企业/产品知识、查询记录并多轮补条件、纠正条件或切换任务、无数据/无权/能力未开放。检查真实数据源和可执行模板；先测基线，不虚构成功率门槛，不改冻结评估。
3. **完善对话与待办协议。** 复用原记忆和 pending，增加经服务端核验的任务摘要、缺项和运行状态视图；页面刷新能继续有效待办，过期或状态未知时说明如何重新发起。普通用户看到清楚的下一步，管理员保留 request/trace；不解析气泡文字当协议。
4. **补业务必需的执行闭环。** 从最有价值的真实工具链出发，明确输出字段到后续输入的映射；在同一执行器内实现必要的有界重试/重新规划，保留权限、来源、版本、预算和取消。新合同按既有 ADR/Owner 评审，不引入第二条 orchestration 或第二个 memory。
5. **完成内测交付，再扩大配置化。** 核对成功率、澄清续接、引用正确率、拒绝原因、P50/P95、调用量和资源使用，演练断线、并发、撤权、备份恢复与回退。复用现有 CI/部署/诊断工具。之后再考虑精简的业务助手配置；可视化流程仅在重复业务确实需要时建设。

状态恢复不必第一步实现完整事件溯源平台：先确定用户需要恢复的状态与授权方式，复用现有会话/pending/运行记录；只有这些记录不足时才扩展持久化机制。本轮没有冻结新合同、增加功能开关或授权上线。

## 产品验收与理解交接

本轮交付为固定版本源码溯源与差距评估，不是移植结果。负责人已明确“公司内部稳定使用”为优先目标；尚未确认能独立解释当前版本接线、对话状态与模型意图判断的区别。

仍依赖 AI 的一个点是将当前代码、配置和实际处理请求的进程对应起来。下一步可由负责人用一条 request/trace 解释“模型理解了什么、缺什么、执行了什么、为什么结束”，再核对运行版本和本次配置不一致证据。这比增加一个框架名称更能检验内部交付是否成立。

未做上游运行、真实模型 A/B、真实用户登录与业务查询、性能/安全全量审计；没有改动或重启当前服务。没有为只读调研运行无关回归测试。

[ry]: https://github.com/ageerle/ruoyi-ai/tree/8ab36380129db655d7c960713839e151b5747ce7
[rw]: https://github.com/ageerle/ruoyi-web/tree/834fd3dedeb297681e74425040b19821ea332319
[ra]: https://github.com/ageerle/ruoyi-admin/tree/77284c806cd1d3f13176eb0503d177666aaddb0e
[dsh]: https://github.com/deepseek-ai/deepseek-harness/tree/1517a4dbca0a2789ff1d41ba439600f8547d23fa
[chat-controller]: https://github.com/ageerle/ruoyi-ai/blob/8ab36380129db655d7c960713839e151b5747ce7/ruoyi-modules/ruoyi-chat/src/main/java/org/ruoyi/controller/chat/ChatController.java
[facade]: https://github.com/ageerle/ruoyi-ai/blob/8ab36380129db655d7c960713839e151b5747ce7/ruoyi-modules/ruoyi-chat/src/main/java/org/ruoyi/service/chat/impl/ChatServiceFacade.java#L149
[memory]: https://github.com/ageerle/ruoyi-ai/blob/8ab36380129db655d7c960713839e151b5747ce7/ruoyi-modules/ruoyi-chat/src/main/java/org/ruoyi/service/chat/impl/memory/PersistentChatMemoryStore.java#L48
[agent-form]: https://github.com/ageerle/ruoyi-admin/blob/77284c806cd1d3f13176eb0503d177666aaddb0e/apps/web-antd/src/views/agent/agent/data.tsx#L117
[agent-service]: https://github.com/ageerle/ruoyi-ai/blob/8ab36380129db655d7c960713839e151b5747ce7/ruoyi-modules/ruoyi-chat/src/main/java/org/ruoyi/service/agent/impl/AgentServiceImpl.java
[mcp]: https://github.com/ageerle/ruoyi-ai/blob/8ab36380129db655d7c960713839e151b5747ce7/ruoyi-modules/ruoyi-chat/src/main/java/org/ruoyi/mcp/service/core/LangChain4jMcpToolProviderService.java#L83
[retrieval]: https://github.com/ageerle/ruoyi-ai/blob/8ab36380129db655d7c960713839e151b5747ce7/ruoyi-modules/ruoyi-chat/src/main/java/org/ruoyi/service/retrieval/impl/KnowledgeRetrievalServiceImpl.java
[workflow]: https://github.com/ageerle/ruoyi-ai/blob/8ab36380129db655d7c960713839e151b5747ce7/ruoyi-modules/ruoyi-aiflow/src/main/java/org/ruoyi/workflow/workflow/WorkflowEngine.java
[graph-builder]: https://github.com/ageerle/ruoyi-ai/blob/8ab36380129db655d7c960713839e151b5747ce7/ruoyi-modules/ruoyi-aiflow/src/main/java/org/ruoyi/workflow/workflow/WorkflowGraphBuilder.java
[harness-api]: https://github.com/ageerle/ruoyi-ai/blob/8ab36380129db655d7c960713839e151b5747ce7/ruoyi-modules/ruoyi-chat/src/main/java/org/ruoyi/controller/coding/CodingHarnessController.java#L147
[harness-service]: https://github.com/ageerle/ruoyi-ai/blob/8ab36380129db655d7c960713839e151b5747ce7/ruoyi-modules/ruoyi-chat/src/main/java/org/ruoyi/service/coding/harness/app/CodingHarnessApplicationService.java#L477
[event-hub]: https://github.com/ageerle/ruoyi-ai/blob/8ab36380129db655d7c960713839e151b5747ce7/ruoyi-modules/ruoyi-chat/src/main/java/org/ruoyi/service/coding/harness/event/HarnessEventHub.java#L44
[tenant]: https://github.com/ageerle/ruoyi-ai/blob/8ab36380129db655d7c960713839e151b5747ce7/ruoyi-modules/ruoyi-system/src/main/java/org/ruoyi/system/controller/system/SysTenantController.java#L41
[loop]: https://github.com/deepseek-ai/deepseek-harness/blob/1517a4dbca0a2789ff1d41ba439600f8547d23fa/packages/core/agent-loop/src/agent.ts#L688
[questions]: https://github.com/deepseek-ai/deepseek-harness/blob/1517a4dbca0a2789ff1d41ba439600f8547d23fa/packages/client/ui-user-questions/src/client/index.ts#L286
[queue]: https://github.com/deepseek-ai/deepseek-harness/blob/1517a4dbca0a2789ff1d41ba439600f8547d23fa/packages/client/ui-conversation/src/client/queue/QueueDock.tsx#L105
[connection]: https://github.com/deepseek-ai/deepseek-harness/blob/1517a4dbca0a2789ff1d41ba439600f8547d23fa/packages/client/connection/src/client/connection.ts#L73
[ui-package]: https://github.com/deepseek-ai/deepseek-harness/blob/1517a4dbca0a2789ff1d41ba439600f8547d23fa/packages/client/ui-chat/package.json#L91
