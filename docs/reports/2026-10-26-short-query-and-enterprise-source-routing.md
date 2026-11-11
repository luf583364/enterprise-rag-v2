# 短问句与企业资料来源路由修复

## 结论与生效范围

本地修复完成，315 项定向隔离回归通过（0 失败、0 跳过）。共享 API 未重启，补丁运行生效未确认。未追加真实模型请求；企业问题的真实检索、Evidence 通过及引用交付不能据此宣称通过。

## 真实请求与根因

会话：`session-c8561e3f-d54a-4880-8113-3212b5f3ac1c`。依据为既有 `logs/query_log/queries.jsonl` 与按 trace_id 关联的 `spans.jsonl`，没有修改历史事件。

| 请求 | 已观察事实 | 判断 |
| --- | --- | --- |
| `2011a92d-0478-495e-b419-aa325abc8fc5`：你是谁啊？ | ROUTE_PLAN_CLARIFY / CLARIFY_QUERY_PLAN；没有语义理解调用 | context resolver 将小于 6 字的未匹配输入视为不完整，真实 RoutePlan 在语义分类前终止。修复前可本地复现。 |
| `c6e7f821-f592-49fc-a6eb-f5ec142a2899`：你是谁 | 同上 | 同一系统性缺陷，不是为单句话新增特判。 |
| `277dff7c-35ae-4a94-9e13-644b325931f2`：介绍一下东华能源，及它的产业布局 | DIRECT_ANSWER_NO_TOOLS；retrieval_invoked=false；首次候选 ordinary_reply_subjects_must_be_empty，第二次修正通过 | 未检索是已验证事实。公共知识分类说明过宽，修正提示没有要求先复核企业资料来源。没有读取受限候选原文，不能断言第二次模型具体删除了什么字段。 |

三个原始问题作为 pending 观察案例保存在下方 observed-cases.json，未写入训练集或冻结评测集，也不声称已经写入线上 BadCase 数据库。

## 最小改动与调用方

- `apps/api/app/domain/context/resolver.py`：移除按长度判定问题不完整的规则；保留问候记忆窗口使用的长度常量。空输入、缺少替换对象及既有追问规则仍保留。
- `apps/api/app/domain/context/agent.py`：独立、无上下文指代的确定性业务意图直接交给路由，保留订单号优先级与远距离指代处理。调用方为 ConversationContextTool 与 ChatService 两处创建路径。
- `apps/api/app/domain/context/rewriter.py`：上下文规划提示明确短句不等于信息缺失。
- `apps/api/app/domain/query_routing/intent_taxonomy.py`：共享来源规则明确企业事实介绍使用受管资料，区分通用概念、助手身份和仅改写用户提供文字。compact / v1 / v2 共用；不新增模型调用或授权。
- `apps/api/app/domain/query_routing/semantic_task_context.py`：矛盾候选修正要求先复核来源，不能仅为通过结构校验删除主体；校验条件与两次尝试上限不变。
- `apps/api/app/tests/test_short_query_source_boundary.py`：短句及真实 RoutePlan 入口、未解析追问、共享提示、受控企业候选修正测试。

没有修改 SSE/DTO、权限、检索范围或 Evidence 门禁，没有新增开关、依赖或编排链。路由层必须把短句交给语义判断，不等于任何非空输入都应成功执行。

## 验证与证据

证据目录：`artifacts/routing-source-boundary-20261026/`。

- `observed-cases.json`：真实失败请求元数据与待复核案例。
- `baseline/`、`baseline.json`：修改前文件；agent.py 基线单独保存在 baseline/agent.py。
- `owned.patch`、`source-fingerprints.json`：相对本轮开始状态的五个源码文件增量与修改前后 SHA256；不将 Git 工作树其它修改归为本轮成果。
- `focused.xml`：61 项短句、上下文 agent、来源边界定向测试通过。
- `regression.xml`：315 项回归通过，包含上述测试及 semantic_task_context、conversation_context_tool、conversation_flow、db_and_routing、goal_routing_service、routing_intent_handoff_regression，以及 tests/evaluation 下 query_routing_pilot_gate、multi_goal_routing_v1。
- 首次沙箱异步回归停滞后中止；最终记录来自允许本机事件循环的隔离测试进程，使用测试替身，不调用真实模型、共享业务服务或重启 API。

企业候选测试证明的是候选修正提示和 knowledge 路由接线，不证明真实模型一定选择该路由，也不证明真实知识库包含足够答案。历史未引用答案不能事后补上来源而当作当时已检索。

## 加载与回退

遵守既有共享环境约束，未经受控重启授权不重启。获准加载后只需要复验上述短句与固定企业问题，核对 request、路由、检索调用和实际引用；不要用最终回答文风推断是否检索。

如需回退，先检查当前源码是否仍匹配本轮 after_sha256，仅逆向撤销 owned.patch 的本轮增量；若并发文件已有变化，应逐段核对，不用基线整文件覆盖、不 reset/stash。新增测试与本报告保留作为回归依据。

负责人理解未做确认。关键判断：短句不等于不完整；选择云端模型不等于允许跳过受管企业资料。仍需在获准加载后的真实请求中核对模型分类及引用链路。
