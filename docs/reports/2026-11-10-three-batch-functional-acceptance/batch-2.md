# 第 2 批 多轮记忆、混合任务与恢复

**本地受控验收不通过，完整业务验收未完成**。共 17 项。PASS 4，FAIL 2，BLOCKED 11，NOT_RUN 0。

使用当前工作区与隔离进程，未取得共享服务加载、真实模型或生产数据验收证据。 PASS 表示场景的全部适用关键断言已在表中层级验证。部分机制通过时保留该场景的 BLOCKED。

| 场景 | 受控结论 | 实际结果、替身及前提 | 测试选择 |
| --- | --- | --- | --- |
| M01 | BLOCKED · 原问句 ContextPacket 及原件核算 | 原问句确认只改年份，季度、指标、月分组、仅 Excel 和禁止文件保留。原件 2025 结果 3/2/1 已核，真实上下文→附件计算→聊天的完整连贯未验。 | `batch-2-exact / rewrite[M01`；`batch-2-core / owned_edit` |
| M02 | FAIL · 原问句 ContextPacket，无语义模型 | 增加公司维度为 pass_through，有效查询失去原季度和指标；下一步替换被澄清。控制组改用既有明确分组句式可处理。当前发布模型效果待验。 | `batch-2-exact / rewrite[M02`；`batch-2-core / explicit_edits_recover` |
| M03 | PASS · 原问句受控上下文及路由澄清 | 双目标后的原更正落为 clarify，没有产生猜测性有效查询。拥有会话的澄清前置回归亦通过。 | `batch-2-exact / rewrite[M03`；`batch-2-core / unresolved_reference` |
| M04 | BLOCKED · 真实工作窗口策略，原问句合成历史 | 合成 17 条历史、工作窗口 2，定位用语落为明确澄清，未编造继承。既有明确更正形式能从窗口外恢复。原问句未得到 3/2/1 的全链答复。 | `batch-2-exact / rewrite[M04`；`batch-2-core / explicit_edits_recover` |
| M05 | BLOCKED · 真实历史选择 | 受控多条已保存回答中选中正确完整上一答，不采用旧分析。未在原巡检对话验证最终表格五项及事实、建议区分。 | `batch-2-core / previous_answer_reference` |
| M06 | PASS · 原文件和隔离会话授权快照 | 同账号 A/B 的 SQLite 会话。A 分析绑定合成原件，B 的合法上下文、文件清单和请求均无 A 的原件、引用和 7319。前置出网候选无真实模型。 | `batch-2-exact / M06_M08` |
| M07 | PASS · 受控 Agent 与 fake 时钟 | 跨月恢复保留原执行时区和固定时间。实际 fake 查询仍为 2025-02-01 至 2025-03-01，恢复不换成新月。 | `batch-2-core / relative_month_tool`；`batch-2-core / resume_uses_original_snapshot` |
| M08 | BLOCKED · 隔离会话快照 | 第二会话明确请求生成 Excel，快照中无上一会话的禁止文件内容。新会话实际生成仍待贯通。 | `batch-2-exact / M06_M08` |
| O04 | BLOCKED · 同一 O03 下载夹具的真实 Excel 编辑 | 用固定副本操作修改 D1 为销售额（元），所有行与其他 sheet 逐格一致，错误旧哈希被拒。对话自动选版本及刷新下载依赖 O03 全链。 | `batch-2-exact / O04`；`batch-2-history / copy_uses_bounded_delta` |
| R05 | BLOCKED · 受控混合机制 | 复用知识+业务双目标及部分结果回归。原巡检输入的业务数据无独立获准快照，实际两目标及无文件端到端待验。 | `batch-2-core / knowledge_query_gap_loop`；`batch-2-delegated-partial / partially_delivers` |
| C01 | BLOCKED · 受控混合及文件回归 | 受控不同输入的知识子目标、月度查询、合并历史可完成；原巡检+实际业务数据+含两个结果的同一 Excel 未得到联通。 | `batch-2-core / knowledge_query_gap_loop` |
| C02 | FAIL · 原巡检附件，真实 Agent 直达工具，假数据库 | 读完附件后假查询抛运行错误，Agent 在送入附件核验前结束，未保留可独立处理的五项内容，终态 failed，无文件。已确认直达分支，受管委派可独立交付的回归通过。 | `batch-2-mixed-artifact / C02`；`batch-2-delegated-partial / partially_delivers` |
| C03 | BLOCKED · 隔离浏览器和后端取消回归 | 后端取消后拦截迟到结果，持久化失败态；现有浏览器夹具等待“暂存提问”超时，发生在点击停止前。原长附件浏览器取消→刷新未取得连贯证据。 | `batch-2-core / cancel_retains_failure`；`batch-2-history / closing_chat_memory`；`batch-2-browser / controls stop` |
| C04 | BLOCKED · 隔离 Agent 流恢复 | 观察者断开后原任务一次执行，重复提交不重复执行。未将巡检原件、浏览器网络变化、引用及文件下载串在同一运行。 | `batch-2-core / observer_disconnect`；`batch-2-mixed-artifact / G07` |
| C05 | PASS · 真实 create_agent 图与假模型、工具 | 132 次以上受控工具调用越过 256 条消息；原调用/回执配对，折叠后恢复旧证据，恢复推进不重复成功操作。 | `batch-2-retention-r2 / productive_graph`；`batch-2-retention-r2 / project_without`；`batch-2-retention-r2 / recover_prior_source` |
| C06 | BLOCKED · 实际本机浏览器，合成 API/SSE | A/B/C 并行切换、迟到流、草稿和任务状态隔离通过。当前 fixture 未覆盖原巡检请求的文件、引用随切换的关联。 | `batch-2-browser / isolates concurrent` |
| G07 | BLOCKED · 同一 O03 下载夹具及历史回归 | 重开 AgentRunStore 能定位同一产物，字节及哈希一致。历史答复和引用重载、附件预览分别通过。依赖 O03，仍缺同一用户登录→历史→引用→下载全链。 | `batch-2-mixed-artifact / G07`；`batch-2-history / history_reload`；`batch-2-browser / document card opens` |

## 缺陷、环境问题与依赖

- C02 优先。BoundedChatAgent.query_period 直达 I/O 的非权限技术异常穿出工具，外层错误收束只发已登记的结果。附件已读、尚未核验，独立目标无法继续。应在现有工具回执或受管委派中保留技术失败状态并允许不依赖查询的目标继续；权限与取消仍须终止。
- M02 次优先。新增维度原问句不被确定性条件编辑识别，pass_through 的有效查询失去季度与订单数；之后替换只能澄清。应在现有条件编辑合同或语义候选接缝绑定增加与替换的结构、原任务和可执行分组，避免单问句补丁。
- 浏览器使用隔离 43171 端口，API 替身；未拦截 /api 请求送到关闭的 127.0.0.1:1。停止按钮出现，但旧回归等待暂存操作超时，无法判断取消 UI。服务端取消及历史证据另记。长上下文第一次收集节点名截断，改为完整名后 4 项通过。
- O04、G07 仅使用第一批真实下载的同一测试夹具，原场景依赖 O03 保持 BLOCKED。第三批的知识库与平台检查可独立执行。

## 执行记录

| 记录 | 退出码 | 证据 |
| --- | --- | --- |
| `batch-2-core` | 0 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-2-core.xml) |
| `batch-2-retention` | 4 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-2-retention.xml) |
| `batch-2-retention-r2` | 0 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-2-retention-r2.xml) |
| `batch-2-exact` | 1 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-2-exact.xml) |
| `batch-2-mixed-artifact` | 1 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-2-mixed-artifact.xml) |
| `batch-2-history` | 0 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-2-history.xml) |
| `batch-2-browser` | 1 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-2-browser.xml) |
| `batch-2-delegated-partial` | 0 | [本地证据](../../../.tmp\verification\system-functional-20261110\batch-2-delegated-partial.xml) |

[累计结果表](results.csv) · [命令、实际节点与脱敏证据](evidence.json)
