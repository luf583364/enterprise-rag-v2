# 系统运行机制操作手册（enterprise-rag-v2）

> 目的:让你**彻底掌握这个系统的真实运行逻辑**,而不是被 AI 推着走。本文档**只描述当前代码实际在做什么**
> (当前机制基础更新至 2026-07-21；目标五层运行时决策更新至 2026-07-26),不是计划冒充现状。
> 每一步都给出**真实文件::函数**,你可以照着点开看。
> 凡是"桩/config-seam/未建"的,本文明确标出——掌握系统的关键是知道**哪些真在跑、哪些是占位**。
>
> 配套:架构边界看 [experimentable_rag_boundaries.md](experimentable_rag_boundaries.md);能力对照看
> [v1_v2_capability_ledger.md](../migration/v1_v2_capability_ledger.md);摄入坑看 [ingestion_textfirst_audit.md](ingestion_textfirst_audit.md)。

---

## 0. 一分钟全景

系统做两件事:**① 把文件变成可检索的知识(摄入)**;**② 把一个问题变成有依据的答案(问答)**。

```
            ┌──────────────── 摄入 (ingestion) ────────────────┐
 文件上传 → 安全校验+SHA-256 → Parser → Normalizer → Evidence Builder
                                              → Atomic Publisher → Retrieval Verifier
                                              → ready / pending_activation / failed
                         └→ 表格自动推断 → 高置信→TableFact / 低→审核队列
            └───────────────────────────────────────────────────┘
            ┌──────────────── 问答 (query) ────────────────────┐
 提问 → 可信 QueryEnvelope → 单次上下文包 → Goal/授权 → RoutePlan
                                                └→ 兼容适配器 → doc/db/hybrid/chat
                                    doc → 检索(表事实优先→向量回退) → grounded 答案 → 引用
                                    db  → 槽位守卫 → 参数化SQL → 结果DTO → 表格
            └───────────────────────────────────────────────────┘
```

代码四层架构(依赖只能从上往下,下层不知道上层；这不是业务运行时五层):
| 层 | 目录 | 职责 | 例子 |
|---|---|---|---|
| **api** | `app/api/` | HTTP 路由、请求/响应、安全白名单 | `chat.py`、`documents.py`、`citations.py` |
| **application** | `app/application/` | 编排(把领域服务串起来) | `chat_service.py`、`ingestion_service.py`、`container.py` |
| **domain** | `app/domain/` | 纯业务逻辑、DTO、规则(无 I/O) | `table_facts/`、`retrieval/`、`db/`、`routing/`、`context/` |
| **infrastructure** | `app/infrastructure/` | 外部世界:向量库、embedding、LLM、MySQL、持久化 | `vector/`、`embedding/`、`llm/`、`db/`、`persistence/` |

**`container.py::Container`** 是总装配:进程启动时把所有服务按配置组装好(`get_container()` 缓存单例)。想知道"谁用了谁",看这个文件。

目标业务运行时是另一组正交边界:

```text
Query Routing -> Execution -> Evidence -> Analysis -> Delivery
```

- 代码四层回答“代码依赖放在哪里”；
- 运行时五层回答“一次请求由谁理解、执行、治理证据、分析和交付”；
- Frontend 消费 Delivery View Model，不是第六个业务层；
- 当前权威聊天路径仍按 Feature Flag 分批迁移，不能把目标 ADR 当成已经完成的切流事实。

完整决策见
[`2026-07-26-five-layer-runtime-delivery-boundary-v1.md`](../decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md)。

---

## 1. 数据流 A:摄入(上传一个文件,到它可被问答)

入口:`POST /api/knowledge-bases/{kb_id}/documents`([api/documents.py::upload_document](../../apps/api/app/api/documents.py))

| # | 步骤 | 真实位置 | 它解决什么问题 / 关键点 |
|---|---|---|---|
| 1 | 收文件字节(multipart) | `api/documents.py` | 真实上传(不再是占位 `path=""`) |
| 2 | **安全校验** | `api/upload_security.py` | 类型白名单/大小上限/文件名防穿越/空文件;不过→受控 4xx,**不落盘** |
| 3 | SHA-256 防重与落盘 | `api/documents.py::_sha256` + `infrastructure/storage/file_store.py::FileStore.save` | 原始上传字节的 SHA-256 是唯一内容防重事实；原始文件存 `data/raw_documents/<kb>/<file_id>`。Parser/Normalizer 版本不形成第二套防重身份 |
| 4 | 进摄入编排 | `application/ingestion_service.py::IngestionService.ingest` | 串联唯一主链 `Parser→Normalizer→Evidence Builder→Atomic Publisher→Retrieval Verifier`，**状态机驱动** |
| 5 | 状态机 `uploaded→parsing` | `domain/ingestion/models.py::IngestionJob.transition_to` | 非法跃迁直接 raise;失败落 `failed` 终态,绝不半成品 |
| 6 | **选解析器** | `domain/ingestion/parsers/router.py::ParserRouter.select` | 按 content_type/扩展名选;`.xlsx→XlsxParser`、`.docx→DocxParserReal`、`.pdf→PdfTextParser/AdvancedPdfParser`、`.txt/.md→TextParser`。`OCR_PROVIDER=rapidocr` 且安装 `.[ocr]` 时才装配 Advanced 路径 |
| 7 | 解析 → `ParsedDocument` | 各 parser 的 `parse()` | 统一契约:`blocks`(正文)+`tables`(`raw_matrix`+`merged_ranges`)。PDF 先按字体 glyph ID 修复可确定的 ToUnicode 错映射并做 NFKC 规范化；仍含大量无映射字形的页面才以 300 DPI 局部 OCR 替换。无可靠文本且 OCR 未启用/失败→`needs_ocr` |
| 8 | **统一标准化** | `domain/ingestion/normalization.py::DeterministicDocumentNormalizer` | 唯一调用表格预处理与续表连接，保留页/Sheet/行/`source_span`，输出 Parser/Normalizer 版本与安全计数。**关键顺序:在 Evidence 构建之前** |
| 9 | Evidence Builder | `application/ingestion_evidence_builder.py::IngestionEvidenceBuilder` | 正文→prose chunk；每张表→行级 `table_text` chunk（无论 TableFact 成败都产）；质量闸、表格映射与安全 metadata 在这里统一收口，但不直接写存储 |
| 10 | **质量闸** | `domain/retrieval/quality.py::filter_low_quality` | 丢太短/重复 chunk(只过 vector chunk,**不碰 table-fact**)。**不变量**:无任何可检索文本→`failed: NO_TEXT_EVIDENCE`,绝不静默空 ready |
| 11a | **原子发布** | `application/ingestion_index_publisher.py::IngestionIndexPublisher` | 查询活跃 collection 中同一文件的 vectors/facts 原子替换并保留旧派生数据备份；staging 只发布候选向量与受控 TableFact sidecar，激活前不改写活跃 facts；任一步或后续验证失败时恢复旧 vectors/facts |
| 11b | **表格自动推断**(每张表) | `application/mapping_resolution_service.py::MappingResolutionService.resolve` | 见下方 §1.1,这是 D5(不串企业)的核心 |
| 12 | **真实检索验证** | `application/ingestion_retrieval_verifier.py::RetrievalVerifier` | 对目标 collection 执行真实 query，精确过滤 `kb_id+file_id+enabled` 并校验来源定位。目标同时是当前 query collection 才进入 `ready`；若写入 staging 则进入 `pending_activation`，等待 rebuild/activate |
| 13 | **终态持久化** | `api/documents.py`、`api/admin.py` | 同步上传和重新处理结束后显式写回 `result.job`。替换失败恢复旧 raw/job/质量统计，Atomic Publisher 同时恢复旧 vectors/facts；不能依赖内存对象引用 |

### 1.0.0 Release 候选写路径（Batch 2）

`FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE=false` 时，上表仍是完整真实路径。Flag 开启并重启 API 后，
上传、替换、重命名和删除会在任何 legacy raw/摄取/向量/TableFact 写入之前分流到
`KnowledgeBaseChangeService`：新增/替换先把原文字节写入 KB 隔离、内容寻址且不可覆盖的 Revision
Blob，再由 `SqliteKnowledgeBaseChangeStore` 在单一事务中写 Document、Revision、完整
ContentVersion manifest、ChangeJob 和可选 tombstone。返回的 `pending_activation` 只表示候选已冻结；
本批不会运行摄取、不会修改当前索引，也不会切换 `active_release_id`。

成功事务取得 SQLite 写锁后会再次确认 KB 仍为 active、未紧急下线，并在无 ContentVersion head 时
重验 legacy baseline；Job/request binding 事务也执行同一检查，因而 baseline 竞态不会留下 Job 或
outbox。跨进程幂等竞态始终使用已绑定 Job 自己的 base 做 CAS；终态相同请求重放不受随后 KB 紧急
下线影响。数据库临时锁或操作错误转换为净化后的可重试状态，不记录 SQL、路径或驱动异常文本。

Flag-on 管理入口要求管理员或 KB 精确 owner；candidate task 与直接 TableFact 读取使用同一授权规则。
非空 legacy KB 在 Batch 4 baseline 前会以 `KNOWLEDGE_BASE_BASELINE_REQUIRED` 零写拒绝管理变更，
但当前查询继续工作：legacy KB 尚无 Document 行时仍按旧 enabled 状态准入。一旦 tombstone 或
emergency 状态存在，向量、identifier、TableFact 和直接 TableFact API 都实时拒绝，即使旧派生记录
仍物理存在。release-v1 的 active Document 只依赖版本化状态，不再要求 legacy raw enabled。状态存储、
准入谓词或版本化依赖缺失时失败关闭，不回退旧删除/覆盖路径。

本地 `.env` 与 `application.local.yaml` 当前令该 Flag 为 `true`，仅用于完整验证；example 两面为
`false`。前置条件是 SQLite 已升级到 Alembic `20260816_0026`。关闭
`FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE` 并重启 API 即恢复上表 legacy 行为；候选版本、ChangeJob、
tombstone 和 Revision 历史不会因回滚开关而被删除。

### 1.0.1 离线候选索引与 Release（Batch 3）

Batch 3 在管理写已经冻结的 ready ContentVersion 之后离线执行，不接聊天或当前检索。候选构建器严格按
manifest 的 Document/Revision/hash 生成一对文档索引与 TableFact 索引，发布后从服务端私有 artifact
resolver 重开并核对实际文档集合、chunk/fact 数、embedding 完成数和 hash；两个终态版本在一个 SQLite
事务中成对写入。空 manifest 可产生 0/0 ready 候选，物理 backend ref 不进入公开 DTO。

共享 ProfileIndex 只消费人工批准画像，实际产物必须精确绑定复合成员、profile hash 与 embedding
fingerprint。Release Validator 再次读取五个版本引用、每个 Document/Revision 与三类实际产物，自己计算
未知文档集合并拒绝错绑、漂移、partial embedding、tombstone/emergency 或 smoke 失败。所有发布和重检
耗时计入同一 4 小时 deadline，最终 ready 版本至少保留 360 天。

本批只产生不可变候选；不会调用 legacy activate，不修改 `active_release_id`/`row_version`，也不会导入
现有八个 KB baseline。激活、回滚及逐库 baseline 仍由 Batch 4 完成。

2026-08-17 的管理收口入口把上述离线构建器接入同一 `KnowledgeBaseOperationsService`：人工 Session
先创建 Draft，再以 Draft hash 明确批准 ProfileVersion；随后按 ContentVersion 构建候选索引、构建
ProfileIndex 和候选 Release。控制面只接收逻辑 ID/hash；版本号、ID、时间、保留期、embedding 指纹均由
服务端生成，最终写事务再次核验 Session/owner/admin 与 KB head。这些 build 路由和 CLI 命令不激活
Release；activate/rollback 仍是独立 CAS 动作。
除跨库共享 ProfileIndex 外，每个逐 KB 命令都要求调用方显式给出 expected active Release 和 row
version；actor 不从 CLI 参数读取，只从服务端签发的当前 Session 得出。
创建 Draft 的响应直接给出安全 `draft_hash`，下一条人工发布命令原样回传该 hash，形成可审计的
Draft → ProfileVersion 闭环。

### 1.0.2 `ready`、`pending_activation` 与 rebuild

- `ready`：发布 collection 已通过真实检索验证，而且当前问答查询正绑定该 collection。
- `pending_activation`：staging 已发布并验证，但问答仍使用已有 active index；必须执行受治理 rebuild 并显式 activate，新内容才对问答可见。
- rebuild 在新 collection 上验证确定性样本；zero hit 以 `REBUILD_RETRIEVAL_VERIFICATION_FAILED` 失败，新版本不能 ready/activate，旧 active index 保持不变。
- 文件替换只在新 raw 和派生数据全部成功后提交。失败时恢复旧 raw、vectors、facts、job 与质量统计，不让失败内容覆盖现有可用知识。

rebuild 将候选 TableFact 写入受控的版本 sidecar，并冻结
`job_id/file_id/content_hash/raw_sha256/enabled` 源快照；activate 前必须校验当前启用文件集合、
任务状态和 raw 内容完全一致。sidecar 使用哈希目录、相对引用、schema、校验和、数量及文件范围门禁，
不能通过 KB/index 标识逃逸受控目录。

activate 通过 KB 级 `replace_kb` 单事务切换 TableFact，只把本次源快照内的任务标记为 `ready`。
TableFact、任务仓库与索引注册表之间采用显式应用层补偿；可捕获失败会恢复旧 facts/jobs 且不激活
registry，进程硬崩溃的自动收敛留给后续 activation journal。

### 1.1 表格自动映射(摄入里最精妙的一段)
`resolve(table)` 对每张表:
1. 算**表型签名** `signatures.py::table_signature`(归一表头+列数+标题形态)。
2. **查 registry**(`table_facts/registry.py`):命中已批准映射→直接套用(学一次、同型表永久复用)。
3. 未命中→**推断** `schema_inference.py::infer_schema`:公司来源优先级 **列→标题→文档上下文→unknown**(绝不伪造公司),识别型号列/规格列(靠 `alias_dict.py` 词典)。
4. **打分** `scoring.py::score_table`:加权置信度 + **硬失败**(没型号列⇒绝不出高可信事实)。
5. **决策**:`≥0.85→auto_accept`(出 TableFact)/ `0.60–0.85→needs_review`(进审核队列,人工确认一次)/ `<0.85 或硬失败→fallback_text`(只保留表格文本,不出结构化事实)。
6. TableFact 写 `table_facts/repository.py`(`query_by_company` 精确匹配 = **D5 不串企业**)。

人工审核入口:`api/mappings.py`(看队列 / 确认 / 已批准)。确认后沉淀进 registry,同型表自动套。

### 1.2 XLSX 增强标准化（2026-08-12）

`XlsxParser` 在业务解析前始终运行不可绕过的本地只读资源验证：ZIP member 数、总解压大小、
压缩比、Sheet 数、单 Sheet 行列数、单 Sheet 最大扫描单元格数和总非空单元格数任一超限即
fail closed。`FF_V2_ENHANCED_XLSX_NORMALIZATION=true` 只额外启用公式双视图以及宏、外链、
隐藏 Sheet、公式、缺失缓存等安全画像。`openpyxl` 使用 `keep_vba=False`、`keep_links=False`；
公式只计数，绝不求值或执行，外链不会跟随，宏不会加载执行。

第三方 `document-xlsx` Skill 仅作为原则参考，**没有安装、导入或执行**。生产实现禁止在日志、
诊断和向量 metadata 中记录公式文本、单元格原文样本或 Sheet 名称列表；只保存固定安全计数、
告警与 reason code。Sheet、行号和 `source_span` 继续用于来源定位，业务字段映射仍由现有
Mapping Resolution 置信度与审核门禁决定。

本地 `.env` 与 `application.local.yaml` 当前为 `true`；`.env.example` 和
`application.example.yaml` 为 `false`。修改开关后必须重启 API。回滚时把
`FF_V2_ENHANCED_XLSX_NORMALIZATION=false` 并重启；它只关闭后续 XLSX 增强画像，资源安全门禁
仍然执行，也不绕过上传安全、raw SHA-256 防重、统一 Normalizer、Evidence、原子发布或检索验证。
历史索引不会自动改写，需要重新处理或 rebuild 才能改变。

完整决策见
[`2026-08-12-document-normalization-v1.md`](../decisions/2026-08-12-document-normalization-v1.md)。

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
- `LegacyChatIngressAdapter` 在资源路由开关关闭时仍只表达单 KB，无法无损表达的多 KB、
  文档或附件请求明确返回 typed 失败；开关开启时允许多 KB 请求进入受控资源选择服务，
  但文档/附件级过滤仍未实现，不能静默扩大为整库检索。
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
- `FF_V2_DYNAMIC_KB_SCOPE_CATALOG=true` 时，`ScopeRegistryProvider` 在普通聊天请求开始处用当前真实会话重读 canonical 主部门，并把该部门与 canonical Organization 的 ACTIVE QUERY Grants 合并成稳定、去重的知识库授权集合。admin、analyst、viewer 的普通聊天都遵循同一 Grant 规则；`owner_actor_id`、空 owner、知识库名称和前端选库参数都不产生授权。授权快照及其 Department/Grant revision 指纹进入 `source_binding_version`，ScopeGrant 使用同一请求固定版本；backend read、Evidence ingress、Delivery 三处仍会重读当前 Grant，撤权后 fail closed。关闭该开关后恢复静态 AgentRun YAML；管理调试和离线评测继续使用各自的可信入口，不借普通 ChatRequest 扩权。
- partial 只返回获准范围和安全 limitation code；全拒绝统一为 `SCOPE_NOT_AVAILABLE`，
  不返回隐藏来源/实体是否存在。本地 `agent_run_registry.smoke.yaml` 仍是能力、来源状态和
  业务数据边界的基线；动态目录开启时只把当前 KB 注册表的逻辑 ID 加入其 enabled knowledge
  source。`sales_smoke` 继续 enabled，`customer_sales_prod` 仍为 draft，`entities` 为空，
  不访问客户生产库。通用 example 默认关闭动态目录且不携带本机绑定。
- QR-08 内部 Trace 阶段只写候选 hash、槽位安全投影 hash、Grant hash/ref/count/outcome；
  不写 query、目标描述或候选正文。Replay schema v3 新增独立
  `understanding_candidate` 可见字段，只有显式授权投影才进入 AES-GCM 密文，普通
  query/history 权限不会顺带获得候选。
- `FF_V2_GOAL_ROUTING_V1=false` 时在模型和授权前退出；
  `FF_V2_AUTHORIZED_SCOPE_GRANT=false` 时不签发 Grant。QR-10/11 已把它接入聊天编排，
  是否影响执行仅由 RoutePlan 主开关决定，且客户试点前必须经过 owner Gate。
- `FF_V2_QUERY_UNDERSTANDING_BRAIN_V1=true` 时，Container 只向
  `GoalRoutingService` 注入独立 GLM-5.1 结构化理解器；它使用 JSON 输出、关闭 thinking、
  独立超时/预算且不回退其他 provider，只生成不可执行的 `UnderstandingCandidate`，不访问
  客户数据库、知识检索、SQL 或工具。该开关依赖 `FF_V2_QUERY_ENVELOPE_V1=true` 与
  `FF_V2_GOAL_ROUTING_V1=true`；依赖或专用 provider 缺失时启动 fail closed。
- 本地 `.env` 与 `application.local.yaml` 当前为 `true`，两个 example 面为 `false`。
  修改开关或 GLM 配置后必须重启 API。回滚时设置
  `FF_V2_QUERY_UNDERSTANDING_BRAIN_V1=false` 并重启，Container 不再构造专用实例，恢复
  原共享回答模型包装的理解器；RoutePlan、旧执行适配、日志和 SSE 合同不变。
- `FF_V2_UNIFIED_CHAT_INGRESS_V1=true` 时，交互式对话页的 `workspace_mode=auto`
  可以进入唯一的 `/api/chat` 总入口；它强制依赖 QueryEnvelope、Query Understanding
  Brain、GoalRouting、ScopeGrant、PendingRouteState 和 RoutePlan。关闭后 API 明确拒绝
  `auto` 请求，避免页面悄悄恢复 `/api/workspace/route` 预检；旧客户端显式的 knowledge /
  business 模式不受影响。改动后须重启 API，本地 `.env` 与 local YAML 为 `true`，两个
  example 面保持 `false`。

### 2.7A 版本化实体字典 V1（Batch 1–9 控制面验收完成；生产 connector 未接）

- `FF_V2_ENTITY_REGISTRY_V1=true` 时，Container 在既有静态/动态来源注册表外叠加 `VersionedEntityScopeRegistryProvider`。运行时只读取管理员已发布的不可变实体快照，永不读取草稿；关闭开关并重启 API 后恢复原 YAML/动态知识库路径，SQLite 草稿、发布记录和审计不删除。
- 实体发布快照使用独立 `entity_content_version`；`RuntimeSnapshot.source_binding_version` 仍是来源目录与实体快照共同计算的完整版本。Query Routing 的确定性实体匹配、ScopeGrant 与旧执行意图在一次请求中共享同一个固定注册表。
- 请求创建时的完整注册表按 actor、role、workspace 隔离后进入有界进程缓存。请求期间知识库目录、ACL 或实体发布版本变化时，旧请求继续使用自己的快照；缓存驱逐、进程重启或历史目录不可恢复时返回 `SOURCE_BINDING_VERSION_UNAVAILABLE`，不得静默使用新范围。
- 发布实体匹配使用规范化、精确优先和最长非重叠策略；例如 `PP` 不得从 `PPH Y40` 中误命中。模型只能提供候选，不能覆盖已发布字典、授权结果或来源绑定。
- Batch 6 已增加通用 `EntityExecutionFilterCompiler`：它在 `ExecutionControlContext.assert_can_invoke` 之后编译 `entity_id/source_id/logical_field_ref/match_value`，只输出逻辑过滤 DTO，不调用模型、业务库或连接器。每个请求实体必须在每个目标来源上都有发布且批准的绑定，否则整次 fail closed，绝不退化为无过滤执行。
- 当前 Container 仅在实体字典开关开启时暴露该编译器，并使用 deny-all 逻辑字段目录；因此尚未接入任何销售/物流数据库，也没有 PP/聚丙烯/均聚 PP/牌号的生产映射。后续由 connector 自身实现逻辑字段到参数化物理查询的适配，未实现时必须返回 `ENTITY_FILTER_CONNECTOR_UNAVAILABLE`。
- Batch 7 增加独立的 `/api/admin/entity-registry` 管理面。路由同时要求 `FF_V2_ENTITY_REGISTRY_V1=true` 与管理员身份，可维护草稿、查看校验/发布预览、发布不可变版本、查看历史版本并原子激活历史版本；普通用户、查询模型和业务请求没有写权限。
- 管理 API 只接收和返回逻辑实体合同，不暴露持久层 `snapshot_json`、幂等键、物理表列、SQL、连接信息或凭据。发布与回滚都要求调用方提交当前活动版本 ID 做 compare-and-set；stale revision 或指针冲突返回 409，确定性校验阻断返回 422，状态库不可用返回 503。
- 当前管理员服务的来源批准适配器只识别既有运行时注册表中的启用逻辑来源，逻辑字段批准适配器保持 deny-all。所以上线真实 connector 前可以安全维护草稿和查看阻断原因，但任何未经 owner 批准的逻辑字段都不能发布。
- Batch 8 已将既有 `/admin/dictionaries` 页面接入上述管理员 API，没有新增平行治理后台。页面同时读取活动版本、草稿、确定性校验与不可变发布历史；草稿新增/编辑不会直接影响运行时，发布前必须再次确认 CAS 指针与全部 draft revision。
- 页面显式展示“未连接销售/物流数据库”和字段目录 fail-closed 边界，并覆盖加载、空数据、权限不足、接口错误、保存/发布中、校验阻断和回滚确认状态。历史版本激活必须填写审计原因；UI 不提供 SQL、物理表列、连接信息或凭据输入。
- Batch 9 使用合成实体把 `EntityRegistryService.publish`、`RuntimeSnapshot/QueryEnvelope`、确定性匹配、ScopeGrant 与 `EntityExecutionFilterCompiler` 串成同版本验收。冻结目录只保存安全场景标签并绑定真实 pytest 节点；不联网、不调用 GLM、不访问业务库，也不恢复已删除的 Shadow/Comparison/Canary 侧车。
- 牌号回归当前只证明“未知长标识不会被已发布短别名截获，并在授权前澄清”，不证明系统已经理解或映射真实 PP/PPH/牌号。真实语义、逻辑字段和值仍等待 owner 与 connector 专项审核。

### 2.8 QR-09 PendingRouteState（已实现）

- `RoutePlanService` 遇到阻塞槽位时生成 `clarify`，并由
  `SqlitePendingRouteStore` 保存 actor、session、原 trace、plan revision、缺失条件和
  Grant 引用等安全字段；不保存用户原文、历史、SQL、客户行或明文 resume token。
- 状态默认 10 分钟过期、最多三轮。resume token 只以 SHA-256 hash 比较，跨 actor、跨
  session、篡改、过期、已关闭状态统一 fail closed；每次回答创建新 RoutePlan revision，
  旧计划不可修改。
- 首次澄清通过 `RouteEvent/ChatResponse.clarification` 返回一次性 state ID/token；前端只按
  当前 session 临时保存，并在下一次 `ChatRequest.clarification_resume` 回传。没有凭据时
  不再凭文本自动恢复；token 不进入消息、引用、普通 Trace 或 Replay。
- 每轮使用新的 Pending state ID 追加安全快照，上一轮只更新生命周期列，原
  `state_json/state_hash` 不覆盖；每轮保存自己的 request/trace，使因果链逐轮相连。
- 迁移为 `20260721_0016_pending_route_state.py`。`FF_V2_PENDING_ROUTE_STATE=false`
  后不创建新持久澄清状态，旧 RAG、日志和 SSE 仍走原路径；既有状态不删除。

### 2.9 RoutePlan 主路径兼容切换（代码已接入，试点 Gate 待审）

- `FF_V2_ROUTE_PLAN_V1=true` 时，只有经过 `RoutePlanValidator` 且为 `proceed` 的计划
  能进入 `LegacyExecutionIntentAdapter`。适配器把计划绑定到本次服务端构建的
  `QueryEnvelope`，核验 request/trace、envelope hash、actor/role、运行版本、Grant
  ID/hash/version/生效期、完整 Goal 集、能力、实体/显式资源范围及 scope 投影，再显式
  映射到现有 `doc/db/hybrid/chat/business` 能力。
- `clarify`/`reject` 在任何 RAG、DB 或业务工具之前返回现有 SSE 兼容终态；未知 Goal 或
  无法无损表达的复合 Goal fail closed，不静默丢目标。适配器的预期拒绝或异常也只返回
  稳定终态，不回退旧 Router；成功后旧执行器使用适配意图中的可信 role 和控制面引用。
  旧 Router 只做比较，不能覆盖计划。
- `FF_V2_ROUTE_PLAN_V1=false` 是第一步回滚：旧 Router 立即恢复为权威路径；Pending、
  Goal/Grant、QueryEnvelope 和 Server Memory 仍可按各自开关关闭。修改根 `.env` 后必须重启 API。
- 本机 `.env` 是全功能验证意图，不是客户放量证明。缺 active release、可信会话、注册表、
  SQLite 或授权绑定时会 fail closed；没有 owner 签字不得把本开关用于客户数据库试点。

### 2.10 客户试点前冻结门（自动项已加固，Owner Gate 待审）

- `scripts/smoke/query_routing_pilot_gate.py` 是离线审计器，不启动 API、客户连接或 seed
  脚本。它核对完整开关镜像、严格布尔值、重复项、中文治理注释、冻结 hash、本地只读
  验证快照和 RoutePlan 合同。
- RoutePlan/Pending 的配置依赖在 Container 构造 provider 前验证；缺失可信入口、
  Goal/Grant、共享上下文、Pending、Observability 或 SQLite 时直接启动失败。
- 当前本地全量回归已绿，但仍需真实 LLM 性能、逐步重启回滚和环境连接
  审计，所以 `owner_gate=PENDING`，不得连接客户数据库或批准客户流量。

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
0. `FF_V2_AUTHORIZED_RESOURCE_ROUTING=true` 且 RoutePlan 为 knowledge Goal 时，
   `AuthorizedResourceRoutingService` 验证请求、actor、RoutePlan、Grant hash 与过期时间，
   再从 Grant 的 KB 子集生成 `ResourceSelectionPlan`。Auto 最多选 3 个，指定范围是硬上限，
   全部授权资源最多扇出 10 个；无候选时 fail closed，不回退全局检索。
   当 `FF_V2_DOCUMENT_RAG_PRIMARY_V1=true` 时，目录只允许有活动 `index_version` 的知识库
   进入计划；指定范围或全部授权资源包含未就绪索引时返回
   `RESOURCE_ROUTING_INDEX_CATALOG_INCOMPLETE`。Auto 模式只有在问题明确命中一个活动资源时
   才能忽略无关的未就绪资源，否则同样 fail closed，不能按资源 ID 顺序盲选。
1. `application/retrieval_service.py` → `domain/retrieval/planner.py::RetrievalPlanner.plan`:**表事实优先**(检测到公司→`query_by_company` 精确取,不串企)→ **标识符混合候选**（开关开启时，对通用型号/牌号/标准号做精确匹配）→ **向量回退**(`vector_store.query` where kb_id)。每个已选 KB 都复用同一检索边界，不扩大数据源。
2. 多 KB 结果按 provenance+文本去重、稳定排序并全局截断；`EvidenceItem.index_version`
   和 `EvidencePack` 的 searched/hit/failed KB 集合保留索引来源。单 KB 失败时用其余证据继续，
   全部失败才终止。`RetrievalEvent` 可携带 `resource_selection` 安全 Trace，前端只显示名称、
   数量、状态和安全原因。
3. `domain/generation/grounded_prompt.py` 组 grounded prompt(只依据证据/禁编造/缺则拒答)→ `generator.generate`。**默认 `ExtractiveGenerator`**(确定性,直接列证据);**配了 GLM key→真 LLM**。
4. 对可确定性呈现的答案，Analysis 通过 `domain/generation/structured_answers.py` 的 `StructuredAnswerStrategy` 注册表选择渲染器。“型号 + 性能/技术指标”由 `performance_table.py` 做领域级校验；其他 DOCX/PDF/XLSX 表格由 `evidence_table.py` 按统一 `table_text` 契约，以 `file_id + table_id + headers + row_id` 确定性恢复原列和自然行序。通用策略只处理列表/清单/表格型问题，至少要求两行且表头一致，不跨文件或表 ID 拼接；缺字段、冲突、超限或题表不匹配立即返回原生成路径。同一精确型号的结构化行在 token 硬预算内不受普通 `context_top_n` 截断。doc/hybrid 共用该注册边界，SSE 和 Citation DTO 不变。
5. 无证据→明确"未找到"+空引用,**绝不编造**。

**db**(`_run_db_answer` → `application/db_service.py::DbService.query`,三层):
1. `slots.extract_slots` → **守卫**:无槽位→`DbResultDTO(warnings=["no_db_slots"])`,答"缺少查询条件",**绝不全表扫**。
2. `domain/db/sql_builder.py::build_query`:**参数化** SQL(值绑 `%s`,禁拼接);模板移植自 V1(testlink/products)。
3. `infrastructure/db/mysql_executor.py` 执行(**配了 DB→真 MySQL**,require_non_root;否则 InMemory 空);`result_formatter.py` 去重行、缺字段进 `missing_fields`(**不猜**)。
4. 有行→`TableEvent`;缺字段→明确"未包含字段 X"。

**hybrid**:doc + db 都跑,证据合并(doc citations + db table)。**chat/clarify**:占位回复(chat 还是 P1 占位字符串,未接真闲聊 LLM)。

**结构化消息刷新恢复**：SSE `TableEvent` 仍负责实时展示，Pinia 只保存当前页面状态；完整流结束后，
`MessageDTO.structured_result` 以 `message-structured-result.v1 + blocks[]` 形式和文字、引用一起写入
`chat_messages.structured_result_json`。刷新时会话历史重新装载该载荷并恢复表格。Shadow/disabled 模式由
浏览器写最终快照，primary 模式由 `ServerMemoryService` 捕获同一个表格事件后单写落库。旧消息的字段为
`null`，继续按纯文本显示；未知 block 保留但由不支持的前端安全忽略。契约见
[`message_structured_result_v1.md`](../api/message_structured_result_v1.md)，迁移为
`20260722_0017_message_structured_result.py`。

---

### 2.13 Context Assembly v1（可回滚实链）

- `FF_V2_CONTEXT_BUDGET_ASSEMBLY=true` 时，Query Routing 在现有相关性选择之后，
  以完整的 `user/assistant` 轮次为原子块执行记忆预算；Analysis 在构造 grounded
  prompt 之前，以完整的 `EvidenceItem` 为原子块执行证据预算。两处复用同一版本化
  合同，但各自产生不可变计划，不共享可变状态，也不跨层调用。
- 原子块只携带 ID、token 估算、优先级、原始顺序和 `required` 标记；装配计划只记录
  安全计数、选中/丢弃 ID、overflow 和 reason code，不记录会话、Evidence 或 Prompt
  原文。required 块超预算时显式标记 overflow；可选块只能整块保留或整块丢弃，
  不裁断对话轮次、表格行、证据或引用边界。
- 关闭开关并重启 API 后恢复原工作记忆与 Evidence prompt 装配路径；现有 SSE、
  前端 DTO、引用映射和数据授权边界不变。合同与回滚规则见
  [`context_assembly_plan_v1.md`](../api/context_assembly_plan_v1.md) 和
  [`2026-07-30-context-assembly-v1.md`](../decisions/2026-07-30-context-assembly-v1.md)。
- 后续迁移 LangGraph 时，`ContextAssemblyPlanV1` 可直接作为纯节点输出写入图状态；
  节点只依赖显式输入并返回新值，不读取另一层的数据库、会话或全局可变状态。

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
| `ContextAssemblyPlanV1` | `domain/context/assembly.py` | Query Routing 记忆装配 / Analysis Evidence 装配 | 原子块选择、预算、overflow 与安全原因码；不含上下文原文 |
| `ResourceSelectionPlanV1` | `domain/agent_run/resource_selection.py` | ScopeGrant → Execution 检索范围 | 只能缩小授权 KB；稳定候选、目录 hash、版本和安全 reason code |
| `LineageProjection`/`SpanRecord` | `domain/observability/lineage.py`/`span.py` | 各真实阶段 → ObservabilitySink | 仅安全投影/父子 ID/状态/耗时 |
| `EvidenceItem`/`EvidencePack` | `domain/retrieval/evidence.py` | planner → answer → citations | source_type(table_fact/chunk)/溯源 |
| `DbResultDTO` | `domain/db/models.py` | formatter → chat | columns/rows/**missing_fields**/warnings |
| `MessageStructuredResultDTO` | `schemas/sessions.py` | SSE 最终快照 → 会话存储 → Pinia hydration | version/blocks(kind+payload) |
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
| **摄取终态显式回写** | 上传/重处理入口 + `ingestion_status_reconciliation.py` | Chunk 已可检索但任务表仍显示 `uploaded/5%`；前端不得自行覆盖后端状态 |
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
| Context Assembly v1 | 🟢 可回滚实链（默认关闭） | `FF_V2_CONTEXT_BUDGET_ASSEMBLY=true`；完整轮次与完整 Evidence 原子选择，关闭后恢复旧装配路径 |
| Goal Registry、Goal Routing 与请求级 ScopeGrant | ✅ 已接编排，Gate 待审 | Goal/Grant 开关构成受治理边界；仅允许隔离 Smoke 验证，未批准客户数据 |
| PendingRouteState | ✅ 已实现（可回滚） | actor/session 绑定、TTL、最多三轮；迁移 `0016`，关闭开关恢复旧澄清 |
| RoutePlan 主路径兼容切换 | 🟡 代码已接、Owner Gate 待审 | 本地开关可验证；`FF_V2_ROUTE_PLAN_V1=false` 一键恢复旧 Router，禁止直接用于客户流量 |
| 版本化实体字典治理/解析/逻辑过滤编译 | 🟡 控制面已验收，生产映射待审 | `FF_V2_ENTITY_REGISTRY_V1=true`；API/UI/版本固定已接，真实 Container 字段目录 deny-all，未连接销售/物流 connector |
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
cd apps/api && .\.venv\Scripts\python -m pytest -q
```
想懂某能力?**直接看它的测试**——例:
- D5 不串企业:`test_docx_parser.py`、`test_ingestion_fixtures.py`、`test_persistence_sqlite.py`
- 摄入文本优先:`test_text_first_ingestion.py`
- DB 守卫/参数化/路由:`test_db_and_routing.py`
- 检索→答案→拒答:`test_retrieval_answer.py`
- 审核一次复用:`test_persistence_sqlite.py`、`test_ingestion.py`
- 持久化重启不丢:`test_persistence_sqlite.py`

2026-07-24 的完整自动门禁为后端 1147 passed / 7 skipped、评测 50 passed /
31 skipped、前端 175 passed；历史测试文件的退役与替代覆盖见
`docs/migration/2026-07-24-deleted-test-retirement.md`。

`FF_V2_IDENTIFIER_HYBRID_RETRIEVAL=true` 在既有授权知识库范围内启用型号、牌号和标准号精确候选；关闭该开关并重启 API 即恢复纯向量候选排序，不改变引用、数据源或权限范围。

**翻 feature flag / 配 seam:**`.env`(从 `.env.example` 拷)。`FF_V2_CHAT_API`/`FF_V2_TABLE_FACTS` 开路由；`FF_V2_OBSERVABILITY=true` + `FF_V2_TRACE_LINEAGE=true` 开安全父子 Trace；`FF_V2_RESTRICTED_REPLAY=true` 还要求 SQLite、可信身份绑定和根 `.env` 独有的 32 字节 Base64 `REPLAY_ENCRYPTION_KEY`；`FF_V2_QUERY_ENVELOPE_V1=true` 还要求已有 actor-owned session 和 active release。`FF_V2_GOAL_ROUTING_V1=true` 启用 QR-08 目标边界，`FF_V2_AUTHORIZED_SCOPE_GRANT=true` 才允许它签发请求级 Grant。`FF_V2_AUTHORIZED_RESOURCE_ROUTING=true` 还要求动态 KB 目录、QueryEnvelope、Goal Routing、RoutePlan 和 ScopeGrant 全部开启；它会把 knowledge Goal 直接切到多资源 Primary 检索，设为 `false` 并重启 API 即恢复单 KB Legacy 路径。release 只能由人工/CI 在仓库根运行 `python scripts/release/snapshot.py --notes "QR verification"` 生成；修改开关或 release 后必须重启 API。`EMBEDDING_API_KEY`/`GLM_API_KEY`/`DB_*`/`PERSISTENCE_BACKEND=sqlite` 激活真实组件。

**知识库请求级 Release 固定（Batch 5，2026-08-16）：**
`FF_V2_KNOWLEDGE_BASE_SNAPSHOT_PINNING=true` 后，聊天主链在 ScopeGrant 之后只读取授权 KB，
并在一个 SQLite 一致性事务中捕获活动 Release 快照。资源选择、Answer、Retrieval 和 Planner
沿同一快照工作；检索只打开该快照指定的不可变文档集合和 table-fact descriptor，不会在请求
中途再次读取 active pointer，也不会回退 `kb_default`。多 KB 任一 Release/产物失败会拒绝整次
请求；只有已经通过 Snapshot/lineage 校验后的普通查询超时或后端暂时不可读，才允许按目标记为
部分不可用。Trace 仅记录 `resource.catalog.snapshot.bound` 的 ref/hash/count，State 仅存 ArtifactRef；
KB ID、Profile、物理 collection 和事实载荷不进入普通 Trace/SSE。

该开关依赖 SQLite、`FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE`、QueryEnvelope、Goal/RoutePlan、
ScopeGrant、动态 KB 目录和授权资源路由，缺一项均拒绝启动。根 `.env` 表示本机全功能验证意图，
当前值为 `true`，但当前默认数据库的现有 KB 仍是 legacy 且没有活动 Release；因此重启 API 后，
这些 KB 的知识请求会按设计 fail closed。这不是生产切流批准。必须先逐库完成 baseline、重建
不可变索引、人工批准 Profile、构建并激活 Release。紧急回滚设该开关为 `false` 并重启 API，
恢复旧检索路径且不删除任何版本数据。

**Batch 6 实时安全与 Citation 复现（2026-08-16）：** pinning 开启时强制走 governed Document
Primary，并在打开固定索引前、ToolResult 进入 Evidence 前、最终 Citation/AnswerView 被消费前
各执行一次同一 AccessGuard。Guard 使用请求的确切登录会话和服务端冻结的 source/KB/document
关系，撤权、会话撤销、tombstone、KB/文档 emergency 或读取异常都会在首个 AnswerDelta、
Citation 和消息持久化前整次拒绝；活动 Release 的普通切换不会刷新或打断请求。chunk 必须属于
固定 DocumentIndex 的 `chunk_ids`，table-fact 必须来自固定 TableFact artifact。完整 lineage 只写
私有 `private_server_citation_catalogs`（Alembic `20260816_0026`，至少保留 360 天，update/delete
受触发器禁止），公开 SSE、Citation 与 Evidence 观测 DTO 不变。

**知识库运行态控制台:** `FF_V2_KB_RUNTIME_CONSOLE=true` 后，
`/admin/knowledge-bases` 只读取 `GET /api/admin/knowledge-bases/runtime`。
页面同时显示活动可检索 Chunk、数据库物理存储 Chunk、跨集合唯一 Chunk 和集合
角色。任务 `ready` 但只有 staging 数据时会显示“仅暂存/需处理”，不能再用绿色
“已解析”掩盖。数据库没有负责人、标签、用途等字段时显示“未配置”，绝不回退
演示数据。关闭开关并重启 API 后接口 503，旧知识库管理、RAG、日志和索引数据
不受影响。完整计数语义见 `docs/api/knowledge_base_runtime_snapshot_v1.md`。

**实体字典治理控制面:** 先执行 Alembic `20260813_0023` 迁移，再确认 SQLite、
QueryEnvelope、GoalRouting 与 ScopeGrant 依赖开启，设置
`FF_V2_ENTITY_REGISTRY_V1=true` 并重启 API；部署版 Web 同时重新构建/重启。
管理员在 `/admin/dictionaries` 维护草稿并查看确定性校验。当前字段目录为 deny-all，
所以未获 owner 批准的启用实体必须稳定显示 `LOGICAL_FIELD_NOT_APPROVED`，不得为了
发布首版临时填入物理表列或猜测 match value。

版本回滚通过管理 API 携带当前活动 release CAS 与审计原因激活历史不可变版本，只影响
后续请求。能力回滚则设置 `FF_V2_ENTITY_REGISTRY_V1=false` 并重启 API，恢复 YAML/
动态来源注册表。两种回滚都保留草稿、发布快照与审计；运营回滚不得执行删除四张状态表的
Alembic downgrade。冻结验收命令和当前未完成边界见
`docs/migration/2026-08-14-versioned-entity-registry-v1-handoff.md`。

**追一个请求:** 从 `api/chat.py` → `chat_service.run_chat_stream` 顺着 §2 的表逐函数读,每个分支都是一个 `_run_*` 函数,一眼到底。

**完整日志与 Trace:** API 启动终端中的 Uvicorn 输出只负责 HTTP 访问/异常现场，默认不落文件；
业务可观测记录由 `FF_V2_OBSERVABILITY=true` 写入根目录 `logs/query_log/`：

- `queries.jsonl`：每次请求的 route、命中数、耗时、reason codes 和 `release_id`；
- `audit.jsonl`：授权、拒绝、管理操作和受限读取审计；
- `spans.jsonl`：以 `request_id == trace_id` 关联的完整父子 Span；

运行时也可通过 `GET /api/observability/queries?limit=100`、
`GET /api/observability/queries/{request_id}`、`GET /api/observability/spans/{request_id}` 和
`GET /api/observability/audit?limit=100` 读取受角色投影后的记录。排错应先从前端/SSE 的
`request_id` 定位上述四类记录，不要用原始 query 全盘搜索或绕过审计接口导出受限内容。

**五层 Operation Snapshot 管理诊断：** 管理员可在 `/admin/traces` 选择请求，或调用
`GET /api/admin/operations/requests/{request_id}`，读取一次已记录请求的
`Query Routing -> Execution -> Evidence -> Analysis -> Delivery` 安全快照。该读取要求
`FF_V2_UI=true`、`FF_V2_OBSERVABILITY=true` 和真实管理员登录会话；部署 API Key 单独使用
不能访问。快照只聚合已存在的 Query Log、Audit、Span 和 Evidence
安全投影，不返回原始 Query、答案、SQL、Prompt、客户行、凭证或自由 metadata，也不会触发
检索、数据库工具、模型、Replay 解密或生产写入。

页面优先显示 `primary`/`legacy` 权威性和 `complete`/`partial`/`legacy_only`
状态。401/403 显示权限状态；历史记录缺失、安全 404、服务关闭/不可用 503 或网络失败时，
才显式回退到 `Legacy QueryLog 推导视图`，其时间分配不代表真实五层状态。当前本地 `.env`
的两个依赖开关均为 `true`，示例配置均为 `false`；本能力没有新增专用开关。代码或开关变化后
必须重启 API，非 Vite 热更新部署还需重新构建/重启 Web。优先回滚方式是撤销前端消费或取消
operations router 注册；紧急情况下可关闭任一依赖开关并重启 API，但会同时影响对应的管理端
或可观测能力。回滚不删除 Trace/Evidence/Audit 数据，也不改变聊天、SSE 或 Citation 合同。
完整合同与验收结果见 `docs/api/operation_snapshot_v1.md` 和
`docs/migration/2026-08-10-operation-snapshot-v1-handoff.md`。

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
| 五层 Operation Snapshot 管理诊断 | `app/domain/observability/operation_snapshot.py` + `app/application/operation_snapshot_service.py` + `app/api/operations.py` |
| 受限回放加密、读取授权与审计 | `app/domain/observability/replay.py` + `app/application/replay_service.py` + `app/infrastructure/persistence/sqlite_replay_store.py` |
| QueryEnvelope 可信入口、版本冻结和旧链适配 | `app/application/query_envelope_service.py` + `app/application/runtime_snapshot_provider.py` + `app/application/legacy_chat_ingress_adapter.py` |
| Goal 候选、确定性解析与请求级授权范围 | `app/application/goal_routing_service.py` + `app/application/authorized_scope_service.py` + `app/domain/query_routing/scope_grant.py` |
| 实体字典 API、发布、版本运行时与 Execution 逻辑过滤 | `app/api/entity_registry.py` + `app/application/entity_registry_service.py` + `app/application/versioned_scope_registry_provider.py` + `app/application/entity_execution_filter_compiler.py` + `app/infrastructure/persistence/sqlite_entity_registry_store.py` |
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

## Execution → Evidence v1 分阶段迁移（EE-01～EE-13）

当前权威回答链尚未切换。第一阶段先冻结现有 RAG、DB、Analytics、复合执行、权限、Citation 与单次记忆行为，并建立版本化的 `AgentRunState v1`、`ExecutionResultBatch v1`、`ToolResultEnvelope v1` 合同。现有执行器返回值通过纯 Adapter 产生标准安全投影；Adapter 不重查数据、不重算业务指标，也不重读会话记忆。EE-05 进一步让当前 Service 调度器通过框架中立 `OrchestrationRuntime` 执行，并直接产生经 fail-closed 校验的正式 Batch。

```text
同一次已授权执行结果
├─ LegacySafeProjection → 当前权威回答链
└─ typed payload v1 → EvidenceIngressPort（EE-06）→ EvidenceCandidate v1[]
   └─ Admission/Provenance/Freshness（EE-07）→ GovernedEvidenceItem v1[]
      └─ Dedup/Conflict/Coverage（EE-08）→ GovernedEvidenceBundle v1 revision
         └─ Sufficiency/NextAction（EE-09）
            ├─ sufficient/refused/limited → Analysis handoff 或终止
            └─ bounded Delta（最多一次）→ 新 Plan/Batch/Bundle revision
```

EE-01～EE-09 只建立可验证边界，不安装 LangGraph、不启用第二条编排主链、不连接客户生产库，也不新增 `.env` 运行时能力开关。EE-05 的幂等 replay 是受 TTL、容量、ScopeGrant expiry 和 AgentRun 主动释放约束的请求级内存缓存，不读取会话历史，也不构成第二套记忆。Execution 调用前必须绑定完整的请求级 ScopeGrant；角色名只能用于调用既有服务，不能替代 capability/source/entity/KB/document/行列策略的授权证明。兼容范围和切换 Gate 见 `docs/migration/execution_evidence_compatibility_ledger.md`。

EE-01 的冻结基线不是演示数据。`execution_evidence_frozen_eval_v1.jsonl` 具有固定 SHA-256、严格字段/枚举、安全值检查和真实 `guard_nodeids`；`scripts/quality/run_execution_evidence_baseline.py` 会运行全部关联行为测试。清单仅保留 ASCII 语义形态和安全 Projection，不保存用户原话或客户数据；离线 promotion 仍使用同一个 `assert_isolated` 执行精确/归一化/Jaccard `0.8` 隔离。

EE-02 的 State 是控制状态而不是数据仓库：只保存 ref/hash/revision、生命周期、预算、轮次、下一动作和安全错误引用。Execution Result 的 payload 必须使用鉴别联合，条数与内容 hash 交叉验证；PolicyProof、来源、数据版本、freshness、执行指标和安全错误必须随结果保留。旧执行器暂时无法计算过滤/脱敏数量时必须保留为未知并输出 limitation，不能伪造为 0。Batch 的状态和 dependency/budget/failure/content summary 均由结果推导并在入口再次校验。

EE-03 把授权检查推进到每次工具调用之前。绑定时核对 request/actor/workspace、三类 registry/data-profile/source-binding 版本、RoutePlan/ExecutionPlan hash 和全部资源集合；绑定后不允许换 Grant。调用时再次核对计划 hash、精确节点、Grant 到期时间，并要求运行时选定的 source/entity/KB/document/attachment 同时落在 Grant 与该节点的更小范围内。用户没有指定 KB/文档时使用启用注册表的服务器授权默认集合，不把“未指定”误解成空授权。当前 RAG 不能落实 document/attachment 级过滤，因此这类调用在检索前明确拒绝，不能退化成全 KB 检索。

EE-04 只做同一次结果的安全翻译：`DbResultDTO -> business_records.v1`、`StructuredAnalysisResult -> aggregate_metrics.v1`、`EvidencePack -> document_excerpts.v1`。DB 行列不一致、Analytics 指标/单位未注册或 RAG 返回其他 KB 时直接拒绝；Adapter 不重查、不重算、不重新读取会话记忆。文档摘录保留 `table_fact/chunk` 来源类型，Analytics 保留空值原因。旧 RAG、typed RAG 和 DB Citation 统一由 `domain/evidence/citation_mapper.py` 产生安全 Projection，`chat_service` 不再二次映射 DB 引用；现有 SSE `CitationItem` 字段和顺序不变。

EE-06 建立 Evidence 唯一收货口。`EvidenceAssembler.ingest()` 只接收 `ExecutionResultBatch v1` 与不可变 `EvidenceIngressContext v1`，先重验 Batch，再精确核对 request/plan/ScopeGrant/runtime/revision/hash。Normalizer Registry 只按 payload family 与 schema version 分派，不看 tool、provider、客户或调度框架；输出仅为保留权限、来源、时间和 requirement 绑定的 `EvidenceCandidate v1`。候选项尚未通过接收门，也不声明覆盖或充分性；EE-07 才决定接收/Freshness/Provenance，EE-08 才负责去重、冲突、覆盖率和 Bundle revision。Evidence 层没有数据库、向量库、LLM、执行器或第二次记忆依赖。

EE-08 对 EE-07 已接收 item 依次执行语义去重、保守可比性/冲突判断和精确 Requirement Coverage，再封口为不可变 `GovernedEvidenceBundle v1`。完全重复投递只计一次；不同 provenance 的相同值保留为独立佐证。不同单位、期间、subject、record 或文档 locator 不会误报冲突。Coverage 必须精确匹配 requirement/kind/subject，冲突、unknown freshness limitation、去重后数量不足或仅有 mismatched item 都不能标记 `covered`。新 Bundle revision 只引用父 revision 的 ID/hash，不修改旧快照；本批不判断 sufficiency、不生成 Delta、不调用任何数据源。完整合同见 `docs/api/evidence_bundle_v1.md`。

EE-09 在 Bundle 后执行确定性 Sufficiency Judge。充分则交给下一层，授权/hash/运行配置不一致则拒绝，证据不足且仍有预算时只生成一个中立 `EvidenceRequirementDelta v1`。Delta 不指定 SQL、工具或 provider；Execution 只能从父计划选择不扩权的最小子图，并用成功结果 hash 证明可复用依赖。同一确定性调用不重复执行，整个请求最多一轮 Delta；第二轮无 EvidenceGain 立即带限制停止。跨轮 Bundle 是累积不可变 revision，因此第一次已接收证据不会在第二轮丢失。当前 `ExecutionEvidenceOrchestrator` 只依赖中立 `OrchestrationRuntime`，未来迁移 LangGraph 时不改变 Sufficiency/Delta/Evidence 合同。完整合同见 `docs/api/evidence_sufficiency_delta_v1.md`。

EE-10 把上述非权威编排 seam 接入可选真实 Trace。工具 Span 直接使用 ToolResult 的真实 execution metrics；Batch、Normalization、Admission、Coverage、Sufficiency、Delta planning 与 Analysis handoff 都按真实调用边界记录。复合 DAG 保留多父依赖，Delta 可回连上一轮复用的成功依赖；Graph View 由后端计算每轮窗口和 critical path，前端不能估算。普通 `spans.jsonl` 只含安全 ref/hash/count/reason/budget；完整授权资源 ID 投影只有明确授权后才能进入 AES-GCM Restricted Replay v4，且每次读取继续强制能力、用途、TTL 和 Audit。Trace sink 故障不会改变旧答案或新合同结果。完整合同见 `docs/api/trace_lineage_v1.md`。

EE-07 为每个候选项执行数据分类、ScopeGrant 到期、policy snapshot、Provenance 与 Freshness 接收判断，并产生一个确定性 decision 和一个不含业务 payload 的 Audit。业务记录/指标的 unknown freshness 默认拒绝；文档 unknown freshness 保留为 `accepted_with_limitation`，同时明确 `FRESHNESS_UNKNOWN_NOT_COVERED`，不会因为没有数据库式 cutoff 消失，也不会冒充已覆盖。restricted 内联内容不能进入普通 Evidence 下游。EE-07 仍不执行去重、冲突、coverage 或 sufficiency。
# Markdown 结构化摄取（2026-07-22）

Markdown 默认旧路径会把整篇文件作为一个 `paragraph`，只在嵌入保护阶段做
字符级兜底切分。`FF_V2_MARKDOWN_STRUCTURAL_INGESTION=true` 后，Parser Router
会在 `TextParser` 之前选择结构化 Markdown Parser；它识别标题层级、正文、
列表、引用、代码围栏和表格，并保留行号范围。Retrieval Chunker 随后在同一
标题路径内按预算合并，给每个子块重复标题上下文；代码按行、表格按行拆分，
普通文本才使用受限重叠。该能力只位于摄取/检索边界，不读取会话记忆、客户
数据库或生成答案。

开关只影响后续摄取。历史 Markdown 必须执行“重新处理”或重新上传，旧向量
不会在查询时动态改写。关闭开关并重启 API 即恢复旧 `TextParser` 与旧切片器；
目标字符数和重叠字符数由根 `.env` 的 `MARKDOWN_CHUNK_TARGET_CHARS`、
`MARKDOWN_CHUNK_OVERLAP_CHARS` 调整。

# PDF 页眉页脚噪声治理（2026-07-28）

`FF_V2_PDF_LAYOUT_NOISE_FILTER=true` 时，`PdfTextParser` 在切片之前保留
PyMuPDF 行坐标，并通过可替换的 `PdfLayoutNoiseFilter` 清理版面噪声。当前
实现只删除位于页面上下 10% 边缘、至少跨 3 页且覆盖一半文档页面的重复文本，
以及边缘区域的独立页码；单次出现的页眉候选、正文区域的重复表头和短文档标题
全部保留。若过滤结果意外为空，解析器记录告警并保留原文本，避免生成空索引。

该开关同时作用于普通 `PdfTextParser` 和 `AdvancedPdfParser` 的文本优先阶段，
不改变 `ParsedDocument`、Citation 或 SSE 契约。关闭开关即回滚旧解析行为。
历史 PDF 已经包含污染向量，启用并重启 API 后仍必须点击文件“重新处理”以替换
旧切片和向量；实现和回滚细节见
[`2026-07-28-pdf-layout-noise-governance-v1.md`](../decisions/2026-07-28-pdf-layout-noise-governance-v1.md)。

# Routing Directive（AN-05，2026-07-24）
`FF_V2_ANALYSIS_DIRECTIVE_V1=true` 后，Routing 在不修改冻结
`RoutePlan v1` 的前提下发布邻接的 `AnalysisDirectiveDecision v1` 与请求内
`AnalysisDirective v1`。Directive 固定分析类型、受治理对象、维度选择策略、
时间范围、输出形态、完整性策略和预算引用；它不读取 Evidence、不调用数据源或
模型。正式 decision 为 `clarify` 或 `rejected` 时禁止降级到旧推断。

通用比较请求使用 `shared_available` 维度策略，Analysis 只能在已准入的类型化
Evidence 中求所有请求对象的共同维度，不得添加对象、重新解析原始问题或发起
隐藏检索。旧 Routing 没有产生 decision 时才允许使用明确标记的
`legacy_fallback`。管理员页面同时展示 Directive 来源、对象、维度策略、
Evidence 实际维度、缺失项和最终验证结果，用于区分 Routing、Evidence 与
Analysis 缺口。

未来 LangGraph 节点只包装现有框架无关服务。checkpoint 只保存
`analysis-directive-state.v1` 的 ref/hash/count/reason 安全投影，完整
Directive 和 Evidence 仍停留在请求内受控制品边界。关闭
`FF_V2_ANALYSIS_DIRECTIVE_V1` 并重启 API 即恢复 AN-04 的显式兼容 fallback；
Legacy 答案、引用、SSE、RoutePlan 和数据控制均不改变。详细合同与架构审计见
`docs/api/analysis_directive_v1.md` 和
`docs/architecture/current_runtime_architecture_2026-07-24.md`。

# Evidence → Analysis Handoff v2 seam（EA-01/EA-02，2026-07-26）

EA-01 发布了自校验的 `AnalysisHandoffRequestV2`、Decision、Result 和 refs-only
State Projection。Request 必须同时绑定 Evidence Bundle、Sufficiency Decision、
Routing `AnalysisDirectiveDecision`、Directive 和预算；Result 使用完整 Handoff
Request ArtifactRef，不再依赖无法独立解析的裸 `request_hash`。

EA-02 发布三个尚未注册到主链的纯组件：

- `AnalysisHandoffServiceV2`：确定性生成 Handoff Decision、可选
  `AnalysisInputV1` 和自校验 Result；
- `project_analysis_handoff_state_v2`：仅投影生命周期、NextAction、ArtifactRef
  与安全 reason code，完整 Evidence/Directive/AnalysisInput 不进入普通
  checkpoint；
- `ExecutionEvidenceAnalysisAdapterV2`：把当前 Execution/Evidence 结果与调用方
  已提供的 Routing Decision 转成 V2 Request。适配器不能自行创建、重写或扩大
  Routing 授权。

EA-02 的框架无关组件可由后续主链注册；当前文档 RAG 主路径使用版本化
Analysis Directive、Evidence 和 Delivery 合同，不保留被动对比观察器。

# D5 Answer View SSE 与刷新恢复（2026-07-27）

`FF_V2_DELIVERY_VIEW_SSE_V1=true` 时，同一次既有授权执行产生并完成
Evidence、Analysis 与 D3 Delivery 投影后，请求级
`DeliveryViewCollectorV1` 接收最终 `AnswerViewModelV1`。它不访问数据库、
向量库、工具或会话记忆，也不重新运行 Analysis；未来 LangGraph 迁移只需让
`delivery_node` 调用相同的消费端口。

SSE 保留原 `answer_delta/table/citations` 作为旧客户端兼容输出，并在 `done`
之前最多发布一个权威 `answer_view`。相同 `content_hash` 的重复投递幂等；同一
请求出现不同 hash 时 fail closed。复合执行尚未形成统一闭合视图时，不会用某个
子结果冒充最终答案，而是发出 `delivery_view_unavailable` warning 并保留完整旧
答案。

服务端消息存储在存在最终视图时写入
`message-structured-result.v2`；历史 V1 table 继续可读。前端 live SSE 与
session history 都把同一个 `AnswerViewModelV1` 交给
`AnswerViewRenderer`，刷新时不重跑 Delivery，也不从 Markdown、旧表格或
Citation 文本重建结构。完整持久化合同见
`docs/api/message_structured_result_v2.md`。

该能力强制依赖 `FF_V2_DELIVERY_VIEW_MODEL_V1=true`，并继承
Analysis Directive 与 Observability 依赖。当前安全模板保持
关闭；部署时必须同步完整环境配置并重启 API。设置
`FF_V2_DELIVERY_VIEW_SSE_V1=false` 后重启即可回滚到原 SSE/消息写入路径，已有
V1/V2 历史读取、授权、Evidence 验证、Query Log 和 Citation 单一映射均不受
影响。

# D6 统一 ReportSnapshot 与四格式导出（2026-07-27）

## 受治理报表叙事（2026-08-12）

本地验证环境启用 `FF_V2_GOVERNED_REPORT_NARRATIVES_V1=true`。真实数据流为：

```text
VerifiedAnalysisSnapshotV2
  -> DeliveryPlanV1 key_findings/summary binding
  -> AnswerViewModelV1 FindingItem/SummaryBlock
  -> ReportNarrativeSnapshotV1
  -> ReportRenderModel
  -> HTML/PDF/XLSX/CSV
```

投影只复制既有已验证文字，并保留 Claim/Citation/Evidence/Data View 身份。它不访问
数据库、向量库、模型或会话，不按关键词猜测业务含义。无法唯一绑定数据视图的
Finding 只进入执行摘要；关闭开关并重启后恢复原单段叙事路径。

真实触发条件来自 Routing 产出的 Analysis Directive：`analysis_kind=report` 或
`requested_output_shapes` 包含 `report` 时，Delivery 使用 artifact surface 生成带报告
Artifact 的 Answer View；聊天入口只在该 Artifact 存在时调用
`ReportService.save_from_answer_view()`。普通 chat surface 不会落报表快照。

Answer View 中的报告 Artifact 在保存期间保持 `pending`。只有持久化成功后才会
发布为 `ready`，并将 `snapshot_ref` 替换为真实 report ID 与 content hash；
HTML/XLSX/CSV 随本能力开放，PDF 还必须满足 `FF_V2_REPORT_PDF=true`。持久化失败
仅将报告交付降级为 `DELIVERY_REPORT_PERSISTENCE_FAILED` 并记录审计，已成功生成的
兼容文本答案不受影响。同一确定性 report ID 的重复请求仅在 content hash 相同时
幂等复用，hash 不同则 fail closed。
该终态转换由应用层 `ReportDeliveryFinalizerV1` 负责，API 仅传入认证 actor 并发布
其返回值；Delivery span 记录最终发布的 Answer View hash。数据库并发唯一键冲突会
统一转换为可回读的领域冲突，同 hash 复用，不同 hash 记录
`DELIVERY_REPORT_IDENTITY_CONFLICT`。

D6 在 Delivery 与既有报告系统之间增加
`ReportDeliverySnapshotProjectorPort`。`ReportDeliverySnapshotProjectorV1`
只消费最终 `AnswerViewModelV1`，不访问数据库、向量库、工具、Artifact 内容或
会话记忆。表格若只是截断预览会直接拒绝投影，不会在报告层补查；脱敏、冲突和缺失
状态沿用 Answer View 的安全展示值。

`ReportDeliveryExportServiceV1` 对每个请求只投影一次 `ReportSnapshot`、只构建
一次 `ReportRenderModel`，HTML、PDF、XLSX、CSV 全部读取这两个不可变对象。
每个格式携带相同 `snapshot_content_hash` 与 `render_input_hash`。正式 HTML/PDF
渲染完整冻结表格并重复打印表头；网页预览仍保持原有 10 行明细边界；XLSX 保留
冻结表头、格式和来源 Sheet；CSV 使用 UTF-8 BOM 与稳定中文字段。

D6 的基础导出服务仍保持可注入接缝；本批受治理叙事已在默认关闭的
`FF_V2_GOVERNED_REPORT_NARRATIVES_V1` 后接入真实 Answer View 报告 Artifact 持久化
边界，并注入认证 actor。现有报告 API、ownership-first 权限、下载审计和 Legacy
输出不变。
完整合同见 `docs/api/report_delivery_snapshot_v1.md`。

# 文档 RAG 五层 Primary 第一批（2026-07-31）

`FF_V2_DOCUMENT_RAG_PRIMARY_V1=true` 后，只有 `doc` 路由进入第一批权威链：

```text
QueryEnvelope / ContextPacket / RoutePlan / ScopeGrant
  -> Authorized Resource Routing
  -> 单次 AnswerService 检索
  -> ExecutionResultBatch
  -> GovernedEvidenceBundle + SufficiencyDecision
  -> Verified Analysis
  -> AnswerViewModelV1
  -> answer_view + 同视图兼容文本/引用
```

`db`、`hybrid` 和 `business` 路由继续使用各自现有主路径；本节只定义文档问答的
权威交付边界，不引入比较或旁路观察链。

真实检索只执行一轮，每个选中知识库最多检索一次，Primary 不发起第二轮。单知识库
结果形成一个 Execution node；自动资源路由选择多个知识库时，已返回的 EvidencePack
按知识库拆成同一 batch 内的多个 node，并保留每个 item 的 `kb_id` 与
`index_version`。拆分过程不访问向量库、文档库或会话记忆。
Primary Trace 使用 `document-rag-primary.v1` 作为编排运行时。

Analysis 必须得到 `verified` 或 `verified_with_limitations`，Delivery 必须闭合为唯一
`AnswerViewModelV1`。旧客户端需要的 `answer_delta` 和 `CitationsEvent` 由同一个
View/Citation Catalog 确定性投影；前端继续优先渲染 `answer_view`，服务端消息恢复
保存同一模型。授权上下文缺失、未版本化来源、Evidence 不充分、Claim 未验证、
Citation 类型非法或 Delivery 未闭合时，系统返回
`document_rag_primary_*` 错误，不生成旧链自由文本。

资源目录的活动版本解析失败时，路由返回安全的
`RESOURCE_ROUTING_INDEX_VERSION_UNAVAILABLE`，不会把存储异常或连接信息暴露给客户端。
若已选资源只有部分检索失败，系统保留其余证据并在 `EvidencePack` 中记录失败资源；若
全部资源失败，`AnswerService` 抛出稳定的
`AUTHORIZED_RESOURCE_RETRIEVAL_UNAVAILABLE`，Trace 和 Query Log 只记录错误类型与失败数量。
SSE 发送安全 `ErrorEvent` 后仍发送终止 `DoneEvent`；前端以最后一个 ErrorEvent 为准，
把本次请求显示为失败并展示安全说明，不再误报“请求已完成但后端未返回答案内容”。

本地 `.env` 当前将该开关设为 `true`；`.env.example` 与
`application.example.yaml` 保持 `false`。启动门禁要求 QueryEnvelope、RoutePlan、
ScopeGrant、动态知识库目录、授权资源路由、Execution/Evidence、AnalysisDirective、
Analysis、Delivery View/SSE、SQLite、Observability 与 Trace 全部可用。

回滚时只设置 `FF_V2_DOCUMENT_RAG_PRIMARY_V1=false` 并重启 API。关闭后文档路由恢复
旧答案生成和旧引用路径；索引、消息、Trace 和新合同不删除。该回滚开关
不能绕过 RBAC、授权资源选择、行列策略、只读约束或 Evidence 验证。

第一批明确不接管经营查询、混合检索、归因分析、报告生成或写回审批，这些能力继续
使用原路径，等待各自合同和门禁完成后再分批接管。

# LangGraph-ready 五层运行时基础（2026-07-31）

当前新增的是框架中立基础，不是 LangGraph 主链接线：

```text
AgentRunStateV2
  -> FiveLayerRuntime（五层 Macro）
       -> Execution node
            -> PlanExecutor（唯一 capability Micro DAG）
  -> RequestScopedArtifactResolver
```

`AgentRunStateV2` 只保存 ArtifactRef、hash、revision、lifecycle、next action、
预算和安全错误。完整 Query、历史消息、SQL、Tool Result、Evidence、Analysis、
Delivery 正文和 SSE DTO 都留在 Resolver 管理的请求级 Artifact 中。每个节点必须
先保存完整 Artifact 并取得经过校验的 ref，再提交 State Patch；不能让 State 指向
尚未成功保存的输出。

`CurrentFiveLayerRuntime` 按 next action 调度
Query Routing、Execution、Evidence、Analysis、Delivery，以及受控
persist/emit 节点。它不调度工具 DAG；工具依赖、并发、预算、超时、重试和取消仍
只由 Execution 内的 `PlanExecutor` 管理。一次 AgentRun 最多使用一次 bounded
Delta/Replan。

当前 Resolver 是带 TTL 和容量上限的进程内实现，不是 Durable Artifact Store。
API 重启、Resolver release、ScopeGrant 过期或 RuntimeRef 变化后均不支持从 State
恢复；不得仅因未来接入 Checkpointer 就宣称具备 durable execution。恢复不能刷新
授权、扩大 scope 或跨 release/profile/policy 偷换运行时。

本批没有声明 LangGraph/LangChain 依赖，没有 StateGraph Adapter、Checkpointer、
Container/ChatService 接线或新 Feature Flag，也不改变 Document RAG Primary 和
其他现有路径。正式接入前必须先完成真实五层 Node、受治理 Durable Artifact Store
决策、refs-only checkpoint 测试和独立 runtime selector 开关。

完整合同、决策和交接见：

- `docs/api/agent_run_state_v2.md`
- `docs/decisions/2026-07-31-langgraph-ready-runtime-foundation-v1.md`
- `docs/migration/2026-07-31-langgraph-ready-runtime-foundation-handoff.md`

# Query Understanding Brain v1（2026-08-13）

本地验证环境启用 `FF_V2_QUERY_UNDERSTANDING_BRAIN_V1=true`。该开关强制依赖
`FF_V2_QUERY_ENVELOPE_V1=true` 与 `FF_V2_GOAL_ROUTING_V1=true`；任一依赖缺失，
或专用 GLM provider 未构造成功时，Container 启动即 fail closed，不会静默切换到回答模型。

真实运行边界为：

```text
QueryEnvelope / 单次共享 ContextPacket
  -> 专用 GLM-5.1 语义理解（只输出 UnderstandingCandidate）
  -> 确定性标识符、时间和授权事实覆盖模型候选
  -> 纯 QueryHandlingPolicy 七种受控处置
  -> 既有 RoutePlan v1 / LegacyExecutionIntentAdapter
```

模型只判断用户目标、候选实体/时间、目标依赖和交付形状；不能输出 SQL、物理表、
连接器、权限、工具参数或执行结论。严格 JSON/Schema、置信度、注册 Goal、DAG、必填槽、
授权和现有执行适配器中的任一门禁失败，均不会进入业务工具。确定性订单号、显式知识范围、
相对时间和授权结果继续高于模型输出。

首阶段六类映射如下：闲聊/公开常识 → `conversation.social_reply`；企业内部知识 →
`knowledge.question_answer`；业务记录查询 → `business.order.lookup`；描述性分析 →
`business.descriptive_analysis`；比较分析 → `business.comparison`；报告交付 →
`delivery.report_request`。因果解释目前只被理解为 `causal_explanation`，没有注册执行 Goal，
必须返回能力暂不支持，不能伪装成描述分析。

策略只产生七种 action：`route`、`route_composite`、`governed_plan`、`unsupported`、
`clarify`、`reject`、`direct_answer_no_tools`。普通闲聊和公开常识走最后一种，只调用普通
回答 Generator；数据库、知识检索、业务分析和外部工具均为禁止依赖。歧义请求每轮只展示
一个安全问题，但 RoutePlan/PendingRouteState 仍保存完整剩余缺失项，最多支持三轮续跑。

专用本地配置为 `glm-5.1`、temperature `0.0`、thinking `disabled`、JSON object、
max tokens `1024`、timeout `45s`、retry `0`。不重试是生产延迟边界；真实冒烟观察到连续
调用可能偶发 45 秒 provider timeout，超时会安全闭锁为不执行，不能用隐藏重试掩盖。

配置变化必须重启 API。回滚时将根 `.env` 的
`FF_V2_QUERY_UNDERSTANDING_BRAIN_V1=false` 后重启，即恢复旧共享模型理解器；RoutePlan、
SSE、Execution、Evidence、Analysis 和 Delivery 合同不变。`.env.example` 与
`application.example.yaml` 始终保持安全默认 `false`。

冻结处置合同见 `tests/evaluation/query_understanding_cases_v1.jsonl`；真实 GLM 冒烟使用
`scripts/smoke/query_understanding_brain_v1.py`，只输出 case ID、action、Goal、reason、
延迟和状态。它不打印 query、密钥或 provider 原始响应，也不恢复已删除的 Shadow、
Comparison、Canary 或模型实验平台。

# 知识库 Release 原子切换与 legacy baseline（Batch 4，2026-08-16）

Batch 4 建立的是离线控制面，不接 Container、聊天、检索或真实请求流量。

完整 Release 的切换链为：

```text
ready KnowledgeBaseRelease
  -> Batch 3 validator 重开不可变物理产物
  -> BEGIN IMMEDIATE 重读 KB / 五类引用 / manifest / Document / Revision
  -> expected active pointer + expected row_version CAS
  -> pointer + migration state + row_version + ActivationEvent + safe audit 原子提交
```

两个并发候选最多一个成功。失败不会留下孤立事件、审计或部分指针更新。回滚复用同一条
链，只是把目标换成已有成功激活历史的 ready Release；它仍会重验当前授权、tombstone、
emergency 和产物完整性，不会修改历史 Release。请求自报的 actor ID 不是权限证明，应用服务
要求可信 action-aware authorizer 后才会读取 Release 或验证产物。

旧知识库内容导入使用两步命令：先逐库只读 `validate` 生成带 `plan_hash` 的计划，再由人工审阅
后显式 `apply`。apply 只落 Document、Revision 1 和 ContentVersion 1，保留期至少 360 天；不
复制旧向量/TableFact，不生成画像或 Release，不移动活动指针，也不把 KB 标成 release-v1。
源 job、raw hash、KB row version 或部分 v1 lineage 发生任何漂移时整库拒绝。没有自动写全部
知识库的模式。已经完整提交的 exact plan 重放是例外：系统精确回读已冻结的 ContentVersion、
Document 和 Revision 后返回原结果，不要求后续仍在演进的 legacy raw 保持不变。

实际索引/ProfileIndex 产物在 SQLite 写事务前重开，因为文件系统与数据库无法组成一个事务；
控制面依赖内容寻址、publish-if-absent 存储保证物理产物不可变，并在事务内再次验证全部数据库
绑定与可变安全状态。运维不得绕过不可变发布器改写候选产物。

2026-08-16 的本地只读审计显示：`PP`、`xlsx`、`xls和xlsx`、`知识库` 仅具备内容基线候选
资格；`kb1`、`pdf` 因原文/job/hash 漂移阻断；`smoke`、`word` 已删除且为空。所有库仍缺
可验证的 v1 索引产物和人工批准画像，因此当前没有任何真实 KB 可组成或激活完整 Release。
逐库证据见 `docs/migration/2026-08-16-knowledge-base-baseline-eligibility.md`。

# 知识库保留、GC 候选与恢复（Batch 7B，2026-08-16）

Batch 7B 冻结 360 天保留策略和 RPO 24 小时 / RTO 4 小时恢复合同。GC 默认只做 dry-run；
执行前会在临时计划对应的数据库事务中重验完整 Release binding、活动状态、请求保留窗口、
未完成任务以及 Release、Activation、Evidence、私有 Citation 等引用。当前没有生产硬删除
collector，所有回执都结构化固定为 `physical_deletion_performed=false`。真正硬删必须经过后续
GC reservation/fence Gate，不能把候选或 collector 零删除确认当作已清理。

备份集合、恢复顺序、完整性/Alembic/活动 Release/私有 Citation replay 检查和演练记录模板见
[`docs/runbooks/knowledge_base_backup_recovery_v1.md`](../runbooks/knowledge_base_backup_recovery_v1.md)。

# 授权语义自动选库与跨库融合（功能实现，2026-08-18）

## 部门授权后的可运行知识库与请求级 Release 固定（2026-08-20）

普通聊天不使用前端 `kb_id/resource_ids/collection_name` 决定知识库范围。当前主链顺序为：

```text
QueryEnvelope
  -> Department / Organization QUERY Grants 生成 ScopeGrant
  -> EligibleKnowledgeBaseResolver 只在 ScopeGrant 内检查治理状态、Active Release、lineage 与 artifact
  -> RetrievalTargets = 全部 Eligible KB（kb_id 稳定排序、去重、最多 10）
  -> AuthorizedKnowledgeBaseSnapshotService 只固定精确 targets
  -> 后续 Execution
```

PENDING、SPLIT_REQUIRED、EXCLUDED、emergency、无 ready Active Release 或普通 artifact 不可用的 KB
仍可保留在授权 Scope 中，但不进入本次 targets；单个此类 KB 不拖垮整单。零 Eligible 时不调用生成
模型；超过 10 个 targets 明确拒绝，不静默截断。Snapshot 必须与 targets 完全一致且仍是 ScopeGrant
子集；不同 KB 可以固定不同 ProfileIndexVersion。授权/会话撤销、lineage 或 artifact binding 错绑在
Snapshot 前后均 fail closed。`FF_V2_KNOWLEDGE_BASE_SNAPSHOT_PINNING=true` 是本地主链开关；example
配置仍为 `false`，修改后必须重启 API。

仓库另有一条默认关闭的语义自动选库实现；它复用现有聊天入口，不是 Shadow、Comparison、
Canary 或第二条 RAG 管线。当前 `all_authorized` 普通主链不调用它：

```text
QueryEnvelope / RoutePlan / AuthorizedScopeGrant
  -> 请求级 AuthorizedKnowledgeBaseCatalogSnapshot
  -> 同一 ready ProfileIndex 中的人工批准安全画像
  -> 授权/scoped 子集内语义召回（最多 3）
  -> 多候选时一次结构化重排
  -> AuthorizedResourceSelector 生成唯一 ResourceSelectionPlan
  -> AnswerService 按固定 SnapshotRef 并行检索（并发最多 3）
  -> 库内 rank 的 RRF(k=60)
  -> 一个 EvidencePack / 一个 canonical Citation 映射
  -> 现有 ResourceSelectionTrace / SSE / ChatEvidencePanel
```

普通 `all_authorized` 主链的 Execution 不做语义 Top3 截断：1–10 个精确 RetrievalTargets 全部进入
同一请求队列，线程池最大并发为 3，完成顺序不改变后续证据顺序。每个任务只打开自己的
`KnowledgeBaseSnapshotRef`；执行前和全部目标返回后分别重验当前会话、角色、部门、QUERY Grant、
emergency 与精确 source/document 绑定。第二次复核必须先于 RRF 和生成模型。

Profile 语义索引只含逻辑 KB/Profile ID 与 hash、名称、描述、路由词、业务域和实体类型；不含知识
正文、ACL 细节、物理 collection/backend ref、数据库 URL 或凭据。运行时必须重开请求固定的同一
`profile_index_version_id`，并逐项匹配 Snapshot 中的 `(kb_id, profile_version_id)`。语义召回的
allowlist 来自当前 ScopeGrant；`scoped` 还要先与用户显式 ID 求交，并把同一个交集同时交给语义
召回和最终 selector。未授权或 scoped 之外的 Profile 不能进入重排、检索或普通 Trace。

零候选产生 typed `no_candidate`；单候选不调用模型；多候选只调用一次专用结构化重排器。模型
只能返回候选集内 KB、0–1 confidence、有限 matched needs 和受控 reason codes。Profile artifact、
embedding provider、重排模型或严格 JSON 校验任一不可用时整次语义选择 fail closed，不在 flag-on
路径静默退回词法排序。

选中的每个 KB 只消费请求固定的 Release/Snapshot 引用。目标结果明确区分 `SUCCESS`、`NO_HIT`
和受控的普通运行失败。只有带有效 Evidence 的 `SUCCESS` 进入一次全局 RRF；`NO_HIT` 只计入
已检索范围，不算失败，也不进入 RRF。跨库融合只比较各库从 1 开始的本地
rank，不比较不同索引的 cosine/raw score；Evidence 去重身份保留 KB、Release、内容/索引版本、
Document/Revision、source kind、chunk/fact 与 content hash。

普通检索超时、向量查询后端暂时不可用或受控读取失败允许部分成功；回答只追加一次通用“部分知识源
暂时不可用”限制，不公开失败知识库、内部异常或物理引用。会话/用户/角色/能力/部门/Grant 撤销、
emergency、Scope/Target/Snapshot/Release/lineage/artifact/Citation 错绑，以及任何未分类异常，仍在
生成和 Citation 前整单 fail closed。全部普通失败、全部 `NO_HIT`，或剩余可用目标均 `NO_HIT` 时均
不调用生成模型。成功证据仍只产生一个 EvidencePack，并由已有 Evidence 生成唯一 Citation 投影，
前端不二次拼装。

公共事件没有新增字段。已有 `ResourceSelectionTrace` 已能安全展示 selected/searched/hit/failed
状态、已授权资源名称、有限计数和原因码；Vue 对话设置默认“自动选择（推荐）”，并保留 scoped 与
all-authorized 高级范围。公开投影不包含隐藏候选、Profile hash、Release/artifact lineage、物理引用、
URL、token 或客户正文。

开关为 `FF_V2_KNOWLEDGE_BASE_SEMANTIC_ROUTING_V1`，代码默认、仓库 `.env` 与 example 面均为
`false`；`application.local.yaml` 的 `true` 只是本地审计意图镜像，不会单独启用。启用前必须同时
具备 authorized resource routing、KB Release pipeline、request snapshot pinning、ready 共享语义
ProfileIndex、匹配的 embedding provider 和专用结构化重排 provider。Container 在启动时固定这些
依赖，修改配置后必须重启 API。关闭开关并重启会恢复原词法资源选择，ScopeGrant、Evidence、
Citation 和 SSE 合同不变。

当前状态是“功能实现、默认关闭、未生产切流”。开发验证只使用两个合成 approved
Profile/Release/Snapshot 和 fake provider；第二个真实 KB、真实模型校准、回滚/撤权/故障演练、
Shadow/Canary、压力测试、全量冻结评测和生产发布 Gate 均属于后续独立计划。完整决策见
[`docs/decisions/2026-08-18-authorized-semantic-kb-routing-v1.md`](../decisions/2026-08-18-authorized-semantic-kb-routing-v1.md)。
