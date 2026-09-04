# ADR：版本化实体字典 V1

**状态：** Implemented through the connector-neutral Batch 9 gate; production bindings pending owner approval
**日期：** 2026-08-13
**所属层：** Query Routing 的运行时注册表扩展；Execution/control plane 的受控实体过滤
**稳定能力 ID：** `entity_registry_v1`

## 背景

现有静态注册表无法让管理员安全维护实体别名和来源绑定，也无法证明一次请求的实体解析、授权范围和执行过滤使用了同一版本。实体配置若直接进入运行时，会造成草稿误生效、请求中途版本漂移和不可审计的物理数据访问风险。

## 决策

1. V1 使用 SQLite 应用状态库保存实体草稿、发布快照、当前发布指针与审计记录；这不是业务数据源。
2. 草稿可编辑，发布记录为不可变快照。运行时只读取当前已发布快照，永不读取草稿。
3. 发布创建规范化快照及内容哈希，并以同一事务原子切换当前版本指针。回滚只原子切换至历史发布版本，不删除任一历史记录。
4. 每个实体发布快照保存独立的 `entity_content_version`；它与当前来源目录共同进入完整的 `source_binding_version` 计算。`QueryEnvelope` 创建后，实体解析、ScopeGrant 与 Execution 都使用该请求固定的完整运行时快照。
5. 模型只能在 Query Routing 中产生候选；普通用户、查询请求和模型均无草稿写入、发布或激活权限。MVP 允许管理员直接发布并留下审计；双人审批作为后续能力。
6. `EntitySourceBinding` 只表达 `source_id`、`logical_field_ref`、`match_value`。物理数据库地址、表名、SQL、凭证及任意物理表达式都不得进入共享合同、前端或模型上下文。
7. 实体字典只作为现有 Query Routing -> Execution 主链的受控注册表输入，不新增第二条路由、检索、分析或回答链。
8. Batch 6 只增加 Execution 调用前的通用逻辑过滤编译器。它读取请求固定的发布快照和 `ExecutionScopeBinding`，输出 `GovernedEntityFilter`；不连接销售/物流数据库，不生成 SQL。未来物理映射属于 connector 自身适配器。
9. Batch 7 使用独立的管理员 HTTP 路由接入同一个 Entity Registry 应用服务和 SQLite store。路由复用现有 `require_admin`，同时受 `FF_V2_ENTITY_REGISTRY_V1` 控制；发布与激活请求必须携带活动版本 compare-and-set 条件。
10. 在 owner 批准逻辑字段目录并接入 connector 前，真实 Container 的字段批准端口保持 deny-all。已批准的最小销售客户切片由独立开关 `FF_V2_ENTITY_REGISTRY_SALES_CUSTOMER_BINDING_V1` 控制；开启时仅允许运行注册表中已启用的 `sales_lf_2024_2025` / `sales_customer`，并通过只读选择目录暴露给管理端。管理端同时从运行注册表展示所有已启用来源（包括企业知识库），但无批准逻辑字段的来源仅可见、不可绑定；知识库不得伪装为结构化字段来源。`or-sales-operational` 仅保留为底层分析溯源标识，不能作为实体绑定的运行来源 ID。HTTP 测试中的其他允许目录只验证通用发布/回滚合同，不代表任何生产字段映射。
11. Batch 8 复用既有 `DataDictionaryPage.vue` 作为唯一实体治理页面。前端只调用管理员合同，展示服务端校验结果与版本状态，不在浏览器重新计算发布有效性，也不保存物理数据源映射。
12. Batch 9 使用合成实体把应用服务发布、请求版本冻结、确定性解析、ScopeGrant 和 Execution 逻辑过滤编译串成同版本验收，并以离线冻结目录绑定真实测试节点。该门禁止于 connector-neutral DTO，不宣称已接业务数据库，也不恢复任何质量侧车。

## 失败语义与回滚

- 没有当前发布版本时，开关开启的运行时可使用既有 YAML 注册表；不能读取草稿来填补缺失版本。
- 请求所绑定的发布版本不可恢复时，相关实体解析/授权必须 fail closed，不能把新版本伪装为旧版本。
- 进程内只保留按 actor/role/workspace 隔离的有界请求快照缓存，用于覆盖请求创建到路由执行之间的目录或 ACL 变化。缓存驱逐、进程重启或历史目录不可恢复时必须 fail closed，不得用当前目录冒充历史版本。
- `FF_V2_ENTITY_REGISTRY_V1=false` 并重启 API 后恢复既有 YAML 注册表路径；不得删除 SQLite 中的草稿、快照和审计记录。

## 非目标

- V1 不定义 PP 或其他具体业务实体的含义、来源、字段或 match value。
- V1 不让 LLM 生成 SQL、绕过 ScopeGrant，或直接查询业务数据库。
- Batch 6 不配置 PP、聚丙烯、均聚 PP 或任何真实牌号的生产字段和值；这些仍由 owner 后续审核并通过管理面发布。
- V1 不实现双人审批、模型自动写字典或自动发布。

## Owner 审核点

在任何生产实体映射进入发布前，owner 必须逐条确认：业务语义、`entity_type`、`source_id`、`logical_field_ref` 与 `match_value`。这些值是业务治理事实，不由实现方推断。
