# OperationSnapshot v1 管理端只读合同

状态：Batch A 已实现并通过 Task 6 安全与兼容验收；是否进入 Batch B 或生产切流仍由 Owner Gate 决定。

## 1. 目的和边界

`OperationSnapshotV1` 是管理员诊断一次已记录请求时使用的 payload-free 读取投影。它把
现有 Query Log、Audit、Span、Evidence 统计和 Shadow/Comparison 状态收敛成五层视图，
但不替代这些数据的权威存储。

本合同不是：

- 五层运行时 Artifact；
- checkpoint 或 Restricted Replay；
- 用户聊天/SSE DTO；
- 完整 Query、答案、Evidence、SQL 或 Prompt 的读取接口；
- 生产配置、发布或回滚命令。

合同版本：

```text
operation-snapshot.v1
```

## 2. API

Batch A 只新增详情读取：

```http
GET /api/admin/operations/requests/{request_id}
```

请求列表继续复用：

```http
GET /api/observability/queries
```

前置条件：

- `FF_V2_UI=true`；
- `FF_V2_OBSERVABILITY=true`；
- 服务端认证身份满足 `require_admin`；
- `request_id` 长度与字符集校验通过。

未知、过期或不在 Query Log 窗口内的请求返回：

```json
{
  "detail": {
    "code": "operation_snapshot_not_found",
    "message": "Operation snapshot is unavailable."
  }
}
```

错误不能说明隐藏资源、内部存储、保留策略或授权细节。

## 3. 合同形状

```text
OperationSnapshotV1
  schema_version: operation-snapshot.v1
  request_id
  trace_id
  generated_at
  overall_status
  runtime
  stages[5]
  availability[]
  audit_summary
```

### 3.1 Overall status

```text
complete
partial
legacy_only
failed
refused
clarification_required
```

`complete` 只表示五层 Primary 运营投影闭合，不代表答案业务质量已经由人工确认。
Shadow 结果不能把 `overall_status` 提升为 `complete`。

### 3.2 RuntimeVersionProjectionV1

```text
release_id?
configuration_version?
capability_registry_version?
data_profile_version?
source_binding_version?
policy_snapshot_version?
index_versions[]
```

字段只允许安全 ID、版本或 hash。缺失保持 `null`/空数组，不使用 `unknown-v1` 等伪版本。

### 3.3 OperationStageV1

`stages` 固定为以下顺序且每层恰好一个：

```text
query_routing
execution
evidence
analysis
delivery
```

每个阶段形状：

```text
layer
status
authority
source_kinds[]
duration_ms?
artifact_refs[]
metrics[]
reason_codes[]
```

状态枚举：

```text
succeeded
limited
failed
rejected
clarification_required
shadow_only
not_recorded
not_applicable
```

权威性枚举：

```text
primary
shadow
legacy
none
```

允许的数据来源：

```text
query_log
audit
runtime_span
evidence_store
execution_evidence_comparison
analysis_shadow
delivery_shadow
```

### 3.4 SafeArtifactRefV1

```text
artifact_type
artifact_id
artifact_hash?
revision?
```

允许的 `artifact_type`：

```text
query_envelope
route_plan
execution_plan
execution_batch
evidence_bundle
analysis_output
delivery_plan
answer_view
```

不允许自由文件路径、URL、表名、数据库行 ID、连接器凭证或内部对象 repr。

### 3.5 SafeMetricV1

```text
name
value
unit: count | ms | fraction | tokens | bytes
```

Batch A 指标白名单：

```text
routing.goal_count
routing.missing_requirement_count
execution.node_count
execution.failed_node_count
execution.round_count
execution.tool_call_count
evidence.item_count
evidence.requirement_count
evidence.covered_requirement_count
evidence.conflict_count
evidence.limitation_count
analysis.candidate_claim_count
analysis.verified_claim_count
analysis.rejected_claim_count
analysis.limitation_count
delivery.section_count
delivery.block_count
delivery.citation_count
```

服务不得把未知 attribute 名和值原样转换成 metric。

### 3.6 AvailabilityV1

```text
source_kind
status: available | not_recorded | disabled | expired | unavailable | rejected
reason_codes[]
```

Availability 表达数据能否被运营投影读取，不表达业务层成功与否。

### 3.7 AuditSummaryV1

```text
record_count
allowed_count
denied_count
failed_count
reason_codes[]
```

不返回数据库槽位、Query ID、原始 reason、客户字段或策略正文。

## 4. 投影优先级

同一阶段存在多个来源时：

```text
Primary runtime span / authoritative Artifact ref
  > governed Primary store summary
  > Shadow comparison
  > Legacy QueryLog aggregate
  > none
```

较低优先级来源可以补充 availability，但不能覆盖更高优先级的 status、authority、
artifact ref 或 reason code。

## 5. 不变量

1. `request_id == trace_id`；
2. `stages` 固定五项、顺序固定、层名唯一；
3. `authority=none` 时不得携带 Artifact ref；
4. `shadow_only` 必须使用 `authority=shadow`；
5. `not_recorded/not_applicable` 不得伪造 duration 或成功 metric；
6. reason code 去重并符合大写安全格式；
7. metric 名必须在固定白名单内，值必须非负且有界；
8. Artifact hash 如存在必须为小写 SHA-256；
9. 合同 `extra=forbid`，未知字段拒绝；
10. 响应不得包含 `query`、`answer`、`preview_text`、`sql`、`prompt`、`credential`、
    `raw_row`、`connection` 或自由 `metadata` 字段。

## 6. 读取算法

```text
1. require_admin
2. validate request_id
3. read Query Log anchor
4. if absent -> safe 404
5. initialize five not_recorded stages
6. read and project allowlisted spans
7. read Evidence counts/provenance summary
8. read optional Comparison/Shadow safe projections
9. aggregate safe Audit counts
10. resolve authority and overall status deterministically
11. validate OperationSnapshotV1
12. return
```

步骤 6～9 的可选来源缺失可以产生部分快照。任何来源都不得在读取期间触发数据工具、
检索、模型、Analysis、Delivery、Replay 解密或生产写操作。

## 7. 兼容与回滚

- 新接口不修改 `/api/observability/queries`、`/evidence` 或 `/spans`；
- 前端先在新详情可用时消费快照，失败时保留现有 Legacy QueryLog 页面；
- 关闭 `FF_V2_UI` 或 `FF_V2_OBSERVABILITY` 并重启后，新管理读取不可用；
- 回滚前端或取消新 router 注册不会影响聊天、SSE、Trace 写入或历史数据；
- 不删除任何 Evidence、Span、Comparison、BadCase 或 Audit 数据。

## 8. 必须测试

- 合同未知字段、非法 reason、非法 metric、非法 hash 拒绝；
- 五层顺序和 authority/status 闭包；
- 管理员成功，匿名/普通角色/普通 API Key 拒绝；
- 完整 Primary、部分、Legacy、Shadow-only enrichment；
- Query Log 不存在时安全 404；
- 可选 store 不可用时部分结果；
- 响应 JSON 不包含 SQL、Prompt、客户行、凭证和自由 metadata；
- 聚合服务使用 fake readers，证明无运行时副作用；
- 关闭 UI/Observability 后聊天和旧 SSE 行为不变。
