# Analysis Handoff v1

> Compatibility notice (2026-07-26): v1 remains unchanged for the current
> Shadow-compatible path. The additive v2 contract closes Routing decision
> authority and replaces the unverifiable naked Result `request_hash` with a
> Handoff Request ArtifactRef. See `analysis_handoff_v2.md`. EA-01 does not
> enable a new runtime path.

状态：Batch 2 合同与纯服务已实现；尚未接入权威聊天主链。

## 1. 边界

Evidence 与 Analysis 之间的正式准备流程为：

```text
GovernedEvidenceBundle v1
+ EvidenceSufficiencyDecision v1
+ AnalysisDirective v1
+ AnalysisBudget v1
-> AnalysisHandoffRequest v1
-> AnalysisHandoffResult v1
-> AnalysisHandoffStateProjection v1
```

该流程只判断 Evidence 是否可以进入 Analysis，不执行检索、数据库查询、
工具调用、模型推理或最终答案生成。

## 2. AnalysisHandoffRequestV1

```text
schema_version = analysis-handoff-request.v1
idempotency_key
evidence
sufficiency_decision
directive
budget
limitations[]
handoff_at
```

Request 不重复声明 request、plan、ScopeGrant、runtime 等字段。这些绑定以封存
Evidence Bundle 为唯一来源，减少同一治理信息出现多个权威值的风险。

创建时必须验证：

1. Sufficiency Decision 指向相同的 Bundle ID、revision 和 hash；
2. handoff 时间不早于 sufficiency decision；
3. 时间带时区；
4. limitations 不重复。

## 3. AnalysisHandoffResultV1

结果是普通业务分支，而不是框架控制异常：

| outcome | AnalysisInput | 含义 |
|---|---:|---|
| `accepted` | 必须存在 | Evidence 充分，可完整分析 |
| `accepted_with_limitations` | 必须存在 | 可以分析，但必须保留限制 |
| `not_ready` | 禁止存在 | 需要回到有界补证 |
| `refused` | 禁止存在 | 治理或证据条件禁止分析 |

Result 保留输入 request hash、幂等键、Handoff Decision，以及可选的
`AnalysisInputV1`。Decision 精确绑定 request、plan、ScopeGrant、runtime、
Bundle、Sufficiency Decision 和可选 Analysis Input。

## 4. 确定性与幂等

- 服务内部不得读取当前时间；
- `handoff_at` 和 `idempotency_key` 必须由调用方提供；
- ID 和 hash 仅由封存输入计算；
- 相同 Request 重放必须产生完全相同的 Result；
- 普通 Trace 只保存 ref、hash、状态和安全 reason code。

## 5. AnalysisHandoffStateProjectionV1

State Projection 是编排框架中立的 reducer 输入：

```text
idempotency_key
handoff_result_hash
target_lifecycle
next_action
evidence_bundle_ref
sufficiency_decision_ref
analysis_input_ref?
reason_codes[]
```

映射：

| Handoff outcome | lifecycle | next_action |
|---|---|---|
| `accepted` | `ready_for_analysis` | `continue_to_analysis` |
| `accepted_with_limitations` | `ready_for_analysis` | `continue_to_analysis_limited` |
| `not_ready` | `delta_required` | `request_bounded_delta` |
| `refused` | `refused` | `refuse` |

本合同不修改 `AgentRunState v1`。当前运行时或未来图运行时自行将该投影映射到
自己的状态版本。

## 6. LangGraph 兼容边界

未来 LangGraph 接入时：

- Handoff Request 是节点的一次性领域调用输入，不写入普通 checkpoint；
- `AnalysisHandoffPort` 是节点依赖；
- Handoff Result 是一次性领域输出，图状态只接收其 State Projection；
- State Projection 映射为 reducer 更新；
- `not_ready` 映射到有界补证条件边；
- `refused` 映射到终止边；
- `idempotency_key`、ArtifactRef 和 hash 用于 checkpoint 恢复校验。

领域合同禁止出现 `StateGraph`、`Command`、`Send`、checkpoint 对象、框架回调
或 LangGraph 私有状态。框架只负责调度，不重新实现 Evidence/Analysis
业务判定。

由于 Handoff Request、Result 和 Analysis Input 含完整 Evidence，它们只能存在于
受控请求生命周期或受限 Replay 中。可持久化的普通图状态仅包含
`AnalysisHandoffStateProjectionV1` 中的 ref、hash、状态和安全 reason code。

## 7. 当前运行状态

当前 `ExecutionEvidenceAnalysisAdapter` 只负责把现有
`ExecutionEvidenceRunResult` 转换为稳定 Handoff Request。它是可删除的当前
运行时适配器，不属于长期领域合同。

本批未修改 ChatService、SSE、Container、FeatureFlags 或权威答案路径，因此
无需重启，关闭和回滚等同于不调用该新服务。
