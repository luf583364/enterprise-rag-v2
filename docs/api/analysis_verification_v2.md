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
