# 系统渐进式重构任务包 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 先登记已经确认的局部重构候选，等待负责人补齐后续任务后，再按同一批次逐项实现和验证。

**Architecture:** 每项任务沿现有真实调用链确定复用边界，遵循 `Query Routing -> Execution -> Evidence -> Analysis -> Delivery`。任务 1 只抽取前端纯校验规则；其余任务分别收敛记忆、附件处理与存储、路由和执行规划，保持身份、会话、数据授权及证据治理。各任务单独定义契约和回滚，不因登记在同一批次而获得跨模块实施授权。

**Tech Stack:** Vue 3、TypeScript、Vitest、Vite；Python、FastAPI、Pydantic、pytest；LangGraph 为任务 6 的目标编排适配器，版本与接入批次实施前确定。

---

## 执行状态

- 当前状态：任务 1 已于 2026-09-08 完成代码与小范围定向测试，未提交；任务 2 已于 2026-09-08 按独立计划完成实施与定向测试，未提交；任务 3 已于 2026-09-08 按独立计划完成实施与小范围定向测试，未提交；任务 4 已于 2026-09-08 完成实施、附件目录回填与小范围定向验证，未提交；任务 5 已于 2026-09-08 完成路由收敛与 181 个去重定向测试，未提交；任务 6 已于 2026-09-08 部分实施：固定宏观适配和真实执行进度已接线，动态组合待业务样例与合同，未提交。
- 已登记：任务 1–6。任务 5 为「Query Routing 收口」，任务 6 为「Execution 受控动态规划」。
- 2026-09-07 更新：按负责人最新要求，优化后的 Execution 方案二顺延为任务 6；任务 5 保留原有路由重构方向。
- 开始条件：各任务按负责人逐项安排执行；任务 1–5 已按后续指令实施，任务 6 已按“执行任务 6”启动，具体完成和待完成边界见独立计划。
- 任务 1 的具体步骤、代码核对补充、验证与回滚见 [任务 1：2026-09-08 执行计划](./2026-09-08-task-1-upload-file-validation.md)。任务 1 仍不单独提交。
- 任务 1 测试范围按负责人最新补充：仅做该功能的小范围定向测试，不运行全量回归，不将全项目构建作为任务 1 的验收前置条件。
- 2026-09-08 更新：任务 2 已按 [Query Routing 短期记忆模块收敛计划](./2026-09-08-task-2-query-routing-memory-context.md) 完成。实施只增加 `ContextPacket` 显式版本、边界测试和现状文档；长期记忆保留为 Proposed ADR。仅运行任务 2 定向测试，未运行全量回归。
- 2026-09-08 更新：任务 3 已按 [聊天附件异步处理进度契约计划](./2026-09-08-task-3-chat-attachment-async-jobs.md) 完成。同步上传回滚路径保持可用；新增独立 SQLite job/事件、版本化 API、前端阶段轮询与生命周期保护。本次只运行任务 3 定向测试，未运行全量回归。
- 2026-09-08 更新：任务 4 已按 [聊天附件目录与“我的附件”执行计划](E:/TraeWorkStation/enterprise-rag-v2/docs/plans/2026-09-08-task-4-chat-attachment-asset-catalog.md) 完成。目录只汇总现存自有会话，首版支持查找、预览、下载、删除，跨会话提问留待后续。SQLite 已升级到 0037，回填 23 个附件，原有 81 个文件未改动；本地 `FF_V2_CHAT_ATTACHMENT_CATALOG=true`。后端 67、前端 28 个去重定向用例及单页合成浏览器检查通过，未运行全量回归，未提交。
- 2026-09-08 更新：任务 6 已按[固定计划与受控动态规划执行计划](./2026-09-08-task-6-controlled-execution-planning.md) 部分实施。固定知识问答可选择 LangGraph/Current；知识问答、附件全文和定向检索有协商进度、真实节点和终态保护。152 个后端、62 个前端去重定向用例及单页合成浏览器检查通过，未全量回归。两个实际开关本地设为 true、示例 false，未重启 API。复用已安装 LangGraph 1.0.4，未安装/升级依赖；动态 Planner、组合合同和新版补充计划尚未实施，不能标记整个任务完成。

## 方案比较

1. **推荐：抽取前端纯校验模块，由两个页面调用。** 改动局限在前端，能统一后缀、大小上限和提示；附件与知识库仍保留各自的上传流程。
2. **由后端接口动态下发上传规则。** 可以让跨语言配置更集中，但会新增 API 合同、加载状态和失败降级，当前两个入口规则固定，没有足够收益。
3. **在知识库页面复制一份校验。** 改动最少，但会继续产生两个规则来源，后续修改容易不一致，不采用。

## 任务 1：复用附件与知识库的前端文件预校验

### 已核对现状

- 聊天附件在 `apps/web/src/views/DialogueView.vue` 内定义并调用 `validateAttachment(file)`。
- 知识库上传入口位于 `apps/web/src/views/KnowledgeView.vue` 的 `startUploadBatch(files)`，当前没有调用同等的前端校验；文件选择器只有静态 `accept` 提示，拖拽文件不会受它约束。
- 两个入口当前允许 `.png`、`.jpg`、`.jpeg`、`.pdf`、`.docx`、`.xlsx`、`.txt`、`.md`，上限为 50 MiB。
- 后端必须继续校验。知识库使用 `apps/api/app/api/upload_security.py`；聊天附件使用 `apps/api/app/application/chat_attachment_service.py`，后者还检查文件签名。两者错误合同和安全职责不同，本任务不合并后端实现。

### 目标行为

- 两个前端入口只从一个模块读取允许后缀和 50 MiB 上限。
- 大小写后缀均可接受。
- 无后缀、不支持的后缀、空文件和超过 50 MiB 的文件返回现有中文错误。
- 聊天附件保持现有行为：不合规文件加入编辑区并显示错误，合规文件继续上传。
- 知识库保持批量队列：不合规文件在队列内标记失败并显示原因，仅提交合规文件。
- 知识库的“重试失败项”只重试校验合格但网络或服务端处理失败的文件。
- 后端仍执行最终校验，前端结果不能作为安全授权或可信事实。

### 不在任务范围内

- 不合并聊天附件与知识库的上传 API、会话、权限、存储或处理任务。
- 不改变允许的格式、50 MiB 上限、SSE、DTO 或后端错误合同。
- 不新增 feature flag；这是现有行为的规则复用，没有新增运行时能力。
- 不修改 `data/legacy_backup/`，不接触数据库或派生索引。

### Task 1.1：先固定共享校验规则

**Files:**

- Create: `apps/web/src/utils/uploadFileValidation.test.ts`

**Step 1: 写失败测试**

覆盖以下输入：八种允许后缀、后缀大小写、无后缀、`.exe`、0 字节、恰好 50 MiB、超过 50 MiB。测试只构造最小 `File` 形状，不发请求。

```ts
expect(validateUploadFile(file("manual.PDF", 1))).toBeNull();
expect(validateUploadFile(file("manual.exe", 1))).toBe("仅支持 PNG、JPG、PDF、DOCX、XLSX、TXT、MD");
expect(validateUploadFile(file("empty.txt", 0))).toBe("文件内容为空");
expect(validateUploadFile(file("large.pdf", 50 * 1024 * 1024 + 1))).toBe("文件不能超过 50 MB");
```

**Step 2: 确认测试先失败**

Run: `cd apps/web && npm test -- src/utils/uploadFileValidation.test.ts`

Expected: FAIL，原因是共享模块或导出函数尚不存在。

### Task 1.2：创建纯校验模块

**Files:**

- Create: `apps/web/src/utils/uploadFileValidation.ts`
- Test: `apps/web/src/utils/uploadFileValidation.test.ts`

**Step 1: 实现唯一前端规则来源**

模块内部保存后缀表和大小上限，只公开页面真正需要的接口：

```ts
export const UPLOAD_FILE_ACCEPT = SUPPORTED_UPLOAD_SUFFIX_LIST.join(",");

export function validateUploadFile(file: File): string | null {
  // 按后缀、空文件、大小上限依次校验；成功返回 null。
}
```

后缀集合与大小常量不对外公开，避免调用方绕过函数重新组合规则。

**Step 2: 运行纯函数测试**

Run: `cd apps/web && npm test -- src/utils/uploadFileValidation.test.ts`

Expected: PASS。

### Task 1.3：迁移聊天附件调用方

**Files:**

- Modify: `apps/web/src/views/DialogueView.vue`，当前 `handleFilesSelected` 与文件末尾 `validateAttachment`
- Test: `apps/web/src/views/DialogueView.test.ts`
- Test: `apps/web/src/views/DialogueView.lifecycle.test.ts`

**Step 1: 替换局部实现**

- 导入 `validateUploadFile`。
- 将 `validateAttachment(file)` 调用替换为 `validateUploadFile(file)`。
- 删除页面内的后缀集合、大小常量和 `validateAttachment`。
- 保留 `handleFilesSelected` 的中文学习注释、异步会话保护和现有错误草稿行为。

**Step 2: 验证聊天附件行为**

Run: `cd apps/web && npm test -- src/utils/uploadFileValidation.test.ts src/views/DialogueView.test.ts src/views/DialogueView.lifecycle.test.ts`

Expected: PASS；不合规文件不会创建会话或发起上传。

### Task 1.4：迁移知识库上传调用方

**Files:**

- Modify: `apps/web/src/views/KnowledgeView.vue`，当前 `startUploadBatch`、`retryFailedUploads` 和上传 `<input>`
- Modify: `apps/web/src/views/KnowledgeView.test.ts`

**Step 1: 在队列创建前调用共享校验**

每个文件仍生成独立队列项：校验成功为 `queued`；校验失败为 `failed` 并保存错误信息。调用 `submitUploadItems` 时只传入 `queued` 项。

**Step 2: 保持重试语义准确**

“重试失败项”只选择 `status === "failed"` 且再次调用 `validateUploadFile(file)` 返回 `null` 的文件。若队列中只有格式或大小错误，不显示可执行的重试按钮。

**Step 3: 统一文件选择器提示**

将静态 `accept` 改为绑定 `UPLOAD_FILE_ACCEPT`，避免第三份后缀列表。

**Step 4: 验证知识库队列**

测试至少证明：合法与非法文件混选时两者都显示在队列中，只有合法文件进入提交函数；非法文件保留对应错误；服务端失败的合法文件仍可重试。

Run: `cd apps/web && npm test -- src/utils/uploadFileValidation.test.ts src/views/KnowledgeView.test.ts`

Expected: PASS。

### Task 1.5：批次验证与审查

**Files:**

- Verify only; no additional production files unless测试暴露真实缺口。

**Step 1: 确认单功能验证范围**

仅验证共享文件校验、聊天上传入口、知识库队列与失败重试。按 2026-09-08 执行计划中的定向命令运行，不执行全量回归或全项目构建。

**Step 2: 相关前端回归**

Run: `cd apps/web && npm test -- src/utils/uploadFileValidation.test.ts src/views/KnowledgeView.test.ts src/views/DialogueView.test.ts src/views/DialogueView.lifecycle.test.ts`

Expected: 全部通过。

**Step 3: 人工核对**

- 在聊天附件和知识库页面分别选择与拖拽一个合法文件、一个不支持文件和一个空文件。
- 确认错误显示在正确的页面状态中，合法文件仍按原链路上传。
- 确认后端拒绝仍能显示为服务端失败，没有被前端校验吞掉。

**Step 4: 批次完成时再提交**

本任务当前不单独提交。负责人确认全部任务完成且回归门禁通过后，再按最终批次范围组织提交。

## 任务 2：将会话短期记忆收敛为 Query Routing 内的明确模块

### 已登记的架构结论

短期记忆应当有清晰模块边界，便于维护和为未来能力留出受控扩展点；但它不是新的运行时第六层，也不能成为让 Retrieval、Evidence、Analysis 或前端绕过 Query Routing 的公共数据库入口。

当前已有可复用基础：`SessionMessageService` 负责服务端会话单写和归属隔离，`domain/context/window.py` 负责最近完整轮次窗口，`domain/context/working_memory.py` 负责相关性选择和预算，`domain/context/tool.py` 负责把这些结果组装为上下文。任务的方向是收敛并明确这些职责，不平行新建第二套 memory store。

### 目标边界

```text
认证账号 + 当前服务端会话
          ↓
Query Routing 内的 Memory Context 模块（本轮唯一读取）
          ├─ 服务端会话历史
          ├─ 短期记忆窗口、相关性选择与预算
          └─ 有版本和选择原因的 ContextPacket
                    ↓
Execution / Evidence / Analysis / Delivery 只消费 ContextPacket，不再读取记忆库
```

未来长期记忆不能直接接入本模块的存储实现。它需要另行决定业务语义、用户同意、可见范围、保留期限、删除权、纠错机制、加密和审计，再经 ADR 确认后作为同一 Memory Context 模块的受控 provider 接入。

### 不在任务范围内

- 不新增跨会话或跨账号记忆。
- 不保存模型自行推断的“用户事实”。
- 不让长期记忆影响账号、角色、授权范围、业务槽位或证据结论。
- 不在没有 ADR、特性开关、迁移与删除策略前写入新的长期记忆表。

### Task 2.1：先建立短期记忆模块边界与回归基线

**Files:**

- Inspect/Modify: `apps/api/app/application/server_memory_service.py`
- Inspect/Modify: `apps/api/app/application/session_message_service.py`
- Inspect/Modify: `apps/api/app/domain/context/window.py`
- Inspect/Modify: `apps/api/app/domain/context/working_memory.py`
- Inspect/Modify: `apps/api/app/domain/context/tool.py`
- Test: `apps/api/app/tests/test_server_memory_primary.py`
- Test: `apps/api/app/tests/test_chat_memory_compatibility.py`
- Test: `apps/api/app/tests/test_context_assembly_v1.py`

**Step 1: 写边界测试**

证明每个请求只经 Query Routing 读取一次本会话历史；下游只收到已选择的上下文，不可直接传入 session store 或读取完整历史。覆盖账号隔离、会话隔离、并发回合、失败回合和 5 轮窗口。

**Step 2: 再决定是否需要移动文件**

若现有 `domain/context` 已能表达模块边界，只补齐协议、命名和测试；不为了“模块化”复制 `ServerMemoryService` 或创建新包。只有确认当前调用路径重复或跨层泄漏时，才做最小重构。

### Task 2.2：为未来长期记忆准备 ADR，不实现存储

**Files:**

- Create: `docs/decisions/YYYY-MM-DD-long-term-memory-boundary-v1.md`
- Modify: `docs/api/query_envelope_v1.md`，仅在 ADR 通过后变更合同

**Step 1: 负责人先定义业务语义**

明确“长期记忆”具体记什么：用户明确要求保存的偏好、跨会话任务状态，或别的业务事实。每类数据分别定义写入触发、授权主体、TTL、查看/修改/删除入口和审计要求。

**Step 2: ADR 决定 Provider 合同**

候选接口只能向 Query Routing 输出带来源、版本、授权结果和删除状态的候选记忆；由 Query Routing 决定是否进入 `ContextPacket`。接口不得把原始数据库会话或全量用户资料交给下游。

**Step 3: 获得负责人批准后才拆分实施任务**

若涉及新持久化、合同或两层边界变更，必须补齐 `FF_V2_*` 配置镜像、迁移、保留/删除测试、账号撤权测试与回滚方案。

## 任务 3：聊天附件异步处理进度契约

### 已核对的现状

- 当前 `POST /api/chat/attachments` 会等待服务端完成文件校验、文本/图片解析、清单生成和保存后，才一次性返回 `attachment_ref`；响应中的 `status` 固定为 `ready`。
- 前端 `XMLHttpRequest.upload.progress` 只能得知浏览器正在发送的字节数。字节全部发出后，服务端仍可能正在处理文件，所以前端将这一段最高显示为 99%，只在拿到成功响应后显示 100%。
- 知识库上传已经具有独立的 `IngestionJob` 和轮询查询能力，但其 `uploaded → parsing → chunked → indexed → ready` 状态机属于知识库入库流程，不能直接作为聊天附件的 DTO 或存储实现。

### 目标行为

```text
浏览器文件字节上传（0–99%）
        ↓
服务端持久化“聊天附件处理任务”并返回 job_id（202）
        ↓
前端按 job_id 查询：待处理 → 校验 → 解析 → 保存 → ready / failed
        ↓
仅在 ready 时获得 attachment_ref，并允许该附件进入提问请求
```

- 前端在 99% 后明确显示“上传完成，正在校验/解析/保存”，不得伪造没有服务端依据的连续百分比。
- 服务端进度是可审计的阶段进度：每一状态转换均可追踪，终态只能是 `ready` 或 `failed`；失败必须带安全错误码，不能让前端将失败附件作为可提问资源。
- 每次查询任务、读取最终附件都必须校验同一 `actor_id + session_id` 归属；切换账号、会话或页面失活后，旧任务响应不得修改当前页面。

### 不在任务范围内

- 不复用知识库的 `IngestionJob`、知识库向量集合或知识库发布流程。
- 不改变当前附件格式、大小上限、会话归属或提问时的 `attachment_ref` 权限校验。
- 不在本任务中实施跨会话附件归档；该能力单列为任务 4。

### Task 3.1：先确定并发布版本化 API 契约

**Files:**

- Create: `docs/api/chat_attachment_job_v1.md`
- Modify: `apps/api/app/schemas/chat_attachments.py`
- Modify: `packages/shared-types/` 中对应聊天附件契约
- Modify: `apps/web/src/types/chatAttachments.ts`

**Step 1：定义独立任务 DTO 与状态机**

- 定义 `ChatAttachmentJobV1`：`job_id`、`session_id`、`status`、`stage`、`progress`、安全 `error_code`、`created_at`、`updated_at`，以及仅在 `ready` 时存在的 `attachment_ref`。
- 状态至少覆盖 `queued`、`validating`、`parsing`、`persisting`、`ready`、`failed`；状态转移、阶段百分比、取消/超时、重试和保留期必须在契约中写明。
- 新增版本化提交与查询端点，不静默替换现有同步上传接口；旧客户端继续按旧契约工作，避免违反“静默合约变更禁止”原则。

**Step 2：先写契约和隔离测试**

- 证明只有任务所属账号和会话可以读取任务；伪造 `job_id`、不同账号或不同会话均不得读到状态或附件引用。
- 证明 `ready` 前没有 `attachment_ref`，`failed` 后不能进入聊天提问，重复查询不会重复解析或生成多个附件。

### Task 3.2：服务端任务执行与持久化

**Files:**

- Create: 聊天附件任务领域模型、仓储协议与 Alembic 迁移（文件名实施时确定）
- Modify: `apps/api/app/api/chat_attachments.py`
- Modify: `apps/api/app/application/chat_attachment_service.py`
- Modify: `apps/api/app/application/container.py`
- Test: `apps/api/app/tests/test_chat_attachments_v1.py` 及新增任务接口测试

**Step 1：将同步处理拆为受控阶段**

- 接收原文件后先创建归属已绑定的任务；后台处理只能访问该任务获授的附件范围。
- 校验、解析和保存阶段分别写入持久化状态；任何异常收敛为 `failed`，保留安全错误码和审计信息。
- 同一任务必须幂等；账号撤销、会话删除、超时或服务重启后的恢复/清理语义在实现前写入契约。

**Step 2：通过特性开关灰度接入**

- 新能力使用默认关闭的 `FF_V2_CHAT_ATTACHMENT_ASYNC_JOBS`，完整同步 `.env`、`.env.example`、两份 YAML 镜像和测试。
- 关闭开关时保持当前同步上传路径、SSE 事件和附件权限行为；开启后只由新前端调用版本化任务端点。

### Task 3.3：前端阶段展示与轮询边界

**Files:**

- Modify: `apps/web/src/api/chatAttachments.ts`
- Modify: `apps/web/src/types/chatAttachments.ts`
- Modify: `apps/web/src/views/DialogueView.vue`
- Create/Test: 聊天附件阶段展示工具及 `DialogueView` 生命周期回归测试

**Step 1：保留真实字节上传，追加服务端阶段展示**

- `XMLHttpRequest` 仍负责 0–99% 的字节上传；拿到 `job_id` 后停止把 99% 当作“上传中”，改按服务端 `stage` 显示处理中。
- 复用知识库的纯展示原则（状态标签、终态判断、百分比钳制），但为聊天附件定义独立输入类型和文案，不能导入知识库业务类型。

**Step 2：保证页面状态安全**

- 延续 `captureWorkspaceRequest`、`AbortController` 和身份版本校验；账号/会话切换、组件卸载、手动删除附件时终止轮询并忽略旧响应。
- 轮询失败要显示“无法获取处理状态”，不能误标为附件可用；超时后提供受控重试或刷新入口。

### Task 3.4：验证与回滚

- 前端：任务 DTO 解析、阶段展示、`ready/failed` 边界、账号/会话切换和取消轮询测试。
- 后端：状态机、幂等、所有权隔离、失败恢复、会话删除清理和开关启用/关闭测试。
- 运行受影响的 `vitest`、`pytest`、合约兼容测试；手工上传 PDF、图片和解析失败文件，核对“上传中 → 处理中 → 可提问/失败”。
- 回滚方式：关闭 `FF_V2_CHAT_ATTACHMENT_ASYNC_JOBS`，前端继续调用既有同步接口；已完成附件仍按现有 `attachment_ref` 使用。

## 任务 4：聊天附件统一归档、可替换存储与用户历史回溯

**执行状态（2026-09-08）：** 已完成业务代码、迁移回填与定向验收，未提交。实际文件、任务 3 衔接、删除一致性、测试与回滚记录见 [任务 4 执行计划第 9 节](E:/TraeWorkStation/enterprise-rag-v2/docs/plans/2026-09-08-task-4-chat-attachment-asset-catalog.md)。

### 已核对的现状

- 账号、会话和聊天消息位于 SQLite；它们并不保存聊天附件的原始文件。
- 当前 `FileChatAttachmentStore` 将每个附件的原文件、提取文本、分析清单、元数据和 `retrieval_index.json` 存放在 `data/chat_attachments/<attachment_ref>/`。
- `ChatAttachmentStore` 已经是领域协议，并且所有读写均带 `actor_id + session_id` 校验，适合作为后续替换的起点。
- 附件检索向量当前存放在附件自己的 `retrieval_index.json`，由嵌入模型指纹和会话归属哈希绑定；它不等同于知识库使用的通用向量库。
- 当前删除会话会尝试删除该会话的附件。负责人已确认保留这一生命周期：“历史回溯”仅指汇总现存会话的附件，不保留已删除会话的文件；实施需补齐撤权与物理清理失败的恢复机制。

### 目标边界

```text
用户附件目录（按 actor_id 查询、授权和审计）
        ├── 附件目录元数据：关系数据库，可按用户/会话/时间/状态检索
        ├── 原始文件：BlobStorage 协议，当前文件系统实现，未来可替换对象存储
        ├── 提取文本与分析清单：受控派生内容
        └── 附件检索索引：独立 IndexStore 协议，绑定附件版本、归属和嵌入指纹
```

- `attachment_ref` 是稳定的附件身份；原文件存放位置只是可替换实现细节，不能泄漏到聊天 DTO 或前端。
- 用户历史列表只能返回当前用户现存会话内被授权查看的附件元数据；查找、预览、下载、删除逐次校验归属和范围。重新处理、跨会话用于提问不纳入首版，既有提问保持原会话绑定。
- 聊天附件和知识库文档可共享底层 BlobStorage 技术，但不得共享所有权模型、向量集合或权限判断。

### Task 4.1：记录已确认归档业务语义

- 已确认：用户删除附件或删除来源会话后，撤销访问并清理原文件、文本、清单和索引；清理失败必须可重试，不能重新公开文件。
- 已确认：附件中心汇总当前账号的现存会话，首版只支持查找、预览、下载、删除；跨会话复用、重新处理、批量删除和恢复留到后续。
- 账号停用/归档/永久清除沿用现有身份生命周期和引用检查，不自行增加附件保留期、总容量配额、对象存储或扫描服务。
- 将已确认结论写入 ADR；未来新增隐私、成本、地域、保留期限等政策时另行决策，不将这些未来事项作为本次最小方案的待确认阻塞。

### Task 4.2：定义持久化与目录契约，暂不迁移数据

**Files:**

- Create: [附件存储边界 ADR（拟建）](E:/TraeWorkStation/enterprise-rag-v2/docs/decisions/2026-09-08-chat-attachment-asset-boundary-v1.md)
- Create/Modify: 附件目录、BlobStorage、AttachmentIndexStore 的领域协议与 DTO
- Modify: `packages/shared-types/` 与 `docs/api/` 中批准的用户附件目录契约

**Step 1：分离三类职责**

- `AttachmentCatalogRepository` 只负责附件元数据、用户/会话关联、生命周期状态和查询索引。
- `AttachmentBlobStore` 只负责原文件与受控派生文件的写入、读取、删除和完整性校验；先提供文件系统适配器，再根据 ADR 接入对象存储适配器。
- `AttachmentIndexStore` 只负责可重建的检索索引，必须保存附件版本、清单哈希、嵌入指纹和 owner/session 绑定；失效时重建，不能作为原文件唯一副本。

**Step 2：定义迁移、审计与回滚**

- 设计从现有 `data/chat_attachments/` 读取并回填目录元数据的可重复迁移，保留校验清单和失败隔离；不复制知识库派生索引。
- 新能力启用前必须具备特性开关、受授权约束的旧文件兼容读取、按用户数据删除测试、会话删除与访问撤销测试；关闭开关不得绕过撤权标记，也不得因数据库失败而直接读磁盘。

### Task 4.3：按已批准语义实现用户附件中心

- 提供分页的“我的附件”查询接口和前端入口，按当前账号过滤，展示名称、大小、上传时间、来源会话、处理状态和可用操作。
- 用户查看、下载、删除均走附件目录与授权检查；页面不接受前端传来的存储路径、其他用户 ID 或未验证附件引用。首版不提供重新处理。
- `attachment_ref` 保持稳定并绑定原会话；按已批准策略，删除会话后附件撤权并清理，不进入历史列表。

### Task 4.4：验证与运行门槛

- 仅做任务 4 小范围定向测试，不运行全量回归。覆盖跨账号、跨会话、删除、撤权、迁移重复执行、原文件丢失、索引过期、存储提供方不可用和回滚路径；提供方故障使用 fake，不要求首版接入对象存储。
- 每个存储提供方通过同一组仓储协议测试；原文件、元数据和派生索引的一致性必须可审计。
- 在 ADR、API 契约、迁移说明和系统运行手册更新完成前，不启用历史附件中心。

## 任务 5：按方案 2 分批收口 Query Routing

### 独立执行计划与完成记录（2026-09-08）

- 已按负责人后续“执行任务 5”指令完成 [任务 5：Query Routing 分批收敛执行计划](./2026-09-08-task-5-query-routing-consolidation.md)，实际边界调整与测试记录见该计划第 9 节。
- 计划分为调用/合同核对、主聊天重复旧路由清理、GoalRoutingService 等价拆分、Execution 解析接入、business/DB 的 LF 选择与授权版本迁移、兼容清理和交付六批。
- **只安排当前批次涉及功能的小范围定向测试，不运行全量回归。** 测试命令、开关、回滚、完成门槛和待决事项见独立计划。
- 以最新工作区为准：附件及 fixed-E0 已有原生路径，优先复用；LF 迁移必须保持授权版本闭合。旧端点外部使用情况未确认前保留，通用 hybrid 新闭环归任务 6。
- 完成重复旧路由清理、候选/执行选择拆分、同一校验实现的 GoalExecutionResolver 与旧适配投影、LF 源版本等价迁移及无效 LoRA 配置清理。181 个去重定向 pytest 节点、Ruff 和新增 TS 合同单文件检查通过，未跑全量回归。
- 本地 `FF_V2_GOAL_EXECUTION_RESOLUTION_V1=true`，示例默认 false；重启 API 后读取新配置，本轮未重启现有服务、未改应用数据库、未提交。

### 已确认决策

- 负责人已选择“方案 2：分批收口新 Router”。
- 保留当前五层运行时架构 `Query Routing -> Execution -> Evidence -> Analysis -> Delivery`，保留已生效的 `QueryEnvelope`、`ContextPacket`、Goal、`AuthorizedScopeGrant` 和 `RoutePlan` 正式契约。
- 当前问题属于迁移未完全收口：新 `RoutePlan` 已是顶层决策真值，但旧 `decide_route`、`WorkspaceIntentRouter`、`MainHierarchicalRouter`、`LegacyExecutionIntentAdapter` 和 `doc/db/chat/hybrid/business` 执行标签仍以兼容、观测、独立旧入口或未使用预留的形式并存。
- LoRA Router 从未接入 V2 运行主链；现有 `router_lora` 配置没有运行时消费者。后续必须明确删除历史配置，或将模型作为只产出不可执行 `UnderstandingCandidate` 的受控 provider，不能恢复模型直接覆盖 RoutePlan 的旧设计。

### 收口目标

- 明确唯一的 Query Routing 入口和权威输出，旧路由只能在有期限、有观测、有回滚的迁移边界内存在。
- 将当前体量过大的 `GoalRoutingService` 按语义候选、确定性裁决、Goal 构造、授权收口等职责拆分，保持确定性业务槽位和权限优先级不变。
- 将 LF 查询 ID、数据来源、指标执行方式和输出形状等执行选择移出 Query Routing，由 Execution 的正式能力解析边界消费 `RoutePlan + ScopeGrant` 后决定。
- 分能力替换 `LegacyExecutionIntentAdapter`，最终由正式 Execution 解析器直接消费 Goal；文档、附件、业务、DB、复合请求逐项迁移，不进行一次性重写。
- 在兼容期保留现有 SSE、Citation、账号/会话隔离、Oracle 只读边界、知识库授权和回滚能力；旧 `RouteEvent.route` 如仍被前端消费，只能作为兼容投影，不能重新成为路由真值。

### 当前已知能力缺口

- 新 Goal 仍需同时适配旧五路由映射，扩展成本高；部分复合 Goal 因无法映射而被拒绝。
- 通用 `hybrid` 仍为 `LEGACY_COMPATIBILITY`，尚未完成统一的 Execution、Evidence、Analysis、Delivery 闭环。
- 独立 `/api/workspace/route` 和若干 Router 服务仍存在，但不属于当前 Vue 普通聊天主链，容易形成第二入口或误导维护者。
- 旧 `decide_route` 在有效 RoutePlan 存在时仍会额外计算，虽然不能覆盖正式计划，但增加重复判断和误接线风险。
- 当前回归测试能证明既有行为稳定，尚不能替代真实业务表达、复合问题和新能力的冻结路由评测集。

### 实施约束

- 登记阶段原先只确认方向；2026-09-08 已按负责人要求展开并执行独立计划，当前实施事实与兼容保留范围以其第 9 节为准。
- 启动时必须先重新核对真实调用者、当前开关、最新契约和工作区改动，再确定旧入口下线方式、LoRA 配置去留、能力迁移顺序及每批验收门槛。
- 每批只收口一个明确边界，保留可验证回滚；不得同时重写 Router 与全部 Execution，不得用新特性开关绕过授权、数据范围、证据验证或审计。
- 在移除任何旧路由、旧端点或兼容字段前，必须具备调用方检索、契约兼容测试、冻结路由样本、启用/关闭路径和人工回归证据。

### 实施前按独立计划核验的规划项

- 哪些旧 Router/端点可以直接退役，哪些仍有外部调用方需要迁移期。
- LoRA 配置是彻底删除，还是未来作为 `SemanticUnderstander` provider 重新立项。
- `conversation -> document -> attachment -> business/db -> hybrid` 的实际迁移顺序及每一项的回滚点。
- 正式 Execution 能力解析契约、RouteEvent 兼容期限，以及 Router 准确率和复合 Goal 的负责人验收指标。

## 任务 6：Execution 优化方案二——固定计划与受控动态规划共用唯一执行主链

2026-09-08 已按负责人要求编写并开始实施[独立执行计划](./2026-09-08-task-6-controlled-execution-planning.md)，下文保留目标方向与边界，实际完成情况以该计划第 9 节和[执行报告](../reports/2026-09-08-task-6-execution-baseline.md)为准。固定知识问答的 LangGraph 适配及知识/附件进度已实现、定向通过，API 未重启；动态 Planner、多 Skill 组合与新版补充仍待业务样例及正式合同。原计划中的目标不能当作已经上线的能力。

### 已确认方向与预期收益

- 采用「方案一作为性能基础，方案二作为目标」：明确且有审核模板的任务直接编译执行；需要组合多个能力的任务由单个 Execution Planner 提出计划，再由服务端校验。
- 第一版以已审核、版本固定的内置 E0 只读 Skills 为范围；建立可长期迭代的能力复用机制，按真实需求增加流程组合，不将每个函数包装成 Skill。
- LangGraph 用于应用层阶段流转和条件边，现有 PlanExecutor 继续唯一负责工具 DAG 的调度、调用预算、超时与取消。
- 目标是提高复杂任务完成率、减少无效调用并提供真实任务进度；不承诺引入 Planner/LangGraph 后必然提速。简单请求避免新增规划模型调用。
- 独立计划已列出文件级步骤、候选 DTO 与开关名称；固定宏观适配及进度合同已实施，首批动态组合、PlanDraft 和组合预算仍待具体业务样例与合同落实。

### 当前基础与目标能力必须区分

- 可复用基础：`ExecutionPlan`、`PlanValidator`、`PlanExecutor`、`ExecutionResultBatch`、`domain/skill_runtime` 的 Manifest/Catalog/授权快照、固定 E0 编译路径、`DeltaReplanner` 及 `TaskProgressViewV1`。
- 现有 Skill 契约主要覆盖固定内置 E0 路径和被动 Resolver Shadow，不能把它描述为已经支持通用动态多 Skill 计划。
- 2026-09-08 代码核对：附件全文原生路径已调用 ExecutionEvidenceOrchestrator；当前 DeltaReplanner 最多一次，且只从原计划选择节点，不能生成新方法或改写输入。
- 动态规划、候选组合、新版 Evidence 驱动补充计划与 LangGraph 接线属于目标能力；保留现有 V1 delta 限制，不为允许新节点而放松旧校验。启动时重新核对代码、真实入口、有效配置与门禁，避免重复建设。

### 目标流程

```text
Query Routing：用户目标 + ContextPacket + RoutePlan + ScopeGrant
    ↓
Execution：从已授权目录按 Goal 筛选候选
    ├─ 已审核模板可覆盖 → 固定计划编译
    └─ 需要组合且已开放动态路径 → Planner 提出版本化 PlanDraft
                                      ↓
                         服务端验证 Skill、依赖、输入与授权
    ↓
统一校验并绑定 ExecutionPlan
    ↓
唯一 PlanExecutor → 受控 Tool → ExecutionResultBatch
    ↓
Evidence：来源、覆盖度、冲突与充分性
    ├─ 足够 / 无法补充 → Analysis → Delivery
    └─ 允许补充 → 类型化缺口 → 编排器交回 Execution
                                ↓
                     剩余预算内生成计划新版本并重新校验
```

- 模板是否覆盖取决于 Goal、所需输入与证据要求，不能单靠问题长短或一条关键词判断；不得额外建立顶层 Router。
- Planner 只建议已授权 Skill 的使用与组合；真实能力、数据资源和执行参数由服务器按批准契约绑定。模型不得提供可直接执行的代码、SQL、凭据、权限或调度器入口。
- 当前 SkillSelectionCandidate 不具有通用参数或计划提交权；新增 PlanDraft 概念需要独立版本化契约，不静默扩大旧 DTO 的信任边界。
- 计划必须验证 Skill 精确版本、依赖无环、输入输出兼容、Evidence Requirement 覆盖、资源子集和预算；每次修订生成新版本并保留修订原因。
- 工具不生成最终业务结论。Evidence 检查资料与来源，Analysis 完成总结/对比/解释并验证，Delivery 组织展示和引用。

### 性能与可用性优化

- 基线先测上传解析、规划、工具执行、Evidence、Analysis 和 Delivery 各阶段耗时，定位实际瓶颈；上传前处理与问答时延分别统计。
- 单份 PDF 总结优先复用已有固定全文能力；同一请求不重复读取会话记忆，也不重复解析已准备好的附件。
- 无依赖节点允许在共享资源和并发上限内并行；有依赖的任务遵循 DAG，不靠提示词要求模型自行保证顺序。
- 如基线证明切分重复开销显著，再复用同文件内容、解析器、清单与切分配置版本的派生产物。缓存与引用保留数据隔离，每次读取仍检查当前权限；不无条件缓存模型答案。
- 模型规划、工具调用和补充规划共享请求预算。首次规划一次、最多补充一次仅为首版候选，真实截止时间、调用数、token/费用和并发上限需实测后确定并由代码执行。
- 技术性重试与证据缺口重规划分别计数并统一记账；不得让框架、SDK、Skill 和 Tool 各自无界重试。授权失败、绑定不一致等控制失败终止，不能转向更宽范围。
- 没有合法计划时返回明确的澄清、不可用或拒绝原因；动态路径失败后的行为写入契约，不静默转入旧路径。

### Todo 与进度的唯一事实来源

- 模型生成的 Todo 只代表计划草案；真正可执行步骤来自已验证的 ExecutionPlan。
- TaskProgressViewV1 当前仅有四个阶段，没有节点列表及明确的失败/取消状态。复用其事实投影原则与现有执行 trace，另立 V2 节点进度契约；不静默扩大 V1 枚举。
- 完成状态由实际节点结果确认，模型不能通过 write_todos 自行宣告成功。工具执行完毕与最终答案通过核验分别展示。
- 前端通过 Delivery/传输适配消费安全进度，维持账号、会话、消息和请求绑定；计划修订显示变化，旧响应不能修改新会话。
- 与任务 3 的上传处理进度可复用纯展示组件，但两者任务身份、状态机与业务契约保持明确；不把上传字节百分比当成问答完成度。

### LangGraph 与 Skill 的接入边界

- LangGraph 包装现有阶段服务，只推进阶段、条件分支和有界补充流程；其 execution 节点调用现有执行入口，不绕过 PlanExecutor 再直接调用 Tools。
- 领域 DTO 不导入 LangGraph/LangChain 类型。普通 Graph State 仅保存安全引用、版本/哈希、生命周期、预算投影与错误码，不保存完整问题、PDF 文本、Evidence 正文、SQL 或凭据。
- 若首批需要持久化恢复，必须先定义受控存储、会话绑定、幂等、撤权和过期检查；Checkpoint 不等同于聊天历史或长期记忆。恢复时不能直接复用已失效的授权。
- Skill 目录先按权限过滤，再按 Goal 筛选，仅向 Planner 暴露相关安全元数据；按需读取已审核声明，不把全量技能说明塞进提示词。
- 基础 Tool/Capability 一次适配、多流程复用；Skill 增长以实际用例为依据，维护版本、效果评测、停用与回滚。目录选择失败不得扩权搜索。
- 首版不接入第三方 Skill 动态下载、目录扫描、热加载、任意 Shell/网络、自由多 Agent 循环、业务写操作或长期自主任务。未来第三方能力沿既有供应链 ADR 单独评审，原始 SKILL.md 不作为生产可执行授权。

### 开源参考与适配范围

以下为 2026-09-07 对话核对的参考入口，不代表已引入依赖；实施时固定审核版本/commit，并复核代码、许可证和依赖。

| 参考 | 借鉴内容 | 适配原则 |
| --- | --- | --- |
| [LangGraph 工作流](https://docs.langchain.com/oss/python/langgraph/workflows-agents) | 固定/动态流程、状态与条件边 | 应用层适配，工具 DAG 仍归现有执行器 |
| [TodoListMiddleware](https://github.com/langchain-ai/langchain/blob/master/libs/langchain_v1/langchain/agents/middleware/todo.py) | 计划草案和任务展示 | Todo 不等于执行命令或成功凭证 |
| [Deep Agents Skills](https://docs.langchain.com/oss/python/deepagents/skills) | 元数据发现、按需加载、能力复用 | 仅加载项目审核的受控声明，不启用原始技能代码 |
| [Deep Agents Text-to-SQL 示例](https://github.com/langchain-ai/deepagents/tree/main/examples/text-to-sql-agent) | 工作流与工具组合 | 不复制直接数据库访问或 Agent 直接生成最终答案的路径 |
| [Deep Research 示例](https://github.com/langchain-ai/deepagents/tree/main/examples/deep_research) | 拆分思路、补充与停止条件 | 提示词中的次数限制须变为服务端硬约束；子 Agent 留待后续需求 |
| [agent-service-toolkit](https://github.com/JoshuaC215/agent-service-toolkit) | FastAPI 生命周期、异步和流式接线 | 适配既有 /api/chat 和 SSE，不创建平行公共入口 |

### 首批场景与验收原则

- 简单基线：单份 PDF 全文总结。固定计划无新增 Planner 调用，完整经过 Evidence/Analysis/Delivery。
- 组合候选：对比两份已授权附件；进阶候选为附件加已授权制度知识库。只有正式 RoutePlan/ScopeGrant 和各能力都支持该组合才纳入首批，否则返回能力边界而非伪造授权。
- 控制测试：跨账号/会话、外来 Skill、非法或过期版本、计划篡改、非法依赖、超预算、撤权、文档提示注入诱导扩权时拒绝相应数据/工具调用。
- 运行测试：独立节点并行、依赖失败、取消、超时、部分结果、有限补充、计划修订与 Todo 状态一致；任何恢复路径另外覆盖重放、重复执行和授权失效。
- 质量与性能分开验收：相同冻结样本上的 Goal/计划正确性、证据覆盖、结论支持率和任务完成率；分阶段 p50/p95 时延、模型/token 成本、工具次数与取消响应。阈值由负责人在基线后确定，不预设“提升百分比”。
- 框架接线与动态 Planner 分批验证，使性能或质量变化可归因；不得同时重写全部 Router、Execution、Evidence 和前端协议。
- 新能力必须有默认关闭的类型化 FF_V2_*、真实运行边界、根 .env 中文说明、.env.example 与两份 YAML 镜像、启用/关闭测试；本次不添加或启用开关。
- SSE/DTO 有变化时按仓库要求同步合同、共享类型、前端事件与解析器及回归用例。持久化变更必须有 Alembic 迁移。
- 启动时先完成相关 ADR 和边界评审，再拆文件级实施批次；关闭新能力恢复已验证固定路径，已开始任务的排空/终止与版本兼容语义一并定义。

### 与其他任务的关系及启动入口

- 任务 5 先明确目标链路的唯一 RoutePlan/ScopeGrant 交接点，任务 6 从一个边界明确的场景开始；无需等全部历史路由都迁移完，但不可绕过仍未支持的 Goal/Scope。
- 复用任务 2 的单次 ContextPacket；上传准备归任务 3，附件保存和回溯归任务 4；本任务不提前改变它们的业务语义。
- 现有权威参考：`docs/api/enterprise_skill_runtime_v1.md`、`docs/api/attachment_full_text_analysis_v1.md`、`docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`、`docs/decisions/2026-09-01-skill-capability-tool-separation-v1.md`、`docs/decisions/2026-09-01-third-party-skill-marketplace-deferred-v1.md`。
- 代码核对入口：`apps/api/app/domain/skill_runtime/`、`domain/agent_run/execution_plan.py`、`plan_validator.py`、`delta_replanner.py`、`task_progress.py`；`apps/api/app/application/plan_executor.py`、`current_five_layer_runtime.py`、`current_orchestration_runtime.py`、`attachment_full_text_primary_runtime.py` 和 `container.py`。
- 独立计划已按上述边界安排八批实施，首版默认不做持久化 checkpoint 或跨进程恢复；首批 Goal/Skill 组合、正式 PlanDraft、补充计划、进度与预算仍需在对应批次形成受审阅合同。测试限定为受影响功能，不运行全量回归。

## 后续任务登记区

后续发现使用统一格式追加：现象、真实调用入口、影响范围、预期行为、非目标、涉及文件、测试证据、回滚方式。新增任务不得因为与任务 1 同批而扩大任务 1 的上传、权限或数据边界。
