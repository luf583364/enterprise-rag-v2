# 2026-10-12 可用性排查

## 已确认坏例（不进入训练或冻结评估集）

- 请求 `206eafe4-0eb7-4cfe-a110-b927de78bd8f`：普通问候“你好，你在吗？”在理解完成后返回 `MULTI_GOAL_NO_EXECUTABLE_GOALS`，未调用执行或检索。
- 系统性断点：V2 单一 `conversation.social_reply` 进入多目标执行编译；零工具目标被标记为 `analysis_only`，最终被无证据分支拒绝。现有 V1 普通对话有 `direct_answer_no_tools` 路径。
- 独立网络断点：系统 DNS 将 `open.bigmodel.cn` 解析到 `198.18.0.110`，受治理 HTTP 出网校验拒绝非公网目的地址。API 健康检查成功不能证明模型调用成功。

## 修复边界

保留 VPN 节点、账号设置、出网地址校验、来源用途许可和证据校验。普通对话仅允许完整、无依赖、无未映射需求的单目标语义投影，复用既有授权与直接回答路径；不能借此降级知识或业务目标。

## 验证

1. 关闭 TUN 前，新会话请求 `ecd0a3dd-fe33-44c6-8936-ccaab8ebc190` 于 312 ms 返回 `egress_destination_denied`。
2. 保留原 VPN 节点时，对 GLM 真实公网 IP 的 TLS/HEAD 探针成功；代理连接记录显示 `DIRECT` / `GeoIP cn`。问题是虚拟 DNS，不是 GLM 必须经海外代理。
3. 所有者自行关闭 TUN 后，系统 DNS 恢复 `47.102.128.206` / `8.133.182.104`。普通对话请求 `ce4a2d4f-f8eb-4833-a97d-b6ba048864ad` 成功，经 `DIRECT_ANSWER_NO_TOOLS` 到达 Delivery，用时 15156 ms。
4. 知识问答请求 `74694cb3-dd9b-41cf-8348-3663183cd11e` 已完成理解、四库检索、30 候选重排选取 10 条；在 Evidence 返回 `GOAL_EVIDENCE_INSUFFICIENT`，持久化回答明确为“资料业务日期尚未审核”。审核表仍为 0 行。
5. 当前配置构造的受治理 QueryCatalog 为 0 项，`application.local.yaml` 明确为 `catalog: []`；不能将数据库未开放的能力当网络故障，也不能擅自启用未审核 SQL。
6. 合成图片 `availability-synthetic-20261012.png` 原件上传、OCR 和完整分析均成功；请求 `0f4b6e61-9c6e-46a9-8e78-383935ff3f8e` 用时 33250 ms，正确输出 A=10、B=20、合计=30，含来源。不使用客户附件扩充云端用途许可。

## 已批准并实施的业务日期分级规则

现行多目标链对缺少审核业务日期的知识证据一律阻止事实交付，包括无时间要求的公司介绍。这是已落地的严格阈值，不应以修网络为由偷偷关闭。

所有者于本次会话明确批准“采用分级规则，恢复普通知识问答”，区分两种请求：

- **未要求日期、最新状态或有效性的普通知识问答**：允许基于有权访问、已发布且版本固定的文档回答；每项事实仍核对原文并绑定引用，明确标注“根据所引文档，业务生效日期未审核”，不宣称是当前有效政策或最新事实。
- **指定日期、最新状态、政策有效性及业务统计**：继续要求可信业务日期和既有时效审核；缺少日期时保留明确拒绝，不以上传时间或文件名代替。

开关 `FF_V2_KNOWLEDGE_UNDATED_CONTENT_V1=true` 已配置并重启 API；安全模板为 false。依赖现有多目标知识执行链；关闭并重启回退。日期继续 unknown，不改审核表，不伪造日期。

## 普通主题门槛：已获批准并修复

- `106b2777-cc2e-4ed0-b8b1-21548d145b14` 以及诊断增强后的 `4dfec17a-5bed-4ad6-8832-38252e705876` 均通过日期分级准入，但覆盖结果为 missing / `REQUIREMENT_HAS_NO_MATCHING_ADMITTED_EVIDENCE`。代码要求普通主题也有人工文档主题审核；当前主题审核记录为空，故单独修改日期规则还不足以恢复问答。
- 诊断脚本首次创建会话遇到过期 availability revision（409），未检查返回值而误在合成附件会话发问，触发 `egress_source_denied`（`9fa9e8cd-1722-4d48-a877-9467dbc56f61`）。已修正测试脚本；不以此判断新会话的网络状态，也未扩展附件许可。
- 所有者随后明确批准“采用普通主题证据核验规则”。已实现 [普通主题内容匹配](../decisions/2026-10-12-ordinary-knowledge-topic-review-proposal.md)，保留来源权限、业务实体和引用约束，未生成任何人工审核记录。
- 最终公司介绍请求 `46cecc29-6694-4af8-907d-6bb97ea867e2` 成功：51795 ms，`GOAL_DELIVERY_READY`，持久化及客户端均 complete，5 条引用，显式提示业务日期未审核。说明批准的两项规则已打通普通文档问答。
- 同一会话追问“东华能源主要从事什么业务？”请求 `000d070b-4a96-401b-8f6d-ea3049e86319` 成功：62875 ms，`GOAL_DELIVERY_READY`、complete、3 条引用，保留日期限制。通过真实连续会话验证；响应时延仍约 52–63 秒，未宣称达到性能或长期稳定性验收标准。
- 09:43:18 Windows Application Error / WER 记录 Codex（ChatGPT.exe）崩溃；随后工具启动的 API 和未完成测试进程不再存在，追问未提交。恢复 API 后继续验证，不能把这次开发工具中断当成模型或 Evidence 拒答。

## 离线验证

最终聚合回归：197 passed（119.34 秒）；覆盖普通对话路由、日期/主题开关、证据准入与交付、原文证明篡改、业务实体/多主体排除、续接证明、完整修订文本严格门槛、多目标运行、语义分析、配置镜像及 evaluation。此前附件恢复回归亦通过。Ruff 检查通过。

补充原文字符范围边界检查后，主题匹配测试再次 2 passed（6.51 秒）。

本地两项开关 `FF_V2_KNOWLEDGE_UNDATED_CONTENT_V1=true`、`FF_V2_KNOWLEDGE_CONTENT_TOPIC_MATCH_V1=true` 已加载，依赖既有多目标知识执行与逐项事实核验。任一开关置 false 并重启 API 即回退对应规则，保留访问权限、发布版本和引用校验。

真实运行已成功：普通聊天、合成图片分析、公司介绍。数据库 QueryCatalog 仍为 0 项，未启用未审核 SQL；不能宣称所有业务查询或全系统长期稳定性已验收。VPN 节点选择与排查前完全一致，TUN 为用户关闭状态。

## 连续会话提前终止：历史正文与来源同步选择修复

本节为当日下午追加调查，使用 reverse-engineer-anything 的源码优先方法。修复对象是无关旧资料牵连新问题的共同机制，不是把所有提前终止都当成路由错误。

### 真实证据与顺序

两次请求 `c0a14196-7e42-4a0b-91da-7e2bc6c6c1aa`、`0109f204-26b2-4754-bf83-fa2140c59749` 的 QueryLog 均为 `egress_source_denied`、`terminal_stage=authorization`、Execution/Retrieval=false。服务器保存的完成回答来源闭包包含附件 `att_aff4a68b3fa840c5a0bdb99d0145d921`；失败用户轮次没有完成的 assistant 回答。

只读查询原许可确认：该原件只有 OCR、attachment_analysis 两个用途许可，分别在北京时间 11:21:53、11:21:57 到期；本次问候在 15:11:09、15:21:52。ACTIVE 是管理状态，不等于当前未过期；分析许可也不等于 query_rewrite/query_understanding 许可。未创建、续签或扩大任何许可。

当前实际顺序：一次服务器历史读取 → ChatModelSources 校验历史绑定并装入正文和完整父来源 → ConversationContextTool/ConversationQueryAgent 的残余问题改写 → 语义理解与 RoutePlan → 授权执行/检索 → Evidence/Analysis/Delivery。`for_model` 原先对所有模型用途带上整份 base，因此即使后续规划会判定 standalone，也可能在判定前已被旧来源拦截。

旧审计的 egress_decision 只有 call_id、原因和时间，没有模型 purpose。因此“原请求一定在 query_rewrite 调用被拒”是结合当前调用顺序的推断，不能冒充原审计直接观测；此次在真正模型授权拒绝处增加 request_id、purpose、来源数量、原因日志，以便下一次请求核对。没有记录正文、密钥或 provider 异常原文。

当日现有日志共 18 个唯一运行请求，混合不同代码和许可版本。问题分桶如下，不能据此计算可用率或把不同原因合并修路由：

| 断点 | 代表请求/证据 | 处理判断 |
| --- | --- | --- |
| 历史来源许可 | 本节两次问候；另有 `9fa9e8cd-...` 误用附件会话的诊断请求 | 本次修复独立输入的历史牵连；真追问仍需有效许可 |
| 目的地址安全 | `ecd0a3dd-...` / Fake-IP | 已由所有者关闭 TUN 后验证恢复；不放宽目的地址 |
| 普通聊天 Goal 编译 | `206eafe4-...` / MULTI_GOAL_NO_EXECUTABLE_GOALS | 当日先前 direct_answer_no_tools 修复，既有回归覆盖 |
| 候选分类/合同 | `e4d745b5-...`、`3f577e67-...` | 当日附件理解提示修复，不能声称所有自然语言格式失败消失 |
| Evidence 业务日期/主题不足 | `74694cb3-...`、`106b2777-...`、`4dfec17a-...` | 当日所有者批准分级规则后已有成功；严格日期/真实缺证仍拒绝 |
| 附件实际分析拒权 | `42678f8a-...` / ATTACHMENT_SOURCE_EGRESS_DENIED | 正常许可拒绝；未用本修复恢复未经许可的资料分析 |
| SSE / 开发工具中断 | 当日交付与缓存报告、Codex 崩溃记录 | 与上述授权终止分开；本节新增 HTTP/SSE 等价失败检查 |

### 最小修改及回退

复用现有 LlmQueryRewriter、QueryPlan、query_rewrite 用途与发布模型适配器。在有可用历史的网络 V3 聊天中，先做一次仅含当前原始用户输入的规划；“无历史输入”明确不表示新会话。只有完整 standalone/pass_through/new_question、history_scope=none、原句不变、confidence≥0.9 的结果，才同时排除旧正文与旧来源。其它结果、低置信度、格式/供应商失败保留原历史，记录 retained 原因，再走原链。EgressPolicyDenied 立即终止，不删历史重试。当前资料检索与后续证据仍正常加入并重新授权；混合包含历史依赖的请求不应判为 standalone。

选择在原 model_runtime_stream 管理的模型权限与 Error→Done 范围内执行，并在创建原 run_chat_stream 前更新 request.history。原服务器历史只读一次；没有第二套记忆、另一套路由器、路由结果覆盖、后台检索或资料范围扩张。新附件原有隔离路径保持既有行为，不在本次重新定义混合附件任务。

另修共享 chat_response_from_stream：消耗 Done 完成记忆与日志收尾后，若遇 Error 抛出 ChatStreamError；API 沿原 `{detail:{code,message,request_id}}` 错误形状返回 403（许可/安全拒绝）、409（上下文/版本冲突）或 503（其它处理失败）。失败不再作为 HTTP200 空答案或部分成功返回；SSE 仍是原 Error→Done。成功 DTO、SSE 字段、引用合同不变。该收集函数的调用方为普通 API、附件重放、run_chat 兼容入口及两个交付回归，已检查。

这是现有历史选择与错误投影的修复，没有新增模型用途、依赖、数据库表或能力开关。依赖原 `FF_V2_NETWORK_MODES_V1`、`FF_V2_MODEL_ACCESS_V1`、QueryEnvelope V3/服务器主记忆和已发布 query_rewrite 绑定。原开关关闭或没有该规划器时保留原兼容路径。加载需重启 API；只回退本节新增历史选择接线、规划方法、日志与收集器补丁再重启，不回退工作树的其它并行修改。

### 验证及限制

合成回归覆盖问候、公开独立问题、独立知识问题、独立复合问题：规划请求只有当前 turn 来源，旧正文不进入提示，旧文档撤权不牵连，新回答来源闭包也不继承旧资料。依赖历史、不确定、格式错误、低置信度或模型试图改写原句时保留来源，并验证撤权仍拒绝。实际 HTTP 测试覆盖流式/非流式、权限范围、Error→Done、failed 记忆、不写成功 assistant 与失败后回收。

这些测试的模型回答为受控合成响应，证明接线与权限行为，不是 GLM 自然语言分类准确率测量。RAGFlow 对照也是静态源码，不是运行比较。浏览器调试端点 127.0.0.1:9224 不可达，未建立可复用登录连接；未用 API Key 冒充账号登录，截图会话的真实新模型复测仍待原登录会话验证。多轮可能增加一次有界 query_rewrite 调用；沿原目的绑定 timeout/output 上限，未验证新增延迟的长期分布。

原冻结评估文件未改。最终测试结果与加载检查完成后补记于下方。

最终检查：344 项后端检查通过（87 项历史来源/真实 HTTP/收集器，145 项上下文及既有冻结评估，112 项授权/模型运行/服务器记忆/附件与交付边界），47 项前端聊天客户端、SSE parser 和状态测试通过，前端 TypeScript/生产构建通过，10 个本次相关 Python 文件 Ruff 检查与格式通过。数字按最终独立测试批次统计，不重复累加前置运行。没有运行全仓后端全部测试，未合并或推进阶段门禁。

前端 legacy postChat 在服务器强制返回 SSE 时还有同类 Error 丢失问题，已在既有收集函数抛出带 code 的 Error；原正式 streamChat 的 Error→Done 处理不改。合成回归确认不会把失败前的部分文字转换成正常 ChatResponse。

已使用原 `start-dev.ps1 -RestartApi -SkipMigrations -NoBrowser -LauncherMode -StructuredOutput` 隐藏重启本仓库 API；16:28:40 `/readyz` 成功，原 5173 前端复用。原 network/model-access/query-envelope/server-memory 四项 `.env` 开关均 true，没有改配置或许可。准备/就绪检查证明修复代码已加载，不冒充实际模型分类或截图会话验收；不运行数据库迁移。

可复核的运行方式：在原已登录会话发送一个无关完整新问题，核对 `chat history selection request_id=... outcome=standalone history_turns=0`，以及 QueryLog 的真正终止阶段。再发送真实历史依赖追问；若该资料许可不足，应保留拒绝，其 `model authorization ... purpose=... outcome=...` 能定位具体调用。不能只以收到 done 或 HTTP200 算回答成功，也不要为复测擅自续签资料许可。

### RAGFlow 分类与历史对比（固定源码）

复用当日 [RAGFlow 调查](2026-10-12-ragflow-cross-kb-stability-audit.md) 的 21 份缓存源文件，SHA256 均匹配原清单。版本为 v0.26.4 `cb93883f3f8c975eecb2fed81210effeb3bdb06f` 和 v1.0.0-rc1 `14bb02ee4584c1ab18f0c722c48beecd6bbf9860`，不是重新确认的“最新版本”。

| 机制 | 固定源码依据与结论 | 对本项目的价值 |
| --- | --- | --- |
| 标准聊天分支 | rc1 chat_pipeline.go:244、496、702：按 KB/Web 配置与 knowledge 参数分支，没有本次已证明的统一精确意图分类器 | 不能以它替换本项目路由而保证精度 |
| 多轮改写 | :329、581：最近三个用户问题；可选 refine_multiturn 调 FullQuestion；失败 warning 后继续，可能保留三个原问题 | 改写失败处理需区分供应商问题与拒权，不照搬拒权后继续 |
| 生成历史 | bot_completion.go:607；chat_pipeline.go:1135、2809：生成仍装历史，仅按预算裁剪；v0.26.4 dialog_service.py:551、594、647、786 也有同类路径 | 检索只看当前问题不代表模型没有收到旧资料 |
| 检索范围 | rc1 :895、2296、2327：tenant/KB/doc IDs 与 embedding 兼容检查 | 复用本项目已有明确范围和版本，不能代替来源用途许可 |
| Agentic | :670、703；retrievalbridge/harness.go:143、147、192：可选 harness，question Tagger 用于 retrieval boost | 缓存没有完整 Agent 分类实现，保留未知，不声称逆向覆盖全部 |
| 失败交付 | :912、933、1055；bot_completion.go:498、513、516、526：检索错误显式终止，错误完成不存成功历史 | 保持本项目 typed Error、failed 状态和一致 HTTP 错误 |

上游生成历史与源码已检查部分没有本项目同等“来源版本×用途×接收方×有效期”的闭包。适合借鉴的是明确 query/上下文区别与失败收尾，不能通过移除本项目控制来获得表面成功。本次没有部署 RAGFlow，也没有它的分类准确率、线上配置或时延证据。

负责人本次选择“组装模型输入前选择必要历史，并同步保留所选内容的来源”，与链路证据一致。仍需实际说明为何“继续分析刚才的附件”在许可到期后必须失败，以及用新 purpose 日志验证模型分类；不能仅凭本次选择题宣称已掌握整个路由。

### 2026-10-13 原会话复测失败，修复重新打开

所有者实测“你好啊，你是谁啊？”仍失败。请求 `5c02fb2f-7429-43f1-bc7e-267b2b503af8`，北京时间 08:49:23，7954 ms，authorization / egress_source_denied，执行和检索均未开始。当前 `logs/desktop-runtime/20261013T004657Z-35216/api.stdout.log` 已确认预判接线运行，但返回 `retained_unavailable history_turns=2`，之后 `purpose=query_rewrite sources=4 outcome=egress_source_denied`。

同请求审计先有三条 egress_allowed，再有一次 source_denied，说明当前输入预判获准调用后未产生可用 QueryPlan，回到了携带历史的改写。当前日志尚不足以区分供应商故障、格式无效和合同校验失败；不能在没有真实返回诊断时把其中一种写成根因。

前一节的 344 项合成/回归测试只证明预设有效分类输出之后的正文来源接线与权限行为，不证明真实模型能产生该输出。此前对话“已修复”的措辞超出验证范围，应以本节实测失败为准。已增加不含正文、密钥和供应商响应原文的诊断，区分异常类型、完成原因、输出长度及缺失合同字段；等待原登录会话的下一次真实请求后继续修复，不扩大任何资料许可。

### 2026-10-13 后续实测、共同修复与验收边界

本节取代上面“格式失败保留旧历史再继续”的临时行为和待复测状态。原登录会话
`81a9e9aa36ae4306ab2ff74ba5e33ac5` 的公开输入由所有者发送；调查仅只读日志、
审计和消息状态，没有获取 Cookie/账号口令、伪造登录或更改任何资料许可。

| 请求 | 观察到的断点或结果 |
| --- | --- |
| `058bf04d-3442-4b06-9bb8-d3e4164fb766` | 当前输入预判获准；模型返回 344 字符、stop、 required fields 缺失数 0，但完整 QueryPlan 不合法。恢复旧历史后在 query_rewrite 因父来源拒绝。证实判断一个历史依赖却要求完整路由对象，失败还重新夹带资料 |
| `790dcf2b-32c3-48ab-b6ba-8cebc2bb37cd` | 收窄输出后仍有 53 字符格式无效；现明确 QUERY_HISTORY_SELECTION_UNAVAILABLE / routing，不再访问旧资料或伪装为权限拒绝。日志未保存原始回复，不能断言那次具体使用了哪种包装 |
| `cad5cf1c-21a5-4c44-8c1f-ad76ee5713f4` | 增加完整 JSON 单围栏兼容后，问候真实完成；history_turns=0，direct-answer，Execution/Retrieval=false，来源只有当前输入 |
| `48ce1beb-d691-407c-acd7-4178ecbc0812`、`edf84296-fb0c-417b-8617-c84d32899b1d` | 独立牛顿问题不带旧资料，但正式 V2 理解 MULTI_GOAL_CANDIDATE_INVALID。后一请求安全日志明确 intent_families[*]:enum、顶层/Goal 额外字段；没有依据推断具体未知值 |
| `ea64380e-9393-486c-8d67-e3b8c4ace282` | “继续分析之前的 OCR 测试图片”保留 4 条必要历史、6 个输入来源；query_understanding / egress_source_denied，authorization，Execution/Retrieval=false。是旧图父来源许可不满足的真实安全拒绝 |
| `1a3a3880-a8f6-4223-908e-bfb73b061e01` | 只补类别说明后 JSON 校验通过，但 MULTI_GOAL_NO_EXECUTABLE_GOALS / execution。旧日志没有安全候选投影，不能据此断言是哪一个主体或交付字段造成；不能宣称只是解析修复就已成功 |
| `74649b05-f6fd-44b2-971d-c9cc50213240` | 补齐已有普通问答 Goal 形状后，牛顿问题完成；明确 family=general_conversation、Goal=social_reply、subjects=0、constraints=0、output=answer、direct_conversation=true。QueryLog 为 Delivery / DIRECT_ANSWER_NO_TOOLS，Execution/Retrieval=false |

最终请求 SQLite 只读核验：assistant delivery_status=complete，error_code=null，
正文 552 字符；stored-model-sources 只有一个当前 conversation_turn 和对应准入事实，
document_lineages=0、attachment_bindings=0。不以 HTTP200 或侧栏阶段代替这些事实。
本次不能用未保存的模型原文解释历史失败的每一个具体字段，日志和修复前后结果的
证据范围如表所示。

共同修复仍在 Query Routing 和原传输收尾内：

1. 历史预判只读取当前已准入输入，内部输出 needs_history/confidence，最多 128 输出
   token；confidence 必须为数值且至少 0.9，needs_history 必须为严格布尔。这个数值
   是模型自报，并非已经评估的准确率。明确信息依赖保留历史闭包，明确独立才同步
   排除正文和来源；无效/低置信度明确终止，不恢复旧资料尝试另一模型调用。
2. 单个包住完整 JSON 的代码围栏仅做格式规范化；多对象、额外字段、错误类型、NaN、
   低置信度、截断继续拒绝。EgressPolicyDenied 原样穿过，不改用途、授权或接收方。
3. V2 正式提示补齐封闭类别边界：公开常识、问候和身份属于现有 general_conversation；
   解释/举例不是业务因果分析，同一回答的例子不是独立目的。普通问答按既有
   general_chat/answer/social_reply/answer_only 交付，无企业主体、版本或工具条件；
   原问题完整留在目标和覆盖片段内。私有资料/业务/报告目的保留原分类和所有条件。
   原语义解析、确定性槽位、单目标 social 安全形状、授权和多目标执行合同未放松。
4. V2 顶层组合校验使用固定错误类型，候选安全日志只留枚举、注册 Goal/未注册标记、
   固定原因和数量，不记录模型原文、主体值、订单号或额外字段名。格式故障、权限
   拒绝、执行和 SSE 中断仍有不同真实终态，不把错误统一掩盖为“路由失败”。
5. 无效预判保留 Error→Done、failed turn，非流式为原安全 503；既有政策 403/409
   映射不变。Done 按外层实际经过时间包括预判；QueryLog 合并旧详细指标时保留
   外层完整耗时，不让内层较短数值覆盖。未新增公共 DTO 或 SSE 字段。

所有者本次提出“公开常识走轻量回答，办公尤其敏感数据走验证”，与既有零工具
直答边界整合：以实际使用的数据/工具决定核验强度。即使日常输入仍检查当前输入
准入、敏感内容、身份、接收方与模型用途；既有办公资料和业务 Evidence/Analysis
校验继续执行，不能仅凭模型判断“非办公”而放行私有输入。源码对比与采用/未采用
的 RAGFlow 机制已补入[原 RAGFlow 报告](2026-10-12-ragflow-cross-kb-stability-audit.md#2026-10-13router-分类历史与确定性分支补查)。

已通过的检查：历史来源/网络/scope 加三套原冻结评估 201 项；耗时相关文件随后
20 项；最终分类/映射、direct-answer 和三套冻结评估 221 项；前端 api/chat、sseParser
和 store 47 项；最终耗时/QueryLog、聊天网络/收尾和 model scope 整合 109 项通过。
Ruff 检查、格式检查和 git diff --check 通过。运行有重叠，不相加为累计总数。
冻结评估数据没有修改。没有运行全仓 pytest、没有 merge、没有推进 phase。

无新能力开关、依赖、数据库迁移或授权。依赖现有 FF_V2_NETWORK_MODES_V1、
FF_V2_MODEL_ACCESS_V1、FF_V2_QUERY_ENVELOPE_V1、FF_V2_SERVER_SESSION_MEMORY、
FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1 和 FF_V2_MULTI_GOAL_EXECUTION_V1，当前根 .env 均
true；primary memory、已发布模型用途和合法 TurnAdmission 仍是前提。API 已通过
原 start-dev 的 RestartApi/SkipMigrations 加载，前端继续复用。回退本次预判、V2 提示
及收尾投影的局部改动并重启 API；不要整份覆盖共享脏工作树，不关闭数据控制。

限制：问候与公共常识有原账号成功证明，旧图追问有正确拒绝证明；业务/知识库/
复合请求依赖合成、模块与 frozen regression，尚未在本轮原账号完成合法资料的
新成功验收。没有 RAGFlow 运行实例或准确率对照，也没有重复时延样本。历史预判
仍多一轮调用；本次不新增自动恢复、模型切换或权限降级。

理解记录：所有者此前判断“组装模型输入前选择必要历史，并同步保留所选内容的来源”
与实证一致；本次还主动提出不同任务需要不同验证强度。尚未确认其能独立解释失败
格式与用途拒绝的差别。仍依赖 AI 的一点是核对真实路径和合同映射；下一步用新请求
的 history selection、候选、终态和来源闭包核对，不能仅看界面是否有回答。

### 2026-10-13 09:47：独立问候仍失败，绑定切换竞态

所有者在牛顿答案后紧接着发“你好啊？”仍失败。请求
`5ff05015-5fac-459f-9c86-749474842fa6`：standalone/history_turns=0，
general_conversation/social_reply、direct_conversation=true，Execution/Retrieval=false；
拒绝在 purpose=answer、sources=1。不是旧附件仍进入提示，也不是分类错误。

审计证据（北京时间）：09:47:30 当前输入在绑定 1 准入，包含 answer 等原发布用途；
09:47:31–36 有 6 条 allowed；09:47:43 update_session_binding 创建 web_search/revision 2，
recipient hash 随之改变；09:47:48 answer 的出网核验拒绝；09:47:59 再切回 cloud/revision 3。
原 owned user ordinal 19 为 failed/egress_source_denied，没有该请求的成功 assistant。
既有源码 get_source_turn_admissions 把 admission 与当前 binding 的版本/recipient
不匹配混在 source identity 错误内，因此显示资料许可不足。阻止旧上下文向模型发送
是正确行为，前端允许中途切换及失效原因投影才是本次缺陷。

本次最小修复覆盖共享调用方：DialogueComposer 的方式菜单在 busy 时禁用；两个
DialogueView 输入入口把 submissionPreparing/isStreaming 纳入 networkBusy；
dialogue.applyAnswerMethod 在同一 active session/inputLocked 时阻止 in-place 方式或
模型更新，新建会话仍独立可用。NetworkPolicyService 在读取 source facts 前核绑定
revision，store 在准入读取期间也将 binding/recipient 变化明确为 network_context_changed；
source ID/version/hash/actor/session 的无效仍为源拒绝。共用 Error 提示描述会话变化，
chat policy catch 记录 authorization/reject，SSE Error→Done 和非流式 409 不变。
没有自动换服务、重试发送或补发准入许可。

验证：后端 network policy/store/context、model runtime 的准备/transport/source-read
三个竞态、direct-answer、HTTP/SSE、QueryLog 加原 Execution/Evidence 冻结评估共
132 项通过；前端 store preparing/streaming 锁、独立新会话、初次方式选择仍可用、
组件与页面生命周期共 61 项通过；生产构建、Ruff 检查/格式和 diff --check 通过。
新竞态均断言模型 provider 零 IO 和审计保留真正原因；无效权限/资料继续拒绝。
当前仍不把单次问候成功推广为所有连续问答的正确性。

改动没有新增配置/依赖/DTO/SSE字段/迁移/授权。通过原 start-dev 重启 API、刷新
前端即可加载；局部回退组件/store 和对应政策/收尾改动后重启，保留既有数据控制。
RAGFlow 连续回答与记忆的实际源码差异，以及尚未实施的“选中历史 IDs 与每次模型
来源统一绑定”改法，已进入原对比报告；未新建长期记忆服务、改变 ContextPacket
合同或扩大历史许可。

10:05–10:06 刷新后在原账号、原会话依次发送的三题已完成：

| 请求 | 输入 / 记忆与结果 |
| --- | --- |
| `88ff501f-b0f6-40fe-8480-8d9bf9e9e7ca` | “你好啊？”；social_reply、complete，69 字符；来源只有当前输入 |
| `a5d8a9c3-2e2a-43c1-a7c7-b5185a72b3fe` | “解释一下惯性，举一个生活中的例子。”；standalone/history_turns=0，complete，307 字符，公交刹车例子；来源只有当前输入 |
| `b24432f7-f35d-4095-876f-a0e8c17568dd` | “换一个例子。”；retained_dependent/history_turns=4，完整问题为“换一个惯性生活中的例子”，complete，291 字符；实际回答改为拍打衣服除尘，另提到甩干手上水滴；来源为 5 个 conversation_turn |

三题均 Delivery / DIRECT_ANSWER_NO_TOOLS，Execution/Retrieval=false；只读消息检查
error_code=null，document_lineages/attachment_bindings=0，绑定保持 revision 3。
此链发生在之前切回 cloud 的 revision 3 下，旧 revision 1 的历史已被原控制排除，
不能推广为“同一绑定下任意早期私有历史都不再牵连相关追问”。按钮锁由组件/store
行为回归验证，未声称通过用户实操重新制造跨页切换；真实上下文变更零 IO/审计
证据来自上述竞态测试。原失败请求及失败消息保持原样，没有改写为成功。

## 2026-10-13：输入限制与跨会话运行状态

首次确认的产品边界：同会话回答过程中可以编辑下一条草稿，回答完成后再发送。
随后负责人明确要求增加可编辑、可删除、自动顺序发送的文本暂存区，按后文更新；
同会话仍不并行，不同会话按既有服务端约束独立提交。

根因是 Dialogue store 的全局 `submissionPreparing/isStreaming/abortController` 及
active assistant/session 指针同时控制所有会话。切换虽然改变选中的会话，但 B
仍被 A 锁住，回调也依赖共用指针。页面草稿是单个 ref，切换时主动清空；侧栏没有
运行会话集合。先新增行为回归，修复前确实复现 B 被锁和忙碌 textarea 不可编辑。

最小修改沿原 store、DialogueView、DialogueComposer、SessionRail：每会话一条
运行记录，回调捕获该记录；收尾仅在记录仍是本次请求时删除，防止取消后旧结果
解锁新请求。当前发送/方式/模型锁从当前会话派生，侧栏运行集合从所有记录派生。
textarea 的可编辑条件与发送条件分开，草稿按会话保存；晚到的拒绝不覆盖下一条
草稿。身份变更取消所有该身份的流并清空状态；后台网络错误不刷新其他会话的可用性。
运行中的会话不能删除，空闲的独立会话及新建操作保持可用。共享 SessionRail 的
运行集合参数有空默认值，原消费者无需改合同。

服务端实际 CAS 范围为 actor/session，已有单写控制无需放开。新增一个同账号
A/B 都占用写入槽、A 完成后 B 仍拒绝重复提交且各自历史隔离的持久化回归。
没有新运行层、任务平台、依赖、授权、DTO/SSE 字段、开关或数据库迁移。

验证：108 项相关前端检查、全量 849 项 Vitest、构建通过；既有 27 项后端会话主路径/
网络绑定/兼容检查及新增 1 项跨会话单写检查通过；18 项 Execution/Evidence 与
RoutePlan 冻结评估通过，未修改冻结集。Chromium 的 7 项入口回归通过，其中新案例
在真实 Vue 页面、Pinia store 和 SSE parser 上验证 A/B 增量与收尾隔离、同会话
Enter 不重复发送、当前方式锁、B 运行时新建并发送 C、草稿恢复和未读/运行提示。
API 与 SSE 响应在浏览器边界受控模拟；这不是原账号、真实模型的并发验收。
截图和日志位于 `artifacts/session-isolation-20261013/`。

原账号实操前另发现服务可用性阻塞：负责人截图的所有历史和回答方式均加载失败。
实测 5173 有监听，但 5100 无 API 监听，旧 API 日志停在 10:06；尚无进程退出原因
证据。10:45 使用原 start-dev 脚本在隐藏进程恢复 API、复用现有前端，没有改配置或
资料权限。`/readyz` 返回 200，前端代理下 sessions 和 model-access availability
对匿名请求均正常返回 401，10:49 再次检查健康仍为 200。此时仅证明服务与代理已连通；
后续原账号 A/B 操作的独立证据见下文，不能用模拟测试替代。

继续复测又发现开发环境状态更新缺口：窗口已经使用新组件，但仍复用旧 Pinia 实例，
临时只读诊断显示 `drafts=false/runs=false`。独立 Vite 浏览器实验复现“修改 store 源码
后旧实例仍存在”，修复前失败、修复后通过。因此 store 模块更新触发 Vite 原生完整
重载，普通组件更新仍保留实例；不尝试迁移运行中请求闭包。临时诊断已移除。
未证实桌面菜单或快捷键本身失效，不将该问题归因于负责人的刷新方式。

11:03 重建窗口后诊断为 `drafts=true/runs=true`。真实会话 A 的附件请求
`5cc4112b-bb7b-41b8-9a22-e86c48e25193` 在 11:04:59 完成，B 的公开知识请求
`2fce43bc-6248-4e10-9e03-8ed34e7b8760` 已于 11:04:37 提交，在 11:05:13 完成。
B 尚未结束时 A 又提交问候，`62d2f691-9d63-4a4b-a029-648d59b0acf4` 于 11:05:27
完成。只读持久化核对三条 assistant 均为 `complete`、`error_code=null`，分别归属
原会话；负责人明确确认此前跨会话问题已消失。这证明真实 A/B 并行可用，但不覆盖
取消、断网、窗口关闭后的恢复。

后续交互复用原每会话状态及发送路径：处理中按发送的纯文本进入本会话暂存区，
可编辑、删除；编辑中的首条暂停派发，保存后才能继续。上一条成功结束后顺序发送，
失败、取消、绑定变化或可用性拒绝则保留暂存内容并显示原因。每次真正发送重新读取
服务端记忆版本和原网络可用性，保留原授权/绑定/单写检查，不排队附件或报告引用。
使用下一事件循环派发，使上一条完成回调先读取其最终结果，避免标题生成误读下条。
注销、删除会话清空对应暂存；刷新/关窗不保存暂存内容，不增加持久化或恢复平台。

视觉目标是便于连续提问，沿“回答 → 待发送横条 → 输入框”阅读。按负责人最新截图
要求，暂存区移到输入卡片外部上方，与卡片同宽、间隔 8px；默认单行省略长文本，
编辑时展开全文，不重复显示“等待自动发送”标题。复用既有 surface/border/text tokens，
右侧保留编辑/删除及失败后手动发送，控件有键盘焦点和可读标签。侧栏使用靠右的
LoaderCircle，移除可见“处理中”文字，保留辅助技术状态说明和 reduced-motion。
没有图表、导出或新的设计系统；空暂存区不占空间，错误明确显示。

最终前端全量 855 项 Vitest 通过；本次布局修改后重跑相关 111 项通过，生产构建通过。
9 项 Chromium 回归通过，包括 store 重载、排队编辑/删除、A 后台顺序发送且 B 不被
改写，以及 1440/1680/1920/390px 下暂存区始终位于输入卡片外部上方。
新的受控截图位于 `artifacts/session-isolation-20261013/queue-above-composer/`。
负责人对交互复测回复“确认”，但当前真实日志无新增发送记录，不能声称已从服务端
证明新版自动派发；编辑暂停、失败保留等仍以受控测试为证。测试日志与截图
位于上述 artifacts 目录，生产构建产物位于 `apps/web/dist/`；前端源码由现有 Vite
加载，无需重启 API。

回退只撤销本次前端运行归属/草稿/暂存/提示改动后刷新网页，保留之前的绑定保护及后端
数据控制；单独回退本次外置横条仅还原 Composer 模板/样式及空态宽度样式。
运行状态、草稿仅存在当前前端实例，刷新不会续接流或保留未发送文本。
本次交流已确认负责人能判断“A 完成只释放 A，B 应继续运行”；仍需 AI 协助核对
取消/重试后晚到事件的实际归属，验证方法是上述受控竞态与真实跨会话日志。

## 2026-10-13 13:07：法人查询停在 Evidence

原请求 `9a1bc619-7aa5-48fb-92b0-5635dd5941bd` 的问题为“东华能源碳纤维的法人是谁？”。
当前 API 日志证明历史选择为 standalone、0 turns，理解为一个企业知识问答 Goal、
一个主体；QueryLog 为 authorization_outcome=full、execution_invoked=true、
retrieval_invoked=true、terminal_stage=evidence。这是证据拒绝，不是路由提前断开、
旧附件污染或 SSE 中断。持久化 complete 表示流已交付终态文字，不表示事实回答成功。

准入是 `DOCUMENT_CONTENT_DATE_UNREVIEWED` / `FRESHNESS_UNKNOWN_NOT_COVERED` 的
accepted_with_limitation，但 Coverage 为 missing、
`REQUIREMENT_HAS_NO_MATCHING_ADMITTED_EVIDENCE`。原状态投影把这种主体对应缺口和
日期不足都压为泛化提示，甚至纯主体缺口也可能被“全部日期未知”分支误报成日期问题。
原请求没有持久化 Evidence pack，不能仅凭这条记录断言库内没有法人姓名，也不能
声称已看到它当时的原文或精确主体标签。

最小修复在既有 `build_goal_evidence_status_batch`：重核完整治理证明后，missing 且
存在 mismatched_item_ids 的目标保留 `GOAL_EVIDENCE_SUBJECT_UNVERIFIED`；终态提示
资料与主体未建立对应关系，并请补充完整公司/主体名称或指定文档。不改变拒绝状态、
日期分级、主题证明或事实核验；引用仍为空。拒绝日志增加匹配/不匹配数量，没有正文、
主体标签或个人信息。共享调用方包括普通/复合知识目标、续接和 Delivery 前置状态，
原日期不足、ready、权限/lineage 及 rollback 回归仍通过。

前端共同缺口是终止事件没有 context 时，阶段图仍要求理解事件才把路由标为完成。
现在只依据服务端已有的 typed terminal_stage：执行/证据/分析/交付的终止证明路由
已完成；当前失败层及未执行的下游保持各自失败/等待。没有从答案文字推断阶段。
回归修复前复现四种后期终止仍显示路由等待，修复后全部通过。

验证：41 项相关后端、18 项冻结评估、全量 859 项前端与生产构建通过，未修改冻结集。
日志在 `artifacts/history-routing-20261012/evidence-subject-*.log`。13:23 使用原启动器
重启本地 API 并复用前端，readyz 正常；启动/真实复测日志在
`logs/history-routing-20261013/subject-proof/`。本次无新 DTO/SSE 字段、开关、依赖或迁移。
回退只撤销本次状态原因、日志数量与阶段显示的改动，再重启 API/刷新组件；原日期及
主题能力开关和数据控制保持不变。

负责人已确认无法证明姓名属于具体公司时应说明缺口并补充公司名称。仍需 AI 协助
核对完整主体名称与已发布原文/Claim 的对应；该问题不是仅凭检索相关性便可放行。

13:24 原账号重复问题的新请求 `41372803-79f3-4eab-9614-6e624534760c` 仍是 standalone、
0 history turns，一个企业知识问答主体；日志明确 Coverage 为 missing、matching=0、
mismatched=4，状态原因已是 `GOAL_EVIDENCE_SUBJECT_UNVERIFIED`。真实拒绝文字已
改为“已检索到资料，但尚不能核验它与本次问题主体的对应关系；请补充完整公司或
主体名称，或指定相关文档”。这验证了细分原因的运行行为，但不证明任一候选含有
法人姓名，也不证明整句名称匹配对所有合理问法都有足够召回。没有事实 Claim 被分析
或交付，不能把此次修正报告为“法人问题已成功回答”。放宽语义主体证明或建立公司
别名关系需要独立依据和既有合同 review，本次未自动执行。

## 2026-10-13：主体澄清续接的合同核对

负责人明确需要有依据的公司候选、选择后延续原问题以及分别回答，而不是只改拒绝文字。
本轮重新核对请求 `41372803-79f3-4eab-9614-6e624534760c` 的实际日志：仍是一个主体、
0 条匹配、4 条不匹配；没有从这组数量推导出两家公司或任一法人姓名。

共享链路断点已在代码中确认：Evidence 失败只返回原因和文字；已有 PendingRouteStateV5
及其授权证明用于多文档完整名称确认，不能承载公司消歧；内部 safe_options 虽存在，
多目标验真明确要求空选项，公开 SSE/非流式澄清数据也只有凭据而无选项。
现有补槽续接可恢复注册实体、时间、订单等，并非未注册知识主题的候选替换。
另外，任一 insufficient 仍使整批 refused，不能把它伪装成普通 failed 来部分交付。

已提交[主体消歧与检索后澄清续接 ADR](../decisions/2026-10-13-subject-clarification-continuation-v1.md)，
状态为待 review：复用存储/令牌/CAS/加密上下文与主链，具体定义缺项证明、V6 主体回复、
选项展示及回退。因为变更涉及 Evidence、Query Routing 与 Delivery 合同，遵守 AGENTS
“If it needs to change two layer contracts, the change requires an ADR and explicit owner review”。
本轮未改运行代码、配置或生产数据，未启用空开关；新功能仍未实现，不能视为修复完成。

现状验证：54 项后端澄清/文档主体/局部交付/主题证明/运行交接测试通过，18 项冻结评估通过，
42 项前端澄清与 SSE 解析测试通过。后端日志为
`artifacts/history-routing-20261012/subject-clarification-baseline-20261013.log` 和
`subject-clarification-frozen-20261013.log`。前端命令：
`npx vitest run src/stores/chat.clarification.test.ts src/utils/sseParser.test.ts src/utils/sseParser.progress.test.ts`。
已有主题测试仍有 Pydantic fixture serializer 警告，测试通过；这些结果只证明现有可复用边界，
不代表公司选项、真实选择续接或分别回答已验收。未更改冻结评估集。

批准 ADR 后按其中测试矩阵落地，真实会话再核验两条完整路径。当前回退仅移除本次 ADR
及本节记录，无运行回退或重启需要。负责人已表达消歧意图；仍需核对的核心点是
“用户确认所指主体”不能替代“来源证明该主体的具体事实”。

## 2026-10-14：批准后的主体澄清实现与验收

负责人回复“可以实施”后，按上述 ADR 扩展既有主链。最小必要变更包括：Execution 的
原文名称提案、Evidence 缺项证明、原加密 pending 存储的 V6 分支、Query Routing 恢复
原 Goal/Requirement、Analysis 按主体约束 claim 和引用、公开澄清视图及前端选择。
没有新增数据库表、第二套记忆或编排器，没有改冻结评估集，也没有写合成资料到生产知识库。

已实现：有依据的具体名称选项、手动补全、“都看一下”、保留原问题继续检索；选项与
账号/会话/原请求/版本/授权上界绑定，重复消费、过期、跨会话、伪造选择明确拒绝。
独立新话题关闭旧 pending；没有可靠候选时请求全称。续查缺事实不再重复确认同一主体。
候选提取目前仅覆盖明确公司名称字段，散文中的隐含关系不推断为候选。
多主体证据 insufficient 仍沿旧合同整体拒绝；没有擅自放宽部分交付。

自动化验证（与真实业务验收分开）：

- `test_subject_clarification.py` 的 12 项通过：原问题恢复、点击/手动一致、选择全部后
  新检索→准入→Analysis→Delivery、主体引用隔离、凭据/权限/版本变化、回退及配置镜像。
  其中模型与业务资料为独立夹具，不能证明真实模型给出了正确法人姓名。
  ChatService 集成验证还确认无可靠选项时输出澄清凭据及正常 Done，而非 Error 失败终态。
- 受影响的多目标交接、路由切换/组合、加密上下文、旧补槽与文档澄清、部分交付、
  内容主题准入、知识分析回归通过；路由、多目标、执行证据、问题理解冻结评估通过。
- 共享 ChatService/Chat API、服务端历史和常识直答相关测试通过。临时增加的不同
  request/trace ID 夹具被现有兼容合同拒绝，已撤掉该无效夹具；未更改兼容合同。
- 前端全量 131 个文件、863 项测试通过，`npm run build`（含 TypeScript 检查）通过。
- `node scripts/verify_subject_clarification_visual.mjs` 使用实际 MessageBubble 组件、
  合成澄清状态验证键盘点击、选择全部、处理中禁用、过期及 1440/390 宽度无溢出。
  结果与截图：`artifacts/history-routing-20261012/subject-clarification-visual/`。
  该浏览器夹具隔离 API，不能代替原会话操作。

本机开关 `FF_V2_SUBJECT_CLARIFICATION_V1=true`；默认/示例 false，local YAML true。
依赖 multi_goal_execution_v1、pending_route_state、knowledge_content_topic_match_v1、
knowledge_semantic_analysis_v1 和既有加密上下文密钥/权限。通过原启动器重启 API 加载；
本轮日志目录 `logs/subject-clarification-20261014`。
启动器及后续 `/healthz`、`/readyz` 只读核对均就绪；公共健康接口不暴露开关或敏感配置。
回退：将根 `.env` 的该开关设为 false，重启 API 并刷新页面。旧 V6 明确不可续接，
V1–V5 与原证据拒绝恢复；无需数据库回滚，不撤销其他工作区修改。

真实会话验收待记录：原问题→选择/全称→继续查询，以及分别回答路径。当前不能声称
原公司资料具备合格法人证据，也不能把夹具通过当作真实用户验收。
负责人已确认产品判断“先澄清，或对有依据的多个主体分别回答”；尚未核对其是否能独立
解释主体确认与事实核验的差异。下一步用真实请求日志核对两者各自经过的阶段和限制。

### 2026-10-14：真实续答断点与修正

按原会话日志、持久消息核对，不能把首次重试成功当作整条续答链通过：

| 请求 | 实际结果 |
|---|---|
| `7977438a-9523-4e7f-8e69-52c55e048363` | 主体核验失败，未进入澄清；当时缺少入口细分日志，不能断言某个模型字段的真实值 |
| `56d3a6e9-1c27-46fc-9e72-0202708b4d14` | 入口开关有效，needs_identity=true、0 个有依据候选，成功发出补充全称的 V6 澄清 |
| `73f95edf-9544-449f-927a-18e9515b73d7` | “碳纤维公司的法人”在普通历史预检失败，未执行/检索，pending 尚未消费 |
| `965e6208-e5f4-4405-8a4b-b5239d05d1da` | 全称被当成 standalone，走 conversation.social_reply，生成公司介绍，原“法人”目标丢失 |

根因代码证据：dialogue.ts 在任何 runBusinessTurn 返回后均清理提交过的凭据；历史预检位于 pending 恢复之前；未知全称还依赖普通历史计划的 continue/clarify 判定。
修正为路由前失败保留未消费凭据，并在当前消息的受治理模型来源范围内先处理经过验证的 V6 回复。
选项直接由服务端解析；自由文本只区分补充主体/不完整补充/其他问题，生成既有 QueryPlan，不建立事实关系。
其他问题仍走普通历史预检，主体恢复仍重验当前权限和范围上界。模型异常保持错误，不伪装为语义歧义。
补充语义理解提示，要求显式输出 needs_identity_confirmation；仍不声称能够追溯首次未记录的模型输出。

本轮验证：

- 主体续答及模型来源回归通过；新增“原问题→不完整补充→全称→保留原 requirement/负责人目标”的有界连续用例。
- 流式/非流式 HTTP 接线通过；失效权限/版本/凭据不调用回复分类模型；独立话题仍保留普通历史来源校验。
- 共享 Chat API/ChatService、网络模式、服务端记忆、旧澄清、补槽、V5 文档主体、语义理解、ContextTool 及四组既有冻结评估通过。
- 前端全量 131 文件、864 项通过，类型检查和生产构建通过；新增“预检失败保留凭据→成功路由后的证据失败清理凭据”回归。
- 测试未修改冻结数据集或生产知识库。上述模型回复均为测试夹具，不等于真实模型续答验收。

本地 API 已通过原启动器重载，`readyz` 就绪；日志目录 `logs/subject-resume-20261014`。
开关及依赖、回退方法沿本节上一版，无新配置、公开事件或表结构。已请求负责人在原会话重建一次完整澄清链，真实结果待记录。

#### 09:38–09:40 真实复测：澄清已发出，回复格式仍有缺陷

- `0f8ca395-f625-4860-9e26-b5abe251068e` 执行/检索通过，Evidence 返回 `SUBJECT_CLARIFICATION_REQUIRED`；
  0 个已核验候选，发出手动补充提示及 `pending:22060cfd961e2d9417518f106f9456a5`。
- `2cf328d6-0dc3-478f-9174-2cdcfee3b3bc` 输入全称后已进入新主体回复分类，但返回值触发 `JSONDecodeError`；
  没有进入检索，原 pending 在数据库仍为 open/attempt=1，未消费。旧通用错误误报成历史依赖判断失败。
- 日志未记录模型原文，因此不能断言该次一定是裸枚举。已发现提示要求 JSON 字符串、却没有带引号示例，
  且测试只覆盖理想字符串。改为单字段对象示例，严格兼容同一闭集的完整字符串、裸枚举和单层围栏；
  不接受解释性文本、额外字段或截断输出。错误细分为 `QUERY_SUBJECT_REPLY_SELECTION_UNAVAILABLE`。
- 新增格式矩阵、负例、错误+Done，以及流式/非流式模型适配边界回归；仍需真实续答验证，不能宣称完整恢复。
- 本轮 `test_subject_clarification.py`、`test_chat_network_runtime.py`、`test_chat_model_sources.py` 全部通过；
  没有改动前端、冻结评估集、许可或 TTL。09:48 通过项目启动器重载 API，readyz 就绪，
  日志目录 `logs/subject-reply-format-20261014`。原 pending 已于 09:43 到期，已请负责人重建真实澄清链。

#### 09:50 真实续答成功，但单主体事实绑定漏校验（不可视为验收通过）

- `3a2639fb-4dce-4c9d-9a25-49b9de35048d` 发出手动澄清，候选为 0；
  `ec6fe11d-b4fa-4d97-b1c1-cc00861cd02b` 成功识别 subject，history_turns=0，
  恢复 `pending:daef11e993b9ed4436854f75a14f9a6c` 与原 Goal，subject_count=1，执行并交付。
- 用户确认“东华能源股份有限公司”，实际回答却使用“东华能源（茂名）碳纤维有限公司”的法人事实。
  本记录不核实截图中的人名。该结果只能证明恢复原查询链已工作，不能证明答案正确。
- 根因：`KnowledgeQuestionAnswerStrategy.propose_goal` 与独立 verifier 都把主体标签约束限定为
  `len(subjects)>1`；单选漏校验。独立核验提示还缺少已解析主体标签，仅靠原始歧义问题判断相关性。
- 最小修正：单/多主体统一传递并核对完整名称、subject_id、证据 subject_refs；明确已解析主体优先于
  原问题中的歧义指称。独立模型继续核验事实归属，不把名称出现当作事实关系。最终覆盖检查也不再跳过单主体。
- 复用 Delivery 的安全拒绝投影：证据准入成功但事实不足时说明缺少所问事实；复合拒绝仍不交付任何事实或引用。
  增加只含请求、Goal、状态及原因码的分析日志，无模型原文或令牌。
- 独立夹具将单选和全选走完同一执行/证据/分析/交付链；同一文档含两家公司，错误公司事实在生成与独立核验
  两处均被拒绝。缺事实维持 refused，不编造答案、不重复开启主体澄清。修正前新增用例失败，修正后通过。
- 知识问答、原始 Goal 绑定、修订/部分交付、主体续答及四组既有冻结评估通过；未修改冻结集。
  测试夹具不等于真实模型验收，修正后真实复测结果待补。沿用原开关及回退方式，无公开合同或配置新增。

#### 10:28–10:34 真实复测：恢复与防串用已生效，业务答案仍未完成

- API 于 10:25 经原启动器加载，日志 `logs/subject-single-binding-20261014`。
  `32fd177e-1499-43b2-a49b-bc89e83d96ba` 发起澄清；
  `e1f063d0-b7c5-4935-bed1-2f6e4a2ed7b4` 通过同一 pending/Goal 继续，history_turns=0、subject_count=1。
  执行与检索通过，Analysis 返回 `KNOWLEDGE_EVIDENCE_DOES_NOT_ANSWER_QUERY`，拒绝交付事实。
  落库文本说明资料不足，没有交付其他公司的法人姓名。负责人截图确认 UI 仍为失败。
- 这仅验证续答和防串用生效，不等于已回答业务问题。先前对话中“通过”的表述范围过宽，已纠正。
- `6a57b5ca-d79f-4f59-9285-cfdebbb7572d` 明确要求两公司分别回答，却被真实模型判为
  business_lookup/analytical_delivery + 两个 business.order.lookup；权限校验随后拒绝，执行/检索均未调用。
  不能将其解释为用户无权查看公司资料；根因证据指向错误能力选择。
- 修正 V2 共用理解提示：按所问事实及证据类型选择 Goal，企业文档属性不是订单记录；
  分别说明来源/时间限制属于交付要求。未添加公司/字段特例、权限回退或分类后强制改路由。
  理解合同、Goal 路由、普通直答、主体续答和三组冻结评估通过；这些夹具不证明真实模型分类精度。
  11:03 经原启动器加载，readyz 就绪，日志 `logs/subject-fact-routing-20261014`；待真实重发核对。
- 原始资料核对：MCP 当前 pdf 知识库目录中的《项目信息.docx》处于 active/enabled，
  文件 `data/raw_documents/pdf/e3f2b7844593441d90fd2645b5890e21.docx` SHA-256 与目录一致，
  为 `1acef64de0428539f9c674a2e2d3352cd62948e84781cc395d518499431c23e2`。
  其首段法人陈述归属碳纤维子公司；母公司仅出现在股权关系描述中，不能借用姓名。
  另检查本地 raw_documents 的 DOCX 与 28 份 PDF 可提取文本，未找到可核验的母公司对应法人记录；
  非穷尽 OCR/所有格式审计，不据此宣称整个知识库没有该事实，也不代替当前请求的准入证明。
- 既有 Analysis/Delivery 合同遇到任一事实不足即全体 refused。已在主体 ADR 写出新版逐主体不足状态、
  部分交付、拒权仍整体拦截及兼容/回退/验收差异，提交负责人 review；未实施或启用该合同变更。

#### 11:15–12:09：批准逐主体交付并实现，真实验收待完成

- 负责人明确批准“权限、来源及主体核验通过后，已核实主体正常回答、缺事实主体单独说明；真正拒权仍整体拦截”。
  本节取代上一条“未实施”的时点记录，不放宽其他拒绝边界。
- 修正分类提示后的真实请求 `a0b7a684-fb32-4eb0-bcab-c10002cbfdff` 仍在路由前失败：
  `REQUIREMENT_COVERAGE_INCOMPLETE`，spans 为 `(0,36),(37,52)`，缺少位置 36 的“人”。
  执行/检索未调用，尚不能宣称实际分类已经恢复。共同缺陷为模型字符跨度不符合严格覆盖合同。
  现复用同一模型及原严格验证，仅跨度不匹配/覆盖缺失允许一次修复重试；第二次不合法仍拒绝，
  不自动填补语义、不更改权限、不为公司名称或所问字段增加特例。
- 已实现 Analysis Batch V3、Delivery Request/Projection V3、组合投影 V2。逐主体状态明确区分已核验与缺事实；
  单 Goal 多主体和多个独立知识 Goal 共用规则。有姓名的事实必须通过独立核验并保留原主体/引用；
  缺事实无 Claim/引用，冲突、时效条件不符、错主体、模型异常和真实拒权不能变为普通缺项。
- 新开关 `FF_V2_GOAL_FACT_PARTIAL_DELIVERY_V1` 默认 false，本地 .env=true，依赖主体澄清及其已有前置能力；
  两份 YAML 与 .env.example 已同步。只适用于全部准入成功的独立知识事实问答，不改变目录/业务/报告路径。
  回退：设为 false 后重启 API，恢复原整体拒绝行为；无数据库迁移、公开 SSE 字段或前端接口变化。
- 验证：主体澄清、部分交付、原 Goal 绑定、目录部分交付、复合报告、知识语义核验、理解合同、配置、路由、
  普通直答、内容主体准入等受影响测试通过；既有 multi_goal_routing_v1、query_understanding_v1、
  route_plan_frozen_eval 三套评估通过，未改冻结集。独立夹具覆盖全成功、一项缺事实、全缺事实、
  串主体、核验不通过、冲突、时效、格式错误、旧版本/开关关闭、单/多 Goal、流式交付及引用隔离。
  前端构建及聊天 API/SSE/消息组件 57 项测试通过；本轮未重复运行全部前后端测试。
- 12:09 经项目启动器重载 API 并确认 readyz；日志 `logs/subject-fact-partial-20261014`。
  已请负责人在原登录会话重发两公司分别回答的问题，真实模型/生产资料的部分交付结果待核对。
  上述夹具不等于真实模型或用户页面验收，也不证明母公司所有资料均缺少所问事实。

#### 12:13 真实请求：路由/检索通过，Analysis 输出仍不合格

- `9a4f7e14-700a-41f0-b50b-011b5963d16d`：standalone/history_turns=0，
  enterprise_knowledge + 两个 knowledge.question_answer，两个主体；授权 full，执行/检索均调用。
  本轮没有再次命中订单能力或字符跨度错误，但单次成功不能证明分类稳定性。
- 第一个 Goal 因 `insufficient_reason` literal_error 返回 `KNOWLEDGE_SEMANTIC_RESPONSE_INVALID`；
  第二个 Goal 返回 `KNOWLEDGE_SUBJECT_CLAIM_SCOPE_MISMATCH`，故仍整体阻止事实交付。
  未记录模型原文，不猜测具体非法值，也不能把后者直接认定为错公司事实。
- 补充缺事实的完整合法 JSON 示例和逐主体 ID/名称复制要求；保留闭集校验。
  主体校验失败日志新增三个布尔值（ID 是否属于目标、完整标签是否出现、证据是否绑定），
  不记录回答原文、公司名称或凭据。主体澄清及知识分析回归再次通过。
  仍需重载后真实验证，不将本轮失败写为完成。

#### 12:20–12:26：格式通过，模型报告事实冲突，尚待核对依据

- `6a42d360-9719-45b6-8627-2408089c506f` 仍为独立新问题，历史 0 轮；两个知识 Goal，
  授权、执行与 Evidence 准入通过。第一个 Goal 为 insufficient，第二个为 refused，原因
  `KNOWLEDGE_FACT_EVIDENCE_CONFLICT`。本轮缺口原因格式合法，无主体 ID/名称校验日志。
  模型报告冲突不能单独证明资料确实冲突；当前整体拦截符合已批准边界，业务结果仍未验收。
- 原始 DOCX 检查发现：项目信息写明项目公司的法人，可研报告还写有咨询编制单位的法人。
  这是不同主体的事实。当前尚未保留本轮完整模型输入，不能据此断言它就是该次误判根因。
  已补充通用规则：事实逐条绑定陈述中的实体，不能按文档标题转移归属；冲突须属于同一主体、
  同一事实及可比较的条件/时间。不同主体或未知时间本身不构成矛盾。
- 逐主体分析诊断新增请求/主体 ID、answer_kind、闭集原因及 Evidence ID/文件 ID；
  不记录模型原文、凭据或客户正文。交付提示区分一致性核验不通过与所要求时间未获证明。
  主体澄清与知识语义分析 76 项回归通过，ruff 通过。12:26 API 重载就绪，
  日志 `logs/subject-fact-conflict-20261014`；已请求同一输入真实重测，结果待记录。

#### 12:28–12:29：分别回答路径真实交付通过

- `66652dd8-c829-4c62-be77-32329e1b8a2a`：standalone/history_turns=0；两个知识 Goal、两个主体，
  授权 full，执行/检索/Evidence 准入成功。主体 s1 为 insufficient/missing_fact，s2 为 direct_answer，
  随后独立语义核验通过；结果分别为 insufficient 与 verified。
- QueryLog 为 `route=doc`、`query_type=multi_goal`、`refused=false`、
  `GOAL_DELIVERY_PARTIAL`。chat_messages 为 complete/error_code=null，文本以“部分完成”说明范围。
  第一部分仅说明母公司事实缺口，无姓名或借用引用；第二部分给出子公司所引文档中的法人记录，
  并明确“业务日期未审核，仅描述文档内容，不代表当前状态”。
- 仅一个 CitationItem，指向《项目信息.docx》/`e3f2b7844593441d90fd2645b5890e21`/`b0`，
  preview_text 与此前原始文件核对的子公司陈述一致；母公司没有借用该姓名。本记录不将该文档记录
  扩展成当前任职证明，也不宣称已排查母公司所有可用资料。
- 同一输入在规则补充后成功，但上轮未保存完整模型输入，不能宣称已穷尽证明前一次冲突误判机制，
  也不能凭单次通过宣称模型长期稳定。真实服务器交付已验证；页面确认和修正后完整澄清续答链待最后核对。

#### 12:31–12:32：原问题 → 手动补充主体 → 原目标回答通过

- `8752bbb9-ef39-4380-9e2f-6d0516d45675` 为原歧义问题，经执行与 Evidence 返回
  `SUBJECT_CLARIFICATION_REQUIRED`。可靠候选 0 个，因此仅请求补全名称；未编造公司选项。
  生成 `pending:44aa4bc97d4877fdb710467926cf1b93`，原 Goal 为 `goal:db4812b4c33cbd87a664434b`。
- 用户仅输入完整公司名称后，`bcdadace-dee7-4ad3-b041-6ae53c7025ee` 分类 subject，
  选择 pending_subject/history_turns=0，恢复同一 pending 与同一 Goal、subject_count=1。
  再次执行/检索/准入成功，逐主体 direct_answer，经独立核验后为 verified，交付 `GOAL_DELIVERY_READY`。
- 负责人回贴页面结果确认原“法人是谁”目标保留，并显示子公司文档记录及业务日期未审核限制，
  未把补充名称当作新的公司介绍。引用仍指向《项目信息.docx》；完整澄清续答真实链验收通过。
- 本轮实际验收覆盖手动名称续答与明确多主体分别回答；具体选项点击/都看一下、权限变更、
  重复/过期/跨会话、全部事实缺项、恶意串主体、冲突/时效拒绝及开关关闭由独立夹具/回归覆盖，
  未在生产资料上逐项重放。实际语料没有可靠选项，不能把夹具选项验证说成生产页面点击验收。
