# Batch 1：地基（Token 估算器 + 语义 Query 分类器 + 配置块 + 观测字段）

> 2026-07-09。主计划见 `answer_budget_master_plan.md`（§0 范围决策、§1 现状、§3 策略矩阵、§6 硬边界）。
> 本批**只铺地基，不改任何检索/生成/路由行为**——同一请求的答案文本必须与改动前逐字一致，
> 仅新增一个日志字段 `semantic_query_type`。Codex 实现后**不提交**，Claude 复核后提交。

## 1. 目标 / 非目标

**目标**：交付后续所有批次依赖的三块地基——(a) 纯函数 Token 估算器；(b) 确定性语义 Query 分类器；
(c) 5 个新配置块 + `AppConfig` 直读字段；(d) `QueryLogRecord` 新增观测字段（schema_version 1→2），
并把分类结果写进 `semantic_query_type`。

**非目标**：不改 `retrieval_service` / `planner` / `generator` / `answer_service` 的任何行为；不动
SSE/events 契约、citation 契约、resolver 分支、路由、sessions、前端；不引入分词器依赖；本批不消费
`context/generation/working_memory/query_policy/answer_strategy` 里除分类外的任何数值（那是后续批次的事，
但配置块本批就要落好且能被 `AppConfig` 读到）。

## 2. 任务分解（单批，≈400 行含测试）

### M1 Token 估算器（纯函数，无 IO）
- 新包 `apps/api/app/domain/tokens/`（含 `__init__.py`）+ 新文件 `estimator.py`：
  ```python
  def estimate_tokens(text: str) -> int
  def estimate_messages_tokens(parts: list[str]) -> int   # sum + 每段固定开销
  ```
- 启发式（命名常量，便于校准，禁止裸 `len(text)`）：
  - CJK（含中日韩统一表意 `㐀-鿿豈-﫿` + 全角标点 `　-〿＀-￯`）
    按 `_CJK_TOKENS_PER_CHAR`（默认 0.75）计。
  - 其余（ASCII/数字/半角标点）按 `_OTHER_TOKENS_PER_CHAR`（默认 0.25，≈4 字符/token）计。
  - 结果 `max(1, ceil(...))`；空串返回 0。
- **文件头 docstring 必须写明**：这是估算、默认误差约 ±25%、偏保守（略高估中文以防上下文溢出），
  真实值由 Batch 3 从 GLM `usage` 校准；两个比例是可调常量。
- 纯函数：无 IO、无全局状态、不抛异常（非法输入按空串处理）。

### M2 语义 Query 分类器（确定性，无 LLM，铁律：规则优先）
- 新包 `apps/api/app/domain/query/`（含 `__init__.py`）+ 新文件 `classifier.py`：
  ```python
  SemanticQueryType = Literal["single_fact","parameter","source","method","introduction",
      "comparison","list","table_aggregation","summary","reason_risk","unknown"]
  class QueryClass(BaseModel):
      query_type: SemanticQueryType
      signals: list[str]              # 命中的信号词（便于观测/调试）
      is_compound: bool
      is_table_aggregation: bool
      is_multi_entity: bool
      entity_count: int
  def classify_query(query: str, *, slots: Any | None = None) -> QueryClass
  ```
- **复用既有判定，禁止另写重复正则**：
  - `is_table_aggregation` / table_aggregation 判定**复用**
    `app.application.chat_service._wants_model_grade_enumeration`（型号/牌号/规格 + 枚举意图）。
    若为避免 application→domain 反向依赖需要迁移该函数，则把它下沉到本文件并让 chat_service
    从此处 import（单一来源，不复制两份）——这是本批唯一允许的既有函数搬迁，且语义一字不改，
    chat_service 现有行为必须不变（用现有 test_chat_service 钉住）。
  - `is_compound` **复用** `app.domain.context.decomposer.looks_multi_question`。
- 判定优先级（首个命中即定，signals 记录命中词）：
  1. table_aggregation：`is_table_aggregation` 为真。
  2. comparison：命中 `比较|对比|相比|谁更|谁的.*更|哪个更|A和B|与.*相比|区别|差异` 且 `is_multi_entity`。
  3. list：命中 `全部|所有|分别|各自|哪些|列出|完整|都有哪些`（且非 table_aggregation）。
  4. summary：命中 `总结|概括|综述|汇总|整体情况|概览`。
  5. source：命中 `来源|出处|依据|引用|参考|哪里来|哪来的`。
  6. method：命中 `怎么|如何|怎样|方法|步骤|流程|操作`。
  7. reason_risk：命中 `为什么|为何|原因|风险|隐患|问题在哪`。
  8. introduction：命中 `介绍|简介|概况|概述|是什么公司|什么公司|主营|背景|简单说说`。
  9. parameter：命中 `参数|拉伸强度|弹性模量|模量|密度|线密度|伸度|规格值|性能指标`。
  10. single_fact：短问、含具体对象但不属上述（默认具体查询）。
  11. unknown：兜底。
- `is_multi_entity` / `entity_count`：best-effort——统计连接词 `和|与|、|vs|对比` 分隔的专有名词式
  片段 + 复用 planner 的公司识别信号；判不准时 `is_multi_entity=False`（comparison 靠关键词+连接词，
  不强依赖精确实体计数）。
- `slots` 参数：本批不使用（保留形参，供后续把 DbQueryType 纳入判定）。

### M3 配置块（两 yaml 同步 + AppConfig 直读字段）
- `apps/api/app/core/app_config.py` 的 `AppConfig` 增 5 个直读字段（与既有 `intent/retrieval` 同款
  `dict[str, Any] = Field(default_factory=dict)`）：`context`、`generation`、`working_memory`、
  `query_policy`、`answer_strategy`。
- `apps/api/config/application.example.yaml` 与 `application.local.yaml` **都**加主计划 §4 的 5 个块
  （`query_policy` 写全 11 类，按 §3 矩阵取值；`context_top_n` 用整数，adaptive 类取矩阵下界如 list=30 的
  占位值，真正 adaptive 在 Batch 2 实现）。两文件保持键一致。
- **本批不读这些数值**（除分类）——但要有一个 smoke 测试证明 `get_app_config().context` 等能取到值
  （防"孤儿配置"复现，见主计划 §1 反面教材）。

### M4 观测字段（一次性加齐，defaulted，只 bump 一次 schema）
- `apps/api/app/domain/observability/models.py` 的 `QueryLogRecord` 增以下**全部**新字段，均给默认值
  （数值默认 0、字符串默认 ""、枚举默认 ""），并 `schema_version` 默认值 1→**2**：
  `semantic_query_type, working_memory_total_turns, working_memory_selected_turns,
  working_memory_selection_mode, working_memory_tokens, candidate_k, retrieved_count, rerank_top_n,
  rerank_input_count, rerank_output_count, context_default_top_n, context_selected_count,
  context_dropped_count, context_tokens, context_selection_mode, max_output_tokens, prompt_tokens,
  completion_tokens, reasoning_tokens, finish_reason, answer_strategy`。
  （**既有 `query_type`（DB 那套）不动**，避免契约漂移。新字段都是聚合数字/枚举，core-class 安全，
  不进 P7-3 脱敏名单。）
- 本批**只填 `semantic_query_type`**，其余字段留默认，由各自批次填。

### M5 接线（唯一改动点，行为零变化）
- `run_chat_stream`（chat_service.py：`extract_slots` 之后、`decide_route` 附近）：
  `query_class = classify_query(resolution.standalone_query, slots=slots)`；
  `query_log.semantic_query_type = query_class.query_type`。
- `_QueryLogState` 增 `semantic_query_type: str = ""`，`to_record` 透传。
- 可选：`chat.route` span 增属性 `semantic_query_type`（加可选属性不 bump span schema）。
- **除此之外 run_chat_stream 一个字节不改**：路由判定、检索、生成、SSE 事件序列全不变。

## 3. 验收门（Codex 写测试，全绿才算完）

- **G1 估算器单测**（`test_token_estimator.py`）：纯中文、纯 ASCII、中英混合、空串(=0)、纯空白、
  单调性（更长文本 token 不减）、`estimate_messages_tokens` = 各段和 + 开销；断言两个比例常量存在且
  docstring 含"误差/estimate/校准"字样。
- **G2 分类器单测**（`test_query_classifier.py`）：11 类各 ≥2 代表问句，**必须**含主计划里的实例——
  `永成新材生产哪些型号的碳纤维产品，分别有哪些牌号`→table_aggregation 且 is_table_aggregation；
  `日本东丽和东邦谁的产能更高`→comparison 且 is_multi_entity；`介绍一下东华能源`→introduction；
  `YC8S 拉伸强度是多少`→parameter 或 single_fact；`列出全部订单`→list；`总结一下这份报告`→summary；
  `这个数据来源是哪里`→source；`怎么申请新增供应商`→method；`为什么会截断`→reason_risk。
  另断言 `is_table_aggregation` 与 `_wants_model_grade_enumeration` 对同一批问句结论一致（复用证明），
  `is_compound` 与 `looks_multi_question` 一致。
- **G3 配置 smoke**（`test_app_config.py` 扩充或新测）：`get_app_config()` 能取到 `context.max_context_tokens`
  / `generation.hard_max_tokens` / `working_memory.max_effective_turns` / `query_policy.single_fact`
  / `answer_strategy.map_reduce_enabled`；example 与 local 两文件都 parse 且键集一致（可对 `query_policy`
  的 11 个 key 做集合断言）。
- **G4 观测**：`QueryLogRecord` 能构造并 `model_dump(mode="json")` 出全部新字段；`schema_version==2`；
  既有 `test_observability` / `test_gate_p2` 全绿；一条 TestClient 请求（假 generator）落库记录里
  `semantic_query_type` 非空且与分类器对该问一致。
- **G5 零回归**：`cd apps\api` 后 `.venv\Scripts\python.exe -m pytest app\tests -q` 全绿；
  `ruff check` 干净；**行为不变证明**——同一条 doc 问句与一条 db 问句，改动前后 `AnswerDeltaEvent`
  拼出的答案文本、RouteEvent.route、CitationsEvent 逐项一致（用假 generator 固定输出即可断言）。

## 4. Codex 边界与 Claude 审核点

- **可改/新建**：`domain/tokens/{__init__,estimator}.py`（新）、`domain/query/{__init__,classifier}.py`（新）、
  `chat_service.py`（仅 M5 接线 + 若 M2 需要则把 `_wants_model_grade_enumeration` 下沉并回引，语义不变）、
  `domain/observability/models.py`（仅加 defaulted 字段 + schema_version）、`core/app_config.py`（仅加 5 个
  dict 字段）、两个 yaml、上述测试文件。
- **不可改**：`retrieval_service.py` / `planner.py` / `generator.py` / `answer_service.py`（本批不碰检索生成）、
  `schemas/events.py` 与 SSE 契约（铁律 #10）、`api/citations.py`、resolver 各分支、routing、sessions、
  `apps/web` 全部。**禁止** git add/commit/push——留工作区给 Claude 复核。
- **Claude 审核点**：
  1. grep 确认无第二份枚举/寒暄/表格正则——`_wants_model_grade_enumeration` 全仓仍单一来源，若下沉则
     chat_service 从新址 import，行为由既有 test_chat_service 钉住。
  2. `estimate_tokens` 无裸 `len` 当 token；两个比例是命名常量；docstring 有误差说明。
  3. run_chat_stream 除 M5 三行外无其它 diff（检索/生成/SSE 段零改动）——逐段 diff 核对。
  4. `QueryLogRecord` 新字段全部 defaulted 且 core-class（无文本字段进脱敏名单）；schema_version==2。
  5. G5 行为不变证明是真的对比了答案文本/route/citations，而非只跑通。
  6. Claude 额外做**实弹校准**（不入门禁但必做）：拿配置的 GLM 对 3~4 条样例问句取真实
     `usage.prompt_tokens`，与 `estimate_tokens` 比对，记录实际比例，供 Batch 2/3 调常量。

## 5. Codex 启动提示词（复制整段直接投喂）

```text
你是 Codex，在仓库 E:\TraeWorkStation\enterprise-rag-v2 内工作。先读 AGENTS.md（治理规则），
再读 docs/decisions/answer_budget_master_plan.md（架构与硬边界）与
docs/decisions/answer_budget_batch1_foundations.md（本次唯一规格，2026-07-09 Claude 拟定、业主已批）。
任务：实现 batch1 规格 §2 的 M1-M5，让 §3 的 G1-G5 全绿。

硬性纪律（违反任何一条 = 交付作废）：
1. 本批只铺地基，绝不改检索/生成/路由/SSE 行为。同一请求的答案文本、RouteEvent.route、
   CitationsEvent 改动前后必须逐字一致；唯一新增的可观测差异是日志字段 semantic_query_type。
2. 只改/建规格 §4「可改/新建」清单里的文件。禁碰 retrieval_service.py、planner.py、generator.py、
   answer_service.py、schemas/events.py（SSE 契约，铁律 #10 五文件一个都不该被触发）、citations.py、
   resolver 分支、routing、sessions、apps/web 全部。
3. 分类器/估算器一律确定性，禁止任何 LLM 调用。is_table_aggregation 复用
   _wants_model_grade_enumeration（单一来源，若需下沉则 chat_service 回引，语义不改）；
   is_compound 复用 looks_multi_question。禁止另写重复正则词表。
4. estimate_tokens 是纯函数：无 IO、不抛异常、禁止裸 len(text) 当 token；两个比例用命名常量，
   docstring 写明误差约 ±25% 且偏保守、由后续 GLM usage 校准。
5. QueryLogRecord 一次性加齐规格 §M4 全部新字段（都给默认值）、schema_version 改 2；本批只填
   semantic_query_type，其余留默认。既有 DB 那套 query_type 一字不动。
6. 工作区有另一会话未提交改动：不要动、不要"顺手修复"、不要 checkout/revert 任何不是你写的东西。
7. 全程禁止 git add/commit/push，做完留工作区，Claude 复核后提交（P9 交接模式）。
8. 测试：cd apps\api 后 .venv\Scripts\python.exe -m pytest app\tests -q。conftest 已钉死测试 env——
   严禁改根目录 .env 来"修"测试。冻结评测集只读（铁律 #3），有回归改你的实现不改用例。

自检（Claude 复核会跑同样检查，先自己过）：
 a. grep 全仓：_wants_model_grade_enumeration 仍单一来源；无第二份枚举/表格正则。
 b. run_chat_stream 除 M5 三行（classify_query 调用、query_log.semantic_query_type 赋值、可选 span 属性）
    外零 diff。
 c. QueryLogRecord 新字段全部有默认值、无文本字段；schema_version==2。
 d. example 与 local 两 yaml 的 query_policy 键集一致（11 类齐全）。

交付报告（纯文本）：改动/新建文件清单、G1-G5 逐条证据（测试名+结果行）、上面 4 项自检 grep/diff 的
原始输出、以及"行为不变证明"（同一 doc/db 问句改前改后答案文本一致的断言证据）、未决问题清单（若有）。
```

—— 拟定：Claude（2026-07-09，基于业主已批架构）。状态：待 Codex 实现。
