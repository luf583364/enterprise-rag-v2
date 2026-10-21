# 数据中台首批 Execution / Routing 接入审计

日期：2026-10-19。状态：源码审计与实施建议，不代表功能已实施或真实 Oracle 验收通过。

## 已确认范围

负责人选择在同一后端建立独立数据服务模块，首批接现有 LF 2024–2025 受控源，沿用系统登录。Agent 与销售 BI 共用数据访问能力。长期允许接入 JSON、关系库、ERP、MES、OA；知识库保持独立处理。本文只讨论首批销售月聚合，未新增代码、配置、权限、数据源或数据库连接。

结论：Execution 具备完整的受控 LF 查询闭包，能够复用；**目前没有可供 BI 直接提交 typed 指标和期间的确定性 Routing 入口**。不能将“复用 QueryEnvelopeService / RoutePlanService”描述为现有代码已能直接完成这一步。需要一个明确版本化的结构化查询入口，以及同一 Routing 服务内的确定性适配；无需更换 Execution / Evidence / Analysis / Delivery 合同。

## 1. 已存在的实际链路

| 边界 | 现有文件与符号 | 输入、输出及限制 |
|---|---|---|
| HTTP 身份 | `apps/api/app/api/chat.py:chat` | `resolve_chat_memory_principal` 得到服务端 IdentityPrincipal；`get_identity_service(settings).authorization.resolve(principal)` 得到 AuthorizationContext |
| 版本冻结 | `application/runtime_snapshot_provider.py:RuntimeSnapshotProvider.freeze` | 传 `ScopeRegistryContext(actor_id, role, workspace_preference, authorization_revision, auth_session_id, identity_version, primary_department_id)`；返回 RuntimeSnapshot；不存在有效 release/registry 时拒绝 |
| 输入封装 | `application/query_envelope_service.py:QueryEnvelopeService.build` | 只接受 ChatIngressRequest/V2/V3；需 principal、authorization_context、owned session revision source、runtime_snapshot、request_id、root_span_id、restricted_snapshot_enabled，V3 还需 network_context |
| Routing | `application/route_plan_service.py:RoutePlanService.plan` | 只接受 `packet: ContextPacket`、`envelope: QueryEnvelope`、可选 continuation/lineage；内部调用 GoalRoutingService |
| 自然语言识别 | `application/goal_routing_service.py:GoalRoutingService.route` / `_prepare_candidate` | 常规请求先调用 `_understanding.understand(packet)`，之后才进行 LF metric 确定性覆盖；不是 BI 参数入口 |
| 授权 | 同上 `route`；`application/authorized_scope_service.py:AuthorizedScopeService.authorize` | 使用与本请求绑定的 registry、resolved semantic scope、goal types、LF subject，生成 grant；随后 `ResourceAuthorizationRuntimeService.decorate` 检查当前权限版本与正式权限上下文 |
| 路由验证 | `application/route_plan_service.py:_build_plan` / `_validated` | 建立 QueryEnvelope hash / ContextPacket 引用，调用 RoutePlanValidator.validate 与 AnalysisDirectiveService；均是服务内部实现，不是外部可调用 HTTP API |
| Chat 执行入口 | `application/chat_service.py` 中 `governed_analytics_chat_primary.run` | 仅在 envelope、packet、planned route、grant 均完整时进入正式 LF 主链 |
| LF 请求编译 | `application/governed_analytics_chat_primary.py:GovernedAnalyticsChatPrimary.run` | 读取 approved metric selection，解析 exact closure，构建 catalog 与 RuntimeLineage，调用既有 Execution compiler |
| Execution 编译 | `application/governed_analytics_execution_v2.py:compile_governed_lf_analytics_execution_v2` | 输入 catalog/query_id/closure/grant/QueryEnvelope ref/RoutePlan ref/directive/runtime_lineage/policy refs/period；输出 ExecutionInputV2 与单节点 ExecutionPlan |
| 受控取数 | `application/governed_analytics_tool_v2.py:GovernedAnalyticsToolV2.execute_v2` | 复验节点、scope、版本、profile/binding/quality gate、SQL template hash、预算，调用 SqlExecutor，封装 ToolResultEnvelopeV2 |
| 当前注入 | `application/container.py` 中 LF runtime 构造块 | `GovernedAnalyticsToolV2(request_catalog_factory=request_catalog_for_execution_input, executor=self.sql_executor, runtime_closure_provider=closure_provider)` 注册进 `CurrentOrchestrationRuntime(PlanExecutor([], tools_v2=[lf_tool]))` |

上述路径是已核对的源码事实；本次没有构造 Container、发起模型调用或查询真实 Oracle 来证明当前服务在线可用。

## 2. 可复用的销售能力与数据范围

`domain/db/catalog.py:LF_ACCEPTANCE_QUERY_IDS` 固定五个查询，其中首批销售使用三个：

| 语义 metric_id | Execution query_id | 维度 / 时间角色 |
|---|---|---|
| `sales_order_count` | `sales_order_count_by_month` | `sales_month` / `sales_order_period` |
| `sales_amount_total` | `sales_amount_total_by_month` | 同上 |
| `sales_actual_payable_total` | `sales_actual_payable_by_month` | 同上 |

另两个是物流发货数与发货量，首批销售看板不因“中台”名称自动扩展它们。metric→query 的现有映射位于 `application/lf_analytics_request.py:_QUERY_BY_METRIC`，以后应提取成可复用的确定性选择函数，保持一份映射，不在 HTTP、Agent 和 BI 各写一次。

正式 LF 资产在 `apps/api/data/analytics-runtime/lf-acceptance/`。`ExactLfRuntimeClosureProvider` 固定加载已批准版本并执行 schema fingerprint preflight。当前 `container.py` 连接映射为 `sales_lf_2024_2025 → sales_db` 与 `logistics_lf_2024_2025 → express_db`。不存在产品、客户、任意字段分组的通用 LF 查询接口；看板不能先显示这些筛选项再尝试拼 SQL。

本地 `analytics.source_profile=validation_snapshot` 与 `apps/api/data/lf_ceshi_analytics.db` 是另一数据配置，不等于正式 LF Oracle 闭包。此前公开的 2018–2020 历史快照也不是 LF 2024–2025 的运行数据。本批不得以旧快照作为正式 LF API 查询失败后的替代数据。

`GovernedMonthlySalesToolV2`（P0 OR operational）虽然已有工具、编译器及测试，但未在当前 Container 注册，不能宣称它是当前 live API。

## 3. BI 可信输入的准确缺口

### 3.1 现有构造器能做什么

1. HTTP 层可沿用 `require_session_capability(BUSINESS_ANALYTICS_CAPABILITY)`；actor 必须来自正式登录依赖，不从请求 body 接受 role/user_id。
2. 对确实走现有 QueryEnvelope 的入口，需要 IdentityPrincipal 与 AuthorizationContext 二者。只拿到 AuthorizationContext 不能直接调用 QueryEnvelopeService.build。
3. `application/session_message_service.py:SessionMessageService(store, owned_mode=True, actor_id=principal.user_id)` 提供 `create_session` / `current_revision`；现有 `api/chat.py:_owned_session_service` 是内部 helper。必须使用用户拥有的会话，不能传一个无所有权校验的常量 revision=0 假对象。
4. RuntimeSnapshotProvider.freeze 可直接复用，参数见上表。不能用浏览器传入的版本号替换其结果。
5. `ContextPacket` / `AgentRunEnvelope` 现有 DTO 可以承载无历史的一次请求（selected_turns 为空），但是否让 BI 占用一个用户可见聊天会话应在入口合同中明确；本次不额外建立 BI memory store。

### 3.2 现有构造器不能做什么

- `domain/query_routing/query_envelope.py:QueryInput` 只有 `raw_query / locale / timezone`；RequestedResources 只有知识库、文档、附件的偏好，没有 metric、period 或任意数据源执行授权。
- `schemas/chat_ingress.py:ChatIngressRequest` 需要 message 和 conversation_session_id，没有结构化销售查询。
- `GoalRoutingService.route` 没有 `metric_id`、typed period 或外部 candidate 参数。`resolve_subject_reply` 是澄清/续接用途，不能借它伪装 BI 首次查询。
- `RoutePlanService.plan` 没有外部 GoalRoutingResult 参数；其 `_build_plan` / `_validated` 是内部方法，跨模块直接调用会形成维护脆弱的私有耦合。
- `AnalysisDirectiveService.build_v2` 再次调用 `select_lf_analytics_request(plan.query_resolution.effective_query)`；`GovernedAnalyticsChatPrimary.run` 也再次按文本选择 metric。因此只给 GoalRoutingService 增加 typed 分支仍不够，后两个消费者必须使用同一个已验证的语义选择。
- 当前 QueryEnvelope hash 不包含另行传入的 typed 参数；在 envelope 外挂一个未经 hash/trace 绑定的字典，会让审计/replay 与真正执行参数不一致。

将 metric/date 拼成中文后调用现有 chat 是兼容演示方案，**不是确定性的 BI 数据接口**。它可能调用模型、重新解释参数，且受多 Goal 开关影响。本批目标不应采用这一方案并声称已完成统一受控 API。

## 4. 建议首批方案（待实施的具体变更）

下列构造方法与示例是本专项的候选项；总边界以[主决策文档](../decisions/2026-10-19-enterprise-data-service-boundary-v1.md)为准。主方案选择无聊天记忆的结构化请求，不能假造会话；本文 owned session 方案仅记录既有构造器的兼容限制，不表示已决定让 BI 创建聊天会话。

### 4.1 HTTP 合同

建议新增 `POST /api/data/sales/query`，首批一次查询一个 metric，BI 为三个指标发三个有界请求。示例是新合同建议，当前代码尚无该路由：

```json
{
  "contract_version": "sales-data-query.v1",
  "conversation_session_id": "owned-session-id",
  "metric_id": "sales_amount_total",
  "dimension_id": "sales_month",
  "period_start": "2025-01-01",
  "period_end_exclusive": "2025-04-01"
}
```

只接受三种已批准销售 metric、sales_month、完整月边界和服务端允许的数据覆盖范围。时区使用现有 Asia/Shanghai 约定。未知字段拒绝；客户端不得提交 query_id、SQL、表名、连接、源版本、ScopeGrant、actor、字段策略或运行 envelope。

为什么外部 DTO 用 metric_id 而不直接用 query_id：Routing 接受业务语义；Execution 才选择 catalog 查询。当前 `_prepare_candidate` 的文档也明确 execution IDs 不进入该边界。

若 BI 会话不应进入聊天历史，可在同一个版本化入口设计中明确 request-scoped、无记忆的上下文；这需要增加 QueryEnvelope 对非会话消费者的明确语义，不能假造现有 OwnedSessionRevisionSource。最小第一批可以沿用真实 owned session 而不写用户消息，避免同时扩展会话语义。

### 4.2 必须补上的 Routing 合同和方法

以下是提议的新增名字，不是声称仓库已有这些 API：

1. `SalesDataQueryRequestV1` 外部 DTO 与 `StructuredSalesQueryV1` 已验证语义值对象；发布到 `docs/api/` 与 shared-types。使用新版 QueryEnvelope 或一个正式 versioned request ref，使 typed 请求的 hash 进入 RoutePlan.request_ref/trace/replay；不静默增加 V1 字段。
2. `QueryEnvelopeService.build_sales_query(...)`：同现有 build 的 principal、authorization_context、owned revisions、runtime snapshot、request/trace 参数；使用服务器指定 workspace=business、delivery=analysis，不接受伪造控制字段。应在 service 内共享身份/版本封装，不复制整段 chat HTTP 逻辑。
3. `GoalRoutingService.route_sales_query(packet, envelope, query)`：只把白名单 metric/period 映射成已注册 sales_order subject、business.descriptive_analysis Goal、确定性 time_scope。跳过语义模型；然后调用与自然语言路径相同的 authorization 收尾。现有 `AuthorizedScopeService.authorize(... lf_subject_ref="sales_order")` 与 `ResourceAuthorizationRuntimeService.decorate(...)` 必须保留。需从 `route` 提取共享收尾，而不是在新模块重写角色/RBAC规则。
4. `RoutePlanService.plan_sales_query(...)`：在同一服务内消费上述结果，复用 `_build_plan`、`_validated`。使 typed metric 在正式语义引用中可验证，并交给 AnalysisDirectiveV2，不再反向从生成的中文解析。若现有 RoutePlan 字段无法承载该选择，需新增版本/typed sidecar合同并由 validator 复验。
5. `AnalysisDirectiveService` 及 `GovernedAnalyticsChatPrimary` 的 LF selection 使用共享的“已验证语义选择 → existing selection”函数。保留旧文本入口兼容；typed 分支必须断言 selection 与新请求 hash、RoutePlan、directive 一致。不能仅为了方便把任意 selection 参数插入 Execution 旁路。

这是新增 Routing 输入能力，需要 ADR/合同审阅；不是单纯把一个现有方法换个名称。实现时至少更新 QueryEnvelope ingress 类型、Routing构造/验证、相关 shared-types、追踪/replay兼容测试；若 SSE DTO 没变化，不需要人为增加 SSE event。若实际修改了 SSE 字段，遵守仓库五处同步规则。

### 4.3 共享数据服务与展示

将 `GovernedAnalyticsToolV2` 中现有受控执行作为独立模块的唯一数据访问实现；工具 adapter 保留 `AgentToolV2` 输入输出协议，BI 经过上述可信 Routing 后进入同一编译/执行/证据路径。无需让同进程 Agent 回环 HTTP。

不要直接把 ToolResultEnvelopeV2 全量返回浏览器：其中有内部 policy refs/lineage。BI 应消费现有 Evidence/Analysis/Delivery 的安全图表、表格投影；若现有 AnswerViewModelV2 图表/表格足够，优先直接复用。HTTP 数据 DTO 若必须新增，仅携带允许展示的 metric、unit、period、observations、来源/期间/截止时间、limitations、request/trace标识，不把裸 backend rows 作为结果。

同样，累计/对比等计算属于现有 Analysis，不能在 API handler 或 BI 里重新定义金额/币种/状态口径。首批图表显示现有月聚合，空值与不存在数据明确区别。

## 5. Tool / Registry / HTTP 接入能力核对

| 已具备 | 准确位置 | 尚缺什么 |
|---|---|---|
| Native 工具协议 | `application/agent_tools.py:AgentToolV2`，`execute_v2(node, context, typed_input, runtime_lineage_ref, cancellation, *, idempotency_key, execution_round, superstep)` | 不是可公开接收客户端 grant 的通用 HTTP API |
| 工具实例选择 | `application/plan_executor.py:PlanExecutor.__init__` 将 tools_v2 按 tool_name 存入字典 | 不是连接器管理后台，也不是自动发现 ERP/MES/OA 的插件市场；同名 adapter 的部署选择仍由 DI 决定 |
| 来源/能力注册 | `domain/agent_run/registry.py:SourceRegistration` / AgentRunRegistry | 声明 source_type、status、capabilities及授权指纹；不包含任意远端URL或HTTP认证配置 |
| 查询目录 | `domain/db/catalog.py:QueryCatalog` | 当前 LF固定模板适配 SQL；不能将 JSON 返回视为已具备指标口径 |
| SQL 执行协议 | `domain/db/executor.py:SqlExecutor` / RoutingSqlExecutor | 只读连接、参数、取消由实现承接；非 SQL 系统不应伪装成 SqlExecutor |
| 有界 HTTP 传输 | `infrastructure/governed_http.py:GovernedHttpClient` | 已有 DNS pinning、destination policy、超时/响应体限制、禁自动重定向/代理回退；仍需各数据源的 typed request、身份委托、语义映射、版本/质量与policy proof |
| HTTP 工具实例 | `infrastructure/aihot_http.py:AIHotHttpReader` 与 `application/aihot_read_tool.py` | 展示了复用传输及授权回调的方式，但属于新闻读取，不能直接当作销售/ERP connector |

因此长期 JSON / ERP / MES / OA 可以各自实现同一 Execution extension point，复用控制面与传输；本批不创建通用连接器框架、不提前实现写回接口、不合并知识库。引入一种真实源时才增加其 adapter、明确定义输入输出和失败行为。

## 6. 配置、验收与回退要求

当前读到 `.env` 中 enterprise_resource_authorization_v1、sales_logistics_analytics_v1、query_envelope_v1、execution_langgraph_v1 均为 true；这只证明本机配置意图。API reload=false，任何代码/配置修改的生效都需明确重启并核对。

新结构化数据入口是新 runtime capability，必须有默认 False 的 FF_V2 开关、根 .env 中文注释、.env.example 安全默认值、两份 YAML 审计镜像，以及真实入口 guard。关闭后恢复既有 Agent 路径，BI显示不可用，不回落到旧 BusinessService 或公开静态快照。开关不能绕过鉴权、资源权限或证据校验。

首批必要验证：

1. 同一身份/期间/指标经 Agent 与 BI，进入相同 catalog/compiler/executor，金额、单位、版本和limitations一致；typed BI路径不调用语义模型。
2. 匿名401，缺功能/源权限拒绝；授权修订变化/失效grant在取数前拒绝；不同用户的源与结果不串用。
3. 未知 metric/维度/字段/SQL参数、非整月或超范围日期拒绝；请求hash随typed参数变化；篡改参数不能保留旧hash通过。
4. LF profile/binding/schema/quality gate不一致时 fail closed；真实连接不可用显式错误，不使用2018–2020快照替代。
5. cancellation、timeout、row/byte budget、Decimal/空值语义、关开关回退、HTTP安全错误、审计都覆盖。
6. 复用 `test_governed_analytics_execution_v2.py`、`test_lf_runtime_closure.py`、`test_governed_monthly_sales_tool.py` 与既有 routing/authorization tests；新增 typed入口针对真实差异的合同测试。
7. 最终还需用现有登录账号真实调用 LF API，与数据库批准对照口径核对。离线测试不能替代此验收。

本次仅阅读源码与必要非密配置，未运行上述测试、未验证真实连接或数据可用率、未修改任何运行代码。没有读取密码/token，也没有新增或改变授权。主要未解点是 typed BI请求进入现有Routing的版本化合同，不能以“已经有工具”跳过这一步。
