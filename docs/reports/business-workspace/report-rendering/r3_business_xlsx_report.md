# Business Report Rendering R3 阶段报告

日期：2026-07-17
Batch：R3 — 正式业务 XLSX
状态：实现完成，等待 Claude 独立复核；WPS 人工打开项因本机未安装 WPS 待补证

## 1. 开始状态

- HEAD：`9323f4a3a1894029683a6d6a378a4934401fce18`
- Branch：`main`
- 进入 R3 时 `git status --short` 原始输出：

```text
A  docs/learning/daily/2026-07-16.md
M  docs/learning/engineering-memory.md
M  docs/learning/troubleshooting-playbook.md
```

- 上述学习资料改动在 R3 开始前已经存在且处于 staged 状态，R3 未修改、未回退、未重新暂存它们。
- 本批未执行 `git add`、`git commit`、`git push`，未进入 R4，未增加 Playwright、Chromium 或 PDF 能力。

## 2. 实际修改文件

后端：

- `apps/api/app/api/reports.py`
- `apps/api/app/domain/reporting/export_renderer.py`
- `apps/api/app/domain/reporting/xlsx_writer.py`（删除旧 JSON path XLSX Writer）
- `apps/api/app/infrastructure/reporting/xlsx_renderer.py`（新增）
- `apps/api/app/tests/test_export_limits.py`
- `apps/api/app/tests/test_export_renderer.py`
- `apps/api/app/tests/test_report_xlsx.py`（新增）

前端：

- `apps/web/src/components/business/AnalysisMessageCard.vue`
- `apps/web/src/components/business/AnalysisMessageCard.test.ts`

报告：

- `docs/reports/business-workspace/report-rendering/r3_business_xlsx_report.md`

## 3. 实现摘要

### 3.1 正式业务 XLSX

- 新增 `XlsxReportRenderer`，输入只接受 R1/R2 已冻结的 `ReportRenderModel`。
- 导出 API 对同一 `ReportSnapshot` 只构建一次 `ReportRenderModel`，HTML 与 XLSX 回调复用该模型；XLSX 渲染过程中没有数据库查询、SQL Executor、Analytics Executor、LLM 或 RAG 调用。
- 删除旧 `xlsx_writer.py` 的 JSON path flatten 工作簿实现。CSV 继续使用原审计投影，并将文件名显式标记为 `*_审计快照.csv`。
- 正式工作簿按冻结内容动态生成：`报告摘要`、`KPI 数据`、`趋势分析`、`排名与分布`、`图表数据`、`订单明细`（仅冻结明细可用时）、`指标口径`、`口径与追溯`。
- 摘要页包含标题、周期、来源、来源版本、data_as_of、报告生成时间、Snapshot Hash、3–5 个 KPI、描述性结论、主图 PNG 和限制说明。
- 主图复用 R2 离线 `ChartRenderer`；若图表渲染受控失败，只显示固定降级提示，冻结图表数据仍保留在业务 Sheet。
- 趋势、排名、分布、业务表和指标口径均按业务字段展开，不出现 `items[0].rows[...]` 等内部 JSON 路径。

### 3.2 冻结明细与上限

- 只有 `FrozenDetailModel.available=true` 时才生成 `订单明细`。
- 冻结行数与实际行不一致时明确拒绝，不补查、不静默截断。
- 工作簿业务行数、单元格数量和最终文件大小均有硬上限；超限统一返回“请缩小范围后重试”。
- 订单号列按文本写入，保留前导零和长编号，不使用 Excel 自动数值转换。
- 精度超过 Excel 15 位有效数字的值按文本写入，避免 Excel 静默改写；正常金额、数量、百分比和日期使用对应显示格式。

### 3.3 XLSX 安全与可读性

- 所有文本统一处理 `= + - @` 公式前缀，写入前增加单引号；工作簿不生成业务公式。
- Sheet 名清洗 `[]:*?/\\`、限制 31 字符并确定性去重。
- 不创建 VBA 宏、外部 Excel 链接或外部数据连接。
- 表格启用冻结首行、自动筛选、合理列宽、品牌色表头、斑马纹、自动换行和 A4 打印设置。
- API 仍先校验 Snapshot hash；RenderModel hash 不一致同样按 409 拒绝并写失败审计。
- Artifact 继续保留 `snapshot_content_hash`、`render_input_hash`、模板/渲染器版本、artifact SHA-256、请求者和落盘文件信息。

### 3.4 前端入口

- 原“导出 XLSX”明确改名为“导出正式 XLSX”。
- 状态文案区分“正在固化分析快照”“正在生成正式业务 XLSX”“正式业务 XLSX 已生成并下载”。
- 没有增加前端计算、JSON 展平或假数据；仍走既有受认证的报告固化、Artifact 创建与下载 API。

## 4. 冻结契约与边界核对

- [x] `ReportSnapshot` 业务事实与 `content_hash` 语义未修改。
- [x] `ReportRenderModel` 是正式 XLSX 唯一渲染输入。
- [x] 导出不重新查询、不调用模型、不补齐缺失明细。
- [x] CSV 仍为审计快照，且命名明确。
- [x] 正式 XLSX 不包含 JSON path。
- [x] 订单明细只来自冻结明细。
- [x] 公式注入、Sheet 名、外链、宏和精度边界有自动测试。
- [x] 权限、Audit/Outbox、Artifact 持久化与下载 API 继续复用既有链路。
- [x] SSE、Citation、Router、Working Memory、Knowledge Workspace、Analytics 数值计算均未修改。
- [x] 未实现 R4 的 PDF、异步 Artifact、Playwright 或 Chromium。

## 5. 专项测试

最终专项命令：

```text
.venv/Scripts/python.exe -m pytest -q \
  app/tests/test_report_xlsx.py \
  app/tests/test_export_renderer.py \
  app/tests/test_export_limits.py

9 passed
```

覆盖：

1. 规定 Sheet 与顺序；
2. Snapshot/RenderModel 数值和 Narrative 一致；
3. 工作簿不存在 JSON path、Excel 公式和外部链接；
4. 摘要页包含离线主图 PNG；
5. 冻结明细 Sheet 的有/无条件；
6. 订单号文本、前导零；
7. `= + - @` 公式注入转义；
8. Sheet 名清洗、31 字符和去重；
9. 明细不完整、行数/文件大小超限明确拒绝；
10. 审计 CSV 的文件名与 path 投影保持；
11. 正式 XLSX 经真实 export/download API 落盘并下载后仍可解析。

API、权限、预览和导出联合回归：

```text
22 passed
```

前端专项：

```text
AnalysisMessageCard.test.ts: 4 passed
vue-tsc --noEmit: passed
R3 frontend files eslint: passed
```

## 6. 全量 Gate

### 后端

- `.venv/Scripts/python.exe -m pytest`：PASS，`727 passed / 8 skipped / 0 failed / 0 error`。
- `.venv/Scripts/python.exe -m ruff check .`：PASS，0 error。
- R3 修改文件 `ruff format --check`：PASS。
- 全仓 `ruff format --check .`：仍报告 29 个进入 R3 前已存在、且本批未修改的 formatter 基线文件；R3 未越界批量格式化它们。

### 前端

- `npx vue-tsc --noEmit`：PASS。
- `npx vitest run`：PASS，`36 files / 118 tests`。
- `npm run build`：PASS。
- `npx eslint . --ext .ts,.vue`：exit 0、0 errors；195 条既有 warning 全部位于非 R3 文件 `ProfileCenterPage.vue`。R3 修改文件无 warning。
- Vite 仍报告既有主 chunk 大于 500 kB 的提示；本批未做计划外拆包。

### 仓库

- `git diff --check`：PASS，无 whitespace error。
- 未执行 git add / commit / push。

## 7. 手工与兼容性验证证据

1. 由真实 `ReportSnapshot -> ReportRenderModel -> XlsxReportRenderer` 生成 36,357 字节样本。
2. 使用本机 Microsoft Excel 后台只读打开成功：`Sheets=7`，首 Sheet 为 `报告摘要`。
3. 样本随后清理，没有作为业务数据或交付 Artifact 留在仓库。
4. 本机注册表和常见安装路径均未找到 WPS，因此无法在本机伪造“WPS 已打开”证据；需要 Claude/业主在安装 WPS 的环境补一次人工打开。
5. openpyxl 二次读取、API 下载后二次读取、Sheet/图片/公式/外链检查均通过，证明 OOXML 包结构可解析。

## 8. R3 Gate 清单

- [x] 不存在 `items[0].rows` 路径。
- [x] 规定业务 Sheet 按冻结内容正确生成。
- [x] 数据、Narrative、Hash 与 Snapshot/RenderModel 一致。
- [x] Excel 公式注入测试通过。
- [x] Microsoft Excel 真实打开成功。
- [ ] WPS 真实打开：本机未安装，待具备 WPS 的复核环境补证。
- [x] 有冻结明细才生成订单明细。
- [x] 无冻结明细不补查。
- [x] 审计 CSV 明确命名。
- [x] 后端和前端功能测试、类型检查、构建通过。
- [x] R3 修改文件 Ruff/ESLint/格式检查通过。

## 9. 风险与回滚

1. WPS 兼容性尚缺真实客户端人工证据；回滚不需要数据迁移，可恢复旧 XLSX 入口，但不建议恢复 JSON path 工作簿。
2. 工作簿使用 openpyxl 普通模式以支持图片、样式和多 Sheet；通过最大行数和最大单元格数限制内存。若未来明细规模提高，应另行设计 write-only 明细工作簿，不能静默降低当前限制。
3. 超过 Excel 精度范围的数值按文本保存，优先保证冻结事实不被改写；使用者若要在 Excel 内二次运算，应明确接受精度和口径风险。
4. 全仓 formatter 与 ESLint warning 是既有基线，不属于 R3；复核时应精确选择 R3 文件，避免把 staged 的学习资料混入 R3。

## 10. 结论

R3 计划内代码能力已经完成：审计 CSV 保留、正式业务 XLSX 改为由 `ReportRenderModel` 确定性渲染、JSON path 工作簿移除、冻结明细与安全边界落地、前端正式导出入口可用，后端与前端全量功能回归通过。

唯一未形成绿色证据的是本机不存在 WPS 客户端，已明确保留为人工复核项，不伪造通过。R3 到此停止，等待 Claude 独立复核；不进入 R4。
