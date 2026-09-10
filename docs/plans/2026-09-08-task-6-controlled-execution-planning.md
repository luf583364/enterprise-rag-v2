# 任务 6：固定计划与受控动态规划共用执行主链 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 简单请求继续直接编译固定计划；确需组合能力的请求由一个受控 Planner 提出候选，经服务端验证后交给唯一 PlanExecutor 执行，并提供可追溯的计划修订和真实任务进度。

**Architecture:** 沿用 `Query Routing -> Execution -> Evidence -> Analysis -> Delivery`。LangGraph 仅适配五层宏观阶段流转；Skill 声明、计划验证、Tool DAG 调度、证据充分性和事实验证仍由现有边界负责。先验证固定路径接线，再开放动态规划与最多一次补充执行，不同时重写五层主链。

**Tech Stack:** Python 3.11+、FastAPI、Pydantic v2、现有 Skill Catalog / ExecutionPlan / PlanExecutor / FiveLayerRuntime；LangGraph 在适配批次核对官方文档、许可证和依赖兼容性后固定版本。前端沿用 Vue 3、Pinia、TypeScript、现有 SSE 和 Vitest。

---

## 1. 状态、范围与执行原则

- 编制日期：2026-09-08，Asia/Shanghai。
- 状态：**已部分实施，任务 6 整体尚未完成。** 已接通固定知识问答的 LangGraph 宏观适配，以及知识问答、附件全文和定向检索的真实执行进度。动态组合所需实际业务样例和跨层合同尚未落实；不创建空开关或把固定模板强行改成模型规划。已做代码/配置/文档修改及小范围定向验证，未重启 API、未迁移数据库、未提交。实际范围与结果见第 9 节。
- 启动后续（同日 14:05）：用户启动时发现项目 venv 缺少 LangGraph；已补齐真实启动环境依赖，并用该 venv 完成 20 项定向复验。API、前端与 LauncherMode 均恢复就绪，详见[执行报告修复记录](../reports/2026-09-08-task-6-execution-baseline.md)。最初“系统环境已安装”不能等同于桌面启动环境已就绪。
- 来源：[系统渐进式重构任务包](./2026-09-07-frontend-refactor-task-bundle.md)任务 6；承接[任务 5 实施记录](./2026-09-08-task-5-query-routing-consolidation.md)第 9 节。本文是实施安排，拟新增 DTO、开关与接口不能当作已经发布的运行时契约。
- **只做当批涉及功能的小范围定向测试，不进行全量回归。** 不运行无文件路径的 pytest、全量 Vitest、整个 `tests/evaluation/`、全项目构建或全站端到端巡检。局部测试通过不代替负责人决定的合并、上线或阶段切换门禁。
- 工作区含任务 1–5、知识库 Skill 等未提交改动。执行前记录当时分支、相关差异和有效配置；不重置、不清理、不覆盖其他工作，不将混合工作区整体提交。
- 用户已确定的附件规则继续有效：附件随来源会话删除；附件中心只汇总现存自有会话；首版不支持把历史附件直接用于另一会话提问。
- 按下列批次顺序推进。涉及既有契约即可完成的整理和定向验证持续进行；新业务含义、新授权组合或跨层合同变更，先交出具体 ADR、DTO、样例和失败策略，再在相关实施节点完成负责人审阅。不为编写本计划重复征求授权。

## 2. 已核对现状：可以复用什么，缺口在哪里

下列为编制时工作区事实；执行当天重读相关文件，尤其不能仅按 HEAD 推断状态。

| 位置 | 当前事实 | 本任务处理 |
| --- | --- | --- |
| `apps/api/app/application/goal_execution_resolver.py`、`docs/api/goal_execution_resolution_v1.md` | 任务 5 已去除普通聊天重复旧路由，并发布 Goal 到执行边界的兼容解析；附件和 fixed-E0 原生入口仍有各自已验证的 guard/compiler | 消费同一 RoutePlan/ScopeGrant，逐个接入现有入口；不强制把所有原生路径重新塞进兼容解析器 |
| `apps/api/app/application/skill_catalog_provider.py` | 当前内置 Catalog revision 2 只有 `knowledge.answer-policy@1.1.0`，manifest revision 2 | 不能把“已有附件 Tool”当成“已有可组合附件 Skill”；先审核并发布必要声明 |
| `docs/api/enterprise_skill_runtime_v1.md`、`fixed_e0_skill_plan_compiler.py` | selected-scope 扩展已支持原授权范围内选择 1–3 个 KB，一库一节点，共享 10 秒预算；编译输入 V2 不代表执行结果已经切到 V2 | 复用现有固定多库计划和并行调度；保持当前任一选中库失败则整次明确失败的语义 |
| `domain/skill_runtime/selection.py` | SkillSelectionCandidate 只建议每个 Goal 的一个 Skill pin，不接受通用参数、资源、预算或可执行计划 | 新建独立 PlanDraft 契约；不扩大旧候选 DTO 的权限 |
| `temporary_attachment_execution_plan_compiler.py`、`domain/agent_run/attachment_full_text_execution.py` | 全文编译器要求一个正式全文 Goal、精确附件 grant；执行请求可绑定多份附件，现有模板仍为一个 Tool 节点，1 次调用、60 秒执行预算 | 两份附件不自动等于动态 DAG；先证明现有模板能否完整满足比较需求，不能按文件数强制调用 Planner |
| `attachment_full_text_primary_runtime.py`、`execution_evidence_orchestrator.py` | 全文路径实际调用 ExecutionEvidenceOrchestrator，后者具备 Evidence 充分性判断及有限 delta 的接线 | 复用阶段服务；避免 LangGraph 外层又套一次已有补充循环 |
| `domain/agent_run/delta_replanner.py`、`plan_validator.py` | 现有 delta 最多一次，仅选择原计划中允许再次执行的节点；`validate_delta` 拒绝新增节点和改写执行输入 | 原 V1 保持；动态新增方法/节点须另立版本化补充计划合同与验证入口 |
| `domain/agent_run/planning.py` | AgentAnalysisPlanner 是确定性模板规划器；现有 `FF_V2_AGENT_RUN_PLANNER` 不代表模型动态规划已启用 | 不复用旧开关名称，不将旧类改造成自由 Agent |
| `application/plan_executor.py`、`current_orchestration_runtime.py` | 已有唯一 Tool 调度器、共享执行预算、取消、结果验证，以及请求级幂等/缓存 | 不另写 Skill 调度器；补充的是规划入口和请求级预算衔接 |
| `application/five_layer_runtime.py`、`current_five_layer_runtime.py` | 已有框架中立 FiveLayerRuntime 及多版本状态/patch 校验；当前依赖声明与实现中未发现 LangGraph 适配器 | 在既有协议外侧适配，不把 LangGraph 类型带入领域 DTO；不把 Tool 的 OrchestrationRuntime 当成五层宏观 Runtime |
| `domain/agent_run/task_progress.py` | TaskProgressViewV1 只有 execution/evidence/analysis/delivery 四阶段；没有规划阶段、节点列表或明确的 failed/cancelled 状态 | 保留 V1；节点进度采用独立 V2 投影和版本化传输 |
| `domain/observability/execution_evidence_trace.py` | 已有执行 trace、DAG 父子关系与轮次/关键路径投影 | 复用身份和完成事实；它不等于已经有实时节点 SSE，不能把内部图原样发给用户 |
| `application/artifact_resolver.py` 及 LangGraph-ready ADR | 当前 Artifact Resolver 是请求级、有界、进程内解析器，不提供跨进程持久恢复 | 首版采用请求生命周期内运行；不增设 checkpoint 数据库、长期记忆或跨进程恢复 |

当前本地相关开关为 true：`FF_V2_GOAL_EXECUTION_RESOLUTION_V1`、`FF_V2_SKILL_CATALOG_V1`、`FF_V2_SKILL_FIXED_E0_COMPILATION_V1`、`FF_V2_SKILL_FIXED_E0_PRIMARY_V1`、`FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1`、`FF_V2_SKILL_KNOWLEDGE_SELECTED_SCOPE_V1`、`FF_V2_TASK_PROGRESS_VIEW_V1`。`FF_V2_SKILL_RESOLVER_SHADOW_V1=false`。这些值只表示配置文件意图，不能证明运行中的进程已重载，更不代表任务 6 能力已存在。

## 3. 首版范围与完成口径

### 3.1 场景安排

| 场景 | 默认走法 | 验收重点 |
| --- | --- | --- |
| 单份已就绪 PDF 全文总结 | 已审核固定全文模板 | 不新增 Planner 调用；不重复读取记忆或解析上传文件；覆盖与引用仍经原链路验证 |
| 已授权的 1–3 个 KB 问答 | 现有 selected-scope 固定模板 | 不重新做一套多库调度；仅执行所选 KB；共享预算与故障语义不变 |
| 同一当前会话的两份附件，概括并比较指定主题的异同 | 首批组合候选；先检查现有全文模板及 AnalysisDirective 是否已完整覆盖 | 完全覆盖则继续固定执行；只有缺少组合模板且正式 Goal、输入、Scope、Evidence 和 Analysis 都支持时才交给 Planner |
| 附件与制度 KB 联合对照 | 后续扩展候选，首版默认不启用 | 当前附件精确 grant 不能直接混入 KB；需另行批准资源组合、证据与分析合同，不能因为两个 Tool 存在就放行 |

首批动态验收用例必须在 6.1/6.2 形成明确闭环：自然语言样例、权威 Goal、授权资源、至少两个 Skill 实例的候选组合、逐项证据要求、允许的分析与预期交付。**若现有固定模板已覆盖所有已批准样例，先交付固定路径改进；不得人为关闭模板制造动态样例，也不得宣布动态功能已验收。** 此时提交一个具体组合契约草案，待其边界确认后继续动态验收。

### 3.2 首版明确不做

- 第三方 Skill 下载、目录扫描、热加载、任意代码/SQL/Shell/网络地址执行、自由多 Agent 循环、业务写操作。
- 新顶层 Router、第二次独立记忆读取、Execution 自行重解释用户 Goal、重新签发或放宽 grant。
- 全部旧路由迁移、所有业务/报表路径同时改用 LangGraph、把每个函数包装成 Skill。
- 持久化 checkpoint、跨进程断点续跑、长期自主任务；现有交付存储按原路径保留。
- 预先建设通用答案缓存或重做解析/索引系统。只有局部基线证明重复读取/切分是瓶颈，才安排同版本、同授权下的最小复用。

### 3.3 四项成果分别验收

1. 固定路径：保持既有功能，简单请求零新增规划调用。
2. LangGraph：通过真实受控入口推进阶段，工具仍仅由 PlanExecutor 调度，关闭后回到原 Runtime。
3. 动态规划与有界补充：至少一个批准的组合场景贯通；非法草案零工具调用；缺口可补则最多一轮，不可补则明确终止。
4. 真实进度：规划、已验证步骤、节点执行和答案核验状态可区分；取消/失败/修订不会被旧事件覆盖。

只完成其中一项时按该项报告，不能把安装框架、通过 fake 测试或出现 Todo 列表当作整个任务完成。

## 4. 必须保持的合同与运行边界

执行前重点阅读：

- `docs/api/query_envelope_v1.md`、`docs/api/route_plan_v1.md`、`docs/api/goal_execution_resolution_v1.md`。
- `docs/api/enterprise_skill_runtime_v1.md`、`docs/api/attachment_full_text_analysis_v1.md`、`docs/api/evidence_sufficiency_delta_v1.md`。
- `docs/api/five_layer_runtime_v3.md`、`docs/api/execution_result_v1.md`。
- `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`、`docs/decisions/2026-07-31-langgraph-ready-runtime-foundation-v1.md`。
- `docs/decisions/2026-09-01-skill-capability-tool-separation-v1.md`、`docs/decisions/2026-09-01-skill-execution-plan-entry-v1.md`、`docs/decisions/2026-09-01-agent-run-task-progress-projection-v1.md`、`docs/decisions/2026-09-08-knowledge-skill-selected-scope-v1.md`。

```text
同一个 RoutePlan / ContextPacket / ScopeGrant
    -> 授权 Skill 快照 + 模板覆盖判定
        -> 完全覆盖：固定编译（不调用 Planner）
        -> 可组合且已启用：一次模型候选 -> 严格验证 -> 受控模板组合编译
        -> 不支持/拒绝/输入不完整：既有类型化终态或 QR 澄清边界
    -> ExecutionPlan -> 唯一 PlanExecutor -> 类型化执行结果
    -> Evidence 充分性
        -> 足够：Analysis 核验 -> Delivery -> 原交付/存储/传输
        -> 有合法缺口且预算足够：同一编排器发起最多一次补充 -> 再验证
        -> 不可补充：已批准的局限交付或明确拒绝
```

- 五层切换保留 request/trace、actor/workspace/session、RoutePlan/grant hash、release/data-profile/source-binding 等版本关系；每次资源使用和交付前继续检查撤权与失效。
- 覆盖判定同时检查所有 Goal、必需输入、证据类型/维度、所选资源和允许的 Analysis/Delivery 形状。不得丢掉一个 Goal 后宣称模板覆盖。
- Planner 的输出是不可信候选。服务器生成正式计划 ID、版本、hash、节点 ID 和执行绑定；模型返回一个 hash 不构成可信证明。
- Skill 输出引用只有在发布的输入/输出 schema 允许时才能成为后续节点输入；不能把原始 Tool payload、SQL 或任意字符串直接拼接为下游调用。
- 领域状态仅含安全引用、版本/hash、生命周期、预算投影和安全错误码。原始问题及必要材料仅经现有授权工件解析；不放进 Graph State、checkpoint、图可视化或普通日志。
- 阶段节点沿用 `Artifact-first, Patch-second`，校验 patch 的拥有层与绑定关系；LangGraph 状态合并不能绕开既有校验器。
- 调用次数、实际模型请求次数、token 与时间分别记账。附件分析可能包含多次 map/reduce/verify 模型调用，不能用“一个 Tool”充当“一次模型调用”。

## 5. 分批执行计划

新增路径均为**拟新增**；开工若已出现同职责实现，优先复用并在执行记录中修订文件清单。各批不单独要求提交；沿用当前批次最后统一整理的安排。

### Task 6.1：锁定首批场景、基线与设计评审材料

**Files:** Inspect：第 2、4 节文件、`apps/api/app/application/container.py`、`apps/api/pyproject.toml`；Create：`docs/decisions/2026-09-08-controlled-execution-planning-v1.md`、`docs/reports/2026-09-08-task-6-execution-baseline.md`；Modify：本计划的执行记录。

1. 核对任务 5 原生入口、当前 Skill Catalog、相关配置和未提交差异，记录本次负责的文件范围。
2. 以单 PDF、双附件、1/2/3 KB 各一个小样例走读调用链，填写 Goal→Skill/模板→Capability→Tool→Evidence→Analysis→Delivery 表；区分已运行路径、仅有类型和未实现路径。
3. 对双附件案例明确“比较主题、比较维度、允许的结论、逐项引用”。检查同一 Goal 是否已支持多附件及所需 AnalysisDirective；固定模板已覆盖则不再设计重复组合。
4. 形成 ADR 草案：五层归属、唯一执行入口、首批组合、失败/部分结果语义、预算、三组开关、无持久恢复的取舍。涉及新 Goal/授权/两层合同的部分附正反样例供负责人审阅，未经确认不启用该分支。
5. 固定少量本地合成样例及其 hash，单独保存为任务 6 验证样例；不改历史冻结 eval，不自动采集客户数据进训练集。
6. 运行 6.1 的局部基线命令；若失败，先分清当前工作区既有问题与本任务阻塞点。记录阶段耗时、工具/模型调用、token 可观测性，不要求先跑全量测试修复所有历史失败。

**完成证据：** 有一份可评审的场景/契约/预算表；原固定路径的实际限制写清；动态分支的可执行场景或明确合同缺口已定位。

### Task 6.2：授权目录、模板覆盖与 PlanDraft 契约

**Files:** Create：`docs/api/execution_plan_draft_v1.md`、`apps/api/app/domain/skill_runtime/plan_draft.py`、`apps/api/app/application/skill_template_coverage.py`、`packages/shared-types/src/executionPlanDraft.ts`、`apps/api/app/tests/test_execution_plan_draft_contract.py`、`apps/api/app/tests/test_skill_template_coverage.py`；Modify：`apps/api/app/application/skill_catalog_provider.py`、`docs/api/enterprise_skill_runtime_v1.md`，必要时对应 Manifest/input/template 契约及共享导出。

1. 写正反契约测试：固定版本 pin、未知字段、未知 Goal、过期快照、未授权 Skill、遗漏证据要求、重复/无环依赖、错误输入 schema。先确认新模块缺失导致预期失败，再实现最小 DTO/纯判定函数。
2. 分开定义模型候选和服务端封存请求。候选允许：已提供的 Goal/Requirement ID、精确 Skill pin、候选步骤局部别名、schema 允许的输入引用和依赖；不接受执行资源 ID、任意参数对象、SQL、代码、预算、权限或重试策略。
3. 服务端外壳绑定 schema_version、request/RoutePlan/grant/runtime refs、授权目录 id/hash、规划轮次、生成/过期时间；引用完整材料时必须通过本请求授权解析器，模型无法选择外部工件。
4. 覆盖器返回 `covered / composable / unavailable` 的类型化结果及安全原因。`composable` 必须有可覆盖全部要求的已授权声明组合，不能仅靠“目录中有两个 Skill”。
5. 只注册首批真实需要的内置 E0 Skill 声明，精确绑定 input/output/template 版本与 hash。当前 Catalog 中 `knowledge_answer` 与 RoutePlan 中正式 Goal 名称的映射必须显式审核，不能用字符串近似匹配。
6. 附件 Skill 若需要按资源子集生成多个实例，定义新的受控编译请求/模板；保留现有全文 V1 的精确 scope 约束，不删除 guard 来迁就组合。发布前先完成 6.1 的合同审阅。
7. 运行本批定向契约与覆盖测试；断言单 PDF 与现有 1–3 KB 路径仍命中固定模板、Planner 调用为 0。

**完成证据：** Catalog、input schema、模板和 Goal 映射一一对应；旧 SkillSelectionCandidate 行为不变；正式计划尚不能直接由候选触发工具。

### Task 6.3：固定路径接入 LangGraph 宏观适配器

**Files:** Create：`apps/api/app/infrastructure/orchestration/langgraph_five_layer_runtime.py`、`apps/api/app/tests/test_langgraph_five_layer_runtime.py`；Modify：`apps/api/pyproject.toml`、`apps/api/app/application/container.py`、`apps/api/app/application/fixed_e0_primary_runtime.py` 以及确需注入宏观 Runtime 的附件入口；Inspect/Reuse：`five_layer_runtime.py`、`current_five_layer_runtime.py`、`artifact_resolver.py` 和现有状态/patch 校验；配置文件见第 7 节。

1. 从当前协议实现中提取或复用必要的节点调用/patch 校验 seam，先写 fake 节点的阶段顺序、条件边、撤权、取消、状态篡改测试；不要复制整份 CurrentFiveLayerRuntime。
2. 在实施当天核对 LangGraph 官方 API、许可证、Python/Pydantic/AnyIO 兼容性与依赖，固定实际验证版本，记录解析后的依赖。只引入适配所需依赖，不顺带安装 Deep Agents、LangSmith 或另一套 Agent 平台。
3. 实现 Infrastructure Adapter，由应用容器选择 Current 或 LangGraph Runtime。先接一个已工作的 fixed-E0 场景；只支持已验证的状态版本，未接入版本保持原路径或明确不支持，不能伪装实现全部 V2/V3/V4。
4. Graph 只推进阶段和条件边；execution 阶段仍调现有 PlanExecutor 入口，严禁 ToolNode、自建并发池、框架自动重试执行工具。当前已有补充循环先由原有唯一拥有者执行，外层不得再循环。
5. 首版不启用持久 checkpoint、远程 trace 上传或恢复端点；请求结束释放工件。取消使用现有 cooperative control，引用失效和异常必须走类型化终态。
6. 测试 Current 与 LangGraph 各自使用独立 fake 工具的等价结果、节点调用次数、引用、失败和取消；真实请求只能选其中一个，不双执行。

**完成证据：** 固定路径通过一个真实入口选中适配器；Planner 仍未启用；关掉适配开关后原 Runtime 能工作。此批失败不影响继续使用现有固定计划。

### Task 6.4：候选验证、组合编译与请求预算

**Files:** Create：`apps/api/app/application/execution_plan_draft_validator.py`、`apps/api/app/application/skill_composite_plan_compiler.py`、`apps/api/app/application/execution_planning_service.py`、`apps/api/app/tests/test_execution_plan_draft_validator.py`、`apps/api/app/tests/test_skill_composite_plan_compiler.py`、`apps/api/app/tests/test_execution_planning_budget.py`；Modify/Reuse：`apps/api/app/domain/agent_run/budget.py`、`apps/api/app/application/plan_executor.py`、既有固定编译器及执行控制上下文。

1. 先写非法草案拒绝测试：外来/过期 pin、scope/hash 篡改、缺依赖、环、类型不匹配、额外资源、预算不足、已撤权；使用会记录调用的 fake，明确断言 **工具调用为 0**。
2. 按顺序验证身份和版本闭合→授权 Catalog→Goal/Requirement 覆盖→精确模板与输入 schema→依赖关系→资源/能力子集→预算。沿用现有决定授权的谓词，不重新复制一套权限判断。
3. 由服务器实例化已审核模板，生成稳定节点标识、封存输入和 ExecutionPlan；同一 Skill 可有多个授权实例，但工具选择与节点参数来自模板/服务器。对展开后的完整 DAG 再运行现有 PlanValidator。
4. 如旧固定编译器只能接收单一或精确 scope，请新增明确版本的组合编译输入；不可伪造 RoutePlan、裁掉其他 Goal 或重签 grant 复用旧接口。
5. 用一个请求级预算衔接规划与两轮执行：首次规划候选上限 1 次、补充候选上限 1 次；Tool 调用、模型调用、token/费用、墙钟截止时间分别统计。以上次数是本计划首版建议，正式参数在 ADR/配置表落定后才启用。
6. 截止时间使用单调时钟，补充轮次扣除实际已耗时，不以批次返回的截断耗时重置预算；每次调用先预留、结束后结算。并行分支共享预留锁，无法满足上限时不得同时越限发起。
7. Tool/SDK 技术重试与 Evidence 补充单独计数、共享剩余额度；禁用未受控的自动模型修复/重试。已有 Analysis map/reduce/verify 调用须通过现有 provider 边界计入预算，不在 Execution 中接管 Analysis 逻辑。
8. 运行本批测试，使用 fake clock/同步屏障验证并发与截止时间；保证既有 V1 delta 校验完全保留。

**完成证据：** 合法草案只能编译为现有执行合同；模型不能扩大 scope 或预算；原固定路径预算和结果语义无变化。

### Task 6.5：接入单次模型 Planner 与明确失败策略

**Files:** Create：`apps/api/app/application/execution_planner_provider.py`、`apps/api/app/infrastructure/llm/execution_plan_draft_provider.py`、`apps/api/app/tests/test_execution_planning_service.py`、`apps/api/app/tests/test_execution_planner_provider.py`；Modify：6.4 的 planning service、`apps/api/app/application/container.py`、首批原生请求入口和配置。

1. 定义 provider 协议：只返回不可执行候选，不持有 DB/session store/Tool registry，也不能直接生成最终答案；基础模型请求、凭据与取消机制复用现有设施。
2. 在调用模型前完成权限过滤与模板覆盖判定；只给出当前 Goal、必要的安全上下文、相关 Skill 元数据及允许的输入引用。不把全部 Skill 文档或原文件正文无差别装入提示词。
3. 固定覆盖直接返回编译结果；只有 `composable` 且动态开关开启才调用 provider 一次，再交给 6.4 验证和编译；不新增顶层语义路由。
4. 失败策略：格式/版本/计划非法、provider 超时、预算不足均返回安全类型化原因；权限/版本失效直接 fail closed。已有固定覆盖应在调用前使用；没有完整覆盖时不能失败后只执行部分旧路径冒充成功。
5. 输入缺失使用既有 QR 澄清交接，若当前合同没有该回程则明确不可用并在 ADR 标记合同缺口；禁止 Execution 自建会话历史或模型多轮追问循环。
6. 对首批批准组合贯通真实入口、fake Planner/Tool、真实验证器与 Evidence/Analysis/Delivery；再做一次有界真实模型冒烟，记录是否实际执行及失败原因，不能以 stub 结果宣称模型已验证。

**完成证据：** 固定场景 0 次 Planner；动态场景一次候选、一次服务端验证入口、同一 PlanExecutor；失败无越权或隐藏降级。

### Task 6.6：Evidence 驱动的最多一次补充执行

**Files:** Create：`docs/api/execution_supplement_plan_v1.md`、`apps/api/app/domain/agent_run/execution_supplement_plan.py`、`apps/api/app/application/execution_supplement_validator.py`、`apps/api/app/tests/test_execution_supplement_plan.py`；Modify：6.4/6.5 的 planning service、`apps/api/app/application/execution_evidence_orchestrator.py`、LangGraph Adapter 的条件边及批准的 Evidence/Analysis 交接；Reuse：`delta_replanner.py`、`plan_validator.py` 的 V1 路径。

1. 先区分两种行为：原 V1 在原节点中选择补执行；新版本允许在原授权 Skill/资源集合内用不同合法方法补一个类型化缺口。后者在新契约审阅通过前不得启用，不能降低 `validate_delta` 的限制。
2. 新补充合同绑定父计划/证据包 hash、未满足 Requirement、历史尝试与终态指纹、可复用依赖结果、原 Catalog/grant/runtime refs、剩余预算及唯一补充序号。
3. 新方法/节点也只能展开原已授权模板与资源，重新验证输入/输出、Evidence 覆盖和数据绑定；不因首轮空结果去查其他库/会话，不重复相同终态指纹。拒绝、撤权、版本失效不可重规划绕过。
4. 明确一个循环拥有者：将必要的单轮 execution→evidence 步骤提为可复用服务，由宏观编排控制轮数，或保留现有编排控制；同一请求不能同时启用两套循环。Evidence 和 Analysis 触发的缺口共享同一个补充次数，不能各补一次。
5. 每次补充生成新 revision，保留原计划、修订原因、证据与结果引用；复用依赖必须重新验证其身份、版本与授权，不能通过把成功节点改名来重放。
6. 剩余预算不足、无合法方法或第二轮仍不足时，按既有证据策略返回局限交付/拒绝；知识库路径现行“后端故障整次失败”规则保持，不能统一改成部分成功。
7. 定向证明：第一次不足→补充→足够；不足→无合法补充；第二次仍不足→停止；授权失败→零补充；取消/超时→不派新节点；成功依赖只执行一次。

**完成证据：** 每请求最多两轮 Tool 执行批次，动态 Planner 最多“首次一次＋补充一次”；V1 防扩权测试不变，新合同有独立拒绝测试。仅通过原 V1 测试不能算动态补充完成。

### Task 6.7：真实节点进度、安全 SSE 与聊天展示

**Files:** Create：`docs/api/execution_task_progress_v2.md`、`apps/api/app/domain/agent_run/task_progress_v2.py`、`apps/api/app/tests/test_execution_task_progress_v2.py`、`apps/api/app/tests/test_execution_task_progress_sse.py`、`apps/web/src/components/ExecutionTaskProgress.vue`、`apps/web/src/components/ExecutionTaskProgress.test.ts`、`apps/web/src/stores/chat.execution-progress.test.ts`；Modify：`apps/api/app/application/plan_executor.py`、`apps/api/app/schemas/events.py`、`packages/shared-types/src/events.ts`、`apps/web/src/types/events.ts`、`apps/web/src/utils/sseParser.ts`、`apps/web/src/utils/sseParser.test.ts`、`apps/web/src/stores/chat.ts`、`apps/web/src/views/DialogueView.vue`，以及实际 SSE 发送边界。

1. 发布独立 V2 投影：请求/AgentRun 绑定、单调事件序号、可空的计划引用（规划前尚无正式计划）、计划 revision、阶段状态、已验证节点列表及安全原因。保留 TaskProgressViewV1 的四阶段语义。
2. 节点状态候选为 pending/running/completed/failed/cancelled/blocked；阶段另有 planning、Evidence、Analysis、Delivery 及局限/拒绝终态。正式枚举、状态转换、修订替换和终态锁定写入契约，禁止 UI 任意拼接。
3. 计划被验证前只显示“正在规划”，不把模型 Todo 渲染为已生效节点；验证后来自 ExecutionPlan，running/terminal 来自 PlanExecutor 的真实通知与结果。复用 trace 的节点/轮次关系；工具完成不等于答案已核验。
4. 通过只观察事实的有界通知接口连接调度器与传输；消费者慢时合并中间快照、保留终态，不阻塞 Tool 调度或无限缓存。日志/进度投影不能改变执行结果；授权审计失败仍按原控制面规则处理。
5. 候选新增 `task_progress` SSE 事件，携带明确 schema_version；同批更新后端事件、canonical shared types、前端 re-export 说明、解析器和契约测试。不得再复制一份 CitationItem 或改写原 answer_view/answer_delta/done 语义。
6. 前端以账号、会话、消息/请求、AgentRun、revision、sequence 约束更新；丢弃旧轮次/重复/乱序事件，切换会话、重发、退出登录和取消后不能污染当前消息。消息正文继续由现有 Delivery 数据驱动。
7. 使用简洁的阶段说明和可折叠步骤列表，不增加独立管理页面；不展示内部 tool/source/hash、原文件内容或伪造百分比。任务 3 上传进度继续使用自己的任务 ID 和状态机。
8. 不因 SSE 重连自动重跑请求或承诺断点恢复；复用现有取消/中断行为。增加终态、断连、老客户端忽略未知事件和新客户端处理旧服务端无进度事件的测试。

**完成证据：** 用户看到的执行完成/失败/取消均有服务端事实依据；工具已完成但 Analysis 未通过时，不显示“任务成功”。

### Task 6.8：分批配置启用、局部对照与交付记录

**Files:** Modify：第 7 节配置文件、`docs/architecture/system_operating_guide.md`、6.1 ADR/报告、本计划、总任务包；Create：`apps/api/app/tests/test_execution_planning_config.py`。

1. 完成类型默认值、根 `.env` 中文说明、`.env.example` 和两份 YAML 的同步，补配置一致性与依赖失效测试；配置组合不能跳过授权前置能力。
2. 按“Current＋固定→LangGraph＋固定→LangGraph＋动态→进度展示”逐级验证；每一级只用本任务场景。动态或补充合同未通过时保持对应能力关闭，其他已满足条件的批次可继续。
3. 汇总各批已通过用例，按节点去重；只有最后改动触及的边界才重跑，不再无差别跑一遍全部列出的命令。
4. 按第 8 节做小样例质量/时延对照和开关回滚检查，记录真实模型/浏览器冒烟是否完成及限制，不承诺总体提速。
5. 更新 operating guide：入口、消费/产出合同、目录/模板注册、预算、失败与撤权、取消、补充次数、进度、无持久恢复边界、停用与替换方式。
6. 按第 9 节清单交付实际文件、开关值、重启情况、测试结果、未完成门禁和回滚方式。未经负责人安排不切生产流量、不删除旧 Runtime、不整体提交工作区。

## 6. 小范围定向测试安排

以下保留**按批执行的定向命令清单**；已运行的文件、用例数量和限制以第 9 节及执行报告为准。动态分支的测试文件尚未创建，不能把下表当作已全部执行。从仓库根使用已装项目依赖的 Python；必要时仅为当前终端设置 `$env:PYTHONPATH = 'E:/TraeWorkStation/enterprise-rag-v2/apps/api'`。新增测试文件由对应批次创建后才运行。

| 批次 | 定向命令 | 关键预期 |
| --- | --- | --- |
| 6.1 固定基线 | `python -m pytest apps/api/app/tests/test_knowledge_skill_selected_scope.py apps/api/app/tests/test_attachment_full_text_primary_runtime.py -q` | 现有选库与全文行为可复现；失败原因先归属，不扩大全库检查 |
| 6.2 合同/覆盖 | `python -m pytest apps/api/app/tests/test_execution_plan_draft_contract.py apps/api/app/tests/test_skill_template_coverage.py -q` | 新合同正反例通过，固定路径不调用 Planner |
| 6.2 目录受影响时 | `python -m pytest apps/api/app/tests/test_skill_catalog_provider.py apps/api/app/tests/test_skill_runtime_contract_v1.py -q` | pin、授权快照和旧候选合同兼容 |
| 6.3 宏观适配 | `python -m pytest apps/api/app/tests/test_langgraph_five_layer_runtime.py -q` | 阶段/patch/授权/取消正确，每节点不重复执行 |
| 6.3 修改旧节点协议时 | `python -m pytest apps/api/app/tests/test_five_layer_runtime.py apps/api/app/tests/test_five_layer_runtime_v3.py -q` | 已受影响版本兼容；如不修改则不重复跑 |
| 6.4 验证/编译/预算 | `python -m pytest apps/api/app/tests/test_execution_plan_draft_validator.py apps/api/app/tests/test_skill_composite_plan_compiler.py apps/api/app/tests/test_execution_planning_budget.py -q` | 非法候选零调用；并行预留、超时、输入/输出和 scope 闭合 |
| 6.4 修改执行器时 | `python -m pytest apps/api/app/tests/test_plan_executor.py apps/api/app/tests/test_execution_budget_controller.py -q` | 原调度/取消不退化；只在 V2 执行分支也受影响时追加 `test_plan_executor_v2.py` |
| 6.5 Planner 接线 | `python -m pytest apps/api/app/tests/test_execution_planning_service.py apps/api/app/tests/test_execution_planner_provider.py -q` | 覆盖判定先于模型；provider 失败无隐藏修复/扩权 |
| 6.6 新旧补充边界 | `python -m pytest apps/api/app/tests/test_execution_supplement_plan.py apps/api/app/tests/test_delta_replan_scope_v1.py apps/api/app/tests/test_delta_replanner.py -q` | 原限制保持；新轮次仅一次，不能套娃或重放成功节点 |
| 6.6 编排接线 | `python -m pytest apps/api/app/tests/test_execution_evidence_orchestrator_v1.py apps/api/app/tests/test_execution_evidence_single_invocation_v1.py -q` | 原入口和新宏观入口均只执行获准轮次 |
| 6.7 进度后端 | `python -m pytest apps/api/app/tests/test_execution_task_progress_v2.py apps/api/app/tests/test_execution_task_progress_sse.py -q` | 真实事实、终态锁定、序号、隔离、无敏感载荷 |
| 6.7 进度前端 | `npm --prefix apps/web test -- src/components/ExecutionTaskProgress.test.ts src/stores/chat.execution-progress.test.ts src/utils/sseParser.test.ts` | 状态显示、切会话/取消/乱序、旧新 SSE 兼容 |
| 6.8 配置 | `python -m pytest apps/api/app/tests/test_execution_planning_config.py -q` | 默认关闭、local-on 意图、依赖、镜像一致及回滚通过 |

补充规则：

- 各批新运行行为先写针对真实风险的失败用例，再最小实现、转绿；文档和可逆低影响整理不机械新增镜像实现的测试。
- 所有新增测试默认使用 fake provider/Tool、fake clock 和合成资料；禁止测试误连真实业务库或开启全套 LLM 测试。
- 只对本次修改的 Python 文件做 Ruff，只对涉及的共享类型/前端模块做可行的类型检查；不以全项目构建代替局部验证。
- 如改动 SSE，必补五处同步要求及契约用例；如新增 HTTP 路由则另补 schema/授权/API 测试。本计划默认复用聊天入口，不新建公共 Planner API。
- 如其他任务遗留迁移/全量测试失败与本次无关，记录而不顺手修复；若确实阻塞本任务的入口，则仅定位受影响边界，并明确交付限制。

## 7. 配置、预算落定与回滚

原计划三个开关中，宏观适配与进度两个开关已落实；动态开关仍为拟议名称，尚未创建。不能借用旧 Planner 或 TaskProgressV1 开关来改变其含义。

| 开关 | 实际控制点 | 依赖 | 关闭后的行为 |
| --- | --- | --- | --- |
| `FF_V2_EXECUTION_LANGGRAPH_V1` | 容器为已批准场景选择宏观 Runtime | 该场景原生入口、状态/工件授权与原五层前置开关 | 新请求继续 Current Runtime；不改变 Tool 调度器 |
| `FF_V2_EXECUTION_DYNAMIC_PLANNING_V1` | 模板未覆盖时的 Planner、组合编译及新版补充计划入口 | 已批准 Goal/Scope、目录/模板/预算、首版 LangGraph 接线 | 固定覆盖正常；需要动态能力的请求明确不可用；原 V1 delta 按旧配置继续 |
| `FF_V2_EXECUTION_PROGRESS_SSE_V1` | V2 进度投影与传输 | 对应原生执行入口及可观察计划/结果；可先用于固定路径 | 保留原聊天交付事件和既有界面行为 |

配置落实到同一批次：`apps/api/app/core/config.py` 中类型默认 false；根 `.env` 开关正上方写中文目的/依赖/数据边界/回滚说明；`.env.example` 安全默认 false；`apps/api/config/application.local.yaml` 与 `apps/api/config/application.example.yaml` 完整镜像。YAML 不单独启用运行能力。**已实现的 LangGraph 与进度开关，本地 `.env`/YAML=true，类型/示例=false；未重启现有 API。动态开关未创建、动态能力未启用。** 不用一个没有实际接线的开关冒充待完成能力。

预算在 6.1 基线、6.4 实现时落成一张完整参数表，动态启用前不能留 TODO：

- 固定 KB 模板继续原 10 秒、至多 3 次 Tool 调用；固定全文模板继续原 60 秒、1 次 Tool 调用，不能拿其中一个上限替换所有场景。
- 新组合记录首次/补充规划次数、每次模型输出上限、请求总模型调用/token/时间上限、Tool 总调用上限、并发上限与技术重试上限，来源明确区分已批准合同和本次基线建议。
- 子预算取请求剩余预算、模板/能力上限、授权有效期及已批准服务限制的交集。动态分支最多一轮补充，不预留“以后无限迭代”的可配置后门。
- provider 的 token usage、预估费用或计价数据缺失时明确标记不可用；硬 token 上限须有可验证的调用前预留/输出限额，不能因缺遥测取消约束。首版不以未经校准的金额估算替代调用/token/时间硬限制。

回滚顺序：先停动态规划新请求，再按需停进度，最后切回 Current Runtime；每次都验证相关固定场景。请求开始时绑定开关/Runtime/模板版本快照；在途请求按原绑定有界排空，或按既有取消合同终止，不能在同一请求中途换运行器再执行一遍。配置变更需重启 API；重启前记录并处理在途请求，首版不宣称重启后继续执行。前端发布如涉及新事件需同步资源版本，旧客户端兼容保留。

## 8. 局部质量与性能验收

使用同一组少量合成场景，分别记录 Current＋固定、LangGraph＋固定、LangGraph＋动态。对固定对照使用相同输入、授权快照和 fake 输出；真实模型对照记录模型/提示词版本及采样设置。未满足正式动态合同的场景不能伪造为通过。

| 检查 | 记录与通过原则 |
| --- | --- |
| 计划正确性 | 所有批准 Goal/Requirement 被覆盖，模板/pin/schema/依赖正确，非法样例零工具调用 |
| 证据与答案 | 覆盖缺口、局限、关键差异与 Citation 逐项有依据；工具成功但分析拒绝必须显示拒绝/局限 |
| 成本 | 首次/补充 Planner、Tool、Analysis 实际模型调用、token 与可得费用分别统计；固定场景规划调用必须为 0 |
| 时延 | 上传准备与问答分开，记录规划/执行/Evidence/Analysis/Delivery；局部重复测量报告样本量和 p50，样本不足不把 p95 宣称为稳定指标 |
| 取消/故障 | 用户取消和 deadline 后不派新节点；依赖失败阻塞正确，已选 KB 后端故障不变成假无命中 |
| 安全与生命周期 | 跨账号/会话、附件删除、撤权、过期快照、提示注入诱导加资源、旧事件覆盖均被阻止 |
| 回滚 | 关闭三个新开关后的固定场景可用；不重放工具、不更换引用、不泄漏进度 |

最终只做当前聊天页的小范围浏览器冒烟：固定总结一例、批准动态组合一例、取消一例、切换会话后旧进度不污染一例；可以使用合成 fixture。真实模型/真实页面未运行的项目明确写“未验证”。不跑全站流程，不在本任务中承诺吞吐或任务完成率提升百分比。具体性能门槛由负责人据基线决定，不影响先完成确定性的契约与隔离检查。

## 9. 执行记录与最终交付清单

| 批次 | 当前状态 | 实际产物/测试/问题 |
| --- | --- | --- |
| 6.1 场景、基线、ADR | 固定部分完成；动态样例待落实 | 31 个固定基线用例通过；已发布边界 ADR，复用环境中 LangGraph 1.0.4 并固定依赖版本，无安装/升级 |
| 6.2 合同与模板覆盖 | 待业务样例与组合合同 | 既有多 KB/全文模板保持；未发布 PlanDraft、附件组合 Skill 或新覆盖判定器 |
| 6.3 LangGraph 固定接线 | 已实现、定向验证通过 | fixed-E0 实际容器可选择 LangGraph/Current；原五层守卫与唯一 PlanExecutor 复用，关闭回退 Current |
| 6.4 验证、编译、预算 | 动态部分待执行 | 执行器仅增可选事实通知；原 V1/V2 调度和预算定向通过，未新增组合编译器/请求规划预算 |
| 6.5 动态 Planner | 待执行 | 未调用或接线模型 Planner；未做真实模型动态验收 |
| 6.6 有界补充 | 动态部分待执行 | 原 Evidence 编排和 V1 delta 限制保持；未新增补充节点合同或第二重循环 |
| 6.7 进度与前端 | 既有三个入口已实现、定向验证通过 | 新 V2 合同、协商 SSE、请求局部观察、阶段/节点 UI；知识 fixed-E0、附件全文、附件定向检索复用真实执行事实 |
| 6.8 配置与验收 | 已实现部分完成 | 两个实际开关镜像及回滚验证通过，动态开关未创建；单页合成浏览器通过，未重启 API、未全量回归 |

后续动态部分完成时仍需逐项补齐：

- 实际支持的固定/动态场景、精确 Skill 与模板版本、仍不支持的组合。
- ADR/合同批准状态、真实入口、PlanExecutor 唯一性、补充循环拥有者和次数证明。
- 三组开关名称、当前 `.env` 值、依赖、是否重启、在途处理和回滚方法。
- 各批去重定向测试数量与结果，真实模型及局部浏览器检查的执行情况；明确“未运行全量回归”。
- 修改文件清单、实际局部对照数据、已知缺口、后续负责人门禁；不把未完成的动态分支标为完成。
- 更新本表与总任务包，仅报告本任务实际改动；不自动合并、上线或提交混合工作区。

### 9.1 本次已交付

- [边界 ADR](../decisions/2026-09-08-controlled-execution-planning-v1.md)、[安全进度合同](../api/execution_task_progress_v2.md)、[局部执行报告](../reports/2026-09-08-task-6-execution-baseline.md)。操作说明同步到 system operating guide。
- LangGraph 只在 fixed-E0 宏观入口接线，Tool 调度/授权/预算仍在原执行器。复用 `knowledge.answer-policy@1.1.0` 和既有 1–3 KB 固定模板，规划模型调用保持为零。
- 进度通过显式请求版本协商开放，三个原生入口共用观察与传输机制；工具完成后仍显示核验阶段，Delivery 局限/拒绝/失败有独立状态。旧客户端不接收未知事件。
- 后端 152 个、前端 62 个去重定向用例、共享 TypeScript 合同检查及改动 Python 文件 Ruff 通过；后端文件/节点统计见报告，排除被替换的旧参数用例。关闭真实聊天流时同步结束异步进度任务的两个新增用例也已通过。桌面/窄屏合成浏览器检查通过，截图存于 `docs/reports/task6-execution-progress.*.png`。
- 本地 `FF_V2_EXECUTION_LANGGRAPH_V1=true`、`FF_V2_EXECUTION_PROGRESS_SSE_V1=true`。前者依赖 fixed-E0 聊天主链，后者依赖三个已接入原生入口至少一个；示例安全关闭。API 未重启，前端资源需更新/刷新后使用；本轮未生产切流、未提交。

### 9.2 下一步仍缺的输入与工作

需要一条固定模板不能完整处理的具体业务提问，明确当前会话材料/知识库和预期结果。已向负责人发出该问题，尚未收到答复。计划中的“两份附件比较”只是候选：当前全文模板可接多附件，文件数量本身不能证明需要模型组合。

获得业务样例后，先按 6.2 明确 Goal、Scope、附件 Skill 声明、证据要求及 Analysis/Delivery 接口的缺口，提交具体组合契约，再推进 6.4–6.6。继续只做相应功能的小范围测试。现有代码不支持任意多 Skill 动态组合、动态新增节点补充或跨会话附件提问，不能据本次进度 UI 推断这些能力已上线。
