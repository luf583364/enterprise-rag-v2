# ADR 草案：GoalContract、核验处置与 CompletionReceipt v1

## 状态与决策范围

**DRAFT / PENDING_OWNER_REVIEW（待负责人评审），2026-11-13。未经批准，不实施、不启用、不替换现有合同。**

依据用户 V2.1 综合设计稿（附件 `libfile_9e16c926ea18819181fe9fe2e0af73ec`，Library version 0）§2.2、3、4、12–14；观察与门禁见 [M0 基线](../plans/2026-11-13-agent-upgrade-m0-baseline.md)。本 ADR 仅提出跨层目标投影、核验结论交接及根完成收据，不引入第二主循环、独立记忆、通用审批平台或分布式工作流服务。

沿用 [五层权威](2026-07-26-five-layer-runtime-delivery-boundary-v1.md)：`Query Routing → Execution → Evidence → Analysis → Delivery`。运行与任务仓库是主链共用的持久化/执行控制责任，不是第六个业务层；Frontend 是消费端。数据控制、授权、预算、审计、版本及引用边界不可通过开关绕过。

用户明确要求：先 A G0–G3 收口、G4-A 结论、M0 完成、A 干净基线、当前 P0 修复关闭、ADR 获批及 M/P 关系确认，才可开始 M2。设计 §14 的兼容影子思路不构成抢跑 M2a 的许可。M2b/M3 还需冻结配置与启用政策。

## 1. 问题与已有基础

当前系统已有 QueryEnvelope/RoutePlan/Goal/Requirement、ExecutionPlan/ToolResult、Evidence/Analysis/Delivery、ExecutionLoopReceipt、预算控制器、附件覆盖和修订、单进程 run journal/检查点、Office 与报告产物生命周期。它们不能被新名称覆盖或绿地重写。

当前外层 bounded run 的 `completed`、Delivery 的 `limited`、Office 的 `succeeded`、文件 `ready` 和 SSE `done` 表达不同对象。缺少统一根目标完成收据，不意味着这些现有状态天然错误；I-03 尚需同 run 真实诊断。此 ADR 是目标合同增量，不把设计缺口登记为已证实运行缺陷。

涉及的既有来源与消费者：

| 合同/实现 | 既有责任 | 本草案的复用边界 |
| --- | --- | --- |
| [QueryEnvelope](../api/query_envelope_v1.md)、[RoutePlan](../api/route_plan_v1.md) | 可信身份、一次记忆读取、Goal/Scope/修订 | GoalContract 是派生投影，不产生新授权或第二计划 |
| `domain/agent_run/goal_execution_result.py`、`goal_continuation.py` | goal/requirement、结果 hash、原请求/授权、继续执行 | 保留原 ID 与 lineage；统一投影需明确版本适配 |
| [Execution Loop](../api/execution_loop_v1.md)、[Goal Feedback](../api/goal_execution_feedback_v1.md) | Step/Loop 回执、预算、有限恢复 | execution completed 不等于 goal complete；不提升既有补查上限 |
| [Evidence Delta](../api/evidence_sufficiency_delta_v1.md)、[Analysis](../api/analysis_output_envelope_v2.md) | 来源充分性、事实核验、not_ready/limitations | 适配处置，不把核验器变成另一规划器 |
| [Delivery](../api/delivery_plan_v2.md)、[bounded](../api/bounded_chat_agent_v1.md) | 已核验内容呈现、引用、文件、历史与事件 | Delivery 检查产物/表示；不自行签根 outcome |
| `infrastructure/storage/bounded_agent_runs.py`、`application/orchestration/bounded_agent_online.py` | 请求绑定、原子 manifest、事件日志、观察/恢复 | 部分基础复用；新 CAS/执行代次/归并能力尚未实现 |
| `application/skills/managed_skill_run_service.py` | Office 生命周期、取消、恢复、产物核验 | 保留原 family 合同；不把 recover_interrupted 的失败重试冒充断点续跑 |

## 2. 建议决策与扩展点

下列能力/端口 ID 为 **待评审提案**，不表示 registry 中已经注册。实现优先扩展已有 DTO/protocol；若可复用已有稳定 ID，正式接口评审时记录映射，不新增平行机制。

| 提案 ID / 版本 | 所属/生产者 → 消费者 | 输入/输出 | 依赖、范围、预算与失败 |
| --- | --- | --- | --- |
| `query.goal_contract.project.v1` | Routing → Execution/Evidence/Analysis/Delivery/Run 仓库 | 原可信 envelope、RoutePlan、有效用户修订 → 不可变 GoalContract ref | 无 I/O/新记忆/工具选择；原 scope/version 不变；投影失败返回类型化澄清/拒绝，不能补造 requirement |
| `evidence.goal_verification.v1` | Evidence → 现有 orchestrator/Analysis/Run 仓库 | 已准入 ToolResult/Evidence、目标 refs → Evidence 核验记录 | 原来源/版本/范围与 Delta 预算；缺口返回 orchestrator，不直接调工具；控制失败 fail closed |
| `analysis.goal_verification.v1` | Analysis → orchestrator/Delivery/Run 仓库 | 候选、批准证据、目标 refs → Analysis 核验记录/可交付结果 | 不查 DB/向量；适用核验耗用同根保留预算；不得自证 verified |
| `delivery.goal_check.v1` | Delivery → Run 仓库/Frontend 投影 | 允许交付结果、Evidence 引用身份、登记产物 → 交付检查 ref | 只核已有事实/引用/格式/产物覆盖；不补事实、不发起补查；失败显式降级/不可交付 |
| `run.completion.commit.v1` | Run 仓库（现有应用用例经存储协议）→ 事件/详情/历史消费者 | 期望 state_revision/执行代次、当前目标依赖、可信结论 refs → CompletionReceipt ref | 不访问新业务数据、不调模型；CAS 冲突拒绝重算归并；权限/版本失败不签 complete；提交后才发布事件 |

所有端口透传 `request_id/trace_id`、actor/workspace、runtime-data-profile、authorized scope、release/runtime lineage；公共输出只保留允许字段。具体超时和 BudgetProfile ref 由 §8 冻结，M0 不填假生产数值。签收/版本解析中的资源访问由现有授权与 resolver 协议处理，禁止领域模型导入 Container、数据库 session 或提供方实现。

## 3. GoalContract v1 语义草案

建议 schema 身份 `goal-contract.v1`，不可变且版本化；正式 Python/shared-types 定义留待 M2a，当前不写 schema 代码。

| 字段组 | 语义与不变量 |
| --- | --- |
| `schema_version / goal_id / goal_revision` | 当前用户目标投影的稳定身份；不把 RoutePlan、文档 revision 和 run attempt 混用 |
| `request_ref / route_plan_ref / plan_refs` | 绑定服务器原指令/计划版本/hash；Routing 输出不包含执行工具选择。Execution 计划关联由可信装配层附在既有运行记录，不要求 Routing 读取 Execution 的具体实现 |
| `requirements[]` | 稳定 requirement_id、描述、必需性、可检查的验收条件、来源指令引用；复用既有 GoalSpec/unmapped requirement，不另造语义解析器 |
| `constraints / delivery_requirements` | 用户明确时间/实体/范围/保留数据/格式、正文及必要文件要求；格式、内容和下载可用性分别定义 |
| `scope_refs / version_refs` | 服务器已验证授权和数据版本，只读消费；模型不能填更宽范围 |
| `revision_reason / affected_requirements / supersedes` | 区分补充、替换、展示调整；保留旧目标，按影响选择性失效，不覆写历史结果 |
| `dependency_set_ref`（运行关联） | 当前 revision 的 requirement→Task 有效依赖集合；required 来源冻结，替代关系明确；由运行记录绑定，不让模型改 required 以成功 |

GoalContract 是 Routing 所有的目标投影；Execution 可读其要求并写自身 Task 依赖记录，不能更改目标事实。用户明确的实质修订回到原 Routing 解析，再由 Execution 按新 revision 对账依赖，不借“执行反馈”伪造用户新目标。

仅缩短输出通常复用已核验事实，改变年份影响查询和核验；重大歧义才等待最小澄清。旧 Task 保留原 revision、required 和真实结果，通过 superseded 退出新目标有效集合；不直接改 optional。过时在途任务须取消/对账，迟到结果不得填充新版 requirements。内部修订不重置根预算/截止；已终结任务的新工作用关联新 run，不能悄悄重开旧收据。

## 4. 核验记录与处置

Evidence、Analysis 与 Delivery 各自出具并登记其责任内的结论；可信代码验证身份后保存版本化引用。建议统一处置外层携带 `verification_id/schema_version`、`producer_role`、`candidate/result_ref`、`goal_ref`、输入/来源/策略/核验器版本、已满足/未满足 requirement、缺口与限制、可交付 refs。复用既有 VersionedArtifactRef/hash，不重签伪造的新来源。

| 处置 | 主循环的允许动作 | 不允许的推论 |
| --- | --- | --- |
| `passed` | 记录本范围核验通过，继续剩余要求或交付 | 不代表整个 Goal/required Tasks 均完成 |
| `needs_work` | 在同 run、原 scope/版本与剩余预算内选择补查/计算/修订 | 核验器不能直接执行工具，模型不能扩大授权 |
| `needs_clarification` | 保存等待对象与游标，`waiting_input`，outcome=null | 不是 failed，也不是 complete |
| `blocked` | 交付允许部分或拒绝，按具体原因归并 | 技术失败不能伪装成合法空结果或无资料 |

缺口至少含 requirement、类别、实际观察、证据引用、允许补救动作类别；不得包含任意可执行指令。Evidence 的来源/充分性通过不等于 Analysis 事实通过；内容事实通过不等于请求覆盖通过；交付检查通过不等于任务全部完成。

普通表达使用身份、访问、输入输出、预算与请求/产物检查，不强制构造业务 EvidencePack。受控事实与混合中的事实部分仍用原五层核验。分类由实际数据/动作决定，模型填写“写作”不能绕过事实控制。模型合法 JSON、`verified=true` 或工具 submitted 均不是可信核验凭证。

复用局部核验须匹配输入/结果/目标受影响项、规则/数据版本和可信来源；未变事实不重复全部核验，变化只失效受影响部分。权限和当次下载资格仍实时复核。提交工具与 Stage 形式等价，所有受控出口都执行同一约束，包括 existing_runtime、恢复、历史和导出路径。

## 5. CompletionReceipt 唯一签发与状态

建议 schema `completion-receipt.v1`。唯一签发者为 **Run 仓库的受控状态转换用例**；Evidence/Analysis/Delivery 只提供结论引用，工具/模型/Frontend/Office worker 不能自行改根 outcome。存储 adapter 实现原子写入，业务归并规则属于领域/应用协议，避免把规则塞进 DB 驱动。

| 最小内容 | 要求 |
| --- | --- |
| 身份 | receipt_id/schema、run_id、goal_id/revision、request/runtime refs、build/config/graph/state schema |
| 并发条件 | 归并前 state_revision、执行 owner/代次；提交后的 revision；CAS 与代次都匹配 |
| 完成依据 | 有效 dependency_set ref；每个必需 requirement→可信结果/核验 ref；每个 required Task→真实终态/结果 ref |
| 交付依据 | 当前 Delivery check、必要 ArtifactEnvelope/family/revision/hash/content checks、当次授权检查 ref |
| 结论 | outcome、具体 stop_reason、未完成要求/限制、未结算或外部未知操作 refs、签发时间 |

只有以下条件同时成立才签 `complete`：当前 revision 必需要求全部满足；有效集合中 required Task 成功；适用事实/覆盖核验与交付检查通过；必要文件已登记且当次可获取；无待输入、待审批或结果未知的必要动作。若用户目标仅为创建后台任务，可在持久 accepted 合同满足后完成“创建”，但不能宣传文件已完成；Task 必须已取得独立授权、期限、预算分配、执行 owner 与恢复入口，父 run 结束不退还已分配额度。

Run 字段正交：

| 字段 | 建议值 | 约束 |
| --- | --- | --- |
| execution_status | queued/running/waiting_input/waiting_approval/waiting_task/cancelling/stopped | waiting 可恢复，不是终态；stopped 不被迟到结果自动重开 |
| outcome | null 或 complete/partial/refused/failed/cancelled | 活跃/等待为 null；新 stopped 必须有结论 |
| stop_reason / wait_reason | 具体原因码/明细，独立字段 | 不把等待当失败；保留 deadline/budget/permission 等原错误类别 |

归并顺序：读取当前权威目标/Task/核验/产物 refs → 校验当前授权、版本及执行代次 → 纯规则得出 outcome → 以 expected revision 原子保存状态+收据+待发事件 → 发布事件。若跨现有文件/SQLite 无法原子提交，先持久意图与稳定 operation 身份，再幂等对账，不能宣称跨存储天然事务或 exactly-once。

允许 queued/waiting 因期限或撤权直接 stopped，但先登记停止传播/残留动作责任。required pending 时保持 waiting_task，可展示已完成部分但不签根成功；已确定不能完成且有合法成果才 partial。unknown 副作用不可盲目重试；取消后底层未退出保持在途事实，资源槽实际退出再释放。即便根 stopped，TaskService 仍负责已发生操作对账；不能趁对账继续研究或恢复目标。

## 6. 兼容与迁移接缝

1. **已有 Step 语义不同。** bounded 合同将 step_id 绑定一次主模型请求，执行循环还有 step_index/StepReceipt，新设计指一次逻辑动作。保留所有原字段和值，新增映射描述 legacy model step、逻辑 Step、tool_call、供应商 call、Attempt 的关系。不要把每次模型请求或轮询直接算成一个新业务 Step。精确新字段名待评审。
2. **旧完成不能升级。** 旧 status=completed 仅按旧合同表示执行结束。缺目标覆盖/收据时，新兼容投影 outcome=null 并标 `legacy_outcome_unknown`；旧原记录不改。该标记只适用旧版本，不能让新 stopped 逃避结论。
3. **图与领域状态分开。** 领域/API/持久化用版本化 Pydantic；图用与项目锁定 create_agent 兼容的 TypedDict 投影。checkpoint 是继续位置，账本是事实；恢复必须对账。M0 不引入框架 API、不升级依赖。旧记录先适配再严格校验，不用新 extra=forbid 拒绝所有历史。
4. **事件不静默改合同。** 旧 done 继续按入口解释；Office done 可能仅任务提交完成，EOF/abort 不是根完成。未来 envelope 的 event_id/run_id/sequence/state_revision/schema 和 stream.closed/run.terminal 用版本协商与适配引入。实现前同步检查 `apps/api/app/schemas/events.py`、`packages/shared-types/src/events.ts`、`apps/web/src/types/events.ts`、`apps/web/src/utils/sseParser.ts`、`stores/dialogue.ts` 与恢复/历史消费者，不机械编辑无影响文件。
5. **产物保留 family。** bounded、Office、report 原生命周期/授权继续有效，共同 ArtifactEnvelope 只引用 parent/task/goal、input/source/version、MIME/size/hash、受控位置、内容检查与修订关系；不以文件存在签 complete，不创建第二 Citation 映射。
6. **兼容委派不另开预算。** existing_runtime 的调用者、工具 schema、根预算继承、已核验局部结果与整体覆盖职责明确登记；不能把一次 delegated 回执当最终成功。退出按能力当前认证场景、兼容旧状态/产物、实际依赖及回退条件决定，不按日期/零调用自动删除。

## 7. 预算、恢复与安全边界

复用现有 ExecutionBudgetController/LoopBudget、模型用途计量、取消与权限检查，目标是明确共同根账本，不增加另一个总规划器。limits/used/reserved/策略版本持久化；真实调用前原子预留、返回结算，超时 usage 未知保留未结算项；复用只计实际消耗；恢复和内部目标修订不清零。

设计的两轮目标修订/一次知识补查为候选数值：一次补查同时耗上、下层额度，复合能力不另开树，技术重试记 Attempt。现有 Evidence Delta/附件修订等更严限制仍有效。根 run 预算同时约束兼容委派、工具、模型、核验和异步 Task；为必要核验与交付保留额度，不能耗尽后省略事实核验。停止/状态/对账有受限收尾额度，不能借其继续探索。

**现行已批准的 bounded 行为包含不设新任务固定 300 秒截止、不按固定主模型次数终止。** 新 BudgetProfile 是 M2b 明确行为变化，不是 M1 缺陷修复；先冻结样本/数值/范围、影子对账，再仅向获准的新 run 开启。deadline_at 若启用为 UTC 绝对时间，排队/等待/恢复不重置；单调时钟计耗时；Task 截止不越过根/自身/授权最早者，独立后台授权例外须持久化，不由模型自续。

一个 run 一个有效执行者。state_revision 加 owner 代次拒绝旧写；当前单 worker 范围先证明领取与重启接管，未验证跨进程机制前不得多 worker 消费。至少核对三个故障窗：持久意图后未派发、外部成功但回执缺失、回执已存但 checkpoint/父唤醒未推进。取消传播到所有 owned 在途 Task，不只 required；有独立授权者按其取消合同，撤权始终有效。

新增机制不能放宽 KB/来源/行字段范围、只读 SQL、外发目的地、版本绑定、审计或证据控制；ScopeGrant 和可信身份不从 checkpoint/模型自报恢复。普通日志只写安全摘要及 refs，不存密钥、无必要全文或私有推理。重复事件恢复与观测复核不触发模型或副作用。

## 8. 功能开关、交付批次与回退

开关候选和现值详见 [M0 §8](../plans/2026-11-13-agent-upgrade-m0-baseline.md#8-配置预算与容量待冻结表)：`FF_V2_AGENT_RUN_CONTRACT_V1`、`FF_V2_AGENT_BUDGET_FEEDBACK_V1`、`FF_V2_AGENT_TASK_LIFECYCLE_V1` 均 **未注册，未冻结，未启用**。先评估复用既有边界是否足够；最终名称、依赖、关闭行为与独立能力划分由 ADR 评审及 M0 冻结确定。

实施任何新独立开关必须同批完成 FeatureFlags 默认 false、根 `.env` 授权值及紧邻中文注释、`.env.example` 安全默认、local/example YAML 镜像、真实运行守卫与 off/on/timeout/failure/rollback/审计/隔离测试；缓存实例需在获准窗口重启后核身份。本 ADR 的文档形成不触发这些变更。

| 阶段 | 允许动作（仍须阶段门禁） | 退出与回退 |
| --- | --- | --- |
| M0 当前 | 起草与盘点 | 只新增两份文档；不改变其他资产 |
| M2a | 旧记录兼容、typed 投影、最小关联、预算影子；不改正式限制/入口结果 | 旧 session/checkpoint 可读、影子账一致、S05 正常；保存迁移原件与幂等转换；失败撤回新准入/投影，不重写历史 |
| M2b | 获准新 run 启用冻结预算与反馈 | 预留并发/耗尽/未知 usage/恢复继承/交付保留正确；关闭只影响新准入，在途继续固定版本或明确停止 |
| M2c | 按单条能力纵向接线与覆盖/收据 | 对应当前认证场景+兼容回归；涉及异步须同时满足相关 M3 机制，未满足保持旧路径 |
| M3 | 持久 Task、所有权/幂等/取消/恢复与产物 | 一条同 run 内容/字节/页面/重启对照；旧执行者拒写、未知副作用对账；不丢在途任务 |

回退分别声明代码、配置、state schema、graph/checkpoint、数据迁移、事件和产物边界。新 run 可回到兼容入口；旧代码不能强读新 checkpoint；在途任务由兼容实现继续、验证迁移接管或显式停止并保留结果。代码回退不撤销已发生外部动作，也不默认恢复数据库；DB schema 变更须另有 Alembic。禁止把其他会话改动一起回退。

## 9. 评审后必须有的验证（本轮未执行）

| 验证 | 可判别的失败/通过条件 | 既有场景/入口 |
| --- | --- | --- |
| 目标投影/修订 | 原 Goal/requirements 不丢；改年份旧依赖被 superseded，缩短表达保留事实；无新授权/记忆 | S05/S06/S09，QueryEnvelope/RoutePlan/Goal 假邻层测试 |
| 收据唯一权威 | required pending、伪造核验、缺文件、旧 goal、未知必要操作均不得 complete；不同代次/CAS 拒写 | S08/S09；Run 仓库与 fake Evidence/Analysis/Delivery |
| 受控/通用出口 | 普通写作无需造业务证据；受控事实从 submit、legacy、恢复/导出均不能绕验；合法 empty 与 error 分开 | S05/S06/S08/S11 |
| 预算反馈 | 两并发不领最后同一额度；used/reserved/unknown 对账；恢复不清零；嵌套补查上下层同时计数；保留交付额度 | S04/S06/S08 + 定向组件测试 |
| 状态/取消/迟到 | waiting 非终态；取消 accepted 不假装底层结束；optional 也停；迟到不覆盖新版本或重开 stopped | S12、Office 进程树与 run 对账 |
| 持久化故障窗 | 三窗口可恢复；已确认副作用不重做；无法查询外部结果明确 reconciliation_required | S08/S09、现有 store/Office adapters |
| 事件/旧记录 | 注释仍通过，非法帧仍拒绝；重放不重复业务、序号缺口可补；旧 done/旧 completed 语义保留 | S09/S10，events/shared-types/parser/dialogue |
| 来源与权限 | 旧 release/撤权/下载/历史/诊断均重鉴权；审计关联同 request；关闭功能也不绕权 | G2 全矩阵、S06/S08/S11 |
| 产物与正文 | required 内容/范围/数值/章节与真实文件独立核对，同 revision/hash 可下载；hash 不能替代内容 | S08/S09 三族按实际能力，不每批全格式重跑 |
| 新旧/关闭/回退 | default-off、授权 on、disabled 兼容、timeout/failure、旧图继续、同版本证据；组合任务部分失败 | 每个独立能力沿 AGENTS 门禁，S01–S12 只补受影响项 |

已有测试是复用入口，不代表上述新机制已经通过：`test_bounded_agent_online.py`、`test_bounded_agent_store_journal.py`、`test_bounded_agent_workflow.py`、`test_bounded_agent_verified_delivery.py`、`test_execution_loop_contract_v1.py`、`test_execution_loop_budget.py`、`test_goal_execution_feedback.py`、`test_managed_skill_runs.py`，以及 Web `sseParser*.test.ts`、dialogue 相关回归。真实认证场景、独立内容核算与故障注入分别记账；模型自评分不作唯一依据。

## 10. 替代方案、影响与待决事项

不采用“把所有 completed 改名 complete”：它混淆执行、内容与文件，掩盖缺项。不采用全新状态/预算/工作流平台：已有合同和执行基础可复用，新增所有权与收据需逐点补齐。不采用仅靠 prompt 约束：模型不能成为权限或核验权威。不采用只增加布尔 verified：它缺输入/版本/requirement/签发来源，无法恢复或审计。

代价是新旧语义需要显式适配、版本化 refs 与任务对账；收益是用户目标、已验证内容、必要文件、等待/取消与最终状态可以核对。成本与容量需样本测量，本草案没有承诺吞吐或提速。

评审需决定：

- Goal 投影与依赖集合的生产/修订责任、跨层 refs 的正式版本及端口名；不让 Routing 承担 Execution 规划。
- 现有主模型 Step 与新逻辑 Step/Attempt 的兼容字段和计数语义。
- Run 仓库唯一签发、完整/部分/等待及旧 completed 的兼容规则。
- BudgetProfile、双层补查、既有严格限制与新能力开关划分/名称、启用范围。
- M/P 专项关系，以及 M2/M3 所需 A 基线和真实场景签收结论。

**批准记录：尚无。** 负责人、批准时间、批准范围、条件、预算/开关冻结引用和基线 ID 均待填写。不得由执行者将 DRAFT 改成 Accepted；评审批准本 ADR 也不自动解除尚未通过的 M2 门禁、目标操作授权或发布门禁。
