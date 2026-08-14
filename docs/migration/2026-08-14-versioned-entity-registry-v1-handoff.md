# Versioned Entity Registry v1（Batch 1–9）交接

日期：2026-08-14

## 验收结论

Versioned Entity Registry v1 的通用治理控制面、管理员 API、管理页面、不可变发布、请求级版本固定、Query Routing 实体解析、ScopeGrant 授权交集，以及 connector-neutral 的 Execution 逻辑过滤编译合同已完成并通过回归。

当前结论不等于“业务数据库实体过滤已经上线”。生产 Container 仍使用 `DenyAllEntityRegistryFields`，Execution filter compiler 也尚未连接销售、物流或其他业务 connector。真实业务字段未获 Owner 批准时，启用实体会以 `LOGICAL_FIELD_NOT_APPROVED` 阻断发布或编译；系统不会为了跑通而忽略实体过滤、扩大授权范围或执行全量查询。

本批没有建立 PP、聚丙烯、均聚 PP 或任何牌号的生产映射。牌号相关验收只证明：未知长标识不会被短别名误命中，系统不会凭模型猜测实体。

## 已交付范围

- 版本化领域合同：实体、别名、逻辑来源绑定、校验结果、不可变发布快照与运行时指针。
- SQLite 应用状态持久化：草稿、发布、单一活动指针和审计记录。
- 管理员 API：草稿创建/更新、校验、发布、版本列表和历史版本激活。
- 管理页面：`/admin/dictionaries`，只消费版本化 API，不直连运行时或业务数据库。
- 运行时注入：只读取活动发布快照；草稿永不进入 Query Routing。
- 确定性匹配：规范化、最长非重叠匹配、歧义 fail closed，不允许模型覆盖已发布绑定。
- 请求版本固定：实体解析、授权和被调用时的 Execution filter compiler 使用同一完整 `source_binding_version`。
- 双重回滚：历史不可变 release 激活，以及 feature flag 关闭后恢复原 YAML/动态知识库 registry。
- 清理 v0.2.4 遗留但从未接入主链的 V1↔V2 shadow-compare 与 session gray-release/canary 骨架及死文档；独立部署 smoke test 保留。

## 配置与前置条件

- 运行开关：`FF_V2_ENTITY_REGISTRY_V1`。
- 根 `.env` 当前值：`true`。
- `.env.example`：`false`。
- `application.local.yaml` 审计镜像：`true`。
- `application.example.yaml` 安全默认：`false`。
- 持久化前置：`PERSISTENCE_BACKEND=sqlite`。
- 依赖开关：`FF_V2_QUERY_ENVELOPE_V1=true`、`FF_V2_GOAL_ROUTING_V1=true`、`FF_V2_AUTHORIZED_SCOPE_GRANT=true`。
- 修改开关后必须重启 API；部署管理页面时还需重新构建并重启 Web。

开关关闭时，不构造版本化 runtime overlay，不读取草稿或活动指针，原 YAML/动态知识库 registry、日志、SSE 和既有授权边界保持不变。

## 数据迁移

Alembic head 为 `20260813_0023`，前一版本为 `20260812_0022`。迁移新增：

- `entity_registry_drafts`
- `entity_registry_releases`
- `entity_registry_runtime_pointer`
- `entity_registry_audit`

发布表通过 SQLite trigger 禁止更新和删除。运营回滚不得执行会删除这些状态表的 Alembic downgrade；应使用历史版本激活或 feature flag 回滚。

## 请求版本语义

QueryEnvelope 没有新增实体专用字段。现有 `source_binding_version` 是服务器针对 actor、role、workspace 可见的逻辑来源目录与已发布实体投影计算出的完整版本哈希：

- 草稿不参与版本计算。
- `entity_content_version` 只是实体发布内容的审计版本，不能替代完整 `source_binding_version`。
- Entity Registry 的 `release_id` 与系统 RuntimeSnapshot 的 release manifest ID 不是同一概念。
- 活动实体版本切换只影响后续新请求；已开始请求继续使用固定快照。
- 固定版本无法恢复时返回 `SOURCE_BINDING_VERSION_UNAVAILABLE`，不得用当前版本冒充历史版本。

## Batch 9 验收场景

端到端验收只使用内存 SQLite 应用状态和合成标识，不联网、不调用 GLM、不接业务数据库：

1. 未注册实体在授权前 fail closed。
2. 已保存草稿仍不进入运行时，且不改变完整版本。
3. 通过应用服务发布的实体可由固定快照解析并授权。
4. Execution 过滤输出只包含受治理的 `entity_id`、`source_id`、`logical_field_ref`、`match_value`。
5. 来源或实体未获授权时，在过滤编译和 connector 调用前拒绝。
6. 禁用版本和历史版本回滚只影响新请求，旧发布保持不可变。
7. 未注册的长牌号样式不会被短别名截获或凭空映射。
8. 存在活动实体版本时，`direct_answer_no_tools` 仍不获得业务范围或调用工具。
9. 关闭 feature flag 后恢复 legacy registry，已发布状态不被删除。

冻结评测目录为 `tests/evaluation/entity_registry_frozen_eval_v1.jsonl`，规范化 SHA-256 为 `5053890b44aec85b820b31242242d408758c41d5802050036f607ad96cfe3606`。该门禁验证处置与安全合同，不宣称模型准确率或真实数据库查询正确率。

## 实际验证结果

| 门禁 | 结果 |
|---|---|
| Entity Registry 端到端验收 | 9 passed |
| Alembic、持久化与发布元数据定向回归 | 31 passed |
| 完整后端 `pytest` | 1646 collected；1641 passed，5 skipped |
| 完整 `tests/evaluation` | 107 passed，31 skipped |
| 完整前端 Vitest | 64 files passed；232 tests passed |
| 前端生产构建 | passed；2596 modules transformed |
| Batch 9 Python Ruff check / format | passed |
| `git diff --check` | passed |
| 前端 ESLint（补充诊断） | 未全绿：未改动的 `src/api/business.test.ts` 有 10 个既有 unused mock 参数；另有 1 条既有 Vue warning |

跳过项属于既有条件性评测，没有失败项。pytest cache 的本机权限 warning 不影响测试执行；本轮使用仓库内独立 `--basetemp`。

前端 ESLint 诊断不影响本批已通过的 232 项 Vitest 与生产构建；本批未擅自修改无关的 `business.test.ts`。如要求仓库 lint 零错误，应另开小型维护提交处理该既有债务。

当前 Entity Registry 改动尚未创建独立 commit；此前 Query 统一入口提交为 `46dffd2`，不代表本批实体字典已经提交或发布。

## 上线步骤

当前只能上线治理控制面：

1. 在开关关闭状态执行 Alembic `upgrade head`，确认 head 为 `20260813_0023`。
2. 核对 SQLite 与三个依赖开关已满足。
3. 设置 `FF_V2_ENTITY_REGISTRY_V1=true` 并重启 API；重新构建/部署 Web。
4. 验证管理员可进入 `/admin/dictionaries`，匿名和普通用户被拒绝。
5. 验证草稿不会改变运行时版本，未批准逻辑字段稳定阻断。
6. 不发布任何未经 Owner 确认的业务实体、来源、逻辑字段或匹配值。

## 回滚

版本回滚：调用 `POST /api/admin/entity-registry/releases/{release_id}/activate`，提交当前活动指针的 CAS 前置值与审计原因，激活历史不可变 release。只影响之后创建的请求。

能力回滚：将根 `.env` 的 `FF_V2_ENTITY_REGISTRY_V1=false`，重启 API。系统恢复原 YAML/动态知识库 registry，不删除草稿、发布快照或审计记录。

两种回滚均不得绕过 RBAC、来源/实体绑定、行列策略、只读数据库或 Evidence 验证。

## Owner Gate 与后续工作

真实销售/物流数据接入前，Owner 仍需逐项批准：

1. 业务实体语义，包括 PP、聚丙烯、均聚 PP 与牌号之间的真实关系。
2. 每个业务来源的稳定 `source_id`。
3. 只暴露逻辑含义的 `logical_field_ref` 与准确 `match_value`。
4. 用正式 approved-field catalog 替换 deny-all 适配器。
5. connector-owned 参数化逻辑字段适配器、行列隔离与真实数据端到端测试。
6. 是否允许首个生产实体 release 进入流量。

本批不恢复也不依赖 Execution/Evidence Comparison、Analysis Shadow、RoutePlan Shadow、Canary、模型实验或检索评测管理能力。后续接库只能附着在既有 Execution capability adapter ingress，不得创建第二条查询链。
