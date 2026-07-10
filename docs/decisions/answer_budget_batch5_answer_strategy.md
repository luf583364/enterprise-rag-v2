# Batch 5：答案策略路由（one_shot / summary_export）——问题 H 策略 1+2

> 2026-07-10。主计划见 `answer_budget_master_plan.md`；Batch 1-4 已提交（3e898ad / 2a92649 / e2e1033 /
> 74581b2）。业主范围决策（冻结）：summary_export 只做"策略判定 + 确定性摘要 + 导出指引文案"，
> **不建**真业务数据导出；map_reduce 属 Batch 6，本批策略枚举包含它但**永不返回**它。
> Codex 实现后**不提交**，Claude 复核后提交。

## 0. 现状（已核实，2026-07-10）

- `chat_service._run_doc_answer`：每 sub-query 先判 `_wants_model_grade_enumeration(query)`——命中则走
  `_model_grade_answer(query, items)` 确定性完整表格（绕过 LLM），否则流式 LLM + `_evidence_summary`
  空答兜底。hybrid 路由同构。
- `QueryLogRecord.answer_strategy`（Batch 1，str 默认 ""）**尚无人写**；`chat.answer` span 已有
  max_output_tokens 等 Batch 3 属性。
- `answer_strategy` 配置块（Batch 1）：`summary_export_row_threshold: 30`、`map_reduce_*`（Batch 6 用）。
- `QueryClass`（Batch 1）：query_type / is_table_aggregation 等。`_group_models_and_fields` 可从表事实
  文本解析出 型号→{牌号,规格} 分组（chat_service 内，单一来源）。
- db 路由：受管目录 `max_rows` 上限 1/20 < 任何合理阈值 ⇒ db 结果集**当前不可能**触发 summary_export；
  本批不做 db 侧判定（留档说明，将来解封行数上限时再接）。
- **关键业务约束**：上海石化 47 行"型号+规格"完整表格是业主明确点名要的效果（2026-07-09 验收过）。
  阈值 30 会把它退化成摘要——**默认阈值必须上调到 100**，并用回归钉锁死 47 行全表输出。

## 1. 目标 / 非目标

**目标**：新增 `AnswerStrategyRouter`（确定性）：普通问题 one_shot（今日行为原样）；超大结构化结果集
（行数 > 阈值）→ summary_export：确定性摘要（总数 + 分组统计 + 前 K 行预览表）+ "完整结果请导出"
指引文案；策略写入 QueryLog + span。

**非目标**：不建真导出（无新端点/无 xlsx/不触碰 governance export）；不实现 map_reduce（Batch 6）；
不改 SSE/citation 契约（摘要与指引都是 `AnswerDeltaEvent` 文本）；不改 db 路由；不改 Batch 2/3/4 语义。

## 2. 任务分解（≈300 行含测试）

### M1 策略路由（`domain/generation/strategy.py`，新文件，纯函数）
```python
AnswerStrategy = Literal["one_shot", "summary_export", "map_reduce"]  # map_reduce 本批永不返回

@dataclass(frozen=True)
class AnswerStrategyDecision:
    strategy: AnswerStrategy
    reason: str                     # 短 slug：default_one_shot / structured_rows_over_threshold
    structured_row_count: int       # 表事实行数（用于观测）

def decide_answer_strategy(
    query_class: QueryClass, items: list[EvidenceItem], *, config: Mapping[str, Any] | None = None,
) -> AnswerStrategyDecision
```
- 判定（确定性、无 LLM）：`structured_row_count` = items 中 `source_type=="table_fact"` 的条数；
  当 `query_class.is_table_aggregation or query_class.query_type in {"list","table_aggregation"}`
  **且** `structured_row_count > summary_export_row_threshold`(默认 100) ⇒ `summary_export`；
  否则 `one_shot`。配置缺失/非法 ⇒ 阈值回退 100；任何异常 ⇒ one_shot（故障安全）。

### M2 summary_export 渲染（chat_service 内，复用既有单一来源）
- 新增 `_summary_export_answer(query, items, *, preview_rows=20) -> str`：复用
  `_group_models_and_fields`/`_company_from_items` 产出——
  `"{company}相关结构化记录共 N 条，覆盖 M 个型号。以下为前 K 行预览："` + 前 K 行的 markdown 表
  （列选择沿用 `_model_grade_answer` 的语义）+ 尾行
  `"结果较多，以上仅为预览；完整结果请使用管理台导出功能获取。"`。全部确定性文本，走
  `AnswerDeltaEvent`，前端无需任何改动（markdown 表已有渲染）。

### M3 接线（chat_service，doc + hybrid 的聚合分支）
- `_run_doc_answer` 每 sub-query：`decision = decide_answer_strategy(query_class, result.evidence.items,
  config=...)`（query_class 由 run_chat_stream 传入——沿用 Batch 3 已传的 turn 级 query_class）。
  - `summary_export` ⇒ 输出 `_summary_export_answer(...)`（替代完整表/LLM 流）；
  - 否则维持现状（`_wants_model_grade_enumeration` ⇒ `_model_grade_answer` 完整表；再否则 LLM 流）。
- 策略观测：`query_log.answer_strategy` 取本 turn 的"最重"策略（任一 sub 为 summary_export 即记它，
  否则 one_shot）；`chat.answer` span 增 `answer_strategy` 属性。db 路由不写（留空——不是生成策略）。
- citations 逻辑不动（仍来自 selected evidence，1:1）。

### M4 配置（两个 yaml 同步）
- `answer_strategy.summary_export_row_threshold: 30 → 100`，注释：
  `# 上海石化 47 行完整表格是业主验收过的必保场景；阈值必须 > 47`。

## 3. 验收门

- **G1 路由单测**（`test_answer_strategy.py`）：`list`/`table_aggregation` + 101 条表事实 ⇒
  summary_export（reason=structured_rows_over_threshold）；100 条 ⇒ one_shot（边界=严格大于）；
  `single_fact` + 200 条 ⇒ one_shot（类型不符不触发）；items 全为 chunk ⇒ one_shot；
  config 缺失/负数 ⇒ 阈值回退 100；异常注入 ⇒ one_shot。**永不返回 map_reduce**（枚举断言）。
- **G2 渲染**：150 条合成表事实 ⇒ 答案含"共 150 条"、预览表 ≤20 行、含导出指引句；标识符（型号/牌号）
  在预览行中原样保留；输出是纯 `AnswerDeltaEvent` 文本（无新事件类型）。
- **G3 业主场景回归钉（最重）**：真实形状的 47 行上海石化式数据（或直读 `data/app.db` 构造等价 fixture）
  + "上海石化生产多少种型号，分别有哪些型号和规格" ⇒ **仍输出完整表格**（`| 型号 | 规格 |` 全 16 型号，
  answer_strategy=one_shot）——阈值 100 下 47 行不得被摘要化。
- **G4 观测与契约**：summary_export 请求 ⇒ `QueryLogRecord.answer_strategy=="summary_export"`、span 含
  该属性；SSE 事件序列/类型与改前一致；citations 数与 selected evidence 一致；db 路由 answer_strategy
  留空。
- **G5 零回归**：全量 pytest 绿；ruff 干净；`test_chat_service.py` 等既有文件的断言一个不许改；
  冻结评测集只读。

## 4. Codex 边界与 Claude 审核点

- **可改/新建**：`domain/generation/strategy.py`（新）、`chat_service.py`（仅 M2 渲染函数 + M3 接线 +
  span/log 一行）、两个 yaml（仅阈值+注释）、测试（新 `test_answer_strategy.py`、扩既有 chat 测试**只加
  不改**）。
- **不可改**：SSE/events、citations、db 路由、governance export（不新建导出通道）、`_model_grade_answer`
  与 `_group_models_and_fields` 语义（只调用）、Batch 2/3/4 全部语义、resolver/rewriter/selector、apps/web。
- 工作区其它会话未提交改动不动不修不 revert；全程禁 git add/commit/push。
- **Claude 审核点**：① G3 业主场景用真实 `data/app.db` 实测（47 行仍全表）；② 150 行合成集实测
  summary_export 文案与预览表；③ chat_service diff 仅限 M2/M3；④ 枚举断言 map_reduce 永不返回；
  ⑤ 阈值两 yaml 同步且注释到位。

## 5. Codex 启动提示词（复制整段直接投喂）

```text
你是 Codex，在仓库 E:\TraeWorkStation\enterprise-rag-v2 内工作。先读 AGENTS.md，再读
docs/decisions/answer_budget_master_plan.md 与 docs/decisions/answer_budget_batch5_answer_strategy.md
（本次唯一规格，2026-07-10 Claude 拟定、业主已批）。任务：实现 batch5 §2 的 M1-M4，让 §3 的 G1-G5 全绿。

硬性纪律（违反任何一条 = 交付作废）：
1. 业主场景回归钉最重：47 行上海石化式 table_aggregation 必须仍输出完整表格（阈值默认改 100 并注释
   原因）；G3 不绿 = 交付作废。
2. 策略判定纯确定性、故障安全（异常 ⇒ one_shot）；map_reduce 枚举存在但本批永不返回（断言钉死）。
3. 不建任何真导出：无新端点、无 xlsx、不碰 governance export——summary_export 只是确定性摘要+指引文案，
   全部经 AnswerDeltaEvent 输出，SSE/citation 契约零改动。
4. 复用 _group_models_and_fields/_company_from_items/_model_grade_answer（只调用不改语义、不复制逻辑）。
5. db 路由不写 answer_strategy（受管行数上限 1/20 触发不了，留档不接）。
6. 只改 §4 清单文件；既有测试只加不改；工作区其它会话改动不动不修不 revert；全程禁 git add/commit/push。
   测试：cd apps\api 后 .venv\Scripts\python.exe -m pytest app\tests -q；禁改根 .env；冻结评测集只读。

自检（Claude 会复跑）：
 a. 47 行真实形状数据 ⇒ 完整表 + answer_strategy=one_shot。
 b. 150 行 ⇒ "共 150 条" + ≤20 行预览 + 导出指引句 + answer_strategy=summary_export。
 c. 枚举断言：decide_answer_strategy 的返回值 ∈ {one_shot, summary_export}。
 d. chat_service diff 仅限 M2/M3；两 yaml 阈值同步为 100。

交付报告（纯文本）：改动/新建文件清单、G1-G5 逐条证据、a-d 自检输出、未决问题。
```

—— 拟定：Claude（2026-07-10，基于已批主计划）。状态：待 Codex 实现。
