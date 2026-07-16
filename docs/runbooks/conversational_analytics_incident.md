# 对话式分析故障与数据争议处理手册

## 适用范围

本手册只覆盖第一阶段的受治理描述性分析、范围内明细、报告快照和导出。它不覆盖因果分析、预测分析或生产 Oracle 实时绑定。

## 首要证据

处理任何问题前，先向用户收集响应中的 `trace_id`，并记录页面显示的：

- `plan_id`、时间范围、指标与维度；
- `source_profile`、`source_version`、`data_as_of`；
- 报告场景下的 `report_id`、`content_hash`、`template_version` 与 `metric_versions`；
- 请求结果、明细页和导出文件中的具体不一致单元格。

不得仅凭用户原始问题重新查询后比较，因为数据源可能已经刷新。争议复核必须优先读取原快照。

## 数据不准确或页面与导出不一致

1. 通过 `report_id` 读取 `/api/reports/{report_id}`。
2. 校验 `content_hash`；导出服务也会在每次导出和下载前自动校验。
3. 对照 `plans_snapshot`、`source_query_ids`、`source_snapshot` 和 `metric_versions`。
4. 页面事实应与 `metrics_snapshot/charts_snapshot/tables_snapshot` 一致；明细应与 `detail_projection` 一致。
5. 若 hash 不一致，停止分发文件，保留快照和审计记录，不得覆盖旧快照。
6. 若 hash 一致但业务口径有争议，标记为“业主口径待确认”，不得修改历史快照；确认后发布新口径版本并生成新报告版本。

## 慢查询或预算拒绝

结构化拒绝码包括：

- `time_range_too_large`：缩小到单年或季度，减少对比期间；
- `result_rows_too_large`：缩小到季度/月、增加批准筛选或减少 Top N；
- `database_timeout`：缩小范围或减少 Top N；
- `source_concurrency_exceeded`：稍后重试，不得绕开并发限制直连源库。

检查审计中的耗时、命中行数、来源版本和拒绝原因。禁止通过提高无限制超时、移除行数上限或改用任意 SQL 来临时绕过。

## 数据源不可用或陈旧

1. 核实本次响应的 `source_profile`。`validation_snapshot` 是只读验证快照，不代表 Oracle 实时直连。
2. 检查 SQLite 文件是否存在、只读连接是否可用、来源版本是否与预期一致。
3. 来源不可用时返回 `source_unavailable`，不把无连接伪装成“0 数据”。
4. 第一阶段不自动用旧快照冒充实时结果；用户只能查看已明确标注截止时间的历史报告快照。

## 导出失败

- `snapshot_hash_mismatch` / `artifact_hash_mismatch`：拒绝下载，保留审计，重新生成新版本，不修改旧快照。
- `export_limit_exceeded`：提示缩小范围；不得静默截断。
- `format_not_supported`：PDF 当前后置；使用 Markdown、HTML、CSV 或 XLSX。
- 文件不存在：核对 artifact 记录和导出目录边界，不接受客户端传入任意文件路径。

## 权限拒绝

明细句柄绑定创建时的角色；跨角色访问返回 403 并审计。导出角色必须与报告快照角色一致。不得依据客户端请求体中的角色扩大权限。若权限配置错误，修正角色映射后重新执行，不修改旧快照。

## 最小监控指标

按来源版本和结果码聚合，不以原始问题文本作为标签：

- 分析请求数、成功率、澄清率、拒绝率、失败率；
- API 与数据库查询 p50/p95；
- 命中行数、明细第一页耗时；
- 四类预算拒绝次数；
- 导出成功率、hash 拒绝、权限拒绝、文件大小与行数；
- 数据源最近成功时间和当前来源版本。

初始本地目标：聚合/趋势 API 与明细第一页 p95 小于 2 秒。生产阈值必须在首个客户环境压测后由业主与 DBA 共同确认。

## 升级与停止条件

出现以下任一情况立即停止发布或导出：hash 不一致、未经确认的生产指标口径、行级权限可能绕过、来源版本无法追溯、确定性事实与冻结真值不一致。记录 trace、复现步骤和已尝试操作，再交由业主决定是否继续。
