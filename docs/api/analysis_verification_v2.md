# Analysis Verification v2

状态：deterministic verifier、Snapshot Builder 与状态投影已实现，并被附件主链复用；
其他能力接入状态以 operating guide 为准。2026-09-05 修复解释核验与部分失败传播。

## 1. 主流程

```text
AnalysisInputV1
+ AnalysisCandidateSetV1
-> ClaimVerifierV2
-> AnalysisVerificationResultV2
-> VerifiedSnapshotBuilderV2
-> VerifiedAnalysisSnapshotV2
```

## 2. 验证规则

Verifier 重新读取封存 `GovernedEvidenceBundle`，不能信任 Strategy 声明。

它校验：

1. Candidate Set 的 Analysis Input ref/hash；
2. Evidence ID、hash 和 requirement；
3. subject、entity、period 和 data_as_of scope；
4. 标量值和单位；
5. Comparison Matrix 完整网格；
6. supported/missing/conflicted/ambiguous 状态；
7. Calculation verifier 决策；
8. Semantic verifier 决策；
9. Interpretation premise 闭包及解释正文的独立语义核验；
10. 所有输出引用闭合。

`premise_bound_interpretation` 的全部前提须先 verified；这只决定是否允许开始
核验，不能直接证明新文本。解释所绑定 Evidence 不得超出已验证前提的支持集合，
并必须再次调用既有 `SemanticEntailmentVerifierPort` 核验其中每项事实和关键数字。
合理推断和建议不要求逐字引用，但须由证据支持，不能虚构金额、期限、义务或保证。
两种语义模式共用前提调度和剩余 deadline，不重新分配或扩大模型调用预算。

没有 Semantic Verifier 时，`semantic_entailment` 和 `premise_bound_interpretation` Candidate 使用
`ANALYSIS_SEMANTIC_VERIFIER_UNAVAILABLE` 拒绝，不能依靠字符串相似度或模型
自证通过。

没有 Calculation Verifier 时，registered calculation 同样 fail closed。

### 知识库的逐段事实核验（2026-12-22）

知识库单条与批量语义核验在原来的一次 `knowledge_verify` 中核对各项断言。服务端将
复合 Claim 的原文按顺序无损分段，用 `parts` 代替核验提示内的 `text`。相邻分段共同
表达条件、例外、范围或表格结构时，仍按同一条 Claim 理解。分隔符只定位内容，
不能证明一段只有一个断言。模型须核对每段里的全部断言。单段仍用 `text`。

复合 Claim 的私有回执要求 `checks` 与各段逐一对应，保留原 Claim 标识和完整引用集合。
一般规则（`rule`）与应用例外后的个案结论（`applied`）分别判断。普通事实或上下文
须受支持（`supported`）。缺失、超量或非法回执按协议错误处理。任何不支持的断言
（`unsupported`）均拒绝该 Claim，不拼接其余段落。冲突（`conflict`）阻断本组，
不得按缺项保留相反结论。单段通过 `outcome` 标记冲突或全文缺失。

断言整份文档未记载某项（`absence`）须先排除反证，再核对已核准的 V4 全文任务
与所引文件的完整证据集合。片段、同名或多次命中均不构成全文证明。说明当前片段
不足以作出判断，以及引用文档明示的禁止条款，均不等同于全文缺失。

分段仅用于 Analysis 内部。原有调用次数、令牌和时间预算、公开 DTO、引用、快照和
Delivery 保持不变。核验器若将矛盾内容误报为全部支持，结构校验本身无法证明语义正确。

## 3. Verification Result

Outcome：

- `verified`
- `verified_with_limitations`
- `budget_exceeded`
- `refused`

只有前两个 outcome 可以携带 verified output。后两个 outcome 禁止携带部分
Verified Claim 或 Matrix。

Result 自身验证所有 Evidence、Matrix、Calculation 和 premise 引用，Snapshot
Builder 不接收开放引用。

核验服务异常、空/非法响应及预算耗尽不等同于已完成的“不支持”判断。存在仍可
交付的已验证内容时，Verification 保留具体安全原因码，并向 Snapshot 传播
`ANALYSIS_SEMANTIC_VERIFICATION_INCOMPLETE` 实质限制。真正不被证据支持的候选
保留 `ANALYSIS_CANDIDATE_CLAIMS_REJECTED`；这些内容剔除限制不能被 Delivery 隐藏。
没有可验证输出时仍拒绝交付。Delivery 按内容损失输出 `partial`，仅缺少业务
时效元数据不自动等同于部分内容失败。

## 4. data_as_of

`data_as_of` 只来自实际 Evidence freshness。不得使用检索时间、Bundle 构建时间
或当前系统时间冒充业务数据时间。

当所有已使用 Evidence 都没有已知 `data_as_of` 时：

- 值保持 `null`；
- 必须携带 `ANALYSIS_DATA_AS_OF_UNKNOWN`；
- outcome 必须是 `verified_with_limitations`。

## 5. Snapshot Build

Snapshot Builder 只读取 Analysis Input 和 Verification Result：

- verified → built；
- verified_with_limitations → built；
- budget_exceeded → not_ready；
- refused → refused。

构建过程不读取数据库、向量库、工具、旧 EvidenceBundle 或任意 `dict`
projection。

## 6. Checkpoint-safe Projection

`AnalysisStateProjectionV1` 只包含：

- Analysis Input ref；
- Candidate Set ref；
- Verification Result ref；
- 可选 Snapshot ref；
- outcome/next action；
- Claim、Matrix、limitation 计数；
-安全 reason codes。

它不包含 Evidence、Claim 正文、业务值、完整 Matrix、Prompt 或 Provider 响应。
未来 LangGraph reducer 只消费该投影。

## 7. 可选的简短语义拒绝说明

`SemanticVerificationDecisionV1` 增加可选 `unsupported_summary: str | null`，trim 后非空、最多 200 字符、严格字符串，仅 unsupported 可以携带。临时附件 verifier 的提示明确要求在原来的同一次 unsupported 响应中提供此字段，并在 JSON 示例中展示；兼容解析仍接受旧的 outcome/evidence_ids 两字段响应，其他未知字段、超长/空白/错误类型、supported 携带非空说明仍拒绝。说明是可供原修订使用的具体断言不匹配或证据缺口摘要，不是隐藏推理、逐步思考或新增证据；不要求新的审核调用，不改变 512 输出预算和原截止时间。

上述为早期协议记录。当前附件核验使用逐项回执，原模型回包预算内的有效拒绝诊断完整进入既有修订字段，保留每条诊断中的限定条件。详情见 [附件分析核验合同](attachment_full_text_analysis_v1.md)。

`ClaimVerifierV2` 的单项、并发和批量路径将合法的 `ATTACHMENT_SEMANTIC_NOT_ENTAILED` 说明传入原 `ClaimRejectionV2`；scope、输入、时限或供应商失败不借此变成内容修订。说明本身不参与是否准入的判断，不替代 Evidence ID、前提或范围检查，不进入 verified Claim。记录行也可在原拒绝记录中保留说明；是否允许修订仍由既有 document review 合同决定。

字段为 None 时序列化完全省略，保留旧 decision/rejection 的 canonical JSON 与 hash，不向旧对象添加 null 字段。此诊断属于内部拒绝元数据，checkpoint-safe projection 仍只有原引用和安全计数；不新增公共 AnswerView/SSE 字段。

## 附件请求覆盖回执（2026-11-04）

### 当前 v2 接缝（2026-11-05）

本节后续 v1 说明保留作历史合同。新附件覆盖调用产生
`attachment-request-coverage.v2`；同一内部回执类型仍读取 v1，新增可选字段为空时不序列化，
不重写历史对象的 hash。复用版本更新为 v2，旧正判不能作为新请求的当前验收。
不改变公共 SSE/AnswerView，不增加核验调用或第二份任务计划。

当前请求输入补传既有 Directive 的 `time_scope`、`subject_refs`、`comparison_spec`、
`requested_output_shapes`、`completeness_policy` 与 analysis kind；原完整请求仍是权威。
复用同文件/版本的 Evidence coverage 投影，保留准入分块数量、截断、检索子集和原执行覆盖状态，
不能把它们当作源文件中的业务日期或穷尽证明。

v2 的 `answered/uncertain` 必须有五个内部 `comparisons`（object、operation、time、output、condition）；
这是同一个要求的对照字段，不是新规划或新增五个任务。每项为 matched/unknown/missing/not_applicable，
带具体原因；matched/unknown 以 `answer_quotes[{claim_id,text}]` 指向候选的实质正文、条目或单元格。
操作不能 not_applicable。服务端验证引用归属及片段确实位于候选内容中；标题、来源摘录或核验者临时
编出的回答不能代替用户实际收到的内容。这里的逐字锚定仅比较候选和其回执，**不要求摘要与原文逐字一致**。

存在 missing 时，服务端将整体正判归约为 unfulfilled，并将具体缺口送入既有 draft review/revise；
unknown 不能归约为确定答案。uncertain 还必须有 `uncertainty`、`resolution` 两个实际候选片段，
分别承载来源边界和解决未知所需信息/原因。字段或锚定错误是协议失败，走原一次技术修复；
不是事实不成立，也不授权主模型任意改写正确内容。源不足应补答有依据的未知，未读取的必要范围
仍经原 Execution/Evidence 读取，不能越权或无限循环。

语义核验删掉必要 Claim 后，原 missing/limitations 计算继续生效。Delivery 除检查呈现 IDs，
还检查对应正文确实保留片段：finding 绑定自身 claim_id，summary 允许同 Claim 分段展示；只忽略
排版空白，不改变字词。缺失仍返回既有 REQUIREMENT_NOT_PRESENTED，不反向要求 Analysis 改写。

这些对照仍由模型判定。模型若错误地把约束判为 matched/not_applicable，即使锚定有效仍可能误放行；
结构检查不证明语义准确。旧回包拒绝、受控缺项驱动补答和本地交付回归均须与真实模型验收区分。

本轮真实回包发现 answered 的可选 `explanation` 可为显式空白；私有输入适配将其归一化为 None，
不丢弃有效判定。uncertain/unfulfilled/context 的说明仍必须非空。Pydantic 覆盖格式错误通过原
技术失败对象保留可信字段位置和错误类型，传给既有一次协议修复；不透传输入值或任意异常文本，
不增加调用次数，不改真实性判定，也不借协议故障修改候选。

附件语义策略在已有 `ClaimVerifierV2` 接缝要求 `RequestCoverageVerifierPort`。
它使用当前 AnalysisDirective 的完整请求及显式必需维度、同一 Candidate Set 和准入 Evidence，
由同一个受治理的附件核验用途执行一次单独计量的覆盖任务。它检查遗漏，原逐项核验检查真实性；
覆盖判定不能把候选变为 verified，也不产生第二份计划、记忆或引用映射。

`request_coverage` 是内部可选 `attachment-request-coverage.v1` 回执，绑定 Analysis Input 和
Candidate Set 的 hash。每个服务器请求片段恰有一次判定：`answered`、`uncertain`、`unfulfilled`
或有解释的纯上下文 `context`。片段保留原请求文字；标点切分不表示已完成语义原子化，核验必须
结合完整请求处理复合要求。实质回答及有依据的未知必须引用具体候选 Claim IDs，未知还必须在
候选中说明所需信息。标题、引文相关、建议槽、笼统的“无法完成”均不能代替覆盖。
未解析的必需注册模板或 shared-available 维度不假装已覆盖，返回
`ATTACHMENT_REQUEST_COVERAGE_REQUIREMENTS_UNRESOLVED`；本修复不新增模板解析能力。

回包缺项、未知 Claim ID、超时、来源/用途拒绝分别按现有技术失败合同处理；技术失败不伪造
`unfulfilled` 语义结论。覆盖与真实性均使用同一剩余截止及发布配置，覆盖协议最多沿现有技术
修复路径重试一次。请求记录以私有 `task=request_coverage` 区分，仍使用既有
`verification_reduce/verification_repair` 操作及观测计量。

核验结束后，覆盖要求绑定的所有 Claim 必须仍然 verified。任一必需 Claim 被移除，产生
`ATTACHMENT_REQUEST_COVERAGE_INCOMPLETE` 和逐项未完成说明；技术故障产生
`ATTACHMENT_REQUEST_COVERAGE_UNAVAILABLE` 并保留原始 reason code。两者均不能得到 ready。
没有该可选字段的历史对象仍省略字段、保留原 canonical JSON/hash；新的附件语义调用缺少端口
则明确受限，不能用兼容行为绕过。其它 Analysis 策略不被隐式增加模型调用。

供应商在返回判定前拒绝请求，单独记录
`ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_REJECTED`（候选生成对应
`ATTACHMENT_SEMANTIC_PROPOSAL_PROVIDER_REJECTED`），不与已返回的无效核验回包混同。
单项、批量事实核验及请求覆盖核验的一次技术修复可保留服务端固定协议检查原因；不能转发任意模型错误文字、
扩大证据范围，或因修复反馈而放宽原逐项引用和判定要求。


### 请求覆盖 v3：完成度与信息确定性分离（2026-11-05）

依据负责人本轮明确指令，现有 Analysis-owned 覆盖回执升级为
`attachment-request-coverage.v3`；不新增规划、核验器或层间调用。Python 历史类名保留，
新回执不输出旧 `status`，使用两个维度：

| 字段 | 取值与含义 |
|---|---|
| `completion` | `answered` 已实质回应全部要求；`partial` 实质回应一部分且有明确缺项；`unanswered` 未实质回应；`context` 纯上下文 |
| `information_state` | `determinate` 候选给出了确定性回答（真实性仍须独立核验）；`bounded_unknown` 候选实际交付来源边界内的未知及解决它所需信息或原因；`not_assessed` 未取得该要求的实质回答 |

`answered + bounded_unknown` 是合法组合，不能因为未得到确定当前状态就变成未回应；也不能
把它改标为事实已确定。`determinate` 仅表示候选回答的性质，不等于 source-supported 或 verified。
建议、解释依原合同核验事实前提；覆盖回执不能把任何候选变为已核验事实。

有回应的项须保留五个 comparisons 和实际内容引文；`bounded_unknown` 另须有真实候选中的
`uncertainty`、`resolution` 引文及非空解释，引用仍绑定本项候选。仅声明未知类别、标题有“待确认”、
或正文存在某个词均不构成完成。相应来源边界和事实前提仍由既有逐项事实核验核对。
`partial` 必须有实际已回应内容及 missing 约束；`unanswered/context` 必须为 not_assessed。
unknown 对照不能标 determinate，missing 对照不能标完全 answered。技术失败只产生顶层
`failure_code`，不得伪造任何未知答案或完成度条目。

既有 `missing()` 通过 `effective_completion(available_claim_ids)` 根据核验后或实际交付仍存在的
必要 Claim 重算完成度：丢失全部则 unanswered，丢失部分则 partial；已实质回答的未知在内容完整
且真实性核验合格时可交付。Draft review 接收 partial/unanswered 的原要求与具体缺口，继续原补答、
补读和修订路径；Delivery 继续校验实际呈现的 Claim 及正文引文，不只检查 IDs。

兼容边界：v1/v2 仅接受原 status，保留原字段省略及 canonical JSON/hash；不为旧回执补填
新确定性。v3 必须显式携带两个新维度，拒绝混入旧 status；旧版本外壳亦不得装入新维度。
历史 uncertain 在完成度判断上仍属于已有实质回应，但不会被静默迁移成 v3 bounded_unknown。
新分析复用键包含 v3，旧回执不能当作新版本验证缓存复用；读取和展示历史不要求重写旧产物。
回退须一起恢复生产者、归约及调用方和版本复用键，不能仅将 v3 外壳改回 v2。

冻结案例的原文、候选和业务含义不变。新诊断预期另行版本化保存：C01 缺项仍不合格；C02 应为
answered + bounded_unknown 并具有实际未知及补充资料引文。旧 answered 回包没有第二维及引文，
不能直接升级为通过。此协议修复及离线验证均不证明模型下一次会正确分类，真实质量仍需受控验收。

### 同次核验的分量归约与协议恢复 v5（2026-11-05）

Analysis 私有回包版本为 `attachment-alignment.v5`，单项和批量入口共用原核验与归约器，
不增加裁判调用或层间合同。原服务器单元、来源 Q、候选身份不变。每个正判单元须给出
`parts`（连续候选片段及各自判定）和 `relations`（action_object、time_scope、polarity_condition）。
片段按顺序拼接必须精确覆盖候选单元；这只核对候选覆盖，不要求候选逐字复制来源。
关系不适用须有明确说明，不允许以缺少来源为“不适用”。所有适用分量和关系继续受原来源、
事实/建议/解释规则约束，不能借 proposal 或 presentation 改写已声明事实的性质。

服务器将任一分量/关系的不支持或不确定归约为整体不支持，即使模型整单元或总体标为正判。
具体缺口保留位置，送往既有 draft review/revise；不生成第二份事实或引用映射。
完整负判仍可使用原精简回包，不强制生成一套正判证明。未知 Q 属于范围错误，不进入格式修复。
旧正判裸回包不作为 v5 有效证明；历史记录保留，复用键加入此协议版本以防旧判直接复用。

覆盖检查、单项与批量核验的原一次协议修复，现在传入可信字段定位及上一份已解析的公开 JSON
回包。上一回包在单独标记的数据段内按不可信内容处理，不包含私有推理或任意供应商异常内容。
解析前的残缺输出不作为已解析回包。修复只纠正回执，原候选和来源不变；候选缺内容须报告缺项，
不得虚构引文。供应商故障、来源越界、语义不支持与无效格式继续保留各自原错误码和恢复路径。
所有输入、输出及剩余期限检查照常生效，不增加修复次数；无法容纳完整回执时明确技术失败。

边界：字符覆盖和结构归约不能证明模型完成了语义原子化，也不能阻止模型将每个分量与关系
同时误判。S02/R46 的旧裸正判不能再直接通过，仅证明程序合同变化；模型判断改善须以新的
受控真实结果证明。新回包较大，可能触及既有供应商期限或容量；不得据此自动扩大额度或改模型。

#### 建议子句角色修复 v5.1（2026-11-05）

私有版本更新为 `attachment-alignment.v5.1`，沿用 v5 回包字段及归约合同。类型为 recommendation
的子句保持 `proposal_with_embedded_facts`；不能仅凭位于首句、分号之后就认定为既成事实。
新建议和可选执行安排仍须绑定相关原文前提；其中的既成事实、时间、对象及关系仍逐项核验。
没有新增标签白名单或免核验通道，parts/relations、未知 Q、负判 fact_fragment 约束均保留。

本次修复依据真实第 53 轮中“频次可按个人时间安排”“开始时间和篇数由本人决定”被错误强制为
原文事实的输入与回包。位置规则撤除不证明模型能正确区分事实与建议；旧语义误判和冻结预期保留。
单项/批量 verifier_version 及既有分析复用键共同引用版本常量，避免复用旧角色规则判定；历史结果
不重写。回退应同时恢复本次角色逻辑、提示中的错误位置规则及版本常量，不能只改缓存版本。

#### 建议受众角色与同次分量核验 v5.2（2026-11-05）

`attachment-alignment.v5.2` 对明确的 `attachment-document.v2` recommendation 的 audience
使用 `proposed_recipient_with_embedded_facts`，通过 `proposed_action_unit_ids` 指向同候选已有正文
单元。它表示建议面向谁，不自动断言原文已记载该角色。批量入口将这些 ID 与所属候选一同限定，
不把表格列、自由文本或事实候选推定成受众。此前按“读者”等字面值免来源检查的受众白名单撤除。

受众正判和负判均在同一次既有回执内提交完整 parts/relations。仅这些 parts 必须声明
`part_role=proposed_recipient|asserted_fact`，连续拼接仍精确覆盖原字段；实际受众指定与其中声称
已经存在的资格、事件、关系须区分。提议受众检查适用性，事实分量保留事实支持或拒绝规则，
不能以 proposal、presentation 或推断替代事实支持。action_object 必须评估受众与所列动作的
适用性，不能仅检查来源是否出现这个称呼或标为不适用；适用性未知与否定保留各自原因。
所有正判仍须绑定相关 Q，任何事实或适用性分量负判仍使整体不支持，不新增裁判调用。

旧的“来源没提受众”裸负判缺少上述区分时，进入原有一次协议修复并反馈缺少角色和适用性判定，
不会由程序直接改为支持；不能修复则仍是明确技术失败。旧非受众回执形状兼容，历史回包不重写；
v5.2 经现有统一版本常量进入单项、批量核验及分析复用键。完整回包 schema 由实际解析 DTO
发送并纳入容量计算。回退须共同恢复受众输入角色、回执验证、版本和相关调用方。

边界：程序能检查分量完整、角色冲突和来源范围，不能保证模型将真实事实正确归类或准确判断
适用性。真实第53轮受众误拒保留为失败；受控修正回包及本地回归不能证明模型质量改善。

#### 同一负判的层级说明复用 v5.3（2026-11-05）

私有 `attachment-alignment.v5.3` 允许负 unit 缺省自身 `gap`，仅当同一回执中已有负 part 或
relation，且其 `verdict`、`reason` 均与 unit 一致，并提供非空的具体 `gap`。这是同一判定中
重复说明的复用，不推测原因，不更改事实标准，也不将负判转成正判。unit 显式给出的空白 gap
仍无效；不同原因、不同判定或没有具体说明的子项不能提供替代依据。

子项仍逐项执行原全文字符覆盖、全部关系、来源范围、证据、fact_fragment 和 gap 校验。
parts 或 relations 任何不合法都会使整份回执无效；负子项不得省略自己的 gap，不能借父级说明
通过。所有具体子 gap 及位置仍完整进入既有 unsupported_summary、draft review/revise，不能
只保留一个总括错误。正判逻辑及公开语义判定 DTO 均不改变，没有新增检查器或模型调用。

已有显式 unit gap 的合法回包继续兼容，历史记录不重写。单项、批量核验及分析复用键继续读取
同一版本常量，旧版本核验结果不会在新版本中直接复用；回退同时恢复本项验证规则与版本。
依据为第54轮 S03：模型已经在分量与动作对象关系中给出具体否定理由，却因未重复 unit gap
成为协议失败。修复不豁免 H02 将别的单元内容塞入 parts 的错误，也不证明未来模型判断正确。

#### 分句边界回执兼容 v5.4（2026-11-05）

私有 `attachment-alignment.v5.4` 保持候选全文、来源、服务端 unit 文本及字符位置不变。
仅当 parts 按序拼接恰等于 unit 去掉一个末尾中文逗号，且后继 unit 在同一字段紧接该位置时，
允许回执不重复这个服务端分句分隔符。逗号与原 segments 使用同一常量；整个字段结尾、
非连续位置、不同字段、其它终止符、内部标点、正文字符、数字或否定词缺失均不适用。
没有补写或改写模型原回包，也不接受重排、重叠、插字或跨单元拼接。

这只兼容分句边界的表示。原有各 part/relation 的证据、语义判定、事实片段及完整关系检查
继续执行；无证据 presentation 仍拒绝，负分量仍使整项不支持。公开 DTO 与业务准确性标准
不变。旧完整字符回执继续有效；单项、批量与复用键统一读取新版本，回退恢复规则及版本。
原始第55轮 S04 首包仍被拒绝，修复包的本地原样回放可以证明程序消费已有合法建议判定，
不能证明未来模型会准确判断，也不能把该案例通过当作通用业务链通过。
