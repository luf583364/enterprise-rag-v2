# QueryEnvelope to RoutePlan Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 在不破坏现有 RAG、业务查询、引用、SSE 和日志的前提下，把用户请求入口逐步迁移为“服务端可信 `QueryEnvelope` → 语义目标与授权范围 → 不可变 `RoutePlan`”，并为客户数据库试点提供可审计、可回放、可回滚的数据控制边界。

**Architecture:** 本计划只实现四层架构的第一层及其到 Execution 的兼容接缝。客户端输入先经过身份、会话、运行时版本和资源范围校验，形成不可变 `QueryEnvelope`；Query Routing 只输出 `proceed | clarify | reject`、原子 `Goal[]` 和授权范围引用。现有 `doc | db | hybrid | chat` 仅在 Execution 兼容适配器中继续使用，不能回流为新顶层路由语义。服务端短期记忆只读取一次；普通 Trace 仅存安全元数据和快照引用，受限 Replay Store 保存加密、权限过滤后的不可变快照。

**Tech Stack:** Python 3.11、FastAPI、Pydantic v2、SQLAlchemy/Alembic、pytest、Vue 3、TypeScript、Pinia、Vitest、现有 SSE 合同与 SQLite 应用状态库。

**执行状态（2026-07-21）：** QR-09、QR-10、QR-11 的代码、配置、迁移和定向回归已完成；QR-12 的离线门禁、冻结样本和试点清单已建立。所有 Owner Gate 仍为“待审”，未连接客户数据库，也未批准客户流量。计划原列的 `0015_pending_route_state` 因 `0015` 已被 Restricted Replay 占用，实际迁移使用 `20260721_0016_pending_route_state.py`，保证 Alembic revision 唯一。

> 2026-07-24 基线说明：本计划中的部分旧测试文件已由 owner 手工退役。下面的
> 历史任务描述保留，但执行验证应使用当前完整门禁和
> `docs/migration/2026-07-24-deleted-test-retirement.md` 中列出的替代覆盖。

---

## 1. 计划边界

### 1.1 本轮要交付

```text
ChatIngressRequest
  -> authenticated principal
  -> owned SessionMessageStore
  -> one-time ContextPacket
  -> immutable QueryEnvelope
  -> untrusted semantic candidate
  -> deterministic slot resolution
  -> Goal Registry validation
  -> AuthorizedScopeGrant
  -> immutable RoutePlan
  -> LegacyExecutionIntentAdapter (临时接现有执行链)
```

完成后，现有知识问答、订单/业务查询、混合问题和普通对话仍由原执行链完成；变化只发生在执行链之前，且可整体关闭回到原路径。

### 1.2 本轮明确不做

- 不实现新的 Execution DAG、Evidence Bundle 或 Claims First 分析链；它们属于下一实施段。
- 不改客户数据库结构，不连接新的客户生产库，不生成自由 SQL。
- 不训练或切换 LoRA。现有 LoRA 是 RAG 路由训练资产，不是主链 RoutePlan 训练器；本计划不改变它。
- 不实现 RAG Router Shadow。新 RoutePlan Shadow 是顶层语义计划比较，两者不可混用。
- 不修改现有 SSE 事件字段；新内部对象通过 Trace/Replay 验证，不直接透传前端。
- 不把客户端 `history[]` 与服务端历史合并。迁移期只能二选一并做影子比较。

### 1.3 命名规则

为避免与已经完成的旧“01–04”混淆，本计划实施包统一使用 `QR-xx`：

```text
QR = Query Routing implementation segment
```

每个实施包控制在一个模块、约 300–500 行有效改动；每包独立测试、独立提交、独立回滚。

## 2. 冻结合同和依赖顺序

权威合同：

- `docs/api/query_envelope_v1.md`
- `docs/api/route_plan_v1.md`
- `docs/decisions/2026-07-20-four-layer-ragflow-capability-alignment.md`

依赖图：

```text
QR-01 纯合同模型
  -> QR-02 会话归属与消息序号
  -> QR-03 服务端记忆 shadow/primary
  -> QR-04 Trace lineage
  -> QR-05 Restricted Replay Store
  -> QR-06 QueryEnvelope 运行时接入
  -> QR-07 Goal/RoutePlan 纯领域规则
  -> QR-08 语义理解、确定性解析和授权范围
  -> QR-09 澄清状态与不可变修订
  -> QR-10 RoutePlan Shadow
  -> QR-11 RoutePlan 主路径兼容切换
  -> QR-12 客户试点前冻结门
```

不得跳过依赖包。特别是：没有会话归属不能启用服务端记忆；没有 ScopeGrant 不能生成 `proceed`；没有 Shadow 数据不能切换 RoutePlan 主路径。

## 3. 运行配置设计

### 3.1 功能开关

| 开关 | 所属包 | `false` 行为 | `true` 行为 |
|---|---|---|---|
| `FF_V2_SERVER_SESSION_MEMORY` | QR-02/03 | 保留客户端历史和现有会话镜像 | 启用服务端归属、消息存储及所选模式 |
| `FF_V2_TRACE_LINEAGE_V1` | QR-04 | 保留现有 Span/日志 | 写完整父子 lineage、安全哈希和快照引用 |
| `FF_V2_RESTRICTED_REPLAY` | QR-05 | 不保存受限快照 | 保存加密、权限过滤、带保留期的快照 |
| `FF_V2_QUERY_ENVELOPE_V1` | QR-06 | `ChatRequest` 直接进入旧链 | 先构建并验证 QueryEnvelope，再适配旧链 |
| `FF_V2_GOAL_ROUTING_V1` | QR-08 | 不运行新语义目标管线 | 生成候选 Goal 并做确定性校验 |
| `FF_V2_AUTHORIZED_SCOPE_GRANT` | QR-08 | 不生成新 ScopeGrant | 由角色能力和来源/实体绑定生成请求级授权 |
| `FF_V2_PENDING_ROUTE_STATE` | QR-09 | 使用旧澄清行为 | 使用 actor/session 绑定的持久澄清状态 |
| `FF_V2_ROUTE_PLAN_SHADOW` | QR-10 | 不做新旧比较 | 新 RoutePlan 仅影子运行并记录比较结果 |
| `FF_V2_ROUTE_PLAN_V1` | QR-11 | 旧 Router 为主路径 | RoutePlan 为主路径，旧 Router 仅比较/回滚 |

所有开关必须同时写入：

- `apps/api/app/core/config.py`：typed、默认 `False`；
- 根目录 `.env`：本地验证为 `true`，上方中文注释必须写清用途、依赖、数据边界、关闭后的回滚效果；
- `.env.example`：同样中文注释，安全默认 `false`；
- `apps/api/config/application.local.yaml`：本地验证意图 `true`；
- `apps/api/config/application.example.yaml`：安全默认 `false`。

开关只能在它真正控制运行边界的实施包中加入，禁止先放一个只展示在健康检查里的空开关。

### 3.2 非布尔运行参数

同样写入根 `.env` 和 `.env.example` 并加中文注释：

```text
SERVER_SESSION_MEMORY_MODE=shadow | primary
SESSION_MEMORY_MAX_TURNS=...
SESSION_MEMORY_MAX_TOKENS=...
PENDING_ROUTE_MAX_ATTEMPTS=2
PENDING_ROUTE_TTL_SECONDS=...
REPLAY_RETENTION_DAYS=...
REPLAY_ENCRYPTION_KEY=仅根 .env，`.env.example` 不出现该变量
```

本地初始值使用 `SERVER_SESSION_MEMORY_MODE=shadow`。只有 QR-03 Gate 由 owner 确认后才改为 `primary`。功能开关关闭时，mode 值不得产生任何效果。

## 4. 实施包

### QR-01：冻结纯合同模型，不接运行链

**目的：** 先让 Python 合同可执行校验，避免后续各服务各自解释字段。

**新增文件：**

- `apps/api/app/domain/query_routing/__init__.py`
- `apps/api/app/domain/query_routing/query_envelope.py`
- `apps/api/app/domain/query_routing/route_plan.py`
- `apps/api/app/domain/query_routing/hashing.py`
- `apps/api/app/tests/test_query_envelope_contract.py`
- `apps/api/app/tests/test_route_plan_contract.py`

**修改文件：** 无运行时文件；本包不加开关。

**TDD 步骤：**

1. 先写失败测试：所有模型 frozen、`extra='forbid'`、未知字段拒绝。
2. 写失败测试：`request_id == trace_id`，客户端不能构造 actor/runtime/scope grant。
3. 写失败测试：`proceed` 必须有 Goal、有效 ScopeGrant 引用，且不能带 clarification/rejection。
4. 写失败测试：Goal 依赖必须存在且无环；Goal 中出现 tool/sql/connector 字段直接拒绝。
5. 写失败测试：`clarify` 和 `reject` 的互斥载荷规则。
6. 实现最小 Pydantic v2 模型和 canonical JSON SHA-256 哈希函数。
7. 验证序列化往返后哈希稳定，列表顺序和修订号改变时哈希改变。

**验证命令（工作目录 `apps/api`）：**

```bash
pytest app/tests/test_query_envelope_contract.py app/tests/test_route_plan_contract.py
```

**Gate QR-01：** 合同测试全绿；没有 import chat service、数据库、LLM 或工具；没有运行时行为变化。

**建议提交：** `feat(query-routing): add immutable query and route contracts`

---

### QR-02：会话归属、消息修订和幂等存储

**目的：** 把当前“全局会话 + 浏览器镜像”升级为可安全成为服务端记忆来源的数据底座，但本包仍不切换聊天上下文。

**新增文件：**

- `apps/api/alembic/versions/20260720_0013_owned_session_messages.py`
- `apps/api/app/infrastructure/persistence/sqlite_session_message_store.py`
- `apps/api/app/application/session_message_service.py`
- `apps/api/app/tests/test_owned_session_message_store.py`
- `apps/api/app/tests/test_session_memory_config.py`

**修改文件：**

- `apps/api/app/infrastructure/persistence/tables.py`
- `apps/api/app/domain/context/session_store.py`
- `apps/api/app/schemas/sessions.py`
- `apps/api/app/api/sessions.py`
- `apps/api/app/application/container.py`
- `apps/api/app/core/config.py`
- `.env`
- `.env.example`
- `apps/api/config/application.local.yaml`
- `apps/api/config/application.example.yaml`

**迁移字段：**

```text
chat_sessions.owner_actor_id       nullable for legacy rows, mandatory on new path
chat_sessions.message_revision     integer, default 0
chat_messages.ordinal              nullable for legacy rows, mandatory on new path
chat_messages.idempotency_key      nullable for legacy rows
chat_messages.actor_id             nullable for legacy rows
Unique(session_id, ordinal)
Unique(session_id, idempotency_key)
```

`owner_actor_id` 不建到 `users` 的外键，因为兼容 API-key principal 也是可审计 actor，但不一定有用户表记录。不得自动把旧的无归属会话认领给第一个访问者；启用新路径后，无归属旧会话按不存在处理，并由显式迁移工具或新会话替代。

**TDD 步骤：**

1. 先写 Alembic upgrade/downgrade 和旧数据保留测试。
2. 写失败测试：actor A 不能读取、改名、删除、追加 actor B 的会话；返回 404，避免泄露会话存在性。
3. 写失败测试：相同 idempotency key 重试只产生一条消息且不增加 revision。
4. 写失败测试：预期 revision 不匹配时拒绝并发追加，不覆盖已有消息。
5. 扩展 `SessionMessageStore` 协议：owned read、append、current revision；保留旧 `RequestHistorySessionStore`。
6. 实现 SQLite store 和应用服务；所有 endpoint 通过服务访问，不能在路由里继续散落 SQLAlchemy 查询。
7. 在 `FF_V2_SERVER_SESSION_MEMORY=false` 时保持当前全局镜像行为；为 `true` 时要求 `IdentityPrincipal` 并执行归属校验。
8. 增加四处配置同步测试以及默认关、本地开、关闭回滚测试。

**验证命令（工作目录 `apps/api`）：**

```bash
pytest app/tests/test_owned_session_message_store.py app/tests/test_persistence_sqlite.py app/tests/test_session_memory_config.py
alembic upgrade head
alembic downgrade 20260717_0012
alembic upgrade head
```

**Gate QR-02：** 数据库迁移可往返；跨 actor 全部 fail closed；旧 RAG 测试不变；关闭开关后旧 `/api/sessions` 行为恢复。

**建议提交：** `feat(memory): add owned idempotent session message store`

---

### QR-03：短期记忆 Shadow、服务端单写和前端迁移

**目的：** 复用并解耦现有 RAG 短期记忆，只在最上层读取一次；先比较，再切换，不能形成双记忆或双写污染。

**新增文件：**

- `apps/api/app/domain/context/memory_comparison.py`
- `apps/api/app/tests/test_server_memory_shadow.py`
- `apps/api/app/tests/test_server_memory_primary.py`
- `apps/web/src/stores/chat.server-memory.test.ts`

**修改文件：**

- `apps/api/app/application/chat_service.py`
- `apps/api/app/domain/context/tool.py`
- `apps/api/app/domain/context/session_store.py`
- `apps/api/app/schemas/chat.py`
- `packages/shared-types/src/chat.ts`
- `packages/shared-types/src/index.ts`
- `apps/web/src/types/events.ts`（仅 ChatRequest 类型，不改 SSE event）
- `apps/web/src/types/sessions.ts`
- `apps/web/src/api/sessions.ts`
- `apps/web/src/stores/chat.ts`
- 相关前后端测试

**状态机：**

```text
flag=false
  -> 客户端 history 为旧主路径；浏览器继续镜像写入

flag=true + mode=shadow
  -> 客户端 history 仍为主路径
  -> 服务端历史单独构建 ContextPacket
  -> 只比较安全哈希/turn 数/裁剪原因，不混合内容

flag=true + mode=primary
  -> 服务端历史为唯一上下文来源
  -> /api/chat 成为 user/assistant 消息唯一写入者
  -> 浏览器只渲染和读取，不再 appendMessage
```

**TDD 步骤：**

1. 前端为每次发送生成 `client_correlation_id`；后端只把它作为幂等关联，不能用作 trace ID。
2. 先写 shadow 测试：相同历史得到 match；内容或裁剪差异得到 typed mismatch，但回答仍使用客户端历史。
3. 写 primary 测试：当前用户消息进入存储，ContextPacket 只选之前轮次；完成回答后 assistant 消息以同一请求 lineage 写入。
4. 写中断/异常测试：失败请求留下明确状态，不伪造完成回答；重试不重复写 user 消息。
5. 写并发 revision 冲突测试：同一会话并发请求在进入 SSE 前返回 typed conflict。
6. 复用现有 Working Memory Selector、Context Tool、memory actions；从 RAG 调用点移出历史读取，不复制算法。
7. primary 模式下移除前端主动追加；shadow/flag-off 保留兼容写入。切换依据来自受认证的 session capability 响应，不使用可能与后端漂移的 Vite 静态开关。
8. 验证前端不再发送 `history[]`（primary），shadow/rollback 仍发送原 history。

**验证命令：**

工作目录 `apps/api`：

```bash
pytest app/tests/test_server_memory_shadow.py app/tests/test_server_memory_primary.py app/tests/test_chat_memory_compatibility.py app/tests/test_query_envelope_service.py app/tests/test_retrieval_answer.py
```

工作目录仓库根：

```bash
npm --prefix apps/web test -- src/stores/chat.server-memory.test.ts src/stores/chat.sessions.test.ts src/stores/chat.test.ts
npm --prefix apps/web run build
```

**Gate QR-03A（shadow）：** 冻结多轮样本中上下文选择、有效 query、RAG 引用和回答无回归；所有 mismatch 可在 trace 中定位原因，但不记录原始历史。

**Owner 动作：** 审查 shadow 比较报告后，把 `.env` 的 `SERVER_SESSION_MEMORY_MODE` 从 `shadow` 改为 `primary` 并重启 API；未批准前不得自动切换。

**Gate QR-03B（primary）：** 服务端成为单一 writer 和唯一记忆来源；关闭开关可恢复原客户端 history 路径；RAG、日志、SSE 完整。

**建议提交：** `feat(memory): move shared short-term memory to query ingress`

---

### QR-04：完整 Trace lineage，不存敏感载荷

**目的：** 先建立操作痕迹骨架，使后续每个对象、策略和修订都可追溯。

**新增文件：**

- `apps/api/app/domain/observability/lineage.py`
- `apps/api/app/tests/test_trace_lineage_v1.py`
- `apps/api/app/tests/test_trace_data_safety.py`

**修改文件：**

- `apps/api/app/domain/observability/span.py`
- `apps/api/app/domain/observability/models.py`
- `apps/api/app/application/chat_service.py`
- `apps/api/app/application/trace_export.py`
- `apps/api/app/core/config.py` 和四份配置镜像

**固定 Span：**

```text
request.received
identity.resolved
session.validated
runtime.snapshot.bound
query.envelope.created
context.packet.created
understanding.candidate.created
slots.resolved
scope.authorized
route.plan.created
route.shadow.compared
legacy.execution.adapted
```

未到达的阶段不伪造成功 Span；失败必须挂在最后一个真实父节点上。

**TDD 步骤：**

1. 写父子关系、唯一 span ID、同一 trace ID 和稳定 request ID 测试。
2. 写安全投影测试：普通 Trace 只允许 schema/version/hash/ref/count/reason/status/duration。
3. 写禁止字段测试：raw query、history、token、cookie、密码、DSN、SQL、客户原始行和未授权字段不得进入普通 Trace。
4. 实现 `TraceLineageRecorder`；调用方只传 typed safe projection，不能传任意 dict 后再清洗。
5. flag off 时保持现有 `SpanRecord` 和日志输出；flag on 时增加 lineage，不改 SSE。

**验证命令（工作目录 `apps/api`）：**

```bash
pytest app/tests/test_trace_lineage_v1.py app/tests/test_trace_data_safety.py app/tests/test_restricted_replay_runtime.py app/tests/test_route_plan_shadow.py
```

**Gate QR-04：** 一次请求的所有已执行阶段可按 trace 重建顺序；敏感值扫描为零；关闭开关后旧日志测试全绿。

**建议提交：** `feat(observability): add safe query routing lineage`

---

### QR-05：受限 Replay Store

**目的：** 满足问题回溯而不把可读敏感快照放进普通日志。

**新增文件：**

- `apps/api/app/domain/observability/replay.py`
- `apps/api/app/infrastructure/persistence/sqlite_replay_store.py`
- `apps/api/alembic/versions/20260720_0015_restricted_replay_snapshots.py`（`0014` 已由 QR-03 占用）
- `apps/api/app/application/replay_service.py`
- `apps/api/app/tests/test_restricted_replay_store.py`
- `apps/api/app/tests/test_replay_access_audit.py`
- `apps/api/app/tests/test_replay_access_service.py`
- `apps/api/app/tests/test_restricted_replay_config.py`
- `apps/api/app/tests/test_restricted_replay_runtime.py`

**修改文件：**

- `apps/api/app/infrastructure/persistence/tables.py`
- `apps/api/app/application/container.py`
- `apps/api/app/core/config.py` 和四份配置镜像
- `apps/api/pyproject.toml`（如采用 AES-GCM，加入固定下限的 `cryptography` 依赖）

**数据规则：**

- 写入前先按 actor 的授权范围投影，再加密；“先加密原始全集、读取时再过滤”不允许。
- ordinary trace 只保存 snapshot ref、schema version、hash、classification 和 retention timestamp。
- 每次读取都要求 admin/auditor 能力，记录 actor、purpose、snapshot ref、时间和结果；拒绝读取同样审计。
- 密钥只在根 `.env`，不得提交、打印或写入 `.env.example`；密钥缺失时功能 fail closed，不得降级为明文。
- 本包不建立普通用户 Replay API。若提供管理 API，必须独立 schema、鉴权、审计和测试。

**TDD 步骤：**

1. 写加密落盘测试：数据库中不能搜索到原始 query/历史片段。
2. 写 hash/tamper 检测、过期清理、错误密钥和缺失密钥 fail-closed 测试。
3. 写权限过滤测试：快照只能包含当次授权可见信息。
4. 写读取授权与读取审计测试。
5. 接入 QR-04 snapshot ref，但暂不保存客户数据行。

**验证命令（工作目录 `apps/api`）：**

```bash
pytest app/tests/test_restricted_replay_store.py app/tests/test_replay_access_audit.py app/tests/test_trace_data_safety.py
alembic upgrade head
```

**Gate QR-05：** 磁盘无明文敏感内容；未授权和缺密钥全部 fail closed；所有读取都有 Audit；关闭开关不写快照且不影响聊天。

**实施状态（2026-07-20）：** 代码与自动化 Gate 已完成，待 owner 人工确认。运行时在 Query Routing 完成顶层记忆选择和 route 后、调用任何数据工具前写快照；合同没有客户数据行或任意 metadata 字段。读取不开放 HTTP API，只能通过 `ReplayAccessService` 的 `restricted_replay.read` 能力边界，并将成功、拒绝和错误结果持久化到独立审计表。普通 Trace 的 `replay.snapshot.created` 只写 `replay:*` 引用、密文 hash、schema version、受限分类 reason 和保留天数。

**建议提交：** `feat(observability): add encrypted restricted replay snapshots`

---

### QR-06：QueryEnvelope Builder 和旧请求兼容适配

**目的：** 让服务端可信入口真正运行，但仍把结果适配到现有聊天链，先不改变路由结果。

**新增文件：**

- `apps/api/app/schemas/chat_ingress.py`
- `apps/api/app/application/query_envelope_service.py`
- `apps/api/app/application/runtime_snapshot_provider.py`
- `apps/api/app/application/legacy_chat_ingress_adapter.py`
- `apps/api/app/tests/test_query_envelope_service.py`
- `apps/api/app/tests/test_chat_ingress_compatibility.py`

**修改文件：**

- `apps/api/app/api/chat.py`
- `apps/api/app/schemas/chat.py`
- `apps/api/app/application/chat_service.py`
- `apps/api/app/application/container.py`
- `packages/shared-types/src/chat.ts`
- `apps/web/src/types/events.ts`
- `apps/web/src/stores/chat.ts`
- `apps/api/app/core/config.py` 和四份配置镜像

**TDD 步骤：**

1. 写外部 schema 测试：限制 query 长度、资源数量；拒绝 actor/role/trace/source binding/SQL/runtime versions 等服务端字段。
2. 写身份测试：flag on 时必须得到服务端 `IdentityPrincipal`；API key 映射为固定兼容 principal；匿名默认 role 不得进入新路径。
3. 写 session ownership 和 revision 测试。
4. 写 RuntimeSnapshot 测试：release/config/capability/business-model/data-profile/source-binding version 全部从服务端 provider 冻结；缺任何强制版本时 fail closed。
5. 写 requested resources 测试：只作为请求意图，不能形成授权 grant。
6. 实现 builder 并生成 QR-04 lineage/QR-05 snapshots。
7. 实现 Legacy Chat Adapter，把 Envelope 中允许字段映射回当前 `ChatRequest`/ContextPacket；不得把 server history 再塞回客户端 history 形成第二来源。
8. 对同一冻结输入比较 flag off/on 的旧 Router、RAG citations、回答和日志关键字段。

**验证命令：**

工作目录 `apps/api`：

```bash
pytest app/tests/test_query_envelope_service.py app/tests/test_chat_ingress_compatibility.py app/tests/test_chat_api.py app/tests/test_chat_service.py
```

工作目录仓库根：

```bash
npm --prefix apps/web test -- src/api/chat.test.ts src/stores/chat.test.ts
npm --prefix apps/web run build
```

**Gate QR-06：** flag on/off 的现有用户功能结果一致；服务端字段不可伪造；所有 Envelope 都能由 hash + snapshot ref 回溯；不改 SSE 合同。

**建议提交：** `feat(query-routing): build trusted query envelope at ingress`

---

### QR-07：Goal Registry 和 RoutePlan 领域验证器

**目的：** 把“用户要达成什么”与“调用哪个工具”彻底分开。

**新增文件：**

- `apps/api/app/domain/query_routing/goal_registry.py`
- `apps/api/app/domain/query_routing/route_plan_validator.py`
- `apps/api/config/goal_registry.example.yaml`
- `apps/api/app/tests/test_goal_registry.py`
- `apps/api/app/tests/test_route_plan_validator.py`

**修改文件：**

- `apps/api/config/application.local.yaml`
- `apps/api/config/application.example.yaml`
- `apps/api/app/core/app_config.py`
- `apps/api/app/application/container.py`

**首批 Goal 类型仅覆盖现有真实功能：**

```text
knowledge.question_answer
business.order.lookup
business.descriptive_analysis
business.comparison
conversation.social_reply
conversation.history_recall
delivery.report_request
```

不要为了“未来可能有”预置没有运行能力的 Goal。Goal Registry 不包含 tool name、SQL、表名、客户名或连接器。

**TDD 步骤：**

1. 写 registry version/hash、重复 goal type、未知字段和非法 evidence kind 测试。
2. 写多 Goal 依赖无环、ordinal 稳定、依赖只能引用同 revision 的测试。
3. 写禁止执行字段测试，扫描序列化 RoutePlan 不得出现 tool/sql/table/connector/top-k/model 参数。
4. 写 disposition 全量不变量测试。
5. 实现纯函数 validator；不接 LLM、不接数据库、不接执行器。

**验证命令（工作目录 `apps/api`）：**

```bash
pytest app/tests/test_goal_registry.py app/tests/test_route_plan_validator.py app/tests/test_route_plan_contract.py
```

**Gate QR-07：** 所有已注册 Goal 都能映射到当前产品真实用户诉求；owner 审查 Goal 名称、证据要求和阻塞槽位后签字。

**实施状态（2026-07-20）：** 代码与自动化测试已完成，owner 已通过进入 QR-08 确认本 Gate。已落地严格
Goal Registry、稳定内容哈希、纯 RoutePlanValidator、配置/YAML 镜像与容器构造；尚未接入
聊天主路径或客户数据库。按本计划“开关只能在真实运行边界加入”的规则，QR-07 不新增空
开关，`FF_V2_GOAL_ROUTING_V1` 留到 QR-08 接入真实 Goal 生成边界时实施。

**建议提交：** `feat(query-routing): add governed goal registry and plan validator`

---

### QR-08：语义候选、确定性槽位和 AuthorizedScopeGrant

**目的：** 让靠近 query 的位置由 LLM 理解自然语言，同时保证模型不能覆盖确定性业务事实或扩大数据权限。

**实施状态（2026-07-20）：** 代码、配置镜像与自动化回归已完成，等待 owner 人工
Gate。`GoalRoutingService` 已作为容器内真实可调用边界落地，但尚未替换聊天主路由；
主路径影子比较和切换仍分别属于 QR-10/QR-11。当前只使用 Smoke 注册表，
`customer_sales_prod` 保持 `draft`，没有连接客户生产库、调用 Execution 工具或修改 SSE。
关闭 `FF_V2_GOAL_ROUTING_V1` 后在模型调用前返回 disabled；关闭
`FF_V2_AUTHORIZED_SCOPE_GRANT` 后不签发 Grant，旧 RAG、业务查询、日志和 SSE 均不变。

**新增文件：**

- `apps/api/app/application/goal_routing_service.py`
- `apps/api/app/application/authorized_scope_service.py`
- `apps/api/app/domain/query_routing/scope_grant.py`
- `apps/api/app/tests/test_goal_routing_service.py`
- `apps/api/app/tests/test_authorized_scope_grant.py`
- `apps/api/app/tests/test_route_model_failure_policy.py`

**修改文件：**

- `apps/api/app/domain/agent_run/understanding.py`（复用/收紧 candidate，不让它变成正式 RoutePlan）
- `apps/api/app/domain/agent_run/resolver.py`
- `apps/api/app/domain/agent_run/policy.py`
- `apps/api/app/application/container.py`
- `apps/api/app/core/config.py` 和四份配置镜像

**处理顺序：**

```text
ContextPacket
  -> LLM UnderstandingCandidate (不可信)
  -> order/time/product/company 等确定性 resolver
  -> candidate conflict record
  -> Goal Registry
  -> ScopeIntent
  -> role-capability allowlist
  -> source/entity binding registry
  -> row/field policy references
  -> AuthorizedScopeGrant
```

**TDD 步骤：**

1. 写自然语言非固定句式、多目标、承接上文和省略主语样本；模型只返回结构化 candidate。
2. 写冲突测试：订单号、时间、实体等确定性解析必须覆盖模型冲突候选，并记录 safe reason code。
3. 写模型超时/格式错/低置信测试：只有高置信确定性路径可 proceed，否则 clarify；不得调用旧 Router 猜测后静默 proceed。
4. 写授权测试：角色能力白名单与来源/实体绑定取交集；requested resources 只能缩小，不能扩大。
5. 写 partial/denied 测试：partial 可 proceed 并带 limitation；全拒绝返回安全泛化原因，不泄露隐藏资源是否存在。
6. ScopeGrant 包含 immutable id/version/hash/expiry，重试只能保持或收窄。
7. ordinary trace 只记 reason/version/hash；候选内容进入受限 Replay。
8. 开关关闭时不运行新 Goal/Grant 服务；现有 RAG 和业务路径不变。

**验证命令（工作目录 `apps/api`）：**

```bash
pytest app/tests/test_goal_routing_service.py app/tests/test_authorized_scope_grant.py app/tests/test_route_model_failure_policy.py app/tests/test_understanding_resolver.py app/tests/test_understanding_policy.py app/tests/test_db_catalog_policy.py
```

**Gate QR-08：** owner 审查角色→能力白名单、可用实体/来源绑定和 partial/denied 输出；未授权资源在结果、Trace、错误和时间差异中均不泄露。

**本次 Gate 输入：**

- 角色能力：`viewer` 可知识检索/描述分析，`analyst` 增加订单、报表与导出，`admin`
  增加审计和配置能力；三类角色均绑定 Smoke 行/字段策略引用。
- 来源：仅 `kb_default` 与 `sales_smoke` 为 enabled；`customer_sales_prod` 为 draft；
  当前 `entities: []`，因此尚未批准任何客户实体映射。
- partial：只保留有权 Goal/资源并返回 `AUTHORIZED_GOALS_LIMITED` 或
  `REQUESTED_RESOURCES_LIMITED`，不得列出被移除资源。
- denied：统一返回 `SCOPE_NOT_AVAILABLE`，授权来源、实体、KB、文档及行列策略引用全部为空。
- 普通 Trace 只有 typed hash/ref/count/reason/version；候选明文只允许进入 Replay v3
  的显式 `understanding_candidate` 受限投影，读取仍需能力和强制审计。

**建议提交：** `feat(query-routing): resolve semantic goals under authorized scope`

---

### QR-09：PendingRouteState 和两轮澄清

**目的：** 缺关键条件时不猜测、不调用工具，并能安全承接用户下一轮回答。

**新增文件：**

- `apps/api/app/domain/query_routing/pending_state.py`
- `apps/api/app/infrastructure/persistence/sqlite_pending_route_store.py`
- `apps/api/alembic/versions/20260720_0015_pending_route_state.py`
- `apps/api/app/application/route_clarification_service.py`
- `apps/api/app/tests/test_pending_route_state_v1.py`
- `apps/api/app/tests/test_route_clarification_resume.py`

**修改文件：**

- `apps/api/app/infrastructure/persistence/tables.py`
- `apps/api/app/application/container.py`
- `apps/api/app/application/chat_service.py`
- `apps/api/app/core/config.py` 和四份配置镜像

**TDD 步骤：**

1. 写 actor/session 双绑定、state hash、TTL、关闭状态和最大两轮测试。
2. 写跨用户 resume token、篡改 token、过期 token、不同 session 的 fail-closed 测试。
3. 写“用户回答澄清”与“用户开启新问题”的区分测试；新问题关闭旧 pending state。
4. 写 immutable revision 测试：澄清响应创建新 QueryEnvelope、新 RoutePlan revision 和 `caused_by_trace_id`，不修改旧快照。
5. 写重新授权测试：resume 时必须重新校验 grant，不能复用已失效或扩大后的权限。
6. `clarify` 时断言零工具/零检索/零客户数据调用。

**验证命令（工作目录 `apps/api`）：**

```bash
pytest app/tests/test_pending_route_state_v1.py app/tests/test_route_clarification_resume.py app/tests/test_route_plan_shadow.py app/tests/test_route_plan_cutover.py app/tests/test_route_plan_rollback.py
alembic upgrade head
```

**Gate QR-09：** 所有澄清都有完整跨请求 lineage；最多两轮；过期/越权/新问题不会错误恢复；关闭开关恢复旧行为。

**建议提交：** `feat(query-routing): persist bounded clarification state`

---

### QR-10：RoutePlan Shadow 和比较记录

**目的：** 在不影响用户回答的情况下，积累新顶层路由与现有链路的差异证据。

**新增文件：**

- `apps/api/app/application/route_plan_service.py`
- `apps/api/app/application/route_plan_shadow_compare.py`
- `apps/api/app/domain/query_routing/comparison.py`
- `apps/api/app/infrastructure/persistence/non_persisting_pending_route_store.py`
- `apps/api/app/tests/test_route_plan_shadow.py`
- `tests/evaluation/test_route_plan_frozen_eval.py`

**修改文件：**

- `apps/api/app/application/chat_service.py`
- `apps/api/app/application/container.py`
- `apps/api/app/core/config.py` 和四份配置镜像

**比较内容：**

```text
same request/trace
legacy route label (仅 comparison)
new disposition
new goal types/count/dependencies
missing requirements
scope outcome
deterministic conflict codes
model/fallback source
latency
comparison outcome/reason codes
```

不比较或落盘未经授权的原始候选、原始 history、数据库行。

**TDD 步骤：**

1. 新 RoutePlan 完整生成，但 `FF_V2_ROUTE_PLAN_V1=false` 时绝不影响旧回答。
2. 写 legacy Router 异常、新 Router 异常和比较存储异常隔离测试；shadow 故障不能打断聊天，但必须记录 degraded span。
3. 写固定样本：知识问答、订单号、时间缺失、多个目标、上下文承接、partial scope、full deny、社交对话。
4. 输出按 reason code 聚合的 comparison report，不输出用户原文。
5. 将发现的系统性差异先加入 bad-case/frozen eval，不写 query 特判。
6. Shadow-only 澄清使用不落库 Pending provider，证明观察路径不会创建在线状态。
7. comparator 与 adapter 共用唯一 Goal 集映射；unsupported composite 必须显式 mismatch。
8. pilot gate 对每行执行完整 Pydantic 契约校验，只统计有效记录并聚合 outcome/reason code。

**验证命令：**

工作目录 `apps/api`：

```bash
pytest app/tests/test_route_plan_shadow.py app/tests/test_chat_api.py app/tests/test_chat_memory_compatibility.py
```

工作目录仓库根：

```bash
pytest tests/evaluation/test_route_plan_frozen_eval.py
```

**Gate QR-10：** 工程整改和自动回归完成不等于放量 Gate 通过。连续真实 Smoke 样本达到
owner 指定阈值、所有差异可按 trace 回放，且现有回答、citations、SSE、延迟预算无不可接受
回归后，才可由 owner 签字；当前没有本地连续 comparison 样本，Gate 保持 PENDING。

**建议提交：** `feat(query-routing): shadow compare immutable route plans`

---

### QR-11：RoutePlan 主路径与 Legacy Execution 兼容接缝

**目的：** 正式让 RoutePlan 成为顶层主路径，同时继续使用当前成熟的 RAG/业务执行能力。

**新增文件：**

- `apps/api/app/application/legacy_execution_intent_adapter.py`
- `apps/api/app/tests/test_route_plan_cutover.py`
- `apps/api/app/tests/test_route_plan_rollback.py`

**修改文件：**

- `apps/api/app/application/chat_service.py`
- `apps/api/app/application/container.py`
- `apps/api/app/core/config.py` 和四份配置镜像

**边界规则：**

- 只有 `proceed` 可进入 adapter。
- adapter 位于 Execution 边界，临时把 Goal/ScopeGrant 解析为现有执行意图；RoutePlan 本身仍不出现 `doc/db/hybrid/chat`。
- `clarify` 和 `reject` 不得调用 RAG、数据库或分析工具。
- adapter 每次调用前都将 RoutePlan 绑定到当前 `QueryEnvelope`，重新验证 envelope hash、
  request/trace、actor/role、运行版本，以及 Grant 的 ID/hash/version/生效期。
- Goal 必须与 Grant 精确相等；所需能力、实体、显式资源、scope outcome/limitations 必须
  完整落在授权投影内。兼容意图必须保留 workspace/release/profile/source/policy 引用。
- adapter 的受控拒绝或未预期异常都必须 fail closed，工具零调用，且不得偷偷回退旧 Router。
- 旧 Router 在主路径开启后只做 shadow/rollback，不能覆盖 RoutePlan。

**TDD 步骤：**

1. 写 Goal→当前能力的显式 allowlisted 映射测试；未知/不可用 Goal fail closed。
2. 写知识、订单、业务分析、混合多目标和社交对话端到端测试。
3. 写 scope grant 篡改、过期、重试扩大范围测试。
4. 写 `FF_V2_ROUTE_PLAN_V1=false` 一键回滚测试，确认旧 Router、RAG memory、日志、citations、SSE 完整恢复。
5. 写主路径开启时旧 Router 决策不同也不能覆盖新 RoutePlan 的测试。
6. 写 envelope/actor/role/runtime/resource/scope 投影漂移、adapter outage、精确终态 SSE 和
   同 trace 单次 lineage 测试。

**复核结果（2026-07-22）：** QR-11 的临时兼容接缝已按上述边界加固。定向 QR-11
回归 54 项通过；Query Routing、Chat、容器、冻结评测和 pilot gate 相邻回归 192 项通过。
本结论只证明兼容接缝的工程门禁，不代表 QR-10 comparison 阈值或 QR-12 客户试点 Owner
Gate 已批准，也不把现有旧执行器宣称为新的 Execution 主链。

**验证命令：**

工作目录 `apps/api`：

```bash
pytest app/tests/test_route_plan_cutover.py app/tests/test_route_plan_rollback.py app/tests/test_chat_api.py app/tests/test_retrieval_answer.py app/tests/test_business_analytics_service.py
```

工作目录仓库根：

```bash
npm --prefix apps/web test
npm --prefix apps/web run build
```

**Gate QR-11：** 主路径完整；旧路径可一键恢复；不需要修改客户接口；所有操作和数据流转都在同一 trace 上可见。

**建议提交：** `feat(query-routing): cut over route plan with legacy execution adapter`

---

### QR-12：客户试点前冻结门

**目的：** 在对接任何客户数据库前证明 Query Routing 层的数据控制、回滚和功能完整性。

**新增/修改文件：**

- `docs/migration/query_routing_pilot_checklist.md`
- `docs/architecture/system_operating_guide.md`
- `docs/migration/execution_plan.md`
- `tests/evaluation/` 下冻结样本和阈值报告
- 必要的 smoke 脚本；脚本只能访问 Smoke 数据源

**必须完成的验证：**

1. Backend 全量：工作目录 `apps/api` 执行 `pytest`。
2. Frontend 全量：仓库根执行 `npm --prefix apps/web test`、`npm --prefix apps/web run build`。
3. 冻结评测：知识 QA、业务查询、多目标、澄清、越权、模型失败、记忆承接、回滚。
4. 数据安全扫描：普通日志无 raw query/history/SQL/DSN/token/customer row；Replay 加密且读取有审计。
5. 性能预算：记录 p50/p95，单次记忆读取、语义理解、scope grant、RoutePlan 构建分别计时。
6. 故障演练：LLM 不可用、Replay 不可用、session revision 冲突、registry 版本缺失、scope deny。
7. 回滚演练：按反向顺序关闭 `ROUTE_PLAN_V1 → PENDING → GOAL/GRANT → QUERY_ENVELOPE → SERVER_MEMORY`，每一步验证旧 RAG 可用。
8. 配置审计：FeatureFlags、根 `.env`、`.env.example`、两个 YAML 镜像名称完全同步；中文注释完整。
9. owner 人工审查：Goal Registry、角色能力白名单、来源/实体绑定、row/field policy ref、partial disclosure、comparison report。

**客户数据库接入条件：**

本 Gate 通过仍不代表自动连接客户生产库。只有 owner 书面确认后，才进入 Customer Data Adapter/RuntimeDataProfile 的下一计划；客户差异只能修改 adapter 和 profile 绑定，不能修改 Query Routing、Execution、Evidence 或 Analysis 的核心处理逻辑。

**复核状态（2026-07-22）：** 自动门禁已完成系统性加固，Backend 1050 collected /
1042 passed / 8 skipped / 0 failed，Frontend 138 passed，生产构建通过。冻结评测加入
canonical SHA-256；配置门加入完整名称、严格布尔值、重复项和治理注释；RoutePlan 依赖
在 provider 构造前 fail closed。当前没有本地 comparison 和 owner 最小样本量，真实性能、
逐步重启回滚、环境连接审计及 Owner Gate 也未完成，因此 pilot 仍为 `INCOMPLETE`，不是
客户试点批准。

**建议提交：** `docs(query-routing): freeze customer pilot readiness gate`

## 5. 每包统一验收模板

每个 QR 包完成时必须报告：

```text
实施包：QR-xx
改动边界：
新增/修改开关：
根 .env 当前值：
依赖和启动条件：
是否需要重启 API/Web：
关闭开关后的实际回滚路径：
迁移 upgrade/downgrade 结果：
测试命令与通过数：
RAG/citation/SSE/log 回归结果：
Trace/Replay 数据安全结果：
未解决风险：
Owner Gate：待审 / 通过 / 拒绝
```

不得用“代码已经写好”替代运行时验收。任何开关若没有 enabled、disabled、rollback 三类测试，该包视为未完成。

## 6. 提交与脏工作区纪律

- 计划执行前先从当前可部署基线创建短期分支，建议 `batch/query-envelope-route-plan`；是否创建由 owner 决定。
- 每个 QR 包单独提交，不把后续包的半成品混入。
- 当前工作区已有与本计划无关的删除和未跟踪内容；实施时不得恢复、删除、暂存或提交它们。
- 每次提交前使用精确路径暂存，只包含该 QR 包列出的文件。
- 数据库迁移只追加，不删除已有 rollback 脚本。
- 发现合同需要变化时先更新 `docs/api/` 并由 owner 重新确认，不能在实现中静默改变。

## 7. 最终完成定义

只有以下全部成立，`QueryEnvelope → RoutePlan` 第一实施段才算完成：

- 服务端 SessionMessageStore 是 primary 模式下唯一短期记忆来源和消息 writer；RAG 内不再单独读取记忆。
- QueryEnvelope 的身份、会话、runtime versions、trace 和 replay policy 均由服务端产生。
- LLM 负责理解自然语言，但只能产生不可信候选；确定性业务槽位和数据政策拥有最终决定权。
- RoutePlan 只表达 `proceed | clarify | reject`、Goal、证据需求和授权范围，不含工具或物理数据接口。
- 角色能力白名单、来源/实体绑定、row/field policy 在 Execution 前生成不可变 ScopeGrant。
- 完整操作链可按 trace 回溯；普通日志安全；受限快照加密且读取受审计。
- 现有 RAG、引用、业务查询、SSE 和日志在 flag off 时完全可用，在 flag on 时通过冻结回归。
- 所有功能开关均在根 `.env` 有中文注释并可独立回滚。
- owner 已通过 QR-03B、QR-07、QR-08、QR-10、QR-12 五个人工 Gate。
