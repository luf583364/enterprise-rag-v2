# 知识库收口与语义自动选库：Batch 0 发布基线

- 审计时间：2026-08-17T14:44:52+08:00
- 审计范围：`Knowledge Base Cutover and Semantic Auto-Routing` Batch 0
- 工作方式：只读检查；唯一新增的 Git 工作树条目为本报告。计划要求的 pytest/Vitest/build 只产生被忽略的测试临时物或前端构建产物
- 明确未执行：运行代码修改、数据库写入或迁移、Feature Flag 修改、服务启动、真实流量、commit、stash、reset、checkout、clean，以及 Batch 1

## 1. 结论

1. 当前分支与计划一致，为 `codex/batch-knowledge-base-release-snapshot`；HEAD 为 `05cff93`。
2. 报告创建前，`git status --porcelain=v1` 有 182 个状态条目：109 个已跟踪修改、73 个未跟踪入口。它们均为既有工作树内容，本批未清理或覆盖。
3. 默认应用状态 profile 已处于 Alembic `20260816_0026`，`integrity_check=ok`、`foreign_key_check=0`，Alembic metadata 无待生成变更。
4. 8 个真实 KB 仍全部为 `migration_state=legacy`，6 个 active、2 个 deleted；没有 active Release、ProfileVersion、ActivationEvent 或私有 Citation Catalog。当前还没有任何可切入 Release v1 的真实 KB。
5. 当前根 `.env` 的 Release pipeline、snapshot pinning、Document Primary、Delivery View、governed report narratives 均为 `false`，因此本工作站的配置事实是 **`legacy-safe`**。`application.local.yaml` 仍表达 `true` 的 release-verification 意图，运行手册和三个测试也仍按 local-on 叙述/断言，存在明确漂移。
6. 现有一致性在线备份可验证，但它是 `20260815_0025` 的 pre-0026 恢复点，不是可直接用于试点的 `0026` 验证克隆。本轮受“只读、仅新增报告”约束，没有创建新克隆。
7. 后端功能回归没有发现新失败；全量仅有 3 个已知配置断言失败。KB 冻结验收、前端测试和 build 均通过。

**Batch 0 报告交付已完成，但进入 Batch 1 的环境 Gate 尚未放行。** 在后续批次前，Owner 仍需确认隔离验证 profile/克隆路径，并从一致性备份恢复到新位置、升级到 `0026`、重新校验；不得把默认应用状态数据库作为首个 Release 试点写目标。

## 2. Git 与差异基线

| 检查 | 事实 |
| --- | --- |
| Branch | `codex/batch-knowledge-base-release-snapshot` |
| HEAD | `05cff93` |
| 报告前状态条目 | 182 |
| 已跟踪修改 | 109 |
| 未跟踪入口 | 73 |
| `git diff --check` | PASS，退出码 0 |
| 非阻断提示 | `apps/api/app/domain/identity/models.py` 存在既有 CRLF→LF 提示 |
| Git 全局 ignore | 当前进程无权读取用户级 ignore 文件；`git status` 仍成功完成，本报告按其实际输出记录 |

完整的报告前 `git status --short --branch` 快照见附录 A。创建本报告后，工作树会额外出现本报告自身这一条允许的未跟踪文件。

## 3. Alembic 与默认数据库只读事实

| 检查 | 结果 |
| --- | --- |
| `alembic heads` | `20260816_0026 (head)` |
| `alembic current` | `20260816_0026 (head)` |
| `alembic check` | `No new upgrade operations detected.` |
| SQLite `integrity_check` | `ok` |
| SQLite `foreign_key_check` | 0 条 |
| SQLite trigger 数 | 30 |
| 默认 profile 字节数 | 271,335,424 |
| 默认 profile SHA-256 | `58664674E49F2613D167AE3511EABF3505245769A534EEDCD1B6114B15CA04CA` |

默认 profile 的 hash 是共享读方式取得的现场信息，不代替一致性在线备份；普通独占读取因另一个文件句柄而被拒绝。审计期间端口 5100 没有 API listener，数据库最后写入时间早于本轮测试，所有 SQL 检查均使用只读连接。

### 3.1 当前数据规模

| 项目 | 数量/状态 |
| --- | --- |
| Knowledge bases | 8（6 active，2 deleted） |
| Migration state | 8/8 `legacy` |
| KB row version | 8/8 为 0 |
| Active Release pointer | 0 |
| Emergency-disabled KB | 0 |
| Legacy ingestion jobs | 43（42 ready/enabled，1 failed/enabled） |
| Legacy TableFacts | 379 |
| Legacy vector records | 8,383 |
| Legacy index rows | 2（1 active，1 failed） |
| Versioned Documents / Revisions / ContentVersions | 0 / 0 / 0 |
| Profile drafts / ProfileVersions / ProfileIndexVersions | 0 / 0 / 0 |
| Versioned document indexes / TableFact indexes | 0 / 0 |
| Releases / ChangeJobs / ActivationEvents | 0 / 0 / 0 |
| Private server Citation Catalogs | 0 |

## 4. Baseline 资格复核

本轮直接调用只读 baseline source，对当前 0026 默认 profile 和 legacy raw 做了逐库重验；没有调用 `apply`，没有生成 plan 文件。

| KB | 本轮只读结果 | 文档数/阻断码 | 决策 |
| --- | --- | --- | --- |
| `PP` | candidate | 14 | 仅内容 baseline 候选；仍须重建两类索引并人工批准 Profile |
| `xlsx` | candidate | 1 | 仅内容 baseline 候选；旧 active index 不可导入 |
| `xls和xlsx` | candidate | 1 | 仅内容 baseline 候选 |
| `知识库` | candidate | 15 | 仅内容 baseline 候选 |
| `kb1` | blocked | `KNOWLEDGE_BASE_BASELINE_HASH_MISSING` | 整库阻断，不得跳过坏文档 |
| `pdf` | blocked | `KNOWLEDGE_BASE_BASELINE_HASH_MISSING` | 整库阻断，仍需 Owner 处置源事实漂移 |
| `smoke` | blocked | `KNOWLEDGE_BASE_BASELINE_KB_NOT_ACTIVE` | deleted，不导入 |
| `word` | blocked | `KNOWLEDGE_BASE_BASELINE_KB_NOT_ACTIVE` | deleted，不导入 |

这与 2026-08-16 资格报告的业务结论一致。迁移 head 已从 0025 前进到 0026，但没有新增任何版本化 KB lineage，也没有改变四个内容候选和四个阻断项。

## 5. 备份、恢复与验证克隆决策

### 5.1 已有一致性恢复点

审计核验了 profile `pre-0026-online-backup`：

| 项目 | 事实 |
| --- | --- |
| 创建方法 | SQLite online backup |
| Alembic revision | `20260815_0025` |
| SQLite integrity | `ok` |
| Foreign-key violations | 0 |
| 数据库字节数 | 271,290,368 |
| 数据库 SHA-256 | `2DED2017D30A13DFE9D85791E54FC5CEC6A86652398F615503FFB615B6252752` |
| Manifest SHA-256 | `05BBE310BED085983EA90B90ED913F417FA17F03029558FB31BDD44FFD21C2EF` |
| Raw documents | 107 files / 155,711,626 bytes |
| Raw aggregate SHA-256 | `46F90C5C2EFB67C8E0907489CAE0B74C2D0AC62AFE681DFB0C324D08DA70D857` |
| Release descriptors | 3 files / 2,148 bytes |
| Descriptor aggregate SHA-256 | `4E276774526A773E4854E3AA23B530266613CD84CEC25CC4DD43B8D7EC2D68C2` |
| Raw state SHA-256 | `DD9D166700BB47A7B908845724FA8F98373B0BC7885347E81F9B99D68892500F` |
| Release rows at backup | 0 |

数据库 hash、raw/release 文件数量与字节数、raw state hash 均与 manifest 一致。该恢复点满足“作为恢复输入继续验证”的条件，但仍须在隔离的新 profile 中恢复并升级到 0026，才能成为 Batch 2 的 Release 试点克隆。

### 5.2 本轮环境决策

- 当前工作站模式（按根 `.env` 的事实分类）：**`legacy-safe`**；该分类不等于 Owner 已批准后续切流。
- 默认数据库用途：仅保留当前 legacy 兼容运行和只读审计；禁止用于首次 Release apply/build/activate。
- release-verification profile：**尚未创建或确认**。
- 推荐后续动作：Owner 指定一个不覆盖默认数据库的隔离 profile；从上述一致性恢复点恢复，执行 `0025 -> 0026` 升级、完整性/外键/active Release 重开检查，再单独决定是否进入 Batch 1/2。
- 本轮没有修改根 `.env`。继续保持 KB Release/Snapshot 相关开关为 `false` 是当前唯一安全选择。

## 6. Feature Flag 四面与文档漂移

| 能力 | 根 `.env` | local YAML | `.env.example` / example YAML | 代码默认 | 当前结论 |
| --- | --- | --- | --- | --- | --- |
| KB Release pipeline | false | true | false / false | false | runtime 为 legacy-safe；local mirror 漂移 |
| KB Snapshot pinning | false | true | false / false | false | 未启用，避免 8 个 legacy KB fail closed |
| Document RAG Primary v1 | false | true | false / false | false | 未切 Primary |
| Delivery View Model v1 | false | true | false / false | false | 未切 Delivery View |
| Governed report narratives v1 | false | true | false / false | false | 未启用 |

其他 Query Routing 本地开关仍为 `true`；`test_goal_routing_config` 的首个不一致项精确是 `FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE=false`。

已确认的漂移：

1. `system_operating_guide.md` 仍在 Release pipeline、snapshot pinning、governed narratives 和 Document Primary 段落中声称本地 `.env=true`。
2. `application.local.yaml` 仍表达 full-verification intent，而根 `.env` 是运行源事实且保持 false。
3. 三个测试仍要求 local-on，因此后端全量稳定出现三项配置失败。Batch 0 不修改这些断言，也不通过改配置使测试变绿。

## 7. 验证结果

### 7.1 后端全量

命令：`pytest -q --basetemp=.tmp/pytest-kb-closure-b0`

- Collected：2,195
- Passed：2,187
- Skipped：5
- Failed：3

失败均为配置事实漂移：

1. `test_goal_routing_config.py::test_query_routing_flags_are_on_locally_and_safe_in_every_mirror`
   - 实际：根 `.env` 的 `FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE=false`
   - 期望：`true`
2. `test_governed_report_narratives_config.py::test_governed_report_narratives_configuration_surfaces_are_auditable`
   - 实际：根 `.env` 不含 `FF_V2_GOVERNED_REPORT_NARRATIVES_V1=true`，当前为 false
   - 期望：`true`
3. `test_knowledge_base_snapshot_config.py::test_knowledge_base_snapshot_pinning_is_on_locally_and_safe_in_mirrors`
   - 实际：根 `.env` 的 `FF_V2_KNOWLEDGE_BASE_SNAPSHOT_PINNING=false`
   - 期望：`true`

三个 traceback 均停在配置断言，没有进入运行服务或客户数据路径。

安全保存的 traceback 如下。第二项的 pytest assertion 原本会展开整个根 `.env` 文本；依据本计划“不得打印 `.env`”的约束，该值被显式净化，保留失败位置、断言和期望值。

```text
______ test_query_routing_flags_are_on_locally_and_safe_in_every_mirror _______

    if runtime is not None:
>       assert runtime[env_name] == "true"
E       AssertionError: assert 'false' == 'true'
E         - true
E         + false

app/tests/test_goal_routing_config.py:59: AssertionError
```

```text
____ test_governed_report_narratives_configuration_surfaces_are_auditable _____

    if runtime_text is not None:
>       assert f"{_ENV}=true" in runtime_text
E       AssertionError: assert 'FF_V2_GOVERNED_REPORT_NARRATIVES_V1=true'
E         in <root .env text redacted by data-safety policy>

app/tests/test_governed_report_narratives_config.py:47: AssertionError
```

```text
___ test_knowledge_base_snapshot_pinning_is_on_locally_and_safe_in_mirrors ____

>   assert runtime[_ENV] == "true"
E   AssertionError: assert 'false' == 'true'
E     - true
E     + false

app/tests/test_knowledge_base_snapshot_config.py:59: AssertionError
```

### 7.2 KB 冻结验收

命令：`pytest tests/evaluation/test_knowledge_base_release_snapshot_acceptance_v1.py -q --basetemp=.tmp/pytest-kb-closure-b0-acceptance`

- 结果：10 passed
- 退出码：0
- 用时：28.05s

### 7.3 前端

| 命令 | 结果 |
| --- | --- |
| `npm --prefix apps/web run test` | 64 files / 232 tests passed |
| `npm --prefix apps/web run build` | PASS，2,596 modules transformed |
| `npm --prefix apps/web run lint` | PASS，0 errors / 1 warning |

唯一 lint warning 是 `apps/web/src/modules/console/pages/TracesPage.vue:262` 的既有 `vue/no-lone-template`。

## 8. Batch 0 Gate 与停止点

| Gate | 状态 |
| --- | --- |
| 只新增一份基线报告 | PASS |
| 未修改运行代码、数据库、Flag 或 migration | PASS |
| Git/Alembic/数据库/资格事实已冻结 | PASS |
| 后端功能回归与 KB 冻结验收已记录 | PASS（后端含 3 个已知配置失败） |
| 前端 test/build/lint 已记录 | PASS |
| 当前运行模式已判定 | `legacy-safe` |
| 0026 隔离验证克隆与恢复路径经 Owner 确认 | **PENDING / BLOCKS NEXT BATCH** |
| 进入 Batch 1 | **NO-GO；本报告处停止** |

后续若继续，必须先由 Owner 明确验证 profile，完成隔离恢复与 0026 校验；不能仅因实现和冻结验收通过就对默认数据库开 Release/Snapshot flags。

## 附录 A：报告创建前的完整 Git 状态快照

```text
## codex/batch-knowledge-base-release-snapshot
 M .env.example
 M apps/api/app/api/admin.py
 M apps/api/app/api/auth.py
 M apps/api/app/api/chat.py
 M apps/api/app/api/documents.py
 M apps/api/app/application/analysis_directive_service.py
 M apps/api/app/application/analysis_passive_shadow.py
 M apps/api/app/application/analysis_shadow_runner.py
 M apps/api/app/application/answer_service.py
 M apps/api/app/application/answer_view_projector_v1.py
 M apps/api/app/application/artifact_resolver.py
 M apps/api/app/application/authorized_resource_catalog.py
 M apps/api/app/application/authorized_resource_routing_service.py
 M apps/api/app/application/chat_service.py
 M apps/api/app/application/container.py
 M apps/api/app/application/delivery_shadow_v1.py
 M apps/api/app/application/document_rag_primary_runtime.py
 M apps/api/app/application/document_table_data_view_projector_v1.py
 M apps/api/app/application/evidence_citation_catalog_v1.py
 M apps/api/app/application/execution_evidence_shadow.py
 M apps/api/app/application/goal_routing_service.py
 M apps/api/app/application/index_rebuild_service.py
 M apps/api/app/application/ingestion_evidence_builder.py
 M apps/api/app/application/ingestion_index_publisher.py
 M apps/api/app/application/ingestion_service.py
 M apps/api/app/application/knowledge_scope_registry_provider.py
 M apps/api/app/application/legacy_execution_intent_adapter.py
 M apps/api/app/application/operation_snapshot_service.py
 M apps/api/app/application/report_delivery_snapshot_v1.py
 M apps/api/app/application/report_service.py
 M apps/api/app/application/retrieval_service.py
 M apps/api/app/application/sse.py
 M apps/api/app/application/tool_payload_adapters.py
 M apps/api/app/core/config.py
 M apps/api/app/domain/agent_run/answer_view_model.py
 M apps/api/app/domain/agent_run/delivery_ports.py
 M apps/api/app/domain/agent_run/execution_result.py
 M apps/api/app/domain/agent_run/resource_selection.py
 M apps/api/app/domain/agent_run/state_v2.py
 M apps/api/app/domain/context/agent.py
 M apps/api/app/domain/context/working_memory.py
 M apps/api/app/domain/evidence/candidates.py
 M apps/api/app/domain/evidence/normalizers.py
 M apps/api/app/domain/evidence/provenance.py
 M apps/api/app/domain/generation/evidence_table.py
 M apps/api/app/domain/identity/models.py
 M apps/api/app/domain/ingestion/parsers/pdf_parser.py
 M apps/api/app/domain/ingestion/xlsx_normalization.py
 M apps/api/app/domain/knowledge_base/index_registry.py
 M apps/api/app/domain/knowledge_base/registry.py
 M apps/api/app/domain/observability/badcase_review_link.py
 M apps/api/app/domain/observability/lineage.py
 M apps/api/app/domain/query_routing/intent_taxonomy.py
 M apps/api/app/domain/query_routing/query_envelope.py
 M apps/api/app/domain/query_routing/query_handling_policy.py
 M apps/api/app/domain/reporting/snapshot.py
 M apps/api/app/domain/retrieval/evidence.py
 M apps/api/app/domain/retrieval/planner.py
 M apps/api/app/domain/table_facts/repository.py
 M apps/api/app/infrastructure/llm/factory.py
 M apps/api/app/infrastructure/persistence/db.py
 M apps/api/app/infrastructure/persistence/sqlite_registry.py
 M apps/api/app/infrastructure/persistence/sqlite_report_store.py
 M apps/api/app/infrastructure/persistence/tables.py
 M apps/api/app/infrastructure/reporting/html_renderer.py
 M apps/api/app/infrastructure/reporting/xlsx_renderer.py
 M apps/api/app/infrastructure/storage/file_store.py
 M apps/api/app/infrastructure/vector/base.py
 M apps/api/app/infrastructure/vector/memory_store.py
 M apps/api/app/infrastructure/vector/sqlite_store.py
 M apps/api/app/main.py
 M apps/api/app/schemas/chat_ingress.py
 M apps/api/app/schemas/documents.py
 M apps/api/app/tests/test_admin.py
 M apps/api/app/tests/test_authorized_resource_catalog.py
 M apps/api/app/tests/test_authorized_resource_routing_service.py
 M apps/api/app/tests/test_chat_delivery_view_sse_v1.py
 M apps/api/app/tests/test_container_wiring.py
 M apps/api/app/tests/test_delivery_planner_v1.py
 M apps/api/app/tests/test_document_rag_primary_chat.py
 M apps/api/app/tests/test_document_rag_primary_runtime.py
 M apps/api/app/tests/test_document_table_data_view_projector_v1.py
 M apps/api/app/tests/test_documents_api.py
 M apps/api/app/tests/test_goal_routing_config.py
 M apps/api/app/tests/test_goal_routing_service.py
 M apps/api/app/tests/test_identifier_hybrid_retrieval.py
 M apps/api/app/tests/test_ingestion_pipeline_modules.py
 M apps/api/app/tests/test_intent_taxonomy_v1.py
 M apps/api/app/tests/test_legacy_execution_intent_adapter.py
 M apps/api/app/tests/test_minimal_clarification_v1.py
 M apps/api/app/tests/test_owned_session_message_store.py
 M apps/api/app/tests/test_pdf_layout_noise.py
 M apps/api/app/tests/test_persistence_sqlite.py
 M apps/api/app/tests/test_query_handling_policy_v1.py
 M apps/api/app/tests/test_query_understanding_prompt_v1.py
 M apps/api/app/tests/test_release_smoke_script.py
 M apps/api/app/tests/test_report_delivery_export_v1.py
 M apps/api/app/tests/test_report_delivery_snapshot_v1.py
 M apps/api/app/tests/test_report_html_preview.py
 M apps/api/app/tests/test_resource_scope_request_contract.py
 M apps/api/app/tests/test_retrieval_answer.py
 M apps/api/app/tests/test_route_plan_cutover.py
 M apps/api/app/tests/test_showcase_preflight.py
 M apps/api/config/application.example.yaml
 M apps/web/src/api/business.test.ts
 M docs/architecture/system_operating_guide.md
 M docs/learning/engineering-memory.md
 M docs/learning/troubleshooting-playbook.md
 M tests/evaluation/README.md
?? apps/api/alembic/versions/20260815_0024_schema_bootstrap_integrity.py
?? apps/api/alembic/versions/20260815_0025_knowledge_base_release_schema.py
?? apps/api/alembic/versions/20260816_0026_private_server_citation_catalogs.py
?? apps/api/app/api/knowledge_base_releases.py
?? apps/api/app/application/authorized_knowledge_base_snapshot_service.py
?? apps/api/app/application/knowledge_base_access_guard.py
?? apps/api/app/application/knowledge_base_baseline_service.py
?? apps/api/app/application/knowledge_base_change_service.py
?? apps/api/app/application/knowledge_base_evidence_membership.py
?? apps/api/app/application/knowledge_base_operations_service.py
?? apps/api/app/application/knowledge_base_profile_index_artifact_store.py
?? apps/api/app/application/knowledge_base_profile_index_builder.py
?? apps/api/app/application/knowledge_base_release_builder.py
?? apps/api/app/application/knowledge_base_release_service.py
?? apps/api/app/application/knowledge_base_release_validator.py
?? apps/api/app/application/knowledge_base_retention_service.py
?? apps/api/app/application/knowledge_base_snapshot_artifact_resolver.py
?? apps/api/app/cli/knowledge_base_baseline.py
?? apps/api/app/cli/knowledge_base_gc.py
?? apps/api/app/cli/knowledge_base_release.py
?? apps/api/app/domain/knowledge_base/baseline.py
?? apps/api/app/domain/knowledge_base/change_jobs.py
?? apps/api/app/domain/knowledge_base/documents.py
?? apps/api/app/domain/knowledge_base/errors.py
?? apps/api/app/domain/knowledge_base/evidence_lineage.py
?? apps/api/app/domain/knowledge_base/ports.py
?? apps/api/app/domain/knowledge_base/releases.py
?? apps/api/app/domain/knowledge_base/snapshots.py
?? apps/api/app/infrastructure/persistence/sqlite_authorized_knowledge_base_snapshot_source.py
?? apps/api/app/infrastructure/persistence/sqlite_knowledge_base_baseline_source.py
?? apps/api/app/infrastructure/persistence/sqlite_knowledge_base_change_store.py
?? apps/api/app/infrastructure/persistence/sqlite_knowledge_base_retention_store.py
?? apps/api/app/infrastructure/persistence/sqlite_knowledge_base_version_store.py
?? apps/api/app/infrastructure/persistence/sqlite_server_citation_catalog_store.py
?? apps/api/app/schemas/knowledge_base_releases.py
?? apps/api/app/tests/test_authorized_knowledge_base_snapshot.py
?? apps/api/app/tests/test_document_revision_storage.py
?? apps/api/app/tests/test_knowledge_base_backup_recovery.py
?? apps/api/app/tests/test_knowledge_base_baseline_bootstrap.py
?? apps/api/app/tests/test_knowledge_base_candidate_index_builder.py
?? apps/api/app/tests/test_knowledge_base_change_service.py
?? apps/api/app/tests/test_knowledge_base_evidence_lineage.py
?? apps/api/app/tests/test_knowledge_base_profile_index_artifact_store.py
?? apps/api/app/tests/test_knowledge_base_profile_index_builder.py
?? apps/api/app/tests/test_knowledge_base_realtime_security.py
?? apps/api/app/tests/test_knowledge_base_release_activation.py
?? apps/api/app/tests/test_knowledge_base_release_api.py
?? apps/api/app/tests/test_knowledge_base_release_builder.py
?? apps/api/app/tests/test_knowledge_base_release_cli_security.py
?? apps/api/app/tests/test_knowledge_base_release_concurrency.py
?? apps/api/app/tests/test_knowledge_base_release_contract.py
?? apps/api/app/tests/test_knowledge_base_release_migration.py
?? apps/api/app/tests/test_knowledge_base_release_validator.py
?? apps/api/app/tests/test_knowledge_base_retention.py
?? apps/api/app/tests/test_knowledge_base_snapshot_config.py
?? apps/api/app/tests/test_knowledge_base_snapshot_pinning.py
?? apps/api/app/tests/test_server_citation_catalog_migration.py
?? apps/api/app/tests/test_server_citation_catalog_store.py
?? apps/api/app/tests/test_sqlite_knowledge_base_version_store.py
?? docs/api/knowledge_base_release_snapshot_v1.md
?? docs/architecture/knowledge_base_release_snapshot_audit.md
?? docs/decisions/2026-08-15-knowledge-base-release-snapshot-v1.md
?? docs/handoffs/
?? docs/learning/daily/2026-08-13.md
?? docs/learning/daily/2026-08-14.md
?? docs/learning/daily/2026-08-15.md
?? docs/learning/daily/2026-08-16.md
?? docs/migration/2026-08-16-knowledge-base-baseline-eligibility.md
?? docs/plans/2026-08-15-knowledge-base-release-snapshot-sync.md
?? docs/plans/2026-08-17-kb-cutover-semantic-auto-routing.md
?? docs/runbooks/knowledge_base_backup_recovery_v1.md
?? tests/evaluation/knowledge_base_release_snapshot_acceptance_v1.jsonl
?? tests/evaluation/test_knowledge_base_release_snapshot_acceptance_v1.py
```
