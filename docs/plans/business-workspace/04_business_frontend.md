# Batch 4：Business Workspace Frontend

> 依赖：Batch 3（Analytics API 契约冻结）。
> 阻塞下游：Batch 5/6 的报表/导出 UI 建立在本批组件之上。
> 总纲见 [`00_master_plan.md`](00_master_plan.md) §23。

## 1. 任务目标

把 Batch 1 的 `BusinessView.vue` 占位页升级为真实的分析结果展示界面：KPI 卡片、折线/柱状/占比图、
Top N 表格、明细表、数据截止时间、数据来源、导出按钮入口（本批只做 UI 入口，真实导出留给
Batch 6）、空状态推荐问题。**必须复用现有组件，不新造与设计系统冲突的组件**。

## 2. 背景

主计划 §23 已核实可直接复用的组件：`ChartPanel.vue`（echarts 封装，折线/柱状/占比图）、
`MetricCard.vue`（KPI 卡片）、`DynamicResultTable.vue`（通用表格）。`ExportsPage.vue` 是纯占位页
（无 API 对接），本批不依赖它。当前路由是扁平结构，无 workspace 切换器。

## 3. 当前代码位置

- Batch 1 占位页：`apps/web/src/views/BusinessView.vue`
- 可复用组件：
  [`ChartPanel.vue`](../../../apps/web/src/modules/console/components/ChartPanel.vue)（1-130 行,
  props `title/subtitle/unit/timeRange/option/height/loading/empty`）、
  [`MetricCard.vue`](../../../apps/web/src/modules/console/components/MetricCard.vue)（1-34 行,
  props `icon/label/value/delta/deltaUp/tone`）、
  [`DynamicResultTable.vue`](../../../apps/web/src/components/DynamicResultTable.vue)（1-53 行,
  props `title?/columns/rows`）
- 消息展示参考：[`MessageBubble.vue`](../../../apps/web/src/components/MessageBubble.vue)、
  [`ChatContainer.vue`](../../../apps/web/src/components/ChatContainer.vue)
- 路由：[`apps/web/src/router/index.ts:9-27`](../../../apps/web/src/router/index.ts)
- SSE 类型：[`apps/web/src/types/events.ts`](../../../apps/web/src/types/events.ts)

## 4. 冻结契约

前端 TypeScript 类型必须与 Batch 3 后端 `StructuredAnalysisResult`/`ChartPayload` 逐字段镜像
（新建 `packages/shared-types/src/analytics.ts`，`apps/web/src/types/analytics.ts` 复用/重导出，
遵循现有 `events.ts`/`chat.ts` 的镜像模式）。

2026-07-13 修订注意：金额/数量字段在 Batch 3 API JSON 中为**字符串**（`Decimal` 精度保留，主计划
§17 序列化纪律）——前端类型镜像用 `string`，展示层只做本地化格式化；**禁止 `parseFloat` 后再参与
任何计算或求和**（前端只展示，不算数——数值计算的唯一入口在后端 Statistical Analyzer）。

## 5. 允许修改文件

- `apps/web/src/views/BusinessView.vue`（从占位页升级为真实展示）
- `apps/web/src/stores/analytics.ts`（新文件，管理分析结果状态、loading/empty/error）
- `apps/web/src/components/business/`（新目录：`AnalysisMessageCard.vue`、
  `AnalyticsEmptyState.vue` 等组合容器，内部**必须组合调用** `ChartPanel`/`MetricCard`/
  `DynamicResultTable`，不重新实现图表/卡片/表格渲染逻辑）
- `packages/shared-types/src/analytics.ts`（新文件）
- `apps/web/src/api/analytics.ts`（新文件，对接 Batch 3 API）
- `apps/web/src/router/index.ts`（`/business` 路由指向真实页面）
- 对应测试文件

## 6. 禁止修改文件

- `ChartPanel.vue`、`MetricCard.vue`、`DynamicResultTable.vue` 的 props 签名（如需扩展，只能新增
  可选 prop，不得破坏 Knowledge Workspace 现有用法——这三个组件当前已被 console 模块和
  chat/dialogue 场景使用）
- `apps/web/src/views/ChatView.vue`、`DialogueView.vue`、`KnowledgeView.vue`
- `apps/web/src/modules/console/` 下与本任务无关的既有页面

## 7. 实现要求

1. 分析消息卡（`AnalysisMessageCard.vue`）组合结构：摘要文本（narrative）→ KPI 卡片行
   （`MetricCard` 循环）→ 图表区（`ChartPanel`，按 `ChartPayload.chart_type` 选 line/bar/pie
   option）→ Top N/明细表（`DynamicResultTable`）→ 底部元信息条（数据截止时间 `data_as_of` +
   数据来源 `source_query_ids` 摘要 + 导出按钮，导出按钮本批只需可点击并给出"即将支持"提示或
   跳转占位，不接真实下载）。
2. loading/empty/error 三态：复用 `ChartPanel`/组件已有的 `loading`/`empty` prop，新增
   `AnalyticsErrorState`（分析失败时的友好提示，区分"能力未开放"和"查询出错"两种文案）。
3. 空状态推荐问题（主计划 §12 六个示例问题原样落地）：点击后直接填入输入框并触发提问。
4. 真实 API 对接（**不使用伪造指标冒充真数据**——这是业主原文明确要求）：所有展示数据必须来自
   Batch 3 API 的真实响应（Smoke Dataset 环境下即为 Smoke Dataset 的真实计算结果，不是前端硬编码
   mock）。

## 8. 测试要求

- `vue-tsc` 全绿。
- `eslint` 全绿。
- `vitest`：`AnalysisMessageCard.vue` 的渲染测试（给定 mock `StructuredAnalysisResult`，断言
  KPI/图表/表格正确渲染）、`analytics.ts` store 的 loading/empty/error 状态流转测试。
- `npm run build` 成功。
- Knowledge Workspace 相关既有测试（`ChatView`/`DialogueView`/`KnowledgeView` 测试套件）零回归。

## 9. 手工验证

1. 启动前后端，在 `/business` 页面用 Batch 2 黄金问题清单逐条提问，确认 KPI/图表/表格/数据截止
   时间/数据来源正确展示，且数值与 Batch 3 手工验证记录的 expected facts 一致。
2. 空状态点击推荐问题，确认能正确触发提问。
3. 切换 `/qa`、`/dialogue`、`/knowledge`、`/business` 四个页面，确认互不干扰、布局风格一致
   （用同一套设计 token，不产生视觉割裂）。
4. `resize_window` 验证移动端/平板宽度下 `AnalysisMessageCard` 的响应式表现。

## 10. Gate

- [ ] 前端全量检查（vue-tsc/eslint/vitest/build）全绿
- [ ] Knowledge Workspace 三个页面零回归
- [ ] 手工验证 4 项通过，附截图
- [ ] 未新造与 `ChartPanel`/`MetricCard`/`DynamicResultTable` 功能重复的组件

## 11. 阶段报告格式

`docs/reports/business-workspace/batch4_report.md`：新增组件清单、截图（KPI/图表/表格/空状态/
错误态各一张）、响应式验证截图、Knowledge Workspace 回归结果。

## 12. 提交纪律

同前序批次：Codex 不提交，完成后停止等待 Claude 复核。

## 13. Codex 执行提示词

> 业主把下方代码块整段复制给 Codex 即可开工。前置条件：Batch 1-3 已由 Claude 复核并提交。

```text
# Codex 任务书：Business Workspace Batch 4 — Business Workspace Frontend

你是 enterprise-rag-v2 仓库的实施工程师。本次只做 Batch 4，做完即停，等 Claude 复核。

## 第一步（必做，动手前）
1. 通读 docs/plans/business-workspace/00_master_plan.md（重点 §23）。
2. 通读 docs/plans/business-workspace/04_business_frontend.md——本批唯一实施依据。
3. 通读 Batch 3 阶段报告里的 API 契约说明，以及 packages/shared-types 现有镜像模式
   （events.ts / chat.ts）。
4. 运行 git status，把输出原样记进阶段报告开头；无关的未提交改动（尤其 KnowledgeView.vue）
   不得覆盖、不得 stage。

## 硬性纪律（违反任一条 = 本批直接判失败）
- 只改工单 §5 允许清单内的文件；§6 禁止清单绝对不碰。
- 禁止 git add / git commit / git push。
- 必须组合复用 ChartPanel.vue / MetricCard.vue / DynamicResultTable.vue，不得重写图表/卡片/
  表格渲染逻辑；不得改这三个组件的既有 props 签名（确需扩展只能加可选 prop 并在报告说明理由）。
- 展示数据必须来自 Batch 3 真实 API 响应（Smoke 数据的真实计算结果也算真数据）；禁止前端硬编码
  假指标冒充真数据。
- 前端 TypeScript 类型与后端 StructuredAnalysisResult/ChartPayload 逐字段镜像，走
  packages/shared-types/src/analytics.ts。
- 金额/数量字段 API 返回为字符串（Decimal 精度）；前端镜像类型用 string，只做展示格式化，禁止
  parseFloat 后再计算或求和。
- 导出按钮本批只做入口占位（点击提示"即将支持"），不接真实下载。
- /qa、/dialogue、/knowledge 三个现有页面零回归（既有测试全绿 + 手工检查布局与功能）。
- 卡壳规则：3 次未过 → 写 docs/reports/BLOCKERS.md → 停下等 Claude。

## Gate（全绿才算完成，自检结果逐项写进报告）
- cd apps/web && npx vue-tsc --noEmit && npx eslint . --ext .ts,.vue && npx vitest run
  && npm run build 全绿
- cd apps/api && .venv/Scripts/python -m pytest 全绿（证明后端零改动零回归）
- git diff --check 无空白错误
- 工单 §9 手工验证 4 项完成并附截图（KPI/图表/表格/空状态/错误态/响应式），§10 清单逐项勾选

## 交付物
1. 代码 + 测试（工单 §7/§8）。
2. docs/reports/business-workspace/batch4_report.md（含各状态截图、Knowledge 回归结果）。
3. 停止，等待 Claude 复核。
```
