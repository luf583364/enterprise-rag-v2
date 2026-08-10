# 授权资源路由 Primary 验证交接

## 当前状态

- 开关：`FF_V2_AUTHORIZED_RESOURCE_ROUTING`
- 根 `.env`：`true`（本地 Primary）
- 安全默认：`.env.example` 与 `application.example.yaml` 均为 `false`
- 生效位置：Query Routing 已产生 knowledge Goal 和 request-scoped ScopeGrant 后、
  RAG 检索前
- 前端默认：自动选择授权资源；高级选项为指定业务范围、全部授权资源

Owner 于 2026-07-30 明确决定本地版本不经过 Shadow，直接进入 Primary。生产环境仍须由
Owner 根据回归门禁决定是否启用。

## 前置条件

以下开关必须同时开启，否则 API 启动时 fail closed：

- `FF_V2_QUERY_ENVELOPE_V1`
- `FF_V2_GOAL_ROUTING_V1`
- `FF_V2_ROUTE_PLAN_V1`
- `FF_V2_AUTHORIZED_SCOPE_GRANT`
- `FF_V2_DYNAMIC_KB_SCOPE_CATALOG`

还需要 active release、可用知识库索引、可信身份和 actor-owned 会话。普通角色的动态目录
只包含共享 KB 与本人所有的 KB；管理员可治理全部 KB。

## 建议人工验证

1. 使用普通用户在“智能对话”保持“自动选择”，询问名称中带明确业务词的问题。
2. 打开回答的“处理过程”，确认显示候选数、选中资源名称、实际搜索和命中状态。
3. 切换“指定业务范围”，多选两个范围；提出只属于其中一个范围的问题，确认没有搜索范围外资源。
4. 切换“全部授权资源”，确认搜索数量不超过 10，且页面不展示资源内部 ID。
5. 使用另一个普通用户创建私有 KB，确认当前用户列表、Trace 和引用都看不到该 KB。
6. 模拟一个 KB 检索失败，确认其余 KB 仍可回答且 Trace 标记失败；全部失败时应安全终止。

## 回滚

1. 把根 `.env` 的 `FF_V2_AUTHORIZED_RESOURCE_ROUTING` 设为 `false`。
2. 重启 API。
3. 旧单 KB 适配器、既有 SSE 顺序和引用合同恢复生效；无需删除索引或迁移数据库。

关闭开关不会绕过 RBAC、ScopeGrant、来源绑定或证据校验，也不会删除已经存在的知识库。

## 自动化门禁

完成交接前应至少运行：

- 资源选择、合同、ScopeGrant、ChatService、Evidence merge 与 SSE pytest
- 前端业务编排、Dialogue store、资源范围组件与 SSE parser Vitest
- 全量 backend pytest、全量 frontend Vitest、frontend build
- `git diff --check`
