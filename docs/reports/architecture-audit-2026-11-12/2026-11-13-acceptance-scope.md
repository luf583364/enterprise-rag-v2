# 验收口径

负责人已确认本轮仅验收 A 单机 Electron。Office 暂停开发与验收，现有运行配置保留。B 多用户 Web 正式验收延期，既有隔离记录留档。

|维度|本轮证据适用范围|签收条件或缺项|
|---|---|---|
|部署|A 单机 Electron，单个已登录桌面会话，前后端回环监听，本机 SQLite|目标 SQLite `delete` 模式已经取证，签收口径待负责人确认|
|负载|A 的试检索为单次串行请求，页面观察到 9 个文件、2748 个切片|典型和上限文档量、任务量及任务分布待确认。单个桌面会话内并行任务的数量待确认|
|数据|写作样例为合成文本。试检索访问已有本地授权测试库，响应原文保存在本地验收证据目录|实际数据敏感级别、允许外发范围、证据保留期限及逐文档独立 ACL 需求待确认|
|阈值|保留 A 单次观测耗时|p95、p99、允许错误率、任务成功率、恢复时间的签收阈值待确认。性能与可用性签收需代表性样本|
|功能|本轮覆盖普通对话、知识问答、试检索、知识入库与发布回滚。Office 暂缓|报告、附件和通用导出是否单独纳入最终签收待确认。权限、数据隔离、审计是适用批次的必过项|

**必须通过的候选条件**

|项目|通过口径|当前结果|
|---|---|---|
|Gate 0|同一运行实例具有可核验的加载字节、有效配置、数据与模型绑定版本，能够和请求关联|A 的 21:29 维护窗口 PID `8076` 的运行身份、数据库、前端及无模型规则路由同请求 span 已对齐。请求 ID `7849781a-930b-43a7-a2f9-088efd7d5220`。[21:29 窗口回执](../../../.tmp/verification/system-repair-20261113/target-maintenance-20261113-190352/next-window-observer-audit-2db4477b/completion.json) · 当前 PID `40452` 同构建，目标库和健康契约已复核，额外规则探针经负责人批准跳过。[进程对照](../../../.tmp/verification/system-repair-20261113/target-maintenance-20261113-190352/runtime-40452-comparison.json)|
|试检索|同一页面提交的请求版本与返回一致，审计同 ID 且记录已固定发布，最终展示逐条匹配返回内容|PID `8076` 的本地词法请求 `14cdf312f4a44e27b952be3b9249da54` 已核对 HTTP、发布、索引、审计和 8 条 DOM 结果。目标混合待获批外发。 [词法取证](../../../.tmp/verification/system-repair-20261113/target-maintenance-20261113-190352/next-window-observer-audit-2db4477b/lexical-8076/resume-lexical-result.json)|
|普通对话与知识问答|同一请求在 HTTP、原始 SSE、服务端日志和最终 DOM 闭合。知识问答引用能定位到具体发布、文档和原文，刷新后保持一致|早期目标实例已采集普通写作。与现行构建共同启动文件一致的隔离 Electron 已核对问答、同请求 span、原文及断流后刷新。目标知识问答待执行。[隔离问答](../../../.tmp/verification/run-qa-21079580/result.json) · [与现行构建文件对照](../../../.tmp/verification/run-qa-21079580/current-target-file-comparison.json)|
|SSE 慢流|目标入口静默至少 15 秒，浏览器单独收到注释心跳，随后收到 `done` 并到达终态|A 的 Electron parser 已实测。15.209 秒记录来自隔离环境，A 目标服务端慢流待验。[隔离慢流](../../../.tmp/verification/system-repair-20261113/sse/after-slow-stream.json)|
|权限|测试账号 A 无权读取测试账号 B 的对象，撤权后的交付、下载及历史引用按当前权限判断。拒绝有原始响应和审计|当前目标 PID `40452` 已加载此前验证的逐帧授权及拒绝审计持久化修复。隔离 Electron 在与目标同迁移版本 `20261107_0061` 的合成库复跑双账号七组及 MCP，均关联同请求审计。会话到期已另行验证。目标最小复验仍缺获准窗口和测试夹具。 [当前隔离 Electron 矩阵](../../../.tmp/verification/run-g2-3b2d2581/matrix.json) · [拒绝审计补投](../../../.tmp/verification/run-g2-630b0ff6/authorization-audit-outage.json)|
|入库与发布|按真实发布 ID 核对成功、索引失败、CAS 与回滚|隔离发布、索引失败保留旧版本、CAS、切换后历史引用、回滚和下架后检索已验证。50 条原始响应、6 条预览审计及 4 条激活 outbox 已重新对账。目标入库发布仍需专用合成 KB 和对应窗口。[隔离发布](../../../.tmp/verification/run-r3-627405a2/result.json) · [原始证据对账](../../../.tmp/verification/system-repair-20261113/target-maintenance-20261113-190352/r3-04-retained-evidence-check.json)|

|单机可靠性口径|已观察到的行为|待确认的签收条件|
|---|---|---|
|SQLite|目标 `journal_mode=delete`。与当前 Build ID 核对模块哈希后，在合成库实测 `busy_timeout=5000`，第二写入等待 5625 ms 后返回 `SQLITE_BUSY`，释放锁后可写。从已有在线备份开始复制，到隔离健康接口可用 82.703 秒，到验证监听和库绑定 83.031 秒。[写锁实测](../../../.tmp/verification/a-sqlite-e05ce9eb/result.json) · [备份恢复计时](../../../.tmp/verification/system-repair-20261113/target-maintenance-20261113-190352/sqlite-timed-restore-65a10b61/result.json)|负责人确认是否接受单机 `delete` 模式与写入等待，并确认典型负载与恢复时间。单次隔离计时的范围从备份可用开始。|
|Office（暂缓）|隔离中断任务重启后为 `failed/skill_worker_interrupted`。旧幂等键返回原任务，新键可主动重试。[历史运行回执](../../../.tmp/verification/off-142057e7/result.json)|恢复验收时再确认中断语义及正式 Agent 的同 run 证据。|
|审计 outbox|隔离实例的审计文件不可写时，两条同请求 HTTP 和 SSE 拒绝审计留在 SQLite。重启后，首个 HTTP 请求前均已补投。落盘与 SQLite 确认之间崩溃时，同一事件会重复一条。当前 `trace_export` 未接线，失败记录保持 pending，无死信队列。[同请求启动补投](../../../.tmp/verification/run-g2-630b0ff6/authorization-audit-outage.json) · [崩溃补投](../../../.tmp/verification/run-outbox-eb3d18a9/result.json) · [导出积压](../../../.tmp/verification/run-outbox-852c0066/result.json)|负责人确认重复的处置和导出范围。权限、审计与数据隔离仍按 G2 实测验收。|
|Oracle|当前生效配置中的 `sales_db`、`express_db` 均启用，应用层只读，配置所需连接字段齐全。启用状态和只读声明来自配置对照，数据库账号权限尚未验证。[当前目标配置](../../../.tmp/verification/system-repair-20261113/target-maintenance-20261113-190352/next-window-observer-audit-2db4477b/g4-target-readiness.json)|如业务查询纳入批次签收，由 DBA 提供两槽位实际账号的有效权限及批准对象上的写入、DDL 拒绝回执。|
|MCP|隔离环境已核对专用只读 Key 的范围、轮换、撤销和审计。留存的 PID `8076` 生效配置中，只读目录和文档操作开关均开启，缺独立只读 Key。[目标配置复验](../../../.tmp/verification/system-repair-20261113/target-maintenance-20261113-190352/next-window-observer-audit-2db4477b/g4-target-readiness.json) · [隔离轮换和撤销](../../../.tmp/verification/run-ops-611e4f9d/result.json)|目标复验需获准配置独立只读 Key，使用合成对象核对目录与下载权限及同请求审计。|

权限、数据隔离和审计必须通过。其余适用项的正式排除、性能阈值和 A 的最终签收由负责人确认。当前 Gate、运行身份及修前和修后证据见[验收取证包 v2](2026-11-13-acceptance-architecture-evidence-v2.md)。

## 单机签收待办

|Gate|尚欠的目标实证|所需输入|
|---|---|---|
|G1|同一次 Electron 请求记录至少 15 秒静默、原始注释心跳与 `done`、同请求 span 和页面终态|本机测试绑定及可执行的回退窗口。现有预检显示绑定发布和回退涉及外部探测，当前候选已在隔离 Electron 复验 15.058 秒服务端心跳。[隔离证据](../../../.tmp/verification/run-g2-c46f27ef/candidate-sse-binding.json) · [当前模型和回退预检](../../../.tmp/verification/system-repair-20261113/target-maintenance-20261113-190352/a-g1-rollback-preflight-8517cbcb/result.json)|
|G2|执行目标最小权限集，逐项附 HTTP 响应、原始 SSE 与同请求审计|本次修复已加载，目标权限复验仍需两组获准测试账号、合成 KB/文档、run/产物、旧发布引用、可撤销授权、过期会话及操作窗口。隔离 HTTP 已逐项核对会话到期、主动退出、规则撤权、附件版本变化。 [主动退出取证](../../../.tmp/verification/run-g2-0eb4e97f/logout-authorization-reconciliation.json) · [规则及附件对照](../../../.tmp/verification/run-g2-39aad6a1/observer-sources-comparison.json) · [当前隔离撤权证据](../../../.tmp/verification/run-g2-9768e3d8/observer-browser-audit.json)|
|G3|在目标构建对齐知识问答引用和混合试检索的同请求记录，核对发布、失败、CAS 与回退|问答需要确认测试数据范围和模型接收方。混合已核对固定索引与智谱接收方，待一次独立批准。发布需要独立合成 KB 及窗口。[混合申请的数据范围](../../../.tmp/verification/system-repair-20261113/target-maintenance-20261113-190352/next-window-conversation-permissions-f4440850/lexical-34664/hybrid-approval-scope.json)|
|G4|核对单机 SQLite 约束、实际 MCP Key 范围、业务库最小权限和审计处置|确认 `delete` 与写入等待、逐文档独立授权需求（现行绑定支持单文档预验，四文档绑定曾返回 503）、审计重复处置和导出范围。若业务查询在签收范围内，需 DBA 回执。MCP 目标复验需独立只读 Key。已迁移合成备份通过原文、索引、私有引用、ChangeJob 和查询烟测。迁移夹具含一条可重开的表格事实，发布事件逐行对照来自另一份未迁移合成备份。生产备份集合、实际 24 小时 RPO 和 4 小时 RTO 仍待验证。 [已迁移合成备份](../../../.tmp/verification/kb-restore-78ed54a2/recovery-reconciliation.json) · [迁移及控制面恢复](../../../.tmp/verification/backend-gate-c10e6c1f/pytest.xml) · [旧备份发布事件行对照](../../../.tmp/verification/kb-restore-a7bb9db5/release-history-row-comparison.json) · [知识库恢复口径](../../runbooks/knowledge_base_backup_recovery_v1.md#1-恢复目标与边界)|
|G5|负责人签收适用门禁及正式限制|确定容量、延迟、错误率、恢复时间和附件、报告、导出的签收范围。Office 开发与验收暂停，B 正式验收延期。|
