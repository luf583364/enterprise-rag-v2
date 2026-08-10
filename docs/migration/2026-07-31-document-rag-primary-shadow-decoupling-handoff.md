# Document RAG Primary 去 Shadow 硬依赖交接

日期：2026-07-31

## 本批结论

Document RAG Primary 仍消费同一次已授权 `knowledge_search` 检索结果，但已不再把
Shadow 比较、人工复核或 Delivery SSE 当作启动和交付前提。

```text
Query Routing + Authorized Resource Routing
  -> 一次已授权文档检索
  -> Execution / Evidence
  -> AnalysisDirective 约束下的 Verified Analysis
  -> Delivery ViewModel
  -> 同一 ViewModel 的兼容文本与引用
```

Primary 自身新增的启动门禁现在只有：

- `FF_V2_ANALYSIS_DIRECTIVE_V1=true`
- `FF_V2_AUTHORIZED_RESOURCE_ROUTING=true`
- `FF_V2_DELIVERY_VIEW_MODEL_V1=true`

这三项仍会继承 QueryEnvelope、RoutePlan、ScopeGrant、动态资源目录和 Evidence
验证等基础治理依赖；“只剩三项”指 Primary 专属的顶层依赖，不表示授权和数据控制
可以关闭。

## 一次检索不变

本批没有增加任何数据访问：

1. Authorized Resource Routing 只在用户已授权知识库中确定范围；
2. `AnswerService` 仍只执行一次检索，每个选中知识库最多调用一次；
3. ChatService 把这一次返回的 `EvidencePack` 捕获为
   `CapturedCapabilityResult`；
4. Primary Execution/Evidence Adapter 只投影该结果，不再次访问向量库、文档库或
   会话记忆；
5. Primary 存在时不再同时调用被动 Shadow observer，避免同一结果进入两条观察链；
6. Analysis 和 Delivery 失败时 fail closed，不回落到未经验证的旧自由文本。

多知识库结果仍按 `kb_id/index_version` 投影为同一
`ExecutionResultBatch` 中的多个 node，不复制检索。

## 已解除的硬依赖

以下开关可以全部关闭，Document RAG Primary 仍可构造和运行：

| 开关 | 当前本地值 | 关闭后的影响 |
|---|---:|---|
| `FF_V2_EXECUTION_EVIDENCE_COMPARISON` | `false` | 不保存 Execution/Evidence 比较 |
| `FF_V2_EXECUTION_EVIDENCE_SHADOW` | `false` | 不构造被动 EE Shadow |
| `FF_V2_ANALYSIS_SHADOW_V1` | `false` | 不构造被动 Analysis Shadow |
| `FF_V2_ANALYSIS_SHADOW_REVIEW_V1` | `false` | 不提供 Shadow 评估与人工复核链 |
| `FF_V2_DELIVERY_VIEW_SSE_V1` | `false` | 不发布可选 `answer_view` SSE；兼容输出仍由同一 ViewModel 投影 |

Primary 专用 Container 路径单独构造：

```text
ExecutionEvidenceShadow(comparison_service=None)
  -> AnalysisPassiveShadow(comparison_service=None)
  -> AnalysisShadowRunner
  -> DeliveryShadowV1
  -> DocumentRagPrimaryRuntime
```

因此 Comparison Store 不存在、Review 关闭或可选 Delivery SSE 关闭，都不能否决已经
闭合的 Primary ViewModel。管理员如重新开启比较或复核，它们仍只是旁路观察，不能
批准、修改或拒绝用户答案。

Primary 的公开应用边界也已收窄：请求级单次执行结果由中立的
`capability_result_capture.py` 捕获；`DocumentRagPrimaryResult` 只返回
`AnswerViewModelV1`、兼容文本和领域 `CitationItemV2`，不再携带 Shadow
comparison/runtime DTO，也不导入 SSE schema。ChatService 是唯一把领域引用映射为
既有 `CitationItem` SSE 的边界，因此 SSE 合同没有变化。

`FF_V2_ROUTE_PLAN_SHADOW` 当前本地仍为 `true`，用于独立的 Query Routing 观察；
它不是 Document RAG Primary 的启动依赖，也不参与答案门禁，可另行关闭。

## 当前本地开关状态

根 `.env` 与 `application.local.yaml` 当前镜像为：

```text
FF_V2_DOCUMENT_RAG_PRIMARY_V1=true
FF_V2_ANALYSIS_DIRECTIVE_V1=true
FF_V2_AUTHORIZED_RESOURCE_ROUTING=true
FF_V2_DELIVERY_VIEW_MODEL_V1=true

FF_V2_EXECUTION_EVIDENCE_COMPARISON=false
FF_V2_EXECUTION_EVIDENCE_SHADOW=false
FF_V2_ANALYSIS_SHADOW_V1=false
FF_V2_ANALYSIS_SHADOW_REVIEW_V1=false
FF_V2_DELIVERY_VIEW_SSE_V1=false
```

`.env.example` 和 `application.example.yaml` 对上述能力继续使用安全默认
`false`。YAML 只是审计镜像，真实运行值仍以根 `.env`/部署环境变量为准。

## 重启、启用与回滚

修改任一 `FF_V2_*` 后必须重启 API。

保持当前 Primary：

1. 保持 Primary 和三个核心依赖为 `true`；
2. Shadow comparison、review 和 Delivery SSE 可以保持 `false`；
3. 同步 `application.local.yaml`，避免运行值与审计镜像漂移；
4. 重启 API，并确认启动依赖校验通过。

一键回滚文档 Primary：

```text
FF_V2_DOCUMENT_RAG_PRIMARY_V1=false
```

同时把 `application.local.yaml` 的 `document_rag_primary_v1` 镜像改为 `false`，
然后重启 API。关闭后 `doc` 路由恢复旧文档答案生成路径；索引、历史消息、Trace、
Comparison 数据和新合同不会被删除。

本批没有单独的“Shadow 解耦”开关。解耦是 Primary 内部依赖修正；真正的运行时回滚
边界仍是 `FF_V2_DOCUMENT_RAG_PRIMARY_V1`。重新打开 Primary 前，三个核心依赖必须
恢复为 `true`。

任何开关状态都不能绕过 RBAC、ScopeGrant、授权资源选择、来源/索引版本绑定、
Evidence 准入、Claim 验证或 Citation 闭包。

## 验证结果

已执行：

```text
pytest -p no:cacheprovider \
  app/tests/test_execution_evidence_config_v1.py \
  app/tests/test_analysis_shadow_runtime_v1.py \
  app/tests/test_document_rag_primary_runtime.py \
  app/tests/test_document_rag_primary_chat.py
```

结果：`34 passed`。

重点验证：

- Primary 只把 AnalysisDirective、Authorized Resource Routing 和 Delivery
  ViewModel 作为顶层依赖；
- Comparison、Execution/Evidence Shadow、Analysis Shadow、Review 和 Delivery
  SSE 全关时启动校验通过；
- Shadow comparison 失败不能 veto 已闭合的 Primary ViewModel；
- Primary 专用 Container builder 在 `production` data profile 且没有 Comparison
  Store 时可以构造；
- 空 Evidence、非法能力和未闭合 Delivery 继续 fail closed；
- Chat 路径没有第二次 Primary 检索或重复 Shadow observer。

另外已通过完整 `apps/api/app/tests` 回归；`tests/evaluation` 结果为
`51 passed, 31 skipped`；前端 Vitest 为 `63 files / 229 tests passed`，生产构建
通过。原 EE-14 离线试点门禁已把“Shadow/Comparison 明确全部关闭”从配置 `FAIL`
修正为 `SKIP/INCOMPLETE`，仅部分开启或配置漂移仍为 `FAIL`。这不会把已退出的
Shadow 试点误报成生产故障，也不会伪造 Owner Gate 通过。

使用当前根 `.env` 实例化真实 `Container` 的结果为：

```text
document_primary=True
passive_shadow=False
execution_comparison=False
analysis_comparison=False
```

## 当前迁移债

这次完成了“去运行时硬依赖”和“收窄公开 Primary DTO”，但尚未去除所有内部
Shadow 命名：

- Container 仍把 `AnalysisPassiveShadow` 作为
  `DocumentRagAnalysisPort` 的当前实现；
- Primary 专用 Execution/Evidence 仍实例化 `ExecutionEvidenceShadow`，只是
  `comparison_service=None`；
- Analysis 仍通过 `AnalysisShadowRunner`，Delivery 仍通过 `DeliveryShadowV1`；
- 检索仍由旧 `AnswerService` 先完成，再投影成 Execution/Evidence 合同。

这些类型当前复用的是已经验证过的纯合同实现，关闭 Shadow observer 不影响正确性；
但名称、DTO 和调用方向都不是长期五层架构的最终形态。

## 下一批边界

下一批才开始真正的 LangGraph Adapter，必须基于已经发布的
`AgentRunStateV2 + ArtifactResolver + FiveLayerRuntime`，而不是把当前
`DocumentRagPrimaryRuntime` 整体包进一个 `StateGraph`。

正确顺序：

1. 建立正式 Query Routing、Execution、Evidence、Analysis、Delivery Node Port；
2. 让文档检索真正由 `ExecutionPlan + PlanExecutor` 发起，消除“先检索后包装”；
3. 用 ArtifactRef 在节点间传递，完整载荷不进入 checkpoint；
4. LangGraph 只负责五层 Macro，`PlanExecutor` 保持唯一 Micro DAG；
5. 在 Container 增加独立 runtime selector，同一请求只运行一条 Primary；
6. persist/emit 在具备幂等 Outbox 前不得作为可恢复副作用节点；
7. 通过 refs-only checkpoint、Scope 过期、恢复、rollback 和冻结评测 Gate 后再切换。

当前项目仍未声明 LangGraph 依赖、未实现 StateGraph Adapter，也没有新增 LangGraph
Feature Flag。
