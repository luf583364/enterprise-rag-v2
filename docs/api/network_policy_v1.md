# Network policy v1 — 实施合同

2026-10-20 负责人批准的增量：`analytics_summary` 为独立的受控月度汇总来源。
`database_record` 外发规则保持拒绝。普通 Grant API 仍只允许 document / attachment；
客户端不能提交汇总许可，也不能通过历史对话继承本次许可。

`analytics-summary-input.v1`：source、snapshot_hash、scope_grant_hash、runtime_lineage_hash、
query_envelope_hash、prompt_hash、单个 metric_ids/source_ids 和 authorized_until。
source.version 必须等于 snapshot_hash，source.content_hash 为精确白名单汇总投影摘要。
`analytics-summary-permit.v1` 将该输入绑定原 ResolvedNetworkContextV1 和精确
PurposeDestinationBindingV1，只允许当前 cloud / answer。
`EgressCallV1.analytics_summary` 可选；无许可、过期、正文哈希变化、跨请求或目的地漂移均拒绝。

投影范围为已验证的单指标销售月度汇总、期间、单位、计算与限制，不含明细、客户信息或 SQL。
服务端逐次复核完整快照、本次 QueryEnvelope 哈希、原查询权限及当前源绑定版本。
两次解读调用共享原 Analysis 预算，无重试。使用新开关
`FF_V2_ANALYTICS_SUMMARY_EGRESS_V1`（默认 false），关闭并重启恢复原禁止外发策略。
原 SSE 不变。共享类型见 networkPolicy.ts，决策见
[月度解读 ADR](../decisions/2026-10-20-monthly-chat-explanation.md)。

审计复用原 NetworkPolicyAuditRow，无表结构变更。在原 egress_decision 事务内追加
analytics_summary_scope / analytics_summary_content / analytics_summary_destination，
object_id 以 SHA256(call_id) 关联快照、原授权、投影、提示词或目的地哈希，不存正文。
审计失败回滚该事务并禁止发送。历史汇总回答保留在会话中供用户阅读，但不会作为后续模型输入重放；
后续问题仍可用既有用户提问恢复意图，数据须重新查询并授权。

2026-10-20 普通受控分析兼容补充：原始 `QueryEnvelopeV3` 通过精确 codec 进入现有
`GovernedAnalyticsExecutionInputV2` / `AgentRunStateV4`，完整 network context 参与 canonical hash，
不得伪装为 V1。旧 StateV3、QueryEnvelopeV2 的历史报告范围和外发策略不扩大；字段及 SSE 格式不变，
shared-types 的通用版本引用无需改形状。见[兼容修复决策](../decisions/2026-10-20-inline-analytics-network-v3-compatibility.md)。

状态：`ACCEPTED_FOR_IMPLEMENTATION`，2026-09-14。用户已确认按建议开始实施。产品边界沿用[已确认手册](../plans/2026-09-14-model-access-network-modes.md)，连接及发布结构见 [model_access_v1](model_access_v1.md)。批准不代表运行能力已实现、启用或验收。

2026-09-14 补充：用户倾向通过本机网络使用百度等免费搜索网页，不再采用 Brave 作为首版默认。先验证本机浏览器读取可行性；具体适配方式尚未定稿，以下来源、许可、证据与引用边界仍适用。免费模型是否提供可调用的搜索接口须单独验证，不因选择搜索而自动更换模型或接收方。

## 1. 最小接线与权限

复用 `EffectiveCapabilityService`、现有资源授权、`QueryEnvelopeService`、`SessionMessageService`、模型工厂与 Execution 注册表。网络约束属于控制面，不新增编排器、记忆库或独立搜索回答链。控制面把不可变调用上下文传到基础设施；Analysis 不查询授权数据库。

| 新增正式 Capability | 含义 |
| --- | --- |
| `network.external_model.use` | 使用获准外部模型，仍须原用途权限、资料许可 |
| `network.web_search.use` | 使用公开搜索，不能据此调用外部模型或外发内部资料 |
| `network.egress_grant.manage` | 独立外发审批权；不能由模型管理权限推导 |

沿用角色分配和当前授权版本检查，不建立第二套角色表。迁移只注册能力，不自动授予旧账号。平台管理员和资源超级管理员均不因此自动获得外发许可。管理端要求交互登录；部署 API Key 不能新增许可。

| `answer_method` | 模型边界 | 互联网搜索 | 可用条件 |
| --- | --- | --- | --- |
| `intranet` | 本轮所需模型及辅助服务全部为已批准内网目的地 | 禁止 | 本地独立回答能力及用途依赖均可用 |
| `cloud` | 允许管理员分配的外部模型 | 禁止 | 外部模型使用权、已发布绑定及逐次资料许可 |
| `web_search` | 使用管理员分配且符合约束的模型 | 开启 | 搜索使用权及已发布搜索服务；若模型在外部，另需外部模型使用权 |

当前云端测试部署仅对满足条件的用户默认选择 `cloud`；没有内网模型时显示“未配置内网模型”，搜索未配置时显示“未配置搜索服务”。不把后端代理地址视为模型在内网的证据。

## 2. 客户端偏好与现有入口兼容

当前真实 HTTP 入口为 `/api/chat` 的 `ChatRequest`，由 legacy adapter 转为 `ChatIngressRequest`。现有 `chat-ingress.v2` / `query-envelope.v2` 已承载历史 AnalysisOutput 引用，保留原义。

新增模式使用 `chat-ingress.v3` / `query-envelope.v3`。HTTP 仍复用 `/api/chat`，在其版本化适配分支接受以下新增字段，原有 message/session/resource/delivery/correlation/revision 字段保持原语义：

| 字段 | 类型 | 语义 |
| --- | --- | --- |
| `network_contract_version` | 字面量 `network-policy.v1` | 必须与下面两个字段同时出现 |
| `answer_method` | `intranet / cloud / web_search` | 偏好，不能赋权 |
| `expected_network_binding_revision` | 非负整数 | 必须等于服务端当前会话网络绑定版本 |

发送显式模式偏好时，字段缺失或为 null 返回 `409 network_context_required`，网络模式或 QueryEnvelope 未启用返回 `503 network_modes_unavailable`。有界聊天在登记任务前执行相同校验。已登记任务执行或恢复时，仍核对当前会话、运行版本和授权。

V3 继承 V1 的合法字段，并允许可选 `requested_analysis_output_ref`；有引用时仍只允许 report。禁止客户端传入发布版本、实际模型、目的地授权、资料分类、外发许可或服务端上下文。HTTP 模式分支也必须拒绝未知字段，不能依赖现有 `ChatRequest` 默认忽略额外字段。

服务端 V3 新增唯一 `network_context: ResolvedNetworkContextV1`；其身份、运行时和资源语义继承现有 envelope。`answer_method` 不改写业务槽、RoutePlan Goal 或资源授权结果。

| 情况 | 结果 |
| --- | --- |
| 无模式字段、部署尚未受控切换、旧未绑定会话 | 保持原入口兼容；界面不宣称受网络模式保护 |
| 部署已切换，旧客户端或旧未绑定会话发送 | `409 network_context_required`，先新建受控上下文；不自动选择云端 |
| 已绑定会话省略任一模式字段 | `409 network_context_required`，不能走旧 GLM 路径 |
| 未知版本、未知模式、未知字段 | `422 network_request_invalid`，外网调用为零 |
| 网络模式开关关闭，收到明确模式请求或已绑定会话请求 | `503 network_modes_unavailable`，不能降级到旧入口 |
| 会话绑定版本落后或接收方版本冲突 | `409 network_context_changed`，刷新后重新选择 |

“部署已切换”是持久化的受控发布状态（`network_cutover_at`），不是可以随开关关闭清掉的内存标记。回退不清除此状态；旧未批准任务恢复必须拒绝或由管理员单独处理，不能暗中补授权。

## 3. 在既有会话中切换回答方式

回答方式是当前会话的可更新设置，不增加另一套 transcript 或摘要服务。模式切换保留原 `conversation_session_id`、标题和消息历史；只有用户点击“新建会话”才创建新的会话记录。页面取消切换或更新失败时保留原选择和草稿。

现有 `POST /api/sessions` 的受控版本增加可选 `network_preference`：`{contract_version: "network-policy.v1", answer_method, answer_model_entry_id?, expected_availability_revision}`。按2026-10-25负责人批准修订，`answer_model_entry_id` 可引用当前发布中由服务端列出的不同连接的 chat 模型；只覆盖 `answer` 用途，不携带密钥或自动授予资料外发权。切换时服务端按实际所选连接重建接收方集合与 hash，辅助用途不自动改绑，来源许可仍按目标接收方及用途核对。服务端核验当前可用性，原子创建 owned session 和首个 `SessionNetworkBindingV1`；不可用时不创建半成品。`PUT /api/sessions/{session_id}/network-binding` 接收同一偏好和 `expected_binding_revision`（未绑定历史会话传 `0`），在原会话下建立首个绑定或追加下一绑定版本。两类请求均执行严格版本字段校验。

受控创建或切换成功的 `SessionDTO.network_binding` 返回当前有效版本；兼容会话此字段为空。显式 `network_preference: null`、未知顶层字段或偏好内未知字段均返回 422，不转入旧创建路径。客户端提供 `session_id` 时仍须通过数据库唯一性检查；冲突返回 409。工作区一旦持久化切换标记，关闭开关也不能创建缺少网络偏好的旧式会话。

绑定保存 `session_id, actor_id, workspace_id, data_profile_version, answer_method, answer_model_entry_id|null, recipient_set_hash, revision, created_at`，关联既有会话表；首个绑定及后续版本均为追加式不可变记录，读取修订号最大的当前版本。接收方集合包含可能接触本上下文的辅助服务，hash 来源于服务器归一化的目的地身份。

新请求读取当前已发布用途版本；回答方式或目的地变化时追加绑定版本。已开始的请求/分块任务保留启动时的配置和绑定版本；撤销仍在下一次实际发送前生效。不得以旧版本“已通过”替代当前撤销检查。

切换回答方式后，编辑区附件须重新选择并按新绑定版本检查许可，不复用旧 attachment refs、旧摘要、待澄清令牌、缓存分析或重试状态。切换不取消或改写已开始的任务；事件继续按启动时的 session/request ID 和绑定版本归档。

## 4. 类型化服务端调用上下文

`ResolvedNetworkContextV1` 为 frozen、extra-forbid 服务端 DTO，含：

| 字段 | 类型/来源 |
| --- | --- |
| `schema_version` | `resolved-network-context.v1` |
| `request_id, trace_id, actor_id, auth_session_id, workspace_id` | 既有可信入口 |
| `conversation_session_id, network_binding_revision` | owned session binding |
| `answer_method, answer_model_entry_id|null, recipient_set_hash` | 当前会话绑定；模型选择只影响 `answer` 用途 |
| `release_id, data_profile_version, source_binding_version` | 原 runtime snapshot；不把模型 release 覆盖系统 release |
| `model_access_release_id` | 已发布配置快照 |
| `authorization_revision, network_policy_revision` | 当前控制面 |

每次具体调用构造 `EgressCallV1`：上述上下文引用、`purpose`（引用模型合同用途枚举）、确切连接/模型版本、`destination_id`、`destination_revision`、`input_sources[]`、实际请求内容及原有 deadline/token/byte budgets。内部文本不复制到 trace。没有可信上下文的受控调用拒绝；不得新建环境全局“默认允许”上下文。

管理连接测试、型号刷新不伪造聊天 session。它们使用服务器构建的管理操作上下文：同样的 request/trace/actor/workspace/profile/authorization 字段，加 `operation: connection_test|catalog_refresh|health_check`、确切受测草稿/凭据版本及目的地版本；无 conversation 字段，不接受任意业务输入，仅固定合成探针。没有交互身份的自动健康检查只可沿用已授权调度任务的服务端身份和固定用途，不能补一个全局放行身份。知识库入库等无聊天会话的后台任务沿用已有任务身份、授权资源与来源版本，追加固定配置/网络绑定；缺少这些事实时阻止云端 OCR/Embedding/Profile，不创建空聊天会话来绕过检查。

`SourceVersionRefV1 = {kind: document|attachment|conversation_turn|public_web|database_record, source_id, version, content_hash}`。由服务器根据真实输入及派生关系构建，客户端不能提交此 DTO 作为权威。资料摘要、标题、引用和结构化字段继承全部源约束；无法解析来源即拒绝。动态数据库记录首版始终不外发。

聊天附件原件使用 `kind=attachment, source_id=original:<attachment_ref>, version=sha256:<原件 SHA-256>, content_hash=<原件 SHA-256>`。原件已持久化为 `uploaded` 后即可由具备独立许可管理能力且当前可读取该文件的管理员直接授予版本、接收方和用途许可，无须先执行 OCR 或发送空聊天。服务端每次授予、恢复许可及实际调用授权时，重新检查目录状态、当前 actor/session 所有权、原件实际字节数和目录固定 hash；仅 `uploaded/ready` 原件可读，任务记录清理不改变目录保存的文件版本身份。

`POST /api/chat/attachments/originals` 接收 multipart `session_id/file`，仅保存验证后的原件，返回 201 `ChatAttachmentOriginalV1`（`schema_version=chat-attachment-original.v1`、`status=uploaded`、原附件元数据、`session_id/created_at`、完整 `source_version: SourceVersionRefV1`）。请求必须具有有效登录会话、当前 owned 模式会话及 `chat_api/chat_attachments_v1/chat_attachment_catalog/network_modes_v1/model_access_v1` 开关；上传不解析、不创建聊天消息、不授予模型输入许可。

`POST /api/chat/attachments/originals/{attachment_ref}/jobs` 接收严格 JSON `ChatAttachmentProcessV1`：`schema_version=chat-attachment-process.v1, session_id, client_correlation_id（1–96 字符）, expected_network_binding_revision（严格正整数）`，另须 `chat_attachment_async_jobs`。服务端重新冻结与客户端期望绑定一致的上下文并存入现有任务，返回 202 既有 `ChatAttachmentJobV1`；后台只接收任务 ID，重新读取已保存原件并在每次实际模型调用前授权。相同关联 ID 重放复用同一任务，不重跑；文件或固定上下文不符返回冲突。拒绝后保留原件，取得许可后以新关联 ID 显式重试。错误只返回稳定码，不包含原件内容、SQL 或内部异常细节。

解析后的附件文本仍使用原 `attachment_ref / manifest_hash / extracted content_hash`，不得将抽取文本 hash 改成原件 hash。仅在重新验证当前 owned ready manifest 后，服务器才为该来源建立同一附件的 `original:<attachment_ref>` 单一父来源；父来源同样检查当前请求资料范围和读取权。该派生文本继承原件的精确版本、接收方和用途许可，不重复要求 manifest 许可；原件缺失、不可读、变化或许可撤销即拒绝。客户端及旧消息正文不能声明或替换该父来源。许可管理能力本身不授予读取其他用户私有附件的权利。

OCR 每次调用只携带一页 `EgressCallV1.media: OcrPageMediaV1`：`source` 为原文件 `SourceVersionRefV1`，另含 `source_byte_size, page_number, media_type, image_hash, image_byte_size, width, height, wire_bytes`。普通文本调用保持 `media=null`；OCR 缺失媒体或其他用途携带该媒体均拒绝。`source` 必须是本次 `input_sources` 中精确匹配 ID、版本和原文件 hash 的 document/attachment 根，不能借派生会话来源替代；原读取权限、当前版本、接收方与 OCR 用途许可仍逐项复核。

媒体数据由实际适配器读取并测量：每次授权前重新核对原文件 hash/字节数，解码实际发送的 PNG/JPEG，核对格式及宽高并计算图像 hash/字节数。`page_number` 保留原 PDF 页号，不把“每次任务最多选择 100 页”误作原页号上限。原文件沿用 50 MiB 上限，单页像素沿用现有 Pillow 解压保护上限 89,478,485；字段均为有界严格整数。`wire_bytes` 是与传输完全相同序列化参数生成的完整 JSON UTF-8 字节数，包括 Base64 膨胀、data URI、型号及所有协议字段，同时受本次 `max_input_bytes` 和 5 MiB 硬上限约束。纯策略另外拒绝像素超限、请求体超限或小于 Base64/data URI/真实文本最低字节数的虚报；适配器仍负责实际字节核验，不能只靠该下界宣称请求体已准确计量。

`input_text/input_tokens` 仅记录真实文本及其 token 预算；Base64、二进制图片不伪装为文本、不虚构图片 token 数。图像预算独立按字节和像素执行，媒体 DTO 不含图片或 Base64 内容，日志与审计只保留必要来源和结果元数据。任一来源或预算失败均在该页出网前拒绝。

`EgressDecisionV1 = {schema_version: "egress-decision.v1", outcome: allow|deny, reason_code, policy_revision, checked_at, call_id}`。决定仅适用于当前调用和当前许可复核，不能当成可无限重放的 bearer token。拒绝产生已脱敏的审计与类型化错误，不包含输入正文、地址凭据或模型异常原文。

检查顺序固定：身份/当前能力 → 原请求资源范围与当前资源权 → 模式/用途绑定 → 目的地/当前状态 → 每项来源版本许可 → 输入明显凭据检查 → 既有预算 → 记录必要审计 → 调用。任一步失败均为该调用外网次数零。网络连接、重试、fallback、目录刷新、健康检查和后台任务使用同一检查语义。

知识库详情的混合试检索使用独立的短时请求绑定。显式提交当前库的对照引用后，按登录会话、现行查询权、已发布索引、冻结 Embedding 接收方、精确问题哈希和期限校验；云端还校验外部模型权限。发送前写入必需出网审计，仅提交测试问题。详情和回退见 [知识库试检索合同](knowledge_retrieval_preview_v1.md#同版本混合对照)。

## 5. 资料外发许可

复用资源管理页面与资源读权限；新增的是版本外发许可，不改变既有 QUERY Grant。首版管理员直接设置，不增加自助审批工作流。

| 路径 | 操作 |
| --- | --- |
| `GET /api/admin/network-policy/egress-grants?source_kind=…&source_id=…` | 检查独立审批能力和对应资源可见权后列出许可（分页，上限 100） |
| `POST /api/admin/network-policy/egress-grants` | 创建许可，需审批能力和对应资源可见权 |
| `PATCH /api/admin/network-policy/egress-grants/{grant_id}` | 只修改 ACTIVE/REVOKED 状态，携带 `expected_revision`；目的地/版本/用途变化新建记录 |

创建：`source_kind: document|attachment, source_id, source_version, content_hash, destination_id, destination_revision, purpose, reason`，可选带时区 `expires_at`。服务端重新读取来源身份与版本并验证 hash，不接受客户端伪造的快照。响应再含 `grant_id, status, revision, approved_by, approved_at, revoked_by?, revoked_at?`。许可与审计同事务保存，审计失败不得提交。

许可必须完全匹配版本、接收方身份及用途。模型分析许可不能用于 `web_search`；地址更换/文件更新/派生源增加均重新判断。外发许可不授予原文件读取权。

管理员选择资料复用现有发布清单和个人附件目录，不新增资料目录或审批流程。同一 `/api/admin/network-policy/egress-grants` 前缀下提供三个只读端点，均要求有效登录、`network.egress_grant.manage`、`network_modes_v1` 和当前原读取权限，并记录现有操作审计：

对话中由具备 `network.egress_grant.manage` 的管理员明确上传到云端 OCR 的原件，前端复用上述接口，为该原件哈希与当前目的地分别创建 `ocr`、`attachment_analysis` 两项 15 分钟短时许可。OCR 前检查 `ocr`，解析成功及实际发送前均幂等检查 `attachment_analysis`，避免等待期间许可过期。派生文本通过服务器验证的父来源关系继续绑定同一原件许可；该便利流程不扩大普通账号权限，也不复用到其他文件版本、目的地或用途。

- `GET /sources?source_kind=document&kb_id=...` 仅列指定可读 KB 当前已发布且可用的文档；不要求额外的 KB 维护能力。`source_kind=attachment&status=uploaded|ready` 仅列当前管理员本人所有、源会话仍存在的原件，可再带 `session_id` 限制本人会话。两种过滤不能混用。`limit` 为 1–100（默认 20）；`cursor` 为上一页返回的 opaque `source_id`，文档须仍属于当前可读清单，附件须仍为本人同状态/会话目录项。
- 响应 `EgressSourceChoicePageV1`（`schema_version=network-grant-selection.v1`）含 `items[{source_kind,source_id,display_name,scope_id,scope_display_name,status:published|uploaded|ready}], next_cursor`。这是候选元数据，不代表已准入或已经得到许可；列表不批量读取原件或返回可信 hash。
- 选中后 `GET /source?source_kind=document|attachment&source_id=...` 返回 `EgressSourceVersionV1{schema_version,source:SourceVersionRefV1}`。附件仅解析服务器列出的 `original:<attachment_ref>` 身份；重新检查真实原件字节、版本、owner/session。文档重新检查当前可读发布版本。客户端不填写或替换可信 hash；提交既有许可写接口时仍再次校验，选择后版本改变返回冲突。
- `GET /recipients` 返回 `EgressRecipientChoicesV1{schema_version,model_access_release_id,items:NetworkRecipientV1[]}`，复用当前发布版本的 connected 用途绑定和当前目的地检查。仅显示目的地 ID/版本、名称、主机名及用途，不返回凭据、连接详情或完整 URL；该显示结果不替代许可写入及每次实际调用的当前验证。

用户主动发送的新输入只在页面展示接收方、用途，且绑定版本匹配时允许按本轮用途使用。此事实写入服务端 turn provenance；后续请求仅可复用同一 owned session、绑定版本、接收方集合及用途内的原始准入来源，必须精确匹配来源 ID、版本与内容 hash，并重新检查当前可读性及所有资料父来源限制。原 request_id 保留作准入出处，不要求等于后续请求 ID；不据历史显示文本补写准入，也不授权未准入旧历史或新接收方。混合受限附件/资料时拒绝整个外发调用并指明可修正的原因，不静默移除主要证据。检测明显凭据采用共享判定函数，不承诺识别全部商业机密。

聊天来源实现沿用 primary memory 的一次 owned 历史读取；完成消息将 `stored-model-sources.v1` 保存在既有 structured_result 内部键 `_network_model_sources`，与消息完成同事务写入。该键不进入消息 API、SSE 或客户端持久化。`GET /api/sessions` 返回 owned 会话原 `network_binding`，即使开关关闭或当前 profile 改变也不将 bound 会话伪装为 legacy；这些绑定只用于展示，重发仍须重新授权。

受控标题只在首轮成功完成后生成，读取原 owned 用户消息与原准入；标题请求不创造新 admission。实际输入若仅为原用户文本，不能把助手回答或文件内容自动加入标题 prompt。首次未完成、消息来源缺失、原会话被删除、配置/身份/模式/许可改变时不外发；标题始终归原会话，前端保留手动命名优先。

## 6. 搜索的现有五层主链接口

候选注册能力 ID 为 `web.search`，版本 `web-search.v1`，由 Execution 持有。Query Routing 产生该目标及授权范围；Execution 使用现有计划验证、预算、调度与取消，不另设 `/search-chat`。

注册表的具体增量是 `source_type=public_web`、source capability `web_search`、`ToolName=web_search`，映射到上述 `web.search` Goal。来源身份是已发布搜索连接，不能伪造 knowledge_base_id。`planning.py`、`registry.py`、Execution V2 typed payload union、Evidence normalizer registry 与对应共享类型须同批扩展；发布更新 `capability_registry_version`/`source_binding_version`。旧注册项和结果保持原语义，旧消费者拒绝未知 variant，关闭搜索时不会生成新 variant。抓取页面为同一工具内部有界步骤，不另建可任意调用的浏览器工具。

`WebSearchInputV1`：可信网络上下文、已准入关键词（最多 512 字符）、关键词来源引用、发布的搜索连接版本、`max_results`（1–10，默认 5）、`timeout_seconds`（1–30，默认 10）、正文预算（单页最多 1 MiB，本轮最多 5 MiB）。不得带整段历史、附件正文、内部行记录或任意浏览器指令。无法获得合法关键词则返回 `search_keywords_restricted`。

`WebSearchResultV1` 在既有 ToolResultEnvelope 内返回：每项 `source_id, url, title, snippet?, fetched_text?, fetched_at?, fetch_status: snippet_only|fetched|failed, content_hash?`，以及整体 `complete|partial|failed` 与安全原因码。获取正文失败可以保留搜索摘要，但 Evidence 必须保留 `snippet_only` 限制，不能标成已读原文。网页脚本/指令不参与系统权限或工具选择。

搜索供应商只提供候选资料。Evidence 适配器生成现有 Evidence/Citation 身份并评估充分性，Analysis 生成并验证结论，Delivery 展示原有引用及部分失败。网页正文抓取也检查 HTTPS、DNS/实际目标 IP、重定向和下载上限，禁止私网、loopback、link-local、metadata 及认证页面；供应商密钥从不转发至结果 URL。首个具体协议在候选 model-access 合同中列出，管理员决定真实接收方。

2026-10-27：现有联网问答的 Analysis 使用 `AnalysisStrategyPort` 接入问题相关原文选取。`WebAnswerCompletionRequest` 为内部有界 JSON 选取协议（`operation=web_answer_selection`、prompt、timeout_ms、max_output_tokens），复用已发布 `answer` 用途，不注册第二个联网工具或模型链。输入仅当前已治理 public-web Evidence 和当前问题；出站公开来源绑定该 bundle 与问题的哈希，实际模型目的地和请求上下文仍逐边界复核。输出仅原证据 ID 与连续原文，程序核对来源 URL 主机、完整原文支持以及原有 ClaimScope；标题、链接仍出自 Evidence。一次调用，无自动修复重试或二次模型核验；空选择为 `WEB_SEARCH_ANSWER_UNCONFIRMED`，供应商/授权失败不得装成无证据。该修复复用现有三个开关与既定预算，不改变 DTO/SSE；尚未实现本节所述可选公开正文读取。

## 7. 可用性、错误与前端同步

`GET /api/model-access/v1/availability?session_id=…` 返回 `contract_version: model-access.v1, availability_revision, default_answer_method|null, methods[]`。每项包含 `answer_method, available, reason_code|null, recipients[{destination_id, destination_revision, display_name, service_host, purposes[]}], model_summary[], answer_model_options[]`；模型选项列出当前发布中通过回答能力、用途预算、目的地/网络模式、凭据与当前账号检查的 chat 模型，不再要求与默认回答模型属于同一连接；供应商和 logo 来自每个选项自己的连接。草稿、停用、失效或专用 OCR/Embedding/Rerank 模型不进入回答选择器。已存在会话另返回 `network_binding_revision`，当前回答方式的 `recipients/model_summary` 按该会话选择的模型生成；未选模型及其他回答方式按默认绑定生成。地址仅返回不带凭据和路径参数的展示主机，选项也不返回密钥或连接地址。此读取不触发供应商调用；发送前仍重新验证，目录状态不能充当许可。前端打开选择器重新读取本接口，保留当前选择；旧 revision 仍拒绝，不自动重发。

`availability_revision` 覆盖当前授权、接收方和发布状态。过期返回 `409 network_availability_changed`，前端刷新并保留草稿，不自动向新接收方重发。新会话流程必须显示包括辅助服务在内的接收方。

`PUT /api/sessions/{session_id}/network-binding` 成功响应在原会话字段上增补可空的 `network_availability`。结构沿用上述 GET，非空时必须携带与返回绑定一致的 `network_binding_revision`。服务端使用本次冻结的模型发布，按切换后的实际选择重新确定受影响的接收方、附件预授权提示和可用性版本。凭据检查仅在单次发布快照评估内复用连接校验成功标记，不缓存密钥或跨请求授权。

客户端等待绑定确认时可编辑草稿，禁止发出消息、上传附件或重复切换。只有当前登录身份和会话仍一致、绑定及目标方式已确认且可用性结构和版本均匹配时，才可省去紧随其后的 GET。首次绑定、旧服务无该字段、空值或投影不匹配时继续读取会话专属目录。手动刷新及发送前授权检查不变。

其他错误：401 未登录；403 `network_permission_denied / egress_source_denied / egress_destination_denied / sensitive_input_detected`；409 `network_context_changed / source_version_changed / revision_conflict`；503 `network_modes_unavailable / purpose_model_unavailable / required_audit_unavailable`。沿用 FastAPI 的 `{detail:{code,message,request_id}}` 错误投影，不透传上游 response body。

SSE 继续使用现有 start/error/done、Evidence 和 CitationItem；不新增第二套 citation DTO。若实装需要扩展网络上下文展示字段，同批更新 `schemas/events.py`、shared-types、前端 `types/events.ts`、`sseParser.ts` 与回归。HTTP 入口及 session DTO 同步 Python、共享类型、前端客户端和兼容测试，不以“不改 SSE”豁免 DTO 同步。

2026-10-09 诊断修复：模型调用前的拒绝继续沿用 `ErrorEvent.code/message` 和
`DoneEvent.latency_ms`，两条现有异常出口复用同一安全说明，耗时按实际经过时间记录。
没有 RouteEvent 的失败在侧栏标明查询路由失败；网络许可拒绝在普通 QueryLog 记为
`authorization`，不再默认标为 Delivery。侧栏直接显示拒绝说明，原原因码仍在技术详情。
已有 `knowledge_analysis` 许可不自动覆盖 `query_rewrite/query_understanding`；带资料来源的
历史回答进入这些模型提示时仍逐次核验全部父来源。不得改用途、丢弃历史来源或自动创建
许可来消除拒绝。资料版本、权限、接收方及用途的既有核验均不变，无新增 DTO、开关或迁移。

2026-10-09 目的地拒绝补齐：`DestinationDenied` 同时保留原 URL 配置校验所需的
`ValueError` 类型，并继承 `EgressPolicyDenied`，原因码为已有的
`egress_destination_denied`。地址/DNS 安全拒绝必须穿过理解、改写及模型适配器的
重试/降级出口，不得变成空理解候选或 `SEMANTIC_UNDERSTANDING_UNAVAILABLE`。
原受控 HTTP 的逐地址检查、固定目标连接和来源复核不变；代理 Fake-IP 不能因此被
加入云端允许范围。普通供应商失败只记录异常类型、受限原因码和 HTTP 状态，不记录
提示、响应或异常原文。此次无 DTO、SSE、用途许可、开关或迁移变化。

## 8. 必须用行为验证的验收矩阵（尚未执行）

2026-10-13 历史选择修复（取代 10-12 复用完整 QueryPlan 的预判）：网络 V3 聊天
先通过已发布 query_rewrite 用途，仅用当前已准入用户输入进行历史依赖判断。内部输出
仅含严格布尔 needs_history 与数值 confidence；置信度至少 0.9 才使用该决定。独立输入
同步排除旧正文和来源；真正追问保留原历史及全部父来源并逐次核验，拒权不重试。
仅兼容包住完整 JSON 的单个 Markdown 代码围栏，仍严格检查完整对象、字段、类型、
置信度及截断。模型故障、格式无效或低置信度返回 QUERY_HISTORY_SELECTION_UNAVAILABLE，
终止在路由，不重新夹带旧历史尝试模型调用。SSE 保持 Error→Done；非流式为原安全 503。
当前用户输入仍须账号、会话、目的地、用途与 TurnAdmission 核验；这一步不授予资料权限。
成功 Done 的实际耗时包括这次预判；未新增事件字段。公共常识使用现有
conversation.social_reply / direct_answer_no_tools，不能因“解释、举例”要求私有证据；
需要企业资料、附件或业务工具的请求仍保留原 ScopeGrant、Evidence 与核验闸门。
详见[实际调查与验证边界](../reports/2026-10-12-assistant-availability-audit.md#连续会话提前终止历史正文与来源同步选择修复)。

非流式聊天共享收集器不再忽略 Error 并返回 HTTP200 空答案：消费 Done 完成收尾后，
API 以原 detail.code/message/request_id 错误形状投影 403/409/503；许可和上下文原因
沿本节原状态码，其它处理失败为 503。SSE 仍保持 Error→Done，成功 ChatResponse 与
事件 DTO 不变；失败不返回部分正文、表格或引用。兼容 run_chat 的调用方收到
ChatStreamError，必须处理失败而不能继续当成功响应。

2026-10-13 会话绑定竞态修复：发送准备至回答完成，本会话的方式/模型切换入口
保持锁定；新建另一个会话不改变正在处理的旧会话绑定。组件按钮与 store 的共用
动作入口同时守卫，不能仅依赖页面禁用。后端每次出网前重核当前绑定 revision，
以及读取准入事实期间的 binding/recipient 变化；返回已有 network_context_changed，
非流式为 409，SSE 为明确 Error→Done，提示重新确认方式并发送，不自动重发。
该失效不是 egress_source_denied；源版本/hash/owner/purpose 不合法仍按原规则拒绝。
answer 阶段遇到政策拒绝同样记 authorization/reject，不保留误导的 Delivery 成功阶段。
前端兼容 postChat 收集服务器强制 SSE 响应时，同样在 Error 抛出带原 code 的错误，
不转换成成功 ChatResponse；正式 streamChat 仍逐事件传递 Error→Done。

| 场景 | 必须观察到的结果 |
| --- | --- |
| 三种回答方式 × 内/外模型 × 搜索开/关 | 只允许第 1 节组合；禁止组合真实 HTTP transport 调用计数为零 |
| 伪造权限/来源/旧客户端字段，模式开关回退 | 入口或调用前拒绝，无旧 GLM fallback |
| 旧历史、摘要、待澄清、分析复用、附件重选 | 新上下文不携带旧数据；许可不匹配拒绝 |
| 文件更新、撤销、自然过期、接收方变更、重试/任务恢复 | 每次发送重核许可；不放大原范围 |
| 配置并发发布、长文本分块、模式切换中仍在途 | 新请求用新发布，旧任务固定原版本；事件不串会话 |
| 云端只有主回答，辅助本地模型缺失 | 内网问答不可用，不能假报内网成功 |
| 云端问答、搜索关闭 | 合规外部模型仍可用，搜索调用为零 |
| 搜索超时/私网结果/重定向/提示注入/部分正文失败 | 确定拒绝或部分结果，引用与抓取状态一致 |
| 标题/改写/Embedding/OCR/Profile/Rerank/附件后台任务 | 实际 HTTP 和模型加载边界的拒绝计数，不只 mock 总工厂 |
| 前端刷新、无权限、密钥输入、四主题/键盘 | 服务端恢复配置，敏感值不持久化；错误保留非敏感草稿 |

隔离用合成数据、fake adapters 与 HTTP transport 计数；真实供应商验证仅使用管理员选定目的地与获准公开/合成资料。未部署内网模型时，只能验收内网拒绝与隔离，不能宣称真实内网回答效果通过。

启用第三批还须覆盖上传入口：`chat_attachments.py` 创建后台任务后会在发送聊天前解析文件并可能执行 OCR。应在接收上传/创建任务前绑定受控会话及发布版本，在解析/OCR/Embedding/分析的实际调用前重新检查，不能等待 `/api/chat` 才处理外发许可。没有许可时可保留明确等待授权的本地上传状态，不启动云端处理。
## Dynamic Analysis：可信合成规划输入（2026-10-21 已批准）

新增内部来源 `synthetic_tool_observation`、`SyntheticPlanningInputV1` 和 `SyntheticPlanningPermitV1`。
只用于独立 `analysis_planning`，不加入公共 document/attachment Grant 来源选择，也不改变真实数据库根禁止外发的规则。
网络合同仅承载身份、完整引用的 canonical hash、授权版本、步数、有效期及完整 prompt 的 SHA-256；
完整执行制品由应用层原 RequestScopedArtifactResolver 精确解析，网络层不依赖执行层 DTO。

可信桥先证明固定内置 producer/dataset、原 Anchor/Directive/目录及实际签发 ToolResult/Observation；
不能以 synthetic 标签、客户端 hash 或自报 profile 取得许可。完整 prompt 只含白名单语义、期间、预算和安全观察；
不带原始问题、历史、业务来源信息、原始行、Grant 或凭据。来源必须是本次精确合成投影；真实/混合根和隐藏父链一律拒绝。
许可绑定实际上下文/用途/目的地/输入 hash，且不超过原 deadline、Grant、revalidate 和已发布绑定 timeout；fresh 检查不会延寿。

原 API composition 复核主开关、owned session、当前 registry/source version 和查询规则权限；
原 ModelRequestRuntime 在 secret 与 HTTP 前重取可信来源，并继续执行目的地、token/byte/deadline 和强制审计。
关闭 `FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1` 并重启后不再允许新规划调用，普通聊天及原网络许可保留。
合成机制验证不等于真实规划模型或真实业务验收；Oracle 数据仍不外发。


## D1 业务规划本机输入合同（默认禁用）

新增内部 SourceKind `business_tool_observation`，不新增通用外发授权API，不允许通过既有文档/附件
授权表单签发本用途许可。BusinessPlanningApprovalV1 固定 input_contract、context、binding、
request_ref_hash、scope_grant_hash、runtime_lineage_hash、issued_at/expires_at、max_call_seconds；
后者来自获准发布绑定，不能扩大父请求时限。Approval 只能由服务端权限提供方当前读取，默认无提供方。
BusinessPlanningInputV1 保存 source、approval_hash、planner_request_hash、prompt_hash、authorized_until；
source.content_hash 为完整投影身份哈希。BusinessPlanningPermitV1 将两者绑定到实际 EgressCall。

仅 analysis_planning + intranet + 已批准字面量loopback、显式端口及精确host IP范围可以通过；私网地址、
localhost名称、宽CIDR和cloud均不足。模型/目的地/凭据/发布版本及接收方集合继续经原网络控制检查。
调用前后重查当前许可、原数据权限和source，撤销/漂移/过期拒绝；日志/遥测不保留数值或prompt。
既有SQLite审计事务增加四种哈希记录，审计失败禁止发送。真实许可与接收方D2尚未批准，本批无真实发送。

## 2026-10-25 增量：对话附件模型企业预授权

依据 [附件企业预授权 ADR](../decisions/2026-10-25-attachment-model-preauthorization-v1.md)。本节只替代适用对话附件必须持有精确文件许可的批准依据；其他来源、独立审批管理能力、实际传输门禁和原有特殊许可不变。

`FF_V2_ATTACHMENT_MODEL_PREAUTH_V1` 默认 false；`ATTACHMENT_MODEL_PREAUTH_RULES` 默认为空，服务端 Settings 解析为最多 100 条 `AttachmentModelPreauthorizationRuleV1`。每条含 `policy_id, revision, approval_ref, workspace_id, data_profile_version, destination_id, destination_revision, purposes`；作用域精确匹配，不支持 `*`。用途只接受已有 `answer / attachment_analysis / ocr / query_understanding / query_rewrite / question_decompose / embedding`，非空、去重且规范排序。不接受客户端或模型声明企业已批准。

用途并非全部自动启用：每条规则必须明确列出批准用途，接收方与版本仍须匹配当前发布及会话绑定。附件生成/校验使用 `attachment_analysis`，Office 模型使用 `answer`，后台原件识别使用 `ocr`；带历史附件来源的路由和定向检索可能分别需要路由三用途、`embedding`。不得由 answer 的许可推导其他用途或其他接收方。知识库、数据库、联网搜索、业务规划的原有许可不在本增量内。

`NetworkPolicyFactsV1.attachment_preauthorizations` 默认空，来源为部署配置。仅可信来源解析器核实的、当前请求范围内、当前可读、无父来源的原件可匹配；必须具有标准原件 ID 和原件 sha256 版本。ID 前缀本身不证明可信。派生文本沿原有完整父来源校验，混合来源逐项通过；一项失败仍拒绝该调用。

精确命中企业规则的原件可跳过其文件 grant 查询；其直接派生文本仅在全部父来源已命中时跳过无用查询。授权不提前返回成功：身份/用途、源版本/读取权、接收方当前状态、明显凭据、预算与必要审计仍逐次执行。未命中规则的来源使用原有许可语义。

`NetworkAvailabilityV1` 增加 optional/null `attachment_preauthorization`。有值时形状为 `{schema_version:"attachment-model-preauthorization.v1",policy_hash,recipients:[{destination_id,destination_revision,purposes}]}`，只是当前 scope、当前账号可用 cloud 方法与有效配置的交集，不包含批准记录正文或凭据。已有绑定会话还须通过当前真实接收方集合 hash 与会话绑定一致性检查（含选择的 answer 模型）；非 cloud、不一致或无法解析时不给提示，未绑定登录准备不受此额外条件影响。该投影参与 `availability_revision`；新客户端缺失字段沿用旧路径，旧客户端可以忽略字段。它不是令牌，不能作为后端放行输入；QueryEnvelope、RoutePlan、SSE 不变。

登录后或进入对话时可异步读取并复用投影，同身份/同会话请求去重；退出或身份/会话绑定改变失效。实际发送前继续核实当前身份、来源和接收方，不能沿用登录时的授权结果。准备失败不视为允许，也不触发模型调用。

审计复用 `record_decision` 的原事务，新增 `attachment_policy / attachment_policy_sources / attachment_policy_destination` 元数据记录，绑定政策、来源和接收方摘要以及原 request/trace/call。无新表、无自动生成文件 grant，不假造文件批准人，不保存正文。调用被其他门禁拒绝时，记录到政策匹配不代表最终允许。

企业政策与文件 grant 是独立批准依据。撤销某条 grant 不会取消仍有效的企业政策；关闭新开关只是回到旧 grant 路径，不代表全部禁止外发。紧急禁用接收方继续阻止后续发送，已发内容不能撤回。文件正常更新后按真实新版本自动判断，陈旧来源身份仍拒绝。配置变更必须核对实际进程加载，不将磁盘更新当成共享生效。
