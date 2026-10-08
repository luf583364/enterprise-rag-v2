# 基础知识问答与 T03 修复验收

日期：2026-09-11。范围：知识 Analysis、当前问题相关性、文档表格引用闭包、知识库候选重排，以及三个原始问题的真实 API 流式验收。本文不代表整个项目的全量回归结论。

## 最终真实验收

| 用例 | 请求 ID | 结果 | 耗时 |
| --- | --- | --- | --- |
| 原问题：正常公司员工出差住酒店的标准是多少啊？ | `35beef01-28c1-4c7f-b3a1-0c3df650ec48` | 只交付有证据支持的目的地、员工级别澄清；3 个同表引用。其他候选被拒绝，状态 partial。 | 35.202 秒 |
| 普通员工去北京出差住酒店，住宿费标准是多少？ | `07d67303-6c12-46fc-a798-8890561b71de` | 回答保留“其他级别”适用条件，金额 500 元；1 个候选验证通过、0 个拒绝、4 个同表引用，状态 ready。 | 31.016 秒 |
| 查询牌号 T03 的订单／销售记录，输出七列 | `011651ab-9ced-4e86-85a3-8af7e9fb0cf4` | 19 行、7 列、19 条独立行引用，状态 ready；与原 Excel 的 133 个单元格全部一致，源行覆盖完整。 | 26.344 秒 |

原问题最终交付的事实内容为：

> 若为国内出差，住宿费标准因出差目的地和员工级别而异，请明确出差目的地及员工级别（高级经理级及以上或其他级别）。

真实请求使用当前有效账号、授权范围、已发布知识库、已配置 GLM 和本地检索。入口为正式 `api.chat`，收集完整 SSE 输出。诊断禁用聊天历史写入，记录保存在本地忽略目录。此处没有进行浏览器交互验收。

验收进程显式开启 `FF_V2_KNOWLEDGE_SEMANTIC_ANALYSIS_V1`、`FF_V2_ENTERPRISE_RESOURCE_AUTHORIZATION_V1`、`FF_V2_GOVERNED_RECORD_LOOKUP_V1`。用户服务的配置切换和最终全量检查由主任务统一执行。

## 已确认的接线问题

1. **知识回答策略缺失／错接**：已有结构化 Analysis 路径不能独立生成知识问答所需的受证据约束语义候选。新增知识策略与独立核验器接入既有 Analysis ports；按 RoutePlan 的 Goal 类型选择，不能把 `goal_refs` 中的生成 ID 当作能力类型。
2. **真实事实仍可能答非所问**：原独立核验器没有绑定当前问题，会议、租房和国外出差等相邻条款能作为普通住宿标准交付。现在每请求创建独立核验绑定，分别输出事实判定和相关性分类；真实但不相关的候选仍拒绝。
3. **表头与数值行断开**：旧发布表格把列头存成第一行数据，检索预算只保留了数值行。检索修复按原固定发布补回同表原始行；Analysis 只在本批已批准 Evidence 内，依照完整文档／表格／发布身份补齐候选引用。缺少身份时不推断，超过 32 个引用时拒绝。
4. **引用闭包可被核验响应缩小**：若模型核验只返回原引用子集，可能丢掉金额行或表头。现在 supported 必须返回与候选完全一致的 Evidence ID 集合，不能新增或缩减。
5. **适用条件丢失**：北京题候选曾省略制度里的“其他级别”，独立核验正确拒绝。生成规则保留证据中的正式适用类别，不悄悄用用户口语替换正式分类。
6. **选库旧模型及 JSON 形状不匹配**：T03 的 `glm-4-flash` 专用重排多次在 15 秒截止时超时。相同候选、15 秒、零重试对照下，现有 `glm-5.1` 约 6.51 秒返回；首次返回把数组误写为字符串。补齐明确数组形状后严格校验通过，仅选择已发布的“采购款”（KB ID `xlsx`）。主任务明确配置该模型，未增加自动重试或降级模型。
7. **管理员多资源集合哈希不稳定**：`frozenset` 转成 JSON 数组后，深复制导致元素顺序变化，同一份权限被误判为 source binding 版本变化。主任务已统一规范化源版本哈希；这不是真实撤权或资源变化。

`procurement-v2` 未发布，不能进入正式候选。T03 所在的已发布“采购款”为 `xlsx`，原文件内容哈希相同；没有为修复而放宽授权或纳入未发布版本。

## 模块边界与故障回归

知识策略只消费既有 `AnalysisInputV1` 和已批准 Evidence，不检索、不查询数据库、不读第二份会话记忆。LLM 内部响应明确区分 `direct_answer`／`clarification`／`insufficient`，以及 `answers_question`／`necessary_clarification`／`off_topic`；没有新增邻层 DTO 或 SSE 事件。

组合实例需显式 `allow_business_records=True`。此时仍验证整个 Evidence bundle 的请求、运行时和授权引用，只把文档内容传给知识模型；数据库值由结构化策略处理。默认纯知识策略继续拒绝混合类型。

本次最终定向回归 **83／83 通过**，相关文件 Ruff 检查通过：

- `test_knowledge_semantic_analysis.py`：29 项，含真实主入口接线、异步隔离、并发问题隔离、超时、数字与证据 ID 故障。
- `test_knowledge_semantic_completion.py`：9 项，含模型工厂、共享有界调用及测试环境禁用。
- `test_knowledge_structured_review.py`：11 项，含事实正确但不相关、条件澄清、混合 Evidence 隔离、同表不同发布／不同文件／缺身份、引用预算。
- `test_knowledge_reference_closure.py`：4 项，由独立审查补充，验证丢金额行或表头不能形成最终快照。
- `test_knowledge_base_reranker.py`：13 项，含未经授权候选、数组错误、超时／429 安全日志及无重试。
- `test_claim_verifier_v2.py`：17 项，验证既有候选核验行为兼容。

故障样例位于 `apps/api/app/tests/fixtures/knowledge_policy_scope_diagnostic.json`，用于诊断回归；未修改冻结评测集或训练集。

## 本地证据索引

- 最终普通问题：`logs/knowledge-runtime-diagnosis/knowledge-35beef01-28c1-4c7f-b3a1-0c3df650ec48.events.json`，同名前缀 `.analysis.json` 保存候选和独立核验结果。
- 最终北京题：`logs/knowledge-runtime-diagnosis/knowledge-07d67303-6c12-46fc-a798-8890561b71de.events.json`。
- T03：`logs/knowledge-runtime-diagnosis/order-011651ab-9ced-4e86-85a3-8af7e9fb0cf4.events.json`；逐格结果为同名前缀 `.events.acceptance.json`。
- 选库超时：`order-9c17cddd-fd43-4020-9c1f-17fd099401a2.rerank.json`；模型对照为 `profile-rerank-model-comparison.json`。
- source binding 哈希次序差异：`order-742c0399-a6e4-4852-8d22-0043e0fca25c.runtime-errors.json`。

来源未提供更新时间时仍保留时效限制；失败或缺乏证据的候选不会转入旧执行路径。旧发布表格的结构缺陷并未通过修改原始 Evidence 掩盖，重新解析及发布由主任务单独评估。
