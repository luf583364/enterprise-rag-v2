# 对话强制记录与产物追溯验收

负责人批准：每次已接受对话需要可查的状态和产物引用；记录无法落盘时停止请求并明确报错。本次不新增中间结果正文采集。

## 根因与修改

此前 QueryLog 只在结束时尽力写入，部分观测异常被吞掉；操作 Span 不等于整层业务终态。结果复用还可能绕过统一记录入口。已有产物引用字段在部分结果投影/聚合中丢失。这是采集与读投影的系统性缺口，并非单纯替换了旧指标名称。

复用既有采集器与 JSONL：

1. 对话运行前保存请求登记；每个被观测步骤先保存开始，再保存终态；工具每次尝试独立留痕。
2. 请求终态保存后才发送 Done；流式故障明确 ErrorEvent，缓冲请求返回 HTTP 503。下层吞掉异常也不能绕过请求局部失败标记。
3. 取消/中断保留对应原因；硬退出未闭合的登记显示“终态待确认”，不猜为仍在运行或成功。
4. 查询和步骤开始/结束记录在读取时去重，待完成请求不计入成功率与耗时指标；按请求读取不受最近全局 1000 条限制。
5. 保留五层既有输入输出 ID/hash、调用 ID、节点、版本、安全原因码与数量指标；没有正文存储的 hash 只作为身份比对线索。
6. 诊断页新增按需展开的“中间步骤记录”，阶段详情展示产物引用；权限使用既有管理员接口，导出仍只含快照白名单。
7. 磁盘尾行写入中断时保留此前完整记录的可读性并拒绝继续追加，不自动清理日志。

## 验证证据

- 定向后端三批 184 / 140 / 21 项全部通过；按 classname/name 去重为 **255 个不同用例**。包括入口失败不执行、阶段失败被吞仍阻断、最终写入失败不发 Done、fsync 失败、截断 UTF-8 尾行、工具前置登记/失败、流式与非流式、附件复用、关闭回退、审计与元数据安全。
- `tests/evaluation/test_execution_evidence_frozen_eval.py` 与 `test_route_plan_frozen_eval.py`：**18 passed**；冻结文件未改动。
- 前端定向测试 **15 passed**；`vue-tsc -b`、Vite production build 通过。
- 隔离 SQLite 副本 + 独立 API 5519，正常账号登录，一个公开合成问题调用真实模型。请求 `adb68607-028b-4093-b802-c21487b7a11e` 读取到 **24 条去重步骤**。路由/普通回答生成/服务器输出有明确成功记录；未执行检索的执行与证据层明确不适用。
- 真实浏览器核对新请求、三个历史请求中的一个页面和中间步骤展开；1440/1680/1920 宽度无快照横向溢出、无 pageerror。历史缺失仍原样展示，未制造历史终态。
- 原始验收元数据和截图：`logs/required-recording-20261024/`。pytest XML：`logs/required-recording-pytest-05.xml`、`-06.xml`、`-07.xml`，冻结回归 `logs/required-recording-eval-01.xml`。

## 本次涉及文件

这些文件与前序观测修复或其他会话可能共享未提交修改，本报告不是整份工作树 diff 的归属声明。

- 入口/采集：`apps/api/app/api/chat.py`、`api/observability.py`、`application/query_log_stream.py`、`domain/observability/sink.py`、`infrastructure/observability/jsonl_sink.py`、`infrastructure/observability/factory.py`。
- 阶段/产物：`application/chat_service.py`、`application/plan_executor.py`、`application/current_five_layer_runtime.py`、`application/operation_span_projection.py`、`application/operation_snapshot_service.py`、`application/overview_service.py`、`domain/observability/operation_result_projection.py`（均在 `apps/api/app/`）。
- 配置：`apps/api/app/core/config.py`、根 `.env`（本地不提交）、`.env.example`、`apps/api/config/application.local.yaml` 与 `application.example.yaml`。
- 前端：`apps/web/src/modules/console/components/operations/OperationSteps.vue`（新增）、`OperationStageRail.vue`、`OperationSnapshotPanel.vue`、`apps/web/src/modules/console/pages/TracesPage.vue`。
- 测试：`apps/api/app/tests/test_required_conversation_recording.py`（新增）、`test_query_log_stream.py`。
- 文档：强制记录 ADR（新增）、本报告（新增）、`docs/api/operation_snapshot_v1.md`、`docs/architecture/system_operating_guide.md`、既有状态采集计划。

## 配置、生效与回退

`FF_V2_OPERATION_RECORDING_REQUIRED_V1=true`，依赖 `FF_V2_OBSERVABILITY=true`；代码/示例安全默认 false，local/example YAML 镜像齐全。强制模式下关闭 Observability 会拒绝对话，不能隐式降级。关闭强制记录开关并重启 API 恢复原有尽力记录，日志不删除。沿用现有保留期，默认 30 天，未承诺永久保存。

2026-10-24 20:41 检查原共享端口均未监听后，使用现有 `start-dev.ps1 -SkipMigrations -NoBrowser -LauncherMode` 启动本地服务；5100 readyz 和 5173 login 均成功。未执行数据库迁移，未停止其他进程，未提交/合并或清理其他会话文件。

共享 API 正常登录并发送一个公开合成问题，请求 `9ebf9849-126b-491d-ab08-23c7d2e27c9d`：实际 `logs/query_log/queries.jsonl` 有同 ID 的登记和终态两条，读取去重为一条；步骤接口返回 24 条。共享 5173 页面通过三种桌面宽度检查、阶段选择及中间步骤展开，无 pageerror。证据 `shared-runtime-result.json`、`shared-browser-result.json`；实际截图 `shared-new-request-snapshot.png`。本次隔离与共享各发送一次公开合成模型请求，未查企业业务数据。

## 限制与理解交接

真实模型验收覆盖普通聊天；其他五层/工具成功、失败、超时等路径主要由隔离替身测试验证，不等于所有业务数据与 Office 路径都已完成在线验收。没有运行全仓 pytest/vitest。没有新增正文调阅、永久日志、存储修复后台任务或第二套追踪系统。

磁盘永久不可写时无法把该故障本身可靠写回同一磁盘；已有登记与客户端错误是剩余线索。已流式发出的文字无法撤回，先前完成的外部操作也不会自动回滚。旧日志中从未记录的结果不能恢复。

负责人已明确选择故障停止策略；尚未确认能独立判断所有层的结果。下一步可用一条新请求核对“登记 → 步骤 → 终态”，区分“工具调用完成”和“整层结果成功”。
