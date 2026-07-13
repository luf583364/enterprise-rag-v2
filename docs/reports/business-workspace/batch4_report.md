# Business Workspace Batch 4 阶段报告

## 0. 动手前 `git status` 原始输出

```text
warning: unable to access 'C:\Users\19161/.config/git/ignore': Permission denied
warning: unable to access 'C:\Users\19161/.config/git/ignore': Permission denied
On branch main
Your branch is up to date with 'origin/main'.

Changes not staged for commit:
  (use "git add <file>..." to update what will be committed)
  (use "git restore <file>..." to discard changes in working directory)
	modified:   apps/api/app/api/admin.py
	modified:   apps/api/app/api/chat.py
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
	modified:   docs/reports/BLOCKERS.md
	modified:   packages/shared-types/src/chat.ts

Untracked files:
  (use "git add <file>..." to include in what will be committed)
	apps/api/alembic/versions/20260713_0002_add_workspace_mode.py
	apps/api/app/application/business_service.py
	apps/api/app/domain/analytics/
	apps/api/app/domain/workspace/
	apps/api/app/tests/test_analytics_golden.py
	apps/api/app/tests/test_analytics_planner.py
	apps/api/app/tests/test_analytics_query_builder.py
	apps/api/app/tests/test_business_analytics_service.py
	apps/api/app/tests/test_metric_dimension_registry.py
	apps/api/app/tests/test_narrative_policy.py
	apps/api/app/tests/test_sales_smoke_dataset.py
	apps/api/app/tests/test_source_binding_contract.py
	apps/api/app/tests/test_statistical_analyzer.py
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

上述 Backend、Retrieval、KnowledgeView、路由及 Batch 1-3 改动均为本批开始前已有内容。本批没有覆盖、
回退或暂存它们，且未执行 `git add`、`git commit` 或 `git push`。`/business` 路由在 Batch 1 已正确
指向 `BusinessView.vue`，因此本批没有为路由制造无意义 diff。

## 1. 实现结果与文件清单

Batch 4 已把 Business Workspace 占位页升级为结构化分析界面，真实数据流为：

```text
推荐问题/输入框
  -> Pinia analytics store (empty/loading/success/error)
  -> POST /api/business/analytics
  -> Batch 3 BusinessAnalyticsResponse
  -> AnalysisMessageCard 组合层
       -> MetricCard
       -> ChartPanel / ECharts
       -> DynamicResultTable
  -> data_as_of / source_query_ids / 导出占位
```

新增或更新文件：

- `packages/shared-types/src/analytics.ts`：逐字段镜像 `ChartPayload`、
  `StructuredAnalysisResult`、Planner decision 及结构化 API 请求/响应；KPI Decimal 值固定为
  `string`。Web 通过 `@shared/analytics` 直接引用唯一类型源，没有创建第二份类型定义。
- `apps/web/src/api/analytics.ts`：结构化分析 API 客户端，透传现有 API key 和 AbortSignal。
- `apps/web/src/stores/analytics.ts`：`empty/loading/success/error` 状态流，并区分
  `capability_not_ready` 与 `query_error`。
- `apps/web/src/components/business/AnalysisMessageCard.vue`：摘要、KPI、line/bar/pie、表格、
  data_as_of、source_query_ids、导出入口的组合容器。
- `apps/web/src/components/business/AnalyticsEmptyState.vue`：六个可执行黄金推荐问题。
- `apps/web/src/components/business/AnalyticsErrorState.vue`：能力未开放与查询失败两类文案。
- `apps/web/src/views/BusinessView.vue`：接入 Store/API，保留 `ChatContainer` 复用并组合分析卡。
- `apps/web/e2e/batch4_manual.mjs`：本地 Chrome 真实 UI/API 验收脚本，不包含 API key 或模拟指标。
- 对应测试：`AnalysisMessageCard.test.ts`、`analytics.test.ts`、`BusinessView.test.ts`。

未修改 `ChartPanel.vue`、`MetricCard.vue`、`DynamicResultTable.vue`，三个组件的 props 签名完全未变。
前端不含 `parseFloat`、`Number(...)` 或 `.reduce(...)` 数值重算；ECharts 接收后端返回的 Decimal
字符串，KPI 的千分位由纯字符串分段完成。

## 2. 真实 API 与 UI 黄金对拍

验收环境为正在运行的 Batch 2 `sales_smoke.db` 与 Batch 3 结构化 API。浏览器逐条输入问题并在
`AnalysisMessageCard` DOM 中等待 expected facts；不是组件 mock，也没有前端硬编码结果。

| UI 问题 | 页面实际命中 | 结果 |
| --- | --- | --- |
| 本月销售额是多少？ | `¥33,775.89` | 通过 |
| 本月订单数是多少？ | `订单数 / 7` | 通过 |
| 查看最近12个月销售额趋势 | `2025-01 / 27887.51` | 通过 |
| 本月销售额同比如何？ | `8.16%` | 通过 |
| 本月销售额环比如何？ | `25.82%` | 通过 |
| 销售额 Top 10 客户有哪些？ | `C010 / 35087.18` | 通过 |
| 本月各区域销售额占比 | `East / 11726.80 / 34.72` | 通过 |
| 环比下降最多的产品 | `P300 / -11448.28` | 通过 |

机器可读证据在 [manual-evidence.json](screenshots/batch4/manual-evidence.json)。其中同时断言：

- `recommendedTriggered=true`：点击空态推荐问题后自动填入并发起真实查询。
- `hasKpi/hasTable/hasSource/hasChartCanvas=true`。
- `/qa`、`/dialogue`、`/knowledge` 的最终 path 正确，且 `hasInvalidKey=false`、
  `hasErrorBanner=false`。

## 3. 状态与视觉截图

### 3.1 空状态与推荐问题

![Business Workspace 空状态](screenshots/batch4/batch4-empty-desktop.png)

主计划只保留了“六个示例问题”的引用，没有保存逐字文本。本批以 Batch 2 黄金 fixture 的前六个独立
问题为唯一来源：销售额、订单数、12 个月趋势、同比、环比、Top 10；没有把同比和环比合并成后端无法
一次表达的单一 `ComparisonType`。

### 3.2 KPI、摘要与真实响应

![KPI 与分析摘要](screenshots/batch4/batch4-result-desktop.png)

### 3.3 图表、表格、截止时间与来源

![占比图与结果表](screenshots/batch4/batch4-result-chart.png)

![数据来源与导出占位提示](screenshots/batch4/batch4-result-table-meta.png)

导出按钮仅显示“导出功能即将支持”，没有下载请求、文件生成或虚假完成状态。

### 3.4 真实错误态

![跨单位数量查询触发的错误态](screenshots/batch4/batch4-error-desktop.png)

该状态由真实问题“全部销售数量是多少？”触发 Batch 3 跨单位拒绝并返回
`analytics_execution_failed`，不是前端伪造错误。Store 专项测试同时覆盖
`capability_not_ready` 的独立文案分支。

### 3.5 响应式

平板 768×1024：

![平板响应式](screenshots/batch4/batch4-result-tablet.png)

移动端 390×844（截图按设备像素比 2 输出）：

![移动端响应式](screenshots/batch4/batch4-result-mobile.png)

KPI 自动单列，图表容器收缩，表格保持横向滚动能力，元信息与导出按钮在窄屏堆叠；没有改动现有全局
侧栏的响应式行为。

## 4. Knowledge Workspace 零回归

使用有效的现有环境授权逐页导航并截图，未修改 `ChatView.vue`、`DialogueView.vue`、
`KnowledgeView.vue` 或三个页面的 Store/API：

| 页面 | 自动检查 | 截图 |
| --- | --- | --- |
| `/qa` | path 正确，无 invalid key，无 error banner | [QA](screenshots/batch4/batch4-regression-qa.png) |
| `/dialogue` | path 正确，无 invalid key，无 error banner | [Dialogue](screenshots/batch4/batch4-regression-dialogue.png) |
| `/knowledge` | path 正确，知识库真实加载，无 invalid key/error banner | [Knowledge](screenshots/batch4/batch4-regression-knowledge.png) |

Vitest 中既有 `KnowledgeView.test.ts` 7 项、Chat Store 8 项、Dialogue 共用 transport/route 相关测试
随全量 58 项一起通过。

## 5. 自动 Gate

| 检查 | 结果 |
| --- | --- |
| `cd apps/web && npx vue-tsc --noEmit` | 通过，0 error |
| `cd apps/web && npx eslint . --ext .ts,.vue` | 通过，0 warning/error |
| `cd apps/web && npx vitest run` | `18 files / 58 tests passed` |
| `cd apps/web && npm run build` | 通过，Vite `2567 modules transformed` |
| `cd apps/api && .venv/Scripts/python.exe -m pytest` | `481 passed, 8 skipped, 0 failed/error` |
| `git diff --check` | 通过，无输出 |
| 前端 Decimal 重算扫描 | `NO_FRONTEND_NUMERIC_RECALC_MATCH` |

构建仍显示既有 ECharts `ChartPanel` chunk 大于 500 kB 的 Vite 建议性 warning；构建退出码为 0，且本批
按工单复用该组件，没有越界调整全局代码分包。后端测试只有既有 Starlette deprecation 与 pytest cache
权限两条 warning，无失败或错误。

## 6. 工单 §9 手工验证与 §10 Gate

1. [x] 在 `/business` 逐条输入 8 类黄金问题；KPI、line/pie/bar 数据、表格、data_as_of、来源与
   Batch 3 expected facts 一致。
2. [x] 空状态点击推荐问题可直接触发查询，证据 `recommendedTriggered=true`。
3. [x] `/qa`、`/dialogue`、`/knowledge`、`/business` 互不干扰，使用同一套全局 token；三张回归
   截图与无错误断言已留存。
4. [x] 768×1024 与 390×844 响应式验证通过并附截图。

- [x] 前端全量检查全绿。
- [x] Knowledge Workspace 三个页面零回归。
- [x] 手工验证四项通过并附截图。
- [x] 未新造重复的图表、KPI 卡片或动态表格组件。
- [x] 后端全量测试通过，Batch 4 没有后端代码改动。
- [x] 未执行任何 Git stage/commit/push。

Batch 4 到此停止，等待 Claude 复核；未开始 Batch 5。
