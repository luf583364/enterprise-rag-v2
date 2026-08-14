# 动态实体字典 V1 实施计划

## 目标与边界

在现有“系统治理 → 数据字典”页面实现实体草稿维护、确定性校验、发布、回滚与审计。Query Routing、ScopeGrant 和经营分析必须使用同一份已发布、不可变的实体版本。

```text
管理端草稿
  -> 确定性校验
  -> 不可变发布快照
  -> 当前版本指针
  -> QueryEnvelope 固定版本
  -> 实体解析
  -> ScopeGrant 授权
  -> Execution 按批准绑定过滤
```

草稿不得进入查询。GLM 只可提出实体候选，不能写入、发布或激活实体字典。不新增第二条 Query Routing 或 Analysis 主链。

## 执行约束

- 使用短期分支 `feature/entity-registry-v1`。
- 先冻结 ADR 和 API 合同，后实现运行时。
- 所有功能位于 `FF_V2_ENTITY_REGISTRY_V1` 后；完成前保持关闭。
- 不自动 stash、reset 或 checkout 既有改动。
- PP 等业务实体的真实语义、来源和逻辑字段绑定必须由 owner 审核，不能硬编码或猜测。

## 批次与检查点

### Batch 1：冻结设计和合同

- 新增 ADR、API 合同与跨端 TypeScript 类型。
- 确定 SQLite 应用状态库、草稿/不可变发布快照、运行时仅读当前发布版本、原子指针回滚、`source_binding_version` 版本绑定、管理员直发审计等边界。
- 检查点：owner 审查 `entity_type` 与 `EntitySourceBinding` 的业务语义边界。

### Batch 2：持久化与迁移

- 新增 SQLite/Alembic 迁移与草稿、发布快照、当前指针、审计四类持久化记录。
- 草稿采用 revision 乐观锁；发布快照保存规范化 JSON 与 SHA-256；发布/切换指针同一事务完成。

### Batch 3：纯领域校验和确定性匹配

- 新增领域模型、校验器、匹配器和端口。
- 阻断重复规范化别名、未启用来源、未批准逻辑字段、冲突绑定、空 match value、超出合同上限等发布问题。
- 匹配使用大小写/空白/连接符规范化、精确优先、最长非重叠原则；允许多实体，发布阶段阻断等长歧义。

### Batch 4：应用服务、发布与回滚

- 实现草稿 CRUD、发布差异、校验、不可变快照、原子激活、历史回滚、审计、幂等与 stale revision 拒绝。
- 服务不得查询业务数据、调用 GLM、生成 SQL 或修改 Query Routing 决策。

### Batch 5：运行时版本固定

- 发布实体并入运行时注册表；`RuntimeSnapshotProvider` 计算包含实体快照的 `source_binding_version`。
- 单个请求中的解析、ScopeGrant 和 LegacyExecutionIntent 必须读取同一版本；发布过程中请求继续使用开始时版本，否则 fail closed。
- 开关关闭或无发布版本时只回退至既有 YAML 注册表，绝不读取草稿。

### Batch 6：Execution 实体过滤闭环

- 提供 `EntityExecutionBindingResolver`，只输出已授权的 `entity_id`、`source_id`、`logical_field_ref`、`match_value`。
- 不允许前端或模型文本直达物理字段；无有效绑定必须 fail closed，不能退化成无过滤统计。
- 此批开始前 owner 必须确认真实业务实体的语义与来源绑定。
- 2026-08-13 owner 调整范围：本批只实现通用过滤 DTO、版本化发布快照端口、纯解析器与 Execution 调用前编译接口；不接业务数据库、不发布 PP/牌号真实字段映射。真实 connector 接入时再完成生产映射审核。

### Batch 7：管理 API 与 Feature Flag

- 增加管理员 API、Pydantic schema、配置镜像、`FF_V2_ENTITY_REGISTRY_V1` 及默认关闭/本地开启/回滚测试。

### Batch 8：嵌入既有前端页面

- 复用 `DataDictionaryPage.vue`，展示运行时版本、草稿状态、校验阻断、发布记录与回滚确认；不建立平行后台。

### Batch 9：端到端验收与文档

- 覆盖未注册、仅草稿、发布、授权、执行过滤、禁用/回滚、牌号槽位与 direct answer 回归。
- 更新运行指南、交接文档、QueryEnvelope 的版本绑定说明和评测用例。
- 2026-08-14 owner 冻结验收边界：只使用脱敏合成实体和测试批准目录验证控制面，不接销售/物流数据库，不发布 PP、聚丙烯、均聚 PP 或真实牌号映射。牌号场景只验证未知标识不会被短别名误命中或被系统发明。
- 冻结门禁是离线 pytest 与不可变用例目录，不恢复已删除的 Shadow、Comparison、Canary 或模型/检索实验平台。

## 上线与回滚

当前批可上线的是治理控制面：迁移 → 重启 API → 开启开关 → 录入草稿/校验 → 验证未批准字段 fail closed → 核对 YAML fallback 与版本一致性。真实启用实体的首次发布必须等待 owner 批准业务语义、逻辑字段目录和 connector 参数化适配器后再执行，不能为跑通流程临时发明映射。

回滚可激活历史发布版本，或将 `FF_V2_ENTITY_REGISTRY_V1=false` 后重启 API。回滚不得删除草稿、发布快照或审计记录，既有 YAML 注册表和旧路径须可用。
