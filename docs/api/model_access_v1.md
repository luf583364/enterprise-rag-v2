# Model Access v1（候选合同）

2026-11-04 推理等级补充：模型草稿/发布条目增加可选 `reasoning_effort: none|low|high|max|null`，null 保留原策略。服务端按供应商与精确型号校验；目录及回答模型选项返回 `reasoning_levels`，回答模型选项同时返回已发布默认值。当前支持 DeepSeek flash/v4-pro 四档、GLM-5.3 / GLM-5.4 三档（无 none）。修改默认值递增模型修订，仍须按原流程发布。

`ChatRequest.reasoning_effort` 同为可选字段，仅覆盖该请求当前回答模型；null 使用模型发布默认值。该字段属于原任务语义绑定，恢复不可更换。其他用途不继承聊天覆盖。受控工具消息增加有长度限制、仅 assistant 可携带的 `reasoning_content`；仅显式启用推理的模型响应保留该字段以续接工具调用，不向用户答案、SSE 或普通历史暴露。原来源授权及上下文/输出/超时预算保持。实现与验收见[推理等级报告](../reports/reasoning-selection-20261104/report.md)。

2026-10-16 展示补充：`availability.methods[].answer_model_options[]` 增加可选的
`provider_key`、`provider_display_name`（连接展示名）、`logo_asset_id`。只投影现有已发布、
当前账号和回答方式可用的聊天模型；不改变候选范围、用途分配或资料外发授权。
`GET /api/model-access/v1/chat-logo-assets/{asset_id}` 供已认证普通用户读取当前可用候选引用的
图标，复用 availability 的身份、权限、功能开关、发布/停用检查；草稿、无关资源及其他
数据域资源返回 404。资源仍按 workspace/data-profile 隔离，响应 `private, no-store`、
`nosniff`。管理图标读取仍要求 `model_access.read`。本次不改变 SSE 契约。

设置页按 PC 展示紧凑默认模型行、可搜索厂商列表和内联连接编辑，查看场景只切换视图；保存草稿、保存后测试、发布、
冲突保护和回退沿用原控制面。聊天选择只影响后续发送，不据当前选择补写历史模型归属。

2026-11-02 默认模型保存修复：设置页选择默认对话模型后，自动通过既有版本化草稿接口保存，
刷新后从草稿恢复；保存失败保留输入并明确提示未保存，支持重试。默认模型行就近显示待发布状态及发布入口，
发布仍复用既有权限、验证、探针和版本冲突检查，成功发布后新会话生效。专用用途覆盖、分析规划独立分配及其它网络模式保持原规则。
负责人同日明确：默认回答模型变更发布或回退后，当前打开的会话也切换到该默认模型。
前端刷新 availability，再通过既有会话 network-binding 更新接口同步实际模型；名称、图标及下一次发送均读取该绑定。
在途回答完成后再同步；同步失败明确提示并保留原绑定和草稿，不伪装图标已切换，也不自动重发历史请求。

2026-10-26 Kimi 接入修订：经[官方目录接口](https://platform.kimi.com/docs/api/list-models)核对，
`moonshot` 复用既有 `openai_compatible` 的鉴权目录读取；中国站已登记接收方时请求
`https://api.moonshot.cn/v1/models`。目录发现不赋予模型能力、用途或资料外发许可，不预填未经验证的容量。
地址仍由部署清单批准，前端只识别该清单内的官方 origin；未知代理保持手动选择。

2026-10-16 目录补充：DeepSeek、通义千问/百炼、豆包/火山方舟、Kimi/Moonshot、MiniMax、
硅基流动、Gemini、OpenRouter 登记为既有 `openai_compatible` 的兼容服务商；没有新增原生
协议、候选型号、能力声明、地址或账号授权。`ProviderDescriptorV1` 的字符串 key 扩展不改变
REST/SSE 字段。实际目的地仍须部署允许，保存、测试和发布继续校验原权限与版本；来源及验证
范围见 [PC 目录实施记录](../plans/2026-10-16-model-provider-directory.md)。

状态：`ACCEPTED_FOR_IMPLEMENTATION`，2026-09-14。用户已确认按建议开始实施，
本文是 DTO、迁移与接线依据；各接口的实现和运行验证状态另行记录，不以合同批准替代验收。
依据：[操作手册](../plans/2026-09-14-model-access-network-modes.md)、
[ADR](../decisions/2026-09-14-model-access-network-policy-v1.md)、
[网络合同](network_policy_v1.md)。不重新审批手册已经授权的供应商密钥加密存储例外。

## 1. 所有权与共同规则

- 合同标识 `model-access.v1`，管理 API 前缀 `/api/model-access/v1`。接入中心属于横向配置控制面，
  复用现有认证、权限、SecretProvider、持久化和模型工厂；不增加编排链。
- 所有路由要求有效交互式登录会话；身份、工作区、runtime data profile 由服务端决定。
  不能提交 `actor_id`、`workspace_id` 或 capability 来提权。跨工作区对象统一 404。
- 在现有代码权限目录注册 `model_access.read`、`model_access.manage`、`model_access.publish`，
  分别控制读取、草稿/测试/凭据管理、发布/停用/回退；发布还要求读取和管理权限。
  沿用现有 RoleCapability 分配机制，不新增管理角色或默认授予所有 admin。
- 管理权限不包含 `network.external_model.use`、`network.web_search.use` 或
  `network.egress_grant.manage`；测试和刷新发生公网访问时也需要相应使用权限。
- JSON DTO 拒绝未知字段；写入敏感字段为 write-only。每次调用记录 request_id、trace_id、
  服务端 actor/workspace/profile、操作、对象及版本、结果码，不记录凭据或供应商原始错误。
- ID 为不透明服务端字符串，时间为带时区 UTC ISO 8601；revision 为递增正整数。
  列表分页 `cursor?`、`limit=50`（1..100），返回 `items,next_cursor`。

## 2. 最小数据模型

以下均为候选 DTO 字段；`?` 表示可选，`null` 表示尚未获知，不能作为已验证能力。

| DTO | 必要字段与约束 |
|---|---|
| `ProviderDescriptorV1` | `provider_key,display_name,logo_asset_id?,adapter_ids,catalog_discovery`；discovery=`unsupported/public/authenticated`，由适配器声明，不由用户猜测 |
| `ConnectionDraftV1` | `connection_id,revision,display_name,provider_key,adapter_id,service_kind,base_url,destination_id,destination_revision,logo_asset_id?,credential_configured,credential_source,state,updated_at` |
| `ConnectionInputV1` | `display_name` 1..80 字符、`provider_key`、`adapter_id`、`service_kind=model/search`、`base_url` 最长 2048、`destination_id,destination_revision`、`logo_asset_id?`；接收方与网络类别由部署目的地记录解析，不能由名称或 IP 类型推定 |
| `CredentialInputV1` | 判别联合：`{action:retain}`、`{action:replace,value:<write-only>}`、`{action:remove}`；新建不可 retain，不把空值/掩码当新密钥；remove 后需要凭据的连接不可测试通过/发布 |
| `ModelEntryV1` | `model_entry_id,revision,connection_id,model_id,display_name,recorded_version?,model_kind,capabilities,metadata_provenance,catalog_presence,validation_state`；实际 model_id 1..256 字符，和显示名称分开 |
| `ModelCapabilitiesV1` | `context_tokens?,max_output_tokens?,streaming?,vision?,structured_output?,tool_calls?,embedding_dimensions?,embedding_space_id?`；token/维度为正整数，布尔未知为 null |
| `MetadataProvenanceV1` | `source=builtin/official/admin_confirmed,source_ref?,confirmed_by?,confirmed_at,catalog_version?`；管理员确认值须记录服务端 actor，官方引用仅作文本展示，不自动抓取任意 URL |
| `CatalogEntryV1` | `provider_key,model_id,display_name,source=builtin/discovered/manual/official,metadata?,model_kind?,metadata_source_ref?,account_listed,last_seen_at?,needs_review,model_version?,version_source?,previous_version?,previous_display_name?,documentation_unavailable?,reference_date?`；可选类型与能力依据仅用于预填；仅是候选，不自动生成用途绑定 |
| `CatalogSnapshotV1` | `catalog_version,entries,updated_at?,refresh_state=never/fresh/stale/failed/unsupported,last_success_at?,error_code?`；失败保留最后成功条目 |
| `DestinationSummaryV1` | `destination_id,destination_revision,display_name,network_mode,base_url`；只公开管理员配置需要的摘要，不返回允许 IP 段、凭据或其他部署细节 |
| `PurposeBindingV1` | `purpose_id,network_mode=intranet/connected,model_entry_id,model_revision,timeout_seconds,max_output_tokens?,required_capabilities`；绑定只能引用同一发布快照内型号 |
| `SearchServiceConfigV1` | `connection_id,connection_revision,adapter_id,timeout_seconds,max_results,max_page_bytes,max_total_bytes,max_pages`；独立 search 连接和凭据，不混入聊天模型下拉框 |
| `ModelAccessDraftV1` | `draft_id,revision,base_release_id?,connections,models,purpose_bindings,search_service?,validation_state,updated_at`；一个工作区的编辑草稿，保存不生效 |
| `ModelAccessReleaseV1` | `release_id,created_at,created_by,source_draft_revision,previous_release_id?,connections,models,purpose_bindings,search_service?,change_reason`；快照不可变，API 仅返回脱敏投影 |
| `ModelAccessStateV1` | `active_release_id?,activation_revision,disabled_connection_ids,last_activation_at?`；和历史发布快照分开，停用检查适用于在途任务 |

Connection 的 `credential_source=none/encrypted/env_compat`；环境凭据只读，不能借客户端字符串
指定任意环境变量。内部快照只保存不透明 credential reference/revision，绝不保存明文、nonce、
密文或可推导密钥的摘要。`state=draft/validation_failed/ready/disabled`，是否“已发布”由
active release 引用决定；最后一次测试通过和配置发布都不能代替 availability 的运行可用状态。

供应商密钥是 write-only 字段：浏览器只在连接抽屉组件内临时持有输入值，合法提交、关闭抽屉、
组件卸载或身份退出时清空；不得进入 Pinia、localStorage、sessionStorage、URL、日志或错误正文。
读取草稿和发布版本只返回 `credential_configured` 与 `credential_source` 状态，不返回掩码密钥、
凭据引用或凭据 revision。旧 `X-API-Key` 是部署认证兼容缝，不是供应商凭据；模型接入 API 只接受
交互式登录会话，不能从该兼容缝读取或填充供应商密钥。

`model_kind=chat/embedding/rerank/ocr`。第一批模型适配器候选 ID 为 `glm`、`ollama`、
`openai_compatible`；现有客户端不支持的能力仍不可用。兼容对话协议不等于支持发现、OCR、
Embedding 或工具调用。搜索按用户最新要求优先验证本机浏览器和免费引擎；`brave_search` 仅为早期候选标识，不是首版默认或已实现能力。真实搜索协议验证完成前不进入运行支持列表。

内置 Logo 和上传 Logo 使用本地资源 ID；禁止远程图片 URL。新增上传端点只接收 PNG/JPEG/WebP，
上限 256 KiB、边长 1024，解码后服务端重编码并剥离元数据；不接收 SVG/HTML。

## 3. 用途与能力兼容

用途 ID 对应现有调用点，UI 可合并展示说明，但不能漏掉实际调用：

| purpose_id | 现有挂接位置 / 类型 |
|---|---|
| `answer` | `build_llm_generator`，chat |
| `question_decompose` | `build_question_decomposer`，chat |
| `query_rewrite` | `build_query_rewriter`，chat；已发布 `structured_output=true` 时使用 JSON 协议完成历史依赖判断、主体回复分类和改写，未知/false 保持文本兼容；不新增用途准入要求 |
| `conversation_title` | `build_conversation_title_generator`，chat |
| `query_understanding` | `build_semantic_understander`，chat + structured_output |
| `workspace_intent` | `build_workspace_intent_fallback`，chat |
| `attachment_analysis` | `build_attachment_semantic_completion`，chat |
| `knowledge_analysis` | `build_knowledge_semantic_completion`，chat |
| `knowledge_base_rerank` | 保留的非主线适配器，chat + structured_output；当前 Profile 语义选库直接使用冻结 Embedding 索引排名，不要求发布此用途 |
| `knowledge_base_profile` | `build_knowledge_base_profile_generator`，chat + structured_output |
| `document_rerank` | 现有文档 CrossEncoder 接缝，rerank，与知识库重排分开 |
| `embedding` | 现有向量化接口，embedding，必须绑定 embedding space 与索引 release |
| `ocr` | 现有 OCR 接缝，ocr；按适配器已验证格式处理页面 |

外发用途另含 `web_search`，只绑定 `SearchServiceConfigV1`，不进入模型用途下拉框；
模型用途许可不能代替搜索许可。管理探针/目录/健康操作使用网络合同 §4 的管理上下文，不伪造业务用途。

具体入口必须满足代码合同与表中下限的全部必需能力，不能靠勾选 UI 支持声明绕过验证。
内网 / 联网分别绑定；联网绑定也可选择已批准的内部服务。回答方式 `intranet/cloud/web_search`
和服务器上下文见网络合同，普通用户不提交用途或 model_id。

发布前检查所有已开启调用点有兼容绑定；不要求部署一个当前未使用的 OCR/内网模型。
当前云端测试部署可只发布 connected 绑定，intranet 明确不可用；不能把转发云端的后端标为内网。

「用途分配」按模式和用途显示发布校验问题。如果误改了向量化，点击「恢复已发布的向量化分配」会将两个模式的向量用途恢复到当前生效版本，在草稿中保留其他用途的修改。管理员仍需显式保存并发布。知识库确认发布时显示实际选用的活动向量模型和网络模式；模型草稿不会改变已建索引。
聊天模型缺少已确认 context_tokens/max_output_tokens 时不得启用依赖预算的用途；连接测试
不推导容量。预算复用 `domain/tokens/budget.py`，取模型、用途、任务上限交集并预留安全/输出空间。
容量不足返回错误，不截掉正文冒充全文分析。Embedding 变更需要重建并发布兼容索引，不自动迁移。

## 4. API 与写入语义

以下路径均相对于 `/api/model-access/v1`。read/manage/publish 使用第 1 节 capability。
管理请求 body 含 `schema_version: model-access.v1`；PUT/PATCH 带 `expected_revision`。

| 方法 / 路径 | 权限 | 请求 → 响应 |
|---|---|---|
| GET `/availability?session_id=...` | 登录用户原用途权限 | → 网络合同 §7 的可用性；只返回该用户可见接收方与型号摘要，不要求模型管理 read 权限 |
| GET `/providers` | read | → `ProviderDescriptorV1[]`（仅实际登记适配器） |
| GET `/destinations` | read | → `DestinationSummaryV1[]`；返回部署已批准且经过脱敏的接收方摘要，页面不能自行增加任意地址 |
| GET `/catalog?provider_key=...&connection_id=...` | read | 可无连接浏览内置目录；不触网 → `CatalogSnapshotV1` |
| POST `/catalog/refresh` | manage + 对应网络使用权限 | `{connection_id?,connection_revision?,connection_input?,credential?,expected_catalog_version?}` → `CatalogSnapshotV1`；saved/unsaved 两种输入互斥 |
| GET `/environment` | read | → `EnvironmentModelConfigurationV1`，只读同步环境对话模型；见下方补充合同 |
| GET `/draft` | read | → `ModelAccessDraftV1`，尚无草稿时返回空集合 |
| PUT `/draft` | manage | `ModelAccessDraftWriteV1` → 新 revision 草稿及服务端分配的连接/型号 ID；敏感字段使用 CredentialInputV1 |
| POST `/connection-tests` | manage + 对应网络使用权限 | saved/unsaved 连接输入、credential、`model_id?`、`purpose_id?` → `ConnectionTestResultV1`；固定合成探针，不接收任意 prompt/文件/URL |
| POST `/draft/validate` | manage | `{expected_revision}` → `DraftValidationResultV1`；无新业务数据外发，不代替连接测试 |
| POST `/releases` | publish | `{expected_draft_revision,expected_activation_revision,change_reason}` → `ModelAccessReleaseV1` + 新 state；原子校验、保存不可变版本并设为当前发布版本 |
| POST `/embedding-snapshots/freeze` | publish | `{expected_draft_revision,network_mode,change_reason}` → `FrozenEmbeddingSnapshotV1`；固定已验证配置，不改变活动索引 |
| POST `/embedding-snapshots/activate` | publish + 每个目标的知识库管理权限 | `{snapshot_id,network_mode,targets,expected_activation_revision,change_reason}` → release + state；所有目标验证通过后才原子切换 |
| GET `/releases`、GET `/releases/{id}` | read | 分页历史 / 脱敏快照 |
| GET `/state` | read | → `ModelAccessStateV1` |
| POST `/rollback` | publish | `{target_release_id,expected_activation_revision,change_reason}` → 新 release + state；校验后复制目标内容，不修改旧快照 |
| POST `/connections/{id}/disable` | publish | `{expected_activation_revision,reason}` → state；立即阻止后续实际调用，包含已固定旧版本任务 |
| POST `/connections/{id}/restore` | publish | `{expected_activation_revision,reason}` → state；复核目的地、凭据、测试及许可后恢复，无隐式切换版本 |
| POST `/logo-assets` | manage | 受限 multipart → `{logo_asset_id}`，凭据不能出现在 multipart |

`ModelAccessDraftWriteV1={schema_version,expected_revision,connections,purpose_bindings,search_service?}`。
每个 connections 项为 `{connection_id?,input:ConnectionInputV1,credential:CredentialInputV1,
models:[ModelEntryWriteV1]}`；型号写入为 `{model_entry_id?,model_id,display_name,recorded_version?,model_kind,
capabilities,metadata_provenance}`。省略 ID 时服务端分配，提供 ID 时校验本工作区草稿归属；
服务端生成状态、revision、审批人和时间，不能从读 DTO 复制为权威。PUT 为草稿完整替换，
只移除草稿中未再出现的项；不删除历史快照或凭据。首次可保存连接及嵌套型号取得 ID，再保存用途绑定，
从而不要求客户端创造持久化 ID。绑定写入只含 `purpose_id,network_mode,model_entry_id,
timeout_seconds,max_output_tokens?`，必需能力由服务端用途定义读取，model_revision 由服务端绑定。
搜索写入省略只读 connection_revision，由服务端解析；模型元数据写入只接受来源种类、引用和能力值，
confirmed_by/confirmed_at 由服务端生成，内置/官方目录元数据也不能由客户端伪称已验证。

`ConnectionTestResultV1={test_id,status:passed/failed,checked_at,expires_at,connection_fingerprint,
model_id?,purpose_id?,latency_ms?,error_code?}`。fingerprint 为不透明服务端匹配标识，不暴露凭据摘要。
测试成功绑定实际连接地址、适配器、凭据版本、型号和受测能力；配置改变后失效。未保存输入只用于
本次测试，测试记录不保存密钥；保存时服务端验证当前输入匹配记录。测试有效期候选 15 分钟，
不证明余额、长期可用性或完整模型容量。UI 可先测试再保存，保存后还须显式发布；运行可用性另行判定。

2026-11-04 探针边界澄清：上述配置匹配指列明的连接与受测能力。`purpose_id` 选择固定合成
协议（普通回答、JSON、embedding等），并不重放拟发布用途的完整参数。当前探针没有接收模型
条目的 `reasoning_effort`，其指纹也不含该默认值、用途超时或输出额度；它验证基础连接及固定
输入的响应能力，不证明某推理等级已被供应商接受，更不证明附件语义准确性。推理默认值仍经
草稿修订和显式发布进入运行；按用途执行的实际请求载荷与真实任务必须另留证，不能把基础
探针的 passed 复用为推理配置验收。固定 `{"ok":true}` 的严格布尔检查保持不变。

显式推理等级通过既有共享协议函数统一应用；省略/null 保留供应商旧默认分支。工具调用仍保留
已批准的私有推理历史续接及角色、大小、来源检查，启用 DeepSeek 推理时不允许强制工具选择。
推理默认值属于模型条目，同条目的所有用途均会读取它；仅验证某一用途时，不能把修改共享
条目默认值描述为“只改该用途”。复用既有独立模型条目与用途绑定可隔离配置，不新增用途覆盖字段。

`DraftValidationResultV1={draft_revision,status:ready/validation_failed,issues:[{code,field_path}]}`。
校验问题只含已知字段路径和脱敏码，不回显输入值。连接测试同时支持已有凭据引用和一次性新凭据，
没有读回完整密钥的路由；一次性输入提交/取消后清空，禁止浏览器持久化或埋点。

目录发现按适配器声明决定是否需要认证，不支持时返回 unsupported 和现有目录。
打开模型配置页时，有模型管理及外部模型权限的管理员会触发已登记且启用的云连接目录检查。模型卡片提示本账号列出的待添加型号，管理抽屉复用同一结果。OpenAI、GLM、DeepSeek、Moonshot、Gemini 兼容端点、硅基流动、火山方舟请求服务地址下的 `/models`；OpenRouter 请求 `/models/user`。调用始终使用目录返回的完整 ID。

使用 OpenAI 兼容协议的自定义网关也可通过已登记地址下的 `/models` 提供目录。目录接受标准 `data[]`、含 ID 的 `models[]` 和以 ID 为键的 `models` 对象。账号接口提供的容量优先。启用 `FF_V2_CLOUD_CATALOG_METADATA_V1` 后，智谱和 DeepSeek 官方连接可匿名读取各自的固定规格表。models.dev 仅补充账号已列出型号的缺失参数。`metadata_source_ref` 记录能力来源。公开请求不携带密钥、提示词或业务数据。发现不会触发推理、用途绑定或发布。

2026-12-15 目录版本核对

- 从账号目录读取可打印的 `model_version` 或 `version` 字符串（最多 120 字符，来源 `account`）。DeepSeek 官方连接缺失版本时，按完整调用 ID 对齐[官方规格表](https://api-docs.deepseek.com/zh-cn/quick_start/pricing.md)的模型版本列，来源为 `deepseek_official`。公开规格表请求每份最多 256 KiB，在既有 10 秒目录预算内执行。智谱[模型概览](https://docs.bigmodel.cn/cn/guide/start/model-overview.md)中的对话型号和 DeepSeek 官方型号可以显示为 `source=official` 候选，账号未列出时始终为 `account_listed=false, needs_review=true`。
- 同一连接修订内，对照相邻成功目录，分别记录同来源版本变化前的 `previous_version` 和名称变化前的 `previous_display_name`。官方文档读取失败时，`documentation_unavailable=true`，账号查询结果继续可用。旧官方版本仅以 `reference` 和原核对日期展示。旧快照缺失可选字段时按未知处理。
- 管理员可在草稿中显式设置 `recorded_version`，服务端核对当前连接修订的成功目录、账号列出状态及版本，过期或不匹配返回 409。旧客户端省略字段时保留同一模型的记录，更换调用 ID、接收方或凭据时清除。此记录供管理端对照，调用和发布仍沿用原有模型 ID、能力测试及发布流程。
智谱连接使用已批准的服务地址，以现有凭据请求 `GET /models`。接口返回的 ID 可直接加入候选，
未列出的内置型号继续标为待测试。GLM-5.4 的容量与能力建议来自[官方模型说明](https://docs.bigmodel.cn/cn/guide/models/glm-5.4)，
支持与 GLM-5.3 相同的 low / high / max 推理等级。
限制候选为每次 10 秒、最多 1000 条、响应 1 MiB、ID 256 字符、显示名 120 字符；超限拒绝新快照，
保留最后成功目录并标 stale。远程值为不可信文本。目录消失仅标 needs_review，不删除配置、不切换
用途、不覆盖发布预算；手动 ID 经过相同测试/兼容校验。刷新不提供任意 endpoint 后缀或请求头。

2026-10-25 名称保留修复：已声明支持 `/models` 的适配器将实际 `id` 与可选 `name`
分别映射至既有 `CatalogEntryV1.model_id/display_name`；同一 ID 的名称更新替换当前目录
条目，不当成新增型号。未提供或空名称回退 ID，不按日期、静态映射或模型回答推断版本。
非法类型、控制字符和超长名称拒绝本次快照，沿用 stale/failed 语义。Ollama 的 `name`
仍按其协议作为调用 ID。目录刷新可更新本次表单中尚未保存、仍使用上次目录名称的选项；
自定义名称和已保存/发布的配置不自动改写。此修复复用现有字段与批准地址，不新增 DTO、
抓取站点、后台轮询、模型测试或自动发布。

2026-10-25 能力预填修订：目录新增可选 `model_kind`（已有 ModelKind 枚举）和
`metadata_source_ref`（最长2048字符）；旧缓存或旧客户端可以省略，模型写入/发布合同不变。
已核对型号复用维护目录提供已知 `ModelCapabilitiesV1`、类型及带核对日期的官方资料依据。
DeepSeek `/models` 实际返回的 `context_window`、`max_output_tokens`、`input_modalities`
分别映射上下文、输出上限和图片理解，优先于文档预设；显式 null 的数值保持未知。
数值必须为正安全整数，输出小于上下文；模态必须为非空 text/image 列表。非法值拒绝新快照，
不回退为“支持”。未知型号没有依据的能力保持未知；不同供应商不复用 DeepSeek 的字段解释。

首版预设范围：DeepSeek Flash/Pro 的类型、上下文、输出、流式、JSON、工具与图片能力；
现有 GLM 文本目录的已核对容量及类型。详见维护目录的精确型号和来源，未覆盖型号不猜测。
新选模型和能力完全空白的同类型编辑草稿可以自动填入；已有非空设置（包括 false）不自动覆盖。
“应用目录建议值”显式替换当前表单的类型、能力及依据；改为未知 ID 清空旧能力。
stale/failed 目录不提供预填；编辑模式读取既有目录并按原权限获取最新目录，不执行推理探针。
目录值只写入当前表单，保存才提交原草稿接口；服务端仍按原规则记录确认人、时间与
`admin_confirmed` 来源，客户端不能将建议伪装成已验证能力。用途、任务额度、连接测试、
出网授权和显式发布门禁不变；模型最大输出不等于每次任务的输出预算。

搜索初版默认上限候选：调用 10 秒、结果 5 条（最大 10）、正文 5 页、单页 1 MiB、总计 5 MiB。
部署可收紧。搜索 connection 使用相同保存、合成测试、发布流程，独立凭据不得从聊天连接继承；
搜索配置缺失不影响已合规的 cloud 问答，但 web_search 模式不可用。

2026-09-14 用户补充后，Brave 不再作为首版默认；先验证通过本机网络使用百度等免费网页搜索。
本机 Chrome 独立临时会话用公开 Python 文档查询实测返回“百度安全验证”，未取得搜索结果；
因此尚不能认定自动浏览器适配器可用，不绕过验证码或承诺免费无限调用。搜索与回答模型继续分离，
不自动切换到免费模型。现有 `brave_search` 仅保留为合成探针原型，暂停专用运行时接线。

此前评估的 Brave Web Search 协议为：固定 HTTPS host `api.search.brave.com` 和
`GET /res/v1/web/search`，参数仅含已准入 `q` 与受限 `count`，凭据经 `X-Subscription-Token`
发送；只读取 `web.results` 的 title/url/description，不触发 rich callbacks 或其他 API。
协议依据 [Brave 官方 Web Search API](https://api-dashboard.search.brave.com/app/documentation/web-search/get-started)
（2026-09-14 核实），不是已集成或已开通。管理员仍须明确选用此接收方、批准部署目的地并配置独立凭据；
当前不设置真实地址/密钥或调用 API。搜索关键词不得进入代理/访问日志；正文抓取不转发关键词或凭据。

普通用户 `model_summary[]` 的单项为 `{purpose_id,display_name,model_id,model_kind}`；仅显示
其回答方式实际使用的型号，不包含管理 URL、凭据引用或其他工作区模型。可用性版本/默认模式/
接收方展示和会话绑定沿用网络合同 §7，发送时重新核验。`destination_id+destination_revision`
共同绑定接收主体、规范 origin、协议及部署 allowlist；不另建 recipient_id 授权维度。

## 5. 发布一致性、凭据与回退

1. 草稿 revision 与 activation_revision 双重 CAS；冲突返回 409，不覆盖他人修改。相同 revision
   重试不能再次发布；返回冲突后客户端重新读取 state，核对实际结果。校验失败保留旧 active release。
   回退先核对 activation_revision，再重探历史快照。若修订在探测期间变化，提交时的 CAS 仍返回 409。
2. 配置快照、active pointer、审计写入同一持久化事务。每个进程在请求开始从同一权威状态读取 release，
   不依赖进程内可变默认值。现有工厂按 `(release_id,purpose_id,network_mode)` 解析客户端；无需重建整个 container。
3. 请求和后台任务固定 release、model revision、credential revision、预算、模式、上下文及来源；
   重试/恢复不改用新默认值。每次真正调用前仍检查当前授权、撤销、连接停用和目的地策略；固定版本不是永久授权。
4. 凭据轮换生成新的加密记录/revision，发布后只影响新请求；旧任务在旧凭据仍有效时继续，否则明确失败。
   紧急撤销通过停用连接立即阻断；不自动改用另一凭据/提供商。旧引用被任务/发布使用期间不得物理删除。
5. 主密钥缺失或解密失败返回 `MODEL_SECRET_UNAVAILABLE`；不降级为明文或猜测环境变量。
   备份恢复必须匹配独立保管的主密钥和 key_id，通过合成验证后才恢复服务。回退不能恢复已撤销凭据/许可。
6. 新建表使用 Alembic revision（编号以实施时 head 为准）。不迁移或重写现有环境凭据；仅建立只读
   `env_compat` 引用。配置页不得显示环境变量原值；发布不等于为旧业务资料授权外发。

## 6. 错误与验证证据

文档重排通过现有 Execution `Reranker` 接缝使用 `document_rerank` 发布绑定。专用
`jina_rerank` 协议发送 `POST <base_url>/rerank`，完整输入为 model/query/documents、
top_n=候选数及 return_documents=false；服务端只接收一一对应的 index 和有限的
relevance_score（0–1）。排序保留原 EvidenceItem 的正文、来源版本及引用身份，供应商
返回的 document 内容不进入证据。接口依据 [Jina 官方协议](https://jina.ai/)，兼容服务
可通过 custom 配置；不新增默认目的地、真实凭据或自动选择供应商。

文档重排发布要求专用协议、管理员确认的 context_tokens、与此用途对应的有效合成探针；
聊天探针不能替代重排探针。实际发送前按完整 JSON 校验容量、字节、固定任务期限和每个
候选来源的许可；缺失来源、撤销、超时、不完整响应均拒绝，不删候选、截断或换模型。
运行接线由 `FF_V2_NETWORK_MODES_V1` 及既有 retrieval.reranker.enabled/shadow 控制。
关闭网络模式时沿用现有本地 CrossEncoder 工厂，本地加载显式禁止远程下载和远程代码。
此用途的隔离通过不代表其他用途或整个网络模式已经可切换。

发布校验使用 `required_model_publication_purposes`。知识库语义路由开启时，`embedding` 是必需用途，缺少有效绑定禁止发布；关闭时仍可分阶段发布文字模型。首次接入或更换向量空间必须走 freeze → 按冻结快照重建索引 → activate，不能直接切换；活动版本已存在相同 Embedding 指纹时，普通文字模型变更可以继续发布。回答方式可用性使用完整 `required_model_purposes`，标题、画像、原件处理和工作区意图入口仍按各自运行边界核验。主开关、旧环境密钥或测试环境均不改变运行所需用途；缺失只阻止对应使用，仍可保存草稿。

OCR 已有 GLM `/layout_parsing` 适配与固定合成 PNG 探针，复用现有 PDF 逐页转换及版面/表格归一化。`PurposeOcrProxy` 在真实 parser 调用时读取任务固定的发布模型；新模式启动不初始化旧 OCR 模型。原文件 SHA、单页图片 SHA/字节/宽高和完整 JSON 请求体分别校验，沿用 [OCR 媒体预算合同](network_policy_v1.md)；不将 Base64 当作文本 token。OCR 可选 Pillow 缺失时返回受控能力缺失，不影响普通聊天启动。上传任务在解析前核对已记录的原始文件哈希；缺少解析模型、来源未获外发授权和账号无权限分别投影为 `ATTACHMENT_MODEL_UNAVAILABLE`、`ATTACHMENT_SOURCE_AUTHORIZATION_REQUIRED` 和 `ATTACHMENT_ACCOUNT_PERMISSION_DENIED`，文件不一致为 `ATTACHMENT_SOURCE_VERSION_CHANGED`。首传原件 HTTP、按版本许可、任务上下文持久化及 worker 读取已接线：先保存原件，再启动有固定上下文的处理任务，取消或拒绝后保留原件；实际传输受任务 deadline 和当前授权限制。发布 gate 仅放行已实现并通过固定合成 PNG 探针的 GLM `glm` OCR 连接；其他 provider/adapter 组合继续拒绝发布。已有附件 manifest hash 是抽取文本的身份，原件使用独立 `original:<attachment_ref>` 与实际 SHA，不能互相替换或悄悄改写。

Embedding 运行适配复用既有 provider port，空间指纹绑定协议、规范服务地址、实际 model ID、管理员确认的空间 ID 和维度；凭据轮换或显示名变化不更改空间。迁移 `20260914_0046` 独立保存每条向量的实际指纹，不给旧向量补造来源；`20260916_0049` 扩展文档索引 fingerprint 字段，以容纳不可变发布指纹。检索在发送 query 前核对候选记录空间；更换空间、旧记录空间未知或回退后不匹配均拒绝，需从原资料重建。

Embedding 切换使用两步管理 API：`POST /api/model-access/v1/embedding-snapshots/freeze` 按草稿 revision 冻结已探针验证的配置，但不修改 active pointer。内网模式的候选快照仅冻结已验证的内网 Embedding 绑定及对应型号和连接，可供知识库显式候选构建使用。`POST /api/model-access/v1/embedding-snapshots/activate` 必须提交冻结 snapshot、network mode、activation revision、变更原因，以及至少一个显式 `{kb_id,document_index_version_id}` 目标。激活前逐目标检查 `knowledge.release.manage`、ready 版本、artifact、fingerprint 与 snapshot 精确绑定，并继续校验活动模型配置所需用途。

沿用现有 FastAPI/`requestIdentityJson` 的错误投影 `{detail:{code,message,request_id,field_path?}}`；message 为受控中文文案，
不包含上游原始 response、URL 凭据、授权头、模型输入、堆栈或密文。

| HTTP | code | 行为 |
|---|---|---|
| 401 / 403 / 404 | `UNAUTHENTICATED` / `CAPABILITY_DENIED` / `MODEL_ACCESS_NOT_FOUND` | 不发起供应商请求 |
| 409 | `MODEL_DRAFT_CONFLICT` / `MODEL_RELEASE_CONFLICT` / `MODEL_CONFIG_IN_USE` | 重新读取；旧发布保留 |
| 422 | `MODEL_CONFIG_INVALID` / `MODEL_CAPABILITY_MISSING` / `MODEL_INDEX_INCOMPATIBLE` / `MODEL_TEST_REQUIRED` | 标字段、修正并重测 |
| 403 | `egress_destination_denied` / `egress_source_denied` / `network_permission_denied` | 来自网络合同；零外发、不可重试扩大范围 |
| 503 | `MODEL_ACCESS_DISABLED` / `MODEL_NOT_CONFIGURED` / `MODEL_SECRET_UNAVAILABLE` / `MODEL_CONNECTION_DISABLED` / `MODEL_INDEX_READINESS_UNAVAILABLE` | 明确不可用，无外部兜底 |
| 502 / 504 | `MODEL_PROVIDER_REJECTED` / `MODEL_PROVIDER_TIMEOUT` | 脱敏，不声称验证通过 |

成功返回中的运行状态也必须来自服务端；页面不能据“已保存”或 catalog listed 显示“已生效”。
网络拒绝码与 [network_policy_v1.md](network_policy_v1.md) 共用定义，不维护第二套决策。

实施验收必须覆盖：角色与工作区隔离、密钥 write-only/轮换/解密失败、无认证/有认证/无发现接口目录、
手动 ID、目录过期保留、测试失效、缺能力拒绝、并发发布/多进程读/旧任务固定版本、停用和回退、
SSRF/DNS/redirect 零调用、搜索配置独立、四主题及抽屉焦点、真实组件保存重载与敏感输入清理。
本稿只记录待实现验收要求，不声称这些测试已运行。


## 环境对话模型自动同步（2026-10-16）

`GET /api/model-access/v1/environment` 复用有效登录、`model_access.read`、当前身份重验及必需审计，属于模型管理控制面；不进入或修改五层运行主链。响应为：

- `schema_version=environment-models.v1`、`enabled`。
- `runtime_mode=compatibility/managed/test/null`：由现有网络控制开关和测试环境决定，仅表示配置选择路径，不能代替用户/会话 availability。
- `models[]`：`provider_key=glm/ollama`、`model_id`、`role=primary/fallback`、`credential_configured`。不返回 URL、密钥值、掩码、引用、摘要或内部环境变量名。

`FF_V2_MODEL_ENVIRONMENT_SYNC_V1` 默认 false；关闭时响应 `enabled=false,runtime_mode=null,models=[]`。依赖模型管理总开关、有效模型管理读取权限及已加载环境配置。GLM 主模型及可选 Ollama 备用模型和 `build_llm_generator` 共用同一供应商选择函数、默认型号；缺失主模型 Key 时不凭空展示备用模型为可用配置。第一版仅覆盖对话回答模型，不把专用 Embedding/OCR/重排型号冒充对话型号。

同步为启动配置的只读投影：每次打开页面/重新加载自动获取，修改 `.env` 或本地 YAML 后重启服务再刷新。无模型探针、凭据导入、草稿保存、发布、网络许可变更或周期任务，仅写入原有操作审计。环境配置不会混入可编辑草稿，因此重复读取不产生重复连接、不覆盖管理配置；正式发布的使用仍由原运行开关及网络授权控制。

前端读取设 5 秒超时，单独处理同步失败，保留已有管理配置和编辑操作，明确提示失败并允许重新加载；身份切换清空元数据，旧身份的异步结果不能回填。配置存在只显示“已识别/未测试”，不显示“连接成功”。回退时关闭同步开关并重启；数据库、旧模型选择及发布历史保持原行为。
## Dynamic Analysis：独立规划用途（2026-10-21 已批准）

`analysis_planning` 复用现有 PurposeBinding、结构化 complete、已发布 ModelSnapshot、目的地与网络审计。
它只产生当前一步候选，不代替 Execution 授权或 Evidence；不继承 `answer` 绑定或输入许可。
PurposeId 共 14 项，两种网络模式的三处绑定容量同步为 28；旧 release 没有规划绑定仍可运行原聊天。
接入中心提供同风格的独立用途行；默认聊天批量分配跳过该用途，包括未绑定、与 answer 同型号或不同型号的情况。
运行时缺少显式发布的规划绑定、结构化能力或可信合成来源均拒绝，不 fallback、不自动发布/激活。
用户切换回答模型不能更改此用途，也不能改变 Embedding 或索引。

规划输入是批准的服务器合成观察投影，详见 [合同建议](../decisions/2026-10-21-analysis-planning-synthetic-input-proposal.md)
及 [Execution Loop](execution_loop_v1.md)。主开关 `FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1` 默认关闭；
本机配置为 true，仍需有效模型/网络/当前查询权限与 owned session，开关不构成外发许可。

## 有界 Agent 的工具参数语法反馈（2026-11-02）

`ToolTurnRequestV1`、`ToolFunctionV1` 及既有工具历史保持严格 JSON object 校验，不允许把非法参数作为可执行调用重新提交。Published tool transport 先验证完整响应外壳、model、工具名称/id、重复/复用身份、数量、finish_reason、usage 和原输出预算，再判断参数；单个调用的 JSON 语法错误，或确认其它结构/数值策略均通过、只剩重复键错误时，可抛出 `InvalidToolArgumentsError`。该异常继承 `LLMGenerationError`，对普通 Office 调用仍为原 `MODEL_PROVIDER_REJECTED`，不在 transport 内重试。

其有界 `ToolArgumentSyntaxDiagnosticV1` 保留既有名称与字段，包含 `name`、`id`、原样 `arguments`（最多 262144 字符）、`error`（最多 200 字符，仅解析错误及位置）。2026-11-03 的真实重复键失败补齐同一恢复机制：重复键参数仍被拒绝，不采用首值/末值，不删除 null 或改写任何字段；只返回未执行的原样诊断，要求模型重生完整参数。分类检查保留全部键值对，不把选值后的对象交给工具。NaN/非有限数值、非 object、深度、权限、未知工具、并行、身份复用、截断或预算错误继续终止，包含与重复键并存的结构/数值错误；不猜修、不截断、不执行。

只有 `BoundedAgentModel` 捕获此精确异常，产生明确 `executed=false/untrusted=true` 的诊断正文和内部 `bounded_tool_arguments_invalid` 标记；有效 tool_calls 为空。原始非法文本作为不可信历史内容保留，`invalid_tool_calls` 与内部标记不作为工具字段外发。模型计数仍扣一次，原操作记录 failed/invalid_tool_arguments；用户进度只给简短错误说明，不展示参数内容。

原 create_agent 的 after_model 可据内部标记在原剩余预算内返回 model，追加固定纠错提示；不另建循环、不增加模型次数或请求期限。无预算则准确失败，已有通过核验的部分是否交付仍由原 partial 合同决定。完整历史再次经过原输入授权与预算检查，取消、期限和权限失败不能触发该反馈重试。此机制不改变 thinking/reasoning 协议配置。

### 文档标签生成

可选用途 `document_topics` 使用支持结构化输出的对话模型。管理员在模型配置中单独绑定并发布。候选文档全文制标签使用该用途的云端绑定，未配置时提示管理员配置。该绑定仅用于建库制标签，问答模型与知识库画像沿用各自用途。
