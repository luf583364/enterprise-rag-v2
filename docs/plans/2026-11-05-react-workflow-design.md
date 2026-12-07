# 现有 Agent 循环整理：实施与验证

日期：2026-11-05。范围：当前普通聊天 bounded-agent 入口、工具反馈和对应过程展示；不重建编排体系。

## 负责人决定与完成边界

负责人已选择“先整理现有流程，CoT-SC 留作按需实验”。目标是在已有五层架构内，使无需外部资料的问题能够直接回答，需要资料的问题按实际反馈继续读取/查询/核验，且权限不足不会误伤不依赖该权限的任务。公开说明执行安排、实际动作和依据，不展示内部思维链。

本轮不增加采样、模型调用、任务分类器、第二套记忆/核验/编排、固定流程模板或文件能力。保留前序任务的候选修订、事实核验、恢复和交付接线。未修改共享开关、凭据、权限数据、数据库或服务进程，也未提交/切换 Git 分支。

## 原理与当前项目中的含义

[ReAct](https://arxiv.org/abs/2210.03629) 在一次任务中交替进行推理、行动与观察；“先理解再执行”和“先取证再分析”可以发生在同一个循环中，不需要另造两套流水线。论文中的 CoT-SC 与 ReAct 切换是特定问答基准的实验策略，不能作为企业权限或证据失败后的绕过路径。[Self-consistency](https://arxiv.org/abs/2203.11171) 通过多个生成结果的一致性选择答案；一致性本身不是企业事实证据。本轮没有实施这种多次采样。

本项目原来已通过 `create_agent` 执行工具循环。需要整理的是输入、观察和下一步含义，不能把源码中的“有 Agent”当作真实质量已通过。

| 用户需求与当前条件 | 在已有循环中应如何推进 | 完成依据 |
| --- | --- | --- |
| 解释、改写等已有上下文足够 | 直接回答，不必先查业务目录 | 满足用户问题和约束 |
| 询问附件或企业事实 | 读取/查询当前获准范围，检查缺口，再提交证据绑定候选 | 原核验和最终 Delivery |
| 多个操作存在依赖 | 先明确必要输入与完成条件，执行当前可做的动作，按观察修正下一步 | 各项真实结果及原需求覆盖 |
| 读取未增加证据 | 仅为明确缺口选择另一合法范围，或说明限制 | 不把一次未命中当作全文不存在 |
| 当前无对应查询权限/规则 | 返回不可执行条件，说明限制或澄清 | 不执行 SQL，不生成业务数值 |
| 已绑定授权撤销、来源变化、取消或期限失效 | 沿既有控制立即停止 | 不进入参数修复循环 |

这是同一循环内的判断原则，不是新增的六路路由。执行安排目前由已有模型指引表达，没有新增独立的持久化计划 DTO 或计划面板；自然语言选择质量仍需真实模型验收。

## 根因证据与实际修改

1. `apps/api/app/api/bounded_agent.py:build_agent.current` 原先在每次控制检查后无条件调用查询目录；目录服务要求 `business.analytics.execute`。没有该能力的普通用户尚未调用模型就失败。本地修复前回归显示期望一次模型调用、实际为零。现在只有具备该能力时才读取该目录，缺少能力返回空目录；原 `guard` 及真正执行时的 `require_query` 等检查保留。
2. `apps/api/app/application/bounded_chat_agent.py` 复用现有工具循环，始终提供可执行目录；目录外的月度查询返回 `AGENT_QUERY_NOT_AVAILABLE`，没有 SQL 或文件副作用。查询成功仍只给主模型完成元数据，不把业务结果外发。提示增加按需求和观察决定下一步，去掉 finding 标题必填与可选之间的矛盾。
3. 原工具观察将 `side_effects:false` 一律归为参数失败，混淆了未读材料、覆盖缺口和资源不可用。现在这些情形映射为既有 blocked 状态；真实参数错误保持 failed。成功读取、候选提交、委托和文件写出提供明确状态/下一步，提交完成不冒充核验成功。
4. `apps/web/src/components/ExecutionTaskProgress.vue` 将 blocked 展示为“暂不可执行”，适用于材料依赖与当前能力不可用；仍显示服务端安全详情。不重新解释业务结构，不改变 transport-error 与任务结果的区分。

调用接缝已核对：普通聊天入口 → `build_agent` → `BoundedChatAgent.stream` → 模型桥接、工具 middleware 与原 checkpoint → 已有 Evidence/Analysis/Delivery；进度沿原 SSE/消息快照进入 `ExecutionTaskProgress` 和 `MessageBubble`。显式技能及非流式入口没有切到新链。既有 JSON 工具回包补充字段，文字提交回执改为 JSON；生产者、middleware、测试 fixture 和合同同步。无新增对外 DTO/SSE 字段，无数据库迁移、依赖或功能开关。

相关受影响测试文件：`test_bounded_agent_workflow.py`、`test_bounded_chat_agent.py`、`test_bounded_agent_verified_delivery.py`、`test_generated_table_tool_feedback.py` 及 `ExecutionTaskProgress.test.ts`。测试中的查询 fixture 现在显式提供获准目录；一个旧 actor stub 增加实际能力接口。两条已有生成表格断言更新为当前结构化诊断、同源精确补读合同，未为迁就测试改动生产控制。

## 受控结果与可复验命令

本轮在真实 `create_agent` 图上使用脚本化 fake provider，验证实际接线和状态，不证明真实模型会自行选出正确动作。以下文字是合成测试内容。

| 案例 | 实际观察 |
| --- | --- |
| 无业务查询能力，问“解释一下总结与诊断的区别，不用查询” | 修复前零次模型调用并失败；修复后一次模型调用、零工具调用，交付“总结提炼已有内容；诊断分析问题及其依据。” |
| 模型请求不存在的查询规则 | `unavailable` 回到下一轮；零查询、零文件；进度为 blocked，不是参数失败；随后说明当前无可执行项 |
| 先提交候选但没有读取原文 | `read_required` → 实际读取“验收期限为到货后五天。” → `submitted` → 原核验委托；共三次主调用，仅委托输出作为答案 |
| 精确读取未命中后选择另一范围 | 首次 `no_new_content`，下一次读取真实段落；保留覆盖信息，没有把未命中解释成全文不存在 |
| 首次检查后权限发生变化 | 在下一步模型/工具调用前停止，不发答案，不转成可修复反馈 |
| 前端显示当前查询不可用 | 操作为“暂不可执行”，保留原因；不强迫把整体回答标为失败，也不伪装成连接中断 |

后端验证环境复用 `tests/agent_comprehensive_runtime/python-packages` 的已安装图依赖，临时运行与文件均位于本轮专用目录。设置：

```powershell
$env:PYTHONPATH='tests/agent_comprehensive_runtime/python-packages;apps/api'
apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_bounded_agent_workflow.py apps/api/app/tests/test_bounded_chat_agent.py apps/api/app/tests/test_bounded_attachment_read.py apps/api/app/tests/test_bounded_agent_verified_delivery.py -k 'not flag_is_off_by_default_and_mirrored' -q --basetemp=tests/.react-workflow-check/regression2
apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_bounded_agent_online.py apps/api/app/tests/test_bounded_operation_progress.py apps/api/app/tests/test_bounded_request_time.py apps/api/app/tests/test_bounded_transformation_context.py apps/api/app/tests/test_generated_table_tool_feedback.py -q --basetemp=tests/.react-workflow-check/seams
apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_generated_table_tool_feedback.py -q --basetemp=tests/.react-workflow-check/feedback
```

- 主受影响范围：92 项通过。取消、来源/版本隔离、恢复、附件读取和原核验交付回归包含在该组及相邻组中。
- 相邻范围：首次 46 通过、2 条旧断言失败；按上述实际合同修订后，受影响文件的 9 项全部通过。相邻组去重共 48 项，结合主范围去重共 140 项。未无变化重跑其它已通过案例。
- 排除 1 条旧配置断言：它要求共享根 `.env` 为 false，但该工作树此前已开启原功能。本轮未更改开关，也不把未执行项算通过。不是完整合并/发布门禁。
- 前端在 `apps/web` 执行 `node node_modules/vitest/vitest.mjs run src/components/ExecutionTaskProgress.test.ts src/components/MessageBubble.test.ts`，70 项通过；`node node_modules/vue-tsc/bin/vue-tsc.js --noEmit` 退出 0。
- 局部差异空白检查通过。Windows 本地 TestClient 需要脱离受限沙箱使用本机 socketpair；该测试执行未使用真实模型或企业数据库。

本轮临时测试目录与日志清理；保留上述可复验用例和本记录。测试脚本中的依赖名称、fake 输入及输出可直接核查。测试数量不能代替真实模型/真实业务验收。

## 兼容、加载与回退

旧 checkpoint 的工具字符串仍按原消息读取，旧结果和历史不重写。新工具状态只影响本次操作观察，最终答案、引用、文件和可恢复状态仍由原接线决定；保留已有需求驱动 Delivery、事实核验与同源修订。没有另建引用映射或记忆。

沿用 `FF_V2_BOUNDED_CHAT_AGENT_V1`，没有新增或修改配置。共享进程尚未由本轮重启，因此源码通过不代表其已加载。加载后端修改需在获准维护窗口重启目标 API；前端是否热更新取决于现存服务，本轮未启动或重启页面服务。

局部回退应通过本轮差异撤销 `current` 中目录能力分离、工具状态/提示及前端 blocked 标签，同时还原对应测试/文档。该工作树含大量既有未提交和未跟踪成果，禁止整文件 `git restore`/删除来代替局部回退。若需要整体退出 bounded-agent，可按原合同关闭原开关并经授权重启，但这会同时退出此前已接入的该入口能力，不是本轮局部回退。

## 未验证范围与下一步门槛

没有沿用已结束的真实外发窗口；本轮真实模型调用为零。未实测真实模型的工具选择、复杂任务成功率/成本、真实员工权限组合、浏览器实时/历史操作或共享进程加载；已运行的前端组件与后端接缝测试不能替代这些证据。也未执行全仓合并/发布门禁。

本轮修复不能保证模型不再误判事实，不能宣称任意文件操作已具备。现有逐次模型选择仍可能误选工具或重复操作；权限和核验检查继续独立生效。若后续需要真实质量比较，应另定合成材料、模型、调用/token/费用额度和验证时间窗口，再比较相同任务的直接回答、补读和修订结果。

CoT-SC 留作独立按需实验：只有单次候选的推理不稳定、可明确比较答案且预算允许时才考虑；不能用于投票获得权限、抵消证据不足或以多数票替代事实核验。本轮未新增实验开关或预留框架。
