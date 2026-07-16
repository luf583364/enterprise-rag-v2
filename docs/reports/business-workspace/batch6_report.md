# Business Workspace Batch 6 阶段报告

## 0. 开工前 `git status` 原样记录

```text
warning: unable to access 'C:\Users\19161/.config/git/ignore': Permission denied
warning: unable to access 'C:\Users\19161/.config/git/ignore': Permission denied
On branch main
Your branch is ahead of 'origin/main' by 3 commits.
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
	modified:   apps/web/src/components/CitationBadges.vue
	modified:   apps/web/src/components/MessageBubble.vue
	modified:   apps/web/src/components/dialogue/DialogueComposer.vue
	modified:   apps/web/src/stores/chat.ts
	modified:   apps/web/src/stores/dialogue.ts
	modified:   apps/web/src/views/DialogueView.vue
	modified:   apps/web/src/views/KnowledgeView.test.ts
	modified:   apps/web/src/views/KnowledgeView.vue
	modified:   docs/learning/engineering-memory.md
	modified:   packages/shared-types/src/index.ts

Untracked files:
  (use "git add <file>..." to include in what will be committed)
	apps/web/e2e/frontend_validation_manual.mjs
	apps/web/src/api/business.test.ts
	apps/web/src/api/business.ts
	apps/web/src/components/CitationBadges.test.ts
	apps/web/src/components/business/AnalysisContextPanel.vue
	apps/web/src/components/business/BusinessMessageRenderer.test.ts
	apps/web/src/components/business/BusinessMessageRenderer.vue
	apps/web/src/components/business/BusinessStatusCard.vue
	apps/web/src/stores/dialogue.business.test.ts
	apps/web/src/views/DialogueView.test.ts
	docs/learning/daily/2026-07-13.md
	docs/reports/business-workspace/frontend_validation_report.md
	docs/reports/business-workspace/lf_ceshi_reconciliation_and_analytics.md
	docs/reports/business-workspace/or_order_descriptive_analytics_audit.md
	docs/reports/business-workspace/screenshots/frontend-validation/
	packages/shared-types/src/business.ts
	scripts/audit_or_order_readonly.py
	scripts/reconcile_lu_lf_test_tables.py

no changes added to commit (use "git add" and/or "git commit -a")
```

本批未执行 `git add`、`git commit` 或 `git push`。开工前已有的无关改动均保留。`test_persistence_sqlite.py` 原本已有未提交改动，本批仅将两处 Alembic head 断言由 `20260714_0003` 增量更新为本批迁移 `20260714_0004`，未重写该文件其他内容。

## 1. 实现结果

- 新增只读 `ExportRenderer`，输入仅为已持久化 `ReportSnapshot`；代码中不存在 `sql_executor`、`AnalyticsQueryPlan`、数据库驱动或数据库连接引用。
- 支持 Markdown、HTML、CSV、XLSX。CSV 使用 UTF-8 BOM；XLSX 根据实际快照章节动态创建 Sheet，不生成空章节 Sheet。
- 导出前复算 `metrics_snapshot/charts_snapshot/tables_snapshot/narrative` 内容哈希；不一致返回 409。
- 行数和文件大小均为硬上限；超限返回 413 和“请缩小范围”提示，不截断。
- `format=pdf` 返回 400“PDF 暂不支持，敬请期待”，写审计且不创建 Artifact。
- 新增 `report_export_artifacts` 表和 `20260714_0004` Alembic 迁移；权限不匹配记录 `status=denied`，不落文件。
- POST 导出和 GET 下载都通过 Outbox 写 `AuditRecord`；Outbox 不可用时服务 fail closed（503）。
- 下载路径再次校验快照哈希、Artifact 哈希、角色和文件根目录，中文文件名由 `filename*=utf-8''...` 返回。
- 前端“外部导出”页改为真实报告快照导出入口，保留既有控制台设计语言；包含加载、空、错误、成功、响应式状态，不再展示硬编码假任务。

## 2. API 契约

### 创建导出

`POST /api/reports/{report_id}/export`

```json
{"format":"xlsx","role":"system","created_by":"owner"}
```

成功返回冻结 `ExportArtifact`；权限不匹配返回 403，并持久化 denied Artifact 与 denied Audit；PDF 返回 400，不产生 Artifact。

### 下载导出

`GET /api/reports/{report_id}/export/{artifact_id}/download`

成功返回文件流及 RFC 5987 中文文件名；角色、哈希、文件根目录或文件存在性任一校验失败均不返回文件。

## 3. 三种格式内容样本

测试快照固定事实：销售额 `33775.89`、订单数 `12`、区域 `华东/unknown`。

Markdown/HTML 摘录：

```text
数据范围：2025-12。核心指标：销售额 33775.89，订单数 12。
```

CSV 摘录：

```csv
section,section_id,path,value
tables,region_distribution,items[0].rows[1][0],unknown
tables,region_distribution,items[0].rows[1][1],12775.79
```

XLSX 实际 Sheet：

```text
摘要
KPI-summary
图表-trend
表格-region_distribution
```

自动化逐字段检查确认 `33775.89`、`unknown` 和完整 narrative 同时存在于 Markdown、HTML、CSV、XLSX，XLSX 不含不存在的产品、客户或明细空 Sheet。

## 4. 权限与审计证据

无权限角色 `viewer` 导出由角色范围为 `finance` 的快照时：

```json
{
  "outcome": "denied",
  "reason": "role_scope_mismatch",
  "query_type": "report_export:csv",
  "db_slot": "report_snapshot",
  "slot_keys": ["workspace_mode", "report_id", "export_format"],
  "row_count": 0
}
```

验证结果：HTTP 403；Artifact `status=denied`、`file_path=""`、`file_size_bytes=0`；导出目录未创建文件；Outbox 中存在上述 AuditRecord。

PDF 审计证据：HTTP 400，reason=`format_not_supported`，Artifact 行数为 0。篡改快照证据：HTTP 409，reason=`snapshot_hash_mismatch`，不产生文件或 Artifact。

## 5. 手工验证记录（工单 §10）

1. **月报四种入口核对**：用固定月报快照分别渲染 Markdown、HTML、CSV、XLSX，逐字段核对销售额、订单数、unknown bucket、narrative；全部一致。对应 `test_all_renderers_preserve_snapshot_fields_and_dynamic_xlsx_sheets`。
2. **无权限角色**：`viewer` 对 `finance` 快照请求 CSV，确认 403、denied Artifact、零文件、Outbox denied 记录。对应 `test_role_mismatch_is_denied_persisted_and_audited`。
3. **XLSX 与中文编码**：使用 openpyxl 重新打开导出内容，确认 4 个动态 Sheet 及中文/Decimal 字符串；实际下载响应含 `filename*=utf-8''` 和 `%E9%94%80%E5%94%AE`。对应 `test_authorized_export_downloads_with_chinese_filename`。
4. **超限**：分别设置 `max_rows=1`、`max_file_size_bytes=10`，确认明确抛出“请缩小范围”且无静默截断。对应 `test_row_limit_rejects_without_truncation`、`test_file_size_limit_rejects_without_truncation`。

## 6. 自动化 Gate

| Gate | 结果 | 证据 |
|---|---|---|
| 后端全量 pytest | 通过 | `531 passed, 8 skipped, 2 warnings in 21.50s` |
| Batch 6 Ruff format/check | 通过 | 12 个本批后端文件 already formatted；`ruff check` All checks passed |
| 仓库级 `ruff check .` | 通过 | `All checks passed!` |
| 仓库级 `ruff format --check .` | **未通过（既有基线）** | 报告 32 个非本批文件需格式化；为遵守 §6/§7 和保护既有未提交改动，未越界批改 |
| `vue-tsc --noEmit` | 通过 | 0 error |
| `eslint . --ext .ts,.vue` | 通过 | 0 warning/error |
| `vitest run` | 通过 | 25 files、87 tests passed |
| `npm run build` | 通过 | 2579 modules transformed，build success；仅既有 chunk size 提示 |
| `git diff --check` | 通过 | 无输出 |

仓库级 Ruff format 的 32 个既有文件包括 `admin.py`、`documents.py`、多项既有 retrieval/context 测试等；这些不在 Batch 6 允许清单内，其中部分还有业主未提交改动。本批没有通过扩大修改范围来伪造全绿。

## 7. 工单 §11 清单

- [x] Markdown/HTML、CSV、XLSX 内容一致性测试通过
- [x] `format=pdf` 明确拒绝、写审计、不产生 Artifact
- [x] 权限拒绝、denied Artifact、Outbox 审计验证通过
- [x] 行数和文件大小硬上限验证通过
- [x] 中文文件名与内容编码验证通过
- [x] 前端类型、ESLint、Vitest、Build 全绿
- [x] 后端 pytest、Ruff lint、Batch 6 文件 Ruff format 全绿
- [ ] 仓库级 `ruff format --check .` 全绿（受 32 个范围外既有文件阻塞）

## 8. PDF 后置确认

本批未修改 `pyproject.toml`，未新增 PDF 依赖，未调用 `trace_export.py`、`export_adapters.py` 或 `api/observability.py`。`ExportFormat.pdf` 仅为冻结契约字面量，实际请求以 400 明确拒绝并审计。

## 9. 复核说明

Batch 6 计划内代码、迁移、测试、前端入口和阶段报告均已交付。请 Claude 重点复核权限匹配、Outbox 审计字段、Artifact 持久化、动态 XLSX Sheet 和仓库级 Ruff format 基线例外。
