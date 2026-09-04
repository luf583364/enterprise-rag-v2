# Authorization Model v1

> **Batch 5 update (2026-08-26):** normal-query runtime mode is explicit:
> `legacy`, `shadow`, or `enforce`. The current local first-development
> profile is `enforce`, so V2 is the final authorization truth for ordinary
> queries. `shadow` remains available only as a comparison mode; `enforce` has
> no V1 or owner/shared authorization fallback.
> See `resource_authorization_v2.md` and `scope_grant_v2_runtime_cutover.md`.

状态：Batch 1–6 Authorization Control Plane V1 已实现，等待最终封版验收（2026-08-26）。

本文记录人员、组织与权限控制面的当前真值和兼容路径。正式多角色、Department Membership、Resource Authorization V2、ScopeGrant runtime cutover、Explain 和 Access Review 均已实现；当前本地首轮开发查询运行于 `enforce`，V2 是最终授权真值；`shadow` 仅保留为可回滚的比较模式。

面向普通用户的“可访问知识库”目录必须跟随同一个 runtime selector：`legacy`/`shadow` 使用 V1 有效知识库集合，`enforce` 使用 V2 集合。目录只在授权集合内继续检查 Active Release；它不得在 `shadow` 阶段提前切换到 V2，也不得在 `enforce` 阶段恢复 Organization 或 owner/shared 兼容兜底。V1-only 资源不会伪造 V2 Department/User 来源标签。

## 1. 状态标记

- **CURRENT**：当前运行路径。
- **COMPATIBILITY**：为保持现有调用与回滚而保留，不能扩展为新安全真值。
- **PLANNED**：需要后续 Batch 单独授权。
- **DEPRECATED**：已有替代边界，暂未删除。

## 2. 当前真值

### 2.1 身份和账号

**CURRENT** 登录链：

```text
api/identity.py::login
-> IdentityService.login
-> IdentityStore.get_user_by_username
-> 密码、锁定时间和 UserStatus.ACTIVE 校验
-> IdentityStore.create_session
-> IdentityStore.get_principal_by_token_hash
-> IdentityPrincipal
```

`users.status` 是 `ACTIVE / DISABLED / ARCHIVED` 生命周期真值；`is_active` 是受数据库约束的兼容投影。认证每次联查未撤销、未过期 session 和 ACTIVE 用户。非 ACTIVE 账号不能登录，也不能继续使用旧 session。

### 2.2 角色

**CURRENT**：

- `roles` 保存 BUILTIN/CUSTOM、ACTIVE/DISABLED、protected 和乐观 `version`。
- `role_capabilities` 保存 Role 到代码 Catalog key 的显式绑定；没有 Capability 定义表。
- `user_role_assignments` 支持一人多角色和 nullable `valid_from/valid_until`。
- admin/analyst/viewer 是 protected BUILTIN；其初始 Capability 为 Batch 1 显式快照，未来 Catalog key 不会自动授予 admin。
- Effective Capability 是 ACTIVE 用户全部有效 ACTIVE Role 的已注册绑定并集。

**COMPATIBILITY**：`UserRole` enum 与 `users.role` 继续服务旧 DTO/旧路径；后者按 admin > analyst > viewer 投影，任何安全决策不得读取它。

### 2.3 部门和成员关系

**CURRENT** 已有权威 `departments` 和 `user_department_memberships`，不得重复建表：

- Department 有 code、display name、ACTIVE/INACTIVE、revision 和创建/更新 actor。
- 同一用户可有多条 membership，显式标记 PRIMARY/SECONDARY、`access_enabled` 与有效期；当前 Resource Authorization V2 读取所有有效、已启用、ACTIVE Department 的 membership。
- `users.department` 是无外键的兼容展示文本。
- Department 支持组织树、revision 与 lifecycle；`users.department` 不参与正式安全决策。

**CURRENT**：上述成员授权语义由 Batch 3 建立。SECONDARY 仅在其自身有效、已启用且所属 Department 有 QUERY Grant 时产生 V2 资源资格；它不会自动继承 PRIMARY 的 KB 权限。

### 2.4 资源 Grant

**CURRENT** 已有 P0 `knowledge_base_access_grants`：

- subject 为 DEPARTMENT、USER 或 ORGANIZATION；
- resource 为 KnowledgeBase；
- capability 固定为 QUERY；
- status 为 ACTIVE/INACTIVE，带有效期、撤销原因和审计元数据。

**CURRENT** Resource Authorization V2 是“ACTIVE 用户 + 规范 Organization QUERY Grant”、“有效 membership + access_enabled + Department QUERY Grant”与“有效 User Direct QUERY Grant”的并集。负责人已确认规范 Organization 代表所有 ACTIVE 且未禁用用户；非规范 Organization ID 不参与授权，且不复制为逐用户 Grant。

### 2.5 ScopeGrant、Snapshot 和 Execution

当前启用路径的顺序是：

```text
服务端认证身份
-> RuntimeSnapshotProvider.freeze(identity/department context)
-> AuthorizedScopeService.authorize
-> GrantBackedKnowledgeScopeRegistryProvider
-> 客户端 requested resources 与服务端授权 KB 求交集
-> AuthorizedScopeGrant
-> AuthorizedResourceRoutingService eligibility/readiness 过滤
-> AuthorizedKnowledgeBaseSnapshotService.capture
-> ResourceSelectionPlan
-> backend_read / evidence_ingress / delivery 三次实时 Guard
-> Execution
```

授权和 readiness 过滤发生在 Snapshot 捕获前。客户端 `kb_id/resource_ids` 当前仍可显式缩窄范围，但不能扩大服务端 Grant；`collection_name` 不进入权限绑定。

普通查询的当前主路径不从 owner 或 admin 推导 QUERY Grant。不过 KB 列表、创建、发布和部分兼容 provider 仍存在 owner/admin 语义；这些属于后续 Batch 4/5 的兼容风险，Batch 1 不改变资源语义。

## 3. Batch 0 发现的权限旁路

### 3.1 后端

- `api/auth.py::require_admin` 直接检查 admin role，并兼容 deployment API key。
- `IdentityService._require_admin` 再次检查角色，人员接口形成双重字符串判断。
- 部门和 KB Grant 管理 service 使用 session-admin 字符串判断。
- KB 列表、文档发布、KB 操作、报告访问、observability 脱敏仍有 admin/owner 判断。
- 部分 observability 读 API 的后端 Guard 比前端 admin 路由更宽。
- 通用用户编辑的“最后管理员”检查是独立计数事务后再写角色，存在并发窗口。

### 3.2 前端

- `auth.ts::isAdmin` 由 `user.role === "admin"` 推导。
- 一级菜单、console 路由和多个入口复用 `isAdmin` 或 `roles:["admin"]`。
- 二级菜单没有逐项权限过滤。
- 人员页 `actions.*.allowed` 只表达目标账号状态资格，不表达操作者权限。
- `hasUsableApiKey` 混淆了“存在凭证”和“拥有授权”。
- “权限策略”页是只读数据策略投影，不是角色/Capability 管理页。

## 4. Capability Catalog 候选映射

Batch 1 只把真实存在的操作注册到代码 Catalog。后续是否把每个兼容 API 迁到细粒度 Guard，按批次推进。

| 真实接口/功能 | 当前限制 | Capability | Batch 1 |
|---|---|---|---|
| 人员目录 | require_admin + service admin | `identity.user.read` | Guard + UI |
| 创建人员 | require_admin + service admin | `identity.user.create` | Guard + UI |
| 编辑普通资料 | require_admin + service admin | `identity.user.edit` | Guard + UI |
| 修改兼容角色 | admin + 最后管理员预检查 | `identity.role.assign` | Guard + 原子保护 |
| 重置密码 | require_admin + service admin | `identity.user.reset_password` | Guard + UI |
| 停用/启用 | require_admin + 事务保护 | `identity.user.deactivate/reactivate` | Guard + UI |
| 归档/恢复 | require_admin + 事务保护 | `identity.user.archive/restore` | Guard + UI |
| purge eligibility/永久清除 | require_admin + 事务 blocker | `identity.user.purge` | Guard + UI |
| 部门读取 | session admin | `identity.department.read` | Catalog + 菜单投影 |
| 部门创建/更新 | session admin | `identity.department.manage` | Catalog + 菜单投影 |
| 主部门分配 | session admin | `identity.department.assign` | Catalog + 人员 UI |
| KB access-control 读取 | session admin | `authorization.grant.read` | Catalog + 菜单投影 |
| KB governance/Grant 写入 | session admin | `authorization.grant.manage` | Catalog + 菜单投影 |
| 普通知识查询 | role policy + Resource Grant | `knowledge.query.execute` | Catalog |
| KB 读取/管理 | admin/key/owner 兼容 | `knowledge.kb.read/manage` | Catalog + 菜单投影 |
| Release 读取/管理/发布/激活 | admin/key/owner 兼容 | `knowledge.release.read/manage/publish/activate` | Catalog |
| Entity Registry | require_admin | `system.entity_registry.read/manage/publish` | Catalog |
| 运行控制台 | admin/key | `system.runtime.read` | Catalog + 菜单投影 |
| 请求/审计读取 | 混合 Guard | `system.audit.read` | Catalog + 菜单投影 |
| Bad Case 写操作 | admin/key | `system.badcase.manage` | Catalog + 菜单投影 |
| Mapping review | 不完整 Guard | `system.mapping.read/manage` | Catalog |
| 数据策略投影 | admin console | `system.data_policy.read` | Catalog + 菜单投影 |
| 报告生成/读取/导出 | authenticated + owner/admin | `report.generate/read/export` | Catalog + 菜单投影 |
| 现有 require_admin 兼容入口 | admin 或 deployment key | `system.platform.manage` | 兼容 seam |

不注册当前不存在的 `identity.role.manage`、`authorization.explain` 或 `system.model.configure`。

## 5. Batch 2 当前实现

### 5.1 Catalog 与正式角色绑定

CapabilityDefinition 的 35-key 代码注册表是目录唯一真值。正式角色绑定由数据库保存，内置初始快照为：

- admin：显式冻结的 Batch 1 35-key 集合；
- analyst：知识查询、知识读取和报告操作；
- viewer：知识查询、知识读取和已有只读报告操作。

绑定只回答“能做什么”，不授予任何具体 KB、数据源或报告资源。

### 5.2 AuthorizationContext

每个请求从服务端身份计算一次并复用：

```text
actor_id
user_status
formal role objects / role_keys compatibility
capability_keys
authorization_revision
credential_kind (内部兼容信息，不进入公开 DTO)
```

持久用户必须重新读取且为 ACTIVE；DISABLED/ARCHIVED 或不存在的用户返回空 Capability。legacy deployment key 只通过既有服务器配置进入兼容 admin 映射，客户端不能提交 role 或 Capability。

### 5.3 Guard

统一提供 `require_capability`、`require_any_capability` 和 `require_all_capabilities`。未注册 key 与缺少 key 都 fail closed。细粒度拒绝使用稳定 `CAPABILITY_DENIED` 结构。

`require_admin` 保留函数名、FastAPI dependency 签名、dependency override、legacy API-key 和既有 401/403 可观察行为；其内部改为要求 `system.platform.manage`，并标记为兼容 seam。

### 5.4 authorization_revision

`authorization_state` 单例是 **CURRENT** 全局单调授权版本真值。Assignment、有效期、Role 状态、RoleCapability、账号生命周期与兼容 builtin replacement 在同一串行事务中更新事实、revision 和 audit。普通 Role 名称/描述修改不递增。activity ID 不再承担 revision 语义。

### 5.5 最后平台管理员

保护目标是“ACTIVE User + ACTIVE Role + 当前有效 Assignment + 显式 `system.platform.manage`”。系统还要求至少一个无到期 platform-manager anchor，避免未来自动到期造成零管理员。生命周期、Assignment、Role 状态和 RoleCapability 写都在 Apply 事务内复核；前端 Preview 不能替代后端复核。

### 5.6 前端最小投影

**CURRENT**：auth store 在服务端 `/api/auth/me` 成功后读取 `/api/auth/me/access-context`；读取失败会清空 Capability 并关闭管理菜单、路由和危险动作。`hasCapability(key)` 是统一展示入口，`isAdmin` 只保留为 `system.platform.manage` 的集中兼容投影。

人员页展示多个正式角色并通过 Assignment API 写入；独立角色页提供 CUSTOM 创建/编辑/启停、Catalog 分组、成员和 Preview。前端仍只用 Access Context Capability 决定入口；直接调用 API 仍由后端 Guard 拒绝。

## 6. 数据迁移方案

- `20260825_0031` 线性接在 0030 后，建立四张正式 RBAC 表。
- migration 在 DDL 前 fail-closed 预检 legacy role，并回填每个现有用户；未知值不猜测、不降级。
- `users.role` 保留为 compatibility projection，不是授权真值。
- `users.department` 保留展示兼容；成员扩展属于 Batch 3。
- 现有 P0 Grant 表保留；正式用户直授/有效期属于 Batch 4。
- 现有 ScopeGrant 保持不变；authorization revision 接入运行时属于 Batch 5。
- 不能自动推断多角色、secondary membership 授权、用户直授、Grant 原因/有效期或历史权限来源。

## 7. Batch 2 阻断门禁结论

- Alembic 当前是 `0029 -> 0030 -> 0031` 的线性单 head，没有 schema 分叉。
- `require_admin` 仍是稳定内部 seam，不是外部 SDK 契约；内部已转为 Capability 检查，函数入口不删除。
- 现有部门模型、P0 Resource Grant 与 ScopeGrant 均未由本 Batch 改写。
- 生命周期、正式角色、Assignment、RoleCapability、审计和 revision 已收口到同一串行化写边界。
- migration round-trip、未知 legacy role 阻断、全量后端、评估集和前端门禁均已通过。

因此 Batch 2 没有已知硬阻断，等待人工按本文件所列边界验收；不得据此提前进入 Batch 3。

## Batch 6 authorization operations

Effective Access Explain and Access Review are administrator-only, read-only
projections of formal RBAC, membership, Resource Authorization, and KB
availability. They never become an additional capability, membership, grant,
or ScopeGrant resolver. The Explain API is guarded by the existing
`authorization.grant.read` capability; Review returns governance findings and
recommendations without repairing data.

## 8. 明确未闭合项

### 8.0 Batch 2.5 Legacy Role Security Convergence（CURRENT）

`legacy_role_security_convergence_v1.md` freezes the post-convergence boundary:
formal RoleAssignment/RoleCapability is the functional-permission truth;
`users.role` is a compatibility projection only; and Department-to-KB QUERY
grants remain Resource Authorization V1. Platform-management capability does
not itself grant business KB query scope.

- 部门/KB Grant 管理服务仍是 session-admin 角色 Guard，尚未全面迁到 Capability。
- owner/admin KB 管理兼容路径仍存在。
- 普通查询可显式缩窄 `kb_id/resource_ids`，但这些客户端参数不能扩大 ScopeGrant；管理和实验路径维持正式显式资源契约。
- observability、mapping 等接口仍有后端 Guard 缺口。
- User Direct Grant、Effective Access Explain、Access Review、Resource/ScopeGrant runtime revision revalidation 均已实现；它们不改变 Organization 的未决业务语义。
- Role 物理删除、DENY、继承和策略表达式不在 Batch 2。
- 当前运行数据库的 Grant 与 release-ready KB 没有可执行交集，这是数据准备问题，不得误报为 Capability 拒绝。
