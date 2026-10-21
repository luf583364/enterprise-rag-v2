# 分析完整性与有界模型调用

依据：负责人在分析层报告复核后要求“按照修改以后的执行清单开始执行”。沿用五层链，
本决定落实 A1、A3 及其 A5 前提；A0 复核另一窗口实现，A2/A4 的主链扩展状态单独列明。

## 已确认问题及最小范围

`goal_document_analysis._analyze_goal_entry` 原先只要保留核验通过的结论即可返回 verified，
不能证明回答覆盖全部问题。知识 Goal directive 已有 strict，维度要求及 allow_limited 也已有合同，
因此复用这些字段，不增加第二份意图解析、记忆或通用规划器。
生成与核验各自限制输出和时间，缺少一个共享的模型调用支出边界；直接加重试会放大调用。

扩展点：现有 Analysis 的 KnowledgeQuestionAnswerStrategy / KnowledgeSemanticEntailmentVerifier，
接口仍为 GoalAnalysisRequest 与 GoalAnalysisBatch；Delivery 只消费原 reason/limitation 字段。
能力 ID：`goal_analysis_quality.v1`，维护责任为 Analysis；无新工具、存储、依赖或公开 SSE 字段。

## 顺序和行为

1. 沿原受治理 Evidence 生成候选；只在 JSON/schema 不合法时从同一输入最多重新生成一次。
   不把上次原始模型输出拼入新提示，不对权限、来源、证据 ID、数值或语义拒绝重试。
2. 保留现有逐结论核验，只有已核验结论进入回答完整性检查。精确摘录也必须接受完整性检查。
3. 显式必选维度先确定性检查；未解析的 registered_default 模板明确停止，不能猜测维度。
   通用问答在原问题、已绑定主体及已验证事实范围内判断完整性，不增加用户没有要求的任务。
   简介只要求有用的简洁概述，不强制要求企业画像模板。
4. 同一次完整性模型调用返回封闭的 complete/incomplete/clarification/conflicting 及完整 Claim ID 集合。
   格式或 ID 不符属于检查失败，不视作证据不足，更不把它当 complete。
5. strict 缺项/仍需澄清：该 Goal 无事实交付，以 failed 加固定未完成原因表达。
   此处 failed 表示未完成，不是权限拒绝；不修改原有 missing_fact/insufficient 语义。
   allow_limited 缺项：保留已验证事实及 `KNOWLEDGE_ANSWER_INCOMPLETE` 限制，正文明确是部分回答。
   单项 verified/ready 表示事实/交付可用，带该限制时总体 Batch/Delivery 为 partial，
   不代表完整任务完成，也不满足要求完整回答的后续报告前提。
6. 仅纯粹的答案缺项失败可与独立成功 Goal 部分交付。混入来源、权限、核验、超时等其它失败原因时，
   不适用这项例外。冲突依然 refused，不弱化原拒绝策略。

## 预算、取消与隔离

- 每个已有 Goal/主体预算片内，生成、格式修正、事实核验、完整性检查合计最多四次模型调用。
- 每次调用的 timeout/output cap 与片内剩余额度取交集；返回后检查期限，按现有 token estimator
  扣除输出消耗。供应商错误保守扣除该次预留额度；不允许继续借用其它 Goal 的预算。
- 根请求期限在目标间检查；模型调用前后检查 AnyIO worker 的取消状态。
  正在进行的同步供应商调用不能保证即时中断，但返回后不得启动核验、修正或交付。
- request-local ContextVar 在 finally 还原，不存入共享 singleton；不保存模型正文或第二套历史。
- 不进行 Evidence 裁剪或超长输入静默截断；超过既有输入上限继续明确停止。

## 配置与回退

`FF_V2_GOAL_ANALYSIS_QUALITY_V1`，typed default false；依赖 `knowledge_semantic_analysis_v1`。
本地 `.env` 与 local YAML 为 true，安全模板为 false。实际入口位于 Chat 的
`analyze_goal_documents(..., quality_v1=...)`；关闭并重启恢复原调用次数与判定。
开关只控制增强，不绕过任何原权限、证据、引用或业务日期门禁。需重启 API 后方可验证生效。

## 执行层接口边界

A0 沿用目录依赖 v5，不另造接线。A2 首批业务由负责人明确选择“已选文档的内容对比与归纳”。
保留知识问答和确定性记录投影，文档比较不接结构化数值比较策略，不增加计算口径。
原 GoalAnalysisEntry 的 analysis_kind 仍为 grounded_answer，文档任务消费已有 output_intent。
A4 原 Delta 只能选择父计划节点并保持 inputs，已成功/空/拒绝 fingerprint 不得重跑；
本批不把它描述成已支持“成功检索后换问法补证”。答案缺项先交付明确原因，不发起隐式工具调用。

## 已选文档归纳与比较（A2）

能力 ID `goal_document_synthesis.v1`，扩展点仍为 KnowledgeQuestionAnswerStrategy，维护归 Analysis。
`FF_V2_GOAL_DOCUMENT_SYNTHESIS_V1` typed/default/example false，本地 `.env`/local YAML true；
依赖 `goal_analysis_quality_v1` 和 `kb_document_full_text_goal_v1`。关闭并重启恢复原 summary 分支，
comparison 恢复 unavailable。Execution resolver 只新增已有全文能力的意图选择，不创建工具/调度链。

- 输入仍为原 RoutePlanV3 的 knowledge.question_answer + summary/comparison，绑定已授权文件身份；
  comparison 至少两个明确文档，未解析的文件与权限沿用原拒绝/澄清，不能用名字直接读取。
- 复用 KnowledgeRevisionFullTextPayloadV1、读取凭据及 GoalAnalysisRequestV4 的完整版本证明。
  Evidence 校验授权、活动发布、内容哈希、业务日期、完整分段不变。Analysis 拒绝用索引片段替代全文。
- 在同一 Goal 内联合分析，避免逐主体拆分丢掉比较关系。复用既有 GoalAnalysisBatchV2 与 Delivery，
  不把跨文档 Claim 塞进要求单主体 Claim 的 SubjectFactResultV1/BatchV3。该请求不走逐主体部分回答分支；
  仍受严格完整性、原核验与引用门禁约束，不放宽 V3 合同。
- 每条结论的 scope 从其引用的 Evidence 推导；跨文档结论必须引用所比较原文，必须语义核验。
  不额外创建 comparison_matrix_ref，不伪造计算、竞争排名或“行业领先”。
- 完整性先检查每份获准文档都被已验证结论覆盖，再判断是否回答所要求的相同点/不同点或归纳要点。
  明确归属的文档观点差异可交付；无归属的事实矛盾、未提及内容与真正冲突不能混同。
- 初批能力只覆盖 UTF-8 文本；随后负责人批准 A2.1，PDF/DOCX 的扩展及当前限制以下节为准。
  超大正文和模型输入超限仍明确不可用，未接分层压缩。
- A2 不启用临时聊天附件的多文件比较，不扩展目录依赖→全文的字段绑定；这两类入口需各自原合同支持。
- 无公开 SSE/DTO 字段变更，无二次 Citation 映射；failure 使用原封闭终态及安全原因消息。

## 验收

### A2.1 PDF/DOCX 全文扩展（负责人已要求执行）

2026-10-17 负责人明确要求执行原计划 A2.1。边界仍为同一全文能力的解析适配器，
Execution 维护解析/字节回执，Evidence 重验完整分段/位置/版本，Analysis 与 Delivery 消费原已验证结果。
不重建入库索引、不复制 V1、不改变资料权限及业务日期语义。

已有 PdfTextParser / AdvancedPdfParser + PymupdfTableExtractor / DocxParserReal 可复用；
但原全文读取器只严格解码 UTF-8，且工具只读取 blocks[0]，原纯文本 DTO 无法证明二进制解析来源。
因此在原集合载荷 kb_document_full_text.v1 中明确新增嵌套 kb-revision-document.v2，
纯文本嵌套 V1 保持不变；V2 记录解析器、版本、完整内容单元及每段原始位置。
Evidence 使用 goal-revision-blob-proof.v2 保存相同元数据，仍用原逐文档 manifest 哈希及服务器读取回执绑定。
这属于已批准任务所需的相邻 Execution/Evidence 接口扩展；类型源和内部合同同步，不新增公开 SSE 字段。

开关 `FF_V2_KB_DOCUMENT_BINARY_FULL_TEXT_V1`，typed/default/example false，本地验证 true；
依赖 kb_document_full_text_goal_v1，关闭只禁用 PDF/DOCX，原 TXT/Markdown 与原治理不变。
解析只在获准原字节通过哈希/大小检查后执行，重验当前授权和活动版本后才签发读取回执。
复用现有解析器协议，由 Container 注入；无新增依赖。临时文件使用系统临时目录、随机路径并在 finally 清除。

PDF 保留所有正文页和可检测表格；DOCX 保留正文段落/表格顺序、原始单元格矩阵、原生矩形合并范围，
以及当前文档关系实际引用的纯文本页眉/页脚。页眉脚的表格/动态域暂不支持。未改原入库解析器的默认行为，
不做字段推断或金额计算。
损坏、加密、低质量字体、未解析图片/嵌入对象、复杂 Word 结构、解压/正文/分段预算超限明确失败；
不静默忽略扫描页、批注/脚注等未获完整处理的内容。PDF 有栅格图片即保守停止，不自动判断其是否只是装饰；
OCR、复杂图表、嵌套/非矩形 Word 表格仍是单独未完成范围。
原文件哈希证明的是输入身份，解析 manifest/回执证明的是服务器实际使用的解析产物，均不宣称通用格式语义无损。

解析器版本为 `full-revision.v1+<底层库版本>`；集合载荷仍受 2 MiB、每文件 10 MiB/200000 字符及
100 分段上限约束。每个段保留物理页/正文或 story 位置，表格保留原矩阵和合并范围。缺任一段、
位置/页码改动、解析哈希/回执替换均不得通过原 Evidence 的 manifest 重建与引用校验。

### A2.1 实施结果

代码与隔离验证完成；2026-10-17 14:07 重启本地 API 后 `/healthz`、`/readyz` 直连均 200，
原密钥与 `.env` 延续，未变更文档内容、日期审核或发布。新开关当前 true；关闭并重启仅退回纯文本通道。
`logs/binary-document-comparison-20261017/final.xml` 92 通过、2 跳过（可选 PDF/OCR 依赖），
前端 SSE/消息兼容 78 通过；Ruff/diff 检查通过，未执行全仓发布门禁。
只读检查 4 份实际来源：两份 Word 可解析，一份 PDF 需要 OCR，一份 Word 含尚不支持的结构；
状态与安全计数见同目录 `real-source-parser-probe.json`，没有输出正文或改动知识库。
真实账号已在独立验收页登录。负责人随后明确允许两份指定 Word 发往智谱 AI（glm-5.1），
已经执行真实聊天；结果仍未通过，具体请求及合同缺口见下方，不能以解析或替身测试关闭业务验收项。
随后补齐全失败路径的安全原因投影：Evidence 只接受全文能力的封闭来源失败码，
Delivery 沿共享消息表说明加密、OCR、格式及预算限制；取消/超时优先，未知或附带原始细节的错误继续隐藏。
修正已于 14:18 再次加载，最终健康/就绪证据为同目录 `runtime-health-final.json`。
`final-status.xml` 最终 127 项通过、0 失败/跳过（包含受影响冻结路由评估）；与此前局部检查重叠，不累加。
待理解点：文件哈希正确与正文完整解析是两项不同证明；负责人能否独立说明其区别尚未确认。

### A2.1 普通聊天入口接线复核

负责人已明确允许本次两份指定 Word 文档向智谱 AI（glm-5.1）发送，用于归纳、比较和引用验收。
真实请求 `7c5d0923-d003-4f82-9ef9-5c5bc6ee3879` 已完成知识目标理解，但在执行准入以
`MULTI_GOAL_NO_EXECUTABLE_GOALS` 终止，未到达二进制读取器。
普通 ChatIngress 的 KB/document selectors 本就由服务器丢弃；原全文测试手工构造了 scoped 文档上下文，
而普通 all_authorized 请求没有触发现有精确文档身份绑定。不能以测试的预选上下文代表普通聊天可用。

最小修复位于原 Query Routing：共享 `needs_goal_document_binding` 在既有全文开关开启时，
要求知识 summary/comparison 完成身份绑定；初次规划、授权内部和槽位续接均消费同一规则。
沿原活动 Release 的授权目录解析原问题里的精确文件名，复用已有单文档及多主体绑定、v4/v5 澄清。
不改原 QueryEnvelope、不信任客户端 ID、不模糊猜文件名、不扩大 Grant，也不改变日期/主题/引用准入。
关闭 `FF_V2_KB_DOCUMENT_FULL_TEXT_GOAL_V1` 并重启恢复先前入口；binary 开关仍仅控制 PDF/Word 解析。
已有四面配置注释同步该入口行为，没有新增开关、依赖、DTO、路由器或存储。

隔离新增 summary/comparison × 文档可用/不可用四类入口检查；修复前四项失败，修复后四项通过，
证据为 `ordinary-chat-before.xml` 与 `ordinary-chat-after.xml`。相邻授权/多轮澄清及真实聊天仍继续验收，
不能把此接线修正解释为取消日期审核或已完成业务交付。

同题请求 `e73a35f4-825e-4f3d-9147-ade0dc0d4690` 又确认生产注册表缺少文档身份枚举：
真实配置的知识 source `document_ids=[]`，既有动态 provider 只投影已授权 KB，
而完整文本授权要求已枚举文档。不能往本地 YAML 手写验收文件 ID，或把空文档集合直接解释成可执行身份。
临时验证过在 registry provider 中枚举活动文档，但真实请求
`f07a8607-f489-46f7-84b7-7a4d4eec4c85` 被 `KnowledgeBaseRealtimeAccessDenied` 阻止。
代码复核发现实时授权 reader 明确拒绝“一个 source 对多个 KB，同时带非空 document_ids”，
防止丢失 KB/document 配对；正常活动 Release 变化也不应被混入全局授权版本。
这段目录投影及其依赖/测试已完整撤回，未放宽守卫；不能将 `catalog-projection.xml`、`final-entry.xml`
当作当前实现完成证据。14:54 重启本地 API 恢复原 registry 路径，健康/就绪均 200，
证据为 `runtime-health-restored.json`。普通入口绑定及二进制解析补丁保留。
最终保留代码回归 `restored-final.xml` 为 160 项通过、0 失败/跳过，包含生产 ingress、原授权、
文档澄清续答、全文/二进制交接及冻结路由评估；不与前次重跑累加，不代表真实回答已交付。

### 负责人已批准：请求内文档范围派生合同

状态：2026-10-17 负责人明确回复“批准按此边界继续”；按该边界实施，真实业务交付仍单独验收。
两份文档的云端发送许可也已获得，不重复请求。批准范围是 Query Routing → Execution/Evidence 的范围证明。

| 项目 | 拟定边界 |
| --- | --- |
| 扩展点与责任 | 原 `AuthorizedScopeService` / `GoalDocumentAuthorizationDecision`，由 Query Routing 负责；Execution/Evidence 只验证和消费，不重新选文档 |
| 输入 | 当前 actor/session、KB QUERY Grant、原始目标与可核对的原文片段、现有授权发布目录快照；只读元数据，不检索正文 |
| 证明 | 版本化 `goal-document-scope-derivation.v1`：request/trace/actor、父 Grant hash、授权 revision、source-binding version、目录 snapshot hash、逐目标 `(source_id, kb_id, release_id, document_id, revision_id, content_hash)`、精确名称匹配/澄清来源、签发/过期时间 |
| 输出 | 一份本请求可消费的精确文档 Grant 与上述配对证明；不得修改父 KB Grant、全局 source registry 或把目录可见性视为 QUERY 权限 |
| 准入 | 每一文档都必须在父 Grant 的 source/KB 配对内、属于获准活动 Release 且 enabled，名称无歧义；原父 Grant 有文档过滤时必须取交集，禁止空集合通配 |
| 多轮与恢复 | 缺名称/重名沿原 v4/v5 澄清，续答重验身份、原需求及当前权限；一旦派生执行范围，重试/补证只能缩小，不能换库或加文档 |
| 下游 | 编译器、工具绑定、Evidence 重验同一证明与读取回执；保留当前逐库实时守卫、业务日期、主题、原始 hash、Citation 单一真值 |
| 失败 | 缺权/版本变化/证明缺失直接拒绝；名称不明确只澄清；不能回退为整库 TopK 或将零文档当全库读取 |
| 配置 | 复用 `FF_V2_KB_DOCUMENT_FULL_TEXT_GOAL_V1` 的真实入口，默认/示例 false、本地 true；关闭并重启撤销派生入口与全文工具，保留旧普通问答和数据控制 |
| 验收 | 同库双文档、跨库双文档、重名澄清/续答、库无 QUERY、显式过滤、未发布/禁用、权限/Release/revision 变化、超时/取消、开关回退；真实云端归纳/比较与引用闭环单独验收 |

实现复用内部 `authorized-scope-grant.v3` 的版本化扩展字段 `document_scope_derivation`，
类型为 `goal-document-scope-derivation.v1`，只在父 Grant 无文档过滤且现有全文开关启用时签发。
证明嵌入原父 Grant、其授权发布目录快照与逐 Goal/subject/source 的精确 identity；
request/trace/actor、授权 revision/source-binding version 与生效/过期时间均取父 Grant，不从模型补值。
派生 Grant 的 document_ids 只含最终匹配的文档，parent_grant_hash 指回原父授权。
证明参与 Grant hash；旧请求无证明时序列化省略新增字段，保持旧 Grant hash 与显式过滤合同。
公开 RoutePlan 引用/SSE/Citation 不新增字段，父授权及目录证明不导出前端。

`AuthorizedScopeService` 的初始匹配、v4/v5 预检/续答复用同一个 source/KB/document 判定；
空文档过滤仅在本次授权目录已证明该配对时可被精确绑定，不在全局注册表引入通配规则。
编译验证器重建 Grant 并核对原 Decision；工具绑定重验当前 source 配对、Release/revision/hash 与实时权限；
`GoalKnowledgeScopeV1` 禁止丢失配对；全文 Evidence 再独立核对当前目录和原父证明，随后仍走原读取回执、日期、主题和完整覆盖校验。
关闭开关并重启保留旧普通问答/显式授权路径，派生请求不回落为整库检索。

真实请求 `24e54801-74ba-4258-aeaa-8d2d6540a197` 已越过原范围错误，进入 Evidence 后报
`GOAL_FULLTEXT_SUBJECT_COVERAGE_INCOMPLETE`：单文档分支用 V1 只匹配需求中的文件名，
而模型将内容主题作为 subject，无法满足已有 Evidence 的逐文档覆盖约束。
共享语义合同明确全文 summary/comparison 的 subject 为文档原名及片段、内容焦点放 objective；
现有逐主体 V2 授权和 v5 加密续答也覆盖单文档（原 subject-state 最小数量从 2 扩为 1，
仅原全文开关下进入该单文档分支）。若主体不匹配，Query Routing 先澄清，不先读正文；
旧 v4 和非全文多主体路径不变。该变化不放宽 Evidence，不从主题猜文件。

同一共享候选解析器根据已核验 Goal 片段内唯一出现的完整 subject.label 计算原文位置，
不依赖模型字符计数。模型提供的哈希仍先核验；原文不存在、重复/重叠出现的名称不猜位置，
简称即使可找到位置也不能匹配完整发布名称。约束与需求片段的校验规则不变。
文档 v4/v5 的续答预检接入原 `prepare_subject_reply`：先验证原令牌、actor/session、版本，
返回 history_scope=none，不让通用历史模型解释一个已绑定的文件名回复；预检不消费令牌、
不执行工具、不增加授权，实际续答仍重新验证 ACL/Release/revision 后 CAS。
缺权、过期或无效令牌交由原路由拒绝，不以历史模型猜测恢复。

全文 summary/comparison 的需求片段若明确给出 `《完整文件名.pdf/docx/txt/md》`，
共享候选规范化将这些名称设为确定性文档主体，保留原 objective、输出形式、片段和其它条件。
这只是来源名称槽位，不授予任何权限或文档 ID；随后仍需父 KB QUERY、唯一发布目录身份、
实时状态与版本证明。普通回答不走该规则，非字面简称/重复来源身份仍澄清。
真实请求 `f7fbfb64-6840-4019-9510-1de3820f9bb2` 已无需重复文件名而执行原双文档比较，
审计为 execution_invoked=true、terminal_stage=evidence、`DOCUMENT_BUSINESS_DATE_UNKNOWN`；
这证明原范围阻塞已解除，尚未交付事实或引用。文档续答真实请求
`55059385-2a6a-4c87-b1a1-324bbc158ed9` 的历史选择为 pending_subject、history_turns=0。

### 已批准增量：完整版本的内容复述与业务时效分离

2026-10-17 负责人明确批准“按内容与时效分离的边界继续”。上一项范围批准仍保留业务日期规则，不能关闭日期校验或编造审核记录。
实际依据：上面的原双文档请求明确只比较文档内容，却在全文 Evidence 因缺生效日期停止。
批准增量前 `FF_V2_KNOWLEDGE_UNDATED_CONTENT_V1` 仅接通知识片段的 answer，
`allows_undated_content` 不覆盖 summary/comparison；全文 proof V1/V2 又强制携带业务日期审核，
因此不能仅调整原时间/关键词规则便声称功能接通。

建议复用原内容模式与原全文链，不新增第二套分析或执行编排，边界如下：

| 合同项 | 拟定增量与限制 |
| --- | --- |
| 业务含义 | 仅陈述精确选定版本“文档写了什么”，不证明当前有效、已实施或可据此决策 |
| 路由输入 | 原 summary/comparison、明确文档身份与内容目的；时效用途不清先澄清，模型不能覆盖确定性业务条件 |
| 保持严格 | 现行制度/标准适用性、指定期间统计、最新/当前结论及带正式 time_scope/freshness 要求的目标，仍要求可信业务日期 |
| 证据版本 | 增加版本化全文内容证明（拟 `goal-revision-blob-proof.v3`），显式区分 reviewed_business_date 与 document_content_only；后者日期与审核均保持 unknown/空，原身份、解析完整性、读取回执和当前 ACL/Release 证明不变 |
| Analysis/Delivery | 只生成原文可核验的内容结论，保留原 Claim/Citation 身份，强制展示“业务日期未审核、仅描述该版本内容”；不得升级为现时事实或静默完整成功 |
| 复用与关闭 | 复用 FF_V2_KNOWLEDGE_UNDATED_CONTENT_V1，与原全文开关同时启用才可进入；关闭并重启恢复原严格日期门禁，原日期审核路径继续工作 |
| 验证 | 无日期的单文档/双文档内容、规范/时效请求拒绝、文件名含数字、否定时效措辞、目的歧义、不同文档日期混合、伪造模式/丢失限制、权限/版本变化、关闭回退及真实两份 Word 结论与引用 |

不按某个日期问法写例外，不以正则删掉“当前/有效”或文件名数字来放行。
实施合同：复用语义理解器，新增可选 document_answer_purpose=document_content/business_validity；
缺失或不明确为 null，保持严格日期门禁。用途跟随原 requirement span、候选、RoutePlan 和续答保存，
确定性验证器核对候选与路由一致；正式时间/版本/比较基准、依赖、freshness 条件不能被用途覆盖。
文件名中的数字不是业务日期，否定时效判断由原语义理解器整体理解，不增加正则例外。
全文 proof V3 的 date_basis 固定 document_content_only，日期审核与审核哈希均为 null，
freshness 固定 unknown + DOCUMENT_CONTENT_DATE_UNREVIEWED、TemporalScope 为空；
V1/V2 的审核合同保持必填。Evidence 与 Analysis 各自复核用途及约束，Delivery 拒绝丢失限制的知识结果。
普通业务明细会使用相同 freshness 标记说明来源更新时间未知，继续走原业务语义，不附加知识内容限制。
无日期知识答案整体标为 partial；该限制沿原 Analysis/Delivery 字段传递，不增加公开 SSE 字段。

实施复测发现：紧凑语义 schema 支持新字段后，真实启用的兼容 V2 提示词仍有旧字段白名单，
会让模型省略用途。实际请求 a457c003-8883-4c4e-a918-2ce5f2f488ad 仍以日期未知停止。
两种提示词现共用用途规则且各自声明字段；V1 不接该增量。固定枚举诊断记录各 Goal 的
output_intent 与 purpose，不记录问题/正文。该失败记录保留，不以隔离测试替代真实验收。

下一次真实请求 29a060b6-2911-4506-8901-573eab6416da 的模型用途已正确，但确定性解析器
把标题 `20251222宣传页.docx` 中的 2025 解释为全年查询条件。按已批准的用途/来源片段合同，
QR 条件解析现在复核 subject 的原文位置、字面值、哈希和所属 Goal，在临时解析文本中遮蔽
完整来源名称片段；不删除日期词、不改日期解析器、不改原始问题/standalone/审核规则。
文件名之外的时间、版本、业务标识和比较条件继续确定性解析；有正式条件与来源重叠则保守保留条件。
后续仍须唯一授权目录身份匹配及当前版本证明，模型不能仅以 subject 标签授予任何权限。
新增真实 DeterministicResolver 接线测试，避免只用人工 resolved 夹具掩盖该问题。

随后归纳 3e30a777-94b8-45c1-bc91-7a4924239615、比较 f5cb5d3d-8d68-4f0d-9d25-eaa6e772feb4
均已过 Evidence，止于 Analysis 的 KNOWLEDGE_SEMANTIC_NUMBER_NOT_IN_EVIDENCE。
源码存在可复现的合同冲突：综合提示要求用 file_name 归属结论，数字检查却只承认正文中的数字。
共享检查仅将与所引 Evidence file_name 完全一致的完整文件名，或引号内标题（《》、双引号、反引号）识别为元数据；
并要求综合候选使用《完整文件名》。原 Claim 不改写，独立语义核验仍看原 Claim 与原证据。
裸数字、不匹配/未引用来源标题中的数字、正文数值和生效日期仍须所引正文支持；不允许隐藏计算。
两条核验入口复用一个数值检查，不改变 Citation 映射；单条/批量和伪造值/日期/标题回归覆盖该边界。

完整字面文件名须含非空主名与字母扩展名；裸数字标题不因同名便获得数值豁免。
同一受控 JSON 仅压缩空白，不裁剪正文、数值、范围、来源与引用，不提高 16000 输入 token 上限。
真实归纳 e7628653-a3fb-4bbf-82cc-ed9552827c85、比较 9a1afbc2-5437-4c7a-bc8b-73135cdec68d
均已到达 Delivery，refused=false；页面保留日期限制并分别展示 8 与 21 条引用。
归纳 8 个引用均绑定原 Word revision，其中 2 处表格；生产线数值与产品等级在原引用片段可对应。
该轮还发现 Composite 只检查原答案缺项标记，会把日期受限答案升级为 ready；
最终改为复用 has_limited_answer，报告依赖同样不能把它当完整依据；普通业务更新时间语义不变。
新的完整交付终态仍需加载后核对，不把这一轮 ready 记录当最终 partial 证明。

最终 18:12:36 加载后，原始归纳 c29421d2-dce1-4868-b59d-b3a74a04d868 与原始比较
576e9cb9-62e9-499f-935b-6b9bb27b2d5a 的正常诊断接口均为 Delivery、
GOAL_COMPOSITE_DELIVERY_PARTIAL、refused=false；原文引用与日期限制在持久化接口中保留。
当前有效性请求 7e80f815-4772-4f9e-822d-43c1a671d69c 保持 business_validity 并澄清，
补查询日期后 47493ec4-ff45-4089-be79-5552915ad13e 仍以 DOCUMENT_BUSINESS_DATE_UNKNOWN 停在 Evidence。
后端受影响回归去重556通过、前端119通过，Ruff/diff检查通过；未跑全仓发布门禁。
四份最终 XML、计数方法、能力剩余、开关/回退与负责人理解待核对项见原分析接口报告 18:19 接续。
安全运行记录为 live-acceptance.json 与 runtime-health-content-final.json，不含正文或凭据。
收尾改用项目既有 wrap serializer 省略 null 用途，不新增 Pydantic 最低版本要求；
None/明确用途的候选及 Goal 哈希与修改前完全一致。18:23:12 重新加载，相关自动闭环单列序列化回归。

### 本次已批准范围的验证与回退

最终受影响集成回归 `derived-slots-integration.xml` 254 项通过、0 失败/跳过；
候选规范化/普通回答隔离与冻结评估 `derived-final-slots.xml` 141 项通过，与前者有重叠不累加。
前端 SSE/业务聊天/澄清兼容 82 项通过；Ruff 和 `git diff --check` 通过，仅有既有 CRLF 提示。
更早阶段 `derived-complete.xml` 446 项和 `derived-verified.xml` 268 项属于当时阶段回归，不充当最新全量发布门禁。
17:23 已重启本地 API 加载本次功能，healthz/readyz 均 200，记录 `runtime-health-derived-slots.json`。
真实归纳 `e8a4236f-6a51-4d47-89d1-b257ea8d451c` 与比较 `f7fbfb64-6840-4019-9510-1de3820f9bb2`
审计均为 execution_invoked=true、terminal_stage=evidence、DOCUMENT_BUSINESS_DATE_UNKNOWN。
完整性/引用的隔离验证不替代真实交付；两条均无事实回答，A2.1 未关闭。

开关复用 FF_V2_KB_DOCUMENT_FULL_TEXT_GOAL_V1，当前根 .env=true，代码和 example=false，
依赖原多目标执行、有效 KB QUERY、活动 Release、日期审核；PDF/DOCX 另依赖二进制全文开关。
开关变更需重启 API。若回退全文根开关，同时关闭其从属二进制/文档综合开关以满足原配置依赖，
保留旧普通问答、显式授权、权限/版本/引用守卫。未提交、推送、合并或执行全库发布门禁。
资料、日期审核、权限、全局 source registry、迁移和发布均未修改。
负责人尚未确认能独立解释本批边界；待理解点是“可查询知识库、可读取精确文档、可认定内容当前有效”各需哪份证明。

本次仅补齐文档身份派生，不改变“资料当前是否有效”的业务语义，不接数值计算、扫描 OCR 或临时附件。
原业务日期准入仍需在实际通过范围派生后核对，当前未到达该阶段，不以测试中的审核日期替代真实审核。
负责人对该范围证明的独立判断尚未确认；下一步可核对一例“库已授权但指定文档被禁用”为何必须停止。

### 文档比较与业务指标比较的来源边界

真实请求 `8de95b65-61a7-4f62-86d0-984625a9abf4` 明确要求比较知识库中两份文档的用途/内容，
却被解释为 `business.comparison` 并追问比较基准。紧凑菜单原先只写“对象、时期或指标比较”，
没有区分文档内容比较和业务数据比较；该问题属于语义合同描述不完整，不靠文件名关键字改路由。
共享 `QUERY_SOURCE_BOUNDARY_RULES` 现明确：文档内容归纳/比较属于企业知识 Goal，用 output_intent 表达；
业务比较保留对象/时期/数值指标语义，紧凑菜单同步，原模型候选、槽位、权限和边界校验均保留。
新增/调整知识归纳及两种文档比较的确定性接线回归，不把 scripted candidate 当真实模型准确率。
`document-comparison-intent.xml` 145 项通过；与最终保留代码 `restored-final.xml` 按测试身份去重，
共 292 项通过、0 失败/跳过。15:00 已加载分类修正，healthz/readyz 200。
原文不变的真实请求 `492f42f4-d5c5-4f71-9a26-0844783dc43d` 已正确解析为
`knowledge.question_answer`、missing_requirement_count=0、needs_comparison_basis=false，
之后仍以 `PER_GOAL_RESOURCE_BINDING_UNAVAILABLE` 停止；这验证分类边界修正，没有完成全文回答/引用验收。
安全汇总 `live-acceptance.json` 只含请求编号、固定原因与分类计数，不含文档正文；原 A2.1 保持未完成。

测试覆盖：严格/允许部分、三个维度仅覆盖两个、自然语言覆盖、冲突、模型输出格式及 ID 替换，
一次格式修正及耗尽、拒权/越界不修正、共享 token/调用/期限、取消、跨请求状态清理、
目录接线、原知识/逐主体/记录/交付兼容及配置镜像。真实模型完整性准确率单列验收，
不能用 mock 的 coverage 结果或现有回归数量证明。

### 已批准增量：文档内容的段落组织与引用对应

负责人明确授权保留原气泡，复用现有分析接口，系统性修正文档归纳/多文档比较的连贯性。
此次不增加层间字段或职责：Analysis 使用原 Claim.text 表达短段落、三级主题标题与 `>` 原文
摘录；标题和正文一起接受原核验，dimension_id、Evidence/Citation IDs 沿原接口保留。
不再逐条重复完整文件名，但完整文件名出现时仍用《》标记元数据，正文数字和范围核验不放宽。
引用摘录必须在实际引用的 DocumentSupportContent 中逐字存在（仅规范化空白），否则按固定
原因 KNOWLEDGE_DOCUMENT_QUOTE_UNSUPPORTED 拒绝；可用的其它文档不能代替所引来源。

Delivery 只选择已核验 Claim 的展示顺序和二级简短标题，同维度按首次出现聚合，缺维度保持
原顺序；不读取工具、不改写 Claim，不减少引用或日期/完整性限制。没有已核验矩阵的比较
采用分维度段落，原业务明细及逐主体投影不受影响。Chat 原 SSE 与持久化消费呈现后的正文。
新增纯呈现函数先验证原复合投影，保留 canonical text/hash 兼容，不迁移历史 seal。

本增量复用 FF_V2_GOAL_DOCUMENT_SYNTHESIS_V1，当前 .env/local=true、typed/example=false，
依赖原分析质量与全文能力；重启加载，关闭并重启恢复原 summary/禁用 comparison。
没有新开关、DTO、SSE 或第二套会话/分析管线，未改前端气泡和安全 Markdown。
最终自动回归、PC 合成截图和真实模型待验收状态统一记录在[原实施计划第 9 节](../plans/2026-10-16-internal-agent-delivery-and-auth-hardening.md#9-真实文档回答的连贯性已实施真实模型验收待完成)。
