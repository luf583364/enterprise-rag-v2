# 受控对话式数据分析实施计划

> **供 Claude 执行：** 必须使用 `superpowers:executing-plans`，按任务逐项实施并完成检查点。

**目标：** 将当前 Business Workspace 的验证原型升级为受控的对话式数据分析能力。用户可以用自然语言询问已开放指标在某一年、季度、月份、自定义时间段内的情况，以及对比、趋势和排名；系统以确定性方式计算数据、选择紧凑的可视化、展示查询范围内的明细，并导出不可变的最终报告。

**总体架构：** 保持当前 FastAPI + Pydantic + 受治理查询构建器 + Vue 技术栈。在现有 `AnalyticsQueryPlan` / `StructuredAnalysisResult` 契约之上增加更严格的语义规划器和确定性展示层。报告快照仍然是唯一的导出输入。不会把 WrenAI、Cube、Vanna、Lightdash 或 Evidence 整套嵌入或替换到本项目中。

**技术栈：** Python 3.11、FastAPI、Pydantic v2、SQLite 验证快照、需要持久化时使用 SQLAlchemy/Alembic、Vue 3、TypeScript、Pinia、ECharts、Vitest、pytest。

---

## 1. 为什么需要这份计划

当前实现已经具备重要基础：

- 规范化销售模型、指标/维度注册表、角色过滤以及 P9 受治理 SQL 校验；
- 仅使用 Decimal 的计算逻辑与结构化分析结果；
- 从测试源只读构建的本地 `LF_CESHI` 验证快照；
- 可以渲染现有 KPI 卡片、图表、表格以及报告导出入口的结果卡片。

但它还只是验证原型，不是可靠的对话式 BI 产品。例如“2020 年每月销售情况”可能落入普通对话；包含两个年份的问题可能被表示为单年汇总，而不是比较结果。前端也因此需要从通用 `charts` 和 `tables` 字段中做过多推断。

目标必须有边界：**围绕已批准业务概念的自由表达**，而不是对任意字段执行任意 SQL。只有这样，系统才能灵活且安全、可测试、可审计。

## 2. 开源项目参考与吸收方式

| 参考项目 | 吸收的做法 | 明确不引入的部分 |
| --- | --- | --- |
| [WrenAI](https://github.com/Canner/WrenAI) | 可版本化的语义模型、已批准业务上下文检索、执行前计划校验、结构化错误 | 其运行时、部署拓扑和直接数据源接入 |
| [Cube](https://github.com/cube-js/cube) | 指标、维度、关联与访问策略的一次定义、全局复用 | 第二个语义层服务或 API 网关 |
| [Vanna](https://github.com/vanna-ai/vanna) | 可见的“理解 → 计算 → 可视化”过程与可审计查询产物 | LLM 生成可执行 SQL；该仓库已归档，仅作参考 |
| [Lightdash](https://github.com/lightdash/lightdash) | 从汇总结果下钻到查询范围内数据、稳定图表类型、已保存报告 | 其 dbt 依赖和仪表盘产品模型 |
| [Evidence](https://github.com/evidence-dev/evidence) | 用确定性数据加 Markdown/HTML 表达报告 | 独立报告应用与静态站点工作流 |

设计原则是：**本项目的语义注册表承担 Cube/Wren 式业务契约职责；受治理查询构建器是唯一执行器；结果卡片提供 Lightdash 式探索界面；不可变报告快照承担 Evidence 式最终报告职责。**

## 3. 产品契约与非目标

### 3.1 支持的问题形式

每一个可接受问题都必须解析到以下封闭词汇表：

```text
时间范围 + 已批准指标 + 已批准维度 + 分析操作 + 可选筛选/排序
```

在对应注册表条目为 `ready` 后，以下问题必须可用：

| 用户问题 | 确定性计划 |
| --- | --- |
| `2020 年销售额、订单数和平均订单金额` | 2020 年全年汇总，三个指标 |
| `2020 年第三季度销售额` | 2020-07-01 至 2020-09-30 的汇总 |
| `2020 年每月销售额趋势` | 2020 年按月趋势，销售额指标 |
| `对比 2019 和 2020 年销售额及订单数` | 两个明确年度的比较 KPI、表格和图表 |
| `2020 年 Top 10 客户销售额` | 2020 年客户销售额排名，Top 10 |
| `2020 年各月订单数` | 2020 年按月订单数趋势 |

### 3.2 明确不支持的内容

- 不支持用户提交 SQL、`SELECT *`、原始数据库结构探查或通用 NL2SQL。
- 未有已批准模型和证据来源时，不给出因果结论、预测、根因断言或行动建议。
- 默认不建立生产 Oracle/MySQL 读取路径。本地 `LF_CESHI` 快照在业主通过独立生产绑定 Gate 前始终是标记清楚的验证数据源。
- 不展示“整个数据库所有记录”。明细是**已解析分析范围内且当前权限允许**的全部行，并受分页和导出上限约束。
- 导出报告快照时不转换数据、不重新执行查询。

### 3.3 上生产前必须由业主确认的事项

以下不是可以由开发自行猜测的业务含义：

1. 确认“已完成订单”的业务定义（当前快照仅暂定 `ORDERSTATE=5`）。
2. 批准每一个生产指标和维度定义，尤其是产品、区域映射。
3. 批准原始明细可展示字段与按角色脱敏规则。
4. 批准真实数据源的刷新责任、刷新频率和时效 SLA。
5. 批准生产访问权限、审计与发布 Gate。

## 4. 目标流程与契约

```mermaid
flowchart LR
  Q[用户问题] --> N[标准化与意图解析]
  N --> P[AnalyticsQueryPlan]
  P --> V[注册表、角色、时间和 SQL 校验]
  V -->|通过| E[受治理查询执行器]
  V -->|不支持或有歧义| C[澄清并展示可支持的问法]
  E --> S[Decimal 确定性统计]
  S --> R[StructuredAnalysisResult]
  R --> X[确定性 PresentationSpec]
  X --> U[Vue KPI + 图表 + 结论 + 明细]
  R --> RS[不可变报告快照]
  RS --> EX[CSV / XLSX / HTML / Markdown 导出]
```

### 4.1 增加展示契约，不新造第二套渲染引擎

为 `StructuredAnalysisResult` 增加向后兼容、可选的 `presentation` 对象，并在 `packages/shared-types/src/analytics.ts` 中逐字段镜像。它由 Python 规则构造，不能由 LLM 决定。

```text
PresentationSpec
  title: string
  summary: string
  primary_chart: line | bar | comparison_bar | pie | none
  detail_mode: none | aggregate_table | pageable_rows
  primary_table_index: integer | null
  comparison_labels: { current, previous } | null
  display_order: [kpis, chart, summary, table, details]
```

`ChartPayload` 继续承载数据；`PresentationSpec` 仅告诉前端如何展示。图表根据分析类型选择，不允许模型临时拼接版式。

### 4.2 稳定、克制的图表词汇表

首版仅使用以下六种版式：

| 结果形态 | 展示方式 |
| --- | --- |
| 单期汇总 | 1–3 个 KPI、一个紧凑汇总表、简短数据描述 |
| 时期对比 | 当前/对比期 KPI 增减、双期对比柱状图、紧凑对比表 |
| 月度/季度趋势 | 1–3 个 KPI、折线图、分期表 |
| Top N 排名 | KPI、横向柱状图、排名表 |
| 分布/占比 | KPI；分类 ≤ 8 时用饼/环图，超过则用柱状图；附表格 |
| 明细查询 | 范围摘要、可分页表格；默认不使用装饰性图表 |

结果卡片必须比视觉稿更克制：一张主图、一段简短且有证据的数据描述、一个折叠或明确的明细入口。不能因为存在数据就堆叠多个图表。

### 4.3 真实的请求状态反馈

当前分析接口是一次性 JSON，因此不能伪装出服务端流式查询轨迹。前端可显示本地阶段：`识别问题` → `校验口径` → `计算结果` → `渲染完成`，并在完成后显示真实 API 耗时和计划 ID。以后如需流式设计，只能复用既有 SSE 契约；不得静默修改 `events.py` 或创建不受治理的新事件类型。

## 5. 交付顺序

每一项均为独立、可审查的补丁，不能把所有阶段混在一个大改动中。本计划不包含 `git add`、提交，也不包含生产数据库访问。

### 阶段 A — 冻结语义验收题库

#### 任务 A1：在改解析器前增加可执行问题样例

**文件：**

- 新建 `apps/api/app/tests/fixtures/analytics_question_cases.json`
- 修改 `apps/api/app/tests/test_analytics_planner.py`
- 修改 `apps/api/app/tests/test_analytics_golden.py`
- 只有在业主已确认业务口径时才修改 `docs/decisions/`

**步骤：**

1. 建立表驱动题库，覆盖汇总、月/季/年范围、两个明确时期的比较、趋势、排名、无数据、未支持维度和因果问题。
2. 对每个可接受样例，记录预期计划字段，以及通过 `apps/api/data/lf_ceshi_analytics.db` 直接计算出的 Decimal 字符串真值；禁止人工估算。
3. 加入自然表达变体，例如 `2020年各月销售情况`、`2020年逐月销售额`、`2020年每月订单数`，避免单一关键词匹配被误认为已覆盖。
4. 断言未支持术语返回澄清决策和可支持概念列表，不能编造答案或落入泛化聊天。

**验证：**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_analytics_planner.py app/tests/test_analytics_golden.py -q
```

### 阶段 B — 显式解析时间与比较意图

#### 任务 B1：扩展纯时间解析器

**文件：**

- 修改 `apps/api/app/domain/analytics/time_model.py`
- 修改 `apps/api/app/domain/analytics/planner.py`
- 修改 `apps/api/app/tests/test_analytics_planner.py`

**步骤：**

1. 新增纯函数，解析 `YYYY年`、`YYYY年Q1/第一季度`、`YYYY年M月`、`YYYY年上半年/下半年`、明确日期区间、两个明确时期的请求。
2. 保持 Asia/Shanghai 边界、闰年月底和周一开始的周边界。
3. 在 `AnalyticsQueryPlan` 中显式表示两个命名时期，不能把它们错误塞入 `yoy` / `mom`；旧调用方的 `comparison` 行为必须兼容。
4. 对“第三季度销售额”这类在缺少年份时无法安全确定的请求，返回结构化澄清信息。

**验证：**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_analytics_planner.py -q
```

#### 任务 B2：让分析操作识别可解释、可维护

**文件：**

- 修改 `apps/api/app/domain/analytics/planner.py`
- 修改 `apps/api/app/domain/analytics/metric_registry.py`
- 修改 `apps/api/app/domain/analytics/dimension_registry.py`
- 修改 `apps/api/app/tests/test_analytics_planner.py`

**步骤：**

1. 集中维护指标、维度、时间粒度、排名、比较和明细请求的别名；不能增加另一组分散的 `if` 判断。
2. 在规划器原因和计划类型中区分 `总览`、`趋势`、`对比`、`排名`、`占比`、`明细`。
3. 保持现有注册表的 `ready` / `pending_owner_confirmation` 强制校验，并证明规则路径与 LLM 兜底路径都受同一校验。
4. 当当前数据源的维度尚未就绪时，返回清晰的 `clarify` 决策。

**验证：**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_analytics_planner.py -q
```

### 阶段 C — 完成受治理计算，绝不放宽 SQL

#### 任务 C1：在既有查询/统计链路支持分期与命名时期比较

**文件：**

- 修改 `apps/api/app/domain/analytics/query_builder.py`
- 修改 `apps/api/app/domain/analytics/statistical.py`
- 修改 `apps/api/app/domain/analytics/narrative.py`
- 修改 `apps/api/app/tests/test_analytics_query_builder.py`
- 新建或修改 `apps/api/app/tests/test_analytics_statistics.py`

**步骤：**

1. 所有新查询模板继续复用 `validate_governed_template()` 和 P9 catalog 校验器；不得增加原始 `execute_sql` 或字符串插值。
2. 使用规范化 `sale_date` 计算按月、按季分组；使用确定性的记录范围计算命名时期的比较值。
3. 金额、数量、比例、变化值、占比全部使用 `Decimal`；API JSON 仍输出字符串。
4. `avg_order_value` 必须由 `sum / count_distinct` 推导；无换算表时拒绝跨 `quantity_unit` 数量聚合。
5. 基于 LF_CESHI 快照增加数据驱动测试，并单测未知桶、零基数、无数据和混合数量单位。

**验证：**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_analytics_query_builder.py app/tests/test_analytics_statistics.py app/tests/test_analytics_golden.py -q
```

#### 任务 C2：增加一等公民的“查询范围内明细”结果

**文件：**

- 修改 `apps/api/app/domain/analytics/statistical.py`
- 修改 `apps/api/app/application/business_service.py`
- 修改 `apps/api/app/api/chat.py`
- 如现有请求/响应契约需要独立模块，新建 `apps/api/app/schemas/business_analytics.py`
- 新建 `apps/api/app/tests/test_business_analytics_details.py`

**步骤：**

1. 定义按角色过滤的明细投影和批准字段白名单；默认不得暴露所有源字段。
2. 在分析响应中返回 `detail_summary`（授权行数、展示列、页面大小、数据范围），仅返回第一页数据。
3. 新增显式、已鉴权的明细分页 REST 接口，并设置稳定 cursor 或 offset 与服务端最大页数；同时增加 schema 和路由测试。
4. 明细页必须绑定已解析的计划/结果范围和 `data_as_of` token，不能重新解释客户端提交的任意筛选条件。
5. 被拒绝的字段/分页请求通过既有 audit/outbox 写审计。

**验证：**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_business_analytics_service.py app/tests/test_business_analytics_details.py -q
```

### 阶段 D — 发布确定性的结果展示契约

#### 任务 D1：后端生成 `PresentationSpec`

**文件：**

- 新建 `apps/api/app/domain/analytics/presentation.py`
- 修改 `apps/api/app/domain/analytics/statistical.py`
- 新建 `apps/api/app/tests/test_analytics_presentation.py`
- 修改 `apps/api/app/tests/test_business_analytics_service.py`

**步骤：**

1. 实现纯函数 `build_presentation(plan, result)`，只使用 §4.2 的六种模板。
2. 每张分析卡片最多一张主图、一个主汇总表。
3. 分类超过八个时使用柱状图而非饼图；明细型和无数据结果使用 `none`。
4. 简短结果摘要只能从 `narrative_facts` 推导；测试必须确认摘要中的每个数字均存在于结构化结果中。
5. 为汇总、趋势、对比、排名、分布、明细和空结果保存展示契约测试快照。

**验证：**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_analytics_presentation.py app/tests/test_business_analytics_service.py -q
```

#### 任务 D2：镜像契约并简化结果卡片

**文件：**

- 修改 `packages/shared-types/src/analytics.ts`
- 修改 `apps/web/src/api/business.ts`
- 修改 `apps/web/src/components/business/AnalysisMessageCard.vue`
- 修改 `apps/web/src/components/business/AnalysisMessageCard.test.ts`
- 修改 `apps/web/src/stores/dialogue.ts`
- 修改 `apps/web/src/stores/dialogue.business.test.ts`

**步骤：**

1. 逐字段镜像新的后端字段；Decimal 必须保持 `string` 类型，Vue 中不得重新解析后参与运算。
2. `AnalysisMessageCard` 必须组合复用 `MetricCard`、`ChartPanel` 和 `DynamicResultTable`，不得重写它们或更改必选 props。
3. 按“标题/来源/时间 → KPI → 一张图 → 短描述 → 明确的查看明细 → 导出”渲染；叙事证据面板降为次要信息，不能成为视觉主体。
4. 数据来源标识必须区分 `validation_snapshot` 与经批准的生产绑定；不得把快照标为 Oracle 实时数据。
5. 用真实本地阶段替换笼统加载文字，并测试错误、空状态、窄屏状态。

**验证：**

```powershell
cd apps/web
npx vue-tsc --noEmit
npx eslint src/api/business.ts src/components/business/AnalysisMessageCard.vue src/stores/dialogue.ts --ext .ts,.vue
npx vitest run src/api/business.test.ts src/components/business/AnalysisMessageCard.test.ts src/stores/dialogue.business.test.ts
```

### 阶段 E — 明细下钻与报告导出闭环

#### 任务 E1：持久化可下钻、可导出的分析快照

**文件：**

- 在 `apps/api/alembic/versions/` 新建 Alembic revision
- 修改 `apps/api/app/domain/reporting/snapshot.py`
- 修改 `apps/api/app/infrastructure/persistence/sqlite_report_store.py`
- 修改 `apps/api/app/application/report_service.py`
- 修改 `apps/api/app/tests/test_report_service.py`
- 修改 `apps/api/app/tests/test_reports_api.py`

**步骤：**

1. 新增不可变、有 hash 的分析/明细快照存储；快照保存已解析计划、结构化汇总结果、已批准明细投影、`data_as_of`、来源元数据和行数。
2. 重新生成创建新版本，后续数据刷新不得改写旧快照内容或 hash。
3. 保存足够精确的明细内容（或不可变且有 hash 的明细产物），保证导出时绝不从实时数据重新执行分析计划。
4. 设定硬性行数/文件大小上限；超限必须明确拒绝或要求用户缩小范围，不能静默截断。
5. 在测试中对空的临时应用数据库执行迁移；不得手工修改 `data/app.db`。

**验证：**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_report_service.py app/tests/test_reports_api.py -q
```

#### 任务 E2：让既有导出服务只消费新快照

**文件：**

- 修改 `apps/api/app/domain/reporting/export_renderer.py`
- 修改 `apps/api/app/api/reports.py`
- 修改 `apps/api/app/tests/test_export_consistency.py`
- 修改 `apps/api/app/tests/test_export_limits.py`
- 修改 `apps/api/app/tests/test_export_permissions.py`
- 修改 `apps/web/src/components/business/AnalysisMessageCard.vue`
- 新建或修改 `apps/web/src/api/reports.ts`
- 新建或修改 `apps/web/src/components/business/AnalysisExportMenu.vue`

**步骤：**

1. 卡片导出动作创建/选择不可变分析报告快照；如果生成异步，则轮询既有报告任务接口。
2. 仅导出已批准格式：HTML/Markdown 报告、CSV 明细、XLSX（存在对应内容时生成“摘要”“图表数据”“查询明细” Sheet）。PDF 保持不支持，返回明确提示并写审计。
3. 保持中文文件名、中文内容编码和 `Content-Disposition` 行为正确。
4. 每次导出请求、权限拒绝、hash 不匹配和大小超限均通过既有 outbox 写审计。
5. 测试已存报告与每种格式的汇总值一致，并验证导出过程没有调用 SQL 执行器。

**验证：**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_export_renderer.py app/tests/test_export_consistency.py app/tests/test_export_limits.py app/tests/test_export_permissions.py -q
cd ../../apps/web
npx vitest run src/components/business/AnalysisMessageCard.test.ts
```

### 阶段 F — 验收、灰度与业主 Gate

#### 任务 F1：建立可审计的发布验收

**文件：**

- 修改 `apps/api/app/tests/test_analytics_golden.py`
- 新建 `apps/api/scripts/business_analytics_acceptance.py`
- 新建 `docs/reports/business-workspace/conversational_analytics_acceptance.md`

**步骤：**

1. 对选定快照运行全部冻结题库，比较计划字段、Decimal 字符串事实、表格排序、图表类型、来源标签和明细行数。
2. 增加同义表达样例，证明合理表达会映射到相同已批准计划，而不是静默回退到普通对话。
3. 记录未支持/有歧义问题、角色拒绝、无数据、导出 hash、来源时效标签的行为。
4. 按类别报告失败；不得弱化断言，也不得把失败改称为“LLM 限制”。

**验证：**

```powershell
cd apps/api
.venv/Scripts/python.exe apps/scripts/business_analytics_acceptance.py
.venv/Scripts/python.exe -m pytest app/tests/test_analytics_golden.py app/tests/test_analytics_planner.py app/tests/test_business_analytics_service.py -q
```

#### 任务 F2：最终回归与交付

**文件：**

- 更新 `docs/reports/business-workspace/conversational_analytics_acceptance.md`
- 仅在业主批准架构决定时更新 `docs/decisions/` 下 ADR

**步骤：**

1. 确认没有意外改变 SSE 事件/DTO 契约；如确实改变，必须同一补丁更新五个冻结契约消费者并增加回归测试。
2. 确认网页中可见验证快照标识和生产绑定 Gate 提示。
3. 手工验证六种结果模板、无数据/错误状态、窄视口、明细分页和所有导出格式。
4. 生产源启用前由业主确认 §3.3 的全部业务语义与绑定清单；本计划不启用生产源。

**验证：**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest
.venv/Scripts/python.exe -m ruff format --check .
.venv/Scripts/python.exe -m ruff check .
cd ../web
npx vue-tsc --noEmit
npx eslint . --ext .ts,.vue
npx vitest run
npm run build
cd ../..
git diff --check
```

## 6. 发布准入条件

只有同时满足以下条件，业主才可考虑将能力用于已批准数据源：

1. 全部支持的时间粒度、对比、指标、维度、无数据和权限拒绝场景均通过验收题库。
2. 所有返回数值均为由确定性 SQL/Python 真值验证过的 Decimal 字符串。
3. 每种图表模板均为确定性选择，且具备测试过的空状态、错误状态和响应式状态。
4. 明细页和导出均限制在已授权、已解析范围内；导出渲染器只读取不可变快照内容。
5. 来源和时效信息真实准确；生产绑定在 §3.3 五项业主决策完成前仍必须禁用。
6. 后端、前端、回归、lint、构建和 `git diff --check` 全部通过。

## 7. 建议首先批准的实施切片

建议先只实施**阶段 A + 阶段 B + 任务 C1**。

该切片首先解决最明显的可信度问题：合理的年度、月度、季度和比较问法能被解析为受治理计划，并得到正确数值。它不会增加生产数据库路径，也不引入新的报告存储或大规模前端改版。

业主确认语义题库和结果形态后，再继续展示、明细与导出阶段。这样可以在 UI 与持久化建设之前，先把最关键的业务含义固定并审查清楚。

## 8. v1.1 架构评审后的补强项

本节根据架构评审补充。它改变优先级和 Gate，不改变本计划的核心边界：受控语义计划是唯一的查询入口，受治理查询构建器是唯一的执行入口，导出只读取不可变快照。

### 8.1 评审结论与取舍

| 评审意见 | 结论 | 理由与落地阶段 |
| --- | --- | --- |
| LLM 兜底边界、安全校验和 bad case 回流不明确 | **采纳，生产前必须完成** | 这是治理边界，不能依赖“同一路径校验”一句话代替具体设计。见 §8.2。 |
| 性能、容量、并发和快照存储缺失 | **采纳，分层完成** | 生产绑定前必须有查询预算、超时、限流、监控和压测标准；缓存、预聚合必须由真实负载证据触发，不能在 SQLite 验证阶段预设分布式组件。见 §8.5。 |
| 缺少多轮上下文、引导和澄清交互 | **采纳，拆分优先级** | 短会话继承与可点击澄清属于首版对话体验；输入联想和大规模推荐属于下一迭代。见 §8.4。 |
| 可观测性、追溯和数据源降级缺失 | **采纳，生产前必须完成** | 数据不准和数据源故障必须能定位、能告知用户、不能静默返回陈旧数据。见 §8.5。 |
| 指标口径版本、行级权限、导出脱敏不足 | **采纳，生产前必须完成** | 仅有角色/字段权限不足以支撑企业数据隔离。见 §8.3。 |
| 大数据量直接拒绝体验生硬 | **部分采纳** | 对超过安全上限的请求仍必须拒绝；对处于允许范围但同步耗时较长的导出，使用既有 SQLite 任务状态 + REST 轮询异步生成。不能以异步规避行数/大小上限。 |
| 未覆盖同比、环比及口径对齐 | **采纳，语义首版必须完成** | 首版采用“日历对齐”同比/环比；工作日对齐必须等业务日历被业主批准后再开放。见 §8.6。 |
| 通过敏感词过滤防提示注入 | **不单独采纳** | 关键词黑名单容易绕过，也会误伤正常业务问法。防线应是无 SQL/无工具权限、结构化受限输出、服务端白名单校验、最小上下文、审计与速率限制；可把明显的指令覆盖文本作为澄清信号，但不能把词表当安全边界。 |
| 强制所有导出加水印 | **有条件采纳** | 水印、密级和字段脱敏由数据分类/合规规则驱动，不能由开发猜测。首版必须实现策略接口和审计；待业主/合规确认后按角色和敏感级别启用。 |

### 8.2 LLM 语义兜底的封闭边界与反馈闭环

LLM 不是执行器、SQL 生成器、指标定义器、权限决策器，也不负责生成可展示的数字结论。它只在规则解析无法无歧义完成时，尝试将用户问题映射为**封闭词汇表中的候选结构化计划**。

```mermaid
flowchart LR
  U[不可信用户输入] --> R[规则解析]
  R -->|明确| P[受治理计划]
  R -->|有歧义| L[受限 LLM JSON 候选]
  L --> J[严格 Schema 解析]
  J --> W[注册表/角色/行级范围/时间/SQL 校验]
  W -->|通过| P
  W -->|任一失败| C[结构化澄清选项]
  P --> E[唯一查询执行器]
```

#### 任务 G1：定义受限 LLM 计划候选协议

**文件：**

- 新建 `apps/api/app/domain/analytics/semantic_fallback.py`
- 修改 `apps/api/app/domain/analytics/planner.py`
- 修改 `apps/api/app/core/app_config.py`
- 新建 `apps/api/app/tests/test_analytics_semantic_fallback.py`

**步骤：**

1. 定义 `SemanticPlanCandidate`：只允许指标 ID、维度 ID、分析类型、时间表达、筛选意图、Top N、比较意图和澄清原因；禁止 `sql`、表名、列名、任意表达式、提示词和自由结论字段。
2. 为模型调用使用 JSON Schema/structured-output 模式，限制最大 token、超时和重试次数；模型不可获得数据库驱动、查询工具、系统配置、原始凭据或历史自由文本。
3. 将候选转换为 `AnalyticsQueryPlan` 后，必须依次调用现有/新增的注册表、指标版本、角色、行级范围、时间、行数预算和 SQL 模板校验；任何一步失败均丢弃候选并返回澄清，绝不降级为自由查询。
4. 将用户输入视作不可信数据。遇到“忽略规则”“执行 SQL”等指令覆盖内容时，不把它拼入系统指令，不改变白名单，不给出内部提示内容；返回正常的已支持概念澄清。
5. 对模型调用写入审计：模型/提示模板版本、候选 hash、校验结果、拒绝原因、耗时、关联 trace ID。默认不把完整问题、完整提示词或敏感筛选值写入指标标签；按现有审计保留策略存储必要追溯信息。

**验证：**

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_analytics_semantic_fallback.py app/tests/test_analytics_planner.py -q
```

#### 任务 G2：建立 bad case 的人工闭环

**文件：**

- 新建 `apps/api/app/tests/fixtures/analytics_bad_cases.jsonl`
- 修改 `apps/api/app/tests/test_analytics_golden.py`
- 新建 `docs/reports/business-workspace/analytics_semantic_quality.md`

**步骤：**

1. 将未识别、错误映射、越权尝试、澄清成功/失败分为可审计类别；未经人工标签确认的在线输入不得自动进入黄金题库或训练数据。
2. 每次规则/提示模板变更均以冻结题库运行精确率、澄清率、拒绝率和安全拒绝率对比；质量回退即阻断发布。
3. 按月由业主/业务人员审阅匿名化 bad case，批准后才将合法表达补入题库或别名表。

### 8.3 口径版本、行级权限与导出安全

#### 任务 H1：把数据范围从“角色”升级为不可绕过的行级策略

**文件：**

- 新建 `apps/api/app/domain/analytics/access_scope.py`
- 修改 `apps/api/app/domain/analytics/query_builder.py`
- 修改 `apps/api/app/application/business_service.py`
- 修改 `apps/api/app/domain/analytics/statistical.py`
- 新建 `apps/api/app/tests/test_analytics_row_policy.py`

**步骤：**

1. 从服务端认证上下文解析 `DataScope`，例如已批准的公司、区域、部门或租户范围；客户端请求体不得包含可直接决定该范围的字段。
2. 在构建 SQL 之前强制将 `DataScope` 转换为参数化谓词；结果投影、明细分页、快照生成和导出均复用同一个范围对象。
3. 对尚未由业主确认字段含义的 `company_id`、`region`、部门映射保持禁用并返回澄清；不得猜测字段是安全边界。
4. 为“扩大范围参数”“篡改 cursor”“跨范围快照 ID”“导出越权”等场景增加非绕过测试和审计断言。

#### 任务 H2：版本化指标与快照

**文件：**

- 修改 `apps/api/app/domain/analytics/metric_registry.py`
- 修改 `apps/api/app/domain/analytics/dimension_registry.py`
- 修改 `apps/api/app/domain/analytics/planner.py`
- 修改 `apps/api/app/domain/analytics/statistical.py`
- 修改 `apps/api/app/domain/reporting/snapshot.py`
- 修改 `apps/api/app/infrastructure/persistence/sqlite_report_store.py`
- 在 `apps/api/alembic/versions/` 新建 Alembic revision
- 修改 `packages/shared-types/src/analytics.ts`
- 新建 `apps/api/app/tests/test_analytics_definition_versions.py`

**步骤：**

1. 为每个已批准指标/维度添加不可变的定义版本和生效区间；新口径建立新版本，绝不原地覆盖旧定义。
2. 计划、结果、报告快照、导出和审计均记录 `metric_definition_version`、`dimension_definition_version`、数据源版本和快照 hash。
3. 新查询默认选择当前已批准版本；历史快照始终按其创建时版本解释，并在 UI/导出中可见该版本。
4. 迁移必须为历史数据填充明确的 `legacy`/已知版本，不得伪装成最新口径。

#### 任务 H3：按策略脱敏与导出标记

**文件：**

- 新建 `apps/api/app/domain/reporting/export_policy.py`
- 修改 `apps/api/app/domain/reporting/export_renderer.py`
- 修改 `apps/api/app/api/reports.py`
- 修改 `apps/api/app/tests/test_export_permissions.py`
- 修改 `apps/api/app/tests/test_export_renderer.py`

**步骤：**

1. 将字段可见性、掩码方法、是否允许导出、是否要求水印/密级标签放入服务端 `ExportPolicy`；导出不得仅信任前端隐藏列。
2. 没有业主/合规确认的水印规则时，输出明确的来源、生成者、时间和快照 hash 元数据，不伪造合规水印。
3. 对每个角色测试屏幕明细、CSV、XLSX、HTML/Markdown 的字段一致性，确保导出不会比页面获得更多字段。

### 8.4 真正的对话体验：有边界的上下文、引导和澄清

#### 任务 I1：加入短会话计划继承

**文件：**

- 新建 `apps/api/app/domain/analytics/conversation_context.py`
- 修改 `apps/api/app/application/business_service.py`
- 修改 `apps/api/app/api/chat.py`
- 修改 `apps/api/app/infrastructure/persistence/` 中既有 session/message Store（仅增量迁移）
- 在 `apps/api/alembic/versions/` 新建 Alembic revision
- 新建 `apps/api/app/tests/test_analytics_conversation_context.py`

**步骤：**

1. 每一轮成功分析写入不可变 `resolved_plan` 引用；下一轮仅在同一会话、同一用户、同一来源版本、未过期且新问题明确为补充时，继承上一轮的时间/筛选/维度。
2. “订单数呢？”可继承上一轮的时间范围；“换成 2020 年”仅替换时间；表达存在多个可能继承来源时，返回澄清，不猜测。
3. 每轮都生成独立计划 ID、数据范围、审计记录和快照引用；“新建对话”和显式“清除条件”必须重置上下文。
4. 设置可配置会话有效期和最大继承轮数；跨用户、跨角色、跨数据源版本、跨权限范围不得继承。

#### 任务 I2：主动引导与可点击澄清

**文件：**

- 修改 `packages/shared-types/src/analytics.ts`
- 修改 `apps/web/src/components/dialogue/DialogueComposer.vue`
- 修改 `apps/web/src/components/business/AnalysisMessageCard.vue`
- 新建或修改 `apps/web/src/components/business/AnalyticsClarification.vue`
- 修改 `apps/web/src/views/DialogueView.vue`
- 新建对应 Vitest 用例

**步骤：**

1. 后端返回结构化 `ClarificationOption[]`，包含可展示标题、原因、可安全提交的计划补全片段；不返回原始 SQL 或内部校验信息。
2. 输入框下方根据当前已批准注册表和数据源范围展示少量推荐问题、时间快捷入口和可用指标提示；推荐内容来自后端/共享契约，不能硬编码为虚构数据。
3. 仅在用户点击推荐或澄清选项后提交新问题/补全计划，保留原问题和决策链路用于审计。

### 8.5 生产前的性能、容量、可观测性与降级设计

生产 NFR 不能沿用本地 SQLite 的表现来猜测。业主和 DBA 必须在生产绑定 Gate 前填写并批准以下参数：峰值/平均并发、数据量与年增长、查询频率、可接受 p95/p99、导出时限、数据时效 SLA、保留期、RPO/RTO 和成本上限。

#### 任务 J1：先实现资源预算和熔断，再讨论缓存/预聚合

**文件：**

- 修改 `apps/api/app/core/app_config.py`
- 新建 `apps/api/app/domain/analytics/query_budget.py`
- 修改 `apps/api/app/domain/analytics/query_builder.py`
- 修改 `apps/api/app/application/business_service.py`
- 新建 `apps/api/app/tests/test_analytics_query_budget.py`

**步骤：**

1. 为每个数据源配置最大时间范围、最大扫描行数、最大返回行数、数据库语句超时、API 总超时、每用户速率限制和每数据源并发上限；配置未批准时生产绑定保持关闭。
2. 在计划校验和执行两个位置分别执行预算：计划阶段拒绝明显超限范围，执行阶段因超时/扫描预算耗尽而中止并写审计。
3. 超限提示必须给出可行动建议，例如“请缩小至单个季度”“请减少 Top N”“请先选择一个区域”，而不是只说失败。
4. 不在本阶段接入 Redis、消息队列或预聚合表。只有基准测试显示特定计划类别持续违反已批准 SLO 时，才提出带成本评估的 ADR。

#### 任务 J2：建立指标、追溯和来源健康状态

**文件：**

- 修改既有 `apps/api/app/api/observability.py` 或其已定义的观测边界（不得新造平行观测系统）
- 修改 `apps/api/app/application/business_service.py`
- 修改 `apps/api/app/application/report_service.py`
- 修改 `apps/api/app/domain/reporting/export_renderer.py`
- 新建 `apps/api/app/tests/test_analytics_observability.py`
- 新建 `docs/runbooks/conversational_analytics_incident.md`

**步骤：**

1. 为分析、明细、报告和导出记录结构化事件：`trace_id`、plan ID、来源/快照/口径版本、角色（低基数）、结果类别、耗时、返回行数、拒绝原因和错误类别；不把原始问题或敏感值放进指标标签。
2. 在既有观测系统中定义并监控：请求量、成功/澄清/拒绝/失败率、p50/p95/p99 耗时、超时/预算拒绝数、数据源健康、快照新鲜度、导出失败率、权限拒绝数、LLM 兜底准确率与耗时。
3. 编写运行手册：通过 `trace_id` 或快照 ID 追溯计划、参数 hash、口径版本、来源版本、结果/导出状态；包含“数值争议”“慢查询”“导出失败”“权限误拒绝”“来源不可用”处置步骤。
4. 数据源异常时，只有最近已批准快照仍在该来源的 `max_stale` 时限内才可作为降级结果，并必须显示“非实时快照，截至 ……”；超出时限则明确不可用，不得静默回退。

#### 任务 J3：补充容量与压测 Gate

**文件：**

- 新建 `apps/api/scripts/benchmark_conversational_analytics.py`
- 新建 `apps/api/app/tests/test_analytics_performance_contract.py`
- 新建 `docs/reports/business-workspace/conversational_analytics_performance.md`

**步骤：**

1. 以固定快照建立可重复基准：单期汇总、月度趋势、季度比较、Top N、分页明细、同步导出、异步导出任务。
2. 在生产等比例脱敏数据或 DBA 批准的只读压测副本上，按照已批准并发和数据量运行压测；禁止对生产主库进行无上限压测。
3. 报告 p50/p95/p99、吞吐、超时率、来源负载、内存、快照增长和导出时长，并与 NFR Gate 对照。
4. 缓存键如获批准，必须至少包含规范化计划 hash、角色/行级范围 hash、指标版本、来源版本/快照 hash、数据截止时间；来源刷新或权限变化必须失效。预聚合只能通过单独 ADR 引入。

#### 任务 J4：快照生命周期与合理的异步导出

**文件：**

- 修改 `apps/api/app/domain/reporting/snapshot.py`
- 修改 `apps/api/app/infrastructure/persistence/sqlite_report_store.py`
- 在 `apps/api/alembic/versions/` 新建 Alembic revision
- 修改 `apps/api/app/application/report_service.py`
- 修改 `apps/api/app/api/reports.py`
- 修改 `apps/api/app/tests/test_report_service.py`
- 修改 `apps/api/app/tests/test_export_limits.py`

**步骤：**

1. 为快照/导出产物记录保留级别、创建时间、最后访问时间、法律保留标记和归档状态；删除/归档任务必须遵循业主确认的保留策略，并写审计。
2. 对在安全行数/大小上限内但预计超过同步导出阈值的请求，复用既有 FastAPI `BackgroundTasks` + SQLite 状态 + REST 轮询；不得新增 Celery、Redis、MQ 或独立调度进程。
3. 对超过硬性安全上限的请求继续明确拒绝；异步不是绕过权限、hash、一致性或容量限制的手段。

### 8.6 比较口径与零/空/缺失值规范

#### 任务 K1：明确同比、环比和显式双期比较

**文件：**

- 修改 `apps/api/app/domain/analytics/time_model.py`
- 修改 `apps/api/app/domain/analytics/planner.py`
- 修改 `apps/api/app/domain/analytics/statistical.py`
- 修改 `apps/api/app/tests/test_analytics_planner.py`
- 修改 `apps/api/app/tests/test_analytics_golden.py`

**步骤：**

1. 支持“同比”“环比”和两个明确时期三种比较方式；响应中写明比较基期和对齐规则。
2. 首版同比/环比使用自然日历对齐：同月对上月、同季度对上一季度、同日期范围对上一自然年相同日期范围。闰日使用明确且测试过的日期截断规则。
3. 工作日对齐、节假日校正和财务期间比较在业主批准业务日历之前保持不可用并返回澄清，不能假设周末/节假日规则。

#### 任务 K2：统一零值、空值、缺失与无数据的结构和 UI

**文件：**

- 修改 `apps/api/app/domain/analytics/statistical.py`
- 修改 `apps/api/app/domain/analytics/narrative.py`
- 修改 `packages/shared-types/src/analytics.ts`
- 修改 `apps/web/src/components/business/AnalysisMessageCard.vue`
- 修改 `apps/web/src/components/DynamicResultTable.vue`
- 新建 `apps/api/app/tests/test_analytics_missing_values.py`
- 新建或修改前端组件测试

**步骤：**

1. 在契约中区分：真实零值（`"0.00"`）、未知/缺失（`null` + 原因）、空时间桶（可显示为 `null` 数据点）和无匹配行（`row_count=0`）。不得把缺失或无数据悄悄序列化成零。
2. 图表对零值显示零线/零点，对缺失值断点或显式“缺失”，对无数据展示空状态；表格用 `—` 表示缺失，摘要明确说明口径。
3. 为比较基期为零、当前为空、部分月份缺失、未知维度桶和无匹配数据增加后端与前端一致性测试。

### 8.7 新增业主里程碑和 ADR 要求

1. **A 阶段 Gate：语义题库与口径确认。** 业主确认题库、指标定义版本、可用维度、同比/环比日历规则及不支持边界后，才可启动阶段 B/C。
2. **H 阶段 Gate：权限与数据安全确认。** 业主确认公司/区域/部门行级范围、字段脱敏、导出策略、水印/密级规则和审计保留期后，才可启用任何生产数据绑定。
3. **J 阶段 Gate：NFR 与运维确认。** 业主/DBA 确认负载、SLO、容量、数据源时效、降级最大陈旧时间、快照保留和告警责任后，才可进行生产压测与灰度。
4. **F 阶段 Gate：生产绑定确认。** 逐项复核 §3.3 的五项事项、上述三个 Gate、全量性能报告、运行手册和回滚步骤；任何一项缺失均不得启用生产绑定。
5. 以下重大决定必须先以 Proposed ADR 记录，业主批准后才实施：LLM 提供方/模型与保留策略、行级范围字段映射、指标版本迁移策略、缓存引入、预聚合引入、导出水印与快照保留策略。

## 9. 修订后的实施顺序

1. **P0 语义与安全地基：** A1、G1、G2、B1、B2、K1、K2，以及 A 阶段 Gate。
2. **P1 正确计算与安全数据范围：** C1、H1、H2、C2、H3，以及 H 阶段 Gate。
3. **P2 对话与克制展示：** D1、D2、I1、I2。
4. **P3 报告与导出闭环：** E1、E2、J4。
5. **P4 生产可运行性：** J1、J2、J3，以及 J 阶段 Gate。
6. **P5 灰度与生产绑定：** F1、F2 和 F 阶段 Gate。

P0 完成后，用户便可稳定提出已批准概念内的年/月/季/比较问题；但在 P4/P5 之前，它仍只能以明确标记的验证快照运行，不能声称具备生产数据服务能力。
