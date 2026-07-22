# 系统运行机制操作手册（enterprise-rag-v2）

> 目的:让你**彻底掌握这个系统的真实运行逻辑**,而不是被 AI 推着走。本文档**只描述当前代码实际在做什么**
> (当前机制更新至 2026-07-21),不是计划、不是愿景。每一步都给出**真实文件::函数**,你可以照着点开看。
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
 提问 → 可信 QueryEnvelope → 单次上下文包 → Goal/授权 → RoutePlan
                                                └→ 兼容适配器 → doc/db/hybrid/chat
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
| 6 | **选解析器** | `domain/ingestion/parsers/router.py::ParserRouter.select` | 按 content_type/扩展名选;`.xlsx→XlsxParser`、`.docx→DocxParserReal`、`.pdf→PdfTextParser/AdvancedPdfParser`、`.txt/.md→TextParser`。`OCR_PROVIDER=rapidocr` 且安装 `.[ocr]` 时才装配 Advanced 路径 |
| 7 | 解析 → `ParsedDocument` | 各 parser 的 `parse()` | 统一契约:`blocks`(正文)+`tables`(`raw_matrix`+`merged_ranges`)。PDF 先按字体 glyph ID 修复可确定的 ToUnicode 错映射并做 NFKC 规范化；仍含大量无映射字形的页面才以 300 DPI 局部 OCR 替换。无可靠文本且 OCR 未启用/失败→`needs_ocr` |
| 8 | **表格预处理**(每张表) | `domain/table_facts/preprocess.py::preprocess_table` | XLSX 合并范围或 PyMuPDF 物理单元格范围向下填充(型号/共享指标跨行继承)、标题/表头识别。**关键顺序:在切块之前**,否则真实表 rows 为空、表格知识丢失 |
| 9 | 切块 + **表格转文本** | `domain/retrieval/chunker.py::chunk_document` + `domain/retrieval/table_text_renderer.py` | 正文→prose chunk;每张表→行级 `table_text` chunk(**无论 TableFact 成败都产**,保证表格可检索) |
| 10 | **质量闸** | `domain/retrieval/quality.py::filter_low_quality` | 丢太短/重复 chunk(只过 vector chunk,**不碰 table-fact**)。**不变量**:无任何可检索文本→`failed: NO_TEXT_EVIDENCE`,绝不静默空 ready |
| 11a | 写向量库 | `infrastructure/vector/memory_store.py::InMemoryVectorStore.upsert` | 幂等重建(先 delete_by_file)。无 active version 的 legacy KB 直接写查询集合，避免 ready 但不可检索；已有 version 的 KB 写 staging，等待受治理 rebuild/activate |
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

### 2.3 QR-04 安全 Trace lineage（当前已接入）

- `domain/observability/lineage.py::TraceLineageRecorder` 在同一 `request_id/trace_id`
  下写父子链；业务兼容适配器和知识问答共用 SSE 的 request ID，不另建追踪链。
- 只记录真正执行过的阶段。`query.envelope.created`、`scope.authorized` 等尚未接入的
  后续阶段不会提前伪造成成功 Span。
- 普通 Trace 的业务属性只能来自 `LineageProjection`：`schema/version/hash/ref/count/
  reason/status/duration`。模型禁止额外字段，自由文本、历史、SQL、凭据和客户原始行
  无法进入该投影；`SpanRecord` 还有第二层绕过校验。
- `FF_V2_TRACE_LINEAGE=true` 且 `FF_V2_OBSERVABILITY=true` 时生效。关闭 lineage
  开关后，原有 `chat.memory/chat.context/chat.route/chat.answer` Span、日志和 SSE 保持不变。
- 当前接入的是 Query Routing 到旧执行适配器的真实阶段。外部 Trace Export 仍属于
  P11，不能借 lineage 开关保存或导出原始载荷。

### 2.4 QR-05 受限 Replay Store（当前已接入）

- `FF_V2_RESTRICTED_REPLAY=true` 时，Query Routing 在顶层记忆选择和 route 完成后、
  任何检索/SQL/经营分析工具执行前调用 `ReplayCaptureService`。写入来源只接受
  effective query、顶层 selector 已选历史、route/context/release 引用；合同没有客户
  数据行、SQL、连接信息或任意 metadata 字段。
- `ReplayProjector` 必须先按可信 actor 的字段策略投影，再把投影交给
  `SqliteReplayStore`。存储使用 AES-256-GCM、随机 nonce、元数据 AAD 和密文 hash；
  缺钥/错误钥、密文或元数据被改动时均拒绝读写，不存在明文回退。
- 普通 Trace 新增 `replay.snapshot.created`，只记录 `replay:*` 引用、密文 hash、schema
  version、`RESTRICTED_REPLAY_CAPTURED` 受限分类 reason 和保留天数。query/history
  原文只存在加密快照中。
- 读取没有普通用户 HTTP API。可信管理工具必须向 `ReplayAccessService` 提供服务端
  生成的 `restricted_replay.read` 能力和枚举 purpose；成功、拒绝、过期、缺钥、篡改
  都写 `restricted_replay_access_audit`。审计写入失败时不返回已解密载荷。
- 当前身份前提复用 QR-03 的认证 principal；容器要求 SQLite 且服务端记忆身份绑定
  已启用。QR-06 接入 `QueryEnvelope` 后只替换 actor/workspace 的可信来源，不改变
  加密存储、读取能力或审计接口。
- 回滚：将根 `.env` 的 `FF_V2_RESTRICTED_REPLAY=false` 并重启 API。停止新快照写入，
  不删除既有密文/审计，不改变 RAG、业务查询、SSE、日志或 QR-04 Trace 旧阶段。

### 2.5 QR-06 服务端可信 QueryEnvelope（当前已接入）

- `api/chat.py` 在进入现有聊天链之前，先从服务端认证结果取得 actor/role/auth session，
  再通过 actor-owned `SessionMessageService` 校验会话归属并读取当前 revision。客户端不能
  提交 actor、role、trace、runtime version、source binding 或 SQL 等服务端字段。
- `RuntimeSnapshotProvider` 一次冻结 release、configuration、capability registry、standard
  business model、data profile、source binding 六类版本。缺少有效 release、角色能力、来源
  绑定或 data profile 时返回 `runtime_snapshot_unavailable`，不会猜版本继续运行。
- `QueryEnvelopeService` 生成不可变 `QueryEnvelope`；`request_id == trace_id`，根 span、身份、
  会话 revision、版本和 replay policy 都由服务端产生。`requested_resources` 仍只是用户请求
  意图，不会在本阶段变成授权 grant，也不会触发客户数据库访问。
- `LegacyChatIngressAdapter` 只把旧执行链能够表达的字段映射回现有 `ChatRequest`，因此当前
  Router、RAG、引用、回答、日志和 SSE 不变；无法无损表达的多 KB、文档或附件请求明确
  返回 typed 失败，不静默丢字段。
- 普通 Trace 记录 `query.envelope.created` 的安全 hash/ref；完整 Envelope 只有在受限 Replay
  policy 单独允许 `query_envelope` 时才进入 AES-GCM 密文。仅允许读取 query/history 不会
  顺带暴露身份、会话和运行版本。
- `FF_V2_QUERY_ENVELOPE_V1=false` 时完全绕过 builder/provider，恢复原 `ChatRequest` 入口。
  修改开关、生成新 release manifest 后都必须重启 API，因为 Container 会在启动时固定
  active release。

### 2.6 QR-07 Goal Registry 与 RoutePlan 领域校验（已实现）

- `domain/query_routing/goal_registry.py` 严格加载版本化、客户无关的 Goal 语义；当前只注册
  7 个已有真实功能，不预置未来能力。注册内容只有目标域、允许/必需证据类型和阻塞槽位，
  不含工具、SQL、物理表、客户、连接器或模型参数。
- `RoutePlanValidator` 是 Query Routing → Execution 之前的纯领域门：重新验证 DTO、注册表
  版本、Goal 域、证据策略、连续拓扑 ordinal、同 revision 依赖、阻塞槽位和禁止执行字段。
  它不导入 application/infrastructure，不调用 LLM、数据库或执行器。
- 阻塞槽位只接受 `slot:<slot_type>:<reference>` 的受控引用；自然语言或 LLM 候选不能直接
  把槽位标记为已解析。`proceed` 有未解析槽位时 fail closed，`clarify` 必须显式携带缺失项。
- 容器启动时加载 `config/goal_registry.example.yaml` 并构造校验器，但 QR-07 不接聊天主路径，
  不改变现有 RAG、业务查询、记忆、日志、SSE 或客户数据访问。按实施计划，真正运行边界和
  `FF_V2_GOAL_ROUTING_V1` 在 QR-08 才加入；禁止为 QR-07 先放一个空开关。
- `delivery.report_request` 目前归 `business` 域且自己不新增证据要求：现有报表只消费其依赖
  Goal 的已验证业务分析结果。owner 已通过进入 QR-08 确认 QR-07 Gate；后续修改该定义
  或证据/阻塞槽位仍需重新审查。

### 2.7 QR-08 Goal Routing 与请求级授权范围（已实现，等待 owner Gate）

- `GoalRoutingService` 只消费 QR 顶层已经产生的 `ContextPacket` 和可信
  `QueryEnvelope`。它不会再次读取会话记忆；LLM 只生成严格、不可执行的
  `UnderstandingCandidate`，随后由确定性 resolver、Goal Registry 和授权服务收口。
- 订单号、时间、实体和比较基准只以确定性 `slot:*` 引用进入 Goal。query 与模型候选
  冲突时 query/注册表结果优先并写安全 reason code。模型超时、坏 JSON 或低置信时，明确
  订单标识优先；顶层历史回忆可形成历史 Goal；显式 `knowledge` 工作区或已请求知识资源可
  降级为 `knowledge.question_answer`，但仍须通过角色能力和 enabled 来源/KB 绑定授权。除此
  之外一律 clarify，不调用旧 Router 猜测后静默 proceed。
- `RoutingPreferencePolicy` 是 Query Routing 内部可替换策略：当前实现遵守手动工作区和
  显式知识资源选择，同时保留订单、运单等确定性业务标识的逃逸规则；牌号、型号以及普通
  “分析”措辞不能单独覆盖显式知识选择。未来入口传 `workspace_preference=auto` 且不指定
  知识资源时，策略不固定分区，由语义理解继续判断；替换自动策略不改变 RoutePlan、执行
  能力、SSE 或授权合同。详细设计见
  `docs/plans/2026-07-21-selection-aware-query-routing-design.md`。
- `AuthorizedScopeService` 对 Goal 所需能力、角色白名单、enabled 来源、实体绑定、用户
  requested resources 和 row/field policy refs 取交集。Grant 是请求级、带版本/hash/过期
  时间的不可变对象；重试必须引用父 Grant hash，且每一维只能保持或缩小。
- partial 只返回获准范围和安全 limitation code；全拒绝统一为 `SCOPE_NOT_AVAILABLE`，
  不返回隐藏来源/实体是否存在。本地 `application.local.yaml` 使用
  `agent_run_registry.smoke.yaml`：enabled 知识来源只绑定 `kb_default` 与“测试”知识库真实
  ID `pdf`，未自动授权同机 `kb1`；`sales_smoke` enabled，`customer_sales_prod` 仍为
  draft，`entities` 为空，不访问客户生产库。通用 example 不携带本机绑定。
- QR-08 内部 Trace 阶段只写候选 hash、槽位安全投影 hash、Grant hash/ref/count/outcome；
  不写 query、目标描述或候选正文。Replay schema v3 新增独立
  `understanding_candidate` 可见字段，只有显式授权投影才进入 AES-GCM 密文，普通
  query/history 权限不会顺带获得候选。
- `FF_V2_GOAL_ROUTING_V1=false` 时在模型和授权前退出；
  `FF_V2_AUTHORIZED_SCOPE_GRANT=false` 时不签发 Grant。QR-10/11 已把它接入聊天编排，
  但是否影响执行仍由 Shadow/Main 两个独立开关决定，且客户试点前必须经过 owner Gate。

### 2.8 QR-09 PendingRouteState（已实现）

- `RoutePlanService` 遇到阻塞槽位时生成 `clarify`，并由
  `SqlitePendingRouteStore` 保存 actor、session、原 trace、plan revision、缺失条件和
  Grant 引用等安全字段；不保存用户原文、历史、SQL、客户行或明文 resume token。
- 状态默认 10 分钟过期、最多两轮。resume token 只以 SHA-256 hash 比较，跨 actor、跨
  session、篡改、过期、已关闭状态统一 fail closed；每次回答创建新 RoutePlan revision，
  旧计划不可修改。
- 迁移为 `20260721_0016_pending_route_state.py`。`FF_V2_PENDING_ROUTE_STATE=false`
  后不创建新持久澄清状态，旧 RAG、日志和 SSE 仍走原路径；既有状态不删除。

### 2.9 QR-10 RoutePlan Shadow（已实现，暂无本地连续样本）

- `RoutePlanShadowCompare` 在同一 request/trace 下比较旧 route label 与新 disposition/Goal，
  JSONL 只允许 Goal 类型、数量、依赖数、scope outcome、reason code 和耗时等安全字段。
- Shadow 不持有执行控制权。RoutePlan 构建失败或比较文件写失败只产生 degraded trace，
  不改变旧 Router 的 route、回答、引用或 SSE。
- 当前离线门禁未发现本地 `route_comparisons.jsonl`，所以“实现已完成”不等于 QR-10
  人工阈值已通过。必须在隔离 Smoke 环境积累连续样本后由 owner 审 comparison report。

### 2.10 QR-11 RoutePlan 主路径兼容切换（代码已接入，试点 Gate 待审）

- `FF_V2_ROUTE_PLAN_V1=true` 时，只有经过 `RoutePlanValidator` 且为 `proceed` 的计划
  能进入 `LegacyExecutionIntentAdapter`。适配器再次核验 Grant ID/hash/version/expiry、
  request/trace 和授权 Goal 集，再显式映射到现有 `doc/db/hybrid/chat/business` 能力。
- `clarify`/`reject` 在任何 RAG、DB 或业务工具之前返回现有 SSE 兼容终态；未知 Goal 或
  无法无损表达的复合 Goal fail closed，不静默丢目标。旧 Router 只做比较，不能覆盖计划。
- `FF_V2_ROUTE_PLAN_V1=false` 是第一步回滚：旧 Router 立即恢复为权威路径；可保留
  `ROUTE_PLAN_SHADOW` 观察，也可继续关闭 Shadow、Pending、Goal/Grant、QueryEnvelope 和
  Server Memory。修改根 `.env` 后必须重启 API。
- 本机 `.env` 是全功能验证意图，不是客户放量证明。缺 active release、可信会话、注册表、
  SQLite 或授权绑定时会 fail closed；没有 owner 签字不得把本开关用于客户数据库试点。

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
1. `application/retrieval_service.py` → `domain/retrieval/planner.py::RetrievalPlanner.plan`:**表事实优先**(检测到公司→`query_by_company` 精确取,不串企)→ **标识符混合候选**（开关开启时，对通用型号/牌号/标准号做精确匹配）→ **向量回退**(`vector_store.query` where kb_id)。精确通道复用同一 `kb_id/enabled` 范围，不扩大数据源。
2. 组 `EvidencePack` → `RetrievalEvent`(命中数)。
3. `domain/generation/grounded_prompt.py` 组 grounded prompt(只依据证据/禁编造/缺则拒答)→ `generator.generate`。**默认 `ExtractiveGenerator`**(确定性,直接列证据);**配了 GLM key→真 LLM**。
4. 对可确定性呈现的答案，Analysis 通过 `domain/generation/structured_answers.py` 的 `StructuredAnswerStrategy` 注册表选择渲染器。“型号 + 性能/技术指标”由 `performance_table.py` 做领域级校验；其他 DOCX/PDF/XLSX 表格由 `evidence_table.py` 按统一 `table_text` 契约，以 `file_id + table_id + headers + row_id` 确定性恢复原列和自然行序。通用策略只处理列表/清单/表格型问题，至少要求两行且表头一致，不跨文件或表 ID 拼接；缺字段、冲突、超限或题表不匹配立即返回原生成路径。同一精确型号的结构化行在 token 硬预算内不受普通 `context_top_n` 截断。doc/hybrid 共用该注册边界，SSE 和 Citation DTO 不变。
5. 无证据→明确"未找到"+空引用,**绝不编造**。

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
| `ChatIngressRequest` | `schemas/chat_ingress.py` | 旧入口适配器 → QueryEnvelopeService | 仅客户端可表达的有界输入；额外字段拒绝 |
| `QueryEnvelope`/`RuntimeSnapshot` | `domain/query_routing/query_envelope.py` | 服务端可信入口 → Query Routing/旧链兼容适配器 | 身份、会话 revision、六类运行版本、请求意图 |
| `LineageProjection`/`SpanRecord` | `domain/observability/lineage.py`/`span.py` | 各真实阶段 → ObservabilitySink | 仅安全投影/父子 ID/状态/耗时 |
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
| **服务端可信 QueryEnvelope + 旧链适配** | `query_envelope_service.py`/`legacy_chat_ingress_adapter.py` | 客户端伪造身份、trace、运行版本；迁移时又不能破坏现有 RAG |
| **config seam(embedding/LLM/rerank/DB)** | `*/factory.py` | 切模型/参数做实验,不改码 |

---

## 5. 什么是真的活的 / 什么是桩或 config-seam（掌握系统最该知道的）

| 能力 | 状态 | 怎么激活 / 备注 |
|---|---|---|
| 文件上传+安全、解析(xlsx/docx/pdf文本/txt) | ✅ 真活 | — |
| 表格自动推断 + D5 隔离 + 审核队列 | ✅ 真活 | — |
| 文档 RAG 问答(检索→证据→答案→引用) | ✅ 真活 | — |
| DB 问答三层 + 路由 | ✅ 真活 | 真 MySQL 要配 `DB_*`(否则 InMemory 空) |
| DB 结果中文化、单表去重与渐进填充 | ✅ 可回滚真活 | `FF_V2_TABLE_PRESENTATION_V1=true`；只处理已授权结果，不扩大数据范围 |
| 按司机姓名查运单 | ✅ 本地已接，客户绑定待审 | `FF_V2_DRIVER_WAYBILL_LOOKUP_V1=true`；仅精确姓名，排除电话/身份证，最多 50 行 |
| 同年紧凑日期范围销售分析 | ✅ 验证快照可用 | `FF_V2_COMPACT_DATE_RANGE_V1=true`；支持 `2020年3月5号-3月10号`，客户生产指标和字段映射须 owner 审批 |
| 相对时间分析与报告冻结复用 | ✅ 验证快照可用 | `FF_V2_RELATIVE_TIME_V1=true`；统一锚定数据截止日，报告复用分析计划范围 |
| 向量检索 | 🟡 **默认词面打分** | 配 `EMBEDDING_API_KEY`→Zhipu 语义;`LOCAL_EMBEDDING_PATH`+`pip install -e .[embedding]`→本地 |
| LLM 生成 | 🟡 **默认 ExtractiveGenerator(无LLM)** | 配 GLM key→真 LLM(GLM主+Ollama兜底) |
| 持久化 | 🟡 **默认内存** | `PERSISTENCE_BACKEND=sqlite`→registry/审核/事实落盘 |
| rerank | 🟡 **NoopReranker** | 真 cross-encoder 未建(seam) |
| 闲聊 chat | 🔴 占位字符串 | 未接真闲聊 LLM |
| 向量库持久化(chroma/qdrant) | 🔴 未建 | 仍内存,重启丢向量 |
| PDF 表格抽取 / OCR | 🟡 配置可用 | `PDF_TABLE_PROVIDER=pymupdf` 使用核心依赖恢复物理表格与合并单元格；也可选 `pdfplumber` extra。`OCR_PROVIDER=rapidocr` + `pip install -e .[ocr]` 仅对缺失/低质量文本页降级。提供器置空并重启即回滚到 text-first；旧 PDF 需重新处理一次生成结构化表格证据 |
| 查询日志/审计/安全 Trace lineage/受限 Replay | ✅ 真活 | `FF_V2_OBSERVABILITY` + `FF_V2_TRACE_LINEAGE` + `FF_V2_RESTRICTED_REPLAY`；外部导出仍未建 |
| QueryEnvelope 可信入口与旧执行链适配 | ✅ 真活（可回滚） | `FF_V2_QUERY_ENVELOPE_V1=true`；要求认证、SQLite owned session、active release 和注册表 |
| Goal Registry、Goal Routing 与请求级 ScopeGrant | ✅ 已接编排，Gate 待审 | Goal/Grant 开关构成受治理边界；仅允许隔离 Smoke 验证，未批准客户数据 |
| PendingRouteState | ✅ 已实现（可回滚） | actor/session 绑定、TTL、最多两轮；迁移 `0016`，关闭开关恢复旧澄清 |
| RoutePlan Shadow | 🟡 已接入、待样本 | 比较故障不影响回答；当前没有本地连续 comparison 样本，阈值未签字 |
| RoutePlan 主路径兼容切换 | 🟡 代码已接、Owner Gate 待审 | 本地开关可验证；`FF_V2_ROUTE_PLAN_V1=false` 一键恢复旧 Router，禁止直接用于客户流量 |
| 飞轮、KB管理UI、鉴权 | 🟡 部分能力已接入 | 以对应 feature flag 和专项 Gate 为准 |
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

`FF_V2_IDENTIFIER_HYBRID_RETRIEVAL=true` 在既有授权知识库范围内启用型号、牌号和标准号精确候选；关闭该开关并重启 API 即恢复纯向量候选排序，不改变引用、数据源或权限范围。

**翻 feature flag / 配 seam:**`.env`(从 `.env.example` 拷)。`FF_V2_CHAT_API`/`FF_V2_TABLE_FACTS` 开路由；`FF_V2_OBSERVABILITY=true` + `FF_V2_TRACE_LINEAGE=true` 开安全父子 Trace；`FF_V2_RESTRICTED_REPLAY=true` 还要求 SQLite、可信身份绑定和根 `.env` 独有的 32 字节 Base64 `REPLAY_ENCRYPTION_KEY`；`FF_V2_QUERY_ENVELOPE_V1=true` 还要求已有 actor-owned session 和 active release。`FF_V2_GOAL_ROUTING_V1=true` 启用 QR-08 目标边界，`FF_V2_AUTHORIZED_SCOPE_GRANT=true` 才允许它签发请求级 Grant；两者目前都不切换聊天主路径。release 只能由人工/CI 在仓库根运行 `python scripts/release/snapshot.py --notes "QR verification"` 生成；修改开关或 release 后必须重启 API。`EMBEDDING_API_KEY`/`GLM_API_KEY`/`DB_*`/`PERSISTENCE_BACKEND=sqlite` 激活真实组件。

**知识库运行态控制台:** `FF_V2_KB_RUNTIME_CONSOLE=true` 后，
`/admin/knowledge-bases` 只读取 `GET /api/admin/knowledge-bases/runtime`。
页面同时显示活动可检索 Chunk、数据库物理存储 Chunk、跨集合唯一 Chunk 和集合
角色。任务 `ready` 但只有 staging 数据时会显示“仅暂存/需处理”，不能再用绿色
“已解析”掩盖。数据库没有负责人、标签、用途等字段时显示“未配置”，绝不回退
演示数据。关闭开关并重启 API 后接口 503，旧知识库管理、RAG、日志和索引数据
不受影响。完整计数语义见 `docs/api/knowledge_base_runtime_snapshot_v1.md`。

**追一个请求:** 从 `api/chat.py` → `chat_service.run_chat_stream` 顺着 §2 的表逐函数读,每个分支都是一个 `_run_*` 函数,一眼到底。

**完整日志与 Trace:** API 启动终端中的 Uvicorn 输出只负责 HTTP 访问/异常现场，默认不落文件；
业务可观测记录由 `FF_V2_OBSERVABILITY=true` 写入根目录 `logs/query_log/`：

- `queries.jsonl`：每次请求的 route、命中数、耗时、reason codes 和 `release_id`；
- `audit.jsonl`：授权、拒绝、管理操作和受限读取审计；
- `spans.jsonl`：以 `request_id == trace_id` 关联的完整父子 Span；
- `route_comparisons.jsonl`：旧 Router 与 RoutePlan 的 Shadow/Main 对比、缺失项和 mismatch 原因。

运行时也可通过 `GET /api/observability/queries?limit=100`、
`GET /api/observability/queries/{request_id}`、`GET /api/observability/spans/{request_id}` 和
`GET /api/observability/audit?limit=100` 读取受角色投影后的记录。排错应先从前端/SSE 的
`request_id` 定位上述四类记录，不要用原始 query 全盘搜索或绕过审计接口导出受限内容。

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
| 安全 Trace 父子链 | `app/domain/observability/lineage.py` + `app/domain/observability/span.py` |
| 受限回放加密、读取授权与审计 | `app/domain/observability/replay.py` + `app/application/replay_service.py` + `app/infrastructure/persistence/sqlite_replay_store.py` |
| QueryEnvelope 可信入口、版本冻结和旧链适配 | `app/application/query_envelope_service.py` + `app/application/runtime_snapshot_provider.py` + `app/application/legacy_chat_ingress_adapter.py` |
| Goal 候选、确定性解析与请求级授权范围 | `app/application/goal_routing_service.py` + `app/application/authorized_scope_service.py` + `app/domain/query_routing/scope_grant.py` |
| 配置/seam | `app/core/config.py` + 各 `infrastructure/*/factory.py` |
| 还差什么才追平 V1 | `docs/migration/v1_v2_capability_ledger.md` |

---

> 维护提示:每次有阶段性改动(新增能力/改路由/接真实组件),更新 §5(活/桩表)和 §2.1(路由表)——这两块最容易过时,也最影响你对"系统现在到底在做什么"的判断。
# Governed table presentation (TP-01/TP-02)

`FF_V2_TABLE_PRESENTATION_V1=true` adds an answer-facing projection after the
governed DB result policy and before SSE delivery. Query execution still emits
the same audited `DbResultDTO`; row limits, role fields, enum labels and masked
values are resolved first. The presenter may only rename retained columns,
prefer an existing governed enum label, and apply declared date/decimal formats.
It cannot add rows, columns, sources or permissions.

The optional `TableEvent.presentation` metadata asks the web client to draw the
table shell immediately and reveal verified rows in bounded batches. This is a
visual delivery effect, not an ungoverned streaming cursor. Set the flag to
`false` and restart the API to return the exact legacy table event; query logs,
citations, release provenance and audit records remain unchanged.

## Governed driver-waybill lookup and compact sales dates

`FF_V2_DRIVER_WAYBILL_LOOKUP_V1=true` enables the governed
`express_by_driver` catalog entry. Query Routing recognizes an explicit driver
name, Execution binds it as the `driver_name` parameter, and the DB policy
returns at most 50 exact-name matches. The allowlist includes waybill/order
numbers, governed status, timestamps, vehicle plate, carrier and destination;
`DRIVERTEL` and `DRIVERIDCARD` are excluded from SQL and the result contract.
Only `system`, `admin` and `logistics` roles are permitted. The audit trail
records the slot key, catalog query ID, outcome, row count and release ID, but
not the driver's name. Turning the flag off refuses before database execution
and leaves the existing order-number lookups unchanged.

With `FF_V2_COMPACT_DATE_RANGE_V1=true`, the analytics time resolver accepts
compact same-year ranges such as `2020年3月5号-3月10号` and binds the inclusive
start/end dates into the governed analytics plan. `销售数据` is an approved
sales-analysis signal under the same gate and defaults to
the registered `sales_amount_total` metric when no narrower metric is named.
Turning the flag off refuses this syntax rather than silently widening it to a
whole-year query.
Local validation uses the isolated validation snapshot. Customer production
still requires owner-approved bindings for the customer's sales date, amount,
status and row-policy semantics; the runtime must not infer those mappings.

### Shared relative periods and report delivery

`FF_V2_RELATIVE_TIME_V1=true` enables deterministic relative periods including
`上个月`, `去年`, `前年`, `上季度`, `上周` and bounded `过去N天/月/年` forms. Every
resolution is anchored to the approved source cutoff. For the current
`LF_CESHI` validation snapshot the cutoff is `2020-04-02`, therefore
`上个月=2020-03-01..2020-03-31`, `去年=2019-01-01..2019-12-31` and
`前年=2018-01-01..2018-12-31`.

An explicit request such as `生成上个月销售报表` runs governed descriptive
analysis first. The authenticated frontend then invokes the existing frozen
analysis report endpoint. The report snapshot reuses the analysis plan's
`TimeRange`, source query IDs, trace ID, release ID and data-as-of value; it
does not parse the phrase again or issue a hidden wider query. Disable the flag
and restart the API to return relative expressions to clarification while
leaving explicit dates and already-frozen reports intact.
