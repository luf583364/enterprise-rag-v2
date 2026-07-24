# QR-09 PendingRouteState 整改设计

**状态：** Owner 已于 2026-07-22 要求处理 QR-09；本设计只收口 Query Routing 的受控澄清，不进入 QR-10 Shadow。

## 1. 问题

现有实现具备 actor/session 绑定、TTL、两轮上限和 token 哈希，但仍有四个端到端缺口：

1. `resume_token` 只存在于内部 `RoutePlan`，没有通过 SSE/JSON 返回给客户端，也没有在下一次 `ChatRequest` 中回传校验。
2. `advance()` 覆盖同一 Pending 行，旧 revision 的安全快照无法复核。
3. 多轮 `caused_by_trace_id` 始终指向最初请求，而不是紧邻的上一轮请求。
4. SQLite 使用“先查再插入”，并发请求可能生成多个 open state；QR09-01～12 也缺少完整自动化 Gate。

## 2. 方案比较

### 方案 A：继续按 actor/session 自动续接

改动最少，但 `resume_token` 仍是无效合同字段，刷新或并发请求时无法证明用户正在回答哪一条澄清。拒绝采用。

### 方案 B：给 0016 表增加复合 revision 主键和 partial unique index

数据库约束最强，但会与 2026-07-22 已在工作区中的 `0017` 迁移形成不必要耦合，并扩大 QR-09 补丁范围。

### 方案 C：新 state id 追加快照 + SQLite 串行 head 写入（采用）

每次澄清创建新的 `pending_state_id`，旧行仅把生命周期列从 `open` 更新为 `resumed/closed/expired`，不改旧 `state_json/state_hash`。`create/supersede` 在 `BEGIN IMMEDIATE` 事务内检查并写入，确保仓库唯一写入口不会并发产生两个 open head。该方案不改表结构，不碰 0017，且满足不可变审计和回滚边界。

## 3. 合同与数据流

1. 首次 `clarify` 产生 `ClarificationRequest`。
2. Route SSE/非流式响应只返回安全问题以及一次性的 `pending_route_state_id`、`resume_token`、attempt、TTL。
3. 前端按 session 暂存该凭据；下一次消息通过 `ChatRequest.clarification_resume` 原样回传。
4. 服务端先用可信 QueryEnvelope 的 actor/session 定位边界，再对 token hash 做常量时间比较。
5. 缺失、过期、跨 actor/session、篡改或错误 state id 统一 fail closed；没有凭据时不得自动续接。
6. 验证通过后重新运行 Goal/ScopeGrant，创建新的 RoutePlan revision 和新的 Pending snapshot。旧 GrantRef 只保留 lineage，不作为授权。
7. 下一轮 Pending 保存本次 request/trace；后续 `caused_by_trace_id` 指向紧邻的上一轮 trace。

普通 Trace、日志、Replay 和持久消息均不得写入明文 resume token。前端刷新后 token 丢失是安全降级：旧 Pending 不会被错误恢复，用户需重新发起完整问题。

## 4. 失败与回滚

- `FF_V2_PENDING_ROUTE_STATE=false` 时不创建、不读取 Pending；`FF_V2_ROUTE_PLAN_V1=false` 继续恢复旧 Router 主路径。
- Shadow 模式中的 Pending/RoutePlan 错误不得改变旧回答。
- 主路径中的 continuation 校验失败返回受控 reject，工具调用数必须为零。
- 网络失败发生在收到 RouteEvent 之前时，前端保留原 token 以支持同请求重试；收到无 clarification 的 RouteEvent 后清除旧 token。

## 5. 验收

- QR09-01～12 全部有自动化证据。
- SSE 与 JSON 两种响应都能完成 token 往返。
- 三轮链路依次为 `trace-1 -> trace-2 -> trace-3`，旧 RoutePlan/Pending hash 不变。
- 同一 actor/session 的并发 create/supersede 最多保留一个 open head。
- 0016 upgrade/downgrade 自动化通过；不新增或修改 0017。
- 前端专项 Vitest、后端 QR09 专项测试和相关合同测试全绿。
