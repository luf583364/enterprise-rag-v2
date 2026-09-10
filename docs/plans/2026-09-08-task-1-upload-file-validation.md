# 任务 1：附件与知识库文件预校验复用 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.
> Codex 执行时使用本地 `executing-plans` 技能，沿下面的检查点逐项推进。

**Goal:** 两个上传入口复用同一份前端文件校验；非法文件可见但不发送请求，知识库只重试预校验合格的失败项。

**Architecture:** 在前端 `utils` 内抽取无副作用的校验函数，页面保留各自的上传、队列与会话处理。前端仍是五层运行时之外的消费者；后端安全校验、上传 API 和契约保持原有职责。

**Tech Stack:** Vue 3、TypeScript、Vitest、Vite；沿用现有测试依赖。

---

## 1. 日期、授权与执行状态

- 编制日期：2026-09-07；计划执行日期：**2026-09-08（Asia/Shanghai）**。
- 来源：[系统渐进式重构任务包](./2026-09-07-frontend-refactor-task-bundle.md)的任务 1。
- 负责人最新要求：先形成具体计划，明天按计划执行任务 1。本轮仅修改计划文档，尚未修改实现或运行测试。
- 测试范围（负责人最新补充）：**仅做任务 1 的单功能、小范围定向测试**，覆盖共享校验、聊天上传入口、知识库队列与重试。不运行前端全量测试、后端全量 pytest 或整套 evaluation；不将全项目构建作为本任务验收前置条件。此要求优先于本计划此前的全量回归安排。
- 该要求覆盖原任务包对任务 1 的“禁止单独实施”排期限制；任务 2–6 仍保持待安排，不随任务 1 启动。
- 沿用任务包“不单独提交”的约束：任务 1 验收后交付工作区补丁与验证记录，不自动提交、合并或发布。
- 本文记录执行日期与顺序，不代表已设置自动唤醒；未约定具体自动启动时刻。

## 2. 2026-09-07 已核对的代码事实

| 位置（行号仅供定位，明天按符号重查） | 现状 | 本次动作 |
| --- | --- | --- |
| `apps/web/src/views/DialogueView.vue`：常量区、`handleFilesSelected`（约 269）、`validateAttachment`（约 522） | 页面内有后缀、大小规则；先校验，后准备会话 | 抽走规则，保持原有错误草稿和异步保护 |
| `apps/web/src/components/dialogue/DialogueComposer.vue`：`ACCEPTED_FILE_TYPES`、文件 input | 独立保存后缀与 PNG/JPEG/PDF MIME 提示 | 后缀来自共享常量；保留原有 MIME 选择提示 |
| `apps/web/src/views/KnowledgeView.vue`：`startUploadBatch`（约 833） | 所有文件直接进入 queued，再调用提交函数 | 每项先校验；失败项留在队列，只提交 queued |
| 同文件：`retryFailedUploads`（约 893）、重试按钮（约 1476） | 所有 failed 项均可重试 | 按共享校验筛选，按钮和处理函数共用同一结果 |
| 同文件：`uploadStats`、`uploadSummary`、`submitUploadItems` | 已有总数/失败统计、并发上限 3、知识库绑定和任务轮询 | 继续复用；确认本地失败也进入队列统计 |
| `apps/web/src/views/KnowledgeView.test.ts` | 主要读取源码做字符串断言 | 保留结构检查，另加真正调用页面函数的行为测试 |
| `apps/web/src/views/DialogueView.lifecycle.test.ts` | 已有真实 SFC setup + effectScope + fake 依赖的测试方式 | 复用测试方式，增加校验调用链断言 |

当前分支为 `codex/security-remediation-20260905`，工作区已有大量未提交改动；其中 `DialogueView.vue` 已修改，`DialogueView.lifecycle.test.ts` 尚未跟踪。明天必须重新确认，不能把这些既有工作当成任务 1 的新增内容，更不能覆盖或清理它们。

## 3. 固定范围与交付文件

**新增：**

- `apps/web/src/utils/uploadFileValidation.ts`
- `apps/web/src/utils/uploadFileValidation.test.ts`
- `apps/web/src/views/KnowledgeView.upload.test.ts`（隔离行为测试的 mocks，避免干扰现有源码检查）

**修改：**

- `apps/web/src/views/DialogueView.vue`
- `apps/web/src/components/dialogue/DialogueComposer.vue`
- `apps/web/src/views/KnowledgeView.vue`
- `apps/web/src/views/DialogueView.lifecycle.test.ts`
- `apps/web/src/components/dialogue/DialogueComposer.test.ts`
- `apps/web/src/views/KnowledgeView.test.ts`（仅更新受本次模板绑定影响的结构断言）
- 本计划、原任务包的任务 1 状态与验证记录。

**只读/回归：** `apps/web/src/views/DialogueView.test.ts`、`apps/web/src/utils/boundedBatch.ts` 及其测试、后端两份上传校验实现。

规则固定为八种后缀 `.png,.jpg,.jpeg,.pdf,.docx,.xlsx,.txt,.md`；大小上限为 `50 * 1024 * 1024` 字节，等于上限允许。校验按后缀 → 空文件 → 超限依次执行，保留现有中文文案，包括文案中的“50 MB”。本次不增加文件签名或 MIME 安全检查，这些仍由后端完成。

没有新增运行时能力，因此不新增 feature flag、不修改 `.env` 或 YAML 镜像，不调整 DTO、SSE、数据库、权限、存储与后端校验。不引入通用上传服务、可配置规则注册器、新依赖或新的队列状态。

## 4. 明天工作顺序

以下为工作量估计，包含单功能定向验证，约 **2.5–3.5 小时**。每个阶段的相关测试通过后再进入下一阶段，不自动扩大测试范围。

| 顺序 | 预计用时 | 可检查产物 |
| --- | --- | --- |
| A. 基线与改动保护 | 15–20 分钟 | 当日版本、已有差异、定向测试基线 |
| B. 共享校验模块 | 25–35 分钟 | 纯函数与边界测试 |
| C. 聊天入口迁移 | 25–35 分钟 | 会话保护不变，非法文件零上传 |
| D. 知识库队列与重试 | 60–90 分钟 | 混合队列、全非法、失败重试行为测试 |
| E. 功能验收与记录 | 20–30 分钟 | 定向测试结果、上传功能界面核验、交接记录 |

### A. 开工基线

1. 重读根目录 `AGENTS.md`、原任务包任务 1 与本计划；检查目标目录是否出现更具体的 `AGENTS.md`。
2. 检查分支、目标文件的已跟踪及未跟踪差异，记录 HEAD；为将要修改的已有文件保存当日工作区副本或补丁。备份以实际工作区为准，不能只保存相对 HEAD 的差异而漏掉未跟踪文件。
3. 在当前工作区做局部补丁，不为此切换现有分支，不执行 reset、clean、批量 checkout 或 stash。若有并行修改，编辑前重新读取目标片段。
4. 从仓库根目录运行现有相关测试，记录既有失败：

```powershell
npm --prefix apps/web test -- src/views/DialogueView.test.ts src/views/DialogueView.lifecycle.test.ts src/components/dialogue/DialogueComposer.test.ts src/views/KnowledgeView.test.ts src/utils/boundedBatch.test.ts
```

5. 记录上述定向测试结果，不运行全项目构建或全量测试基线。

预期：相关测试通过；若失败，保留命令、首个错误和涉及文件。仅修复本任务范围内的根因，范围外失败单独报告，不能标记为全绿。

### B. 固定共享规则，再抽取实现

**Files:** 新增 `apps/web/src/utils/uploadFileValidation.test.ts`、`apps/web/src/utils/uploadFileValidation.ts`。

1. 写纯函数测试，用 `{ name, size } as File` 构造最小输入，不分配 50 MiB 的真实内存，不模拟网络。
2. 覆盖下表，先运行新测试；预期因模块不存在而失败，不把环境错误当作预期失败。

| 输入 | 预期 |
| --- | --- |
| 八种后缀，每种 1 字节 | `null` |
| 大写、混合大小写后缀，例如 `a.PDF`、`a.JpEg` | `null` |
| 无后缀、末尾句点、`a.exe`、`a.pdf.exe` | `仅支持 PNG、JPG、PDF、DOCX、XLSX、TXT、MD` |
| `empty.txt`、0 字节 | `文件内容为空` |
| 合法后缀、恰好 50 MiB | `null` |
| 合法后缀、50 MiB + 1 字节 | `文件不能超过 50 MB` |
| `.exe` 且为空或超限 | 优先报告后缀错误 |
| `UPLOAD_FILE_ACCEPT` 按逗号拆分 | 恰好八个允许后缀，无重复 |

```powershell
npm --prefix apps/web test -- src/utils/uploadFileValidation.test.ts
```

3. 从现有校验函数抽取以下实现，保持后缀提取方式，不新增文件名规范化语义：

```ts
const SUPPORTED_UPLOAD_SUFFIX_LIST = [
  ".png", ".jpg", ".jpeg", ".pdf", ".docx", ".xlsx", ".txt", ".md",
];
const SUPPORTED_UPLOAD_SUFFIXES = new Set(SUPPORTED_UPLOAD_SUFFIX_LIST);
const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;

export const UPLOAD_FILE_ACCEPT = SUPPORTED_UPLOAD_SUFFIX_LIST.join(",");

export function validateUploadFile(file: File): string | null {
  const suffixIndex = file.name.lastIndexOf(".");
  const suffix = suffixIndex >= 0 ? file.name.slice(suffixIndex).toLowerCase() : "";
  if (!SUPPORTED_UPLOAD_SUFFIXES.has(suffix)) {
    return "仅支持 PNG、JPG、PDF、DOCX、XLSX、TXT、MD";
  }
  if (file.size === 0) return "文件内容为空";
  if (file.size > MAX_UPLOAD_BYTES) return "文件不能超过 50 MB";
  return null;
}
```

4. 重跑上述测试，预期全部通过。仅导出函数和 accept 常量，大小常量与集合保持模块内部可见。

### C. 接入聊天附件与选择器

**Files:** 修改 `DialogueView.vue`、`DialogueView.lifecycle.test.ts`、`DialogueComposer.vue`、`DialogueComposer.test.ts`，路径均见第 3 节。

1. 在现有 lifecycle 测试中增加两个实际调用 `handleFilesSelected` 的用例：全非法文件产生错误草稿、创建/持久化会话和上传调用均为 0；混合文件只上传合法项，非法项保留文件名与中文原因。mock 上传响应符合当前契约。
2. 先运行这些测试，固定原有行为基线；它们可以在抽取前通过，不强求人为制造失败。
3. `DialogueView.vue` 导入 `validateUploadFile`，替换调用，删除 `CHAT_ATTACHMENT_SUFFIXES`、`MAX_CHAT_ATTACHMENT_BYTES` 与 `validateAttachment`。保留中文学习注释、身份版本、当前会话检查及 late response 保护。
4. `DialogueComposer.vue` 导入 `UPLOAD_FILE_ACCEPT`。将原本手写后缀的常量替换为：

```ts
const ACCEPTED_FILE_TYPES =
  `${UPLOAD_FILE_ACCEPT},image/png,image/jpeg,application/pdf`;
```

这三个 MIME 值仅保留现有文件选择器提示；是否允许上传仍由共享函数按后缀与大小判断。组件继续把选择/拖拽文件交给页面，不自行过滤，否则非法文件会失去错误展示。

5. 组件测试确认选择器绑定共享后缀来源；重跑聊天相关测试与纯函数测试，特别检查切换账号/会话期间的现有回归。

```powershell
npm --prefix apps/web test -- src/utils/uploadFileValidation.test.ts src/views/DialogueView.test.ts src/views/DialogueView.lifecycle.test.ts src/components/dialogue/DialogueComposer.test.ts
```

### D. 接入知识库队列与重试

**Files:** 修改 `KnowledgeView.vue`、`KnowledgeView.test.ts`；新增 `KnowledgeView.upload.test.ts`，路径均见第 3 节。

1. 在独立行为测试文件里沿用聊天 lifecycle 的 `effectScope + SFC setup` 方式，替换 admin/auth store、路由与 API，禁止真实网络；为任务轮询返回已结束的测试任务，测试结束清理 effectScope 和计时器。避免引入 DOM 依赖或复制生产逻辑到测试中。
2. 先写用例并运行，确认当前实现会把非法文件发送到 `adminApi.uploadDocument`，从而让断言失败：

```powershell
npm --prefix apps/web test -- src/views/KnowledgeView.upload.test.ts
```

3. 导入 `validateUploadFile`、`UPLOAD_FILE_ACCEPT`。在 `files.map<UploadQueueItem>` 内每项只校验一次，并保持原有字段：

```ts
const error = validateUploadFile(file);
return {
  id: `upload-${Date.now()}-${(uploadSequence += 1)}`,
  kbId, file, company,
  status: error ? "failed" : "queued",
  jobId: null,
  error,
};
```

4. 保持现有当前知识库队列替换方式，调用改为 `await submitUploadItems(items.filter((item) => item.status === "queued"))`。空数组沿用提交函数的早返回，不上传、不刷新列表、不进入轮询；失败项继续保留在队列。沿用现有来源公司字段处理。
5. 在 `uploadQueue` 后新增一个派生结果，供重试按钮与处理函数共同使用：

```ts
const retryableUploadItems = computed(() =>
  uploadQueue.value.filter(
    (item) => item.status === "failed" && validateUploadFile(item.file) === null,
  ),
);
```

6. `retryFailedUploads` 保留 `uploading` 保护，先快照 `const failedItems = [...retryableUploadItems.value]`，再更新这些项为 queued、清空这些项的错误并提交。按钮条件改为 `retryableUploadItems.length && !uploading`。全非法时即使直接调用处理函数也不会上传。
7. 知识库 input 改为 `:accept="UPLOAD_FILE_ACCEPT"`；保持选择与拖拽都进入 `startUploadBatch`。
8. 以下行为测试逐一通过后，更新受影响的源码结构断言：

| 场景 | 必须断言的结果 |
| --- | --- |
| 合法 + 不支持后缀 + 空文件 + 超限文件混选 | 每个文件都在队列；只有合法文件到达上传 API；错误逐项准确 |
| 全部非法 | API 调用为 0、无 queued/uploading 残留、重试集合为空、可清空记录 |
| 合法文件上传 API 拒绝 + 本地校验失败 | 只重试前者；原文件、公司与知识库参数保留；后者错误不被清空 |
| 再次上传成功 | 从 failed 进入 submitted 并绑定返回的 jobId；沿用后续任务展示 |
| 合法后缀但后端拒绝内容/MIME | 展示后端错误，不能被当成上传成功 |
| 选择与拖拽同一组文件 | 两条入口得到相同校验与请求筛选结果 |
| 切换知识库后重试 | 只选择当前 `uploadQueue` 中的可重试项，不能把另一知识库的文件发往当前库 |
| 队列摘要 | 总数包含本地非法文件；已提交与失败数量准确；不宣称所有文件处理完成 |

这里的“重试”沿用当前队列对上传 API 失败的定义。已返回 jobId、随后在入库轮询中失败的任务仍走原有任务处理流程，本次不扩展为自动重新上传。

```powershell
npm --prefix apps/web test -- src/utils/uploadFileValidation.test.ts src/views/KnowledgeView.test.ts src/views/KnowledgeView.upload.test.ts src/utils/boundedBatch.test.ts
```

### E. 单功能验收与交接

1. 汇总 B–D 的定向测试结果。若通过后没有代码变动，不重复运行；若最终整理改动影响了调用链，只重跑下面涉及任务 1 的测试文件。禁止使用不带文件范围的 `npm test`：

```powershell
npm --prefix apps/web test -- src/utils/uploadFileValidation.test.ts src/views/DialogueView.test.ts src/views/DialogueView.lifecycle.test.ts src/components/dialogue/DialogueComposer.test.ts src/views/KnowledgeView.test.ts src/views/KnowledgeView.upload.test.ts src/utils/boundedBatch.test.ts
git diff --check
```

2. 在可用的本地测试环境核验两页的选择和拖拽：合法文本、不支持后缀、空文本混选；核对错误展示、队列摘要、重试按钮与请求记录。使用测试知识库和测试会话；界面或服务不可用时明确记录“未验证”，不能以源码检查替代已完成的界面验收。
3. 审查本次增量：仅一份前端校验规则、无原有生命周期保护丢失、无上传 API 参数变化、无并发上限变化、无新增跨层依赖；保留后端校验独立性。
4. 更新本计划的完成记录与原任务包任务 1 状态；任务 2–6 不推进。
5. 按负责人最新要求，以本功能定向测试和上传流程核验作为本任务验收依据，不追加全量回归作为收尾条件。交接明确写“任务 1 定向测试通过”，不声称全仓库回归通过。未来独立安排的提交、合并或发布验证不属于本次执行计划。

## 5. 完成标准与回滚

- [x] 一个共享纯函数承载全部后缀与大小判断，原页面重复实现已删除。
- [x] 两个选择器均引用共享后缀来源；聊天原有 MIME 提示保留。
- [x] 非法文件可见、中文错误准确、没有上传请求。
- [x] 合法文件走原流程，知识库仅重试预校验通过的失败项。
- [x] 共享校验、聊天上传及相关生命周期、知识库队列与重试的定向测试通过。
- [ ] 实际界面验证未运行：按负责人限定的小范围测试范围，仅执行 Vitest 定向验证。
- [x] 已有未提交改动完整保留；没有提交、合并、发布或推进其余任务。

回滚时，以开工保存的工作区版本为参照，反向撤销本次具体代码片段；仅在确认新增文件全部属于本任务且无其他调用者后移除它们。禁止将整份 `DialogueView.vue` 恢复到 HEAD，避免丢失今天已有的修复。回滚后仅运行 A 阶段相关定向测试。无需后端重启或配置切换；开发环境由 Vite 更新，部署另行安排。

## 6. 执行记录（2026-09-08）

| 项目 | 结果 |
| --- | --- |
| 开工分支 / HEAD / 工作区备份 | `codex/security-remediation-20260905` / `3d6a2ec7`；在既有脏工作区内局部修改，未清理或覆盖既有改动 |
| 原有定向测试基线 | 5 文件、55 测试通过 |
| B：共享规则 | 新增 `uploadFileValidation.ts`；8 种后缀、大小写、空文件、50 MiB 边界与超限均有纯函数测试 |
| C：聊天迁移 | `DialogueView` 改用共享函数；选择器后缀来自同一来源；非法文件不创建会话、不上传 |
| D：知识库迁移 | 入队前校验；非法项保留为 failed；只提交 queued；只重试仍通过预校验的 failed 项 |
| 任务 1 定向测试结果 | 6 文件、70 测试通过：`npm --prefix apps/web test -- src/utils/uploadFileValidation.test.ts src/views/DialogueView.test.ts src/views/DialogueView.lifecycle.test.ts src/components/dialogue/DialogueComposer.test.ts src/views/KnowledgeView.test.ts src/utils/boundedBatch.test.ts` |
| 界面与请求记录核验 | 未运行；负责人限定为单功能 Vitest 定向测试，未启动本地服务或执行手工上传 |
| 既有失败、环境限制、范围调整 | 无测试失败；未运行全量测试、构建、后端 pytest 或 evaluation |
| 实际改动文件 / 未完成项 | 见第 3 节；任务 2–6 未启动；未提交、合并或发布 |

任务 1 的代码与定向测试已完成；如需手工上传验证或后续提交，另行安排，不扩展任务 2–6。
