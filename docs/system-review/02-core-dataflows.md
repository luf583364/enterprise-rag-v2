# 02 · 核心数据流白盒化（P0–P9 接管审查 · 第二部分）

> 只读审查产物。证据来源优先级：**当前真实代码 > Gate 测试 / 单测 > `docs/reports/p0..p9_report.md` > 配置与注释**。三种证据强度严格区分标注：**〔代码〕**=读代码得出的静态结论、**〔单测/Gate〕**=有自动化测试断言、**〔手工实测〕**=报告里有真实进程的 HTTP/CLI 记录，三者不得混为"已真实跑通"。无法确认一律标「待独立确认」，不臆测。正文中文，标识符（路径/类名/字段名/接口名）保留英文。

## 审查开始前的 Git 状态记录（本次，独立于 Part 1）

```
$ git rev-parse HEAD
5b58958f3250500110954348440307bc4239d45e   # 与 Part 1 相同基线，无新提交

$ git status --short
 M .claude/launch.json
 M .env.example
 M apps/api/app/api/admin.py
 M apps/api/app/api/chat.py
 M apps/api/app/core/config.py
 M apps/api/app/schemas/admin.py
 M apps/api/app/tests/test_admin.py
 M apps/api/app/tests/test_chat_api.py
 M apps/web/src/api/chat.ts
 M apps/web/src/components/AppShell.vue
 M apps/web/src/components/chat-home/ChatInputPanel.vue
 M apps/web/src/components/dialogue/DialogueComposer.vue
 M apps/web/src/modules/console/components/MetricCard.vue
 M apps/web/src/modules/console/pages/{BadCasesPage,ModelExperimentsPage,RetrievalAnalysisPage}.vue
 M apps/web/src/router/index.ts
 M apps/web/src/stores/{chat.test,chat,dialogue}.ts
 M apps/web/src/types/admin.ts
 M apps/web/src/views/{HomeView,KnowledgeView}.vue
 M apps/web/vite.config.ts
?? apps/web/src/components/StreamingOutputToggle.vue
?? apps/web/src/stores/settings.ts
?? apps/web/src/utils/{typewriter,typewriter.test,adminFileFormat,adminFileFormat.test}.ts
?? apps/web/src/{api/admin.test,api/chat.test,router/startupRoute.test,views/KnowledgeView.test}.ts
?? apps/web/src/views/LoginView.vue
?? .codex-screens/ .tmp/ apps/api/.pytest_local_tmp_debug/ docs/learning/*
```

**与 Part 1 的差异**：Part 1 审查时 `apps/api/` 后端 100% 干净、漂移全部集中在前端。**本次后端也出现工作树改动**（`admin.py`/`chat.py`/`config.py`/`schemas/admin.py`/两个 test 文件），来源为**本会话内我自己所做的"流式输出前端开关"改动**（`chat.py` 的 `CHAT_RESPONSE_MODE` 分支、`config.py` 新增配置项——这两处经本会话直接读码确认）**加上一个并行会话对 `admin.py`/`schemas/admin.py`/`KnowledgeView.vue` 等文件的改动**（本会话未产生，来源与内容待独立确认）。本文对每处引用统一标注证据强度与是否属于工作树漂移，绝不因为"文件显示 M"就默认其内容不可信——凡本会话本次或之前直接读取过当前内容的文件，按当前内容记述；凡未重新读取、只能拿旧结论或 Part 1 基线结论的，明确标注。

---

## 链路 1：文件上传 → 解析 → 切块 → Embedding → collection 写入 → 前端状态展示

#### 功能目标
把一份原始文件（PDF/DOCX/XLSX/文本）转成可检索的向量 chunk + 结构化 table_facts，全程状态可追踪、可轮询、失败可定位、重复处理幂等。

#### 用户如何触发
`KnowledgeView.vue`（`/knowledge`）里选中一个知识库，拖拽或选择文件上传。**该文件当前工作树漂移幅度极大**（对基线 2746 行改动，本次未逐行核对其当前 UI 交互，只能确认它最终仍会调用 `stores/admin.ts` 的 `uploadDocument`——`stores/admin.ts` 本身不在漂移文件列表内，按当前内容记述）。

#### 前端入口与最终页面展示
`KnowledgeView.vue` → `useAdminStore().uploadDocument(file, docCompany)`〔代码，`stores/admin.ts:117`〕→ `adminApi.uploadDocument(apiKey, kbId, file, docCompany, asyncMode=true)`〔代码，`api/admin.ts:107`〕。上传后不阻塞：`void pollJobUntilDone(job.job_id)`〔代码，`stores/admin.ts:129,137`〕以 900ms 间隔轮询、最多 200 次（约 3 分钟），把 `status/stage/progress/error` 原地 patch 回 `files` 数组，驱动进度条渲染；终态时若当前正查看该 KB/该文件还会联动刷新文件列表与详情。

#### API 与输入数据
`POST /api/knowledge-bases/{kb_id}/documents`〔代码，`api/documents.py:47`〕，`multipart/form-data`：`file`、`doc_company`（可选）、`async_mode`（表单字段，**后端契约默认 `false` 同步**，前端 `admin.ts` 显式总是传 `true`）。门控：`require_flag("table_facts")`，**该路由本身不要求 `X-API-Key`**（区别于 `/api/admin/*`）。

#### 主调用链
`documents.py upload_document` → `upload_security.validate_upload(filename, content_type, content)`（后缀/类型白名单 + 大小上限）→ `file_id = uuid.uuid4().hex` → `container.file_store.save(kb_id, file_id, content, suffix)` → 构造 `IngestionJob(job_id=uuid.uuid4().hex, status=uploaded)` → **异步分支**：立即 200 返回该 job，`BackgroundTasks` 调度 `_run_async_ingest`〔代码，`documents.py`，函数名经 Part 1 图谱与 P1 报告交叉确认，本次未重新逐行核对函数体〕在同一进程内继续跑；**同步分支**：直接调用下面的链条并等待。

核心处理在 `IngestionService.ingest()`〔代码，`application/ingestion_service.py:76`〕：
`job.transition_to(parsing)` → `parser_router.select(content_type, file_name).parse(...)` → `job.transition_to(chunked)` → `preprocess_table()` 逐表预处理 → `chunk_document(prose_doc, kb_id)`〔代码，`domain/retrieval/chunker.py:18`，`DEFAULT_MAX_CHARS=600`，按块边界打包、遇分页边界强制切断；每个表格行单独成一个 `table_row` chunk〕+ `render_table_text_records()`（表格转文本证据）→ `filter_low_quality(records)` 质量门 → `MappingResolutionService.resolve()` 逐表映射（高置信度→facts，低置信度→审核队列/保留文本）→ **幂等重建**：`vector_store.delete_by_file()` 先删后 `vector_store.upsert()`（内部按 `embedding_provider.embed_documents()` 批量取向量；无 provider 时 `embedding_json=None`，查询期退化为词面重叠打分）→ `table_fact_repo.delete_by_file()` + `add_many(facts)`（仅 `job.enabled` 时）→ `job.transition_to(indexed)` → `job.transition_to(ready)`。任一阶段异常 → `job.fail(str(exc))`；OCR 需求 → `job.needs_ocr(...)`。

异步路径每次状态迁移都触发 `on_stage` 回调，把 `stage/progress` 写回 job 存储并 `append_log`。

#### 数据结构与关键关联 ID
| ID | 生成点 | 去向 |
|---|---|---|
| `kb_id` | 用户/前端提供（建 KB 时） | 贯穿 job/vector metadata/table_facts/collection 解析 |
| `file_id` | `documents.py:68 uuid.uuid4().hex` | `ingestion_jobs.file_id`(唯一)、`vector_records.file_id`、`table_facts.file_id`、`FileStore` 路径 |
| `job_id` | `documents.py uuid.uuid4().hex`（兼作轮询键） | `ingestion_jobs.job_id`(PK)、`ingest_logs.job_id`、前端轮询 URL |

collection 名由 `Container.collection_for_kb(kb_id)` 解析：sqlite 模式下经 `IndexVersionRegistry.active_collection`（有 active 版本→`kb_{kb}_v{n}`，否则→`kb_default`）；memory 模式下 `index_registry is None`，恒为 `kb_default`。

#### 数据读写位置
原始文件 → `FileStore`（`infrastructure/storage/file_store.py`）；`ingestion_jobs`/`ingest_logs` 表（sqlite 后端）或 `InMemoryIngestionJobStore`（memory 后端，进程重启即丢）；向量 → `vector_records` 表或进程内 dict；`table_facts` 表或 `InMemoryTableFactRepository`。

#### 状态变化
`IngestionStatus`：`uploaded → parsing → chunked → indexed → ready`（happy path）；任意阶段异常 → `failed`；需要 OCR → `needs_ocr`。**均为终态或可恢复态，无中间态持久化"进度百分比"以外的细粒度快照**。

#### 同步、异步、SSE、启动补偿边界
- `async_mode=false`（契约默认）：请求线程内同步跑完整个 `ingest()`，响应即最终态。
- `async_mode=true`（前端实际使用）：`BackgroundTasks` 在**同一进程**内后台跑，不是独立 worker/队列；请求先返回 `uploaded`，前端轮询获取真实终态。
- **无 SSE**：上传/入库全程是 HTTP 轮询，不走 SSE。
- **无启动补偿**：〔代码，未发现相关逻辑〕若进程在某个 `BackgroundTasks` 执行到一半时崩溃，该 job 会永久停在崩溃时的 `stage`，重启后**没有任何机制去发现或续跑它**——这与 Outbox（有启动补偿 `drain`）形成鲜明对比，是一个真实的功能缺口，见「我作为项目负责人必须能回答的问题」。

#### 权限、脱敏与安全边界
`require_flag("table_facts")`；`upload_security.validate_upload` 做后缀/MIME 白名单 + 大小上限；**该上传路由不需要 `X-API-Key`**（区别于同样操作文件的 `/api/admin/files/*`，后者需要 key）——待独立确认这是否是刻意设计（比如给"内部可信网络"用）还是遗留缺口。无内容去重/无文件级鉴权（任何能打到这个 flag 开启的部署都能以任意 `kb_id` 上传）。

#### 异常与降级路径
解析失败 → `job.fail`，原因写入 `job.error`；需要 OCR → `job.needs_ocr`（有 `rapidocr_engine.py` 兜底链路，本次未重新核对其细节）；无 embedding provider（`APP_ENV=test` 或未配 key）→ 优雅退化为词面重叠检索，**不报错**；质量门 `filter_low_quality` 剔除过短/重复 chunk 但不影响整体 job 状态；无可检索文本（`kept_records` 为空）→ 直接 `job.fail("NO_TEXT_EVIDENCE...")`。

#### 如何手工复现
```
curl -F file=@doc.pdf -F async_mode=true \
  http://127.0.0.1:5100/api/knowledge-bases/{kb_id}/documents
curl http://127.0.0.1:5100/api/documents/{job_id}
curl http://127.0.0.1:5100/api/documents/{job_id}/logs
```

#### 如何观察这条链路
`GET /api/documents/{job_id}/logs`（阶段时间线）；`GET /api/admin/kb/{kb}/files`（chunk 计数）；`GET /api/admin/vector/collections`（collection 级向量总数）；`GET /api/admin/files/{file}/chunks`（chunk 预览 + quality_stats）。

#### 对应测试与验证证据
- 〔单测〕`test_documents_api.py`、`test_ingestion.py`、`test_ingestion_fixtures.py`、`test_text_first_ingestion.py`、`test_table_facts.py`。
- 〔Gate〕`test_gate_p1.py::test_p1_1_async_upload_polls_to_ready`（真实走完 uploaded→ready 并断言 `on_stage` 回调写入）、`::test_p1_3_reprocess_consistency`（重复 reprocess 不重复计数）。
- 〔手工实测，P1 报告〕真实 uvicorn 进程（非 TestClient）+ 60 页真实 PDF，`async_mode=true` 后 0.12s 返回、真实挂钟轮询到 `ready`，`logs` 显示 5 行阶段时间戳；**进程 kill + 重启后**（同一 sqlite 文件）`GET /api/admin/kb`/`GET /api/documents/{job_id}` 结果不变，证明持久化真实生效（仅 sqlite 后端）。

#### 关键代码定位
`api/documents.py:47-134`、`application/ingestion_service.py:58-224`、`domain/retrieval/chunker.py:18`、`domain/retrieval/quality.py`、`application/mapping_resolution_service.py`、`stores/admin.ts:117-175`、`api/admin.ts:54-78,107`。

#### 我作为项目负责人必须能回答的问题
1. 如果 `BackgroundTasks` 执行到一半进程崩溃，这个文件会永久卡在中间状态吗？——**会**，且无自动发现/续跑机制，需人工用 `/reprocess` 触发全量重来（幂等，安全）。
2. 同名文件重复上传会怎样？——**永远生成新 `file_id`，两份数据并存**，零去重检测（详见此前 Q17 讨论的方案）。
3. chunk 大小是否可配？——**当前硬编码 `DEFAULT_MAX_CHARS=600`**，`config_autofill.py` 里的 `"chunk_size": 500` 从未被传入实际调用，是死配置。

#### 待独立确认项
- `_run_async_ingest` 函数体本次未重新逐行核对（跨会话沿用 Part 1 图谱 + P1 报告的一致结论）。
- `KnowledgeView.vue` 当前工作树版本的具体交互/视觉，与本节描述的"最终仍调 `uploadDocument`"是否完全一致，需要独立在浏览器里点一遍确认。
- 上传路由不要求 API Key 是否为有意设计。

---

## 链路 2：知识库选择 → Chat 请求 → Router → RAG / DB / Chat 分支

#### 功能目标
一次用户提问，先消解上下文、抽取业务槽位，再用确定性规则（不靠 LLM 猜）决定这轮该走文档检索、受管 DB 查询、纯聊天，还是先要求澄清。

#### 用户如何触发
`/qa`（`ChatView.vue`，可绑定 `kb_id`）或 `/dialogue`（`DialogueView.vue`，不绑定 KB）输入框发送消息。

#### 前端入口与最终页面展示
`stores/chat.ts sendMessage()` / `stores/dialogue.ts sendMessage()` → `streamChat({message, session_id, kb_id, history, stream:true}, {onEvent: applyEvent})`〔代码，`api/chat.ts`〕→ `POST /api/chat`。路由决策本身通过 SSE `route` 事件回传，前端存进 `trace.value.route`（仅 `chat.ts`，`dialogue.ts` 不暴露 trace 面板）供调试查看，不直接影响气泡渲染。

#### API 与输入数据
`POST /api/chat`〔`api/chat.py:20`〕。请求体 `ChatRequest{message, session_id, kb_id, history, stream}`。**注意**：`chat.py` 当前工作树版本多了一层 `_should_stream_response(request.stream, settings)`〔代码，本会话新增/发现，`core/config.py` 新增 `chat_response_mode: str = "auto"`〕——`auto` 时听 `request.stream`；`stream`/`non_stream` 会强制覆盖客户端请求。这一层只影响**传输格式**（SSE vs 一次性 JSON），不影响路由决策本身。

#### 主调用链
`chat_service.run_chat_stream()`〔`application/chat_service.py:121`〕：
1. `resolve_context(request.message, request.history)`〔`domain/context/resolver.py:24`〕→ `ContextResolution{dialogue_act, standalone_query, must_retrieve, must_cite}`——正则规则链：反问确认/纠正前缀/"继续查"续问/纯问候（`_GREETING_RE`，仅精确匹配"你好/您好/hello/hi"）/短问句续问/长度阈值兜底。
2. `extract_slots(standalone_query)` → `DbSlots`（订单号/快递单号/牌号等结构化槽位）。
3. `decide_route(standalone_query, kb_id=, slots=, dialogue_act=)`〔`domain/routing/router.py:30`〕→ 五路由，业务槽位优先于一切：`dialogue_act=clarify 且无DB意图→clarify`；`有DB槽位+绑定KB→hybrid`；`有DB槽位→db`；`有DB意图但无槽位+未绑KB→db`（会被 db_service 因缺槽位而拒答，不是误判，是刻意让缺槽位的引导文案统一从 db 分支出）；`绑定KB→doc`；否则`→chat`。每个决策都带 `reason_codes`（如 `DB_ORDER_ID_FOUND`），SSE 里原样带出，可审计"为什么这样路由"。
   〔2026-07-07 已取代更新〕本条两处结论已被后续提交取代：① `_GREETING_RE` 不再是"仅精确匹配你好/您好/hello/hi"——先扩为 12 词白名单（记忆窗口提交），后进一步容忍语气词/标点变体（`你好啊`/`你在吗?` 等）；② `decide_route` 新增 keyword 参数 `must_retrieve`（默认 True），resolver 判定为问候（must_retrieve=False）时**即使绑定 KB 也走 chat**（reason `CHAT_GREETING_NO_RETRIEVAL`，置于槽位判定之后——槽位仍优先），不再出现"问候在 /qa 拖回 5 条无关引用"的行为；短残句 <6 字的 clarify 兜底本身不变。

#### 数据结构与关键关联 ID
`request_id = str(uuid.uuid4())`〔`chat_service.py`，每次调用生成〕是本次请求全生命周期的关联主键，经 SSE `start`/`done` 回前端，也是 QueryLog/Audit/Evidence/Span 的 join 键。`kb_id`/`session_id` 由前端传入，服务端不做二次生成。

#### 数据读写位置
路由决策本身不落库；`RouteEvent` 经 SSE 回前端，路由相关的聚合统计落 `queries.jsonl`（`route` 字段）。

#### 状态变化
无持久状态机——路由是每次请求的纯函数决策，不跨请求记忆。

#### 同步、异步、SSE、启动补偿边界
`run_chat_stream` 是 async generator；`api/chat.py` 用 `chat_event_stream()`（`application/sse.py`）转成 `text/event-stream`。`stream=false` 时走 `run_chat`（内部把同一个 async generator 完整消费掉再拼一个 `ChatResponse`），**路由逻辑本身完全相同**，只是外层传输格式不同。无启动补偿概念（路由是纯请求内计算）。

#### 权限、脱敏与安全边界
`require_flag("chat_api")`；路由决策本身不含敏感信息，`reason_codes` 是预定义常量字符串，不含用户原文。

#### 异常与降级路径
`resolve_context`/`decide_route` 都是纯正则+规则判断，无外部依赖、无网络调用，理论上不会抛异常；若 pipeline 后续阶段抛异常，外层 `try/except Exception` 兜底为 `ErrorEvent(code="chat_pipeline_error")`。

#### 如何手工复现
```
curl -N -X POST http://127.0.0.1:5100/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message":"订单 RD0792504250068 详情","session_id":"s1","kb_id":"kb1","stream":true}'
```
观察第 3 个 SSE 事件（`event: route`）里的 `route`/`reason` 字段。

#### 如何观察这条链路
SSE `route` 事件（实时）；`GET /api/observability/router-report`（P2-3，按路由聚合的分布/拒绝率/p50/p95）；`GET /api/observability/queries/{request_id}`（单请求详情含 route 字段）。

#### 对应测试与验证证据
- 〔单测〕`test_db_and_routing.py`：`test_router_db_slot_wins_with_reason_code`、`test_router_doc_when_kb_no_slot`、`test_router_doc_kb_wins_over_missing_slot_db_intent`、`test_router_clarify_and_chat_fallback`、`test_router_db_intent_without_slot_routes_to_db_guard`——五条路由的判定优先级逐条断言。
- 〔单测〕`test_chat_api.py::test_chat_stream_routes_document_question_to_rag_with_safe_citations`、`::test_chat_stream_routes_order_question_to_db_with_table_and_safe_citations`、`::test_chat_stream_hybrid_runs_doc_and_db_paths`、`::test_chat_stream_db_intent_without_slot_refuses_without_querying`。
- 〔Gate〕`test_gate_p0.py::test_p0_2_chat_route_uses_generator`。

#### 关键代码定位
`domain/context/resolver.py:24`、`domain/routing/router.py:30`、`application/chat_service.py:121-187`、`api/chat.py:20-59`。

#### 我作为项目负责人必须能回答的问题
1. 一句"帮我查一下碳纤维参数"如果没绑 KB 会去哪？——`has_doc=false`，若无 DB 槽位/意图 → `chat`（走纯对话，不检索、不查库）。
2. 路由错判的兜底是什么？——没有"二次确认"机制，`reason_codes` 只用于审计追溯，不用于运行时纠错。

#### 待独立确认项
`_should_stream_response`/`CHAT_RESPONSE_MODE` 是本会话内新出现的工作树代码，其默认值、是否已被其他地方依赖，需要独立确认当前 `.env`/config 实际取值。

---

## 链路 3：Chat → LLM → SSE → 前端消息与 Citation 展示

#### 功能目标
把路由决策之后产生的答案文本，通过冻结的 SSE 契约，增量、可追溯地送到前端，同时把引用来源与检索元信息一并透传，而不仅仅是答案本身。

#### 用户如何触发
同链路 2——一次发送即触发。

#### 前端入口与最终页面展示
`api/chat.ts streamChat()` 用 `response.body.getReader()` 真流式读取 → `SseParser.feed(chunk)`〔`utils/sseParser.ts`，逐块解析、强制事件顺序：`start` 必须最先、`error` 之后不得再有 `answer_delta`、`done` 之后不得再有任何事件〕→ `stores/chat.ts` / `stores/dialogue.ts` `applyEvent()` 按事件类型分流：`answer_delta`→拼正文，`table`→表格，`citations`→引用，`retrieval`/`route`/`context`→trace（仅 chat.ts）。渲染组件：`MessageBubble.vue`（正文 + 表格）、`CitationBadges.vue`（引用徽标）。

#### API 与输入数据
同链路 2 的 `POST /api/chat`；本节聚焦响应侧。

#### 主调用链
- **doc 路由**：`_run_doc_answer` → `AnswerService.answer(query, kb_id, company=)`〔`application/answer_service.py:32`〕→ `RetrievalService.retrieve()` → `RetrievalPlanner.plan()`（`domain/retrieval/planner.py:36`，`top_k` **硬编码 5**，从未被上层传参覆盖）→ 无证据则直接拒答（`refused=True`，不调用生成器）；有证据则 `build_grounded_prompt()` → `self._generator.generate(prompt, pack)`。
- **生成器**：`Container.generator = build_llm_generator(settings, app_config)`〔`infrastructure/llm/factory.py`〕——GLM 主用（`GLMGenerator`，请求体 **`"stream": false`**，服务端算完整段才一次性返回，本会话内实测一次真实调用耗时 10.4s）+ Ollama 兜底（`FallbackGenerator`）；`APP_ENV=test` 或无 key 时为 `None`，`AnswerService` 退化到 `ExtractiveGenerator`（直接拼证据原文，不调用任何模型）。
- **分片**：`_stream_text(text, chunk_size=64)` 把生成器返回的**完整字符串**切成 64 字符片，逐片包成 `AnswerDeltaEvent` yield——这是"伪流式"：生成早已完成，分片只是传输层的视觉效果。
- **前端二次分片**：本会话新增 `createTypewriter()`〔`utils/typewriter.ts`，本会话内直接实现并在真实浏览器验证〕在收到 `answer_delta` 后按 `charsPerTick=3/intervalMs=20` 二次匀速吐出，`done`/`error`/中断时 `finish()` 强制把剩余缓冲区一次性 flush（保证不丢字），由 `stores/settings.ts` 的开关控制启停。
- **引用**：`citation_items_from_evidence(result.evidence.items)`〔`api/citations.py`，本次未重新逐行核对，Part 1 已确认为端到端单一真源〕→ `CitationsEvent`。

#### 数据结构与关键关联 ID
`CitationItem` 白名单字段：`citation_id/source_type(table_fact|chunk|db_row)/file_id/file_name/page/table_id/score/source_span/preview_text`——永不含绝对路径或完整 chunk 正文。`request_id` 贯穿本节所有事件。

#### 数据读写位置
本节本身只读（检索），答案文本不落库（除非命中链路 5 的会话持久化、链路 6 的 Evidence/Span）。

#### 状态变化
无持久状态；SSE 流的"状态"只存在于 `SseParser`/`stores` 的内存序列校验里（`seenAny/seenError/seenDone`）。

#### 同步、异步、SSE、启动补偿边界
`_stream_text` 无人为延迟，chunk 之间的时间间隔完全由网络/事件循环调度决定，不是匀速吐字；前端 `createTypewriter` 用 `setInterval` 补上匀速视觉效果，这一层纯前端、不影响后端产出的实际内容。若一次 SSE 响应在极短时间内（如受管 DB 分支的固定文案）全部到达，前端打字机可能来不及跑满一个 tick 就被 `done` 的 `finish()` flush 掉——**是设计内行为，不是 bug**（本会话内用真实浏览器 + fake fetch 验证过 ON/OFF 两种模式）。

#### 权限、脱敏与安全边界
引用字段白名单化，不泄露绝对路径/完整正文；`role`（经 `resolve_role`）决定 `/api/observability/*` 读取端是否脱敏，但**不影响 `/api/chat` 本身返回给发起请求的调用方的内容**——SSE 流本身不做二次脱敏。

#### 异常与降级路径
生成器为 `None` → 固定降级文案（"当前普通智能对话模型未配置..."）；`generator.generate()` 抛异常 → catch 后返回"当前模型服务暂时不可用，请稍后再试。"；**本会话内曾实测到 GLM 真实调用成功返回但内容为空字符串（无异常）**，这种情况下 `_stream_text("")` 返回零个 chunk，前端 `sealAssistant("complete")` 触发"已完成，但没有生成可展示内容。"兜底文案——**这是一个待独立确认的真实观察，怀疑与 `glm-5.1` 模型名/推理型模型的 token 预算有关，未定位根因**。

#### 如何手工复现
同链路 2 的 curl 命令，`stream:true` 时用 `-N` 保持长连接观察逐个 SSE 事件到达。

#### 如何观察这条链路
浏览器 Network 面板看 `/api/chat` 的原始 SSE 文本；`GET /api/observability/queries/{request_id}` 看落盘后的路由/耗时聚合；`GET /api/observability/evidence/{request_id}`（链路 6）看模型实际看到的证据。

#### 对应测试与验证证据
- 〔单测〕`test_chat_api.py` 全量（见链路 2 列表）+ `test_chat_stream_document_question_without_evidence_refuses_with_empty_citations`（零证据必拒答，不臆造引用）。
- 〔本会话单测，真实新增〕`utils/typewriter.test.ts` 6 个用例（fake timer 精确验证渐进吐字、`finish()` 补齐、`cancel()` 丢弃）；`stores/chat.test.ts` 新增 3 个用例覆盖开启/关闭两种模式 + `done`/`error` 均能补齐尾部文本。
- 〔手工实测，本会话真实浏览器〕开启模式下真实 DOM 增长轨迹 `[1,3,6,9,224]`（每 tick 精确 +3），关闭模式下 `[1,232]`（一次性跳变），两种模式终值均与源文本逐字节一致。

#### 关键代码定位
`application/chat_service.py:395-447`（`_run_doc_answer`）、`application/answer_service.py:32`、`infrastructure/llm/generator.py:55-91`（`GLMGenerator._request`，`"stream": false`）、`infrastructure/llm/factory.py`、`utils/typewriter.ts`、`stores/chat.ts:180-218`、`utils/sseParser.ts`。

#### 我作为项目负责人必须能回答的问题
1. 现在是真流式生成吗？——**不是**。后端一次性生成完整答案再分片发送；真正的"边想边吐"需要把 `GLMConfig` 的 `stream:false` 改成 `true` 并把 `Generator` 协议从返回 `str` 改成可迭代 chunk，是一次协议级改造，不是配置开关。
2. 前端打字机效果和后端生成速度是什么关系？——完全解耦。前端打字机只决定"已经收到的文本多快显示出来"，不影响也不能加速后端生成。
3. GLM 返回空内容会怎样？——不报错，静默显示"已完成，但没有生成可展示内容"，用户体验上像是"AI 什么都没说"，容易被误判为 bug 而非模型行为。

#### 待独立确认项
GLM 返回空内容的复现概率与根因（模型名/`max_tokens`/推理型模型）；`citation_items_from_evidence` 当前实现细节本次未重新核对。

---

## 链路 4：DB Query → Query Catalog → row_filters → 参数绑定 → role_fields → 前端结果展示

#### 功能目标
把自然语言里的业务槽位（订单号/快递单号/牌号）映射到一条**预先审核过的参数化 SQL**，按角色做行级/列级收窄，绝不拼接用户文本进 SQL、绝不对未审核的查询放行。

#### 用户如何触发
`/qa` 或 `/dialogue` 输入含订单号/快递单号等槽位的问题（如"订单 RD0792504250068 详情"）。

#### 前端入口与最终页面展示
同链路 3 的 SSE 通道；DB 结果专属的 `TableEvent` 由 `MessageBubble.vue` 渲染成 `<table>`。

#### API 与输入数据
`POST /api/chat` → 路由为 `db`/`hybrid` 时进入本链路；也可被 `DbService.query()` 独立调用（如未来的纯 DB 查询接口，当前无直接对外路由，只经 chat 管道触达）。

#### 主调用链
`DbService.query(user_input, role=, request_id=)`〔`application/db_service.py:44`〕：
1. `extract_slots(user_input)` → `DbSlots`。
2. `catalog.match(slots)`〔`domain/db/catalog.py:47`，按 `query_type` 精确匹配〕→ `QueryCatalogItem` 或 `None`（无槽位/无匹配 → `warnings=["no_db_slots"]`，审计 `outcome="denied"`）。
3. `build_query(slots, catalog, role=)`〔`domain/db/sql_builder.py:33`〕：取 `item.sql`；若 `item.row_filters.get(role)` 存在，`_and_row_filter()` 把过滤片段 `AND` 进 SQL（`WHERE`/`AND` 视原 SQL 是否已有 `WHERE` 而定）；`_bind_catalog_sql()` 用正则把 `:slot_name` 占位符替换成 `%s`，同时按顺序收集绑定值——**值只作为参数，从未拼进 SQL 字符串**；`allowed_fields = item.role_fields.get(role, ())`。
4. `enforce_query_policy(catalog_item, role=)` — 角色是否在 `item.roles` 白名单内，不在 → `QueryPolicyError` → `warnings=[exc.code]`，审计 `outcome="denied"`。
5. `executor.execute(sql_query)` → 真实执行（`InMemorySqlExecutor`/MySQL/Oracle 三选一，由 `build_sql_executor` 按 `app_config.databases[slot].driver` 工厂选择）。
6. `format_result()` 组装列/行 → `apply_result_policy(result, sql_query)`〔`domain/db/result_policy.py:11`〕：先按 `result_limit` 截断（加 `result_truncated` 警告）→ 按 `sensitive_fields` 掩码为 `***` → 按 `query.allowed_fields`（即 `role_fields`）**裁剪列**（只保留白名单列）→ 按 `enum_labels` 追加人类可读的枚举标签列。
7. 无论哪一步结束，`_record_audit()` 都会写一条 `AuditRecord`（见链路 6）。

#### 数据结构与关键关联 ID
`SqlQuery{sql, params, columns, query_id, db_slot, sensitive_fields, allowed_fields, enum_labels}` 是本链路的核心 DTO；`request_id`（贯穿 SSE/Audit）、`query_id`（Catalog 条目 ID，如 `sales_order_detail`）、`db_slot`（数据源名，如 `sales_db`）是审计里能对上号的三个键。

#### 数据读写位置
Query Catalog 本身**不是数据库表**，是配置（`application.*.yaml` `governed_query.catalog` → 启动时 `build_query_catalog()` 构建并做 SQL 安全校验，运行期不可写）；查询结果不落库，只经 SSE 回前端；审计落 `audit.jsonl`（经 Outbox，见链路 6）。

#### 状态变化
无状态机——每次查询都是无状态的一次性执行。

#### 同步、异步、SSE、启动补偿边界
`DbService.query()` 是同步调用（在 `chat_service` 的 async 管道里直接调用，无独立线程池）；结果通过 `TableEvent`/`AnswerDeltaEvent` 经 SSE 回传，无额外异步落地。

#### 权限、脱敏与安全边界
**三层防线**，`catalog.py:98 _validate_catalog_sql` 在**启动时**校验：必须 `SELECT` 开头、不含分号、不含 `insert/update/delete/drop/alter/...` 等禁词、不用 `SELECT *`（除非是白名单的外层包裹）、Oracle 数据源禁用 `LIMIT`、`row_filters`/占位符必须都在 `required_slots`/`optional_slots` 里声明过（`_validate_declared_placeholders`）——**校验失败直接在进程启动时抛异常，绝不会带着一条有问题的 SQL 上线**。运行期：`row_filters` 按角色注入 WHERE（行级）、`role_fields` 按角色裁剪返回列（列级）、`sensitive_fields` 掩码、密码经 `SecretProvider`（`EnvSecretProvider`，仅读环境变量，`None` 时退回配置原值）解析，从不落审计。

#### 异常与降级路径
无槽位 → 拒答文案，不查库；角色越权 → `access_denied`，仍写审计（`outcome="denied"`）；SQL 执行异常（`SqlExecutionError`）→ `warnings=[exc.code]`，审计 `outcome="error"`；结果超 `max_rows` → 截断 + 警告，不报错。**任何一条分支都会走到 `_record_audit`，没有"悄悄失败不留痕"的路径**。

#### 如何手工复现
```
curl -N -X POST http://127.0.0.1:5100/api/chat \
  -d '{"message":"订单 RD0792504250068 详情","session_id":"s1","stream":false}'
```
观察返回的 `table`/`citations`；对照 `GET /api/observability/audit` 里同 `request_id` 的记录核对 `slot_keys`（只有键名，无值）。

#### 如何观察这条链路
`GET /api/observability/audit`（脱敏后的执行记录）；`GET /api/admin/query-catalog`（P4-1，只读投影当前 Catalog）；`GET /api/admin/datasources`（数据源配置完整性，非连通性探测）。

#### 对应测试与验证证据
- 〔单测〕`test_db_and_routing.py`：`test_build_query_is_parameterized_no_injection`、`test_build_query_binds_express_number`、`test_db_service_refuses_without_slot`、`test_db_service_executes_with_valid_sales_order_slot`、`test_result_policy_masks_sensitive_fields_and_adds_enum_labels`。
- 〔Gate〕`test_gate_p9.py::test_p9_2_row_filter_injected_per_role_and_validated`、`::test_p9_3_role_field_matrix_prunes_columns`、`::test_env_secret_provider_locked`、`::test_datasources_no_secret_leak_locked`。
- 〔手工实测，P9 报告〕真实脚本对同一 Catalog 条目分别用两个角色查询：`sales` 角色被注入 `AND (TENANT_ORDER = %s)` 后查出 0 行，`logistics` 角色走原始 SQL 查出 1 行且被裁剪到仅 `ORDERNUM` 列；`executed_sql` 转录证明确实是参数化占位符 `%s`，不是字符串拼接。

#### 关键代码定位
`application/db_service.py:44-169`、`domain/db/sql_builder.py:33-108`、`domain/db/catalog.py:98-149`、`domain/db/result_policy.py:11-95`。

#### 我作为项目负责人必须能回答的问题
1. 用户能不能通过话术让系统跑任意 SQL？——**不能**，SQL 模板在启动时就已固定并校验过，用户输入只能落进已声明的占位符成为绑定参数。
2. 换一个角色能看到的列会不同吗？——**会**，`role_fields` 直接裁剪返回列，`row_filters` 直接收窄可见行，两者都在 Catalog 加载期做过安全校验。
3. 真实 Oracle/MySQL 库上这套东西真的连通、真的按预期执行吗？——〔待独立确认，见下〕。

#### 待独立确认项
真实 Oracle/MySQL 连通性与 `row_filters`/`role_fields` 在真实 SQL 引擎上的最终执行结果——现有验证全部基于 `InMemorySqlExecutor` 或示例配置里 disabled/incomplete 的数据源，未在真实业务库上跑过。

---

## 链路 5：Session / Message 持久化与恢复

#### 功能目标
让"新建会话/重命名/删除/翻看历史消息"这类操作有服务端持久化镜像，同时**绝不让服务端持久化成为 chat 管道的第二真相源**——前端本地状态永远是权威、服务端只是尽力而为的镜像。

#### 用户如何触发
`SessionRail` 组件里新建/切换/重命名/删除会话；每次发消息后自动镜像。

#### 前端入口与最终页面展示
`stores/sessions.ts`（会话列表本身，`createSession`/`selectSession`/`renameSession`/`deleteSession`）+ `stores/chat.ts`/`stores/dialogue.ts`（消息镜像，`persistMessage`/`hydrateMessages`）→ `api/sessions.ts sessionsApi`。**关键设计**：会话/消息的本地操作全部**同步**完成、立即可用；服务端镜像是 `void ...api.xxx(...).catch(() => {})`——即使 501/网络失败也绝不影响本地行为。

#### API 与输入数据
6 个路由，`prefix=/api/sessions`，全部只需要 `require_flag("chat_api")`：`GET /`（列表，可按 `session_type` 过滤）、`POST /`（建会话）、`PATCH /{id}`（改标题）、`DELETE /{id}`（删会话+级联删消息）、`GET /{id}/messages`（历史，oldest→newest）、`POST /{id}/messages`（追加消息）。

#### 主调用链
`api/sessions.py`〔全文件〕：每个路由先 `_sessions_or_501(container)`——`container.state_sessions is None` 时（即 `PERSISTENCE_BACKEND` 非 `sqlite`）直接 `501 {code:"persistence_unavailable"}`；否则直写 SQLAlchemy `SessionRow`/`MessageRow`。`append_message` 额外把 `session_row.updated_at` 顶到当前时间，驱动列表排序。

前端侧：`beginTurn()`/`sendMessage()` 里，用户消息一发出就 `void persistMessage(sessionId, {role:"user", content})`；助手消息在 `sealAssistant("complete")` 时 `void persistMessage(sessionId, {role:"assistant", content, citations, requestId})`——都不 `await`，不阻塞 UI。`hydrateMessages(targetSessionId)` 只在"本地该会话消息数组为空"时才去拉服务端历史，**绝不覆盖正在进行中的本地状态**。

#### 数据结构与关键关联 ID
| ID | 生成点 | 备注 |
|---|---|---|
| `session_id` | **前端是权威**：`sessions.py CreateSessionRequest.session_id or uuid.uuid4().hex` | 前端生成后传给服务端，服务端接受客户端 ID，不强制自己生成 |
| `message_id` | `sessions.py uuid.uuid4().hex`（服务端生成，追加消息时） | `chat_messages.message_id`(PK) |

`MessageRow.request_id` 挂了 `/api/chat` 返回的 `request_id`，是"这条消息对应哪次真实请求"的追溯键（可据此去查 `/api/observability/queries/{request_id}`）。

#### 数据读写位置
`chat_sessions`/`chat_messages` 表（仅 sqlite 后端持久）；memory 后端下**完全没有服务端持久化**，前端本地 Pinia store（内存）是唯一状态，刷新页面即丢（`default`/`dialogue-default` 两个硬编码默认会话即使在 sqlite 后端下也从未被显式 `POST` 过，同样刷新丢失——这是刻意的范围边界，非缺陷）。

#### 状态变化
无状态机；会话/消息是简单的 CRUD 记录，`updated_at` 随最后一条消息滚动。

#### 同步、异步、SSE、启动补偿边界
**双写but不同步**：本地状态同步、即时；服务端镜像异步、尽力而为、静默失败。没有"重试队列"——一次镜像失败了就永久丢失这条消息的服务端持久化（下次刷新页面从服务端 `hydrate` 回来的历史里就没有它），**这与链路 6 的 Outbox（失败重试、绝不丢）形成刻意的对比**：会话镜像被判定为"不是 must-not-lose 类"。

#### 权限、脱敏与安全边界
仅 `require_flag("chat_api")`，无 API Key、无用户体系（部署级全局会话，非多租户）——任何能打这个 flag 的调用方都能读写任意 `session_id` 的消息。

#### 异常与降级路径
`PERSISTENCE_BACKEND=memory`（默认）→ 全部路由 `501`，前端 `hydrateMessages`/`persistMessage` 的 `catch` 静默吞掉，用户完全无感知（只是刷新后历史消失）。

#### 如何手工复现
```
curl -X POST http://127.0.0.1:5100/api/sessions -d '{"session_type":"qa","title":"t1"}'
curl -X POST http://127.0.0.1:5100/api/sessions/{id}/messages -d '{"role":"user","content":"hi"}'
curl http://127.0.0.1:5100/api/sessions/{id}/messages
```

#### 如何观察这条链路
直接 `GET /api/sessions/{id}/messages`；或杀进程重启后对比同一 `session_id` 的历史是否还在（仅 sqlite 后端）。

#### 对应测试与验证证据
- 〔Gate〕`test_gate_p1.py::test_p1_2_sessions_roundtrip`（真实建会话+发消息+读历史）、`test_sessions_contract_locked`（501/200 契约钉住）。
- 〔手工实测，P1 报告〕真实 uvicorn 建会话→发 2 条消息→读回 4 条（含 2 条既有 smoke 消息）→**进程 kill+重启同一 db 文件**→历史逐字不变，`updated_at` 正确反映最后一条消息时间。

#### 关键代码定位
`api/sessions.py:1-189`、`stores/sessions.ts:52-175`、`stores/chat.ts:91-105,220-289`。

#### 我作为项目负责人必须能回答的问题
1. 服务端会话数据是权威吗？——**不是**，前端本地状态才是权威，服务端只是尽力镜像，明确写在模块 docstring 里，是设计决策不是技术债。
2. 换个部署环境（默认 memory 后端）历史会不会全丢？——**会**，且没有任何报错提示用户，只是"看起来"刷新后历史没了。

#### 待独立确认项
当前运行进程实际 `PERSISTENCE_BACKEND` 取值。

---

## 链路 6：Audit / Evidence / Span → Outbox → drain → audit.jsonl → 管理端读取

#### 功能目标
区分"绝不能丢"（DB 审计）和"尽力而为、丢了也不影响主流程"（Evidence/Span/QueryLog）两类可观测性数据，前者经 Outbox 写前落库，后者 fire-and-forget。

#### 用户如何触发
任何命中 `db`/`hybrid` 路由的 chat 请求（产生 Audit）；任何命中 `doc`/`hybrid` 且有证据的请求（产生 Evidence）；任何 chat 请求（产生 Span + QueryLog）。管理员在控制台读取。

#### 前端入口与最终页面展示
`TracesPage.vue`（`/admin/traces`，`getTraceQueries`/`getQueryDetail`）、`BadCasesPage.vue`（间接关联）。Evidence/Span 目前**没有确认的前端消费页面**（Part 1 已标注待独立确认）。

#### API 与输入数据
写入侧无直接 HTTP 入口（都由 chat/db 管道内部触发）；读取侧：`GET /api/observability/{queries,audit,evidence/{id},spans/{id}}`，均 `require_flag("observability")`，`queries`/`evidence` 额外经 `resolve_role` 做 core/restricted 分流。

#### 主调用链
**Audit（must-not-lose 类）**：`DbService._record_audit()`〔`application/db_service.py:154`〕——先补 `record.release_id`，若 `self._outbox is not None`：`outbox.enqueue("audit", payload)`〔`SqliteOutboxStore.enqueue`，**commit 后才返回**，这是唯一的可靠性保证〕，再 best-effort `drain(outbox, sink, batch=10)`；若无 outbox（memory 后端），直接 `sink.record_audit()`，失败被 `except Exception: return None` **静默吞掉、无重试、永久丢失**。`api/admin.py vector_clear` 的审计走同一套路径。

`outbox_worker.drain(outbox, sink, batch)`〔`application/outbox_worker.py:17`〕：逐行 `outbox.pending(limit=batch)`（oldest-first）→ 按 `kind` 分发（`audit`/`release_op` → `sink.record_audit(AuditRecord.model_validate(payload))`；`trace_export` → 抛 `KeyError`，P11 未接线，故意响亮失败）→ 成功 `mark_delivered`，失败 `mark_failed(row_id, str(exc))`（**行不删，下次 drain 重试**）。

**触发点**：① 每次 `enqueue` 后同步 best-effort drain（`batch=10`）；② `Container.__init__` 启动时 `drain(self.outbox, self.observability_sink, batch=100)`——**这是唯一的"启动补偿"**，清偿上次崩溃/宕机遗留的未投递行。

**Evidence（非 must-not-lose）**：`chat_service` 在 `citations` 事件之后、`done` 之前，`_save_evidence_after_done()` fire-and-forget 调 `evidence_store.save()`〔`infrastructure/observability/evidence_store.py:47`〕——只在 `query_log.citation_items` 非空且 `source_type` 命中 `{chunk, table_fact}` 时才存，`content_hash`=证据预览文本按序拼接的 sha256，`result_hash`=最终答案文本的 sha256（"证据变了答案是否跟着变"的事后 join 键）。失败被 try/except 吞掉，不影响响应。

**Span（非 must-not-lose）**：`_finish_span()` 在 `chat.context`/`chat.route`/`chat.retrieval` or `db.query`/`chat.answer` 四个阶段边界记录，`attributes` 只含脱敏聚合值（计数/布尔/路由码，从不含查询原文），`trace_id == request_id`。同样 try/except 兜底，从不影响主响应。

#### 数据结构与关键关联 ID
`request_id` 是本链路四类记录（QueryLog/Audit/Evidence/Span）的共同 join 键；`release_id`（见链路 8）同时盖在四类记录上。`OutboxRow{id, kind, payload_json, delivered_at, attempts, last_error}`——`delivered_at is None` 即为待投递。

#### 数据读写位置
`observability_outbox` 表（sqlite 后端，唯一持久化 must-not-lose 队列）；`evidence_packs` 表（sqlite）；`audit.jsonl`/`queries.jsonl`/`spans.jsonl`（`JsonlSink`，仅 `FF_V2_OBSERVABILITY=true` 时非 `NullSink`）。

#### 状态变化
Outbox 行：`(未投递) → delivered_at=时间戳`（终态，成功）或永久停留在未投递+`attempts`递增+`last_error`更新（失败重试，无最大重试次数、无死信）。

#### 同步、异步、SSE、启动补偿边界
全程单进程同步/best-effort，**没有独立 worker 进程或消息队列**。写前落库（write-before-return）保证的是"进程崩溃不丢数据"，不是"最终一定送达"——若 sink 持续写失败（如目录权限问题），行会无限期停留在 outbox 里被反复重试，**永不被清理**（`prune_observability.py` 明确排除未投递行）。

#### 权限、脱敏与安全边界
`resolve_role` 决定 `queries`/`evidence` 的 `answer_preview`/`standalone_query`/`preview_text` 是否读作 `[restricted]`（无有效 API Key 时）；Span 的 `attributes` 因为"只含聚合值"这一构造性约束，**天然是 core 级、从不需要脱敏**；`audit.jsonl` 里 `slot_keys` 永远只是键名（如 `["order_no"]`），从不含值——本会话内在 P4/P7 报告的手工实测里都有针对性验证。

#### 异常与降级路径
JSONL 写失败（如目录权限被拒，P7 报告真实测过）：有 outbox → 行标记 `failed`+`attempts++`，下次 drain 重试，**用户请求本身不受影响、不报错**；无 outbox（memory 后端）→ **静默丢失，无感知、无补救**，这是本链路最大的可靠性缺口，值得作为运行环境选型的关键依据。

#### 如何手工复现
（需要 sqlite 后端）触发一次 db 路由请求 → `GET /api/observability/audit` 应能看到记录；模拟 sink 写失败（如把日志目录设为只读）→ 再触发一次 → 查 Outbox 表应能看到 `delivered_at=null` 的行；恢复权限 → 再触发任意一次请求（会顺带 drain）→ 该行 `delivered_at` 被回填。

#### 如何观察这条链路
`GET /api/observability/audit`、`.../evidence/{request_id}`、`.../spans/{request_id}`；sqlite 里直接查 `observability_outbox` 表看 `delivered_at is null` 的积压行数。

#### 对应测试与验证证据
- 〔Gate〕`test_gate_p7.py::test_p7_1_outbox_write_before_return_and_drain`、`::test_p7_2_evidence_saved_and_served`、`::test_p7_3_core_restricted_split_and_retention`、`::test_p7_4_spans_recorded_at_stage_boundaries`、`::test_dbservice_without_outbox_unchanged`。
- 〔Gate〕`test_gate_p9.py::test_p9_4_denied_audit_visible_before_return`（拒绝路径也保证写前落库）。
- 〔单测〕`test_observability.py::test_obs01_query_log_is_written_after_done_without_sse_contract_change`、`::test_obs02_db_audit_records_slot_keys_without_raw_pii`。
- 〔手工实测，P7 报告〕**真实用 `icacls` 拒绝日志目录写权限**，发送 DB 请求 → outbox 显示 `attempts:1, delivered_at:null, last_error:"Permission denied..."`；恢复权限后再发一次请求 → 两行全部 `delivered_at` 非空；随后核对 `audit.jsonl` 两行内容与 `spans` API 返回的 4 个 span（`chat.context/chat.route/db.query/chat.answer`）`trace_id` 一致。

#### 关键代码定位
`application/db_service.py:154-169`、`application/outbox_worker.py:17-46`、`infrastructure/observability/outbox.py:24-86`、`infrastructure/observability/evidence_store.py:43-91`、`domain/observability/span.py`、`application/container.py:165-166`（启动补偿调用点）。

#### 我作为项目负责人必须能回答的问题
1. 审计记录真的"绝不丢"吗？——**只在 `PERSISTENCE_BACKEND=sqlite` 且配置了 outbox 时成立**；memory 后端下审计写失败是静默永久丢失。
2. Evidence/Span 丢了要紧吗？——按设计不要紧，它们是"锦上添花"的可观测性数据，从不阻塞、从不重试。
3. Outbox 积压会不会把库撑爆？——理论上会，因为未投递行永不清理；需要人工介入修好 sink 才能让积压消化，`prune_observability.py` 不会帮你清未投递的。

#### 待独立确认项
生产环境下 Outbox 积压的监控/告警机制是否存在（本次未发现相关代码，倾向于判断"不存在"，但未做穷尽式确认）。

---

## 链路 7：Index rebuild → 新 collection → ready → activate → rollback

#### 功能目标
在不打断线上检索的前提下，用新的分块/embedding 结果重建一个 KB 的索引，验证通过后再显式切换，旧版本保留作为可回退资产。

#### 用户如何触发
**当前没有任何 HTTP 路由触发这条链路**——`IndexRebuildService`〔代码，全仓库搜索确认零调用方，只有它自己的模块和 `test_gate_p8.py` 引用它〕是一个**已实现但从未被任何 API/前端/定时任务接线的服务**。唯一的触发方式是直接 Python 调用（P8 报告的手工验证脚本）。

#### 前端入口与最终页面展示
**无**。`nav.ts` 里 `/admin/indexes` 落在 `PlaceholderPage.vue`（占位页，无真实内容）。

#### API 与输入数据
**无对外 API**。

#### 主调用链
`IndexRebuildService.rebuild(kb_id, embedding_fingerprint="")`〔`application/index_rebuild_service.py:31`〕：
1. `old_collection = registry.active_collection(kb_id)`。
2. `version = registry.create_version(kb_id, ...)`〔`domain/knowledge_base/index_registry.py:31`，新版本号=该 KB 现有 max+1，status=`building`，collection 名 `kb_{kb_id}_v{n}`〕。
3. 对该 KB 每个 `enabled` 的原始文件，重新走一遍 `IngestionService.ingest(job, path, collection=new_collection, on_stage=...)`（复用链路 1 的入库逻辑，只是目标 collection 换成新的）。
4. 采样几条新入库的 chunk 文本，分别在**旧**、**新** collection 上各查一次，记录 `old_hits`/`new_hits` 对比。
5. `registry.mark_ready(index_id, chunk_count=, validation=report)`〔`index_registry.py:54`，只能从 `building`→`ready`〕。
6. **激活是显式的独立调用**：`registry.activate(index_id)`〔`index_registry.py:69`，只能从 `ready`→`active`，同时把该 KB 之前的 `active` 行改成 `retired`〕。

#### 数据结构与关键关联 ID
`index_version_id`（即 `index_id`）= `{kb_id}-v{n}`，`IndexVersionRow{index_id(PK), kb_id, version, collection, status, chunk_count, validation_json, created_at, activated_at}`。`Container.collection_for_kb(kb_id)` 是检索/入库两侧统一读取"这个 KB 现在该用哪个 collection"的唯一入口。

#### 数据读写位置
`index_versions` 表（仅 sqlite 后端；memory 后端下 `container.index_registry is None`，`collection_for_kb` 恒返回 `kb_default`，重建/版本化功能**完全不存在**）；新 collection 的向量数据落 `vector_records` 表（新 collection 名，旧 collection 数据原样保留、不删）。

#### 状态变化
`building → ready → active`，或 `active → retired`（有新版本被 activate 时旧版本被动转移）。**没有反向状态迁移**：`activate()` 的前置条件硬编码为 `row.status != "ready"` 时报错——**一个已经 `retired` 的版本无法被重新 `activate`**。

#### 同步、异步、SSE、启动补偿边界
`rebuild()` 是一次同步的、可能耗时较长的调用（要重新入库该 KB 全部启用文件），当前**没有任何异步化/进度上报**（区别于链路 1 上传的 `on_stage` 异步进度，虽然内部复用了同一个 callback 参数，但没有对外的轮询端点）；无启动补偿（原本就没有 HTTP 触发路径，也就无所谓"请求中断"）。

#### 权限、脱敏与安全边界
无 API 暴露，谈不上权限边界；`validation_json` 里只含计数与采样查询文本片段，不含完整 chunk 正文。

#### 异常与降级路径
若某个文件的原始路径找不到（`file_store.path_for_file` 返回 `None`）→ 静默跳过该文件，不计入 `per_file_chunk_counts`，**不会让整个 rebuild 失败**；`mark_ready`/`activate` 对状态不对的版本会抛 `KeyError`/`ValueError`——这些是内部契约异常，不是面向用户的降级路径。

#### 如何手工复现
无 curl 方式。需要写一段 Python 脚本直接实例化 `Container()`、拿到 `container.index_registry`/`container.ingestion_service`/`container.vector_store`/`container.jobs`/`container.file_store` 构造一个 `IndexRebuildService` 并调用 `.rebuild(kb_id)`——P8 报告里的手工验证脚本就是这么做的。

#### 如何观察这条链路
没有专门的读 API；只能直接查 sqlite `index_versions` 表，或用 `IndexVersionRegistry.list(kb_id)`/`.active_version(kb_id)` 在 Python 里读。`GET /api/admin/releases` 的 manifest `index_map` 字段会显示每个 KB 当前 active 的 `index_version_id`（或 `"legacy"`），是唯一间接可见的"当前激活版本"信号。

#### 对应测试与验证证据
- 〔Gate〕`test_gate_p8.py::test_collection_naming_law_locked`、`::test_p8_0_per_kb_collection_routing`、`::test_p8_1_version_lifecycle_exactly_one_active`、`::test_p8_2_rebuild_job_and_validation_report`、`::test_p8_3_manifest_carries_real_index_versions`。
- 〔手工实测，P8 报告〕真实脚本：建 KB→存原始文件→入库+检索命中 1→**rebuild 出 v2**→（激活前）`v2_hits_before_activate:1`（新 collection 已能查到，说明数据已就绪，只是还未成为"当前生效"版本）→**activate v2**→再查一次 vector store 走 resolver 命中的是 v2→确认 v1 collection 依然存在且计数不变（`old_collection_count_after_rebuild:1`）。

#### 关键代码定位
`application/index_rebuild_service.py:15-104`、`domain/knowledge_base/index_registry.py:27-128`、`application/container.py:178-181`（`collection_for_kb`）。

#### 我作为项目负责人必须能回答的问题
1. 现在能不能从控制台点一下"重建索引"？——**不能**，没有任何 UI/API 入口，只能写脚本调用。
2. 重建会不会影响正在跑的线上检索？——不会，新 collection 独立存在，旧 collection 在 activate 之前一直是生效的。
3. 我能不能把已经 `retired` 的旧版本重新切回去（"回滚"）？——**代码层面不支持**：`activate()` 只接受 `status=="ready"` 的版本，`retired` 状态没有回到 `ready` 的路径。旧 collection 的**数据**还在（没删），但没有一个函数调用能让它重新变回 `active`——如果真的需要回滚，现在只能手写代码直接操作 `IndexVersionRow` 或再跑一次指向旧 collection 的 `create_version`/`mark_ready`/`activate`，绕过现有 API 语义。这是本次审查发现的一个**真实功能缺口**，与 Part 1 文档"旧版本 collection 不删（回滚资产）"的表述容易被误读为"支持回滚"——准确说法应是"保留了回滚所需的数据，但没有实现回滚所需的状态迁移"。

#### 待独立确认项
是否存在计划外的回滚脚本（本次全仓库搜索未发现，但不排除运维手册/外部脚本里有约定流程）。

---

## 链路 8：Release / release_id / evaluation / Bad Case 的关联

#### 功能目标
让每一条线上记录都能追溯"当时跑的是哪个配置快照"，让离线实验在不碰线上数据的前提下评估路由/检索表现，让人工标注的 Bad Case 在进入训练集前先过一道"绝不能和冻结评测集重叠"的隔离检查。

#### 用户如何触发
Release：运维手动跑 `scripts/release/snapshot.py`。Evaluation：`ModelExperimentsPage.vue` 点"运行实验"。Bad Case：`BadCasesPage.vue` 点"提升为训练数据"/"拒绝"。

#### 前端入口与最终页面展示
`ModelExperimentsPage.vue`（`/admin/model-experiments`）→ `runModelExperiment()`；`BadCasesPage.vue`（`/admin/bad-cases`）→ `promoteBadCase()`/`rejectBadCase()`；Release 本身**没有确认的前端管理页面**（`GET /api/admin/releases` 存在，Part 1 标注前端消费点待独立确认）。

#### API 与输入数据
`POST /api/admin/model-experiments/run`〔`ModelExperimentRunRequest{datasetId, indexId, baselineId, routerMode, topK, reranker, generatorModel}`〕；`POST /api/observability/badcases/{id}/promote`/`reject`；Release **无写 API**，只能跑脚本。

#### 主调用链
**Release**：`scripts/release/snapshot.py`（唯一写入方）→ 对 `AppConfig`（排除 `databases` 块）、Query Catalog、`{kb_id: active_index_version_id}`（`index_map`，无 active 版本记为 `"legacy"`）各算一个 hash → `compute_manifest_hash()`〔`application/release_service.py:38`，覆盖 `config_hash/catalog_hash/index_map/git_commit/prompt_version/model` 六个字段，`active`/`notes` 故意排除在外〕→ 写文件、把其它 manifest 的 `active` 翻成 `false`。`Container.__init__` 启动时 `current_release_id()`〔`release_service.py:72`〕读一次、钉住 `self.release_id`，之后整个进程生命周期内所有 QueryLog/Audit/Evidence/Span 都盖上这同一个值——**运行中的进程不会感知到之后新生成的 snapshot，必须重启才能采用**（刻意的不可变发布语义，不是 bug）。

**Evaluation**：`ExperimentService.run(req)`〔`application/experiment_service.py:153`〕——**关键事实**：`req.router_mode/top_k/reranker` 三个字段**只用来拼展示用的名字/summary 字符串**，实际跑实验用的是**全新默认 `Container()`**（`observability_sink` 强制 `NullSink()`），**从未把这三个参数真正传进检索链路**——选 top_k=30 和 top_k=5 结果完全一样。`recall5/recall10/mrr/ndcg` **硬编码 `0.0`**，P3 报告里明确记录：冻结数据集 `regression_cases_v2.jsonl` 只有行为断言，没有"哪些 chunk/fact 才是这题的正确答案"这种相关性标注，作者判断"编造数字比留空更糟"，2026-07-03 已与用户确认过这个取舍。`route_acc`/`p95`/`citation`/`unsupported` 是真实计算的。

**Bad Case ↔ Evaluation 的真实关联点**：`promote_badcase()` 调 `container.badcase_store.promote(case_id, frozen_eval_texts=_load_frozen_eval_inputs())`〔`api/observability.py:163`〕——`_load_frozen_eval_inputs()` 读的正是 `ExperimentService` 用的**同一份** `regression_cases_v2.jsonl`；`assert_isolated()`〔`domain/observability/badcase.py:101`〕先做归一化精确匹配，再做字符/CJK 字级 Jaccard 相似度，**≥0.8 直接 `IsolationBlocked`**——这就是"离线飞轮训练数据绝不能和冻结评测集重叠"的硬约束，两个子系统通过同一份冻结文件耦合。

#### 数据结构与关键关联 ID
| ID | 生成点 | 去向 |
|---|---|---|
| `release_id` | `scripts/release/snapshot.py` 生成 `rel-<UTC时间戳>`；**不在任何请求路径生成** | `Container.release_id`（启动钉住）→ 盖章到每条 QueryLog/Audit/Evidence/Span |

无 snapshot 时全为 `null`（本会话未验证是否已有真实 snapshot 存在，见待独立确认）。`ExperimentRunRow.run_id`（`exp-<uuid8>`）、`BadCaseRow.case_id`（`uuid4`）与 `release_id` 之间**没有直接外键**——离线实验/Bad Case 记录本身不盖 `release_id`（只有线上 QueryLog/Audit/Evidence/Span 才盖）。

#### 数据读写位置
Release manifest → `data/releases/*.json` 文件（非数据库表）；`experiment_runs` 表（sqlite）/`InMemoryExperimentStore`；`bad_cases` 表/`BadCaseStore`。

#### 状态变化
Release：每次快照恰有一个 `active=true`。BadCase：`pending → promoted` 或 `pending → rejected`，两者互斥且终态（`BadCaseNotPending` 异常防止二次迁移）。

#### 同步、异步、SSE、启动补偿边界
Release 快照是离线 CLI 脚本，与运行中的服务完全解耦；`ExperimentService.run()` 是同步 HTTP 调用内跑完 41 条冻结用例（P3 报告实测 0.36s，含 HTTP 往返），无异步/进度上报。Promote/Reject 是同步 HTTP 调用。

#### 权限、脱敏与安全边界
`config_hash` 排除 `databases` 块——不是因为 hash 会泄露密码（hash 单向不可逆），而是**排除给字典攻击留任何念想**的空间；`ExperimentService.run()` 用 `NullSink()` 是铁律级约束（iron law #5），确保离线实验**永远不会**污染线上 QueryLog/Audit。

#### 异常与降级路径
无 snapshot 时 `release_id=None`，所有记录优雅降级、不报错；`manifest_hash` 校验失败的 manifest 文件在 `list_releases()` 里被**静默丢弃**（不会出现在列表里，也不会报错——手改过的 manifest 文件不会被误用，但也不会被提示"有个坏文件"）；Bad Case 命中隔离阈值 → `IsolationBlocked` → `409 {code:"isolation_overlap", score}`，前端应展示具体分数而非笼统失败。

#### 如何手工复现
```
python scripts/release/snapshot.py --out-dir data/releases --notes "manual"
curl http://127.0.0.1:5100/api/admin/releases
curl -X POST http://127.0.0.1:5100/api/admin/model-experiments/run \
  -d '{"datasetId":"frozen-v2-behavior","indexId":"none","baselineId":"baseline-v2-current","routerMode":"two-stage","topK":12,"reranker":"bge-reranker","generatorModel":"glm-main"}'
```

#### 如何观察这条链路
`GET /api/admin/releases`（hash 校验后的列表）；`GET /api/admin/model-experiments`（历史实验 + 按天趋势）；`GET /api/admin/retrieval-analysis`（漏斗/聚类/KPI，`recall/mrr/ndcg` 显示为 `"—"` 而非 `0`，故意区分"未定义"和"零"）。

#### 对应测试与验证证据
- 〔Gate〕`test_gate_p6.py` 全 5 条（manifest 字段+hash 覆盖、chat/db 两侧 release_id 盖章、无 release 环境优雅降级、Container 启动钉住）。
- 〔Gate〕`test_gate_p3.py::test_p3_1_experiment_run_is_offline`（用 monkeypatch 让注入 container 的检索/DB 服务抛异常，断言实验仍成功——证明它真的用的是自己的新 Container，不是被注入的那个）。
- 〔单测〕`test_observability.py::test_obs03_badcase_promote_blocks_overlap_and_api_lists_records`、`::test_badcase_store_blocks_exact_or_high_jaccard_overlap`。
- 〔手工实测，P3/P6 报告〕真实 41 条冻结用例跑出 `route_acc=0.625`（因为离线 Container 故意零 KB/零 DB 数据，这是预期行为不是 bug）；真实 db 路由请求的 QueryLog 与 Audit 记录携带**同一个** `release_id`，证明"可复现性主轴"的跨记录 join 真实成立。

#### 关键代码定位
`scripts/release/snapshot.py`、`application/release_service.py:38-77`、`application/experiment_service.py:153-232`、`domain/observability/badcase.py:53-98,101-118`、`application/container.py:132-137`。

#### 我作为项目负责人必须能回答的问题
1. 实验页面里选不同的 top_k/reranker 会得到不同结果吗？——**不会**，这三个参数目前只用于展示标签，从未真正影响检索。这是本次审查的重要发现，直接对应此前"动态 top_k / 可切换重排"讨论里确认过的现状。
2. Recall/MRR/nDCG 上显示的数字能信吗？——**不能**，恒为 0.0（或 UI 上显示 `"—"`），因为没有相关性标注数据集，作者刻意选择不编造。
3. Bad Case 提升为训练数据时怎么防止"抄了原题"？——`assert_isolated` 精确匹配 + 字级 Jaccard ≥0.8 双重拦截，命中就 409。

#### 待独立确认项
当前部署下 `data/releases/` 是否已存在真实 snapshot（本次未在真实运行环境里确认，只确认了代码/脚本行为与历次报告的手工记录）；`ModelExperimentRunRequest` 里 `topK`/`reranker` 字段未来是否有计划真正接入（参见此前"动态 top_k 平台"讨论给出的分阶段建议）。

---

## 链路 9：常见异常与降级路径（横切汇总）

#### 功能目标
汇总前 8 条链路里散落的"这一步万一失败了会怎样"，给出一张可以直接查的降级行为表，而不必去 8 处分别翻找。

#### 用户如何触发
任意正常使用路径下的边界情况（未配置模型、库连不上、文件损坏等）。

#### 前端入口与最终页面展示
各链路原有页面；降级通常表现为"内容更少/更慢"而非"页面报错"。

#### API 与输入数据
不适用（横切视角）。

#### 主调用链
汇总表：

| 组件 | 失败场景 | 降级行为 | 用户可见吗 |
|---|---|---|---|
| Embedding provider | `APP_ENV=test` / 无 key | `build_embedding_provider` 返回 `None` → 词面重叠检索 | 检索质量下降，无报错 |
| LLM 生成器 | 无 key / `APP_ENV=test` | `generator=None` → 固定降级文案 | 明确提示"模型未配置" |
| LLM 生成器 | `generate()` 抛异常 | catch 后返回"暂时不可用"固定文案 | 明确提示 |
| LLM 生成器 | 调用成功但返回空字符串〔本会话实测观察〕 | 无异常、`_stream_text("")` 零 chunk → 前端兜底"已完成，但没有生成可展示内容" | **容易被误判为 bug**，无日志线索指向"模型返回了空" |
| DB 查询 | 无匹配槽位 | `warnings=["no_db_slots"]`，仍写审计 `denied` | 明确拒答文案 |
| DB 查询 | 角色越权 | `QueryPolicyError` → `access_denied`，仍写审计 | 明确拒答文案 |
| DB 查询 | SQL 执行异常 | `warnings=[exc.code]`，审计 `outcome=error` | 明确拒答文案 |
| Audit 写入 | JSONL 写失败 + 有 Outbox | 行标记 failed，下次 drain 重试，永不丢 | 无感知（成功兜底） |
| Audit 写入 | JSONL 写失败 + **无 Outbox（memory 后端）** | **静默永久丢失** | **无感知，无补救**——本次审查认定的最大隐性风险点 |
| Evidence/Span 写入 | 任意异常 | try/except 吞掉，不影响响应 | 无感知（按设计） |
| chat pipeline | 未预期异常 | 外层 `try/except Exception` → `ErrorEvent`，`refused=True` | 前端 `SseParser` 强制"error 后不得再有 answer_delta"，UI 展示错误态 |
| 上传/入库 | 解析异常 | `job.fail(str(exc))` | 文件行显示 `failed` + 错误原因 |
| 上传/入库 | 进程崩溃于 BackgroundTask 中途 | **无恢复机制**，job 永久卡在中间状态 | 前端轮询超时（约 3 分钟）后放弃，无明确提示"已卡死" |
| 会话/消息镜像 | 服务端 501（memory 后端）或网络失败 | 前端 `catch(() => {})` 静默吞掉 | 无感知，仅体现为"刷新后历史消失" |
| Index rebuild | 引用的原始文件路径缺失 | 静默跳过该文件，不计入统计 | 无（本身也无前端） |
| Release | manifest hash 校验不过 | 该文件在列表里静默消失 | 无提示"有损坏文件" |
| Bad Case 提升 | 与冻结评测集重叠 | `IsolationBlocked` → `409` | 明确报错 + 相似度分数 |

#### 数据结构与关键关联 ID
不适用（横切视角，各 ID 定义见对应链路）。

#### 数据读写位置
同上表，散布于各链路对应位置。

#### 状态变化
不适用。

#### 同步、异步、SSE、启动补偿边界
**唯一有启动补偿的是 Outbox**（`Container.__init__` 的 `drain(batch=100)`）；上传入库、Index rebuild 均无任何启动补偿——这是本次横切汇总里最值得记住的一条不对称。

#### 权限、脱敏与安全边界
所有降级路径都不会意外提升权限或泄露脱敏信息——降级只发生在"要不要继续做这件事"层面，脱敏规则（`resolve_role`/`sensitive_fields`/`role_fields`）在降级路径上依然生效，未发现绕过案例。

#### 异常与降级路径
（本节即异常与降级路径的汇总本身，见上表。）

#### 如何手工复现
针对性复现方式已在各自链路的对应小节给出；本汇总的价值在于横向对比，建议按"用户可见吗"一列排序，优先手工复现打勾"无感知"的几行——那些才是容易被现场问题掩盖的坑。

#### 如何观察这条链路
无单独观测入口；建议按上表逐行去对应链路小节里指定的 API 观察点核对。

#### 对应测试与验证证据
每行降级行为的具体测试证据见其所属链路小节；本节不重复罗列，只做汇总索引。

#### 关键代码定位
汇总性质，具体定位见各自链路小节。

#### 我作为项目负责人必须能回答的问题
1. 系统里哪些失败是"用户会看到明确报错"，哪些是"系统悄悄吞掉、用户只会隐约觉得不对"？——见上表最后一列，**memory 后端下的审计丢失**和**GLM 返回空内容**是两个最隐蔽的类别，建议列为下一步观测优先级。
2. 如果我现在要选型"用 memory 还是 sqlite 后端上线"，这张表告诉我什么？——memory 后端在拿到"更快启动"的同时，付出的代价是会话历史、审计、索引版本化**全部不持久**且**审计失败零补救**；这不是性能权衡，是能力权衡。

#### 待独立确认项
是否存在本次代码走查未覆盖到的其他降级路径（尤其 OCR、mapping review 审核队列的异常分支，本次未深入）。
