# ADR｜逐目标分析绑定 AnalysisBindingV1

2026-12-18 · **负责人已批准 H2–H7，后续批准 H8 实施与隔离验收**。Query Routing → Execution 的实施边界见 [RoutePlan v6](../api/route_plan_v6.md)。补槽使用目标状态和加密上下文内的独立分析版本，沿用原外层存储版本。H8 的最新决定见下节。存储迁移与上线不在本批。以下保留审阅时的依据和备选方案。依据为[优化计划 §0.3、§0.5 与 P4](../plans/2026-12-18-supervisor-natural-language-understanding.md)、[五层边界](2026-07-26-five-layer-runtime-delivery-boundary-v1.md)、[多目标合同](../api/multi_goal_routing_v1.md)和[语义任务 ADR](2026-10-15-semantic-task-context-v1.md)。

## H8 实施补充

本次按计划 §0.5 与 §1 在同一 pending、分析绑定和一次性续答上增加确认流程。旧文中关于 H8 暂缓、开关尚未新增及客户端无变化的描述仅适用于 2B。新增可选展示引用与完整问题回执的原因是服务器发送成功无法确认客户端是否已完成渲染。旧客户端可继续明确补充。展示引用不具备执行权限。仅在服务端校验并成功推进后才签发执行绑定。

[RoutePlan v6 的 H8 合同](../api/route_plan_v6.md#h8-经营回顾建议与续答)约定生产者、消费者、过期与撤权处理。三个月人民币月销售额用于本次对话验收。开关默认关闭，不授权启用真实试点。沿用原来源、规则、预算、审计及回退，未引入额外查询、模型轮次或状态库。

**建议决策**　模型提出逐目标语义，服务端核准并封存，执行层验证后按 ID 和期间取数。建议在 `GoalSpecV2` 增加可选 `analysis_binding`，同时用新的 `route-plan.v6` 标明哪些请求必须携带它。只有可信旧版本可以沿用原文本解析。用户直接问清楚和分轮补齐条件，应产生相同的业务请求。

## 1. 依据与选择

第一批隔离记录来自 `e7662586` 对应的本地工作区，含当时未提交修改。可在原机查阅 `.tmp/verification/supervisor-batch1/e7662586-1218a/results.md`、`red-0.xml`、`fixed-0.xml`。修复前 14 项中 H1 两项失败，修复后 14 项通过，P0–P2 和 P4–P5 合计 322 项通过。其余现状断言保留了缺陷证据，未做真实模型验收。本节以下路径相对 `apps/api/app/`。

| 证据 | 对设计的约束 |
| --- | --- |
| H1 实测缺日期及仅有日期引用都触发 AttributeError。已修复为 `LF_ANALYTICS_TIME_SCOPE_MISSING` | 保留旧版错误和零查询行为。不可从全局期间或哈希补值 |
| H2、H3 静态核对。解析结果有本地期间，`goal_constraint_refs()` 只投影摘要。补槽又将日期写回文字 | 在目标解析时保留主期、基期及角色。迁移路径传值，原话用于审计和来源核验 |
| H4 实测固定月报候选及受管入口有两项选取为空。关闭受管报表后旧入口提前选中单指标 | 同时验收入口的报告意图、目标数量及每个实际请求。仅防止下游重选无法修复上游丢目标 |
| H5 三处拒绝 metric。相同 objective 下，两种同义表达无法投影或选取 | 两种候选入口都要传目标内的指标提议及原文依据，不增加问法词表 |
| H6 同年区间解析开启时，首轮 1 次，裸指标续答 0 次，完整回复 1 次续答决策，均保留期间，重规划 0 次 | 分开统计决策和重规划。保留现有预算，不为消除一次正常判断添加话术规则 |
| H7 `build_v2` 仅在缺 selection 时重选。工具的逐目标调用实际走 `build_for_goal_v2`，已有 selection | 从工具绑定处移除新路径的文本选取，同时阻止错误分派到旧版兜底。两条入口分别计数 |

不改 Supervisor 调度、OCR、报表写入权限、知识与附件业务。这里的 AnalysisBinding 表达已核准的取数语义，计算、证据充分性和呈现仍各归原层。

## 2. 扩展点与版本边界

复用逐目标 RoutePlan → MultiGoalRouteHandoff → GoalExecutionResolver → 现有 LF 分析工具。Query Routing 是唯一生产者。Execution 不信任裸 DTO，按同一请求的计划、解析依据、Grant 和运行快照重新验真。沿用现有模型调用、查询预算、超时、取消和审计机制，无新增模型步骤、记忆库或独立执行链。

### 2.1 为什么同时加可选字段和新版本

- [RoutePlan v2](../api/route_plan_v2.md) 用于历史分析报表。`route_plan.py:404–469` 的 `GoalSpecV2` 由 **RoutePlanV3** 承载。目标类和外层版本独立编号。`continuation_route_plan.py:14–52` 的 v4、v5 继承 v3，分别有原目标续接、逐文档主体续接的额外证明。普通补槽 `RoutePlanService._advance_goal_slots()` 当前调用 `compose_v3()`，不能凭“续答”一词选 v4。
- **只在 v3 增加可选字段**可沿用 `overview_points` 等缺省省略的先例，旧字节易保持。但缺字段同时表示合法旧版和新绑定丢失，旧读者还会拒绝未知字段。只靠字段存在、开关或语言推断都无法可靠区分。另加必须可信的迁移标记仍需所有消费者识别和验真。
- **推荐显式 v6**。沿用 v3 的逐目标结构和实例授权，首批只覆盖原 v3 的 LF 直接请求、普通补槽、明确的固定或受管销售月报指标目标。v6 是拟议的新编号，实施时核查占用。v4/v5 特有来源继续走自己的校验器，严禁改标 v6 丢掉来源证明。多种来源混合且无法完整表达时在组装前停止并记录能力缺口。旧 v1–v5 不改语义。
- `GoalSpecV2.analysis_binding: AnalysisBindingV1 | None` 默认缺省，缺省沿用现有 wrap serializer 省略键。v6 至少有一个受支持的 LF 目标。对每个即将执行的 LF 描述分析或期间比较目标强制存在且唯一，含部分执行中的就绪目标。未就绪目标只保存经核准的局部条件，不执行。交付目标与无关目标禁止携带。按服务端已登记目标、能力及来源判定适用性，不由绑定自报。旧计划禁止携带该字段或新增 metric 引用，原始输入须在省略空值前拦截显式 null、未知版本和冲突组合。
- 版本在可信入口确定，随制品引用、路由摘要和 pending 来源保留。新请求一旦进入迁移路径，不得因失败重新组装成旧版。新增显式组装、验证和分派入口，复用原完整性检查。禁止捕获新版本校验异常再试旧解析器，禁止靠继承关系隐式降级。

### 2.2 值合同

建议内部闭合、不可变 DTO，拒绝多余字段。下表是完整业务载荷，版本名 `analysis-binding.v1` 固定在类型与摘要域中。日期使用业务日历的 ISO 日期，不传时刻、SQL 或物理字段。

| 字段 | 约束与含义 |
| --- | --- |
| `metric_id` | 必填，精确属于 `application/data_services/lf_analytics_request.py::_QUERY_BY_METRIC`。核准和执行复用 `select_lf_metric_request`，不复制映射表。当前五项按月查询仍受可见目录、有效定义及该目标授权限制 |
| `primary_period` | 必填，包含 `start` 和 `end_exclusive`，按 `[start, end_exclusive)` 查询。两端为月初，起点严格早于终点。仅将已核准的完整自然月闭区间终日加一天。局部日、不明年份或超界不得向外取整 |
| `comparison_period` | 可选，同样的半开区间。仅在比较基准唯一且有原文或确认依据时生成，未要求比较不得补取 |
| `comparison_direction` | 与比较期同时存在或同时为空。首版建议唯一值 `primary_minus_comparison`。主期是被比较对象，比较期是基期，差额为主期减基期。按用户语义分配角色，禁止按日期先后或提及顺序自动调换。方向不清先澄清 |
| `granularity` | 必填，首版建议 `month`，指源查询粒度。跨月总额仍须逐月核对。展示趋势、表格或汇总不改变取数粒度 |
| `origin` | 必填，`explicit` 适用于用户直接说明、明确补充或更正，以及选定正式报表后由其定义唯一规定的指标。仅在用户确认此前展示的唯一方案后允许 `confirmed_proposal`。逐字段依据留在可信来源上下文 |
| `binding_hash` | 必填，64 位小写十六进制，按 §3 计算。无授权效力，禁止客户端或模型签发 |

例如，2026 年 9 至 11 月销售额对应 `sales_amount_total`、`[2026-09-01, 2026-12-01)`、`month`，无基期、无方向。单位、时间角色、有效状态策略和来源从核准的指标定义、版本和授权派生，在请求与回执核对。未表达的筛选、用户禁止动作、口径冲突或范围不确定时不得按全量默认执行。

## 3. 从候选到服务端绑定

1. **模型只提议。** `SlotCandidate.slot_type` 和 `PendingReplyDecisionV1.slot_type` 增加 `metric`。首轮语义任务实际经过 `TaskRequirementV1.constraints → adapt_task_candidate → per_goal_constraints`，同步扩展 `GoalConstraintCandidateV1.kind`，将 `value_candidate` 限为可见目录内的候选 ID，要求可核验的目标内原文 span。旧 SlotCandidate 入口也需对应目标的可信原文依据。两种表示冲突则追问。候选协议拒收完整绑定、哈希、查询 ID、授权和来源覆盖字段。新枚举仅随匹配的提示、解析器和适配器启用，旧格式继续按原合同读。
2. **续答有明确目标。** 保留 `verified_text()` 对 ordinal 与动作的校验。`correct` 可以用 metric 和本轮 value_span 指明更正。`supplement` 仍由服务端选缺项，slot_type 留空。建议在指标补充或更正时允许一个可选的 `metric_id_candidate`，必须伴随本轮原文 span，且目标正在缺指标或明确更正指标。其它动作禁止携带。旧决策没有该值时，仅接受可唯一核准的既有解析结果，否则追问。这样“营收”可由本轮语义决策提议，不靠再次整句选指标。初次理解沿用最多两次含格式纠错，续答决策一次，不增加调用。
3. **服务端核准。** Query Routing 在已冻结的需求片段、可信补充、已发布报表定义或已验证的确认记录上，核对目标、否定、单位、指标含义、时间、来源及权限上界。可见 ID 只能证明候选可选。若“营收”有不同会计口径，缺少独立业务依据则先确认。复用目标级解析，补齐 `ResolvedGoalV1` 当前未保留的比较期及方向，不能拿请求级 `comparison_time_range` 填全体目标。保留已核准共享时间的原证明。报表先确定用户明确要求的报告种类，再从对应定义逐目标取指标，不依赖标签拼接。单指标问题不得反向升级为整份报告。
4. **绑定与引用。** 在目标 ID、需求 ID 和授权结果确定后，由 RoutePlanService 组装绑定。校验器从受信解析结果和目标映射独立比对全部字段。建议 `GoalConstraintRefV1.kind` 同步增加 `metric`，由 `goal_constraint_refs()` 投影 `resolved_slot_ref("metric", metric_id)`，与同一 requirement 一一对应。时间引用继续使用旧规范。引用服务审计，不能反推值、替代绑定或作为授权。缺项、越过原引用上限、重复或串用时停止。
5. **摘要和来源分开验证。** 复用 `domain/query_routing/hashing.py` 的 `canonical_sha256`。建议对下列对象的 JSON 形态计算，两个可选值缺省时固定为 null，日期为 ISO 字符串，键排序、UTF-8 和分隔符按现有实现。

```text
{schema_version: "analysis-binding.v1", requirement_id, goal_id,
 metric_id, primary_period, comparison_period, comparison_direction, granularity, origin}
```

排除 `binding_hash` 自身及外层计划摘要，避免循环。外层 `canonical_sha256(route)` 覆盖完整绑定、身份引用、revision、授权引用及版本。相同业务参数在不同目标下不要求摘要相等。校验当前请求、actor、workspace、会话、数据配置、定义版本、发布、Grant 和范围上界后才能执行。SHA-256 可被重算，不能用“哈希匹配”替代来源核验。即使重算摘要也不能将别的目标、会话或失效定义的值移入本次请求。

### 建议确认的特殊边界

H8 属于后续审批项。未确认时只在既有加密 pending 上下文中保存候选条件、版本、目标和预期摘要，状态为待确认，不产生可执行 Goal。预期摘要按拟确认后的 `origin=confirmed_proposal` 计算。服务端核对唯一已展示方案、当前回复所指目标、原始 pending 与 revision、主体、有效期和当前授权，原子消费成功后才签发实际绑定并比对摘要。不得把“已生成文案”当作已展示证明。缺少可靠展示依据时要求用户明确补充。更正、取消、重复提交、跨会话、过期和撤权均不得消费旧方案执行。

## 4. 执行与失败语义

在组装和执行入口核对同一版本与适用性，对已迁移的请求先验证全部拟执行目标，再绑定工具。以下错误码除已存在的 LF 错误外均为拟议的内部分类，外部沿用安全失败投影。

| 入口状态 | 处理 | 查询边界 |
| --- | --- | --- |
| 新版、目标有合法绑定 | 按 `select_lf_metric_request(metric_id, trend=…, comparison_requested=…)` 获取正式选择。比较取自绑定，趋势取自核准的输出意图。主期和基期直接交给现有闭包与编译器 | 每个已批准期间按既有预算取数。无基期时不发第二次查询 |
| 可信旧版本、无绑定 | 继续走该版本原有的指标选择、日期解析与权限校验 | 缺日期仍返回 H1 的 `LF_ANALYTICS_TIME_SCOPE_MISSING` |
| 已带绑定但结构、摘要、版本、引用、来源、权限或期间不匹配 | 立即停止，区分绑定无效、指标未批准、权限拒绝和数据覆盖不足。保留原业务错误，禁止捕获后转旧入口 | 无效绑定零取数。不得剥离字段、改标版本或切换工具 |
| 新版应有绑定却缺失，或无法证明是旧计划 | 路由尚未完成时澄清。执行阶段报 `LF_ANALYTICS_BINDING_MISSING` 或版本不支持 | 零取数，即使原句包含可识别的指标和日期 |

**执行输入门禁。** `goal_descriptive_analytics_tool.py:326–339` 传实际 RoutePlan 制品版本。`governed_analytics_execution_input_v2.py:111–115` 当前仅接收原 v1 或有 `parent_grant_hash` 的 v3。拟增加 v6 的精确分支，保留父 Grant、目标子范围、授权来源、行列策略、时间角色、数据质量、快照、预算与 QuerySpec 核对。沿用 `route_plan_ref` 的真实版本及全量哈希，逐目标对账已编译的指标、期间角色和边界。禁止伪装为 v3 或泛化放行所有版本。这里是静态门禁发现，第一批没有用真实业务端验证 v4/v5 取数。

**下游交接。** `build_for_goal_v2` 直接消费经核验的 selection。现有 Directive 的 time_scope 使用含终日的日期串，只在适配处将 end_exclusive 减一天。QuerySpec 保持半开。半年比较等影响计算的语义需来自已核准的比较条件，不得再用 `calendar_half_comparison_year(standalone_query)` 决定。不能无损表达的特殊比较先停止。展示偏好不改变范围。禁止新计划进入 `build_v2` 的缺选项分支或旧单目标编排兜底。原文继续受控保留。Evidence 对账目标和回执，Analysis 核对差额、基期为零和月份完整性，Delivery 只消费已核验结果。

## 5. 持久化、重放与回退

| 边界 | 当前证据与拟议处理 |
| --- | --- |
| 旧计划及制品 | `ContractModel` 拒绝额外字段。旧计划按原 schema 解码，缺省新增键在各级序列化中省略，保留原字节、哈希、revision 与制品引用。禁止读时回填、改签或批量重写。先部署能读新旧的消费者，再允许新生产者写入。旧进程遇新版应明确拒绝 |
| 实际存储 | `artifact_resolver.py` 的现有实现限请求内存，`governed_sales_artifact_codecs.py` 的旧 RoutePlan codec 绑定 v1。没有证据表明所有多目标计划都整份持久化。新路径继续传受验证的 handoff 和版本化引用。若要通过该 codec 存取全计划，须独立注册 v6 类型、校验请求与 Grant，先做往返验收。不得把 v1 codec 改成宽松字典，也不承诺跨重启恢复整份计划 |
| pending 与原上下文 | `sqlite_pending_route_store.py` 按版本恢复状态。公开安全快照只保留目标、缺项、引用和必要摘要。真实条件及原文依据放原加密上下文。建议给新分析补槽独立的状态及上下文版本，保留原会话、目标顺序、版本、范围上界、TTL、令牌和原子推进。旧 pending 走原协议，不凭历史摘要升级或默认为已确认。新状态缺少证明则要求重新确认 |
| 续答与旧结果 | `GoalSlotRoutingContextV1` 比较原始和当前候选时只排除 standalone_query。保留候选不可变，在服务端逐目标解析结果记录受准许的槽位变更。新版本仅允许缺项或已确认更正，撤销受影响目标及依赖的旧回执。先校验 pending、原上下文和新 Grant，再产生新 revision 与计划哈希。状态推进采用原令牌与 state_hash 做原子比对，校验失败不提交转换。原 checkpoint 无法证明绑定一致时拒用，禁止仅凭相同目标 ID 复用或在恢复失败时自动补查。主体续接中嵌入的 v3 路由沿用原读取器 |
| 完整性与重放 | pending 的 state_hash、令牌摘要恒时比对、加密上下文和 checkpoint 的 AES-GCM 认证数据、内容哈希按原版本核验。新版本将新摘要纳入相应受保护载荷，不能原地替换哈希或复用旧认证数据。本次核对的 RoutePlan 交接使用制品哈希和授权引用，未发现独立的 RoutePlan 签名字段。若外层制品带签名，按原版本验签再解码，新版须对最终序列化结果重新签发。受限 replay 只投影获准的 envelope、候选和执行证据控制信息，保留 route_plan_hash 对账。历史查看不签发 Grant、不调用模型、不补查数据。主动重新请求另走当前授权和新计划 |

**回退分两层。** 根据计划 §P5，拟议的 `FF_V2_SUPERVISOR_ANALYSIS_CLARIFICATION_V1` 默认关闭，只控制主动建议与确认。本轮不新增此开关。关闭后不提出新方案、不接受简短同意、不消费未确认方案，提示明确补充。直接明确和普通补槽的有效绑定仍可用。已签发且已开始的合法请求按原预算完成，关闭后禁止靠旧确认新发起或恢复取数。历史可读。

若需退回旧程序，先停止发出新版计划及 pending，排空在途请求，保留兼容读者直至状态失效或安全终止。旧程序不能执行的新状态需明确重新提问。禁止删绑定重放。无数据库结构变更提议，若后续确需新增列，另审 Alembic 迁移。

## 6. 后续实施清单

以下为审阅通过后的改动范围，当前仅新增本 ADR。生产路径相对 `apps/api/app/`，测试文件相对 `apps/api/app/tests/`。同一格内无目录的生产文件沿用该格前一个目录。

| 环节 | 需要修改的文件与职责 | 对应测试 |
| --- | --- | --- |
| 模型提议与确定结果 | `domain/agent_run/understanding.py`、`resolver.py`，`domain/query_routing/semantic_task_context.py`，覆盖两个候选入口、提示、适配、续答动作及逐目标期间 | `test_multi_goal_understanding_contract.py`、`test_understanding_candidate_v1.py`、`test_understanding_resolver.py`、`test_semantic_task_context.py`、`test_relative_time_v1.py` |
| 路由类型与验真 | `domain/query_routing/route_plan.py`、`route_plan_validator.py`，`application/query_routing/multi_goal_route_plan_validator.py`，定义值、版本、引用和严格验真，旧入口拒收新版 | `test_route_plan_contract.py`、`test_route_plan_validator.py`、`test_multi_goal_route_plan_v3.py`，拟新增 `test_analysis_binding_v1.py` 和 `test_multi_goal_route_plan_v6.py` |
| 生产与交接 | `application/query_routing/goal_routing_service.py`、`route_plan_service.py`、`multi_goal_route_handoff.py`。分开迁移普通、补槽及报表入口，核准后仅在新路径停用指标和日期拼接 | `test_goal_routing_service.py`、`test_v2_lf_sales_projection.py`、`test_multi_goal_route_plan_composition.py`、`test_multi_goal_route_entry_v1.py`、`test_multi_goal_runtime_handoff.py` |
| pending 与密文 | `domain/query_routing/pending_state.py`、`original_goal_context.py`，`application/query_routing/route_clarification_service.py`，`infrastructure/persistence/sqlite_pending_route_store.py`、`pending_original_goal_context_cipher.py`。覆盖解码、原始条件、授权上界、状态轮换与原子消费 | `test_pending_route_state_v1.py`、`test_route_clarification_resume.py`、`test_multi_goal_slot_continuation.py`、`test_multi_goal_slot_isolation.py`、`test_multi_goal_original_context_store.py`、`test_pending_task_recovery.py` |
| 执行入口 | `application/execution/goal_execution_resolver.py`、`multi_goal_execution_context.py`、`multi_goal_execution_plan_compiler.py`、`governed_analytics_execution_input_v2.py`。显式版本分派与父授权、计划引用校验 | `test_goal_execution_resolver.py`、`test_multi_goal_execution_plan_compiler.py`、`test_multi_goal_execution_compilation.py`、`test_governed_analytics_execution_v2.py` |
| 工具与指令 | `application/execution/goal_descriptive_analytics_tool.py`、`application/query_routing/analysis_directive_service.py`。复用 `application/data_services/lf_analytics_request.py`，保留唯一映射 | `test_lf_analytics_request.py`、`test_goal_descriptive_analytics_tool.py`、`test_analysis_directive_v2.py`、`test_sales_provider.py` |
| 结果、恢复与下游 | `application/conversation/goal_continuation_service.py`、`chat_service.py`，`application/evidence/goal_evidence_status.py`、`application/analysis/goal_analysis_handoff.py`。逐个复核精确类型判断、计划哈希与恢复准入，只开放有关入口 | `test_goal_continuation.py`、`test_goal_continuation_membership_v2.py`、`test_goal_business_evidence_completeness.py`、`test_goal_analysis_quality.py`、`test_routing_intent_handoff_regression.py`、`test_routing_intent_delivery_regression.py` |

**兼容性核对，按实际消费决定是否改动**

- 计划及结果存储检查 `application/orchestration/artifact_resolver.py`、`governed_sales_artifact_codecs.py`、`domain/agent_run/state_v3.py`、`goal_continuation.py` 和 `infrastructure/persistence/sqlite_goal_continuation_store.py`。仅在实际写入或恢复新版制品的入口增加对应版本。用 `test_governed_analytics_artifact_codecs.py`、`test_request_scoped_artifact_resolver_v3.py`、`test_goal_continuation_admission_v4.py` 核对。
- 受限重放检查 `domain/observability/replay.py`、`application/observability/replay_service.py`、`infrastructure/persistence/sqlite_replay_store.py`。不增加回放载荷权限。用 `test_restricted_replay_store.py`、`test_restricted_replay_runtime.py`、`test_execution_evidence_replay_safety_v1.py` 验证。
- 旧路径检查 `domain/query_routing/continuation_route_plan.py`、`subject_continuation.py`、`application/query_routing/route_plan_analysis_directive_resolver.py`、`application/orchestration/governed_analytics_chat_primary.py` 和 `application/reporting/governed_standard_report_coordinator.py`。保留结构化数据查询的独立身份及 v1/v2 报表边界。用 `test_route_plan_rollback.py`、`test_governed_sales_primary_chat_gate.py`、`test_governed_standard_report_coordinator.py` 核对。
- 后续合同同步 [multi_goal_routing_v1.md](../api/multi_goal_routing_v1.md)、[semantic_task_context_v1.md](../api/semantic_task_context_v1.md)、[route_plan_v1.md](../api/route_plan_v1.md) 的版本索引和拒收边界、[goal_execution_resolution_v1.md](../api/goal_execution_resolution_v1.md)、[analysis_directive_v1.md](../api/analysis_directive_v1.md)、[pending_task_recovery_v1.md](../api/pending_task_recovery_v1.md)。建议新增 `docs/api/route_plan_v6.md` 作为新结构和兼容矩阵的唯一正式定义。v2 报表合同保持不变。按实际启用情况更新运行指南。

### 共享类型和前端

静态检索 `packages/shared-types/` 与 `apps/web/src/`，未发现客户端实现 GoalSpecV2、RoutePlanV3 或模型续答决策类型。建议仅在 [INTERNAL_CONTRACTS.md](../../packages/shared-types/INTERNAL_CONTRACTS.md) 记录服务端边界。现有 `src/goalExecutionResolution.ts` 传计划 ID、revision 和 hash，保持原形态。绑定、目标解析来源和原始 Grant 不对前端开放。

已核对 `apps/api/app/schemas/events.py`、`packages/shared-types/src/events.ts`、`chat.ts`、`apps/web/src/types/events.ts`、`utils/sseParser.ts` 和 `stores/chat.ts`。沿用既有澄清文本及 `pending_route_state_id`、`resume_token` 回传，当前设计无需改 HTTP、SSE、共享 TS 类型或 Vue。用户确认通过本轮文本及服务端 pending 核验，不把方案塞入 `subject_choice`。若 H8 需要新交互、客户端展示回执或结构化确认事件，应单独审阅前后端合同，补解析、流式、历史恢复和重复点击测试。

## 7. 验收边界与待决事项

实施后按计划 §5.3 运行 P0–P2、P3、P4–P5 和上表新增测试，保留第一批旧版行为用例，另测新版。以下为验收条件，尚未执行。

1. 用真实生产装配和替身业务端捕获最终请求，对拍直接说明、分次补充、确认唯一建议三条路径。第三条待 H8 批准。指标、单位、主基期、方向、粒度、版本及授权范围相同，不强求请求 ID 或来源摘要相同。执行端对文本重选指标、重猜日期的调用次数均为零。
2. 更换措辞、目标顺序和期间，加入同名多义指标、否定、未核准字段及跨目标串值。固定月报三项分别核对选取与实际取数，不以计划创建成功代替工具执行。H6 单独记录首轮、决策、重规划及保留期间。
3. 新版缺绑定、旧版夹带字段、显式空值、篡改后重算摘要、权限撤回、快照失效、取消、重复令牌、历史回放均不得新增查询。检查旧版往返哈希、旧密文读取、新旧混合部署、开关关闭及回退。对金额为零、查无记录、缺月、基期为零逐项核验回执、答案和引用。
4. 审计记录版本、目标、需求、来源类型、受控摘要、安全原因码及工具次数。普通日志不记录原文、令牌、完整绑定或数据行。

| 负责人需决定 | 建议 |
| --- | --- |
| 计划版本与迁移范围 | 采用 v6 加目标可选字段。先迁移原 v3 的 LF 直接请求、普通补槽和明确月报指标，v4/v5 特有来源另行审阅 |
| 指标候选和比较口径 | 同步扩展 metric 候选、逐目标约束、续答候选 ID 和审计引用。首版仅完整自然月、主期减基期，歧义追问 |
| 回退与主动建议 | 单一拟议开关只管 H8，默认关闭。先审阅并验证明确条件交接，再单独批准确认流程及展示证明要求 |
