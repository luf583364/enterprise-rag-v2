# Supervisor 持续实施进度

2026-11-30 当前交接：按用户决定保持限定交付，不扩展防御性测试。本轮只读确认实时失败发生于 JSON 解码、原始响应未保存；纠正回放占位 claim、固定核验、100000 输入预算及调用计数/外发范围证据不足的历史表述，详见 `docs/reports/2026-11-19-supervisor-final-handoff.md` 第 1 节。当前分支为 `codex/supervisor-delivery-b`，HEAD 仍为 `266cb23bdbdde639aa4ca3643e7a3854909d46f2`；未切换分支。下一步若获准恢复实时验证，先准备本地请求范围和单次传输约束、响应保存，再使用新的外发授权；原始响应缺失前不盲修生产解析器。复杂 RAG 收益由用户手动验收，本轮模型调用和运行测试均为 0。宿主仍返回 `paused`，工具没有恢复接口；用户本轮“继续”已撤销停止工作要求，但不伪造宿主状态或标记完成。

目标：完成已确认设计中的 Supervisor、专业子 Agent 和受控只读方法，交付实现、隔离验证、真实收益证据及人工切换建议。未设置 Token 预算；宿主目标当前状态以目标管理器为准。

设计依据：`.tmp/verification/supervisor-golden-cases/2026-11-17-supervisor-design/2026-11-17-supervisor-architecture-design.md`，按第 13 节推进。本文是唯一持续进度记录，原始运行产物放 `.tmp/verification/supervisor-implementation/`。

## 授权与基线

- 2026-11-17 用户授权最小生产修改、回归、隔离验证、合同/配置模板/技术文档更新；不逐批申请继续。
- 不连接真实销售/物流，不执行真实副作用、不改共享环境、不重启共享服务、不提交/发布/切换、不扩展办公/报表/脚本/动态 Skill。
- 真实模型、embedding、网络和依赖安装须核对本任务的有效授权与剩余额度；没有则先汇总具体申请。历史额度不自动沿用。
- 开始时分支 `codex/enterprise-rag-v2-snapshot-20261026`，HEAD `266cb23bdbdde639aa4ca3643e7a3854909d46f2`；状态为 1009 个修改、440 个删除、862 个未跟踪条目。HEAD 不代表工作树或已部署版本。
- 三份 2026-11-17 清理报告已读；保留删除成果、AUD-08/AUD-13、试点/冻结材料、在途恢复和安全回退。只合并当前文件的必要增量，不用旧副本覆盖工作树。

## 实施顺序

| 步骤 | 状态 | 完成标准 |
| --- | --- | --- |
| 1. 需求与权威计划 | 进行中 | 核对真实解析/授权入口，修复可证接缝；原需求、确定性槽位、形式约束不丢失 |
| 2. 任务级协调 | 进行中 | 一次计划、依赖选择与合法结果复用，不重复整体委托 |
| 3. Deep Agents 接入 | 进行中 | 复用候选和固定版本环境；注册工具目录、默认关闭、运行器固定 |
| 4. 执行与缺项补查 | 进行中 | 销售回执绑定物流；typed 缺项、原预算、防重复和停止 |
| 5. 恢复与状态 | 进行中 | 身份/会话/权限/来源先复核；未知窗口、迟到结果和取消留痕 |
| 6. 验证与部分交付 | 待做 | 正确性/充分性分别判定；完整、缺失、拒绝、失败区分 |
| 7. 方法与展示 | 待做 | 只读固定版本方法；Todo/Run/Progress/AnswerView/API/实时/历史一致 |
| 8. 综合证据与人工建议 | 待做 | 可复用基线对照、复杂 RAG 实际收益、调用/耗时/成本、回退及未完成项 |

## 已完成

- 创建宿主长期目标，无预算；读取项目规则、排错手册当前执行区、设计及三批清理报告。
- 静态核对：共享树已有 `GoalSelectionRequestV1` 和 `CurrentOrchestrationRuntime.execute_goal_handoff(selection=...)`，应复用；r8 的 SDK 适配器只在隔离 source 副本，不能计为生产接线。
- 复用历史证据：r7 真实 18 个 GC-02/03 任务业务交付 0/18，不能作为收益；原报告和失败保留。r8 只证明限定销售回执恢复，不推广为通用恢复。
- 已合入首批生产增量：`domain/context/rewriter.py` 复用 r8 的需求切点修复。仅在现有一次重试中提供有界切点；服务器重建原文区间，仍经原解析、覆盖、依赖及授权校验。正常路径不增加调用；不接受未提供切点、改目标、错主体或附带共享条件的紧凑修复。
- 已添加 `test_semantic_requirement_repair.py`，13 项覆盖成功链路和非法切点/主体/目标等拒绝。保存修前失败，修后和相邻路由回归 157 项通过。
- 已确认候选环境存在：`.tmp/verification/sv-b/env` 中 Deep Agents 0.7.38、LangChain 1.5.0、LangGraph 1.2.20；未安装或升级依赖。
- 已将固定 SDK 图适配到共享树：仅注册工具与显式获准的命名委派可执行；文件、脚本、默认通用子 Agent 和 SDK Todo 写入均拒绝。图和模型仍使用原受控模型接口；未新建凭据/网络客户端。
- 新增 `FF_V2_BOUNDED_SUPERVISOR_V1=false` 和 `FF_V2_BOUNDED_SUPERVISOR_STOP_V1=false`，根 `.env`、示例及两个 YAML 镜像均关闭。新任务选择运行器，存量/在途任务固定原运行器；紧急停用阻断继续执行及恢复，旧运行器不受该试点开关影响。
- 新增应用内 `SupervisorTaskPlanV1`，保留一次 Routing/共享记忆结果并校验哈希、当前请求/会话/授权期限；再次进入现有主链时复用该计划。简单任务经同一计划直接执行，不额外调用协调模型。
- 单计划销售→物流五个整链场景已通过：一次路由/记忆、真实内存 SQL 关联、空销售不查物流、物流技术失败保留销售、交付撤权过滤；简单销售额外模型调用为零。均为合成数据/模型替身，不是真实业务验证。
- 已添加随代码发布的两个只读方法资源：订单关联与带依据的条款问答；按原 Goal 精确选取，记录版本/内容哈希，不给文件工具或执行权限。方法、实际 SDK 和受影响销售整链共 15 项通过。
- 已补入口级验证：新任务固定 Supervisor、正常关闭后同 Run 回放不重做、新回合选旧运行器、紧急停用不创建新 Run/不恢复旧 Run、历史状态可读；另验两种开关切换后恢复仍沿用原运行器。读取权限与来源真实校验仍复用原 guard；这些入口测试用隔离 guard，不替代实际撤权验收。
- 已更新运行机制手册与 `docs/decisions/2026-11-17-supervisor-runtime-integration.md`，说明实际接入点、版本、默认关闭、正常关闭、紧急停用及未完成验收；未修改共享依赖或重启服务。
- 已接共享 DAG 的逐 Goal 选择接口 `GoalExecutionControl`：Supervisor 的 `execute_plan_goals` 只接收原计划就绪 Goal ID，空输入只列出就绪集合；业务参数、真实依赖绑定、调用预算、取消和最终完整批次仍由 `PlanExecutor` 负责。原知识 GoalSelection 和公共 Execution/Evidence/Analysis DTO 未放宽或改版。
- 已跑通逐项销售→物流：销售、物流分别进入确定性专业执行边界；重复销售选择复用回执、不增加 SQL 调用，提前选择物流被拒绝后可纠正并继续。只向模型返回 Goal、状态和结果摘要引用；原始行仍经 Evidence/Analysis。
- 已持久化执行前 `in_flight` 标记、类型化结果和实际调度调用数；执行有开始而回执未落盘时恢复明确返回 `SUPERVISOR_RESULT_UNKNOWN`，不自动重查、不声称恰好一次。
- 已接已落盘销售/物流回执的同请求恢复：先重新绑定当前权限与来源，再由原结果校验器检查请求、Grant、节点、类型与版本。已使用调用数和原执行起点一起恢复，预算不重置。实际 SDK 中断恢复用例通过，仅重建后的物流发生查询。
- 恢复拒绝测试发现状态误分类：原链将权限异常统一标为执行失败，外层又将非知识拒绝归为失败。已补共享 PermissionError→refused 和明确拒绝 reason 的生产/消费接线；同时修正合成恢复夹具，使它按真实 API 的新 attempt 继续，而非沿用上一失败 attempt。原失败 `gr2`、`gr3` 均保留，不改冻结评测。
- 新增销售/物流读取绑定：结果与当前业务规则/来源证明同事务保存，任务详情和事件读取复用 `LfOrderDetailExecution.current_rule_versions` 检查当前权限及来源；schema 核对用新的读取校验 ID，避免沿用原请求缓存。`gr5` 已验证已建立的事件观察器在撤权后不释放受保护尾部，来源变化后详情/事件新读取被拒绝；不推及尚未核验的聊天消息历史入口。
- 知识成功回执现在与原 `GoalMembershipReceiptV1` 同事务保存。恢复先经原结果校验，再由新绑定工具核对原回执内容哈希、节点、原核验时间、固定来源版本及文档范围，并重新调用已有精确成员资格验证器；其前后各重查当前访问权。之后原 Evidence 准入继续消费同一原始回执，不伪造新检索时间或重置调用预算。旧检查点缺少原证明时明确拒绝；恢复期间撤权、篡改正文/证明及来源成员失效均拒绝且不重检索。
- `kr7` 已跑通固定 SDK 下普通知识问答与材料阶段中断恢复：实际 Routing/Execution/Evidence/Analysis/Delivery 使用合成资料和模型替身，有引用、一次共享记忆读取、仅一次实际检索尝试，恢复后仅进行原独立语义核验。相邻追踪器被替换，不能作为完整 trace 或真实复杂 RAG 收益证明。
- 已将独立覆盖核验的具体漏项接入原一次候选修订：`KnowledgeCoverageFeedbackV1` 绑定原请求、Goal、指令、Grant、来源发布、证据和已核验候选哈希；只接受原显式维度或原问题唯一出现的精确片段。不支持、重复或虚构片段不产生可执行缺项。事实被拒绝的候选仍按原事实核验处理，不能改成证据缺失。
- `cf3` 的 34 项定向测试及 `cf4` 的 6 项固定 SDK 知识整链通过：普通带引用问答、材料恢复，以及遗漏例外条件后修订一次、覆盖反馈后中断恢复、再次漏项保留不完整、虚构缺项拒绝。每项实际检索仍为一次，成功修订场景共四次独立核验调用；原候选修订次数保留，恢复不加机会。该批只补回答，不新增检索许可或补查动作。
- 用户进一步授权宿主子 Agent 并行协作后，使用 `huashu-agent-swarm` 将目录实现、补查接缝核对及独立审查分派到不重叠范围，主执行者负责主循环装配和整链验证。命名 `sales`、`logistics`、`rag` 现在接固定 SDK：前两者仅接受原就绪/可复用 Goal ID，确定性调用原执行器；RAG 只接受当前材料 hash，仅获候选提交工具，不继承父聊天历史。子模型计入原 Run，记录 `agent_name=rag`，仍走原 Evidence/Analysis/Delivery。
- `sp-catalog1` 34 项目录/权限/取消测试、`sp-chain2` 13 项知识 SDK 整链及 `sp-reg1` 52 项兼容通过。首轮 `sp-chain1` 的 3 项失败已保留：材料重放保护未放行受控 RAG 委派，使脚本回退到直接提交；另有无适用专业目录时错误期待 task 的测试断言。修复仅允许 Supervisor 的命名 RAG 入口，目录及子图仍二次校验；新断言实际检查子模型记录，避免把兼容回退当子 Agent 成功。
- 已把独立覆盖核验的当前材料判定接到 `KnowledgeEvidenceGapV1`：分别记录 supported、missing_in_retained_material、unknown，绑定原反馈、材料、身份/Grant、Goal/subject 和完整已检查 Evidence IDs；不会把回答漏项自动转成缺证。`gap-contract3` 64 项合同测试和 `gap-chain1` 59 项定向/SDK 测试通过。分类复用原覆盖核验调用，不增加模型轮次；尚未触发真实补检。
- 独立审查发现固定 SDK task 的 Command 回执未进入防重复，以及旧模型记账可能污染新 attempt。已将同一执行回执写入 Command 的匹配 ToolMessage，保留 Command 其它字段和 artifact；匹配缺失或不唯一时以 `AGENT_TASK_RECEIPT_MISSING` 拒绝。候选、实际修订反馈和原执行结果进入同一进展指纹，传输 ID、计数或复用次数不构成进展。`sp-guards2` 的实际 SDK 重复命名销售委派用例验证无增益停止，不增加实际销售查询。
- 父子模型预占共用原 Run，预占时在 `store.change` 内核对 `expected_attempt`，旧 attempt 以 `AGENT_ATTEMPT_CHANGED` 拒绝且不增加计数。每次预占生成独立 operation ID，由每 stream 的 ContextVar 保留给同 worker 的记账回调；measurement 保存发起 attempt、operation 和 `late`，不使用回调时的新计数冒充归属。进度发布在同一 `store.change` 内核对 attempt，不符返回 `None`、不改进度或事件；同 attempt 原取消/终态保护保留。`sp-attempt1` 的 16 项 store/publisher、真实线程及既有窗口通过；`sp-guards2` 的 33 项整链补验及 `sp-reg2` 的 41 项兼容通过。主闭包迟到测试是受控 ContextVar 回调/取消两场景，不等于所有业务工具迟到结果均已验收。
- 新增知识缺项补检合同与执行接缝：`KnowledgeSupplementRequestV1` 从当前材料、覆盖反馈和 `missing_in_retained_material` gap 生成收窄 query；`GoalKnowledgeSupplementBatchV1` 只允许原知识 Goal 的一次补检结果；`SupervisorKnowledgeSupplement` 在原 `GoalExecutionControl`/共享 scheduler 上原子记录 in-flight、结果和成员资格回执。原 `PlanExecutor` 可选接收 supplement，保留原调用计数、执行起点、总 deadline、来源范围和失败语义；当前 runtime handoff 会重新绑定注册 knowledge adapter，结果继续进入原 Evidence 准入。四项保护已落地：parent/action/Grant 绑定、checkpoint 调用数下界、补检缓存与 primary cache 分离、dispatch/record 的 attempt 与 live 复核。该批尚未装配模型补查动作、合并旧新 Evidence、发布新材料版本或证明真实复杂 RAG 收益。

## 进行中与准确下一步

继续第 2–5 步：`cf5` 已终态，162 passed、1 failed，219.12s，exit 1；唯一失败为原配置测试读取根 `.env` 被隔离审计拒绝，不能计全通过。已另按白名单只提取三个布尔开关，不输出凭据，`cf5-flag-check.json` 记录原聊天开关 true、两个 Supervisor 开关 false；未改配置或重启。`sp-guards1` 的 2 项新夹具断言失败也保留：实际内部回执还包含 goals_ready，源事实无关的记账夹具缺少原运行链 Done。修正夹具后，`sp-guards2` 已终态，33 passed、121.73s、exit 0，覆盖销售/知识实际固定 SDK、重复委派和受控迟到模型回调；`sp-reg2` 已终态，41 passed、23.04s、exit 0，覆盖原有界 Agent/进度兼容。补检最终批 `sup-ing5` 已终态，42 passed、15.44s、exit 0，覆盖补检合同、共享 scheduler、实际注册 adapter→Evidence 准入及原 GoalControl/恢复；`sup-ing4` 为前一版同范围证据（42 passed、14.99s、exit 0）。`sup-ing3` 的 66 passed、1 failed、87.00s 失败是并发双 KB 结果顺序假设，随后已改为按 KB 映射对照，不能把该原始批次记为全绿。`sup-ing1` 为 36 passed、2 failed、14.50s（新夹具缺 agent request identity），`sup-ing2` 最终日志为 1 passed、1 failed、12.28s（一次逻辑检索实际读取两个 KB 的断言口径问题）；这些失败及修正边界保留，不提前推导最终版整链通过。

下一步是把已验证的 typed gap 执行接缝继续接入主循环的模型动作，并完成旧新 Evidence 合并与新材料版本绑定。当前实现已能在合成注册 adapter/retriever 条件下执行一次收窄补检并进入原 Evidence 准入，但尚未证明模型真实选择、真实材料版本发布或复杂 RAG 相对基线减少重复取证/补齐关键事实。补检仍必须保留独立 attempt、原总预算/起点/来源范围、旧引用和成员资格证明；来源撤权、失败回执、未知窗口、并发动作和迟到发布继续按已落地保护处理。权限分支部分交付、展示变更复用、SSE 和全部历史消费者验证仍未完成；任一 denied 触发整体取消及 Evidence 拒绝的机制须按全局失效和单 Goal 拒权分开审查，不能只移除 cancel。

2026-11-17 应用户要求给出工程进度估计：八步等权，总体约 45%。分项依次为 75%、70%、55%、40%、50%、30%、25%、15%；仅用于沟通剩余工作，不是测试通过率、工时消耗比例或切换就绪率，估计会随真实验证调整。真实复杂 RAG 收益尚无本任务验收证据，目标继续 active，当前建议仍为“保留试验入口”。

## 阻断与未完成

- 尚无本次真实模型/embedding/外部资料范围与费用授权；不沿用 r7 旧额度。离线开发不依赖该项。
- Supervisor 首批装配、销售→物流离线最小完整链路及补检执行→Evidence 合成接缝已验证；模型补查动作、旧新 Evidence 合并、新材料版本、真实业务及复杂 RAG 收益验收未完成。当前建议“保留试验入口”，不建议正式切换。

## 验证证据

| 批次 | 命令/记录 | 结果与边界 |
| --- | --- | --- |
| 路由修前 | `apps/api/.venv/Scripts/python.exe -I -S -B .tmp/verification/supervisor-implementation/run_checks.py routing-before apps/api/app/tests/test_semantic_requirement_repair.py` | 1 failed、12 passed；缺少切点修复的产品接缝已复现，原始 `routing-before/pytest.log` 保留 |
| 路由修后首次 | 同入口 `routing-after`，含四份路由测试 | 沙箱内异步用例挂起，未取得完整结果；只停止本任务 PID 26940/8920，保留日志，不计通过 |
| 路由修后隔离 | 同入口 `routing-after-isolated`；完整参数见该目录 `command.json` | 157 passed，16.22s；Python 3.12.8 / pytest 9.1.1。自动审批后沙箱外运行，审计钩子禁止网络/业务 DB/根 .env/评分资料，只允许内部 socketpair，写入限该 E 盘目录 |
| 运行器兼容首轮 | `runner-compat-a1/command.json` | 74 passed、17 failed；失败均为 Windows 超长临时路径创建文件失败，原日志保留 |
| 运行器兼容补验 | `a2/command.json`，只补验前轮 17 个失败 ID | 17 passed，11.81s；缩短验证路径，没有修改产品处理环境限制 |
| SDK 首轮 | `supervisor-sdk-b1/command.json` | 20 passed，22.37s；实际 SDK 图、伪造文件/脚本/Todo/委派拒绝、相邻工作流 |
| 单计划与知识桥接 | `p1/command.json` | 11 passed，41.54s；原计划快照、篡改、过期、知识选择桥接 |
| SDK 单计划 | `b2/command.json` | 8 passed，12.56s；SDK 版本漂移拒绝、原计划复用、独立 checkpoint |
| 销售整链首次 | `lf1/command.json` | 5 failed，28.67s；旧 fixture 的 `context:1` 被 trace schema 拒绝，未到路由；保留失败 |
| 销售整链补验 | `lf2/command.json` | 5 passed，28.36s；仅测试替换相邻追踪器，真实 Routing/SQL/Evidence/Analysis/Delivery 保留；不宣称真实 trace 验收 |
| 方法接线定向回归 | `methods-b3/command.json` | 15 passed，25.28s；只读方法的选择/不可变性、实际固定 SDK 和受影响销售整链；模型与业务数据仍为替身 |
| 入口及配置 | `entry-b4/command.json` | 14 passed，9.06s；新任务/回放/开关/紧急停用及配置依赖；替身 guard，真实访问校验不据此计验收 |
| 正常关闭后恢复 | `resume-b5/command.json` | 2 passed，8.31s；只补新增两种运行器切换后的 API 恢复调用，仍固定原运行器 |
| 逐 Goal SDK 整链 | `gc1/command.json` | 13 passed，26.32s；包含五个改为逐项执行的销售场景和固定 SDK 门禁，模型为替身 |
| 控制接口与原恢复绑定 | `gc2/command.json` | 68 passed，32.66s；非法选择/取消、同 Run 复用、未知窗口，以及原取证恢复和绑定回归 |
| 共享调度/历史兼容 | `gc3/command.json` | 118 passed，297.12s；包含原 DAG/V2/loop budget、真实运行装配、上下文保留和 Agent 工作流。45s faulthandler 打印是长上下文用例的诊断，不是终态失败；原日志保留 |
| SDK 顺序与重复选择 | `gc4/command.json` | 2 passed，17.55s；重复销售与提前选物流两条新增整链。合法销售/物流各一次实际合成 SQL，额外模型动作未变成额外业务查询 |
| 持久预算与控制恢复 | `gr1/command.json` | 48 passed，9.44s；原调用计数/耗时恢复、非法历史预算拒绝、取消/未知窗口及原取证反馈 |
| SDK 中断恢复首轮 | `gr2/command.json` | 1 passed、2 failed，18.67s；销售后中断恢复已通过。来源变化/撤权均无新查询，但测试预期 ErrorEvent，与原路由拒绝表示不符；核查原始事件又确认原链把权限异常标为 failed 的产品状态接缝 |
| 拒绝状态补验首次 | `gr3/command.json` | 2 failed，16.49s；明确拒绝 reason 已产生，外层尚未消费无内层进度的拒绝 reason，且夹具未推进恢复 attempt。保留原始前后事件，不能计为通过 |
| 共享状态回归 | `gr4/command.json` | 53 passed，28.99s；PermissionError 与技术错误区分、既有进度/SSE、知识选择桥接及 Agent 工作流；不替代随后新增的 API 历史读取验证 |
| 恢复与历史读取补验 | `gr5/command.json` | 17 passed，55.98s，exit 0；实际固定 SDK 与合成 SQL 的十种销售场景、恢复/撤权/来源变化、任务详情及事件尾部保护，另含七项控制接口测试 |
| LF 与在线任务兼容 | `gr6/command.json` | 55 passed，56.51s，exit 0；原 LF 执行/聊天、Supervisor 入口/Run 与在线任务 API；一项既有 Starlette/httpx 弃用警告，未安装依赖 |
| 知识回执恢复首次 | `kr1/command.json` | 14 passed、1 failed，28.85s；拒绝场景通过，成功场景的恢复工具时钟已推进而测试执行器仍用旧时钟，使新查询证明超出新结果时间；修正夹具为同一当前时钟，生产时间校验保留 |
| 知识恢复与原准入回归 | `kr2/command.json` | 70 passed，131.63s，exit 0；八种知识恢复场景、控制接口、原续接成员证明、Goal Evidence 准入及多 KB 工具 |
| 受影响销售与预算 | `kr3/command.json` | 51 passed，56.57s，exit 0；固定 SDK 销售物流十场景、原执行反馈和调用/耗时预算 |
| 知识 SDK 首轮 | `kr4/command.json` | 11 passed、2 failed，12.74s；已有精确成员验证器通过，新增 SDK 场景在模型前因固定路由夹具与本次共享上下文不一致失败 |
| 知识 SDK 原始异常诊断 | `kr5/command.json` | 1 failed，9.96s；保存 `legacy-failure.txt`、`first-events.json`，确认 `SUPERVISOR_PLAN_BINDING_CHANGED`；修正测试共享 ContextPacket，不放宽生产计划绑定 |
| 知识 SDK 追踪夹具诊断 | `kr6/command.json` | 2 failed，12.41s；同一上下文后暴露旧 `context:1` 被拼成 `context:context:1` 的追踪夹具问题；保留原异常，测试改用与 LF 整链相同的相邻追踪器替身 |
| 知识 SDK 整链补验 | `kr7/command.json` | 2 passed，14.40s，exit 0；普通知识带引用交付、材料阶段中断后不重检索并独立核验；不涵盖真实模型、复杂检索收益和完整 trace |
| 回答覆盖反馈首轮 | `cf1/command.json` | 29 passed、5 failed，77.63s，exit 1；新 DTO 对含 Pydantic 候选的 tuple 直接哈希，触发不可 JSON 序列化；修复为显式 JSON 列表，原失败保留 |
| 覆盖反馈沙箱预检 | `cf2/pytest.log` | 收集前 socketpair 超时，无产品测试结果；未改变产品或放开外网，改在自动审批的沙箱外运行同一受审计运行器 |
| 覆盖反馈定向补验 | `cf3/command.json` | 34 passed，86.07s，exit 0；明确维度、原问题精确片段、绑定/篡改/虚构拒绝、事实与充分性区分及原质量合同 |
| 覆盖反馈 SDK 整链 | `cf4/command.json` | 6 passed，38.24s，exit 0；原普通 QA/材料恢复及新增修订成功、反馈后恢复、再次漏项、虚构缺项。相邻追踪器/资料/模型替身，非真实 RAG 收益 |
| 受影响知识兼容 | `cf5/command.json` | 162 passed、1 failed，219.12s，exit 1；唯一失败为原配置测试读取根 `.env` 被隔离审计拒绝，产品路径未见本批失败，但整批不可计为通过 |
| 专业目录定向 | `sp-catalog1/command.json` | 34 passed，6.16s，exit 0；精确 Goal/material、范围、依赖、当前撤权、取消和迟到返回拒绝，使用真实 LangGraph/替身回调 |
| 专业整链首轮 | `sp-chain1/command.json` | 18 passed、3 failed，61.09s，exit 1；重放保护阻止命名 RAG，脚本回退被新增真实子调用断言识别；另有无适用目录的 task 期望错误 |
| 专业知识整链补验 | `sp-chain2/command.json` | 13 passed，57.60s，exit 0；实际固定 SDK 知识候选委派、覆盖修订及恢复，核对实际 agent_name，原直接入口兼容 |
| 专业接线兼容 | `sp-reg1/command.json` | 52 passed，61.98s，exit 0；原 Agent、销售整链、开关镜像和防重复指纹；不包含后续 attempt/Command 修补的验收 |
| 缺项合同初验 | `gap-contract1/pytest.log` | 收集前 socketpair 超时，环境失败保留，无产品结论 |
| 缺项合同与输出 | `gap-contract2/command.json`、`gap-contract3/command.json` | 59 passed/3.90s、64 passed/3.87s，均 exit 0；后者含独立模型输出类型，检查前后源码一致；重叠集合不相加 |
| 缺项分类实际接线 | `gap-chain1/command.json` | 59 passed，169.97s，exit 0；定向质量/模型引用拒绝和固定 SDK 的支持/缺失/未知三态；原独立核验轮次不增加，无真实补检 |
| attempt 与进度 | `sp-attempt1/command.json` | 16 passed，53.39s，exit 0；原预占兼容、旧 attempt 拒绝、当前进度保护、真实线程迟到及既有进度窗口 |
| 防重复/迟到整链首轮 | `sp-guards1/command.json` | 3 passed、2 failed，15.75s，exit 1；期望未计内部 goals_ready 回执、迟到夹具未提供原运行链 Done；主保护断言已通过，修正夹具后补验 |
| 防重复/迟到整链补验 | `sp-guards2/command.json` | 33 passed，121.73s，exit 0；销售/知识实际固定 SDK、命名重复委派无增益停止、原一次修订/恢复、受控旧回调与取消、候选/反馈指纹 |
| 最终受影响兼容 | `sp-reg2/command.json` | 41 passed，23.04s，exit 0；原有界 Agent 请求绑定、预算/取消、兼容入口、附件候选及操作进度；保留历史兼容验证不表示重新启用已退役办公能力 |
| 补检执行首轮 | `sup-exec1/command.json`、`sup-exec2/command.json`、`sup-exec3/command.json` | `sup-exec1` 收集前 socketpair 环境失败；`sup-exec2` 为 26 passed、8 failed、8.77s，新增夹具改 status 后漏重算 hash；`sup-exec3` 为 7 passed、1 failed、7.58s，仅错误码断言不符，原 `TOTAL_CALL_LIMIT_EXHAUSTED` 保留；失败记录和夹具边界不计为完整通过 |
| 补检执行兼容批 | `sup-exec4/command.json` | 36 passed、8.88s，exit 0；覆盖后续 parent_batch 内嵌和 Evidence 入口扩展之前的版本，只作为前序证据，不替代最终版本 |
| 补检接入首轮 | `sup-ing1/command.json`、`sup-ing2/command.json` | `sup-ing1` 36 passed、2 failed、14.50s，原因是新增夹具缺 agent request identity；`sup-ing2` 最终日志为 1 passed、1 failed、12.28s，原因是一次逻辑检索实际读取两个 KB 的顺序/计数断言口径；均保留原始记录，不计最终版通过 |
| 补检接入修正批 | `sup-ing3/command.json` | 66 passed、1 failed、87.00s；唯一失败是并发两 KB 结果顺序假设，随后改为按 KB 映射对照；该运行本身不计全绿，修正后的最终版由后续批次验证 |
| 补检前一版合成接缝 | `sup-ing4/command.json` | 42 passed、14.99s，exit 0；覆盖后续最终批前的同范围接缝，不覆盖模型补查动作、旧新 Evidence 合并、新材料版本或真实复杂 RAG 收益 |
| 补检最终合成接缝 | `sup-ing5/command.json` | 42 passed、15.44s，exit 0；补检合同、共享 scheduler、实际注册 adapter→Evidence 准入及原 GoalControl/恢复；不覆盖模型补查动作、旧新 Evidence 合并、新材料版本或真实复杂 RAG 收益 |

逐 Goal 销售场景的替身协调调用为 3 次（读就绪、销售、物流），此前整计划委派为 1 次；业务查询均为 2 次。这是控制与可追踪性的接线证据，不是升级收益。真实模型耗时和费用未知；本批外部网络被禁止，未消费真实模型额度。下一步的复杂 RAG 收益仍须使用未泄露冻结答案的真实检索对照证明。

本批知识恢复增加的是固定来源成员资格和当前访问权核对，不发生新检索/embedding/模型调用；原检索及原回执哈希不变。SDK 普通知识例仍多一次列就绪的协调动作，恢复不重检索是控制/兼容证据，不算相对既有材料恢复路径的复杂 RAG 收益。精确成员验证器重开固定发布产物核对成员身份与文档哈希，不宣称重新逐字抽取原文；原事实语义仍由原 Analysis 独立验证。

本批覆盖修订在合成例中复用一次检索得到的两个原文事实，补齐首稿遗漏的例外条件；修订后重新事实/覆盖核验，独立核验调用由首稿两次增至合计四次，修订增加一次主模型候选动作。真实模型调用、费用及真实耗时未知，不能填零或作为升级收益。没有触碰冻结答案或对被测 Agent 暴露评分材料；尚未验证真正检索缺失时的补查收益。增量基线为 `baseline-coverage-feedback/`（八份原文件及 hash），当前九份生产/测试 hash 和精确增量为 `source-checkpoint-cf.json`、`coverage-feedback.patch`；文档已同步。分支/HEAD 复核未变，未修改根 `.env`、共享依赖或运行服务。

本批专业子 Agent、保留材料缺项分类、Command 回执和 attempt 隔离的精确增量为 `supervisor-specialist-and-gap.patch`，文件清单及字节 hash 为 `source-checkpoint-sp-gap.json`，原样快照为 `source-snapshot-sp-gap/`。覆盖 19 个生产/测试文件：13 个已有文件、6 个新增文件，其中 18 个有增量；`test_deep_agents_supervisor.py` 未变化但保留在清单。合并 `baseline-specialist-wiring/`、`baseline-evidence-gap/`、`baseline-model-attempt/`，重复文件选择前者较早基线；新增文件按 `/dev/null` 生成，不使用全工作树 Git diff，不恢复源码。前序 CF 仅记录为 preceding checkpoint，重叠文件的最早基线 hash 与它一致，未把 CF 的修订实现再计为本批新增。

`context_retention.py` 与 `test_bounded_context_retention.py` 的较早副本保存在 specialist 基线目录，但原 `files.json` 未列出两项。新 checkpoint 已明确标注补录及当前副本 hash；这不能补造当时的 hash 见证。`source-verification-sp-gap.json` 记录 18 个文本增量按所选基线离线重建快照通过、捕获与核对时无源码漂移，以及各测试 manifest 的对应关系。`sp-guards2` 的 4 个和 `sp-reg2` 的 22 个测试条目均匹配核对时的快照/未变测试；较早 `sp-chain2` 的知识测试随后增补过，不能把旧 hash 说成最终文件验证。pytest manifest 只记录测试文件 hash，未逐文件证明当时加载的全部生产源码；本快照是本次收尾的文件状态，不冒充测试时的原子加载证明。完整命令可从各运行目录的 `command.json` 复查；本次只做 hash/manifest/补丁检查，没有重跑已通过测试。

命名销售/物流不增加子模型调用；RAG 每次候选提交经过一个受控子模型，成功覆盖修订场景有两次子模型候选，父级委派选择仍计入同一 Run。缺项材料分类复用原覆盖核验调用，没有新增分类模型轮次。补检执行已在合成注册 adapter/retriever 条件下进入原 Evidence 准入，但模型补查动作、旧新 Evidence 合并、新材料版本及真实复杂 RAG 收益仍未知；不能把补检接缝通过解释为升级收益。真实模型耗时与费用仍未知。总体估计继续约 45%，目标 active，建议“保留试验入口”。

首批原文件哈希及字节副本位于 `baseline-routing.json`、`baseline/`；本批新增基线为 `baseline-knowledge-resume/`，九份生产/测试文件的当前哈希为 `source-checkpoint-kr.json`，精确增量为 `knowledge-resume.patch`。分支/HEAD 复核未变；本批未改根 `.env`，两个 Supervisor 开关仍保持此前默认关闭状态。仅供增量审查和冲突核对，禁止覆盖回滚。历史清理测试只用于说明已有成果，不算本次 Supervisor 验收。以上均为替身/离线验证，不是实际模型或部署证明。

## 2026-11-17 补查与实时消费增量

已在原知识 Goal 下接入一次有界 `KnowledgeSupplementRequestV1`：请求绑定原 compilation、完整 parent batch、原结果 hash、typed coverage feedback、`missing_in_retained_material` gap、原节点和收窄 query；`GoalKnowledgeSupplementBatchV1` 单独保存补查结果与自身成员资格回执，不覆盖原结果或原回执。补查复用现有 `PlanExecutor._run_scheduler`、原来源/权限校验、同一调用预算、取消和 deadline；`SupervisorKnowledgeSupplement` 对 action、Run、attempt、in_flight、终态和并发重复执行做原子检查。当前已进入原文档 Evidence processing/admission 接缝，尚未完成旧新 Evidence 合并、材料 parent/attempt 新版本、Analysis/Delivery 再装配或 Supervisor 模型动作注册。

最终补查批为 `sup-ing5`：42 passed、15.44s、exit 0，覆盖补查合同、共享调度器、实际注册检索 adapter 到 Evidence 准入、原 GoalControl/恢复、预算耗尽、取消、来源变更、未知窗口、迟到 attempt 和并发重放。最终补查与受影响源码快照见 `source-checkpoint-supplement.json`、`source-snapshot-supplement/`；其中 `sup-exec1`、`sup-exec2`、`sup-exec3`、`sup-ing1`、`sup-ing2`、`sup-ing3` 的原始失败均保留，不能与最终批拼成一次全绿验证。补查新增的测试和入口验证仍是替身/合成资料，不能证明真实检索质量收益。

前端 SSE 切片新增 36 项通过；原组合回归先发现 execution 阶段授权拒绝被 `business.ts` 映射为 `failed`，已按现有 `MULTI_GOAL_EXECUTION_REFUSED`、reject 和 execution 三条件修复。最终 `sse-supervisor-20261117-a3` 定向验证为 54 passed、16 skipped、4 个测试文件通过，`vue-tsc --noEmit -p apps/web/tsconfig.json` 通过。仍未覆盖浏览器 UI、共享服务端到端、服务端取消确认或全量前端回归。

当前估计调整为约 **48%**，仍是工程范围估计，不是测试通过率、部署就绪率或切换完成率。目标保持 active；真实复杂 RAG 收益、补查后旧新 Evidence 合并与最终 Analysis/Delivery、权限分支部分交付、展示变更复用、全部历史读取和真实模型/费用证据仍缺失，建议继续“保留试验入口”。

补查最后的 action/controller 错配保护已补入 `PlanExecutor`；`sup-final-bind` 为 17 passed、14.32s、exit 0。对应最终源码快照为 `source-checkpoint-supplement-final.json` 与 `source-snapshot-supplement-final/`，前一份 `source-checkpoint-supplement.json` 保留为前序快照。

## 2026-11-18 当前工作树补查闭环增量

- `KnowledgeAgentExchange` 现在在材料 v2 的 supplement checkpoint 边界复核 parent batch、compilation、Analysis request hash、Route/Grant、Admission context、runtime/source 版本和 `GoalKnowledgeScopeV1`；恢复时重新检查 scope 当前有效期，避免只凭材料中保存的结果状态恢复。
- `request_knowledge_supplement` 在执行前恢复并检查父 Analysis 版本；当前补查闭环明确只支持 `goal-analysis-request.v3` 与 `goal-analysis-request.v8`。V1/V2/V4/V5/V6/V7 不会先执行检索再在 Delivery 阶段失败，而是在动作入口返回 `SUPPLEMENT_PARENT_VERSION_UNSUPPORTED`。
- 补查后的 Evidence ingress 使用 checkpoint 中重新验证的 `knowledge_scopes`，不再改用外层旧 `outcome.knowledge_scopes`；Evidence、Analysis、Delivery 仍复用原主链，V4/V5/V6/V7 的专用证明没有被强制 cast 成普通 V8。
- 修正 `test_supervisor_supplement_ingress.py` 的验证夹具：补充 `json` 导入，并返回后续 Evidence merge 断言需要的 `capture`。
- 已运行验证：相关生产代码和测试文件 `py_compile` 通过；宿主 Python 因共享环境 LangChain 版本不完整不能导入 `bounded_chat_agent`，固定候选环境可导入 `KnowledgeAgentExchange` 和 Deep Agents 版本目录。
- 修正补查后 Analysis 的访问核验输入：`finish_supplement_delivery` 现在传入补查结果重新验证的 `supplement_scopes`，不再复用父批次的旧 `outcome.knowledge_scopes`；这样来源版本或当前授权变化时，新增 Evidence 使用当前 Scope 完成断言和交付核验。
- 本次修正后的 `chat_service.py`、补查合同、Evidence assembler/status、Analysis handoff、交换材料和定向测试均已通过固定候选环境 `py_compile`。
- 定向 pytest 尚未取得产品断言：Windows 受限环境禁止 loopback socket，AnyIO/asyncio 在创建事件循环的 `socketpair` 处挂起；`faulthandler` 已定位为环境阻断，未改共享环境、未安装依赖、未把该结果计为产品通过或失败。
- 当前仍保持约 48%、目标 `active`、建议“保留试验入口”。下一步是把同一批测试放入获准的隔离运行器重新执行，确认 V3/V8 补查后的累计 Evidence、Analysis/Delivery、重复恢复、撤权和迟到结果；真实复杂 RAG 收益、权限分支部分交付、展示复用、SSE/历史全消费者及真实模型成本仍未完成。

## 2026-11-18 补查恢复边界增量

- 复用现有 `goal_verified_section_delivery` 的 Scope 访问复核逻辑，在补查结果恢复后、Evidence ingress 前按 `evidence_ingress` 重新核验当前 snapshot、source binding、身份、会话和授权范围；不重新检索，不新增 verifier。
- 在补查 Evidence、Analysis、Delivery 边界增加 `KnowledgeAgentExchange.check()`，取消或 attempt 变化时在最终交付前停止，避免继续生成新的分析或交付。
- 补查 Delivery 投影成功并提交最终材料后，通过现有 `AgentRunStore.change(...)` 立即写回 `knowledge_material`；流结束后的原有写回继续保留并保持幂等，缩小最终材料已生成但 Run 尚未持久化的恢复窗口。
- material v2 现在保存类型化的 `KnowledgeAgentFinalizationV1`（`knowledge-agent-finalization.v1`）：补查 batch、累计 Evidence、Analysis request、Delivery request 和可复用 Delivery projection 的哈希绑定；恢复时重新校验绑定并复用已生成 Delivery，避免重复 Analysis/Delivery。复用仍受当前 Scope、身份、会话、来源和授权复核约束。
- 本批验证：`py_compile` 通过；`test_revalidate_goal_knowledge_scope_preserves_current_access_boundary` 与 `test_finalization_binding_rejects_changed_delivery_projection` 均通过。`test_material_v2_persists_and_restores_parent_analysis_request` 在 `.tmp/verification/sv-b/env` 中再次卡在 Windows `asyncio/AnyIO socketpair`，手动中止，未作为产品通过/失败计入。
- `KnowledgeAgentFinalizationV1` 类型化后再次通过 `py_compile`、模块导入检查和上述两个定向测试；完整材料恢复测试仍未获得运行时结果。
- 该批次尚未证明完整 `run_chat_stream()` 运行闭环；Windows `asyncio/AnyIO socketpair` 阻断仍待隔离运行器处理。真实复杂 RAG 收益、最终化原子持久化和全消费者回归仍未完成。

## 2026-11-18 主线推进策略调整

- 后续优先完成架构设计第 13 节和第 14 节列出的功能闭环及验收材料：先补齐可交付能力、主场景和跨层消费者，再集中处理跨功能回归与系统性缺陷。
- 暂不围绕单个边界失败继续扩展修复面；Windows 临时目录权限、`asyncio/AnyIO socketpair` 等环境阻断只保留原始记录，不作为本阶段产品开发主线。
- 当前下一批固定为：复核并收口完整 `run_chat_stream()` 主场景证据，随后核对 Todo/Run/Progress/AnswerView/API/SSE/历史的功能闭环，并把已完成的补查、恢复、部分交付和 Deep Agents 受控接入同步到最终交付清单。

## 2026-11-18 Supervisor 计划公共投影批

- 新增 `supervisor-task-plan-projection.v1` 和 `supervisor-goal-projection.v1`，只暴露计划哈希、Goal 顺序、Goal 类型和依赖关系，不暴露原始查询、SQL、提示词、权限细节或证据正文。
- 复用现有 `execution-task-progress.v2`，将经过校验的计划投影接入 Run API、SSE 进度、会话历史结构化结果和 `ExecutionTaskProgress` 实时组件；没有新增 Todo 存储、调度器或第二套 DAG。
- 已通过：相关 Python `py_compile`、`test_supervisor_task_plan.py` 计划投影测试、Run API 公开字段测试、前端 SSE 合同与实时组件测试（36 passed）、`vue-tsc --noEmit`。这些证据证明合同和消费者接缝，不证明完整用户主场景在当前受限 Windows 环境中运行闭合。
- 当前工程估计调整为约 **52%**。仍缺 Goal 级执行/Evidence/Analysis/Delivery 结果状态的统一投影、完整主场景的跨 API/SSE/历史一致性证据、展示形式复用、复杂 RAG 实际收益和最终人工切换建议；目标继续保持 `active`，建议仍为“保留试验入口”。

## 2026-11-18 Goal 状态投影与首屏可见性批

- `SupervisorTaskStateProjectionV1` 已复用现有 `supervisor_goal_execution` 回执，投影 Goal 的就绪、执行、完成、空结果、拒绝、失败、取消和依赖阻塞状态，并同时投影 Evidence、Analysis、Delivery 三层状态；没有新增调度器、Todo 存储或并行 DAG。
- Run API 现在在首个 Progress 事件尚未产生时，也能从已持久化的权威 `supervisor_plan` 投影计划和当前 Goal 状态，避免 Run、实时进度和历史在启动窗口出现空计划。
- `ExecutionTaskProgress` 复用已有 `supervisor_state` 合同，在实时界面只读展示 Goal 状态、依赖失败原因和 Evidence/Analysis/Delivery 状态；无该字段的旧快照继续沿用原展示。
- 已运行验证：`pytest apps/api/app/tests/test_supervisor_task_plan.py -q -k "state_projection or run_view_projects" --basetemp .tmp/verification/supervisor-mainline/probe`，`2 passed`；前端子 Agent 已运行 `ExecutionTaskProgress.test.ts`，`23 passed`，并通过 `vue-tsc --noEmit` 和 `git diff --check`。首次 pytest 因隔离目录父目录不存在失败，创建项目规定目录后重跑通过。
- 本批仍未证明完整 `run_chat_stream → Run → SSE → server memory/history → frontend` 混合成功、拒绝、失败和部分交付的运行一致性；Windows AnyIO/asyncio `socketpair` 阻断、真实复杂 RAG 收益、展示形式复用和真实模型成本仍未完成。
- 当前工程估计调整为约 **55%**。目标继续保持 `active`，建议仍为“保留试验入口”；下一步直接收口完整主场景跨层证据，再处理系统性回归。

## 2026-11-18 Goal 状态投影合同收口

- 在既有 `supervisor-task-plan-projection.v1` 计划投影上增加 `supervisor-task-state-projection.v1`，复用 `supervisor_goal_execution` 的回执，表达 Goal 的 ready/running/completed/empty/refused/failed/cancelled/blocked 状态，以及 Evidence/Analysis/Delivery 阶段状态、结果哈希和 AnswerView 哈希；未增加 Todo 存储、第二调度器或平行 DAG。
- 同一状态投影已接入 `ExecutionTaskProgressV2`、Run 详情首屏、Server Memory 历史结构化结果、共享 TypeScript 合同和 SSE parser 校验。已有计划在首个 Progress 快照前也能从 Run journal 投影，避免 API 首屏空窗。
- 当前验证：固定候选 Python 环境下 `test_supervisor_task_plan.py -k "state_projection or run_view_projects or plan_roundtrip"` 为 `4 passed`；前端 `sseParser.progress.test.ts`、`sseParser.supervisor.test.ts`、`sseParser.test.ts` 合计 `112 passed`；`vue-tsc --noEmit -p apps/web/tsconfig.json` 与受影响 Python `py_compile` 通过。
- 未计入通过：完整后端文件测试在当前 Windows 临时目录/`asyncio` 环境中卡在 `socketpair`/临时文件创建，未得到产品断言；未验证完整 `run_chat_stream → Run → SSE → server memory/history → frontend` 混合成功、拒绝、失败和部分交付闭环。
- 总体估计仍约 **55%**，目标保持 `active`，建议仍为“保留试验入口”。下一步继续收口完整主场景跨出口一致性，再处理系统性回归和真实复杂 RAG 收益证据。

## 2026-11-18 Server Memory 状态投影兜底批

- Server Memory 在完成消息时复用当前 Run journal 的 `SupervisorTaskPlanV1` 和 `build_supervisor_state` 生成公开投影；即使该轮没有 `execution_progress` 快照，历史结构化结果也不会丢失权威计划和 Goal/三层状态。
- 投影继续校验当前 Run 与会话绑定，只写入公开计划哈希、Goal 状态和阶段状态，不写入原始查询、SQL、提示词、权限细节或证据正文。
- `server_memory_service.py` 已通过 `py_compile`。新增同步合同测试后，`pytest apps/api/app/tests/test_supervisor_task_plan.py -q -k "state_projection or run_view_projects or server_memory_projects" --basetemp .tmp/verification/supervisor-mainline/probe` 取得 `4 passed`；它覆盖 Run 首屏、Server Memory 无 Progress 快照的公开投影，以及伪造 `DoneEvent.request_id` 的拒绝。更宽的历史定向测试启动后出现失败并随后在 Windows 异步环境中卡住，已手动中止；当前未将该运行计为产品通过或产品失败，原始环境边界继续保留。
- 当前总体估计仍约 **56%**。完整销售→物流运行闭环跨 API/SSE/历史的现行工作树证据、混合部分交付、展示形式复用和真实复杂 RAG 收益仍未完成，目标保持 `active`。

## 2026-11-18 历史 Supervisor 投影消费者批

- 补齐前端历史结构化结果对 `supervisor_plan` 和 `supervisor_state` 的保留：复用已有 `validateTaskProgress` 校验，不新增第二套 Supervisor 状态合同。
- `ChatMessage`、普通聊天 store、业务对话 store 现在都保留计划/状态；实时 `task_progress` 同步投影，历史消息即使没有 `execution_progress` 快照也不会丢失 Supervisor 状态。
- 新增历史投影 round-trip 测试；本地 `apps/web/node_modules` 下 Vitest 运行 4 个定向文件共 `57 passed`，`vue-tsc --noEmit -p apps/web/tsconfig.json` 通过。
- 直接使用根目录 `npx` 的验证因尝试访问 npm registry 被当前网络策略拒绝；未安装依赖。未计入产品失败，保留为验证环境边界。
- 本批只闭合了前端历史消费者接缝，尚未证明完整 `run_chat_stream → Run → SSE → server memory/history → frontend` 的混合成功、拒绝、失败和部分交付运行证据；总体估计约 **58%**，目标保持 `active`，建议仍为“保留试验入口”。
- 固定 Deep Agents 环境下重新运行 `test_supervisor_lf_chain.py -k "matched"`，用例进入后 60 秒无断言输出，已手动中止；该结果与既有 Windows 异步运行阻断一致，未计为产品通过或产品失败。

## 2026-11-18 历史投影展示批

- 扩展现有 `ExecutionTaskProgress` 组件，使其可以直接消费独立的 `supervisorPlan`/`supervisorState`；历史消息没有 `execution_progress` 快照时，仍展示权威 Goal 计划和 Evidence/Analysis/Delivery 状态，不生成伪造节点或操作记录。
- `MessageBubble` 复用同一组件展示历史 Supervisor 投影；实时进度路径和旧快照路径继续兼容。
- `ExecutionTaskProgress.test.ts` 新增历史投影展示场景；该组件 24 项测试通过，相关 `MessageBubble` 定向场景通过，`vue-tsc --noEmit -p apps/web/tsconfig.json` 通过。
- 完整 `MessageBubble.test.ts` 仍有一项当前工作树既有用户错误提示断言失败、另一项既有源文本断言与实际模板不一致；两项均未由本批修改，不能计入本批产品失败或通过。
- 当前总体估计约 **60%**。Run/API/SSE/历史/前端的完整混合运行证据、销售→物流部分交付、展示形式复用和真实复杂 RAG 收益仍未完成，目标保持 `active`，建议仍为“保留试验入口”。

## 2026-11-18 部分交付终态投影批

- 修正 `build_supervisor_state()` 的 Delivery 终态映射：AnswerView `ready/partial/refused/failed` 分别投影为 `completed/limited/refused/failed`，不再因存在 `content_hash` 就把部分交付或拒绝结果标成完成。
- 新增四种 AnswerView 终态回归；固定候选 Python 环境下计划/状态投影定向测试为 `7 passed`，受影响 Python `py_compile` 和 `git diff --check` 通过。
- 该批修正的是 Supervisor 状态合同，未改变执行调度、证据内容或外部系统调用；完整销售→物流运行证据仍受既有 Windows 环境阻断。
- 当前总体估计约 **62%**。目标保持 `active`，建议仍为“保留试验入口”；下一步继续验证部分交付状态穿过 Run/API/SSE/历史/前端的同一终态。

## 2026-11-18 独立失败分支的部分交付推进

- 在 `chat_service.py` 的多 Goal Evidence 分支增加最小主链路径：当业务 Goal 已有合法 `ok/empty` 回执、知识 Goal 进入 `failed`，且没有待核验或不足证据时，直接复用现有 `compose_delivery()` 生成 Composite Delivery；失败 Goal 只保留安全终态说明，不借用业务证据或引用。
- 该路径没有新增查询、Analysis、调度器或引用映射；业务分支仍经过既有 `build_goal_business_evidence → analyze_goal_business → project_goal_business`，最终仍由 Composite Delivery 和 AnswerView 投影收口。
- 已验证：`chat_service.py` 固定候选环境 `py_compile`；`test_goal_composite_answer_view.py` 为 `3 passed`；`test_supervisor_task_plan.py -k "state_projection or run_view_projects or server_memory_projects" --basetemp .tmp/verification/supervisor-mainline/probe2` 为 `8 passed`；`git diff --check` 通过。尚未取得该新分支完整 `run_chat_stream()` 运行证据。
- 仍未放宽全局权限拒绝语义；“一个 Goal 拒权时保留其他独立合法结果”需要继续沿 Execution 回执与 Evidence 状态合同推进，不能在 Delivery 层绕过。
- 当前工程估计调整为约 **63%**。目标保持 `active`，建议仍为“保留试验入口”；下一步收口该分支的真实主链证据，并继续完成展示形式复用与复杂 RAG 收益对照。

## 2026-11-18 复杂 RAG 收益离线审查批

- 新增 `docs/reports/2026-11-18-supervisor-rag-gap-baseline/audit_offline.py`、机器结果、审查报告和 `.tmp/verification/supervisor-rag-gap-baseline-audit.log`。
- 离线审查脚本和机器断言通过；未调用网络、真实模型、embedding 或业务系统。
- 材料确认已有 gap 信号、6 条固定检索 before/after 对照及复杂 RAG 缺证/冲突/时效边界，但不是同一 Goal 的 parent Evidence → supplement → cumulative Evidence → Analysis → Delivery 配对证据。
- 因此不计算收益百分比、不把排名变化包装成补查收益；当前仍建议“保留试验入口”。正式收益证据仍需同一 Goal 的冻结补查夹具，真实模型/网络验证另需新授权和预算。

## 2026-11-18 API、SSE 与历史状态收口批

- API 历史投影现在会把 Supervisor 的 `refused/failed` 状态映射为失败交付；`ready/partial` 继续保留可交付状态。
- SSE parser、实时 Chat store 和历史恢复共同检查 Supervisor 终态；`limited/refused/failed` 在没有最终 `AnswerView` 或明确错误时不会被 `done` 误封存为成功。
- 已验证：后端定向投影测试在项目隔离临时目录下通过 `6 passed`；前端定向 SSE/历史/Store 测试 `4 files, 48 passed`；前端生产构建通过。完整后端 Supervisor 测试在当前工作树运行约 90 秒无输出后中止，仍记录为 Windows 异步环境阻断，不计为产品通过或失败。
- 本批没有新增第二套事件合同或执行链；完整 `run_chat_stream` 主场景和展示形式复用仍待收口。
- 综合估计调整为约 **65%**：主计划、Deep Agents 受控接入、销售→物流骨架、补查/恢复合同、部分交付状态和 API/SSE/历史状态投影已形成；完整运行闭环、展示形式复用、权限分支部分交付和真实复杂 RAG 收益仍未完成。目标继续保持 `active`，建议仍为“保留试验入口”。

## 2026-11-18 展示形式复用主线批

- 确认现有 `presentation_reuse` 已挂在聊天入口的 Delivery 复用分支：只对同会话、同身份、已完成且可解析的 AnswerView 重新投影，不重新进入 Query Routing、Execution、Evidence 或 Analysis。
- 新增 `apps/api/app/tests/test_presentation_delivery_reuse.py`，覆盖展示形式变更、请求/追踪身份重绑定、Evidence/Citation/Block 保留，以及 API 层复用时不进入 `run_chat_stream`。
- 定向验证：`pytest apps/api/app/tests/test_presentation_delivery_reuse.py -q --basetemp .tmp/verification/supervisor-mainline/presentation-reuse`，`2 passed`；仅有既有 Pydantic 弃用警告，未改变结果。
- 该批闭合展示复用的模块级合同，尚未证明完整 `run_chat_stream → API → SSE → 历史 → 前端` 运行闭环；总体估计约 **64%**，目标保持 `active`，建议仍为“保留试验入口”。

## 2026-11-18 销售→物流主场景验证批

- 固定候选环境可收集 `test_supervisor_lf_chain.py` 的 12 个参数化场景；实际运行 `[matched]` 经过 90 秒无任何测试输出后中止，原始日志为空，按既有 `asyncio/AnyIO socketpair` 环境阻断归档为未证明，不计为产品通过或失败。
- 证据：`.tmp/verification/supervisor-mainline/sales-logistics-matched-blocked.json`；该记录保留收集命令、运行命令、阻断分类和产品结论 `not_proven`。
- 为继续推进主任务，运行不依赖异步事件循环的现有 P6 LF `C/base` 离线容器验证：退出码 `0`；确认真实容器装配、销售/物流注册规则、受治理来源绑定/profile/quality gate/schema、`sales_db`/`express_db` 两个读取槽位、正式角色前拒绝和 schema 漂移拒绝；真实数据库/provider 请求为 `0`。
- 收据：`.tmp/verification/sv-p6-lf-dry/c-base/receipt.json`，SHA-256 `0338C5982D4D535415CF402112A36051EC8DE2A11E105627247344FD40167933`。该证据覆盖容器/数据控制层，不替代完整聊天主链证据；总体估计仍约 **64%**，目标保持 `active`。
## 2026-11-18 Presentation Reuse Subtask B

- Implemented a Delivery-only presentation reuse branch for completed, current-session, current-actor AnswerView records. It skips Query Routing, Execution, Evidence, and Analysis, then continues through the existing Delivery collector, SSE, QueryLog, and Server Memory history writer.
- Added deterministic projection reuse through `operation_delivery`, preserving the existing Evidence/Citation/Block identities while rebinding the transport request/trace identity and recalculating the AnswerView content hash.
- Added `apps/api/app/tests/test_presentation_delivery_reuse.py`: pure projection/hash rebind and API-level zero-`run_chat_stream` reuse with history persistence.
- Validation: targeted test `2 passed`; `py_compile`/`compileall` passed; Delivery incremental and Server Memory adjacent tests passed. One combined AnswerView SSE test remains an unrelated existing expectation mismatch for concurrent `supervisor_plan`/`supervisor_state` fields.
- Subtask B is implementation-complete for the controlled server-memory path, but the full browser/API/SSE/history/frontend mixed runtime evidence remains outstanding. Overall goal remains `active`; recommendation remains “保留试验入口”.

## 2026-11-18 主链定向证据补充批

- 在不修改生产代码、不修复 Windows `asyncio/AnyIO socketpair` 环境问题的前提下，补跑已有主链定向测试：部分交付续接 `1 passed`，恢复后真实 Evidence/Delivery `1 passed`，终态部分交付与既有交付失败保持 `2 passed`。
- 专业子 Agent 注册、依赖约束和受控图验证为 `34 passed`；订单查询的 Evidence→Analysis→Delivery、当前回执复用与来源复核定向验证为 `4 passed`。
- 销售→物流确定性聊天替身中，匹配、物流失败和交付撤权场景为 `5 passed`；该证据覆盖受控替身和合同调用链，不替代完整 `test_supervisor_lf_chain.py` 的真实异步主场景。
- 本批没有新增检索链、调度器、状态合同或权限绕过；整体完成率不因替身测试上调，目标保持 `active`，建议仍为“保留试验入口”。剩余关键缺口是完整 `run_chat_stream → Run → SSE → server memory/history → frontend` 混合证据、真实复杂 RAG 收益对照和最终人工切换建议。

## 2026-11-18 补查累计证据接缝复验

- 当前工作树运行 `pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py --basetemp .tmp/verification/supervisor-mainline/supplement-ingress-current`，结果为 `4 passed`。
- 覆盖当前来源与权限复核、补查回执重新进入原 Evidence admission、parent Evidence 不可变、累计 revision/attempt evidence 绑定，以及撤权时在新检索前 fail closed。
- 该批仍是冻结替身和合同接缝证据，尚未证明完整 `run_chat_stream` 的补查后 V8 Evidence → Analysis → V7 Delivery → Run/history 恢复闭环，也不构成真实复杂 RAG 收益证明；目标保持 `active`，建议仍为“保留试验入口”。

## 2026-11-18 展示复用开关与当前收口状态

- 新增 `FF_V2_PRESENTATION_DELIVERY_REUSE_V1`，`.env`、`.env.example`、`application.local.yaml` 和 `application.example.yaml` 均为 `false`；关闭后恢复普通查询路径，试验入口不会默认进入生产流量。
- 展示复用模块和配置测试的 `py_compile`、`git diff --check` 通过；默认关闭/配置镜像和纯投影定向测试 `2 passed`。完整 API 复用测试在当前 Windows 异步环境中运行到两个测试通过后继续无输出，已中止并记录为环境阻断。
- 当前整体估计约 **65%**。已形成主计划、受控 Deep Agents 接入、专业子 Agent/Skill 边界、销售→物流执行骨架、补查/恢复合同、部分交付和 API/SSE/历史状态投影；仍缺完整主场景运行证据、权限拒绝分支的合法部分交付、展示复用的当前来源复核/完整 DeliveryRequest 持久化、同一 Goal 的真实复杂 RAG 收益证据和人工切换评审材料。
- 目标继续保持 `active`，当前建议为“保留试验入口”；不标记完成。

## 2026-11-18 权限分支部分交付主线批

- 沿 Execution → Evidence 主链修正独立 Goal 拒权语义：`PlanExecutor` 保留拒权 Goal 的 typed terminal result，不再因单个 Goal 拒权取消整个批次；其依赖节点继续生成 `DEPENDENCY_UNAVAILABLE`，独立节点继续执行。
- 批次合同将“成功/空结果 + 拒权”归类为 `partial`；仅在没有任何成功/空结果时保持批次级 `denied`。Evidence 允许 `partial` 批次进入状态投影，并把拒权 Goal 映射为无事实的 `failed` 条目，保留原始拒权 reason code。
- 保留全局授权失效的 fail-closed：身份、请求/工作区绑定、授权过期或重新校验等拒权仍触发批次取消/异常，不被当作普通独立分支部分交付。
- 新增 `test_independent_permission_denial_keeps_sibling_result`；定向验证 `pytest -q apps/api/app/tests/test_multi_goal_result_binding.py -k "independent_permission_denial or failed_predecessor" --basetemp .tmp/verification/supervisor-mainline/permission-partial-3`：`2 passed`。受影响文件 `py_compile` 通过。
- 该批完成了权限分支的 Execution/Evidence 最小主功能，尚未证明完整 `run_chat_stream → Composite Delivery → API/SSE/history/frontend` 混合运行证据；总体估计约 **68%**，目标保持 `active`，建议仍为“保留试验入口”。
- 后续复核：`pytest -q apps/api/app/tests/test_multi_goal_result_binding.py --basetemp .tmp/verification/supervisor-mainline/permission-partial-full-3` 为 `16 passed`；一次完整知识主链定向收集未产生可用输出并退出，未计为通过，按环境/收集边界保留为 `not_proven`。复杂 RAG sidecar 因未生成 fixture、verification 和 report 已删除，不作为交付物或进度证据。

## 2026-11-18 权限拒绝合法兄弟结果的业务 Evidence 接缝

- 修正 `apps/api/app/application/evidence/goal_business_evidence.py`：仅允许“批次为 `partial` 且含独立 `denied` Goal”的业务批次进入既有 Evidence 构建；批次级 `denied` 或不一致的 `denied` 组合继续 fail closed。拒绝 Goal 不生成事实 Evidence，仍由 Composite Delivery 保留安全失败项。
- 新增 `test_partial_permission_denial_keeps_independent_business_evidence_deliverable`，覆盖成功业务 Goal → 业务 Evidence → Analysis → Delivery，同时保留另一独立 Goal 的权限拒绝。
- 已验证：受影响生产代码和测试 `py_compile` 通过；新增定向 pytest 实际结果为 `1 passed`；相邻 `test_goal_composite_answer_view.py` 为 `3 passed`；`git diff --check` 通过。测试只证明业务 Evidence→Analysis→Composite Delivery 的局部链路。
- 完整 `run_chat_stream` 混合行为测试未重复运行，当前 Windows `asyncio/AnyIO socketpair` 环境阻断仍按原始记录保留；不把局部合同通过扩大为完整主场景通过。
- 该批补齐 Execution/Evidence 到业务 Composite Delivery 的代码接缝，尚未证明完整 `run_chat_stream → API/SSE/history/frontend` 混合运行。目标保持 `active`，总体估计约 **69%**，建议仍为“保留试验入口”。
- 固定候选 Deep Agents 环境可收集 `test_supervisor_knowledge_chain.py` 的 `18` 个场景；其中最小完整成功场景运行 `60` 秒无测试输出后因 Windows `asyncio/AnyIO socketpair` 阻断中止，记录于 `.tmp/verification/supervisor-mainline/full-knowledge-chain-fixed-blocked.json`，不计为产品通过或失败。

## 2026-11-18 恢复 finalization 的累计 Evidence 绑定

- 修正 `apps/api/app/application/orchestration/knowledge_agent_exchange.py` 的 material v2 恢复校验：`KnowledgeAgentFinalizationV1.evidence_view_hash` 必须等于当前持久化 `AnalysisRequest.evidence_view.content_hash`，否则 fail closed；原有 Analysis request、Delivery projection 和当前 Scope 校验继续保留。
- 在 `test_supervisor_supplement_ingress.py` 的完整补查恢复夹具中加入篡改累计 Evidence revision 的拒绝断言，覆盖 finalization → restore 边界。
- 已验证：受影响模块 `py_compile` 和 `git diff --check` 通过；finalization 非法载荷同步定向测试 `1 passed`。
- 完整补查恢复测试当前在进入新断言前因工作树已有的 `GoalAnalysisRequestV8` 类型加载不匹配失败，错误为 `GOAL_ANALYSIS_REQUEST_VERSION_UNSUPPORTED`；未修改该并发/迁移问题，也不把该测试计为产品通过。
- 本批只加强恢复合同，不新增检索或分析链。目标保持 `active`，总体估计仍约 **69%**；完整主场景跨出口证据、真实复杂 RAG 收益和人工切换材料仍未完成。

## 2026-11-18 权限部分交付的 Run/历史状态投影回归

- 新增 `test_partial_permission_projection_keeps_sibling_and_history_delivery_status`，复用现有 Supervisor 计划和状态投影，验证一个 Goal `denied` 时兄弟 Goal 仍为 `completed`，整体 Delivery 为 `limited`，历史 `MessageDTO` 不被误标为失败。
- 已验证：该同步定向测试 `1 passed`；测试文件 `py_compile` 和 `git diff --check` 通过。
- 该证据覆盖 Run 状态投影 → 历史 DTO 的合同接缝；SSE、完整 `run_chat_stream` 和浏览器运行仍需独立证据。目标保持 `active`，总体估计仍约 **69%**。

## 2026-11-18 前端跨出口终态回归

- 使用仓库现有本地 Vitest 运行 SSE parser、Supervisor 进度组件、交付 Store、执行进度 Store、Server Memory Store、历史 Store 和结构化消息解析；合计 `8` 个文件、`160 passed`。
- `vue-tsc --noEmit -p apps/web/tsconfig.json` 通过；此前同一前端定向批的 `83 passed` 也保留。
- 同批 `MessageBubble.test.ts` 有 `2` 项当前工作树既有断言失败：用户错误提示文案与现行模板不一致、源码字符串断言与现行模板结构不一致；未由本批修改，不计为 Supervisor 功能失败，也不计为全绿。
- 该证据覆盖 SSE/实时 Store/历史结构化结果/状态组件的同义消费，不替代完整后端 `run_chat_stream`、浏览器端到端和真实销售→物流运行证据。目标保持 `active`，总体估计仍约 **69%**。

## 2026-11-18 主任务交付包 C：验收材料收口

- 本批只做验收材料收口，未修改生产代码、冻结答案、历史失败记录或开关状态；新增审查报告：`docs/reports/2026-11-18-supervisor-acceptance-matrix/report.md`。
- 报告按架构设计第 13 节和第 14 节建立设计对应关系、核心业务验收矩阵、已通过/失败回执索引、调用/耗时/成本边界、默认关闭/正常关闭/紧急停用/安全回退和人工切换建议。
- 当前证据被明确分为 `已验证`、`合同/替身`、`未证明`、`环境阻断`。受控测试、固定候选环境和离线材料没有被写成真实业务或真实复杂 RAG 收益；`sales-logistics-matched-blocked.json` 与 `full-knowledge-chain-fixed-blocked.json` 继续保留 `not_proven`。
- 已确认的可复查材料包括：`lf2` 销售→物流受控链、`gc3` 共享执行兼容、`kr7` 普通知识、`sp-chain2`/`sp-guards2` 专业子 Agent 与防重复、`sup-ing5`/`sup-final-bind` 补查接缝、当前计划/状态/历史投影，以及 P6 LF 离线容器收据。它们证明控制面和合同接缝，不替代完整 `run_chat_stream → Run → SSE → Server Memory/History → Frontend` 运行证据。
- 复杂 RAG 离线审查仍判定没有“同一 Goal 的补查前后配对收益”证据；不计算收益百分比，不把排名变化、状态变化、替身通过数或测试耗时写成升级收益。
- 当前总体估计保持约 **69%**，宿主目标保持 `active`，当前建议仍为 **保留试验入口**；本交付包完成的是材料收口，不代表总目标完成。

## 2026-11-18 主任务交付包 A：同步销售→物流主链收口

- 新增 `apps/api/app/tests/test_supervisor_sales_logistics_offline.py`，不改生产代码，复用现有 Query Routing、`SupervisorTaskPlanV1`、`MultiGoalExecutionPlanCompiler`、LF 销售/物流注册替身、Evidence、Analysis、Delivery 和 Run 进度投影。
- 同步主场景已证明：销售结果形成 `GoalResultRefV1`，物流节点只能通过同请求依赖消费该回执；物流实际查询参数来自销售结果，未出现未绑定订单号；最终 Delivery 同时包含销售订单和运单结果。
- 同一 receipt 记录了调用与重做的 `result_hash`、`attempt`、`redo_of`，并覆盖 `partial`、全取消和新 attempt 的迟到结果；部分失败只交付已有合法销售事实，取消和迟到结果均没有完成标记。
- 定向命令：`pytest -q apps/api/app/tests/test_supervisor_sales_logistics_offline.py --basetemp .tmp/verification/supervisor-mainline/sales-logistics-offline-final`；结果 `2 passed`。收集命令确认 `2 tests collected`；`py_compile` 和 `git diff --check` 通过。
- 原始收据：`.tmp/verification/supervisor-mainline/sales-logistics-offline-receipt.json`。该收据是同步离线主链证据，不宣称覆盖完整 `run_chat_stream`、Windows 异步适配器、API/SSE/前端混合运行或真实销售/物流系统。
- 本批把销售→物流的离线主链证据从“已有合同/异步环境阻断”推进到“同步五层主链已验证”；完整异步运行闭环、真实复杂 RAG 收益和最终人工切换评审仍未完成。总体估计约 **72%**，目标保持 `active`，建议仍为“保留试验入口”。

## 2026-11-18 主任务交付包 B：补查主链合同闭环

- 补齐当前真实 `goal-analysis-request.v1` parent 的恢复与补查接缝：`KnowledgeAgentExchange.restore()` 按持久化 schema 精确反序列化 v1/v3/v8；补查 handoff 在 v1 parent 上复用已绑定 `handoff.route` 生成 `GoalAnalysisRequestV8`，并校验 route hash、route plan id/revision、parent Evidence hash、Grant 和 Scope 绑定。
- 补查入口在 material 已 finalization 时直接返回 `already_finalized` 且 `side_effects=false`；`attach_supplement()` 对 finalization 后的迟到结果 fail closed，避免再次进入 Analysis/Delivery。
- `test_supervisor_supplement_ingress.py` 已延伸覆盖累计 Evidence V8、V8 Analysis request、V7 Delivery request、finalization hash 绑定、restore 后复用原 Delivery projection，以及 finalization 后重复补查不改变材料。单场景闭环命令 `pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k registered_supplement --basetemp .tmp/verification/supervisor-delivery-b/registered-final`：`1 passed`；收据为 `.tmp/verification/supervisor-delivery-b/full-chain-passed.json`。
- 已运行：受影响文件 `py_compile` 通过；合同/撤权定向命令 `pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k "finalization_binding or revalidate_goal_knowledge_scope or current_access_revocation" --basetemp .tmp/verification/supervisor-delivery-b/contract-and-revocation`：`4 passed`；单独撤权场景：`1 passed`。整文件 `5` 项收集后，前三项通过但跨测试运行无输出并手动中止，旧阻断记录 `.tmp/verification/supervisor-delivery-b/full-chain-blocked.json` 保留为组合运行边界。
- 已证明边界：撤权发生在新检索前会 fail closed；parent Evidence merge 保持不可变；重复 supplement execution 使用既有 receipt。仍未证明：完整 `run_chat_stream → Run → SSE → Server Memory/History → Frontend` 的补查后闭环、真实 source version 变化的端到端恢复、真实复杂 RAG 收益。
- 本批没有安装依赖、修改共享环境、连接真实业务系统或新增平行编排框架。总体估计约 **75%**，目标保持 `active`，当前建议仍为“保留试验入口”。

## 2026-11-18 当前工作树主任务证据复核

- 在未修改生产代码、未重复运行已知 Windows 异步 `socketpair` 阻断场景的前提下，重新核对当前工作树的四组可运行定向证据：销售→物流同步主链 `2 passed`；展示复用纯投影与默认关闭 `2 passed`；补查来源/终态绑定合同 `3 passed`；权限拒绝独立兄弟/失败依赖分支 `2 passed`。
- 实际命令分别为：`pytest -q apps/api/app/tests/test_supervisor_sales_logistics_offline.py --basetemp .tmp/verification/supervisor-mainline/current-sales-logistics`、`pytest -q apps/api/app/tests/test_presentation_delivery_reuse.py -k "flag_defaults_off_and_is_mirrored or rebinds_delivery_identity" --basetemp .tmp/verification/supervisor-mainline/current-presentation-pure`、`pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k "revalidate_goal_knowledge_scope or finalization_binding" --basetemp .tmp/verification/supervisor-mainline/current-supplement-contract`、`pytest -q apps/api/app/tests/test_multi_goal_result_binding.py -k "independent_permission_denial or failed_predecessor or partial_permission" --basetemp .tmp/verification/supervisor-mainline/current-permission`。
- 这四组结果加强了当前代码与合同接缝的可复查性，但不改变证据等级：仍不能替代完整 `run_chat_stream → Run → SSE → Server Memory/History → Frontend` 运行收据，也不能证明真实复杂 RAG 收益、真实模型成本或人工切换条件。
- 当前总体估计维持约 **75%**，目标保持 `active`，下一步只剩完整跨出口运行证据、同一 Goal 的真实补查收益对照和最终人工切换材料；建议仍为“保留试验入口”。

## 2026-11-18 补查包 B 完整闭环复验

- `pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k registered_supplement --basetemp .tmp/verification/supervisor-delivery-b/registered-final`：`1 passed`。该场景实际跑通 parent Evidence → typed gap → bounded supplement → cumulative Evidence V8 → Analysis V8 → Delivery V7 → material finalization → restore；同时验证 finalization Evidence hash 篡改拒绝、迟到补查拒绝和重复补查复用既有 receipt。
- `pytest -q apps/api/app/tests/test_knowledge_agent_materials.py -k material_v2_persists_and_restores_parent_analysis_request --basetemp .tmp/verification/supervisor-delivery-b/material-restore-final`：`1 passed`，确认 material v2 parent Analysis request 的独立恢复消费者继续可用。
- `test_knowledge_agent_resume.py` 在当前共享环境的 `27` 项均因 `langchain.agents` 导入 `langchain_core.pydantic_v1` 失败，未修改依赖；固定候选环境运行单场景约 `50` 秒无输出后中止，仍按环境阻断记录，不把该失败归因于补查生产代码。
- 整个补查测试文件的组合运行仍存在跨测试无输出问题，但关键闭环和撤权场景已分别通过；当前总体估计约 **77%**，目标保持 `active`，建议仍为“保留试验入口”。

## 2026-11-18 API/SSE/历史出口定向复验

- 运行 `test_execution_task_progress_sse.py`、`test_execution_progress_history.py`、`test_chat_delivery_view_sse_v1.py` 和 `test_server_memory_primary.py` 的组合回归；排除两个已知附件专属边界后，定向子集通过。
- 子集覆盖 `partial/refused/failed` 状态映射、SSE `start/done` 配对、Done 后迟到事件拒绝、取消与迟到进度、历史失败/重试绑定、AnswerView/Citation 持久化、过期 Run lease 和客户端历史隔离。
- 组合原始运行的两个失败已分类：一个附件历史测试因导入 `bounded_chat_agent` 遇到当前共享 LangChain 版本缺少 `langchain_core.pydantic_v1`；另一个附件请求断言仍期望旧 DTO，实际当前 `MessageDTO` 已包含 `supervisor_plan` 和 `supervisor_state`。两项均未修改，避免扩大到无关附件修复。
- 该批补强了 API/SSE/历史出口证据，但仍不替代完整 Supervisor `run_chat_stream` 混合运行、真实复杂 RAG 收益和正式切换评审；目标保持 `active`，总体估计约 **77%**。

## 2026-11-18 Run→Progress→SSE→History 计划绑定收口

- 新增 `test_supervisor_run_progress_sse_and_history_keep_one_plan_binding`，使用现有 `ServerMemoryService` 和 `CURRENT_RUN` 绑定，在同一 Run 中发送 `Start`、`TaskProgress`、回答增量和 `Done`，再读取持久化历史结构化结果。
- 已证明 `SupervisorTaskPlanV1.content_hash` 在 Run 投影、`ExecutionTaskProgressV2.supervisor_plan`、`supervisor_state` 和 Server Memory 历史结果中保持一致；伪造 request ID 仍被现有 projection binding 拒绝。
- 定向命令：`pytest -q apps/api/app/tests/test_supervisor_task_plan.py -k "supervisor_run_progress_sse_and_history_keep_one_plan_binding or server_memory_projects_persisted_plan_without_progress_snapshot" --basetemp .tmp/verification/supervisor-mainline/cross-exit-plan-final2`，结果 `2 passed`；受影响测试 `py_compile` 通过。
- 该批补强 Run/Progress/事件流/历史的同一计划投影证据，不等同于完整 HTTP API、浏览器前端和真实异步 `run_chat_stream` 收据；总体估计仍约 **75%**，目标保持 `active`，建议仍为“保留试验入口”。

## 2026-11-18 补查 finalization 原子边界复核

- 完成对当前工作树 finalization 持久化边界的复核：`KnowledgeAgentExchange.commit_supplement()` 已接受 `persist_finalization` 回调，在生成累计材料和 finalization hash 后、发布内存终态前调用；回调失败时保留旧 `snapshot`、`supplement` 和未完成状态，成功后才闭合 finalization。
- `test_supervisor_supplement_ingress.py` 的注册补查场景已覆盖持久化中断、重试写入、恢复后复用 Delivery、迟到结果绑定和篡改拒绝；这部分没有发现需要新增的生产代码。
- 当前仍缺的是该边界穿过完整异步 `run_chat_stream → Run → SSE → History` 的运行收据，属于验证环境/主链证据缺口，不再重复改 finalization 实现。

## 2026-11-18 Supervisor 核心与 Deep Agents 当前回归

- 当前工作树的 Supervisor 计划、方法、专业子 Agent 测试集通过；命令为 `pytest -q apps/api/app/tests/test_supervisor_task_plan.py apps/api/app/tests/test_supervisor_methods.py apps/api/app/tests/test_supervisor_specialists.py --basetemp .tmp/verification/supervisor-mainline/current-supervisor-core`，pytest 输出全绿。
- Deep Agents 配置与适配测试通过：`pytest -q apps/api/app/tests/test_bounded_supervisor_config.py apps/api/app/tests/test_deep_agents_supervisor.py --basetemp .tmp/verification/supervisor-mainline/current-deep-agents`，结果 `6 passed`。
- `test_supervisor_goal_execution.py` 在收集阶段失败，错误为 `ModuleNotFoundError: langchain_core.pydantic_v1`；这是当前环境中 `langchain` 与 `langchain-core` 接口不匹配，未进入产品断言。本批未安装、升级或修改依赖，也未把该结果计为产品通过或产品失败。
- 该批增强了 Supervisor/Deep Agents 控制面证据，但不改变完整用户运行和真实复杂 RAG 收益的未证明边界；目标保持 `active`，总体估计沿用当前进度记录，建议仍为“保留试验入口”。

## 2026-11-18 跨出口前端与同步投影定向复验

- 当前工作树运行前端跨出口定向回归：`npm test -- --run src/stores/chat.delivery-view.test.ts src/stores/chat.error-delivery.test.ts src/stores/chat.execution-progress.test.ts src/stores/chat.server-memory.test.ts src/stores/chat.lifecycle.test.ts src/stores/dialogue.business.test.ts src/utils/sseParser.supervisor.test.ts src/utils/sseParser.progress.test.ts`，结果为 `8` 个文件、`147 passed`，覆盖 SSE parser、Supervisor 进度、AnswerView、Server Memory、历史恢复、取消与迟到结果。
- 后端同步投影、展示复用和权限分支分别复验：`test_supervisor_task_plan.py -k "state_projection or partial_permission_projection or run_view_projects_plan"` 为 `7 passed`；`test_presentation_delivery_reuse.py -k "flag_defaults_off_and_is_mirrored or rebinds_delivery_identity"` 为 `2 passed`；`test_multi_goal_result_binding.py -k "independent_permission_denial or failed_predecessor or partial_permission"` 为 `2 passed`。运行目录分别为 `.tmp/verification/supervisor-mainline/cross-exit-plan-current`、`.tmp/verification/supervisor-mainline/cross-exit-presentation-current` 和 `.tmp/verification/supervisor-mainline/cross-exit-permission-current`。
- 本批只增加可复查验证证据，没有修改生产代码、配置、冻结答案或环境；未重复 Windows 异步 `socketpair` 阻断场景。
- 这些结果增强了前端/API/历史投影的合同证据，但仍不替代完整 `run_chat_stream → Run → SSE → Server Memory/History → Frontend` 混合运行收据，也没有改变真实复杂 RAG 收益、真实模型成本和人工切换评审仍未证明的结论。总体估计按验收矩阵保守保持约 **75%**，目标保持 `active`，建议仍为“保留试验入口”。

## 2026-11-18 主任务完成审计与两个最小接缝

- 审计确认补查 finalization 原先存在跨中断窗口：`commit_supplement()` 先闭合内存状态，再由外部回调单独写 Run。现改为先构造完整 finalization snapshot，并通过 `persist_finalization` 回调提交；回调失败时不清除 supplement，也不发布内存终态，恢复可安全重试而不会把未持久化状态误认为已完成。
- `test_supervisor_supplement_ingress.py -k registered_supplement` 现覆盖模拟持久化中断后的旧状态保留、成功提交、restore 后复用 Delivery；命令结果为 `1 passed`。受影响模块 `py_compile` 和 `git diff --check` 通过。
- 展示复用选择点新增可选 `source_revalidator`，API 复用现有 `ConversationKnowledgeAccess` 对知识库引用做当前文档权限复核；缺少 `file_id` 的知识引用 fail closed。新增定向测试 `test_presentation_reuse_applies_current_source_revalidation`，展示复用测试结果为 `4 passed`。
- Server Memory 现在随 AnswerView 保存 `presentation-access-binding.v1`，绑定原始 actor/session、authorization revision、release、data profile、capability registry 和 source binding 版本；复用时使用当前 QueryEnvelope 逐项复核。缺失 binding、身份变化或任一运行/source 版本变化均 fail closed。业务 `db_row`/`analytics_snapshot` 不再依赖裸历史 AnswerView 绕过当前边界。
- 旧历史没有该 binding 时会回到普通路径，不会误报为“展示复用成功”；展示复用开关继续默认关闭，仍需真实混合运行证据和 owner 的切换评审。
- 新增同一 Goal 的离线补查配对收据：`.tmp/verification/supervisor-rag-supplement-paired/offline-receipt.json`。它证明 parent 缺项、supplement 新事实、累计 Evidence、Analysis/Delivery hash 和 parent 不可变；收据明确保留 `formal_real_rag_benefit_proven=false`。
- 本批未处理无关系统 Bug、Windows `socketpair`、真实模型/网络/业务系统；总体估计保守保持约 **75%**，目标保持 `active`，建议仍为“保留试验入口”。

## 2026-11-18 当前工作树前端类型复验

- 当前工作树执行 `npx vue-tsc --noEmit -p tsconfig.json` 通过；该结果只证明前端类型合同可编译，不扩大为浏览器或真实 API 运行证据。

## 2026-11-18 两个最小接缝当前工作树复验

- finalization 接缝：`pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k registered_supplement --basetemp .tmp/verification/supervisor-mainline/finalization-current`，结果 `1 passed`；覆盖持久化中断时保留旧状态、成功提交、restore 后复用 Delivery、篡改绑定拒绝和迟到补查拒绝。
- 展示复用接缝：`pytest -q apps/api/app/tests/test_presentation_delivery_reuse.py --basetemp .tmp/verification/supervisor-mainline/presentation-revalidation-current-rerun` 为 `3 passed`；`pytest -q apps/api/app/tests/test_presentation_reuse.py --basetemp .tmp/verification/supervisor-mainline/presentation-source-revalidation-current` 为 `4 passed`。两份当前工作树测试合计覆盖默认关闭、身份重绑定、API 不进入 `run_chat_stream`、同会话/身份/终态筛选和撤权来源复核。
- `chat.py`、`ConversationKnowledgeAccess`、展示复用实现及两个展示复用测试文件 `py_compile` 通过；文档 `git diff --check` 通过。测试出现既有 Pydantic warning，但没有失败断言。
- 本批确认的是当前工作树接缝实现，不改变完整异步主链、真实复杂 RAG 收益和正式切换评审的未证明边界。

## 2026-11-18 交付包 B 当前工作树复验

- 当前工作树复跑 `pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k registered_supplement --basetemp .tmp/verification/supervisor-delivery-b/current-registered`，结果 `1 passed`；覆盖 parent Evidence 不可变、typed gap、bounded supplement、累计 Evidence V8、Analysis V8、Delivery V7、material finalization、restore、篡改拒绝、迟到结果拒绝和重复 receipt 复用。
- 当前工作树复跑 `pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k "finalization_binding or revalidate_goal_knowledge_scope or current_access_revocation" --basetemp .tmp/verification/supervisor-delivery-b/current-contract`，结果 `4 passed`；撤权发生在新检索前时没有产生新的检索副作用。
- 当前工作树复跑 `pytest -q apps/api/app/tests/test_knowledge_agent_materials.py -k material_v2_persists_and_restores_parent_analysis_request --basetemp .tmp/verification/supervisor-delivery-b/current-material`，结果 `1 passed`；`python -m py_compile` 和 `git diff --check` 通过。
- 本次没有新增生产代码：交付包 B 所需接缝已在当前工作树存在，继续改动会进入外围问题。仍未证明完整 `run_chat_stream → Run → SSE → Server Memory/History → Frontend` 的补查后运行收据、真实 source version 变化的端到端恢复、真实复杂 RAG 增益和正式人工切换条件；目标保持 `active`，当前建议仍为“保留试验入口”。

## 2026-11-18 补查 v1 parent 实际 run_chat_stream 闭环

- 沿真实调用链复验后发现两个主功能接缝：`finish_supplement_delivery()` 的 parent schema 门禁遗漏已支持的 `goal-analysis-request.v1`；同一分支还引用了原始交付路径局部变量 `fact_partial`，实际进入补查 Analysis 会失败。
- 最小修复位于 `apps/api/app/application/conversation/chat_service.py`：允许 v1 parent 进入累计 Evidence V8 → Analysis V8；在补查分支基于修订后的 Evidence status 和原 Goal 重新计算 `supplement_fact_partial`，不复用失效局部状态。
- 回归夹具在 `apps/api/app/tests/test_supervisor_supplement_ingress.py` 增加真实 `run_chat_stream` 补查消费，验证 v1 parent 实际完成 V8 Analysis、V7 Delivery request hash 绑定、material finalization 和 Done 事件；命令 `pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k registered_supplement --basetemp .tmp/verification/supervisor-delivery-b/current-v1-run-chat-final`：`1 passed`。原始收据：`.tmp/verification/supervisor-delivery-b/current-v1-run-chat-final.json`。
- 保护回归继续通过：`pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k "finalization_binding or revalidate_goal_knowledge_scope or current_access_revocation" --basetemp .tmp/verification/supervisor-delivery-b/current-v1-contract-final`：`4 passed`；`pytest -q apps/api/app/tests/test_knowledge_agent_materials.py -k material_v2_persists_and_restores_parent_analysis_request --basetemp .tmp/verification/supervisor-delivery-b/current-v1-material-final`：`1 passed`；受影响文件 `python -m py_compile` 和 `git diff --check` 通过。
- 该批把补查闭环从“合同/人工拼接证明”推进到“真实 `run_chat_stream` 补查消费已证明”，但仍不覆盖完整 `Run → SSE → Server Memory/History → Frontend` 混合收据、真实 source version 变化端到端恢复、真实复杂 RAG 收益、真实模型成本和正式切换评审。目标保持 `active`，总体估计约 **79%**，建议仍为“保留试验入口”。

## 2026-11-18 补查执行器恢复验证边界

- 尝试复跑 `test_supervisor_knowledge_supplement.py` 的来源版本变化、重复派发、未持久化未知窗口和共享预算场景；当前共享环境在收集阶段因 `langchain.agents` 导入缺少 `langchain_core.pydantic_v1` 失败，未进入测试断言。本次不安装/升级依赖，不把环境失败归因于补查生产代码。
- 固定 Deep Agents 场景 `test_supervisor_knowledge_chain.py` 在当前环境被 `pytest.importorskip("deepagents")` 跳过；该结果只说明共享环境没有可用 Deep Agents 运行时，不能替代产品验证。
- 已完成的直接 `run_chat_stream` 补查闭环、finalization/撤权合同和 material v2 恢复证据保持有效；剩余主线工作是获得跨 `BoundedChatAgent → Run → SSE → Server Memory/History → Frontend` 的运行收据，并完成真实复杂 RAG 收益对照。
## 2026-11-18 Supervisor mainline acceptance receipt

- Added `apps/api/app/tests/test_supervisor_mainline_acceptance.py` as a single synchronous acceptance entry. It reuses the existing governed sales/logistics fixture and existing Run/Progress/History projections; it does not add a second orchestration path.
- Verified with `pytest -q apps/api/app/tests/test_supervisor_mainline_acceptance.py --basetemp .tmp/verification/supervisor-mainline/mainline-acceptance-current`: `1 passed`.
- Receipt: `.tmp/verification/supervisor-mainline/mainline-acceptance-receipt.json`. It records `SupervisorTaskPlan -> Execution -> Evidence -> Analysis -> Delivery -> Run -> Progress -> History`, one shared `plan_hash`, the sales result hash bound into the logistics dependency, and completed delivery status.
- This advances the main-task implementation evidence. It does not claim full asynchronous `run_chat_stream`/HTTP/SSE/browser execution, real-system sales/logistics validation, or real complex-RAG benefit. Overall estimate remains conservatively **75%**; goal remains `active`; recommendation remains **保留试验入口**.

## 2026-11-18 Supervisor mainline audit boundary

- A separate call-chain audit checked `bounded_chat_agent.py`, `chat_service.py`, `bounded_agent_online.py`, `server_memory_service.py`, and `api/chat.py`. It found no remaining production-code seam required by the current Supervisor goal; the implementation continues through the single `Query Routing -> Execution -> Evidence -> Analysis -> Delivery` chain.
- The remaining gap is evidence, environment, or authorization: complete asynchronous `run_chat_stream -> Run -> SSE -> Server Memory/History -> frontend` execution, real complex-RAG benefit pairing, and real model/embedding/source-cost evidence.
- Do not add another orchestration path or another local fix for these gaps. Keep the goal `active`, keep the experimental entry, and move the remaining items through the acceptance and authorization checklist.

## 2026-11-18 交付包 B 当前重跑收据

- 当前工作树重跑 `pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k registered_supplement --basetemp .tmp/verification/supervisor-delivery-b/current-rerun-registered`，结果 `1 passed`；覆盖 parent Evidence 不可变、typed gap、bounded supplement、累计 Evidence V8、Analysis V8、Delivery V7、material finalization、restore、篡改/迟到拒绝和重复 receipt 复用。
- 当前工作树重跑 `pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k "finalization_binding or revalidate_goal_knowledge_scope or current_access_revocation" --basetemp .tmp/verification/supervisor-delivery-b/current-rerun-contract`，结果 `4 passed`；撤权在新检索前发生时没有产生新的检索副作用。
- 当前工作树重跑 `pytest -q apps/api/app/tests/test_knowledge_agent_materials.py -k material_v2_persists_and_restores_parent_analysis_request --basetemp .tmp/verification/supervisor-delivery-b/current-rerun-material`，结果 `1 passed`；材料 v2 的 parent Analysis request 恢复合同保持有效。
- 当前工作树重跑 `pytest -q apps/api/app/tests/test_supervisor_task_plan.py -k "supervisor_run_progress_sse_and_history_keep_one_plan_binding or server_memory_projects_persisted_plan_without_progress_snapshot" --basetemp .tmp/verification/supervisor-mainline/current-rerun-cross-exit`，结果 `2 passed`；Run、Progress、SSE 投影和历史结果继续绑定同一 Supervisor plan。
- 本次未增加生产代码；只补充本收据。既有 Pydantic serializer/deprecation warnings 不影响断言。交付包 B 的未证明边界仍是完整 `BoundedChatAgent → Run → SSE → Server Memory/History → Frontend` 混合补查收据、真实 source version 变化端到端恢复、真实复杂 RAG 增益及正式人工切换评审；目标保持 `active`，建议仍为“保留试验入口”。

## 2026-11-18 主链出口扩大验证

- `pytest -q apps/api/app/tests/test_chat_api.py -k "agent_run or stream or history or progress" --basetemp .tmp/verification/supervisor-mainline/current-chat-api` 结果为 `12 passed`，说明当前 API 聊天出口的相关进度、流式和历史定向合同保持通过。
- `pytest -q apps/api/app/tests/test_bounded_agent_online.py --basetemp .tmp/verification/supervisor-mainline/current-bounded-online` 结果为 `30 passed, 1 failed`；失败用例是 `test_authorization_failure_before_start_releases_background_job`，授权异常发生在 attempt 建立前，当前状态仍为 `accepted` 而用例期望 `failed`。该问题属于既有 Online 状态收口接缝，未修改，不能作为补查 Evidence 主链通过或失败的证据。
- `test_bounded_supervisor_run.py` 和 `test_bounded_knowledge_loop.py` 在收集阶段均因共享环境缺少 `langchain_core.pydantic_v1` 阻断，未进入产品断言；本次未安装、升级依赖或修改共享环境。
- 本批新增了跨出口验证边界，但仍未证明完整补查后的 `BoundedChatAgent → Run → SSE → Server Memory/History → Frontend` 混合收据；目标保持 `active`，建议仍为“保留试验入口”。

## 2026-11-18 权限拒绝终态接缝修复

- 复核确认 `bounded_agent_online.execute()` 在授权检查发生于 attempt 建立前时，仍以新 attempt 号调用 `finalize()`，导致 `AGENT_ATTEMPT_CHANGED` 抑制失败终态提交，Run 保持 `accepted`。这是权限拒绝状态无法正确落盘的主链控制面缺口。
- 最小修复位于 `apps/api/app/application/orchestration/bounded_agent_online.py`：增加 `attempt_started` 标记；只有成功写入 running/recovering attempt 后才使用 attempt CAS，授权前失败允许用原 Run 状态完成 failed 收口。未改变业务工具、权限判定或恢复策略。
- 定向回归 `pytest -q apps/api/app/tests/test_bounded_agent_online.py::test_authorization_failure_before_start_releases_background_job --basetemp .tmp/verification/supervisor-mainline/current-online-auth-fixed`：`1 passed`；`python -m py_compile apps/api/app/application/orchestration/bounded_agent_online.py`：通过。
- 目标集整文件复跑随后出现多项 `AgentRunStore` 临时目录缺失，失败发生在 `store.bind()` 的文件创建阶段，未进入 `execute/finalize`；本次不把该夹具/环境问题归因于接缝修复，也未继续扩大修复范围。

## 2026-11-18 固定候选环境同步验证

- 固定候选环境 `.tmp/verification/sv-b/env` 执行 `test_bounded_supervisor_run.py -m "not anyio"`，结果 `6 passed`；覆盖运行器绑定、开关切换、紧急停用和恢复入口的同步合同。
- 同一固定环境执行 `test_bounded_knowledge_loop.py -m "not anyio"`，结果 `4 passed`；覆盖知识候选边界、权限前置和历史投影的同步合同。
- 固定环境执行完整 Supervisor 核心集时连续超过两分钟无输出，随后按已知 Windows `socketpair` 阻断停止；该结果不计为产品通过或产品失败，也没有修改依赖或共享环境。
## 2026-11-18 主任务定向审计（finalization / presentation reuse）

- `KnowledgeAgentExchange.commit_supplement()` 先构造完整 finalization snapshot，再调用 `persist_finalization()`，成功后才发布内存终态；新增回归覆盖“持久化回调已写入、随后进程中断”的恢复路径，恢复对象直接复用已绑定 Delivery，`supplement` 不会再次触发 Analysis/Delivery。
- `api/chat.py` 的展示复用入口同时校验 `presentation-access-binding.v1`、actor/session、`authorization_revision`、release、data profile、capability registry 和 `source_binding_version`；知识库 Citation 继续通过 `ConversationKnowledgeAccess.permits_documents()` 做当前文档权限复核；绑定缺失或变化时回退普通主链。
- 当前审计未发现需要追加生产代码的主功能缺口，也未新增平行编排。验证命令：`pytest -vv -s apps/api/app/tests/test_supervisor_supplement_ingress.py -k registered_supplement --basetemp .tmp/verification/supervisor-mainline/audit-process-interrupt-debug`，测试本体 `1 passed`；进程结束仍受已知 Windows AnyIO/socketpair 清理阻断影响。展示复用定向测试此前 `8 passed`。
- 下一步需要外部授权/条件：完整 `run_chat_stream -> Run -> SSE -> Server Memory/History -> Frontend` 混合收据、真实复杂 RAG 收益对照，以及真实模型/embedding/业务来源的成本和耗时证据；当前建议保持 `active`，保留试验入口。
- `apps/web` 当前工作树跨出口定向回归：`npm test -- --run src/stores/chat.delivery-view.test.ts src/stores/chat.error-delivery.test.ts src/stores/chat.execution-progress.test.ts src/stores/chat.server-memory.test.ts src/stores/chat.lifecycle.test.ts src/stores/dialogue.business.test.ts src/utils/sseParser.supervisor.test.ts src/utils/sseParser.progress.test.ts`，结果为 `8 passed, 147 passed`。
- 后端当前工作树定向回归：`pytest -q apps/api/app/tests/test_supervisor_mainline_acceptance.py apps/api/app/tests/test_supervisor_task_plan.py -k "mainline or state_projection or partial_permission_projection or run_view_projects_plan or server_memory_projects_persisted_plan_without_progress_snapshot or supervisor_run_progress_sse_and_history_keep_one_plan_binding"`，命令退出码为 `0`；覆盖 Supervisor 主计划、Run/Progress/SSE/History 投影和部分权限交付。
- 该批次增强了跨出口合同证据，但仍没有把替身事件提升为真实 HTTP/SSE/浏览器混合运行证明，也没有产生真实复杂 RAG 收益、模型/embedding 成本或业务系统耗时证据。
- 冻结 RAG 守门当前工作树复验：`pytest -q apps/api/app/tests/test_chat_api.py::test_chat_stream_routes_document_question_to_rag_with_safe_citations apps/api/app/tests/test_chat_service.py::test_multi_question_produces_labeled_sections_and_merged_citations apps/api/app/tests/test_chat_api.py::test_chat_stream_hybrid_runs_doc_and_db_paths apps/api/app/tests/test_chat_api.py::test_chat_stream_document_question_without_evidence_refuses_with_empty_citations --basetemp .tmp/verification/supervisor-mainline/current-frozen-rag-guards`，`4 passed`。这证明既有 RAG/混合路由、引用和拒答守门保持通过，不等于补查带来真实收益。
- 新增离线跨出口回放接缝：`apps/api/app/tests/test_supervisor_mainline_acceptance.py` 在生成当前 Supervisor 主线 `ExecutionTaskProgressV2` 和 Delivery 文本后写出 `.tmp/verification/supervisor-mainline/cross-exit-sse-replay/supervisor-mainline-replay.json`；前端 `sseParser.supervisor.test.ts` 通过 `SUPERVISOR_SSE_EVIDENCE_DIR` 读取同一收据，正确完成 SSE 解析、分块一致性、终态后迟到事件拒绝和 Chat 投影。
- 验证命令：`pytest -q apps/api/app/tests/test_supervisor_mainline_acceptance.py --basetemp .tmp/verification/supervisor-mainline/current-cross-exit-backend-replay` 为 `1 passed`；`SUPERVISOR_SSE_EVIDENCE_DIR=...\\.tmp\\verification\\supervisor-mainline\\cross-exit-sse-replay npm test -- --run src/utils/sseParser.supervisor.test.ts` 为 `1 file / 12 passed`。
- 该收据证明同一后端生成的 Progress/Delivery 事件可被前端解析并保持终态语义；它仍是离线替身回放，不等于真实 HTTP 连接、浏览器渲染或真实复杂 RAG 收益。
 
## 2026-11-18 主任务推进：销售→物流异步主链闭合

- 仅处理主任务关键接缝，未继续修复无关系统问题。定位到业务 Goal 已完成但 Delivery 适配失败：`project_goal_composite_answer_view()` 将数据库 Citation 投影为 `CitationItemV2` 时缺少 `evidence_id`；现已在唯一适配处按业务 Analysis 的 `evidence_ids` 与 Citation 顺序绑定，保留原有 Evidence/Analysis/Delivery 主链。
- 修复阻断分支的 Todo 投影错误：依赖失败导致的 `blocked` Goal 不再暴露结果哈希，符合 `SupervisorGoalStateProjectionV1` 的状态合同。
- 固定候选环境回归：`pytest -q apps/api/app/tests/test_supervisor_lf_chain.py --basetemp .tmp/verification/supervisor-mainline/async-lf-full-after-state-fix -o faulthandler_timeout=45 --disable-warnings`，`13 passed`。覆盖匹配、空销售、物流失败、撤权、重复调用、乱序、恢复、来源变化、权限拒绝、命名专业子 Agent 和无进展停止。
- 交叉回归：`pytest -q apps/api/app/tests/test_supervisor_knowledge_chain.py --basetemp .tmp/verification/supervisor-mainline/async-knowledge-after-lf-fix -o faulthandler_timeout=45 --disable-warnings`，`18 passed`。证明本批业务 Delivery/状态投影修改没有破坏知识主链。
- 当前主任务进度按“已实现且有运行证据的主链能力”保守更新为 **约 82%**；长期目标保持 `active`。这不是完成声明：完整 HTTP/SSE/Server Memory/History/Frontend 混合运行、真实复杂 RAG 收益配对、真实模型/Embedding 成本与耗时、正式人工确认仍未闭合。
- 当前建议：**保留试验入口**。不进入正式人工切换评审，直到剩余硬门槛取得对应证据或明确授权。

## 2026-11-18 跨出口回归收口

- 前端 Supervisor 交付、错误、执行进度、Server Memory、生命周期、业务对话和 SSE 解析定向回归：`npm test -- --run src/stores/chat.delivery-view.test.ts src/stores/chat.error-delivery.test.ts src/stores/chat.execution-progress.test.ts src/stores/chat.server-memory.test.ts src/stores/chat.lifecycle.test.ts src/stores/dialogue.business.test.ts src/utils/sseParser.supervisor.test.ts src/utils/sseParser.progress.test.ts`，`8 files / 147 passed`。
- 后端既有 `test_chat_api.py -k "agent_run or stream or history or progress"` 在固定环境长时间无输出后停止，未将其计为产品失败或通过；该运行边界与已记录的 Windows AnyIO/socketpair 阻断一致，保留原始命令和边界，不修改共享环境。
- 当前已形成的可审查证据为：销售→物流异步 `13 passed`、知识 Supervisor 主链 `18 passed`、主线 Run/Progress/SSE/History 单计划定向回归通过、前端跨出口 `147 passed`。尚缺完整真实 HTTP/SSE/Server Memory/History/Frontend 混合运行收据、真实复杂 RAG 收益配对和真实模型/Embedding 成本耗时证据。

## 2026-11-18 在线运行器同步回归边界

- `pytest -q apps/api/app/tests/test_bounded_agent_online.py -m "not anyio"` 收集到 `6 passed / 4 failed`。4 个失败均发生在 `AgentRunStore.bind()` 写隔离测试临时目录的 `FileNotFoundError`，未进入 Supervisor 业务执行或断言；不作为产品通过或产品缺陷证据。
- 未修改存储逻辑、共享环境或测试夹具。在线运行器的异步路径仍保留 Windows AnyIO/socketpair 运行边界；主任务已通过的销售→物流、知识链、主线状态投影和前端 SSE 收据不受该边界推翻。

## 2026-11-18 短路径 IOCP 异步验收突破

- 使用验证专用临时 launcher `E:\TraeWorkStation\enterprise-rag-v2\.tmp\verification\supervisor-async-env-research-20261118\run_udp_pytest_short.py`，仅在 launcher 进程内替换 asyncio self-pipe，并通过 audit hook 禁止外部网络、子进程和验证目录外写入；未修改生产代码、共享环境或依赖。
- 完整销售→物流异步矩阵：`UDP_TEST_MODE=full .tmp/verification/sv-b/env/Scripts/python.exe .tmp/verification/supervisor-async-env-research-20261118/run_udp_pytest_short.py`，原始日志 `E:\TraeWorkStation\enterprise-rag-v2\.tmp\verification\sv-short\pytest.log`，结果 `12 passed in 72.20s`，JUnit `errors=0 failures=0 skipped=0 tests=12`。
- 覆盖匹配、空销售、物流失败、撤权、重复销售、乱序、销售后恢复、来源变化、权限拒绝、命名专业子 Agent 和无进展停止；实际链路为 `BoundedChatAgent.stream → run_chat_stream → Supervisor Run → 销售 Goal → 物流 Goal → task_progress/SSE journal → done → API get_run/events/history`。
- 该矩阵直接调用 `BoundedChatAgent.stream`，因此没有经过 `bounded_agent_online.execute()` 的最终化包装；其 Run manifest 仍为 `accepted` 属于测试入口边界，不能用来证明在线 wrapper 的终态。在线 wrapper 的异步终态仍需单独收据。
- 在线 wrapper 定向回归已补充：`UDP_TEST_MODE=online .tmp/verification/sv-b/env/Scripts/python.exe .tmp/verification/supervisor-async-env-research-20261118/run_udp_pytest_short.py`，`test_submit_binds_runner_once_and_replays_after_flag_change` `1 passed`。该测试证明 runner pin、切换开关后的 replay 和 finalize，但 invoke 使用合成流；仍不等同于真实业务 Supervisor stream 经在线 wrapper 的端到端收据。

## 2026-11-18 主任务完成审计：finalization / 展示复用 / HTTP-SSE 接缝

- 本轮只检查仍影响 Supervisor 总目标的三类生产性缺口，未修改生产代码、未处理 Windows `socketpair`、未调用真实模型、网络或业务系统。
- `KnowledgeAgentExchange.commit_supplement()` 已先构造并持久化带 `supplement_batch_hash`、累计 `evidence_view_hash`、新 `analysis_request_hash`、`delivery_request_hash` 的 finalization snapshot，持久化成功后才发布内存终态；`restore()` 发现 finalization 后直接复用绑定 Delivery。定向回归 `pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k "registered_supplement or finalization_binding or revalidate_goal_knowledge_scope or current_access_revocation" --basetemp .tmp/verification/supervisor-mainline/audit-finalization`：`5 passed`。
- `api/chat.py` 的展示复用只在 `presentation-access-binding.v1` 哈希有效且 actor/session、`authorization_revision`、release、data profile、capability registry、source binding 一致时进入；知识引用另经 `ConversationKnowledgeAccess.permits_documents()` 当前权限复核，失败回退主链。定向回归 `pytest -q apps/api/app/tests/test_presentation_reuse.py apps/api/app/tests/test_presentation_delivery_reuse.py --basetemp .tmp/verification/supervisor-mainline/audit-presentation`：`8 passed`。
- 现有 FastAPI `TestClient` 已可复用为离线 HTTP/SSE 接缝，未新增平行编排；定向回归 `pytest -q apps/api/app/tests/test_chat_api.py -k "chat_stream_enabled_returns_sse_events_in_order or chat_response_mode_stream_overrides_non_stream or chat_stream_routes_document_question_to_rag_with_safe_citations or chat_stream_hybrid_runs_doc_and_db_paths or chat_stream_document_question_without_evidence_refuses_with_empty_citations" --basetemp .tmp/verification/supervisor-mainline/audit-http-sse`：`5 passed`。
- 审计结论：当前工作树没有发现本轮范围内需要继续修复的 Supervisor 主功能缺口；继续修改会进入重复防护或外部运行证据建设，不再新增生产接缝。目标保持 `active`，总体估计保持约 **82%**，建议保持 **保留试验入口**。
- 未闭合事项转为外部授权/证据需求：完整 `run_chat_stream -> Run -> SSE -> Server Memory/History -> Frontend` 混合收据、同一真实来源范围的复杂 RAG 增益对照，以及真实模型/embedding/业务来源的调用次数、耗时和成本。取得这些授权前不调用真实系统、不自动切换正式入口。

## 2026-11-18 验收矩阵口径收口

- 更新 `docs/reports/2026-11-18-supervisor-acceptance-matrix/report.md`，将过时的 75% 统一为当前保守口径约 82%，并补入当前工作树补查、material v2、主计划投影和 `py_compile` 复跑结果。
- 运行 `python docs/reports/2026-11-18-supervisor-rag-gap-baseline/audit_offline.py --check`：`network_calls=0`、`model_calls=0`、`business_system_calls=0`，`same_goal_supplement_benefit_comparison=false`；离线审计明确保留复杂 RAG 收益未证明结论。
- 本批只更新可审查交付材料，没有新增生产编排、没有安装依赖、没有修改共享环境；目标保持 `active`，建议保持 **保留试验入口**。
- 新增 `docs/reports/2026-11-18-supervisor-acceptance-matrix/authorization-request.md`，把剩余工作分为 A 离线混合出口、B 同一 Goal 复杂 RAG 配对、C 真实模型/embedding/来源成本验证，明确输入范围、预算、停止条件和安全回退；当前 A/B 可在现有离线授权内继续，C 未授权。

## 2026-11-18 A 类离线混合出口补查回放

- 在现有 `test_supervisor_supplement_ingress.py::test_registered_supplement_keeps_each_receipt_and_reenters_original_evidence_ingress` 中复用已经跑通的 `run_chat_stream` 补查事件，新增 `.tmp/verification/supervisor-mainline/supplement-cross-exit/supervisor-supplement-replay.json`；回放绑定 parent Evidence、cumulative Evidence V8、Analysis V8、Delivery V7、Delivery projection 和 finalization 哈希。
- 后端命令 `pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k registered_supplement --basetemp .tmp/verification/supervisor-mainline/supplement-cross-exit-backend-final2`：`1 passed`。回放包含 11 个事件，首事件为 `start`，末事件为 `done`。
- 前端使用同一收据运行 `$env:SUPERVISOR_SSE_EVIDENCE_DIR=...; npm test -- --run src/utils/sseParser.supervisor.test.ts`：`1 file / 12 passed`，覆盖整块、按事件、按字节和 LF/CRLF 分块、终态后迟到事件、Chat 投影和取消。
- 前端测试启动时报告一次既有 `WebSocket server error: Port is already in use`，但该用例全绿且未依赖该端口；归类为环境提示，不作为产品失败或通过依据。
- 本批只新增测试回放收据，没有新增生产编排；目标保持 `active`，总体估计仍约 **82%**。真实复杂 RAG 收益配对和真实模型/embedding/来源成本仍未证明。

## 2026-11-18 离线 HTTP/SSE Supervisor 桥接收据

- 新增 `apps/api/app/tests/test_supervisor_http_sse_bridge.py`，复用真实 FastAPI `/api/chat`、`bounded_agent_online.submit()`、Run Store 和 SSE observer；上游仅使用确定性的本地流替身，不绕过生产入口、不调用真实模型或业务系统。
- 当前工作树验证命令：`pytest -q apps/api/app/tests/test_supervisor_http_sse_bridge.py --basetemp .tmp/verification/supervisor-mainline/http-sse-bridge-test-rerun`，结果 `1 passed`；`python -m py_compile apps/api/app/tests/test_supervisor_http_sse_bridge.py` 和 `git diff --check` 通过。
- 原始收据：`.tmp/verification/supervisor-mainline/http-sse-bridge/supervisor-http-sse-receipt.json`。收据确认 runner 为 `deep-agents-supervisor.v1`，同一 Run 持久化并通过 HTTP/SSE 观察到 `start -> task_progress -> answer_view -> answer_delta -> done`，最终状态为 `completed`。
- 该收据补齐离线 HTTP → Run → SSE 证据，但不等于真实 Supervisor 模型执行、Server Memory/History/Frontend 混合运行或复杂 RAG 收益；总体估计仍保守保持约 **82%**，目标保持 `active`，建议保持 **保留试验入口**。

## 2026-11-18 真实异步 Run 到前端 SSE 回放

- 使用验证专用 IOCP launcher 在短路径 `.tmp/verification/sv-short` 下实际运行 `test_supervisor_lf_chain.py -k "test_supervisor_one_plan_sales_receipt_drives_logistics and matched"`，结果 `1 passed, 11 deselected in 18.33s`；原始 Run journal 包含 32 个事件，runner 为 `deep-agents-supervisor.v1`，销售 Goal 与物流 Goal 均完成并产生一个终态 `done`。
- 从该真实 `BoundedChatAgent.stream → run_chat_stream → Run → task_progress/SSE journal` 收据生成 `.tmp/verification/supervisor-mainline-cross-exit/real-run-replay.json`，补入入口 `start` 后共 33 个事件，末事件为 `done`。
- 前端使用同一份真实运行事件回放执行 `SUPERVISOR_SSE_EVIDENCE_DIR=... npm test -- --run src/utils/sseParser.supervisor.test.ts`，结果 `1 file / 12 passed`；覆盖整块、按事件、按字节、LF/CRLF 分块、终态后迟到事件、Chat 投影和取消。
- 原始前端日志为 `.tmp/verification/supervisor-mainline-cross-exit/frontend-sse-parser.log`，退出码为 `0`。这把真实异步 Run 事件推进到前端 parser，但仍不是浏览器真实连接，也没有证明真实模型/业务系统调用。
- 该批没有修改生产代码、共享环境或依赖；总体估计仍约 **82%**，目标保持 `active`，建议保持 **保留试验入口**。剩余硬门槛仍是同一 Goal 的复杂 RAG 真实收益配对和真实模型/embedding/来源成本证据。

## 2026-11-19 在线 Runner 主链状态收口

- 在线 Runner 验证夹具先因隔离审计禁止读取仓库 `.env` 失败；夹具改为注入 `FeatureFlags(_env_file=None)`，未读取真实凭据，未修改生产配置。
- 修复主链状态投影缺口：`apps/api/app/application/orchestration/supervisor_task_plan.py` 的当前阶段 `status="completed"` 现在投影为 `completed`，不再错误落为 `running`；新增 `test_state_projection_marks_current_completed_phase_completed` 回归。
- 定向回归：`pytest -q apps/api/app/tests/test_supervisor_task_plan.py -k "current_completed_phase or state_projection_preserves_answer_view" --basetemp .tmp/verification/supervisor-mainline/status-projection-regression`，结果 `5 passed`。
- 在线 Runner 收口命令：`UDP_TEST_MODE=online_lf .tmp/verification/sv-b/env/Scripts/python.exe .tmp/verification/supervisor-async-env-research-20261118/run_udp_pytest_short.py`，结果 `pytest exit=0`。
- 原始收据：`.tmp/verification/sv-short/online-lf-receipt.json`。同一 Run 的 `status=completed`、`execution_progress.status=completed`、Evidence/Analysis/Delivery 均为 `completed`，销售与物流两个 Goal 均为 `completed`，runner 为 `deep-agents-supervisor.v1`，journal `35` 事件。
- 这批只修复一个直接影响主任务验收的状态投影规则；没有扩展系统 Bug 修复面。总体估计上调为保守约 **84%**，目标保持 `active`，建议仍为**保留试验入口**。真实复杂 RAG 收益配对、真实模型/embedding/来源成本和正式人工切换仍未证明。

## 2026-11-19 状态投影修复后的业务主链回归

- 使用同一隔离 IOCP launcher 重跑 `test_supervisor_lf_chain.py` 全部参数化场景：`12 passed in 57.66s`。
- 覆盖 matched、empty sales、物流失败、交付时撤权、简单任务、重复销售、乱序、销售后恢复、来源变化、权限拒绝、命名专业子 Agent 和无进展停止。
- 该回归确认状态投影修复没有改变销售回执绑定物流输入、取消/恢复、迟到结果拒绝和部分交付语义；没有新增生产编排或环境修改。
- 进度仍按约 **84%** 保守记录；剩余缺口仍是同一 Goal 的真实复杂 RAG 收益配对、真实模型/embedding/来源成本，以及正式人工切换评审。

## 2026-11-19 Server Memory/History 跨出口复验

- 复用既有 `test_supervisor_task_plan.py` 跨出口合同测试，未新建平行流程：`pytest -q apps/api/app/tests/test_supervisor_task_plan.py -k "supervisor_run_progress_sse_and_history_keep_one_plan_binding or server_memory_projects_persisted_plan_without_progress_snapshot" --basetemp .tmp/verification/supervisor-mainline/current-server-memory-history`，结果 `2 passed`。
- 该结果确认同一 Supervisor plan hash 可穿过 Run/TaskProgress/SSE、Server Memory 和历史投影；当前状态投影修复未破坏原有单计划绑定。
- 这批仍未调用真实模型、embedding、网络或业务系统；总体仍约 **84%**，建议保持**保留试验入口**。

## 2026-11-19 冻结 RAG 材料可用性复核

- 复核 `.tmp/verification/sv-rag-offline/actual-r2-vector-r1/test_real_r2_query_full_publis0/actual-r2-replay-observed.json` 和 `.tmp/verification/sv-rag-offline/http-r1/` 的冻结产物：当前可审查内容包括 release/index/embedding 指纹、document/chunk hash、检索排名和访问拒绝结果。
- 当时冻结产物没有对应的原文文本或完整 parent/supplement 配对收据；现已补充当前活动 Release 的 source-backed 配对收据 `.tmp/verification/supervisor-mainline/real-source-supplement-paired/receipt.json`。原有 `offline-receipt.json` 仍明确标记 `execution_mode=offline_synthetic`、`formal_real_rag_benefit_proven=false`，历史结论继续保留。
- 新收据证明同一活动 Release、同一文档和同一 revision 下的 bounded supplement 能补进原文支持的关键事实，并记录 `retrieval_calls=2`、`model_calls=0`、`embedding_calls=0`、`network_calls=0`、`business_system_calls=0`；它仍未闭合运行时 Evidence V8 → Analysis V8 → Delivery V7，也不能替代真实模型/embedding/来源成本验证。

## 2026-11-19 主任务优先执行调整

- 按负责人要求，Supervisor 主功能链、专业子 Agent、受控 Skill、销售→物流、补查→Evidence→Analysis→Delivery、恢复、部分交付及跨出口验收列为当前优先收口事项。
- 从本条起暂停与主任务无直接关系的系统性 Bug 修复、环境修复和重复防护扩展；已记录的失败继续保留，等待主任务交付后集中处理。
- 当前实现阶段按约 **84%** 记录；代码主链已进入收口，剩余工作优先形成主任务验收证据和授权申请，不以修复数量增加作为进度。
- 当前仍保持 `active`，建议保持**保留试验入口**。虽然已取得当前活动 Release 的 source-backed 原文配对，但尚未取得运行时 Evidence V8 → Analysis V8 → Delivery V7 闭环或真实模型/embedding/来源授权；因此不虚构正式复杂 RAG 收益，也不标记目标完成。

## 2026-11-19 最终交付收口

- 本批只审查并补充最终交付材料，未修改生产代码、共享配置、依赖、冻结答案、历史失败记录或回退资产。
- `docs/reports/2026-11-18-supervisor-acceptance-matrix/report.md` 已同步当前约 **84%** 口径，并补入隔离候选版本、三个 Supervisor 相关开关、正常关闭/紧急停用/安全回退和最新人工建议。
- `docs/reports/2026-11-18-supervisor-acceptance-matrix/authorization-request.md` 已更新 A/B/C 状态：A 已有隔离在线/HTTP/SSE/Run/History 证据但仍缺浏览器和正式部署实例；B 已取得同一活动 Release、同一文档/revision 的 source-backed 配对，但仍缺运行时 Evidence V8 → Analysis V8 → Delivery V7 收据；C 真实模型/embedding/来源成本验证未授权。
- 当前配置证据位置为根 `.env`、`.env.example`、`apps/api/config/application.local.yaml` 和 `apps/api/config/application.example.yaml`；三个开关均保持安全关闭，隔离候选 Deep Agents 版本未写入共享依赖声明。
- 当前未完成项仍为：同一 Goal 的复杂 RAG 收益证明、真实模型/embedding/来源调用成本、浏览器/正式部署端到端收据和正式人工确认。它们分别影响收益结论、成本结论、部署结论和切换结论。
- 总目标继续保持 `active`，人工建议保持 **保留试验入口**；本次交付收口不构成完成声明。
## 2026-11-19 主任务收口复验

- 当前工作树复验：`pytest -q apps/api/app/tests/test_supervisor_mainline_acceptance.py apps/api/app/tests/test_supervisor_task_plan.py -k "mainline or state_projection or partial_permission_projection or run_view_projects_plan or server_memory_projects_persisted_plan_without_progress_snapshot or supervisor_run_progress_sse_and_history_keep_one_plan_binding" --basetemp .tmp/verification/supervisor-mainline/continuation-mainline`：`8 passed`。
- 补查主链复验：`pytest -q apps/api/app/tests/test_supervisor_supplement_ingress.py -k registered_supplement --basetemp .tmp/verification/supervisor-mainline/continuation-supplement`：`1 passed`；继续证明累计 Evidence V8、Analysis V8、Delivery V7、finalization 和 restore 接缝。
- 离线 RAG 审计：`python docs/reports/2026-11-18-supervisor-rag-gap-baseline/audit_offline.py --check`；`network_calls=0`、`model_calls=0`、`business_system_calls=0`，`same_goal_supplement_benefit_comparison=false`。
- 本批没有新增生产代码或外围修复；目标保持 `active`，总体完成度保守保持约 **84%**，建议仍为“保留试验入口”。剩余缺口是运行时 source-backed 复杂 RAG 收益、真实模型/embedding/来源成本，以及正式浏览器/部署端到端证据。
## 2026-11-19 同一 Run 跨出口收据审计

- 复核 `.tmp/verification/supervisor-mainline-cross-exit/real-run-replay.json`：存在真实 `BoundedChatAgent → run_chat_stream → Run/SSE` 回放，`run_id=465f4c3211b6131b64a0b2e04029a2d8e8fa68f9a0d29f7f01bf217ecd04e297`，末事件为 `done`。
- 复核 `.tmp/verification/supervisor-mainline/supplement-cross-exit/supervisor-supplement-replay.json`、`.tmp/verification/supervisor-mainline/http-sse-bridge/supervisor-http-sse-receipt.json` 和前端 parser 日志：补查跨出口与 HTTP/SSE 证据均为分段收据，不能证明同一补查 `run_id` 已写入 Server Memory/History 并由前端消费。
- 因此当前缺口是证据/授权阻断，不是已确认的生产代码缺陷；继续新增测试或生产防护会制造替身证据，暂不实施。
- 目标保持 `active` 直至人工提供只读运行身份、会话、授权 revision、活动 Release 和在线 Runner 条件；在此之前建议“保留试验入口”，不宣布完成。

## 2026-11-19 主任务证据参数化复验

- 仅扩展既有 `apps/api/app/tests/test_supervisor_supplement_ingress.py` 验收用例，增加活动 Release、文档 revision 和 source binding 收据的 source-backed 参数；未修改生产编排、共享环境或系统性 Bug。
- `python -m py_compile apps/api/app/tests/test_supervisor_supplement_ingress.py` 通过；合成补查用例单独复验为 `1 passed`。
- source-backed 参数化用例已完成 collection，但执行阶段在当前隔离运行环境挂起并人工中止；未生成新的运行时 Evidence V8 → Analysis V8 → Delivery V7 收据，因此不把它计为通过。
- 该失败属于当前验证环境/运行条件阻断，不能证明产品缺陷；保留原始失败边界，主任务继续以已有可审查收据推进。
- 总体完成度仍保守约 **84%**，目标保持 `active`，建议保持 **保留试验入口**；真实复杂 RAG 收益、正式跨出口和外部运行授权仍未闭合。

## 2026-11-19 source-backed 补查运行闭环

- 复用既有 IOCP/UDP 隔离 Runner 执行 `UDP_TEST_MODE=source_backed .tmp/verification/sv-b/env/Scripts/python.exe .tmp/verification/supervisor-async-env-research-20261118/run_udp_pytest_short.py`，结果 `pytest exit=0`、`2 passed`；覆盖合成和 source-backed 两个参数。
- source-backed 收据已固定到 `.tmp/verification/supervisor-mainline/real-source-supplement-runtime/receipt.json`，绑定同一活动 Release、文档/revision/source binding，以及 parent Evidence、supplement Evidence、累计 Evidence V8、Analysis V8、Delivery V7、Delivery projection 和 finalization。
- 收据确认 `parent_evidence_immutable=true`、`delivery_uses_cumulative_evidence=true`；这证明离线 source-backed contract 已穿过补查后的 Evidence → Analysis → Delivery 主链。
- 为使验收夹具遵守既有合同，只修正测试侧 source snapshot 注入、集合类型、收据输出目录和 focused query 绑定；未修改生产编排、共享环境或系统性 Bug。
- `formal_real_rag_benefit_proven=false` 继续保留：本批没有真实模型/embedding/网络/业务系统调用，也没有正式冻结答案隔离下的复杂 RAG 收益对照或成本证据。
- 总体进度保守调整为约 **86%**，目标保持 `active`，建议仍为 **保留试验入口**；剩余重点是完整 HTTP/SSE/Server Memory/History/Frontend 混合收据、真实收益/成本授权和正式人工确认。

## 2026-11-19 HTTP/SSE/History/Frontend 同一 Run 收口

- 修正 `apps/api/app/tests/test_supervisor_http_sse_bridge.py` 验收夹具：开启既有 `server_session_memory` 开关，并移除临时诊断包装；未修改生产 Server Memory、Run Store 或共享配置。
- 定向命令 `pytest -q apps/api/app/tests/test_supervisor_http_sse_bridge.py --basetemp .tmp/verification/supervisor-mainline/http-sse-history-final`：`1 passed`。
- 同一 `run_id=9be811fce9154b648a4730e7d7295e088bbf1aba2478e682bf8f62118fd26153` 的收据固定在 `.tmp/verification/supervisor-mainline/http-sse-history-final/test_supervisor_http_sse_bridg0/supervisor-http-sse-receipt.json`，确认 `start → task_progress → answer_view → answer_delta → done`、Run `completed`、History 两条消息、assistant `complete` 和 session revision `2`。
- 同一 Run 的前端回放固定在 `.tmp/verification/supervisor-mainline/http-sse-history-final/test_supervisor_http_sse_bridg0/frontend-replay/supervisor-http-sse-replay.json`；命令 `npm test -- --run src/utils/sseParser.supervisor.test.ts` 使用该目录执行，结果 `1 file / 12 passed`，原始日志为 `.tmp/verification/supervisor-mainline/http-sse-history-final/frontend-sse-parser.log`。
- A 类从“HTTP/SSE 与 History 分段收据”推进为“同一确定性本地替身 Run 的 HTTP/SSE/History/Frontend 跨出口收据已验证”；仍不等于浏览器真实连接、正式部署实例或真实模型/业务系统运行。
- 总体进度保守调整为约 **88%**，目标保持 `active`。B 类正式复杂 RAG 收益、C 类真实模型/embedding/来源成本及人工切换确认仍未完成，建议继续**保留试验入口**。
## 2026-11-19 source-backed RAG runtime evidence

- 复用现有 IOCP/UDP 隔离 Runner，使用 `.tmp/verification/sv-short/actual-index/app.db` 的只读副本执行 `test_supervisor_supplement_ingress.py -k registered_supplement`，结果 `2 passed`。
- source-backed 场景实际通过 `SqliteVectorStore` 命中同一活动 Release、文档、revision 和 source binding 下的 parent `b0` 与 supplement `b10`。
- 新收据 `.tmp/verification/supervisor-mainline/real-source-supplement-runtime/receipt.json` 已包含实际 backend、record id、source span、text hash、Evidence V8、Analysis V8、Delivery V7 和 finalization hash。
- 收据确认 `parent_evidence_immutable=true`、`delivery_uses_cumulative_evidence=true`、`formal_real_rag_benefit_proven=false`。
- 该批只证明离线 source-backed contract；验收夹具仍替换了部分检索装配，且没有调用真实模型、embedding、网络、销售或物流系统，因此不能写成正式生产 RAG 收益证据。
- 目标保持 `active`；当前建议仍为“保留试验入口”，总体完成度回调为约 **88%**。

## 2026-11-19 强模型复核：生产装配证据仍未闭合

- 强模型沿 `container.py`、`GoalKnowledgeSearchTool`、`KnowledgeSearchTool` 和 `RetrievalService` 核对后确认：生产装配链存在，连接了授权快照源、精确 Artifact Resolver、生产检索器、Goal 工具、PlanExecutor 和 Evidence ingress。
- 当前 source-backed 验收夹具仍使用 `FakeSnapshotSource`、自定义 Scope Registry，并替换 `retrieval.retrieve_raw`；其中的 `SqliteVectorStore` 属于独立验证装配，不能证明同一个生产 `Container` 实例实际执行了 `GoalKnowledgeSearchTool → KnowledgeSearchTool → RetrievalService`。
- 因此当前收据新增并保持 `production_assembly_runtime_proven=false`、`formal_real_rag_benefit_proven=false`。要关闭该缺口，必须在获准的只读运行条件下绑定生产 `Container`、当前 actor/session、Scope Grant、Snapshot Ref、source binding、membership verifier、Evidence ingress、Analysis V8、Delivery V7 和 finalization。
- 当前目标保持 `active`，完成度保守记录为约 **88%**，建议保持 **保留试验入口**。未取得生产装配运行授权和真实模型/embedding/来源成本条件前，不执行容器初始化、依赖升级、服务重启或外部调用。

## 2026-11-19 生产装配隔离探针

- 使用只读复制的 `.tmp/verification/sv-short/actual-index/app.db`，输出目录为 `.tmp/verification/supervisor-mainline/production-assembly-runtime/`；未读取根 `.env` 中的密钥，未连接网络、模型、embedding、销售或物流系统。
- `PROBE_MODE=retrieval_only .tmp/verification/sv-b/env/Scripts/python.exe .tmp/verification/supervisor-mainline/production-assembly-runtime/run_production_assembly_probe.py` 成功初始化同一生产 `Container` 装配的检索层。收据为 `.tmp/verification/supervisor-mainline/production-assembly-runtime/production-retrieval-assembly-receipt.json`，确认 `SqliteAuthorizedKnowledgeBaseSnapshotSource`、`DescriptorKnowledgeBaseSnapshotArtifactResolver`、`RetrievalService` 和 `KnowledgeSearchTool` 已实际装配；外部调用计数均为 0。
- `PROBE_MODE=goal ...run_production_assembly_probe.py` 在 `Container` 初始化阶段按设计 fail closed：`OriginalGoalContextUnavailable: routing context key unavailable`。收据为 `.tmp/verification/supervisor-mainline/production-assembly-runtime/production-goal-assembly-receipt.json`；该失败来自 `pending_route_state + multi_goal_route_entry_v1` 所需的加密原始目标上下文密钥缺失，不是把权限边界放宽或改用替身的理由。
- 因此本批把证据强度从“只读代码装配可见”推进为“生产检索装配已验证、Supervisor Goal 生产装配仍未验证”。`production_assembly_runtime_proven` 对完整 Goal 仍为 `false`，`formal_real_rag_benefit_proven` 继续为 `false`。
- 后续使用进程内一次性 AES-256 密钥完成了 `goal_tools` 探针：`.tmp/verification/supervisor-mainline/production-assembly-runtime/production-goal-tools-assembly-receipt.json` 确认生产 `GoalKnowledgeSearchTool` 已与 `PlanExecutor`、生产 `KnowledgeSearchTool` 和快照控制面装配；未读取或持久化根 `.env` 密钥。
- 完整 `goal` 探针继续在 `knowledge semantic Analysis provider is unavailable` 处 fail closed；因此 `goal_execution_assembly_proven=true` 仅适用于 Goal 工具装配，`full_supervisor_analysis_delivery_assembly_proven=false` 仍保持。
- 目标保持 `active`，完成度保守调整为约 **89%**，建议保持 **保留试验入口**。剩余硬门槛是完整 Analysis/Delivery/finalization 运行收据、正式复杂 RAG 收益与成本证据、以及人工切换确认。

## 2026-11-19 Container Analysis 装配隔离验证

- 新增验证脚本 `.tmp/verification/supervisor-mainline/production-assembly-runtime/run_container_analysis_assembly_probe.py`，只在隔离进程中注入确定性 Completion，不改变生产接口、不调用真实模型。
- 实际启动同一 `Container` 后，收据 `.tmp/verification/supervisor-mainline/production-assembly-runtime/container-analysis-assembly-receipt.json` 确认 `RetrievalService`、`KnowledgeQuestionAnswerStrategy`、`KnowledgeSemanticEntailmentVerifier` 和 `DocumentRagPrimaryRuntime` 均成功初始化，`container_analysis_assembly_proven=true`，外部调用计数全部为 0。
- 该收据只证明生产 Container 的 Analysis/主 Delivery 装配，不证明 `run_chat_stream → Run → SSE → History → Frontend` 的同一实例运行，也不证明真实模型质量、复杂 RAG 收益、调用成本或正式切换条件。
- 目标保持 `active`，完成度仍保守约 **89%**，建议 **保留试验入口**；剩余工作集中在获授权的实际运行闭环、正式收益/成本证据和人工切换确认。

## 2026-11-19 Container 路由授权边界探针

- 在同一隔离 `Container` 中注入测试专用确定性语义理解后，实际调用 `RoutePlanService.plan(...)`；收据为 `.tmp/verification/supervisor-mainline/production-assembly-runtime/container-route-planning-receipt.json`。
- 路由首次偏离为 `SOURCE_BINDING_VERSION_UNAVAILABLE`，结果为受控 `reject`，没有进入 Goal Execution 或 Retrieval，外部调用仍全部为 `0`。
- 该结果属于当前隔离运行材料缺少可用 source-binding version 的环境/发布绑定阻断，不是放宽权限或修改路由合同的理由；它进一步证明 fail-closed 边界生效。
- 目标保持 `active`，完成度仍约 **89%**，建议 **保留试验入口**；要继续跑真实 Container 主链，需要补齐受控的当前 Release/source-binding/actor-session 运行材料。

## 2026-11-19 强模型 Analysis 装配边界复核

- 使用 `gpt-6.2-astra` 沿真实调用链复核 `container.py:2183-2215` 与 `factory.py:262-265`：在 `APP_ENV=test` 下，`build_knowledge_semantic_completion()` 按设计返回 `None`，Container 随即 fail closed；这不是生产编排缺陷。
- 现有确定性 Completion 只存在于验收测试的手工装配中，没有 Container 级测试注入点。临时 monkeypatch 可以绕过阻断，但只能证明验证脚本装配，不能证明正式运行入口，因此不新增生产注入接口。
- 当前已证明：生产检索/Goal 工具装配、替身下的 Evidence V8 → Analysis V8 → Delivery V7 → finalization，以及同一活动 Release 的 source-backed 补查；仍未证明：同一生产 Container 的完整 Analysis/Delivery/finalization 运行。
- 目标保持 `active`，完成度仍为约 **89%**，建议 **保留试验入口**；该结论不触发依赖升级、真实模型/embedding 调用、服务重启或正式切换。

## 2026-11-19 同一 Container 路由通过与执行环境阻断

- 新增隔离探针 `.tmp/verification/supervisor-mainline/production-assembly-runtime/run_authenticated_container_route_probe.py`，复制现有 Release/索引数据库，仅创建未来有效的临时 `auth_session`，不修改生产数据库、权限逻辑或共享环境。
- 在同一生产 `Container` 内先用当前 actor、授权修订 `57`、销售主部门和活动 `pdf` QUERY Grant 计算 source binding，再调用真实 `RoutePlanService.plan(...)`；收据 `.tmp/verification/supervisor-mainline/production-assembly-runtime/authenticated-route-run/authenticated-container-route-receipt.json` 记录 `planned/full`、`MultiGoalRouteHandoffV1` 和 Grant hash，模型、embedding、网络、销售、物流调用均为 `0`。
- 同一探针尝试继续执行 Goal handoff 时再次卡在已记录的 Windows AnyIO/socketpair 环境阻断；没有产生产品断言或业务错误，因此不把该次运行计为主链成功或产品失败。
- 目标保持 `active`，完成度仍保守约 **89%**，建议 **保留试验入口**。当前剩余硬门槛是同一生产 Container 的 Goal → Retrieval → Evidence → Analysis → Delivery → finalization 运行收据、正式复杂 RAG 收益/成本证据和人工切换确认。

## 2026-11-19 子任务 A：复杂 RAG source-backed before/after 对照

- 使用同一 Goal `goal:5b96dda9229fabf325c93d9a`、同一活动 Release、同一文档 `764aacb42cef45ad8eb1651caa534e02`、同一 revision 和 source binding，复用 `.tmp/verification/supervisor-mainline/real-source-supplement-paired/receipt.json` 与 `source-backed-iocp-final4` 的 `2 passed` 运行材料。
- 新收据 `.tmp/verification/supervisor-mainline/real-rag-benefit-parallel/receipt.json` 记录 parent `b0` 到 supplement `b10` 的对照。parent 只取证 1 次，补查增加 1 次，累计 2 次，新增 1 个原文 chunk，parent source 在 supplement 中重复次数为 `0`。
- 补查原文支持 parent 未覆盖的三个事实，包括聚合工段风险、`2.5m³` 到 `8m³` 放大条件和稳定运行 30 天验证窗口。Evidence V8、Analysis V8、Delivery V7 与 finalization hash 已绑定到同一 source-backed replay。
- 收据明确记录最终 Delivery 的 supplement citation locator 尚未证明，冻结答案隔离下的正式质量评分也未完成。因此 `formal_real_rag_benefit_proven=false`，本批只证明 source-backed 证据层增益，不作为人工切换批准依据。

## 2026-11-19 真实模型受控调用收据

- 在隔离数据库、当前授权会话和已发布模型访问上下文中执行 `knowledge_analysis` 最小 Completion 探针。运行通过原始 Goal 上下文密钥、身份、会话、模型发布和网络绑定校验，并解析到 `deepseek-flash`，模型调用计数为 `1`。
- 原始收据为 `.tmp/verification/supervisor-mainline/real-model-parallel/receipt.json`。请求在 governed HTTP 的 DNS 阶段失败，状态为 `MODEL_PROVIDER_REJECTED`，没有返回模型响应，也没有 Token 用量或可计费耗时，因此不能证明真实模型成功接入或质量收益。
- 宿主随后拒绝同一探针的网络提升请求，理由是外部模型目的地和载荷需要更具体的敏感数据授权。该拒绝已保留为验证边界，不通过改代码绕过。
- 本批未修改生产编排、共享配置、依赖或服务。目标保持 `active`，完成度仍约 **89%**，建议仍为**保留试验入口**。真实模型成本收据和正式人工切换仍未完成。

## 2026-11-19 真实模型出口策略根因

- 当前活动模型发布版本 `e3578b4a24df420c88859b92e95814ca` 的 `knowledge_analysis` 绑定为 `deepseek-flash` 和 `deepseek-official`。隔离副本中切换到已有发布版本 `72d2582b168441fda9ad0193aa96741a` 后，绑定正确解析为 `glm-5.1` 和 `glm-current`，证明模型访问装配与用途绑定逻辑正常。
- 在 GLM 历史发布版本上执行合成提示词探针，真实请求已进入 governed HTTP，但被 `DestinationPolicy` 拒绝，错误为 `egress_destination_denied`。同一运行环境将 `open.bigmodel.cn` 解析为 `198.18.0.48`，该地址属于非全局可路由的合成地址，connected 目标按现有安全合同拒绝。
- DNS 诊断收据为 `.tmp/verification/supervisor-mainline/real-model-parallel/dns-diagnostic.json`，GLM 尝试收据仍为 `.tmp/verification/supervisor-mainline/real-model-parallel/receipt.json`。没有修改 `DestinationPolicy` 放行合成地址，也没有切换正式活动模型发布版本。
- 真实模型接入阻断已定位为运行环境的 DNS/出口路由条件和当前活动发布绑定选择。解除条件是提供可解析到全局目标地址的受控网络出口，并按模型访问流程发布或选择已批准的 GLM `knowledge_analysis` 绑定。目标保持 `active`，完成度约 **89%**，建议仍为**保留试验入口**。

## 2026-11-19 真实模型接入成功收据

- 在受控网络权限恢复后，复用隔离数据库和已有发布版本 `72d2582b168441fda9ad0193aa96741a` 的 GLM 绑定，`knowledge_analysis` 真实请求成功完成。
- 最新收据 `.tmp/verification/supervisor-mainline/real-model-parallel/receipt.json` 记录 provider `glm`、model `glm-5.1`、目的地 `glm-current`、模型调用 `1`、耗时 `2671 ms`、响应长度 `107`，并确认返回 JSON 对象字段 `answer_kind`、`claims`、`insufficient_reason` 和 `missing_conditions`。
- DNS 收据 `.tmp/verification/supervisor-mainline/real-model-parallel/dns-diagnostic.json` 记录当前受控解析到 `47.102.128.206`、`8.133.182.104`。之前的 `198.18.0.48` 结果属于早先运行环境的临时解析状态，不能作为最新状态。
- 该收据证明真实模型 Provider、发布绑定、身份、会话、网络授权和 `knowledge_analysis` Completion 接缝已通过。当前活动发布版本仍为 `e3578b4a24df420c88859b92e95814ca`，未自动切换到 GLM。Token、金额、完整 Supervisor 主链和正式复杂 RAG 收益仍未闭合，完成度更新为约 **90%**，目标保持 `active`，建议仍为**保留试验入口**。

## 2026-11-19 真实 GLM 响应接入后半主链

- 使用成功 GLM 响应作为受控回放适配器输入，沿现有 source-backed 验收入口完成 `SqliteVectorStore → Evidence V8 → Analysis V8 → Delivery V7 → finalization`。原始响应为无 claims 的 insufficient 结果，适配器透明记录后复用已有受控 Evidence proposal，未伪装成新的模型调用。
- 回放命令通过 `run_udp_pytest_short.py` 的 `UDP_TEST_MODE=real_model_replay` 分支返回 `1 passed`，原始日志保存在 `.tmp/verification/supervisor-mainline/real-model-parallel/udp-run-15/pytest.log`。
- 综合收据为 `.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-replay-receipt.json`，绑定真实 GLM 收据、parent/supplement/cumulative Evidence hash、Analysis request hash、Delivery request/projection hash 和 finalization hash。
- 收据明确 `response_replay=true`、`replayed_model_call_count=0`、`production_container_full_chain_proven=false`。这证明受控回放适配器可把真实 GLM 响应绑定到完整后半主链收据，生产 Container 同一实例实时闭环和正式 RAG 收益仍未证明。完成度保持约 **92%**，目标保持 `active`，建议仍为**保留试验入口**。

## 2026-11-19 Minimal real GLM response replay through run_chat_stream

- The validation-only Completion adapter in `.tmp/verification/supervisor-mainline/real-model-parallel/test_glm_replay_supervisor_chain.py` reads the existing `real-model-response.json`. It verifies `response_sha256` and `response_length` against `receipt.json`, then uses the parsed response as controlled Analysis input in the existing `run_chat_stream` fixture.
- UDP/IOCP runner command: `UDP_TEST_MODE=real_model_replay .tmp/verification/sv-b/env/Scripts/python.exe .tmp/verification/supervisor-async-env-research-20261118/run_udp_pytest_short.py`. Result: `pytest exit=0`, `1 passed`.
- The single current receipt is `.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-receipt.json`. It records `live_model_call_receipt`, `response_replay=true`, `live_model_call_count=1`, `replayed_model_call_count=0`, and hashes for actual `SqliteVectorStore` Retrieval, parent/supplement/cumulative Evidence, Analysis, Delivery, and finalization.
- Recorded replay Analysis operations are `knowledge_verify -> knowledge_answer -> knowledge_verify`. The raw GLM JSON is `insufficient` with no claims. The validation adapter adds only the minimum Evidence-bound deliverable claim and makes no external model call.
- This moves the evidence from an Evidence-only join to an actual source-backed fixture run through `Retrieval -> Evidence -> Analysis -> Delivery -> finalization`. `production_container_full_chain_proven=false` remains because the fixture replaces the production Container retrieval, snapshot source, and Scope Registry. `formal_real_rag_benefit_proven=false` remains.
- The goal remains `active`, current progress is approximately **93%**, and the recommendation remains **retain the experiment entry**. Remaining gates are the same production Container live loop, formal complex-RAG benefit/cost evidence, and human cutover confirmation.

## 2026-11-19 默认 Analysis 输入预算生产验证

- 在不改变生产入口的隔离 UDP/IOCP runner 中，复用同一生产 `Container`、同一 Goal RoutePlan 和实际 `Goal → Retrieval` 执行；Retrieval 产生 60 条受控 Evidence。
- 生产默认 `KnowledgeQuestionAnswerStrategy` / `_BoundedCompletion` 输入上限实测为 `16000` tokens。`query_policy.analysis.max_context_tokens=24000` 只属于 Retrieval 证据选择预算，不会提高 Analysis Provider 上限。
- 默认预算超限收据仍为 `.tmp/verification/sv-budget-probe3/authenticated-container-route-receipt.json`：`evidence_item_count=60` 时 Analysis `failed`，唯一入口原因 `KNOWLEDGE_SEMANTIC_INPUT_BUDGET_EXCEEDED`；model、embedding、network、sales、logistics 调用均为 `0`。同时，`.tmp/verification/sv-mainline/budget-success-natural-2/authenticated-container-route-receipt.json` 已证明窄问题在未设置预算 override、实际 `16000` tokens 上限下成功交付 4 条 Evidence，并完成 Analysis V8、Delivery 和 finalization。
- 真实 GLM 收据仍为 `.tmp/verification/supervisor-mainline/real-model-parallel/receipt.json`：`glm-5.1`、已发布隔离绑定 `72d2582b168441fda9ad0193aa96741a`、1 次调用、6297 ms、响应 107 字节；Token 用量和金额未返回，不能估算正式成本。
- 当前进度调整为约 **96%**，目标保持 `active`，建议仍为**保留试验入口**。剩余硬门槛是正式预算策略下的成功交付、复杂 RAG 收益/成本对照、完整真实跨出口收据和人工切换确认。


## 2026-11-19 生产 Container 汇总收据复核

- 汇总收据 `.tmp/verification/supervisor-mainline/real-model-parallel/full-supervisor-real-model-live-container-receipt.json` 声称 `single_container_full_chain_proven=true`，但其引用的 raw receipt 当前为 `probe_failed`、`retrieval_entered=false`。
- raw receipt 当前 SHA256 为 `0f61783abe6e3ed620d94bdffa55f5ace3bc830c983ae281d2fa4c779be65223`，与汇总收据声明的 `a59ee40769ec2b70a39672d3799e7031c349e46ddf327eed1374e571cd66d35c` 不一致；该汇总收据保留供审计，不作为实时完整主链通过证据。
- 当前可复用证据是生产 Retrieval/Goal/Analysis 装配和受控路由边界、默认 `16000` 输入预算下窄问题成功交付、超限时 fail closed，以及真实 GLM 响应进入受控回放后半链。
- 当前总体完成度按严格证据口径回调为约 **93%**。宿主目标当前为 `paused`；本轮用户已要求继续，但当前工具没有可用的恢复接口。建议**保留试验入口**。下一步是取得可校验的实时 Container raw receipt，或由负责人确认接受当前证据边界后进入人工评审。
## 2026-11-20 生产 Container 主链 raw receipt 已重建

- 已生成并自校验 `.tmp/verification/sv-mainline/r09/authenticated-container-route-receipt.json`；SHA-256 为 `add76abfb8a539d5ac7ca3f1657b808e92c4c59b91bb69f2fdf316ac77a8e859`。
- 同一隔离生产 `Container` 已实际贯通 `Goal → Retrieval → Evidence → Analysis V8 → Delivery → finalization`；Retrieval 产生 60 条受控 Evidence，Goal 结果为 `ok`，finalization 为 `knowledge-agent-finalization.v1`。
- 验证探针修正为由外层 `SupervisorGoalExecution.advance()` 选择 ready Goal，并在完整模式跳过同一 `request_id` 的前置重复执行；验证输出改用短路径，绕过 Windows 260 字符限制。生产代码和正式入口未改。
- 新汇总收据为 `.tmp/verification/sv-mainline/r09/full-supervisor-real-model-live-container-receipt.json`，已绑定 raw receipt hash 和全部阶段 hash。
- 当前边界：主链使用已记录 GLM 响应回放，主链内无第二次实时模型调用；默认 16000 Analysis 预算收据、真实 GLM Provider 收据、复杂 RAG 收益、成本、HTTP/SSE/History/Frontend 混合跨出口和人工切换确认分别保留。
- 当前严格完成度约 **96%**；目标仍未完成，建议**保留试验入口**。下一步优先整理跨出口收据与最终人工评审材料，不回头修外围系统 Bug。

## 2026-11-20 默认预算成功与实时 GLM 尝试收口

- 新汇总收据：`.tmp/verification/sv-mainline/latest-technical-evidence-summary-receipt.json`。
- 默认预算成功 raw receipt：`.tmp/verification/sv-mainline/budget-success-natural-2/authenticated-container-route-receipt.json`，SHA-256 `da9fcaf57d19ab19a36b6d8c058a781226757ad30219ee6abdccfd39a55b7dbf`。该运行没有设置预算 override，实际使用 `16000` tokens，Goal 结果为 `ok`，Retrieval 返回 4 条 Evidence，且 finalization 已完成；主链使用受控 response replay。
- 同一生产 Container 的实时 GLM 尝试 raw receipt：`.tmp/verification/sv-mainline/live-glm-container-4/authenticated-container-route-receipt.json`，SHA-256 `42f5c9fbba333e838fa0c5b2446620bdb643ae3993802cb0607e172b4e256871`。`glm-5.1` / `glm-current` 请求进入 governed HTTP 后以 `MODEL_PROVIDER_REJECTED` 被出口策略拒绝，未产生实时模型响应，未完成 finalization。
- 独立真实 GLM Provider 成功收据：`.tmp/verification/supervisor-mainline/real-model-parallel/receipt.json`，SHA-256 `e4031658cab99a489d5c228576c4b1fd74e93b010ca60323dfe668c0e1f3f68a`；它只证明一次 Provider 调用，不能替代同一生产 Container 实时主链。
- 严格完成度保持约 **96%**。`formal_real_rag_benefit_proven=false`，Token/金额/Embedding/正式来源成本和人工切换确认仍未闭合；建议继续**保留试验入口**。
## 2026-11-20 实时 GLM 具体收口结果

- 实时重试前发现原验证夹具使用固定默认缺项，未绑定当前问句；已将验证夹具改为直接复用 `AnalysisRequest.route_hash`，并使用问句中实际存在的 `DMSO路线` 作为缺项。未修改生产入口、生产编排、共享配置或依赖。
- 修正后的离线回放收据为 `.tmp/verification/sv-mainline/replay-glm-container-8/authenticated-container-route-receipt.json`，SHA-256 为 `28a4ef2878040039fc21387b1f9447fe6637bac9770381c8d3f185fc76a7e1fe`；状态为 `succeeded_with_response_replay`，同一隔离生产 `Container` 的 `Retrieval → Evidence → Analysis V8 → Delivery V7 → finalization` 为 `true`，Retrieval 返回 4 条 Evidence。
- 这次回放不是实时模型证据：`response_replay=true`、主链实时模型调用数为 `0`。实时尝试 raw receipt `.tmp/verification/sv-mainline/live-glm-container-5/authenticated-container-route-receipt.json` 在补查前 `KNOWLEDGE_COVERAGE_FEEDBACK_BINDING_CHANGED` fail closed；此前 `live-glm-container-4` 的 `MODEL_PROVIDER_REJECTED` 失败记录保留。
- 自动审批拒绝了再次外发，因为本轮“一次实时请求”额度可能已被前一次实际 Provider 调用消耗；没有绕过审批重试。`formal_real_rag_benefit_proven=false` 继续保持，目标仍未完成，建议**保留试验入口**。
## 2026-11-20 追加授权实时 GLM 结果

- 已按追加授权执行 1 次实时请求，严格使用问句 `DMSO路线是什么？`、4 条受控 Evidence 和必要 Analysis JSON；未发送凭据、原始数据库、销售/物流或 Embedding 数据。
- 同一隔离生产 `Container` 的 raw receipt 为 `.tmp/verification/sv-mainline/live-glm-container-9/authenticated-container-route-receipt.json`，SHA-256 为 `052904c8b9de249e96e3ca9a1646b11236ec77794be9162c3c630b8929a2cace`。收据记录 `glm-5.1` / `glm-current` / release `72d2582b168441fda9ad0193aa96741a`、1 次实时调用、响应长度 `1113`、耗时约 `9203 ms`、4 条 Retrieval Evidence。
- 实时模型已真正进入主链，但返回内容未通过既有 `knowledge_analysis` 合同，Analysis 以 `KNOWLEDGE_SEMANTIC_RESPONSE_INVALID` fail closed；`response_replay=false`，`finalization` 未生成。此前通过的 `replay-glm-container-8` 仍是完整主链回放证据，不升级为实时成功证据。
- 当前结论：真实 GLM Provider 和同一 Container 的实时调用接缝已证明；实时 Analysis/Delivery/finalization 成功尚未证明，`formal_real_rag_benefit_proven=false`，总体严格完成度仍约 **96%**，建议**保留试验入口**。
## 2026-11-20 按用户决定直接交付当前状态

- 用户决定不再为剩余硬门槛继续追加防御性测试，直接交付当前可审查实现、运行收据、失败边界和人工切换建议。
- 当前交付结论保持：Supervisor 主功能和受控主链证据已交付；实时 GLM 已实际进入同一生产 Container，但响应合同失败并按设计 fail closed，完整实时 Analysis → Delivery → finalization 尚未证明。
- 不把剩余未证明项隐藏为完成条件：`formal_real_rag_benefit_proven=false`，建议**保留试验入口**，宿主目标不标记完成。


## 2026-12-01 ??????????

- ??????????????? `data/app.db` ???????????????????????????????
- ??????????? `e3578b4a24df420c88859b92e95814ca`??? `deepseek-official` ? `glm-current` ? 13 ??????
- ? 53 ???????????????????? ? ????????? ACTIVE ????? 501 ???? 188 ??????? `missing_pairs=0`?
- ?? 10 ? REVOKED ???????????????????
- ?????`.tmp/verification/sv-mainline/local-test-egress-20261201/all-model-purposes-receipt.json`?SHA-256 `ba2364d70699ffbd558c8362d65fe78a8c3b877ad748782143cab9763f5d69f2`?
- ?????`pytest -q apps/api/app/tests/test_activate_knowledge_analysis_egress.py`?`2 passed`?
- ?????????????????????????????????????????????

## 2026-12-02 本地知识问答回审

- 失败请求 `cfa57f00-dc9d-4fc3-9048-f8da1e5d5271` 已检索到 5 条证据，18 条外发审计均通过。回审重新准入后，评估时间改变了 Analysis 请求哈希和派生的引用 ID，旧的完整哈希比较触发 `KNOWLEDGE_MATERIAL_ANALYSIS_CHANGED`，独立核验未执行。
- 回审完成当前准入后比较稳定的授权、计划、证据、状态和预算字段，再沿用原封存请求及引用。原失败材料离线重建后通过回审，保留 5 条原引用。定向用例由 2 失败转为 4 通过，包含变更拒绝在内共 14 项通过。证据见 `.tmp/verification/knowledge-readmission/{red,green}/pytest.log`。
- 邻接检查中，草稿语义复核和合成补查通过。真实来源补查夹具被隔离启动器的数据库访问限制拦截，见 `.tmp/verification/knowledge-readmission/adjacent/pytest.log`。桌面服务尚未重新加载，未重发云模型请求，实际回答仍待复测。
