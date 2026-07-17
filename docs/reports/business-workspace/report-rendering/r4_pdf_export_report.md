# Business Report Rendering R4 阶段报告

日期：2026-07-17
实施范围：Playwright PDF + 异步 Artifact + 全链路收口
状态：实现与自动化验证完成，等待 Claude 独立复核

## 1. 开始基线

- HEAD：`9323f4a3a1894029683a6d6a378a4934401fce18`
- 分支：`main`
- R4 开始时 `git status --short`：

```text
 M apps/api/app/api/reports.py
 M apps/api/app/domain/reporting/export_renderer.py
 D apps/api/app/domain/reporting/xlsx_writer.py
 M apps/api/app/tests/test_export_limits.py
 M apps/api/app/tests/test_export_renderer.py
 M apps/web/src/components/business/AnalysisMessageCard.test.ts
 M apps/web/src/components/business/AnalysisMessageCard.vue
A  docs/learning/daily/2026-07-16.md
M  docs/learning/engineering-memory.md
M  docs/learning/troubleshooting-playbook.md
?? apps/api/app/infrastructure/reporting/xlsx_renderer.py
?? apps/api/app/tests/test_report_xlsx.py
?? docs/reports/business-workspace/report-rendering/r3_business_xlsx_report.md
```

以上包含未提交 R3 工作和三份已暂存学习文档。R4 在 R3 基础上增量实现；没有覆盖、回退或重新暂存学习文档，也没有执行 `git add / commit / push`。当前工作区额外出现的 `docs/plans/operating-analysis-agent/` 不属于 R4，未修改。

## 2. 实际修改文件

R4 新增：

- `apps/api/alembic/versions/20260717_0012_report_pdf_artifact_state.py`
- `apps/api/app/infrastructure/reporting/pdf_renderer.py`
- `apps/api/app/tests/test_report_pdf_api.py`
- `apps/api/app/tests/test_report_pdf_renderer.py`
- `apps/api/scripts/check_report_pdf.py`
- `apps/api/scripts/report_rendering_r4_smoke.py`
- `docs/deployment/report_pdf.md`
- `docs/reports/business-workspace/report-rendering/r4_pdf_export_report.md`

R4 增量修改：

- `apps/api/pyproject.toml`
- `apps/api/app/core/config.py`
- `apps/api/app/application/container.py`
- `apps/api/app/api/reports.py`
- `apps/api/app/domain/reporting/export_renderer.py`
- `apps/api/app/infrastructure/persistence/tables.py`
- `apps/api/app/infrastructure/reporting/html_renderer.py`
- `apps/api/app/infrastructure/reporting/templates/sales_analysis_v1/report.html.j2`
- `apps/api/app/tests/test_export_consistency.py`
- `apps/api/app/tests/test_persistence_sqlite.py`
- `apps/web/src/api/reportExport.ts`
- `apps/web/src/api/reportExport.test.ts`
- `apps/web/src/components/business/AnalysisMessageCard.vue`
- `apps/web/src/components/business/AnalysisMessageCard.test.ts`
- `apps/web/src/modules/console/pages/ExportsPage.vue`
- `apps/web/src/modules/console/pages/ExportsPage.test.ts`

## 3. 实现摘要

### 3.1 PDF 渲染与安全边界

- 显式声明 `playwright>=1.57,<2`，但所有 Playwright import 均在 Driver 调用时懒加载。
- 应用启动不执行 `playwright install`，不下载 Chromium；安装与健康检查是独立部署步骤。
- 渲染链路固定为：`ReportSnapshot -> ReportRenderModel -> Jinja HTML/CSS -> Playwright Chromium -> PDF 验证 -> SHA-256 -> 原子移动`。
- Browser Context 对 `**/*` 请求统一 `route.abort()`，并禁用 Service Worker。
- HTML 策略拒绝脚本、iframe、object、embed、link、base、事件处理器、HTTP/HTTPS/file/FTP/WebSocket/javascript URL 和外部 CSS URL。
- Jinja 模板保留 CSP；图表使用本地确定性 SVG data URI，不加载 CDN、在线字体或外部图片。
- 每次渲染使用独立临时目录；校验 `%PDF`、页数、文件大小和关键文字，成功后才返回 bytes。
- PDF 正式导出使用全部已冻结明细；超过上限明确失败，不静默截断，也不补查数据源。

### 3.2 Feature Flag、配置与健康检查

- 新增 `FF_V2_REPORT_PDF`，默认 `false`。
- 新增超时、并发、冻结明细行数和 PDF 文件大小配置。
- `GET /api/reports/pdf/health` 仅对已认证请求开放，并同时报告 feature flag 与 Chromium 健康状态。
- `scripts/check_report_pdf.py` 实际启动并关闭 Chromium，不做安装或下载。
- 部署手册记录在线/离线制品准备、启用顺序、健康检查和故障边界。

### 3.3 异步 Artifact 与幂等

- `ExportArtifact` 状态扩展为 `queued / running / ready / failed`，保留既有 `denied`。
- SQLite 新增 `idempotency_key`、`error_message`，并对幂等键建立唯一索引。
- 幂等键为 `SHA256(report_id + format + render_input_hash)`；已有有效 ready Artifact 直接复用。
- ready 文件丢失或 SHA 不匹配时不会无限复用坏 Artifact，而是复用同一 Artifact ID 重新排队。
- 并发创建由 SQLite 唯一索引收口；冲突请求复用胜出任务，不重复生成文件。
- PDF 返回 `202 Accepted + artifact_id`，由 FastAPI `BackgroundTasks` 执行；状态和失败信息落 SQLite。
- 状态 API 与下载 API 均重新校验报告归属；响应不返回本地文件路径或内部幂等键。
- 成功、失败、拒绝、排队、复用和下载均延续 Audit Outbox；异常只返回受控中文信息，不泄漏浏览器堆栈。
- PDF 写入导出目录前使用同目录临时文件和 `os.replace` 原子移动。

### 3.4 前端闭环

- 分析卡片保留始终可用的 HTML 正式预览与 XLSX 下载。
- 新增“导出正式 PDF”，展示排队、生成中、失败、重试和重新下载状态。
- 前端按 Artifact ID 轮询持久化状态；ready 后调用原下载接口。
- 导出中心增加 PDF 作为第五种格式，并使用同一状态轮询链路。
- Decimal 字段仍只做展示；本轮没有在前端重新计算业务指标。

## 4. 数据与契约一致性

- PDF/HTML/XLSX 均从同一个 `ReportRenderModel` 生成。
- 生成过程不调用 SQL Executor、Analytics Executor、LLM、RAG 或生产数据库。
- `ReportSnapshot.content_hash` 语义未改；`render_input_hash` 继续绑定快照哈希、模板版本、渲染器版本和渲染选项。
- `artifact_sha256` 绑定实际 PDF 文件；下载前再次校验快照哈希、Artifact 哈希、文件路径范围和文件 SHA。
- SSE 与 Citation 契约未改。

## 5. 专项测试

```text
test_report_pdf_renderer.py + test_report_pdf_api.py
15 passed
```

覆盖：

- Feature flag 默认关闭；
- Chromium 缺失健康状态；
- PDF 结构、非空、关键文本提取；
- 中文标题、页眉、页脚；
- 外部资源与活动内容阻断；
- timeout 与 Semaphore 并发限制；
- 202/状态轮询/下载；
- ready 幂等复用；
- 失败信息脱敏与重试；
- PDF 失败不影响 XLSX；
- SQLite 重启后状态与文件仍可访问；
- 所有权隔离；
- Alembic head、降级与升级。

相关导出/迁移回归最终纳入全量后端测试。

## 6. 全量测试

### 后端

```text
apps/api/.venv/Scripts/python.exe -m pytest
742 passed, 8 skipped, 1 dependency deprecation warning in 46.69s
```

```text
ruff check .
All checks passed!
```

R4 涉及文件 `ruff format --check`：通过。
全仓 `ruff format --check .`：未全绿，报告 28 个历史文件待格式化；本轮未批量改动这些无关文件。

### 前端

```text
npx vue-tsc --noEmit
PASS

npx vitest run
36 files passed, 119 tests passed

npm run build
PASS
```

`npx eslint . --ext .ts,.vue`：0 errors / 195 warnings；195 条均为历史 `ProfileCenterPage.vue` 缩进 warnings。R4 涉及的 `AnalysisMessageCard.vue`、`ExportsPage.vue` 和 API 文件专项 ESLint 为 0 errors / 0 warnings。

### 工作区

```text
git diff --check
PASS
```

## 7. 真实 Chromium Smoke

Chromium 明确安装后，健康检查：

```json
{"code":"ready","message":"Playwright Chromium 可用","ready":true}
```

2019 vs 2020 销售对比冻结快照全链路：

```json
{"external_network":"blocked_by_browser_context_and_html_policy","html_bytes":47576,"kpi_chart_table_narrative_consistency":"PASS","pdf_bytes":143420,"pdf_pages":2,"pdf_sha256":"fd5a8be64847da086dafad13c10f5f0bdde934d7a6314e9be255809625ea6ca0","render_input_hash":"2e3950ffd85fab1c19dca2bee940cd244c7e3f22718680e85fe6d8ac7ac19c4f","sample":"2019_vs_2020_sales_comparison","snapshot_hash":"ca110a46422b26e4433c139858fcb6305f426abffef93df537f5cdfea8075746","status":"PASS","xlsx_bytes":49329}
```

Smoke 实际核对：

- HTML、PDF、XLSX 均非空；
- PDF 为 2 页，中文标题和关键数字可由 PyMuPDF 提取；
- HTML 含确定性静态 SVG 图表、业务表格、Narrative、data_as_of、snapshot hash 与 render hash；
- XLSX 含 2019/2020 KPI 和变化额；
- 2019 销售额 `2299145758.00`、2020 销售额 `1937512624.00`、变化额 `-361633134.00` 跨格式一致；
- Artifact 权限、Audit、幂等与重启存活由 API 集成测试验证。

## 8. Gate 结果

| Gate | 结果 | 说明 |
|---|---|---|
| PDF flag 默认关闭 | PASS | `FF_V2_REPORT_PDF=false` 默认值及测试 |
| 启动不下载 Chromium | PASS | 浏览器安装仅出现在部署命令/文档 |
| Chromium health | PASS | 真实 Chromium 启停成功 |
| HTML/CSS -> PDF | PASS | 2 页真实 PDF |
| 网络/CSP/脚本安全 | PASS | 静态策略测试 + Browser route abort |
| timeout / concurrency / size | PASS | 自动化测试 |
| async SQLite 状态 | PASS | queued/running/ready/failed |
| 幂等与原子文件 | PASS | 唯一键、复用、SHA、os.replace |
| 权限 / Audit / 重启 | PASS | API 集成测试 |
| PDF 失败隔离 | PASS | XLSX 回归通过 |
| 前端状态闭环 | PASS | 卡片 + 导出中心 + API 测试 |
| 后端 pytest | PASS | 742 passed / 8 skipped |
| ruff check | PASS | 0 error |
| 后端全仓 format | BASELINE | 28 个历史文件，不属于 R4 |
| 前端 type / test / build | PASS | 119 tests |
| 前端全仓 ESLint | BASELINE | 0 error，历史 ProfileCenter warnings |
| git diff --check | PASS | 无空白错误 |

## 9. 风险、回滚与未决问题

- Chromium 二进制约 300 MB，离线部署需在构建制品阶段准备与 Python Playwright 版本匹配的缓存。
- `BackgroundTasks` 适合当前单进程/SQLite 范围；进程在 running 中被强杀时任务不会自动恢复执行，但状态可见、用户可重试同一幂等 Artifact。独立任务队列不属于 R4。
- PDF 字体取决于宿主机本地中文字体；当前 Windows Chromium 实测中文可提取。Linux 交付镜像需显式包含合规中文字体并在镜像 Gate 验证。
- 真实 PDF bytes 会含 Chromium 生成元数据，因此不同的实际重渲染不承诺逐字节相同；相同幂等键复用 ready Artifact，避免正常路径重复渲染。
- 回滚时先关闭 `FF_V2_REPORT_PDF`，HTML/XLSX 保持可用；必要时回退迁移至 `20260716_0011`。浏览器缓存可独立删除，不影响应用数据。
- 全仓 Ruff format 与前端历史 ESLint warnings 为既有基线，本批没有扩大范围修改。

## 10. 复核结论

R4 功能、测试、真实 Chromium smoke 与报告均已完成；未执行任何 Git 暂存、提交或推送。Business Report Rendering R1-R4 实施链路已收口，当前停止，等待 Claude 独立复核和业主决定是否提交。
