# OR_ORDER 描述性销售分析只读审计

日期：2026-07-14

目标：核实 172.16.1.107 销售库中 DISSUSER.OR_ORDER 的真实结构与 2018–2022 数据，并判断当前 Business Workspace 描述性分析是否可靠。

## 1. 结论

结论必须分成两层：

1. **统计数学核心：有条件可靠。** 使用候选映射 ORDERDATE / REALTOTALPRICE /
   ORDERSTATE=5 / SALECOUNT，并让 python-oracledb 直接返回 Decimal 后，当前统计引擎与
   Oracle 直接 SQL 在 2020 年销售额、订单数、客单价、数量和逐月趋势上完全一致。
2. **当前端到端生产分析：不可靠，不能启用。** 当前运行时仍固定读取 sales_smoke.db，
   默认参考日为 2025-12-31，也不会识别问题中的明确年份“2020年”。生产
   Metric/Dimension 仍为 pending_owner_confirmation，Source Binding 仍为 draft。

因此现在不能把前端显示的 Smoke 销售分析当成 OR_ORDER 生产分析。需要先完成业务口径签字、
生产只读绑定、显式年份解析、维度治理和生产黄金问题对拍。

## 2. 访问与安全证据

- DSN：172.16.1.107:1521/diss2
- 当前 schema：DISSUSER
- Oracle 驱动：python-oracledb Thick mode
- 凭据只从仓库根 .env 读取；审计输出未打印用户名或密码
- 账号检查拒绝 SYS / SYSTEM
- 每次连接后的第一条语句为 SET TRANSACTION READ ONLY
- 连接关闭执行 rollback()，不存在 commit()
- 脚本静态扫描无 INSERT / UPDATE / DELETE / MERGE / DDL

可复核脚本：scripts/audit_or_order_readonly.py。

## 3. 表结构事实

### 3.1 OR_ORDER

- 实际行数：38,142
- ORDERID：主键、非空
- ORDERNUM：非空；全表没有重复
- ORDERDATE：非空
- 数据范围：2017-11-01 14:39:04 至 2022-06-06 11:45:43
- 金额候选：TOTALAMOUNT NUMBER(18,3)、REALTOTALPRICE NUMBER(18,3)
- 客户候选：MEMBERID、BUYCOMPANYNAME
- 销售组织候选：SELLERENTERPRISEID、SELLERCOMPANYNAME
- 区域候选：PROVINCECODE、PROVINCENAME、REGIONFULLNAME

数据库统计信息中的 NUM_ROWS=38075 已过期；实际查询为 38,142，不能用统计信息代替业务计数。

### 3.2 OR_ORDERPRODUCT

- 实际行数：38,142
- ORDERPRODUCTID：主键
- ORDERID：外键 REFOR_ORDER17 指向 OR_ORDER.PK_ORDER
- 当前数据中每个订单正好一条产品行
- 产品候选：PRODUCTID、PRODUCTNAME、CATEGORIENAME
- 数量候选：SALECOUNT NUMBER(18,3)
- 另一金额候选：SALEAMOUNT NUMBER(18,3)
- 单价候选：SALEPRICE、BALANCEPRICE
- 单位候选：MEASUREUNIT NUMBER(1,0)
- 仓库候选：HOUSEID、HOUSENAME

只查 OR_ORDER 无法可靠提供产品、数量、单位和产品维度；生产规范视图至少需要连接
OR_ORDERPRODUCT。

## 4. 2018–2022 直接 SQL 真值

### 4.1 全状态

| 年份 | 订单数 | TOTALAMOUNT | REALTOTALPRICE |
| --- | ---: | ---: | ---: |
| 2018 | 12,662 | 8,035,313,510.00 | 7,867,156,519.40 |
| 2019 | 19,452 | 8,473,789,561.00 | 8,322,095,391.00 |
| 2020 | 3,902 | 2,028,925,136.99 | 2,006,176,767.71 |
| 2021 | 618 | 91,698,442.11 | 91,631,417.11 |
| 2022 | 108 | 40,098,470.00 | 40,098,470.00 |

### 4.2 ORDERSTATE=5（配置标签“已完结”）候选有效订单

| 年份 | 订单数 | REALTOTALPRICE | 客单价 |
| --- | ---: | ---: | ---: |
| 2018 | 12,662 | 7,867,156,519.40 | 621,320.21 |
| 2019 | 19,452 | 8,322,095,391.00 | 427,827.24 |
| 2020 | 3,130 | 1,806,839,345.50 | 577,264.97 |
| 2021 | 13 | 366,500.00 | 28,192.31 |
| 2022 | 4 | 147,650.00 | 36,912.50 |

2021/2022 已完结量骤降是数据事实，但本审计不把它解释为业务下滑。它可能与系统迁移、
状态流程或数据完整性有关，必须由 Owner 核实。

### 4.3 2020 已完结月趋势

| 月份 | 订单数 | 销售额候选 |
| --- | ---: | ---: |
| 2020-01 | 1,223 | 661,153,536.00 |
| 2020-02 | 1,148 | 713,583,594.00 |
| 2020-03 | 480 | 346,275,385.50 |
| 2020-04 | 171 | 75,401,450.00 |
| 2020-05 | 88 | 4,326,130.00 |
| 2020-06 | 16 | 5,854,200.00 |
| 2020-07 | 2 | 135,050.00 |
| 2020-08 | 1 | 50,000.00 |
| 2020-09 | 1 | 60,000.00 |

2020-10 至 2020-12 没有 ORDERSTATE=5 记录。图表应明确显示缺失月份或零值策略，不能静默
补成业务真实值。

## 5. 字段公式对账

2018–2022 共 36,742 个订单头用于对账：

| 对账关系 | 匹配订单 | 匹配率 | 结论 |
| --- | ---: | ---: | --- |
| TOTALAMOUNT ≈ Σ(SALECOUNT × SALEPRICE) | 36,653 | 99.76% | 强支持 TOTALAMOUNT 为挂牌/订单总额 |
| REALTOTALPRICE ≈ Σ(SALEAMOUNT) | 31,491 | 85.71% | SALEAMOUNT 接近成交金额，但不是全量一致 |
| REALTOTALPRICE ≈ Σ(SALECOUNT × SALEPRICE) | 5,525 | 15.04% | SALEPRICE 不是统一最终成交单价 |
| REALTOTALPRICE ≈ Σ(SALECOUNT × BALANCEPRICE) | 20,690 | 56.31% | BALANCEPRICE 只能解释部分订单 |

候选判断：

- sales_amount：订单级优先候选 OR_ORDER.REALTOTALPRICE
- quantity：强候选 OR_ORDERPRODUCT.SALECOUNT
- unit_price：SALEPRICE 只能标记为挂牌/订单单价候选；最终单价口径待确认
- SALEAMOUNT 不能直接按字段名认定为数量
- TOTALAMOUNT 不能直接认定为最终销售额

这些仍是数据证据支持的候选，不是 Owner 已签字的业务定义。

## 6. 数据质量与维度可用性

### 6.1 质量

- ORDERID、ORDERNUM 均 38,142 个唯一值
- 2018–2022 有 218 行 TOTALAMOUNT=0 且 REALTOTALPRICE=0
- 没有负金额行
- 35,261 条已完结订单中，34,598 条 FINISHDATE 为空；不能改用 FINISHDATE 作为统一销售日期
- 每个订单都有产品行；当前平均 1 行/订单

### 6.2 客户

- 客户 ID：434；客户名称：391
- 10 个客户 ID 对应多个历史名称
- 45 个客户名称对应多个客户 ID

当前统计引擎用 customer_id + customer_name 作为分组键，会把同一 ID 的历史名称拆成多个组。
客户排名在完成主数据归并规则前只能标记为“技术分组”，不能称为可靠客户排名。

### 6.3 产品

- 产品 ID：13,465；产品名称：40
- 单个产品 ID 没有对应多个名称
- 27 个产品名称对应多个产品 ID

按产品 ID 排名与按产品名称排名会得到不同结论。Owner 需要决定产品粒度是 SKU/ID、产品名、
类别还是经过主数据归并后的产品。

### 6.4 区域

- PROVINCENAME、CITYNAME 在 2018–2022 全部为空
- PROVINCECODE 只有 1 个不同值
- REGIONFULLNAME 只有 1 个不同值

当前源数据不能支持有区分度的区域销售占比。需要引入收货地、客户主数据或销售组织区域字典，
并由 Owner 选择区域口径。

### 6.5 单位

- MEASUREUNIT 只有代码 1
- 当前 schema 中未发现明显单位字典表
- 2018–2022 已完结 SALECOUNT 合计为 2,063,043.480
- 2020 已完结 SALECOUNT 合计为 255,258.150

虽然当前只有一个单位代码，不会触发跨单位混算，但代码 1 的业务名称和计量尺度尚未确认，
不能在 UI 上擅自标成“吨”或“件”。

## 7. 当前统计引擎对拍

候选映射如下：

| Canonical 字段 | Oracle 候选字段 |
| --- | --- |
| sale_date | OR_ORDER.ORDERDATE |
| order_id | OR_ORDER.ORDERID |
| sales_amount | OR_ORDER.REALTOTALPRICE |
| order_status | ORDERSTATE=5 映射 completed |
| company_id | OR_ORDER.SELLERENTERPRISEID |
| customer_id/name | MEMBERID / BUYCOMPANYNAME |
| product_id/name/series | PRODUCTID / PRODUCTNAME / CATEGORIENAME |
| quantity | OR_ORDERPRODUCT.SALECOUNT |
| quantity_unit | MEASUREUNIT（仅代码） |
| unit_price | SALEPRICE（候选） |
| region | PROVINCECODE（名称不可用） |

2020 年 3,130 条已完结订单仅加载到内存，对拍结果：

| 指标 | Oracle 直接 SQL | 当前 Decimal 引擎 | 一致 |
| --- | ---: | ---: | --- |
| 2020 销售额 | 1,806,839,345.50 | 1,806,839,345.50 | 是 |
| 订单数 | 3,130 | 3,130 | 是 |
| 客单价 | 577,264.97 | 577,264.97 | 是 |
| 数量 | 255,258.150 | 255,258.150 | 是 |
| 月趋势 | 9 行 | 同值、同顺序、同精度 | 是 |

第一次直接接入时 Oracle NUMBER(18,3) 被驱动取成 Python float，Canonical Model 正确拒绝。
启用 oracledb.defaults.fetch_decimals=True 后全部通过。这一设置必须进入未来生产 Adapter 的
冻结契约和测试，禁止先取 float 再转 Decimal。

## 8. 当前应用端到端验证

真实调用当前 BusinessService：

    问题：2020年销售额是多少？
    实际数据源：apps/api/data/sales_smoke.db
    实际计划周期：2025-12-01 至 2025-12-31
    实际返回：33775.89
    warnings：[]

代码证据：

- business_service.py:52,115,350 固定默认 Smoke SQLite
- business_service.py:221,242,264 Audit 固定 db_slot=sales_smoke
- container.py:206 创建 BusinessService 时没有生产 Analytics Executor
- planner.py:140-141 默认参考日 2025-12-31、环境 smoke
- planner.py:312 的时间解析没有识别显式年份
- query_builder.py:116 查询固定表 sales_orders
- metric_registry.py:73,84 生产指标仍 pending_owner_confirmation
- source_binding.py:49,57 生产绑定仍为 draft

该错误尤其危险，因为它返回成功和一个格式正确的数值，却回答了错误年份和错误数据源，
没有 warning。生产入口必须在绑定未完成时明确返回 source_binding_not_ready，不能回退
Smoke 后伪装成生产答案。

## 9. 可靠性矩阵

| 能力 | 当前判断 | 说明 |
| --- | --- | --- |
| Decimal SUM / COUNT / AVG | 通过 | 候选映射下与直接 SQL 一致 |
| 月趋势 | 通过（数学） | 2020 九个月逐项一致 |
| 明确年份理解 | 不通过 | “2020年”被规划为 2025-12 |
| 生产数据源绑定 | 不通过 | 当前仍固定 Smoke |
| 销售额口径 | 待 Owner 确认 | REALTOTALPRICE 是最强候选 |
| 有效订单状态 | 待 Owner 确认 | 当前仅验证 state=5 候选 |
| 数量口径 | 部分通过 | SALECOUNT 强候选，单位代码未解释 |
| 客户排名 | 不通过生产 Gate | ID/名称存在历史多对多 |
| 产品排名 | 待粒度决策 | ID 与名称粒度差异极大 |
| 区域占比 | 不通过 | 源字段没有区分度 |
| 币种 | 不通过生产 Gate | 源表没有明确币种字段 |
| 生产权限/脱敏 | 未验证 | 本次仅使用现有只读账号做审计 |

## 10. 上线前必须完成

1. Owner 签字确认 ORDERDATE、REALTOTALPRICE、有效状态集合、币种和单位代码。
2. DBA/Owner 决定客户、产品、区域主数据归并规则。
3. 建立受治理的只读 View 或 Query Catalog；禁止业务 API 任意执行 SQL。
4. 生产 Adapter 强制 Thick mode 与 fetch_decimals=True，并测试无 float。
5. Planner 支持明确年份、季度、月份和数据覆盖边界；缺失月份策略显式披露。
6. 绑定未完成时返回 source_binding_not_ready，绝不静默回退 Smoke。
7. 用本报告 2020 真值及 Owner 确认后的更多问题建立独立生产黄金集。
8. 对 2018–2022 全量查询评估索引、超时、最大行数和审计日志。

本报告不修改生产数据，也不把候选映射写成 enabled。当前结论是：**核心统计公式可复用，
生产端到端描述性销售分析尚不可靠。**
