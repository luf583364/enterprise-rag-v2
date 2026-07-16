# Business Workspace Batch 7 阶段报告

## 0. 开工时工作区状态（原样记录）

```text
warning: unable to access 'C:\Users\19161/.config/git/ignore': Permission denied
warning: unable to access 'C:\Users\19161/.config/git/ignore': Permission denied
On branch main
Your branch is ahead of 'origin/main' by 3 commits.
  (use "git push" to publish your local commits)

Changes not staged for commit:
  (use "git add/rm <file>..." to update what will be committed)
  (use "git restore <file>..." to discard changes in working directory)
	modified:   apps/api/app/api/admin.py
	modified:   apps/api/app/api/documents.py
	modified:   apps/api/app/api/reports.py
	modified:   apps/api/app/application/container.py
	modified:   apps/api/app/application/ingestion_service.py
	modified:   apps/api/app/domain/retrieval/chunker.py
	modified:   apps/api/app/domain/retrieval/planner.py
	modified:   apps/api/app/infrastructure/persistence/tables.py
	modified:   apps/api/app/infrastructure/vector/base.py
	modified:   apps/api/app/infrastructure/vector/memory_store.py
	modified:   apps/api/app/infrastructure/vector/sqlite_store.py
	modified:   apps/api/app/tests/test_admin.py
	modified:   apps/api/app/tests/test_ingestion.py
	modified:   apps/api/app/tests/test_persistence_sqlite.py
	modified:   apps/api/app/tests/test_retrieval_answer.py
	modified:   apps/api/app/tests/test_retrieval_infra.py
	modified:   apps/web/src/api/analytics.ts
	modified:   apps/web/src/api/chat.ts
	modified:   apps/web/src/components/CitationBadges.vue
	modified:   apps/web/src/components/MessageBubble.vue
	modified:   apps/web/src/components/dialogue/DialogueComposer.vue
	modified:   apps/web/src/modules/console/pages/ExportsPage.vue
	modified:   apps/web/src/stores/chat.ts
	modified:   apps/web/src/stores/dialogue.ts
	modified:   apps/web/src/views/DialogueView.vue
	modified:   apps/web/src/views/KnowledgeView.test.ts
	modified:   apps/web/src/views/KnowledgeView.vue
	deleted:    docs/decisions/table_mapping_pipeline_plan.md
	modified:   docs/learning/engineering-memory.md
	modified:   packages/shared-types/src/index.ts

Untracked files:
  (use "git add <file>..." to include in what will be committed)
	apps/api/alembic/versions/20260714_0004_report_snapshot_export.py
	apps/api/app/domain/reporting/csv_writer.py
	apps/api/app/domain/reporting/export_renderer.py
	apps/api/app/domain/reporting/markdown_renderer.py
	apps/api/app/domain/reporting/xlsx_writer.py
	apps/api/app/tests/_report_export_fixtures.py
	apps/api/app/tests/test_export_consistency.py
	apps/api/app/tests/test_export_limits.py
	apps/api/app/tests/test_export_permissions.py
	apps/api/app/tests/test_export_renderer.py
	apps/web/e2e/frontend_validation_manual.mjs
	apps/web/src/api/business.test.ts
	apps/web/src/api/business.ts
	apps/web/src/api/reportExport.test.ts
	apps/web/src/api/reportExport.ts
	apps/web/src/components/CitationBadges.test.ts
	apps/web/src/components/business/AnalysisContextPanel.vue
	apps/web/src/components/business/BusinessMessageRenderer.test.ts
	apps/web/src/components/business/BusinessMessageRenderer.vue
	apps/web/src/components/business/BusinessStatusCard.vue
	apps/web/src/modules/console/pages/ExportsPage.test.ts
	apps/web/src/stores/dialogue.business.test.ts
	apps/web/src/views/DialogueView.test.ts
	docs/learning/daily/2026-07-13.md
	docs/reports/business-workspace/batch6_report.md
	docs/reports/business-workspace/frontend_validation_report.md
	docs/reports/business-workspace/lf_ceshi_reconciliation_and_analytics.md
	docs/reports/business-workspace/or_order_descriptive_analytics_audit.md
	docs/reports/business-workspace/screenshots/frontend-validation/
	packages/shared-types/src/business.ts
	scripts/audit_or_order_readonly.py
	scripts/reconcile_lu_lf_test_tables.py

no changes added to commit (use "git add" and/or "git commit -a")
```

以上无关改动均未覆盖、回退或暂存。本批未执行 `git add`、`git commit`、`git push` 或打标签。

## 1. 实施结果

Batch 7 已完成 Optional RAG Enrichment 与发布前全链路 Smoke：

- 新增默认关闭的 `analytics.enrichment` 配置，包含最大引用数与触发维度。
- 新增 `KnowledgeEnricher`，只在配置维度命中且分析结果存在具体维度值时调用现有检索服务一次。
- `KnowledgeEnrichment` 直接复用冻结的 `CitationItem`；未修改 `schemas/events.py`，未创建平行引用结构。
- `StructuredAnalysisResult` 仅新增可选字段 `knowledge_enrichment`；原字段及含义保持不变。
- Narrative 在 enrichment 之前生成，知识背景不会进入核心数值结论；前端以独立区块展示固定免责声明与引用。
- 新增一键 Smoke 脚本，串联固定 Smoke 数据、黄金分析、报告快照、Markdown/HTML/CSV/XLSX 导出及可选 enrichment。

### 1.1 工单允许清单补充说明

工单 §5 未列出完成运行时接线和结果契约所必需的四个现有文件。开工后已向业主说明该缺口，业主回复“继续”，据此只做下列最小增量修改：

- `apps/api/app/domain/analytics/statistical.py`：仅新增可选 `knowledge_enrichment` 字段。
- `apps/api/app/application/business_service.py`：在既有分析主流程末端注入 enrichment，不复制分析管线。
- `apps/api/app/core/app_config.py`：让既有配置模型接受 `analytics` 配置块。
- `apps/api/app/api/chat.py`：把既有 RetrievalService 和配置注入 BusinessService。

实施期间工作区出现了同批次的并行改动；本次逐文件审阅后在其上增量整合，没有覆盖无关工作。禁止目录 `domain/retrieval/`、`grounded_prompt.py` 和冻结 SSE 契约均未修改。

## 2. Enrichment 开关对比

| 场景 | 检索次数 | 核心分析字段 | Narrative | `knowledge_enrichment` |
|---|---:|---|---|---|
| 默认配置 / `enabled=false` | 0 | 与 Batch 3 基线逐字段一致 | 不变 | `None` |
| `enabled=true`，触发维度未命中 | 0 | 与基线一致 | 不变 | `None` |
| `enabled=true`，`product` 命中具体值 | 1 | KPI、图表、表格、事实保持一致 | 不含知识库预览或因果话术 | 固定免责声明 + 既有 `CitationItem[]` |
| 检索异常或无引用 | 1 | 原结果原样返回 | 不变 | `None` |

固定免责声明为：`以下为知识库背景信息，非本次数据分析的因果解释。`

自动化证据：

- `test_enrichment_flag_off.py`：默认关闭、显式关闭均零调用并逐字段对比基线。
- `test_enrichment_flag_on.py`：命中恰好一次、未命中零次、引用数量受 `max_citations` 限制。
- `test_enrichment_no_causal_leak.py`：核心 Narrative 不包含知识背景内容，数据字段与 enrichment 严格分区。
- Batch 7 定向测试：`7 passed`。

## 3. Smoke 脚本完整运行日志

命令：

```powershell
cd apps/api
.venv/Scripts/python.exe scripts/business_workspace_smoke.py
```

结果：退出码 `0`。

```text
SMOKE_WORK_DIR=C:\Users\19161\AppData\Local\Temp\business-workspace-smoke-kj_dj3ym
STEP 1/5 seed sales smoke dataset: PASS
GOLDEN current_month_sales_amount: PASS [['33775.89']]
GOLDEN current_month_order_count: PASS [['7']]
GOLDEN last_12_month_sales_trend: PASS [['2025-01', '27887.51'], ['2025-02', '30897.46'], ['2025-03', '21018.93'], ['2025-04', '26874.07'], ['2025-05', '24755.52'], ['2025-06', '27685.94'], ['2025-07', '37923.30'], ['2025-08', '22087.71'], ['2025-09', '32689.00'], ['2025-10', '23646.78'], ['2025-11', '26844.39'], ['2025-12', '33775.89']]
GOLDEN current_month_yoy_percent: PASS [['8.16']]
GOLDEN current_month_mom_percent: PASS [['25.82']]
GOLDEN top_10_customers: PASS [['C010', 'Customer 10', '35087.18'], ['C020', 'Customer 20', '32093.49'], ['C014', 'Customer 14', '31801.86'], ['C007', 'Customer 07', '31599.14'], ['C018', 'Customer 18', '31027.06'], ['C022', 'Customer 22', '30716.06'], ['C005', 'Customer 05', '30651.29'], ['C016', 'Customer 16', '28923.21'], ['C006', 'Customer 06', '28219.23'], ['C021', 'Customer 21', '28207.39']]
GOLDEN current_month_regional_sales_share: PASS [['East', '11726.80', '34.72'], ['North', '5877.12', '17.40'], ['South', '9359.57', '27.71'], ['West', '6812.40', '20.17']]
GOLDEN largest_month_over_month_product_decline: PASS [['P300', 'Resin A', '11448.28', '0.00', '-11448.28']]
GOLDEN unknown_region_sales_share: PASS [['未知区域', '8603.64', '1.33']]
GOLDEN sales_quantity_grouped_by_unit: PASS [['piece', '1426.000'], ['ton', '2528.000']]
GOLDEN quantity_rows_excluded_for_missing_unit: PASS [['6']]
GOLDEN cross_unit_quantity_without_conversion: PASS rejected
STEP 2/5 golden descriptive analytics: PASS
STEP 3/5 report snapshot: PASS report_id=report-48c1cbea-20c8-4576-a47c-7aab3843b547 hash=6a884ad72ca9db354838bc5c22f541896f741006b0515930db501aa4f1dbdfa9
EXPORT markdown: PASS bytes=6298 rows=93
EXPORT html: PASS bytes=8219 rows=93
EXPORT csv: PASS bytes=6681 rows=93
EXPORT xlsx: PASS bytes=13180 rows=93
STEP 4/5 report exports: PASS
STEP 5/5 optional enrichment: PASS calls=1 citations=1
BUSINESS_WORKSPACE_SMOKE=PASS
```

脚本使用临时目录中的独立 SQLite Smoke 数据库，不连接生产 Oracle/MySQL，不读取 `data/app.db`。

## 4. Knowledge Workspace 最终回归

| 验证项 | 结果 | 证据 |
|---|---|---|
| 后端 Workspace/Chat/Retrieval 回归 | PASS | `28 passed`：`test_workspace_foundation.py`、`test_chat_api.py`、`test_retrieval_answer.py` |
| 前端完整 Vitest | PASS | `25` 个测试文件，`88 passed`，包含 KnowledgeView、Dialogue 和引用展示测试 |
| `/qa` | PASS | 既有 Chat API 与 Retrieval 测试通过；本批未改检索内部实现 |
| `/dialogue` | PASS | Dialogue 既有前端测试与完整构建通过 |
| `/knowledge` | PASS | KnowledgeView 既有测试通过；布局/交互组件未被本批修改 |
| SSE / Citation 契约 | PASS | `schemas/events.py` 未改；复用同一 `CitationItem` |

## 5. Gate 自检

| Gate | 结果 | 记录 |
|---|---|---|
| 后端全量 pytest | PASS | `538 passed, 8 skipped, 1 warning in 27.40s` |
| `ruff check .` | PASS | `All checks passed!` |
| Batch 7 文件 `ruff format --check` | PASS | `11 files already formatted` |
| 仓库全量 `ruff format --check .` | **基线未绿** | `32 files would be reformatted, 259 files already formatted`；均为本批开工前已有、且不在 Batch 7 允许范围的文件，未为过 Gate 擅自格式化 |
| `vue-tsc --noEmit` | PASS | 退出码 0 |
| `eslint . --ext .ts,.vue` | PASS | 退出码 0 |
| `vitest run` | PASS | `25` files / `88 passed` |
| `npm run build` | PASS | `2579 modules transformed`；仅有既有 chunk-size 提示 |
| `git diff --check` | PASS | 无输出，退出码 0 |
| 全量 Smoke | PASS | `BUSINESS_WORKSPACE_SMOKE=PASS` |

仓库全量 Ruff format 的 32 个基线文件涉及 API、生成、检索及旧测试等范围；按“只改允许清单”纪律未触碰。因此本批新增/修改 Python 文件格式全绿，但仓库级 format Gate 仍需 Claude/业主决定是否单独做基线格式化批次。

## 6. 工单 §9 手工验证

- [x] 默认关闭：全量黄金问题通过；定向回归证明与 Batch 3 基线逐字段一致且检索零调用。
- [x] 开启并命中产品维度：检索恰好一次，独立知识背景带固定免责声明；KPI/图表/表格/事实和 Narrative 数值未受影响。
- [x] 完整 Smoke：黄金分析、报告快照、Markdown/HTML/CSV/XLSX 导出、enrichment 全部通过，完整日志见 §3。
- [x] Knowledge Workspace 回归：后端 28 项定向用例及前端 88 项完整测试通过，`/qa`、`/dialogue`、`/knowledge` 的既有实现未被本批改写。

## 7. 工单 §10 清单

- [x] enrichment 默认关闭时零回归。
- [x] enrichment 开启时严格分区、无因果暗示。
- [x] 全量 Smoke 脚本通过。
- [x] Knowledge Workspace 完整回归通过。
- [ ] 全部前序批次 Gate 均保持绿色：功能、测试、Smoke 与构建回归均绿；但仓库级 `ruff format --check .` 仍受 32 个开工前基线文件影响，不能标记为全绿。

## 8. 发布准备清单

- [x] Batch 7 功能与测试完成，默认配置仍为 `enabled: false`。
- [x] Smoke 数据链路可作为内部发布候选验收基线。
- [x] PDF 仍按业主决定后置；当前支持 Markdown/HTML、CSV、XLSX。
- [x] 未新增 DB driver、未接生产数据、未改变默认生产数据读取路径。
- [x] 未执行 tag/commit/stage/push。
- [ ] Claude 独立复核本批 diff 与冻结契约。
- [ ] 业主确认 Owner Decision Matrix：金额字段、业务日期、有效订单状态、数量单位与换算、数据时效、权限配置。
- [ ] DBA/业主完成生产启用 Gate 后再决定真实业务数据上线。
- [ ] 解决或明确豁免仓库级 Ruff format 基线。
- [ ] 业主显式授权后才可打标签。

结论：当前满足 `v0.2.0-business-alpha` 的**内部 Smoke 功能候选**条件，但在 Claude 复核、仓库级 format Gate 处理及业主发布授权前不应实际打标签。若主计划 §12 的生产口径仍未签字，版本继续止步 alpha，不能启用真实业务数据；正式 `v0.2.0` 条件尚未满足。

## 9. 交付边界

本批到此停止，等待 Claude 复核。没有开始计划外批次，也没有执行任何对外发布动作。
