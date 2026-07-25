# Analysis Shadow Evaluation v1

状态：AN-06 Shadow-only；不承担用户答案交付，不是模型质量裁判。

## 1. 边界

`AnalysisShadowEvaluation v1` 消费第五批已经持久化的
`AnalysisShadowComparisonRecord` 安全投影，输出确定性诊断。它：

- 不读取数据库、向量库、文档正文、会话历史或工具注册表；
- 不调用 LLM，也不创建第二条分析链；
- 不修改 Routing、Execution、Evidence 或现网 Analysis 的结果；
- 只判断契约闭合、意图覆盖、Evidence 充分性投影、Claim-Evidence
  绑定与比较矩阵完整性；
- 不自动判断答案“更好或更差”。Delivery 固定为 `not_evaluated`，
  由管理员人工复核。

该边界可直接映射到未来 LangGraph 的纯节点：

```text
analysis_shadow_comparison
        |
        v
deterministic_evaluation_node  -- no IO
        |
        +--> admin_review_node -- control DB only
        |
        +--> offline_gate_node -- read-only control DB
```

节点输入输出均是版本化 DTO；节点不持有对相邻层具体实现的引用。

## 2. 自动评估合同

`AnalysisShadowEvaluation`：

- `evaluation_id`：由比较记录哈希和评估投影稳定派生；
- `comparison_id/request_id`：保留原链路；
- `analysis_kind/capability_id/shadow_verdict/created_at`：用于管理端安全筛选；
- `automatic_outcome`：`ready_for_review | limited | blocked`；
- `automatic_fault_layers`：仅包含自动评估为 `fail` 的层；
- `assessments`：固定顺序 `routing -> evidence -> analysis -> delivery`；
- `metrics`：主体/维度覆盖、Evidence 数量、Claim 绑定、矩阵单元格和耗时；
- `comparison_record_hash`：绑定被评估的不可变输入。

自动评估不包含 Execution 与 Ingestion 的语义推断，因为
`AnalysisShadowComparisonRecord` 没有足够端口证据。人工复核可以把问题标记到
`execution` 或 `ingestion`，但必须由人承担判断。

## 3. 人工复核合同

`AnalysisShadowReview` 独立存储，不回写 Comparison：

- `judgement`：`better | equivalent | worse | not_judged`；
- `fault_layers`：`routing | execution | evidence | analysis | delivery | ingestion`；
- `note`：最多 1000 字，进入控制库前执行安全脱敏；
- `reviewer_actor_id`：由服务端身份注入；
- `revision`：乐观并发版本；更新必须携带 `expected_revision`；
- `expires_at`：不得超过绑定 Comparison 的留存期。

`worse` 必须至少标记一个问题归属层。复核记录不会自动进入训练集、Golden
Set 或线上切流决策。

## 4. 管理 API

均要求管理员权限、`FF_V2_ANALYSIS_SHADOW_REVIEW_V1=true`，并依赖
Analysis Shadow、Observability 与 SQLite。

- `GET /api/admin/analysis-shadow-evaluations/summary`
- `GET /api/admin/analysis-shadow-evaluations`
  - 服务端筛选：`review_status`、`judgement`、`fault_layer`、
    `analysis_kind`、`capability_id`、`shadow_verdict`
- `GET /api/admin/analysis-shadow-evaluations/{comparison_id}`
- `PUT /api/admin/analysis-shadow-evaluations/{comparison_id}/review`

写复核前必须先写审计；审计失败时 fail closed。版本冲突返回 `409`，记录不存在
返回 `404`，功能关闭或依赖不完整返回 `503`。

## 5. 配置与回滚

- `FeatureFlags.analysis_shadow_review_v1` 代码默认 `False`；
- `.env.example` 和 example YAML 默认 `false`；
- 当前本地完整验证环境 `.env` 和 local YAML 为 `true`；
- 关闭 `FF_V2_ANALYSIS_SHADOW_REVIEW_V1` 后，评估/复核 API 消失，
  第五批 Shadow 对照和现网答案路径保持不变；
- 变更 `.env` 后需要重启 API。
