# Batch 6：Map-Reduce 分块总结（flag 门控、默认关）——问题 H 策略 3（收尾批）

> 2026-07-10。主计划见 `answer_budget_master_plan.md`；Batch 1-5 已提交（3e898ad / 2a92649 / e2e1033 /
> 74581b2 / 70d7a7b）。这是六批的最后一批。业主决策（冻结）：map_reduce **实现但默认关闭**
> （`answer_strategy.map_reduce_enabled=false`），仅超长文档总结场景显式开启，可随时回退。
> Codex 实现后**不提交**，Claude 复核后提交。

## 0. 现状（已核实，2026-07-10）

- `domain/generation/strategy.py`：`AnswerStrategy = Literal["one_shot","summary_export","map_reduce"]`；
  `decide_answer_strategy(query_class, items, *, config)` 目前只返回 one_shot / summary_export，
  **从不返回 map_reduce**（Batch 5 留的词表位）。
- `answer_strategy` 配置（Batch 1，两 yaml 已就位）：`map_reduce_enabled: false`、
  `map_reduce_context_token_threshold: 24000`、`map_token_budget: 2048`、`reduce_token_budget: 4096`。
- `chat_service._run_doc_answer` / `_run_hybrid_answer`：strategy=summary_export ⇒ `_summary_export_answer`；
  否则 `_wants_model_grade_enumeration` ⇒ 完整表；否则 LLM 流。citations 恒来自 selected evidence（1:1）。
- `estimate_tokens`（Batch 1）、`GenerationBudget`（Batch 3）、`_observe_answer_usage`（Batch 3）就位。
- generator：`Generator.generate/stream_generate(*, max_tokens, usage_sink)`（Batch 3）；同步阻塞，
  chat 路径里经 `anyio.to_thread.run_sync` 调（参考 rewriter/decomposer）。
- **隔离事实**：离线实验走 `retrieve()` 直连、不经 answer strategy，故 map_reduce 天然不碰实验/审计；
  必须维持这一点（不得让 map_reduce 进入实验路径或写线上 audit）。

## 1. 目标 / 非目标

**目标**：新增 map-reduce 生成器（Map 阶段把海量证据分块生成局部摘要、Reduce 阶段合并成最终答案），
经 strategy 门控接入 doc/hybrid；**默认关**；开启且上下文超阈值的 summary 类问题才走；出错降级 one_shot；
citation lineage 不变；Trace 不泄露局部摘要或原文。

**非目标**：默认行为零改动（关闭时全仓行为与 Batch 5 逐字节一致）；不改 SSE/citation 契约；不改
db 路由、Batch 2-5 语义、resolver/rewriter/selector；不动离线实验隔离；不把 map_reduce 设为任何
查询的默认策略。

## 2. 任务分解（≈400 行含测试）

### M1 Map-Reduce 生成器（`domain/generation/map_reduce.py`，新文件）
```python
@dataclass(frozen=True)
class MapReduceConfig:
    map_token_budget: int
    reduce_token_budget: int
    map_max_output_tokens: int      # 每个局部摘要的输出上限（默认 512）
    reduce_max_output_tokens: int   # 最终答案输出上限（默认 generation.long_answer_max_tokens）

@dataclass(frozen=True)
class MapReduceResult:
    text: str
    map_groups: int
    partials: int
    degraded: bool                  # True ⇒ 调用方应回退 one_shot

def run_map_reduce(
    query: str, items: list[EvidenceItem], generate,   # generate: Callable[[prompt], str]（同步）
    *, config: MapReduceConfig,
) -> MapReduceResult
```
- **Map**：按 `estimate_tokens` 把 items **贪心分组**，每组累计文本 token ≤ `map_token_budget`
  （单条超预算的证据自成一组，不丢）；每组构造"就以下证据、针对问题，抽取要点（只依据证据、不虚构）"
  的 prompt，调 `generate` 得局部摘要。**顺序处理**（不并发，保持确定与简单）。
- **Reduce**：把局部摘要按 `reduce_token_budget` 再分组合并——若一次装得下就一次 reduce；装不下则
  分层 reduce（局部摘要再分组再合，直到 ≤1 组），构造"综合以下要点得出完整回答"的 prompt 调 `generate`。
- **故障安全**：任何一步 `generate` 抛错/返回空 ⇒ `MapReduceResult(text="", degraded=True, ...)`；
  Map 全部为空也 degraded。调用方据 degraded 回退 one_shot。
- 纯逻辑 + 注入式 `generate`（便于测试）；模块内不做 IO、不碰 sink/span/audit（观测在 chat_service 层）。

### M2 strategy 门控（`domain/generation/strategy.py`，最小扩展）
- `decide_answer_strategy` 在 summary_export 判定**之前**加一支：
  当 `config.map_reduce_enabled` 为真、`query_class.query_type == "summary"`（或
  `query_class.query_type in {"summary","introduction"}`——保守起见先只 summary）、且
  `sum(estimate_tokens(item.text) for item in items) > map_reduce_context_token_threshold`(24000)
  ⇒ 返回 `map_reduce`（reason=`context_over_map_reduce_threshold`，structured_row_count 照旧算）。
- **门控关（默认）时该支永不进入** ⇒ `decide_answer_strategy` 行为与 Batch 5 完全一致（G1 回归钉）。
- `AnswerStrategyDecision` 增字段 `context_tokens: int = 0`（供观测；不破坏既有构造，给默认）。

### M3 chat_service 接入（doc + hybrid，仅新增分支）
- strategy=map_reduce 且未 refused：
  - 构造同步闭包 `generate = lambda prompt: <经 anyio.to_thread.run_sync 调 generator.generate(
    prompt, EMPTY_PACK, max_tokens=..., usage_sink=None)>`；实际实现用 `await anyio.to_thread.run_sync`
    包一层 async helper（参考 `_rewrite_with_context`/`_decompose_if_multi` 的线程调用法）。
  - `result = await _run_map_reduce_answer(query, items, generator, config)`；
    - `degraded` 为真 ⇒ **回退**：走今日 one_shot 分支（LLM 流 + `_observe_answer_usage`），
      并把 `query_log.answer_strategy` 记为 `"map_reduce_degraded"`（可观测降级，不静默）。
    - 否则 ⇒ `yield AnswerDeltaEvent(content=result.text)`；`query_log.answer_strategy="map_reduce"`。
  - **citations 完全不变**：仍由 selected evidence 1:1 生成——lineage 天然保留（map_reduce 只改答案文本）。
- 观测：`chat.answer` span / QueryLog 增聚合数字属性 `map_groups`、`map_partials`（core-class 数字）；
  **严禁**把局部摘要文本、reduce 中间文本、证据原文写入 span/QueryLog/audit（只记数量）。
- generator 缺失（如纯 Extractive 无 LLM）时：map_reduce 也应能靠 Extractive.generate 跑通或干净降级
  （测试覆盖）。

### M4 配置（无需新增键——已就位）
- 不动 yaml 键值；仅确认 `map_reduce_enabled: false` 保持默认关。（若要给 map_max_output/reduce_max_output
  加键则两 yaml 同步；否则用 §M1 默认值 512 / generation.long_answer_max_tokens。）

## 3. 验收门

- **G1 门控回归钉（最重）**：`map_reduce_enabled=false`（默认）下，`decide_answer_strategy` 对任何输入
  （含 summary 类 + 上下文 50000 tokens）**永不**返回 map_reduce ⇒ 与 Batch 5 结论逐项一致；
  开启后：summary 类 + 上下文 > 24000 ⇒ map_reduce；= 阈值或非 summary 类 ⇒ 不触发。
- **G2 map_reduce 单测**（`test_map_reduce.py`，注入假 generate 记录调用）：多组证据（构造 > map_token_budget）
  ⇒ 分多组、每组一次 map 调用、partials 数正确、reduce 合并；单条超预算证据自成一组不丢；
  假 generate 抛错 ⇒ degraded=True；Map 全空 ⇒ degraded=True；分层 reduce 触发（partials 很多时）。
- **G3 集成**（扩 chat 测试）：① 默认关 ⇒ 一条 summary 大上下文请求行为与改前一致（answer_strategy≠map_reduce、
  SSE 序列一致）——**默认零改动**；② 开启 + 大上下文 ⇒ 输出 reduce 文本、`answer_strategy="map_reduce"`、
  **citations 与 selected evidence 仍 1:1**；③ 开启但注入 generate 失败 ⇒ 回退 one_shot、仍出答案、
  `answer_strategy="map_reduce_degraded"`。
- **G4 无泄露 + 隔离**：断言 span/QueryLog 里**没有**局部摘要/原文文本（只有 map_groups/partials 数字）；
  离线实验路径不受影响（experiment 测试不动、绿）。
- **G5 零回归**：全量 pytest 绿；ruff 干净；既有测试断言一个不许改；冻结评测集只读。

## 4. Codex 边界与 Claude 审核点

- **可改/新建**：`domain/generation/map_reduce.py`（新）、`domain/generation/strategy.py`（仅 M2 一支 +
  一个默认字段）、`chat_service.py`（仅 M3：map_reduce 分支 + 观测数字 + 降级）、测试（新 `test_map_reduce.py`、
  扩既有 strategy/chat 测试**只加不改**）。可选：两 yaml 加 map 输出键（同步）。
- **不可改**：SSE/events、citations 语义、db 路由、Batch 2-5 语义、resolver/rewriter/selector、
  离线实验隔离、audit、apps/web。默认门控关，生产行为零变化。
- 工作区其它会话未提交改动不动不修不 revert；全程禁 git add/commit/push。
- **Claude 审核点**：① 默认关时全链路与 Batch 5 逐字节等价（实测一条 summary 大上下文）；
  ② 开启后 citations 仍 1:1、lineage 完整；③ degraded 路径真回退且可观测（非静默）；
  ④ grep 断言无中间文本进 span/QueryLog/audit；⑤ 实验测试零回归；⑥ map/reduce 经 to_thread 调用（不阻塞事件循环）。

## 5. Codex 启动提示词（复制整段直接投喂）

```text
你是 Codex，在仓库 E:\TraeWorkStation\enterprise-rag-v2 内工作。先读 AGENTS.md，再读
docs/decisions/answer_budget_master_plan.md 与 docs/decisions/answer_budget_batch6_map_reduce.md
（本次唯一规格，2026-07-10 Claude 拟定、业主已批）。这是六批收尾批。任务：实现 §2 的 M1-M4，让 §3 的
G1-G5 全绿。

硬性纪律（违反任何一条 = 交付作废）：
1. 默认门控关（map_reduce_enabled=false）时，全仓行为、SSE 序列、answer_strategy 结论与 Batch 5 逐字节
   一致——G1/G3① 是最重回归钉。map_reduce 绝不能成为任何查询的默认策略。
2. 故障安全：map/reduce 任一 LLM 调用失败/空 ⇒ degraded=True ⇒ chat_service 回退 one_shot 照常出答案，
   answer_strategy 记 "map_reduce_degraded"（可观测降级，非静默）。
3. citations 完全不动：仍由 selected evidence 1:1 生成，map_reduce 只改答案文本，lineage 必须完整。
4. Trace 不泄露：局部摘要文本/reduce 中间文本/证据原文一律不得进 span/QueryLog/audit，只记 map_groups/
   partials 数字。离线实验隔离不得受影响（experiment 走 retrieve() 直连，别让 map_reduce 碰它）。
5. map/reduce 的同步 generate 调用必须经 anyio.to_thread.run_sync（参考 rewriter/decomposer），不阻塞
   事件循环。map_reduce.py 模块内不做 IO、不碰 sink/span。
6. 只改 §4 清单文件；既有测试只加不改；复用 estimate_tokens；工作区其它会话改动不动不修不 revert；
   全程禁 git add/commit/push。测试：cd apps\api 后 .venv\Scripts\python.exe -m pytest app\tests -q；
   禁改根 .env；冻结评测集只读。

自检（Claude 会复跑）：
 a. map_reduce_enabled=false ⇒ decide_answer_strategy 对 summary+50000token 输入返回 one_shot（非 map_reduce）。
 b. 开启 + 大上下文 ⇒ 假 generator 下 answer_strategy="map_reduce"、citations 数=证据数。
 c. 注入 generate 抛错 ⇒ 回退 one_shot、answer_strategy="map_reduce_degraded"、仍出答案。
 d. grep 断言 span/QueryLog 无局部摘要/原文文本。
 e. 实验相关测试零回归。

交付报告（纯文本）：改动/新建文件清单、G1-G5 逐条证据、a-e 自检输出、未决问题。
```

—— 拟定：Claude（2026-07-10，基于已批主计划）。状态：待 Codex 实现（六批收尾）。
