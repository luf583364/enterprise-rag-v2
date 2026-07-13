# 01 · 系统全景图（P0–P9 接管审查 · 第一部分）

> 本文档为只读审查产物。基线锁定 commit `5b58958`。证据来源优先级：当前真实代码 > 测试与 Gate > `docs/reports/p0..p9_report.md` > 配置与注释。无法从代码确认者标注「待独立确认」，绝不臆测。正文中文，标识符（路径 / 类名 / 字段名 / 接口名）保留英文。

## 审查开始前的 Git 状态记录

```
$ git rev-parse HEAD
5b58958f3250500110954348440307bc4239d45e

$ git status --short
 M apps/web/src/components/AppShell.vue
 M apps/web/src/modules/console/components/MetricCard.vue
 M apps/web/src/modules/console/pages/BadCasesPage.vue
 M apps/web/src/modules/console/pages/ModelExperimentsPage.vue
 M apps/web/src/modules/console/pages/RetrievalAnalysisPage.vue
 M apps/web/src/router/index.ts
 M apps/web/src/views/HomeView.vue
 M apps/web/src/views/KnowledgeView.vue
?? .codex-screens/
?? .tmp/
?? apps/api/.pytest_local_tmp_debug/
?? apps/web/src/views/LoginView.vue
?? docs/learning/daily/2026-07-03_项目日报_中文.md
?? docs/learning/engineering-memory_中文.md
?? docs/learning/troubleshooting-playbook_中文.md

$ git log --oneline -8
5b58958 feat(codex): P9 — DB governance hardening (SecretProvider, row filters, field matrix)
cc86428 feat: finalize platform phases and UI updates
21e4a0f feat(claude): P7-P11 framework — contracts, skeletons, gate tests, Codex handoff
ccf9879 feat(claude): P6 — reproducibility spine (release stamping on the live path)
93b6c8c feat(claude): P4 — governance read views (query-catalog, datasources, exports)
5e2e2c4 feat(claude): P3 — offline experiments, retrieval analysis, release snapshots
40d659c feat(claude): P2 — trace detail, bad-candidates, router report, reject flow
0258895 feat(claude): P1 — async upload pipeline, session/message persistence
```

**工作区状态判读**：`apps/api/` 全量后端**无任何未提交改动**——后端工作树与基线 `5b58958` 逐字一致，本审查后端结论可直接锚定基线。未提交改动**全部集中在 `apps/web/` 前端**（并行前端视觉重构会话产生的漂移）加若干未跟踪文件（`LoginView.vue`、`docs/learning/*`、`.codex-screens/`、`.tmp/`）。因此：本文前端章节以基线 `5b58958`（必要处用 `git show 5b58958:<path>` 取得）为准，凡工作树前端漂移一律标注为「基线外漂移，待独立确认」，不纳入结论。

---

# 审查基线与系统边界

## 当前 commit 与审查范围

- 基线 commit：`5b58958`（`feat(codex): P9 — DB governance hardening`），即 P9 收尾提交。
- 审查范围：**P0–P9**。P10（数据集注册 / 相关性标注 IR 指标 / release 状态迁移）、P11（外部可观测性适配器）**暂停**，本文不作能力性结论。
- 项目性质：V2 重建版企业 RAG / 知识与数据问答系统。V1（两套只读参考仓库）不在本仓，亦不在审查范围。

## 当前明确「已具备」的能力（P0–P9）

| 阶段 | 能力 | 落点 |
|---|---|---|
| P0 | 持久化后端可切换（memory / sqlite）、KB / 向量 / BadCase 落库、对话生成点亮、总览聚合 | `container.py`、`overview_service.py` |
| P1 | 上传异步化（BackgroundTasks + stage/progress + logs）、会话/消息持久化 | `documents.py`、`sessions.py` |
| P2 | Trace 详情、Bad Case 候选自动筛选、router-report、reject 流 | `observability.py` |
| P3 | 离线实验 runner（冻结集）、检索分析聚合、Release 快照只读 | `experiment_service.py`、`retrieval_analysis_service.py`、`scripts/release/snapshot.py` |
| P4 | 治理只读面：query-catalog / datasources / exports | `console.py`、`governance_service.py` |
| P6 | 可复现性主轴：release manifest 扩展 + Container 启动钉住 release + 每条 QueryLog/Audit 携带 `release_id` | `release_service.py`、`snapshot.py`、`container.py` |
| P7 | Outbox（写前落库审计）+ drain worker、Evidence Store、Core/Restricted 脱敏读、执行期 Span、保留期清理 | `outbox.py`、`outbox_worker.py`、`evidence_store.py`、`span.py`、`prune_observability.py` |
| P8 | 按 KB 的 index 版本化（`kb_{kb}_v{n}`）、collection_resolver 缝、重建服务、manifest 真实 index_map | `index_registry.py`、`index_rebuild_service.py` |
| P9 | SecretProvider 接线、按角色行过滤（row_filters）、角色→字段矩阵（role_fields）、denied 审计写前落库 | `secrets.py`、`db/factory.py`、`db/catalog.py`、`db/sql_builder.py`、`db/result_policy.py` |

> 注：P5（灰度 / shadow-compare）代码存在（`shadow_compare.py`、`scripts/maintenance/smoke_test.py`、`core/gray_release.py`、`test_p5_*.py`），但不属本次 P0–P9 主线编号，本文仅登记存在性，能力细节标「待独立确认」。

## 当前「不包含 / 明确边界」的能力

- **P10 / P11 未落地**：`dataset_registry.py`、`trace_export.py`、`export_adapters.py`、`scripts/release/transition.py` 等为骨架（方法体 `NotImplementedError` 或仅协议默认实现）；`DatasetVersionRow` 表已建但**未接线**。
- **单进程架构**：无消息队列、无微服务、无向量库集群。Outbox 投递 = 单进程 `drain()`（每次 enqueue 后同步小批量 + 进程启动补偿一次），非独立 worker 进程。
- **SQLite / JSONL / 内嵌向量** 为全部执行基建。向量检索为 Python 暴力 cosine（`InMemoryVectorStore` / `SqliteVectorStore`），非专用向量引擎。
- **无真实 Vault**：`SecretProvider` 仅 `EnvSecretProvider`（读进程环境变量）。
- **无多租户 / 无真实用户体系**：会话为部署级全局；`role` 来自单一 API Key 判定（有效 key → `admin_role`，否则 `system`），非账号体系。
- **默认持久化后端为 `memory`**（`Settings.persistence_backend = "memory"`）。Outbox / Evidence / IndexVersion / 会话持久化等**仅在 `PERSISTENCE_BACKEND=sqlite` 下生效**；memory 模式下这些能力优雅降级为 None / 直写 / 单 collection。**当前 dev 运行进程实际用哪种后端、开了哪些 flag、`.env` 具体值 → 属运行态，待独立确认。**
- **可观测性沉默默认关**：`FF_V2_OBSERVABILITY=false` 时 sink 为 `NullSink`，QueryLog / Audit / Span 均不落盘。
- **真实业务 DB（Oracle / MySQL）连接行为**：示例配置中 DB slot 多为 disabled / incomplete，测试用 `InMemorySqlExecutor`。真实库连通性、row_filters / role_fields 在真实库上的最终行为 → 待独立确认。

---

# 系统总体架构

## 分层职责

- **apps/web（前端）**：Vue 3 + Pinia + vue-router 单页应用。四条主用户路由（`/`、`/dialogue`、`/qa`、`/knowledge`）+ 控制台模块（`/admin/*`）。通过 `api/*.ts` 与 `modules/console/api/*` 以 `fetch` 调用后端；SSE 用 `SseParser` 解析 `/api/chat` 流。
- **API 路由层（`app/api/*.py`）**：9 个 FastAPI router。仅负责鉴权（`require_flag` + `require_api_key` / `resolve_role`）、DTO 校验（pydantic response_model）、装配 Container 依赖并调用 Application Service。不含业务算法。
- **Application Service（`app/application/*.py`）**：编排层。`chat_service`（SSE 编排 + 生成 + 打点 + evidence/span）、`db_service`（受管 DB 问答 + 审计）、`ingestion_service` / `index_rebuild_service`（入库 / 重建）、`overview_service` / `retrieval_analysis_service` / `experiment_service`（聚合 / 离线实验）、`governance_service`（治理投影 / 导出）、`release_service`（release 读）、`outbox_worker`（投递）、`trace_export`（P11 骨架）。`container.py` 为进程级依赖装配与单例来源。
- **Domain（`app/domain/*`）**：纯业务规则，无 I/O 框架。`routing`（`decide_route` 五路由 + reason_codes）、`db`（Query Catalog / Policy / sql_builder / result_policy / slots）、`retrieval`（`RetrievalPlanner` / chunker / quality / reranker）、`context`（上下文消解）、`table_facts`（D5 映射 / 仓储 / 审核）、`knowledge_base`（registry / `index_registry`）、`observability`（records / sink 协议 / badcase 隔离门 / span）、`governance`（数据分级 taxonomy）、`ingestion`（状态机 / parser)、`evaluation`（dataset registry 骨架）、`generation`（Generator 协议）。
- **Infrastructure（`app/infrastructure/*`）**：外设适配。`persistence`（SQLAlchemy engine / `tables.py` ORM / sqlite 各 store）、`vector`（memory / sqlite 向量存储）、`observability`（`JsonlSink` / `outbox` / `evidence_store` / factory）、`secrets`（`EnvSecretProvider`）、`db`（executor 工厂 / mysql / oracle）、`llm` / `embedding` / `ocr`（模型工厂）、`storage`（`FileStore` 原始文件）。
- **存储层**：① SQLite（15 张 ORM 表，`data/app.db`）；② 向量 collection（`kb_default` 或 `kb_{kb}_v{n}`，memory 模式在内存、sqlite 模式落 `vector_records` 表）；③ JSONL 日志（`logs/query_log/{queries,audit,spans}.jsonl`）；④ Release manifest（`data/releases/*.json`）；⑤ 原始文件（`FileStore`）。

## 总体架构图（Mermaid）

```mermaid
flowchart TD
  subgraph FE["前端 apps/web (Vue3 + Pinia)"]
    Pages["Views: Home / Dialogue(/dialogue) / Chat(/qa) / Knowledge(/knowledge)"]
    Console["Console module /admin/*"]
    ApiTs["api/*.ts + modules/console/api (fetch + SseParser)"]
  end

  subgraph API["API 路由层 app/api/*.py (9 routers)"]
    R_health["health"]
    R_chat["chat  /api/chat"]
    R_sess["sessions  /api/sessions"]
    R_kb["knowledge-bases"]
    R_doc["documents"]
    R_map["mappings"]
    R_obs["observability"]
    R_admin["admin  /api/admin"]
    R_console["console  /api/admin"]
  end

  subgraph APP["Application Service"]
    S_chat["chat_service (SSE 编排)"]
    S_db["db_service"]
    S_ing["ingestion / index_rebuild"]
    S_ov["overview / retrieval_analysis / experiment"]
    S_gov["governance_service"]
    S_rel["release_service"]
    S_out["outbox_worker.drain"]
    Cont["container.py (依赖装配 + 启动补偿)"]
  end

  subgraph DOM["Domain"]
    D_route["routing.decide_route"]
    D_dbpol["Query Catalog / Policy / sql_builder / result_policy"]
    D_plan["RetrievalPlanner (collection_resolver)"]
    D_idx["index_registry"]
    D_bad["badcase 隔离门"]
  end

  subgraph INFRA["Infrastructure"]
    I_pers["persistence (SQLAlchemy / sqlite stores)"]
    I_vec["vector store"]
    I_sink["JsonlSink / outbox / evidence_store"]
    I_sec["EnvSecretProvider"]
    I_llm["llm / embedding factory"]
    I_file["FileStore"]
  end

  subgraph STORE["存储层"]
    DB[("SQLite 15 张表")]
    VEC[("vector collection kb_default / kb_..._vN")]
    LOG[("JSONL queries/audit/spans")]
    MAN[("Release manifest data/releases")]
    RAW[("原始文件 FileStore")]
  end

  FE --> ApiTs --> API
  API --> APP
  APP --> Cont
  APP --> DOM
  APP --> INFRA
  DOM --> INFRA
  INFRA --> STORE
```

---

# 系统数据流转总拓扑图

下图覆盖：同步请求、BackgroundTask（异步入库）、SSE 回流、进程启动补偿投递、以及前端最终展示回流。

```mermaid
flowchart TD
  User["用户"] --> UI["前端页面 /qa /dialogue /knowledge /admin/*"]

  %% ---- 同步聊天 + SSE 回流 ----
  UI -- "POST /api/chat (stream)" --> ChatR["api/chat.py"]
  ChatR --> RunStream["chat_service.run_chat_stream"]
  RunStream --> Ctx["context 消解"] --> RouteD["routing.decide_route"]
  RouteD -->|doc/hybrid| Ans["answer_service + RetrievalPlanner"]
  RouteD -->|db| DbS["db_service.query"]
  Ans --> Vec[("vector collection")]
  DbS --> Cat["Query Catalog + Policy + result_policy"]
  DbS --> AuditW["_record_audit"]
  AuditW -->|"有 outbox: enqueue 写前落库"| OutboxT[("observability_outbox")]
  AuditW -->|"drain 投递"| Sink["JsonlSink"]
  RunStream -- "SSE: start/context/route/retrieval/answer_delta/citations/done" --> UI
  RunStream -->|"DONE 后 fire-and-forget"| QLog["QueryLogRecord → queries.jsonl"]
  RunStream -->|"citations 后 fire-and-forget"| Ev[("evidence_packs")]
  RunStream -->|"各阶段边界 fire-and-forget"| Span["SpanRecord → spans.jsonl"]

  %% ---- 异步上传 BackgroundTask ----
  UI -- "POST /knowledge-bases/{kb}/documents (async_mode)" --> DocR["api/documents.py"]
  DocR -->|"立即返回 job(uploaded)"| UI
  DocR -. "BackgroundTasks: _run_async_ingest" .-> Ingest["ingestion_service.ingest"]
  Ingest --> StageLog[("ingestion_jobs.stage/progress + ingest_logs")]
  Ingest --> VecW[("向量 upsert → collection (resolver 定向)")]
  UI -- "轮询 GET /api/documents/{job} + /logs" --> DocR

  %% ---- 进程启动补偿 ----
  Boot["Container.__init__ (进程启动)"] -->|"pin release_id"| Manifest[("data/releases/*.json")]
  Boot -->|"drain(outbox) 清欠账"| OutboxT
  OutboxT --> Sink

  %% ---- 观测/治理只读回流 ----
  UI -- "GET /api/observability/* /api/admin/*" --> ReadAPI["observability.py / console.py"]
  ReadAPI --> QLog
  ReadAPI --> Sink
  ReadAPI --> Ev
  ReadAPI --> Span
  ReadAPI --> DBTables[("SQLite: kb/jobs/badcase/index_versions/experiment_runs")]
  ReadAPI --> Manifest
  ReadAPI -- "Core/Restricted 脱敏后 JSON" --> UI
```

**关键回流语义**：
- **SSE 回流**：`run_chat_stream` 是 async generator，`api/chat.py` 用 `chat_event_stream(...)`（`application/sse.py`）转 `text/event-stream`；前端 `SseParser` 逐事件驱动 store，页面增量渲染。
- **BackgroundTask**：`async_mode=true` 时上传接口先返回 `uploaded` job，`BackgroundTasks` 后台跑 `_run_async_ingest`，通过 `on_stage` 回调把 `stage/progress` 写回 `ingestion_jobs` 并 `append_log`；前端轮询 `GET /api/documents/{job_id}` 直至终态。
- **写前落库（write-before-return）**：`db_service._record_audit` 在有 `outbox` 时先 `enqueue("audit", ...)` 提交，再 best-effort `drain`；即使 sink 挂掉，审计已在 `observability_outbox` 持久。
- **启动补偿**：`Container.__init__` 中 `if self.outbox is not None: drain(self.outbox, self.observability_sink, batch=100)`，清偿上次崩溃遗留的未投递行；已投递行不重投。
- **Fire-and-forget**：QueryLog（DONE 后）、Evidence（citations 后，仅 doc/hybrid 且有 chunk/table_fact）、Span（阶段边界）三者均 try/except 包裹，失败绝不影响聊天响应。

---

# 核心数据资产与关联关系

> 关键架构事实：**QueryLog / Audit / Span 不是 SQLite 表，而是 JSONL 文件**（`JsonlSink` 写 `queries.jsonl` / `audit.jsonl` / `spans.jsonl`），仅在 `FF_V2_OBSERVABILITY=true` 时启用（否则 `NullSink`）。**Outbox / Evidence / IndexVersion / KB / Job / Session / Message / BadCase / ExperimentRun** 才是 SQLite 表，且多数仅在 `PERSISTENCE_BACKEND=sqlite` 下持久。

| 资产 | 用途 | 定义位置 | 主键 / 关联键 | 谁写 | 谁读 | 生命周期 | 敏感性 |
|---|---|---|---|---|---|---|---|
| `KnowledgeBaseRow` (`knowledge_bases`) | KB 元数据 | `persistence/tables.py` | PK `kb_id`；`collection_name` | `kb_registry.create`（`POST /api/knowledge-bases` 或 `POST /api/admin/kb`） | KB 列表 / overview kb_health / admin | active → deleted（软删） | 低（名称/ID） |
| `IngestionJobRow` (`ingestion_jobs`) | 一文件一行；job_id 兼作轮询键 | 同上 | PK `job_id`；`file_id`(unique)、`kb_id`(idx) | `upload_document` + `_run_async_ingest` + reprocess | `GET /api/documents/{job}`、admin files、overview | uploaded→parsing→chunked→indexed→ready / failed / needs_ocr | 中（文件名、错误信息） |
| `IngestLogRow` (`ingest_logs`) | 入库分阶段日志 | 同上 | PK `id`；`job_id`(idx) | `append_log`（异步入库） | `GET /api/documents/{job}/logs` | 随 job | 低 |
| `VectorRecordRow` (`vector_records`) | 持久向量记录（sqlite 后端） | 同上 | PK (`collection`,`record_id`)；`file_id`(idx) | `vector_store.upsert`（入库/重建） | 检索 `query` / `count` / `list_by_file` | 随文件；重建写新 collection，旧不覆盖 | 中（chunk 文本 = 内部内容） |
| `TableFactRow` (`table_facts`) | D5 结构化事实 | 同上 | PK `fact_id`；`kb_id`/`file_id`/`company`(idx) | 入库映射解析 | `GET .../table-facts?company=`（公司隔离） | 随文件，重处理先删后建 | 中（业务事实） |
| `ApprovedMappingRow` / `PendingReviewRow` | 表映射「学一次用多次」注册 + 审核队列 | 同上 | PK (`parser_family`,`signature_hash`) / `signature_hash` | 映射解析 / 审核 approve | 入库时匹配 / `GET /api/mappings*` | 长期 | 低-中 |
| `SessionRow` (`chat_sessions`) | 服务端会话镜像（P1-2） | 同上 | PK `session_id`；`session_type`(idx) | `POST/PATCH/DELETE /api/sessions` | `GET /api/sessions` | 前端为 ID 权威，服务端镜像；硬删 | 中 |
| `MessageRow` (`chat_messages`) | 会话消息镜像 | 同上 | PK `message_id`；`session_id`(idx) | `POST /api/sessions/{id}/messages` | `GET .../messages` | 随会话（删会话级联删消息） | 中-高（用户/助手正文） |
| `BadCaseRow` (`bad_cases`) | 离线飞轮人审队列 | 同上 | PK `case_id`；`status`(idx) | `capture_pending` / `promote` / `reject` | `GET /api/observability/badcases`、overview | pending → promoted / rejected（三态一次性） | 中（query 文本） |
| `OutboxRow` (`observability_outbox`) | 「绝不能丢」队列（audit/release_op/trace_export） | 同上 | PK `id`；`kind`/`delivered_at`(idx) | `enqueue`（DbService 审计、admin vector-clear） | `drain`（每请求 + 启动） | 投递后置 `delivered_at`；**未投递永不清理** | 中（审计载荷） |
| `EvidenceRow` (`evidence_packs`) | 一请求一份「模型看到什么」 | 同上 | PK `request_id`；`release_id`/`created_at`(idx) | `evidence_store.save`（citations 后 fire-and-forget） | `GET /api/observability/evidence/{request_id}`（脱敏） | 保留期到期删除 | 高（standalone_query + preview_text；已剔绝对路径，Restricted 类） |
| `IndexVersionRow` (`index_versions`) | 按 KB 的不可变 index 版本 | 同上 | PK `index_id`=`{kb}-v{n}`；`kb_id`/`status`(idx) | `IndexVersionRegistry` create/mark_ready/activate + 重建 | `active_collection` resolver、manifest index_map | building→ready→active→retired；每 KB 恰一 active；旧版本 collection 不删（回滚资产） | 低（计数/指纹） |
| `ExperimentRunRow` (`experiment_runs`) | 离线实验产出（P3） | 同上 | PK `run_id`；`created_at`(idx) | `ExperimentService.run`（离线，铁律#5 不碰在线） | model-experiments / retrieval-analysis | 长期 | 低-中（含 failures query 文本） |
| `DatasetVersionRow` (`dataset_versions`) | P10 数据集版本表 | 同上 | PK `version_id` | **未接线**（P10 暂停，`dataset_registry.py` 为骨架） | 无 | — | 待独立确认 |
| Query Catalog（非 DB 表） | 受管查询白名单 + P9 row_filters/role_fields | `application.example.yaml` `governed_query.catalog` → `domain/db/catalog.py` `QueryCatalog` | `id` / `query_type` | 配置（启动构建 + 校验） | `db_service`、`GET /api/admin/query-catalog`（只读投影） | 随配置；无 HTTP 写 | 低（结构；含 SQL 模板，不含密码） |
| Release Manifest（非 DB 表） | 不可变 release 快照（config/catalog/index 指纹 hash + git_commit + model + prompt_version） | `data/releases/*.json`，由 `scripts/release/snapshot.py` 生成 | `release_id`；`manifest_hash` | **仅** `snapshot.py`（无 HTTP 写） | `release_service.list_releases` / `current_release_id`（Container 启动钉住）、`GET /api/admin/releases` | 每次快照置其它为 inactive，恰一 active | 低（仅 hash，无秘密；`config_hash` 排除 databases 块） |
| audit.jsonl（JSONL） | DB 治理审计（脱敏） | `JsonlSink` → `logs/query_log/audit.jsonl` | `request_id`（关联 QueryLog） | `db_service`（经 outbox drain 或直写） | `GET /api/observability/audit`、导出 | 保留期清理 | 中（`slot_keys` 仅键名，永不含槽位值） |
| vector collection | 检索命中来源 | `vector` store；命名 `kb_default` / `kb_{kb}_v{n}` | (`collection`,`record_id`) | 入库 / 重建 upsert | `RetrievalPlanner` 检索 | 版本化不覆盖 | 中（chunk 文本） |

---

# API 与 SSE 接口目录（P0–P9 对外面）

## 路由分组鉴权总览

| Router | prefix | 门控（router 级） |
|---|---|---|
| `health` | 无 | 无 |
| `chat` | 无（`/api/chat`） | `require_flag("chat_api")` |
| `sessions` | `/api/sessions` | `require_flag("chat_api")` |
| `knowledge_bases` | `/api/knowledge-bases` | `require_flag("table_facts")` |
| `documents` | 无（`/api/...`） | `require_flag("table_facts")` |
| `mappings` | 无（`/api/mappings*`） | `require_flag("table_facts")` |
| `observability` | `/api/observability` | `require_flag("observability")`（reject/promote 另加 `require_api_key`） |
| `admin` | `/api/admin` | `require_flag("ui")` + `require_api_key` |
| `console` | `/api/admin` | `require_flag("ui")` + `require_api_key` |

## HTTP 接口清单

> 「角色」列：`require_api_key` = 需有效 API Key（`admin` 角色）；`resolve_role` = 匿名可访问但按 key 决定 Core/Restricted；「—」= 仅 flag 门控。为控制篇幅，请求/响应 DTO 以类名标注，字段细节见对应 `schemas/*.py`。

| Method + Path | 请求 / 响应 DTO | 角色 | Application Service | 读写副作用 | 前端调用位置 | 测试 | 代码定位 |
|---|---|---|---|---|---|---|---|
| GET `/healthz` | — / dict | — | — | 无 | 无（探活） | `test_health.py` | `api/health.py:13` |
| GET `/readyz` | — / dict(flags) | — | — | 无 | 无 | `test_health.py` | `api/health.py:19` |
| POST `/api/chat` | `ChatRequest` / `ChatResponse` 或 SSE | flag `chat_api` | `chat_service.run_chat[_stream]` | 写 QueryLog / Evidence / Span / Audit（经各 sink，fire-and-forget / outbox） | `api/chat.ts`（`streamChat`/`postChat`）→ `stores/chat.ts`、`stores/dialogue.ts` | `test_chat_api.py`、`test_observability.py`、`tests/evaluation/*` | `api/chat.py:20` |
| POST `/api/sessions` | `CreateSessionRequest` / `SessionDTO` | flag `chat_api`（sqlite 时 201，否则 501） | 直写 SQLAlchemy | 写 `chat_sessions` | `api/sessions.ts` → `stores/sessions.ts` | `test_gate_p1.py` | `api/sessions.py:99` |
| GET `/api/sessions` | `?session_type` / `list[SessionDTO]` | flag `chat_api` | 读 | 读 `chat_sessions` | 同上 | `test_gate_p1.py` | `api/sessions.py:84` |
| PATCH `/api/sessions/{id}` | `RenameSessionRequest` / `SessionDTO` | flag `chat_api` | 改 | 写 `chat_sessions` | 同上 | `test_gate_p1.py` | `api/sessions.py:118` |
| DELETE `/api/sessions/{id}` | — / 204 | flag `chat_api` | 删 | 删 `chat_sessions` + 级联 `chat_messages` | 同上 | `test_gate_p1.py` | `api/sessions.py:133` |
| GET `/api/sessions/{id}/messages` | `?limit` / `list[MessageDTO]` | flag `chat_api` | 读 | 读 `chat_messages` | `stores/chat.ts`/`dialogue.ts` hydrate | `test_gate_p1.py` | `api/sessions.py:147` |
| POST `/api/sessions/{id}/messages` | `AppendMessageRequest` / `MessageDTO` | flag `chat_api` | 写 | 写 `chat_messages` + bump session updated_at | 同上 | `test_gate_p1.py` | `api/sessions.py:165` |
| POST `/api/knowledge-bases` | `CreateKbRequest` / `KnowledgeBase` | flag `table_facts` | `kb_registry.create` | 写 `knowledge_bases`（409 重复） | 待独立确认（控制台走 `/api/admin/kb`） | `test_documents_api.py` | `api/knowledge_bases.py:24` |
| GET `/api/knowledge-bases` | — / `list[KnowledgeBase]` | flag `table_facts` | `kb_registry.list` | 读 | 待独立确认 | `test_documents_api.py` | `api/knowledge_bases.py:32` |
| POST `/api/knowledge-bases/{kb}/documents` | multipart(`file`,`doc_company`,`async_mode`) / `IngestionJob` | flag `table_facts` | `ingestion_service.ingest`（同步）或 BackgroundTask | 存原始文件 + 写 `ingestion_jobs` + 向量 upsert + table_facts | `api/admin.ts` `uploadDocument` → `KnowledgeView` | `test_documents_api.py`、`test_gate_p1.py` | `api/documents.py:47` |
| GET `/api/documents/{job_id}` | — / `IngestionJob` | flag `table_facts` | `container.jobs.get` | 读 | `api/admin.ts` `getJob`（轮询） | `test_gate_p1.py` | `api/documents.py:117` |
| GET `/api/documents/{job_id}/logs` | — / list | flag `table_facts` | `jobs.read_logs` | 读 `ingest_logs`（404 未知 job） | `api/admin.ts` `getJobLogs` | `test_gate_p1.py` | `api/documents.py:125` |
| GET `/api/knowledge-bases/{kb}/table-facts` | `?company` / `list[TableFact]` | flag `table_facts` | `table_fact_repo.query_by_company` | 读（公司隔离，未命中空列表） | 待独立确认 | `test_documents_api.py` | `api/documents.py:134` |
| GET `/api/mappings/review-queue` | — / `list[PendingReview]` | flag `table_facts` | review store | 读 | 待独立确认（治理/审核 UI） | `test_mappings_api.py` | `api/mappings.py:20` |
| POST `/api/mappings/review-queue/...` | approve 流 | flag `table_facts` | mapping registry | 写 `approved_mappings` | 待独立确认 | `test_mappings_api.py` | `api/mappings.py:25` |
| GET `/api/mappings` | — / `list[ApprovedMapping]` | flag `table_facts` | registry | 读 | 待独立确认 | `test_mappings_api.py` | `api/mappings.py:49` |
| GET `/api/observability/queries` | `?limit,since` / list | flag `obs` + `resolve_role` | sink read | 读 queries.jsonl（非 admin 脱敏 `answer_preview`） | `api/observability.ts` / console `getTraceQueries` | `test_observability.py`、`test_gate_p2/p7` | `api/observability.py:37` |
| GET `/api/observability/audit` | `?limit` / list | flag `obs` | sink read | 读 audit.jsonl | console `getAuditLogs` | `test_observability.py` | `api/observability.py:52` |
| GET `/api/observability/badcases` | `?status` / list | flag `obs` | `badcase_store.list` | 读 `bad_cases` | console `getBadCases` | `test_observability.py`、`test_gate_p2` | `api/observability.py:63` |
| GET `/api/observability/queries/{request_id}` | — / {query,audit} | flag `obs` + `resolve_role` | join sink | 读（P2-1，404 未知） | `TracesPage` `getQueryDetail` | `test_gate_p2.py` | `api/observability.py:89` |
| GET `/api/observability/bad-candidates` | `?limit` / list | flag `obs` | 筛选 read_queries | 读（refused/no_hits/slow） | `BadCasesPage` `getBadCandidates` | `test_gate_p2.py` | `api/observability.py:113` |
| GET `/api/observability/router-report` | — / dict | flag `obs` | 聚合 read_queries | 读 | 待独立确认（console） | `test_gate_p2.py` | `api/observability.py:134` |
| POST `/api/observability/badcases/{id}/reject` | — / record | flag `obs` + `require_api_key` | `badcase_store.reject` | 写 `bad_cases`（→rejected，409 非 pending） | `BadCasesPage` `rejectBadCase` | `test_gate_p2.py` | `api/observability.py:145` |
| POST `/api/observability/badcases/{id}/promote` | — / record | flag `obs` + `require_api_key` | `badcase_store.promote`（隔离门） | 写 `bad_cases`（→promoted，409 隔离/非 pending） | `BadCasesPage` `promoteBadCase` | `test_observability.py`、`test_auth.py` | `api/observability.py:163` |
| GET `/api/observability/evidence/{request_id}` | — / evidence pack | flag `obs` + `resolve_role` | `evidence_store.get` | 读 `evidence_packs`（非 admin 脱敏 query/preview，404 未知） | 待独立确认（Trace 详情消费） | `test_gate_p7.py` | `api/observability.py:193` |
| GET `/api/observability/spans/{request_id}` | — / list | flag `obs` | `sink.read_spans` | 读 spans.jsonl（未知返回 `[]`） | 待独立确认 | `test_gate_p7.py` | `api/observability.py:212` |
| GET `/api/observability/export-health` | — / — | flag `obs` | — | **501（P11 未实现）** | 无 | `test_gate_p11.py`（pin `{200,501}`） | `api/observability.py:227` |
| GET `/api/admin/kb` | — / `list[AdminKb]` | flag `ui` + key | 读 | 读 KB + 计数 | `api/admin.ts` `listKbs` / `KnowledgeView` | `test_admin.py` | `api/admin.py:71` |
| POST `/api/admin/kb` | `CreateKbRequest` / `AdminKb` | flag `ui` + key | `kb_registry.create` | 写 `knowledge_bases`（201） | `api/admin.ts` `createKb` | `test_admin.py` | `api/admin.py:82` |
| DELETE `/api/admin/kb/{kb}` | — / `ActionResult` | flag `ui` + key | 级联删 | 删 KB + jobs + 向量 + facts + 原文件 | `api/admin.ts` `deleteKb` | `test_admin.py` | `api/admin.py:91` |
| GET `/api/admin/kb/{kb}/files` | — / `list[AdminFile]` | flag `ui` + key | 读 | 读 jobs（含 chunk 计数） | `KnowledgeView` | `test_admin.py` | `api/admin.py:122` |
| GET `/api/admin/files/{file}` | — / `AdminFile` | flag `ui` + key | 读 | 读 | `KnowledgeView` | `test_admin.py` | `api/admin.py:129` |
| POST `/api/admin/files/{file}/enable` | `?enabled` / `ActionResult` | flag `ui` + key | enable/reprocess | 写向量 enabled / 重建 | `KnowledgeView` `toggleEnabled` | `test_admin.py` | `api/admin.py:134` |
| DELETE `/api/admin/files/{file}` | — / `ActionResult` | flag `ui` + key | 删文件 | 删向量 + facts + 原文件 + job | `KnowledgeView` `remove` | `test_admin.py` | `api/admin.py:164` |
| GET `/api/admin/files/{file}/download` | — / 文件流 | flag `ui` + key | `file_store.read` | 读原始文件 | `KnowledgeView` `download` | `test_admin.py` | `api/admin.py:184` |
| POST `/api/admin/files/{file}/reprocess` | — / `ActionResult` | flag `ui` + key | `_reprocess_job` | 先删向量后重入库（幂等） | `KnowledgeView` `reprocess` | `test_admin.py`、`test_gate_p1` | `api/admin.py:198` |
| GET `/api/admin/files/{file}/chunks` | — / `FileChunksResponse` | flag `ui` + key | `vector_store.list_by_file` | 读 chunk 预览 + quality | `KnowledgeView` `selectFile` | `test_admin.py` | `api/admin.py:212` |
| GET `/api/admin/vector/collections` | — / `list[CollectionStat]` | flag `ui` + key | `vector_store.collections` | 读 | `stores/admin.ts` | `test_admin.py` | `api/admin.py:236` |
| POST `/api/admin/vector/clear` | `?collection` / `ActionResult` | flag `ui` + key | `vector_store.clear` | 清向量 + 写审计（经 outbox） | 待独立确认 | `test_admin.py` | `api/admin.py:244` |
| GET `/api/admin/summary` | — / `AdminSummary` | flag `ui` + key | 读 | 读 KB/文件/collection 计数 | 待独立确认 | `test_admin.py` | `api/admin.py:260` |
| GET `/api/admin/overview` | — / `OverviewPayload` | flag `ui` + key | `OverviewService.build` | 读（聚合 sink + badcase + kb + 向量） | `OverviewPage` `getOverview` | `test_gate_p0.py` | `api/console.py:63` |
| GET `/api/admin/model-experiments` | — / `ModelExperimentsPayload` | flag `ui` + key | `ExperimentService.payload` | 读 `experiment_runs` | `ModelExperimentsPage` | `test_gate_p3.py` | `api/console.py:83` |
| POST `/api/admin/model-experiments/run` | `ModelExperimentRunRequest` / payload | flag `ui` + key | `ExperimentService.run`（离线 throwaway Container + NullSink） | 写 `experiment_runs`（不碰在线） | `ModelExperimentsPage` `runModelExperiment` | `test_gate_p3.py` | `api/console.py:88` |
| GET `/api/admin/retrieval-analysis` | — / `RetrievalAnalysisPayload` | flag `ui` + key | `RetrievalAnalysisService.build` | 读实验 + sink | `RetrievalAnalysisPage` | `test_gate_p3.py` | `api/console.py:105` |
| POST `/api/admin/retrieval-analysis/generate` | `RetrievalFilters` / payload | flag `ui` + key | `.generate`（回显 filters） | 读 | `RetrievalAnalysisPage` `runAnalysis` | `test_gate_p3.py` | `api/console.py:112` |
| GET `/api/admin/releases` | — / `list[ReleaseInfo]` | flag `ui` + key | `release_service.list_releases`（hash 校验） | 读 `data/releases/*.json` | 待独立确认（Release 页占位） | `test_gate_p3.py` | `api/console.py:124` |
| GET `/api/admin/datasets` | — / `list[DatasetInfo]` | flag `ui` + key | `list_datasets`（冻结集） | 读 | 待独立确认 | `test_gate_p3.py` | `api/console.py:132` |
| GET `/api/admin/query-catalog` | — / `list[QueryCatalogEntry]` | flag `ui` + key | `governance_service.query_catalog_entries` | 读（catalog 投影） | `QueryCatalogPage` `getQueryCatalog` | `test_gate_p3.py`（P4-1） | `api/console.py:140` |
| GET `/api/admin/datasources` | — / `list[DatasourceInfo]` | flag `ui` + key | `governance_service.datasource_infos` | 读（host 脱敏，无秘密） | `DatasourcesPage` `getDatasources` | `test_gate_p3.py`（P4-1）、`test_gate_p9`（不泄密 pin） | `api/console.py:147` |
| POST `/api/admin/exports` | `ExportRequest` / 文件下载 | flag `ui` + key | `governance_service.build_export` | 读并打包 badcases/queries/audit（jsonl/csv，已脱敏） | 待独立确认 | `test_gate_p3.py`（P4-2） | `api/console.py:153` |

## SSE 事件目录（`/api/chat` stream，契约冻结 `schemas/events.py`）

`EventType` 枚举 10 值，事件顺序性由 `chat_service` 保证：

| 事件 | 关键字段 | 语义 |
|---|---|---|
| `start` | `request_id`,`session_id`,`timestamp` | 流开始，携带 request_id |
| `context` | `dialogue_act`,`standalone_query` | 上下文消解结果 |
| `route` | `route`,`reason`,`flags` | 五路由决策（doc/db/hybrid/chat/clarify）+ reason_codes |
| `retrieval` | `table_fact_hits`,`vector_hits`,`rerank_hits` | 检索命中计数 |
| `answer_delta` | `content` | 增量回答分片（可多次） |
| `table` | 表格数据 | 结构化表格回答 |
| `citations` | `items: list[CitationItem]` | 引用集合（`CitationItem` 端到端单一真源） |
| `warning` | `code`,`message` | 非致命告警 |
| `error` | `code`,`message` | 致命错误（其后不再有 answer_delta） |
| `done` | `request_id`,`latency_ms` | 流结束；触发 QueryLog 落盘 |

> `CitationItem` 白名单字段：`citation_id`/`source_type`(`table_fact|chunk|db_row`)/`file_id`/`file_name`/`page`/`table_id`/`score`/`source_span`/`preview_text`——永不含绝对路径或完整 chunk 正文。

---

# 前端页面与后端映射

> 基线路由（`git show 5b58958:apps/web/src/router/index.ts`）：`/`(home)、`/dialogue`、`/qa`、`/knowledge` + `consoleRoutes`（`/admin/*`）+ `/console`→`/admin/overview`、`/observability`→`/admin/overview` 两条重定向。**基线无 `/login`**；工作树 `?? LoginView.vue` 与 `M router/index.ts` 属基线外漂移，待独立确认。

| 页面 | 组件 | 路由 / 入口 | Store | API client | 展示字段来源 | loading/empty/error | 真实数据 / 只读 / mock |
|---|---|---|---|---|---|---|---|
| 首页 | `HomeView.vue` | `/` | 待独立确认 | 待独立确认 | 快捷入口卡片 | 待独立确认 | 待独立确认（工作树 M） |
| 智能对话 | `DialogueView.vue` | `/dialogue` | `stores/dialogue.ts` + `stores/sessions.ts` | `api/chat.ts`(SSE) + `api/sessions.ts` | `/api/chat` 流 + 会话 | store 内 `isStreaming` / 空会话默认 | 真实数据（普通对话，不传 kb_id）；会话 API 优先 + 本地回退 |
| 智能问答 | `ChatView.vue` | `/qa` | `stores/chat.ts` + `stores/sessions.ts` | `api/chat.ts`(SSE) + `api/admin.ts`(KB 列表) | `/api/chat`（带 kb_id）+ citations/evidence | 3 栏抽屉响应式 | 真实数据（RAG，带引用） |
| 知识库管理 | `KnowledgeView.vue` | `/knowledge`（懒加载） | `stores/admin.ts` | `api/admin.ts` | `/api/admin/kb`、`/api/knowledge-bases/{kb}/documents`、`/api/documents/{job}` | 有 `store.loading`/空 KB 态/`store.error` 格式化 | 真实数据；需有效 API Key；上传后轮询 job（**工作树 M，视觉待独立确认**） |
| 控制台·总览 | `OverviewPage.vue` | `/admin/overview` | `stores/console.ts` | `modules/console/api` `getOverview` | `/api/admin/overview` | PageState loading/empty/error | 真实数据（`VITE_AI_CONSOLE_MOCK=false` 时） |
| 控制台·线上 Trace | `TracesPage.vue` | `/admin/traces` | — | `getTraceQueries`/`getQueryDetail` | `/api/observability/queries` + `/queries/{id}` | PageState | 真实数据 |
| 控制台·Bad Case | `BadCasesPage.vue` | `/admin/bad-cases` | — | `getBadCases`/`getBadCandidates`/`promote`/`reject` | `/api/observability/badcases` + `/bad-candidates` | PageState + 队列/候选双 tab | 真实数据（**工作树 M**） |
| 控制台·模型实验 | `ModelExperimentsPage.vue` | `/admin/model-experiments` | — | `getModelExperiments`/`runModelExperiment` | `/api/admin/model-experiments[/run]` | PageState | 真实数据（**工作树 M**） |
| 控制台·检索分析 | `RetrievalAnalysisPage.vue` | `/admin/retrieval-analysis` | — | `getRetrievalAnalysis`/`generate` | `/api/admin/retrieval-analysis[/generate]` | PageState | 真实数据（**工作树 M**） |
| 控制台·Query Catalog | `QueryCatalogPage.vue` | `/admin/query-catalog` | — | `getQueryCatalog` | `/api/admin/query-catalog` | 4 态 state-panel | 真实数据，只读 |
| 控制台·数据源 | `DatasourcesPage.vue` | `/admin/datasources` | — | `getDatasources` | `/api/admin/datasources` | 4 态 state-panel | 真实数据，只读 |
| 控制台·其余导航项 | `PlaceholderPage.vue` | `/admin/datasets`、`/experiments`、`/releases`、`/knowledge-bases`、`/documents`、`/indexes`、`/retrieval-debug`、`/policies`、`/audit`、`/exports`、`/settings` | — | — | 占位文案 | — | **占位页**（`nav.ts` 未标 `ready`；后端契约或未接线） |

> `modules/console/api/index.ts` 存在 `useMock = import.meta.env.VITE_AI_CONSOLE_MOCK === "true"` 分支，及 `mock/*.ts`（overview/observability/modelExperiments/retrievalAnalysis/governance）。**是否仍以 mock 运行取决于 `.env.local` 的 `VITE_AI_CONSOLE_MOCK`**（运行态，待独立确认）；代码层各 client 均已具备 real 分支。

---

# 关键关联 ID 说明

| ID | 生成位置 | 传递路径 | 最终落点 |
|---|---|---|---|
| `request_id` | `chat_service.run_chat_stream` 内 `str(uuid.uuid4())`（每次聊天）；DB 独立调用时 `db_service.query` 亦可生成 | SSE `start`/`done` 事件回前端；作为 QueryLog / Audit / Evidence / Span 的关联主键 | `queries.jsonl`.request_id、`audit.jsonl`.request_id、`evidence_packs`.request_id(PK)、`spans.jsonl`.trace_id。跨记录 join 键 |
| `kb_id` | **用户/前端提供**（`CreateKbRequest.kb_id`，非系统生成） | 建 KB → 上传 → 检索 → 会话 kb 绑定；`collection_for_kb(kb_id)` 解析 collection | `knowledge_bases`.kb_id(PK)、`ingestion_jobs`.kb_id、`table_facts`.kb_id、`index_versions`.kb_id、向量 metadata、manifest index_map 键 |
| `file_id` | `documents.py` `uuid.uuid4().hex`（上传时） | 上传 → 入库 → 向量/facts metadata → admin 文件生命周期 | `ingestion_jobs`.file_id(unique)、`vector_records`.file_id、`table_facts`.file_id、`FileStore` 路径 |
| `job_id` | `documents.py` `uuid.uuid4().hex`（上传时，兼作轮询键） | 上传返回 → 前端轮询 `GET /api/documents/{job_id}` + `/logs` | `ingestion_jobs`.job_id(PK)、`ingest_logs`.job_id |
| `session_id` | `sessions.py` `req.session_id or uuid.uuid4().hex`（**前端为 ID 权威**，服务端接受客户端 ID） | 前端 session store → `/api/sessions` 镜像 → 消息挂靠 | `chat_sessions`.session_id(PK)、`chat_messages`.session_id。注：亦作 `/api/chat` 请求的 `session_id`（灰度粘性 hash 输入） |
| `message_id` | `sessions.py` `uuid.uuid4().hex`（追加消息时） | `POST .../messages` 生成 | `chat_messages`.message_id(PK) |
| `release_id` | **不在请求路径生成**：由 `scripts/release/snapshot.py` 生成 `rel-<UTC 时间戳>`；`Container.__init__` 启动时经 `current_release_id()` 钉住当前 active | Container 钉住 → `db_service`/`chat_service` 打点 → 每条 Audit/QueryLog/Evidence/Span | `data/releases/*.json`.release_id、`audit.jsonl`.release_id、`queries.jsonl`.release_id、`evidence_packs`.release_id、`spans.jsonl`.release_id。无 snapshot 时全为 `null`（优雅降级） |
| `index_version_id`（`index_id`） | `IndexVersionRegistry.create_version` 生成 `{kb_id}-v{n}`（n=该 KB 现有 max+1） | 创建 → mark_ready → activate → `active_collection(kb_id)` 决定检索/入库 collection | `index_versions`.index_id(PK)、collection 名 `kb_{kb_id}_v{n}`、manifest index_map 值。无版本行的 KB 回落 `kb_default` |

---

# 待独立确认项

以下事实无法仅从基线 `5b58958` 的代码 / 测试 / 报告确认，需人工在真实运行环境核对：

1. **运行态后端模式与 flag**：当前 dev 进程实际 `PERSISTENCE_BACKEND`、`FF_V2_*` 各值、`.env` 内容（含是否配置真实 GLM/embedding key）。代码默认 `persistence_backend=memory`、所有 flag `false`，但历史上下文显示 dev `.env` 可能已开启多 flag+真实 key——属运行态，非基线代码可断言。
2. **前端工作树漂移的最终形态**：`M AppShell.vue / KnowledgeView.vue / HomeView.vue / router/index.ts / 三个 console 页 / MetricCard`、`?? LoginView.vue` 为并行前端会话未提交产物。本文前端结论锚定基线；这些页面在漂移后的实际渲染 / 路由 / 字段来源需独立确认。
3. **`VITE_AI_CONSOLE_MOCK` 运行值**：控制台是否以 mock 还是真实数据渲染，取决于前端 `.env.local`，待确认。
4. **真实业务库行为**：Oracle/MySQL slot 在示例配置多 disabled/incomplete；`db_service` 真实库连通、row_filters / role_fields 在真实 SQL 引擎上的最终执行结果、SecretProvider 对真实密码的解析，均未经真实库验证。
5. **P5 灰度 / shadow-compare 能力细节**：`gray_release.py` / `shadow_compare.py` / `smoke_test.py` 存在且有测试，但非本次 P0–P9 编号主线，能力边界与是否接入在线路径待确认。
6. **部分接口的前端调用方**：`/api/knowledge-bases`(POST/GET)、`/api/knowledge-bases/{kb}/table-facts`、`/api/mappings*`、`/api/observability/router-report`、`/api/admin/{summary,releases,datasets,exports}`、`/api/admin/vector/clear` 的确切前端调用点未逐一定位（表中标「待独立确认」），需 grep 前端确认是否有真实调用或仅后端/脚本使用。
7. **`DatasetVersionRow` / `trace_export` / `export_adapters` / `transition.py`** 属 P10/P11 骨架，是否有任何隐性接线（当前判断为无）需在实现 P10/P11 前再次确认。
8. **首页 `HomeView.vue` 数据来源**：是否调用后端聚合或纯静态卡片，待确认（工作树 M）。
9. **`docs/reports/p5_report.md` 缺失**：`docs/reports/` 下有 p0–p4、p6、p7、p8、p9，**无 p5 report**（P5 非本主线）；如需 P5 结论以代码为准。
