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
