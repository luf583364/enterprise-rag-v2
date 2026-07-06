# 计划 B：对话记忆窗口——5 轮有效对话（Claude 定契约，Codex 实现，Claude 复核）

> 2026-07-06。业主已拍板：后端统一窗口化（不是前端过滤），复用现成寒暄正则与长度阈值，
> 不另起分类器。本文冻结契约与边界；Codex 按任务清单实现；Claude 按"审核点"复核后提交。
> 独立计划，与《file_dedup_replace_plan.md》无依赖，可并行。

## 1. 现状（已核实，2026-07-06）

- [resolver.py:19](../../apps/api/app/domain/context/resolver.py) `_GREETING_RE = ^(你好|您好|hello|hi)$`
  只给**当前这一句**打 `dialogue_act` 标签（greeting ⇒ new_question 且不检索），从不清洗历史。
  :21 `_MIN_COMPLETE_QUESTION_LEN = 6` 已定义。
- 历史截断全仓只有一处：[chat_service.py:103](../../apps/api/app/application/chat_service.py)
  `_plain_chat_prompt` 里 `history[-8:]`——只对 chat 兜底路由生效，取最后 8 条**原始消息**
  （不是轮），不过滤寒暄。doc/db/hybrid 路由的 resolve_context 吃的是全量 history。
- 历史入口单点：[chat_service.py:144](../../apps/api/app/application/chat_service.py)
  `resolution = resolve_context(request.message, request.history)`；chat.context span 记
  `history_turns=len(request.history)`。
- 前端两个 store 均全量上送、无上限：chat.ts:157 / dialogue.ts:108
  `history: toHistory(currentMessages().slice(0, -2))`（会话越长请求越大，token 成本无上限增长）。
- `ChatTurn = {role: str, content: str}`（schemas/chat.py:10）。
- [context/models.py:2-4](../../apps/api/app/domain/context/models.py) 的设计哲学本就区分
  "模型需要看到的"与"暴露给客户端的"——窗口化属于前者，放后端与之一致。

## 2. 目标 / 非目标

**目标**：所有路由统一"最近 5 轮**有效**对话"的记忆窗口；寒暄轮不占窗口名额；一个截断点。
**非目标**：前端任何改动（展示的完整聊天记录不受影响；chat.ts/dialogue.ts 另一会话在改，禁碰）；
语义压缩/摘要式记忆；持久化会话记忆（P1 sessions 归 sessions）；改变 resolver 对"当前这一句"的
任何既有判定语义（寒暄词表扩充除外，见 §3-M1 风险条）。

## 3. 任务分解（单 PR，≈250 行含测试）

### M1 扩充寒暄谓词（单一来源，铁律 #2）
- 就地扩展 resolver.py 的 `_GREETING_RE`：补 `哈喽|嗨|hey|在吗|在不在|你好呀|您好呀|hello there`
  这类纯寒暄（保持 `^…$` 全匹配锚定 + IGNORECASE；**禁止**在 window 模块另写一份变体正则——
  deciding regex 只能有这一个常量）。
- **风险条**：该正则同时驱动 resolver 的 greeting 分支（不检索直答）。扩词后 "在吗" 这类输入将
  从走闲聊路由变为 greeting 直答——这是**预期收敛**，但必须在 resolver 测试里显式加 case 钉住，
  并跑冻结行为集确认无回归（见 §4-G4）。

### M2 纯函数 `select_memory_window`
- 新文件 `apps/api/app/domain/context/window.py`（与 resolver 同级；纯函数，无 IO——coding rules）：
  ```python
  def select_memory_window(history: list[ChatTurn], *, max_rounds: int = 5) -> list[ChatTurn]
  ```
- 语义（从后往前扫，配对成轮）：
  1. 一轮 = 一条 user 消息 + 其后紧跟的连续 assistant 消息（0..n 条，合并归属该轮）。
  2. 开头的孤儿 assistant 消息（欢迎语等，前面没有 user）不属于任何轮，直接丢弃。
  3. 跳过轮：user 内容 strip 后 `_GREETING_RE` 命中 **且** `len < _MIN_COMPLETE_QUESTION_LEN`
     （两常量均 `from app.domain.context.resolver import`，同包内引用，不复制值）。
  4. 凑满 `max_rounds` 个有效轮即停；按原时间顺序返回（轮内消息原序）。
  5. 空 history / 全寒暄 ⇒ 返回 []；函数不修改入参（返回新 list）。

### M3 接线（唯一截断点）
- `run_chat_stream()` 入口（chat_service.py:144 前）：
  `history = select_memory_window(request.history)`；此后 `resolve_context(request.message, history)`
  与 chat 路由 `_generate_reply(..., history=history)` 一律用窗口化结果，**全函数不再直接读
  `request.history`**（除下一条的 span 记账）。
- chat.context span attributes 增加 `history_turns_raw=len(request.history)`，原
  `history_turns` 改记窗口化后长度（加可选字段不 bump schema——P6 演进规则）。
- **删除** `_plain_chat_prompt` 的 `history[-8:]` 切片（改为直接遍历传入 history）——两处叠加
  截断是被明令禁止的状态。

## 4. 验收门（Codex 写测试，全绿才算完）

- G1 `window.py` 单测：配对（含连续 assistant 合并、孤儿 assistant 丢弃、结尾孤儿 user 自成轮）、
  寒暄轮跳过（"你好"/"在吗" 轮不占名额）、≥阈值长度即使命中正则也保留（防御条款）、max_rounds
  截断、原序返回、空/全寒暄 ⇒ []、入参不被改动。
- G2 resolver 回归：既有 test_context_resolver 全绿 + 新增扩词 case（"在吗" ⇒ greeting 分支）。
- G3 集成（TestClient + 假 generator 捕获 prompt）：12 轮混入 4 个寒暄轮的 history 走 chat 路由 ⇒
  prompt 恰含最近 5 个有效轮 + 当前问题，寒暄轮与第 6 老轮缺席；doc 路由下 resolve_context 收到的
  history 同样是窗口化结果（monkeypatch 断言）。
- G4 冻结行为集（tests/evaluation/regression_cases_v2.jsonl 驱动的既有 gate）零回归——它们的
  context 都是短历史，窗口化必须对其透明。
- G5 全量 pytest 绿；不触碰 apps/web ⇒ vitest 自然不受影响（仍要跑一遍确认）。

## 5. Codex 边界与审核点

- **可改**：`domain/context/window.py`（新）、resolver.py（仅 `_GREETING_RE` 一行扩词）、
  chat_service.py（入口接线 + 删 [-8:] + span 记账）、对应测试文件。
- **不可改**：schemas/chat.py（ChatTurn 契约不动）、SSE 事件契约（铁律 #10 五文件清单一个都
  不该被触发）、resolver 其余分支、apps/web 全部（chat.ts/dialogue.ts 另一会话在改）、
  sessions API。
- 实现完**不提交**，留工作区给 Claude 复核（P9 交接模式）。
- Claude 审核点：正则是否仍单点（grep 确认无第二份寒暄词表）；run_chat_stream 是否只剩一个
  截断点（grep `[-8:]` 归零、`request.history` 只在入口与 span 出现）；G3 是否真断言了
  doc 路由（不只 chat 路由）；扩词对 resolver 行为的影响是否被 G2/G4 显式覆盖。

## 6. Codex 启动提示词（复制整段直接投喂）

```text
你是 Codex，在仓库 E:\TraeWorkStation\enterprise-rag-v2 内工作。先读 AGENTS.md（治理规则），
再读 docs/decisions/chat_memory_window_plan.md——它是本次唯一规格（2026-07-06 Claude 拟定、
业主已批）。任务：实现规格 §3 的 M1-M3，让 §4 的 G1-G5 全绿。

硬性纪律（违反任何一条 = 交付作废）：
1. 只改四类文件：app/domain/context/window.py（新建）、resolver.py（仅 _GREETING_RE 一行扩词，
   其余分支语义一个字不动）、chat_service.py（入口接线 + 删 [-8:] 切片 + span 记账）、测试文件。
   其余一律不碰——尤其 schemas/chat.py、schemas/events.py（SSE 契约，铁律 #10 五文件清单
   一个都不该被触发）、apps/web 全部（另一会话正在改 chat.ts/dialogue.ts）。
2. 工作区存在另一会话的未提交改动：不要动、不要"顺手修复"、不要 checkout/revert 任何
   不是你写的东西。
3. 全程禁止 git add / commit / push。做完留在工作区，Claude 复核后提交（P9 交接模式）。
4. 测试：cd apps\api 后 .venv\Scripts\python.exe -m pytest app\tests -q。
   conftest.py 已钉死测试 env——严禁通过改根目录 .env 来"修"测试。
5. 自检（Claude 复核会跑同样检查，先自己过）：
   a. 全仓 grep 只存在一份寒暄正则（resolver.py 的 _GREETING_RE），window.py 必须 import 它，
      禁止复制值或另写变体；_MIN_COMPLETE_QUESTION_LEN 同理。
   b. chat_service.py 里 grep "[-8:]" 归零。
   c. run_chat_stream 内 request.history 仅出现两处：入口窗口化、span 的 history_turns_raw。
6. G3 必须同时覆盖两条路由：chat 路由（假 generator 捕获 prompt，断言恰含 5 个有效轮 + 当前
   问题，寒暄轮与第 6 老轮缺席）与 doc 路由（monkeypatch 断言 resolve_context 收到的是
   窗口化历史）。
7. 冻结评测集只读（铁律 #3）：G4 只跑不改；若有回归，修你的实现，不改用例。
8. select_memory_window 是纯函数：无 IO、不修改入参、返回新 list；边界语义严格按 §3-M2 的
   5 条（孤儿 assistant 丢弃、结尾孤儿 user 自成轮并同样受跳过规则约束、全寒暄返回 []）。

交付报告（纯文本）：改动文件清单、G1-G5 逐条证据（测试名+结果行）、三项自检 grep 的原始输出、
未决问题清单（若有）。
```

—— 拟定：Claude（2026-07-06，基于业主当日决策）。状态：待 Codex 实现。
