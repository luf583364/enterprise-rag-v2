# Analysis Input v2

状态：已按 Accepted 的销售物流五层主链 ADR 实现；当前仅作为后端 Evidence → Analysis 合同，未接入真实聊天 SSE。

## 目的

`AnalysisInputV2` 是受治理分析进入 Analysis 层的唯一密封输入。它把同一请求、计划、授权、运行时、
`AnalysisDirectiveV2`、`GovernedEvidenceBundleV2` 与 `EvidenceSufficiencyDecisionV2` 闭合在一个
可校验 artifact 中，不执行查询、工具调用或最终答案生成。

权威实现：`apps/api/app/domain/agent_run/analysis_input_v2.py`。

## Schema

```text
AnalysisInputV2
  schema_version = analysis-input.v2
  analysis_input_id
  revision >= 1
  request_ref: RequestRef
  plan_ref: PlanRef
  scope_grant_ref: ScopeGrantRef
  runtime_lineage_ref: RuntimeLineageRefV1
  directive_ref: AnalysisDirectiveRefV2
  directive: AnalysisDirectiveV2
  evidence_bundle_ref: VersionedArtifactRefV1
  evidence: GovernedEvidenceBundleV2
  sufficiency_decision_ref: VersionedArtifactRefV1
  sufficiency_decision: EvidenceSufficiencyDecisionV2
  handoff_mode: full | limited
  limitations[]
  conflicts[]: AnalysisInputConflictV2
  budget: AnalysisBudget
  handoff_at: AwareDateTime
  content_hash: Sha256
```

`AnalysisInputConflictV2` 使用 `analysis-input-conflict.v2`，保留 `conflict_id`、`requirement_id`、
至少一个且不重复的 `evidence_ids` 和 `reason_code`。Analysis 可以限制结论，但不能删除 Evidence 冲突。

## 强校验

- Directive、Bundle、Decision 的 ref、schema、revision 和 hash 必须与内嵌 artifact 完全一致。
- Request、Plan、ScopeGrant、RuntimeLineage、Directive 和 requirement coverage 必须跨 artifact 一致。
- 仅 `sufficient` 与 `stop_with_limitations` 可进入 Analysis；它们分别对应 `full` 与 `limited`。
- `limited` 必须保留全部上游 limitation；`full` 不得携带未解决冲突。
- metric、dimension、time role、filter policy、fact grain、dedupe key、unit 和 subject closure 必须完整。
- disabled 或 pending-owner-confirmation 的语义定义不得进入 Analysis；limited 定义必须显式保留 limitation。
- 数据质量门必须允许聚合，且必须覆盖查询使用的 DataProfile、grain 与 dedupe key。
- `handoff_at` 必须带时区、不得早于 sufficiency decision，并且必须早于 ScopeGrant 到期时间。
- `content_hash` 是除 `schema_version` 与 `content_hash` 外 payload 的 canonical SHA-256。

## `data_as_of`

`evidence_data_as_of()` 只从 Evidence 已绑定的 Execution result freshness 解析水位。所有已采用 Evidence
必须具有相同且已知的 `data_as_of`；不得以墙上时钟、查询期间或另一次 profile 查询补值。

## 运行与传输边界

该合同包含完整受治理 Evidence，只能通过请求级 artifact resolver 使用，不能写入普通 checkpoint、日志、
聊天消息或前端 payload。当前 `answer_view` SSE 仍使用 `answer-view-model.v1`；本合同未授权修改
`packages/shared-types`、`apps/web` 或事件 schema。
