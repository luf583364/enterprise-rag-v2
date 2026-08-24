# 销售与物流分析 P0 业务语义

决策编号：`DA-P0-2026-08-21`  
决策版本：`sales-logistics-semantics.v1`  
状态：Owner Approved  
批准日期：2026-08-21  
适用阶段：DA-2～DA-9

## 1. 文档权威范围

本文冻结销售分析、物流联动和报表生成首批能力所依赖的 P0 业务语义。后续
DataProfile、Source Binding、Metric/Dimension Registry、受控查询、Evidence、
Analysis、AnswerView 与 ReportSnapshot 必须引用本决策编号和版本，不能根据字段名重新猜测语义。

本文区分三类信息：

- **Owner 批准语义**：允许进入合同和实现；
- **只读审计事实**：描述 2026-08-21 所见 Oracle 结构和分布，不自动成为永久业务规则；
- **未确认限制**：必须保持禁用、受限或显式 limitation，不能由模型或实现补全。

### 1.1 2026-08-24 LF 正式验收源补充决策

Owner 决策 `DA-LF-2024-2025-2026-08-24` 对本文件的数据源选择和验收时间锚点作如下覆盖；
未被覆盖的指标语义、单位限制和五层边界继续有效：

- 销售正式验收源固定为 `sales_lf_2024_2025` / `DISSUSER.LF_CESHI`；
- 物流正式验收源固定为 `logistics_lf_2024_2025` / `EXPUSER.LF_CESHI`；
- `OR_ORDER`、`OR_ORDERPRODUCT` 和 `EP_EXPRESSORDER` 仅保留为 validation-only，不能进入
  本批 LF Runtime selection，也不能以 2022-06-06 作为 2024—2025 正式验收锚点；
- 本批只发布 Profile、Binding、DQ Gate 与五项固定 Query Catalog；不接 Chat/Container，
  不新增 AgentRunState、Outbox 或第二条执行管线。

LF 源是 JOIN 后的候选事实。销售必须先按 `ORDER_NUM` 验证订单头字段一致性；物流必须先按
`EXPRESS_NUM` 验证核心运单字段一致性。只有单变体业务键可折叠为逻辑事实；冲突组必须排除，
禁止 `SUM(DISTINCT amount)`、取第一行、`MAX`、`MIN` 或最新行掩盖冲突。

发布的固定目录仅包含：

- `sales_order_count_by_month`
- `sales_amount_total_by_month`
- `sales_actual_payable_by_month`
- `shipment_count_by_outbound_month`
- `delivery_quantity_total_by_outbound_month`

所有目录项只接受 `period_start` 与 `period_end_exclusive` 两个日期参数，物理表、字段、状态和 SQL
均由服务端目录冻结。销售仅纳入“已定流向”“已完结”；物流实际出库仅纳入“运输中”“已送达”
“已完结”，同时要求合法且非 `1900-01-01` 的 `LEAVE_OUT_DATE`。

2026-08-24 正式发布引用如下（均为 revision 1）：

| 来源 | DataProfile hash | SourceBinding hash | DataQualityGate hash |
|---|---|---|---|
| 销售 LF | `7c3bc6436f39abed25d7c6d8d7b2dc20d545885585006a8de8e8f4b93ca5ea40` | `b92710d7fdd9b81833d5099bec0fe2829ea3c69ed59de564e17c83dd166358c4` | `d0dbfcbaeda05424f0662985757d49db2979b7b5a36a59b2ebd95dfcf53c6f69` |
| 物流 LF | `e6487bb980e568223602b5bf281f97621aa2728ec8b9b24f5272bcfdb50e4c67` | `9475db28fa2fdaf6a4a6ec8522d3c64955b24aa6e869a2fc3da65f075005481a` | `238323bded0d9902800f24c2a5f03c17464efa31d50ae90dd27b2b1370c2ddfa` |

## 2. 数据源与数据画像隔离

| 用途 | 销售侧 | 物流侧 | 规则 |
|---|---|---|---|
| P0 业务语义源 | `DISSUSER.OR_ORDER`、`DISSUSER.OR_ORDERPRODUCT` | `EXPUSER.EP_EXPRESSORDER` | 后续发布独立、版本化 DataProfile 和 Source Binding |
| 验证快照候选 | `DISSUSER.LF_CESHI` | `EXPUSER.LF_CESHI` | 只能作为独立 validation profile，不代表 P0 生产语义 |
| 现有 SQLite | `validation_snapshot` | `validation_snapshot` | 兼容路径；不得在新路径失败时静默回退并冒充同一数据源 |

同一请求只能绑定一个明确的数据画像组合。OR 与 EP 可以组成一个显式发布的复合 profile；禁止的是把
这个 OR+EP profile family 与 LF_CESHI 或 SQLite profile family 的记录、时间范围、字段语义和结果
拼接在同一 Evidence Bundle 中。跨库读取不是原子快照，
DataProfile 必须分别记录两侧观察时间、schema/version、内容指纹和 `data_as_of`。

## 3. 规范实体、粒度与源标识

| 规范实体 | 事实粒度 | 必需源标识 | 业务号/临时关系键 | 聚合约束 |
|---|---|---|---|---|
| `SalesOrder` | 一行一个销售订单头 | `source_order_id = OR_ORDER.ORDERID` | `order_num = OR_ORDER.ORDERNUM` | 订单头金额必须先按 source_order_id 去重 |
| `SalesOrderItem` | 一行一个源商品明细 | `source_order_item_id = OR_ORDERPRODUCT.ORDERPRODUCTID` | `source_order_id = OR_ORDERPRODUCT.ORDERID` | 允许一单多明细；当前样本一对一不是永久基数 |
| `LogisticsShipment` | 一行一个规范运单事实 | `source_shipment_id = EP_EXPRESSORDER.EXPRESSORDERID` | `express_num = EXPRESSNUM` | 配送量保持运单粒度 |
| `OrderShipmentBridge` | 一行一个订单—运单关系 | `source_order_id + source_shipment_id` | 暂可用 `order_num + express_num` | 支持 1:N 与 M:N；关系去重不等于金额/数量分摊 |
| `ShipmentDriverRelation` | 运单—司机子关系 | 待源关系主键 | `source_shipment_id` | 不得放大运单数量 |
| `ShipmentVehicleRelation` | 运单—车辆子关系 | 待源关系主键 | `source_shipment_id` | 不得放大运单数量 |

所有金额和数量聚合都必须先回到指标声明的事实粒度。禁止用
`SUM(DISTINCT amount)` 掩盖 JOIN 放大；禁止因为当前 `OR_ORDERPRODUCT` 恰好一单一行，
就把订单头和商品明细固化为一对一模型。

## 4. P0 指标定义

| metric_id | 中文名 | 来源/公式 | 粒度与去重 | 状态策略 | 归期字段 | 单位/发布状态 |
|---|---|---|---|---|---|---|
| `sales_amount_total` | 销售总额 | `OR_ORDER.TOTALAMOUNT` | 订单头；按 `ORDERID` 去重后求和 | 默认仅 4、5；7 单列但不计入 | `OR_ORDER.ORDERDATE` | 币种未确认；值可受限输出，禁止擅标 CNY |
| `sales_actual_payable_total` | 实际应付金额 | `OR_ORDER.REALTOTALPRICE` | 订单头；按 `ORDERID` 去重后求和 | 默认仅 4、5；7 单列但不计入 | `OR_ORDER.ORDERDATE` | 币种未确认；不得改称实际收款、净收入或财务结算金额 |
| `calculated_line_sales_amount` | 商品明细计算销售金额 | `SALECOUNT × SALEPRICE` | 商品明细；按 `ORDERPRODUCTID` | 默认仅关联订单状态 4、5 | 订单头 `ORDERDATE` | `CALCULATED`；必须携带公式与输入 lineage；不得替代订单总额 |
| `sales_quantity_total` | 销售数量 | `OR_ORDERPRODUCT.SALECOUNT` | 商品明细 | 默认仅关联订单状态 4、5 | 订单头 `ORDERDATE` | `UNCONFIRMED_UNIT`；只允许同口径原值聚合 |
| `sales_order_count` | 销售订单数 | `COUNT(DISTINCT OR_ORDER.ORDERID)` | 订单头 | 默认仅 4、5 | `OR_ORDER.ORDERDATE` | 计数 |
| `delivery_quantity_total` | 实际出库/配送量 | `EP_EXPRESSORDER.TRANSPORTTONNE` | 运单；按 `EXPRESSORDERID` 去重 | 6、7、8 且 `LEAVEOUTDATE IS NOT NULL` | `LEAVEOUTDATE` | tonne |
| `carrier_freight_raw` | 承运运价/运费原值 | `EP_EXPRESSORDER.EXPFREIGHT` | 运单 | 仅保留原值与缺失状态 | 不批准正式成本归期 | `UNCONFIRMED`；不可作为成本 KPI |

`sales_amount_total` 与 `sales_actual_payable_total` 是两个独立指标，禁止别名合并。
金额币种尚未批准：Evidence 必须保留 `currency=UNCONFIRMED`；若交付面不能安全表达未知币种，
应返回受限结果而不是补造货币符号。

以下跨单位指标在单位确认和正式换算规则发布前均为 **disabled**：

- 履约率；
- 未履约量；
- 销售—配送数量差异；
- 任何 `SALECOUNT` 与 `TRANSPORTTONNE` 的隐式换算或比较。

## 5. 状态策略

### 5.1 销售订单

策略 ID：`sales_order_metric_validity.v1`

| 集合 | 状态值 | 处理 |
|---|---|---|
| 默认有效销售 | 4、5 | 进入正式销售额、销量和订单数 |
| 锁定观察 | 7 | 单独统计；不进入默认指标 |
| 其他状态 | -1、0、1、2、3、6 及未知值 | 不进入正式指标；未知值须记录质量异常 |

当前配置标签中 4 为“已定流向”、5 为“已完结”、7 为“订单锁定”。标签是展示信息，
决定性条件仍是版本化状态值集合。

### 5.2 物流任务

策略 ID：`logistics_task_validity.v1`

| 业务集合 | 状态值 | 附加条件/用途 |
|---|---|---|
| 有效物流任务 | 5、6、7、8 | 任务范围 |
| 实际出库/配送 | 6、7、8 | `LEAVEOUTDATE IS NOT NULL` |
| 已送达/完成 | 7、8 | 只表示状态集合；没有获批的实际送达时间字段 |
| 排除 | 9、-1 | 作废、锁定，不进入默认履约指标 |

其他物流状态不进入上述正式集合。`DELIVERYTIME` 不能用于证明实际送达时间。

## 6. 客户维度

| dimension_id | 规范来源 | 规则 |
|---|---|---|
| `sales_customer` | `OR_ORDER.BUYCOMPANYNAME` | 统一销售客户 |
| `logistics_customer` | 物流 `SenderCompany` 对应获批物理列 | 仅物流客户；不得自动等同于销售客户 |

跨域客户分析只能先通过 `OrderShipmentBridge` 精确关联到销售订单，再使用
`BUYCOMPANYNAME` 归属销售客户。禁止使用收货人、采购人、地址、手机号或文本模糊匹配替代。
物流侧 `SenderCompany` 的确切列名仍须在 Source Binding 发布时经 schema 审核确认。

## 7. 时间角色

| time_role_id | 来源 | 已批准语义 | 使用限制 |
|---|---|---|---|
| `sales_order_period` | `OR_ORDER.ORDERDATE` | 销售额、销售数量、订单数归期 | 实际物理列名为 `ORDERDATE` |
| `shipment_leave_out_period` | `EP_EXPRESSORDER.LEAVEOUTDATE` | 配送量归期 | 非空且通过日期质量策略 |
| `flow_created_at` | `EP_EXPRESSORDER.ADDTIME` | 流向创建时间 | 不替代出库/送达时间 |
| `pickup_at_candidate` | `EP_EXPRESSORDER.PICKDATE` | 提货时间候选 | 暂按提货口径观察，但计划/实际语义未确认，不用于正式时效 KPI |
| `receipt_uploaded_at` | `EP_EXPRESSORDER.DELIVERYTIME` | 回单上传时间 | 明确不是实际送达时间 |

规范模型只保留 `LEAVEOUTDATE` 作为已批准的出库/配送归期字段，不再创建一个同义
`OUTTIME`。只读审计确认 EP 表没有 `OUTTIME` 列；存在的 `LEAVEHOUSEDATE` 语义也尚未批准。
只读审计观察到 1900-01-01 等疑似哨兵日期；它不是本 P0 新批准的永久业务规则。发布 DataProfile 时
必须由版本化 Data Quality Policy 分类。在分类获批前，这些值带质量 limitation 并排除出正式时间聚合。

## 8. 订单—运单桥与禁止分摊

Owner 批准桥模型支持一对多和多对多。正式关系优先使用 source IDs；在物流源只提供业务号时，
可解析 `ORDERNUMS` 生成带 provenance 的临时 `order_num + express_num` 关系，然后通过销售源
精确解析 `source_order_id`。无法精确解析的 token 必须成为 limitation，不能模糊匹配。

2026-08-21 只读审计观察到：

- `EP_EXPRESSORDER` 共 179,064 行，`EXPRESSORDERID`、`EXPRESSNUM` 当前均唯一；
- `ORDERNUMS` 有 30,283 行包含多个 RD 订单号，单行最多 10 个；
- 518 行为空，另有 7,392 个非空值未识别到 RD token；
- 相同非空 `ORDERNUMS` 字符串可对应多张运单，最大观察值为 99；
- 常见多订单分隔符为 ASCII 逗号，但解析器不得据此宣称已覆盖全部格式。

因此：

1. 现有 `WHERE ORDERNUMS = :order_no` 不能作为完整桥查询；
2. 没有 owner 批准的分摊规则时，运单吨数保持 shipment grain；
3. 一张运单关联多个订单或商品时，禁止把同一 `TRANSPORTTONNE` 复制到每个目标；
4. 跨域下钻遇到无分摊 M:N 关系时，返回不可分配/受限结果，不填 0、不平均分摊；
5. 司机和车辆关系只能通过预聚合或 `EXISTS` 等不放大事实的方式参与筛选。

## 9. Oracle 只读审计事实

这些事实用于 DataProfile 初始化和测试设计，不是无版本的永久承诺：

| 对象 | 2026-08-21 观察 |
|---|---|
| `OR_ORDER` | 38,142 行；`ORDERID`/`ORDERNUM` 当前非空唯一；`ORDERDATE` 2017-11-01～2022-06-06 |
| `OR_ORDERPRODUCT` | 38,142 行；`ORDERPRODUCTID` 唯一；当前 `ORDERID` 一对一，但规范关系仍允许 1:N |
| `EP_EXPRESSORDER` | 179,064 行；`EXPRESSORDERID`/`EXPRESSNUM` 当前非空唯一 |
| `EXPFREIGHT` | 16,921 非空、162,143 空；稀疏且结算语义未批准 |
| 物流日期 | `LEAVEOUTDATE` 11,959 空；`PICKDATE` 11,981 空；`DELIVERYTIME` 12,715 空；部分字段含 1900-01-01 哨兵 |

所有生产查询必须通过显式只读事务、参数化目录、超时、取消和源端/客户端行数上限。
审计样本不得被硬编码成业务范围或唯一性保证；每次 DataProfile 发布都要重新验证。

## 10. 未确认项与硬限制

以下事项没有被本 P0 决策批准：

- `SALECOUNT` 的单位、跨商品是否同单位及换算关系；
- 销售金额币种；
- `EXPFREIGHT` 是每吨价格、整单金额、报价、应付还是结算成本；
- `PICKDATE` 是计划还是实际提货；
- 实际送达时间的权威字段；
- 多订单运单的吨数、运费或其他事实分摊规则；
- 未识别 `ORDERNUMS` 的全部格式；
- 司机姓名、车辆号、联系人、电话、地址等字段的角色级输出许可。

电话、完整地址、联系人、司机和车辆号等敏感或待授权原值默认 deny，不得进入普通 ToolResult、
Evidence、模型上下文、AnswerView 或 ReportSnapshot。任何以后批准的展示都必须走独立 field policy，
不得通过别名或明细导出绕过。

## 11. 变更规则

本决策只能由 owner 通过新版本或补充决策修改。实现不得：

- 修改本文 metric/dimension/status/time role 的含义而保留原版本号；
- 从物理字段名推导本文未批准的业务语义；
- 使用 feature flag 绕过只读、ScopeGrant、row/field policy、DataProfile 或 Evidence 验证；
- 在新 Oracle 路径失败时静默使用 SQLite/LF_CESHI 结果；
- 将 raw 或 calculated 指标包装成已批准的财务、成本或履约指标。

相关架构接线由
[`2026-08-21-sales-logistics-analytics-five-layer-primary-v1.md`](../decisions/2026-08-21-sales-logistics-analytics-five-layer-primary-v1.md)
管理。
