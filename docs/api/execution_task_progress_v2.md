# 聊天执行进度 V2

状态：2026-09-08 已实现并通过定向检查。适用于现有知识问答 fixed-E0、附件全文分析和附件定向检索入口。此合同只传输进度事实，不增加动态规划、数据权限或证据。原 `TaskProgressViewV1` 保持不变。

2026-10-16 接线修复：现有 Goal 执行／交付分支同样接入此观察器。Execution 与后续 Evidence／Analysis／Delivery 操作共用同一个请求局部观察器，保留 run、节点、revision 与递增 sequence；跨线程阶段通过事件循环安全唤醒。既有开关和客户端协商条件不变，没有新增字段、事件版本或规划链。路由完成前的等待不能伪装成工具执行进度。

## 协商与事件顺序

聊天请求新增可选字段 `execution_progress_version`，唯一支持值为 `execution-task-progress.v2`，默认省略/null。只有客户端声明该版本且 `FF_V2_EXECUTION_PROGRESS_SSE_V1=true` 时，上述入口才发送 `task_progress`。未协商或开关关闭时保留原事件；新前端也能消费没有进度事件的旧服务端。

进度帧使用现有 SSE 信封：`event: task_progress`，JSON 为 `{"type":"task_progress","progress":{...}}`。不增加独立端点。一次请求只发一个 `start`；进度位于 `start` 之后、`error`/`done` 之前，可以早于 `context`/`route`。进度的规划阶段表示既有正式路由后的执行准备，不能解释为正在调用模型 Planner。

现有 `context`、`route`、`retrieval`、引用、答案和 `done` 的含义保持不变。Delivery 消费者接受结果后才封闭成功/局限/拒绝进度；现有外层传输仍负责发出 `answer_view` 并结束消息。没有 `done` 的断流仍按既有规则标记中断；进度 `completed` 不代替传输完成信号。失败进度不带原始异常文本，原安全错误投影继续负责说明。

## 数据结构

权威实现：`apps/api/app/domain/agent_run/task_progress_v2.py`；共享传输类型：`packages/shared-types/src/events.ts`；请求字段：后端 `schemas/chat.py` 与共享 `src/chat.ts`。

| 字段 | 类型/约束 | 含义 |
| --- | --- | --- |
| `schema_version` | 固定字符串 `execution-task-progress.v2` | 进度版本 |
| `request_id` | 正式 `ContractId` | 当前请求身份 |
| `agent_run_id` | `ContractId` 或 null | 计划通过执行校验后绑定原运行身份 |
| `sequence` | 整数 ≥ 1 | 请求内严格递增的快照序号，可跳号 |
| `plan_revision` | 整数 ≥ 0 | 0 表示尚未绑定计划；之后使用真实计划修订号 |
| `phase` | `planning/execution/evidence/analysis/delivery` | 当前实际处理阶段 |
| `status` | `running/completed/limited/refused/failed/cancelled` | 运行中或不可逆终态 |
| `nodes` | 最多 128 个节点 | 已通过执行校验的计划节点，初始为空 |
| `started_at` / `elapsed_ms` | 可选 UTC 时间 / 非负整数毫秒 | 真实请求起点及当前已用时；终态固定，不从步骤数推算 |
| `operations` | 可选，最多 128 项，默认空 | 真实操作的有界展示快照，与旧 DAG nodes 分离；不是全量操作历史 |
| `omitted_operation_count` | 可选，整数 ≥ 0，默认 0 | 2026-11-05 additive 修复：当前展示快照省略的历史操作数；不代表省略执行或证据 |

2026-11-05 长任务修复：128 是展示容量，不是任务执行步数上限。Bounded Agent 优先保留运行中、待处理和本次更新的操作，再保留最近的终结项；窗口内 ordinal 从 1 连续编号。完整操作详情仍保留在已有运行 events 中，内部身份索引用于避免折叠项再次更新时重复计数，不增加第二套业务记忆。实时、终态和持久历史使用相同窗口及省略数；前端展开时明确显示折叠提示。旧快照缺少省略数按 0 读取，未折叠的旧事件保持原内容。回退生产者可恢复旧投影，但保留新字段的历史读取兼容，不能重写已保存轨迹。旧客户端可忽略 additive 字段，继续按原128项上限渲染。

节点字段只有 `node_id`、`ordinal`、`status`。`node_id` 为形如 `step-0123456789abcdef` 的不透明投影标识，不能用于读取数据；`ordinal` 从 1 连续编号；状态为 `pending/running/completed/failed/cancelled/blocked`。节点标识不能重复。有节点时必须有 AgentRun 且 revision > 0。

旧 nodes 仍只显示阶段和“步骤 N”。新增 operations 包含 `operation_id`（`op-` 加 16 位十六进制）、连续 `ordinal`、`kind=read/query/analyze/verify/write`、既有节点状态、`label`（最多160字）、可选 `detail`（最多500字）、已授权 `source_ref/source_name`、`started_at/finished_at/elapsed_ms` 和安全 `reason_code`。detail 是处理目的、范围、补查原因或结果简述，不能作为已验证业务事实；不含原始参数、SQL、路径、响应 JSON、异常栈或模型原始推理。当前每请求身份由 request/run 与 revision 约束；操作存在不代表新增多计划编排或数据权限。

## 产生事实与生命周期

1. 请求局部观察器初始发布 planning、空节点。PlanExecutor 完成计划和运行上下文校验后，才绑定计划并发布 pending 节点。
2. 节点的 running 在授权通过且预算预留成功后、实际调用前产生；结果通过原验证后再映射 completed/failed/cancelled。依赖失败与取消沿原调度器发布 blocked/cancelled。没有第二个执行器或 UI 驱动的调度。
3. Knowledge 路径的阶段来自宏观 Runtime；附件路径来自现有 ExecutionEvidenceOrchestrator 和原生 Analysis/Delivery 交接。阶段通知不传递分析材料，也不触发工作。
4. 节点终态不能返回 running。更高 revision 才能替换计划节点；旧请求、不同 AgentRun 和不递增 revision 不绑定。整体终态锁定后不再接受更新。
5. Tool 完成仅表示该步骤处理结束。Delivery 的 ready/partial/refused/failed 分别映射 completed/limited/refused/failed；执行或交付错误映射 failed，异步工作取消映射 cancelled。前端区分“资料步骤完成”和“回答已核验”。
6. 观察器使用 ContextVar 隔离请求，以一个最新快照与通知事件合并中间更新；慢消费者可跳过中间序号，不无限累积队列。观察异常不能改变业务结果；授权、预算和审计仍遵循原强制控制。
7. 关闭进度流时取消并等待其单个异步工作任务结束。同步模型/驱动已在工作线程中开始的调用不能强杀，继续受原超时约束；停止等待不代表远端模型物理停止。断连后终态不保证可送达，前端显示停止更新，不虚构服务器取消回执。

前端按发起账号、会话、请求和运行身份处理事件，只接受递增 sequence、非回退 revision，忽略终态后的更新。切换会话、退出、重发、取消沿现有身份代次与 AbortController 处理。

2026-11-02 起，最后完整快照可持久为 `structured_result.execution_progress`（v1/v2均兼容）。成功保存在助手消息；失败/取消合并到原失败用户消息的元数据，保留附件与请求绑定，不制造失败助手事实。外层取消终态可单调补写同一失败关联键的快照，禁止跨request/run、序号倒退及终态被运行中覆盖。历史DTO与UI按同一消息request_id核对后恢复；旧消息缺此字段仍正常。刷新/重连只观察已有运行，不据此重做操作。

UI使用助手下方的次级动作、真实耗时与展开箭头，无独立卡片背景/边框/圆角/阴影、时间线或徽章。展开后显示单色线图标和普通操作记录；技术代码与来源标识折叠。默认收起，当前操作展开后可查看摘要，手动开合按request保存于当前浏览器会话，后续快照不强行重开；终态时间冻结。无实际耗时的旧记录不补造时间，只有状态的旧节点不推断具体工具名。

## 配置与验证

`FF_V2_EXECUTION_PROGRESS_SSE_V1` 类型和示例默认 false；本地 `.env`/YAML=true。依赖知识 fixed-E0、附件全文、附件定向检索任一受控原生聊天入口及其原有依赖。关闭后重启 API，恢复原聊天事件；不改变执行、授权或引用。宏观 LangGraph 开关独立，进度也支持 Current Runtime。

Goal 分支在已有 Goal 路由与执行功能可用时复用同一开关。完成、失败或拒绝时只封闭一次进度；整体 `insufficient` 对应 `refused` 进度。此开关只回退进度事件，不回退单主体正文的展示选择或 SSE 文本分段大小。消息正文仅在原核验边界之后发送；Markdown 分段仍使用 `answer_delta.content`，当前默认每帧至多 64 个字符，客户端按原顺序拼接，不改变原文或引用。表格在流式期间仅展示已收齐的行；完成时保留最后一行。界面耗时用整数秒展示，原始 `latency_ms` 不变。

后端用例覆盖版本/协商、开关、真实执行器、请求隔离、合并、终态和异常；前端覆盖解析、消息生命周期、阶段显示及单页合成浏览器检查。仅做定向检查，具体结果和限制见 [执行记录](../reports/2026-09-08-task-6-execution-baseline.md)。

## 长耗时阶段的保活快照

当一个已经进入的受控阶段在等待有界模型调用、且业务状态暂时没有变化时，服务端每 10 秒最多发送一条同阶段的 `task_progress` 保活快照。保活快照只递增 `sequence`，沿用当前 `phase`、`status`、`plan_revision` 和节点状态；它不包含模型草稿、推理文本、证据正文或虚构的新步骤，也不改变最终业务结果。客户端继续按递增 `sequence` 消费，因此可以确认连接和任务仍在运行，而无需等到下一次阶段切换。
