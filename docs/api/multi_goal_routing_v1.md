# Multi-Goal Routing v1：待审核跨层契约草案

2026-10-08 默认来源修复：所有者批准未指定 KB/文档/附件时，仅使用本次授权内的已发布且可重开范围；显式未发布目标保留并提示发布。服务端 `GoalKnowledgeScopeV1.sources` 和共享检索日志计数复用既有 `MAX_RETRIEVAL_TARGETS=10`；普通 Fixed E0 的 `KnowledgeSkillScopeV1` 自动选库仍限三库。未增加公开 DTO/SSE 字段，来源、文档、父子 Grant 和快照闭包仍严格校验。详见[修复决定](../decisions/2026-10-08-default-published-knowledge-scope-fix.md)。

状态：**P1 语义获所有者审核，可用于后续分阶段实施；本文件尚非运行 API，不能据此开启流量**。既有权威合同 `query_envelope_v1.md`、`route_plan_v1.md` 与五层 ADR 继续生效。

## 1. 身份、粒度与最大值

### 2026-12-17 受审标题和报告历史对照

仅在现有文档派生授权和 `document_content` 下使用[按修订审核的标题](knowledge_base_release_snapshot_v1.md)。
原文主体的完整标题及位置须精确核验。接受书名号标明的标题或句首完整标题加明确边界。
不按子串、编号或语义近似猜测。重名、版本漂移、撤权或缺失均不得绑定。计划和引用仍携带
原件全名与原始版本。受审标题不得覆盖授权结果，也不允许跨会话补齐来源。

限定历史报告中两个市场相对前一年的变化复述。要求原题为独立、无依赖的单一需求，
报告年度已结束，基年为其前一年，且唯一文件由完整受审标题绑定。仅将题面明确给出的两年及
比较依据保留为内容条件，按原文查询，不派生文档有效期。附加约束不能丢弃。
只在已有未审日期内容开关开启时，允许以同一原文段中两项分别明确的年份、对象和变化为据
摘录作答。两项均需核验，保留日期限制及来源。当前状态、跨期推算、局部与全球口径替换、
证据缺失或相互冲突均不适用。

### 2026-12-16 文档标题规范化

**定点内容问答的稳定性。** 既有逐主体事实模式下，单目标、单主体的文档内容问答可从准入后的单修订材料提取明确的原文子句、首页印刷日期与同名指标，或按提问顺序投影同一张表的多型号数据行。仅限所有请求字段完整且唯一的情形。含依赖、时间条件、现行有效性、缺项、不同文档或不同单位等情况不启用直接投影，继续使用原有策略和验证器。完整命中时无需请求另一版草稿。原文摘录重验引用、主体及时间范围，表格按原始行标识和字段值核对。业务日期限制、权限、调用预算、交付复核和逐行证据均不放宽。

数字校验仅在已绑定文件名或已证实的同组型号标题范围内识别元数据。型号出现的数字不能用作测量值依据。一般叙述仍需核对引用内容。稳定性通过提问内容、执行回执、历史正文、引用位置和展示结构核验，每一轮使用新的请求标识。

P4h 原有完整文件名路径保持不变。仅当知识问答按文档内容作答，既有授权允许从活动清单派生文档主体时，可在原始需求片段内核对书名号标注的标题。

- 标题可完整等于去掉最后一个受支持扩展名的文件名。显式指定文件名数字尾号时，书名号内容须等于全角或半角冒号前的系列名，尾号须与文件主名结尾相同。
- 形如“比较系列《甲》和《乙》”时，系列名须精确相同，冒号后的题名须精确匹配，可附八位数字尾号。两项按原文顺序各自唯一匹配，且指向不同的文档。明确询问两份资料同一指标的百分点差时，将比较归为定点问答；全文比较保留原用途。
- 以上规则不采用部分文本、相似度或上传时间选择文件。多解、缺项或不可用仍须澄清。原文和候选主体保留原始标注及片段哈希。路由主体展示名取自已核验的活动清单，实例授权、校验器和证据仍核对完整名称、版本与内容哈希。文件名尾号不产生业务日期依据，文件名外的时间与版本约束继续生效。

**2026-12-22 泛指资料类别。** 仅当来源明确泛指一类资料，未指定实体、原件、版本或时效且没有歧义时，语义候选可将 `subjects` 留空。需求片段、独立问句和目标必须保留来源限制。检索沿用原问，逐条依据所引文字核对来源与事实。主题相似或库画像不能代替条款依据。已标注的主体不得为通过核验而删除，具名原件和具体实体仍须精确核验，有歧义时保留澄清要求。

模型端 `TaskRequirementV1.source_category` 为可选原文摘录，适用于单一、无依赖、无其他身份和时间等约束的 `document_content` 事实问答。服务端检查原问全覆盖，类别须逐字出现在需求和目标中，不能同时填写主体、具名标题或约束。保留既有候选的解析路径。类别不生成文档授权或受审主题，不写入新的 RoutePlan、SSE 或前端字段。

### 多目标的知识库渠道与独立计算交付（2026-12-24）

多目标下 `source_category` 仍须为空。常规自动路由启用销售分析澄清后，模型输入适配器可以识别原文中明确、肯定的知识库查询指令。仅当候选的渠道逐字匹配该需求、目标描述逐字保留渠道和所查内容、用途为 `knowledge.question_answer` 的 `document_content` 回答，且无主体、依赖、共享或单项约束时，才把模型重复写入类别的渠道绑定到现有知识问答目标。校验记录 `knowledge_channel_bound`。原片段、目标、顺序和用途均保留，按原文区间验哈希，检索仍受本次知识授权和快照约束。该适配不生成授权或文档身份。

类别、具名库、标题、否定、备选渠道、附加条件和无法验证的改写仍走原校验。多目标来源格式纠错最多沿用一次机会。保留每个原始目标及其依赖，原类别字面须留在原项片段和目标中。无法表示时该项只能保持未映射或拒绝，不得并入其他项。显式知识范围和附件入口继续使用各自的原校验。

**独立计算与零命中。** 对下文首版的整体拒答规则作一项限定。仅当整批都是已调度、互不依赖、无未映射项的描述性分析与资料内容问答，所有知识检索实际返回 `empty`、没有准入决定、知识状态逐项为 `insufficient / GOAL_EVIDENCE_EMPTY`，所有分析执行成功并逐项通过独立业务证据和计算核验，才允许组合交付 `partial`。知识证据批次保留原 `refused`，知识项只说明本次未检索到可确认的资料，不分配事实、天数或引用。按原请求、授权、路由和执行批次哈希核对各项身份。已核验的分析保留原序号、期间和数据引用，混合简答也显示期间。分析简答的显示调整不改已封存正文或哈希。

有候选文档但不获准、时效不明、证据冲突、检索受阻、依赖未完成、授权或来源失效均不适用上述处理。纯知识、报告、目录和依赖任务继续按原合同执行。没有增加工具、模型重试、公开 DTO 或流事件。回退时同步还原输入适配、组合交付条件和对应展示，保留历史证据与旧合同。

**2026-12-17 两份具名文档的分项事实。** 经负责人批准，单一、无依赖的 `document_content` 问答若明确指定两份文件，要求“分别”或“各自”给出具体字段（如尺寸、数量、成立时间及关系），Routing 按原文提取两个标题和区间，将该类 `comparison` 规范为 `answer`。两份原件须在当前授权范围内按序唯一绑定，任一缺失或歧义须澄清。保留完整原问题和限制条件。全文、概括、综合异同、版本比较及现行有效性不适用，全文解析失败后不得降级到此路径。

复用既有文档综合、逐主体事实、主体澄清和质量验收开关及原调用预算。Analysis 仅接受两个互异文件、每项证据只对应一个具名主体、各主体事实与覆盖均通过核验的结果。单方无证据、字段缺失、来源冲突或所需开关未开启时不交付分项结论。沿用 `SubjectFactResultV1.reason_codes` 的 `DOCUMENT_EXCERPT_FIELDS_VERIFIED` 标明仅核对所引片段中的指定字段。附问能否认定最终实测值时，附加 `DOCUMENT_MEASUREMENT_UNCONFIRMED` 提醒不凭资料记载直接认定实测。Delivery 保留逐项引用与业务日期提示。无新外部字段、额外调用或 OCR 行为。撤回本次定点归类和对应校验、范围提示即可恢复原路径。

2026-12-22 分项覆盖核验。两份文件的语义事实仍逐份验证。服务端核对各自的主体、需求、证据标识和哈希后，在第二份原有预算内合并做一次完整性判断。两边均须有实质回答，整体须覆盖所有问题及所问关系。模型仅返回两个来源的布尔判定和整体结果，不能重新分配引用。任一来源缺项、冲突、越界或返回格式非法时，两边均不交付。其他问答和全文比较沿用原核验。

同一分项请求的两份草稿只提议各自原件能直接证明、且用户要求的内容。不同对象分别取值时，不能强求每份材料重复另一份的字段；若原问指定两份均须给出同一字段，则两份都要核实。未提及说明不能替代事实，关系必须有明确依据。保留原始任务、独立证据及既有调用预算。

只问同一对象长度时，两份文件各有唯一明确的对象与长度原文子句，且无时间、维度或其他约束，允许逐主体使用既有 `exact_excerpt` 核验。每条保留原文对象、数值、单位和各自证据，速度单位不作长度。缺项、多解、预测、更正或对象不符时不做直接摘录，仍走原有语义核验。

同库多文档片段检索在同一授权绑定内按文件 ID 分开召回，最多 16 份，不超过当前库原有候选条数。复用同一查询向量与发布快照，在原重排及上下文预算内优先覆盖各文件。原有表格上下文读取仍须满足文档集合限制。请求不能自行提交内部文件集合，越界、索引漂移或预算不足以分配候选时拒绝处理。原有引用、证据准入和日期有效性检查保持不变。

两份具名文件之间明确询问“后者比前者高或低多少个百分点”时，按原始顺序绑定两个主体，查询对应指标。仅在文档内容目的、双主体授权、逐份证据通过且原文档综合开关开启时，Analysis 对两份资料中同名指标的明确百分数进行十进制减法。指标缺失、存在不同观测值、仅有预测或两份材料指向同一文件时不计算。该计算不用于相对增长率、版本优劣、全文异同或当前有效性判断。关闭综合开关后拒绝计算。

沿用 `VerifiedClaimV2` 的 `calculation_ref` 与两条 Evidence 指针。内部 `GoalAnalysisResultV1` 及其派生结果增加可选 `calculations`，元素为 `CalculationLineageV2`。无计算时序列化省略，保留旧哈希。公式 `second_minus_first_percentage_points` 按原需求顺序登记输入，结果为第二个百分数减第一个百分数的带符号十进制字符串，单位为百分点。计算标识和有序输入须与 Claim 一一核对。Delivery 复用这条已验证结论与 Evidence 的两条引用，不重算。任何未审核的文档业务日期仍须明示，交付保持 `partial`。

一个 QueryEnvelope 对应一个不可变请求上下文；`requirement_id` 表示用户原始需求实例，`goal_id` 表示已注册的语义结果目标，`subject_id` 是该目标内的主题/对象，`node_id` 表示 Execution 工具步骤。四类 ID **不可互换**，同 `goal_type` 的两个 Goal 不能按类型去重。请求总体 DeliveryIntent 已有 `DeliveryPreference`，逐 Goal 的输出形态在下述 Goal 中表达。日常重点是准确识别 2～3 个意图；一个意图涉及多个对象时仍可只有一个 Goal，独立完成条件才产生多个 Goal。8/10 个目的仅为极端压力检查。候选/目标最多 32 个；33 个或无法完整解析时显式 `TOO_MANY_REQUIREMENTS`/请求分批，不截断为 32。

原文只在受限 Understanding/Replay 中保存。普通 RoutePlan/日志使用 `requirement_id`、字符区间及安全摘要/哈希；字符区间以 server-frozen `ContextPacket.effective_query` 的 Unicode code-point 序号计。**模型只提议 start/end，不能负责计算 SHA-256；服务端验证范围/非空，再计算并封存对应文本 hash。**模型提出的片段不是完整性证明：P2 的逐例 Gold 对照和独立覆盖检查仍必需。语义不确定时澄清，不用模型自报数量冒充无遗漏。

## 2. Query Routing（不可执行候选 → 正式 Goal）

拟议 `UnderstandingCandidateV2` 保留现有字段并以新版本适配器新增：

```text
goal_candidates[]: GoalUnderstandingCandidateV2
  candidate_id, ordinal, goal_type, objective, standalone_query,
  entity_mentions, time_expression, slot_candidates, depends_on_candidate_ids,
  confidence                         # 均沿用 v1
  requirement_span: {start, end, text_sha256}
  subject_mentions[]: {subject_id, label, span?}
  per_goal_constraints[]: {kind, value_candidate, span?}
  output_intent: answer | list | summary | comparison | export | report | document_catalog
unmapped_requirements[]:
  {candidate_id, ordinal, requirement_span, safe_reason_code,
   depends_on_candidate_ids[]}
```

`unmapped_requirements` 表示明确提出但无注册/可用能力、被明确取消或不可安全映射的需求，**不能**被当作 Goal、Grant 或工具参数；原因须区分 `UNREGISTERED_GOAL`、`CAPABILITY_NOT_AVAILABLE`、`CANCELLED_BY_USER`、`SEMANTIC_UNCERTAIN`。最多 32 个候选与未映射要求的合计，不允许 ordinal 重号。`subject_mentions` 保留产品/制度/主题对象，不等同注册实体或授权文档 ID。顶层 `deliverable_spec`/QueryEnvelope 的交付偏好仍负责整体形态；逐目标 `output_intent` 只用于完成条件，不由模型决定 UI 模板。2026-09-29 所有者批准为“查找资料”增加显式 `document_catalog` 用途；普通 `list` 仍表示列举答案内容，不能据此选择目录或宣称清单完整。用途只表达结果语义，不授予文档权限；目录执行与交付仍需后续版本化合同和开关。

`ResolvedGoalV1` 是 Query Routing 内部逐目标确定性结果：`candidate_id`、`entity_refs`、`resolved_slot_refs`、`time_scope`、`version_intent`、`missing_requirements[]`、`conflicts[]`、`inherited_constraint_origins[]`。每个结果只能从对应可信原文区间/明确共享范围解析；整个请求的汇总仅用于预算/授权上界，不能写回各目标。业务编号、时间与版本不能从另一目标的 `standalone_query` 继承。共享条件须有可核对的原文来源和目标列表。

**P4f 内部共享时间合同（未接入聊天）：** `understanding-candidate.v2.shared_constraints[]` 首版仅接受 `kind=time`，每项提供 `source_span`、`scope_span` 和按需求顺序列出的 `target_candidate_ids`（至少两个）。服务端对两个片段核验原 Query 的边界与 SHA-256；时间来源必须位于范围内，含明确共享措辞且不含动作，不能与需求片段重叠。范围必须完整包含且仅包含全部所列已注册 Goal；触及未映射需求、目标遗漏或范围相交均拒绝。继承值仅由原文来源经现有确定性时间解析器产生；歧义年份、缺时间或局部冲突不可覆盖目标本地条件，冲突 Goal 须澄清。`inherited_constraint_origins[]` 和 `pending-route-state.v2.goal_states[].inherited_constraint_origins[]` 仅记录 `shared:time:<source_hash>`，不存原文。实体、订单、比较基准、文件/附件版本仍不支持共享继承。此合同不赋权；实例级 ScopeGrant 与资源防串用门禁仍照常运行。

拟议 `RoutePlanV3` **扩展单个既有 RoutePlan**，不另造任务图：`schema_version=route-plan.v3`，`goals: GoalSpecV2[]`，`unmapped_requirements: UnmappedRequirementV1[]`，沿用 `request_ref`、`query_resolution`、`scope`、`delivery_intent`、`policy_summary`、`clarification/rejection`、`lineage`。`GoalSpecV2` 沿用原 `goal_id/ordinal/domain/goal_type/objective/standalone_query/entity_refs/resolved_slot_refs/evidence_requirements/depends_on_goal_ids/confidence/reason_codes`，新增：

```text
requirement_id: ContractId
requirement_span_ref: {start, end, text_sha256}
subjects[]: {subject_id, display_label, resolved_entity_ref?}
constraint_refs[]: {kind, resolved_ref, origin_requirement_id}
output_intent: answer | list | summary | comparison | export | report | document_catalog
```

`GoalSpecV2` 中的 `resolved_ref` 是服务端生成、类型化、不含 SQL/真实数据值的引用；不能由模型填写。`depends_on_goal_ids` 仍仅表示语义依赖。未映射要求与 Goal 的关系靠 `requirement_id` 和 `depends_on_candidate_ids` 在服务器安全转换后的 `blocked_by_requirement_ids` 表达，不伪造一个已授权 Goal。`RoutePlanV3` 完整性不变量：每个需求实例恰有一个 `GoalSpecV2`、`UnmappedRequirementV1` 或逐目标澄清状态；不存在没有需求来源的可执行 Goal；ordinal 稳定，依赖本请求内且无环；无法证实完整则 `clarify/reject`，不得 `proceed`。

### ScopeGrant 实例级扩展

拟议 `AuthorizedScopeGrantV3` 延续 v1/v2 的请求、actor、时间、能力、source/entity/row/field、Release/registry/data-profile 与 hash 闭包，增加：

```text
goal_grants[]: {
  goal_id, goal_type, outcome: authorized | denied,
  capability_ids[], source_ids[], entity_ids[], knowledge_base_ids[],
  document_ids[], attachment_refs[], row_policy_refs[], field_policy_refs[]
}
```

现有 `authorized_goal_types` 仅是兼容投影，不能作为实例级许可。每个 goal grant 必须是请求 Grant 上界的子集，并绑定 `goal_id`；计划节点范围又是对应 goal grant 的子集。对同类型多个目标分别校验，授权拒绝只输出通用安全码，不透露被拒来源是否存在。`RoutePlanV3.scope` 仍只携带原 Grant ref/hash，Execution 从受信存储解析并验真。对多源混合而现有 `workspace`/单 SourceBinding 无法闭包的请求，明确 `COMPOSITE_BINDING_UNAVAILABLE`，不得强配单一 workspace。

**P4c 实现状态（尚非运行授权）：** 后端已有严格的 `AuthorizedScopeGrantV3` / `GoalScopeGrantV1` 结构校验。v3 固定 `query_envelope_hash`、`release_id`、`goal_registry_version`；每个实例的 capability/source/entity/KB/document/attachment/row/field 集合必须是请求 Grant 上界子集。Goal ID 唯一；任一 Goal 权限拒绝不能与其他获授权 Goal 混成可执行 Grant；重试须保留实例集合与版本身份，逐实例只能收窄。内部 `authorize_goal_instances` 用同一 ACL 快照先算请求上界，再逐实例求交；原文需求覆盖/区间也在签发前复核。任一实例拒绝即整体拒绝。v3 仍不允许投影到旧 RoutePlan 或 Execution 引用，节点级范围绑定与 RoutePlanV3 校验属后续 P4/P5。

`pending-route-state.v2` 在现有 actor/session/TTL/CAS SQLite 存储中按版本分发，记录每个 `goal_id`/`requirement_id` 的缺项、状态和依赖，并封存 QueryEnvelope hash、Release、Goal Registry、Source Binding、Data Profile、authorization revision 及可选 Grant hash。旧 v1 澄清入口不能消费 v2；P4c 仅完成存储隔离，当时尚无 v2 续接服务。无新表、无查询正文或令牌明文持久化。

**P4d 增量：** v2 快照另固定 candidate ID/ordinal、原需求片段 hash、不可执行需求的 ID/ordinal/hash/安全原因/依赖，以及 auth session/identity/role、配置/能力/业务模型版本。既有澄清服务增加内部 `open_goals`/`resume_goals_with_token`/`advance_goals`：当前请求必须重新提供完整、经原文校验的候选与逐目标解析，按稳定 ID/顺序/类型/依赖及不可执行需求集合对齐旧快照；仅原本缺参的目标及其依赖可更新，其他目标状态必须逐项相同。每次续接由现有实例级授权服务重新签发 Grant，任一权限拒绝整体关闭；版本/TTL/令牌不符先拒绝。没有受控 ArtifactRef，不跨请求复用完成结果。此入口未接 RoutePlanV3/Execution/聊天流量。

**P4e 安全边界：** `QueryEnvelope.requested_resources` 是请求级选择，不证明多个知识/文件查询 Goal 各自对应哪个 KB、文档或附件。没有受控逐目标映射时，多个资源消费 Goal 加显式文档/附件选择或多 KB 选择直接拒绝 `PER_GOAL_RESOURCE_BINDING_UNAVAILABLE`；单个 KB 可共同使用，单个文件目标与独立业务分析不会互借文档权限。文件版本词只产生独立的 `version_basis` 缺项，目录权威版本 ID 未解析前不得执行“最新/旧版”比较。此拒绝门禁不能代替后续文件绑定合同。

**P4h 内部文档身份匹配（所有者已批准唯一精确名称策略）：** 在既有受授权 KB 快照的同一次活跃 Release 读取中，可按显式参数临时投影已启用文档的 `kb_id/release_id/document_id/revision_id/content_hash/display_name`；若 Grant 指定 document IDs，投影只能取其子集。默认快照不投影文档名；管理端工作头/待激活目录不进入普通查询路径。确定性匹配器先重验 v2 原文需求片段/hash，再只在各知识 Goal 自己的片段内作大小写敏感、无模糊扩展的完整文档名称字面匹配，并调用现有实时文档可用性判定。恰好一项匹配才生成不含文档名的 `GoalDocumentBindingV1`（候选 Goal、KB、Release、文档、revision、内容 hash、匹配名称 hash）；零项、多项或当前不可用时该 Goal 记 `document_identity` 缺项。模型的 `standalone_query` 和请求级资源并集不能填补局部缺项；“最新/旧版”的 `version_basis` 仍独立澄清。此结果**不签发 ScopeGrant，也不作为可执行引用**；正式逐实例 Grant、RoutePlanV3、澄清入口尚未消费它，原多资源拒绝继续有效。

**P4i 内部实例级文档签发（未接入聊天）：** 新的显式 `authorize_goal_document_instances` 复用原实例签发的同一 ACL 快照；旧 `authorize_goal_instances` 仍在多资源场景预先拒绝。新入口先签请求上界 Grant，只有它 `full` 且含 KB 与文档 ID 时，才在该 Grant 有效期内一次读取受限活跃 Release 快照并运行 P4h 精确匹配。匹配结果的 KB/document 必须位于上界及当前 Goal 的授权范围内，Release 必须与快照相同；来源 ID 只能保留同时覆盖该 KB 和文档的已授权来源。`GoalScopeGrantV1` 逐实例收窄到一个 KB/文档/来源子集，任一 ACL 拒绝则全请求 denied；缺精确匹配只产生安全候选 ID 的 `PER_GOAL_DOCUMENT_IDENTITY_UNRESOLVED`，无成功 Grant；快照/lineage 不符则拒绝。内部 `GoalDocumentAuthorizationDecisionV1` 保留正式 goal ID、revision/content hash、请求上界 Grant hash 与 KB 快照 hash，不包含文件名，也不能转成旧 RoutePlan/Execution ref。附件、无文档 ID 的宽 KB 授权、旧版/最新有效版推断仍不由此入口放行；正式 RoutePlanV3/澄清入口尚未接线。

**P4j 显式 v3 RoutePlan 验真入口（未接入聊天或执行）：** 已有 `RoutePlanV3`、`GoalSpecV2`、`UnmappedRequirementRefV1` 与 `RouteScopeV3` 严格 DTO；v3 仅经 `AuthorizedScopeGrantV3.to_route_ref_v3()` 生成实例版路由引用，旧 `to_ref()`、`to_execution_ref()` 及旧 `RoutePlanValidator.validate()` 仍拒绝 v3。应用层 `MultiGoalRoutePlanValidator.validate_v3()` 必须显式收到原 `QueryEnvelope`、`ContextPacket`、`ResolvedGoalsV1`、正式 Goal ID 映射与同请求 v3 Grant；含文档实例时另须 P4i 签发回执。它重验原文需求区间/hash/覆盖、实例数和顺序、目标类型/原文目标/输出意图/依赖、逐目标确定性槽位、来源与 Grant 子集，并核对请求 hash、actor/role/授权修订、配置/能力/数据/Source Binding、Release 及文档签发回执。当前只验证 `proceed` 且所有待执行 Goal 均完整授权；不可验证的 `constraint_refs`、缺参或依赖未映射要求均拒绝。未映射的独立要求可保留为非执行项，但其部分执行和最终说明仍待后续接线。此入口只证明内部路由结构，不授予执行器节点许可；文档修订/快照依据由原 P4i 回执持有，路由计划仍只存 Grant ref/hash。

**P4k 现有路由服务的内部 v3 组装入口（未接入聊天或执行）：** `RoutePlanService.compose_v3()` 接受同一请求的已解析 v2 候选、实例 Grant、正式 Goal ID 映射及可选 P4i 文档回执，按候选顺序构建单个 RoutePlanV3；每个 Goal 的原文片段、主题对象、输出意图、局部实体/槽位和语义依赖独立保留，证据种类从同一 GoalRegistry 的登记定义产生。不可执行要求保留在 `unmapped_requirements`，不能转成 Goal。组装后必须通过 P4j 验真器才返回。仅完整授权且无缺项、冲突或尚无来源合同的共享/局部约束可进入本入口；依赖未映射要求、未证实结构化文件路径或不一致的报告交付意图安全拒绝。当前 `plan()` 仍使用 v1/v2，不会自动调用 `compose_v3()`；v3 没有执行引用，也不启用流量。10 个同类型文档 Goal 与一个显式依赖已在定向合同测试中保留为 10 个实例，不代表在线模型理解质量。

**P4l 内部逐 Goal 澄清计划（未执行就绪子集）：** 既有 `PendingRouteStateV2.goal_states` 的 `ready / needs_clarification / blocked` 现由模型层复核依赖闭包：无自身缺项而依赖未就绪时只能 `blocked`，不能伪装 `ready`。`RoutePlanService.compose_v3(pending=...)` 可引用既有 `open_goals()` 当次签发的初始 v2 状态，生成 `disposition=clarify` 的同一 RoutePlanV3，保留每个目标的需求 ID、缺项以及被哪项需求阻塞；独立的 ready 目标仍留在状态中，但**本版不执行它们**。应用层验真重核 PendingState 的 actor/session、请求/Grant/Release/版本、目标与未映射需求集合、状态/令牌 hash/期限和安全提问；不能由客户端自报状态。当前只支持初次 `route_plan_revision=1`，续接产生的新修订尚未组装成 v3；依赖未映射要求的目标在旧 PendingState 缺少安全引用字段，因此在授权读取前明确拒绝，不静默丢边。多文档身份澄清仍未接 P4i 新签发入口。`clarify` 计划与所有 v3 计划仍被旧执行器拒绝；权限拒绝整体终止规则不变。

**P4m 内部续接修订：** 显式 `compose_v3(previous_pending_state=...)` 可消费现有 `advance_goals()` 重新授权后的 Grant；仍缺项时同时传新签发的 `pending`，全部补齐时不传 `pending`。RoutePlan 沿用原 `route_plan_id`，修订号递增，`lineage` 记录前一修订、待澄清状态 ID 和因果 Trace；已确认需求沿用原 `requirement_id`，不按当前追问重新编号。验真器核对前一状态的 actor/session、Release/配置/权限版本、请求资源、Goal/不可执行需求集合及新状态的父 ID、attempt、期限和当前 Grant。未传可信前序状态或修订不连续时拒绝。此合同仅覆盖内部状态→路由投影；正式 `plan()`、Execution/聊天、已完成结果复用与部分执行均未放行。

**P4n 续接输出一致性补强：** 在 P4m 的前序状态基础上，续接 `compose_v3` 还必须传入同次 `advance_goals()` 的 `MultiGoalClarificationTransition`；其中 Grant、新 pending（或全部补齐后的空 pending）必须与显式参数相同。验真器按当前已复核的候选和稳定 Goal/Requirement ID 重算逐目标状态，要求与 transition 及新 pending 一致；完全补齐时所有状态都须 `ready`。前序状态、Grant、新状态不能从不同续接结果拼接；旧初次组装接口不需要该 transition，聊天和执行器仍不消费 v3。

**P4o 已批准合同（分批实施）：** 对多文档身份缺项，不能复用要求 `full` 实例 Grant 的旧 `open_goals()`，也不能给未绑定 Goal 复制请求资源并集。采用版本化、不可执行的“请求授权上界＋逐目标文档缺项”澄清证明，并在后续 pending 中显式标明它**不是**完整实例 Grant。`clarify` RoutePlan 只绑定状态/令牌和一个确定的目标需求 ID，不生成可执行 v3 Grant ref；追问仅在该目标、原资源上界及当前受授权活跃 Release 下重新精确匹配。权限拒绝整体终止，超出原资源选择则关闭并要求新请求。当前仅 P4p 证明合同已落地，pending/RoutePlan 接线仍待实施。

**P4p 非执行证明 v1（内部，尚非路由/执行引用）：** `GoalDocumentClarificationProofV1` 仅含 `request_id/trace_id/actor_id/conversation_session_id`、QueryEnvelope hash、请求 Release、原请求上界 Grant ref（必须非 v3）、活跃 KB 快照 hash、缺项 candidate/Goal ID 列表；可计算 canonical proof hash。它不包含文档标题、正文、文档 ID 或完整 ScopeGrant。签发前同一 ACL 快照上所有 Goal 均须通过局部授权，且快照必须与请求、上界 Grant、KB 与文档 Release 一致；否则整请求 denied 或安全拒绝，不能输出缺项证明。现有异常仍保留安全 candidate IDs 兼容字段，但增加 `proof` 供后续待澄清签发消费。此证明不能调用 `to_ref()` 或 `to_execution_ref()`，没有 v3 实例授权权限。

**P4q 内部待澄清状态 v3（仅打开，不续接/不执行）：** 既有 `RouteClarificationService.open_document_identity_goals()` 在同一次 P4p 授权调用中取得不可执行证明，按 candidate/Goal 映射将 `document_identity` 仅加到真实缺项目标，再复用逐 Goal 状态投影与原 SQLite actor/session/TTL/CAS 存储。`pending-route-state.v3` 在 v2 身份/版本/目标字段外，明确保存**非 v3**授权上界 Grant ref、证明 hash、活跃 KB 快照 hash 和本轮唯一 `clarification_target_goal_id/requirement_id`；`authorization_grant_hash` 必须为空。目标按 ordinal 选择第一个缺文档身份的 Goal，确定性安全提问只指出“第 N 项”与“文档完整名称”，不披露目录标题。状态期限不得超过授权上界到期或重新验证时间。旧 v1/v2 续接入口拒绝 v3；v3 的专属续接、目标化 RoutePlan 验真与后续完整实例 Grant 尚未实施，不能把 `ready` 局部状态当执行许可。

**P4r v3 只读续接（不接受答案值）：** `resume_document_identity_with_token()` 只从原 PendingStateStore 按 actor/session/状态 ID 读取 v3，复核令牌、auth session、身份/角色/授权修订、配置/Goal Registry/能力/业务模型/Source Binding/Data Profile、请求资源、Release 与上界到期/重新验证时间。它返回原不可变状态和已锁定的目标，不修改 CAS 行、不重新授权、不匹配追问文本，也不签发实例 Grant。旧 v2 续接共用同一版本/范围校验函数但继续精确拒绝 v3。下一步回答解析必须只消费锁定 Goal，重新核对原资源上界、ACL 与活跃 Release；多 Goal 连续缺身份时，已验证的前一目标身份须用受控无正文引用保存并每轮重验，不能从自由文本或旧快照猜测。

**P4s 非授权单目标答复匹配器：** `resolve_goal_document_reply()` 重验原始候选的需求区间/hash，只接受明确指定的一个知识目标 candidate ID；在调用方提供的文档身份投影中，以去除答复首尾空白后的**完整答复**与文档完整名称作大小写敏感精确相等比较，并复核实时可用性。唯一命中返回该目标的 KB/document/revision/Release/content/name hash 候选；零项、同名多项或停用仍为 `document_identity` 缺项。它不能替代 P4r 的令牌/目标核对，不能自行获取授权目录或签发 ScopeGrant；调用方必须先在原资源上界内重新核验全部 ACL 并读取当前活跃 Release。当前尚无该授权接线、跨轮受控身份持久化或状态推进，匹配结果不得用于 RoutePlan/Execution。

**P4t 内部受授权回复预检（未连接 v3 状态）：** `AuthorizedScopeService.preflight_goal_document_reply()` 复用现有 `_authorize_goal_instances` 的请求上界 Grant、同一注册表快照、全部逐 Goal 局部 ACL、受限活跃 Release 文档投影及快照 lineage 检查；任一权限拒绝先于目录读取。仅当指定目标原始需求确实缺文档身份时，才调用 P4s 完整名称匹配，并再次要求命中的 KB/document/source 位于该目标局部授权子集。返回 `GoalDocumentReplyPreflightV1`，只含目标 ID、非授权匹配候选、本次授权上界 Grant ref 和快照 hash；不生成 v3 实例 Grant，不写 pending、不发 RoutePlan/Execution ref。它目前要求同一次调用中相互一致的受信 `QueryEnvelope/ContextPacket/ResolvedGoalsV1`，**未**把该结果与 P4r 的旧 pending/令牌或旧请求上界做子集核对；原 v3 只存上界 hash/ref、不存资源内容，因此预检结果绝不能独立推进续接。后续版本化受控身份/旧上界资源摘要和 CAS 设计完成前，聊天路径保持关闭。

**P4u 独立授权范围封印（尚未进入 PendingState）：** 内部 `authorization-scope-seal.v1` 只能从完整的旧版请求上界 `AuthorizedScopeGrant` 生成，保存其非 v3 Grant ref 和一个稳定范围 SHA-256；不保存 KB、文档、来源、实体或策略 ID 清单。摘要覆盖 Grant 版本、`full` outcome、稳定身份/权限版本字段，以及已有 ScopeGrant `_SET_FIELDS` 的全部授权集合；只排除每轮必变的 request/trace/grant ID 与时间。后续必须先有另一份当前有效、重新签发且 `full` 的 Grant，且原上界未过期/到重验时间、授权修订相同、稳定范围摘要**完全相同**，否则失败关闭。完全相同比子集规则保守：即使权限收窄也要求新请求，不能凭摘要猜测哪些 Goal 仍可安全继续。当前封印仅为服务器内部纯合同；未放入 v3、不接 P4t 预检或任何客户端/执行引用。后续若要改为 v4 pending 并保存逐 Goal 已确认文档身份摘要，须按 ADR 先审核具体版本/字段和迁移规则，不得静默扩充 v3。

**P4v 已批准合同的第一批（证明/状态/存储）：** 新 `GoalDocumentClarificationProofV2` 在同一次完整 ACL 与活跃 Release 快照下，加入与请求上界 ref 完全一致的 `authorization_scope_seal` 和初始已唯一匹配知识 Goal 的 `confirmed_document_identities`；权限拒绝仍先于目录读取。每条 `pending-document-identity-digest.v1` 只含 Goal/Requirement/Candidate ID、域分隔的 KB/document/Release/revision ID hash、content/name hash；不额外复制文档名/正文/原始文档 ID。`PendingRouteStateV4` 继承旧 v3 的 actor/session/版本/单目标缺项和期限，但强制封印 ref 等于上界 ref，且摘要按 Goal ordinal 与所有已绑定知识 Goal 一一对应；缺项目标不能伪装成已绑定。SQLite 按 `schema_version` 精确读 v1～v4，拒绝旧 v3 直接 supersede 为 v4；旧 v1/v2/v3 原合同与入口未变。旧 v3 的 `scope_intent.requested_resource_refs` 已含请求所选文档 ID，本批仅保证新增受控摘要不再复制这些原始 ID。

**P4w 显式 V4 打开入口（不接入聊天）：** `RouteClarificationService.open_document_identity_goals_v4()` 复用旧入口的映射、请求资源范围、证明上下文、期限、逐 Goal 缺项与单目标提问校验；区别仅在同一次授权核心调用 `authorize_goal_document_clarification_v2()`，并将返回的封印及初始已确认文档身份摘要放入新 V4 状态。旧 `open_document_identity_goals()` 仍创建 V3，不自动升级。权限拒绝不读取目录、不落 pending；V4 提问仅显示目标序号和“文档完整名称”。V4 目前只能显式打开和存储，旧 V3 续接明确拒绝 V4；V4 专属续接、每轮全部摘要的当前 ACL/活跃 Release 复核、封印比较、CAS 回复推进、完整实例 Grant、RoutePlan/聊天/Execution 仍未接线，不能把局部 `ready` 当执行许可。

**P4x V4 专属只读续接（替代上段“尚无专属续接”的阶段状态）：** `RouteClarificationService.resume_document_identity_v4_with_token()` 只接受精确的 V4 类型，复用 V3 的 actor/session 存储读取、令牌哈希、auth session/identity/role/授权修订、Release/配置/Goal Registry/能力/业务模型/Source Binding/Data Profile、原请求资源选择与上界到期/重验时间校验。旧 `resume_document_identity_with_token()` 仍只接受 V3，二者不自动迁移。只读成功返回同一状态 hash 和锁定目标，不解析答复、不读 ACL/目录、不写 CAS 或签发 Grant；存储层到期时可按既有规则标记 expired。**仅此检查不能证明当前权限和已确认文档身份仍有效。** 每轮完整 ACL/活跃 Release 复核、封印完全同范围比较、全部已确认摘要复核、CAS 回复推进和 RoutePlan/聊天/Execution 接线仍待后续批次。

**P4y 原请求上下文下的显式当前授权/目录复核（不接入续接）：** `AuthorizedScopeService.revalidate_goal_document_state_v4()` 只接受与 V4 状态原始 QueryEnvelope hash 和 Goal/Requirement/原文片段身份一致的受信 `QueryEnvelope/ContextPacket/ResolvedGoalsV1`；其调用方尚须提供可信原请求上下文。它沿用现有授权核心新取注册表快照、重新签发完整请求上界并核验所有逐 Goal 局部 ACL；任一权限拒绝不读目录。新上界必须与旧 `AuthorizationScopeSealV1` 稳定范围**完全一致**，且未超原上界期限；随后只从该 Grant 受限的当前活跃 Release 读取文档身份，逐条核对已确认 Goal 的 KB/document/Release/revision/content/name hash、局部 KB/文档/来源权限及实时可用性。任一变化安全拒绝。成功仅返回内部 `GoalDocumentRevalidationV1`（旧状态 hash、新上界 ref、当前快照 hash、已复核 Goal ID），**不是实例 Grant、RoutePlan 或执行许可**。此入口尚未绑定 P4x 的当前追问令牌/当前身份与受限原请求重放，也不匹配回复或写 CAS；后续必须将这些条件放在同一可信续接调用内重新验证，不能单凭复核回执推进状态。

**P4z 令牌与当前授权复核的内部合取预检：** `RouteClarificationService.preflight_document_identity_v4_with_token()` 在同一调用中从现有 SQLite 存储恢复精确 V4，核对当前追问的 actor/session、令牌、身份/版本/原资源与有效期，并要求追问 request ID 不等于原请求；然后把该状态交给 P4y 以同一时间点重新核对原请求 hash、全部逐 Goal ACL、旧上界封印、活跃 Release 和已确认身份。返回仍是非执行 `GoalDocumentRevalidationV1`，不解析回复、不写 CAS、不签实例 Grant。**原请求 ContextPacket/ResolvedGoalsV1 的可信取回尚不存在**：受限重放只有可选 QueryEnvelope/理解候选和 ContextPacket ref，不保存完整解析上下文，且其读取权限是审计用途。因此此方法只接受调用方提供的原上下文，不能独立证明其来源；在建立获批的可信来源前不得用于在线续接或视为 P4 完成。

**P4aa 可信原上下文来源（待所有者审核，未实现）：** P4z 仍由调用方提供 `QueryEnvelope/ContextPacket/ResolvedGoalsV1`。现有请求内 `ArtifactResolver` 不跨重启；消息存储缺原始解析快照；受限重放只保存可选 Envelope/理解候选与 ContextPacket 引用，且读取只供审计。因此不得用重跑模型、消息历史或 `restricted_replay.read` 代替原请求来源。拟在**现有 RouteClarificationService/PendingRouteStore 边界内**为新打开的 V4 状态原子写入一份短期加密的 `original-goal-routing-context.v1` 侧记录；V4 状态字段与旧记录不静默改动。侧记录只含原 QueryEnvelope、原 ContextPacket 的授权/RoutePlan 必要投影（request/raw-query/Release、context_packet_id、effective_query、query_plan）及 `ResolvedGoalsV1`、正式 Goal/Requirement ID 映射；不复制 selected_turns、memory_summary、文档正文、Grant 或执行结果。原请求原文与候选仍属于受限数据，必须密文保存。

写入须在 V4 授权证明已验真后与状态创建同一事务；任何缺钥、加密或事务失败都不产生可续接状态。读取必须先完成 P4z 的当前 actor/session/令牌/版本/期限校验，再用原请求 ID、RoutePlan ID、QueryEnvelope hash、授权封印及目标 ID 映射精确绑定侧记录；密文 AAD 覆盖这些身份、schema 和到期时间。只有服务端 Query Routing 内部能读取，失败/篡改/到期/审计不可用均关闭续接，不回退到调用方提供的原上下文。保留期不得超过初始 PendingState 的到期时间，状态终止后只清理密文，不保留复制品。正式接线须新增默认关闭的 `FF_V2_*` 开关及 `.env`/示例/YAML 镜像、独立密钥来源、Alembic 迁移和关闭回退测试；当前本段仅为待审合同，不改配置或流量。若读回的最小投影不能满足现有消费方，先显式调整消费合同，不能伪装成完整 ContextPacket。

**P4aa 审核后实施状态（2026-09-25）：** 所有者批准了上述最小侧记录方案。`original-goal-routing-context.v1` 现以显式 `capture_original_context=True` 打开，原始 V4 状态和 AES-GCM 密文在一个事务内创建；侧记录不保存历史消息、正文或执行结果。`preflight_document_identity_v4_from_store()` 先验证当前 V4 令牌，再审计读取密文并复用 P4y 当前授权/活跃 Release 复核，仍只返回非执行回执。原 V3、无侧记录的旧 V4 和默认聊天入口不自动迁移；无密钥/篡改/过期均安全拒绝。存储提供按初始期限的物理清理方法，部署时须安排调用；到期即不可读取。新增 Alembic `20260925_0051`，实际数据库升级、运行密钥与定时清理尚未部署。当前未接正式运行入口，因此未新增运行开关或改变 `.env`/流量；在接入前必须按仓库标准补齐开关及四处配置镜像。V4 回复 CAS、最终实例 Grant 与 RoutePlan/聊天接线仍未实现，不能视作 P4 通过。

**P4ab 回复非执行预检（2026-09-25）：** `preflight_document_identity_reply_v4_from_store()` 在同一内部调用中先校验当前 V4 令牌和新 request ID，再审计取回原上下文；授权核心使用一个当前 ACL/活跃 Release 目录快照复核旧封印与所有已确认身份，并只对锁定 Goal 精确匹配当前回复原文。返回 `GoalDocumentReplyPreflightV1`，仅携带旧请求授权上界 ref、目录 hash 和匹配结果；不修改 pending、不签当前请求实例 Grant，也不产生 RoutePlan/Execution 许可。**待审跨层问题：** 新追问 request ID 与旧语义片段/旧授权 request ID 不同，不能直接把旧 Grant 挂到新请求。正式推进前必须批准版本化续接身份合同，定义当前请求 Grant/RoutePlan 如何引用原 Goal 身份与旧请求 lineage，且只在旧资源上界内重新授权；未批准不得写 CAS 或执行。

**P4ac 已批准的续接身份合同及内部实现：** 所有者批准保留原语义快照作解释来源，但只能为当前追问 request ID 在原资源上界内重新签发实例 Grant/RoutePlan，并记录新旧请求 lineage；旧 Grant 不直接复用。`goal-continuation-context.v1` 固定原请求/当前请求 ID、原路由上下文 hash、原 ContextPacket ID、当前 QueryEnvelope hash、旧 pending hash、目标身份 hash、当前 Grant hash 与 RoutePlan 修订。授权服务先校验原快照，再以当前 QueryEnvelope 重取 ACL/活跃 Release，重新核验旧封印与全部已确认身份；目标回复精确命中且所有文档目标均绑定后，实例 Grant 的 request ID/hash 必须属于**当前**请求。`route-plan.v4` 在现有 RoutePlanService 内复用 v3 组装/文档证据验证，另绑定原语义来源和前序 pending 修订；不能被旧 Execution 适配器自动接收。V4 澄清服务仅在计划已通过验证后 CAS 关闭最后一轮；尚有文档缺项时只 CAS 到下一个目标，失败/并发冲突不推进。旧 V3、聊天入口、SSE、执行器和默认流量不变。此为内部 fake/SQLite 证明，不等于正式聊天/Execution 接线或质量门禁通过。

## 3. Execution（目标绑定、唯一执行器）

拟议 `GoalExecutionResolutionV2` 取消按 `set(goal_types)` 决定唯一 target 的正式多目标语义，改为每 `goal_id` 一个受权的 `GoalCapabilityBinding`：目标 ID、Goal/Grant/registry/Release/hash、capability pin、可执行状态、预算份额、已授权来源子集。一个目标可映射多个节点，多个目标共用一个只读调用时节点可关联多个 Goal，但每份结果必须分别验证目标级范围与 requirement 关系。legacy `target` 只为旧单目标/已审定专门组合投影，不能在 v2 声称代表所有 Goal。

**P5a 实施边界（2026-09-25）：** 已增加非执行的 `goal-execution-resolution.v2` 候选绑定：现有 v3 RoutePlan 验真后，逐 Goal 保留 `goal_id`、`requirement_id`、顺序、目标类型、实例 Grant hash 与能力候选状态；未映射要求原样保留，所有 requirement 顺序闭包和整个结果 hash 均校验。能力“可用”仅指调用方提供的当前注册能力集合包含已授权需求，尚不表示已核实工具、节点 ScopeGrant、结果引用或执行许可。报告标为 Delivery-only，不伪装成 Execution 工具；未发布能力标为 unavailable。v4 续接、节点编译、结果绑定与正式开关仍未接线。

**P5b 内部局部就绪绑定（2026-09-28，未执行）：** `resolve_v3_bindings` 可显式接收现有 `RoutePlanV3(disposition=clarify)` 与同请求 `PendingRouteStateV2`。先由原 v3 验真器核对 Envelope/ContextPacket、完整实例 Grant、actor/session、Release、令牌与逐 Goal 状态，再校验两者仍有效。返回的同一 `goal-execution-resolution.v2` 增加 `route_disposition`、`pending_state_id/hash`；`ready` 且授权/能力可用的独立 Goal 才标为 `candidate`，自身缺项为 `needs_clarification`，依赖未就绪为 `blocked`，后两者不得带可执行 capability。`proceed` 不得携带待澄清状态。该结果仍只是编译输入，**不是节点执行许可**；P4 文档身份 V4 的授权上界证明不等于完整实例 Grant，不能使用此 v3 绑定入口。旧单目标解析与关闭开关后的路径不变。

**P5c/P5d 内部实现（2026-09-28，默认关闭）：** `goal-execution-plan-compilation.v1` 沿用现有 `ExecutionPlan` 节点和同一个 `PlanExecutor` 调度循环。每个可执行 Goal 恰有一个节点及 `goal-node-scope-binding.v1`；绑定封印父 `AuthorizedScopeGrantV3`、逐 Goal `GoalScopeGrantV1`、request/actor/Release、能力、输出类型和授权到期时间。节点的来源、实体、KB、文档、附件必须与该 Goal 授权子集精确一致；行/列策略保留在完整 Goal Grant 内由适配器执行，不得扩大。不存在 v3 到旧 `ScopeGrantRef` 的强转。编译器直接读取同一组已注册 Goal 工具适配器，不另维护可执行能力手写清单；没有已注册适配器的目的明确标为 `unavailable`。

依赖边由 `goal-dependency-input.v1` 只声明前序 node/Goal、输入名和期望输出类型。前序成功后，执行器从**本次请求内**的 hash 封印 `goal-tool-result.v1` 生成 `goal-result-ref.v1`，核对 request/actor/父 Grant/Release/节点授权 hash、结果类型及有效期，向后续工具传递声明过的类型化结果；失败、过期、跨请求或类型不符均阻断。当前没有持久化 ArtifactRef，也不允许跨请求重用结果。工具只返回类型化载荷；服务端写入结果 lineage。任一运行时权限拒绝使 `execute_goals` 抛出安全终止错误，不返回其他目标载荷；一般失败只阻断其依赖，独立目标继续。此内部合同只经 fake 工具验证，**不是正式聊天接线或真实业务能力放行**。

以下原 P1 `ExecutionPlanV2`/持久化 ArtifactRef 构想保留为历史设计，不属于 P5 当前实现；当前实现只在同请求内传递类型化结果，不另建编排器或存储：

```text
input_artifact_bindings[]: {
  source_node_id, producing_goal_id, output_type,
  artifact_ref: {artifact_id, revision, artifact_hash},
  request_ref, actor_id, grant_hash, release_id, expires_at
}
```

当前编译器对一个请求只设置一次 `max_calls/max_elapsed_ms`；有效范围沿用既有 `AgentExecutionBudget`。`ExecutionNode.inputs` 仅有服务端核对的 Goal 查询文本，不承载自由文本结果路径。`PlanExecutor._run_scheduler` 负责同一个 DAG、并行、取消、超时和总预算；窄模式只增加节点授权及同请求依赖结果解析。10 个 Goal 不复制 10 份总预算。

当前内部 `goal-tool-result.v1` / `goal-execution-batch.v1` 封印 `node_id → goal_id → requirement_id`、请求/trace/actor/Release/Grant 及结果 hash；它们**尚未接入 Evidence**，不能把内部结果直接当作已验证事实、Citation 或最终交付。未知目的没有工具节点，仅保留未执行决定；无真实工具时不得声称业务执行成功。

## 4. Evidence / Analysis / Delivery 与终态

Evidence按 `goal_id + requirement_id` 计算覆盖、充分性和来源版本，保留 CitationItem 唯一映射。每 Goal 的内容是否可交付由 Analysis 以已核验证据决定；跨目标共享证据只有在两个 Goal 的 ScopeGrant 与要求均允许时才可使用。报告需求若依赖“查找→比较”，Execution 只产出受控数据结果；比较解释在 Analysis，报告制品在 Delivery。若当前 Delivery 只能消费一个 Verified Analysis，则须推出明确的新版本逐目标投影，不把 8 个目标平铺为一个“摘要”。

拟议安全终态：`completed | needs_clarification | unsupported | failed | blocked | denied`。整体状态由这些实例状态确定；独立目标缺参数、无能力或普通失败时，其余已授权目标可以继续，最终逐项显示具体的安全说明，依赖项 blocked。**任一权限拒绝使整个请求终止**，不输出其它目标的部分结果，也不泄露被拒资源存在性。知识问答证据不足仍按现行整体拒绝。任何未通过 Evidence/Analysis 的结果不得生成事实或引用。

### P6a：逐目标 Evidence 交接细化（2026-09-28，初始提案；实际收敛范围见下节）

P1 已批准上面的职责与失败语义，但不是允许把新结果强转为旧结果。代码核对确认：`EvidenceAssembler.ingest` 重验 `ExecutionResultBatch` v1；`AuthorizedScopeGrantV3.to_execution_ref()` 明确拒绝旧执行引用；`GoalExecutionBatchV1/V2` 尚未包含旧 Evidence 入站所需的完整来源/策略证明。`DeliveryPlanRequestV1/V2` 分别只绑定单个已核验 Analysis 输出。以下是下一小批次的具体合同，不据本段开启运行。

**扩展点与所有权**：在现有 `EvidenceAssembler` 增加显式版本的 Goal 入站方法，仍由既有 `CurrentOrchestrationRuntime` 调用；Evidence 内复用现有规范化、准入、去重、冲突、coverage、sufficiency 和 Citation 构建规则，不再调用检索或读取会话。既有 `ingest` 及其 v1/v2 消费方不改变含义、不自动接受新批次。

**拟议输入 `goal-evidence-ingress.v1`**（服务端内部，完整对象只在当前请求内传递）：

| 字段组 | 内容与来源 | 必须核对 |
| --- | --- | --- |
| 请求/运行身份 | 当前 request、trace、actor/workspace、runtime data-profile/版本、运行 Release、注册表/策略版本 | 取自现有授权/执行上下文，不从用户或模型建议取值 |
| 路由/编译引用 | 真实版本 RoutePlan ref/hash、编译 ref/hash、有序 Goal/requirement 映射 | 覆盖全部原需求，包括无执行节点的需求，不按 Goal type 去重 |
| 授权 | 原始 `AuthorizedScopeGrantV3` 与编译中精确 `GoalNodeScopeBindingV1` | 父 Grant、逐 Goal Grant、节点来源/实体/KB/文档/行列策略一致且有效；不签新 Grant，不构造旧 Grant 替身 |
| 结果 | 原 `GoalExecutionBatchV1` 或明确分派的 V2 及完整结果 hash | 节点→Goal→requirement、请求/actor/Grant/Release/输出类型逐项闭合 |
| 来源证明 | 请求绑定适配器提供的类型化当前来源绑定、KB snapshot/Release pins 与文档 lineage | 不能把 `source_versions` 字符串或其 hash 当完整证明；缺项明确拒绝，不填虚构 source/connector/时间戳 |
| 续接 | 原 V2 `continuation_refs` 及受控已验证原结果引用 | 旧结果身份不改写；当前回执与原结果 hash 闭合，当前新 Grant 仍有效，版本失效不重跑 |
| 证据要求 | 每 Goal 的正式 evidence requirements 与 subject/time 约束 | 一个语义 Goal 内的多对象仍为一个 Goal，按其正式 requirements 计算覆盖 |

输入有显式 schema_version 和 canonical content hash；集合上限复用当前 32 Goal、编译节点及现有载荷限制，不另创一套预算。父授权与公共版本信息只保存一次，子项使用封印引用，避免每个目标复制整份上下文。来源证明在原 `GoalToolBinding`/运行结果交接中补齐、经同一运行时核对；不能由 Evidence 再去读注册表或底层数据库。**这涉及 Execution→Evidence 合同变化，须批准后才能修改相关 DTO。**

**拟议输出 `goal-evidence-batch.v1`**：共享当前请求/运行引用与输入 hash；按原需求 ordinal 保留逐项 `goal_id`（未映射需求可为空）、`requirement_id`、执行状态/安全原因，以及可选的不可变 governed bundle ref、sufficiency ref、Evidence-owned Citation catalog ref。有事实候选的目标必须完成原准入/coverage/sufficiency 后才可携带可交付证据引用。只有目录或工具命中、`status=ok` 都不等于证据充分。未支持、缺项、失败、依赖受阻条目不含事实或伪造 bundle。

逐目标引用链必须由版本化类型强制绑定，而不是仅在外侧附一个 `goal_id`：bundle、sufficiency 及后续 Analysis 输入须能解析到同一 Goal/requirement、节点范围和原批次。现有严格 DTO 不能悄悄增加字段；实现先复用其内容值对象与纯算法，新增 Goal 版本的边界包装/校验，不把整套算法复制一遍。未识别该版本的消费者明确拒绝。

首版禁止跨 Goal 借用证据或跨 Goal 去重后丢失归属；各自范围均授权也不自动共享事实。同一来源如服务多个目标，分别验证目标条件和归属。Citation 仍只有 Evidence 建立的一个身份源，后续 Delivery 只能选择，不按数字重新编号来拼接多个答案。

**失败与预算**：任何授权、来源身份、版本、hash 或证据验证失败整体拒绝；普通工具失败只阻断依赖并保留其它目标执行状态。任一必需知识问答证据不足仍整体拒绝事实交付，不夹带部分回答。没有补证预算的目标不自动重检索；复用请求总截止时间、取消与现有分析预算，禁止每目标复制完整预算或新增隐式重试。日志仅记录阶段耗时、计数、安全原因和受控身份引用，不保存正文。

**批准范围与后续检查点**：本合同批准只放行 P6a Execution→Evidence 入站、身份/续接验真及现有证据治理复用；暂不开放最终答案。接着提交逐目标 Analysis 输入/输出与 Delivery 顺序/状态投影的具体版本合同，再实施正式聊天消费。它们应复用原 Analysis/Delivery 服务，但不能把未核验的工具状态拼成事实，也不能对 8～10 Goal 分别调用完整 AnswerService。报告仍在 Analysis 验真之后、Delivery 内生成。

**配置与回退**：P6a 属于既有多目标能力的接续，拟沿用 `FF_V2_MULTI_GOAL_EXECUTION_V1` 与既有入口开关，保持当前 `.env=false`，不加第三个总策略。首次真实接入时同批更新原开关注释、两个 YAML 镜像和开/关检查；关闭执行开关仍回到 P4 澄清/执行阻断，两开关都关闭恢复旧入口。任何旧消费者仍不得接新结果。P6a 无新公开 SSE 字段、无新数据库表；将来逐目标前端投影若需新版本，再同批更新规定的五处契约/解析和定向用例。

**定向通过条件**：8/10 个同类型异对象 Goal 保持身份与覆盖隔离；少一个结果/多一个节点/交换 Goal/跨请求/范围或 Release 不符均拒绝；单 Goal 多对象不拆目标；空证据不得被邻居补足；普通失败与依赖受阻仍被记录；权限拒绝不释放兄弟载荷；V2 续接保持旧 lineage 且不重跑；旧入口继续拒绝 Goal 批次；开关关闭保持旧路径。只用本地小样本和相邻 fake，不运行对比实验或全量回归。

### P6a 收敛实施：只增加文档候选入站，不升级旧公共合同

所有者要求按“旧接口不动、复用算法、只扩展新多目标路径”推进。当前只实施上面提案的**文档候选规范化子集**，未建立拟议完整 `goal-evidence-ingress.v1` / `goal-evidence-batch.v1`，不让提案中的包装类型无限扩散。

- `EvidenceAssembler.ingest`、`EvidenceIngressPort`、旧 `EvidenceCandidate/ProcessingResult/Bundle` 及所有 Analysis/Delivery 公共 DTO 保持原样。新增显式 `ingest_goal_documents(batch, *, compilation, grant, scopes, assessed_at)`，只接受原 `GoalExecutionBatchV1`、原编译、原 v3 Grant 与当前类型化 `GoalKnowledgeScopeV1`；不构造旧 ScopeGrantRef。
- 真实 Goal 知识适配器在现有 server-only `GoalToolBinding` 中加默认空元组 `knowledge_scopes`，返回已经绑定的来源证明。其它工具调用兼容原构造，不新增取源/检索调用；本批尚未把这个字段接入正式运行时 Evidence 阶段。
- 入站重验原 hash、全部 Goal Grant、节点结果集合/顺序、request/trace/actor/Release、预算、授权/快照期限与准确结果类型。对知识成功/空结果比对真实 snapshot ref_hash；对每片段验证 KB/文档范围及原 Release/content/index lineage。缺证明、权限拒绝、串目标、漏节点、时间或版本不符整体拒绝。
- 输出只有内部 `goal-document-processing.v1`：compilation_hash、batch_hash、带 goal/requirement/node/result_hash/source_scope_hash 的文档候选，以及互斥的 normalized/empty/non-candidate node IDs。所有非执行需求继续保留在原 compilation，不重新建任务图；候选不得直接传旧 Analysis、Citation 或前端。
- 内容映射提取为原 normalizers 中的 `document_support_contents`，旧 DocumentExcerptsNormalizer 和新入口共同使用；snapshot lineage 谓词从旧 pack 校验中提取为 `require_lineage_matches_snapshot`，两条入口共用。旧接口仍拒绝 Goal 批次，旧调用不经过新入口。
- 本批不是 Evidence 准入：尚不产生 GovernedEvidenceBundle、sufficiency 或 Citation，不宣称覆盖充分。文档 revision/content membership、完整来源/策略证明与准入沿用后续治理关卡；不能把 snapshot 匹配当成逐片段真实性证明。
- `GoalExecutionBatchV2` 的后续接入见下节；没有受审计取得的原结果证明仍明确拒绝，不丢弃 continuation_refs 降级。普通失败/空结果不借用另一目标的事实。

调用范围目前为内部定向验证，正式聊天仍保留 P6 未就绪阻断，现有双开关保持 false。没有新增运行开关、公共 SSE、数据库或全局状态；真正接线前须补齐准入/充分性、V2 续接及下游目标消费。本批不需要旧下游模块整体升级，也不代表 P6 已完成。

### P6a 第二批：原续接证明随当前请求交接（2026-09-28）

以上第一批的 V1 限制由本节局部替代，其余治理与正式交付限制不变。

- 现有 server-only `GoalExecutionOutcomeV1` 增加默认空的 `knowledge_scopes` 与默认 None 的 `continuation_checkpoint`。它们分别来自本次真实请求绑定、现有 store 已审计的执行读取；不会再检索、解密或持久化一份正文。原 `checkpoint_ref` 仍仅指后续轮次的密文引用，不冒充当前原证明。
- 终态仍删除同链密文，原证明只随当前内部 outcome 存活；现有有界、TTL 受控的请求幂等回执由 `release` 清理，不能输出到 Routing、SSE 或普通日志。幂等重试重新授权/读取当前来源后，返回本次新绑定 scopes，不返回过期 snapshot 对象。
- `ingest_goal_documents` 对 V2 另要求 `continuation_checkpoint`、原版本 `GoalToolExecutionContext`、`original_request_id` 与 `conversation_session_id`。上下文必须与当前 compilation/Grant 一致并重新验真；两个链身份须取自服务端 handoff 的 pending/previous pending，不能来自用户输入，也不能从 checkpoint 自我回填。
- `verify_continuation_receipts` 是现有续接服务中的纯校验函数。复用 `restore_completed_goals`，先在回执创建时重建并精确核对原 checkpoint/ref/结果，再在当前评估时复核授权和可复用性；没有工具调用、存储访问或第二个调度器。即使正文被改后重新计算 hash，仍须匹配原受审计结果，不会只验当前 hash 就放行。
- 当前文档入口只认已经类型化的当前知识快照版本；非知识目标的续接如缺专用当前来源证明，返回 `GOAL_EVIDENCE_CONTINUATION_SOURCE_UNSUPPORTED`，不能取回执自己的 source_versions 充当证据。旧 V1 不接受夹带续接证明。
- 内部文档候选增加可选 `continuation_ref`，保留原 request/result/Grant hash 与当前结果的联系；本轮新检索的候选为 None。失效回执没有候选；原证明已过期、会话/来源不符、漏证明、改正文或原引用整体拒绝。该字段不是 Citation，不能直接给 Analysis/前端。

旧 Evidence 公共输入/输出、Analysis、Delivery、SSE、数据库、开关均不变。本批补的是续接候选入站，不是完整 membership/策略准入、充分性或回答；旧正文仍不进入正式聊天。后续按原审核清单补齐治理和目标化下游，不扩充为另一套全栈引擎。

### P6a 第三批：限制保留与共享覆盖计数（2026-09-28）

已实现：新文档候选原样保留 `GoalToolResultV1.limitation_codes`，正常执行和 V2 续接一致，不传播给其它 Goal，限制变化参与 processing hash。缺少日期/来源受限不再在规范化时丢失。此字段仍属 server-only 待准入候选，不表示该候选已通过准入。

`coverage_from_admitted_ids` 从现有 Coverage 中提取纯计数和封印；旧 `calculate_requirement_coverage` 继续先核 requirement/evidence_kind/subject，再委托计数。五种状态的优先级、原因码与合法输入的 coverage_id 算法不变。计数入口拒绝重复 ID 和不闭合的 qualified/limited 分区，避免重复 ID 撑足最小条数。该函数**不是准入、语义匹配或充分性决策器**，不能把 raw candidate IDs 当 admitted IDs 输入就宣布 Goal 完成。新 Goal 准入消费者尚未接入。

### P6a 完整文档准入证明：待所有者审核的具体增量

**为什么需要审核**：当前 Goal result 只有来源版本 hash、范围 hash、载荷与限制；现有 Evidence 准入还要求可信运行/策略版本、数据分级、来源与时效证明。QueryEnvelope 的 RuntimeSnapshot 本身也没有完整 runtime data-profile ID 和 policy snapshot。不能在 Evidence 用常量填“已授权/新鲜/内部数据”，或调用 `AuthorizedScopeGrantV3.to_execution_ref()` 绕过实例权限。

**建议只增加一个服务端 `goal-document-admission-context.v1` 交接对象**，挂在现有 Goal Execution outcome；旧工具批次、旧 Evidence/Analysis/Delivery 公共 DTO 不改。对象带 schema_version、canonical hash，共享 request/trace/actor/workspace、compilation_hash、batch_hash、原 v3 Grant 引用，逐项引用 node/goal/requirement/result hash，不复制正文、父 Grant 或任务图。

| 字段 | 可信产生位置 | Evidence 校验/缺项结果 |
| --- | --- | --- |
| `runtime_ref` | 现有运行配置/授权提供器，经当前运行时绑定 | 复用 RuntimeRef 值对象，核 Release、data-profile 身份/版本、source binding、capability registry 和 policy snapshot；缺失拒绝，不从问题推断 |
| `policy_proof`（逐节点） | Execution 按当前 GoalNodeScopeBinding 及既有输出分类策略生成 | 复用 PolicyProof，保留原 v3 grant_version/hash 与精确实例来源/实体/行列策略；须与节点范围相等，不能用父 Grant 并集冒充；未测计数仍 None |
| `provenance`（逐来源/文档） | 实际适配器的声明版本、当前知识 scopes、实际检索时间和文档 lineage | 复用 SourceProvenance，source→KB→Release→index→doc 逐项闭合；不得为凑字段伪造 connector/version；续接保留原检索时间 |
| `freshness`、`temporal_scope`、限制 | 来源明确提供的时效/时间与原执行限制 | 复用 Freshness/TemporalScope；缺真实业务日期明确 unknown，不拿检索时间、上传时间或 Release 时间冒充；沿用现有时效策略，不新增宽松门槛 |
| `membership_receipt` | Execution 中现有 ExactKnowledgeBaseEvidenceMembershipVerifier 成功校验的结果 | 绑定验证器版本、结果 hash、已核 lineage 集合 hash、核验时刻；仅内部可信生产者可生成，不接受客户端“verified=true”或仅自洽 hash；失败整体终止 |
| `requirement_bindings` | 原 RoutePlan 的正式要求与实际观察关联 | 每个 Goal 的对象/时间/粒度和 required/must_cite 保留；不能将全部请求主题无条件贴给每条片段，未证实关联不得算覆盖 |

**消费与复用**：Evidence 先验输入/权限/来源封印，再由既有 provenance、freshness、admission 判定提取必要纯函数供新旧调用共享；不复制完整治理服务。新 Goal 内部治理结果引用原候选与既有决定值对象，先准入、去重/冲突，再调用共享覆盖计数，最后原充分性规则；不把新结果塞进旧 Bundle。普通失败保留逐目标状态，权限/来源验真失败整体终止；证据不足仍整体拒绝事实交付。多对象是同一 Goal 内多个要求，不强拆 Goal；8/10 Goal 按实例隔离。

**续接/生命周期**：原已审计 checkpoint 与当前 proof 必须双向绑定。旧 checkpoint 若无法证明原来源/检索时刻/时效，结果明确不可用于准入，不补写“原证明”、不隐式重跑。若后续实现确需保存原证明，使用同一加密存储的显式版本载荷、原总字节/TTL/审计/清理规则，不新增表或第二种记忆；任何旧版本不能静默解释成新版本。

本提案仅申请上述 Execution→Evidence 增量；不放行 Analysis/Delivery/SSE 变更或上线。继续使用现有两个 false 开关，接线时同步原配置注释与镜像；不新加总策略。批准后先实现此证明与准入小批次并做旧接口/8～10 要求隔离/过期/拒绝/续接定向验证，再提交下游具体合同。本次仅写明字段和失败语义，**尚未创建该 DTO 或准入实现**。

**2026-09-28 批准后的实现状态**：已创建仅服务端 `goal-document-admission-context.v1` 并随新 Goal Execution outcome 交接；真实知识检索完成原 membership 验证后，受限请求实例记录 lineage 集合与时间，运行时绑定正式结果 hash。Evidence 的新文档入口可核对该上下文和当前候选/Grant/来源/正式要求；同一准入门的 Goal-only 方法复用原 provenance、freshness、admission 判定，产生逐候选结果。旧公共接口不变。仍未接去重/冲突/覆盖/充分性，也未授权正式 Analysis/Delivery；`accepted_with_limitation` 不等于需求已覆盖。缺原 membership 证明的 V2 历史 checkpoint 不生成该对象，不把旧候选冒充已准入。上段“尚未创建”为提交审核时的历史状态，不代表当前实现。

**2026-09-28 第五批增量**：以上“仍未接去重/冲突/覆盖/充分性”是前一批的历史状态。现已增加仅 Evidence 内部的 `goal-document-governance.v1`：先重核请求/Grant/要求身份，再对已准入候选复用原语义键、冲突比较器和 Coverage 计数，逐 Goal 输出覆盖及整体 `sufficient/refused`。它不是旧 `GovernedEvidenceBundle` 或 Analysis 输入；主题观察和业务日期没有可信证明时仍为 missing/limited 并整体拒绝，未解除正式聊天阻断。旧 Evidence/Analysis/Delivery 公共合同、SSE 与配置均未改变。多对象逐证据关联、充分性业务语义及下游版本合同仍需单独审核。

**2026-09-28 第七批精确文档增量（所有者已批准）**：内部 `goal-document-admission-context.v1` 的逐项证明可选携带已有 `GoalDocumentBindingV1`。它只能由原文片段唯一匹配、已授权逐 Goal 文档绑定及执行时活跃 Release 文档身份复核产生；入站重新检查 Grant 的单文档范围及片段的 KB／Release／文档／修订 lineage。仅在 Goal 对象标签与原唯一匹配文档名 hash 完全一致且恰有一个对象 ID 时，将该 ID 记入 `observed_subject_refs`。公司、产品、一般主题、重复名称及 KB-only 查询均不借此获得主题关联。内部 `goal-document-admission-result.v1` 增加 `route_hash`，配合执行节点路由 hash，使入站、准入、治理使用同一 RoutePlan。对象身份不等于业务日期，`Freshness(status="unknown")` 和整体证据不足拒绝不变；旧公共 DTO/SSE、Analysis/Delivery 接口及开关均不改。旧 V2 checkpoint 缺原 membership 证明仍不得进入该路径。

### P6a 下一关：同一 Goal 多份精确文档的最小合同（分步实施中，整体门禁待审）

当前 `GoalDocumentMatchV1.binding`、逐 Goal 文档授权回执、节点 Grant 和 Evidence 入站均为单文档；治理又要求一条证据同时观察到该 Goal 的全部对象。只改 Coverage 无法让多文档通过授权和执行；把对象拆成多个 Goal 违反已批准的“独立完成条件才拆 Goal”。以下仅是待审合同，**不改变当前行为，也不授权实现或切流**。

- 路由保持一个 `goal_id` 及原有 `subjects[]` 顺序。仅当每个文档对象在本 Goal 已验证原文片段中有完整名称、在同一请求受授权活跃 Release 投影中唯一匹配，才产生按 `subject_id` 键控的文档身份集合；每项保留 KB／Release／document／revision／content hash 和名称 hash。一般主题、产品或公司名不能充当文档身份；重复名称、无匹配或版本依据不足保持目标局部澄清，不把已匹配文档当作整个 Goal 完成。对象数沿用 Goal 现有上限，不增加新的全局预算或模型匹配器。
- 授权先执行现有请求上界与逐 Goal ACL，再对每个 `(KB, document, Release)` 身份分别复核并收窄；同一 Goal 可有多个文档，但不能把 KB ID 列表与 document ID 列表的笛卡儿积当授权。节点来源绑定应明确每个 KB 的允许文档集合；任一权限拒绝整体终止，任一身份不唯一只澄清该 Goal，其他已就绪独立 Goal 按原规则处理。跨轮追问仍用当前 `request_id` 重新授权和核 Release，旧 Grant 不复用。
- Execution 仍调用已注册知识工具与同一 `PlanExecutor`；检索过滤先于召回/重排，逐候选 membership 与实际 KB／Release／document／revision lineage 核对。候选只能观察到与自身精确文档身份相符的对象，不能把整个 Goal 的对象列表复制给每条候选。Admission 保留逐候选的真实来源、策略、时效及原续接证明；旧 checkpoint 缺证明拒绝。
- Evidence 先沿用原准入、去重和冲突规则，再按 `subject_id` 汇集不同已准入证据：每个必需对象至少有其自身的合格证据且无相关冲突，才可能满足该 Goal；重复证据不能重复计数，跨 Goal 不能借用。`unknown` 业务时效仍为 limited，不因文档身份或对象集合齐全而变成 sufficient。证据不足维持整体事实交付拒绝；Citation 仍只引用已核验的真实来源。
- 仅新 Goal 内部版本化合同可变，旧 `GoalDocumentMatchV1`、旧 Evidence/Analysis/Delivery 公共 DTO 与 SSE 保持原样；沿用现有两个默认关闭的多目标开关，不增加第二执行器、检索器、缓存或额外总策略。所有者已指示分批实施，并明确优先打通完整名称请求；各批仍须定向核拒权/Release/多对象隔离，整体上线门禁未批准。该合同只覆盖**精确选定文档对象**；一般主题资料清单另需可信主题→证据生产者和独立审核，不能将本提案宣称为原三主题问题已解决。

**本轮“继续”的局部实现，不代表跨层合同已全量验收**：只在纯解析层增加 `GoalDocumentMatchV2` 和 `resolve_goal_document_subjects()`；每个对象必须有落在本 Goal 原文范围内、文本及 hash 均相符的完整文档名称片段，并在受授权活跃文档投影中唯一且可用。任一对象失败时不返回部分可执行绑定。它不签发 Grant；现有 V1 单文档函数、授权、执行、Evidence、聊天入口均不消费 V2 结果，多文档回答仍阻断。下一小步先解决逐文档授权与续接，之后才可接执行及逐对象治理。一般主题和业务时效仍未解决。

**第二小步：初始请求的逐文档授权（本轮继续指示下局部实施）**：新 opt-in `authorize_goal_document_subjects_v2()` 复用现有一次请求上界、逐 Goal ACL 与活跃 Release 快照；权限拒绝先于文档目录读取。成功时输出 `GoalDocumentAuthorizationDecisionV2`，含当前 `AuthorizedScopeGrantV3`、请求上界/知识快照 hash、按 Goal/subject 分别绑定的真实 `(KB, Release, document, revision, content_hash)`，以及覆盖 Grant 与配对清单的 `decision_hash`。逐 Goal Grant 的 KB/文档列是精确配对的投影，**不能单独作为文档授权矩阵**；后续执行必须消费并重验该服务端回执和当前来源，而不能只凭两列集合。任一对象缺身份时抛仅含候选 ID 的不可执行缺项，不复用旧 V4 单文档追问状态。旧 V1 授权/执行方法、SSE、开关和聊天入口均不变。V4 逐对象续接、执行过滤及 Evidence 仍未接入；本局部实现不授权真实回答或切流。

**第三小步：完整名称请求的内部 RoutePlan 证明（所有者决定先于缺项续接）**：现有 `compose_v3()` 可接收 V2 逐对象授权决定；RoutePlan 验真要求每个文档对象 ID/标签 hash 与其真实授权文档逐一对应，文档 Goal 集合等于签发回执，禁止 V2 决定混入 V4 续接或 pending。编译合同和服务端 handoff 可保留该 V2 类型，但正式聊天 `_plan_multi_goal_v2()` 尚不选择新模式，执行入口对其返回 `GOAL_MULTI_DOCUMENT_EXECUTION_NOT_READY`，且在任何工具绑定前终止。原因是当前知识工具和 Evidence 入站仍只验证 V1 单文档，不能让“路由验真成功”绕过执行/Evidence 边界。旧 V4 单文档状态保留原样；其每 Goal 一文档约束和最多 5 次澄清无法无损承载最多 16 个对象，逐对象追问另行版本化设计。下一批应先一起补齐工具逐配对过滤与 Evidence 逐候选证明，验证通过后才接正式入口；业务时效 unknown/整体拒绝仍不变。

**第四小步：仅工具绑定已闭合**：新 Goal 的请求内知识工具现可消费 V2 授权回执，以 `(KB, document)` 精确配对当前快照的 Release/修订/内容身份后生成逐 KB 检索来源；旧 V1 的单身份条件未放松。此步不执行 V2 请求，Evidence 尚不能消费多对象候选，故执行前保护和正式入口限制不变。不得把“工具可安全绑定”误记为多文档回答已跑通。

**第五小步：V2 候选入站与准入已局部闭合**：新增内部 `goal-document-admission-context.v2`，按已授权的 `(Goal, subject, KB, document)` 清单为每条候选记录恰好一个已验证对象和原 membership 收据；V1 单文档上下文不变。伪造候选的对象归属会在 Evidence 入站拒绝，原策略仍把业务日期未知判为带限制准入。V2 的逐对象 Coverage/充分性和下游交付尚未实现，因此执行前保护、正式入口限制和默认关闭开关继续有效。

**第六小步：V2 逐对象治理已局部闭合**：内部 `goal-document-governance.v2` 为原 Goal 的每个对象生成独立 Coverage，仍使用原已准入候选、去重、冲突及 Coverage 计数算法；任何对象缺失、仅有限制证据或有未解决冲突，原要求 ID 均 unresolved，整体 refused。形式要求中额外的 subject refs 同样逐项检查。合成的无任何 limitation 输入可验证纯治理的 `sufficient` 分支，但真实候选的业务日期仍 unknown／limited，不可据此交付事实。旧 V1 治理合同和公共 Evidence DTO 不变；正式 V2 执行保护、入口限制及默认关闭开关继续有效。

### P6b：逐目标 Analysis／Delivery 最小交接合同（2026-09-28，已获继续指示，局部实施）

**实际断点**：`goal-document-governance.v1/v2` 只有 Evidence 内部 ID、判定和逐对象覆盖，并非旧 `GovernedEvidenceBundle`。现有 `AnalysisHandoffRequestV2` 要求单份旧 Bundle、Sufficiency Decision、Routing Directive Decision 与旧授权引用；`DeliveryPlanRequestV2` 要求单份已核验 AnalysisOutput、Snapshot 和 Citation Catalog。不得将新结果强转为旧版本、让 Analysis 读取原始工具结果，或在聊天层拼接多个旧回答。

**建议的最小版本边界**（仅新 Goal 路径；不改旧公共 DTO）：

1. Evidence 产出 `goal-governed-evidence-batch.v1`：一个请求级 `request/trace/actor/workspace/runtime/Release/route/parent Grant` 封印引用；按原 `ordinal` 严格一项对应一个 `requirement_id`。已映射项保留 `goal_id`、实例 Grant/编译/batch hash、执行终态、安全原因；只有 Evidence 准入、去重、冲突、逐 subject Coverage 和充分性均通过时，才带 `goal-evidence-view.v1`（仅 retained 的已治理内容及其真实来源/版本、Evidence ID、Citation locator/catalog、governance hash）。未映射、缺项、失败、依赖阻断或证据不足项没有事实载荷。内容视图在请求内传递，不复制进路由 pending、日志或 SSE。每个 Evidence ID 只属于一个 Goal；同源跨 Goal 需各自准入，不能暗中共享。
2. Evidence→Analysis 使用 `goal-analysis-request.v1`：引用上述完整封印 batch，按相同顺序携带每 Goal 的 `goal_id/requirement_id`、原 Goal 的 `standalone_query/output_intent/subjects/constraints`、经 Routing 验真的分析指令引用、对应 Evidence view/hash、单次请求共享的剩余 Analysis 预算和限制。Analysis 只可从本 Goal 的已准入 Evidence ID 生成候选 Claim，并复用现有语义候选与 Claim→Evidence 核验规则；输出 `goal-analysis-batch.v1` 的逐目标 `verified | not_ready | refused | failed | blocked | unsupported | needs_clarification` 状态、已核验 Claim/Calculation/Limitations 引用及各自 Evidence ID。任何未核验 Claim、跨 Goal Evidence ID 或无相符指令均不得进入可交付项；不为每个 Goal 重开完整请求预算或调用完整 `AnswerService`。
3. Analysis→Delivery 使用 `goal-delivery-request.v1`：原有请求身份/route hash、原序号及依赖边、逐目标 Analysis 封印结果和 Evidence-owned Citation catalog。Delivery 输出 `goal-delivery-projection.v1`，仅按 `ordinal` 选择已验证内容，给每个目标保留状态/安全说明和已批准 Citation ID；一个 Goal 的多个对象按 `subject_id` 顺序呈现，不拆成多个 Goal。首版可以由 Delivery 将结构化投影确定性地映射到既有聊天 `AnswerDelta/Citations/Done` 事件，不新增 SSE 字段、前端解释器或第二条编排链；若现有事件不能保留 Citation 身份和阅读顺序，则继续阻断而不是丢字段。报告只在已有报告能力验证其 Analysis 输入类型后于 Delivery 产生，不能把工具结果当报告正文。

**整体判定**：权限、授权引用、来源/Release、hash 或 Citation 闭包失败立即整体终止且不暴露兄弟目标；任一必需知识问答证据不足时，首版整体拒绝事实回答，但仍可给无事实的逐目标安全状态；普通工具失败仅使该目标及依赖项失败/阻断，独立已核验目标可交付。`unknown` 业务时效仍使现有真实文档候选 limited／治理 refused，不能为打通 P6b 而改为 sufficient。新版本消费者严格拒绝未知版本；关闭现有两个多目标开关回到旧路径，当前 `.env=false` 不变。

**拟分步实施与门禁**：先闭合 Evidence 受治理内容/Citation 视图及 8/10 同类型异对象隔离，再接共享核验逻辑的 Goal Analysis，再接确定性 Goal Delivery，最后在既有聊天入口替换明确的 `MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY` 阻断。每一步用受影响模块 fake/定向小样本验证跨请求、跨 Goal、Release、引用和拒绝路径；不开默认流量、不做 A/B 或全量回归。所有者已以“继续”允许按本合同分批实施；这不放行 P6b/P6 阶段门禁或默认流量。

**P6b 第一步局部实施（所有者“继续”后，仍非运行接线）**：仅在新 Goal Evidence 入口新增请求内 `goal-document-evidence-view.v1`；输入为原 processing/admission/context/route/governance 与当前 v3 Grant，重新核对治理结果、Grant 有效期、请求/Release/hash，且仅在整体充分时发布保留的完整准入文档内容、逐 Goal/requirement/subject 归属及 Evidence-owned Citation locator。文档 Citation 的 ID/定位算法由原 Evidence citation builder 提取为一个共享函数；旧 Bundle、CitationCatalog、Analysis、Delivery、SSE 类型不变。真实来源时效 unknown 与合成 `accepted` 状态不一致时明确拒绝；只有带明确来源时效并通过原准入规则的定向夹具可建立视图。它尚非上述完整 `goal-governed-evidence-batch.v1`，也不授权 Analysis 或正式聊天消费；下一步仍需封闭逐需求状态批次及 Analysis 交接。

**P6b 第二步局部实施（仅逐需求安全状态，不含事实正文）**：新增内部 `goal-evidence-status-batch.v1`，由原 RoutePlan、编译决定、执行批次、当前 v3 Grant、可选的真实 Admission/Governance/第一步视图纯投影；按原 1～32 序号保留每个 requirement，不按 Goal 类型合并。每项只有 Goal/requirement、编译状态、`ready | covered_not_ready | not_ready | insufficient | needs_clarification | unsupported | failed | blocked`、固定安全原因、原结果 hash，以及仅在已复核视图存在时的 Evidence/Citation ID；不含工具正文。权限拒绝抛整体错误；必需知识证据不足令整体 `refused`，其它未就绪状态令整体 `not_ready`，只有全部 `ready` 才能声称证据交接就绪。V2 续接若携带事实治理但未交原 checkpoint 证明则拒绝，不将 V2 投影为 V1；只读状态不等于答案。P5 的 10 Goal fake 执行没有正式 Evidence requirement，故此批正确投影为 `unsupported` 而非“已核验”。这一步仍未接 Analysis、Delivery、聊天或默认流量。

**P6b 第三步局部实施（逐目标 Analysis 输入，不含 Claim）**：现有 Routing `AnalysisDirectiveService` 增加仅针对 RoutePlanV3 `knowledge.question_answer`、`answer/list/summary` 的逐 requirement 指令构建：`resolved_query` 必须是原 Goal 的 `standalone_query`，`goal_refs` 只能指向该 Goal，指令身份绑定原 RoutePlan hash、requirement、对象与约束；旧整份 RoutePlan 的 `build()` 不变。内部 `goal-analysis-request.v1` 封印完整 `goal-evidence-status-batch.v1`、`goal-document-evidence-view.v1`、按原顺序的 Goal/Directive/Decision、当前 Grant/Release/Route 引用和单次请求的一个 `AnalysisBudget`；仅整体 `ready`、Grant 仍有效且每项 Evidence/Citation ID 与视图逐项闭合时可构建。文档视图保留来源 `freshness/temporal_scope` 供后续 Claim 核验，未知时效仍不可进入。它只是受治理输入，尚未执行预算计费、产生 Claim/答案；已有单 Bundle `AnalysisInputV1`、Claim verifier、Delivery、聊天/SSE 未改。普通失败的独立目标部分可交付仍待后续逐目标核验与 Delivery 实现，不因这个输入存在而提前宣称可交付。

**P6b 第四步局部实施（复用精确原文 Claim 核验）**：从现有 `ClaimVerifierV2` 的 `exact_excerpt` 分支抽出同一 `exact_document_excerpt_supported` 规则，旧单 Bundle 路径和新 Goal 路径共同校验 Claim 文本、subject/entity、时间范围与 `data_as_of`；附件和 Public Web 分支不变。`verify_goal_exact_excerpt_claim` 只读取一个已封印 `goal-analysis-request.v1`，只允许该 requirement/Goal 的 Evidence ID，并返回现有 `VerifiedClaimV2` 或 `ClaimRejectionV2`；其 `EvidenceReferenceV2.evidence_hash` 为对应 Goal Evidence item 的 canonical hash。跨目标/未知 ID、Scope 不符或非 `exact_excerpt` 均拒绝。这一步没有候选生成、没有模型调用，也没有生成 `goal-analysis-batch.v1`；语义改写 Claim 仍须下一批把现有知识候选与语义核验器改为消费受治理的共享文档视图，不能把新输入强转成旧 Bundle。

**P6b 第五步局部实施（共享知识候选与批量语义核验）**：现有 `KnowledgeQuestionAnswerStrategy` 和 `KnowledgeSemanticEntailmentVerifier` 将旧 `GovernedEvidenceItem` 与新 Goal Evidence item 投影为同一个内部只读知识文档视图，继续共用原提示词、JSON 严格解析、数字/Scope/Citation closure、输入输出 token、时限和批量语义判定。新 `propose_goal` 只选择一个 requirement/Goal 的文档，并要求调用方显式交付不超过请求 AnalysisBudget 上界的剩余预算切片；`goal-analysis-request` hash、requirement、已验真指令和该预算切片共同派生独立 Analysis input identity，模型返回未知 Evidence ID 时输出 unsupported。新 `verify_goal_many` 用相同预算切片复核 Candidate Set 的 input ref/hash，再使用与旧 Bundle 相同的一次批量 `knowledge_verify` 调用；换请求 hash、预算扩大、跨 Scope Evidence、数字或返回集合不闭合均拒绝。逐 Goal Routing 指令也复用已有 document-inventory facet 判定。当前仅以本地 fake completion 验证，未调用真实模型；跨 Goal 的实际预算扣减尚由下一步 Analysis batch 负责，语义 decision 尚未封装成 `goal-analysis-batch.v1`，未进入 Delivery 或聊天。

**P6b 第六步局部实施（逐目标已核验 Analysis Batch）**：新增内部 `goal-analysis-batch.v1` 与同层 `analyze_goal_documents`，在任何候选或模型调用前把一次请求的 `AnalysisBudget` 确定性拆成互不重叠的逐 Goal 切片；总 Claim、比较单元、输出 token 和时限均不得超过原上界，不足以给每个 Goal 最小切片时整批输出明确失败。每个 Goal 的 exact 与 semantic Candidate Set 先经过同一个请求／requirement／指令／预算／Evidence 绑定门禁，再分别复用现有精确摘录核验和一次批量语义核验，最终只把现有 `VerifiedClaimV2`、`ClaimRejectionV2` 及 Evidence/Citation ID 封装进逐项结果。lineage 或 Scope 不一致整体拒绝；候选／核验失败保持逐项 `refused | failed`，批次可表示 `verified | partial | refused | failed`。旧 Bundle Analysis API、Delivery、聊天、SSE 和配置不变；当前只有本地 fake/合同验证，未调用真实模型，也未证明多个真实 Goal 的质量或性能。下一步只做确定性 Goal Delivery 投影，仍不得让聊天直接消费 Analysis batch。

**P6b 第七步局部实施（确定性 Goal Delivery 投影）**：新增内部 `goal-delivery-request.v1`／`goal-delivery-projection.v1`；Analysis batch 先封存原 Goal 的 ordinal、standalone query、output intent、subject 顺序及依赖边，Delivery handoff 再核对原 Analysis request、当前完整 v3 Grant、Release、Evidence/Citation 成对关系和有效期。投影只复制已核验 Claim 文本，并把其 Evidence ID 映射为 Evidence-owned Citation ID；按原 subject 顺序稳定排列，不读取原始工具结果或文档正文。Analysis 失败会阻断依赖目标；任一必需知识目标 refused 时，首版整体 `refused`，其它已核验目标变为无事实的 `withheld`，整个投影不携带 Claim/Citation。普通独立失败可形成 `partial`。旧 DeliveryPlan、SSE、前端和聊天不变；当前仅 fake/合同验证，下一步才可在既有聊天编排器内接入此投影并保持默认关闭。

**P6b 第八步局部实施（正式聊天接线，默认关闭）**：现有 `run_chat_stream` 的多目标分支在 V1 文档执行结果后依次调用既有 Evidence 准入／治理、Goal Analysis 和确定性 Goal Delivery；仅 `ready | partial` 投影可映射旧 Start/Context/Route/Retrieval/AnswerDelta/Citations/Done，文本中的来源序号与原 Citation ID 目录顺序一致。缺少可核验证明、权限/lineage/时效失败及未支持的 V2 续接不得回退旧答案或释放工具正文。真实文档业务日期目前未知，所以正式环境仍在 Evidence 阶段返回证据不足；已知日期的正向流转仅由合成 fixture 验证。没有新增公共 SSE 字段或切换默认开关；普通独立失败的部分交付入口及 V2 多文档仍未闭合。

**P6b 第九步局部实施（安全终态逐项说明）**：在没有可交付事实时，正式聊天只把已封印 `goal-evidence-status-batch.v1` 的 ordinal、结果类别和固定安全原因渲染为原 AnswerDelta；成功检索但缺 Evidence 证明仍是 `not_ready`，普通失败及依赖阻断各自列出，权限/lineage 错误整体终止。无正文、Claim、Citation 或新 SSE 字段。事实性部分交付仍被 V1 整批充分／ready 合同挡住，需另审显式版本合同；本步不把兄弟 Goal 的成功结果伪装为整批就绪。

**待审 P6b 事实性部分交付 V2（尚无运行代码）**：`goal-document-evidence-view.v2` 保留原请求/Route/Grant/Release/治理 hash 和 Evidence/Citation 项，增加 `eligible_goal_ids`；Evidence 重新核对每个 eligible Goal 的成功执行、独立覆盖充分、完整准入、无冲突及原始来源证明，视图不得包含失败 Goal 的候选。任何成功/空结果 Goal 的必需证据不足仍整体拒绝，而普通执行失败/依赖阻断只保留无事实状态。`goal-analysis-request.v2` 携带原整批状态、完整有序 Goal 身份、只针对 ready Goal 的 `ready_entries` 和不含正文/引用的 `terminal_goals`，预算只分给 ready 项；首版拒绝未映射、待澄清、V2 续接以及依赖未核清的部分事实。Analysis Batch V1 仍输出所有原 ordinal，失败项不带 Claim；经新 builder 核对 V2 request hash 和 Citation 子集后复用 Delivery Request/Projection V1。V1 输入含义和旧公开接口不变。此提案跨 Evidence／Analysis 合同，须所有者审核后才可实现。

**2026-09-29 批准后的 Evidence V2 局部实施：** 所有者“继续”仅放行上述受限合同，不代表正式流量切换。已增加内部 `GoalDocumentEvidenceViewV2`，继承 V1 的请求、Grant、Release、Route、治理封印和 Citation 身份，额外封印有序 `eligible_goal_ids`。原 `EvidenceAssembler` 在 V1 执行批次与准入上下文下重核 processing/Grant/scopes，要求全部 Goal 已映射、知识问答且互不依赖；批次恰有普通失败和成功，成功集合与 eligible 集合逐项相等。成功 Goal 的必需要求均须被原治理覆盖，失败 Goal 不得有已准入证据；原 V1 整批充分 builder 不放宽。`build_goal_evidence_status_batch` 对 V2 视图重新构建并核对闭包，可表达 `failed + ready → not_ready`，但 Analysis V1 仍拒绝它。V2 Analysis 输入和 Delivery／聊天事实性部分交付未实施；未知业务时效仍不放行，V2 续接与多文档上下文不适用。

**2026-09-29 Analysis/Delivery V2 内部交接：** 已增加 `goal-analysis-request.v2`，其 `status_batch` 保留全部原序号，`evidence_view` 必须是封印的 V2，`ready_entries` 与 `terminal_goals` 分别对应全部 `ready` 与普通 `failed` 状态；任何未映射、依赖或其它状态仍不可构建。仅 ready 项复用原知识候选、精确/语义 Claim 核验与请求预算切片；失败项在原 `goal-analysis-batch.v1` 中保留 ordinal 和固定安全原因，`allocated_budget/candidate_set_hash/Claims/Evidence/Citation` 均为空。新增 `build_goal_delivery_request_v2` 逐项核对原身份、失败项无事实与 Analysis request hash，复用原 `goal-delivery-request.v1`／投影器；`partial` 投影只展示已核验 Goal 的 Evidence-owned Citation。原 V1 builders、公开 SSE 和正式聊天分支均未切换。此为本地合成时效与 fake completion 定向验证，不证明当前真实来源业务时效可交付；V2 续接、多文档与其它未支持目的仍不放行。

**2026-09-29 正式聊天受限接线：** 上段“正式聊天分支未切换”为前一批历史状态。现原 `run_chat_stream` 在已封印 V1 执行批次及准入上下文下，先复用原 Evidence 准入/治理；整批充分仍用 V1 分析交付，普通失败与其余目标 `covered_not_ready` 且均为无依赖已映射知识 Goal 时，才建立 V2 视图并逐层验真至原 Delivery 投影。只有 `ready | partial` 投影进入旧 AnswerDelta/Citations；失败 Goal 不带事实与 Citation。未知业务时效或任一成功 Goal 证据不足仍返回原 Evidence 安全拒绝；权限/lineage 错误整体终止。不新增公开事件字段、默认开关或生产流量，未做在线真实模型验收。

**2026-09-29 完整多文档请求接线更新：** 上述历史“V2 多文档仍阻断”仅适用于之前批次。现对显式选中至少两份文档、且同一知识 Goal 声明至少两个原文对象的初始请求，原路由服务选择现有 V2 逐对象授权；本地名称/跨度/hash 必须与受授权活跃 Release 文档身份一一精确匹配。任一对象缺身份只返回不可执行的 `PER_GOAL_DOCUMENT_SUBJECTS_UNRESOLVED`，不冒用旧 V4 逐 Goal 单文档澄清。未显式选文档的多主题不凭模型对象标签升级为文档身份。既有编译器/执行器与知识工具逐 `(KB, document, Release)` 配对过滤后，V2 准入上下文进入原 Evidence 逐对象 Coverage 和原聊天 Analysis/Delivery；真实业务时效 `unknown` 仍拒绝事实交付。两个运行开关仍为 `false`，旧公共接口、SSE 和 Citation 身份未变；无真实流量或时延验收。

**P6a 已批准分步实施：同 Goal 多文档缺项续接。** 旧 `pending-route-state.v4` 每个知识 Goal 恰有一份已确认文档，且 `max_attempts≤5`；当前 `MultiGoalDocumentSubjectsUnresolved` 只有候选 ID，没有可持久化的逐对象授权上界或已确认身份。不得把 V2 缺项塞进 V4，也不得从请求级文档 ID 并集补出缺失对象。采用仅内部 `pending-route-state.v5`：沿用 V3 的 actor/session、TTL、令牌、CAS、原请求资源上界与版本检查，但按 `(goal_id, subject_id)` 记录已确认身份的域分隔 KB/document/Release/revision hash、content/name hash，以及一个待问对象 ID；无标题、正文或明文旧 Grant。初始状态须由同次完整 ACL 与活跃 Release 快照产生非执行上界证明，权限拒绝先于目录读取；每次追问重新签当前 request_id 的 Grant，在原上界内重核全部已确认对象、当前 Release 和锁定对象的精确名称。任一权限/版本变化整体终止，歧义或缺项不推进；成功回复经 CAS 更换令牌，全部对象确认后才构建可验真的 RoutePlan/实例 Grant。旧 V1～V4、旧 SSE、旧配置与默认关闭开关不变。

该续接还需要版本化的**回复来源**：若用户补充的完整名称不同于原对象标签，RoutePlan 当前“subject.display_label 等于原理解候选标签”的验真会拒绝。V5 应在受审计加密原上下文中保留原 `subject_id`/原文跨度，并将当前回复的范围/hash 与经当前授权唯一匹配的文档名绑定；最终 RoutePlan 验真须区分原文对象与已验证回复对象，不能改写旧 `RoutePlanV3` 的来源规则或重跑模型。V5 可单对象逐轮问询，单链最多 16 次且仍受原 TTL/Grant 最早到期时间约束；超过限制要求重新完整提问，不截断对象。

**2026-09-29 获批后的内部第一步：** 新增精确 `pending-route-state.v5` 与 `PendingDocumentSubjectStateV1`，每个原文对象按 Goal/Requirement/Candidate/subject ID 和 ordinal 绑定可选的既有域分隔身份摘要；状态要求顺序连续、对象与知识 Goal 对齐、单 Goal 已确认文档不重复，提问目标恰为首个未确认对象。V5 最多 16 次尝试，未确认对象数不得超过剩余追问轮数；沿用旧状态 TTL、不可执行上界封印与加密原上下文。原 SQLite 表按 schema version 精确读回；V5 必须与原上下文同事务加密写入，密文封印时核对原候选的对象 ID/顺序；旧 V4 续接不消费 V5，跨 V4/V5 状态迁移拒绝。**本步未生成当前 ACL/Release 授权证明、未打开初始状态、未处理回复/CAS 或 RoutePlan/聊天接线**；`PER_GOAL_DOCUMENT_SUBJECTS_UNRESOLVED` 仍不可执行，旧 V1～V4 和默认流量不变。

**2026-09-29 内部第二步：** 现有 `AuthorizedScopeService` 新增显式逐对象缺项证明入口，仍先对完整请求上界和各 Goal 做同一快照的 ACL 判定，再读取受限活跃 Release；任一权限拒绝返回 denied，目录不读取。复用原完整名称、原文跨度、唯一性和实时可用性匹配谓词，逐对象保留匹配结果；已匹配对象还须落在本 Goal 局部 KB/document/source 权限及活跃 Release 内，否则整体拒绝。缺项时仅抛 `goal-document-subject-clarification-proof.v1`：请求/actor/session、旧非执行上界 ref 与封印、快照 hash、未完成 Goal 和每个原文对象的可选身份摘要；不含标题、正文或实例 Grant。完整无缺项仍返回原 V2 决定。`RouteClarificationService.open_document_subjects_v5()` 只接受这个内部证明，固定首个未确认对象，将 V5 状态与原请求上下文同事务加密写入；未生成回复来源证明，也未处理令牌追问、CAS、最终 RoutePlan 或聊天入口。旧 V4、SSE、配置和默认流量不变。

**2026-09-29 内部第三步：** `resume_document_subjects_v5_with_token()` 精确读取 V5，令牌、actor/session、运行身份和有效期核验通过后才由既有受审计加密存储恢复原上下文。`preflight_document_subjects_v5_from_store()` 在当前 ACL／活跃 Release 下重新核验原资源上界、原 Goal 依赖以及每个已确认对象的局部来源和文档 revision/content/name 身份，仅返回非执行的来源证明；不核对本轮回复、不签当前 Grant、不推进 CAS。旧 V4 调用与 schema 不变。业务时效仅接受与当前 revision 和活跃 Release 明确绑定的生效日期，缺日期继续拒绝事实回答；上传、检索、文件名日期均不可冒充。

**2026-09-29 内部第四步：** 先复核原请求来源，再以当前 request_id 重走同一 ACL／活跃 Release 并检查原授权上界；仅验证 V5 状态锁定的首个未确认 subject 的当前回复。`GoalDocumentSubjectReplyPreflightV1` 保留 pending hash、当前 request_id／QueryEnvelope hash、目标 Goal/subject、回复文本 hash、唯一匹配的文档身份和当前非执行上界；同 Goal 重复使用已确认文档被拒绝。无匹配仅表示仍需澄清。该内部预检尚未签逐实例执行 Grant，不持久化回复来源、不 CAS、不生成 RoutePlan；正式聊天仍不得消费它执行。

**2026-09-29 内部第五步：** 在仍有下一缺项的情况下，V5 可用既有 PendingStore CAS 原子推进一次已唯一匹配的回复：目标 subject 只保存域分隔文档身份摘要、当前回复 request_id／完整 QueryEnvelope hash／回复文本 hash，原文继续留在同一受审计加密上下文；状态继承原授权上界与有效期，记录前态 ID、轮次和新令牌，并指向下一缺项。缺失／歧义或最后一项尚无最终 RoutePlan 时不写状态；旧令牌无法读取新状态。V5 校验回复来源数与成功轮次、请求链顺序，不保存回复正文。最后一项仍须在同一当前请求中签逐实例 Grant、构造并验证版本化 RoutePlan 后才可关闭状态与交 Execution；本步不解锁正式聊天。

**2026-09-29 内部第六步：最终授权已实现，RoutePlan 尚待审核。** 最后一项必须是唯一缺项且无其它待补条件；先重核原来源，再在当前 request_id 的 ACL／活跃 Release 下重新核验全部 subject 的 KB、文档、revision、content/name hash，复用现有 V2 逐对象逻辑签 `AuthorizedScopeGrantV3`。内部 `GoalDocumentSubjectFinalAuthorizationV1` 同时带当前请求封印、PendingState hash、逐对象授权回执及本次快照临时提供的已验证文档名称；名称仅用于随后构造与验证 RoutePlan，不写入 PendingState，旧 Grant 不复用。任一已确认文档变更拒绝；非最后一项不签实例 Grant。此对象本身不是 RoutePlan/Execution 许可，正式聊天仍不消费。

**2026-09-29 所有者批准并完成内部 V5 交接：** `route-plan.v5` 沿用 V4 原语义／当前请求 continuation context，并按原 Goal/subject 顺序封印 `document_subject_source_hash`。哈希输入仅含原 subject/跨度/标签 hash、历轮受审计回复的 request/envelope/query hash、当前回复 hash、V2 当前授权决定 hash、已验证文档名称 hash，以及原上下文与 PendingState hash；不含文档正文。验真同时读取原加密语义、V5 PendingState、当前 QueryEnvelope 与最终授权，逐对象核对显示名与活跃 Release 的授权名称；原问题片段不改写。内部 `multi-goal-route-handoff.v2` 携带最终授权证明，在原编译器/执行器前重新验 V5；最后一轮先完成当前实例 Grant、RoutePlan 与 handoff，再关闭 PendingState，失败保持安全拒绝。旧 V3/V4 验真、公开 SSE、两个默认关闭开关与流量不变。此定向测试只证明合同和聊天入口接线，不代表真实模型/文档业务时效已过门禁。

## 5. 澄清、版本与兼容

**2026-09-28 通用缺项接线更新：** 在同一 `FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1` 下，非文档身份缺项可从正式 RoutePlan 入口生成现有澄清事件。复用 `PendingRouteStateV2`，不新增公开 SSE 字段、状态表或第二个路由器。原加密侧表新增内部载荷 `goal-slot-routing-context.v1`，只保存不可变原语义、当前逐目标确定性解析快照和逐目标授权上界。打开状态与密文同事务，续接先验当前令牌／actor／session／版本，再受审计读回；每次只处理顺序最前的待澄清 Goal，使用现有确定性解析器，不重新调用理解模型。当前请求重新授权并与原逐目标上界求交，验证 RoutePlan 后才 CAS 更新状态与密文；完成、过期或重新提问时清理密文。已唯一绑定的多库文档每轮重新走现有 ACL／Release 文档授权，不能复用旧 Grant。

确定性 `time_scope/business_identifier/comparison_basis` 引用投影为 Goal 约束并由验真器逐项比对；模型条件文本不直接成为执行参数。补充时间同时消除 `time_range/time_scope` 两个同义缺项，不能遗留标记造成重复追问。补充内容仅更新当前 Goal，原需求片段、顺序、依赖和其他目标不变；时间与业务编号采用解析后的规范值进入补充查询。版本权威依据缺失时保留 `version_basis`，不以上传时间或用户一句“最新”补造已核验版本。

正式多目标 Execution 尚未接通：完整 v3/v4 计划继续明确阻断。2026-09-28 后续修复已接通文档身份与其它缺项的混合续接：只有最后一个文档身份经当前授权确认后，才以带原范围封印和完整已确认身份摘要的内部 `goal-slot-routing-context.v2` 转入 V2 普通缺项澄清；之后每轮继续逐一核对当前 ACL、Release、文档版本与内容摘要。并未把旧 Grant 强转为当前 Grant。现有总澄清次数上限保持不变；不依赖 A/B 或 Gold 门禁。

### 2026-09-28 已批准的执行续接内部合同

- `goal-continuation-checkpoint.v1` 归 Execution 所有，保留稳定链 ID、actor/session、控制面摘要、原始 `goal-tool-result.v1`、原节点范围和 Goal 语义摘要；语义摘要包括条件、对象、证据要求、输出目的与依赖，不只比较查询字符串。只保存已完成 `ok/empty` 结果，不把工具成功当成答案已核验。
- `capture_completed_goals` 校验当前 batch/编译/Grant/pending 后生成记录；下一轮 `restore_completed_goals` 必须使用当前重新签发的完整实例 Grant 和受授权来源提供的**当前**版本值。当前节点范围首版要求精确相等；收窄后的旧载荷无法证明逐行仍合法时，不复用，不自动重跑。
- 复用时生成当前请求的独立回执，`goal-execution-batch.v2.continuation_refs` 显式绑定旧 request/result/Grant hash、checkpoint hash 和新回执 hash。旧结果本身原样保留；无续接仍返回旧 batch v1。当前类型化依赖引用指向新回执，原 lineage 可由 batch v2 回溯。旧 v1 消费方不可无视 v2，Evidence 接入仍待完成。
- 同一 `PlanExecutor._run_scheduler` 接收经复核的完成节点，调用预算仅计本轮实际工具调用。来源/语义/范围或有效期失效的完成节点生成明确失败，不重跑；依赖随之 blocked，独立目标照常调度。actor/session/控制面不符、权限拒绝或取消均拒绝复用。
- Alembic `20260928_0052` 新增加密记录与无载荷审计两表。AES-GCM 复用现有独立续接密钥，AAD 使用独立版本和完整元数据；**同链所有已保留密文与原路由上下文合计**不超过 2 MiB。写入要求当前 pending revision 仍 open，读取先核当前 Grant，再解密验真且审计提交成功后才返回。终态删除同链记录，正常 supersede 保留；过期清理由现有工作器执行，关闭开关也继续清理，不删除审计。
- 这是 server-only 内部合同，无新 SSE/前端字段、无新策略/开关。现有 `FF_V2_MULTI_GOAL_EXECUTION_V1` 控制执行，store 默认关闭。Routing 不读取结果正文；正式聊天的 checkpoint 引用传递、当前来源版本提供器及逐 Goal Evidence/Analysis/Delivery 还未接入，不能宣称在线不重跑已完成目标已经可用。

`PendingRouteStateV2` 在现有持久化/令牌/TTL/actor-session 机制上增加逐 `requirement_id/goal_id` 缺项和已完成结果的安全引用；每次续接生成新 QueryEnvelope/RoutePlan revision，重新授权并校验 Release/版本，不修改旧快照。旧 v1 PendingState 仍由旧处理器读取；新处理器不得把旧目标类型数组解释为多个实例。

新合同需显式 `schema_version`、content hash、注册表版本、QueryEnvelope/RoutePlan/Grant/ExecutionPlan/Batch 逐级 lineage；受限 Replay 原文只能在审计读取。现有 `route-plan.v2` / `authorized-scope-grant.v2` 的历史 AnalysisOutput 精确授权组合须被显式支持或拒绝，不能用 v1 投影悄悄覆盖。v1/v2 严格 DTO 保持原样，`packages/shared-types/` 与后端若公开新投影须同版本更新。关闭开关不新建 v3；已创建 v3 要由同版本处理器完成或明确安全终止，不悄悄降级到单 target。实际入口开关是 `FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1`，内部执行模式开关是 `FF_V2_MULTI_GOAL_EXECUTION_V1`；两者当前根 `.env` 均为 `false`。执行开关还要求入口开关与既有能力解析开关同时打开，否则配置拒绝启动。执行开关关闭时 `execute_goals` 拒绝新模式，既有 V1/V2 执行方法及日志不变；修改后须重启 API。即便满足依赖并开启执行开关，正式聊天仍在 P4/P5 交界返回 `MULTI_GOAL_EXECUTION_NOT_ENABLED`，不会自动切流。

## 6. DTO 示例（语义示意，非可执行请求）

```json
{
  "structure": "one_goal_many_subjects",
  "goals": [{"goal_id": "goal:r1", "goal_type": "knowledge.question_answer", "output_intent": "list", "subjects": ["聚丙烯", "碳纤维", "差旅制度"], "depends_on_goal_ids": []}],
  "unmapped_requirements": []
}
```

```json
{
  "structure": "independent_goals",
  "goals": [
    {"goal_id": "goal:r1", "goal_type": "business.order.lookup", "output_intent": "answer", "depends_on_goal_ids": []},
    {"goal_id": "goal:r2", "goal_type": "knowledge.question_answer", "output_intent": "summary", "depends_on_goal_ids": []}
  ],
  "unmapped_requirements": [{"requirement_id": "req:3", "safe_reason_code": "CAPABILITY_NOT_AVAILABLE", "requested_output": "product_list_export"}]
}
```

第三个目的在示例中被保留但**未执行**；不是对产品导出 Goal/能力已存在的声称。查找最新制度→旧版比较→报告的候选语义依赖为 `g2→g1`、`g3→g2`；版本依据字段不足时澄清，不擅自用上传时间代替生效时间。只有版本字段/权威来源和报告能力均批准后才能映射为执行/分析/交付。8/10 目标测试必须包含重复 Goal type、不同对象与时间、至少一条依赖及未知能力，逐实例评分，不用 `set(goal_type)` 评分。

### 2026-09-25 默认关闭的正式聊天入口

所有者另行批准 P3 候选入口及 P4 聊天澄清接线，不批准 P5 执行或流量切换。现行新增开关仅为 `FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1=false`；上文 P1 双开关名称属于历史提案，未实施。关闭时继续 v1 理解/RoutePlan 路径；开启时 v2 候选经现有 GoalRoutingService 一次理解及逐目标确定性解析。现有授权核心先取请求上界、按实例收窄；运行时资源授权裁决也施加于上界且结果不得扩大任何授权集合。多文档身份缺失只投影既有 `ClarificationRequest`/SSE 事件，不增加公开事件字段。V4 状态仍要求令牌、actor/session、加密原上下文、旧范围封印、当前 ACL 与活跃 Release 逐轮核验。

内部 `RoutePlanningResult(status="clarify")` 只携带既有 `ClarificationRequest`，`plan`/`grant` 为空；聊天返回既有澄清终态。完整授权的 v3/v4 RoutePlan **绝不进入** v1 `RoutePlanningResult.plan` 或旧 Execution adapter，而以 `MULTI_GOAL_EXECUTION_NOT_ENABLED` 安全终止。非文档局部缺项、缺权威依据的版本、会话附件多知识目标绑定及未知能力尚无通用聊天执行闭环，不能把 8/10 目标候选当作已执行。启用前仍需真实 DB 0051 迁移、独立 AES 密钥和所有者质量/流量门禁。到期密文物理清理已接入开关开启的 API 后台工作器（60 秒间隔），但开关关闭时不运行，尚无真实部署记录。

为防旧单目标捷径在新入口下压平复合目的，开关**开启时**对请求级会话附件、历史分析引用和 web-search 方法暂作整体安全拒绝；关闭开关维持这些场景的旧行为。恢复这些入口必须先有受审的逐 Goal 资源/方法绑定，不能以关键字猜测是否为多目标。

## 7. 审核/实施检查点

### P6 文档业务日期发布审核清单（默认关闭，独立清单方案已批准）

2026-09-30 增量：`goal-document-evidence-view.v3/v4` 与 `goal-analysis-request.v3/v4` 保存完整原路由及独立已覆盖知识目标；其余 requirement 在 `goal-analysis-batch.v2`、`goal-delivery-request.v2` / `goal-delivery-projection.v2` 中保留原 ordinal 和安全终态。`unmapped` 的 goal_id 必须为空，终态不得携带 Claim、Evidence、Citation 或分析预算。旧 V1/V2 交接不放宽。`goal-composite-delivery-projection.v1` 消费完整知识 Delivery Request V2、目录 Delivery Projection V2、订单 Delivery Projection V1，逐项验证同一 request/actor/route_hash/Grant/**原 execution batch hash**。独立目录/订单只能替换无事实、无引用的自身占位项，失败目标不完成；全局 Citation 顺序来自原 Evidence-owned catalog，不建立第二份身份映射。任一准入拒绝时不交付事实或目录；不得切片或重新签原路由。该组合已接默认关闭聊天，未改变公开 SSE。

所有者同日批准的受限 KB 全文已局部接原聊天：`knowledge_document_full_text` 从原 Revision/FileStore 完整读取，以版本化 revision-blob 证明保留实际回执、当前身份、原字节 hash、严格 UTF-8 解码及连续全文字符覆盖；此来源独立于索引 membership，不伪造 chunk index lineage。只允许 TXT/Markdown，PDF/DOCX 无完整性证明明确失败，容量/输入预算超限不截断。Evidence 仍核当前 ACL/活跃 Release/revision/content_hash、业务日期、分类/时效及原 Citation mapper，缺日期保持 `DOCUMENT_BUSINESS_DATE_UNKNOWN`。订单与全文每轮原 Executor 实际执行，新回执须绑定本轮 Grant；复制旧全文即使出现在 V2 批次仍拒绝。普通全文失败可保留其他目标的已核验输出。未做真实模型/资料验收。

所有者已明确批准独立不可变审核清单方案；不升级核心 Release 合同。日期/主题记录必须在激活前封存，并由 Evidence 当前精确重读；该批准不等于允许开启开关。

既有核心 `KnowledgeBaseRelease` 合同及 `manifest_hash` 公式不变。独立不可变 `release-business-date-review.v1` 以 `(kb_id, release_id, release_manifest_hash, content_version_id, content_manifest_hash)` 锚定待激活 Release；每个有日期的条目记录 `document_id, revision_id, content_hash, effective_date, reviewed_by, reviewed_at`，按文档 ID 排序且唯一。发布日期、上传时间、审核时间、文件名日期及 chunk `effective_date` 均不产生此记录。未录日期的文档允许发布，事实回答继续得到 `DOCUMENT_BUSINESS_DATE_UNKNOWN`。

管理发布请求可以提交候选 manifest 中逐文档的日期。服务端先核候选版本及每条 revision/content hash，再以当前认证 actor 和服务端时间生成审核条目；清单须在 Release 激活前写入，SQLite 更新/删除触发器禁止事后修改。写入失败不激活。`FF_V2_KB_BUSINESS_DATE_REVIEW_V1` 默认 false：拒绝新的日期提交；关闭后 Goal Evidence 继续 unknown，旧发布请求兼容。启用依赖 Release 管线与 Alembic `0053`，根 `.env` 是运行值，YAML 仅审计镜像。

新 Goal 文档候选仅在当前活跃 KB Release、记录哈希、候选内容 manifest、文档 revision/content hash 及实时文档状态均匹配时，把日期投影为已知时效；Evidence 准入前再次按当前活跃 Release 读取并比较。任何错配整体安全停止，缺条目保持 unknown。业务日期按日存储，现有 `Freshness.data_as_of` 以该日 UTC 00:00 作技术投影；这不声明文件在该时刻上传或审核。旧 Evidence/Analysis/Delivery/SSE 合同不变。本地存储与合成候选测试不构成真实文档质量验收，也不批准切流。

**文件有效期**　发布时，每项 `business_dates` 可选填 `validity_term`，取值为 `one_year`、`two_years` 或 `permanent`。显式期限随文档身份、生效日和发布清单封存在 `release-document-review.v3`。按北京时间，自生效日当日起有效，一年和两年到周年日当天失效，闰日周年取当年二月最后一天。永久有效从生效日起无截止日。未生效或到期的材料不能为现行制度提供已审核日期。仅日期或主题的旧审核沿用原规则。管理目录返回 reviewed_effective_date 和 reviewed_validity_term，供相同修订和内容的文件再次发布时沿用。批量设置和单文件调整均按实际候选修订提交。

**P6c 逐文档主题审核增量（所有者已批准）**：在同一待激活 Release 的不可变审核表中，以 `release-document-review.v2` 保存可选 `topic_entries[]`；每项绑定 `document_id/revision_id/content_hash`、非空且排序唯一的主题标签、当前审核 actor 和服务端审核时间。可同时记录日期，也可只记录主题；旧 `release-business-date-review.v1` 仍可读。`FF_V2_KB_DOCUMENT_TOPICS_V1` 默认关闭，关闭时拒绝新标签提交且普通主题来源仍未知。读取主题须核当前活跃 Release、清单 hash、文档身份及实时可用性。标签只有**精确匹配**才可作为主题归属候选，不能以标题、chunk 文本或模型猜测补标签。新内部 `goal-document-admission-context.v3` 在普通 KB 文档候选上封存 `(candidate_id, review_hash, topic_entry)`；Evidence 准入前重读当前记录，按候选实际命中标签生成来源主题，逐主题 Coverage 不允许借用同 Goal 的其他文档。旧 v1/v2 准入证明与公开 SSE 不变；目录工具/交付仍待版本化接线。

**P6c 目录合同与受限交付（默认关闭）**：`document_catalog` 输出用途仅在知识 Goal 中选择独立 `knowledge_catalog` 能力，原 `PlanExecutor` 编译和调度它；普通 `list` 仍选原知识检索。`FF_V2_KB_DOCUMENT_CATALOG_GOAL_V1` 默认关闭，启用依赖多目标执行和受审主题标签。工具重用请求内 KB/来源/文档授权、实时访问检查与授权活跃 Release 快照，执行时再核当前清单，返回内部 `document_catalog.v1(snapshot_hash, items[], total_count)`；`items` 仅含授权活跃文档身份、显示名及精确审核主题，按 `(kb_id, document_id)` 排序。来源注册限制的文档集合也必须与活跃 Release 求交；超过 1000 项明确失败，不截断后声称完整。

目录的原 V1 合同保留完整成功语义；新聊天显式选择 `govern_goal_catalog(..., contract_version=2)`，产出 `goal-catalog-evidence-batch.v2` → `goal-catalog-analysis-batch.v2`（保留必需 `batch_hash`）→ `goal-catalog-delivery-projection.v2`。同次 route/Grant/结果和后读的当前活跃 Release、逐文档审核主题闭合；每个 Goal 只收自身审核标签与原主题标签完全一致的条目，任一主题无覆盖仍 `uncovered/refused`，全批不交付条目。普通 failed/timeout/cancelled/blocked 终态没有 documents、来源版本或引用，可与独立成功目录部分交付；denied、来源不符和结果早于当前 Grant 不作部分交付。纯目录公开 `CitationsEvent.items=[]`；混合批次沿上述 Composite 只输出事实目标的原 Citation。旧目录结果不作为当前 Grant 的完整目录；V2 批次只接无目录 continuation_ref 的真实本轮目录执行。

**P6d–P6g 当前安全边界**：指定知识库文档摘要在未具备当前 ACL/活跃 Release 精确绑定、`DocumentRevision.storage_ref` 原字节完整读取、解析完整性及逐段 Evidence/Analysis 之前为 `unavailable`，不能把 Top-K 当全文。制度“最新有效版”无权威排序，未明确版本身份按原 `version_basis` 逐目标澄清；两版明确但普通历史全文授权及逐版 Evidence 未建成时仍不可执行。订单只有当前原文片段中唯一完整 RD 号可满足 `business_identifier`，V3 查询访问合同尚未接受实例 Grant/RoutePlan，因此即使旧 `business_lookup` 已发布也标 `unavailable`、不执行 SQL；未来仅可用运行时经审核的 QueryCatalog、ScopeGrant、数据源和 `DbResultDTO`。产品清单来源/字段/角色政策未批准，未注册需求保留 `unmapped` 并说明能力未就绪；被误映射成其他 Goal 的 `export` 一律 `unavailable`，不得产真实或似真的空清单。报告只在已核验输入的 Delivery 合同成立后生成；前置 Goal 未调度或失败时标 `blocked`，不调用报告工具。无可执行节点时聊天只从封印编译决定和未映射需求产生逐目标无事实状态，不读取工具载荷。

### 2026-09-28 P4→P5 正式交接（最新状态，替代上文历史未接线描述）

服务端内部 `MultiGoalRouteHandoffV1` 经 `RoutePlanningResult.multi_goal_handoff` 传递原版本 RoutePlanV3/V4、当前 AuthorizedScopeGrantV3、当前 Envelope/ContextPacket、经审核的 ResolvedGoals/稳定 ID 映射、同次澄清 transition/document decision、必要的原语义上下文，以及可选不透明 `checkpoint_ref`。不得同时填充旧 `plan/grant`。此对象不接受客户端输入，也不公开到 SSE/前端；跨请求的当前身份与原解释来源由 v4 专门验真，不能通过 validate_v3 参数绕过。

现有 `CurrentOrchestrationRuntime.execute_goal_handoff` 重验上述证明，使用同一 PlanExecutor 发布的 Goal 工具集合编译节点，返回内部 `GoalExecutionOutcomeV1(compilation, batch, checkpoint_ref)`。无可执行节点时 batch 为空，所有目标的不可用/缺项/受阻/Analysis-only/Delivery-only 状态保留。每请求一次总预算，不使用旧 ScopeGrantRef 转换或 AnswerService；同请求幂等回执校验编译/引用 hash，返回前重新检查真实来源版本，完成请求后 release 清理。

2026-09-28 P5 补齐：Goal 模式中的预算耗尽是执行失败，不是权限拒绝；工具自身抛出的超时仅使该 Goal 为 timeout、依赖为 blocked，不取消其他独立目标。只有请求总截止时间耗尽才整体取消。当前 Supervisor 多 Goal 批次中，单个独立 Goal 的节点级拒权保留为 denied 回执，依赖它的节点为 blocked，其他独立 Goal 可继续并以 partial 批次进入 Evidence；仅请求级身份、Grant、来源或绑定失效仍整体 fail-closed。获得请求锁、完成请求绑定、执行结果返回及 checkpoint 保存后均复核取消与当前节点授权有效期，幂等回执也不能绕过；异常撤销该请求内回执。现有字段/版本不变，旧 V1/V2 行为不变。

真实 `GoalKnowledgeSearchTool` 由原 KnowledgeSearchTool 适配，按节点精确绑定当前来源注册版本/活跃 KB Release/文档版本与行列策略；不生成新授权。文档范围先作为召回条件下发，候选越界在重排之前失败；仍执行实时访问复核与 Evidence membership。输出只是原类型化 document_excerpts，并不证明资料目录完整、全文总结或答案已核验。其它原工具未完成实例级适配前不能自动发布为可用。

Routing 仅通过 `GoalContinuationReferenceReader` 查 checkpoint ID，不解密结果。成功完成最后一轮澄清时，PendingStore 保留执行密文直到本次 Execution 交接结束，同时照常清除路由原上下文；异常、权限拒绝、取消、新问题和过期仍清理。Execution 读取需新 Grant/当前来源版本和成功审计，复用保持原结果身份与 batch v2 lineage；终态删除同链密文并审计。服务端异常关闭尚存的 pending，不能让一次失败的交接变成隐式重跑入口。

两个既有开关仍 false。执行开关打开时聊天可调用新交接；缺项仍用原 SSE 澄清事件，完整执行则因 P6 尚未接入返回明确的 `MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY`，不释放原始正文、数字或引用，不回退到旧单目标答案。没有公开 DTO/SSE 字段变化；这不是完整回答上线许可。重启前必须完成 0052 迁移，启用需续接密钥和现有前置开关；仅关闭执行开关保留 P4 澄清，两个开关都关闭恢复旧入口。

P2 先建独立案例与失败测试；P3 理解；P4 逐目标解析/授权/澄清；P5 现有执行器的受控编译/绑定；P6 最小能力与交付；P7 小样本真实验证。每批定向测启用、关闭、权限、版本、依赖失败及历史读取；任何跨层新字段按 ADR 与 AGENTS.md 的完整配置/SSE 规则处理。正式质量门槛与启用许可另由所有者审核，本文件不授权切流。

### 2026-09-30 P6b 知识片段续接证明补齐（所有者已批准，实施中）

**覆盖上文 P6d–P6g 历史断点的当前进展**：受限全文按已接线的 revision-blob 链处理。订单已接实例访问：复用 `database_query_access` 的当前会话/ACL/审核 QueryCatalog/数据源/角色/行列限制，原 DbService 返回 `DbResultDTO`；Evidence 再核允许字段、敏感掩码、行数与查询来源，逐行产生 Evidence 和 canonical db_row Citation，Analysis/Delivery 仅投影这些已核验行。示例配置不等于实际许可，缺完整唯一 RD 号继续逐目标澄清；续接重新查询订单，不复用旧行。`FF_V2_MULTI_GOAL_ORDER_LOOKUP_V1=false`，依赖多目标执行及原治理查询。`FF_V2_MULTI_GOAL_REPORT_DELIVERY_V1=false` 只控制已核验依赖章节的确定性组合，没有源访问；失败依赖仍 blocked，尚无持久报告制品，不能声明文件报告已完成。制度历史版本比较及产品导出仍按所有者批准的安全未就绪边界处理。开关更改须重启 API，关闭后保留原未就绪状态与公开 SSE。

核对真实代码：旧 `goal-continuation-checkpoint.v1` 只保存原 scope、语义 hash 和工具结果；没有原 retrieval membership 回执。复用结果未再次运行检索，不会产生原回执。当前准入明确拒绝它；不能删除版本检查、改写原检索时间或伪造回执。

拟议最小合同：

- `goal-continuation-checkpoint.v2` 在原加密存储中保存逐完成知识 Goal 的**实际原 membership receipt**，逐项绑定原 result hash、lineages hash、node 与原调用时间；只接真实 Execution producer 的回执。订单与全文继续在新 Grant 下实际执行，不封存为可复用当前事实。
- 提取回执 DTO 到无依赖的共有合同位置，旧 import 保持 re-export，避免 Execution/Evidence DTO 循环依赖；不新增执行器或存储。
- `goal-document-admission-context.v4` 显式承载原结果/回执与当前 continuation_ref 的闭包。复用原 `verify_continuation_receipts` 重验原语义、当前实例 Grant、来源/索引版本与原 checkpoint；来源变化拒绝复用。来源检索时间保留原值，当前 PolicyProof、业务日期和受审主题仍按当前 ACL/活跃 Release 重建及重读。
- 普通知识新执行部分继续使用真实本轮 membership 回执；同批 reused 部分只能使用 V2 checkpoint 中原回执。原 V1 checkpoint 精确可读，但缺证明时维持不可回答，不迁移、不补造。原 V1/V2/V3 准入消费语义不放宽。
- 用当前原编译/批次统一入站、准入、View/Analysis/Delivery；不把批次切片或重新签路由。缺回执、回执时间/结果不符、来源/权限变化和日期未知均拒绝事实，普通独立工具失败仍保留状态。

所有者已批准实施此具体合同；实施与定向核验仍须完成，不因批准自动启用。


### 2026-09-30 已批准原证明续接与 HTML 制品接线

知识 checkpoint V2 保留真实原 membership receipt，Evidence 准入 V4 闭合原 checkpoint/result/receipt 与当前实例 Grant。检索时间保留原值，日期和受审主题当前回读。正式聊天 ingress 传原 checkpoint、当前原 Compilation/Route/Grant Context 与原 chain request/session，V1 不补造或静默升级。订单、全文及目录按原谓词当前重执行。

通用 HTML 首版获所有者明确批准，见 [报告制品合同](p6_goal_report_artifact_proposal.md)。Composite Delivery 只有 `GoalReportArtifactResultV1.ready` 的原子存储加审计结果才将报告标完成，其余结果按原 Goal 独立终态，不重复成功章节冒充制品。完整 Route/Grant/Compilation/Batch 继续封印；只内部保存既有 typed actor/runtime/KnowledgeScope 证明，由当前控制面重核活跃 Release、角色、源与字段政策。旧公开 SSE 和核心 Release 语义保持兼容。制品开关 false，真实发布/模型/浏览器未验收，P6 整体不宣称完成。


### 2026-09-30 非执行拒绝与逐需求终态补齐

已有 `RoutePlanV3` 的 reject 可携带零 Goals 和全部 `unmapped_requirements`。原语义解析/确定性 resolver 先核验原片段、hash、覆盖与依赖，RoutePlanService 保留原引用、原 request/trace/envelope/packet，只生成无 Grant 的 denied reject。内部 `RoutePlanningResult.plan` 仅允许这一原生非执行 V3 例外并精确保留序列化字段；所有可执行/澄清 V3–V5 仍只走原 `multi_goal_handoff`，不能占旧 plan/grant。Chat 在旧执行适配器之前再次核对原来源/hash/覆盖/依赖并交付每个 ordinal 的安全状态；源不符不展示该投影，不调用工具或产生 Citation。

阶段拒绝、未映射目的、报告未就绪及共享预算耗尽均保留逐项状态；原始问题、答案预览和 provider 私有异常载荷不进入新增路径的普通 query 日志。报告只接受 canonical HTML 存储与成功审计后的 ready Result；无制品能力与真实依赖失败分别说明。原前端安全 inline token 仅新增严格本机 API 制品 preview / HTML export 链接，Vue 原生转义渲染，公开 SSE/DTO/Citation 身份不变。仍由现有默认关闭开关控制，不改变 Release 语义或授权。


2026-09-30 收尾补充：取消与语义未明确的未映射需求保留其原安全原因码，共享 Delivery 原因函数用于混合正文、阶段终态与无可执行状态；没有改变可执行性或生成新 Citation。原报告三个 HTTP 路由已通过原登录 Cookie、Session capability guard 和同库真实 Identity/Role/资源授权/current checker/store/outbox 的 11 项隔离验证；禁止非本人/管理员读取、旧会话/角色/资源撤销后读取，缺审计不返回 HTML。测试订单数据仍合成，ASGI TestClient 不等同部署/真实 Oracle/模型/浏览器验收；开关与公开 SSE 保持不变。


2026-09-30 浏览器核验补充：隔离 headless Edge 经原 MessageBubble / SafeMarkdown、原临时 API 登录 Cookie，实际点击 HTML 预览 / 下载；六组检查通过，下载哈希与原存储一致，未注册 PDF 503、登出 401、他人读取 404、外部请求 0。原临时 SQLite 权限与存储链是真实组件，订单来源仍合成，模型 / Oracle 调用 0；未验证真实发送问题、发布资料或部署环境，不替代 P6 剩余门禁。具体命令、证据和边界见 [完成审计](../reports/2026-09-30-p6-completion-audit.md) 最新节；九开关仍关闭。

### 2026-09-30 所有者九旗本地启用授权（当前状态）

所有者明确要求完成 P6 首版收尾并打开九个开关。本地 .env/local YAML 的多目标路由/执行、日期/主题审核、完整目录、TXT/Markdown全文、治理订单、报告章节与HTML制品现均true；代码/.env.example/example YAML继续默认false。API已重启并通过原healthz/readyz，真实库已为0054；独立续接AES密钥仅在本地.env，原dotenv loader读取且部署环境优先。

四项QueryCatalog仍无业务批准/真实SQL验收，本地用原governed_query.catalog空清单隔离，不从example回填，也不执行真实SQL。开旗不改变核心Release语义、原认证/RBAC/来源/字段政策、Evidence准入或SSE；缺日期、来源/版本拒绝与必需知识证据不足仍整体拒绝事实，普通执行失败依原合同部分交付。

已批准首版范围接线完成不等于P6真实验收完成：真实发布审核日期/主题、原会话下模型scope与真实调用、批准目录SQL及混合对话证据仍待补齐。历史比较、真实产品导出和无完整性证明格式仍不可用。回滚九旗false并重启，保留密钥/迁移和未批准候选隔离；不切生产流量、不做A/B/全量回归、不提交推送tag。详见[最新完成审计](../reports/2026-09-30-p6-completion-audit.md)。

### 2026-09-30 历史比较、产品导出、二进制全文补齐（Proposed）

最新修复请求的具体合同已汇总到[三项能力补齐草案](p6_remaining_capabilities_v1.md)，包括显式V2全文/Proof、历史精确pair/scope/Evidence/文字比较、批准QueryCatalog完整结果receipt及CSV/XLSX制品。根AGENTS要求跨两层合同先经所有者具体审核；该草案尚未批准，不覆盖上文已运行的首版边界。原九旗保持开启，当前日期/来源/字段政策不变，纯候选helper不形成运行能力。

### 2026-09-30 已批准的单目的附件例外

所有者明确批准[附件单目的兼容恢复 v1](p6_attachment_single_goal_recovery_v1.md)，取代上文“P6 入口整体拒绝附件”在完整单目的请求上的限制。一次正式 V2 理解只读原问题、空历史及服务器附件选择标记；完整原文 span/hash、唯一原生附件 Goal、零 unmapped/依赖/共享/V2-only 约束验证通过后，显式构造原候选，重新经原 ScopeGrant issuer 与原 RoutePlan V1，进入同一 PlanExecutor 和原附件 Evidence/Analysis/Delivery。原 V2 lineage 只记录一次；执行仍使用原问题，不使用模型改写，不强转可执行 V3。

附件混合订单/KB/历史引用/联网/独立报告等仍明确拒绝，旧附件作用域、当前 owner/session/manifest/hash/ACL、OCR 出网及预算要求不变。能力未就绪和候选无效按已有 SSE 的 routing 阶段交付，真实拒权仍为 authorization；没有新增公开事件或字段。依赖现有多目标入口及原附件开关，关闭入口恢复原兼容行为；九旗状态不变。该批准不覆盖历史比较、产品来源和 PDF/DOCX 全文草案。


### 2026-10-14 已批准：逐主体事实不足与部分交付

批准依据：[主体澄清 ADR](../decisions/2026-10-13-subject-clarification-continuation-v1.md) 的负责人已批准节。
`FF_V2_GOAL_FACT_PARTIAL_DELIVERY_V1` 依赖 `FF_V2_SUBJECT_CLARIFICATION_V1` 及现有受治理知识分析，
仅用于所有 Goal 的权限、来源、版本、主体匹配、Evidence 准入均已通过，且无依赖的知识事实问答。
不修改原 Goal、原需求、原 Evidence；不纳入业务工具、报告或目录部分交付。

- 新内部 `GoalAnalysisResultV3/GoalAnalysisBatchV3`，Batch 标记 `goal-analysis-batch.v3`。
  结果增加 `partial/insufficient`，`subject_results: SubjectFactResultV1[]` 按原 `subject_ids` 完整有序覆盖。
  单项含 `subject_id/display_label/outcome/verified_claim_ids/reason_codes`；verified 必须引用本结果的独立已核验 Claim，
  Claim 的 subject_refs 必须恰好等于该主体；insufficient 不含 Claim，只允许明确 missing_fact 原因。
  名称必须与服务端 Goal 一致。单 Goal 多主体与多 Goal 使用同一 Analysis 实现。
- `GoalDeliveryRequestV3/GoalDeliveryProjectionV3` 标记 `goal-delivery-request.v3` / `goal-delivery-projection.v3`；
  复用原请求/actor/release/route/grant/hash/引用闭包，Projection 增加 insufficient。
  `GoalCompositeDeliveryProjectionV2` 仅接收该新版知识请求；不与目录、业务或报告混编。
  旧 V1/V2 合同不接受新版字段或语义，关闭开关仍使用旧合同。
- 全 verified → ready；verified 与明确 insufficient 共存 → partial；全不足 → insufficient（无事实、无引用）；
  任意真实拒绝 → refused，全体不交付事实；任意分析异常 → failed，全体不交付事实。
  冲突、未满足时效、主体混用、未核验候选、模型格式错误不得转成不足。
- Analysis 在原请求预算内再分配逐主体预算，仍通过同一 proposal/verifier 端口；最多每主体一次提议和一次独立核验。
  模型只读原获准 Evidence；不得自行检索或读历史。模型需显式区分 missing_fact、conflicting_evidence、time_unverified、unresolved_subject、other。
- Delivery 按主体顺序呈现事实及 Evidence 原引用，未知业务日期只可描述文档内容并明确限制；不足项说明对应主体缺事实。
  部分结果正文明确“部分完成”。保留原 Start/Context/Route/Retrieval/AnswerDelta/Citations/Done SSE；不新增公开事件或字段。
  QueryLog 记录 GOAL_DELIVERY_PARTIAL / GOAL_DELIVERY_INSUFFICIENT（Composite 使用同名 COMPOSITE 前缀），不伪造全量事实完成。

路由适配器遇到模型片段位置不完整/越界时，最多重新生成一次完整候选；不自动补片段、不降低覆盖检查。
第二次仍无效时保留原 typed 终止原因，权限失败不进入该修正；普通日志仅记固定原因与次数。

### 2026-10-17 分析完整性与有界调用

负责人已批准请求内文档范围派生。内部 `AuthorizedScopeGrantV3` 增加可选版本化扩展
`document_scope_derivation: GoalDocumentScopeDerivationV1`（schema `goal-document-scope-derivation.v1`）。
父 KB QUERY Grant、其目录快照、逐 Goal/subject 的 source/KB/document/Release/revision/hash/名称证明
随精确子 Grant 传递并参与哈希；无此扩展的旧 Grant 序列化/哈希保持不变。
来源注册表和实时守卫不变；原文档过滤仍取交集。Execution 编译/工具绑定与 Evidence
各自验证，任何丢弃/替换都会导致原 route/plan/receipt 的 Grant hash 不匹配。
入口受原 `FF_V2_KB_DOCUMENT_FULL_TEXT_GOAL_V1` 控制，多轮仍用原 v4/v5 加密续答；
不是客户端可签发或可提交的授权，公开 SSE 与 Citation 字段无变化。
全文 summary/comparison 的主体必须是文档原名/原文片段，内容焦点保留 objective。
原逐主体授权及 v5 文档澄清允许 1–128 个 subject-state（原下限 2），
单文档新入口仍受上述全文开关限制；无精确对应先澄清，不将内容主题自动绑定为文档。
旧 v4 续答合同和原非全文路径保留，未新增状态存储或记忆读取。
共享候选规范化只为原 Goal 中唯一字面出现的完整标签计算主体位置，不推断别名/文档身份，
模型哈希仍先校验；重复/缺失名称保留澄清。v4/v5 文档续答在原历史预检钩子验证令牌和
请求上下文后返回 history_scope=none；不消耗状态、不授予权限，执行前原 ACL/版本复验不变。

`FF_V2_GOAL_ANALYSIS_QUALITY_V1` 在现有 Goal Analysis 入口启用。复用原 Directive
的 `dimension_ids / dimension_requirements / completeness_policy`，不增加公开 DTO 字段。
显式必选维度不能由模型裁减；通用原问题的覆盖检查只能使用已核验的 Claim。

- strict 缺项/必要澄清：Goal 为 `failed`、无事实，原因分别为 `KNOWLEDGE_ANSWER_INCOMPLETE` /
  `KNOWLEDGE_ANSWER_REQUIRES_CLARIFICATION`，不冒充 missing_fact/insufficient 或权限拒绝。
- allow_limited 缺项：Goal 的事实仍 verified，附 `KNOWLEDGE_ANSWER_INCOMPLETE` limitation；
  Batch 和 Delivery 总体为 partial，正文必须标出未答全，依赖完整回答的报告不得视其为已完成前提。
- 普通知识事实问答在原 v1 文档证据交接中，若所有 Goal 均独立、已就绪，且当前已准入事实部分交付，`answer` Goal 的指令选择 `allow_limited`。关闭事实部分交付时恢复 `strict`。事实仍逐条核验，覆盖检查只比较已核验结论和原问题。依赖任务、报告、附件及记录查询沿用各自合同。
- 只有原因集合完全由上述缺项码及 `GOAL_ANALYSIS_FAILED` 组成的失败，才允许与独立成功
  Goal 部分交付。主体事实 v3 同样适用；任何额外安全/核验/运行失败仍保持原 fail-closed 规则。
- `KNOWLEDGE_ANSWER_CONFLICT` 是拒绝；`KNOWLEDGE_ANSWER_COVERAGE_INVALID` 和
  `KNOWLEDGE_ANSWER_COVERAGE_SCOPE_MISMATCH` 是检查失败，不作证据不足或回答完成。
- 完整性检查本身不触发重试；候选 JSON/schema 最多修正一次。每个 Goal/主体原预算片
  共四次模型调用上限，输出额度和期限共享；不调用工具或重读历史。

这些是内部既有状态/原因字段的新增明确定义，不修改 SSE 字段或 Citation 身份。
开关关闭恢复旧分析行为；新原因仍能由 Delivery 安全呈现。详见
[实施 ADR](../decisions/2026-10-17-analysis-quality-and-bounded-calls-v1.md)。

`FF_V2_GOAL_DOCUMENT_SYNTHESIS_V1` 复用 `knowledge.question_answer` 的既有 summary/comparison 意图；
comparison 只在精确授权至少两份文档且全文能力可用时选择 `knowledge_document_full_text`。
Analysis 仅接受 GoalAnalysisRequestV4 完整版本证据，保持 grounded_answer 的逐 Claim 核验，
使用原 BatchV2 交付联合结果，不改变要求单主体结论的 SubjectFactResultV1/BatchV3。
逐文档覆盖与问题完整性都成立才完整交付，引用仍取 Evidence 原身份。关闭恢复旧 summary/比较 unavailable。
初批限 UTF-8 文本；随后 A2.1 通过 `FF_V2_KB_DOCUMENT_BINARY_FULL_TEXT_V1` 扩展已发布 PDF/DOCX。
原 kb_document_full_text.v1 集合显式接受嵌套 kb-revision-document.v2，记录解析器版本、完整单元数量及
逐段 location（页码或正文/实际引用的页眉脚位置、table_id）。Evidence 使用嵌套 goal-revision-blob-proof.v2
重建分段 manifest 并核对本次读取回执；不得省段、替换原文位置或把 Top-K 升级成全文。
纯文本嵌套 V1 不变，公开 Citation/SSE 无字段变更，页/段落/表格位置沿单一 mapper 传递。
已核验的全文来源失败只投影 KNOWLEDGE_FULLTEXT_SOURCE_FAILURES 封闭原因，不传递原始异常文本。
关闭二进制开关恢复旧文本通道。仍不含历史版本、临时多附件、数值计算或目录→全文依赖；
扫描图片、嵌入对象、嵌套/非矩形 Word 表格及未支持结构明确失败，范围见原分析 ADR 的 A2.1。

### 2026-10-15 记录范围查询的条件合同（负责人已批准）

`FF_V2_RECORD_RANGE_LOOKUP_V1=true` 时，`business.order.lookup` 可保留由共享槽位解析得到的
`order_by_brand` 实例；缺 `time_scope` 时使用原 pending V2 澄清，补时间只更新当前 Goal。
原片段、牌号、输出字段、其它 Goal 的时间和授权范围不得改变。完整 RD 沿用单笔合同。
时间部分值由共享 `time_scope/time_range` 续接处理，订单和分析 Goal 不分别维护规则。
未绑定受管原始订单范围时，仅月份的续答不满足执行条件：保存到同一 Goal 的既有加密补充区，并明确追问年份；后续明确年份
与已保存月份合并后重新确定性解析，不能扩大成全年。新月份替换旧月份，完整年月可直接指定。
按2026-10-19已批准计划，原始订单范围工具已注册且绑定 `sales_db`/已确认 `ORDERDATE` 时，无年份单月按 QueryEnvelope 权威收到时间和时区确定当地年份，首问和续接一致；明确年份优先。关闭/未注册、分析和日期口径未知的文件保持原澄清规则，不能因该默认年份扩大来源或执行范围。
原始 Goal/Scope、CAS/续接令牌、过期和次数上限均不变；不另读历史或新增公开字段。
正式 API 的历史来源预检复用 QR 既有钩子：有效 V2 槽位续接先验证绑定，再产生 history_scope=none
的 QueryPlan；不让通用历史依赖模型先于明确 pending 决定该回复是否可理解。随后仍重验原路由与
授权。预检不消费令牌、不授予权限；无续接、关闭开关和既有主体预检遵守原合同。
模型提示词说明多个输出列不是多个目标、已有“总额”列名不是统计指令；真正的分析请求仍独立路由。
顶层 `desired_output` 仍只允许 `answer/analysis/report`；列表/表格不能填入该字段，逐目标列出记录
使用原 `output_intent=list`。格式失败最多修正一次，反馈固定字段错误及合同 Literal 的允许值，
严格重验完整候选；不增加枚举别名、不自动转换模型目的。

文件实例需要逐 Goal 双能力授权与原 KB/Release/source binding，required Evidence 为
`governed_document`，执行能力仍为 `knowledge_search`。订单日期只在原表行中筛选，不能以
文档日期、交期或装船日期替代。缺订单/销售日期列、非法值、字段缺失、表绑定歧义和结果超预算
均为明确终态，无未筛选行和备用来源。数据库未注册联合过滤模板时保持 unavailable。

`AnalysisDirective.time_scope` 只接受与 Route 中既有 slot 指纹相符的时间；已准入行的逐列投影
形成原 `VerifiedClaimV2`，再经现有 Goal Delivery 与 Citation catalog 交付。检索结果不构成全量
证明，正文必须说明覆盖限制；资料更新时间未知不能表述成订单日期未筛选。
公开 SSE 字段、事件序列和 Citation 身份不变；false 恢复原逐 Goal RD 行为。

扩展点、依赖、错误/回退和代码位置见[决策](../decisions/2026-10-15-record-range-query-clarification-v1.md)。

### 2026-10-17 业务证据的已知缺项与截断修复

既有业务 Evidence/Analysis payload 的 `missing_fields` 及工具 `RESULT_TRUNCATED` 不改变含义。
合成 Delivery 不再将这些可用条目计为完整完成；保留原记录、数值、顺序与 Citation，整体使用原 partial。
未知来源更新时间本身不触发此判断；null 保留为未提供，不改写为 0，也不猜缺失原因。
报告依赖完整结果时，已知缺项/截断和知识条目的 `KNOWLEDGE_ANSWER_INCOMPLETE` 均不能满足前提，
返回原 `GOAL_REPORT_DEPENDENCIES_NOT_READY`，不创建报告快照或工件。
没有这些标记不证明全集完整；旧 v1 没有统一总数/分页证明的缺口继续明确保留。
没有新字段、开关、工具或模型调用；下一批跨层字段及阅读投影见
[待审差异](../decisions/2026-10-17-evidence-completeness-and-reading-view-v1.md)。

### 开放式主体介绍的要点与返工

开放式主体介绍还可在候选和 GoalSpecV2 中携带 `overview_points`。规划器选择至多三个角度，服务端核对原文、主体与目标类型，空值从序列化中省略以保留历史哈希。核验按每个适用要点核对已验证陈述，`missing_dimension_ids` 可引用原 Goal 固定的要点。主 Agent 在一次返工中接收事实错误和遗漏，材料缺失仍须通过原单次补检、权限和版本校验。部分交付仅标出尚未核实的要点。

补检使用已校验材料中的原计划、执行批次与授权。累计证据进入 Analysis 后重新生成候选并逐条核验。内部 `goal-delivery-request.v7` 按分析批次的版本接受 v2 或带主体结果的 v3，`knowledge-agent-finalization.v1` 同时支持对应的交付投影 v3，恢复时沿用原引用标识。

### 2026-10-17 完整文档的内容用途与业务时效（已批准）

语义 TaskRequirementV1、GoalUnderstandingCandidateV2 与 GoalSpecV2 增加可选
`document_answer_purpose: document_content | business_validity | null`。
它只表达原需求片段的用途，不授予文档权限；Route 验证候选一致，续答沿原加密上下文保存。
旧候选/Route 缺失该字段仍合法；候选/Route 为 null 时序列化省略，保留旧哈希。
正式时间/版本/比较基准等约束、依赖或 Evidence freshness 要求不能被内容用途覆盖。

全文归纳/比较仅在原全文能力和 `FF_V2_KNOWLEDGE_UNDATED_CONTENT_V1` 同开、精确文档已绑定、
用途为 document_content 且无上述条件时接受无日期全文；缺失/不明确或 business_validity 保持原日期门禁。
新增内部 `goal-revision-blob-proof.v3`，date_basis=document_content_only，审核和审核哈希均 null，
freshness=unknown/DOCUMENT_CONTENT_DATE_UNREVIEWED，TemporalScope 为空。V1/V2 仍必须提供审核。
身份、来源范围、字节/字符/单元完整性、物理位置、读取回执与当前版本核验保持原规则。
Analysis 独立复核内容用途，只陈述该版本内容；Delivery 拒绝丢失日期限制的知识结果。
无日期内容回答总体为 partial，保留可核验 Claim/Citation，明确说明“业务日期未审核”，不伪装成现时事实。
公开 SSE、CitationItem[] 和前端输入均不变。关闭内容开关并重启恢复严格日期审核。


## 2026-12-18 逐目标分析绑定

普通 LF 目标和标准销售月报按服务端核准的逐目标条件执行。月报的同一原文展开仅限已验证的固定指标及依赖。详见 [RoutePlan v6](route_plan_v6.md)。
