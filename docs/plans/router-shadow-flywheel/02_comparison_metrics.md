# Batch 2：Comparison 持久化与指标服务

> 依赖：Batch 1（Shadow 调用产出 `ShadowRouteResult`，本批把它升级为正式持久化 + 指标 API）。
> 阻塞下游：Batch 3（前端工作台需要本批的持久化数据和指标 API）、Batch 4（数据集导出需要本批
> 的持久化 schema）。
> 总纲见 [`00_master_plan.md`](00_master_plan.md) §6、§9、§10、§12（第 5 项）。

## 1. 任务目标

新建 `router_comparisons` 表持久化每次 Main/Shadow 对比，实现 §6 定义的全部指标计算
（未标注：agreement/disagreement/success/timeout rate、延迟分布、路由分布；已标注：
accuracy/accuracy_delta/per-route precision-recall-F1/confusion matrix/三态胜负计数），
新增只读聚合 API。**本批不做前端**，指标 API 用 curl/pytest 验证即可。

## 2. 背景

Batch 1 已把 Shadow 结果写进 span，本批把它变成一等公民的持久化记录，并在此基础上计算
主计划 §6 定义的全部指标。主计划 §2.2 已给出 V1 `compute_router_metrics()` 的实现参考
（`accuracy`/`per_route`/`confusion_matrix`/`error_type_distribution`/`wrong_cases`），
本批复用其**指标定义**，不复用其代码（V1 是纯 Python 脚本处理 JSONL，V2 要基于 SQL/ORM
查询）。

## 3. 当前代码位置

- `ShadowRouteResult`/`RouterInputSnapshot`（Batch 1 产出）：
  `apps/api/app/domain/routing/shadow.py`
- Persistence 表定义风格参考：
  [`infrastructure/persistence/tables.py`](../../../apps/api/app/infrastructure/persistence/tables.py)
  （`ReportJobRow`/`ReportSnapshotRow` 的 JSON 列用法，`tables.py:170-212`）
- Observability API 分页/筛选模式参考：
  [`api/observability.py`](../../../apps/api/app/api/observability.py)
  （`Query(default=100, ge=1, le=1000)` 风格）
- 隔离校验参考（脱敏/去重逻辑可部分复用）：
  [`domain/observability/badcase.py`](../../../apps/api/app/domain/observability/badcase.py)
  `sanitize_answer_preview`（来自 `domain/observability/models.py:28-32`）

## 4. 冻结契约

沿用主计划 §9 的 `RouterComparisonRecord` 完整字段定义，逐字落地。补充指标响应契约：

```python
class UnlabeledMetrics(BaseModel):
    total_samples: int
    agreement_rate: float | None
    disagreement_rate: float | None
    shadow_success_rate: float
    shadow_timeout_rate: float
    main_latency_p50_ms: int
    main_latency_p95_ms: int
    shadow_latency_p50_ms: int | None
    shadow_latency_p95_ms: int | None
    main_route_distribution: dict[str, int]
    shadow_route_distribution: dict[str, int]

class LabeledMetrics(BaseModel):
    labeled_sample_count: int          # 恒必须出现，0 时其余 accuracy 字段为 null
    main_accuracy: float | None
    shadow_accuracy: float | None
    accuracy_delta: float | None
    main_confusion_matrix: dict[str, dict[str, int]]   # gold -> predicted -> count
    shadow_confusion_matrix: dict[str, dict[str, int]]
    per_route_main: dict[str, dict[str, float]]        # route -> {precision,recall,f1}
    per_route_shadow: dict[str, dict[str, float]]
    shadow_win: int
    main_win: int
    both_wrong: int
    both_correct: int
```

## 5. 允许修改文件

- `apps/api/app/domain/observability/router_comparison.py`（新文件：`RouterComparisonRecord`
  契约 + 纯函数指标计算——`compute_unlabeled_metrics`/`compute_labeled_metrics`）
- `apps/api/app/infrastructure/persistence/sqlite_router_comparison.py`（新文件：
  `SqliteRouterComparisonStore`，参照 `sqlite_badcase.py`/`sqlite_report_store.py` 的
  session_factory 注入模式）
- `apps/api/app/infrastructure/persistence/tables.py`（新增 `RouterComparisonRow`）+
  对应 Alembic 迁移（命名 `YYYYMMDD_NNNN_router_comparisons.py`）
- `apps/api/app/api/router_comparisons.py`（新路由：`GET /api/router-comparisons`
  （分页+筛选：分歧/未审核/状态/adapter 版本）、`GET /api/router-comparisons/{comparison_id}`、
  `GET /api/router-comparisons/metrics`（未标注指标）、
  `GET /api/router-comparisons/metrics/labeled`（已标注指标）、
  `POST /api/router-comparisons/{comparison_id}/review`（写入 `gold_route`/`review_status`/
  `reviewer`，走 `require_api_key`，参照 `observability.py` 现有 `reject_badcase`/
  `promote_badcase` 的鉴权模式））
- `apps/api/app/application/chat_service.py`（Batch 1 的 fire-and-forget Shadow 任务完成后，
  改为落库而不是只写 span；span 记录保留作为调试辅助，不删除）
- `apps/api/app/application/container.py`（装配 `SqliteRouterComparisonStore`）
- 对应测试文件

## 6. 禁止修改文件

- Batch 1 产出的 `RouterInputSnapshot`/`ShadowRouteResult`（只能被消费，字段不得改）
- `domain/observability/badcase.py`/`models.py`（只复用 `sanitize_answer_preview` 等既有
  函数，不改动其内部实现）
- `schemas/events.py`（SSE 契约 FROZEN，本批全部是 REST，不新增 SSE 事件）
- `domain/routing/router.py`

## 7. 实现要求

1. **`agreement` 计算时机**：Shadow 任务完成时读取同一请求 Main 的 `route`（此时 Main 早已
   完成，因为 Shadow 是 fire-and-forget，通常在 Main 响应发出之后才完成）——需要一个机制
   让 Shadow 任务拿到 Main 的最终 `route`（比如把 `RouteDecision` 一并传给 Shadow 任务闭包，
   不需要重新查询任何存储）。
2. **`main_accuracy`/`shadow_accuracy` 空分母铁律**：`labeled_sample_count==0` 时上述两个
   字段和 `accuracy_delta` 必须是 `null`，绝不是 `0.0`——这是主计划 §6.2/§12 的硬约束，
   写专项测试钉住。
3. **precision/recall/F1 计算**：标准多分类定义，以 `gold_route` 为参照真值，`main_route`/
   `shadow_route` 分别作为两套预测，对五个 route 值各算一遍；`shadow_status != "ok"` 的记录
   在计算 `shadow_accuracy`/`shadow_confusion_matrix` 时按"预测为空/错误"处理，不能从分母
   剔除（呼应主计划 §6.2）。
4. **`shadow_win`/`main_win`/`both_wrong`/`both_correct`**：仅在 `gold_route` 存在时计算，
   四个计数互斥且相加应等于 `labeled_sample_count`（专项测试断言这个恒等式）。
5. **脱敏**：`query_hash` 用 SHA-256；`effective_query_preview` 复用
   `sanitize_answer_preview()` 并截断（如 100 字符），不存完整原文，见主计划 §10。
6. **人审写入**：`POST .../review` 校验 `gold_route` 属于五值枚举或显式的"无效样本"标记
   （`review_status="invalid_sample"` 时 `gold_route` 允许为空）；写入后立即重算
   `main_correct`/`shadow_correct` 并落库，不留给查询时动态计算（避免每次读都重新算，
   也让历史记录在指标定义变化时保持可追溯的原始判定）。

## 8. 测试要求

- `test_router_comparison_persistence.py`：写入/查询/筛选（分歧、未审核、状态、adapter
  版本）基本功能。
- `test_router_comparison_metrics_unlabeled.py`：agreement/disagreement/success/timeout
  rate 计算正确性；空数据集时不报错、返回合理默认值。
- `test_router_comparison_metrics_labeled.py`：**核心**——空标注集时 accuracy 系列字段全部
  为 `null`；构造一组已知 gold/main/shadow 组合手算验证 confusion matrix、precision/recall/
  F1、四态互斥计数恒等式；`shadow_status != "ok"` 记录正确计入错误而非被跳过。
- `test_router_comparison_review_api.py`：鉴权、非法 `gold_route` 拒绝、写入后
  `main_correct`/`shadow_correct` 正确回填。
- 全量 `pytest -q` 0 failed/error，ruff 全绿。

## 9. 手工验证

1. 真实开启 Shadow（Batch 1 Flag），跑若干真实问题，确认 `router_comparisons` 表里出现
   对应记录，字段齐全（尤其 `agreement` 正确计算）。
2. 调用 `GET .../metrics`（未标注），核对返回的 `route_distribution`/`agreement_rate` 与
   手工统计的原始数据一致。
3. 对若干条记录手工调用 `POST .../review` 写入 `gold_route`，再调用
   `GET .../metrics/labeled`，核对 `labeled_sample_count` 与已标注数量一致，`main_accuracy`/
   `shadow_accuracy` 手算复核。
4. 重启服务后确认历史 comparison 记录和已标注结果存活（SQLite 持久化验证，参照 Batch 5
   report_service 的验证方式）。

## 10. Gate

- [ ] 未标注指标计算正确
- [ ] 已标注指标计算正确，空分母铁律测试通过
- [ ] 三态/四态互斥计数恒等式测试通过
- [ ] 敏感字段不落库（原文只存脱敏预览+hash）
- [ ] 服务重启后数据存活
- [ ] 全量测试 + lint 全绿

## 11. 阶段报告格式

`docs/reports/router-shadow-flywheel/batch2_report.md`：真实 Shadow 运行产出的记录样例、
未标注/已标注指标计算结果（含手算复核过程）、重启存活验证。

## 12. 提交纪律

同 Batch 1：Codex 不提交，完成后停止等待 Claude 复核。

## 13. Codex 执行提示词

> 业主把下方代码块整段复制给 Codex 即可开工。前置条件：Batch 1 已由 Claude 复核并提交。

```text
# Codex 任务书：Router Shadow Batch 2 — Comparison 持久化与指标服务

你是 enterprise-rag-v2 仓库的实施工程师。本次只做 Batch 2，做完即停，等 Claude 复核。

## 第一步（必做，动手前）
1. 通读 docs/plans/router-shadow-flywheel/00_master_plan.md（重点 §6、§9、§10、§12 第 5 项）。
2. 通读 docs/plans/router-shadow-flywheel/02_comparison_metrics.md——本批唯一实施依据。
3. 复读 Batch 1 产出的 domain/routing/shadow.py。
4. 运行 git status，把输出原样记进阶段报告开头；无关的未提交改动不得覆盖、不得 stage。

## 硬性纪律（违反任一条 = 本批直接判失败）
- 只改工单 §5 允许清单内的文件；§6 禁止清单绝对不碰。
- 禁止 git add / git commit / git push。
- 后端测试一律用 apps/api/.venv/Scripts/python.exe -m pytest。
- 空分母铁律：labeled_sample_count==0 时 main_accuracy/shadow_accuracy/accuracy_delta 必须
  是 null，绝不能是 0.0；任何 accuracy 类响应都必须带 labeled_sample_count 字段。绝不允许
  用 main_route 回填 gold_route，代码里不能有这种路径。
- shadow_status != "ok" 的记录在计算 shadow_accuracy 时必须计入错误，不能从分母悄悄剔除。
- 不存完整原文 query，只存 query_hash 和脱敏截断预览（复用
  domain/observability/models.py 的 sanitize_answer_preview）。
- 人审写接口必须鉴权（复用现有 require_api_key 模式）。
- 卡壳规则：3 次未过 → 写 docs/reports/BLOCKERS.md → 停下等 Claude。

## Gate（全绿才算完成，自检结果逐项写进报告）
- cd apps/api && .venv/Scripts/python -m pytest 全绿
- ruff format --check . && ruff check . 零告警
- git diff --check 无空白错误
- 空分母铁律、四态互斥恒等式、confusion matrix/precision/recall/F1 手算复核测试全部通过
- 工单 §9 手工验证 4 项完成并留证，§10 清单逐项勾选

## 交付物
1. 代码 + 迁移 + 测试（工单 §7/§8）。
2. docs/reports/router-shadow-flywheel/batch2_report.md（格式按工单 §11）。
3. 停止，等待 Claude 复核。
```
