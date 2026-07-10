# Batch 3：动态输出预算 + usage/finish_reason 观测（截断从此可见）

> 2026-07-10。主计划见 `answer_budget_master_plan.md`（§0 决策、§3 矩阵、§6 硬边界）；Batch 1/2 已提交
> （3e898ad / 2a92649）。本批解决问题 G：输出 max_tokens 不再一刀切 2048，且 `finish_reason=length`
> 必须可观测——截断不得再伪装成"正常回答完成"。Codex 实现后**不提交**，Claude 复核后提交。

## 0. 现状（已核实，2026-07-10 工作区）

- `infrastructure/llm/generator.py`：GLM `_request`/`_stream_request` 把 `self._config.max_tokens`
  （构建期固定，yaml=2048）原样发给 API；流式循环只读 `delta.content`，**最终 chunk 里的 `usage`
  （prompt_tokens/completion_tokens/…）与 `choices[0].finish_reason` 全部丢弃**；非流 `_extract_glm_text`
  同样只取 content。`_apply_thinking` 已存在（thinking_type=disabled，不许动）。
- `domain/generation/generator.py`（工作区、未提交）：`Generator` Protocol 已含 `generate` +
  `stream_generate`；`ExtractiveGenerator` 两者都有。**工作区即基线，在其上继续，不得 revert。**
- `application/answer_service.py`（工作区、未提交）：`stream_answer(query, kb_id, company=) -> AnswerStream
  {evidence, chunks, refused}`；`_stream_generator_text` 优先 `stream_generate`。
- `application/chat_service.py`：`_stream_answer_from_service`（:1003）带 stream/非流回退；doc 路由逐
  sub-query 消费 `result.chunks`；`chat.answer` span 目前只记 `chunks`/`refused`；`_QueryLogState` 已有
  Batch 1 的 `max_output_tokens/prompt_tokens/completion_tokens/reasoning_tokens/finish_reason` 字段
  （全部还留默认值，本批填上）。
- 配置已就位（Batch 1）：`generation.{default,long_answer,hard}_max_tokens`、
  `context.{model_context_limit,safety_margin_tokens,output_reserve_tokens}`、
  `query_policy.<type>.max_output_tokens`。`TokenEstimator` 已校准（±15%）。
- **集成风险（本批必须处理）**：Batch 2 的上下文预算可选到 16k-20k tokens（≈2-3 万+ 汉字），而
  `llm.glm.max_chars=8000` 的字符腰斩会把选好的证据剁掉——token 预算生效后 max_chars 只能当保底安全网。

## 1. 目标 / 非目标

**目标**：(a) 按 query_type 的动态 `max_output_tokens`，经上下文窗口钳制（估算 prompt + 输出 ≤
model_context_limit − safety_margin）；(b) 逐请求把 max_tokens 传到 GLM/Ollama；(c) 捕获真实
`usage`/`finish_reason`（流式+非流式）进 QueryLog + `chat.answer` span；(d) max_chars 提为宽松安全网。

**非目标**：不改 SSE 事件契约/citation 契约/resolver/routing/检索策略与选择语义（Batch 2 冻结）；
不动 rewriter/decomposer 工厂的自有 max_tokens（256/2048 保持）；不动 thinking_type 行为；
**不要**把逐 sub-query 的分类"去重"成 turn 级（per-sub-query 分类是有意为之，语义更准——
chat_service 日志用 turn 级、retrieval 用 sub-query 级的现状保持）。

## 2. 任务分解（≈450 行含测试）

### M1 GenerationBudget（`domain/tokens/budget.py`，新文件，纯函数）
```python
@dataclass(frozen=True)
class GenerationBudget:
    max_output_tokens: int
    prompt_tokens_estimate: int
    clamped: bool          # True 当被窗口/hard_max 压低
def build_generation_budget(
    *, query_type: str, prompt: str,
    query_policy: Mapping[str, Any], generation: Mapping[str, Any], context: Mapping[str, Any],
) -> GenerationBudget
```
- desired = `query_policy[query_type].max_output_tokens`，缺省 `generation.default_max_tokens`(4096)。
- hard = `generation.hard_max_tokens`(16384)。
- prompt_est = `estimate_tokens(prompt)`（复用 Batch 1 估算器，禁止裸 len）。
- available = `context.model_context_limit`(128000) − prompt_est − `context.safety_margin_tokens`(2000)。
- `max_output_tokens = max(256, min(desired, hard, available))`；`clamped = 结果 < desired`。
- 全部读数用 `_positive` 式防御解析（参考 policy.py），非法配置回退默认。

### M2 生成器逐请求参数 + usage 捕获（`infrastructure/llm/generator.py` + 协议）
- `Generator` Protocol 与 `ExtractiveGenerator`/`GLMGenerator`/`OllamaGenerator`/`FallbackGenerator` 的
  `generate`/`stream_generate` 增加**keyword-only** 可选参：`max_tokens: int | None = None`、
  `usage_sink: dict | None = None`（默认 None ⇒ 行为与今日完全一致）。
- GLM：body 的 `"max_tokens"` 用 `max_tokens if max_tokens is not None else self._config.max_tokens`。
  流式：`_iter_sse_json_payloads` 产出的每个 payload 里，读 `choices[0].finish_reason`（非空即记）与
  顶层 `usage`（GLM 在最终 chunk 给出：`prompt_tokens/completion_tokens/total_tokens`，
  reasoning 在 `completion_tokens_details.reasoning_tokens`，缺省 0）→ 写入 `usage_sink`（键：
  `prompt_tokens, completion_tokens, reasoning_tokens, finish_reason, model`）。非流：从响应体同样提取。
  **解析必须防御式**：任何字段缺失/形状不对 ⇒ 跳过，不抛错、不影响文本流。
- Ollama：best-effort 映射 `prompt_eval_count→prompt_tokens`、`eval_count→completion_tokens`、
  `done_reason→finish_reason`；缺失则不写。
- Fallback：把两个参数透传给 primary/fallback。
- retry 语义不变；usage_sink 在重试时以最后一次成功尝试为准（每次尝试前不清空调用方的 dict，只覆盖写）。

### M3 AnswerService 接算 + 上抛（`application/answer_service.py` + `container.py`）
- `AnswerService.__init__` 增可选 `generation_config / context_config / query_policy`（Mapping，默认 None
  ⇒ 不做预算，行为如今日）；`container.py` 构建时传 `app_config.generation / app_config.context /
  app_config.query_policy`。
- `stream_answer` / `answer` 增 keyword-only `query_type: str = "unknown"`。构建 prompt 后：配置齐备时
  `budget = build_generation_budget(...)`，创建 `usage: dict = {}`，经**安全调用助手**把
  `max_tokens=budget.max_output_tokens, usage_sink=usage` 传给生成器——助手先带 kwargs 调，
  `TypeError` 则退回无 kwargs 调（兼容测试假件与自定义生成器，fail-safe）。
- `AnswerStream` 增字段：`max_output_tokens: int = 0`、`prompt_tokens_estimate: int = 0`、
  `usage: dict = field(default_factory=dict)`（sink 引用——流被消费完后才被生成器填充，调用方事后读）。
  `AnswerResult`（非流）同样增 `usage: dict` 与 `max_output_tokens`（pydantic 给默认）。
- chat_service 把 turn 级 `query_class.query_type` 传入 `_stream_answer_from_service` → `stream_answer`。

### M4 chat_service 观测接线（消费完流之后读 sink）
- doc/hybrid 路由：每个 sub-query 流消费完后，从 `AnswerStream.usage` 读数并**累加**进 `_QueryLogState`：
  `prompt_tokens/completion_tokens/reasoning_tokens` 求和；`max_output_tokens` 取各 sub 预算最大值；
  `finish_reason`：任一 sub 为 `"length"` ⇒ 记 `"length"`，否则记最后一个非空值。
- `chat.answer` span attributes 增：`max_output_tokens, prompt_tokens, completion_tokens,
  reasoning_tokens, finish_reason`（沿用现有 `_finish_span`，聚合数字/短枚举，core-class）。
- db 路由与确定性路径（`_model_grade_answer`/`_db_answer_text`）不产生 usage，字段留默认——不造假数。

### M5 max_chars 安全网（两个 yaml 同步）
- `llm.glm.max_chars: 8000 → 65536`，注释写明：真实控制是 token 预算（context+generation），
  max_chars 只是防极端的字符级保底；`_shrink` 逻辑本身不动。

## 3. 验收门（Codex 写测试，全绿才算完）

- **G1 预算单测**（`test_generation_budget.py`）：single_fact→1024、summary→8192、未知类型→default 4096；
  超长 prompt（构造 estimate>124k tokens 的文本）⇒ 被 available 钳制且 ≥256、`clamped=True`；
  永不超过 hard_max；`prompt_est + max_output + safety ≤ model_context_limit` 恒成立（property 式断言）；
  非法配置（负数/字符串）回退默认。
- **G2 usage 捕获单测**（扩 `test_llm_streaming.py`）：假 SSE 流最终 chunk 带
  `{"usage":{"prompt_tokens":120,"completion_tokens":64,"completion_tokens_details":{"reasoning_tokens":8}},
  "choices":[{"delta":{},"finish_reason":"length"}]}` ⇒ sink 全部命中且文本流内容不受影响；
  finish_reason=stop 正常路径；畸形 usage（缺键/非 dict）⇒ 不抛错、sink 部分为空；
  `max_tokens=123` 传参 ⇒ 断言请求 body 的 max_tokens==123；不传 ⇒ body 用 config 值（回归钉）。
- **G3 AnswerService 集成**：带配置构建 ⇒ stream_answer(query_type="summary") 的生成器收到
  max_tokens==8192（假生成器记录 kwargs）；假生成器**不支持** kwargs（裸 `def stream_generate(self,p,e)`）
  ⇒ TypeError 回退、照常出文本（fail-safe 钉死）；不带配置构建 ⇒ 完全今日行为。
- **G4 chat 观测**：TestClient/假生成器（sink 填 finish_reason="length"）跑 doc 路由 ⇒
  `QueryLogRecord.finish_reason=="length"`、prompt/completion tokens 落库、`chat.answer` span 带新属性；
  db 路由 ⇒ 字段留默认；SSE 事件序列与 schema 与改前一致（逐事件断言）。
- **G5 零回归**：`cd apps\api && .venv\Scripts\python.exe -m pytest app\tests -q` 全绿；ruff 干净；
  rewriter/decomposer 相关测试不动且全绿（它们的生成器不收新 kwargs）；冻结评测集只读。

## 4. Codex 边界与 Claude 审核点

- **可改/新建**：`domain/tokens/budget.py`（新）、`domain/generation/generator.py`（仅协议与
  Extractive 的 kwargs）、`infrastructure/llm/generator.py`（M2）、`application/answer_service.py`（M3）、
  `application/chat_service.py`（仅 M3 传参 + M4 观测接线）、`application/container.py`（仅 AnswerService
  构参）、两个 yaml（仅 max_chars）、测试文件（新建 `test_generation_budget.py`、扩
  `test_llm_streaming.py`/`test_chat_service.py`/`test_answer_budget_foundations.py`）。
- **不可改**：`schemas/events.py`（SSE 契约）、`api/citations.py`、resolver/routing/window/rewriter/
  decomposer、`domain/retrieval/policy.py`/`selection.py` 语义（Batch 2 冻结）、`_apply_thinking` 与
  thinking_type 行为、rewriter/decomposer 工厂的自有 max_tokens、`apps/web` 全部。
- 工作区有其它会话的未提交改动（admin/observability/embedding/index_rebuild/badcase/oracle 等）：
  **不要动、不要顺手修、不要 revert**；`answer_service.py`/`domain/generation/generator.py` 的现有
  未提交流式管线就是你的基线，在其上叠加。
- 全程禁止 git add/commit/push；留工作区给 Claude 复核（P9 交接模式）。
- **Claude 审核点**：
  1. 恒等式抽查：任意配置组合下 `prompt_est + max_output + safety ≤ model_context_limit`。
  2. sink 不通路径（假件无 kwargs、GLM 异常、db 路由）全部 fail-safe，主答链路零影响。
  3. `finish_reason=length` 端到端可见（Claude 实弹：真 GLM `max_tokens=16` 强制截断 ⇒ 日志/Span 记到
     length + 真实 usage 数字覆盖估算）。
  4. 请求 body 抽查：max_tokens 逐请求生效；未传时与改前 body 逐字节一致。
  5. SSE 逐事件对比改前改后一致；rewriter/decomposer 路径无 diff。

## 5. Codex 启动提示词（复制整段直接投喂）

```text
你是 Codex，在仓库 E:\TraeWorkStation\enterprise-rag-v2 内工作。先读 AGENTS.md，再读
docs/decisions/answer_budget_master_plan.md 与 docs/decisions/answer_budget_batch3_output_budget.md
（本次唯一规格，2026-07-10 Claude 拟定、业主已批）。任务：实现 batch3 §2 的 M1-M5，让 §3 的 G1-G5 全绿。

硬性纪律（违反任何一条 = 交付作废）：
1. 只改/建 §4「可改/新建」清单内文件。禁碰 schemas/events.py、api/citations.py、resolver/routing、
   retrieval policy/selection 语义、thinking 行为、rewriter/decomposer 工厂预算、apps/web。
2. 新参数一律 keyword-only 且默认 None/缺省 ⇒ 不传参时所有请求 body、所有行为与改前逐字节一致
   （G2 有回归钉）。AnswerService 侧必须有 TypeError 安全回退（G3 钉死）。
3. usage/finish_reason 解析防御式：任何缺失/畸形 ⇒ 跳过不抛错；sink 只增写不清空；
   观测失败绝不影响答案文本流。
4. 预算数学恒等式：max_output = max(256, min(desired, hard_max, limit - prompt_est - safety))；
   G1 必须含 property 式断言 prompt_est + max_output + safety ≤ model_context_limit。
5. db 路由与确定性答案路径不伪造 usage（字段留默认）。
6. 不要"优化"掉 per-sub-query 分类（有意设计）；不要动 Batch 2 的选择逻辑。
7. 工作区有其它会话未提交改动：不动、不修、不 revert；answer_service.py 与 domain/generation/generator.py
   的未提交流式代码就是基线。
8. 全程禁止 git add/commit/push。测试：cd apps\api 后 .venv\Scripts\python.exe -m pytest app\tests -q；
   conftest 已钉死测试 env，严禁改根 .env；冻结评测集只读。

自检（Claude 会复跑）：
 a. grep：不传 max_tokens 的调用路径（rewriter/decomposer/plain-chat）body 无变化。
 b. G1 恒等式断言存在且随机化多组配置。
 c. chat_service 的 diff 仅限传 query_type + 事后读 sink 两处。
 d. 两个 yaml 的 max_chars 同步为 65536 且带注释。

交付报告（纯文本）：改动文件清单、G1-G5 逐条证据（测试名+结果行）、自检输出、未决问题。
```

—— 拟定：Claude（2026-07-10，基于已批主计划）。状态：待 Codex 实现。
