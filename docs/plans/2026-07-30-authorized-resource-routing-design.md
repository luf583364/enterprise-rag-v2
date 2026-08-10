# 授权资源自动路由设计

## 状态

2026-07-30 已接入本地主链。Owner 明确决定跳过 Shadow，当前本地
`FF_V2_AUTHORIZED_RESOURCE_ROUTING=true` 直接启用 Primary；关闭开关并重启 API
即可恢复单知识库 Legacy 装配器。SSE 只增加可选的
`retrieval.resource_selection` 安全投影，原有事件顺序和引用合同不变。

## 目标

把对话入口的“用户必须知道并选择知识库”升级为：

```text
用户问题
  -> Query Routing 产生 Goal、实体、时间与请求资源意图
  -> 控制面生成 request-scoped AuthorizedScopeGrant
  -> Execution 在已授权知识库中生成 ResourceSelectionPlan
  -> 对选中的 1~3 个资源执行检索
  -> Evidence 合并、去重、验证充分性
  -> Analysis
  -> Delivery
```

授权和相关性必须分开：

- `AuthorizedScopeGrant` 决定“最多可以查什么”。
- `ResourceSelectionPlan` 决定“这次优先查什么”。
- 资源选择器不得授予权限、扩大 ScopeGrant、读取数据库、检索文档或生成答案。

## 方案比较

### 方案 A：对全部授权知识库并行检索

实现最简单、召回率较高，但资源增多后延迟、候选噪声和 Rerank 成本线性增长。适合作为小范围兼容策略，不适合作为长期默认。

### 方案 B：完全由 LLM 选择知识库

能够理解自然语言描述，但选择不稳定、成本更高，且容易把授权和相关性混在一起。模型也不能成为数据控制边界。

### 方案 C：授权后确定性预选，必要时有界扩展

先使用显式限定、Goal、实体类型、业务域和受治理关键词做确定性排序；信号不足时只在授权集合内有限扇出。Evidence 不充分时最多扩展一次。该方案可审计、可回放、可 Shadow，并符合现有五层架构，因此采用此方案。

## 核心契约

### ResourceDescriptor v1

描述一个可被选择的知识资源，只包含安全目录信息：

- `resource_id`：逻辑知识库 ID。
- `source_id`：受治理来源注册 ID。
- `name`、`description`：资源用途说明。
- `business_domains`、`entity_types`、`routing_terms`：确定性选择信号。
- `retrieval_capabilities`：允许的检索方式。
- `priority`：无明确匹配时的稳定顺序。
- `release_id`、`index_version`：版本来源。

它不包含文档正文、向量、凭据、物理连接信息、行列策略内容或隐藏资源信息。

### ResourceSelectionPlan v1

选择器输出不可变计划：

- 请求、RoutePlan 和 ScopeGrant 引用；
- 候选目录哈希与 selector 版本；
- 选择策略和结果；
- 已选择资源 ID；
- 每个已选候选的确定性分数及安全 reason codes；
- 是否应用了用户显式硬范围；
- 候选数、选中数和有界上限。

计划只能选择 `AuthorizedScopeGrant.knowledge_base_ids` 的子集。显式选择也是硬上限，任何重试和 Evidence delta 都不得越过它。

## 选择规则

1. 验证 ScopeGrant 未拒绝、未过期，并与请求、RoutePlan、actor 和版本一致。
2. 从授权 KB 集合中构造候选目录。
3. 如果用户显式限定资源，先与授权集合求交；该交集成为不可扩展的硬范围。
4. 使用 Query Routing 已确认的安全信号进行稳定打分：
   - 名称匹配；
   - 业务域匹配；
   - 受治理 routing term 匹配；
   - 实体类型匹配；
   - 描述匹配；
   - 管理端优先级只用于稳定破平。
5. 选取 Top M，首版默认 `M=3`。
6. 没有正分候选时，在授权范围内按优先级有限扇出；不调用 LLM 猜测。
7. 没有可用候选时返回 typed `no_candidate`，不回退到全局检索。

## 失败与回滚

- 授权失败：fail closed，选择器不运行。
- 描述符包含未授权资源：拒绝整个选择计划。
- 显式资源不在授权范围：沿用 ScopeGrant 的部分授权或拒绝结果，不泄露隐藏资源是否存在。
- 目录为空或版本不一致：typed `no_candidate` / contract error。
- 功能开关关闭：保持现有单 KB Legacy 路径、日志、SSE、Evidence 和 Analysis Shadow 不变。
- Evidence 不充分：当前基于已选资源返回带限制的答案；后续若增加二次扩展，仍只能在
  同一 ScopeGrant 内执行一次，且不能越过用户硬范围。

## 前端意图

默认入口显示“自动选择授权资源”，不要求普通用户理解知识库结构。高级入口改为“限定资源范围”，支持多选并明确说明“系统不会搜索所选范围之外的资源”。回答后展示实际搜索资源、命中资源和安全选择原因，不暴露无权限资源。

## 验收

- 任意输出资源都是 ScopeGrant KB 集合的子集。
- 显式限定永不被自动扩展。
- 同一输入和目录产生相同排序、哈希和 reason codes。
- 零信号只触发有界扇出。
- 开关默认关闭，关闭后行为与当前系统一致。
- Trace 能说明候选数、选中数、策略、版本和耗时，不记录敏感内容。
