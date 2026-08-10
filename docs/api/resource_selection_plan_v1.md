# ResourceSelectionPlan v1（资源选择计划）

## 状态

`resource-selection-plan.v1` 是 Execution（执行）层的版本化合同，用于从一个已经完成
校验的 `AuthorizedScopeGrant` 中选择数量受限的知识资源子集。

只有当 `FF_V2_AUTHORIZED_RESOURCE_ROUTING=true` 时，该合同才是资源选择的权威依据。
关闭此开关后，系统恢复使用旧的单一 `kb_id` 路径。

## 所属边界

该合同位于 Query Routing（查询路由）和授权控制之后：

```text
QueryEnvelope（查询信封）
  → RoutePlan（路由计划）
  → AuthorizedScopeGrant（已授权范围凭证）
  → ResourceDescriptor snapshot（资源描述符快照）
  → ResourceSelectionPlan（资源选择计划）
  → bounded knowledge_search invocations（有界知识检索调用）
```

资源选择器不能执行以下操作：

- 认证用户；
- 授予或扩大访问权限；
- 检查文档正文；
- 调用检索器；
- 调用模型；
- 生成最终答案。

每一个最终选择的资源都必须属于同一个请求级 `AuthorizedScopeGrant`。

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

`ResourceDescriptor` 只能包含可安全用于答案链路的资源目录元数据：

- `resource_id`、`source_id`；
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
- `scoped` 请求没有任何获准资源时，系统必须拒绝请求，同时不能泄露隐藏资源是否存在。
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
