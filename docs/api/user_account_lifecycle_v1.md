# User Account Lifecycle v1

状态：当前已实现（2026-08-21）

## 1. 真值与兼容字段

`users.status` 是账号生命周期唯一真值：`ACTIVE | DISABLED | ARCHIVED`。`is_active` 仅是兼容投影，数据库约束强制 `is_active == (status == ACTIVE)`；所有新写操作必须进入 `IdentityService`，普通 `PATCH /api/admin/users/{id}` 不接受 `status` 或 `is_active`。

合法转换：

```text
ACTIVE   -> DISABLED  deactivate
DISABLED -> ACTIVE    reactivate
ACTIVE   -> ARCHIVED  archive
DISABLED -> ARCHIVED  archive
ARCHIVED -> DISABLED  restore
```

恢复不会直接启用。`DISABLED/ARCHIVED` 不能登录；进入这两个状态时，同一事务撤销目标账号的全部活动 session。当前认证没有 JWT、Refresh Token 或用户绑定 API Key；每个受保护请求都通过服务端 session 联查 `users.status=ACTIVE`。

## 2. 管理 API

所有接口沿用 `/api/admin/users`，要求持久化的活动管理员 session。旧部署 API Key 是无用户记录的兼容 principal，不能执行危险生命周期或清除操作。

| 方法 | 路径 | 请求 | 结果 |
|---|---|---|---|
| `GET` | `/api/admin/users` | `status=ALL|ACTIVE|DISABLED|ARCHIVED&q=&page=&page_size=` | 服务端筛选、统计、分页；`ALL` 默认只含 ACTIVE+DISABLED |
| `POST` | `/{id}/deactivate` | `{"reason":"..."}` | ACTIVE -> DISABLED |
| `POST` | `/{id}/reactivate` | `{"reason":"..."}` | DISABLED -> ACTIVE |
| `POST` | `/{id}/archive` | `{"reason":"..."}` | ACTIVE/DISABLED -> ARCHIVED |
| `POST` | `/{id}/restore` | `{"reason":"..."}` | ARCHIVED -> DISABLED |
| `GET` | `/{id}/purge-eligibility` | 无 | 结构化清除资格与 blockers |
| `DELETE` | `/{id}` | `{"username_confirmation":"...","reason":"..."}` | 事务内重验后真实永久清除 |

`DELETE` 不再表示停用。仓库内旧调用已经迁到 `POST /deactivate`；审计未发现公开兼容承诺，因此未保留语义错误的 deprecated DELETE。

## 3. 目录响应

```json
{
  "items": [],
  "total": 0,
  "page": 1,
  "page_size": 20,
  "status_counts": {"active": 0, "disabled": 0, "archived": 0},
  "active_admin_count": 1,
  "locked_count": 0
}
```

`total` 只统计当前 status 范围和搜索条件；`status_counts` 在同一搜索条件下统计三种状态，用于跨页指标。每个 item 带 `actions` 预览及不可操作原因；这只是 UI 提示，写接口仍在事务内重验。

## 4. 永久清除

永久清除不是状态，只允许已经归档且真正零使用足迹的误建账号。当前真实 blockers：

- `CURRENT_USER`、`PROTECTED_BOOTSTRAP_ACCOUNT`、`NOT_ARCHIVED`、`LAST_ACTIVE_ADMIN`；
- `HAS_LOGIN_HISTORY`、`HAS_AUTH_SESSION_HISTORY`、`HAS_DEPARTMENT_HISTORY`、`HAS_USER_PREFERENCES`；
- `HAS_ACCOUNT_AUDIT`：非生命周期活动审计；单纯 deactivate/archive/restore 事件不构成使用足迹；
- `HAS_CURRENT_OWNERSHIP`：`knowledge_bases.owner_actor_id`、`chat_sessions.owner_actor_id`；
- `HAS_HISTORICAL_REFERENCES`：仓库真实存在的 actor/created_by/approved_by/reviewer 等历史列；
- `CREATED_OTHER_USERS`。

任何无法证明为零的情况均拒绝。资格在 DELETE 的串行化事务内重新计算；SQLite 使用 `BEGIN IMMEDIATE`，其他方言使用 `SERIALIZABLE` 加行锁，冲突失败而不是乐观放行。所有直接 FK 行必须为零，所以不会利用 `ON DELETE CASCADE` 清除会话、偏好或部门历史。

成功后，用户记录消失；原账号标识在保留的生命周期审计和 `USER_PURGED` 墓碑中替换为 SHA-256 摘要。墓碑保留 target ID、actor、时间、原因和资格摘要，不保存密码、Token 或完整账号名。

## 5. 审计与错误

事件：`USER_DEACTIVATED`、`USER_REACTIVATED`、`USER_ARCHIVED`、`USER_RESTORED`、`USER_PURGED`。记录 actor、target、前后状态、原因、IP、时间和安全 metadata。危险写操作被拒绝时，在操作者自己的活动审计中记录对应 `*_DENIED`、目标 ID 和稳定错误码，不把 blocker 细节泄露到越权主体。当前 identity HTTP 栈没有通用 request/trace ID middleware，因此不会伪造这两个字段。

非法转换和 purge 冲突使用 HTTP 409。purge 拒绝响应：

```json
{
  "detail": {
    "code": "PURGE_BLOCKED",
    "message": "user is not eligible for permanent purge",
    "eligibility": {"eligible": false, "target_user_id": "...", "current_status": "ARCHIVED", "blockers": []}
  }
}
```

## 6. 兼容过渡与未实现

- `is_active` 尚未删除；它只用于旧消费者读取和数据库一致性投影。移除前需迁完全部消费者和迁移约束。
- 当前权限模型只有平台管理员，没有可复用的 `user.purge` 细粒度 capability；未发明新权限字符串。
- 当前没有可靠 `account_type/provisioning_source`，bootstrap 保护只能 fail-closed 使用 `created_by IS NULL`；不能按用户名推断 service/demo/test 身份。
- 当前没有用户绑定 API Key、通用 assignee/manager 所有权或报告 `owner_id`，未虚构相应检查。
