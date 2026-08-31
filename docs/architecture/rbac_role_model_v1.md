# Formal RBAC Role Model v1

状态：`CURRENT`（Batch 2，2026-08-25）

## 1. 权威关系

```text
代码 CAPABILITY_CATALOG
        │ 已注册 key
        ▼
role_capabilities ──> roles <── user_role_assignments ──> users
                                             │
                                             ▼
                              Effective Capability UNION
```

- Capability 定义只存在于代码；数据库没有 Capability definition 表。
- RoleCapability 是角色功能绑定真值。
- UserRoleAssignment 是用户角色来源真值。
- `users.role` 只是 admin/analyst/viewer 兼容投影。
- `authorization_state` 是独立全局授权版本真值。
- `user_activity_log` 记录发生的动作，不充当 revision。

## 2. Role

Role 有稳定 `role_key`、展示 name/description、`BUILTIN | CUSTOM`、`ACTIVE | DISABLED`、protected 和乐观 version。

BUILTIN `admin / analyst / viewer` 在 0031 migration 与空库 bootstrap 中确定性 seed。BUILTIN key、类型、Capability 绑定只读，不提供删除。CUSTOM 可以创建、修改展示字段、替换已注册 Capability、启停和查看成员；key 创建后不可修改。本版不实现 Role DELETE。

admin 的 35 个初始 Capability 是显式冻结快照，不是“当前 Catalog 全部”。未来新增 Catalog key 默认不会进入 admin。analyst 初始 5 个、viewer 初始 4 个，与 Batch 1 语义一致。

## 3. Assignment 与有效性

同一 `(user_id, role_id)` 最多一条当前 Assignment。有效条件：

```text
User.status == ACTIVE
Role.status == ACTIVE
valid_from IS NULL OR valid_from <= now
valid_until IS NULL OR valid_until > now
```

最终 Capability 为所有有效 Role 的已注册绑定并集；重复 key 去重。DISABLED/ARCHIVED User、DISABLED Role、future/expired Assignment 和未知 Capability 均不贡献权限。

撤销当前 Assignment 时先在同一事务写审计再删除关系。user FK 与 role FK 都是 RESTRICT；purge eligibility 在仍有关系时返回 `HAS_ROLE_ASSIGNMENTS`，不会 cascade。

## 4. Compatibility Projection

正式 assignment 写事务同步 `users.role`：

```text
admin > analyst > viewer
```

只有无到期且当前有效的 builtin assignment 可进入兼容投影；无可投影 builtin 时使用 viewer 作为现有 schema 的最小兼容值。Custom Role 永不写入该列。

旧 `PATCH user.role` 的明确语义是：替换全部 builtin base assignments，保留所有 custom assignments。该入口是 `COMPATIBILITY / DEPRECATED`；新前端只调用正式 Assignment API。

## 5. 事务、Revision 与 Audit

SQLite 所有高风险 RBAC 写使用 `BEGIN IMMEDIATE`。RoleStore 是唯一持久化写边界，RoleManagementService 是统一应用边界。

```text
事务内权限重验
-> mutation
-> 最后管理员重算
-> authorization_state.revision + 1
-> 强制 audit
-> commit
```

任何一步失败全部回滚。Role create、名称/描述更新不改变 Effective Access，因此不前进 revision；Assignment、有效期、Role status、RoleCapability 和 User lifecycle 会前进。

Role `version` 防止管理端丢失更新；过期提交返回 `ROLE_VERSION_CONFLICT`。Preview 只读、不前进 revision；Apply 不信任 Preview，并在事务内重新检查。

## 6. 最后平台管理员

平台管理员完全按最终 Capability 定义，不按 role key：

```text
ACTIVE User
+ ACTIVE Role
+ 当前有效 Assignment
+ role_capabilities 包含 system.platform.manage
```

系统必须至少保留一个无到期 platform-manager anchor。以下路径共用同一保护：账号停用/归档、Assignment 撤销或有效期修改、Role 停用、RoleCapability 移除。并发写在 SQLite 被 `BEGIN IMMEDIATE` 串行化，不能最终产生零管理员。

## 7. Resource Boundary

Role 不表达任何 KB、Source、Entity、Document、Row、Field、report resource、owner/shared 或 ScopeGrant。平台管理员和 admin 也必须通过普通 Resource Grant/ScopeGrant 数据边界；任何 feature flag 都不能绕过该控制面。

## 8. PLANNED / Out of Scope

- Batch 3 的扩展组织成员语义；
- Batch 4 的正式 Resource Grant；
- Batch 5 的 Effective Access 与 ScopeGrant revision；
- Batch 6 的完整权限中心；
- DENY、角色继承、优先级、直接用户 Capability、Role 删除。
