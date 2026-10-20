# 物流月度指标复用受控数据服务 v1

日期：2026-10-20（Asia/Shanghai）。负责人明确要求按销售方式接入物流，并确认本批仅开放月度发货票数与月度发货量，供 Agent 与 BI 使用。

## 决定与边界

复用 2026-10-19 的受控数据服务、canonical 来源/规则授权和既有 LF 五层运行时。
不新增连接器、执行链、数据库表或业务口径。新增入口是 Query Routing 的结构化请求适配，
Execution 仍调用既有 `shipment_count_by_outbound_month` 和
`delivery_quantity_total_by_outbound_month`；Evidence、Analysis、Delivery 合同保持原样。

来源固定为 `logistics_lf_2024_2025`，由既有 `express_db` 只读配置及精确 LF Profile、Binding、DQ Gate 闭包解析。
月归期使用已批准的实际出库时间；有效状态、去重、冲突排除和 1900 日期处理继续由冻结目录决定。
不开放运单明细、司机/客户筛选、运费成本、物流标准报表或销售物流联表。

## 合同与调用方

- 新增 `logistics-data-query.v1` 和 `logistics-data-result.v1`，请求只允许
  `shipment_count`、`delivery_quantity_total`。沿用完整月、2024–2025、definition hash 及额外字段拒绝规则。
- `POST /api/data/logistics/query` 与销售端点共用 HTTP 审计、当前权限和交付前复核实现。
  原销售 schema 和端点继续只接受三个销售指标。
- `StructuredDataQueryEnvelopeV1.data_query` 接纳新的显式版本请求；其 canonical hash 绑定完整请求，
  仍无聊天记忆。授权和 Evidence subject 必须取同一 `select_lf_metric_request` 结果，不能沿用 sales subject。
- Agent 仅将完整单目标、获批物流指标投影到原 LF 路径；原业务标识、知识选择、时间解析、多目标和报告边界继续生效。
- `/logistics-bi` 复用现有筛选、取消、结果身份验证及撤权清理组件，以独立参数选择物流目录和物流 schema。
  负责人进一步选择双指标总览：一次请求两项当前获准指标，分别渲染原 Delivery 总量、月度趋势、
  明细与来源限制，不在前端汇总。任一请求失败或任一规则撤权/定义变更，清除整批结果。
  共享 Analysis 节点按现有 `SALES_METRICS` 限定销售摘要，物流不套用销售描述统计。
- 规则管理复用 Query Catalog、来源/规则求交、CAS、有效期与不可变审计；不自动新增个人或部门 grants。
  正式受保护 super_admin 的全量权限仍由现有 canonical resolver 决定。

## 开关、故障和回退

`FF_V2_CONTROLLED_LOGISTICS_DATA_V1` typed 默认 false；本地 `.env` 与 local YAML 为 true，
example 两面为 false。依赖 `FF_V2_CONTROLLED_DATA_API_V1` 及其所有前置门禁，修改后需重启 API。

关闭并重启：停止物流 HTTP 和新 V2 物流投影；没有物流规则历史时恢复原有物流兼容行为。
存在物流规则状态、grant 或访问审计后，保留物流规则注册和全部当前权限 guard，来源标为未就绪，
禁止通过旧 Agent、工具、历史 Analysis 或报告绕过先前收紧。销售配置独立判定，不被物流源缺失影响。
缺配置、发布资产失效、schema 漂移、拒权、审计失败、超时或取消沿既有明确拒绝/失败语义处理。

验证与实际运行状态见 [实施记录](../reports/2026-10-20-controlled-logistics-data.md)。
