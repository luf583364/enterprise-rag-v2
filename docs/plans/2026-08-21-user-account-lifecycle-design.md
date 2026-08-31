# 人员账号生命周期重构设计

状态：实施依据（2026-08-21）

## 1. 目标与已确认边界

本次把账号管理从 `is_active` 二态升级为 `ACTIVE / DISABLED / ARCHIVED`，并让停用、重新启用、归档、恢复和永久清除拥有一致的领域、API、审计和界面语义。归档保留历史，默认不进入人员目录；恢复只回到 `DISABLED`；永久清除不是状态，只允许删除从未登录且没有任何真实引用的误建账号。

认证使用服务端随机 session cookie，不存在 JWT、Refresh Token 或用户绑定 API Key。`auth_sessions` 每次鉴权联查用户活动状态，现有停用已经能使旧 cookie 立即失效。部署 API Key 使用不落库的 synthetic principal，不属于人员生命周期。

当前直接用户外键为 `auth_sessions`、`user_preferences`、`user_department_memberships`，均带 `ON DELETE CASCADE`。实现不会利用 cascade 清历史；purge 资格要求这些表零行。非 FK 的知识库 owner、聊天 owner/actor、报告 created_by、治理 actor/approver 等也按真实列精确检查。`user_activity_log` 是账号审计真值；非生命周期活动会阻断 purge，单纯的停用/归档/恢复审计不算真实使用足迹，并会在 purge 后继续保留。

本改造属于不可绕过的身份控制面，不增加可关闭后绕过安全规则的 Feature Flag。迁移保留所有现有数据，不按用户名自动归档或删除。

## 2. 方案比较与选择

### 方案 A：统一 `status` + `is_active` 兼容投影（采用）

新增受约束的 `users.status`，回填规则为 `is_active=true -> ACTIVE`、`false -> DISABLED`。`is_active` 暂时保留给现有知识授权和前端调用，但所有仓储写入必须同时维护 `is_active == (status == ACTIVE)`，数据库约束阻止漂移。后续在全部消费者迁移到 `status` 后删除兼容字段。

### 方案 B：立即移除 `is_active`（拒绝）

语义最干净，但知识库访问守卫、发布流程、个人中心和大量测试仍读取该字段。一次性移除会把账号生命周期改造扩大为跨控制面的高风险切换。

### 方案 C：增加 `is_archived`（拒绝）

改动较小，但会形成 `is_active/is_archived` 双真值，允许不合法组合，无法可靠表达状态转换。

## 3. 数据模型与审计

`UserStatus` 定义 `ACTIVE / DISABLED / ARCHIVED`。`users` 增加：

- `status`：生命周期唯一真值；
- `status_changed_at`：最近一次转换时间；
- `status_changed_by`：执行者 ID。

不增加 `is_archived/is_deleted/PURGED`。停用、归档原因及完整转换历史写入现有 `user_activity_log`。该表增加 nullable 的 `actor_user_id`、`previous_status`、`new_status`、`reason` 和 `metadata_json`；普通登录/资料活动保持兼容。生命周期事件使用 `USER_DEACTIVATED / USER_REACTIVATED / USER_ARCHIVED / USER_RESTORED / USER_PURGED`。

purge 在同一事务内重新检查资格、删除用户并写墓碑。墓碑保留 target user ID、账号标识的 SHA-256 摘要、执行者、时间、原因和资格摘要，不保留密码、Token 或不必要个人信息。

迁移 revision 接在 `20260819_0028` 后。SQLite 使用 batch alter 建约束并验证 downgrade；`init_db` 的 required revision 同步更新。

## 4. 领域服务、事务与接口

`IdentityService` 继续作为唯一业务入口，新增：

- `deactivate_user`: `ACTIVE -> DISABLED`；
- `reactivate_user`: `DISABLED -> ACTIVE`；
- `archive_user`: `ACTIVE|DISABLED -> ARCHIVED`；
- `restore_user`: `ARCHIVED -> DISABLED`；
- `check_purge_eligibility`；
- `purge_user`。

非法转换返回结构化冲突。当前账号不能停用、归档或清除。活动管理员角色被移除、停用或归档时，必须保证仍有至少一个 `ACTIVE admin`。

仓储为状态转换和 purge 提供单事务操作。SQLite 在事务开始使用真实的 `BEGIN IMMEDIATE` 串行化写入；支持行锁的方言锁定目标用户和活动管理员集合。服务层先校验，仓储在锁内重新校验，防止两个管理员并发互相停用。

目标 API：

```text
POST   /api/admin/users/{id}/deactivate
POST   /api/admin/users/{id}/reactivate
POST   /api/admin/users/{id}/archive
POST   /api/admin/users/{id}/restore
GET    /api/admin/users/{id}/purge-eligibility
DELETE /api/admin/users/{id}
```

旧 DELETE 只在仓库内部前端和测试中用于停用，未发现公开兼容承诺，因此同步迁移全部调用方后，DELETE 改为真实 purge。生命周期写操作要求 reason；purge 还要求登录账号名确认。前端的 eligibility 不是授权，DELETE 在事务内完整重验。

## 5. Purge blocker

实现只使用真实数据：

- `CURRENT_USER`；
- `LAST_ACTIVE_ADMIN`；
- `PROTECTED_BOOTSTRAP_ACCOUNT`（当前真实可识别条件为 `created_by IS NULL`）；
- `NOT_ARCHIVED`；
- `HAS_LOGIN_HISTORY`；
- `HAS_AUTH_SESSION_HISTORY`；
- `HAS_DEPARTMENT_HISTORY`；
- `HAS_USER_PREFERENCES`；
- `HAS_ACCOUNT_AUDIT`（非生命周期活动）；
- `HAS_CURRENT_OWNERSHIP`（知识库、聊天会话）；
- `HAS_HISTORICAL_REFERENCES`（消息、报告、导出、路由、回放、实体注册、知识库版本/发布、部门/授权修改、shadow review 等精确列）；
- `CREATED_OTHER_USERS`。

系统没有可靠的 account_type/provisioning_source，不能根据 `showcase_*` 猜来源。系统也没有用户绑定 API Key、报告 owner_id 或通用 assignee/manager 字段，不为它们虚构检查。

## 6. 列表与前端交互

人员目录改为服务端搜索、状态筛选和分页，响应包含 `items/total/page/page_size/status_counts/active_admin_count/locked_count`。默认状态范围为 `ACTIVE + DISABLED`，显式 `status=ARCHIVED` 才返回归档账号。“全部”指未归档目录。

操作列保留明确的“编辑”“重置密码”和“更多”。新增复用 tokens 的可访问 `AppActionMenu`：支持键盘、Escape、外部点击、focus-visible、disabled reason。状态菜单为：

- ACTIVE：停用账号、归档账号；
- DISABLED：重新启用、归档账号；
- ARCHIVED：恢复账号、永久清除。

生命周期操作使用带原因的文字确认。永久清除先展示结构化资格结果；只有 eligible、原因填写完成且输入登录账号名完全匹配时才能提交。当前账号/最后管理员等限制由后端目录投影提供说明，前端只展示，不承担授权决策。

## 7. 测试数据与维护工具

pytest 身份测试继续使用 memory/temp SQLite，并增加 fail-closed 保护，拒绝测试进程连接非 test SQLite/临时数据库。截图污染来源是 `scripts/showcase/run-browser-showcase.ps1`：当前每次生成 GUID 用户，cleanup 直接写 store 停用。

展示流程改为显式稳定 `SHOWCASE_USERNAME`、显式 operator 和正式 `IdentityService` 生命周期调用；普通启动不会创建展示账号。历史账号不自动处理。

新增 `scripts/maintenance/archive_accounts.py`：默认 dry-run，必须显式 `--apply`，必须提供账号前缀和环境确认，显示脱敏数据库环境、命中/可归档/阻断原因，只调用 `IdentityService.archive_user`，不提供批量 purge。

## 8. 验证与未闭合边界

测试覆盖状态转换、默认目录、分页统计、旧凭证、当前账号/最后管理员、purge blockers、墓碑、迁移 round-trip、展示脚本及前端菜单/确认。UI 按 1440/1680/1920 宽度检查，菜单与 modal 必须可键盘操作且不只用颜色表达状态。

当前没有持久 service-account 分类和跨进程通用分布式锁。SQLite 使用数据库级写锁真实串行化；MySQL/其他支持方言使用行锁。未来引入 SSO/service accounts 时必须新增明确 account type，而不是扩展用户名启发式。
