# 任务 3：聊天附件异步处理进度契约 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 在保留现有同步附件上传兼容路径的前提下，增加账号与会话隔离的持久化聊天附件处理任务，让前端在字节上传结束后显示真实服务端阶段，并且仅在任务 `ready` 后使用 `attachment_ref`。

**Architecture:** 新增版本化 `/api/chat/attachments/jobs` 路径和独立 SQLite 任务仓储，后台任务复用现有 `ChatAttachmentService.upload` 的校验、解析与文件保存实现，通过最小阶段回调记录进度，不复用知识库 `IngestionJob`。新路径由 `FF_V2_CHAT_ATTACHMENT_ASYNC_JOBS` 控制；关闭时前端通过只读 capability 响应继续调用现有同步接口，已完成的附件继续按原 `attachment_ref` 使用。

**Tech Stack:** Python 3.11、FastAPI `BackgroundTasks`、Pydantic v2、SQLAlchemy/Alembic、SQLite、pytest；Vue 3、TypeScript、XMLHttpRequest、Fetch、Vitest。

---

## 1. 执行范围与测试约束

- 编制日期：2026-09-08（Asia/Shanghai）。
- 来源：[系统渐进式重构任务包](./2026-09-07-frontend-refactor-task-bundle.md)中的任务 3。
- 本文先制定计划，并已于 2026-09-08 按该范围完成任务 3 实施；本任务未提交、合并或发布。
- 任务 1、任务 2 的未提交改动属于既有工作；实施任务 3 时必须逐文件编辑，禁止 reset、clean 或覆盖整个脏文件。
- **只运行任务 3 定向测试。** 不运行全量 pytest、全量 Vitest、全项目构建或整套 `tests/evaluation/`。
- 新能力只处理上传后的准备阶段，位于聊天入口控制面；生成的 `attachment_ref` 仍按现有授权进入后续 Query Routing/Execution。不得新增第二条问答编排链，也不得改变 Evidence、Analysis、Delivery 或 SSE 合同。
- 不复用知识库 `IngestionJob`、知识库任务表、向量集合、发布流程或前端业务类型。
- 不改变附件格式、50 MiB 上限、签名校验、actor/session 归属、现有同步接口及提问时的引用校验。
- 不实现跨会话附件历史、对象存储、附件目录或保留策略重构；这些属于任务 4。

## 2. 已核对的真实调用链

### 2.1 当前同步路径

```text
DialogueView.uploadAttachment
  -> uploadChatAttachment（XMLHttpRequest，浏览器字节进度最多 99%）
  -> POST /api/chat/attachments
  -> _require_owned_session(actor_id, session_id)
  -> 读取最多 50 MiB + 1 byte
  -> ChatAttachmentService.upload
       -> 文件名/后缀/MIME/签名校验
       -> ParserRouter 解析
       -> 限长文本 + analysis manifest
       -> FileChatAttachmentStore.save
  -> 201 ChatAttachmentUploadResponse(status=ready, attachment_ref)
  -> 前端显示 100% 并允许提问
```

当前 `XMLHttpRequest.upload.progress` 只反映浏览器发送字节，99% 后仍可能在服务端解析。现有 API 在全部处理完成后才返回，不能提供服务端阶段。

### 2.2 可复用与禁止复用的边界

- 复用 `ChatAttachmentService.upload`、`FileChatAttachmentStore`、`ParserRouter`、`_require_owned_session` 和现有安全错误码。
- 为 `ChatAttachmentService.upload` 增加可选阶段回调；同步调用不传回调，行为不变。
- 新建聊天附件任务 DTO、任务仓储和任务协调服务；不把异步状态塞进最终附件 `metadata.json`。
- 使用 FastAPI `BackgroundTasks` 启动受控后台处理；SQLite 保存任务状态和状态转换事件，不保存原文件字节。
- 原始 `bytes` 只在当前后台调用生命周期内持有。进程退出后不自动重跑；processing job 的 worker lease 到期后转为 `failed / ATTACHMENT_JOB_INTERRUPTED`，未被领取的 queued job 超过 deadline 后转为 `failed / ATTACHMENT_JOB_TIMED_OUT`。本任务不创建临时 Blob 协议。

## 3. 批准实施时采用的 V1 合同

### 3.1 端点

| Method | Path | 作用 | Flag off |
|---|---|---|---|
| `GET` | `/api/chat/attachments/capability?session_id=...` | 所有权校验后返回 `sync_v1` 或 `async_job_v1` | 返回 `sync_v1` |
| `POST` | `/api/chat/attachments/jobs` | 接收 multipart 文件，持久化任务后返回 `202` | `503`，不处理文件 |
| `GET` | `/api/chat/attachments/jobs/{job_id}?session_id=...` | 查询当前 actor/session 的任务 | `503` |
| `DELETE` | `/api/chat/attachments/jobs/{job_id}?session_id=...` | 取消 queued/processing 任务 | `503` |
| `POST` | `/api/chat/attachments` | 现有同步上传 | 保持现状 |

capability 查询是只读选择入口。前端不得在异步 `POST` 结果不确定时自动降级到同步 `POST`，否则可能重复解析和保存。

### 3.2 `ChatAttachmentJobV1`

```ts
export type ChatAttachmentJobStatus = "queued" | "processing" | "ready" | "failed";
export type ChatAttachmentJobStage =
  | "queued"
  | "validating"
  | "parsing"
  | "persisting"
  | "ready"
  | "failed";

export interface ChatAttachmentJobV1 {
  schema_version: "chat-attachment-job.v1";
  job_id: string;
  session_id: string;
  status: ChatAttachmentJobStatus;
  stage: ChatAttachmentJobStage;
  progress: number;
  attachment_ref: string | null;
  error_code: string | null;
  created_at: string;
  updated_at: string;
  expires_at: string;
}
```

内部任务记录额外保存 `actor_id`、`client_correlation_id`、文件名、MIME、大小、SHA-256、deadline、worker lease 和 revision；这些字段不进入前端 DTO。

### 3.3 状态机与固定阶段进度

```text
queued(0)
  -> processing/validating(20)
  -> processing/parsing(60)
  -> processing/persisting(90)
  -> ready/ready(100, attachment_ref required)

任一非终态 -> failed/failed(last progress, safe error_code required)
```

- `ready` 和 `failed` 是不可逆终态；终态更新幂等。
- `attachment_ref` 在 `ready` 前必须为 `null`；`ready` 必须有值；`failed` 必须为 `null`。
- `progress` 是离散阶段值，前端在 processing 阶段显示阶段文案，不制造动画进度。
- 既有 `ATTACHMENT_*` 校验/解析错误码原样进入 `error_code`；未知异常只映射为 `ATTACHMENT_JOB_FAILED`，不得暴露异常文本。
- 新增安全错误码：`ATTACHMENT_JOB_CANCELLED`、`ATTACHMENT_JOB_TIMED_OUT`、`ATTACHMENT_JOB_INTERRUPTED`、`ATTACHMENT_JOB_CONFLICT`。
- 默认处理 deadline 为 120 秒，任务状态保留 24 小时。过期状态查询返回 404；创建任务时顺带清理过期任务及事件，已完成附件仍遵循现有会话生命周期。

### 3.4 幂等、取消与失败一致性

- multipart 增加必填 `client_correlation_id`，前端每次实际上传尝试生成一个 UUID。
- `(actor_id, session_id, client_correlation_id)` 唯一。同一 key 且文件名/MIME/大小/hash 相同，返回原 `job_id` 且不重复调度；不同 payload 返回 `409 ATTACHMENT_JOB_CONFLICT`。
- `GET` 只读状态，永不触发解析。
- `DELETE` 将 queued/processing 转为 failed/cancelled；对 failed 重复取消返回 204，对 ready 返回 409。
- 后台任务在每个阶段转换前检查任务仍存在、未取消且未超时。解析无法强制中断时，返回后必须再次检查，取消或超时的任务不得进入保存阶段。
- 如果附件已保存但 `ready` 状态提交失败，协调服务立即按同一 actor/session 删除该附件；job 仍为 failed，API 不返回引用。
- 会话删除通过 `chat_attachment_jobs.session_id -> chat_sessions.session_id ON DELETE CASCADE` 删除任务和事件。后台任务下一次阶段检查发现 job 不存在后停止。

---

## 4. 实施任务

### Task 3.1：固定基线与保护既有同步合同

**Files:**

- Test: `apps/api/app/tests/test_chat_attachments_v1.py`
- Test: `apps/web/src/api/chatAttachments.test.ts`
- Test: `apps/web/src/views/DialogueView.lifecycle.test.ts`
- Test: `apps/web/src/components/dialogue/DialogueComposer.test.ts`

**Step 1：记录实施起点**

运行 `git rev-parse --abbrev-ref HEAD`、`git rev-parse --short HEAD`，并对本任务目标文件运行限定路径的 `git status --short`。记录既有差异；只做局部补丁。

**Step 2：运行任务 3 基线小测**

```powershell
pytest -q --basetemp=.tmp-task3-baseline apps/api/app/tests/test_chat_attachments_v1.py
Set-Location apps/web
npm test -- src/api/chatAttachments.test.ts src/views/DialogueView.lifecycle.test.ts src/components/dialogue/DialogueComposer.test.ts
```

预期：现有同步上传、所有权、生命周期和组件边界通过。失败先记录，不能把既有失败归因于任务 3。

### Task 3.2：先发布版本化合同与共享类型

**Files:**

- Create: `docs/api/chat_attachment_job_v1.md`
- Create: `packages/shared-types/src/chat-attachments.ts`
- Modify: `packages/shared-types/src/index.ts`
- Modify: `apps/api/app/schemas/chat_attachments.py`
- Modify: `apps/web/src/types/chatAttachments.ts`
- Create/Test: `apps/api/app/tests/test_chat_attachment_job_contract_v1.py`

**Step 1：写失败的 DTO 不变量测试**

覆盖固定 schema version、合法 status/stage 组合、progress 0–100、ready 必须有 ref、非 ready 不得有 ref、failed 必须有安全 error code、时间带时区和 extra 字段拒绝。

```powershell
pytest -q apps/api/app/tests/test_chat_attachment_job_contract_v1.py
```

预期：因 DTO 尚不存在而失败。

**Step 2：实现最小合同**

- Python DTO 使用 frozen Pydantic 模型和 model validator。
- TypeScript 权威字段放在 `@enterprise-rag-v2/shared-types`；web 本地文件只重导出 API DTO，并保留 `ChatAttachmentDraft` 等界面状态。
- capability DTO 固定为 `{ upload_mode: "sync_v1" | "async_job_v1", poll_interval_ms: 750 }`。
- 合同文档写清端点、字段、状态转移、幂等、超时、取消、保留、安全错误、flag 与回滚。

**Step 3：复跑合同测试**

预期：通过；现有 `ChatAttachmentUploadResponse` 无字段或语义变化。

### Task 3.3：建立独立任务仓储与 Alembic 迁移

**Files:**

- Create: `apps/api/app/domain/context/chat_attachment_job.py`
- Create: `apps/api/app/infrastructure/persistence/sqlite_chat_attachment_job_store.py`
- Modify: `apps/api/app/infrastructure/persistence/tables.py`
- Create: `apps/api/alembic/versions/20260908_0036_chat_attachment_jobs.py`
- Modify: `apps/api/app/infrastructure/persistence/db.py`
- Create/Test: `apps/api/app/tests/test_chat_attachment_job_store.py`
- Create/Test: `apps/api/app/tests/test_chat_attachment_job_migration.py`
- Modify exact-head assertions only in:
  - `apps/api/app/tests/test_persistence_sqlite.py`
  - `apps/api/app/tests/test_owned_session_message_store.py`
  - `apps/api/app/tests/test_knowledge_base_release_migration.py`
  - `apps/api/app/tests/test_knowledge_base_backup_recovery.py`
  - `apps/api/app/tests/test_report_snapshot_integrity_migration.py`

**Step 1：写仓储失败测试**

覆盖 create/get 所有权隔离、幂等 replay 与 payload conflict、原子 claim/worker lease、合法状态转移、终态不可逆、事件与状态同事务写入、expired 清理、过期 lease 恢复和会话删除级联。未过期的其他 worker lease 不得被误判为中断。

**Step 2：写迁移失败测试**

从 `20260831_0035` 升级到新 head，验证 `chat_attachment_jobs` 和 `chat_attachment_job_events` 的唯一约束、check、index、FK/cascade；执行新 head -> 0035 -> 新 head 的空表 round trip。不得触碰真实 `data/app.db`。

**Step 3：实现领域记录、SQLite store 和迁移**

- `ChatAttachmentJobStore` 只管理任务元数据与事件，不保存文件 bytes。
- 所有 get/transition/delete 都要求 `actor_id + session_id`；裸 `job_id` 只允许后台恢复方法使用。
- 实施时重新执行 `alembic heads`。若 0035 已不是唯一 head，按真实 head 重编号，不制造迁移分叉。
- 更新 `_REQUIRED_ALEMBIC_REVISION` 和受影响的 exact-head 测试常量，不改历史迁移。

**Step 4：运行持久化小测**

```powershell
pytest -q --basetemp=.tmp-task3-store apps/api/app/tests/test_chat_attachment_job_store.py apps/api/app/tests/test_chat_attachment_job_migration.py apps/api/app/tests/test_database_revision_guard.py apps/api/app/tests/test_persistence_sqlite.py::test_alembic_empty_database_upgrade_head_adds_content_hash apps/api/app/tests/test_persistence_sqlite.py::test_alembic_existing_baseline_stamp_upgrade_adds_content_hash apps/api/app/tests/test_owned_session_message_store.py::test_owned_session_migration_roundtrip_preserves_legacy_rows
```

预期：通过，Alembic 仍只有一个 head。

### Task 3.4：复用同步处理并增加任务协调服务

**Files:**

- Modify: `apps/api/app/application/chat_attachment_service.py`
- Create: `apps/api/app/application/chat_attachment_job_service.py`
- Create/Test: `apps/api/app/tests/test_chat_attachment_job_service.py`
- Test: `apps/api/app/tests/test_chat_attachments_v1.py`

**Step 1：写失败的阶段与失败收敛测试**

覆盖成功依次报告 validating/parsing/persisting、同步 upload 不传 callback 时结果不变、取消/超时不保存、既有拒绝码进入 failed、未知异常收敛、保存后 ready 写失败清理附件，以及同一 job 只执行一次。

**Step 2：给现有 upload 增加可选阶段回调**

回调只在三个阶段边界调用，不移动解析器、不复制 `_validate_upload`、不改变同步返回 DTO。协调服务持有 `BoundedSemaphore(2)`；排队和处理共用 120 秒 deadline。

**Step 3：实现协调服务**

- `create_job` 计算 hash，用唯一 key 持久化 queued 记录，返回 `(job, created)`。
- `process_job` 获取并发额度并原子 claim worker lease，逐阶段续租和更新，调用现有 upload，最后提交 ready。
- `get_owned_job` 先处理 deadline，再返回安全状态。
- `cancel_owned_job` 按 V1 合同幂等取消。
- `recover_expired_jobs` 只收敛已过 deadline 或 worker lease 的任务；不得在多 worker 启动时把仍有效的其他 worker 任务标为失败，也不自动重跑。

**Step 4：运行服务小测**

```powershell
pytest -q --basetemp=.tmp-task3-service apps/api/app/tests/test_chat_attachment_job_service.py apps/api/app/tests/test_chat_attachments_v1.py
```

### Task 3.5：接入 API、容器和完整 feature flag

**Files:**

- Modify: `apps/api/app/api/chat_attachments.py`
- Modify: `apps/api/app/application/container.py`
- Modify: `apps/api/app/core/config.py`
- Modify: `.env`
- Modify: `.env.example`
- Modify: `apps/api/config/application.local.yaml`
- Modify: `apps/api/config/application.example.yaml`
- Create/Test: `apps/api/app/tests/test_chat_attachment_jobs_api.py`
- Modify/Test: `apps/api/app/tests/test_chat_attachments_v1.py`
- Modify/Test: `apps/api/app/tests/test_container_wiring.py`

**Step 1：写 API 和配置失败测试**

覆盖：

- capability 在 flag off/on 返回 sync/async，且先校验会话所有权。
- POST 返回 202 queued；idempotent replay 不重复 `BackgroundTasks.add_task`。
- GET/DELETE 对伪造 job、跨账号、跨会话均返回相同 404。
- ready 前 JSON 中 `attachment_ref=null`；failed 不可进入提问。
- flag off 时 jobs 端点 503，旧 POST 仍返回 201 ready。
- 配置默认 false；根 `.env` 和 local YAML 为 true；example 两处为 false；四处名称同步。
- async flag 依赖 `chat_attachments_v1=true` 和 SQLite，缺失条件时容器 fail closed。

**Step 2：接入新端点**

- POST 先 `_require_owned_session`，再读取上限 + 1 byte、持久化 job；只有新建 job 才注册后台任务。
- GET/DELETE 每次同时验证当前 actor、session 所有权和 job 所有权。
- capability 不返回内部 worker 数、配置细节或数据路径。
- 不修改现有同步路由装饰器、响应模型和状态码。

**Step 3：完成开关镜像**

新增 `FeatureFlags.chat_attachment_async_jobs: bool = False`，环境变量固定为 `FF_V2_CHAT_ATTACHMENT_ASYNC_JOBS`。四份配置上方写中文注释，说明依赖 chat attachments + SQLite、数据边界、关闭后恢复同步上传；修改 `.env` 后需要重启 API。

**Step 4：运行 API/配置小测**

```powershell
pytest -q --basetemp=.tmp-task3-api apps/api/app/tests/test_chat_attachment_jobs_api.py apps/api/app/tests/test_chat_attachments_v1.py apps/api/app/tests/test_container_wiring.py::test_chat_attachment_async_jobs_require_sqlite_and_base_attachment_capability
```

### Task 3.6：实现前端 API、阶段投影和受控轮询

**Files:**

- Modify: `apps/web/src/api/chatAttachments.ts`
- Modify/Test: `apps/web/src/api/chatAttachments.test.ts`
- Create: `apps/web/src/utils/chatAttachmentJobPresentation.ts`
- Create/Test: `apps/web/src/utils/chatAttachmentJobPresentation.test.ts`
- Modify: `apps/web/src/types/chatAttachments.ts`

**Step 1：写失败的 API 测试**

覆盖 capability 查询、异步 XHR 提交 202、字节进度最多 99、GET poll、DELETE cancel、AbortSignal、无效 JSON和 HTTP 错误。异步创建响应不能要求 `attachment_ref`。

**Step 2：实现 API 函数**

```ts
getChatAttachmentCapability(sessionId, apiKey, signal)
createChatAttachmentJob(sessionId, file, clientCorrelationId, options)
getChatAttachmentJob(sessionId, jobId, apiKey, signal)
cancelChatAttachmentJob(sessionId, jobId, apiKey)
```

保留 `uploadChatAttachment` 供 sync_v1 使用。只抽取一个小型内部 multipart/XHR helper 复用认证、abort、错误解析和 upload progress，不引入轮询库。

**Step 3：实现纯展示映射**

`chatAttachmentJobPresentation.ts` 只映射 stage/error_code 和钳制 progress，不保存状态、不发请求：

- validating：`上传完成，正在校验文件`
- parsing：`文件校验通过，正在解析内容`
- persisting：`解析完成，正在安全保存`
- ready：`附件已就绪`
- poll error：`无法获取处理状态，请刷新重试`

未知 error code 显示统一安全文案，不展示服务端 detail 或堆栈。

**Step 4：运行前端工具小测**

```powershell
Set-Location apps/web
npm test -- src/api/chatAttachments.test.ts src/utils/chatAttachmentJobPresentation.test.ts
```

### Task 3.7：接入 DialogueView 生命周期与 Composer 展示

**Files:**

- Modify: `apps/web/src/views/DialogueView.vue`
- Modify/Test: `apps/web/src/views/DialogueView.lifecycle.test.ts`
- Modify: `apps/web/src/components/dialogue/DialogueComposer.vue`
- Modify/Test: `apps/web/src/components/dialogue/DialogueComposer.test.ts`

**Step 1：扩展本地草稿状态**

`ChatAttachmentDraft.status` 增加 `processing`；增加可选 `jobId`、`stage`、`stageLabel`、`errorAction: "refresh" | "retry"`。文件对象保存在 `DialogueView` 私有 `Map<draftId, File>`，不得进入 Pinia、URL、日志或共享 DTO。

**Step 2：写生命周期失败测试**

覆盖：

- capability=sync 继续旧路径；async 使用 jobs 路径。
- 99% 后切换 processing 文案，固定阶段不伪造连续百分比。
- ready 才写 attachmentRef 并解锁提问；failed 永不写 ref。
- actor revision、session、组件卸载变化后停止轮询并忽略晚到响应。
- 手动移除会 abort poll 并 best-effort cancel；页面切换只停止本地 poll，不删除服务端任务。
- 连续 3 次 poll 网络失败停止自动轮询，保留 jobId 并提供“刷新状态”。
- 服务端 failed 可用原 File 发起新 correlation ID 的受控重试。
- polling 使用 750 ms 间隔且同一 job 同时最多一个 GET，不递归堆积 timer。

**Step 3：实现最小轮询控制**

- 继续复用 `captureWorkspaceRequest`、现有 controller、identity watcher 和 `onBeforeUnmount`。
- controller 同时控制上传和轮询；每次 await 后检查 actor revision、session、viewActive 和 abort。
- `attachmentUploadBusy` 与 Composer `canSubmit` 同时把 uploading/processing 视为未就绪。
- 切换账号/会话和卸载时清理 timer/controller/File Map；旧响应不能恢复文件名或 attachment ref。

**Step 4：更新可访问展示**

Composer 对 uploading 显示真实字节百分比，对 processing 显示服务端阶段文案，对 ready/error 保持现有语义；`aria-live` 分别播报“正在上传”“正在处理”“已就绪”“失败”。刷新/重试按钮要有明确 aria-label。

**Step 5：运行页面小测**

```powershell
Set-Location apps/web
npm test -- src/views/DialogueView.lifecycle.test.ts src/components/dialogue/DialogueComposer.test.ts
```

### Task 3.8：文档、最终定向验证与交接

**Files:**

- Modify: `docs/architecture/system_operating_guide.md`
- Modify: `docs/plans/2026-09-07-frontend-refactor-task-bundle.md`
- Modify: 本计划第 7 节执行记录

**Step 1：更新运行手册**

记录 sync/async 真实调用链、任务表和事件审计、所有权、deadline/restart 行为、flag 当前值、重启要求与回滚。不得把上传 job 描述为知识库入库或五层 `ExecutionPlan`。

**Step 2：运行后端最终小测**

```powershell
pytest -q --basetemp=.tmp-task3-final apps/api/app/tests/test_chat_attachment_job_contract_v1.py apps/api/app/tests/test_chat_attachment_job_store.py apps/api/app/tests/test_chat_attachment_job_migration.py apps/api/app/tests/test_chat_attachment_job_service.py apps/api/app/tests/test_chat_attachment_jobs_api.py apps/api/app/tests/test_chat_attachments_v1.py apps/api/app/tests/test_database_revision_guard.py
```

**Step 3：运行前端最终小测**

```powershell
Set-Location apps/web
npm test -- src/api/chatAttachments.test.ts src/utils/chatAttachmentJobPresentation.test.ts src/views/DialogueView.lifecycle.test.ts src/components/dialogue/DialogueComposer.test.ts
```

**Step 4：做三个手工功能检查**

只检查一个小 PDF、一张图片和一个签名错误文件：

1. 上传字节显示 0–99%；
2. 服务端处理显示 validating/parsing/persisting 文案；
3. ready 后才可提问，失败文件没有引用；
4. 切换会话后旧响应不污染新页面。

**Step 5：检查差异，不提交**

运行 `git diff --check` 和 `git status --short`。交接必须写“任务 3 定向测试通过”，不能写“全量回归通过”。

---

## 5. 小范围测试矩阵

| 风险 | 最小验证 |
|---|---|
| 同步兼容被破坏 | 旧 POST 仍 201 ready；flag off 前端走 sync_v1 |
| 伪造/越权 job | actor/session/job 三者不匹配统一 404 |
| ready 前引用泄漏 | DTO validator + API 响应断言 attachment_ref=null |
| 重复解析 | correlation 唯一约束 + replay 不重新 add_task |
| 非法状态跃迁 | store transition table tests |
| 取消/超时后仍保存 | parser 返回后 guard + 保存前 guard + cleanup test |
| 服务重启悬挂 | incomplete -> failed/interrupted recovery test |
| 会话删除竞态 | FK cascade + worker missing-job stop test |
| 页面晚到响应 | identity/session/unmount fake-timer tests |
| 假进度 | XHR 最大 99 + processing 仅阶段文案测试 |
| 配置遗漏 | FeatureFlags/.env/example/YAML 同步测试 |
| Alembic 分叉 | migration round trip + database revision guard |

## 6. 完成标准

- [x] 现有同步上传接口、响应和权限行为保持兼容。
- [x] 新 API 合同版本化，Python/共享 TS/web 类型字段一致。
- [x] job 和状态事件持久化，所有权、幂等和合法状态转移由仓储保证。
- [x] ready 前没有 attachment ref，failed/cancelled/timed-out job 不能进入提问。
- [x] 未完成 job 在 deadline/worker lease 到期后明确 failed，不静默重跑、不永久 processing，也不误伤其他活跃 worker。
- [x] 前端区分字节上传与服务端处理，不伪造连续进度。
- [x] 账号/会话切换、删除附件和卸载后没有晚到响应污染。
- [x] `FF_V2_CHAT_ATTACHMENT_ASYNC_JOBS` 默认 false，四份配置完整，关闭后恢复同步路径。
- [x] 任务 3 后端、前端和迁移定向测试通过。
- [x] 运行手册和执行记录更新；未运行的全量检查明确记录。
- [x] 未实现任务 4，未修改 SSE、五层问答合同或知识库 IngestionJob。
- [x] 未提交、合并或发布。

## 7. 执行记录（实施时填写）

| 项目 | 结果 |
|---|---|
| 分支 / HEAD / 既有目标文件差异 | `codex/security-remediation-20260905` / `5d2e685c`；保留任务 1、任务 2 及运行手册既有未提交改动，未 reset/clean |
| 后端基线 | 既有同步附件定向测试 19 passed |
| 前端基线 | 既有附件 API、页面生命周期、Composer 定向测试 15 passed |
| 合同与状态机 | 已完成 `chat-attachment-job.v1`、安全终态不变量、固定阶段进度、幂等与取消 |
| SQLite/Alembic | 新增 job/event 表；本地 `data/app.db` 已由 0035 升到 `20260908_0036` head |
| 服务/API/flag | 已完成 capability、202 create、read、cancel、两 worker 上限、120 秒 deadline、24 小时状态保留和同步回滚路径 |
| 前端轮询/生命周期 | 已区分 uploading/processing；750 ms 轮询；3 次网络失败停止并支持手工刷新；移除时 best-effort cancel |
| 手工小范围检查 | Alembic head 唯一；真实容器在本地开关开启时成功装配异步 job 服务 |
| 最终定向测试数量 | 后端 36 passed；前端 22 passed；Vue TypeScript 检查、定向 Ruff/ESLint 均通过 |
| 未运行的全量检查 | 全量 pytest、全量 Vitest、全项目构建、整套 evaluation |
| 未完成/负责人待决项 | 任务 3 范围内无；跨会话附件历史仍属于任务 4 |

## 8. 回滚方案

1. 将根 `.env` 的 `FF_V2_CHAT_ATTACHMENT_ASYNC_JOBS=false` 并重启 API；capability 返回 `sync_v1`，前端继续使用现有同步 POST。
2. 保留新任务表和已完成 job 记录，不在运行回滚时降级数据库；已 ready 附件继续按原 `attachment_ref` 使用。
3. 若必须代码回滚，先确认无运行中 job，再反向撤销本任务文件。仅在空任务表的受控环境中执行 Alembic downgrade；生产数据存在时禁止直接删表。
4. 重新运行 Task 3.1 的同步兼容小测，确认文字聊天和现有附件上传恢复。
5. 不删除任务 1/2 的未提交改动，不删除任务 4 以后可能补充的附件数据。

实施入口：读取本文后从 Task 3.1 开始，每个 checkpoint 验证后再进入下一步，不自动提交。若实施发现必须引入对象存储、跨会话目录、知识库 job 复用、SSE 变更或第二条问答编排链，停止扩展并另提 ADR/计划。
