# Analysis Output Envelope v1

## 1. 目的

`AnalysisOutputEnvelopeV1` 是 Analysis 向 Delivery 交付的唯一正式输入。它不是聊天答案，
也不是前端 DTO。它封闭以下内容：

- 已验证 Claim、Calculation、Comparison Matrix；
- 可供展示的已验证数据视图；
- 稳定 Limitation；
- request/plan/scope/runtime/release provenance；
- 是否允许进入 Delivery 的 typed outcome。

`RequestRef`、`PlanRef`、`ArtifactRef`、`ScopeGrantRef` 与 `RuntimeRef` 直接复用
`apps/api/app/domain/agent_run/execution_result.py` 的既有权威定义，不在本合同中创建缩减版
或第二套 lineage DTO。JSON 示例必须携带这些引用类型要求的全部字段。

## 2. 顶层 Schema

```text
AnalysisOutputEnvelopeV1
  schema_version = "analysis-output-envelope.v1"
  analysis_output_id: ContractId
  request_ref: RequestRef
  plan_ref: PlanRef
  scope_grant_ref: ScopeGrantRef
  runtime_ref: RuntimeRef
  verified_snapshot_ref: ArtifactRef | null
  verified_snapshot_hash: Sha256 | null
  outcome:
    | "deliverable"
    | "deliverable_with_limitations"
    | "not_ready"
    | "refused"
  verified_data_views: VerifiedDataViewV1[]
  limitations: AnalysisLimitationV1[]
  reason_codes: NonEmptyString[]
  data_as_of: AwareDateTime | null
  produced_at: AwareDateTime
  content_hash: Sha256
```

### Outcome 约束

| outcome | Snapshot Ref | Data View | Limitation | 可进入 Delivery |
|---|---:|---:|---:|---:|
| `deliverable` | 必须 | 可选 | 禁止 | 是 |
| `deliverable_with_limitations` | 必须 | 可选 | 至少 1 | 是 |
| `not_ready` | 禁止 | 禁止 | 可选 | 否，进入 bounded replan |
| `refused` | 禁止 | 禁止 | 可选 | 否，进入 terminal refusal |

`not_ready` 和 `refused` 不得携带部分事实结果，避免前端误把不完整输出当成正式答案。

## 3. VerifiedDataViewV1

`VerifiedDataViewV1` 解决 `VerifiedAnalysisSnapshotV2` 无法直接表达普通订单明细、指标集合和
时间序列的问题。

```text
VerifiedDataViewV1
  schema_version = "verified-data-view.v1"
  data_view_id: ContractId
  kind:
    | "record_set"
    | "metric_set"
    | "time_series"
    | "comparison_matrix"
  title_key: NonEmptyString
  subject_refs: ContractId[]
  columns: VerifiedDataColumnV1[]
  rows: VerifiedDataRowV1[]
  source_matrix_ref: ContractId | null
  source_calculation_ids: ContractId[]
  content_hash: Sha256
```

`title_key` 是受控本地化 key，例如 `delivery.order_details`，不是模型生成的任意标题。

### Column

```text
VerifiedDataColumnV1
  column_id: ContractId
  semantic_field_id: NonEmptyString
  label_key: NonEmptyString
  value_type:
    | "string"
    | "integer"
    | "decimal"
    | "percentage"
    | "currency"
    | "date"
    | "datetime"
    | "boolean"
    | "status"
  unit: NonEmptyString | null
  sensitivity: "public" | "internal" | "masked"
```

`semantic_field_id` 必须来自 Query Catalog、Metric Registry 或 owner 审核后的业务字段注册表。
Delivery/Frontend 不得根据数据库物理列名发明 label。

### Row 与 Cell

```text
VerifiedDataRowV1
  row_id: ContractId
  subject_ref: ContractId | null
  cells: VerifiedDataCellV1[]

VerifiedDataCellV1
  column_id: ContractId
  value: ScalarValue
  status: "supported" | "missing" | "conflicted" | "masked"
  evidence_ids: ContractId[]
  calculation_id: ContractId | null
  reason_code: NonEmptyString | null
```

约束：

1. 每一行必须且只能包含每个声明列的一个 Cell；
2. `supported` 必须有非空 value 和至少一个 Evidence ID；
3. `missing` 不得有 value，必须有 reason code；
4. `conflicted` 不得给确定 value，至少两个 Evidence ID，必须有 reason code；
5. `masked` 只允许携带已脱敏后的 display-safe value，不得携带原始值；
6. `calculation_id` 必须存在于 Snapshot 的 Calculation Lineage；
7. Evidence ID 必须存在于 Snapshot 顶层 evidence refs；
8. Data View 只能减少和组织已授权字段，不能扩大 scope。

Data View 自身负责矩形行列、Cell 状态、唯一 ID 和内容哈希校验。Evidence、Calculation、
Matrix 与 Verified Snapshot 之间的跨 Artifact 引用闭包由下一相邻层 Adapter/Planner 在解析
Snapshot 后校验；领域 DTO 不得为完成该校验而自行访问 Artifact Store。

## 4. AnalysisLimitationV1

```text
AnalysisLimitationV1
  schema_version = "analysis-limitation.v1"
  limitation_id: ContractId
  code: NonEmptyString
  message: NonEmptyString
  severity: "info" | "warning" | "blocking"
  related_claim_ids: ContractId[]
  related_data_view_ids: ContractId[]
  evidence_ids: ContractId[]
```

为兼容 `VerifiedAnalysisSnapshotV2.limitations: tuple[str]`，迁移 adapter 使用：

```text
limitation_id = sha256(snapshot_id + "\n" + limitation_text)
code = "ANALYSIS_LIMITATION_LEGACY_TEXT"
```

不得使用数组下标作为 Limitation ID。

## 5. 内容哈希与幂等

`content_hash` 使用仓库现有 `canonical_sha256`，排除：

- `schema_version`
- `content_hash`

同一个 `analysis_output_id`：

- 相同 hash：幂等重放；
- 不同 hash：`ANALYSIS_OUTPUT_IDEMPOTENCY_CONFLICT`，fail closed。

`produced_at` 由调用方传入，不在领域对象内部读取系统当前时间。

## 6. Checkpoint-safe Projection

完整 Envelope 不进入普通 LangGraph state。图状态只保存：

```text
AnalysisOutputProjectionV1
  schema_version = "analysis-output-projection.v1"
  idempotency_key
  analysis_output_ref: ArtifactRef | null
  outcome
  verified_claim_count
  data_view_count
  limitation_count
  next_action:
    | "continue_to_delivery"
    | "continue_to_delivery_limited"
    | "request_bounded_replan"
    | "refuse"
  reason_codes
```

Reducer 不得合并完整 Claim、Cell、Row 或 Citation。

## 7. 示例

```json
{
  "schema_version": "analysis-output-envelope.v1",
  "analysis_output_id": "analysis-output-01",
  "request_ref": {
    "request_id": "req-01",
    "trace_id": "req-01",
    "agent_run_id": "run-01",
    "actor_id": "actor-01",
    "workspace": "business",
    "query_envelope_hash": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "context_packet_id": "context-01",
    "context_packet_revision": 1
  },
  "plan_ref": {
    "route_plan_id": "route-plan-01",
    "route_plan_revision": 1,
    "route_plan_hash": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "execution_plan_id": "execution-plan-01",
    "execution_plan_revision": 1,
    "execution_plan_hash": "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"
  },
  "scope_grant_ref": {
    "grant_id": "scope-01",
    "grant_version": "v1",
    "grant_hash": "dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
    "scope_outcome": "full",
    "issued_at": "2026-07-25T09:00:00+08:00",
    "expires_at": "2026-07-25T18:00:00+08:00"
  },
  "runtime_ref": {
    "release_id": "release-20260725",
    "runtime_data_profile_id": "validation-snapshot",
    "runtime_data_profile_version": "v1",
    "capability_registry_version": "v1",
    "source_binding_version": "v1",
    "policy_snapshot_version": "v1",
    "contract_version": "tool-result.v1"
  },
  "verified_snapshot_ref": {
    "artifact_id": "vas-01",
    "revision": 1,
    "artifact_hash": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee"
  },
  "verified_snapshot_hash": "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
  "outcome": "deliverable_with_limitations",
  "verified_data_views": [],
  "limitations": [
    {
      "schema_version": "analysis-limitation.v1",
      "limitation_id": "lim-01",
      "code": "ANALYSIS_DATA_AS_OF_UNKNOWN",
      "message": "证据未提供明确的数据截止时间。",
      "severity": "warning",
      "related_claim_ids": [],
      "related_data_view_ids": [],
      "evidence_ids": []
    }
  ],
  "reason_codes": ["ANALYSIS_VERIFIED_WITH_LIMITATIONS"],
  "data_as_of": null,
  "produced_at": "2026-07-25T10:00:00+08:00",
  "content_hash": "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
}
```

## 8. 验收测试

- JSON dump/validate round trip；
- 四个 outcome 的闭包测试；
- Snapshot ref/hash mismatch；
- Data View 完整笛卡尔 Cell 测试；
- missing/conflicted/masked 状态测试；
- Evidence/Calculation 引用闭包；
- scope 过期；
- content hash 与幂等冲突；
- ordinary graph state 不含业务 payload 的 AST/contract 测试；
- V2 Snapshot legacy adapter 测试。
