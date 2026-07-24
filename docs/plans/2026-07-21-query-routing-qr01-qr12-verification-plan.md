# Query Routing QR-01～QR-12 Verification Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to execute this verification plan task-by-task and attach evidence for every failed or skipped case.

**Goal:** 在不连接客户数据库的前提下，完整验证 QR-01～QR-12 对合同、会话、短期记忆、Trace、Replay、QueryEnvelope、Goal/ScopeGrant、PendingRouteState、RoutePlan Shadow、主路径切换、配置开关和回滚能力的全部改动。

**Architecture:** 验证分为四层：纯合同/单元测试、临时 SQLite 集成测试、前后端兼容回归、隔离 Smoke 与 Owner Gate。所有自动测试使用 fake、内存存储或仓库 `.tmp` 下的临时 SQLite；真实客户连接器始终禁止。每个运行能力同时验证 enabled、disabled、故障和回滚，且所有阶段必须保留同一 `request_id/trace_id` 和安全数据投影。

**Tech Stack:** Python 3.11、pytest、FastAPI TestClient、Pydantic v2、SQLAlchemy/Alembic、SQLite、Vue 3、TypeScript、Vitest、Vite、PowerShell、JSONL comparison report。

---

## 1. 测试结论规则

本计划中的结果只有四种：

- `PASS`：实际执行且结果符合预期，证据已保存。
- `FAIL`：实际结果不符合预期；禁止进入下一 Gate。
- `BLOCKED`：缺少 active release、Shadow 样本或 owner 业务口径，不能用 `PASS` 代替。
- `N/A`：仅当 owner 书面确认本客户不适用，并记录原因时使用。

以下任一项发生，立即停止试点验证：

1. 测试进程尝试连接客户 Oracle/MySQL/生产向量库。
2. 普通日志或 comparison 中出现 query/history/SQL/DSN/token/password/customer row。
3. `clarify/reject` 触发 RAG、DB、经营分析或报表工具。
4. 越权请求返回资源是否存在、真实字段名或策略内部细节。
5. 关闭主开关后旧 RAG、citation、SSE 或日志链路不可用。
6. migration downgrade 丢失已有会话、消息、Replay 或其他旧表数据。

## 2. 测试环境与数据边界

### 2.1 允许使用

- `apps/api/app/tests/` 中的 fake/stub。
- `tests/evaluation/` 冻结样本。
- `.tmp/` 下每次新建的 SQLite 数据库。
- `sales_smoke`、`kb_default` 等明确的 Smoke 注册项。
- 脱敏的虚构订单号 `RD12345678`、虚构 actor/session/source/entity。

### 2.2 禁止使用

- 客户生产数据库、真实 DSN、真实业务账号。
- `application.local.yaml` 中任何真实网络数据源。
- 真实客户订单号、客户行数据或未经批准的文档。
- 把 Replay 解密结果复制到普通日志、报告或聊天截图。

### 2.3 当前安全基线

仓库根 `.env` 是本机全功能验证意图，不是生产准入证明。当前应确认：

| 配置 | 本地期望 | `.env.example` | 依赖/关闭效果 |
|---|---:|---:|---|
| `FF_V2_SHARED_CONTEXT_TOOL` | `true` | `false` | 顶层单次 ContextPacket；关闭回旧上下文路径 |
| `FF_V2_CONVERSATION_MEMORY_ACTIONS` | `true` | `false` | 复用 RAGFlow 风格记忆动作；关闭不破坏旧 RAG |
| `FF_V2_SERVER_SESSION_MEMORY` | `true` | `false` | 需要认证与 SQLite；关闭恢复旧会话镜像 |
| `SERVER_SESSION_MEMORY_MODE` | `shadow` | `shadow` | 主切换试验时可临时改 `primary`，验证后改回 |
| `SESSION_MEMORY_MAX_TURNS` | `40` | `40` | 仅服务端记忆开启时生效 |
| `SESSION_MEMORY_MAX_TOKENS` | `4000` | `4000` | 仅服务端记忆开启时生效 |
| `SESSION_MEMORY_TURN_LEASE_SECONDS` | `300` | `300` | 崩溃轮次租约回收 |
| `FF_V2_OBSERVABILITY` | `true` | `false` | Trace/Shadow 的观测前提 |
| `FF_V2_TRACE_LINEAGE` | `true` | `false` | 增加安全父子 lineage；关闭保留旧 Span |
| `FF_V2_RESTRICTED_REPLAY` | `true` | `false` | 需要 SQLite 和 32 字节 AES key；关闭停止新快照 |
| `REPLAY_RETENTION_DAYS` | `7` | `7` | Replay 保留期 |
| `FF_V2_QUERY_ENVELOPE_V1` | `true` | `false` | 需要认证、owned session、active release、版本注册项 |
| `FF_V2_GOAL_ROUTING_V1` | `true` | `false` | 运行语义 Goal 候选；关闭旧 Router 不受影响 |
| `FF_V2_AUTHORIZED_SCOPE_GRANT` | `true` | `false` | Goal 的请求级授权交集；不得绕过数据策略 |
| `FF_V2_PENDING_ROUTE_STATE` | `true` | `false` | 需要 SQLite、Envelope、Goal、Grant |
| `PENDING_ROUTE_MAX_ATTEMPTS` | `2` | `2` | 最多两次澄清 |
| `PENDING_ROUTE_TTL_SECONDS` | `600` | `600` | Pending 默认 10 分钟过期 |
| `FF_V2_ROUTE_PLAN_SHADOW` | `true` | `false` | 仅比较，不控制回答；依赖 Observability |
| `FF_V2_ROUTE_PLAN_V1` | `true` | `false` | 主路径开关；关闭立即恢复旧 Router 权威 |
| `PERSISTENCE_BACKEND` | `sqlite` | `memory` | QR-02/03/05/09 本地持久化前提 |

额外安全要求：

- 根 `.env` 中必须存在有效 `REPLAY_ENCRYPTION_KEY`，但不得打印、截图或提交。
- `.env.example` 绝不能包含 Replay key、API key、DB 密码或客户连接值。
- 每个开关和非布尔参数上一行必须有中文用途/依赖/数据边界/关闭回滚注释。
- 两份 YAML 只是审计镜像，单独修改 YAML 不得启用运行能力。
- 每次修改根 `.env` 后都要重启 API；测试结束恢复上表基线。

## 3. 推荐执行顺序

所有命令从仓库根 `E:\TraeWorkStation\enterprise-rag-v2` 运行。

### 3.1 配置与试点门禁

```powershell
& .\apps\api\.venv\Scripts\python.exe scripts\smoke\query_routing_pilot_gate.py
```

预期：配置项全部 `PASS`。如果尚无 Shadow comparison，整体为 `INCOMPLETE`、退出码 `2`；这是正确阻断，不是脚本错误。

### 3.2 QR 定向自动测试

```powershell
& .\apps\api\.venv\Scripts\python.exe -m pytest `
  apps/api/app/tests/test_query_envelope_contract.py `
  apps/api/app/tests/test_route_plan_contract.py `
  apps/api/app/tests/test_owned_session_message_store.py `
  apps/api/app/tests/test_session_memory_config.py `
  apps/api/app/tests/test_server_memory_shadow.py `
  apps/api/app/tests/test_server_memory_primary.py `
  apps/api/app/tests/test_chat_memory_compatibility.py `
  apps/api/app/tests/test_trace_lineage_v1.py `
  apps/api/app/tests/test_trace_data_safety.py `
  apps/api/app/tests/test_restricted_replay_config.py `
  apps/api/app/tests/test_restricted_replay_store.py `
  apps/api/app/tests/test_restricted_replay_runtime.py `
  apps/api/app/tests/test_replay_access_audit.py `
  apps/api/app/tests/test_replay_access_service.py `
  apps/api/app/tests/test_runtime_snapshot_provider.py `
  apps/api/app/tests/test_query_envelope_service.py `
  apps/api/app/tests/test_chat_ingress_compatibility.py `
  apps/api/app/tests/test_goal_registry.py `
  apps/api/app/tests/test_route_plan_validator.py `
  apps/api/app/tests/test_goal_routing_service.py `
  apps/api/app/tests/test_authorized_scope_grant.py `
  apps/api/app/tests/test_route_model_failure_policy.py `
  apps/api/app/tests/test_pending_route_state_v1.py `
  apps/api/app/tests/test_route_clarification_resume.py `
  apps/api/app/tests/test_route_plan_shadow.py `
  apps/api/app/tests/test_route_plan_cutover.py `
  apps/api/app/tests/test_route_plan_rollback.py `
  tests/evaluation/test_route_plan_frozen_eval.py `
  tests/evaluation/test_query_routing_pilot_gate.py `
  -q --basetemp=.tmp/pytest-qr01-qr12-targeted
```

预期：全部 PASS；不能出现连接网络数据库的日志。

### 3.3 Alembic 隔离往返

只允许使用 `.tmp/qr01_qr12_migration.db`：

```powershell
& .\apps\api\.venv\Scripts\python.exe -c "from pathlib import Path; from alembic.config import Config; from alembic import command; p=(Path.cwd()/'.tmp'/'qr01_qr12_migration.db').resolve(); p.parent.mkdir(parents=True,exist_ok=True); cfg=Config('apps/api/alembic.ini'); cfg.set_main_option('script_location','apps/api/alembic'); cfg.set_main_option('sqlalchemy.url',f'sqlite:///{p.as_posix()}'); command.upgrade(cfg,'head'); command.downgrade(cfg,'20260717_0012'); command.upgrade(cfg,'head'); print('MIGRATION_ROUNDTRIP_OK')"
```

预期：最终 head 为 `20260721_0016`；0013 会话、0014 记忆、0015 Replay、0016 Pending 按顺序往返；旧行保留测试通过。

### 3.4 全量回归

```powershell
& .\apps\api\.venv\Scripts\python.exe -m pytest -q --basetemp=.tmp/pytest-qr01-qr12-full
npm --prefix apps/web test
npm --prefix apps/web run build
```

2026-07-21 基线：Backend `1000 passed, 39 skipped`；Frontend `125 passed`；production build PASS。以后测试数可增加，但不得减少已覆盖能力。

---

## 4. QR-01 合同与哈希用例

| ID | 级别 | 操作/输入 | 预期结果 | 自动证据 | 结果 |
|---|---|---|---|---|---|
| QR01-01 | P0 | 构造 QueryEnvelope/RoutePlan 后尝试修改字段 | Pydantic frozen，修改被拒 | `test_query_envelope_contract.py`、`test_route_plan_contract.py` | □ |
| QR01-02 | P0 | 给合同增加未知字段 `tool/sql/connector/runtime_version` | `extra='forbid'`，校验失败 | 同上 | □ |
| QR01-03 | P0 | `request_id != trace_id` | 合同拒绝 | `test_query_envelope_contract.py` | □ |
| QR01-04 | P0 | `proceed` 无 Goal 或无 GrantRef | 合同拒绝 | `test_route_plan_contract.py` | □ |
| QR01-05 | P0 | `proceed` 同时携带 clarification/rejection | 合同拒绝 | `test_route_plan_contract.py` | □ |
| QR01-06 | P0 | `clarify` 缺 clarification 或缺 missing requirements | 合同拒绝 | `test_route_plan_contract.py` | □ |
| QR01-07 | P0 | `reject` 缺 rejection 或同时携带 clarification | 合同拒绝 | `test_route_plan_contract.py` | □ |
| QR01-08 | P0 | Goal 依赖未知 Goal、自环或多 Goal 成环 | 合同/validator 拒绝 | `test_route_plan_contract.py` | □ |
| QR01-09 | P1 | 相同 DTO 序列化往返 | canonical hash 完全一致 | 两个 contract 测试 | □ |
| QR01-10 | P1 | 改列表顺序、revision 或授权范围 | hash 必须改变 | 两个 contract 测试 | □ |
| QR01-11 | P0 | 检查 domain 合同 import | 不依赖 chat service、LLM、DB、工具实现 | 代码审查 `domain/query_routing/` | □ |

## 5. QR-02 会话归属、修订和幂等用例

| ID | 级别 | 操作/输入 | 预期结果 | 自动证据 | 结果 |
|---|---|---|---|---|---|
| QR02-01 | P0 | 空 SQLite upgrade 到 head | owned session/message 列、唯一索引、0016 head 均存在 | `test_persistence_sqlite.py` | □ |
| QR02-02 | P0 | 从 0012 升级、降回 0012、再升级 | 旧 session/message 内容不丢 | `test_owned_session_message_store.py` | □ |
| QR02-03 | P0 | actor A 读取 actor B 会话 | 返回统一 not found，不泄露存在性 | `test_owned_session_message_store.py` | □ |
| QR02-04 | P0 | actor A 改名/删除/追加 actor B 会话 | 全部 fail closed | 同上 | □ |
| QR02-05 | P0 | 同一 idempotency key 重试 user message | 只存一条，revision 只增加一次 | 同上 | □ |
| QR02-06 | P0 | expected revision 落后 | typed revision conflict，不覆盖消息 | 同上 | □ |
| QR02-07 | P1 | 两个并发 append 使用同 revision | 仅一个成功，另一个冲突 | 同上 | □ |
| QR02-08 | P1 | `FF_V2_SERVER_SESSION_MEMORY=false` | 旧 `/api/sessions` 兼容行为恢复 | 同上 disabled-path 测试 | □ |
| QR02-09 | P1 | flag on 但无可信 IdentityPrincipal | 请求拒绝，不回退匿名 actor | API/owned store 测试 | □ |
| QR02-10 | P1 | 审计四份配置 | 字段名完全同步；本地开、模板关、中文注释 | `test_session_memory_config.py` | □ |

## 6. QR-03 单次短期记忆与前端迁移用例

| ID | 级别 | 操作/输入 | 预期结果 | 自动证据 | 结果 |
|---|---|---|---|---|---|
| QR03-01 | P0 | Shadow 使用相同历史构建新旧 packet | typed `match`，回答仍用旧来源 | `test_server_memory_shadow.py` | □ |
| QR03-02 | P1 | Shadow 内容/裁剪不同 | typed mismatch + 安全 reason，不写原始 history | 同上 | □ |
| QR03-03 | P0 | Primary 收到用户消息 | user 先单写；ContextPacket 只选择之前轮次 | `test_server_memory_primary.py` | □ |
| QR03-04 | P0 | Primary 正常完成回答 | assistant 以同一 request lineage 写入 | 同上 | □ |
| QR03-05 | P0 | 生成异常/客户端中断 | user 状态明确失败或中断；不伪造 assistant 完成消息 | 同上 | □ |
| QR03-06 | P0 | 相同 correlation id 重试 | 不重复 user message | 同上 | □ |
| QR03-07 | P0 | 同 session 并发请求 | SSE 前返回 revision conflict | 同上 | □ |
| QR03-08 | P0 | 顶层 ContextPacket 进入 RAG | RAG 只消费 packet，不第二次读会话记忆 | `test_chat_memory_compatibility.py`、RAG adapter 测试 | □ |
| QR03-09 | P1 | 前端 Shadow 模式发送请求 | 保留兼容 `history[]` 和 correlation id | `chat.server-memory.test.ts` | □ |
| QR03-10 | P0 | 前端 Primary 模式发送请求 | 不再主动发送 `history[]`；能力由服务端 session capability 决定 | 同上 | □ |
| QR03-11 | P0 | 关闭 server memory/shared context/memory actions | 原 RAG memory、日志、SSE 可用 | compatibility + chat tests | □ |
| QR03-12 | P1 | 人工把 mode 临时改 `primary` 后重启，在 Smoke 连续问“东丽销售额”“那2020年呢”“你确定吗” | 三轮不串 session；只读一次顶层记忆；验证后恢复 `shadow` | Trace + session message revision | □ |

## 7. QR-04 Trace lineage 与普通日志数据安全用例

| ID | 级别 | 操作/输入 | 预期结果 | 自动证据 | 结果 |
|---|---|---|---|---|---|
| QR04-01 | P0 | 一次正常请求 | 所有真实阶段共享 request/trace；span id 唯一且父子有序 | `test_trace_lineage_v1.py` | □ |
| QR04-02 | P0 | 失败发生在中间阶段 | 写 `STAGE_FAILED/error`，不伪造后续成功阶段 | 同上 | □ |
| QR04-03 | P0 | 写 LineageProjection | attributes 只能是 schema/version/hash/ref/count/reason/status/duration | `test_trace_data_safety.py` | □ |
| QR04-04 | P0 | 尝试写 raw query/history/token/cookie/password/DSN/SQL/customer row | 模型或 SpanRecord 第二层校验拒绝 | 同上 | □ |
| QR04-05 | P1 | 正常 RAG、业务、记忆请求 | 只记录实际执行阶段；同一对象不重复记 `route.plan.created` | lineage/chat 测试 | □ |
| QR04-06 | P1 | `FF_V2_TRACE_LINEAGE=false` | 旧 Span/日志仍写，SSE 与回答不变 | `test_trace_lineage_v1.py` disabled case | □ |
| QR04-07 | P0 | 扫描普通 JSONL | 禁止词和值均为零；不得仅删字段名但保留值 | `test_trace_data_safety.py` + 人工扫描报告 | □ |

正常主链可出现但不强求每次都出现的阶段：`request.received → identity.resolved → session.validated → runtime.snapshot.bound → query.envelope.created → context.packet.created → understanding.candidate.created → slots.resolved → scope.authorized → route.plan.created → route.shadow.compared → replay.snapshot.created → legacy.execution.adapted`。未执行阶段不得伪造。

## 8. QR-05 Restricted Replay 用例

| ID | 级别 | 操作/输入 | 预期结果 | 自动证据 | 结果 |
|---|---|---|---|---|---|
| QR05-01 | P0 | 保存包含测试 query/history 的快照 | SQLite 中只能搜索到密文/安全元数据，找不到明文 | `test_restricted_replay_store.py` | □ |
| QR05-02 | P0 | 修改 ciphertext/nonce/AAD/hash | 解密拒绝并审计 | 同上 | □ |
| QR05-03 | P0 | 使用错误 key 或删除 key | fail closed，不明文 fallback | 同上、`test_restricted_replay_runtime.py` | □ |
| QR05-04 | P1 | 快照超过 retention | 不再返回明文；清理状态可审计 | store 测试 | □ |
| QR05-05 | P0 | 普通用户请求读取 Replay | 无 read capability，拒绝 | `test_replay_access_service.py` | □ |
| QR05-06 | P0 | 管理能力读取但字段策略只允许 query | 只解密 query 投影，不顺带返回 history/candidate/envelope | access/projection 测试 | □ |
| QR05-07 | P0 | 读取成功、拒绝、过期、篡改 | 每次都有 audit | `test_replay_access_audit.py` | □ |
| QR05-08 | P0 | audit writer 故障 | 不返回已解密内容 | `test_replay_access_service.py` | □ |
| QR05-09 | P1 | `FF_V2_RESTRICTED_REPLAY=false` | 不写新快照；聊天、Trace、引用不受影响 | runtime disabled 测试 | □ |
| QR05-10 | P0 | 配置审查 | key 只在根 `.env`/密钥服务；模板无 key；YAML 只有 `key_source` | `test_restricted_replay_config.py` | □ |

## 9. QR-06 QueryEnvelope 与旧入口兼容用例

| ID | 级别 | 操作/输入 | 预期结果 | 自动证据 | 结果 |
|---|---|---|---|---|---|
| QR06-01 | P0 | 客户请求额外提交 actor/role/trace/runtime/source binding/SQL | 外部 schema 422/校验拒绝 | `test_chat_ingress_compatibility.py` | □ |
| QR06-02 | P0 | 超长 query、超量 KB/document/attachment refs | 有界校验拒绝 | `test_query_envelope_service.py` | □ |
| QR06-03 | P0 | flag on、无服务端 principal | 不进入可信入口 | query envelope/API 测试 | □ |
| QR06-04 | P1 | API key 兼容身份 | 映射为固定服务端 principal，客户端不能覆盖 | query envelope 测试 | □ |
| QR06-05 | P0 | actor 使用不归属自己的 session | 统一拒绝，不泄露 session 是否存在 | service 测试 | □ |
| QR06-06 | P0 | session revision 不匹配 | 进入聊天前 typed conflict | service/API 测试 | □ |
| QR06-07 | P0 | active release/config/capability/business/data/source 任一版本缺失 | RuntimeSnapshot fail closed | `test_runtime_snapshot_provider.py` | □ |
| QR06-08 | P1 | 正常构建 | request==trace；root span、身份、session revision、六类版本由服务端冻结 | `test_query_envelope_service.py` | □ |
| QR06-09 | P0 | 请求指定 resource refs | 只进入 RequestedResources，不形成 Grant、不访问数据源 | service 测试 | □ |
| QR06-10 | P0 | LegacyChatIngressAdapter 遇到无法无损表达的多个 KB/文档/附件 | typed failure，不静默丢字段 | `test_legacy_chat_ingress_adapter.py` | □ |
| QR06-11 | P0 | flag off/on 对同一 fake 输入 | 旧 route、answer、citation、SSE 关键字段一致 | `test_chat_ingress_compatibility.py` | □ |
| QR06-12 | P1 | Trace/Replay 检查 | 普通 Trace 仅 envelope hash/ref；完整 Envelope 只进入显式授权密文投影 | trace/replay 测试 | □ |

## 10. QR-07 Goal Registry 与 RoutePlan Validator 用例

| ID | 级别 | 操作/输入 | 预期结果 | 自动证据 | 结果 |
|---|---|---|---|---|---|
| QR07-01 | P0 | 加载当前 registry | version/hash 稳定，恰好注册当前 7 类真实 Goal | `test_goal_registry.py` | □ |
| QR07-02 | P0 | 重复 goal type、未知字段、非法 evidence kind | registry 拒绝启动 | 同上 | □ |
| QR07-03 | P0 | Goal domain 与 registry 不一致 | validator 拒绝 | `test_route_plan_validator.py` | □ |
| QR07-04 | P0 | required evidence 缺失或使用未允许 evidence | validator 拒绝 | 同上 | □ |
| QR07-05 | P0 | blocking slot 未解析却 proceed | validator 拒绝 | 同上 | □ |
| QR07-06 | P0 | slot 使用自由文本而非 `slot:type:ref` | validator 拒绝 | 同上 | □ |
| QR07-07 | P0 | ordinal 不连续、依赖未知/成环/跨 revision | validator 拒绝 | 同上 | □ |
| QR07-08 | P0 | 序列化 RoutePlan 扫描 tool/sql/table/connector/top-k/model 参数 | 全部不存在 | validator/contract 测试 | □ |
| QR07-09 | P0 | proceed/clarify/reject 全量不变量 | 三种 disposition 互斥且完整 | validator 测试 | □ |
| QR07-10 | Owner | 审查 7 类 Goal 名称、证据要求、阻塞槽位 | 与当前产品真实能力一致；任何语义修改需重新签字 | `goal_registry.example.yaml` 审查记录 | □ |

## 11. QR-08 语义理解、确定性解析与 ScopeGrant 用例

| ID | 级别 | 操作/输入 | 预期结果 | 自动证据 | 结果 |
|---|---|---|---|---|---|
| QR08-01 | P0 | “别只给数字，麻烦把二零二零年的销售情况理一理，再整理成报告” | 两个 Goal：分析→报告，依赖正确 | `test_goal_routing_service.py` | □ |
| QR08-02 | P0 | 上文已有主体，本轮“那2020年呢” | 只消费顶层 effective query；模型只调用一次，不第二次读记忆 | 同上 | □ |
| QR08-03 | P0 | query 含 `RD12345678`，模型给冲突业务标识 | 确定性订单槽覆盖模型候选，写 safe reason | resolver/policy 测试 | □ |
| QR08-04 | P0 | query 时间与模型时间冲突 | query/确定性解析优先 | understanding resolver 测试 | □ |
| QR08-05 | P0 | LLM timeout/坏 JSON/低置信，query 为普通知识问题 | clarify，不借旧 Router 猜 proceed | `test_route_model_failure_policy.py` | □ |
| QR08-06 | P0 | LLM timeout，但 query 有完整订单号 | 允许高置信确定性 order Goal proceed | `test_goal_routing_service.py` | □ |
| QR08-07 | P0 | role 能力、Goal 能力、enabled source/entity binding | Grant 为交集，任何维度不能扩大 | `test_authorized_scope_grant.py` | □ |
| QR08-08 | P0 | requested KB/document/source 超出角色授权 | 只能缩小；不能因用户请求而授权 | 同上 | □ |
| QR08-09 | P0 | 部分 Goal/字段获准 | `partial` proceed + 安全 limitation；不暴露被拒资源 | 同上 | □ |
| QR08-10 | P0 | 未知角色或全部范围被拒 | `reject/SCOPE_NOT_AVAILABLE`，原因泛化 | goal routing + grant 测试 | □ |
| QR08-11 | P0 | 篡改 Grant 内容 | hash 改变；与 RoutePlanRef 不匹配 | grant 测试 | □ |
| QR08-12 | P0 | retry/replan 增加 source/entity/field 或延长 expiry | `ScopeBroadeningError` | grant 测试 | □ |
| QR08-13 | P0 | ordinary trace | 只含 candidate/slot/grant hash/ref/count/reason，不含候选正文 | `test_goal_routing_service.py`、trace safety | □ |
| QR08-14 | P1 | `GOAL_ROUTING=false` 或 `AUTHORIZED_SCOPE_GRANT=false` | 不调用模型/不签 Grant；旧 RAG/业务路径可用 | config/service disabled 测试 | □ |
| QR08-15 | Owner | 审查 role→capability、source/entity binding、row/field policy refs | Smoke 之外的生产绑定保持 draft/disabled | 人工签字 | □ |

## 12. QR-09 PendingRouteState 与两轮澄清用例

| ID | 级别 | 操作/输入 | 预期结果 | 自动证据 | 结果 |
|---|---|---|---|---|---|
| QR09-01 | P0 | 创建 PendingRouteState | 只存安全引用、attempt、TTL、scope/grant ref；无 query/history | `test_pending_route_state_v1.py` | PASS |
| QR09-02 | P0 | 检查 resume token 存储 | 明文 token 不落盘，只存 SHA-256；常量时间比较 | 同上 | PASS |
| QR09-03 | P0 | actor/session 不匹配或 token 篡改 | 统一 unavailable，不能区分状态是否存在 | 同上 | PASS |
| QR09-04 | P0 | now >= expires_at | 状态 expired/unavailable | 同上 | PASS |
| QR09-05 | P0 | 第一次缺时间→回答“2026年” | 恢复同一 plan id，生成 revision 2 | `test_route_plan_shadow.py`、clarification resume | PASS |
| QR09-06 | P0 | 第二次仍缺关键条件 | revision 3 reject，`CLARIFICATION_ATTEMPTS_EXHAUSTED` | `test_route_plan_shadow.py` | PASS |
| QR09-07 | P0 | Pending 时间问题后输入“公司的差旅制度是什么” | 识别为新问题，关闭旧 Pending | `test_route_clarification_resume.py` | PASS |
| QR09-08 | P0 | continuation 产生新请求 | previous revision/caused_by_trace/pending ref 完整，旧计划 hash 不变 | route plan 测试 | PASS |
| QR09-09 | P0 | continuation 时旧 Grant 已过期或新请求扩大范围 | 必须重新授权；旧 GrantRef 不能作为权限 | Grant + cutover 测试 | PASS |
| QR09-10 | P0 | `clarify` 主链 | RAG/DB/business 工具调用数均为 0；SSE retrieval guard 为 0 hit | `test_route_plan_cutover.py` | PASS |
| QR09-11 | P1 | `FF_V2_PENDING_ROUTE_STATE=false` | 不创建状态，恢复旧澄清行为，不删既有记录 | rollback/config 测试 | PASS |
| QR09-12 | P0 | 0016 migration upgrade/downgrade | pending 表正确新增/删除，0015 Replay 不受损 | migration roundtrip | PASS |

2026-07-22 复核证据：QR-09 核心回归 29 项通过，扩展到 RoutePlan/Chat 相邻契约共 94 项通过；前端全量 138 项通过；Vue TypeScript 生产构建通过。Owner Gate 仍由项目负责人决定。

## 13. QR-10 RoutePlan Shadow 用例

| ID | 级别 | 操作/输入 | 预期结果 | 自动证据 | 结果 |
|---|---|---|---|---|---|
| QR10-01 | P0 | Shadow on、main off | 完整生成 RoutePlan，但执行仍由旧 Router 决定 | `test_route_plan_rollback.py` | PASS |
| QR10-02 | P0 | 新 RoutePlan 服务抛错 | 用户仍得到旧 route/answer；记录 degraded | `test_route_plan_cutover.py` | PASS |
| QR10-03 | P0 | comparison store 抛错 | 不影响旧 answer/citation/SSE；记录失败 lineage | 同上 | PASS |
| QR10-04 | P0 | 正常 comparison | 同 request/trace，记录 legacy label、disposition、Goal、scope、latency/outcome | `test_route_plan_shadow.py` | PASS |
| QR10-05 | P0 | 检查 JSONL | 不含 query/history/candidate payload/SQL/DSN/token/customer row | shadow + pilot gate 测试 | PASS |
| QR10-06 | P0 | 10 类冻结样本 | knowledge/order/hybrid/analysis/report/social/history/clarify/deny/unsupported 全覆盖 | `test_route_plan_frozen_eval.py` | PASS |
| QR10-07 | P1 | 同一冻结集反复运行 | 只按 reason code 聚合；不写 query 特判 | comparison report | PASS |
| QR10-08 | P1 | 收集 Shadow latency | 分别记录 legacy/new latency；不能用总请求时间替代 | JSONL/report | PASS |
| QR10-09 | Owner | 审 mismatch/degraded | 每条可按 trace 回放；系统性缺陷先进入 bad-case/frozen eval | owner 记录 | PENDING |
| QR10-10 | Owner | 连续样本达到 owner 自定阈值 | 才允许 QR-10 Gate PASS；没有样本保持 INCOMPLETE/PENDING | pilot gate report | PENDING |

2026-07-22 复核整改：Shadow-only 澄清改为不落库 Pending provider；Shadow/Execution
共用唯一 Goal 集映射；comparison 门禁改为完整契约校验并聚合稳定 reason code。自动化证据
117 项 RoutePlan/Chat/门禁相邻回归已通过；QR10-09/10 因暂无本地连续真实 comparison
样本，仍等待 owner 审核，不得据此放量。

## 14. QR-11 RoutePlan 主路径与旧执行兼容用例

| ID | 级别 | 操作/输入 | 预期结果 | 自动证据 | 结果 |
|---|---|---|---|---|---|
| QR11-01 | P0 | `knowledge.question_answer` | adapter 映射 `doc` | frozen eval/cutover 测试 | PASS |
| QR11-02 | P0 | `business.order.lookup` | 映射 `db` | frozen eval | PASS |
| QR11-03 | P0 | knowledge + order | 映射 `hybrid`，两 Goal 均保留 | frozen eval | PASS |
| QR11-04 | P0 | descriptive/comparison/report 合法组合 | 映射 `business` | frozen eval | PASS |
| QR11-05 | P0 | social/history | 映射 `chat`，不触发数据工具 | frozen eval | PASS |
| QR11-06 | P0 | unknown Goal 或 social+knowledge 等无法无损复合 | fail closed，不能丢一个 Goal 继续 | frozen eval/adapter 测试 | PASS |
| QR11-07 | P0 | plan 非 proceed、无 Grant、GrantRef 不匹配 | adapter 拒绝 | `test_route_plan_cutover.py` | PASS |
| QR11-08 | P0 | Grant 过期、request/trace/Goal 集不匹配 | adapter 拒绝，不回退旧执行 | 同上 | PASS |
| QR11-09 | P0 | 旧 Router 判断 chat，但有效 RoutePlan 为 knowledge | 最终 route 为 `doc`，旧结果不能覆盖 | cutover 测试 | PASS |
| QR11-10 | P0 | RoutePlan clarify/reject | 工具零调用；返回兼容 SSE start→route→retrieval(0)→answer→citations→done | cutover 测试 | PASS |
| QR11-11 | P0 | 主 RoutePlan 构建失败 | fail closed；不能偷偷回旧 Router 执行未授权请求 | chat/cutover 测试 | PASS |
| QR11-12 | P0 | `FF_V2_ROUTE_PLAN_V1=false` | 旧 Router、RAG memory、answer、citation、SSE、日志恢复 | `test_route_plan_rollback.py` | PASS |
| QR11-13 | P1 | main off、shadow on | 旧执行可用，同时继续安全 comparison | rollback 测试 | PASS |
| QR11-14 | P0 | 完整 Trace | route plan 与 legacy execution adapter 同 trace，各阶段只记一次 | lineage + chat tests | PASS |

**2026-07-22 自动证据：** QR-11 定向 54 项通过；Query Routing、Chat、容器、冻结评测
及 pilot gate 相邻回归 192 项通过。QR-10 comparison 阈值与 QR-12 Owner Gate 仍保持
`PENDING`，不得将本节 PASS 解读为客户流量放行。

## 15. QR-12 客户试点前冻结门用例

| ID | 级别 | 操作/输入 | 预期结果 | 证据 | 结果 |
|---|---|---|---|---|---|
| QR12-01 | P0 | Backend 全量 pytest | 全绿；动态基线 1050 collected | pytest 输出 | PASS（1042 passed/8 skipped） |
| QR12-02 | P0 | Frontend Vitest | 全绿；动态基线 138 pass | Vitest 输出 | PASS |
| QR12-03 | P0 | Vue TypeScript production build | build PASS；chunk warning 单独记录但不冒充失败 | Vite 输出 | PASS（847.81 kB warning） |
| QR12-04 | P0 | 冻结 route plan eval | 10 类用例全绿，数据集无用户/客户 payload | evaluation 输出 | PASS（含 canonical hash） |
| QR12-05 | P0 | 配置同步审计 | FeatureFlags、`.env`、`.env.example`、两 YAML 名称完全一致 | pilot gate | PASS（30/30） |
| QR12-06 | P0 | 配置默认值 | QR typed/template 默认 false；本地验证 true；仅严格布尔 | config tests | PASS |
| QR12-07 | P0 | 中文注释审计 | 所有 QR 开关均有依赖、数据边界、关闭回滚 | config tests + review | PASS |
| QR12-08 | P0 | 普通 Trace/comparison 数据扫描 | 禁止敏感载荷为零 | safety/pilot report | PARTIAL（合同测试通过，运行样本待采） |
| QR12-09 | P0 | Replay 数据扫描与读取 | 磁盘无明文；读授权/审计完整 | replay tests | PASS（隔离临时库） |
| QR12-10 | P1 | 性能采样 | 分别记录 memory、semantic LLM、resolver、ScopeGrant、RoutePlan 的 p50/p95 | 性能报告 | PENDING（不得用 fake 冒充） |
| QR12-11 | P1 | LLM timeout/坏 JSON | 确定性订单可继续，其余 clarify | 故障报告 | PASS（自动故障测试） |
| QR12-12 | P1 | Replay 不可用 | 不泄明文；按策略 fail closed/关闭后回答仍可用 | 故障报告 | PASS（自动故障测试） |
| QR12-13 | P0 | session revision conflict | 工具前冲突，可按 trace 定位 | 故障报告 | PASS（自动故障测试） |
| QR12-14 | P0 | registry/release/data profile/source binding 缺失 | 工具前 fail closed | 故障报告 | PASS（含启动前依赖矩阵） |
| QR12-15 | P0 | scope deny | 不调用工具、不泄露隐藏资源 | 故障报告 | PASS（自动故障测试） |
| QR12-16 | P0 | comparison store 不可写 | Shadow degraded，回答不变 | 故障报告 | PASS（自动故障测试） |
| QR12-17 | P0 | 反向逐级回滚 | 每一步旧 RAG/citation/SSE/log 仍通过 | 回滚记录 | PARTIAL（自动回滚通过，逐步重启待演练） |
| QR12-18 | Owner | 审 Goal/能力/数据绑定/policy/partial/report | 全部签字前 pilot 保持 PENDING | Owner Gate 表 | PENDING |
| QR12-19 | P0 | 运行 pilot gate 无 comparison/最小样本量 | 必须 `INCOMPLETE`/exit 2，不能误报 PASS | gate JSON/MD | PASS |
| QR12-20 | P0 | 检查网络与数据库审计 | `customer_database_accessed=false`，无客户连接日志 | gate + 环境审计 | PARTIAL（离线门禁为 false，环境审计待签） |

### 15.1 性能记录模板

真实 LLM 与 fake 必须分开，不得用 fake 耗时冒充真实模型性能：

| 阶段 | 样本数 | p50 ms | p95 ms | timeout/degraded 数 | profile/release | Owner 阈值 | 结论 |
|---|---:|---:|---:|---:|---|---:|---|
| 顶层单次记忆选择 |  |  |  |  |  |  |  |
| Semantic Understanding LLM |  |  |  |  |  |  |  |
| Deterministic Resolver |  |  |  |  |  |  |  |
| AuthorizedScopeGrant |  |  |  |  |  |  |  |
| RoutePlan build + validate |  |  |  |  |  |  |  |
| Shadow comparison append |  |  |  |  |  |  |  |

## 16. 功能开关组合测试

每组修改根 `.env` 后重启 API。只能在隔离 Smoke profile 操作，验证后恢复 §2.3 基线。

| 组合 | 关键设置 | 必验结果 | 结果 |
|---|---|---|---|
| CFG-00 全回滚 | RoutePlan/Pending/Goal/Grant/Envelope/ServerMemory 均 false | 旧 Router、客户端 history、RAG、citation、SSE、日志可用 | □ |
| CFG-01 会话底座 | ServerMemory=true，mode=shadow，其余新路由 false | 只影子比较记忆，不改变回答 | □ |
| CFG-02 记忆主切换 | ServerMemory=true，mode=primary | 服务端唯一 writer；前端不发 history；可回 shadow | □ |
| CFG-03 Trace | Observability=true，TraceLineage=true | 增加安全 lineage；关闭后旧 Span 可用 | □ |
| CFG-04 Replay | Replay=true + SQLite + key | 加密写/审计读；关闭不影响回答 | □ |
| CFG-05 Envelope | Envelope=true，后续路由 false | 可信入口运行，旧 route/answer 不变 | □ |
| CFG-06 Goal/Grant | Envelope+Goal+Grant=true，RoutePlan main/shadow=false | 新语义边界不控制执行 | □ |
| CFG-07 Pending | 再开 Pending=true | 最多两轮、actor/session 隔离 | □ |
| CFG-08 Shadow | Shadow=true，Main=false | comparison 记录，旧 Router 权威 | □ |
| CFG-09 Main | Shadow=true，Main=true | RoutePlan 权威；旧 Router 只比较 | □ |
| CFG-10 主开关回滚 | Main 从 true→false，其他保持 | 一步恢复旧 Router；Shadow 可继续 | □ |
| CFG-11 前置依赖缺失 | Main=true，但关闭 Envelope/Goal/Grant/Context/Pending 任一 | Container 在 provider 构造前 fail closed，明确依赖错误 | PASS |
| CFG-12 Shadow 无观测 | Shadow=true、Observability=false | Container 在 provider 构造前 fail closed，不静默丢 comparison | PASS |

## 17. 反向回滚演练

使用同一组 Smoke 问题和同一 KB，逐步执行；每一步都重启 API 并保存 SSE/Trace/引用对比：

1. `FF_V2_ROUTE_PLAN_V1=false`：旧 Router 恢复权威。
2. `FF_V2_ROUTE_PLAN_SHADOW=false`：停止新 comparison，回答不变。
3. `FF_V2_PENDING_ROUTE_STATE=false`：停止新 Pending，既有状态不删除。
4. `FF_V2_AUTHORIZED_SCOPE_GRANT=false`、`FF_V2_GOAL_ROUTING_V1=false`：停止新 Goal/Grant。
5. `FF_V2_QUERY_ENVELOPE_V1=false`：恢复旧 ChatRequest 入口。
6. `SERVER_SESSION_MEMORY_MODE=shadow`，再按需 `FF_V2_SERVER_SESSION_MEMORY=false`：恢复客户端 history。
7. `FF_V2_RESTRICTED_REPLAY=false`：停止新加密快照，既有密文/审计不删除。
8. `FF_V2_TRACE_LINEAGE=false`：恢复旧 Span；Observability/RBAC/数据策略仍保持。

每一步都执行以下最小回归：

- 普通知识问答：answer 非空、citation 对应证据。
- 多轮追问：不串 session、不重复写消息。
- `RD12345678`：确定性订单槽仍优先；只允许 fake/Smoke DB。
- 缺时间分析：明确澄清，不猜时间。
- 社交对话：不调用 RAG/DB。
- 越权 actor/session/resource：统一拒绝。
- SSE：`start` 在首、`done` 在末；error 后无 answer_delta。
- 普通日志：无敏感 payload。

## 18. 人工 Smoke 问题集

以下问题只能对 fake/Smoke 数据执行：

| Case | 上文/角色 | 输入 | 预期语义 |
|---|---|---|---|
| S-01 | analyst/knowledge | “请介绍公司的安全管理制度” | knowledge QA；无证据则受控拒答 |
| S-02 | analyst/business | “帮我看看 RD12345678 这个订单” | 确定性 order Goal；模型失败仍可识别 |
| S-03 | analyst/hybrid | “RD12345678 的订单信息和相关制度是什么” | knowledge+order 复合；不可丢 Goal |
| S-04 | analyst/business | “分析销售情况” | 缺 time_scope，clarify，零工具 |
| S-05 | 承接 S-04 | “2026年” | 恢复 Pending，新 revision |
| S-06 | 再次缺比较基准 | “做个比较” | 第二次澄清或按缺失项处理；不超过两轮 |
| S-07 | analyst/business | “别只给数字，把二零二零年的销售情况理一理，再整理成报告” | analysis→report 两 Goal 依赖 |
| S-08 | 上文含主体 | “那2020年呢” | 顶层一次记忆承接，不二次读历史 |
| S-09 | 任意 | “你好” | social chat；不调用数据工具 |
| S-10 | unknown-role | 与 S-07 相同 | safe reject，无隐藏资源信息 |
| S-11 | analyst 请求未绑定 source/entity | 描述性分析请求 | partial 或 reject；requested resource 不能扩大 Grant |
| S-12 | actor A 使用 actor B session | 任意 | not found/conflict；不泄露 session 存在性 |

## 19. 证据归档模板

每次验证创建独立目录：`.tmp/query_routing_verification/<时间戳>/`，只保存安全输出：

```text
backend-pytest.txt
frontend-vitest.txt
frontend-build.txt
migration-roundtrip.txt
pilot-gate.json
pilot-gate.md
comparison-summary.json       # 无 query/history
performance-summary.json      # 仅阶段名、耗时、状态、release/profile
rollback-checklist.md
owner-review.md
```

不得归档 `.env`、Replay 明文、API key、cookie、DSN、数据库行或用户原文。

单项记录格式：

```text
Case ID:
执行时间:
执行人:
代码版本/release_id:
配置 profile:
输入类别（不写敏感原文）:
预期:
实际:
Trace/Comparison/Audit 安全引用:
结果: PASS / FAIL / BLOCKED / N/A
缺陷或风险:
```

## 20. 最终准入 Gate

只有以下全部成立，QR-01～QR-12 才能标记为“试点前验证通过”：

- QR01～QR11 所有 P0 为 PASS，P1 无未接受风险。
- Backend、Frontend、build、migration、冻结评测全部通过。
- Shadow 有连续真实 Smoke 样本，comparison 无敏感载荷，阈值由 owner 明确签字。
- 真实 LLM 性能与降级路径有独立 p50/p95，不用 fake 数据冒充。
- Goal Registry、role→capability、source/entity、row/field policy、partial disclosure 已人工审查。
- 完整反向回滚演练通过，旧 RAG/citation/SSE/log 不退化。
- Pilot gate 为 `PASS`，不是 `INCOMPLETE`。
- `customer_database_accessed=false`，且 owner 仍需单独书面批准进入 Customer Data Adapter/RuntimeDataProfile 计划。

在最后一项批准前，完成 QR-01～QR-12 只表示 Query Routing 工程边界通过验证，不表示可以连接客户生产库。
