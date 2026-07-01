# V1 → V2 capability migration ledger

> The single checklist for "is V2 a superset of V1?". Built by auditing the V1
> code at `E:/TraeWorkStation/AICustomerService/demo` along **real call chains**
> (not filenames). V2 status uses a fixed vocabulary: `已实现 / 部分实现 / 仅stub
> / 未实现 / 明确不迁移 / 待决策`. Update one row per capability as phases land.
> **"V2 is a V1 superset" may be declared only when every "必须达 V1 等价" row is
> `已实现` and the P5 shadow comparison shows no regression.**
>
> `明确不迁移` and any capability drop are **proposed, pending owner sign-off** —
> dropping a V1 behavior is a product decision, not the AI's.

## How to read V1 evidence
Each row cites `file::entry` in the V1 repo. The chat pipeline entry is
`main.py::AICustomerService.process_query_stream / process_query_meta`; ingest is
`document_processing/ingest_service` + `upload_ingest.py`; routes are registered
in `api_app.py::create_app`.

---

## A. 文件与知识库

| V1 能力 | V1 证据 (file::entry) | V2 当前状态 | V2 目标 | 归属阶段 | 必须达 V1 等价 | 验收标准 | 风险/备注 |
|---|---|---|---|---|---|---|---|
| 文件上传(收字节/落盘) | `api_routes.py /api/upload`、`upload_ingest.py`、`upload_jobs.py` | **已实现** | 已实现 | P2 done | 是 | 真 multipart 收字节→落盘→job 跑通 | ✅ commit `1ac001c`(`documents.py` multipart + FileStore) |
| 文件校验/大小/类型/安全 | `upload_security.py` | **已实现** | 已实现 | P2 done | 是 | 拒非法类型/超限/危险文件,可审计 | ✅ 阈值标 owner 待确认 |
| DOCX 解析(正文+表) | `document_processing/parsers/docx_parser.py`→`doc_processor` | 已实现 | 已实现 | P2 done | 是 | DocxParserReal 产 blocks+tables | ✅ |
| XLSX 解析 | `parsers/spreadsheet_parser.py`、`excel_rag_text.py` | 已实现 | 已实现 | P2 done | 是 | XlsxParser 产 raw_matrix+merged | ✅ |
| **PDF 文本解析** | `parsers/native_pdf_parser.py`→`doc_processor._pdf_extract_with_pymupdf/pdfplumber/pypdf` | **部分实现(进行中)** | 已实现 | **P2.5** | 是 | 文本型 PDF 按页出 blocks+source_span | 进行中 |
| **PDF 表格抽取** | `doc_processor._pdf_table_docs_with_pdfplumber` | **已实现** | 已实现 | **TM-3** | 是 | PDF 内表格成可检索证据 | ✅ `AdvancedPdfParser`+`PdfplumberTableExtractor`→RawTable→TM-1 映射,seam 默认关(`.[pdf_tables]`),commit `a2e96fd`/`696a77a` |
| **扫描 PDF / OCR** | `parsers/scanned_pdf_parser.py`→`doc_processor._pdf_extract_with_rapidocr`(RapidOCR) | **已实现** | 已实现 | **TM-3** | 是 | 扫描件 OCR 出文本(P2.5 先标 needs_ocr) | ✅ `RapidOcrEngine`(PyMuPDF 栅格化+RapidOCR,行分组+保守表启发式),seam 默认关(`.[ocr]`),commit `696a77a` |
| TXT/MD 解析 | `parsers/txt_md_parser.py` | **已实现** | 已实现 | P2.5 done | 是 | 纯文本/Markdown 进 blocks | ✅ `text_parser.py` |
| 文本切分(chunk) | `document_processing/chunker.py` | 已实现 | 已实现 | P2 done | 是 | chunk_document 行级+prose | ✅ |
| 低质量 chunk 入闸 | `document_processing/chunk_quality.py` | 已实现 | 已实现 | P2 done | 是 | filter_low_quality | ✅ (C4) |
| **向量化(embedding 模型)** | `embedding_provider.py::LocalSentenceTransformerEmbeddings / ZhipuEmbeddings` | **部分实现** | 已实现 | P2 | 是 | 真 embedding(云+本地 fallback) | ✅ 已建 `infrastructure/embedding`(Zhipu 云主 + ST 本地兜底,config 激活);**待 owner 配 .env key/模型**;ST 为可选 extra 未装 |
| **向量库/collection 管理** | `knowledge_base/vector_store.py`、`main.py::_ChromaVectorStore`(Chroma 持久化+词面回退) | **部分实现** | 已实现 | **P2** | 是 | chroma/qdrant 落地+持久化 | 已加 embedder seam(cosine);**chroma/qdrant 持久化仍未接**,生产仍内存 |
| 知识库 CRUD | `admin/knowledge_controller.py /api/admin/kb/*`、`knowledge_base/registry.py` | **已实现** | 已实现 | **P2/P4** | 是 | KB create/list/get/delete + 绑定 | ✅ P4-C `/api/admin/kb`(list/create/delete 级联),commit `4f4728f` |
| 文件启停/删除/预览/下载 | `admin_routes.py /api/admin/files/{id}/{enable,download,chunks,reprocess,quality}` | **已实现** | 已实现 | **P4** | 是 | 文件级生命周期管理 | ✅ P4-C 启停(停用排除检索)/删(级联)/下载(StreamingResponse,无路径泄漏)/重处理/chunks+质量,commit `4f4728f` |
| 向量集合管理/检索测试/清库 | `admin_routes.py /api/admin/vector/*`、`/vector-db/clear` | **部分实现** | 已实现 | **P4** | 是 | collection 统计/search_test/clear | ✅ P4-C collection 统计 + 清库(带 audit),commit `4f4728f`;search_test 留后续 |
| 多知识库隔离 | `knowledge_base/registry.py` kb_id→collection | 部分实现 | 已实现 | P2 | 是 | kb 过滤先于相似度 | metadata 已带 kb_id |

## B. 问答与模型

| V1 能力 | V1 证据 | V2 当前状态 | V2 目标 | 归属阶段 | 必须 | 验收标准 | 风险/备注 |
|---|---|---|---|---|---|---|---|
| 普通文档 RAG | `doc_retriever.py`→`doc_qa_service.py`→`evidence*`→`answer_composer.py`→`answer_quality_policy.py` | **部分实现** | 已实现 | **P3** | 是 | 检索→证据→作答带引用 | ✅ 端到端接进 `/api/chat`(planner table_fact优先→vector回退→grounded答案→citations白名单,commit `fc30442`);待:两阶段路由、live rerank、answer_quality_policy(主题一致/范围限定) |
| 数据库问答 | `db_qa.py`(PooledDB)、`db_router.py` | **部分实现** | 已实现 | **P3** | 是 | 槽位查询、列裁剪、缺字段降级 | ✅ Governed NL2Query(声明式 Query Catalog→Access Policy→参数化→Result Policy 限行/脱敏),commit `91497bc`;owner 已定敏感字段=客户名称/销售价格;**待 owner 真 schema**(testdb/testlink 是测试库,真库不同);柔性查询见下行 |
| **DB 柔性查询(动态字段/客户名 LIKE/聚合统计)** | `db_qa.py:306-393`(flexible mode、`客户名称 LIKE`、客户+吨数聚合) | **未实现(暂缓)** | 已实现(重表述为 catalog 条目) | **P3 余量** | 是 | 以参数化 catalog 条目复刻动态选字段/模糊客户搜/聚合统计 | **owner 已定(2026-06-29):记账暂缓**,治理批故意只保留 3 固定模板;P5 影子对比前必须补齐(否则非超集) |
| 普通对话 | `chat_qa.py` | **仅stub** | 已实现 | **P3** | 是 | 真 LLM 对话 | 当前占位字符串 |
| hybrid 路由 | `hybrid_qa_service.py` | **部分实现** | 已实现 | **P3** | 是 | doc+db 子问题合并带引用 | ✅ `_run_hybrid_answer` doc+db 都跑、证据合并,commit `91497bc`;待:子问题分解、复杂编排 |
| clarify | `routing_policy.py`、`input_handler` | 部分实现 | 已实现 | P3 | 是 | 缺槽位澄清不臆测 | resolver 已出 clarify |
| 上下文历史(每会话隔离) | `main.py::_resolve_context_for_request`、`context_resolver.py` | **部分实现** | 已实现 | **P3** | 是 | 每会话历史存储+隔离 | resolver 是无状态规则,无会话存储 |
| query rewrite | `query_rewriter.py::extract_strong_entities` | 部分实现 | 已实现 | P3 | 是 | 追问/代词改写,保留槽位词 | resolver 做了有限改写 |
| rerank | `reranker.py::CrossEncoderReranker`(bge-reranker,shadow) | **未实现** | 已实现 | **P3** | 是 | live rerank + 预热 | C1 |
| prompt 模板 | `evidence_prompt.py / evidence_prompt_v2.py` | **部分实现** | 已实现 | **P3** | 是 | grounded prompt 禁泛化 | ✅ `grounded_prompt`(只依据证据/禁编造/缺则拒答),版本化待定 |
| 模型调用/fallback/timeout/retry | `llm_executor.py::LLMExecutor`(GLM+Ollama fallback,timeout,retry) | **部分实现** | 已实现 | **P3** | 是 | 主+备模型、超时、重试 | ✅ `infrastructure/llm` GLM 主+Ollama 兜底已建,config/V1 .env 激活;无 key 走 ExtractiveGenerator 确定性兜底 |
| 流式 SSE | `main.py::process_query_stream`、`api_routes.py::_chat_stream` | 已实现 | 已实现(优化) | P1 done | 是 | 冻结事件契约+时序不变量 | ✅ 超 V1 |
| 引用与来源展示 | `api_routes.py::sanitize_citations / build_safe_trace` | **部分实现** | 已实现 | **P4** | 是 | 单一 CitationItem 端到端 | model 有,UI/链路 P4 |

## C. 路由与数据

| V1 能力 | V1 证据 | V2 当前状态 | V2 目标 | 归属阶段 | 必须 | 验收标准 | 风险/备注 |
|---|---|---|---|---|---|---|---|
| intent/route 分类 | `input_handler.py::analyze_route`、`intent_router.py`、`routing_policy.py` | **部分实现** | 已实现 | **P3** | 是 | 两阶段域路由 + reason_codes | ✅ `decide_route` doc/db/hybrid/clarify/chat + reason_codes(DB_INTENT_MISSING_SLOT 等),commit `91497bc`;待 LoRA shadow 挂接 |
| LoRA router | `router_lora_policy.py`、`router_output_guard.py`、`inference_service.py`(shadow) | **复用 V1(不重建)** | 复用 V1 | P3/P4 wire | 否 | P3 路由建好后挂 V1 adapter + 冻结 I/O 契约,保持 shadow | **owner 已定(2026-06-26):不重建、直接复用**;沿用 `router_model_io_contract_v1.md`,iron law #5 永远 shadow,非超集阻塞 |
| 规则兜底 | `routing_policy.py`、`router_time_guard.py` | 部分实现 | 已实现 | P3 | 是 | 时间/订单号/槽位硬规则 | resolver 有部分 |
| SQL/DB 查询 | `db_qa.py`、`db_param_service.py` | **部分实现** | 已实现 | **P3** | 是 | intent_to_slots→sql→DTO | ✅ slots→catalog→参数化 SqlQuery→DbResultDTO,commit `91497bc`;**自由 SQL 故意不做**(Stage4 受控 T2SQL 暂不做) |
| 实体提取 | `param_extractor.py`、`query_rewriter.py` | 部分实现 | 已实现 | P3 | 是 | 订单号/品牌/客户/指标 | 表格 alias 已有 |
| DB 权限/白名单 | `db_qa.py` require_non_root、连接白名单 | **已实现** | 已实现 | **P3** | 是 | 禁 root、参数化、无全表扫 | ✅ catalog 白名单(禁 SELECT */DML/DDL/;)+ `%s` 绑定 + no_db_slots 守卫 + require_non_root(V2 收紧,V1 为 false),commit `91497bc`;角色权限是已建未承重接缝(待 P4 鉴权) |
| MySQL 连接管理 | `db_qa.py::PooledDB` 连接池 | **已实现** | 已实现 | **P3** | 是 | SQLAlchemy 连接池+超时 | ✅ `MySqlSqlExecutor`(SQLAlchemy pool_pre_ping+超时)+ DB-slot 路由,commit `91497bc`;运行时只读 V2 统一 config,不读 V1 database.yaml |

## D. 可观测与飞轮

| V1 能力 | V1 证据 | V2 当前状态 | V2 目标 | 归属阶段 | 必须 | 验收标准 | 风险/备注 |
|---|---|---|---|---|---|---|---|
| query log | `query_event_log.py`、`query_event_schema.py` | **部分实现** | 已实现 | **P4** | 是 | span 级 + schema_version + request_id | ✅ P4-A `QueryLogRecord`(request_id+schema_version+latency+route+命中数,answer_preview 脱手机号/路径)在 `DoneEvent` 后 fire-and-forget 写 `JsonlSink`,热路径外、契约不动,commit `eee3562`;**DB Audit**(`AuditRecord` 每查询 ok/denied/error、slot 只记列名不记 PII)同批;前端 trace UI 留 P4-C |
| Trace | `app_observability.py::RequestContextMiddleware`、`request_context.py` | 部分实现 | 已实现 | P4 | 是 | request_id 前后端贯通 | logging.py 占位 |
| bad case | `observability/service.py`、`/api/admin/observability/bad-cases/*` | **部分实现** | 已实现 | **P4** | 是 | 导出/写入/删除/train-preview | ✅ P4-A `BadCaseStore` pending 队列 + 只读 API(list/promote),commit `eee3562`;导出/删除/train-preview UI 留 P4-C |
| 人工审核(bad/pending) | `/observability/pending-cases/{detail,update}` | 部分实现 | 已实现 | P4 | 是 | pending → 人工 → 转正 | 表格映射审核已有,不同对象 |
| pending case / promote | `query_flywheel.py`、`router_flywheel.py`、`eval_flywheel.py` | **部分实现** | 已实现 | **P4** | 是 | 导出+按 split 分流+隔离校验 | ✅ P4-A promote 跑隔离门(`assert_isolated`:精确/归一 + literal Jaccard≥0.8 BLOCK,铁律#3),人工触发、离线不碰 live path,commit `eee3562`;待:真 frozen-eval 源接入 + split 分流 + 持久化 |
| 离线评估 | `Scripts/rag_eval.py`、`eval_flywheel.py` | 部分实现 | 已实现 | P4 | 是 | 表驱动回归 + faithfulness | 回归骨架已有 |
| reranker shadow | `reranker.py` shadow 配置 | **未实现** | 已实现 | P3/P4 | 否(诊断用) | shadow 指标记录 | |
| query rewrite flywheel | `query_rewrite_flywheel.py` | **明确不迁移(暂缓)** | 不迁移 | — | 否 | — | **owner 已定(2026-06-26):暂时不要,需要时再加**;非超集阻塞 |

## E. 安全与运维

| V1 能力 | V1 证据 | V2 当前状态 | V2 目标 | 归属阶段 | 必须 | 验收标准 | 风险/备注 |
|---|---|---|---|---|---|---|---|
| API key 鉴权 | `api_security.py::register_api_key_auth`(X-API-Key, compare_digest, 401) | **已实现** | 已实现 | **P4** | 是 | 受保护路径鉴权 | ✅ P4-B `require_api_key`(compare_digest,拒空/change_me)+ `resolve_role`,commit `12f8ece` |
| 管理端鉴权 | `config/knowledge_admin.yaml` + api_security | **已实现** | 已实现 | **P4** | 是 | admin 路由鉴权 | ✅ P4-C `/api/admin/*` 全挂 `require_api_key`+`FF_V2_UI`,commit `4f4728f` |
| 脱敏边界 | `api_routes.py::sanitize_citations / build_safe_trace` | **已实现** | 已实现 | P4 | 是 | 内部 meta 不泄绝对路径/全字段 | ✅ 引用白名单 + DB 结果按 result_fields 投影 + 下载无路径 + 观测脱手机号/路径,commit `12f8ece`/`4f4728f`;泄漏测试守住 |
| 配置管理 | `config/config_loader.py` + 多 YAML | 已实现 | 已实现(优化) | P0 done | 是 | 类型化 settings + flags | ✅ 超 V1 |
| 错误处理 | `api_responses.py::error_response` | 部分实现 | 已实现 | P4 | 是 | 统一可机读错误 | |
| 健康检查 | `main.py /health /ready` | 已实现 | 已实现 | P0 done | 是 | /healthz /readyz | ✅ |
| 数据持久化 | Chroma `vector_doc/`、`data/knowledge_registry.db`、MySQL、query log | **部分实现** | 已实现 | **P2/P4** | 是 | 向量/registry/审核/事实落盘 | ✅ registry/审核/TableFact 的 SQLite 实现已建+测(`infrastructure/persistence`,commit `757d4ec`,重启不丢);**待接进 container**;向量库落盘仍未接 |
| 备份/registry | `collection_registry.py`、`vector_doc_backup_*` | **未实现** | 已实现 | P5 | 是 | 迁移备份+回滚 | |

## V2 新增能力(V1 没有,V2 增强项)

| V2 能力 | 价值 | 阶段 |
|---|---|---|
| Table Fact Index(行级企业隔离,D5) | 修 V1 跨企业串味老 bug | P2 ✅ |
| 自动映射推断 + 置信度门 + 一次性审核 | 海量表格不靠手写 mapping | P2 ✅ |
| 表格文本兜底(table-to-text) | 结构化失败仍可检索 | P2.5 |
| 冻结 SSE 事件契约 | 前端按事件渲染,不猜正文 | P1 ✅ |
| 类型化配置 + feature flags | 替代散落 YAML | P0 ✅ |

---

## 统计与硬门槛

**能力计数(约,更新于 2026-06-26 commit `757d4ec` 后)**:5 域,~50 项能力。
- 已实现:~14（上传/安全/TXT-MD/DOCX/XLSX/PDF文本/chunk/质量闸/SSE/config/health + 优化超 V1 的项）
- 部分实现:~13（embedding 已建待 config、向量库 seam、持久化 SQLite 待接线、KB CRUD、上下文、引用、Trace…）
- 仅stub:~1（普通对话——chat 占位字符串待接 LLM）
- 未实现:~16（文档RAG/DB问答/hybrid/rerank/LLM层/会话历史/query log/bad case/飞轮/KB管理UI/鉴权/PDF表格/OCR…）
- 待决策:0
- 明确不迁移/复用:2 — **LoRA router(复用 V1)**、**query rewrite flywheel(暂缓)**

**当前结论:V2 仍不是 V1 超集**,但**摄入侧 + 文档 RAG 答案主链已打通**(上传→解析→文本/表格证据→检索→grounded 答案→引用)。主要缺口转移到**DB 问答 / 两阶段路由 / 观测飞轮 / KB管理UI(P3 余 + P4)**。

**最阻塞 V1 超集的前 10 项(更新)**:① 数据库问答 + MySQL + 白名单(P3);② 两阶段域路由 + reason_codes(P3,现在只接了 doc 一条);③ 真实向量库持久化(chroma/qdrant,生产仍内存);④ hybrid 路由(P3);⑤ live rerank + 预热(P3);⑥ 上下文/会话历史存储(P3);⑦ answer_quality_policy(主题一致/范围限定/核验,P3);⑧ query log + bad case + 飞轮(P4);⑨ KB 管理 UI + 文件生命周期 + 鉴权(P4);⑩ PDF 表格 + OCR(TM-3)。
> 已出清:文件上传+安全✅、TXT/MD✅、**文档 RAG 端到端✅(commit `fc30442`)**、**LLM 层 GLM+Ollama✅(config 激活)**、grounded prompt✅、citation 白名单✅、embedding 层✅(配 V1 key 即激活)、SQLite 持久化✅(已接 container)。
> ⚠️ **运行时耦合**:`v1_config.py` 运行时读 V1 仓的 yaml/.env(复用 V1 已批准的 provider/model/key),硬路径 `E:\...\demo`(可 `V1_BASELINE_ROOT` 覆盖)。**P5 退役 V1 前必须把这些值迁进 V2 自己的 .env**,否则 V2 不能脱离 V1 文件系统独立运行。

**宣布"V2 = V1 超集"的硬门槛**:
1. 上表每个"必须达 V1 等价 = 是"的行 → 状态 `已实现`;
2. P5 影子模式:V2 收 V1 复制请求,route/evidence/answer/latency 对比**不退化**;
3. 全量回归 P0=100%/P1≥95%,无"编造事实未报警"遗留;
4. 数据持久化常态、train/eval 隔离常态、原始资产迁完/派生重建。
