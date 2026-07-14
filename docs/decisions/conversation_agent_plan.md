# ConversationQueryAgent + ConversationHistoryExecutor：连续问答收口重构

> v2（2026-07-14）。融合业主提供的 GPT 方案与本仓库真实代码审计；v1 的根因结论不变，架构按
> GPT 的 Planner/Executor 分离方案升级，并纠正其 4 处与 V2 代码不符的假设（见 §2）。
> 交接协议不变：本文档是唯一实施依据，Codex 实现后不提交，Claude 独立复核后精确 stage + commit。
> 前置条件：Business Workspace Batch 6 已交付并复核提交（同一工作区不并行跑两个 Codex 任务）。

## 0. 黄金场景（完成标准，逐条验收）

| # | 场景 | 预期 |
|---|---|---|
| 1 | Q1"产品A是哪家公司开发的" → Q2"它有哪些主要功能" | Q2 用 recent_memory 改写成独立问题，正常走 doc 检索 |
| 2 | 20 轮对话后问"我第一个问题是什么" | 从 full_history 返回 Q1 原文；不检索、不进 Router、citations 空 |
| 3 | "我最开始问的那个产品有哪些型号" | 从 full_history 定位早期实体，改写成独立问题，再正常路由 |
| 4 | "上个问题我问了什么" | 返回当前问题**之前**的用户消息，绝不返回当前问题本身 |
| 5 | "它呢？"且历史存在多个候选对象 | clarify，不盲改写、不默认 doc、不附伪引用 |
| 6 | 截图三连败（"我最开始问的是哪家公司的产品/你还记得我第一个问题吗/上个问题我问了什么"） | 全部按场景 2/4 模式正确回答 |

## 1. 根因（已逐层读码定案，v1 结论保留）

"关于对话本身的元问题"（history_recall）在管线里没有归宿，四层逐一漏掉：

1. `resolve_context`（`domain/context/resolver.py:92-220`）规则阶梯不认识它 → 落
   `new_question` + `must_retrieve=True`（resolver.py:205-212）。
2. LLM 改写器（`chat_service.py:1002-1050` + `domain/context/rewriter.py:47-63`）只有二分类
   （补主语改写/放行），没有"在问对话本身"这个选项。
3. `decide_route`（`domain/routing/router.py:30-61`）：绑 kb_id + must_retrieve → 必进 doc；
   chat 路由只给 greeting 和无 kb 兜底。
4. doc 路径 grounded prompt 只含知识库证据（history-blind 设计不变量）→ 模型按证据规则诚实
   拒答，还附上了文档引用（截图 4 条引用即 doc 路径的正常 citations）。

次生：唯一带历史的 `_generate_reply`（chat_service.py:101-131）吃 `select_memory_window`
5 轮窗口（window.py:9），"第一个问题"会滑出窗口。前端上送全量历史
（`apps/web/src/stores/chat.ts:166`）。

## 2. GPT 方案与 V2 代码现实的核对（实现前必读，防止照抄错前提）

GPT 方案的架构方向被采纳，但以下假设与 V2 不符，**以本节为准**：

| GPT 的假设 | V2 真实情况（已核实） | 本计划的处理 |
|---|---|---|
| "系统已接入 LoRA Router 负责主路由" | **LoRA 从未接入 V2**。`router_lora` 配置块（local.yaml:243-252）只有配置管道在读（config_autofill.py:29/app_config.py:92），零运行时消费者；主路由是纯规则 `decide_route` | 本批的"Router"= `decide_route`。QueryPlan 的 `router_required`/router 输入契约按 GPT 设计落地，**为未来 LoRA 接入预留同一插口**；LoRA 实际接入是独立后续批次（§7） |
| "存在多级 effective_query 优先链（meta.effective_query/…/focused_query）需要清理" | 那是 **V1** 的问题。V2 只有单一来源 `resolution.standalone_query` | 无需清理；QueryPlan.effective_query 成为新的单一权威来源，映射到 standalone_query 保持兼容 |
| "验证 request.history 是否包含当前消息" | 已核实**不包含**：前端 `toHistory(currentMessages().slice(0, -2))` 把当前用户消息和助手占位都切掉了 | Executor 仍做尾部等值防御排除（双保险，其他调用方可能不切） |
| "检查前端是否复用上次 citations" | 已核实按消息隔离：每条消息的 citations 来自本次流的 CitationsEvent | 无需前端改动 |
| "优先使用稳定 turn_id/turn_seq" | `ChatTurn` 只有 `{role, content}`（schemas/chat.py:11-13），无 ID | 按有序列表实现；**技术债显式记录**：未来服务端 SessionTurnRepository 成为 source of truth 时补 ID |
| "session_fact / MEMORY_WRITE（我叫李明→记住）" | V2 无任何 session fact 机制 | **非目标**。QueryAction 不含 memory_write；此类输入按普通 chat 处理 |
| "execution_mode 需要新字段" | `RouteEvent.flags` 是自由 `dict[str, Any]`（events.py:73），`_route_flags` 已在用（chat_service.py:636-640） | `flags["execution_mode"]="conversation_history"`，SSE 契约零改动 |
| "session_summary 可接入" | 无会话摘要机制（working-memory 压缩是逐轮瞬态的，不是会话摘要） | 非目标，不预留伪接口 |

## 3. 目标架构

```
ChatRequest（knowledge 工作区，run_chat_stream 入口）
  full_history = normalize_history(request.history)     # 全量，含防御性排除当前消息
  recent_memory = select_memory_window(full_history, 5) # 现有，不改
  working = select_working_memory(...)                   # 现有，不改
      │
      ▼
  ConversationQueryAgent.plan(query, full_history, recent_memory)   [新 domain/context/agent.py]
      1. 规则快路径（零 LLM）：
         a. 现有 resolver 阶梯命中（verify/correction/retry/greeting/X呢/无主语/风格）
            → 直接映射为 QueryPlan（行为与今天逐字一致）
         b. 新增 history_recall 正则（第一个问题/最开始问/上个问题/刚才问/第N个问题/
            你刚才回答了什么/我都问过什么…）→ QueryPlan(action=memory_read)
         c. 铁律 #5：有效 DB slot → 永不 memory_read、永不改写
      2. LLM 结构化判官（仅规则未决时，一次 glm-4-flash 调用；升级现有 rewriter 提示词）：
         一次输出 relation_type + action + effective_query + history_scope +
         memory_target + confidence + reason_tags（JSON，严格校验，失败按 §9 降级）
      3. 返回 QueryPlan
      │
      ├─ action=memory_read → ConversationHistoryExecutor.execute(plan, full_history, query)
      │     [新 domain/context/history_executor.py]  确定性 Python 定位，零 LLM 零检索
      │     → SSE: context(follow_up) → route(chat, flags.execution_mode=
      │       conversation_history, reason=CHAT_HISTORY_RECALL) → retrieval(p1_stub 零值)
      │       → answer_delta* → citations([]) → done
      ├─ action=clarify → 现有 clarify 分支（route=clarify，文案沿用）
      └─ 其余（pass_through / rewrite）
            → router_query = plan.effective_query or plan.raw_query（单一权威输入）
            → extract_slots → classify_query → decide_route（现有，不改）
            → doc / db / hybrid / chat 各执行链（现有，不改）
```

组件性质：**受约束的 Query Planning 组件**（业主与 GPT 共识）——不是自由 ReAct Agent，无工具
循环，只产出结构化 QueryPlan；不直接执行 RAG/DB/生成。不引入任何 Agent 框架。

## 4. QueryPlan 契约（适配仓库类型风格，语义与 GPT 版一致）

```python
# apps/api/app/domain/context/query_plan.py（新文件）
from typing import Literal
from pydantic import BaseModel, Field

QueryAction = Literal["pass_through", "rewrite", "memory_read", "clarify"]
RelationType = Literal[
    "standalone", "recent_context_followup", "history_recall",
    "distant_context_followup", "ambiguous",
]

class MemoryTarget(BaseModel):
    role: Literal["user", "assistant", "either"]
    selector: Literal["previous", "first", "ordinal", "latest_matching"]
    ordinal: int | None = None          # selector="ordinal" 时必填（1-based）
    semantic_hint: str | None = None    # selector="latest_matching" 时的关键词

class QueryPlan(BaseModel):
    raw_query: str
    action: QueryAction
    relation_type: RelationType
    effective_query: str | None = None  # rewrite 时必填；单一权威 router 输入
    history_scope: Literal["none", "recent", "full"]
    router_required: bool = True        # memory_read/clarify 时 False
    execution_mode: Literal["normal", "conversation_history", "clarification"] = "normal"
    memory_target: MemoryTarget | None = None
    confidence: float = Field(ge=0.0, le=1.0, default=1.0)  # 规则命中恒为 1.0
    rule_hit: str | None = None         # 命中的规则名；None = 走了 LLM
    reason_tags: list[str] = Field(default_factory=list)
```

与 GPT 版差异（有意为之）：去掉 `MEMORY_WRITE`/`SESSION_FACT`（V2 无机制，见 §2）；去掉
`route_override` 独立字段（clarify 用 action 表达，chat 用 execution_mode 表达，避免两个字段
打架）；`selected_turn_ids` 改为 span 观测属性（ChatTurn 无 ID，记录索引）。

## 5. 决策规则（高确定性规则优先 → LLM 一次判完）

| relation_type | 例子 | 处理 |
|---|---|---|
| standalone | "公司的退货政策是什么" | scope=none，pass_through，effective=raw，进 Router |
| recent_context_followup | "它有哪些型号""继续说风险" | scope=recent，rewrite（现有 resolver 规则或 LLM），进 Router |
| history_recall | "我第一个问题是什么""你刚才回答了什么" | scope=full，memory_read，**不进 Router、不检索、citations 空** |
| distant_context_followup | "我最开始问的那个产品有哪些型号" | scope=full，先确定性定位相关历史轮（词元重叠启发，上限 6 轮，失败退 recent），只把选中轮+当前 query 交给改写 LLM，rewrite 后进 Router |
| ambiguous | "它呢？"且多候选无法消解 | clarify；**不盲改写、不默认 doc** |

规则快路径必须覆盖 history_recall 的高频形态（正则），使该类问题通常零 LLM；LLM 判官只处理
规则未决的残余（沿用现有 `_rewrite_with_context` 的触发条件与 5 个 guard，提示词升级为一次输出
完整 QueryPlan 字段的 JSON）。**禁止两次 LLM 调用**（判断一次+改写一次）。

## 6. ConversationHistoryExecutor（确定性，零 LLM 零检索）

```python
# apps/api/app/domain/context/history_executor.py（新文件）
class ConversationHistoryExecutor:
    def execute(self, *, plan: QueryPlan, full_history: list[ChatTurn],
                current_query: str) -> str: ...
```

- 支持 selector：`first` / `previous` / `ordinal`(第 N 个) / `latest_matching`(关键词命中的
  最近一条) × role（user/assistant/either）。
- **必须排除当前消息**：虽然前端已不上送当前消息（§2），仍做尾部等值防御排除。
- 回答返回**原文引用**，不经 LLM 总结改写：用户轮 → `你当时问的是："…"`；助手轮 →
  `我当时回答的是："…"`。助手长答案截断至 800 字符并标注 `（仅展示前 800 字）`。
- 定位失败 → 固定话术 `当前会话中没有找到对应的历史消息。`；plan 缺 memory_target →
  `当前请求缺少明确的历史定位目标。`。
- 基于有序列表定位（ChatTurn 无 ID，技术债见 §2 表）。
- "我最开始问的是哪家公司的产品"这类**问首问内容**的问题：v1 按 history_recall 引用原文回答
  （原文即含公司名）；若业主验收觉得不够，后续再允许 memory_read 结果附一段小模型润色（本批不做）。

## 7. Router 接入方式（本批 + 未来 LoRA）

- 本批 Router = `decide_route`（纯规则，不改内部）。统一输入已经成立并继续保持：
  `router_query = plan.effective_query or plan.raw_query` → extract_slots → classify_query →
  decide_route，全链路只有这一个权威 query。
- `plan.router_required=False`（memory_read/clarify）时完全绕过 slots/classify/decide_route。
- **LoRA 接入（独立后续批次，本批不做）**：QueryPlan 的 router_required/effective_query 就是
  为它预留的插口——未来 LoRA 作为 decide_route 前的意图 provider，输入即 router_query，
  输出经 Guard 映射到现有五路由；先 shadow 对比（router_lora_shadow 配置语义现成）。接入时
  必须补：模型加载点、超时、Guard（**未知 intent 不得兜底成 doc**，无法确定且依赖上下文 →
  clarify）。本批在计划里写明此边界，防止 Codex 顺手实现半个 LoRA 接入。

  **LoRA 批次准入条件（业主提供，2026-07-14 确认排在本工单三阶段之后）**：
  1. 模型工件：LoRA 权重路径、基座模型名与版本、推理方式（transformers+peft 本地加载 /
     独立推理服务 HTTP）、CPU/GPU 要求——现有配置只指向 V1 时代的
     `E:\TraeWorkStation\saved_model\intent_svm_model.pkl`（SVM，非 LoRA），LoRA 工件位置待业主给出。
  2. 训练标签集：LoRA 输出的意图标签清单及其到现有五路由（doc/db/chat/hybrid/clarify）的映射表
     ——标签对不上就无法写 Guard。
  3. 延迟预算确认：现有 `router_lora_timeout_seconds: 1.5` 是否仍适用；超时回退规则路由。
  4. 接入节奏冻结为两步：**先 shadow**（只记录 LoRA 结论 vs decide_route 结论的对比 span，
     不影响任何请求），跑出一致率/分歧样本报告交业主审阅；**业主看数据后再决定**是否放开
     override（现有配置语义：override_chat/doc 可放、override_db/hybrid 永远不放——DB slot
     铁律高于一切模型判断）。不允许跳过 shadow 直接上主链路。

## 8. SSE 与 citations 落地（冻结契约内表达）

- `RouteEvent.route` 用既有 `"chat"`；`reason` 增 `CHAT_HISTORY_RECALL`（自由字符串）；
  `flags["execution_mode"]="conversation_history"`、`flags["retrieval_skipped"]=True`
  （flags 是自由 dict，契约零改动）。
- `ContextEvent.dialogue_act` 是冻结 Literal（五值），history_recall 映射为
  `"follow_up"` + `inherits_previous_turn=True`（语义最贴近：引用历史轮）。
- 事件序列与现有 chat 路由逐位一致：`start → context → route → retrieval(p1_stub 零值) →
  answer_delta* → citations([]) → done`。
- citations 不变量：`execution_mode=conversation_history → citations=[] 恒成立`（测试钉住）。
  doc/hybrid/db 各路 citations 生成位置不动。

## 9. 降级矩阵（禁止"失败 → 默认 doc"，但有护栏防止过度 clarify）

| 情形 | 处理 |
|---|---|
| LLM 判官超时/坏 JSON/枚举非法/confidence<0.6 | 回退规则结论：resolver 已给出的结论照用；resolver 判 new_question 且**无指代省略特征**的完整问题 → pass_through 照常走 doc（**今天的行为**，不许 clarify） |
| 检测到指代/省略特征（代词、无主语、"那个/它/继续"）但消解失败或多候选 | clarify |
| history_recall 规则命中但定位失败 | Executor 固定话术（仍走 conversation_history 模式，不落检索） |
| 带有效 DB slot | 永不 memory_read/rewrite/clarify——铁律 #5，slot 直通 db 路由 |

护栏说明：/qa 是绑定知识库的问答页，"完整的新问题走 doc"是正确默认，**本批绝不把普通新问题
改成 clarify**；"不得默认 doc"仅约束（a）判官对**上下文依赖型**输入的失败处理、（b）history_recall
的归宿。这一条写测试钉住（完整新问题在判官故障注入下仍走 doc）。

## 10. 可观测性（复用现有通道，不加 QueryLog 列）

- `chat.context` span attributes 新增：`turn_kind`(=relation_type)、`query_action`、
  `history_scope`、`rule_hit`、`llm_called`、`llm_confidence`、`history_turn_count`、
  `recent_memory_turn_count`、`selected_turn_indices`、`reason_tags`（span attributes 是自由
  dict，契约安全）。
- `chat.route` span / RouteEvent.flags：`execution_mode`、`retrieval_skipped`、
  `router_required`。
- QueryLog 复用现有字段（route/reason_codes/standalone_query=router_query/semantic_query_type/
  refused），**不新增持久化列**（schema_version 不动）。
- 通过日志必须能回答 GPT §12 列的问题（为何判为回溯/是否调了 LLM/用了哪个 scope/Router 收到
  什么/为何绕过/citations 为何空）——映射到上述属性即可，不重复建字段。

## 11. 冻结契约（全部不得破坏）

- `schemas/events.py` 全部事件结构；`RouteEvent.route` 与 `ContextEvent.dialogue_act` 的
  Literal 值集。
- `resolve_context` 现有全部分支行为与既有测试断言（一个不许改）；`window.py`、
  `working_memory.py` 只调用不改内部；recent_memory 仍是 5 轮窗口且继续服务普通 chat 回答与
  近距改写。
- `_rewrite_with_context` 现有 5 个 guard 语义保留（迁入 agent 后逐条对应）。
- 检索链路 history-blind；答案预算链路（domain/retrieval//generation//tokens//query/）不动。
- `domain/db/`（P9）、Business Workspace 已交付面（analytics/reporting/business_service/
  reports API）不动；实验/评测直调 Router 或 Service 的路径不破坏。
- 前端零改动；`request.history` 上送逻辑不动。

## 12. 允许 / 禁止文件

允许：
- `apps/api/app/domain/context/query_plan.py`、`agent.py`、`history_executor.py`（新）
- `apps/api/app/domain/context/rewriter.py`（提示词与解析升级为 QueryPlan JSON；兼容旧二分类
  输出的解析回退）
- `apps/api/app/application/chat_service.py`（编排段替换为 agent.plan() + 三向分发；
  `_generate_reply` 与各执行链不动）
- `apps/api/config/application.example.yaml`（如需 `context_agent.*` 配置；默认行为等价）
- 测试：新增 `test_query_plan.py`、`test_conversation_agent.py`、`test_history_executor.py`、
  `test_conversation_flow.py`（集成）；允许在既有测试文件**新增**用例，不改既有断言

禁止：
- `schemas/events.py`、`domain/routing/router.py`、`domain/context/window.py`、
  `working_memory.py`、`resolver.py`（resolver 被 agent 调用，不改内部——若确需暴露内部正则，
  用导入而非复制）
- `domain/retrieval/`、`domain/generation/`、`domain/tokens/`、`domain/query/`、`domain/db/`、
  `domain/analytics/`、`domain/reporting/`
- `application/business_service.py`、`report_service.py`、`api/`（chat.py 不需要动：入口仍是
  run_chat_stream）
- 前端全部；两组并发未提交改动（向量去重组 + business.* 组）照旧不碰不 stage

## 13. 测试要求

A. ConversationHistoryExecutor 单测：first/previous/ordinal/latest_matching × user/assistant；
   "上个问题"绝不命中当前消息（含防御排除路径）；历史不足话术；≥20 轮长对话中"第一个问题"
   正确（滑出 5 轮窗口仍可答）；助手长答案 800 字截断标注。
B. ConversationQueryAgent 单测：五类 relation 判定（规则命中 rule_hit 非空、llm_called=False）；
   LLM 兜底路径（注入假 generator）五类 JSON 解析；坏 JSON/超时/低置信度降级矩阵逐格；
   完整新问题在判官故障下仍 pass_through 走 doc（§9 护栏）；DB slot 铁律。
C. 主链路集成：黄金场景 1-6 逐条（SSE 事件序列、flags.execution_mode、citations=0、
   retrieval 零值、router_query==effective_query/raw_query 断言）；recent_memory 仍 5 轮；
   full_history 不被窗口截断。
D. 回归：resolver/rewriter/window/working_memory 既有测试全绿（断言零改动）；
   全量 `pytest` 0 failed/0 error；`ruff check` 全绿；本批文件 `ruff format --check` 全绿
   （仓库级 33 文件预存量漂移不属于本批）。

## 14. 实施顺序（单批内分三阶段，阶段间自测）

1. **阶段一（确定性 history_recall 先行）**：QueryPlan 模型 + history_recall 正则 +
   ConversationHistoryExecutor + chat_service 短路分支 + citations/SSE 落地 + A/C 对应测试。
   ——这一步独立可交付，黄金场景 2/4/6 直接修复。
2. **阶段二（agent 收口）**：ConversationQueryAgent 封装（resolver 映射 + LLM 判官升级 +
   distant_followup + ambiguous/clarify + 降级矩阵）+ B 测试。
3. **阶段三（验证性统一）**：确认 router_query 单一来源断言、观测属性齐全、全量回归。
   **不删任何旧代码**（清理留待新链路稳定后的独立小批次）。

## 15. Codex 执行提示词

> 业主把下方代码块整段复制给 Codex 即可开工。前置条件：Batch 6 已由 Claude 复核并提交。

```text
# Codex 任务书：ConversationQueryAgent + ConversationHistoryExecutor — 连续问答收口

你是 enterprise-rag-v2 仓库的实施工程师。本次只做本工单，做完即停，等 Claude 复核。

## 第一步（必做，动手前）
1. 通读 docs/decisions/conversation_agent_plan.md——唯一实施依据。特别注意 §2（GPT 方案与
   V2 代码现实的核对表——LoRA 未接入、无多级 query 链、history 不含当前消息、flags 是自由
   dict），不要按 GPT 原文的假设实现。
2. 复读 domain/context/{resolver,rewriter,window,working_memory}.py、
   chat_service.py:133-330 与 :1002-1050、schemas/events.py、domain/routing/router.py。
3. 运行 git status，把输出原样记进阶段报告开头；无关的未提交改动（向量去重组 + business.* 组）
   不得覆盖、不得回退、不得 stage。

## 硬性纪律（违反任一条 = 本批直接判失败）
- 只改工单 §12 允许清单内的文件；禁止清单绝对不碰。
- 禁止 git add / git commit / git push。
- 后端测试一律用 apps/api/.venv/Scripts/python.exe -m pytest。
- 冻结：events.py 全部、RouteEvent.route 与 ContextEvent.dialogue_act 的 Literal 值集、
  resolver/window/working_memory 内部、decide_route 内部、既有测试断言。
- history_recall：规则正则先行；读全量 request.history（不是 5 轮窗口）；Executor 纯 Python
  定位（零 LLM 零检索）；返回原文引用不总结；排除当前消息；citations 恒空 +
  flags.execution_mode=conversation_history + reason=CHAT_HISTORY_RECALL；事件序列与现有
  chat 路由逐位一致（context 用 follow_up + inherits_previous_turn=true）。
- LLM 判官：复用现有那一次 glm-4-flash 调用升级为 QueryPlan JSON（一次输出全部字段），
  禁止两次调用；严格校验（枚举/confidence/effective_query 非空/memory_target 组合），
  失败按 §9 降级矩阵——完整新问题在判官故障下必须照旧走 doc（不许 clarify 化），
  上下文依赖型消解失败才 clarify，绝不"失败默认 doc 化元问题"。
- 铁律 #5：带有效 DB slot 的输入永不 memory_read/rewrite/clarify。
- router_query 单一来源：plan.effective_query or plan.raw_query；本批 Router=decide_route，
  不实现任何 LoRA 加载/调用（那是独立后续批次）。
- 观测走 span attributes 与 RouteEvent.flags，不新增 QueryLog 持久化列。
- 按 §14 三阶段顺序实施，阶段一完成先跑对应测试再进阶段二。
- 卡壳规则：3 次未过 → 写 docs/reports/BLOCKERS.md → 停下等 Claude。

## Gate（全绿才算完成，自检结果逐项写进报告）
- cd apps/api && .venv/Scripts/python -m pytest 全绿（0 failed / 0 error）
- ruff check . 零告警；本批文件 ruff format --check 全绿
- git diff --check 无空白错误
- §13 A/B/C/D 全部通过；§0 黄金场景 1-6 逐条留证
- 手工验证：起真实服务，多轮会话实测截图三连败 + "在建产能有多少"继承 + 一次订单号查询 +
  一个完整新问题（确认仍走 doc），截 trace/响应留证

## 交付物
1. 代码 + 测试（工单 §12/§13）。
2. docs/reports/conversation_agent_report.md：审计确认的真实调用链、最终架构、新增组件、
   修改文件及职责、黄金场景前后对比、测试命令与具体数字（通过/失败/跳过数与关键测试名）、
   兼容性验证、未解决风险与技术债（至少含：ChatTurn 无稳定 ID、LoRA 接入待独立批次、
   服务端历史 source-of-truth 待迁移）。
3. 停止，等待 Claude 复核。
```
