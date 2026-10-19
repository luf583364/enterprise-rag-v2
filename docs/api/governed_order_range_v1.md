# 原始销售库范围查询内部合同 v1

负责人于 2026-10-17 批准 [ADR](../decisions/2026-10-17-governed-order-range-parameters-v1.md)。
本合同挂在原 `business.order.lookup` Goal 和五层运行链。无新的编排器、会话存储或公开 SSE 字段。

## 参数与注册

- 能力、工具名：`business_order_range_lookup`；输出：`order_range_records.v1`。
- 唯一目录 ID：`sales_product_order_range_v1`，源 `sales_db`，档案 `or-ep-operational.v1`。
- `OrderRangeQueryV1` 位于 `domain/db/order_range_query.py`，含 Goal ID、源、档案族、运行档案版本、
  product_name 选择器、起日/排他止日、请求逻辑字段、原槽位引用、问题 hash 和合同 hash。
- 编译器只从当前 Goal 的确定性 `ResolvedGoalsV1` 构造参数。时间引用复用原 resolver 的槽位指纹。
  参数作为执行节点 `order_range_query` JSON 字符串保存；工具不能由客户端提交或模型补造权限。
- `CurrentGoalDatabaseQueryAccess` 在 SQL 前后、Evidence 前后从原 handoff 重建并比较参数；
  同时复核身份、会话、功能权限、数据库资源、角色、目录摘要、源版本和档案版本。
- 原 `business_lookup` / `business_records.v1` / RD 行为保留。旧通用 DbService 文本入口没有日期参数，
  因而不能直接调用新模板；范围入口必须传绑定的 Goal 证明。

按2026-10-19已批准执行计划，原始订单范围工具实际注册且源与 `ORDERDATE` 角色绑定成立时，无年份单月以 QueryEnvelope 的权威收到时间和时区确定当地年份；首问与续接一致，用户明确年份优先。不从快照截止时间或文件名推年份。关闭、未注册或未确认文件日期口径时保持原澄清，月份解析不会创建来源授权或业务日期角色。

## SQL、权限与结果

固定模板只读取 DISSUSER.OR_ORDER 和 OR_ORDERPRODUCT，产品和起止日都用绑定参数。
先对所选产品候选计算明细键、父订单数量和日期完整性，再按订单日期筛选。
一条语句同时返回质量计数及明细；没有匹配也返回质量哨兵。缺日期或孤儿关联不会被当成空结果。

单次最多 100 条匹配明细；SQL 最多取 101 行作为溢出检查，计数不符或超限即拒绝整批。
沿用目录的超时、字节预算、数据库只读执行、取消 token、并发许可和强制审计。
没有新增缓存、重试循环或跨源回退。

新目录项继承原 sales_order 目录的角色、预算和金额脱敏政策。
存在未经本合同确认的 row_filters / role_fields 时不注册范围工具，不猜测这些旧政策的物理字段映射。
保留全部原控制；关闭开关、档案不符、原目录为空或前提不齐时范围能力不可用。

`OrderRangeRecordsPayloadV1` 包含参数证明、目录摘要、两份受管记录集：

| 记录集 | 必需键/定位 | 可请求字段 |
| --- | --- | --- |
| headers | order_id、order_date | order_total |
| items | item_id、order_id、product_name | product_id、product_code、product_sku、sale_count、sale_price |

订单头唯一；每个商品明细只能引用一个已返回订单；明细键唯一且数量受限。
头日期、产品值必须在原参数范围内。请求字段只决定已批准字段的投影，不授权额外 JOIN。
成交方式、采购单价/总额、交期及其它未确认请求字段进入 missing_fields；不用订单类型、成本或应付款替代。
未知单位、币种及源更新时间显式保留限制，不自动补值。

## Evidence / Analysis / Delivery 版本

新增 `GoalBusinessEvidenceEntryV2` / `goal-business-evidence-batch.v2`、
`GoalBusinessAnalysisEntryV2` / `goal-business-analysis-batch.v2`、
`goal-business-delivery-projection.v2`。V2 可承载同批旧单笔记录和新双粒度载荷，V1 不接受新载荷。
公共编排按实际版本验证和分派，不能丢弃新字段再降成 V1。

Evidence 核对参数、目录、当前授权、投影和脱敏，并复用原单一 DB citation mapper。
Analysis 精确保留已核验标量和引用，不计算销售明细金额、采购成本或总和。
Delivery 每个订单只展示一次订单总额，再显示其明细，明确订单总额还包含其它产品。
质量有效但无匹配时交付明确的空范围结果和缺字段提示，不产生事实引用。
复合交付继续使用原文本与 CitationItem[]；内部参数、档案和授权证明不发送到浏览器。

## 开关与验收边界

`FF_V2_GOVERNED_ORDER_RANGE_LOOKUP_V1` 默认 false；本地 `.env` / local YAML 为 true，两个示例为 false。
依赖 multi_goal_order_lookup_v1、record_range_lookup_v1、enterprise_resource_authorization_v1 及其既有依赖。
需要 API 重启才加载；设 false 并重启恢复原范围不可用行为，单笔订单和文件查询保持原路径。
没有改动业务数据、数据库结构或公共事件合同。

本次读取的实际运行配置仍为 `validation_snapshot`，Query Catalog 为 **空目录**。
因此本地新工具未注册，即使开关 true 也不会访问原始 Oracle。
只读 SQL 诊断在目录前提检查处停止，未向数据库发查询；真实 7 条 T03 的日期与关联仍待核验。
上线前需负责人确认独立原始源档案和有效受管目录，随后验证真实用户授权及实际 Oracle 结果；不得通过改测试替代。
