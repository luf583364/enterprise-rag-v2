# 模型接入与网络模式：实际出口清单

日期：2026-09-14。依据：`docs/plans/2026-09-14-model-access-network-modes.md`、当前工作树源码。本文是第一批影响审计，不是新能力已上线或网络隔离已验收的证明。文件位置均为仓库相对路径；行号为本次读取时的定位点。

## 结论与最小接入范围

只改模型配置页或主回答工厂不能满足操作手册。当前 LLM、Embedding、OCR 有独立 HTTP 出口，附件解析还可在聊天发送前进入后台任务。应在既有基础设施请求边界统一接收服务端确定的用途、配置版本与来源许可；每次真实请求（含重试）复核当前撤销状态。各领域仍通过现有 port 使用模型，不查询配置数据库。

优先复用现有会话、权限目录、SecretProvider、预算和执行调度器。无需另建记忆系统、任务引擎、预算控制器或供应商插件平台。待实施的网络合同不能把现有查询权限、发布指纹或模型可连接状态视为外发授权。

## 实际出口与调用链

| 用途 | 当前调用链与证据 | 接入时必须保留 / 补齐 |
|---|---|---|
| 主回答、流式回答 | `application/container.py:921` → `infrastructure/llm/factory.py:33 build_llm_generator` → `infrastructure/llm/generator.py:64 generate` / `:91 stream_generate` → `:145` / `:180 urlopen`（均在 `apps/api/app/` 下，下同） | GLM HTTP 地址、模型与凭据来自构建时配置。请求级发布版本、目的地与来源许可未进入 Generator 参数。必须覆盖普通回答与流式两条出口。 |
| 本地回答与 fallback | `infrastructure/llm/factory.py:44` 创建 GLM primary；`:45` 在 primary 缺失时直接返回 None；`:359 _build_ollama` → `infrastructure/llm/generator.py:246/:308 urlopen`；`:329/:357 FallbackGenerator` | 当前仅配 Ollama 不能独立成为主回答。Ollama 地址也必须是批准的部署地址；不能仅凭 provider 名称推断内网。现有 GLM → Ollama fallback 不等于按模式治理。 |
| 问题拆分 | `infrastructure/llm/factory.py:55 build_question_decomposer` → `domain/context/decomposer.py:104 generator.generate` | 独立 GLM 用途；即使最终回答选本地，问题仍可能提前发出。 |
| 改写、查询计划、语义理解 | `infrastructure/llm/factory.py:80 build_query_rewriter`、`:214 build_semantic_understander` → `domain/context/rewriter.py:281/:291/:305`；`domain/agent_run/understanding.py:152` | 输入包含查询及所选历史。必须先解析模式和可用上下文，再调用理解模型；不能等 Retrieval 后检查。 |
| 会话标题 | `application/container.py:923` → `infrastructure/llm/factory.py:107 build_conversation_title_generator` → `application/conversation_title_service.py:50 generate` | 5 秒、0 重试、64 输出 token 等既有上限可复用；标题输入及派生标题继承原会话来源约束。 |
| 工作区意图 fallback | `infrastructure/llm/factory.py:301 build_workspace_intent_fallback` → `infrastructure/llm/workspace_intent.py` → Generator | 独立小模型入口，不能因其不是正式回答而漏过模式控制。 |
| 附件语义分析 / 校验 | `application/container.py:1675` → `infrastructure/llm/factory.py:130` → `infrastructure/llm/attachment_semantic_completion.py:54 complete_analysis_json` → `:78 GLMGenerator(call_config)` → HTTP | 每次 complete 新建 GLMGenerator，包装 `container.generator` 覆盖不到。已有 no-truncation、timeout/output 上限、0 隐藏重试，应保留；替换型号不能缩短正文后继续。 |
| 知识语义分析 / 校验 | `application/container.py:1575` → `infrastructure/llm/factory.py:184` → `infrastructure/llm/knowledge_semantic_completion.py:20 complete` → 共享 `complete_analysis_json` | 同一基础 HTTP 边界覆盖即可；仍需分别记录 proposal / verification 用途与获准证据。 |
| 旧聊天辅助回答、业务叙述 | `application/chat_service.py:3447 generator.generate`、`application/business_service.py:1180 generator.generate`；回答入口 `application/answer_service.py:929` | 禁止只接新 Analysis 路径而留下旧流量绕行；动态数据库行没有文件版本级外发许可，首版不得默认外发。 |
| 知识库选择 LLM 重排 | `application/container.py:1249` → `infrastructure/llm/factory.py:244` → `application/knowledge_base_reranker.py:128 generate` | 输入为已授权候选 Profile 仍不等于已获外发许可；与文档 CrossEncoder 重排是不同用途。 |
| Profile 草稿生成 | `application/container.py:731` → `infrastructure/llm/factory.py:271` → `application/knowledge_base_profile_suggester.py:153 suggest` / `:206 generate` | 读取文档代表片段并生成未审批建议。草稿、摘要不解除原文件的外发限制。 |
| 通用 Embedding | `application/container.py:467` → `infrastructure/embedding/factory.py:18` → `providers.py:57 embed_documents` / `:69 embed_query` → `:83 urlopen` | 独立云端请求；按批次外发时每批检查。`FallbackEmbeddingProvider:177/:184` 可切本地，不能跨嵌入空间使用旧索引。 |
| Profile 索引与召回 | `application/knowledge_base_profile_index_builder.py:286 embed_documents`；`knowledge_base_profile_semantic_index.py:114/:201 embed_query` | 已有 `embedding_fingerprint` 校验（semantic_index `:105/:169`）；需叠加目的地、用途与当前许可。 |
| 临时附件定向检索 | `application/temporary_attachment_targeted_tool.py:105 embed_query`、`:348 embed_documents` | 查询和附件分块均可发到云端。已有 manifest content hash、embedding fingerprint 检查可复用；首次创建索引及缓存命中后的 query embedding 都要治理。 |
| OCR：上传 / 后台解析 | `api/chat_attachments.py:187 BackgroundTasks.add_task` → `application/chat_attachment_job_service.py:75 process_job` / `:109 upload` → `chat_attachment_service.py:79 parser.parse` → `infrastructure/ocr/factory.py:42 build_ocr_engine` → `glm_ocr_engine.py:74 recognize` → `:241 urlopen` | GLM OCR 可发送图片/PDF 页面。授权必须在解析之前存在，不能等用户点击聊天发送；OCR 与分析外发是不同用途。 |
| 文档入库解析 | `infrastructure/ocr/factory.py:120 build_parser_router` 复用同一 OCR 选择；`application/container.py` 构造解析器 | 入库不是聊天请求，不应假借聊天偏好授权。需独立的服务器作业上下文与文件版本许可。 |
| 定时报表后台主链 | `main.py:65` 启动 `application/report_schedule_worker.py:28 run`；`application/report_schedule_coordinator.py:510` 重读授权，`:291` 调共享五层 coordinator | 不是新增 HTTP 原语，但它能后台重入既有模型调用。已有当前授权复核可复用，仍须另行证明模型发布版本固定、外发用途许可与每次真实调用前复核；用户页面切换模式不能修改已启动作业。 |
| 本地 Embedding 加载 | `infrastructure/embedding/providers.py:145 _model_instance` → `:156 SentenceTransformer(...local_files_only=...)`；factory `:67` 默认 true | 源码存在禁止下载参数，但需实际运行的配置与离线加载验收。不能仅看到“本地”二字就宣称零公网。 |
| 文档 CrossEncoder 加载 | `main.py:59` 启动 warmup → `infrastructure/rerank/cross_encoder.py:43 warmup` → `:91 CrossEncoder(model_path, ...)` | 当前构造未传 `local_files_only`；首次缺缓存时是否下载依赖实际模型路径及库行为，未进行运行观测。应预部署资产并验证禁止联网。 |
| RapidOCR 加载 | `infrastructure/ocr/factory.py:62` → `infrastructure/ocr/rapidocr_engine.py:45 __init__` / `:50 rapidocr.RapidOCR()` | 属可选依赖加载接缝。未核实该部署资产及依赖是否下载；严格内网测试须覆盖启动。 |
| 健康检查 | `api/health.py:16 healthz` 仅返回进程状态；`:22 readyz` 调 `get_container()` | 当前 healthz 不做模型探活。readyz 会构造共享运行时，不能把它当模型验证；新增测试连接 / 目录刷新必须走同一出站边界且只用合成输入。 |
| 管理 CLI HTTP | `cli/knowledge_base_release.py:225 _request` → `:252 build_opener(ProxyHandler({}), _RejectRedirects())` → `:253 open` | 此为操作员向 V2 API 发请求的 CLI，不是模型出口。已有禁代理、禁重定向实现可参考，但不能把其 loopback/API origin 规则原样当模型目的地策略。 |

HTTP 静态搜索覆盖 `apps/api/app` 非测试 Python 中 `urlopen/httpx/requests/aiohttp/urlretrieve/socket/subprocess` 及模型构造调用。未执行供应商请求，也未扫描依赖包内部全部 socket；数据库驱动网络与部署资产下载需在集成验收中分别计数。

## 搜索能力注册与 Evidence 接缝

- 对 `apps/api/app`、`apps/api/config`、`packages/shared-types` 检索 `web_search/search_web/internet_search/tavily/serpapi/brave/searx` 未发现实现。这个结果仅证明本次搜索范围内没有对应名称，下面的注册表检查进一步确认当前主注册点没有互联网搜索工具。
- `application/container.py:1512` 当前 `execution_tools` 为 DescriptiveAnalytics、BusinessLookup、KnowledgeSearch、ReportGenerate，并按开关追加两种临时附件工具。`:1557` 构造 `PlanExecutor`。
- `application/plan_executor.py:93` / `:94` 按 tool_name 保存 V1 / V2 工具；`:609` 调用现有工具、`:692` 调用 V2 工具，复用一个调度器。新搜索应加入此入口，不能建立旁路 agent。
- `domain/agent_run/registry.py:29 SourceRegistration` 的 source_type 只有 knowledge / analytics，capabilities 字面量只有 knowledge_text_search、structured_file_lookup、governed_database_lookup、aggregate_query；新增搜索需版本化扩展 source / capability 语义。
- `domain/agent_run/planning.py:13 ToolName` 也是固定 Literal 列表。搜索接线须同时检查计划类型、确定性授权和 Evidence 规范化，不是给工具字典追加名字即可完成。
- `application/agent_tools.py:59 ToolExecutionContext`、`:268 ToolResultEnvelope` 及已有 V2 合同是受限执行上下文与结果接缝。`application/execution_evidence_orchestrator.py:99` 进行计划校验、执行、Evidence admission / sufficiency 和至多一次 delta；`application/container.py:1560` 的 `EvidenceAssembler(default_normalizer_registry())` 是现成规范化入口。
- 搜索结果必须区分摘要与已抓取正文，附目的地、时间、抓取状态和来源身份；页面读取与搜索接口各自进行 URL 检查。现有普通 RAG 的 source_type 和引用归属不能用假知识库 ID 绕过。

## 配置、凭据、版本与迁移

- `core/app_config.py:123 load_app_config` 合并配置，`:131 get_app_config` 使用 lru_cache；`application/container.py:457 Container.__init__` 保存多个用途实例，`:2327 get_container` 再次缓存。清一次配置缓存不会替换已有生成器、OCR、索引 embedder 或后台服务。不要以清空全局容器作为“发布”实现。
- `infrastructure/secrets.py:18 SecretProvider.get` 和 `:25 EnvSecretProvider.get` 是现有读取接口；当前实现没有供应商密钥密文持久化或不可变模型发布表。新增加密实现使用独立环境主密钥，不能复用 replay 密钥；草稿不得进入调用路径。
- `domain/query_routing/query_envelope.py:125 RuntimeSnapshot` 已有 configuration、capability_registry、data_profile、source_binding 等版本，但不等于模型发布快照，更不证明保存了每个用途的模型、接收者与预算上限。
- `python -m alembic heads`（工作目录 `apps/api`）实际输出 **`20260911_0043 (head)`**。对应 `alembic/versions/20260911_0043_enterprise_resource_authorization.py:16`，down_revision 为 `20260909_0042`。这是迁移源码 head；未连接数据库，未声称运行库已升级。真正添加 revision 前须再次检查，避免并行任务改变 head。
- `domain/tokens/budget.py:36 resolve_generation_budget_limits`、`:71 build_generation_budget` 已把模型 context limit、任务输出、hard limit、安全余量相交。`application/attachment_semantic_analysis_strategy.py:162` 及 `:407` 管理附件单次输入、输出、剩余时间。发布模型能力作为这些入口的输入；不增加第二个预算系统。
- `domain/context/chat_attachment_job.py` 是现有后台任务数据合同；`application/chat_attachment_job_service.py:86/:161` 调 recover_expired，处理器使用保存的 actor/session 和注入的解析服务。本次未发现该任务保存模式/模型发布快照；恢复并不构成原版本固定或当前撤销复核的证据。

## 授权、会话与兼容

- `domain/authorization/capabilities.py:58 CAPABILITY_CATALOG` 是代码权威权限目录。`application/effective_capability_service.py:56 resolve`、`:118 resolve_actor`、`:159 require` 可复用；模型管理、外部模型使用、搜索使用、外发许可审批须分开，不以 admin 显示身份代替权限检查。
- `api/auth.py:185 require_session_capability` 要求真实交互登录会话并明确排除部署 API-key 兼容入口。管理 API 优先复用此依赖；`require_capability:170` 可接受另一种凭据边界，不应误用。
- `application/authorized_scope_service.py:86 authorize` 交集化 actor、注册表、资源选择与版本；`:343 bind_execution_plan` 绑定执行 scope。`resource_authorization_service.py:24 resolve_for_user` 是现有资源查询授权入口。它们没有自动授予“文件版本 × 接收方 × 用途”外发许可，需新增独立可撤销记录并继续保留原查询权限。
- 新上下文可复用已有会话：`api/sessions.py:219 create_session` → `application/session_message_service.py:40 create_session`。`server_memory_service.py:64 prepare` / `:94 begin_turn` 仅从 actor-owned session 读取历史。新 conversation_session_id 自然隔离历史、revision 与在途租约，不需要第二套 memory store。
- 必须由服务端保存会话与回答方式 / 接收方的绑定并验证；仅前端生成新 UUID 不足以阻止客户端再次使用旧 session。模式或接收方变化创建新会话，旧会话留在列表可查看；当前在途调用固定启动时快照。
- `session_message_service.py:78 find_attachment_analysis` 按 session 查复用；`infrastructure/persistence/sqlite_pending_route_store.py:29/:56/:87` 按 conversation_session_id 限定澄清；`api/chat_attachments.py:350 _require_owned_session` 校验附件所属会话。新会话可复用这些边界；不得跨会话拷贝附件 ref 或复用结果而省略版本许可。
- 前端 `apps/web/src/stores/sessions.ts:79 createSession`、`stores/dialogue.ts:82` 的会话选择可复用。对话 store 的 pendingClarifications / traces / history 均按 session 分桶；更换回答方式时清理待发送附件选择，不删除历史。
- 实际 `/api/chat` 仍接受 `schemas/chat.py` 的 ChatRequest，`api/chat.py:156` 经 LegacyChatIngressAdapter → `:173 QueryEnvelopeService`；`:210` 准备 server memory。网络策略必须早于理解/标题/附件模型调用，且受限制请求在关开关后仍拒绝无法安全处理的旧路径。
- `schemas/chat_ingress.py:24/:25` 已有 `chat-ingress.v1` 和 `.v2`；v2 (`:99`) 专供历史 AnalysisOutput report。`domain/query_routing/query_envelope.py:165` 同样已有 QueryEnvelopeV2。建议新模式使用新版本兼容这两者，不能覆盖已有 v2 含义。未知回答方式应确定拒绝；未携带偏好的旧请求按服务端明确的兼容策略处理，不能自动批准现有云端配置及旧资料。
- SSE 现有唯一事件、引用链继续复用。任何网络状态 / DTO 扩展需同时更新 `apps/api/app/schemas/events.py`、`packages/shared-types/`、`apps/web/src/types/events.ts`、`apps/web/src/utils/sseParser.ts` 与回归；不能让 UI 从自由文本推断外发是否获准。

## 后续验收中必须提供的证据

1. 真实 HTTP 边界 spy / 隔离服务器：拒绝、撤销、未知来源、内网缺服务时外发调用数为零；覆盖理解、标题、OCR、embedding、fallback、重试、健康/目录请求，不能只 mock 顶层业务函数。
2. 固定版本：发布新配置后新请求使用新版本，已有分块/后台任务保持旧模型预算，实际调用前仍复核撤销；至少两个进程读同一发布源。
3. 真实组件：新会话切换不会携带旧历史、澄清、附件、复用结果；用户仍可查看旧会话。v1/v2/新版本与未知模式均有明确行为。
4. 内网环境：无真实内网模型时只声称隔离拒绝测试通过；本地库资产预装、启动不下载与网络出口限制需部署证据。现有外部云端测试不能证明内网效果。
5. 真实供应商测试只发送管理员选定接收方的合成/公开问题；本次审计未读取或输出 `.env` 凭据，未触发任何模型或搜索 API。
