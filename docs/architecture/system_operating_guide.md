# 系统运行机制操作手册（当前仓库真值）

## 附件整列统计与跨来源独立问答

- 明确要求统计附件某些列的空白数时，核对单文件授权、全文开关 `FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1`、可核对行列的清单、表头和逐行引用。旧清单、缺列或超限时应见具体限制。计数口径、256 条引用预算和回退要求见[附件全文合同](../api/attachment_full_text_analysis_v1.md#whole-column-blank-counts-2026-12-24)。
- 自动路由同时查询销售和知识库时，沿用下节的分析开关和知识库访问控制。检查分项原文、实际期间和知识库授权快照。如果授权检索零命中且所有独立计算均已核验，聊天应呈现计算结果与知识缺证说明，组合交付记为 `partial`。有资料但准入失败时继续拒绝。核对[来源绑定与组合交付条件](../api/multi_goal_routing_v1.md#多目标的知识库渠道与独立计算交付2026-12-24)及 SSE、历史和引用。

## 聊天内的单月销售简报

例如“请在聊天中列出 2025 年 9 月销售月报，只给我销售订单数和销售额”。核查 v6 计划中依次只有两项目标，实际查询从 9 月 1 日到 10 月 1 日之前。正常聊天按行显示单数和金额，引用可追溯到各自的授权证据。文件模板仍包含原有三项指标。

依赖已有多目标路由和执行、语义任务上下文、销售分析工具及规则鉴权。`FF_V2_SUPERVISOR_ANALYSIS_CLARIFICATION_V1` 控制自然月答复，`FF_V2_RELATIVE_TIME_V1` 控制相对月。关闭或回退影响见[补充决定](../decisions/2026-12-21-supervisor-monthly-answer-v1.md#2026-12-24-补充决定--聊天内按指定指标汇总单月销售)。诊断时核对[绑定和交付条件](../api/route_plan_v6.md#销售月报在聊天中按指标列出)、每项目标的执行窗口、引用、事件与会话历史。

## 智能选材只读查询（4.2）

FF_V2_MATERIAL_LOOKUP_V1 默认关闭。启用后，内网独立选材问题可从原对话路由调用同机智材 HTTPS 服务，沿用已有资源授权、会话和交付事件。配置、证书、可用问法、错误和回退见[选材接入合同](../api/material_lookup_v1.md)及[架构决策](../decisions/2026-12-21-material-lookup.md)。关闭开关并重启后端即可恢复原行为。

## 普通附件的逐单月度核算

排查时先检查语义候选 `order_intent` 中的订单范围、额外约束和原文引文，再看服务端 RoutePlan 中是否生成 `attachment_order_question`，最后核对本轮 Evidence、已核验公式和实际交付。缺少该目标字段时，普通路径仍可能作答。`scripts/evaluation/run_attachment_generalization.py --cases <题集路径>` 只检查无模型候选的严格解析。两种语义入口和合成 CSV 交付另由 `test_attachment_order_generalization.py` 隔离验证。范围见[附件核算泛化记录](../reports/supervisor-baseline/2026-12-17-attachment-generalization.md)。

明确自然月区间合计沿用同一开关和公式。核对首尾月及每个中间月是否有订单。缺月须明确提示，已覆盖月份小计不可作为区间总额，无订单的月份不得补零。跨年必须写明起止年份。

`FF_V2_ATTACHMENT_ORDER_CALCULATION_V1` 的类型与示例默认关闭，本地配置已开启，依赖 `FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1`。重启 API 后进程才会加载配置和新代码。关闭子开关并重启即可恢复普通附件分析，报表专项设置保持独立。

对单份人民币逐单 CSV 的明确月度问题，检查核验快照中是否有 `sales.order_monthly.v1`，再复核合计、基期、分项和附件行引用。完整性来自本次获得的附件，不能据此推断企业全部交易已齐。仅 P6 已验证的同月换版销售额重算允许继承年月、销售额、万元三个条件，核对所有引用均来自新版。含额外筛选、指定其他单位、已提交草稿、定点读取或其他改写等情况仍走既有路径。适用条件和限制见[核算决策](../decisions/2026-12-17-attachment-order-calculation.md)。

## 本机复测前核对后端版本

开发启动器可能复用已在监听的进程。手动复测前，在仓库根目录运行
`.\apps\api\.venv\Scripts\python.exe -B scripts/verification/runtime_identity.py --check-local-source 5100`。
检查会关联监听端口、PID、进程创建令牌和本机健康响应，逐个比对启动清单中的应用模块路径及文件哈希。成功时输出 PID、Build ID 与模块数。Windows 默认从本机启动记录目录查找，也可用 `--identity-file` 指定启动时的身份文件。

确认源码变化时，已获准重启的开发实例可用 `.\start-dev.ps1 -RestartApi -SkipMigrations` 重启后重新检查。仅在无需数据库迁移时使用此命令。维护实例沿用受控维护流程。此检查不改变公共健康响应，也不会启停服务。

`run_business_quality.py --run` 在登录前拦截已确认的版本差异，并直连 `/readyz`。后端无法连接或未就绪时，脚本在创建结果目录和询问账号前退出。请从仓库根目录运行 `.\start-dev.ps1 -NoBrowser`，等待启动器完成数据库检查和服务启动。若启动超时，请检查对应启动日志中的 `api.stderr.log`。早期 0063 数据库可能缺少 `knowledge_base_purges.file_stamps`。0064 迁移会给空表补列并保留已有列，遇到缺列且已有清理记录时会停止，须人工核对原记录。

版本核验成功时，脚本在结果目录写入 `runtime.json`。后端就绪但缺少匹配的启动记录时会明确告警，此类运行不能证明当前工作区已生效。检查只覆盖启动清单中的模块，不能证明之后延迟导入的代码、浏览器资源或模型效果。

业务质量脚本在每次新建会话前重新读取可用性。仅版本号变化时，按当前版本建会话并记录该版本。模式、模型、接收方或附件授权等公开信息变化，或建会话时再次收到 `409 network_availability_changed`，会停止后续发题并保留结果。已经发出的请求不会自动重试。若测试期间调整了知识库，请核对已发题的任务回执和历史交付状态，再选择复测范围。可读目录缺库的用例不发题、不扩大检索范围。连续追问仍核对原会话与原知识库版本。

检索拒绝时，可按请求 ID 查询后端 `knowledge execution denied` 日志。范围、快照、实时授权及证据归属均可能导致拒绝。内部原因经过筛选，不记录原始异常正文。仅凭公开的执行拒绝状态无法判定账号权限不足。

### 重复验证知识问答

在仓库根目录执行 `.\apps\api\.venv\Scripts\python.exe -B -m scripts.evaluation.run_knowledge_stability --method cloud` 可预览工作量。经授权实测时追加 `--run`，可用 `--repeats 1` 先跑 8 轮。默认对 X01 至 X04 各做五轮新会话和五轮连续会话，共 40 次。直连本机 5100，客户端不读取环境代理。云端模式使用已发布模型，实际产生用量。

该入口要求本机启动记录。按原题发送，不传预期库作为检索参数。连续模式使用同一服务端会话，相邻轮次交换题序以覆盖重复提问。逐轮记录请求、历史回答和结构化视图。对比时排除每次请求新生成的引用标识，保留原件、位置、行级引用、标题、单位和展示值。版本或授权漂移时停止，不自动重发。

结果位于 `.tmp/verification/business-quality/*-stability-*/`。仅出现 `partial` 时保留业务复核状态，不能当成业务有效性审核。相同的错误答案也可能稳定，仍须按原件独立核实。结果目录含内部问答，避免提交或上传。

## 业务接口查询月度销售额

`FF_V2_SALES_PROVIDER_V1` 启用后，聊天与月度销售 BI 的销售额查询通过项目内的 HTTPS 适配器读取已授权的固定版本。DHE 的销售库执行槽关闭，在线查询无需 Oracle 预检。业务侧在发布时用只读连接核验表结构并生成快照。业务端逐次核对授权，DHE 验证回执、月份和版本，缺少正式快照时给出对应原因。配置依赖、证书与授权文件、更新和回退步骤见[销售业务接口部署说明](../api/business_sales_provider_v1.md#在可访问-oracle-后启用销售额)。

月度销售额支持管理员更新快照。开启 `FF_V2_SALES_PUBLICATION_REFRESH_V1` 且业务侧登记发布账号后，销售原月报的「更新销售数据」会准备并核验新版本，成功后切换。关闭该开关恢复固定版本。参见[管理入口、文件位置与回退](../api/business_sales_provider_v1.md#管理员更新销售数据)。

## 销售和物流期间查询

独立的期间查询开关为 `FF_V2_PERIOD_DATA_SNAPSHOTS_V1`。获准的 BI 账号可选择日、周或月，通过业务平台校验同一范围的数据快照。功能默认关闭。业务端支持受控发布文件或业务内网只读 Oracle。配置、覆盖范围、授权和回退见[期间查询合同](../api/period_data_query_v1.md)及[运行边界](../decisions/2026-12-09-period-data-snapshots.md)。

## 2026-12-08：多目标描述性分析能力对齐、两位数年份归一化与澄清进度语义修复

1. **能力覆盖断层补齐（`descriptive_analytics` 接入多目标主链）**：
   - 新增 [`GoalDescriptiveAnalyticsTool`](../../apps/api/app/application/execution/goal_descriptive_analytics_tool.py)（`capability_id="descriptive_analytics"`、`output_type="aggregate_metrics.v1"`），复用 `GovernedAnalyticsToolV2`、`ExactLfRuntimeClosureProvider`、`AnalysisDirectiveService.build_for_goal_v2` 及 `data_query_rule_access` 守卫；在 `container.py` 的 `goal_tools`（受 `multi_goal_execution_v1` 与 `sales_logistics_analytics_v1` 控制）与 `data_platform_runtime.py` 中挂载。
   - 扩展 `citation_mapper.py`、`goal_business_records.py`、`goal_business_evidence.py`、`goal_business_analysis.py`、`goal_business_delivery.py` 与 `chat_service.py`（`compose_delivery`）以统一接纳 `AggregateMetricsPayload`，支持 `business.descriptive_analysis` 与 `business.comparison` 在多目标路径及澄清续接路径下完成 Evidence → Analysis → Delivery 交付。
   - **安全移除/回退**：在 `container.py` 移除 `goal_descriptive_analytics_tool` 注册或关闭 `FF_V2_MULTI_GOAL_EXECUTION_V1` / `FF_V2_SALES_LOGISTICS_ANALYTICS_V1` 即可回退，不影响单目标 `GovernedAnalyticsChatPrimary`。
2. **通用语义理解与澄清进度修复**：
   - `time_model.py` 新增两位数年份归一化（`24年` → `2024年`，排除 `近12年` 等时长表达）及相对年份对比（`去年和前年对比`、`去年和今年对比`）；`goal_routing_service.py` 移除 `_single_lf_sales_v2_candidate` 对 `goal.subject_mentions` 的一刀切拒绝（实体解析与授权仍由 `DeterministicResolver` / `ScopeGrant` 强制执行）。
   - `chat_service.py` 调整 `route_planning.status != "clarify"` 分支顺序，避免正常澄清命中 `_stream_multi_goal_handoff` 并被标记为 `failed`（“处理未完成”）。

## 2026-12-07：对话编排模块化、分层门禁与编排下线清单

本批在保持全部 API/SSE 合同、权限复验和开关行为不变的前提下完成四项治理：

1. **多目标业务+知识复合流缺失导入修复**：补齐 `apps/api/app/application/conversation/chat_service.py` 对 `DETAIL_GOAL_RULES` 的导入。此前当逐单牌号/明细与知识检索组合进入 `finish_goal_delivery` 的 `governance.sufficiency != "sufficient"` 分支时，会因 `NameError` 被外层归类为 `MULTI_GOAL_EVIDENCE_FAILED`；修复后 `test_product_linkage.py` 与 `test_lf_detail_chat.py` 共 23 项通过。
2. **`run_chat_stream` 按五层入口与主链分支拆解**：同模块内拆分为顶层协调入口 `run_chat_stream`（约 800 行）与 7 个职责清晰的子阶段函数（`_build_shared_context_packet`、`_stream_multi_goal_handoff`、`_emit_multi_goal_projection_events`、`_stream_fixed_e0_cockpit`、`_stream_governed_attachment_primary`、`_stream_governed_business_primary`、`_stream_standard_chat_pipeline`），保留所有 `monkeypatch.setattr(chat_service, ...)` 接缝。
3. **检索领域端口下沉与分层单向门禁**：将 `VectorRecord`、`ScoredRecord`、`VectorStore` 等纯协议从 `infrastructure/vector/base.py` 下沉至 `domain/retrieval/vector_store_port.py`（原路径保留兼容重导出），使 `domain/retrieval/` 对外层依赖归零；新增 `apps/api/app/tests/test_layer_import_boundaries.py` 锁定 `domain -> outer`、`application -> api`、`api -> infrastructure` 存量边界不回退。
4. **批次级拒权 Fail-Closed 与部分交付接缝对齐**：`CurrentOrchestrationRuntime._execute_goal_handoff` 与 `domain/evidence/goal_documents.py` 对齐 2026-11-18 独立 Goal 部分权限交付语义——含合法成功/空结果的 `partial` 批次继续进入 Evidence 与 Composite Delivery，而无任何可交付兄弟结果的整批 `denied`（`batch.disposition == "denied"`）在运行器出口统一抛出 `ExecutionScopeViolation("GOAL_EXECUTION_PERMISSION_DENIED")` 且不写入 `_goal_replay` 缓存。
5. **`application/orchestration/` 全量状态与下线清单**（已下线 4 个零生产调用/已被 V4 替代的旧模块，现存 34 个业务模块）：

| 状态分类 | 模块（`apps/api/app/application/orchestration/`） | 生产调用方 / 开关边界 | 演进与下线条件 |
| --- | --- | --- | --- |
| **主循环 / Agent 协调（现役）** | `bounded_chat_agent`、`bounded_agent_online`、`bounded_agent_progress`、`bounded_agent_table_edit`、`knowledge_agent_exchange`、`supervisor_goal_execution`、`supervisor_knowledge_supplement`、`supervisor_specialists`、`supervisor_task_plan` | `api/chat.py`、`api/bounded_agent.py`；受 `FF_V2_BOUNDED_CHAT_AGENT_V1`、`FF_V2_BOUNDED_SUPERVISOR_V1`、`FF_V2_BOUNDED_SUPERVISOR_STOP_V1` 控制 | 保留唯一主循环；Supervisor 完成真实复杂 RAG 人工验收前保留独立停止开关 |
| **五层运行时底座（现役）** | `five_layer_runtime`、`current_five_layer_runtime`、`orchestration_runtime`、`current_orchestration_runtime`、`execution_evidence_orchestrator`、`artifact_resolver`、`dynamic_analysis_execution_loop`、`goal_selection_delivery` | `container.py`、`chat_service.py`、`selected_goal_chat.py` | 保留；`dynamic_analysis_execution_loop` 默认关闭，待与 Supervisor 补查路径统一后再评估收敛 |
| **受控领域 Primary（现役）** | `document_rag_primary_runtime`、`attachment_primary_dispatcher`、`attachment_full_text_primary_runtime`、`attachment_targeted_primary_runtime`、`fixed_e0_chat_primary`、`fixed_e0_primary_runtime`、`governed_analytics_chat_primary`、`governed_analytics_five_layer_nodes_v4`、`governed_sales_artifact_codecs`、`governed_record_lookup_primary`、`governed_knowledge_record_composite_primary`、`web_search_primary`、`answer_service` | `container.py`、`api/chat.py`、`chat_service.py` 各分支 | 保留各自受控入口；`answer_service` 仅服务尚未全量切走的兼容问答分支 |
| **被动 Shadow 遥测（待下线）** | `execution_evidence_shadow`、`analysis_passive_shadow`、`single_invocation_bridge` | `container.py`、`core/app_config.py`；受被动 shadow 配置控制 | 待对应 Primary 路径稳定运行且不再读取 shadow 对比指标后，连同配置键一并下线 |
| **仅离线/测试校验器** | `governed_analytics_validation_runner` | 生产调用数为 0，仅测试使用（`stop_before_action="persist_delivery"`） | 迁入测试夹具或保留为显式验证辅助，不得接入在线流量 |
| **已于 2026-12-07 下线移除** | ~~`execution_evidence_analysis_adapter`~~、~~`governed_sales_five_layer_nodes`~~、~~`governed_sales_runtime_selection`~~、~~`governed_sales_runtime_artifacts`~~ | 生产与运维脚本调用数均为 0（月度销售节点已由 `governed_analytics_five_layer_nodes_v4` 替代） | 已连同专属旧单测移除；回退可通过 Git 还原对应提交 |

> 共享开发服务未在本批自动重启；源码变更需在重启 API 后加载生效。

## 开放式知识问答的返工与补检

开放式主体介绍在路由时选定至多三个回答要点。开启既有知识回答质量核验时，主 Agent 同时收到初稿中未获证据支持的陈述和遗漏要点，优先用原材料返工。仅已确认的材料缺口可触发同一授权范围内的一次补检，补检后根据累计证据重新作答并逐条核验。证据仍不足时，部分回答标出尚未核实的要点。

## 2026-11-30：本地 Supervisor 人工试用

所有者已授权同步依赖并开启本地试用。根 `.env` 的 `FF_V2_BOUNDED_CHAT_AGENT_V1=true`、`FF_V2_BOUNDED_SUPERVISOR_V1=true`、`FF_V2_BOUNDED_SUPERVISOR_STOP_V1=false`，local YAML 已同步；代码默认值、`.env.example` 和 example YAML 仍保持 Supervisor 默认关闭。必需的多目标执行及知识语义分析开关已开启，权限、来源和模型外发控制仍按现有规则执行。

桌面“原神，启动！”快捷方式指向根目录 `start-desktop-dev.ps1`，继续使用即可。实际后端解释器为 `apps/api/.venv/Scripts/python.exe`；`pyproject.toml` 和该环境固定为 Deep Agents 0.7.38、LangChain 1.5.0、Core 1.8.0、LangGraph 1.2.20、Checkpoint 4.3.1、SQLite Checkpoint 3.1.3。本次安装复用原候选验证的离线 wheelhouse，未修改系统代理或发送真实模型、Embedding、销售/物流请求；未执行数据库迁移。

启动后新建对话测试普通带引用知识问答、复杂条件/例外问题和任务进度；已有任务保留原运行器，不会自动迁移。涉及销售/物流的手工查询须使用当前已授权来源。只改变展示形式时，也应核对是否复用既有结果，而不能仅凭回答文本判断。

开关修改需重新加载 API；仅刷新网页不生效。正常回退将根 `.env` 和 local YAML 的 Supervisor 开关设为 `false`，再通过桌面入口重新启动本地开发环境；紧急停用则将 `FF_V2_BOUNDED_SUPERVISOR_STOP_V1=true`，同步镜像并重新加载 API，阻止 Supervisor 后续动作及恢复。保留在途任务、检查点和历史数据。依赖清单继续保留固定版本，避免桌面下次启动自动降回旧依赖。

本次启动、依赖前后清单、进程加载身份及定向检查记录位于 `.tmp/verification/supervisor-local-enable/2026-11-30/`，汇总为 `local-enablement-receipt.json`。已确认当前监听进程与启动身份一致、Supervisor 已加载为开启、healthz/readyz/前端登录页均为 200，桌面下次启动的依赖 dry-run 无待安装包。`pip check` 通过；配置及 SDK 定向检查首次为 13 通过、1 项旧工具目录断言失败，同步已实现的补查工具后只复验该项并通过，共覆盖 14 个不同用例。代理失败及原断言失败记录均保留。本地启用不代表真实回答质量已验收，仍由所有者手动测试；本次未启动桌面 GUI 或执行全系统回归。下文为分批历史记录，其中的“当前关闭”及验收边界按各节日期理解；本地开关状态以本节为准。

## 2026-11-17：Supervisor 首批接线，历史默认关闭记录

新有界任务可通过 `FF_V2_BOUNDED_SUPERVISOR_V1` 选择 Deep Agents Supervisor，根 `.env` 当前为 `false`。它先保留一次路由和共享上下文，再消费同一计划进入现有五层链；简单销售查询直接执行，复杂支持任务通过 `execute_plan_goals` 选择共享 DAG 的就绪 Goal。销售与物流按原编译参数及真实前置回执确定性执行，完整批次继续交给原 Evidence/Analysis/Delivery。重复 Goal 不无故重查；执行前标记尚有而回执未落盘时停止恢复。已落盘销售/物流可在当前权限与来源重新核对后恢复，原调用数和耗时预算不重置；任务详情/事件读取也检查当前规则权限与来源。知识成功回执恢复需原成员资格证明，并重查当前访问权、固定产物成员与文档范围，然后继续原 Evidence/Analysis；无证明拒绝，原证明时间不改写。命名 RAG 候选子 Agent 已接线，当前补检合同和注册 adapter→Evidence 的合成接缝已验证；模型补查动作、旧新 Evidence 合并、新材料版本、权限分支部分交付及全部历史消费者保护尚未齐备，不能把接线或合成接缝视为完整架构验收。

既有任务按持久化运行器绑定继续，正常关闭不迁移在途 Run。独立 `FF_V2_BOUNDED_SUPERVISOR_STOP_V1=false` 可阻断后续 Supervisor 执行与恢复；原历史读取仍核对权限和来源。只读方法按 Goal 精确选择并固定内容版本，未恢复已退役的技能或办公执行。运行器、固定依赖、检查点和关闭步骤见[实现决策](../decisions/2026-11-17-supervisor-runtime-integration.md)。

知识回答质量核验开启时，Supervisor 可把具体回答漏项送回原有一次候选修订，复用保留证据后重新独立核验。缺项绑定原需求、权限、来源发布及证据，虚构或重复的原问题片段被拒绝。覆盖反馈后中断的恢复不重检索或新增修订机会；未解决项仍保留不完整结论。对于明确分类为 `missing_in_retained_material` 的缺项，当前可在原 handoff 内生成一次 `KnowledgeSupplementRequestV1`，由共享 scheduler 执行收窄补检并将 `GoalKnowledgeSupplementBatchV1` 送入原 Evidence 准入；这条合成接缝不等于模型补查动作、旧新 Evidence 合并或新材料版本已经完成，也不能替代真实复杂 RAG 收益验收。

命名专业委派现接同一主循环：`sales`、`logistics` 只接受原就绪/可复用 Goal ID，确定性调用共享执行器；`rag` 只接受当前材料 hash，仅用保留证据提交候选。RAG 子模型共用原 Run 计数和 deadline，不继承父对话、文件或检索工具，候选继续独立核验。覆盖核验另可分类当前保留材料是否支持具体漏项，并持久化为绑定原反馈和材料的缺项记录；分类不授予查询许可。补检运行保留 parent batch、原预算/起点、失败回执、来源和成员资格证明，并在 dispatch/record 时复核 live Run 与当前 attempt；模型补查动作、旧新 Evidence 合并、新材料版本、全部权限分支部分交付和历史消费者一致性仍未齐备。

固定 SDK 的 `task` 通过 Command 返回的匹配 ToolMessage 已接原执行回执和无进展控制，Command 字段及 artifact 保留；找不到唯一回执时拒绝，不把重复命名委派当新工作。候选和实际修订反馈进入进展指纹，仍只允许原一次语义修订。模型预占核对发起 attempt，并将独立 operation ID 通过 ContextVar 带给同 worker 的记账；迟到测量记原归属及 `late`，进度发布的 `expected_attempt` 在存储更新内拒绝旧 attempt。取消终态不因旧回调再次产生进度事件；这些控制不重置调用额度，也不表示任意业务迟到结果已全部验收。

本批最终 `sp-guards2` 已终态（33 passed，121.73s，exit 0），`sp-reg2` 已终态（41 passed，23.04s，exit 0）；旧 `sp-guards1` 的失败原样保留。精确文件清单、快照及增量见 `.tmp/verification/supervisor-implementation/source-checkpoint-sp-gap.json`、`source-snapshot-sp-gap/`、`supervisor-specialist-and-gap.patch`，其基线重建/hash 核对见 `source-verification-sp-gap.json`。前序 CF 单独保留，不并入本批增量；两份上下文基线未列原 manifest、pytest 未记录全部生产加载 hash 的证据边界已在持续进度注明。

补检批的最终合成接缝为 `sup-ing5`（42 passed，15.44s，exit 0），覆盖补检合同、共享 scheduler、实际注册 adapter→Evidence 准入及原 GoalControl/恢复；`sup-ing4`（42 passed，14.99s，exit 0）保留为前一版同范围证据。`sup-ing3` 的 66 passed、1 failed 由并发两 KB 顺序假设导致，随后改为按 KB 映射对照；`sup-ing1`、`sup-ing2` 的夹具/断言失败按持续进度保留。主 Agent 另存该批精确 snapshot，本手册不把它并入前述 source checkpoint，也不把该接缝证据扩写成模型补查、旧新 Evidence 合并、新材料版本或真实 RAG 收益证明。

当前仅已有隔离环境完成 SDK/模型替身、合成 SQL 及注册 adapter/retriever→Evidence 接缝验证，共享服务未重启；模型补查动作、旧新 Evidence 合并、新材料版本、真实复杂 RAG 收益和正式部署依赖尚未验收。后续从[持续进度](../plans/2026-11-17-supervisor-implementation-progress.md)继续，现阶段保留试验入口。

## 2026-11-16：企业技能和办公执行退役

当前工作树移除了企业技能安装、发布、执行入口及聊天快捷技能菜单，停止生成办公文档、附件 Excel 和已交付工作簿的编辑。旧客户端提交明确技能选择时返回 410；旧办公任务保留历史，不再从办公入口恢复或下载。历史数据库迁移与已存文件保留。

企业知识问答（包含固定 E0 路径）、销售物流查询及其受控导出、正式报表和普通附件读取继续使用既有入口。旧配置字段和历史记录类型用于兼容，不会重新开启已移除的办公入口。以下办公章节是历史记录。源码变更需要在已授权发布阶段重新加载才能生效。


## 2026-11-13：现场交付与知识候选恢复修复

结构化附件候选经完整核验后按既有 Delivery 顺序流式交付，不再把并行核验完成顺序当成正文顺序；进度事件继续保留。普通知识问答中明确指定文件时，复用服务端的精确文件身份绑定，不以客户端库选择作为授权依据。内容型问题的文件名年份不被当作业务有效日期，文件名外的日期和时效要求仍需核验。

知识资料交回主 Agent 后，恢复仍重新检查当前授权与 Evidence 准入。`govern_goal_documents` 的 Evidence ID 绑定请求、Grant 和候选/来源证明摘要，避免重新核验的时间变化使同一条证据改号；本次准入回执、证据摘要和 Citation 仍按当前结果生成。`KnowledgeAgentExchange.admit` 比较任务、Evidence ID、内容、来源版本、位置、对象与时效，排除含本次核验时间的动态 `evidence_hash`。来源或授权变化仍拒绝，禁止使用旧核验结论放行。事件、DTO 和历史引用的存储格式未变；不重写已保存的答案。

本次共享实例加载、实际请求、页面和回退边界以[现场复验报告](../reports/2026-11-12-live-answer-delivery-diagnosis.md)为准；下方各历史批次的“未重启”只描述当时状态。

生成和独立核验共用来源/对象绑定判定：主体标签恰为已绑定证据的文件名时，通过证据身份确认来源，不强制每条事实复述文件名；企业等实体主体仍保留对象标签与证据主体一致性检查。该区别不免除事实支持、数值、时效和相关性核验。

知识候选提交时复用 Analysis 的数字支持检查。某项数字不在其实际引用片段中时，沿既有工具参数反馈返回需求、候选序号、原句、引用和缺口数字，主 Agent 可在原资料中修正后重新提交；不重新检索，不替模型补引其他片段，不把预检查通过当作最终核验通过。后续独立语义核验、授权与预算照常执行。

独立语义核验产生明确的“不支持/不相关”拒绝时，现有知识交接返回对应 `ClaimRejectionV2`，允许原主 Agent 定向修订一次。保留其余事实和结构，仍提交完整候选再核验；技术故障、权限或来源变化不进入此修订。次数及反馈进入原检查点，恢复不重置次数，也不重新执行检索。

## 2026-11-12：聊天附件候选归主 Agent

普通流式附件问答复用上传后已生成的解析清单。主 Agent 按请求读取片段或连续读取整文，提交绑定原文位置的候选。若调用旧附件入口，或通用入口选中单独的附件任务，工具会把任务交回同一个 Agent 循环，再用原 Analysis 和 Delivery 核验与交付。

已读候选统一经全文证据入口核验其选定的原文范围。即使路由将原问题判为定点问答，也可直接核验已提交候选。符合既有整文总结规则的单一请求可以直接形成附件核验计划。原文、附件版本和当前访问权限仍需校验。附件与物流等已支持的混合请求继续按原计划分派，显式技能与非 Agent 入口沿用各自的装配。行为复用现有 Agent 和全文分析开关，回退可撤销本次 Agent 入口和候选路由补丁。

## 2026-11-12：知识资料交回主 Agent（源码变更）

默认主 Agent 的知识检索工具和复杂请求入口中，native Goal 知识任务在 Evidence 就绪后返回资料，由同一 create_agent
循环提交 `submit_knowledge_answer` 候选，再接原 Analysis 核验和 Delivery。
两阶段使用同一请求计划和已执行回执；恢复阶段不再次理解问题或检索。
资料通过现有 ChatModelSources 绑定外发许可及版本，未知和失败不提升为事实成功。
原非 Agent、子目标选择及未迁移的兼容入口保留原合同，没有打开新开关。
源码装配入口是 `app.api.bounded_agent.build_agent` 的 `knowledge_exchange_factory`；
取消该注入可回到原委派路径。未修改共享运行配置或重启服务。
详见[决策与边界](../decisions/2026-11-12-main-agent-knowledge-candidates.md)和
[本地验证记录](../reports/2026-11-12-main-agent-knowledge-materials.md)。

## 2026-11-12：主 Agent 执行减重（源码与本地验证）

整文附件读取按主模型实际上下文余量接收原片段，容量未知时保留旧分页，定向补读边界不变。原附件修订核验回执覆盖单条候选，并按实际来源依赖复用；来源/授权变化仍重新核验。Analysis 可按现有并发批次完成顺序产生已核验事实，随后完成独立需求覆盖；Delivery/SSE 沿原合同，部分事实不代表任务完成。原 create_agent、Step、权限和恢复接线保留，没有新开关。当前仅本地受控加载，未重启共享服务或完成真实模型验收。见[实施、测试与回退](../reports/2026-11-12-agent-runtime-simplification.md)。

## 2026-11-09 源码接线与开发状态

本节从工作区的路由、依赖装配、执行器和前端消费者回溯。基线 HEAD 为 `266cb23b`，工作区含未提交实现。下文“已接线”指调用方与执行方在当前代码中相连，“配置开启”指本机根 `.env` 的值。服务实际加载、活动发布、可用数据源、用户授权及真实结果需另查。后文旧批次的账号数、有效知识库数、数据水位及发布版本属于各批次历史快照。

### 聊天入口、任务编排与交付

1. `POST /api/chat` 根据流式、显式技能及续接条件选择是否创建 Bounded Agent 运行。原入口还准备身份、会话、网络模式与模型绑定。服务端记忆通过 `begin_turn` 绑定当前会话版本，后续路由与执行消费服务端准备的上下文。普通流式路径通过 `BoundedChatAgent` 执行工具循环。显式技能及符合直达条件的请求走相应的受管能力。 [Chat API](../../apps/api/app/api/chat.py:133) · [服务端记忆](../../apps/api/app/application/conversation/server_memory_service.py:82)
2. `BoundedChatAgent` 用 LangChain `create_agent`、LangGraph SQLite 检查点及项目定义的中间件运行。模型拿到注册工具声明，返回调用参数，宿主校验协议、权限和来源后执行。模型观察中保留工具状态和有边界的资料。项目自行处理无进展、已完成动作重放、候选提交及修订。受管工具回合使用完整模型回包，浏览器通过独立 SSE 接收运行事件。 [循环装配](../../apps/api/app/application/orchestration/bounded_chat_agent.py:1137) · [模型适配](../../apps/api/app/infrastructure/llm/bounded_agent_model.py)
3. 复杂任务可委派完整请求。RoutePlan、ScopeGrant 与 Goal 进入 `CurrentOrchestrationRuntime`，由项目的编译器和 `PlanExecutor` 安排节点、绑定前置结果及检查运行预算。符合固定知识问答 E0 条件的路径另有一个请求内状态推进器，本机根配置选用 `LangGraphFiveLayerRuntime`。E0 图沿用项目节点与 `next_action`，自身关闭 checkpointer。 [容器装配](../../apps/api/app/application/bootstrap/container.py:2050) · [E0 装配](../../apps/api/app/application/bootstrap/container.py:2229) · [E0 图](../../apps/api/app/infrastructure/orchestration/langgraph_five_layer_runtime.py:29)
4. 三类事件承担不同职责。`task_progress` 表示操作状态，`verified_section` 在支持的路径传递已核验片段，`delivery_chunk` 用于传送已组装视图的展示块，另有最终 `answer_view` 和 `agent_files`。服务端校验请求与内容身份，前端解析器校验事件次序，Pinia 按会话合并。任务清单、事件观察、取消、恢复、文件下载都有 API。Agent 日志使用追加事件和原子提交边界，旧布局可读，存储实现标明单进程。恢复和下载会复查当前身份、会话、来源版本和文件摘要。 [交付流](../../apps/api/app/application/delivery/delivery_view_stream_v1.py) · [事件解析](../../apps/web/src/utils/sseParser.ts) · [任务 API](../../apps/api/app/api/bounded_agent.py:184) · [运行日志](../../apps/api/app/infrastructure/storage/bounded_agent_runs.py)

同一任务的模型请求优先复用稳定前缀。主 Agent 保持原消息及工具调用与回执的顺序，在发出请求时把最新任务快照、倒计时和本步修订提示放到末尾。附件核验重发同一任务时，变化的反馈放在原提示之后。需要更新授权、证据版本或压缩历史时，按现有规则重新构造上下文。仅需修正回包格式的短请求可直接发送必要字段，避免为凑缓存而重复发送长证据。比较时按请求用途统计供应商返回的未命中输入 token，并对照交付完整性。

明确更正从本轮绑定的服务端历史快照按用户原话还原，在选择和压缩工作窗口前确定有效条件。主 Agent 把这类更正、历史回忆和明确歧义交给原路由。路由理解和 RAG 使用已还原的请求，避免把被更正的旧条件再次放入模型输入。直达月度工具仍校验已授权规则与可确定的指标、日期和分组。上一条回答作为编辑输入时保留原文，旧工作簿继续按登记产物读取并复查来源、权限和文件版本。会话记录保存用户原话与交付状态，任务日志和检查点保存执行进度与工具回执。普通诊断通过请求 ID、会话修订和上下文 ID 关联选择原因、改写动作及工具状态。跨会话记忆仍以 [Proposed 决定](../decisions/2026-09-08-long-term-memory-boundary-v1.md) 为边界。

### 知识、附件和办公

知识库详情「试检索」固定当前库的发布索引。混合对照由 `FF_V2_KB_RETRIEVAL_PREVIEW_HYBRID_V1` 独立控制，安全默认 false；2026-11-10 读取本机配置时预览与混合开关均为 true，配置读取不证明共享进程已加载。显式对照复用本地词法和冻结模型的查询向量，按名次融合；发送仅限测试问题，需通过出网与审计校验。关闭开关并重载 API 即可回退。 [试检索合同](../api/knowledge_retrieval_preview_v1.md)

2026-11-10 检索相关性检查：内存与 SQLite 的本地词法路径共用过滤后语料 BM25；预览仍保留局部片段聚焦。正式知识问答已有的向量召回、编号/词典补召回及重排路径不因这项修复自动变成通用双路混合。非结构化正文切片修复超长块和分隔符计数；已有发布索引保持原样，需按原候选构建、审核和发布流程才能使用新切片。重排异常分数沿用原候选降级。源码、本地验证与实际加载状态见[全链检查报告](../reports/2026-11-10-rag-relevance-audit.md)。

知识兼容委派在执行前绑定知识授权和发布版本，交付时登记引用文档。缺少授权绑定的旧知识委派任务拒绝回放。混合请求已有可交付结果、所选附件尚无核验交付时，保留已有结果并显示附件缺项，交付进度为 `limited`。知识子目标续接使用原请求和计划身份，继续前重新核对当前身份、资源、网络和运行版本，沿用原授权期限及执行预算。

| 能力 | 当前源码链路 | 启用条件与边界 |
|---|---|---|
| 企业知识发布 | 变更任务、内容清单、画像版本、候选索引、校验、激活或回滚。发布操作和查询访问分别授权 | 发布管线根配置开启。具体知识库能否查询仍取决于活动版本、索引、成员和授权。 [发布 API](../../apps/api/app/api/knowledge_base_releases.py) · [发布服务](../../apps/api/app/application/knowledge_base/knowledge_base_operations_service.py) |
| 授权知识问答 | ScopeGrant → eligible 库集合与请求快照 → 按条件选库 → 表格事实与向量检索、多库融合、按配置重排 → Evidence / Analysis / Delivery | 多目标知识工具、固定 E0 和文档主链有各自入口。不能把某一路的选库上限、排序或核验策略套到所有请求。 [授权选库](../../apps/api/app/application/execution/authorized_resource_routing_service.py:193) · [检索服务](../../apps/api/app/application/knowledge_base/retrieval_service.py) · [文档主链](../../apps/api/app/application/orchestration/document_rag_primary_runtime.py) |
| 取证反馈 | Goal 调度预留初次调用预算，有余量时按已登记错误规则恢复一次，合格的知识故障可改为逐资源串行读取。附件工具可依实际读到的片段继续补读 | 普通 Agent、Goal feedback 与 adaptive recovery 根配置为 true。模型选择原计划中知识子目标的开关为 false。首次调用知识工具且尚无局部结果时委派完整请求，已有局部结果时保留并限制重放。独立的动态分析 Step Loop 根配置同样为 false。 [知识委派](../../apps/api/app/application/orchestration/bounded_chat_agent.py:721) · [恢复逻辑](../../apps/api/app/application/execution/plan_executor.py:658) |
| 聊天附件 | 保存原件 → 按原件引用启动处理 → 会话附件清单与解析 manifest → 按实际片段和版本取证 → 提交、核验、修订或部分交付 | 附件、个人附件目录根配置开启。会话消息已有附件卡片，PNG/JPEG 可取图预览，支持的文档显示解析文本摘录，其他文件按可用动作下载。该链与企业知识发布分开。 [原件 API](../../apps/api/app/api/chat_attachment_originals.py:102) · [附件服务](../../apps/api/app/application/conversation/chat_attachment_service.py:70) · [消息卡片](../../apps/web/src/components/dialogue/MessageAttachments.vue) |
| 表格与 Office | 普通 Agent 可将已核验内容写入表格。续用先前工作簿时读取登记产物并校验文件摘要和来源。明确 Office 技能入口走版本化管理、任务绑定与 DSH 办公执行器 | 管理技能、指令技能、Office 执行根配置开启。实际使用仍依赖技能版本、员工授权、执行资源、模型用途和结果门禁。复杂附件的真实答案质量与连续操作需要按场景实测。 [历史表格读取](../../apps/api/app/api/bounded_agent.py:88) · [技能 API](../../apps/api/app/api/managed_skills.py) · [Office 装配](../../apps/api/app/application/conversation/office_skill_chat.py:399) |

### 业务数据、报表和通知

| 能力 | 当前源码链路 | 启用条件与边界 |
|---|---|---|
| 销售、物流看板 | 两个页面共用 `SalesBiView`，先取获准规则，再调用各自查询 API。API 核对定义、冻结请求运行快照、执行受控服务，返回前再核对权限及规则修订 | 数据源与规则授权分别检查。请求运行快照用于配置与来源绑定。看板查询和对话中的 Goal 或固定月度工具有各自的入口。 [前端页面](../../apps/web/src/views/SalesBiView.vue) · [查询 API](../../apps/api/app/api/data_platform.py:180) · [数据装配](../../apps/api/app/application/data_services/data_platform_runtime.py:215) |
| 订单、运单、牌号 | 已注册参数化查询。关联运单节点只消费通过绑定检查的订单集合或显式号码。缺号续接通过原会话 pending-task 令牌，只恢复相应目标。司机联系方式通过单独 HTTP 路径返回 | 明细、牌号、附件与物流续接根配置开启。受保护规则要求来源和规则均由相应超级管理员角色授予。源码的查询页大小为 100，物流每批订单参数上限为 16。司机详情使用私有响应并独立审计。 [明细目录](../../apps/api/app/domain/db/lf_order_detail.py:11) · [规则鉴权](../../apps/api/app/application/data_services/data_query_rule_service.py:15) · [司机接口](../../apps/api/app/api/data_platform.py:116) · [待补任务](../../apps/api/app/api/sessions.py:619) |
| 产品联动与通用关联 | 产品联动可用已绑定的业务牌号读取获准资料范围。容器默认从受控配置读产品绑定，通用关联启用后使用已发布实体注册与关联解析器 | 产品联动为 true，通用关联为 false。页面关联预览、发现、验证、草稿和发布都有源码，受通用开关及实际映射约束。 [产品装配](../../apps/api/app/application/bootstrap/container.py:1813) · [关联 API](../../apps/api/app/api/entity_registry.py:96) · [依赖检索](../../apps/api/app/application/execution/goal_knowledge_search_tool.py:416) |
| 外贸快照 | 刷新按钮执行快照 GET。后端读现有目录的版本指针，校验文件大小、SHA-256 与版本，重新鉴权和审计。离线预处理脚本具备快照版本复用 | 看板根配置开启。页面按钮当前只能读取已生成快照，源站采集与离线生成未接到该按钮。 [页面刷新](../../apps/web/src/views/ForeignTradeView.vue:66) · [快照校验](../../apps/api/app/application/data_services/foreign_trade_snapshot.py) · [离线预处理](../../scripts/foreign_trade/preprocess.py:190) |
| 手动报告与文件 | 受控结果及报告快照进入报告中心、预览与导出。API 有生成和导出任务状态、按请求恢复和鉴权下载。适用路径支持 HTML、PDF、XLSX、CSV | 格式、数据范围与权限由快照和渲染器决定，PDF 开关为 true 且需要可用渲染器。 [报告 API](../../apps/api/app/api/reports.py) · [渲染器目录](../../apps/api/app/infrastructure/reporting) |
| 定时报告 | 计划先预览并激活。API lifespan 启动 `ReportScheduleWorker`，默认每 60 秒扫描一次。Coordinator 对到期任务重验授权、检查数据就绪，复用受管报告运行时生成，再由站内投递服务按接收者记录结果 | 标准报告与定时开关均为 true。容器还要求受控分析主链，启动需允许后台 worker。运行结果和投递结果分开，打开报告再查当前授权。 [API 启动](../../apps/api/app/main.py:89) · [调度装配](../../apps/api/app/application/bootstrap/container.py:2739) · [Worker](../../apps/api/app/application/reporting/report_schedule_worker.py:13) · [站内投递](../../apps/api/app/application/delivery/report_in_app_delivery.py:47) |
| 全局通知 | 聚合当前账号的个人结果、报告通知和系统公告，提供列表、已读、公告发布与撤回 | 通知中心开关为 true。公告管理有单独权限，报告内容沿原授权入口打开。 [通知 API](../../apps/api/app/api/notifications.py) · [聚合服务](../../apps/api/app/application/observability/notification_center.py:18) |

### 管理配置、权限与诊断

- **数据服务目录**汇总获准规则、知识、外贸和映射视图。管理端可查看查询目录、数据字典、规则和授权。实际取数走相应受管查询入口。 [数据服务目录](../../apps/api/app/api/data_service_hub.py:29) · [规则 API](../../apps/api/app/api/data_platform.py:255)
- **模型发布**包含目录、草稿、连接探针、校验、发布与回滚。会话可保存模型与网络模式绑定。模型调用按已发布用途与接收方重新解析，并检查来源、版本、当前许可和预算。附件预授权按当前文件与适用的用途和接收规则匹配。允许解析文件与允许把文件内容发送给模型是两项分别检查的条件。 [模型 API](../../apps/api/app/api/model_access.py) · [会话绑定](../../apps/api/app/api/sessions.py:409) · [出网判定](../../apps/api/app/domain/network_policy/policy.py:48) · [调用上下文](../../apps/api/app/application/model_access/model_request_runtime.py:89)
- **组织权限和运行诊断**分别提供身份、部门、角色、资源授权、请求详情与复核入口。路由及页面过滤用于呈现可操作范围，真实执行由服务端重验。反馈、Bad Case 和请求复核记录有各自的 API。 [路由装配](../../apps/api/app/main.py:165) · [诊断 API](../../apps/api/app/api/operations.py:81) · [会话反馈](../../apps/api/app/api/sessions.py:115)

本次文档更新依据源码与根配置。未读取业务行、模型凭据或当前发布数据，也未运行端到端验收。

## 2026-11-07 请求诊断工作台布局

`/admin/traces` 按负责人确认的杏色主题预览重构为常驻请求列表与单请求详情。移除顶部三步导航和四张统计卡，数量汇入筛选栏；问答内容、执行过程、证据与核验在选中请求内部切换。执行过程直接消费原 `OperationStageDto`，纵向展示，默认展开已记录的失败/拒绝/澄清阶段。缺失、不适用、待确认和兼容记录保留原语义，不估算阶段状态与耗时。

运行快照指标、版本与来源、步骤、原执行记录检查、原因码、上下文预算及 DB 审计收在技术详情中；诊断导出继续调用原受控接口。原执行记录检查的五层期望仅作已有检查信息展示，不作为本次新增的成功判定。异常筛选规则未修改，普通聊天是否需要检索仍使用既有共享判断。刷新保留仍在队列中的请求，筛选排除当前请求时同步选择，空结果不残留旧详情；无异常的首次列表自动展示全部请求。

验证：类型检查、49 项定向回归通过（账号筛选、历史、权限拒绝、迟到详情、刷新选择、状态/核验组件与 API）。新无头 Edge 正常登录共享 5173，实际 119 条异常队列的滚动、三个局部视图、技术详情、刷新保留选择和空筛选均通过；1440/1680/1920 桌面宽度无横向溢出，页面脚本错误为 0。截图位于本机 Codex visualizations 的 `request-diagnostics/`。仅前端热更新，无模型调用、后端重启、迁移或权限变更；未重新执行业务请求或真实诊断导出。回退仅撤销本次前端布局差异，保留已有诊断修复，无数据库回退。

## 2026-11-07 全局通知中心

通知中心接在应用控制面，独立于报告通知页。铃铛与 `/notifications` 共用账号隔离的列表/已读状态；系统公告由具有 `system.platform.manage` 的管理员显式发布或撤回，更新公告须确认已上线。消息复用原会话终态、本人聊天附件失败任务及已授权报告交付，原报告安全打开继续重验权限，不读取 Git 或调用模型。

经负责人授权，2026-11-07 共享环境已启用：根 `.env` 的 `FF_V2_NOTIFICATION_CENTER_V1=true`，local YAML 同步；两份 example 仍为 false。共享 SQLite 已核对为 `20261107_0060`，备份后执行该目标迁移为无变更，完整性检查通过；API 已重启，5173 前端保留。真实登录验证 capability/list、铃铛、公告编辑弹窗及刷新通过，没有发布公告。首次列表包含最近 30 天历史结果，最多 200 条。旧后端缺 capability 接口或开关关闭时回到原报告铃铛。具体接口、状态、边界及保留记录的回退见 [通知中心合同](../api/notification_center_v1.md)。

## 2026-11-07 订单明细、关联运单和附件续接

明细接在原 GoalRegistry、MultiGoalExecutionPlanCompiler、PlanExecutor 与业务 Evidence/Analysis/Delivery 上。语义类型为 `business.customer_orders`、`business.order_shipments`，SQL 目录项为 `lf_customer_order_detail_v1`、`lf_order_shipment_detail_v1`。入口 Agent 通过已有 `existing_runtime` 交回完整原请求。

销售按买方原文精确值及订单日期查询，物流只接收本请求销售节点已验证的订单集合或用户明确提供的订单号。所有登记状态均保留，含未出库。一张订单可以显示多张运单，无匹配保留订单；读取失败显示未核实。两项规则分别核对当前受保护超级管理员角色、来源和规则；个人直接分配的规则不产生逐单权限。

混合请求先交付获准附件摘要。无物流权限时提示未获准且不追问；有权限且缺号码时通过原 PendingRouteStore 保存 v7 证明。补号码只恢复物流节点；会话切换可用原 pending-task 查询/恢复端点继续。无有效令牌、版本变化、附件变化、撤权或重复消费均拒绝。历史保留摘要及 `shipment_followup`。逐单事实保留在受控的当前展示/有界任务回放中，通用模型可读历史保存重新查询提示。

本机 `.env` 的 `FF_V2_LF_ORDER_SHIPMENT_DETAIL_V1=true`、`FF_V2_ATTACHMENT_SHIPMENT_CONTINUATION_V1=true`，local YAML 同步，example 和代码默认关闭。前者依赖受控物流和 Goal 结果绑定；后者还依赖原生附件、路由入口与待补状态。更改后重启 API 生效；回退两旗为 false 并重启，保留既有月度指标及单目的附件路径。`FF_V2_BOUNDED_GOAL_SELECTION_V1` 保持 false。

首版单源最多 100 条、订单依赖最多 16 个。超限返回未完成原因；返回字段不含金额。验收依据和真实/替身范围见[本次记录](../reports/2026-11-07-order-shipment-detail-and-resume.md)；业务边界见[决定文档](../decisions/2026-11-07-order-shipment-detail-and-resume.md)。

逐单牌号 `business.order_grade` 沿同一条链执行。`lf_order_grade_detail_v1` 绑定当前授权的销售来源，使用一个确定的 `RD` 订单号。独立的明细规则限制列和角色；SQL 只读，Evidence 复核版本和投影，Analysis 保留逐行引用和字段缺口，Delivery 区分零记录、未登记与核验失败。省略订单号时只使用本会话已校验的用户输入。运行前提及数据边界见[逐单牌号查询决定](../decisions/2026-11-07-order-shipment-detail-and-resume.md#逐单牌号查询)。

`FF_V2_LF_ORDER_GRADE_DETAIL_V1` 本机配置为 true，代码与示例默认 false。依赖 LF 明细、多目标路由和服务端会话，省略订单号的追问还要求已校验的服务端会话输入。开关变更后重启 API。回退将该开关设为 false 并重启，撤下牌号规则与工具。

## 2026-11-05：A6–A12 源码修复与启用边界

知识问答可在既有主循环内选择原完整计划中的 Goal，返回已核验子结果引用、覆盖与缺口后继续；不重写原要求、裁剪授权或另建编排链。Execution、Evidence、Analysis、Delivery 使用显式选择版本，原全部合同读取保留。Analysis 使用原全部 Goal 的固定预算份额；任务存储保守预留执行预算，恢复不重置额度/期限，重叠集合不能重复分析。

新开关 `FF_V2_BOUNDED_GOAL_SELECTION_V1` 在根 `.env`、example 与两份 YAML 均为 **false**。依赖原有 bounded Agent、多目标执行和知识语义核验。当前 Chat 支持新 V3 普通知识问答选择，catalog/full-text/continuation 明确不支持；真实依赖只能使用原工具已支持的类型，普通月度查询视图不等于 GoalResult。未选原目标保持待完成，不把知识子任务 ready 当成整任务完成。首次关闭路径恢复原完整委托，已有子结果则 limited，禁止整份重放。启用或回退需目标 API 重新加载；本轮未重启、启用或发布共享服务。

既有主循环增加无进展控制、确定性旧工具观察压缩与原 checkpoint 恢复；任务存储改为带提交边界的追加事件日志，旧任务可读且有 offline materialize 回退。报表版本和自然/显式技能入口明确实际支持范围；知识管理区分候选、发布与未知状态，同库重复内容只提示。两个未发布知识库首个阻塞为 `profile_required`，未自动批准画像或激活。

受控组合图、真实分层模型结果、未通过案例及回退集中见 [A6–A12 修复记录](../reports/react-system-audit-20261105/a6-a12-fixes.md)，合同见 [原计划选择 V1](../api/goal_selection_v1.md)。以下早先五项记录中的“A6–A12 后续重点”保留历史，不代表本批共享运行已生效。

## 2026-11-05：ReAct 审查五项正确性修复

普通流式 Agent 的无证据自由终结改交既有 runtime 决定直接回答或受管取证；不新建分类器。查询保留完整已验证视图，按现有呈现意图生成兼容正文，组合能力不覆盖已有正文、引用和文件。Excel 带原限制与预览范围；旧任务失效逐项隔离，单任务访问继续拒绝。进度采用 128 项展示窗口及兼容折叠数量，完整事件继续保留。引用传输复用原 canonical 对象，客户端、解析器和历史读取同步。

此修复复用 `FF_V2_BOUNDED_CHAT_AGENT_V1`（根 `.env` 当前为 true，本轮未改），没有新开关、权限或数据库迁移。后端需要目标进程重新加载源码；共享服务尚未由本轮重启，真实模型与业务质量尚未复验。新旧客户端应配套更新并保留 canonical 引用和折叠历史的读取。具体源码、验证及回退见[五项修复记录](../reports/react-system-audit-20261105/fixes.md)和[工具合同](../api/bounded_chat_agent_v1.md#审查后正确性修复2026-11-05)。A6–A12 列为后续重点，本轮不自动启用关闭能力或激活待发布知识库。

## 2026-11-05：现有 Agent 循环的反馈与权限前置修复

负责人选择先整理单次判断、按需工具与反馈接续，CoT-SC 留作按需实验。本轮修复构建工具目录时误将业务查询权限作为普通问答前置的问题；无可执行项仅使该查询不可用，实际查询仍逐次检查规则与数据范围。工具反馈区分已读、没有新增证据、缺少读取、参数错误、当前不可用及已提交待核验，复用现有主循环和公开操作状态，最终交付仍由原五层链决定。未新增模型调用、分类器、编排链、数据权限或配置开关。此处仅记录本轮源码和受控真实图执行验证；未重启共享 API、未做真实模型外发，不能据此宣称线上已生效或复杂任务质量已通过。详见[工具合同](../api/bounded_chat_agent_v1.md#工具反馈与能力可用性2026-11-05)及[实施与验证记录](../plans/2026-11-05-react-workflow-design.md)。

## 2026-11-05：按需求组织附件结果

2026-11-09 接续修复了附件候选提交诊断、单附件路由谱系重复登记、覆盖缺项的修订回包、
重复读取上下文投影，以及事件流末尾快照竞态。结构化附件交付保留预算内的已核验段落，
不再让表格行消耗通用重点条数而截掉后续正文。仍沿原五层、原工具和核验链，未增加开关或绕过核验。
实际请求、失败回放、调用用量和隔离加载状态见[附件优化验收](../reports/2026-11-09-attachment-analysis-optimization.md)；
共享服务未由本轮重启，不能据此声称共享聊天已加载。

空文字上传保留文件状态、提示说明用途，不发送默认报告请求；快捷操作保持原意并保护已有输入。候选栏目按需选择，核验及需求覆盖未放宽。Delivery 保持已核验内容顺序；新呈现标识和显式协商的流式 v2 连接终态、实时、历史与复制。只显示可用产物的已实现操作。详见[合同与回退](../decisions/2026-11-05-demand-driven-attachment-delivery.md)及[验证记录](../reports/demand-driven-output-20261105/report.md)。本轮未重启共享 API、未发布；真实模型验收另行授权，不能以本地受控结果代替。

## 2026-11-04：推理等级默认值与聊天覆盖

模型编辑支持保存默认推理等级，仍经草稿和显式发布生效；聊天模型菜单可覆盖当前回答模型的后续请求。服务端按精确型号返回可选档位，DeepSeek flash/v4-pro 支持关闭/Low/High/Max，GLM-5.3 支持 Low/High/Max。没有选择时保留原策略。采用现有模型发布与受控调用边界，不增加独立运行链或放宽预算。共享后端尚未由本轮重启加载，浏览器合成接口和受控传输回归不代表真实供应商质量验收。详见[合同补充](../api/model_access_v1.md)和[实施验证](../reports/reasoning-selection-20261104/report.md)。

2026-11-04当前候选：负责人取消新Agent任务固定300秒和附件核验固定4096输出限制。新任务摘要`deadline:null`，旧截止和真实资料权限期限不变；运行/恢复保持授权、取消和幂等，并只续租自身活跃会话回合。附件核验按已发布绑定的实际容量与单次超时执行，同已选来源可合批，每个候选分别核验；一次技术恢复和语义修订各自走原接线。当前独立实例和共享环境的加载状态分别见[交接](../reports/agent-comprehensive-20261102/integrated38-runtime-handoff.md)。以下v3和初版v4结果为历史。

2026-11-04附件核验候选v3：原v2四项自报回执在真实41轮仍误判，现由同次核验的逐片段—原文引文对齐替换。服务器无损枚举候选片段与已选原文Q引文，检查正负回执不重不漏、引文范围和聚合一致性；拒绝须定位具体缺口，新建议不要求原文已提出，但其中事实仍核验。旧裸判定、四P及Evidence-ID回执不可绕过。正式决策/引用、8000/512预算、期限和模型用途不变，不新增调用、编排链或开关。42两份材料真实复验仍发生语义误判，另有aggregate_outcome字段错误与512截断；整体未通过，不能把协议拒绝算作语义纠正。独立实例已停，本轮四项许可已撤。接线、回退及证据见[当前交接](../reports/agent-comprehensive-20261102/integrated38-runtime-handoff.md)和[私有协议](../api/attachment_full_text_analysis_v1.md)。

## 2026-11-02：有界聊天候选的隔离验收

同日 DSH 对照修复：模型读取附件后可提交 `attachment-analysis-draft.v1`，在原 Evidence/Analysis 链中独立核验后交付；Excel 只取已核验表格，`agent_files` 清单贯穿流式展示与历史下载。后续任务继承仍验证身份、会话和来源版本，失败回答不会进入后续事实依据，用户提出的约束可以保留。当前真实验收和源码指纹见 [DSH 对照记录](../reports/agent-comprehensive-20261102/dsh-comparison.md)，不能用旧候选验收替代。此次只重启独立 5128/5198 实例；读取时根 `.env` 已为 true、两份 YAML 与 `.env.example` 为 false，这是并行工作区现状，本轮未改共享开关或确认共享进程加载。下段 false 为早期候选验收时状态。

`FF_V2_BOUNDED_CHAT_AGENT_V1` 早期验收时在根配置及镜像中为 false，仅验收副本开启；当前根配置的并行变化以上段说明为准。候选在原聊天身份/来源准备之后，复用受控查询、附件读取、Excel 写出及原五层分析交付；任务观察、取消、原 checkpoint 恢复与下载复查权限。当前只支持单 worker。2026-11-03 用户批准取消主模型调用次数上限，不替换为更大固定值；固定图节点数也不能成为替代次数上限。原300秒deadline、取消及逐步身份/来源/版本检查保留，主循环和历史预检、核验等实际调用继续分别计量。早期三次主调用和八/十二/十六节点的运行记录是历史证据，不能改写为新行为已验证。启用或加载变更需安装锁定依赖并按授权重启目标 API；关闭开关恢复原入口，本轮没有共享发布。取消次数上限的本地实现、实际加载与真实验收状态应分别核对，不凭合同批准声称已实测通过。

本轮补充复用同一候选入口：附件按实际缺口选择原文片段；已交付分析表按原数据行筛选并追加明确标注的建议列；纯文档语义失败可用剩余预算在同一检查点修订一次。修订只改被拒候选，并可重选同来源已实际读取的片段，不扩大来源权限或读取范围。所有新候选继续原核验；已核验片段和最终交付分别发送，进度只来自真实操作。能力关闭、权限变化及取消仍沿原控制，单次失败和未验证内容不能报成功。当前真实结果及限制以DSH对照报告为准。

工具参数的JSON语法失败、或其它结构/数值策略通过后仅剩重复键的失败，以明确未执行的原样诊断回到同一模型循环，要求模型重新生成完整参数；重复键不选首值/末值、不删除null，不将诊断当可执行调用。实际用量继续计量，仍受原deadline约束；身份/范围/供应商及资源限额等失败不转重试。当前严格工具消息协议不保存或转发推理正文，DeepSeek `deepseek-flash`/`deepseek-v4-pro` 的工具请求因此显式使用nonthinking，与既有JSON任务一致；普通无工具非JSON请求保持默认。此共享适配同时影响Bounded Agent及Office模型桥接，不更换提供方端点、发布版本或凭据。源码与独立实例实际加载差异、同配置机制对照与随后单独配置对照均记在DSH报告；不凭源码存在或单次成本样本宣称共享已生效或稳定提速。

合同与回退见[有界聊天 API](../api/bounded_chat_agent_v1.md)及[隔离候选决定](../decisions/2026-11-02-bounded-chat-agent-local-validation.md)。员工验收结果、两个授权/发布阻塞及对应源码指纹见[综合报告](../reports/agent-comprehensive-20261102/report.md)。验收后的并行源码变化另行标记，不能沿用本轮证据声明这些变化已通过。

## 2026-11-02：分析期间逐段交付已核验事实

新增 `FF_V2_VERIFIED_SECTION_SSE_V1`，初次源码交接时根 `.env` 为 **false**；2026-11-02 DSH 对照接续只读核对时已为 **true**，两份 YAML 与 `.env.example` 仍为 false，这是并行工作区状态，不能证明共享进程已加载。依赖执行进度和交付视图开关，以及客户端 `verified-section-stream.v1` 协商。DSH 对照任务已获准仅在独立 5128/5198 实例启用并复测，未由该任务启用或重启共享 API。

同一五层主链中，附件全文/定向、正式知识库分析及多目标知识问答可提前交付已独立核验的事实。分析进度继续更新，最终结果替换暂态片段；依赖全文的综合结论仍等待完整核验。多目标问答保留既有完整答案合同，每个独立子问题通过覆盖检查后才交付片段。事实引用直接来自 Evidence，发出前仍检查当前来源和访问权；错误、取消、断线清除暂态内容，不写入会话记忆或历史答案。

关闭开关并重启 API 即恢复原完整交付和已存在的 token 流。开启前需按维护授权加载本次代码和前端协议，再验证真实附件及复杂知识问答；不扩大模型、资料或外发权限。合同、接线、限制见 [ADR](../decisions/2026-11-02-verified-section-delivery-v1.md)、[SSE 合同](../api/verified_section_stream_v1.md)；测试证据见 [本轮记录](../reports/verified-section-stream-20261102.md)。

## 2026-10-26：表格目标、结果与管理员验收闭环

本轮已批准自然语言准备接入：上传本人会话文件 → 用大白话说明结果 → 只读检查明确工作表/选区 → 展示处理计划及歧义 → 本人核对并确认 → 原五层执行和文件内容核验 → 查看实际产物/异常 → 管理员记录效果 → 各必验分支齐全才可发布授权。技术succeeded、效果accepted、版本published是三个状态，互不替代。

以销售4行/物流3行为例，要求是“按订单号补承运商、发货日期，只填空白”：选“按编号补充资料”，销售作基准，预期仍4行、3匹配、1未匹配、修改6格，原件不变。“把同类表接在一起”会得到7行，不会将同订单合为一行；文件符合拼接计划仍不能证明补物流目标达成。

管理员在技能详情的“查看结果与文件”找回本人精确版本的试运行；下载正式 `.xlsx` 文件并检查“结果”“异常”工作表，不直接打开data中的内部哈希blob。填写案例与预期、核对目标/数据/异常/可读性，再记录符合或不符合；一次补填不使拼接、对账或完整副本自动通过。历史下载仍复核当前身份、原件版本和产物hash。

自然语言整理使用既有query_understanding模型，当前实现只发送本人本次要求；工作簿表头和值不发给该模型。多工作表必须明确选择，歧义不能默认拼接。修改要求或选区后重新确认；过期、漂移、撤权则拒绝。完整副本、公式未重算和整本预览拒绝边界保持原约定。

开关：`FF_V2_OFFICE_NATURAL_LANGUAGE_PLAN_V1` 与 `FF_V2_OFFICE_TRIAL_ACCEPTANCE_V1`。代码默认false，根.env本地意图true，example false，YAML仅镜像。API需要重新加载才生效，本轮没有共享维护授权，未重启5100、未发布技能；前端热更新不能证明后端门禁已加载。关闭分别保留手工计划/旧发布策略及已有记录，不能宣称旧策略仍具备新验收门禁。验证/加载/页面交付须按下方交付闭环分别取证。

精确接口及失败语义见[强类型合同](../api/office_workbook_preparation_v1.md)，本轮证据见[表格效果验收](../reports/skills-v1-synthetic/office-acceptance-20261026/README.md)。本节不宣布业务验收通过，也不自动发布模型、技能或扩大文件范围。

> 开发与修复的交付顺序见下方[交付闭环与运行版本验收](#交付闭环与运行版本验收)：代码完成、服务实际加载、正式页面可用分别留证，不能互相替代。

> 2026-10-20 外贸离线观察：`scripts/foreign_trade/preprocess.py --data-root <数据目录>`
> 读取原始 `soho_pp_all_records.json`，复用迁入的试洗规则，全量结果写回该目录的
> `data/foreign_trade/<snapshot_id>/`，原子切换 `current`，不改原始文件。
> `/foreign-trade` 的管理员页面只读 `GET /api/data/foreign-trade/snapshot`，显示预计算候选、
> 月度记录和证据；不会实时聚合、调用模型或变更销售/物流主链。
> 本地 `FF_V2_FOREIGN_TRADE_DASHBOARD_V1=true`，依赖 `FOREIGN_TRADE_DATA_ROOT`、
> 已完成快照与正式管理员会话，修改配置需重启 API；关闭开关回退为不可交付。
> 这是离线机器候选观察产物，**不是五层已验证 Analysis 输出**，不自动供 Agent 或报告消费。
> 详见 [决策与边界](../decisions/2026-10-20-foreign-trade-offline-dashboard-v1.md)
> 和 [处理入口](../../scripts/foreign_trade/README.md)。

> 2026-10-19 PC 对话体验：主输入区增加“停止”与待补充任务取消入口，复用原 AbortController、
> 服务端澄清凭证和用户轮次；不新建取消 API、记忆或编排。停止保留草稿、正文、引用和队列，
> 迟到回调不更新已关闭的轮次；本页主动停止以固定诊断码 client_stream_stopped 区分服务失败。
> 进入澄清后队列暂停，补充/主体选择/取消优先处理当前任务，队列需再确认发送，避免排队文本误作条件。
> 主会话包装器在 primary/shadow/disabled 的收尾中显式关闭上游事件流；主模式未完成轮次仍 fail_turn，
> 不保证强制中断正在运行的同步模型或数据库调用，原工具预算、授权、审计和取消检查保留。
> 安全问句保留缺项优先级、原 Goal 和多目标序号；普通对话增加直接、承接上下文的表达指导。
> 气泡/字体和 Analysis 接口不变；聊天区使用现有主题中性底色，思考区只显示一处状态，步骤留在处理详情。
> 复用本地 true 的 FF_V2_CHAT_API、FF_V2_QUERY_ENVELOPE_V1、FF_V2_SERVER_SESSION_MEMORY、
> FF_V2_SEMANTIC_TASK_CONTEXT_V1、FF_V2_PENDING_TASK_RECOVERY_V1；无新开关、DTO/SSE 或数据库迁移。
> 后端需重启、前端需刷新；局部撤回本批文件补丁回退，不更改其他任务改动。验证及未验项见
> [PC 对话体验计划](../plans/2026-10-19-conversation-experience.md)。

> 2026-10-17 Delivery 一致性修复：沿用当前气泡与答案排版。SSE collector 在 error 后不再发布
> 缓存 answer_view，并拒绝 done 后的迟到事件；普通聊天及两个历史入口同时读取原 AnswerView.status，
> 不把传输 complete/done 当作业务成功。后续流错误保留已有正文与限制，仍标记失败。
> 结构化答案复制从已渲染视图读取，临时副本展开折叠限制后立即移除，原气泡不变；纯文本复制不变。
> 复用既有 FF_V2_DELIVERY_VIEW_SSE_V1 等边界，无新配置/数据源/模型调用，本轮未重启 API。
> 实施与验收见 `docs/plans/2026-10-16-internal-agent-delivery-and-auth-hardening.md` 的 Delivery 首批记录。

> 2026-10-17 A2.1：原全文能力新增 PDF/DOCX 的解析适配，开关
> `FF_V2_KB_DOCUMENT_BINARY_FULL_TEXT_V1` 本地 true，依赖原全文开关，关闭并重启恢复 TXT/Markdown。
> 复用原正文/表格解析器，V2 嵌套文档与读取回执绑定文件版本、完整分段、页码/段落/表格位置；
> DOCX 包含原生矩形合并范围及已引用的纯文本页眉脚，复杂图片/扫描页/嵌套结构明确停止。
> 已登录并获准两份 Word 的智谱 AI 验收，真实聊天仍未交付；库级 QUERY Grant 的请求内逐文档派生合同已获负责人批准并接线。
> 子 Grant 携带版本化父授权、目录快照和 source/KB/document 精确配对，参与哈希；全局 registry 和实时守卫不变。
> 编译/工具绑定与全文 Evidence 分别复核；单文档归纳和多文档比较统一按文档主体绑定，内容焦点留在 objective；不匹配先澄清。
> 普通入口文件名绑定条件已局部补齐；全局 registry 枚举文档会违反逐库守卫，实验已撤回，未放宽数据控制。
> 文档内容比较的共享来源语义已修正；主体名称在原 Goal 中唯一字面出现时由服务器计算位置，未验证名称仍澄清。
> 原 v4/v5 文档续答先验证令牌/身份/版本，再跳过通用历史判断；不读正文、不消费令牌，实际执行仍重验 ACL。
> 范围合同已获批准；真实回答/引用继续单独验收，`live-acceptance.json` 保留安全请求记录，不含正文。
> 原双文档请求 `f7fbfb64-6840-4019-9510-1de3820f9bb2` 已执行并到达 Evidence，
> 当前终态为 DOCUMENT_BUSINESS_DATE_UNKNOWN，不再是范围缺失或文件名重复追问。
> 全文内容/时效分离已获负责人批准并接线：复用 FF_V2_KNOWLEDGE_UNDATED_CONTENT_V1，本地 true。
> Query 的明确 document_content 用途沿原需求片段与续答保存；正式时间/版本/freshness 条件仍优先。
> 无审核全文使用内部 proof V3，日期保持 unknown；Evidence/Analysis 各自复核用途及完整版本，
> Delivery 强制保留“业务日期未审核”，总体 partial，不代表当前有效。关闭内容开关并重启恢复原日期门禁。
> 缺少用途或 business_validity 不放行。实际兼容提示词的字段白名单与紧凑语义合同同批更新，V1 不接该新字段。
> 最终真实归纳 c29421d2-dce1-4868-b59d-b3a74a04d868、比较 576e9cb9-62e9-499f-935b-6b9bb27b2d5a
> 均已交付，分别 10/16 个引用；审计为 GOAL_COMPOSITE_DELIVERY_PARTIAL、refused=false，持久化保留日期限制。
> 明确当前有效性的请求先澄清时间，补日期后的 47493ec4-ff45-4089-be79-5552915ad13e
> 仍以 DOCUMENT_BUSINESS_DATE_UNKNOWN 停止；查询日期不构成资料日期审核。
> 18:12:36 加载最终业务逻辑完成上述真实验收；18:23:12 再加载兼容最低依赖的既有序列化写法，业务 JSON/哈希不变。
> 健康状态见 runtime-health-content-final.json；受影响后端去重556、前端119通过，未跑全仓发布门禁。
> 没有创建日期审核、修改权限或替换原文；含图片 PDF/OCR、复杂 Word 等扩展入口仍在原计划留待办。
> 以下是早期阶段回归记录，最终证据见分析审查报告 18:19 接续：
> 最终保留代码的两组后端 XML 去重 292 项通过、0 失败/跳过，前端兼容先前 78 项通过；不是全仓发布门禁。
> 15:00 已重启 API，healthz/readyz 200。当前证据为 `restored-final.xml`、`document-comparison-intent.xml`、`runtime-health-intent.json`；
> 同目录 `catalog-projection.xml` / `final-entry.xml` 为已撤回实验的历史记录，不作功能完成证明。
> 范围与回退见[原分析 ADR 的 A2.1](../decisions/2026-10-17-analysis-quality-and-bounded-calls-v1.md)。

> 2026-10-17 文档回答组织：复用 `FF_V2_GOAL_DOCUMENT_SYNTHESIS_V1`（本地 true，typed/example false），
> Analysis 在原 Claim.text 中先组织简短概述、三级主题标题/短段落及独立原文摘录，再执行原核验。
> 摘录须逐字存在于该 Claim 实际所引正文中；不再每条重复完整文件名，正文数值及来源核验保留。
> Delivery 按已确认 dimension_id 聚合，缺维度保留顺序，使用简短标题和逐结论原引用，不改变 Claim 内容。
> 复合投影原 text/hash 不变，校验后另行呈现聊天正文；原 SSE/持久化继续使用交付正文。
> 气泡、CSS、前端解析器、业务明细与逐主体表格均未在本批调整；旧历史不自动重写。
> 开关依赖原全文与分析质量；API 重启加载，关闭综合开关并重启恢复原 summary/禁用 comparison。
> 自动回归和 PC 合成验证不代表真实模型表达验收，最新状态见[实施计划第 9 节](../plans/2026-10-16-internal-agent-delivery-and-auth-hardening.md#9-真实文档回答的连贯性已实施真实模型验收待完成)。
>
> 2026-10-17 分析质量：`FF_V2_GOAL_ANALYSIS_QUALITY_V1` 本地配置为 true（需重启 API），
> 复用 Goal Analysis 的候选、事实核验与 Delivery。原问题及已绑定维度的完整性单独检查；
> strict 缺项不交付该目标事实，allow_limited 明确部分回答，汇总状态为 partial。
> 加载事实部分交付配置时，普通文档证据链上的独立知识问答允许保留已逐条核验的事实；必答项缺失仍显示部分回答。关闭该配置则沿用严格指令。
> 纯缺项不会隐藏独立成功目标；权限、来源和核验失败继续按原规则关闭。
> 生成、最多一次格式修正、事实核验和覆盖检查共享原预算片与取消检查。
> 目录无载荷 empty 不伪装成已验证空目录，保持依赖阻断并保留独立成功回答。
> `FF_V2_GOAL_DOCUMENT_SYNTHESIS_V1` 本地 true，复用已选文档全文 v4 证据做归纳与内容比较，
> 依赖全文开关和分析质量；至少两份文档才比较，逐文档覆盖和引用均核验，关闭恢复旧 summary/禁用 comparison。
> 此段为初批状态；PDF/DOCX 后续扩展以上方 A2.1 为准。临时多附件、目录→全文依赖和结构化数值计算仍未在本批接入。
> 两项新配置需重启，尚未声明真实业务验收完成；成功检索后改变输入补证仍等待原执行接口扩展。
> 配置依赖、同步调用取消限制、回退及验收见[分析质量决定](../decisions/2026-10-17-analysis-quality-and-bounded-calls-v1.md)。

> 2026-10-16 聊天截图：对话输入支持屏幕/窗口单帧截图和 PNG/JPEG 粘贴，复用现有附件上传/解析/授权。用户消息的 `message-structured-result.v1` 新增类型化 attachments block，仅保存引用，在 primary 用户轮次事务与兼容写入中保持一致；刷新历史后按原会话重新鉴权读取原件并显示缩略图。前端展示属于五层主链外消费者，不新增 Execution 能力、SSE 或数据库列。桌面壳提供限定主窗口、主框架和本地应用 origin 的单次来源选择，通用媒体权限仍全部拒绝。沿用本地 true 的 `FF_V2_CHAT_ATTACHMENTS_V1`、`FF_V2_QUERY_ENVELOPE_V1`、`FF_V2_SERVER_SESSION_MEMORY`，模式 primary；API 重启生效，桌面壳更新需重开客户端，浏览器刷新即可。回退仅撤销本任务增量，原件保留；历史无引用的旧消息不猜测补绑。见 [实现计划](../plans/2026-10-16-chat-screenshots.md) 与 [附件合同](../api/chat_attachments_v1.md)。

> 2026-10-16 模型设置与聊天展示：设置页现为单列默认模型、服务列表、内联连接编辑和折叠高级设置，沿用草稿/测试/验证发布；聊天模型在发送旁展示，支持图标、分组搜索与键盘操作。图标仅投影当前授权已发布候选，受限读取复用原控制面，不改变资料外发授权、历史归属或 SSE。三个既有模型/网络/会话选择开关本地均为 true，未新增或改动；后端需重启 API，本次尚未重启。911 项前端、78 项定向后端/冻结评估与 14 项合成 API 浏览器测试通过，真实供应商及整体后端全库未验收。回退仅撤销任务补丁并重启，保留工作区其他修改。见 [交付与验证记录](../plans/2026-10-16-model-settings-dialogue-ui.md)。

> 2026-10-12 本地 MCP：Codex 已注册 `enterprise_rag_v2_readonly` STDIO 连接，四个 GET 工具查看知识库、发布文档目录和 ChangeJob；Owner 批准的四个写工具复用既有 API 上传、重命名、启停和重新处理文档。接入位于五层主链之外的管理控制面，不直接访问数据库/索引。`FF_V2_MCP_READONLY_V1` 与 `FF_V2_MCP_DOCUMENT_OPERATIONS_V1` 本地 true、安全示例 false，依赖有效 API_KEY、本地 API、table_facts 和发布管线，写工具另依赖 UI；每次调用检查开关，关闭写开关保留读取及已提交任务。上传仅限 MCP_UPLOAD_ROOT（当前 data/raw_documents），操作编号复用原 API 幂等，不自动发布。任务成功与活动发布沿用原契约分别展示。新增工具/代码/凭据/端口变化需重连 MCP，API 无需为适配器重启。见 [读取接口](../api/mcp_readonly_v1.md)、[文档操作接口](../api/mcp_document_operations_v1.md)及 [操作边界决定](../decisions/2026-10-12-mcp-document-operations-v1.md)。

> 2026-10-08 10:09 最新同题结论：默认范围已按所有者批准规则排除未发布旧库，来源/文档及每个子目标同步收窄；Goal 检索与日志使用既有十库上限，原 Fixed E0 自动三库上限保持。真实请求 `885f986b-e8e0-4920-979f-bf398b8b87cc` 已通过路由并完成三项目标检索，当前终止原因是三项证据均缺已审核业务日期；`release_business_date_reviews` 只读核验为0行。聊天现逐项说明日期未审核，不能通过关闭准入规则解决。资料日期与活动文件身份已整理到[默认范围修复决定](../decisions/2026-10-08-default-published-knowledge-scope-fix.md)供所有者审核；没有改资料/权限、创建审核或发布/激活 Release。120项范围/路由/执行/评估、后续24项候选、26项检索/日志、最后30项交接/终态检查通过（有重叠不相加），前端51项相关检查通过。API 10:08就绪、正常 Vite 与登录桌面可用；下方前端停机记录为历史。事实回答和引用尚未验收完成。

> 2026-10-08 同题真实回归：请求 `f854b69c-8575-4a95-afda-c0a05d5a29f0` 已通过模型字段类型校验，但以 `REQUIREMENT_COVERAGE_INCOMPLETE` 停在路由。v2 提示词现为不超过512字符的请求提供服务器计算的Unicode字符位置表，不改原问题、不自动扩大需求片段；长问题保留原路径。覆盖失败仅记录遗漏数量、前16个位置和片段边界，不记录正文。通过原已登录桌面的正常输入框复测，`d623975b-c9a1-49d8-b496-43db1af78632` 进一步暴露 `SHARED_CONDITION_SCOPE_AMBIGUOUS`；提示词补充“分别交付不表示共享时间，单目标日期不得提取为共享条件”。原严格校验、授权及数据范围继续生效，未加开关或改公共DTO/SSE；84项相关检查及随后71项定向/评估检查通过（有重叠，不相加）。API已加载本批修改，事实回答仍未验收通过；后续复测暂被并行npm安装导致的前端停止、命令链接缺失及esbuild文件锁阻断，未终止其它安装进程。

> 2026-09-30 同题重试追查：`dd497144-5b1f-49a3-8647-51f6197bd3a3` 的 schema 安全日志显示 `goal_candidates:string_type`、`task_candidate:string_type`、`time_expression:string_type`；`f6b62243-6590-4bf9-a9a7-cf7a3125eb31` 仍为 `task_candidate:string_type`。这证实上一批仅改善错误分类，未解决模型候选的类型不匹配。v2 提示词现补齐摘要、实体、时间、序号及片段字段的类型，并给出完整、可由 `parse_understanding_candidate_v2` 校验的 JSON 示例；不把模型数组强转字符串，不放宽 DTO。新增示例可解析及错误标量仍拒绝的回归，本批相关 57 项通过；API 已于本地 14:44 重启，readyz=200。原登录桌面的同题真实复测仍待完成；不据离线测试宣称业务问题已解决。

> 2026-09-30 多目标理解失败修复：截图请求 `180a2001-fa7d-432a-920b-f08b8c80ad48` 的真实原因是 `MULTI_GOAL_CANDIDATE_INVALID`，执行与检索均未开始；旧聊天投影误报为授权不足。现按路由处理决定将 grant-free 的 unsupported 结果投影为路由终止，保留原原因码；真正授权拒绝仍按权限终止。v2 提示词补齐交付对象和嵌套枚举，明确查询已有报告中的事实不等于生成报告，以及需求片段必须覆盖连接与交付措辞。严格解析、来源与权限校验继续生效；schema 失败仅记录固定字段名/错误类型，不记录模型正文。回归登记与隐私检查见 `test_multi_goal_candidate_failure.py`；本次后端及评估 271 项、前端相关 57 项通过。没有新增开关或公共 DTO/SSE 字段，需重启 API；原请求真实模型复测尚未完成，历史日志不足以确定具体无效字段。

> 2026-09-30 最新 P6 本地试用授权：所有者要求打开九旗，根 `.env` 与 local YAML 的多目标路由/执行、日期/主题审核、目录、TXT/Markdown 全文、订单、报告章节/HTML制品现均 `true`；代码及example保持默认关闭。独立续接 AES 密钥仅保存在本地 `.env`，原 Uvicorn/`app.main` dotenv 载入，部署进程环境优先。API 已重启，5100 healthz/readyz200，5173/login200；SQLite0054、业务日期审核记录0行。未批准的四项订单候选由本地 `governed_query.catalog: []` 覆盖隔离，旧订单/运单/司机查询也暂不可用；批准后仅录入批准项并重启。缺日期仍拒事实，原身份、来源、模型网络 scope、字段政策和审计不被开关绕过。P6首版实现接线已具备，但真实发布/模型/批准SQL/混合对话验收未完成。回滚九旗为false并重启，保留密钥和迁移；详见[P6最新审计](../reports/2026-09-30-p6-completion-audit.md)。下方较早default-off/未启动记录为历史。

> 2026-09-30 P6 增量：默认关闭的原执行器可交付目录元数据、已核验知识事实、受限 TXT/Markdown 全文摘要与治理 QueryCatalog 订单。目录 V2 后读当前 Release/审核主题，精确关联原批次；普通失败无载荷部分交付，准入拒绝不交付事实。全文保留完整 revision-blob 字节/字符证明，不能以 Top-K 或虚构索引 lineage 代替。订单按当前目录/实例权限/字段与行数政策读取，旧结果不当当前事实。Analysis V3/V4 保留原目标及终态，Composite Delivery 只组合同一 route/Grant/batch 的已核验输出及原 Citation；目录无公开引用。日期/主题的独立不可变审核清单方案已获批准，核心 Release 不变。知识片段原 membership 回执的 V2 checkpoint／准入 V4 已接正式聊天；报告已接默认关闭的原 ReportService/Store HTML 制品，原子保存及当前权限/审计成功才 ready，下载重核当前活跃 Release 和字段政策。P6 未完成；全部相关开关为 false，未切流、重启或执行真实迁移。

> 2026-09-11 开发启动器：桌面和 `start-dev.ps1` 每次启动检查当前代码的 Alembic head；有待升级版本时先停止本仓库 API、保留 SQLite 一致性备份、在副本演练迁移，再升级并校验实际库。最新版本直接复用，失败阻止 API 启动，不自动 stamp 或降级。备份在数据库相邻 `backups/startup/`。桌面 API 使用 `--no-reload`，健康检查默认等待 120 秒，避免源码变化反复打断模型预热；修改后端后点击“重新启动”或运行 `start-dev.ps1 -RestartApi`，普通启动仍复用健康服务。`-SkipMigrations` 显式关闭自动准备但保留原版本守卫。启动器新增代码需关闭并重新打开桌面客户端。Windows 协调进程退出后有界排空输出管道，仍要求退出码 0 与有效 READY。API/Web 真实健康检查均返回 200，重启约 16.4 秒、桌面重复启动约 2.5 秒完成；只做受影响定向验证。见[启动决定](../decisions/2026-09-11-development-startup-database-preparation.md)与[验收记录](../reports/2026-09-11-development-startup-repair.md)。

> Windows 共享启动流程也管理已配置的本机知识库嵌入。只有部署目标包含 `local-kb-embedding` 时，`start-dev.ps1` 才从 `LOCAL_EMBEDDING_PATH` 加载离线模型，监听已批准的本机回环地址，并在模型就绪后启动或复用 API。普通启动复用健康进程，`-RestartApi` 同时重启本仓库管理的 API 和嵌入进程。冻结维护运行时保持原有保护。启动失败可查看启动日志目录中的 `embedding.stderr.log`。知识库发布继续使用原有的内网嵌入快照。

> 2026-09-10 知识问答运行故障修复：已启用、非 shadow 的本地 reranker 改为 API lifespan 完成前预热，避免首次模型加载占用知识工具共享 10 秒预算；关闭/shadow 不加载，预热失败按既有可选重排规则明确降级。知识批次失败日志保留安全工具状态/错误码。业务标识不再被重复判为缺失实体；有效条件但无 Catalog 查询能力明确返回 `query_not_registered`。没有新增开关或放宽数据控制，需要 API 完成重载/重启。真实单次原问题在预热后检索 6.52 秒并到达 Delivery；当前 Analysis 仍以原文摘录为主，按牌号订单查询仍缺注册，不能宣告全功能恢复。见[故障报告](../reports/2026-09-10-knowledge-qa-runtime-incident.md)。

> 2026-09-10 固定模板 V2 与重复分析复用：已用明确的 conclusion/overview/finding/recommendation 内容 profile 固定四章节，支持嵌套条目、独立备注、原位材料表和按受众分组的逐条建议。HR 建议不再整组核验；只绑定本条建议的实际 finding 前提。相同已核验结果重复交付保持 view/hash/正文一致。新增 `FF_V2_ATTACHMENT_ANALYSIS_REUSE_V1`（本地 true、example false），依赖全文分析、`FF_V2_ATTACHMENT_DOCUMENT_TEMPLATE_V1` 和 primary 会话模式；复用既有持久化会话结果，每次重查权限/附件版本，显式“重新分析”绕过复用，同 correlation 的传输重试仍复用。开关变更重启 API 后生效，关闭复用开关恢复每次分析。真实 GLM 复验两次请求超时，尚未通过真实端到端验收；生产预算保留原 60 秒。以下旧模板段落为前一版本记录，HR 整组删除问题以本次逐条实现为准。见 [V2 决策](../decisions/2026-09-10-attachment-fixed-template-and-reuse-v2.md)、[接口约定](../api/attachment_document_template_v2.md)、[验证报告](../reports/2026-09-10-attachment-fixed-template-and-reuse-v2.md)。

> 2026-09-10 附件模板更新：结论、概览、主题列表/证明材料表格、对象分组建议依次交付，限制/状态/日期与断流提示后置。Analysis 内部表格整体核验后复用现有 VerifiedDataView 与 AnswerView，不增加检索或引用映射。`FF_V2_ATTACHMENT_DOCUMENT_TEMPLATE_V1` 本地 `.env`/local YAML=true，类型与 example 默认 false；依赖现有附件全文、GLM、Delivery。重启 API、刷新前端后生效，关闭并重启恢复此前提案结构；父级全文关闭不构造该链。86 后端/38 前端定向检查通过，无全量回归。真实模型仍有 HR 整组建议被拒绝，未宣告稳定 1:1 复刻；既有候选组核验不会因排版需求绕过。详情见 [模板 ADR](../decisions/2026-09-10-attachment-document-template-v1.md) 与 [执行报告](../reports/2026-09-10-attachment-document-template.md)。

> 本文只描述 `enterprise-rag-v2` 当前仓库和当前本地配置的真实运行状态。审计依据依次为真实 API 调用方、Container 装配、Service 调用链、领域约束、回归测试和只读数据库状态；类名、注释和历史 Batch 只作辅助证据。

统一状态标签：

| 标签 | 含义 |
|---|---|
| `CURRENT_PRIMARY` | 当前配置下的权威运行主链 |
| `IMPLEMENTED_DISABLED` | 已有实现，但当前根 `.env` 关闭 |
| `CONTROL_PLANE_ONLY` | 控制面或合同基础已完成，尚未进入对应业务执行 |
| `LEGACY_COMPATIBILITY` | 仍可运行或被适配器调用，但只承担兼容职责 |
| `SUPERSEDED` | 已被新机制替代，不再拥有当前决策权 |
| `NOT_IMPLEMENTED` | 尚无可用实现或当前入口明确返回未就绪 |

---

## 2026-09-08 知识问答 Skill 的已选范围接线

本地 `FF_V2_SKILL_KNOWLEDGE_SELECTED_SCOPE_V1=true`，重启 API 后生效。
`knowledge.answer-policy@1.2.0` 接收授权选库服务已经选好的 1–3 个库；
原 ScopeGrant 保持为授权上限，每个执行节点只访问对应的已选库。
“授权多个库但只需查询其中一个库”不再因为授权集合大于选中集合而失败。

链路为：授权选库 → V2 Skill 编译请求（固定选中集合与快照）→ 既有 PlanExecutor
逐库并行调用 → Evidence RRF/准入/充分性 → Analysis → Delivery → 交付前访问复查。
每库一次调用，总执行预算 10 秒。任一所选库的读取失败或权限/版本校验失败会明确终止，
不会伪装成问题不明确；本批不交付部分后端成功结果。

开关默认 false；关闭并重启恢复旧 Fixed E0 单库适配。无需数据库迁移或知识库重建。
详情与契约见 [已选范围 ADR](../decisions/2026-09-08-knowledge-skill-selected-scope-v1.md)。

## 2026-08-31 P0 API 边界鉴权（CURRENT）


`/api/chat`、`/api/workspace/route`、业务分析和全局观测/Bad Case 接口现按
“交互式登录会话 -> `AuthorizationContext` -> Capability -> 业务服务”的顺序执行。
部署 API Key 不再自动获得这些入口的管理员身份。全局观测只向 `system.audit.read` 开放，
不提供普通用户按 `request_id` 猜测读取的路径。2026-09-10 起，统一聊天出口通过
`QueryLogStream` 记录服务端身份、会话和最终诊断，新主链成功路径也会写入全局日志。
请求诊断可筛选各提问账号，并按可信 actor/session/request 绑定读取已保存的完整问答；
无可靠归属的旧日志仍标记未知。历史补录不计入耗时或成功率统计。
接口、补录和回滚说明见 [管理员问答诊断记录](../api/observability_conversations.md)。
路由矩阵、401/403 语义、0035 数据迁移和回滚边界见
[`API 边界鉴权加固 v1`](api_boundary_authorization_hardening_v1.md)。

---

## Batch 2.5 authorization convergence (CURRENT)

Functional permissions are resolved from the server-side formal
`AuthorizationContext`. Legacy `users.role`, ActorContext `role`, and
ScopeRegistry `role` are compatibility metadata only and cannot enlarge an
authorization outcome. The existing Department-to-KB QUERY Grant path remains
Resource Authorization V1; platform-management capability does not create
business KB query scope. See `legacy_role_security_convergence_v1.md` for the
audited disposition and the sole fail-closed legacy data-policy adapter.

## Batch 4 Resource Authorization V2 (SHADOW / PRE-CUTOVER)

`FF_V2_RESOURCE_AUTHORIZATION_V2=true` enables only the administrative Resource
Authorization V2 API, server-side preview, and V1/V2 comparator.  It does not
replace the normal-chat `AuthorizedScopeGrant`, eligible-KB, snapshot, release,
routing, or owner/shared compatibility paths.  The frozen V1 reader remains
the active runtime authority: exactly one active primary membership plus active
Department/Organization `QUERY` grants.

V2 independently reads the existing `knowledge_base_access_grants` table and
returns source-aware candidates for an active user. The configured canonical
Organization Grant applies to every ACTIVE, enabled user. An effective `PRIMARY` or
`SECONDARY` membership (active Department, membership window, and
`access_enabled=true`) may contribute an active, in-window Department
`KNOWLEDGE_BASE/QUERY` grant; an active, in-window direct `USER` grant is an
additional source.  V2 aggregates all sources per KB, but is diagnostic-only
until an approved later cutover.  Direct user grants require both a reason and
an expiry.  The `resource_grant_audit` history and `authorization_revision`
are written together for changes that affect effective access; natural expiry
and reason-only corrections do not increment the revision.  See
[`Resource Authorization V2`](resource_authorization_v2.md) and
[`Resource Authorization API V2`](../api/resource_authorization_v2.md).

`FF_V2_KNOWLEDGE_BASE_READ_VIEW=true` additionally enables a bounded
current-user UI projection at `GET /api/knowledge-bases/accessible`. For an
ordinary user it intersects formal read/query capabilities, the selected
runtime authorization truth, and a valid ready Active Release so the user sees
only queryable published knowledge spaces. With
`FF_V2_PLATFORM_MANAGER_ALL_PUBLISHED_KB_READ=true`, an active actor that also
has `system.platform.manage` sees every valid published Release in this
**read-only catalog only**; the response marks it with
`catalog_visibility=platform_manager`. This does not modify chat retrieval,
ScopeGrant, row/field policy, or ordinary resource authorization. Empty grants
return an honest empty catalog; authorization or lineage integrity failures
fail closed. The response excludes owner/shared compatibility fields,
candidates, tasks, paths, and management controls. See
[`Readable Knowledge Base Catalog v1`](../api/readable_knowledge_base_catalog_v1.md).

## 交付闭环与运行版本验收

适用于已约定范围内的开发、修复和配置加载。复用本模块已有任务记录与证据目录，不另建审批体系；
既有批准范围直接完成，生产发布、共享维护和真实业务验收仍按各自明确授权执行。

### 完成状态分别记录

| 状态 | 必须有的证据 | 不能据此宣称 |
| --- | --- | --- |
| 本地开发完成 | 具体问题、最小补丁、当前源码身份、受影响调用方和合同 | 共享服务已经加载 |
| 定向验收通过 | 受影响正反例、实际批次结果及使用的配置/材料 | Mock、合成资料已经代表真实业务验收 |
| 独立实例已加载 | 独立端口、隔离库、目标身份、启动及正式接口行为 | 用户当前访问的实例也已加载 |
| 共享实例已加载 | 获批目标与配置、进程身份、正常停止/启动记录、受影响正式接口的实际返回 | 健康检查或磁盘开关为 true 就证明修复生效 |
| 正式页面验收通过 | 正式登录、同一实际服务、原操作路径、关键字段/结果、刷新或重开后的表现 | 仅凭后端接口通过就证明用户已可用 |
| 发布/业务验收 | 对应明确授权、实际发布版本及约定业务用例证据 | API 加载自动批准模型/技能发布或恢复真实业务 |

一个模块可记为“本地开发及定向验收完成，部署待办”；部署未完成不重新打开已完成的开发任务，
也不能把它表述为用户端已交付。只有相关代码或配置变化才重开受影响验收，不重复全仓审计或累加测试数量估算完成度。

### 从修复到用户可用的操作顺序

1. **确认用户实际访问的链路。** 记录前端地址与代理、API 地址/端口、进程 PID/创建时间、启动命令、
   源码与配置来源、目录/缓存和当前发布身份。沿原失败请求核对关键输入输出；区分新前端配旧后端、
   缓存未更新、目录缺项和实际功能缺陷，不直接让用户反复刷新或重填。
2. **完成最小修复与定向验证。** 保留原失败证据，检查共享调用方和正常/拒绝路径。将测试绑定实际代码、
   配置与材料；界面 fixture、独立 API、真实模型、正式页面的证据分别标记。无关且未受修改影响的证据继续有效。
3. **准备具体加载目标。** 形成完整可启动快照，包含所需未提交补丁、资源、依赖和配置白名单，密钥只保留受控引用。
   记录精确目标/回退身份、启动方式、端口、数据库兼容性、正常启动恢复可能产生的状态写入、独立演练与停止条件。
   说明回退能撤销什么；功能降级或局部补丁回退不能冒充完整源码回滚。冻结目录不再编辑，后续目标必须有新身份。
4. **按已批准范围加载。** 已获具体批准不重复申请；尚缺共享维护授权时，先完成全部准备，再只申请具体操作。
   执行前复核源码/配置漂移、目标进程、活动请求/任务及容器。遇到新改动、未知连接、未排空或清理不明即停止，
   不覆盖其他窗口、不强杀、不直接改任务状态。HTTP/SSE 以连接结束为准，后台任务另查；保留的读取/健康入口明确列出。
5. **证明实际加载。** 正常退出、端口释放和新进程启动后，将 PID/创建时间、命令、目标与配置身份关联到受影响正式接口。
   必须检查能区分修复前后的实际字段或行为，不能只查 `/health`、磁盘文件或静态开关。失败则按获批回退范围执行并留证；
   不扩大为模型切换、技能发布或业务恢复。
6. **走完原用户路径。** 在用户实际访问的前端和 API 上正式登录，复现原操作，核对关键字段、错误提示及刷新/重开后的状态。
   涉及文件交付时，另核对当前权限、已验证候选、实际下载 hash 与历史；保存、模型调用、发布仅在任务授权范围内执行。
   不用管理员试跑代替员工流程，不用拦截响应或 fixture 冒充正式接口。仅验证表单时，取消退出并明确未保存。
7. **交接并关闭对应项。** 更新现有状态表：问题、原因、改动、实际加载版本、验收证据、用户下一步、未覆盖范围和最小剩余条件。
   缺维护批准就写“部署待办”，缺正式页面验证就写“页面待验”，不说“已解决，刷新即可”。达到约定标准的子项明确关闭，
   新建议进入后续版本。负责人对原因的独立判断另行记录，不增加开发或部署门槛。

### 模型能力预填的操作实例（2026-10-25）

新前端已显示“能力与上限”时，共享旧 API 仍返回 `model-catalog.2026-10-22.v1` 和空目录，导致无建议值；
本地实现与独立弹窗通过不能消除这个部署缺口。按获批目标加载后，正式目录、Pro/Flash 编辑页及刷新恢复分别验证，
以[本次加载记录](../reports/model-destination-20261025/capability-load.md)的实际进程与证据为准。

管理员刷新模型配置页、重新打开模型编辑框后，可用“应用目录建议值”填入类型、已知能力和资料依据；
已有手填值不会被静默覆盖。新选已知模型按目录预填，未知型号保持未知。保存修改只写草稿，测试、发布和用途预算另行处理；
模型上限不是每次调用额度，目录列出也不证明推理成功。本次正式页面仅应用到表单后取消，没有替管理员保存或发布。

2026-10-25 后续模型选择修订：负责人已批准取消“仅默认服务连接”的限制。聊天选择器按当前发布列出可用的对话模型，打开时重新读取可用性，按实际供应商分组；选择后仅修改当前会话的回答绑定，全局默认及 OCR/Embedding 等专用用途保持。接收方提示随选择更新，原资料授权不跨供应商继承，运行中请求保持原快照。实现、独立验收与共享实际加载状态分别见[模型选择交付记录](../reports/model-destination-20261025/cross-provider-selection.md)。沿用 `FF_V2_CONVERSATION_MODEL_SELECTION`，不新增开关；关闭时旧接收方 hash 不匹配必须明确拒绝，不能静默换供应商。

## 0. 当前运行真值

以下第 0–6 节保留原审计批次的运行基线和当时的路径状态，供查历史证据。当前源码接线与本机根配置以本页开头的 [2026-11-09 源码接线与开发状态](#2026-11-09-源码接线与开发状态) 为入口，实际运行数据仍须核对目标实例。

### 0.1 审计基线

| 项目 | 当前值 |
|---|---|
| 审计时间 | 2026-08-25 +08:00 |
| 统一报表状态刷新 | 2026-09-09 +08:00 |
| Git 分支 | `codex/da2-sales-logistics-contracts` |
| Git HEAD | `8a1d29b285484076fff653eb802b0ce6aebf94d5` |
| 工作区 | 审计开始前已存在未提交修改；Sales & Logistics Analytics V1 变更尚未提交 |
| Alembic 代码 head / `data/app.db` revision | `20260909_0042` / `20260909_0042`；备份、演练和完整性证据见[本地迁移记录](../reports/2026-09-09-governed-reporting-local-migration.md) |
| 持久化 | `sqlite`，主状态库为 `data/app.db` |
| 当前应用 Release manifest | `rel-20260721-073257`，hash 有效且 `active=true`；记录的 Git commit 是 `90a60d5e...`，不是当前 HEAD |
| 配置优先级 | 根 `.env` 是运行真值；YAML 仅为审计镜像，不能单独启用能力 |

### 0.2 当前 Primary 路径

当前架构权威状态为 `CURRENT_PRIMARY`：唯一运行时责任链是
`Query Routing -> Execution -> Evidence -> Analysis -> Delivery`。这里的
“五层”描述职责与合同边界，不等于所有能力都已经完成五层切流；以下各路径仍按真实接线
分别标记 `CURRENT_PRIMARY`、`CONTROL_PLANE_ONLY` 或 `LEGACY_COMPATIBILITY`。
Frontend 是 Delivery 输出的消费端，不是第六层。

普通聊天的唯一真实入口状态为 `CURRENT_PRIMARY`：

```text
Vue 智能对话
  -> runBusinessTurn / streamChat
  -> POST /api/chat
  -> LegacyChatIngressAdapter（受控输入适配）
  -> QueryEnvelope + RuntimeSnapshot
  -> 单次 ContextPacket
  -> GLM UnderstandingCandidate
  -> 确定性槽位/策略/授权收口
  -> GoalRouting
  -> AuthorizedScopeGrant
  -> RoutePlan
  -> LegacyExecutionIntentAdapter
  -> doc / db / business / hybrid / direct_answer_no_tools
```

短期记忆只在 Query Routing 组装一次。`primary` 模式通过 `begin_turn` 同时
取得受 actor/session/revision 约束的请求前历史快照，并以它替换不可信的客户端
`history`；`shadow` 模式只读取一次服务端快照用于安全比对，继续使用客户端历史且
不写入；`disabled` 模式保持兼容请求不变。随后生成的 `ContextPacket` 固定为
`context-packet.v1`，并携带选择模式与原因。Execution、Evidence、Analysis、
Delivery 以及 RAG 兼容适配只消费同一个 packet 或其纯投影，不再读取会话存储。

`decide_route` 仍会为兼容或观测而计算，但有效 `RoutePlan` 存在时不能覆盖计划；旧 `kb_id` 路由表不再是普通聊天总入口。

文档知识问答的当前主链状态为 `CURRENT_PRIMARY`：

```text
knowledge Goal + ScopeGrant
  -> Department / Organization ACTIVE QUERY Grants
  -> EligibleKnowledgeBaseSet
  -> RetrievalTargets（1–10 个，稳定排序）
  -> 精确 AuthorizedKnowledgeBaseSnapshot
  -> AnswerService（执行全部 targets，同时最多 3 个任务）
  -> 每库检索结果 -> 全局 RRF -> 一个 EvidencePack
  -> DocumentRagPrimaryRuntime
  -> ExecutionResultBatch -> Governed Evidence + Sufficiency
  -> Verified Analysis -> Delivery Plan / AnswerViewModel
  -> 兼容 answer_delta + canonical citations
```

当前本地正式验收环境 `FF_V2_DELIVERY_VIEW_SSE_V1=true`，普通聊天发布受控
`answer_view` SSE；安全示例配置仍为 `false`。

### 0.3 当前主要开关

- QueryEnvelope、Query Understanding Brain、GoalRouting、ScopeGrant、RoutePlan、统一聊天入口：均为 `true`，状态 `CURRENT_PRIMARY`。
- 动态 Grant 目录、授权资源路由、KB Release pipeline、请求级 Snapshot、Document RAG Primary：均为 `true`，状态 `CURRENT_PRIMARY`。
- Profile 语义选库：根 `.env=true`，状态 `CURRENT_PRIMARY`；在授权且可运行的候选快照内选择最多 3 个 KB。
- Delivery View Model 与 Delivery View SSE：本地均为 `true`，状态 `CURRENT_PRIMARY`；示例配置默认关闭。
- Governed Report Narratives：`true`，状态 `CURRENT_PRIMARY`（仅消费已核验 AnswerView/ReportSnapshot）。
- Entity Registry：`true`，但无活动发布和字段映射，状态 `CONTROL_PLANE_ONLY`。

### 0.4 当前真实数据摘要

- Knowledge Base：10 条，其中 8 条 active、2 条 deleted。
- ACTIVE QUERY Grant：1 条，`Organization organization-default -> KB pdf`；没有 Department QUERY Grant。
- Active KB Release：1 条，属于 `policy-v2`；但该 KB 为 `PENDING` 且没有 QUERY Grant。
- 被授权的 `pdf` 为 `CONFIRMED`，但仍是 `legacy` 且没有 Active Release。
- 当前 Grant、分类、Release 与 artifact 条件的交集为 **0 个 Eligible Knowledge Base**。
- Entity Registry：0 draft、0 release、无 runtime pointer、0 active entity；LF 分析不依赖该通用实体目录，而使用 Owner 批准的精确 Profile/Binding/Gate 闭包。
- 销售物流分析正式源为只读 Oracle：销售 `DISSUSER.LF_CESHI`（2024-01-02..2025-12-31），物流 `EXPUSER.LF_CESHI`（2024-01-01..2025-12-31）。SQLite 快照只保留 validation-only，不能进入 LF runtime selection。
- 报表：26 个 snapshot，其中 2 个为 `report-snapshot.v3`；0 个当前 job。

---

## 1. 当前权威运行链

### 1.1 摄入

状态：`CURRENT_PRIMARY`。

根 `.env` 开启 `FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE=true`。上传、替换、重命名、检索启停和删除先进入 `KnowledgeBaseChangeService`，形成不可变 Revision、候选 ContentVersion 和 ChangeJob，不直接改写在线 Release。

```text
管理端文档变更
  -> 安全校验与内容 hash
  -> 不可变 Document Revision
  -> 候选 ContentVersion / ChangeJob
  -> 人工批准 ProfileVersion
  -> 离线构建 DocumentIndexVersion + TableFactIndexVersion
  -> 构建 ProfileIndexVersion
  -> 构建并验证 KnowledgeBaseRelease
  -> 显式 activate / rollback CAS
  -> active_release_id
```

管理 API 位于 `/api/admin/knowledge-base-operations`。`pending_activation` 只表示候选被冻结，不表示在线检索已经切换。

一键发布的 readiness 会返回精确候选 `ContentVersion ID + manifest hash`。管理员核查的画像和最终 publish 请求都必须绑定这一组合；文件在核查期间发生变化时，旧画像自动失效，服务端在产物创建前再次 fail closed。

向量存储从 Alembic `20260828_0034` 起使用 `(collection, kb_id, record_id)` 作为物理身份。共享 collection 只是基础设施复用，不代表状态互通；所有 KB-local 读、改、删都显式携带 `kb_id`，metadata 归属缺失或冲突不能由请求上下文补齐。历史派生数据仅可通过 `scripts/maintenance/knowledge_base_vector_hygiene.py` 按显式 KB dry-run 巡检；执行还需逐库二次确认，任何被 index、ContentVersion、Document 或当前 ingestion job 引用的记录都受保护。

文件“检索”开关在 Release 模式下创建 `set_document_enabled` ChangeJob，只改变候选 ContentVersion manifest；只有后续 Release 构建、验证并激活后才影响新请求。

Release 模式关闭后的即时 raw/vector/TableFact 摄入状态为 `LEGACY_COMPATIBILITY`。Markdown 结构化、XLSX 增强、PDF 噪声过滤和 GLM OCR 当前开启。TableFact 表格映射不等于 Entity Registry 的业务数据库字段映射。

### 1.2 文档知识问答

状态：`CURRENT_PRIMARY`。

1. 前端普通聊天不提交 `kb_id`、`resource_ids`、`resource_scope_mode` 或 `collection_name`。
2. `/api/chat` 从认证 principal、owned session 和活动应用 Release 构建可信 `QueryEnvelope`；旧客户端资源字段也只是 requested scope，不是授权。
3. Query Routing 只读取一次共享上下文。Query Understanding Brain 只输出不可执行候选，确定性订单号、时间、实体和授权事实优先。
4. `GoalRoutingService` 产生 Goal，`AuthorizedScopeService` 签发 `ScopeGrant`，`RoutePlanService` 产生并校验 `RoutePlan`。
5. knowledge Goal 先固定全部 Eligible 候选快照，再按精确 ProfileIndex/ProfileVersion 绑定做 Profile Top-3 语义选择。
6. `AnswerService` 对每个固定 target 最多检索一次；跨库 RRF 比较 rank，不比较不同索引的 raw cosine score。
7. 只有通过 KB、Release、Document/Revision 和 artifact lineage 校验的结果进入一个 `EvidencePack`。
8. `DocumentRagPrimaryRuntime` 把同一次结果收口为 Execution、Evidence、Verified Analysis 和 Answer View，不进行第二次隐藏检索。
9. Citation 从同一 Evidence/Citation Catalog 投影，前端不重建引用。

普通常识或闲聊走 `general_conversation -> direct_answer_no_tools`，只调用回答 Generator，不进入知识检索、数据库或业务工具。这里的“no tools”只描述当前请求的执行策略，不代表系统缺少知识库、受治理业务数据或当前会话附件能力；助手不得把本轮未调用表述为全局无法调用。状态：`CURRENT_PRIMARY`。

当专用语义理解 Provider 超时、连接失败、返回空响应/非法 JSON，或候选低于受理置信度且没有安全的确定性 Goal 兜底时，Query Routing 返回可重试的 `SEMANTIC_UNDERSTANDING_UNAVAILABLE` 拒绝。Delivery 对用户显示“语义理解服务暂时不可用，请稍后重试”，不创建 Pending 澄清状态，也不得把系统故障描述为用户任务不明确。该请求在路由阶段终止，不进入授权、检索或执行。

当前 Eligible 集为空，所以知识问答会在生成前得到安全的无候选结果；这不是前端选库问题，而是 Grant 与 Active Release 没有形成可运行交集。

### 1.3 部门授权多知识库检索

本地 CrossEncoder 由 API 在独立子进程中预热和运行，模型文件仍由 `retrieval.reranker.model_path` 指定。API 通过私有管道传递已授权的候选正文和问题，接收相关性分数。重排的排队和推理共用 6 秒预算。进程退出、超时或分数无效时保留重排前的候选顺序、记录未应用重排，并继续原有证据校验。子进程退出或超时后，API 在后台预热新进程，期间的请求沿用原排序。每次预热最多等待 45 秒，预热失败时保留原排序直到下次 API 启动；API 正常关闭时清理子进程。沿用现有重排配置，加载此修复需要重启 API。

状态：`CURRENT_PRIMARY`。

```text
认证 actor/session
  -> 恰好一个 ACTIVE primary Department
  -> Department ACTIVE QUERY Grants
  + canonical Organization ACTIVE QUERY Grants
  -> 稳定去重授权 KB 集合
```

admin、analyst、viewer 的普通聊天都经过同一规则。管理员身份、KB owner、`owner_actor_id=NULL`、KB 名称和前端参数都不会创建授权。`owner_actor_id=NULL` 不再代表正式公共知识库。

| 对象 | 当前职责 | 明确不负责 |
|---|---|---|
| `AuthorizedScopeGrant` | 固定 capability/source/KB/document/row/field 最大授权边界及版本/hash | 不保证每个 KB 可检索 |
| `EligibleKnowledgeBaseSet` | 在 Grant 内检查 CONFIRMED、非 emergency、`release_v1`、ready Active Release 和 artifacts | 不固定本次读取版本 |
| `RetrievalTargets` | 稳定排序、去重的精确候选集合；最多 10 个 | 语义选库启用后不代表全部执行 |
| `AuthorizedKnowledgeBaseSnapshot` | 只固定精确 targets 的 Release、内容、文档索引、TableFact 索引、Profile 和 ProfileIndex | 不捕获整个 ScopeGrant |

硬边界：

- 普通主链最多固定 10 个候选 targets；第 11 个明确拒绝，不静默截断。
- 语义选库从候选快照中选择最多 3 个 KB；检索最大并发数仍为 3。
- 完成先后不改变 Evidence 顺序，结果按受治理 route order 合并。
- 不同 KB 可以固定不同 `ProfileIndexVersion`；联合搜索要求这些 artifact 使用同一 embedding fingerprint，并逐 KB 校验精确 ProfileVersion。
- 语义开关关闭并重启后，主链恢复执行全部 1–10 个 Eligible KB。
- 普通用户页面没有知识库选择器，也没有 scoped/all-authorized 手工范围选择。
- Snapshot 前、检索前、Evidence ingress 和 Delivery/Citation 前重验授权与 lineage；撤权、会话撤销、emergency 或错绑均 fail closed。

### 1.4 会话附件持久化与用户入口

状态：`CURRENT_PRIMARY`（受 `FF_V2_CHAT_ATTACHMENTS_V1` 保护）。

附件原文件、提取文本、分析清单和安全元数据保存在私有
`data/chat_attachments/<attachment_ref>/` 目录，因此 API 服务重启不会清空附件。
智能对话页的“会话附件”抽屉只调用 actor/session 双重校验后的列表、原文件读取和删除接口，
不读取提取文本，也不把附件解释为知识库文档。切换会话会重新读取该会话列表；上传和删除后
数量即时刷新。删除 owned session 后同步删除该 actor/session 的附件目录；跨账号、跨会话和
不存在的引用统一不可见。

当前生命周期文案为“随会话保留”。自动 TTL 仍未配置，因为保留天数属于 Owner 决策；未来
引入 TTL 时必须保持相同授权边界、审计和回滚语义。

附件上传传输另有 `FF_V2_CHAT_ATTACHMENT_ASYNC_JOBS` 控制的异步作业路径。启用时，前端先
读取当前会话的 capability，再以 `client_correlation_id` 创建作业，并轮询 actor/session 双重
校验后的安全状态；上传字节进度最多显示 99%，之后只显示校验、解析和保存阶段。作业状态与
状态转换事件保存在 SQLite，原始文件字节仍只交给既有 `ChatAttachmentService`，不进入作业表。
作业 deadline 为 120 秒、状态保留 24 小时；只有 `ready` 返回 `attachment_ref`，失败只返回
安全错误码。关闭开关并重启后 capability 返回 `sync_v1`，前端继续使用原有 HTTP 201 同步
上传接口，已完成附件不受影响。完整合同见
[`chat_attachment_job_v1.md`](../api/chat_attachment_job_v1.md)。

长文本附件的五层基础链已经具备独立的范围授权、全清单 Execution、Evidence 闭包、
exact-excerpt Analysis、`temporary_attachment` Citation 和确定性 Delivery seam。附件 Citation
只进入受治理的 `AnswerViewModelV1.citations`，使用既有 `file_id` 承载附件引用；旧
`CitationsEvent` 形状与知识库引用语义不变，附件预览也不写入长期 Citation catalog。

当前状态仍是“内部语义 Analysis/Delivery 已实现、生产聊天未切换”。语义候选会覆盖全部
受治理片段，并由独立 verifier 按 Claim 引用的 Evidence 逐项验证；未通过的候选不会进入
Delivery。因此即使本地 `FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1=true`，GoalRouting/chat
入口仍未绑定这条新链。在线请求继续走原 20,000 字/文件、48,000 字/请求的稳定兼容路径。
下一阶段只做单主链 facade/chat/SSE 切换、非流式行为定案和 flag-off 回滚验收。

### 1.5 DB 与业务分析

#### 精确 DB 查询

状态：`CURRENT_PRIMARY`。

`RoutePlan -> db -> DbService -> QueryCatalog -> RoutingSqlExecutor` 是当前精确订单/运单查询路径。无确定性槽位时拒绝全表扫描；SQL 参数绑定，并由 role/source/row/field policy 约束结果。

`application.local.yaml` 配置了两个只读 Oracle slot（销售、物流），均要求非 root。MySQL executor 已实现但当前没有启用 MySQL slot；`InMemorySqlExecutor` 只在测试环境使用。

| 路径 | 状态 | 当前含义 |
|---|---|---|
| Oracle sales/express | `CURRENT_PRIMARY` | 本地配置选中的只读 executor；已完成 schema fingerprint 与真实聚合对账 |
| MySQL | `IMPLEMENTED_DISABLED` | 实现存在，但当前无 enabled source slot |
| InMemory | `IMPLEMENTED_DISABLED` | 只在 `app_env=test` 使用，不是业务数据源 |

#### 描述性经营分析

状态：`CURRENT_PRIMARY`。

LF 销售物流分析的当前主链由 `RoutePlan` 进入既有多节点 Execution 能力，并通过精确
DataProfile / SourceBinding / DQ Gate 闭包访问只读 Oracle。SQLite validation snapshot
仅保留给通用旧分析路径和验证用途，禁止进入 LF runtime selection，也不能作为 2024—2025
正式验收来源。

`BusinessService` 内部能力路由器只在已经确定的 business Goal 内分派 descriptive analytics、business lookup 和报告请求，不再拥有顶层 Query Routing 权限。

#### Hybrid 与通用运行时基础

- `hybrid` 适配到 `_run_hybrid_answer`，状态 `LEGACY_COMPATIBILITY`；尚未进入 Document RAG Primary 的完整 Evidence/Analysis 闭环。
- Container 已构造通用 `PlanExecutor`、Evidence assembler、sufficiency judge、verified snapshot builder 和 delivery planner；LF 指标与固定销售月报已使用该五层闭环，其他通用 business/db/hybrid 分支仍为 `CONTROL_PLANE_ONLY`。
- 当前五层权威边界是 `Query Routing -> Execution -> Evidence -> Analysis -> Delivery`；Delivery 是独立第五层，只消费已验证 Analysis 输出和 Evidence 拥有的 Citation 身份，不是可绕过 Evidence 的数据访问层。

### 1.6 报表与 Delivery

独立 `/api/reports` 状态为 `CURRENT_PRIMARY`：生成 job、读取 snapshot、预览、HTML 预览、导出状态、下载和列表均已接线。Report Store 按 `schema_version` 分派 `ReportSnapshotV4`、`ReportSnapshotV3` 与更早 Snapshot；统一受治理新写入使用 V4，旧记录继续按原格式只读。

报告读取额外经过逐行完整性隔离：先认证与校验 `report.read` / `report.export`，再以不解析正文的元数据执行所有权过滤，最后才校验不可变 payload。合法历史 V3 由显式只读历史模型验证；真正异常的行保留在库中但不会拖垮列表，也不能进入详情、预览或导出。普通用户只收到统一安全的 409，具有 `system.audit.read` 的管理调用方可从列表响应头取得受控异常数量。完整契约、哈希规则和恢复流程见 `docs/api/report_snapshot_integrity_v1.md`。

关闭 `FF_V2_GOVERNED_STANDARD_REPORTS_V1` 时，固定销售月报仍由普通 `/api/chat` 的专用兼容协调路径触发。它复用现有五层组件，分别处理三个现有单指标
节点，再把同请求验证结果冻结为一个 `ReportSnapshotV3`；当前并不是统一的报告级五层 run。
HTML/PDF/XLSX/CSV 均消费同一 Snapshot 与 ReportRenderModel，不在导出时查询 Oracle、调用模型、
重新计算指标或重新解析时间。真实 Chromium PDF renderer 已完成验收。

当前标准报表 Delivery 使用 `report-renderer-2.4.1`，销售模板为
`sales_analysis_v1@2.6.1`，物流模板为 `logistics_operations_v1@1.0.1`。新生成的 V4
展示快照从已冻结 KPI 标签/显示值和 typed period 生成摘要与时间列，将内部
`title_key` 确定性映射为中文展示名。HTML/PDF 的结构页按每页最多两张表拆页，
全部冻结表均会进入展示，不合并或重算其数值。这些改动只影响新冻结的
presentation；原 `Claim` / `Calculation` / `Limitation` 内容、引用和哈希不变，
旧 V4 restore 仍读取它自己的 frozen presentation，不静默重算。

统一受治理销售日报、周报、月报的按需主链、精确历史 Analysis 临时转报、周期计划管理、站内通知和独立物流报表 family 已实现并通过定向门禁。新链只沿
`Query Routing -> Execution -> Evidence -> Analysis -> Delivery` 扩展：
`QueryEnvelopeV2`、`RoutePlanV2` 和 `AuthorizedScopeGrantV2` 只为显式历史
`AnalysisOutput` 增加精确 versioned ref；`ReportRequestPlanV1` 是相邻请求 artifact，不是第二个
顶层执行计划。标准销售报表复用既有三个 LF metric capabilities、`ExecutionPlan`、
`PlanExecutor` 和同一 Evidence/Analysis/Delivery 闭包，最终冻结 additive `ReportSnapshotV4`。
临时转报从持久化的精确 `AnalysisOutputEnvelope`、Verified Analysis、Citation 和 Delivery 闭包生成 V4，不重新执行查询；读取、路由、预览、导出和打开均按当前 actor 与 scope 重验。
V3 和更早的 legacy 报表合同没有原地放宽，继续只读兼容。详见
[`统一受治理报表 v1`](../decisions/2026-09-08-unified-governed-reporting-v1.md)。

当前状态标签含义如下：`IMPLEMENTED` 说明代码和合同已落盘；`FOCUSED_GREEN` 说明计划列出的
定向门禁通过；`TECHNICAL_GATE_GREEN` 说明最终冻结源码、真实产物和全量回归已闭合；
`PENDING_OWNER_ROLLOUT` 表示尚未获准对目标用户或更广流量放量。技术通过不会自动触发放量。

| Task | 当前状态 | 已闭合边界或剩余项 |
|---:|---|---|
| 1 | `IMPLEMENTED` | 五层主链、Report/Analysis 边界、标准/临时报告和调度控制面 ADR 已接受 |
| 2 | `IMPLEMENTED / FOCUSED_GREEN` | V2 请求/路由/授权 ref、`ReportRequestPlanV1`、`ReportSnapshotV4` 均为 additive 合同 |
| 3 | `IMPLEMENTED / FOCUSED_GREEN` | report kind/family/period/mode/analysis ref 仅为不可信候选；模型不能生成授权或模板 |
| 4 | `IMPLEMENTED / FOCUSED_GREEN` | Phase 1 标准销售报表开关及依赖、默认关闭镜像和 V3 回滚边界已同步 |
| 5 | `IMPLEMENTED / FOCUSED_GREEN` | Asia/Shanghai 与组织时区下 completed/current-to-date/exact 的 aware half-open 窗口已确定化 |
| 6 | `IMPLEMENTED / FOCUSED_GREEN` | 显式标准请求执行、模糊请求最小澄清、历史 Analysis 精确授权和 exact historical Analysis→V4 已闭合；ad hoc 保持 typed `no_execution`，不会重查数据 |
| 7 | `IMPLEMENTED / FOCUSED_GREEN` | 标准报表把三个既有 LF capability 编译进同一 ExecutionPlan；ad hoc 的 `no_execution` handoff 直接进入 Delivery/V4 |
| 8 | `IMPLEMENTED / FOCUSED_GREEN` | 三 KPI 的 Evidence/Analysis、窗口角色、可选趋势/同比 limitation 与核心失败拒绝已闭合 |
| 9 | `IMPLEMENTED / FOCUSED_GREEN` | V4 冻结 verified presentation；renderer 2.4.1 和销售 2.6.1/物流 1.0.1 模板显式版本化 Delivery 改动，四格式仍来自同一 snapshot/render hash，frozen Claim 不变 |
| 10 | `IMPLEMENTED / FOCUSED_GREEN` | V4 稳定 series/幂等、不可变 revision/supersession、durable canonical HTML、0042 request→snapshot 精确恢复关联、archive 与恢复读取已闭合 |
| 11 | `IMPLEMENTED / FOCUSED_GREEN` | 普通 chat 已接 V4 report-level coordinator；三个核心 KPI 均进入绑定 Snapshot ref 的 inline summary；SSE 断线后后台继续冻结，并可按 request_id 恢复；flag-off 回到固定月报 V3 |
| 12 | `IMPLEMENTED / FOCUSED_GREEN` | Report Center 的 V4 列表、版本、预览、导出、归档和逐动作实时 scope 重验已闭合 |
| 13 | `FOCUSED_GREEN / TECHNICAL_GATE_GREEN / PENDING_OWNER_ROLLOUT` | 冻结报告/query-understanding 门禁及 exact historical Analysis→V4 已通过；renderer 2.4.1 上的销售/物流真实四格式和逐页视觉复核已通过 |
| 14 | `IMPLEMENTED / FOCUSED_GREEN` | definition/schedule/run/recipient/delivery 的不可变合同已落盘 |
| 15 | `IMPLEMENTED / FOCUSED_GREEN` | 调度开关、`20260908_0039` 控制面和 `20260908_0040` 审计关联迁移已落盘；非空控制面拒绝有损 downgrade |
| 16 | `IMPLEMENTED / FOCUSED_GREEN` | 纯调度协调器、租约、ready deadline、latest-only backfill、durable failure，以及生产 current-auth/readiness 接线已验证 |
| 17 | `IMPLEMENTED / FOCUSED_GREEN` | 站内投递、纠正版、retention/purge audit 与通知 HTML 的 open-time 重验已验证 |
| 18 | `IMPLEMENTED / FOCUSED_GREEN` | definition draft/publish/retire、不可变修订、schedule lifecycle、后台 worker、计划/运行/通知 API 与 Report Center 已闭合；flag-off 保留历史只读并拒绝变更 |
| 19 | `FOCUSED_GREEN / TECHNICAL_GATE_GREEN / PENDING_OWNER_ROLLOUT` | 生产 worker 使用持久身份 current-auth、LF readiness、真实 Coordinator 和站内 Delivery；核心证据失败不投递；真实 worker 的 300 秒隔离 SQLite stop/restart smoke 已通过；尚未批准目标用户或 broad rollout |
| 20 | `IMPLEMENTED / FOCUSED_GREEN / TECHNICAL_GATE_GREEN / PENDING_OWNER_ROLLOUT` | 独立物流日/周/月复用同一请求、执行、Evidence、Analysis、V4、调度、投递和四格式链；LF 业务闭包已获批准，renderer 2.4.1 四格式已完成真实工程验证；开关保持 false，正式权限、重启、rollout/cutover 与正式 EP 扩展仍由 Owner 决定 |
| 21 | `TECHNICAL_GATE_GREEN / PENDING_OWNER_ROLLOUT` | 最终冻结源码后端全量 `4369 collected / 4361 passed / 8 skipped / 0 failed/errors`，evaluation `145 passed / 31 skipped / 0 failed/errors`；两族真实四格式及视觉复核已通过。目标用户权限、正式物流开关、重启、rollout/cutover 和最终 merge 仍由 Owner 决定 |

`Container` 现已注入生产 `CurrentScheduledReportAuthorization`、`SalesLfDataReadinessPort`、持久收件人授权、共享五层 runtime 和站内 Delivery。模块级应用 lifespan 会启动 `ReportScheduleWorker`，关闭时停止并取消 worker；定义管理负责 idempotent 销售定义 bootstrap 和 draft→published→retired 不可变生命周期。开关值仍只表示本地配置意图，不等于目标用户或 broad rollout 已获批准。

2026-09-08 的只读 Oracle 对账使用同一受治理闭包。以 `2025-12-01` 为锚点的 completed
day/week/month 全部与源查询匹配，其中日报三个核心 KPI 均为零；以 `2025-11-25` 为锚点的
非零日报也全部匹配，按“销售订单数 / 销售金额 / 实际应付”顺序为
`76 / 45508950 / 45508950`。两次记录 hash 分别为
`862323c1c37c47bf5ce835844ff2cbeb838fb5808be3cca725b32841f83f1799` 和
`2dbe9be15dc7d84561fe0d41e8aa8c51c634ec76e2f070ef801c1b34528dee9d`。闭包为：

- profile `profile:sales-lf-2024-2025`，`single-source-data-profile.v1` rev 1，hash `7c3bc6436f39abed25d7c6d8d7b2dc20d545885585006a8de8e8f4b93ca5ea40`，profile version `sales-lf-2024-2025.2026-08-24.v1`；
- binding `sales-lf-2024-2025-sales-order`，`sales-logistics-source-binding.v2` rev 1，hash `b92710d7fdd9b81833d5099bec0fe2829ea3c69ed59de564e17c83dd166358c4`，binding version `sales-lf-2024-2025-sales-order.v1`；
- DQ gate `data-quality-gate:sales-lf-2024-2025` rev 1，hash `d0dbfcbaeda05424f0662985757d49db2979b7b5a36a59b2ebd95dfcf53c6f69`；
- release `rel-20260721-073257`，manifest `sha256:8cca8bfcb59904727ad713ef606b5db7c4e53faf0073fec7ce1809052ea15e0a`。

Owner 决策 `DA-LF-2024-2025-2026-08-24` 已固定物流验收源 `logistics_lf_2024_2025` / `EXPUSER.LF_CESHI`、shipment grain、状态 6/7/8、有效且非 `1900-01-01` 的 `LEAVE_OUT_DATE`、tonne，以及 revision-1 Profile/Binding/DQ。`lf_runtime_closure.py` 使用同一组 exact refs 并禁止 discovery/fallback；正式 `EP_EXPRESSORDER` 扩展仍在旧 DA-7B 提案范围内待审，不能与 LF 混用。该 LF 闭包的只读核对以 `2025-12-01T08:00:00+08:00` 为锚点，completed 日/周/月以及各自上期的运单数、配送吨数均与独立核对 SQL 一致。当前期依次为日报 `135 / 3901.5`、周报 `1104 / 32346.9`、月报 `5437 / 157191.4`，记录 hash 为 `8112f6afd4cf2635647fe11c190bba9710ba08531214c28cd4a30c059cb564ea`。`FF_V2_GOVERNED_LOGISTICS_REPORTS_V1=false` 表示物流报表 rollout/cutover 尚未批准，不表示 LF 业务语义仍待批准。

同日的真实 LF 物流月报生成连续两次在 Evidence 前返回 `TOOL_TIMEOUT`。诊断将问题定位为复合计划把单查询的 15,000ms 误作整张 30 节点 DAG 的总预算；生产编译器代码现已修正。每条 Query Catalog 查询的 15,000ms 限制保持不变，复合报表总预算按 `min(sum(source_plan.max_elapsed_ms), 120_000)` 合成，120,000ms 与 `AgentExecutionBudget` 共用 `MAX_EXECUTION_ELAPSED_MS` 上限；计划身份同时记录 `bounded-sum-cap-v1` 策略和实际总预算。该修正不放宽单查询、只读、行数、字节或授权控制。

最终物流月报在 renderer 2.4.1 上重新执行 30 个只读 Oracle 节点，执行用时 18,403.383ms。四格式共享 V4 content hash `47b8dc4d6577eb011b6f639680d429fb912b4d0870eb80d352560bf0de933c6a`、render input hash `ec4e8acc03de4a4adc2c9e559956fd5f4627fc291e9d8fa38cbf0c9cd9fd2a06` 和 manifest hash `3a0cbb522352adfeb9dfdd29e44b133cad10bb0c627aeb1c1de6a6ab3a8f5da5`。8 张冻结表、30 行、60 单元格的 HTML/CSV/XLSX 精确闭包通过，HTML 8 个逻辑页与 PDF 8 个物理页一致，逐页视觉复核无溢页、截断、空白或乱码。完整证据见[物流真实四格式记录](../reports/governed-standard-logistics-real-2025-12-01/README.md)。

最终销售月报在 renderer 2.4.1 上重新执行 45 个只读 Oracle 节点，执行用时 15,073.813ms。四格式共享 V4 content hash `16342837fc551f95a037e143fc15f7b93df714888b8fe458a814afa937056735`、render input hash `e7cdaa5b1d1b7da890180b98ebef63a6d419a613f1be38bacbe65f16dffd7f8f` 和 manifest hash `2b85adaea21276df8b31b6115a305c89ae1b9d9997c1e09f6a541c3b3b030ee4`。12 张冻结表、45 行、90 单元格的 HTML/CSV/XLSX 精确闭包通过，HTML 10 个逻辑页与 PDF 10 个物理页一致，逐页视觉复核无溢页、截断、空白或乱码。完整证据见[销售真实四格式记录](../reports/governed-standard-sales-real-2025-12-01/README.md)。

统一报表控制审计从 `20260908_0040` 起保存可空的 `request_id`、`trace_id` 和非空 `outcome`，兼容旧行。`20260909_0041` 持久化 exact historical Analysis 闭包，`20260909_0042` 增加 actor/request→V4 snapshot 的原子精确关联；当前唯一 Alembic head 为 `20260909_0042`。请求解析/拒绝、执行提交/完成/失败、快照创建/复用/替代，以及计划、投递、打开和清理动作都写入同一控制面；计划版本、投递状态和 purge 与对应审计在同一事务提交。

预算与 Delivery 修正前的后端全量基线共 4350 项，结果为 `4342 passed, 8 skipped, 0 failed/errors, 139 warnings`，用时 `3155.58s`（`52:35`），JUnit 位于 `apps/api/.pt-f2-0909.xml`，运行时唯一 Alembic head 为 `20260909_0042`。该基线不覆盖 `bounded-sum-cap-v1`、renderer 2.4.1、新模板版本或逐表分页，不能作为当前代码的最终门禁；最后冻结代码已通过后端全量：`4361 passed / 8 skipped / 0 failed/errors / 139 warnings in 1917.89s`，JUnit `apps/api/.pt-f4-0909.xml`，共 4369 项。当前为 `TECHNICAL_GATE_GREEN / PENDING_OWNER_ROLLOUT`。跳过分类和完整记录见 [`2026-09-09 统一受治理报表最终测试记录`](../reports/2026-09-09-governed-reporting-test-run.md)。

最终冻结代码上的完整 evaluation 为 `145 passed, 31 skipped, 0 failed/errors`，用时 `89.70s`，JUnit 为根目录 `.pt-evaluation-final2fix-0909.xml`（176 tests）。前端最终全量为 `108 files / 551 tests passed`；生产 build 通过，lint 为 `0 errors, 9 warnings`；Ruff check 和 format check 通过。renderer 2.4.1 的两族真实四格式已通过，最终后端全量仍在运行。目标用户权限、正式物流开关、重启、rollout/cutover 和最终 merge 仍由 Owner 决定。

Task 19 的本地长时间证据使用真实 `ReportScheduleWorker.run()`、真实 Coordinator 和迁移到 0042 的隔离 SQLite，两个 worker 在 stop/restart 边界累计运行 `300.016s`，只保留一个生成 run；取消和核心失败均未调用 fixture delivery。授权、readiness、report runtime 与 delivery 为测试 fixture，因此该证据不是生产端到端或用户放量证明。详见[调度 worker 长时间 smoke](../reports/2026-09-09-report-schedule-worker-smoke.md)。

| 能力 | 状态 | 当前行为 |
|---|---|---|
| 文档 RAG 内部 `AnswerViewModel` | `CURRENT_PRIMARY` | 生成唯一视图，再投影兼容文本和 Citation |
| `answer_view` SSE | `CURRENT_PRIMARY`（本地验收） | 根 `.env` 为 `true`；示例配置为 `false` |
| 固定销售月报 Artifact 自动落库 | `CURRENT_PRIMARY` | 复用已开启的受治理叙事投影，不重新查询或计算 |
| Governed Report Narratives | `CURRENT_PRIMARY` | `FF_V2_GOVERNED_REPORT_NARRATIVES_V1=true`；只投影已核验内容 |
| 统一销售日/周/月 | `IMPLEMENTED / FOCUSED_GREEN / PENDING_OWNER_GATE` | 标准报表 V4 写入、三个 KPI inline、断线恢复与 renderer 2.4.1 真实四格式已闭合；未 broad rollout |
| 临时 Analysis 转报 | `IMPLEMENTED / FOCUSED_GREEN / PENDING_OWNER_GATE` | exact historical Analysis 闭包以 typed `no_execution` 进入 Delivery/V4，不重新查询；当前 scope 重验覆盖读、预览、导出和打开 |
| 周期计划与站内投递 | `IMPLEMENTED / FOCUSED_GREEN / PENDING_OWNER_GATE` | 0039/0040、definition/schedule lifecycle、生产 current-auth/readiness、worker、真实站内投递、管理 UI 和 recurring gate 已闭合 |
| 独立物流日/周/月 | `IMPLEMENTED / FOCUSED_GREEN / PENDING_OWNER_GATE` | 与销售共享同一五层链和 Delivery；LF exact mapping/Profile/Binding/DQ、真实三周期对账与 renderer 2.4.1 真实四格式已绿；开关保持 false，正式权限、重启、rollout/cutover 和 EP 扩展仍由 Owner 决定 |
| BusinessService 的 `report_generation` | `NOT_IMPLEMENTED` | 明确返回 capability not ready |
| 通用 AgentRun Delivery planner | `CONTROL_PLANE_ONLY` | 已装配，未成为普通 business/db/hybrid 主链 |

### 1.7 人员账号生命周期

状态：`CURRENT_PRIMARY`，属于不可绕过的身份控制面，不使用 Feature Flag。

`users.status` 是唯一生命周期真值：`ACTIVE / DISABLED / ARCHIVED`。`is_active` 暂时保留为受数据库约束的兼容投影，只能等于 `status == ACTIVE`。普通用户编辑接口不再接受这两个字段；全部转换进入 `IdentityService`：

```text
ACTIVE -> DISABLED -> ACTIVE
ACTIVE|DISABLED -> ARCHIVED -> DISABLED
```

恢复归档账号只回到 `DISABLED`，必须再次显式 reactivate 才能登录。停用或归档与 session 撤销在同一事务完成；鉴权每次联查 `users.status=ACTIVE`，所以旧 cookie 不能继续访问。当前没有 JWT、Refresh Token 或用户绑定 API Key。无持久用户身份的 legacy deployment API Key 不能执行危险生命周期和 purge。

人员目录由服务端执行搜索、状态筛选、统计和分页。`status=ALL` 默认只返回 ACTIVE+DISABLED；ARCHIVED 必须显式查询。前端操作列使用“编辑 / 重置密码 / 更多”文字动作，危险操作需要原因；永久清除先展示结构化 blockers，再要求输入账号名确认。

`DELETE /api/admin/users/{id}` 已从旧“软停用”语义改为真实、受控 purge；停用使用 `POST /{id}/deactivate`。仓库内未发现外部兼容承诺，所有内部调用均迁移。purge 只允许已归档且从未登录、无 session/偏好/部门历史、无正式 RoleAssignment、无非生命周期审计、无当前所有权、无历史引用、未创建其他用户的账号；检查和删除在串行化事务内重新执行。直接 FK 行必须为零，不依赖 `ON DELETE CASCADE` 清历史。成功后保留 SHA-256 账号摘要墓碑并匿名化该账号的生命周期审计标识。

当前账号与最后一个 ACTIVE 平台管理员在后端受保护。判定依据是正式角色聚合后的最终 `system.platform.manage`，不是角色名；任意授权变更完成后还必须保留至少一个 ACTIVE、且有非过期管理角色锚点的用户。SQLite 使用 `BEGIN IMMEDIATE` 串行化 RBAC/管理员状态变更；其他方言使用行锁或 SERIALIZABLE 防止并发消除最后管理能力与 purge 幻读。

Batch 2 已落地正式 RBAC：`roles`、`role_capabilities`、`user_role_assignments` 与 `authorization_state` 是持久化真值。`admin / analyst / viewer` 是只读 BUILTIN 角色；CUSTOM 角色可以更新元数据、状态和 Capability 集合。2026-10-19 增加已停用 CUSTOM 的归档／恢复／归档内删除：依赖 `FF_V2_ROLE_ARCHIVE_V1` 和迁移 `20261019_0056`，在角色页通过“归档角色”切换列表。删除前必须显式撤销所有成员分配，提交原因及完整 key；以墓碑保留 key 和审计，退出管理读取，不连带修改成员。恢复保持停用，归档期间不能启用、编辑或新增分配；内置及受保护角色不可归档删除。关闭开关不恢复已有权限，含生命周期状态的库不得强制降级。人员读取、角色管理、角色分配和全部生命周期入口继续使用既有细粒度 Capability Guard；赋权变更、版本检查、审计与 revision 递增在同一串行化事务完成。合同与回退见[角色归档决策](../decisions/2026-10-19-role-archive-v1.md)。

2026-10-22 负责人确认只读用户可使用现有云端模型进行知识问答。`viewer` 及继承只读基础能力的 `analyst` 默认包含 `network.external_model.use`；现有库需迁移 `20261022_0057` 并重启。该能力不改变知识库访问范围或文档外发许可，未获许可的资料仍拒绝外发。新账号继承相同默认值，冻结管理员能力不变；依据与回退见[只读知识问答决策](../decisions/2026-10-22-knowledge-reader-cloud-dialogue.md)。

人员管理 `/admin/users` 的角色栏提供“管理角色”（“更多 → 角色管理”同入口），要求现有
`system.platform.manage` 与 `identity.role.assign`。弹窗列出这个人的全部分配，包括停用、未生效或已归档角色；
用稳定 key 辅助识别名称异常的角色。添加只允许未分配且启用的普通目录角色，支持可选有效期；移除须先查看
服务器影响预览、填写原因并按当前版本确认，必要基础角色和最后管理员仍受服务器保护。
移除人员分配不删除角色定义，归档角色可清理分配但不可新分配。成功后刷新人员目录与当前操作者权限，权限
丢失关闭管理，版本冲突取消旧确认并重读。此 UI 复用原分配 API，无新增后端开关或权限绕过；完整技术验证及
未覆盖的真实账号操作见[角色归档实施记录](../plans/2026-10-19-role-archive.md)。

Capability Catalog 仍由代码权威定义，数据库只保存角色到已注册 Capability key 的绑定；admin 的 V1 快照显式固定为当前 35 个 key，不会自动继承未来新增 key。请求从服务端身份批量加载全部 ACTIVE 且有效的正式角色并聚合一次 `AuthorizationContext`；非 ACTIVE、未知角色、未注册 key、过期 assignment 均 fail closed。`GET /api/auth/me/access-context` 投影角色对象、Capability 和独立 `authorization_revision`，不返回 Resource Grant。`require_admin` 保留为兼容 seam，但内部统一检查 `system.platform.manage`；该能力不授予任何业务 KB 或数据源。

这套控制属于不可绕过的身份/授权控制面，因此和账号生命周期一样不设可关闭的 Feature Flag。`authorization_state` 独立维护 effective-access revision；只有角色 Capability、角色启停、assignment 新增/撤销/有效期变化，以及会改变访问结果的账号生命周期变化才递增。`users.role` 仅保留为旧客户端的确定性兼容投影，多角色真值不得从该字段反推。成员关系/Resource Grant/ScopeGrant revision 仍属于后续批次，详见 [`RBAC Role Model v1`](rbac_role_model_v1.md)、[`Authorization Model v1`](authorization_model_v1.md) 与 [`Authorization API v1`](../api/authorization_api_v1.md)。

测试隔离沿用仓库 autouse fixture：`APP_ENV=test`、`PERSISTENCE_BACKEND=memory`、`DATABASE_URL=sqlite:///:memory:`。浏览器演示污染来源已改为每阶段稳定账号 `showcase_<target>`；准备和收尾必须提供独立 operator，全部调用正式身份服务。历史账号不会自动归档或删除；受控工具 `scripts/maintenance/archive_accounts.py` 默认 dry-run，只支持显式筛选后的归档，不提供批量 purge。完整接口与 blocker 见 [`User Account Lifecycle v1`](../api/user_account_lifecycle_v1.md)。

### 1.8 知识库运行健康控制台

状态：`CURRENT_PRIMARY`，由 `FF_V2_UI` 与 `FF_V2_KB_RUNTIME_CONSOLE` 共同控制。

`GET /api/admin/knowledge-bases/runtime` 从注册表、摄取任务、受管向量集合和索引版本生成
一个后端权威只读快照。交互式页面必须通过 Session 持有 `system.runtime.read`；
`knowledge.kb.read` 只负责当前账号获授权知识库的工作区视图，不能进入系统运行控制台。
部署 API key 仍保留兼容入口，但进入与 Session 相同的 Capability 校验，不能形成第二套授权语义。

前端只把后端原始 health 收敛为“可检索、处理中、部分可检索、待处理”四个显示组，
不重算 `retrievable` 或健康真值。Chunk、集合、模型和存储字段默认放在“技术详情”；
权限不足、服务错误和空数据分别展示。`knowledge.kb.manage` 只控制新建和导入按钮。
详细契约见 [`KnowledgeBaseRuntimeSnapshot v1`](../api/knowledge_base_runtime_snapshot_v1.md)。

知识库详情的「试检索」由 `FF_V2_KB_RETRIEVAL_PREVIEW_V1` 控制，默认关闭。仅当前有管理和查询权限的库可用。抽屉读取当前发布索引及其绑定的向量模型，执行一次本地词法检索，显示已核验来源的原文片段。上传沿用当前发布流程。开启和回退均需重新加载 API。见[试检索接口](../api/knowledge_retrieval_preview_v1.md)及[运行边界](../decisions/2026-11-10-knowledge-retrieval-preview.md)。

---

## 2. 当前核心 DTO 和层间边界

| DTO / 边界 | 产生方 -> 消费方 | 当前约束 | 状态 |
|---|---|---|---|
| `ChatIngressRequest` | `/api/chat` adapter -> builder | 客户端资源输入不是授权 | `CURRENT_PRIMARY` |
| `RuntimeSnapshot` / `QueryEnvelope` | 服务端身份/session/release -> Query Routing | 固定 actor、session revision、release、registry/data profile/source binding | `CURRENT_PRIMARY` |
| `ContextPacket` | 单次 context assembly -> GoalRouting | `context-packet.v1`；保留 selection mode/reason；下游不得读取会话存储或建立第二套对话记忆 | `CURRENT_PRIMARY` |
| `UnderstandingCandidate` | GLM brain -> deterministic resolver | 不可执行，不能含 SQL、工具或授权结论 | `CURRENT_PRIMARY` |
| Goal / `AuthorizedScopeGrant` / `RoutePlan` | Query Routing -> Execution adapter | 计划校验后才可执行，旧 router 不能覆盖 | `CURRENT_PRIMARY` |
| `EligibleKnowledgeBaseSet` | resolver -> target builder | 只含当前可运行的授权 KB | `CURRENT_PRIMARY` |
| `RetrievalTargets` | builder -> snapshot/AnswerService | 精确、稳定、去重，最多 10 个 | `CURRENT_PRIMARY` |
| `AuthorizedKnowledgeBaseSnapshot` | snapshot service -> retrieval/guards | 只固定 targets；每 KB 保留自己的 lineage | `CURRENT_PRIMARY` |
| `ResourceSelectionPlan` | resource router -> AnswerService | 语义开启时 selected 是候选快照的授权子集，最多 3 个 | `CURRENT_PRIMARY` |
| `EvidencePack` | Retrieval/RRF -> Document Primary/Citation | 保留 KB、Release、index、Document/Revision provenance | `CURRENT_PRIMARY` |
| `ExecutionResultBatch` | document adapter -> Evidence | payload 与 provenance/policy proof 一起封口 | `CURRENT_PRIMARY`（文档） |
| Governed Evidence / Sufficiency | Evidence -> Analysis | Evidence 不调用工具 | `CURRENT_PRIMARY`（文档） |
| Verified Analysis | Analysis -> Delivery | Claim/Calculation/Limitation 必须绑定 Evidence | `CURRENT_PRIMARY`（文档） |
| Delivery Plan / `AnswerViewModel` | Delivery -> SSE/frontend | 只组织已验证内容和既有 Citation，不新增事实 | `CURRENT_PRIMARY`（文档） |
| `CitationItem[]` | canonical mapper -> SSE/frontend | 端到端唯一映射，前端不二次组装 | `CURRENT_PRIMARY` |

---

## 3. 当前能力状态矩阵

| 能力 | 状态 | 当前权威说明 |
|---|---|---|
| Vue 普通聊天唯一提交入口 | `CURRENT_PRIMARY` | 只提交 `/api/chat`，没有浏览器侧 workspace 预检拦截 |
| QueryEnvelope / GoalRouting / RoutePlan | `CURRENT_PRIMARY` | 当前顶层理解与总路由 |
| `decide_route` 作为总入口 | `SUPERSEDED` | 只保留比较、观测和 flag-off 兼容 |
| 旧客户端 KB 参数决定检索范围 | `SUPERSEDED` | 普通前端不发送，后端也不当授权 |
| Department / Organization QUERY Grant | `CURRENT_PRIMARY` | 普通用户与 admin 统一授权来源 |
| `owner_actor_id=NULL` 公共库语义 | `SUPERSEDED` | 不产生授权 |
| Eligible / targets / exact snapshot | `CURRENT_PRIMARY` | 授权、可运行集合、执行集合和固定版本分层 |
| 1–10 候选 targets、最多选择/并发 3 | `CURRENT_PRIMARY` | 10 是候选上限，3 是语义选择和并发上限 |
| Profile 语义选库 | `CURRENT_PRIMARY` | `.env=true`，按请求快照精确绑定联合排序 |
| 文档 RAG + RRF + Evidence + Analysis + Delivery + Citation | `CURRENT_PRIMARY` | 当前唯一完整五层数据闭环 |
| 精确 DB lookup | `CURRENT_PRIMARY` | 当前配置选用只读 Oracle slots |
| 五项 LF 销售物流指标、月度趋势 | `CURRENT_PRIMARY` | 普通 `/api/chat` 运行精确 LF Profile/Binding/Gate 与只读 Oracle 五层链 |
| 两个完整自然月同口径比较 | `CURRENT_PRIMARY` | 同来源、同指标、同状态桶；内部变化率 4 位，普通展示 2 位 |
| hybrid | `LEGACY_COMPATIBILITY` | RoutePlan 后的现有组合执行 |
| 既有 Report REST API / PDF flag | `CURRENT_PRIMARY` | 既有 snapshot 下载仍可用；真实 Chromium PDF renderer 已实测可用 |
| 聊天自动报告叙事 | `CURRENT_PRIMARY` | 只投影已核验 AnswerView/ReportSnapshot |
| LF 固定销售月报 | `CURRENT_PRIMARY` | 同一 request 的三个既有单指标 Execution 节点收口为 V3，并复用四格式下载 |
| 销售物流双源并列报告 | `DEFERRED_MULTI_SOURCE_CONTRACT` | V1 不修改单 Profile/Binding/RuntimeLineage 授权闭包 |
| Entity Registry API/UI/版本存储 | `CONTROL_PLANE_ONLY` | 无活动发布、批准字段或 connector binding |
| LF 销售/物流精确 SourceBinding | `CURRENT_PRIMARY` | 只绑定两个 LF 正式源；不依赖文本模糊映射 |
| 通用 business/db/hybrid 五层 runtime | `CONTROL_PLANE_ONLY` | 五层服务基础已构造，未成为这些分支主链 |
| Release 候选写入与 activate | `CURRENT_PRIMARY` | 当前管理写路径 |
| legacy 即时摄入 | `LEGACY_COMPATIBILITY` | release pipeline flag-off 回滚路径 |
| Answer View SSE | `CURRENT_PRIMARY`（本地验收） | 当前发布安全的业务视图；管理员 Trace 保留技术 lineage |
| 管理端请求诊断 / 五层链路对比 / 答案质量复核 | `CURRENT_PRIMARY` | `OperationSnapshotV1` 保持 payload-free；`OperationReviewV1` 只读聚合 QueryLog、五层记录、Evidence/Citation、Audit 与 Bad Case，不重新执行请求 |
| Shadow / Canary / 双链模型与检索评测 | `SUPERSEDED` | 旧 sidecar 已退役；当前“对比”只比较权威五层期望与已记录事实 |

---

## 4. 当前 Feature Flag 真值表

根 `.env` 是运行源。`.env.example` 与 `application.example.yaml` 的全部 V2 开关均为安全默认 `false`。除明确差异外，`application.local.yaml` 与根 `.env` 同为 `true`；YAML 只是镜像。

| 能力组 | `.env` | local YAML | example | 当前解释 |
|---|---:|---:|---:|---|
| `CHAT_API`, `CHAT_ATTACHMENTS_V1`, `UI` | true | true | false | `CURRENT_PRIMARY` |
| `QUERY_ENVELOPE_V1`, `QUERY_UNDERSTANDING_BRAIN_V1`, `GOAL_ROUTING_V1`, `AUTHORIZED_SCOPE_GRANT`, `PENDING_ROUTE_STATE`, `ROUTE_PLAN_V1`, `UNIFIED_CHAT_INGRESS_V1` | true | true | false | 顶层路由 `CURRENT_PRIMARY` |
| `CONTEXT`, `SHARED_CONTEXT_TOOL`, `CONVERSATION_MEMORY_ACTIONS`, `SERVER_SESSION_MEMORY`, `CONTEXT_BUDGET_ASSEMBLY` | true | true | false | 当前开启；server memory mode=`primary`，服务端是会话单写与历史唯一真值；回滚为 `shadow` |
| `DYNAMIC_KB_SCOPE_CATALOG`, `AUTHORIZED_RESOURCE_ROUTING`, `KNOWLEDGE_BASE_RELEASE_PIPELINE`, `KNOWLEDGE_BASE_SNAPSHOT_PINNING`, `DOCUMENT_RAG_PRIMARY_V1` | true | true | false | 知识主链 `CURRENT_PRIMARY` |
| `KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1` | **true** | **true** | false | `CURRENT_PRIMARY`；关闭并重启恢复全部 Eligible targets |
| `TABLE_FACTS`, `IDENTIFIER_HYBRID_RETRIEVAL`, `MARKDOWN_STRUCTURAL_INGESTION`, `ENHANCED_XLSX_NORMALIZATION`, `PDF_LAYOUT_NOISE_FILTER`, `GLM_OCR_INGESTION` | true | true | false | 当前摄入/检索开启 |
| `DB`, `TABLE_PRESENTATION_V1`, `DRIVER_WAYBILL_LOOKUP_V1`, `COMPACT_DATE_RANGE_V1`, `RELATIVE_TIME_V1` | true | true | false | 当前 DB/业务开关开启 |
| `OBSERVABILITY`, `TRACE_LINEAGE`, `RESTRICTED_REPLAY` | true | true | false | 当前观测/回放开启；管理员 Operation Snapshot/Review 复用 UI + Observability 边界 |
| `ANALYSIS_DIRECTIVE_V1`, `DELIVERY_VIEW_MODEL_V1` | true | true | false | 文档 Primary 在用 |
| `DELIVERY_VIEW_SSE_V1` | true | false | false | 本地正式验收启用；示例安全默认关闭 |
| `GOVERNED_REPORT_NARRATIVES_V1` | **true** | **true** | false | `CURRENT_PRIMARY`；只投影已核验内容 |
| `SALES_LOGISTICS_ANALYTICS_V1`, `GOVERNED_STANDARD_REPORTS_V1` | **true** | **true** | false | 销售标准报表本地定向验收；仍为 `PENDING_OWNER_GATE`，不表示 broad rollout |
| `GOVERNED_REPORT_SCHEDULES_V1` | **true** | **true** | false | 生产 current-auth/readiness 与 worker 已接线；当前值仅为本地验证意图，目标用户运行仍需 rollout 门禁 |
| `GOVERNED_LOGISTICS_REPORTS_V1` | false | false | false | LF 业务语义已批准；物流报表 rollout/cutover 尚未批准，正式 EP 扩展不在当前 LF 范围，保持关闭 |
| `REPORT_PDF` | true | true | false | API 已启用，健康依赖 renderer |
| `ENTITY_REGISTRY_V1` | true | true | false | `CONTROL_PLANE_ONLY` |
| `AGENT_RUN_PLANNER`, `EXECUTOR`, `EVIDENCE_BUNDLE`, `EVIDENCE_JUDGE`, `VERIFIED_SNAPSHOT`, `AGENT_RUN_DELIVERY` | true | true | false | 文档 Primary 使用专用闭环；通用链为 `CONTROL_PLANE_ONLY` |
| `KB_RUNTIME_CONSOLE` | true | true | false | 管理运行态读模型开启 |

修改根 `.env` 后必须重启 API；只改 YAML 不改变运行行为。
本轮只完成定向测试和只读 Oracle 对账，未以服务重启或目标用户流量验证这两个新报表开关。

---

## 5. 当前真实数据与资源状态

### 5.1 Knowledge Base、Grant 与 Active Release

只读审计对象：`data/app.db`。

| KB ID | 名称 | 状态 | 分类 | 迁移状态 | Active Release | Eligible |
|---|---|---|---|---|---|---|
| `PP` | 数据相关 | active | CONFIRMED | release_v1 | `release-c92fa2d5ba5f48f8aa601d2a25ce559c` ready | 销售部门 active 用户 |
| `kb1` | Gate KB | deleted | PENDING | legacy | 无 | 否 |
| `pdf` | 测试 | active | CONFIRMED | release_v1 | `release-a511091c0c2e4e9c9b06e5df8523a1cf` ready | 销售部门 active 用户 |
| `policy-v2` | 企业制度知识库 V2 | active | CONFIRMED | release_v1 | `release-2c88d55c170149d4b287b5b4bcaf27b6` ready | 组织内 active 用户 |
| `procurement-v2` | 采购款知识库 V2 | active | PENDING | legacy | 无 | 否 |
| `xlsx` | 采购款 | active | CONFIRMED | release_v1 | `release-5682f7ba9aba476d820b3c95d2c42843` ready | 销售部门 active 用户 |
| `xls和xlsx` | PP发货 | active | PENDING | legacy | 无 | 否 |
| `知识库` | 知识库 | active | PENDING | release_v1 | ready | 无有效 Grant 且分类未确认，否 |
| `smoke` | — | deleted | EXCLUDED | legacy | 无 | 否 |
| `word` | — | deleted | EXCLUDED | legacy | 无 | 否 |

当前共有 10 个 KB（7 active、3 deleted）、4 条 ACTIVE QUERY Grant 和 5 个 Active Release 指针。销售部门 Grant 覆盖 `PP`、`pdf`、`xlsx`；Organization Grant 覆盖 `policy-v2`。因此 Eligible 集合按 actor 不同：组织内 active 用户至少可查询 `policy-v2`，具备 active 销售主成员关系的用户还可查询前述 3 个销售部门 KB。旧的 `Organization -> pdf` Grant 已是 INACTIVE，不能作为授权来源。名称、表名和文件名只作记录标识，本文不据此推断业务语义。

### 5.2 部门与成员

- active departments：`administration`（行政部）、`finance`（财务部）、`hr`（人事部）、`logistics`（物流部）、`sales`（销售部）。
- 当前成员记录包括 1 个 primary `sales` membership 和 1 个非 primary `logistics` membership。
- 普通聊天只使用当前 actor 的 active primary Department 与 canonical Organization Grants；没有 role/admin 绕过。

### 5.3 Entity Registry

| 项目 | 当前值 |
|---|---:|
| Draft / Release / Active entity | 0 / 0 / 0 |
| Runtime pointer | 无 |
| 已批准逻辑字段目录 | deny-all |
| 销售/物流 connector 字段绑定 | 0 |

“Entity Registry 开关已开”只说明控制面已装配，不表示系统已知道 PP、产品、订单或物流字段如何映射到数据库。

### 5.4 业务数据源与报表

| 数据源 | 当前状态 | 真实边界 |
|---|---|---|
| `data/app.db` | 当前主状态库，已迁移到代码 head | SQLite 文件已通过先备份、后演练、再执行的流程从 `20260908_0037` 升级到唯一 head `20260909_0042`。58 个原有表的内容 hash 与行数前后一致，`PRAGMA quick_check=ok`，当前 `init_db` schema guard 通过；证据见[本地迁移记录](../reports/2026-09-09-governed-reporting-local-migration.md)。迁移新增 0038 V4、0039 调度、0040 审计、0041 历史 Analysis、0042 request→snapshot 关联；V3/legacy 行继续只读兼容 |
| `apps/api/data/lf_ceshi_analytics.db` | validation-only | 不得进入 LF 正式 runtime selection |
| `sales_db` Oracle slot | `CURRENT_PRIMARY` | 精确绑定 `sales_lf_2024_2025`；只读可达并完成 2024、2025、2025-06 对账 |
| `express_db` Oracle slot | `CURRENT_PRIMARY` | 精确绑定 `logistics_lf_2024_2025`；只读可达并完成 2024、2025、2025-06 对账 |
| MySQL | 无 enabled slot | executor 已实现但未被本地选择 |
| InMemory | test-only | 不代表本地或生产数据 |

ReportSnapshot 为 26 个，其中 2 个是 `report-snapshot.v3`；ReportJob 为 0。应用 Release
`rel-20260721-073257` 的 Git commit 早于当前 HEAD；Container 只在进程启动时读取一次。

---

## 6. 当前未闭合项和下一阶段入口

以下是缺口，不是本轮新增实施计划：

1. 知识主链已有按 actor 计算的 Eligible targets；`procurement-v2`、`xls和xlsx` 与 `知识库` 仍因分类、发布或 Grant 闭包不完整而不进入运行检索，不能恢复前端选库绕过。
2. 通用 Entity Registry 没有活动发布；LF 销售物流分析已单独使用 Owner 批准的精确 Profile/Binding/Gate，不得据此扩展其他业务字段。
3. 销售物流双源并列报告为 `DEFERRED_MULTI_SOURCE_CONTRACT`；不得在 V1 中扩展多 SourceBinding、ScopeGrant、RuntimeLineage 或运行时合同。
4. 销量、履约率、物流成本保持 `DISABLED_PENDING_SEMANTICS`；客户/产品分析为 `V2_BACKLOG`。
5. Profile 语义选库与 Governed Report Narratives 已在本地完整验证环境切为 Primary；安全示例仍默认关闭。
6. PDF renderer、普通 Chat V3 快照生成、HTML 预览及 PDF/XLSX/CSV 下载均已完成真实用户验收。
7. active 应用 Release manifest 的 Git commit 与当前 HEAD 不一致；是否生成新 manifest需发布责任人确认，本轮不发布。
8. local YAML 与 `.env` 在 semantic routing、governed narratives 上均为 `true`；example 配置保持 `false`。
9. 人员账号仍保留 `is_active` 和单角色 `users.role` 兼容投影；正式多角色已落地，但可靠 account type/provisioning source、SSO/service-account 分类尚未实现。
10. RBAC 已使用独立 `authorization_state` revision；成员关系、Resource Grant 与 ScopeGrant revision 接入必须等待后续 Batch 单独验收。

---

## 7. 快速导航

- macOS 本地开发启动：双击 `scripts/启动本地项目.command`；首次准备依赖、保留安全模板开关、复用数据库备份与迁移，空账号库调用既有管理员交互初始化，等待 API/Web 就绪，退出时清理本次进程。配置、日志和回退见[本地启动说明](../local-startup.md)。2026-10-15 负责人授权后，本机 `.env` 及 local YAML 已启用 72 个具备本地依赖的既有开关，SQLite 持久化与 enforce 授权、管理和附件目录已重启验证；普通聊天统一入口仍缺模型依赖，业务数据和 PDF 导出也未就绪，不能由服务健康推断可用。详见[本机启用记录](../reports/2026-10-15-macos-local-activation.md)。

| 想确认什么 | 当前权威位置 |
|---|---|
| 普通聊天 API / 编排 | `apps/api/app/api/chat.py` / `application/conversation/chat_service.py` |
| 总装配与数据源 | `apps/api/app/application/bootstrap/container.py` |
| QueryEnvelope / RuntimeSnapshot | `query_envelope_service.py` / `runtime_snapshot_provider.py` |
| GoalRouting / ScopeGrant / RoutePlan | `goal_routing_service.py` / `authorized_scope_service.py` / `route_plan_service.py` |
| Grant 读取 | `infrastructure/persistence/sqlite_knowledge_scope_authorization_reader.py` |
| Eligible / targets / snapshot | `eligible_knowledge_base_resolver.py` / `authorized_knowledge_base_snapshot_service.py` |
| 授权资源路由 / 并行检索 | `authorized_resource_routing_service.py` / `answer_service.py` |
| Document RAG Primary | `document_rag_primary_runtime.py` |
| DB / Business / Report | `db_service.py` / `business_service.py` / `api/reports.py` |
| Release 管理 | `api/knowledge_base_releases.py` / `knowledge_base_operations_service.py` |
| 普通聊天前端 | `apps/web/src/api/business.ts`、`api/chat.ts`、`components/dialogue/DialogueWorkspaceSettings.vue` |
| 运行与质量诊断 | `api/operations.py` / `operation_snapshot_service.py` / `operation_review_service.py` / `apps/web/src/modules/console/pages/TracesPage.vue` |
| 人员生命周期 / 受控清理 | `api/identity.py` / `application/access/identity_service.py` / `infrastructure/persistence/identity_store.py` / `scripts/maintenance/archive_accounts.py` |
| Capability / Access Context | `domain/authorization/capabilities.py` / `application/access/effective_capability_service.py` / [`Authorization API`](../api/authorization_api_v1.md) |
| 核心合同 | [`QueryEnvelope`](../api/query_envelope_v1.md)、[`RoutePlan`](../api/route_plan_v1.md)、[`KB Snapshot`](../api/knowledge_base_release_snapshot_v1.md)、[`Operation Snapshot`](../api/operation_snapshot_v1.md)、[`Operation Review`](../api/operation_review_v1.md) |

---

## 附录 A：Legacy / Superseded 路径

| 历史路径 | 状态 | 当前保留原因 |
|---|---|---|
| 前端 `/api/workspace/route` 预检 | `SUPERSEDED` | 浏览器不应在后端理解前拦截 |
| 普通用户手工选 KB、scoped/all-authorized | `SUPERSEDED` | 服务端 Grant、Eligible 和 targets 已接管 |
| KB 参数作为授权 | `SUPERSEDED` | 旧字段只可表达 requested scope |
| `decide_route` 作为总路由 | `SUPERSEDED` | RoutePlan 成功后不能覆盖计划 |
| `owner_actor_id=NULL` 作为公共库 | `SUPERSEDED` | 公共/组织范围只来自 Organization QUERY Grant |
| legacy 即时摄入与原地启停 | `LEGACY_COMPATIBILITY` | release pipeline flag-off 回滚 |
| 单 KB legacy retrieval binding | `LEGACY_COMPATIBILITY` | Snapshot/授权资源路由 flag-off 回滚 |
| `_run_hybrid_answer` | `LEGACY_COMPATIBILITY` | 当前 hybrid 执行桥 |
| `BusinessCapabilityRouter` 作为顶层意图路由 | `SUPERSEDED` | 只在 business Goal 内分派 |
| 静态 AgentRun YAML 给普通聊天 KB 范围 | `LEGACY_COMPATIBILITY` | 动态 Grant catalog 关闭时的兼容目录 |

---

## 附录 B：Implemented but Disabled 能力

### B.1 Profile 语义选库

状态：`CURRENT_PRIMARY`。`FF_V2_KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1=true`。当前主线先固定全部 Eligible 候选，再精确重开每个 Snapshot 绑定的 ProfileIndex，校验统一 embedding fingerprint 和 ProfileVersion 后，以冻结 ProfileIndex 的余弦相似度顺序选择最多 3 个 KB。Profile 选择不再调用第二个聊天模型重排：ProfileIndex 本身就是该边界的受治理语义模型，重复重排既没有独立来源谱系合同，也会增加一次外发和等待。文档检索后的 `document_rerank` 不受影响。ProfileIndex 暂时不可用或向量空间不兼容时，主线记录 `RESOURCE_SELECTION_SEMANTIC_DEGRADED`，并按同一执行契约退回最多 3 个已授权 Eligible 候选；授权、快照和数据范围保持不变。关闭并重启后恢复既有兼容路径。

### B.2 Governed Report Narratives

状态：`CURRENT_PRIMARY`。`FF_V2_GOVERNED_REPORT_NARRATIVES_V1=true`。聊天 Report Artifact 自动落库和受治理叙事只消费已核验 AnswerView；独立 Report REST API 保持原路径。

### B.3 Answer View SSE

状态：`LOCAL_VERIFICATION_ENABLED`。本地正式验收环境使用
`FF_V2_DELIVERY_VIEW_SSE_V1=true`，安全示例仍保持 `false`。文档 RAG 继续投影
`AnswerViewModelV1`；批准的 LF 销售物流分析投影 `AnswerViewModelV2`，两者复用同一个
`answer_view` SSE 事件。

### B.4 当前未选择的 DB executor

MySQL 与 InMemory 均为 `IMPLEMENTED_DISABLED`：前者当前无 enabled slot，后者只由测试环境选择。

---

## 附录 C：历史 Batch 与专项文档索引

以下文档解释设计与历史，不自动代表当前开关或接线：

- [`2026-07-26-five-layer-runtime-delivery-boundary-v1.md`](../decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md)（`CURRENT_PRIMARY` 架构权威）
- [`2026-07-20-four-layer-ragflow-capability-alignment.md`](../decisions/2026-07-20-four-layer-ragflow-capability-alignment.md)（运行时层级与 Delivery 归属已 `SUPERSEDED`）
- [`2026-07-20-query-envelope-runtime-v1.md`](../decisions/2026-07-20-query-envelope-runtime-v1.md)
- [`query_envelope_v1.md`](../api/query_envelope_v1.md)
- [`route_plan_v1.md`](../api/route_plan_v1.md)
- [`knowledge_base_release_snapshot_v1.md`](../api/knowledge_base_release_snapshot_v1.md)
- [`knowledge_base_release_snapshot_audit.md`](knowledge_base_release_snapshot_audit.md)
- [`ingestion_textfirst_audit.md`](ingestion_textfirst_audit.md)
- [`2026-08-13-versioned-entity-registry-v1.md`](../decisions/2026-08-13-versioned-entity-registry-v1.md)
- [`2026-08-14-versioned-entity-registry-v1-handoff.md`](../migration/2026-08-14-versioned-entity-registry-v1-handoff.md)
- [`2026-08-18-authorized-semantic-kb-routing-v1.md`](../decisions/2026-08-18-authorized-semantic-kb-routing-v1.md)
- [`2026-08-20-governed-capability-mainline-v1.md`](../decisions/2026-08-20-governed-capability-mainline-v1.md)
- [`2026-08-20-document-primary-only-runtime.md`](../decisions/2026-08-20-document-primary-only-runtime.md)（已被取代，保留为决策历史）
- [`execution_evidence_compatibility_ledger.md`](../migration/execution_evidence_compatibility_ledger.md)
- [`report_delivery_snapshot_v1.md`](../api/report_delivery_snapshot_v1.md)
- [`v1_v2_capability_ledger.md`](../migration/v1_v2_capability_ledger.md)
- [`knowledge_base_backup_recovery_v1.md`](../runbooks/knowledge_base_backup_recovery_v1.md)

维护规则：主文档只更新当前真值；未来变更必须重新核对根 `.env`、Container、调用方、数据库与回归测试，不能只改标签。

---

## 附录 D：LF 销售物流普通聊天 V1

状态：`Sales & Logistics Analytics V1 = COMPLETED`（2026-08-25）。当前主功能包括五项
已批准指标、销售/物流月度趋势、两个完整自然月的同口径比较，以及固定销售月报。销售物流
双源并列报告已由 Owner 决定为 `DEFERRED_MULTI_SOURCE_CONTRACT`，不阻塞 V1 完成。

普通 `/api/chat` 与 `/dialogue` 对批准问题使用唯一主链：

`QueryEnvelope → GoalRouting → RoutePlan → ScopeGrant → PlanExecutor`
`→ OracleReadOnlyExecutor → GovernedEvidenceBundleV2 → VerifiedAnalysisSnapshotV3`
`→ AnswerViewModelV2 / ReportSnapshotV3`

正式运行选择只接受以下精确来源闭包，任一版本、hash、DQ Gate 或 schema fingerprint
不匹配均 fail closed，且不得回退 `OR_ORDER`、`EP_EXPRESSORDER` 或 SQLite validation
snapshot：

- 销售：`sales_lf_2024_2025`，`profile:sales-lf-2024-2025@1`，
  `sales-lf-2024-2025-sales-order@1`，
  `data-quality-gate:sales-lf-2024-2025@1`。
- 物流：`logistics_lf_2024_2025`，`profile:logistics-lf-2024-2025@1`，
  `logistics-lf-2024-2025-logistics-shipment@1`，
  `data-quality-gate:logistics-lf-2024-2025@1`。

固定 Query Catalog 只开放销售订单数、销售总额、实际应付金额、物流运单数和实际出库吨数。
允许年度、单个完整月、按月趋势，以及两个完整自然月的同来源、同指标、同状态桶比较。
变化率内部保留 4 位小数并使用 `ROUND_HALF_UP`，普通展示保留 2 位。

### D.1 固定销售月报

`sales_monthly_v1` 复用既有多节点 Execution：一个 report request 声明三个依赖 Goal，
ExecutionPlan 形成三个节点，每个节点仍严格使用一个现有 `GovernedAnalyticsExecutionInputV2`
和一个单指标 QuerySpec。三个节点必须共享 request、actor、ScopeGrant、RuntimeLineage、销售
source 和 report period；Evidence 只接收计划精确声明的节点，不接受计划外节点或其他来源。

Analysis 不重新查询或重算原始数据，而是把三个已验证单指标结果收口为一个
`VerifiedAnalysisSnapshotV3`。Delivery 冻结为 `ReportSnapshotV3`，内容固定为统计期间、
data_as_of、三项指标、与上月比较、月度趋势及数据限制说明。金额不附加未经批准的币种。

2025-06 真实普通用户验收值：

| 指标 | 冻结值 |
|---|---:|
| 销售订单数 | 2,107 |
| 销售总额 | 1,133,068,677.50 |
| 实际应付金额 | 1,133,068,677.50 |

同一快照同时包含 2025-05 → 2025-06 的同口径比较和销售月度趋势。

### D.2 V3 持久化与四格式交付

Alembic `20260825_0030` 只在既有 `report_snapshots` 表新增 nullable
`schema_version VARCHAR(64)` 与 `snapshot_payload_json JSON`。旧记录两列为 NULL 并按旧
Snapshot 读取；V3 写入完整规范 payload，读取时重新验证 content hash。没有新增报告表、
Artifact Store、Outbox、后台任务、Runtime、Orchestrator 或 State 版本。

真实验收已从普通 Chat 创建 V3，并由同一个 ReportRenderModel 完成 HTML 预览及
PDF/XLSX/CSV 下载。四格式的期间、data_as_of、指标、limitations、snapshot content hash
一致；导出过程不查询 Oracle、不调用模型、不重新计算指标、不重新解析自然语言时间。

普通用户视图和四种文件不显示内部 limitation code、Evidence/Citation ID、Trace、
Query/Artifact hash、metric/source ID 或 Oracle 表名；管理员 Trace 继续保存完整技术 lineage。

### D.3 冻结边界

- `sales_logistics_combined_report = DEFERRED_MULTI_SOURCE_CONTRACT`
- `fulfillment_rate = DISABLED_PENDING_SEMANTICS`
- `logistics_cost = DISABLED_PENDING_SEMANTICS`
- `sales_quantity = DISABLED_PENDING_SEMANTICS`
- `customer_product_analysis = V2_BACKLOG`

不得为双源报告修改 ScopeGrant 多源语义、AuthorizedScopeService、ExecutionControlContext、
RuntimeLineage、AgentRunState、QuerySpec、ExecutionInput、Evidence 版本、Runtime 或 Orchestrator。

运行开关为 `FF_V2_SALES_LOGISTICS_ANALYTICS_V1` 与
`FF_V2_DELIVERY_VIEW_SSE_V1`；根 `.env` 用于本地正式验收，示例配置保持默认关闭。关闭
任一开关即回滚到原有非 LF 行为，但数据控制面与禁止旧源回退的约束不变；修改 `.env`
后需要重启 API。

## 附录 E：Batch 5 资源授权运行模式

普通 `USER_QUERY` 的资源授权模式由根 `.env` 中独立的
`FF_V2_RESOURCE_AUTHORIZATION_RUNTIME_MODE` 控制，可取 `legacy`、`shadow`
或 `enforce`。这不是 Batch 4 的 V2 管理/诊断开关；当模式为 `shadow` 或
`enforce` 时，`FF_V2_RESOURCE_AUTHORIZATION_V2` 必须为 `true`，否则 API
在配置加载阶段失败，禁止静默回退到 legacy。

- `legacy`：V1 是普通聊天的生产资源授权真值，保留既有兼容路径。
- `shadow`：V1 仍是最终真值；V2 仅作 sidecar 计算和差异观测，不能改变
  ScopeGrant、Snapshot、检索或交付结果。
- `enforce`：V2 是普通 `USER_QUERY` 唯一资源授权真值；禁止 V1 与
  owner/shared 授权 fallback，V2 异常必须 fail-closed。

当前私有 `.env` 为 `enforce`，安全示例为 `legacy`；修改后必须重启 API。
enforce 的人工切换、验收和回滚步骤见
[`resource_authorization_v2_cutover.md`](../runbooks/resource_authorization_v2_cutover.md)。

## E. Chat attachment full-text analysis

Status: `CURRENT_PRIMARY / CHAT_CUTOVER_COMPLETE` when
`FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1=true`.

Uploads now persist a private `attachment-analysis-manifest.v1` beside the
compatibility `content.txt`. The manifest is derived from the parser's blocks and
tables, capped by the existing 200,000-character storage limit, and preserves
page, heading, sheet, table, row, source-span, and character-range locators.
`attachment-structural-chunker.v1` deterministically produces token-bounded chunks
with stable hashes and order. Parser/version, manifest hash, chunker/version,
target-token budget, segment ID, locator, ordinal, and chunk hash remain bound in
the Execution output. Ownership-mismatched reads still look identical to missing
data, and neither manifest text nor chunk text is exposed by upload DTOs.

The control-plane path now includes the semantic attachment Goal, actor/session
dynamic ScopeGrant, `AttachmentFullTextExecutionRequestV1`, and a deterministic
single-node compiler. The compiler recomputes the RoutePlan hash, re-resolves the
owned manifest set, binds exact attachment refs to the existing
`bind_execution_plan` boundary, and fixes budgets at one call, one parallel node,
and 60 seconds. The same PlanExecutor owns invocation, timeout, cancellation, and
result sealing; no attachment-specific scheduler exists.

The Execution result now enters the ordinary Evidence chain as one atomic item
per processed chunk. Manifest/parser/chunker hashes and safe locators remain in
the Evidence-owned content; incomplete, failed, timed-out, unprocessed, or
truncated manifests carry explicit limitations. Uploaded-content freshness is
`not_applicable`, and multi-attachment scope must close exactly.

The Analysis seam reuses the ordinary Evidence handoff, claim verifier,
verified Snapshot, and output adapter. Its
`AttachmentFullTextVerifiedAnalysisV1` artifact contains only closed artifact
refs and verified output—not attachment-store access. The attachment-only
semantic strategy processes every governed chunk in bounded proposal groups,
then a separate verifier checks each semantic Claim against all Evidence cited
by that Claim in one bounded prompt. Oversized or unsupported verification is a
typed refusal. Bounded exact-excerpt sentinels keep the Snapshot closed over the
full Evidence bundle; Delivery hides these internal sentinels and shows only
verified overview/findings/actions with their supporting citations.

This is not a second answer path. With the flag enabled, production GoalRouting
receives the private resolver and emits only the attachment Goal. The primary
facade runs the single `Execution -> Evidence -> Analysis -> Delivery` chain
after the exact RoutePlan/ScopeGrant; the API does not construct the bounded
preview or call legacy ingress for that request. The current SSE vocabulary
remains unchanged: Delivery's `AnswerView` carries attachment citations while a
deterministic Delivery-owned compatibility projection supports non-stream and
older answer consumers. Any primary failure is terminal and cannot fall back to
preview text. With the flag disabled, the original 20,000-character-per-file and
48,000-character-per-request preview path remains unchanged for new requests.

The generic typed Execution binding is used because it already closes
`attachment_refs`, capability/source scope, RoutePlan hash, and ScopeGrant hash.
The separately named `ExecutionScopeBindingV2` remains analytics-specific and is
not supplied with fabricated QuerySpec, DataProfile, or row/field policy artifacts.

Feature switch: `FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1`; local `.env` is
`true`, safe example configuration is `false`. Configuration changes require an
API restart. Setting the switch to `false` removes compiler/tool construction and
keeps the bounded compatibility path; it never bypasses ownership or ScopeGrant.

### E.1 Batch 5.1 cutover hold

2026-09-04 负责人确认 `organization-default` 代表所有 ACTIVE 且未禁用用户；
V2 已按该动态用户集合解析规范 Organization Grant，并记录
`ORGANIZATION_GRANT` 来源，不再依赖虚构的 Organization membership。
负责人随后确认 `dhe04750` 的 ACTIVE 销售主成员关系承载知识库访问；受治理
更新将其 `access_enabled` 设为 true，授权修订升至 28。真实数据 V1/V2 对比
全部为 `SAME`，本地资源授权已切至 `enforce`。生产发布仍需独立通过 Release、
部署与认证冒烟门禁。

### E.1 Chat attachment targeted retrieval

Status: `IMPLEMENTED / DEFAULT_OFF / ROLLOUT_PENDING` when
`FF_V2_CHAT_ATTACHMENT_TARGETED_RETRIEVAL_V1=true` and the existing full-text
attachment primary remains enabled.

This is an additive profile for a bounded, specific attachment question—not a
replacement for full-document analysis. Query Routing selects
`knowledge.attachment_targeted_question` only for an explicit clause, page,
table row, heading, or bounded topic. Full-document, composite, and ambiguous
requests retain `knowledge.attachment_full_text_analysis`. A validated Goal is
then sent to the neutral attachment-primary dispatcher exactly once; Chat only
projects the resulting Delivery view and cannot inspect attachment contents,
retrieve chunks, or choose another profile.

The targeted Execution capability builds or reuses a private, actor/session
owned `retrieval_index.json` for each exact attachment. The index is bound to
the manifest/chunk-manifest hash, chunker and embedding fingerprint and stores
only derived vectors, chunk identities and hashes. A request creates a
non-persisted ordered universe over those exact attachment indices. Ranking is
deterministic: protected exact locator hit, lexical and semantic rankings, RRF
fusion, one same-file neighbour on each side, stable tie-break, and a 12,000
estimated-token cap. A stale, corrupt, foreign, expired or fingerprint-mismatched
index is rebuilt or refused; it is never reused.

Targeted Evidence is a distinct retrieved-hit contract and proves only its
actual cited subset, never whole-document coverage. Analysis accepts only that
Evidence and verifies each claim. Delivery reuses the existing AnswerView and
CitationItem surfaces, always displays “仅覆盖与问题相关的召回片段，不代表全文审查”, and
keeps attachment citations out of the frozen legacy CitationsEvent. No hit, low
confidence, provider failure, timeout, tampering, missing profile, or a
targeted plan resumed after rollback produces a terminal typed refusal; no path
falls back to full-text, preview, legacy execution, old RAG, or KB retrieval.

Turning off only the targeted flag before routing returns all attachment
requests to the current full-text primary. Setting targeted on while full-text
is off is a startup refusal. The root `.env` stays false until the synthetic
targeted evaluation, full-text regression, API/SSE privacy checks and manual
DOCX/XLSX/PDF cited-answer review are accepted; every configuration change
requires an API restart.

## Appendix F: Enterprise Skill P3 internal runtime and Resolver Shadow

Status: `DEFAULT-OFF / FIXED SINGLE-RESOURCE E0 CHAT VALIDATION ONLY`.

The only P3 execution path is:

```text
fixed Skill pin + authorized snapshot
  -> FixedE0SkillPlanCompiler
  -> versioned and scope-bound ExecutionPlan
  -> CurrentOrchestrationRuntime
  -> PlanValidator
  -> the single PlanExecutor
  -> sealed ExecutionResultBatch
  -> Evidence ingress/admission/sufficiency
  -> verified Analysis
  -> Delivery with Evidence-owned citation identity
  -> existing Chat AnswerView + Citation SSE projection
```

The existing intelligent-chat cockpit is the only P3 exposure. It does not add
a page or a second SSE protocol: the existing five-layer trace, answer and
citation panel display the Delivery result, with the marker `固定知识问答 · E0
只读`. Entry requires exactly one `knowledge.question_answer` goal and exactly
one server-authorized source binding / knowledge base. A multi-resource request
is not silently selected or expanded. The adapter has no Tool or executor
handle; only the sealed P2 plan reaches the existing `PlanExecutor`.

The positive P3 contract test uses this real runtime/executor composition and
one registered read-only `knowledge_search` tool. It does not use a successful
fake runtime. Rejected authorization, stale plan revision, or invalid binding
ends before Tool invocation. Evidence insufficiency is terminal in P3: there is
no delta, amendment, second execution batch, hidden retry, or second DAG.

`SkillResolverShadowV1` is independent of that Primary path. It may receive an
already-produced safe `SkillSelectionCandidateV1`, apply the same deterministic
server validator, and append a frozen hash-sealed audit record. It does not call
a model, Tool, SQL, knowledge base, filesystem, or network; it does not compile
or execute a plan and cannot change routing or the five-layer result. Audit sink
failure is contained.

Feature switches:

- `FF_V2_SKILL_RESOLVER_SHADOW_V1`: local verification `false`, safe example
  `false`; the passive observer is not part of Primary execution. Enabling it
  only restores a hash-sealed audit record and cannot change routing or Tool execution.
- `FF_V2_SKILL_FIXED_E0_COMPILATION_V1`: local verification `true`, safe
  example `false`; disabling refuses before plan construction.
- `FF_V2_SKILL_FIXED_E0_PRIMARY_V1`: local verification `true`, safe example
  `false`; disabling prevents internal P3 Primary construction.
- `FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1`: local verification `true`, safe
  example `false`; disabling leaves the previous document-chat route and SSE
  contract unchanged.
- `FF_V2_TASK_PROGRESS_VIEW_V1`: local verification `true`, safe example
  `false`; disabling prevents the read-only projection.

All changes require an API restart. None of these flags can bypass RBAC,
ScopeGrant, PlanValidator, PlanExecutor, Evidence, Analysis, Delivery, or
citation governance. The current checkpoint does not implement
`PlanAmendment`, connect chat/SSE, add persistence, or authorize P3.5.

## Appendix G: P4-A1 governed Effect foundation

Status: `IMPLEMENTED / FOCUSED_GATE_GREEN / REPOSITORY_GATE_GREEN / NO EFFECT TRAFFIC`.

P4-A1 adds only immutable Execution-layer contracts and a pure admission
decision. A future effect candidate must bind the exact RequestRef, PlanRef
(including ExecutionPlan revision/hash), ScopeGrantRef, RuntimeLineageRef,
server-published operation ref, logical target snapshot, parameter hash,
idempotency key and expiry. E1 is restricted to the requesting actor's own
logical target; E2 additionally requires one exact, unexpired, one-shot approval
receipt. E3 remains unrepresentable and prohibited.

The current code does not call this validator from chat, a route, a Skill
compiler or PlanExecutor. It has no database, Tool, provider, filesystem,
network, Outbox, Inbox, retry, compensation or reconciliation dependency. Its
`admitted` result is an inert contract decision and cannot cause a write.
Existing E0 behavior and feature switches are unchanged, so P4-A1 needs no
runtime feature flag. Any later construction boundary must add a complete
default-off `FF_V2_*` switch and disabled rollback tests.

`P4-A2` (durable atomic storage and Outbox/Inbox) now has a design proposal but
no DTO, migration, Store or runtime implementation. The proposal keeps one
short acceptance transaction and treats its Outbox as a non-executable durable
fact; it adds no worker, scheduler or retryer. `P4-A3`
(compensation/reconciliation/audit) and `P4-B` (one Owner-approved business
effect) are not implemented. Business Todo semantics remain deferred. P3.5 is
still independently deferred and no PlanAmendment exists.

P4-A2 proposal:
`docs/decisions/2026-09-03-governed-effect-durable-store-p4-a2-proposed-v1.md`.

## 本地启动与 Oracle 故障隔离（2026-09-05）

`/healthz` 仅检查 API 进程存活；启动器等待 `/readyz` 实际完成共享服务容器装配。
就绪响应增加 `checks.runtime`；装配失败返回 503，不公开异常、路径或连接信息。
就绪成功不代表所有外部数据库和模型在线。

Oracle 客户端和连接池在该 slot 第一次执行查询、元数据访问或显式健康检查时初始化。
初始化失败会在原 SQL 执行错误合同内终止该调用，不影响 SQLite 历史会话和临时附件。
多个 slot 的 native client 初始化串行化；查询目录、只读事务、授权及预算继续生效。
如果页面出现“历史会话未加载”，先检查 `/readyz` 与会话接口状态，再查看
`logs/desktop-runtime` 的当前 API 日志；不要清空会话库或删除附件来尝试恢复。

修复范围、故障用例及回滚见
`docs/decisions/2026-09-05-oracle-initialization-isolation.md`。

附件分析已完成但最终显示“附件全文分析暂时无法完成”时，需继续检查 Delivery
兼容文本投影，而不只检查上传接口。摘要 headline 与区块 label 可以为空；
显示适配必须保留合同的可空语义。相关回归与现场验证边界见
`docs/decisions/2026-09-05-attachment-null-title-regression.md`。开发服务重载提示不等于
新 worker 已启动，应确认服务实际重启后再进行页面重试。

全文分析与定点检索的兼容文本统一由现有 Delivery 模块
`answer_view_projector_v1.attachment_compatibility_text` 投影；两条主路径复用该实现，
包含摘要空标题、发现/建议列表、限制与拒答。知识库问答仍保留自身的投影规则。

## 附件回答的阅读样式（2026-09-05，09-09 更新）

纯临时附件的 AnswerView v1 采用连贯文档样式：隐藏正常结果的状态徽章和重复分类标签，
保留真正的失败/部分交付、限制与来源。普通业务与混合来源视图不变。
新分析不再生成固定套话式“文件概览”，也不将缺失的结论替换成任意一条事实；
当前已有角色按“结论—文件概览—核心发现—行动建议”展示，有已验证内容才出现对应章节。
文件概览与结论可来自同一已验证摘要的两个段落，Delivery 只划分原文并保持同一证据绑定，
不补写文件事实；旧的单章节计划保留完整原文。发现/建议保持快照中的阅读顺序。
历史内容不重写；新排版可用于原有视图，新内容要求需重新发起分析。
行内粗体/代码继续使用安全组件；仅无标记的短冒号前导自动强调，文档正文空白保持原样。
提示词的纯文本要求不构成 DTO 对 Markdown 的禁止，不能据此移除历史视图的安全渲染支持。
9 月 9 日修复将每条候选上限恢复至 1200 字符、最多 1 概述/8 发现/4 建议，单次生成上限
4096 token，累计生成上限仍为 8192 token。全文附件的独立核验最多并发 4 项，依赖事实
验证后才核验概述/建议，各任务仍共用生成与核验的 60 秒截止时间。partial 不再因缺少
旧 table 事件被前端误判 failed；真实 error/流中断保留失败状态。详见
[附件总结退化排查与修复](../reports/2026-09-09-attachment-summary-regression.md)。
现有类型化表格能力与数据控制边界不变。9 月 5 日的历史修复背景见
`docs/decisions/2026-09-05-attachment-document-reading.md`。

## 已发现问题的安全修复（2026-09-05）

本次针对系统审计 F01–F09 修复现有边界，不增加能力开关，不改变 `.env`、
知识库授权、数据库权限或版本，不引入第二条执行主线。

- 浏览器身份代次改变时，同步清空会话、消息、追踪和澄清凭证，并使旧异步响应失效。
  一次发送始终绑定发起时的身份和会话；准备期间也锁定重复发送，删除目标会话会取消请求。
  旧会话发送失败不能把其草稿或附件恢复到当前会话。后端授权仍是数据访问的权威。
- SSE 只有收到既有 `done` 才能视为完成；正常 EOF 和网络读取失败若缺少完成事件，
  保留已经收到的正文，标记中断并显示提示。已收到的结构化 AnswerView 不能遮住传输失败。
  用户主动取消与异常中断区分处理。普通对话使用既有 `clarification_resume` 续接澄清。
- 附件解释、结论和建议中的新事实不能仅凭“前提已验证”进入正式结果；它们也必须经过
  独立语义核验，且支持证据不能超出已验证前提。核验服务不可用、超时或预算不足时，
  不放行待核验文本；保留可交付的已验证内容及核验未完成说明。
- 知识源部分故障在 Execution → Evidence → Analysis → Delivery 间保留类型化限制。
  可交付的子集显示 `partial`，全失败不能当成“正常无命中”；权限拒绝和取消优先于部分成功。
  附件和知识问答的部分交付使用既有 `warning` 事件提醒，不新增 SSE 字段或重新生成引用。
  仅缺来源新鲜度等展示元数据时保留说明，但不据此误报内容失败。
- 同步选库、检索、数据库调用及同步回答迭代在有界工作线程池中运行，不占用聊天事件循环。
  当前同步调用仍受原有超时和预算控制；取消不会强杀驱动线程，而是在同步边界结束后
  阻止输出、Delivery 回调和下一步骤。提前关闭回答流时显式关闭底层生成器。
- 选库服务故障、没有可用候选、授权过期/拒绝、版本不可用分别说明，任何失败均不得
  回退到未授权资源。中文知识库逻辑 ID 遵循正式 `KnowledgeBaseId` 合同；物理制品文件名
  继续单独限制，不能借支持中文 ID 放开路径穿越。

这些修复随代码生效：需要部署/重启 API 并更新前端资源、刷新页面。历史回答不被改写，
必须重新提问才能验证新行为。当前自动化回归不等同于真实模型、真实数据库和线上账号的验收。
逐项证据、验证命令与发布边界见 `docs/reports/2026-09-05-system-security-remediation.md`。

## 2026-09-08：个人附件目录（任务 4）

“会话附件”抽屉新增“我的附件”入口，页面地址 `/attachments`。它汇总当前账号的现存会话，支持文件名、来源会话、日期和状态筛选，以及预览、下载、删除。删除来源会话会同时撤销所属附件访问，首版不能把附件绑定到另一个会话提问。

元数据进入 SQLite `chat_attachment_catalog`，原文件、文本、清单和检索索引继续保存在原附件目录。容器为所有附件调用方装配同一个目录门面；BlobStore 与 IndexStore 可分别替换，目录不引入知识库所有权或另一条问答链。新目录列表使用 SQLite 分页，不扫描整个文件根目录。

上传先暂存，完整保存后发布；异步上传的 job ready 与目录 ready 在同一事务提交。会话删除事务先撤权，再在事务外删除文件。文件清理失败会保留 `delete_pending`，不会恢复访问。写入中的文件有 10 分钟保护租约，避免清理与仍在执行的写入互相覆盖；过期暂存和待清理记录通过下列有界命令恢复。

```powershell
Set-Location E:/TraeWorkStation/enterprise-rag-v2
python scripts/maintenance/chat_attachment_catalog.py backfill --dry-run --limit 100 --report .tmp-attachment-backfill.json
python scripts/maintenance/chat_attachment_catalog.py cleanup --dry-run --limit 100 --report .tmp-attachment-cleanup.json
```

确认目标数据库/附件根及报告后，将 `--dry-run` 改为 `--apply` 才执行写入。`backfill` 报告如有 `next_after`，下批使用 `--after` 继续。迁移/对账期间必须暂停附件上传与会话删除；不移动或自动删除隔离记录，不自动重新解析缺失清单，不复制索引。数据源数据库/文件系统不可用时不能跳过授权直接读磁盘。

该任务在 2026-09-08 执行时的本地状态快照中，schema 已升级到当时的 head `20260908_0037`；23 个旧附件已回填，复跑无新增，原有 81 个文件校验一致。其中 11 个早期附件没有分析清单，原文件仍可管理和下载；该历史状态不保证原会话可以使用后来新增的全文/定向分析能力。当前数据库 revision 见本文 0.1 与 5.4，不用这段历史记录判断当前 head。

开关 `FF_V2_CHAT_ATTACHMENT_CATALOG` 当前本地 `.env=true`、本地 YAML 镜像 true；示例和类型默认 false。依赖 SQLite、原附件能力、自有会话（以及原附件要求的聊天入口、QueryEnvelope、server session memory）。启动/重启 API 并刷新前端后读取新能力。关闭 flag 并重启会隐藏目录入口，恢复原会话操作入口；上传目录登记、撤权和清理仍保留。不可通过删除目录表回滚，非空表 downgrade 会被拒绝。

本轮仅做定向验证，未执行全量回归或全项目构建。实际用例、备份位置和原生浏览器预览说明见 [执行记录](E:/TraeWorkStation/enterprise-rag-v2/docs/plans/2026-09-08-task-4-chat-attachment-asset-catalog.md)、[目录合同](E:/TraeWorkStation/enterprise-rag-v2/docs/api/chat_attachment_catalog_v1.md) 与 [边界 ADR](E:/TraeWorkStation/enterprise-rag-v2/docs/decisions/2026-09-08-chat-attachment-asset-boundary-v1.md)。

## 2026-09-08：Query Routing 分批收敛（任务 5）

普通聊天继续只由 RoutePlanService 产出正式决策。有效 RoutePlan 不再额外调用旧 `decide_route`；澄清、拒绝和绑定失败保持原终态。GoalRoutingService 先准备语义候选，再经过原确定性裁决、Goal 构造和授权，不增加历史读取或模型调用。

`GoalExecutionResolver` 将已批准的 Goal 绑定为 `goal-execution-resolution.v1`：携带实际 goal_ids、target 以及原有请求、身份、scope、版本和时间边界。新入口按 target 调度既有服务；`doc/db/chat/business/hybrid` 继续作为旧 API、SSE 和日志投影。LegacyExecutionIntentAdapter 与新入口使用同一完整校验实现，不存在两套 grant 校验规则。附件、fixed-E0、sales/logistics primary 继续在同一个聊天入口使用原有 compiler/binding/失败守卫，不绕回该兼容族适配器。

LF 的五个指标含义及固定月报识别规则放在语义目录，query ID、查询执行方式和输出能力仍属于 Execution。授权服务使用既有 source policy 固定 profile/binding 版本；六个定向样例验证版本及来源保持一致。Execution 不能换源扩权或重新签发 grant，QR 不再依赖执行 query ID。

新增开关 `FF_V2_GOAL_EXECUTION_RESOLUTION_V1` 本地 `.env=true`、local YAML=true；类型、example env/YAML 默认 false。依赖 QueryEnvelope、GoalRouting、ScopeGrant、RoutePlan 及其原有记忆/pending/SQLite 条件。重启 API 后生效；本轮未重启现有服务。关闭该开关并重启只恢复旧投影接线，不关闭授权和原生附件/fixed-E0 路径，无数据库迁移。

无运行消费者的 V2 LoRA 配置和容器预留路由实例已清理。`/api/workspace/route` 仍保持认证与 DTO，属于兼容建议接口；普通聊天不以它为权威。旧类/冻结映射和 hybrid 仍有登记用途，具体退出条件见 [迁移 ADR](../decisions/2026-09-08-query-routing-consolidation-v1.md)。通用复合规划属于任务 6。

本任务完成 181 个去重定向 pytest 节点、改动文件 Ruff 和新增 TS 合同单文件检查；没有执行全量回归、真实模型/Oracle 验收或流量切换。详见 [任务 5 执行记录](../plans/2026-09-08-task-5-query-routing-consolidation.md)。

### 报告阅读结构：问题驱动候选（2026-09-08）

`sales_analysis_v1@2.6.0` 继续消费既有 ReportRenderModel。首条已验证叙事作为分析页主结论和导语，后续叙事说明含义；不重新计算或生成结论。封面不变，HTML/PDF/XLSX 继续同源。`packages/report-skills/report-generate-governed/` 保存问题驱动的填写规范和合成演示脚本；当前五页示例不是固定页数，也未在线注册 Skill。共享模板变更未执行服务重启或流量切换，详见 [问题驱动报告决定](../decisions/2026-09-08-report-analysis-first-layout.md)。

## 2026-09-08：固定阶段适配与真实执行进度（任务 6 部分实施）

知识问答 fixed-E0 的既有 `FiveLayerRuntime` 扩展点新增 LangGraph 适配器，容器按开关选择 Current/Graph。它复用原阶段调用、授权和版本化 patch 校验；工具仍由唯一 PlanExecutor 执行。`knowledge.answer-policy@1.1.0`、原选中 1–3 KB 模板和共享预算不变，固定请求不新增规划模型调用。附件全文和定向检索继续使用原生编排，未改成另一条图调度链。

三个入口均可通过请求字段 `execution_progress_version=execution-task-progress.v2` 协商进度。执行器在计划校验、授权和预算预留后通知真实步骤状态；Evidence/Analysis/Delivery 通知实际阶段；聊天消息显示可折叠步骤和当前处理阶段。工具全部完成后仍须核验答案，交付的完整/局限/拒绝/失败分别投影。普通旧客户端未协商时不发新事件，既有引用和答案传输保持原合同。

观察器只保存当前请求的最新安全快照，中间事件可合并，不存原文、Tool 参数或第二份引用。异步流关闭会取消并等待内部任务；已经进入同步线程的模型调用不能物理强杀，仍受原期限约束。前端取消/切会话/退出后拒绝迟到进度。无历史进度存储、checkpoint、跨进程续跑或断线自动重放。

`FF_V2_EXECUTION_LANGGRAPH_V1` 本地 `.env`/local YAML=true，依赖 fixed-E0 chat primary；关闭并重启恢复 Current。`FF_V2_EXECUTION_PROGRESS_SSE_V1` 本地同为 true，依赖知识问答、附件全文或定向检索任一原生入口；关闭并重启只恢复原事件。两者类型与 example env/YAML 默认 false，中文配置说明同步。**本轮未重启 API，前端也需更新资源/刷新；配置值不代表运行中的进程已重载。** 切换前处理在途请求，不能换运行器重跑；没有数据库迁移或索引重建。

模型动态规划、组合 Skill 合同、动态补充节点仍待业务样例落实，未创建动态开关。原 V1 delta 的一次补充和范围限制保持，不能把进度的 revision 字段理解为任意动态重规划已实现。替换/停用宏观适配只改既有 Runtime 工厂；停用观察机制不改变原执行、Evidence 或强制审计。

152 个去重后端定向用例、62 个前端用例、共享类型检查、Ruff 和单页合成浏览器检查通过；未全量回归、未真实模型端到端验收。详见 [执行记录](../reports/2026-09-08-task-6-execution-baseline.md)、[进度合同](../api/execution_task_progress_v2.md)、[边界 ADR](../decisions/2026-09-08-controlled-execution-planning-v1.md)。

同日启动环境修复：桌面脚本实际使用 `apps/api/.venv/Scripts/python.exe`，系统 Python 有依赖不代表这个 venv 可用。曾因缺少 LangGraph 导致 liveness 正常而 readiness=503；已在项目 venv 补齐声明版本与依赖，并完成 20 项定向复验，实际 API/前端均返回 200、启动流程 READY。以后新增依赖须在该解释器下安装并验证真实容器和 `/readyz`；不能用延长启动等待或跳过 readiness 代替修复。详情见上述执行记录末节。

## 2026-09-10：普通聊天记录查询的来源绑定

普通聊天仍由服务端清除客户端 KB/document 选择，使用正式授权的 `all_authorized` 范围。记录查询的 Goal 保持 `business.order.lookup`。初次授权读取服务端 `ContextPacket.effective_query` 的确定性槽位与当前不可变 QueryCatalog：Catalog 已注册类型继续走 DB；未注册类型仅在自动/全部授权模式、角色原本同时有记录查询和知识检索能力、并有授权 KB 时签发文件来源 grant。该分流发生在执行前，数据库或检索失败后不能换源。

文件来源使用原 ScopeGrant 的 Goal、双能力、source/KB 集合和 hash 表达；resolver、资源选择、chat 与实时 guard 读取同一个 `has_structured_file_lookup_binding` 判定。复用既有 `document` / Document RAG Primary，而不是把问题重写成 knowledge Goal。发布 readiness、eligibility、固定快照与资源选择继续在原 Execution 扩展点处理，空候选或版本异常明确终止；不修改已签发 grant 或扩大范围。

原实时 guard 只接受 `knowledge.question_answer`，因此会把合法文件记录查询误判为 `KNOWLEDGE_BASE_ACCESS_REVOKED`。现已让其识别原文件绑定，并在 backend_read、evidence_ingress、delivery 三个阶段复验现时记录查询与知识检索双能力；原 identity/session/source 版本、KB/document、行/字段及紧急停用限制全部保留，真实撤权仍拒绝。

新开关 `FF_V2_AUTOMATIC_RECORD_SOURCE_BINDING_V1`：根 `.env` 和 local YAML 为 true，FeatureFlags 与 example env/YAML 默认为 false。依赖 QueryEnvelope/RoutePlan/ScopeGrant、授权资源选择、已发布版本固定和既有文件主路径；启动时校验依赖。修改根 `.env` 后重启 API；关闭并重启恢复原 DB/显式文件分流，不修改数据、角色、索引或引用。

本轮实际 venv 分组局部回归覆盖 20 文件、466 个去重测试节点，新增文件来源与实时双权限验证为 47 项；未跑全量、未将 fake 验证当作真实 T03 成功。正式授权核对发现当时 admin 仅有 `policy-v2` QUERY，采购资料库 `xlsx` 的既有 QUERY 授给销售部而 admin 无成员关系/直接 grant；选择器不得越权纳入它。需 Owner 另行决定真实验收所需授权，不能靠改路由或放松 guard 获得资料。

详见 [已接受 ADR](../decisions/2026-09-10-automatic-record-source-binding-repair.md) 与 [来源绑定验证及去重清单](../reports/2026-09-10-automatic-record-source-binding-validation.md)。

同轮随后补齐文件记录的证据需求：Goal Registry revision `2026-09-10.1` 使用已有两类 Evidence 表达来源。DB `business.order.lookup` 要求 `business_record`，原文件 grant 要求 `governed_document`；Query Routing 在第一次正式 RoutePlan 前构造正确需求，validator 在计划生成与执行入口用相同原 grant 校验，禁止任意种类替换。Evidence 不改写原计划或授权；原生附件仍要求 `temporary_attachment`。详见 [RoutePlan 来源证据约定](../api/route_plan_v1.md)。

这个补全解决了“19 条资料已检索成功、Analysis 仍报证据不可用”的接线错误。新增完整合成用例已走通真实 Document Primary 到 19 行 7 列表格、19 个 Citation 和 SSE，且校验实时撤权/证据成员漂移不得交付。Owner 后续批准的有限期 admin QUERY grant 由主任务经原 API 执行，权限不由源绑定代码扩大；最终真实数据验收以主任务记录为准。

最终真实普通聊天请求 `0ca049a6-b211-435f-9101-d73487618e84` 已通过：T03 输出 19 行、7 列、19 引用；与原 XLSX 的 133 个单元格逐格比对无差异、行引用覆盖 19/19。真实 Vue 在 1440/390 两种宽度均渲染同一数据，无页面横向溢出，手机表格可滑至末列。本修复去重局部验证最终为 518 项 / 27 文件，含原生附件回归，未跑全量。此结论仅针对已批准的记录来源绑定及该真实验收，不代表其它知识归纳策略问题已一并完成；详见[正式真实验收报告](../reports/2026-09-10-record-query-runtime-repair.md)与[局部验证清单](../reports/2026-09-10-automatic-record-source-binding-validation.md)。

## 2026-09-11：表头与旧表格行的检索接线修复

入库预处理现在识别前导重复合并标题，并依据明确的合并单元格几何保留多行表头；正文中的单值行不再污染全表标题。原始矩阵和数据数值不变。这部分只影响后续解析与重建，既有发布索引不会随代码更新被重写。

在固定快照的既有 RetrievalService → RetrievalPlanner 内，所有列名退化为重复标题的旧 table_text 命中会携带同文件同表的原始起始两行，作为独立 Evidence 保留原 chunk、revision、release 和 source_span。它们与命中行共同占用原有 context_top_n 与 token 上限，不能截断表头或增加上下文额度。最多处理 4 表、同文件一次限量读取；补读前复验当前权限，发布成员、版本、metadata 过滤和后续 Evidence/Delivery 校验继续生效。失败不重试、不切换数据源，返回明确的表上下文不可用/预算/绑定错误。

这不是 Analysis 暗中检索，也不会把推测列名写回旧行。不新增能力开关或 SSE DTO；未固定版本的兼容路径保持旧行为。更换检索实现须同时保持可选限量 `VectorStore.list_by_file` 端口及上述上下文边界。旧发布表格如仍有 OCR 缺行或列错位，应从原图建立新候选并核对后发布，不在回答阶段猜测修复。

详见[审查与验证记录](../reports/2026-09-11-db-audit-primary-and-policy-table-verification.md)及[住宿标准旧表结构修复预览](../reports/2026-09-11-policy-table-header-draft.md)。预览仅由旧发布文本重现解析差异，不是可直接发布的新 OCR 结果。

## 2026-09-11：基础问答与统一数据授权修复

本节描述新实现；实际配置启用、重启和最终验收以[本轮验证记录](../reports/2026-09-11-qa-authorization-hardening-verification.md)为准。五层主链不变，没有新增独立权限表或问答编排。

管理员在“系统治理 → 数据源”的查询授权面板为部门或个人选择具体来源；使用者还需具备业务功能权限。知识检索检查知识功能和知识库 QUERY，数据库查询检查业务功能和 DATABASE_SOURCE/QUERY，自有文件仍检查身份、对话及附件归属。个人授权须填写有效期，撤销/自然到期/停用进入同一个当前权限解析器。数据库连接和 LF 分析来源使用各自的精确来源 ID，不因名称相近互相授权。

超级管理员通过受保护的 `super_admin` 角色指派与 `authorization.resource.query_all` 同时生效，默认查询所有已接入资源；不通过用户名或旧 admin 角色猜测权限。该角色仍受账号和会话状态、行列策略、只读查询、证据核验及审计约束。迁移 `20260911_0043` 只建立角色和资源类型，本地 admin 的指派由原角色管理服务带审计完成。权限解释和实际执行共用当前授权事实。

登记数据库记录查询按 QueryCatalog 的 db_slot 固定来源与配置指纹，再进入既有 Execution 工具、Evidence、Analysis 和 Delivery。执行前后及交付前重新校验权限；SQL 后撤权也记录已发生读取。不生成自由 SQL、不在失败后换来源。来源没有更新时间时，仅记录查询可显式交付“更新时间未知”的限制。缺少持久审计、错误列合同或无效证据均不交付。当前 Oracle 执行器准入；旧 MySQL 尚未满足相同控制，保留管理可见但不能正式执行。超时请求及时结束，后台最多四个查询工作名额保持到读取与审计完成，迟到结果丢弃。

知识问答的两个现有入口共用知识语义 Analysis 策略与独立核验器。核验同时检查问题相关性、事实、数字、适用条件和引用完整性，并按请求绑定问题，防止并发用户串用上下文。同步模型工作不阻塞 API 事件循环。对于缺少地区/员工级别等必要条件的问题，回答应指出证据中的区分并询问条件；不能用真实但无关的特殊条款代替答案。

旧发布表格若将合并标题误作全部列名，检索可在同一固定发布、文件和表内补取原始起始两行，以独立证据提供表头语义。所有原始文本都计入原数量和 token 预算；文件读取有上限。不能修改已发布 chunk，也不能到 Analysis 再检索。新表格预处理修正只用于未来重建。T03 所在的正式发布库是 `xlsx`（显示名“采购款”）；未发布的 `procurement-v2` 不能因为名字相似进入正式候选。

所有来源版本计算共用一个函数，来源与角色集合在 JSON 中排序；有序来源列表仍保序。同一权限不再因复制或进程间集合顺序不同而被拒绝，真实授权变化仍改变版本。在途旧版本如不匹配须重新请求。企业授权开启时，未支持的组合在 QR 明确拒绝，旧 BusinessService 未绑定资源的数据出口也拒绝，不恢复裸数据直出。订单与知识规则组合使用下面的新正式能力。

本轮四个开关：`FF_V2_ENTERPRISE_RESOURCE_AUTHORIZATION_V1`、`FF_V2_KNOWLEDGE_SEMANTIC_ANALYSIS_V1`、`FF_V2_GOVERNED_RECORD_LOOKUP_V1`、`FF_V2_GOVERNED_KNOWLEDGE_RECORD_COMPOSITE_V1`。类型和示例均默认 false，依赖和回退细则见[修复决定](../decisions/2026-09-11-qa-authorization-hardening.md)。修改根 `.env` 后须重启服务；YAML 仅为审核镜像。关闭记录主路径而保留企业授权时会拒绝该查询，不允许回到旧角色名单直出。关闭知识语义策略恢复原结构策略，并须关闭依赖它的组合开关；授权回退不能作为绕过拒绝的手段。

### 订单与制度组合（2026-09-11）

Owner 明确的使用逻辑是：用户提问，Query Routing 判断单个或组合目标；Execution 调用已登记能力；账号缺少目标数据权限时明确返回无权查询。知识库、数据库和报表是可组合的能力，不分别建立路由、授权、证据和交付系统。安装 Skill 也不能赋予数据访问权。

首个组合目标为 `business.order.lookup + knowledge.question_answer`，执行目标为 `knowledge_record`。Query Routing 保留两个独立问题与确定性订单标识；授权服务签发一个父 ScopeGrant，必须同时有两类功能和两侧数据权限。只有 enabled 能力目录而没有实际授权资源时不能通过。

授权资源选择仅用知识 Goal 的独立问题挑选原授权内的 1–3 个已发布知识库；一个 composite ExecutionPlan 内的数据库节点固定 db_slot，知识节点固定知识库及发布快照。每个节点收到的范围是父授权与自身批准范围的交集，不能把另一侧来源带入工具调用。执行前、证据入口与交付仍复核当前权限和版本。

同一次执行的数据库记录和知识资料形成一个 EvidenceBundle。Analysis 使用原混合输入哈希：数据库数值确定性核验，制度候选独立核验事实、问题相关性及完整引用。Delivery 显示订单表和已核验制度说明，共用引用目录。未证明关联时不宣称该制度适用于该订单。任何必需侧没有权限、执行失败或无可用证据，均明确终止组合，不把单侧结果当作整体成功。

前端以服务端 RoutePlan 的明确拒绝与终止阶段判断权限不足/失败，不再依据输入中是否包含订单号推断任务成败。正式 AnswerView 中 ready/partial 的非空表格可以直接证明已交付记录，不要求再发送旧 TableEvent；只由原 AnswerViewRenderer 渲染一次。权限拒绝、failed/refused 结果保留安全说明，并排除在成功对话历史之外。实时界面显示的“流完成”不能代替业务成功判断。

关闭组合开关并重启只使组合能力不可用，独立查询保持；旧 hybrid 不作为失败后的替代出口。本期支持明确订单与明确制度问题，未提供任意“SQL 返回字段 → 后续工具参数”映射。具体边界与故障测试矩阵见[组合 ADR](../decisions/2026-09-11-governed-order-knowledge-composite.md)。

## 2026-09-14 模型接入与网络模式（实施中）

模型接入中心采用“保存草稿 → 核验已保存版本 → 显式发布”。加密凭据不可读回，型号目录不授予账户调用能力。不可变发布固定在途任务，新请求才读取新发布；停用仍即时阻止旧版本继续调用。配置管理和网络许可属于五层主链的控制面，不改变各层职责。

2026-10-26 Kimi 地址修复：本地部署清单已准备 `moonshot-cn-official@1`，中国站地址
`https://api.moonshot.cn/v1`；复用原兼容适配器的鉴权模型目录读取。

管理员打开模型配置页时，系统使用已有连接检查支持查询的云端账号目录。可按服务、模型 ID 或版本搜索，在“管理模型”中选择新型号或更新版本记录，保存为草稿。单项“重新测试”会向该模型发送测试请求，可能产生费用。按用途测试并发布后供新会话使用。

部署启用 `FF_V2_CLOUD_CATALOG_METADATA_V1` 时，受控公网传输可匿名读取 `api-docs.deepseek.com` 的模型版本、`docs.bigmodel.cn` 的模型概览和 `models.dev` 的能力建议。官方文档列出的候选仍需核实账号权限。公共域名解析为非公网地址时，请检查本机代理和 DNS。资料不可用时页面标记上次核对日期，仍可查看账号目录。将开关设为 false 并重启 API 即停止读取补充来源。
前端只自动匹配部署已经返回的官方地址，无法通过表单添加未批准目的地。用户后续重启的共享 API 已有该地址；
K2.6 连接探针与生成器的参数兼容修补仍待受控加载，不能以地址出现证明该修补生效。
修补后的源码进程已用当前保存连接完成一次固定64token合成探针；无业务文件、无自动发布。
已确认能力可用目录建议填入，未确认的最大输出保持未知，不将默认输出长度当作模型上限。
本次范围及验证状态见 [Kimi 接入记录](../reports/model-destination-20261025/kimi-20261026/README.md)。

2026-10-22 型号选择调整：配置页打开已保存连接，或填完 Key 进入“选择型号”步骤后，OpenAI、DeepSeek 与 Ollama 复用受控目录接口自动读取型号；失败保留明确提示，不自动试调用或发布。切换 Key、接收方或服务地址会使旧目录响应失效。智谱尚未接入账号枚举接口，自动显示依据官方模型概览维护的文字型号候选，并标注待测试；该候选不是账户权限清单，也不包括图像/视频生成等当前对话入口不支持的用途。选择型号后保存并测试可能产生厂商 API 费用；显式发布后，同一当前服务下符合准入要求的对话型号才进入会话选择器。没有新增开关或权限，沿用模型接入及会话型号选择现有开关；后端目录更新需重启 API，前端需刷新页面。回退本次目录及表单改动不删除已有配置或发布。

文字配置发布只校验可独立发布的文字用途；聊天方式可用性另行检查包含 Embedding 在内的完整
运行依赖。仅配置主回答不能满足理解、改写、向量检索等真实依赖；Embedding 的冻结、按快照重建、
readiness 与激活门禁现已接入。独立标题、画像和原件处理按各自已启用入口检查，不能将未完整配置
显示成可用。权限拒绝在追问改写及语义理解中原样传递，不再被普通模型异常降级处理吞掉。

本地配置表已迁移至 `20260917_0050`，当前 `model_access_v1`、`network_modes_v1`、`web_search_v1` 均为 true。冻结版本 `a1bdf5a83214469483db5041080c558a` 包含 `glm-5.1`、`glm-ocr` 和 2048 维 `embedding-3`，并已于 2026-09-18 激活；普通、结构化、OCR、Embedding 和 Bing 合成探针均通过。新 Embedding 指纹为 `model-access-embedding.v1:59dd0fb4298644b25c2b42d611aeee83035cf396297c7fe10af4b3f807153da7`，5 个活动知识库已重建并切入该向量空间。API 已重启并通过 health/readiness。搜索使用执行进程所在机器的网络：本地部署可用本机网络，远程部署不会因用户打开浏览器而自动改走用户电脑。

开关、主密钥备份、迁移与当前测试范围见[实施记录](../reports/2026-09-14-model-access-implementation-status.md)，合同与权限见[模型接入](../api/model_access_v1.md)和[网络策略](../api/network_policy_v1.md)。记录中的局部通过数不代表完整发布验收完成。

模型接入的实际操作顺序如下：

2026-10-16 的 PC 设置页将默认对话模型收为一行，已配置连接优先，其余厂商以 2–3 列紧凑目录展示。
目录支持名称/key 搜索，点击厂商只预选原内联编辑器，不保存配置；同厂商多个连接仍可从“添加模型服务”创建。
准入详情与高级设置默认折叠，保存/测试/发布仍遵守下列流程。新增常见厂商身份复用已存在的
`openai_compatible`，不新增适配器、目的地或外发授权；未默认填写型号和能力。详情见
[PC 模型服务目录](../plans/2026-10-16-model-provider-directory.md)。

1. 先备份数据库以及当前 `MODEL_ACCESS_ENCRYPTION_KEY`、`MODEL_ACCESS_ENCRYPTION_KEY_ID`。密钥不进入代码库；恢复时必须使用原 key 与 key_id。当前未提供在线密钥轮换，不能直接替换后再期待旧凭据可解密。
2. 运行启动迁移并检查 `/readyz`，再开启 `FF_V2_MODEL_ACCESS_V1`。此时只能管理和发布配置，不代表聊天已经切换。
3. 若模型已通过环境配置维护，可开启 `FF_V2_MODEL_ENVIRONMENT_SYNC_V1` 并重启：页面通过受权只读 `/api/model-access/v1/environment` 自动展示 GLM 主模型和已启用的 Ollama 备用模型，注明来源及未测试状态。环境变更需重启后重新加载，重复刷新不会导入凭据或生成草稿；关闭该开关恢复原页面。需要转为页面管理时，在“平台配置 → 模型配置”保存连接，用固定合成输入测试，再显式发布。页面的“配置已发布”只表示不可变配置版本已建立。
4. 通过 `/availability` 检查当前用户、当前会话和完整运行依赖。Embedding 必须先冻结配置、按该快照重建候选索引，再显式激活；真实资料外发须先有 Owner 批准的逐来源许可。
5. 只有相关单点验证通过后才开启 `FF_V2_NETWORK_MODES_V1`；会话模型目录、原会话切换和请求固定验证通过后才开启 `FF_V2_CONVERSATION_MODEL_SELECTION`；互联网搜索还必须单独完成五层接线与验证后才能开启 `FF_V2_WEB_SEARCH_V1`。修改根 `.env` 后重启，YAML 只作审计镜像。
6. 需要停止时先关闭 network/search 开关并重启；模型管理配置可保留。配置回退使用发布历史创建新的回退版本，不能修改旧快照。
7. 恢复时还原数据库及配套的原 key/key_id，启动后以合成探针验证解密和发布读取，再检查 `/availability`；不得用真实业务资料作为恢复探针。

当前 `/api/chat` 的模型调用已在原五层主链执行期间绑定已发布配置，消息来源通过既有主记忆的一次读取传入并随完成消息保存；内部来源记录不回传客户端。切换回答方式或回答模型只更新原会话的版本化网络绑定，不新增会话；只有用户点击“新建会话”才创建新会话。模型选择只来自当前发布版本的受控目录，下一次请求固定 `release_id + model_entry_id` 后生效，在途回答继续使用开始时的版本；它只覆盖 `answer`，不改变路由、Embedding、OCR、重排、结构化分析或知识库索引。标题等待受控首轮完成后使用原用户正文及原准入，不再在发送前借客户端文本调用旧模型。

向量调用在请求内选择模型；每条向量单独保留真实空间指纹，查询前检查空间是否一致，关闭新功能也不解除已保存向量的约束。Embedding 配置采用冻结后重建：`POST /api/model-access/v1/embedding-snapshots/freeze` 只创建不可变快照，不改变活动版本；候选构建必须携带冻结快照 ID 与网络模式，并对每个文档重验交互式管理员会话、当前权限、manifest/revision、精确来源许可和目的地版本。索引完成后，`POST /embedding-snapshots/activate` 显式列出知识库和候选索引版本，逐项复核 ready artifact、fingerprint 与 snapshot 绑定，全部通过后才以 CAS 激活。

2026-09-18 已按该路径完成首次切流：冻结快照 `a1bdf5a83214469483db5041080c558a` 成为活动模型版本，activation revision 为 4；`PP`、`pdf`、`policy-v2`、`xlsx` 和“知识库”均已切换到同一新 Embedding 指纹的不可变 Release。候选构建复用发布 OCR，`PP` 与 `policy-v2` 的活动产物含 `published_glm_ocr` 解析结果。启动后 `/healthz` 与 `/readyz` 均通过；新 `xlsx` 产物的 T03 精确检索保持 19 行和 19 个行引用。第一次因连接测试超过 15 分钟有效期而拒绝激活并完整回滚，现由激活服务在最终 CAS 前重新执行固定探针，避免长时间重建使已批准版本误判过期。

GLM OCR 已接回原解析器，通过任务作用域选择发布模型；每次发送校验原文件版本和实际图片/请求体预算，不用 Base64 估算文本 token。首传通过 `/api/chat/attachments/originals` 只保存原件，再以 `/{attachment_ref}/jobs` 启动处理并固定任务网络上下文。worker 从存储读取原件，核对大小和 SHA，逐页重查当前任务、身份和许可；失败保留原件，处理成功沿用同一附件引用。原件许可身份为 `original:<attachment_ref>`，已有文本 manifest hash 保持抽取文本身份。知识库候选构建现使用同一冻结发布中的 OCR 绑定，且 OCR 与 Embedding 分别要求精确用途许可；只有 Embedding 许可不能调用 OCR。文档重排继续通过既有 Reranker 接缝，只调整原证据排序与分数，不采纳供应商返回正文。本地 CrossEncoder 加载禁止下载。

知识库检索后的云端分析使用独立的 `knowledge_analysis` 用途许可。Embedding 许可只允许将该精确文档版本用于向量化，不自动允许把检索出的文本发送给分析模型。测试环境经 Owner 批准后，可先以 `PYTHONPATH=apps/api python scripts/activate_knowledge_analysis_egress.py --actor-id <管理员ID>` 预览，再增加 `--apply` 执行。该工具只把当前有效、指向同一受控目的地的 `document + embedding` 精确版本许可镜像为当前已发布目的地及 revision 的 `knowledge_analysis` 许可；重复运行不会重复创建，所有变更进入网络策略审计，运行时仍会重新校验可读版本链。工具不读取、复制或输出 API Key。

2026-09-21 已为活动发布 `101ef13da0684092ac7970e078338ddd` 的 `glm-current` revision 1 完成首次镜像：53 个当前有效文档版本获得 `knowledge_analysis` 许可，执行后的预览显示待创建 0。服务端现在将来源许可缺失报告为 `KNOWLEDGE_SEMANTIC_SOURCE_EGRESS_DENIED`，不再把它混同为模型供应商不可用。后续新文档或新版本仍须先获得明确的 Embedding 许可，再按同一流程批准分析用途。

## 2026-11-12：最终向量输入预算（源码与样本验证）

IngestionService 在当前冻结模型作用域内获取输入预算，IngestionEvidenceBuilder 在发布前将标题、表头、单元格键与正文一并检查。长表行按完整单元格、长单元格按句子继续拆分，来源身份与分段序号保留；标题本身超限明确失败，不静默删标题或回退模型。当前智谱预算使用 `domain/tokens/embedding_budget.py` 的保守 UTF-8 字节允许量，不是精确 token 计数，可能提前拆块。6 次获准云端边界调用已通过；共享服务未重启、活动 v4 未更新，不能当成完整库向量或页面验收。无需重传原件，但应用新切分仍须候选重建和显式发布；见 [本批证据与剩余项](../reports/2026-11-12-chunking-embedding-budget.md)。没有新增开关或修改模型发布配置。

## 2026-10-27：首次知识库发布候选来源修复

**2026-10-27 首次 KB 发布源码修复：** 正式 ProfileIndex factory 原来要求先有 active Release，与首次发布“先建画像索引、再建 Release”的次序冲突。首次发布现在显式传入已批准画像与待发布 content/hash/空 head 的内部来源绑定；原文当前版本和 Embedding 外发许可仍逐边界验证。现有 active Release 重建逻辑及最终 Release 校验/激活门禁保持不变。复用 `FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE`（当前本机 true），未修改配置；需 API 重启加载，回退候选绑定接线与 factory 修复可恢复旧行为。独立实例现有五个 active KB 的正式只读 `/validate` 已确认物理 artifact 有效，但这不是员工检索/问答验收。修复、回归与正式复测流程见 [KB 首次发布交接](../reports/controlled-autonomy-20261027/kb-handoff.md)。

## 2026-09-17：免费联网搜索运行状态

联网搜索使用本机临时 Chromium 调用 360 公开搜索，不需要搜索 API Key。请求仍从 `/api/chat` 进入，Query Routing 仅在已固定的 `web_search` 会话上下文中生成 `web.search` Goal；Execution 逐次执行网络策略校验，Evidence 保留搜索排名、标题、摘要、公开 HTTPS URL、时间和来源版本，Analysis 只使用排名最高的可用原文摘要，Delivery 输出对应的 `public_web` 引用。

首版不抓取网页正文，统一保留 `PUBLIC_WEB_SNIPPET_ONLY` 限制。前端只在用户点击“打开网页”时打开通过校验的 HTTPS URL。运行依赖已发布的 Bing 搜索连接、`FF_V2_MODEL_ACCESS_V1`、`FF_V2_NETWORK_MODES_V1` 和 `FF_V2_WEB_SEARCH_V1`；任一前提缺失均明确失败，不回退普通模型直答。单点验证记录见 `docs/reports/2026-09-17-web-search-single-point-validation.md`。

**2026-10-27 源码修复（真实验收另行留证）：** `WebSearchPrimary` 的 Analysis 改为 `WebSearchAnswerAnalysis`，用当前会话已发布的 `answer` 用途执行一次有界的相关原文选取，替代固定首条 180 字摘录；原有 ClaimVerifier 逐字核对要点，Delivery 继续使用唯一引用目录。模型不能改写原文、补日期或制造链接。官方来源要求由问题和模型选择共同识别，程序校验所选主机与候选官方域名的边界；官方域名归属和问题相关性仍依赖该次模型判断，不等于已实际读取官网全文。无可靠相关片段时终止为 `WEB_SEARCH_ANSWER_UNCONFIRMED`，不把检索无证据等同于不存在。

接线仅使用现有 `web_search_v1` 开关；没有新增独立能力、来源范围、原文抓取、自动重试或第二次核验模型调用。模型 prompt 绑定当前公开 Evidence 内容哈希与问题，沿 `NetworkPolicyService` 在取凭据前及 HTTP 边界再次核对当前授权和目标。Analysis 时限取已发布 answer 单次预算，不改变运行配置。依赖模型支持结构化输出；缺失或撤权明确失败。API 重启才能加载。回退本次 web 专属策略/适配与 factory 接线可恢复历史路径；关闭现有 `FF_V2_WEB_SEARCH_V1` 则停止联网入口。局部测试、真实验收限制见 [WEB 交接记录](../reports/controlled-autonomy-20261027/web-handoff.md)。

## 2026-09-21：知识问答长耗时与流式反馈修复

知识问答仍按 `Execution -> Evidence -> Analysis -> Delivery` 主链执行。Analysis 先生成候选声明，再由独立验证器逐项作出支持或拒绝决定；为了避免同一份证据随每条声明重复发送，依赖已就绪的一组语义声明会通过现有 `knowledge_verify` 模型用途进行一次有界批量校验，模型必须返回与输入声明一一对应的决定。后端随后逐条复核声明 ID、证据集合、作用域和数字约束，任何缺项、越界或数量不一致都按原规则关闭失败。该优化没有合并候选生成与独立验证，也没有放松证据门槛。

模型结构化输出在完成校验前不能作为答案发给用户。等待期间，已协商 `execution-task-progress.v2` 的请求每 10 秒接收一条不含业务载荷的同阶段保活快照；校验完成后，Delivery 的兼容文本拆成多个保持原文可逆拼接的 `answer_delta` 帧，再发送正式视图、引用和完成事件。这样前端能持续确认任务仍在运行，并在可交付内容形成后立即分段渲染，同时不泄露未验证草稿。

**2026-10-12 交付修复：** `application/delivery/sse.py` 的同一传输出口对全部既有 profile 和持久化回放的正文统一按段落及最多 480 字符分帧，原文可逆拼接、Citation 和 `done` 顺序保持不变。浏览器同一次读取可能包含全部正文和完成事件；前端消费实际增量时让出绘制帧，再消费后续正文或正式视图，后台页和取消不会等候绘制。断开流时沿包装器显式关闭上游生成器。此处不增加事件字段或能力开关；API 重启加载传输修复，前端重新构建部署，回退这两个共享适配点即可恢复原呈现行为。普通无工具聊天可转发模型实时 token；知识/附件仍须完整通过事实核验后才能发正文，不能将分帧呈现解释成提前交付模型草稿。

语义选库只执行一次已授权查询向量计算，并直接消费冻结 ProfileIndex 的 Top-3 排名。原 `knowledge_base_rerank` 聊天模型适配器不再接入在线主链，也不再作为语义选库的模型发布依赖；这消除了没有 Profile 来源谱系授权时的 `source_lineage_unresolved` 终止，并减少一次云端调用。ProfileIndex 查询仍逐项校验请求快照中的 KB、ProfileVersion、ProfileIndexVersion 和统一 Embedding 指纹，不能扩大授权候选集。
**2026-10-12 稳定性诊断补充：** 普通无工具聊天的模型异常（包含部分正文后中断）与用途/出网拒绝沿原安全 `error → done` 分支交付，不再吞错并用普通正文表示服务不可用；服务器记忆因此将失败轮次标为失败并释放 writer，而不会保存 complete 助手消息。正式详细日志与通用流日志共用 skipped-planner 定义，`direct_answer_no_tools` 的占位检索事件不计实际工具/检索调用，真实零命中检索仍计 invoked。无新开关、事件字段或权限变化，重启 API 加载，回退这两个应用模块的小修后重启可恢复旧行为。RAGFlow 固定版本源码、本系统跨库实证与待审核检索优化见 [跨库稳定性溯源报告](../reports/2026-10-12-ragflow-cross-kb-stability-audit.md)。

**2026-10-12 跨库配额补充：** 所有者批准既有 RRF 的空闲预算回填。共同纯函数保留原每库公平首轮、protected 原子与排序；未占满全局预算时，仅从同一次授权候选池按原一基 rank/RRF/tie-break 稳定补齐。空库仍保留选中/尝试/Release 记录，正式选中库运行故障整体拒绝。该修正不增加全文检索、模型或 scope，也不改变 Citation/核验；无新开关，重启 API 加载。回退 RRF 补丁后重启；关闭 Global 开关不能回退共同函数，因为兼容 Evidence 也复用它。参见 [配额决策](../decisions/2026-10-12-cross-kb-unused-quota-backfill.md)。

## 2026-09-22：知识问答 P0 延迟收敛

知识 Analysis 仍通过原五层主链完成一次结构化候选生成，候选继续携带逐声明 Evidence ID、Scope 和发布版本。**2026-11-10 修正：** 新知识问答候选统一进入既有 `semantic_entailment` 核验；撤销仅凭“低风险 + 单条原文逐字匹配”的免语义核验分支，因为逐字匹配不能证明回答主体和问题相关性。确定性证据、数字和作用域检查仍保留；复用现有批量 `knowledge_verify`、预算和失败语义，不新增核验模型。其他能力及旧历史的 `exact_excerpt` 合同不变。原本已走语义核验的 Goal 路径不增加第二遍核验；原免检候选可能增加核验耗时和费用，尚未真实测量。实现与回归见 [检索相关性报告](../reports/2026-11-10-rag-relevance-audit.md)。

多知识库并行检索在一次已发布模型请求作用域内生成显式、不可变的 `RetrievalRequestContext`：规范化 Query 只计算一个 Embedding，并携带真实向量空间指纹下发给各知识库 Hybrid recall。上下文不跨请求、不跨发布版本、不持久化，也不改变各知识库的 Snapshot、IndexVersion、RetrievalProfile 或 ScopeGrant。`FF_V2_GLOBAL_KB_RERANK_V1=true` 且 Profile 为 `global` 时，各库先返回未重排 Top20，再按现有 RRF `k=60` 与证据身份去重，取全局 Top30 执行一次批量 CrossEncoder，之后仍由 Coverage Selector、标识符完整性和表格起始上下文恢复构建 `EvidencePack`。关闭 Flag 或把 Profile 改为 `per_resource` 即恢复旧的逐库重排路径；公开 `retrieve(top_k=...)` 实验接口不变。正式质量指标和 P50/P95 仍需充分样本；本地直接实施与一次诊断样本不构成这些统计结论。

公司/主题介绍类问题在 Query Routing 已确定为知识问答、没有附件且资源选择仍为自动或全部已授权时，直接生成同一份受治理 RoutePlan，不再为已经确定的顶层目标额外调用语义路由模型。显式选择“企业知识”也适用该路径；授权、知识库选择、Execution、Evidence、Analysis 和 Delivery 仍逐层执行。介绍类 Analysis 使用有界概览配置：最多生成 3 条高层描述、优先引用最少充分证据，未被明确询问时不主动扩写日期、金额、产能和比例，模型最大输出预算为 1536 token。后端仍逐声明执行证据、数字、作用域和语义核验，不能因概览配置或逐字摘录跳过主体与问题相关性检查。

2026-09-22 使用活动发布和真实知识库对“介绍一下东华能源”完成端到端验证。相较同一成功基线，Query Routing 从约 15.4 秒降至约 2.8 秒，Analysis 从约 45.4 秒降至约 26.8 秒，总耗时从约 68.7 秒降至约 50.8 秒；本次请求的 Embedding 统计为计算 1 次、命中复用 3 次、唯一键 1 个。等待 Analysis 时继续每 10 秒发送不含业务内容的进度事件；只有通过验证的 Delivery 文本才发送 `answer_delta`，因此不会把模型草稿作为流式答案泄露给前端。

当前剩余瓶颈是 Retrieval：三个已选知识库分别调用本地 CrossEncoder，并在每个知识库内分批执行，合计约 20–21 秒。将批大小由 16 提高到 32 的真实实验反而使 Retrieval 上升到约 23 秒，已恢复为 16。下一步只能在独立实验 Profile 中验证“合并候选后执行一次全局重排”，并在重排后继续执行 Coverage Selector、来源多样性和每库覆盖约束；达到冻结评测阈值前不得替换生产 Profile。

## 2026-09-23：请求级多库检索接线

正式 Fixed E0 路径在本地将 `FF_V2_SKILL_MULTI_KB_RETRIEVAL_V1` 设为 `true`，2–3 个已选知识库编译为一个封存的 `knowledge_search` 请求级节点；安全示例仍默认为 `false`。节点精确绑定 `KnowledgeSkillScopeV1` 中的来源、知识库和已发布版本。关闭接线开关即可恢复逐库节点；另由既有 `FF_V2_GLOBAL_KB_RERANK_V1` 与 `RetrievalProfile.rerank_strategy` 控制全局或逐库重排。

全局策略复用既有每库 Hybrid 原始召回、RRF `k=60`、去重、一次批量 CrossEncoder 和 CoverageSelector。请求内只准备一个 Query Embedding；Evidence 只跳过重复融合，继续来源/版本验证、准入、充分性和 Citation 治理。任一已选库失败或 Release 不匹配时整体拒绝，不产生部分回答。Trace 继续分别记录请求 Embedding、每库检索、全局重排队列/推理与 RRF/去重/Coverage。2026-09-23 的一次真实提问仅用于分段诊断，不构成 P95 或质量统计。先前为正式 A/B 引入的私有候选记录与读取接口已移除，不影响普通查询/Span/审计日志。

### 2026-09-24 多主题已收录资料清单

对明确的“在 A、B 和 C 方面有哪些已收录资料”问句，Query Routing 在原
`knowledge.question_answer` Goal 的 AnalysisDirective 中保留有序主题。
Execution 仍只有原受授权知识检索，不按主题重复检索。Analysis 从已治理
Evidence 为每份相关文档生成带主题 ID 的候选 Claim，逐项语义核验；核验后
无证据的主题显式列为限制。Delivery 按主题生成独立段落，并从同一
Citation catalog / 服务端 lineage 呈现文件名、版本、位置；不把这些
locator 复制进 Claim，也不为目录型结果再重复拼一个总摘要。普通知识问答
及现有多 KB Global Rerank 路径保持不变。详见
`docs/decisions/2026-09-24-knowledge-inventory-facet-answer.md`。

### 2026-09-24 多目标 P3a 候选合同（未接入运行）

新增严格 `understanding-candidate.v2` 纯候选 DTO 与可显式选择的 v2 提示词/解析适配，保留目标实例、主题对象、逐目标条件候选、未注册需求和语义依赖；服务器校验原文区间/hash、需求覆盖、8/10 实例与 32/33 边界。它不签发 ScopeGrant、不编译 ExecutionPlan、不访问来源。普通 `/api/chat` 容器继续默认构造 v1 适配，正式 RoutePlan/GoalExecutionResolution 未切到 v2，也没有运行开关或流量变化。逐目标确定性槽位、实例级授权、受控结果绑定和逐目标交付仍属 P4～P6；不能把本节描述为在线多目标可执行能力。进度与红灯见 [执行计划](../plans/2026-09-24-multi-goal-routing-execution-plan.md)。

### 2026-09-24 多目标 P3b／P4a 内部防串槽（未接入运行）

`DeterministicResolver.resolve_goals` 只消费 `understanding-candidate.v2` 与冻结的 `ContextPacket.effective_query`；逐项复核需求区间/hash/覆盖后，按 Goal 原文区间解析业务编号和时间，保留未知需求为非执行项。宽泛区间同时包含多个订单号时标记歧义与缺参，不能使用请求级第一个编号。模型的改写查询、槽位候选和“最新版本”自称不产生权威值；无目录版本依据时保持澄清缺项。旧 v1 `resolve` 不变。

现有 `_taxonomy_candidate` 会按类型去重并把整句复制给每个 Goal，因此明确拒绝 v2 输入。v3 RoutePlan/逐实例 ScopeGrant 尚未接线时，即使将 v2 理解器显式注入当前路由服务，也只返回 `MULTI_GOAL_ROUTE_PLAN_UNAVAILABLE`，不创建 Grant 或执行节点。正式聊天容器仍用 v1；没有新开关、Release/Scope/Citation 行为变化。实例级授权、共享条件来源、澄清续接和下游逐目标交付仍待后续阶段。

### 2026-09-24 多目标 P4b 授权合同隔离（未签发）

内部 `ResolvedGoalsV1` 对候选 Goal 逐实例、逐顺序校验解析结果，并只读汇总缺项；重叠需求片段在共享条件来源未受控前直接拒绝，原文“最新”不因模型漏报而丢失版本依据澄清。新增 `authorized-scope-grant.v3` 合同包含请求级 QueryEnvelope hash、Release、Goal Registry 版本和每实例授权子集；子集不得超过请求上界，任一权限拒绝不能与其他 Goal 的可执行授权混合。重试逐实例只能收窄。

v3 目前**没有授权签发器**，其 RoutePlan/Execution 引用主动报不可用，旧 RoutePlan 校验器显式拒绝 v3；v1/v2 Grant、正式聊天与 SSE 均不变。旧 `PendingRouteState` 只存未解决 Goal 类型，不足以区分同类型多个实例，不能当作 v2 澄清状态直接复用。后续须先完成实例级授权与持久化/续接重新验证，再接正式编译；没有新增开关或流量切换。

### 2026-09-24 多目标 P4c 实例签发与澄清快照（未接入运行）

内部授权服务读取一次现有 ACL 注册表快照，以同一快照计算请求级上界和每个 Goal 实例的子 Grant；授权前再次校验需求原文区间/hash/覆盖/不重叠。只要一个 Goal 无权，v3 请求 Grant 整体拒绝且不携带任何可用范围。同类型不同对象各自持有实体子集；多源版本不能闭合时安全失败。v3 仍不能转换成旧 RoutePlan/Execution 引用，正式聊天不调用该入口。

澄清状态在原 SQLite JSON 存储中增加 `pending-route-state.v2` 分支：逐实例缺项/依赖与当前授权/Release/版本身份分离保存，令牌只保存摘要，仍受 actor/session、TTL 和 CAS 控制。旧 v1 澄清服务遇 v2 显式拒绝且不关闭快照，避免按 Goal 类型误续接。v2 的真正续接、重新授权及只更新受影响目标尚未实现；记录 Grant hash 不等于验证 Grant。这批不加新开关、不迁移数据库、不改 SSE、Coverage/Citation 或任何在线流量。

### 2026-09-24 多目标 P4d 内部澄清续接（未接入聊天）

原澄清服务现有显式 v2 内部入口：打开逐 Goal 快照；凭同一 actor/session/令牌读取；用新 QueryEnvelope 与完整重新解析的候选按稳定 candidate ID/ordinal、Goal 类型、依赖及不可执行需求集合对齐旧快照。安全快照仅保存不可执行需求的 ID、位置、片段 hash、原因和依赖，不存原文；追问不能把它们静默删掉。只允许缺参目标及其下游依赖改变；独立目标的原文片段 hash、缺项、槽位及状态须保持不变。每次推进调用现有授权服务，以当前快照重新签发实例级 Grant；一项拒绝即关闭整条待续接链。Release、配置/注册表/业务模型/来源/数据版本、身份/角色/授权修订、请求资源及 TTL 不一致时拒绝；仍缺参时产生新状态修订和令牌，全部补齐则关闭状态。旧 v1 入口仍主动拒绝 v2。此服务不持有查询原文或完成结果，也不调用 Execution；正式 RoutePlanV3/聊天未接线，不能将上述内部测试视为在线能力。

### 2026-09-24 多目标 P4e 文件范围防串用（未接入聊天）

实例级授权签发器在授权查询前检查请求级显式资源：若多个知识/文件查询 Goal 共同面对文档/附件选择或多 KB 选择，而没有逐目标受控绑定，则拒绝 `PER_GOAL_RESOURCE_BINDING_UNAVAILABLE`，不把资源并集复制给每个 Goal。单一选定 KB 可共同使用；一个文件目标与独立业务分析目标不会共享文档授权。客户、日期、订单继续只由各目标原文区间解析；“旧版”“2023版”等文件版本要求在权威目录无法确定时各自保留 `version_basis` 澄清缺项。此改动只是内部安全门禁，尚未解决显式共享条件、文件身份/版本绑定或正式多目标执行。

### 2026-09-24 多目标 P4f 共享时间原文来源（未接入聊天）

v2 理解候选可建议一项显式共同时间：原文时间片段、作用范围、目标候选 ID。服务端重新核验 Query 区间/hash、明确共享措辞、范围内全部 Goal 与未映射需求，再从原文片段调用现有确定性时间解析器；模型给出的时间值不构成绑定。局部冲突只令对应 Goal 缺 `time_scope` 并澄清，其他独立 Goal 不继承；来源 hash 在逐实例澄清状态中保留以防续接时静默替换。此版不共享实体、订单或文件版本，不解除多 KB/文件的逐目标身份门禁。普通聊天仍走 v1，RoutePlanV3/Execution 未接线，无新开关、SSE 或流量变化。

### 2026-09-24 多目标 P4h 活跃文档身份精确匹配（未接入聊天）

现有受授权 KB 快照增加显式可选的文档身份投影：一次受 Grant 限定的 KB 读取，只取活跃 Release 已启用清单；若 Grant 含文档 ID，则只投影交集。默认调用仍不携带文档名称。Query Routing 内部匹配器重验 Goal 原文片段，只用各 Goal 局部原文与投影中的完整文件名做大小写敏感的字面匹配，并实时检查文档仍可用；唯一匹配产生无文件名的 KB/Release/document/revision/hash 身份候选，其他情况记 `document_identity` 缺项，不跨 Goal 借用。此候选不赋权、不补 `version_basis`，目前没有进入逐实例 ScopeGrant、正式 RoutePlanV3 或聊天流量；旧多资源安全拒绝不变，仍需后续接线与版本校验。

### 2026-09-24 多目标 P4i 文档身份逐实例授权（未接入聊天）

新增显式内部签发入口，沿用原实例级 ACL 快照和请求上界计算；只有请求已完全授权且上界同时包含 KB/文档 ID，才按同一上界 Grant 读取活跃 Release 并执行 P4h 局部精确匹配。每个知识 Goal 的子 Grant 只保留匹配文档所属 KB、文档 ID 和同时覆盖两者的已授权来源；其他独立业务 Goal 不借文档范围。权限拒绝使全请求 denied，文档身份缺项仅给安全的目标 ID 供后续澄清，快照/Grant/Release 不一致时安全拒绝。返回对象保留请求上界 Grant hash、KB 快照 hash 及逐 Goal revision/Release/content hash，但 v3 Grant 仍不能生成旧 RoutePlan/Execution 引用。旧实例签发入口和普通聊天不调用该新入口，附件或宽 KB 授权也未获得放行；无新开关、SSE 或流量变化。

### 2026-09-24 多目标 P4j 内部 RoutePlanV3 验真（未接入聊天）

版本化路由合同现可保存逐目标需求片段、对象、输出意图与不可执行要求。应用层显式验真器在同一请求的 QueryEnvelope/ContextPacket、逐 Goal 解析、正式 ID 映射和 v3 Grant 之间复核原文覆盖、需求数/顺序、目标类型/依赖、确定性槽位、actor/权限修订、Release/配置版本及实例级资源。文档 Goal 还需 P4i 签发回执；旧领域验证器与执行器不接受 v3。该回执的 KB Release 与请求运行快照 Release 是不同层级标识，不会互相强行相等。当前没有正式路由服务或执行器接线，也没有新开关、SSE 或流量切换。

### 2026-09-24 多目标 P4k RoutePlanService 内部 v3 组装（未接入聊天）

唯一既有路由服务增加显式 `compose_v3`：从逐 Goal 解析结果、同请求实例 Grant、GoalRegistry 和可选文档签发回执组装一个 RoutePlanV3，随后执行 P4j 来源验真。10 个同类型文档目标及一个对前序目标的语义依赖不会按类型去重；不可执行要求保留为非执行项。缺参、未证实约束、未映射依赖或不一致交付意图直接拒绝，不借用其他目标条件。当前 `plan()` 没有调用它，默认聊天、旧路由/执行器、开关及 SSE 均未改变。

### 2026-09-24 多目标 P4l 内部澄清状态接线（未接入聊天）

已有逐 Goal PendingRouteState 负责初次缺参时的安全状态与令牌。状态模型现验证依赖闭包，防止依赖未完成的目标伪装就绪；现有路由服务的显式 `compose_v3(pending=...)` 可把同次状态和 Grant 绑定成 `clarify` RoutePlanV3，显示独立就绪目标与被前序缺参阻塞的目标，但不调用任何工具。验真器核对 actor/session、原请求、Grant/Release/版本、状态 ID/目标和未映射需求集合、缺项与令牌 hash。旧执行器继续拒绝 v3；第二次及以后澄清修订、多文档澄清、未映射前置依赖与真实部分执行尚未完成，不能把本批理解成在线部分执行能力。

### 2026-09-24 多目标 P4m 内部澄清修订接线（未接入聊天）

当现有 `advance_goals()` 产出重新签发的 Grant，内部 `compose_v3` 可携带前一份受信 v2 PendingRouteState：若还有缺项，绑定新状态/令牌生成下一版 `clarify`；若全部补齐，生成下一版 `proceed`。两个分支均保持原 RoutePlan/Goal/Requirement 身份，写入前一版计划、状态和因果 Trace；验真器拒绝跨 actor/session、权限修订、Release/版本、来源目标集合或依赖关系的替换。此处仅形成可验真的路由投影，`plan()`、Execution、聊天、结果复用和流量均未接线；旧 v1/v2 路由与澄清路径仍可用。

### 2026-09-24 多目标 P4n 续接 transition 一致性（未接入聊天）

后续修订的内部 `compose_v3` 现在还要求传入同次 `advance_goals()` 返回的 transition，核对其 Grant、pending 与逐 Goal 状态。验真器使用当前候选和稳定 Requirement ID 重算状态；全目标补齐才允许无 pending 的内部 `proceed`。这样不能把旧状态、新 Grant 和另一轮的 Goal 状态拼成路由。初次 `compose_v3` 保持兼容，正式聊天/Execution、开关及流量仍未改变。

### 2026-09-24 多目标 P4o/P4p 文档身份澄清门禁（已批准，部分实施）

多文档身份零匹配或多匹配时，P4p 先在同一个注册表快照完成所有 Goal 的局部 ACL；任一拒绝立即整请求 denied，不读取文档快照，也不提示缺身份。全部通过后才读取受授权活跃 Release 并检查快照与请求上界 Grant/文档身份的一致性。匹配仍不唯一则返回安全 candidate ID 与不可执行证明（actor/session、请求/Grant/Release/快照 hash、缺项 Goal ID），不含文档标题或文档 ID，不签完整 v3 实例 Grant。现有 `open_goals()` 和 v3 RoutePlan 尚未消费该证明，因此当前行为仍是安全拒绝；版本化 pending、单 Goal 追问及续接为下一批。聊天、旧澄清、Execution 与流量无变化。

### 2026-09-24 多目标 P4q 文档身份内部待澄清状态（未接入聊天）

新的显式 `open_document_identity_goals()` 在同一调用内执行 P4p 授权，生成 `pending-route-state.v3`；它复用原 SQLite 行/actor-session/TTL/CAS，不复制目录正文或持久化令牌。状态只保存原请求范围、版本/身份、非执行授权上界引用和证明/快照摘要，不持有完整逐实例 Grant。多个目标同时缺文档身份时按原需求 ordinal 只针对第一项提问“请明确第 N 项所指的文档完整名称。”；其余目标状态仍保留，不能套用该回答。旧 v1/v2 续接明确拒绝 v3。当前只实现安全打开与存储，尚无 v3 回复处理、RoutePlan 澄清投影或线上接线，因此用户暂时看不到这条提问。

### 2026-09-24 多目标 P4r 文档身份状态只读续接（未接入聊天）

同一澄清服务现可凭 actor/session/状态 ID/令牌只读取回 v3，核对 Release、配置/注册表/数据版本、角色/授权修订、原请求资源选择及上界有效期。读取不续命、不改状态、不处理用户回答，更不签完整实例 Grant。旧 v2 续接仍只接 v2；两者复用版本与范围校验，避免两套安全规则分叉。后续真正处理答案时必须重新授权、限制在原资源范围、只更新已锁定 Goal；若多项连续追问，还需保存且逐轮复核已验证文档身份。此批无线上行为或流量变化。

### 2026-09-24 多目标 P4s 单目标答复精确匹配（仍未接入聊天）

已增加纯函数匹配器，供后续**重新授权并读取当前活跃 Release 投影后**调用。它先验证原始需求片段，再只处理指定的一个知识目标；用户答复除首尾空白外必须与完整文档名称严格相等，且唯一命中、实时可用。返回的是不含标题/正文的非授权身份候选，零项或多项继续缺身份。当前没有从 v3 状态到授权目录的接线，也没有跨轮受控身份存储、CAS 推进、RoutePlan 或聊天调用；纯匹配结果绝不能当作 ScopeGrant 或执行许可。旧 v3 状态格式未改，现有流量不受影响。

### 2026-09-24 多目标 P4t 受授权回复预检（仍未接入聊天）

现有 `AuthorizedScopeService` 新增显式内部预检入口，与旧实例签发共用请求上界、全部局部 ACL 和受限活跃 Release 快照核对；权限拒绝时目录不会被读取。仅对原始目标中确实缺文档身份的一项运行完整名称匹配，匹配结果还须落入该 Goal 的 KB/文档/来源局部授权范围。返回的是本次授权的非执行预检引用，不是完整实例 Grant。它尚未读取旧 v3 待澄清状态或证明新范围是旧授权上界的子集，更不会写 CAS、形成 RoutePlan 或进入聊天。旧 v3 缺少可逐轮复核的资源/文档身份摘要，后续需要显式版本化状态合同；流量保持不变。

### 2026-09-24 多目标 P4u 授权范围封印（仅内部合同）

新 `AuthorizationScopeSealV1` 可由原请求完整的旧版 ScopeGrant 生成，只保留该 Grant ref 和稳定身份/授权集合的整体摘要，不存资源 ID 清单。后续新的完整 Grant 必须在原上界有效期内重新签发且范围完全相同；任何扩大、收窄、角色/版本或策略变化都安全终止。这是只读比较能力，没有持久化到 v3，也未连接回复预检或聊天。v4 状态与已确认文档摘要合同已获批准并部分实施，实际逐轮回复仍未接线；现有线上路径无变化。

### 2026-09-24 多目标 P4v v4 文档状态合同（未接入聊天）

所有者批准后，新增 opt-in 的 v2 文档缺项证明：在同次全部 ACL 与受限活跃 Release 快照中，保存原请求授权封印和已唯一匹配 Goal 的受控身份摘要。新 v4 待澄清状态强制封印与原上界 ref 一致，初始已匹配的知识 Goal 都有摘要，缺身份的提问目标没有摘要；摘要里的 KB、文档、Release 和 revision ID 都是域分隔 hash，不额外存标题、正文或原始 ID。SQLite 可精确读取 v4，旧 v3 保持原读取行为且不得直接升级。P4w 起澄清服务新增显式 `open_document_identity_goals_v4()`：与旧 v3 入口共用同一创建流程，但取 v2 授权证明并持久化封印和初始身份摘要。权限拒绝先于目录读取，也不会创建 pending；旧入口仍创建 v3。P4x 起另有显式 `resume_document_identity_v4_with_token()`，仅从原存储按 actor/session、令牌、身份与运行版本、原请求资源选择及上界期限只读恢复 v4；旧 v3 续接仍不接受 v4。此读取不查询当前 ACL/目录、不比较封印与新 Grant、不复核已确认文档身份，也不处理答复或推进状态；存储自身可在 TTL 到期时标记 expired。回复的逐轮重授权/Release 复核、封印比较、CAS、RoutePlan 和聊天接线仍未实现。旧 v3 的请求资源选择中已有客户端所选文档 ID，本批没有更改该字段或对外暴露新状态。

P4y 另提供 `AuthorizedScopeService.revalidate_goal_document_state_v4()` 显式内部复核：输入必须是与旧 V4 hash/Goal 身份一致的受信原请求上下文；在同一现有授权核心中新取 ACL 快照，先通过完整上界和所有逐 Goal 局部权限，再用旧封印要求新上界完全同范围，最后从新 Grant 约束的活跃 Release 目录逐条核对所有已确认文档的身份 hash、局部来源权限和实时可用性。权限或封印失败不读目录，文档变化不产出回执。返回仅含状态 hash、新上界 ref、目录快照 hash 和已复核 Goal ID 的内部非执行回执。本方法没有读取 P4x 令牌，也没有取得受限原请求重放或处理用户回复；当前聊天/RoutePlan/Execution 仍不调用它，不能将其通过视作可推进 V4 或签发实例 Grant。后续接线必须同时校验当前追问身份、受信原请求上下文和状态修订，失败关闭。

P4z 另有内部 `RouteClarificationService.preflight_document_identity_v4_with_token()`：先用当前追问的 actor/session、令牌、身份/版本、原资源和期限从 SQLite 恢复精确 V4，要求新旧 request ID 不同，再将同一状态与传入的原请求上下文交给 P4y，以当前 ACL/活跃 Release 复核已确认文档。只返回非执行回执；不匹配回复、不写 CAS、不签实例 Grant，也不接聊天。此组合**未取得可信原请求上下文**：现有受限重放保存可选 QueryEnvelope/理解候选和 ContextPacket 引用，不保存完整 ContextPacket/逐 Goal 解析结果，其读取还是审计用途。调用方若提交伪造原上下文，此接口无法独立证明来源，故没有正式运行入口；来源闭包、CAS 和回复处理均是后续门禁。

P4aa 对可信原上下文来源做只读审计：请求内 ArtifactResolver 仅内存保存且重启即失，普通会话库只有消息，Restricted Replay 可选且只供管理审计。这些都不能直接支持跨请求 V4。ADR/API 现列出**待所有者审核**的最小方案：现有待澄清状态旁同事务保存短期 AES-GCM 加密原路由上下文侧记录，最多保留到初始 pending 到期；先验当前令牌、actor/session、版本与授权上界，再以原请求/RoutePlan/QueryEnvelope hash/授权封印精确读回；仍须重新做当前 ACL/活跃 Release 复核。该提案尚无运行代码、迁移、密钥或开关，当前系统行为未变；不得把现有 Replay 审计权限转作在线续接权限。

P4aa 已于 2026-09-25 获批并实现为显式内部入口：`open_document_identity_goals_v4(capture_original_context=True)` 与加密侧记录同事务写入，`preflight_document_identity_v4_from_store()` 令牌校验后审计读取最小投影并复用授权服务复核。旧 V4 无侧记录不迁移；未配置 `ROUTE_CONTINUATION_ENCRYPTION_KEY`（base64 编码 32 字节）时不创建该状态。数据库需升级至 Alembic `20260925_0051` 才能使用侧记录；到期清理提供幂等 `purge_expired_original_contexts(now=...)`，部署须安排调用。现无普通聊天入口、运行开关、真实数据库升级或定时清理部署，默认行为保持不变；不可把内部预检当执行许可。多个知识目标带会话附件仍整体拒绝并要求拆问，版本依据不足仍澄清。

P4ab 的 `preflight_document_identity_reply_v4_from_store()` 只验证当前令牌、原上下文、当前 ACL/Release、旧已确认身份与锁定目标的精确回复，不写 CAS。返回旧请求绑定的非执行上界/匹配回执，不能用于当前追问 request ID 的 RoutePlan 或工具调用。当前尚缺经所有者审核的“原语义上下文 → 新请求授权/RoutePlan”版本化 lineage 合同；获批前保持内部预检和原聊天行为，不启用续接执行。

P4ac 该续接身份合同已获所有者批准并实现为显式内部路径：`authorize_goal_document_continuation_v1()` 用当前请求重新授权（旧语义只作经 hash 验真的来源），`RoutePlanService.compose_continuation_v4()` 产出带旧请求/旧 ContextPacket/旧 pending/new Grant hash 的 v4 计划，`advance_document_identity_v4_from_store()` 在最后一轮先验证计划再 CAS 关闭；多轮时每轮重新验全部已确认摘要并只推进一个锁定目标。旧 Grant 不用于新请求，旧执行器/普通聊天也不会自动接受 v4。没有真实 DB 迁移、运行开关及正式接线；本批定向测试仅证明内部合同和状态，不代表在线多目标能力。

### 2026-09-25 多目标 P3/P4 默认关闭的聊天接线

后续所有者批准 P3 候选入口及 P4 文档身份澄清接线，不批准 P5 或流量切换。新 `FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1` 在根 `.env` 为 `false`；开启且前置开关齐全时，现有 GoalRoutingService 以 v2 提示词取得一次候选，在原 ContextPacket 上逐 Goal 确定性解析，不让旧分类回退压平目标。RoutePlanService 在同一现有授权核心中取得请求上界/逐实例 Grant，运行时资源授权裁决仍施加于上界且仅许收窄；多文档缺身份才在原 PendingStore 中同事务保存 V4 与加密原语义，并经现有聊天 SSE 澄清事件询问一个 Goal。追问先验令牌和当前身份，再逐轮重新授权及核对活跃 Release；完整授权最终只得到内部 v3/v4 RoutePlan，明确返回 `MULTI_GOAL_EXECUTION_NOT_ENABLED`，绝不传给旧执行器。非文档缺项尚无通用续接；多知识 Goal 带会话附件整体拒绝。关闭开关恢复旧 v1 路由，新问题会安全关闭仍打开的 V4。到期密文物理清理已接入开关开启的 API 后台工作器（每 60 秒），但真实数据库 0051 升级和独立密钥尚未部署，开关仍关闭；没有真实模型/在线性能/质量结论。

新开关开启时，请求级会话附件、历史分析引用及 web-search 方法在逐 Goal 绑定合同缺失前整体安全拒绝，防止旧单目标捷径吞掉其它目的；关闭开关时这些旧路径不变。该保守限制须在 P3/P4/P5 后续审核中单列，不可默认为已支持的多目标场景。

### 2026-09-28 多目标 P5 内部执行骨架（未接正式聊天）

**本日后续功能接线修正：** 普通多目标缺项已接入原 RoutePlan/PendingStore 澄清入口：按顺序一次询问一个 Goal，用户回复只补当前目标，逐轮重新授权；不重新运行理解模型，不将另一个目标的年份或编号拿来补空。已知文档身份下的“最新版本”缺证据会明确追问，不猜版本。短期上下文沿用原加密侧表和审计，新的问题会关闭旧 V2/V4 状态并清理密文。没有新增 SSE 或前端协议。根开关仍关闭；正式多目标执行、逐目标交付与“文档身份和其他缺项混合”的续接仍待接线，不能直接启用后声称可问答。按所有者最新要求，先补功能并做小样本对话排错，不等待 Gold 或 A/B，不新增对比实验文件。

`MultiGoalExecutionPlanCompiler` 在已验证的 v3 RoutePlan/实例 Grant 上逐 Goal 编译，每个可执行 Goal 对应一个既有 `ExecutionNode` 和 hash 封印的精确节点授权；未注册工具、待澄清、受阻及仅 Analysis/Delivery 的目标保留为非执行状态。编译器直接消费已注册 Goal 工具适配器，不能从客户端能力名称制造工具。一次请求只给整个 DAG 一个调用次数与耗时预算。`PlanExecutor.execute_goals` 在 `FF_V2_MULTI_GOAL_EXECUTION_V1` 关闭时拒绝新模式；开启后仍复用原 `_run_scheduler`，执行前核对逐节点授权、有效期与来源/实体/KB/文档/附件范围。成功前序结果只在同请求内封印并经身份、Release、Grant、输出类型和到期校验后传给声明过的依赖工具；普通失败或节点级拒权阻断依赖，独立目标可继续并以 partial 批次进入 Evidence；请求级身份、Grant、来源或绑定失效仍整体 fail-closed。旧 V1/V2 执行入口、SSE 和前端均未改。

根 `.env` 中 `FF_V2_MULTI_GOAL_EXECUTION_V1=false`，`.env.example` 与两个 YAML 镜像均为安全关闭；此开关要求路由入口与目标能力解析前置开关，并需重启 API 生效。关闭并重启可回滚此内部模式。当前容器没有注册真实 v3 Goal 工具适配器，RoutePlanService 对完整多目标计划仍返回 `MULTI_GOAL_EXECUTION_NOT_ENABLED`；P4/真实适配/Evidence→Analysis→Delivery 的逐目标闭环未过门禁。10 Goal 的 fake 编排测试不能当作真实业务可用或默认流量批准。

### 2026-09-28 混合澄清修复与获批执行续接（最新状态）

文档名和年份同时缺失时，现在先完成原文档身份澄清，再转到现有普通缺项路径。内部 `goal-slot-routing-context.v2` 保留原范围封印、全部已确认文档身份摘要和原逐目标授权上界；补年份仍重新授权并核对 Release/文档版本，不能用旧 Grant 或把年份当文件名。该路径经过正式 RoutePlan 澄清入口的本地定向检查。

Execution 新增短期 `goal-continuation-checkpoint.v1`：原类型化结果、节点范围和语义摘要采用 AES-GCM 保存，路由不持有正文。每次续接用新 Grant 与当前来源版本复核，随后仍由同一个 PlanExecutor 调度；已完成节点不再次调用工具，当前结果回执通过 batch v2 关联原 request/result/Grant hash。失效结果明确失败、依赖受阻；不自动重跑。现有 Evidence、Analysis、Coverage 和 Citation 仍须独立验真，不能把该内部 batch 直接显示成答案。

部署前需先迁移至 `20260928_0052`，密钥沿用 `ROUTE_CONTINUATION_ENCRYPTION_KEY`，同链密文总上限 2 MiB。终态/新问题替换清除同链执行密文，正常澄清修订保留；60 秒过期清理在开关关闭后仍运行，不需要解密密钥，也不删除审计。真实数据库尚未执行该迁移、未重启 API。两个多目标开关仍为 false；关闭执行开关是行为回退，不是删除数据表。

### 2026-09-28 P4→P5 正式交接后的当前边界

开启两个既有多目标开关时，正式聊天接收 `RoutePlanningResult.multi_goal_handoff`，保留 v3/v4 与当前逐实例 Grant，进入原 CurrentOrchestrationRuntime 的 Goal 方法，再用原编译器及同一个 PlanExecutor scheduler。已发布的真实知识 Goal 适配器复用既有检索实现；每节点只访问自己的 KB/文档，召回及重排之前保留文档过滤、实时授权和 Release/membership 检查。未发布的其它能力保留 unavailable，不进入旧单 target 兼容路径。

缺项时独立可执行目标先执行并加密保存完成结果，再返回原澄清问题。Routing 只传 checkpoint ID；最终澄清成功时仅延后执行密文的清理，仍删除路由上下文。新 Grant 与当前来源版本通过后，执行器复用完成记录，只调用新就绪节点；终态/取消清理执行密文，交接异常关闭 pending。报告目标不调用 report_generate，留待已核验 Analysis 和 Delivery。

**尚不能宣称完整问答跑通**：P6 的具体能力与逐目标 Evidence/Analysis/Delivery 没有接入。完整执行后聊天暂返回 `MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY`，不显示原始正文或生成引用；这段显式保护是 P6 的接线点，不是第二套回答器。接下来直接做 P6 能力与交付，不再重复 P4/P5 骨架工作。

当前 `FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1=false`、`FF_V2_MULTI_GOAL_EXECUTION_V1=false`；本批没有启用、真实 DB 迁移或重启。重启前须迁移至 0052；启用需独立续接密钥和现有前置开关。关闭执行开关并重启恢复 P4 的澄清/执行阻断，两个开关都关闭恢复旧入口；短期密文仍按保留期清理，不删除审计/回滚脚本。无新公开 SSE 字段、实验文件或在线性能结论。

### 2026-09-28 P5 失败与异步有效期补齐

多目标执行现在区分三类终止原因：工具自身超时只让该目标失败并阻断依赖，其他独立目标继续；共享预算耗尽返回执行失败/请求截止时间取消，不误报权限拒绝；真正权限拒绝仍整体终止且不释放兄弟目标结果。旧 V1/V2 路径的行为保持原样。

等待请求锁、绑定当前来源、执行以及保存续接结果均可能跨过授权期限。当前运行时在这些边界重新检查取消和逐节点授权期限；同请求幂等回执也须通过检查，异常时撤销回执并沿用终态密文清理。此修复不增加检索缓存、隐式重试或第二套记忆，不代替 P6 的 Evidence/Analysis/Delivery。

### 2026-09-28 P6 启动：审计完成，具体 Evidence 合同待审

已确认正式 Goal 工具集合只发布知识片段检索；普通用户目录、知识库全文、制度比较、订单/产品导出与通用报告尚不能因为旧模块存在就进入多目标执行。现有管理目录含待激活资料，全文工具仅授权会话附件，ReportGenerateTool 则拒绝未核验快照。

P6 第一断点是 Execution→Evidence：原 EvidenceAssembler 接受旧封印批次，不能直接把 Goal batch 或 v3 Grant 当成旧批次/授权；后续 Delivery v1/v2 也只接受单份已核验分析。最小逐目标输入/来源证明、证据归属、续接与失败规则已作为待审提案写入原多目标 API 契约和 ADR，尚未改运行 DTO 或解除 `MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY`。46 项现有相邻合同检查通过，不表示 P6 功能已完成。开关、部署和用户流量均未改变。

### P6 后续收敛批次：旧公共接口不变

新增的 `EvidenceAssembler.ingest_goal_documents` 只处理 Goal 文档候选，不替换旧 ingest。它接收原 Goal batch v1、编译和 v3 Grant，以及真实知识适配器现成的请求绑定 scopes；校验身份/范围/版本后复用原 normalizer 的文档内容映射。原 pack 和新入站共享同一 snapshot lineage 检查。输出是 `goal-document-processing.v1` 待准入数据，不是已治理 Evidence，不能据此显示事实或引用。

本批尚未接正式聊天，旧 Evidence/Analysis/Delivery 公共类型及 SSE 没有变化；新入口缺少跨轮原结果证明时明确拒绝 batch v2，不降级。下一段仍需准入、coverage/sufficiency、Citation 和逐目标下游接线。两个多目标开关仍 false，不需为本次内部规范化另加策略；无真实数据库迁移、重启或流量变化。

### P6 续接候选来源证明（第二批）

现有执行 outcome 现在把本次绑定的知识 scopes、已审计读取的原 checkpoint 一起交给内部调用方。终态仍删除密文；下游不能再打开旧会话记录取正文。请求幂等回执沿用既有容量/TTL/release，重试返回新读取的 scopes，无新缓存或会话机制。

新 Evidence 入站收到 batch v2 时，要求当前原版本执行上下文、服务器链身份及原 checkpoint，复用原续接判定核对回执创建时的完整结果与当前授权/版本有效性。候选保留原结果引用，过期/篡改/串会话整体拒绝，失效目标不借兄弟事实，非知识续接缺专用证明仍不支持。没有增加检索、模型或存储调用。

这只把“跨轮知识结果→待准入文档候选”接通到内部验证，未完成完整证据准入/充分性、目标化 Analysis/Delivery。正式聊天仍受 `MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY` 保护；两个开关维持 false，不自动重启、迁移或切流。

### P6 限制与 Coverage 的复用边界（第三批）

新候选现在保留执行结果的 limitation_codes，跨轮结果也一样，不能在规范化时丢掉来源受限/时效未知。旧 Coverage 在先完成要求、证据种类与对象匹配后，调用共享 `coverage_from_admitted_ids` 计算五种覆盖状态及原封印；它只计数，不能验证授权、来源或语义，也不能把 raw candidates 变成已准入证据。去重和准入必须在调用前完成。

当前 Goal 结果还没有现有准入必需的完整 runtime/policy/provenance/freshness 与对象观察证明。具体的新 Goal 准入上下文字段已在原多目标 API/ADR 提交审核，尚未实现或进入聊天。旧 Evidence/Analysis/Delivery 公共类型不变，两个开关不动；下一批须先获得该相邻层增量合同审核，不用默认值填补治理证明。

### 2026-09-28 P6a 精确多文档的内部链（历史演进）

**2026-09-29 最新接线补记：** 同一知识 Goal 的已选多文档请求若缺一份精确文档名，默认关闭的新入口现在打开逐对象 V5 PendingState，而非把文档并集当作授权或执行。每轮只问锁定的一个 subject；当前请求重新核原语义、旧回复哈希、ACL 与活跃 Release 文档身份，确认后 CAS 换令牌。最后一轮先生成当前实例 Grant、`route-plan.v5` 与 `multi-goal-route-handoff.v2`，原编译器/同一执行器在运行前重新验逐对象来源封印，成功后才关闭状态。旧 V3/V4、公开 SSE、Evidence/Citation/Coverage 路径不变。真实文档缺明确且绑定 revision/Release 的业务生效日期时 Evidence 仍拒绝事实回答；普通主题来源归属及其它 P6 能力未完成。两个多目标开关仍为 false，未自动迁移、重启或切流。

**P6 业务日期局部实现（默认关闭）：** 发布审核页面可为候选 manifest 中的每份文档录入业务生效日；服务端封存认证审核人、审核时间和精确 revision/content hash 到独立 `release-business-date-review.v1` 清单，再激活 KB Release。`FF_V2_KB_BUSINESS_DATE_REVIEW_V1=false` 时页面隐藏输入、服务拒绝新日期、Goal Evidence 继续 unknown。开启需先执行 Alembic `0053` 并重启 API；旧 Release/缺日期可继续发布，但事实回答仍拒绝。新 Goal 路径只从当前活跃 Release 的不可变清单读取日期，Evidence 前再次核对；错版、撤销或记录不一致均安全停止。核心 Release 合同及旧 SSE 不变；独立清单设计尚待所有者复核，不能据此切流。

已给完整文档名称的同一 Goal 多对象路径，目前在默认关闭的内部边界依次完成：原请求逐对象精确解析与授权 → V2 RoutePlan 验真 → 请求内知识工具按 `(KB, document)` 配对复核活跃 Release／修订与 membership → V2 Evidence 逐候选对象证明及原准入规则 → 原去重/冲突算法与逐对象 Coverage。每条候选只计入自己的对象；缺一个对象或仅有带限制证据时，原要求 unresolved、整体拒绝。旧单文档路径及旧公共 Evidence DTO 未改变。

P6b 第一步另有请求内 `goal-document-evidence-view.v1`：原 EvidenceAssembler 在复核治理、当前 Grant/Release/时效后，仅为已充分且完整准入的保留文档建立 Goal/requirement/subject 归属、正文与 Evidence-owned Citation locator；原 Citation 文档映射函数由旧/新路径共同使用。这仍**不是正式对话回答闭环**：正式路由尚不选择 V2 多文档模式，执行入口仍返回 `GOAL_MULTI_DOCUMENT_EXECUTION_NOT_READY`；逐目标 Analysis/Delivery 和聊天消费未接，旧公开接口不变。真实候选业务时效仍为 unknown／limited，测试中明确来源时效的夹具只是合同验证，不代表生产资料可交付；普通主题资料查询、目录完整性及 V4 多对象缺项续接也不在这条精确文档路径内。两个多目标开关仍为 false，未自动重启或切流。

P6b 第二步的内部 `goal-evidence-status-batch.v1` 只把原 RoutePlan、编译/执行决定和可选的已核验 Evidence 视图投影为按 requirement 顺序排列的安全状态；工具成功本身不会携带 Citation 或变为“可回答”。无正式 Evidence requirement 的 P5 10 Goal fake 被标为适配不可用，普通失败/依赖阻断按目标保留，知识证据不足整体拒绝事实。V2 续接没有原证明时不输出事实状态。此对象尚未被 Analysis 或聊天消费，旧 SSE/前端不变。

P6b 第三步新增请求内 `goal-analysis-request.v1`：Routing 给每个已准入的知识 Goal 单独签发绑定原 standalone query 的 AnalysisDirective；Evidence 状态、来源时效/时间范围、正文视图和 Citation ID 与当前 Grant/Release/Route 在交接时重新闭合，预算仍为一次请求共享。它还没有接入知识语义候选、Claim 核验或正式对话，因此不能生成答案；旧单 Bundle Analysis/Delivery/SSE 不变，两个多目标开关继续关闭。

P6b 第四步让旧单 Bundle 与新 Goal 路径共用同一个精确文档原文 Claim 核验函数。新路径只可引用当前 requirement/Goal 已准入的 Evidence ID；原文、对象或时间 Scope 任一不符都输出既有 Claim rejection。这只打通无需模型的低风险原文 Claim 核验 seam，尚未产生候选或逐目标 Analysis batch；语义改写、Delivery、聊天仍未接。

P6b 第五步让现有知识候选生成器和批量语义核验器直接消费同一个内部受治理文档视图。旧 Bundle 先投影，新 Goal Evidence 也只投影本 requirement 的项；提示词、模型完成端口、严格 JSON/数字/Scope 校验和一次批量验证均不分叉。Goal Candidate Set 绑定其封印请求、独立 requirement 及显式剩余预算切片，切片不得扩大请求预算，也不能拿到另一个请求复用。当前运行入口尚未调用这些新方法，真实模型也未验证；下一步由 Analysis batch 顺序扣减共享预算，并将候选与 decisions 封装为逐目标已核验批次。

P6b 第六步增加 Analysis 内部 `goal-analysis-batch.v1`。服务先把请求级 Analysis 预算确定性拆成互斥切片，再按原 requirement 顺序生成候选；精确摘录和语义声明使用同一请求、指令、预算与 Evidence 绑定检查，之后分别进入原精确规则或一次批量语义核验。输出只包含现有已核验／拒绝 Claim、Evidence/Citation ID 和逐目标状态，不包含原始工具结果或交付文本。旧 Analysis/Delivery/SSE 不变，正式聊天仍受原阻断保护；本批只完成本地 fake/合同验证，尚未运行真实模型或多目标在线请求。

P6b 第七步新增内部 `goal-delivery-request.v1` 与 `goal-delivery-projection.v1`。交接时重核完整 v3 Grant 的 hash／有效期、Release、Analysis request hash 以及 Evidence/Citation 一一对应；投影按 Goal ordinal 和原 subject 顺序选择已核验 Claim，不读取 Evidence 正文。上游失败使依赖目标 blocked；必需知识拒绝时其它事实被 withheld，引用目录为空；只有独立普通失败才允许其它 ready 目标形成 partial。该对象尚未映射聊天事件，旧 DeliveryPlan、SSE 与前端无变化，两个多目标开关仍关闭。

P6b 第八步把上述内部链接入原 `run_chat_stream` 多目标分支：单文档 V1 Execution 结果先经原 Evidence 准入、时效、去重和 Coverage；充分后才能构建 Goal Evidence View、逐目标 Analysis Batch 和 Goal Delivery 投影。Delivery 仅把已核验 Claim 按 Goal 顺序渲染到旧 AnswerDelta，并复用 Evidence-owned Citation ID 发旧 Citations 事件；权限或 lineage 异常整体停止，不回退旧答案。当前真实文档的业务时效仍是 `unknown`，因此只能在 Evidence 阶段明确拒绝事实回答；有已知来源日期的成功交付只经合成 fixture 验证，不能视为线上可用。V2 多文档正式执行、续接证据、普通独立失败的部分交付以及其它 P6 能力仍未完成；两个多目标开关保持关闭，无新 SSE/前端合同。

P6b 第九步在原聊天安全终态中读取已封印的 `goal-evidence-status-batch.v1`，按 Goal 顺序说明普通执行失败、依赖阻断、证据未就绪或证据不足；不携带工具正文、事实 Claim 或 Citation。它不解除第八步的整体 Evidence 门禁：现有 V1 Evidence View 和 Analysis request 都要求整批充分／ready，因此独立失败目标的**事实性部分交付尚未实现**，不能把安全状态说明误读为部分回答。权限与 lineage 异常仍整体安全终止，两只开关仍关闭。

2026-09-29 P6 增量：发布审核可在独立不可变 Release 审核记录中逐文档封存业务生效日期和主题标签；两个对应开关默认关闭。新普通 KB 主题只在审核标签与当前活跃 Release、revision/content hash 精确匹配时进入 `goal-document-admission-context.v3`，Evidence 准入前重读，逐候选计算主题和实体归属。没有可信日期的事实仍拒绝。显式 `document_catalog` 用途通过另一个默认关闭的 `knowledge_catalog` Goal 工具读取授权活跃 Release 的完整启用文档清单，执行仍由原编译器和 PlanExecutor 负责；纯目录批次现在由独立 Evidence 重核当前 Release/审核标签、Analysis 仅投影已证明元数据、Delivery 按 Goal 顺序通过旧聊天事件交付，公开 Citation 为空。目录和事实问答混合批次仍安全拒绝。知识全文摘要、版本比较、订单 V3 查询、产品清单导出没有对应完整来源或访问合同时逐项 unavailable，不以片段检索结果替代。关闭新目录开关会从工具注册表移除它，关闭主题或日期开关会恢复各自原有保守准入。

2026-09-29 受限 V2 部分交付的第一步只落在 Evidence 内部：普通失败与成功并存的独立 V1 知识 Goals，原准入／治理逐项覆盖成功 Goal 后，可建立仅包含成功 Goal 文档与原 Citation 的 `goal-document-evidence-view.v2`；原状态投影重新验真该视图并保留失败 Goal 的无事实状态。旧 V1 视图仍要求整批充分，Analysis V1 仍要求整批 ready，故**正式聊天尚不能部分输出事实**。来源时效 unknown、未映射／依赖目标、V2 续接和多文档模式均未获此步放行；两个运行开关保持关闭。

第二步在内部增加 `goal-analysis-request.v2`：完整状态与 Goal 顺序不裁剪，只有 `ready_entries` 使用同一个知识候选、Claim 核验和预算切片；普通失败目标作为无事实终态留在 Analysis Batch。Delivery 的 V2 输入 builder 复核失败项没有预算、候选、Claim 或引用，再交原投影器形成 partial 结果；不会自行发聊天事件。旧 V1 输入和 Delivery 投影规则不变，正式聊天仍未接这条 V2 分支。真实来源的业务时效未知仍会在 Evidence 拒绝，不能把本地合成已知日期的正向用例当作上线成功。

第三步已把受限 V2 结果接到原 `run_chat_stream` 多目标分支，前提是完整映射、互不依赖的知识 Goals 中只有普通执行失败，其余目标已通过原 Evidence 治理。聊天只读取 Delivery 的已核验 partial 投影并发原事件，不直接读取失败目标正文或另造 Citation。没有完整准入证明、业务时效 unknown、依赖／未映射或控制面不闭合时仍按原安全路径拒绝，不回退旧答案。两个多目标开关仍关闭；未运行真实模型/浏览器验收，不能称为已上线的可靠多目标回答。

2026-09-29 后续已把“同一知识 Goal、多份已选择完整名称文档”的初始请求接入原正式聊天链：路由只在显式选择两份以上文档且目标内有多个原文对象时选择 V2 授权；逐对象精确匹配和当前 ACL/Release 子 Grant 经原编译器、同一执行器、知识工具逐 KB/文档过滤，再由 V2 Evidence 逐候选核 membership、时效和 Coverage，充分时才进入原 Analysis/Delivery 与旧 Citations。文档名不完整/歧义仍拒绝，旧 V4 不承接多对象追问；没有选定文档的普通多主题不走这条精确文档路径。真实文档业务日期仍 unknown，所以当前运行数据只会在 Evidence 安全拒绝事实交付；合成 known 用例不代表线上可用。两个多目标开关仍 false，未重启、切流或改公开 SSE。


### 2026-09-30 非执行拒绝与逐需求终态补齐

已有 `RoutePlanV3` 的 reject 可携带零 Goals 和全部 `unmapped_requirements`。原语义解析/确定性 resolver 先核验原片段、hash、覆盖与依赖，RoutePlanService 保留原引用、原 request/trace/envelope/packet，只生成无 Grant 的 denied reject。内部 `RoutePlanningResult.plan` 仅允许这一原生非执行 V3 例外并精确保留序列化字段；所有可执行/澄清 V3–V5 仍只走原 `multi_goal_handoff`，不能占旧 plan/grant。Chat 在旧执行适配器之前再次核对原来源/hash/覆盖/依赖并交付每个 ordinal 的安全状态；源不符不展示该投影，不调用工具或产生 Citation。

阶段拒绝、未映射目的、报告未就绪及共享预算耗尽均保留逐项状态；原始问题、答案预览和 provider 私有异常载荷不进入新增路径的普通 query 日志。报告只接受 canonical HTML 存储与成功审计后的 ready Result；无制品能力与真实依赖失败分别说明。原前端安全 inline token 仅新增严格本机 API 制品 preview / HTML export 链接，Vue 原生转义渲染，公开 SSE/DTO/Citation 身份不变。仍由现有默认关闭开关控制，不改变 Release 语义或授权。


2026-09-30 收尾补充：取消与语义未明确的未映射需求保留其原安全原因码，共享 Delivery 原因函数用于混合正文、阶段终态与无可执行状态；没有改变可执行性或生成新 Citation。原报告三个 HTTP 路由已通过原登录 Cookie、Session capability guard 和同库真实 Identity/Role/资源授权/current checker/store/outbox 的 11 项隔离验证；禁止非本人/管理员读取、旧会话/角色/资源撤销后读取，缺审计不返回 HTML。测试订单数据仍合成，ASGI TestClient 不等同部署/真实 Oracle/模型/浏览器验收；开关与公开 SSE 保持不变。


2026-09-30 浏览器核验补充：隔离 headless Edge 经原 MessageBubble / SafeMarkdown、原临时 API 登录 Cookie，实际点击 HTML 预览 / 下载；六组检查通过，下载哈希与原存储一致，未注册 PDF 503、登出 401、他人读取 404、外部请求 0。原临时 SQLite 权限与存储链是真实组件，订单来源仍合成，模型 / Oracle 调用 0；未验证真实发送问题、发布资料或部署环境，不替代 P6 剩余门禁。具体命令、证据和边界见 [完成审计](../reports/2026-09-30-p6-completion-audit.md) 最新节；九开关仍关闭。


2026-09-30 P6 本地运行推进：持久层 required Alembic revision 与新 head 统一为 0054。原 prepare_database 已在本地 dev SQLite 留备份、预演后从 0052 升级 0054，两张新表仍为空；九个 P6 开关关闭。API-only 可用原 `app.main:create_app --factory` 启动，默认不运行 report_schedule worker，但保留原启动检查 / reranker warmup / 幂等定义初始化 / 过期密文清理，不能称零写入。真实启动及未登录 401 已核验，登录后模型 / 业务及可信审核日期仍待验证；见 [完成审计](../reports/2026-09-30-p6-completion-audit.md) 最新节。

### 2026-09-30 当前 P6 附件入口与本地状态

当前九个 P6 `.env` 与 local YAML 开关均为 true，0054 已部署；上文关闭状态是历史验证记录，安全示例与代码默认仍 false。未批准 QueryCatalog 保持空目录隔离；真实发布审核日期/主题、批准 SQL 及真实模型对话仍待验收。详见[最新审计](../reports/2026-09-30-p6-completion-audit.md)。

单目的附件已按所有者批准接回原链：原 API 验附件选择 → Query Routing 的一次 V2 理解（原问题、空历史、服务器附件标记，无正文/ref/文件名）→ 完整 span/hash 与唯一原生 Goal 验证 → 原当前 ScopeGrant/RoutePlan V1 → 同一 PlanExecutor/原附件工具 → 原 Evidence/Analysis/Delivery。只在附件理解的当前调用扩展注册 Goal 提示，普通 V2/V1 提示不受影响。保留原 packet 身份与原问题，V2 lineage 登记一次；原授权/编译器重核 owner/session/manifest/hash/ACL 和预算。

2026-10-08 真实桌面排错修复了附件理解把聊天排版误判成独立报告，以及原生全文/定向附件/联网入口把聊天记录版本误用为上下文包 artifact revision 的问题。新建包沿用 RoutePlan 的 revision 1；会话历史仍绑定在 QueryEnvelope 哈希内，原闭合校验不变。无需新增开关或迁移，重启 API 加载修复即可；云端附件分析仍需精确原件版本、接收服务及用途的当前许可。136 项局部检查通过；所有者批准续签原附件 15 分钟许可后，真实模型已在原桌面会话交付有来源的分析结果。因验证器删除不受支持的候选，结果含明确限制（`partial`），原三项知识库查询不在该验收结论内；详见[附件入口真实排错记录](../api/p6_attachment_single_goal_recovery_v1.md#4-2026-10-08-真实附件排错)。

2026-10-09 历史对话许可排错：旧会话中有来源的回答会把其资料版本传给下一轮模型的
许可核验；知识分析许可不等于问题改写/理解许可。2026-10-08 原桌面自动复测请求
`57641e33-589e-4b31-a620-58f3261a0e19` 在查询路由前拒绝（`egress_source_denied`），
无检索/执行，实际耗时 844 ms。已修复统一拒绝说明、侧栏阶段及普通日志误标 Delivery
和零耗时；该复测只证明拒绝诊断生效，不证明回答成功。原会话关联的 13 份精确资料版本
均有当前 GLM 知识分析许可，缺少改写/理解用途；授权清单留在本地诊断制品中等待所有者
确认，未创建新许可。重启 API 和刷新前端加载文案修复，无新增开关、迁移或数据范围。
继续验证须经原登录会话和正常授权 API 补齐获准用途，不能直接改数据库或移除来源核验。

2026-10-13 连续会话修复：10-12 的完整 QueryPlan 预判在原登录会话复测失败，不能视为
已验收。现网络 V3 入口复用已发布 query_rewrite，在原模型权限范围内，仅用当前输入
判断历史依赖；内部只接受 needs_history 布尔值与至少 0.9 的数值 confidence。明确独立
时同步排除旧正文与来源，明确依赖时保留历史及父来源，真实拒权继续 Error→Done。
格式无效、低置信度或模型失败明确终止为 QUERY_HISTORY_SELECTION_UNAVAILABLE，
不恢复旧资料再尝试，也不把分类故障说成拒权。完整 JSON 可兼容单个代码围栏，类型、
额外字段及截断校验不放松。服务器仍只读一次历史；没有第二个路由器或记忆。
正式 V2 语义理解补齐封闭分类边界：公开常识和问候沿现有 social_reply 零工具直答，
解释与例子作为同一回答要求，不能产生企业资料主体或业务分析证据要求；确有私有
资料/版本、业务或报告目的则完整保留，原确定性路由、授权和证据闸门继续适用。
日志仅记录合同类别、注册 Goal、固定原因和数量，不记录模型正文或候选字段值。
非流式在消费 Done 后将 Error 投影为原安全 HTTP 错误；成功 Done 耗时包含预判。
旧附件到期不会因此获准分析；预判可能增加一轮模型调用。真实验证范围见
[连续会话调查](../reports/2026-10-12-assistant-availability-audit.md#连续会话提前终止历史正文与来源同步选择修复)。

2026-10-13 后续“你好啊？”请求已独立且零工具，仍因处理中 cloud→web_search 的
绑定版本 1→2 变化拒绝；原错误被准入读取误报为资料许可不足。当前普通问答并未
因为问法而失去路由。现准备/回答期间锁住同一会话的方式及模型，新会话仍可单独
建立；其它页面若变更绑定，出网前以 network_context_changed 明确拒绝，不能改用
新接收方继续。该类 Error/Done 令当前用户轮 failed，不形成成功 assistant；原政策、
源和用途仍重核，政策拒绝日志统一 authorization。无需新增开关或迁移，重启 API、
刷新网页加载。短期历史与 RAGFlow 的查询补全、生成窗口和可选长期 store 的对照，
以及仍需对齐历史选择与来源的具体边界见
[记忆对比](../reports/2026-10-12-ragflow-cross-kb-stability-audit.md#2026-10-13连续回答与记忆机制对比)。

2026-10-13 对话窗口隔离修复：Dialogue store 将准备状态、SSE 控制器、assistant ID
和收尾状态归属到发起请求的会话；`inputLocked/isStreaming` 只描述当前选中的会话。
侧栏按仍在运行的会话显示靠右的转圈图标，辅助技术可读“正在处理”，减少动态效果
设置下停用旋转；后台完成保留原未读提示。切换会话不取消原回答，
A 的取消/完成/失败不清除 B，也不清除同一会话中重试产生的新请求。文本草稿按会话
保存在前端内存，切换和新建时保留；退出账号时清空。

负责人随后明确要求顺序暂存：同会话正在回答时可以继续编辑并发送纯文本，将其加入
输入卡片外部上方的紧凑横条。暂存按会话隔离，可编辑/删除；编辑中的首条不会自动
发送。上一条成功完成后，原发送路径重新核对该会话绑定、网络可用性及服务端记忆
版本，然后顺序派发；后台会话派发不改变当前选中会话。失败、取消或准备核验失败
暂停并保留待发送内容，显示原因；手动发送仍需通过原核验。不暂存附件或报告引用。
处理中本会话方式/模型仍锁定，同会话不并行，其他独立会话可继续提交。

服务端的 actor/session 范围、版本及单写约束不变，未新增运行层、记忆库、开关、
DTO/SSE 字段或迁移。前端开发时 store 模块更新通过 Vite 完整重载重建 Pinia，防止
新组件复用旧状态；普通组件更新仍保留实例。页面刷新/关闭不会续接流或保留未发送
草稿/暂存，注销清空全部，删除会话清空对应内容；此处未新增持久化恢复机制。
原账号 A/B 同时运行、各自持久化完成已验证；新版自动暂存仍需结合新增真实请求
核验，受控浏览器回归不等同于真实模型验收。详见原
[可用性审计](../reports/2026-10-12-assistant-availability-audit.md#2026-10-13输入限制与跨会话运行状态)。

2026-10-13 Evidence 终态显示修正：检索成功不代表主体/事实已核验。经原治理证明
重验后，Coverage missing 且有不匹配证据的 Goal 使用
`GOAL_EVIDENCE_SUBJECT_UNVERIFIED`，提示补充完整公司或主体名称、或指定文档；
不再把这种缺口合并为日期问题。真正日期不足和证据充分的行为不变，缺口目标仍
不交付事实或引用。日志只增加匹配/不匹配数量，未新增事实来源或主题宽松规则。
阶段图从服务端已有 terminal_stage 确认先前路由已完成，不要求每条路径都发早期
context，也不从自然语言推断阶段；失败后的下游保持等待。没有新开关或 SSE 字段，
后端改动需重启 API。详见同一审计的法人查询记录。

混合目的、独立报告/导出及无法投影到原合同的附件子集约束仍安全拒绝。候选/能力路由故障明确标 routing，不再误报权限不足；真正拒权保持 authorization。没有新编排器、模型、记忆、SSE 字段或开关。依赖 `FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1` 及原附件上传/全文能力开关，定向问题另依赖原附件定向开关；关闭多目标入口并重启可恢复原兼容路径，关闭原附件能力则拒绝执行。原图片 OCR 出网、当前模型 scope、覆盖及引用守卫仍适用；合成完整链检查不证明截图真实执行通过。

### 2026-10-08：统一 Skill 接口与 AIHOT 合成验收

标准 `SKILL.md` 包经显式目录检查封印，再由控制面审核绑定精确包、适配器、schema、
模板及供应链回执；格式兼容不会授予权限、执行脚本或自动发布。原内置 V1 pin 不变。
AIHOT 上游是独立应用，本仓库提供声明包装与只读 GET 适配器，不自动安装上游应用。

宿主通过 Container 的 package inspector、reviewed compiler 和 AIHOT tool 工厂接入。
正式输入是原 Routing 的单资讯 RoutePlan、AnalysisDirective/Decision、当前 enforce Grant
及明确 latest/search/hot 参数。原 PlanValidator/PlanExecutor 执行，新的新闻 Evidence 绑定
原 request/目标/source/响应哈希，再输出原已核验 Analysis 和 Delivery 视图，没有额外主链。
引用证明实际返回的服务条目；原文未抓取，生成摘要和排名只是提供方陈述。
发布时间、发现时间、抓取时间分别保留，未知业务日期仍未知。

`FF_V2_SKILL_PACKAGE_INGRESS_V1` 与 `FF_V2_AIHOT_READ_V1` 当前均 false，根 `.env`
与两份 YAML 镜像已完整配置。开关只控制能力入口，不能替代新闻权限、源注册或原网络用途许可。
改变 `.env` 后重启 API；关闭后外部调用和新准入拒绝，旧内置目录仍可用。
当前仅完成接口与全链模拟，未部署 AIHOT、未发布真实审核清单、未切换普通聊天。
真实验收需服务地址、内容使用许可、批准源与当前网络/session 控制绑定；详见
[接口合同](../api/enterprise_skill_ingress_v1.md)和[模拟验收记录](../reports/2026-10-08-skill-ingress-mock-acceptance.md)。

### 2026-10-08：聊天 `/` Skill 提问快捷入口

对话输入框开头输入 `/` 显示经原登录会话、Manifest 功能权限、enforce 授权与活跃
知识 Release 预检的提问入口。原 `GET /api/admin/skill-catalog` 仍只是管理元数据；
普通用户通过新增只读 `GET /api/chat/skills` 读取安全摘要和提问示例，每次打开重新读取。
选择只填入可编辑问题，不直接调用工具、强制 pin 或发送请求；发送后原五层主链重新核验。
列表在会话/身份切换或卸载时清空并中止请求，旧响应不能复用；失败不兜底静态列表。

`FF_V2_CHAT_SKILL_SHORTCUTS_V1` 默认和模板 false，本地 `.env` / local YAML 为 true。
重启 API、刷新前端加载；设 false 并重启只关闭列表入口，原聊天继续按原开关运行。
首版只有授权知识问答快捷入口；未部署、未接入聊天的 AIHOT 不展示为可用技能。
无需迁移或新增前端依赖。15 项后端、27 项前端及 6 组隔离 Edge 检查通过；
浏览器用合成接口，不证明真实模型/工具成功。详见[接口](../api/chat_skill_shortcuts_v1.md)
和[验收记录](../reports/2026-10-08-chat-skill-shortcuts-acceptance.md)。

### 2026-10-09：三类入口的真实可用性排查

当前桌面/API 能启动，但不代表完整问答链路已通过。自动复测的全新知识问答和订单
查询均在模型理解调用前被目的地网络检查拒绝：批准的 GLM 域名被本机代理 Fake-IP
解析为非公网地址。`DestinationDenied` 原先只继承 `ValueError`，被理解层的普通
失败降级误标成路由问题；现沿用原 `EgressPolicyDenied` 和
`egress_destination_denied` 穿过所有模型出口，保留原地址限制及零连接行为。
API 已重启加载这一诊断修复，无新增开关或部署授权。

另有独立准备缺口：旧知识会话资料缺问题改写/理解用途许可，受控业务查询的
`QueryCatalog` 为空，知识 Release 业务日期审核表为空。不能因网络修复而视作它们
也已解决，不能自动授予用途、编造 SQL 绑定或审核日期。本地无业务内容的文本样本
已完成原件上传和解析；这不证明图片 OCR、云端分析或回答准确性通过。真实请求、
证据、修复边界和剩余验收见[可用性审计](../reports/2026-10-09-assistant-availability-audit.md)。

2026-10-10许可状态更新：所有者已批准旧公司介绍会话实际使用的14份精确资料版本向原
GLM增加query_rewrite/query_understanding用途。原管理API创建28项不设短时到期的许可并完成
审计，逐项核对仍有效；此前“等待审核/未创建”属于历史状态。许可不跨资料或接收方版本，
也不覆盖其他用途或生产SQL绑定。原启动器恢复服务并重新登录后，自动复测原问题的请求
`aab36fa1-7ab2-42aa-ae82-50a97bc66815`通过来源用途检查，随后以
`egress_destination_denied`终止，未执行或检索；DNS仍返回Fake-IP。所有者已要求暂停该故障
修复，许可补齐不证明云端连接或最终回答成功。详见上述可用性审计的执行记录。
# 普通知识问答的日期门槛（2026-10-12）

本地 `FF_V2_KNOWLEDGE_UNDATED_CONTENT_V1=true`：普通文档内容问答可在业务日期未审核时交付，保留逐项引用和显式限制。时间、最新状态、政策有效性及业务统计仍走严格校验，资料权限与用途许可不变。开关默认 false，修改 `.env` 后重启 API；关闭恢复原日期门槛。此规则不启用未审核的数据库查询目录，亦不改变网络出站策略。详见 [分级规则 ADR](../decisions/2026-10-12-knowledge-undated-content-v1.md)。

2026-10-22 修复普通制度内容问答的误拦截：普通问答与归纳/比较共用 `document_answer_purpose` 语义规则；明确为 `document_content` 的制度、政策、标准内容问题可沿原内容模式回答。用途不明、现行/最新/有效性或正式时间、版本条件仍保持严格。业务日期不会补写，交付保留限制和原文引用，整体仍为 partial。

经用户另外批准，`FF_V2_KNOWLEDGE_CONTENT_TOPIC_MATCH_V1=true` 允许单一普通知识主题通过已授权原文完整名称匹配进入事实核验，使用带原文 hash/字符区间的 v5 证明。仍拒绝伪造证明，不改变业务实体、指定文档、多主体比较及时间敏感请求的绑定。默认关闭；修改后重启，关闭恢复人工主题审核。详见 [主题规则 ADR](../decisions/2026-10-12-ordinary-knowledge-topic-review-proposal.md)。

## 主体不明确时如何继续（2026-10-14）

开启 `FF_V2_SUBJECT_CLARIFICATION_V1` 后，原主链在检索/证据核验发现主体缺项时，
把类型化缺项证明交回 Query Routing，使用既有加密 pending 存储保留原问题及授权上界。
有可靠公司名称字段才显示选项；无候选则请用户补充全称。候选不是答案。
前端在本条澄清消息下显示选项与“都看一下”，只发送不透明选项 ID；手动全称共用解析入口。
下一轮重新核验账号、会话、版本、网络绑定、权限及一次性凭据，再查询原事实目标。
不同主体的 claim 与引用逐项隔离；确认名称不意味着能够证明法人或当前任职。
单个已选主体与多个主体使用同一约束：生成和独立核验都接收 Goal 中的完整主体名称及 ID，
声明必须绑定该主体；文档同时提到两家公司不代表两者的负责人可互用。
主体已确定但缺少事实时保留拒绝状态、说明缺少事实证据，不重新要求确认名称。

默认关闭，依赖 multi_goal_execution_v1、pending_route_state、knowledge_content_topic_match_v1、
knowledge_semantic_analysis_v1 及既有加密上下文/权限配置。根 `.env` 控制实际运行，YAML 仅镜像。
修改后重启 API；回退设为 false 并重启、刷新页面。旧 V6 选择明确不可继续，V1–V5 与原证据拒绝保持有效。
V6 续答先验证服务端 pending，再用当前消息区分补充主体、不完整补充和其他问题；不把无关旧资料送入该判断。
补充主体通过既有 QueryPlan/ContextPacket 恢复原 Goal；独立问题仍走普通历史选择。路由前失败不消费前端凭据，
模型异常保持显式失败，不能把异常解释为用户已确认。详细边界见主体澄清 ADR 的“续答入口修正”。
不新增数据表、实体库或独立记忆；尚不支持从任意散文可靠提取全部候选，也不扩大证据不足的部分交付。
运行验收和限制见 [可用性审计](../reports/2026-10-12-assistant-availability-audit.md)。

### 2026-10-14：简单事实预算与请求诊断

单主体续接只追加主体名称，不追加“分别核验”这类会改变检索任务类型的系统文字；
原问题真实的列表意图和多个已选主体仍保留。此修改不撤销主体与 Claim 的独立绑定核验。

全局检索先取问题预算与 Profile 的交集：simple_fact 四库通常是每库最多 15、全局
重排 8、上下文默认 4；介绍及表格使用自己的策略。编号和完整表格保护可扩大名义预算，
通过 trace 显式标记。请求仍共享 Execution 的调用/时间上限；没有新增跨 Goal 候选硬上限。

QueryLogStream 复用现有 observability sink，在请求作用域接收 `retrieval.result`，
将真实候选、重排、上下文数量汇总到既有 QueryLogRecord；不同 Goal 数量累计，分类不同时
显示 mixed。raw recall、重排耗时和 result 是不同观测，不能相互重复计数。
新增阶段 span 只携带计数/类型，不含查询、原文、主体或模型响应。`model.completion`
表示一次适配器调用尝试（含失败和权限检查），其耗时不是纯 provider 推理；嵌套阶段不能
相加当作总耗时。无请求作用域不记录，SSE yield 时不向消费者泄露作用域。

沿用 FF_V2_OBSERVABILITY、FF_V2_GLOBAL_KB_RERANK_V1、FF_V2_SUBJECT_CLARIFICATION_V1，
未改 SSE/引用合同或索引。加载代码需重启 API；共享工作区有其他未完成变更时不得直接
重启。预算可关闭全局重排回退，统计和单主体文字补丁可分别撤销；不要整文件回退其他任务改动。


### 2026-10-14：已确认主体的事实缺项

所有知识目标的 Evidence 准入通过后，`goal_fact_partial_delivery_v1` 使 Analysis 在原预算内逐主体提议与独立核验。
主体确认与证明所问事实仍分开。只有明确缺事实才进入 insufficient；冲突、时效不足、主体错绑、拒权与模型异常均不按缺项放行。
新版结果经过 Delivery V3，以“部分完成”分项呈现已有事实、原始引用、日期限制及缺口；全部不足只解释缺口。
无依赖的单/多 Goal 共用实现，目录/业务/报告继续原路径。SSE 类型保持不变。

开关 `FF_V2_GOAL_FACT_PARTIAL_DELIVERY_V1` 本地 `.env=true`，example=false，依赖主体澄清及原知识分析开关，
配置改变须重启 API。回退设 false 并重启，恢复旧 Analysis/Delivery 合同与整体拒绝，不动资料、权限或数据库。
模型路由片段位置错误最多修正一次，再次失败保留原拒绝；日志可见 `understanding span repair attempt=1`。

### 2026-10-14：检索范围、阅读粒度与停止条件核对

Goal文档范围经原Grant、node、KnowledgeSkillScope传到召回前file_id过滤，rerank前及Evidence再核范围与Release。
确认公司名称只表达主体，缺少受治理主体/文档关系时不能据名称生成授权绑定。同库多document_id目前明确拒绝，
不回退全库；现有单文档、多库及跨Goal隔离已复测。

`scripts/evaluation/audit_chunk_reading.py`只读active Release/descriptor与匹配原文，比较原段落合并/既有结构分块的
600及200/300/400字符候选，输出可核对父块hash/字符范围的句子窗口。它不是线上工具，不创建Evidence、标签、向量或索引。
项目信息原73段最长346字符，25索引块最长602；428字符块的相关句候选为109字符，仍需完整父块的主体/日期/否定/变更审查。
未把字符减少称为模型输入或延迟已减少。在线摘录需独立明确父Evidence与阅读视图核验合同；索引候选需评测后由负责人决定激活。

兼容ExecutionEvidenceOrchestrator已有一次delta、无增量停止、终止调用指纹及剩余预算检查；新增验收确认重复调用同事实
不会产生有效增量，检查服务异常保持失败且不启动delta。当前多Goal路径的missing_fact进入逐主体不足交付，
并未自动接兼容delta循环，不将两者混记为当前能力。

已补核真实续答bcdadace：single_fact实际60召回/8重排/4上下文，总26.36秒，重排推理2.655秒、Analysis12.782秒；
这不是同条件A/B。完整测试、离线实验和剩余合同缺口见[实施核对记录](../reports/2026-10-14-simple-fact-budget.md)。

### 2026-10-14：Query/Router 首批保真修复

共享牌号提取排除紧随数字的日历单位，订单号优先顺序不变。既有上下文解析区分纯答案反馈与
明确主体/单年份替换，连续替换从服务器已有用户轮次重建；不读取另一份记忆、不采纳助手猜测。
无法确定的相对主体或多主体替换进入原澄清。后续主体授权、来源绑定、证据核验继续原链。

QueryPlan 的 pass_through 校验只允许首尾空白差异；模型补全保留非指代请求的原文字序。
用户条件不再被标识摘要或单轮200字符裁切吞掉；提示词总历史上限仍为2000字符，超限明确停止
本次模型调用。无效候选保留原句或澄清，不新增重试、模型或 Executor 行为。
本批没有重启、部署或真实聊天复测；自动化结果与剩余验收见[修复报告](../reports/2026-10-14-query-router-fidelity.md)。

### 2026-10-15：路由缺项与澄清故障诊断

沿用 `FF_V2_OBSERVABILITY` 和原请求作用域，在 `spans.jsonl` 按同一 trace_id 检查：
`routing.goal_resolution` 记录注册 Goal/记录查询类别、真正成功槽位数和固定缺项标记；
`routing.clarification` 区分原目标封存、计划校验、pending 保存与槽位续接等步骤。
失败只记异常类别、固定原因码、app 模块/函数/行号，不记异常文字、正文、槽位值、SQL或模型输出。
父子 span 重叠，不能累加当作端到端耗时；旧 `slots.resolved.count` 是 Goal 解析记录数，不是成功槽位数。

缺查询条件应生成原澄清；澄清流程本身失败则返回既有不可用原因，不能伪装成用户缺信息。
初始槽位澄清补齐对 `PendingRouteStateUnavailable`（LookupError）的处理，不新增重试或放宽校验。
订单缺项提示遵守原澄清优先级；RD 限制属于当前特定查询能力，不能外推为所有订单需求的前提。
同一记录目标已有文件/数据库来源 profile：原授权文件用 governed_document，数据库用 business_record。
当前 V2 文件实例接线仍明确未就绪：自动文件授权后，计划构建会报 STRUCTURED_FILE_BINDING_UNAVAILABLE。
初始澄清保留此原因码，与普通计划分支一致；不能把该缺口说成用户必须补 RD，补 RD 也不能解决它。
本地知识库按牌号查记录应先补齐这个现有来源 profile 的接线，不直接改成数据库查询或普通知识问答。
未来数据库支持按牌号过滤时也不应机械要求 RD；实际前提由已授权来源、能力及受审 QueryCatalog 决定。

未改合同、配置、Executor或模型。日志复用原开关，本地值 true；新代码需 API 下次受控重启加载，
本轮未重启。可撤销本轮三个应用模块的增量，不整文件回退其他任务改动。
离线验证、历史失败的证据限制及能力审查项见[实施记录](../reports/2026-10-15-chat-avatars.md#2026-10-15-后续实施澄清诊断与订单路由边界)。

### 2026-10-15：记录范围查询、缺项澄清与来源执行

本次将上节“V2 文件实例接线未就绪”补齐在已有五层主链中。`FF_V2_RECORD_RANGE_LOOKUP_V1`
本地 `.env=true`、local YAML=true；默认与 example 均 false，API 重启生效。依赖原多目标
路由/执行、pending、自动来源绑定、源授权和发布快照，不新增会话记忆。正常请求不增模型调用；
候选格式失败时复用原来的一次修正窗口，向同一模型反馈固定字段错误及合同 Literal 的允许值，严格重验完整候选。
顶层 `desired_output` 表示 answer/analysis/report 整体目的，列表要求放在 Goal `output_intent`；不自动转换非法值。
连续无效仍拒绝；不能修正业务槽位、权限或不确定语义，也不能默认路由。原模型每次授权、出网
与预算仍生效。`routing.candidate_validation` 仅在原观测开关内记录长度、形状和固定字段错误。

以“按牌号查询订单/销售记录并输出若干字段”为例：

1. 现有 LLM 理解请求，字段清单保留为一个查询目标；确定性 resolver 从原文提取牌号与时间。
   有牌号但没时间时追问订单/销售日期，原需求封存在 actor/session/version 绑定的 pending。
2. 用户回复月份等时间，沿原 slot 续接恢复目标、输出字段及其它条件，不重新让模型解释原目标。
   未绑定受管原始订单范围时，只回复“7月份”仍保存月份并追问年份，再回复“2025年”解析为2025年7月。
   2026-10-19已批准的原始订单例外：范围工具实际注册且源/ORDERDATE绑定成立时，首问或续接的无年单月使用该请求收到时间与时区的当地年份，明确年份仍优先；不借用文件日期或快照截止年。当前目录为空时不满足此例外前提，不因代码修复自动启用原始销售源。
   月份更正覆盖前一部分，完整年月直接采用本次回复。部分月份仍在原加密 pending 内，澄清次数上限不增加。
   部分时间续接仍共享同一时间槽位处理；分析、文件日期口径未知、关闭或未注册订单范围时，不应用上述原始订单例外。
   正式 API 会先验证带令牌的槽位 pending，给共享 ContextPacket 一个无历史 QueryPlan；
   不先调用通用历史依赖模型。预检只校验续接，不授予数据访问权限，Route/Execution 仍重新授权。
   同样的预检适用于补订单号等非日期槽位，不能将这些短回复当成脱离原目标的新问题重新分类。
   新主题、含糊时间、失效 token、越权及版本变化继续按原合同处理。
3. 原授权选择文件来源时，仅在该 Goal 的 KB、发布快照和双能力授权内检索。范围时间不传给
   文档日期过滤器，而是在 canonical 原行里对牌号和订单/销售日期逐项核对；不会用交期代替。
4. 原行经 membership、Evidence 准入和来源验证后，Analysis 再核对条件与所有请求列，形成带
   原 Evidence/Citation 身份的核验事实。Delivery 展示字段、单位、值和引用，不再推测或补数。

缺订单/销售日期字段会明确提示补充资料；日期非法、请求列不齐、表绑定不明和结果超预算同样
停止交付该目标。资料更新时间未知保留独立限制，不等于行内订单日期未筛选。知识库检索尚无
全量覆盖证明，成功结果明确为本次检索并核验的记录，不能称作整月全部记录。

DB 来源只使用已批准 QueryCatalog。当前接口没有牌号与订单日期的联合过滤模板，会明确能力
不可用；不编造 SQL、不换 KB/DB 绕过授权。完整 RD 单笔查询不增加必填时间。

回退：`.env` 中此开关改 false，local YAML 同步审计意图并重启 API；保留 pending/续接密钥、
索引和其它开关。代码关闭路径、权限/版本校验和原公开 SSE 都保持兼容。详细配置、验证与
剩余真实数据限制见[实施报告](../reports/2026-10-15-record-range-query-repair.md)。

### 2026-10-16：现有身份与 Cookie 边界的认证加固

身份仍由原 Python `IdentityService` / `IdentityStore` 提供。新密码用
scrypt N=16384/r=8/p=5；原 p=1 哈希可继续验证，正确登录后才升级。
已验证密码哈希、有效状态和锁定条件与会话创建同事务核对；并发升级最多重新验证一次，
不能用旧密码绕过刚发生的重置，也不会覆盖新密码。

Cookie 非 GET/HEAD/OPTIONS 请求经原共享 principal 入口先检查 Origin；登录/退出同样覆盖。
可信来源为当前来源及显式 CORS 来源，拒绝跨站 Fetch、null/畸形来源和通配符；非浏览器
JSON 客户端保留兼容，Cookie 的上传/无正文写操作须带可信 Origin。staging/prod 配置必须
启用 Secure Cookie 并使用明确的 HTTPS 来源，本地 dev/test HTTP 不变。
部署 API-key 仅保留现有 KB 内容操作和运维六项能力的交集，不继承新管理员能力；
MCP 继续使用原 API、原管理范围和可选文档操作开关，不能换发用户待办凭据或进入交互业务执行。

这些修改属于强制认证控制面，没有可关闭的安全绕过开关；配置/代码变化需重启 API。
旧验证器可验证升级哈希，无数据迁移、批量重置、Java、额外身份库或自动 SSO/MFA 接入。
实际 HTTPS/可信代理和企业身份提供方仍须在部署环境验证，详细依据与回退见
`docs/decisions/2026-10-16-local-authentication-hardening-v1.md`。

### 2026-10-16：PC 对话的待办展示与刷新恢复

`FF_V2_PENDING_TASK_RECOVERY_V1` 在 Query Routing 的原 `RouteClarificationService` 和
SQLite pending store 上增加安全摘要读取与凭据换发。前端刷新/切换已保存会话后读取
`GET /api/sessions/{id}/pending-task`；只展示仍待补充的目标和缺项，不读历史气泡推断状态。
用户点击“继续补充”才 POST 原待办 ID 和摘要版本；原 CAS 更新令牌哈希并在同一事务写审计，
旧凭据立即失效，原 attempt、TTL、已确认条件和加密原任务不变。恢复不执行查询，下一条用户回复
仍走原 `/api/chat` 续接、重新授权与五层链路。文档/主体澄清沿用原版本与选择合同。

两个接口要求交互登录、查询能力和会话归属，API-key 不能换发用户凭据；身份/授权/发布版本变化
返回不可恢复，状态服务故障明确提示未知。响应 no-store，浏览器只在当前 Pinia 内暂存续接凭据，
不写 localStorage/sessionStorage；身份变化、会话删除和迟到响应不能把凭据带到其它任务。
多标签页按一代凭据生效，不自动重试覆盖冲突。后台工具运行中断/事件续传不属于此能力。

依赖 SQLite、QueryEnvelope、server_session_memory、pending_route_state、goal_routing_v1、
multi_goal_route_entry_v1 和 route_plan_v1。代码默认关闭，根 `.env` 为运行真源；本地审计镜像
true，示例 false。修改需重启 API；关闭后保留原实时聊天续答，不删除待办或原任务密文。
合同与回退见 `docs/api/pending_task_recovery_v1.md`。

### 2026-10-15：语义任务上下文与通用澄清动作

`FF_V2_SEMANTIC_TASK_CONTEXT_V1` 将 OpenClaw/DeepSeek Harness 的能力描述、会话续接和参数反馈机制接在现有 Query Routing 内。
它不注册新查询工具：已注册语义 Goal 投影成模型可读目录；紧凑候选由服务端补齐编号、分类和原文副本，再用原 v2 理解/RoutePlan校验。
正常理解一次，格式失败最多重做一次；无法修正时返回独立原因，而非授权错误。

2026-10-17 修复：普通请求未选择临时附件时，模型目录与候选校验均排除附件专用目标，避免普通文档问题误走附件授权。显式附件仍走原专用分支及所有权校验；连续错误候选仍停止，不自动换源或降级问答。该修复随原语义旗启用，API 重启后加载。

2026-10-17 普通回答分类修复：紧凑目录与 v1/v2 兼容理解提示词共用 `QUERY_SOURCE_BOUNDARY_RULES`，按任务是否依赖内部资料区分普通回答与企业知识查询。公开文学默写、通用翻译、写作和讲解不因出现作品名或“全文”就转成内部文档检索；明确内部来源、真实指代追问和混合目标保留原路径与数据控制。v2 候选日志新增 `query_rewritten` 布尔标记，不记录原始问题或历史正文。此次没有新增能力、DTO、SSE 或开关；历史失败的改写结果仍不可凭该新增日志追溯。证据与验证限制见[排查记录](../reports/2026-10-17-general-conversation-routing.md)。

2026-10-20 复验发现普通列表/总结的紧凑候选输出形状与零工具准入不一致：提示明确普通回答使用
`output_intent=answer`，保留原文数量/格式；候选违反时复用原一次格式修正，持续错误拒绝。
企业资料输出形式和下游零工具守卫保持原样，不改变会话模型的 answer 用途范围。
本地脚本候选、完整路由计划及零工具生成器回归通过不代表真实模型准确率验收；
修前证据、测试、本机运行加载与回退限制见[综合方案](../plans/2026-10-19-enterprise-agent-integrated-execution-plan.md)。

同日真实合成多轮复验发现，普通追问被改写为上一轮问题后，最终聊天提示只保留改写句，导致“只回答数量”等本轮要求丢失。
现有普通聊天生成入口同时传递本轮原文与消歧参考；最后一条用户输入保留原文，参考只补充上下文。
仅影响已准入的普通聊天，不新增历史读取、工具调用、路由或模型用途；无模型时的提示也显示本轮原文。
回忆数量、总结和更正三例在修前均复现失败；修后技术回归、真实运行待验状态及局部回退见同一综合方案，
不能把旧实例结果当作修后验证。原 API 未启用自动重载；确认本仓库 dev 实例、无运行任务及其他源码改动后，
已在 2026-10-20 09:58 重新加载本机验证入口。修后真实合成会话中，20 条建议、只回答数量及概括 3 点均符合要求，
trace 确认零检索/零工具；最终后端全量及业务验收的状态仍按同一方案分别记录，未发布生产。

同日真实配对写作请求确认：普通目标的候选 span 漏掉句末标点时，会被严格零工具入口拒绝并误入无证据的分析终态。
紧凑适配器现要求单一普通目标覆盖完整有效输入，包含句末标点；不完整候选进入原一次修正，持续错误拒绝。
下游准入不变，企业和复合需求的覆盖规则不变；修前/修后和本机加载证据继续记在综合方案，不由局部测试推断完整业务验收。

随后真实多轮验证发现：相邻追问的模型规划还读取整个近期窗口，而规则解析读取已选择的工作记忆。现在两者使用同一份选中记忆，避免重新引入已排除的旧话题；显式远期追问与历史回忆保留原路径。改写保真校验统一支持他／她／它及复数的开头指代替换，仍须保留请求属性、条件和否定；未解析的人物代词不能作为独立问题放行。紧凑语义候选的普通回答若携带主体字段，触发现有一次候选修正，持续非法则拒绝，不绕过主体核验或直接丢弃字段。本地 `FF_V2_SEMANTIC_TASK_CONTEXT_V1=true`；无需新开关或迁移，后端重启生效。精确回退应撤回这些代码块并重启，不整文件覆盖其它修改。真实运行记录见[多轮验证](../reports/2026-10-17-general-conversation-routing.md#真实多轮验证与后续修复)。

重复的代词追问不能充当命名实体。工作记忆选择器的前缀实体提取排除他／她／它及既有指代词开头的句子，避免“他还有……”被提取成“他还”并选回历史同问法。显式公司名称仍按原实体匹配规则选择历史，未增加作者或作品专用规则。

前端逐字呈现时，尚未完整的 Markdown 块标记不先渲染成临时段落；块公式闭合后再呈现。聊天容器由既有跟随逻辑维护滚动，关闭浏览器原生滚动锚定，减少两套位置调整的竞争。“到底部”按钮悬浮于滚动区外，不改变滚动范围。正式答案操作栏须在请求结束且打字队列耗尽后显示，不能因每批 SSE 暂时耗尽就反复切换；答案开始呈现时进度采用紧凑模式，不在出字中途自动折叠步骤。验收应同时测量正文、整条消息和滚动位置。正文强调继承正文正常字重，独立标题保留层级。此变更只影响呈现，不更改 SSE 或后端事实。实际回缩帧和回归结果见[流式排版抖动修复](../reports/2026-10-17-streaming-markdown-jitter.md)。

V2 pending先验证身份/令牌/版本，正式Route再解释当前回复为补充、更正、新任务、取消或含糊。
模型只读当前消息、目标类型/序号和缺项名。补充与更正必须指向当前目标，值从当前原文取，原resolver解析；原文封存与当前状态分开。
不完整更正先使旧条件失效；部分值复用原加密补充区和同一时间解析器，不绑定某个牌号或日期句式。
新任务关闭旧pending后以当前消息重新授权路由；取消复用原非执行取消合同。含糊或模型故障不执行，令牌与原TTL不会自动续期。
取消经过原文校验后投影CANCELLED_BY_USER，两个前端与会话保存均标为完成；真实错误仍优先判失败。

原 ScopeGrant 上界、其它Goal隔离、Execution预算、Evidence校验和引用仍强制；本旗不新增SQL、数据源或第二条记忆/编排链。
主体/文档选择与附件专用理解保持原路径。多条件/其它Goal更正、部分取消需进一步澄清，不悄悄执行其中一段。
本地.env/local YAML=true，代码/example=false；API重启生效。关闭新旗并重启恢复开工路径，保留数据和续接密钥。
协议与来源说明见[内部合同](../api/semantic_task_context_v1.md)和[ADR](../decisions/2026-10-15-semantic-task-context-v1.md)。

审查后的修复：合法低置信度候选不再走格式重试；SEMANTIC_REPLY_UNAVAILABLE 同时保留两端续接凭证和原到期时间。部分周期从当前目标的时间补充恢复，首轮已有条件和交错标识更正不丢失；共享时间解析器完整读取保存的 ISO 起止区间。原有次数上限与权限上界不变。

自动文件记录查询现在复用知识问答的 EligibleKnowledgeBaseResolver；授权不等于可执行，已删除、未确认、未发布、停用或索引不可重开的库不得混入自动快照。过滤只收窄原 Grant，不能扩权。显式选择仍严格校验原资料；`routing.knowledge_base_eligibility` 只记录候选/可用/排除数量。出现资料源故障时直接解释资料状态及下一步，内部请求编号与原因码继续保留在处理详情。详见[本次修复与验证记录](../reports/2026-10-15-semantic-task-context-integration.md)。

### 2026-10-17：Executor 方法恢复和结果字段绑定

`FF_V2_GOAL_EXECUTION_ADAPTIVE_RECOVERY_V1` 在原执行反馈的一次请求级恢复中，允许明确发布支持的
知识检索工具把多库读取改为串行；业务查询原文、授权范围、快照、期限和总调用预算保持原值。
空结果、权限/版本/业务条件/证据失败不触发恢复；原暂时错误持续出现时明确停止。
`execution.goal_recovery.retrieval_mode` 可核对恢复方法，不记录正文或参数值。

`FF_V2_GOAL_RESULT_BINDING_V1` 为原 Goal 编译器补充依赖载荷类型检查。生产知识检索工具首先支持
文档目录的 identity 字段绑定：库、文档、Release、revision 和内容 hash 必须与消费者当前授权及
快照吻合。文档身份只转成内部精确 file_id 过滤，不改用户 Query、Grant 或增加数据源。
每库只支持一个精确文档，多个文档明确报告不支持；上游失败、空结果、身份/版本错误阻止依赖步骤，
独立目标保留原结果。引用、Membership、Evidence、Analysis 和交付仍使用原链路。

两旗代码及 example 默认 false，本地 .env / local YAML 为 true，API 重启加载。
前者依赖执行反馈，后者还依赖文档目录；关闭分别恢复原样重试和独立知识检索。
这不提供自由 Query 改写、SQL 字段映射或任意跨工具业务参数传递；内部合同见
[执行反馈](../api/goal_execution_feedback_v1.md)及[Execution ADR](../decisions/2026-10-17-goal-execution-contract-recovery-binding-v1.md)。

### 2026-10-17：目录依赖的完整交付与取消

目录返回身份、后续检索消费 file_id 后，还必须完成目录核验及内容证据准入。
现有 `FF_V2_GOAL_RESULT_BINDING_V1` 开启时，符合条件的目录→知识回答使用显式
Evidence view v5、Analysis request v5、Delivery request v4；原独立目标版本不放宽。
新版本保留原依赖与授权，核对上游 ready 目录及消费者证据的库/文档/版本/hash，
经过原声明核验后由既有复合交付器输出。交付前重新核对目录证明，撤权或变化时停止。
目录项不生成事实引用，最终引用仍来自被核验的检索证据。

本地原开关为 true，示例与类型默认 false；关闭并重启只恢复原独立检索与交付路径。
源码更改需重启 API。详情见 [内部交接合同](../api/catalog_dependent_answer_v1.md)。
共享检索在授权等待返回、启动下一次模型调用前和最终证据返回前重验取消，覆盖并发及串行路径。
目录交付前复核当前授权和选择，比较请求/授权/批次/目录条目而非包含采集时间的快照 hash；
时间推进可以通过，撤权、文档版本或选择变化仍拒绝。业务交付会显式列出已经由 Evidence/
Analysis 保留的 missing_fields；这不等于数据库范围参数已接通，具体未完成项见
[范围查询提案](../decisions/2026-10-17-governed-order-range-parameters-v1.md)。
该修复不承诺强制终止已运行的同步提供商调用。

### 2026-10-16：Goal 聊天进度与介绍类交付

现有 Goal 入口的 Execution 与后续 Evidence／Analysis／Delivery 复用同一个 `ExecutionProgress` 观察器，经现有 `task_progress` V2 事件发送真实阶段。接线同时要求客户端协商 V2 与 `FF_V2_EXECUTION_PROGRESS_SSE_V1=true`（当前本地 `.env` 为 true）；前提是原 Goal 路由、执行及相应资料能力已启用。关闭该开关并重启 API 只回退进度事件，不改变授权、引用或答案核验。事件字段和五层职责没有变化，前端不解释模型隐含思维过程。

2026-12-17 更新。知识问答的[去重与结论顺序](../api/answer_view_model_v1.md#2026-12-17-知识问答去重与结论顺序)沿用原核验、引用和交付路径。复查时区分签名原文与用户展示副本。核对流式文字和历史视图的事实、引用与限制，不按引用首次出现的序号重新编号。回退时一并还原本批百分点陈述与交付排序，重启 API 即可，无需更新存量对话。

2026-12-16 更新。逐主体文档事实问答沿用原 Analysis 核验与 Delivery 投影。定点行查询要求同一修订、表、标题和列，且行与证据标识各自唯一。Analysis 按原表头核对完整单元格，无法唯一定位时交回既有候选与验证流程，复核失败不交付该候选。

Delivery 在 `goal_delivery_projection.py` 按已核验的结论、目标、主体和用户格式要求选择简答、分点、对照表或分节。多条结论、超过 120 字的长段和嵌套结构不强塞进同一表格单元。表格分组和文字展开共用 `knowledge_answer_blocks.py`，详见[知识问答的表格与引用](../api/answer_view_model_v1.md)。复合请求保留原签名正文，只有对用户展示时才应用新的排版。前端继续消费既有块和引用，无新增模型调用。回退时一并还原本批 Analysis 与 Delivery 改动并重启 API。

答案仍须经过原 Evidence／Analysis 核验边界；之后用现有 `answer_delta` 无损分段（默认最多 64 字符），客户端按实际帧刷新，流式表格只提交完整行，`done` 后补齐最后一行。等待区展开真实步骤，完成后折叠；进度高度变化时只在用户原本停在底部的情况下跟随，不打断历史阅读。界面耗时显示整数秒，诊断中的原始毫秒不变。旧历史表格不自动改写，需要重新生成才采用新的 Delivery 选择。API 重启生效，无数据迁移、索引重建或新开关。

### 2026-10-16：Goal 能力准入与一次只读恢复

`FF_V2_GOAL_EXECUTION_FEEDBACK_V1` 依赖原多目标执行及其传递依赖。编译器继续从同一 PlanExecutor 的发布清单选择能力；依赖目标只有在工具明确声明支持类型化依赖结果时才能排入计划，不能把忽略依赖当作串联成功。普通企业介绍和产品优势问题仍走一个知识 Goal，不按企业名称或用户句式增加路由分支。

启用后，纯联网请求可复用原 Web Primary，内部资源、历史材料和公网源授权继续经过原守卫。知识检索出现明确的暂时不可用或超时时，原调度器最多恢复一次；Chat 提供一个额外调用额度，执行器为所有初次调用保留额度，不扩大调用者预算。参数、Grant、发布快照和节点不变，每次调用重新走访问验证，退避和调用都计入原时间预算。空结果、读取失败、未知错误、撤权、版本变化和证据失败不重试。

`execution.goal_recovery` 只记录安全原因码、节点与尝试序号；最终 Batch 的 used_calls 包括全部尝试。持续失败明确显示检索故障，不要求用户改问法；成功仍须经过原 Evidence、Analysis 和 Delivery。原 V1 Delta 未放宽，通用字段依赖、未接通的分析适配器和未批准数据库模板不因此成为可用能力。

本地 `.env` 与 local YAML 为 true，类型和示例为 false，API 重启生效。关闭该旗并重启恢复原入口与单次执行，保留全部数据、索引和密钥。内部合同与可替换边界见 [Goal 执行反馈 v1](../api/goal_execution_feedback_v1.md)及 [ADR](../decisions/2026-10-16-goal-execution-feedback-v1.md)。

### 2026-10-16：知识回答稳定输入与阶段文案

当前 published 模型适配器对结构化提议、核验及理解请求显式使用 temperature=0（Ollama 使用 options.temperature），普通自由文本回答不受影响。知识 Analysis 的提议、单条核验和批量核验在调用内把 Evidence／subject／claim 编号转成稳定模型代号；返回值经原 schema 解析后恢复当前请求真实编号，再通过原主体、范围和独立核验。正文、文件版本、权限、引用身份不变，没有跨请求缓存或权限复用。

这是现有知识分析与模型访问能力内的缺陷修正，无新旗和合同字段；后端重启生效。前端依照实际 phase 显示思考、处理、整理回答，明确收到检索活动才显示检索。稳定性验收比较核心事实与文件／版本／定位，允许措辞变化；temperature=0 不等同于提供商严格确定性。三次真实请求的诊断、合成回归与尚未完成的真实模型验收见 [聊天源代码研究及修复记录](../reports/2026-10-15-chat-bubble-source-study.md)。

### 2026-10-17：聊天正文显示节奏

SSE 的 `answer_delta` 仍立即进入消息状态与持久化路径；网络分帧不保证用户看到逐字输出。前端 `MessageBubble` 通过 `useStreamingText` 复用原 `createTypewriter`，只对当前活动的普通助手正文按每 20 毫秒约 3 字显示。收到 `done` 后继续显示队列尾部，期间延后最终 `answer_view` 与复制操作，避免整块替换未显示完的正文。显示变化通知原滚动容器，保留向上阅读时停止跟随的规则。

自动跟随使用即时滚动，避免每次出字重启平滑滚动动画；用户主动点击“到底部”或目录定位仍可平滑滚动。聊天容器固定滚动条占位，避免长回答溢出时改变正文宽度。长回答浏览器回归检查逐帧底部距离、滚动方向、正文宽度，以及用户向上阅读后保持位置。

历史消息直接显示；减少动态效果、错误、中断、消息替换或离开活动消息时取消队列并使用当前权威文本，组件卸载清理计时器。表格与公式仍由原安全 Markdown 渲染器处理，业务查询／分析卡片沿用原展示方式。该修复只涉及前端展示，无新增服务端能力、旗、SSE 字段或引用映射；回退时恢复 `MessageBubble` 的直接正文绑定并移除本次展示节奏与滚动通知即可。验收覆盖突发 SSE、提前完成事件、最终结构化视图、历史、错误及消息隔离；真实模型与代理网络仍需在运行环境另行验收。

### 2026-10-17：受管产品与订单日期范围查询

负责人批准范围查询 ADR 后，原订单 Goal 可通过 `business_order_range_lookup` 消费确定性产品、
订单日期和请求字段。编译器把参数封存在执行节点；原 DbService 执行固定 SQL，授权在查询前后
及 Evidence 准入时重新核验。业务 Evidence/Analysis/Delivery v2 保留订单头和商品明细两种粒度；
订单总额只展示一次，缺失采购/成交方式字段明确报告，不作计算或替换。

开关 `FF_V2_GOVERNED_ORDER_RANGE_LOOKUP_V1` 默认 false，本地 true；需原订单、范围槽位和企业授权。
关闭并重启恢复原范围不可用路径。当前本地档案为 validation_snapshot，且受管 Query Catalog 为空，
故新工具不会注册。代码通过测试不代表原始销售库已经接入；不能用 LF 的无结果触发原始库回退。
完整参数、权限、质量检查、版本和验收说明见 [范围查询合同](../api/governed_order_range_v1.md)。

### 2026-10-17：业务证据可用性与完整性

订单工具执行 ok 只表示调用成功。原 `missing_fields` 和 `RESULT_TRUNCATED` 沿 Evidence、
Analysis 到 Delivery 保留；合成交付对这些已知不完整结果使用原 partial，并保留可用记录与原引用。
截断说明明确其不代表全部记录、不能据此作全量汇总。来源更新时间未知单独展示，不猜成订单日期缺失。
完整报告不能使用这些业务条目或带 `KNOWLEDGE_ANSWER_INCOMPLETE` 的知识答案作为完整前提；
使用原 blocked 原因，不执行后续报告生成和存储。无缺项的原订单与报告流程不变。

这是既有合同内的状态消费修复，无新开关、查询、模型调用、配置或公开 SSE 字段；本地代码需重启 API 才生效，
本批未重启或部署。回退仅撤销本轮派生判断、合成状态、报告依赖过滤及截断文案，保留其它任务已有修改。
缺失原因、集合完整性和阅读投影的新合同仍待审，见
[合同差异](../decisions/2026-10-17-evidence-completeness-and-reading-view-v1.md)与
[实施记录](../reports/2026-10-17-evidence-layer-interface-review.md)。

### 2026-10-19 历史实现：独立销售报告查看页（已被本日受控数据看板替代）

`/sales-bi`是前端对既有正式销售报告的独立只读消费者，沿企业系统登录和`report.read`守卫。
列表只请求`/api/reports/center?family=sales_standard_v1`的已生成、未归档报告；预览通过既有
`preview.html?revision=N`绑定所选版本，后端继续复核当前权限及快照完整性。页面不生成报告、
不直查数据库、不调用模型、不新增指标，也不把最多20行的明细预览当成全集。

iframe使用空sandbox与no-referrer；身份/授权版本变更、刷新、失败和卸载清除旧正文并取消旧请求，
迟到响应不得回填。刷新是重新读取已生成快照，不是重新查询业务。无报告、无权、失败和完整性限制
分别显示，不填写样例数字。此展示页不需要新增后端运行开关，也不代表实时BI/保存筛选合同已实施。

负责人确认8765的DateResearch贸易看板只增加新标签入口，指向企业系统5173的本页面。
该站不接收企业正文或凭据，不改CORS、代理和原有hash。撤销页面路由/组件及该链接即可回退，
原报告、授权和贸易BI均保留。技术验证与业务未验范围见[首批记录](../reports/2026-10-19-sales-agent-batch-a.md)。

### 2026-10-19追加：免登录的开发快照展示

负责人当时明确开发阶段先查看已有销售快照，无需账号密码。该历史预览入口为
`http://127.0.0.1:5173/development-sales/index.html`，8765仅提供新标签链接。
这是显式导出的本机静态展示文件：来源为既有`validation_snapshot`的LF_CESHI历史销售对账报告，
只展示已校验且期间在冻结数据截止内的报告；保留来源、期间、截止与限制，不查询实时业务库。
其生成工具复用既有完整性读取、ReportRenderService与HtmlReportRenderer，明细行不发布，
输出仅在本机`apps/web/.audit/development-sales/`，由既有忽略规则排除提交。
Vite仅在开发服务时将`/development-sales/index.html`及`report-N.html`映射到该目录；
文件名使用严格允许列表，生产构建不复制这些数据，也不开放任意本地文件的新路由。

静态页不携带账号、令牌或原始快照，不调用企业API，不计算新指标；刷新只重读已导出的文件。
企业`/sales-bi`及报告API继续沿原登录、能力与资源授权，未作匿名放行。
移除开发预览文件并恢复8765原链接即可回退；不需修改数据库、运行profile或重启API。

此后负责人确认正式 LF 动态查询沿企业登录，Agent 与 BI 共用受控数据服务；该最新方向及实现如下。
历史静态文件保留既有导出性质，不能当作当前 LF2024–2025 API 的回退源。

### 2026-10-19：同后端受控数据模块与销售 BI（已启用，真实登录业务验收待完成）

销售 BI 已接入负责人确认的桌面六卡布局，复用现有主题 tokens、筛选器、ChartPanel、明细和证据组件。
`FF_V2_SALES_BI_SUMMARY_V1` 在 Analysis 节点的结构化查询分支扩展 `registered_formula`，
仅计算同一授权范围内已验证的完整月度证据。均值、峰谷、期间/季度比较在 Analysis 生成并由快照校验；
Delivery 选择/格式化既有结果，前端不重新计算业务指标。普通聊天和报表窗口不接入这组公式。
本地 `.env=true`，示例 false，需重启 API；关闭并重启恢复原合计和通用渲染。
卡片月份和季度点击会重新走原查询鉴权；缺比较/零基期明确不可用，币种未确认继续保留限制。
口径、测试和移除边界见 `docs/decisions/2026-10-19-sales-bi-monthly-summary-v1.md`。

数据中台首批位于现有 API 的独立应用模块。Agent 沿原自然语言 Query Routing；BI 使用
`GET /api/data/query-rules` 取得获准规则，以 `POST /api/data/sales/query` 提交规则版本、当前 `definition_hash` 与完整月期间。
`ControlledDataQueryService` 经 `QueryEnvelopeService.build_data_query` 创建独立的
`structured-data-query-envelope.v1`，无聊天会话或记忆读写，不把参数拼成自然语言再交给模型。
结构化选择的 hash 绑定原 RoutePlan、ScopeGrant、Execution 输入和后续展示来源；
随后复用现有授权服务、RoutePlanValidator、LF Primary／tool 和 Evidence → Analysis → Delivery。

当前只公开三个 LF 销售月度规则：`sales_order_count`、`sales_amount_total`、
`sales_actual_payable_total`，支持 `[2024-01-01, 2026-01-01)` 内的完整月范围，单次一指标。
指标到内部 catalog 的映射与 Agent 共用；状态过滤、表字段含义、单位、只读 SQL、预算、取消、
schema fingerprint 与质量门禁沿已有实现。未知客户／产品维度、任意 SQL 和其他来源没有因此开放。

自然语言 V2 理解中的明确单个 LF 销售指标，在规则访问与 LF analytics 两开关开启时，
经同层严格单目标投影进入已有 LF Primary；保留原理解 artifact 和唯一服务端上下文。
时间槽和时间约束必须与原查询按同一数据来源时间基准解析一致；RD、知识选择、历史引用、
多目标、未知条件及报告／导出仍保留原路径。规则权限在确定性业务标识裁决后、发放执行授权前检查。
关闭规则访问开关停止新投影，不移除持久化历史的权限限制。

`/sales-bi` 现沿 `business.analytics.execute`，页面使用现有设计样式、规则与月份筛选，直接渲染
`AnswerViewModelV2` 的指标、图表、表格、引用和限制；没有先生成完整报告的步骤。
默认期间为 2025 年全年，进入页面只加载规则，等待手动查询。规则切换、期间变化、身份／授权版本变化时清理结果并取消旧请求；
返回的规则、版本、定义 hash、期间和来源不一致时停止展示。查询后没有定时轮询。
窗口重新获得焦点／恢复可见时复核权限与规则元数据，10 秒超时；未变化时保留原结果及图表组件，
撤权、停用、定义或授权版本变化／复核失败时清空并取消旧请求。复核不会自动重查业务数据。
负责人于 2026-10-19 确认 LF 销售金额为人民币：销售额与实际应付金额的新查询使用指标定义 v2、CNY 和确认状态；
原 v1 指标及非 LF 来源仍保留原口径。币种只从已验证证据传递，不执行换汇、不追改历史快照；规则定义 hash 随新定义变化。
新 LF 标准报告的 `_metric_sources` 同样使用现有 LF 指标选择器，为主窗及比较窗传递当前金额 v2/CNY；
订单数与物流指标仍回落到原定义。历史快照读取、导出和 ad-hoc 的既存 Analysis 引用保留显式版本，不重新选当前定义。
网络会话生成标准报表时，sidecar 和带 `report_window` 的 Execution 输入保留原 QueryEnvelope V3 引用及完整网络绑定 hash；
不能把 V3 改标成 V1。标准报表首批未包含普通 inline；随后为修复实际聊天结果失败，
[普通分析兼容增量](../decisions/2026-10-20-inline-analytics-network-v3-compatibility.md)补齐了 Execution 输入、
精确 QueryEnvelopeV3 codec 及当前 StateV4 的接收。原 network context 全部进入 hash，旧 StateV3 仍仅 V1；
ad-hoc 范围不扩大，权限、来源、期间、版本和 hash 校验保持不变。
该兼容沿既有标准报表开关生效，API 需要重启才能加载代码；回退仅撤销两个校验点，不删除报告或审计，
但旧校验器可能不能重放新的 V3 执行输入。批准范围与证据见[兼容修补](../decisions/2026-10-20-standard-report-network-v3-compatibility-proposal.md)。
标准报表默认分析事实预算与既有 64 节点上界对齐，完整月报的日趋势不会再因旧 24 条默认值必然超限；
每节点单行／单观测仍双重校验，显式注入预算优先，token／时间超限仍拒绝。只回退该默认预算为 24 会恢复月份级拒绝，
不改动已生成报告；这项配置修复与 V3 引用兼容分别验证、分别回退。
标准报告的精确时间能力按服务器查询目录的实际数据库槽位检查，不能把连接池中任意一个
Oracle 的能力当成所有槽位的能力。调度器保留旧工具布尔能力声明，同时允许 LF 工具按请求检查；
目标槽位缺失、不支持或目录不可用时返回执行拒绝。编译后的实际 SQL 槽位在业务查询前再次检查，
权限与实时来源闭包核验保持原顺序。该修补无需新开关或迁移，重载开发 API 后生效；
回退只撤回 executor/tool/PlanExecutor 的能力查询改动，会恢复原包装器导致的标准报告拒绝。
Oracle 对请求级 LF 目录的固定防御校验复用 `domain/db/sql_builder.py` 中的既有编译器和
canonical 参数校验，接受同一五模板的日期与带时区精确时间形状。ID、数据库槽位、结果别名、
行数/时间/字节预算仍逐项严格核对；任意 SQL 或混合/无时区时间参数不能通过。
这一步发生在建立业务查询连接前，不替代上游权限、来源闭包，也不改变只读事务、取消和结果字段校验。
无需新开关或迁移；重载 API 生效，回退本次共享 validator 与 Oracle 调用点后，精确时间报告会重新拒绝。
历史 V3 报告投影的 `source_version` 展示值固定为“2024-2025”，不等于规则元数据的技术 profile_version；
来源一致性应核对冻结 DataProfile 的完整 ID/schema/revision/hash 和 source binding versions，再分别核对指标版本、单位与授权范围。
不能通过展示字段相等或不同推断底层来源等价，也不能把旧金额指标追认为当前 CNY v2；本地核对证据见[综合方案](../plans/2026-10-19-enterprise-agent-integrated-execution-plan.md)。

控制台查询目录新增规则权限面板，复用来源／人员／部门授权与正式 capability 管理。
本期新增 canonical `DATA_QUERY_RULE` 资源及持久化启停状态：来源授权与规则授权必须同时成立，
正式超级管理员派生全规则，用户名 `admin` 不构成放行依据。启停、授权和撤销使用 revision/CAS、
有效期与不可变审计。LF Primary 和 tool 在查询前及结果返回前检查当前权限，覆盖直接工具消费者；
HTTP／Primary／tool 已接访问审计，审计写失败停止交付。最终同步审计套 18 例通过，
HTTP 正常授权、查询前／后审计失败与定义冲突已有测试覆盖，真实登录请求的审计闭环仍单独验收。
规则面板区分 `source_ready` 和 `ready`：来源正常但定义过期时可确认当前定义后重新启用；来源未就绪仍禁止。
现有权限说明接口接纳 `DATA_QUERY_RULE`，显示目标人员的功能权限、来源与规则交集、实际继承来源及有效期。
规则定义 hash 还绑定实际 SQL template／执行槽位摘要；历史 ad-hoc 销售报告按 artifact query_specs
重查当前规则。历史 Analysis read／route 与已保存 V4 standard／scheduled／ad-hoc 的列表、预览、导出
也通过共享 typed 规则 helper、当前 scope revalidator 和中央 report artifact authorizer 复核；无法确定
LF 规则则拒绝，flags 关闭但有历史权限时仍挂 guard。该封口已通过包含 HTTP 的历史结果定向回归，
不能把旧结果复用当作撤权后的查询后门。

运行装配在 Container 末尾调用 `configure_data_platform`。`ExactLfRuntimeClosureProvider.published_profile`
只校验精确本地 profile／binding／gate，不访问 Oracle；缺失或损坏时规则显示未就绪，
保留历史权限限制并允许无关 RAG 初始化。真正查询仍校验当前 grant 和只读 Oracle schema。
Primary 的同步 schema 预检已移入受限 worker；调用取消后仍占用物理探测配额至驱动结束，最多四个，
并沿用执行超时预算及 Oracle 驱动超时，防止慢连接阻塞异步事件循环或取消后无限累积连接。

新配置为 `FF_V2_CONTROLLED_DATA_API_V1` 与 `FF_V2_DATA_QUERY_RULE_ACCESS_V1`：代码默认关闭，
根 `.env` 本地意图均为 `true`，安全示例为 `false`，local/example YAML 为审计镜像。
前者依赖后者、LF analytics、QueryEnvelope／RoutePlan／ScopeGrant／Analysis／Delivery 及资源授权 enforce；
后者依赖企业资源授权与 `20261019_0055` 迁移。API 关闭后新入口不可用；
一旦存在规则历史，管理开关关闭也不会把同一 LF 查询恢复为更宽旧授权。

修复批只读复核发现实际状态库已为 `20261019_0055`，该变更不是本次修复执行；隔离副本 integrity／外键检查通过。
8765 企业销售入口现指向 `http://127.0.0.1:5173/sales-bi`，原贸易页面保留；入口原文件已存本地回退副本。
真实 LF 2025 年三项只读聚合均返回 12 个月，schema 校验通过。前端全量 1077 tests、7 个模拟 API 浏览器场景通过；
后端 7580 项分组完整执行，九项旧测试／fixture 问题修正后已逐一复验通过，十项明确跳过；原始结果与复验分开保存。
已重启 API，并在进程中断后于 14:24 恢复；15:09 再次只读核对健康／就绪通过，实际 OpenAPI 已加载新合同，匿名数据接口返回 401。
真实 admin 登录后的两端同值对账仍须单独验收，不能用数据库直查或模拟接口测试替代。
备份、迁移、重启、运行验证和保留授权历史的回退步骤见
[本批实施记录](../reports/2026-10-19-controlled-data-platform-implementation.md)。

### 2026-10-19：销售报表期间与渐进交付增量

已批准的 [销售交互 ADR](../decisions/2026-10-19-sales-report-interaction-runtime-v1.md)
继续使用同一五层主链，不新增 Router、会话记忆、数据源或任务调度器。
`ReportRequestResolver` 在销售报表开关启用时产生显式 V2 期间与 Plan；当前多目标路由入口也接入同一 resolver。
原始用户的明确期间、只要报表和不要报表优先于改写上下文。源文件名不等于生成报告的意图。

标准编译器把 V2 主期、比较和真实日/月趋势送入原 PlanExecutor。主期超档案覆盖拒绝，不换数据；
比较期不可用或辅助应付的已声明执行故障可以保留可独立核验主期。权限、策略、引用和 hash 失败仍关闭。
Evidence/Analysis 仍负责数字、计算与充分性；Delivery 不重新查询、推断币种或计算增长。

核验完成后通过版本化 `ReportDeliveryObserverV1` 发布 pending AnswerView；只向显式协商
`report_delivery_progress_version=report-delivery-progress.v1` 的新客户端发送 report_summary。
HTML 渲染在受限等待的 worker 中继续，45 秒超时；失败只使制品失败，保留原核验摘要。
最终报告与摘要绑定同一个 ReportSnapshotV4。普通 inline 分析入口没有因此获得任意滚动期间能力。

任务状态复用原 report_jobs JSON，不保存摘要/业务数据。当前 dialogue store 刷新时按 actor+session
恢复原任务，完成后使用原 by-request 受控入口；主动停止通知同一个 ExecutionCancellation，断线不通知取消。
换身份、撤权、原 grant 过期都不能恢复摘要或重试。失败重试只渲染进程内保留的同一核验快照，
不再调用 SQL/模型；最多三次含首试，最多缓存八份且随原授权到期。进程重启后运行任务明确 interrupted，
没有引入新的持久执行恢复承诺。

开关 `FF_V2_SALES_REPORT_INTERACTION_V1` 默认 false，根 `.env` 本地意图 true；依赖标准报表、
execution progress SSE、delivery view SSE 及原控制面，配置变更需 API 重启。设 false 并重启回退 V1 主路径，
历史制品仍按当前权限读。销售模板 2.7.0、共享物流模板 1.1.0 在线先摘要/KPI/趋势，正式导出保留简化封面；
暖白雾蓝仅应用报表，气泡不变。本期/比较期单行汇总已由 KPI 展示，不再伪装结构分布页；表格导出保留完整数据。

字段/端点与限制见 [交互合同](../api/sales_report_interaction_v1.md)，自动测试与真实业务验收状态分别记录在
[原需求执行记录](../plans/2026-10-19-sales-conversation-report-rules.md)。

2026-12-09 已在标准报表入口补充期间澄清、专题和调查的准入检查。Supervisor 对识别出的工作方式留存与计划绑定的内部记录。合成订单已按客户所属销售区域通过统计算子核对；当前受管销售来源只发布月份维度，正式区域查询仍需要授权字段绑定。加载这些代码需要更新运行实例，既有报表开关沿用原配置。实施进度及运行边界见[报表 Agent 执行计划](../plans/2026-12-09-report-agent-execution.md)。

报表子 Agent 使用 `FF_V2_SUPERVISOR_REPORT_SPECIALIST_V1`，默认 false，依赖 `FF_V2_BOUNDED_SUPERVISOR_V1` 和 `FF_V2_GOVERNED_STANDARD_REPORTS_V1`。标准报表沿原数据链交付制品。销售专题和有界调查可通过单份会话 CSV 在聊天内交付，上传与全文分析分别依赖 `FF_V2_OFFICE_TABLE_PROCESSING_V1` 和 `FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1`。调整开关须重启 API，置 false 并重启可恢复原委派和附件分析方式。

上传本期、上月及可选上年同月的逐单记录后，可问“给总经理一份 2026 年 7 月简报，解释华东对整体变化的贡献”，或“2026 年 7 月销售为什么下滑，有必要就按客户查”。后者先核对比较方向，再选取贡献区域，按明细可用性检查订单数、平均单额和客户变化。每次使用同一版本文件的已授权证据，各项比较在 Analysis 内按上一步结果执行。数据只能支持贡献定位时，正文列出待核查的经营原因。无附件时仍须满足业务数据源的字段和历史绑定。

逐单表使用 `sale_date,order_id,sales_amount_cny`，地区和客户分别使用 `customer_sales_region,customer_id`。汇总表使用 `sales_month,sales_amount_cny`，可按客户销售区域每月一行。日期为 YYYY-MM-DD，月份为 YYYY-MM，金额单位为人民币元。中文表头见[输入合同](../api/report_request_plan_v1.md)。每次计算最多引用 256 个已准入的证据片段，含表头。附件范围、文件版本和引用随报告保留，区域取自该期间的订单或汇总行。

### 2026-10-20：普通追问保真与断流后的用户消息

普通追问沿既有共享 ContextPacket 规划；QueryPlan 提示要求插入式消歧，句中指代保留并加括注，
不改变原保真函数、一次规划预算或失败澄清。原文交给普通回答模型，消歧后的问题仅作参考，
不让上一轮完整问题覆盖本轮数量、概括等要求。代码重启 API 生效，无新增开关、迁移或模型用途。
当前日期/星期/时刻快捷回答也只判断本轮原文；追问核验上一条日期并要求不同回答形式时，不能因消歧参考仍是日期问题就重复整段日期。
纯当前时间问句继续使用QueryEnvelope的received_at/timezone和原窄匹配；开关关闭或没有envelope仍沿原普通回答路径。

普通聊天断流后，primary 会话将原 pending 用户消息标 failed、释放锁，不虚构完成的助手回答。
刷新恢复的 failed 用户行现在显示未完成；尚读到 pending 快照且无本地提交时显示状态待确认、提示刷新核对，
不显示虚构运行状态或自动重发。MessageBubble 复用原样式，不新增轮询或任务恢复机制。
真实公开合成配对、在途刷新、未完成门禁与局部回退见[持续执行记录](../plans/2026-10-19-enterprise-agent-integrated-execution-plan.md)。

### 2026-10-20：物流月度数据接入共享查询

负责人确认仅将现有 `shipment_count`、`delivery_quantity_total` 接入与销售相同的规则目录和五层链。
`/logistics-bi` 展示货车图标的双指标运营总览，复用现有筛选与权限生命周期，以 `logistics-data-query.v1` 分别调用
`POST /api/data/logistics/query`；服务按既有指标映射绑定 `logistics_shipment`、精确 LF 物流闭包及
`express_db` 只读源。结果为 `logistics-data-result.v1` 加原 AnswerViewModelV2，物流不套销售描述统计。
Agent 的严格完整单指标 V2 路由进入同一 LF Primary/工具，不新增检索、SQL 或记忆路径。
页面按“期间票数与吨数 → 两张独立月度趋势 → 月度明细 → 来源和限制”排列，
全部使用 Delivery 已验证值。任一查询失败或任一规则授权/定义变化时清除整组结果；
查询失败日志仅记录内部状态与定位信息，不输出 SQL、凭据或业务行。

开关 `FF_V2_CONTROLLED_LOGISTICS_DATA_V1` 默认 false，本地 `.env=true` 已重启；依赖原受控 API、
来源/规则授权及只读 LF 前置条件。关闭并重启停止新物流入口与投影；已有物流状态、grant 或访问审计时，
继续在 Routing/Primary/工具、历史 Analysis 和报告读取处复核规则，禁止绕过，销售来源独立判定。
运单明细、成本、跨源关联和物流标准报表仍不在本批范围。

真实只读汇总和独立对账、schema 指纹与配置就绪已通过；14:55 的两项真实 HTTP 查询均已交付，
负责人确认 BI 两项显示正常。Agent 的真实登录同值验收仍待完成。
此前一次配送量 HTTP 503 未稳定复现，安全诊断已启用；不据一次重试成功宣称已定位该次失败。
入口、合同、回退和原始验证证据见[物流接入记录](../reports/2026-10-20-controlled-logistics-data.md)与
[边界 ADR](../decisions/2026-10-20-controlled-logistics-data-v1.md)。

### 2026-10-20：月度聊天解释与流式交付

销售聊天 V1/V3 与 BI 共用 `sales_bi_summary_v1` 的已验证月度计算。Delivery 先给出期间规模、
峰谷、阶段变化和已知限制，再展示图表与精确明细；不据月度数值推测价格或客户等原因。
说明来自同一 Verified Snapshot 的受控投影，整段文字、计算、证据和引用通过闭包校验后，
以既有 `answer_delta` 分段发送，最终 `answer_view` 保存同一说明。前端逐字显示不延长后端任务。
普通销售合计路径在开关关闭时保持原行为。配置边界和回退见
[月度聊天解读 ADR](../decisions/2026-10-20-monthly-chat-explanation.md)。
### 月度聊天解读（2026-10-20）

2026-10-26 补齐数据旁的本地说明：在既有 composition 开关启用的月度回答中，
补充指标和季度对照后显示对应说明，月度趋势说明跟随图表（无图时跟随明细表）。
Analysis 只使用已核验计算和已有峰谷/阶段说明，Delivery 只排序；零/负季度基数不作增长率解读。
仍复用 SummaryBlock、原计算/证据/引用绑定，旧消息不重写、单句请求不扩写，云端外发策略不变。
本机已重启加载；本地回归、合成页面及负责人单次授权的真实年度销售请求均已验证。
三类说明可见且刷新保留，精确合计、12 行数据和 12 条引用保持，汇总外发继续拒绝。
本次未重发问题，SSE 响应体读取失败不计为逐事件验证通过；详情见下述 ADR。

在五层主链的 Analysis 内，精确计算完成后，可选
`FF_V2_ANALYTICS_EXPLANATION_V1` 通过现有已发布 answer 模型提出解释候选并独立核验。
它只读原分析快照和 Routing 已解析问题，最多两次调用、共 40 秒，无查询、重试或第二份记忆。
Delivery 复用 SummaryBlock 和原 SSE，前端只渲染。
关闭开关并重启 API 即恢复确定性数据摘要；原快照与数字不变。
本地 `.env` 为 true，示例默认 false，需同时启用月度汇总与网络模式。
当前数据库来源禁止发往云模型，因而智谱云端会显示明确出网限制并保留本地数据摘要；
这不等于模型解读已在云端验收通过。内网模型也须经过现有权限及来源核验。

负责人曾批准单指标月度汇总外发验收，随后限定许可仅适用于本次提问，现已用完。
后续本地数据外发仍拒绝，不因旧许可或请求绑定自动获得授权。机制保留但不开启：`FF_V2_ANALYTICS_SUMMARY_EGRESS_V1`
（依赖 analytics_explanation_v1）后，Analysis 将本次已验证月度事实投影作为独立
analytics_summary 来源传给原出网控制面，原数据库记录仍拒绝。控制面逐次核对提示词哈希、
模型目的地、当前查询规则/权限、源版本与授权期限，并原子保存摘要审计后发送。
关闭该开关并重启即可恢复原汇总出网拒绝；同时关闭解读开关则恢复确定性数据摘要。
当前 .env 解读开关为 true、汇总外发开关为 false，API 已重启恢复拒绝；两项示例均为 false。
后续保留本地核验摘要、图表和数据，云端解读明确降级；过去真实模型与页面验收记录保留。

本轮已重启并完成真实验收：年度问题保留核验通过的解读并明确删减无依据内容；只要总额时
正文收敛为一句话。核验模型逐段给出受控原因码，部分通过时交付 partially_verified，
全部不通过才回退摘要。两种请求均保留准确的 12 行数据和合计，复用既有 answer_delta；
短正文可单帧。页面刷新后结果和终态保持正确。详见月度解读 ADR 的验收记录。

### 2026-10-20：Delivery 结构化增量传输（2026-10-21 已加载）

`DeliveryViewCollectorV1` 在原完整视图核验后，通过只读 `delivery_chunks` 投影正文、指标、完整行和完整图表时段，
沿同一次 POST/fetch SSE 发送独立 `delivery_chunk`；最终 `answer_view` 仍一次，之后 `done`。
这是 Delivery 的传输扩展，不是 Analysis 未验证输出，不新增工具、数据库查询、记忆或模型用途。
引用使用原 Evidence Citation 身份；V2 金额保持 Decimal 字符串。前端严格检查身份、顺序、内容与最终视图一致，
请求内草稿不写正式历史；停止/失败保留已接收内容并禁用正式导出。图表缺合法固定轴范围时，
先按完整时段提供等价表，完整后显示原图形；不编造轴或改变 V2 图形白名单。

仅 `FF_V2_DELIVERY_INCREMENTAL_SSE_V1=true`、原最终视图开关开启且请求显式协商 `delivery_stream_version` 才启用。
typed/default/example 为 false，本机 `.env` 与 local YAML 为 true。2026-10-21 本地 API 已重载，
当前进程接收协商字段并真实发送 delivery_chunk、最终 answer_view 和 done；年度销售查询已通过页面验收。
关闭新开关并在交接后重载，回到原完整视图/文本路径，无需改表、索引、Embedding 或权限。
智能对话外围恢复原字体、独立会话栏、输入区和主题；仅回答区域保留报告排版。
详见 [合同](../api/delivery_stream_v1.md)、[批准 ADR](../decisions/2026-10-20-agent-structured-stream-proposal-v1.md)
及 [同一执行方案的本批证据](../plans/2026-10-19-enterprise-agent-integrated-execution-plan.md)。

### 2026-10-21：聊天内容组合与桌面分析呈现

`FF_V2_ANALYSIS_DELIVERY_COMPOSITION_V1` 在现有 Routing 的 AnalysisDirective 选择点，
按已解析的问题填入既有 `requested_output_shapes`，不改变指标、时间、SQL、权限或来源。
普通总额问题选择 answer，明确分析/情况/趋势问题选择表图，显式表格要求保留表。
结构化 BI 入口维持原形状；正式报告仍走原报告入口。没有第二条编排或新增模型调用。

Delivery 在原 V2 聊天投影点结合该字段、核验后的计算结果和数据视图决定阅读顺序。
简答保留所问的合计或期间比较。比较只展示核验通过的值，基期为零时不补变化率。
没有核算结果且只有原始核验表可回答时保留该表。表格为主时先展示结论和必要提示，
随后直接展开表格。趋势为主时先展示主指标，再展示图和配套明细，补充指标与季度对照按需展开。
折线要求至少两个连续且同一行期间一致的观测，混合单位仅允许已有分指标切换的月度视图。
图表可用时折叠它绑定的明细表，详细模式保留展开。图表不适用或区块额度不足时，
完整表格保持可见并记录降级原因。不得截行、补零或为放下图表移除限制与来源。
必要区块仍超额时拒绝交付。历史转报告先按冻结区块数量还原，旧版仅在原策略逐节一致时可重放。

同年上下半年对比先给出核验期间的年份、指标名称、两期值和差额，变化率以核算结果为准。
比较结论已经说明不能据此判断业务原因时，省去重复的通用提示，保留实际限制和核验告警。
主指标和核心发现绑定的计算项、证据完全相同时，标准模式将对比中的重复发现折叠，详细模式展开。
已保存的早期比较仍按原模板复核标题和正文。桌面回答中销售订单计数统一显示为“单”，
物流运单计数显示为“票”，不变更接口中的单位代码、精度和引用。

月度段落逐字来自受控模板或受支持的 Explanation kind；不把 Calculation 伪造成 VerifiedClaim，
也不把月度涨跌写成客户、产品或价格原因。未通过的模型段落继续移除。
每段仍核对完整计算/Evidence/Citation 绑定；前端只渲染现有块及标题，不从正文推测业务结构。

开关 typed/example 默认 false，本机 `.env` 与 local YAML 为 true，依赖月度摘要、受控数据与 DeliveryView。
关闭并重启恢复此前完整投影；新旧历史均可读取。新前端只按桌面端维护，未重新添加手机适配。
原 `FF_V2_ANALYTICS_SUMMARY_EGRESS_V1=false` 保留，本地 API 日志实际记录 egress_source_denied，
结果使用本地已核验摘要；此轮不等于云模型业务解读验收。详见
[内容组合决策与证据](../decisions/2026-10-21-analysis-chat-composition.md)。

### Adaptive Analysis Delivery V1（2026-10-21）

本次实施继续沿既有 LF 五层节点，使用原组合开关：Analysis 节点为聊天生成计算结果的 metric_set DataView，
并在 AnalysisOutputEnvelopeV2.findings 中复用 VerifiedClaimV2 保存核验后的发现；原事实快照不变。
Explanation 继续复用原模型用途、票据与外发守卫，接受的解读通过稳定前提 Claim 关联；拒绝段落不进入发现。
Delivery 在原投影点选择简答、概览、期间比较或报告，前端不计算、不按指标前缀替新结果决定主次。
旧消息保留原投影兼容。结构化实时与历史回答外层透明无气泡；V2 草稿按实际 SSE 到达展示，不定时播放正文。

同年上下半年必须有明确年份与完整全年范围；只使用原授权月度数据，在 Analysis 计算 H1、H2、差额和合法变化率。
历史分析转报告从同一 output/plan/catalog 得到全年窗口，冻结 ReportSnapshotV4；报告导出不重新查询或调用模型。
关闭组合开关并重载 API 后停止新自适应分析，已保存的新旧快照仍可读取；保留 Evidence、ScopeGrant 与权限重验。
具体验收状态以综合执行方案第 17 节为准，代码存在不代表真实数据/模型验收完成。

### Dynamic Analysis Agent V1：2026-10-21 Batch 0–1 合同边界（尚未运行）

负责人已批准总体方向，本次只完成基线收口和 Execution 内部 `execution.dynamic_analysis.v1` 合同定义。
`domain/agent_run/execution_loop.py` 冻结一步 Proposal、安全 Observation、PlannerRequest/Planner Protocol、
预算端口及精确 child Plan/Batch 回执；不会注册新工具、调用模型或执行循环。
Request/Grant/Runtime 延续原身份，子 ToolResult 不改挂 root Plan；StateV3/V4 与 Evidence 准入不放宽。

`require_planner_response` 检查该次实际输入的观察引用；`require_step_batch` 检查解析后子 Batch 的原身份和调用增量。
child Batch 表示本次 dispatch 用量，LoopSnapshot 才是跨 Step 累计；超时终态保留真实耗时但不得继续执行。
规划用途预留 `analysis_planning`、唯一主开关预留 `FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1`，均未注册或启用，
`.env` 和现有模型选择不变。未来真实装配时须补齐现有模型准入、网络门禁和完整开关配置；真实 Oracle 数据仍不外发。

已有 PlanExecutor 重复调用新建预算的缺口尚待 Batch 4 修复；本批预算 DTO 测试不等于运行修复。
半年比较的 V1/V2 resolver 已补全同年比较基准判定，但业务 Goal 尚缺 `descriptive_analytics` 工具接线，真实场景仍待完成；
本机 API 未重载，尚未加载此次修补。Windows 存储测试的 260 字符路径限制已隔离复现，短临时根下模块通过，存储业务代码未改。
里程碑 A（真实模型 + 合成实际查询动态循环）与 B（获准真实业务全链）均未验收。
当前状态/证据/局部撤回见[综合方案第 18 节](../plans/2026-10-19-enterprise-agent-integrated-execution-plan.md#18-dynamic-analysis-agent-v1-2026-10-21)，
合同见 [Execution Loop v1](../api/execution_loop_v1.md)；后续 Batch 2 需本批交付确认后开始。

### Dynamic Analysis Agent V1：Batch 2 受控候选编译（2026-10-21）

负责人已确认 Batch 1 并授权后续各批门禁通过后连续推进，原逐批等待要求解除。
原 `governed_analytics_execution_v2.py` 内新增纯候选编译入口：原服务器解析 InputV2 与候选重新校验后，
仅允许原单指标/版本/月维度，候选日期同时受原 Directive 与原 QuerySpec 限制，原来源、授权及行列策略不变。
返回既有完整 InputV2 和单节点 Plan；未装配到运行主链，不读存储、不执行查询。
请求 aggregate 仍拿到原月度事实，原 Analysis 负责期间合计，不新增 Execution 计算。

物理查询指纹使用实际日期参数、目录模板与语义/来源/权限/结果版本；忽略随机 input/spec/Step IDs，
避免旧 LF node.inputs 为空时错把不同日期视为同一查询。这里只定义身份，尚未实现运行缓存或循环。
实际调度时仍须用 CurrentDataQueryRuleAccess 在任何 Oracle closure preflight 前复核当前权限，
再保留原 scope binding、预算、SQL 白名单、Evidence 和 Citation 校验；编译成功不等于执行授权。
未新增开关/模型绑定或变更前端，具体测试与剩余缺口见综合方案 18.6。
## 2026-10-21：动态分析 Batch 3 当前边界

已完成独立 `analysis_planning` 注册与接入中心分配行、可信合成 producer/原 Artifact 证明、请求局部安全投影、
原模型发布/网络/强制哈希审计以及当前会话/查询权限复验。它只提出当前一步候选；本地替身传输通过不是实际动态 Agent 验收。
普通聊天模型选择不改变规划绑定，旧 release 没有规划用途仍可用；真实 Oracle 值及元数据不因此获得外发许可。
唯一主开关 `FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1` 默认 false，本机 `.env`/local 镜像 true，需要重启 API 才加载。
依赖独立已发布规划绑定与既有网络/查询控制；无 Scope 或权限时拒绝，不回退 answer/legacy。
完整动态 Loop 与跨 Step 同 Controller 的调度接入正在 Batch 4，Evidence/报告接线仍待后续门禁。
细节、技术证据、未验证项及精确撤回见[同一综合方案 18.7](../plans/2026-10-19-enterprise-agent-integrated-execution-plan.md#187-batch-3独立规划用途和可信合成来源本地技术门禁完成)。

## 2026-10-21：Step Loop 的当前运行边界

`DynamicAnalysisExecutionLoopV1` 已通过原模型传输至原工具调度的本地合成检查；模型供应商为
FakeClient，未取得真实规划模型里程碑 A，也未切换普通聊天主入口。
Step 间共享同一个原预算 Controller、ScopeGrant、取消信号和绝对 deadline；每个实际子查询保留自己的
Plan/Batch/ToolResult 身份，下一轮只接收已经实际返回的安全 Observation。

工具调度仍经原 PlanExecutor 注册表，类型化调用复用 ExecutionNode，结果复用 ToolResultEnvelopeV2。
循环生命周期不读取 LF 指标、月份或 SQL；LF 编译和候选结果回验集中于原
`governed_analytics_execution_v2.py`，通过必需的编译/回验端口注入。
当前规划安全输入与 producer 仅验证已批准销售能力；未来知识/订单等工具仍须原工具合同与授权准入，
本批不增加跨域编排、ERP/MES/OA 适配器或另一套循环。

多次查询的 Evidence/Analysis 交接正在按已批准的精确 manifest / EvidenceV3 / InputV3 小批实施。
原 Batch codec 仅为 Execution 增加回读自己封存回执的权限，仍重验 Request/Grant/lineage，
Control codec 不向 Evidence 开放。未知水位合成结果仍不得作为正式销售 Evidence。

### Dynamic Analysis Batch 5 的当前边界（2026-10-21）

原 Execution Step Loop 的 completed 回执通过 `ExecutionLoopEvidenceInputV1` 保存实际 Step/Plan/Batch、
全部节点 Input/Spec/Control refs 及原 root QuerySpec ref。原五层节点按 V4 的受控 handoff 分派
EvidenceV3→AnalysisInputV3→原 SnapshotV3/OutputV2→原 Delivery/AnswerViewV2；无 handoff 的旧路径不变。
重复月份选首次真实成功事实，保留原 alias 来源与限制；缺月、冲突、未知水位或错主体/根范围拒绝。
聊天历史与报告封装已有限兼容精确 CatalogV3，原版本/hash及未知版本拒绝保留。

本地新链合并163项通过；纯合成 HTTP SSE 浏览器9组通过。普通聊天 Execution/Container 尚未装配动态Loop，
这些结果不代表页面已启用真实规划模型或真实业务端到端验收。Oracle 不外发；可信合成源仍不能冒正式销售Evidence。
核心生命周期/预算/取消/调度通用，LF查询编译/指标/安全投影留在原适配层，不代表跨域工具已准入。
既有简答聊天 Plan 转正式报告的展示缺口已复现，后续报告 Plan 引用派生须保留原当前权限复验。
详细门禁、红例和撤回见综合方案18.9；主开关仍仅使用 `FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1`。

### 2026-10-22：动态入口开发接线，保持关闭

本节更新前述“普通入口尚未装配”的开发状态，真实里程碑 A/B 仍未通过。
Container 将同一主开关传给原 ChatPrimary/ExecutionNode，注册既有 Loop 及可信合成证明的 Artifact codecs；
codec 注册不创建合成来源、规划绑定或外发许可。开关关闭时仍走原单次查询，BI 结构化查询和正式报告不进入此分派。

开启路径仅面向获准的销售额、订单数自然语言查询。ChatPrimary 在来源预检前要求精确的服务端请求绑定，
以同一请求、原 Grant 和网络上下文核对当前授权；缺少绑定直接拒绝，不先访问 Oracle。
原状态在首次执行前采用已有服务端预算默认值，并取原计划时限的较小值；ExecutionNode 用相同预算建立 Anchor，
同一取消信号和绝对期限传入原 Loop，原 PlanExecutor 跨 Step 继续共享同一个预算 Controller。
动态分派前复用原 Control 构造校验核准根 Input 的完整 QuerySpec/来源/策略配对；合法窄期输入不能混用全年控制。
报表开关关闭的兼容请求仍由原报告意图及 Directive report 形状排除，V3 历史报告不因 schema 相同误入动态入口。

请求绑定只负责装配，并不代替每次模型调用的输入许可。当前 factory 仅接受原 BuiltinSyntheticSalesProducer
精确证明，原规划模型用途、网络策略、逐次 sources/permit 检查不变，绝不调度普通 Oracle executor。
`validate_execution_input` 可单独复用同一请求、授权、产物版本、预算与取消预检；原 `prepare` 已调用它。
该方法不创建模型来源、不消耗调用预算；返回的输入/Anchor/预算快照不能缓存为输入许可或跨请求复用。
原聊天入口现有默认禁用的业务请求作用域工厂；它只消费服务端 BusinessPlanningInputAuthority，当前提供方为None。
未配置许可仍在来源预检前拒绝；配置模型本身不等于获得真实业务输入许可。
本地已完成回执可进入原多来源交接；但内置合成水位 not_applicable 仍被正式 Evidence 拒绝，不能伪装为业务报告。

根 `.env`、local YAML 和两份示例的 `FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1` 均为 false；未重载 API，
运行进程状态不能根据文件值推定。以后获准启用需要加载配置、独立 planning 用途以及相应可信输入授权；
恢复 false 并在允许时重载即保留原固定查询。定向检查、精确撤回与剩余条件见综合方案 §18.11。

2026-10-22 隔离整合补验：Loop 等待 planner 工作线程时绑定同一 ExecutionCancellation，并以原预算剩余时间
限制 await。取消/到期后不再消费迟到 Proposal；这不是强杀同步线程，provider 自身仍需遵守超时。
没有增加模型/工具调用预算，也没有合成水位到业务 Evidence 的例外。

Data Service Hub 的 GET `/api/admin/data-services/catalog` 已在 `main.create_app` 注册，沿用 `ui` 开关、
平台管理会话及各来源权限；只读取规则、知识发布、离线快照与注册表管理元数据，不执行业务查询。
前端复用三个 Tab，配置、发布与运行验证独立；错误/撤权清空数据，不退回示例。
验证凭据必须匹配完整 AuthorityRef（含 kind 和查询定义 hash），否则显示未验证；关系图示例始终独立标示。
代码与隔离证据位于 `batch/enterprise-agent-integration-20261022`，尚未加载到原运行进程。
本机本批状态、真实业务合同缺口及负责人验收清单以综合方案 §19 为恢复入口，不能用目录已装配替代真实来源验证。


2026-10-22 D1禁用适配：`FF_V2_BUSINESS_PLANNING_INPUTS_V1=false` 依赖原动态主开关及模型/网络控制。
业务工具结果经当前已编译Step、QuerySpec、来源/水位和ScopeGrant复核后生成本机规划投影；Loop V1只持有
原结果引用，业务points仍为空。值只在逐请求批准的规划输入中使用，不能进入日志/遥测或直接视为Evidence。
没有权限提供方、精确本机模型/目的地版本或字段批准就拒绝；现有生产提供方未注册，不得仅打开开关试用。
审计保留哈希，Cloud不接收业务规划输入；原合成许可及未知水位拒绝不变。
当前实现、测试/回退及仍需D2与D3业务决定的范围统一见综合方案19.8–19.9。未重启原API或发布模型配置。

### 2026-10-22 非数据中台可靠性修补与控制面反馈

本轮更新上文历史关闭状态：负责人确认动态分析及业务规划输入两开关已获准设为 true，并要求验证。
当前发布模型已有独立 analysis_planning 用途；但 Container.business_planning_input_authority 仍为空，
本机业务输入许可与本地规划模型条件没有据此补齐。开关、模型发布、来源许可和真实业务闭环分别验收。
不能把普通云端问答成功或合成 Loop 测试当作动态业务分析成功。详见综合执行方案 §20。

会话读取现在只读投影租约过期为 failed/turn_lease_expired，不再等待用户再次发送才识别；原 begin/complete
写入方以条件更新收口，迟到结果不能覆盖新回合。ServerMemoryService 将规范请求摘要保存在内部用户消息，
相同失败correlation更换知识库/来源/网络等输入会冲突；摘要不返回前端。普通回答直接使用 QueryEnvelope
已固定的 received_at/timezone，避免凭模型训练年份回答“当前年份”，不新建时间来源或第二份记忆。

经负责人批准，新增两个控制面接口能力，仍在五层运行时之外：

- [Message Feedback V1](../api/message_feedback_v1.md)：本人完整消息→持久赞/踩/撤销→现有pending BadCase。
  服务端校验消息及运行请求归属，首次踩只建一次案例；成功审计与反馈同事务，10次/分钟、100次/日。
  纠错说明只存一份，30/90天后隐藏并由原60秒清理生命周期清除；关闭功能仍清理，不自动进入训练或知识库。
- [Operation Diagnostic Export V1](../api/operation_diagnostic_export_v1.md)：现有Trace页导出单请求白名单JSON，
  必须为system.audit.read交互会话且审计成功，不含问题、答案、正文、来源身份或密钥，不记录未知耗时为零。

`FF_V2_MESSAGE_FEEDBACK_V1`、`FF_V2_OPERATION_SNAPSHOT_EXPORT_V1`代码/示例默认为false，
本机.env与local YAML为true；API需完成0058迁移并重载才加载。演练仅升级数据库副本并启动5519独立进程，
本轮脚本未重启5100共享API或升级原数据库。20:17收尾只读检查发现共享进程已换为PID51188（具体触发来源未核实），
原数据库已0058、反馈路由已加载且本人消息GET enabled=true；核对记录见综合方案§20.5。
以后部署仍需走原prepare_database在线备份/迁移检查与协调重载流程，不能依赖本次已有进程的偶然加载状态。
关闭相应开关并重载可回退入口，保留已有反馈与审计；0058拒绝有反馈数据时降级删除表。
回滚不得覆盖后续账户停用/撤权。没有变更数据中台、模型发布或索引激活。

### 2026-10-22：企业技能受控 DSH Agent（合成闭环部分通过）

当前决定为在既有 Execution 层通过 OfficeExecutor 调用官方 `DeepSeekHarness.run`，保持五层主链；
无网络容器的模型请求经 stdin/stdout 交给宿主当前模型/来源授权，每轮包含工具返回与派生内容。
权威边界见 [Agent ADR](../decisions/2026-10-22-managed-skills-office-agent-v1.md)、
[API 合同](../api/managed_skills_v1.md) 和 [部署/离线更新/回退指南](../operations/managed_skills_office_tools_v1.md)。
历史分析出网闭包、自定义包模型输入策略尚未具备，分别明确拒绝；批准模型不等于所有资料可外发。
Docker 已恢复，目标镜像与完整资源已构建，实际网络与文件系统隔离检查通过。2026-10-23 合成 DOCX/PPTX 与制度对比已有真实 Agent、批准 GLM、实际文件内容核验及原件/PDF/PNG 授权下载成功样本；运行中撤权被拦截，独立服务进程崩溃后的残留容器清理、持久状态恢复和重新接纳也有实际证据。最新会议DOCX被事实门禁拒绝、XLSX超时，业务稳定性与语义质量未通过；真实业务验收暂停，未重启线上API或切流，最新证据见上述执行计划。确定性 Office、镜像 health 与单测不能替代 Agent 验收。
两枚既有技能开关代码默认 false、本地配置 true，需重启加载，不自动发布/授权/切流，真实业务验收暂停不变。

2026-10-23 输入修复保留附件与当前操作文字，后者绑定既有owned_text来源；不自动引入历史聊天。来源超限在任务创建前拒绝，旧快照按原集合校验。共享文件检查覆盖UTF-16 XML的DOCTYPE、无缓存XLSX公式及历史文件下载；详见办公API合同。本轮新代码经隔离测试/探针运行，共享API为no-reload，尚未重启加载这些补丁。

同日资料报告 source_report 在独立合成库通过真实官方Agent闭环：管理员/员工各9轮，DOCX/PDF/PNG下载通过，跨用户/会话/撤权9项拒绝，历史重开及清理通过。它仅验证本次资料摘录，不证明自由编辑或历史经营分析已可用；默认运行镜像、共享服务和发布状态未改变。

处理表格已按负责人批准的[合同第10节](../decisions/2026-10-23-office-workbook-transfer-contract-v1.md)接入管理员试跑和员工显式选择。服务端从授权原件重建明确选区，Execution准备合并/补列/对账数据并交官方Agent制作XLSX，再从实际字节检查；Evidence/Analysis独立核对冻结输入、原始键、行序、单元格、异常与输出hash，Delivery仅交付核验版本。新增候选联合类型同时适配PlanExecutor的来源和数量记录。摘要沿现有任务JSON持久化，未解决问题显示部分完成；CSV仅聊天入口开放，知识库范围不变。

`FF_V2_OFFICE_TABLE_PROCESSING_V1`代码及示例默认false，本地.env与YAML镜像true，需重启后端加载；共享API尚未按本轮清单受控切换。依赖原目录/执行/模型出网及附件治理；关闭拒绝新表格执行与CSV上传，旧办公与已核验历史下载保留原检查。公式选区不因此开放；B模式的最新批准范围和独立运行状态见下节，不能沿用早期“全部拒绝”状态。

### 2026-10-24 Office R2 运行与交付限制

copy.v1 / structured_meeting.v1 按已批准R2接入原五层，没有第二条编排链。开关为`FF_V2_OFFICE_WORKBOOK_COPY_V1`、`FF_V2_OFFICE_STRUCTURED_MEETING_V1`，代码/example默认false，本地.env及local YAML为true；需API重启加载。回退关闭对应开关并受控重启，保留integration.v1、旧pin和历史权限检查。共享环境切换仍走维护门禁。

完整副本在服务端确认整文件交付权后，由受控Execution把已核验选区changes应用到冻结基准的物化坐标，独立核对实际包部件差分；模型/Agent只见选区。只支持已声明的简单XLSX enrich填空/覆盖，不插列移行、不改公式，不支持的复杂部件预检拒绝。保留公式与缓存XML，但有业务写入时缓存结果标记失效，`cache_changes=[]`且未重算；不把保留旧值当计算成功。完整副本及选区为两个独立hash绑定文件，完整副本PDF/PNG按冻结计划及产物身份拒绝，改名或别名不绕过；选区值可按原规则预览。管理员历史与员工当前/恢复历史均显示部分完成和“公式未重算、计算结果未验证”。

结构化会议在Execution内部使用原批准模型分别生成与核验，二者及Agent共用16轮/240秒总预算、原60秒模型绑定。只兼容单一完整JSON对象的完整代码块包装；非法JSON、重复键及额外内容仍拒绝。为避免重复输出不可变元数据，生成仅引用来源序号、原文行和唯一字面片段，由服务端补回完整hash/quote/locator及Unicode偏移；all_sources声明必须覆盖本次全部输入，缺失或重复字面片段拒绝。公共Candidate、Evidence与逐字段语义合同保持不变。Analysis不直接调用模型；最终文件仍须实际抽取和hash一致，Delivery不修改事实或文档。本轮真实管理员/员工已恢复生成和部分交付：4事项中3通过、1语义分类未通过，文件只包含3项及明确未通过数量，DOCX/PDF/PNG/下载权限与历史已零模型复验；不能宣布四项全部正确或整个一期完成。

共享5100的健康与磁盘开关不能证明已加载；独立B浏览器实际通过也不能代表共享。当前运行清单、十入口缺口及证据以`docs/plans/2026-10-22-enterprise-skills-v1/progress.md`顶部为准。多来源/对账PDF修复候选4a174128在私有打印副本调整折行/行高/分页/格线，源值/类型/格式不变；有格线PDF必须全页逐格及全部glyph唯一覆盖，无格线旧PDF保持严格全文顺序检查。候选真实授权下载已过，生产选择器仍按任务旧pin，不自动替换旧依赖，需原目录候选试跑及人工发布才能用于新版本。完整副本整本PDF/PNG继续拒绝。PPTX直接文本框若明确位于页面之外，在实际文件准入拒绝；XML文本全存在或PDF文字层完整也不能证明视觉可读，分组/继承/重叠仍需实际视觉验收。

本轮真实阅读又发现targeted入口及两处邻接消费者把AnalysisDirective.goal_refs的实例ID与goal_type常量比较，导致合法directive被拒绝。现在入口核对唯一targeted类型与当前goal_id，下游维持grounded_answer/单goal_ref及既有directive hash、Evidence plan、subject与ScopeGrant绑定；未把RoutePlan引入Analysis。29项相关回归及独立真实请求已越过原接线缺陷，随后Analysis仍拒绝且没有保留内部claim细因，阅读端到端仍未验收。复合阅读2个目标受当前singleton能力边界拒绝，不从此次局部修复扩为多目标附件执行。
### 2026-10-25 已批准R2定点修复补充

阅读的后续Analysis拒绝已定位：targeted检索提供`AttachmentRetrievedChunkSupportContentV1`，共享语义核验器原来仅接受全文片段类型，尚未调用核验模型便拒绝。现在显式接收这两个已存在类型，实际命中附件用于claim范围，搜索全集仍须与retrieval_scope一致；来源、版本、Evidence ID和ScopeGrant检查不放宽。逐claim拒绝原因沿现有reason_codes保留，不增加正文日志或诊断导出字段。独立员工请求53419f9e已给出“负责人是张三”及正式Citation，刷新历史保持；这仅证明单问题召回片段回答，不证明全文审查或复合多目标。

会议第2项不能由“已有负责人”推出“正式决定”。生成和独立核验现在共用既有kind/decision_state及nullable理由的语义说明；原第2项应为action/unknown、李四、日期明确未定。独立管理员/员工各12调用、4项均按独立标准答案及实际DOCX/PDF核对通过。公共合同不变，unknown字段值与核验unknown仍区分；all_sources不自动证明语义完整覆盖。当前/历史任务卡只表示已核验文件可下载，范围与未通过数量以Execution写出的文件说明为准，不从succeeded推断全部候选正确。

PPT生成端按固定官方python-pptx资源使用Inches/Pt的实际单位，坐标在API边界只转换一次；提前取得工作区依赖，同一脚本读取全部获准分片，不将任务全文反复回显到工具历史。保留所有来源/行、独立文件准入和逐页视觉验收，真实试验结论以最新progress和r3证据为准。没有改预算、Worker或镜像。

PDF4a已在独立目录通过正式旧版登记→新候选1.0.1/revision2→兼容检查→官方Agent真实trial→按该pin选择派生器→XLSX/PDF/PNG授权下载；仍draft，未生产发布。完整副本整本预览拒绝不变。首次维护可采用已安装Uvicorn单次正常停止关闭新连接、等待有限HTTP/SSE后进入lifespan；长期订阅需客户端关闭，后台任务/容器另查。停监听后health/poll/cancel均不可用，须提前完成许可范围内的观察与操作；正常Office shutdown的既有取消副作用须包含在具体维护许可内。没有新增公共drain接口或实际操作共享。方案与限制见[r3首次维护说明](../reports/skills-v1-synthetic/r3-20261025/release/README.md)。

# 运行诊断补充：状态采集与快照（2026-10-23）

运行仍沿 Query Routing → Execution → Evidence → Analysis → Delivery。状态采集是现有
ObservabilitySink 的旁路记录，不新增编排链。节点与计数对应表见
[`运行状态与诊断快照对齐`](../plans/2026-10-23-operation-observability-alignment.md)，
白名单与兼容规则见 [`OperationSnapshot v1 §9`](../api/operation_snapshot_v1.md#9-2026-10-23-采集与旧记录对齐)。

对话执行期间保存阶段结果、耗时和请求绑定版本；管理员打开诊断页时按请求 ID 汇总这些记录。
“诊断汇总时间”不是对话发生时间。历史日志已有的耗时可以重新显示，过去从未采集的版本或
最终结果不能补造。普通聊天明确跳过检索时，执行和证据显示“不适用”；兼容回答生成不能
当成证据验证分析。仅有服务器输出完成也不表示浏览器接收成功。

2026-10-24 按负责人批准增加 `FF_V2_OPERATION_RECORDING_REQUIRED_V1`（默认 false，本地 true），
依赖 `FF_V2_OBSERVABILITY=true`；`FF_V2_UI` 继续控制管理读取。强制模式先同步落盘请求登记，
再执行对话；步骤保存开始和最终结果，完成日志落盘后才发送 Done。日志故障返回
`diagnostic_persistence_unavailable` 并停止继续输出，不绕过权限或原有强制审计。
进程硬退出留下“终态待确认”，不能推断为成功或仍在运行；历史缺失不补造。
JSONL 尾行写入中断时，保留之前完整记录供诊断，拒绝继续向损坏尾行追加，需修复存储后恢复。
前端“中间步骤记录”复用现有管理员 Span 读取接口；阶段产物只展示已有 ID/hash，不新增正文采集。
产物指纹用于比对身份，不承诺正文可下载。保存期沿用 `observability_retention_days`（默认 30 天）。
本轮通过隔离 API 与浏览器验证；2026-10-24 20:41 使用原启动脚本启动当时未监听的共享 API/前端，
未执行数据库迁移。随后正常认证发起公开合成问题，核实共享日志登记/终态及浏览器步骤读取。
以后更改此配置仍需重启 API；前端需刷新或重新构建部署。
关闭强制记录开关并重启恢复原有尽力记录行为，保留已写日志；强制模式下关掉 Observability 会拒绝新对话。
详见[强制记录决策](../decisions/2026-10-23-required-conversation-recording-v1.md)。

2026-10-24 定向收口补齐直接模型入口与 Office Worker 指令前的记录故障检查：发现持久化失败后不再调度新调用，原有清理继续执行，不重跑已完成工具。Office 聊天输出完成仅代表受理回执，任务的最终成功需要另查持久化 run 终态与已核验产物。证据/分析拒绝后的说明输出不提升为交付成功；明确未执行的后续阶段不适用。取消受理但执行/清理尚未确认时显示终态待确认。当前真实与隔离验证范围、仍未通过的知识库成功问答和会议生成见[验收矩阵](../reports/2026-10-24-recording-closeout.md)；本轮没有重启共享 API。
## 2026-10-24 路由意图修复与回归

2026-10-25 负责人确认结项：**现有合同内修复与独立验收完成；共享服务部署待安排。**
共享加载前不宣称共享环境生效；真实业务计算、文件生成及生产验收单独记录，不阻塞本轮结项。
负责人理解交接仅为说明材料。保留补丁与全部验证证据，不追加开发或试跑；仅具体可复现的本轮范围回归重开对应缺陷。

同一 Query Routing 入口保留用户操作限制、时间比较角色和连续条件修改。需求解释走原零业务工具路径；
“不要只解释，请直接查询”、仅禁止物流/导出和引用文字不会被当成全局禁止执行。
共享时间解析先区分两个离散季度与连续范围，再处理年份；隐式季度环比按三个自然月移动，
同比按一年移动。已批准的同年上下半年按月展示口径保持不变，跨年半年度比较保留两个半年范围。
测试固定 Asia/Shanghai 时钟。此处原“生产继续读可信请求时间”对当时业务源截止日路径描述不准确：
2026-10-26 经负责人批准，普通业务和知识提问统一使用 QueryEnvelope 的可信接收时间与声明时区；
2026 年问“去年7月”得到 2025 年 7 月，数据截至 2020 年也不能倒退用户的查询年份。
数据截止日仍用于证据时效、覆盖和缺失说明；固定历史报表、离线显式参考日期和已有快照不改。
标准报告入口已使用 Envelope 时间，执行层只消费解析好的范围。依据见
[相对时间参考决策](../decisions/2026-10-26-business-relative-time-reference-proposed.md)，
本轮实际回归与共享加载状态见 `logs/routing-flexibility-20261026/REPORT.md`，不能据此推定共享进程已加载。

服务端记忆仍只读一次：连续明确修改在已有窗口/预算内回溯至用户基础条件，不用模拟助手回答填业务状态；
找不到依据或独立比较日期冲突时沿用澄清。历史是否外发仍遵守原来源验证、网络许可及 0.9 预检门槛，
模型低置信度会显式停止，本轮没有降低门槛或增加预检重试。

已验证候选的分析与 Excel 交付要求可进入原 RoutePlan；用户已表达但未批准的 PP 销量仍不可执行。
proceed 表示可进入规划，并不保证工具可用；unavailable 说明未执行、未生成文件，不能解释为查完无数据。
指标尚未确认则继续询问指标，不用销售额或订单数代替。问题中的“销量下降”仍是待核实前提。

没有新增开关。现有 semantic_task_context_v1、multi_goal_route_entry_v1、goal_routing_v1、
query_envelope_v1、server_session_memory、relative_time_v1 的本地有效值与源码哈希见
`logs/routing-intent-fix-20261024-01/final-baseline.json`。本轮独立 API 5519 只验证真实路由模型和
纯计划编译，结束即停止；未重启共享服务、变更共享数据库或发布。部署仍需负责人维护窗口加载新源码。
回退应逐项撤销本轮补丁并重启受控实例，不得在含 Office 等未提交改动的工作区直接恢复整文件。
现有开关的兼容关闭路径已有定向回归；关闭开关不能作为解除数据控制的方法。

当前无法完整区分第三方客户端自动默认 answer 与用户主动选择 answer 的来源及冲突优先级。
[来源最小增量提案](../decisions/2026-10-24-delivery-preference-origin-proposed.md)保留为后续独立合同事项，
本轮不实施，已移出阻塞项，不新增字段、开关或开发任务。实际覆盖、失败尝试和限制见
`logs/routing-intent-fix-20261024-01/REPORT.md`，不代表真实业务计算、Office 文件或生产验收。

# 2026-10-23 会议结构化增量（实现中）

2026-10-27 定向修复：会议私有模型往返精简重复身份/引文，保留原文、语义字段、精确偏移和独立判定；公开核验合同及原预算不变。Office 源资料生成指令明确选择范围、缺字段与指定 PPT 页数。自然表格准备区分结构与值提取；原格式副本允许选区内不参与匹配/写入的原公式按 `formula_expression` 保留，辅助选区文件只列表达式文本，整本仍由原隔离 copy worker 检查，不求值。无新开关、默认配置、镜像或发布修改；既有 `office_workbook_copy_v1` / `office_structured_meeting_v1` 等控制仍适用。新源码需在独立实例明确加载，关闭原开关仍按旧合同回退；具体补丁、原失败与真实验收缺口见 [Office 交接](../reports/controlled-autonomy-20261027/office-handoff.md)。

`FF_V2_OFFICE_STRUCTURED_MEETING_V1` 只控制新会议任务的结构化分支，默认关闭，本地验证意图为true，API需显式重启才加载；本轮未重启共享API。服务端绑定parameters中的verification模式，客户端不能自报核验结果。Execution使用同一批准模型入口先生成结构化事项、再独立核验关系；与后续官方Agent排版共享16轮/240秒预算。Agent只收到可交付最终文本；Evidence/Analysis重查来源、字段和实际文件内容，Delivery不改写文件。关闭恢复原整行摘录入口，正在执行的结构化任务明确拒绝，不自动扩权限或降级。自由报告摘要与历史分析外发仍不在本次授权内。

## 2026-10-25 诊断有限收口

管理员 trial 通过真实已拥有会话准备后，在创建后台任务前写入同一 QueryLog 锚点，后台继承 request/trace/actor/release 观测作用域；回执关联 run ID，最终结果仍查询 ManagedSkillRun 和五层快照。无真实会话则拒绝，不制造聊天历史；旧 trial 缺失事件不回填。新接线已由真实 HTTP 路由加确定性执行器的零模型隔离验收覆盖，尚不能据此声称共享进程已加载或真实 Agent 全链路成功。

指定文档问答保留完整文件名与精确 span，文件名内年份不自动解释为版本选择；文件名外的版本条件继续受控。真实固定问题仍在路由候选校验处拒绝，成功问答保留缺口。既有会议 trial/员工运行已有可读文件，本轮零模型复核文件与内容 hash，结果为 3 项核验通过、1 项拒绝的部分交付；旧超时不改写为成功。

各运行 ID、源文件指纹、回归和共享生效状态分别列于 [一页状态表](../reports/2026-10-25-recording-status.md)。本轮未重启共享 API、未发布、未扩大模型/预算/来源权限及诊断正文采集。保留其他窗口并发修改，回退仅撤销本轮明确补丁，不恢复整文件或日志。
# 2026-10-25 补充：管理员安装标准指令技能

平台配置 → 企业技能 → 添加：提供 ZIP 或 GitHub 来源，系统封存并自动识别文本 profile、检查引用。
检查通过后选择开放人员/部门及模型范围即可启用；普通指令不要求填写 Office 测试任务。
员工在智能对话 `/` 菜单选择，或让普通聊天从授权摘要中自动匹配。命中后按精确版本读取正文及
链接引用，作为本轮文字的方法材料；已有业务路由、资料权限、Evidence 和出网检查不被覆盖。
脚本/插件/二进制依赖不会自动安装；Office 类技能仍保留同版本试运行及产物核验。
当前受 `FF_V2_MANAGED_INSTRUCTION_SKILLS_V1` 控制，关闭恢复原 Office/普通聊天路径。
实现与实测边界见 `docs/decisions/2026-10-25-managed-instruction-skills-v1.md` 和对应实施报告。

# 2026-11-07 关联管理隔离验证（实施中）

“数据服务 → 业务映射 → 关联”复用实体注册的发布版本，支持连接器关系候选与已发布资料精确片段关联。管理元数据不授予业务查询权限；显示“合同有效”不等于业务联动已验收。实际范围、运行记录与未完成项见 [关联管理 ADR](../decisions/2026-11-07-association-management-runtime.md)。

`FF_V2_ENTITY_ASSOCIATIONS_V1` 在根 `.env` 仍为 `false`；依赖实体注册、对应连接器能力与知识库发布元数据。启用前须在目标实例应用 Alembic `20261107_0061`、核对关联发布，并重新加载后端。关闭后回到原连接器关系及产品 YAML 路径，不能降低授权或证据校验。关联开关关闭时不允许覆盖已包含关联的发布快照，以免静默丢失定义。正式实例本轮未迁移、未重启。

本轮使用本地 SQLite 副本和 5101/5174 隔离进程：目录读取、页面实体/片段确认发布及实际消费者身份解析通过；没有执行真实云端聊天。多文档、版本变化、权限不足和范围越界以本机合成数据验证，不能宣称完整 Agent 或新资料上传链已验收。

## 候选文件发布前制标签

开启 `FF_V2_KB_TOPIC_SEND_CONFIRMATION_V1` 后，有发布、云模型使用和外发审批权限的管理员可在发布窗口的“主题标签”中预览单份文件完整解析正文，检查目标模型后确认发送。依赖已开启的文件主题及画像草稿功能、可完整提取的本地正文以及模型配置中已发布的云端“文档标签生成”用途。确认一次有效，失败后重新预览。关闭开关并重启 API 即恢复原有审批路径。[接口合同](../api/knowledge_base_profile_autodraft_v1.md)

# 2026-10-25 附件模型企业预授权与登录准备

> 2026-11-07 结果关联增量：当前实现及限制见 [受控结果关系 V1](../api/result_relation_v1.md) 与 [通用任务规划审计](../decisions/2026-11-07-general-business-task-planning.md)。关系编译/执行复用 `MultiGoalExecutionPlanCompiler → PlanExecutor`，通过实际结果引用传递键，再经 Evidence 的关系证明传入 Analysis/Delivery；没有新增查询旁路。发票/付款、设备/人员仅是本机合成验收关系，未发布真实业务连接器。当前根 `.env` 的 `GOAL_RESULT_BINDING_V1`、`GOAL_EXECUTION_FEEDBACK_V1`、`PRODUCT_LINKAGE_V1` 对应 `FF_V2_` 开关为 true，旧 `FF_V2_BOUNDED_GOAL_SELECTION_V1=false`；示例配置安全关闭。需后端重新加载才能证明运行采用本批源码；本批记录不得替代运行加载或完整动态规划验收。关闭产品开关停用产品联动，关闭结果绑定停用依赖消费，关闭反馈停用恢复；均不取消数据控制。

实现归属仍是横向网络控制面，沿 `NetworkPolicyService → authorize_egress → GovernedHttpClient`；没有新增五层编排链。企业可在部署时批准指定 workspace/profile 的对话附件用于指定模型接收方和用途，普通员工不需要审批管理权或逐文件 grant。原来的读取权、请求范围、版本、模型用途、目的地、预算、凭据检测、审计门禁继续生效。

`FF_V2_ATTACHMENT_MODEL_PREAUTH_V1` 与 `ATTACHMENT_MODEL_PREAUTH_RULES` 控制新依据。2026-10-26 13:44状态：本机附件预授权仍按精确workspace/profile、`glm-current@1`及七个既有用途启用，安全示例关闭，不覆盖其他供应商、知识库或数据库来源。最新实际加载为 `artifacts/r2-release/attachment-workflow-20261026-11/loaded.json`（API6724、parent59356、source `aba9b0ed…`），包含proposer/verifier私有输入稳定性修补，health/ready正常。InstructionSkills、OfficeTrialAcceptance、OfficeNaturalLanguagePlan三个process覆盖明确false，根`.env`对应true未改，新Office功能未启用。184/170/53/74为独立测试批次不累加；整体内容验收仍未全通过、未完整结项。用途按 [网络合同增量](../api/network_policy_v1.md) 分别核对接收服务，只批准一个用途不保证全流程就绪。

应用壳在登录身份及会话准备后异步预取网络可用性，进入对话可复用，同身份/会话的进行中请求去重。上传/发送时匹配只读企业政策的用途不再创建短期文件许可；前端状态不授予权限，真正模型请求仍在服务端复核。登录准备不能使稍后被撤权的账号继续发送，也不预先调用模型或解析文件。

部署配置条目的形状（合成占位，不能原样启用）：

```json
[{"policy_id":"deployment-attachment-policy","revision":1,"approval_ref":"owner-approved-deployment-record","workspace_id":"exact-workspace","data_profile_version":"exact-runtime-profile-version","destination_id":"exact-registered-destination","destination_revision":1,"purposes":["answer","attachment_analysis"]}]
```

部署人员从既有运行快照和登记的模型接收方核对真实 ID/版本，不填模型品牌名或物理 profile 名代替 runtime version。按实际批准用途填写规则，核对模型/网络开关、发布配置和普通员工权限后，才在维护窗口启用并验证每个实例加载版本。规则只允许对话附件，不自动批准知识库或数据库；不靠关键词识别商业机密。

关闭新开关恢复原文件许可模式。旧 grant 仍可能允许发送；紧急停发应禁用现有接收服务。撤销旧 grant 也不会撤销仍有效的企业政策。实际文件更新重新核实版本，正常新版本无需人工重批；已发内容不能撤回。

测试、各批请求计数、失败历史和共享生效边界集中见 [本批报告](../reports/attachment-preauth-20261025/REPORT.md)。用户续修后仅新授权的一次正常浏览器请求XLSX11已执行并用完（`d9b8c268-124e-4c22-896e-d5ebbfbafeb3`）：结论、概况、3finding、2action及刷新显示恢复，正式状态仍partial/1项拒绝，10次模型调用＝路由1+分析9。独立 `workflow-xlsx-11/semantic-review.json` 判内容准确性未全通过：错误位于M45/L49而非空备注K45/K49，未标注公式缓存不能作确定日期，桌面/接待20小时对总80小时不支持“主要”概括，本职/非本职AI与负荷判断需限定。四部分非空不等于整份内容正确。当前workflow19保存/17有效/2原件、诊断5有效+1初始化失败另列；Word未新复验，普通员工真实流程及文件生成下载未由本轮证明。不追加模型、诊断或任务。

历史artifact10因混有41路径及其他Office待审/另排启用改动而只冻结、未加载，`not-loaded.json`与`read-only-current.json`保留12:34事实。随后artifact11通过明确关闭相关进程开关及53项关闭兼容验证完成受控加载；根配置不改，其他任务源码未覆盖。稳定性只证明可信同内容prompt与正式ID映射稳定，不证明语义判断全部正确；加载与真实内容准确性必须分别判断。

历史概况默认折叠是既有renderer行为，展开后存在，不是正文丢失。MessageBubble的partial历史头部已最小修复、Vite热加载（SHA256 `cd62bea2dec90d272f37ad0c0130b999eadafe1bd267710158a5ec34397da9a7`），API未再重启。74项前端定向回归独立通过，不与169后端相加声称全仓通过。`history-ui-final-05/result.json` 的2条历史均显示“部分交付”且概况展开可见，0模型请求、POST聊天阻断、logout200；此前脚本定位与误拦失败保留。这只证明历史展示修复，不能掩盖XLSX结论缺失或DOCX建议拒绝。授权查询减少和私有输入压缩不能代表整次回答提速；其他实例须分别确认加载。


## 2026-12-18 逐目标 LF 分析

[RoutePlan v6](../api/route_plan_v6.md) 沿用多目标入口和执行能力。在语义任务上下文开启、查询规则守卫已注入且逐目标分析工具已装配时，核准的完整月份和指标随目标交接。物流来源仍需独立启用。排查时先核对计划版本、目标、授权和摘要，再核对实际查询期间。新版校验失败停止，禁止切到旧解析器。回退先停新版生产，再处理在途计划和待补槽请求。没有新增开关或数据库迁移，本条只记录代码装配条件，不声明已发布。


## Supervisor 经营回顾建议 H8

`FF_V2_SUPERVISOR_ANALYSIS_CLARIFICATION_V1=false`。配置由后端启动时装配。需要 SQLite、既有语义任务上下文及其依赖、多目标执行、紧凑日期区间、销售物流分析与数据查询规则。缺配置依赖时拒绝启动该组合。即使开关打开，缺有效来源、能力或账号的指标权限也不能提出可执行建议。按 [H8 续答合同](../api/route_plan_v6.md#h8-经营回顾建议与续答)核查澄清事件、一次性消费和引用。验证使用 `apps/api/app/tests/test_analysis_proposal.py`，不连接业务库。

回退时将开关及本地镜像设为关闭并重新装配后端。保留兼容读者，不删除加密上下文。旧建议不能通过简短同意启动查询，直接明确条件、普通补槽和已开始请求按原合同运行。

同一开关还控制[单目标月度续答](../api/route_plan_v6.md#单目标月度续答)。撤回比较和修正已展示方案使用原 pending。已完成的月度合计只在服务端主会话模式下保留条件，追问还依赖相对期间解析。排查时先核验上一条助手消息是否相邻、完整、在时效内，授权与运行快照是否保持一致，再检查模型的操作和本轮实际查询期间。单凭历史文字不能恢复旧条件。关闭后忽略已保存条件，不迁移或删除消息。验证见 `test_lf_answer_contract.py` 与 `test_server_memory_primary.py`。

同一开关下，[补充达标条件、缩短月份范围](../api/route_plan_v6.md#单目标条件补全)沿用原 pending。先核对缺项、当前输入来源和授权，再核对实际取数区间、逐月完整性及等号方向。上一轮已完成的达标判断只能提供上轮指标和期间，必须重新查询。取消后不沿用旧任务，聊天记录仍可显式回看。关停时保留兼容读取，回退旧进程前先排空新格式的在途任务。

### 单目标的指标选择

同一分析澄清开关下，用户在一个月份明确提出多项指标供选择时，系统按[指标选择合同](../api/route_plan_v6.md#单目标指标选择)保留原顺序。排查时先确认首问是否实际产生澄清和 `metric_choice_ref`，再核对客户端完整展示、会话状态、权限和真实工具参数。不能用助手历史文字替代凭据。正常的“展示、笼统同意、明确选择”三次请求分别执行 0、0、1 次业务查询。缺少有效展示凭据的旧客户端可重新输入完整月份和指标。停用沿用 H8 回退规则，无新开关。
