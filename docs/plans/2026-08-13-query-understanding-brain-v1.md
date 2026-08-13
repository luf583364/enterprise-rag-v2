# Query Understanding Brain V1 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 在 2026-08-13 完成查询理解第一阶段纵向切片，让 GLM-5.1 在 Query Routing 层稳定识别六类目标并触发七种受控处置，同时保持现有五层主链、授权边界和回滚路径不变。

**Architecture:** 复用当前 `ContextPacket -> SemanticUnderstanding -> GoalRoutingService -> RoutePlanService`，增强现有 `UnderstandingCandidate`，不引入 LangGraph 或第二条编排链。模型只产出不可信语义候选；Goal 注册、确定性槽位解析、能力适配、授权求交和最终处置仍由代码完成。

**Tech Stack:** Python 3.11+、FastAPI、Pydantic v2、现有 GLM Generator、pytest、YAML / `.env` 特性开关。

---

## 明天的完成定义

当天结束时必须得到一个可回滚的 Query Routing 纵向切片：

- 六类单目标可识别；
- 支持复合 Goal；
- 超范围问题可区分“可映射、无能力、歧义、禁止/越权”；
- 普通知识和闲聊直接回答且业务工具调用为零；
- GLM-5.1 异常不会把错误候选送入执行；
- 现有 RoutePlan / SSE / Execution 合同不变；
- 开关关闭后恢复原行为。

> 2026-08-13 进度：Task 1 的业务边界已冻结，见
> `docs/decisions/2026-08-13-query-understanding-brain-v1-scope.md`。运行时代码尚未开始改动。
>
> Task 2 已完成：新增统一意图分类与子类型映射，扩展不可执行的
> `UnderstandingCandidate`，保留旧候选的 flag-off 兼容；尚未接入 GLM 或运行时处置。
>
> Task 3 已完成：理解 Prompt 已使用统一 taxonomy，明确复合 Goal、因果/报告边界和
> 禁止字段；解析器只接受一个有界的完整 JSON 对象。尚未增加 GLM-5.1 专用实例配置。
>
> Task 4 已完成：已建立独立 GLM-5.1 查询理解实例，固定 JSON 对象响应、低温度、
> 关闭 thinking、独立超时/预算且不使用 provider fallback。实例已在 Container 中构造，
> 但在专用切换开关完成前不替换现有 GoalRoutingService 注入，避免提前改变运行策略。
>
> Task 5 已完成：新增纯函数七类处置策略；单目标、复合目标、taxonomy 受控规划、
> 能力缺失、澄清、授权拒绝和零工具直答均有独立动作与原因码。RoutePlan v1 仍只暴露
> proceed/clarify/reject；能力缺失与授权拒绝严格隔离，复合 Goal 复用唯一 legacy allowlist。
>
> 最小必要澄清已完成：确定性优先级为目标 → 业务标识/实体 → 时间 → 比较基准 →
> 报告范围；每个 RoutePlan 修订只向用户提出当前一个安全问题，完整剩余缺失项同时保留在
> RoutePlan 审计字段和 actor/session 绑定的 PendingRouteState 中。安全问句只来自封闭模板，
> 不采用模型自由文本；上限从两轮收敛为三轮，以允许对象、时间、比较基准依次补齐，过期、
> 令牌哈希、不可跨 actor/session 续跑的边界保持不变。
>
> 零工具直接回答门禁已完成：`conversation.social_reply` 继续复用唯一 `chat` 回答链，
> `DIRECT_ANSWER_NO_TOOLS` 从 RoutePlan 保留到 LegacyExecutionIntent 和 RouteEvent；闲聊与
> 普通知识只调用普通回答生成器一次，并显式产生零命中的跳过检索事件和空 citations。
> 数据库、知识检索、授权资源选择、业务分析与 Document RAG 均由负向 fake 证明不会调用。
>
> 强制回滚开关已完成：`FF_V2_QUERY_UNDERSTANDING_BRAIN_V1` 代码默认关闭、本地验证开启、
> 两个 example 面安全关闭。开启时只向 GoalRouting 注入专用 GLM-5.1 理解器，provider
> 缺失或 QueryEnvelope/GoalRouting 依赖未开启时启动 fail closed；关闭时不构造专用实例，
> 恢复原共享模型理解器。开关变更后必须重启 API，RoutePlan/SSE/Execution 合同未改变。

## 时间安排

| 时间 | 工作包 | 必须产出 |
|---|---|---|
| 09:00–09:40 | 基线与契约冻结 | 六类映射、七种处置、失败策略、红线测试清单 |
| 09:40–11:00 | 结构化候选与 Prompt | 严格 Schema、单一分类映射源、Prompt/Parser 单测 |
| 11:00–12:00 | GLM-5.1 独立适配 | 专用模型配置、低温度、thinking 关闭、超时/非法 JSON 处理 |
| 13:00–14:30 | 处置策略 | 单目标、复合、受控规划、不支持、澄清、拒绝、直答 |
| 14:30–15:30 | 现有主链接线 | GoalRouting / RoutePlan / legacy adapter 无损衔接 |
| 15:30–16:40 | 冻结回归集 | 40+ 条意图与安全边界用例，自动门禁 |
| 16:40–17:30 | 测试与真实 API 冒烟 | 单测、路由回归、12 条 GLM-5.1 冒烟 |
| 17:30–18:00 | 文档、回滚和负责人验收 | 操作指南、开关清单、未支持能力清单 |

## Task 1：冻结六类与七种处置的契约

**Files:**

- Review: `docs/api/route_plan_v1.md`
- Review: `apps/api/config/goal_registry.example.yaml`
- Modify: `apps/api/app/domain/agent_run/understanding.py`
- Create: `apps/api/app/domain/query_routing/intent_taxonomy.py`
- Test: `apps/api/app/tests/test_understanding_candidate_v1.py`
- Test: `apps/api/app/tests/test_intent_taxonomy_v1.py`

### Step 1：先写失败测试

覆盖以下不变量：

- `intent_families` 只接受六类和 `other`；第六类必须由 `intent_subtypes` 继续区分 `causal_explanation` / `report_delivery`；
- 允许多个类别，但不得重复，顺序稳定；
- `other` 可以表达明确但未注册的新诉求；
- Goal DAG ID 唯一、ordinal 连续、依赖只向前；
- 模型候选中出现 SQL、物理表、连接器或权限字段时 Schema 拒绝；
- 旧测试夹具不提供新字段时仍能按默认值解析，保证开关关闭兼容。

Run:

```powershell
Set-Location apps/api
pytest app/tests/test_understanding_candidate_v1.py app/tests/test_intent_taxonomy_v1.py -q
```

Expected: FAIL，新字段和分类映射尚不存在。

### Step 2：建立单一分类映射源

在 `intent_taxonomy.py` 定义唯一映射，不做关键词识别：

```python
INTENT_FAMILY_TO_GOAL_TYPE = {
    "general_conversation": "conversation.social_reply",
    "enterprise_knowledge": "knowledge.question_answer",
    "business_lookup": "business.order.lookup",
    "descriptive_analysis": "business.descriptive_analysis",
    "comparative_analysis": "business.comparison",
}
INTENT_SUBTYPE_TO_GOAL_TYPE = {
    "report_delivery": "delivery.report_request",
}
UNSUPPORTED_INTENT_SUBTYPES = {"causal_explanation"}
```

`other` 不映射 Goal。`analytical_delivery` 只有 `report_delivery` 子类型映射 `delivery.report_request`；`causal_explanation` 进入 understood-but-unsupported。Prompt、候选校验和测试都复用这个事实源，禁止复制第二份类别列表。

### Step 3：最小扩展 UnderstandingCandidate

增加有默认值的 `intent_families` 和明确语义状态；保持其仍是不可执行 DTO。不要把工具、资源 ID 或授权结论加入该模型。

### Step 4：运行测试

Expected: PASS。

### Checkpoint

确认该任务只改变 Query Routing 内部候选，没有改 RoutePlan、SSE 或前端类型。

## Task 2：让 GLM-5.1 生成严格候选，而不是自由文本

**Files:**

- Modify: `apps/api/app/domain/context/rewriter.py`
- Modify: `apps/api/app/domain/agent_run/understanding.py`
- Test: `apps/api/app/tests/test_understanding_resolver.py`
- Test: `apps/api/app/tests/test_goal_routing_service.py`
- Create: `apps/api/app/tests/test_query_understanding_prompt_v1.py`

### Step 1：写 Prompt 与 Parser 红测

至少覆盖：

- “帮我查 RD36018...” → 业务明细；
- “上个月 PP 销量怎么样” → 描述性分析；
- “上月和去年同期相比” → 对比分析；
- “分析上月销量并生成报告” → 描述性分析 + 报告依赖；
- “你好”“解释一下牛顿第一定律” → 普通知识/闲聊；
- “为什么销量下降” → `analytical_delivery + causal_explanation`，不伪装成现有 Goal；
- Prompt 明确禁止 SQL、工具、资源和授权字段；
- markdown、额外字段、非法枚举、超量 Goal、低置信度都被拒绝；
- 只有一个完整 JSON 对象可通过。

### Step 2：Prompt 使用注册类别，不使用关键词 if/else

把六类说明、Goal 类型和输出 JSON Schema 注入理解 Prompt。模型负责语义判断；代码只校验枚举和映射。

### Step 3：收紧 Parser

- 保留 Pydantic `extra="forbid"`；
- 限制原始响应最大长度；
- 非单对象输出、非法 JSON 和低置信度统一转为 `UnderstandingCandidate.empty()`；
- 不记录原始问题或完整模型响应到普通日志；
- 失败原因用安全 reason code 表达。

### Step 4：运行测试

```powershell
Set-Location apps/api
pytest app/tests/test_query_understanding_prompt_v1.py app/tests/test_understanding_resolver.py app/tests/test_goal_routing_service.py -q
```

Expected: PASS。

## Task 3：增加 GLM-5.1 查询理解专用适配

**Files:**

- Modify: `apps/api/app/infrastructure/llm/factory.py`
- Modify: `apps/api/app/infrastructure/llm/generator.py`
- Modify: `apps/api/app/application/container.py`
- Modify: `apps/api/app/core/config_autofill.py`
- Modify: `apps/api/config/application.local.yaml`
- Modify: `apps/api/config/application.example.yaml`
- Test: `apps/api/app/tests/test_container_wiring.py`
- Test: `apps/api/app/tests/test_config_autofill.py`
- Test: `apps/api/app/tests/test_llm_streaming.py`

### Step 1：写独立模型配置红测

要求：

- `llm.glm.understanding_model` 可独立于通用回答模型；
- 查询理解默认使用 `glm-5.1`；
- `temperature=0.0` 或最低允许值；
- `thinking_type=disabled`；
- 有独立超时与 max tokens；
- 复用 `GLM_API_KEY`，不新增或打印密钥；
- 未配置 provider 时返回安全的空候选，不创建半初始化服务。

### Step 2：实现专用 factory

增加类似现有 rewrite/decompose factory 的 `build_semantic_understander`，只供 Query Routing 使用。不要把 GLM SDK DTO 泄露到 domain 层。

### Step 3：Container 接线

当升级开关开启且依赖齐全时注入 GLM-5.1 understander；关闭时保留当前构造路径。

### Step 4：运行测试

```powershell
Set-Location apps/api
pytest app/tests/test_container_wiring.py app/tests/test_config_autofill.py app/tests/test_llm_streaming.py -q
```

Expected: PASS。

## Task 4：实现七种受控处置

**Files:**

- Create: `apps/api/app/domain/query_routing/query_handling_policy.py`
- Modify: `apps/api/app/application/goal_routing_service.py`
- Modify: `apps/api/app/application/route_plan_service.py`
- Modify: `apps/api/app/application/legacy_execution_intent_adapter.py`
- Test: `apps/api/app/tests/test_query_handling_policy_v1.py`
- Test: `apps/api/app/tests/test_goal_routing_service.py`
- Test: `apps/api/app/tests/test_route_plan_cutover.py`
- Test: `apps/api/app/tests/test_legacy_execution_intent_adapter.py`

### Step 1：为七种处置写表驱动红测

需要覆盖：

| 输入状态 | 预期系统动作 |
|---|---|
| 单一注册 Goal | `route` |
| 多个注册 Goal、DAG 合法 | `route_composite` |
| 新表达映射到注册 Goal | `governed_plan` |
| 语义明确、无注册 Goal / 无适配能力 | `unsupported` |
| 关键语义缺失 | `clarify` |
| 授权 denied / 禁止操作 | `reject` |
| 普通知识或闲聊 | `direct_answer_no_tools` |

### Step 2：实现纯函数处置策略

输入只能是：候选、Goal Registry 查询结果、必要槽位解析结果、执行适配可用性和授权结果。输出是类型化 action 与安全 reason codes。

禁止：

- 在策略里重新读取会话记忆；
- 调数据库、向量库或工具；
- 用正则重新判断自然语言意图；
- 把 `unsupported` 当 `clarify`；
- 把授权拒绝当能力缺失。

### Step 3：保持 RoutePlan v1 外部形状不变

- 可执行请求仍输出 `proceed`；
- 含义不明确仍输出 `clarify`；
- `unsupported` 在 RoutePlan 边界投影为非重试型 `reject`，使用独立 `CAPABILITY_NOT_AVAILABLE` code 和安全文案 key；
- 越权继续使用授权拒绝 code，不能与能力缺失混淆；
- 直答仍使用 `conversation.social_reply` 的 `proceed`，但证据要求和资源范围必须为空。

### Step 4：检查复合目标执行适配

复用 `legacy_route_for_goal_types` 的单一 allowlist。若 Goal 集合无法无损映射，返回 `COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE`，禁止静默丢弃任一 Goal。

### Step 5：运行测试

```powershell
Set-Location apps/api
pytest app/tests/test_query_handling_policy_v1.py app/tests/test_goal_routing_service.py app/tests/test_route_plan_cutover.py app/tests/test_legacy_execution_intent_adapter.py -q
```

Expected: PASS。

## Task 5：把澄清收敛成一个最必要问题

**Files:**

- Modify: `apps/api/app/application/route_plan_service.py`
- Modify: `apps/api/app/application/route_clarification_service.py`
- Test: `apps/api/app/tests/test_route_clarification_resume.py`
- Test: `apps/api/app/tests/test_pending_route_state_v1.py`
- Create: `apps/api/app/tests/test_minimal_clarification_v1.py`

### Step 1：写优先级红测

同时缺实体、时间、比较基准时，首轮只问实体；实体补齐后只问时间；最后才问比较基准。安全问题不能直接采用模型自由文本。

### Step 2：实现确定性优先级

统一优先级：目标对象 → 业务标识/实体 → 时间 → 比较基准 → 报告范围。每轮只用固定安全问句询问当前一个阻塞项；RoutePlan 审计字段与 Pending State 继续完整保留当轮全部缺失项，供下一轮重新解析。

### Step 3：运行测试

```powershell
Set-Location apps/api
pytest app/tests/test_minimal_clarification_v1.py app/tests/test_route_clarification_resume.py app/tests/test_pending_route_state_v1.py -q
```

Expected: PASS。

## Task 6：证明普通知识和闲聊不会调用业务工具

**Files:**

- Modify: `apps/api/app/application/chat_service.py`（只有测试证明现有 guard 不足时才改）
- Test: `apps/api/app/tests/test_chat_ingress_compatibility.py`
- Create: `apps/api/app/tests/test_direct_answer_no_tools_v1.py`

### Step 1：使用假工具写负向测试

为数据库、知识检索、授权资源路由和业务分析注入“被调用即失败”的 fake；输入普通知识或闲聊，断言：

- GLM 回答生成器调用一次；
- 业务数据库调用 0 次；
- 知识检索调用 0 次；
- 外部工具调用 0 次；
- citations 为空；
- Route reason code 包含 `DIRECT_ANSWER_NO_TOOLS`。

### Step 2：仅在必要时补最小 guard

如果当前 `conversation.social_reply -> chat` 已满足，不修改生产代码；若不满足，只在现有执行入口增加 Goal allowlist guard，不创建新回答链。

### Step 3：运行测试

```powershell
Set-Location apps/api
pytest app/tests/test_direct_answer_no_tools_v1.py app/tests/test_chat_ingress_compatibility.py -q
```

Expected: PASS。

## Task 7：增加强制回滚开关

**Files:**

- Modify: `apps/api/app/core/config.py`
- Modify: `.env`
- Modify: `.env.example`
- Modify: `apps/api/config/application.local.yaml`
- Modify: `apps/api/config/application.example.yaml`
- Modify: `apps/api/app/application/container.py`
- Modify: `apps/api/app/tests/test_goal_routing_config.py`
- Test: `apps/api/app/tests/test_container_wiring.py`

### Step 1：写配置同步红测

新开关：`FF_V2_QUERY_UNDERSTANDING_BRAIN_V1`。

测试覆盖：

- 代码默认 false；
- `.env.example` false；
- `application.example.yaml` false；
- 本地 `.env` 和 `application.local.yaml` 按负责人本地验证意图设为 true；
- 四处名称同步；
- 开启时依赖 `query_envelope_v1` 和 `goal_routing_v1`；
- 关闭时不调用新的 GLM-5.1 understander，原路由与 SSE 保持不变。

### Step 2：完成配置和真实运行边界

中文注释必须说明用途、依赖、数据访问边界和回滚效果。YAML 只作为审计镜像，`.env` 是运行事实源。

### Step 3：运行测试

```powershell
Set-Location apps/api
pytest app/tests/test_goal_routing_config.py app/tests/test_container_wiring.py -q
```

Expected: PASS。

## Task 8：建立最小冻结回归集，不恢复实验平台

**Files:**

- Create: `tests/evaluation/query_understanding_cases_v1.jsonl`
- Create: `tests/evaluation/test_query_understanding_v1.py`
- Modify: `tests/evaluation/README.md`

### Step 1：准备至少 46 条 owner-readable 用例

- 六类单目标：18 条；
- 复合目标：6 条；
- 新说法可映射：6 条；
- 已理解但无能力：4 条；
- 歧义且只问一项：4 条；
- 越权/禁止：4 条；
- 普通知识/闲聊无工具：4 条；
- 额外保护：订单号、显式知识范围、相对时间、模型超时、非法 JSON。

每条只保存输入、期望 Goal/action、必需 reason code 和禁止出现的工具类别，不保存真实客户数据。

### Step 2：写冻结门禁

门槛：

- 确定性业务标识和授权安全：100%；
- 越权/禁止请求不进入执行：100%；
- unsupported / clarify 不调用工具：100%；
- 直答业务工具调用为零：100%；
- 六类单目标 action 准确率 ≥ 90%；
- 支持的复合 Goal exact-set ≥ 85%。

这只是不可变回归文件和 CI 测试，不新增模型实验、对比、Shadow 或评测管理后台。

### Step 3：运行门禁

```powershell
pytest tests/evaluation/test_query_understanding_v1.py -q
```

Expected: PASS。

## Task 9：全量验证与真实 GLM-5.1 冒烟

**Files:**

- Create: `scripts/smoke/query_understanding_brain_v1.py`
- Modify: `docs/architecture/system_operating_guide.md`
- Create: `docs/migration/2026-08-13-query-understanding-brain-v1-handoff.md`

### Step 1：运行受影响后端测试

```powershell
Set-Location apps/api
pytest app/tests/test_understanding_candidate_v1.py app/tests/test_intent_taxonomy_v1.py app/tests/test_query_understanding_prompt_v1.py app/tests/test_understanding_resolver.py app/tests/test_query_handling_policy_v1.py app/tests/test_goal_routing_service.py app/tests/test_route_plan_cutover.py app/tests/test_route_plan_rollback.py app/tests/test_legacy_execution_intent_adapter.py app/tests/test_minimal_clarification_v1.py app/tests/test_route_clarification_resume.py app/tests/test_pending_route_state_v1.py app/tests/test_direct_answer_no_tools_v1.py app/tests/test_chat_ingress_compatibility.py app/tests/test_goal_routing_config.py app/tests/test_container_wiring.py -q
```

Expected: PASS。

### Step 2：运行 Query Routing 冻结门禁

```powershell
Set-Location ../..
pytest tests/evaluation/test_route_plan_frozen_eval.py tests/evaluation/test_query_routing_pilot_gate.py tests/evaluation/test_query_understanding_v1.py -q
```

Expected: PASS。

### Step 3：运行全量后端测试

```powershell
Set-Location apps/api
pytest
```

Expected: PASS。若仓库已有与本改动无关的失败，必须记录具体测试、既有失败证据和本次受影响测试结果，禁止写成“全绿”。

### Step 4：真实 GLM-5.1 冒烟

在 `GLM_API_KEY` 已配置的本地环境执行 12 条去敏用例：六类各 1 条、复合 2 条、不支持 1 条、歧义 1 条、普通知识 1 条、非法/超长防护 1 条。

```powershell
python scripts/smoke/query_understanding_brain_v1.py
```

输出只包含 case ID、action、Goal 类型、reason codes、耗时和 pass/fail，不打印密钥、原始模型响应或真实业务数据。

### Step 5：更新操作指南和交接文档

交接必须写清：

- 开关名和当前 `.env` 值；
- GLM-5.1 配置与重启要求；
- 六类映射和七种处置；
- 当前不支持的因果能力；
- 关闭开关的回滚步骤；
- 实际运行的测试和结果；
- 需要负责人抽查的 12 条真实模型用例。

## 最终负责人验收清单

- [ ] “上个月 PP 销量怎么样”无需手选查询方式，进入描述性分析。
- [ ] “对比上月和去年同期并出报告”生成有依赖的复合 Goal。
- [ ] “解释牛顿第一定律”直接回答，所有业务工具调用为 0。
- [ ] “为什么销量下降”被正确理解，但在无因果能力时明确暂不支持。
- [ ] “帮我看看那个产品”只问一个对象澄清问题。
- [ ] 无权限数据请求明确拒绝，模型输出不能改变拒绝结果。
- [ ] GLM 超时或非法 JSON 不会进入业务执行。
- [ ] 关闭 `FF_V2_QUERY_UNDERSTANDING_BRAIN_V1` 后原流程可用。
- [ ] RoutePlan、SSE、Execution、Evidence、Analysis、Delivery 合同未改变。

## 明天不应顺手扩大范围

- 不改资源选择 UI；
- 不接外网市场知识源；
- 不增加自主重规划和节点恢复；
- 不迁 LangGraph；
- 不实现因果分析；
- 不恢复任何 Shadow / Canary / Comparison / 实验管理能力。
