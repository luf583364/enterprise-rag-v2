# Attachment Analysis draft v1

## 2026-11-06：按阅读任务组织交付

以用户明确的格式、顺序、篇幅及问题为准。核验覆盖时比对实际正文、条目、行与请求的输出约束；
单一事实应能直接找到值与条件，对比应能对齐对象，操作步骤应保留顺序与例外，总结应先说明主要内容。
外观偏好不作为事实判定或部分交付的理由。没有逐项比较的需求时，不因扩展名强插表格。
无格式约束的单份 DOCX 总结仅在原表行与候选引用相关，或原文以表格为主且未定向引用时，才补送原表节选核验。
若候选表题直接列出多个行对象、而本行只选了局部原文，提交工具至多提醒一次，可换用按维度命名的表题或显式补选证据。提示不改写候选，两种方式都须进入原有独立核验。

新生成的附件答案按最终被拒的候选逐项统计原因，区分未获原文支持、回执无效、超时等情况。保留限制编号、
来源绑定和原完成状态。正文保留全部已核验内容，默认收起重复的核验详情；历史回答不推算未保存的原因数量。

## 2026-11-05：按用户需求选择内容

栏目下限均为零，不再强制结论/概览/发现/建议组合；finding 可不带标题，正文或条目仍须非空。总候选、各类上限、来源、其余逐项结构、事实及需求覆盖核验保持有效。单独事实、总结或表格候选均可提交，但合法结构不代表任务完成。共享接线、顺序、版本和回退见[本轮决策](../decisions/2026-11-05-demand-driven-attachment-delivery.md)。下方历史叙述中的必填栏目和必填 finding 标题由本节取代，旧结果不重写。

## 2026-11-04：初次提交与修订的无损格式适配

2026-11-06：长文修订允许在同一 run、同一个 review 下分批提交被拒坐标。待补索引和行只进入私有检查点；补齐整组并重新核验前不得替换已交付答案。修表可显式补充同一来源、已读的证据片段；其它行的证据、原列和来源标注继续保留。重复无进展停止修订时，在运行仍获授权的前提下保留已核验的部分。覆盖回执中的候选清单可由实际核验的回答引用生成，显式旧清单仍须与引用一致。未限定格式的单份 DOCX 总结可将已读原表的表头和至多四行作为候选送审；与正文同样按项核验。

`submit`与`revise`复用同一`normalize_attachment_document_presentation`：结论或建议的标题、正文、单项列表及备注合并为同一候选正文后重新通过严格DocV2和原核验，保留所有文字，不修改槽位、来源或候选身份。多项建议仍须使用原draft级展开，单候选修订不得增加索引、遗漏被拒目标或改动已接受内容；过长/矛盾/未知字段继续拒绝。它修复41中反复猜格式的接缝，不替模型更正事实，也未完成新的真实业务复验。

本文件历史段落中的三次主调用/不得第四次限制已被11月3日用户明确取消的决策取代，原deadline、权限及全部核验继续有效；历史运行证据不改写。当前次数与恢复合同见[有界聊天API](bounded_chat_agent_v1.md)。

## 无已核验语义答案时的有限交付（integrated16 修复）

现有 `model_proposed_attachment_semantics` 的两个服务端 producer 只通过 `_candidate_claims` 生成内部 exact coverage 前提，模型不能自行提交这类 Claim。若已提出语义候选却全部被拒、仅这些 `exact_excerpt` 前提通过且没有计算或矩阵结果，Analysis 在封存 Verification 前添加既有 limitation 形状中的 `ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE`。Snapshot 保留原文前提、拒绝记录与来源绑定以供审计及原预算内修订，但它们不再作为语义问题的完成答案。

Delivery 消费此 Analysis 决定，只显示“当前已核验材料不足以回答该问题。”及其它必要限制，不输出内部原文前提、不提供据此导出的操作。它不据此声明全文缺失某个事实，也不接纳被拒候选。仍使用现有 limited/partial 形状，不新增 DTO 字段、调用、预算或权限；typed review 继续按原条件产生，修订后仍完整核验。明确摘录的 Structural/Targeted strategy 不触发该条件；有任何通过的语义文档或记录时，既有有用部分交付继续工作。

该不足结论单独绑定为 primary 单条 limitations 块，默认正文直接可见；其它限制保留原 secondary 块，可展开详情。前端复用既有单条限制展示，不根据业务字符串判断是否可回答，也不把 partial 改成成功或全文缺失结论。旧持久 view 不自动迁移。

本合同是模型提交的未验证候选，不是已验证分析，也不授予数据访问。对应类型为 `AttachmentAnalysisDraftV1`，Analysis 内部由 `AttachmentDraftStrategy` 消费。父级任务入口继续遵循既有 QueryEnvelope、ScopeGrant 与模型外发控制。

```json
{
  "schema_version": "attachment-analysis-draft.v1",
  "claims": [{
    "source_refs": ["att_..."],
    "record_set": {
      "title": "行动清单",
      "columns": ["主题", "行动建议", "具体做法", "来源类型"],
      "rows": [["表达", "坚持书写", "写信表达想法", "原文明确"]]
    },
    "statement_kind": "fact",
    "source_type_column": 3
  }]
}
```

- 单 claim 使用既有 `AttachmentDocumentContentV2` 的 `document`，或 `AttachmentRecordSetV1` 的 `record_set`，二者互斥。文档槽位决定语义：finding 为原文事实，recommendation 为补充建议。原文提出的方法也属于 finding，不应冒充新建议。
- 未验证输入允许无损格式归一化：conclusion 的 title/body/items/note 合成一段；recommendation 的列表逐项拆成独立候选，每条保留共同 title/body/note、原 audience/source_refs 以及该条 text/children/title/note。换行转为空格，随后验证原严格 document DTO。conclusion/overview 的冗余 fact/inference 分类均清除，始终由服务器槽位决定为 inference；finding 与 recommendation 的事实/建议冲突仍拒绝。归一化不授予内容可信度，所有文字仍进入原 ClaimVerifier；展开后仍受 22 个候选、12 条建议、原每字段长度和 Analysis 总预算约束。
- 表格 claim 明确声明 `fact` 或 `recommendation`。`source_type_column` 是用户表格的来源类型列索引；该列事实行必须是“原文明确”，建议行必须是“补充建议”。这些词是本版本来源语义标签，其他列名与内容由任务决定。结构验证只防标签自相矛盾，内容和来源关系仍须独立语义核验。

核验接线（2026-11-12）：Draft 的 `source_type_column` 校验成功后，宿主将其传入内部 record claim 的规范化文本，供核验器区别来源标记与原表数据列。该派生索引不出现在模型工具的 `record_set` 输入 schema 中，也不在 Draft 持久化结构内重复保存；旧的无索引 record claim 仍可读取。它只说明字段职责，不能豁免来源语义、事实或引用核验；不存在第二套引用映射。
- 混合列特例：record 可带 `supplementary_columns`（默认空、唯一且在列范围内的零基索引），对应每格必须以“补充建议：”开头且有正文。来源类型列不能标 supplementary。此时整体 claim 必须为 recommendation，原来源类型格仍保留“原文明确”或“补充建议”，其语义仅覆盖非 supplementary 内容；这些旧内容和新格内嵌事实仍须独立核验，不能把整行 recommendation 当作免责。生成表修改入口只允许给新追加列加此标记，不得重标旧格。空 metadata 的 canonical claim 文本保持旧三字段形式；已核验 View DTO 不变，明确前缀随真实单元格值保留到文件。
- 每组记录只有一种 statement kind；服务器按行生成独立候选，逐行核验与拒绝。输入至多 22 个候选组；每表和跨表均按实际行数提交，由 Analysis 的 Claim、输出、时间预算约束；保持既有每表 2–8 列、文本长度及 Analysis 总预算。文档候选沿用 1 个 conclusion、1 个 overview、0–8 个 finding、至多 12 个 recommendation；纯记录候选无需叙述槽位。
- 短答特例只允许整个 draft 恰好一个 conclusion，不强造 overview/finding。它仍是受前提约束的 inference，整段必须经独立核验；单独 overview/finding/recommendation 仍不满足文档合同。Delivery 仅在闭合 snapshot 唯一语义候选为已核验 conclusion、无被拒候选且无表格时省略完整模板占位，保留必要限制与引用。完整分析因拒绝而仅余结论不能借此隐藏降级。
- 模型不能提交 Evidence ID、权限、版本或受信前提。服务器只从本次已接纳的 `AnalysisInputV1.evidence` 中映射 `source_refs`，未知来源立即拒绝。来源和版本由现有 Evidence/授权链确定，历史引用不会自行恢复权限。
- 每个 claim 可带 `source_chunk_ids: tuple[ContractId, ...] | null`（非空、唯一、至多 256）。它是未验证的原文范围选择；服务器只匹配同 source_refs 的当前 `Evidence.content.chunk_id`，不能把模型 Evidence ID 当 chunk ID，未知/跨源/声明来源无选中段落均拒绝。未提供时保持原完整来源行为。宿主入口另负责限定实际已读 chunk 子集及版本；选择字段自身不授予读取权限。
- 表格可带 `row_source_chunk_ids`，按原行序为每行给出自己的片段列表；空值行继承该组原有选择。每个显式列表与原选择使用相同的已读、来源、唯一性和长度约束。旧草稿省略此字段，序列化和历史哈希保持兼容。来源标签拆组、修订、逐行核验及已交付表格的再次编辑均沿用原行绑定。显式修正某行的证据只替换该行范围。表格候选部分通过时，限制说明列出提交行数、通过行数和未交付行数；这些计数只描述本次候选。
- 整份附件摘要沿现有 read_attachment 顺序分页，累计进度按当前请求实际读取的可解析块计算。明确的单文件摘要或“总结所有附件”由宿主固定读取范围；其余表述可由工具在读取某份附件时声明 whole_document。进入全文读取后，宿主调度剩余页并逐页复核来源版本，读完后才允许提交候选。首页提供解析清单中的正文片段数、表数和表格行片段数；分页笔记仅作未核验的工作上下文。新解析 DOCX 的原生表格按所在段落位置进入清单，既有附件沿用绑定的解析版本与引用。解析截断仍沿原合同披露。局部问题保留定向读取。
- **附件回答完成标准（2026-11-06 修订）。** 允许用代表性引用完成全文摘要。对每份附件，Evidence 必须覆盖完整解析清单，且没有读取失败、遗漏或截断。当前版本的请求覆盖核验必须确认所有实质要求均有已核验内容支撑，交付还须实际呈现相应内容。满足这些条件且没有被拒主张时，只引用部分片段记为 `ATTACHMENT_CITATION_SCOPE_INFO`（引用说明），这一项本身不降级。其它会造成内容缺失的限制仍独立决定部分交付或拒绝。
- 缺乏上述证明时保留 `ATTACHMENT_SELECTED_RANGE_ONLY` 与原有降级规则。两种情况下都只给所选 Evidence 生成完整逐字前提；非空引用子集须在 snapshot 与输出中有对应说明，并通过逐引用的 hash、requirement 和完整 bundle 的 lineage、scope、catalog 校验。旧回答按当时保存的结果显示，不自动重新评级。
- 建议使用既有 `premise_bound_interpretation`。请求级 draft 从当前受控 Evidence 全文构建 `exact_excerpt` 前提，先逐字核验，再独立核验建议；纯建议记录无需额外制造 factual finding。服务器复制的原文前提属于证据输入，不重复计为新生成输出；规范化后的模型候选仍受原输出预算限制，所有前提仍计入 max_claims，并受原 Evidence、核验输入上下文及统一时限约束。默认旧策略仍使用短 coverage sentinel，该截断内容不能代替完整来源前提。
- 通过 `AttachmentFullTextAnalysisCoordinator.analyze(..., strategy=...)` 逐请求替换候选策略。handoff、ClaimVerifier、snapshot、output、Delivery 原流程不变，默认策略和其它请求不受影响。
- 宿主已有受控候选时，Chat 在现有 `attachment_capability` 专用路由请求上添加内部 `attachment_candidate_verification=True`。Query Routing 仍校验附件独占范围、业务标识、开关和授权，正常生成原 full-text Evidence 能力的 RoutePlan/ScopeGrant；不修改用户问题或已生成计划。该模式只表示进入已有候选核验接口，不能授予全文声明可信度；实际原文选择继续受 source_chunk_ids 和部分范围限制约束。无候选时保持原 targeted/full-text 选择；缺少专用能力上下文或 full-text 开关关闭则拒绝，不能隐式启用。
- `AttachmentDocumentProposalV1.records` 扩展为允许已通过前提约束的 recommendation 元数据。只有独立语义核验成功的 Claim 能转为 `VerifiedDataViewV1`。同 title、同列序、同 subject_refs 且合计不超过 32 行的已核验记录按提交顺序合并，每行保留自己的 Evidence ID；拒绝行不会混入。超过单个展示块容量时按原行序分页；展示分页不限制提交总行数。Delivery 对每个完整行组核对 Claim 原文、scope 和逐格证据；表块绑定全部原 Claim IDs，不把建议记录误当自由文本输出。

本合同不放宽 `ExtractedTable`，不改变 SSE、前端 DTO 或来源引用身份。表格落盘、下载、幂等和后续修改由已有交付与任务入口负责；本合同测试通过不代表三轮用户验收完成。

## 同一请求中的语义修订反馈

2026-11-12 修订接线补齐：记录单元格的拒绝诊断包含原文片段与位置，同一字段中其余通过逐片段核验的文字可作为修订上下文返回。所有片段、引用范围及关系检查先完成，协议或权限失败不产生这类保留提示。该提示沿用 `unsupported_summary`，不将局部通过升级为整行通过，也不参与 Delivery 组装。

`revise_attachment_analysis.record_revisions` 支持可选 `cell_updates[{column_index,value}]`，列索引为严格整数、零基、不重复且必须在原行范围内。提供该字段时省略整行 `values`，服务端从当前 draft 原样复制其余单元格。原 `values` 整行替换兼容保留；删除仍要求显式 `values=null` 且不含单元格更新，空操作不能被解释为删除。来源分类列、已有工作簿原始列、未拒绝行及来源访问边界与旧接口一致，替换或范围错误不修改 draft。新行值依旧进入整行事实核验和请求覆盖核验，没有自动补写未知或提前交付。未修改公共 API/SSE、引用或历史内容合同。

可选 `rejected_documents[].unsupported_summary` 保存同次核验返回的具体缺口诊断。它是非空字符串，在既有回包预算内完整保留。仅当拒绝 Claim 与候选文字和 Evidence 完整匹配时透传给修订，供宿主对照已读原文。字段无值时省略，沿用原 reason_code 行为。记录行诊断沿同一规则进入现有修订反馈。

Chat 与 full-text primary 接受可选内部 `attachment_draft_review_consumer`，只读接收 `AttachmentDraftReviewV1`：`request_id`、规范 draft 的 `draft_hash`，及 `rejected_documents[{candidate_index, slot, reason_code}]`。索引是规范化后的 `draft.claims` 零基索引。只允许 `ATTACHMENT_SEMANTIC_NOT_ENTAILED`；拒绝条目必须逐项匹配当前 snapshot 的 rejected Claim 规范 `claim_text` 与同源、同 chunk 的真实 Evidence 集合。没有拒绝、含权限/输入/时限/供应商等其它失败、或任一拒绝不能映射到 document/唯一原始记录行时，不邀请修订。反馈不含 Evidence ID、正文或推理，不从空 View 段落猜测拒因。

反馈在本次治理链完成 Delivery 校验后回传；回调异常明确转为 `ATTACHMENT_DRAFT_REVIEW_FAILED`，不当作供应商异常，不输出伪成功。宿主只能在原请求剩余预算与授权范围内修订明确失败的 document，保留其 source_refs 和未拒绝候选原字；可显式修正 source_chunk_ids，但仅限这些原来源在主循环已实际读取的片段，不能用索引中的未读内容或新来源。合并后的整个 draft 仍走原核验。本接口不自动重试、不增加模型调用/预算/权限、不缓存或移植旧 VerifiedClaim。复核时宿主可将既有 `verified_section_stream_version` 置空，避免重复发布第一次已交付且仍原字保留的 fact；最终只发布最终 AnswerView。

请求覆盖检查无法形成有效结果时，核验日志记录 request_id 和该次检查的 failure_code，供排查输入预算、服务或回包校验等不同原因。用户端继续显示覆盖未确认。



## Unique formal source-label column normalization (2026-11-03)

When source_type_column is absent/null in an unverified record candidate, the
existing before-normalizer may recover it only from a nonempty rectangular table
with exactly one column whose every cell is an existing formal source label.
No header spelling or document identity is special. The same formal-label map
and uniqueness check serve both supported input shapes:

- Without supplementary metadata (absent or an empty array), fill the missing
  column index. Preserve an explicitly supplied statement_kind; only a missing
  kind is initialized from the first row's formal tag. Existing continuous
  mixed-row grouping still assigns each group its original row labels. A
  homogeneous label/kind conflict still fails normal validation.
- With supplementary metadata, recover a misplacement only if statement_kind is
  also absent/null and supplementary_columns is exactly one strict integer equal
  to that unique formal-label column. Move the index and remove only the misplaced
  metadata before applying the same grouping.

Declared source columns, ambiguous columns, unknown labels, boolean/out-of-range
misplaced indices, nonrectangular/empty rows and multiple misplaced indices are
never guessed or overwritten. Existing guards reject invalid input. All values,
row order, title, columns, refs and selected chunks remain unchanged. The existing
22-group limit and Analysis budgets, Evidence scope, independent verification and Delivery
rejection remain mandatory. Labels classify unverified candidates, not truth.


## 记录行语义修订反馈（2026-11-03，本地已整合）

### 2026-11-12：事实通过但回答缺项的行

`AttachmentDraftReviewV1` 增加可选 `coverage_record_coordinates`，形如 `[[candidate_index, row_index]]`。默认空且序列化省略，旧反馈及哈希不变。它仅绑定覆盖核验中 `outcome=missing` 的实际 answer quote 所引用的已核验行，按原行文本、精确来源集合和 statement_kind 唯一匹配；不将整项要求涉及的所有行都开放，也不从解释句猜索引。缺失或多义匹配继续走已有段落修订/补充方式。事实拒绝与覆盖缺项保持不同集合。

同一 `draft_hash` 下，工具允许用 `cell_updates` 补充这些行，不允许整行替换。2026-11-12 revision 20 补齐全稿组织修订：覆盖核验可在原 `output` 比较中指出整组重复，并引用需要合并的现有正文/行；在原 `condition` 比较中定位标题导致的规定/建议归属错误。工具允许在这些明确列出的修订位置显式 `document/values=null` 移除重复项，先在现有位置保留独有信息；删除不提供替换来源，已有生成表格行仍禁止删除，未列内容不开放。合并后的全文重新核验事实和覆盖，丢失要求仍阻止完整交付，反馈本身不授权交付。来源标签、原生成表格的已有列和来源范围仍受原保护；反馈、待修订提示、选中原文及任务上下文投影保留这些坐标。修订操作记录使用实际提交/暂存的坐标，不再只记录事实拒绝行。

分句事实核验的内部 prompt 数据保留 `governing_unit_ids`，只按已有文档 title、item/children 结构绑定父级单元；批次调用同步加候选前缀，避免跨候选串接。核验在既有 `polarity_condition` 关系中对照标题及其管辖内容与来源的约束强度。该元数据不判断具体业务语义、不新增输出协议或调用，也不影响引用身份与 Delivery。转述材料建议和规定都是有来源的事实陈述，新增建议仍沿原 recommendation 核验语义。

事实核验区分原文明确的缺项与材料未能证明的值。原文显式否定信息供给时，按同一否定作用域内明确列出的字段核对，保留同字段的合法改写和并列项；未提及某字段或登记快照不能推导该字段无值。禁止推断句和有依据的未知继续按原语义核验。这些检查用于既有首稿及修订核验，不增加模型调用或公共协议。

共同条件的适用对象由全稿覆盖核验检查：条件只出现在一行，不自动覆盖其余适用对象。生成与修订可选择明确适用于该对象组的共用段落，或在各适用行保留条件；不要求重复排版。覆盖回执在既有 `condition` 比较中报告丢失的条件、对象和答案位置，并引用受影响行的现有身份字段，以进入上述有限行修订。独属于某一对象的条件不扩到其它对象。沿用原 schema 和独立事实核验，不从前端或确定性文本规则猜测业务适用范围。

复用 `AttachmentDraftReviewV1` 与原内部回调，新增可选 `rejected_records: tuple[AttachmentDraftRejectedRecordV1, ...]`，默认空且序列化省略，旧 document-only payload/hash 不变。每项为 `{candidate_index, row_index, reason_code, unsupported_summary?}`：两个索引均严格整数、零基，分别指向**规范化后** draft.claims（0–21）及该 record_set.rows（0–31）。来源标签连续分组可能使规范化坐标不同于原模型 raw JSON；宿主必须使用 review.draft_hash 所绑定的保存 draft。坐标唯一，同一候选不能同时为文档和记录，两个拒绝集合至少一个非空；rejected_documents 仍是必填字段，record-only 时传空数组。

Analysis 投影用每行完整 canonical record claim_text（含原 title/columns/supplementary_columns）、statement_kind 及精确已选 Evidence 集合匹配真实 Snapshot rejection。所有拒绝必须为 ATTACHMENT_SEMANTIC_NOT_ENTAILED，未匹配或多义均不邀请修复；不能从最终表缺行推断拒因。重复完全相同的记录虽有独立 Claim IDs，现有闭合 artifact 不包含原行位置映射，因此出现多位置同键时保守不邀请修复，不能猜测已通过的副本。

执行方可在原剩余主循环预算内修正被拒绝行，必须逐个对应全部反馈坐标，不允许删行隐藏失败。仅替换同列数 values；保留 kind、来源类型标签、title、列顺序、supplementary_columns、source_refs、source_chunk_ids 以及全部未拒行。record 的来源范围不通过修订更新，避免同组接受行被改变。基于历史文件的表格编辑额外保留原基表列值，修正仅限原工具授权的新增格。source_bound 与 supplementary 的列级语义不在此接口中转换；错误选型可能仍只能交付明确部分结果。

合并后的整份 draft 重新经过原 Analysis/Evidence/Delivery，不缓存接受结果、不直接信任来源标签、不增加模型/核验阶段或预算，不放宽权限、原文摘录或核验要求。实际内部调用方为 `attachment_draft_review` → `AttachmentFullTextPrimaryRuntime.run` → `chat_service.run_chat_stream` 回调桥 → `BoundedChatAgent` 的既有修订工具/原执行循环。无新增公共路由或 SSE 字段，也不改变 shared View DTO；主循环接线由主任务另行验证。

宿主复用 `revise_attachment_analysis` 工具。文档和记录行可分批修订，合并提交时须覆盖服务器反馈的全部目标。对于所有行均被退回的新表，`record_revisions` 可通过 `table_title` 修正缺少证据的表标题；各批次须使用一致的新标题。已有工作簿或含通过行的表保留原标题。修订反馈可附带所选片段前后本轮实际读过的相邻文本，限一次读取的字符预算；只有显式选入候选并经过核验的片段能支撑交付。修订仍受 22 个候选组、字段长度与 Analysis 预算限制。已读来源会在调用和交付前重新检查；核验失败或取消时不导出未验证文件。

修订阶段、原 review 的请求身份和替换后的工具反馈持久化在原 run journal。恢复沿原 checkpoint：缺少反馈时补入同一消息，已有反馈或待执行修订工具时恢复该节点；修订已落盘时直接进入原核验，避免重复执行工具。恢复仍声明修订工具并保留仅修拒绝项的守卫，新传输请求身份不改绑原 review，原 deadline/3 次主调用不重置。三个中断点、旧格保护、失败/取消及相邻路径的最终定向回归 87 项通过（`record-repair-integrated-33-complete.xml`）；另保留根 `.env` 已开启而旧断言要求关闭的已知差异。测试使用替身与故障注入，不代表真实模型已正确修复或恢复了遗漏建议。


### 2026-11-03：转换输入中的已显示建议正文摘录（本地待验收）

ChatModelSources 在同一次已读、通过actor/content hash/recipient校验并按闭包裁剪的history内，只查看最近complete助手。仅相对输出请求、目标无agent_files且无新显式资料范围时，验证既有AnswerView V1/V2完整hash，按key_findings顺序复制statement_kind=recommendation且text精确包含于该message.content的正文。只读 `transformation_recommendations: tuple[str,...]` 不去重、不解析Markdown、不重建DocV2/受众、不扫描旧目标；缺旧View/未知profile/hash无效时保留原safe_history、摘录为空。历史选择去掉目标时摘录不再暴露。

这是body excerpts，不是新事实、源文件证据或独立建议清单完成判定。受众、限制和原始语境仍以完整先前答复及当前用户要求为准。现有模型来源作用域不扩，已有表格目标不提供摘录，原三轮后续仍需同版本真实验收。没有新增DTO、模型调用、记忆读取或开关；回退仅移除本次只读投影与其消费桥，保留既有history/source及权限机制。
