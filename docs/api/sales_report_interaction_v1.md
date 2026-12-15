# 销售报表交互增量 v1

依据：已批准 [ADR](../decisions/2026-10-19-sales-report-interaction-runtime-v1.md)。所属边界仍为 Query Routing → Execution → Evidence → Analysis → Delivery；前端只消费投影。

## 请求与期间

`ReportingPeriodRequestV2 / StandardReportRequestV2 / ReportRequestPlanV2` 为 additive 版本，保留 V1 类、载荷、hash 和旧消费者。V2 仅用于销售标准报告，并复用 `DeliverableSpec.response_mode=report_only|analysis_and_report`；不新增第二组交付模式。报告 profile 原 schema v1 的 revision 2 绑定本批语义。

期间包括 day/week/month/quarter/half_year/year/custom；模式 completed/current_to_date/rolling/exact；日或月趋势、previous_equivalent/year_over_year/none 比较。默认结束日排除今天；明确截至目前才使用有时区 `cutoff_at`，且必须等于原请求权威时间。源数据截止不替代统计期间。

`AnalyticsReportWindowV2` 绑定精确 PlanV2 引用。Execution 输入继续使用既有 `GovernedAnalyticsExecutionInputV2`，显式区分 V1/V2 sidecar，参数、窗口、SQL fingerprint、来源和授权闭包原样验证。JSON 读回区分 date 与 datetime；固定偏移只能在与声明 IANA 时区一致时规范化，错偏移拒绝。

网络入口的 `query-envelope.v3` 按[标准报表兼容修补](../decisions/2026-10-20-standard-report-network-v3-compatibility-proposal.md)原样绑定标准 sidecar 及各执行节点，包括完整 network context 的 hash。随后[普通分析兼容修复](../decisions/2026-10-20-inline-analytics-network-v3-compatibility.md)将同一 Execution 输入的 V3 接收扩展到 inline，并补齐精确 codec 和当前 StateV4；标准报告的窗口/参数/授权闭包校验保持不变。旧 V1 和 structured 输入不变，未知版本、QueryEnvelope V2 与 RoutePlan V2 执行输入仍拒绝。ad-hoc 的 V2 授权链不扩大。无新增字段、SSE 事件、配置开关或外发许可。

新 profile 复用现有三指标查询，主期与比较聚合各最多三个工具调用，趋势仅对销售额按真实日/月窗口查询。受原 64 节点预算约束；超过数据档案主期覆盖则明确不可用，不截取或换来源。比较超覆盖可只保留主期；不补造增长。

标准报表默认 `AnalysisBudget.max_claims` 与既有 `MAX_EXECUTION_CALLS=64` 对齐：工具要求标准窗口恰好一行，Evidence 要求每节点恰好一个 observation，因此每指标事实数不超过完整 DAG 节点数。原默认 24 无法容纳完整月报的 30/31 个日趋势加主期、比较期（32/33 条）。仅调整标准报表默认运行预算，调用方显式预算优先；2048 token、5000ms、128 比较单元格及完整事实核验保持不变。超限仍明确拒绝，不裁剪事实伪装完整，也不改变普通 inline 预算或冻结评测。

Evidence/Analysis 复用既有 envelope、充分性和版本化核验结果。仅明确的工具超时/执行不可用允许可选项降级；取消、策略、授权、hash、引用失败和未知错误不降为成功。币种及跨连接同一读取时点缺乏证明时保留明确限制。

## 渐进摘要与 SSE

`ChatRequest` 新增可选 `report_delivery_progress_version: "report-delivery-progress.v1"`，依赖 `execution_progress_version: "execution-task-progress.v2"`。不协商的新旧客户端均不收到新事件。

```text
start → route(flags.report_task=true) → task_progress*
      → report_summary? → task_progress* → 原最终 answer_view/完成事件
```

`report_summary` 的 schema_version 为 report-delivery-progress.v1，`view_model` 为现有 AnswerViewModelV2，只允许 pending 报告制品，下载操作全部禁用。请求身份一致、至多一次、不能晚于最终回答。只有已核验 Analysis、CitationCatalog 和当前 scope 检查通过后才发布。

同一个 V4 冻结结果驱动摘要和文件。仅报表模式不输出分析正文；渲染失败返回受控 failed 制品及原核验摘要，不销毁已完成分析。保存/授权/完整性失败不能冒用此降级。

事件合同同步位置：events.py、shared-types/events.ts、web/types/events.ts、sseParser.ts 和回归。HTTP 协商同步 schemas/chat.py、shared-types/chat.ts 与业务客户端。

## 任务 API

| 方法与端点 | 行为与授权 |
| --- | --- |
| GET `/api/reports/tasks?session_id=...` | `report.read`；只返回当前 actor 对应会话最近 8 条任务元数据 |
| GET `/api/reports/tasks/by-request/{request_id}` | `report.read` + 任务 owner；可恢复摘要前再次复核当前报告、来源和行列范围 |
| POST `/api/reports/tasks/by-request/{request_id}/cancel` | `report.read` + owner + 审计；取消原 token，不创建另一个任务 |
| POST `/api/reports/tasks/by-request/{request_id}/retry` | `report.export` + owner + 当前来源范围 + 审计；复用核验快照，仅重渲染；已完成则返回原受控入口 |
| GET `/api/reports/by-request/{request_id}` | 复用已有已完成报告恢复与当前权限校验 |

安全状态 `ReportInteractionStateV1`：schema_version、request_id、state、analysis_ready、updated_at、summary_view。state 为 running/rendering/ready/failed/cancelled/interrupted。actor/session/attempt 等服务端字段不出现在公共 DTO；其他 owner 的任务返回 404。列表无摘要正文。

任务记录使用现有 `report_jobs` JSON 空间，内部 schema report-interaction-task.v1，不包含摘要/原始数据，旧 export job 读取会排除此 schema。终态不可任意覆写，唯一例外是 failed+analysis_ready 在限次内进入下一次 rendering。

刷新/断开连接不取消已接受任务；主动 Stop 通知原任务。协作取消不能强杀已进入同步驱动的调用；检查点阻止后续执行与交付。完成后恢复现有受控报告入口，正常落盘的会话回答继续由原会话机制读取。

进程重启后丢失 live token 的运行任务标 interrupted，不能假称仍在执行。待渲染快照最多 8 份且受原 grant 有效期限制；过期/进程重启不能安全复用时 409 提示重新发起。一次渲染 45 秒，总尝试最多 3 次。前端恢复最多 120 次、间隔 1.5 秒，401/403 或身份变化立即停止读回并清除恢复投影。

## 配置与回退

`FF_V2_SALES_REPORT_INTERACTION_V1`：typed 默认 false；本机根 `.env=true`；`.env.example` 与 example YAML 为 false，local YAML 为 true。依赖标准受管报表、execution progress SSE、delivery view SSE 及其原控制面。`.env` 是运行源，YAML 只是审计镜像。

修改后须重启 API 使配置生效。设 false 并重启可回退 V1 期间/交付时序及禁用新任务端点；历史报告继续按当前权限读取。回退不会撤销现有 RBAC、数据规则或历史来源复核。模板视觉更新是既有能力的显示修正，不由此 flag 撤回；需要时回退对应模板版本。

销售模板版本 2.7.0，共享模板物流版本 1.1.0；旧落盘制品不重写。在线不显示整页封面，正式导出保留简化封面；暖白/雾蓝不改气泡和全站配色。Matplotlib 的全局绘图状态由同一进程锁保护，后台渲染并发不会混用不同冻结序列。

## 尚未承诺的能力

对已批准的标准报表，Supervisor 可向 `report` 子图传入 `{plan_hash, goal_id}`。入口验证原请求与方案绑定、grant 有效期与原目标依赖，沿既有执行方法生成数据和制品。子图转交原生 `report_summary`、`answer_view` 和终态，继续服从原客户端的事件订阅。仅带就绪报表的最终视图可产生 `artifact_ready` 专业执行回执。使用 `FF_V2_SUPERVISOR_REPORT_SPECIALIST_V1` 控制。

标准报表入口在期间选择前检查明确的专题或调查指令，如“重点看华东”和“解释销售下降的原因”。现有固定模板无法满足时，路由分别返回 `REPORT_FOCUS_BINDING_REQUIRED`、`REPORT_INVESTIGATION_REQUIRED`，结束本次制品生成。只要求提示异常的月报仍走标准流程。显式月份缺少年份时返回期间澄清；明确相对年份使用请求的本地日期解析。详见[工作方式决策](../decisions/2026-12-09-report-agent-work-modes.md)。

Supervisor 为已识别的标准出报及上述两种拒绝记录服务端 `report_work`，包含已封存的 `plan_hash` 和 `report-work-intent.v1`（`work_mode`、`delivery`）。恢复时校验已存记录；旧日志可以缺省该字段。这是路由结果的审计投影，权限仍由原有 grant 决定。此次落地的交付形态为 report；inline 自主调查见后续实施批次。

普通 inline 分析的受管期间泛化、客户/产品拆分、金额币种确认、跨 Oracle 连接共享 SCN、进程重启恢复运行任务不由本批伪装完成。主期不覆盖时不能因为生成了漂亮模板就宣称报表可用。技术门禁与登录后真实来源对账分别验收。
