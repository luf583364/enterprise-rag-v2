# 受管订单范围查询：参数、字段粒度和证据交接

状态：2026-10-17 负责人已明确回复“同意按该 ADR 实施”。字段核对答复已记录；
它确认了下述字段事实，不等于所有采购口径、数据质量或运行数据档案已经获确认。
目录依赖回答的另一个 ADR 已批准，本提案不重复申请该批准。

## 实际缺口和最小范围

`GoalExecutionResolver.resolve_goals` 对数据库 `is_record_range` 返回 unavailable；
`CurrentGoalDatabaseQueryAccess.require_current` 只接受一个 RD 销售订单号；
`sql_builder._slot_params` 未消费订单时间范围；`GoalBusinessLookupTool` 未传递请求字段。
`build_goal_business_evidence` 重建的是同一个旧查询，不能只放宽执行入口。
现有 `BusinessRecordsPayload` 是单表标量行，未声明订单头与商品明细的关系和粒度。

因此仅修改提示词、往 standalone_query 追加日期、放开 RD 校验或传 requested_fields，
均不能证明牌号、时间和字段实际被查询消费。新能力继续挂在原五层链与业务查询扩展点；
复用 Query Catalog、DbService/只读 SQL 执行器、授权复核、预算、取消和引用，不另建 Agent。

## 负责人提供的字段证据

本表来源是负责人本轮提供的只读 Oracle 核对结果；本窗口没有独立重连 Oracle 复验。
表 owner 均为 `DISSUSER`。验收表与原始业务表分属不同数据档案。

| 含义 | LF_CESHI 验收表 | 原始业务表 | 约束 |
| --- | --- | --- | --- |
| 产品名称/本次牌号检索 | PRODUCT_NAME | OR_ORDERPRODUCT.PRODUCTNAME | 按已确认产品名称精确匹配；不能与产品 ID 混用 |
| 产品标识 | 未确认独立 ID | OR_ORDERPRODUCT.PRODUCTID / PRODUCTCODE / PRODUCTSKU | 分别保留 ID、编码、SKU 含义 |
| 订单/销售日期 | ORDER_DATE | OR_ORDER.ORDERDATE | 销售订单归期；不能替换为付款、发货或交期 |
| 销售数量 | SALE_COUNT | OR_ORDERPRODUCT.SALECOUNT | 单位未确认，不能标“吨”等单位 |
| 销售单价 | SALE_PRICE | OR_ORDERPRODUCT.SALEPRICE | 币种未确认，不能默认人民币 |
| 销售订单总额 | TOTAL_AMOUNT | OR_ORDER.TOTALAMOUNT | 订单头粒度；不是该产品明细金额，不得按明细重复累加 |
| 成交方式 | 未确认 | 未确认 | ORDER_TYPE/ORDERTYPE 仅订单类型，禁止替代 |
| 采购单价 | 未确认 | 未确认 | PR_SKUS.COSTPRICE 仅成本候选，不证明成交时采购价格；BALANCEPRICE 不可替代 |
| 采购总额 | 未确认 | 未确认 | REALTOTALPRICE 已批准为实际应付金额；不得改名或用成本×数量补算 |
| 交期 | 本次答复未确认 | 本次答复未确认 | 继续标记缺少已确认字段，不借用订单日期 |

已确认关联：`OR_ORDER.ORDERID = OR_ORDERPRODUCT.ORDERID`。
现有原始销售明细质量观察模板使用 `OR_ORDERPRODUCT.ORDERPRODUCTID` 作为明细键，
但这不证明当前目标产品的键唯一、父订单完整或日期可用；执行准入仍须核验。

负责人提供的计数：原始 PRODUCTNAME 精确匹配 T03 为 7 行，LF_CESHI 为 0 行；
LF_CESHI 日期范围为 2024-01-02～2025-12-31。原始 7 行的日期和关联完整性未验证。
这些是验收线索，不作为程序常量、特殊路由或最终答案证据。

## 拟批准的合同差异

1. **Query Routing → Execution 参数。** 沿既有 `business.order.lookup` Goal 增加内部
   `OrderRangeQueryV1`：逻辑源及 data-profile/version 引用、选择器类型和值、
   `period_start`/`period_end_exclusive`、请求逻辑字段 ID、原 Goal/槽位及参数 hash。
   首批只实现已确认的产品名称选择器，不把任意 ID/SKU 强制当名称。
   时间从同一 Goal 的确定性时间解析结果产生，复核原 time_scope 指纹；缺条件沿原 pending。
   不允许模型传物理表名、列名、SQL、权限或替代数据源。
2. **Execution → Evidence 结果。** 新显式 `OrderRangeRecordsPayloadV1`，包含唯一订单头、
   商品明细及其订单引用、请求参数 hash、查询/catalog/profile 版本、缺失逻辑字段和固定限制码。
   复用原工具结果 envelope。目录中单独声明稳定范围能力与该输出类型，绑定适配器复用原
   DbService 和 SQL 执行控制；原 RD 工具声明及 `business_records.v1` 不变。
3. **Evidence → Analysis。** 新版本业务 Evidence 对范围载荷验证参数、实际源、授权、
   字段策略、行键、关联和日期；禁止重复订单头、孤儿/歧义关联、跨档案或越界行。
   不用“结果中的日期看起来正确”代替查询参数闭合。现有 Evidence v1 保持单笔行为。
4. **Analysis → Delivery。** 显式版本的业务分析输出保留订单头/明细关系与原引用。
   只做已准入值的投影，不计算采购价、明细销售金额或总和。Delivery 每个订单只呈现一次
   订单总额，再列产品明细；明确“订单总额包含该订单其它商品，并非所选产品金额”。
   未确认字段逐项显示缺失，币种和数量单位未确认分别提示。
   前端只渲染原受控表格/区块与引用，不从文本推断分组或业务语义。

上述内部版本不得改变原 v1 的含义；公开 SSE 无需新增字段。若实现发现需要公开 DTO，
必须同步既有五处合同和回归，不把内部授权/物理字段证明发送给浏览器。

## 数据源、SQL 和失败规则

- 首批模板只绑定原始销售 Oracle 的独立 operational profile；不得让 LF 验收请求查原始表，
  也不得在 LF 无结果时切到原始表或知识库。源与 profile 不匹配时明确 unavailable。
- 查询模板固定为已核验表及关联。产品名称、开始日期、排他结束日期仅做参数绑定；
  条件为 `p.PRODUCTNAME = :product_name`、`o.ORDERDATE >= :period_start`、
  `o.ORDERDATE < :period_end_exclusive`。按订单业务日期解释，不擅自作 UTC 偏移。
- 在同一受管读取中验证原范围候选的父订单唯一性、日期可用性与明细键；缺日期/孤儿关联
  不能被普通 inner join 或日期 WHERE 静默过滤成“没有记录”。复用现有质量观察谓词，
  不扫描无权产品或返回其它租户数据。质量证明不足时返回固定原因，不输出不完整全量结论。
- 保留实际只读数据库、角色、资源、行列政策与 SQL 前后授权复核；按原 budget 限制超时、
  行数和字节数。超限明确结果不完整或拒绝，不截断后宣称返回全部销售记录。
- 采购字段和成交方式的缺失不授权新的 PR_SKUS JOIN；本批不扩展数据范围。
- 当前普通订单交付漏显 `missing_fields` 的问题已独立修复，不依赖本提案。

## 开关、回退和改动位置

拟增加默认 false 的 `FF_V2_GOVERNED_ORDER_RANGE_LOOKUP_V1`，独立于已上线的文件范围查询；
依赖原订单查询、范围槽位、企业授权及有效的 operational 源绑定。批准实施后按根 AGENTS
补齐 `.env`、`.env.example`、local/example YAML 中文说明、代码依赖与四面测试。
本地验证意图设 true 仍不能绕过源绑定；未具备原始源前提的请求保持 unavailable。
开关关闭并重启回到本轮数据库范围 unavailable、原 RD 与文件路径照常的行为，不删除数据。

改动局限于既有 resolver/compiler、数据库授权适配、受管 catalog/参数构建、业务
Evidence/Analysis/Delivery 及相邻 DTO/测试/文档；不增加第二个调度器、记忆库或数据库表。
QR-2 多项条件更新仍按原计划另批处理，本提案不伪装成已完成它。

## 验证和负责人审查点

- 至少两个不同产品、不同日期边界、同订单多明细和多订单；无 T03 专项分支。
- 证明 SQL 实际收到产品及起止参数，字段投影和缺失项与请求逐项对应。
- 空值日期、孤儿/重复父键、重复明细键、预算/取消/超时、未知字段明确终止或降级。
- LF/operational 不互换；跨用户、源版本变化、撤权、字段越权、参数被替换均拒绝。
- 完整 Query → 澄清 → 查询 → Evidence → Analysis → 引用交付及关闭回退；旧 RD 回归。
- 独立真实验收再核对原始 7 行的日期、关联与页面结果，合成用例不充当真实业务验收。

批准范围：以上确认字段、双粒度结果和独立源绑定的内部合同扩展。
批准实施不等于运行数据档案切换或真实业务验收通过。
