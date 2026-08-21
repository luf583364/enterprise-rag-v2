# 知识库版本、Release 与请求快照同步实施计划

> **治理更新（2026-08-21）：** 本计划中的 Gate 0.5 已完成：五层 ADR 是当前正式主链，
> 根 `AGENTS.md`、README 和运行手册已同步。计划中保留的四层冲突问题只记录当时的
> 前置审计，不应再被解释为当前架构仍待确定。

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.
>
> **For Codex:** 每次只执行一个 Batch 或一个明确的子批；使用“实现子代理 + 独立只读评审子代理”，由主代理完成集成与 Gate。每批结束后必须停止，等待 Owner 明确要求继续。

**Goal:** 在不改变现有五层职责、不建立第二条编排主链的前提下，为知识库建立不可变文档修订、内容版本、索引产物、知识库 Release、原子激活、请求级版本固定、实时安全复核以及 Evidence/Citation 可验证来源链。

**Architecture:** 知识库增删改通过控制面发布流水线生成新版本；正式请求在 `ScopeGrant` 之后、Execution 资源选择之前，一次性捕获授权知识库 Release 快照。选库、正式检索、Evidence 和 Citation 全程使用同一组快照引用，同时在读取前、Evidence 准入前和 Delivery 前重新校验当前权限、tombstone 与紧急下线状态。

**Tech Stack:** Python 3.11、FastAPI、Pydantic v2、SQLAlchemy、Alembic、SQLite、现有 VectorStore/Embedding 适配器、Vue 3/TypeScript、pytest、ruff、vitest。

---

## 1. 实施结论

本任务不适合建立一套平行的“新版知识库系统”。推荐采用增量演进方案：

1. 扩展现有 `KnowledgeBase`，不创建第二套知识库身份。
2. 将现有 `IndexVersionRegistry` 演进为 Release 可绑定的文档索引产物，不创建平行索引版本体系。
3. 将现有 `file_id` 在 Owner 确认后迁移为稳定的逻辑文档身份；内容更新创建新的 `revision_id`，不覆盖旧原文。
4. 新增知识库专属 Release，明确区别于应用运行版本的 `release_id` 和实体字典 Release。
5. 请求级知识库快照是 Execution Artifact，不复用现有全局 `RuntimeSnapshot`，也不默认新增数据库主表。
6. Feature Flag 关闭时完整保留旧路径；开启后任一版本解析失败必须 fail-closed，不能静默回退到 `kb_default` 或无版本旧路径。
7. 自动测试只使用 Fake Adapter，不调用真实 GLM-5.1、Embedding-3 或客户业务数据。

不采用的方案：

- 新建一条独立 Release/RAG 主链：会形成双真相源和重复编排。
- 原地覆盖文档、集合或 Release：无法保证历史请求、Citation 和回滚可复现。
- 立即重构为 LangGraph：不属于本任务，且会扩大风险面。
- 用 Shadow、Comparison、Canary 双跑：Owner 已明确退役，不得恢复。

## 2. 当前已确认的复用边界

| 目标概念 | 现有实现 | 计划处理 |
|---|---|---|
| 知识库身份 | `KnowledgeBase` / `KnowledgeBaseRow` / `SqliteKnowledgeRegistry` | 增量扩展 `active_release_id`、`row_version`、`emergency_disabled`、`updated_at` |
| 文档身份 | `IngestionJob.file_id` / `IngestionJobRow.file_id` | Owner 确认后将现有 `file_id` 作为稳定 `document_id`；任务与文档身份解耦 |
| 文档原文 | `FileStore` 按 `kb_id/file_id` 保存 | 增加不可变、revision-specific 的内容寻址存储；禁止覆盖旧 Revision |
| 索引版本 | `IndexVersionRow` / `IndexVersionRegistry` | 扩展为可绑定 `content_version_id`、manifest 与构建身份的文档索引产物 |
| 索引构建 | `IndexRebuildService` / `IngestionIndexPublisher` | 复用构建、验证和向量适配器；激活改由 KB Release 服务统一完成 |
| 自动选库 | `AuthorizedResourceRoutingService` / `AuthorizedResourceCatalog` | 在 ScopeGrant 之后接入授权快照；保留现有 auto/scoped/all_authorized 合同 |
| 正式检索 | `RetrievalPlanner` / `RetrievalService` / `AnswerService` | Flag-on 时显式传递 pinned index binding，禁止再次解析 active index |
| 应用运行快照 | `RuntimeSnapshotProvider` / `RuntimeRef.release_id` | 保持现有应用版本语义，不用于表达 KB Release |
| Evidence 来源 | `EvidenceItem.index_version` / `SourceProvenance` | 增加知识库专属 lineage，不重定义全局 runtime release |
| 原子切换范式 | Entity Registry 的 SQLite CAS、审计与回滚 | 复用事务模式，不复用其全局单指针或同名 Release 实体 |

## 3. 开始实施前的硬性决策门

Batch 0 的审计文档必须把以下问题列给 Owner，并获得书面结论。任一项未确认，不进入 Batch 1：

1. 正式主链是否以五层 ADR 为准，以及根 `AGENTS.md`、`README.md` 中残留的四层表述如何治理。
2. `file_id` 是否冻结为稳定 `document_id`，既有行如何回填和兼容。
3. Release 是否采用“不可变版本引用和 manifest + 可变活动指针 + ActivationEvent”的推荐结构。
4. 表格事实是否属于 KnowledgeBaseRelease；若暂不版本化，snapshot 路径必须拒绝 table-fact 结果。
5. ProfileIndex 使用跨库共享画像索引，还是在授权候选内使用 SQLite 保存的画像向量。不能为每个 KB 建一个无法跨库召回的画像集合。
6. 现有知识库是逐库迁移还是一次性迁移；同一请求遇到“已迁移库 + 旧库”时采用何种明确兼容语义。
7. 文件重命名是否属于需要创建新 ContentVersion 的版本化元数据变更。
8. 原始 Revision、历史 Release、Citation 复现、回滚窗口和合规硬删除的保留周期。
9. 当前是否单租户；若不是，tenant/workspace 的权威持久化字段是什么。
10. 公开 Citation 是否需要向前端展示版本号。默认建议保持旧 Citation 展示兼容，完整版本链留在服务端 CitationCatalog/Evidence 中，通过 `evidence_id` 验证。
11. 知识库数量、文档规模、最大构建时间、请求快照大小、RPO 和 RTO。
12. 哪些现有 KB 满足 baseline 导入条件；禁止根据 KB 名称自动生成并发布业务画像。

### 治理 Gate 0.5

Batch 0 完成后单独处理治理冲突，不与运行时代码混在同一批：

- Owner 确认五层 ADR 的权威性与 Shadow 退役结论。
- 由 Owner 授权后再修订根治理文件或冲突文档；未授权前只在审计报告中记录。
- 确认当前 `feature/entity-registry-v1` 分支和未提交学习文档如何处置，再创建短期实施分支；建议名称为 `codex/batch-knowledge-base-release-snapshot`。

## 4. 子代理执行协议

每个子批使用以下固定流程：

1. 主代理运行 `git status --short --branch`，记录并保护用户已有改动。
2. 主代理给实现子代理一个边界明确、文件互斥的任务；实现子代理不得提交代码。
3. 实现子代理先写失败测试，运行并确认失败原因，再做最小实现。
4. 实现结束后，启动新的只读评审子代理检查架构边界、安全、兼容性和遗漏测试。
5. 主代理只处理评审确认的问题，运行本批定向测试和统一 Gate。
6. 主代理按工作单规定报告八项结果，然后停止：
   - 修改文件
   - 新增或变化的合同
   - 数据库变化
   - 兼容性处理
   - 测试命令
   - 测试结果
   - 未解决风险
   - 建议 commit message
7. 只有 Owner 明确回复“继续 Batch X/子批 X”后才进入下一批。

共享热点文件不得并行编辑，包括：

- `apps/api/app/infrastructure/persistence/tables.py`
- Alembic revision
- `apps/api/app/application/container.py`
- `apps/api/app/core/config.py`
- SSE/shared-types 合同文件

仅 Batch 3A 文档索引适配器和 Batch 3B 画像索引适配器在合同冻结、文件完全互斥后允许并行。

## 5. 总批次路线

| 批次 | 主题 | 是否接真实流量 | 主要出口 |
|---|---|---:|---|
| Batch 0 | 只读事实审计与 Owner Gate | 否 | 唯一审计文档，经 Owner 确认 |
| Batch 1 | 合同、状态机与持久化骨架 | 否 | 可回滚 migration、不可变约束、store 测试 |
| Batch 2 | Revision、ContentVersion、ChangeJob、tombstone | 仅管理写路径，Flag 控制 | 增删改不覆盖历史、任务可恢复 |
| Batch 3 | 索引产物、画像产物、Release Builder/Validator | 否 | 候选 Release 可验证，active 不变 |
| Batch 4 | CAS 激活、回滚与 baseline 引导 | 控制面 | 原子切换和可审计回滚 |
| Batch 5 | Execution 请求快照固定 | 是，Flag 控制 | 同一请求全程固定同一 Release |
| Batch 6 | 实时安全与 Evidence/Citation 来源闭包 | 是，Flag 控制 | 撤权/下线即时生效，来源可验证 |
| Batch 7 | 运维、保留、GC、最终验收 | 运维面 | 可查询、重试、回滚、清理和恢复 |

---

## Batch 0：只读事实审计与 Owner Gate

### 目标

只依据真实代码、调用方、数据库和测试生成事实审计；不修改运行时代码、数据库模型或 migration。

### 子批和子代理

- **0A-1 持久化/摄取审计代理：** KB、文档上传/替换/删除、Blob、IngestionJob、索引、表格事实、Alembic 和本地 schema drift。
- **0A-2 运行时/权限审计代理：** ScopeGrant、自动选库、正式检索、当前 active index 二次解析、RBAC、实时安全复核。
- **0A-3 合同/证据/测试审计代理：** 五层 State、ToolResult、Evidence、Citation、Delivery、SSE、Trace、现有 gate。
- **0B 主代理：** 合并为唯一审计文档；子代理不得分别创建报告文件。

### 文件

新增且仅新增：

- `docs/architecture/knowledge_base_release_snapshot_audit.md`

### 审计文档必须包含

- 精确文件路径、类名、函数名与真实调用链。
- 每个现有符号的当前职责、目标职责及“复用/修改/新增”结论。
- 数据库 migration 影响、当前 Alembic head/current 和 `create_all()` 绕过 migration 的风险。
- 现有 API、SSE、shared-types、multi-KB 合同的兼容要求。
- Batch 1–7 的实际候选文件和测试矩阵。
- 不可从代码推断的业务语义和本计划第 3 节全部 Owner 决策。

### 只读检查

```powershell
git status --short --branch
cd apps/api
alembic heads
alembic history --verbose
alembic current
pytest app/tests/test_stable_index_rebuild.py app/tests/test_gate_p8.py app/tests/test_persistence_sqlite.py app/tests/test_sqlite_entity_registry_store.py app/tests/test_authorized_resource_routing_service.py -q --basetemp=.tmp/pytest-kb-release-audit
```

### Gate

- 除审计文档外 `git diff` 无新增变化。
- Owner 审阅并确认第 3 节的决策。
- 审计完成后立即停止，不执行 Batch 1。

---

## Batch 1：合同、状态机与持久化骨架

### 入口条件

- Batch 0 审计和治理 Gate 0.5 均完成。
- 当前 migration head 重新确认；计划编写时预期为 `20260813_0023`，执行时不得盲用该值。
- 现有用户改动与本批文件无冲突。

### Batch 1A：领域合同、状态机与 ADR

**新增：**

- `apps/api/app/domain/knowledge_base/documents.py`
- `apps/api/app/domain/knowledge_base/releases.py`
- `apps/api/app/domain/knowledge_base/change_jobs.py`
- `apps/api/app/domain/knowledge_base/snapshots.py`
- `apps/api/app/domain/knowledge_base/ports.py`
- `apps/api/app/domain/knowledge_base/errors.py`
- `apps/api/app/tests/test_knowledge_base_release_contract.py`
- `docs/decisions/2026-08-XX-knowledge-base-release-snapshot-v1.md`
- `docs/api/knowledge_base_release_snapshot_v1.md`

**修改：**

- `apps/api/app/domain/knowledge_base/registry.py`
- `apps/api/app/domain/knowledge_base/index_registry.py`

合同至少覆盖：

- `KnowledgeBaseDocument`
- `DocumentRevision`
- `KnowledgeBaseContentVersion`
- `ContentVersionManifestItem`
- `KnowledgeBaseDocumentIndexVersion`
- `KnowledgeBaseProfileDraft`
- `KnowledgeBaseProfileVersion`
- `KnowledgeBaseProfileIndexVersion`
- `KnowledgeBaseRelease`
- `KnowledgeBaseChangeJob` 的 discriminated union change spec
- `KnowledgeBaseActivationEvent`
- `KnowledgeBaseSnapshotRef`
- `AuthorizedKnowledgeBaseCatalogSnapshot`

所有 DTO 使用 `frozen=True`、`extra="forbid"`、稳定排序和长度上限；不得包含物理 collection、数据库连接或可执行 SQL。

**TDD：**

1. 先写序列化、非法状态、跨 `kb_id` 绑定、不可变字段、未知字段和稳定 hash 的失败测试。
2. 运行 `pytest app/tests/test_knowledge_base_release_contract.py -q`，确认因合同缺失失败。
3. 最小实现领域模型和纯校验器。
4. 重跑并通过；使用 Fake clock/ID，不访问数据库和模型。

### Batch 1B：核心内容持久化

**修改：**

- `apps/api/app/infrastructure/persistence/tables.py`
- `apps/api/app/infrastructure/persistence/db.py`
- `apps/api/app/infrastructure/persistence/sqlite_registry.py`

**新增：**

- `apps/api/app/infrastructure/persistence/sqlite_knowledge_base_version_store.py`
- `apps/api/app/tests/test_sqlite_knowledge_base_version_store.py`
- `apps/api/app/tests/test_knowledge_base_release_migration.py`

**预期 migration：**

- `apps/api/alembic/versions/20260815_0024_schema_bootstrap_integrity.py`
- `apps/api/alembic/versions/20260815_0025_knowledge_base_release_schema.py`

具体 revision 编号和 `down_revision` 必须在执行时依据真实 head 再确认。

迁移顺序：

1. 先做现有 schema/integrity preflight，补齐被 `create_all()` 绕过的约束或触发器。
2. 审计 orphan 后再决定是否启用 SQLite `PRAGMA foreign_keys=ON`；store 层仍做显式归属校验。
3. 增量扩展 `knowledge_bases`，不创建第二套 KB 表。
4. 创建 Document、Revision、ContentVersion、manifest item、Profile、ProfileIndex、Release、ChangeJob、ActivationEvent/Audit。
5. 扩展现有 `index_versions`，使用显式 schema/version 标识区分 legacy row 与可发布产物。
6. 若 Owner 将 table-fact 纳入 Release，增加明确的索引版本绑定；否则在新运行路径中 typed deny。

Release 的版本引用和 manifest 一旦 ready 必须不可修改。活动性以 `knowledge_bases.active_release_id` 和 ActivationEvent 为权威，避免通过原地修改历史 Release 表达回滚。

**TDD：**

- 空库 `upgrade -> head`。
- 现有 head `upgrade -> new head`。
- `head -> previous -> head` round-trip。
- 唯一约束、跨 KB 外键、revision number、幂等键、manifest item 和 active pointer。
- 两个 session 并发写入不会产生重复版本。
- 已 ready/published 的版本引用不能更新或删除。

### Batch 1 Gate

```powershell
cd apps/api
pytest app/tests/test_knowledge_base_release_contract.py app/tests/test_knowledge_base_release_migration.py app/tests/test_sqlite_knowledge_base_version_store.py -q --basetemp=.tmp/pytest-kb-release-b1
alembic check
alembic heads
ruff check app
ruff format --check app
```

出口要求：未接 Container、ChatService、正式检索或真实模型；migration 可逆；不生成任何业务画像或 baseline Release。

---

## Batch 2：不可变 Revision、ContentVersion 与 ChangeJob

### Batch 2A：不可变 Blob 与 DocumentRevision

**修改：**

- `apps/api/app/infrastructure/storage/file_store.py`
- `apps/api/app/domain/ingestion/models.py`
- `apps/api/app/infrastructure/persistence/sqlite_registry.py`

**新增：**

- `apps/api/app/tests/test_document_revision_storage.py`

实现 revision-specific、内容寻址的存储方法；`storage_ref` 只在服务端使用。相同内容可幂等复用，任何不同内容不得覆盖同一路径。旧 `FileStore.save()` 仅保留给 Flag-off 兼容路径。

### Batch 2B：ContentVersion 与数据库驱动 ChangeJob

**新增：**

- `apps/api/app/application/knowledge_base_change_service.py`
- `apps/api/app/infrastructure/persistence/sqlite_knowledge_base_change_store.py`
- `apps/api/app/tests/test_knowledge_base_change_service.py`

实现：

- 新增文档创建新 DocumentRevision 和 ContentVersion。
- 修改文档保持 document ID，创建新 Revision；旧 ContentVersion 不变。
- ContentVersion 确定性继承全部未变化 Revision。
- ChangeJob 使用类型化 change spec、幂等键、attempt count、净化错误和可重试状态。
- 中间可重试失败保持 `running` 并在再次调用前递增 attempt；仅次数耗尽后写入不可变
  `failed(retryable=true)`，不可重试错误可立即失败。中间错误只写受控尝试审计。
- 同一 `kb_id` 写任务串行或 CAS；不同 KB 不串写。

### Batch 2C：管理写路径与 tombstone

**修改：**

- `apps/api/app/api/documents.py`
- `apps/api/app/api/admin.py`
- `apps/api/app/schemas/documents.py`
- `apps/api/app/application/container.py`
- `apps/api/app/core/config.py`
- `.env`
- `.env.example`
- `apps/api/config/application.local.yaml`
- `apps/api/config/application.example.yaml`

新增真实运行边界：

- `FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE`
- typed field：`knowledge_base_release_pipeline`
- 默认 `False`；本地 `.env` 按 Owner 验证意图设为 `true`，example 为 `false`，四面同步并写中文用途/依赖/回滚注释。

Flag-off：上传、替换、删除保持现有稳定行为。
Flag-on：写入 Revision/ContentVersion/ChangeJob；删除在同一持久化事务中立即 tombstone 并排队，不提前物理删除原文或旧索引。

### Batch 2 Gate

新增、修改、删除、重复请求、失败恢复、跨 KB 隔离、Flag-off 兼容和 Flag-on fail-closed 测试。删除后即使旧向量仍存在，也必须被服务端实时过滤。

```powershell
cd apps/api
pytest app/tests/test_document_revision_storage.py app/tests/test_knowledge_base_change_service.py app/tests/test_documents_api.py app/tests/test_goal_routing_config.py -q --basetemp=.tmp/pytest-kb-release-b2
ruff check app
ruff format --check app
```

本批不切换 `active_release_id`。

---

## Batch 3：索引产物与 Release Builder

### Batch 3A：文档索引产物

**修改：**

- `apps/api/app/application/index_rebuild_service.py`
- `apps/api/app/application/ingestion_service.py`
- `apps/api/app/application/ingestion_index_publisher.py`
- `apps/api/app/application/ingestion_evidence_builder.py`
- `apps/api/app/domain/knowledge_base/index_registry.py`
- `apps/api/app/domain/retrieval/metadata.py`
- `apps/api/app/infrastructure/vector/base.py`
- `apps/api/app/domain/table_facts/repository.py`
- `apps/api/app/infrastructure/persistence/sqlite_repos.py`

构建器输入必须是 immutable ContentVersion manifest，输出显式的 document index version。`backend_ref` 只保存在服务端。旧集合继续服务当前 active Release，候选集合不得提前上线。

### Batch 3B：ProfileVersion 与画像索引产物

**新增：**

- `apps/api/app/application/knowledge_base_profile_index_builder.py`
- `apps/api/app/tests/test_knowledge_base_profile_index_builder.py`

只接受人工批准的 ProfileVersion。模型可以生成 draft suggestion，但本批不调用模型、不自动批准、不自动激活。画像索引拓扑严格采用 Batch 0 的 Owner 决策。

### Batch 3C：Release Builder 与 Validator

**新增：**

- `apps/api/app/application/knowledge_base_release_builder.py`
- `apps/api/app/application/knowledge_base_release_validator.py`
- `apps/api/app/tests/test_knowledge_base_release_builder.py`
- `apps/api/app/tests/test_knowledge_base_release_validator.py`

Validator 至少检查：

- Release、ContentVersion、IndexVersion、ProfileVersion 全部属于同一 KB。
- manifest 中所有 Revision 存在且 hash 一致。
- DocumentIndexVersion 精确绑定 ContentVersion。
- ProfileIndexVersion 精确绑定 ProfileVersion。
- 所有需要的 chunk 已完成 embedding，不含未知 document ID。
- 文档索引 manifest/hash 与构建产物一致。
- tombstoned/emergency-disabled 文档不会通过 smoke test 返回。
- building/failed 产物不能进入 ready Release。

### Batch 3 Gate

所有测试使用 Fake Vector/Embedding/Profile Adapter。部分 embedding 失败、hash 不一致、未知文档或 smoke test 失败都必须将候选任务标记失败，并保持当前 active pointer 不变。

```powershell
cd apps/api
pytest app/tests/test_knowledge_base_profile_index_builder.py app/tests/test_knowledge_base_release_builder.py app/tests/test_knowledge_base_release_validator.py app/tests/test_stable_index_rebuild.py app/tests/test_gate_p8.py -q --basetemp=.tmp/pytest-kb-release-b3
ruff check app
ruff format --check app
```

---

## Batch 4：CAS 激活、回滚与 baseline 引导

### Batch 4A：原子激活

**新增：**

- `apps/api/app/application/knowledge_base_release_service.py`
- `apps/api/app/tests/test_knowledge_base_release_activation.py`
- `apps/api/app/tests/test_knowledge_base_release_concurrency.py`

**修改：**

- `apps/api/app/infrastructure/persistence/sqlite_knowledge_base_version_store.py`

在一个 `BEGIN IMMEDIATE` 事务内完成：

- 校验 candidate Release ready 且完整。
- 使用 `expected_active_release_id + expected_row_version` CAS 更新 KB 指针。
- 写入 ActivationEvent/Audit。
- 不修改 Release 的版本引用或 manifest。

并发条件不匹配返回 typed activation conflict，不能覆盖其他发布结果。

### Batch 4B：回滚

回滚是重新激活一个历史上已验证的 Release，不修改历史 Release。回滚前仍执行当前权限、tombstone、emergency-disabled 和完整性校验。

### Batch 4C：现有数据 baseline 引导

新增可重复、先验证后写入的引导脚本；具体路径在 Batch 0 审计后冻结。约束：

- 原始文件存在且实际 SHA-256 与记录一致，才可导入 revision 1。
- 已覆盖而无法恢复的历史内容明确标为不可导入，不得伪造 Revision。
- 旧 index 只有 manifest/source snapshot/sidecar 可验证时才具备导入候选资格。
- 旧 table-fact 无版本归属时必须重建。
- 画像必须人工审核；只有 KB 名称和物理集合的库继续留在旧路径。

### Batch 4 Gate

```powershell
cd apps/api
pytest app/tests/test_knowledge_base_release_activation.py app/tests/test_knowledge_base_release_concurrency.py app/tests/test_sqlite_knowledge_base_version_store.py -q --basetemp=.tmp/pytest-kb-release-b4
alembic check
ruff check app
ruff format --check app
```

验收：两个并发激活只有一个成功；任何构建/验证失败都不改变线上指针；至少使用合成数据完成一次 baseline 导入验证。真实 KB 是否导入由 Owner 单独批准。

---

## Batch 5：Execution 请求快照固定

### 入口条件

- 目标 KB 已有合格 active Release，或 Owner 明确批准混合新旧库策略。
- 不把尚未正式接入流量的 `CurrentFiveLayerRuntime` 当作真实入口；以现有 `ChatService`/Execution seam 接线，不建立第二条主链。

### Batch 5A：授权目录快照

**新增：**

- `apps/api/app/application/authorized_knowledge_base_snapshot_service.py`
- `apps/api/app/tests/test_authorized_knowledge_base_snapshot.py`

**修改：**

- `apps/api/app/application/authorized_resource_catalog.py`
- `apps/api/app/application/authorized_resource_routing_service.py`

在 `ScopeGrant` 之后、`AuthorizedResourceRoutingService.select()` 首次执行时，以一个一致性读事务仅查询 `grant.knowledge_base_ids`，捕获一次 `AuthorizedKnowledgeBaseCatalogSnapshot`。不允许先召回全局 KB 再过滤。

### Batch 5B：选库和检索共用 pinned SnapshotRef

**修改：**

- `apps/api/app/application/chat_service.py`
- `apps/api/app/application/answer_service.py`
- `apps/api/app/application/retrieval_service.py`
- `apps/api/app/domain/retrieval/planner.py`
- `apps/api/app/domain/agent_run/resource_selection.py`
- `apps/api/app/domain/agent_run/state_v2.py`
- `apps/api/app/application/artifact_resolver.py`
- `apps/api/app/application/container.py`
- `apps/api/app/domain/observability/lineage.py`

关键约束：

- 自动选库只消费快照中的安全 Profile/ProfileIndex 引用。
- 正式检索显式接收同一 SnapshotRef 中的 DocumentIndexVersion。
- Flag-on 路径不得在 `RetrievalPlanner` 或多库循环中再次调用 `resolve_active_version()`。
- `ResourceSelectionPlan` 继续验证 `selected ⊆ eligible`、连续 rank、`max_selected` 和 catalog hash。
- 如需加入 snapshot hash，发布显式 v2/兼容适配器，不能静默改变 v1 hash。
- `AgentRunStateV2` 只保存 snapshot artifact ref/hash，不保存完整目录、collection 或 backend_ref。
- Trace 新增 payload-free 的 `resource.catalog.snapshot.bound`，只记录 ref/hash/count。

### Batch 5C：Snapshot Pinning Feature Flag

**修改：**

- `apps/api/app/core/config.py`
- `.env`
- `.env.example`
- `apps/api/config/application.local.yaml`
- `apps/api/config/application.example.yaml`
- `apps/api/app/tests/test_knowledge_base_snapshot_config.py`

新增：

- `FF_V2_KNOWLEDGE_BASE_SNAPSHOT_PINNING`
- typed field：`knowledge_base_snapshot_pinning`

依赖至少包括 release pipeline、QueryEnvelope、Goal/Route、AuthorizedScope、dynamic catalog 和 authorized resource routing。Flag-on 缺依赖应在启动时失败；解析失败不能回退到 `kb_default`。Flag-off 保留旧路径。

### Batch 5 Gate

新增以下场景：

- 请求 A 捕获 Release 12 后，即使发布 13，仍使用 12。
- 发布后新请求 B 使用 Release 13。
- 一个请求内 active resolver 调用次数为零或仅发生在快照捕获点。
- 未授权 KB 不进入目录快照。
- 模型返回候选外 KB ID 被拒绝。
- 多 KB 在同一快照时点读取，不能一半旧一半新。
- 快照损坏/缺失时 typed fail-closed。
- Flag-off 兼容；Flag-on 无静默 fallback。

```powershell
cd apps/api
pytest app/tests/test_authorized_scope_grant.py app/tests/test_authorized_resource_catalog.py app/tests/test_authorized_resource_selector_v1.py app/tests/test_authorized_resource_routing_service.py app/tests/test_authorized_resource_routing_config.py app/tests/test_runtime_snapshot_provider.py app/tests/test_agent_run_state_contract_v2.py app/tests/test_five_layer_runtime.py app/tests/test_multi_resource_evidence_merge.py app/tests/test_authorized_knowledge_base_snapshot.py app/tests/test_knowledge_base_snapshot_pinning.py app/tests/test_knowledge_base_snapshot_config.py -q --basetemp=.tmp/pytest-kb-release-b5
ruff check app
ruff format --check app
```

---

## Batch 6：实时安全与 Evidence/Citation 版本闭包

### Batch 6A：Pinned retrieval 与 ToolResult lineage

**修改：**

- `apps/api/app/domain/retrieval/evidence.py`
- `apps/api/app/domain/agent_run/execution_result.py`
- `apps/api/app/application/tool_payload_adapters.py`
- `apps/api/app/domain/evidence/candidates.py`
- `apps/api/app/domain/evidence/provenance.py`

新增知识库专属嵌套来源对象，例如 `KnowledgeBaseEvidenceLineageV1`：

```text
kb_id
kb_release_id
content_version_id
document_index_version_id
document_id
document_revision_id
chunk_id
content_hash
```

不得复用或重定义 `RuntimeSnapshot.release_id` / `RuntimeRef.release_id`；它们继续表示应用运行发布版本。

### Batch 6B：单一实时安全控制面

**新增：**

- `apps/api/app/application/knowledge_base_access_guard.py`
- `apps/api/app/tests/test_knowledge_base_realtime_security.py`

通过一个跨层控制面 Protocol/Service 提供三次当前状态复核；各领域层不直接访问数据库：

1. 正式 document backend read 前：当前 actor/RBAC/tenant/source/row/field policy，以及 KB/document emergency/tombstone。
2. ToolResult 进入 Evidence 前：再次验证并拒绝被撤销的证据。
3. Delivery consumer、持久化和首个 `AnswerDelta` 前：验证本次交付全部 Citation Evidence。

重验只能收窄 ScopeGrant，不能刷新或扩大授权。普通新 Release 激活不是安全撤销，不得中断已经固定旧快照的请求。

### Batch 6C：Evidence、Citation 与 Delivery 闭包

**修改候选：**

- `apps/api/app/domain/evidence/ingestion.py`
- `apps/api/app/domain/agent_run/evidence.py`
- `apps/api/app/application/evidence_citation_catalog_v1.py`
- `apps/api/app/domain/agent_run/delivery_v1.py`
- `apps/api/app/domain/agent_run/answer_view_model.py`
- `apps/api/app/application/answer_view_projector_v1.py`
- `apps/api/app/application/document_rag_primary_runtime.py`
- `apps/api/app/application/chat_service.py`
- `apps/api/app/api/citations.py`
- `apps/api/app/domain/evidence/citation_mapper.py`
- `apps/api/app/tests/test_knowledge_base_evidence_lineage.py`

Evidence 必须验证 Revision 属于 ContentVersion、chunk 属于 DocumentIndexVersion、文档当前未被安全否决，Citation 只能引用已批准 Evidence。若最终复核撤销任一 Citation，拒绝整份交付，不能删除 Citation 后保留失去证据的 claim。

默认优先保持公开 Citation V1 展示兼容，将完整版本链保存在服务端 CitationCatalog 并通过 `evidence_id` 验证。若 Owner 要求新字段进入 SSE，同批必须修改：

- `apps/api/app/schemas/events.py`
- `packages/shared-types/src/events.ts`
- `apps/web/src/types/events.ts`
- `apps/web/src/utils/sseParser.ts`
- 对应后端、shared-types 与前端回归测试

同时检查 `packages/shared-types/src/answer-view-model.ts`、`delivery.ts` 是否需要同步；保持 Citation 单一映射源。

### Batch 6 Gate

```powershell
cd apps/api
pytest app/tests/test_execution_result_contract_v1.py app/tests/test_execution_result_validator_v1.py app/tests/test_evidence_provenance_v1.py app/tests/test_evidence_ingestion_policy_v1.py app/tests/test_evidence_bundle_revision_v1.py app/tests/test_evidence_layer_isolation_v1.py app/tests/test_citation_single_source_v1.py app/tests/test_delivery_contract_v1.py app/tests/test_delivery_planner_v1.py app/tests/test_answer_view_model_contract_v1.py app/tests/test_document_rag_primary_runtime.py app/tests/test_document_rag_primary_chat.py app/tests/test_chat_delivery_view_sse_v1.py app/tests/test_knowledge_base_realtime_security.py app/tests/test_knowledge_base_evidence_lineage.py -q --basetemp=.tmp/pytest-kb-release-b6
cd ../..
pytest tests/evaluation/test_execution_evidence_frozen_eval.py -q
npm --prefix apps/web run test
npm --prefix apps/web run build
npm --prefix apps/web run lint
```

验收：权限撤销、tombstone、KB/document emergency disable 全部立即阻止交付；普通内容更新不影响已开始请求；Analysis 不可使用未批准 Evidence；Delivery 不可生成新事实或 Citation。

---

## Batch 7：运维闭环、保留策略和最终验收

### 实现范围

**新增候选：**

- `apps/api/app/api/knowledge_base_releases.py`
- `apps/api/app/application/knowledge_base_retention_service.py`
- `apps/api/app/cli/knowledge_base_release.py`
- `apps/api/app/cli/knowledge_base_gc.py`
- `apps/api/app/tests/test_knowledge_base_release_api.py`
- `apps/api/app/tests/test_knowledge_base_retention.py`
- `tests/evaluation/knowledge_base_release_snapshot_acceptance_v1.jsonl`
- `tests/evaluation/test_knowledge_base_release_snapshot_acceptance_v1.py`

**修改候选：**

- `apps/api/app/api/admin.py`
- `apps/api/app/application/knowledge_base_runtime_service.py`
- `apps/api/app/schemas/console.py`
- `apps/api/app/cli/rebuild_index.py`
- `apps/api/app/application/container.py`
- `apps/api/app/main.py`
- `docs/architecture/system_operating_guide.md`
- `docs/api/knowledge_base_runtime_snapshot_v1.md`
- Batch 1 ADR/API 合同

### 能力

- ChangeJob 查询、领取租约、重试、取消和进程恢复。
- 发布历史、候选验证状态、原子激活与回滚入口。
- 完整 Trace、Audit、typed/sanitized error。
- Revision、Release、文档索引、画像索引和 table-fact 的分层保留策略。
- GC 仅在以下条件全部满足时执行：非 active、超出请求保留窗口、超过 retention、无未完成 Job/引用。
- 备份、恢复、灾难回滚和重启要求文档。

第一版不建设复杂管理前端，不引入 Kafka/Celery，不物理删除刚退休的 Release 或索引。

### 冻结验收集

至少覆盖：

- 新增/修改/删除文档形成新 Revision 与 Release。
- 构建失败不改变 active Release。
- 并发激活仅一个成功。
- 请求 A 固定旧 Release，请求 B 使用新 Release。
- 多 KB 授权快照不含未授权资源。
- 模型编造 KB ID 被拒绝。
- 请求中途不切换 Release。
- tombstone/撤权/emergency disable 即时阻断。
- Citation 可验证到 release/revision/index。
- Analysis/Delivery 边界保持。
- 重试不扩大 ScopeGrant。
- Flag-off 旧路径兼容；Flag-on 失败不回退。

该门禁是离线、不可变、Fake Adapter 的合同验收，不恢复模型实验管理、Shadow、Comparison 或 Canary。

### Batch 7 Gate

```powershell
cd apps/api
pytest -q --basetemp=.tmp/pytest-kb-release-full
ruff check app
ruff format --check app
alembic check
alembic heads
cd ../..
pytest tests/evaluation/test_knowledge_base_release_snapshot_acceptance_v1.py -q
npm --prefix apps/web run test
npm --prefix apps/web run build
npm --prefix apps/web run lint
git diff --check
git status --short --branch
```

所有 Gate 结果必须如实报告 passed/skipped/failed；不得用“全绿”概括未运行的测试。

---

## 6. 全局停止条件

出现任一情况立即停止，不进入下一批：

- 五层/四层或 Shadow 治理冲突未解决。
- 用户已有未提交改动与本批文件重叠。
- Owner 业务语义决策缺失。
- migration 无法可靠 upgrade/downgrade，或 `create_all()` 继续绕过关键约束。
- Flag-off 路径出现行为变化。
- Flag-on 失败后静默回退旧索引、`kb_default` 或无版本路径。
- 未授权 KB 进入目录快照，或模型编造的 KB ID 被接受。
- Release、Revision、原始 Blob 或索引产物被原地覆盖。
- baseline 来源不可证明却准备自动发布。
- 自动测试访问真实 GLM、Embedding 或客户业务数据。
- 跨两层合同修改没有 ADR 和 Owner 审批。
- 任一定向测试、全量测试、lint、format、Alembic 或前端 Gate 未通过。

## 7. 每批提交策略

- 默认不执行 `git commit`，保留工作区给 Owner 审查。
- 每个子批保持单一主题，建议提交信息示例：
  - `docs(kb): audit release and snapshot boundaries`
  - `feat(kb): add immutable release contracts`
  - `feat(kb): persist document revisions and content manifests`
  - `feat(kb): build validated knowledge base releases`
  - `feat(kb): atomically activate knowledge base releases`
  - `feat(execution): pin authorized knowledge base snapshots`
  - `feat(evidence): preserve knowledge base release lineage`
  - `feat(kb): add release operations and retention controls`
- 只有 Owner 明确要求提交时，主代理才在 Gate 全部通过后提交。

## 8. 下一步

下一次执行仅开始 **Batch 0**：并行调用三个只读子代理审计，由主代理生成 `docs/architecture/knowledge_base_release_snapshot_audit.md`，然后停止等待 Owner 审阅。不得提前创建 migration 或修改运行时代码。
