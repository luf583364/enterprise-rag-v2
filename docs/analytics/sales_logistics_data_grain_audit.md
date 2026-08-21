# 销售与物流 Oracle 数据粒度审计（DA-1）

审计日期：2026-08-21  
数据源：销售测试库当前 Schema `DISSUSER`；物流测试库当前 Schema `EXPUSER`  
审计方式：python-oracledb thick driver；显式 `SET TRANSACTION READ ONLY`；只读元数据与聚合查询；连接关闭前 rollback。

## 1. 审计结论

当前测试源已经不是历史脚本假设的旧列结构。经当前 Schema 实际探测：

- 销售候选表为 `DISSUSER.LF_CESHI`，52,436 行、22 列；
- 物流候选表为 `EXPUSER.LF_CESHI`，140,161 行、31 列；
- 两表列名已统一为下划线风格，例如 `ORDER_NUM`、`EXPRESS_NUM`；
- 历史 profile 脚本仍查询 `ORDERNUM/ORDERNUMS`，当前会在只读事务内返回 `ORA-00904`，不能继续作为现况审计工具；
- 销售表当前一行一个唯一订单号，但同一行混合订单头金额与产品/数量字段，没有独立订单商品明细主键；
- 物流表不是严格的一行一唯一运单：存在 4 个重复运单组，单运单最多 4 行；
- 一张销售订单可对应多个运单，当前最大 50 个；不能假设一对一；
- 直接按 `ORDER_NUM` JOIN 后聚合会把订单头金额最多放大 50 倍；禁止使用 `SUM(DISTINCT amount)` 掩盖该问题；
- 物流六个日期字段均为 `VARCHAR2(30)`，虽然当前非空值可按有限 ISO 格式解析，但必须在规范投影中显式转换并保留非法/缺失状态；
- 金额、状态、数量单位、客户角色、日期用途、运价和订单—运单关系均未形成 owner-confirmed 业务语义，已经触发后续指标开发的人工停点。

## 2. 只读与连接证明

### 2.1 当前连接

| 域 | Current Schema | Service | Driver | Transaction |
|---|---|---|---|---|
| 销售 | `DISSUSER` | `diss2` | thick | read-only |
| 物流 | `EXPUSER` | `dheexp` | thick | read-only |

账号和口令仅从仓库 `.env` 加载，未打印、未写入代码或报告。脚本拒绝 SYS/SYSTEM 凭据。

### 2.2 源数据安全结果

```text
DDL 执行数：0
DML 执行数：0
COMMIT 执行数：0
源表修改数：0
连接结束动作：ROLLBACK + CLOSE
```

### 2.3 可重复审计入口

独立入口为 `scripts/audit_sales_logistics_readonly.py`。它读取统一配置中的 `sales_db`
与 `express_db`，要求两个 slot 均显式声明 `readonly=true`，并按字段签名从 Oracle
字典自动发现候选表：

```text
python scripts/audit_sales_logistics_readonly.py probe
python scripts/audit_sales_logistics_readonly.py schema
python scripts/audit_sales_logistics_readonly.py profile
```

脚本不接受 SQL、物理表名或列名输入，没有 `apply` 或其他写入模式；候选缺失或并列时
直接拒绝继续。输出只含元数据、统计摘要和确定性内容指纹，不含订单号、运单号、地址、电话、
司机或车辆原值。每个连接均执行 `SET TRANSACTION READ ONLY`，退出时无条件 rollback。
两个数据库各自建立独立只读快照，输出分别记录数据库标识、数据库时间和客户端观测时间；
它们不是跨库原子快照，因此跨库匹配统计必须连同两侧内容指纹和观测时间一起解释。两库
数据库时钟当前也不一致，不能把数据库时间本身当作跨库一致性证明。

## 3. 实际表结构

### 3.1 销售：DISSUSER.LF_CESHI

| 位置 | 字段 | 类型 | 可空 | 物理事实（不等于已批准业务语义） |
|---:|---|---|---|---|
| 1 | `ORDER_NUM` | `VARCHAR2(100)` | 是 | 候选订单号 |
| 2 | `ORDER_DATE` | `DATE` | 是 | 候选订单日期 |
| 3 | `ORDER_TYPE` | `VARCHAR2(50)` | 是 | 候选订单类型标签 |
| 4 | `STATE_NAME` | `VARCHAR2(50)` | 是 | 候选订单状态标签 |
| 5 | `BUY_COMPANY_NAME` | `VARCHAR2(500)` | 是 | 候选买方名称 |
| 6 | `SELLER_COMPANY_NAME` | `VARCHAR2(500)` | 是 | 候选卖方名称 |
| 7 | `PRODUCER` | `VARCHAR2(500)` | 是 | 候选生产商 |
| 8 | `PRODUCT_ADDRESS` | `VARCHAR2(500)` | 是 | 候选产地/地址字段 |
| 9 | `PRODUCT_PURCHASE_TYPE` | `VARCHAR2(50)` | 是 | 候选采购类型 |
| 10 | `CATEGORY_NAME` | `VARCHAR2(200)` | 是 | 候选品类 |
| 11 | `PRODUCT_NAME` | `VARCHAR2(200)` | 是 | 候选产品/牌号 |
| 12 | `SALE_COUNT` | `NUMBER(18,4)` | 是 | 候选销售数量 |
| 13 | `NO_SEND_COUNT` | `NUMBER(18,4)` | 是 | 候选未发数量 |
| 14 | `SALE_PRICE` | `NUMBER(18,4)` | 是 | 候选销售单价 |
| 15 | `BALANCE_PRICE` | `NUMBER(18,4)` | 是 | 候选结算单价 |
| 16 | `TOTAL_AMOUNT` | `NUMBER(18,4)` | 是 | 候选订单金额之一 |
| 17 | `COUPON_PRICE` | `NUMBER(18,4)` | 是 | 候选优惠金额 |
| 18 | `COUPON_USE_COUNT` | `NUMBER(18,4)` | 是 | 候选优惠使用数量 |
| 19 | `REAL_TOTAL_PRICE` | `NUMBER(18,4)` | 是 | 候选实际总价之一 |
| 20 | `HAND_PRICE` | `NUMBER(18,4)` | 是 | 候选实付/经手金额之一 |
| 21 | `TRADING_FEE_COUPON_PRICE` | `NUMBER(18,4)` | 是 | 候选手续费优惠金额 |
| 22 | `REAL_TRADING_FEE` | `NUMBER(18,4)` | 是 | 候选实际手续费 |

元数据事实：

- 实际行数：52,436；统计估算行数：52,436；
- 约束：0；索引：0；
- `ORDER_NUM` 唯一值数：52,436；
- `ORDER_DATE` 非空，范围 2024-01-02～2025-12-31。

### 3.2 物流：EXPUSER.LF_CESHI

| 位置 | 字段 | 类型 | 可空 | 安全分类/物理事实 |
|---:|---|---|---|---|
| 1 | `EXPRESS_NUM` | `VARCHAR2(100)` | 是 | 候选运单号 |
| 2 | `ORDER_NUM` | `VARCHAR2(100)` | 是 | 候选订单关联键 |
| 3 | `CATEGORY_NAME` | `VARCHAR2(200)` | 是 | 候选品类 |
| 4 | `PRODUCT_NAME` | `VARCHAR2(200)` | 是 | 候选产品/牌号 |
| 5 | `CUSTOMER_NAME` | `VARCHAR2(500)` | 是 | 候选物流客户 |
| 6 | `TRANSPORT_TONNE` | `NUMBER(18,4)` | 是 | 候选配送量 |
| 7 | `PICK_DATE` | `VARCHAR2(30)` | 是 | 候选提货时间 |
| 8 | `LEAVE_OUT_DATE` | `VARCHAR2(30)` | 是 | 候选出库/离场时间 |
| 9 | `DELIVERY_TIME` | `VARCHAR2(30)` | 是 | 候选送达时间 |
| 10 | `EXP_COMPANY` | `VARCHAR2(500)` | 是 | 候选承运商 |
| 11 | `VEHICLE_NUM` | `VARCHAR2(100)` | 是 | 受字段策略控制的车辆号 |
| 12 | `DRIVER_NAME` | `VARCHAR2(100)` | 是 | 个人信息，默认不输出 |
| 13 | `DRIVER_MOBILE` | `VARCHAR2(50)` | 是 | 敏感电话，禁止进入普通结果/Evidence/模型/报表 |
| 14 | `HOUSE_PERSON` | `VARCHAR2(100)` | 是 | 联系人，默认不输出 |
| 15 | `PERSON_MOBILE` | `VARCHAR2(50)` | 是 | 敏感电话，禁止输出 |
| 16 | `PURCHASER_NAME` | `VARCHAR2(500)` | 是 | 候选采购方 |
| 17 | `CITY_NAME` | `VARCHAR2(200)` | 是 | 候选目的城市 |
| 18 | `COUNTY_NAME` | `VARCHAR2(200)` | 是 | 候选目的区县 |
| 19 | `ADDRESS` | `VARCHAR2(1000)` | 是 | 完整地址，禁止进入普通结果/Evidence/模型/报表 |
| 20 | `SHIP_TO` | `VARCHAR2(100)` | 是 | 候选收货方/目的地；语义待确认 |
| 21 | `CELL_PHONE` | `VARCHAR2(50)` | 是 | 敏感电话，禁止输出 |
| 22 | `EXP_FREIGHT` | `NUMBER(18,4)` | 是 | 候选运价/费用，是否最终成本待确认 |
| 23 | `STATE_NAME` | `VARCHAR2(50)` | 是 | 候选物流状态标签 |
| 24 | `HOUSE_CITY_NAME` | `VARCHAR2(200)` | 是 | 候选始发城市 |
| 25 | `HOUSE_COUNTY_NAME` | `VARCHAR2(200)` | 是 | 候选始发区县 |
| 26 | `ORDER_DATE` | `VARCHAR2(30)` | 是 | 物流侧候选订单日期 |
| 27 | `SALE_PRICE` | `NUMBER(18,4)` | 是 | 物流侧候选销售单价 |
| 28 | `TOTAL_AMOUNT` | `NUMBER(18,4)` | 是 | 物流侧候选订单金额；不得作为销售金额真值 |
| 29 | `SALE_COUNT` | `NUMBER(18,4)` | 是 | 物流侧候选销售数量；不得与配送量混同 |
| 30 | `ADD_TIME` | `VARCHAR2(30)` | 是 | 候选记录创建时间 |
| 31 | `OUT_TIME` | `VARCHAR2(30)` | 是 | 候选出库/离场时间之一 |

元数据事实：

- 实际行数：140,161；统计估算行数：140,161；
- 约束：0；索引：0；
- 唯一 `EXPRESS_NUM`：140,149；唯一 `ORDER_NUM`：69,171。

## 4. 四种业务粒度判定

### 4.1 销售订单头

技术事实：销售表 52,436 行对应 52,436 个唯一 `ORDER_NUM`，当前投影表现为“一行一个订单号”。

限制：源表没有数据库约束/索引来强制唯一，也没有独立 `source_order_id`。只能把 `ORDER_NUM` 作为当前快照中的主键候选，不能自动发布永久业务主键语义。

### 4.2 销售订单商品明细

当前表包含 `PRODUCT_NAME/CATEGORY_NAME/SALE_COUNT/SALE_PRICE` 等商品字段，但仍是一单一行，且没有独立商品明细 ID。当前数据无法证明真实源业务的一张订单只允许一个商品，也不能从该宽表恢复被投影前的全部订单明细。

结论：

- 当前 LF_CESHI 可构造“一订单一条投影商品记录”的验证视图；
- 不能把它宣称为真实 `SalesOrderItem` 明细真值；
- 如 DA-2 需要真实订单商品明细，必须确认上游原始明细表/抽取规则和明细主键。

### 4.3 物流运单

当前 140,161 行只有 140,149 个唯一运单号，存在 12 个超额重复行、4 个重复运单组，单运单最多 4 行。

按非空 distinct 检查，每个运单最多对应 1 个订单、1 个产品、1 个司机、1 个车辆；但重复行仍需明确是完全重复、状态历史还是多次业务事件。在未确认前，不能静默去重或任取一行。

### 4.4 订单与运单关系

| 关系事实 | 结果 |
|---|---:|
| 销售唯一订单 | 52,436 |
| 物流唯一订单键 | 69,171 |
| 双源共享订单键 | 40,623 |
| 多运单订单 | 24,224 |
| 单订单最大运单数 | 50 |
| 单运单最大订单数 | 1 |
| 销售有、物流无的订单键 | 11,813 |
| 物流有、销售无的订单键 | 28,548 |
| 物流未命中销售的记录行 | 32,718 |

当前事实支持“一订单多运单”，不支持一对一假设。物流中还存在没有当前销售记录的订单键，销售中也存在没有当前物流记录的订单键；两类缺失都必须形成 limitation，不能填 0 或标成已完成。

## 5. JOIN 放大审计

按当前共享 `ORDER_NUM` 直接连接：

| 指标 | 结果 |
|---|---:|
| 参与连接的销售订单行 | 40,623 |
| 参与连接的物流行 | 107,443 |
| JOIN 结果行 | 107,443 |
| 单订单最大 JOIN 倍数 | 50 |

因此，以下销售订单头字段绝不能在该 JOIN 后直接 SUM：

```text
TOTAL_AMOUNT
REAL_TOTAL_PRICE
COUPON_PRICE
HAND_PRICE
TRADING_FEE_COUPON_PRICE
REAL_TRADING_FEE
```

正确边界是：

1. 先在销售订单头粒度计算订单金额；
2. 在物流侧先形成唯一运单或经确认的运单事件粒度；
3. 通过去重 `OrderShipmentBridge(order_num, express_num, relation_type, source_snapshot)` 关联；
4. 跨域分析只比较预先聚合且单位一致的量，不复制订单头金额到每个运单行。

`SUM(DISTINCT amount)` 不能修复多个不同订单金额相同、部分履约、多运单或重复事件问题，明确禁止。

## 6. 日期质量

### 6.1 销售日期

| 字段 | 类型 | 空值 | 范围 |
|---|---|---:|---|
| `ORDER_DATE` | `DATE` | 0 | 2024-01-02～2025-12-31 |

### 6.2 物流日期

六个字段均为 `VARCHAR2(30)`：

```text
PICK_DATE
LEAVE_OUT_DATE
DELIVERY_TIME
ORDER_DATE
ADD_TIME
OUT_TIME
```

只读审计按当前观察到的四种 ISO 风格格式做确定性解析；非空值中未发现格式非法项。

| 字段 | 已知缺失/异常 |
|---|---|
| `PICK_DATE` | 140,161 有效、0 空、0 非法；2024-01-01 07:30:00～2025-12-31 15:00:00 |
| `LEAVE_OUT_DATE` | 140,161 有效、0 空、0 非法；2024-01-01 08:42:27～2025-12-31 16:39:36 |
| `DELIVERY_TIME` | 140,147 有效、14 空、0 非法；2024-01-01 13:22:18～2026-05-07 08:46:48 |
| `ORDER_DATE` | 108,954 有效、31,207 空、0 非法；2021-08-11 16:38:08～2025-12-30 16:19:06 |
| `ADD_TIME` | 140,161 有效、0 空、0 非法；2023-12-12 09:11:29～2025-12-30 16:41:32 |
| `OUT_TIME` | 140,161 有效、0 空、0 非法；2024-01-01 08:42:27～2025-12-31 16:39:36 |

规范投影必须：

- 对每个允许格式使用显式、确定性解析；
- 原值缺失保持 `null`，非法值标记异常，不能改成 0 或默认日期；
- 分析使用哪一个日期字段必须由 owner 批准；
- 对 2026 送达时间与 2024～2025 销售范围的跨期关系给出 limitation，不能擅自截断。

## 7. 当前可直接使用与不可直接发布的字段

### 7.1 可作为技术标识候选

以下字段可进入下一步 owner review，但尚未自动获得业务语义：

```text
sales.ORDER_NUM
shipment.EXPRESS_NUM
shipment.ORDER_NUM
sales.ORDER_DATE
shipment.PICK_DATE / LEAVE_OUT_DATE / DELIVERY_TIME / ADD_TIME / OUT_TIME
```

### 7.2 默认禁止输出的字段

```text
DRIVER_NAME
DRIVER_MOBILE
HOUSE_PERSON
PERSON_MOBILE
ADDRESS
CELL_PHONE
```

车辆号 `VEHICLE_NUM` 仅在字段策略明确允许时输出。地址类字段不得通过别名、Evidence 原始行、模型上下文或报表明细绕过。

### 7.3 不得直接发布为指标/维度

以下字段只有名称候选，必须等待业务确认：

```text
TOTAL_AMOUNT / REAL_TOTAL_PRICE / HAND_PRICE
SALE_COUNT / NO_SEND_COUNT / TRANSPORT_TONNE
STATE_NAME（销售、物流）
BUY_COMPANY_NAME / CUSTOMER_NAME / PURCHASER_NAME / SHIP_TO
EXP_FREIGHT
SALE_PRICE / BALANCE_PRICE
```

## 8. 一次性 owner 确认清单（阻塞 DA-2～DA-8）

请对下列事项给出明确、可版本化的决定；字段名观察不能代替业务批准。

1. **销售订单头粒度**：`ORDER_NUM` 是否在真实业务中永久唯一？当前 LF_CESHI 是订单真值表还是已聚合导出表？
2. **销售商品明细**：真实明细源表/抽取规则是什么？一单多商品如何表示？明细主键是什么？
3. **物流运单粒度**：同一 `EXPRESS_NUM` 的 2～4 行是重复、状态历史还是事件明细？应保留哪种粒度？
4. **订单—运单关联**：是否只允许精确 `ORDER_NUM` 关联？一个运单是否可能跨多个订单？取消/重发/拆单如何表示？
5. **销售总额**：默认使用 `TOTAL_AMOUNT`、`REAL_TOTAL_PRICE`、`HAND_PRICE` 还是其他字段？优惠与手续费如何处理？
6. **实际应付金额**：它与销售总额的业务差异及对应字段是什么？
7. **销售数量单位**：`SALE_COUNT` 的单位从哪里取得？不同产品是否同单位或存在换算表？
8. **配送量单位**：`TRANSPORT_TONNE` 是否始终为吨？能否与 `SALE_COUNT` 直接比较？
9. **销售状态**：`STATE_NAME` 哪些标签计入销售、完成、取消？状态历史还是终态？
10. **物流状态**：`STATE_NAME` 哪些标签计入已发、已出库、已送达、取消？
11. **客户维度**：`BUY_COMPANY_NAME`、`CUSTOMER_NAME`、`PURCHASER_NAME`、`SHIP_TO` 分别代表谁？默认“客户”是哪一个？
12. **日期用途**：销售 `ORDER_DATE`、物流 `ORDER_DATE/PICK_DATE/LEAVE_OUT_DATE/OUT_TIME/DELIVERY_TIME` 分别用于哪些分析？`LEAVE_OUT_DATE` 与 `OUT_TIME` 的区别是什么？
13. **运价/成本**：`EXP_FREIGHT` 是报价、应付、实付还是最终物流成本？是否包含税费/附加费？
14. **重复与缺失策略**：重复运单的确定性去重键、优先级与冲突结果是什么？无物流销售订单和无销售物流记录如何分类？
15. **敏感字段**：除电话和完整地址外，司机姓名、联系人、车辆号的角色级输出政策是什么？

在第 5～10、12～14 项确认前，不得启用销售金额、销售/配送数量差异、履约率、出库/运输时效、承运商费用或价量组合指标。

## 9. 当前技术缺口

1. `scripts/reconcile_lu_lf_test_tables.py profile/plan/analytics` 仍使用旧列 `ORDERNUM/ORDERNUMS`，当前只读运行返回 `ORA-00904`；只能保留 `probe/schema` 作为局部元数据工具。
2. `apps/api/scripts/seed_lf_ceshi_analytics_db.py` 及历史 snapshot/reconciliation SQL 仍引用旧列，需要在业务语义批准后重写；不能用旧 SQLite 快照冒充当前 Oracle。
3. 当前 Query Catalog 主要指向 `OR_ORDER/EP_EXPRESSORDER` 受管 lookup，不包含本阶段所需的当前 LF_CESHI 分析 Query IDs。
4. 当前 `DataProfile` 只有笼统 `validation_snapshot` provenance hash，没有销售/物流两源各自的 schema version、cutoff、范围、行数和 snapshot hash。
5. `OracleSqlExecutor` 虽接收 `readonly` 配置概念，但 factory/adapter 未把它落实为显式只读事务；query timeout/cancel 与源端行数上限也未满足 DA-3 验收。
6. 当前销售宽表模型不能表达真实订单头和多商品明细；当前物流行也不能在未确认重复语义前直接等同唯一运单。
7. 现有受管明细 Query Catalog 仍指向旧数据域 `DISSUSER.OR_ORDER/OR_ORDERPRODUCT` 与 `EXPUSER.EP_EXPRESSORDER`；这些表与当前 2024～2025 `LF_CESHI` 分析源用途不同，不能混接。

### 9.1 旧明细表补充事实

- `DISSUSER.OR_ORDER`：79 列、38,142 行、38,142 个唯一订单，日期 2017-11-01～2022-06-06；
- `DISSUSER.OR_ORDERPRODUCT`：56 列、38,142 行，`ORDERPRODUCTID` 主键、`ORDERID` 外键指向订单头；
- 旧样本当前恰好一单一商品行，但真实模型仍是订单头到明细，不能据此把规范合同固定为一对一；
- 物流明细域还存在司机、车辆、运输、发货商品等子表；不能把它们的关系无条件套到当前扁平 `LF_CESHI`。

## 10. 架构门禁

DA-5 计划同时引入或改变 `BusinessAnalysisIntent`、`BusinessQueryPlan`、Evidence 元数据、Analysis 输出和 Delivery 图表，跨越两个以上层间合同。依据五层 ADR，这需要先形成并由 owner 审批新的 ADR，明确复用还是版本化扩展现有：

```text
RoutePlan / AnalysisDirectiveV1
ExecutionPlan / ToolResultEnvelope
GovernedEvidenceBundle
AnalysisOutputEnvelopeV1 / VerifiedAnalysisSnapshotV2
DeliveryPlanV1 / AnswerView
```

在 owner 批准本文件第 8 节业务语义和上述 ADR 前，本阶段按用户计划要求停止，不进入 DA-2 运行时实现、指标发布、履约计算或报告 Goal 接线。

## 11. 只读动作与结果

| 动作 | 结果 |
|---|---|
| 双库 `probe` | PASS：两个 current schema 均连通、thick、read-only |
| 双库 `schema` | PASS：读取当前表、列、类型、约束、行数 |
| 固定只读粒度/重复/JOIN/日期聚合 | PASS：得到本报告第 3～6 节事实 |
| 历史 `profile` | EXPECTED FAIL：`ORA-00904: ORDERNUM`，证明脚本与当前列不兼容；事务 rollback |
| DDL/DML 检查 | PASS：0 DDL、0 DML、0 COMMIT、0 源数据修改 |
