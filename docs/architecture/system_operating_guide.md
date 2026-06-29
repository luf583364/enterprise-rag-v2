# 系统运行机制操作手册（enterprise-rag-v2）

> 目的:让你**彻底掌握这个系统的真实运行逻辑**,而不是被 AI 推着走。本文档**只描述当前代码实际在做什么**
> (截至 2026-06-26,后端 112 测试绿),不是计划、不是愿景。每一步都给出**真实文件::函数**,你可以照着点开看。
> 凡是"桩/config-seam/未建"的,本文明确标出——掌握系统的关键是知道**哪些真在跑、哪些是占位**。
>
> 配套:架构边界看 [experimentable_rag_boundaries.md](experimentable_rag_boundaries.md);能力对照看
> [v1_v2_capability_ledger.md](../migration/v1_v2_capability_ledger.md);摄入坑看 [ingestion_textfirst_audit.md](ingestion_textfirst_audit.md)。

---

## 0. 一分钟全景

系统做两件事:**① 把文件变成可检索的知识(摄入)**;**② 把一个问题变成有依据的答案(问答)**。

```
            ┌──────────────── 摄入 (ingestion) ────────────────┐
 文件上传 → 安全校验 → 解析 → 预处理 → 切块+表格转文本 → 质量闸 → 向量库
                                    └→ 表格自动推断 → 高置信→TableFact / 低→审核队列
            └───────────────────────────────────────────────────┘
            ┌──────────────── 问答 (query) ────────────────────┐
 提问 → 上下文消解 → 槽位提取+两阶段路由 → doc/db/hybrid/chat/clarify
                                    doc → 检索(表事实优先→向量回退) → grounded 答案 → 引用
                                    db  → 槽位守卫 → 参数化SQL → 结果DTO → 表格
            └───────────────────────────────────────────────────┘
```

四层架构(依赖只能从上往下,下层不知道上层):
| 层 | 目录 | 职责 | 例子 |
|---|---|---|---|
| **api** | `app/api/` | HTTP 路由、请求/响应、安全白名单 | `chat.py`、`documents.py`、`citations.py` |
| **application** | `app/application/` | 编排(把领域服务串起来) | `chat_service.py`、`ingestion_service.py`、`container.py` |
| **domain** | `app/domain/` | 纯业务逻辑、DTO、规则(无 I/O) | `table_facts/`、`retrieval/`、`db/`、`routing/`、`context/` |
| **infrastructure** | `app/infrastructure/` | 外部世界:向量库、embedding、LLM、MySQL、持久化 | `vector/`、`embedding/`、`llm/`、`db/`、`persistence/` |

**`container.py::Container`** 是总装配:进程启动时把所有服务按配置组装好(`get_container()` 缓存单例)。想知道"谁用了谁",看这个文件。

---

## 1. 数据流 A:摄入(上传一个文件,到它可被问答)

入口:`POST /api/knowledge-bases/{kb_id}/documents`([api/documents.py::upload_document](../../apps/api/app/api/documents.py))

| # | 步骤 | 真实位置 | 它解决什么问题 / 关键点 |
|---|---|---|---|
| 1 | 收文件字节(multipart) | `api/documents.py` | 真实上传(不再是占位 `path=""`) |
| 2 | **安全校验** | `api/upload_security.py` | 类型白名单/大小上限/文件名防穿越/空文件;不过→受控 4xx,**不落盘** |
| 3 | 落盘 | `infrastructure/storage/file_store.py::FileStore.save` | 原始文件存 `data/raw_documents/<kb>/<file_id>`,幂等 |
| 4 | 进摄入编排 | `application/ingestion_service.py::IngestionService.ingest` | 下面 5–11 全在这里,**状态机驱动** |
| 5 | 状态机 `uploaded→parsing` | `domain/ingestion/models.py::IngestionJob.transition_to` | 非法跃迁直接 raise;失败落 `failed` 终态,绝不半成品 |
| 6 | **选解析器** | `domain/ingestion/parsers/router.py::ParserRouter.select` | 按 content_type/扩展名选;`.xlsx→XlsxParser`、`.docx→DocxParserReal`、`.pdf→PdfTextParser`、`.txt/.md→TextParser` |
| 7 | 解析 → `ParsedDocument` | 各 parser 的 `parse()` | 统一契约:`blocks`(正文)+`tables`(`raw_matrix`+`merged_ranges`)。PDF 无文本→抛 `NeedsOcrError`→状态 `needs_ocr` |
| 8 | **表格预处理**(每张表) | `domain/table_facts/preprocess.py::preprocess_table` | 合并单元格向下填充(型号跨行继承)、标题/表头识别。**关键顺序:在切块之前**,否则真实表 rows 为空、表格知识丢失 |
| 9 | 切块 + **表格转文本** | `domain/retrieval/chunker.py::chunk_document` + `domain/retrieval/table_text_renderer.py` | 正文→prose chunk;每张表→行级 `table_text` chunk(**无论 TableFact 成败都产**,保证表格可检索) |
| 10 | **质量闸** | `domain/retrieval/quality.py::filter_low_quality` | 丢太短/重复 chunk(只过 vector chunk,**不碰 table-fact**)。**不变量**:无任何可检索文本→`failed: NO_TEXT_EVIDENCE`,绝不静默空 ready |
| 11a | 写向量库 | `infrastructure/vector/memory_store.py::InMemoryVectorStore.upsert` | 幂等重建(先 delete_by_file)。**默认内存+词面打分**;配了 embedding key→cosine 语义 |
| 11b | **表格自动推断**(每张表) | `application/mapping_resolution_service.py::MappingResolutionService.resolve` | 见下方 §1.1,这是 D5(不串企业)的核心 |

### 1.1 表格自动映射(摄入里最精妙的一段)
`resolve(table)` 对每张表:
1. 算**表型签名** `signatures.py::table_signature`(归一表头+列数+标题形态)。
2. **查 registry**(`table_facts/registry.py`):命中已批准映射→直接套用(学一次、同型表永久复用)。
3. 未命中→**推断** `schema_inference.py::infer_schema`:公司来源优先级 **列→标题→文档上下文→unknown**(绝不伪造公司),识别型号列/规格列(靠 `alias_dict.py` 词典)。
4. **打分** `scoring.py::score_table`:加权置信度 + **硬失败**(没型号列⇒绝不出高可信事实)。
5. **决策**:`≥0.85→auto_accept`(出 TableFact)/ `0.60–0.85→needs_review`(进审核队列,人工确认一次)/ `<0.85 或硬失败→fallback_text`(只保留表格文本,不出结构化事实)。
6. TableFact 写 `table_facts/repository.py`(`query_by_company` 精确匹配 = **D5 不串企业**)。

人工审核入口:`api/mappings.py`(看队列 / 确认 / 已批准)。确认后沉淀进 registry,同型表自动套。

---

## 2. 数据流 B:问答(一个问题,到答案)

入口:`POST /api/chat`([api/chat.py](../../apps/api/app/api/chat.py))→ [application/chat_service.py::run_chat_stream](../../apps/api/app/application/chat_service.py)。

**SSE 事件序列(冻结契约,前端按事件类型渲染,不靠正文猜):**
```
start → context → route → (retrieval|table)? → answer_delta* → citations → done
                                                         (error 后必接 done,不再有 answer_delta)
```

| # | 步骤 | 真实位置 | 它解决什么问题 |
|---|---|---|---|
| 1 | `StartEvent` | `chat_service.run_chat_stream` | 带 request_id |
| 2 | **上下文消解** → `ContextEvent` | `domain/context/resolver.py::resolve_context` | 把"宝武碳业呢?/你确定吗?/继续查"等改写成 standalone_query + dialogue_act 五分类;**完整问题禁改写**;无上文的追问→clarify |
| 3 | **槽位提取** | `domain/db/slots.py::extract_slots` | 抽订单号(`RD\d{8,16}`)/牌号;`has_valid_slot` 是 DB 守卫的依据 |
| 4 | **两阶段路由** → `RouteEvent` | `domain/routing/router.py::decide_route` | 决定域 + **reason_codes**(可审计)。决策表见 §2.1。业务槽位优先(订单号永不被覆盖) |
| 5 | 按 route 分发 | `chat_service` 的 `_run_doc/_run_db/_run_hybrid` | 见 §2.2 |
| 6 | `CitationsEvent` | `api/citations.py::citation_items_from_evidence` | **白名单映射**:只出安全字段,绝不泄 kb_id/row_id/本地路径 |
| 7 | `DoneEvent` | | 带 latency |

### 2.1 路由决策表(`decide_route`,从上往下第一个命中)
| 条件 | route | reason_code |
|---|---|---|
| dialogue_act=clarify 且无 DB 意图 | `clarify` | CLARIFY_DIALOGUE_ACT |
| 有 DB 槽位 + 有 kb_id | `hybrid` | HYBRID_DOC_AND_DB + DB_* + DOC_KB_BOUND |
| 有 DB 槽位 | `db` | DB_ORDER_ID_FOUND / DB_BRAND_FOUND |
| 有 DB 意图(关键词)无槽位无 kb | `db` | DB_INTENT_MISSING_SLOT(会被守卫拒:缺条件) |
| 有 kb_id | `doc` | DOC_KB_BOUND |
| 其余 | `chat` | CHAT_FALLBACK_NO_SLOT_NO_KB |

### 2.2 各 route 内部
**doc**(`_run_doc_answer` → `application/answer_service.py::AnswerService.answer`):
1. `application/retrieval_service.py` → `domain/retrieval/planner.py::RetrievalPlanner.plan`:**表事实优先**(检测到公司→`query_by_company` 精确取,不串企)→ **向量回退**(`vector_store.query` where kb_id)。
2. 组 `EvidencePack` → `RetrievalEvent`(命中数)。
3. `domain/generation/grounded_prompt.py` 组 grounded prompt(只依据证据/禁编造/缺则拒答)→ `generator.generate`。**默认 `ExtractiveGenerator`**(确定性,直接列证据);**配了 GLM key→真 LLM**。
4. 无证据→明确"未找到"+空引用,**绝不编造**。

**db**(`_run_db_answer` → `application/db_service.py::DbService.query`,三层):
1. `slots.extract_slots` → **守卫**:无槽位→`DbResultDTO(warnings=["no_db_slots"])`,答"缺少查询条件",**绝不全表扫**。
2. `domain/db/sql_builder.py::build_query`:**参数化** SQL(值绑 `%s`,禁拼接);模板移植自 V1(testlink/products)。
3. `infrastructure/db/mysql_executor.py` 执行(**配了 DB→真 MySQL**,require_non_root;否则 InMemory 空);`result_formatter.py` 去重行、缺字段进 `missing_fields`(**不猜**)。
4. 有行→`TableEvent`;缺字段→明确"未包含字段 X"。

**hybrid**:doc + db 都跑,证据合并(doc citations + db table)。**chat/clarify**:占位回复(chat 还是 P1 占位字符串,未接真闲聊 LLM)。

---

## 3. 核心数据结构(在层之间流转的 DTO,看懂这些就看懂了数据流)

| DTO | 定义 | 在哪产生 → 哪消费 | 关键字段 |
|---|---|---|---|
| `ParsedDocument`/`ParsedTable` | `domain/ingestion/parsers/base.py` | parser → preprocess/chunker | blocks / tables(raw_matrix+merged_ranges) |
| `TableFact` | `domain/table_facts/models.py` | fact_builder → repository → 检索 | company/product_model/**specification(dict)**/source_span |
| `TableSchemaMappingCandidate`/`ApprovedMapping` | 同上 | inference→scoring→registry | 公司来源/分项置信度 |
| `ContextResolution` | `domain/context/models.py` | resolver → 路由/检索 | dialogue_act/standalone_query/entities |
| `DbSlots` | `domain/db/slots.py` | extract_slots → router/db | order_number/brand_number/**has_valid_slot** |
| `RouteDecision` | `domain/routing/router.py` | decide_route → chat_service | route/reason_codes |
| `EvidenceItem`/`EvidencePack` | `domain/retrieval/evidence.py` | planner → answer → citations | source_type(table_fact/chunk)/溯源 |
| `DbResultDTO` | `domain/db/models.py` | formatter → chat | columns/rows/**missing_fields**/warnings |
| SSE 事件 | `schemas/events.py` | chat_service → 前端 | 冻结契约,`answer_delta` 非 `delta` |
| `CitationItem` | `schemas/events.py` | citations.py 白名单 | 只安全字段 |

---

## 4. 关键设计决策 + 各自解决什么问题(这是"为什么这么做")

| 决策 | 在哪 | 解决的问题(V1 的痛) |
|---|---|---|
| **行级 TableFact + 精确企业过滤** | `table_facts/repository.query_by_company` | D5:跨企业表格串味(查新创碳谷出宝武碳业型号) |
| **声明式列映射 + 自动推断 + 一次性审核** | `mapping_resolution_service` | 海量表格不靠手写映射,又不乱猜列 |
| **置信度门 + 硬失败** | `scoring.py` | 没型号列绝不出高可信事实;低置信→只留文本不结构化 |
| **表格转文本兜底** | `table_text_renderer` | TableFact 失败 ≠ 表格知识丢失 |
| **NO_TEXT_EVIDENCE 不变量** | `ingestion_service` | "上传成功→无内容→显示正常"的假象 |
| **no_db_slots 守卫** | `db_service`/`sql_builder` | 无条件全表扫 |
| **参数化 SQL** | `sql_builder` | SQL 注入 |
| **grounded prompt + 拒答** | `grounded_prompt`/`answer_service` | 模型编造、答非所问 |
| **引用白名单** | `api/citations.py` | 内部字段/本地路径泄漏(铁律#9) |
| **冻结 SSE 事件契约** | `schemas/events.py` | 前端靠正文猜状态 |
| **config seam(embedding/LLM/rerank/DB)** | `*/factory.py` | 切模型/参数做实验,不改码 |

---

## 5. 什么是真的活的 / 什么是桩或 config-seam（掌握系统最该知道的）

| 能力 | 状态 | 怎么激活 / 备注 |
|---|---|---|
| 文件上传+安全、解析(xlsx/docx/pdf文本/txt) | ✅ 真活 | — |
| 表格自动推断 + D5 隔离 + 审核队列 | ✅ 真活 | — |
| 文档 RAG 问答(检索→证据→答案→引用) | ✅ 真活 | — |
| DB 问答三层 + 路由 | ✅ 真活 | 真 MySQL 要配 `DB_*`(否则 InMemory 空) |
| 向量检索 | 🟡 **默认词面打分** | 配 `EMBEDDING_API_KEY`→Zhipu 语义;`LOCAL_EMBEDDING_PATH`+`pip install -e .[embedding]`→本地 |
| LLM 生成 | 🟡 **默认 ExtractiveGenerator(无LLM)** | 配 GLM key→真 LLM(GLM主+Ollama兜底) |
| 持久化 | 🟡 **默认内存** | `PERSISTENCE_BACKEND=sqlite`→registry/审核/事实落盘 |
| rerank | 🟡 **NoopReranker** | 真 cross-encoder 未建(seam) |
| 闲聊 chat | 🔴 占位字符串 | 未接真闲聊 LLM |
| 向量库持久化(chroma/qdrant) | 🔴 未建 | 仍内存,重启丢向量 |
| PDF 表格抽取 / OCR | 🔴 未建 | TM-3;扫描件现在标 needs_ocr |
| 观测/飞轮、KB管理UI、鉴权 | 🔴 未建 | P4 |
| LoRA router | ⏸ 复用 V1(shadow,不重建) | P3 路由建好后挂 |

⚠️ **运行时耦合**:`infrastructure/v1_config.py` 运行时读 **V1 仓** `config/*.yaml`+`.env`(复用 V1 的 key,硬路径 `E:\...\demo`,可 `V1_BASELINE_ROOT` 覆盖)。**P5 退役 V1 前必须把这些值迁进 V2 自己的 `.env`**。

---

## 6. 怎么自己操作 / 验证(不依赖 AI 自己摸)

**跑起来:**
```powershell
cd apps/api
.\.venv\Scripts\python -m app.main        # http://127.0.0.1:5100,/healthz
cd apps/web && npm run dev                 # http://127.0.0.1:5173
```

**跑测试(测试就是最准的"它实际怎么behave"文档):**
```powershell
cd apps/api && .\.venv\Scripts\python -m pytest -q     # 112 passed
```
想懂某能力?**直接看它的测试**——例:
- D5 不串企业:`app/tests/test_table_facts.py`、`test_xlsx_parser.py`
- 摄入文本优先:`test_text_first_ingestion.py`
- DB 守卫/参数化/路由:`test_db_and_routing.py`
- 检索→答案→拒答:`test_retrieval_answer.py`
- 审核一次复用:`test_mappings_api.py`
- 持久化重启不丢:`test_persistence_sqlite.py`

**翻 feature flag / 配 seam:**`.env`(从 `.env.example` 拷)。`FF_V2_CHAT_API`/`FF_V2_TABLE_FACTS` 开路由;`EMBEDDING_API_KEY`/`GLM_API_KEY`/`DB_*`/`PERSISTENCE_BACKEND=sqlite` 激活真实组件。

**追一个请求:** 从 `api/chat.py` → `chat_service.run_chat_stream` 顺着 §2 的表逐函数读,每个分支都是一个 `_run_*` 函数,一眼到底。

---

## 7. 快速导航("想看 X 去哪")

| 想了解 | 去 |
|---|---|
| 谁用了谁(总装配) | `app/application/container.py` |
| 一个问题怎么被回答 | `app/application/chat_service.py` |
| 路由怎么决定 | `app/domain/routing/router.py` |
| 表格怎么不串企业 | `app/domain/table_facts/`(尤其 repository/scoring/mapping_resolution_service) |
| 文件怎么变知识 | `app/application/ingestion_service.py` |
| DB 怎么查 | `app/domain/db/` + `app/infrastructure/db/` |
| 检索怎么做 | `app/domain/retrieval/planner.py` |
| 事件契约 | `app/schemas/events.py` |
| 配置/seam | `app/core/config.py` + 各 `infrastructure/*/factory.py` |
| 还差什么才追平 V1 | `docs/migration/v1_v2_capability_ledger.md` |

---

> 维护提示:每次有阶段性改动(新增能力/改路由/接真实组件),更新 §5(活/桩表)和 §2.1(路由表)——这两块最容易过时,也最影响你对"系统现在到底在做什么"的判断。
