# Supervisor 剩余验收授权申请

## 目的

当前 Supervisor 主链、补查合同、恢复边界、部分交付投影和 Deep Agents 受控适配已经具备实现与离线验证证据。正式宣布总目标完成前，还缺三类与当前代码不同层级的证据：

1. `run_chat_stream → Run → SSE → Server Memory/History → Frontend` 的混合运行收据。
2. 同一 Goal、同一来源约束下，补查前后结果的复杂 RAG 收益对照。
3. 真实模型、embedding 或业务来源调用的次数、耗时、Token 和成本。

本文件只申请执行这些验证所需的授权，不授权正式切换、发布、真实副作用或修改共享环境。

## A. 离线混合出口验证

**离线跨出口部分已完成；真实 HTTP/在线运行部分仍待单独收据。**

- 使用现有 FastAPI `TestClient`、现有 `run_chat_stream`、当前 Run/Server Memory 存储和前端 SSE parser。
- 继续使用已批准的合成销售、物流和知识 adapter；不访问网络、真实模型、真实 embedding、真实销售系统或真实物流系统。
- 覆盖成功、单 Goal 拒权后的部分交付、依赖失败、取消、迟到结果、历史恢复和不同 SSE 分块方式。
- 输出同一请求的 `request_id`、`plan_hash`、`run_id`、`attempt`、Evidence/Analysis/Delivery hash、SSE 事件摘要、History/Server Memory 投影和前端解析结果。
- 运行产物仅写入 `.tmp/verification/supervisor-mainline/<run>/`；不重启共享服务。

**需要的授权：** 当前已有的离线验证授权即可，无新增费用。

当前结果：补查后端事件已写入
`.tmp/verification/supervisor-mainline/supplement-cross-exit/supervisor-supplement-replay.json`，
后端补查消费 `1 passed`，前端同一收据解析 `12 passed`。这证明同一补查事件及其
Evidence/Analysis/Delivery/finalization 绑定可以穿过现有前端 SSE parser；它不等于
真实 HTTP 连接、在线 Run 存储提交或浏览器渲染。

若要关闭 A 的剩余项，需要使用现有 bounded online/API 入口产生一条真实 HTTP/SSE
运行收据，覆盖 Run 存储、Server Memory/History 和前端消费。不得新建测试专用旁路。

## B. 同一 Goal 的复杂 RAG 收益验证

**必须使用冻结且未向被测 Agent 暴露答案的材料。**

- 固定一个知识 Goal、actor/session、Grant、source binding、release 和 source version。
- 记录 parent Evidence、typed gap、parent Analysis/Delivery 状态和调用计数。
- 只允许一次 bounded supplement，查询必须由具体缺项驱动，并保留预算、重复和停止规则。
- 记录 supplement batch、独立来源/文档 revision、累计 Evidence V8、Analysis V8、Delivery V7、finalization hash 和停止原因。
- 使用同一 Goal 的配对结果判断收益：补齐有原文支持的关键事实，或减少重复取证；只出现排名变化、状态变化或调用增加时，不判定为收益。
- 保留完整原始材料和失败记录，不修改冻结答案，不把评分答案传给被测 Agent。

**需要的授权：** 批准使用指定的冻结资料范围和一个隔离的离线补查夹具；不需要真实模型或网络即可先完成合同级收益配对。

## C. 真实模型/embedding/来源成本验证

只有在需要正式切换评审时申请，当前不自动执行。

需要负责人明确填写并批准：

| 项目 | 待批准内容 |
| --- | --- |
| 模型 | provider、模型名、固定版本、用途和凭据范围 |
| Embedding | provider、模型名、索引/查询范围和是否允许新请求 |
| 来源 | 允许的知识库、release、document scope 和数据 profile |
| 网络 | 允许的 endpoint、网络 grant、时间窗口 |
| 预算 | 最大请求数、Token、耗时、金额和失败上限 |
| 业务系统 | 是否允许只读销售/物流连接；默认不允许 |
| 运行隔离 | 独立环境、日志目录、结果保留期和脱敏要求 |

验证必须记录：

- Routing、Execution、Evidence、Analysis、Delivery、supplement 各阶段调用次数；
- wall-clock、模型耗时、检索耗时、Token、embedding 请求数和 provider 返回的费用；
- 同一 Goal 的 baseline/supplement 配对、引用完整性、停止原因和回退结果；
- 默认关闭、正常关闭、紧急停用和安全回退结果。

未获得上述明确授权前，不执行真实模型、embedding、网络或销售/物流调用，也不把缺失成本写成零。

## 停止条件

任一情况下立即停止该验证批次并保留原始日志：

- actor、session、Grant、source version、release、data profile 或文档权限变化；
- supplement 超出一次、预算、deadline 或允许的来源范围；
- parent Evidence 被改写，或迟到/重复结果试图重新交付；
- 未持久化未知窗口被冒称为成功；
- SSE、Run、History、Server Memory 或前端终态不一致；
- 发现需要修改共享环境、安装依赖、连接未授权业务系统或执行真实副作用。

当前授权状态：A、B 可在现有离线范围内继续；C 未授权。目标保持 `active`，人工建议保持“保留试验入口”。

## 2026-11-19 最终交付状态复核

- A 类已有隔离在线 Runner、HTTP/SSE TestClient、真实异步 Run 事件回放和 Server Memory/History 计划绑定收据；仍缺浏览器真实连接和正式部署实例收据。
- B 类仍未完全关闭：已有同一活动 Release、同一文档和同一 revision 的离线 source-backed parent/supplement 配对，收据为 `.tmp/verification/supervisor-mainline/real-source-supplement-paired/receipt.json`；但它尚未穿过运行时 Evidence V8 → Analysis V8 → Delivery V7，不能单独写成正式复杂 RAG 收益。
- C 类继续未授权：不得调用真实模型、embedding、网络或销售/物流来源；正式调用次数、Token、耗时和金额保持未知，不填零。
- 当前配置安全默认保持：`FF_V2_BOUNDED_SUPERVISOR_V1=false`、`FF_V2_BOUNDED_SUPERVISOR_STOP_V1=false`、`FF_V2_PRESENTATION_DELIVERY_REUSE_V1=false`。隔离候选依赖版本不等于共享部署版本，未升级 `apps/api/pyproject.toml`。
- 当前建议保持 **保留试验入口**；本文件记录授权边界，不构成正式切换批准。

## 2026-11-19 B 类离线运行收据更新

- B 类已取得离线 source-backed contract 收据：`.tmp/verification/supervisor-mainline/real-source-supplement-runtime/receipt.json`。
- 固定候选 IOCP/UDP Runner 执行 `test_supervisor_supplement_ingress.py -k registered_supplement`，结果为 `2 passed`；同一活动 Release、文档、revision 和 source binding 穿过 parent/supplement、Evidence V8、Analysis V8、Delivery V7 和 finalization。
- B 类仍未达到正式复杂 RAG 收益完成条件：收据的 `formal_real_rag_benefit_proven=false`，尚无真实模型/embedding、冻结答案隔离下的收益对照或真实成本证据。
- A 类浏览器/正式部署端到端收据和 C 类真实模型/embedding/来源成本授权仍未完成；目标保持 `active`，建议保持 **保留试验入口**。

## 2026-11-19 A 类跨出口收口

- HTTP bridge 夹具补齐既有 `server_session_memory=true` 开关后，`pytest -q apps/api/app/tests/test_supervisor_http_sse_bridge.py --basetemp .tmp/verification/supervisor-mainline/http-sse-history-final` 结果为 `1 passed`。
- 同一 Run 收据 `.tmp/verification/supervisor-mainline/http-sse-history-final/test_supervisor_http_sse_bridg0/supervisor-http-sse-receipt.json` 已同时记录 FastAPI `/api/chat`、Run、SSE、Server Memory/History；`run_id=9be811fce9154b648a4730e7d7295e088bbf1aba2478e682bf8f62118fd26153`，Run `completed`，History 两条消息，assistant `complete`，session revision `2`。
- 同一事件回放给前端 `sseParser.supervisor.test.ts`，结果 `1 file / 12 passed`；原始日志 `.tmp/verification/supervisor-mainline/http-sse-history-final/frontend-sse-parser.log`。
- A 类现状态：同一确定性本地替身 Run 的 HTTP/SSE/History/Frontend 已闭合；浏览器真实连接和正式部署实例仍未验证，因此不把 A 类写成生产端到端完成。
- 总体进度保守调整为约 **88%**；B 类正式复杂 RAG 收益、C 类真实模型/embedding/来源成本和人工切换确认仍未完成，建议保持**保留试验入口**。
## 2026-11-19 B 类状态更新

B 类 source-backed runtime 收据已补齐，见 `.tmp/verification/supervisor-mainline/real-source-supplement-runtime/receipt.json` 和 `docs/reports/2026-11-19-supervisor-source-backed-rag-runtime.md`。同一 Goal、活动 Release、文档 revision 和 source binding 下，实际 `SqliteVectorStore` 命中 parent `b0` 与 supplement `b10`，并贯通 Evidence V8 → Analysis V8 → Delivery V7 → finalization。

这只关闭 B 类“离线 source-backed runtime 收据”缺口；A 类正式浏览器/部署端到端证据、C 类真实模型/embedding/来源成本授权和人工切换确认仍未完成。目标保持 `active`，建议仍为“保留试验入口”。

## 2026-11-19 生产 Goal 装配授权缺口

- 已在隔离数据库副本中验证生产检索装配：`.tmp/verification/supervisor-mainline/production-assembly-runtime/production-retrieval-assembly-receipt.json`。
- 继续验证完整 Goal 装配时，生产 `Container` 在加载 `pending_route_state` 的原始目标上下文加密边界处返回 `OriginalGoalContextUnavailable: routing context key unavailable`；未读取、复制或输出根 `.env` 中的密钥。
- 如需闭合该证据，需要一次受控只读验证授权，范围限定为：隔离数据库副本、指定 actor/session、当前 Scope Grant、当前 source binding、原始目标上下文加密密钥的受控注入、生产 Container 和本地索引；禁止真实模型、embedding、网络、销售或物流调用。该授权缺失期间，完整 Goal 生产装配保持 `not_proven`，不以离线夹具替代。

## 2026-11-19 Goal 工具装配已验证

- 使用隔离数据库副本和进程内一次性 AES-256 密钥运行 `PROBE_MODE=goal_tools`，收据 `.tmp/verification/supervisor-mainline/production-assembly-runtime/production-goal-tools-assembly-receipt.json` 确认生产 `GoalKnowledgeSearchTool`、`KnowledgeSearchTool`、`PlanExecutor`、授权快照源和 Artifact Resolver 均已装配。
- 该探针关闭需要真实模型提供器的完整 Knowledge Semantic Analysis；`full_supervisor_analysis_delivery_assembly_proven=false`，不构成完整 Supervisor 运行或正式复杂 RAG 收益证据。
- 当前总体完成度约 **89%**，目标保持 `active`，建议保持 **保留试验入口**。后续只需在获准的模型/Analysis 运行条件下验证完整 `run_chat_stream → Evidence → Analysis → Delivery → finalization` 收据。

## 2026-11-19 C 类受控模型验证更新

- 用户已授权一次最小、隔离的真实模型验证。探针使用隔离数据库、当前身份和会话、已发布模型访问快照以及 `knowledge_analysis` 用途，实际解析到 `deepseek-flash`。
- `.tmp/verification/supervisor-mainline/real-model-parallel/receipt.json` 记录模型请求已启动 `1` 次，并在 governed HTTP 的 DNS 阶段以 `MODEL_PROVIDER_REJECTED` 失败。没有响应、Token 用量或可计费耗时，Embedding、销售和物流调用为 `0`。
- 宿主拒绝网络提升重试，理由是外部模型目的地和载荷需要更具体的敏感数据授权。该结果保留为 C 类验证边界，不能写成真实模型接入成功或正式成本证据。
- C 类当前状态从“未执行”推进为“已受控尝试但 Provider/DNS 未闭合”。目标保持 `active`，建议保持**保留试验入口**。

## 2026-11-19 C 类出口策略根因更新

- 当前活动发布版本 `e3578b4a24df420c88859b92e95814ca` 的 `knowledge_analysis` 绑定为 DeepSeek。隔离副本切换到已有发布版本 `72d2582b168441fda9ad0193aa96741a` 后，绑定为 GLM `glm-5.1` 与 `glm-current`，证明用途绑定和凭据读取链可用。
- GLM 合成请求已进入受控 HTTP，但 `DestinationPolicy` 拒绝解析地址 `198.18.0.48`，错误为 `egress_destination_denied`。该地址是当前运行环境提供的非全局合成地址，不能通过放宽生产出口规则解决。
- 新增证据 `.tmp/verification/supervisor-mainline/real-model-parallel/dns-diagnostic.json`。解除 C 类阻断需要可返回全局目标地址的受控网络出口，并按模型访问流程发布或选择 GLM 的 `knowledge_analysis` 绑定。正式活动模型版本和生产出口没有被修改。

## 2026-11-19 C 类真实模型验证成功更新

- 受控网络条件恢复后，隔离副本使用已有发布版本 `72d2582b168441fda9ad0193aa96741a` 的 GLM `knowledge_analysis` 绑定完成真实请求。
- 收据记录 provider `glm`、model `glm-5.1`、目的地 `glm-current`、模型调用 `1`、耗时 `2671 ms`、响应长度 `107` 和合法 JSON 响应。
- C 类从“Provider/DNS 未闭合”推进为“真实模型 Provider 接入已验证，成本与完整主链未闭合”。Token、金额、Embedding、来源调用和当前活动发布版本切换仍待完成。完成度约 **90%**，目标保持 `active`，建议保持**保留试验入口**。

## 2026-11-19 C 类后半主链回放更新

- 成功 GLM 响应已进入 source-backed 后半主链回放，命令返回 `1 passed`。
- `.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-replay-receipt.json` 记录 Retrieval、Evidence V8、Analysis V8、Delivery V7 和 finalization hash。
- `response_replay=true`，当前活动模型发布版本没有自动切换，同一生产 Container 的实时闭环、Token、金额、Embedding 和来源成本仍未完成。完成度约 **92%**，目标保持 `active`，建议保持**保留试验入口**。


## 2026-11-19 ???? Container ??????

???????????????? `Container` ????????`.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-live-container-receipt.json`?????? Retrieval?parent Evidence?bounded supplement??? Evidence V8?Analysis V8?Delivery ? finalization?????? GLM ????????????

?????? B ????? RAG ?????????? C ? Token/??/Embedding/???????A ??????????????????????????????**??????**?
