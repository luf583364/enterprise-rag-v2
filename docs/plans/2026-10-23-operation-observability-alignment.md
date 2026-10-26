# 运行状态与诊断快照对齐

负责人授权：整体审查系统运行逻辑，规划关键采集点，对齐新旧指标，打通快照；允许调整前端。沿现有五层链修复可观测性，不改变路由、授权、证据规则和数据执行语义。

## 实际链路与关键节点

| 边界 | 当前实现/事实来源 | 应记录的最小事实 | 修复策略 |
| --- | --- | --- | --- |
| HTTP/SSE 请求与终止 | `api/chat.py` → `QueryLogStream` | 请求 ID、开始/终止、总耗时、异常/中断、输出是否完成 | 复用统一采集器，终态输出不能被误当成五层全部成功 |
| 身份/会话/版本绑定 | QueryEnvelope、RuntimeSnapshotProvider、Lineage | 绑定时的安全版本标识 | 保存当时版本到 Span；不查询当前配置回填历史 |
| 路由 | RoutePlanService、GoalRoutingService、Fixed E0 | 真实操作耗时、澄清/拒绝、目标数量 | 路由耗时使用实际操作记录；Lineage 用于血缘，不把零耗时事件当整层计时 |
| 执行 | CurrentOrchestrationRuntime、PlanExecutor、五层宏节点 | 执行结果、失败/超时/取消、工具和轮次计数 | 复用类型化 Execution 记录，补 Goal 批次边界 |
| 证据 | EvidenceAssembler、Goal governance、ExecutionEvidence | 准入/充足性、证据数量、冲突/限制 | 捕获业务返回的受限/拒绝状态，不仅检查是否抛异常 |
| 分析 | GoalDocumentAnalysis、主链 Analysis、Fixed E0 | verified/partial/refused/failed、声明计数 | 明确结果语义；handoff 仅代表移交，不能证明分析完成 |
| 交付 | GoalDeliveryProjection、五层 Delivery、QueryLogStream | ready/partial/refused/failed、章节/区块/引用数量、传输终止 | 区分已验证交付与兼容文本输出；Shadow 不冒充 Primary |
| 普通聊天兼容路径 | `_generate_reply`、`chat.route`、`chat.answer` | 不检索证明、回答生成状态/耗时 | 不制造证据或验证声明；兼容状态明确展示 |
| 业务数据库 | DbService Audit、工具 Span | 审计允许/拒绝/失败、实际执行 | 原审计继续为权威；缺少审计不展示为“零次且正常” |
| 管理、知识入库、后台任务 | 各自任务/ChangeJob/审计存储 | 各自状态，不强行拼成一次聊天五层快照 | 本次不把没有 request_id 的后台作业冒充对话阶段 |

## 当前系统性缺口

- 快照只接入部分 ExecutionEvidence 和 Lineage 名称；Goal/Fixed E0/兼容分支已有记录未投影。
- Delivery 没有汇总入口；版本投影长期为空；`analysis.handoff` 被错误当成分析完成。
- 结果返回拒绝/受限时通用 Span 仍可能为 ok；需要保留类型化结果状态。
- 详情锚点和审计先取最近 1000 条再过滤，会让仍落盘的历史请求失联。
- 相同层的父子耗时不能累加；重试/并行阶段也不能按嵌套 Span 计算总耗时。
- 异常筛选使用旧检索命中计数，误把普通聊天的“不需要检索”当作异常。
- `generated_at` 是诊断汇总时间；历史缺失不等于请求未执行。

## 实施批次与验收

1. 修复历史读投影与按 ID 读取：三条已核查真实请求的日志作为证据，不复制正文入测试。
2. 补现有采集边界：复用 ObservabilitySink/observation_scope，使用已有 OperationStageV1 状态和白名单指标，不建第二条编排链、不改变 SSE。
3. 前端明确来源、兼容/不适用/缺失原因、汇总时间，并纠正检索异常筛选；保留其他会话已改样式。
4. 单测覆盖成功、业务返回失败、异常、取消、关闭采集、历史记录、恶意属性、重试/重叠计时；定向 API/前端回归、类型检查、构建；实际历史数据与修复后读取交叉验证。

初版沿用 `FF_V2_OBSERVABILITY` 控制日志采集，`FF_V2_UI` 控制管理读取，采集异常不改变业务结果。
负责人随后明确批准强制记录失败关闭，2026-10-24 增量以
[`强制对话记录 V1`](../decisions/2026-10-23-required-conversation-recording-v1.md) 为准：
新增默认关闭的 `FF_V2_OPERATION_RECORDING_REQUIRED_V1`，本地开启，记录失败停止请求。
原有强制审计保持；无需数据库迁移，关闭新增开关恢复原有尽力记录行为，不删除日志。

现有未提交修改已保留；相关文件修前字节存于 `logs/operation-snapshot-fix-20261023/baseline/`。不 reset/stash，不提交其他会话成果。

进度：审查、节点规划、采集/投影修复、定向回归与实际运行验收完成。负责人批准后，2026-10-23 12:34 重启共享 API；5100 已加载修复，5173 前端原进程保留。真实历史三条、新公开合成问题一条及真实浏览器均已复核。完整证据与范围见 `docs/reports/2026-10-23-operation-snapshot-recording-fix.md`。未对未采集的历史事实进行回填，也未宣称全部业务路径完成真实数据验收。
