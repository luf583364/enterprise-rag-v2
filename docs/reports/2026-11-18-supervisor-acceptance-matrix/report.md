# Supervisor 验收矩阵（交付包 C）

- 生成日期：2026-11-18
- 目标：对照架构设计第 13 节和第 14 节，收口当前可审查的实现、验证证据和未完成项。
- 本交付包范围：只整理验收材料，不修改生产代码、不安装依赖、不调用网络、真实模型、embedding、销售或物流系统。
- 进度口径：截至 2026-11-19 当前工程估计约 93%；这是工程实现与受控验收证据覆盖估计，不是测试通过率、部署就绪率或正式切换比例。
- 当前建议：**保留试验入口**。

## 结论分级

| 标记 | 含义 |
| --- | --- |
| `已验证` | 有当前工作树代码、受控命令和可复查回执共同支持 |
| `合同/替身` | 合同、静态接缝或合成替身通过；不能外推为真实业务或真实 RAG 质量 |
| `未证明` | 已有实现方向或材料，但缺少完成条件要求的闭环证据 |
| `环境阻断` | 测试已收集或启动，但验证环境未产生产品断言 |

## 设计对应关系

| 设计第 13 节顺序 | 当前实现/边界 | 当前判定 | 主要证据 |
| --- | --- | --- | --- |
| 1. 计划与需求 | 复用 Query Routing、确定性槽位、`SupervisorTaskPlanV1`；原请求、授权和展示约束保留 | `合同/替身` | `apps/api/app/domain/agent_run/supervisor_task_plan.py`；`apps/api/app/domain/context/rewriter.py`；进度文档 |
| 2. 任务级协调 | 一个权威计划；按 Goal 选择、依赖绑定、结果复用和重复停止沿现有控制面执行 | `已验证`（受控范围） | `gc1`、`gc2`、`gc4`、`sp-guards2`；`apps/api/app/application/orchestration/bounded_chat_agent.py` |
| 3. Deep Agents 接入 | 固定候选环境 `deepagents 0.7.38`、`langchain 1.5.0`、`langgraph 1.2.20`；只允许注册工具和显式命名委派，文件、脚本、通用委派和 SDK Todo 写入拒绝 | `合同/替身` | `supervisor-sdk-b1`、`sp-catalog1`、`sp-chain2`；`.tmp/verification/sv-b/` |
| 4. 执行与缺项补查 | 销售→物流依赖、typed gap、预算/防重复/取消/迟到保护及补查进入原 Evidence admission 已接通 | `已验证`（同步主链）/`合同/替身`（补查） | `sales-logistics-offline-receipt.json`、`gap-chain1`、`sup-ing5`、`sup-final-bind` |
| 5. 恢复与状态 | 恢复前检查身份、会话、来源、权限、Scope 和回执；未知窗口不冒称恰好一次；材料 v2/finalization 绑定已存在 | `合同/替身`；完整运行闭环未证明 | `gr5`、`kr2`、`sp-attempt1`、`full-chain-blocked.json` |
| 6. 验证与部分交付 | 正确性/充分性分开；Goal 拒权可保留独立兄弟结果，Evidence/Delivery 投影支持 partial/refused/failed | `合同/替身`；跨出口未证明 | `permission-partial-full-3`、`current-permission`；`apps/api/app/tests/test_multi_goal_result_binding.py`；`apps/api/app/tests/test_supervisor_task_plan.py` |
| 7. 方法与展示 | 只读固定 Skill、Todo/Run/Progress/AnswerView/API/SSE/历史投影和 Delivery-only 展示复用已形成 | `合同/替身`；完整 UI/API 混合运行未证明 | `methods-b3`、`sse-supervisor-20261117-a3`、`presentation-reuse`、`current-presentation-pure`；进度文档 |
| 8. 综合证据与人工建议 | 已有离线审查和失败边界；尚无同一 Goal 的补查收益闭环、真实成本对照和完整切换材料 | `未完成` | `docs/reports/2026-11-18-supervisor-rag-gap-baseline/report.md`；本报告“阻断项” |

## 核心验收矩阵

| 验收项 | 当前能证明的结果 | 证据强度 | 仍缺什么 |
| --- | --- | --- | --- |
| 销售结果绑定物流输入 | 受控场景中销售回执提取订单 ID，物流只消费该回执；空销售不查物流，重复选择不增加业务查询 | `合同/替身` | 完整 `run_chat_stream → Run → SSE → history → frontend` 运行收据 |
| 查询、复用、重做可追踪 | Run、attempt、调用计数、进度指纹、未知窗口和迟到结果已有合同与定向回归 | `已验证`（控制边界） | 复杂主场景的跨出口统一运行证据 |
| 分支拒权与部分交付 | 独立 Goal 拒权保留 typed terminal result；依赖节点阻塞，独立兄弟继续；合法结果可进入 partial | `合同/替身` | 完整聊天/API/SSE/历史/前端混合验证 |
| 仅改变展示形式 | Delivery-only 复用分支保持 Evidence/Citation/Block 身份，跳过 Routing/Execution/Evidence/Analysis | `合同/替身` | 完整 DeliveryRequest 持久化、当前来源/权限复核和混合运行收据 |
| 恢复前复核 | 当前实现复核 actor/session/Grant/source/Scope/回执绑定；来源变化或撤权按 fail-closed 处理 | `合同/替身` | 通过受限 Windows 异步环境的完整补查恢复运行 |
| 未持久化结果窗口 | 未落盘回执标为 unknown，不声称恰好一次；迟到旧 attempt 不能覆盖当前进度或重新完成 | `已验证`（受控回归） | 业务主链所有异步工具的真实运行覆盖 |
| 普通知识问答 | 固定候选环境下有引用的普通知识链、材料阶段恢复和独立核验定向通过 | `合同/替身` | 真实模型/资料范围和完整主链运行证据 |
| 复杂 RAG 补查 | gap 分类、一次有界补查、Evidence ingress、parent 不可变和重复/撤权边界已有证据；当前活动 Release 下同一文档/revision 的 source-backed parent/supplement 已穿过离线 Runner 的 Evidence V8 → Analysis V8 → Delivery V7 → finalization | `已验证`（离线 source-backed contract）/`合同替身`（收益与真实质量） | 仍缺正式真实 RAG 收益对照、真实模型/embedding 成本和未向被测 Agent 暴露冻结答案的正式质量结论 |
| 正确性与充分性 | 原文事实核验、覆盖分类、缺项/冲突/时效边界已分离 | `合同/替身` | 真实复杂问题中补查确实补齐关键事实或减少重复取证 |
| 终态与展示一致 | Run/Progress/AnswerView 分离；`ready/partial/refused/failed` 有状态映射；SSE/历史投影保留 Supervisor 状态 | `合同/替身` | 完整不同 SSE 分块、取消、迟到结果和服务端到前端运行证据 |
| 撤权后历史读取 | 相关结果读取继续带当前授权/来源检查；已核对的销售/知识材料不直接绕过 guard | `合同/替身` | 所有聊天消息历史和展示复用消费者的统一收据 |

## 证据索引

### 已通过或可复查的受控批次

| 批次 | 结果 | 覆盖边界 |
| --- | --- | --- |
| `.tmp/verification/supervisor-implementation/lf2/` | 5 passed，28.36s | 销售→物流受控整链；模型、业务数据和追踪器为替身 |
| `.tmp/verification/supervisor-implementation/gc3/` | 118 passed，297.12s | 共享 DAG、运行装配、预算、上下文和兼容回归 |
| `.tmp/verification/supervisor-implementation/kr7/` | 2 passed，14.40s | 普通知识带引用交付、材料中断恢复；不代表复杂 RAG 收益 |
| `.tmp/verification/supervisor-implementation/sp-chain2/` | 13 passed，57.60s | 固定 SDK 的专业知识委派、覆盖修订和恢复 |
| `.tmp/verification/supervisor-implementation/sp-guards2/` | 33 passed，121.73s | 重复委派、迟到/取消模型回调、指纹和既有恢复 |
| `.tmp/verification/supervisor-implementation/sp-reg2/` | 41 passed，23.04s | 有界 Agent、预算/取消和兼容入口 |
| `.tmp/verification/supervisor-implementation/sup-ing5/` | 42 passed，15.44s | 补查合同、共享 scheduler、注册 adapter→Evidence admission、恢复和边界保护 |
| `.tmp/verification/supervisor-implementation/sup-final-bind/` | 17 passed，14.32s | 补查 action/controller 绑定和最终接缝保护 |
| `.tmp/verification/supervisor-mainline/` | `4 passed` 等定向投影/补查接缝证据 | 当前工作树的计划、状态、历史和累计 Evidence 合同接缝 |
| `.tmp/verification/sv-p6-lf-dry/c-base/receipt.json` | 退出码 0 | 容器、销售/物流注册规则、来源绑定和 profile/schema 控制；真实 DB/provider 请求为 0 |
| `.tmp/verification/supervisor-mainline/sales-logistics-offline-receipt.json` | `2 passed` | 同步五层销售→物流主链；依赖回执、Evidence/Analysis/Delivery、部分失败、取消和迟到状态 |
| `.tmp/verification/supervisor-delivery-b/contract-and-revocation-rerun` | `4 passed` | 补查 finalization、恢复绑定和撤权前置拒绝；完整异步运行仍未证明 |
| `.tmp/verification/supervisor-mainline/cross-exit-plan-final2` | `2 passed` | 同一计划 hash 穿过 Run、TaskProgress、事件流和 Server Memory 历史；HTTP/浏览器仍未覆盖 |
| `.tmp/verification/supervisor-mainline/current-*` | 当前工作树复核：销售→物流 `2 passed`、展示纯投影 `2 passed`、补查合同 `3 passed`、权限分支 `2 passed` | 四组定向合同/替身证据；不替代完整 `run_chat_stream → Run → SSE → Server Memory/History → Frontend` 运行收据 |
| `.tmp/verification/supervisor-mainline/current-supervisor-core` | Supervisor 计划、方法和专业子 Agent 测试集通过 | 主 Agent/专业子 Agent 控制面回归；不替代完整用户运行 |
| `.tmp/verification/supervisor-mainline/current-deep-agents` | `6 passed` | Deep Agents 配置与受控适配回归；不替代真实模型运行 |

上述批次来自固定候选环境或受控替身。它们证明实现接缝和控制语义，不能替代真实业务系统、真实模型或完整用户运行验收。

### 失败和未证明记录

| 记录 | 结论 |
| --- | --- |
| `.tmp/verification/supervisor-mainline/sales-logistics-matched-blocked.json` | 12 项已收集；匹配场景运行 90 秒无输出，Windows AnyIO/asyncio `socketpair` 阻断，产品结论 `not_proven` |
| `.tmp/verification/supervisor-mainline/full-knowledge-chain-fixed-blocked.json` | 18 项已收集；最小完整知识主场景运行 60 秒无输出，环境阻断，产品结论 `not_proven` |
| `docs/reports/2026-11-18-supervisor-rag-gap-baseline/audit-result.json` | 离线审查确认没有同一 Goal 的补查收益配对；不计算收益百分比 |
| `test_supervisor_goal_execution.py` 当前收集 | `ModuleNotFoundError: langchain_core.pydantic_v1`；`langchain` 与 `langchain-core` 接口不匹配，未进入产品断言，不计为产品通过或失败 |
| `docs/plans/2026-11-17-supervisor-implementation-progress.md` 中 `cf5`、`sp-chain1`、`sup-exec1/2/3`、`sup-ing1/2/3`、`gr2/3` | 原始失败和后续修正边界保留；不能把失败批次与修正批次拼成一次全绿运行 |

## 调用、耗时与成本边界

| 维度 | 已知范围 | 未知/限制 |
| --- | --- | --- |
| 业务查询调用 | 受控销售→物流场景中销售、物流各一次；重复销售选择复用，不增加 SQL；P6 离线容器真实 DB/provider 请求为 0 | 没有真实销售/物流系统调用，不得外推生产耗时 |
| 知识检索调用 | 普通知识和补查合同记录了受控检索、预算、重复和恢复语义；补查批次不是质量收益测量 | 没有真实模型、embedding、网络或外部资料范围验证 |
| 子 Agent 调用 | `sales`/`logistics` 不增加业务查询；RAG 候选提交计入同一 Run；受控覆盖修订场景的模型动作次数有记录 | 不能据此估算正式服务成本或吞吐 |
| 测试耗时 | 受控批次已记录 3.87s–297.12s 的测试运行时间，具体见对应 `command.json`/日志 | Windows 异步阻断使完整主链耗时不可测 |
| 模型/embedding/网络成本 | 当前授权范围内没有真实调用，正式成本为未知 | 不填零；如需正式切换证据，另行申请模型、embedding、网络、资料范围和 Token/时间预算 |

## 关闭、停用与回退

| 操作 | 当前行为 | 影响 |
| --- | --- | --- |
| 默认关闭 | `FF_V2_BOUNDED_SUPERVISOR_V1=false`；`FF_V2_PRESENTATION_DELIVERY_REUSE_V1=false` | 新任务不进入 Supervisor/展示复用试验入口，原路径和既有数据控制保留 |
| 正常关闭 | `FF_V2_BOUNDED_SUPERVISOR_V1=false` | 只影响新任务选择；已在途任务继续沿创建时固定且仍合法的运行器 |
| 紧急停用 | `FF_V2_BOUNDED_SUPERVISOR_STOP_V1=true` | 阻断继续执行和恢复；不删除检查点、回执、冻结评测或用户数据 |
| 安全回退 | 保留兼容入口和原运行器；不把已执行任务自动转交旧运行器 | 回退后仍需按当前身份、会话、来源和权限读取；不通过旧材料绕过新控制 |

配置镜像位置：根 `.env`、`.env.example`、`apps/api/config/application.local.yaml`、`apps/api/config/application.example.yaml`。当前试验开关保持关闭，未重启共享服务。

## 当前跨出口定向复验补充

- 当前工作树的前端定向回归命令为 `npm test -- --run src/stores/chat.delivery-view.test.ts src/stores/chat.error-delivery.test.ts src/stores/chat.execution-progress.test.ts src/stores/chat.server-memory.test.ts src/stores/chat.lifecycle.test.ts src/stores/dialogue.business.test.ts src/utils/sseParser.supervisor.test.ts src/utils/sseParser.progress.test.ts`，结果为 `8` 个文件、`147 passed`。覆盖 SSE parser、Supervisor 进度、AnswerView、Server Memory、历史恢复、取消和迟到结果。
- 后端同步投影、展示复用和权限分支定向结果分别为 `7 passed`、`2 passed`、`2 passed`，对应运行目录为 `.tmp/verification/supervisor-mainline/cross-exit-plan-current`、`.tmp/verification/supervisor-mainline/cross-exit-presentation-current` 和 `.tmp/verification/supervisor-mainline/cross-exit-permission-current`。
- 本批未修改生产代码、配置、冻结答案或共享环境，也未重复已知 Windows 异步 `socketpair` 阻断；上述结果属于当前工作树的定向合同/投影证据。
- 当前工作树执行 `npx vue-tsc --noEmit -p tsconfig.json` 通过；该结果只覆盖前端类型合同，不替代浏览器或真实 API 运行证据。
- 两个最小接缝当前工作树复验：`test_supervisor_supplement_ingress.py -k registered_supplement` 为 `1 passed`；`test_presentation_delivery_reuse.py` 为 `3 passed`，`test_presentation_reuse.py` 为 `4 passed`。展示复用两份测试合计覆盖 API 不进入 `run_chat_stream`、身份/终态筛选和当前来源撤权复核；受影响模块与测试 `py_compile` 及本报告/进度文档 `git diff --check` 通过。前者包含既有 Pydantic warning，未出现失败断言。

## 阻断项与完成条件

当前不能宣布总目标完成，原因集中在四项：

1. 仍缺一份把同一次完整 `run_chat_stream → Run → SSE → Server Memory/History → Frontend` 运行、成功/拒绝/失败/部分交付/取消/迟到结果统一串起来的收据；当前已取得真实异步 Run 事件并回放到前端 parser 的收据，以及独立 HTTP/SSE 桥接收据。
2. 补查后的累计 Evidence V8 → Analysis V8 → Delivery V7 → finalization 已有真实 `run_chat_stream` 消费和合同接缝证据，但尚未取得补查场景穿过 BoundedChatAgent、Run、Server Memory/History 和前端的单次完整异步收据。
3. 已有同一活动 Release、同一文档和同一 revision 的离线来源配对，证明补查补进了原文支持的关键事实并避免重取 parent 已覆盖的工艺案例；但该收据尚未由运行时 materialize 成完整 Evidence V8 → Analysis V8 → Delivery V7 闭环，仍不能作为正式复杂 RAG 收益结论。
4. 没有真实模型/embedding/外部系统调用的耗时和成本证据；当前环境阻断不能被写成产品通过。

补充审计结论：finalization 持久化回调和失败保留旧状态的边界已存在，并有中断/恢复合同覆盖；当前缺口是完整异步运行收据，不是已确认的 finalization 生产代码缺失。

## 人工切换建议

当前建议：**保留试验入口**，不进入正式人工切换评审。

进入人工切换评审前至少补齐：

- 一条完整销售→物流主场景的跨层异步运行收据；
- 一条穿过运行时的同一 Goal 复杂 RAG 补查收益收据，包含 parent/cumulative Evidence、Analysis/Delivery hash 和停止原因；当前已有离线来源配对收据，但未闭合运行时交付；
- 权限拒绝、部分交付、取消、迟到、撤权和历史读取的混合出口一致性收据；
- 真实模型/embedding/来源范围授权下的调用、耗时、Token 和成本对照。

本报告保留冻结答案和历史失败记录；本次审计新增的生产接缝仅限补查 finalization 持久化提交和知识库展示复用的当前权限复核，未新增平行编排或修改共享环境。
剩余验证所需的具体范围、预算、停止条件和回退要求见 `docs/reports/2026-11-18-supervisor-acceptance-matrix/authorization-request.md`。

## 2026-11-18 主任务完成审计增量

- `KnowledgeAgentExchange.commit_supplement()` 现在通过 `persist_finalization` 在内存终态发布前提交完整 finalization snapshot；持久化失败保留 supplement，避免恢复时把中断窗口重复执行为新的 Analysis/Delivery。
- 展示复用选择器支持 `source_revalidator`；聊天 API 使用现有 `ConversationKnowledgeAccess` 复核知识库引用的当前文档权限，缺少 `file_id` 的知识引用 fail closed。
- Server Memory 随 AnswerView 保存 `presentation-access-binding.v1`，复用时重新核对 actor/session、authorization revision、release、data profile、capability registry 和 source binding 版本；缺失或变化时回到普通路径，避免 `db_row`/`analytics_snapshot` 裸复用。
- 新增离线同 Goal 补查配对收据：`.tmp/verification/supervisor-rag-supplement-paired/offline-receipt.json`，证明 parent 缺项、独立 supplement Evidence、累计 Evidence、Analysis/Delivery hash 和 parent 不可变；正式真实 RAG 收益仍标记为未证明。
- 本批验证：补查注册场景 `1 passed`，展示复用纯合同 `5 passed`、API 场景 `3 passed`，受影响 Python `py_compile` 和 `git diff --check` 通过。

## 2026-11-18 当前工作树复验

- 补查主链当前工作树复跑：`pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k registered_supplement --basetemp .tmp/verification/supervisor-delivery-b/final-registered`，结果 `1 passed`；覆盖 parent 不可变、typed gap、bounded supplement、累计 Evidence V8、Analysis V8、Delivery V7、material finalization、restore、迟到/篡改拒绝和重复 receipt 复用。
- 补查恢复与权限合同复跑：`pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k "finalization_binding or revalidate_goal_knowledge_scope or current_access_revocation" --basetemp .tmp/verification/supervisor-delivery-b/final-contract`，结果 `1 passed`；material v2 parent Analysis request 恢复复跑结果为 `1 passed`。
- 主计划、Run/Progress/SSE/History 投影复跑：`pytest -q apps/api/app/tests/test_supervisor_mainline_acceptance.py apps/api/app/tests/test_supervisor_task_plan.py -k "mainline or state_projection or partial_permission_projection or run_view_projects_plan or server_memory_projects_persisted_plan_without_progress_snapshot or supervisor_run_progress_sse_and_history_keep_one_plan_binding" --basetemp .tmp/verification/supervisor-mainline/final-cross-exit`，结果 `8 passed`。
- 受影响生产代码和测试 `py_compile` 通过。全仓 `git diff --check` 仍会报告既有无关前端空白，不在本批修复范围；该结果不改变包 B 的定向测试结论。
- 本次复验未新增生产编排、未安装依赖、未修改共享环境、未调用真实模型/embedding/网络或销售/物流系统。总体仍不能替代完整 HTTP/SSE/浏览器混合运行和真实复杂 RAG 收益证据，人工建议继续为**保留试验入口**。
- A 类离线混合出口新增补查回放：`.tmp/verification/supervisor-mainline/supplement-cross-exit/supervisor-supplement-replay.json`。后端补查消费 `1 passed`，前端同一收据 `sseParser.supervisor.test.ts` 为 `1 file / 12 passed`；收据绑定 parent/cumulative Evidence、Analysis、Delivery 和 finalization 哈希。该结果提升了补查事件跨前端解析的证据等级，仍不等于真实 HTTP 连接、浏览器渲染或真实复杂 RAG 收益。

## 2026-11-18 真实异步 Run 事件跨出口回放

- 固定候选环境通过短路径 IOCP launcher 实际运行 `test_supervisor_lf_chain.py -k "test_supervisor_one_plan_sales_receipt_drives_logistics and matched"`：`1 passed, 11 deselected in 18.33s`。
- 从同一 Run journal 生成 `.tmp/verification/supervisor-mainline-cross-exit/real-run-replay.json`，包含 33 个事件，runner 为 `deep-agents-supervisor.v1`，首事件 `start`，末事件 `done`。
- 使用该真实事件收据运行前端 `sseParser.supervisor.test.ts`：`1 file / 12 passed`；覆盖 whole/event/byte、LF/CRLF、终态后迟到事件、Chat 投影和取消。原始日志为 `.tmp/verification/supervisor-mainline-cross-exit/frontend-sse-parser.log`。
- 该证据把真实异步 Run 事件接到前端解析层，但仍不等于浏览器真实连接，也没有闭合补查后的 Server Memory/History 混合收据；复杂 RAG 收益和真实模型/embedding/来源成本仍未证明。

## 2026-11-19 主链状态投影与在线 Runner 收口

- 发现并修复一个直接影响验收的状态合同缺口：当前 Delivery 阶段收到 `completed` 时，Supervisor 状态投影此前错误保留为 `running`。修复位置为 `apps/api/app/application/orchestration/supervisor_task_plan.py`，并增加对应回归测试。
- 定向回归命令：`pytest -q apps/api/app/tests/test_supervisor_task_plan.py -k "current_completed_phase or state_projection_preserves_answer_view" --basetemp .tmp/verification/supervisor-mainline/status-projection-regression`，结果 `5 passed`。
- 在线 Runner 收口命令：`UDP_TEST_MODE=online_lf .tmp/verification/sv-b/env/Scripts/python.exe .tmp/verification/supervisor-async-env-research-20261118/run_udp_pytest_short.py`，结果 `pytest exit=0`。
- 收据：`.tmp/verification/sv-short/online-lf-receipt.json`，确认同一 `deep-agents-supervisor.v1` Run 的 Run、ExecutionProgress、Evidence、Analysis、Delivery 和销售/物流两个 Goal 均为 `completed`，事件 journal 共 `35` 条。
- 验证仍是隔离确定性替身环境；未调用真实模型、embedding、网络、浏览器或销售/物流系统。该收据加强了主线状态一致性证据，不构成真实复杂 RAG 收益证明。
- 当前保守总体进度约 **84%**；目标保持 `active`，人工建议保持**保留试验入口**。

### 状态修复后的业务回归

- 同一隔离 IOCP launcher 重跑 `test_supervisor_lf_chain.py` 全部参数化场景：`12 passed in 57.66s`。
- 覆盖销售→物流绑定、空结果、物流失败、撤权、重复调用、乱序、恢复、来源变化、权限拒绝、命名专业子 Agent 和无进展停止。
- 该结果只证明状态投影修复未破坏既有主链语义；不改变真实复杂 RAG 收益、真实模型/embedding 成本和正式切换仍未证明的结论。

### Server Memory/History 跨出口复验

- 复用既有单计划绑定测试：`test_supervisor_run_progress_sse_and_history_keep_one_plan_binding` 与 `test_server_memory_projects_persisted_plan_without_progress_snapshot`，结果 `2 passed`。
- 同一 Supervisor plan hash 已确认可穿过 Run、TaskProgress、SSE、Server Memory 和历史投影；没有新建旁路编排。

### 冻结 RAG 材料复核

- 既有冻结产物仍只能核对 release/index/embedding 指纹、document/chunk hash、检索排名和访问拒绝结果；它本身没有原文文本及完整 parent/supplement 配对收据。
- 当前新增 `.tmp/verification/supervisor-mainline/real-source-supplement-paired/receipt.json`，证明同一活动 Release、同一文档和同一 revision 下的 source-backed parent/supplement 配对，并记录原文 locator、content hash、`retrieval_calls=2` 和有界停止原因。
- 该 source-backed 配对的 `formal_real_rag_benefit_proven=false`，因为 receipt 明确标记 `evidence_view` 与 `analysis_delivery` 未由运行时 materialize；它支持来源配对事实，不等于正式复杂 RAG 收益、真实模型/embedding 质量或正式成本证明。
- `.tmp/verification/supervisor-rag-supplement-paired/offline-receipt.json` 仍是另一份 `execution_mode=offline_synthetic` 合成合同证据，不能与最新 source-backed receipt 混写。

### 版本、配置与回退收口

- 隔离候选环境版本为 `deepagents 0.7.38`、`langchain 1.5.0`、`langchain-core 1.8.0`、`langgraph 1.2.20`、`langgraph-checkpoint 4.3.1`、`langgraph-checkpoint-sqlite 3.1.3`；共享 `apps/api/pyproject.toml` 未因本任务升级，不能把候选环境写成已发布部署版本。
- 根 `.env` 当前保持 `FF_V2_BOUNDED_SUPERVISOR_V1=false`、`FF_V2_BOUNDED_SUPERVISOR_STOP_V1=false`、`FF_V2_PRESENTATION_DELIVERY_REUSE_V1=false`；`.env.example` 与两个 YAML 镜像保留对应安全默认值。
- 正常关闭只影响新任务；紧急停用阻断后续 Supervisor 动作和恢复；回退不删除 Run、checkpoint、回执、历史或冻结材料，也不把在途 Run 自动交给旧 Runner 重做。
- 当前人工切换建议仍为 **保留试验入口**，不进入正式人工切换评审；版本/配置/回退说明已具备，真实复杂 RAG 收益、真实成本和浏览器/正式部署收据仍未完成。

## 2026-11-19 source-backed 补查运行收据

- 使用固定候选环境和既有 IOCP/UDP 隔离 Runner 执行：`UDP_TEST_MODE=source_backed .tmp/verification/sv-b/env/Scripts/python.exe .tmp/verification/supervisor-async-env-research-20261118/run_udp_pytest_short.py`，结果 `pytest exit=0`，`2 passed`。
- 覆盖合成与 source-backed 两个参数；source-backed 绑定活动 Release `release-17784424f9d447e4b5a584732ce29954`、文档 `764aacb42cef45ad8eb1651caa534e02`、revision `baseline-revision-0d687300959fc4ccf20c8455be3ddc8382b924865b3310c7` 和 document index `document-index-4ec17929c7c344b2a7a2264e92e1b95f`。
- 收据 `.tmp/verification/supervisor-mainline/real-source-supplement-runtime/receipt.json` 绑定 parent Evidence、supplement Evidence、累计 Evidence V8、Analysis V8、Delivery V7、Delivery projection 和 finalization；`parent_evidence_immutable=true`、`delivery_uses_cumulative_evidence=true`。
- 该批次将 B 类推进为“离线 source-backed contract 已验证”，但 `formal_real_rag_benefit_proven=false` 继续保留：当前没有真实模型/embedding 调用，也没有冻结答案隔离下的正式收益对照或成本证据。
- 总体进度保守调整为约 **86%**；目标保持 `active`，人工建议仍为 **保留试验入口**。

## 2026-11-19 同一 Run 的 HTTP/SSE/History/Frontend 收据

- 修正 HTTP bridge 验收夹具遗漏的 `server_session_memory=true` 开关；该修正只影响测试夹具，未修改生产内存或 Run 持久化实现。
- `pytest -q apps/api/app/tests/test_supervisor_http_sse_bridge.py --basetemp .tmp/verification/supervisor-mainline/http-sse-history-final`：`1 passed`。
- 收据 `.tmp/verification/supervisor-mainline/http-sse-history-final/test_supervisor_http_sse_bridg0/supervisor-http-sse-receipt.json` 绑定同一 `run_id=9be811fce9154b648a4730e7d7295e088bbf1aba2478e682bf8f62118fd26153`，证明 FastAPI `/api/chat`、Run、SSE、Server Memory/History 使用同一确定性本地流替身完成；事件顺序为 `start → task_progress → answer_view → answer_delta → done`，Run 为 `completed`，History 为两条消息且 assistant 为 `complete`。
- 同一事件回放 `.tmp/verification/supervisor-mainline/http-sse-history-final/test_supervisor_http_sse_bridg0/frontend-replay/supervisor-http-sse-replay.json` 交给 `sseParser.supervisor.test.ts`，结果 `1 file / 12 passed`；原始日志为 `.tmp/verification/supervisor-mainline/http-sse-history-final/frontend-sse-parser.log`。
- A 类跨出口证据已从分段收据推进为同一确定性本地替身 Run 的 HTTP/SSE/History/Frontend 收据；仍未覆盖浏览器真实连接、正式部署实例或真实模型/业务系统。
- 总体进度保守调整为约 **88%**，目标保持 `active`；B 类正式复杂 RAG 收益、C 类真实模型/embedding/来源成本和人工切换确认仍缺失，建议继续**保留试验入口**。
## 2026-11-19 B 类 source-backed runtime 收据

- 已运行 `UDP_TEST_MODE=source_backed .tmp/verification/sv-b/env/Scripts/python.exe .tmp/verification/supervisor-async-env-research-20261118/run_udp_pytest_short.py`，结果 `2 passed`。
- 实际本地 `SqliteVectorStore` 在同一活动 Release、文档 revision 和 source binding 下命中 parent `b0`、supplement `b10`。
- 收据已绑定 parent/supplement/cumulative Evidence、Analysis V8、Delivery V7、Delivery projection 和 finalization hash；`formal_real_rag_benefit_proven=false`。
- 该收据关闭 B 类“离线 source-backed contract”收口项，但不关闭正式复杂 RAG 收益门槛；不覆盖真实生产检索器装配、真实模型、embedding、外部业务系统、正式部署浏览器端到端运行或人工切换确认。
- 强模型复核确认：当前 source-backed 收据把 `SqliteVectorStore` 装配在独立 `RetrievalService` 中，并替换了 `retrieval.retrieve_raw`、快照源和 Scope Registry；因此 `production_assembly_runtime_proven=false`，不能把该收据升级为生产 Supervisor runtime 证据。

## 2026-11-19 生产装配隔离探针

- 使用 `.tmp/verification/sv-short/actual-index/app.db` 的隔离副本运行验证脚本；`PROBE_MODE=retrieval_only` 成功初始化生产 `Container` 的检索装配，收据 `.tmp/verification/supervisor-mainline/production-assembly-runtime/production-retrieval-assembly-receipt.json` 确认真实 `SqliteAuthorizedKnowledgeBaseSnapshotSource`、`DescriptorKnowledgeBaseSnapshotArtifactResolver`、`RetrievalService` 和 `KnowledgeSearchTool`，外部模型、embedding、网络和业务系统调用均为 0。
- `PROBE_MODE=goal` 收据 `.tmp/verification/supervisor-mainline/production-assembly-runtime/production-goal-assembly-receipt.json` 在 `pending_original_goal_context_cipher.require_original_goal_context_key` 处以 `OriginalGoalContextUnavailable` fail closed。该收据证明了完整 Goal 装配当前受到授权密钥条件阻断，不证明产品链路通过或失败。
- 使用进程内一次性 AES-256 密钥后，`PROBE_MODE=goal_tools` 成功初始化生产 `GoalKnowledgeSearchTool`；收据 `.tmp/verification/supervisor-mainline/production-assembly-runtime/production-goal-tools-assembly-receipt.json` 标记 `goal_execution_assembly_proven=true`。该探针未启用需要真实模型提供器的完整 Analysis，`full_supervisor_analysis_delivery_assembly_proven=false`。
- B 类正式复杂 RAG 收益仍未证明：检索装配成功不等于 Goal execution、Evidence V8、Analysis V8、Delivery V7 和 finalization 在同一生产 Container 中完成；`formal_real_rag_benefit_proven=false` 继续有效。
- 总体进度保守调整为约 **89%**，目标保持 `active`，人工建议保持 **保留试验入口**。

## 2026-11-19 真实模型接入成功更新

- 受控隔离探针复用已有发布版本 `72d2582b168441fda9ad0193aa96741a` 的 GLM 绑定，真实 `knowledge_analysis` 请求成功。收据 `.tmp/verification/supervisor-mainline/real-model-parallel/receipt.json` 记录 `glm-5.1`、`glm-current`、模型调用 `1`、耗时 `2671 ms` 和合法 JSON 响应。
- 该结果证明真实模型 Provider、发布绑定、身份、会话、网络授权和 Completion 接缝。Token、金额、Embedding、完整生产 Container 主链、正式复杂 RAG 收益和人工切换仍未证明。
- 当前活动发布版本没有自动切换，整体完成度更新为约 **90%**，目标保持 `active`，人工建议仍为**保留试验入口**。

## 2026-11-19 真实 GLM 响应接入后半主链更新

- 使用成功 GLM 响应作为受控回放适配器输入，source-backed 回放命令返回 `1 passed`。原始响应无 claims，适配器复用已有受控 Evidence proposal，并在收据中保留原始响应哈希。
- 综合收据 `.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-replay-receipt.json` 证明 `SqliteVectorStore → Evidence V8 → Analysis V8 → Delivery V7 → finalization`，并绑定所有阶段 hash、live/replay 调用计数和失败边界。
- `response_replay=true`、`replayed_model_call_count=0`，生产 Container 单实例实时闭环仍未证明，正式活动模型发布版本没有自动切换。整体完成度保持约 **92%**，目标保持 `active`，人工建议仍为**保留试验入口**。

## 2026-11-19 Container Analysis 装配验证

- 在隔离进程中仅注入确定性 Completion，实际启动同一生产 `Container`；收据为 `.tmp/verification/supervisor-mainline/production-assembly-runtime/container-analysis-assembly-receipt.json`。
- 收据确认 `RetrievalService`、`KnowledgeQuestionAnswerStrategy`、`KnowledgeSemanticEntailmentVerifier` 和 `DocumentRagPrimaryRuntime` 成功初始化，`container_analysis_assembly_proven=true`，模型、embedding、网络、销售和物流调用均为 `0`。
- 该证据只关闭 Container 级 Analysis/Delivery 装配缺口；同一实例的完整 `run_chat_stream → Run → Evidence → Analysis → Delivery → finalization` 运行、正式复杂 RAG 收益、调用成本和人工切换仍未证明。
- 目标保持 `active`，当前完成度仍保守约 **89%**，人工建议保持 **保留试验入口**。

## 2026-11-19 同一 Container 认证路由验证

- 新增隔离探针 `.tmp/verification/supervisor-mainline/production-assembly-runtime/run_authenticated_container_route_probe.py`，复制既有 Release/索引数据库，只写入一条未来有效的临时 `auth_session`。
- 在同一生产 `Container` 内用当前 actor、授权修订 `57`、销售主部门和活动 `pdf` QUERY Grant 计算 source binding，并实际调用 `RoutePlanService.plan(...)`；收据 `.tmp/verification/supervisor-mainline/production-assembly-runtime/authenticated-route-run/authenticated-container-route-receipt.json` 记录 `planned/full`、`MultiGoalRouteHandoffV1` 和 Grant hash，模型、embedding、网络、销售和物流调用为 `0`。
- 该探针默认停在路由边界以保留可重复收据；将 `RUN_GOAL_EXECUTION=true` 继续执行 Goal handoff 时复现已记录的 Windows AnyIO/socketpair 环境阻断，未产生产品断言或业务错误。
- 这条收据把“隔离库缺少有效会话”从主阻断中移除，但仍不能证明同一 Container 的 Goal → Retrieval → Evidence → Analysis → Delivery → finalization、正式复杂 RAG 收益、真实成本或人工切换条件。
- 目标保持 `active`，完成度仍保守约 **89%**，人工建议保持 **保留试验入口**。

## 2026-11-19 Minimal real GLM response replay through run_chat_stream

- The current combined receipt is `.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-receipt.json`. The validation file reuses the existing `test_supervisor_supplement_ingress` `run_chat_stream` fixture and the source-backed SQLite index, and actually runs `SqliteVectorStore -> Evidence V8 -> Analysis V8 -> Delivery V7 -> finalization`.
- UDP/IOCP runner command: `UDP_TEST_MODE=real_model_replay .tmp/verification/sv-b/env/Scripts/python.exe .tmp/verification/supervisor-async-env-research-20261118/run_udp_pytest_short.py`. Result: `pytest exit=0`, `1 passed`.
- The receipt contains `live_model_call_receipt` and `response_replay=true`. The live GLM call count is `1`, replay external model call count is `0`. The raw GLM JSON has `answer_kind=insufficient`. The validation adapter preserves it and adds the minimum Evidence-bound claim required for Analysis, Delivery, and finalization.
- The receipt binds parent Evidence, supplement Evidence, cumulative Evidence, Analysis request, Delivery request, Delivery projection, and finalization hashes. It also records the Retrieval trace and `run_chat_stream` events `start/route/retrieval/answer_delta/citations/done`.
- This proves the complete source-backed fixture half-chain. `production_container_full_chain_proven=false` and `formal_real_rag_benefit_proven=false` remain. Current progress is approximately **93%**, the goal remains `active`, and the recommendation remains **retain the experiment entry**.


## 2026-11-19 默认 Analysis 输入预算验证

- `.tmp/verification/sv-budget-probe3/authenticated-container-route-receipt.json` 记录同一隔离生产 `Container` 的 Goal Retrieval 返回 60 条 Evidence。
- Container 默认 Analysis 输入上限为 `16000` tokens。窄问题 `DMSO路线是什么？` 在未设置预算 override 的条件下成功交付，返回 4 条受控 Evidence，并完成 Analysis V8、Delivery 和 finalization。
- 该成功收据使用已记录 GLM 响应的受控 replay，不能证明实时 GLM 在同一生产 Container 内成功调用；原 `60` 条 Evidence 超限收据仍保留，证明默认预算的 fail-closed 边界。
- 真实 GLM Provider 收据记录 1 次 `glm-5.1` 调用、约 6297 ms、107 字节响应，但无 Token 或金额字段。目标保持 `active`，完成度约 **96%**，建议保持**保留试验入口**。

## 2026-11-19 生产 Container 收据复核

- `.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-live-container-receipt.json` 声称 `single_container_full_chain_proven=true`，但其引用的 raw receipt 当前为 `probe_failed`、`retrieval_entered=false`。
- 该 raw receipt 当前 SHA256 为 `0f61783abe6e3ed620d94bdffa55f5ace3bc830c983ae281d2fa4c779be65223`，与汇总收据声明的 `a59ee40769ec2b70a39672d3799e7031c349e46ddf327eed1374e571cd66d35c` 不一致，因此不把汇总收据作为实时完整主链通过证据。
- 当前仍可证明：生产 Retrieval/Goal/Analysis 装配和受控路由边界、默认 `16000` 输入预算下窄问题成功交付、超限时 fail closed，以及真实 GLM 响应进入受控回放后半链。不能证明同一生产 Container 的实时 GLM 完整主链。
- `formal_real_rag_benefit_proven=false`、Token/金额/Embedding/正式来源成本未知。完成度回调为约 **93%**，宿主目标当前为 `paused`，人工建议仍为**保留试验入口**。
## 2026-11-20 生产 Container 完整主链 raw receipt 重建

- 新 raw receipt：`.tmp/verification/sv-mainline/r09/authenticated-container-route-receipt.json`。
- 新汇总收据：`.tmp/verification/sv-mainline/r09/full-supervisor-real-model-live-container-receipt.json`。
- raw receipt SHA-256：`add76abfb8a539d5ac7ca3f1657b808e92c4c59b91bb69f2fdf316ac77a8e859`；汇总收据已读取 raw 文件并完成哈希一致性校验。
- 同一隔离生产 `Container` 已完成 `Goal → Retrieval（60 条 Evidence）→ Evidence → Analysis V8 → Delivery → finalization`；父批次、补查批次、累计 Evidence、Analysis request、Delivery request 和 finalization hash 均已绑定。
- 探针只做验证侧修改：完整模式通过 `SupervisorGoalExecution.advance()` 选择 ready Goal，跳过同一 `request_id` 的前置重复执行，并使用短路径隔离目录规避 Windows 260 字符限制；没有修改生产入口、生产编排、生产配置或共享环境。
- 该收据使用已记录的 GLM JSON response replay，主链内实时模型调用为 `0`；真实 GLM Provider 的单次调用收据仍为独立材料。`formal_real_rag_benefit_proven=false`，Token/金额成本、完整 HTTP/SSE/History/Frontend 跨出口和人工切换确认仍未完成。
- 严格完成度更新为约 **96%**；宿主目标仍未完成，人工建议继续**保留试验入口**。

## 2026-11-20 默认预算成功与实时 GLM 阻断收口

- 机器可校验汇总收据：`.tmp/verification/sv-mainline/latest-technical-evidence-summary-receipt.json`。
- 默认预算成功 raw receipt：`.tmp/verification/sv-mainline/budget-success-natural-2/authenticated-container-route-receipt.json`，SHA-256 为 `da9fcaf57d19ab19a36b6d8c058a781226757ad30219ee6abdccfd39a55b7dbf`。该运行未设置 `analysis_input_budget_override`，实际读取 `16000` tokens，产生 4 条受控 Evidence，Goal 为 `ok`，并完成 `Goal → Retrieval → Evidence → Analysis V8 → Delivery → finalization`。
- 同一生产 Container 的实时 GLM 尝试 raw receipt：`.tmp/verification/sv-mainline/live-glm-container-4/authenticated-container-route-receipt.json`，SHA-256 为 `42f5c9fbba333e838fa0c5b2446620bdb643ae3993802cb0607e172b4e256871`。请求进入 governed HTTP 后以 `MODEL_PROVIDER_REJECTED` 被当前 DNS/DestinationPolicy 出口策略拒绝，未产生实时响应，未完成 finalization。
- 独立真实 GLM Provider 成功收据仍为 `.tmp/verification/supervisor-mainline/real-model-parallel/receipt.json`，SHA-256 为 `e4031658cab99a489d5c228576c4b1fd74e93b010ca60323dfe668c0e1f3f68a`；它证明 `glm-5.1` 的一次受控 Provider 调用，不证明同一生产 Container 实时完整主链。
- `formal_real_rag_benefit_proven=false`，Token/金额/Embedding/正式来源成本仍未知，人工切换评审未完成；建议继续**保留试验入口**。
## 2026-11-20 实时 GLM 收口复核

- 修正验证夹具后的回放收据为 `.tmp/verification/sv-mainline/replay-glm-container-8/authenticated-container-route-receipt.json`，SHA-256 为 `28a4ef2878040039fc21387b1f9447fe6637bac9770381c8d3f185fc76a7e1fe`；JSON 校验通过。
- 该收据证明同一隔离生产 `Container` 已闭合 `Retrieval → Evidence → Analysis V8 → Delivery V7 → finalization`，Retrieval 返回 4 条受控 Evidence；主链使用已保存 GLM 响应回放，`response_replay=true`，不构成实时 GLM 主链成功证据。
- 实时尝试 `.tmp/verification/sv-mainline/live-glm-container-5/authenticated-container-route-receipt.json` 在补查前因验证夹具缺项未绑定当前问句而 `KNOWLEDGE_COVERAGE_FEEDBACK_BINDING_CHANGED` fail closed；此前 `live-glm-container-4` 的 `MODEL_PROVIDER_REJECTED` 记录继续保留。
- 结论不变：`formal_real_rag_benefit_proven=false`，Token/金额/Embedding/正式来源成本、完整 HTTP/SSE/History/Frontend 混合收据和人工切换确认仍未闭合；建议仍为**保留试验入口**，目标不标记完成。
## 2026-11-20 追加授权后的实时 GLM 主链结果

- 用户追加授权后，实时请求确实进入同一隔离生产 `Container`，raw receipt 为 `.tmp/verification/sv-mainline/live-glm-container-9/authenticated-container-route-receipt.json`，SHA-256 为 `052904c8b9de249e96e3ca9a1646b11236ec77794be9162c3c630b8929a2cace`。
- 收据绑定 `glm-5.1`、`glm-current`、model access release `72d2582b168441fda9ad0193aa96741a`，记录 1 次实时 `knowledge_analysis`，响应长度 `1113`，耗时约 `9203 ms`，Retrieval 返回 4 条 Evidence，`response_replay=false`。
- GLM 响应未通过既有 `knowledge_analysis` JSON/语义合同，Analysis 返回 `KNOWLEDGE_SEMANTIC_RESPONSE_INVALID`；系统正确 fail closed，未生成可交付 Analysis、Delivery finalization，不能把该次运行标记为完整成功。
- 修正后的 response replay 收据仍证明同一 Container 的完整控制面链路可闭合，但实时 GLM 质量合同尚未闭合。`formal_real_rag_benefit_proven=false`，建议仍为**保留试验入口**。
