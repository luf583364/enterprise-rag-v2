# 单人团队制造业智能分析产品实施计划

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 以单人可持续交付为约束，在同一套制造业智能分析产品中先完成可信描述性分析主干，再在这条主干上累积叠加 RAG 证据、诊断性原因分析、因果分析、预测分析和多企业复用。

**Architecture:** 保留现有 FastAPI、Pydantic、受治理查询、Vue、RAG、报告快照与导出框架；业务数据先映射为版本化规范模型，再由确定性计算产生事实。RAG 只提供带引用的内部/外部背景，诊断、因果和预测分别使用独立契约、验证方式与发布 Gate，禁止把 LLM 的自然语言推断当作数据事实或因果证明。

**Tech Stack:** Python 3.11、FastAPI、Pydantic v2、SQLAlchemy/Alembic、SQLite 验证快照、受治理 Oracle/MySQL 只读绑定、Vue 3、TypeScript、Pinia、ECharts、现有向量检索、pytest、Vitest；新增因果或预测库必须经过独立 ADR，不在本计划中预先锁定。

---

## 1. 本计划的定位

本计划是产品级总路线，统筹以下已有文档：

- 描述性分析技术细则：`docs/plans/2026-07-14-governed-conversational-analytics.zh-CN.md`
- 治理护栏提案：`docs/decisions/2026-07-15-conversational-analytics-guardrails.md`
- LF_CESHI 数据验证结论：`docs/reports/business-workspace/lf_ceshi_reconciliation_and_analytics.md`

实施时每次只开启一个两周批次；每个批次再从本计划拆出文件级任务书。产品能力按阶段累积，后续阶段不能复制或替换前一阶段的查询、展示、快照与导出主链路。

### 1.1 计划假设

1. 团队只有一名全职等效开发者；如果只能兼职，所有周期按实际每周投入时间同比放大。
2. 首个交付对象是一家制造企业、一个销售分析业务域、一个经过治理的数据源、一个知识库空间。
3. 当前 LF_CESHI 只能验证 2018–2020 年销售/物流快照，不能声称覆盖 2021–2022 年，更不是生产实时数据。
4. `ORDERSTATE=5`、销售额、产品、客户、区域等口径在业主确认前只能用于验证，不能启用生产绑定。
5. 单人团队不建设微服务、Kubernetes、Redis、MQ、通用 NL2SQL、通用 GraphRAG 或完整 SaaS 计费系统，除非真实负载和客户需求证明必要。

### 1.2 可交付时间预期（全职等效）

| 里程碑 | 累计周期 | 可以对外承诺的能力 |
| --- | ---: | --- |
| 准备阶段 P0 | 2–3 周 | 当前代码、数据、测试、启动和来源标识可重复；它不是产品功能阶段 |
| 产品阶段一：描述性分析 | 3–5 个月 | 年/月/季、同比环比、趋势、排名、明细、报告导出 |
| 产品阶段二：描述性 + RAG | 累计 5–7 个月 | 保留阶段一全部能力，叠加产品实体、知识证据和综合报告 |
| 首个客户发布 Gate | 累计 7–10 个月 | 为阶段一、二补齐真实绑定、权限、监控、备份和部署能力 |
| 产品阶段三：描述性 + RAG + 诊断 | 累计 10–15 个月 | 继续叠加候选因素、支持/反对证据、缺失证据和可信度 |
| 产品阶段四：继续叠加因果或预测 | 累计 15–24 个月以上 | 仅对少数已批准问题和产品开放，不拆成另一套产品 |
| 产品阶段五：多企业复用 | 首个客户稳定后持续 | 将已验证主链路配置化；每家企业仍需数据实施和口径确认 |

这些是工程规划估算，不是交付承诺。每个阶段是否开始由上一阶段 Gate 决定，而不是由日期决定。

### 1.3 累积式产品原则

阶段不是彼此独立的完整项目，而是同一个结果对象、同一个页面和同一份报告逐步增加可选章节：

```text
阶段一结果 = 描述性事实
阶段二结果 = 描述性事实 + 产品知识证据
阶段三结果 = 描述性事实 + 产品知识证据 + 诊断假设
阶段四结果 = 描述性事实 + 产品知识证据 + 诊断假设 + 因果证据/预测结果
```

建议由一个组合契约承载累积结果：

```text
BusinessAnalysisBundle
  facts: StructuredAnalysisResult
  knowledge_context?: KnowledgeEnrichment
  diagnostic_analysis?: DiagnosticAnalysis
  causal_analysis?: CausalAnalysis
  forecast?: ForecastResult
  analysis_trace: AnalysisTrace
  trust_level: T0 | T1 | T2 | T3 | T4
  report_snapshot_id?: string
```

其中 `facts` 永远先产生，并保持与阶段一逐字段兼容；后续字段全部可选。任何增强模块失败时，只降级隐藏该模块，不能破坏已经成功的描述性结果。

## 2. 产品可信等级

任何输出都必须标明属于哪一等级，前端和导出报告使用相同标签。可信等级是累积结果中不同章节的证据强度，不代表五套独立产品。

| 等级 | 名称 | 系统能说什么 | 系统不能说什么 |
| --- | --- | --- | --- |
| T0 | 数据事实 | “2020 年销售额为……”“近 6 个月下降……” | 不能解释原因 |
| T1 | 知识背景 | “知识库记录该产品在 3 月调价”并附引用 | 不能说调价导致下降 |
| T2 | 诊断假设 | “调价与下降时间一致，是候选因素；库存数据尚缺失” | 不能宣称因果成立 |
| T3 | 因果证据 | “在已声明假设、对照与反驳测试下，估计影响为……” | 不能超出模型适用范围 |
| T4 | 预测结果 | “未来 3 个月预测区间为……，历史回测误差为……” | 不能把点预测当保证 |

### 2.1 统一报告结构

无论处于哪个等级，报告保持以下稳定结构；未开放的章节隐藏，不生成空内容：

1. 问题、产品、统计范围和口径版本；
2. 确定性 KPI、主图和查询范围内明细；
3. 内部知识库证据与引用；
4. 外部市场/政策证据与来源时效；
5. 候选因素及支持证据、反对证据、缺失证据；
6. 因果检验或预测回测（仅 T3/T4）；
7. 中肯结论、可信等级与限制说明；
8. 数据源版本、知识库版本、模型/提示版本、trace ID 和快照 hash。

## 3. 目标架构

```mermaid
flowchart TB
  Q[用户问题] --> CR[对话上下文解析]
  CR --> SP[受治理语义计划]
  SP --> DB[确定性业务数据查询]
  DB --> F[T0 数据事实]

  SP --> PI[产品主数据解析]
  PI --> KR[企业知识库检索]
  PI --> ER[受批准外部证据源]
  KR --> K[T1 内部背景证据]
  ER --> X[T1 外部背景证据]

  F --> DH[诊断假设引擎]
  K --> DH
  X --> DH
  DH --> H[T2 候选原因与反证]

  H --> CG[业主确认因果图与识别策略]
  CG --> CA[T3 因果估计与反驳]

  F --> FM[预测模型与滚动回测]
  H --> FM
  FM --> P[T4 预测区间]

  F --> RS[不可变分析/报告快照]
  K --> RS
  X --> RS
  H --> RS
  CA --> RS
  P --> RS
  RS --> UI[KPI + 单主图 + 证据 + 明细]
  RS --> EX[HTML/Markdown + CSV + XLSX]
```

### 3.1 可复用平台层

以下能力应跨企业复用：会话、鉴权、审计、受治理查询、查询预算、结果契约、图表组件、明细分页、报告快照、导出、RAG 引用、监控和运行手册。

所有阶段复用同一个 `AnalysisOrchestrator`：先执行描述性事实，再依据能力开关和问题类型顺序附加知识证据、诊断、因果或预测结果。不得为每个阶段复制 `BusinessService`、SQL 管线、消息渲染器或导出服务。

### 3.2 每家企业必须配置或确认的业务包

每家企业仍需提供：数据源绑定、字段映射、指标/维度定义、有效订单规则、产品主数据、行级权限、知识库空间、数据刷新 SLA、外部证据源、黄金题库和验收真值。

不要修改客户数据库结构来迁就应用。通过只读视图、Query Catalog 或本地快照，将不同源表映射为规范模型。

## 4. 单人工作制度

### 4.1 同时进行的工作上限

- WIP 上限为 1：同一时间只允许一个功能批次处于 `in_progress`。
- 每批 1–2 周，只解决一个跨层责任；代码、契约、测试和文档在同一批闭环。
- 不在同一批同时修改描述性计算、RAG 检索内部实现和预测模型。
- 当前工作区已有大量未提交改动；开始 P0 前必须先形成文件归属清单，不能覆盖、回退或顺手整理无关修改。

### 4.2 每周时间分配

| 工作 | 建议比例 |
| --- | ---: |
| 功能与数据实现 | 50% |
| 自动化测试、黄金真值、回归 | 25% |
| 数据口径、文档、客户确认 | 15% |
| 运维、备份、技术债和缓冲 | 10% |

每六周至少安排一周只处理回归、文档、部署和遗留问题，不启动新能力。

### 4.3 单人停止规则

出现以下任一情况就停止扩展范围：

1. 同一问题连续三次修复/验证失败，记录 `docs/reports/BLOCKERS.md`；
2. 数值无法由直接 SQL 或确定性 Python 对拍；
3. 产品、客户、状态、金额等业务含义无人确认；
4. 新功能要求静默放宽权限、查询预算或因果措辞；
5. 全量后端或前端 Gate 未通过；
6. 当前两周批次超过原范围 30%，将新增需求放回 backlog。

## 5. 准备阶段 P0 — 基线可重复与工作区收敛（2–3 周）

**目标：** 先让当前 Batch 1–7、LF_CESHI 快照、前后端启动、描述性分析和导出形成可重复基线，避免在不稳定工作区上继续叠加能力。P0 只是施工准备，不计入产品能力阶段。

### 任务 P0.1：建立当前改动清单和基线报告

**文件：**

- 新建 `docs/reports/business-workspace/solo_m0_baseline.md`
- 只读核对 `docs/reports/business-workspace/batch1_report.md` 至 `batch7_report.md`（存在者）
- 只读核对 `docs/reports/business-workspace/lf_ceshi_reconciliation_and_analytics.md`

**步骤：**

1. 原样记录 `git status`，按“已有用户改动 / Batch 产物 / 新路线待做”分类；不 stage、不回退。
2. 记录当前 SQLite 文件、表、行数、数据日期范围和当前 `application.local.yaml` 实际绑定。
3. 记录后端 5100、前端 5173 的唯一启动方式和健康检查。
4. 用固定问题验证 2018、2019、2020 年真值、来源标识、报告和导出状态。

### 任务 P0.2：跑完整回归并冻结缺陷清单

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

**Gate P0：** 已知失败均有归属和复现步骤；未知失败为 0；启动、数据来源和核心真值可重复。未通过则不进入产品阶段一。

## 6. 产品阶段一 — 可信描述性分析主干（10–16 周）

**目标：** 在 LF_CESHI 验证快照上稳定回答已批准指标的年、半年、季度、月份、同比、环比、趋势、排名和明细问题，并生成克制、统一的图表与报告。

详细文件级要求以 `2026-07-14-governed-conversational-analytics.zh-CN.md` 的 P0–P3 为准；单人执行顺序重新收敛如下。

### 批次 S1.1：黄金题库和口径冻结（2 周）

**核心文件：**

- `apps/api/app/tests/fixtures/analytics_question_cases.json`
- `apps/api/app/tests/test_analytics_planner.py`
- `apps/api/app/tests/test_analytics_golden.py`
- `docs/reports/business-workspace/analytics_semantic_quality.md`

**交付：** 覆盖年、半年、季度、月、同比、环比、显式双期、趋势、Top N、无数据、未支持维度和因果边界的冻结题库；每个数值由直接 SQL 计算真值。

### 批次 S1.2：时间、指标、维度与受限语义候选（2–3 周）

**核心文件：**

- `apps/api/app/domain/analytics/time_model.py`
- `apps/api/app/domain/analytics/planner.py`
- 新建 `apps/api/app/domain/analytics/semantic_fallback.py`
- `apps/api/app/domain/analytics/metric_registry.py`
- `apps/api/app/domain/analytics/dimension_registry.py`

**交付：** 规则优先；LLM 只允许输出封闭 JSON 候选，不能生成 SQL；任何未通过 Schema、注册表、权限、时间和 SQL 校验的候选进入澄清。

### 批次 S1.3：确定性统计与缺失值规范（2 周）

**核心文件：**

- `apps/api/app/domain/analytics/query_builder.py`
- `apps/api/app/domain/analytics/statistical.py`
- `apps/api/app/domain/analytics/narrative.py`
- 新建 `apps/api/app/tests/test_analytics_missing_values.py`

**交付：** Decimal-only；客单价走 sum/count_distinct；跨单位拒绝；区分真实零、缺失、空时间桶和无匹配数据；同比环比写明基期和自然日历对齐规则。

### 批次 S1.4：确定性展示、明细和澄清交互（2–3 周）

**核心文件：**

- 新建 `apps/api/app/domain/analytics/presentation.py`
- `packages/shared-types/src/analytics.ts`
- `apps/web/src/components/business/AnalysisMessageCard.vue`
- `apps/web/src/components/DynamicResultTable.vue`
- 新建 `apps/web/src/components/business/AnalyticsClarification.vue`

**交付：** 1–3 个 KPI、一张主图、一段事实摘要、查询范围内明细、可点击澄清；前端不做 Decimal 运算，不伪装服务端思考过程。

### 批次 S1.5：报告、导出、查询预算和最小观测（2–4 周）

**核心文件：**

- `apps/api/app/application/report_service.py`
- `apps/api/app/domain/reporting/snapshot.py`
- `apps/api/app/domain/reporting/export_renderer.py`
- `apps/api/app/api/reports.py`
- 新建 `apps/api/app/domain/analytics/query_budget.py`
- 新建 `docs/runbooks/conversational_analytics_incident.md`

**交付：** 不可变快照、HTML/Markdown/CSV/XLSX、一致性 hash、权限审计、超时/行数预算、trace ID、来源/口径版本和基础运行手册。

### 阶段一可继续叠加的描述性能力

阶段一并非只交付几个固定问法。核心链路稳定后，可在同一阶段按价值继续叠加已批准的描述性能力，例如更多时间粒度、客户/产品/渠道/区域维度、贡献度、结构变化、异常波动提示和多轮条件继承。每个新增能力仍需注册表、黄金题库和确定性计算，不另起一套页面或 SQL 执行链路。

**Gate S1：**

1. 冻结支持题库的计划和数值 100% 通过；未知表达只能正确澄清，不能编造。
2. 2018–2020 真值与 Oracle/SQLite 直接 SQL 对拍一致。
3. 任一数据结果都可追溯至计划、查询 ID、来源、口径版本和截止时间。
4. 因果问法只返回冻结边界话术。
5. 全量后端、前端、lint、build 和 `git diff --check` 全绿。

## 7. 产品阶段二 — 在描述性结果上叠加产品实体与 RAG 证据（6–10 周）

**目标：** 用户询问某产品近半年/一年销售情况时，继续使用阶段一产生 T0 数据事实，再在同一分析卡片和报告快照中叠加该产品的内部知识背景。阶段二不得复制阶段一的查询、图表或导出管线。

### 任务 S2.1：建立产品主数据桥梁

**文件：**

- 新建 `apps/api/app/domain/analytics/product_identity.py`
- 新建 `apps/api/app/domain/analytics/product_knowledge_binding.py`
- 新建 `apps/api/config/product_knowledge_bindings.example.yaml`
- 新建 `apps/api/app/tests/test_product_identity.py`

**契约：**

```text
ProductIdentity
  product_master_id
  source_product_ids[]
  canonical_name
  aliases[]
  product_series
  kb_id
  status: draft | owner_confirmed | enabled
  version
```

**规则：** 数据库 `product_id` 与知识库文档必须通过 `product_master_id` 连接；名称模糊匹配只能提出待确认候选，不能自动建立生产关联。

### 任务 S2.2：为产品文档建立可治理元数据

**文件：**

- 修改既有文档上传/元数据 schema（以当前实现为准）
- 修改 `apps/api/app/domain/retrieval/metadata.py`
- 新建 `apps/api/app/tests/test_product_knowledge_metadata.py`
- 新建 `docs/migration/product_knowledge_metadata.md`

**最低元数据：** `product_master_id`、文档类型、事件日期/生效日期、版本、来源部门、有效状态、保密等级。不得只靠文件名猜产品。

### 任务 S2.3：升级 enrichment 为实体约束检索

**文件：**

- 修改 `apps/api/app/domain/analytics/enrichment.py`
- 修改 `apps/api/app/application/business_service.py`
- 复用 `app.schemas.events.CitationItem`，不创建第二套引用结构
- 修改 `apps/api/app/tests/test_enrichment_flag_on.py`
- 修改 `apps/api/app/tests/test_enrichment_no_causal_leak.py`

**步骤：**

1. 仅在计划包含已确认 `product_master_id` 且 enrichment flag 开启时触发一次检索。
2. 检索限定到对应 `kb_id` 和产品元数据；无可靠绑定时显示“产品知识未绑定”，不做全库模糊拼接。
3. `knowledge_enrichment` 始终独立于 KPI、图表、事实摘要；引用失败不影响 T0 分析。
4. 固定免责声明升级为：“以下为与产品/时期相关的知识背景，用于形成待验证假设，不构成因果证明。”

### 任务 S2.4：展示可审计分析过程

**文件：**

- 新建 `apps/api/app/domain/analytics/analysis_trace.py`
- 修改 `packages/shared-types/src/analytics.ts`
- 新建 `apps/web/src/components/business/AnalysisEvidenceTrace.vue`
- 修改 `apps/web/src/components/business/AnalysisMessageCard.vue`

**只展示：** 问题解析、口径、数据范围、产品绑定、确定性计算、检索来源、证据数量、限制和可信等级。不得展示模型内部思维链。

### 任务 S2.5：综合报告快照

**报告章节：** 数据事实、产品资料证据、内部事件时间线、待验证因素、限制说明。导出只读取快照，知识库更新不能改写旧报告。

**Gate S2：**

1. 选取 10–20 个产品建立人工确认绑定；每个测试问题的引用确实属于该产品。
2. enrichment 开关关闭时，T0 结果与阶段一基线逐字段一致。
3. 知识库文字不能进入核心数值结论，不能出现无证据因果措辞。
4. 报告中的每条知识性陈述均有 `CitationItem`，并可定位到原文。

## 8. 贯穿阶段一、二的首个客户发布 Gate（8–12 周，可穿插执行）

**目标：** 这不是第三套产品能力，而是为阶段一、二补齐部署、恢复、追溯和安全条件。优先使用定时只读快照；客户和 DBA 批准前不做生产实时直连。

### 批次 R1：来源绑定和口径版本

- 完成 `SalesSourceBinding` 的字段调查和业主确认；
- 版本化指标、维度、有效订单规则和产品绑定；
- 数据刷新生成不可变 `source_version` 和质量报告；
- 对缺失、重复、异常日期、跨系统不一致设拒绝/隔离规则。

### 批次 R2：权限与导出安全

- 服务端认证上下文生成不可篡改 `DataScope`；
- 查询、明细、报告和导出复用同一行级范围；
- 按角色应用字段脱敏和 `ExportPolicy`；
- 水印/密级规则由客户确认后启用。

### 批次 R3：运行与故障处置

- 查询预算、超时、并发限制和可行动的超限提示；
- 数据源健康、快照新鲜度、分析/导出成功率和 p95/p99；
- 备份、恢复演练、快照保留和审计保留；
- 数据源失败时，仅在 `max_stale` 内显示“非实时快照”；超出则明确不可用。

### 批次 R4：首个客户验收

- 客户选定 20–30 个高价值问题；
- 客户/DBA 对每个口径、权限和黄金事实签字确认；
- 连续试运行至少一个完整数据刷新周期；
- 记录错误识别、数据争议、查询超时和导出失败。

**发布 Gate：** 运行手册、备份恢复、权限非绕过、来源降级、性能报告和客户题库全部通过，阶段一、二的累积版本才可称为“企业可用版”。

## 9. 产品阶段三 — 在现有结果上叠加诊断性原因分析（12–20 周）

**目标：** 保留阶段一的数据事实和阶段二的知识证据，在同一个 `BusinessAnalysisBundle` 中继续叠加少数产品的 T2 候选因素分析，不宣称正式因果。

### 9.1 先补齐因素数据，不先写 LLM Prompt

优先建设以下结构化因素；缺失时明确显示“无法判断”：

| 因素 | 所需数据 |
| --- | --- |
| 价格 | 标价、成交价、折扣、调价生效日期 |
| 库存 | 可用库存、缺货天数、补货日期 |
| 交付 | 承诺/实际交期、延迟天数、取消原因 |
| 质量 | 退货、投诉、质量事故、批次 |
| 客户 | 新增/流失客户、大客户贡献变化 |
| 渠道/地区 | 渠道、区域、销售组织变化 |
| 营销 | 活动周期、投入、目标产品 |
| 外部环境 | 受批准行业指标、原料价格、政策、汇率及其时效/许可 |

### 9.2 新增诊断契约

**建议文件：**

- 新建 `apps/api/app/domain/diagnostics/models.py`
- 新建 `apps/api/app/domain/diagnostics/factor_registry.py`
- 新建 `apps/api/app/domain/diagnostics/analyzer.py`
- 新建 `apps/api/app/domain/diagnostics/policy.py`
- 新建 `apps/api/app/tests/test_diagnostic_analysis.py`
- 新建 `packages/shared-types/src/diagnostics.ts`

```text
DiagnosticHypothesis
  factor_id
  statement
  supporting_evidence[]
  contradicting_evidence[]
  missing_evidence[]
  temporal_alignment
  association_strength
  confidence: insufficient | weak | moderate
  causal_claim_allowed: false
```

LLM 只能把确定性检验结果和已引用证据组织成语言，不能自行新增因素分数或把相关性改写为因果。

### 9.3 外部证据源治理

每个外部源必须记录发布方、许可、地域、产品映射、更新频率、数据截止时间、可信等级和引用 URL。首版不做开放互联网自动搜索后直接下结论；先使用人工批准的行业报告、政策文件和结构化指标。

### 9.4 试点范围

只选一个问题，例如“产品 A 近半年销量下降的候选因素”。先支持 5–10 个产品和 3–5 个因素，不建设通用根因引擎。

**Gate S3：** 业务人员逐条评价候选因素是否有证据、是否漏掉明显反证、措辞是否越界；任何无引用事实、无数据分数或因果词泄漏均阻断发布。

## 10. 产品阶段四 A — 继续叠加正式因果分析（12–24 周，条件式）

正式因果分析不是阶段三的自然“开关”，只有满足以下前提才启动；它输出到现有分析组合和报告，不能另建一套用户入口：

1. 有明确可干预因素，例如调价、营销活动、交付改进；
2. 有处理前后数据和合理对照组/自然实验；
3. 关键混杂因素已记录；
4. 业主确认因果图、识别假设和允许的措辞；
5. 产品阶段三已证明这个问题存在稳定业务价值。

### 最小试点

只实现一个因果问题，例如“某次调价对产品 A 销量的影响”。新增独立 `domain/causal/`，采用“建模 → 可识别性 → 估计 → 反驳/敏感性检验”流程。是否引入 DoWhy/EconML 等库必须先写 ADR、固定版本并验证许可证与离线可部署性。

**输出必须包含：** 因果图版本、处理/结果变量、调整集、识别假设、估计方法、效应区间、安慰剂/子样本/敏感性测试和不可识别说明。

**Gate S4A：** 反驳测试失败、假设不成立或对照不足时，结果降回 T2，不显示“导致”或“影响了多少”。

## 11. 产品阶段四 B — 继续叠加预测分析 MVP（12–20 周，可与阶段四 A 二选一）

单人团队同一时间只能选择阶段四 A 或四 B，建议先做更容易获得连续历史数据的预测 MVP。预测结果仍附加在同一产品分析、明细和报告链路中。

### 11.1 试点范围

- 选择 5–20 个核心产品；
- 选择一种固定粒度（月或周）和一个预测时长；
- 只使用已知在预测时刻可获得的外生变量；
- 稀疏/间歇需求产品单独分组，不与连续销量产品混用。

### 11.2 建议文件边界

- 新建 `apps/api/app/domain/forecasting/models.py`
- 新建 `apps/api/app/domain/forecasting/dataset.py`
- 新建 `apps/api/app/domain/forecasting/backtest.py`
- 新建 `apps/api/app/domain/forecasting/registry.py`
- 新建 `apps/api/app/tests/test_forecasting_backtest.py`
- 新建 `packages/shared-types/src/forecasting.ts`

### 11.3 评估纪律

1. 先建立 naive/seasonal-naive 基线，再评估 ETS/ARIMA 或其他候选；不能因模型更复杂就采用。
2. 使用滚动时间窗口回测，记录每个 cutoff 的实际值和预测值。
3. 输出点预测、预测区间、WAPE/MASE/sMAPE 等经业主选择的指标、区间覆盖率和数据截止时间。
4. 只有稳定优于批准基线且跨窗口没有明显退化的模型才可发布。
5. LLM 只解释模型卡和回测事实，不能生成预测数字。

**Gate S4B：** 模型未优于季节性基线、历史覆盖不足、数据漂移或区间失真时，不上线预测，只显示“当前数据不足以提供可靠预测”。

## 12. 产品阶段五 — 累积能力的多企业复用（首个客户稳定后）

**目标：** 从真实接入经验抽象产品，而不是提前猜测所有制造企业的共性。

### 12.1 先服务化接入，再逐步配置化

前 3–5 家客户采用“标准产品 + 一次性数据实施服务”：

- 执行只读 schema/profile；
- 自动生成字段映射候选；
- 人工一次确认业务口径和权限；
- 生成版本化企业配置包；
- 运行企业专属黄金题库和数据质量报告。

### 12.2 企业配置包

```text
TenantAnalyticsProfile
  tenant_id
  source_bindings[]
  metric_versions[]
  dimension_versions[]
  data_scope_policy
  product_identity_registry
  knowledge_bases[]
  external_sources[]
  query_budgets
  freshness_policy
  export_policy
```

租户隔离必须覆盖数据库查询、向量知识库、报告快照、导出文件、审计与缓存键。多租户管理 UI、计费和自助接入在前三家客户流程稳定之前不做。

## 13. 单人优先级与明确后置项

### 现在必须完成

- 准备阶段 P0；
- 产品阶段一描述性分析；
- 产品阶段二产品实体与 RAG 证据；
- 贯穿阶段一、二的首个客户发布能力。

### 有客户数据和真实需求后再做

- 产品阶段三诊断性因素分析；
- 产品阶段四正式因果或预测，二选一；
- 产品阶段五多企业配置化。

### 暂不做

- 自由 NL2SQL；
- 全行业通用原因分析；
- 所有 SKU 自动预测；
- 开放互联网内容直接进入结论；
- 通用知识图谱平台；
- 微服务拆分、Redis、Celery、Kafka、Kubernetes；
- 自助式多租户 SaaS、计费与复杂工作流。

## 14. 产品验收指标

### 描述性分析

- 冻结支持题库数值准确率 100%；
- 不支持/歧义问题进入澄清率 100%；
- 数据来源、口径、截止时间和限制说明可见；
- 页面、明细、导出数值一致。

### RAG 联动

- 产品绑定经过人工确认；
- 引用对应正确产品、正确版本和正确有效期；
- 每条知识性结论有引用；
- enrichment 关闭时 T0 结果逐字段不变；
- 无因果措辞泄漏。

### 诊断、因果和预测

- T2 每个因素同时容纳支持、反对和缺失证据；
- T3 具备识别假设、反驳测试和效应区间；
- T4 具备滚动回测、基线比较和预测区间；
- 不能通过 Gate 时自动降级到较低可信等级。

## 15. 主要风险与缓解

| 风险 | 影响 | 缓解方式 |
| --- | --- | --- |
| 单人范围失控 | 长期无法交付 | WIP=1、两周批次、阶段 Gate、明确后置清单 |
| 当前工作区改动过多 | 覆盖或误回退已有成果 | P0 建清单；只做增量；不 stage/回退无关文件 |
| 企业字段和口径不统一 | 数值正确但业务含义错误 | 版本化 SourceBinding、业主确认、企业黄金题库 |
| 产品编码与文档无法可靠关联 | RAG 找错产品 | `product_master_id`、人工确认、元数据过滤 |
| RAG 把背景写成原因 | 误导业主 | T0/T1 分区、固定免责声明、因果词策略测试 |
| 外部环境资料陈旧或无许可 | 报告不可信或合规风险 | ExternalSourceRegistry、许可/时效/引用、人工批准 |
| 原因分析缺少结构化因素 | 只能生成故事 | 先建设价格/库存/交付/质量等数据，再做 T2 |
| 预测历史不足或漂移 | 预测误导经营 | 基线、滚动回测、区间、漂移监控、不达标不发布 |
| 单点人员风险 | 维护中断 | 自动化脚本、运行手册、备份恢复、每阶段报告 |

## 16. 当前立即执行的下一批

下一批只执行**准备阶段 P0**，不开始新的分析能力：

1. 生成工作区改动归属清单；
2. 跑完整后端/前端 Gate；
3. 固定 LF_CESHI 数据范围、来源配置与真值问题；
4. 验证描述性分析、报告、导出和 enrichment 开关的真实现状；
5. 将失败项写进 `solo_m0_baseline.md`，按阻塞/高/中/低排序；
6. P0 通过后，再从产品阶段一 S1.1 拆出首个两周任务书。

本计划不授权修改生产 Oracle/MySQL，不授权自动提交 Git，也不授权跳过业主口径确认。
