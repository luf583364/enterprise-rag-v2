# ResourceSelectionPlan v1（资源选择计划）

## 状态

`resource-selection-plan.v1` 是 Execution（执行）层的版本化合同，用于从一个已经完成
校验的 `AuthorizedScopeGrant` 中选择数量受限的知识资源子集。

只有当 `FF_V2_AUTHORIZED_RESOURCE_ROUTING=true` 时，该合同才是资源选择的权威依据。
关闭此开关后，系统恢复使用旧的单一 `kb_id` 路径。

`FF_V2_KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1=true` 时，授权目录先通过请求快照精确固定的
ProfileIndex 集合做语义召回，并在多候选时经过结构化重排；这些步骤只能产生有序 rank seed，
最终计划仍只能由 `AuthorizedResourceSelector` 生成和校验。关闭语义开关后恢复 v1 词法排序。

## 所属边界

该合同位于 Query Routing（查询路由）和授权控制之后：

```text
QueryEnvelope（查询信封）
  → RoutePlan（路由计划）
  → AuthorizedScopeGrant（已授权范围凭证）
  → ResourceDescriptor snapshot（资源描述符快照）
  → exact snapshot-bound ProfileIndex semantic recall / bounded rerank（可选）
  → ResourceSelectionPlan（资源选择计划）
  → bounded knowledge_search invocations（有界知识检索调用）
```

资源选择器不能执行以下操作：

- 认证用户；
- 授予或扩大访问权限；
- 检查文档正文；
- 调用检索器；
- 直接调用模型（模型重排仅能位于上游 application seam，且只处理已授权安全画像）；
- 生成最终答案。

每一个最终选择的资源都必须属于同一个请求级 `AuthorizedScopeGrant`。

## 选择器版本

- `authorized-resource-selector.v1`：原有确定性词法排序；
- `authorized-resource-semantic-selector.v1`：消费已授权语义召回/重排 rank seed。

两种版本共享同一个 `resource-selection-plan.v1` 结构和同一组子集不变量。语义版本、
量化后的候选分数和安全原因码都必须进入 `selection_plan_id` 的哈希材料；不能把模型裁决
伪装为词法 v1，也不能由 semantic selector 或 reranker 另造第二个计划。

结构化模型重排只允许返回以下原因码：

- `SEMANTIC_PRIMARY`：画像与当前需求直接匹配；
- `SEMANTIC_RELATED`：画像与当前需求相关，可作为受控补充。

`SEMANTIC_PROFILE_SINGLE` 只由服务端在单候选、未调用模型的确定性路径生成，模型不得返回。
任何其他原因码都会使整个模型响应成为 `MODEL_RESOURCE_SELECTION_INVALID`；系统不能透传未知
标签，也不能只保留响应中局部合法的项目。最终 rank seed 还会由服务端补充固定的
`RESOURCE_MATCH_SEMANTIC_PROFILE`，`ResourceSelectionPlan.reason_codes` 则使用受控的
`RESOURCE_SELECTION_SEMANTIC`/`RESOURCE_SELECTION_NO_CANDIDATE`。

## 客户端资源选择意图

`RequestedResources.selection_mode` 只接受以下三种值：

- `auto`：默认模式。Execution 根据受治理的路由信号对已授权资源进行排序，最多选择
  3 个资源。
- `scoped`：高级的显式硬范围模式。请求必须至少包含一个资源 ID，任何重试都不得搜索
  该范围以外的资源。
- `all_authorized`：允许在当前用户的全部授权资源中搜索，但仍受执行扇出上限和检索预算
  约束，并不代表无边界扫描。

客户端提交的资源 ID 只是未经信任的请求偏好。系统必须先将其与当前用户的实时授权范围
求交集，然后才能执行资源选择。

错误响应不得泄露隐藏资源或已删除资源是否存在。

## ResourceDescriptor（资源描述符）

`ResourceDescriptor v2` 只能包含可安全用于答案链路的资源目录元数据：

- `resource_id`、`source_id`；
- `capability_ids`：来源能力投影（如 `knowledge_text_search`、
  `structured_file_lookup`、`governed_database_lookup`），由服务端注册表和
  已发布索引共同决定，模型和客户端不能填写或扩大；
- `name`、`description`；
- `business_domains`、`entity_types`、`routing_terms`；
- `retrieval_capabilities`、`priority`；
- `release_id`、`index_version`。

它不得包含：

- 文档正文；
- 向量数据；
- 凭据或密钥；
- 物理集合名称；
- 行级或字段级策略内容；
- 资源所有权内部信息；
- 用户无权访问的资源名称。

## ResourceSelectionPlan（资源选择计划）

不可变的 `ResourceSelectionPlan` 包含：

- 请求、Trace、`RoutePlan` 和 `AuthorizedScopeGrant` 引用；
- 选择器版本以及资源目录版本和哈希；
- 选择策略和选择结果；
- 符合条件的资源 ID 和最终选择的资源 ID；
- 稳定的候选排名、分数和安全原因码；
- 是否应用了用户显式指定的硬范围；
- 单次请求允许选择的资源数量上限。

必须始终满足以下不变量：

```text
selected_resource_ids
  ⊆ eligible_resource_ids
  ⊆ grant.knowledge_base_ids
```

即：

1. 最终选择的资源必须属于符合条件的候选资源；
2. 符合条件的候选资源必须属于 `AuthorizedScopeGrant` 允许访问的知识库；
3. 资源选择器只能缩小授权范围，不能扩大授权范围。

`scoped` 模式还必须满足：

```text
eligible_resource_ids ⊆ requested_resource_ids
```

也就是说，用户显式选择的资源构成不可扩张的硬上限。自动选择、重试、降级或部分失败都
不能越过这一范围。

## 失败处理与回滚

- `AuthorizedScopeGrant` 被拒绝、已过期或与当前请求不匹配时，系统必须安全关闭，
  不得继续选择资源。
- 资源描述符包含授权凭证范围以外的资源时，系统必须拒绝整个选择计划。
- 已授权资源目录为空时，返回类型化的 `no_candidate`，不能回退为全局检索。
- 语义路径逐项使用 Snapshot 固定的
  `(kb_id, profile_index_version_id, profile_version_id)`；不同 ProfileIndex 只有在全部 artifact
  与当前 provider 的 embedding fingerprint 一致时才能联合排序，错绑或旧 Profile 不得进入最终 Top 3。
- 语义索引或模型不可用、模型返回候选集外 KB、重复 KB 或非法结构时必须整次拒绝，
  不能回退到词法扇出，也不能接受部分合法结果。
- `scoped` 请求没有任何获准资源时，系统必须拒绝请求，同时不能泄露隐藏资源是否存在。
- 关闭 `FF_V2_KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1` 后恢复词法选择，不改变授权、Citation
  或 SSE 合同。
- 关闭 `FF_V2_AUTHORIZED_RESOURCE_ROUTING` 后，恢复旧的请求适配、单知识库检索、
  Citation 和 SSE 行为。

## 可观测性

普通 Trace 只能记录以下安全投影：

- 资源选择模式；
- 选择策略；
- 选择器版本；
- 资源目录哈希；
- 候选数量和选中数量；
- 当前用户已经获准访问的已选资源 ID；
- 安全原因码；
- 选择耗时；
- 选择结果。

普通 Trace 禁止记录：

- 用户问题原文；
- 用户无权访问的候选资源；
- 文档正文；
- 权限策略内部内容。

面向普通用户的前端只应展示资源名称、候选和选中数量、实际搜索状态、命中状态以及安全
选择原因，不应展示底层资源 ID。
