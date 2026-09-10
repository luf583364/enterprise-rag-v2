# ADR：统一受治理报表 v1

## 状态

`ACCEPTED — Owner 于 2026-09-08 接受`。

Owner 已确认本文“产品语义与阶段边界”中的业务决定，并于 2026-09-08 明确接受本 ADR，授权进入
合同与后续分阶段实现。接受 ADR 不等于批准切流；每个 phase gate 和最终 cutover 仍由 Owner 决定。

本次 ADR 接受动作本身不新增数据库表、API、定时任务、Feature Flag 或运行时接线；现网行为不变。

## 背景

当前报表能力分为两条不等价路径：

1. 普通 `/api/chat` 的固定 `sales_monthly_v1` 专用协调路径复用现有五层组件，分别处理三个
   指标后冻结 `ReportSnapshotV3`，并从同一 `ReportRenderModel` 交付 HTML/PDF/XLSX/CSV；
2. `/api/reports/generate` 支持日、周、月、季度、半年、年度，但直接调用旧
   `ReportService`，不属于当前五层报表生成权威链。

当前 `ReportSnapshotV3.reporting_period.period_type` 固定为 `month`。若直接放宽 V3，会让旧
消费者在相同 schema 名下收到新语义，形成静默合同变更。当前系统也没有通用的自然语言报表请求
解析、日报/周报五层执行、周期计划、数据就绪等待、收件人交付或站内通知。

现有五层架构和报表基础已经足够承载目标能力，但当前还没有统一的“报告级五层运行”。第一阶段要把
固定月报专用协调收敛到统一报告请求及一次完整的 Evidence/Analysis/Delivery 闭包。缺口应通过版本化
合同和既有扩展点补齐，不需要新的报表 executor、查询引擎、Citation 映射、会话记忆或模板引擎。

## 产品语义与阶段边界

### 第一阶段：按需销售报表

- 支持销售日报、周报、月报，以及把当前或指定历史分析结果整理为临时报表。
- 标准销售报表固定使用已批准的销售订单数、销售总额、实际应付金额三个核心指标。
- 日报包含上日比较和近七日趋势；周报包含上周比较和逐日趋势；月报包含上月比较、近十二月趋势，
  同比仅在有同口径合格证据时出现。
- 未给日期时使用上一个完整周期；“本日/本周/本月”表示截至当前时点，并从上一自然周期起点映射相同本地墙钟进度；若上一周期过短或对应本地时刻因 DST 不存在/歧义，则返回 `REPORT_CURRENT_TO_DATE_COMPARISON_UNAVAILABLE`，不得平移或扩大窗口
  比较；明确日期使用对应的精确周期。
- 完整、明确的请求直接执行；缺少阻断槽位时只询问最少必要信息。
- 首次生成冻结 Snapshot 与 HTML；PDF/XLSX/CSV 按需生成。新能力不提供 Markdown。

### 第二阶段：周期计划与站内交付

- 只有已发布、版本固定的标准报表定义可以定时执行；临时报表不能直接定时。
- 周期计划归组织所有，必须有一个责任 Owner。每次运行重新校验 Owner 状态、能力和数据范围；
  权限丢失时暂停计划，不执行数据访问。
- V1 计划范围只允许数据源、组织和部门。客户、产品、区域不进入首版计划合同。
- 首次启用前必须预览确认；修改产生不可变 revision；模板升级必须显式执行。
- 按计划时点运行，在配置的截止时间内等待受治理的数据就绪信号并有限重试。超时记录 delayed 或
  failed，并向 Owner/有权计划管理人发送独立运行状态通知；没有生成报表时不创建 ReportDelivery。
- 服务中断后最多自动补跑最近一个缺失周期，更早周期由有权限人员手动发起。
- 首个渠道是站内通知。生成、送达、打开分别记录；不要求阅读回执。

### 第三、四阶段

- 第三阶段用相同合同增加独立物流日报、周报、月报，首批指标为已批准的实际出库吨数和物流运单数。
- 销售物流联合报表、邮件和飞书属于第四阶段，必须另写 ADR。联合口径、跨源 as-of、冲突处理、
  外部收件人和凭据边界未批准前不得实现。

## 决策

### 1. 只使用一条五层主链

按需标准报表的权威流为：

```text
ChatRequest
  -> QueryEnvelopeV1/V2
  -> RoutePlanV1/V2 + ReportRequestPlanV1 sidecar
  -> existing ExecutionPlan / PlanExecutor
  -> ToolResultEnvelope
  -> GovernedEvidenceBundle + SufficiencyDecision
  -> AnalysisOutputEnvelope (VerifiedAnalysisSnapshot + Citation closure)
  -> DeliveryPlan / AnswerView
  -> ReportSnapshotV4
  -> DeliveryView / HTML / PDF / XLSX / CSV
```

临时报表绑定 Query Routing 已选择的一个精确 `AnalysisOutputEnvelope` artifact ref，并验证它递归
引用的 `VerifiedAnalysisSnapshot`、Citation catalog、Directive、Route/Request、ScopeGrant 及 hash
闭包。已经核验的分析不再次进入 Analysis；它在完整性与读取授权通过后直接进入 Delivery。它不能以
“整理成报告”为由重新查询、重新计算、改写 Claim 或扩展 ScopeGrant。

定时报表的权威流为：

```text
ReportScheduleRevision
  -> schedule coordinator
       (clock + lease + authorization-service call + readiness + bounded retry)
  -> deterministic server-owned scheduled request
  -> Query Routing structural/scope validation (no memory read, no NLU)
  -> the same five-layer chain
```

周期协调器是控制面触发器，不是第二个报表运行时。它只能负责时钟、租约、幂等运行记录、调用授权
服务重新取得受 Owner/组织范围约束的服务端请求上下文、数据就绪等待和提交请求；不得自行填写或
伪造 actor/ScopeGrant，不得读取会话记忆或执行语义理解，也不得执行 SQL、调用分析工具、组装
Evidence、生成 Claim、渲染报表或构造通知正文。实际请求内 DAG 继续由现有 `PlanExecutor` 调度。

### 2. 层级所有权与唯一扩展点

| 边界 | 所有权 | 本能力使用的扩展点 | 禁止行为 |
|---|---|---|---|
| Query Routing | 解析标准/临时类型、报表范围、周期、时区和最小澄清；选择精确历史分析闭包 | 既有 `delivery.report_request` Goal；新增服务端 `ReportRequestPlanV1` 相邻派生物 | 查库、选物理表、扩大授权、生成执行节点 |
| Execution | 把标准报表配置编译为现有指标、比较及趋势数据 DAG；执行预算、超时、重试和取消 | 既有 `descriptive_analytics` 数据能力与 `PlanExecutor` | 执行 `report_generate`、冻结报表、写最终叙事、生成 Citation、另建 Report Executor |
| Evidence | 规范化指标、保持来源与版本、检测冲突、核验核心/可选覆盖率 | 既有 Governed Evidence 与 Sufficiency 合同的版本化扩展 | 直接调用工具、扩大范围、写管理结论 |
| Analysis | 在已批准 Evidence 上计算比较并核验 Claim；区分事实、计算、推断、建议和限制 | 既有 Verified Analysis 合同的版本化扩展 | 查库、重取证据、决定版式或传输 |
| Delivery | 冻结 V4、组织阅读顺序、生成安全视图并调用同一 RenderModel 的四格式 renderer | 既有 Delivery plan/view、Report Store、renderer 和 export artifact | 重算指标、改变 Claim/Citation、访问数据源 |
| Frontend | 渲染服务端 DTO、历史、预览、导出、计划和通知状态 | 既有 report center/Delivery block registry | 从 Markdown 猜结构、重算指标、判定权限 |

Authentication、RBAC、capability allowlist、ScopeGrant、source/entity binding、row/field policy、
read-only enforcement、budget、audit、trace、runtime data profile、release provenance 和 Evidence
verification 仍是不可绕过的控制面。

`report.generate` 是外部 RBAC capability；当前 route policy 中的 `report_generation` 是
`delivery.report_request` 的受控允许项。两者都不是 Execution 中实际生成报表的 Tool。现有拒绝占位
`report_generate` 不得被复活；标准报表的 Execution 只执行数据能力，V4 冻结始终由 Delivery 完成。

### 3. 最小合同策略

| 合同 | 决策 |
|---|---|
| Query envelope | 现有 V1 已能表达 delivery preference；普通 ChatRequest/shared type 只需增加显式偏好并映射到 V1。只有指定历史分析才需要最小 additive QueryEnvelope v2，用于 requested analysis artifact ref；它仍是不可信请求。CSV/HTML 不作为聊天 ingress 偏好，而是 Snapshot 生成后的独立导出动作。 |
| Route plan / scope grant | 普通标准报表可沿 V1；指定历史分析必须发布 additive RoutePlan/ScopeGrant 版本，把 exact analysis artifact ID/schema/hash 纳入授权结果。不得把未授权历史 ID 只放进 report sidecar。 |
| Query-understanding candidate | 增加 `report_kind`、`report_family`、`report_period/period_mode` 和 analysis-reference candidate；候选值始终不可信，必须由确定性 resolver 与服务端 registry 解析。模型不得选择 `report_template`。若该 DTO 已对外发布，必须显式版本化。 |
| `ReportRequestPlanV1` | 新增为 RoutePlan 中一个 `delivery.report_request` Goal 的强绑定 sidecar，只细化标准/临时类型、family、主周期语义和代码权威 profile ref；临时报表引用 ScopeGrant 已授权的一个精确 `AnalysisOutputEnvelope`。它不是第二个顶层 RoutePlan。 |
| `StandardReportDefinitionV1` | 第二阶段再新增。第一阶段销售 profile 可由代码权威 registry 固定，避免为单一已批准模板提前建设管理系统。 |
| Execution/Evidence/Analysis | 必须发布能够表达日粒度、窗口角色（current/comparison/trend）、日/周/月覆盖率、近七日/十二月序列和等时长比较的最小增量合同。不得把趋势序列送入现有 monthly `period_sum`，也不得用完整月 alias 伪装日/周/截至当前期。 |
| `ReportSnapshotV4` | 新增。完整保留 V3 的授权、来源、Evidence/Analysis、模板和哈希闭包，并增加 family、日/周/月、完整/截至当前/精确周期、比较窗口、版本与 supersession。V4 实施同时覆盖 store union、metadata projection、integrity validator、API response union 和 render projection。 |
| Report render/export DTO | 优先复用同一 `ReportRenderModel` 和现有 export artifact；只有客户端必须读取的新字段才增量版本化。 |

`ReportSnapshotV3` 的月度 Literal、hash 和历史授权模型保持不变。V4 是 additive schema；Report Store
按 `schema_version` 分派，新写入不得伪装为 V3，旧行不得批量伪迁移为 V4。

普通 `/api/chat` 当前由 legacy ingress 固定写入 `DeliveryPreference.mode=answer`。Query Routing 必须把
客户端非可信偏好与已验证 Goal 作一次确定性仲裁，并满足以下不变量：

```text
RoutePlan contains delivery.report_request  <=>  delivery_intent.mode = report
```

模型输出不能单独切换 delivery intent。新客户端若发送 report preference，必须同步更新 ChatRequest、
共享类型和兼容测试；没有显式字段时，可由确定性报告 Goal 产生 report intent。HTML/CSV/PDF/XLSX 的
导出选择发生在 Snapshot 之后，不影响 Query Routing 或数据执行范围。

`ReportRequestPlanV1` 必须至少绑定 `request_id`、`trace_id`、`query_envelope` ID/schema/hash、
`route_plan` ID/schema/revision/hash 和唯一 `report_goal_id`。它不得携带 disposition、第二份 Goal DAG、
scope outcome、ScopeGrant 副本、capability/tool、指标、SQL、模板或执行节点。Execution 只能以
`validated RoutePlan + matching ReportRequestPlan sidecar + verified ScopeGrant` 三者共同编译；sidecar
不能单独执行。流程上的真实关系是：

```text
RoutePlan ─┬─ bound ReportRequestPlan sidecar
           └─ verified ScopeGrant
                    -> ExecutionPlan
```

报表澄清只在 Goal Registry 增加一个静态 blocker：`report_scope`。确定性 resolver 先构造受控判别联合：

```text
standard { report_family, main_period, period_mode, report_profile_ref }
ad_hoc   { resolved_analysis_output_ref }
```

resolver 只能把客户端候选解析为服务端目录中存在且结构有效的 requested/resolved ref，不能在授权前
称其为 authorized。联合完整时生成不透明的结构性 `report_scope` slot；不完整时 RoutePlan 返回
clarify。授权服务随后把 exact ID/schema/hash 纳入 ScopeGrant v2；未授权直接 reject，不能伪装为缺槽
澄清。只有 Grant 成功后才物化 sidecar 的 `authorized_analysis_output_ref`。这样标准报表不会要求临时
报表模板槽，临时报表也不会绕过精确 artifact 授权。第一阶段每个标准 profile 都有不可空、可哈希的
代码权威 `report_profile_ref/version`；第二阶段才增加可管理的 published definition。Query Routing
只解析主窗口、`completed/current_to_date/exact` 和 timezone；上期、近七日、近十二月、同比等比较/
趋势窗口由 Execution 按 profile 编译，不进入 report sidecar。

### 4. 标准报表与临时报表

标准报表由一个已发布定义或第一阶段代码权威 profile 决定指标、周期 profile、可选 section、模板
ID/version 和允许范围。自然语言只能选择允许项，不能修改指标公式、状态桶、物理来源或权限。

临时报表必须绑定一个精确的当前或显式选中的历史 `AnalysisOutputEnvelope` ID、schema 和 hash，
并验证其递归 Analysis、Citation、Directive、Request、Scope 闭包。Delivery 只能选择、排序和展示
其中已核验的 Claim、Calculation、Limitation、Evidence 和 Citation；缺少关键引用时拒绝生成。
客户端只能选择服务端返回的当前消息动作或历史分析条目，不能手填、猜测 artifact ID。临时报表经
Owner/有权业务负责人批准并发布为不可变标准定义后，才能进入定时计划。

## 证据充分性与失败语义

各对象拥有自己的状态，Frontend 只显示服务端投影，不自行把一种对象状态猜成另一种：

| 对象 | 权威状态/字段 | 预览、导出、通知与重试语义 |
|---|---|---|
| Analysis | `deliverable / deliverable_with_limitations / not_ready / refused` | 只有前两者可进入 Delivery；`not_ready/refused` 不创建 Snapshot |
| ReportSnapshotV4 | immutable；`quality=complete / limited`，`period_mode` 另记 `completed/current_to_date/exact` | complete/limited 均可预览导出；limited 必须显著展示限制；当前期不是 limited 状态 |
| AnswerView | 复用现有 `ready / partial / refused / failed` | complete/current-to-date 映射 ready，limited 映射 partial；拒绝和失败不伪造 report link |
| ReportRun | `planned / waiting_for_data / running / generated / delayed / failed / cancelled` + snapshot quality | delayed/failed 可按策略重试；只有 generated 且 HTML ready 才投递 |
| ReportSchedule | `draft / active / paused / suspended / archived` | suspended 需权限或定义修复后显式恢复；不能自动扩大 scope |
| ReportDelivery | `queued / delivered / failed / skipped` + `opened_at` | 单个收件人失败或失权只影响该记录；幂等重试不重复通知 |
| ExportArtifact | `queued / running / ready / failed` | 状态持久化；ready 可下载；failed 可重试且不改 Snapshot |

`opened_at` 表示收件人首次通过实时鉴权并打开报表，不是阅读回执。未读数量是站内通知索引的可变
投影，不修改不可变 Delivery 或 Snapshot。

### 可交付

标准销售报表只有在三个核心 KPI、授权、来源/版本、统计窗口和 Citation 对应均闭合时才可交付。

### 带限制交付

仅以下情况可以生成 `limited` 报表：

- 核心 KPI 全部有效；
- 授权、来源、版本、统计窗口和 Citation 全部有效；
- 缺失项只属于可选趋势、可选同比或其他明确标为 optional 的 section；
- Analysis 输出稳定 limitation code 和安全说明；Delivery 在 Chat、HTML 和导出中显著展示。

当前周期截至当前时点属于 `progress` 语义，不等于证据不足；快照必须显示精确截止时点和等时长比较
窗口。

### 必须 fail closed

- Owner/请求人未认证、能力不足、账号失效或 ScopeGrant 不覆盖请求；
- source/entity binding、row/field policy、只读执行、runtime data profile 或 release 不闭合；
- 任一核心 KPI 缺失、冲突、重复放大、单位/时间口径不一致；
- Evidence/Analysis/Citation ref、schema、version 或 hash 不一致；
- 临时报表没有恰好一个经 ScopeGrant 授权的 AnalysisOutput 引用及其完整闭包；
- Renderer 输入与 Snapshot hash/template version 不一致；
- 定时计划未预览确认、Owner 权限丢失、模板未发布或数据就绪超过截止时间。

生成时的 Owner/执行 Scope 失败产生 suspended/refused，且不得查数；核心证据失败不创建 Snapshot。
单个收件人在投递时失权只把该 `ReportDelivery` 标记为 `skipped`，并记录稳定
`recipient_access_denied` reason code；不影响合法 Snapshot、其他收件人或后续导出。打开时再次失权
则拒绝该次读取，不改历史 delivered 状态。

失败返回所属对象的 typed 状态。禁止静默回退到不同数据画像、旧 SQLite 结果、旧
`/api/reports/generate` 或无治理模板。

导出或通知失败只更新 effect/artifact 记录，不改写已经合法冻结的 ReportSnapshot 或 AnswerView 事实
状态；它们分别记录失败和可重试状态，不能声称交付成功。

## 幂等、版本与更正

标准按需请求的执行身份至少包含：规范 `ReportRequestPlan` hash、统计与比较窗口、授权 ScopeGrant
ref/revision、report definition/profile revision、source binding、runtime data profile、release、上游
Verified Analysis refs/hashes 和 template version。定时运行还包含 schedule revision 与 nominal period。

- 上述输入及 `data_as_of`、authorization revision、source/profile/release refs、上游 artifact hash 和
  template/profile/definition revision 全部相同才复用现有 Snapshot。
- 重试时间、worker ID、通知次数等运行元数据不参与业务内容版本。
- 核心/可选指标、已核验结论、limitations、确定性展示内容或任何权威 provenance/as-of 发生变化时
  都写新版本；即使显示数值相同，也不能用旧 Snapshot 冒充新的授权或数据新鲜度。
- 新版本用 `supersedes_report_snapshot_id` 指向上一版本；旧版本和旧导出保持不可变。
- 更正通知只发给原收件人中当前仍有权限者；每次打开继续实时鉴权。

同一个 snapshot + format + renderer/template version 使用现有 export idempotency 语义，避免重复制品。

## 计划、收件人与交付状态

第二阶段的 schedule revision 冻结 Owner、组织、部门、数据源、report definition revision、模板版本、
timezone、locale、currency、运行时间、数据就绪截止时间、有限重试策略、latest-only backfill 和收件人
revision。

生成、交付、打开分属不同记录：

```text
ReportRun.generated_at
ReportDelivery.delivered_at
ReportDelivery.opened_at
```

收件人增删产生新的不可变 delivery/schedule revision，不修改历史 Snapshot 或历史投递。站内通知只含
报表名称、周期、`data_as_of`、状态、重要 limitations 和受控内部链接，不含完整敏感正文。打开链接时
必须重新执行 `report.read` 与资源范围校验。当前历史报表主要使用 creator/admin 兼容访问策略；V4
必须新增实时 actor/organization/source/entity scope revalidation port，不能把历史兼容策略误称为已
具备该能力。

站内通知正文由 Delivery effect projector 从已冻结的安全字段构造；周期协调器只提交 typed run
outcome。每个 recipient + delivery revision 只有一条不可变 Delivery，重复 worker 或重试不得重复
通知。更正通知引用 superseding Snapshot；无权收件人记录 `skipped` 和
`recipient_access_denied`。`delivered_at` 表示成功
写入站内通知箱，`opened_at` 表示首次成功鉴权打开；未读投影和页面刷新可从服务端恢复。

数据等待超时和运行失败使用独立的 run-status notification，只发给 Owner/有权计划管理人，不带报表
链接，也不创建 `ReportDelivery`。报告收件人的 Delivery 只在 generated + canonical HTML ready 后
创建，避免把运行告警误记为报告已交付。

## HTML、导出恢复与报告中心

“Snapshot + HTML 先生成”采用一个确定语义：Delivery 先冻结 V4，再立即创建并持久化 canonical HTML
`ExportArtifact`，绑定 snapshot hash、render-model hash、template/renderer version。ReportRun 只有在
Snapshot 与 HTML artifact 均持久化成功后才进入 generated；HTML 失败可重试，但不得通知 ready。
HTML preview 与 HTML 下载读取同一持久化 artifact；不在每次预览时重新渲染另一份内容。PDF/XLSX/CSV
随后按需从同一冻结 Snapshot/RenderModel 生成。新 V4 不生成 Markdown。

Report Center 的服务端契约必须提供经过授权的 report/snapshot artifact list 与 status 查询，持久化
`queued/running/ready/failed`，支持刷新后恢复、重复请求复用、轮询超时后继续查看和失败重试。重试只
新增/更新 ExportArtifact effect 状态，不修改 Snapshot。

第一阶段 Chat 是标准报表唯一生成入口；Report Center 只能发起预填 Chat 请求，不能调用旧
`/api/reports/generate`。服务端负责筛选和分组，按 family + 精确主周期 + period mode 展示 latest 与
supersession 历史，并提供预览、HTML/PDF/XLSX/CSV、archive/unarchive、limitations、`data_as_of` 和
legacy read-only 标识。标题由 report family/profile 决定，不能硬编码“固定销售月报”。archive 只改
索引/生命周期元数据，不修改 immutable Snapshot payload；purge 受保留策略、权限和审计控制。

Frontend 必须显示 loading、empty、partial、refused、failed、delayed、suspended 和 permission 状态，
但只消费上文状态投影，不自行推断状态转换。

## 审计

至少记录以下安全事件及 `request_id`、`trace_id`、actor、organization、revision/ref、结果和稳定
reason code：

- report request resolved / clarified / refused；
- execution submitted / completed / limited / failed；
- snapshot reused / created / superseded / archived / restored / purged；
- preview / export requested / export ready / download；
- definition publish / retire / template upgrade；
- schedule draft / preview-confirm / activate / edit / pause / suspend / resume / backfill；
- delivery queued / delivered / failed / opened。

审计、日志、SSE 和通知不得包含 SQL、凭据、内部 policy 表达式、原始业务行或未授权字段。

## Feature Flag 与回滚

分阶段使用独立、默认关闭的开关：

- `FF_V2_GOVERNED_STANDARD_REPORTS_V1`：第一阶段新请求解析与 V4 写入；
- `FF_V2_GOVERNED_REPORT_SCHEDULES_V1`：第二阶段计划、运行和站内交付，依赖第一阶段；
- `FF_V2_GOVERNED_LOGISTICS_REPORTS_V1`：第三阶段物流 family，依赖第一阶段和已批准物流 binding；
- `FF_V2_GOVERNED_EXTERNAL_REPORT_DELIVERY_V1`：只保留为第四阶段名称，前三阶段不得接线或启用。

每个实际实现的开关必须同步 `FeatureFlags`、根 `.env`、`.env.example`、
`application.local.yaml`、`application.example.yaml`，示例默认 `false`，并守在真实运行边界。

回滚行为：

1. 关闭第一阶段开关并重启 API 后，不再创建新的 V4；当前固定销售月报 V3 和旧 REST 兼容路径继续
   工作。已生成 V4 保持只读可访问，避免回滚造成数据不可见。
2. 关闭第二阶段开关并重启后，不再领取新计划运行或投递任务；定义、revision、run、delivery 和
   Snapshot 保留可读，未完成状态不伪装为成功。
3. 关闭物流开关后只阻止新物流运行，不影响已授权的历史物流报表读取。
4. 任何开关均不得绕过鉴权、授权范围、只读执行、Evidence verification、审计或 Citation 单一来源。

旧 `/api/reports/generate` 在切流前保留为 compatibility-only。删除旧写路径、旧 schema、rollback
script 或历史数据需要独立迁移计划和 Owner cutover 批准。

## 备选方案

### 扩展旧 `/api/reports/generate`

拒绝。它会继续形成与五层主链并列的报表生成权威，并让定时计划绕过 Evidence/Analysis。

### 原地放宽 `ReportSnapshotV3`

拒绝。V3 明确固定 `month`；同名加入 day/week/current-to-date 是静默合同变更。

### 为报表新增独立 executor、请求内 DAG scheduler 或 renderer

拒绝。现有 `PlanExecutor` 已拥有请求内 DAG 调度，四格式 renderer 也已存在。当前没有周期 scheduler；
第二阶段只新增持久化的周期触发、lease 和 run coordinator，不复制 `PlanExecutor`。四格式继续消费
同一个 `ReportRenderModel`。

### 第一阶段同时建设模板管理与通用报表设计器

拒绝。第一阶段只有一个已批准销售 family，代码权威 registry 足够。不可变模板发布与管理 API 在
第二阶段定时需求出现时实现。

## 后果

正面结果：自然语言、按需、定时和后续物流共享一条可审计主链；V3 与旧报表保持兼容；报表冻结后
导出和通知不会重新访问数据；定时控制面不能扩大权限。

代价：需要 V4 additive contract 和后续计划持久化；第一阶段不会交付模板设计器、外部渠道、联合
报表、客户/产品/区域计划范围、季度/半年/年度新主链支持。

## 实施与验收门禁

实现保留在短期 `batch/governed-reporting-v1` 分支。每个 task/phase 只运行受影响的 contract、unit、
integration、evaluation、真实数据对账和代表性视觉/导出检查；第一至第三阶段及 Owner 已批准修正全部
完成后，统一运行一次仓库全量 `pytest`、Vitest、production build、lint/format、全部相关 evaluation、
真实数据对账和四格式一致性。全量未绿不得合并到 `main` 或 cutover。若执行期间把中间阶段拆成可独立
合并的 PR，则该 PR 仍须遵守 `AGENTS.md` 的全量合并门禁，不能用本测试节奏降低主干要求。

1. Owner 接受本 ADR 后，先发布并测试最小 `ReportRequestPlanV1` 与 `ReportSnapshotV4` 合同。
2. 第一阶段只实现按需销售日/周/月和精确分析转报；默认关闭并保留 V3 rollback。
3. 各阶段只运行受影响的合同、模块、评估、真实数据对账、隔离、失败/回滚和代表性视觉/导出检查；
   Owner 据此决定是否进入下一阶段。
4. 第二阶段才新增 definition/schedule/run/delivery 持久化、能力和站内 UI，并单独过定向门禁。
5. 第三阶段在物流字段映射、单位、状态集合和 source binding 经 Owner 复核后接入。
6. 第一至第三阶段及已批准修正全部完成后，统一运行一次全量后端、前端、构建、lint、评估和四格式
   一致性测试，Owner 再决定最终合并和 cutover。
7. 第四阶段必须先有新的联合口径与外部传输 ADR，并在其独立计划最终完成时采用同样的一次性全量门禁。

本 ADR 的接受不授权数据库 schema 变更、生产流量切换、外部发送或删除旧路径。

## 2026-09-09 实现修正：复合报表总预算

真实 LF 月报验收暴露坏例 `GR-20260909-COMPOSITE-DEADLINE`：30 个互不依赖的数据节点
被编译成只有 15,000ms 总期限的计划，两次在 Evidence 前以 `TOOL_TIMEOUT` 终止。
代表性单查询分别约 4.115s、3.900s，均低于自身 15 秒限制；Source/Profile/DQ 与 schema
preflight 验证正常。完整证据见
[物流验收诊断](../reports/governed-standard-logistics-real-2025-12-01/execution-timeout-diagnostic.json)。

这是 Execution 编译器将单查询超时误用于复合请求总预算的问题。修正使用现有合同：

- 每条 Query Catalog 查询的 `timeout_ms=15_000`、只读、行数与字节限制保持不变。
- 标准报表总预算为 `min(sum(source_plan.max_elapsed_ms), 120_000)`，使用
  `AgentExecutionBudget` 已有总上限的同源常量；`max_calls` 仍等于计划节点数。
- 预算策略及实际总预算纳入计划身份 hash。单查询限制与总期限是两个独立限制，均须执行。
- 总预算不是串行执行命令；仍由同一 PlanExecutor 按 DAG 调度。排队时间计入总预算，
  到期仍取消整批、拒绝继续 Evidence/Analysis/Delivery，不返回部分成功报表。
- 仅修正现有标准报表扩展点的预算合成，销售和物流共用。没有新 capability、层合同字段、
  数据范围、Oracle 并发配置或 feature flag；旧 V3 路径保持原预算。

该修正必须通过编译器与真实执行器的预算/取消测试、真实销售和物流代表性月报四格式复验，
随后以修正后的源代码完成最终后端全量。已通过的修正前全量保留为历史证据，不替代新门禁。
现有 `FF_V2_GOVERNED_STANDARD_REPORTS_V1=false` 可回到旧兼容路径；上线仍受 Owner 门禁约束。

## 2026-09-09 实现修正：标准报表业务展示

真实月报的四格式复验发现 Delivery 展示坏例 `GR-20260909-REPORT-PRESENTATION`：
管理摘要铺陈内部 Claim 表达式，数据表缺少期间列，HTML 模板静默截断部分冻结表。
这些是既有 Delivery 扩展点的投影/排版缺陷，不改变 Analysis 或 Evidence 合同。

- 标准销售与物流摘要只连接冻结 KPI 的标签、展示值和单位；业务正文不展示机器式 Claim。
  原始 Narrative 文本、Claim hash 与引用完整保留在 V4/RenderModel；ad hoc 仍展示原文。
- 表格期间来自已验证单元格的起止日期；同行期间缺失或冲突时拒绝生成，按实际日期排序。
  标题采用确定性显示映射。指标值、单位和证据不重算、不替换。
- HTML/PDF 必须呈现选入快照的全部业务表，分页面承载；不能用静默截断代替降级说明。
  标准 12 期趋势表单独安排，结构页按最多两表、16 行预算分页；真实验收同时核对 HTML
  逻辑页数与 PDF 物理页数，防止长表溢页导致页码失真。该行数预算不是任意宽表/长表的排版保证。
- V3/V4 复用既有中文限制说明；币种未确认、未知策略过滤/脱敏数量保留原 limitation，在业务面显示中文；没有核验变化值/变化率时
  明示缺失，不据已有本期/上期值自行计算。
- renderer 升至 `report-renderer-2.4.1`，销售模板 `2.6.1`、物流模板 `1.0.1`。
  旧 V4 恢复读取其原冻结 presentation，不重建事实；新渲染使用新的 render input hash。

修正须通过聚焦兼容/四格式测试、真实产物复验与最终全量。没有新增 capability、数据范围、
权限或 feature flag；不授权正式物流启用、收件人放量或 cutover。

## Owner acceptance

请 Owner 明确确认以下内容后将状态改为 `ACCEPTED`：

1. 接受 `ReportRequestPlanV1` 作为 RoutePlan 的强绑定 Goal sidecar，而不是新的顶层编排链，并接受
   `delivery.report_request <=> delivery_intent.mode=report` 不变量。
2. 接受为了“指定历史分析转报”发布最小 additive QueryEnvelope/RoutePlan/ScopeGrant 版本；历史
   Analysis artifact 必须先进入授权闭包，不能只由客户端或 sidecar 指定。
3. 接受 `ReportSnapshotV4` 为 additive schema，V3 保持月度只读兼容，不原地放宽。
4. 接受定时协调器只做租约、权限服务调用、数据就绪等待和提交，且不读会话记忆、不做 NLU；实际
   执行仍进入同一五层主链。
5. 接受核心证据 fail closed、可选 section 才允许 limited，以及当前周期的等时长比较语义。
6. 接受 provenance/as-of 参与版本判定、站内最小通知、打开时重新鉴权和分阶段回滚。
7. 接受第一阶段不建设模板管理系统；模板发布/计划/收件人在第二阶段实现。

## 参考

- [五层运行时与独立 Delivery 边界](2026-07-26-five-layer-runtime-delivery-boundary-v1.md)
- [销售物流分析五层主链](2026-08-21-sales-logistics-analytics-five-layer-primary-v1.md)
- [ReportSnapshot V3 合同](../api/report_snapshot_v3.md)
- [QueryEnvelope v1](../api/query_envelope_v1.md)
- [RoutePlan v1](../api/route_plan_v1.md)
- [系统运行机制操作手册](../architecture/system_operating_guide.md)
- [实施计划](../plans/2026-09-08-unified-governed-reporting.md)
