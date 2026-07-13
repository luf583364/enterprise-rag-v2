# Batch 2：Sales Semantic Layer + Database Analytics Readiness

> 依赖：Batch 1 完成（`workspace_mode` 契约落地）。
> 阻塞下游：Batch 3 的真实数据验收（架构验收可独立于本批的生产就绪部分）。
> 总纲见 [`00_master_plan.md`](00_master_plan.md) §11、§12、§13、§14、§26。
> 2026-07-13 修订：按业主确认重新定位——`OR_ORDER` 源库**存在**数量/产品/区域数据，问题是
> Database Analytics Readiness（应用侧访问路径/字段映射/指标语义未就绪），不是数据缺失；
> 轨道 B 从"Adapter 骨架"改为**纯审计与纯契约**，删除可执行 `sales_adapter.py`。

## 1. 任务目标

本批分两条**互相解耦**的轨道，Codex 必须分别标注每个改动属于哪条轨道：

- **轨道 A（Sales Semantic Layer 与 Smoke 真值——本批必须完成，完全不依赖生产数据库）**：
  Canonical Sales Model（`Decimal` 契约）、Metric Registry、Dimension Registry、Time/Period 基础
  语义模型、独立销售 Smoke Dataset（固定种子 Seed Script）、黄金问题 + Expected Facts、
  `SalesSourceBinding` 生产源绑定**纯契约**、数据就绪 Gate 定义。
- **轨道 B（Database Analytics Readiness 审计——只做纸面与契约，零可执行生产代码）**：
  代码侧访问限制审计（定位"字段在哪一层被挡住"）、字段映射调查表（空白版，供业主/DBA 填写）、
  数据源绑定契约草案（`status="draft"`）、Owner Decision Matrix 状态更新、生产启用 Gate 文档。

轨道 B **不得**产出任何能连接生产库的实现——真实数据库 Adapter 延后到生产启用 Gate（§7 第 6 条）
全绿后，作为独立小批次单独实施。

## 2. 背景

主计划 §11 已核实（2026-07-13 修订口径）：生产 Query Catalog 只登记 3 条查询
（`sales_order_detail`/`express_order_detail`/`express_by_sales_order`），对应 Oracle
`DISSUSER.OR_ORDER`（订单明细，`max_rows=1`）和 `EXPUSER.EP_EXPRESSORDER`（运单明细），当前受控
链路只暴露"按单号查详情"能力；`row_filters`/`role_fields` 生产未启用。

**业主已确认：`OR_ORDER` 源库中实际存在数量、产品、区域等分析所需数据。** 早前审计"未见这些字段"
更可能是应用访问链路受限——candidate 限制层包括：catalog SQL 只投影少数字段、`result_fields` 未
声明、`role_fields` 裁剪、`row_filters`、`max_rows=1`、executor/fetch 上限、API DTO、前端
TypeScript 映射（完整清单见主计划 §11 ①-⑧）。因此本批的问题定义是 **Database Analytics
Readiness**："生产数据库中已有数据，但当前应用尚未建立面向描述性分析的受控访问路径、标准字段映射
和业务指标语义。"（禁止表述为"描述性分析没有可用的生产数据源"。）

Smoke Dataset 仍是本批的验收锚点：字段映射与业务口径未签字前，整条链路
（Metric Registry → Query Builder → StructuredAnalysisResult）先在 Smoke 上跑通，生产绑定可延后
且不阻塞 Batch 3-6。

## 3. 当前代码位置

- Query Catalog：[`apps/api/app/domain/db/catalog.py:26-98`](../../../apps/api/app/domain/db/catalog.py)
- 生产 catalog 配置：[`apps/api/config/application.example.yaml:332-464`](../../../apps/api/config/application.example.yaml)
- 真实连接配置（**本批只读，不改**）：[`apps/api/config/application.local.yaml`](../../../apps/api/config/application.local.yaml)
- DB 执行器（**本批只读，不改，不新增调用**）：[`apps/api/app/domain/db/executor.py`](../../../apps/api/app/domain/db/executor.py)、
  [`infrastructure/db/oracle_executor.py`](../../../apps/api/app/infrastructure/db/oracle_executor.py)、
  [`infrastructure/db/mysql_executor.py`](../../../apps/api/app/infrastructure/db/mysql_executor.py)
- Slot 提取：[`apps/api/app/domain/db/slots.py`](../../../apps/api/app/domain/db/slots.py)
- 结果格式化/策略（轨道 B 审计对象之一）：[`domain/db/result_formatter.py`](../../../apps/api/app/domain/db/result_formatter.py)、
  [`domain/db/policy.py`](../../../apps/api/app/domain/db/policy.py)、
  [`domain/db/result_policy.py`](../../../apps/api/app/domain/db/result_policy.py)

## 4. 冻结契约

### 4.1 CanonicalSalesRecord（2026-07-13 修订：Decimal + 显式空值语义）

```python
# apps/api/app/domain/analytics/sales_model.py（新文件）
from datetime import date
from decimal import Decimal

class CanonicalSalesRecord(BaseModel):
    # ---- 必填（缺失即拒绝该行，见 4.2）----
    sale_date: date                     # 统计用业务日期；生产映射用哪个源日期字段待 §12 第 2 项
    order_id: str
    sales_amount: Decimal               # 金额一律 Decimal；口径（合同/开票/实付/出库）待 §12 第 1 项
    order_status: str                   # 状态码原样保留；是否计入有效销售由 Metric 的 validity_filter 决定
    currency: str = "CNY"               # ISO 4217 风格
    company_id: str
    # ---- 可空（空值进 unknown bucket，不丢行，见 4.2）----
    customer_id: str | None = None
    customer_name: str | None = None
    product_id: str | None = None
    product_name: str | None = None
    product_series: str | None = None
    quantity: Decimal | None = None     # 数量 Decimal
    quantity_unit: str | None = None    # 计量单位独立字段（吨/件/千克…）；跨单位不得直接相加
    unit_price: Decimal | None = None
    region: str | None = None
    salesperson: str | None = None
    cost_amount: Decimal | None = None
    gross_profit: Decimal | None = None
    channel: str | None = None
    warehouse_id: str | None = None
```

类型纪律：金额/数量 `Decimal`（禁止 float）；日期 `date`；需要时间戳的场景用带时区 `datetime`
（`Asia/Shanghai`，主计划 §15）；比率在计算层由 Decimal 得出并按 `DerivedFormula.quantize` 量化；
API JSON 序列化为字符串（主计划 §17 序列化纪律）。**`CanonicalSalesRecord` 不得引用任何原始
Oracle 列名**——生产列名只存在于 `SourceFieldMapping`（4.4）。

### 4.2 空值与边界语义（冻结）

| 情形 | 处理 |
|---|---|
| 必填字段缺失（`sale_date`/`order_id`/`sales_amount`/`order_status`/`company_id`） | **拒绝该行**进入
Canonical Model：计入 `rejected_rows` 计数（可审计），不静默丢弃、不猜测填充 |
| 可空维度为空（客户/产品/区域） | 归入 **unknown bucket**（"未知客户/未知产品/未知区域"），照常参与
占比/排名，narrative 限制说明披露 unknown 占比 |
| `quantity` 有值但 `quantity_unit` 为空 | 该行**不参与数量类聚合**（金额类照常），计入披露 |
| 跨 `quantity_unit` 聚合 | 无业主换算表时**拒绝聚合**（按单位分组是允许的），绝不吨+件隐式相加 |
| 取消订单（`order_status=cancelled` 等） | **照常入库保存**；Analytics 是否默认排除由 Metric 的
`validity_filter_ref` 口径决定（Smoke 推荐默认：排除 cancelled；生产口径待 §12 第 3 项） |

Smoke Dataset 的空值样本必须与上表逐条对应（见 §7 第 1 条），expected facts 里包含 unknown
bucket 与按单位分组的黄金校验。

### 4.3 MetricDefinition / DimensionDefinition（与主计划 §13/§14 同一定义，此处为准）

```python
class DerivedFormula(BaseModel):
    numerator_metric_id: str
    denominator_metric_id: str
    quantize: str = "0.01"

class MetricDefinition(BaseModel):
    metric_id: str
    display_name: str
    value_kind: Literal["money","quantity","count","ratio"]
    unit: str | None
    aggregation: Literal["sum","avg","count","min","max","count_distinct","derived"]
    source_field: str | None            # Canonical 字段名，不是原始 DB 列名；derived 时为 None
    formula: DerivedFormula | None = None
    validity_filter_ref: str | None     # 有效订单口径引用；口径本身待业主确认
    requires_role: str | None = None
    status: Literal["ready","pending_owner_confirmation"]
    owner_decision_ref: str | None = None   # 关联主计划 §12 决策项编号

class DimensionDefinition(BaseModel):
    dimension_id: str
    display_name: str
    source_field: str
    grain: Literal["exact","normalized"]
    status: Literal["ready","pending_owner_confirmation"]
```

关键规则（主计划 §13 已冻结）：`avg_order_value` 必须 `aggregation="derived"`
（sum(sales_amount)/count_distinct(order_id)），不得对行取 `avg`；quantity 类指标聚合前必须同
单位。`status` 语义不变：**允许注册尚未被业主确认的指标/维度**，但下游 Analytics Planner
（Batch 3）必须拒绝对 `pending_owner_confirmation` 的指标产出生产数据结果（Smoke 环境除外）。

### 4.4 SalesSourceBinding（生产源绑定纯契约——轨道 B，唯一允许的"未来边界"定义）

```python
# apps/api/app/domain/analytics/source_binding.py（新文件；纯 Pydantic 数据结构 + 校验，
# 不 import 任何 DB driver，不含任何 I/O / 连接 / SQL 执行逻辑）
class SourceFieldMapping(BaseModel):
    canonical_field: str                # CanonicalSalesRecord 字段名
    source_field: str | None = None     # 业主/DBA 填写的真实列名；未知为 None
    transform: str | None = None        # 声明式转换标识（如单位换算表键、状态码映射键），不是代码
    confirmed_by_owner: bool = False

class SalesSourceBinding(BaseModel):
    binding_id: str
    source_kind: Literal["query_catalog_item","readonly_view"]  # 只允许经审计的目录条目或只读视图
    source_ref: str                     # catalog item id 或视图名
    field_mappings: list[SourceFieldMapping]
    status: Literal["draft","owner_confirmed","enabled"]        # enabled 仅生产启用 Gate 全绿后
```

本批只交付契约本身 + 一份 `status="draft"` 的示例绑定（`source_ref` 留待调查表）；**没有任何代码
消费它去连库**。这满足"如需定义未来边界，只能定义纯领域协议或映射契约"的业主约束。

### 4.5 Time/Period 基础模型（轨道 A）

主计划 §15 的 `TimeRange`/`ComparisonType` 定义落地为 `apps/api/app/domain/analytics/time_model.py`
（Batch 3 的 `AnalyticsQueryPlan` 与 Batch 5 的 `PeriodResolver` 共用；`PeriodResolver` 完整实现
仍属 Batch 5，本批只落基础模型与时区常量 `Asia/Shanghai`）。

## 5. 允许修改文件

- `apps/api/app/domain/analytics/`（新目录：`sales_model.py`、`metric_registry.py`、
  `dimension_registry.py`、`source_binding.py`、`time_model.py`）
- `apps/api/scripts/seed_sales_smoke_db.py`（新文件，Smoke Dataset 种子脚本，固定随机种子、
  幂等重建）
- `apps/api/tests/fixtures/sales_smoke/`（新目录，黄金问题 + expected facts，JSON/YAML 均可）
- `apps/api/config/application.example.yaml`（新增 `analytics.smoke_db_path` 等配置项，**不改
  现有 `governed_query.catalog` 条目**）
- `docs/reports/business-workspace/batch2_field_mapping_survey.md`（新文件，轨道 B 字段映射
  调查表空白版——Markdown 表格：Canonical 字段 × 真实 Oracle 列名/类型/口径备注/业主签字列）
- 对应测试文件

> 2026-07-13 修订：**已删除** `sales_adapter.py`——本批不创建任何可执行的 Oracle Adapter（连
> 骨架/空壳也不建）。生产映射能力由 4.4 纯契约 + 调查表表达；真实 Adapter 是生产启用 Gate 全绿后
> 的独立小批次。

## 6. 禁止修改文件 / 禁止行为

- `apps/api/app/domain/db/catalog.py`、`slots.py`、`executor.py`、`policy.py`、
  `result_policy.py`、`result_formatter.py`（P9 治理栈本批**只读只用，不改**）
- `apps/api/config/application.local.yaml`（真实生产连接配置，一个字节都不动）
- 现有生产 Query Catalog 条目（`application.example.yaml` 的 `governed_query.catalog` 段）：
  不修改、不新增会被默认加载的生产查询条目
- **轨道 B 明令禁止**（2026-07-13 业主约束，逐条冻结）：
  - 创建可执行的 Oracle Adapter（含空壳/骨架）；
  - 在本批任何新代码中 import Oracle/MySQL driver（`oracledb`/`pymysql`/相关 SQLAlchemy 方言）；
  - 创建任何真实 Oracle/MySQL 连接（含"只是测试连通性"）；
  - 编写生产聚合 SQL（哪怕注释形式的"将来用"SQL 模板也不写）；
  - 让任何默认配置读到真实业务数据；
  - 创建 `NotImplementedError` 骨架（`trace_export.py`/`export_adapters.py` 是既有反面教材）。
- 生产 Oracle/MySQL 库与 `data/app.db`：任何脚本/测试都不得触碰；Smoke Dataset 必须是完全独立的
  SQLite 文件（如 `apps/api/data/sales_smoke.db`）

## 7. 实现要求

1. **Smoke Dataset 覆盖范围（轨道 A**，主计划 §26、业主原文 §7 全量落地）：≥24 个月、多区域
   （≥3）、多产品（≥5）、多客户（≥20）、含取消订单、**含 §4.2 每种空值/边界情形的样本行**
   （空客户/空产品/空区域/有数量无单位/必填缺失的被拒行样例）、**含多计量单位样本（如吨/件并存）**、
   边界日期（月末/跨年/闰年 2 月）、固定随机种子、可完整重建（DROP + 重新 seed）、独立 SQLite。
2. **黄金问题 + expected facts（轨道 A）**：本月销售额、本月订单数、最近 12 个月趋势、本月同比/
   环比、Top 10 客户、各区域销售占比、环比下降最多的产品——每个问题配用 SQL 直接算出的 expected
   数值（`Decimal` 字符串形式写死在 fixture）；**追加**：unknown bucket 占比校验、数量类指标按
   单位分组的校验、跨单位聚合被拒绝的负例。本批只产出 fixture，不实现查询逻辑。
3. **Metric Registry 第一批（轨道 A）**：`sales_amount_total`/`sales_quantity_total`/
   `order_count`/`avg_order_value`（`derived`）对 Smoke 字段全部 `status="ready"`；每个指标填
   `validity_filter_ref`（Smoke 默认口径：排除 cancelled）与 `owner_decision_ref`（关联主计划
   §12 编号）。生产绑定侧一律 `pending_owner_confirmation`。
4. **Dimension Registry 第一批（轨道 A）**：`customer`/`product`/`region`/`time` 对 Smoke 全部
   `ready`；生产映射标 `pending_owner_confirmation`；unknown bucket 标签常量在此定义。
5. **轨道 B——Database Analytics Readiness 审计（纯纸面+纯契约交付）**：
   - **访问限制层审计**：对主计划 §11 ①-⑧ 逐层核实并写进阶段报告——每层给出 file:line、当前
     行为、对分析字段的拦截效果；结论回答"若要暴露数量/产品/区域/日期列，需要动哪几层"。只读代码
     与配置，不做任何修改。
   - **字段映射调查表**：`docs/reports/business-workspace/batch2_field_mapping_survey.md`，
     行 = `CanonicalSalesRecord` 全部字段，列 = 真实 Oracle 列名（待填）/数据类型（待填）/口径
     备注（含税?哪个日期?）/业主签字。金额、日期、状态、数量单位四组字段标注对应主计划 §12 决策项
     编号。
   - **绑定契约草案**：用 4.4 的 `SalesSourceBinding` 产出一份 `status="draft"` 示例（字段全部
     `confirmed_by_owner=False`），作为调查表填写完成后的机读镜像。
   - **Owner Decision Matrix 更新**：在阶段报告中按主计划 §12 的 9 项逐项给出当前状态
     （已决策/待签字/调查表已下发）。
   - **生产启用 Gate 文档化**（写入阶段报告，作为后续独立小批次的准入条件）：① §12 第 1-8 项口径
     业主签字；② 调查表关键字段 `confirmed_by_owner=True`；③ DBA 确认只读账号与聚合查询代价/索引
     评估；④ 新 catalog 条目或只读视图经 P9 `_validate_catalog_sql` 校验入目录（独立小批次实施）；
     ⑤ 黄金问题在生产只读环境抽样对拍通过。**五条全绿前，`SalesSourceBinding.status` 不得置
     `enabled`，任何配置不得让分析读到生产数据。**

## 8. 测试要求

- `apps/api/app/tests/test_sales_smoke_dataset.py`：种子脚本幂等性（跑两次结果一致）、行数/覆盖
  范围断言（≥24 个月、区域/产品/客户数量下限）、边界日期存在性、**§4.2 各空值情形样本存在性**、
  **多计量单位样本存在性**。
- `apps/api/app/tests/test_metric_dimension_registry.py`：`status` 字段正确性、
  `pending_owner_confirmation` 的指标不能被标为可用于生产查询（留断言点给 Batch 3 复用）、
  `avg_order_value` 是 `derived` 且公式引用正确、quantity 指标缺单位换算时的拒绝语义（模型层
  校验）。
- `apps/api/app/tests/test_source_binding_contract.py`：`SalesSourceBinding` 契约校验（draft →
  owner_confirmed → enabled 的状态约束；**断言该模块不 import 任何 DB driver**——用
  `sys.modules`/静态导入检查实现）。
- 全量 `pytest -q` 0 failed/error；`ruff format --check`/`ruff check` 全绿；`git diff --check`。
- 本批不涉及前端，无需前端测试。

## 9. 手工验证

1. 运行种子脚本两次，确认 Smoke DB 文件内容一致（行数/hash 对比）。
2. 手动对 Smoke DB 跑 SQL，核对至少 3 个黄金问题的 expected facts 计算正确（Top 10 客户、月度
   趋势、区域占比），并抽验 1 个 unknown bucket / 单位分组用例。
3. 确认 `data/app.db` 和生产 Oracle/MySQL 在本批操作前后无任何变化；确认本批新代码没有引入任何
   DB driver import、没有出现任何生产连接调用（grep 证据留报告）。

## 10. Gate

- [ ] Smoke Dataset 全部覆盖项达标（24+ 月、维度基数、取消订单、空值样本、多单位样本、边界日期）
- [ ] 黄金问题 expected facts 人工复核正确（含 unknown bucket / 单位分组 / 跨单位拒绝负例）
- [ ] Metric/Dimension Registry 的 `status` 区分清晰、`avg_order_value` 为 derived，测试覆盖
- [ ] `SalesSourceBinding` 纯契约落地，无 DB driver import（有测试断言）
- [ ] 轨道 B 审计报告完成：①-⑧ 限制层逐层核实 + 字段映射调查表下发版 + 生产启用 Gate 五条件成文
- [ ] 未触碰生产 Oracle/MySQL、未触碰 `data/app.db`、未改 `application.local.yaml` 与现有 catalog
- [ ] 全量测试 + lint 全绿

## 11. 阶段报告格式

`docs/reports/business-workspace/batch2_report.md`：Smoke Dataset 统计摘要（行数/时间跨度/维度
基数/空值与多单位样本计数）、黄金问题 expected facts 表、**Database Analytics Readiness 审计**
（①-⑧ 限制层逐层结论 + file:line）、字段映射调查表链接（空白下发版）、Owner Decision Matrix
9 项状态更新、生产启用 Gate 五条件成文、遗留问题。

## 12. 提交纪律

同 Batch 1：Codex 不提交，完成后停止等待 Claude 复核；复核通过后 Claude 精确 stage 相关文件后
提交。

## 13. Codex 执行提示词

> 业主把下方代码块整段复制给 Codex 即可开工。前置条件：Batch 1 已由 Claude 复核并提交。

```text
# Codex 任务书：Business Workspace Batch 2 — Sales Semantic Layer + Database Analytics Readiness

你是 enterprise-rag-v2 仓库的实施工程师。本次只做 Batch 2，做完即停，等 Claude 复核。

## 第一步（必做，动手前）
1. 通读 docs/plans/business-workspace/00_master_plan.md（重点 §11-§14、§26，注意 2026-07-13
   修订：问题定义是 Database Analytics Readiness——源库有数据、应用链路未就绪）。
2. 通读 docs/plans/business-workspace/02_sales_semantic_layer.md——本批唯一实施依据。
3. 运行 git status，把输出原样记进阶段报告开头；无关的未提交改动不得覆盖、不得 stage。

## 硬性纪律（违反任一条 = 本批直接判失败）
- 只改工单 §5 允许清单内的文件；§6 禁止清单绝对不碰。
- 禁止 git add / git commit / git push。
- 后端测试一律用 apps/api/.venv/Scripts/python.exe -m pytest。
- 绝对不碰生产 Oracle/MySQL（sales_db/express_db 连接）和 data/app.db；不改
  application.local.yaml 与现有生产 Query Catalog 条目。Smoke Dataset 用独立 SQLite 文件
  （apps/api/data/sales_smoke.db 或工单指定路径），固定种子、幂等、可完整重建。
- P9 治理栈（apps/api/app/domain/db/ 全目录）只读只调用，不改一行。
- 轨道 B 只做纸面与契约：访问限制层审计（主计划 §11 ①-⑧ 逐层 file:line 核实）+ 字段映射调查表
  （空白版）+ SalesSourceBinding/SourceFieldMapping 纯 Pydantic 契约 + Owner Decision Matrix
  状态更新 + 生产启用 Gate 五条件成文。
- 轨道 B 绝对禁止：创建可执行 Oracle Adapter（含空壳）、在新代码 import 任何 DB driver
  （oracledb/pymysql 等）、创建真实数据库连接、编写生产聚合 SQL、让任何默认配置读到真实业务
  数据、写 NotImplementedError 骨架。没有 sales_adapter.py 这个文件——不要创建它。
- 契约纪律：金额/数量一律 Decimal（禁止 float）；quantity_unit 独立字段，跨单位无换算表时拒绝
  聚合；avg_order_value 必须 derived（sum/count_distinct），不得对行取 avg；空值按工单 §4.2 表
  处理（必填缺失拒绝该行并计数，维度空值进 unknown bucket）。
- 黄金问题 expected facts 必须是用 SQL 对 Smoke DB 直接算出的真值（Decimal 字符串）写进
  fixture，不许估算；含 unknown bucket、单位分组、跨单位拒绝负例。
- Metric/Dimension 的 status 字段（ready / pending_owner_confirmation）必须落实并有测试。
- 卡壳规则：3 次未过 → 写 docs/reports/BLOCKERS.md → 停下等 Claude。

## Gate（全绿才算完成，自检结果逐项写进报告）
- cd apps/api && .venv/Scripts/python -m pytest 全绿
- ruff format --check . && ruff check . 零告警
- git diff --check 无空白错误
- 本批不涉及前端，无前端 Gate
- 工单 §9 手工验证 3 项完成并留证（含"无 DB driver import"的 grep 证据），§10 清单逐项勾选

## 交付物
1. 代码 + 种子脚本 + fixtures + 测试（工单 §7/§8）。
2. docs/reports/business-workspace/batch2_field_mapping_survey.md（空白版调查表）。
3. docs/reports/business-workspace/batch2_report.md（格式按工单 §11，含 Readiness 审计与生产
   启用 Gate 五条件）。
4. 停止，等待 Claude 复核。
```
