# ReportRequestPlan v1

状态：已接入受管标准报表路径；网络 V3 标准引用兼容见[已批准修补](../decisions/2026-10-20-standard-report-network-v3-compatibility-proposal.md)，运行验收单独记录。

## 目的

`ReportRequestPlanV1` 是一个由服务端确定性生成的报表请求 sidecar。它把一个报表请求紧密绑定到精确的 `QueryEnvelope`、`RoutePlan` revision 和唯一 `delivery.report_request` Goal，同时只表达后续层需要的最小报表请求语义。

它不是第二份 RoutePlan，也不是执行计划。它不能决定 disposition、复制 Goal DAG 或 ScopeGrant，也不能携带 capability、Tool、指标、SQL、模板、比较 DAG 或执行节点。

权威关系是：

```text
QueryEnvelope
  -> RoutePlan + matching ReportRequestPlanV1
  -> verified ScopeGrant
  -> Execution compilation
```

## 顶层合同

```text
ReportRequestPlanV1
  schema_version = report-request-plan.v1
  report_request_plan_id
  revision
  request_id
  trace_id
  query_envelope_ref -> VersionedArtifactRefV1
  route_plan_ref -> VersionedArtifactRefV1
  report_goal_id
  request = StandardReportRequestV1 | AdHocReportRequestV1
```

标准请求的 `query_envelope_ref` 必须指向 `query-envelope.v1/v2/v3`，其 `artifact_id` 必须等于 `request_id`，revision 必须为 `1`。V3 保留包含 network context 的完整 canonical hash，不降版或删除网络绑定。`route_plan_ref` 必须指向 `route-plan.v1` 或 additive `route-plan.v2`，并携带精确的 RoutePlan ID、revision 和 canonical hash；下游消费者仍执行各自更窄的版本限制。

`report_goal_id` 必须解析到该 RoutePlan 中唯一的 `delivery.report_request` Goal。sidecar 不复制 Goal 内容；构建器和消费者必须通过绑定的 RoutePlan hash 核验 Goal。

`request_id` 与 `trace_id` 分别冻结，不由 sidecar 推断。当前 QueryEnvelope V1/V2/V3 compatibility 规则要求二者相等，因此 sidecar 同样 fail closed；未来若上游显式发布新的身份合同，sidecar 也必须显式版本化，不能静默放宽。

## 标准报表判别支路

```text
StandardReportRequestV1
  kind = standard
  report_family_id = sales_standard_v1 | logistics_standard_v1
  main_period
    schema_version = reporting-period-request.v1
    period_type = day | week | month
    period_start / period_end
  period_mode = completed | current_to_date | exact
  timezone
  locale
  report_profile_ref -> report-profile.v1
```

`main_period` 只表达主统计窗口，不包含比较或趋势窗口。日报必须为一个日历日；周报从周一开始且不得跨出该自然周；月报从月初开始且不得跨月。`completed` 和 `exact` 必须覆盖完整自然周期；`current_to_date` 可以在自然周期结束前截止。

`report_profile_ref` 是代码权威、带 revision 和 SHA-256 hash 的 `VersionedArtifactRefV1`。自然语言不能选择指标公式、状态桶、物理来源或模板。

## 临时报表判别支路

```text
AdHocReportRequestV1
  kind = ad_hoc
  authorized_analysis_output_ref
    -> analysis-output-envelope.v2
```

临时报表只接受一个精确的 AnalysisOutput artifact ref。字段名中的 `authorized` 不创建授权：该 ref 必须已经由同一请求的 additive ScopeGrant 合同批准，并在进入 Delivery 前解析和验证其完整 Analysis、VerifiedAnalysisSnapshot、Citation、Directive、Request 与 Scope 闭包。

因此 ad-hoc sidecar 的 `query_envelope_ref` 与 `route_plan_ref` 必须分别是 additive V2；V1 引用没有历史 AnalysisOutput 授权位，必须拒绝。本次标准报表兼容不批准 ad-hoc V3，仍拒绝该组合。

sidecar 不携带 ScopeGrant 副本，也不能把客户端提交或猜测的 artifact ID 提升为授权引用。

## 完整性与哈希

### 当前入口支持边界（2026-11-05）

| 请求 | 现有合同支持 | 运行条件 |
| --- | --- | --- |
| 标准销售报表 | QueryEnvelope V1/V2/V3；V1 日/周/月周期 | `governed_standard_reports_v1` 及原有规则、来源和报表权限 |
| 销售交互式周期 | 现有 ReportRequestPlanV2 的季度、半年、年度、自定义等周期 | 另需 `sales_report_interaction_v1`；仍受精确周期与数据窗口限制 |
| 标准物流报表 | 已有物流标准报表合同 | 必须另启用 `governed_logistics_reports_v1` 并满足物流权限和来源绑定 |
| 历史分析重组为报表 | 精确 QueryEnvelope V2 + RoutePlan V2 + 原历史 AnalysisOutput 授权闭包 | 不重新查询数据；V3 尚未批准 |
| 动态分析后生成任意报表 | 不因支持标准报表而自动具备 | 以已启用分析能力、目标绑定和交付合同为准 |

开关关闭或版本尚未批准不是可绕过的故障。运行时配置须从目标进程核实，本文不宣称当前进程开启全部能力。
历史分析的非 V2 请求在 Query Routing 返回 `AD_HOC_REPORT_VERSION_UNSUPPORTED`，不先返回 resolved 再到 sidecar 发生通用异常；不降级或删除网络绑定。自然对话对该边界、未支持的报表类别和周期给出具体说明，保留同一 reason code。

所有 artifact ref 都复用 `VersionedArtifactRefV1`，包含 artifact ID、artifact schema version、revision 和 SHA-256 hash。`ReportRequestPlanV1.plan_hash` 是完整 sidecar 的 canonical SHA-256；`to_ref()` 产生只指向该精确 revision 的 `ReportRequestPlanRefV1`。

未知字段在顶层及两个判别支路中均被拒绝。缺少 `kind`、混合 standard/ad-hoc 字段、未知判别值、错误 artifact schema 或不完整字段都会 fail closed。

## 层级边界

- Query Routing 生成并绑定 sidecar，但不生成执行节点。
- Execution 只能同时消费已验证 RoutePlan、matching sidecar 和 verified ScopeGrant；sidecar 不能单独执行。
- comparison/trend 窗口由 Execution 按受治理 report profile 编译，不能写入 sidecar。
- Evidence、Analysis 和 Delivery 不得用 sidecar 扩大授权或重新解释原始自然语言。
- 报告模板由 Delivery 的服务端 registry 选择，不能由 sidecar 或客户端指定。

## 回滚

该合同本身不改变运行时行为。关闭后续统一受治理报表 Feature Flag 时停止生成新的 sidecar；现有固定销售月报 V3 和旧 `/api/reports/generate` compatibility 路径保持各自现状。已持久化的 sidecar 只能作为不可变审计 artifact 读取，不能触发执行。

## 会话附件销售专题与调查

启用报表子 Agent 后，单附件销售分析沿用 `knowledge.attachment_full_text_analysis` 与对应的附件 grant。路由在 GoalSpec 的可选字段 `attachment_sales_question` 封存 `attachment-sales-question.v1` 的月份、比较口径、变化方向和地区，并记录 `ATTACHMENT_SALES_FOCUSED` 或 `ATTACHMENT_SALES_INVESTIGATION`。其他目标序列化时省略该字段。Supervisor 校验单目标、附件能力、附件引用及本次计划 hash。聊天回执使用 `report-work-intent.v1` 的工作方式与 inline 交付。引用、回答视图及 SSE 使用既有合同。

逐单输入每个订单占一行，金额为人民币元。可用表头为 `sale_date`（销售日期）、`order_id`（订单号）、`sales_amount_cny`（人民币销售额（元））、`customer_sales_region`（客户所属销售区域）与 `customer_id`（客户编号）。区域汇总使用 `sales_month`（销售月份）替换销售日期，每月每个客户区域一行。历史归属由提供方随期间记录提供。附件只代表文件内可见记录。经营分析对文件本身的完整解析和企业实际数据的完整覆盖分开表述。

Analysis 在已准入行上重新核算 `sales.focused.v1` 或 `sales.investigation.v1`，以版本、引用集合和计算结果绑定经核验陈述。Delivery 仅展示与该计算结果、引用一致的正文。缺少必需字段、重复计数、比较期或证据预算不足时交付限制说明。拒绝访问在取数前结束。

### 单附件的客户变化比较

对明确要求比较销售额同比或环比客户影响的问句，路由在同一 `attachment-sales-question.v1` 中封存可选布尔字段 `customer_impact`，为真时沿用调查模式和原附件授权。缺省为假，序列化省略，旧计划沿用原有方法。只选附件不限定地区。明确限定客户所属销售区域时先筛选该区域，不能用发货地替代。无区域限制时按客户合并同一期间的订单，不按某一个区域的变化筛选客户。标准报表、普通附件问答和非销售问题沿用既有入口。

比较仅覆盖已准入的单份逐单 CSV。两期客户集合一致且编号完整时，逐客户计算本期销售额减基期销售额。列出变化绝对值最大的客户及带方向的变化额。整体净变化非零且同方向贡献最大者不同，单独列出后者。并列时保留全部同值客户，受原有输出预算约束。整体持平仍可列出相互抵消的变化。两期客户不同或缺少客户明细时，只交付能核实的合计及限制，不将缺行补零，不判断流失原因。这是隔离验证使用的双口径呈现，正式排名口径待负责人核定。

字段只在服务端计划中使用，沿用原有核验、引用和 SSE。读写计划的后端须同步更新，旧版严格读取器不能消费含新字段的计划。附件结果复用键包含报表专家开关，旧键不再命中，原历史仍可查看。关闭既有报表专家开关后，新请求使用原附件路径，不跨开关复用结果。回退代码前须先处理含新字段的在途运行，保留其计划、批准范围和历史记录。
