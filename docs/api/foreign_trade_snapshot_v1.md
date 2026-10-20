# 外贸离线观察快照 v1

合同源：`apps/api/app/schemas/foreign_trade.py` 与
`packages/shared-types/src/foreignTrade.ts`。

`GET /api/data/foreign-trade/snapshot` 要求正式管理员会话和
`FF_V2_FOREIGN_TRADE_DASHBOARD_V1=true`。不接收查询参数或数据路径。
返回 `{request_id, trace_id, snapshot}`，来源固定 `foreign_trade_local`，
快照 schema 为 `foreign-trade-snapshot.v1`。禁用缓存，不支持公开静态文件地址。

快照包括源文件/规则/快照哈希、处理时间、来源日期范围、总记录数与四个互斥分区。
分区包含记录数、缺失日期/身份数、可识别采购方数、跨月活跃采购方数、月度记录、
前 100 个候选及来源国前 8 项。名单不代表完整客户库；跨分区的采购方不能相加去重。
采购方包含身份分组依据、物流名称提示、首次/末次日期、活跃月数、记录数、
关联供应方数、月度记录和最近三条来源证据。缺失日期用 null，不以零代替。

错误：未登录 401；缺少管理员能力/权限变化 403；开关关闭、未预处理、快照损坏、
配置缺失或审计失败 503。错误正文不泄漏本地路径、原始记录或内部异常。
schema 拒绝额外字段，分区守恒校验失败拒绝交付。

该合同承载离线机器候选观察，不承载五层运行时已验证 Analysis 输出；
不能自动接入 Agent、报告或正式统计。边界和口径见
[实施决策](../decisions/2026-10-20-foreign-trade-offline-dashboard-v1.md)。
