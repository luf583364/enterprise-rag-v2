# API 边界鉴权加固 v1

状态：`CURRENT`（2026-08-31）

本文记录业务分析、普通查询入口和观测审计接口的 P0 鉴权边界。它不改变
`Query Routing -> Execution -> Evidence -> Analysis -> Delivery` 五层主架构；鉴权仍属于
不可绕过的数据控制面。

## 1. 统一执行顺序

受保护接口必须按以下顺序执行：

```text
认证交互式登录会话
-> 从服务端数据库解析 AuthorizationContext
-> 校验 Capability
-> 校验资源、所有者或授权版本边界
-> 进入业务服务
```

- 没有会话、伪造会话、过期会话或已失效账号：`401`。
- 身份有效但缺少所需 Capability：`403 CAPABILITY_DENIED`。
- 客户端提交的 role、Capability、actor_id 和 authorization_revision 均不可信。
- Feature Flag 只决定功能是否启用，不授予权限。
- 部署 API Key 不是人员或服务账号身份，不能进入下表入口。未来如需机器调用，必须先建立有独立 actor、能力绑定、生命周期和审计记录的正式服务账号模型。

## 2. 当前接口映射

| 接口 | 必须登录 | Capability |
|---|---:|---|
| `POST /api/chat` | 是 | `knowledge.query.execute` |
| `POST /api/workspace/route` | 是 | `knowledge.query.execute` |
| `POST /api/business/analytics` | 是 | `business.analytics.execute` |
| `GET /api/business/analytics/capabilities` | 是 | `business.analytics.execute` |
| `GET /api/business/analytics/{detail_id}/details` | 是 | `business.analytics.execute` |
| `POST /api/business/analytics/{detail_id}/report` | 是 | `business.analytics.execute` + `report.generate` |
| `GET /api/observability/queries*` | 是 | `system.audit.read` |
| `GET /api/observability/audit` | 是 | `system.audit.read` |
| `GET /api/observability/router-report` | 是 | `system.audit.read` |
| `GET /api/observability/spans/{request_id}` | 是 | `system.audit.read` |
| `GET /api/observability/evidence/{request_id}` | 是 | `system.audit.read` |
| `GET /api/observability/bad-candidates` | 是 | `system.audit.read` |
| `GET /api/observability/badcases` | 是 | `system.badcase.read` |
| Bad Case 捕获、修改、拒绝、提升 | 是 | `system.badcase.manage` |

`GET /health` 和 `GET /healthz` 保持公开，但只返回 `status` 与 `version`；
`GET /readyz` 只额外返回最小依赖检查，不返回环境名、Feature Flag 或敏感配置。

## 3. 服务边界

业务分析 HTTP 入口把完整 `AuthorizationContext` 传入 `BusinessService`。服务只从该上下文
投影遗留数据策略，不接受前端角色字符串，也不在身份缺失时补成 `system`。

分析明细句柄额外绑定：

- `actor_id`
- `authorization_revision`

不同账号不能读取同一明细句柄；权限发生变化后，旧句柄也不能继续读取或生成报告。
分析追问缓存同时绑定 `actor_id + session_id + role + source_version`，避免同角色账号通过相同
`session_id` 复用彼此的上一轮分析计划。

`BusinessService` 中保留的显式 `role=` 参数只服务于非 HTTP 的旧内部调用和测试，调用方必须
明确传值；它没有默认值，不能成为 API 认证替代品。

## 4. request_id 与历史观测数据

当前 QueryLog、Span 和 Evidence 的历史持久化记录尚未统一保存
`actor_id/workspace_id/session_id/tenant_id/authorization_revision`。因此系统不能可靠证明某条历史
记录属于哪个普通用户。

本次 P0 采用 fail-closed 策略：现有全局观测详情全部要求 `system.audit.read`，不向普通用户开放
“猜 request_id 读取本人 Trace”的路径。未来若增加“我的请求”接口，必须先升级观测合同和存储，
写入上述所有者字段，再使用独立的本人查询端点；缺少所有者字段的历史记录默认拒绝。

## 5. 能力与迁移

代码 Catalog 新增：

- `business.analytics.execute`
- `system.badcase.read`

既有的 `system.audit.read` 与 `system.badcase.manage` 继续使用。Alembic
`20260831_0035` 为内置角色补齐显式绑定：管理员获得两项新增能力，分析员获得
`business.analytics.execute`。迁移同时递增 `authorization_revision`，使旧授权上下文失效。

部署步骤：

```powershell
cd apps/api
alembic upgrade head
```

随后重启 API。该安全边界没有 Feature Flag，也不能通过关闭功能开关绕过。代码回滚前必须先评估
是否执行 `alembic downgrade 20260828_0034`；降级只移除由 0035 自己创建的绑定，保留管理员手工创建的同名绑定。

## 6. 回归门禁

至少覆盖：匿名、伪造/过期会话、非 ACTIVE 账号、缺少能力、合法能力、报告双能力、撤权后旧上下文、
跨 actor 明细读取与追问上下文、旧 authorization revision、部署 API Key 单独访问，以及公开健康
接口的最小响应。
