# ADR: DA-6A 受治理销售期间比较 v1

## Status

**Proposed**

本文档只提出一个待 owner 审批的最小垂直切片。它不授权修改运行合同、启用功能开关、接入真实流量或开始 DA-6 的贡献分析。owner 明确接受本 ADR 之前，`business.comparison` 不得进入当前销售分析 V2/V3 主链。

## Context

当前首切片已经把 `OR_ORDER` 订单头的六个已批准月度指标接入同一条主链：

```text
Query Routing -> Execution -> Evidence -> Analysis -> Delivery
```

首切片的唯一维度是 `sales_month`，六个指标分别是：

- 状态 4/5：`sales_order_count`、`sales_amount_total`、`sales_actual_payable_total`；
- 状态 7 单独统计：`locked_sales_order_count`、`locked_sales_amount_total`、`locked_sales_actual_payable_total`。

现有实现还不能安全承载期间比较：

1. `AnalysisDirectiveService.build_v2` 只接受 `business.descriptive_analysis`，并固定生成 `analysis_kind="descriptive_analysis"`；`AnalysisDirectiveV2` 的通用 comparison 形状要求至少两个 subject，却没有两个明确、受治理的月份窗口。
2. `compile_governed_sales_execution_plan` 固定为单节点、`max_calls=1`、一个时间范围，并明确拒绝非 descriptive goal。把两个不连续月份扩成一个连续大范围会扩大取数范围，不能作为替代。
3. `AnalysisCandidateSetV2`、`verify_analysis_facts_v3` 与 `VerifiedAnalysisSnapshotV3` 当前被显式锁定为 fact-only；后者直接拒绝任何 calculation 或 comparison matrix。
4. 现有 `ComparisonMatrixV3` 没有 metric identity 和 typed period axis，不能无歧义表达“同一指标在两个销售月份的比较”。不得依靠 `matrix_id`、`subject_ref` 字符串约定补足语义。
5. 旧 `domain.analytics.statistical` 中已有百分比变化与占比代码，但它属于旧的结构化分析路径，不带当前 V2/V3 Evidence、ScopeGrant、DataProfile 和版本闭包；只能参考纯算法，不能直接接入或形成第二条分析管线。
6. 当前月份边界转换只要求开始日为月初，并会把结束日推进到下月月初。DA-6A 不能据此把 `data_as_of` 所在的不完整月份当成完整月份。

DA-6 原计划还包括 TopN、贡献项、拖累项、结构占比变化、新增/流失实体和价量分解。这些能力至少需要客户、产品、品牌或数量/价格等新维度和新公式。当前首切片没有这些已批准输入，且 `SALE_COUNT` 单位仍未确认，因此不能在本 ADR 中实现或暗示实现。

## Decision proposed for owner approval

仅提出 **DA-6A：两个完整销售月份、同一已批准指标的期间比较**。任何实现必须沿现有五层主链扩展现有合同谱系，不得建立新的 comparison service、旁路查询、第二个 verifier 或第二套 citation mapping。

### 1. 比较范围

一个比较单元必须同时满足：

- 恰好一个已批准 `metric_id` 及其精确 `definition_version`；
- 恰好两个不同的完整自然月：`baseline_month` 和 `current_month`；
- 两个月都使用 `sales_order_period`、相同 timezone，且月末不得晚于绑定 DataProfile 的 `data_as_of` 业务日期；
- 相同 source、SourceBinding、DataProfile、Query ID/version、fact grain、`source_order_id` 去重规则、row/field policy 和 ScopeGrant；
- 相同 status bucket：状态 4/5 指标只能与自身比较，状态 7 的 `locked_*` 指标只能与对应自身比较；不得把默认销售指标与 locked 指标互作基线；
- 相同 `unit_code` 和 `unit_semantics_status`；禁止跨指标、跨单位、跨来源或跨数据画像比较。

一个请求可以包含六个已批准指标，但每个比较和计算都必须分别绑定同一个 metric 的两条月度 Evidence，不能把六个指标混成一个数值序列。

### 2. 确定性计算

Analysis 只能从两条已经准入、无冲突、非空且完整覆盖对应月份的 Evidence observation 计算：

```text
absolute_delta = current_value - baseline_value
percent_change = (current_value - baseline_value) / baseline_value * 100
```

- `absolute_delta` 保持该 metric 的单位。
- 只有 `baseline_value != 0` 时才允许生成 `percent_change`。
- 基期为 0 时，百分比必须标记为不可定义并携带稳定 reason code；不得返回 0、无穷大或模型估算值。
- 全链路只使用 `Decimal`，拒绝 float。计算合同必须在 owner 审批时同时固定精度与舍入策略；策略缺失时 fail closed。
- 金额指标的币种语义当前为 `UNCONFIRMED`。比较可以保留同源原始金额及其差值，但必须原样传播全部币种 limitation；不得默认为 CNY，也不得把 `sales_actual_payable_total` 改称实际收款、净收入或财务结算金额。
- 输出只能使用“增加/减少”“绝对变化”“百分比变化”等描述性措辞，不得使用“导致”“根本原因”“因果关系”等因果措辞。

### 3. 五层扩展边界

owner 接受后，实施仍须先完成一份合同依赖清单并按静默变更禁令显式版本化：

- **Query Routing**：保持 `RoutePlanV1` 不变；在现有 AnalysisDirective 谱系发布能表达两个完整月份、方向和同 metric 约束的新版本 adjacent artifact。不得把 SQL、物理字段或 provider 放进 Routing。
- **Execution**：复用现有 Query Catalog、`GovernedAnalyticsQuerySpec`、Oracle 只读工具和同一个调度器。两个不连续月份使用两个受控的一月参数绑定和一个 composite `ExecutionPlan`，`max_calls=2`；不得用覆盖中间月份的宽查询代替，也不得增加第二条执行管线。
- **Evidence**：复用 `ExecutionResultBatchV2 -> ToolResultEnvelopeV2 -> GovernedEvidenceBundleV2`。每个比较必须解析到两个精确 observation Evidence ID，并验证相同 metric/version、status policy、unit、source/profile、grain、dedupe 和完整月覆盖。
- **Analysis**：沿 `AnalysisCandidateSetV2`、`AnalysisVerificationResultV3`、`VerifiedAnalysisSnapshotV3` 的现有谱系发布显式新版本，加入 typed period comparison 与 `CalculationLineageV3` 的确定性验证。不得解除校验后直接塞入现有 fact-only V3。
- **Delivery**：复用 `AnalysisOutputEnvelopeV2`、`DeliveryPlanV2`、`AnswerViewModelV2`、`ReportSnapshotV2` 和 Evidence-owned citation identity。首切片只要求受控数据表；Delivery 不重算 delta/percent，不根据文本猜图表，不新增 SSE 事件。

如果实际实现需要改变两个或更多层的合同，必须以本 ADR 的 owner 接受记录作为前置，并在同一变更集中更新相应 API 文档、合同测试和运行指南。

### 4. Feature flag 与回滚

该能力是新的运行 capability，实施时必须增加独立、默认关闭的 `FF_V2_SALES_PERIOD_COMPARISON_V1`，并满足仓库的四配置面同步规则。它依赖基础销售分析开关和全部数据控制面前置条件。

- flag off：保留现有行为和 SSE 合同，不把 comparison 流量送入新能力；
- flag on：任一 profile、binding、policy、Evidence 或版本闭包失败时返回 typed refusal，不得静默 fallback 到 SQLite、旧 `StructuredAnalysisResult` 或其他数据画像；
- 回滚：关闭该 flag 并重启 API；不得删除已发布合同或回滚脚本。

## Explicitly out of scope

本 ADR 不批准实现：

- contribution、contributor、detractor 或“增长贡献度”；
- TopN/BottomN；
- 客户、产品、品牌、商品明细或物流维度；
- share change、客户集中度、新增/流失实体；
- price-volume-mix、销量与金额交叉解释；
- 履约率、未履约量、销售配送差异或任何 `SALE_COUNT`/tonne 换算；
- 因果分析、模型自由计算、自由 SQL、报告阶段重查或重算。

这些能力继续保持阻断，直到对应维度、实体绑定、单位、公式、分母与 Evidence 闭包分别获得 owner 批准。

## Acceptance and test gate after approval

实现不得只通过 happy path。最少定向 gate 为：

1. **Routing contract**：两个完整月、方向、同 metric/version 能通过；缺月份、同月、非月初/月末、不完整月、未知版本、跨 metric 请求均 fail closed。
2. **Execution scope**：恰好两个一月参数绑定、同一 Query ID/SourceBinding/DataProfile/Grant/policy；`max_calls=2`；不得查询两个窗口之间的月份；任一节点 timeout/cancel/failed 时不得产生部分比较。
3. **Evidence closure**：每月每 metric 恰好一条 qualified Evidence；missing、null、duplicate、conflicted、不同 status policy、不同 unit、不同 source/profile、不同 grain/dedupe 均拒绝比较。
4. **Calculation correctness**：正增长、负增长、零变化、负值输入异常策略、基期为 0、Decimal 精度/舍入、float 拒绝和 tampered lineage 全覆盖；delta/percent 必须解析到两个输入 Evidence ID。
5. **P0 semantics**：状态 4/5 与状态 7 永不混算；`TOTALAMOUNT` 与 `REALTOTALPRICE` 不互相替代；实际应付名称不漂移；金额 `UNCONFIRMED` limitation 不丢失。
6. **Analysis version closure**：现有 fact-only V2/V3 行为与测试继续通过；新版本拒绝旧 ref、伪造 hash、未注册 formula、未声明 calculation/matrix 与超预算输出。
7. **Delivery**：只消费已验证值；表格中的原值、delta、percent 与 snapshot 完全一致；citation IDs 仍来自 Evidence 单一目录；不得在 Delivery/Report 重新计算或查询。
8. **Flag and rollback**：default-off、local-on、enabled、disabled rollback，以及 `.env.example`、两个 YAML mirror、typed config 同步测试全部通过。
9. **Regression**：当前六指标月度 descriptive 主链、120 月/720 facts 边界、只读 Oracle、权限隔离和既有 AnswerView/ReportSnapshot 合同回归保持绿色。

owner 未明确接受本 ADR，或上述任一 gate 未绿色时，不得宣称 DA-6A 完成，不得进入 contribution 实现，也不得切真实流量。

## Consequences

### Positive

- 在不引入新客户/产品语义的前提下，得到第一个可审计的变化计算。
- 复用现有六指标、月维度、Oracle 查询目录、Evidence 和 Delivery 合同谱系。
- 把跨单位、跨状态桶、宽范围取数和基期为零风险变成确定性拒绝。

### Negative

- 需要 Routing、Execution 与 Analysis 的显式版本化，不能靠现有 fact-only 合同就地放宽。
- 两个不连续月份需要两次受控调用，增加一次执行预算与部分失败处理。
- 首切片只能回答期间变化，不能回答“变化主要来自哪个客户/产品”。

### Neutral

- 旧 `statistical.py` 的纯 Decimal 算法可作为测试参考，但不成为新主链依赖或权威合同。
- comparison 表可先交付为表格；受控图表是后续独立 Delivery 变更，不是 DA-6A 的完成条件。

## Alternatives considered

### 直接复用旧 `StructuredAnalysisResult`

拒绝。该路径缺少当前 V2/V3 的 scope、profile、Evidence、版本与 citation 闭包，会形成第二条分析管线。

### 修改现有 fact-only V3，允许任意 calculations/matrices

拒绝。这会静默改变已发布合同，并绕过当前 verifier 的确定性重算。

### 一次查询 baseline 到 current 的连续大范围

拒绝。对于不连续月份会多取未请求月份，扩大授权请求的数据范围。

### 用六个指标彼此解释贡献

拒绝。订单数与金额单位不同，销售总额与实际应付语义不同，locked 指标又属于独立状态桶，不能组成一个贡献分母。

### 立即实现客户/产品贡献

拒绝。当前首切片没有相应已批准维度、实体绑定、事实粒度和查询目录。

## References

- [五层销售物流分析 ADR](./2026-08-21-sales-logistics-analytics-five-layer-primary-v1.md)
- [五层运行时与 Delivery 边界](./2026-07-26-five-layer-runtime-delivery-boundary-v1.md)
- [系统运行指南](../architecture/system_operating_guide.md)
- [P0 销售物流业务语义](../analytics/sales_logistics_business_semantics_p0.md)
- [Analysis verification v2](../api/analysis_verification_v2.md)
- [Verified Analysis Snapshot v2](../api/verified_analysis_snapshot_v2.md)
