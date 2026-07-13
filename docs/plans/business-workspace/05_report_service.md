# Batch 5：Report Service

> 依赖：Batch 3（`AnalyticsQueryPlan` 可被多次调用组合成报告）。
> 阻塞下游：Batch 6（导出需要 `ReportSnapshot`）。
> 总纲见 [`00_master_plan.md`](00_master_plan.md) §15、§20、§21。

## 1. 任务目标

实现统一 `ReportService`（日/周/月/季/半年/年六种周期共用一套服务，**不做六套独立服务**），
`PeriodResolver`、`ReportTemplateRegistry`、`ReportSnapshot` 持久化与版本化。第一版只支持用户
按需点击生成，不接调度器。

## 2. 背景

主计划 §15 已冻结时间语义（周一起始、`Asia/Shanghai`、自然季度/半年/年，季度/半年/年度的财务
周期差异待业主确认）。主计划 §20、§21 已给出架构和快照字段。当前仓库**不存在**任何 `Report*`
领域类（已核实 grep 结果为 0），`IngestionJobRow` 是摄取专用表，不可直接复用为 Report Job 表。

## 3. 当前代码位置

- Analytics 能力（Batch 3 产出）：`apps/api/app/domain/analytics/`
- Job 表模式参考（**不复用，仅参考结构**）：`IngestionJobRow`
  （`infrastructure/persistence/tables.py`，字段 `job_id/status/stage/progress/error/
  created_at/updated_at`）+ `SqliteIngestionJobStore`
- Release/复现性基座：[`application/release_service.py`](../../../apps/api/app/application/release_service.py)
  `current_release_id:72`
- Outbox/Audit（供报告生成事件审计复用）：`infrastructure/observability/outbox.py`

## 4. 冻结契约

沿用主计划 §15、§21 的 `TimeRange`/`ComparisonType`/`ReportSnapshot` 字段定义，逐字落地。补充：

```python
class ReportRequest(BaseModel):
    report_type: str            # 对应 ReportTemplateRegistry 的 template_id
    period_type: Literal["day","week","month","quarter","half_year","year"]
    anchor_date: date           # 用户点击生成时刻的锚点日期，PeriodResolver 据此算 start/end
    requested_by: str
    requested_by_role: str

class ReportJob(BaseModel):
    job_id: str
    report_request: ReportRequest
    status: Literal["pending","running","succeeded","failed"]
    report_id: str | None       # 完成后指向生成的 ReportSnapshot
    error: str | None
    created_at: datetime
    updated_at: datetime
```

`ReportJob` 走**新建**的 `report_jobs` 表，不混用 `ingestion_jobs`（主计划 §20 已说明原因：
两者生命周期字段语义不同）。

## 5. 允许修改文件

- `apps/api/app/domain/reporting/`（新目录：`period_resolver.py`、`template_registry.py`、
  `snapshot.py`）
- `apps/api/app/application/report_service.py`（新文件）
- `apps/api/app/infrastructure/persistence/tables.py`（新增 `ReportSnapshotRow`、`ReportJobRow`）
  + 对应 Alembic 迁移
- `apps/api/app/infrastructure/persistence/sqlite_report_store.py`（新文件）
- `apps/api/app/api/reports.py`（新路由：`POST /api/reports/generate`、
  `GET /api/reports/{report_id}`、`GET /api/reports?report_type=...`（历史版本列表））
- `apps/api/app/application/container.py`（装配 `ReportService`，插入到现有 `db_service`/
  Batch 3 Analytics 服务之后）
- 对应测试文件

## 6. 禁止修改文件

- Batch 3 产出的 `AnalyticsQueryPlan`/`StructuredAnalysisResult` 定义（只能调用，不得改字段）
- `IngestionJobRow`/`SqliteIngestionJobStore`（只作模式参考，不得改动或复用同一张表）
- `apps/api/app/schemas/events.py`（SSE 契约 FROZEN，报告生成走 REST 而非 SSE，除非工单显式
  要求进度通过 SSE 推送——本批默认走轮询 `GET /api/reports/jobs/{job_id}`，不新增 SSE 事件类型）

## 7. 实现要求

1. **`PeriodResolver` 纯函数**：`(period_type, anchor_date) → TimeRange`（当前周期）+
   `TimeRange`（对比基准，按 `ComparisonType`）。边界用例必须覆盖：月末锚点算季度/半年/年、
   闰年 2 月、跨年同比（如 2026-01 与 2025-01）、周边界（周一 vs 周日锚点如何归属）。
2. **`ReportTemplateRegistry`**：模板由 `period_type` + 指标组合 + 章节模板 + 图表粒度 + 明细
   层级四要素决定（主计划 §20），六种周期共用同一个 `ReportService.generate()` 入口，模板差异
   通过 `template_id` 查表得到，不写六个 `if period_type == ...` 的平行分支产生的独立处理路径
   （允许 `PeriodResolver` 内部按 period_type 分支计算日期，但报告生成主流程必须统一）。
3. **异步生成**：复用 FastAPI `BackgroundTasks`，`POST /api/reports/generate` 立即返回
   `ReportJob`（`status=pending`），后台任务完成后更新 `status`/`report_id`，前端轮询或下次进入
   页面时查询。**不引入 Celery/Redis/MQ**（业主硬约束）。
4. **`ReportSnapshot` 生成即定稿**：调用 Batch 3 的 `AnalyticsQueryPlan` 执行拿到
   `StructuredAnalysisResult`，序列化进 `metrics_snapshot`/`charts_snapshot`/`tables_snapshot`，
   计算 `content_hash`（主计划 §21），写入后**不再变化**。
5. **版本化**：同 `report_type`+`period_type`+`period_start`+`period_end` 重新生成时，新建一行
   `is_latest=true`，旧行改 `is_latest=false`，历史版本仍可通过 `GET /api/reports/{report_id}`
   （用具体 `report_id` 而非"最新"语义）读取。
6. **`data_as_of`**：报告生成时刻的时间戳（推荐默认；数据时效实时/同步/T+1 仍待业主确认，见主
   计划 §12 第 8 项——若确认为 T+1，报告限制说明中需标注数据延迟，此调整届时作为小改动进入，
   不影响本批结构）。

## 8. 测试要求

- `test_period_resolver.py`：六种周期 × 边界日期（月末/闰年/跨年/周边界）全覆盖，逐项断言
  `start`/`end`/对比基准 `TimeRange` 正确。
- `test_report_template_registry.py`：模板查表正确性，确认没有隐藏的六套独立分支。
- `test_report_service.py`：生成 → 快照落盘 → 重新生成 → 版本化（旧版本 `is_latest=false`
  且内容不变）→ `content_hash` 一致性。
- `test_reports_api.py`：`BackgroundTasks` 异步流程（pending → succeeded）、失败路径
  （`status=failed` + `error` 字段）。
- 全量 `pytest -q` 0 failed/error，ruff 全绿。

## 9. 手工验证

1. 生成一份本周/本月周报/月报，核对 KPI 与 Batch 3 手工验证记录的数值一致。
2. 重新生成同一周期报告，确认产生新 `report_id`，旧报告仍可访问且内容不变。
3. 重启服务后查询历史报告，确认快照存活（SQLite 持久化验证）。
4. 补一条 Smoke Dataset 数据后，确认旧报告数值不变，新生成的报告体现新数据。

## 10. Gate

- [ ] 六种周期边界测试全部通过
- [ ] 版本化行为符合预期（新建不覆盖，旧版本可读）
- [ ] 服务重启后 Snapshot 存活
- [ ] 补录数据不影响旧报告
- [ ] 全量测试 + lint 全绿

## 11. 阶段报告格式

`docs/reports/business-workspace/batch5_report.md`：六周期边界测试结果表、版本化验证记录、
重启存活验证截图/日志。

## 12. 提交纪律

同前序批次：Codex 不提交，完成后停止等待 Claude 复核。

## 13. Codex 执行提示词

> 业主把下方代码块整段复制给 Codex 即可开工。前置条件：Batch 1-4 已由 Claude 复核并提交
> （Batch 4 前端可与本批并行推进时，以 Claude 明确放行为准）。

```text
# Codex 任务书：Business Workspace Batch 5 — Report Service

你是 enterprise-rag-v2 仓库的实施工程师。本次只做 Batch 5，做完即停，等 Claude 复核。

## 第一步（必做，动手前）
1. 通读 docs/plans/business-workspace/00_master_plan.md（重点 §15、§20、§21）。
2. 通读 docs/plans/business-workspace/05_report_service.md——本批唯一实施依据。
3. 复读 Batch 3 的 AnalyticsQueryPlan 执行入口（apps/api/app/domain/analytics/）。
4. 运行 git status，把输出原样记进阶段报告开头；无关的未提交改动不得覆盖、不得 stage。

## 硬性纪律（违反任一条 = 本批直接判失败）
- 只改工单 §5 允许清单内的文件；§6 禁止清单绝对不碰。
- 禁止 git add / git commit / git push。
- 后端测试一律用 apps/api/.venv/Scripts/python.exe -m pytest。
- 新建 report_jobs / report_snapshots 表；禁止复用或改动 ingestion_jobs 表及其 Store。
- 异步只用 FastAPI BackgroundTasks + SQLite 状态 + REST 轮询；禁止 Celery/Redis/MQ/独立调度
  进程；不新增任何 SSE 事件类型。
- PeriodResolver 是无状态纯函数；月末锚点、闰年 2 月、跨年同比、周边界（周一起始）用例必须全绿。
- 六种周期共用同一个 ReportService.generate() 主流程，模板差异只经 ReportTemplateRegistry 查表
  表达，不得出现六套平行的报告生成分支。
- ReportSnapshot 生成即定稿：重新生成 = 新版本行（is_latest 翻转），旧行内容与 content_hash
  永不改变；补录数据不影响旧报告。
- data_as_of 为报告生成时刻时间戳，时区 Asia/Shanghai。
- 卡壳规则：3 次未过 → 写 docs/reports/BLOCKERS.md → 停下等 Claude。

## Gate（全绿才算完成，自检结果逐项写进报告）
- cd apps/api && .venv/Scripts/python -m pytest 全绿
- ruff format --check . && ruff check . 零告警
- git diff --check 无空白错误
- 六种周期边界测试全部通过；版本化行为验证通过；服务重启后 Snapshot 存活；补录不影响旧报告
- 工单 §9 手工验证 4 项完成并留证，§10 清单逐项勾选

## 交付物
1. 代码 + 迁移 + 测试（工单 §7/§8）。
2. docs/reports/business-workspace/batch5_report.md（含六周期边界测试结果表、版本化与重启验证记录）。
3. 停止，等待 Claude 复核。
```
