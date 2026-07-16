# 第一阶段：可信描述性分析实施计划

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 在不开放通用 NL2SQL、不依赖 RAG 和原因推断的前提下，把现有 Business Workspace 收敛为可用于首轮付费试点的可信描述性分析产品：用户可按自然语言指定已支持的时间、指标、维度和分析操作，系统确定性查数，自动选择克制图表，提供范围内明细并生成可追溯报告。

**Architecture:** 保留现有 `AnalyticsPlanner -> AnalyticsQueryPlan -> governed query -> StructuredAnalysisResult -> ReportSnapshot` 主链。规则解析优先，受限 LLM 只产生封闭词汇表内的候选计划，所有路径共用注册表、权限、时间、预算和 SQL 校验；展示由后端确定性 `PresentationSpec` 驱动，前端只组合现有 KPI、图表和表格组件。第一阶段只输出 T0 数据事实，不产生知识背景、原因、建议或预测。

**Tech Stack:** Python 3.11、FastAPI、Pydantic v2、SQLAlchemy/Alembic、受治理 SQLite 验证快照、Vue 3、TypeScript、Pinia、ECharts、pytest、Vitest。

---

## 1. 阶段定位

第一阶段完成后，产品应当能够回答“2020 年第三季度销售情况”“2020 年每月销售额趋势”“对比 2019 和 2020 年销售额与订单数”等同类表达，而不是只能匹配几句固定问题。自由度来自受治理计划的组合，不来自自由生成 SQL。

本阶段的商业目标是形成一个可以给首批制造业客户演示和付费试点的 T0 产品，不宣称已经达到多企业规模化生产标准。

### 1.1 完成定义

一条问题必须完整经过以下链路：

```text
用户问题
  -> 规则解析/受限语义候选
  -> AnalyticsQueryPlan
  -> 注册表、权限、时间、预算、SQL 校验
  -> 确定性 SQL/Python 计算
  -> StructuredAnalysisResult
  -> PresentationSpec
  -> KPI + 一张主图 + 短摘要 + 范围内明细
  -> 不可变 ReportSnapshot
  -> HTML/Markdown/CSV/XLSX 导出
```

### 1.2 阶段内支持范围

| 类别 | 首版范围 |
| --- | --- |
| 时间 | 年、半年、季度、月、明确日期区间；“最近 N 月”相对数据截止时间而非系统当前时间 |
| 指标 | `sales_amount_total`、`order_count`、`avg_order_value`；其他指标只有业主确认且注册表为 `ready` 后开放 |
| 分析操作 | 汇总、趋势、显式双期对比、同比、环比、Top N、分布/占比、范围内明细 |
| 维度 | 只开放字段含义和数据质量均已确认的客户、产品、区域、渠道等维度；未确认维度进入澄清 |
| 展示 | 1–3 个 KPI、一张主图、一段事实摘要、一个主表、明确的明细入口 |
| 导出 | HTML/Markdown、CSV、XLSX；全部读取不可变快照 |
| 数据来源 | 当前仅 `LF_CESHI` 受治理验证快照；来源、日期范围和 `data_as_of` 必须可见 |

### 1.3 明确不做

- 不做自由 NL2SQL、用户 SQL、`SELECT *` 或数据库结构探查。
- 不做 RAG 联动、原因分析、行动建议、因果判断和预测；这些在后续阶段叠加。
- 不修改生产 Oracle/MySQL，不把本地快照伪装成实时生产源。
- 不为每一种问法手工制作一套页面，不让 LLM 决定图表或数字。
- 不展示“数据库所有列和所有行”；明细只包含当前计划范围内、当前角色允许的字段和行。
- 不引入 Redis、Celery、MQ、Kubernetes、通用缓存平台或新图表引擎。

## 2. 单人执行规则与时间

- 全职等效周期：12–16 周；兼职时按实际每周投入等比例延长。
- WIP 上限为 1；一次只实施一个批次，一个批次同时闭环契约、代码、测试和报告。
- 每批建议 1–2 周；单个补丁尽量控制在一个职责内，不把规划、SQL、展示和导出同时重写。
- 当前工作区已有大量未提交改动。开始实施前先完成 S1.0，后续只做增量编辑，不覆盖、不回退、不 stage 无关文件。
- 本计划本身不授权 `git add`、`git commit`、`git push`，也不授权启用生产数据绑定。
- 同一失败最多尝试三次；第三次仍未定位，记录到 `docs/reports/BLOCKERS.md` 后停止该批次，先做不依赖该阻塞项的下一项。

## 3. 关键契约

### 3.1 受治理查询计划

`AnalyticsQueryPlan` 必须显式记录：

```text
plan_id
analysis_type
metric_ids[]
dimension_ids[]
time_range
comparison
comparison_time_range?
granularity?
filters[]
top_n?
definition_versions
source_profile
data_scope
```

客户端不得提交 SQL、表名、列名或可扩大权限范围的 `data_scope`。未命中注册表、版本不是 `ready`、时间不完整、维度未确认或预算超限时，返回结构化澄清，不进入查询执行。

### 3.2 数值与时间纪律

- 金额、数量、比例、同比、环比、占比全部用 `Decimal`，API 以字符串返回。
- `avg_order_value = sales_amount_total / count_distinct(order_id)`，禁止对行均价直接 `AVG`。
- 跨 `quantity_unit` 无换算表时拒绝数量聚合。
- 同比/环比采用自然日历对齐；工作日、财务期间和节假日日历未获批准前不支持。
- 区分真实零值、缺失值、空时间桶和无匹配记录，不能全部转成 0。

### 3.3 展示纪律

后端纯函数生成 `PresentationSpec`，只允许以下模板：

1. 单期汇总：KPI + 汇总表，不强行画图。
2. 时期对比：对比 KPI + 双期柱状图 + 对比表。
3. 月/季趋势：KPI + 折线图 + 分期表。
4. Top N：KPI + 横向柱状图 + 排名表。
5. 分布/占比：分类不超过 8 个时使用饼/环图，否则使用柱状图。
6. 明细：范围摘要 + 分页表格，不放装饰性图表。

每张结果卡最多一张主图、一个主表。前端不得把 Decimal 转为浮点后重新求和或计算同比。

## 4. 双周批次

### S1.0：冻结现状与可重复基线（1–2 周）

**目标：** 在继续叠加能力前，确认当前 Batch 1–7、LF_CESHI、报告和导出的真实状态。

**文件：**

- 新建 `docs/reports/business-workspace/solo_m0_baseline.md`
- 只读核对 `docs/reports/business-workspace/lf_ceshi_reconciliation_and_analytics.md`
- 只读核对 `apps/api/config/application.local.yaml`
- 只读核对 `apps/api/data/lf_ceshi_analytics.db`

**步骤：**

1. 原样记录 `git status`，按“用户原有改动 / Batch 产物 / 第一阶段待做”归类。
2. 记录每个 SQLite 文件、表、行数、数据日期范围、内容 hash 和当前实际绑定。
3. 固定后端 5100、前端 5173 的启动方式及健康检查。
4. 用直接 SQL 对拍 2018、2019、2020 年销售额、订单数、平均订单金额和月度序列。
5. 跑完整 Gate；所有失败写明复现步骤、责任文件和严重级别。

**Gate：** 未知失败为 0；来源标识、启动方式和固定真值可重复。若不通过，不修改分析能力。

### S1.1：黄金题库与业务口径冻结（2 周）

**目标：** 先定义“什么问题必须正确”，再改解析器。

**文件：**

- 新建 `apps/api/app/tests/fixtures/analytics_question_cases.json`
- 修改 `apps/api/app/tests/test_analytics_planner.py`
- 修改 `apps/api/app/tests/test_analytics_golden.py`
- 新建 `docs/reports/business-workspace/analytics_semantic_quality.md`

**步骤：**

1. 建立 40–60 条冻结问题，覆盖年、半年、季度、月、日期区间、同比、环比、双期对比、趋势、Top N、分布、明细、无数据、未支持维度和因果边界。
2. 每个支持问题记录预期计划；每个数值用 SQLite 直接 SQL 计算 Decimal 字符串真值，禁止人工估算。
3. 同一语义至少加入 3 种自然表达，证明系统不是记固定句子。
4. 加入提示注入、SQL 请求、未确认指标、缺失时间和越权范围等拒绝样例。
5. 业主签字确认 `ORDERSTATE=5`、销售额、订单去重、平均订单金额以及可用维度。

**Gate：** 题库和口径经业主确认后才进入 S1.2；后续任何规则改动不得修改期望真值来迁就实现。

### S1.2：时间、指标、维度和语义计划（2–3 周）

**目标：** 支持同类自然表达自由组合，同时保持封闭治理。

**文件：**

- 修改 `apps/api/app/domain/analytics/time_model.py`
- 修改 `apps/api/app/domain/analytics/planner.py`
- 修改 `apps/api/app/domain/analytics/metric_registry.py`
- 修改 `apps/api/app/domain/analytics/dimension_registry.py`
- 新建 `apps/api/app/domain/analytics/semantic_fallback.py`
- 新建 `apps/api/app/tests/test_analytics_semantic_fallback.py`
- 修改 `apps/api/app/tests/test_analytics_planner.py`

**步骤：**

1. 先写失败测试：解析年、半年、季度、月、日期区间、最近 N 月和两个命名时期。
2. 实现纯时间解析；“第三季度”缺年份时必须澄清，“最近一年”基于来源截止日期解析。
3. 将指标、维度、分析操作、比较和粒度别名集中到注册表/单一常量，禁止散落特例。
4. 规则路径先执行；规则无法无歧义解析时才允许调用受限 LLM。
5. `SemanticPlanCandidate` 只包含白名单 ID、时间表达、分析类型、Top N、筛选候选和澄清理由；禁止 SQL、表列名和自由结论。
6. 候选必须再次通过与规则路径相同的 Schema、注册表、权限、时间、预算和 SQL 校验；任一步失败即澄清。
7. 记录 bad case，但未经人工确认不得自动进入规则、训练集或黄金题库。

**Gate：** 支持题库计划匹配率 100%；不支持问题澄清/拒绝率 100%；不存在绕过注册表的模型特殊通道。

### S1.3：确定性查询、统计和缺失值（2 周）

**目标：** 所有展示数字都能与直接 SQL 对拍。

**文件：**

- 修改 `apps/api/app/domain/analytics/query_builder.py`
- 修改 `apps/api/app/domain/analytics/statistical.py`
- 修改 `apps/api/app/domain/analytics/narrative.py`
- 修改 `apps/api/app/tests/test_analytics_query_builder.py`
- 新建 `apps/api/app/tests/test_analytics_statistics.py`
- 新建 `apps/api/app/tests/test_analytics_missing_values.py`

**步骤：**

1. 先为月/季分组、命名双期、同比、环比、Top N 和分布写失败测试。
2. 所有模板继续通过 `validate_governed_template()` 和现有 catalog 校验；禁止原始 `execute_sql(sql)` 和字符串插值。
3. 通过规范化 `sale_date` 执行分期，通过计划中的明确范围执行比较。
4. 实现 Decimal 统计、零基数保护、未知桶和数量单位拒绝。
5. 契约区分真实零、`null + reason`、空时间桶和 `row_count=0`。
6. 叙事只引用结构化结果中的数字；数字不一致时自动回退模板。

**Gate：** 黄金题库的数值、排序、占比和变化率与直接 SQL 100% 一致；代码路径无 float 金额运算。

### S1.4：确定性展示与范围内明细（2–3 周）

**目标：** 用一套动态布局覆盖不同年份、季度、月份和分析类型，而不是预设每个问题的页面。

**文件：**

- 新建 `apps/api/app/domain/analytics/presentation.py`
- 新建 `apps/api/app/tests/test_analytics_presentation.py`
- 修改 `packages/shared-types/src/analytics.ts`
- 修改 `apps/web/src/api/business.ts`
- 修改 `apps/web/src/components/business/AnalysisMessageCard.vue`
- 修改 `apps/web/src/components/business/AnalysisMessageCard.test.ts`
- 复用 `apps/web/src/modules/console/components/ChartPanel.vue`
- 复用 `apps/web/src/modules/console/components/MetricCard.vue`
- 复用 `apps/web/src/components/DynamicResultTable.vue`
- 新建 `apps/api/app/tests/test_business_analytics_details.py`

**步骤：**

1. 先为六种结果模板和空结果写 `PresentationSpec` 失败测试。
2. 实现 `build_presentation(plan, result)` 纯函数；图表和显示顺序只由计划与结果形状决定。
3. 在共享类型中逐字段镜像，Decimal 继续使用 `string`。
4. 简化结果卡片为“范围/来源 -> KPI -> 一张主图 -> 短摘要 -> 主表 -> 明细/导出”。
5. 明细只返回批准字段和第一页；新增已鉴权分页接口，绑定计划 ID、来源版本和 `data_as_of`，不得重新解释任意客户端筛选。
6. 测试汇总、趋势、对比、排名、分布、明细、无数据、错误和窄屏。

**Gate：** 同一种分析类型在不同年份/季度自动复用同一模板；不同结果形状自动切换模板；前端无硬编码业务数字和二次数值计算。

### S1.5：有限多轮、主动引导和澄清（1–2 周）

**目标：** 从单次查询工具升级为有边界的对话分析。

**文件：**

- 新建 `apps/api/app/domain/analytics/conversation_context.py`
- 修改 `apps/api/app/application/business_service.py`
- 修改 `apps/api/app/api/chat.py`
- 新建 `apps/api/app/tests/test_analytics_conversation_context.py`
- 新建 `apps/web/src/components/business/AnalyticsClarification.vue`
- 修改 `apps/web/src/components/dialogue/DialogueComposer.vue`
- 修改 `apps/web/src/views/DialogueView.vue`
- 修改 `packages/shared-types/src/analytics.ts`

**步骤：**

1. 每轮成功分析保存不可变计划引用；只在同会话、同用户、同来源版本、同权限范围和未过期时继承。
2. 支持“订单数呢？”继承时间、“换成 2020 年”仅替换时间、“按月看”仅增加粒度。
3. 跨用户、跨来源、跨权限或存在多个可能上下文时必须澄清。
4. 返回结构化 `ClarificationOption[]`，前端显示可点击修正项。
5. 推荐问题来自后端当前注册表和来源能力，不硬编码不存在的数据维度。

**Gate：** 每轮仍生成独立 plan ID 和审计记录；上下文不能扩大权限或绕过计划校验。

### S1.6：报告、导出、预算与最小可观测性（2–3 周）

**目标：** 页面、明细和导出使用同一事实快照，并能定位数据争议。

**文件：**

- 修改 `apps/api/app/domain/reporting/snapshot.py`
- 修改 `apps/api/app/application/report_service.py`
- 修改 `apps/api/app/domain/reporting/export_renderer.py`
- 修改 `apps/api/app/api/reports.py`
- 新建 `apps/api/app/domain/analytics/query_budget.py`
- 新建 `apps/api/app/tests/test_analytics_query_budget.py`
- 修改 `apps/api/app/tests/test_report_service.py`
- 修改 `apps/api/app/tests/test_export_consistency.py`
- 修改 `apps/api/app/tests/test_export_limits.py`
- 修改 `apps/api/app/tests/test_export_permissions.py`
- 新建 `docs/runbooks/conversational_analytics_incident.md`

**步骤：**

1. 快照保存计划、结果、批准的明细投影、来源、口径版本、`data_as_of`、trace ID 和 content hash。
2. 导出只读快照，绝不重新执行分析计划；页面与 HTML/Markdown/CSV/XLSX 数值逐项一致。
3. 实现最大时间范围、返回行数、数据库超时、API 总超时和每来源并发预算。
4. 超限提示给出“缩小到季度”“减少 Top N”“选择单一维度”等可执行建议。
5. 记录成功、澄清、拒绝、失败、耗时、行数、来源版本和拒绝原因；不把敏感问题文本放入指标标签。
6. 运行手册覆盖数值争议、慢查询、来源不可用、导出失败和权限拒绝。

**Gate：** 通过 trace ID/快照 ID 可追溯计划、来源、口径和导出；任何导出 hash 不一致、权限不足或超过硬上限均拒绝并审计。

### S1.7：首轮试点验收（1–2 周）

**目标：** 证明它解决业务问题，而不只是通过单元测试。

**步骤：**

1. 选定 20–30 个真实高频经营问题，由业主确认期望计划和真值。
2. 让至少 3 名目标用户或设计伙伴在不看示例答案的情况下提问。
3. 记录一次完成率、澄清后完成率、错误识别率、数值争议、平均耗时和报告制作时间。
4. 对 bad case 只做分类和人工标注；未证明为系统性问题前不加入特殊 `if`。
5. 输出 `docs/reports/business-workspace/stage1_acceptance_report.md`，由业主决定是否进入 RAG 联动阶段。

## 5. 验收指标

### 5.1 功能与可信度

- 冻结支持题库的计划和数值正确率：100%。
- 未支持/有歧义问题进入澄清或拒绝：100%，不得编造。
- 页面、明细、报告和导出数值一致率：100%。
- 所有结果显示数据来源、数据范围、截止时间、口径版本和限制说明。
- 因果、预测和建议类问题只返回冻结边界话术。
- 同一问题的重复执行在同一来源版本上产生一致事实结果。

### 5.2 体验

- 一般分析卡只显示一张主图，不堆叠无必要图表。
- 年、季度、月和双期对比不需要单独开发页面。
- 澄清提供可点击选项；短追问可在安全边界内继承上下文。
- 无数据、真实零、缺失值、错误和来源陈旧有不同且明确的表现。

### 5.3 初始工程目标

以下是本地 1.4 万行 LF_CESHI 快照的初始基准，不是生产 SLA；生产数值由首个客户和 DBA 另行确认：

- 聚合/趋势 API p95 小于 2 秒。
- 明细第一页 p95 小于 2 秒。
- 安全范围内导出可完成且不静默截断。
- 全部超时、预算拒绝和权限拒绝均有结构化错误与 trace ID。

## 6. 业主必须确认的五个卡点

1. `ORDERSTATE=5` 是否代表有效/完成订单，以及退款、取消、重复订单如何处理。
2. 销售额、订单数、平均订单金额的正式定义和版本号。
3. 客户、产品、区域、渠道中哪些维度当前可信、哪些保持禁用。
4. 页面和导出允许显示的明细字段、脱敏方式与最大范围。
5. 首轮试点使用验证快照还是经独立审批的只读生产绑定；本计划默认前者。

未确认项不得由代码或 LLM 猜测。

## 7. 每批统一验证命令

后端：

```powershell
cd apps/api
.venv/Scripts/python.exe -m pytest
.venv/Scripts/python.exe -m ruff format --check .
.venv/Scripts/python.exe -m ruff check .
```

前端：

```powershell
cd apps/web
npx vue-tsc --noEmit
npx eslint . --ext .ts,.vue
npx vitest run
npm run build
```

仓库：

```powershell
git diff --check
```

每个批次还必须运行其精确测试文件；不能通过弱化断言、修改黄金真值或用 mock 冒充真实数据让 Gate 变绿。

## 8. 第一批立即执行清单

当前只启动 S1.0，不同时开始 S1.1：

1. 新建 `solo_m0_baseline.md` 并原样记录 `git status`。
2. 盘点现有 SQLite、配置绑定、来源标签和 2018–2020 数据范围。
3. 对拍三个年度的汇总和月度真值。
4. 跑完整后端、前端和差异检查。
5. 将失败按阻塞/高/中/低排序。
6. Gate 通过后，再为 S1.1 生成单独的两周任务书。

第一阶段 Gate 通过后保留并持续复用这条主干；后续既可以按真实价值继续增加已批准的描述性指标、维度和图表模板，也可以在同一个 `BusinessAnalysisBundle` 上进入第二阶段产品实体与 RAG 证据联动，不另建一套分析产品。
