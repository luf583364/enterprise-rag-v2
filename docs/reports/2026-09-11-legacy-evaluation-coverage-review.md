# 旧回归集 31 个跳过项的覆盖审查

日期：2026-09-11。性质：只读核对现有测试、冻结目录与本轮测试结果；未修改冻结 JSONL、旧验收期望或 skip 条件。

## 结论

`logs/qa-authorization-hardening/evaluation-full.xml` 记录评估目录 **145 passed、31 skipped**。31 个跳过项全部来自 `tests/evaluation/test_regression_v2.py:199–203` 的历史阶段门禁：除 CTX02 外，非 P1 阶段一律跳过；SSE04 另以“P4 observability”跳过。不是运行时发现缺少模型、数据库或浏览器依赖后跳过。

这些跳过项**不是 31 个已确认产品缺陷**，但也不是通过：其中有 **11 个 P0、17 个 P1、3 个 P2**，不能宣称“旧回归集 P0 全部通过”。本轮新测试和真实验收必须独立列示，不能用其通过数量抵消旧用例的跳过状态。

旧运行器仍只调用兼容 chat 事件入口，未注入正式 QueryEnvelope、ScopeGrant 和本轮正式 primary。其 `run_case()` 主要观察路由与 SSE 事件，31 条中仅 7 条的全部期望字段有对应观察值，另 24 条缺少至少一个字段，例如 `missing_slots`、表格字段、引用粒度、日志及 UI 状态。直接删除 skip 会把缺失观察器当作业务失败，也不能证明进入了当前受控主链。

## 逐项覆盖关系

下表“覆盖”表示存在相关可执行守卫，不表示旧 case 已在本次评估中执行，也不将合成 fixture 等同于真实模型效果。

| 旧 case | 原风险与现有守卫 | 尚不能声称的验收范围 |
|---|---|---|
| CTX01 | `test_query_routing_memory_boundary.py` 校验单次服务器记忆；`test_chat_service.py::test_llm_rewriter_recovers_lost_topic` 校验追问恢复 | 尚未建立此原题“他提的是什么型号”继承活跃订单的完整新主链映射 |
| CTX07 | 时间角色和字段语义有独立 analytics 合同测试 | 未找到直接断言该原题保留“提货”、禁止改成“发货”的完整问答测试 |
| RT01 | `test_goal_routing_service.py`、`test_knowledge_semantic_analysis.py` 和 document primary 测试覆盖知识路由与交付 | 原碳纤维问句不因此成为本次真实模型已验收题 |
| RT02 | `test_goal_routing_service.py::test_model_failure_can_proceed_only_for_deterministic_order_goal`；`test_governed_record_lookup_chat.py` 与 primary 测试 | 应验证当前授权和正式查询目标，不能只看旧 route 字符串 |
| RT03 | `test_direct_answer_no_tools_v1.py` 与新路由测试覆盖社交/直接回答不调用工具 | 旧运行器尚未绑定“你能做什么”的正式能力说明入口 |
| RT04 | `test_knowledge_record_routing_integration.py`、`test_governed_knowledge_record_composite_primary.py`、`test_governed_knowledge_record_chat.py`、`test_knowledge_goal_query_binding.py` 覆盖当前组合 | 原题要求从订单结果取得牌号再查文档，属于数据依赖的后续执行；不等于本轮“明确订单＋明确制度问题”的两个已批准 Goal |
| RT05 | 新 Query Understanding/Goal Routing 及时间解析守卫覆盖缺少时间条件的澄清 | 旧 `run_case` 未观察 `missing_slots`，不能直接解除跳过 |
| RT06 | 标识符、实体注册、自动文件记录绑定和正式 DB 路由均有守卫；T03 另有真实逐格验收 | T03 通过不等于 PPH Y40 原题和所有牌号源已完成业务映射 |
| RT07 | `test_db_and_routing.py` 覆盖订单/物流槽位和缺少槽位拒绝 | 原题“这个客户”没有上下文，不能为了旧 `route=db` 标签省略必要客户条件 |
| RT08 | 新路由中的模型失败、确定性槽位优先和禁用路径有执行测试 | 不等于已实测旧 LoRA shadow 模型记录与线上路由互不覆盖 |
| TF01、TF02 | `test_retrieval_answer.py::test_planner_detects_company_and_table_fact_is_first_and_isolated`、持久化表格事实隔离测试覆盖公司不串行 | 不等于两道原题在当前已发布碳纤维文件上完成真实问答验收 |
| TF03 | 新知识语义测试独立拒绝真实但不相关的证据，禁止伪造支持 | 尚未用此原题完整证明 PP/PAN 主题辨别和 `topic_mismatch_warning` 旧字段 |
| TF04、TF05 | `test_knowledge_semantic_analysis.py` 的问题相关性、独立核验及无证据拒绝覆盖不答非所问 | 未证明这两条原题的 `answer_kind=aspect` 旧分类仍是当前合同 |
| TF06 | `test_knowledge_reference_closure.py`、`test_table_header_context_repair.py`、引用单一来源测试验证表头/行和完整引用 | 旧 `citation_granularity` 观察器没有接线 |
| TF07 | 表头修复和退化表格投影测试避免标题充当数据列；知识数字与证据核验独立执行 | 未对原表号问句执行同题端到端断言 |
| TF08 | `test_retrieval_answer.py::test_answer_service_refuses_without_evidence`；document primary 和知识语义失败测试拒绝无证据输出 | 不以旧兼容路径通过替代正式主链；原题仍未在旧评估运行 |
| DB01 | `test_db_and_routing.py::test_formatter_dedupes_rows`；正式 record primary 校验单次 SQL、真实 Evidence、受控表格交付 | 旧运行器未观察结构化表格和重复行 |
| DB02 | 正式记录表格投影、额外列不外泄、精确值核验及 T03 19×7 逐格真实验收 | 不等于旧订单“销售价格”原题已单独检查列映射与请求字段选择 |
| DB03 | `test_db_and_routing.py::test_formatter_reports_missing_field_not_guess` 校验不存在字段返回 missing_fields | 底层格式器通过不能替代原题最终答案明确说明“生产基地未查到”的验收 |
| DB04 | 参数化 SQL、QueryCatalog、行/字段策略、新数据库授权守卫和销售报告期间规则有测试 | 此“某客户4月份”原题的客户身份、年份和字段映射未由本轮记录查询验收证明 |
| DB05 | 销售分析/报告的精确数值与表格合同有独立测试 | 不应据此声称任意牌号近三个月销量自然语言统计均已接入正式数据库 |
| DB06 | `test_governed_record_lookup_primary.py::test_empty_sql_result_is_distinct_from_backend_failure_without_second_execution` 及 chat 主路失败测试 | 旧运行器的 empty_result/no_fabrication/no_500 观察值仍缺失 |
| SSE04 | `test_chat_runtime_safety.py::test_cancelled_sync_work_never_delivers_or_starts_next_step`；`test_knowledge_record_final_audit.py::test_cancelled_analysis_cannot_return_a_late_delivery` | 取消后不交付已有证明；浏览器 abort＋后台取消＋partial span 尚未作为这个旧 case 的一条完整测试接线。同步 worker 安全结束不等于强制终止线程 |
| OBS01 | `test_trace_lineage_v1.py` 的 SSE/request/lineage 一致性测试 | 旧观察器没有跨前后端 request_id 采集 |
| OBS02 | `test_knowledge_retrieval_failure_logging.py`、正式主路拒绝码/审计测试和 trace 失败阶段测试 | 原 case 的失败日志与 partial span 联合观察没有逐项替代映射 |
| OBS03 | `test_badcase_review_link_contract_v1.py` 校验版本化合同和 request 关联；问题闭环存储有独立测试 | 未确认旧 pending 噪声污染场景被完整等价重放 |
| UI01 | `CitationBadges.test.ts` 实际渲染按来源分组及总引用条数 | 旧“胶囊数量＝CitationItem 数量”与当前分组显示冲突，不能为消 skip 恢复旧显示规则 |
| UI02 | 引用规范投影、server citation catalog、CitationBadges 预览事件、AnswerViewRenderer 有测试 | 仍需真实浏览器点击/预览当前引用对应源的验收，不把源码断言等同于交互测试 |
| UI03 | `MessageBubble.test.ts` 检查各展示源互斥；`AnswerViewRenderer.test.ts` 实际渲染只有一个 typed table | 旧 Python runner 不执行浏览器，不能直接观测该 UI 断言 |

## 本轮权限与组合的独立证据

旧 31 项并不包含当前完整的企业授权模型。基础问答、超级管理员、数据库资源权限、知识实时撤权、附件交付复核、两侧必需的组合能力分别由 `apps/api/app/tests/` 下的 `test_knowledge_semantic_analysis.py`、`test_enterprise_resource_authorization.py`、`test_database_access_api.py`、`test_database_query_access.py`、`test_knowledge_base_realtime_security.py`、附件交付权限测试以及 `test_knowledge_record_*` / `test_governed_knowledge_record_*` 执行覆盖。

当前组合验收中的“订单＋住宿制度”用于验证两类来源通过同一受控链路交付，**不能证明住宿制度直接适用于该订单**。已实现的策略明确禁止无证据推断这种关系。有关订单付款或取消的业务规则，必须另取账号有权访问且已发布的对应规则证据；无证据时应明确拒绝或说明未完成，而不能用住宿政策替代。

## 后续修补建议

1. 保留冻结目录和旧期望，补一个可审阅的 case→当前合同/执行守卫/实际观察字段映射，明确“完整覆盖、部分覆盖、合同语义需审阅”。
2. 对仍适用的期望补齐正式主链测试夹具和观察器，再逐条解除阶段 skip；不得只把旧 route 标签对上就视为完整行为通过。
3. CTX07、RT04、DB03–DB05 与 SSE04 的上述缺口应明确登记。RT04 的数据依赖能力需要已登记的结果字段到后续查询参数映射，不能由模型临时猜测。
4. UI 分组、旧 answer_kind 和无明确客户的路由等语义变化交由 Owner 审阅，不能自动改冻结标签。
5. 当前交付同时报告“实际运行通过数”“历史跳过数及原因”和独立真实验收场景，不声称所有历史 P0/P1 均已执行通过。

本审查没有新增测试执行结果；145/31 来自既有 XML。所列守卫的覆盖深度通过读取测试代码确认，准确通过数量以本轮后端/前端及定向报告为准。
