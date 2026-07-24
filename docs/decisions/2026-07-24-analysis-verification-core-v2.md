# ADR：Analysis Candidate 与 Verification Core v2

## 状态

2026-07-24 Accepted for Batch 3 implementation。权威聊天接线、真实 LLM
Strategy、Delivery 渲染、动态 token 和 LangGraph 引入不在本决策范围内。

## 背景

Legacy `ClaimVerifier` 消费旧 `EvidenceBundle`，读取开放 `content dict`，并通过
文本关键词处理因果语言。Legacy `VerifiedSnapshotBuilder` 输出 `list[dict]`。
它们不能验证 `GovernedEvidenceBundle` 的 hash、scope、coverage、conflict 和
subject binding。

对比类问题还存在一个系统性风险：如果一条 Evidence 同时绑定多个主体但只含
一个值，分析层可能把该值复制给所有主体，形成虚假对比。

## 决策

引入三段式 Analysis Core：

```text
Strategy proposal -> deterministic verification -> immutable Snapshot
```

Strategy 只产生 Candidate。Verifier 是唯一能把 Candidate 升级为 Verified
Claim/Matrix 的组件。Snapshot Builder 只封存 Verification Result。

## Structural Strategy

本批默认 Strategy 只处理类型化 Evidence：

- MetricObservation；
- BusinessRecord；
- DocumentSupport 的精确摘录；
- 完整 Comparison Matrix。

不执行自然语言语义推断。需要语义蕴含的 Claim 通过可替换
`SemanticEntailmentVerifierPort`；本批不提供真实模型实现。

## 对比安全

完整矩阵在填值前确定。任何主体或维度都不能因未命中而消失。

- 单主体精确绑定：可填值；
- 多主体单值：`ambiguous_subject`；
- 无值：`missing`；
- 多个不同值：`conflicted`。

歧义值不得复制，冲突值不得挑选一个作为事实。

## Budget 行为

Analysis Budget 是硬上限。超过 Claim 或 Cell 上限时返回
`budget_exceeded`，不产生部分 Candidate，不构建 Snapshot，不进入 Delivery。

这与最终文本 token 不同。本批保证结构化分析结果不会因为预算被静默删行；
Delivery 的 token continuation 后续消费完整 Snapshot 实现。

## data_as_of

未知业务时间保持未知。使用 Bundle build time 或 retrieval time 填充
`data_as_of` 会混淆“何时找到证据”和“证据描述哪个时间”，因此禁止。

未知值必须携带 limitation。

## LangGraph-ready

稳定对象：

- `AnalysisStrategyPort`
- `AnalysisCandidateSetV1`
- `AnalysisVerificationResultV2`
- `VerifiedAnalysisSnapshotV2`
- `AnalysisStateProjectionV1`

完整 Candidate、Verification 和 Snapshot 是请求级或 Restricted Replay 载荷。
普通 checkpoint 只保存 State Projection。

框架可以把 Strategy、Verification 和 Snapshot Builder 映射为独立节点，也可以
在当前服务适配器中顺序调用；领域合同不随编排框架变化。

## Legacy 兼容

- Legacy ClaimVerifier 保留；
- Legacy Snapshot Builder 保留；
- ChatService、AnswerService、SSE 和 Container 不变；
- 不新增运行时数据访问；
- 不新增 Feature Flag；
- 回滚方式是不调用 Batch 3 服务。

正式接线必须另行通过 owner gate，并新增真实 default-off runtime flag 及四份
配置镜像。

## 测试门禁

- 完整多主体对比；
- missing/conflicted/ambiguous；
- Evidence 值与 scope 篡改；
- Budget 不产生部分输出；
- Semantic/Calculation port 缺失时 fail closed；
- premise 闭包和循环；
- data_as_of unknown limitation；
- Snapshot 重放；
- checkpoint payload safety；
-框架依赖禁入；
- Batch 1/2 和 Execution/Evidence 回归。
