# Bounded chat agent v1（隔离候选）

> 2026-11-16：聊天 Agent 已停止附件转文件和工作簿编辑。下文涉及 `write_extracted_excel`、`read_generated_table`、`revise_generated_table` 及附件分析 `sheet_name` 的条款为历史记录。附件仍可使用 `read_attachment` 和候选核验在聊天中交付。受控月度销售物流查询的 Excel 导出继续可用；已保存办公执行不会在新代码上恢复。


仅在 `FF_V2_BOUNDED_CHAT_AGENT_V1=true` 时，流式普通聊天启用。显式技能与非流式请求继续原入口。

## Supervisor 增量（2026-11-17，默认关闭）

`FF_V2_BOUNDED_SUPERVISOR_V1=false` 选择新任务运行器，依赖有界聊天、多 Goal 执行与知识语义分析；`FF_V2_BOUNDED_SUPERVISOR_STOP_V1=false` 为紧急停用。现有 Run 固定原运行器，正常关闭不重派在途任务。未启用、重启或切换共享入口。

Supervisor 复用一次 Routing/ContextPacket 和原五层主链。内部 `execute_plan_goals` 空列表仅列就绪 Goal，非空仅可选择原计划的就绪子集；实际参数、销售回执到物流的绑定、预算及取消仍由唯一共享调度器负责。模型仅见状态与结果摘要引用。成功销售/物流回执可在新运行器中复核当前权限、来源、请求及 Grant 后复用，已用调用数和执行起点保留。知识成功回执必须带原成员资格证明，恢复先校验原结果/证明绑定，再复核当前访问权、固定来源成员资格及文档范围，随后走原 Evidence/Analysis；原证明时间不改写，恢复不产生新检索。旧检查点缺失原证明时拒绝，不自动重查。执行开始但回执未提交的窗口返回 `SUPERVISOR_RESULT_UNKNOWN`，不自动重查或承诺恰好一次。

权限拒绝通过既有 `refused` 状态和 `MULTI_GOAL_EXECUTION_REFUSED` reason 传播，内部技术错误保持 `failed`。任务详情/事件读取复核已保存的销售/物流规则与来源绑定；当前撤权或来源变更不得释放受保护结果。该增量没有新增公开 DTO/SSE 字段或版本。命名 RAG 候选子 Agent 已接线，补检合同和注册 adapter→Evidence 的合成接缝已通过定向验证；模型补查动作、旧新 Evidence 合并、聊天消息历史及完整部分交付仍须继续验收。实现与原始验证见[实现决策](../decisions/2026-11-17-supervisor-runtime-integration.md)及[持续进度](../plans/2026-11-17-supervisor-implementation-progress.md)。

Supervisor 知识路径在原回答质量核验开启时，可将已核验事实的覆盖缺项作为内部 `coverage_gaps` 返回原一次候选修订。反馈绑定请求、指令、权限及证据；缺失方面只能来自原问题的精确唯一片段，不能捏造新需求或授权。此次仅复用原证据修订回答，不触发检索；次数、反馈和当前未解决项持久化，恢复不重置修订次数。再次缺项保留原不完整结论。公共 API/SSE 不变；该机制不等于定向补查已完成。

内部 `task` 可委派本请求目录中的 `sales`、`logistics` 和 `rag`。前两者只接受原就绪/可复用 Goal ID，确定性进入原执行器；后者只接受当前材料 hash，基于服务器提供的证据调用候选提交工具。子模型请求共用 Run 计数和 deadline，并记 `agent_name=rag`；子 Agent 回执不构成交付。兼容直接入口保留，无通用子 Agent、文件/脚本或额外查询权限。

独立覆盖核验可返回内部 `evidence_gaps`，按 `supported`、`missing_in_retained_material`、`unknown` 区分当前保留材料的支持情况。缺项合同绑定原反馈和材料、当前请求身份与权限、Goal/subject 及完整已检查 Evidence IDs。`missing_in_retained_material` 可派生一次内部 `KnowledgeSupplementRequestV1`，并由 `GoalKnowledgeSupplementBatchV1` 进入原共享 scheduler；补检结果必须重新取得当前成员资格证明并进入原 Evidence admission。该分类和补检合同不证明整库缺失，也不授予新权限；未提供分类时保留未知边界，不自动把回答漏项改为缺证。公开 API/SSE 字段不变。

SDK `task` 的 `Command.update.messages` 回执与普通 ToolMessage 共用执行签名、真实进展指纹和复用判定；只更新匹配当前 `tool_call_id` 的唯一消息，保留 Command 字段和 artifact。缺失或歧义回执以 `AGENT_TASK_RECEIPT_MISSING` 拒绝。保留材料阶段仅精确放行 Supervisor 的 RAG 委派，不能绕过原材料绑定、目录准入或权限检查。知识 drafts 和实际修订反馈进入原指纹；改变传输 ID 或记账计数不获得新额度。

内部模型记账固定发起 attempt 和每次预占的 operation ID，父子使用同一 Run。存储预占的可选 `expected_attempt` 不符时原子抛出 `AGENT_ATTEMPT_CHANGED` 且不增计数；进度发布的同名参数不符时返回 `None`，不改事件或进度，未传时维持兼容行为。迟到 measurement 保存原归属及 `late`，不是新的事实或可交付结果；原取消及终态保护继续生效。这些是内部调用/持久记账语义，不新增客户端请求字段或 SSE 版本。

补检合成接缝的最终隔离证据为 `sup-ing5`（42 passed，15.44s，exit 0），覆盖合同、共享 scheduler、实际注册 adapter→Evidence、原 GoalControl 和恢复；`sup-ing4`（42 passed，14.99s，exit 0）保留为前一版同范围证据，`sup-ing1`、`sup-ing2`、`sup-ing3` 的失败及修正边界保留在持续进度。与前批 `sp-guards2`（33 passed，121.73s，exit 0）、`sp-reg2`（41 passed，23.04s，exit 0）一样，测试使用合成资料/模型或受控替身；模型补查动作、旧新 Evidence 合并、新材料版本、真实复杂 RAG 收益、正式部署和全部历史消费者未验收。当前建议“保留试验入口”，总目标 active，工程进度估计仍约 45%。

### 内部缺项补检合同边界

`KnowledgeSupplementRequestV1` 只接受当前材料快照中绑定原反馈的 `missing_in_retained_material` 缺项，精确绑定原 compilation、parent batch、原结果 hash、Goal/node、请求身份、Grant、来源发布和收窄 query。`GoalKnowledgeSupplementBatchV1` 只承载一个原知识 Goal 的补检结果，调用数不得超过 parent batch 已用调用数加一次新增调用；它不是新的公开请求或 SSE 版本。

补检沿原 `PlanExecutor` 和 `GoalExecutionControl` 运行，保留原总预算、执行起点、来源范围、失败回执和未知窗口语义。runtime 重新绑定当前注册 adapter 后，补检结果连同新的成员资格证明进入原 Evidence admission；旧结果、旧引用和原证明不被覆盖。模型补查动作尚未装配，旧新 Evidence 合并和新材料版本尚未完成，因此当前合同通过不代表补查完整交付或真实 RAG 升级收益。

## 主模型 Step 关联（2026-11-09）

主循环仍由 `create_agent` / LangGraph 控制，工具串行执行。Step 是一次获准的主模型请求；
`model_measurements.step_id`、AIMessage 的 `response_metadata.step_id` 与 ToolMessage 的
`execution_receipt.step_id/tool_call_id` 绑定同一次请求。`input_tool_call_ids` 记录下一次请求实际消费的
检查点工具观察；既有 `operation_id` 连接公开进度。供应商尝试仍单独记录 `call_id`，
下游核验使用 `role=downstream`、所属 `step_id` 和 `business_stage_id`，不增加主循环计数。
这些是已有私有 journal/checkpoint 的可选增量字段，不新增公共 SSE、数据库或调度器；旧记录缺失时保持未知。

`before_model` 在已有工具观察后更新同一条服务器任务投影，内容来自原 run 的请求、结果引用、
读取版本/范围、核验 review、暂存修订坐标与期限；不调用规划模型，不存第二份任务清单。
投影不能把暂存修订视为已核验，明确未知不等于确定事实。原授权、参数、重复执行与交付判定继续生效。
`after_model` 强制补读时保留原工具提议、原正文哈希、干预原因及实际调用 ID；不把系统插入动作记成模型提议。
`wrap_tool_call` 保留参数反馈、恢复和防重职责；失败/取消仍写入原进度。核验反馈替换消息时保留关联元数据。

上下文压缩保留核验缺项、修订坐标、允许来源和版本定位；原文仍通过同一检查点的受控恢复读取。
压缩不是核验豁免，超出不可压缩预算仍失败。源码与本轮验证见
[Step 建模记录](../reports/step-modeling-20261109/report.md)。本轮不改变共享开关或重启共享服务。

## 最终回答的默认阅读顺序（DSH）

先直接回答用户的问题。整份文件总结或综合分析按下列顺序选择有证据支持的内容，沿用单栏全文展示。单一事实直接作答；用户指定的顺序、字段、长度及排除项优先。

| 顺序 | 回答什么 | 使用条件 |
| --- | --- | --- |
| 结论 | 这份材料讲什么，最值得知道什么？ | 一段话先给判断，必要时紧随简短要点。 |
| 文件概览 | 本次分析的是哪份材料，覆盖哪些部分？ | 只列已知范围及实际获得的元数据。 |
| 内容总结 | 每个主题有哪些重要事实、参数和条件？ | 多个对象按同一组字段比较时使用聊天表格，保留单位和范围。 |
| 核心发现 | 有什么差异、问题或值得关注的事实？ | 写明证据和影响，区分已证实的问题与待核实项。 |
| 行动建议 | 根据发现，接下来具体可以做什么？ | 仅提出有事实前提的建议。有优先级依据时再分 P0、P1、P2，注明理由；原文要求与补充建议分开。 |

不为凑齐栏目补造数字、文件属性、问题或动作。缺失证据走已有的限制或部分交付流程。聊天表格不隐含生成文件；生成文件和专业报告仍按各自的显式请求与合同交付。旧回答按其已保存结果回看。

## A6–A12 接线增量（2026-11-05）

新 `FF_V2_BOUNDED_GOAL_SELECTION_V1` 默认关闭。启用后知识工具只选择原完整计划中受授权的普通 QA Goal；query/gap 是说明，不替换原要求。只读原共享 ContextPacket 一次，保留 RoutePlan/Grant/compilation，按 [Goal 选择合同](goal_selection_v1.md) 返回已核验结果引用、覆盖、缺口及 deferred 状态，继续现有图。私有原 batch 用于恢复真实依赖，不向主模型发送原业务行或知识正文；依赖仍须原工具已支持。未选或未验证的原 Goal 不算完成。

旧工具观察在请求超出 256 条消息或模型窗口前确定性投影为带 call_id/hash/status 的回执，完整 checkpoint 保留；可通过 `recover_tool_observation` 恢复原观察，不新增记忆或模型摘要。相同实际选择、读取或错误不因更换 gap、query 说明或 call ID 获得新进展；成功写入不重复。参数纠正、不同原 Goal 和新增证据仍允许继续，权限/取消/期限继续有效。

任务私有存储使用 `bounded-agent-store.v2` 提交 manifest 与追加事件日志，公开 Run DTO/SSE 不变；旧单文件首次写入时迁移，已提交日志损坏明确失败，未提交尾部不冒充已完成事件。列表使用派生摘要后复查原状态身份。关闭程序后可按精确 run ID 通过 `app.cli.bounded_agent_store --root ... --materialize-run-id ... --offline` 物化原格式；没有自动保留期限或删除策略。

能力条件说明覆盖知识、附件、可执行查询及显式技能要求，声明不赋权。关闭选择开关时，初次知识调用立即交原完整 runtime；已经有子结果时 limited，保留原结果且禁止整份重放。新旧历史均不改写。当前仍以单 worker 为边界，不宣称任意 Office、catalog/full-text 选择或生产 QA→QA 依赖已具备。

源码、受控图、真实分层结果与剩余验收见 [本批记录](../reports/react-system-audit-20261105/a6-a12-fixes.md)。本轮没有启用共享开关、重启或发布。

## 审查后正确性修复（2026-11-05）

外层模型无 sources、operations 或显式 delegation 而结束时，不直接发布其文本；原请求、QueryEnvelope 和历史计划交给既有 runtime 决定直接回答、取证、澄清或拒绝。普通解释仍可由原 `DIRECT_ANSWER_NO_TOOLS` 完成，不要求强制检索；这会增加一次原入口处理成本，不能当作提速。模型不再自行豁免企业事实的证据要求。

月度查询适配保留原 `AnswerViewModelV2`，业务行仍不进入主模型观察。Delivery 从已验证内容投影兼容正文，复用既有呈现意图；表格通过正文 Markdown 呈现，避免与单独 TableEvent 重复。用户明确不要表格或文件时约束实际交付和查询工具的文件副作用。简短正文不移除必要限制；只有现成的已验证期间合计可用于“只要总数/总额”，没有合计时说明缺口并标 limited，不在 Delivery 补算。旧 checkpoint 缺少完整视图时继续读取原表投影，不改写旧历史。

组合委托先交付已有查询结果和登记文件，随后保留原能力正文；子 `answer_view/report_summary/verified_section/delivery_chunk` 不覆盖整份组合正文。独立查询视图保留原 request/plan/hash，不伪造一个共同来源视图。组合引用按原 ID 汇合并核对共有字段；版本化原对象优先保留，矛盾绑定拒绝。委托缺少 Done 回执、failed/refused、limited 均不提升为完整成功。Excel 保留原限制、partial 与预览截断说明及原视图行定位；预览文件不得声称全量导出。

任务列表只返回当前仍可访问的本人本会话任务：单项 guard 的 403/404/409 不阻断其它合法项；401、内部错误和非 HTTP 异常仍传播。单任务详情、事件、恢复与下载保留原权限拒绝。知识引用绑定只处理 chunk/table_fact，临时附件不冒充知识库文档，空引用事件不清除已有来源绑定。

引用传输复用 `WireCitation = CitationItem | CitationItemV2 | EvidenceSafeCitationV2`：`CitationsEvent.items`、聊天响应、消息类型和历史读取同步支持；analytics 及临时附件的原 schema、Evidence ID、Citation ID 和允许字段不变，坏的版本化引用不得降为 legacy。没有新增引用映射或自由定位字段。旧客户端与新后端应配套更新；旧事件继续读取。

Legacy `CitationItem` 有运单号时传递 `shipment_number`。空值在序列化时省略，历史输入中的显式 `null` 仍可读取。

进度仅保留最多 128 项公开窗口，兼容字段 `omitted_operation_count` 默认 0 表示已折叠数量；完整详情沿原 events 保存，见 [进度合同](execution_task_progress_v2.md)。本轮复用原开关，无新增运行能力、开关或数据库迁移。实施、验证、剩余重点和回退见 [五项修复记录](../reports/react-system-audit-20261105/fixes.md)。

## 工具反馈与能力可用性（2026-11-05）

2026-11-12 参数修复边界：发布模型适配器完成模型身份、调用身份、工具白名单、结束原因和预算检查后，BoundedAgentModel 可对语法诊断中的**完整 JSON 对象后单独多一个 `}`**进行确定性恢复。只移除这一个尾部括号，剩余内容必须重新通过原 `tool_arguments` 的唯一键、有限数字、顶层对象及深度检查；不补字段、不选择重复键、不拼接对象、不修残缺 JSON。归一化原因及前后哈希同时记录在消息元数据和调用度量；工具 schema、来源/权限、执行与独立核验仍按原路径检查。没有新增模型重试，也没有放宽输入历史或非 Bounded 调用方的严格 JSON 合同。其它语法错误沿原反馈与无进展停止逻辑。

2026-11-09 附件接缝修复：`revision_required` 对请求覆盖缺项同时提供既有
`coverage_document_indices` 对应的候选正文、已选原文和来源定位，避免只给索引却漏传修订依据。
这是已有私有工具观察的增量字段，不改变公共 SSE 或授权合同。语义错误、需求遗漏可进入原有单次修订；
核验技术失败仍保留独立原因，不据此授权改写事实，也不转换成“原文未知”。
模型上下文投影仅去重来源、版本、原件 hash、片段全文及定位均相同的重复附件正文；保留最新全文，
较旧回包保留定位、读取范围、缺口及可恢复的工具调用引用。服务端原始回包和检查点不修改。
事件观察在后台写入结束后取得最终快照再关闭，保证最终正文与 `done` 不因旧快照而丢失。
加载及样本验收见[本轮记录](../reports/2026-11-09-attachment-analysis-optimization.md)。

模型在串行接口提出多个调用时，宿主先校验响应、调用身份、工具名、参数和预算。合法批次整体不执行，向模型反馈每轮只提交一步；相同错误在没有执行进展时终止。已尝试但未获准的月度指标随结果显示具体限制；同一指标、同一期间随后执行成功才消除该项限制。旧会话里的相同数值按指标身份分别展示。

普通对话不以 `business.analytics.execute` 为前置条件。构建当前查询目录前先核对该能力：没有能力时目录为 `[]`，仍执行既有身份、会话、来源、取消和期限检查；具有能力时沿原查询规则服务过滤 `can_execute`。模型上下文始终包含当前可执行目录。`fixed_monthly_query` 对目录外规则返回 `unavailable / AGENT_QUERY_NOT_AVAILABLE / side_effects:false`，不执行查询或生成文件；目录不代替实际调用时的 `require_query`、数据源绑定及行列权限。已绑定授权或来源失效仍终止任务，不能变成可修复参数错误。

复用原 Execution 工具字符串回包，在现有 JSON 中提供操作状态及 `next_action` 提示；候选提交和能力委托的文字回执改为 JSON。这里的状态属于单次操作，不能代替最终 Analysis/Delivery 结果：

| 工具观察 | 下一步语义 | 公开操作状态 |
| --- | --- | --- |
| `read` | 对照需求检查已读范围；足够则提交候选，不足则按具体缺口补读 | completed |
| `no_new_content` | 本次未增加已读片段；不重复相同读取，不证明整份文件没有该事实 | completed，保留读取覆盖信息 |
| `read_required` / `coverage_incomplete` | 补齐指定材料或缺少的需求内容，再提交 | blocked |
| `unavailable` | 说明当前不可用的条件或澄清目标，不猜权限、不换工具绕过授权 | blocked |
| `invalid_parameters` | 保留原诊断，修改合法参数后再尝试 | failed |
| `submitted` / `delegated` | 等待原核验或被委托能力的结果，不宣称答案或文件已经完成 | completed，注明仅提交完成 |
| `completed` | 已执行查询/写出；结果由服务器持有，不重复操作或编造值 | completed |

`next_action` 是宿主给模型的操作提示，不授予权限、不保证模型选择正确，也不是事实证据。工具声明、候选合同、核验、文件登记与下载检查均沿用原实现。业务指标仍只向主模型返回完成元数据；需要因果依据时不能把计数直接当作原因。

没有增加层间 DTO、SSE 字段、任务分类器、规划器或独立状态机；既有 `task_progress` 的 blocked 在前端显示为“暂不可执行”。旧 checkpoint 中的文字/JSON 工具回执按原记录读取，不迁移历史答案或复用未经核验的候选。过程展示只说明可见操作和结果，不展示模型内部思维链。

范围、受控验证及回退见[本轮设计与实施记录](../plans/2026-11-05-react-workflow-design.md)。这些变化尚未经本轮真实模型验证，也未由本轮重启共享 API 加载。

## 执行期限与调用计量（2026-11-03 批准变更）

2026-11-04负责人追加批准取消新任务固定300秒执行截止，以及附件核验的4096输出上限。新任务摘要 `deadline: null`，旧任务有限截止保留；前端和恢复接口均兼容。模型请求继续服从已发布模型和用途绑定的限制，资料许可到期、当前授权、版本和主动取消继续生效。活跃任务只续租本身份、会话、关联ID尚未过期的内存回合，不延长资料外发许可，不改变消息版本；停止/完成后停止续租，历史账本不改写。

2026-11-04接线补齐：公开任务摘要的`model_calls`仅要求非负，不再限定三次。41的18次主调用任务列表/详情已在独立实例只读验证从500恢复200，无新增模型调用。

Agent显式接收既有QueryEnvelope，仅将`request_context.received_at`和`query_input.timezone`写入模型系统上下文；首次值固化在原run journal，恢复不覆盖，无envelope时不另读系统时钟。日期不证明业务资料已更新，不能据到期日推断已续约或未续约。原完整envelope仍由legacy既有绑定消费，不向模型暴露身份/权限元数据。此接线尚未真实业务复验。

主循环不再按模型调用次数截断，也不以一个更大的固定次数替代原三次限制。`model_calls` 继续记录实际主调用次数，完整请求的预检、分析及核验传输继续分别计量。旧任务的有限 deadline、主动取消、当前身份与来源权限及版本绑定保留；恢复不延长原截止，失效结果不得进入答案或文件。图执行不能用固定节点数重新形成主调用次数上限。

这项授权改变的是主循环次数约束，不扩来源范围、不批准新外发请求，也不改变候选核验与独立语义修订规则。历史批次实际采用三次上限的证据保持原样；新行为的源码检查、实载和真实用户结果须分别记录，不能沿用旧批次宣称通过。

工具响应的参数语法错误或仅重复键错误继续作为“不可信、未执行”的诊断回到同一循环，要求模型重生完整参数；不替模型选择重复值，不自动清理字段。此恢复只适用于完整外壳与其它结构/数值策略均已通过的单次工具调用，详见 [模型接入合同](model_access_v1.md)。权限、版本、取消、期限和其它策略失败仍终止，不自动重发业务请求。

2026-11-12：`submit_attachment_analysis` / `revise_attachment_analysis` 的语法错误若全部键和值仍可完整识别，下一次既有模型调用只携带该未执行参数、解析错误和同一工具 schema，专门修复容器与分隔符，不再要求在整段分析对话中重写内容。每个失败提案最多进入一次这种精简修复，原调用预算、期限和无进展停止继续生效，不增加内部无计量重试。服务端逐个核对修复前后所有键与标量值的类型、值和顺序；增加、删除、换工具、修改数字或正文均拒绝。未闭合字符串、重复键或其它策略错误不进入该恢复。修复只产生未核验候选，仍需工具 schema、来源绑定、事实及覆盖核验；不能直接交付。原请求和已读证据留在任务 checkpoint，恢复不改变它们。模型响应的内部 `response_metadata.argument_syntax_repair` 标记该调用，无公开 API/SSE 改动。

`POST /api/chat` 保留原 ChatRequest 和 SSE DTO，响应含 `X-Agent-Run-ID`。同用户、会话和关联标识绑定同任务；原语义输入变化返回 409。重复请求观察已有执行，不重开查询。完整任务事件保留失败事实，聊天回放只返回当前尝试。

聊天页重新打开时，失败、中断和取消的任务留在历史中。会话历史将已失去进程执行者的关联提问显示为未完成。用户再次发送相同文本时使用新的关联标识。服务端接受新请求前，将失去执行者的旧任务封为失败并释放其关联的会话租约。聊天流收到已提交的失败事件即可解锁输入。

- `GET /api/chat/agent-runs?session_id=...`：本人会话的任务摘要。
- `GET /api/chat/agent-runs/{run_id}`：`bounded-chat-run.v1` 摘要、状态、时间、尝试、模型调用数、事件序号和文件数，不返回内部输入快照。
  仅在本人任务详情通过当前权限与原发布复验、当前尝试已完成、文档工具结果与 Supervisor 回执一致时，可附带 `knowledge_receipt`。其中 `selected_kb_ids` 来自实际执行的检索或全文工具所绑定的选库快照，包含未产生引用的目标。该字段不能证明路由排序、逐库命中或失败原因。
  `citations` 的每项仅含公开的 `citation_id`、`file_id` 和已授权的 `kb_id`。它们须同时匹配当前尝试已交付的知识引用、已固定的唯一文档归属及工具结果的版本血缘。无法核验时省略整个回执。事件流、历史 Citation、列表和内部证据合同不变，不返回私有版本、文档正文或未选中的授权范围。
- `GET /api/chat/agent-runs/{run_id}/events?after=N`：从持久序号之后观察，观察断线不取消执行。
- 初次流式 `POST /api/chat` 与上述观察入口使用 HTTP `X-Request-ID` 关联本次流的访问审计。已有 `start.request_id` 仍标识原聊天尝试。事件流在交付每帧前复核当前会话和该快照已绑定的权限及来源版本。若已发送响应头后发现会话失效、权限或来源版本变化，返回 `error`（`agent_scope_changed`）并关闭本次流，应用审计沿用该 HTTP 请求 ID。客户端将此错误处理为权限终态，清除本次流已呈现的部分正文、引用和交付数据。原任务状态仍由各自查询接口提供。
- 任务摘要的 `request_id` 取当前尝试的 `start` 事件，和不传 `after` 时回放的尝试一致。当前尝试尚未发送 `start` 时为 `null`，`run_id` 跨尝试保持稳定。
- SQLite 部署下，普通 HTTP 授权拒绝与观察流的终止审计先提交到现有 outbox，再尝试写入 JSONL。JSONL 不可用时，保留同一 HTTP 请求 ID 的待投递记录，后续 drain 继续投递。审计故障期间客户端仍收到拒绝，受保护帧保持关闭。
- `POST .../{run_id}/cancel`：取消后阻止后续动作，保留已发生的操作；不保证远端供应商停止计算。
- `POST .../{run_id}/resume`：显式恢复接口。有限原 deadline（若有）、当前会话 revision、当前授权及版本均有效时接续。过期、取消、会话推进或输入版本变化拒绝。
- `GET .../{run_id}/files/{artifact_id}`：当前授权与归属检查后，核对内容 hash 并下载。

固定查询仅接受当前获准 rule_id 与原接口允许的日期粒度；已验证业务结果不发送给外部模型。模型看到完成元数据，数值由服务器直接呈现。

附件写出参数为 `ExtractedTable`：sheet_name、唯一 columns、rows。每行 source_ref 必须是本次实际读取附件，或本次用户文本 `user-input`；quote 为原文，values 为对应 quote 的摘录、null 或既有 Office 未知值标记。无副作用参数校验失败返回具体条件，允许模型改参；权限、版本、预算失败终止。未知值统一为“待确认”，不作为事实。这不是自由编造或复杂分析的许可。

独立验收仍须验证真实模型选择、工具间数据依赖、改参、全文件内容、浏览器/历史与故障恢复；设计存在不代表通过。

### 已交付表格的筛行与加列

`revise_generated_table(edit)` 接入同一 Execution 工具循环，复用当前开关。`edit` 含 `base_ref`、唯一的 1-based 数据行号 `row_numbers`、`new_columns`、与行号及新列一一对应的 `new_values`，以及可选逐新列 `new_column_kinds`（`source_bound` 或 `supplementary`，默认空沿用来源核验语义）。模型不能重报旧单元格、改工作表名或重排旧列。服务器按原行序复制旧单元格、追加新列，保持原来源分类和工作表；建议新列显式加“补充建议：”并保留对应列语义，旧来源分类只说明旧内容。追加内容组成未验证候选，仍进入原 Evidence/Analysis/Delivery。混合内容规则见候选合同；旧事实不能借新增建议免于核验或变更来源类别。

基表只来自 Query Routing 已读取并校验的同会话所选助手结果 `agent_files`，不扫描运行目录或另读会话记忆。当前身份、会话、已完成运行、附件版本和文件 SHA256 均须重新通过；实际工作簿首业务表必须与持久化 columns/rows 一致，再与原候选逐格绑定。`read_attachment` 的兼容回包只含与本次同一来源绑定的可编辑 `generated_tables`；无原分析候选的旧查询/摘录表不进入此工具。原件及基表 hash 在继续执行、观察和下载时保持校验。基表改变、跨人/跨会话、未知基表、越界行或重名列均拒绝。

`read_generated_table` 可直接读取当前选中的已交付表，仍复用上述基表权限、文件与原分析行校验；不会向主模型重新发送原文。服务器可以复用版本不变且与实际已交付行对应的已读原文范围；缺少范围的行返回所需 chunk IDs，不能借此访问新来源。纯筛选只传行号，新增列与值可省略。续写正文仍提交未验证正文、不请求工作簿；补充建议与原文事实分开核对。显式引用历史分析或表格时使用同一历史目标及来源闭包，独立新任务不因旧表存在而进入编辑。

基表与修订按实际行数处理，选中行号须存在于当前获准基表；继续沿用最多 8 列、22 个候选组与现有请求预算。无可用基表时给出改用新建工具或澄清目标的反馈。关闭原 bounded-agent 开关恢复原入口，不新增第二条文件编辑或分析链。

普通附件分析可通过 `submit_attachment_analysis` 提交 [未验证候选](attachment_analysis_draft_v1.md)，由原 Analysis 独立核验，不把模型自由回答直接当已验证结果。可选 `sheet_name` 请求写出建议/分析表，原 `ExtractedTable` 摘录合同不变。记录按行核验，导出仅接受候选的已核验子集，列序与单元格必须一致，并恢复候选行序；改值、额外行、重复增行或全空均拒绝。部分交付同时发出 `AGENT_TABLE_PARTIAL_VERIFIED` 警告，并在 Excel 的“交付说明”表注明候选/通过/移除数量，不冒充全部建议已确认。源文件和表格血缘、当前授权、内容 hash、既有幂等控制继续生效。

将已核对的上轮分析转为新工作簿时，历史事实正文与补充建议同属转换输入，仍不直接充当本轮原文证据。若用户明确要求两种现有正式来源标签，提交在写文件前检查是否缺类；缺失时给可修正反馈。不得用编造记录填补缺类，也不能把通过标签检查解释为每项信息已完整承接。

纯文档候选若收到同请求、同 draft hash 的 `AttachmentDraftReviewV1`，宿主可在原范围内恢复同一 `create_agent` 检查点，至多一次提交 `revise_attachment_analysis(revisions)`。每项含规范候选零基索引、同槽位 `document`，可选 `source_chunk_ids` 修正原文选择；只接受同一 source_refs 下实际读取片段，保留所有未拒候选。模型拒绝修订、无变化或修订未完成时，保留原已核验部分并说明；权限、取消、期限及其它不可恢复失败保持失败。合并候选仍全部经过原核验，不缓存迁移旧 VerifiedClaim。

回包格式、完整性或截断失败和可定位的语义拒绝并存时，仅后者提供内容修订坐标，前者保留技术原因且不改变候选。复核仍走原核验。被拒文档确实缺少证据时，可用带 `gap` 的同源精确片段或字面查询补读，再选择实际返回的 ID；其他来源、宽泛重读及其他工具仍拒绝。首次已核验事实片段照常流出，最终只发布最后一版正文和 AnswerView；只有限制说明而没有核验内容时标为失败。`draft_revision_attempted`、review 与最新 draft 保存在原任务清单，重复观察不重做修订。

被拒候选可附原核验回包预算内的完整 `unsupported_summary`，描述具体不匹配或证据缺口。宿主将诊断交回原修订调用，要求对照已读来源。诊断不直接进入正文或公开进度。旧记录省略该字段时保留原 hash。

实际读取后自由回答若无法通过现有短答候选字段限制，原after_model将未交付的格式失败反馈给同一模型，要求调用既有结构化提交工具；不扩大短答字段、不把长正文直接当受信结果。每次调用仍记录实际用量并重新检查权限、取消和剩余时间，取消或到期即停止，不再因达到固定调用次数停止。正常短答复用一次验证所得候选，复杂叙述仍走原核验；原自由稿只保留在内部会话记录，过程区仅显示实际格式检查及失败说明。

已支持的DeepSeek非thinking工具协议在实际读源后、尚无候选委托或已完成操作时设置 `tool_choice=required`：模型仍自行选择补读、写出或提交候选，避免先写整篇未核验自由稿再消耗剩余额度格式化。初始闲聊、完成写入后的结束、原修订可拒绝路径及其它型号保持原选择方式；本分支不固定步骤、不提高预算、不新增工具或权限。该协议值由受管传输严格校验，不能把没有工具调用的响应伪装为成功提交。

## 按范围补读与完整执行记录

`read_attachment` 复用既有 parser manifest 和 structural chunks（沿用 Evidence 的 2000 token 分块目标）。短文本一次读全；每次正文以 4000 字符、32 个片段为限。若首个完整片段已超过字符目标，仍返回这一片段，避免反复空读，并明确返回 `read_chars` 和 `single_chunk_over_char_budget`；原核验输入预算不变。长文本返回已读 chunk、原文 locator、版本/hash、未覆盖数及有界索引（前 64 项，各 100 字预览）。`chunk_ids` 或 `query`（最多 200 字）选择补读范围，二者互斥。显式片段数量复用域 `READ_CHUNK_LIMIT=32`，修复工具旧声明8与实际读取额度32不一致；字符额度不增加。query仍是整串精确子串，不把关键词自动改成OR；无命中明确返回 `query_mode=exact_substring` 和省略查询直接读取的 `read_hint`，不改变零命中的事实。模型在 `gap` 中说明缺失内容、影响、目标与停止条件；索引预览不等于全文核对。每次读取重查身份、附件范围、原件与 manifest 版本，重复读的 `new_chunk_count=0` 用于决定停止，不能据此推断资料外的事实。

顺序读下一页可把 `next_chunk_id` 用作 `start_at_chunk_id`，不受首屏 64 项索引的限制；它与 `chunk_ids`、`query` 互斥。`cumulative_read_scope` 只统计本轮实际返回的解析文本，区别于先前证据的受控复用；索引、视觉内容或解析截断不能作为全文覆盖。摘录的 quote 必须落在一个已确认原文片段内。补读仍走同一 create_agent 循环和既有权限、取消检查。

模型侧的manifest读取回包以 `read_chunks[].text` 提供完整正文，不再同时重复顶层拼接 `text`。工具说明明确两种形状；无manifest的兼容来源仍使用原 `text`。内部 `select_attachment_read` 和服务器累积 `sources.text` 保留原行为，摘录、核验、引用范围、定位、版本及hash不变；进度消费者仍只读read_chunks和覆盖字段。旧checkpoint中的含text回包可照常读取，不重写历史。该变化减少重复输入，不代表已证明33坏JSON的成因或真实模型稳定提速。

同一 task_progress v2 可含真实 operations 和时戳，消息/历史只保存安全展示快照，不把内部脚本、路径、JSON或原始推理放进进度。所有 PublishedModelGenerator 的实际运输尝试在请求级 `total_model_measurements` 中登记开始和结束，包括历史预检、主循环、分析与核验；`model_calls` 仍特指主循环，未知 usage 不记作 0。剩余请求时间约束供应商 timeout，取消/到期/已关闭请求的迟到结果不得进入答案或文件。

本轮补充：任务摘要包含原 request_id。events 未传 after 时从当前尝试起点回放；显式 after 用于持久游标。错误起止事件保持相同 request_id，现有交付失败不能标成 completed。恢复调用携带实际 HTTP 请求以保留网络上下文；传输展示协商字段不改变原语义请求绑定。

月度工具兼容原起止参数，或接受至多四个 `periods[{period_start, period_end_exclusive}]`（两种形式互斥）；所有区间使用同一获准 rule_id，返回完整月份，可生成一个合并Excel。观察/下载重新核对已使用规则和附件版本，以及知识授权和被引用文档是否仍可用。前端下载只开放严格匹配的任务文件路径。

## 生成文件下载清单（2026-11-02）

启用本能力的流式入口可在 `start` 之后、`error/done` 之前发送 `agent_files`：
`{type:"agent_files", run_id, session_id, files:[{artifact_id, filename, url, sha256}]}`。
它只呈现服务器已登记的本轮文件，不增加事实或权限，也不冒充 Office Skill 执行。
清单包含 1–16 个唯一 artifact；标识仅允许 1–128 个 ASCII 字母、数字、下划线或连字符，
SHA256 为 64 位小写十六进制；filename 不含路径分隔符、冒号或控制字符。
URL 必须严格等于 `/api/chat/agent-runs/{run_id}/files/{artifact_id}`，拒绝外站、查询参数、片段及路径转义。

服务器将同一运行与会话绑定的清单持久化为 `structured_result.agent_files`，兼容 v1/v2 消息；
同轮重复清单必须一致。前端按原请求会话和响应 `X-Agent-Run-ID`（恢复时为所观察运行）校验，
在结构化回答旁独立显示清单，刷新后从同一消息恢复，不解析 Markdown 来推断文件。
旧事件及没有该字段的历史保持原行为；下载仍由既有端点重新验证当前身份、范围、版本与文件 hash。

## 私有运行存储 V2（2026-11-05，A10）

本节只改变 `AgentRunStore` 的磁盘组织，不改变 `bounded-chat-run.v1`、SSE、事件序号、恢复游标或权限。继续限定单 API worker；进程锁不能提供多 worker 所有权。

- 新 `state.json` 是显式 `storage_version="bounded-agent-store.v2"` 包装，包含不含 events 的原 state，以及 `event_journal={count,bytes,sha256}` 提交边界。
- `events.jsonl` 只追加事件。提交顺序为：验证旧事件前缀不可改写 → 写入新日志并 fsync → 原子替换小 manifest。读取只消费 manifest 声明的字节，校验 hash 和条数；已提交日志缺失、损坏或未知存储版本均失败，不伪装为空历史。
- 日志已写但 manifest 未提交的尾部不会被回放；下一次写入先截回已提交边界再追加，保留事件顺序，不重复接续。该保证以现有单进程锁、文件原子替换和 fsync 为基础，不代表所有硬件/文件系统的断电保证。
- 原单文件 `state.json` 继续读取，读本身不迁移历史。首次正常写入才把原 events 完整转为日志。`read/list/change/update/append` 对调用方仍返回原 state 和完整 events。
- 每个运行的 `summary.json` 只保存身份、创建时间及 manifest 文件签名。列表先筛小索引，再读取匹配用户/会话的真实状态并核对身份；summary 不作授权依据。旧记录或失效索引首次访问时从原 manifest 补索引，不自动迁移事件。派生索引写失败记录安全告警并回退读取原 manifest，不把已提交任务或可读历史变成失败。当前仍扫描小索引，尚未添加分页或分布式索引。
- 现有写调用只追加事件。对旧事件的删除、替换、重排或原地修改将明确拒绝，不能静默丢失恢复轨迹。完整 progress 事件继续保留，有限展示窗口不变。

只读容量检查必须给显式存在的目录，不读取默认应用目录、不创建新根目录：

```powershell
$env:PYTHONPATH='apps/api'
apps/api/.venv/Scripts/python.exe -m app.cli.bounded_agent_store --root '<明确的运行目录>'
```

输出仅为任务/事件数、状态、布局、最早创建时间和目录字节量，不输出材料、凭据、事件正文或用户身份。检查不修改文件。未批准业务保留期，因此本轮不增加自动 TTL、清理调度或删除任务/产物；知识库 Release GC 的授权和引用模型不适用于运行历史，不能直接复用为无差别删除。后续保留规则应先明确历史恢复、文件引用和跨运行基表依赖。

离线回退是可执行的 materialize，而不是让旧代码直接读取新包装：先停止此目录的所有写入进程，在仍具有 V2 读取能力的代码下，对需回退的每个确切 run ID 执行：

```powershell
apps/api/.venv/Scripts/python.exe -m app.cli.bounded_agent_store --root '<明确的运行目录>' --materialize-run-id '<64位run ID>' --offline
```

可重复给出 `--materialize-run-id`；执行前先校验所有指定任务可读。命令恢复原单文件 state/events，不删除日志或产物；随后才回退代码。`--offline` 是操作人确认，不是跨进程锁。活动但已停止进程的任务保持原状态，取消和恢复语义不重写。若重新运行 V2 写入，会再次迁移为追加布局。共享停止/启动继续遵守原授权，本轮只在临时合成目录验证此操作。
