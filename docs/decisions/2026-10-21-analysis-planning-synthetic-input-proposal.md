# Batch 3：独立规划用途与可信合成输入的最小合同建议

日期：2026-10-21，Asia/Shanghai。状态：**APPROVED**。负责人已明确回复“批准最小合同提案，继续实施”。
批准的是本文受限合同与实施，不是模型自动绑定/发布/激活、真实业务外发或里程碑验收通过。

本建议承接 [Dynamic Analysis Agent V1 冻结边界](2026-10-21-dynamic-analysis-agent-v1.md)
及 [Execution Loop v1](../api/execution_loop_v1.md)。总体方向和 Batch 2 授权不等于新增
模型用途或输入来源已经获准；本文只提出这两个必要的控制面增量，不启用运行能力。

## 1. 实际问题与完成边界

里程碑 A 要求规划模型实际读取首次工具结果的安全观察，再决定下一步。
现有 `ExecutionPlannerRequestV1` 是 Execution 内部输入，不是网络外发许可。
`analysis_planning` 尚未进入模型用途枚举，网络来源也没有可信合成工具观察类型。
因此，直接复用 answer、用户文本或受验证分析汇总入口都会改变已批准的用途/来源语义。

建议只增加独立用途与一种严格受限的服务器合成输入许可，复用现有模型发布、
`ModelRequestRuntime`、`NetworkPolicyService`、受控传输及 request-scoped Artifact。
不增加模型管理系统、编排主链、数据库表、持久事件流、公共端点或第二套来源授权系统。
本批不接真实 Oracle 观察、不提前计算 Analysis 指标、不修改 Evidence/Citation/权限语义。

## 2. 已核对的代码与真实拒绝复现

以下均为当前文件的调用关系，代码存在不表示功能已启用。

| 当前事实 | 源码及入口 | 对本次增量的约束 |
| --- | --- | --- |
| PurposeId 只有现有 13 个用途，没有 planning | `apps/api/app/domain/model_access/contracts.py:31`；`packages/shared-types/src/modelAccess.ts:2` | 不能把冻结合同中的字符串当成已经可调用的模型用途 |
| 会话选择只覆盖 answer | `application/model_access_runtime.py:45` `PublishedModelSnapshot.model_binding()`；`application/model_request_runtime.py:122` `resolve()` | 复用这个边界，规划用途必须有独立的 purpose/mode/model revision 绑定 |
| 发布服务校验用途、型号、能力、目的地和测试 | `application/model_access_service.py:495` 保存用途；`:739` `validation()`；`:1027` 发布入口 | 新用途不能靠模型型号相同而继承 answer 的发布/来源权限 |
| 全局 required purposes 同时影响普通聊天可用性 | `application/model_purpose_requirements.py:67`；`api/network_policy.py:81`；`application/network_policy_service.py:176` `_method()` | 不能因为可选 planner 尚未绑定就使原有 answer/旧 release 全部不可用 |
| UI 默认聊天模型会批量分配 chat 用途 | `apps/web/src/modules/console/pages/ModelConfigPage.vue:414` `setDefaultModel()` | 加入 planning 行时必须排除它的批量继承，保留显式独立选择 |
| 网络来源类型无 synthetic | `apps/api/app/domain/network_policy/contracts.py:29` `SourceKind` | 合成标签不能自己产生来源身份或外发许可 |
| 当前汇总许可只接受 Verified Analysis、cloud/answer | `domain/network_policy/contracts.py:188`；`domain/network_policy/policy.py:110`；`application/chat_model_sources.py:314` `for_model()` | 不能将未经过 Evidence/Analysis 的执行观察冒充 analytics_summary |
| 数据库根及由其派生的历史文本仍受原禁出网规则 | `domain/network_policy/policy.py:124` 递归父来源；`:194` 拒绝 database_record | 不得改类型、漏父来源、改走 conversation_turn/public_web 绕过 |
| 受控传输在读取密钥前及实际 HTTP 前重验 | `application/model_request_runtime.py:144`、`:160`；`infrastructure/llm/model_access_generator.py:76` | 新来源仍走同一实时身份、版本、目的地、预算和强制审计门禁 |
| 原来源解析器不会接收未知合成事实 | `application/network_source_service.py:312` `source_authorizations()`，`:384` 类型白名单 | 需要显式受控服务器桥接，不能随便往 conversation_sources 中放布尔授权 |
| 现有 DataProfile 的 validation/smoke 含义不是“纯合成” | `domain/analytics/data_profile.py:24` profile/source 白名单；`application/analytics_data_profile_registry.py:72` `load()` | 不能把 LF 验收数据、SQLite 历史快照或整个 smoke profile 自动视为可外发合成数据 |

表中 `application/`、`domain/`、`infrastructure/`、`api/` 均相对于 `apps/api/app/`。

已实际执行 6 个纯本地检查，证据：
`logs/dynamic-analysis-b0-b1/analysis-planning-b3-rejection.json`。

| 复现输入/动作 | 实际结果 |
| --- | --- |
| `TypeAdapter(PurposeId).validate_python("analysis_planning")` | `literal_error` 拒绝 |
| `TypeAdapter(SourceKind).validate_python("synthetic_tool_observation")` | `literal_error` 拒绝 |
| `TypeAdapter(SourceKind).validate_python("synthetic")` | `literal_error` 拒绝 |
| 既有纯合成 policy fixture，database_record 根，正文只是测试文字 | `deny / egress_source_denied` |
| 既有 analytics_summary 精确许可，answer/cloud 正向对照 | `allow / egress_allowed` |
| 同样许可改用已有 query_understanding 用途 | `deny / egress_source_denied` |

这是现有合同的实际拒绝证据，不是动态能力通过证据。复现未调用模型、数据库或 HTTP API，
未读取凭据；JSON 只记录结果码、源码摘要与验证范围，不保存提示词、业务数据或配置内容。

## 3. 建议批准的最小合同

### 3.1 独立模型用途

将 `analysis_planning` 加入既有 `PurposeId` / `ModelPurposeId`，类型为 chat，要求已验证的
`structured_output`。首版输出受限的 `ExecutionStepProposalV1` JSON，不要求供应商原生
tool_calls，也不允许 SQL、任意代码、权限或预算由模型返回。

实际调用仍为：

`ExecutionStepPlannerV1 -> PurposeModelProxy("analysis_planning", 无 legacy fallback)`
`-> ModelRequestRuntime.resolve -> PublishedModelGenerator.complete -> 既有受控 HTTP client`。

规划器拥有自己的有界请求及候选校验；复用 complete 的 prompt/timeout/output-token 传输形状，
不把 Execution 请求导入附件 Analysis 业务合同，不调用 legacy GLM 工厂兜底。
响应格式错误、截断、超时、取消或无用途绑定必须显式失败，重试只能消耗原 Loop 预算。

用途绑定继续精确固定 mode、model entry/revision、connection/revision、credential revision、
destination/revision、release、timeout 和 output-token 上限。网络模式来自原受控上下文，
不能为了找到模型自动切换 cloud/intranet 或更换提供方。物理型号可以相同，但用途许可互不继承。

前端接入中心增加一个沿用既有样式的独立用途项；`setDefaultModel()` 明确跳过 planning，
切换聊天 answer 型号、默认聊天型号、Embedding 或 OCR 均不能给 planning 自动补绑/改绑。
不把模型选择扩大为附件分析或其他用途。本建议不选择型号，不发布或激活模型配置。

新用途只在动态能力入口检查 readiness。保留旧 release 无 planning 的合法性及普通聊天的
可用性；若调整 required-purpose helper，必须区分动态入口与全局 publication/availability，
不能将新依赖无条件加入所有 chat 所需项。配置了 planning 的发布仍执行原完整绑定校验。

### 3.2 唯一新来源及服务器许可

建议增量名：`SourceKind += "synthetic_tool_observation"`。它是服务器内部来源身份，
不是普通 Grant API 可审批的 document/attachment，也不是前端可提交的输入分类。

新增 frozen、extra-forbid 的内部 `synthetic-planning-input.v1` 与
`synthetic-planning-permit.v1`。具体字段最小集合：

| 字段/绑定 | 服务器核验来源 |
| --- | --- |
| source identity/version/content_hash | 精确可发送投影的 canonical hash；不含 SQL、原始行、物理字段或任意自由文本 |
| producer_id/version、fixture/profile descriptor ref/hash | 明确注入的可信纯合成 producer 及固定合成制品；不能依赖客户端/模型填写的 synthetic 字段或 profile 名称 |
| 原 request/actor/workspace/profile/release 和 grant/runtime lineage refs | 原 Anchor、RequestRef、ScopeGrantRef、RuntimeLineage；与当前网络上下文逐项一致 |
| 实际 ToolResultV2 ref、Observation refs 及 payload/projection hash | 在原 ArtifactResolver 解析精确 id/schema/revision/hash 后，与实际 producer 回执及原结果内容对应 |
| planner_request_hash / step_index | 精确绑定本次规划输入和已实际完成的步骤；后续调用不能提前携带未完成的观察 |
| prompt_hash | 绑定最终完整系统指令、获准目标/目录投影和合成观察构成的实际字符串；发送时重算，不只校验 Observation 文本 |
| context + PurposeDestinationBindingV1 | 精确 actor/auth-session/request/trace/session/revision/recipient hash、用途、模型发布与目的地版本 |
| authorized_until | 不晚于原 Loop deadline、当前调用 deadline 和服务器许可期限；每次发送重验 |

实施上的控制面投影沿用既有 AnalyticsSummaryInputV1 的 hash/scalar 方式：完整 producer/scenario/request/result/observation refs
先由应用 Resolver 与实际 producer 回执核验，再以整个 ref 的 canonical hash 进入网络 DTO，并保留策略需比较的中立身份/期限字段。
这避免网络合同反向导入 Execution/QueryEnvelope 引发循环，也不创建第二套 Request/Grant 权限类；不削弱上述精确身份要求。

许可由服务端从当前可解析、仍获准的实际合成制品生成；不由模型、HTTP 客户端或任意日志恢复。
producer 与合成制品描述须通过明确 DI 和原 Artifact 边界登记，无网络抓取、无数据库读取、
无全局“凡是测试环境即可信”的规则。B3 必须证明“实际结果来自该 producer”，
仅有合法结构/正确 hash 或调用者传入 expected_producer 字符串不足以建立可信身份。

可信合成投影仅可含当前已批准目录中的销售额、订单数、月维度、有限整月数值与安全状态。
不增加客户/商品/订单明细。它明确标记未经过 Evidence/Analysis，不能作为事实结论、
Evidence sufficiency 或因果判断；业务计算和最终交付仍留在原后续层。

`EgressCallV1` 增加可选的独立 synthetic-planning permit；`ModelCallSources` 增加独立
内部输入载体。NetworkPolicy 只在精确 planning 用途、可信证明、当前上下文、实际完整
prompt hash、精确接收方、未过期及所有原门禁均通过后接受该来源。
source kind 存在但无许可、多份许可、来源混入或许可字段漂移都拒绝。

第一版 planning 输入只接受获准的原目标/目录投影及上述可信合成观察。原目标若来自会话，
继续要求该实际用户回合的原 TurnAdmission 包含本用途与相同接收方上下文；不能替换来源，
也不把历史回答、附件或业务快照自动拼进规划提示词。首次无 Observation 的规划也必须有
服务器证明的合成场景描述及精确许可，不以“暂时没有结果”绕过来源校验。

### 3.3 必须原样保留的拒绝与审计

1. 真实 Oracle、LF、数据库快照及其派生汇总/状态/元数据不在本许可范围。伪造 synthetic、
   只改 source/profile 名称、混入真实根或丢失父来源必须拒绝，供应商调用数为零。
2. 不复用 answer 的 Grant、TurnAdmission、analytics_summary 许可或已记录的 allow；
   每次调用按 planning 的实际用途和接收方重验。外部模型使用权限、owned session、
   当前授权版本、发布版本、目的地禁用、token/byte/deadline 限制继续有效。
3. 许可不提升数据读取权限；查询仍走 Batch 2 编译器、原 Grant/行列策略与只读工具。
   真实业务里程碑 B 继续等待后续输入授权/可用模型条件，不随 A 或本文批准自动打开。
4. 复用 `NetworkPolicyAuditRow` 和 `record_decision()` 的原事务，追加 scope/content/destination
   哈希关联和结果码；不保存 prompt、Observation 数值、候选推理或 secret。
   审计写失败必须在供应商发送前拒绝，不新建审计表或日志后门。
5. 已解析许可在读取 secret 前和实际 HTTP 发送前都重新核验来源、权限、接收方及期限。
   旧许可、撤权、会话/目的地漂移不因在途快照而继续获准。

## 4. 最小文件及调用方范围

以下为批准后的实现范围，不表示这些文件本轮已修改。只有现有实现确实不足处新增小模块。

| 文件 | 最小职责 |
| --- | --- |
| `apps/api/app/domain/model_access/contracts.py`、`domain/model_access/catalog.py` | 独立 PurposeId、structured-purpose；三处 purpose-bindings 容量从 26 同步支持 14×2 个用途 |
| `packages/shared-types/src/modelAccess.ts` | 镜像新用途；保持既有接口和凭据边界 |
| `apps/api/app/domain/network_policy/contracts.py`、`packages/shared-types/src/networkPolicy.ts` | source、内部输入/许可、EgressCall 可选字段；既有两处 purpose 列表容量从 14 支持 15（含 web_search） |
| `apps/api/app/domain/network_policy/policy.py` `authorize_egress()` | synthetic 专用许可验证；原 database/analytics_summary/普通 Grant 语义不变 |
| `apps/api/app/application/model_request_runtime.py` `ModelCallSources` / `resolve()` | 复用精确用途、完整 prompt 及两次实际发送校验，承载新内部许可 |
| `apps/api/app/application/network_source_service.py` `source_authorizations()` | 仅接收经可信 resolver 当前复验的新来源；不扩大普通客户端 Grant API |
| `apps/api/app/application/network_policy_service.py` `authorize_call()`；`infrastructure/persistence/sqlite_network_policy_store.py` `record_decision()` | 原审计事务记录最小哈希证明；无表结构改变 |
| `apps/api/app/application/execution_planning_model_sources.py`（必要的新小桥接模块） | 将 Execution 合成制品/回执绑定为当前模型输入许可；当前 ChatModelSources 消费 Evidence，不能借其改写成 Execution 观察 |
| `apps/api/app/infrastructure/llm/dynamic_analysis_step_planner.py`（必要的新适配器） | 实现冻结 ExecutionStepPlannerV1，复用 PurposeModelProxy.complete，校验严格 JSON 及 Proposal 回绑；不装配完整 Loop |
| `apps/api/app/application/artifact_resolver.py`、`governed_sales_artifact_codecs.py` | 复用 VersionedModelArtifactCodec/RequestScopedArtifactResolver，必要时登记实际使用的有限合成证明制品；不放宽 resolve 权限 |
| `apps/api/app/application/container.py`、`api/chat_model_runtime.py`（仅实际装配所需位置） | 经已有 DI/受控上下文提供规划端口及可信源解析，不新建网络上下文或第二次 memory 读取 |
| `apps/api/app/application/model_purpose_requirements.py`（仅必要时） | 独立动态入口 readiness；全局 publication/聊天可用性保留旧行为 |
| `apps/web/src/modules/console/pages/ModelConfigPage.vue` | 独立用途行、同样式显式分配；排除默认聊天批量继承，不修改 Agent 视觉/SSE |
| `apps/api/app/core/config.py`、根 `.env` / `.env.example`、两份 application YAML | 首次装配时完整实现同一个主开关及依赖验证；本提案不改当前配置 |
| `docs/api/model_access_v1.md`、`docs/api/network_policy_v1.md`、`docs/api/execution_loop_v1.md`、本 ADR、原综合方案和 operating guide | 同步获准合同、挂接点、开关、真实/本地证据和未完成状态 |

上表缩写路径均以 `apps/api/app/` 为根；共享类型路径按其完整路径。
本次不改 SSE 事件形状；若未来确需改 SSE，须另按 AGENTS 铁律 #10 同批更新所有镜像/解析器，
不能靠本建议视为已批准。新增模块无额外依赖或新存储，生命周期限于原 Run/Request。

## 5. 单一开关、兼容和关闭

只使用已冻结 `FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1`，typed/default false。
首次真实装配时同批补齐根 `.env` 中文注释及本机意图、`.env.example=false`、
`application.local.yaml` 与 `application.example.yaml` 审计镜像和实质入口守卫。
不开第二个 planning/synthetic 开关，开关不能代替任何授权或许可。

依赖：原 model_access/network_modes、明确发布的 planning 绑定、原有效网络上下文、
可信纯合成 producer/制品、Artifact 精确解析、原查询编译及预算。
无依赖时动态入口明确 unavailable/denied，不把请求静默交给 answer 或 legacy。
主开关关闭时保留原工作路径；明确要求动态执行的请求返回已说明的不可用结果。
关闭并重启开发 API 后不再启动新的规划调用；已在途调用仍遵守原取消/deadline/撤权门禁。
不删除数据、模型发布、制品或审计，不清理其他窗口改动，不改变 Embedding/索引绑定。

## 6. 最小验证与验收标准

1. 合同：独立 purpose/source/permit 的正向及严格拒绝；旧 release 缺 planning 仍可读/可用；
   capacities、Python/TS 镜像、配置默认关闭及四处配置集合一致。
2. 用途隔离：会话 answer 切换、UI 默认聊天批量分配不影响 planning；无绑定/错误模式/型号能力
   不足/已停用/版本变更均零供应商调用；Embedding fingerprint 和索引 binding 不变。
3. 来源：可信 producer + 精确合成结果允许；客户端 synthetic、自报 profile、错误/过期 Artifact、
   错 actor/request/step/destination/prompt/hash、真实/混合根、未准用户回合全部拒绝。
4. 传输：完整 prompt 不截断；原 token/byte/deadline/Loop 预算取更严值；撤权发生在 secret 前或
   HTTP 前均禁止发送；无网络绕行、无 legacy fallback、无隐式 retry，审计失败停止。
5. 回归：复用 `test_model_access_runtime.py` 的 answer-only 选择隔离、
   `test_model_access_generator.py` 的纯 `adapter()` / `FakeClient` / `full_reply()`、
   `test_network_policy.py` 的纯 `state()` / `evaluate()`；需要临时存储的
   `test_model_request_runtime.py` / `test_network_mode_context.py` 只用测试自己的临时 SQLite，
   不访问本机业务库；前端在 `ModelConfigPage.test.ts` 验证显式规划绑定保持。
6. 真实验收分开记账：B3 本地/替身测试只证明适配器及门禁；里程碑 A 还须后续完整 Loop 的
   真实获准模型两次不同合成首次结果导致不同实际下一步。没有模型配置/登录/输入许可时准确
   标记阻塞。不得把当前 6 个拒绝复现、替身 JSON 或漂亮 UI 计为真实动态能力通过。

本建议未运行上述新增功能测试，因为尚未获准实现。现有拒绝复现证据不修改任何冻结评测。

## 7. 当前环境事实与待批准事项

仅白名单读取了非敏感开关：根 `.env` 中 `FF_V2_MODEL_ACCESS_V1=true`、
`FF_V2_NETWORK_MODES_V1=true`、`FF_V2_ANALYTICS_SUMMARY_EGRESS_V1=false`，
动态主开关尚未配置；SMOKE_USERNAME/SMOKE_PASSWORD 均有配置（未输出其值）。
这不证明凭据可登录，也不证明真实规划模型可用。

既有 `logs/adaptive-analysis-browser/availability.json`（本机时间 2026-10-21 11:02）
只记录 intranet 不可用、cloud/web_search 可用且各 1 个模型的历史状态；它没有 planning
绑定证据。本次没有读取模型数据库、调用 availability API、测试连接或调用模型。

**请求批准的具体范围：** 上述独立 `analysis_planning` 用途、可信纯合成工具观察来源及精确
服务器许可、同一网络/发布控制面的最小适配、单一主开关及必要测试/文档。该批准只覆盖
合成输入里程碑 A 的实施条件，不允许真实业务值或元数据外发、不自动发布/激活模型、
不扩大 answer 用途、不修改 Embedding/索引、不视为生产发布授权。

批准后仍需现有接入中心中明确的 planning 用途发布绑定及当前有效网络权限；缺失时继续
本地独立验证并标记真实验收受阻。负责人对具体物理模型/目的地的配置通过原管理与发布流程，
不能由程序从 answer 复制或在启动时自动选择。合同范围已批准，现按同一综合方案连续实施，其他业务/发布门禁不变。
