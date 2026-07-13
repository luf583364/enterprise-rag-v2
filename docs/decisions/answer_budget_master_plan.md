# 主计划：工作记忆 + 检索/上下文/输出 Token 预算 + 超长答案策略

> 2026-07-09。Claude 定契约与边界，Codex 分 6 批实现，Claude 每批复核后提交（P9 交接模式）。
> 业主已批准本架构与 4 项范围决策（见 §0）。本文是 6 个批次工单的共享参考；每批另有独立工单
> （`answer_budget_batch{N}_*.md`），Codex 每次只做一个批次，Claude 验收全绿后才放下一批。
> 审计依据：三次只读 Explore（file:line 已核实，2026-07-09）。

## 0. 范围决策（业主已拍板，冻结）

- **summary_export**：只做"策略判定 + 摘要 + 导出指引"，**不做**真业务数据（订单/产品）Excel 导出
  （当前无 xlsx 写出、无业务导出通道、P11 脱敏投影器仍是 NotImplementedError、受管 DB 目录行数
  封顶 1/20，"导出1000条"根本触达不到）。真业务导出留作独立后续。
- **map-reduce**：实现但 **flag 门控、默认关闭**（`answer_strategy.map_reduce_enabled=false`）。
- **token**：**启发式估算 + GLM 真实 usage 校准**，不引入分词器依赖。
- **rollout**：6 个依赖有序批次，Codex 执行，Claude 每批验收后再下一批。
- **非目标**：长期记忆；训练式意图分类器；真业务 Excel 导出；改 SSE 事件契约 / citation 契约 /
  前端协议；把任何决策变成无条件 LLM 调用。

## 1. 现状审计（已核实，file:line）

- **工作记忆**：`select_memory_window`（[window.py:9](../../apps/api/app/domain/context/window.py)）
  取最近 5 个"用户轮"，只跳短寒暄；无法过滤 clarify/error/refused——`ChatTurn` 只有 `{role,content}`
  （[schemas/chat.py:10](../../apps/api/app/schemas/chat.py)）。history 由**前端上送**
  （`ChatRequest.history`）；`chat_messages` 表（[tables.py:149](../../apps/api/app/infrastructure/persistence/tables.py)）
  只是前端写的被动镜像，**管线从不读**。检索 **history-blind**：doc/db/hybrid 只吃
  `resolution.standalone_query` + `resolution.entities`。链路：`select_memory_window → resolve_context
  → _rewrite_with_context → extract_slots → decide_route → _decompose_if_multi`
  （[chat_service.py:190-253](../../apps/api/app/application/chat_service.py)）。
- **检索**：唯一旋钮 `retrieval_k=10`（[container.py:166](../../apps/api/app/application/container.py)），
  只约束向量命中；表事实按公司**全量无上限**（[planner.py:44](../../apps/api/app/domain/retrieval/planner.py)）。
  rerank 本地配置为 live（bge-reranker-v2-m3，top_n:20）但只**重排前 20、不裁剪数量**
  （[cross_encoder.py:38](../../apps/api/app/infrastructure/rerank/cross_encoder.py)）。
  `build_grounded_prompt` 全量入 prompt、无上限（[grounded_prompt.py:21](../../apps/api/app/domain/generation/grounded_prompt.py)）；
  citations 与 context 1:1（[citations.py:12](../../apps/api/app/api/citations.py)）。
  `retrieval.aggregator/judge/composer` 配置加载但**无人读**（死配置）。
- **token**：全仓**无分词器/估算器**，唯一控制是按字符 `_shrink(prompt, 8000)`
  （[generator.py:309](../../apps/api/app/infrastructure/llm/generator.py)）。`EvidenceItem`
  （[evidence.py:19](../../apps/api/app/domain/retrieval/evidence.py)）无结构化 company/series/model/
  section/chunk_index——`TableFact` 结构被压平进 `.text`，下游字符串重解析。
- **生成/观测**：GLM `usage`+`finish_reason` 在流里收到但**丢弃**
  （[generator.py:135](../../apps/api/app/infrastructure/llm/generator.py)）；`QueryLogRecord`
  （[observability/models.py:34](../../apps/api/app/domain/observability/models.py)）与 `SpanRecord` 无
  token 字段。无 summary/map-reduce。导出仅观测数据。新配置以 `dict` 挂 `AppConfig`
  （[app_config.py:80](../../apps/api/app/core/app_config.py)）经 `.get()` 读——**必须接到真实 reader**
  （孤儿 `api.query_log.answer_preview_chars` 是反面教材）。
- **语义 query_type 不存在**：只有 DB 路由用的 `DbQueryType`
  （[slots.py:14](../../apps/api/app/domain/db/slots.py)：sales_order/express_order/…）。
  `intent:` SVM 配置块存在但**无分类器**、无人读。introduction/list/comparison 这套语义标签**没实现**。

## 2. 目标架构（模块图 + 数据流）

```
用户输入
  → select_memory_window（不变：原始最近 5 轮）
  → WorkingMemorySelector    [新 domain/context/working_memory.py]  相关性筛选 + 长答案压缩
  → resolve_context / _rewrite_with_context（不变；改吃"被选中的子集"）
  → QueryClassifier          [新 domain/query/classifier.py]        语义 query_type（确定性、无 LLM）
  → decide_route（不变）
  → RetrievalPolicy          [新 domain/retrieval/policy.py]        query_type+信号 → 预算
  → RetrievalService.retrieve(budget)  [改]  over-fetch candidate_k → rerank top_n
  → CoverageSelector         [新 domain/retrieval/selection.py]     覆盖度 + token 预算选择
  → ContextBudget            [新 domain/tokens/budget.py]           可用 token 计算
  → AnswerStrategyRouter     [新 domain/generation/strategy.py]     one_shot | summary_export | map_reduce
  → Generator（按请求 max_tokens）[改] + usage/finish_reason 捕获
  → WorkingMemorySummary     [新]  为下一轮生成紧凑记忆（瞬态、逐轮、不持久化）
```

地基（各处复用）：`TokenEstimator`[新 `domain/tokens/estimator.py`] 与配置块
`context / generation / working_memory / query_policy / answer_strategy`。

**设计不变量**：规则优先、LLM 仅用于歧义且总有确定性回退；每个新组件**故障安全**（选择器/摘要/策略
出错就退回今日行为，绝不打断主答链路）；检索保持 **history-blind**（历史只经 standalone_query/entities
影响检索）。

## 3. Query-Type 策略矩阵（最终数值落在 `query_policy:` 配置；context_top_n 是目标，真正上限是 token 预算）

| query_type | candidate_k | rerank_top_n | context_top_n | max_context_tokens | max_output_tokens | strategy |
|---|---|---|---|---|---|---|
| single_fact | 15 | 8 | 3–5 | 6000 | 1024 | one_shot |
| parameter | 15 | 8 | 3–5 | 6000 | 1024 | one_shot |
| source | 15 | 10 | 5 | 6000 | 1536 | one_shot |
| method | 20 | 12 | 6–8 | 10000 | 2048 | one_shot |
| introduction | 30 | 20 | 8–12 | 12000 | 6144 | one_shot |
| comparison | 40 | 24 | 10–15 | 16000 | 6144 | one_shot（两个对象都要覆盖）|
| list | 40 | 30 | adaptive ≤ max_top_n | 16000 | 4096 | one_shot / summary_export |
| table_aggregation | 40 | 30 | adaptive ≤ max_top_n | 16000 | 4096 | one_shot（确定性表格）/ summary_export |
| summary | 50 | 40 | 15–30 | 20000 | 8192 | one_shot / map_reduce（flag）|
| unknown | 20 | 12 | 8 | 10000 | 2048 | one_shot |

内容信号（规则、无 LLM，可升级基础类型）：全部/所有/分别/各自/哪些/列出/完整 → list/table_aggregation；
比较/对比/相比/谁更/区别/差异 + ≥2 实体 → comparison；总结/概括/综述/汇总 → summary；来源/出处/依据/引用
→ source。所有输出预算都被**钳制**使 `prompt_tokens + output_reserve ≤ model_context_limit`。

## 4. 配置草案（合并进 example + local 两个 yaml；每个键都由同批引入的真实代码读取）

```yaml
retrieval:
  retrieval_k: 10          # 保留：默认向量取数 / 向后兼容
  candidate_k: 30          # 新：rerank 前的过取候选池
  reranker: { top_n: 20 }  # 既有
context:                   # 新（接真实 reader）
  adaptive: true
  default_top_n: 10
  max_top_n: 30
  max_context_tokens: 16000
  output_reserve_tokens: 4096
  safety_margin_tokens: 2000
  model_context_limit: 128000   # glm-5.1 窗口，可配
generation:                # 新
  default_max_tokens: 4096
  long_answer_max_tokens: 8192
  hard_max_tokens: 16384
working_memory:            # 新
  max_effective_turns: 5
  adaptive_selection: true
  max_memory_tokens: 4000
  summary_threshold_tokens: 800
  long_answer_summary_threshold_tokens: 2000
query_policy:              # 新：策略矩阵（按语义类型覆盖）
  single_fact: { candidate_k: 15, rerank_top_n: 8, context_top_n: 4, max_context_tokens: 6000, max_output_tokens: 1024, strategy: one_shot }
  # …其余类型按 §3 矩阵
answer_strategy:           # 新
  summary_export_row_threshold: 30
  map_reduce_enabled: false
  map_reduce_context_token_threshold: 24000
  map_token_budget: 2048
  reduce_token_budget: 4096
```

不新增重复概念：输出/上下文上限只在 `generation`+`context`；检索广度只在 `retrieval`+`query_policy`；
死配置 `aggregator/judge/composer` 不扩展、不复用。

## 5. 批次总览（每批独立工单 + Claude 验收门）—— 全部 6 批已完成（2026-07-10）

1. ✅ **Batch 1 地基**：TokenEstimator、QueryClassifier、配置块、QueryLog 新字段（schema_version=2），
   分类结果写 `semantic_query_type`。**不改检索/生成行为**。（`3e898ad`）
2. ✅ **Batch 2 检索预算 + 覆盖选择**：candidate_k 过取、RetrievalPolicy、CoverageSelector、ContextBudget。
   真实数据验证：上海石化 47 行表格不再被固定 top-10 截断。（`2a92649`）
3. ✅ **Batch 3 输出预算 + usage/finish_reason 观测**：动态 max_output_tokens（钳制）、按请求穿参、
   捕获 GLM usage/finish_reason 进 Trace。实弹验证 `finish_reason=length` 可观测。（`e2e1033`）
4. ✅ **Batch 4 工作记忆选择 + 摘要**：WorkingMemorySelector + 分级压缩，五个必测场景（entity/pronoun/
   继承/话题切换/长答案压缩）全部live验证通过，rewriter 继承回归零破坏。（`74581b2`）
5. ✅ **Batch 5 答案策略路由**：one_shot / summary_export，真实数据回归钉——47 行上海石化仍走
   one_shot 完整表格，150 行合成集触发 summary_export。（`70d7a7b`）
6. ✅ **Batch 6 map-reduce**：flag 门控、默认关闭（`map_reduce_enabled=false`），保留 citation
   lineage，出错退回 one_shot。落地于 2026-07-10 的批量整合提交（`4bb15c1`/`253bc1d`/`2f567ef`），
   Claude 验收后补了两处收尾修复：`map_groups`/`map_partials` 原本只进 span、没进持久化的
   `QueryLogRecord`（已补齐两个字段并接线）；顺带清理了一处已存在多个提交的死代码（重复的
   `_generate_reply` 定义，第一份从未被 Python 绑定，Batch 3 起就已经是死代码）。

全部 6 批合入后端全量测试 **429 passed, 8 skipped**，ruff 全绿。`v0.1.0` 标签（`5782bda`）标记在
Batch 5 落地之后、Batch 6 之前——Batch 6 已随后续提交进入 main，将计入下一个版本号。

## 6. 硬边界（所有批次都不得破坏）—— 全部保持完整

SSE 事件契约、`CitationItem` 契约、sessions/message 持久化、P7 audit/evidence/span/outbox、P8 索引版本、
P9 DB 治理、离线实验隔离、GLM `thinking_type=disabled` 修复、greeting/clarify/db/doc/hybrid 路由、
resolver 各分支 + 无主语追问修复 + 拆解、前端协议。除非该批工单显式点名，一律不碰。

—— Claude 拟定（2026-07-09，业主已批）。状态：**已完成**（2026-07-10，Batch 6 验收 + 收尾）。
