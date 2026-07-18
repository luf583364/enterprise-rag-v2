# AgentRun 第一阶段 Smoke 授权与来源边界

**状态：已确认（2026-07-17）**

本决定是 AgentRun 主路由的第一阶段业务语义来源。它只适用于 Smoke 验证环境；不授权连接客户生产数据库，也不改变既有 Catalog、row policy、field policy 或导出限制。

## 1. 授权模型

授权分为两层：角色能力白名单决定可调用的能力；数据范围与字段策略决定结果中允许出现的行、列和导出内容。任何角色（包括 `admin` 和内部 `system`）都不得绕过 `row_filters`、`role_fields`、敏感字段策略、导出上限和审计。

`system` 是后台任务身份，不是客户可登录角色。报告、导出和 Outbox 必须继承发起用户的权限快照或服务端批准的数据范围。

| 能力 | viewer | analyst | admin |
|---|---|---|---|
| `knowledge_search` | 已授权知识库 | 已授权知识库 | 已授权知识库 |
| `business_lookup` | 禁止 | 授权范围内 | 授权范围内，仍受数据策略约束 |
| `descriptive_analytics` | 仅汇总 | 完整描述性分析 | 仍受数据策略约束 |
| `report_generation` | 仅查看已授权报告 | 本人权限范围内 | 生成和管理报告 |
| `export_report` | 禁止 | 汇总导出；明细需 `export_detail` | 明细仍需数据权限 |
| `audit_console`、Bad Case、映射和 Source Binding 配置 | 禁止 | 禁止 | 允许 |

所有角色均禁止任意 SQL 和数据库写操作。

### 字段与导出底线

- `viewer`：可看授权范围内销售额、订单数、趋势、同比、环比、区域/产品系列汇总；禁止精确订单、订单明细、完整客户名、客户 Top N、单价、导出和正式报告。
- `analyst`：可做授权范围内查询/分析/报告、汇总 PDF/XLSX、分页明细；订单级完整明细导出默认禁止，只有显式 `export_detail` 才可尝试，且仍经过数据策略、行数、文件大小和审计。
- `admin`：是平台控制面管理员，不是业务数据超级用户；没有已授权业务范围时，仍不能查看客户、价格或订单明细。

## 2. 已启用来源

| 类型 | ID | 状态 | 用途 |
|---|---|---|---|
| 知识库 | `kb_default` | `enabled` | 当前知识检索 |
| 分析来源 | `sales_smoke` | `enabled` | 描述性分析与报表验证 |
| 客户生产销售库 | `customer_sales_prod` | `draft` | 禁止查询，等待独立生产启用 Gate |
| 其他知识库、客户数据库 | — | `draft` / `disabled` | 不参与第一阶段联合分析 |

第一阶段只允许一个知识源和一个分析源：`kb_default + sales_smoke`。

## 3. 实体范围

启用：`company`、`product_series`、`customer`、`region`、`order_id`，以及辅助槽位 `time_range`、`comparison_frame`。

暂缓：具体 SKU/牌号/规格、跨库品牌/型号、销售人员、渠道、仓库、项目、供应商、生产线、库存实体和复杂客户别名归并。

实体值仅在拥有稳定 `entity_id`、确认标准名和别名、明确来源、可映射至 `kb_default` 或 `sales_smoke`、以及适用权限范围时才可标为 `enabled`。未确认值为 `draft`：不得进入正式路由或联合分析，不得模糊猜测，必须澄清。

## 4. 实施约束

1. 主路由读取本决定生成的版本化授权/来源/实体注册表；未经批准的能力、来源、实体一律 fail closed。
2. 当前 `FF_V2_SHARED_CONTEXT_TOOL` 与后续主路由开关默认关闭；启用前须完成注册表加载、角色映射和回归。
3. `customer_sales_prod` 在字段映射、只读视图/Catalog、DBA 索引评估、数据权限和生产黄金题对拍全部通过前不得由任何代码路径使用。
