# BadCase Review Link v1 管理端合同

状态：Batch B / Task B1 已发布纯领域合同；存储、管理 API、Feature Flag 和前端尚未接入。

## 1. 目的和边界

`BadCaseReviewLinkV1` 为一次 BadCase 人工复核保存可证明的 request 关联、revision、复核人和
时间；`BadCaseReviewCaseV1` 为管理端提供字段白名单投影，并按同一 `request_id` 展示已有的
Operation Snapshot、Execution/Evidence Comparison 和 Analysis Shadow Evaluation 安全引用。

本合同不是：

- 五层运行时 Artifact 或新的编排状态；
- Frozen Evaluation、训练集或发布审批记录；
- Comparison/Evaluation 指标和人工 judgement 的副本；
- Restricted Replay、完整 Query/Answer/Evidence、SQL 或 Prompt 读取接口；
- 通用工单或配置写入合同。

合同版本：

```text
badcase-review-link.v1
badcase-review-case.v1
```

## 2. 存储与兼容

受治理记录计划保存在现有 BadCase `metadata_json` 的固定键：

```text
governed_review_link
```

不新增数据库表。旧记录的 `target_module`、`expected_answer`、`review_note` 等 flat metadata
只能由服务端字段白名单投影为 `review_authority=legacy`；未知键不得进入新响应。首次受治理
保存后使用 `review_authority=governed`，后续更新必须提供当前 `expected_revision`。

旧 `/api/observability/badcases/*` 合同不在 B1 修改范围。计划中的新 Admin API 将在后续任务
发布，并使用真实管理员会话、独立开关和写前审计。

## 3. BadCaseReviewInputV1

```text
label                 1..120
target_module         闭合枚举
expected_answer       0..4000
note                  0..1000
expected_revision?    >= 1
```

`expected_revision=null` 只允许首次受治理保存；已有记录更新必须精确匹配当前 revision。

`target_module` 复用现有问题闭环分类，不创建第二套故障语义：

```text
routing
authorization
context_resolution
retrieval
evidence_mapping
execution
analysis
slot_extraction
ingestion_ocr
performance
db
other
```

本合同不定义新的“正确/错误” judgement；BadCase `status` 继续是处置权威来源。

## 4. BadCaseDispositionInputV1

```text
expected_review_revision >= 1
```

后续受治理 promote/reject 必须基于当前 review revision。`promoted` 仍只表示通过冻结评测
隔离门后进入训练候选，不代表进入 frozen eval、发布候选或生产切流。

## 5. BadCaseReviewLinkV1

```text
schema_version = badcase-review-link.v1
case_id
request_id
revision
label
target_module
expected_answer
note
reviewer_actor_id
created_at
updated_at
```

约束：

1. ID 使用有界安全字符集；
2. revision 从 1 开始且每次只增加 1（由后续存储保证）；
3. reviewer 只能由服务端认证身份写入，客户端输入不包含该字段；
4. 时间必须带时区且 `updated_at >= created_at`；
5. 合同冻结并 `extra=forbid`；
6. `request_id` 由服务端 BadCase 来源绑定，客户端不能重新指定。

## 6. 关联安全投影

`BadCaseReviewCaseV1.associations` 固定三项并保持顺序：

```text
operation_snapshot
execution_evidence_comparison
analysis_shadow_evaluation
```

每项形状：

```text
kind
status
artifacts[]
reason_codes[]
```

状态枚举：

```text
available
not_recorded
disabled
expired
unavailable
mismatch
```

只有 `available` 可以携带 artifact；其他状态必须为空，避免在权限、过期或不匹配失败中泄露
隐藏 ID。Artifact 仅含：

```text
artifact_id
artifact_hash?
```

ID 必须唯一且符合安全格式；hash 如存在必须是小写 SHA-256。Operation Snapshot 的唯一
artifact ID 必须等于 `source_request_id`。Comparison/Evaluation 指标、judgement、Evidence
内容和内部存储信息不进入该投影。

## 7. BadCaseReviewCaseV1

```text
schema_version = badcase-review-case.v1
case_id
case_status = pending | promoted | rejected
query
source_request_id?
review_authority = none | legacy | governed
label
target_module?
expected_answer
note
review_link?
associations[3]
created_at
promoted_at?
```

闭包规则：

- `governed` 必须携带 review link，且 case/request/复核字段全部一致；
- `none/legacy` 不得携带 governed review link；
- `promoted` 必须携带 `promoted_at`，其他状态不得携带；
- 三类 association 固定、唯一、有序；
- Operation Snapshot available 时必须与 source request 完全一致；
- 所有时间带时区，终态时间不早于创建时间。

## 8. 禁止字段

新 Review/Association 合同不得包含自由 `metadata`、SQL、Prompt、凭证、客户原始行、数据库
连接、Evidence payload、Evaluation metrics 或复制的人工 judgement。`query`、人工期望答案和
复核备注是管理员 BadCase 工作内容，不得出现在 Operation Snapshot、普通 Trace 或聊天 DTO。

## 9. 后续 API 与开关（尚未接入）

后续任务计划发布：

```http
GET  /api/admin/operations/badcases
GET  /api/admin/operations/badcases/{case_id}
PUT  /api/admin/operations/badcases/{case_id}/review
POST /api/admin/operations/badcases/{case_id}/promote
POST /api/admin/operations/badcases/{case_id}/reject
```

计划开关：`FF_V2_BADCASE_REVIEW_LINK_V1`，代码和示例默认关闭。该开关尚未在 B1 添加；在
完整配置镜像、真实管理员会话、SQLite revision、fail-closed audit 和 rollback 测试完成前，
不能宣称该运行能力已启用。

## 10. B1 合同测试

- schema version、冻结与未知字段；
- target module 与 revision 闭集；
- timezone 与单调时间；
- 固定 association 顺序；
- available/artifact 闭包；
- ID/hash/reason 安全和唯一性；
- governed/legacy/none 权威性闭包；
- promoted 时间闭包；
- 禁止自由 metadata 和运行时 payload 字段。
