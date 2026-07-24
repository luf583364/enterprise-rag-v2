# V2 执行计划（P0 → P5，到项目真正落地）

> 仓内权威执行计划，与 Obsidian `V2版本_1.md` §最终版整合计划 的「起手包派活序列」保持同步。
> 配套：治理见 [AGENTS.md](../../AGENTS.md)；V1 基线见 [v1_call_chain.md](../architecture/v1_call_chain.md)；不可退化清单见 [v1_risk_register.md](v1_risk_register.md)（问题 id A1–I3）；回归门禁见 [tests/evaluation](../../tests/evaluation/README.md)（用例 id 与 `phase` 字段）。
> 节奏：**门槛驱动，非日期驱动**。每个 Phase 推进条件 = 它的回归门禁转绿（人工判断，不是 AI 的）。现实落点 ≈ 6–8 周聚焦投入。
> 分工：**Claude Code** = 骨架/DTO/服务边界/迁移脚本/测试骨架/文档；**Codex** = 局部补丁/事件适配/类型收紧/组件重构/死代码；**人工** = 定真业务语义/审关键 patch/定边界/卡回归门槛。

## 阶段总览

| Phase | 主题 | 出口 = 回归门禁转绿 | 消灭的问题 | Feature Flag | 状态 |
|---|---|---|---|---|---|
| P0 | 冻结与地基 | 后端 `/healthz`、用例自检 PASS、CI 最小绿 | I1 | — | ✅ 已完成 |
| P1 | 聊天主链 + SSE 契约 + Context Resolution | `CTX01–07`、`SSE01–06` | F1–F6, B4, A6 | `FF_V2_CHAT_API` `FF_V2_CONTEXT` | ⬜ 下一步 |
| P2 | 文档处理 + 索引重建 + Table Fact Index | `TF01–08` | D1–D5, C1–C5, G1–G2 | `FF_V2_TABLE_FACTS` | ⬜ |
| P3 | 检索规划 + DB 严格 DTO + 回答稳定 | `RT01–08`、`DB01–06` | E1–E5, A4/A5/A7/A8, B1–B3 | `FF_V2_DB` | ⬜ |
| P4 | 引用统一 + 观测飞轮 + 回归门禁 + 三栏 UI | `OBS01–03`、`UI01–03`、全量 P0=100%/P1≥95% | I2/I3, H1–H3, A9/A10, F2/F3 | `FF_V2_OBSERVABILITY` `FF_V2_UI` | ⬜ |
| P5 | 灰度与发布 | 影子对比 V1 不退化、回滚 5–10min | 全部（防退化） | 全部 flag 切量 | ⬜ |
| P6 | 可复现脊柱（最小 Release + manifest_hash + 索引版本命名 collection） | 每条 Trace 可定位 release/index/prompt/model/代码版本 | — | — | ⬜ 平台愿景 |
| P7 | 可靠 Trace/Evidence/Audit（Outbox+worker、持久 Evidence Store、Core/Restricted 分层） | 必达类事件零丢、证据可复查 | — | — | ⬜ |
| P8 | KB/索引版本化（Corpus/Document/Chunk/Index Version + Build Job + Validation） | 重建后召回变化可解释 | — | — | ⬜ |
| P9 | DB 治理硬化（DataSource Registry+SecretProvider、行级策略、role→字段矩阵） | 越权/字段泄露被回归守护 | — | — | ⬜ |
| P10 | 实验与发布治理（Dataset/Experiment/Release 审批/shadow/canary/rollback） | 每次优化可量化+安全上线 | — | — | ⬜ |
| P11 | 外部观测适配（Trace Export Projector + LangSmith/Phoenix/OTel，平台无关） | 脱敏投影、外部不可用不影响回答 | — | — | ⬜ 增强项 |

> **P6–P11 = 平台愿景**（owner 目标架构 re-base，2026-07-01 拍板：接 V2 编号、P6 轻量 Release、P5 之后做、外部平台暂无待选二开）。完整设计、优化建议与契约见 [../decisions/platform_vision_p6plus.md](../decisions/platform_vision_p6plus.md)。**P5 之前不动 P6+。**

### Query Routing 纵向实施段（QR-01～QR-12）

`QueryEnvelope → Goal/ScopeGrant → RoutePlan → LegacyExecutionIntentAdapter` 是四层架构
第一层及其 Execution 兼容接缝的独立纵向实施段。QR-09～QR-11 已完成复核整改；QR-12
离线门禁已加固并完成本地全量回归，但 comparison、真实性能、重启回滚和 Owner Gate
仍为 `PENDING`。这不改变上表 P0～P5 的人工 Phase Gate，也不授权客户数据库连接。
客户试点前必须按 [query_routing_pilot_checklist.md](query_routing_pilot_checklist.md)
完成 Shadow 样本、全量回归、数据策略和回滚人工签字。

依赖（硬串行）：`SSE 契约/Schema → Chat+Context → 文档处理→Table Fact/Vector → Retrieval Planner→DB DTO → 引用/观测/门禁 → 灰度`。Hybrid 编排不抢跑，P3 末/P4 接回。

---

## 能力账本孤儿能力（必须补入各阶段才能是 V1 超集）

> 来源：[v1_v2_capability_ledger.md](v1_v2_capability_ledger.md)。这些是 V1 有、原 P0–P5 派活序列里**没有明确负责阶段**的能力。**插入**到下列阶段（不重排既有序列）。每项含交付物/依赖/验收/不可接受失败。"V2 = V1 超集"成立前，这些必须全部 `已实现`。

**P2（摄入与索引基础）**
- **真实文件上传 + 安全校验**：交付 `app/api/documents.py` 真 multipart 收字节 + `app/infrastructure/storage` 落盘 + 上传安全校验（类型/大小/危险文件）。依赖 file_store。验收：真文件上传→job→ready，非法文件被拒且可审计。**不可接受**：占位 `path=""`、放行任意类型、字节丢失。
- **真实 embedding 模型**：交付 `app/infrastructure/embedding/`（云 + 本地 SentenceTransformer fallback，对标 V1 `embedding_provider.py`），接 `VectorStore.query`。依赖向量库。验收：语义检索 > 词面 baseline。**不可接受**：继续用内存词面假装语义检索。
- **真实向量库持久化**：交付 `app/infrastructure/vector/chroma_store.py`（+ qdrant 接口），替换 InMemory。验收：重启后向量仍在、kb 过滤先于相似度。**不可接受**：生产用 InMemoryVectorStore。
- **持久化（registry/审核/TableFact → SQLite）**：交付 SQLite 实现于现有 ABC 后。验收：重启后审核成果/已抽事实仍在。**不可接受**：全内存上线。

**P2.5（文本优先摄入，已在做）**
- **PDF 文本解析**（PyMuPDF）、**TXT/MD 解析**、**表格文本兜底**、blocks/provenance、扫描件 `needs_ocr` 受控状态。验收见 `ingestion_textfirst_audit.md`。**不可接受**：PDF 失败=整文档不可检索。

**P3（路由/答案/会话）**
- **两阶段域路由 + reason_codes**（对标 V1 `input_handler.analyze_route`/`routing_policy`）。验收：固定路由样例集通过、每路由带 reason_codes。
- **LLM 调用层**（provider + fallback + timeout + retry，对标 `llm_executor.py`）。验收：主备切换、超时重试可观测。
- **每会话历史存储 + 隔离**（对标 V1 `_resolve_context_for_request`）。验收：多会话互不串、客户端 history 优先。
- **DB 问答 + MySQL 连接 + 白名单**（对标 `db_qa.py` PooledDB/require_non_root）。验收：参数化、禁 root、无全表扫、缺字段降级。
- **rerank live**（对标 `reranker.py`）。验收：live + 预热，shadow 指标可记。

**P4（KB 管理/鉴权/观测）**
- **KB 管理 UI + 文件生命周期**（对标 V1 admin_static + `/api/admin/files/*`、`/vector/*`）：CRUD、启停/删除/预览/下载、collection 统计/清库。
- **API key 鉴权 + 管理端鉴权 + 脱敏边界**（对标 `api_security.py`、`sanitize_citations`）。**不可接受**：admin 路由无鉴权、绝对路径泄漏。
- **query log + bad case + pending/promote 飞轮 + 离线评估**（对标 `query_event_log.py`、`observability/service.py`、`*_flywheel.py`）。继承冻结 eval/train-eval 隔离纪律。

**TM-3（重依赖，后置但必达，因 V1 有）**
- **PDF 表格抽取**（对标 V1 pdfplumber 表格）、**扫描 PDF / OCR**（对标 V1 RapidOCR）。验收：扫描件能 OCR 出文本、PDF 内表格成证据。**不可接受**：宣称 V1 超集却无 OCR/PDF 表格。

**owner 已决（2026-06-26）**
- **LoRA router**：**复用 V1，不重建**。P3 两阶段路由建好后挂 V1 已训练 adapter + 沿用冻结 `router_model_io_contract_v1.md`，保持 shadow（iron law #5，永不覆盖确定性路由）。非超集阻塞。
- **query rewrite flywheel**：**暂缓不做**，需要时再加。非超集阻塞。

---

## P0 — 冻结与地基 ✅（派活序列）

1. **人工**：V1 打 `v1-baseline` tag、备份 `data/`、确认冻结。
2. **Claude Code**：初始化 `enterprise-rag-v2/` 骨架 + `AGENTS.md`（10 铁律）+ `.env.example` + 健康检查 + 空前端壳。✅ `9340f2c`
3. **Codex**：README、统一日志、lint/format、迁移脚本占位。（README 已代补）
4. **Claude Code**：`docs/architecture/v1_call_chain.md` + `docs/migration/v1_risk_register.md` + `tests/evaluation/` 回归骨架。✅ `3b44988`
5. **人工**：审目录与契约草案，放行 P1。✅ 2026-06-26 — 目录核对通过；事件名冻结为 `answer_delta`（见下）；P1 放行。

**出口门槛**：V1 仍可跑；V2 前后端各自启动；用例自检 PASS（2 passed/41 skipped）。**事件名已冻结**：`answer_delta`（非 `delta`，2026-06-26 人工决定，`events.py`/`shared-types/events.ts` 已同步去 DRAFT 标记，`apps/web/src/types/events.ts` 本就是 re-export 无需改，回归用例 `SSE02/SSE03/SSE06` 已用此名）。

---

## P1 — 聊天主链 + SSE 契约 + Context Resolution（派活序列）

目标：冻结事件契约；逐 token 落地、每步可见可测可中断；Context Resolution 输出**结构化语义**而非自由改写字符串。

1. **人工**：事件名已于 P0 出口冻结为 `answer_delta`（无需在此重复决定）；准备 12 条追问/核验样例；审 `dialogue_act` 五分类（`new_question/follow_up/verify_previous_answer/clarify/correction`）。
2. **Claude Code**：定稿 `app/schemas/events.py` 并同步 `packages/shared-types`；建 `app/api/chat.py`（`POST /api/chat`，流式+非流式**单一契约**，消灭 F5）、`app/application/chat_service.py`（编排器，消费 context/route 后 yield 事件）、`app/application/sse.py`（`EventSourceResponse`，`done` 必末、`error` 后无 `answer_delta`）。✅ `app/api/chat.py`+`chat_service.py`+`sse.py`；`run_chat`(非流式)内部直接消费`run_chat_stream`，不是第二套实现。
3. **Claude Code**：`app/domain/context/models.py`（`ContextResolution` DTO：`dialogue_act/standalone_query/entities/must_retrieve/must_cite/inherited_context`）+ `resolver.py`（纯函数：完整问题禁改写、只对追问/代词/核验/纠正改写、只读最近 N 轮结构化状态）+ `app/core/flags.py`。✅ 规则引擎版`resolver.py`（5分类正则判定+实体替换，保留原句槽位词/类目词），`flags.py`（`require_flag` FastAPI 依赖，`lru_cache`保证可被测试 override）。**TODO(人工)**：本步驶的判定规则是确定性占位，需要按第1项准备的12条样例校准/确认语义边界，不是模型判断。
4. **Codex**：前端 `api/chat.ts` + `utils/sseParser.ts`（按 event type 分发、不靠正文猜阶段）+ `stores/chat.ts`（`done` 收尾封存）；`views/ChatView.vue` + `MessageBubble.vue` + `CitationDrawer.vue` + `TracePanel.vue`。
5. **Codex**：`sseParser` 时序单测；把 `tests/evaluation/test_regression_v2.py::run_case` 接到 chat pipeline，去掉 `CTX01–07`、`SSE01–06` 两组 skip。
6. **人工**：验"宝武碳业呢？/你确定吗？/继续查啊"三类；审事件字段与终止/错误语义。

**进入 P2 门槛**：`CTX01–07` + `SSE01–06` 转绿；逐 token 流式过冻结契约、完整问题不改写、前端无重复拼接/不丢尾 token。回滚 `FF_V2_CHAT_API=false` → V1。**消灭** F1–F6、B4、A6。

**Claude Code 侧产物**（待 Codex 接前端 + 人工校准语义后才能转绿 `CTX01–07`/`SSE01–06`）：
- `app/domain/context/{models,resolver}.py`、`app/core/flags.py`
- `app/application/{chat_service,sse}.py`、`app/api/chat.py`（已挂 `FF_V2_CHAT_API`，默认关闭，403→503 gating 已测）
- `app/tests/{test_context_resolver,test_chat_service,test_chat_api}.py`（16 个新增用例，纯 Python 单测，不依赖前端）
- 回复生成目前是占位字符串（无 LLM 接入，P1 只验证事件契约+Context Resolution 链路），真实生成留给 P2/P3 的 grounded_prompt。

---

## P2 — 文档处理 + 索引重建 + Table Fact Index（派活序列）

目标：**复制原始文档、重建一切派生物**；解决最痛的表格串企业（D5）。原则：表格在 ingestion 期做对，不在 answer 期补行补列。

1. **人工**：确认 `TableFact` 字段 schema 与最常见业务表结构；确认 chunk metadata 版本号。⚠️ **已重构**：手动逐表写 mapping 不可扩展（海量 Excel/PDF）。改为**自动推断 + 置信度门 + 一次性人工确认新表型 + Registry 沉淀复用**的流水线，人工职责变为「确认 alias 词典 + 校准阈值 + 审核新表型」。完整工作计划见 [docs/decisions/table_mapping_pipeline_plan.md](../decisions/table_mapping_pipeline_plan.md)（TM-1/2/3 三阶段，TM-1 = Claude Code 主导的确定性推断流水线）。第 3/4 项的解析器/Table Fact Index 随此计划演进（`TableFact.specification` str→dict、`TableSchemaMapping`→`Candidate`+`ApprovedMapping`、`mapping_resolver` 接缝→`MappingResolutionService`）。
2. **Claude Code**：`app/api/documents.py`、`app/api/knowledge_bases.py` + `app/application/ingestion_service.py` + `app/domain/ingestion/models.py`（状态机 `uploaded→parsing→chunked→indexed→ready/failed`）+ `app/infrastructure/storage/file_store.py`。✅ 状态机（非法跃迁 raise、failed 终态）、`IngestionService`（注入式编排，幂等重建 delete-by-file+upsert）、`file_store.py`、两组路由（挂 `FF_V2_TABLE_FACTS`）、`container.py`（P2 内存装配）。
3. **Claude Code**：解析器策略链 `app/domain/ingestion/docx_parser.py`（DOCX 原生结构化优先）、`pdf_parser_docling.py`（默认 Docling TableFormer）、`pdf_parser_unstructured.py`（疑难白名单切 `hi_res`）。✅ 改为 `parsers/{base,concrete,router}.py`：`ParsedDocument` 统一契约 + `supports()` 确定性选择已实现；**`parse()` 留 `NotImplementedError` 边界**——真解析器要重依赖（Docling/Unstructured）且喂给它的"表格列→字段映射"是业务语义，须人工先确认真实表结构（第1项），硬接 = 重蹈 D5。
4. **Claude Code**：`app/domain/table_facts/{models,indexer,repository}.py`（行级事实 `kb_id/file_id/table_id/page/row_id/company/product_model/specification/row_text/source_span`）+ `app/domain/retrieval/{chunker,metadata}.py` + `app/infrastructure/vector/{base,chroma_store,qdrant_store}.py` + `scripts/migration/copy_raw_documents.py`、`scripts/rebuild/rebuild_indexes.py`（幂等）。✅ `table_facts/{models,indexer,repository}.py`——**列→字段映射是声明式 `TableSchemaMapping`（数据，非硬编码列号）**，`query_by_company` 精确匹配（TF01 只出本企、TF08 空→明确未找到）；`retrieval/{chunker,metadata}.py`（行级 table_row chunk + `CHUNK_METADATA_SCHEMA_VERSION`）；向量层用 `vector/{base,memory_store}.py`——`VectorStore` 抽象 + 内存实现（结构化 where 先于相似度）；**chroma/qdrant 具体实现暂缓**（V1 chroma 版本混用是已知 footgun，等真实摄入接入）。
5. **Codex**：解析器 fixtures + 回归；低质量 chunk 入索引前闸（承接 C4）；迁移脚本模板。✅ `app/domain/retrieval/quality.py`（纯函数 `filter_low_quality`，单一真源阈值 `PROSE_MIN_CHARS=20`/`TABLE_ROW_MIN_CHARS=8`，NFKC 去重，结构化 chunk 低阈值）接进 `ingestion_service`（chunk 后、upsert 前过滤，stats 入 `IngestionResult.quality_stats`；**只过 vector chunk、不碰 table-fact**，D5 召回不受损）；`ParsedDocument` 契约层 fixtures + 回归（D5 不串企/质量闸/幂等）；`copy_raw_documents.py` 真幂等 allowlist 复制（排除 venv/node_modules/旧向量库/日志，`--dry-run`，filecmp 幂等），`rebuild_indexes.py` 全管线模板（解析步显式断在 NotImplementedError）。+ Claude 补 repo-root `conftest.py`（`PYTEST_DEBUG_TEMPROOT` 绕开 Windows 系统 temp 权限坑）。后端 45 绿、repo-root tests 13 绿/31 skip。
6. **人工**：抽样核对 20 份文档（含 1 Word 表 + 1 PDF 表），确认"新创碳谷型号"不串企业。

**进入 P3 门槛**：`TF01–08` 转绿，`TF01` 只出本企业、不串他企；同文档可重复重建不脏写。回滚：保留 `data/legacy_backup`、删 `data/generated_indexes` 重建。**消灭** D1–D5、C1–C5、G1–G2。

**Claude Code 侧产物（待人工确认表 schema + Codex 接真解析器/fixtures 后才能转绿 `TF01–08`）**：
- 摄入：`app/domain/ingestion/{models.py（状态机）, parsers/{base,concrete,router}.py}`、`app/application/{ingestion_service.py, container.py}`、`app/infrastructure/storage/file_store.py`
- Table Fact（D5 核心）：`app/domain/table_facts/{models,indexer,repository}.py`——映射声明式、精确企业过滤、行级 source_span 可溯源
- 检索基建：`app/domain/retrieval/{chunker,metadata}.py`、`app/infrastructure/vector/{base,memory_store}.py`
- KB + 路由：`app/domain/knowledge_base/registry.py`、`app/api/{documents,knowledge_bases}.py`（挂 `FF_V2_TABLE_FACTS`，默认 503）
- 测试：`test_docx_parser.py` / `test_ingestion_fixtures.py` / `test_persistence_sqlite.py`
  （D5 不串企）、`test_ingestion.py`（状态机+编排+失败落 failed）、
  `test_retrieval_infra.py`、`test_documents_api.py`。旧测试文件退役记录见
  `2026-07-24-deleted-test-retirement.md`。
- **两处明确边界（不替人工/Codex 拍板）**：① 真实 DOCX/PDF 解析器体（重依赖 + 表结构语义）；② 不熟悉表形的"列→字段映射"推断（指纹/fixtures 由人工确认）。无映射时 `IngestionService` 记 warning 跳过 table-fact，**绝不猜列**。

---

## P3 — 检索规划 + DB 严格 DTO + 回答稳定（派活序列）

目标：文档链跑通到"可回答"、DB 安全接回；答案与证据绑定最紧。

1. **人工**：审 planner 决策树（何时先 table_fact、何时回退 vector）；审订单/客户字段映射口径（业务真值）；审 grounded prompt 禁泛化补全。
2. **Claude Code**：`app/domain/retrieval/{planner,rerank,evidence_pack}.py`（先 table_fact、命中不足回退 vector、再 rerank；rerank live + 启动预热，承接 C1）+ `app/application/{retrieval_service,answer_service}.py` + `app/domain/generation/grounded_prompt.py`。
3. **Claude Code**：DB 三层 `app/domain/db/intent_to_slots.py`（拆 V1 `_parse_flexible_query`，消灭 E3）+ `sql_builder.py` + `models.py`（`DbResultDTO`：`columns/rows/missing_fields/warnings/query_meta`，消灭 E1/E2）+ `result_formatter.py`（**禁二次猜字段**）。
4. **Claude Code**：`app/application/hybrid_service.py`（Hybrid 拆 doc/db 子问题，末段接回）。
5. **Codex**：检索/引用/DB 回归用例；缺字段显式降级测试；重复行去重器；CJK 牌号正则（承接 E4）。
6. **人工**：验 `RD0792504250068`（无重复行/价格列干净）、缺"生产基地"返回 `missing_fields` 不硬猜。

**进入 P4 门槛**：`RT01–08` + `CTX01/CTX07` + `DB01–06` 转绿；模型不得编造事实、关键事实必有 citation。回滚 `FF_V2_DB`/检索 flag off → V1。**消灭** E1–E5、A4/A5/A7/A8、B1–B3。

---

## P4 — 引用统一 + 观测飞轮 + 回归门禁 + 三栏 UI（派活序列）

目标：把系统异味暴露在 CI 和回归集，而非用户会话；引用单一事实源、观测 span 级、飞轮版本化。

1. **人工**：审 bad-case 标注口径；筛黄金集；审引用一一对应。
2. **Claude Code**：`app/domain/citation/models.py`（统一 `CitationItem` + 溯源 API）；`app/domain/observability/query_event.py`（**span 级** + `schema_version` + `request_id` + route/reason_codes/retrieval ids/citations/latency/flags）+ `app/application/query_event_service.py`（中断留 partial span，消灭 H1）+ `app/api/admin_observability.py`。
3. **Claude Code**：飞轮 `scripts/maintenance/{export_badcases,promote_train_cases}.py`（导出+按 split 分流+隔离校验，承接 `check_eval_train_isolation`，消灭 H2/A9）；把 `test_regression_v2.py::run_case` 接全 pipeline，30+ behavior 用例转活。
4. **Codex**：`CitationBadges.vue`/`EvidenceDrawer.vue` 从**同一 `CitationItem[]`** 读（消灭 I3）；三栏布局+右抽屉；`MessageBubble.vue` 只接稳定 MessageDTO（消灭 I2）；Playwright E2E + GitHub Actions（`ci-api/ci-web/ci-e2e`）。
5. **人工**：跑全量回归，确认 P0=100%、P1≥95%。

**进入 P5 门槛**：`OBS01–03` + `UI01–03` 转绿；全量 P0=100%/P1≥95%；CI 失败禁入 release；`request_id` 前后端贯通。回滚：观测/UI flag off，不影响主链。**消灭** I2/I3、H1–H3、A9/A10、F2/F3。

---

## P5 — 灰度与发布 · 真正落地（派活序列）

目标：稳定上线，不再加功能。

1. **Claude Code**：`deploy/compose/docker-compose.prod.yml`（healthcheck+profiles）+ `deploy/nginx/*.conf`（SSE 反代**关闭 buffering** / `X-Accel-Buffering: no`）+ `app/core/flags.py` 灰度 provider（会话白名单/百分比）+ `docs/release/{v2-cutover,v1-v2-comparison}.md`。
2. **Codex**：`scripts/maintenance/smoke_test.py` + 发布 checklist + `rollback.sh` + 死代码清理。
3. **人工**：灰度顺序——预发布 → 影子模式（V2 收复制请求不回用户，比对 route/evidence/latency）→ 白名单会话 → 百分比 `10%→50%→100%`；观察 query_event/bad-case；异常即 `FF_V2_CHAT_API` off / Nginx 切回 V1（5–10min）。
4. **人工**：演练一次完整回滚；验收 `v2.0.0-rc1`，批准切换打 `v2.0.0`。

**真正落地（Definition of Done）**：① 100% 会话走 V2、V1 退冷备（留 `v1-baseline`）；② 全量回归 P0=100%/P1≥95% 且 CI 持续绿、无"编造事实未报警"遗留；③ 43 条风险（A1–I3）全有回归守护、影子对比 V1 无退化；④ `v2.0.0` tag + 回滚 5–10min 演练通过 + runbook/比对报告归档；⑤ 原始资产迁完、派生索引全重建、飞轮 schema 版本化、train/eval 隔离常态化。

## 里程碑、分支与标签

- 标签：`v1-baseline` → 每 Phase 出口 `v2-pX-demo` → `v2.0.0-rc1` → `v2.0.0`。
- 分支（轻量 GitHub Flow + 发布分支）：`main`（受保护）/ `release/v2-pX` / `feat/*` / `fix/*` / `ai/claude/*` / `ai/codex/*`。AI 提交经人工审后并入 `release/*` 或 `main`。
- 人工必须把关的最小节点：P0→P1 契约冻结 → P1 dialogue_act 语义 → P2 表格不串企业 → P3 DB 字段口径与订单复现 → P4 引用一一对应与黄金集 → P5 灰度审批与 RC 验收。
# Execution → Evidence EE-01～EE-14 独立整改段（2026-07-22）

该整改段不改变本文件 P0～P5 的人工 Phase Gate，也不代表已获客户试点或权威流量批准。

| 批次 | 状态 | 说明 |
|---|---|---|
| EE-01～EE-13 | code_ready / shadow_running | 合同、Adapter、Evidence 治理、Trace、Comparison、前端工作台和被动 Shadow 已落地；仍需复核工作区全部历史改动 |
| EE-14 自动门禁 | INCOMPLETE | 配置/工件/冻结 SHA 通过；本机 Comparison 样本为 0，Owner 最低样本量未提供 |
| EE-14 Owner Gate | PENDING | 必须按 DB→RAG→Analytics→Single→Composite→Partial→Delta→Isolation→Trace→Frontend→Rollback 人工验收 |
| 权威 Execution→Evidence V1 | OFF / unavailable | 本阶段禁止自动打开 |
| LangGraph / 客户生产库 / Evidence→Analysis | OUT OF SCOPE | 需要后续独立计划与 Owner 批准 |

自动门禁：`scripts/smoke/execution_evidence_pilot_gate.py`；人工清单：`docs/migration/execution_evidence_pilot_checklist.md`；当前报告：`docs/reports/execution-evidence/14_owner_gate.md`。
