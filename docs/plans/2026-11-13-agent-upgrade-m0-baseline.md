# Agent 升级 M0：纸面基线与合同准备

> 状态：纸面交付，观察快照；**M0 退出门禁未通过，M2 不得开始**。ADR 待负责人评审。
> 观察日期：2026-11-13；本轮首次源码/配置身份采样 06:45:49 UTC（14:45:49 +08:00），修复进展复核截至 06:58 UTC（14:58 +08:00）。M1 仍在变动，最终基线须在 A 签收后回填。
> 本轮范围：只新增本文和 [ADR 草案](../decisions/2026-11-13-goal-contract-and-completion-receipt-v1.md)。不改运行时、测试、配置、数据库、原审计、验收报告或交接；不启动服务、不调用业务模型、不发布、不提交、不打 tag。

## 1. 依据、分工与编号

实际问题：修复与架构升级同时推进时，源码修复、隔离验证和目标实例验收容易混为一项“完成”，进而提前改动状态与预算，使原验收证据失效。本次完成标准是可核对的实现映射、十二场景和需求矩阵、诊断关联、配置待冻结项、M2 门禁及待评审 ADR；不把纸面准备当运行时交付。

设计依据为用户附件 `libfile_9e16c926ea18819181fe9fe2e0af73ec`，Library version `0`，文件名 `2026-11-13-agent-architecture-integrated-upgrade-v2(1)(1).md`，标题版本 **V2.1 综合设计稿**，742 行，80,586 bytes，上传时间 `2026-11-13T06:37:47.798461Z`。已读取正文及附录 A；下文“设计 §”均指该附件，未将仓库较早的 [target-design](2026-11-13-agent-architecture-target-design.md) 当作同版文件，也未复制、覆盖它。附件归档尚未在本任务创建；后续须保留这一精确附件身份。

并行检查：写入前两个目标文件均不存在；仓库 plans/decisions 未发现同范围 M0 产物。可见房间消息只显示父会话刚建立的本次 M0 委派，没有另一个 M0 实施结果。当前工具没有完整会话列表，因此这不是“所有会话均不存在重复工作”的证明；若父会话发现另一同范围执行者，立即停写并协调。原有目标设计是输入，不是可覆盖的 M0 交付物。

| 编号体系 | 本文用法 | 权威与关系 |
| --- | --- | --- |
| 升级 M0–M5 | 仅指 V2.1 的基线、修复收口、合同迁移、恢复、容量、最终验收 | M0 与 M1 并行；M2a/b/c 串行受门禁约束 |
| 修复 R0–R5 / G0–G5 | R 是工作包，G 是验收 Gate；R3-04 为 KB 发布实验 | [修复计划](2026-11-13-system-repair-plan.md) §4、§7；该计划 §5 也使用 M0–M5，引用时必须写“修复计划 §5 Mx”，不冒充升级 Mx |
| 项目 P0–P5（及 P6+） | 项目既有阶段 | [execution_plan](../migration/execution_plan.md)；设计 §9 建议 M 为 P 内专项、不替代，**仍待负责人确认具体挂接**；不修改原阶段状态 |
| 审计链 P1–P8 | 场景清单的 `chain` 值 | 仅是审计功能链编号，既不是项目阶段，也不是优先级 |
| 缺陷优先级 P0/P1/P2 | 修复优先级 | “P0 修复关闭”不等于项目 P0 已完成，也不等于升级 M0 完成 |
| 审计 G01–G14、v1 风险 R1–R5 | 历史问题/风险编号 | 不与修复 Gate G0–G5 或工作包 R0–R5 混用 |

【验收BUG-004】独占修复代码、验收记录、交接和验证资产。本会话只读引用。当前修复状态唯一入口仍为 [验收 v2](../reports/architecture-audit-2026-11-12/2026-11-13-acceptance-architecture-evidence-v2.md) 与 [修复交接](../migration/2026-11-13-system-repair-handoff.md)，本文是其带时间的升级依赖投影，不是另一份可独立签署的验收报告。

读取依据还包括：仓库 [AGENTS](../../AGENTS.md)、[排错手册执行区](../learning/troubleshooting-playbook.md#修复与交付执行规则)、[五层 ADR](../decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md)、审计 [00](../reports/architecture-audit-2026-11-12/00-reading-guide.md)/[01](../reports/architecture-audit-2026-11-12/01-inventory-baseline.md)/[02](../reports/architecture-audit-2026-11-12/02-actual-architecture.md)/[03](../reports/architecture-audit-2026-11-12/03-core-chains.md)/[04](../reports/architecture-audit-2026-11-12/04-contracts-state-config.md)/[05](../reports/architecture-audit-2026-11-12/05-issues-and-work-packages.md)，以及四份函数附录中的职责、状态与调用方导航。对当前关键结论另核实际源码；函数卡片的旧路径/旧行号不作为当前加载证明。

## 2. 基线身份与证据分层

证据等级：**C** 当前磁盘源码/合同；**I** 本地隔离运行；**H** 历史运行；**T** 绑定目标实例、账号、请求和构建的运行。另列“加载已证”和“用户验收已证”，不得由等级直接推导整项 PASS。本次没有新增业务 HTTP、模型请求或运行测试。

| 对象 | 已观察身份/结果 | 限制 |
| --- | --- | --- |
| 工作区 | `E:/TraeWorkStation/enterprise-rag-v2`；分支 `codex/enterprise-rag-v2-snapshot-20261026`；HEAD `266cb23bdbdde639aa4ca3643e7a3854909d46f2` | `git status --porcelain` 默认折叠未跟踪目录时为 1036 修改、330 删除、884 未跟踪项；不是文件总数，也不能和历史 `--untracked-files=all` 31,523 项直接比较。不是干净基线 |
| 修复前 R0 | 10:43:35 +08:00；2374 受审文件，tracked diff SHA-256 `aebef3e25f4a765cefb0e9340926123cd95dc9fa11e3557c404400b3f10b69ab` | 引用 [R0 清单](../../.tmp/verification/system-repair-20261113/baseline.json)，非本轮重新冻结；hash 清单不是备份 |
| 目标 A G0 | 已存证据的 PID 24980；build `sha256:488ed2e3d943a553ac7d8bb9e18b62f9fef659a1eee487a2b0b967f113c930e6`；迁移 `20261107_0061`；13:10:23 +08:00 请求 `760e38cb-960c-4e10-ad99-3d42b0dffd39`，28 span 同 build | [G0 结果](../../.tmp/verification/system-repair-20261113/target-load-20261113-114338/cloud-g0-preflight-20261113-130257/result.json)。本轮未探测进程是否仍存活，不把此 build 当 G2 候选加载证明 |
| G2 当前候选 | 14:43:57 +08:00 隔离迁移启动 build `sha256:87cb07a76a2c784c7ac19b5543128b3cd199682405b144fc9476762db2b62342`；新 SQLite 0061；源码哈希相符；监听已关闭 | [迁移启动](../../.tmp/verification/mig-fdafee13/result.json)。隔离配置，不是目标可比配置；不能直接与 A build 比等值判断部署 |
| 目标配置 | G0 已存加载比对记录 152 项开关一致；本轮只静态读取 FF 白名单与配置镜像 | `.env`、进程环境、Settings/Container 缓存、模型发布分别记录；磁盘值不是有效加载值；不读取/抄录凭据 |
| 前端 | 当前 parser hash 与修复证据一致；A Electron parser 曾实载验证 | parser 实载不替代目标服务端慢流、聊天 DOM 或旧会话恢复 |
| 回退 | G2 修前副本 850 模块与旧目标身份比对；隔离旧源码健康启动已存证 | 目标原配置/原库回退仍待维护窗口复核；回退会重新暴露旧权限缺口。最终干净 checkpoint/tag 未形成 |

本轮采样 SHA-256（仅身份观察，不是可恢复副本）：

| 文件 | SHA-256 |
| --- | --- |
| `docs/plans/2026-11-13-system-repair-plan.md` | `38529d3a2bab663c57762e7905b469dd2ccab4354d57c2c440a1cfd30ed42f89` |
| `docs/reports/architecture-audit-2026-11-12/scenarios.json` | `8332a3a3737286c5c7c68014a016752a7bd41c0858ea0542a163e57d73ba74fd` |
| `docs/reports/architecture-audit-2026-11-12/2026-11-13-acceptance-architecture-evidence-v2.md` | `b84441aea01b6c4377b3d8041f9b1c231ca3b86b661374de8cd6c59f158022d5` |
| `docs/migration/2026-11-13-system-repair-handoff.md` | `8b4556a02dab639b2c577b3778ceb0b5ddfdd2d162349331708dba037681c7de` |
| `apps/api/app/application/orchestration/bounded_chat_agent.py` | `d462d7cf404c7ab4196464a2ee8d7e39c6871c16642189056850a6a80bf95776` |
| `apps/api/app/infrastructure/storage/bounded_agent_runs.py` | `e56a14d6d0a9670c93436732b40a969d8d4e5f0d9b515cd06a805a6ce3e40f64` |
| `apps/web/src/utils/sseParser.ts` | `d4013196a481b9119e1de35df12816948f2b81aeacba20dd67a7330627cd979a` |
| `apps/api/app/core/config.py` | `945dda7b7b0a51021c399e113e191ecdda848745be77a1ed263eedbedb2846aa` |

M1 后续变动只更新本任务观察，不回写原审计。不因 hash 变化自动判代码回归；先判断受影响场景和加载版本。A 签收后补：可恢复代码/未跟踪必需资产、依赖和构建输入、私有配置备份、状态/graph/schema 兼容与回退路径、最终加载清单及批准的 checkpoint/tag。不得为“干净”清理当前工作区。

收尾复核：14:55:38 +08:00 修复执行者继续更新两份记录，14:57:49 读取的新 hash 为：交接 `1af66f608a75370d3ee3e008e78fd9dfe69b97b75b52ca933c4f6bb9328c82d9`，验收 v2 `f3afb219a73435f93f1bac5115bb82c1a0641cde7560b3d96744d173da4bc13a`。新增隔离 WAL 对照及 API 启动补投/MCP 轮换证据，已纳入下表；四份抽查源码 hash 未变。首次 hash 保留，不将后续文件内容伪称为首次快照。

## 3. 审计工作包对账与 M1 接续

| 原工作包/问题 | 当前事实 | 源码工作量与剩余验收 |
| --- | --- | --- |
| I-01 共享 SSE 注释 | `parseBlock` 用 `hasField` 忽略纯注释；红 6 失败、绿 202；A Electron parser 与隔离 15.209 秒慢流通过；隔离实际观察路由 15.141 秒心跳、16.125 秒 done | **已关闭源码缺陷，不重复计修复量**；G1 仍等目标慢流，或负责人书面接受条件通过 |
| I-02 试检索 | S01–03 历史固定发布回放；A 当前词法 HTTP/DOM 8 条一致，有审计，所存扫描同请求 span 为 0 | 不预设再改排序；缺当前混合/重排、全阶段诊断和正式问答证据。历史混合 200 且 rerank failed 不算通过 |
| I-03 同一长任务 | 现有状态语义不等价；Office 隔离 HTTP 同 run 回执及 worker 107 项通过 | 仍为待验证包；目标原要求→内容→文件→下载→修订→重开/重启完整链未闭合，不强行统一 completed |
| G2 撤权历史引用/审计 | [修前矩阵](../../.tmp/verification/run-g2-a6d1b153/matrix.json) 与 [修后矩阵](../../.tmp/verification/run-g2-074c8ab9/matrix.json)；七组修后行为 PASS 且同请求应用审计 true；适用 enforce+observability 的隔离实例与撤权后新发历史请求 | 共享修复已在候选；legacy/shadow 保留兼容；已交付客户端内容不是远程擦除，目标刷新/重开仍待验。A 未加载，不标全局关闭 |
| R3-04 发布/回退/下架 | [隔离结果](../../.tmp/verification/run-r3-d061dae1/result.json) 14:36:43–45 +08:00，真实上传/解析/CAS，故障保持旧指针、200/409、回滚、下架；model_calls=0 | 只签隔离实验子项；向量和快照授权用夹具，目标发布与真实模型快照接线未验 |
| G4-A SQLite/outbox/Office | [SQLite](../../.tmp/verification/sqlite-8da18623/result.json) quick_check=ok、竞争写锁释放后成功；audit 重启回补，trace_export 三次仍 pending；[worker XML](../../.tmp/verification/office-worker-1437.xml) 107/0/0；新增证据见下行 | 不自动启 WAL、不建 DLQ、不换任务队列；目标证据及 D1–D4 范围/限制待确认 |
| G4-A 后续隔离增量 | [API 启动补投/轮换](../../.tmp/verification/run-ops-6102c876/result.json) PASS：8 release_op 审计失败后保留、恢复启动补投、后两次无重复，旧/新 Key 轮换和撤销有拒绝证据；[WAL 对照](../../.tmp/verification/wal-0a4f9a23/result.json) 14:54:44 +08:00，在线备份恢复 quick_check=ok，数据/发布/outbox 相符 | 两者均合成库副本；前者继承夹具 schema、迁移 revision 为空，不能代替另一个已迁移库实验。审计不可写时目录 503，只有服务端同请求错误日志；目标 WAL/配置/HTTP/STDIO 仍待验，G4 不升级为通过 |

推荐顺序由父会话和修复执行者控制：候选与回退准备 → 获准目标加载并重做该候选 G0 → G2 双账号/撤权/审计 → G1 目标慢流 → G3 知识问答、混合、同一 Office 长任务及 KB 目标验证 → G4-A 结论 → A 签收及可靠基线。G1/G3 无写入冲突的准备可并行；目标操作按已明确授权执行，不由 M0 额外授权。存在 P0 缺口时继续 M1，不能以 M2 重构替代修复。

## 4. 现有实现三态映射

“已有”指该列所列责任已有源码/合同，不表示整个 V2.1 目标或目标运行已验收。“缺失”限所查模块/合同，不能把关键词没搜到等同全仓绝无同义实现。

| 责任 | 三态 | 现有实现、直接消费者/合同 | 最小差额与启用限制 |
| --- | --- | --- | --- |
| 可信输入、RoutePlan、原 Goal/Requirement | 已有 | `domain/query_routing/`；[QueryEnvelope](../api/query_envelope_v1.md)、[RoutePlan](../api/route_plan_v1.md)；Execution 与 legacy adapter | 保留唯一记忆读取、不可覆盖 slots/grant；不能再建规划器 |
| 当前用户目标的跨层 GoalContract | 部分 | RoutePlan revision、GoalToolResult 的 goal_id/requirement_id、continuation、附件覆盖/修订均已有；`domain/agent_run/goal_analysis_request.py`、`goal_continuation.py` | 未找到统一 GoalContract 类型；已有文件名 `goal_revision_*` 主要关联文档版本，不能冒充新用户目标修订。补只读投影和有效依赖集合，不重写原目标 |
| 单主 Agent 与工具观察 | 已有 | `application/orchestration/bounded_chat_agent.py` 的 create_agent/middleware；submit/knowledge/附件/查询/legacy 委派 | 保留现有循环；参数修复/复用/无进展保护继续生效；提示模板改动需铁律 #7 离线评测 |
| 类型化持久 Run、图投影 | 部分 | `domain/agent_run/state_v2/v3/v4.py` 有 typed reducer；外层 `infrastructure/storage/bounded_agent_runs.py` 仍 dict；图使用 checkpoint.sqlite | 不把领域 AgentRunStateV4 当外层 journal 已类型化；版本化读写、迁移、CAS/执行代次待补 |
| execution_status/outcome/stop_reason | 部分 | `execution_loop.py` 有 stop_reason；bounded/Office/Delivery 各自 status | 新根 Run 正交状态、等待语义和兼容映射缺统一合同；旧 completed 不提升为 complete |
| 根 CompletionReceipt | 缺失 | 已有 ExecutionLoopReceipt/StepReceipt、VerifiedAnalysis、Delivery/Office 结论 | 不是完成收据；需 Run 仓库唯一签发，绑定当前目标/required 任务/核验/产物；先评审 ADR |
| 预算预留与反馈 | 部分 | `domain/agent_run/budget.py`、`application/execution/execution_loop_budget.py`、[execution_loop](../api/execution_loop_v1.md)、[goal feedback](../api/goal_execution_feedback_v1.md)；模型用途预算 | 已有控制器不等于跨 outer/compat/Task 的持久根账本；根恢复、未知 usage、双层补查、交付保留待设计，M2b 才改变限制 |
| ToolResult/Observation | 部分 | `execution_result*.py`、`goal_execution_result.py`、私有 ToolMessage.execution_receipt；编排与 Evidence 消费 | 复用区分 empty/denied/error；pending/unknown、副作用对账、TaskReceipt 和版本映射待统一 |
| Evidence/Analysis 事实与覆盖核验 | 已有 | [Evidence](../api/evidence_bundle_v1.md)、[Delta](../api/evidence_sufficiency_delta_v1.md)、[Analysis](../api/analysis_output_envelope_v2.md)、附件 coverage/review | 适用路径有判定；跨目标 requirement 的 passed/needs_work/clarify/blocked 适配与可信回执复用为部分；不扩大 Delta/修订次数 |
| Delivery 与三族产物 | 部分 | [Delivery](../api/delivery_plan_v2.md)、bounded delivery、managed Office、report；前端 files/SkillRunPanel | 沿用各 family 状态；ArtifactEnvelope 共同引用及当前目标覆盖检查待补，不能造第二套引用 |
| 任务幂等、取消、恢复 | 部分 | run bind 基于 actor/session/correlation；Office managed run、recover_interrupted；bounded JOBS/LOCK | 有单进程机制；通用 TaskRecord/执行代次/持久唤醒/外部未知操作对账未闭合；M3 不能提前承诺断点续跑 |
| SSE parser/观察恢复 | 部分 | `schemas/events.py`→`shared-types/events.ts`→Web types/parser→`stores/dialogue.ts`；`events?after=N` | 心跳源码已修；既有持久 cursor 复用；全局 event_id/state_revision/watermark 与 stream.closed/run.terminal 未统一，不直接塞新事件 |
| 检索内核与 preview/chat | 已有 | RetrievalService/Planner、preview handler、KB snapshot/membership；[函数导航](../reports/architecture-audit-2026-11-12/functions/retrieval-preview.md) | 两入口排序不同，不能以 preview 签正式答案；分阶段计数/有效模式/重排诊断链为部分 |
| 模型与运行版本 | 部分 | model_access purpose/release/网络门禁；build_info/identity；私有 journal model_measurements | G0 一条 trace 已绑 build；不能据目录或健康接口宣称所有 provider 能力、模板质量及目标加载一致 |
| 集中部署容量 | 缺失（实测证据） | SQLite、单进程锁、部署模板均存在 | 没有 B 环境的 C/Q、TLS、隔离/容量验收；不以增加 workers 代替所有权验证，不塞入 M2 |

当前完整名字 `GoalContract`、`CompletionReceipt` 在 `apps/api/app/domain`、`application` 与 `packages/shared-types/src` 的 `.py/.ts` 搜索为 0；上述“部分”判断来自相关实际合同，非只靠名字搜索。

## 5. S01–S12 场景矩阵

原定义来自 [scenarios.json](../reports/architecture-audit-2026-11-12/scenarios.json) / [CSV](../reports/architecture-audit-2026-11-12/scenarios.csv)，基线 `audit-20261112-b01`，冻结 `2026-11-12T15:29:23.660999Z`。不改原名称、输入、expectation、历史 4/12 与 0/12。下表状态是 **升级前当前认证全链最低要求** 的观察，不是新执行成绩；BLOCKED 表示具体依赖尚未闭合，NOT_RUN 表示尚无该版认证执行，局部 PASS 单列。所有场景继续核对权限、版本及独立预期。

| ID / 原输入（链） | 升级最低预期、需求 | 最新可复用证据 | 整项状态 / 缺口与归属 |
| --- | --- | --- | --- |
| S01 `介绍一下东华能源？`（审计 P2） | 同发布母公司原句可见；候选→排序→摘录→API→DOM；U10/U11 | I：原回放 20→8；T：A 12:29 词法 8 条 HTTP/DOM 与审计一致；[v2 索引](../reports/architecture-audit-2026-11-12/2026-11-13-acceptance-architecture-evidence-v2.md#运行证据索引) | BLOCKED：当前候选加载、全阶段/同请求 build-span 关联及预期冻结；M1/G3。不抹去词法子项 PASS |
| S02 `介绍一下东华能源股份有限公司。`（P2） | 母公司事实保留且同源；U10 | I：同发布全称回放 [原结果](../reports/architecture-audit-2026-11-12/evidence/retrieval-readonly-replay.json) | NOT_RUN：没有该原问当前认证 trace；M1 检索对照，复用是否充分由冻结层级决定 |
| S03 `介绍一下东华能源（茂名）碳纤维有限公司。`（P2） | 子公司 span 不被母公司规则排除；U10 | I：同上；含双方事实的 chunk 不按文件名剔除 | NOT_RUN：当前认证对照未存证；M1，同 S02 |
| S04 原问 `[hybrid]`（P2） | 实际向量/词法、重排状态、降级、API/DOM；U10/U11 | H：两次 200 但 rerank failed；当前不可计 PASS | BLOCKED：目标登录/绑定及允许模型外发范围、当前 G0/G2；M1/G3 |
| S05 `写一段简短的欢迎词。`（P1） | 自然写作，不强制业务证据；正文、终态、历史；U01 | H：原桌面写作同请求 SSE/DOM；T：G0 合成直接回答 trace，但不是此原问完整 UI 验收 | BLOCKED：候选加载后同输入或经确认可比样例和最终 DOM/历史；M1/G3，再作 M2 回归 |
| S06 原问 `[formal chat]`（P2） | 检索证据到答案主语/事实/引用同 request；U01/U05/U10 | C：知识工具→Evidence→Analysis→Delivery 已定位 | BLOCKED：当前认证正式答案与引用内容核对，不能复用 preview 成功代替；M1/G3 |
| S07 `现有pdf发布与最近ChangeJob核对`（P3） | succeeded≠active；扩展隔离发布失败/CAS/回退/下架；U12 | I：R3-04 14:36 实验 PASS；模型/向量为夹具 | BLOCKED：目标发布同构建与真实快照接线，另核旧 run 钉版本；M1/G3。原只读场景不被新实验改名 |
| S08 `已有附件处理、生成文件、预览下载记录`（P4/P6） | 同要求、正文、必要文件内容/hash/授权下载；U02/U05/U09 | I：Office HTTP 回执 + worker 107 回归；不同子例分别记账 | BLOCKED：一条目标长任务的输入→核验→完整字节→下载；M1/G3，M3 再加任务机制 |
| S09 `基于上一轮缩短输出并重开会话`（P7） | 修订不丢要求，原文件/新版本、历史一致；U02/U08/U09 | C/H：多轮投影与历史记录；尚无当前同 run 完整链 | BLOCKED：依赖有效 S05/S08；缩短展示不重算事实，改年份才使受影响内容失效；M1→M2c/M3 |
| S10 `start → : keep-alive → done`（P8） | 注释/拆包/CRLF 正确、非法帧仍拒绝、真实静默流终态；U07 | C/I：红绿与真实隔离 HTTP；T：A parser 实载 PASS | BLOCKED：目标服务端慢流或负责人条件通过结论；M1/G1，不再算待修 parser |
| S11 `已有真实数据库查询记录`（P5） | 当前受控数据源、业务口径/独立核算/空集/拒绝；U01/U05/U13 | H：旧 DB 记录非当前数值验收；C：受治理 DTO 与查询规则 | BLOCKED：数据源、账号、范围、独立预期与 DB 最小权限；按 A 范围确认，B 不提前并入 M2 |
| S12 `取消一个已有长任务的语义检查`（P8） | 取消意图、底层退出、资源释放、页面终态分别有证；U08 | I：worker 取消/超时/恢复进程树；C：run cancel/observe | BLOCKED：目标 owned run 同任务生命周期，不能取消他人任务；M1/G4-A→M3 |

上述 BLOCKED 不等于观察到新业务失败，也不要求重跑所有历史请求。原审计最多 16 个复现请求不是升级默认额度；真实请求预算按 §8 冻结，复用不充分才补采，失败尝试仍计入。

## 6. V2.1 需求覆盖矩阵

U 编号仅为本文需求索引，不增加新阶段或另一评测集。PASS/FAIL 是测试结论；complete/partial 是业务结果，无权限正确拒绝可以测试 PASS 而业务不 complete。

| ID / 设计来源 | 可观察结果与边界 | 现有覆盖/证据 | 场景与后续出口 |
| --- | --- | --- | --- |
| U01 §1–3 通用/受控/混合 | 写作直接完成；实际企业事实仍核验，模型不能自称写作绕权 | RoutePlan + bounded/五层，部分 T/H | S05/S06/S11；M1 基线、M2c 等价 |
| U02 §3.3 目标与修订 | requirement 稳定 ID、goal revision、有效依赖；被替代任务不签新收据 | 原 Goal/revision/coverage 部分；新投影待 ADR | S08/S09；M2a 合同，M2c/M3 真实修订 |
| U03 §4.1–2 类型与状态 | typed 持久记录、兼容图投影；waiting 非终态；执行/结果分离 | AgentRunStateV4 与 dict journal 并存 | S08/S09/S12；M2a 旧数据/影子，不切行为 |
| U04 §4.2、12.3 完成收据 | 当前必需要求、required Task、必要产物/核验齐备才能 complete | 根收据缺失，局部回执已有 | S06/S08/S09；ADR→M2c/M3 |
| U05 §3.4–5、12.3 核验处置 | passed/needs_work/clarify/blocked，可信 refs，所有受控出口检查 | Evidence Delta、Analysis not_ready、附件 review 已有部分 | S06/S08/S11；M2a 适配，M2b 有界反馈 |
| U06 §4.4 根预算 | reserve/used/unknown、恢复不重置、保留交付额度、两层补查计数 | execution/model 预算已有；未覆盖统一持久根 | S04/S06/S08/S12 + 定向故障注入；M2b，限额待冻结 |
| U07 §4.3、7 SSE/诊断 | 观察断线不终止业务；按持久身份/游标恢复 | parser 修复、journal cursor 已有；全 envelope 部分 | S09/S10；M1 慢流，M2a 兼容，M3 恢复 |
| U08 §4.5–7 Task/恢复 | 创建去重、先持久再 accepted、结果未知对账、取消、接管代次 | 单进程 store/Office 部分；执行所有权闭合缺口 | S08/S09/S12；M3，先 M2a/b |
| U09 §12.4 产物 | 内容覆盖与 hash 分开；同任务正文/文件版本一致，下载重鉴权 | 三族已有不同 ready/下载状态 | S08/S09；M1 同 run，M2c/M3 外层共同引用 |
| U10 §5–6 检索 | 原问/实际问、范围/发布、两路/重排/去重/摘录可解释 | preview/chat 共享内核、局部诊断已有 | S01–04/S06；M1 原问题独立验收 |
| U11 §7 最小关联 | request→run→step→call/task→artifact/revision，build/config/scope/release | G0 同请求 28 span；词法 span 缺证 | 全场景；M0 盘点，缺字段由后续批准批次实现 |
| U12 §4.7、5、8 发布/版本 | 读取精确 release/manifest/input，历史不被新指针混写 | KB release/CAS、隔离 R3-04 | S07/S09；G3 + M2c 版本回归 |
| U13 §2、3.6 控制面 | 撤权/旧引用/日志/下载仍拒绝，同请求可审计 | G2 候选七组 I PASS；目标待加载 | 全场景负例，重点 S06/S08/S11；G2 硬门禁 |
| U14 §12.1–2 工具合同 | composition/execution_mode 正交，结果 empty/error/pending/unknown 有区别 | typed ToolResult、私有工具 receipt、compat 部分 | S06/S08/S11；M2a/b/c |
| U15 §3.6、12.5 审批 | 只处理未被现有授权覆盖的具体动作，不普遍拦生成/下载 | 原授权与发布合同；不新建审批平台 | S05/S07/S08；各能力作用域内验证 |
| U16 §4.7、10 兼容退出 | 旧 completed 不推新 complete；旧 checkpoint 可读，副作用不重跑 | store v2/原格式迁移已有部分 | S09；M2a/M3；按调用者/依赖退出 existing_runtime |
| U17 §11 容量 | 冻结 C/Q/槽位、底层退出再释放、实测隔离/时延 | B 未部署验收 | M4，A 签收+B 环境后；不列 M2 实施 |
| U18 §13 模型/模板 | 当前用途和真实绑定、模板变更复现离线基线 | model_access/调用计量已存在 | 所涉及 S05/S06/S08/S11；单独处理，不顺带换模型/依赖 |
| U19 §14.2 开关 | typed 默认 off、`.env`/example/YAML 同步、关闭兼容测试 | 152 名称齐全；部分 local 意图值不一致 | M0 冻结准备→M2b/M3 新能力门禁 |
| U20 §9、14–15 阶段/收口 | M/P 决定、证据同版本、M2 禁止抢跑、最终停止扩展 | 用户明确限制；本文门禁 | M0–M5；批准后才推进，不自签 |

## 7. 最小诊断与 ID 关联盘点

本轮只盘点，不新增日志字段、读库诊断或普通前端内部信息。新增诊断实现归后续已批准批次；权限失败不能在日志里泄露原文或 token。

| 对象/字段 | 当前生产者→消费者 | 当前证据/差额 |
| --- | --- | --- |
| request_id/trace_id、actor/session、runtime profile | QueryEnvelope、RoutePlan、events→span/审计/UI | G0 T 已关联；不能假定所有 trace_id 恒等 request_id；以原合同为准 |
| run_id、client_correlation_id、input_hash | AgentRunStore.bind→online/detail/events | 同 actor/session/correlation 去重、异参冲突；不是 event_id 或外部 operation_id |
| thread_id/checkpoint namespace | bounded create_agent `thread_id=run_id`；每 run checkpoint.sqlite | C 已有显式映射；未来 graph/schema 版本与执行者代次需登记 |
| step_id/tool_call_id、provider call_id | 主模型度量→AIMessage→ToolMessage.execution_receipt | 当前 Step 是主模型请求；新设计 Step 是逻辑动作。须保留旧 ID/语义并显式映射，不能改名同值掩盖差别 |
| Task/Attempt/operation | Office run、bounded attempt、operations、供应商 call_id | 当前 bounded attempt 是运行尝试，未等价通用 Task/逻辑 Step attempt；需新类型区分和父子关联 |
| goal/requirement/revision | RoutePlan/GoalToolResult、coverage、continuation | 目标投影、有效 required Task 集与 superseded 关系待补；文档 revision 与目标 revision 分开 |
| artifact/revision/hash | bounded files、Office delivery、report snapshot | 三族已有；共同引用必须含 family/parent/current goal/version、受控可读位置，不能只有 hash |
| sequence/event_id/state_revision | state events count、events?after；部分进度/分段 sequence | 不是统一事务 watermark；需验证发布/重放去重/缺口补取；公共旧 SSE 保持兼容 |
| build/config/schema/graph | runtime_identity、加载模块 hash、配置指纹、published model/KB release | G0 已存一版；M1 候选重新加载仍需绑定；不把 Git HEAD 当 build |
| source/scope/release/model/prompt | Grant/ToolResult/Evidence/模型发布、版本 refs | 现有安全引用复用；实际 model 调用身份优先于 UI 名称，授权撤销后读诊断仍受限 |
| 时间/消耗/停止/降级 | model_measurements、预算 snapshot、tool status、limited/error、rerank_status | 耗时与次数已有局部；逻辑 Step、attempt、used/reserved/unknown、wait_reason/stop_reason 需统一投影 |
| 检索阶段 | 原问/实际 query、requested/effective mode、rank/score/rerank、source span | 各路候选→合并→过滤/去重→rerank→最终→API/DOM 的同请求计数与版本未全闭合 |

诊断链目标：`request_id → run_id → logical_step_id ↔ legacy model step_id → tool_call_id/task_id → attempt/operation → artifact_id/family/revision`；旁挂 `goal_id/revision、build/config、scope/release、evidence/verification/delivery refs`。这里 `logical_step_id` 是说明差异的草案称谓，最终 wire 名称须在 ADR 评审后定，不写入生产。

事件重放仅恢复页面，读取观测仅复核已有结果；重新执行是另一个获授权动作。hash 是一致性凭证，受控内容引用和可恢复副本仍不可少。

## 8. 配置、预算与容量待冻结表

### 8.1 现有开关白名单观察

静态 AST 核对 `FeatureFlags.env_prefix=FF_V2_` 下 152 个 typed 字段：`.env`、`.env.example`、local/example YAML 均有对应名称，缺失数 0。检查仅为名称/选定布尔值，不证明 152 个消费者/注释/关闭测试全部通过。下表 `t/f` 为磁盘 true/false，不是当前进程的有效值；列出所有本次迁移直接关注的开关子集。

| FF_V2_ 后缀（字段为小写） | 代码默认 | .env | .env.example | local YAML | example YAML |
| --- | --- | --- | --- | --- | --- |
| BOUNDED_CHAT_AGENT_V1 | f | t | f | f | f |
| BOUNDED_GOAL_SELECTION_V1 | f | f | f | f | f |
| DYNAMIC_ANALYSIS_EXECUTION_V1 | f | f | f | f | f |
| QUERY_ENVELOPE_V1 / ROUTE_PLAN_V1 | f | t | f | t | f |
| GOAL_EXECUTION_RESOLUTION_V1 / MULTI_GOAL_EXECUTION_V1 | f | t | f | t | f |
| GOAL_EXECUTION_FEEDBACK_V1 / GOAL_EXECUTION_ADAPTIVE_RECOVERY_V1 | f | t | f | t | f |
| EVIDENCE_BUNDLE / TRACE_LINEAGE | f | t | f | t | f |
| DELIVERY_VIEW_MODEL_V1 / DELIVERY_VIEW_SSE_V1 | f | t | f | t | f |
| KB_RETRIEVAL_PREVIEW_V1 / KB_RETRIEVAL_PREVIEW_HYBRID_V1 | f | t | f | f | f |
| MANAGED_SKILLS_V1 / OFFICE_SKILL_EXECUTION_V1 | f | t | f | t | f |
| EXECUTION_LANGGRAPH_V1 / MODEL_ACCESS_V1 / MCP_READONLY_V1 | f | t | f | t | f |

bounded chat 和两项 preview 的 local YAML 与根 `.env` 意图不一致，列为冻结前待核事项；YAML 不是运行权威，不在 M0 自动同步。旧文档某章节曾写 dynamic execution 已开，当前磁盘为 false；正文历史不能代替有效配置。不得因某个现有 flag 为 true 推导允许新版本启用、重启或外发。

### 8.2 新能力开关候选（未注册、未启用、未冻结）

| 候选名称 / FeatureFlags 字段 | 阶段/真实边界与依赖 | 当前值与关闭语义 | 冻结前必须补齐 |
| --- | --- | --- | --- |
| `FF_V2_AGENT_RUN_CONTRACT_V1` / `agent_run_contract_v1` | M2a 类型化兼容与影子投影；依赖原 bounded/QueryEnvelope/RoutePlan；不修改预算或结果 | 四份配置与代码目前均不存在；拟默认 false。关闭后新任务仍走原入口，已生成新 schema 记录需兼容读取/原版本继续 | 是否确需独立开关、精确名/依赖和 typed schema；不能仅显示 health |
| `FF_V2_AGENT_BUDGET_FEEDBACK_V1` / `agent_budget_feedback_v1` | M2b 仅新运行根预算与有界反馈；依赖 M2a 和冻结 BudgetProfile | 目前不存在，拟默认 false；关闭仅停止新运行准入，已有任务继续原策略/可控停止，已用额度不清零 | profile/补查树/真实 guard、默认/开关双路径/超时/回退测试 |
| `FF_V2_AGENT_TASK_LIFECYCLE_V1` / `agent_task_lifecycle_v1` | M3 持久 Task 所有权/恢复；依赖 M2a/b、原 Office/产物控制 | 目前不存在，拟默认 false；关闭不遗弃在途 Task，不重放未知副作用 | 状态迁移、执行代次、幂等/取消/恢复/关闭后对账及旧任务策略 |

这些是可审阅命名提案，不是配置冻结或开工许可。若复用现有守卫能完整表达独立关闭边界，应删去不必要的新旗而不扩建框架。实施时每旗须登记 `.env` 授权值、紧邻中文目的/依赖/数据边界/回退注释、`.env.example` false、两 YAML 镜像、真实守卫、off/on/timeout/failure/rollback/隔离/审计测试与 API 重启要求；当前未做这些改动。

### 8.3 待冻结参数与授权差异

| 项 | 既有事实 | 待冻结产物/决定 |
| --- | --- | --- |
| 根 deadline/调用上限 | [bounded 合同](../api/bounded_chat_agent_v1.md) 11-03/04 已批准取消固定调用次数及新任务 300 秒；源码 `deadline=None`、`recursion_limit=sys.maxsize` | 不是待修 bug；M2b 按写作/知识/附件/异步样本制定 profile。新限制改变既有行为，需明确策略/范围，不在 M1 恢复老值 |
| BudgetProfile | 现有模型用途预算、Execution reserve/complete、局部回执 | 逻辑 step、attempt、model、token、费用币种/价格版本、UTC deadline、wait expiry、used/reserved/unknown、交付保留；本轮未采样新请求，数值未冻结 |
| 补查树 | 原 Evidence Delta 至多一次；附件语义修订至多一次；技术恢复有自身单次限制 | 设计建议目标修订最多 2 轮、每知识能力最多 1 次；**不是已批值**，更严现有规则优先；不能把技术重试误计逻辑补查或借新任务重置 |
| 检索质量 | 原回放 20→8、每文件配额与 preview/chat 不同 | Top 3 一条直接支持为建议；保留原首项正确对照，不降低历史预期；冻结语料/范围/成功与降级判定 |
| 检索时限/槽位 | 审计记 preview 外层 12 秒、2 槽、展示 8、每文件 2、rerank 1 并发/2 秒保留 | 现有行为观察，非生产 SLA；按实际加载/取消后底层退出核对，不直接推广到全 Agent |
| 容量/时延 | A 单机；B 无真实部署负载证据 | C、Q、检索/重排/Office/模型槽位、文件规模、首反馈/完成耗时、p95/p99/错误率/恢复时间；D0 各批确认，M4 实测后声明 |
| 请求预算 | 原审计最多 16 并含失败尝试 | M1/升级逐个必要真实样例、负例和外发对象；不沿用过期额度，也不机械全格式重跑 |
| G4-A 范围 | SQLite DELETE；trace_export pending 无 DLQ；Office recover_interrupted 置 failed | D1 逐文档 ACL、D2 Office 语义、D3 trace_export、D4 WAL 的 A 范围通过或书面排除；安全门禁不可排除 |
| 旧运行与回退 | state.json/events.jsonl/checkpoint.sqlite 版本不同；旧产物各有 family 规则 | 保存旧字节/原记录；旧 completed→legacy unknown；旧 graph 兼容执行/验证迁移/明确停止；不让旧程序读新 checkpoint |

补查计数评审样例（纸面，不执行）：同一目标修订 r1 的 requirement A 在核验轮 1 触发知识能力 K 内一次补查，上层已用 1、K 已用 1；K 再次补查即拒绝，不能因重新委派清零。核验轮 2 可以只修候选表达；如果尝试再次对 K 补查仍拒绝。用户实质修订到 r2 后，新 requirement/缺口须有明确关系；r2 的局部计数是否可开始按冻结策略，但根 used/reserved、截止、已发生调用始终继承，不能用改措辞刷新额度。更严既有一次修订规则仍优先，未在 M0 放宽。

## 9. M2 准入清单与后续顺序

| 门槛 | 当前结论 | 解除条件/责任 |
| --- | --- | --- |
| A G0–G3 收口 | **BLOCKED**；G0 一版通过，G1/2/3 未全通过 | 【验收BUG-004】同候选加载后的 G0、目标慢流/条件通过、双账号、知识/混合/Office/KB 连贯证据；负责人验收 |
| G2 历史撤权与同请求审计 | 候选修复+I 红绿通过，目标未通过 | 修前/共享边界/修后和目标加载/负例共同闭合，不仅看一个对象 |
| G4-A | **BLOCKED** | SQLite/Office/outbox/ACL/MCP 按 A 范围证据或书面排除；安全门禁保留 |
| A 签收及干净 checkpoint/tag | **BLOCKED** | 可恢复且可复现的明确基线，源码/资产/配置/状态/加载对应；本任务无 Git 写授权 |
| M0 退出 | **PARTIAL** | 本文映射/矩阵/诊断/盘点已做；最终加载基线、预算/容量冻结、M/P 决定未完成，不自报 M0 全过 |
| 跨层 ADR | **PENDING_REVIEW** | 负责人评审 [草案](../decisions/2026-11-13-goal-contract-and-completion-receipt-v1.md)，有明确批准记录；草案不算批准 |
| M/P 关系 | **PENDING_DECISION** | 确认专项挂接与对应 P 门禁；若替换须另批并同步治理/执行计划，本轮不改 |
| 配置/预算/开关冻结 | **BLOCKED** | M2a 只兼容影子；M2b/M3 启用前完成 §8 表与镜像/关闭测试，不用历史 all-on 代替 |
| 无未关闭 P0 修复 | **NOT_PROVEN** | 修复执行者出关闭清单，负责人核对 G2/G3 与当前 P0；不凭代码或用例数判断 |

只有上述 M2 前置条件满足，父会话才可安排 **M2a → 影子对账通过 → M2b → 按能力 M2c**。需要新异步生命周期的 M2c 能力必须同时满足相关 M3 合同与恢复/幂等验证才切换。M3 在 M2a/b 及一条目标长任务基线之后；M4 在 A 签收和 B 环境/账号/权限/并发输入之后；M5 核对全部冻结必过项，仅补受变更影响、过期或缺失证据。

待负责人决定只集中于：M/P 关系；ADR 跨层合同和 Step 兼容语义；A 的剩余 G4 范围/条件验收；新预算/补查/质量/容量值及启用范围；最终基线与后续阶段切换。D0 已选 A/B 分批、D5 已选私有运维身份读取，不重复提问。目标维护/模型外发/发布操作按修复交接的具体对象和已有授权协调，不由本文重新审批或放行。

## 10. 本次检查与交付边界

完成检查：读取精确 V2.1 附件；核对 12 个原场景，S01–S12 无缺项/重复，U01–U20 连续；复用并抽查 G0/G2/R3-04/SQLite 原始 JSON 与 Office/身份 JUnit，核对后续隔离补投/WAL 记录范围；静态读取关键合同/源码；核对 152 开关名称和表内布尔值；写入前检查目标文件不存在。两份文档 UTF-8 可读、无替换字符，本地文件链接均存在。没有运行测试来重复证明已存结果，也没有触发应用导入、Container 或数据库访问。

文档回退仅为撤去本次新增两文件；若已被他人续写，先协调，不覆盖其变更。原审计和验收证据继续保留。当前交付可供负责人审阅与父会话排期，**不能作为 M0/M1 完成、ADR 获批或 M2 已获准的证明**。
