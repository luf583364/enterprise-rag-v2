# 第一阶段描述性分析语义质量报告

## 1. 冻结题库

权威题库：`apps/api/app/tests/fixtures/analytics_question_cases.json`

| 类别 | 数量 |
| --- | ---: |
| 总题数 | 48 |
| 应产生受治理计划 | 38 |
| 应进入澄清/拒绝 | 8 |
| 应命中能力边界 | 2 |

题库覆盖年、半年、季度、月、明确日期区间、最近 N 月、月/季/年趋势、显式双期对比、同比、环比、明细、无数据、缺少年份、缺少时间、未开放维度、因果、预测、原始 SQL 和未知指标。

同一业务意图包含多种自然表达。验收目标是解析为相同结构化计划，不是匹配固定完整句子。

## 2. 真值来源

真值由 `apps/api/data/lf_ceshi_analytics.db` 只读连接直接计算，统一采用：

```sql
WHERE order_status = 'completed'
```

金额使用 Decimal 字符串；订单数使用 `COUNT(DISTINCT order_id)`；平均订单金额使用 `SUM(sales_amount) / COUNT(DISTINCT order_id)`。`test_stage1_lf_ceshi_expected_facts_match_direct_readonly_sql` 已验证年度、季度、半年、月份、月趋势、季度趋势和无数据事实。

验证命令：

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_analytics_golden.py -q
```

结果：`3 passed`。

## 3. 当前规划器基线

在尚未实施 S1.2 前运行 48 条冻结题库：

```text
12 passed
36 failed
```

基线直接匹配率为 25%。主要缺口不是数据库执行失败，而是规划契约不足：

- 只能可靠识别年份和年份区间，不能正确解析季度、半年、具体月份和日期区间。
- “最近 N 月”错误退化为当前自然年。
- 缺少 `granularity`，无法区分按月、按季度和按年趋势。
- 缺少显式双期 `comparison_time_range`。
- 缺少 `explicit_period` 比较类型。
- “销售情况”没有形成 `missing_time_range` 澄清。
- 缺少年份的季度问法会错误默认到当前月。
- 预测问题没有在查询前被拦截。
- 原始 SQL/全部列请求没有专门治理原因。
- 未开放指标/维度没有依据当前来源能力进入澄清。
- “平均订单金额”等别名可能重复选择销售额与平均订单金额。

这些失败已经由可执行测试冻结，不允许通过删除问题、降低断言或改写期望来消除。

## 4. LF_CESHI 维度可用性审计

对 13,735 条 `completed` 行进行非空率和 distinct 审计：

| 字段 | 非空行 | distinct | 当前结论 |
| --- | ---: | ---: | --- |
| `sale_date` | 13,735 | 已覆盖 2018-01-02 至 2020-04-02 | 可用于时间维度；另有非 completed 行到 2020-08-17 |
| `customer_name` | 13,735 | 6 | 值为编码/hash 风格，业务显示名和语义待确认 |
| `product_name` | 0 | 0 | 不可用于产品分析 |
| `product_series` | 0 | 0 | 不可用于产品系列分析 |
| `region` | 0 | 0 | 不可用于区域分析 |
| `channel` | 13,735 | 2 | 值为 `logistics_state_*`，不能未经确认称为销售渠道 |
| `quantity` | 13,735 | 30 | 有值 |
| `quantity_unit` | 13,735 | 1 | 单位一致，但正式数量口径仍待确认 |
| `salesperson` | 0 | 0 | 不可用于销售人员分析 |
| `company_id` | 13,735 | 5 | 有编码，业务含义待确认 |

结论：当前 LF_CESHI 验证快照只有时间维度可以无歧义开放。产品、区域不能返回“未知桶排名”来伪装有效分析；客户、渠道、公司字段虽有值，但显示名和业务口径未经业主确认，因此保持待确认。

Smoke Dataset 仍可用于验证排名、分布、unknown bucket 和数量单位等通用计算能力，但前端真实验证快照必须准确显示哪些维度不可用。

## 5. 业主口径状态

| 决策 | 当前状态 | 第一阶段行为 |
| --- | --- | --- |
| `ORDERSTATE=5` 是否等于有效/完成订单 | 待业主确认 | 验证快照暂定使用并显示限制，不启用生产绑定 |
| 销售额字段与币种 | 待正式签字 | 验证使用 CNY，不宣称生产口径 |
| 订单去重键 | 当前 `order_id` 全部唯一 | 使用 distinct，生产映射待确认 |
| 平均订单金额 | 计划固定为 sum/count_distinct | 已冻结，不允许行均价 AVG |
| 产品、区域 | 当前快照无数据 | validation_snapshot 禁用 |
| 客户、渠道、公司 | 有编码但业务含义不清 | validation_snapshot 待确认 |

## 6. S1.1 Gate

- [x] 40 条以上题库已冻结。
- [x] 支持、澄清和能力边界均有覆盖。
- [x] 代表性 LF_CESHI 数值由只读直接 SQL 对拍。
- [x] 当前规划器缺口有失败测试证明。
- [x] 当前维度质量已审计，未把空列/编码列伪装成可用维度。
- [ ] 正式生产业务口径由业主签字确认。

最后一项不是 S1.2 代码实施的阻塞项，但在任何生产绑定前是硬 Gate。S1.2 继续使用明确标记为验证用的 provisional 口径，并实现来源感知的维度拒绝。
