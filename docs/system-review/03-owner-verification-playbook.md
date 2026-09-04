# 03 · 项目负责人接管手册（P0–P9 接管审查 · 第三部分）

> 只读审查产物，与 01（全景图）、02（数据流白盒）同系列。本文基准：**HEAD `3ac4b70`**（2026-07-07，含 2026-07-06 之后新增的：实验平台真实参数透传 + 真实 IR 指标、检索分析真实 KPI、sqlite 持久化 dev 切换 + 演示数据种子、内容哈希去重/改名/替换、对话记忆窗口、Alembic 引导）。**02 的以下结论已被这些提交取代**：「top_k/reranker 仅展示标签」「recall/mrr/ndcg 恒 0」「零去重」「_GREETING_RE 仅四词」「历史无截断」「问候绑 KB 走 doc（拖无关引用）」——2026-07-07 起问候类（must_retrieve=False）即使绑 KB 也走 chat（`CHAT_GREETING_NO_RETRIEVAL`），词表容忍语气词/标点变体。本手册按当前代码记述。
> 运行态基准：根 `.env` 当前 `PERSISTENCE_BACKEND=sqlite`（`data/app.db`）、六个 `FF_V2_*` 全 `true`；库内已有种子演示数据（KB `pdf` + 3 个碳纤维语料文件 + 固化实验记录，可用 `scripts/demo/seed_demo.py` 幂等重建）。工作树仍有另一并行会话未提交的前端/后端改动（登录页、流式开关、时间戳等），涉及处标注〔工作树漂移〕。
> 证据规约与 01/02 相同：不编造字段、接口、表名、命令、配置值；无法确认的标「待独立确认」。

**通用前置（下文所有验证共用）**：
- 启动后端：`cd apps/api` 后 `.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 5100`（`.claude/launch.json` 的 `api` 配置同此）。
- 启动前端：`cd apps/web` 后 `npm run dev`（Vite 5173，`/api` 代理到 5100；5173 被占时会自动跳 5174）。
- `<API_KEY>` = 根 `.env` 里 `API_KEY` 的值。管理接口都要 `X-API-Key: <API_KEY>`。〔工作树漂移〕当前前端有 `/login` 登录页，密钥存 sessionStorage（键 `v2_api_key`，仅本次会话）。
- 查 SQLite 统一用：`apps/api/.venv/Scripts/python.exe -c "import sqlite3,json; con=sqlite3.connect('data/app.db'); print(json.dumps(con.execute('<SQL>').fetchall(), ensure_ascii=False, default=str))"`（在仓库根执行，替换 `<SQL>`）。
- JSONL 观测文件在 `logs/query_log/`：`queries.jsonl` / `audit.jsonl` / `spans.jsonl`（仅 `FF_V2_OBSERVABILITY=true` 时写入；dev 当前为 true）。附件主链失败时，`queries.jsonl.reason_codes` 同时记录外层失败码和安全的下层 Analysis/Verification 原因码；不得写入附件正文、路径、密钥或原始异常文本。

---

# 推荐接管顺序

按「先建立全局心智模型，再沿数据流从入到出，最后碰治理与运维面」推进。每步读什么、动手什么、达标标准如下：

| 阶段 | 先读 | 动手 | 达标标准 |
|---|---|---|---|
| ① 总图 | `01-system-overview.md` 全文 + 本文「数据追踪速查表」 | 打开 `/admin/overview`，把页面上每个数字对应回 01 的资产表 | 能说出 15 张 SQLite 表、3 个 JSONL 文件、manifest、vector collection 各自是什么、谁写谁读 |
| ② 上传与入库 | 02·链路 1 | 验证矩阵 V1–V3、V17 | 能独立解释 uploaded→ready 状态机、job_id/file_id 区别、幂等重建、内容去重 |
| ③ RAG 问答 | 02·链路 2/3 | 验证矩阵 V4–V5 | 能对照 SSE 原始文本说出 10 种事件的顺序约束，能解释「伪流式」与引用白名单 |
| ④ DB 权限 | 02·链路 4 + `application.example.yaml` `governed_query` 段 | 验证矩阵 V6–V9 | 能说出三层防线（启动期 SQL 校验 / 运行期参数绑定 / 结果期裁剪掩码），并亲手开关过一次 row_filters |
| ⑤ Outbox | 02·链路 6 | 验证矩阵 V10–V11 | 能解释 write-before-return 与 fire-and-forget 的分界，以及「重启不重投」靠什么字段 |
| ⑥ 索引版本 | 02·链路 7 | 验证矩阵 V12–V14 | 能说出 building→ready→active→retired 生命周期、rollback 的真实缺口与替代路径 |
| ⑦ 收尾 | 02·链路 5/8/9 | 验证矩阵 V15–V16、故障定位路径通读 | 能凭 request_id 独立走完一次全链路追踪（速查表 11 个位置） |

---

# 手工验证矩阵

> 每项验证后在末尾勾选。所有 curl 均可换成浏览器/前端操作，写明者优先用给出的方式。**做 V6–V11、V15 前确认后端在 sqlite 模式**（`.env` 当前即是）。

#### V1 · 上传成功（同步 + 异步）
- **验证目标**：一份真实文件走完 uploaded→parsing→chunked→indexed→ready，同步/异步两条路径都通。
- **前置条件**：后端运行；存在 KB（可用 `POST /api/admin/kb` 建 `{"kb_id":"owner-lab","name":"接管实验"}`，或直接用种子 KB `pdf`）。
- **操作步骤**：① `curl -F "file=@某.docx" -F "async_mode=false" http://127.0.0.1:5100/api/knowledge-bases/owner-lab/documents`；② 换 `async_mode=true` 再传一份不同内容的文件，随后轮询 `GET /api/documents/{job_id}` 与 `GET /api/documents/{job_id}/logs`。
- **输入样例**：任意 `.pdf/.docx/.xlsx/.txt/.md` 小文件（种子语料原件在 `C:\Users\19161\Desktop\碳纤维\`）。
- **预期 API/UI 现象**：同步返回体 `status:"ready"`、`progress:100`、带 `content_hash`（64 位十六进制）；异步先返回 `status:"uploaded"` `progress:5`，轮询至 `ready`；`/logs` 有按阶段的时间线。前端 `/knowledge` 页上传后进度条走到完成。
- **应出现的关键 ID**：`job_id`、`file_id`（两个不同的 uuid hex）、`kb_id`、`content_hash`。
- **应查看的数据位置**：SQLite `ingestion_jobs`（该 file_id 一行，status=ready）、`ingest_logs`（多行阶段）、`vector_records`（该 file_id 若干行）；`GET /api/admin/kb/owner-lab/files` 的 `chunk_count`。
- **成功判定**：终态 ready，chunk_count>0，logs 阶段完整。
- **失败时优先排查**：`job.error` 字段 → `/logs` 最后一行 → 后端控制台异常栈 →（embedding 失败时）`.env` 的 `EMBEDDING_API_KEY` 与 `LOCAL_EMBEDDING_PATH`。
- [ ] 已完成

#### V2 · 上传失败（类型拒绝 + 内容重复 409）
- **验证目标**：白名单校验与内容级去重都真实拦截，且拒绝路径不产生任何残留。
- **前置条件**：V1 已传成功一份文件。
- **操作步骤**：① 传一个 `.exe` 或改名伪装的非白名单文件 → 期待 4xx；② 把 V1 的同一份文件换个文件名再传同一 KB → 期待 409。
- **输入样例**：同一字节文件，`copy a.docx b.docx` 后传 `b.docx`。
- **预期 API/UI 现象**：② 返回 `409 {"detail":{"code":"duplicate_content","message":"该内容已存在于文件 …","existing_file_id":"…","existing_file_name":"…"}}`。
- **应出现的关键 ID**：`existing_file_id` 应等于 V1 的 `file_id`。
- **应查看的数据位置**：`ingestion_jobs` 行数不增；`vector_records` 行数不增（可用 `GET /api/admin/vector/collections` 前后对比总数）。
- **成功判定**：409 形状字段齐全；无新 job、无新向量、无新原始文件。
- **失败时优先排查**：若未 409 → 确认两次内容逐字节一致（哈希对内容不对文件名）；确认是同一 kb_id（跨 KB 允许重复是设计）；查 `ingestion_jobs.content_hash` 是否为空（旧数据无哈希不参与判重）。
- [ ] 已完成

#### V3 · 文档入库完成的深度检查（chunk / 质量 / 启停）
- **验证目标**：入库产物可检视，文件禁用会真实影响检索。
- **前置条件**：V1 完成。
- **操作步骤**：① `GET /api/admin/files/{file_id}/chunks`（带 key）看 chunk 预览与 quality_stats；② `POST /api/admin/files/{file_id}/enable?enabled=false` 后做一次该 KB 问答，再 `enabled=true` 恢复。
- **输入样例**：针对该文件内容的具体问题。
- **预期 API/UI 现象**：chunks 返回每块文本 ≤600 字符（`DEFAULT_MAX_CHARS=600`）；禁用后问答检索不到该文件内容（vector query 带 `enabled:true` 过滤），恢复后又能命中。
- **应出现的关键 ID**：`file_id`；chunk 记录内 metadata 的 `file_name`。
- **应查看的数据位置**：`vector_records.metadata_json` 里的 `enabled` 字段翻转。
- **成功判定**：禁用/启用可逆地改变检索命中。
- **失败时优先排查**：确认问答用的 kb_id 与文件所在 KB 一致 → `GET /api/admin/vector/collections` 确认 collection 有数据。
- [ ] 已完成

#### V4 · 选择知识库后的 RAG 问答
- **验证目标**：绑定 KB 的问题走 doc 路由、答案来自证据、无证据必拒答。
- **前置条件**：种子 KB `pdf`（3 个碳纤维文件）在库——没有就跑 `apps/api/.venv/Scripts/python.exe scripts/demo/seed_demo.py corpus`。
- **操作步骤**：前端 `/qa` 选 KB `pdf` 提问；或 `curl -N -X POST http://127.0.0.1:5100/api/chat -H "Content-Type: application/json" -d "{\"message\":\"东丽T300碳纤维的拉伸强度是多少MPa？\",\"session_id\":\"owner1\",\"kb_id\":\"pdf\",\"stream\":true}"`。
- **输入样例**：上句（标注集 rc06，正确来源是 `AAA碳纤维性能对标.xlsx`）；再问一个语料里肯定没有的问题（如「今天北京天气」但绑定 KB）。
- **预期 API/UI 现象**：route 事件为 `"hybrid"`（注意：`T300` 命中牌号槽位、槽位优先于一切，所以不是纯 `doc`——2026-07-07 实测确认；问一个不含型号/单号的资料问题才会看到 `doc`）；答案含 3530 MPa 相关内容并带引用；无证据问题返回「未在知识库中找到相关信息。」且 citations 为空（拒答不臆造）。
- **应出现的关键 ID**：`start` 事件里的 `request_id`（记下来，V5/V16 与速查表全用它）。
- **应查看的数据位置**：`logs/query_log/queries.jsonl` 末行该 request_id 的 `route/latency_ms/vector_hits`。
- **成功判定**：命中题答案与文件事实一致且引用指向正确文件；无证据题拒答。
- **失败时优先排查**：故障定位「问答无引用」一节。
- [ ] 已完成

#### V5 · SSE 事件序与 Citation 展示
- **验证目标**：SSE 契约顺序成立，引用字段白名单不泄漏。
- **前置条件**：V4 的 curl 输出留存（`-N` 观察原始事件）。
- **操作步骤**：逐行核对事件顺序：`start` → `context` → `route` → （doc 路径）`retrieval` → 若干 `answer_delta` → `citations` → `done`；检查 citations 的 items 字段集。
- **输入样例**：同 V4。
- **预期 API/UI 现象**：`error` 之后绝无 `answer_delta`、`done` 之后无任何事件；每个 CitationItem 只含 `citation_id/source_type/file_id/file_name/page/table_id/score/source_span/preview_text`，**无绝对路径、无完整 chunk 正文**（preview 截断 160 字符）。前端气泡下方出现引用徽标，点开与 preview 一致。
- **应出现的关键 ID**：`request_id` 贯穿 start/done。
- **应查看的数据位置**：浏览器 Network 面板该请求的 EventStream 原文。
- **成功判定**：顺序与白名单两条都成立。
- **失败时优先排查**：故障定位「SSE 中断」一节。
- [ ] 已完成

#### V6 · DB 查询（订单槽位）
- **验证目标**：含业务槽位的问题走 db 路由，SQL 为参数绑定、结果带表格与审计。
- **前置条件**：`FF_V2_DB` 语义上无门控（路由无条件可达）；真实 Oracle 可达性属「待独立确认」——不可达时本项验证「路由 + 审计 + 拒答形状」，不验证真实行数。
- **操作步骤**：`curl -X POST http://127.0.0.1:5100/api/chat -H "Content-Type: application/json" -d "{\"message\":\"订单 RD0792504250068 详情\",\"session_id\":\"owner1\",\"stream\":false}"`。
- **输入样例**：`RD` + 8–16 位数字（槽位正则 `RD\d{8,16}`）。
- **预期 API/UI 现象**：route=`db`（reason 含 `DB_ORDER_ID_FOUND` 类码）；库可达时返回 `table` 事件 + 单行结果（`max_rows:1`）且 `CELLPHONE/TOTALAMOUNT/REALTOTALPRICE` 显示 `***`（sensitive_fields 掩码）；库不可达时明确拒答文案 + `warnings`。
- **应出现的关键 ID**：`request_id`、审计里的 `query_id`（`sales_order_detail`）与 `db_slot`（`sales_db`）。
- **应查看的数据位置**：`GET /api/observability/audit`（或 `audit.jsonl`）同 request_id 行：`slot_keys` 只有键名如 `["order_no"]`，**绝无槽位值**。
- **成功判定**：路由正确 + 审计存在 + 敏感列掩码（或明确拒答且审计 outcome 标 error/denied）。
- **失败时优先排查**：故障定位「DB 查询被拒绝」一节。
- [ ] 已完成

#### V7 · row_filters 行级限制
- **验证目标**：给角色注入行级过滤后，同一条查询在不同角色下可见行数不同。
- **前置条件**：**当前 example 配置里 row_filters 是注释掉的示例（默认未启用）**。启用方法：在 `apps/api/config/application.local.yaml` 末尾追加 `governed_query:` 段（deep-merge 会覆盖 example 同名项），给 `sales_order_detail` 配 `row_filters: {sales: "SELLERCOMPANYNAME = :company_name"}`，并把 `company_name` 加进 `optional_slots`，重启后端。注意：占位符未在 slots 声明会**启动即失败**（这本身就是校验生效的证据）。
- **操作步骤**：分别以角色 `sales` 与 `admin` 调 `DbService`（当前 role 由 API Key 推导：带有效 key=`admin`，不带=`system`；要测第三角色需在测试/脚本里直接调 `db_service.query(user_input, role="sales")`——P9 gate `test_gate_p9.py::test_p9_2_row_filter_injected_per_role_and_validated` 就是现成的可跑证据）。
- **输入样例**：同 V6 的订单句。
- **预期 API/UI 现象**：`sales` 角色的 executed SQL 多出 `AND (SELLERCOMPANYNAME = %s)`，可见行数受限；`admin` 走原 SQL。
- **应出现的关键 ID**：审计行 `role` 字段区分两次调用。
- **应查看的数据位置**：`audit.jsonl` 两条记录；（脚本内）`SqlQuery.sql` 转录。
- **成功判定**：过滤片段以参数化形式注入（`%s` 占位，非字符串拼接），行为随角色变化。
- **失败时优先排查**：启动日志的 catalog 校验异常 → local yaml 缩进/占位符声明 → 重启是否真的加载了 local（`V2_CONFIG_FILE` 未指向别处）。
- **恢复**：删掉 local yaml 追加段、重启。
- [ ] 已完成

#### V8 · role_fields 字段裁剪
- **验证目标**：角色→字段矩阵真实裁剪返回列。
- **前置条件**：同 V7 的启用方式，给 `sales_order_detail` 配 `role_fields: {logistics: [ORDERNUM, ORDERSTATE, ESTIMATEDSENDDATESTART, ESTIMATEDSENDDATEEND]}`（example 注释里的原样示例）。
- **操作步骤**：以 `logistics` 角色调用（同 V7 的脚本/测试方式），对比 `admin` 角色的返回列。
- **输入样例**：同 V6。
- **预期 API/UI 现象**：`logistics` 只拿到 4 列，`admin` 拿全部 `result_fields` 列（敏感列仍掩码）。
- **应出现的关键 ID**：同一 `query_id` 两条审计。
- **应查看的数据位置**：返回 DTO 的 columns；`test_gate_p9.py::test_p9_3_role_field_matrix_prunes_columns` 可直接跑通作为自动化证据。
- **成功判定**：列集合随角色收窄，裁剪发生在掩码之后（`***` 列若不在白名单同样被裁掉）。
- **失败时优先排查**：role_fields 里的列名是否与 `result_fields` 完全一致（大小写）→ 启动校验日志。
- **恢复**：同 V7。
- [ ] 已完成

#### V9 · denied 审计
- **验证目标**：拒绝路径（无槽位 / 角色越权）也**先落审计再返回**，绝无静默拒绝。
- **前置条件**：sqlite 后端（outbox 生效）。
- **操作步骤**：① 发一句有 DB 意向但无槽位的问题（如「帮我查订单」，不带订单号）；② （可选深挖）跑 `test_gate_p9.py::test_p9_4_denied_audit_visible_before_return`。
- **输入样例**：「帮我查一下订单情况」。
- **预期 API/UI 现象**：拒答文案「缺少查询条件…」；审计新增一行 `outcome:"denied"`、`warnings` 含 `no_db_slots`。
- **应出现的关键 ID**：`request_id`。
- **应查看的数据位置**：`GET /api/observability/audit` 最新行；SQLite `observability_outbox` 应有对应已投递行（`delivered_at` 非空）。
- **成功判定**：拒绝也有审计，且 slot_keys 不含任何用户原文值。
- **失败时优先排查**：`FF_V2_OBSERVABILITY` 是否 true → sink 目录写权限 → outbox 表 `last_error`。
- [ ] 已完成

#### V10 · Outbox 投递（含写失败重试）
- **验证目标**：审计经 outbox 写前落库；sink 故障时行滞留并可恢复补投。
- **前置条件**：sqlite 后端。制造 sink 故障的现成手法（P7 报告实测同款）：用 `icacls logs\query_log /deny <用户>:(W)` 暂时拒写，或临时把目录改只读。
- **操作步骤**：① 拒写状态下发一次 V6 的 db 请求；② 查 outbox；③ 恢复权限后再发任意一次请求（enqueue 后的 best-effort drain 会顺带补投）；④ 再查。
- **输入样例**：同 V6。
- **预期 API/UI 现象**：① 用户侧请求完全正常（写失败不影响响应）；② `observability_outbox` 出现 `delivered_at IS NULL, attempts>=1, last_error` 含权限错误；④ 该行 `delivered_at` 被回填，`audit.jsonl` 补齐。
- **应出现的关键 ID**：outbox 行 `id`、payload 里的 `request_id`。
- **应查看的数据位置**：`SELECT id, kind, attempts, delivered_at, last_error FROM observability_outbox ORDER BY id DESC LIMIT 5`。
- **成功判定**：滞留→补投闭环成立，期间无用户可见错误。
- **失败时优先排查**：故障定位「Outbox 未投递」一节。
- **恢复**：`icacls logs\query_log /remove:d <用户>`。
- [ ] 已完成

#### V11 · 服务重启后不重复投递
- **验证目标**：启动补偿只投未投递行；已投递行不重投。
- **前置条件**：V10 完成后（audit.jsonl 已有 N 行、outbox 全部 delivered）。
- **操作步骤**：① 记录 `audit.jsonl` 行数与 outbox 各行 `delivered_at`；② 重启后端（Container 启动会跑一次 `drain(batch=100)`）；③ 再比对。
- **输入样例**：无需新请求。
- **预期 API/UI 现象**：`audit.jsonl` 行数不变（无重复行）；outbox 已投递行的 `delivered_at` 不变。若重启前故意留一行未投递（重复 V10 ①②后直接重启），启动后它应被补投恰一次。
- **应出现的关键 ID**：outbox 行 `id` 前后一致。
- **应查看的数据位置**：同 V10 的 SQL + `Measure-Object -Line` 数 audit.jsonl 行数。
- **成功判定**：幂等成立——「重启 N 次，已投递行零重投，未投递行恰好补一次」。
- **失败时优先排查**：audit.jsonl 出现重复 → 核对是否有两个后端进程同时跑（5100 端口占用检查）。
- [ ] 已完成

#### V12 · Index rebuild
- **验证目标**：重建为某 KB 产出新版本 collection，线上检索在激活前不受影响。
- **前置条件**：sqlite 后端（memory 下 `index_registry is None`，本能力不存在）；**无 HTTP/UI 入口，只能 Python 调用**（02·链路 7 确认的现状）。
- **操作步骤**：在仓库根用 api venv 跑一段脚本：`Container()` → `IndexRebuildService(registry=c.index_registry, ingestion_service=c.ingestion_service, jobs=c.jobs, file_store=c.file_store, vector_store=c.vector_store)`（参数名以 `application/index_rebuild_service.py:15` 构造器为准）→ `report = svc.rebuild("pdf")`。
- **输入样例**：种子 KB `pdf`。
- **预期 API/UI 现象**：返回的 report 含新 `index_id`（如 `pdf-v1`）、per-file chunk 计数、新旧 collection 采样命中对比；**此时检索仍走旧 collection**（未激活）。
- **应出现的关键 ID**：`index_id = {kb_id}-v{n}`、新 collection 名 `kb_pdf_v{n}`。
- **应查看的数据位置**：`SELECT index_id, status, collection, chunk_count FROM index_versions` → 新行 `status='ready'`；`vector_records` 里新 collection 行数>0 且旧 collection 行数不变。
- **成功判定**：ready 版本落表、旧数据原样、线上无感。
- **失败时优先排查**：某文件被静默跳过 → `file_store` 原始文件是否还在（`per_file_chunk_counts` 少了谁）；embedding 失败 → 同 V1。
- [ ] 已完成

#### V13 · Index activate
- **验证目标**：激活后检索/入库经 `collection_for_kb` 切到新 collection，旧版本转 retired。
- **前置条件**：V12 产出 ready 版本。
- **操作步骤**：同脚本里 `c.index_registry.activate("<index_id>")`；随后重发 V4 的问答。
- **输入样例**：同 V4 问题。
- **预期 API/UI 现象**：问答命中不变（内容同源）；`index_versions` 里新行 `status='active'` 且 `activated_at` 非空，KB 原 active（若有）转 `retired`；每 KB **恰一** active。
- **应出现的关键 ID**：`index_id`；`GET /api/admin/releases`（重新 snapshot 后）manifest 的 `index_map` 值应变为该 `index_id`。
- **应查看的数据位置**：`index_versions` 表；新问答的 `queries.jsonl` 行（`vector_hits` 仍>0 证明走的新 collection 有数据）。
- **成功判定**：状态迁移 + 检索连续性两条都成立。
- **失败时优先排查**：activate 抛 ValueError → 版本不是 ready 态（生命周期约束本身在生效）。
- [ ] 已完成

#### V14 · Rollback（现状缺口确认 + 替代路径）
- **验证目标**：亲手确认「回滚数据在、回滚状态迁移不存在」这一 02 审查发现，并演练唯一可行替代路径。
- **前置条件**：V13 后存在一个 `retired` 版本。
- **操作步骤**：① 对 retired 版本调 `activate(<old_index_id>)` → **预期抛错**（activate 仅接受 ready）；② 替代路径：再跑一次 `rebuild("pdf")` 产出 v(n+1) 后 activate 它（内容等价于回到重建前语义）。
- **输入样例**：V12/V13 的版本号。
- **预期 API/UI 现象**：① 明确异常而非静默成功；② 新版本接管，旧 collection 数据全程未被删除。
- **应出现的关键 ID**：新旧 `index_id` 序列递增。
- **应查看的数据位置**：`index_versions` 全表状态流水。
- **成功判定**：你能向任何人准确说出：「回滚资产保留了，但 retired→active 的状态迁移未实现，当前回滚=再造一个新版本」。
- **失败时优先排查**：若 ① 竟然成功 → 说明代码已变更，回头更新本手册与 02。
- [ ] 已完成

#### V15 · Session / Message 恢复
- **验证目标**：会话与消息在进程重启后逐字恢复；memory 后端下该能力明确 501。
- **前置条件**：sqlite 后端。
- **操作步骤**：① `POST /api/sessions`（body `{"session_type":"qa","title":"接管测试"}`）；② `POST /api/sessions/{id}/messages`（`{"role":"user","content":"重启存活测试"}`）；③ 重启后端；④ `GET /api/sessions` 与 `GET /api/sessions/{id}/messages`。
- **输入样例**：如上 body。
- **预期 API/UI 现象**：重启后会话在列、消息逐字一致、`updated_at` 反映最后消息时间。前端注意两点〔设计边界〕：默认会话 `default`/`dialogue-default` 从未 POST 过、刷新即丢；前端本地状态才是权威，服务端只是镜像。
- **应出现的关键 ID**：`session_id`（客户端可指定）、`message_id`（服务端生成）、消息行的 `request_id`（若经 chat 产生）。
- **应查看的数据位置**：`chat_sessions` / `chat_messages` 表。
- **成功判定**：重启前后 GET 结果一致。
- **失败时优先排查**：501 → `.env` 是否被改回 memory；数据不见 → 确认连的还是同一个 `data/app.db`（`DATABASE_URL`）。
- [ ] 已完成

#### V16 · 管理员与非管理员观测读取差异
- **验证目标**：Core/Restricted 分流真实生效：无 key 读观测接口时敏感文本被替换。
- **前置条件**：`queries.jsonl` 里已有 V4 的记录；evidence 里有该 request_id（doc 路由带引用即会写）。
- **操作步骤**：对同一 URL 各调一次：带 `X-API-Key: <API_KEY>` 与完全不带——`GET /api/observability/queries?limit=5` 与 `GET /api/observability/evidence/{request_id}`。
- **输入样例**：V4 的 `request_id`。
- **预期 API/UI 现象**：无 key：`answer_preview`、evidence 的 `standalone_query`/`preview_text` 均为 `[restricted]`；带 key：全量原文。两种调用都 200（脱敏是内容级不是拒访问）。
- **应出现的关键 ID**：同一 `request_id` 两份对比输出。
- **应查看的数据位置**：直接比对两次响应体即可；底层文件 `queries.jsonl` 永远存全量（脱敏发生在读取端）。
- **成功判定**：字段级替换精确命中上述三个字段，其余字段（route/latency 等聚合值）两边一致。
- **失败时优先排查**：无 key 也看到全文 → 检查是否浏览器缓存带了 key 头；`resolve_role` 只认 header。
- [ ] 已完成

#### V17 · release_id 追踪
- **验证目标**：一次 snapshot 之后，进程重启钉住该 release，四类记录全部盖同一 `release_id`。
- **前置条件**：任意。
- **操作步骤**：① `apps/api/.venv/Scripts/python.exe scripts/release/snapshot.py --out-dir data/releases --notes "owner takeover"`；② 重启后端（运行中的进程不感知新 snapshot——不可变发布语义）；③ 发一次 V4 问答 + 一次 V6 DB 问；④ `GET /api/admin/releases`（带 key）。
- **输入样例**：同 V4/V6。
- **预期 API/UI 现象**：releases 列表恰一条 `active:true`，`release_id` 形如 `rel-<UTC时间戳>`；`queries.jsonl`/`audit.jsonl` 新行、`evidence_packs` 新行、`spans.jsonl` 新行的 `release_id` 全部等于它。
- **应出现的关键 ID**：`release_id`、`manifest_hash`、manifest 内 `index_map`（V13 做过则显示 `pdf-v{n}`，否则 `legacy`）。
- **应查看的数据位置**：`data/releases/*.json` 原文件 + 上述四处记录。
- **成功判定**：五处同值。快照前的旧记录 `release_id` 为 null 或旧值——恰好证明「钉住」语义。
- **失败时优先排查**：全为 null → 步骤②漏了重启；manifest 不在列表 → hash 校验失败（文件被手改过，`list_releases` 静默丢弃）。
- [ ] 已完成

#### V18 ·（加餐）改名与替换文件（2026-07-07 新能力）
- **验证目标**：改名纯元数据（零重嵌入、引用显示新名）；替换复用 file_id 全量重建。
- **前置条件**：V1 的文件。
- **操作步骤**：① `PATCH /api/knowledge-bases/{kb}/files/{file_id}`，body `{"file_name":"新名.docx"}`；② 问答一次看引用名；③ `POST .../files/{file_id}/replace` 传一份内容不同的文件；④ 用旧内容再 replace 一次 → 预期 409。
- **成功判定**：引用显示新名；replace 后 `job_id`/`file_id` 不变、旧 chunk 消失；同内容 replace 409。
- **失败时优先排查**：`vector_records.metadata_json.file_name` 是否已更新（改名同步了登记表+向量元数据两处）。
- [ ] 已完成

---

# 数据追踪速查表

以一次 `/api/chat` 的 `request_id` 为中心（V4 拿到的那个），一次请求后按下表逐处核对。通用规则：**任何一处查不到，先确认 `FF_V2_OBSERVABILITY=true` 与 sqlite 后端，再看「下一步」列。**

| 位置 | 查什么 | 为什么查 | 查不到意味着什么 | 下一步看哪里 |
|---|---|---|---|---|
| 前端 Network | `/api/chat` 请求体（message/kb_id/history 条数）与 EventStream 原文 | 确认前端真实发了什么、收了什么——一切追踪的起点 | 请求根本没发出（前端 store 早退）或被代理拦截 | 浏览器 Console 报错；Vite 代理目标是否 5100 |
| API 响应（SSE） | `start.request_id`、`route.route/reason`、`done.latency_ms` | request_id 在此诞生；路由与耗时的第一手值 | 流被中断或 `error` 事件提前终结 | 后端控制台异常栈；故障定位「SSE 中断」 |
| 后端日志（uvicorn 控制台） | 该时刻的访问行与异常栈 | 唯一能看到未捕获异常全文的地方 | 进程没收到请求（端口/代理错）| `Get-NetTCPConnection -LocalPort 5100` 确认监听 |
| SQLite `data/app.db` | `chat_messages.request_id`（若前端镜像了消息）、`ingestion_jobs`/`index_versions`（涉入库时） | 把「一条消息」与「一次请求」对上号 | 会话镜像失败（静默 catch）或 memory 后端 | `/api/sessions/{id}/messages`；`.env` 后端模式 |
| Outbox `observability_outbox` | `payload_json` 含该 request_id 的行、`delivered_at/attempts/last_error` | 审计是否「写前落库」成功、有没有积压 | 该请求不走 db/hybrid 路由（只有审计类才进 outbox）——不是错 | 若应有而无：db_service 是否真被调用（route 事件） |
| `audit.jsonl` | 同 request_id 行的 `outcome/slot_keys/role/release_id` | DB 治理行为的最终事实记录 | outbox 滞留未投递，或 memory 后端写失败静默丢 | outbox 表 `last_error`；目录写权限 |
| Evidence（`evidence_packs` 表 / `GET /api/observability/evidence/{id}`） | `content_hash/result_hash/items_json` | 「模型当时看到了什么证据」的唯一存档；证据变答案变的 join 键 | 该请求无引用（chat/db 路由或拒答）——设计内；有引用仍无则 fire-and-forget 写失败了 | 后端日志同时刻异常；不影响主流程属预期 |
| Span（`spans.jsonl` / `GET /api/observability/spans/{id}`） | `chat.context/chat.route/chat.retrieval|db.query/chat.answer` 四段的耗时与 attributes | 慢在哪一段的第一证据 | sink 关闭或该版本未覆盖某阶段 | queries.jsonl 的总 latency_ms 反推 |
| Session/Message（`/api/sessions/{id}/messages`） | 该 request_id 挂在哪条助手消息上 | 用户视角「哪句话」对应系统视角「哪次请求」 | 前端镜像失败（501/网络）——本地仍显示，刷新即丢 | V15；`.env` 后端模式 |
| Release Manifest（`data/releases/` + `GET /api/admin/releases`） | 各记录盖的 `release_id` 是否等于当前 active manifest | 复现「当时哪套配置」在跑 | 从未跑过 snapshot（release_id 全 null，优雅降级） | V17 流程补一次 snapshot |
| vector collection（`GET /api/admin/vector/collections` / `vector_records` 表） | 该 KB 生效 collection 的名字与行数 | 检索命中为 0 时先确认「查的是不是有数据的那个 collection」 | active 版本指向了空 collection（rebuild 后没数据） | `index_versions` 状态流水；V12–V13 |

---

# 参数影响实验室

> 只列**当前真实存在**的参数。每项都给恢复方式；标〔代码级〕的参数改动=改代码，实验前先开分支、实验后 `git checkout` 恢复，不属于「配置开关」。改 `.env`/yaml 后都需**重启后端**生效。

#### 1. `PERSISTENCE_BACKEND`（根 `.env`）
- **默认**：代码默认 `memory`；**dev 当前值 `sqlite`**。
- **控制什么**：全部应用态存储的持久化（KB/job/向量/会话/badcase/实验/outbox/evidence/index 版本）。
- **调 sqlite→memory 的后果**：重启后一切清零、sessions 接口 501、审计失败零补救——因为所有 store 换成进程内实现。
- **推荐实验**：改成 `memory` 重启，重跑 V15 看 501，直观感受两种世界。**做完立刻改回**。
- **恢复**：`.env` 改回 `sqlite` + 重启（数据还在 `data/app.db`，不会丢）。
- **风险**：低（数据文件不被删）；但别在别人正在用系统时切。

#### 2. `FF_V2_CHAT_API / TABLE_FACTS / OBSERVABILITY / UI`（根 `.env`）
- **默认**：代码默认全 `false`；dev 当前全 `true`。
- **控制什么**：对应 router 的 403 门（见 01 的路由分组鉴权表）。`FF_V2_CONTEXT/DB` 例外——**代码里无调用点，仅 `/readyz` 展示**（.env 注释已注明）。
- **调小后果**：对应整组接口 403；`OBSERVABILITY=false` 时 sink 变 `NullSink`，三个 jsonl 停写（不报错）。
- **推荐实验**：关 `FF_V2_OBSERVABILITY` 发一次问答，确认 queries.jsonl 无新行且请求正常——理解「观测永不阻塞主流程」。
- **恢复**：改回 true + 重启。风险：低。

#### 3. `CHAT_RESPONSE_MODE`（根 `.env`）〔工作树漂移：实现尚未提交〕
- **默认**：`auto`（听请求体 `stream` 字段）；可选 `stream`（强制 SSE）/`non_stream`（强制 JSON）。
- **控制什么**：仅传输格式，不影响路由/生成内容。
- **推荐实验**：设 `non_stream` 后前端发消息，观察一次性整段返回（打字机仍在前端模拟）。
- **恢复**：改回 `auto`。风险：低。

#### 4. 聊天链路检索深度 top_k〔代码级〕
- **位置与默认**：`application/retrieval_service.py:22` 与 `domain/retrieval/planner.py:37` 的函数默认值 `top_k: int = 5`；聊天路径（`answer_service.py:33`）**不传参**，恒用 5。**实验平台的 topK 是真透传的**（`POST /api/admin/model-experiments/run`），这是安全调 top_k 的推荐入口。
- **调大后果**：更多 chunk 进 prompt → 召回边际提升、prompt 变长、生成变慢、噪声证据可能稀释答案；调小反之（种子语料实测：top_k 5→10 使 nDCG@10 0.719→1.000，因相关文件排到了 5 名之外）。
- **推荐实验**：不改代码——在 `/admin/model-experiments` 用同数据集分别跑 topK=5/10/30 各两次，看 Recall/nDCG 变化与确定性（同参数两次结果应逐字节一致）。
- **恢复**：无需（实验只读线上）。风险：无。

#### 5. 重排器（`apps/api/config/application.local.yaml` `retrieval.reranker`）
- **默认/当前**：`enabled: true, shadow: false, model_path: E:\TraeWorkStation\local_model\bge-reranker-v2-m3, top_n: 20, device: auto, max_length: 512, batch_size: 16`。
- **控制什么**：`shadow: false` 时 cross-encoder 挂在**在线聊天链路**（container.py:151-162）；`shadow: true` 则仅实验平台可用、在线不挂。`top_n` 是每次重排最多打分的候选数（延迟上限阀）。
- **调整后果**：关掉（enabled:false 或 shadow:true）→ 在线检索回到纯向量序，首条命中可能变差但每问省 ~5s CPU 推理；`top_n` 调小 → 更快但深位候选无缘翻盘。种子语料实测：开重排使 recall@5 1.000→0.950（有翻车案例），说明重排不是无脑正收益——这正是要保留开关的原因。
- **推荐实验**：实验平台跑 reranker=none vs bge-reranker 各两次对比（不动在线）；想动在线就翻 `shadow`，重启，重跑 V4 比较延迟与命中。
- **恢复**：yaml 改回 + 重启。风险：中（在线延迟明显变化）；模型加载失败会优雅降级为不重排（有日志）。

#### 6. `llm.glm.temperature`（同 yaml）
- **默认**：yaml 当前 `0.05`（工厂缺省同为 0.05，`llm/factory.py:51`）。
- **控制什么**：GLM 生成随机性。低=稳定复读证据；高=发散。
- **调大后果**：同题多问答案措辞漂移，引用对齐度可能下降；对 db 路由无影响（固定文案+表格）。
- **推荐实验**：0.05 vs 0.7 各问同一问题 3 次，对比答案稳定性。
- **恢复**：yaml 改回。风险：低。

#### 7. 超时组（同 yaml：`llm.glm.timeout_seconds: 60`、`llm.ollama.timeout_seconds: 60`、`embedding.zhipu.timeout_seconds: 60`；`retrieval.query_rewrite.timeout_seconds: 2.0`）
- **控制什么**：对应外呼的放弃阈值；GLM 超时后走 Ollama 兜底（`enable_fallback: true`），再失败落「暂时不可用」文案。
- **调小后果**：偶发长推理被砍→兜底文案变多；调大→用户等待变长。已知事实：GLM 真实一次调用可达 10.4s（02 实测），别把 GLM 超时调到 10s 以下。
- **推荐实验**：GLM timeout 临时设 1，验证兜底链路真实工作（预期看到降级文案而非 500）。
- **恢复**：yaml 改回。风险：低。

#### 8. row_filters / role_fields（local yaml `governed_query.catalog[]`，**当前未启用**——example 里是注释示例）
- **控制什么**：行级过滤 / 列白名单，按角色。启动时强校验（占位符必须声明、SQL 白名单规则），配错=进程起不来（响亮失败是特性）。
- **调整后果**：见 V7/V8。启用后 `admin` 之外角色的可见面收窄。
- **推荐实验**：V7/V8 全流程。
- **恢复**：删除 local yaml 追加段 + 重启。风险：中（配错阻断启动——先在测试里跑 `test_gate_p9.py` 找手感）。

#### 9. `sensitive_fields` / `max_rows`（example yaml catalog 条目内，当前 `sales_order_detail`：3 个敏感列、max_rows 1）
- **控制什么**：结果期掩码列与截断行数（超限加 `result_truncated` 警告）。
- **推荐实验**：local 覆盖把 `CELLPHONE` 移出 sensitive_fields，重启后 V6 看该列现原值——理解「掩码在结果期、非 SQL 期」。**做完必须改回**。
- **恢复**：删覆盖段。风险：中（真实手机号暴露给带 key 的调用方）。

#### 10. chunk 大小〔代码级——yaml 里的同名项是死配置〕
- **真实位置**：`domain/retrieval/chunker.py:15` `DEFAULT_MAX_CHARS = 600`（硬编码）。yaml 的 `retrieval.chunk_size: 500`/`chunk_overlap: 50` 与 `knowledge_admin.chunking.*` **均未接线**（02 已确认；本次复核仍如此）。**不存在可配置的 chunk_overlap——当前分块无重叠机制**。
- **调整后果**：调大→单 chunk 语境更完整但 top_k=5 的总 prompt 更长、定位粒度变粗；调小→引用更精准但跨句语义被切碎。
- **推荐实验**：分支上把 600 改 300，对种子 KB 跑 `reprocess` 全部文件，再实验平台对比 IR 指标；**不要在主分支做**。
- **恢复**：`git checkout` + reprocess 回来。风险：中（需全量重嵌入，费 embedding 配额）。

#### 11. 对话记忆窗口 `max_rounds`〔代码级〕
- **真实位置**：`domain/context/window.py:9` 函数默认值 `max_rounds: int = 5`；调用点 `chat_service.py:145` 未传参。寒暄轮判定复用 `resolver.py:19 _GREETING_RE` + `:21 _MIN_COMPLETE_QUESTION_LEN=6`。
- **控制什么**：每次问答送给模型的历史上限（5 个**有效**轮，寒暄轮不占名额）；前端展示不受影响。
- **调整后果**：调大→长对话上下文更全但 token 成本上升；调小→跨轮指代（「它呢？」）更早失忆。
- **推荐实验**：连续问 7 轮实质问题后用代词追问，观察第 1–2 轮信息已不被引用——确认窗口生效；对照 `spans.jsonl` 里 `history_turns` vs `history_turns_raw`。
- **恢复**：代码级，同 10。风险：低。

#### 12. `OBSERVABILITY_RETENTION_DAYS`（`.env` 可设，默认 30）+ 清理脚本
- **控制什么**：`scripts/maintenance/prune_observability.py --days N --log-dir … --database-url …` 删除超期 JSONL 行 + 已投递 outbox 行 + 超期 evidence；**未投递 outbox 行永不删**。
- **推荐实验**：`--days 0` 在**备份 logs/ 与 data/app.db 之后**跑一次，验证保留铁律。
- **恢复**：从备份还原。风险：高（删数据）——务必先备份。

#### 13. 不存在的参数（防止误找）
「相似度阈值」与「hybrid 权重」**当前代码中不存在**：`RetrievalPlanner.plan` 是纯 top-k 截断+table-fact 前置，无 min_score 过滤、无加权融合参数（planner.py 全文可证）。yaml 里 `min_probe_score/min_evidence_score/top_collections` 等是 V1 迁移遗留的未接线配置。若面试/评审被问到，正确回答是「当前没有，score 只透传到引用展示」。

---

# 故障定位路径

> 每条按「最可能 → 次可能」排序，命中即停。

**症状 1：上传后一直「处理中」**
1. `GET /api/documents/{job_id}`：status 仍是中间态还是已 `failed`（前端轮询上限 200 次×900ms≈3 分钟，超时后 UI 停更但后端可能仍在跑/已终态）。
2. `/logs` 最后一行卡在哪个阶段：`parsing` → 大文件或需 OCR（等 `needs_ocr` 终态）；`indexed` 前后 → embedding 外呼慢，查 `.env` key 与网络。
3. 后端控制台有无异常栈；若进程中途重启过 → **BackgroundTask 无恢复机制，job 永久卡死是已知缺口**，用 `POST /api/admin/files/{file_id}/reprocess` 幂等重跑。

**症状 2：问答无引用**
1. SSE `route` 事件：不是 `doc/hybrid` 就不该有引用（chat 路由零检索是设计）——检查前端是否真的传了 `kb_id`。
2. `retrieval` 事件 `vector_hits`=0？→ `GET /api/admin/vector/collections` 看该 KB 生效 collection 行数；行数为 0 → 文件没入库成功或激活了空版本（V12/V13 流水）。
3. 文件被禁用（V3 的 enabled 过滤）。
4. 有 hits 仍拒答 → 证据存在但生成器判定不可答；查 `evidence/{request_id}` 看模型实际看到什么。

**症状 3：SSE 中断**
1. 收到 `error` 事件？→ 后端异常被兜底成 `ErrorEvent`，看 uvicorn 栈定位真因（契约保证 error 后无 delta）。
2. 无 error 且流断 → 网络/代理层：确认走的 Vite 代理（5173→5100）而非直连错端口；`curl -N` 直连 5100 复测排除前端因素。
3. GLM 返回空字符串（已知观察）：不报错、零 delta、前端兜底「已完成，但没有生成可展示内容」——这不是流中断，是模型行为，根因待独立确认。

**症状 4：DB 查询被拒绝**
1. 拒答文案是「缺少查询条件」→ 槽位没抽到：订单号格式必须 `RD\d{8,16}`。
2. 审计行 `outcome`：`denied` + policy 码 → 角色不在该 catalog 条目 `roles` 白名单；`error` + `SqlExecutionError` → 真实库连不上（Oracle 可达性待独立确认，dev 断网属常态）。
3. 启动就崩 → catalog 校验失败（改过 governed_query 段，占位符/白名单规则违例）。

**症状 5：Outbox 未投递**
1. `SELECT … FROM observability_outbox WHERE delivered_at IS NULL`：看 `last_error`——最常见是 `logs/query_log` 目录写权限。
2. 修好 sink 后随便发一次请求（enqueue 触发 best-effort drain）或重启（启动 drain batch=100）即补投；**没有独立定时器**，长时间无请求=积压不消化是设计现状。
3. 行反复失败 `attempts` 疯涨 → 无最大重试/死信机制，人工修根因是唯一解。

**症状 6：重建索引后答案异常**
1. 确认激活的版本 chunk_count>0（`index_versions`），空版本被激活=检索走空 collection。
2. rebuild 静默跳过了原始文件缺失的条目——对照 report 的 `per_file_chunk_counts` 与 KB 文件数。
3. 想「切回去」→ 记住 retired 不能再 activate（V14），重建新版本才是正路。

**症状 7：页面数据为空**
1. 控制台类页面：右上角 key 失效（401→前端清 key 进 permission-denied 态）→ 重新登录输入 `<API_KEY>`。
2. `VITE_AI_CONSOLE_MOCK` 必须是 `false`（`apps/web/.env.local`），否则看的是 mock。
3. 对应 flag 是否开（403 → `.env` 的 `FF_V2_*`）。
4. 观测类页面空 → `FF_V2_OBSERVABILITY` + 是否真的发生过请求（`queries.jsonl` 行数）。
5. 实验/检索分析页空 → `experiment_runs` 表空 → 跑 `scripts/demo/seed_demo.py runs` 或实验页跑一次。
6. 重启后全空且后端是 memory 模式 → 一切符合预期，切回 sqlite。

---

# 项目负责人问题库

**L1 · 能说清功能**

| 问题 | 回答要点 | 对应章节 | 验证动作 |
|---|---|---|---|
| 这个系统解决什么问题、由哪几块组成？ | 企业 RAG+受管数据问答：上传入库 / 五路由问答（doc/db/hybrid/chat/clarify）/ 治理观测控制台；单进程 FastAPI + SQLite + JSONL | 01 总体架构 | 打开 /admin/overview 讲一遍每个卡片 |
| 一份文件上传后经历什么？ | uploaded→parsing→chunked→indexed→ready 状态机；表格走 D5 映射；600 字符分块；幂等重建 | 02 链路 1 | V1 |
| 为什么答案带引用？引用可信在哪？ | CitationItem 端到端单一真源、白名单字段、无证据必拒答 | 02 链路 3 | V4+V5 |
| 问「订单 RDxxx」为什么不会被注入？ | SQL 是启动期校验的白名单模板，用户输入只进绑定参数 | 02 链路 4 | V6 |

**L2 · 能追踪数据**

| 问题 | 回答要点 | 对应章节 | 验证动作 |
|---|---|---|---|
| 给你一个 request_id，你能查出什么？ | 11 个位置：Network/SSE/日志/SQLite/Outbox/audit/Evidence/Span/Message/Manifest/collection | 本文速查表 | 拿 V4 的 id 全表走一遍 |
| 审计和 QueryLog 的可靠性等级为何不同？ | audit=must-not-lose 走 outbox 写前落库；QueryLog/Evidence/Span=fire-and-forget | 02 链路 6 | V10 |
| release_id 从哪来、盖到哪？ | snapshot 脚本生成→启动钉住→四类记录同值；进程内不可变 | 02 链路 8 | V17 |
| 一条消息如何对应到一次请求？ | `chat_messages.request_id` 挂 SSE start 的 id | 02 链路 5 | V15+速查表 |

**L3 · 能定位故障**

| 问题 | 回答要点 | 对应章节 | 验证动作 |
|---|---|---|---|
| 上传卡住你先看什么？ | job.status→logs 阶段→控制台栈；崩溃即永久卡（无恢复），reprocess 兜底 | 故障 1 | 亲手 kill 进程复现一次卡死+reprocess 救回 |
| 哪些失败是静默的？ | memory 后端审计丢失、Evidence/Span 写失败、会话镜像失败、GLM 空返回、manifest 坏文件被静默丢弃 | 02 链路 9 | 挑两个复现 |
| 检索命中为 0 的排查序？ | route→vector_hits→collection 行数→enabled→版本指向 | 故障 2/6 | V3 禁用复现 |
| Outbox 积压会自愈吗？ | 不会自动定时消化；靠下一次请求/重启触发 drain；未投递永不清理 | 02 链路 6 | V10-V11 |

**L4 · 能安全调参数并验证**

| 问题 | 回答要点 | 对应章节 | 验证动作 |
|---|---|---|---|
| 怎么科学对比 top_k=5 vs 10？ | 用实验平台（真透传+标注集 IR 指标+确定性重复），不动线上 | 参数 4 | 4 组×2 次矩阵 |
| 开重排一定更好吗？ | 不是：recall@5 实测 1.000→0.950 的翻车样本存在；换来的是排序质量与延迟成本 | 参数 5 | reranker on/off 对比实验 |
| row_filters 配错会怎样？ | 启动即失败（占位符必须声明、SQL 白名单校验）——响亮失败是特性 | 参数 8 | V7 故意配错一次看启动报错 |
| chunk_size 在哪调？ | 陷阱题：yaml 里的是死配置，真实是代码常量 600；改=代码级实验+全量重嵌 | 参数 10 | 分支实验 |

**L5 · 能在面试中解释设计取舍**

| 问题 | 回答要点 | 对应章节 | 验证动作 |
|---|---|---|---|
| 为什么 Outbox 只收审计不收全部记录？ | 可靠性分级：must-not-lose vs 锦上添花；全进 outbox 会把单进程写放大拖垮主流程 | 02 链路 6 | 讲清 V10 观察 |
| 为什么“伪流式”而不是真流式？ | Generator 协议返回 str、GLM 请求 stream:false；真流式是协议级改造非开关；前端打字机解耦补偿体验 | 02 链路 3 | 指出 `_stream_text` 与 typewriter 的分工 |
| 为什么指标宁可显示 0/—也不估算？ | 「不实现就写 0/None 并注明」铁律；直到有相关性标注集（retrieval_cases_v1.jsonl）才给真值——诚实优先于好看 | 02 链路 8 + 本文头注 | 对比实验页真值与 02 记载的历史占位 |
| 为什么前端是会话权威、服务端只镜像？ | 可用性优先：501/断网不阻塞聊天；代价是镜像可能缺条目——与审计的取舍相反，体现分级 | 02 链路 5 | V15 讲边界 |
| 回滚设计的现状是诚实的吗？ | 数据保留了（旧 collection 不删）但状态迁移未实现；当前回滚=再造新版本；这是已登记缺口非隐瞒 | 02 链路 7 | V14 |

---

# 文档维护规则

1. 系统接管审查文档**永远只有三份**：`01-system-overview.md`（全景与资产目录）、`02-core-dataflows.md`（链路白盒）、`03-owner-verification-playbook.md`（本文，验证与运维手册）。
2. P10（数据集注册/release 状态迁移）、P11（trace 导出适配器）或任何新功能落地后：能力/表/接口进 01 对应表格；新链路或链路变更进 02（可加「链路 N」小节）；新验证项/参数/故障模式进本文对应章节。**不再新建第四份文档，不拆散文件**。
3. 每次更新在被改文档头部标注日期与所锚定的 commit；被后续提交推翻的旧结论就地标「已被 <commit> 取代」，不删除原文（保留审查历史）。
4. 本文验证矩阵的勾选状态属于负责人个人进度，重大版本升级（如 P10 落地）后应清空复勾。
