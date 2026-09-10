# ADR：DA-7B 受治理物流月度事实接入唯一五层主链（提案）

## 状态

**Proposed — 仅正式 `EP_EXPRESSORDER` 扩展及其切流仍等待 Owner 明确接受；当前 LF 验收切片不在该待审范围内。**

本提案是已接受的[销售物流分析五层主链 ADR](./2026-08-21-sales-logistics-analytics-five-layer-primary-v1.md)的 DA-7B 增量决策，不替代其中的边界、安全控制或 Owner phase gate。本文原始正文记录 2026-08-21 对正式 `EP_EXPRESSORDER` 扩展的提案；Owner 后续通过 `DA-LF-2024-2025-2026-08-24` 单独批准了 `EXPUSER.LF_CESHI` 验收切片。该 LF 决策不批准正式 EP 扩展，也不批准真实报表流量切换。

> **历史范围说明（2026-09-09）：** 下文 2026-08-21 原始章节中的 EP Profile 候选、
> `1900-01-01` 待分类和“实现前 Owner review gate”只约束正式 `EP_EXPRESSORDER` 扩展。
> 当前 LF 报表实现与 2026-09-08 对账应按
> [`sales_logistics_business_semantics_p0.md` §1.1](../analytics/sales_logistics_business_semantics_p0.md)
> 判断：LF 源、状态、有效且非 1900 的出库日期、单位及 exact Profile/Binding/DQ 已获批准。
> 仍未批准的是正式 EP 扩展、物流报表 rollout 和最终 cutover。

## 背景与当前状态

Owner 已在 [`DA-P0-2026-08-21`](../analytics/sales_logistics_business_semantics_p0.md) 批准以下唯一物流事实切片：

- metric：`delivery_quantity_total@v1`；
- grain：`logistics_shipment`；
- dedupe key：`source_shipment_id = EP_EXPRESSORDER.EXPRESSORDERID`；
- value：`TRANSPORTTONNE`，单位 `tonne`；
- status/time：状态 `6/7/8`、`LEAVEOUTDATE IS NOT NULL`，按 `shipment_leave_out_period` 归期；
- dimension：`shipment_leave_out_month@v1`；
- 禁止 join `OR_ORDER`、禁止解析 `ORDERNUMS`、禁止复制吨数到订单或商品、禁止使用 `DELIVERYTIME`、`EXPFREIGHT`、司机或车辆关系；
- 禁止履约率、未履约量、销售—配送差异和任何 `SALE_COUNT`/`TRANSPORT_TONNE` 比较或换算。

DA-7A 当前已存在：

- `analytics.logistics_shipment.monthly_outbound.v1` 的固定参数化 Oracle 模板；
- `delivery_quantity_total` 与 `shipment_leave_out_month` 的注册表定义；
- aggregate-only 的 Oracle Profile 查询与发布工具；
- shipment-grain Data Quality Gate。

但是运行时仍是 **CURRENT=未接入、disabled**。现有主链实现是第一销售切片的专用实现：

1. `AnalysisDirectiveService.build_v2` 固定生成 `sales_order`、六个销售指标、`sales_month` 和销售状态策略；
2. `GovernedMonthlySalesExecutionInputV1`、ExecutionPlan compiler 和 Tool 固定销售 Query ID、六指标结果 schema、销售状态及销售逻辑字段；
3. `AgentRunStateV3.execution_input_ref` 只接受 `governed-monthly-sales-execution-input.v1`；
4. V3 artifact codec 的 Execution input model 只接受 `GovernedMonthlySalesExecutionInputV1`；
5. Evidence、Analysis、Delivery coordinator 固定六指标、`sales_month`、销售标题和销售列标签；
6. `FF_V2_SALES_LOGISTICS_ANALYTICS_V1` 目前没有 Container/Chat 的真实行为边界；本地 `.env=true` 不等于能力已启用。

`GovernedAnalyticsQuerySpecV1`、`ExecutionControlContextV2`、`ExecutionResultBatchV2`、`ToolResultEnvelopeV2`、`analytics_data_view.v1`、Evidence V2、AnalysisInput V2、Verified Analysis V3、AnalysisOutput V2、AnswerView V2 和 ReportSnapshot V2 的基础形状可以承载物流事实；阻断主要来自专用编译器、State/codec 的 schema literal 和销售专用投影器。

## 功能要求

1. 从已授权的 `RoutePlanV1 + AnalysisDirectiveV2` 确定性选择物流月度事实模板；没有明确、授权的 `logistics_shipment` subject 或完整月度范围时必须 clarify/refuse。
2. 复用同一个 `CurrentFiveLayerRuntime`、同一个 `PlanExecutor`、同一个 Oracle 只读执行边界和同一组五层节点；不得新建物流编排器或第二条业务分析管线。
3. 只执行 DA-7A Query Catalog 中的固定 query ID/version，并绑定精确 DataProfile、SourceBinding、ScopeGrant、row/field policy、DQ gate 和 RuntimeLineage refs。
4. ToolResult 只输出 provider-neutral `analytics_data_view.v1`：一个 `shipment_leave_out_month` 坐标、一个 `delivery_quantity_total` Decimal observation、单位 `tonne`、shipment grain 和 exact provenance。
5. Evidence 逐月生成事实 Evidence 和 citation，验证 metric/version/grain/dedupe/status/time/unit/profile closure；不生成订单级或商品级下推证据。
6. Analysis 只生成事实表，不生成 calculation、comparison、contribution、TopN、价格—数量拆解、履约率或跨单位 claim。
7. Delivery 首批只生成确定性事实表、limitations 和 citations；物流图表首批关闭。ReportSnapshot 只冻结既有 AnswerView，不重查、不重算。
8. 新路径失败时 fail closed；不得 fallback 到销售 profile、`LF_CESHI`、SQLite 或 Legacy BusinessService。

## 非功能与治理约束

### 安全与数据控制

- ScopeGrant、RBAC、capability/source/entity allowlist、row/field policy、Oracle read-only、timeout、row/byte budget、cancel、audit、trace 和 Evidence verification 始终执行，feature flag 不得绕过。
- Oracle 结果不得暴露 `EXPRESSORDERID`、`ORDERNUMS`、`SenderCompany`、司机、车辆、电话、地址或其他明细字段；只允许月度聚合值。
- 全部数值使用 `Decimal`，禁止 float 中转；NULL 保持缺失状态，禁止填 0。
- 每个 layer transition 保持相同 `request_id`、`trace_id`、actor/workspace、ScopeGrant、RuntimeLineage、DataProfile ref 和 source binding version。

### 确定性、性能与可靠性

- 单请求仍为一个 single-node ExecutionPlan，`max_calls=1`；Query Catalog 保持 `timeout_ms=15_000`、`row_limit=120`、`byte_budget=1_048_576` 或更窄值。
- 时间参数只允许完整自然月的半开区间，且不能超过精确 DataProfile `data_as_of`。
- 同一 metric/month 只能有一个 observation；重试必须保持或收窄 scope、profile、query version 和预算。
- 无新增网络服务、数据库、队列或 provider；运维新增项仅限一个版本化 State/input contract、现有 artifact codec 注册和现有 flag 边界。
- 旧销售路径的输出 hash、标签、limitation、disabled rollback 和测试必须保持兼容。

## 唯一主链与最小泛化点

```text
Query Routing
  AnalysisDirectiveV2（由已授权 subject 选择 sales 或 logistics 模板）
        |
        v
Execution
  GovernedAnalyticsExecutionInputV2 -> 现有 ExecutionPlan/PlanExecutor
  -> 固定 Query Catalog -> Oracle read-only -> ToolResultEnvelopeV2
        |
        v
Evidence
  同一个 governed analytics Evidence coordinator
        |
        v
Analysis
  同一个 facts-only verified view builder（本切片禁 calculation/comparison）
        |
        v
Delivery
  同一个 table/limitations/citations projector -> AnswerViewV2/ReportSnapshotV2
```

销售和物流只能作为被现有层消费的**受治理语义模板**存在，不得各自拥有 runtime、scheduler、resolver、state machine、Evidence admission、claim verifier、citation mapper 或 Delivery pipeline。

## 决策提案

### 1. Routing：保留 Directive V2 形状，泛化确定性模板选择

`AnalysisDirectiveV2` 已能表达 metric、dimension、time role、status policy 和 subject，不发布 V3。将 `AnalysisDirectiveService.build_v2` 从单一销售常量改为 server-owned 的小型确定性模板表，key 至少包含：

```text
(goal_type, authorized_subject_ref, requested_metric_family)
```

物流模板只能在 RoutePlan 的授权结果明确解析为 `logistics_shipment` 且请求是月度配送量时选择。不得靠物理字段名、自由文本模糊匹配、模型输出或默认优先级把普通 descriptive query 路由为物流。若现有 RoutePlan 没有足够的确定性 subject slot，先返回 clarification；不得扩展 RoutePlan v1 或从 Execution 回读 query text 猜测。

### 2. Execution input 与 State：发布增量版本，不静默拓宽 V3

推荐发布 `GovernedAnalyticsExecutionInputV2`，把现有销售 input 中已经通用的闭包提取为一个类型：

- AnalysisDirectiveV2；
- GovernedAnalyticsQuerySpecV1；
- parameter schemas/bindings；
- 单源 DataProfile、SourceBinding、DQ gate；
- row/field policy 与解析投影；
- AnalyticsSemanticClosureV1；
- RuntimeLineageRefV1；
- timezone。

销售和物流的新运行都编译为这个同一类型；现有销售 V1 input 只保留纯校验 compatibility adapter，不再作为新能力模板。由于 `AgentRunStateV3` 和 codec 已把销售 input schema 写成 literal，禁止在 `agent-run-state.v3` 名称下悄悄接受第二种 schema。应发布 `AgentRunStateV4`，把 `execution_input_ref` 固定为新的通用 input schema；V4 必须复用 `CurrentFiveLayerRuntime` 内部同一 `_dispatch`、同一 lifecycle/reducer 语义和同一节点注册，不得复制 runtime。

State V3 仅用于既有销售 in-flight/rollback compatibility；V3→V4 adapter 只能投影已完整验证的销售闭包，不查询数据、不升级业务语义、不用于物流。

### 3. Execution compiler、Tool 与 payload

把 sales compiler 中真正通用的 month-boundary、parameter binding、QuerySpec、policy/control binding 和 row-to-observation 逻辑提取为受 Query Catalog/semantic registry 驱动的纯函数。切片差异仅来自已发布 registry/catalog refs，不引入 provider 插件框架。

物流扩展必须：

- 使用 `analytics.logistics_shipment.monthly_outbound.v1`；
- result schema 显式发布为 `analytics-data-view.p0-monthly-logistics.v1`，并加入 `ToolResultEnvelopeV2` 的支持集合；
- 校验唯一字段集合 `("period_month", "delivery_quantity_total")`；
- 把 `period_month` 映射为 `shipment_leave_out_month@v1`；
- 把值映射为 `delivery_quantity_total@v1`、`logistics_shipment`、`source_shipment_id`、`tonne`、`shipment_leave_out_period@v1` 和 `actual_outbound_delivery_validity@v1`；
- 不复制或修改 Catalog SQL，不接收客户端 SQL、列名或自由参数。

### 4. Evidence：一个通用 coordinator，按 QuerySpec 闭包校验

将销售 Evidence pipeline 泛化为 `build_governed_analytics_evidence_pipeline`，由 QuerySpec/Directive 的 exact metric/dimension 集合计算 requirement coverage。不得复制 `build_governed_logistics_evidence_pipeline`。

物流规则为：每个请求月必须恰有一个 observation；citation source label 使用规范 logistics analytics label；`tonne` 必须 confirmed；任何额外 metric/dimension、缺月、重复月、错误 grain/dedupe/time/status/unit 或不匹配的 profile/provenance 都 fail closed。首批 Evidence decision 允许基于缺失/partial period 进入 limited，但不得请求销售数据作为 bounded delta。

### 5. Analysis：复用验证器，泛化事实视图生成

保留现有 `AnalysisCandidateSetV2 -> verifier -> VerifiedAnalysisSnapshotV3 -> AnalysisOutputEnvelopeV2`。把 `_build_monthly_sales_view` 泛化为由 Directive/Evidence 驱动的 monthly facts view builder，并保留销售的 golden regression。

物流输出必须满足：

- columns 顺序固定为 `shipment_leave_out_month`、`delivery_quantity_total`；
- 一月一行；值逐项等于 verified Evidence；
- `source_calculation_ids=()`、`source_matrix_ref=None`；
- 不生成跨月涨跌、不与任何销售指标同表计算、不进行单位换算；
- missing observation 只能显示受限/缺失，不填 0。

### 6. Delivery 与 Report：泛化标签解析，不复制 coordinator

把销售专用 title/column label resolver 改为 semantic ID → canonical label key 的确定性解析器，同时保持销售 key 原样。物流首批只投影 table、limitations、citations；Chart block 明确不生成。AnswerViewV2 与 ReportSnapshotV2 形状不变。

DA-8 的 Report renderer/header 决策尚未接受时，允许冻结 ReportSnapshotV2，但不得声称 HTML/PDF/XLSX/CSV 已可交付，也不得自行补 report period 或 creator role。

### 7. Artifact codec：注册通用 input，不复制整套 registry

把 `governed_sales_artifact_codecs()` 重命名/迁移为唯一 `governed_analytics_artifact_codecs()`。除 Execution input 外，其余 codec 继续复用现有 schema 和 stage allowlist。新 registry 只注册一次通用 V2 input codec；不得建立 sales/logistics 两份 resolver 或两套 artifact kind 常量。

## 精确 Profile/DQ 候选与发布门禁

2026-08-21 的真实 Oracle aggregate-only probe 生成了以下 exact refs：

```text
DataProfile
  artifact_id: profile:ep-logistics-observed-20260821
  artifact_schema_version: single-source-data-profile.v1
  revision: 3
  artifact_hash: d9eaae3b04774dc256124f631956d5dc63fdfb7280206637a188c67749a88a6a
  profile_version: ep-logistics-observed.2026-08-21.3
  source_binding_version: ep-expressorder-logistics-shipment.v1
  data_as_of: 2026-06-25T11:36:37+08:00

DataQualityGate
  artifact_id: data-quality-gate:ep-logistics-observed-20260821
  artifact_schema_version: sales-logistics-data-quality-gate.v1
  revision: 1
  artifact_hash: 95e22c024ef41a9011b0aec6f7147859ab0e059df30922156502839f4daa940b
  data_profile_ref: 上述 exact DataProfile ref
```

这些文件当前位于本地 probe artifact root，不等于已进入正式运行 registry。接线前必须把 owner-reviewed 的 exact revision 发布到权威 registry，并以 ID+schema+revision+hash 加载；禁止 active/latest/system-date fallback。

该 Profile 同时观测到 `shipment_leave_out_period` 最小值为 `1900-01-01`。Owner 当前只批准“状态 6/7/8 且 `LEAVE_OUT_DATE` 非空”的实际出库条件，尚未批准 `1900-01-01` 是应排除的哨兵值，还是可保留的真实业务日期。当前 gate 能证明 `source_shipment_id` 唯一非空、吨数完整且非负，但不能替 Owner 作出日期分类。因此 Owner 接受本 ADR 前必须选择并发布以下之一：

1. 若确认它是哨兵：发布新的版本化 time-quality policy/profile/gate，明确排除规则和 exact ref；或
2. 若暂不分类：仅批准一个不与该未分类日期范围相交的受控时间窗口，并让 Routing/Execution 以版本化 policy 拒绝其他窗口；或
3. 若确认它是真实业务日期：明确批准保留语义，并让版本化 policy 记录该决定。

不能把 `1900-01-01` 阈值直接硬编码成无版本业务规则，也不能仅凭请求通常较新就忽略该阻断。

## Feature flag、启用条件与回滚

复用唯一 `FF_V2_SALES_LOGISTICS_ANALYTICS_V1`，不新增 logistics-only 顶层开关。它必须默认 `false`，并同步：

- `apps/api/app/core/config.py`；
- repository-root `.env` 与 `.env.example`；
- `apps/api/config/application.local.yaml` 与 `application.example.yaml`。

真实运行边界应位于现有 Chat/Container 选择主链的位置：

- flag=false：完全保持现有兼容路径、SSE、日志和数据控制；
- flag=true 且全部前置 flags、exact artifacts、Oracle read-only、V4 State/codec/nodes 均就绪：只对确定性命中的 approved sales/logistics slice 进入新链；
- 任一前置条件缺失：安全拒绝该新能力，不跨 profile/legacy fallback；
- rollback：设为 `false` 并重启 API，新请求回到旧路径；已持久化 artifact 保留审计，不删除。

只有配置字段、health 展示或本地 `.env=true` 而没有行为选择，不算启用。

## Failure modes 与安全结果

| Failure mode | 必须结果 |
|---|---|
| Routing 无法确定 sales/logistics subject 或月度范围 | clarify/refuse；不默认 logistics |
| metric/dimension/status/time/unit 版本不匹配 | 边界拒绝；不执行 Oracle |
| exact Profile/DQ/SourceBinding ref 不存在或 hash 不符 | fail closed；不选 latest |
| 时间范围触及未分类哨兵数据 | refuse/limited（按已发布 policy）；不得纳入正式总量 |
| ScopeGrant 过期、授权或 row/field policy 失败 | fail closed |
| Oracle timeout/cancel/provider error | typed timeout/cancel/failure；不返回部分未封存值 |
| 重复月份、额外列、float、负吨数或 provenance 不闭合 | Tool/Evidence 拒绝 |
| 缺月或 NULL 值 | limited/missing；不填 0，不外推 |
| 请求履约率、销售—配送差异、订单/商品分摊 | disabled/refuse；不触发 composite query |
| Delivery/Report 不可表达或 renderer 尚未批准 | 保存已验证 artifact，显式 degraded/not-deliverable |

## 运维复杂度

新增运维面被限制为：一个通用 Execution input schema、一个 State 新版本、一个 codec registry 迁移、一个现有 flag 的真实边界和两个 exact artifact refs。不得新增服务、数据库表、队列、定时任务或独立物流 worker。

需要额外监控：

- route template 命中/clarify/refuse 计数；
- exact artifact resolve/hash failure；
- Oracle timeout/cancel/row-budget failure；
- DQ/time-sentinel refusal；
- Evidence limited/refused 原因；
- sales/logistics 分 slice 的 end-to-end latency 与 rollback 命中。

日志不得记录原始 SQL、Oracle detail rows、PII、ScopeGrant 内部策略细节或未脱敏异常。

## 替代方案与权衡

### A. 通用 ExecutionInput V2 + AgentRunState V4（推荐）

优点：显式版本化，State/codec 不静默扩宽；销售物流真正共享同一 runtime/nodes/coordinators；未来安全新增事实切片时不再复制销售类。缺点：需要 V3→V4 compatibility adapter 和更完整的回归门禁；短期有两个 State schema 需要运维识别。

### B. 保持 AgentRunState V3，允许 execution_input_ref 接受多个 schema

拒绝。优点是改动文件少；但会在 `agent-run-state.v3` 下静默改变 literal 合同，破坏 checkpoint/replay 消费者假设并违反铁律 10。

### C. 新建 LogisticsExecutionInput、LogisticsNodes、LogisticsEvidence/Analysis/Delivery coordinator

拒绝。优点是局部实现直观；但会复制 State/codec/五层节点与 citation/Delivery 逻辑，逐步形成第二条业务分析管线，产生 sales/logistics 行为漂移。

### D. 让现有销售类通过 `if logistics` 分支继续增长

拒绝。优点是无需新 schema；但类名、schema literal、hash 和错误语义仍声明 sales，且每层都会出现重复条件，无法证明 provider-neutral closure。

### E. 保持 DA-7A 仅离线 Catalog/Profile，不接 runtime

可作为 Owner 不接受本 ADR 时的安全现状。优点是零线上风险；缺点是用户无法通过五层主链取得物流事实。该方案比不受治理接线更可取。

## 分批实施（Owner 接受后）

### DA-7B1：合同与纯泛化函数

- 发布 `GovernedAnalyticsExecutionInputV2`、AgentRunStateV4、V3→V4 sales-only adapter；
- 发布唯一 analytics codec registry；
- 泛化 Directive template selector、month bounds、QuerySpec/input compiler 和 observation mapper；
- 保持所有 sales golden tests 不变；不接 Oracle、不接 Chat/Container、不启用 flag。

### DA-7B2：物流 Tool、Evidence 与 Analysis/Delivery 投影

- 添加 logistics result schema 和同一个 V2 Tool/PlanExecutor 注册；
- 泛化 Evidence coordinator、facts-only view builder 和 label resolver；
- 生成 table/limitations/citations 与内部 ReportSnapshot；
- 禁止 chart/comparison/cross-unit/cross-grain；仍不切真实流量。

### DA-7B3：真实 artifact registry 与 flag 边界

- 发布 owner-reviewed time-quality policy/profile/gate exact refs；
- 接入现有 Container/Chat 主链选择边界；
- 完成 default-off/local-on/enabled/disabled/rollback/audit/isolation 测试；
- Owner phase gate 通过后才允许本地验证流量，生产 cutover 仍需单独批准。

## 精确文件影响范围

实施预计只允许修改/新增以下现有边界附近文件；若需要越界，必须回到 ADR review：

- Routing：`apps/api/app/application/analysis_directive_service.py` 及其 tests；
- Execution contracts：`apps/api/app/domain/agent_run/artifact_schema_versions.py`、`state_v3.py` 的新版本相邻文件、`governed_analytics_query_spec.py`、`execution_result_v2.py`；
- Execution application：`governed_monthly_sales_execution.py`、`governed_sales_execution_plan.py`、`governed_monthly_sales_tool.py` 的通用替代/adapter，`execution_control_context.py`、`plan_executor.py` 仅做必要注册；
- Artifact/runtime：`governed_sales_artifact_codecs.py`、`governed_sales_five_layer_nodes.py`、`current_five_layer_runtime.py` 的通用迁移，不新增 parallel runtime；
- Evidence/Analysis/Delivery：`governed_sales_evidence_pipeline.py`、`governed_sales_analysis.py`、`governed_sales_delivery.py` 的通用迁移；
- Runtime boundary：`apps/api/app/application/container.py`、现有 Chat ingress、四配置镜像；如 SSE DTO 改变，必须同步铁律 10 的五个文件；
- Docs：本 ADR、API contract docs 与 `system_operating_guide.md`。

## 测试 gate

Owner 接受后的每一批至少运行：

1. Routing/contract：
   - `test_analysis_directive_v1.py`
   - `test_analysis_directive_v2.py`
   - 新的 sales/logistics deterministic template tests（含 ambiguity/clarification）
2. State/codec/runtime：
   - `test_agent_run_state_v3.py` 与新 V4 tests
   - `test_governed_sales_artifact_codecs.py`
   - `test_request_scoped_artifact_resolver_v3.py`
   - `test_five_layer_runtime_v3.py` 与新 V4 compatibility tests
3. Execution/control：
   - `test_governed_analytics_query_spec_v1.py`
   - `test_execution_control_context_v2.py`
   - `test_governed_monthly_sales_execution.py`
   - `test_governed_monthly_sales_tool.py`
   - `test_governed_sales_execution_plan.py`
   - 新 logistics execution/tool/plan tests
4. Evidence/Analysis/Delivery：
   - `test_governed_sales_evidence_pipeline.py`
   - `test_governed_sales_analysis.py`
   - `test_governed_sales_delivery.py`
   - `test_governed_sales_five_layer_nodes.py`
   - 新 logistics facts-only end-to-end tests
5. DA-7A/Profile/DQ：
   - `test_governed_logistics_analytics_catalog_da7a.py`
   - `test_oracle_logistics_profile_query.py`
   - `test_profile_oracle_logistics_quality_gate_publish.py`
   - `test_sales_logistics_data_quality.py`
   - 新 time-sentinel policy/refusal tests
6. Flag/rollback：
   - `test_sales_logistics_analytics_config.py`
   - default-off、local-on、enabled、disabled rollback、missing exact ref、expired grant、Oracle timeout/cancel、cross-profile isolation tests

最终 gate 还必须包含 backend 全量 `pytest`、frontend `vitest`、受影响 evaluation regression、Ruff/format、配置同步和 operating-guide/API docs 检查。若 SSE shape 未变，不应无故修改 SSE 合同；若改变则严格同步五个文件。

## Owner review gate

Owner 必须明确接受以下事项后才能实施 DA-7B1：

1. 接受“通用 ExecutionInput V2 + AgentRunState V4”版本策略；
2. 接受 Routing 只按确定性、已授权 subject/template 选择物流，歧义必须 clarification；
3. 接受首批物流只交付单指标事实表，chart/comparison/cross-unit/cross-grain 全部禁用；
4. 批准 time-sentinel 的版本化处理方案及可运行 exact Profile/DQ refs；
5. 确认复用唯一 `FF_V2_SALES_LOGISTICS_ANALYTICS_V1` 和默认关闭/失败不 fallback；
6. 确认 DA-8 renderer/header 未决时只冻结内部 ReportSnapshot，不宣称导出已完成。

接受本 ADR 仅授权分批实现与本地验证，不等于 phase gate 通过，也不等于真实流量 cutover。

## 不变量验收表

Owner 接受后，代码评审必须逐项给出可复现证据；任一项缺失即视为本批未完成：

| 不变量 | 验收证据 |
|---|---|
| 只有一个五层调度循环 | sales/logistics 端到端测试均经过同一个 `CurrentFiveLayerRuntime` dispatch |
| 只有一个 PlanExecutor | tool invocation trace 使用同一 executor/registry，未出现 logistics scheduler |
| State 合同没有静默扩宽 | 新 schema/version、兼容 adapter 与旧 V3 拒绝物流 input 的负向测试 |
| Artifact resolver 没有分叉 | 单一 codec registry、同一 request/scope/runtime binding 测试 |
| Routing 不猜测 subject | ambiguous query 返回 clarification/refusal，模型输出不能覆盖确定性模板 |
| Oracle 只读且目录所有 | SQL hash、参数名、db slot、timeout、row/byte budget 与取消测试 |
| shipment grain 未放大 | 无 JOIN/ORDERNUMS，按 `source_shipment_id` 去重，extra/duplicate row 拒绝测试 |
| 单位不混合 | 物流 view 只有 tonne；跨销售指标请求被拒绝且无 calculation/matrix |
| Evidence/citation 单一来源 | 每个表格值解析到 exact Evidence ID 和 Evidence-owned citation |
| Delivery 不重算 | AnswerView/ReportSnapshot 值逐项等于 AnalysisOutput，renderer 不查询数据 |
| exact artifact 闭包 | 错 ID/version/revision/hash、latest fallback、cross-profile ref 均 fail closed |
| flag 可真实回滚 | off 不构造新 runtime closure；重启后旧路径、SSE 与日志保持兼容 |

实现评审还必须附上变更文件白名单、精确测试命令、测试结果、flag 当前值、依赖、重启要求和回滚步骤。不能以“接口已预留”“health 可见”或“本地配置为 true”替代运行边界证据。

## 当前只读审计验证

2026-08-21 在未改代码的情况下执行：

```text
pytest -q
  app/tests/test_analysis_directive_v1.py
  app/tests/test_agent_run_state_v3.py
  app/tests/test_governed_sales_artifact_codecs.py
  app/tests/test_governed_logistics_analytics_catalog_da7a.py
  app/tests/test_governed_sales_five_layer_nodes.py
```

结果：`68 passed, 1 skipped`。这证明现有 sales V3/codec/node 与 DA-7A Catalog 当前测试为绿，不证明物流 runtime 已接入。

## 参考

- [五层 runtime 与 Delivery 边界](./2026-07-26-five-layer-runtime-delivery-boundary-v1.md)
- [销售物流分析五层主链 ADR](./2026-08-21-sales-logistics-analytics-five-layer-primary-v1.md)
- [DA P0 业务语义](../analytics/sales_logistics_business_semantics_p0.md)
- [AgentRunState V3 决策](./2026-08-21-governed-analytics-agent-run-state-v3.md)
- [Five-layer runtime V3 adapter](./2026-08-21-five-layer-runtime-v3-adapter.md)
- [系统运行指南](../architecture/system_operating_guide.md)

## 2026-09-08 reconciliation note

This proposal remains **Proposed** and does not authorize runtime cutover. The
unified governed reporting contracts now supersede the older monthly-only and
ReportSnapshot V2 descriptions in this document: standard logistics reports
must enter through `ReportRequestPlanV1`, resolve a versioned report
definition/profile, execute through the shared standard report coordinator,
and freeze `ReportSnapshotV4` before Delivery export.

The first governed logistics report slice is limited to day, week, and month
profiles with exactly two core metrics: `shipment_count` and
`delivery_quantity_total`. It does not authorize sales/logistics joins,
customer/product/cost/region analysis, cross-unit calculations, or a separate
logistics orchestration path.

Report rollout is guarded by the independent
`FF_V2_GOVERNED_LOGISTICS_REPORTS_V1` flag in addition to the existing governed
standard report and governed analytics prerequisites. This independent flag
replaces the shared-flag report rollout wording above; it is default-off and is
currently false in the local runtime mirror. Disabling it returns logistics
report requests to the unsupported/refusal behavior while leaving the existing
analytics capability and sales report path unchanged.

Owner decision `DA-LF-2024-2025-2026-08-24` already fixes this LF slice to
`EXPUSER.LF_CESHI`, shipment grain keyed by `EXPRESS_NUM`, states 6/7/8,
non-null and non-`1900-01-01` `LEAVE_OUT_DATE`, and `TRANSPORT_TONNE` in
tonnes. It also approves the revision-1 LF Profile, Binding, DQ Gate, and
versioned quality-policy closure. `lf_runtime_closure.py` pins those exact refs
and the LF query catalog excludes the invalid date before aggregation; neither
path discovers a latest artifact or falls back to `EP_EXPRESSORDER`, a sales
source, or SQLite. The older EP Profile and sentinel discussion above remains
pending only for a future formal EP extension.

The logistics report flag remains false because logistics report rollout and
final cutover still require the separate Owner gate. Keeping it false is not
evidence that the approved LF source/status/date/unit semantics are pending.

The approved LF mapping was reconciled read-only against Oracle on 2026-09-08 at
`2025-12-01T08:00:00+08:00`. Day, week, and month all matched the governed
pipeline for both current and comparison windows: current shipment counts were
`135`, `1,104`, and `5,437`; current delivery quantities were `3,901.5`,
`32,346.9`, and `157,191.4` tonnes. Comparison counts were `135`, `1,314`, and
`5,730`; comparison quantities were `3,873`, `37,776`, and `166,159.85`
tonnes. The evidence record hash is
`8112f6afd4cf2635647fe11c190bba9710ba08531214c28cd4a30c059cb564ea`, the
profile ref hash is
`e6487bb980e568223602b5bf281f97621aa2728ec8b9b24f5272bcfdb50e4c67`, and
the binding hash is
`9475db28fa2fdaf6a4a6ec8522d3c64955b24aa6e869a2fc3da65f075005481a`.
The exact DQ Gate hash used by the same closure is
`238323bded0d9902800f24c2a5f03c17464efa31d50ae90dd27b2b1370c2ddfa`, and
its versioned quality-policy hash is
`bd1c397440ee9231661c5325397e2b35708df3393bc4b7e43ec0c72b8ee329b6`.
This is reconciliation evidence for the already approved LF slice. It does
not accept the formal EP extension, enable the logistics report flag, or
approve rollout/cutover.
