# 2026-09-09 统一受治理报表最终测试记录

## 当前结论

最后冻结代码的完整技术门禁已通过。后端 `4361 passed / 8 skipped / 0 failed/errors`，耗时 `1917.89s`（31:57）；完整 evaluation `145 passed / 31 skipped`；前端 `551 tests passed`，build 通过，lint `0 errors / 9 warnings`。销售与物流真实四格式、完整数据表和全部 PDF 页面均已验收。状态为 `TECHNICAL_GATE_GREEN / PENDING_OWNER_ROLLOUT`；按用户指示，正式权限映射、物流启用、用户放量、服务重启和 merge/cutover 暂不执行。

## 最终后端全量（最后冻结版本）

- 工作目录：`apps/api`；退出码 `0`。
- 结果：`4369 collected / 4361 passed / 8 skipped / 0 failed / 0 errors / 139 warnings`。
- 耗时：pytest `1917.89s`（31:57）；JUnit `1917.838s`。
- JUnit：`apps/api/.pt-f4-0909.xml`，已独立核对完整计数；SHA-256 `916c35a839c486b31da304689d6e6f446db97aaf53b1e42a45104c447700d8a8`。
- 测试后独立比对 1104 个源/测试/模板/CSS/图像文件与冻结记录，全部 hash 一致；根 `.env` 也未变。
- 139 条警告为既有 Python 3.12 SQLite datetime adapter 弃用提示；8 项跳过逐项核对如下，没有本轮标准报表或周期报表必验项被跳过。

```powershell
E:\python3.12.8\python.exe -m pytest -x --tb=short -p no:cacheprovider --basetemp=.pf4 --junitxml=.pt-f4-0909.xml
```


## 修正与冻结证据

预算修正后的真实物流及销售月报已各成功完成一次生产五层链和四格式生成，Execution 分别
为 `19264.176ms / 30 nodes` 与 `15027.811ms / 45 nodes`，总预算均为 `120000ms`；
单查询仍为 `15000ms`。随后视觉复验发现业务正文展示内部 Claim、缺少时间列及 HTML
静默截断冻结表，跟踪为 `GR-20260909-REPORT-PRESENTATION`，已在同一 Delivery 边界修复。
中间产物已被最后冻结版本重新生成替代；最终产物通过后已启动全量。
修复定义见统一报表 ADR 的“标准报表业务展示”补记。

最终冻结记录：`apps/api/.pt-final2-source-freeze-0909.json`，1104 个 Python/模板/CSS/图像文件，
记录 hash `7d1c0188a73413279ee12dbb726b705a49d9bba39ee707b8df4800d5a70cd007`。
根 `.env` hash 仍为 `e24ed5b871156dff0091e5f9d86bb328e4f392cfdb37eae0b8d390595dc0ce94`。

## 中止的首轮修正后全量

- 运行：`pytest -x --tb=short -p no:cacheprovider --basetemp=.pf3 --junitxml=.pt-f3-0909.xml`。
- 状态：`ABORTED_AT_47_PERCENT`。停止前控制台点位记录约 2142 项通过、5 项跳过、0 个失败/错误标记；另有在途用例，不能当作完整计数。
- 原因：最终销售视觉在全量启动后发现币种说明未翻译，需要修正代码。全量启动时机过早，属执行顺序问题。
- Windows 进程未响应温和中断，最终仅终止对应 pytest 进程。没有生成 JUnit；`.pf3` 保留。退出码不用于判断用例失败。
- 最后版本在全部视觉完成后使用新的 `.pf4` 和 `.pt-f4-0909.xml` 完整重跑，结果见本记录顶部。

## 最终真实四格式（renderer 2.4.1）

- 销售：45 节点 / 15073.813ms，12 表 / 45 行 / 90 单元格，10 逻辑页 = 10 物理页；manifest `2b85adaea21276df8b31b6115a305c89ae1b9d9997c1e09f6a541c3b3b030ee4`。
- 物流：30 节点 / 18403.383ms，8 表 / 30 行 / 60 单元格，8 逻辑页 = 8 物理页；manifest `3a0cbb522352adfeb9dfdd29e44b133cad10bb0c627aeb1c1de6a6ab3a8f5da5`。
- 两个 manifest 与全部八个文件大小/SHA-256、共享 snapshot/render identity 已独立核对，所有冻结表完整；PDF 全页视觉无溢页、截断、空白或乱码，限制说明均中文展示。
- 逐文件 hash、重现命令和受控身份/临时库边界见 [销售验收](governed-standard-sales-real-2025-12-01/README.md)、[物流验收](governed-standard-logistics-real-2025-12-01/README.md)。

## 预算修正前后端全量（通过基线）

- 工作目录：`apps/api`
- 结果：`4342 passed, 8 skipped, 139 warnings`；退出码 `0`
- 用时：pytest `3155.58s`；JUnit `3155.524s`
- JUnit：`apps/api/.pt-f2-0909.xml`，已独立核对 `tests=4350 / failures=0 / errors=0 / skipped=8`
- 全量运行期间 Python 代码保持冻结；此前修复的物流 count/tonne 四格式用例本轮通过。
- 139 条后端警告为 Python 3.12 SQLite datetime adapter 弃用提示。
- Alembic 唯一 head 及默认数据库当前版本：`20260909_0042`。

本轮实际命令（在 `apps/api` 运行，`pyproject.toml` 自动附加 `-q`）：

```powershell
E:\python3.12.8\python.exe -m pytest -x --tb=short -p no:cacheprovider --basetemp=.pf2 --junitxml=.pt-f2-0909.xml
```

复跑时使用新的隔离 `--basetemp` 路径；不要覆盖正在运行的测试目录。

## 上一轮后端全量（历史结果，已被最终复验取代）

- 工作目录：`apps/api`
- 收集：`4350 collected`
- 结果：`4341 passed, 1 failed, 8 skipped, 139 warnings`
- 用时：`2461.13s`
- JUnit：`apps/api/.pt-f1-0909.xml`
- 唯一失败：`app/tests/test_governed_logistics_analysis.py::test_logistics_v4_presentation_and_all_exports_keep_count_and_tonne`；现已修复并完成下述聚焦复验

最终与上一轮的跳过项均为以下 8 个：

| 数量 | 分类 |
| ---: | --- |
| 2 | Windows symlink 权限 |
| 3 | P11 gate 占位 |
| 1 | slow nightly 120-month 用例 |
| 1 | 未安装 `pdfplumber` |
| 1 | RapidOCR 表头证据不足 |

## 其他门禁

- 最后 renderer 2.4.1 的完整 `tests/evaluation`：`145 passed, 31 skipped, 0 failed/errors in 89.70s`，JUnit `.pt-evaluation-final2fix-0909.xml`（176 tests，XML 89.598s）。已独立核对 XML；前一分页版 `.pt-evaluation-finalfix-0909.xml` 的 90.06s 与此前 90.45s 结果保留为历史基线。

- 历史 evaluation 基线：`145 passed, 31 skipped in 116.80s`，JUnit `.pt-evaluation-final-0909.xml`。31 项均为旧 phase/SSE gate，标准销售、周期报表及 Query Understanding 报表门禁没有跳过。
- 前端：`108 files / 551 tests passed`。
- 前端生产 build：通过。
- 前端 lint：`0 errors, 9 warnings`。
- `python -m ruff check app ../../conftest.py`：通过。
- 最后 `ruff format --check app ../../conftest.py`：`1101 files already formatted`。此前 135 个文件仅由 Ruff 格式化，逐文件 AST 比对未发现语义变更；历史记录位于 `apps/api/.pt-format-0909.json`。

## 历史首轮夹具修复的聚焦证据

- 修改范围仅为 `test_governed_logistics_analysis.py` 的测试夹具，改用生产 `merge_analysis_limitations`；count/tonne 四格式断言未删除或放宽。
- 完整 `test_governed_logistics_analysis.py` 与 `test_report_snapshot_v4_projection.py`：`8 passed in 95.61s`。
- 相关 Ruff：通过。
- 修复后的完整后端复验已通过，见上方最终全量结果；最终 merge/cutover 仍需 Owner 决策。

## 运行准备与验收边界

- 默认数据库已完成备份、演练和 `0037 → 0042` 升级，58 个原表内容及计数一致，`quick_check` 与启动 schema guard 通过。见 [本地迁移记录](2026-09-09-governed-reporting-local-migration.md)。
- 调度 worker 已完成 300 秒停止/恢复 smoke，持久化 run 没有重复生成；取消与核心证据失败均未投递。隔离数据库和替代 ports 的边界见 [smoke 记录](2026-09-09-report-schedule-worker-smoke.md)。
- 标准销售与周期报表本地开关为 `true`，物流为 `false`；API 尚未重启，正式 worker 未启动，真实账号权限未改变。
- LF 物流语义和精确 refs 已由 `DA-LF-2024-2025-2026-08-24` 批准，旧 EP 提案不构成本批 LF 验收的阻断。真实月报初次与一次同预算重试均触发 `TOOL_TIMEOUT`，没有输出产物；预算与 Delivery 修正后的最终真实验收已成功，见 [物流验收记录](governed-standard-logistics-real-2025-12-01/README.md)。
- 首次补验前，后端 1098 个源/测试文件 hash 与全量结束后的冻结记录完全一致。随后因真实超时修正了共享复合预算合成及相应回归测试，这些修正已由最终 `.pt-f4-0909.xml` 全量覆盖。完整分项结论见 [完成审计](2026-09-09-governed-reporting-completion-audit.md)。
