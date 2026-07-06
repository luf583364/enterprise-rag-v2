# 计划 A：上传去重（内容哈希）+ 改名 + 替换文件（Claude 定契约，Codex 实现，Claude 复核）

> 2026-07-06。业主已拍板方案方向（内容哈希判重、改名走纯元数据、替换复用 file_id 全量重建，
> **不做**分块级 diff 复用）。本文冻结契约与边界；Codex 按任务清单实现；Claude 按"审核点"复核后提交。
> 独立计划，与《chat_memory_window_plan.md》无依赖，可并行。

## 1. 现状（已核实，2026-07-06）

- [documents.py:68](../../apps/api/app/api/documents.py) `file_id = uuid.uuid4().hex`——每次上传发全新随机
  UUID，不看文件名、不看内容。同一文件传两次 ⇒ 两个 file_id、两套向量同时存活。**零判重**。
- 上传入口只有一个：`POST /api/knowledge-bases/{kb_id}/documents`（documents.py，FF_V2_TABLE_FACTS 门控）。
  admin.py 的 `_reprocess_job`（约 :288）是"同 file_id + 新 job 状态机 + 重跑 ingest"的现成先例。
- [ingestion_service.py:134-138](../../apps/api/app/application/ingestion_service.py) `delete_by_file → upsert`
  幂等重建已实现且被测试覆盖；:139 对 `table_fact_repo` 同样 delete_by_file。
- 文件登记表就是 `ingestion_jobs`（[tables.py:76](../../apps/api/app/infrastructure/persistence/tables.py)
  `IngestionJobRow`，"IngestionJob DTO *is* the file record"，file_id 唯一索引）；域模型
  [ingestion/models.py:51](../../apps/api/app/domain/ingestion/models.py) `IngestionJob`；双实现
  `InMemoryIngestionJobStore` / `SqliteIngestionJobStore`（sqlite_registry.py）。**哈希字段挂这张表，不新开表。**
- 引用（citations）的 file_name 取自 chunk 元数据（[citations.py:24](../../apps/api/app/api/citations.py)
  ← EvidenceItem.file_name ← 入库时写入的 metadata）。⇒ 改名若只改登记表，历史引用会显示旧名——
  所以改名必须**同步向量库行元数据**（见 §3-D2），这仍是纯元数据 UPDATE，不触发任何重嵌入。
- `alembic/` 目前只有 .gitkeep（未初始化）。AGENTS.md 铁条："No DB schema change without an Alembic
  revision"。P7/P8 曾靠 create_all 加**新表**（create_all 可建缺失表），但本计划要在**既有表加列**，
  create_all 无能为力 ⇒ 本计划顺带偿还 Alembic 引导债（见 §3-D0）。

## 2. 目标 / 非目标

**目标**：① 同 KB 内容级判重（哈希，不看文件名）；② 改名 = 纯元数据操作；③ "替换文件" = 显式动作，
复用 file_id 全量重建。**非目标**：跨 KB 全局判重（KB 隔离是产品语义）；分块级 diff 复用（业主已否，
幂等重建亚秒级足够，diff 易在编辑边界产生分块错位的隐蔽 bug）；前端 UI 改造（KnowledgeView 正被另一
会话大改，本计划**后端 + 类型镜像 only**，409 暂走现有通用上传报错展示）；秒传/断点续传。

## 3. 任务分解（建议实现顺序；总规模控制在 ≈400 行/PR，可拆 2 个 PR：D0+D1 / D2+D3）

### D0 Alembic 引导 + content_hash 列
- 初始化 `apps/api/alembic/`（env.py 指向 `app.infrastructure.persistence.db.Base.metadata`，
  URL 读 `Settings.database_url`）；revision-0 = 当前全量 schema 基线（`alembic stamp` 兼容既有
  dev 库：文档写明对已存在的 data/app.db 先 `alembic stamp <rev0>` 再 upgrade）。
- revision-1：`ingestion_jobs` 加列 `content_hash: String(64), nullable=True, index=True`
  （nullable——存量行无哈希，判重查询自然跳过它们）。
- `IngestionJob` 域模型加 `content_hash: str | None = None`；sqlite_registry 读写映射同步。
- **铁律 #10 镜像**：IngestionJob 是 documents.py 的 response_model，加字段即上线契约变更 ⇒
  同 PR 更新 `apps/web/src/types/admin.ts` 对应类型（可选字段；该文件另一会话有 +5 行未提交
  改动，注意 rebase 沟通，勿覆盖其 uploaded_at/created_at/updated_at 新增）。shared-types 若有
  镜像同样补。

### D1 上传判重
- 位置：[documents.py:59](../../apps/api/app/api/documents.py) `content = await file.read(...)` 与
  validate 之后、`file_id` 生成之前：`content_hash = hashlib.sha256(content).hexdigest()`。
- 判重谓词**单一来源**（铁律 #2）：jobs store 新增方法
  `find_by_content_hash(kb_id: str, content_hash: str) -> IngestionJob | None`
  （两个实现都加；in-memory 线性扫即可）。匹配范围：同 kb_id、`status != failed` 的任意记录
  （failed 允许重试原文件；needs_ocr 视为"已存在"——同字节重传必然复现同结果，拦下是对的）。
- 命中 ⇒ `409 {"code":"duplicate_content","message":"该内容已存在于文件 <file_name>",
  "existing_file_id":..., "existing_file_name":...}`，**不生成 file_id、不落盘、不跑 embedding**。
- 未命中 ⇒ 原流程，新 job 带上 content_hash 入库（同步/异步两条路径都要带）。

### D2 改名（纯元数据）
- `PATCH /api/knowledge-bases/{kb_id}/files/{file_id}` body `{"file_name": str}`（新 pydantic
  请求模型，空串/超长 422；未知 file_id 404）。
- 三处同步、零重嵌入：① jobs store 里该记录的 file_name；② 向量库该 file_id 全部行的
  metadata.file_name——vector store 协议加 `update_file_name(collection, file_id, file_name) -> int`
  （sqlite：读行改 JSON 回写，一个事务；memory：dict 改写；**不碰 embedding 列**）；③ table_facts
  若行内冗余存了 file_name（Codex 实现时核实 TableFact 模型），同样 UPDATE。
- 返回更新后的 IngestionJob。collection 经 `ingestion_service.collection_for_kb(kb_id)` 解析，
  与入库同源（铁律 #2）。

### D3 替换文件（显式动作，区别于新建上传）
- `POST /api/knowledge-bases/{kb_id}/files/{file_id}/replace`，multipart 同上传（file +
  async_mode），未知 file_id 404。
- 流程：read → validate → sha256；若 `new_hash == 旧 content_hash` ⇒ 409 duplicate_content
  （"内容与现有文件一致，无需替换"）；否则完全照 `_reprocess_job` 先例：同 file_id + 同 job_id
  重建 fresh IngestionJob（file_name 保留旧值，content_type/content_hash 取新值），
  `file_store.save` 覆盖原始字节，重跑 `ingest()`——旧 chunk/facts 由既有 delete_by_file 自动清，
  index_versions/registry 不受影响。async_mode 行为与上传一致（BackgroundTasks + 进度轮询）。

## 4. 验收门（Codex 写测试，全绿才算完；测试即审批）

1. 同 KB、同字节、不同文件名 ⇒ 409；jobs 数、向量行数、embedder 调用次数（spy）均不变。
2. 同字节传到另一 KB ⇒ 200（KB 隔离）。
3. 先前 failed 的同字节重传 ⇒ 200（允许重试）。
4. 改名 ⇒ 登记表新名 + 向量元数据新名 + embedder 零调用；集成：doc 路由问答的 citation
   file_name 显示新名。
5. 替换（新字节）⇒ file_id 不变、旧 chunk 消失、新 chunk 存在、content_hash 更新；
   替换（同字节）⇒ 409。异步替换进度可轮询至 ready。
6. Alembic：空库 `upgrade head` 与"存量库 stamp+upgrade"双路径都通过；两个 store 实现
   经同一套参数化测试（现行 persistence 测试模式）。
7. 全量 pytest + vitest（types 镜像编译）绿；`tests/evaluation/` 相关回归不动。

## 5. Codex 边界与审核点

- **可改**：documents.py、ingestion/models.py、sqlite_registry.py、job_store.py、vector_store
  两实现、tables.py、alembic/、schemas（新请求模型）、types/admin.ts（仅加可选字段）、测试。
- **不可改**：KnowledgeView.vue 及任何 apps/web 组件（另一会话在改）；chat 路径；ingest() 语义；
  admin.py（时间戳改动未提交，绕开——新端点全放 documents.py）。
- 实现完**不提交**，留工作区给 Claude 复核（P9 交接模式）。
- Claude 审核点：哈希判重谓词是否单点；409 形状与 UploadRejected 风格一致；改名三处同步是否
  完整（尤其 table_facts 核实结论要写进 PR 说明）；alembic env 是否真读 Settings；镜像文件
  是否同 PR；测试是否真的断言"零重嵌入"。

## 6. Codex 启动提示词（复制整段直接投喂）

```text
你是 Codex，在仓库 E:\TraeWorkStation\enterprise-rag-v2 内工作。先读 AGENTS.md（治理规则），
再读 docs/decisions/file_dedup_replace_plan.md——它是本次唯一规格（2026-07-06 Claude 拟定、
业主已批）。任务：完整实现规格 §3 的 D0-D3，并让 §4 验收门 1-7 全绿。

硬性纪律（违反任何一条 = 交付作废）：
1. 只改规格 §5"可改"清单内的文件；"不可改"清单（KnowledgeView.vue、任何 apps/web 组件、
   chat 路径、ingest() 语义、admin.py）绝对不碰。新端点全部放 documents.py。
2. 工作区存在另一会话的未提交改动（apps/web 多处、apps/api 的 admin.py/chat.py/config.py 等）：
   不要动它们、不要"顺手修复"、不要 checkout/revert 任何不是你写的东西。唯一交集：
   apps/web/src/types/admin.ts 也有他人未提交改动，而 D0 需要你给 IngestionJob 的 TS 镜像
   追加一个可选字段——只做纯追加（字段名与文件内现有命名风格一致），不重排、不重格式化其余部分。
3. 全程禁止 git add / commit / push。做完留在工作区，Claude 复核后提交（P9 交接模式）。
4. 后端测试：cd apps\api 后 .venv\Scripts\python.exe -m pytest app\tests -q。
   conftest.py 已钉死测试 env（APP_ENV=test、FF 全 false）——严禁通过改根目录 .env 来"修"测试。
5. data\app.db 是已灌好的演示数据库（KB pdf + 3 文件 + 9 条实验记录），严禁删除/清空/在其上
   试验迁移。Alembic 两条路径（空库 upgrade head / 存量库 stamp+upgrade）一律在 pytest 里用
   tmp_path 临时库验证；真实 data\app.db 的迁移由 Claude 复核时执行。
6. 哈希判重谓词只能有一个实现点（find_by_content_hash，两个 store 各自实现同一签名）；
   409 响应形状照 §3-D1 冻结的字段，不增不减。
7. 遇到规格没写死、且猜错会返工的业务语义（例如 table_facts 是否冗余存 file_name 的核实结论）：
   把核实过程与结论写进交付报告；真正的歧义列问题清单，不要自行发明语义。

实现顺序：D0（alembic 引导 + content_hash 列 + 模型/映射/TS 镜像）→ D1（判重）→ D2（改名）→
D3（替换）。每步跑对应 gate 测试；最后全量 pytest + （因 admin.ts 变更）cd apps\web 后
npm test 与 npx vue-tsc -b。

交付报告（纯文本）：改动文件清单（新增/修改分列）、§4 每个 gate 的证据（测试名+结果行）、
alembic revision id 与两条验证路径输出、table_facts 核实结论、未决问题清单（若有）。
```

—— 拟定：Claude（2026-07-06，基于业主当日决策）。状态：待 Codex 实现。
