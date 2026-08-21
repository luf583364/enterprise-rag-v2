# ADR：销售物流分析接入五层唯一主链 v1

## 状态

**Accepted — Owner 于 2026-08-21 接受。**

Owner 已于 2026-08-21 批准业务语义输入 `DA-P0-2026-08-21`，并授权编写本跨层 ADR。
Owner 随后明确接受本 ADR，并因 Claude Code 停工，授权 Codex 通过子代理执行 DA-2 及后续批准批次。
该授权允许进入合同骨架与实现，但不自动批准真实流量切换；每个 phase gate 和最终 cutover 仍需 owner 决定。

## 背景

当前架构权威是唯一五层主链：

```text
Query Routing -> Execution -> Evidence -> Analysis -> Delivery
```

仓库已有 RoutePlan、ExecutionPlan/ExecutionResultBatch/ToolResultEnvelope、Evidence、
VerifiedAnalysisSnapshotV2、AnalysisOutputEnvelopeV1、DeliveryPlan、AnswerViewModelV1 和
ReportSnapshot 等合同与实现 seam，但真实聊天中的业务描述性分析仍通过
`LegacyExecutionIntentAdapter -> BusinessService` 兼容路径执行 SQLite 分析。
`delivery.report_request` 已注册 Goal，但自然语言报告路径仍未接通。

销售物流计划原拟同时新增业务意图、查询计划、Evidence 元数据、分析输出和 Delivery 图表，
会改变多个相邻层合同。如果另建 `BusinessAnalysisIntent`、`BusinessQueryPlan` 或新的业务编排器，
将形成第二条执行管线，违反五层 ADR 和 owner 的 P0 决策。

同时存在三个必须隔离的数据世界：

- 已批准语义指向的 `OR_ORDER / OR_ORDERPRODUCT / EP_EXPRESSORDER`；
- DA-1 验证候选 `LF_CESHI`；
- 当前 SQLite `validation_snapshot` 兼容路径。

它们的 schema、时间范围、粒度和用途不同，不能混接或静默 fallback。

## 决策驱动因素

1. 只有一条顶层编排链，业务分析作为已注册能力加入 Execution；
2. RoutePlan 保持“声明目标和需求、不包含 SQL/工具”的边界；
3. 每个事实、指标、粒度、过滤策略、时间角色和数据画像都能版本闭包；
4. 新旧消费者能通过显式合同版本迁移，不发生静默 schema widening；
5. 订单头、商品明细、运单和桥关系不能相互放大；
6. Evidence 能证明指标定义、计算 lineage、维度坐标和来源；
7. Analysis 不能查库，Delivery/Report 不能重算或重查；
8. 默认关闭、可回滚，且开关不能绕过数据控制面。

## 决策

采用“**现有合同增量版本化 + Execution 内部受控分析查询规格**”方案。所有业务 Goal 都沿既有
`RoutePlan -> Execution -> Evidence -> Analysis -> Delivery` 主链执行，不新增业务顶层合同、
编排服务或平行执行管线。

```text
QueryEnvelopeV1
  -> RoutePlanV1 + AnalysisDirectiveV2 (adjacent artifact)
  -> existing ExecutionPlan (revisioned artifact; no public schema version today)
       -> GovernedAnalyticsQuerySpecV1 (Execution-owned, internal artifact)
  -> ExecutionResultBatchV2 / ToolResultEnvelopeV2
       -> analytics_data_view.v1 payload
  -> GovernedEvidenceBundleV2 + EvidenceSufficiencyDecisionV2
  -> AnalysisInputV2
  -> VerifiedAnalysisSnapshotV3 + AnalysisOutputEnvelopeV2
  -> DeliveryPlanV2 + AnswerViewModelV2
  -> ReportSnapshotV2
```

`AnalysisDirectiveV2` 是 RoutePlan 的相邻派生物，不嵌入或修改冻结的 RoutePlan v1。
`GovernedAnalyticsQuerySpecV1` 是 Execution 内部 artifact，由执行规划器从已授权的 RoutePlan、
Directive、ScopeGrant、DataProfile 与 Registry 版本确定性编译；它不是另一份顶层业务计划。

## 合同策略

| 边界 | 决策 | 原因/兼容策略 |
|---|---|---|
| `QueryEnvelopeV1` | 不变 | 已冻结的客户端/服务端信任边界 |
| `RoutePlanV1` | 不变 | Goal、evidence requirements、scope refs 已能表达顶层需求；不加入 SQL、字段或工具 |
| `AnalysisDirectiveV2` 及其 ref/decision/projection | 新版本 | 补充 metric、dimension、time role、filter policy、comparison basis 与 semantic registry version，并让引用携带 schema version |
| 现有 `ExecutionPlan` | 结构不变 | 当前实现没有公开 `schema_version`，本 ADR 不把它追认为 v1；节点继续引用 capability 和 typed input artifact |
| `GovernedAnalyticsQuerySpecV1` | 新增 Execution 内部 artifact | 承载稳定 query ID 和已冻结的治理引用，不成为跨层主计划 |
| `ToolResultEnvelopeV2` / `ExecutionResultBatchV2` | 从 v1 增量版本化 | 复用全部 v1 外壳不变量，显式加入新的 discriminated payload；旧 payload 有纯 v1→v2 adapter |
| `analytics_data_view.v1` | 新 payload kind | 表达带 metric definition version、grain、coordinates、time role、unit status 的分析数据视图 |
| `GovernedEvidenceBundleV2` / `EvidenceSufficiencyDecisionV2` | 新版本 | 现有 MetricObservation/RequirementCoverage 不足以闭包跨粒度、指标版本和维度坐标 |
| `AnalysisInputV2` | 新版本 | 要求 Analysis 对 metric/grain/time/dimension closure 做确定性验证 |
| `VerifiedAnalysisSnapshotV3` | 从现有 V2 增量版本化 | 复用事实与 claim closure；计算/比较数值改为拒绝 float 的 Decimal-safe V3 值对象，并绑定 AnalysisInput、Bundle、Scope、Runtime 与 Directive refs |
| `AnalysisOutputEnvelopeV2` | 从 V1 增量版本化 | verified data views 使用 Decimal-safe V2 单元格，并与 VAS、Evidence、field policy、RuntimeLineageRef 和 snapshot ref 逐值闭合 |
| Delivery request/plan/result/projection V2 | 从 V1 增量版本化 | 复用 section/block/citation 规划；typed input 改为 AnalysisOutputV2，refs 带 schema |
| `AnswerViewModelV2` | 从 V1 增量版本化 | 复用布局语义；metric/table/chart 使用 Decimal-safe V2 值对象，事实文本和值必须解析到 Analysis，Citation 只消费 Evidence-safe catalog；delivery plan ref 带 schema |
| `ReportSnapshotV2` | 从现有快照增量版本化 | 增加 typed AnswerView/Analysis lineage refs；继续禁止重查和重新分析 |

### 为什么 ToolResult 外壳也发布 v2

虽然 v1 外壳字段足够，但在 v1 discriminated union 中直接加入新 payload 会让旧消费者面对未声明的
variant，属于静默合同扩展。发布 v2 可保留相同 provenance/policy/runtime/scope 语义，同时强制消费者
显式声明支持。兼容适配器只转换旧 envelope 的结构，不执行查询、不补造字段、不改变授权范围。

拒绝“保持 v1 名称但悄悄新增 payload”方案。

### 稳定基础引用与 v2 嵌套合同闭包

不能只更换顶层版本字符串。DA-2 必须生成一张可测试的 schema dependency graph，并对所有直接嵌入
已变化类型、或把版本写成 `Literal` 的 DTO 显式发布 v2。最低闭包如下：

当前 `RuntimeRef.contract_version` 硬编码为 `tool-result.v1`，不适合作为长期跨层谱系。新增两个小型、
provider-neutral 的基础合同：

```text
VersionedArtifactRefV1
  artifact_id + artifact_schema_version + revision + artifact_hash

RuntimeLineageRefV1
  release_id
  runtime_data_profile_refs[]       # VersionedArtifactRefV1
  capability_registry_version
  source_binding_versions[]
  policy_snapshot_version
  lineage_hash
```

`RuntimeLineageRefV1` 不包含 `tool-result.v*` 字面量，也不替代各 envelope 自己的 `schema_version`。
它从 Execution 开始沿 Evidence、Analysis、Delivery、AnswerView 和 Report 原样传递；下游只能验证或引用，
不能改写。现有 `RuntimeRef` 保留给 v1 compatibility，不静默改 union。

| 新/升级合同 | 必须同步变化 |
|---|---|
| `AnalysisDirectiveRefV2` / `AnalysisDirectiveDecisionV2` / `AnalysisDirectiveDecisionRefV2` / `AnalysisDirectiveStateProjectionV2` | 引用中显式携带 `analysis-directive.v2`，不能让 v1 ref/decision 指向 V2 |
| `ToolResultEnvelopeV2` | 嵌入 `RuntimeLineageRefV1` 和新的 payload union；其 canonical hash 按完整 v2 对象重算 |
| `ExecutionResultBatchV2` | 只嵌入 `ToolResultEnvelopeV2`；batch hash/revision 不复用 v1 值冒充 v2 |
| Evidence ingress/processing/admission v2 DTOs | 其 batch/runtime/candidate/item typed refs 接受且只接受对应 v2 artifact |
| `EvidenceCandidateV2` / `GovernedEvidenceItemV2` | 加入 analytics observation content，并绑定 v2 envelope hash |
| `RequirementCoverageV2` | 覆盖 metric definition、grain、coordinates、time role 和 filter policy requirements |
| `EvidenceSufficiencyDecisionV2` | 嵌入 `RequirementCoverageV2`，绑定 `GovernedEvidenceBundleV2` |
| `AnalysisInputV2` | 同时绑定 `AnalysisDirectiveV2`、BundleV2、DecisionV2 及其 hash/version |
| `VerifiedAnalysisSnapshotV3` | 保留 V2 分析语义，使用 VersionedArtifactRefV1 绑定 BundleV2/DecisionV2/DirectiveV2 |
| `AnalysisOutputEnvelopeV2` 及 projection V2 | 嵌入 RuntimeLineageRefV1，并用 VersionedArtifactRefV1 绑定 VerifiedAnalysisSnapshotV3 |
| Delivery request/plan/result/state projection V2 | typed request 嵌入 AnalysisOutputEnvelopeV2；plan/ref 全部声明 schema version |
| `AnswerViewModelV2` | 使用 VersionedArtifactRefV1 绑定 DeliveryPlanV2 |
| `ReportSnapshotV2` | 使用 VersionedArtifactRefV1 绑定 AnswerViewModelV2、AnalysisOutputEnvelopeV2 和 RuntimeLineageRefV1 |

没有嵌入变化类型的基础值对象可保持原结构和版本；但它们必须通过 `VersionedArtifactRefV1` 被引用，不能修改
既有 `Literal`。v1→v2 adapter 为纯投影：它生成新的 v2 IDs/hashes/version refs，保留原 scope/provenance
语义，不查询数据、不凭空填写 analytics closure。旧 payload 缺少 V2 必填闭包时只能保持 compatibility
用途，不能被适配成 `analytics_data_view.v1`。

## AnalysisDirectiveV2

V2 在 v1 分析意图基础上增加以下引用，不携带物理表列或自由 SQL：

```text
metric_refs[]              # metric_id + definition_version
dimension_refs[]           # dimension_id + definition_version
time_role_ref              # 例如 sales_order_period
filter_policy_refs[]       # 例如 sales_order_metric_validity.v1
comparison_basis?          # period / segment / baseline 的确定性定义
semantic_registry_version
requested_output_shapes[]
```

Routing 只解析用户目标与确定性业务槽位。它不得决定表、列、JOIN、去重表达式或数据库 provider。
缺少必需时间范围、指标不可用、维度未授权或单位不兼容时，返回 clarification/refusal，不能让模型改写。

## GovernedAnalyticsQuerySpecV1

Execution 内部规格至少冻结：

```text
query_id + query_version
capability_id
metric_refs / dimension_refs / time_role_ref
filter_policy_refs
source_binding_version / data_profile_version
authorized_scope_grant_ref / row_policy_ref / field_policy_ref
expected_grain / dedupe_key_refs
result_schema_ref
parameter_bindings_ref
timeout / row_limit / byte_budget / cancellation policy
spec_hash
```

规格只引用 Query Catalog 中 owner-reviewed 的参数化模板。不得携带客户端 SQL、任意表列、动态 JOIN
或未注册公式。执行器必须在数据库端显式只读，并落实 timeout/cancel、源端行数限制和客户端硬上限。
重试只能更换已批准 query version 或缩小范围，不能拓宽 scope、数据画像或字段。

## analytics_data_view.v1

该 payload 是 provider-neutral 的分析数据视图，不暴露 Oracle DTO。每个 observation/cell 至少包含：

```text
metric_id + metric_definition_version
value_decimal / null_state
unit_code + unit_semantics_status
fact_grain + dedupe_policy_ref
dimension_coordinates[]
time_role_id + period_start/end + timezone
filter_policy_refs[]
source_provenance_refs[]
computation_provenance?    # formula_ref + input observation refs + executor/method version
limitation_codes[]
```

订单头金额、商品明细计算值和运单吨数不得放进一个没有 grain 的通用数值数组。
Decimal 不得经 float 中转。Execution 只记录计算方法、公式引用、输入 observation 引用和计算 provenance，
不能生成 Analysis 所有的正式 `CalculationLineageV3` 或 calculation Claim。

## Evidence 与 Analysis 闭包

Evidence V2 对每个 observation 验证：

- 指标定义版本、状态策略、时间角色、粒度和去重策略一致；
- Source Binding、DataProfile、ScopeGrant、row/field policy 与 Execution provenance 一致；
- 维度坐标完整且没有受限字段泄漏；
- 多源内容分别有来源与时间指纹；
- 计算 provenance 保真且输入 observation 可解析，raw/UNCONFIRMED 不被升级为正式 KPI；
- M:N 无分摊时，运单事实没有被复制到订单或商品粒度。

不满足闭包时只能：返回有限 delta requirement、`stop_with_limitations` 或拒绝。Evidence 不直接调用工具。

AnalysisInputV2 只消费已准入 Evidence。Analysis 必须区分 fact、calculation、comparison、inference、
recommendation；所有事实和数字解析到 Evidence IDs。只有 Analysis 可以验证 computation provenance，
生成正式 `CalculationLineageV3` 和 calculation Claim。单位不兼容、币种未知或无分摊关系时，不生成
相关比较 claim。Analysis 不能直接访问数据库、Query Catalog、BusinessService 或工具。

## P0 语义绑定

所有实现必须引用
[`sales_logistics_business_semantics_p0.md`](../analytics/sales_logistics_business_semantics_p0.md)
中的 `DA-P0-2026-08-21`，尤其包括：

- `TOTALAMOUNT` 与 `REALTOTALPRICE` 两个订单头指标及其严格命名；
- `SALECOUNT × SALEPRICE` 的 calculated lineage；
- 销售状态 4/5、锁定 7 与物流状态集合；
- metric-specific 日期角色；
- `sales_customer` 与 `logistics_customer` 分离；
- source IDs、司机/车辆子关系和 M:N bridge；
- 无分摊不复制吨数；
- `carrier_freight_raw` 与所有 UNCONFIRMED 限制。

物理列变化只通过新 Source Binding/DataProfile 版本处理，不能改 metric_id 的业务含义。

## DataProfile 与 Source Binding 门禁

DA-2 必须先发布能分别描述销售源和物流源的版本化 DataProfile，至少包含：

- source/schema 标识的安全引用；
- schema fingerprint、binding version、profile version；
- 主键/唯一性观察、行数、时间范围、数据质量摘要；
- source observation time、content/snapshot fingerprint、`data_as_of`；
- 已知 limitation 和 sentinel/null 策略。

OR+EP 可以是一个显式复合 profile；它与 LF_CESHI、SQLite 属于不同 profile family。请求、ScopeGrant、
Execution、Evidence 与 Analysis 的 provenance 必须闭包到同一个 profile 组合。绑定缺失、版本不一致或
profile 变化时 fail closed；不得自动 fallback 到另一个 profile。

Delivery 不在 AnswerView 或 ReportSnapshot 的开放字典中补 profile 字段。闭包通过不可变引用链完成：

```text
AnswerViewModelV2.delivery_plan_ref
  -> DeliveryPlanV2.analysis_output_ref
  -> AnalysisOutputEnvelopeV2.runtime_lineage_ref / resolved Evidence refs
  -> DataProfile artifact ids + versions + hashes

ReportSnapshotV2
  -> typed AnswerView/Analysis artifact refs
  -> the same immutable lineage chain
```

V1 Delivery/AnswerView/Report 继续服务 compatibility 路径；V2 链路不让它们引用 V2 artifact。禁止把
profile 信息塞进自由 `source_snapshot` 字典而不升级合同。

## 控制面与安全

该能力不改变以下强制控制：Authentication、RBAC、capability allowlist、AuthorizedScopeGrant、
source/entity binding、row policy、field policy、read-only enforcement、budget、audit、trace、release
provenance 和 evidence verification。

普通分析结果不得包含电话、完整地址、联系人、司机或车辆号等敏感/待授权原值。车辆和司机若只用于过滤，也必须在
Execution 内通过不放大事实的受控关系处理，不进入 payload。SQL、凭据、内部 policy 表达式、Oracle
异常栈和未授权列不得进入 SSE、Evidence、模型上下文、AnswerView 或 ReportSnapshot。

## Feature Flag 与回滚

首个运行时接线批次引入：

```text
FF_V2_SALES_LOGISTICS_ANALYTICS_V1
```

要求：

- `FeatureFlags` typed field 默认 `False`；
- `.env.example` 与 `application.example.yaml` 为 `false`；
- 本地 `.env` 和 `application.local.yaml` 仅按 owner 当前验证意图设置，并有中文依赖/回滚说明；
- flag 必须守在 Goal 进入新 Execution capability 的真实边界，而非只显示在 health；
- 先决 rollout flags 至少包括 `FF_V2_DB`、`FF_V2_QUERY_ENVELOPE_V1`、
  `FF_V2_GOAL_ROUTING_V1`、`FF_V2_AUTHORIZED_SCOPE_GRANT`、`FF_V2_ROUTE_PLAN_V1`、
  `FF_V2_EXECUTOR`、`FF_V2_EVIDENCE_BUNDLE`、`FF_V2_EVIDENCE_JUDGE`、
  `FF_V2_VERIFIED_SNAPSHOT`、`FF_V2_AGENT_RUN_DELIVERY` 和 `FF_V2_DELIVERY_VIEW_MODEL_V1`；
  使用实体维度时还要求 `FF_V2_ENTITY_REGISTRY_V1`。DA-2 的配置同步测试必须验证实际字段名；
- 关闭后保留现有 SQLite/legacy 行为、日志和 SSE 合同；
- 开启后若 DataProfile、binding、policy、只读或 Evidence 失败，返回 typed refusal/limited outcome，
  **不得**静默回落到 SQLite，因为两者数据画像不同；
- 不做双跑真实 Oracle 的 shadow/canary，除非 owner 单独批准预算、数据最小化和审计方案。

关闭 flag 并重启 API 才完成运行时回滚；合同和 registry 可以保留但不可达。旧路径删除和 primary
cutover 是后续独立 owner gate，不属于本 ADR 自动授权。

## 最小垂直切片

ADR 被接受后，第一切片仅实现：

```text
goal: business.descriptive_analysis
source: DISSUSER.OR_ORDER
metrics: sales_order_count, sales_amount_total, sales_actual_payable_total,
         locked_sales_order_count, locked_sales_amount_total,
         locked_sales_actual_payable_total
dimension: month (sales_order_period)
states: 4, 5 进入默认三指标；state 7 只进入三个 locked_* 独立指标，绝不计入默认指标
dedupe: source_order_id = ORDERID
surface: AnswerView metric grid + time table/chart + limitations + citations
```

明确不包含：商品明细、SALECOUNT、物流吨数、桥、履约率、运费/成本、自然语言 report_request、
Report 导出切流。它证明单源订单头粒度和五层闭包后，才允许按独立批次加入 item、shipment、bridge。

由于销售金额币种未确认，第一切片必须以 `currency=UNCONFIRMED` 携带 limitation；如果当前 Delivery
无法不误导地呈现未知币种，则金额卡片保持不可交付，不能默认人民币。

## 实施分批与职责

### DA-2：合同与数据画像骨架

- 扩展规范实体、指标/维度/status/time/grain/formula 元数据；
- 新增版本化 DataProfile、Source Binding 和合同测试；
- 发布本 ADR 规定的 v2 DTO skeleton；
- 不写业务 SQL，不接真实聊天主链。

按仓库 `AGENTS.md` 分工，这类 DTO/schema/service boundary 骨架由 Claude Code 生成并经 owner review；
Codex 只在已同意边界内做局部补丁、适配和类型收紧。

### DA-3～DA-4：执行与注册

- 沿唯一 Query Catalog/Execution capability 增加稳定 analysis query IDs；
- 落实 Oracle 显式只读、timeout/cancel、row/byte cap；
- 把 ScopeGrant 中 row/field policy refs 编译进执行；
- 扩展现有 Metric/Dimension/Entity Registry，不建平行 registry；
- 未确认单位、运价、分摊和日期角色保持不可用。

### DA-5～DA-8：主链与交付

- 接入五层唯一主链和 v1→v2 compatibility adapter；
- 增加 item/shipment/bridge 必须分别通过前序 gate；
- 自然语言报告只沿 `VerifiedAnalysisSnapshotV3 -> AnswerViewModelV2 -> ReportSnapshotV2`，不得调用会重查 SQLite 的旧报告入口；
- 四种导出的 renderer/layout 算法继续复用，但入口必须显式接受同一个 ReportSnapshotV2/ReportRenderModel 版本，不能把 V2 静默传给 V1 parser。

## 验收门槛

每一切片至少覆盖：

1. 合同 schema/compatibility：未知版本拒绝，嵌套 DTO/version/hash 全闭包，v1→v2 adapter 不重查、不扩权；
2. default-off、local-on、enabled、disabled rollback 和四个配置面同步；
3. OR/EP、LF、SQLite profile 混接 fail closed；
4. 只读事务、DML 拒绝、参数化、timeout/cancel、源端与客户端行数上限；
5. 状态 4/5/7 和物流状态集合边界；
6. 重复 `ORDERID` 不双算，订单头与明细 JOIN 不放大；
7. 1:N/M:N bridge、`ORDERNUMS` 多订单和无分摊不复制吨数；
8. SALECOUNT/tonne 不比较，unknown currency/freight 不冒充批准单位或成本；
9. Evidence closure、claim-to-evidence、Citation 单一映射；
10. Analysis/Delivery/Report 不访问 executor，报告冻结不重查；
11. PII/受限列不进入 payload、Evidence、SSE、AnswerView 或导出；
12. 旧业务 SSE 和 SQLite compatibility 在 flag off 时保持一致。

受影响批次必须通过 backend、frontend、evaluation 回归，并更新 API/shared-types/web event 五处合同（若 SSE
发生变化）。任何 phase gate 是否进入下一阶段仍由 owner 决定。

## 失败语义

| 条件 | 结果 |
|---|---|
| 授权、ScopeGrant、row/field policy、只读控制失败 | fail closed |
| DataProfile/Source Binding/Registry version 不闭包 | 边界拒绝，不 fallback |
| 指标单位不兼容或币种未知 | 去除相关 claim 或 limited/refusal；不换算、不补单位 |
| M:N 且无分摊规则 | shipment grain 可保留；订单/商品下推拒绝 |
| Evidence 不充分但仍有同 scope 预算 | bounded delta requirement |
| Evidence 冲突 | 保留冲突，阻止确定性 claim |
| Analysis 不可交付 | Delivery 不运行 |
| 可选图表不可表达 | 显式降级为表格；事实不变 |
| Report/导出失败 | 保留 Verified/ReportSnapshot artifact，返回安全失败状态 |

任何 silent fallback、隐式换算、默认分摊和数据画像切换均被禁止。

## 备选方案

### A. 只版本化新增语义闭包（采纳）

冻结 RoutePlan，使用相邻 Directive V2、Execution 内部 query spec、ToolResult/Evidence/AnalysisInput v2，
沿现有 Verified Analysis、Delivery 和 ReportSnapshot 结构做依赖闭包版本化，并复用其内部算法和值对象。
变化集中、边界清晰、可渐进迁移。

### B. 所有边界无差别统一发布 v2

拒绝。QueryEnvelope、RoutePlan 和现有 ExecutionPlan 没有语义变化，不升级。Execution 之后直接嵌入变化
类型的合同按依赖闭包升级；这是防止 silent change 的必要版本化，不是无差别重写。各层内部的 block、
claim、citation、renderer 算法和未变化值对象继续复用。

### C. 保持 ToolResult v1 并把新字段塞入 metadata/subject_refs

拒绝。旧消费者无法识别新 payload，指标 grain/version/time closure 也不可验证，构成静默合同变更。

### D. 新增 BusinessAnalysisIntent/BusinessQueryPlan/BusinessService 主链

拒绝。形成第二条编排和数据访问路径，重复 scope、Evidence、Citation 和报告逻辑。

### E. 延续 Legacy BusinessService，并由 ReportService 重新查询

拒绝。它无法证明五层闭包，且报告重查会使聊天答案与导出数据漂移。

## 后果

正面后果：

- 销售、物流、RAG 和报告共享同一主链与控制面；
- 业务语义、来源、粒度和版本可审计；
- 已有 AnswerView block、Report renderer/layout 与四格式导出算法得到复用；
- 每个批次可独立关闭并回到兼容路径。

代价：

- 首次接线前必须先补 DataProfile 与若干下游版本化合同；
- 未确认币种、单位、运价和分摊会主动减少可交付指标；
- 旧消费者需要显式 compatibility adapter；
- 跨源分析不能假装是原子快照，必须持续展示数据时点限制。

## Owner 接受记录

Owner 于 2026-08-21 接受以下事项：

1. 冻结 RoutePlan v1、以 AnalysisDirectiveV2 作为相邻 artifact；
2. Execution 内部名称为 `GovernedAnalyticsQuerySpecV1`，且它不是新的顶层业务计划；
3. 新增稳定 `VersionedArtifactRefV1` / `RuntimeLineageRefV1`，并让直接受影响的 ToolResult、Evidence、
   Verified Analysis、AnalysisOutput、Delivery、AnswerView 和 ReportSnapshot 按依赖闭包显式发布新版本；
4. 第一切片仅做 OR_ORDER 订单头六指标与月度视图：状态 4/5 的默认三指标，
   加状态 7 的三个 `locked_*` 独立指标；两组指标不得互相污染；
5. 币种未知时必须显式 limitation，不能默认 CNY；
6. `FF_V2_SALES_LOGISTICS_ANALYTICS_V1` 默认关闭，新路径失败不跨 profile fallback；
7. 原定由 Claude Code 生成的 DA-2 DTO/service boundary skeleton，因 Claude Code 停工，改由 Codex
   子代理在同一 ADR、测试和 owner gate 约束下执行。

本记录授权分批实现 DA-2～DA-8，但每批必须独立验证和提交；运行时默认关闭，真实流量切换仍需 owner
在对应 phase gate 明确批准。
