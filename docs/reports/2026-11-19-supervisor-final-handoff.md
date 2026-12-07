# Supervisor 主任务最终交接报告

- 日期：2026-11-30（限定交付复核；历史运行日期保留）
- 项目：`enterprise-rag-v2`
- 目标状态：`paused`（宿主当前状态；本轮用户已要求继续，尚无可用的恢复接口）
- 当前工程完成度：历史估计约 **96%**，非验收通过率；本次未重新计分
- 当前人工建议：**保留试验入口**
- 交接性质：主功能和受控验证材料交接；不构成正式发布或人工切换批准

## 1. 结论

2026-11-30 交付复核更正（优先于下文历史措辞）：按用户决定交付现有实现，不再扩展防御性测试。复杂 RAG 收益对照由用户手动验收，未证明的结果不改写为通过。本轮只读复核及修正文档，未运行模型、修改生产代码或切换入口。

- **已运行记录**：`live-glm-container-9/probe.log` 明确记录 `JSONDecodeError`；对应 raw receipt 的 SHA-256 仍为 `052904c8b9de249e96e3ca9a1646b11236ec77794be9162c3c630b8929a2cace`。这说明那次响应在 JSON 解码阶段失败，不能据此断言模型“合同不稳定”或认定生产解析器有缺陷。
- **静态确认**：隔离探针 `run_authenticated_container_route_probe.py` 的 `LiveScopedCompletion.complete` 只记录操作、耗时、响应字符数和哈希，不保存响应正文。该次 `1113` 是字符数；未找到可重放的原始响应，截断、代码围栏或适配原因均未知，不据此添加容错补丁。
- **回放边界更正**：`OfflineKnowledgeCompletion.complete` 把原响应替换成 `REAL_MODEL_RESPONSE_REPLAY` 占位 claim，并固定返回 supported 核验。`replay-glm-container-8` 仅证明替身下的装配与 finalization 接缝，不证明真实 GLM 内容正确或未经修改的响应能够成功交付。
- **预算和计数更正**：`live-glm-container-9` 与 `replay-glm-container-8` 均记录 `analysis_input_budget_override.applied=true`、`max_input_tokens=100000`，不得并入默认 `16000` 验证。实时 raw receipt 的 `external_calls.model=0` 与一条 `live_model_call_receipts` 不一致，故只确认记录了一条成功返回，不能用该汇总证明全部发送次数。
- **外发范围证据边界**：父检索记录为 4 条，补查 Analysis 的 `evidence_ids` 为 10 个；没有请求正文快照，不能从父检索条数证明实际外发始终仅为 4 条。保留原始记录，不追加外发。
- **下一步与停止原因**：不再使用旧授权调用模型。若后续恢复本问题，先在本地准备请求条数/内容绑定、单次传输上限及响应保存，再按新的明确授权验证；当前缺少原始响应，不能可靠定位并修复解析失败。建议仍为**保留试验入口**。

Supervisor 主 Agent、专业子 Agent、受控 Skill、唯一权威计划、依赖执行、Evidence、Analysis、Delivery、缺项补查、恢复、部分交付和展示复用已经形成实现与定向验证材料。

当前实现沿用唯一运行主链：

```text
Query Routing → Execution → Evidence → Analysis → Delivery
```

Deep Agents 只作为受控适配层使用。计划、权限、状态、证据和交付仍由现有控制面负责，没有新增第二套 DAG、第二个调度器、自由查询路径或绕过控制面的流程。

总目标暂不能标记完成。默认预算下窄问题成功交付、生产装配、路由边界和受控回放后半链已有证据；同一生产 Container 的实时 GLM 完整主链、正式复杂 RAG 收益、成本证据、完整跨出口收据和人工切换确认仍未闭合。

## 2. 设计对应关系

| 设计要求 | 当前实现 | 证据 |
| --- | --- | --- |
| 单一权威计划 | `SupervisorTaskPlanV1` 投影 Todo、Run、Progress、Evidence、Analysis、Delivery | `apps/api/app/domain/agent_run/supervisor_task_plan.py`；`apps/api/app/application/orchestration/bounded_chat_agent.py` |
| Deep Agents 受控接入 | 固定候选版本；仅注册工具和显式命名委派；文件工具、任意脚本、通用委派和 SDK Todo 写入拒绝 | `.tmp/verification/sv-b/`；`.tmp/verification/supervisor-mainline/current-supervisor-core/` |
| 销售→物流依赖 | 物流只消费真实销售回执；独立 Goal 失败时保留合法结果并投影部分交付 | `.tmp/verification/sv-short/online-lf-receipt.json` |
| RAG 有界补查 | typed gap、预算、重复保护、取消、迟到结果、Evidence admission 和 parent 不可变 | `apps/api/app/application/orchestration/bounded_chat_agent.py`；`apps/api/app/application/evidence/evidence_assembler.py` |
| 累计 Evidence | supplement Evidence 合并为 V8，Analysis 使用新 revision，Delivery 使用累计 Evidence | `apps/api/app/domain/evidence/goal_supplement_evidence.py`；`apps/api/app/domain/agent_run/goal_supplement_analysis.py` |
| 恢复与撤权 | material v2、finalization hash、当前 actor/session/source/grant 校验和 fail-closed 回退 | `apps/api/app/application/orchestration/knowledge_agent_exchange.py`；`apps/api/app/api/chat.py` |
| 展示形式复用 | Delivery-only 复用合法 AnswerView、Evidence 和 Citation；展示变化不重新查询 | `apps/api/app/application/orchestration/knowledge_agent_exchange.py`；`apps/api/app/api/chat.py` |

## 3. 关键实现与配置

关键生产实现位于：

- `apps/api/app/application/bootstrap/container.py`
- `apps/api/app/application/orchestration/bounded_chat_agent.py`
- `apps/api/app/application/orchestration/knowledge_agent_exchange.py`
- `apps/api/app/application/evidence/evidence_assembler.py`
- `apps/api/app/application/evidence/goal_evidence_status.py`
- `apps/api/app/application/analysis/goal_supplement_handoff.py`
- `apps/api/app/application/conversation/chat_service.py`
- `apps/api/app/application/plan_executor.py`
- `apps/api/app/application/goal_knowledge_search_tool.py`

Deep Agents 候选环境版本为：

```text
deepagents 0.7.38
langchain 1.5.0
langchain-core 1.8.0
langgraph 1.2.20
langgraph-checkpoint 4.3.1
langgraph-checkpoint-sqlite 3.1.3
```

试验能力默认关闭，当前不切换正式入口。关闭、紧急停用和安全回退说明见：

- `docs/reports/2026-11-18-supervisor-acceptance-matrix/report.md`
- `.env`
- `.env.example`
- `apps/api/config/application.local.yaml`
- `apps/api/config/application.example.yaml`

## 4. 已有验证证据

已形成并保留的主要证据包括：

- 销售→物流受控主链：`12 passed`
- 知识 Supervisor 主链：`18 passed`
- Supervisor 主线、状态投影和权限部分交付：`8 passed`
- 前端跨出口定向回归：`8 files / 147 passed`
- Deep Agents 配置和受控适配：`6 passed`
- 补查合同与 finalization 定向回归：`5 passed`
- 同一确定性本地 Run 的 HTTP/SSE/History/Frontend bridge：`1 passed`
- 生产 Retrieval、Goal tool、Analysis/Delivery runtime 装配收据
- 当前身份、会话、授权 revision 和 source binding 下的生产 Container 路由收据
- 同一活动 Release、文档、revision 下的 source-backed parent/supplement Evidence 配对收据

主要收据：

- `.tmp/verification/sv-short/online-lf-receipt.json`
- `.tmp/verification/supervisor-mainline/real-source-supplement-runtime/receipt.json`
- `.tmp/verification/supervisor-mainline/production-assembly-runtime/production-retrieval-assembly-receipt.json`
- `.tmp/verification/supervisor-mainline/production-assembly-runtime/production-goal-tools-assembly-receipt.json`
- `.tmp/verification/supervisor-mainline/production-assembly-runtime/container-analysis-assembly-receipt.json`
- `.tmp/verification/supervisor-mainline/production-assembly-runtime/authenticated-route-run/authenticated-container-route-receipt.json`

对应命令、原始日志、失败记录和覆盖边界索引见：

- `docs/reports/2026-11-18-supervisor-acceptance-matrix/evidence-index.json`
- `docs/reports/2026-11-18-supervisor-acceptance-matrix/report.md`
- `docs/plans/2026-11-17-supervisor-implementation-progress.md`

## 5. 证据边界和未完成项

以下事项仍未满足总目标完成条件：

1. 汇总收据 `.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-live-container-receipt.json` 与其当前 raw receipt 状态、SHA256 不一致，不能作为同一生产 Container 实时完整主链证明。
2. source-backed parent/supplement 已证明同一 Release、文档、revision、locator 和 content hash，但仍未证明正式运行时复杂 RAG 的净收益。
3. 真实 GLM Provider 已成功调用 1 次，耗时约 `6297 ms`、响应 `107` 字节；Token、金额、Embedding 和正式来源成本没有返回，不能外推正式成本。
4. 默认 `16000` 输入预算下 60 条 Evidence 会以 `KNOWLEDGE_SEMANTIC_INPUT_BUDGET_EXCEEDED` fail closed；此前 `100000` 仅是验证专用注入预算。
5. HTTP/SSE/History/Frontend 已有同一确定性本地替身收据和 parser 回归，但尚未形成同一补查场景的正式混合跨出口收据，人工切换确认也未完成。

这些缺口分别属于正在执行的验证、环境条件或正式验收条件，不能靠继续修改外围系统 Bug 自动关闭。

## 6. 成本、回退和停用

本任务此前验证均为离线或隔离运行；本轮新增一次受控真实模型验证，结果以隔离收据为准：

- 模型调用：`1`
- 模型耗时：约 `6297 ms`
- 模型响应：`107` 字节，合法 JSON
- 模型 Token：未返回
- 模型金额：未返回
- Embedding 调用：`0`
- 网络调用：`0`
- 销售调用：`0`
- 物流调用：`0`

当前只能报告请求数和 wall-clock；不能把单次耗时、无 Token 字段或隔离环境的零调用计数外推为正式服务成本。正式成本需要模型供应商用量/价格字段、Embedding 账单或来源系统计费数据。

- 默认关闭：保留既有主链和数据控制。
- 正常关闭：关闭 Supervisor feature flag，新任务回到原入口；在途任务按既有 Run/恢复边界处理。
- 紧急停用：使用停止开关阻断后续 Supervisor 动作和恢复。
- 安全回退：保留兼容入口、Run、checkpoint、历史、冻结材料和原始失败记录；回退仍重新校验当前身份、会话、来源和权限。

## 7. 人工建议

当前建议明确为：**保留试验入口**。

暂不建议进入正式人工切换评审。进入评审前，至少需要补齐：

- 一份可校验 raw receipt 支持的同一生产实例完整 Goal→Delivery→finalization 运行收据；
- 一份同一 Goal、同一来源范围的正式复杂 RAG before/after 收益对照；
- 真实模型、Embedding 和来源调用的 Token、失败、耗时与成本记录；
- HTTP/SSE/Server Memory/History/Frontend 的正式端到端收据；
- 负责人基于上述证据的人工切换确认。

本轮并行任务已收口。子 Agent A 产出 source-backed before/after 对照，子 Agent B 产出真实 Provider 尝试收据。两项均留下明确未完成边界，目标保持 `active`，建议仍为**保留试验入口**。

## 最新真实模型验证

- 隔离的 `knowledge_analysis` 探针已进入已发布模型运行时，使用当前授权会话解析到 `deepseek-flash`，模型访问发布版本为 `e3578b4a24df420c88859b92e95814ca`。
- 收据为 `.tmp/verification/supervisor-mainline/real-model-parallel/receipt.json`。
- 受控 HTTP 请求已启动一次，并在 DNS 阶段以 `MODEL_PROVIDER_REJECTED` 失败。没有返回响应或 Token 用量。宿主拒绝了网络提升重试，因为外部目的地和载荷需要更具体的敏感数据授权。
- 该结果补充了真实 Provider 尝试证据，`formal_real_rag_benefit_proven` 仍为 `false`，真实模型成本证据未闭合，目标保持 `active`，建议为**保留试验入口**。

## 最新真实模型成功收据

- 受控网络条件恢复后，隔离探针复用已有发布版本 `72d2582b168441fda9ad0193aa96741a` 的 GLM 绑定，真实 `knowledge_analysis` 请求成功。
- `.tmp/verification/supervisor-mainline/real-model-parallel/receipt.json` 记录 `provider=glm`、`model=glm-5.1`、`destination_id=glm-current`、模型调用 `1`、耗时 `2671 ms`、响应长度 `107` 和合法 JSON 响应字段。
- `.tmp/verification/supervisor-mainline/real-model-parallel/dns-diagnostic.json` 记录当前解析地址 `47.102.128.206` 与 `8.133.182.104`。此前的 `198.18.0.48` 属于早先运行环境状态，已被最新诊断覆盖。
- 真实模型 Provider 接入接缝已通过。当前正式活动发布版本仍是 DeepSeek 版本，未自动切换正式模型。Token、金额、完整 Supervisor 主链和正式复杂 RAG 收益仍未闭合，完成度更新为约 **90%**，建议仍为**保留试验入口**。

## 真实模型阻断根因更新

- 当前活动模型发布版本 `e3578b4a24df420c88859b92e95814ca` 将 `knowledge_analysis` 绑定到 `deepseek-flash`。隔离副本切换到已有发布版本 `72d2582b168441fda9ad0193aa96741a` 后，绑定解析为 `glm-5.1` 和 `glm-current`，用途装配路径通过。
- GLM 合成提示词请求已进入 governed HTTP，随后被 `egress_destination_denied` 拒绝。DNS 诊断显示 `open.bigmodel.cn` 解析为 `198.18.0.48`，属于非全局可路由的合成地址，符合当前 `DestinationPolicy` 的 fail-closed 行为。
- 收据为 `.tmp/verification/supervisor-mainline/real-model-parallel/receipt.json` 和 `.tmp/verification/supervisor-mainline/real-model-parallel/dns-diagnostic.json`。解除该阻断需要受控网络出口返回全局目标地址，并通过模型访问流程选择或发布 GLM 用途绑定。
- 没有放宽出口校验，也没有切换正式活动发布版本。目标保持 `active`，完成度约 **90%**，建议仍为**保留试验入口**。

## 真实 GLM 响应接入后半主链

- 已成功把 GLM 响应接入 source-backed 后半主链回放。命令返回 `1 passed`。
- 综合收据为 `.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-replay-receipt.json`。
- 收据证明 `SqliteVectorStore → Evidence V8 → Analysis V8 → Delivery V7 → finalization`，并绑定 parent/supplement/cumulative Evidence、Analysis、Delivery 和 finalization hash。
- `response_replay=true`，表示真实 GLM 请求和后半主链回放是两个受控步骤。`single_container_full_chain_proven=false` 仍保留，当前正式活动发布版本也未切换。
- 当前完成度更新为约 **92%**，目标保持 `active`，建议仍为**保留试验入口**。

## 2026-11-19 Canonical full receipt update

The canonical current receipt is `.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-receipt.json`. It was produced by the UDP/IOCP runner with `1 passed` and executes the existing source-backed `run_chat_stream` fixture through Retrieval, Evidence, Analysis, Delivery, and finalization.

It records `live_model_call_receipt`, `response_replay=true`, one live GLM call, zero replay external model calls, the controlled Analysis operations, Retrieval trace, all stage hashes, and the explicit production-container boundary. The earlier `full-supervisor-real-model-replay-receipt.json` remains historical evidence. Production-container full-chain proof, formal complex-RAG benefit, and human cutover confirmation remain incomplete.


## 2026-11-19 默认 Analysis 输入预算与成本边界

- 默认预算已在同一隔离生产 `Container` 中单独验证：`.tmp/verification/sv-budget-probe3/authenticated-container-route-receipt.json` 记录真实 Goal Retrieval 产生 60 条 Evidence，默认输入上限 `16000` tokens，Analysis 按 `KNOWLEDGE_SEMANTIC_INPUT_BUDGET_EXCEEDED` fail closed，model、embedding、network、sales、logistics 均为 `0`。
- 默认预算成功收据 `.tmp/verification/sv-mainline/budget-success-natural-2/authenticated-container-route-receipt.json` 进一步证明窄问题 `DMSO路线是什么？` 在未设置 override、实际 `16000` tokens 上限下返回 4 条受控 Evidence，并完成 Analysis V8、Delivery 和 finalization；主链使用受控 response replay。
- 这项验证证明默认预算保护生效，并证明上一份 `100000` 注入预算收据不能代表生产默认配置成功。当前没有擅自把默认上限提高到 `24000` 或 `100000`。
- GLM 成功收据 `.tmp/verification/supervisor-mainline/real-model-parallel/receipt.json` 记录 `provider=glm`、`model=glm-5.1`、`model_access_release_id=72d2582b168441fda9ad0193aa96741a`、1 次调用、6297 ms、107 字节 JSON 响应。Provider 接入和响应合同已验证；Token 用量、金额、Embedding 和正式来源成本没有返回，正式成本结论保持未知。
- 最终建议保持：**保留试验入口**。默认预算保护、默认预算下窄问题成功交付、真实 GLM Provider 和受控后半主链均有证据，但实时 GLM 完整主链、正式复杂 RAG 净收益、完整真实跨出口收据和人工切换确认仍未闭合。

## 2026-11-19 生产 Container 收据复核

- 汇总收据 `.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-live-container-receipt.json` 声称 `single_container_full_chain_proven=true`，但其引用的 raw receipt 当前为 `probe_failed`、`retrieval_entered=false`。
- raw receipt 当前 SHA256 为 `0f61783abe6e3ed620d94bdffa55f5ace3bc830c983ae281d2fa4c779be65223`，与汇总收据声明的 `a59ee40769ec2b70a39672d3799e7031c349e46ddf327eed1374e571cd66d35c` 不一致。该汇总收据保留供审计，但不作为实时完整主链通过证据。
- 因此当前人工建议仍为**保留试验入口**，宿主目标当前为 `paused`，完成度约 **93%**；不能标记目标完成。
## 2026-11-20 生产 Container 完整主链收据更正

此前的 `full-supervisor-real-model-live-container-receipt.json` 因引用失效 raw receipt，已保留为历史审计材料，不再作为当前通过证据。

当前可校验收据为：

- raw receipt：`.tmp/verification/sv-mainline/r09/authenticated-container-route-receipt.json`
- 汇总 receipt：`.tmp/verification/sv-mainline/r09/full-supervisor-real-model-live-container-receipt.json`
- raw receipt SHA-256：`add76abfb8a539d5ac7ca3f1657b808e92c4c59b91bb69f2fdf316ac77a8e859`

该运行在同一隔离生产 `Container` 中完成 `Goal → Retrieval → Evidence → Analysis V8 → Delivery → finalization`。当前 actor/session、授权修订 `57`、release、source binding、父批次、补查批次、累计 Evidence、Analysis request、Delivery request 和 finalization hash 均在收据中绑定，Retrieval 产生 60 条受控 Evidence，最终事件包含 `done`。

收据中的模型边界保持明确：主链使用已记录的 GLM JSON response replay，主链内没有再次实时调用 GLM；真实 GLM Provider 的单次调用仍由独立 `receipt.json` 证明。因此该收据证明生产 Container 主链和控制面闭环，不能证明正式模型实时质量、正式复杂 RAG 净收益或成本。

当前建议：**保留试验入口**。未完成项仍包括正式复杂 RAG 收益/成本对照、同一补查场景的 HTTP/SSE/Server Memory/History/Frontend 混合跨出口收据，以及负责人正式人工切换确认。严格完成度约 **96%**，目标不标记完成。

## 2026-11-20 默认预算成功与实时 GLM 阻断收口

- 汇总 receipt：`.tmp/verification/sv-mainline/latest-technical-evidence-summary-receipt.json`。
- 默认预算成功 raw receipt SHA-256：`da9fcaf57d19ab19a36b6d8c058a781226757ad30219ee6abdccfd39a55b7dbf`。
- 同一生产 Container 的实时 GLM 尝试 raw receipt SHA-256：`42f5c9fbba333e838fa0c5b2446620bdb643ae3993802cb0607e172b4e256871`；请求以 `MODEL_PROVIDER_REJECTED` 被当前出口策略拒绝，未产生实时响应，未完成 finalization。
- 独立真实 GLM Provider receipt SHA-256：`e4031658cab99a489d5c228576c4b1fd74e93b010ca60323dfe668c0e1f3f68a`；该材料证明一次 `glm-5.1` Provider 调用，不替代同一生产 Container 实时主链。
- 当前 `formal_real_rag_benefit_proven=false`，Token/金额/Embedding/正式来源成本仍未知，人工切换评审未完成；建议继续**保留试验入口**。
## 2026-11-20 实时 GLM 外发授权后的最终复核

- 用户授权的实时尝试已留下原始收据，但同一 Container 在补查前因验证夹具缺项绑定错误 `KNOWLEDGE_COVERAGE_FEEDBACK_BINDING_CHANGED` fail closed；没有形成实时 GLM 完整主链成功收据。此前网络出口拒绝的 `MODEL_PROVIDER_REJECTED` 收据仍作为失败边界保留。
- 修正夹具后的回放收据 `.tmp/verification/sv-mainline/replay-glm-container-8/authenticated-container-route-receipt.json` 已通过 JSON 校验，SHA-256 为 `28a4ef2878040039fc21387b1f9447fe6637bac9770381c8d3f185fc76a7e1fe`，证明同一隔离生产 `Container` 的 `Retrieval → Evidence → Analysis V8 → Delivery V7 → finalization` 闭合；它明确使用 `response_replay=true`，不等于实时 GLM 成功。
- 因自动审批判定再次外发可能超过用户限定的一次实时请求，本轮没有绕过审批追加网络调用。当前严格完成度仍约 **96%**，`formal_real_rag_benefit_proven=false`，建议**保留试验入口**；目标不标记完成。
## 2026-11-20 追加授权后的实时 GLM 收据

- 追加授权后的实时 raw receipt 为 `.tmp/verification/sv-mainline/live-glm-container-9/authenticated-container-route-receipt.json`，SHA-256 为 `052904c8b9de249e96e3ca9a1646b11236ec77794be9162c3c630b8929a2cace`。
- 该次请求确实进入同一隔离生产 `Container`，绑定 `glm-5.1`、`glm-current`、release `72d2582b168441fda9ad0193aa96741a`，完成 1 次实时 `knowledge_analysis`；Retrieval 有 4 条受控 Evidence，`response_replay=false`。
- GLM 返回未通过现有 `knowledge_analysis` 合同，原因码为 `KNOWLEDGE_SEMANTIC_RESPONSE_INVALID`；系统没有伪造结果，Analysis/Delivery 失败并且未生成 finalization。当前不能建议人工切换，仍建议**保留试验入口**。
