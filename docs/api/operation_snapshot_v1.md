# OperationSnapshot v1 管理端只读合同

状态：`CURRENT_PRIMARY`（管理控制面只读能力）。

## 1. 目的和边界

`OperationSnapshotV1` 是管理员诊断一次已记录请求时使用的 payload-free 读取投影。它把
现有 Query Log、Audit、Span 和 Evidence 统计收敛成五层视图，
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

当前详情读取接口：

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

未知、已清理或不在 Query Log 保留数据内的请求返回（详情不再局限最近 1000 条列表窗口）：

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
Legacy QueryLog 结果不能把 `overall_status` 提升为 `complete`。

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
not_recorded
not_applicable
```

权威性枚举：

```text
primary
legacy
none
```

允许的数据来源：

```text
query_log
audit
runtime_span
evidence_store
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

当前指标白名单：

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
  > Legacy QueryLog aggregate
  > none
```

较低优先级来源不能把高优先级的受限/失败提升为成功。白名单操作的实际计时可补充
Lineage 瞬时事件没有的耗时；已记录的异常、拒绝或传输失败可以降低阶段状态。
类型化最终边界结果优先于同层局部移交/规范化成功，保留已有安全 Artifact 引用与其他白名单计数。

## 5. 不变量

1. `request_id == trace_id`；
2. `stages` 固定五项、顺序固定、层名唯一；
3. `authority=none` 时不得携带 Artifact ref；
4. `not_recorded/not_applicable` 不得伪造 duration 或成功 metric；
5. reason code 去重并符合大写安全格式；
6. metric 名必须在固定白名单内，值必须非负且有界；
7. Artifact hash 如存在必须为小写 SHA-256；
8. 合同 `extra=forbid`，未知字段拒绝；
9. 响应不得包含 `query`、`answer`、`preview_text`、`sql`、`prompt`、`credential`、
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
8. aggregate safe Audit counts
9. resolve authority and overall status deterministically
10. validate OperationSnapshotV1
11. return
```

步骤 6～9 的可选来源缺失可以产生部分快照。任何来源都不得在读取期间触发数据工具、
检索、模型、Analysis、Delivery、Replay 解密或生产写操作。

## 7. 兼容与回滚

- 新接口不修改 `/api/observability/queries`、`/evidence` 或 `/spans`；
- 前端先在新详情可用时消费快照，失败时保留现有 Legacy QueryLog 页面；
- 关闭 `FF_V2_UI` 或 `FF_V2_OBSERVABILITY` 并重启后，新管理读取不可用；
- 回滚前端或取消新 router 注册不会影响聊天、SSE、Trace 写入或历史数据；
- 不删除任何 Evidence、Span、BadCase 或 Audit 数据；
- 答案摘要、受限 Evidence preview 和 Bad Case 关联由独立的 [`OperationReviewV1`](operation_review_v1.md) 合同提供，不扩大本合同的 payload-free 边界。

## 8. 必须测试

- 合同未知字段、非法 reason、非法 metric、非法 hash 拒绝；
- 五层顺序和 authority/status 闭包；
- 管理员成功，匿名/普通角色/普通 API Key 拒绝；
- 完整 Primary、部分和 Legacy 投影；
- Query Log 不存在时安全 404；
- 可选 store 不可用时部分结果；
- 响应 JSON 不包含 SQL、Prompt、客户行、凭证和自由 metadata；
- 聚合服务使用 fake readers，证明无运行时副作用；
- 关闭 UI/Observability 后聊天和旧 SSE 行为不变。

## 9. 2026-10-23 采集与旧记录对齐

本轮不改变对外 DTO、SSE 或数据库结构。执行期间写入原 ObservabilitySink；详情读取时
汇总，`generated_at` 是本次诊断汇总时间，不是请求结束时间，也不表示新执行了一次业务。

- `operation.runtime_bound`：只保存 QueryEnvelope 冻结版本中既有 RuntimeVersionProjectionV1
  允许的字段。历史没有版本时保持空，不读取当前配置回填。Envelope 未提供的策略/索引版本仍为空。
- `operation.<layer>`：现有五层宏节点的真实耗时与类型化终态；进行中迁移只记操作，不冒充终态。
- `execution.goal_batch`：Goal 执行批次 disposition、节点数、非成功节点数与实际工具调用数。
- `chat.goal_evidence_governance`、`evidence.goal_business/catalog/status`：按各自类型化结果记录
  证据数量、覆盖、冲突和结果状态。业务行、文档正文不进入 Span。
- `chat.goal_analysis`、`analysis.goal_business/catalog`：Analysis 结果；仅文档声明合同提供
  verified/rejected/candidate 声明计数，不把业务行数或目录数当声明数。
- `chat.goal_delivery`、`delivery.goal_business/catalog/composite`：交付结果；主用 Analysis/Delivery
  旧 runner 在存在主用消费者时记录已有计数。被动 Shadow 不提升为 Primary。
- `chat.delivery_transport`：服务端输出完成、错误或中断的 Legacy 事实。不能证明浏览器已收到，
  也不能证明证据或分析验收通过。

类型化投影复用 OperationStageV1，以 `operation_stage` JSON 属性保存；读取端严格校验
Span 名白名单、层名、来源和字段白名单，未知或损坏投影不升级成功。多批次指标保留最大已记录
批次值，不将重复规范化、重放或父子指标盲目相加；当前不宣称这些值是全请求去重总量。
同层耗时取实际操作区间并集，既不累加嵌套/并行区间，也不把 Lineage 的瞬时 0 ms 当整层耗时。

历史 `chat.query_routing`、`chat.retrieval`、`chat.goal_*`、`chat.answer`、`fixed_e0.*`
及既有 ExecutionEvidence 仍可读取。缺少类型化终态的局部操作显示为兼容记录，不能据 `ok`
推断整层成功。`analysis.handoff` 仅代表移交。只有明确记录了普通聊天跳过检索，或路由/授权
终止且未进入执行，才把相应阶段标记不适用。

JSONL 详情按 request_id/trace_id 读取全部仍保留记录，不受其他请求或同请求超过 1000 条
嵌套 Span 的列表限制影响。底层来源损坏时保持 unavailable，不静默填零。兼容 Reader 未实现
按请求读取方法时仍沿用其原有有界读取方式。

前端异常筛选和详情同时支持新 `retrieved_count/context_selected_count` 与旧 T/V/R 计数；
普通聊天、明确跳过检索与会话历史不因零命中被判为检索异常。快照不可用时只展示真实请求
总耗时，不再按固定比例伪造阶段耗时。没有业务审计时展示未记录，不以四个零表示审计正常。
# 强制对话记录补充（2026-10-24）

负责人批准 `FF_V2_OPERATION_RECORDING_REQUIRED_V1`：依赖 observability，默认关闭，本地开启。对话流在调用运行时前持久化 QueryLog 锚点；未闭合锚点携带 `REQUEST_OUTCOME_PENDING`。这不是历史兼容记录，也不能直接判定仍在运行或进程已经死亡。读取时同 request_id 取最后一条，统计成功率/耗时不包含待完成记录。

已观测步骤以同 span_id 的开始与结束记录追加保存。开始项 `operation.started` 的 `stage_name` 指向原操作，`operation_pending=true` 表示尚未收到结果。现有 `/api/observability/spans/{request_id}` 保持权限与返回结构，读取该请求保留期内的步骤并按 span_id 去重，不再因全局 tail 限制遗漏。同一请求每个工具尝试保留 node_id、结果状态、耗时、既有调用 ID/结果指纹和安全失败码；重试是独立 Span。

OperationStageV1 的既有 artifact_refs 现在保留五层状态中的输入/输出引用，以及 Goal 合同中的 content_hash；指纹不是下载地址或永久正文存储承诺。前端“中间步骤记录”读取既有 Span API，阶段详情显示引用。导出仍只包含原有 OperationSnapshot 白名单元数据，不增加原始 Span 或正文导出。

诊断无法落盘时使用既有 ErrorEvent，code=`diagnostic_persistence_unavailable`；流式请求发错误后结束，不发成功 Done，非流式返回 HTTP 503。没有新增事件类型或 DTO 字段。已经发送的流式内容无法撤回，先前已完成的外部操作不能回滚。关闭开关恢复尽力记录，需重启 API；不删除现有日志。

附件结果复用开启强制记录时拥有新的请求诊断 ID；其 Start/Done 使用新 ID，原 AnswerView 保持原有身份与证据绑定，Span 保存 reused_request_id。不重新执行的层明确为不适用。历史没有采集的终态不补造。

2026-10-24 收口：Office 受理回执使用 `OFFICE_TASK_ACCEPTED`，交付投影为 limited，原 Span 保留既有 run ID；它不是文件交付终态。上游 Primary 拒绝/失败而仅有 transport 完成时，不显示交付成功。宏节点显式终止 lifecycle 或 QueryLog 显式 terminal_stage 证明未进入后续阶段时，这些阶段为 not_applicable，无耗时、指标或虚构产物；已有实际阶段记录仍保留。快照、SSE DTO 和元数据白名单字段均未扩展，诊断记录不能用于授予文件下载权限。

2026-10-25：管理员 trial 新受理请求复用相同 QueryLog 锚点和 request/trace/actor/实际会话关联，后台五层结果可通过既有 `/api/admin/operations/requests/{request_id}` 查询；回执 Span 关联真实 run ID。历史缺失仍缺失。QueryLog 的显式终止名 `routing` / `authorization` 对应 `query_routing`，其后未执行阶段为 not_applicable；有实际阶段记录时保留事实。补充接口证据均为只读投影，不改写原 JSONL。

## 2026-10-25 附件失败诊断修复

修复已复现的记录交接缺陷，不扩展 DTO、枚举、指标白名单或数据权限：

- 附件全文与定向分析共用安全异常原因提取；保留类型化原因及有界异常链。Pydantic 校验仅按固定模型名、字段白名单和错误类型映射安全原因码，不记录校验输入、错误消息、路径、Prompt 或提供方响应。
- `MODEL_SOURCE_ATTACHMENT_BINDINGS_LIMIT_EXCEEDED` 表示来源绑定数量校验失败；其他固定来源字段的超限及 `MODEL_SOURCE_CONTRACT_INVALID`、`ATTACHMENT_CONTRACT_VALIDATION_FAILED`、`STEP_TIMEOUT` 等仍使用既有 reason_codes 字段。不能由这些码猜造实际数量。
- 已闭合 QueryLog 的显式 terminal_stage 与安全失败码可投影该层 failed；授权/资料许可拒绝仍为 rejected，clarify 仍为 clarification_required。查询路由的 reject 兼容编码不再把下游运行异常误标成路由拒绝。
- `execution_invoked=true` 只证明已调用。缺少阶段结果时为 limited，无伪造耗时、产物或成功计数；后续阶段的不适用沿用既有停止规则。Primary 已记录事实保留，低优先级补充不能把已有失败提升为成功。
- 诊断页顶部直接展示原因、阶段、授权和执行事实；默认选择异常阶段。附件终止记录的占位零值不作为“检索无命中”的证据。
- 历史请求只按已有记录重投影，不扫描私有服务器异常日志、不修改历史 JSONL，不回填未采集的根因。
