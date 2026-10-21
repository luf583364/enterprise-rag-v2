# 数据中台消费端与知识联合问答审计

日期：2026-10-19。范围：只读核对当前源码、合同、测试案例及三个明确的本地开关；本次只新增本文，不修改代码、不查询业务库、不启用新能力。

## 结论与本批边界

负责人确认的方向是：在当前后端内建立独立受控数据服务模块，Agent 和 BI 共同消费；后续接入 JSON、关系库、ERP、MES、OA 等结构化数据。非结构化知识库保留独立的检索、发布与授权能力，在 Agent 主链的 Evidence/Analysis 阶段进行有依据的联合回答。BI 不承载自然语言聊天，也不承担数据中台权限和指标口径。

已有代码并非从零开始：受控查询目录、业务/知识复合执行、Evidence 引用、VerifiedDataView、AnswerViewModel 及前端图表均存在。但当前销售 BI 实际读取报告 HTML，并未调用销售数据查询；不能把静态快照浏览当作共用数据 API 的验收。

最新源范围按父任务确认的 LF 2024–2025 与企业登录处理。前一批 LF_CESHI 历史静态展示不能替代这个范围，也不能据此开放匿名 LF 查询。本文没有读取 LF 业务数据或验证其覆盖期间。

## 已有、有限与缺口

| 能力 | 源码可确认的已有行为 | 有限或尚缺的部分 |
| --- | --- | --- |
| 企业 Agent 主入口 | `apps/web/src/api/business.ts::runBusinessTurn` 统一进入 `/api/chat`，传递会话修订、附件引用、网络绑定和分析产物引用；前端消费 SSE，不再用独立路由预检决定执行引擎。 | 这不是对所有中台来源的通用查询 API；需要把确定性数据查询能力通过现有 Execution 扩展点复用。 |
| 文档 RAG | `chat_service.py` 的 `document` 分支调用 `DocumentRagPrimaryRuntime`；`container.py` 组装 Execution/Evidence、知识分析、验证和 Delivery。已固定知识库的请求限制路由，不能落入未授权混合旁路。 | 文档可见性、已发布版本、索引和模型可用性仍需实际运行验收；代码接线不证明某份资料已经可检索。 |
| 记录与知识联合问答 | `GovernedKnowledgeRecordCompositePrimary` 在一个 ExecutionPlan 中执行一个获授权订单查询及选定的发布知识节点；复用同一个 Evidence/Analysis/Delivery 路径。 | 目标严格限定 `business.order.lookup` + `knowledge.question_answer`，两 Goal 不允许依赖关系；不能视为任意多源 Join 或销售经营分析加文档归因。 |
| 复合答案真实性 | `KnowledgeRecordAnalysisStrategy` 保留订单的 `exact_scalar` Claim 和文档的 `semantic_entailment` Claim；只把文档证据发送给知识模型，数据库数值保持结构化。缺少任一源或规则不能交付时整体拒绝，交付前再次校验两侧权限。 | 不自动推断“某制度适用于该订单”，不自动由销售下降推断原因；这种关联需要独立业务合同及证据。 |
| 传统混合分析 | 旧 `BusinessService` 有 `knowledge_enrichment` 和产品知识绑定实现，旧 `WorkspaceRouteDecision` 有 hybrid plan 类型。 | 企业资源授权打开时 `_require_bound_compatibility_source` 拒绝旧未绑定来源；`legacy_hybrid` 在受治理数据库模式也拒绝。不能因旧方法和类型仍在就复活这条旁路。 |
| 销售查询 | `lf_analytics_request.py` 明确映射销售额、订单数、实际应付总额和两项物流指标到已注册查询；`governed_sales_analysis.py` 和 `governed_sales_delivery.py` 产出验证过的数值及展示结果。 | 当前能力是受批准指标、时间角色、状态口径和维度的有限切片，不能接受任意 SQL/字段/数据库连接；产品、客户等筛选不得仅因 UI 需要就添加。 |
| 数据视图与引用 | 内部有 `AnalyticsDataViewPayloadV1`、`VerifiedDataViewV2`、`AnalysisOutputEnvelopeV2`；前端合同有 `AnswerViewModelV1/V2`，精确数值、缺失/冲突/脱敏状态、数据截止时间和引用可贯穿。 | 这些内部 DTO 不能原样作为公开数据中台响应，尤其不能外发内部 ScopeGrant、物理字段、连接或策略细节。需要一个薄的请求/响应边界。 |
| 图表与数据表 | `DeliveryMetricGridBlock`、`DeliveryChartBlock`、`DeliveryTableBlock` 已消费受治理 block；底层 `ChartPanel` 用已安装 ECharts，`DynamicResultTable` 支持访问、横向滚动、复制。 | V2 block renderer 明确限制类型，V2 当前图表只接受 line，其他图表显式降级；不能按 V1 的广泛类型宣称 V2 所有图表已可用。 |
| 当前销售 BI | `SalesBiView.vue` 读取 `sales_standard_v1` 报告列表与 HTML 预览；刷新、失权、身份变化、卸载会清除内容并取消请求。 | 没有类型化期间查询、指标查询、月度看板，也未连接上述受控数据服务。 |
| 开发免登录页 | `vite.config.ts` 仅 `apply: serve` 映射 `.audit/development-sales/` 中允许名称的 HTML，内容由离线导出脚本生成。 | 无数据 API、不能查询新期间；它是历史静态发布而非中台。正式 LF 数据沿登录，不复用这条免登录通路。 |
| 多源中台目标 | 有按来源绑定、查询目录、语义策略、工具结果和 Evidence 准入的复用基础。 | 本次消费者审计未证明 JSON/ERP/MES/OA 已接通；不能把目标来源列表写成已支持连接器清单。 |

## 引用与数据不能在前端重新推导

`EvidenceCitationCatalogBuilderV1` 对文档、数据库记录、指标观测分别生成安全引用位置，并将知识库私有 lineage 与公开引用区分保存。混合带 lineage 与不带 lineage 的文档会被拒绝。知识、订单、指标引用不能在 BI 根据字段名拼造，也不能从 Markdown 抽取后另建一份映射。

`AnswerViewModelV2` 验证指标值、单位、表格、图表与已验证数据视图一致；图表必须指向其可访问表格，引用必须解析到来源 Evidence。`packages/shared-types/src/answer-view-model.ts` 的 V2 保留 Decimal 字符串；图表绘制中的视觉转换不能替换权威原值或用于再次汇总。

因此首批 UI 可直接复用受治理 Delivery blocks，避免再实现一套指标计算、格式化、引用映射。整块复用旧 `AnalysisMessageCard.vue` 反而会带回报告冻结、导出和提问动作，偏离本次看板目的。

## 首批 BI 最小类型合同

下表区分已存在的类型与需要由主任务冻结的薄边界；建议字段不是声称已有 API。

| 边界 | 应使用的类型/字段 | 约束 |
| --- | --- | --- |
| BI 请求（待定名） | 明确的起止期间、允许的语义 `metric_id`、固定月粒度；内部 query_id 由 Execution 选择。比较需要明确两期范围。 | 只提交用户选择，服务端建立身份、来源绑定、授权范围、版本和查询计划。客户端不能传 role、授权结果、任意 SQL、物理表名或自由字段。 |
| 受控服务内部结果（已有） | `AnalyticsDataViewPayloadV1`、`AnalyticsObservationV1`、来源 QuerySpec 引用及 semantic closure。 | 只在 Execution/Evidence 边界使用，保持来源/口径/期间/策略证明，不把完整内部对象直接返回浏览器。 |
| 分析结果（已有） | `AnalysisOutputEnvelopeV2`、`VerifiedDataViewV2`。 | 按现有主链完成验证；不让 BI 从原始 rows 自行计算 KPI。 |
| 首批 BI 响应（薄封装待定名） | 现有 `AnswerViewModelV2`，加明确请求期间、已允许的来源显示名、来源版本/截止时间及必要状态。 | 优先包含 `metric_grid`、`data_table`、`chart`（line）、`limitations`、`citations`。不要求生成完整报告或持久化报告制品；不得为看板另造一份 Evidence/Citation。 |
| 状态（已有为主） | `ready/partial/refused/failed`、`reason_codes`、`data_as_of`；表格 cell 的 `supported/missing/conflicted/masked`。 | 空值不替换为零；受限结果显示限制；401/403清旧数据；不可用来源不悄悄退回 LF_CESHI。 |
| UI 渲染（已有） | `DeliveryMetricGridBlock`、`DeliveryChartBlock`、`DeliveryTableBlock` 与原 block registry。 | 用后端 `formatted_value` 和字段标签；无 Markdown 表格推断、无重新计算金额、无复制技术查询配置。 |

旧 `packages/shared-types/src/analytics.ts` 的 `BusinessAnalyticsRequest` 仅接受自然语言 `message`，旧 `StructuredAnalysisResult` 可说明既有形状，但不是首批受治理 LF API 的首选正式输出。BI 不应把期间筛选重新拼成自然语言，再经过模型解析后查询。

Agent 与 BI “同一套 API”至少应有同一受控服务入口、请求合同、语义/授权校验和执行实现；同进程 Agent 通过注册的 Execution adapter 调同一应用服务即可，是否必须 loopback HTTP 是部署选择，不应复制一套 SQL 实现来满足表面 URL 一致。对外 API 接口作为 BI 及将来独立服务消费者的边界。

## 登录、权限与启用状态

`api/chat.py` 的 `/api/business/analytics`、capabilities、details 均依赖 `require_session_capability(BUSINESS_ANALYTICS_CAPABILITY)`，冻结报告另要求 `report.generate`。BI 查询页应要求对应查询权限，不能继续仅凭 `report.read` 查询数据。

当前前端采用会话 Cookie；`identity.ts` 使用 `credentials: include`，`auth.authHeaders()` 仅为可选部署 API key。旧 `analytics.ts` 没有 Bearer 并不构成缺失登录认证的证据：同源 fetch 默认会携带会话 Cookie。新增客户端沿现有会话协议，不新造 token 存储。

源码配置核对：`FeatureFlags` 中 `document_rag_primary_v1` 与 `governed_knowledge_record_composite_v1` 默认关闭；本地 `.env` 中 `FF_V2_DOCUMENT_RAG_PRIMARY_V1`、`FF_V2_ENTERPRISE_RESOURCE_AUTHORIZATION_V1`、`FF_V2_GOVERNED_KNOWLEDGE_RECORD_COMPOSITE_V1` 为 true。复合能力配置检查要求受治理记录查询、知识语义分析、Goal 执行解析、资源路由及知识版本固定等依赖。本次未确认正在运行进程加载的值，不能由 `.env` 推断已完成当前生产切流。

## 可复用验证与首批验收

现有测试文件已经覆盖下列合同场景，本次仅阅读，未重跑：

- `test_document_rag_primary_chat.py`：单次检索、主链拒绝不退回旧生成、固定知识库防旁路、交付前权限失败不输出。
- `test_governed_knowledge_record_composite_primary.py`：一个计划与证据包、两源都必须成功、知识及数据库撤权、精确订单与验证规则、证据准入失败、合并 Claim 预算。
- `test_governed_knowledge_record_chat.py`：复合运行时缺失、权限范围变化、关闭后拒绝旧计划、交付消费者失败不重执行。
- `test_governed_sales_analysis.py`、`test_governed_sales_delivery.py`、`test_execution_result_contract_v2.py`：销售分析、语义闭合及受治理展示。
- `apps/web/src/components/delivery/AnswerViewRenderer.test.ts`、`blockRegistry.test.ts`：Decimal 字符串、受允许 V2 blocks、图表显式降级。
- `SalesBiView.test.ts`、`e2e/sales-bi.spec.ts`：请求取消、失权与旧数据清理；需要随查询看板替换报告专有断言。

首批最小验证应对同一获授权用户、同一期间和指标，分别由 Agent 与 BI 输入，比较服务端语义查询、结果值、来源版本及时间口径一致；并验证拒绝未登录/失权/超出源范围、指标白名单、错误日期、空结果、超时、迟到响应、关闭回退及审计。真实 LF 2024–2025 数值和数据覆盖需单独执行验收，不能用合成图表或旧静态快照替代。

## 收尾

- 解决的问题：明确当前报告页与目标查询看板的差距，定位可复用受控执行、混合问答和展示合同，避免复制数据访问和前端业务计算。
- 本次已确认负责人的判断：Agent、BI 应通过同一受控数据入口；非结构化知识库独立。未验证负责人已能独立判断具体 DTO 和运行开关。
- 仍需后续验证：共同服务实际接线、真实登录下 LF 来源范围和数值一致性。本审计没有改代码、查业务库或重跑测试，不作为上线或流量切换结论。
