# enterprise-rag-v2 本地能力事实清单（2026-10-19）

用途：与 DSH / OpenClaw 按能力对照的本地证据底稿。按当前共享工作区读取；不是发布清单、完整安全审计或在线可用性证明。

已读取最新 AGENTS.md；AOCI 暂停，不调用。没有修改业务代码、配置、索引，没有访问客户数据库，没有调用外部模型，没有上传工程或客户内容。本次复核仅修订四份研究报告并保留核对缓存。工作区有大量其他任务未提交修改，`git HEAD=0b04d77c` 不能代表全部下述实现。

## 标记与证据强度

- **I**：实现有当前调用方/注册入口，仍需在线业务验收；不以源码存在宣称在线成功。
- **C**：实现存在，但当前读取配置不满足某前提，或调用路径仅覆盖有限场景。
- **P**：找到设计/合同，不能据此宣称运行能力已经实现。
- **N**：在本文声明的源码范围没有找到相应实现；不证明所有外部系统或其他仓库绝对不存在。
- **R/C**：原入口或实现部分移除，但其他端仍有实现；必须分别说明现存代码、接线与运行包，不能概括为整个产品已经删除。

表内 I/C 仍全部具有 **T（需真实验收）** 限制。本次没有新增测试或重跑历史测试；引用旧报告时会明确是历史证据。

## 当前配置核对（仅非敏感元数据）

复核按桌面启动的加载顺序，在 `apps/api` 的独立短生命周期进程中先执行 `load_dotenv(repo / '.env', override=False)`，再调用 `get_settings().flags`、`get_app_config()`、`build_query_catalog` 与 `with_order_range_catalog`。没有构造 Container、连接数据库或输出凭据。

原探针未显式复现 dotenv bootstrap，方法不充分；复核后安全输出仍为 `V2_CONFIG_FILE` 加载前后均无覆盖、profile=`validation_snapshot`、范围及依赖开关组合为 true、基础和扩展后 lookup/analytics 均为 0、范围查询未注册。**数值结论未改变；这是按启动顺序的新进程探针，不是正在运行的 API 配置取证。**

- `resource_authorization_runtime_mode=enforce`；身份/资源授权、网络模式、服务端记忆、多目标路由/执行、Evidence、语义分析、交付视图、本地 KB 发布/快照等有关开关为 true。
- `global_kb_rerank_v1=true`，reranker `enabled=true, shadow=false`。这表明配置意图，不能证明某请求调用了重排。
- **`governed_order_range_lookup_v1=true`**，与 10 月 17 日早期报告的 false 已不同。
- 当前独立进程探针 读取的 `analytics.source_profile=validation_snapshot`；固定订单范围实现要求 `or-ep-operational.v1`。
- 实际调用 `build_query_catalog(get_app_config())` 返回 0 个 lookup、0 个 analytics 项；将其交给 `with_order_range_catalog` 仍没有注册范围查询。不能从环境开关 true 推断该工具可执行。没有核对已运行桌面/API 进程使用的配置，不能断言在线请求同样采用这份配置。
- 已配置数据库类型集合包含 `oracle+oracledb`。只读取类型，没有输出主机、用户名、口令或连接串。
- `skill_package_ingress_v1=false`、`model_environment_sync_v1=false`、`aihot_read_v1=false`、`governed_logistics_reports_v1=false`；对应实现不应直接算在线可用。

配置入口：[app_config.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/core/app_config.py:1)、[Container](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:520)、[FeatureFlags](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/core/config.py:36)。

## 1. 身份、职责权限和数据控制

| ID | 细项 / 状态 | 当前实现与边界 | 本地溯源（绝对路径、行/符号） |
|---|---|---|---|
| L01 | 登录与会话 **I** | 用户名/密码、会话 Cookie、登出、自助改密和会话撤销；API 已注册。不是仅前端 admin 标记。 | [identity.py:87](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/identity.py:87) `login`；[main.py:132](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/main.py:132) |
| L02 | 用户生命周期 **I** | 用户目录、编辑、停用/恢复、归档/还原、清除前提、重置密码和自助偏好接口。清除受既有检查约束。 | [identity.py:346](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/identity.py:346) `list_users`，`:403` 以后管理员操作 |
| L03 | 自定义角色与能力 **I** | 角色 CRUD/启停、capability 列表与赋值、用户角色有效期/撤销及变更预览。操作能力与资源可见范围分开。 | [roles.py:58](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/roles.py:58)；`:180 set_role_capabilities`，`:244 assign_user_role` |
| L04 | 部门成员 **I** | 部门创建/修改、主部门指定/清除；资源授权再消费部门身份。不能自动等同职位级别拥有全公司数据。 | [departments.py:60](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/departments.py:60)；`:121 set_primary_department` |
| L05 | 资源授权与解释 **I** | 资源授权读、v1/v2 对照、grant 预览，runtime 有 legacy/shadow/enforce；本地意图为 enforce。请求范围与已有授权求交。 | [resource_authorization.py:79](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/resource_authorization.py:79)；[resource_authorization_runtime_service.py:28](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/resource_authorization_runtime_service.py:28) |
| L06 | KB/文档/数据库 query 授权 **I** | API 对 KB、数据库数据源与受管查询分别设 capability 和 grant；ScopeGrant 绑定请求/版本/actor。不是“选了库就获得读权限”。 | [main.py:143](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/main.py:143)；[database_access.py:57](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/database_access.py:57)；[authorized_scope_service.py:163](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/authorized_scope_service.py:163) |
| L07 | 行/字段策略 **C** | 已有 Query Catalog `row_filters/role_fields` 和 SQL 编译消费。通用/Goal 数据库入口遇未解析 `row_policy_refs/field_policy_refs` 显式拒绝；不能称所有部门的任意动态行字段政策已覆盖。LF 分析有另外的受管策略闭合。 | [sql_builder.py:59](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/db/sql_builder.py:59) `compile_lookup_parameters`；[database_query_access.py:98](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/database_query_access.py:98)；[goal_database_query_access.py:117](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/goal_database_query_access.py:117) |
| L08 | 主体/来源/版本绑定 **I** | 受管实体注册、来源绑定、文档精确身份、授权派生/确认；用户文字或模型不能创造来源关系。每条业务绑定仍需负责人确认。 | [authorized_scope_service.py:291](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/authorized_scope_service.py:291)；[goal_database_query_access.py:56](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/goal_database_query_access.py:56) |
| L09 | 只读 SQL 和查询目录 **I/C** | Oracle SELECT 校验、只读事务、字段/行数/字节/超时预算；MySQL executor 同在 factory。只有已注册、授权、参数合法的查询可执行，不是任意 NL2SQL。当前独立进程探针 查询目录为空。 | [oracle_executor.py:206](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/db/oracle_executor.py:206)；`:391 _validate_governed_select`；[sql_builder.py:185](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/db/sql_builder.py:185) |
| L10 | 模型外发授权 **I** | source/version、用途、目标/接收方和外发 grant 独立管理；chat 先准备模型与安全历史再执行。能读资料不等于能向任意云模型发送。 | [network_grants.py:305](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/network_grants.py:305)；[chat.py:453](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/chat.py:453) `prepare_chat_models` |
| L11 | 审计/授权复核 **I** | 请求记录、审计、权限解释及操作详情有 capability 门禁；执行前与证据/交付前均有重验入口。需实测撤权时序。 | [operations.py:81](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/operations.py:81)；[observability.py:109](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/observability.py:109)；[agent_tools.py:925](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/agent_tools.py:925) |
| L12 | 企业 SSO/MFA **N** | 对 api/application/infrastructure/identity 范围检索未找到 OIDC/SAML/LDAP/TOTP 的接入链。当前凭据登录不等于企业统一身份已联通。是否首版必需由实际身份环境决定。 | [identity.py:1](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/identity.py:1) 当前入口；检索范围见文末 |

## 2. Query、连续对话和路由

| ID | 细项 / 状态 | 当前实现与边界 | 本地溯源 |
|---|---|---|---|
| L13 | 服务端短期记忆与上下文 **I** | 服务器会话、context packet、预算组装和历史选择已经在 Query 路由使用。不能再为 Executor 建第二套记忆。 | [chat_service.py:373](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_service.py:373) 入口注入；[agent.py:53](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/context/agent.py:53) `ConversationQueryAgent.plan` |
| L14 | 按需改写与保真校验 **I** | QueryPlan 有 pass_through/rewrite/memory_read/clarify；pass_through 要保持原句，存在确定性槽位追问复用。不是每轮固定改写。真实模糊输入表现仍需评测。 | [query_plan.py:66](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/context/query_plan.py:66)；`:83 validate_action_contract`；[agent.py:297](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/context/agent.py:297) |
| L15 | 主体澄清与恢复原目标 **I** | 主体回复 preflight、pending state、文档身份澄清、连续目标续接当前有调用。不是每次补公司名从零问介绍。 | [route_plan_service.py:248](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/route_plan_service.py:248)；`:692 open_subject_clarification`、`:1144 _advance_goal_slots` |
| L16 | 日期/牌号/订单确定性槽位 **I** | 编号/牌号和时间约束优先于模型，日期不足可以澄清；受管查询消费确认的结构化参数。不能用文件名日期、交期猜订单日期。 | [order_range_query.py:119](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/db/order_range_query.py:119) `build_order_range_query`；[slots.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/db/slots.py) `extract_slots` |
| L17 | 多目标与受权选源 **I** | Goal registry、语义理解、确定性 resolution、授权交集、RoutePlan 验证、实际 capability resolver；目标存在不保证运行工具就绪。 | [container.py:1247](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:1247)；`:1307 GoalRoutingService`、`:1459 GoalExecutionResolver` |
| L18 | 普通知识/闲聊 **I** | 当前有 direct social_reply 路由和真实 generator 调用，stream_generate 或 generate；模型未配置时明确退化。不应引用旧 ledger 称 stub。 | [goal_execution_resolver.py:345](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/goal_execution_resolver.py:345)；[chat_service.py:333](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_service.py:333) `_generate_reply`，`:3396` 调用 |
| L19 | 历史召回/原问题反馈 **I** | memory_read 单独执行模式；反馈与主体替换由不同 plan 处理。其改写保真测试存在，但本次没有重新执行。 | [query_plan.py:139](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/context/query_plan.py:139)；[agent.py:208](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/context/agent.py:208) `_normalize_feedback_plan` |

## 3. 工具、编排、恢复及扩展

| ID | 细项 / 状态 | 当前实现与边界 | 本地溯源 |
|---|---|---|---|
| L20 | 单一 DAG 调度 **I** | ready/dependency/budget/timeout/cancellation 共用调度循环；V1/V2/Goals 适配。已有并发工具工作，不必先迁完 LangGraph 才支持 Agent。 | [plan_executor.py:164](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/plan_executor.py:164)，`:532 _run_scheduler` |
| L21 | 预算、重试、取消 **I** | 最大调用数、总时长、节点超时、授权校验、有限恢复；等待授权返回后再核取消的缺口已有修复记录。正在执行的同步提供商工作不保证立即停止。 | [plan_executor.py:405](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/plan_executor.py:405)，`:547` 恢复预算；[agent_tools.py:771](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/agent_tools.py:771) `require_active` |
| L22 | 类型化工具结果 **I** | result envelope 有 request/trace/actor/release、Goal/node、范围 hash、来源版本、错误及限制，接 Evidence 准入。不是仅一个模型可读字符串。 | [goal_execution_result.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/agent_run/goal_execution_result.py) `GoalToolResultV1`；[chat.py:596](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/chat.py:596) |
| L23 | 工具依赖结果消费 **C** | 文档目录→知识检索已消费精确文档身份；当前每 KB 一个文档，多文档依赖明确拒绝。不能泛称任意工具输出可随意成为下游参数。 | [agent_tools.py:848](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/agent_tools.py:848)；[2026-10-17 审查](E:/TraeWorkStation/enterprise-rag-v2/docs/reports/2026-10-17-tool-invocation-chain-audit.md:44) |
| L24 | 有界故障恢复 **C** | 知识检索暂时故障在原请求一次预算内改串行读取，保留原查询/权限/版本；不是自由换库、换主体和任意规划。 | [plan_executor.py:547](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/plan_executor.py:547)；[修复记录](E:/TraeWorkStation/enterprise-rag-v2/docs/reports/2026-10-17-tool-invocation-chain-audit.md:115) |
| L25 | 幂等与续接 **C** | 请求内有界内存重放、TTL、结果校验；Goal 澄清有持久化续接存储。不能把请求缓存等同进程崩溃后任意长期任务恢复。 | [current_orchestration_runtime.py:64](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/current_orchestration_runtime.py:64)；`:94 _replay`、`:118 _goal_replay`；[container.py:1361](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:1361) |
| L26 | Skill catalog/快捷入口 **I/C** | 内置固定 catalog、pin 和已注册只读能力；聊天快捷入口仅表达请求，不授予权限。动态包入口本地开关关闭；不是 OpenClaw 任意插件市场。 | [skill_catalog_provider.py:52](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/skill_catalog_provider.py:52)；`:146 get_builtin_skill_catalog_provider`；[skill_catalog.py:87](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/skill_catalog.py:87) |
| L27 | 通用 Shell/电脑操作工具 **N** | 当前工具注册/skill catalog/应用适配检索未找到面向业务 Agent 的任意 shell、任意文件系统、桌面点击、浏览器动作工具。后台内部用 Playwright 渲染/搜索不是开放电脑控制。首版只读查询不以此作为缺陷。 | [container.py:1751](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:1751) 工具注册；[skill_catalog_provider.py:146](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/skill_catalog_provider.py:146) |

## 4. 知识库入库、索引和检索

| ID | 细项 / 状态 | 当前实现与边界 | 本地溯源 |
|---|---|---|---|
| L28 | 文件入库与异步状态 **I** | upload/change job、替换/重命名、幂等、处理状态、候选版本；成功上传不等于可检索版本激活。 | [documents.py:79](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/documents.py:79)，`:224 replace_file`、`:740 get_job`；[container.py:737](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:737) |
| L29 | DOCX/XLSX/PDF/TXT/Markdown **I** | 当前工厂注册真实 DOCX、XLSX、text-first/advanced PDF、结构 Markdown 和文本 parser；不能只按默认 ParserRouter 的旧说明推断无 OCR。 | [factory.py:116](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/ocr/factory.py:116) `build_parser_router`；[container.py:41](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:41) |
| L30 | OCR/扫描 PDF/图片 **C** | published purpose OCR proxy、GLM/RapidOCR 适配，缺提供商有 needs_ocr 终态；需 OCR 模型发布、外发授权或本地依赖。不是所有扫描表格都已可靠结构化。 | [factory.py:38](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/ocr/factory.py:38) `build_ocr_engine`；[advanced.py:80](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/ingestion/parsers/advanced.py:80) |
| L31 | PDF 表格与 Excel 归一化 **C** | PyMuPDF/pdfplumber 可选表格提取；XLSX 增强归一化。Docling/Unstructured 的旧结构 parser 仍为显式未实现接缝，不能当当前默认。复杂合并/跨页表格要专门验。 | [factory.py:85](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/ocr/factory.py:85)；[concrete.py:20](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/ingestion/parsers/concrete.py:20) |
| L32 | 候选索引/发布/回退 **I** | 内容版本、候选 artifact、active release CAS、发布验证、rollback，查询请求固定快照。不是修改 chunk_size 后旧索引自动变更。 | [container.py:689](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:689)；[knowledge_base_release_service.py:81](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/knowledge_base_release_service.py:81) |
| L33 | 多库与指定文档检索 **I** | 授权可读 KB 目录、Profile 选库、snapshot、文档过滤进入真实检索。库数、字段范围与索引健康仍要依数据实测。 | [container.py:1392](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:1392)；[agent_tools.py:756](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/agent_tools.py:756) |
| L34 | 混合召回/编号保护/重排 **I** | RetrievalService 的候选预算、编号精确命中保护、多库 RRF/去重/全局一次重排与上下文选择均有调用。CrossEncoder 或 published purpose rerank；本地启用非 shadow。某条请求实际调用多少需 trace。 | [retrieval_service.py:124](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/retrieval_service.py:124)，`:418 finalize_multi_kb`；[container.py:979](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:979) |
| L35 | 文档目录/固定版本全文 **I/C** | 目录和指定全文 Goal 已注册；二进制全文 parser 和版本/用途/授权检查当前在工作区。全文大输入仍受预算，不是无限全文阅读。 | [container.py:1804](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:1804)；`:1836 KnowledgeRevisionFullTextReader`；[full_revision.py:38](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/ingestion/parsers/full_revision.py:38) |
| L36 | JSON/ERP/MES/OA 作为 KB 自动入库 **N** | 已检索 ParserRouter 和当前 upload 类型，未见 JSON 结构 schema/ERP/MES/OA 专用业务解析链；不能把所有 JSON 当文章文本即称数据中台。 | [factory.py:116](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/ocr/factory.py:116)；[chat_attachment_service.py:52](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_attachment_service.py:52) |

## 5. Evidence、Analysis、交付和报告

| ID | 细项 / 状态 | 当前实现与边界 | 本地溯源 |
|---|---|---|---|
| L37 | Evidence 准入/标准化 **I** | 执行结果身份、grant、来源/版本/主体等准入，工具异构输出转受管证据。Goal 与 analytics 分别适配同一五层边界。 | [evidence_assembler.py:87](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/evidence_assembler.py:87)，`:714 ingest`；[chat_service.py:1000](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_service.py:1000) |
| L38 | 去重/冲突/覆盖/充分性 **I/C** | 标准 bundle 调用去重、冲突、coverage；比较键保守绑定来源与版本，条目覆盖不自动等于七个请求字段完备。跨源未比较不能声称一致。 | [evidence_assembler.py:751](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/evidence_assembler.py:751)；[conflicts.py:83](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/evidence/conflicts.py:83) |
| L39 | 有界补证/无进展停止 **C** | 已有 Evidence→Execution 的 Delta 合同和编排，原范围/预算内复用，非无限研究循环。各 Goal 接线/可恢复缺项不同；不能声称成功检索后已支持任意改写再查。 | [execution_evidence_orchestrator.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/execution_evidence_orchestrator.py)；[evidence_sufficiency_delta_v1.md](E:/TraeWorkStation/enterprise-rag-v2/docs/api/evidence_sufficiency_delta_v1.md) |
| L40 | 缺字段/截断→部分交付 **I** | 最新共享代码 has_known_gaps、partial；已有记录/引用保留，依赖完整结果的报告阻塞。之前 10/17 的 216 定向测试是历史报告，本次没重跑。 | [goal_business_analysis.py:32](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/agent_run/goal_business_analysis.py:32)；[实施记录](E:/TraeWorkStation/enterprise-rag-v2/docs/reports/2026-10-17-evidence-layer-interface-review.md:125) |
| L41 | 逐字段原因/集合完整性/阅读视图 **P** | 业务记录逐请求字段的详细缺失原因、集合完整性证明和小粒度模型阅读视图仍在待审 ADR；聚合指标已有 `missing_reason/previous_missing_reason`，不能说全系统都没有缺失原因；不能把待审字段当已接通。现有缺项和截断修复可复用。 | [2026-10-17 Evidence ADR](E:/TraeWorkStation/enterprise-rag-v2/docs/decisions/2026-10-17-evidence-completeness-and-reading-view-v1.md) |
| L42 | Claim/数字核验 **I** | Analysis 只消费获准 evidence，候选事实、计算、比较、语义/原文核验，拒绝无依据事实。不是检索到文档直接交模型自由总结。 | [claim_verifier_v2.py:82](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/claim_verifier_v2.py:82)；[goal_document_analysis.py:329](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/goal_document_analysis.py:329) |
| L43 | 答案完整性/调用上限 **I/C** | 已有确定性要求和 verified claims 覆盖检查，strict/allow_limited、格式修正和总调用预算；性能/业务准确率待测。 | [goal_document_analysis.py:428](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/goal_document_analysis.py:428)；[Analysis ADR](E:/TraeWorkStation/enterprise-rag-v2/docs/decisions/2026-10-17-analysis-quality-and-bounded-calls-v1.md) |
| L44 | 类型化交付与统一引用 **I** | Delivery view model、表格/图表/指标/叙述/引用/资源块，SSE 到前端 renderer；前端不再凭自由文本猜业务结构。 | [chat.py:528](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/chat.py:528)；[AnswerViewRenderer.vue](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/delivery/AnswerViewRenderer.vue) |
| L45 | HTML/PDF/XLSX/CSV 报告 **I/C** | 报告生成、预览、导出与下载有权限和完整性检查；各种格式适用载荷不同，PDF 依运行浏览器/renderer。 | [reports.py:287](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/reports.py:287)，`:349 export_report`、`:925 preview_report_html`；[report_render_service.py:22](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/report_render_service.py:22) |
| L46 | 定时报告与站内通知 **I/C** | durable schedule、预览/激活/暂停/补发、历史、按当前接收人权限再授权、站内通知；worker 运行需另外确认。物流标准报告开关关闭不代表所有报告未做。 | [report_schedules.py:44](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/report_schedules.py:44)；[report_schedule_worker.py:13](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/report_schedule_worker.py:13)；[report_in_app_delivery.py:47](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/report_in_app_delivery.py:47) |

## 6. 结构化数据、语义层和 BI

| ID | 细项 / 状态 | 当前实现与边界 | 本地溯源 |
|---|---|---|---|
| L47 | Oracle/MySQL 接入适配 **I/C** | 两类 executor 与受管查询编译器已有；只有数据源配置、目录/绑定、权限、只读账户齐全才可执行。不是开一个 host 就任意查全库。 | [db/factory.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/db/factory.py) `build_sql_executor`；[container.py:1504](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:1504) |
| L48 | 单订单业务查询 **C** | GoalBusinessLookupTool、DBService 和 RD/目录/角色/当前授权复核已接；当前独立进程探针 目录为空，不能宣称该配置可查真实订单。 | [container.py:1787](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:1787)；[goal_database_query_access.py:56](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/goal_database_query_access.py:56) |
| L49 | 牌号+日期范围+指定字段 **C** | 新范围参数、固定 SQL、主明细粒度、缺字段/上限证明已存在；仅 `or-ep-operational.v1` profile 注册。当前 flag=true 但 profile 不满足，纯函数确认不注册。不是老报告“完全未实现”，也不是“现在可用”。 | [container.py:1023](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:1023)；[order_range_catalog.py:95](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/db/order_range_catalog.py:95)；[order_range_query.py:14](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/db/order_range_query.py:14) |
| L50 | 受管指标/维度/状态/时间角色 **I/C** | V2 metric/dimension/status/time registries 和版本引用存在，并非 metric_registry 开头 smoke-only 注释所能代表。销售额、订单数、商品明细金额/数量等定义要按 profile 使用。不能把 LF 验证快照和 OR operational 混为同源。 | [metric_registry.py:291](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/analytics/metric_registry.py:291)，`:1254 governed_metric_by_id`；[dimension_registry.py:443](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/analytics/dimension_registry.py:443) |
| L51 | 数据 profile / 质量门禁 / 来源绑定 **I/C** | Container 为销售/物流 LF 注册文件型 profile、source binding、质量 gate 与 Oracle schema 指纹预检，供真实 GovernedAnalyticsToolV2 使用。仓库有 acceptance artifact；有效性/权限/最新源 schema 本次未连接验证。 | [container.py:1550](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:1550)；[lf_runtime_closure.py:386](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/lf_runtime_closure.py:386) `ExactLfRuntimeClosureProvider` |
| L52 | 描述分析/比较/趋势/排名 **I/C** | LF 五层分析主链与 ordinary chat 接入已有；历史/兼容 planner 提供汇总、趋势、排名等，不接受因果/预测冒充描述结论。多 Goal 通用工具串联统计仍不等于全部接通。 | [container.py:1513](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:1513)，`:1630 GovernedAnalyticsChatPrimary`；[planner.py:251](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/analytics/planner.py:251) |
| L53 | 产品身份→知识资料关联 **C** | 产品 master ID、源产品 ID、名称/别名、版本和 enabled 状态；registry 检查冲突，owner-governed，再做知识增强。不是同名即自动跨库 join。当前 registry 内容是否齐全未验。 | [product_identity.py:19](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/analytics/product_identity.py:19)；[product_knowledge_binding.py:23](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/analytics/product_knowledge_binding.py:23)；[container.py:1649](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/container.py:1649) |
| L54 | 图表、KPI、可分页明细 **I** | 数据分析结果有 deterministic presentation，line/bar/pie/comparison 与 table/KPI；前端有对应 typed renderer。这是分析结果展示能力。 | [presentation.py:36](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/analytics/presentation.py:36)；[DeliveryChartBlock.vue](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/delivery/DeliveryChartBlock.vue) |
| L55 | 可保存/自动刷新的业务 BI 看板 **N** | 在 router、API、domain、application/frontend 搜索，只见首页工作台和运行总览 dashboard、报告/回答图表；未见业务 dashboard definition/widget layout/filter persistence/refresh contract。已有定时报告不等于可编辑 BI 看板。 | [router/index.ts:22](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/router/index.ts:22)；[OverviewDashboardView.vue:65](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/modules/console/components/overview/OverviewDashboardView.vue:65) |
| L56 | ERP/MES/OA 专用连接器 **N** | api/application/infrastructure 当前 `.py` 检索未找到这些系统的专用连接器、业务对象/增量游标/校验接线。现有 Oracle 数据可能来自 ERP，但连接数据库不等于专用系统语义连接器。 | [db/factory.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/db/factory.py)；[source_binding.py:166](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/analytics/source_binding.py:166) |
| L57 | 通用 JSON 数据服务/中台 ETL **N/C** | 有 API DTO、模型 JSON、AIHot 特定 JSON reader；没有据此确认任意业务 JSON schema/映射/质量/增量/版本的通用采集服务。AIHot 为外部新闻特定格式且开关关闭。首期必要数据服务可复用现有语义/权限，不应追求通用 ETL。 | [aihot_read_tool.py:64](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/aihot_read_tool.py:64)，`:321 decode_aihot_result` |
| L58 | Webhook/工业协议输入 **N** | api/application/infrastructure 当前范围未见面向 ERP/MES/OA 的 webhook、CDC、MQTT/OPC-UA/Modbus 接入。JSON 本身是格式，不是同步/质量能力。是否需要取决于后续数据服务边界。 | 检索范围：`E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/{api,application,infrastructure}` 的 `.py`；既有 [main.py:131](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/main.py:131) 路由注册 |

## 7. 前端和多模态小能力

| ID | 细项 / 状态 | 当前实现与边界 | 本地溯源 |
|---|---|---|---|
| L59 | 上传/拖放/粘贴图片 **I** | composer 接收 PNG/JPEG 剪贴板，拖放和文件选择经既有校验→上传。粘贴图片与程序主动截屏是两个功能。 | [DialogueComposer.vue:135](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/dialogue/DialogueComposer.vue:135)，`:364 drop`；[DialogueView.vue:670](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/views/DialogueView.vue:670) `uploadAttachment` |
| L60 | 输入框主动截图 **R/C** | Web 的 `captureScreenshot.ts` 与测试已删除，当前未见 `dheScreenCapture` UI 消费者；Electron 原生截图和 preload bridge 仍在，有聚焦/可信窗口、来源及主 frame 校验、屏幕或窗口选择与取消处理。属于“桌面实现保留、当前聊天入口未接通”，不是整个产品截图删除，也不是已验收可用。系统截图后粘贴见 L59。 | [main.mjs](E:/TraeWorkStation/enterprise-rag-v2/apps/desktop/src/main.mjs:176)；[screen-capture.mjs](E:/TraeWorkStation/enterprise-rag-v2/apps/desktop/src/desktop/screen-capture.mjs:4)；[preload.cjs](E:/TraeWorkStation/enterprise-rag-v2/apps/desktop/src/preload.cjs:5)；[DialogueComposer.vue](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/dialogue/DialogueComposer.vue) |
| L61 | 附件缩略图/元信息/处理状态 **I** | 图片置编辑区上方；uploading/processing/ready/error、移除/重试、ready refs 才可发送，元信息与状态分开；上传成功不等于解析完成。 | [DialogueComposer.vue:178](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/dialogue/DialogueComposer.vue:178)，`:388 attachment-list` |
| L62 | 会话附件目录/预览/下载/删除 **I** | actor/session 作用域、受控原件 URL；前端预览和删除进入 API；有异步 job、重处理、分析复用和定点/全文两类路径。需外发/模型授权。 | [DialogueView.vue:574](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/views/DialogueView.vue:574)；[chat_attachment_service.py:313](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/chat_attachment_service.py:313) |
| L63 | 对话目录/历史导航 **I** | 默认关闭，固定 304×392px（窄屏受限），点击跳到原问题；补充条件有子项，Escape 收起。不是左侧会话历史列表的同一组件。 | [ChatContainer.vue:62](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/ChatContainer.vue:62)，`:252 aside`、`:322 width/height` |
| L64 | 活动状态/处理时间/停止 **I/C** | ExecutionTaskProgress 和消息状态动画，按当前请求与终态判定；有阶段和计时。前端停止不保证同步模型请求硬中断；需与 L21 联合验证。 | [ExecutionTaskProgress.vue](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/ExecutionTaskProgress.vue)；[MessageBubble.vue](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/MessageBubble.vue) |
| L65 | Footer 复制/赞踩/更多 **I/C** | 统一 Footer 复用；点赞反对按此前已确认仅本页可撤销标记，不得声称提交后端反馈。bad-case 后端有独立审核机制。 | [AnswerFooter.vue](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/AnswerFooter.vue)；[observability.py:121](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/observability.py:121) |
| L66 | 流式文本/Markdown/数学表格 **I** | Vue store、SSE parser、streaming composable 和安全 Markdown；源码已有抖动修复测试。样式与代码存在不证明所有移动设备/浏览器都验收。 | [useStreamingText.ts](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/composables/useStreamingText.ts)；[sseParser.ts](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/utils/sseParser.ts)；[SafeMarkdownContent.vue](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/chat-home/SafeMarkdownContent.vue) |
| L67 | 语音/视频/设备控制 **N** | 此次 composer、chat APIs、工具注册与模型用途检索未找到语音输入/TTS、实时视频、摄像头或设备控制接入。图片/OCR 不能代指所有多模态。只读销售闭环不因缺这些失效。 | [DialogueComposer.vue](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/dialogue/DialogueComposer.vue)；[model_access/catalog.py:94](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/model_access/catalog.py:94) |
| L77 | 待发消息队列/编辑/暂停 **I/C** | 当前 DialogueView 明确启用 queue，回答期间纯文本暂存、完成后派发，支持编辑/删除/恢复，绑定 network revision；是当前页按会话的前端队列，不是服务端持久化任务队列。 | [DialogueView.vue:1145](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/views/DialogueView.vue:1145)；[dialogue.ts:605](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/stores/dialogue.ts:605) `queueMessage`、`:653 dispatchQueuedMessage` |
| L78 | 会话 CRUD/标题/历史恢复 **I** | 有服务端 actor 隔离的列表、创建、重命名、删除、标题建议、消息读取、memory capability 与 pending-task 投影；不是仅 localStorage 模拟。历史重放要遵守授权和版本。 | [sessions.py:244](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/sessions.py:244)；`:376 suggest_conversation_title`、`:453 list_messages`；[server_memory_service.py:66](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/server_memory_service.py:66) |

## 8. 模型接入、联网和运维/评测

| ID | 细项 / 状态 | 当前实现与边界 | 本地溯源 |
|---|---|---|---|
| L68 | 模型供应商/兼容适配 **I** | 维护 provider catalog：GLM、Ollama、OpenAI-compatible、Jina 等，兼容供应商复用 adapter。列出品牌不证明账户有权限或所有原生特性支持。 | [catalog.py:8](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/model_access/catalog.py:8)；[model_access.py:232](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/model_access.py:232) |
| L69 | 草稿/探测/目录/发布/回退 **I** | 凭据处理、合成连接测试、模型目录刷新、验证后发布、版本回退，Embedding snapshot 冻结/激活；不是保存 API key 就自动激活。 | [model_access.py:275](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/model_access.py:275)，`:293 connection-tests`、`:332 releases`、`:377 rollback`；[model_access_service.py:266](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/model_access_service.py:266) |
| L70 | 按用途/网络选择模型 **I** | query_understanding/answer/embedding/OCR/rerank/knowledge_analysis 等用途和云/内网发布绑定；chat request 准备时加载受管 runtime。模式切换不创造源外发授权。 | [catalog.py:94](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/model_access/catalog.py:94)；[chat.py:453](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/chat.py:453) |
| L71 | 模型图标与会话模型选择 **I** | ProviderIcon 按显式 providerKey、本地内置图标或受控自定义 asset，失败显示 Server；AnswerModelPicker 使用获准选项。不是从未知 URL 自动爬 favicon。 | [ProviderIcon.vue:28](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/ui/ProviderIcon.vue:28)；[AnswerModelPicker.vue](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/dialogue/AnswerModelPicker.vue) |
| L72 | 网页搜索 **I/C** | Bing/360 搜索页面 reader，临时 Chromium、清理搜索结果、受管外发；不是开放浏览器点击任意网站。web_search 本地开关 true，真实网络/浏览器依赖本轮未验。 | [web_search_tool.py:52](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/web_search_tool.py:52)；[bing_browser.py:104](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/web_search/bing_browser.py:104) |
| L73 | 只读 MCP 管理接入 **I/C** | STDIO server 代理固定本地管理 API、检查响应 DTO/范围、记录元数据审计；文档变更另受开关/幂等/原 API 门禁。本地两个开关均 true，不代表本轮授权变更，也不是业务 Agent 已能调用任意外部 MCP Server。 | [mcp_readonly.py:63](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/mcp_readonly.py:63) `create_server`；[readonly_server.py:1](E:/TraeWorkStation/enterprise-rag-v2/scripts/mcp/readonly_server.py:1)；[config.py:47](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/core/config.py:47) |
| L74 | Trace / 运维总览 / bad-case **I** | request 详情、失败/授权诊断、trace 和 bad-case 人审流程，运行总览前端；计时区分阶段，未见本轮真实 trace。 | [observability.py:81](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/observability.py:81)；[operations.py:81](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/api/operations.py:81)；[OverviewDashboardView.vue:65](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/modules/console/components/overview/OverviewDashboardView.vue:65) |
| L75 | 限制性重放 **I/C** | 加密捕获、retention、capability-gated read、强制审计；access service 明确没有 HTTP route，仅可信管理员工具入口。不是随便重放客户正文。 | [replay_service.py:36](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/replay_service.py:36)，`:62 ReplayAccessService` |
| L76 | 回归/冻结评测/开关回退 **I** | pytest/Vitest/evaluation、功能开关 default-off 与 mirror、旧版本兼容门禁；AGENTS 禁止改冻结集/自动审核标签。机制存在不等于当前共享工作区所有门禁通过。 | [AGENTS.md](E:/TraeWorkStation/enterprise-rag-v2/AGENTS.md) review gates/iron laws；[tests/evaluation](E:/TraeWorkStation/enterprise-rag-v2/tests/evaluation) |

## 可复用强项与已证实边界

1. 企业数据控制已经覆盖身份、职责能力、资源范围、来源/版本、外发、只读执行和审计。通用 Agent 的工具 allow/deny 不应替代它。
2. Query→Execution→Evidence→Analysis→Delivery 是当前边界；受管业务查询、知识库、附件、描述分析、报告有各自真实适配，不能因某个功能不走某一旧入口就说没有实现。
3. 指标/维度、状态口径、时间角色、数据 profile、source binding、质量门禁和产品身份关联已有可复用实现；未来必要数据服务和 BI 应共享这些事实定义，但当前没有证明已存在完整业务 BI 持久化产品。
4. 订单范围能力当前是“实现有了、当前独立进程探针 配置不注册”；现有报告里“尚未实现/flag false”已过时。应先查运行配置与完整业务链，避免重复开发。
5. Web 主动截图入口移除，桌面原生截图桥仍在但当前 UI 未接通；图片粘贴/上传/预览仍有调用。不能把“入口缺失”“底层实现存在”“用户已可使用”混为一谈。
6. 当前项目明确为单企业部署，多租户 SaaS 属已批准 `OUT_OF_SCOPE`，不能在能力差距中当缺陷补建。部门/角色/资源隔离仍要保留。依据：[单企业部署 ADR](E:/TraeWorkStation/enterprise-rag-v2/docs/decisions/2026-09-01-single-enterprise-deployment-boundary-v1.md:22)。

## 二次复核补充：此前覆盖不足的横向能力

以下补充 L01/L11/L32/L41/L60/L62/L75/L76 的范围，不重复增加主表 78 项，也不自动改变其验收状态。所有结论仅限已读实现/文档；未运行桌面、迁移、删除或恢复。

| 范围 | 实际证据与边界 | 来源 |
| --- | --- | --- |
| 桌面载体与生命周期 | Electron 开发壳已有 BrowserWindow、隔离设置、导航/媒体权限约束、有限 IPC、启动与重启本地服务。README 将其定义为开发壳，package 脚本未发现生产打包/更新器；不能与签名安装、自动升级、回滚等价。开发验收截图也不是用户截图或 Agent 桌面工具。 | [main.mjs](E:/TraeWorkStation/enterprise-rag-v2/apps/desktop/src/main.mjs:100)；[launcher-process.mjs](E:/TraeWorkStation/enterprise-rag-v2/apps/desktop/src/desktop/launcher-process.mjs:18)；[README.md](E:/TraeWorkStation/enterprise-rag-v2/apps/desktop/README.md)；[package.json](E:/TraeWorkStation/enterprise-rag-v2/apps/desktop/package.json) |
| 登录与审计失败语义 | 密码使用 salted scrypt 和常量时间比较；存在登录失败锁定和会话令牌 hash。durable audit 有 fsync，但 identity record_activity 为保持登录可用会吞掉写失败；restricted replay 则有严格审计门禁。不能把“有审计”描述成所有操作都审计失败即拒绝。 | [passwords.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/identity/passwords.py:30)；[identity_service.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/identity_service.py:142)；[identity_service.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/identity_service.py:465)；[jsonl_sink.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/observability/jsonl_sink.py:28)；[replay_service.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/replay_service.py:70) |
| 迁移保护与灾备 | 启动前 SQLite 在线备份、完整性检查、副本迁移演练再迁移真实库已有实现。KB 灾备 runbook 仍是候选方案；RPO 24h/RTO 4h 是目标，未提供异地介质、密钥恢复与演练证据，不能写成已达标 SLA。 | [prepare_database.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/prepare_database.py:122)；[knowledge_base_backup_recovery_v1.md](E:/TraeWorkStation/enterprise-rag-v2/docs/runbooks/knowledge_base_backup_recovery_v1.md) |
| 保留、删除与物理擦除 | KB retention 有 inspect/execute，但当前 CLI collector=None，物理删除标记固定 False，不能声称已自动 GC。聊天附件随会话删除有撤销/清理；ReplayStore 有 purge 方法，但本轮未找到自动调度，过期拒读不等于已经擦除。应分别验活动库、索引、缓存、日志与备份。 | [knowledge_base_gc.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/cli/knowledge_base_gc.py:74)；[knowledge_base_retention_service.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/knowledge_base_retention_service.py:217)；[catalog_chat_attachment_store.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/storage/catalog_chat_attachment_store.py:221)；[sqlite_replay_store.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/infrastructure/persistence/sqlite_replay_store.py:115) |
| 缺失原因的适用合同 | AggregateMetric 已有 missing_reason/previous_missing_reason，经 normalizer 传递，统计实现可返回 no_matching_rows；这不能替代逐业务记录字段和集合完整性的待审扩展。L41 的 P 只限定该新设计范围。 | [execution_result.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/agent_run/execution_result.py:322)；[normalizers.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/evidence/normalizers.py:110)；[statistical.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/domain/analytics/statistical.py:199) |
| 可访问性与资源控制 | AppActionMenu 已有键盘导航及焦点恢复，ThinkingOrb 处理减少动效/可见性，附件状态有 aria-live；没有全产品键盘、读屏、对比度实测。请求内 DAG 预算和页内待发队列，也不能证明跨用户全局容量、排队公平性或过载背压。 | [AppActionMenu.vue](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/ui/AppActionMenu.vue:23)；[ThinkingOrb.vue](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/ThinkingOrb.vue:33)；[DialogueComposer.vue](E:/TraeWorkStation/enterprise-rag-v2/apps/web/src/components/dialogue/DialogueComposer.vue)；[plan_executor.py](E:/TraeWorkStation/enterprise-rag-v2/apps/api/app/application/plan_executor.py) |

这些发现补足产品范围，不代表已完成完整运维/安全审计。SSO/MFA、专用 ERP/MES/OA 连接器和持久业务 BI，在扩展至桌面与 runbook 的本次检索中仍未取得实现证据。

## 检索范围、未核对及风险

源码调查覆盖当前 `apps/api/app/api`、`application`、`domain`、`infrastructure`、`apps/web/src`、`apps/desktop`、启动脚本、相关 api/ADR/report/runbook。缺失项使用 `rg` 检索并检查当前入口/注册；大仓库中未逐行阅读全部文件，N 是范围限定结论。

没有启动服务、登录桌面、访问生产/客户数据库、调用付费模型、跑完整回归或验证所有历史报告。不据本表给“完成百分比”“工业级已达标”或 DSH/OpenClaw 可替代性评分。后续业务验收应固定 actor/权限、来源与数据版本、问题和输出口径，再执行销售订单→口径→分析→报告→同口径看板闭环。

本轮只完成本地事实清单；未修改运行能力。负责人对这些边界的独立理解尚未通过本轮交流核验。一个待理解点：为什么“图表能展示”和“可保存、按相同指标/授权/版本刷新的 BI 看板”是不同的产品能力。
