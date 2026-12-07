# DSH 能力差距矩阵（只读调查，2026-11-02）

> 恢复说明（2026-11-02）：正文从本次会话的原始文件写入记录恢复，仅新增此说明，并移入正式报告目录。临时环境及原始测试证据未恢复，正文中的原实验附件链接已失效；本目录两份报告之间的链接仍有效。这是当时的调查记录，不代表重新核验 DSH 或共享系统当前状态。

参考目录由负责人更正为 `E:/dsh-workplace`。实际源码是 `dhe-source/deepseek-harness-master`，package 版本 **0.2.1-rc.3**，没有 `.git`，不能给出可信 upstream commit 或断言安装的 Electron 包与此源码逐字一致。相关文件 SHA-256、profile 与插件覆盖名称见 [dsh-inventory.json](dsh-inventory.json)。未读取或导出凭据。

本地 `dhe-data/profiles/web/package.json` 声明 base + web-app bundles；profile 覆盖 llm-pi-ai、agent-preset-registry、agent-default-model、ui-settings-general。base 声明 native tools、agent-loop、JSONL persistence、skills、compaction、jobs、subagent；PTC executor 明确 disabled。**这是配置声明，不是当前加载或成功运行证明。** 本轮未发现 3088 监听或安装目录下的运行进程，未启动 DSH。`E:/dsh-workplace/DHE-WORK-STATUS.md:38` 还明确记录真实模型对话/工具任务尚未验收；历史界面/账号测试不能替代它。

下表 DSH 路径均相对于上述源码根，版本及当前运行证据边界统一适用于全部行。原系统指上一轮实际启动的 API 源码副本及相应证据，**不是共享 5100 的内存加载版本**；共享进程本轮未验收。原系统中 LangGraph 已存在。

状态词采用：正式入口已验证、隔离候选已验证、仅组件或故障注入通过、有代码但未接线、接入后实际失败、本轮未发现实现、信息不足尚未验证、当前不适用。没有一项仅凭文档标为“正式入口已验证”。

| 维度 | DSH 本地参考、机制与启用条件 | 原系统实际入口与状态 | 本轮候选实际入口、证据与覆盖 | 缺口/适用性 | 最小后续验证、优先级与依赖 |
|---|---|---|---|---|---|
| 1 工具发现与可见性 | `core/agent-loop/src/agent.ts:285` 每步 resolve toolSet；`core/tools/src/pipeline.ts:76` 执行复核；需加载 tools、executor 及具体插件、作用域满足条件。base 声明 native | `container.py`、scope registry、`api/data_platform.py:110` 按当前规则授权；上一轮多目标原入口实际失败，不能把“注册了”当模型可执行 | `candidate.py` 只注册 monthly_sales_orders，模型见类型 schema，执行仍由 require_query 决定；真实 GLM 两年请求通过。**隔离候选已验证** | 没有向模型动态暴露所有企业能力；本条销售足够，不能泛称工具统一完成 | 扩第二业务能力前验证“已加载→模型可见→当前身份可执行”同一清单；P1，依赖已批准能力和输入合同 |
| 2 模型与工具协议 | `core/tools/src/pipeline.ts:537` 输出 schema/不可变快照；`core/agent-loop/src/agent.ts` + assistant-stream 模块组装调用。需对应 LLM adapter | `domain/model_access/tool_turn.py` 参数 JSON、调用/结果配对、输入限制；合同 stream=false；已有受控传输 | `agent_model.py` 转 LangChain message 到既有 DTO，去掉不受支持 name；真实 tool_call→ToolMessage→回答通过。HTTP token 可观测。**隔离候选已验证** | 候选使用完整 JSON 响应，不声称流式工具参数组装通过；未知工具/非法参数全面错误归类仍未验收 | 保持现有非流式协议即可；协议变化时再测碎片、重复 ID、错误归类。P1，依赖模型访问合同 |
| 3 动态工具衔接 | agent.ts:581 接真实 tool results 再进入下一步；下一步重新发现工具 | `office_skill_chat.py`、office executor 有受控办公能力源码；不能据此声称当前销售入口能跨能力调度 | 一种复合工具，真实模型决定年/Excel 后继续回答；内部 query→export 是确定性依赖。**多工具衔接信息不足尚未验证** | 不是两个独立工具的自主编排。两工具探针缺候选中的第二个已接线工具，不新建适配凑测试 | 真有跨文件用户任务时，仅接一个既有受控读取工具与处理工具，第二次输入必须来自第一次结果。P2，依赖已有工具授权/适配 |
| 4 任务编排 | agent.ts 模型 loop + tools executor；固定 pipeline 与插件决策结合，不代替企业数据合同 | `_query`→ControlledDataQueryService→GovernedAnalyticsChatPrimary，已有五层和 LangGraph；原聊天复合销售入口上轮报 MULTI_GOAL_NO_EXECUTABLE_GOALS，**接入后实际失败** | create_agent 替换外层模型/工具循环，query 内部旧链保留；真实只改年份仍保留月份/指标/Excel。**隔离候选已验证** | 仍有旧历史模型判断及内层分析/交付；尚未净减少运行时 | 首先测一个已识别重复判断能否由已有确定性上下文替代；P1，依赖保持历史和业务槽语义，不能删除五层控制 |
| 5 错误后的调整 | pipeline.ts:695 将普通工具错误变结果；agent.ts:547 接 request-error retry 决策；需 retry/plugin，权限拒绝不能靠重试解禁 | 受控错误与失败关闭、会话 fail_turn 存在；原通用“模型根据错误改参数”本轮未验证 | 导出故障保留查询，在线 resume 原 checkpoint，只补导出；实际杀进程后复用原文件。**仅故障注入通过（在线 HTTP）** | 这是用户触发恢复，不是模型修正；当前工具异常结束该次 graph，未接可恢复错误回送模型的分类适配，因此第二个可选真实模型探针未做 | 需要自动纠错时先定义暂时失败/参数错误/权限拒绝的最小分类；P2，依赖现有预算。不得把 resume 成功包装为自主调整 |
| 6 技能发现和使用 | `skill/skill/src/index.ts:500` 选 provider 胜出项并校验加载、scope/cwd/revision 缓存；skill-filesystem、tool-skill 分别加载目录/向模型开放；base 声明三者 | managed skill registry、`office_skill_chat.py` 有技能与依赖/验证入口，非空白系统；本轮未逐项运行 | 本候选只一条销售工具，无 skill 加载；**有代码但未接到本候选** | 当前销售无需技能目录；不能把 DSH 编码 skills 当企业必补项 | 只有办公需求明确后对照已发布技能、真实依赖和权限；P2，依赖技能版本/现有执行器 |
| 7 上下文管理 | `compaction/compaction-basic/src/index.ts:112`，auto 时注册压力/overflow hooks；tokenMeter + LLM + sessions；总结会额外调用模型，不能压缩不可分系统/tool prefix | `session_message_service.py:92` 服务端历史；`chat_model_sources.py` select_history 和历史依赖判断 | 跨请求仍旧会话库，checkpoint 每请求 thread；真实 2025→2024 通过；工具只向模型返完成元信息，不传 12 行。**隔离候选已验证（短上下文）** | 长对话、压缩后的条件/证据引用尚未验证；重复历史判断已计时证实 | 当前不新增 compaction；有长上下文真实问题再做边界样本。P2；历史模型判断精简并入 P1 第4项 |
| 8 并发与依赖 | `core/tool-executor-native/src/index.ts:11` 默认10，batch共享pipeline；agent-loop maxParallelToolCalls可配，1即串行；取消合作式 | 原会话单写 begin/complete/fail 与租约；Execution 可有 DAG，不代表每种能力并发已验收 | run_store 唯一输入+单写，parallel_tool_calls=false；重复同请求两个HTTP观察者共享一次查询/导出；query→export 顺序。**隔离候选故障验证通过** | 无跨进程多 worker 协调，不支持多工具安全并发证明；本销售不需要并发 | 发布前验证单 worker 限定及会话推进冲突；P1，依赖部署方式；不因 DSH 默认10就放开业务并发 |
| 9 生命周期 | `core/agent-loop/src/index.ts:748` resume，:801 中断事件补闭合；`session/session-persistence-jsonl/src/index.ts:388` 单写 open，:905 durable append；需 backend | 原会话去重409、断流 fail_turn；上一轮缺独立观察/在线 checkpoint 接续 | POST chat 返回同 run，GET events cursor，POST cancel/resume；原截止/总3次候选模型预算；真实终止隔离进程+重启+在线resume，查询1/写1/hash不变。**隔离在线故障验收通过** | DSH 会话语义补闭合不等于企业文件幂等；候选仅单进程、显式恢复、同会话未推进且原deadline内；非任意崩溃点 exactly-once | 正式接入前确定部署/会话与产物提交边界并测其他崩溃窗口；P1，依赖原会话版本和发布批准 |
| 10 过程与历史 | `client/ui-conversation/src/client/conversation/assembler.ts`、README:31/35：稳定 binding/identity，同注册表恢复历史、按 revision 更新，缺口重建 | 原 SSE、ExecutionTaskProgress、sseParser、dialogue store 存在；上轮本候选只有最终回答 | 复用 TaskProgressEvent，稳定 run+stage ID，持久序号；最终 Vue 通过刷新/重复迟到事件/跨会话/终态计时；原失败仍在 timeline，实际恢复追加。**隔离候选浏览器已验证** | 新 run view 与接口只在实验启动加载；尚未作为正式共享类型发布。最新尝试聊天回放与完整审计事件明确分开 | 若采用，把已证实 DTO/事件接入正式合同和现有消费者；P1，依赖第9项，不重建 UI 框架 |
| 11 产物交付 | base 注册 fs-sandbox 与办公/文件相关插件，实际取决于工具加载及scope；本地 DHE 历史有附件隔离报告，但本轮无真实模型产物运行证据 | 原 report/office产物服务有源码，本条旧复合销售入口未产出 Excel | 确定性 xlsx 实际写出、回读12值、原路径复用、sha256、下载当前身份/规则/所有者检查；真实两年文件及历史逐值核验。**隔离候选已验证** | 候选没有通用预览、配额、保留期清理、版本管理；实验文件不会自动成为正式报表资产 | 生产采用前接现有产物归属/保留策略，避免再造文件平台；P1，依赖产物合同和发布 |
| 12 可选扩展 | base 声明 subagent spawn/fork/control、jobs-local、web等；PTC disabled；实际模型可见还受scope/插件依赖。目录存在非执行证明 | 原 office_dsh_executor/办公模块有代码，不能归为“全仓没有”；独立子Agent/浏览器通用任务未在本轮核验 | 未接子Agent、通用沙箱、浏览器、后台通用任务；本次独立asyncio任务仅销售生命周期 | 当前销售这些扩展**不适用**，不是必补欠账。DSH 本地运行状态**信息不足尚未验证** | 不排开发；出现明确业务用例再小样本验证。P3/按需，依赖具体授权和隔离合同 |

**贯穿项与减负判断**

- 预算：候选图总调用计数持久化，最多3次，recursion_limit=8；独立任务截止为原会话租约与300秒取小，恢复不延期。原受控传输 timeout/token 限制保留。旧历史选择模型调用另计，因此 `model_calls=2` 只代表候选图，2024 实际观察到总3次 HTTP 模型调用；尚非统一端到端预算台账。
- 取消：取消 task 阻止后续工具；脚本模型在工作线程晚返回仍不执行查询。没有证明远端供应商已经停止计算或计费。DSH native 同样是合作取消，不能强杀忽略 signal 的工具。
- Trace：原 request 固定 UUID；run、checkpoint、operation 均稳定，内部查询 request_id 显式关联至 query_trace_id。可跨日志核对阶段，但没有伪称所有层已有一个完整父子 span 树。
- 性能见 [report.md](report.md) 与 [verified-evidence.json](verified-evidence.json)。历史判断、受控查询内层、保存/交付均仍有成本。新增桥接改善用户恢复能力；**没有源码净删除、维护成本降低或可靠提速的证据**。
- 两个补充探针均不扩建：候选无第二种已接线工具；也无分类后向真实模型返回可恢复错误的适配。本轮不把固定 query→export 或人工 resume 算成多工具自主编排/模型纠错。

官方资料仅帮助理解：[Agent loop](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/core/agent-loop/README.md)、[Tools](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/tools)、[Conversation](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/conversation)、[Skills](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/skills)、[Compaction](https://deepseek-harness.github.io/deepseek-harness/en/reference/subsystems/compaction)。本地版本/配置/运行结论来自上述实际读取和本轮证据，不由官网替代。
