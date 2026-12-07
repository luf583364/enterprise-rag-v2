# Supervisor 接入现有五层运行链

状态：已确认架构方向下的首批实现记录；默认关闭，未进入正式切换评审。长期目标及剩余验收见[持续进度](../plans/2026-11-17-supervisor-implementation-progress.md)。本记录不批准发布、依赖升级或两个层间合同的额外变更。

## 接入位置与权威计划

Supervisor 属于 Execution 的协调实现。唯一业务主链仍为 Query Routing → Execution → Evidence → Analysis → Delivery。入口沿用 `POST /api/chat` 和现有有界任务 API，身份、会话、资源、来源版本、网络授权及 Evidence 校验沿用原控制面。

`BoundedChatAgent` 在 Supervisor 路径通过 `run_chat_stream` 的应用内准备接口取得一次 Routing 结果和共享 ContextPacket。`SupervisorTaskPlanV1` 保留它们及内容摘要，再次移交原运行链时核对当前请求、会话绑定和授权时效；当前访问控制仍由原 guard 执行。准备阶段在 Execution 前返回；消费保留计划时不重复读取共享记忆或重新路由。计划投影只向模型提供 Goal ID、类型与依赖，完成状态由实际结果和核验产生。

应用内计划快照未增加公共 API/SSE 字段。它不是新权限令牌，也不替代 RoutePlan、ScopeGrant 或已编译执行计划。简单销售任务可直接消费该计划，无新增协调模型调用。复杂支持任务通过 `execute_plan_goals` 选择就绪 Goal；原 `existing_runtime` 和知识工具在该路径同样接到受控选择，不重启整份请求。现有知识 GoalSelection 合同继续限定知识目标。

`GoalExecutionControl` 是 Execution 内接口（版本 1），接在唯一 `PlanExecutor._run_scheduler` 的就绪集合处。实现仅通过请求内 rendezvous 等待 Supervisor 选择，不维护另一份 DAG 或调度循环。选择必须是当前就绪 Goal 的非空、唯一子集；所有参数、来源和前置 typed payload 仍从原计划与真实回执绑定。原调度器继续负责调用预算、超时、重试和取消，最后输出原完整 GoalExecutionBatch，经原 Evidence、Analysis、Delivery 核验。独立 Goal 的节点级拒权保留为受控终态回执，依赖节点标记 blocked，其他独立 Goal 可继续；请求级 Grant、身份或绑定失效仍由原控制面整体 fail-closed。该接口未改变两个层间 DTO，也未放宽知识选择合同。

销售、物流进入确定性专业执行边界，不额外调用子模型。模型只见 Goal 类型、依赖、执行状态和结果摘要引用。执行前持久化 `in_flight`，执行后持久化类型化回执、实际调用数和调度批次数。重复选择可复用仍受当前 guard 保护的回执；未知回执窗口停止恢复，不自动重做。已落盘销售/物流回执可在重建运行器后恢复：先新绑定当前来源与权限，再经原结果校验器核对请求、Grant、节点和类型，且保留已用调用数与原执行起点。SDK 命名专业子 Agent 已接入，RAG 当前只整理保留证据候选；局部自主检索、缺项补查仍未完成。

知识成功回执连同原成员资格证明持久保存；新增的 `GoalResultReadmissionTool` 为 Execution 内可选协议，只在受控恢复时使用。原结果经过调度器绑定校验后，请求绑定工具核对原证明的结果哈希、lineage 哈希、节点及原时间范围，再通过当前范围和原精确成员验证器检查相同固定版本，检查前后复核当前访问权。原 `GoalMembershipReceiptV1` 及检索时间保持不变，当前重新准入不冒充新检索。缺少原证明、版本不符、正文篡改或当前成员无效时拒绝；不以重新检索悄悄替代恢复。成功后继续原 Evidence 准入及 Analysis 核验。没有修改 Execution/Evidence 公共合同或新增独立启用能力；继续使用 Supervisor 原开关。该路径核对固定产物的成员身份和文档哈希，不宣称重新逐字抽取原文。

销售/物流回执同时保留原规则与来源读取绑定；有界任务详情及事件观察复用当前规则权限与来源核对，使用新的只读 schema 核验请求标识，避免复用原请求的预检缓存。权限拒绝映射为 `refused`，技术异常保持 `failed`，原多目标拒绝通过 `MULTI_GOAL_EXECUTION_REFUSED` 明确传递。公开 DTO/SSE 字段和版本未改变。聊天消息历史是另一消费者，尚不能据此宣称它已覆盖。

Supervisor 知识候选沿原事实核验和 `goal_analysis_quality_v1` 独立回答覆盖核验。`KnowledgeCoverageFeedbackV1` 保存未答的原显式维度或原问题中唯一出现的精确文字片段，绑定原请求、Goal、指令、Grant、来源发布、证据及已核验候选哈希。篡改、外来片段、重复片段及不完整以外的缺项反馈均拒绝；被事实核验拒绝的候选不产生覆盖缺项。共享维度判定位于 `domain/query_routing/analysis_directive.py`，应用层继续导入同一函数。

此反馈是回答漏项，不是证据缺失证明或检索许可。`KnowledgeAgentExchange` 将它送回原有一次候选修订；主 Agent 或命名 RAG 子 Agent 只可利用保留证据补充回答，全部候选再次独立核验。修订次数和反馈随 Run 保存，中断恢复不重置额度、不重检索。再次缺项仍保留不完整状态，不因工具成功而判完成。覆盖修订和定向补检是两条不同边界：前者复用保留证据，后者必须有 `missing_in_retained_material` gap 和新的受控执行回执。

独立覆盖核验在 Supervisor 路径可同时检查当前保留材料，输出 `RetainedEvidenceAssessmentV1`。`KnowledgeEvidenceGapV1` 将“当前材料支持”“当前材料缺失”“无法判断”分别持久化，绑定原覆盖反馈、材料哈希、身份、Grant、Goal、requirement、subject 和完整已检查证据集合；不从漏答自动推导缺证，也不据此声称整个知识库无答案。该分类复用原一次覆盖核验，没有新增模型调用；遗漏检查、跨 Goal/subject 或捏造支持引用均拒绝。`missing_in_retained_material` 现在可在原 handoff 内生成 `KnowledgeSupplementRequestV1`，但该合同只授予一次收窄补检资格，不改变原权限上界。

## 缺项补检的当前实现边界

`KnowledgeSupplementRequestV1` 由当前材料快照、原覆盖反馈和当前 gap 派生，精确绑定 compilation、parent batch、原结果 hash、Goal/node、请求身份、Grant、来源发布和收窄 query。`GoalKnowledgeSupplementBatchV1` 只承载该原知识 Goal 的补检结果，并限制调用数在 parent batch 的已用值与最多一次新增调用之间。`SupervisorKnowledgeSupplement` 复用原 `GoalExecutionControl` 和 `PlanExecutor._run_scheduler`，在同一持久状态内原子记录 in-flight、补检结果、成员资格证明和实际预算；未知回执窗口不自动重查，失败回执恢复为终态结果。

运行时的显式 supplement handoff 会重新绑定实际注册的 knowledge adapter，并将补检结果送入原 Evidence admission；补检不读取父对话历史，也不创建旁路数据库/检索调度。四项已落地保护为：动作与 parent/Grant 的精确绑定、恢复 checkpoint 的 `used_calls` 下界、supplement replay cache 与 primary cache 分离、dispatch/record 在原子状态变化内检查当前 attempt 和 live Run。最终验证覆盖 `sup-ing5`（42 passed，15.44s，exit 0），包含合同、共享 scheduler、注册 adapter→Evidence 和原 GoalControl/恢复；`sup-ing4`（42 passed，14.99s，exit 0）保留为前一版同范围证据。

这证明受控合成接缝可运行，不等于补查能力完整交付。模型补查动作尚未装配，旧新 Evidence 合并和新材料版本尚未完成，尚无未泄露冻结答案的真实复杂 RAG 对照收益；`sup-ing1`、`sup-ing2` 和 `sup-ing3` 的失败及其夹具修正仍保留在持续进度中。

## 命名专业子 Agent

`application/orchestration/supervisor_specialists.py` 为当前原计划提供 `sales`、`logistics`、`rag` 的受控 compiled subagents，目录只包含本请求可用项。`task` 入口在进入子图前和执行前各核对当前范围，任意描述、未知子 Agent、脚本或文件权限均不接受。

销售/物流的 `description` 必须是当前就绪或可复用的原 Goal ID。子图确定性调用原 `execute_supervised_goals` 和唯一调度器，不调用子模型，不接受订单号、SQL 或自由业务参数。物流输入仍由销售实际回执绑定。

知识子 Agent 的 `description` 必须精确等于当前 `material_ref`；正文由服务器读取已准入快照，不继承父 Agent 的对话或自由委派提示。子 Agent 仅拥有 `submit_knowledge_answer`，共用原受控模型接口、Run 计数及 deadline，模型记录标记 `agent_name=rag`。返回仅为候选引用和未核验状态，原 Evidence/Analysis/Delivery 决定交付；没有独立自评、文件工具或新检索预算。恢复、撤权和迟到结果继续经过原检查。原直接工具入口保留用于兼容和回退。

候选与实际核验反馈进入原防重复指纹，传输 ID 或计数变化不构成新进展。一次覆盖修订可再次使用同一材料引用，重复不变的修订仍受防重复及原次数上限限制。

固定 SDK 的 `task` 返回 `Command`，执行观察器从 `Command.update.messages` 精确选择当前 `tool_call_id` 的唯一 ToolMessage，注入与普通工具相同的 signature、进展指纹及复用状态；保留 Command 其它字段和 ToolMessage artifact，不重新映射引用。缺失或不唯一的回执以 `AGENT_TASK_RECEIPT_MISSING` 拒绝。命名委派因此进入原无进展控制，而非只在子调度器复用数据后继续空转。保留材料的重放 guard 只为 Supervisor 的 `task/rag` 开放候选入口，实际 Goal/material 仍经目录及子图二次校验，不放行销售重查、任意委派或自由描述。

父子模型仍共用同一 Run 的预占与记账。每 stream 固定发起 attempt，`reserve_model(expected_attempt=...)` 在原存储互斥更新内拒绝非当前 attempt，错误为 `AGENT_ATTEMPT_CHANGED`，不增加调用数。每次预占的独立 operation ID 通过 ContextVar 留在发起 worker；回调沿该 ID 和 attempt 写 measurement，并标记旧 attempt 或已结束 Run 的记录为 `late`。`publish_progress(expected_attempt=...)` 在原存储更新内忽略旧 attempt，返回 `None`，不改进度和事件；默认参数与同 attempt 的原终态保护保持兼容。迟到测量是审计，不是允许发布业务结果或重置预算；未新增额度、检查点存储或公共 SSE 字段。

## SDK、方法和执行权限

`infrastructure/orchestration/deep_agents_supervisor.py` 使用已验证候选环境中的 Deep Agents，沿用受控 `BoundedAgentModel` 模型接口。构图时核对固定版本：

| 依赖 | 验证版本 |
| --- | --- |
| deepagents | 0.7.38 |
| langchain | 1.5.0 |
| langchain-core | 1.8.0 |
| langgraph | 1.2.20 |
| langgraph-checkpoint | 4.3.1 |
| langgraph-checkpoint-sqlite | 3.1.3 |

版本不符拒绝构图，不能静默选择另一运行器。共享环境及依赖清单尚未升级；当前 SDK 验证只在项目规定的已有隔离环境运行。部署依赖准备、干净产物加载和真实模型验证仍是后续验收项。

仅已注册工具可执行；通用子 Agent、文件读写、任意脚本和 SDK `write_todos` 不可使用。SDK 后端为状态后端，不是宿主文件系统。销售/物流与知识方法作为只读代码资源随应用发布，按原 Goal 类型选择，固定方法 ID、版本与内容 SHA-256；恢复发现方法变化时拒绝继续。方法说明不含评测答案、不授予数据或工具权限，不是动态 Skill 安装入口。

SDK 检查点为原 Run 目录下独立的 `supervisor-checkpoint.sqlite`，不覆盖旧运行器检查点。Run 日志新增固定 `runner_id`：`deep-agents-supervisor.v1` 或 `bounded-create-agent.v1`。缺少该字段的旧记录继续使用原运行器；未知运行器拒绝，重复提交不改变绑定。

## 开关、关闭与回退

`FF_V2_BOUNDED_SUPERVISOR_V1=false` 为新任务选择开关，依赖 `bounded_chat_agent_v1`、`multi_goal_execution_v1` 和 `knowledge_semantic_analysis_v1`。`FF_V2_BOUNDED_SUPERVISOR_STOP_V1=false` 为独立紧急停用开关。根 `.env`、`.env.example` 和两个 YAML 镜像均已同步；YAML 只作审计镜像。

正常关闭只影响新任务；已有任务继续使用固定运行器并复查当前权限。紧急停用阻断新 Supervisor 执行、恢复和下一次受保护动作，已授权历史仍可经原读取校验查看。它不保证中断已经发送的外部请求；取消、超时及迟到结果仍须由原执行控制处理。关闭不删除计划、日志、检查点或用户数据，也不把旧 Run 自动交给另一运行器重做。

环境开关修改需在获准时重新加载对应进程；本任务未重启共享服务。正式回退应保持当前已修复代码和退役成果，只关闭新任务选择，必要时再紧急停用。不得恢复历史源码副本覆盖工作树。

## 当前验证与限制

隔离 SDK、只读方法、单计划销售→物流、默认关闭及入口开关/恢复测试的命令、日志和原始失败保留在持续进度所列目录。销售场景使用真实内存 SQL 和合成业务夹具，协调模型为替身；相邻追踪器在该整链测试中被替换。它能证明测试条件下销售回执绑定物流输入，不能证明真实业务系统、共享实例、完整追踪或复杂 RAG 收益。

逐 Goal 选择、同 Run 复用、提前选择依赖目标的拒绝与未知回执窗口已通过离线验证。`gr5`（17 项，55.98s）证明销售后中断仅补查物流、来源变化/撤权拒绝恢复，以及有界任务详情及事件的当前权限检查；`gr6`（55 项，56.51s）覆盖受影响 LF 与在线任务兼容。知识回执恢复及原 Evidence 边界见 `kr2`（70 项，131.63s），受影响销售/预算见 `kr3`（51 项，56.57s）；`kr7`（2 项，14.40s）证明固定 SDK 普通知识带引用交付及材料阶段恢复不重检索。补检最终合成接缝见 `sup-ing5`（42 passed，15.44s，exit 0）；该证据不覆盖模型补查动作、旧新 Evidence 合并、新材料版本或真实复杂 RAG 收益。实际复杂 RAG 基线对照、权限分支部分交付、展示变更复用、SSE/实时/全部历史消费者一致性尚未全部验收。当前建议为“保留试验入口”，不据此进入正式切换。

专业目录见 `sp-catalog1`（34 项），材料缺项合同及接线见 `gap-contract3`（64 项）、`gap-chain1`（59 项）；attempt 存储/进度与真实线程见 `sp-attempt1`（16 项）。本批最终 `sp-guards2` 为 33 passed、121.73s、exit 0，覆盖实际固定 SDK 的销售/知识委派、无增益停止、一次修订/恢复及两种受控主闭包迟到/取消回调；`sp-reg2` 为 41 passed、23.04s、exit 0，覆盖原 Agent/进度兼容。`sp-guards1` 的 3 passed、2 failed、exit 1 及原始失败保留，不能被补验覆盖。上述集合重叠，不相加作为独立场景数；受控回调不证明所有业务工具迟到路径。

本批审查产物为 `.tmp/verification/supervisor-implementation/source-checkpoint-sp-gap.json`、`supervisor-specialist-and-gap.patch`、`source-snapshot-sp-gap/` 和 `source-verification-sp-gap.json`。19 个文件中 18 个有增量，按最早适用的三份基线生成，前序 CF 仅作 preceding checkpoint；补丁逐文件重建已核对。两份上下文基线原 manifest 漏列，现明确标注补录而不伪造原见证；原 pytest manifest 不包含全部生产加载 hash。本次新增补检批的精确 snapshot 由主 Agent 另行保存，本文只记录运行边界和终态，不把它并入本批 checkpoint。模型补查动作、旧新 Evidence 合并、新材料版本和真实复杂 RAG 收益尚缺，工程进度估计仍约 45%，长期目标 active。

## 2026-11-18 增量说明

当前工作树已把补查后的受控闭环接到材料 v2：父 Analysis request、补查 batch、Admission context、scope、累计 Evidence revision、Analysis V8 和 Delivery V7 均在恢复边界重新绑定。补查入口现在只允许父 `goal-analysis-request.v3` 或 `goal-analysis-request.v8`；其他父版本保留原有专用证明，不被强制转换为普通 V8，并在检索执行前拒绝。

补查 Evidence ingress 使用 checkpoint 中保存且重新校验的 `GoalKnowledgeScopeV1`，随后仍通过既有 Evidence admission、Analysis 和 Delivery。`KnowledgeAgentExchange` 对 parent batch、compilation、Analysis hash、Grant、来源运行版本和 scope 有效期做 checkpoint 校验。该增量已通过 `py_compile` 和固定候选环境导入检查；受限 Windows 环境的 pytest 仍在事件循环 `socketpair` 初始化处阻塞，因此尚没有把当前工作树的补查端到端测试宣称为通过。

V3/V8 的合成补查链仍不等于真实复杂 RAG 收益；真实检索对照、真实模型耗时/成本、权限分支部分交付、展示复用、SSE/历史全消费者和人工切换评审仍未完成。目标保持 active，建议继续“保留试验入口”。
