# V2 执行计划（P0 → P5，到项目真正落地）

> 单一权威执行计划。合并 Obsidian `V2版本_1`（阶段骨架）+ `V2版本_2`（逐任务粒度）。此为仓内副本，与 `V2版本_2.md` 末尾《V2 执行计划》保持同步。
> 配套：治理见 [AGENTS.md](../../AGENTS.md)；V1 基线见 [v1_call_chain.md](../architecture/v1_call_chain.md)；不可退化清单见 [v1_risk_register.md](v1_risk_register.md)（问题 id A1–I3）；回归门禁见 [tests/evaluation](../../tests/evaluation/README.md)（用例 id 与 `phase` 字段）。
> 节奏：**门槛驱动，非日期驱动**。"工作单元"≈ 1.5–2 自然日；全程现实落点 ≈ 6–8 周聚焦投入。每个 Phase 的推进条件 = 它的回归门禁转绿——人工判断，不是 AI 的。

## 阶段总览

| Phase | 主题 | 出口 = 回归门禁转绿 | 消灭的问题 | Feature Flag | 状态 |
|---|---|---|---|---|---|
| P0 | 冻结与地基 | 后端 `/healthz`、用例自检 PASS、CI 最小绿 | I1 | — | ✅ 已完成 |
| P1 | 聊天主链 + SSE 契约 + Context Resolution | `CTX01–07`、`SSE01–06` | F1–F6, B4, A6 | `FF_V2_CHAT_API` `FF_V2_CONTEXT` | ⬜ 下一步 |
| P2 | 文档处理 + 索引重建 + Table Fact Index | `TF01–08` | D1–D5, C1–C5, G1–G2 | `FF_V2_TABLE_FACTS` | ⬜ |
| P3 | 检索规划 + DB 严格 DTO + 回答稳定 | `RT01–08`、`DB01–06` | E1–E5, A4/A5/A7/A8, B1–B3 | `FF_V2_DB` | ⬜ |
| P4 | 引用统一 + 观测飞轮 + 回归门禁 + 三栏 UI | `OBS01–03`、`UI01–03`、全量 P0=100%/P1≥95% | I2/I3, H1–H3, A9/A10, F2/F3 | `FF_V2_OBSERVABILITY` `FF_V2_UI` | ⬜ |
| P5 | 灰度与发布 | 影子对比 V1 不退化、回滚 5–10min | 全部（防退化） | 全部 flag 切量 | ⬜ |

依赖顺序（硬串行）：`SSE 契约/Schema → Chat+Context → 文档处理→Table Fact/Vector → Retrieval Planner→DB DTO → 引用/观测/门禁 → 灰度`。Hybrid 编排不抢跑，等单链路稳定后在 P3 末/P4 接回。

---

## P0 — 冻结与地基 ✅

目标：V1 冻结为只读基线，V2 可运行骨架就位，**不含任何业务逻辑**。

**起手包（派活序列）**：① 人工 V1 打 `v1-baseline`+备份 → ② Claude Code 骨架+`AGENTS.md`+健康检查+前端壳 ✅ `9340f2c` → ③ Codex README/日志/lint（README 已代补）→ ④ Claude Code `v1_call_chain.md`+`v1_risk_register.md`+回归骨架 ✅ `3b44988` → ⑤ 人工审、放行 P1。

**已交付**：`apps/api` 可跑 FastAPI（`/healthz`+`/readyz`）、`config.py`（FF flags）、DRAFT SSE 契约 `events.py`、`apps/web` Vue 壳、`packages/shared-types` 单一真源、回归骨架（2 passed/41 skipped）。

**出口门槛**：V1 仍可跑；V2 前后端各自启动；用例自检 PASS。**未决（阻塞 P1）**：人工冻结事件名 `answer_delta` vs `delta`（`events.py` 顶部 DRAFT）。

---

## P1 — 聊天主链 + SSE 契约 + Context Resolution

目标：冻结事件契约；逐 token 落地、每步可见可测可中断；Context Resolution 输出**结构化语义**而非自由改写字符串。

### Claude Code（骨架/DTO/边界）

| 文件 | 职责 |
|---|---|
| `apps/api/app/schemas/events.py` | **冻结**契约（落 `answer_delta`/`delta` 决定），同步 `packages/shared-types` |
| `apps/api/app/api/chat.py` | `POST /api/chat`，流式+非流式双形态但**单一契约**（消灭 F5） |
| `apps/api/app/application/chat_service.py` | 编排器：消费 context/route，yield 事件（V1 `process_query_stream` 拆薄） |
| `apps/api/app/application/sse.py` | `EventSourceResponse`；`done` 必末、`error` 后无 `answer_delta` |
| `apps/api/app/domain/context/models.py` | `ContextResolution` DTO：`dialogue_act/standalone_query/entities/must_retrieve/must_cite/inherited_context` |
| `apps/api/app/domain/context/resolver.py` | 纯函数：完整问题禁改写；只对追问/代词/核验/纠正改写；只读最近 N 轮结构化状态 |
| `apps/api/app/core/flags.py` | feature flag provider（OpenFeature 风格，先文件/env） |

### Codex（事件适配/组件/类型）

`apps/web/src/api/chat.ts`、`utils/sseParser.ts`（按 event type 分发、不靠正文猜阶段，含时序单测）、`stores/chat.ts`（`done` 收尾封存）、`views/ChatView.vue`+`MessageBubble.vue`+`CitationDrawer.vue`+`TracePanel.vue`（左会话/中对话/右证据+Trace 雏形）。

### 人工

冻结事件名；准备 12 条追问/核验样例；审 `dialogue_act` 五分类语义（`new_question/follow_up/verify_previous_answer/clarify/correction`）。

### 回归门禁 / 出口 / 回滚

门禁：`CTX01–07`（B1/B2/B3/B4）、`SSE01–06`（F5/F3/F1/H1/F4/F2）转绿，把 `run_case()` 接到 pipeline、去这两组 skip。
出口：逐 token 流式过冻结契约；追问/核验/澄清三类正确；完整问题不改写；前端无重复拼接/不丢尾 token。
回滚：`FF_V2_CHAT_API=false` → 前端回落 V1 `/api/chat`。

---

## P2 — 文档处理 + 索引重建 + Table Fact Index

目标：**复制原始文档、重建一切派生物**；解决最痛的表格串企业（D5）。原则：表格在 ingestion 期做对，不在 answer 期补行补列。

### Claude Code

| 文件 | 职责 |
|---|---|
| `apps/api/app/api/documents.py` / `knowledge_bases.py` | 上传、KB CRUD、文件列表/状态 |
| `apps/api/app/application/ingestion_service.py` | 摄入编排 + 重建入口 |
| `apps/api/app/domain/ingestion/models.py` | 文档状态机 `uploaded→parsing→chunked→indexed→ready/failed` |
| `apps/api/app/infrastructure/storage/file_store.py` | 原始文件存储 + hash + 来源 |
| `apps/api/app/domain/ingestion/docx_parser.py` | DOCX 原生结构化（优先） |
| `apps/api/app/domain/ingestion/pdf_parser_docling.py` | PDF 默认 Docling（TableFormer 带行列结构） |
| `apps/api/app/domain/ingestion/pdf_parser_unstructured.py` | 疑难/表格不足白名单切 Unstructured `hi_res` |
| `apps/api/app/domain/table_facts/models.py` | `TableFact`：`kb_id/file_id/table_id/page/row_id/company/product_model/specification/row_text/source_span` |
| `apps/api/app/domain/table_facts/indexer.py` / `repository.py` | 行级事实抽取 + 存取 |
| `apps/api/app/domain/retrieval/chunker.py` / `metadata.py` | chunk v2 + metadata 版本号 |
| `apps/api/app/infrastructure/vector/base.py` | `VectorStore` 抽象接口 |
| `apps/api/app/infrastructure/vector/chroma_store.py` / `qdrant_store.py` | 开发态 Chroma / 生产态 Qdrant |
| `scripts/migration/copy_raw_documents.py` | 原始文档复制 + manifest（hash） |
| `scripts/rebuild/rebuild_indexes.py` | 按 kb/doc 重建 CLI，幂等 |

### Codex / 人工 / 门禁

Codex：解析器 fixtures + 回归；低质量 chunk 入索引前闸（承接 C4）；迁移脚本模板。
人工：抽样核对 20 份文档；确认 `TableFact` 字段 schema；确认 chunk metadata 版本号。
门禁：`TF01–08`（D5/D1/D2/D4）。关键 `TF01`「新创碳谷型号」只出本企业、不串他企；同文档可重复重建不脏写。
出口/回滚：文档状态可追踪、索引可重建、表格事实可定位文件/页/表/行；回滚保留 `data/legacy_backup`、删 `data/generated_indexes` 重建。

---

## P3 — 检索规划 + DB 严格 DTO + 回答稳定

目标：文档链跑通到"可回答"，DB 安全接回。重点是"答案与证据绑定最紧"。

### Claude Code

| 文件 | 职责 |
|---|---|
| `apps/api/app/domain/retrieval/planner.py` | 决策树：**先 table_fact，命中不足回退 vector**，再 rerank |
| `apps/api/app/domain/retrieval/rerank.py` | bge-reranker-v2-m3（live，启动预热消冷启动，承接 C1） |
| `apps/api/app/domain/retrieval/evidence_pack.py` | 证据包（结构化优先） |
| `apps/api/app/application/retrieval_service.py` / `answer_service.py` | 检索/回答编排 |
| `apps/api/app/domain/generation/grounded_prompt.py` | grounded 提示词：**禁泛化补全**，关键事实必带 citation |
| `apps/api/app/domain/db/intent_to_slots.py` | DB 第一层：意图→槽位（拆 V1 `_parse_flexible_query`，消灭 E3） |
| `apps/api/app/domain/db/sql_builder.py` | DB 第二层：槽位→SQL，字段解释解耦 |
| `apps/api/app/domain/db/models.py` | `DbResultDTO`：`columns/rows/missing_fields/warnings/query_meta`（消灭 E1/E2） |
| `apps/api/app/domain/db/result_formatter.py` | 第三层：DTO→展示，**禁二次猜字段** |
| `apps/api/app/application/hybrid_service.py` | Hybrid 拆 doc/db 子问题（末段接回） |

### Codex / 人工 / 门禁

Codex：检索/引用/DB 回归用例；缺字段显式降级测试；重复行去重器；CJK 牌号正则（承接 E4）。
人工：审 planner 决策树；审 grounded prompt；审订单/客户字段映射口径（业务真值）。
门禁：`RT01–08`、`CTX01/CTX07`、`DB01–06`。关键：模型不得编造事实；`RD0792504250068` 无重复行/价格列干净；缺"生产基地"返回 `missing_fields` 而非硬猜。
出口/回滚：文档答案关键事实可对应 citation、DB 字段未查到必明说；回滚 `FF_V2_DB`/检索 flag off → V1。

---

## P4 — 引用统一 + 观测飞轮 + 回归门禁 + 三栏 UI

目标：把系统异味暴露在 CI 和回归集里，而不是用户会话里。引用单一事实源、观测 span 级、飞轮版本化。

### Claude Code

| 文件 | 职责 |
|---|---|
| `apps/api/app/domain/citation/models.py` | 统一 `CitationItem`（events.py 已起草，提升为域模型）+ 溯源 API |
| `apps/api/app/domain/observability/query_event.py` | `query_event` v2：**span 级**、`schema_version`、`request_id`、route/reason_codes/retrieval ids/citations/latency/flags |
| `apps/api/app/application/query_event_service.py` | 落盘+聚合；中断也留 partial span（消灭 H1） |
| `apps/api/app/api/admin_observability.py` | `/api/admin/observability/*` |
| `scripts/maintenance/export_badcases.py` / `promote_train_cases.py` | 飞轮：导出+按 split 分流，**带隔离校验**（承接 `check_eval_train_isolation`，消灭 H2/A9） |
| `tests/evaluation/test_regression_v2.py` | 接 `run_case()` 到 pipeline，behavior 用例转活；30+ 全量 |

### Codex / 人工 / 门禁

Codex：`CitationBadges.vue`/`EvidenceDrawer.vue` 从**同一 `CitationItem[]`** 读（消灭 I3）；三栏布局+右抽屉（默认收起）；`MessageBubble.vue` 只接稳定 MessageDTO（消灭 I2）；Playwright E2E；GitHub Actions（`ci-api/ci-web/ci-e2e`）。
人工：审 bad-case 标注口径；筛黄金集；审引用一一对应。
门禁：`OBS01–03`、`UI01–03`；**全量门槛 P0=100%、P1≥95%**；CI 失败禁入 release。
出口/回滚：一处引用一套真相源、中断留 partial span、`request_id` 前后端贯通；回滚观测/UI flag off，不影响主链。

---

## P5 — 灰度与发布（真正落地）

目标：稳定上线，不再加功能。

- **Claude Code**：`deploy/compose/docker-compose.prod.yml`（healthcheck+profiles）、`deploy/nginx/*.conf`（SSE 反代**关闭 buffering** / `X-Accel-Buffering: no`）、`core/flags.py`（灰度 provider：会话白名单/百分比）、`docs/release/v2-cutover.md`+`v1-v2-comparison.md`。
- **Codex**：`scripts/maintenance/smoke_test.py`、发布 checklist、`rollback.sh`、收尾死代码清理。
- **人工**：灰度审批；观察 query_event/bad-case；决定 `10%→50%→100%`。

**灰度顺序**：预发布 → 影子模式（V2 收复制请求不回用户，比对 route/evidence/latency）→ 白名单会话 → 百分比 `10%→50%→100%` → 快速回退（`FF_V2_CHAT_API` off / Nginx 切回 V1，5–10min）。
**出口门槛**：灰度无阻断；错误率/latency 可监控；回滚演练通过；影子对比 V1 **无退化**（全量回归 P0=100%）。

---

## 项目"真正落地"的完成定义（Definition of Done）

1. **流量**：100% 会话走 V2；V1 退冷备（保留 `v1-baseline` 排障）。
2. **质量**：全量回归 P0=100%、P1≥95% 且 CI 持续绿；无"编造事实未报警"遗留。
3. **不退化**：43 条风险（A1–I3）全部有回归用例守护，影子对比 V1 无退化。
4. **可运维**：`v2.0.0` tag；回滚 5–10min 演练通过；runbook + 比对报告归档。
5. **数据治理**：原始资产迁移完成、派生索引全重建；飞轮 schema 版本化、train/eval 隔离常态化。

## 里程碑、分支与标签

- 标签：`v1-baseline` → 每 Phase 出口 `v2-pX-demo` → `v2.0.0-rc1` → `v2.0.0`。
- 分支（轻量 GitHub Flow + 发布分支）：`main`（受保护）/ `release/v2-pX` / `feat/*` / `fix/*` / `ai/claude/*` / `ai/codex/*`。AI 提交经人工审后并入 `release/*` 或 `main`。

## 人工必须亲自把关的最小节点

P0→P1 契约冻结 → P1 dialogue_act 语义 → P2 表格不串企业 → P3 DB 字段口径与订单复现 → P4 引用一一对应与黄金集 → P5 灰度审批与 RC 验收。其余尽量交 Claude Code / Codex。
