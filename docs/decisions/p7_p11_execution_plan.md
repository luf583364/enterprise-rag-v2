# P7–P11 平台化实施计划（Claude 搭框架，Codex 实现，Claude 复核）

> 2026-07-03。分工与 P0–P4 相同：**Claude 定契约/骨架/验收门，Codex 实现，Claude 复核提交**。
> 本计划是 `platform_vision_p6plus.md`（含其 §7 2026-07-03 校准更新）的执行细化，
> 是 P7–P11 的唯一实施依据。P6（可复现性主轴）已完成（commit ccf9879，`docs/reports/p6_report.md`）。
> 前置事实：P0–P4 全部完成并实测（`docs/reports/p0..p4_report.md`）；release 打点已在线
> （每条 QueryLogRecord/AuditRecord 携带 release_id）。

## 全局铁律（每阶段适用，违反 = 阶段不通过）

沿用 P0–P4 计划的铁律 1–7（SSE 契约冻结 / DTO 镜像清单 / 参数化 SQL 与治理行为不动 /
离线飞轮不碰在线路径 / 冻结评测集只读 + promote 隔离门 / 不引入多租户·真实用户体系·
消息队列·微服务·向量集群，单进程 FastAPI + BackgroundTasks + SQLite 是全部执行基建 /
V1 两仓只读、新依赖需报告说明），并新增：

8. **外发脱敏用 HMAC/令牌化，永不裸 SHA256**。订单号/手机号是定长可枚举格式，裸哈希
   等于可暴力反查。HMAC 密钥走 SecretProvider（P9），不进 git、不进日志、不进导出。
9. **Outbox 只收"绝不能丢"类**：DB 审计、策略拒绝、release/rollback 操作、admin 操作、
   外发导出记录。chat 查询日志、span、evidence 保持 fire-and-forget 直写。禁止把所有
   记录都塞进 outbox（源文档 §2 提案 4）。
10. **可观测性记录的演进规则**（P6 判例）：加可选字段不 bump schema_version；改形状才
    bump。每个新持久化产物在缺失时必须优雅降级（无 release → None，无 outbox → 直写，
    无索引版本 → 旧 collection），启动永不因缺产物而失败。
11. **不实现就写 0/None/"—" 并注明，禁止编造**（P3 判例：Recall/MRR/nDCG 占位）。任何
    指标、状态、版本号，来源必须是真实计算或显式占位，二者必居其一。

## 骨架清单（本次提交已就位，Codex 填 NotImplementedError / 占位测试体）

| 文件 | 内容 | 阶段 |
|---|---|---|
| `infrastructure/persistence/tables.py` | 新增 `OutboxRow` `EvidenceRow` `IndexVersionRow` `DatasetVersionRow` | P7/P8/P10 |
| `infrastructure/observability/outbox.py` | `SqliteOutboxStore`（enqueue/pending/mark_delivered/mark_failed） | P7-1 |
| `application/outbox_worker.py` | `drain()`（按 kind 分发投递 + 重试记账 + 启动清欠） | P7-1 |
| `infrastructure/observability/evidence_store.py` | `SqliteEvidenceStore`（save/get，content/result hash） | P7-2 |
| `domain/observability/span.py` | `SpanRecord`（OTel 兼容命名，真实执行期记录，非聚合伪造） | P7-4 |
| `domain/governance/classification.py` | 数据分级 taxonomy（**可用实现**，非骨架；业主可改表） | P7-4/P11 |
| `scripts/maintenance/prune_observability.py` | 保留期清理（JSONL 行 + evidence/outbox 已投递行） | P7-3 |
| `api/observability.py` | 新增 501 骨架：`GET /evidence/{request_id}`、`GET /spans/{request_id}`、`GET /export-health` | P7/P11 |
| `domain/knowledge_base/index_registry.py` | `IndexVersionRegistry` 骨架（create/mark_ready/activate/active_collection/list） | P8 |
| `infrastructure/secrets.py` | `SecretProvider` 协议 + `EnvSecretProvider`（**可用实现**） | P9 |
| `domain/evaluation/dataset_registry.py` | `DatasetRegistry` 骨架（register 内容寻址 / get / list） | P10 |
| `scripts/release/transition.py` | release 状态迁移脚本骨架（activate/retire/rollback，经 outbox 记审计） | P10 |
| `application/trace_export.py` | `TraceExportProjector` 骨架（classify→redact→HMAC→sample） | P11 |
| `infrastructure/export_adapters.py` | `ExportAdapter` 协议 + `NullAdapter`（可用）+ `FileAdapter` 骨架 | P11 |
| `tests/test_gate_p7..p11.py` | **验收门本体**：unskip 测试 = 现契约 pin（必须始终绿）；skip 测试 = 阶段规格 | 全部 |

## 阶段任务与收尾门

进入下一阶段的唯一条件：当前阶段 Gate 全绿。测试即审批。

### P7 可靠 Trace / Evidence / 审计（Codex 从这里开始）

- **P7-1 Outbox + worker**：`SqliteOutboxStore` 全方法；`outbox_worker.drain()`；
  `DbService` 增加可选 `outbox` 注入 —— 有 outbox 时 `_record_audit` 改为
  **先落库再返回**（enqueue 提交即返回，投递交给 drain），无 outbox 时行为不变
  （内存后端/现有测试零改动）。`api/admin.py` 的 vector-clear 审计同样走 outbox。
  drain 触发：进程启动时清一次欠账 + 每次 enqueue 后同步小批量 best-effort drain
  （单进程无 MQ，够用且不丢）。投递失败：attempts+1、last_error 记录、留在队列。
- **P7-2 Evidence Store**：`SqliteEvidenceStore.save/get`；`chat_service` 增加可选
  `evidence_store` kwarg（与 P0-2 generator、P6 release_id 同一先例），doc/hybrid 路由
  在 citations 事件后 fire-and-forget 持久化：request_id（PK）、release_id、kb_id、
  standalone_query、content_hash（按序 evidence preview 文本的 sha256）、result_hash
  （最终答案文本 sha256）、items_json（CitationItem 白名单形状，含 preview 不含路径）、
  created_at。`GET /api/observability/evidence/{request_id}` 由 501 改真实：200/404。
- **P7-3 Core/Restricted 拆分 + 保留期**：`/api/observability/queries`、
  `/queries/{request_id}`、`/evidence/{request_id}` 无有效 API key（`resolve_role`
  返回非 admin）时：`answer_preview` 与 evidence 的 `standalone_query`、
  `preview_text` 替换为 `"[restricted]"`（Core 视图）；带 key 全量（Restricted 视图）。
  `prune_observability.py` 实现：`--days N`（默认读 `Settings.observability_retention_days`，
  该字段 Codex 添加，默认 30），删除超期 JSONL 行（queries/audit/spans）+ 已投递
  outbox 行 + 超期 evidence 行。**未投递的 outbox 行永不删**（绝不能丢类）。
- **P7-4 Span + 分级 taxonomy**：`JsonlSink` 增加 `record_span/read_spans`
  （spans.jsonl；NullSink 相应 no-op；协议方法为可选，调用处 hasattr 守卫——与
  read_queries 现行模式一致）；`chat_service` 在现有阶段边界（context/route/
  retrieval/answer）fire-and-forget 记录**真实执行期** span（trace_id=request_id，
  OTel 风格 name：`chat.context` 等，attributes 只放已脱敏聚合值，禁止原文）。
  `GET /api/observability/spans/{request_id}` 由 501 改真实。
  classification.py 已是可用实现，Codex 不改语义，只在 P11 消费。

**P7 Gate**：`test_gate_p7.py` 零 skip；全量后端 + 前端门绿；手工脚本（贴报告）：
sqlite 后端起服务 → 发一条 db 路由消息 → **杀掉 JSONL sink 目录写权限或指向只读路径
使投递失败** → 确认 outbox 留存未投递行 → 恢复 → drain 后 audit 出现且 outbox 标记
已投递；GET evidence/{rid} 无 key 看到 [restricted]，带 key 看到全量。

### P8 KB / 索引版本化

- **P8-0（前置修复）按 KB 路由 collection**：现状：`KnowledgeBase.collection_name`
  声明了 `kb_{kb_id}` 但从未被消费，ingestion/retrieval 全部写死共享
  `_COLLECTION="kb_default"`，靠 metadata 过滤区分（P6 校准 §7c 发现）。改法（缝已定）：
  `RetrievalPlanner.__init__` 增加 `collection_resolver: Callable[[str | None], str]`
  （None → 默认 collection，向后兼容）；`api/documents.py`/`api/admin.py`/
  `application/ingestion_service.py` 的 upsert/delete/count 全部改为经 resolver 取
  collection。迁移：旧数据留在 kb_default，resolver 对"无索引版本记录的 KB"回落
  kb_default —— **零迁移脚本，读时兼容**。
- **P8-1 IndexVersion 对象**：`IndexVersionRegistry` 全方法。collection 命名
  `kb_{kb_id}_v{n}`，**永不覆写旧版本**（rebuild = 新版本）。`activate` 保证每 KB
  恰一个 active。`active_collection(kb_id)`：active 版本的 collection，无任何版本时
  回落 `kb_default`（见 P8-0）。
- **P8-2 Index Build Job + 验证报告**：重建任务 = 对该 KB 全部 raw 文件在**新 collection**
  重跑 ingest（复用 IngestionService，job 复用 P1-1 的 stage/progress/logs 机制），
  完成后产出验证报告（chunk 计数对比、抽样 3 条真实查询在新旧 collection 的命中数对比，
  存 IndexVersionRow.validation_json），人工（或 gate 测试）确认后 activate。
- **P8-3 release manifest 升级**：`snapshot.py` 的 `index_map` 占位 hash 替换为真实
  `{kb_id: active_index_version_id}`；hash 公式不变（值变了 manifest_hash 自然变）。

**P8 Gate**：`test_gate_p8.py` 零 skip；全门绿；手工：建 KB → 传文件 → 问答有引用 →
重建到 v2 → activate → 同一问题引用仍正确且来自 v2 collection → 旧 v1 collection
仍存在未被删（回滚资产）。

### P9 DB 治理加固

- **P9-1 SecretProvider 接线**：`EnvSecretProvider` 已可用。`infrastructure/db/factory.py`
  构建连接时密码改为经 `container.secret_provider` 解析（配置里写 `${VAR}` 已有的 env
  展开保持兼容——SecretProvider 是显式缝，为业主后续换 vault 留位）。P11 的 HMAC 密钥
  同源。**不接任何真实 vault**（业主未选型）。
- **P9-2 行级策略注入**：`QueryCatalogItemConfig` 增加可选 `row_filters: dict[str, str]`
  （role → SELECT-only WHERE 片段，占位符绑定，进 `_validate_catalog_sql` 同套校验：
  无分号/无禁词/占位符必须在 required+optional slots 内）。`sql_builder`/`policy` 在
  匹配 role 有片段时 AND 进查询。**默认空 = 行为完全不变**。
- **P9-3 role→字段矩阵**：`QueryCatalogItemConfig` 增加可选
  `role_fields: dict[str, list[str]]`（role → 允许返回的 result_fields 子集）；
  `result_policy` 在有配置时按 role 裁剪列。**默认空 = 现行为**。矩阵内容是业主真值，
  框架只做机制 + example.yaml 里给注释掉的示例。
- **P9-4 审计先行确认**：P7 outbox 已保证 db 审计先落库；P9 补 gate 断言：
  策略拒绝（denied）路径的审计在响应返回前已在 outbox/sink 可见。

**P9 Gate**：`test_gate_p9.py` 零 skip；全门绿；手工：example 配置加一条带 row_filter +
role_fields 的目录项 → 不同 role 查同一单号，行数/列数不同且审计各自可见。

### P10 实验与 Release 治理

- **P10-1 Dataset Registry**：`DatasetRegistry` 全方法（register = 内容寻址：文件
  sha256 → version id，重复注册同内容幂等返回同版本）。启动时把
  `tests/evaluation/regression_cases_v2.jsonl` 注册为 `frozen-v2-behavior@v1`。
  `ExperimentService.run` 改为经 registry 取数据集并把 `dataset_version` 记入
  ExperimentRun（契约加字段，走镜像清单）。
- **P10-2 相关性标注支持**：数据集行可选字段 `relevant_ids: list[str]`（标注该 query
  应命中的 chunk/fact id）。**有标注的用例才计算** Recall@5/10、MRR、nDCG（真实计算），
  无标注继续 0.0 占位 + 汇总里报 `annotated_ratio`。这是对 P3 已批复占位的正式补完机制，
  标注内容本身是业主/后续工作，机制先就位。
- **P10-3 Release 状态迁移（轻量）**：`transition.py` 脚本实现
  `activate <release_id>` / `retire <release_id>` / `rollback`（回上一个 retired→active），
  每次操作经 outbox 记 `release_op` 审计（kind 已在 P7 分发表预留）。**无 HTTP 写接口**
  （P3-3 判例延续）；validate/approve/shadow/canary 完整状态机仍按源文档 §19 缓期——
  单人阶段 activate/retire/rollback 三态够用，状态字段命名与源文档对齐以便后续扩展。

**P10 Gate**：`test_gate_p10.py` 零 skip；全门绿；手工：注册一份带 3 条 relevant_ids
标注的小数据集 → run 实验 → 这 3 条产出非零 Recall/MRR（真实计算）→ transition
rollback → GET /releases 的 active 指回前一版且 outbox 有 release_op 审计。

### P11 外部可观测性适配器

- **P11-1 Trace Export Projector**：`TraceExportProjector.project(record)` 流水线：
  按 classification.py 分级 → restricted 类**整条丢弃**、confidential 字段按
  ExportPolicy redact/hash → hash 一律 `HMAC-SHA256(secret_provider("TRACE_EXPORT_HMAC_KEY"))`
  （铁律 8；密钥缺失 = 导出整体禁用，记 export-health 异常，**绝不回落裸哈希**）→
  确定性采样（`hash(request_id) % 100 < sample_pct`，Settings 加 `trace_export_sample_pct`
  默认 0 = 关）。
- **P11-2 适配器接口 + 健康**：`ExportAdapter` 协议（`emit(batch)` / `health()`）；
  `NullAdapter`（可用，缺省）；`FileAdapter`（写 JSONL 到配置目录——业主选定外部平台前的
  平台无关落地形态）。`GET /api/observability/export-health` 由 501 改真实：
  adapter 名、上次投递时间、失败计数、HMAC 密钥是否就位（布尔，**不回显任何密钥材料**）。
- **P11-3 投递路径**：drain 循环增加 kind=`trace_export` 分发（导出记录经 outbox——
  属"外发导出"必达类，铁律 9 明确列入）。

**P11 Gate**：`test_gate_p11.py` 零 skip；全门绿；手工：配 FileAdapter + sample 100 +
HMAC key → 发消息 → 导出文件里订单号字段是 HMAC 值且与裸 SHA256(同值) 不相等、
restricted 记录不在文件中；卸掉 HMAC key → export-health 报 degraded 且文件不再增长。

## 互相监督协议（沿用 P0–P4，含既有裁决）

- 每阶段收尾产出 `docs/reports/p{N}_report.md`：做了什么/契约改动清单/Gate 执行记录
  （原样贴命令输出）/手工验证 transcript/遗留问题。Claude 按报告+代码独立复核（重跑门、
  重做关键手工步骤）后提交该阶段（Codex 不提交、不 push）。
- 卡壳规则：同一问题尝试 3 次未过 → 写入 `docs/reports/BLOCKERS.md`（现象/已试方案/
  怀疑根因），跳到阶段内其他任务；全部被卡才停下等 Claude。**禁止**为过 Gate 弱化断言、
  跳过测试、伪造数据。
- Gate 测试规则（含 **2026-07-02 裁决**，对 P7–P11 同样生效）：体内只有
  `raise AssertionError("spec placeholder — Codex replaces with the real flow")` 的
  测试，Codex **允许且必须**用实现 docstring 全部要求的真实测试流替换占位体，docstring
  即契约不得删改弱化；有可执行断言体的测试（各文件的 contract pin）只许去 skip、不许改断言。
- 并行提示：另一会话在做前端视觉重构（console 页面/AppShell 等有未提交改动）。Codex
  **不要触碰** `apps/web` 下任何现有文件的样式/布局；P7–P11 本身没有前端任务（评审门
  只要求前端全量门保持绿，即 vue-tsc/eslint/vitest/build 不因后端契约镜像破损而红）。

## Codex 工作提示词（P7 起，逐阶段执行）

```
你在 enterprise-rag-v2 仓库工作。唯一实施依据：
docs/decisions/p7_p11_execution_plan.md（本文件）。先完整读它，再读
docs/decisions/platform_vision_p6plus.md 的 §7 校准更新和 docs/reports/p6_report.md
了解 release 打点现状。

从 P7 开始，按计划实现 P7-1 → P7-2 → P7-3 → P7-4。每个骨架文件的模块/方法 docstring
就是规格：替换 NotImplementedError，保持签名不变。tests/test_gate_p7.py 里 skip 标记的
测试是验收规格：占位体（raise AssertionError("spec placeholder ...")）按 2026-07-02
裁决用实现 docstring 全部要求的真实测试流替换并去掉 skip；contract pin 测试只许去 skip
不许改断言。

收尾条件（全部满足才算 P7 完成）：
1. pytest app/tests/test_gate_p7.py -v 零 skip 零 fail。
2. 全量后端门：pytest 全绿 + ruff format --check . + ruff check . 零告警。
3. 前端全量门保持绿：cd apps/web && npx vue-tsc --noEmit && npx eslint . --ext .ts,.vue
   && npx vitest run && npm run build（本阶段无前端改动，门红说明你破坏了契约镜像）。
4. 手工验证按 P7 Gate 一节执行，transcript 原样贴进 docs/reports/p7_report.md。
5. 写 docs/reports/p7_report.md（格式对齐 docs/reports/p6_report.md）。

规则：不提交、不 push；不改 apps/web 下任何现有文件；不动 SSE 事件契约
（app/schemas/events.py 一个字段都不许碰）；DbService/chat_service 的新参数一律可选
且默认行为不变（现有测试必须零改动通过——除 gate 文件本身）；卡壳 3 次写
docs/reports/BLOCKERS.md 换任务。做完 P7 停下等 Claude 复核，听到"继续 P8"再开始 P8。
```
