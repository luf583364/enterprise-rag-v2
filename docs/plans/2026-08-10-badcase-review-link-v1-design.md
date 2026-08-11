# Batch B：BadCase 复核与评测关联 v1 设计

## 状态

2026-08-10 经 Owner 选择推荐方案：在现有 BadCase `metadata_json` 中保存版本化复核合同，
新增真实管理员会话、乐观 revision、审计和安全投影；不新增数据库表，不复制评测结果。

## 目标

把 Batch A 的五层请求诊断与现有 BadCase、Execution/Evidence Comparison、Analysis Shadow
Evaluation/Review 串成一条可追踪的人工闭环：运营人员可以从请求定位问题样本，保存根因和
正确结果，查看同一 `request_id` 下已有的比较/评测记录，并在经过冻结评测隔离门后把样本
提升为训练候选或驳回。

## 已有事实

- `BadCaseRecord` 只有 `pending/promoted/rejected` 和自由 `metadata`；SQLite 已持久化
  `metadata_json`，无需为嵌套版本化记录立即迁移表。
- 旧 BadCase 读写 API 位于 `/api/observability`，写入使用兼容 API Key，记录中没有真实
  reviewer、revision 或可靠审计。
- `AnalysisShadowReview` 已有真实管理员会话、`expected_revision`、reviewer、审计和 409
  防覆盖，是本设计的并发/权限参考。
- 当前 `FF_V2_ANALYSIS_SHADOW_REVIEW_V1=false`，所以 Analysis 评测必须是可选关联。
- 现有 BadCase 页面会枚举任意 metadata；新路径必须改为后端白名单 DTO。

## 方案比较

### 方案 A：metadata 中的版本化复核合同（采用）

在固定键 `governed_review_link` 下保存 `BadCaseReviewLinkV1`，SQLite 和内存存储都执行原子
revision 检查。读取时根据不可变 `request_id` 动态关联 Operation Snapshot、
Execution/Evidence Comparison 和 Analysis Shadow Evaluation，只返回安全 ID/hash/status。

优点：不改表、兼容旧记录、没有第二份评测事实、容易按开关回滚。代价：按关联维度做大规模
数据库查询仍不如独立关系表；v1 只面向管理端有限窗口。

### 方案 B：独立关联/复核表

优点是查询、索引和保留策略最清晰；缺点是需要 Alembic、双写迁移、清理策略和更大回滚面。
当前数据量和功能范围没有证明这项复杂度，延期到实际查询压力出现之后。

### 方案 C：前端临时拼接

不落复核关联，只靠页面参数并行查询。虽然最快，但没有持久 revision、reviewer 和审计，刷新后
不能证明复核依据，也会让前端形成第二套关联事实，因此拒绝。

## 合同与权威性

领域合同位于 `app/domain/observability/badcase_review_link.py`：

```text
BadCaseReviewInputV1
  label
  target_module
  expected_answer
  note
  expected_revision?

BadCaseReviewLinkV1
  schema_version = badcase-review-link.v1
  case_id / request_id
  revision
  label / target_module / expected_answer / note
  reviewer_actor_id
  created_at / updated_at

BadCaseReviewCaseV1
  schema_version = badcase-review-case.v1
  case_id / case_status / query / source_request_id
  review_authority = none | legacy | governed
  allowlisted review fields
  governed review link?
  fixed association sequence[3]
  created_at / promoted_at
```

关联顺序固定为：

```text
operation_snapshot
execution_evidence_comparison
analysis_shadow_evaluation
```

每项只包含 `available/not_recorded/disabled/expired/unavailable/mismatch`、安全 artifact
ID/hash 和 reason codes。Comparison/Evaluation 的指标、人工 judgement、原始 Evidence、Query、
Prompt、SQL、客户行和自由 metadata 不复制进关联记录。

`request_id` 由 BadCase 已有 `source_request_id` 或受治理的服务端来源确定，客户端不能把一个
BadCase 重绑到另一请求。旧 flat metadata 只通过字段白名单投影为 `review_authority=legacy`；
首次受治理保存后升级为 `governed`。`promoted` 仍只表示通过冻结评测隔离门后进入训练候选，
不表示进入 frozen eval、通过发布 Gate 或上线。

## 组件与数据流

```text
BadCaseStore (existing row + metadata_json)
  -> BadCaseReviewLinkService
       -> OperationSnapshot reader (required request anchor when available)
       -> Execution/Evidence Comparison reader (optional)
       -> Analysis Evaluation reader (optional)
       -> allowlisted BadCaseReviewCaseV1
  -> /api/admin/operations/badcases/*
  -> session-only console client
  -> BadCasesPage + stable request/comparison links
```

读取只做安全投影。保存复核时，服务端绑定登录管理员 actor，校验 `expected_revision`，再由存储
在同一事务中更新嵌套记录。提升/驳回的新管理员路径要求当前受治理 review revision，避免用户
基于已过期表单执行终态动作。现有 `/api/observability/badcases/*` 不删除、不静默改合同，作为
兼容/回滚路径保留。

## API、权限与开关

新增管理端路径：

```http
GET  /api/admin/operations/badcases
GET  /api/admin/operations/badcases/{case_id}
PUT  /api/admin/operations/badcases/{case_id}/review
POST /api/admin/operations/badcases/{case_id}/promote
POST /api/admin/operations/badcases/{case_id}/reject
```

所有路径要求 `FF_V2_UI=true`、`FF_V2_OBSERVABILITY=true`、
`FF_V2_BADCASE_REVIEW_LINK_V1=true` 和真实管理员登录会话；部署 API Key 单独使用无效。
写操作在变更前 fail-closed 记录审计。409 表示 revision/status/隔离冲突；404 不枚举隐藏资源；
503 表示开关、审计或必需存储不可用。

新开关代码默认 `False`、本地 `.env`/local YAML 为 `true`、示例配置为 `false`。SQLite 是持久
reviewer/revision 的生产前提；关闭开关并重启只移除新管理 API 和页面消费，不删除 BadCase、
Comparison、Evaluation 或旧接口数据。

## 失败与兼容

- BadCase 不存在或没有可用 source request：安全 404/明确 `not_recorded`，不猜关联。
- Operation Snapshot 不可用：BadCase 仍可读取；关联标记 `unavailable/disabled`。
- Analysis Review 关闭或无记录：Analysis 关联显示 `disabled/not_recorded`，不阻塞复核。
- artifact 与 request ID 不一致：标记/拒绝为 `mismatch`，绝不跨请求拼接。
- stale revision、已终态或隔离重叠：409，不部分写入。
- audit 写入失败：受治理写操作 503，BadCase 不变。
- 新前端/API 关闭：显式退回旧 BadCase 页面；旧状态不得冒充受治理 reviewer/revision。

## 非目标

- 不自动修改 Prompt、Router、模型或检索配置；
- 不自动加入 train/frozen eval，不运行训练或评测；
- 不修改五层主链、SSE、Citation、Operation Snapshot 或 Analysis Evaluation 权威合同；
- 不进行发布、灰度、切流和自动回滚；
- 不建设通用工单系统或开放 Agent/Skill/MCP 市场。

## 验收

- 合同未知字段、非法 module/reason/hash/timestamp/revision 被拒绝；
- 旧 flat metadata 只能进入白名单字段，任意 metadata 不到前端；
- revision 原子防覆盖，终态动作校验当前 review revision；
- 真实管理员成功，匿名/普通用户/仅 API Key 拒绝；
- audit 失败不写，关联 mismatch 不跨请求；
- Analysis 开关关闭、记录过期、旧 BadCase 和无关联请求有显式状态；
- 新开关四处镜像同步，关闭后旧路径仍工作；
- 后端/前端/evaluation 回归通过，SSE/Citation 文件无修改。
