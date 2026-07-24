# Evidence Sufficiency 与 Bounded Delta v1

状态：EE-09 implemented；非权威运行时合同，等待 owner / Claude 复核。

## 1. 目的

EE-09 解决 Execution 与 Evidence 之间最后一个闭环问题：Evidence 判断“现有证据是否足够”，但不能自己调用数据库、RAG 或工具；Execution 可以补执行，但不能把补执行变成越权重查或无限循环。

```text
GovernedEvidenceBundle revision N
  -> EvidenceSufficiencyJudge
  -> sufficient / refused / limited
  -> 或 EvidenceRequirementDelta v1
  -> DeltaReplanner + PlanValidator
  -> OrchestrationRuntime（最多再执行一次）
  -> GovernedEvidenceBundle revision N+1
  -> EvidenceGain + 最终 Sufficiency Decision
```

领域合同不引用当前 Service、LangGraph、MCP、Oracle、SQLite 或具体 RAG 类型。

## 2. EvidenceSufficiencyDecision v1

输出只有四种：

| outcome | NextAction | 含义 |
|---|---|---|
| `sufficient` | `continue_to_analysis` | 所有 requirement 已覆盖 |
| `delta_required` | `request_bounded_delta` | 证据不足，但仍有一次受限补证预算 |
| `stop_with_limitations` | `continue_to_analysis_limited` | 无预算、已用一次 Delta 或补证无增益 |
| `refused` | `refuse` | 合同、授权、hash、运行配置或数据泄漏风险不安全 |

Judge 必须精确验证 Bundle ref/hash、request、plan、ScopeGrant、runtime 和 Grant expiry。以下情况不得转成澄清或 Delta：

- request/actor/workspace、plan 或 runtime 不一致；
- ScopeGrant 不一致或已过期；
- restricted Evidence 混入普通 Bundle；
- Bundle ref/hash 不匹配或检测到泄漏风险。

## 3. EvidenceRequirementDelta v1

Delta 是 Evidence 对 Execution 的中立缺口描述，不是执行计划。它只携带：

- 未满足 requirement ID 与允许的 evidence kind；
- subject、时间、freshness、granularity/aggregation 和缺失维度；
- parent plan/bundle、原 ScopeGrant 与 runtime refs；
- 旧调用的 payload-free fingerprint/status/result hash；
- 禁止重复的确定性调用；
- 剩余 calls/elapsed 预算、生成时间和不晚于 Grant 的 expiry；
- 固定 `attempt_number = 1`。

合同 `extra=forbid`，禁止携带：

```text
tool_name / capability_id / SQL / provider / connector
physical table / database DSN / vector collection / customer adapter parameters
```

## 4. CallFingerprint 与重复执行

CallFingerprint 由父计划节点的工具语义、输入、requirement、source/entity/KB/document/attachment 范围和 Grant hash 确定，不受 plan revision、调度顺序或框架 node-result 包装影响。

- 已返回确定性 `ok / empty / denied` 的相同 fingerprint 不得重跑。
- 已成功的依赖只有携带匹配 `fingerprint + result_hash` 的 `PreservedDependencyRef` 才能复用。
- failed/timeout 是否进入唯一 Delta 仍受父计划、剩余预算和 PlanValidator 控制；Delta 不自行扩大 retry 次数。

## 5. DeltaReplanner 与 PlanValidator

Replanner 只能在父 `ExecutionPlan` 已有节点中选择覆盖全部未满足 requirement 的最小子图。生成的新计划必须：

- execution ID 相同、revision 恰好 `+1`；
- ScopeBinding、source binding、inputs 与全部资源范围不变；
- capability、source、entity、KB、document、attachment 不扩大；
- calls/elapsed budget 不超过 parent 与 Delta remaining budget 的交集；
- 所有依赖要么仍在子图，要么有已成功结果证明；
- selected fingerprint 与计划节点精确对应，且不在 forbidden 集合。

任一条件不满足即 `stopped` 或 `refused`，不能静默回退到宽查询。

## 6. 一轮上限与 EvidenceGain

每个 AgentRun 最多执行一次 bounded Delta。第二轮产生新的 plan revision、execution round、Batch 和累积 Bundle revision。`EvidenceGain` 只计算实质变化：

- 新 evidence hash；
- 新覆盖 requirement；
- 已解决 conflict；
- freshness 提升。

四项都为空时立即 `stop_with_limitations`；不会启动第三轮。初次“要求 Delta”和随后“无法执行/停止”的两个判定都保存在运行结果中，便于 EE-10 Trace 审计。

## 7. 数据控制、迁移与开关

- Evidence 仍不访问 DB、向量库、LLM、会话记忆或工具。
- Orchestrator 只协调相邻合同；数据访问仍由已授权 `OrchestrationRuntime` 执行。
- 未来切换 LangGraph 时，只需实现相同 Runtime/状态映射，Delta、Judge、Bundle 合同不变。
- EE-09 尚未接入权威聊天主链，因此没有新增可实际启流量的能力，也不创建伪 `.env` 开关。EE-11 必须一次性补齐真实 rollout flag、根 `.env` 中文注释、`.env.example=false`、local/example YAML、启停与回滚测试。

## 8. 主要实现位置

- `apps/api/app/domain/agent_run/sufficiency.py`
- `apps/api/app/domain/agent_run/delta_replanner.py`
- `apps/api/app/domain/agent_run/plan_validator.py`
- `apps/api/app/application/execution_evidence_orchestrator.py`
- `apps/api/app/domain/agent_run/evidence.py`
