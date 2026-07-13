# Batch 6：On-demand Export

> 依赖：Batch 5（`ReportSnapshot`）。
> 阻塞下游：Batch 7（Release 前的全量 Smoke 需要导出能力已就绪）。
> 总纲见 [`00_master_plan.md`](00_master_plan.md) §22。

## 1. 任务目标

实现 `ExportRenderer`：从 `ReportSnapshot` 出发，产出 Markdown/HTML 预览、CSV 明细、
**XLSX**（多 Sheet）三种格式。**PDF 已由业主决策后置（2026-07-13）：不作为第一版硬要求，本批
不含 PDF、不新增任何 PDF 依赖**，`format="pdf"` 请求返回明确的"暂不支持"错误（非 500）并照常
审计；选型背景保留在 §3 供未来独立决策。导出必须权限受控、审计、限流、内容与快照一致。

## 2. 背景

主计划 §22 已核实依赖现状：`openpyxl`（已有）、`python-docx`（已有，本计划不用）、`PyMuPDF`
（已有，AGPL 许可证需法务复核，职责定位是"解析摄取输入"而非"生成报表输出"）；`pandas`/
`reportlab`/`weasyprint` 均**未安装**。P11 脱敏投影器（`trace_export.py`/`export_adapters.py`）
仍是 `NotImplementedError` 骨架，**本批不修复 P11**（不在范围内），但导出实现时要避免重蹈
"先建骨架不建闭环"的覆辙。

## 3. PDF 后置决策（业主已拍板 2026-07-13，本批无待决策事项）

**已决策**：PDF 不作为第一版硬要求；第一版 = 页面预览（Markdown/HTML）+ CSV + XLSX，已满足业主
§5 "第一版最低要求"（预览 + CSV + 至少一种正式报告格式，XLSX 即正式格式）。PDF 选型作为**后续
独立决策 + 独立小批次**，不得阻塞描述性分析与 Report Snapshot。届时的选型背景保留如下（当时倾向
方案 B）：

| 方案 | 依赖 | 许可证 | 理由 |
|---|---|---|---|
| A：复用 `PyMuPDF` | 已有，零新增 | AGPL-3.0 | 省依赖，但许可证对商业分发有传染性风险，且现有
定位是解析输入而非生成输出，职责混用 |
| B：新增 `reportlab` | 新增 | BSD 类 | 行业标准报表 PDF 库，许可证更干净，职责单一 |

本批实现纪律：不新增任何 PDF 依赖；`ExportFormat` 枚举保留 `pdf` 字面量以稳定契约，但 API 对
`format="pdf"` 返回 400 + 明确"暂不支持，敬请期待"提示，并记录审计（`outcome` 标记不支持格式），
不产生 `ExportArtifact` 行。

## 4. 当前代码位置

- `ReportSnapshot` 存储（Batch 5 产出）：`apps/api/app/infrastructure/persistence/
  sqlite_report_store.py`
- Result Policy 脱敏模式参考：[`domain/db/result_policy.py:11-48`](../../../apps/api/app/domain/db/result_policy.py)
  `apply_result_policy()`
- Audit 记录模式参考：[`application/db_service.py:187-202`](../../../apps/api/app/application/db_service.py)
  `_record_audit`
- 现有（不相关但避免混淆）observability 导出：
  [`apps/api/app/api/observability.py:62-96`](../../../apps/api/app/api/observability.py)
  （`/queries`/`/audit`/`/badcases`，JSON 接口，非文件下载）
- 前端占位页（**未对接任何 API，不能假设已有能力**）：
  [`ExportsPage.vue`](../../../apps/web/src/modules/console/pages/ExportsPage.vue)（1-89 行）

## 5. 冻结契约

```python
class ExportFormat(str, Enum):
    markdown = "markdown"; html = "html"; csv = "csv"; xlsx = "xlsx"; pdf = "pdf"

class ExportArtifact(BaseModel):
    artifact_id: str
    report_id: str               # 指向 ReportSnapshot，不可指向"实时查询结果"
    format: ExportFormat
    file_path: str
    file_size_bytes: int
    content_hash: str            # 必须等于源 ReportSnapshot.content_hash 的派生值，用于一致性校验
    created_at: datetime
    created_by: str
    row_count: int | None
    status: Literal["ready","denied","failed"]
```

**铁律（业主原文 §5，逐字冻结）**：`ExportRenderer` 只读 `ReportSnapshot` 里已落盘的
`metrics_snapshot`/`tables_snapshot`/`charts_snapshot`，**不得**重新调用 `sql_executor` 或
`AnalyticsQueryPlan` 重新计算——导出内容与页面预览内容必须逐字节可比对一致。

## 6. 允许修改文件

- `apps/api/app/domain/reporting/export_renderer.py`（新文件）
- `apps/api/app/domain/reporting/xlsx_writer.py`（新文件，多 Sheet：摘要/KPI/趋势/区域/产品/
  客户/明细，用已有 `openpyxl`）
- `apps/api/app/domain/reporting/csv_writer.py`（新文件，标准库 `csv`）
- `apps/api/app/domain/reporting/markdown_renderer.py`（新文件）
- `apps/api/app/api/reports.py`（新增 `POST /api/reports/{report_id}/export`、
  `GET /api/reports/{report_id}/export/{artifact_id}/download`）
- `apps/api/app/infrastructure/persistence/tables.py`（新增 `ExportArtifactRow`）+ 迁移
- ~~`apps/api/pyproject.toml`~~——**本批不改此文件**（PDF 已后置，其余三种格式零新增依赖，
  `openpyxl` 已有）
- `apps/web/src/modules/console/pages/ExportsPage.vue` 或新建业务侧导出入口组件（对接真实 API，
  与 console 的 observability 导出页明确区分，不得混淆两套导出）
- `apps/web/src/api/reportExport.ts`（新文件）
- 对应测试文件

## 7. 禁止修改文件

- `apps/api/app/domain/db/result_policy.py`、`policy.py`（只复用其脱敏模式的设计思路，不改动
  这两个 P9 文件本身；导出侧的脱敏逻辑写在 `export_renderer.py` 里，调用 Batch 3/5 已经脱敏过
  的 `ReportSnapshot` 内容，不需要重新触碰 P9 内部实现）
- `apps/api/app/api/observability.py`（现有 badcases/queries/audit 导出，与业务报表导出是两套
  系统，不得合并或复用同一路由前缀）
- `apps/api/app/application/trace_export.py`、`infrastructure/export_adapters.py`（P11 脱敏
  投影器骨架，本批不修复，不得假装它已实现并依赖它）

## 8. 实现要求

1. **权限**：导出请求携带 `role`，复用 Batch 3 已确立的字段级权限模式——`ReportSnapshot` 里
   本就不该含无权限字段（Batch 3/5 生成时已按角色脱敏），但导出时仍需二次校验请求者角色与
   报告生成时的角色范围匹配，不匹配则 `status="denied"` + 审计记录，不返回文件。
2. **审计**：每次导出请求（无论成功/拒绝）记录 `AuditRecord`，字段参照主计划 §25（
   `workspace_mode/report_id/export_format/row_count/latency/outcome/release_id`），复用
   Outbox 通道。
3. **限流**：最大行数（复用 §11 `max_rows` 式配置，导出场景可以比查询场景宽松但必须有硬上限）、
   最大文件大小（新增配置项，超限拒绝并提示用户缩小范围而非静默截断）。
4. **一致性校验**：导出前重新计算源 `ReportSnapshot` 的 `content_hash`，与落盘值比对，不一致
   （理论上不该发生，除非快照被篡改）则拒绝导出并高优先级告警。
5. **XLSX 多 Sheet**：摘要、KPI、趋势、区域、产品、客户、明细，按 `ReportSnapshot` 里实际存在
   的章节动态生成（不是固定 7 个 Sheet，报告没有的章节不生成空 Sheet）。
6. **下载**：`GET .../download` 返回文件流，`Content-Disposition` 正确设置文件名（含报告类型+
   周期，避免中文文件名的编码问题，需测试验证）。

## 9. 测试要求

- `test_export_renderer.py`：Markdown/CSV/XLSX 内容与源 `ReportSnapshot` 逐字段比对一致。
- `test_export_permissions.py`：无权限角色导出被拒绝 + 审计记录存在；有权限角色正常导出。
- `test_export_limits.py`：超最大行数/文件大小被拒绝且给出明确提示。
- `test_export_consistency.py`：`content_hash` 校验路径（正常一致 + 人为构造不一致场景下正确
  拒绝）。
- `format="pdf"` 请求：断言返回 400 + 明确"暂不支持"提示，且有对应审计记录（PDF 已后置）。
- 全量 `pytest -q` 0 failed/error，ruff 全绿。

前端：`vue-tsc`/`eslint`/`vitest`/`build` 全绿，新增导出入口组件的交互测试（点击导出 → loading
→ 下载触发）。

## 10. 手工验证

1. 生成一份月报，分别导出 Markdown 预览、CSV、XLSX，人工核对三种格式内容与页面预览、与
   `ReportSnapshot` 原始数据逐项一致。
2. 用无权限角色尝试导出含价格/客户明细的报告，确认被拒绝且能在审计日志里查到这条 denied 记录。
3. 打开导出的 XLSX，确认多 Sheet 结构正确、中文字段名/文件名无乱码。
4. 下载大文件（构造超限场景）确认被正确拒绝而非卡死或截断。

## 11. Gate

- [ ] 三种格式（Markdown/HTML、CSV、XLSX）内容一致性测试全部通过；`format="pdf"` 返回明确
      不支持且有审计
- [ ] 权限拒绝 + 审计记录验证通过
- [ ] 限流（行数/文件大小）验证通过
- [ ] 中文文件名/内容编码验证通过
- [ ] 全量测试 + lint 全绿（前后端）

## 12. 阶段报告格式

`docs/reports/business-workspace/batch6_report.md`：三种格式的样本文件（或截图/内容摘录）、
权限拒绝审计记录截图、限流验证记录、PDF 后置落实确认（本批未引入任何 PDF 依赖、`pdf` 请求被
正确拒绝并审计）。

## 13. 提交纪律

同前序批次：Codex 不提交，完成后停止等待 Claude 复核。

## 14. Codex 执行提示词

> 业主把下方代码块整段复制给 Codex 即可开工。前置条件：Batch 1-5 已由 Claude 复核并提交。
> PDF 已由业主决策后置（2026-07-13），本批固定为 Markdown/HTML + CSV + XLSX 三种格式，无待
> 决策事项。

```text
# Codex 任务书：Business Workspace Batch 6 — On-demand Export

你是 enterprise-rag-v2 仓库的实施工程师。本次只做 Batch 6，做完即停，等 Claude 复核。

## 第一步（必做，动手前）
1. 通读 docs/plans/business-workspace/00_master_plan.md（重点 §22、§24、§25）。
2. 通读 docs/plans/business-workspace/06_report_snapshot_export.md——本批唯一实施依据，
   注意 §3：PDF 已后置，本批固定三种格式（Markdown/HTML + CSV + XLSX）。
3. 复读 Batch 5 的 ReportSnapshot 存储实现。
4. 运行 git status，把输出原样记进阶段报告开头；无关的未提交改动不得覆盖、不得 stage。

## 硬性纪律（违反任一条 = 本批直接判失败）
- 只改工单 §6 允许清单内的文件；§7 禁止清单绝对不碰。
- 禁止 git add / git commit / git push。
- 后端测试一律用 apps/api/.venv/Scripts/python.exe -m pytest。
- ExportRenderer 只读 ReportSnapshot 已落盘内容（metrics/charts/tables_snapshot）；禁止调用
  sql_executor、禁止重新执行 AnalyticsQueryPlan——导出内容与页面预览必须逐字节可比对一致。
- 导出前校验源 ReportSnapshot 的 content_hash，不一致则拒绝导出并告警。
- 每次导出请求（成功/拒绝）都写 AuditRecord 走 Outbox；无权限 → status="denied" + 审计，
  不返回文件。
- 最大行数、最大文件大小是硬上限，超限明确拒绝并提示缩小范围，不许静默截断。
- PDF 已由业主决策后置（2026-07-13）：只做 Markdown/HTML + CSV + XLSX（openpyxl 已有，零新增
  依赖）；不得新增任何 PDF 依赖；本批不改 pyproject.toml；format=pdf 请求返回 400 + 明确
  "暂不支持"提示并记录审计。XLSX 多 Sheet 按快照实际章节动态生成，不造空 Sheet。
- 不碰 trace_export.py / export_adapters.py（P11 骨架，不修复也不依赖）与
  api/observability.py（observability 导出是另一套系统，不得合并路由）。
- 中文文件名/内容编码正确（Content-Disposition 处理），需有测试。
- 卡壳规则：3 次未过 → 写 docs/reports/BLOCKERS.md → 停下等 Claude。

## Gate（全绿才算完成，自检结果逐项写进报告）
- cd apps/api && .venv/Scripts/python -m pytest 全绿
- ruff format --check . && ruff check . 零告警
- cd apps/web && npx vue-tsc --noEmit && npx eslint . --ext .ts,.vue && npx vitest run
  && npm run build 全绿（本批含前端导出入口）
- git diff --check 无空白错误
- 各格式内容一致性/权限拒绝+审计/限流/编码测试全部通过
- 工单 §10 手工验证 4 项完成并留证，§11 清单逐项勾选

## 交付物
1. 代码 + 迁移 + 测试（工单 §8/§9）。
2. 各格式样本文件或内容摘录附进报告。
3. docs/reports/business-workspace/batch6_report.md（格式按工单 §12）。
4. 停止，等待 Claude 复核。
```
