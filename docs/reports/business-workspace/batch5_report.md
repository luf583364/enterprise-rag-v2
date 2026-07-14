# Business Workspace Batch 5 — Report Service 阶段报告

## 0. 动手前 `git status` 原始输出

```text
warning: unable to access 'C:\Users\19161/.config/git/ignore': Permission denied
warning: unable to access 'C:\Users\19161/.config/git/ignore': Permission denied
On branch main
Your branch is ahead of 'origin/main' by 1 commit.
  (use "git push" to publish your local commits)

Changes not staged for commit:
  (use "git add <file>..." to update what will be committed)
  (use "git restore <file>..." to discard changes in working directory)
	modified:   apps/api/app/api/admin.py
	modified:   apps/api/app/api/documents.py
	modified:   apps/api/app/application/container.py
	modified:   apps/api/app/application/ingestion_service.py
	modified:   apps/api/app/domain/retrieval/chunker.py
	modified:   apps/api/app/domain/retrieval/planner.py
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
	modified:   apps/web/src/components/MessageBubble.vue
	modified:   apps/web/src/stores/chat.ts
	modified:   apps/web/src/stores/dialogue.ts
	modified:   apps/web/src/views/DialogueView.vue
	modified:   apps/web/src/views/KnowledgeView.test.ts
	modified:   apps/web/src/views/KnowledgeView.vue
	modified:   packages/shared-types/src/index.ts

Untracked files:
  (use "git add <file>..." to include in what will be committed)
	apps/web/src/api/business.test.ts
	apps/web/src/api/business.ts
	apps/web/src/components/business/AnalysisContextPanel.vue
	apps/web/src/components/business/BusinessMessageRenderer.test.ts
	apps/web/src/components/business/BusinessMessageRenderer.vue
	apps/web/src/components/business/BusinessStatusCard.vue
	apps/web/src/stores/dialogue.business.test.ts
	apps/web/src/views/DialogueView.test.ts
	packages/shared-types/src/business.ts

no changes added to commit (use "git add" and/or "git commit -a")
```

以上 Retrieval/Vector、`KnowledgeView` 和前端垂直验证文件均为本批开始前已有未提交改动，本批未覆盖、
回退或暂存。`container.py` 与 `test_persistence_sqlite.py` 原本已脏：前者只在现有
`business_service` 后增量插入 Report Store/Service 装配；后者只把两处 Alembic head 断言从
`20260713_0002` 更新为 `20260714_0003`。未执行 `git add`、`git commit` 或 `git push`。

工单 §5 漏列了路由注册所必需的 `apps/api/app/main.py`。经业主在本任务中明确授权，仅新增
`reports_router` import 与 `include_router` 两行；没有扩大其他文件范围。

## 1. 实现结果

- `PeriodResolver` 是无状态纯函数，覆盖日、周、月、季、半年、年；周一为周起点，固定
  `Asia/Shanghai` 语义。Windows venv 没有 IANA tzdata，因此生成时间使用标准库命名固定时区
  `UTC+08:00 (Asia/Shanghai)`，没有新增依赖。
- `ReportTemplateRegistry` 以 `sales_summary` 模板声明指标组合、章节、图表粒度和明细层级；六种周期
  共用同一个 `ReportService.generate()`，周期差异只存在于 Resolver 与 Registry 数据中。
- `SmokeAnalyticsPlanExecutor` 仅组合调用 Batch 3 现有的权限收敛、Governed Query Builder、
  `analyze_rows`、结果策略和 narrative 模板，不修改任何 Batch 3 契约，也不访问生产 Oracle。
- 新建独立 `report_jobs` 与 `report_snapshots` 表；没有修改或复用 `ingestion_jobs` / ingestion Store。
- REST 接口：`POST /api/reports/generate`（202 + pending Job）、
  `GET /api/reports/jobs/{job_id}`、`GET /api/reports/{report_id}`、
  `GET /api/reports?report_type=...`。异步只使用 FastAPI `BackgroundTasks` + SQLite + REST 轮询，
  没有新增 SSE、Celery、Redis、MQ 或调度进程。
- Snapshot 内容落盘后不更新；同周期重生成仅原子翻转旧行 `is_latest=false` 并插入新行。
  `content_hash` 对 metrics/charts/tables/narrative 的确定性 JSON 计算 SHA-256。

## 2. 文件清单

- `apps/api/app/domain/reporting/{period_resolver,template_registry,snapshot}.py` 与 `__init__.py`
- `apps/api/app/application/report_service.py`
- `apps/api/app/infrastructure/persistence/sqlite_report_store.py`
- `apps/api/app/infrastructure/persistence/tables.py`
- `apps/api/alembic/versions/20260714_0003_report_service.py`
- `apps/api/app/api/reports.py`
- `apps/api/app/application/container.py`
- `apps/api/app/main.py`（业主授权的两行最小路由注册）
- `apps/api/app/tests/test_period_resolver.py`
- `apps/api/app/tests/test_report_template_registry.py`
- `apps/api/app/tests/test_report_service.py`
- `apps/api/app/tests/test_reports_api.py`
- `apps/api/app/tests/test_persistence_sqlite.py`（仅两处 migration head 增量更新）

## 3. 六周期边界测试

| 周期/边界 | 锚点 | current start/end | 结果 |
| --- | --- | --- | --- |
| 日 / 闰日 | 2024-02-29 | 2024-02-29 / 2024-02-29 | 通过 |
| 周 / 周一 | 2026-01-05 | 2026-01-05 / 2026-01-11 | 通过 |
| 周 / 周日 | 2026-01-11 | 2026-01-05 / 2026-01-11 | 通过 |
| 月 / 闰年 2 月 | 2024-02-29 | 2024-02-01 / 2024-02-29 | 通过 |
| 季 / 月末 | 2025-12-31 | 2025-10-01 / 2025-12-31 | 通过 |
| 半年 / H2 | 2025-07-31 | 2025-07-01 / 2025-12-31 | 通过 |
| 年 / 年末 | 2025-12-31 | 2025-01-01 / 2025-12-31 | 通过 |
| 跨年同比 | 2026-01 vs 2025-01 | 2025-01-01 / 2025-01-31 | 通过 |
| 闰日同比 clamp | 2024-02-29 | 2023-02-28 / 2023-02-28 | 通过 |

`previous_period` 使用与当前区间相同的含首尾天数；`mom` 使用上一个完整自然月；`yoy` 保持同一自然
周期并对闰日做月底 clamp。

## 4. 版本化、重启与补录验证

手工验证使用 `sales_smoke.db` 的临时副本和独立临时 `reports.db`，未修改生产库或仓库数据文件。

```json
{
  "week": {
    "report_id": "report-49a79390-e265-4d41-9171-c771942b4bf4",
    "period": ["2025-12-29", "2026-01-04"],
    "sales_amount": "10504.47"
  },
  "month": {
    "report_id": "report-bc581d10-3bf2-4d23-bdbf-81664dbf7332",
    "sales_amount": "33775.89",
    "data_as_of": "2026-07-14T10:00:00+08:00"
  },
  "versioning": {
    "new_report_id": "report-9554ff7e-c900-4444-8312-febe954382a0",
    "old_is_latest": false,
    "old_hash_unchanged": true
  },
  "restart": {
    "restored_report_id": "report-bc581d10-3bf2-4d23-bdbf-81664dbf7332",
    "hash_matches": true
  },
  "supplement": {
    "old_sales_amount": "33775.89",
    "new_sales_amount": "33875.89"
  }
}
```

因此工单 §9 四项均验证：周/月报告数值来自 Batch 3 Smoke 计算；同周期重生成产生新 ID；新 Engine/
Store 实例可读取旧快照；临时补录 `100.00` 后旧快照和 hash 不变，新版本增加为 `33875.89`。

## 5. 自动化 Gate

| 检查 | 结果 |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest` | `503 passed, 8 skipped, 0 failed/error` |
| Reporting + migration 专项 | `35 passed` |
| `.venv/Scripts/python.exe -m ruff check .` | `All checks passed!` |
| Batch 5 文件 `ruff format --check` | `15 files already formatted` |
| 全仓 `ruff format --check .` | 未通过：仍为前序批次已记录的 33 个既有越界文件；Batch 5 文件不在列表 |
| `git diff --check` | 通过，无输出 |

全仓 format 基线包含本批禁止批量改动的 Retrieval、Chat、既有测试及当前脏文件。为遵守文件边界，没有
把 33 个文件批量重排，也没有把 scoped check 冒充全仓 Gate。

## 6. 工单 §10 清单与限制

- [x] 六种周期边界测试全部通过。
- [x] 版本化符合新建不覆盖，旧版本可按具体 `report_id` 读取。
- [x] 服务重启后 Snapshot 存活。
- [x] 补录不影响旧报告，新生成版本反映补录。
- [x] 全量 pytest、Ruff lint、Batch 5 format、diff check 全绿。
- [ ] 全仓 Ruff format：被同一既有 33 文件格式基线阻塞，未越权修改。

已知限制：当前只执行 Smoke Dataset；生产 `OR_ORDER` 仍受 Batch 2 生产启用 Gate 约束。Batch 3 的
趋势执行当前按月聚合，因此 Registry 虽已声明日/周报告的图表粒度，细粒度趋势仍需在不改变冻结契约的
后续专项中实现。本批不含导出，`export_artifacts` 保持空字典，供 Batch 6 使用。
