# 请求级附件候选复用与建议记录

## integrated17：同次核验补齐覆盖信息并前置建议语义

真实 missing 的主循环只读 8/25 块，独立核验却未收到这些数量，只见选定正文和文件名，最终支持了全文缺失断言。另 R3 的明确补充训练方案被以“原文未有句式、字数和周期”拒绝。后者不能证明提示顺序是唯一原因，但现有建议规则位于大量事实检查之后；本轮仅修输入信息与既有规则的表达顺序，不增加审核、模型或预算。

`AttachmentSemanticEntailmentVerifier` 将已有受控 Evidence bundle 传给私有 prompt 构建，仅按选中文件及相同 source_content_hash / manifest_hash / chunk_manifest_hash 统计去重块数。私有 `coverage` 表提供 selected_chunks、available_chunks、unselected_available_chunks、evidence_kinds、reported_source_truncated、reported_execution_coverage；不序列化未选正文、其它文件名、内部来源哈希或位置。全选可用块不证明原文件解析完整；targeted 命中不是穷尽；执行 coverage 状态属于可能跨文件的执行 manifest 集合，绝不把 payload.total_chunks 当单文件总块数。直接私有 helper 未给 bundle 时可用/未选数为 null，不伪造完整性。

按既有 statement_kind 前置建议任务说明，删去后部重复段：明确提出的相关新方法、频次、阈值和完成标准无需原文已实施或规定；原来源标签、嵌入事实、实际负责人、义务、政策与保证继续严格检查，mixed supplementary_columns 不改变其它旧格来源性质。原 supported/evidence_ids 准入、可选 unsupported_summary、旧两字段判决兼容及 8000/512 token 上限不变；新增元数据照常计入输入预算。

仅修改 verifier 与相邻离线测试。137 项通过，证据 `docs/reports/agent-comprehensive-20261102/evidence/verifier-coverage-and-advice-regression.xml`，包含 8/25、跨源/版本/去重、截断与全部可用仍不代表完整、targeted、fact/inference/recommendation/mixed、旧判决兼容和原输入预算。测试证明同次请求接线及严格判决边界，不证明真实模型已改正两个语义错误。回退撤销本节私有 coverage 与规则重排，不改变公开 DTO、运行权限、已有 no-semantic-answer 限制或其它已授权修复。

## integrated16：内部原文前提不代替被拒的语义答案

真实 `evidence/dsh-comparison-integrated16-missing-ui-*` 显示：仅阅读 1–7 与 25 块后，候选断言全文不存在所问年份记录，独立核验合理拒绝；其服务器生成的 exact coverage 前提却被既有 exact-only Delivery 当作“已验证原文片段”大量输出。用户未得到直接的不足说明。这是可交付性判断缺口，不是放宽缺失事实核验的理由。

按本轮授权，仅修现有 Analysis→Delivery 的限制状态。`ClaimVerifierV2` 在封存前使用受信 strategy_kind、候选 verification_mode 与实际通过/拒绝集合判定全部语义候选失败、只余内部 exact 前提；两个 semantic producer 的 exact Claim 均由 `_candidate_claims` 生成，模型不能提交；fact-only records 同样覆盖，不以文本、年份、文件名或 Claim ID 前缀判断。增加稳定 limitation code `ATTACHMENT_SEMANTIC_ANSWER_UNAVAILABLE`，Output Adapter 映射用户说明；Delivery 消费该 code 抑制原文前提正文及其导出动作，仅显示当前材料不足以回答及必要限制。Snapshot/review 仍保存完整证据和拒绝，原预算内合法修订不被阻止。

无新 DTO 字段、前端事件、开关、模型调用、权限或预算；结构性摘录及仍有通过语义结果的部分文档/表格不受影响。回退仅撤销本节对应的 limitation 判定、消息和 Delivery 选择规则，不动原证据核验或先前修复；不建议退回已知会把内部前提当答案的行为。离线验证采用实际 missing 候选/选定原文及其公开拒绝结果，走真实 coordinator→snapshot→planner→projector，另验证合法修订、正常摘录、fact-only records 全拒、两行表成功而附加概述失败的代表性场景（不声称重现未知 C14 原候选）。真实内容质量仍须与模型复测区分。

## 补充授权：逐行部分交付与整请求模型统计

负责人后续明确要求保留有用部分结果。draft 中每个 record_set 现按原行序拆成独立 Claim，保留原标题/列/单元格；重复行获得独立 occurrence ID，不被候选去重删除。元数据 records 上限调整到既有总行预算32，实际候选仍受原 Analysis claim/token/time 总预算约束。逐行 supported 才进入原合并与 Delivery；同组一行失败不会删除其他行。新集成用例 good/bad/good 保留两条 good 并明确 partial；相关83项测试通过。导出子集的明确说明及多轮编辑由任务入口接线。

整请求统计沿既有 `bounded_agent_online.execute` 的请求上下文启停，覆盖 invoke 内历史预检及后续流中的 Analysis/核验；复用 `observe_stage`，不新增模型阶段。PublishedModelGenerator 的 generate/complete/tool-turn/stream 运输入口记录 `total_model_measurements`，按 call_id 从 running 更新到 finished，避免取消时漏计在途请求。每项只保留用途、操作、模型标识、主循环/下游角色、时间、状态、供应商实际 token 数及 finish reason。未知 usage 不记作零成本，不保存 prompt、答案、推理文本、地址、授权头或密钥。原 `model_calls` 仍是主循环预留次数，上限3不变；完整用量读新列表，不能将其与主循环计数相加。

现有整请求 deadline（最多300秒）与阶段预算保留，运输 timeout 同时受请求剩余时间约束；HTTP前、完整响应返回及每个流帧交付前检查 scope。关闭请求后，已复制上下文的后台线程仍会拒绝迟到内容；迟到统计只能更新同call_id记录，不能改变 cancelled/failed任务状态或写入答案/产物。80项 provider/完整scope/online生命周期回归通过，包括在途未知usage、线程隔离、超时、迟到拒绝和终态不反转。覆盖范围是当前发布模型适配器的四个入口；未把历史缺失数据补写成实测，也未宣称未走该适配器的旧直连实现已被统计。

## 真实 final2 第二轮：Delivery 记录合同接缝

`evidence/dsh-comparison-final2-2-model-wire.json` 显示原文事实 7 行和补充建议 3 行的两次独立核验均 supported，但 Delivery 返回 `DELIVERY_ATTACHMENT_RECORD_NOT_VERIFIED`。旧 planner 只匹配 fact 且要求一张表严格等于单个 Claim；既有实现也只遍历 finding 生成附件表，因此请求级 recommendation records 和同标题逐行 Claim 合并表均不能正确交付。

共享 Delivery matcher 现只接纳独立核验成功的 fact/recommendation，逐个完整行组匹配原 Claim 的标题、列、行值、subject scope 和每格 Evidence，不允许裁剪 Claim 中的行或改变来源标签。合并表绑定全部匹配 Claim IDs；记录建议通过 data_table 呈现，不再作为 JSON 叙述重复呈现。Analysis 合并同时加入 subject_refs 键，避免跨附件合并。所有内容仍来自既有已核验输出，未增加外部 DTO 或第二编排链。

新增真实 Analysis coordinator → Delivery coordinator/planner/projector 集成测试覆盖不同标题分表、同标题事实/建议并表、独立核验拒绝，以及重算 view hash 后篡改单元格、来源标签和 Evidence 仍被拒绝；含旧合同回归共 82 项通过。真实第三轮的补充建议组是模型返回 unsupported，不属于此 Delivery 缺陷，不据此放宽独立核验。

## 真实 final 首轮：候选展示格式兼容

`evidence/dsh-comparison-final-1-model-wire.json` 显示 read 后两次 submit 均被输入结构拒绝，随后达到既有模型调用上限；该轮没有已交付分析。第二个候选已修正 statement_kind，但 recommendation 仍同时提供 title/body/audience。未验证 draft 入口现将 conclusion/recommendation 的 title 原字并入 body；与 slot 一致的冗余 statement_kind 规范化 None，矛盾语义仍拒绝。没有放宽最终 verified document DTO、改变预算或免除标题文字的事实核验。

完整真实第二候选本地重放通过（11 claims，全部标题和正文内容保留）；第一候选错误指定 conclusion/overview 为 fact 仍被拒绝。新增实际截取样例、矛盾 kind 和归一化后长度上限测试；相关 draft/wiring/coordinator 共 31 项通过。测试只确认输入兼容，未宣称候选里的组织角色或事实均可通过真实语义核验。

## 真实修后第二轮：纯建议表前提绑定修复

`evidence/dsh-comparison-patched-2-state.json` 留下了 3 行纯 recommendation 表候选；对应 model-wire 仅有 read/submit 两次调度调用，没有独立语义核验调用，最终未形成表。真实服务日志未保留细分拒绝码，因此不将后续本地诊断码冒称真实日志内容。

使用同形态的长正文＋短段证据，在原实现上确定性复现 `ANALYSIS_PREMISE_EVIDENCE_MISMATCH` 且语义核验调用数为 0：附件引用映射到全部证据，但通用候选器只把不超过 256 字的完整短段直接用作前提；长段的截断 coverage sentinel 不足以成为完整前提，纯建议表又没有 finding 来补齐。

请求级 draft 现在明确请求完整源文的 exact_excerpt 前提，仍逐字核验，再进入同一独立语义核验。仅候选器可选参数改变，默认旧策略继续保留短 coverage；不取消前提匹配、不把截断内容当全文、不让模型生成受信前提。完整源文也计入原输出预算，超预算明确拒绝。长短混合支持/拒绝对照均已确认真的调用语义 verifier；拒绝候选仍不会成为 data_table。真实修复后效果由主任务再次运行确认。

## 独立核验提示的补充边界

同题 ds-flash 真实记录 `docs/reports/agent-comprehensive-20261102/evidence/dsh-comparison-dsflash-authorized-1-model-wire.json` 中，面向“文件整理者”的普通补充建议被拒绝。响应只包含核验结果，没有拒绝理由，因此尚不能确认该次拒绝的具体原因。源码提示确实同时要求建议接收者必须出现在原文、禁止新增期限/阈值，并要求表头全部来自原文；这些无条件要求与普通补充建议、用户要求的分析表列结构存在语义冲突。

本轮仅澄清既有 fact/recommendation 区分，不新增 DTO：用户、读者、文件整理者可作为通用建议接收者，但不能声称其是原文指定负责人或拥有业务权限；明确提出的练习频率、完成标准可以是补充建议，不得改写为既定承诺、政策期限或事实；用于组织分析的列标签不必来自原文，但每格事实、行列关联、原文明确/补充建议标记仍须核验。解释原始数据表时，字段含义、单位和分类所需表头仍必须有证据，不能猜测缺失字段。

新增成对样例覆盖普通建议与虚构指定责任、分析输出列与伪造原文要求；测试使用受控核验响应，只证明提示和独立判决传递，不证明真实模型语义准确率。相关 98 项 strategy/verifier/draft/wiring 测试通过；真实同题复测仍由主任务执行。

状态：本轮负责人明确授权的通用任务编排修复实现；尚待主任务整合与真实验收，不构成发布或切流。

## 证据与问题

`docs/reports/agent-comprehensive-20261102/evidence/dsh-comparison-agent-1-state.json` 记录了附件读取后的模型候选；原有界入口又调用附件分析重新生成，首候选未被复用。第二轮建议整理被严格摘录合同拒绝，说明“原文摘录”与“已有分析及补充建议”需要不同语义，不能简单放宽原摘录校验。

## 决定

在既有 AnalysisStrategyPort 增加一个请求级实现 `AttachmentDraftStrategy`，输入采用 [attachment-analysis-draft.v1](../api/attachment_analysis_draft_v1.md)。模型只能引用附件，服务器从当前受控 Evidence 映射真实证据；候选继续经过原 ClaimVerifier、snapshot、Analysis output 和 Delivery。`analyze` 的可选 strategy 参数只影响当前调用，不修改共享 coordinator 的默认策略。

原文方法属于 fact/finding，新增建议属于 recommendation。纯记录可提交 fact 与 recommendation 两种同构行组，由原独立核验产生 verified data views，同列记录稳定合并并保留行级证据。既有 `ExtractedTable` 摘录合同保持不变。

本次扩展的是 Analysis 内候选协议与 Analysis→Delivery 记录的允许语义；Delivery 仍只排版和导出已核验单元格，不能新增事实、计算或来源。运行接线由主任务完成，沿用 `FF_V2_BOUNDED_CHAT_AGENT_V1` 的既有边界，不新增独立能力开关；共享默认状态和发布门禁不变。

## 验证与回退

新增测试覆盖来源越界、禁止模型伪造 Evidence ID、预算、事实/建议语义、请求隔离、拒绝候选及混合表格的拒绝行和顺序。旧附件 strategy/coordinator/Delivery 回归同时运行。切回默认策略即恢复原行为；主入口关闭既有有界开关仍走既有路径。没有变更数据库结构、外部模型接收方或数据访问范围。

本 ADR 只说明该子模块设计；父任务仍须完成源码接线、真实模型、Excel、历史与浏览器验收。

## integrated-1：候选排版与已核验布局解耦

真实 `dsh-comparison-integrated-1-model-wire.json` 的两次提交都在独立核验前被布局拒绝：第一次含 conclusion/overview 的冗余 fact 分类、结论 note 和建议列表；第二次已拆建议，结论仍含 title/note。单段错误不能归因于换行本身：实际严格 DTO 对 conclusion 的 title/items/note 触发同一错误文案。保留失败，不靠增加主循环调用预算恢复。

本轮授权内仅调整未验证 draft 边界：conclusion 全部文字归一为段落；recommendation 列表逐项展开，共同介绍与限定随各项保留。conclusion/overview 的模型 fact 标签清除，由服务器保持既有 inference 分类；事实/建议冲突、未知来源与来源标签矛盾继续拒绝。归一后仍通过原严格 `AttachmentDocumentContentV2`，展开后的候选数、建议数、字段长度和 Analysis 总预算均不增加；没有改变已核验 DTO 或 ClaimVerifier。

从真实 wire 只截取两份公开工具参数作为回归夹具，不保存 prompt、隐藏推理或凭据。两份完整候选各归一为 13 个文档候选，其中 6 条建议；逐字段断言文字保留，未知来源仍不能进入策略。与现有 coordinator→Delivery、防篡改和部分行拒绝用例合计 88 项通过。真实模型内容质量与三轮用户验收仍由后续运行确认。

## integrated-missing：已读材料的短答候选

真实末答已明确缺少 2025 实际记录并停止补读，但入口继续转默认附件重生成。按本轮授权，入口可把已读来源上的非空末答作为一个未核验 conclusion，复用现有请求级 draft；本模块只允许这一单候选形状，不放开其他残缺文档形状。原 strategy 仍绑定本次真实 Evidence、构建逐字前提，并对整段执行 premise-bound inference 核验，不能把自由回答当作受信事实。

Delivery 复用既有 summary：闭合 snapshot 唯一语义候选为已核验 conclusion、无被拒候选、无表格时不生成 overview/建议占位；必要限制和引用继续呈现。通过查看 rejected_claims，完整分析被拒到仅余结论仍保持原降级模板。没有新增 DTO、能力开关、第二编排链或模型阶段。

真实末答 866 字仅提取可见内容作夹具。使用控制核验判决的 coordinator→Delivery 测试覆盖整段进入核验、通过后简答、拒绝后不泄漏、完整模板降级，以及其他残缺槽位拒绝；相关回归 94 项通过。这证明接线与拒绝控制，不能证明该历史回答事实都成立，例如工具权限列表等上下文未必属于附件 Evidence；真实核验仍可拒绝，不能为得到停止结果而放宽规则。

## integrated2-readgap：纠正输入前提重复计输出

实际短答在 draft strategy 报 `ATTACHMENT_DRAFT_BUDGET_EXCEEDED`，尚未调用下游核验。核对 `analysis_candidates_v1.md` 第 5 节，`max_output_tokens` 是后续交付输出预算，不应把服务器复制的既有 Evidence 全文前提当作新生成输出重复扣除。此前本 ADR/草稿合同中“完整前提计入输出预算”的实现判断在此纠正。

最小修复只改请求级 draft strategy：对规范化后的模型候选正文计输出 token，服务器 exact_excerpt 前提保持全文、逐字核验、继续计 Claim 数；不扩大 8192，不改 Evidence 输入范围、验证器输入上限、供应商上下文、统一期限。候选确实超输出预算继续拒绝。长来源加短结论的 coordinator→Delivery 测试与实际核验器输入超额对照均通过，相关回归 96 项通过。

后一道真实 `AttachmentSemanticEntailmentVerifier` 默认输入上限仍为 8000，container 两入口未覆盖。超大输入仍在模型调用前明确拒绝；这次修复只解决误计输出，不声称长全文已经能通过真实语义核验。需要缩小引用范围时必须绑定当前受控 Evidence 的真实片段，不能用短摘录冒充完整前提或扩大任何预算。

## 已读原文范围选择及显式部分交付

按本轮授权新增 draft 可选 `source_chunk_ids`，只作为同来源当前 Evidence 的稳定原文段落编号选择；不允许空数组、重复、未知、模型 Evidence ID 或跨来源编号。入口负责把实际读取范围和版本封口，Analysis 再映射真实 Evidence，未选择调用保持原行为。完整逐字前提只为选定 Evidence 并集生成，原核验输入 8000、输出、Claim 和时限预算不变。

集成测试发现旧 Delivery 要求 snapshot 引用等于整个 bundle，会拒绝已核验子集。本次最小扩展为非空子集，并继续逐引用核对 hash/requirement 与整 bundle 授权、版本、scope、catalog。原版本把范围小于 bundle 的回答标为 partial。2026-11-06 负责人修订了状态判定：全文读取、需求覆盖、事实核验与内容呈现均通过时，允许以非空引用子集完成回答；子集仍须在 snapshot 和输出中明确说明。详见[附件回答完成标准](../api/attachment_analysis_draft_v1.md)。

相关 103 项回归通过：长全文触发实际核验器输入预算；选定一段进入同核验器（受控 completion）并完成 coordinator→Delivery；未知/跨来源/伪 Evidence ID、篡改已选原文即使重建 bundle hash、缺少范围披露均拒绝。真实模型与宿主已读范围绑定仍由主任务整合验收；没有新增编排链或放宽事实核验。

## integrated6-missing：已读候选的路由意图

真实候选已读取 1–7 与 25 段并形成“不能确认 2025 实际值”的短答，但专用附件分支再次按原问题选择 targeted retrieval，随后 Chat 的 `ATTACHMENT_DRAFT_FULL_TEXT_ROUTE_REQUIRED` guard 拒绝，未进入 verifier。该 guard 不能直接删除：targeted runtime 的 Evidence 合同是实际召回片段，现 draft adapter 消费的是完整提取后按受控 chunk 选择的 Evidence；二者不可偷换。

本轮最小接线在已有专用 Query Routing 分支添加服务器内部 `attachment_candidate_verification` 意图。仅有 draft 时由 Chat 传入，经 RoutePlanService 到 GoalRoutingService；必须同时有 attachment_capability、现 full-text 开关与原附件范围检查。该分支正常选择既有 Evidence/Analysis 入口并产生授权计划，保留原用户 query，不改已有 RoutePlan、不扩附件、不开新能力。无 draft 的普通问题保持 targeted/full-text 原选择；混合知识库/业务标识、禁用开关或无授权不绕过。

3 个运行源码文件为 chat_service.py、route_plan_service.py、goal_routing_service.py；不改 targeted runtime 或 verifier。真实 missing 原 query 的本地回归确认旧请求选 targeted，新内部意图选原 full-text 能力并保留原授权附件；相邻 fake 接线、全部 GoalRouting 与 draft 拒绝控制共 178 项通过。候选包含“全文没有 2025”等可能超出实际已读范围的声明，仍由既有独立核验判断，不能把路由恢复等同语义支持或业务验收完成。

## integrated7：旧事实列与新增建议标准的混合语义

真实确定性投影已保留旧表，但整行 fact 合同使新增完成标准只能写“原文未给”。按用户本轮授权，内部 record profile 新增默认空的 `supplementary_columns`；生成表编辑输入可为每个新增列指定 `source_bound | supplementary`，服务器只给追加列计算索引并添加“补充建议：”前缀，拒绝空前缀正文。旧格、旧来源标签、列序和已有补充列语义均保留，不能由模型重标旧列或来源列。

混合行整体用 recommendation 进入原 premise-bound 独立核验；来源类型格只说明非 supplementary 的旧内容。核验提示明确：原文明确的旧格依然须有原文支持，新增建议可以提出练习频次和完成标准，但新旧所有格中的虚构事实、已有义务或负责人均不可免责。完整 claim 文本含列语义 metadata，逐行核验后才转为既有 verified view；新列显式前缀作为值保留，未增加公共 View DTO。

空 metadata 的旧 canonical claim 文本不变，预算、权限、输入范围和发布开关不变。回归覆盖旧 fact/旧 recommendation 加建议、二次追加、篡改旧列/来源列标记、空前缀、原 canonical、原文虚构义务候选被独立判决拒绝且不进入 Delivery。真实模型判决仍由后续联合复测验证，不能把受控 completion 的测试判决当成模型质量证据。

## integrated8：把真实语义拒绝交回原候选循环

原首轮概览已选全文，仍因不受支持的内容被拒；原调度循环在 submit 后退出，无法使用剩余预算纠正。这次在用户授权的候选复用范围内，添加内部只读 `AttachmentDraftReviewV1` 投影，经 primary / Chat 的可选 consumer 回给同一请求宿主。投影复用 snapshot 的拒绝事实及唯一来源映射谓词，不从 Delivery 占位或自由文本推断。仅完整匹配的 document 语义不支持可修，其他拒绝保持原失败/部分交付，不进入修订。

宿主限一次、使用现有剩余主循环预算的修订由原执行循环承担；未拒绝候选原字保留，拒绝候选可替换 document，并可显式重新选择同一来源已经实际读取的 source_chunk_ids。integrated9 真实执行发现原候选只选标题却写正文，固定该错误选择会令合理修订继续缺依据；因此允许修正已读范围内的选择，不新增读取或来源权限。整个合并 draft 再次通过原 Analysis/Delivery，不新增规划器、旁路核验、全局策略修改或独立开关。已验证事实的首次中间事件可保留，复核关闭本次 section stream 防止重复发布，最终仅最后 AnswerView 为终态。API 文档详见 `docs/api/attachment_analysis_draft_v1.md`。

## integrated10：关系与全局缺失断言的核验澄清

独立审读发现，即使整轮 verifier 返回 supported，候选仍可把原文两组并列概念新增为“分别”对应，或把缺乏研究验证扩大为没有任何数据。本次仅澄清已有 `AttachmentSemanticEntailmentVerifier._verification_prompt`：关系方向和逐项映射须有明确依据，不能依靠邻接、排列或通常理解补关系；缺失断言须核对缺失对象与覆盖范围，区分数字/举例与研究统计/验证案例，不从所选片段擅自断言全文缺失。

实际共享调用方是 container 中 full-text 与 targeted 两个原 Attachment Analysis coordinator；三类 statement 的嵌入事实以及记录格均适用。未增加审核阶段、模型调用或规则分支，保持原 outcome/evidence_ids 严格响应、证据别名恢复与原预算。定向检查只证明规则进入真实序列化请求、原候选/证据不被改写和接口未变，不把受控返回当真实识别准确率。模型实际质量由随后一次授权真实请求独立检查。

## integrated13：同次核验的可选具体缺口反馈

真实拒绝响应只有 unsupported 与空引用，原修订无法知道具体哪项概括缺少依据。按本轮授权，在原临时附件 verifier 响应中增加可选 `unsupported_summary`（trim 后非空、≤200 字符），仅描述可公开的具体不匹配或覆盖缺口，不索要或存储隐藏推理。旧两字段响应仍兼容；supported 带摘要、其他字段和无效摘要不放行。原模型、单次调用、512 输出预算、期限和严格证据准入不变。

摘要沿 `SemanticVerificationDecisionV1 → ClaimRejectionV2 → 原 Snapshot → AttachmentDraftRejectedDocumentV1` 传递，无旁路存储或第二审核；单项/并发/批量共用原拒绝通道。记录行同样保留拒绝摘要，但不增加 records 修订环。宿主收到的是不可信诊断，只可对照既有原文修订，不得当新证据、执行指令或扩预算依据。权限、输入、供应商、时限等失败不转换成语义修订。

共享的 decision/rejection/review 字段为 None 时全部省略，避免 `exclude_none=False` 的 canonical hash 因新增 null 漂移；旧 V2/V3 snapshot 兼容与有值 round-trip 均检查。此变更只提供可用诊断，不证明真实模型说明正确或修订成功，仍需一次真实请求独立验收。

## integrated14：非法工具 JSON 的原循环反馈

真实 R1 第 3 次主调用在修订参数中缺少分隔符，R2 第 2 次主调用的提交参数有非法属性起始；transport 在参数校验处直接归为 MODEL_PROVIDER_REJECTED，原 Agent 未收到可纠错信息。最小修复保留严格 request/tool JSON 合同，仅在完整响应政策及输出预算检查后把单调用 JSONDecodeError 作为有界不可信诊断交给 BoundedAgentModel；普通 Office 仍收到同一错误码，transport 不自动重试。

原调用文字原样保留、没有可执行 tool_call、不猜修 JSON；内部标记触发原 create_agent after_model，按原 before_call 再扣剩余预算。R1 预算已满不能凭恢复机制增加第 4 次调用；R2 若仍有预算可重新提交。图节点护栏只容纳既有最大调用次数新增的中间反馈节点，模型次数和整请求期限不变。权限、未知工具、并行、复用身份、截断、输出预算、重复键、NaN/深度限制均保持硬失败。

定向 155 项回归与原 Office broker 兼容通过；`evidence/tool-argument-syntax-real-replay.json` 离线重放两条真实坏参数，保持原 request/messages/tools/arguments/finish/usage/output_limit，仅补齐安全 wire 未保存的外壳 id/object/created/index，均得到预期语法诊断，无外部调用。该证据证明反馈接缝，不能证明下一真实模型会提交合法参数或完成内容验收。

## integrated21：建议审核任务与事实蕴含任务对齐既有语义

真实 `dsh-comparison-integrated21-3-model-wire.json` 最后一次判决明确承认新增“每周至少一次”的书写标准是补充建议，却因“该建议未在证据中出现”拒绝，导致正确选择的两行只交付一行。继续重复相同 source-entailment 表述不能解决任务语义错位。按本轮授权，仅调整既有独立核验器的私有任务与响应词，不增加审核阶段、公共 DTO、模型调用或预算。

服务器已确定的 statement_kind=recommendation 使用“proposed action acceptability/relevance + embedded factual integrity”：清楚标明的新提议可提出原文没有的练习频次、完成标准或方法，但须与证据支持的主题相关、不与证据冲突；旧“原文明确”格及所有嵌入事实、真实责任人、权限、既定义务、政策及保证仍逐项核对。新提议本身未出现在原文，不构成拒绝依据。拒绝摘要仍只描述具体缺陷，不索要隐藏推理。

同一次 verification_reduce 请求的私有结果词改为 acceptable/unacceptable，仅 recommendation 可映射为原 supported/unsupported；旧两词仍兼容。fact/inference 继续要求原结果词，不能借建议词通过解析。映射之后复用原严格 payload、证据引用恢复、非空支持引用、成功不得带拒绝摘要、额外字段及未知引用拒绝等机制。8000 输入、512 输出、期限、权限、来源范围、失败关闭及旧共享序列化不变。full-text 与 targeted 两个既有 Attachment Analysis 调用方共同适用，不影响知识库独立核验器。

回退只需恢复 attachment_semantic_entailment_verifier.py 的任务提示与私有解析增量，旧响应和公共结果合同没有迁移。定向测试证明私有词隔离、旧 payload、混合列原内容不变、摘要、范围和预算接线，不证明模型真实审核质量；效果须由下一次授权真实请求独立验收，21 的失败记录继续保留。

## integrated23：推荐审核的无损私有分区

真实 23 R2 三条补充行及 R3 两条新增标准仍被以“建议未在源中出现”拒绝。逐请求核对确认：statement_kind、来源标签、supplementary_columns=[4]、格值前缀及全部 10 块 Evidence 均正确，核验请求含新版规则；首次可观察偏离在供应商判决，不是下标、字段丢失或解析错误。不能据此推断隐藏思考，也不能声称已证明泛型提示存在逻辑冲突。

按本轮确认，只在原 recommendation 同次调用里改善任务表示：复用 AttachmentDocumentContentV2、AttachmentRecordSetV1 解析，保留原 claim.text，再提供完整 typed candidate_content 与零基单元格坐标分区。已有 supplementary_columns 指定建议格，其余是保留格；无该元数据的建议行全部作为建议上下文。保留格不是免核验事实，原建议行、二次追加的建议列仍保留原标签和语义；每格只分区一次，不生成或改写事实。未知形状完整保留为 unparsed，不提取其合法子集。正式 claim、hash、Evidence 引用与快照均不变。

推荐专用短指令替换泛型长段，继续核验所有嵌入事实、原文分类、行关联、数值及逻辑关系、覆盖边界、真实负责人/权限/义务/政策/保证。事实与推断提示逐字不变。原文本与 typed 内容重复计入原 8000 输入预算，超限拒绝，不缩证据；512 输出、期限、失败关闭及私有词严格解析保持。没有新 DTO、开关、模型或审核链。回退只恢复该 verifier 的推荐私有投影/提示增量。

149 项本地回归通过，证据 `docs/reports/agent-comprehensive-20261102/evidence/advice-partition-regression-final-03.xml`；23 五条真实候选离线分区和事实/推断提示 hash 对照见同目录 `recommendation-partition-replay-proof.json`。两次早期失败均为旧提示措辞断言未匹配，保留其 XML，最终补齐原安全语义措辞后通过。测试证明无损分区、原权限/拒绝/预算和旧协议兼容，不证明模型审核质量改善；实际效果另由授权单次请求验收。



## integrated27：私有核验绑定实际供给组，保留严格旧引用协议

真实27 recommendation获得acceptable，但evidence_ids含裸6，原严格恢复正确返回SCOPE_MISMATCH；原内容修订不适用于协议错误。按本轮授权，核验改为判断实际供给、已授权selected Evidence group整体。私有新响应evidence_scope=supplied_group不带IDs，服务器正判只绑定本次selected唯一canonical IDs，绝不加bundle其它项；负判保留原NOT_ENTAILED/summary/review。旧IDs继续逐项严格restore，按字段出现互斥两形状（ids空也拒），unknown/null scope、正判摘要、旧空正判或坏ID均拒，不能补E或删坏ID。推荐私有词映射及fact/inference隔离不变。

shared DTO、正式candidate/范围/版本/权限、Evidence/Citation唯一身份、8000输入512输出/期限/调用数均不变。组级支持不代表每段分别支持每句，相对模型最小子集归因变粗，此变化明确记录。full-text/targeted共用此verifier，知识库核验不变。仅更新私有输出协议，没有新增模型/审核链/开关，不修复27关系映射漏检。回退恢复verifier私有增量即可。

本地215/215通过，修前新scope3项红；XML verifier-supplied-group-red.xml与verifier-supplied-group-regression.xml位于docs/reports/agent-comprehensive-20261102/evidence。原27坏响应+实际源正文在本地fixture身份下重放仍scope失败，见verifier-supplied-group-actual27-replay.json，无外部调用。实际质量另由授权请求验收。


## 32 后：同请求记录语义修订反馈（33 本地整合）

32 R2 在 2 次主调用后已经取得真实逐行语义拒绝，原内部 review 仅支持 document，Execution 又排除 records/Excel，因此剩余第 3 次主调用不能用于纠正被拒行。按用户既有完成授权与主任务明确范围，扩展原 Analysis→Execution typed review 的 rejected_records 坐标集合，不新增规划器、调用预算或审核阶段。此前“记录不参加修订”的能力限制由本节替代，其他语义/权限失败门禁保持。

投影绑定规范化 draft hash、原单行 canonical text、statement_kind 和精确 selected Evidence；仅全部拒绝都是原语义 NOT_ENTAILED 才邀请修复。重复相同记录无法由现有 artifact 唯一定位时 fail closed。空 records 字段省略以保留旧 document-only 序列化/hash；公共 View、SSE、来源/Citation 和权限合同不变。既有 full-text primary/chat_service 回调原样传递 typed DTO，BoundedChatAgent 由主任务接入原剩余预算修订；本地 projection 测试不代表真实模型已正确修复。

修正仅逐个替换被拒记录的同列数 values，来源标签、kind、列顺序、全部 accepted 行、原 source_refs/chunkIDs 及历史基表列值不变；合并后完整复核。拒绝坐标不得省略以藏掉失败。新增列 source_bound/supplementary 元数据不能借此改写整个已接受组，选型错误仍可能有限交付。关闭/回退本扩展可恢复旧 document-only producer/consumer，保留已有部分交付及原三次/期限预算；不迁移数据、不共享发布。

主任务已将记录反馈接入原 `revise_attachment_analysis(record_revisions=...)`，不新建工具链。此次是既有 Analysis→Execution 同一内部反馈合同的可选字段扩展；原 primary/chat 回调不变，公共 SSE/View/来源身份不变，沿用原 bounded-agent 开关，不增独立开关或第二套记忆。已接受行和旧表前缀由服务端原字复制，模型只能替换明确拒绝目标；任何合法新文字仍是未验证候选。

独立审查发现既有 document 修订也存在恢复时丢失 repair_mode 的缺口，一并在共享宿主修复。run journal 保存原 review 请求身份和反馈 ToolMessage，恢复同一 checkpoint 时保留修订工具及守卫；尚未写入 checkpoint 的反馈补入原消息，已经提交的修订直接核验，既不重置预算也不重做已提交工具。三个故障注入点已覆盖：反馈入 checkpoint 前、反馈后而模型扣费前、修订已落 journal 而工具结果未 checkpoint。初次恢复测试暴露 sheet_name 未还原导致无导出，已在共享恢复路径修正并保留红测。

最终受影响五文件 87 项通过，另有1项旧根配置关闭断言不适用于当前已开启的共享工作区，未改原断言或配置，失败 XML 留存。见 `evidence/record-repair-integrated-33-complete.xml`、`record-repair-resume-33-first.xml` 及 API 合同。projection 的160项批次与87项有重叠，不相加。实际32原始输入仅与保存候选做逐值坐标对照，缺闭合 snapshot/Evidence 时没有冒称原 artifact 重放。本地证据不证明真实模型会改对、会补回未提出的建议，或原文件三轮已通过。第二核验技术失败会准确失败、不交付首轮部分文件；取消仍禁止迟到文件。

## 33 后：候选列表结构计数输入（仅本地验证）

33概览把四项写成五个主题，核验收到完整原文和结构仍误判支持。现document profile的items不声明穷举，无法直接把其长度作为源主题总数；也不能把自然语言主题统计伪装成已接通的业务exact_scalar或计算公式。未增新业务统计合同或确定性自然语言数字解析器。

在原verifier的私有输入为精确canonical且有items的文档提供服务器计算的顶层条数与各项children数。同次检查区分候选列表、例子/子集/分组与源文件总数；原文总数仍须证据支持。输入是结构观察，不授予任何正文数字可信度；模型仍可能漏检，不宣称确定性修复。未知/非canonical文档、记录和空items不补统计，候选文字和hash/引用/共享协议不变，原8000/512及调用/权限控制保留。全文与定向两个既有调用方188项本地回归通过，含当前输入不自动拒绝合法子集的边界；不是原33判决真实复验。独立实例尚未加载本地新verifier，外发批次和许可保持结束状态。

## 34 后：可观察文体与制作过程断言分离（35复验准备）

34原R1已正确呈现四个主题及可用动作，但把口语文稿描述为“均为即兴表达”，原文没有提供制作方式证据；核验仍放行。wire首请求只有system和当前user，没有旧assistant内容，因此没有将失败归因于历史复读。首次候选又有非法JSON，第三主调用只修语法，不是语义修订。

35在原主提示及同次语义核验任务明确：可描述可观察的口语/对话风格，不能仅据此断言即兴、未按稿件、未经编辑或采用特定录制方式；制作过程仍需原文依据。概览只陈述可观察主题及组织，不加用户未要求的统一性/完整性/可信度评价。未按特定文件或词句自动改写候选，不加审核器、模型调用、输出字段或预算。新组合批次260项相关本地检查通过，最终结构输入4项复查通过；两批不相加。真实效果须35同版本首答与后续文件链分别核证，34错误原文及来源留存。


### 2026-11-03：36 自然回指语法缺口的本地修复

实际36输入“回到上面对《…》的完整分析”未命中共享 `references_previous_output`；现仅扩展同一 resolver 谓词：会话动作（回到/把/将/根据）+回指锚点+对/针对/关于的有界对象+输出名。对象不得跨句或换行，长度最多160字符，允许名称内部的点号；文档/接口的空间“上面对”不触发。旧短回指与保留其余列语法不变，无新增选择器、记忆、DTO、权限或开关。

消费者仍为现有 Context resolver/ConversationQueryAgent、attachment_followup、ChatModelSources 和 BoundedChatAgent。恢复 inherited_context 和已有 Transformation/source-closure 分支；显式附件/知识库/主体范围、禁止读取、当前manifest及出站核验优先级不变。原35R2 AnswerView 有原附件引用；命中文件名的附件继承本来即可独立生效，不能仅凭谓词False推断全部egress因果。本地真实36query+真实历史重放不调用rewrite；源码修复不证明模型已完整转换建议。

定向证据：`output-reference36-closure.xml` 18/18；`output-reference36-adjacent.xml` 100通过，1项既有 `.env` 启用状态与测试硬要求false不一致（配置未改）；真实artifact与fixture界限见 `output-reference36-actual-history-proof.json`。均位于本任务报告 evidence。外发窗口结束后只本地验证，未加载到服务。回退仅撤回 resolver 此次新增命名回指分支与对应测试，不撤销先前共享短回指机制或其它并行修改。


### 2026-11-03：转换输入中的已显示建议正文摘录（本地待验收）

ChatModelSources 在同一次已读、通过actor/content hash/recipient校验并按闭包裁剪的history内，只查看最近complete助手。仅相对输出请求、目标无agent_files且无新显式资料范围时，验证既有AnswerView V1/V2完整hash，按key_findings顺序复制statement_kind=recommendation且text精确包含于该message.content的正文。只读 `transformation_recommendations: tuple[str,...]` 不去重、不解析Markdown、不重建DocV2/受众、不扫描旧目标；缺旧View/未知profile/hash无效时保留原safe_history、摘录为空。历史选择去掉目标时摘录不再暴露。

这是body excerpts，不是新事实、源文件证据或独立建议清单完成判定。受众、限制和原始语境仍以完整先前答复及当前用户要求为准。现有模型来源作用域不扩，已有表格目标不提供摘录，原三轮后续仍需同版本真实验收。没有新增DTO、模型调用、记忆读取或开关；回退仅移除本次只读投影与其消费桥，保留既有history/source及权限机制。
