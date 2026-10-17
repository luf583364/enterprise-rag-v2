# macOS 本机功能启用与重启

负责人要求：启用当前具备依赖的本地功能并重启后端。原问题是新机器只复制安全模板，
`FF_V2_UI=false` 等开关阻止管理页面调用；账号存在也不能替代能力开关。

## 生效配置

根 `.env` 启用 72 个既有布尔开关，完整集合镜像到忽略的
`apps/api/config/application.local.yaml`；全部 106 个开关名称核对一致。
`.env.example` 与 `application.example.yaml` 继续保留安全默认值。
没有新增运行时能力、修改默认合同、放宽 Evidence 验证或伪造模型结果。

| 范围 | 主要启用开关（完整集合以本机 `.env` / YAML 为准） |
|---|---|
| 知识库与文档管理 | `FF_V2_UI`、`TABLE_FACTS`、`KNOWLEDGE_BASE_RELEASE_PIPELINE`、`KNOWLEDGE_BASE_PROFILE_AUTODRAFT`、`KNOWLEDGE_BASE_READ_VIEW`、`KB_RUNTIME_CONSOLE` |
| 本地解析 | `FF_V2_MARKDOWN_STRUCTURAL_INGESTION`、`ENHANCED_XLSX_NORMALIZATION`、`PDF_LAYOUT_NOISE_FILTER`、`IDENTIFIER_HYBRID_RETRIEVAL` |
| 自有会话和附件 | `FF_V2_SERVER_SESSION_MEMORY`、`CHAT_ATTACHMENTS_V1`、`CHAT_ATTACHMENT_ASYNC_JOBS`、`CHAT_ATTACHMENT_CATALOG`、`CONTEXT_BUDGET_ASSEMBLY` |
| 路由、证据和交付基础 | `FF_V2_QUERY_ENVELOPE_V1`、`GOAL_ROUTING_V1`、`ROUTE_PLAN_V1`、`DOCUMENT_RAG_PRIMARY_V1`、`ANALYSIS_DIRECTIVE_V1`、`DELIVERY_VIEW_MODEL_V1`、`DELIVERY_VIEW_SSE_V1`、多目标及固定 E0 基础开关 |
| 权限及审计 | `FF_V2_RESOURCE_AUTHORIZATION_V2`、`ENTERPRISE_RESOURCE_AUTHORIZATION_V1`、`AUTHORIZED_SCOPE_GRANT`、`OBSERVABILITY`、`TRACE_LINEAGE`、`RESTRICTED_REPLAY` |
| 模型配置管理 | `FF_V2_MODEL_ACCESS_V1`；只提供管理能力，不代表任何模型已配置或可调用 |

表中首项后的缩写同样使用 `FF_V2_` 前缀。切换
`PERSISTENCE_BACKEND=sqlite`、`SERVER_SESSION_MEMORY_MODE=primary`、
`FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE=enforce`，保留现有本地账号及数据库。
为模型凭据、受限回放、路由续接生成三个独立 AES 密钥，仅保存在权限 `600` 的 `.env`。

通过原有角色管理 API 创建并分配 `local-model-configuration` 自定义角色，仅含
`model_access.read/manage/publish`。角色创建及指派由原服务写审计；没有授予资料查询、
外部模型使用或网络外发权限，没有更改 BUILTIN 角色。

## 保持关闭的依赖

- 没有 GLM/Embedding/OCR 密钥或已发布模型连接：查询理解大脑、统一聊天入口、知识语义分析、
  附件全文/定向模型分析、自动短标题、语义选库和重排继续关闭。`CHAT_API` 及编排基础可启用，
  但前端 `workspace_mode=auto` 的普通问答仍受统一入口关闭拦截，不能宣称聊天已可用。
  知识库发布也仍需真实的 Embedding Provider，不降级绕过原有 provider 要求。
- 没有销售/物流业务库连接、批准绑定与数据：数据库查询、经营分析、标准报表及定时计划继续关闭。
- 没有受控网络连接、搜索服务及相关许可：联网搜索、AIHOT 和回答方式切换继续关闭。
- PDF 导出缺少 Playwright Chromium。尝试安装时下载进度缓慢，停止本次可选下载，
  `FF_V2_REPORT_PDF=false`；普通 PDF 文本解析不依赖浏览器，不受影响。
- MCP 适配器尚未安装、配置及核验，保持关闭；模型候选观察开关保持关闭。

## 验证和进程

配置、会话记忆、请求信封、KB 快照/目录、受限回放、模型管理、权限开关、Goal 执行、
附件目录及健康检查的 11 个既有测试文件共 62 项通过。
实际本地配置额外核对全部名称、值、中文注释、SQLite URL 与 YAML 镜像同步。
以正常 dotenv 加载方式成功构造真实 `Container`，没有使用测试替身替代服务就绪证明。

重启前确认原监督进程属于本仓库，只向该监督进程发送终止信号；它清理原 API/Vite。
再通过 Terminal 打开既有本地启动入口，API `/readyz` 与前端 `/login` 均返回 200，
服务保留运行，API 使用 `--no-reload`。

使用原管理员账号，经 Vite 代理验证以下实际入口返回 200：登录、知识库列表与可读目录、
管理概览、知识库运行态、会话列表、角色、部门、资源权限解释、Skill 目录/快捷入口、
模型提供方/草稿/目的地列表、我的附件目录。创建临时自有会话后，附件列表、附件能力和
会话记忆能力接口返回 200；验证会话随后删除。普通聊天 auto 请求返回统一入口关闭的
明确 503，记录为缺模型的限制，不计为通过。大模型、真实知识库发布、业务数据与全量回归未验收。

本次负责人对“页面、账号、能力开关和外部依赖分别决定可用性”的理解尚未单独核对；
后续配置真实模型后，应通过一次自有资料上传、审核发布和授权问答验证整条链路。

## 生效与回退

开关已经落入 `.env` 并通过重启生效；后续修改依赖/模型/后端配置需要再次停止并启动本地入口。
启用前配置与 SQLite 一致性副本位于
`logs/local-startup/before-activation-20261015-191628/`，目录权限 `700`，文件 `600`，不提交。
回退时关闭对应 `.env` 开关并同步 local YAML 后重启；不要绕过依赖校验或关闭数据控制来维持不完整组合。
保留数据库、附件及三个独立密钥，避免已有加密记录不可读；不删除数据库或恢复备份覆盖后续用户数据。
模型管理权限可通过原角色管理 API 撤销该自定义角色的指派，不改用户的原管理员角色。

## 后续：恢复普通云端对话

负责人反馈对话页显示“回答方式暂时无法确认”。真实 API 验证得到
`GET /api/model-access/v1/availability -> 503 network_policy_unavailable`；
普通 auto 请求最初还受统一聊天入口关闭拦截。继续沿运行链核对后发现：

- `.env` 已有云端 GLM 密钥，配置的回答模型为 `glm-5.1`；先前“缺模型密钥”的记录
  不再代表当前配置。当前本机受控模型管理的草稿、发布版本及目的地仍为空，
  环境变量中的云端模型配置和该发布库是两个不同入口。
- `FF_V2_UNIFIED_CHAT_INGRESS_V1` 及它必需的
  `FF_V2_QUERY_UNDERSTANDING_BRAIN_V1` 仍关闭。
- 没有有效运行快照；生成后 API 仍找不到，因为相对路径 `./data/releases`
  会随 API 的 `apps/api` 工作目录变化。
- YAML 未声明 `analytics.source_profile`，RuntimeSnapshot 按既有合同拒绝冻结。

两个既有开关在 `.env` 及 local YAML 同步为 `true`，中文注释沿用已有完整说明；
示例配置继续默认关闭。将 `.env` 的 `RELEASE_MANIFEST_DIR` 设为本仓库
`data/releases` 的绝对路径，在 local YAML 显式声明既有隔离验证范围 `smoke`，
未连接生产业务库。用原 `scripts/release/snapshot.py` 生成并激活本机快照
`rel-20261015-115049`，重启后接口恢复 200。启动器首次创建环境时也固定快照绝对路径，
既有 `.env` 不会被覆盖。没有新建能力或改变 API、SSE、权限及证据合同。

真实 Safari 对话页发送“你好，请用一句话介绍你能提供哪些帮助。”，收到云端助手回答；
再通过 API 读回完整用户/助手消息，服务端会话 revision 从 0 变为 2、状态为 ready。
保留“本机云端对话验证”会话供负责人复查。切换能力继续关闭，普通文本沿既有兼容模型路径；
前端将这种明确关闭状态标为“回答方式切换未开放”，服务故障仍显示不可用并保留重试。

连续对话另有一条未通过：追问“我刚才让你用几句话介绍帮助？只回答数量。”，
路由日志识别 `conversation.social_reply`，最终却回复“需要更多信息才能回答，请补充你想追问的对象。”。
两轮共四条消息已持久化，revision 为 4、状态 ready；这是回忆式追问的语义/上下文问题，
不能把收发成功算为多轮理解通过。原始输入输出保留在上述自有验证会话与本机日志，
未写入冻结评估或训练集，也未针对单个问法修改核心路由。

验证：启动器 10 项、前端相关 79 项、运行快照/开关/聊天入口/理解提示定向后端测试、
路由门禁回归 3 项通过；前端类型检查与生产构建、Ruff、配置镜像/安全默认值核对通过。
未运行全量后端/前端测试，知识库发布、附件分析、生产查询及联网搜索未验收。

此次解决的是本机普通云端文本对话入口不可用，非生产发布或阶段切换。
开关依赖已有云端 GLM 配置、可信请求/Goal/ScopeGrant/Pending/RoutePlan、持久会话、
有效运行快照和显式 data profile，配置改变需重启 API。回退时将两个开关同步关闭并重启；
配置改动前副本在 `logs/local-startup/before-chat-recovery-20261015-194713/`，不要覆盖后续用户数据。
负责人对“云端密钥、模型发布库与运行快照各自作用”的独立判断尚未确认；
仍需 AI 协助的点是知识/附件路径是否具备依赖，下一步应以授权资料完成真实上传及问答核对。
