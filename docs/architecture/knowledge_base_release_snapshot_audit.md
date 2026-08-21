# 知识库 Release 与请求快照：Batch 0 事实审计

> **RESOLVED GOVERNANCE NOTE (2026-08-21):** 本文前半部分保留了审计当时发现的
> 四层/五层冲突；Owner 已于 2026-08-15 确认五层 ADR 为正式主链，根 `AGENTS.md`、
> README 和当前运行手册现已同步。当前架构权威见
> [`2026-07-26-five-layer-runtime-delivery-boundary-v1.md`](../decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md)。

> 范围：仅依据 2026-08-15 工作区中的代码、Alembic 和既有测试得出的只读事实。
> 本文不创建 migration、不修改运行时代码，也不授权进入 Batch 1。

## 结论与 Gate

当前实现可作为增量演进的基础，但尚不具备不可变 Knowledge Base (KB) Release、请求级 KB 快照固定或实时安全复核能力。Batch 1 被以下事实阻断：

1. 审计当时，根 `AGENTS.md` 的正式主链仍写成四层 `Query Routing -> Execution -> Evidence -> Analysis`（Analysis 负责最终交付）；已接受的 [五层 ADR](../decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md) 明确以 `Query Routing -> Execution -> Evidence -> Analysis -> Delivery` 取代四层中 Delivery 的归属。这一治理冲突后来已由 Owner 在 Gate 0.5 确认并于 2026-08-21 完成权威文本同步。
2. `alembic heads` 是 `20260813_0023`，但当前默认数据库的 `alembic current` 是 `20260725_0021`。`0022` 和 `0023` 尚未应用；任何新 migration 前都必须先做 schema preflight 与升级/回退验证。
3. 当前资源选择记录的是某一时点的 index version，而正式检索会再次读取 active index；一次请求可跨激活操作使用不同 index。Flag-on 快照路径必须传递每 KB 的固定 binding，并禁止第二次 active 解析或 `kb_default` 回退。
4. 当前文档、索引和表格事实均可原地覆盖或以 KB 当前态读取，不能复现 Revision/Release/Citation。表格事实是否纳入 Release 不能由代码推断。
5. Batch 0 首次合并运行计划定向测试时，pytest 无法删除既有 `apps/api/.tmp/pytest-kb-release-audit`，在 setup 报 `PermissionError: [WinError 5]`；36 个测试错误、18 个通过。这是测试临时目录权限问题，而不是断言失败。本批没有删除该目录。Gate 0.5 使用五个新的隔离临时目录按文件复跑，五组均以退出码 0 通过（共 54 项）。

因此，仅在 Owner 书面完成本文件的决策清单、治理 Gate 0.5 和测试环境处理后，才可以开始 Batch 1。

## 审计边界与工作区

- 分支：`feature/entity-registry-v1`。
- Batch 0 起始工作区已有未提交内容，均已保留：
  - 已修改：`docs/learning/engineering-memory.md`、`docs/learning/troubleshooting-playbook.md`。
  - 未跟踪：`docs/handoffs/`、`docs/learning/daily/2026-08-13.md`、`docs/learning/daily/2026-08-14.md`、`docs/plans/2026-08-15-knowledge-base-release-snapshot-sync.md`。
- 本批唯一允许新增文件为本文。没有修改 runtime、数据库模型、migration、配置或测试；没有提交。

## 现有事实、调用链与演进结论

### 1. 持久化、摄取、索引与表格事实

| 现有符号/调用链 | 当前职责（事实） | 目标职责 | 结论 |
| --- | --- | --- | --- |
| `domain/knowledge_base/registry.py:KnowledgeBase` -> `infrastructure/persistence/tables.py:KnowledgeBaseRow` -> `sqlite_registry.py:SqliteKnowledgeRegistry` | 当前 KB 身份；领域对象含 `kb_id/name/owner/collection_name/created_at/updated_at`，表仅有 `status(active/deleted)`。无 tenant/workspace、`active_release_id`、row version 或紧急下线字段。 | 唯一 KB 身份及其可变活动指针。 | **复用并扩展**，不建第二个 KB 表。 |
| `domain/ingestion/models.py:IngestionJob` / `IngestionJobRow` / `SqliteIngestionJobStore.__setitem__` | `file_id` 同时充当文件、任务和索引处理身份；`file_id` 全局唯一，写入会删除同 `file_id` 的其它 job 和日志。 | 分离稳定 Document、不可变 Revision 与可重试 ChangeJob。 | **修改并新增** Revision/ContentVersion/ChangeJob 存储；需 Owner 决定 `file_id` 是否为 document ID。 |
| `api/documents.py:upload_document` -> `FileStore.save` -> `_start_ingest` -> `IngestionService.ingest` | 上传以随机 `file_id` 保存原文并创建 job。`replace_file` 复用 `file_id/job_id`，先覆盖原文，再由 publisher 覆盖衍生物；rename 仅更新名字和向量元数据。 | 更新保持 document identity、产生新 Revision/ContentVersion；rename 是否版本化由 Owner 定义。 | **保留 Flag-off；新建 Flag-on 写路径**。 |
| `infrastructure/storage/file_store.py:FileStore` | 原文位于 `data/raw_documents/<kb_id>/<file_id><suffix>`；`save()` 原地写，`delete()` 物理删除；enabled 状态另存 JSON，未与 DB 事务一致。 | revision-specific、内容寻址的不可变 Blob；历史内容可重现。 | **扩展新 API**，旧 API 仅保留 Flag-off。 |
| `application/ingestion_service.py:IngestionService.ingest` -> `IngestionIndexPublisher.publish` | Parser -> Normalizer -> EvidenceBuilder -> Publisher -> RetrievalVerifier。publisher 用 `replace_by_file` 和 `table_fact_repo.delete_by_file/add_many` 写当前态，仅有补偿而非同一 DB 事务。 | 从 immutable ContentVersion manifest 构建候选 document index artifact。 | **复用低层构建能力，修改输入/输出边界**；不能用它作为 Release 激活真相源。 |
| `domain/knowledge_base/index_registry.py:IndexVersionRegistry` / `IndexVersionRow` | index row 含 KB、collection、状态、fingerprint、chunk count、`validation_json`。`activate()` 将 active 改 retired 后启用 ready，但无 unique active 约束、CAS、row version 或 ActivationEvent。`active_collection()` 和 `ingestion_collection()` 对未版本化 KB 回退 `kb_default`。 | content-bound、manifest-bound、不可变 document index artifact；KB Release 原子激活。 | **修改并新增 KB Release service/store**；Flag-on 必须 fail-closed，不能回退。Entity Registry 的 SQLite CAS 仅可借鉴事务模式，不复用其全局指针或 Release 语义。 |
| `domain/table_facts/repository.py` / `TableFactRow` / `SqliteTableFactRepository` | facts 仅绑 `kb_id/file_id`；按 file 或 KB 删除替换。`IndexRebuildService.rebuild` 将候选 facts 写为 `data/index_versions/<sha256(index_id)>/table_facts.json`，activate 后再替换 KB 当前事实表。 | Release-bound table-fact artifact，或新快照路径明确拒绝 table-fact。 | **Owner 决策后修改或 typed deny**；当前形态不满足 snapshot 复现。 |

`app/cli/rebuild_index.py --activate` 直接 build/activate，亦必须在后续批次纳入 Release 激活边界，不能形成平行控制面。

### 2. Migration 与 schema drift

- 实测单一 Alembic head：`20260813_0023`；历史链为 `20260706_0000` 至 `20260725_0021`、`20260812_0022`、`20260813_0023`。
- 实测 `alembic current`：`20260725_0021`。待应用的 `0022` 为 report narrative snapshots，`0023` 为 entity registry application state。
- `infrastructure/persistence/db.py:init_db()` 调用 `Base.metadata.create_all(engine)`；`application/container.py:make_state_session_factory()` 和 `api/auth.py:_identity_service()` 都会调用它。`create_all()` 能创建缺表，却不会执行 ALTER、约束、trigger 或更新 `alembic_version`，故真实 schema drift 仍可能存在。
- Batch 1 应先进行空库 upgrade、当前 `0021` upgrade、head->previous->head、约束/trigger/foreign-key preflight；不得假设计划撰写时的 revision 仍正确。

### 3. ScopeGrant、自动选库与正式检索

当前聊天链为：`api/chat.py` -> `application/chat_service.py:run_chat_stream` -> `RoutePlanService.plan` / legacy adapter -> `AuthorizedResourceRoutingService.select` -> `_ResourceBoundAnswerService` -> `chat_service.py:_run_doc_answer` -> `AnswerService.stream_answer` -> `AnswerService._retrieve_resources` -> `RetrievalService.retrieve` -> `RetrievalPlanner.plan` -> VectorStore/TableFact。

| 现有符号 | 当前职责（事实） | 目标职责 | 结论 |
| --- | --- | --- | --- |
| `domain/query_routing/scope_grant.py:AuthorizedScopeGrant` / `assert_scope_not_broadened` | frozen grant，含 KB/document/capability/source/entity/row/field refs、时效与 hash；retry 只能缩窄。 | Release snapshot 的授权前提与不可扩大约束。 | **复用**。 |
| `application/authorized_scope_service.py:AuthorizedScopeService.authorize` | 以 registry snapshot、RolePolicy 和 requested-resource 交集生成 scope；未指定资源时允许所有被授权 KB。 | 先授权，再仅从已授权 KB 创建 request snapshot。 | **复用并在后续接 snapshot service**。 |
| `application/knowledge_scope_registry_provider.py:ActiveKnowledgeScopeRegistryProvider.snapshot` | 动态目录按 owner actor 返回 KB；非 admin 可见 owner 为本人或空的 KB。无 tenant/workspace ACL、KB emergency/tombstone 过滤。 | 权威 tenant/workspace 与实时安全条件。 | **修改或新增安全 guard**；tenant 语义需 Owner 决定。 |
| `application/authorized_resource_routing_service.py:select` -> `authorized_resource_catalog.py:build` | 复验 actor/trace/grant/expiry/requested resources，读取当前目录，逐 KB 解析 index version；支持 auto/scoped/all_authorized。ResourceDescriptor 隐藏 collection/owner，但其 `release_id` 是应用 release。 | ScopeGrant 后单次、原子读取的 `AuthorizedKnowledgeBaseCatalogSnapshot`，内含 KB 专属 release/index/profile refs。 | **修改并新增 snapshot service**。 |
| `authorized_resource_routing_service.py:bind_answer_service` / `_ResourceBoundAnswerService` | wrapper 只向 AnswerService 传 `resource_ids`，未传 selection 时的 index binding 或 snapshot。 | 传入 pinned binding，禁止检索层重新解析 active pointer。 | **修改**。 |
| `domain/retrieval/planner.py:RetrievalPlanner.plan` -> `_resolve_index_binding`；`container.py:retrieval_index_binding_for_kb` | 每次检索再调用 `IndexVersionRegistry.resolve_active_version`；无 active 则 collection/index_version 为 legacy fallback。table-fact 先按 KB/file enabled 查询，不绑定 Release/index。 | 消费 Execution snapshot 内的 immutable binding；Flag-on 解析失败整体 fail-closed。 | **修改**；这是当前请求内不一致的直接来源。 |
| `application/release_service.py:current_release_id` -> `container.py:self.release_id` -> `RuntimeSnapshotProvider` / `RuntimeRef` | 进程启动固定的应用 release；routing catalog 的 `release_id` 和 trace 也使用它。 | KB Release 仅用于 KB snapshot、evidence/citation lineage。 | **不得复用** `RuntimeRef.release_id`。 |

现有多 KB `AnswerService._retrieve_resources` 会吞掉单库异常，只要一个资源成功便合并结果。新路径须由合同明确：版本解析或安全拒绝是否整体 fail-closed；不能无记录地沿用 partial-success 语义。

### 4. 实时安全、Evidence、Citation、Delivery 与 Trace

- `application/execution_control_context.py:ExecutionControlContext.assert_can_invoke` 已在受控 execution 路径检查 scope/hash/node/source/document/expiry；legacy `ChatService -> AnswerService -> RetrievalPlanner` 未注入此 context。
- `RetrievalPlanner.plan` 只通过 `FileStore.is_enabled(kb_id, file_id)` 过滤 vector/table facts。它无法表达 revoke、KB emergency disable、tombstone 或 Release manifest。`current_five_layer_runtime.py:_require_active_scope` 也只检验 ScopeGrant 时效。
- 既有 legacy `_run_doc_answer` 可直接发 Citation SSE，未在 backend read、Evidence ingress、Delivery/持久化或首个 `AnswerDelta` 前重验。`document_rag_primary_runtime.py:DocumentRagPrimaryRuntime.run` 虽经过 governed Analysis/Delivery，也没有 KB snapshot/realtime guard。
- 因此 Batch 6 应新增单一 `KnowledgeBaseAccessGuard`，在读取前、Evidence 准入前、Delivery consumer/持久化/首个 delta 前执行；它只能收窄既有 ScopeGrant，不能刷新或扩大授权。普通 Release 激活不得中断已固定旧快照请求。
- `domain/agent_run/execution_result.py` 的 `RequestRef`、`ScopeGrantRef`、`RuntimeRef`、`SourceProvenance`、`ToolResultEnvelope` 和 `ExecutionResultBatch` 已提供 request/plan/grant/runtime/provenance/hash 闭包。`SourceProvenance` 只有通用 release/snapshot/index/document 字段，缺 KB release/content version/revision/chunk binding；应**专属扩展**而非重定义 runtime release。
- `domain/agent_run/evidence.py:GovernedEvidenceItem/GovernedEvidenceBundle` 为不可变且维持 hash/revision 与 request-plan-scope-runtime 闭包。`application/execution_evidence_orchestrator.py` 是有界 Execution -> admission -> bundle -> sufficiency/delta 链，`execution_evidence_analysis_adapter.py` 再交给 Analysis。`domain/evidence/ingestion.py:EvidenceAdmissionGate` 可复用，但尚未检验 KB Release/Revision/chunk、tombstone 或紧急下线。
- `application/evidence_citation_catalog_v1.py:EvidenceCitationCatalogBuilderV1` 是 Evidence 到 `CitationCatalogV1` 的单一安全映射；`domain/agent_run/delivery_v1.py` 要求 catalog bijection 并绑定 Analysis/request/grant。Batch 6 应在此链补齐 KB lineage 和 Delivery 前复核；默认保持公开 Citation V1，不改 SSE，而在服务端 catalog/evidence 保存完整链。
- 旧 chat path 还在 `chat_service.py` 从 evidence 调 `citation_items_from_evidence` 并重新编号；这是第二 Citation mapping 风险。Flag-on 不得静默掉入该无版本路径。
- `domain/observability/lineage.py:TraceLineageRecorder` 只记录传入的应用 `release_id`。KB snapshot/release trace 必须是安全、payload-free 的 ref/hash/count，不能将业务载荷写入 trace/checkpoint。

### 5. API、SSE、shared-types 兼容要求

现有事件定义和解析链完整覆盖：

`apps/api/app/schemas/events.py` -> `packages/shared-types/src/events.ts` -> `apps/web/src/types/events.ts` -> `apps/web/src/utils/sseParser.ts`。

`CitationItem` 仍是 file/table/page/span 等旧展示字段；`RetrievalEvent.resource_selection` 有 `catalog_hash`，无 KB Release；Start/Done 无 trace/release，`answer_view` 可选。若 Owner 要公开版本 lineage，Batch 6 同批必须改动这四端、`chat_service.py` 投影和对应后端/shared/web regression tests（及必要时 `answer-view-model.ts`、`delivery.ts`）。否则维持前端形状，完整 lineage 留在服务端的 Evidence/CitationCatalog，以 `evidence_id` 验证。

## 后续实际候选文件与测试矩阵

| Batch | 主要候选文件（以实施时合同为准） | 必需测试重点 |
| --- | --- | --- |
| 1 | 新增 `domain/knowledge_base/{documents,releases,change_jobs,snapshots,ports,errors}.py`、`infrastructure/persistence/sqlite_knowledge_base_version_store.py`；修改 `registry.py`、`index_registry.py`、`persistence/{tables,db,sqlite_registry}.py`；新增 Alembic revisions 和 release contract/migration/store tests。 | frozen/forbid、稳定 hash、跨 KB、immutable、空库/0021->head/round-trip、FK/unique/trigger、并发 CAS。 |
| 2 | `storage/file_store.py`、`domain/ingestion/models.py`、`sqlite_registry.py`、`api/{documents,admin}.py`、`schemas/documents.py`、`container.py`、`core/config.py` 与 `.env`/example/YAML mirrors；新增 document revision/change service/store tests。 | Blob 不覆盖、Revision/ContentVersion、tombstone、幂等、恢复、跨 KB、Flag on/off。 |
| 3 | `index_rebuild_service.py`、`ingestion_{service,index_publisher,evidence_builder}.py`、`index_registry.py`、`retrieval/metadata.py`、`vector/base.py`、table-fact repository/SQLite repos；新增 profile builder、release builder/validator tests。 | immutable manifest、hash/content binding、embedding 失败、unknown document、table-fact typed deny 或 Release binding、active pointer 不变。 |
| 4 | KB release activation/CAS service/store、`index_registry.py`、`container.py`、activation event/rollback tests。 | 并发 activate 仅一方成功、原子 pointer、审计、rollback、baseline 证明。 |
| 5 | 新增 `application/knowledge_base_snapshot_service.py`（或授权后定名）及 request snapshot test；修改 authorized catalog/routing、`answer_service.py`、`retrieval_service.py`、`retrieval/planner.py`、`chat_service.py`、`execution_control_context.py`、`container.py`、`state_v2.py`、`artifact_resolver.py`、trace 与配置 mirrors。 | ScopeGrant 后一次性快照、禁止二次 active 解析、A/B 请求固定、多 KB、flag on/off/fail-closed、模型伪造 KB ID 拒绝。 |
| 6 | 新增 `application/knowledge_base_access_guard.py`、`test_knowledge_base_realtime_security.py`、`test_knowledge_base_evidence_lineage.py`；修改 evidence/agent-run/citation/delivery/document runtime/chat/citations，若外露字段再改 SSE/shared/web files。 | revoke/tombstone/emergency 三次复核、Evidence/Citation/Delivery lineage、Citation 单一来源、无证据 claim 拒绝。 |
| 7 | `api/knowledge_base_releases.py`、retention service、KB release/GC CLI、`knowledge_base_runtime_service.py`、admin/console、`main.py`、operating guide/API docs、acceptance fixture/test。 | job/retry/recovery、retention/GC guards、A/B snapshot、全链 fail-closed、Fake adapter 冻结验收。 |

既有可复用测试包括：`test_stable_index_rebuild.py`、`test_gate_p8.py`、`test_persistence_sqlite.py`、`test_documents_api.py`、`test_admin.py`、`test_authorized_scope_grant.py`、`test_authorized_resource_catalog.py`、`test_authorized_resource_routing_service.py`、`test_execution_scope_binding_v1.py`、`test_execution_result_contract_v1.py`、`test_execution_evidence_orchestrator_v1.py`、`test_evidence_{provenance,ingestion_policy,bundle_revision,layer_isolation}_v1.py`、`test_citation_single_source_v1.py`、`test_{analysis_output,delivery,answer_view_model}_contract_v1.py`、`test_document_rag_primary_{runtime,chat}.py`、`test_chat_delivery_view_sse_v1.py`、`test_resource_selection_sse_contract.py`、`test_trace_{lineage,data_safety}_v1.py` 和 `tests/evaluation/test_execution_evidence_frozen_eval.py`。它们不覆盖上述 KB Release snapshot、激活 race 或三次实时复核缺口。

## Owner 决策清单（Gate 0.5 前必须逐项书面确认）

以下均不能从代码推断，且对应实施计划第 3 节的全部前置决策：

1. （审计当时待确认，现已解决）五层 ADR 是否为正式主链；根 `AGENTS.md`、README 和残留四层表述如何治理。
2. `file_id` 是否冻结为稳定 `document_id`，以及既有行回填/兼容策略。
3. 是否采用“不可变版本引用与 manifest + 可变活动指针 + ActivationEvent”。
4. 表格事实是否属于 `KnowledgeBaseRelease`；若否，新 snapshot 路径必须拒绝 table-fact。
5. ProfileIndex 的跨库共享画像拓扑，或授权候选内 SQLite 画像向量拓扑；不得逐 KB 建无法跨库召回的集合。
6. 逐库还是一次性迁移，以及已迁移 KB 与旧 KB 同请求时的明确兼容语义。
7. 文件重命名是否属于创建新 ContentVersion 的版本化元数据变更。
8. 原始 Revision、历史 Release、Citation 重现、回滚窗口及合规硬删除保留周期。
9. 是否单租户；否则 tenant/workspace 的权威持久化字段。
10. 是否在前端公开 Citation 版本号；默认保持展示兼容并在服务端保留完整 lineage。
11. KB 数量、文档规模、最大构建时间、快照大小、RPO 和 RTO。
12. 哪些现有 KB 满足 baseline 导入条件；不得由 KB 名称自动生成或发布业务画像。

还须确认 Shadow/Comparison/Canary 的退役结论以及当前 `feature/entity-registry-v1` 分支和上述既有未提交学习文档的处置，之后方可创建短期实施分支。

## 已执行检查与结果

| 命令 | 结果 |
| --- | --- |
| `git status --short --branch` | 已记录既有改动；本批未覆盖、stash、reset 或提交。Git 同时警告无权读取用户全局 ignore 文件。 |
| `cd apps/api; alembic heads` | 通过：`20260813_0023 (head)`。 |
| `cd apps/api; alembic history --verbose` | 通过：单一 revision 链；最新三项为 `0021 -> 0022 -> 0023`。 |
| `cd apps/api; alembic current` | 完成：当前为 `20260725_0021`，落后 head。 |
| 计划规定的五个 pytest 文件，`--basetemp=.tmp/pytest-kb-release-audit` | 首次未通过：临时目录删除权限导致 36 error / 18 passed；未发现断言失败。 |
| 同五个测试文件按文件拆分，分别使用新的隔离 `--basetemp` | 通过：15 + 5 + 18 + 4 + 12 = 54 passed，五个命令退出码均为 0。 |

## Batch 0 停止点

Batch 0 到此结束。不得据此创建 migration、修改 runtime 或进入 Batch 1；下一步仅为 Owner 审阅本审计并作出上述 Gate 0.5 决策。

## Owner Gate 0.5 决策记录（2026-08-15）

Owner 已于 2026-08-15 书面确认以下实施语义；它们是后续合同和测试的权威输入：

1. 五层 ADR 是正式主链；根治理文档中的四层表述已于 2026-08-21 按独立治理完成同步。Shadow、Comparison、Canary 正式退役，不得恢复。
2. 现有 `file_id` 冻结为稳定 `document_id`；既有记录直接沿用该身份，不重新生成 ID。
3. KB Release 采用不可变版本引用和 manifest、可变活动指针、append-only ActivationEvent。
4. table-fact 属于 KnowledgeBaseRelease，必须显式绑定版本；snapshot 路径不得读取无版本 table-fact。
5. ProfileIndex 使用跨库共享画像索引；自动选库仍须先限定在 ScopeGrant 授权候选内。
6. 现有 KB 逐库迁移；同一请求混合已迁移 KB 和 legacy KB 时明确拒绝，不做部分成功或静默回退。
7. 文件重命名属于版本化元数据变化，创建新 ContentVersion。
8. Revision、历史 Release、Citation 复现资料和回滚资料暂定保留 360 天；合规硬删除仍需独立受控流程。
9. 第一版按单租户实现，不新增推测性的 tenant/workspace 字段。
10. 公开 Citation 保持现有前端展示兼容；完整版本 lineage 保存在服务端 Evidence/CitationCatalog。
11. 单个 KB 上限 1000 个文件；候选 Release 构建硬时限 4 小时；请求快照上限 512 KiB；RPO 24 小时；RTO 4 小时。
12. Owner 批准所有现有 KB 作为 baseline 导入候选；仍须逐库验证原文 hash、manifest、索引产物和画像审批，验证失败不得导入或自动发布。
13. 批次工作使用短期分支 `codex/batch-knowledge-base-release-snapshot`；既有未提交学习文档保持原样，不纳入批次提交。

该记录完成业务语义决策门；Batch 1 是否可开始仍取决于 Batch 0 定向测试 Gate 和分支/工作区保护检查。
