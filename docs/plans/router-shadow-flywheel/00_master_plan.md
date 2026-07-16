# LoRA Router Shadow + Router Data Flywheel V2 — 主计划

> 状态：**规划阶段（Batch 0）——只读审计，未实现任何代码，未提交，未启动 Codex。**
> 审计基准：enterprise-rag-v2 HEAD `375206b`（会话查询规划三阶段已提交），分支 `main`。
> 审计日期：2026-07-14。审计方式：直接读码（V1/V2 两个仓库均只读）+ 对 LoRA 权重做真实本地
> 加载与推理实测（非只读代码审计，是本计划审计阶段唯一的"执行"动作，且只在 apps/api/.venv
> 里装了诊断用的 `peft` 包，未改 `pyproject.toml`，未产生任何 git 改动）。
> 本文件是 `docs/plans/router-shadow-flywheel/` 目录下 6 份文件的唯一总纲；批次工单见
> `01_shadow_router.md` … `05_evaluation_promotion.md`。

---

## 1. Executive Summary

业主的诉求分两层：短期是把已经训练好的 `shuker_router_4` LoRA 接入 V2 的 Router 做 Shadow
对比；长期是把 V1（`AICustomerService/demo`）已经跑通两年的"路由数据飞轮"方法论搬到 V2，建立
可持续的"真实流量 → BadCase 人审 → 训练/留出集 → 重训 → 评测 → 晋升"闭环，而不是一次性接个模型
就结束。

审计结论：**V1 的方法论和数据契约成熟度很高（有冻结 eval、checksum、隔离校验、错分类型体系），
但落地本身有明确的历史债务（双目录并存、默认路径打错数据集、schema 三次漂移）；V2 目前完全没有
影子路由基础设施，但刚完成的会话查询规划重构（`ConversationQueryAgent`）恰好在 `decide_route()`
前造出了唯一、稳定的 `router_query` 输入点，是插入 Shadow 的天然锚点**。LoRA 本身经过本次
真实加载测试确认可用，但精度（69.5%，见 §11）低于 V2 尚不存在、V1 已有的规则路由基线（87.60%），
且训练/评测数据版本存在需要业主澄清的不一致（§12 第 1 项）——这正是"先 Shadow 收集数据、
业主看数据再拍板"这条路必须走、不能跳过的实证理由。

建议 **6 个批次**（含 Batch 0 本身），依赖顺序见 §16。

---

## 2. V1 数据格式审计

### 2.1 双数据根现状（已被 V1 自己的审计文档定性为"conditionally_stable"）

V1 仓库路径：`E:\TraeWorkStation\AICustomerService\demo`（只读参考，本次审计未修改其任何文件）。

`docs/router_data_contract_v1.md`（V1 仓库自带的 2026-06-23 审计报告，本次交叉核实其结论仍与
目录现状一致）明确指出**两个数据根并存**：

- `data/router_flywheel/`——**操作性 staging 根**，仍被 Bad Case 工作台、抽取、晋升、旧评测、
  旧 LLaMA-Factory 导出默认使用。内容：`router_pending_cases.jsonl`（63 行，状态分布
  pending 15 / promoted 45 / approved 2 / rejected 1）、`router_eval_cases.jsonl`（17 行，
  legacy/compat，非 V1.1 基准）、`router_train_cases.jsonl`（28 行，**已隔离/quarantine**，
  与冻结 eval 有 18/28 行重叠，绝不可用于训练）、`archive/`。
- `data/router/`——**V1.1 canonical 根**：`router_eval_v1.1.jsonl`（129 行，冻结、有三种
  checksum：`file_sha256`/`content_sha256`/`meta.eval_sha256`）、`router_train_v1.1.jsonl`
  （159 行，clean neutral train source）、`router_train_targets_v1.1.jsonl`（16 行，target
  variants，`manual_query_type` 全部为空）、`router_candidate_pool.jsonl`（352 行，合并候选池，
  1 个重复 `case_id`）、`router_silent_failure_review.jsonl`/`_confirmed.jsonl`（人工复核
  静默失败）、`QUARANTINE_old_lora_train.md`（隔离清单）。

风险原文结论（未改写）：两个评测入口默认指向不同数据集（118 行 V1 vs 17 行 flywheel eval，
而政策要求的是 129 行 V1.1）；`promote_router_pending_cases.py`/`export_router_train_cases.py`
默认仍会写入/校验被隔离的旧 28 行文件；没有仓库内的渲染器把两份"clean neutral source"渲成最终
LLaMA-Factory 训练文件。**这是 V2 设计必须主动避免重蹈的坑：本计划要求"唯一数据根、默认路径
即正确路径"（§8）。**

### 2.2 Schema 契约（`router_flywheel.py`，V1 仓库根目录）

这是 V1 真正的 schema/状态机单一来源，本计划的持久化设计（`02_comparison_metrics.md`）直接
参照它：

| 概念 | V1 定义 | 位置 |
|---|---|---|
| `manual_route` 枚举 | `doc / db / chat / hybrid / clarify`（硬五值） | `router_flywheel.py:34` `ROUTE_VALUES` |
| pending 状态机 | `pending → approved / rejected`；`promote` 只认 `approved`；`rejected`/`promoted` 为终态 | `router_flywheel.py:62` `ROUTER_STATUSES` |
| split | `train / eval / holdout` | `router_flywheel.py:65` `SPLIT_VALUES` |
| 错分类型 | 14+ 值枚举（`doc_to_db`/`hybrid_missing`/`clarify_missing`/`ambiguous_query`…） | `router_flywheel.py:37-59` `ROUTER_ERROR_TYPES` |
| 转正判定 | `status==approved` 且 `manual_route` 合法 且 `manual_query_type` 非空 且 `is_correct is not None` | `router_flywheel.py:240-256` `is_router_promotable()` |
| 训练行导出 | LLaMA-Factory alpaca 三段式 `{instruction,input,output}`；`output` **只含 label 字段**（`manual_route/manual_query_type/entities/need_clarification/clarification_question`），绝不含 `predicted_route`/`answer_preview`/`fix_action`/`is_correct`/`status` 等运维字段 | `router_flywheel.py:273-302` `build_train_record()` |
| 去重 | `case_id = "router_" + hash(normalize(query), predicted_route)`，内容哈希、重跑幂等 | `router_flywheel.py:82-125` |
| 一致性/隔离校验 | 冻结 eval vs 训练源做精确/归一化/字符 3-gram Jaccard≥0.8 三重比对，任一命中即阻断 | V2 已有等价实现，见 §4 `assert_isolated` |
| 指标计算 | `compute_router_metrics()`：`accuracy`/`per_route{total,correct,accuracy}`/`confusion_matrix`/`error_type_distribution`/`wrong_cases` | `router_flywheel.py:345-392` |

`route`/`need_clarification` 字段：**这是运行时 LoRA 输出契约（§4），不是数据飞轮的 label
schema**——数据飞轮的 label 字段叫 `manual_route`/`manual_query_type`（不是 `route`），推理时
模型输出叫 `route`/`need_clarification`/`clarification_question`。两者语义对应但字段名不同，
这个映射关系本计划持久化设计必须显式保留（不能把 gold 和 prediction 字段名混用）。

### 2.3 数据血缘与前端工作台

血缘：`logs/query_log/query_events_*.jsonl`（append-only 原始事件，含 `request_id`）→
`router_pending_cases.jsonl`（`source_request_id` 回指原始请求）→ 人工标注 → 转正。模型/adapter
版本**未见**在 candidate/eval/train 记录里有专门字段记录（`router_data_contract_v1.md` §11 也
把"`schema_version` 缺失"列为已知债务）——这是 V2 必须补上的一课，`RouterComparisonRecord`
的 `shadow_adapter_version` 字段（§9）就是对这个缺口的直接修正。

前端工作台：`router_data_contract_v1.md` 确认写入点为 `observability/service.py:41`（写
`router_pending_cases.jsonl`），但**本次只读审计时间预算内未独立定位到 V1 对应的具体前端文件
路径**——只核实到后端读写点，未逐一打开 V1 前端源码验证页面细节。这不影响本计划：V2 自己已有
一个成熟度更高、可直接复用的等价工作台（`BadCasesPage.vue`，见 §6.4），本计划的 Batch 3
以复用 V2 现有组件为主，不依赖照抄 V1 前端。

---

## 3. V2 现状审计

### 3.1 Router 真实调用链（Knowledge Workspace，唯一会走到 `decide_route` 的路径）

```
POST /api/chat（workspace_mode 缺省或 "knowledge"）
  apps/api/app/api/chat.py:33  if workspace_mode=="business": ... （business 分支在此短路，
                                 永远不会走到下面的 decide_route——见 §7 workspace 范围结论）
  → run_chat_stream()  apps/api/app/application/chat_service.py
      → ConversationQueryAgent.plan(message, full_history, recent_memory, resolver_memory)
        domain/context/agent.py:31-101（会话查询规划三阶段新增，已提交 375206b）
      → router_query = plan.effective_query or plan.raw_query   chat_service.py（agent 接线段）
      → extract_slots(router_query)      domain/db/slots.py
      → classify_query(router_query, slots=slots)   domain/query/classifier.py
      → decide_route(router_query, kb_id=, slots=, dialogue_act=, must_retrieve=)
        domain/routing/router.py:30-61
```

`decide_route()` 完整签名（`router.py:30-37`）：

```python
def decide_route(
    query: str, *, kb_id: str | None, slots: DbSlots,
    dialogue_act: str, must_retrieve: bool = True,
) -> RouteDecision
```

**输入**：`query` 就是上面的 `router_query`（唯一权威输入，会话查询规划批次已经把它做成
单一来源，见 `docs/decisions/conversation_agent_plan.md` §7）；`slots: DbSlots`（结构化槽位，
非纯文本 entities）；`kb_id`；`dialogue_act`（来自 resolver/agent 的 `ContextResolution`）；
`must_retrieve`。**`entities` 字段目前没有作为独立参数传给 `decide_route`**——只在 resolver
内部使用，路由决策不直接消费它。

**输出**：`RouteDecision`（`router.py:25-27`）= `{route: Literal["doc","db","chat","hybrid",
"clarify"], reason_codes: list[str]}`——五值与 V1 `manual_route` 枚举**逐字节一致**，这是
Shadow 对比能够直接做的根本前提。

### 3.2 观测与 BadCase 现状

- `QueryLogRecord`（`domain/observability/models.py:35-76`）：40+ 字段覆盖检索/生成/预算全链路
  可观测性，**没有任何 route 对比字段**（没有 `shadow_route`/`lora_route`/`agreement` 之类），
  持久化表待查（本计划不需要改它，只需新增独立表，同 Batch 5 report_service 的经验）。
- Span：`chat.route` span 现有 attributes = `route/reason_count/has_valid_db_slot/
  execution_mode/retrieval_skipped/router_required`（会话查询规划批次新增了后三个）；没有
  shadow 相关字段。
- BadCase（`domain/observability/badcase.py`）：`BadCaseRecord = {case_id, status: pending|
  promoted|rejected, query, label, metadata: dict, created_at, promoted_at, schema_version}`。
  `BadCaseStore.promote()` 调用 `assert_isolated(query, frozen_eval_texts)`（`badcase.py:121-138`），
  **和 V1 的隔离校验是同一套设计哲学**（精确/归一化匹配 + 字符 3-gram Jaccard≥0.8 阻断），
  只是 V2 目前只在"BadCase 提升为训练候选"这一处调用，没有 Router 专用维度。持久化：
  `SqliteBadCaseStore` → `BadCaseRow`（`tables.py:124-138`，`bad_cases` 表）。
  状态机比 V1 简单（三态 vs V1 的 pending/approved/rejected/promoted 四态），没有 `split`
  （train/eval/holdout）概念。
- Observability API（`apps/api/app/api/observability.py`）现有路由：`GET /queries`、
  `GET /audit`、`GET /badcases`（`status` 筛选）、`GET /queries/{request_id}`、
  `GET /bad-candidates`（自动候选，`refused`/`no_hits`/慢查询三种 `candidate_reason`）、
  `POST /bad-candidates/{request_id}/capture`（收入队列）、`GET /router-report`（路由分布+
  拒答率+ p50/p95，按日聚合，纯读聚合模式可直接参考）、`POST /badcases/{case_id}/reject`、
  `POST /badcases/{case_id}/promote`、`GET /evidence/{request_id}`、`GET /spans/{request_id}`、
  `GET /export-health`。分页模式：`limit: int = Query(default=100, ge=1, le=1000)`，Batch 2/3
  的新接口应沿用同一套 `Query` 参数风格。

### 3.3 前端 BadCase 页（强复用资产）

`apps/web/src/modules/console/pages/BadCasesPage.vue` 是一个**成熟的三栏工作台**：左栏
队列列表（状态筛选 pending/promoted/all，标签+时间）+ 候选 Tab（自动筛选候选，一键收入队列）；
中栏详情+复核表单（人工标签、处理方式 promote/hold/reject、根因分类下拉、正确结果、复核备注、
保存/Reject/Promote with isolation gate 三个操作按钮）；右栏 metadata 只读展示 + "Track B 字段"
诚实占位说明（"归因分类法、split、sample_weight...仍依赖后端 DTO，当前前端不伪造数据"——这个
诚实降级模式本计划的 Router 对比页应该照抄）。**Batch 3 的核心决策是复用这个模式（甚至可能是
同一个页面新增"Router 对比"Tab，而不是另起一个页面），不是从零设计。**

### 3.4 持久化与命名约定

`infrastructure/persistence/tables.py` 现有表命名一律 `snake_case` 复数（`bad_cases`/
`chat_sessions`/`report_jobs`/`report_snapshots`），主键 `{domain}_id: String(64)`，
**JSON 列已有先例**（`ReportJobRow.report_request_json: Mapped[dict] = mapped_column(JSON)`，
`tables.py:172`，Batch 5 刚落地），Alembic 迁移命名 `YYYYMMDD_NNNN_description.py`（最新
`20260714_0004_report_snapshot_export.py`——**这不属于本次审计范围，只是命名格式参考**）。

### 3.5 workspace_mode 与 Shadow 生效范围（关键结论）

`domain/routing/router.py` 全文对 `workspace_mode` **零引用**。`decide_route()` 只有在
`workspace_mode` 缺省或显式为 `"knowledge"` 时才会被调用——`business` 模式请求在
`chat.py:33` 就直接分流给 `BusinessService`，`run_chat_stream` 内部走到 `decide_route`
的代码路径对 business 请求**完全不可达**（这是会话查询规划批次复核时已经验证过的分支覆盖
关系）。**结论：Shadow Router 只要插在 `decide_route()` 调用点前后，天然、自动、无需额外
判断就只对 Knowledge Workspace 生效，不需要写任何 `if workspace_mode == "knowledge"` 的
过滤代码。** 这直接满足业主 §7 的要求，且是"最省事、最不可能出 bug"的做法——过滤逻辑写在
业务代码里反而多一个可能出错的地方。

---

## 4. LoRA 契约兼容性（含真实加载实测，非纯审计）

### 4.1 三个路径核实

- 基座模型：`E:\AIModels\Qwen2.5-1.5B-Instruct`——真实、完整的标准 HF 格式 Qwen2.5-1.5B-Instruct
  （~3GB safetensors + tokenizer 文件）。
- LoRA 适配器：`E:\llm_lora_demo\LLaMA-Factory\saves\qwen2_5-1_5b\lora\shuker_router_4`——真实
  已训练适配器（`adapter_config.json`：`r=8, lora_alpha=16, lora_dropout=0.05,
  task_type=CAUSAL_LM`，`peft_version=0.18.1`，`base_model_name_or_path` 精确指向上面的基座
  路径，二者一致）；`eval_results.json`：`epoch=5.0, eval_loss=0.4283, train_loss=0.0514`。
- 训练数据：业主提供的 `shuker_router_train.json`（500 行，12 字段富 schema：`route/
  query_type/source_mode/subject/parent_company/target_company/normalized_subject/
  product_category/question_core/focused_query/required_slots/confidence_hint`）
  **经实测验证不是 `shuker_router_4` 这个 checkpoint 实际训练所用的格式**（见 §4.3），
  已列入 §12 待业主确认第 1 项。

### 4.2 权威 IO 契约（V1 仓库自带，已终结历史 schema 漂移）

V1 仓库 `docs/router_model_io_contract_v1.md` 是**单一真源**，明确写着"本仓库历史上出现过
三套互不兼容的路由输出结构……今后所有训练、推理、代码生成都必须遵循本契约"。核心内容：

```json
{"route": "doc", "need_clarification": false, "clarification_question": ""}
```

三字段，固定，不增不减。不变式：`need_clarification == (route == "clarify")`；
`clarify` 时 `clarification_question` 非空，其余场景为空串。**禁止**新增 `query_type`/
`source_mode`/`confidence`/`entities`/`sub_tasks` 等历史字段——运行时需要的实体一律由
`router_time_guard.py` 从原文重抽，不依赖模型产出。

**运行时 prompt 拼法（易错，且有实测数据支撑）**：训练/推理必须用"格式 B"——
`instruction + "\n" + input` 拼成**单条 user 消息**，不显式传 `system`（让 Qwen 模板套用默认
system）。V1 文档记录：格式 B 实测 93.5%，格式 A（`system=指令,user=问题`）**只有 78%**，
"format 对错相差 15 个百分点"。

### 4.3 本次真实加载测试（apps/api/.venv 装了诊断用 `peft==0.19.1`，未改 pyproject.toml）

第一轮测试用业主提供的 12 字段富 schema + system/user 分离格式（格式 A 的变体），输出全是
`route="/v2/query"`、`route=0`、幻觉出"华为技术有限公司"等与本仓库业务域无关的内容——
**根因排查后确认：这是 prompt 格式打错，不是权重损坏**。改用 §4.2 的官方格式 B 后：

| 探针 | 结果 |
|---|---|
| "介绍一下东华能源的基本情况" | `{"route":"doc","need_clarification":false,...}` |
| "订单RD1731801090025的状态是什么" | `{"route":"db",...}` |
| "苏州福斯特新材料这家公司是什么时候成立的？" | 与 V1 自带 `predict_eval_v4/generated_predictions.jsonl` 第 1 行 gold 标签**逐字节一致** |

**实测延迟**（本机 CPU-only，`torch.cuda.is_available()==False`，`torch==2.12.1+cpu`）：
单次请求 **3.2–3.4 秒**（5 次探测一致，`max_new_tokens=64`，貌似不长的输出仍需要这么久是因为
CPU 推理吞吐只有约 20 token/s）。业主原配置 `router_lora_timeout_seconds: 1.5`
（`application.local.yaml`）**明显不够**，需要业主决策（§12 第 2 项）。

**实测准确率**：V1 自带的 `predict_eval_v4/generated_predictions.jsonl`（200 行，这个
checkpoint 训练当时的 do_predict 输出）精确匹配率 **69.5%**（139/200，逐行核对
`predict==label`）。**这与 §2.1 提到的 V1.1 canonical 冻结 eval（129 行）不是同一份文件**——
`predict_eval_v4` 的确切版本归属（V1 还是 V1.1，还是更早的中间轮次）本次未能从命名和路径
完全确认，是 §12 第 1 项待业主确认的一部分。**不确定归属不影响判断"该不该先 Shadow"这个
结论——两个可能的准确率参照系都明显低于 §2.1 记录的规则路由基线 87.60%（V1.1 冻结 eval），
必须先用 Shadow 攒数据、再决定是否及如何 override，不能跳过这一步。**

### 4.4 与 V2 契约的兼容性结论

- `route` 五值枚举与 V2 `RouteDecision.route` **完全兼容**，Guard 只需直接比对字符串。
- `need_clarification`/`clarification_question` 与 V2 现有 `clarify` 路由（`decide_route`
  已有 `clarify` 分支、`ConversationQueryAgent` 也有独立的 `action="clarify"` 出口）**语义
  接近但不等同**——V2 的 clarify 概念现在同时覆盖"代词指代消解失败"和"DB 时间槽缺失"两类，
  LoRA 的 `clarify` 目前主要对应后者（§2.1 时间槽边界表）。Shadow 阶段只记录 LoRA 的原始判断，
  不需要现在就解决这个语义映射问题（Batch 5 评测时才需要）。
- LoRA **不产出** `entities`/`query_type`——V2 也不需要它产出这些（`extract_slots`/
  `classify_query` 已经在规则侧做了），**这反而是好消息：Shadow 只需要消费 `route` 一个字段
  即可完成本计划的全部业务目标，不需要等业主重训富 schema 版本**。

---

## 5. 目标架构

```
router_query（ConversationQueryAgent 产出的唯一权威输入，chat_service.py 编排段内已存在）
  │
  ▼
RouterInputSnapshot（新，不可变，一次构造，两边共享只读引用）
  ├─ Main Router（现有 decide_route()，逻辑零改动，继续走现有主链路）
  │    └─ route → doc/db/hybrid/chat 现有执行链，用户可见
  │
  └─ Shadow LoRA Router（新，asyncio.create_task 后台任务，独立 timeout+并发限制）
       └─ predict() → RouterComparisonRecord（持久化）→ 立即停止
            （不进 Retrieval、DB、Generator、Citation、SSE，失败/超时/非法输出
             只记录 shadow_status，绝不影响 Main 链路已经产出的任何用户可见结果）
```

关键实现要点（对应业主 §3 的 8 条硬约束，逐条给出 V2 落地方式）：

1. **两个 Router 用同一个冻结输入**：`RouterInputSnapshot` 在 `decide_route()` 调用**之前**
   一次性构造（`query=router_query`, `kb_id`, `dialogue_act`, `slots` 的必要字段快照），
   Pydantic 模型天然不可变（frozen 或直接不提供 setter），Main 和 Shadow 各自读取同一个
   对象引用，不重新计算。
2. **Shadow 异步/非阻塞**：用 `asyncio.create_task()` fire-and-forget，Main 路径**不
   `await` 这个 task**——SSE 的 `done` 事件正常发送，不因为 Shadow 还在跑而拖慢首字节或
   总时长。Shadow 任务在后台完成后自行写入持久化，不回写到正在进行的请求上下文。
3. **独立 timeout + 并发限制**：`asyncio.wait_for(shadow_call, timeout=...)`（配置项，
   见 Batch 1，鉴于 §4.3 实测 3.2-3.4s，初始配置至少 5-8 秒留冗余，而不是沿用不现实的 1.5s）；
   并发用 `asyncio.Semaphore(N)`（N 从 1 起步，CPU-only 单进程模型不支持高并发，见 §12 第 3 项）。
4. **Shadow 不写主 route state**：Shadow 结果只写入新表 `router_comparisons`，绝不触碰
   `QueryLogRecord.route`、`RouteDecision`、任何现有 SSE 事件。
5. **Shadow 不产生用户可见 SSE**：不新增任何 `schemas/events.py` 事件类型，SSE 契约 FROZEN
   （硬边界，见 §17）。
6. **Shadow 不调用下游业务能力**：Shadow 只做"预测 route 字符串"这一件事，拿到结果立即停止，
   不触发检索、不查 DB、不调生成器、不产生 citation。
7. **失败/超时/非法输出隔离**：`shadow_status ∈ {"ok","timeout","error","invalid_output"}`，
   任何非 `"ok"` 状态都不计入 accuracy 分母（只计入 `shadow_success_rate`/
   `shadow_timeout_rate` 分母），且这类异常必须被 `try/except` 完全吞掉，**绝不能让 Shadow
   的异常向上传播影响 Main 请求的响应**。
8. **模型加载单例**：参照会话查询规划批次里 `LlmQueryRewriter`/`ConversationQueryAgent` 的
   构造模式和 `application/container.py` 的装配惯例，LoRA 模型在 `Container` 初始化时按
   Feature Flag 条件加载一次（进程级单例，避免每次请求重新加载模型——§4.3 实测的模型加载
   本身也要几秒，绝不能放进请求路径）。

---

## 6. 准确率 / 一致率定义（业主 §4 的完整落地）

### 6.1 未标注样本（分母永远是全部 Shadow 调用，不需要 gold）

- `agreement_rate` = `main_route == shadow_route` 的比例（仅统计 `shadow_status=="ok"` 的样本）。
- `disagreement_rate` = `1 - agreement_rate`。
- `shadow_success_rate` = `shadow_status=="ok"` 占全部 Shadow 调用的比例。
- `shadow_timeout_rate` = `shadow_status=="timeout"` 占比。
- `main_latency` / `shadow_latency`：p50/p95（参照 `router-report` 现有的 p50/p95 聚合模式，
  `api/observability.py:187-196`）。
- `route_distribution`：Main 和 Shadow 各自的五路由分布直方图，并排展示。

### 6.2 已标注样本（**分母 = `gold_route is not null` 的样本数，必须显式展示
`labeled_sample_count`，禁止把 Main 结果当 gold**）

- `main_accuracy` = `main_route == gold_route` 的比例（仅标注样本）。
- `shadow_accuracy` = `shadow_route == gold_route` 的比例（仅标注样本，且 `shadow_status==
  "ok"`；非 ok 状态在已标注样本里算作错误，不能悄悄从分母里剔除，否则会人为拉高 shadow_accuracy）。
- `accuracy_delta` = `shadow_accuracy - main_accuracy`。
- per-route precision/recall/F1：分别对 Main 和 Shadow，以 `gold_route` 为参照，五个类各算
  一套（沿用 `router_flywheel.py:345-392` `compute_router_metrics()` 的 `confusion_matrix`
  计算方式，V2 重新实现但指标定义对齐）。
- `main_confusion_matrix` / `shadow_confusion_matrix`：`gold_route → predicted_route` 计数
  矩阵，与 V1 同构。
- `shadow_win`（Main 错、Shadow 对）/ `main_win`（Main 对、Shadow 错）/ `both_wrong`：
  三个互斥计数，直接回答"LoRA 到底在哪些地方比规则强/弱"——这是 Batch 5 晋升决策的核心证据，
  尤其要看这些样本是否落在 V1 §2.4 已经识别的"6 条语义泛化残留错分"这个类别里（`case_role`
  概念，见 §9）。

**铁律（业主 §4 明确禁止，本计划逐条内建校验）**：`labeled_sample_count==0` 时，
`main_accuracy`/`shadow_accuracy` 等一律返回 `null` 而不是 `0.0`（区分"没有数据"和"数据显示为
0%"）；任何 accuracy 类接口响应体必须显式带 `labeled_sample_count` 字段；代码里不存在任何
"用 main_route 回填 gold_route"的路径（唯一 gold 来源是人工标注写入的 `gold_route` 字段）。

---

## 7. BadCase 工作台方案（复用现有资产，不新造设计系统）

不新建独立页面，**优先方案**：在现有 `BadCasesPage.vue` 基础上新增"Router 对比"视图（同一
文件内 Tab 切换，参照现有 `queue`/`candidates` 双 Tab 模式再加一个 `router_comparisons` Tab），
复用其三栏布局（列表/详情复核表单/metadata 侧栏）、`StatusBadge`/`ConsolePageHeader` 组件、
`PageState` 状态模式（loading/ready/empty/error/permission-denied）。若 Batch 3 实施时发现
Router 对比的字段密度（Main/Shadow 双预测对照、Trace 摘要）撑不下现有布局，允许新建**同级
兄弟页面**但**必须复用同一套组件**，不允许重新设计交互模式。

功能清单对齐业主 §5：Router 对比总览（`agreement_rate`/`route_distribution` 卡片，仿
`router-report` 现有聚合模式）；BadCase 列表（复用现状的状态筛选，新增"分歧"/"未审核"/
"Shadow 非法或超时"筛选维度）；详情抽屉（Main/Shadow 预测并排、Trace 摘要链接到现有
`GET /spans/{request_id}`）；Gold Route 标注（单选五路由 + "无效样本"选项，对应 V1
`ROUTER_ERROR_TYPES` 里 `ambiguous_query`/`unknown` 的语义）；主正确/Shadow 正确/都错误
三态自动判定（一旦 `gold_route` 保存，前端或后端立即算出并展示，不需要人工二次勾选）；
保存并下一条（复用现状 `selectedCaseId` 切换逻辑，加一个"下一条待审核"跳转）；模型版本筛选
（`shadow_adapter_version`）；分歧筛选；未审核筛选；数据集导出入口（跳转/触发 Batch 4 的
导出接口）；Holdout 隔离（列表默认排除 `split=="holdout"` 的样本，需要显式勾选才能看到，
防止人工标注时无意"用眼睛记住了" holdout 内容——这是 V1 `router_eval_v1.1.jsonl` "forbidden
after freeze" 纪律在 V2 的对应实现）。

候选来源（业主 §5，逐条给出 V2 实现依据）：Main/Shadow 分歧（`agreement==false`）；Shadow
非法或超时（`shadow_status != "ok"`）；主链 BadCase（现有 `bad-candidates`/`badcases` 机制
天然产出，Router 对比记录通过 `source_request_id` 关联）；用户负反馈（若 V2 已有类似机制则
关联，否则本批不新增，标注"待业主确认"）；一致样本随机抽查（固定比例，如 5%，配置项，防止
"永远只看分歧样本"导致 Shadow 在一致场景下的真实表现被系统性忽略）。

---

## 8. 分批顺序（依赖有序，每批独立可验收）

```
Batch 0（本文档，进行中）
   │  只读审计 + 计划，无代码改动
   ▼
Batch 1  LoRA Router 加载与 Shadow 双流
   │  产出：RouterInputSnapshot、LoRA 加载单例、Shadow 异步调用、timeout/并发限制、
   │        Feature Flag 门控（默认关闭）；Shadow 结果先只打日志/span，不建表
   ▼
Batch 2  Comparison 持久化与指标服务
   │  依赖 Batch 1 产出 Shadow 结果；新增 router_comparisons 表 + 指标聚合 API
   ▼
Batch 3  BadCase 前端工作台
   │  依赖 Batch 2 的对比数据和指标 API
   ▼
Batch 4  V1 兼容数据集导出
   │  依赖 Batch 3 产出的人工标注（gold_route），也可与 Batch 3 并行开发（导出逻辑不依赖
   │  前端 UI 本身，只依赖 Batch 2 的持久化 schema），但验收需要有真实标注数据
   ▼
Batch 5  Shadow 评测与 Promotion Gate
      依赖 Batch 2-4 全部；在 V1.1 冻结 eval（或其 V2 对应重建版，见 §12 第 1 项）上跑
      Main vs Shadow 对比评测，产出晋升判定报告；本批不改变默认路由行为，只出报告
```

Batch 3、4 可以部分并行（见上），但 Batch 4 的"验收"环节仍需要 Batch 3 产出的真实标注数据，
不能提前独立验收完成。

---

## 9. 领域契约（命名可在实现时按 V2 现有风格微调，概念必须覆盖）

```python
# apps/api/app/domain/routing/shadow.py（新文件，Batch 1）
class RouterInputSnapshot(BaseModel):
    request_id: str
    router_query: str            # = plan.effective_query or plan.raw_query，唯一权威输入
    kb_id: str | None
    dialogue_act: str
    has_valid_db_slot: bool      # 快照 slots.has_valid_slot，不快照整个 DbSlots（避免敏感字段）
    workspace_mode: Literal["knowledge"]   # 恒为 knowledge，见 §3.5
    created_at: datetime

class ShadowRouteResult(BaseModel):
    route: Literal["doc","db","chat","hybrid","clarify"] | None
    need_clarification: bool | None
    status: Literal["ok","timeout","error","invalid_output"]
    latency_ms: int
    adapter_version: str          # 目录名，如 "shuker_router_4"

# apps/api/app/domain/observability/router_comparison.py（新文件，Batch 2）
class RouterComparisonRecord(BaseModel):
    comparison_id: str
    request_id: str
    session_id: str | None
    workspace_mode: Literal["knowledge"]
    query_hash: str                       # 脱敏存储，不存明文 raw_query（见 §10）
    effective_query_preview: str          # 截断+脱敏预览，供人审列表展示，非完整原文
    main_router_version: str              # 规则路由的版本标签（如 git short sha 或人工版本号）
    main_route: str
    main_latency_ms: int
    main_status: Literal["ok","error"]
    shadow_router_version: str            # io-contract 版本，如 "io-contract-v1"
    shadow_base_model: str                # 基座模型标识
    shadow_adapter_version: str           # 如 "shuker_router_4"
    shadow_route: str | None
    shadow_latency_ms: int | None
    shadow_status: Literal["ok","timeout","error","invalid_output"]
    agreement: bool | None                # main_route==shadow_route；shadow 非 ok 时为 null
    gold_route: Literal["doc","db","chat","hybrid","clarify"] | None = None
    review_status: Literal["unreviewed","reviewed","invalid_sample"] = "unreviewed"
    reviewer: str | None = None
    reviewed_at: datetime | None = None
    main_correct: bool | None = None      # 仅 gold_route 存在时计算
    shadow_correct: bool | None = None    # 仅 gold_route 存在时计算
    split: Literal["train","eval","holdout"] | None = None  # 人审时才赋值，对齐 V1 §2.2
    case_role: Literal["hard_regression","positive_control"] | None = None  # 对齐 V1，见 §2.4
    created_at: datetime
```

`BusinessCapability`/`descriptive_analytics`/`report_generation`/`general_chat`/`clarify`
（业主 §7 提到的 Business Workspace 能力枚举）**本计划不引用、不复用**——这些概念属于
Business Workspace 计划（`docs/plans/business-workspace/`），Router Shadow 的 `route`
枚举与它是完全不同的两套分类体系，字面量恰好都有 `clarify` 纯属巧合，本计划所有代码和文档
中不得把两者混写。

---

## 10. 安全与隐私（业主"不得把敏感完整 Trace 或 Secret 写入记录"的落地）

- `RouterComparisonRecord` **不存完整原文 `raw_query`**，只存 `query_hash`（SHA-256）用于
  去重/关联，加一个截断到合理长度（如 100 字符）并复用 `sanitize_answer_preview()`
  （`domain/observability/models.py:28-32`，已有手机号/路径脱敏正则，直接复用不重写）处理过
  的 `effective_query_preview` 供人审展示。
- 完整原文如需人审时查看，通过 `request_id` 关联到现有 `GET /queries/{request_id}`/
  `GET /spans/{request_id}`，走现有权限体系，不在 Router 对比表里重复存一份未脱敏的原文。
- LoRA 模型路径、基座路径这类本地文件系统路径**不写入任何返回给前端的字段**，只在后端配置
  （环境变量/`application.local.yaml`）里出现，同现有 `SecretProvider` 模式。

---

## 11. Owner Decision Matrix（业主待确认事项汇总）

| # | 决策项 | 现状证据 | 推荐默认 | 风险 | 阻塞 |
|---|---|---|---|---|---|
| 1 | `shuker_router_train.json`（12 字段富 schema）与 `shuker_router_4` 权重的关系；`predict_eval_v4` 200 行评测集与 V1.1 冻结 129 行 eval 的版本归属 | 实测确认 `shuker_router_4` 实际训练/推理格式是 3 字段简单 schema（§4.2），不是业主给的富 schema 文件；`predict_eval_v4` 未能从路径/命名确认是否等价于 `router_eval_v1.1.jsonl` | 先按 3 字段简单 schema + 已验证的官方 prompt 格式接入（不等业主重训）；Batch 0 收尾前请业主确认这 200 行评测集的确切版本归属，或直接改用 V1.1 冻结 129 行做 Batch 5 评测基准 | 评测基准搞错会让"该不该晋升"的结论建立在错误数据上 | Batch 5（不阻塞 Batch 1-4） |
| 2 | Shadow 超时预算 | 实测单次 3.2–3.4s（CPU-only）；现有配置 `router_lora_timeout_seconds: 1.5` 不现实 | 初始设 8s（留冗余），业主确认是否要上 GPU/量化把延迟压到亚秒级 | 超时设太紧会导致 `shadow_timeout_rate` 虚高、数据没有参考价值 | Batch 1 |
| 3 | Shadow 并发/吞吐限制 | CPU-only 单模型实例，未做批处理/多实例压测 | 初始并发=1（`asyncio.Semaphore(1)`），只在低峰或部分流量采样时开启 Shadow，不做到 100% 流量覆盖 | 高并发下 Shadow 拖慢整机资源，间接影响 Main 路径（哪怕代码上是异步的，CPU 竞争仍然真实存在） | Batch 1 |
| 4 | Shadow 流量采样比例 | 未定义 | 初始 100%（knowledge workspace 流量本身量级不大，全量最快积累数据），业主可随时调低 | 100% 采样在高峰期可能造成 CPU 竞争（呼应第 3 项） | Batch 1 |
| 5 | `main_router_version` 如何取值 | 现有仓库无路由规则版本号机制 | 用 `git rev-parse --short HEAD`（部署时固化，不是运行时动态取）或人工维护的版本字符串 | 版本标签选错会让"规则版本 A vs B"的历史对比失去意义 | Batch 2 |
| 6 | "用户负反馈"是否已有可关联的数据源 | 本次审计未在 V2 找到独立的用户负反馈机制 | 若无，Batch 3 候选来源去掉这一项，标注为"V2 暂无此数据源，未来接入" | 无 | Batch 3（不阻塞） |
| 7 | 数据集导出目标格式版本 | V1 已有 `router_flywheel.build_train_record()` 固定 instruction 文本和字段顺序 | Batch 4 直接照抄 V1 的 `TRAIN_INSTRUCTION` 常量和三段式格式，保证导出文件可以直接喂给业主现有的 LLaMA-Factory 训练流程，不需要业主再写转换脚本 | 若业主已经改了 V1 那边的格式，需要业主同步最新版本 | Batch 4 |
| 8 | `hybrid` 路由训练数据极度稀疏（V1 训练集 0 条，冻结 eval 仅 2 条） | V1 `router_policy_v1.1.md` §5 明确记录 | Shadow 阶段照常记录 `hybrid` 的一致率，但 Batch 5 评测报告需要显著标注"hybrid 类样本量不足以支撑统计显著性结论" | 若不标注，容易被误读为"LoRA 在 hybrid 上表现好/差" | Batch 5 |

---

## 12. 硬边界（业主 §9，逐条确认落地方式）

- 不修改现有主 Router 决策：Shadow 只读 `router_query`，不修改 `decide_route()` 函数体、
  不修改其返回值、不在 Main 路径插入任何依赖 Shadow 结果的分支。
- 不修改 Retrieval / DB 执行 / SSE / Citation / Working Memory：Shadow 停在"拿到 route 字符串
  即止"，物理上不 import 检索/DB/生成相关模块。
- 不修改 Business Workspace 计划：Shadow 只挂在 `decide_route()` 前，Business 分支代码路径
  不可达（§3.5），不需要也不允许碰 `application/business_service.py` 等文件。
- 不默认启用 LoRA 主路由：Feature Flag 默认关闭；即便 Shadow 数据显示 LoRA 更准，"override
  主路由"是 Batch 5 之后需要业主二次明确授权的独立动作，不在本计划任何批次的默认行为里。
- 不允许 Shadow 失败影响用户回答：见 §5 第 7 条实现方式（try/except 全包裹 + fire-and-forget
  task，不 await）。
- 不允许把 Agreement 写成 Accuracy：§6 已经在字段命名和计算公式层面强制区分，指标服务的单测
  会包含"无 gold 时 accuracy 必须为 null，不能退化成 agreement"的专项断言（Batch 2/5）。
- 不允许未标注样本进入准确率分母：见 §6.2 铁律。
- 不允许 Holdout 进入训练集：Batch 4 导出脚本必须显式排除 `split=="holdout"` 的记录，且有
  专项测试断言（同构 V1 `check_eval_train_isolation.py` 的隔离检查，但用 V2 自己的实现）。

---

## 13. 非目标

诊断性/预测性分析、自动建议自动决策、ERP/MES/WMS 写入、MCP、Agent/Multi-Agent 框架、
微服务、消息队列——沿用仓库既有非目标清单（`docs/plans/business-workspace/00_master_plan.md`
§30），本计划不重复展开。**本计划范围内明确的非目标**：不重训 LoRA 模型本身（训练/调参属于
业主在 V1/LLaMA-Factory 侧的工作，V2 只做加载/Shadow/评测/导出）；不做多模型/多版本同时
Shadow 对比（一次只 Shadow 一个 adapter 版本，多版本对比是 Batch 5 之后的可能扩展）；不做
GPU 部署/模型量化优化（§12 第 2 项如果业主选择这条路，是独立的基础设施批次，不在本计划内）；
不做 LoRA override 主路由的实现（只讨论到"评测报告支持晋升决策"为止，override 本身需要
业主单独授权后再立项）。

---

## 14. 风险与回滚

| 风险 | 缓解 |
|---|---|
| CPU-only 推理拖慢整机、影响 Main 路径实际响应体验（哪怕代码异步） | 低采样比例起步 + 并发=1 起步（§12 第 3/4 项）；Batch 1 验收要求实测"Shadow 开启前后 Main 路径 p95 延迟对比"，若有可感知劣化必须先解决才能进 Batch 2 |
| 评测基准数据版本搞混（§12 第 1 项），得出错误的晋升结论 | Batch 5 开工前置条件是业主书面确认评测基准版本；报告里逐字复述所用 eval 文件的 checksum |
| BadCase 工作台改动不慎破坏现有 Bad Case 队列功能 | Batch 3 强制要求现有 `BadCasesPage.vue` 队列/候选两个 Tab 的既有行为回归测试，新增 Tab 不能动现有代码路径 |
| 每批 Codex 实现偏离契约 | 沿用本仓库已验证有效的模式：Codex 完成后停止，Claude 独立复核（重跑 Gate + diff 边界核查 + 关键文件亲自读）后精确 stage/commit |

回滚：每批独立提交；Shadow 全链路都在 Feature Flag 后面，出问题直接关 Flag 即可零风险下线，
不需要回退代码。

---

## 15. 附：本次审计方法论说明

- V1 审计：直接读 `docs/router_data_contract_v1.md`、`docs/router_model_io_contract_v1.md`、
  `docs/router_policy_v1.1.md`、`router_flywheel.py` 源码，交叉核对目录结构（`Glob`）与
  文档描述一致。
- V2 审计：直接读 `domain/routing/router.py`、`domain/observability/{models,badcase}.py`、
  `infrastructure/persistence/{sqlite_badcase,tables}.py`、`api/observability.py`、
  `modules/console/pages/BadCasesPage.vue`、`domain/context/agent.py`（会话查询规划批次
  产出，本次复用其审计结论）。
- LoRA 审计：**唯一执行性动作**——在 `apps/api/.venv` 装诊断用 `peft` 包（未改
  `pyproject.toml`），本地加载基座+适配器做 3 轮真实推理测试（含一次格式排错），产出本文档
  §4.3 的实测数据；测试脚本为一次性诊断脚本，写在会话临时目录，不属于本仓库代码，不提交。
  这不违反"本阶段不改代码"的约束——它不修改仓库任何文件，是审计取证的一部分（类似 P0-P4 阶段
  "杀进程重启验证"这类只读性质的运行时验证）。
- Agent 工具在本次审计中段一度不可用（"claude-sonnet-5 is temporarily unavailable"），
  全部审计改为本人直接使用 Read/Grep/Glob/Bash 完成，未影响审计深度，只是耗时更长。
