# Batch 4：工作记忆相关性选择 + 长答案压缩（问题 A / B / I）

> 2026-07-10。主计划见 `answer_budget_master_plan.md`；Batch 1/2/3 已提交（3e898ad / 2a92649 / e2e1033）。
> 本批把"最近 5 轮机械全注入"升级为"只喂真正相关的历史，并把超长历史压缩"。**这是六批里对活跃
> 记忆链路动刀最深的一批**——它插在 `select_memory_window` 与 `resolve_context` 之间，直接决定
> resolver/rewriter 能不能继承到主题。Codex 实现后**不提交**，Claude 复核后提交。

## 0. 现状（已核实，2026-07-10）

`chat_service.run_chat_stream`（:191-197）当前链路：
```python
history = select_memory_window(request.history)                       # 原始最近 5 轮（window.py:9）
resolution = resolve_context(request.message, history)                # 规则梯，吃全量 history
rewritten = await _rewrite_with_context(query_rewriter, resolution, history)  # LLM 追问改写，吃全量 history
```
- `select_memory_window(history, max_rounds=5)`：只跳短寒暄，返回 `list[ChatTurn]`（时间正序）。
- `ChatTurn = {role, content}`（无元数据）。检索 history-blind：历史只经 `standalone_query`/`entities` 影响检索。
- resolver 继承主题靠 `_last_substantive_user_message(history)`（取最近实质 user 轮）；分支
  `_is_subjectless_followup`（无主语追问）与 `_FOLLOWUP_SHORT_RE`（"X呢"）都依赖它。
- **关键事实**："在建产能有多少"这类追问 resolver 规则**匹配不到**（"在建"非 cue 词），它的主题继承
  是靠 **LLM rewriter** 完成的——`_rewrite_with_context` 仅在 `new_question + 有 history + 无槽位` 时触发，
  用 history 里的"日本东丽"轮改写。**所以：谁削掉了那个历史轮，谁就打断了 rewriter 的继承。**
- QueryLog 已有 Batch 1 字段：`working_memory_total_turns / working_memory_selected_turns /
  working_memory_selection_mode / working_memory_tokens`（本批填上）。`working_memory` 配置块已就位
  （max_effective_turns / adaptive_selection / max_memory_tokens / summary_threshold_tokens /
  long_answer_summary_threshold_tokens）。`estimate_tokens` 已校准（±15%）。

## 1. 目标 / 非目标

**目标**：新增 `WorkingMemorySelector`——对最近 ≤5 轮**确定性**地判相关性，只把相关子集（且超长轮经
压缩）喂给 resolve_context / rewriter / plain-chat；产出可观测（选了几轮、为何、多少 token）。

**非目标**：不改检索/生成/路由/SSE/citation；不改 resolver 分支语义与 rewriter 触发条件（只是喂给它们
的 history 变成"选中子集"）；不引入长期记忆；不持久化（压缩是逐轮瞬态，不写库、不改前端协议）；
**默认不新增 LLM 调用**——五个必测场景全部可确定性判定（见 §3），LLM 消歧/摘要是可选、门控、默认关。

## 2. 任务分解（≈450 行含测试）

### M1 WorkingMemorySelector（`domain/context/working_memory.py`，新文件，确定性、故障安全）
```python
@dataclass(frozen=True)
class WorkingMemorySelection:
    selected_turns: list[ChatTurn]   # 相关子集（时间正序；超长轮已压缩）
    total_turns: int                 # 输入窗口的"实质轮"数
    selected_count: int              # 选中的"实质轮"数
    selection_mode: str              # entity|pronoun|continuation|topic_switch|recent|all|none
    relevance_reason: str            # 人读原因（进 span，短、无敏感原文）
    memory_summary: str              # 压缩后的记忆文本（可空）
    memory_tokens: int               # estimate_tokens(selected 内容)

def select_working_memory(
    current_query: str, window: list[ChatTurn], *, config: Mapping[str, Any] | None = None,
) -> WorkingMemorySelection
```
- **实质轮**：一条 user + 其后紧邻 assistant（沿用 window 的配对直觉；本函数在 window 输出上再筛）。
- **相关性判定（首个命中即定；务必保守——见风险条）**：
  1. `none`：window 空 ⇒ 选空。
  2. `topic_switch`（选空、不继承）：命中显式切换语 `^(换个话题|换个问题|另外问|不聊这个|重新问)` ；
     **或** 当前 query 自带主谓（`_SUBJECT_PREDICATE_RE`，从 resolver import）**且**与历史实体零重叠。
     —— 这是场景 4「贵州能源生产什么型号」不得继承日本东丽。
  3. `entity`：当前 query 抽取的实体（复用 `_ENTITY_PREFIX_RE` + 表事实公司词的轻量抽取）与某些轮的
     实体重叠 ⇒ 选这些轮（含其配对 assistant）。—— 场景 1「日本东丽和东邦…」选中含日本东丽的 T1/T2。
  4. `pronoun`：当前含指代 `它|它们|他们|这些|那些|上面|上述|前面` ⇒ 选最近一个实质轮。—— 场景 2「它呢」。
  5. `continuation`：`_is_subjectless_followup(current)`（从 resolver import）为真 ⇒ 选最近实质轮。
  6. `recent`（**默认，兜底保守**）：其余一律选最近一个实质轮。
- **保守铁律**：除 `topic_switch`/`none` 外，任何情况**至少保留最近一个实质轮**——因为 resolver 的
  无主语分支与 rewriter 的继承都依赖它；宁可多留，绝不可把"在建产能有多少"这类判空导致 rewriter
  拿不到"日本东丽"（那会直接回退到本次会话早先修好的 bug）。
- **故障安全**：整函数 try/except 包裹；任何异常 ⇒ 返回 `selected_turns=window, mode="all"`
  （= 今日全量行为）。选择器出错绝不打断主答链路。
- 纯函数：无 IO、不改入参、返回新对象。

### M2 长答案压缩（同文件，分级；规则兜底强制、LLM 可选门控）
- 对**选中**的每个轮，按 `estimate_tokens(content)` 分级压缩（阈值读 `working_memory` 配置）：
  - `≤ summary_threshold_tokens`(800)：原样保留。
  - `≤ long_answer_summary_threshold_tokens`(2000)：规则压缩——取首句/主题句 + 正则抽取的精确标识符
    （型号 `[A-Z]{2,4}\d[\w-]*` / 牌号 / 公司名 / 订单号 `(?:RD|EP)\d{8,16}`）+ 关键实体，拼成紧凑串。
  - `> 2000`：若 `working_memory.summary_model` 配置了（或复用 rewrite_model）**且**门控开
    ⇒ 调 LLM 摘要（短超时，失败/超时 **降级到规则压缩**）；否则直接规则压缩。**默认门控关**。
- 压缩只作用于喂下游的副本；`selected_turns` 里放压缩后的 ChatTurn（role 不变、content 换成压缩串）。
  `memory_summary` = 选中轮压缩内容的可读汇总（供 span/调试，可为空）。
- **压缩必须保标识符**：型号/牌号/公司/订单号原样保留（下一轮可能指代它们）；寒暄轮不进摘要。

### M3 接线（chat_service，唯一改动点，保守替换）
```python
history = select_memory_window(request.history, max_rounds=_mem_rounds(app_config))   # 可选：读 max_effective_turns
selection = select_working_memory(request.message, history, config=app_config.working_memory)
memory = selection.selected_turns
resolution = resolve_context(request.message, memory)                 # 原 history → memory
rewritten = await _rewrite_with_context(query_rewriter, resolution, memory)   # 原 history → memory
# ... chat 兜底路由 _generate_reply(..., history=memory)             # 原 history → memory
```
- `chat.context` span 不动；**新增** `chat.memory` span（在 select_working_memory 前后）attributes：
  `total_turns / selected_turns / selection_mode / memory_tokens`（聚合数字+短枚举，core-class）。
- `_QueryLogState` 增字段并在 to_record 透传 Batch 1 的四个 working_memory_* 字段；run_chat_stream 里
  从 `selection` 赋值：`working_memory_total_turns=selection.total_turns` 等。
- `container` 需要把 `app_config.working_memory` 能传到（chat.py 已从 container 取各依赖；若走
  container 属性，加一个 `self.working_memory_config = app_config.working_memory`，或直接在 chat_service
  用 `get_app_config()`——与现有 span/config 读法一致即可，别新造机制）。

### M4 max_effective_turns 接通（顺手，低风险）
- `select_memory_window` 的 `max_rounds` 由 `working_memory.max_effective_turns`(5) 驱动（chat_service 传入），
  而非硬编码 5；缺省仍 5。window.py 语义不动，只是调用方传参。

## 3. 验收门（Codex 写测试；五个必测场景 + 全回归）

- **G1 选择器单测**（`test_working_memory.py`，用主计划 §Working Memory Policy 的五场景 + 保守铁律）：
  - **场景1**：5 轮 [日本东丽/日本东丽产能/你好/永成新材/YC8S拉伸强度]，current="日本东丽和东邦谁的产能更高"
    ⇒ mode=entity，selected 含日本东丽两轮、不含寒暄/永成/YC8S 轮。
  - **场景2**：current="它呢" ⇒ mode=pronoun，selected=最近实质轮。
  - **场景3**：history 末轮主题=日本东丽，current="在建产能有多少" ⇒ **至少保留日本东丽那轮**
    （mode=recent 或 continuation 均可），断言 selected 非空且含"日本东丽"。
  - **场景4**：current="贵州能源生产什么型号的碳纤维？" ⇒ mode=topic_switch，selected 空（不继承）。
  - **场景5**：末轮 assistant 8000 tokens ⇒ selected 里该轮 `estimate_tokens ≤ max_memory_tokens`(4000)，
    且压缩后仍含原文里的公司名/型号/订单号等标识符（断言若干精确串存在）。
  - 保守铁律：构造若干"非明确切换"的短追问 ⇒ 一律 selected 非空。
  - 故障安全：注入抛异常的内部依赖（monkeypatch）⇒ 返回 mode="all" 全量、不抛。
- **G2 接线/端到端**（扩 `test_chat_service.py` / `test_answer_budget_foundations.py`）：
  - 场景3 走 doc 路由（假 rewriter 记录收到的 history）⇒ rewriter 收到的 memory **含日本东丽轮**
    （证明选择器没削掉 rewriter 依赖的轮，即"在建产能"继承不回归）。
  - 场景4 ⇒ resolve_context 收到空 memory ⇒ dialogue_act=new_question、不继承。
  - `QueryLogRecord.working_memory_*` 落库正确；`chat.memory` span 有四属性；SSE 事件序列与 schema
    改前改后逐项一致。
- **G3 全回归（本批最重）**：`test_context_resolver.py` / `test_query_rewriter.py` /
  `test_context_window.py` / `test_chat_service.py` / `test_chat_memory_window_api.py` **全部保持通过、
  一个断言都不许改**。（选择器是新增前置层；对这些既有短历史用例必须透明——它们要么命中 entity/
  pronoun/continuation 而保留相关轮，要么 recent 兜底保留最近轮。若有回归，改选择器逻辑，不改用例。）
- **G4**：`pytest app\tests -q` 全绿；ruff 干净；冻结评测集只读零回归。

## 4. Codex 边界与 Claude 审核点

- **可改/新建**：`domain/context/working_memory.py`（新）、`chat_service.py`（仅 M3 三处 history→memory
  替换 + chat.memory span + QueryLog 赋值）、`container.py`（至多加一个 working_memory_config 属性）、
  `window.py`（仅 max_rounds 由调用方传参，语义不动）、测试文件。
- **不可改**：resolver 各分支与 `_last_substantive_user_message`/`_is_subjectless_followup`/
  `_SUBJECT_PREDICATE_RE` 语义（只 import 复用）、rewriter 触发条件、SSE/events、citations、检索/生成/
  路由、Batch 2/3 的 policy/selection/budget、`apps/web`。
- 工作区多会话未提交改动一律不动、不修、不 revert。全程禁 git add/commit/push，留工作区给 Claude 复核。
- **Claude 审核点**：
  1. 保守铁律真落地：grep/构造断言证明除 topic_switch/none 外 selected 恒非空；"在建产能有多少"
     端到端 rewriter 仍拿到日本东丽（本会话早先修的 bug 不回归）。
  2. 故障安全：内部抛错 ⇒ 全量回退，主链路零影响。
  3. 压缩保标识符（型号/牌号/公司/订单号）；寒暄不进摘要；压缩是瞬态、无持久化、无前端协议改动。
  4. chat_service 的 diff 仅限 M3 列出的点；resolver/rewriter/检索段零 diff。
  5. G3 既有记忆测试零改动全绿（逐文件确认没被"改用例掩盖"）。
  6. Claude 实弹：真实多轮（日本东丽→在建产能→换贵州能源）跑一遍，确认继承/切换都对。

## 5. Codex 启动提示词（复制整段直接投喂）

```text
你是 Codex，在仓库 E:\TraeWorkStation\enterprise-rag-v2 内工作。先读 AGENTS.md，再读
docs/decisions/answer_budget_master_plan.md 与 docs/decisions/answer_budget_batch4_working_memory.md
（本次唯一规格，2026-07-10 Claude 拟定、业主已批）。任务：实现 batch4 §2 的 M1-M4，让 §3 的 G1-G4 全绿。

硬性纪律（违反任何一条 = 交付作废）：
1. WorkingMemorySelector 必须确定性、纯函数、故障安全：任何内部异常 ⇒ 返回 selected_turns=window、
   mode="all"（今日全量行为），绝不抛、绝不打断主答链路。五个必测场景全部确定性判定，默认不加任何
   LLM 调用；LLM 消歧/摘要仅在配置门控开时可选，且失败降级到规则。
2. 保守铁律：除 topic_switch 与空窗口外，任何情况至少保留最近一个实质轮。特别地，"在建产能有多少"
   这类无主语追问，其主题继承是靠 LLM rewriter 完成的——你若把它对应的历史轮削掉，就会打断继承、
   让本会话早先修好的 bug 回归。G2/G3 会端到端钉死这一点。
3. 只改/建 §4 清单文件。禁改 resolver 分支语义、rewriter 触发条件、SSE/events、citations、检索/生成/
   路由、Batch 2/3 的 policy/selection/budget、apps/web。复用 resolver 的
   _SUBJECT_PREDICATE_RE/_is_subjectless_followup/_ENTITY_PREFIX_RE（import，禁复制或另写变体正则）。
4. 压缩是逐轮瞬态：不持久化、不改 chat_messages、不改前端协议；必须保留型号/牌号/公司/订单号等精确
   标识符；寒暄轮不进摘要。
5. G3 全回归最重：test_context_resolver / test_query_rewriter / test_context_window / test_chat_service /
   test_chat_memory_window_api 全部保持通过且一个断言都不许改。有回归改你的选择器，不改用例。
6. 工作区有其它会话未提交改动：不动、不修、不 revert。全程禁 git add/commit/push，留工作区给 Claude。
   测试：cd apps\api 后 .venv\Scripts\python.exe -m pytest app\tests -q；conftest 已钉死测试 env，禁改根 .env；
   冻结评测集只读。

自检（Claude 会复跑）：
 a. 端到端：日本东丽轮 + current="在建产能有多少" ⇒ 传给 rewriter 的 memory 含"日本东丽"。
 b. current="贵州能源生产什么型号的碳纤维？"（有历史）⇒ mode=topic_switch、selected 空。
 c. 8000-token 末轮 ⇒ 选中后 estimate_tokens ≤ 4000 且保留标识符。
 d. 注入内部异常 ⇒ mode="all" 全量回退。
 e. chat_service diff 仅限 §M3 列出的点；resolver/rewriter/检索段零 diff。

交付报告（纯文本）：改动/新建文件清单、G1-G4 逐条证据（测试名+结果行）、a-e 自检输出、未决问题。
```

—— 拟定：Claude（2026-07-10，基于已批主计划）。状态：待 Codex 实现。
