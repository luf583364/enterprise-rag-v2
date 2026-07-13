```text
warning: unable to access 'C:\Users\19161/.config/git/ignore': Permission denied
warning: unable to access 'C:\Users\19161/.config/git/ignore': Permission denied
On branch main
Your branch is up to date with 'origin/main'.

Changes not staged for commit:
  (use "git add <file>..." to update what will be committed)
  (use "git restore <file>..." to discard changes in working directory)
	modified:   apps/api/app/api/admin.py
	modified:   apps/api/app/api/documents.py
	modified:   apps/api/app/application/chat_service.py
	modified:   apps/api/app/application/container.py
	modified:   apps/api/app/application/ingestion_service.py
	modified:   apps/api/app/domain/retrieval/chunker.py
	modified:   apps/api/app/domain/retrieval/planner.py
	modified:   apps/api/app/infrastructure/persistence/tables.py
	modified:   apps/api/app/infrastructure/vector/base.py
	modified:   apps/api/app/infrastructure/vector/memory_store.py
	modified:   apps/api/app/infrastructure/vector/sqlite_store.py
	modified:   apps/api/app/schemas/chat.py
	modified:   apps/api/app/tests/test_admin.py
	modified:   apps/api/app/tests/test_ingestion.py
	modified:   apps/api/app/tests/test_persistence_sqlite.py
	modified:   apps/api/app/tests/test_retrieval_answer.py
	modified:   apps/api/app/tests/test_retrieval_infra.py
	modified:   apps/api/config/application.example.yaml
	modified:   apps/web/src/router/index.ts
	modified:   apps/web/src/views/KnowledgeView.test.ts
	modified:   apps/web/src/views/KnowledgeView.vue
	modified:   packages/shared-types/src/chat.ts

Untracked files:
  (use "git add <file>..." to include in what will be committed)
	apps/api/alembic/versions/20260713_0002_add_workspace_mode.py
	apps/api/app/application/business_service.py
	apps/api/app/domain/analytics/
	apps/api/app/domain/workspace/
	apps/api/app/tests/test_metric_dimension_registry.py
	apps/api/app/tests/test_sales_smoke_dataset.py
	apps/api/app/tests/test_workspace_foundation.py
	apps/api/data/
	apps/api/scripts/
	apps/api/tests/
	apps/web/src/views/BusinessView.test.ts
	apps/web/src/views/BusinessView.vue
	docs/plans/
	docs/reports/business-workspace/

no changes added to commit (use "git add" and/or "git commit -a")
```

# Business Workspace Batch 2 阶段报告

## 1. 范围与实现结果

本批只实现 Sales Semantic Layer + Database Analytics Readiness。未执行
`git add`、`git commit` 或 `git push`，未修改 P9 治理栈、前端、
`application.local.yaml`、现有生产 Query Catalog 条目或生产连接配置。

轨道 A 已完成：

- `CanonicalSalesRecord` 使用源无关字段；金额、数量和价格均为 `Decimal`，二进制
  `float` 输入被拒绝。
- Metric/Dimension Registry 已包含 Smoke `ready` 与生产
  `pending_owner_confirmation` 状态；`avg_order_value` 固定为
  `sum(sales_amount) / count_distinct(order_id)` 的 derived 指标。
- `quantity_unit` 独立建模；无换算表时拒绝跨单位聚合，按单位分组允许。
- 固定种子、幂等重建的独立 SQLite Smoke Dataset，含必填拒绝审计表、unknown
  bucket、多单位、取消订单和日期边界。
- 黄金 fixture 的 expected facts 全部由 Smoke SQLite 直接 SQL 计算，并以字符串
  序列化 Decimal；含 unknown bucket、单位分组和跨单位拒绝负例。
- `TimeRange`/`ComparisonType` 基础契约与固定时区 `Asia/Shanghai` 已落地。

轨道 B 仅交付纸面与纯契约：

- `SourceFieldMapping`/`SalesSourceBinding` 只含 Pydantic 数据结构和状态校验，
  draft 示例的全部字段均未映射、`confirmed_by_owner=False`。
- 没有 `sales_adapter.py`，没有 DB driver import、I/O、生产 SQL 或生产连接调用。
- 字段调查表为全空白下发版，不把当前 catalog 中的观察字段冒充已确认映射。

Batch 2 代码/数据文件：

- `apps/api/app/domain/analytics/__init__.py`
- `apps/api/app/domain/analytics/sales_model.py`
- `apps/api/app/domain/analytics/metric_registry.py`
- `apps/api/app/domain/analytics/dimension_registry.py`
- `apps/api/app/domain/analytics/source_binding.py`
- `apps/api/app/domain/analytics/time_model.py`
- `apps/api/scripts/seed_sales_smoke_db.py`
- `apps/api/tests/fixtures/sales_smoke/golden_questions.json`
- `apps/api/app/tests/test_sales_smoke_dataset.py`
- `apps/api/app/tests/test_metric_dimension_registry.py`
- `apps/api/app/tests/test_source_binding_contract.py`
- `apps/api/data/sales_smoke.db`
- `apps/api/config/application.example.yaml`：仅在现有 catalog 之前增补默认关闭的
  `analytics` 示例配置；现有 catalog 字节未改。
- [batch2_field_mapping_survey.md](batch2_field_mapping_survey.md)

工单卡壳规则要求追加了 `docs/reports/BLOCKERS.md`；原因见第 9 节。

## 2. Smoke Dataset 统计摘要

| 项目 | 结果 |
| --- | --- |
| 文件 | `apps/api/data/sales_smoke.db`（独立 SQLite） |
| 固定随机种子 | `20260713` |
| 接受行 / 必填缺失拒绝行 | 192 / 5 |
| 时间跨度 | 2024-01-01 至 2025-12-31，共 24 个月 |
| 区域 / 产品 / 客户基数 | 4 / 6 / 24 |
| 取消订单 | 11 |
| unknown 客户 / 产品 / 区域 | 5 / 4 / 4 |
| quantity 有值但 unit 缺失 | 6（不参与数量聚合） |
| 数量单位 | `piece`、`ton` |
| 边界日期 | 2024-02-29、2024-12-31、2025-01-01、2025-12-31 |
| 内容 SHA-256 | `03f9fbcb49ebe0f2d74c822b4a8cfd54d3e646fd33c4fb877e2f24e3075d4218` |

必填字段 `sale_date/order_id/sales_amount/order_status/company_id` 各有一个拒绝
样本，拒绝原因和原始 payload 进入 `sales_rejected_rows`，未静默丢弃或猜测填充。
Smoke 有效订单口径明确为 `order_status='completed'`，只服务测试；生产状态口径仍待
Owner Matrix #3 签字。

## 3. 黄金问题 expected facts

| 问题 | SQL 真值（Decimal 字符串） |
| --- | --- |
| 2025-12 销售额 | `33775.89` CNY |
| 2025-12 订单数 | `7` |
| 最近 12 个月趋势 | `27887.51, 30897.46, 21018.93, 26874.07, 24755.52, 27685.94, 37923.30, 22087.71, 32689.00, 23646.78, 26844.39, 33775.89` |
| 2025-12 同比 / 环比 | `8.16%` / `25.82%` |
| Top 1 客户（Top 10 完整值见 fixture） | `C010 / Customer 10 / 35087.18` |
| 2025-12 区域占比 | East `34.72%`、North `17.40%`、South `27.71%`、West `20.17%` |
| 环比下降最多产品 | `P300 / Resin A / -11448.28` |
| unknown 区域金额 / 占比 | `未知区域 / 8603.64 / 1.33%` |
| 完成订单数量按单位分组 | `piece=1426.000`、`ton=2528.000` |
| 数量有值但单位缺失的排除行 | `6` |
| 跨单位无换算表负例 | `cross-unit quantity aggregation requires a conversion table` |

## 4. Database Analytics Readiness：访问限制层 ①-⑧ 审计

本节只读核实当前代码/配置，没有修改下列任何文件。

| 层 | file:line | 当前行为与分析字段拦截效果 |
| --- | --- | --- |
| ① Catalog SQL 投影 | `apps/api/config/application.example.yaml:342-370` | 当前 `sales_order_detail` 是按订单号查单条明细，投影订单/状态、多个日期候选、客户文本、`SHIPTO` 与金额；没有数量、单位、产品 ID/名称或结构化区域列，也没有可做时间范围聚合的查询形状。日期虽已投影，但尚未确认哪个字段绑定 `sale_date`。|
| ② `result_fields` | `apps/api/config/application.example.yaml:371-388`; `apps/api/app/domain/db/sql_builder.py:61-68`; `apps/api/app/domain/db/result_formatter.py:16-35` | Catalog 声明转成 `SqlQuery.columns`，formatter 只按列数投影并报告缺字段，不猜列。SQL 即使新增列，未同步 `result_fields` 也不会形成正确 DTO 列映射。|
| ③ `role_fields` | `apps/api/config/application.example.yaml:357-362`; `apps/api/app/domain/db/sql_builder.py:57-68`; `apps/api/app/domain/db/result_policy.py:29-33` | 机制可按角色生成 `allowed_fields` 并在结果策略中裁列；当前 sales 条目的示例配置被注释，尚无生产字段级授权。价格、客户、区域等分析列必须先完成 #9 权限签字并配置，不能默认放行。|
| ④ `row_filters` | `apps/api/config/application.example.yaml:354-356`; `apps/api/app/domain/db/catalog.py:121-139`; `apps/api/app/domain/db/sql_builder.py:47-50` | Catalog 会校验并由 builder 追加角色行过滤；当前 sales 条目只有注释示例，生产没有公司/区域/销售人员行隔离配置。分析范围查询在配置前不得启用。|
| ⑤ 条目 `max_rows` | `apps/api/config/application.example.yaml:363`; `apps/api/app/domain/db/sql_builder.py:65` | 当前销售明细条目上限为 1，并传入 `result_limit`。它只能满足单订单详情，不能承载趋势/Top N/分组结果。新分析条目需逐项批准合理结果上限。|
| ⑥ Executor/fetch 上限 | `apps/api/app/core/app_config.py:59-72`; `apps/api/app/infrastructure/db/oracle_executor.py:83-90`; `apps/api/app/infrastructure/db/mysql_executor.py:66-72` | 配置默认 `max_rows=20`，但两个生产 executor 均 `fetchall()`；数据库执行/拉取阶段没有用 `result_limit` 截断。当前截断发生在后置策略层，不能限制生产聚合 SQL 成本或网络拉取量，DBA 必须在启用前评估 SQL/索引并要求 SQL 级行数保护。|
| ⑦ API DTO / 结果策略 | `apps/api/app/domain/db/models.py:18-23`; `apps/api/app/domain/db/result_policy.py:11-48`; `apps/api/app/schemas/events.py:89-93` | `DbResultDTO` 与冻结的 `TableEvent` 都是通用 columns/rows；策略负责后置截断、脱敏和字段裁剪。新增分析值必须在进入 API 前完成 Decimal 字符串序列化并通过同一权限策略，不能在前端重建第二套口径。|
| ⑧ 前端 TypeScript 映射 | `packages/shared-types/src/events.ts:67-72`; `apps/web/src/api/chat.ts:121-134`; `apps/web/src/components/DynamicResultTable.vue:1-17,21-47` | Table 类型接受通用 `string[]/unknown[][]`，API 映射把列名转字符串，表格按列索引展示并将单元格 `String()` 化；当前没有销售字段白名单或语义映射。后续若增加报表专用 DTO/标签，必须同步冻结契约链路；本批不改前端。|

结论：要暴露数量、产品、区域和经签字的业务日期，至少需要在后续独立小批次中完成
`SalesSourceBinding` 确认、受审计的 catalog SQL/只读视图、`result_fields`、
`role_fields`、`row_filters`、SQL/DBA 成本与行数保护、结果策略/Decimal 序列化以及
前端字段展示核验。不能只增加 SELECT 列。新 catalog SQL 还必须通过
`apps/api/app/domain/db/catalog.py:98-129` 的 `_validate_catalog_sql` 校验。

## 5. 字段映射调查表

空白下发版：[batch2_field_mapping_survey.md](batch2_field_mapping_survey.md)。

它覆盖 `CanonicalSalesRecord` 全部 20 个字段，真实 Oracle 列名、类型和签字列均为空；
金额、日期、状态、数量/单位分别标注 Owner Matrix #1/#2/#3/#4。调查表完成前，draft
绑定不会被消费，也不能转为 `owner_confirmed` 或 `enabled`。

## 6. Owner Decision Matrix 状态（9 项）

| # | 决策项 | 当前状态 |
| --- | --- | --- |
| 1 | 销售额金额字段与含税/业务口径 | 调查表已下发，待业主/DBA 签字。|
| 2 | 统计用单一业务日期 | 调查表已下发，待确定下单/审核/出库/开票/回款日期并签字。|
| 3 | 有效订单状态集合 | 调查表已下发，待状态码表与取消/退款/冲销规则签字。|
| 4 | 数量单位与换算 | “源库有数量”已决策；真实列/单位码/换算表仍待调查表签字。无换算表时拒绝跨单位聚合。|
| 5 | 客户归并 | 调查表已下发，待客户主键、同名/改名规则签字。|
| 6 | 产品维度 | “源库有产品、MySQL 跨库后置”已决策；主库产品字段与层级仍待调查表签字。|
| 7 | 区域维度 | “源库有区域”已决策；结构化列或 `SHIPTO` 解析口径仍待调查表签字。|
| 8 | 数据时效 | 待签字：实时直连/同步/T+1 与 `data_as_of` 披露规则。|
| 9 | 角色/行/字段/导出权限 | 机制已审计，生产配置未完成；待业主与安全负责人签字，缺失时默认拒绝。|

另一个已决策项：BI 库/数仓不作为 MVP 阻塞，MVP 只允许经审核的只读 Query Catalog
条目或只读视图；这不解除上表任何生产绑定 Gate。

## 7. 生产启用 Gate（后续独立小批次准入条件）

以下五项必须全部通过，`SalesSourceBinding.status` 才能置为 `enabled`：

1. Owner Matrix #1-#8 的业务口径全部由业主签字。
2. 字段调查表关键映射均已填写，机读映射 `confirmed_by_owner=True`。
3. DBA 确认只读账号、聚合查询代价与索引评估。
4. 新 catalog 条目或只读视图在独立小批次中通过 P9
   `_validate_catalog_sql` 校验并正式入目录。
5. 黄金问题在生产只读环境抽样对拍通过。

五项全绿前，任何默认配置都不得读取生产业务数据。本批示例配置为
`analytics.enabled=false`、`production_source_binding_enabled=false`。

## 8. 手工验证证据（工单 §9）

### 8.1 两次种子重建

两次默认路径运行均得到：

```text
row_count=192
rejected_rows=5
first_sale_date=2024-01-01
last_sale_date=2025-12-31
content_sha256=03f9fbcb49ebe0f2d74c822b4a8cfd54d3e646fd33c4fb877e2f24e3075d4218
```

### 8.2 直接 SQL 对拍

以 SQLite `mode=ro` 执行 fixture SQL：

```text
last_12_month_sales_trend: 12 rows; 2025-01=27887.51; 2025-12=33775.89
top_10_customers: first=C010 / Customer 10 / 35087.18
current_month_regional_sales_share: East=34.72, North=17.40, South=27.71, West=20.17
unknown_region_sales_share: 未知区域 / 8603.64 / 1.33
sales_quantity_grouped_by_unit: piece=1426.000; ton=2528.000
```

所有 11 个黄金 SQL 的完整 expected 数组均由自动测试逐项直接比较。

### 8.3 生产库与 driver 边界

`data/app.db` 操作前后只读 SHA-256 一致：

```text
before=6A29B615D9A14C5B448FB58DA8C6AB092C178593B0EB4A848B6A8826FC89D042
after =6A29B615D9A14C5B448FB58DA8C6AB092C178593B0EB4A848B6A8826FC89D042
```

实现文件 grep：

```text
pattern: ^\s*(from|import)\s+(oracledb|pymysql|sqlalchemy)|create_engine\(|sales_db|express_db|NotImplementedError
result: NO_MATCH
sales_adapter.py exists: False
P9 domain/db git diff: no output
application.local.yaml git diff: no output
```

未创建、测试或调用 Oracle/MySQL 连接。

## 9. 自动 Gate 与阻塞

| 检查 | 结果 |
| --- | --- |
| `cd apps/api && .venv/Scripts/python.exe -m pytest` | 通过：`450 passed, 8 skipped, 0 failed/error` |
| `ruff check .` | 通过：`All checks passed!` |
| Batch 2 文件 `ruff format --check` | 通过：`10 files already formatted` |
| 全仓 `ruff format --check .` | **未通过**：33 个既有、Batch 2 清单外文件 would be reformatted |
| `git diff --check` | 通过：无输出 |
| 前端 Gate | 本批不涉及，不执行 |

同一格式基线已核验三次，结果一致。若直接格式化这 33 个文件，会违反“只改 §5
允许清单”并覆盖无关 dirty work；因此没有越界修改，也没有缩窄或弱化全仓 Gate。现象、
已试与怀疑根因已按卡壳规则写入 `docs/reports/BLOCKERS.md`。Batch 2 不能宣称全绿，
等待 Claude/owner 处理格式基线后再复跑该项。

## 10. 工单 §10 清单

- [x] Smoke Dataset 覆盖 24 个月、维度基数、取消订单、空值、多单位和边界日期。
- [x] 黄金问题 SQL 真值已人工复核，含 unknown bucket、单位分组和跨单位拒绝负例。
- [x] Metric/Dimension status 明确，`avg_order_value` 为 derived，测试覆盖。
- [x] `SalesSourceBinding` 为纯契约，无 DB driver import，状态约束有测试。
- [x] Readiness 审计完成：①-⑧ file:line、空白调查表、Owner Matrix、五项生产 Gate。
- [x] 未触碰生产 Oracle/MySQL、`data/app.db`、`application.local.yaml` 或现有 catalog。
- [ ] 全量测试 + lint/format 全绿：pytest、lint、diff 已绿；全仓 format 被第 9 节既有基线阻塞。

## 11. 遗留问题与停止点

- 生产口径和映射全部留在 Owner Decision Matrix / 调查表，不在本批猜测。
- 生产 Adapter、生产聚合 SQL、catalog/只读视图接入属于五项 Gate 全绿后的独立小批次；
  本批没有创建骨架。
- 全仓 Ruff 格式基线需 Claude/owner 决策。除该阻塞外，Batch 2 的实现、测试与手工证据
  已完成。现停止，等待 Claude 复核。
