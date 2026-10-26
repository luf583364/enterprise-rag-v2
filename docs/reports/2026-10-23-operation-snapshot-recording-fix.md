# 运行状态采集与快照修复验收

## 结果与实际生效环境

2026-10-23 完成本轮可观测性修复。负责人明确批准重启后，使用现有 `start-dev.ps1 -RestartApi -SkipMigrations -NoBrowser -LauncherMode` 重启共享 API。12:34 `/readyz` 返回 200；5100 进程由 12812 更换为 44812，5173 前端进程 28124 保留。未进行数据库迁移、提交或合并，其他会话未提交成果保留。

快照仍是**读取时汇总请求发生时的记录**，并不是浏览器根据回答猜测五层状态，也不是每次完成后另存一份快照。界面时间明确为“诊断汇总时间”。

## 根因和修复边界

不是单一“旧指标换名”问题：新 Goal、Fixed E0、兼容路径的 Span 未接入投影，Delivery 缺少汇总，版本长期为空，零耗时 Lineage 被当作路由耗时；返回拒绝/受限而不抛异常时，通用 Span 的 ok 不能表达业务结果。历史详情还受到最近 1000 条窗口限制。前端旧命中计数误把普通聊天视为异常，兼容视图按 8%/42% 分配耗时则没有事实依据。

现在沿原有五层和 ObservabilitySink 记录类型化终态，读取时兼容旧记录，按请求 ID 查找仍保留的日志；父子/并行 Span 的时间取实际区间并集。版本取请求当时冻结的 RuntimeSnapshot，Shadow 不冒充 Primary，handoff 不等于分析完成，服务端输出完成不等于浏览器接收完成。前端删除虚构的耗时分配，明确不适用、兼容记录、缺失与失败。

节点矩阵与完整规划：`docs/plans/2026-10-23-operation-observability-alignment.md`。原始核查：`docs/reports/2026-10-23-operation-snapshot-recording-audit.md`。没有新增第二条编排链、公开 API/SSE 字段或数据库结构。

## 真实运行证据

以下均经共享 API 正常认证读取，证据文件 `logs/operation-snapshot-fix-20261023/shared-runtime-result.json` 不包含测试回答正文或密钥。

| 请求 | 修复后可核对事实 |
| --- | --- |
| `f6818ad4-08d0-4cc3-a443-5e563104ee5a`（截图历史聊天） | 路由 8922 ms；执行/证据不适用；兼容回答生成 6391 ms；历史传输终态未采集，因此交付仍为兼容记录 |
| `e1e43a30-d0c8-4a0f-9aef-e4497643ea9b`（历史文档） | 路由 9641 ms、执行 3469 ms、分析 33483 ms；后四层已有旧记录得到展示，但不冒充整层验证成功 |
| `3412627b-4586-401d-97ad-89cfa24ab2ba`（历史文档） | 路由 10157 ms、执行 125 ms、分析 39733 ms；已有旧记录得到展示 |
| `6757673b-0eb3-46dc-aef0-c3adb7fd1255`（共享服务新公开测试） | 路由 8953 ms、执行/证据不适用、兼容回答生成 3781 ms、服务端交付完成；配置/能力注册表/数据配置/来源绑定版本均已记录 |

新测试仅询问植物为何需要阳光，未访问业务数据。隔离验证另执行过一次相同公开测试；本轮共两次真实模型请求，可能产生少量 API 费用。共享系统保留一条标题为“快照采集验收（公开合成问题）”的验收会话。

真实浏览器连接 5173 页面与 5100 API，检查新请求和历史请求，1440/1680/1920 三种桌面宽度无快照横向溢出、无 pageerror。截图：

- `logs/operation-snapshot-fix-20261023/shared-new-request-snapshot.png`
- `logs/operation-snapshot-fix-20261023/shared-historical-request-snapshot.png`
- 浏览器断言记录：`logs/operation-snapshot-fix-20261023/shared-browser-result.json`

## 测试与限制

- 后端三组报告 183 + 114 + 102 次执行全部通过，去重为 332 个用例。涵盖真实宏节点、相邻层替身、Goal 各分支、主链与被动 Shadow、关闭采集、返回失败/拒绝、异常、取消、历史读取、1000 条截断、嵌套/并行计时、恶意属性、权限与导出白名单，以及受影响的冻结回归。
- 前端 5 个定向测试文件、18 个用例通过；`vue-tsc -b` 与 Vite 生产构建通过；定向 `git diff --check` 通过。
- JUnit：`final.xml`、`boundaries.xml`、`final-edge.xml`，均在 `logs/operation-snapshot-fix-20261023/`。
- 未跑全仓库测试，也未逐个真实调用全部业务数据库、知识库、报表与 Office 模型路径；这些路径的类型化边界由定向测试覆盖，不能替代所有业务验收。
- 历史未记录的版本、声明/证据计数、传输结果不能恢复。当前 Envelope 未提供的 policy/index 版本保持空，不拿当前配置补历史。普通聊天没有业务数据库审计时依然显示未记录；这不等于五层执行丢失。
- 当前五层普通聊天走兼容回答生成，故分析显示“兼容记录”，整体仍可能“部分数据”；没有把兼容模型回答冒充经证据验证的分析结果。
- 指标采用已有白名单；重复批次取最大观测值，不声称为请求级精确累计。失败重试保守保留失败事实。

## 实际文件范围

后端新增：

- `apps/api/app/application/operation_span_projection.py`
- `apps/api/app/domain/observability/operation_result_projection.py`
- `apps/api/app/tests/test_operation_recording_alignment.py`

后端修改（下列目录均为 `apps/api/app/`）：

- `domain/observability/sink.py`、`infrastructure/observability/jsonl_sink.py`
- `application/operation_snapshot_service.py`、`application/chat_service.py`、`application/query_log_stream.py`、`application/current_five_layer_runtime.py`
- `application/plan_executor.py`、`application/evidence_assembler.py`、`application/goal_business_evidence.py`、`application/goal_evidence_status.py`
- `application/goal_document_analysis.py`、`application/goal_delivery_projection.py`、`application/goal_composite_delivery_projection.py`
- `application/analysis_shadow_runner.py`、`application/delivery_shadow_v1.py`
- `domain/evidence/goal_catalog.py`
- `domain/agent_run/goal_business_analysis.py`、`domain/agent_run/goal_catalog_analysis.py`、`domain/agent_run/goal_business_delivery.py`、`domain/agent_run/goal_catalog_delivery.py`

前端新增：`apps/web/src/modules/console/components/operations/requestDiagnostics.ts` 与同名 `.test.ts`。

前端修改：`apps/web/src/types/observability.ts`；`apps/web/src/modules/console/components/operations/` 下的 `OperationSnapshotPanel.vue`、`OperationStageRail.vue`；`apps/web/src/modules/console/pages/` 下的 `TracesPage.vue`、`TracesPage.test.ts`、`TracesPage.accounts.test.ts`。保留同文件中其他会话已有的布局和账号队列修改。

文档：本报告、原始审查报告、节点规划；更新 `docs/api/operation_snapshot_v1.md` 和 `docs/architecture/system_operating_guide.md`。日志目录包含隔离/共享运行验证脚本、隔离数据库备份、截图和结果，不属于生产模块。

## 开关与回退

沿用 `FF_V2_OBSERVABILITY=true`、`FF_V2_UI=true`，没有新增或调整开关。前者控制采集，后者控制管理读取；管理权限和强制审计边界不变。共享 API 已重启加载 Python 修复；前端由现有 Vite 加载。

回退应仅逆向本轮补丁，再重启 API；不能直接覆盖当前脏工作区文件。关闭采集会停止新增观察记录，不会修复或恢复历史缺失，也不能用来绕过强制审计。无需删除新日志或回退数据库结构。

## 协作验收

已解决的实际问题：历史已有记录无法投影、新执行缺少阶段终态/版本、诊断页误报与估算计时。负责人最初“新旧指标更换”假设部分成立，但不足以解释全部缺口；目前尚未确认负责人能独立区分不适用、兼容记录和未记录。仍需 AI 辅助的是某一实际业务请求的跨层归因；下一步可由负责人选择一条知识问答，对照请求 ID、来源 Span 和五层状态说明何处成功、何处受限，不必为凑齐绿色状态制造数据。
