# Business Report Rendering R1 阶段报告

## 1. 开始状态

- ACTIVE_BATCH：`R1`（权限整改 + Render Foundation）
- 开始时间：2026-07-16（Asia/Shanghai）
- HEAD：`375206b4eae90ee4974c04f2b104ebb032638264`
- branch：`main`
- 开始时 `git status --short`：非清洁工作区，已有大量与 R1 无关的未提交修改及未跟踪文件，覆盖后端、前端、历史 Batch、数据与文档。代表性原始状态如下：

```text
 M .env.example
 M apps/api/app/api/auth.py
 M apps/api/app/api/chat.py
 M apps/api/app/api/reports.py
 M apps/api/app/application/container.py
 M apps/api/app/infrastructure/persistence/tables.py
 M apps/api/app/tests/test_persistence_sqlite.py
 M apps/api/app/tests/test_reports_api.py
 M apps/web/src/views/KnowledgeView.vue
 D docs/decisions/table_mapping_pipeline_plan.md
?? apps/api/alembic/versions/20260714_0004_report_snapshot_export.py
?? apps/api/alembic/versions/20260715_0010_user_profile_fields.py
?? apps/api/app/domain/reporting/export_renderer.py
?? apps/api/app/tests/_report_export_fixtures.py
?? apps/api/app/tests/test_export_consistency.py
?? apps/api/app/tests/test_export_permissions.py
?? apps/api/data/
?? docs/reports/business-workspace/batch6_report.md
?? docs/reports/business-workspace/batch7_report.md
```

完整原始输出已保留在本次 Codex 执行日志。R1 没有执行 `git add`、`git commit`、`git push`，没有暂存、回退、删除或格式化无关文件。

## 2. 脏工作区归属与合并方式

工作区在 R1 开始前已包含多批未提交成果。R1 对以下已有脏文件仅做增量合并：

- `app/api/auth.py`：增加报告接口可复用的“会话身份或兼容 API Key”认证依赖。
- `app/api/chat.py`：冻结分析报告时改用服务端身份，忽略请求体伪造的创建者。
- `app/api/reports.py`：在原路由和原导出行为上增量加入归属校验、预览和追溯字段。
- `app/application/container.py`：只注册 `ReportRenderService`。
- `app/domain/reporting/export_renderer.py`：只扩展 Artifact 契约，未改现有 HTML/PDF/XLSX 渲染结果。
- `app/infrastructure/persistence/tables.py`：只增加可空追溯列，无新索引或无关表变更。
- 既有报告测试与 fixture：只补认证身份、权限和 provenance 断言。

前端文件未修改；Jinja2、Matplotlib、Playwright、PDF、正式业务 XLSX 均未提前实现。

## 3. R1 实际修改文件

### 新增

- `apps/api/app/domain/reporting/render_model.py`
- `apps/api/app/domain/reporting/chart_spec.py`
- `apps/api/app/domain/reporting/template_models.py`
- `apps/api/app/application/report_render_model_builder.py`
- `apps/api/app/application/report_render_service.py`
- `apps/api/app/application/report_access_policy.py`
- `apps/api/app/infrastructure/reporting/__init__.py`
- `apps/api/alembic/versions/20260716_0011_report_artifact_provenance.py`
- `apps/api/app/tests/test_report_render_foundation.py`
- `apps/api/app/tests/test_report_access_and_preview.py`

### 增量修改

- `apps/api/app/api/auth.py`
- `apps/api/app/api/chat.py`
- `apps/api/app/api/reports.py`
- `apps/api/app/application/container.py`
- `apps/api/app/domain/reporting/export_renderer.py`
- `apps/api/app/infrastructure/persistence/tables.py`
- `apps/api/app/tests/_report_export_fixtures.py`
- `apps/api/app/tests/test_export_consistency.py`
- `apps/api/app/tests/test_export_permissions.py`
- `apps/api/app/tests/test_persistence_sqlite.py`
- `apps/api/app/tests/test_reports_api.py`

## 4. 权限缺口修复

### 服务端身份

- 报告生成、任务读取、报告列表、报告详情、JSON Preview、导出和下载均显式依赖当前服务端身份。
- 新报告的 `created_by` / `requested_by` 使用稳定 `principal.user_id`。
- 请求体中的 `created_by`、`role` 仅为兼容旧客户端而保留，不参与授权，也不改变真实审计身份。
- 兼容 API Key 被映射为明确的管理员 principal，避免匿名访问。

### 归属策略

统一 `ReportAccessPolicy` 规则：

```text
principal.role == admin
OR
snapshot.created_by == principal.user_id
```

- 同角色但不同用户不能互相读取、预览、导出或下载。
- 报告任务按 `report_request.requested_by` 校验。
- 报告列表只返回当前用户可访问的报告。
- 历史 `created_by` 无法可靠匹配稳定用户 ID 时，不自动赋给同角色用户，仅管理员可访问。
- 导出响应不再暴露本地 `file_path`，持久化层仍保留路径用于下载。

### Audit / Outbox

已覆盖：

- `report.preview`
- `report.export_requested`
- `report.export_ready`
- `report.export_failed`
- `report.download`
- `report.access_denied`
- `report.hash_mismatch`

审计载荷不写入报告正文、完整明细、Secret、本地文件路径或敏感筛选值。

## 5. ReportRenderModel 契约

内部模型由 `ReportSnapshot` 确定性构建，包含：

- schema/template/renderer 版本与 `render_input_hash`；
- 报告头：报告 ID、标题、类型、周期、`data_as_of`、来源、Snapshot Hash、trace、创建时间和创建者；
- Executive Summary；
- KPI：原始 Decimal 字符串、展示值、单位、比较值、比较率和状态；
- 保守归一化后的 `NormalizedChartSpec`；
- 业务表格；
- 完整冻结明细或明确的不可用原因；
- 内部 lineage。

Builder 是纯构建器：没有 SQL Executor、AnalyticsPlanExecutor、LLM 或 RAG 依赖，不查询数据库，不修改 Snapshot，不重算指标或 Narrative。Decimal 业务值保持字符串；本轮没有引入图表 float 计算。

历史 ChartPayload 仅在结构明确时归一化；无法可靠识别时写 `render_warning`，不猜测轴、单位或业务含义。

## 6. ReportPreviewModel 契约

新增：

```http
GET /api/reports/{report_id}/preview
```

Preview DTO 只包含：

- 报告头；
- KPI；
- 图表规格；
- 非明细表格；
- Narrative 与 limitations；
- `data_as_of`；
- 白名单来源摘要；
- 明细可用性、冻结总行数、列和最多 20 行预览。

内部 lineage、完整冻结明细、SQL、内部表名、本地路径和非白名单来源字段不会返回。Preview Executive Summary 使用独立白名单模型，内部 `knowledge_enrichment` 即使为空也不会出现在 JSON 中。

## 7. 三层 Hash 语义

1. `snapshot_content_hash`
   - 沿用 `ReportSnapshot.content_hash`。
   - 证明冻结业务事实未变化；模板、CSS 或渲染器升级不改变它。

2. `render_input_hash`
   - 确定性输入：`snapshot_content_hash + render_model_schema_version + template_id + template_version + renderer_version + render_options`。
   - 不含当前时间、临时目录、请求用户、随机值。
   - 用于未来幂等、Artifact 复用和版本追踪。

3. `artifact_sha256`
   - 对最终导出字节计算 SHA-256。
   - 下载时对新 Artifact 校验文件完整性；旧 Artifact 没有该字段时继续按旧兼容路径读取。

## 8. Template Registry

- 服务端固定模板：`sales_analysis_v1` / `1.0.0`。
- Registry 根据受支持的 `report_type` 选择模板。
- 不接受用户模板路径、任意文件路径、动态模板代码或网络模板。
- 本轮只建立领域契约，没有 Jinja2、HTML/CSS 模板或渲染器。

## 9. Artifact 迁移

迁移：`20260716_0011_report_artifact_provenance.py`，`down_revision=20260715_0010`。

为 `report_export_artifacts` 增加以下可空列：

- `snapshot_content_hash`
- `render_input_hash`
- `template_id`
- `template_version`
- `renderer_version`
- `artifact_sha256`
- `media_type`
- `byte_size`
- `artifact_rendered_at`
- `artifact_requested_by`

新成功 Artifact 完整写入追溯字段；历史行保持可读，不回算历史文件 Hash。迁移 upgrade/downgrade 均有 SQLite 测试。`report_created_at` 与 `artifact_rendered_at`、`report_created_by` 与 `artifact_requested_by` 语义分离。

## 10. 专项测试

命令：

```powershell
.venv/Scripts/python.exe -m pytest -q `
  app/tests/test_report_render_foundation.py `
  app/tests/test_report_access_and_preview.py `
  app/tests/test_export_permissions.py `
  app/tests/test_export_consistency.py `
  app/tests/test_reports_api.py `
  app/tests/test_persistence_sqlite.py
```

结果：`30 passed`，0 failed，0 error；仅有既有 Starlette/httpx 弃用提示。

覆盖：确定性构建、无 SQL/Analytics/LLM/RAG 依赖、Snapshot 不变、Decimal 精度、明细可用性、Preview 20 行上限、身份伪造无效、所有者/admin/同角色隔离、Preview/denied Audit、新旧 Artifact、迁移 upgrade/downgrade、原导出和下载回归。

## 11. 全量测试与 Gate

| Gate | 结果 | 证据 |
|---|---|---|
| `.venv/Scripts/python.exe -m pytest -q` | 通过 | 100%，0 failed，0 error，8 skipped；仅既有弃用提示 |
| `.venv/Scripts/python.exe -m ruff check .` | 通过 | `All checks passed!` |
| R1 触及文件 `ruff format --check` | 通过 | `20 files already formatted` |
| 全仓 `.venv/Scripts/python.exe -m ruff format --check .` | **未通过（基线阻塞）** | 29 个任务前既有、与 R1 无关的文件会被重排 |
| `git diff --check` | 通过 | exit 0；仅有既有 CRLF/LF 提示 |
| 前端未修改 | 通过 | R1 未触及 `apps/web` |
| 无重型依赖/PDF/正式 XLSX | 通过 | 未改依赖，未进入 R2-R4 |
| 无 git add/commit/push | 通过 | 未执行 |

全仓格式失败的 29 个文件包括既有 baseline、context、generation、query、retrieval、token、LLM/rerank 及其旧测试文件。根据任务书“无关脏文件不格式化”纪律，本轮没有擅自修改它们。R1 自身格式检查为全绿。

## 12. 手工验证

使用隔离 SQLite、FastAPI TestClient、两个不同 analyst 身份和一个 admin 身份执行真实 API 链路：

```text
owner detail/preview/export/download: 200 200 200 200
user B detail/preview/export/download: 403 403 403 403
admin detail: 200
forged created_by ignored; requested_by: owner
response exposes file_path: False
restart persistence report/artifact: True True
```

审计事件：

```text
report.preview ok
report.export_requested ok
report.export_ready ok
report.download ok
report.access_denied denied
```

另以含 25 条冻结明细的报告调用 Preview API：

```text
detail preview status/returned/frozen: 200 20 25
full frozen detail leaked: False
```

现有 HTML 导出和下载均返回 200；数据库重新建立 engine/session 后，Report 与 Artifact 均可读取。

## 13. 未决问题与风险

1. **全仓 Ruff format 基线未绿**：29 个 R1 开始前的无关文件不符合当前 Ruff formatter。R1 纪律禁止顺手格式化，因此全量 Gate 不能声明全绿。
2. 历史 Snapshot 的 `created_by` 可能是显示名或旧角色字符串，无法可靠映射稳定用户 ID；当前采取安全默认：仅管理员访问。后续如需迁移归属，必须由业主提供明确映射并单独执行。
3. 当前 Export 是同步既有实现；异步 Artifact 状态、正式 HTML、PDF、正式业务 XLSX 均属于冻结的 R2-R4，不在 R1。
4. Starlette TestClient 对 httpx 的弃用提示是既有依赖提示，不影响本轮结果，未在 R1 擅自升级依赖。

## 14. R2 开工条件

**暂不具备。** R1 功能、专项测试、全量 pytest、Ruff lint、R1 文件格式和 diff check 已通过，但任务书要求的“全仓 Ruff format 0 告警”仍被 29 个任务前基线文件阻塞。应由 Claude/业主决定：

- 将这些既有格式差异作为独立基线整理批次处理；或
- 明确接受 R1 触及文件格式全绿作为本批 Gate。

在该人工 Gate 决策前，不开始 R2。
