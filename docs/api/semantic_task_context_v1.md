# Query Routing 内部语义任务协议 v1

本协议只在 Query Routing 内部的模型适配器与现有 resolver 间使用。规范源为
`apps/api/app/domain/query_routing/semantic_task_context.py` 的 Pydantic schema。
对下游仍输出现有 `UnderstandingCandidateV2` 和 RoutePlan；没有新增公开请求、SSE 或前端 DTO 字段。

2026-10-17 已批准完整文档的内容/时效分离：可选用途沿上述两个合同及原续答传递，null 保持旧序列化。
归纳/比较的确定性条件解析复核原文 subject 片段的字面值、哈希与所属 Goal，排除来源名称本身；
不改原问题或日期解析器。名称之外的条件以及与名称重叠的正式 constraint 仍保守解析。
后续仍需精确授权目录身份与当前版本核验；用途不能代替权限或正式时间条件。详见原分析质量 ADR。

## semantic-task-candidate.v1

顶层：schema_version、requirements（1–32）、shared_constraints、desired_output、deliverable_spec、confidence。

每项 requirement：

| 字段 | 含义 |
| --- | --- |
| goal_type | 当前语义目录中 Goal，或 null（须有 unmapped_reason） |
| span | 当前有效输入的 Unicode start/end，服务端验边界与原有覆盖规则 |
| objective | 可选摘要；不代替原文 |
| analysis_scope | 分析澄清开启时，常规销售分析候选必填本轮执行意愿、期间完整性和统计范围，见下文 |
| order_intent | 单附件全文分析可选。开启逐单核算时提供 roles、row_scope 和 semantics，约束见 [RoutePlan](route_plan_v1.md#optional-order-calculation-intent)。模型无权单独确认全量范围。 |
| overview_points | 开放式主体介绍可选最多三个互补的核验要点，来自服务端枚举。具体事实和限定方面的提问沿用原问题。 |
| output_intent | 原有 answer/list/summary/comparison/export/report/document_catalog |
| document_answer_purpose | 可选 document_content / business_validity / null；复述文档内容与判断业务时效分离，不明确时 null |
| subjects / constraints | 原 SubjectMentionV1 / GoalConstraintCandidateV1 候选，不授权 |
| depends_on | 前面需求的1起始序号，服务端转为g1/g2等候选ID |
| unmapped_reason | 原未注册、无能力、取消、不确定原因之一；不能与非空Goal并存 |

服务端从原文片段构造 standalone，从已批准语义映射派生 intent/workspace，生成 candidate_id/ordinal，按原理解 v2 的解析器验哈希、完整覆盖、依赖和类型。目标包含列表/总额列不能因此自动升级分析；未映射的独立需求不能被删除。shared_constraints仍须符合原显式共享范围合同。

语义目录按当前请求的资源前提收窄：没有 `attachment_refs` 的普通理解请求不提供临时附件专用 Goal。提示词、候选 schema 与适配器校验使用同一集合；即使模型仍输出附件 Goal，也只进入既有一次候选修正，不能进入附件授权或自动改成知识问答。显式选择附件仍沿原附件专用理解及所有权/会话/版本校验；目录可见性不是数据授权。

`conversation.social_reply` 的 `subjects` 必须为空；公开人物、作品等仍保留在原文片段中。矛盾候选以 `ordinary_reply_subjects_must_be_empty` 进入既有一次候选修正，持续不合法则明确拒绝。服务端不自动删除主体，不强制将企业目标改成普通回答；修正后的企业目标仍保留主体并执行原数据控制。下游零工具准入条件不变。

普通建议的数量、列表、表格及普通文本总结是回答形式，`conversation.social_reply` 仍保持
`output_intent=answer`；原文保留数量和格式，不放入企业主体或约束。紧凑候选违反此形状时以
`ordinary_reply_output_must_be_answer` 进入原一次格式修正，持续非法仍拒绝。企业资料的
list/summary/comparison 等输出意图不变；零工具下游守卫、业务授权和模型用途不变。

仅有一个普通回答需求时，其 span 必须覆盖当前有效输入的完整非空范围，包括句末标点。
遗漏首尾内容以内部 `ORDINARY_REPLY_SOURCE_SPAN_INCOMPLETE` 进入同一修正预算，持续不合法仍拒绝；
不自动补写范围、不删除标点，不放宽下游严格准入。企业和复合需求继续使用原覆盖规则。

### 销售分析执行前核验

启用 `FF_V2_SUPERVISOR_ANALYSIS_CLARIFICATION_V1` 时，常规语义入口新产生的每个
`business.descriptive_analysis`、`business.comparison` 需求都必须携带 `analysis_scope`。
字段只在模型候选准入时使用。服务端独立核对指标、绝对期间、权限、绑定、版本和来源。

| 字段 | 准入值 | 停止值 |
| --- | --- | --- |
| execution | requested，用户请求当前动作 | deferred，用户要求等待或禁止执行，或 uncertain |
| period | intact，所提期间没有未决的边界 | incomplete，区间缺一端或长度，或 uncertain |
| population | whole，按获准范围整体或逐月汇总 | restricted，有对象限定、分组或排名，或 uncertain |

未提时间可以标 intact，服务器仍要追问缺失的日期。请求列选项或准备提案时，requested 仅指准备动作，
原有待确认、展示凭据和重新授权门禁保持有效。模型字段不能授权取数，也不能写入工具参数。
候选缺项、未知值、负面判断均停止整批本次执行，不能借候选格式纠错改写限制。
本入口在解析前检查 65,536 字符上限和重复键，避免用后值覆盖先前的否定。
本次不完整的时间条件须完整重述，不能仅凭其中一个月份签发绑定。

同一开关下，分析续答中的 supplement、correct、accept_proposal、select_metric 和 drop_comparison
也需核对本轮的三个条件。未获核准时保留不确定或拒绝结果，禁止执行。取消和解释保持原有行为。
换题可以省略该字段，另起的新分析仍须独立核验。已明确限制的续答不能通过换题重新解释为立即查询。
服务器自有的裸指标补槽不使用模型候选。

关停开关后恢复原提示，不要求旧候选提供新字段。若仍收到明确限制，不得忽略并执行。
原有已核准计划重放、待办快照及签名格式保持不变。
知识库、临时附件和报表专用入口不增加该字段。该限制只在 Query Routing 内使用，
不改公开 API、SSE、共享类型及前端。

2026-12-22 补充。仅在原开关开启、首轮成功、单一销售分析目标的指标、期间和来源已通过原校验、
无缺项及冲突时，允许把本轮剩余的一次语义调用用于独立核对。只提交当前原问和固定的
`SalesScopeReviewV1` 说明，不提交历史、候选摘要、工具参数或数据。复核只能否决。
沿用上表三项及其准入值，复核另须返回 `operation`。一个期间内汇总、逐月列值、月均、与固定阈值比较
均为 `single_period`，求两个期间的变化为 `period_change`，无法判断为 `uncertain`。
服务端将复核结论与已核准的 `ResolvedGoalV1.comparison_period` 是否存在对照。
缺少计算方式、未知值、响应无效、超时或不一致均停止。复核不能补基期、补授权或改写计划。
首轮用了格式纠错或本轮已经判断过续答时，不再发起复核。
每轮最多两次。缺项、待选方案、报表、物流、知识库、附件及多个目标均不占用这次复核。
复核后仍须经原计划、授权与证据校验。两次调用可能共同误判，验收按实际工具参数计分。

期间是否完整按用户给出的日历关系判断。以请求日期或主期为锚点即可唯一定位的完整相对期间无须模型
推算绝对端点。已指定区间但端点或长度未定时仍停止。仅缺比较基期时须保留比较意图，等待补充基期。
首轮 `analysis_scope` 和续答候选保持原字段，复核响应仅在本次路由内消费，不进入计划签名、历史或 SSE。

### 可选的自然月答复要求

受既有分析澄清开关控制。[RoutePlan v6](route_plan_v6.md) 的单指标汇总候选可提交 `analysis_answer`。计算 `operation` 取 `total | monthly_mean | threshold`，展示 `presentation` 取 `standard | brief | monthly_only`。仅明细限 total。阈值操作须带 `operator`（ge、gt、le、lt）和 `threshold`（原文唯一数字及单位，允许千、万、亿倍率），其他操作不得携带阈值。比较目标、经营回顾建议和其他来源禁用此对象。

已展示的唯一建议允许用 correct、metric 槽和原指标片段指明新指标，同时从本轮完整原话核对月份。缺少年份时只复用可信范围内的唯一解释，未展示或有其他条件不能靠建议补齐。补充同比或环比基准以当前待办主月为锚点，不再按续答时钟选择整年。

模型优先提交目录 ID。若首次提议的指标值逐字等于已核验的原文片段，且该片段本身是登记名称，服务端依同一目录解析后只绑定正式 ID。月份比较只在日历解析视图中遮去已确认的指标名称，目标原文和约束证据保留。补年份可用已核验的年份片段限定当前唯一缺年周期，保留同句其它内容，遇到相互冲突的日期不得只取其中一段。

固定数值门槛使用单期间分析。若模型还提交了比较关系，只有在其原文范围覆盖该数字、候选中的唯一数值与单位也和已核验门槛一致时，才视为同一个条件。独立的基期要求、相对日期与其他比较仍须单独核对。

## pending-reply-decision.v1

| 字段 | 约束 |
| --- | --- |
| action | supplement / correct / new_question / cancel / uncertain |
| target_ordinal | supplement/correct必须匹配服务端当前目标；其它动作必须null |
| slot_type | correct必须指定既有business_identifier/time_scope/entity/comparison_basis；其它动作不修改槽位类型 |
| value_span | correct必须提供当前输入原文区间；supplement可提供，缺省使用完整当前输入 |
| confidence | 0–1数字候选；低于原有0.6语义阈值保留uncertain，不能授予权限 |

只有通过 actor/session/auth-session/identity/runtime/令牌检查的 V2 pending 才进入此判断。模型只收到当前文本和固定元数据，不收到封存原问题。原目标由服务端加密状态恢复，只用确定性槽位解析器接受条件。

明确更正使该条件的旧值不再可执行；新值缺项则保留对应missing requirement。其它目标、原始Goal/片段/输出要求不变。更正可能被原授权上界拒绝，不能自动换来源。其它目标或多条件更正不能在本协议中被静默部分应用。

cancel取消整个当前请求，关闭pending并生成既有取消需求的非执行终态；new_question关闭旧pending，只将当前原文进入全新路由。uncertain重复当前澄清，不刷新到期时间、不发Grant。格式或模型故障返回SEMANTIC_REPLY_UNAVAILABLE，不将故障说成用户缺某个业务字段。

`SEMANTIC_REPLY_UNAVAILABLE` 是本次回复处理故障：服务端保留原 pending，两个聊天消费者也保留原凭证与到期时间，以便原回复重发；不得借此续期。非恢复性终态、取消、身份变化和过期仍按原规则清理。该语义使用现有 RouteEvent.flags.reason_codes，不新增公开字段。

部分时间使用当前加密 Goal 内的服务端补充段 `时间条件：` 保存；补年时从该时间条件恢复，尚无补充时使用封存的原目标。其它槽位的更新不能覆盖它；明确时间更正替换旧条件。旧 pending 的未标记部分周期仍可读取。只有唯一的未定年周期可补年，多周期歧义继续澄清；解析、持久化后的 ISO 完整范围均须保留起止两端。槽位解析没有新模型、记忆存储或公开 DTO。

取消仍沿用非执行reject终态，经过原文校验后才在现有RouteEvent.reason及reason_codes中投影CANCELLED_BY_USER；这是成功完成控制请求，不是查询失败。两个前端消费者和服务端会话持久化据此保留完成状态；真正的ErrorEvent仍优先判失败。不新增SSE字段或disposition。

## 配置与观测

由 FF_V2_SEMANTIC_TASK_CONTEXT_V1 控制。初始候选最多一次格式修正，续答动作不重试。合法候选低置信度保留 SEMANTIC_UNCERTAIN，不作为格式错误重试或改写错误码。
`routing.semantic_candidate_validation` 记录长度/次数/固定问题；`routing.pending_reply` 记录动作与槽位种类，不记录条件正文。旧 `routing.goal_resolution`、pending审计、ScopeGrant与五层request/trace保持原合同。

具体依赖、回退和边界见 [ADR](../decisions/2026-10-15-semantic-task-context-v1.md)。

## 2026-10-24 路由意图交接修复（现有合同内）

- 顶层 `desired_output=analysis` 合法，requirement 的 `output_intent` 仍只接受本页已有枚举；
  提示从 Schema 取得枚举，修正提示提供字段路径、校验错误及允许值。总候选调用上限仍为两次，
  不把非法 analysis 自动转换成 answer。需求 span 仍须完整覆盖原文；格式、约束不替代需求覆盖。
  单目标 constraints 的原文范围须位于本目标内；跨目标条件只能走原 shared_constraints 校验。
  同一分析追加指标可保留为一个完整需求，不拆成缺失时间的孤立片段。
- “先不要查询，只解释需求”经 Query Routing 判断否定作用范围后复用零工具普通回复。
  业务条件和操作限制仍保留在原文；引用文字、只禁止物流或文件导出不因此全局禁止执行。
- 完整需求中的 Excel/PDF 是交付要求，不自动创建报告 Goal。候选格式须与原文肯定的导出要求一致；
  不接受模型凭空添加格式，也不静默丢弃原文格式。RoutePlan 组成与校验复用同一交付解析函数。
  当前普通界面自动传入的 `answer` 不再覆盖验证后的分析/格式要求；这不授予工具、文件或数据权限。
  当前无法完整区分第三方客户端主动选择 answer 与自动默认 answer 的来源及冲突优先级，不能宣称该语义已完成。
  [来源增量提案](../decisions/2026-10-24-delivery-preference-origin-proposed.md)保留为后续独立合同事项，
  本轮不实施、不新增字段或开关、不创建相关开发任务，也不阻塞本轮结项。
- QueryPlan 的明确澄清决定保留至 RoutePlan 和 pending 恢复；不会重新走不适用 Goal 路径而变成拒绝。
  指标未确认使用已有 objective 缺失条件。已表达但口径未批准与已批准但能力不可用，均不能被写成无数据或完成。
- `proceed` 仅允许进入 Execution 规划，随后编译为 unavailable 仍合法。格式诉求保留不代表文件已生成。

验证证据见仓库 `logs/routing-intent-fix-20261024-01/REPORT.md`；没有新增 SSE、公开 DTO、
业务口径或执行能力，也未修改调用预算、权限、网络准入和历史预检置信度门槛。

## 2026-10-25 指定文件身份校验

知识问答原文包含 `《完整文件名.pdf/docx/xlsx/pptx/txt/md》`（含旧 Office 扩展名）时，候选 subjects 必须保留完整文件名及精确原文 span；仅提取主题或文件名片段时，以 `NAMED_DOCUMENT_IDENTITY_REQUIRED` 进入既有一次候选修正，仍不合格则拒绝。不增加候选预算、文件访问授权或新的版本选择能力。

经原文 span/hash 验证的上述文件名内年份/编号属于来源身份，可从 answer/summary/comparison 的版本条件文本中屏蔽；文件名之外的“最新”、年份条件及无法定位的模型版本约束仍保留版本门禁。不据文件名称声称标准现行有效。固定已发布来源的真实问题仍未完成成功问答验收，详见 [本轮状态表](../reports/2026-10-25-recording-status.md)。


## 2026-12-18 逐目标分析绑定

首轮支持 metric 约束，续答支持带原文区间的 metric_id_candidate。明确更正可指定 metric 槽，普通补充仍由服务端定位缺项。模型不得输出执行绑定。详见 [RoutePlan v6](route_plan_v6.md)。


### H8 建议动作

`recent_business_review` 是可选意图标记。启用时单目标分析续答允许 `explain` 和 `unsupported_metric`，仅有已核验展示回执时提示模型可选 `accept_proposal`。三种动作只填目标序号，不带槽、候选 ID 或区间。模型不能提交建议、展示证明或授权。参见 [H8 续答合同](route_plan_v6.md#h8-经营回顾建议与续答)。

同一开关下，单目标仅缺比较基期时，`PendingReplyDecisionV1.action=drop_comparison` 表示明确撤回比较、保留已核准的主月和指标，只填目标序号，不带槽值。取消整个任务仍用 cancel，独立换题仍用 new_question。唯一已展示方案的 correct + metric 可附加 `presentation=monthly_only`，不改变计算操作。

已完成的单目标分析允许在任务候选上标记 `analysis_followup`。候选不提交历史绑定。程序核对当轮原文、服务端条件及新授权。无此标记走原路径。详见[月度续答](route_plan_v6.md#单目标月度续答)。

| 操作 | 上轮条件与本轮要求 |
| --- | --- |
| replace_month、previous_month、next_month | 上轮单月合计。本轮明确同年改月或相邻月方向 |
| replace_year_month | 上轮单月合计。本轮年、月均明确。相对年份按请求时区核对 |
| previous_quarter、next_quarter | 上轮为对齐自然季度的完整三个月合计，本轮明确前一季或后一季 |
| prior_year_comparison | 重新查询上轮完整期间及上年同期 |
| replace_threshold | 刚完成的达标判断，必须同时提交本轮完整的 threshold 条件 |

单项达标判断缺目标值时保留任务和已知槽，`analysis_answer` 的 operation 为 threshold，operator 和 threshold 同时为空。单目标待补条件的 `PendingReplyDecisionV1` 仅在 supplement 时允许以下两种互斥的可选提议。

- `threshold_answer` 提交当轮完整阈值和比较关系。只有目标值待补的任务可接受，原展示要求保持不变。
- `month_subset` 提交 position（first、last 或 middle）和 count（保留月数），value_span 指向本轮年份。服务端验证原始两端、唯一年份和保留月数，从原连续月份范围内确定前段、后段或对称中段。不对奇数个剩余月份擅自偏移中点。

两者都不携带历史金额、工具参数或授权。缺少来源、撤权、开关关闭或条件冲突时不得执行。这些内部提议不进入公开事件。

当通用上下文处理没有改写提供器且仅因存在指代而回退时，上一轮有效的达标条件和本轮同单位的唯一数值允许原始请求进入现有语义判断。该入口只接受单项 replace_threshold，其他候选保持澄清。已调用改写模型但失败、明确的指代歧义、资料不可用及显式历史回看均不走此入口。

仅有上一轮合格条件时才提示模型使用这些操作。普通单期改月中，缺省展示或 standard 不覆盖原先明确的 brief 或 monthly_only。比较候选误带 `analysis_answer` 时，沿用原有一次纠错机会，提示字段位置和冲突原因，第二次仍无效就停止。

## 单目标指标选择

依据[有序指标选择决策](../decisions/2026-12-21-supervisor-metric-choice.md)，只在分析澄清开关开启、单个描述性分析目标且用户明确提出择一时，允许在 `requirements[]` 给出可选 `metric_alternatives`。内容是按用户原序的指标原文区间，非空时至少两个，最多 16 个。每项为从零开始、右端不含的 `start` 和 `end`，不得重叠。目录、实际原文、授权、单一来源与同一自然月会进一步限制可展示数量。不能同时提供指标约束、筛选、比较、跨月、报告、经营建议或其他目标。无选择时省略。

存在有效清单时，原续答调用只获得按序排列的安全标签、本轮输入和必要协议。可返回 `select_metric`、`uncertain`、`cancel` 或 `new_question`。选择时 `target_ordinal` 为原目标序号，`position_span` 为当前原话中的选项序号区间，`value_span` 为名称区间。至少一个，原话两者都有时均须提供。禁止附加 `metric_id_candidate`、其他槽、阈值或呈现编辑。服务端核实位置、名称、凭据和授权。其余动作不携带选择区间。

普通待补指标缺少可核对的清单时，序号不能作为指标依据。模型未响应或输出不合法时按现有语义失败处理，不追加调用或从历史推断执行参数。

## 2026-12-24 指标可用性与结果验收

以用户所问指标、受控目录、授权决定、实际调用与通过校验的证据为准。对单项汇总，逐一核对原始回复、事件回放和会话历史。不得仅从模型解释、路由标签、未执行或文本中出现“没有数据”推断业务结果。

| 已核实的状态 | 应向用户说明的内容 | 验收边界 |
| --- | --- | --- |
| 指标明确，当前没有获准的查询定义 | 当前无法按该统计口径汇总，本次未查询，也未换用其他指标 | 单项未批准指标须在查数前停止。拒绝原因、未执行标记、实际零次取数和零引用必须相符。保留失败终态，能力说明单独核验 |
| 受控条件不足以确认指标 | 说明尚未匹配、未查询并追问具体指标 | 即使澄清消息交付完成，也不能记为已解释能力缺口、已查询或无权 |
| 已核实当前账号无权 | 说明访问受限 | 不泄露业务值或记录是否存在，不推断指标未接入 |
| 授权查询已执行且来源明确证明范围内没有匹配记录 | 仅说明本次授权范围内无匹配记录 | 必须有该来源合同认可的完整覆盖和空结果证据。月度汇总返回不合规的空数组属于校验失败 |
| 有效观测为零 | 按原单位交付零值和相应证据 | 缺月、空值、校验失败和来源不可用均不能补零 |

“实际到账”在当前销售汇总目录未接入。其能力说明按首行验收。销售额、订单数和[实际应付金额](../../apps/api/app/domain/analytics/metric_registry.py#L383)均不得充当到账金额。若只进入指标澄清，需继续记为说明未完成。不得将这项验收定义追溯应用于冻结评分。参见[离线验收对照](../../apps/api/app/tests/test_supervisor_delivery_evidence.py#L127)。
