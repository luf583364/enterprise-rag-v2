# ADR：Analysis Handoff 运行时中立合同 v1

## 状态

2026-07-24 Accepted，合同、纯服务、状态投影和当前运行时适配器已实现。
权威聊天接线、Shadow、Primary 切换和 LangGraph 引入不在本决策范围内。

## 背景

Batch 1 已发布 `AnalysisInputV1` 和 `VerifiedAnalysisSnapshotV2`，但尚缺少一个
能够表达以下四种正常结果的正式 Handoff：

- Evidence 充分，进入完整 Analysis；
- Evidence 有限制，带限制进入 Analysis；
- Evidence 尚需有界补证；
- 治理或证据条件拒绝进入 Analysis。

如果直接让当前 `ExecutionEvidenceOrchestrator` 构造 Analysis 输入，就会让
Evidence 编排器同时理解 Analysis 指令、预算和交付语义。以后切换 LangGraph
仍需重写相同判断，形成框架与业务规则耦合。

## 决策

增加独立、同步、确定性的 `AnalysisHandoffPort`：

```text
prepare(AnalysisHandoffRequestV1) -> AnalysisHandoffResultV1
```

默认实现 `AnalysisHandoffService`：

- 只读取不可变领域合同；
- 不访问工具、数据库、向量库、LLM、会话记忆或全局状态；
- 不读取系统当前时间；
- 使用调用方提供的幂等键和 handoff 时间；
- 使用类型化 outcome 表达正常控制分支；
- 只有 accepted 分支才构造 `AnalysisInputV1`。

增加独立 `AnalysisHandoffStateProjectionV1`。它表达 lifecycle、NextAction、
ArtifactRef 和安全 reason code，但不继承或嵌入任何编排框架对象。

## 为什么使用 `not_ready`

`delta_required` 不是授权拒绝或永久失败，而是“尚不能进入 Analysis，需要执行
一次受限补证”。因此 Handoff 使用 `not_ready`，而不是把它压缩成 `refused`。

这使当前服务和未来图运行时都能保持相同语义：

```text
not_ready -> request_bounded_delta
refused   -> terminal refusal
```

## 为什么不修改 AgentRunState v1

直接向现有状态合同增加 Analysis 字段会构成未版本化的跨层状态变更。Batch 2
先发布独立 State Projection：

- 当前服务可以将它适配到现有状态机制；
- 未来 LangGraph 可以将它映射到 TypedDict/State reducer；
- 正式接线时再由 owner 审批 `AgentRunStateV2` 或兼容扩展。

## LangGraph-ready 约束

长期稳定的是领域合同和 Handoff Port，不是当前适配器。

| 稳定对象 | 未来 LangGraph 角色 |
|---|---|
| `AnalysisHandoffRequestV1` | 请求级、非 checkpoint 的 node 调用输入 |
| `AnalysisHandoffPort` | node 依赖 |
| `AnalysisHandoffResultV1` | 请求级、非 checkpoint 的 node 业务输出 |
| `AnalysisHandoffStateProjectionV1` | reducer 更新 |
| `idempotency_key` | checkpoint/replay 去重键 |
| ArtifactRef/hash | checkpoint 恢复完整性校验 |

领域层禁止导入 `langgraph`、`langchain`、FastAPI、SQLAlchemy、Application
和 Infrastructure。未来框架适配器可以创建 `Command` 或图状态，但不能让这些
类型反向进入领域合同。

完整 Evidence 载荷不进入普通 graph state。图状态只保存 State Projection；
节点通过请求级受治理载荷解析器取得完整 Handoff/Analysis Input。Restricted
Replay 是否保存完整载荷继续由独立授权、加密、审计和 TTL 决定。

## 第一批兼容性复审

Batch 1 合同复审结论：

- 全部使用冻结、拒绝额外字段的版本化 Pydantic DTO；
- 支持 JSON dump/validate 往返，可进入图状态序列化边界；
- `AnalysisInputV1` 保留 request、plan、ScopeGrant、runtime、Bundle 和
  Sufficiency Decision 闭包；
- `VerifiedAnalysisSnapshotV2` 使用类型化 Claim、Calculation 和 Comparison，
  不依赖框架状态或 provider 对象；
- Analysis 领域文件没有 Application、Infrastructure 或编排框架依赖。

本批修正了 Batch 1 Handoff Decision 无法表达无 Analysis Input 分支的问题：
`analysis_input_ref` 改为条件字段，并增加 `not_ready` outcome 和完整边界引用。

## 当前运行时适配器

`ExecutionEvidenceAnalysisAdapter` 负责从当前
`ExecutionEvidenceRunResult` 解析与 final decision 精确匹配的 Bundle，并构造
稳定 Request。它不会进入领域层，也不被未来 LangGraph 复用。

如果 final decision 不能精确解析到唯一 Bundle，适配器 fail closed。

## 失败语义

| 条件 | 结果 |
|---|---|
| Bundle/Decision ref 或 hash 不一致 | 合同拒绝 |
| handoff 早于 decision | 合同拒绝 |
| ScopeGrant 已过期 | typed `refused` |
| comparison subjects 超出 Evidence requirements | typed `refused` |
| sufficiency 为 `delta_required` | typed `not_ready` |
| sufficiency 为 `refused` | typed `refused` |
| accepted 但没有 Analysis Input | 合同拒绝 |
| terminal 结果携带 Analysis Input | 合同拒绝 |

## 兼容与回滚

- 不修改 ChatService、SSE、Container 或权威答案；
- 不增加运行时数据访问能力；
- 不增加 Feature Flag；
- 不修改 `AgentRunState v1`；
- 当前回滚方式是不调用新 Handoff 服务；
- 正式主链接线必须另行增加默认关闭的真实运行时开关及四份配置镜像。

## 测试门禁

- 合同闭包与 JSON round trip；
- full、limited、not_ready、refused；
- ScopeGrant 到期；
- 幂等重放；
- Portable State Projection；
- 当前运行时适配；
- Protocol fake 替换；
- AST 依赖禁入；
- Batch 1 Analysis 合同回归。

## 参考

- `docs/decisions/2026-07-24-evidence-analysis-boundary-v1.md`
- `docs/api/analysis_input_v1.md`
- `docs/api/analysis_handoff_v1.md`
- `docs/api/evidence_sufficiency_delta_v1.md`
- `docs/decisions/2026-07-20-four-layer-ragflow-capability-alignment.md`
> Compatibility update (2026-07-26): this v1 decision remains valid for the
> current Shadow-compatible runtime. The additive contract decision
> `2026-07-26-evidence-analysis-handoff-v2.md` closes Routing decision lineage
> and Handoff Request/Result artifact verification. EA-01 does not replace the
> v1 service or wire v2 into the main chain.
