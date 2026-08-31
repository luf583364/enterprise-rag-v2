# OperationReview v1 管理端复核合同

状态：`CURRENT_PRIMARY`（管理控制面只读能力）。

## 1. 目的

`OperationReviewV1` 为管理员恢复三项线上排错能力：

1. 请求诊断：继续使用 QueryLog 与 `OperationSnapshotV1`；
2. 执行链路对比：将固定五层期望与已记录的 Primary/Legacy 事实逐层对齐；
3. 答案质量复核：对回答摘要、Evidence、Citation、审计、五层闭合和关联 Bad Case 做确定性检查。

它只读取已经落盘或在当前观测存储中的事实，不重新调用检索、业务工具、数据库、模型、Analysis 或 Delivery。它也不恢复已退役的 Shadow、Canary、模型实验或双链执行。

## 2. API 与权限

```http
GET /api/admin/operations/requests/{request_id}/review
```

前置条件：

- `FF_V2_UI=true`；
- `FF_V2_OBSERVABILITY=true`；
- 真实登录身份为管理员，部署 API Key 不能替代管理员会话；
- `request_id` 通过长度与字符集校验。

未知请求返回不枚举内部资源的 `operation_review_not_found`；依赖不可用返回 `operation_review_unavailable`。

## 3. 合同结构

```text
OperationReviewV1
  schema_version: operation-review.v1
  request_id
  generated_at
  query
  comparison
    verdict: aligned | partial | legacy_only | failed
    rows[5]
  quality
    verdict: pass | review | blocked | not_assessable
    checks[6]
    evidence_count
    citation_count
    evidence[0..20]
    linked_bad_case?
```

`comparison.rows` 固定顺序：

```text
query_routing -> execution -> evidence -> analysis -> delivery
```

每一层只报告 `match / warning / missing / failure`。`missing` 表示当前读取源没有该层 Primary 运行事实，不等于推断该层一定没有执行。

## 4. 质量检查

固定检查项：

- `answer_available`；
- `evidence_available`；
- `citations_available`；
- `conflict_free`；
- `audit_clean`；
- `five_layer_complete`。

普通常识直接回答没有调用检索时，Evidence/Citation 为 `not_recorded`，不因此判定失败。拒绝请求、证据回答矛盾或拒绝/失败审计会产生 `blocked`；缺少必要记录或已有 Bad Case 关联时产生 `review`。

## 5. 数据边界

允许返回：

- QueryLog 已清洗的 query/answer preview；
- 五层快照的状态、authority、计数和安全 reason code；
- Evidence store 已治理的 citation ID、来源类型、文件展示名、页码、分数和 preview；
- Bad Case 的 ID、状态和标签。

禁止返回原始 SQL、数据库行、Prompt、凭证、连接信息、自由 metadata 或未知 Evidence 字段。Evidence 最多展示 20 条。

## 6. 回滚与测试

删除前端复核视图或取消该 GET 路由不会影响聊天、SSE、运行时编排和 Trace 写入。关闭 UI 或 Observability 开关并重启后，该管理读取随现有控制台一起不可用。

必须覆盖：管理员权限、安全 404/503、固定五层顺序、直接回答无需 Evidence、Evidence 字段白名单、Bad Case 关联、无运行时副作用和前端真实渲染。
