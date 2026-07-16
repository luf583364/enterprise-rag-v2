# 第一阶段 S1.0 基线报告

## 1. 动手前 `git status` 原始输出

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
	modified:   apps/api/app/api/chat.py
	modified:   apps/api/app/api/documents.py
	modified:   apps/api/app/api/reports.py
	modified:   apps/api/app/application/business_service.py
	modified:   apps/api/app/application/container.py
	modified:   apps/api/app/application/ingestion_service.py
	modified:   apps/api/app/core/app_config.py
	modified:   apps/api/app/domain/analytics/narrative.py
	modified:   apps/api/app/domain/analytics/planner.py
	modified:   apps/api/app/domain/analytics/statistical.py
	modified:   apps/api/app/domain/retrieval/chunker.py
	modified:   apps/api/app/domain/retrieval/planner.py
	modified:   apps/api/app/infrastructure/persistence/tables.py
	modified:   apps/api/app/infrastructure/vector/base.py
	modified:   apps/api/app/infrastructure/vector/memory_store.py
	modified:   apps/api/app/infrastructure/vector/sqlite_store.py
	modified:   apps/api/app/tests/test_admin.py
	modified:   apps/api/app/tests/test_business_analytics_service.py
	modified:   apps/api/app/tests/test_ingestion.py
	modified:   apps/api/app/tests/test_persistence_sqlite.py
	modified:   apps/api/app/tests/test_retrieval_answer.py
	modified:   apps/api/app/tests/test_retrieval_infra.py
	modified:   apps/api/config/application.example.yaml
	modified:   apps/web/src/api/analytics.ts
	modified:   apps/web/src/api/chat.ts
	modified:   apps/web/src/components/CitationBadges.vue
	modified:   apps/web/src/components/MessageBubble.vue
	modified:   apps/web/src/components/business/AnalysisMessageCard.test.ts
	modified:   apps/web/src/components/business/AnalysisMessageCard.vue
	modified:   apps/web/src/components/business/AnalyticsEmptyState.vue
	modified:   apps/web/src/components/dialogue/DialogueComposer.vue
	modified:   apps/web/src/modules/console/pages/ExportsPage.vue
	modified:   apps/web/src/stores/analytics.test.ts
	modified:   apps/web/src/stores/chat.ts
	modified:   apps/web/src/stores/dialogue.ts
	modified:   apps/web/src/views/BusinessView.vue
	modified:   apps/web/src/views/DialogueView.vue
	modified:   apps/web/src/views/KnowledgeView.test.ts
	modified:   apps/web/src/views/KnowledgeView.vue
	deleted:    docs/decisions/table_mapping_pipeline_plan.md
	modified:   docs/learning/engineering-memory.md
	modified:   docs/learning/troubleshooting-playbook.md
	modified:   packages/shared-types/src/analytics.ts
	modified:   packages/shared-types/src/index.ts

Untracked files:
  (use "git add <file>..." to include in what will be committed)
	apps/api/alembic/versions/20260714_0004_report_snapshot_export.py
	apps/api/app/domain/analytics/enrichment.py
	apps/api/app/domain/reporting/csv_writer.py
	apps/api/app/domain/reporting/export_renderer.py
	apps/api/app/domain/reporting/markdown_renderer.py
	apps/api/app/domain/reporting/xlsx_writer.py
	apps/api/app/tests/_enrichment_fixtures.py
	apps/api/app/tests/_report_export_fixtures.py
	apps/api/app/tests/test_enrichment_flag_off.py
	apps/api/app/tests/test_enrichment_flag_on.py
	apps/api/app/tests/test_enrichment_no_causal_leak.py
	apps/api/app/tests/test_export_consistency.py
	apps/api/app/tests/test_export_limits.py
	apps/api/app/tests/test_export_permissions.py
	apps/api/app/tests/test_export_renderer.py
	apps/api/data/
	apps/api/scripts/business_workspace_smoke.py
	apps/api/scripts/seed_lf_ceshi_analytics_db.py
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
	docs/decisions/2026-07-15-conversational-analytics-guardrails.md
	docs/learning/daily/2026-07-13.md
	docs/learning/daily/2026-07-14.md
	docs/plans/2026-07-14-governed-conversational-analytics.md
	docs/plans/2026-07-14-governed-conversational-analytics.zh-CN.md
	docs/plans/2026-07-15-solo-manufacturing-intelligence-roadmap.zh-CN.md
	docs/plans/2026-07-15-stage-1-trusted-descriptive-analytics.zh-CN.md
	docs/plans/router-shadow-flywheel/
	docs/reports/business-workspace/batch6_report.md
	docs/reports/business-workspace/batch7_report.md
	docs/reports/business-workspace/frontend_validation_report.md
	docs/reports/business-workspace/lf_ceshi_reconciliation_and_analytics.md
	docs/reports/business-workspace/or_order_descriptive_analytics_audit.md
	docs/reports/business-workspace/screenshots/frontend-validation/
	packages/shared-types/src/business.ts
	scripts/audit_or_order_readonly.py
	scripts/reconcile_lu_lf_test_tables.py

no changes added to commit (use "git add" and/or "git commit -a")
```

## 2. 改动归属与施工纪律

| 类别 | 现状 | 本阶段处理方式 |
| --- | --- | --- |
| 既有 RAG/检索/入库改动 | `documents.py`、`ingestion_service.py`、`domain/retrieval/`、vector stores、`KnowledgeView.vue` 等 | 视为用户已有改动，不回退、不格式化、不 stage；分析工作只做必要的契约兼容 |
| 既有 Business Workspace Batch 产物 | analytics、reporting、business API/组件、共享类型、Batch 6/7 报告等 | 逐项用当前测试和真实运行结果验证，不因文件名存在就视为完成 |
| 第一阶段新工作 | 计划、基线、黄金题库、展示/澄清/预算等 | 每批增量实现并单独记录证据 |
| 异常仓库状态 | `docs/decisions/table_mapping_pipeline_plan.md` 当前为 deleted | 不是第一阶段授权删除项，不恢复、不提交；留给业主/Claude Code 确认归属 |

本阶段不执行 `git add`、`git commit`、`git push`，不修改生产 Oracle/MySQL，也不手工修改 `data/app.db`。

## 3. 当前分析数据源

`apps/api/config/application.local.yaml` 当前配置：

```text
analytics.database_path = apps/api/data/lf_ceshi_analytics.db
analytics.source_profile = validation_snapshot
```

配置同时包含销售源 `172.16.1.107:1521` 和物流源 `172.16.1.105:1521` 的启用项，但当前对话分析读取的是已落盘 SQLite 快照，不是 Oracle 实时查询。报告不记录账号、密码、DSN 或其他秘密。

### 3.1 SQLite 清单

| 文件 | 大小 | 表与行数 | 用途 |
| --- | ---: | --- | --- |
| `apps/api/data/lf_ceshi_analytics.db` | 3,727,360 bytes | `sales_orders=13,736`、`sales_rejected_rows=0`、`lf_ceshi_snapshot_meta=8` | 当前 LF_CESHI 验证快照 |
| `apps/api/data/sales_smoke.db` | 65,536 bytes | `sales_orders=192`、`sales_rejected_rows=5` | 固定 Smoke 测试数据 |

LF_CESHI 数据库文件 SHA-256：

```text
EB6F08A72EDE8563A87C19957081AD948B9BA88EAE620093FF578CDD98EE6E34
```

### 3.2 LF_CESHI 快照元数据

```text
source = DISSUSER.LF_CESHI + EXPUSER.LF_CESHI
generated_at = 2026-07-14T18:10:10
join_contract = trim(sales.ORDERNUM) = trim(logistics.ORDERNUMS)
business_rule = ORDERSTATE=5 maps to completed; owner confirmation still required
skipped_duplicate = 0
skipped_no_pair = 0
```

原始快照数据范围为 `2018-01-02` 至 `2020-08-17`，共 13,736 行、13,736 个不同 `order_id`；应用暂定的 completed 有效性口径后，实际可分析范围截止到 `2020-04-02`。状态分布：

| `order_status` | 行数 | 销售额 |
| --- | ---: | ---: |
| `completed` | 13,735 | 3,905,784,040.00 |
| `state_1` | 1 | 48,000.00 |

因此当前受治理结果采用 `order_status='completed'` 时，必须排除 2020-08 的一条 48,000.00 记录；是否长期采用该规则仍需业主确认。

## 4. 直接 SQL 年度真值

以下结果由 SQLite 只读连接直接计算，筛选 `order_status='completed'`：

```sql
SELECT
  substr(sale_date, 1, 4) AS year,
  SUM(CAST(sales_amount AS NUMERIC)) AS sales_amount_total,
  COUNT(DISTINCT order_id) AS order_count
FROM sales_orders
WHERE order_status = 'completed'
GROUP BY substr(sale_date, 1, 4)
ORDER BY year;
```

`avg_order_value` 按 `sales_amount_total / COUNT(DISTINCT order_id)` 计算：

| 年份 | 销售额 | 订单数 | 平均订单金额 |
| --- | ---: | ---: | ---: |
| 2018 | 1,424,450,102.00 | 4,647 | 306,531.12 |
| 2019 | 2,299,145,758.00 | 8,241 | 278,988.69 |
| 2020 | 182,188,180.00 | 847 | 215,098.21 |

注意：2020 年原始快照虽有一条 8 月 17 日记录，但该行状态不是 completed；当前可分析数据实际只到 4 月 2 日。不能把 2020 称为完整年度，也不能直接与 2019 完整年度作业务同比而不提示范围不一致。

## 5. 启动和端口基线

| 项目 | 当前证据 | 结论 |
| --- | --- | --- |
| 后端健康检查 | `GET /healthz` | 路由存在 |
| 前端开发端口 | 5173 | 与当前使用方式一致 |
| 业主要求的后端端口 | 5100 | 先前已明确 |
| 检查时的 `application.local.yaml` | `app.port: 5000` | **已修复：与业主要求不一致** |

已将本地 YAML 的 `app.port` 增量修改为 5100，并验证两个配置入口当前均返回 5100：

```text
Settings().api_port = 5100
load_app_config().app["port"] = 5100
```

统一启动方式应使用：

```powershell
cd apps/api
.venv/Scripts/python.exe -m app.main
```

直接运行 `uvicorn app.main:app --reload` 会采用 Uvicorn 默认 8000，除非显式提供 `--port 5100`。前端 Vite proxy、示例配置、README 和系统运行手册均已指向 5100。

## 6. 2026-07-15 Gate 基线

| Gate | 结果 | 证据 |
| --- | --- | --- |
| Backend pytest | PASS | `538 passed, 8 skipped, 1 warning in 23.58s` |
| Ruff check | PASS | `All checks passed!` |
| Ruff format check | **FAIL** | 32 个既有文件会被重新格式化；涉及分析外文件和用户已有改动，S1.0 不做全仓机械格式化 |
| Vue typecheck | PASS | exit code 0 |
| ESLint | PASS | exit code 0 |
| Vitest | PASS | `25 passed` test files，`88 passed` tests |
| Web build | PASS with warning | 构建成功；主 bundle 844.78 kB，Vite 提示超过 500 kB |
| `git diff --check` | PASS | exit code 0 |

后端唯一 warning 为 FastAPI/Starlette TestClient 的依赖弃用提示，不影响当前第一阶段功能。前端 bundle 体积作为中优先级性能项记录，不在基线批次顺手拆包。

## 7. S1.0 缺陷清单

| 优先级 | 缺陷 | 影响 | 处理批次 |
| --- | --- | --- | --- |
| 阻塞 | Ruff format 全仓 Gate 不绿 | 最终阶段 Gate 无法通过；直接格式化会污染大量无关改动 | 在每批仅格式化本批文件；最终与业主/Claude Code 确认既有 32 文件归属后处理 |
| 已解决 | 后端本地 YAML 端口 5000 与业主要求 5100 不一致 | 已改为 5100，并验证 `Settings` 与 YAML 两个入口一致 | S1.0 |
| 高 | `ORDERSTATE=5 -> completed` 尚未业主正式确认 | 数字可能计算正确但业务口径不正式 | S1.1 业主 Gate |
| 高 | 2020 数据仅到 8 月 17 日 | 全年对比容易误导 | S1.1/S1.3 范围与比较校验 |
| 中 | 数据源配置中 Oracle 连接 enabled，但分析实际读 SQLite | UI/运行人员容易误解数据状态 | S1.4 来源状态统一 |
| 中 | 前端主 bundle 超过 500 kB | 首屏和低配置内网机器可能变慢 | 首轮性能基准后决定是否拆包 |
| 中 | 大量 Batch 产物未跟踪且工作区混杂 | Claude Code 难以按批复核 | 每批报告列出增量文件，不 stage |

## 8. S1.0 结论

核心测试、类型、lint、构建和差异检查基本可重复；LF_CESHI 来源、范围、行数及三年直接 SQL 真值已固定，5100 端口配置已经统一。S1.0 尚不能宣称全 Gate 关闭，因为 Ruff format Gate 仍受 32 个既有文件阻塞；不能在混杂工作区中为通过检查而全仓机械修改。

下一步进入 S1.1 时，黄金题库必须使用本报告的 completed 口径真值，并把“2020 非完整年”和“业务状态尚待确认”作为可见限制，而不是隐藏在实现中。
