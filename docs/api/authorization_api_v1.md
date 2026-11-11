# Authorization API v1

> **P0 API 边界加固（2026-08-31）：** 业务分析、普通查询入口、全局观测与 Bad Case
> 接口现已强制使用交互式登录会话和正式 Capability；部署 API Key 不再被投影为这些入口的
> 管理员身份。完整路由矩阵、401/403 语义、迁移和历史观测数据限制见
> [`API 边界鉴权加固 v1`](../architecture/api_boundary_authorization_hardening_v1.md)。

> **Batch 4 update:** feature-gated shadow Resource Authorization V2 management and diagnostics are documented in `resource_authorization_v2.md`. They do not alter this document's normal chat/ScopeGrant contract.

状态：`CURRENT`（Batch 2，2026-08-25）

本文定义正式 Role、RoleCapability、多角色 Assignment、Access Context 与管理 API。Capability 定义的唯一权威仍是 `app/domain/authorization/capabilities.py::CAPABILITY_CATALOG`；数据库只保存 Role 到已注册 key 的绑定。

2026-10-22 负责人确认：`viewer` 及继承只读基础能力的 `analyst` 默认增加 `network.external_model.use`，让知识查询可使用已发布云端回答模型。现有库通过迁移 `20261022_0057` 同步；不隐含资源访问、资料外发、联网搜索或模型管理权限，冻结 admin/super_admin 绑定不变。依据与回退见[只读知识问答决策](../decisions/2026-10-22-knowledge-reader-cloud-dialogue.md)。

## 1. 当前用户 Access Context

```http
GET /api/auth/me/access-context
Cookie: <有效登录会话>
```

```json
{
  "user_id": "user-123",
  "status": "ACTIVE",
  "roles": [
    {"key": "analyst", "name": "分析人员", "type": "BUILTIN"},
    {"key": "custom.report.manager", "name": "报告管理员", "type": "CUSTOM"}
  ],
  "capabilities": ["knowledge.query.execute", "report.generate"],
  "authorization_revision": 42
}
```

约束：

- 只读取服务端认证身份，不接受客户端提交的 role、Capability 或 revision。
- 只有 ACTIVE User、ACTIVE Role、当前有效 Assignment 才参与计算。
- `capabilities` 是所有有效 Role 的已注册 RoleCapability 并集并去重。
- `authorization_revision` 读取独立 `authorization_state` 单例，不再来自 activity ID。
- 响应不包含密码、session token、Resource Grant 或资源范围。

## 2. 有效授权规则

```text
User.status == ACTIVE
AND Role.status == ACTIVE
AND (valid_from IS NULL OR valid_from <= now)
AND (valid_until IS NULL OR valid_until > now)
AND capability_key 存在于代码 Catalog
```

第一版仅做 ALLOW 并集；没有 DENY、角色继承、优先级或策略表达式。未知持久化 Capability fail closed，不贡献权限。

`users.role` 保留为 `admin / analyst / viewer` 兼容投影，不再参与 Effective Capability 计算。投影优先级是 admin、analyst、viewer；无可投影 builtin 时使用最小兼容 viewer。正式多角色真值仅在 `user_role_assignments`。

## 3. 后端 Guard

```text
require_capability(key)
require_any_capability(key, ...)
require_all_capabilities(key, ...)
```

同一请求只解析一次 `AuthorizationContext` 并复用。缺少已注册 key 或请求未注册 key 均返回 `403 CAPABILITY_DENIED`；未认证保持 `401`。

Role/Catalog/Preview 管理使用现有 `system.platform.manage`。Assignment 查询与写入使用现有 `identity.role.assign`；本 Batch 不新增 `identity.role.read/manage`。

`require_admin` / `require_api_key` 是 `COMPATIBILITY` seam，内部检查显式数据库 admin 绑定中的 `system.platform.manage`。deployment API key 不获得 Resource Grant。

## 4. Role 与 Capability Catalog API

| 方法 | 路径 | Capability | 语义 |
|---|---|---|---|
| GET | `/api/admin/capabilities` | `system.platform.manage` | 只读代码 Catalog |
| GET/POST | `/api/admin/roles` | `system.platform.manage` | 列表、创建 CUSTOM |
| GET/PATCH | `/api/admin/roles/{role_id}` | `system.platform.manage` | 详情、名称/描述更新 |
| POST | `/api/admin/roles/{role_id}/activate` | `system.platform.manage` | 启用 |
| POST | `/api/admin/roles/{role_id}/deactivate` | `system.platform.manage` | 停用；保护角色拒绝 |
| POST | `/api/admin/roles/{role_id}/archive` | `system.platform.manage` | 已停用 CUSTOM 归档；受开关控制 |
| POST | `/api/admin/roles/{role_id}/restore` | `system.platform.manage` | 从归档恢复，仍为停用 |
| DELETE | `/api/admin/roles/{role_id}` | `system.platform.manage` | 仅删除已归档且无任何成员分配的 CUSTOM |
| GET/PUT | `/api/admin/roles/{role_id}/capabilities` | `system.platform.manage` | 查看、替换 CUSTOM 绑定 |
| GET | `/api/admin/roles/{role_id}/users` | `system.platform.manage` | 查看成员 |
| POST | `/api/admin/roles/{role_id}/change-preview` | `system.platform.manage` | Capability/停用影响预览 |

BUILTIN 的 key、类型和 Capability 绑定只读，内置／受保护角色不允许归档或删除。CUSTOM key 创建后不可修改。
2026-10-19 经负责人确认增加归档及归档内删除，替代之前“不提供 DELETE”的限制：

- `FF_V2_ROLE_ARCHIVE_V1` 默认 false；列表返回 `archive_enabled`。正常 `GET /roles` 排除归档，`GET /roles?archived=true` 只返回归档；开关关闭时归档查询和三个新写入口均为 404。
- RoleResponse 增加可空 `archived_at` 和 `actions`，后者提供 edit/activate/deactivate/set_capabilities/archive/restore/delete 的 allowed/reason。前端不得因缺少新字段自行放开归档能力。
- 归档须先停用。归档后禁止编辑、启用、变更权限和新增分配，允许从成员页审计撤销现有分配。恢复保持停用；再次启用仍需既有校验。
- 三个操作复用 `expected_version` 和至少三个非首尾空白字符的 `reason`。DELETE 另需 `confirm_key` 与完整稳定 key 精确匹配；成功为 204。缺权 403，未登录 401，陈旧版本／错误状态／仍有成员／确认不匹配 409，非法 DTO 422。
- 删除前检查全部 Assignment，包括失效／到期分配；负责人选择先显式撤销，不连带清理人员配置。删除以 `deleted_at` 墓碑退出管理读取，详情返回 404、不可恢复，key 保留不得重用；不物理删除角色、能力绑定或审计。
- 归档、恢复、删除与版本、授权 revision、ROLE_ARCHIVED/ROLE_RESTORED/ROLE_DELETED 审计处于同一串行事务，审计失败全部回滚。关闭开关不恢复归档／删除角色的权限。

状态库依赖迁移 `20261019_0056`。恢复／关闭开关的边界见[角色归档决策](../decisions/2026-10-19-role-archive-v1.md)。

角色更新和 Capability 替换携带 `expected_version`。过期提交返回：

```json
{
  "detail": {
    "code": "ROLE_VERSION_CONFLICT",
    "message": "role version does not match",
    "current_version": 3
  }
}
```

## 5. User Role Assignment API

| 方法 | 路径 | Capability | 语义 |
|---|---|---|---|
| GET | `/api/admin/users/{user_id}/roles` | platform manage 或 role assign | 正式角色、Assignment、并集 |
| POST | `/api/admin/users/{user_id}/roles` | `identity.role.assign` | 分配 BUILTIN/CUSTOM |
| PATCH | `/api/admin/users/{user_id}/roles/{role_id}` | `identity.role.assign` | 修改有效期 |
| DELETE | `/api/admin/users/{user_id}/roles/{role_id}` | `identity.role.assign` | 审计后撤销当前 Assignment |
| POST | `/api/admin/users/{user_id}/roles/{role_id}/change-preview` | `identity.role.assign` | 撤销/有效期影响预览 |

写请求必须有 reason，并携带 `expected_role_version`。同一用户与 Role 只有一条当前 Assignment；重复分配返回 `ASSIGNMENT_CONFLICT`。撤销物理删除当前关系，但事务审计保留历史事实，用户 purge 不会通过 FK cascade 静默删除 Assignment。

旧 `PATCH /api/admin/users/{id}` 的 `role` 字段是 `COMPATIBILITY / DEPRECATED`：内部替换全部 builtin base assignments，保留 custom assignments；新前端只调用正式 Assignment API。

## 6. Preview 与 Apply

Preview 至少返回影响用户数、ACTIVE/非 ACTIVE 数、Capability 增减、是否影响 platform manager、稳定 blockers。Preview 不写数据库、不推进 revision，也不是授权 token；Apply 在串行事务内重新计算。

移除最后平台管理能力时返回 `LAST_PLATFORM_MANAGER`。SQLite 的保护事务使用 `BEGIN IMMEDIATE`；检查、变更、revision 与审计一起提交或一起回滚。

## 7. Authorization Revision 与 Audit

`authorization_state(state_id=1)` 是全局单调 revision 真值。以下变化递增：

- Assignment 创建、撤销、有效期修改；
- Role activate/deactivate；
- RoleCapability 增删；
- User ACTIVE/DISABLED/ARCHIVED 生命周期变化；
- legacy builtin replacement。

Role 创建、名称和描述变化不改变 Effective Access，因此不递增。Audit 表示“发生了什么”，revision 表示“当前授权状态版本”；二者同事务，但互不代替。

## 8. 资源边界

Role 只回答“能执行什么功能”。它不绑定 KnowledgeBase、Source、Entity、Document、Row、Field、报告或 owner/shared 关系。`system.platform.manage` 不产生业务资源权限；Resource Grant、ScopeGrant 与数据策略仍沿现有独立主链执行。
