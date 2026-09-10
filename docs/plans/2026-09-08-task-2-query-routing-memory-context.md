# 任务 2：Query Routing 短期记忆模块收敛 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 将现有服务端会话历史读取、5 轮短期窗口、相关性选择与 `ContextPacket` 组装明确收敛在 Query Routing 内，并用定向测试证明每个请求只读取一次历史、下游只消费已组装的上下文。

**Architecture:** 复用现有 `ServerMemoryService -> ChatRequest.history 快照 -> ConversationContextTool -> ContextPacket` 主链，不新建存储、不复制会话服务、不增加第二条编排链。先用测试固定主路径和隔离边界，再只修补测试暴露的最小缺口；长期记忆仅形成待负责人决策的 ADR，不接入运行时。

**Tech Stack:** Python 3.11、FastAPI、Pydantic v2、SQLAlchemy/SQLite、pytest；现有 `QueryEnvelope`、`SessionMessageService`、`ConversationContextTool` 和 `ContextPacket` 合同。

---

## 1. 执行范围与测试约束

- 编制日期：2026-09-08（Asia/Shanghai）。
- 来源：[系统渐进式重构任务包](./2026-09-07-frontend-refactor-task-bundle.md)中的任务 2。
- 实施状态：任务 2 已于 2026-09-08 按本文完成；执行记录见第 8 节。
- 测试仅覆盖任务 2：服务端记忆准备、会话隔离、`ContextPacket` 组装、5 轮窗口、下游兼容投影和工作记忆预算。
- **不运行全量 pytest、前端 Vitest、全项目构建或整套 `tests/evaluation/`。** 所有命令都必须带具体测试文件或测试节点。
- 本次收敛现有能力，不新增运行时能力，因此不新增 feature flag，不修改 `.env`、`.env.example` 或 YAML 镜像。继续复用 `FF_V2_SERVER_SESSION_MEMORY`、`FF_V2_SHARED_CONTEXT_TOOL`、`FF_V2_CONVERSATION_MEMORY_ACTIONS` 的既有边界。
- 不提交、合并、发布或推进任务 3–6。最终批次的合并门禁另行安排，不能把本任务的定向测试描述为全仓库回归。

## 2. 2026-09-08 已核对的真实调用链

```text
认证主体 + session_id + expected_session_revision
              │
              ▼
SessionMessageService（actor/session 隔离）
              │
              ├─ primary：begin_turn 原子写入本轮 user，并返回一次历史快照
              └─ shadow：context_history 读取一次历史，不写入
              │
              ▼
ServerMemoryService.prepare
              │
              └─ 将服务端历史快照放入本轮 effective ChatRequest
              │
              ▼
ConversationContextTool.build_packet（Query Routing）
              ├─ select_memory_window：最多 5 个完整轮次
              ├─ select_working_memory：相关性与 token 预算
              ├─ ConversationQueryAgent：查询理解/历史读取计划
              └─ 生成唯一 ContextPacket
              │
              ▼
RoutePlan / Execution / Evidence / Analysis / Delivery
仅接收同一 ContextPacket 或其受限兼容投影，不直接读取 session store
```

已确认的事实：

1. `apps/api/app/application/server_memory_service.py::prepare` 是普通聊天服务端历史进入本轮请求的入口。
2. primary 模式通过一次 `begin_turn` 同时完成单写与历史快照；不应再调用 `context_history`。shadow 模式只调用一次 `context_history`，另一次 `turn_state` 是并发状态读取，不是历史读取。
3. `apps/api/app/application/chat_service.py` 通过 `ConversationContextTool.build_packet(...)` 组装一次 `ContextPacket`；shared path 已把该对象传给业务、路由和后续能力。
4. `request.history` 在主路径内是已经绑定 actor/session 的服务端快照。下游纯函数读取该列表不等于再次访问 session store；任务目标是禁止第二次存储读取，而不是机械删除所有 `request.history` 引用。
5. `ContextPacket` 已是 frozen Pydantic 模型，已经携带 `context_packet_id`、`selection_mode`、`relevance_reason`、计数和 token 数据，但当前模型没有显式 `schema_version`。仓库其他正式合同已经使用 `context-packet.v1`，本任务补齐该自描述字段。
6. `apps/api/app/domain/context/session_store.py` 顶部仍写着“owned store 尚未被 chat context 读取”，与 primary 现状不符，应修正文档说明。
7. 当前 `apps/api/app/application/chat_service.py` 和 `docs/architecture/system_operating_guide.md` 已有其他未提交改动。执行时必须逐片编辑并保留已有内容；除非定向测试证明需要，不改 `chat_service.py`。

## 3. 固定边界与非目标

本任务完成后的模块责任：

| 组件 | 保留责任 | 禁止扩张 |
| --- | --- | --- |
| `SessionMessageService` | actor/session 隔离、revision、原子 begin/complete/fail | 不做查询理解、窗口选择或摘要 |
| `ServerMemoryService` | 决定 disabled/shadow/primary，取得本轮唯一历史快照，协调单写 | 不选择相关记忆、不生成 RoutePlan |
| `ConversationContextTool` | 5 轮窗口、相关性选择、查询计划、唯一 `ContextPacket` | 不持有 store、不读取数据库、不写消息 |
| `ContextPacket` | 冻结的 Query Routing 输出，携带版本、选择结果和原因 | 不携带 store/session handle，不授予权限 |
| 下游能力 | 消费 packet 或只读兼容投影 | 不导入会话存储实现，不独立维护聊天记忆 |

明确不做：

- 不新建 `MemoryStore`、`MemoryManager`、缓存、数据库表或迁移。
- 不移动 `domain/context` 文件，不重命名大批公开类，不创建只有一个实现的 provider/factory。
- 不更改当前 5 轮默认值、相关性算法、token 预算、客户端/SSE/DTO 或前端行为。
- 不把 `message_store_revision` 与 `schema_version` 混为一谈：前者表示会话数据修订，后者表示 `ContextPacket` 结构版本。
- 不让长期记忆参与身份、角色、授权、业务槽位、证据或答案生成。
- 不在普通 trace 中记录会话原文；只记录计数、原因码、hash 和引用。

## 4. 预计改动文件

**优先修改：**

- `apps/api/app/domain/agent_run/models.py`：为 `ContextPacket` 增加默认的显式 schema 版本。
- `apps/api/app/domain/context/session_store.py`：修正过时的模块说明。
- `apps/api/app/tests/test_server_memory_primary.py`：证明 primary 一次性取得历史快照且不二次读历史。
- `apps/api/app/tests/test_server_memory_shadow.py`：证明 shadow 恰好读取一次服务端历史且不写入。
- `apps/api/app/tests/test_conversation_context_tool.py`：证明窗口、选择器和 Query Agent 每轮各执行一次，固定 5 轮完整窗口、版本与选择原因。
- `apps/api/app/tests/test_chat_memory_compatibility.py`：证明下游收到同一个 packet，不接收 session store。
- `docs/api/query_envelope_v1.md`：补充 `ContextPacket` 下游合同说明，区分 schema version 与 message-store revision。
- `docs/architecture/system_operating_guide.md`：补充真实的短期记忆运行流、回滚和限制。
- `docs/decisions/2026-09-08-long-term-memory-boundary-v1.md`：仅创建 Proposed ADR，列出负责人待决语义，不实现 provider 或存储。

**仅检查，默认不修改：**

- `apps/api/app/application/server_memory_service.py`
- `apps/api/app/application/session_message_service.py`
- `apps/api/app/domain/context/window.py`
- `apps/api/app/domain/context/working_memory.py`
- `apps/api/app/domain/context/tool.py`
- `apps/api/app/application/chat_service.py`
- `apps/api/app/api/chat.py`
- `apps/api/app/infrastructure/persistence/sqlite_session_message_store.py`
- `apps/api/app/tests/test_context_assembly_v1.py`
- `apps/api/app/tests/test_owned_session_message_store.py`
- `apps/api/app/tests/test_query_envelope_service.py`

只有新增测试暴露真实边界缺口时，才修改“仅检查”文件；每次修改必须在执行记录中写明失败证据和原因。

## 5. 实施步骤

### Task 2.1：保护工作区并建立定向基线

**Files:** 检查第 4 节全部文件；不修改生产代码。

**Step 1: 重新读取约束与目标片段**

读取根目录 `AGENTS.md`、原任务包任务 2 和本计划。检查目标目录是否出现更具体的 `AGENTS.md`。

**Step 2: 记录已有改动**

记录分支、HEAD 和目标文件状态。特别保存或记录 `chat_service.py`、`system_operating_guide.md` 的已有差异；禁止 reset、clean、checkout、stash 或整文件覆盖。

**Step 3: 运行当前小范围基线**

```powershell
pytest -q `
  apps/api/app/tests/test_server_memory_primary.py `
  apps/api/app/tests/test_server_memory_shadow.py `
  apps/api/app/tests/test_chat_memory_compatibility.py `
  apps/api/app/tests/test_conversation_context_tool.py `
  apps/api/app/tests/test_context_assembly_v1.py::test_working_memory_budget_preserves_latest_complete_round `
  apps/api/app/tests/test_owned_session_message_store.py::test_owned_store_isolates_actor_and_legacy_namespaces `
  apps/api/app/tests/test_query_envelope_service.py::test_builder_reads_actor_owned_session_revision_and_hides_ownership_mismatch
```

Expected: 指定测试通过。若存在已有失败，记录首个错误；只修复与任务 2 边界直接相关的根因。

### Task 2.2：用测试固定“每个请求一次历史读取”

**Files:**

- Modify: `apps/api/app/tests/test_server_memory_primary.py`
- Modify: `apps/api/app/tests/test_server_memory_shadow.py`
- Inspect/Modify only if red test requires: `apps/api/app/application/server_memory_service.py`

**Step 1: 写 primary 单读测试**

建立最小 fake `SessionMessageService`，记录 `begin_turn` 与 `context_history` 调用。让 `begin_turn` 返回两轮已完成历史和当前 user 的 `StartedConversationTurn`。

```python
prepared = ServerMemoryService(sessions, primary_settings).prepare(request)

assert sessions.begin_turn_calls == 1
assert sessions.context_history_calls == 0
assert prepared.request.history == returned_snapshot
```

同时断言 `session_id`、correlation、expected revision、lease 和 history limit 原样传入，防止为了“单读”削弱并发及隔离条件。

**Step 2: 写 shadow 单读测试**

fake 返回服务端历史和偶数 revision，断言：

```python
assert sessions.context_history_calls == 1
assert sessions.begin_turn_calls == 0
assert prepared.request.history == original_client_history
assert prepared.shadow_history == server_history
```

shadow 继续观察比较，不改写客户端权威历史、不写服务端消息。

**Step 3: 运行失败测试**

```powershell
pytest -q `
  apps/api/app/tests/test_server_memory_primary.py::test_primary_prepare_uses_one_atomic_history_snapshot `
  apps/api/app/tests/test_server_memory_shadow.py::test_shadow_prepare_reads_server_history_once_without_writing
```

Expected: 若现有实现已满足边界，可以直接 PASS。该类测试是特征化测试，不为了制造红灯而改生产代码。

**Step 4: 只在失败时做最小修复**

- primary 若额外调用 `context_history`，删除额外读取，使用 `begin_turn.context_history`。
- shadow 若读取多次，保存第一次结果并复用。
- 不合并 `turn_state` 与历史读取；两者语义不同，且 `turn_state` 不返回消息内容。

**Step 5: 重跑同两个测试**

Expected: PASS。

### Task 2.3：显式版本化 `ContextPacket`

**Files:**

- Modify: `apps/api/app/domain/agent_run/models.py`
- Modify: `apps/api/app/tests/test_conversation_context_tool.py`

**Step 1: 写合同测试**

在现有 `ConversationContextTool` 测试中断言：

```python
assert packet.schema_version == "context-packet.v1"
assert packet.relevance_reason == "conservative_latest_round"
assert packet.model_dump()["schema_version"] == "context-packet.v1"
invalid = packet.model_dump()
invalid["schema_version"] = "context-packet.v2"
with pytest.raises(ValidationError):
    ContextPacket.model_validate(invalid)
```

**Step 2: 运行测试确认缺口**

```powershell
pytest -q apps/api/app/tests/test_conversation_context_tool.py::test_context_packet_is_versioned_and_preserves_selection_reason
```

Expected: FAIL，原因是 `schema_version` 尚不存在。

**Step 3: 加入最小版本字段**

在 `models.py` 中使用常量和 Literal，保持默认兼容所有现有构造点：

```python
CONTEXT_PACKET_SCHEMA_VERSION = "context-packet.v1"

class ContextPacket(BaseModel):
    model_config = ConfigDict(frozen=True)
    schema_version: Literal["context-packet.v1"] = CONTEXT_PACKET_SCHEMA_VERSION
    # existing fields remain unchanged
```

不修改 `context_packet_id` 生成、不新增 message-store revision 字段、不创建 v2 模型。

**Step 4: 运行合同测试**

Expected: PASS。

**Step 5: 检查显式构造点兼容性**

用 `rg "ContextPacket\\(" apps/api/app` 检查所有构造点；因为字段有默认值，不批量改 fixture。只有定向测试证明某个序列化 hash 或 strict payload 受影响时，才更新对应任务 2 范围内的断言。

### Task 2.4：固定 5 轮完整窗口和单次组装

**Files:**

- Modify: `apps/api/app/tests/test_conversation_context_tool.py`
- Inspect/Modify only if red test requires: `apps/api/app/domain/context/window.py`
- Inspect/Modify only if red test requires: `apps/api/app/domain/context/tool.py`
- Verify one existing case: `apps/api/app/tests/test_context_assembly_v1.py`

**Step 1: 补 6 轮输入测试**

构造 6 个完整 user/assistant 轮次，调用一次 `ConversationContextTool.build_packet`。断言 `recent_window` 只含最新 5 个完整轮次、仍按原始顺序排列，不出现半个轮次。

```python
assert [turn.content for turn in packet.recent_window] == expected_latest_five_rounds
assert packet.total_turns == 5
```

通过 spy 同时断言 window selector、memory selector、query agent 各执行一次。

**Step 2: 覆盖失败回合语义**

复用 `test_server_memory_primary.py` 现有失败回合测试，确认 failed/pending user 不进入 `context_history`。不要在 `window.py` 再复制一套 delivery-status 判断；该过滤属于存储边界。

**Step 3: 运行小范围测试**

```powershell
pytest -q `
  apps/api/app/tests/test_conversation_context_tool.py `
  apps/api/app/tests/test_server_memory_primary.py::test_primary_turn_is_single_writer_and_context_excludes_pending_user `
  apps/api/app/tests/test_server_memory_primary.py::test_failed_turn_is_explicit_and_same_correlation_can_retry_without_duplicate_user `
  apps/api/app/tests/test_context_assembly_v1.py::test_working_memory_budget_preserves_latest_complete_round
```

Expected: PASS。若 5 轮测试失败，只修正完整轮次选择，不改变相关性算法或 token 预算。

### Task 2.5：证明下游只消费 packet/兼容投影

**Files:**

- Modify: `apps/api/app/tests/test_chat_memory_compatibility.py`
- Inspect only: `apps/api/app/application/chat_service.py`
- Inspect only: `apps/api/app/domain/context/rag_adapter.py`

**Step 1: 强化 business 下游测试**

扩展现有 `test_shared_context_is_passed_to_business_before_workspace_execution`：捕获传入对象，断言是本轮唯一 `ContextPacket`，包含同一 request/session、显式 schema version 和选择原因。business fake 的参数中不得出现 session service/store/full-history loader。

**Step 2: 固定兼容 adapter 的纯投影约束**

增加一个小测试，向 `RagConversationContextAdapter` 传入 packet，断言它只复制 `context_packet_id`、effective query、query plan、recent window 和 selected turns；adapter 不接受或持有 store。

**Step 3: 静态检查存储读取点**

```powershell
rg -n "context_history\(|read_owned\(|session_message_store" `
  apps/api/app/application `
  apps/api/app/domain/context
```

人工核对命中：允许 `ServerMemoryService`、`SessionMessageService` 和会话基础设施；若 Execution、Evidence、Analysis 或 Delivery 新增直接读取，停止实施并记录为跨层缺口，不在本任务内临时绕过。

**Step 4: 运行兼容测试**

```powershell
pytest -q `
  apps/api/app/tests/test_chat_memory_compatibility.py::test_shared_context_keeps_rag_memory_log_and_event_contract `
  apps/api/app/tests/test_chat_memory_compatibility.py::test_shared_context_is_passed_to_business_before_workspace_execution `
  apps/api/app/tests/test_conversation_context_tool.py
```

Expected: PASS；SSE 事件顺序和既有日志字段不变。

### Task 2.6：修正文档并建立长期记忆决策门

**Files:**

- Modify: `apps/api/app/domain/context/session_store.py`
- Modify: `docs/api/query_envelope_v1.md`
- Modify: `docs/architecture/system_operating_guide.md`
- Create: `docs/decisions/2026-09-08-long-term-memory-boundary-v1.md`

**Step 1: 修正 session-store 过时说明**

说明 owned store 已是 primary 模式的服务端短期记忆真值；`SessionMessageService` 是应用边界，Query Routing 仅取得一次本轮历史快照。不要描述尚不存在的长期 provider。

**Step 2: 补充 ContextPacket 合同说明**

在 `query_envelope_v1.md` 的 Output separation/Existing types 附近明确：

- `schema_version = context-packet.v1` 是结构版本；
- `context_packet_id` 是本轮产物身份；
- `message_store_revision` 是会话数据版本，由 server-derived envelope/RoutePlan 引用；
- `selection_mode` 与 `relevance_reason` 解释选择结果；
- 下游不得持有 session store 或重读完整历史。

不在本文加入未经批准的长期记忆字段。

**Step 3: 更新系统运行手册**

在现有短期记忆段落补充 primary/shadow/disabled 行为：

- primary：原子 begin-turn 返回一次历史快照，服务端历史权威；
- shadow：服务端历史只用于安全比较，客户端路径仍权威；
- disabled：保留旧兼容路径；
- 下游只使用同一 packet/兼容投影；
- 普通 trace 不保存原文。

编辑前重新读取该段，保留当前未提交改动。

**Step 4: 创建 Proposed 长期记忆 ADR**

ADR 只记录边界和待负责人回答的问题，状态固定为 `Proposed — awaiting owner semantics`：

1. 允许保存哪些类型：用户明确确认的偏好、跨会话任务状态、其他业务事实？
2. 每类数据的写入触发和用户同意证据是什么？
3. actor/workspace/tenant 可见范围如何定义？
4. TTL、查看、修改、纠错、删除和撤回同意如何实现？
5. 加密、审计、导出和管理员访问边界是什么？
6. 候选 provider 如何只向 Query Routing 返回带来源、版本、授权和删除状态的候选，不向下游暴露原始存储？

ADR 明确禁止实现表、provider、API、feature flag 或迁移，直到负责人批准上述语义。批准后另写独立实施计划，并按新能力配置标准补齐 `FF_V2_*` 四处镜像及回滚测试。

**Step 5: 文档检查**

```powershell
rg -n "context-packet.v1|message_store_revision|relevance_reason|一次|长期记忆" `
  apps/api/app/domain/context/session_store.py `
  docs/api/query_envelope_v1.md `
  docs/architecture/system_operating_guide.md `
  docs/decisions/2026-09-08-long-term-memory-boundary-v1.md
```

Expected: 四处描述一致，没有声称长期记忆已实现。

### Task 2.7：最终定向验证与交接

**Files:** 验证本任务实际改动；更新本计划执行记录与原任务包状态。

**Step 1: 运行任务 2 的最终定向测试**

```powershell
pytest -q `
  apps/api/app/tests/test_server_memory_primary.py `
  apps/api/app/tests/test_server_memory_shadow.py `
  apps/api/app/tests/test_chat_memory_compatibility.py `
  apps/api/app/tests/test_conversation_context_tool.py `
  apps/api/app/tests/test_context_assembly_v1.py::test_working_memory_budget_preserves_latest_complete_round `
  apps/api/app/tests/test_owned_session_message_store.py::test_owned_store_isolates_actor_and_legacy_namespaces `
  apps/api/app/tests/test_query_envelope_service.py::test_builder_reads_actor_owned_session_revision_and_hides_ownership_mismatch
```

Expected: 指定测试全部通过。

**Step 2: 做最小静态检查**

```powershell
git diff --check -- `
  apps/api/app/domain/agent_run/models.py `
  apps/api/app/domain/context/session_store.py `
  apps/api/app/tests/test_server_memory_primary.py `
  apps/api/app/tests/test_server_memory_shadow.py `
  apps/api/app/tests/test_conversation_context_tool.py `
  apps/api/app/tests/test_chat_memory_compatibility.py `
  docs/api/query_envelope_v1.md `
  docs/architecture/system_operating_guide.md `
  docs/decisions/2026-09-08-long-term-memory-boundary-v1.md
```

**Step 3: 审查边界**

- `ContextPacket` 每轮只构建一次，版本与选择原因可见。
- primary/shadow 每轮只取得一次历史内容；revision/state 查询没有被误算为历史读取。
- 5 轮窗口保持完整轮次和原顺序。
- 下游没有新增 store/session-service 依赖。
- client history 没有与 server history 静默合并。
- 失败/并发/跨 actor/session 均保持 fail closed。
- 未新增长期记忆实现、配置、表、API、SSE 或前端字段。

**Step 4: 更新执行记录**

记录分支/HEAD、实际改动文件、测试数量、失败与修复、未运行的全量检查、长期记忆 ADR 的待决项。交接措辞为“任务 2 定向测试通过”，不写“全部回归通过”。

## 6. 完成标准

- [x] 测试证明 primary 使用 `begin_turn` 返回的一次历史快照，未二次调用 `context_history`。
- [x] 测试证明 shadow 只读取一次历史且不写入、不替换客户端权威历史。
- [x] `ContextPacket` 显式标记 `context-packet.v1`，保留 selection mode/reason，仍为 frozen 模型。
- [x] 默认窗口保留最新 5 个完整轮次，失败/pending 回合不进入上下文。
- [x] 账号、会话、并发 revision 与失败回合行为保持原合同。
- [x] 下游只接收同一 packet 或纯兼容投影，没有存储句柄或第二次历史读取。
- [x] `session_store.py`、QueryEnvelope 文档和运行手册与当前 primary 现状一致。
- [x] 长期记忆 ADR 保持 Proposed，负责人未批准前没有运行时代码。
- [x] 任务 2 指定小范围测试通过；未运行全量测试和构建的事实已记录。
- [x] 未提交、合并、发布或启动任务 3–6。

## 7. 回滚方案

1. 反向撤销本任务新增的 `ContextPacket.schema_version` 和对应测试/文档段落；不要恢复整个脏文件到 HEAD。
2. 恢复 `session_store.py` 原说明仅用于代码回滚；若运行时仍是 primary，应保留正确文档，不制造已知错误说明。
3. 删除长期记忆 ADR 仅限确认它完全由本任务新建且没有后续评审内容时；否则保留并标记 Superseded/Rejected。
4. 重跑 Task 2.1 的同一组定向测试。没有 feature flag、数据库迁移、服务端数据或派生索引需要恢复。

## 8. 执行记录（实施时填写）

| 项目 | 结果 |
| --- | --- |
| 分支 / HEAD / 既有目标文件差异 | `codex/security-remediation-20260905` / `5d2e685c`；实施前目标文件无已跟踪差异 |
| 定向测试基线 | 20 passed；首次运行因系统临时目录权限报错，改用仓库内 `--basetemp` 后通过 |
| 单次历史读取测试 | primary/shadow 两个边界测试通过 |
| ContextPacket 版本化 | 新增固定 literal `context-packet.v1`，非法版本校验测试通过 |
| 5 轮窗口与下游边界 | 最新 5 个完整轮次与 RAG 纯投影测试通过；静态检索未发现下游 session-store 读取 |
| 文档与长期记忆 ADR | QueryEnvelope 合同、运行手册和 store 说明已更新；长期记忆 ADR 为 `Proposed` |
| 最终定向测试数量 | 25 passed |
| 未运行的全量检查 | 全量 pytest、前端 Vitest、构建、整套 evaluation |
| 未完成/负责人待决项 | 长期记忆的事实类型、作用域、写入门槛、保留删除、授权传播、provider 与候选合同待负责人审批；任务 3–6 未启动 |

实施入口：读取本文，先执行 Task 2.1；每个小步骤验证后再进入下一项。若审计发现需要新增存储、跨层合同、API 或第二个 provider，停止扩展并另提 ADR/计划。
