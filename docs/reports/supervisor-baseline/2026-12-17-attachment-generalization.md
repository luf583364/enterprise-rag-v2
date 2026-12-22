# 单附件销售核算的泛化验收

## 语义候选修复后的隔离验证

本次在 [Query Routing](../../../apps/api/app/domain/query_routing/attachment_order_question.py#L269) 内复用现有语义调用与核算合同。增加模型对订单范围、额外条件和非业务措辞的原文标注。显式筛选、范围不明或仍有其他条件时退出整表核算。原问本身能够核定的槽位优先。仅在需要解释措辞时核对候选引文、业务标记和剩余原文。换版复用 P6 生成规范问题的函数，不再维护另一套换版句式。未新增模型调用、配置、依赖或计费服务。

- **完整链路使用替身。** [两种语义入口](../../../apps/api/app/tests/test_attachment_order_generalization.py#L91) 均在一次理解调用内传递标注，使用原文重新验证已保存目标。[聊天和合成 CSV](../../../apps/api/app/tests/test_attachment_order_generalization.py#L418) 通过测试替身给定候选，基期为 4 万元，本期依次为 9、3、0 万元。核对增减额、基期、引用、正文和区间外 88 万元的排除。
- **附加小样本。** 对同一月份和金额指标手工构造六种请求措辞，用无候选解析匹配 1/6。提供模拟候选后首次匹配 4/6，其中一个原已通过的问法因标注被拦。改为先保留独立核定的业务槽位后匹配 5/6。“辛苦啦”仍未进入专项。把六种有业务含义的条件故意标为客套话，误入 0/6。此组参与了回退修复，仅用于对照，不能外推真实模型通过率。记录位于 `.tmp/verification/s2/` 下的 `dc836bfe/check.jsonl` 和 `bb9023e6/check.jsonl`。
- **原题集保持原样。** 无候选的三组复测依次为 14/14、3/16、12/12，反例均为 0/8 误入。第二组仍返回失败。记录按顺序位于 `7156c7dd`、`0431628a`、`e7be55d1` 下的 `holdout.json`。脚本没有模型输入，不能用这三组成绩评估新候选的效果。
- **尚未验证。** 没有重启或发起云端请求。模型能否准确提取这些引文、能否在陌生限定条件下保持范围、最终回答的真实提升均待验证。未进入正式稳定性验收。

本次基于 `e7662586` 加未提交工作区改动。按下方相同的 14 个文件选择执行隔离回归，811 项通过，其中泛化文件 191 项，失败、错误、跳过均为 0。结果见 `.tmp/verification/s2/24b0b2db/results.xml`。Ruff 检查通过。当前解析器 SHA-256 为 `E2EEFB384FEF19EA81F6E881B558A59B4DE097EAC0CD3B00749A8E22613FE2A8`，测试文件为 `6508E8C087F6022F4952B878962233C45EC3826A9C325B1E945B45FE4254C286`。

## 修复前的原始记录

2026-12-17，基于 `e7662586` 和当前工作区未提交改动，隔离验证。**泛化验收未通过**。工作区含其他并行改动，提交号本身不能代表本次实际验证的文件。未重启 API，未运行真实业务题或稳定性题，未使用真实模型、业务文件、OCR 或生产数据。

### 独立题集

三个题集由未看核算实现的协作者编写。运行时不给识别函数提供标准答案或模型提示。逐题核对起止月、同比环比、销售金额、合计、万元以及是否要求未预期的分组或明细等。负例要求不进入专项。退出专项仍可能走普通附件回答，不能据此判定最终答案对错。

| 独立题集 | 首次正例匹配 | 当前正例匹配 | 当前反例误入 | 当前结果的用途 |
| --- | ---: | ---: | ---: | --- |
| attachment_monthly_sales_holdout | 2/14 | 14/14 | 0/8 | 已查看题面，只作回归 |
| attachment_sales_transfer_holdout | 2/16 | 3/16 | 0/8 | 未查看题面，已知首测结果，当前为复测 |
| attachment_sales_unseen | 4/12 | 12/12 | 0/8 | 首测后已看题面，只作回归 |

三次首测对应不同时间的代码，不合并计分。当前版本没有额外全新的盲测成绩。第二组 13 道剩余正例均在识别期间后因剩余文字无法完整解析退出。当前解析器仍要求措辞能落入已知语义类别。移除检查会有把局部筛选误算成整表的风险。不能用另外两组的回归成绩代替第二组结果，也不能将此表当作模型或完整 RAG 答案准确率。

在仓库根目录用 PowerShell 运行以下命令。三个题集的摘要固定在脚本中。存在任何漏识别或误入时对应命令返回 1，当前第二组应返回 1。

```powershell
$python = ".\apps\api\.venv\Scripts\python.exe"
& $python -B scripts/evaluation/run_attachment_generalization.py
& $python -B scripts/evaluation/run_attachment_generalization.py --cases tests/evaluation/attachment_sales_transfer_holdout.jsonl
& $python -B scripts/evaluation/run_attachment_generalization.py --cases tests/evaluation/attachment_sales_unseen.jsonl
```

### 隔离链路

同一工作区下 14 个文件共 754 项通过，失败、错误、跳过均为 0。使用隔离的临时目录、合成附件和模型替身。134 项泛化回归中包含 6 种整月区间问法乘 3 份不同数据的核算、跨年基期的金额方向、首尾与缺失月份的相邻保护、来源和单位语序组合，以及模型改写删除筛选或篡改月份。另有 49 项原核算回归。并非每项都经过完整聊天链路。核算链路检查了实际 CSV 解析、范围外订单排除、计算结果、引用及交付文本。语义候选仅验证了替身输入输出及约束，无法据此预测真实模型是否提交正确候选。

在 `apps/api` 下使用以下测试选择，本次还指定了独立的 `--basetemp` 和 `--junitxml` 路径。

```powershell
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q app/tests/test_attachment_order_calculation.py app/tests/test_attachment_order_generalization.py app/tests/test_semantic_understander_factory_v1.py app/tests/test_query_understanding_prompt_v1.py app/tests/test_attachment_followup.py app/tests/test_attachment_sales_report.py app/tests/test_goal_routing_service.py app/tests/test_multi_goal_understanding_contract.py app/tests/test_p6_attachment_single_goal_recovery.py app/tests/test_p6_attachment_chat_recovery.py app/tests/test_route_plan_validator.py app/tests/test_route_plan_contract.py app/tests/test_semantic_task_context.py app/tests/test_attachment_full_text_primary_runtime.py
```

本地证据根目录为 `.tmp/verification/s2/`。首次输出按题集顺序为 `ba610a11`、`00f93197`、`e0e84dd0` 下的 `holdout.json`。当前输出依次为 `fc6307dd`、`33b299fe`、`95ef8661` 下的同名文件。回归结果为 `de452938/results.xml`。这些路径仅供本机核验，不参与运行或打包。

| 已验文件 | SHA-256 |
| --- | --- |
| attachment_order_question.py | `0B865D8B0F5A67D223A7C8F8AA67F1281D8D5B75FE8A4F7AC216CF93A791BB7E` |
| attachment_order_calculation.py | `0D39E7B032929FE4F1A746A1571EF9100E8B898465C230B5BA03DBC5128C5253` |
| goal_routing_service.py | `9A1AF4C11C5E5C0DFD141B023EED7EF5C1B2E3DCB722300BCBE22FF51526A23F` |
| attachment_followup.py | `769DD4389509952431CF30DF87BA94F61E9A479ABBC46289BA0393ACCE70C4C6` |
| run_attachment_generalization.py | `837F72F15DBB36F5C51E5C59A4984A6B18A824F00D2A6DCEBB976DD61F4D2F0D` |

### 验收结论

已隔离验证结构化意图交接和确定性计算。尚未证明陌生表达的覆盖率达到业务要求。后续验收应冻结候选实现，使用另外独立编写的题面，同时记录模型候选、路由结果、计算、引用和最终回答。保留原业务题和全部反例，当前不进入稳定性测试。

## 修复前复核 · 附件问法变化为什么会影响核算

本节为源码对照与改进建议，未改变前述成绩。参考版本分别为 DSH 公开源码快照 `687f282e` 和 RAGFlow 本地检出 `641b3196`，未运行上游产品。

### 本地首次偏离

[独立脚本的 project](../../../scripts/evaluation/run_attachment_generalization.py#L32) 只把问题传给解析器。[GoalRoutingService](../../../apps/api/app/application/query_routing/goal_routing_service.py#L880) 在普通单附件路径还可传入语义候选，已核准的换版请求除外。因此 3/16 衡量无模型候选时的专项识别，无法推算真实回答准确率。

修复前的静态检查确认了一项限制。[候选](../../../apps/api/app/domain/query_routing/attachment_order_question.py#L20) 只提供期间、指标、操作和比较口径。[解析器](../../../apps/api/app/domain/query_routing/attachment_order_question.py#L207) 仍要求剩余文字逐字符匹配已知词类。以“2030年5月销售额合计”为例，即使候选完全正确，前面加“劳驾”会使分词失败。加“排除退货”同样会失败。前者没有改变核算范围，后者必须改变范围。两者得到同一个空结果，[运行时](../../../apps/api/app/application/orchestration/attachment_full_text_primary_runtime.py#L305) 均无法选中逐单核算。这是源码推演，未据此判断线上某条回答的实际走向。

### 上游机制与复用边界

| 对照来源 | 可以复用的处理逻辑 | 对本项目的限制 |
| --- | --- | --- |
| DSH [工具定义](https://github.com/deepseek-ai/deepseek-harness/blob/687f282e8625c6b8d11ff58211a90524be2e4317/packages/core/tools/README.md#L34)、[作用域内可见参数](https://github.com/deepseek-ai/deepseek-harness/blob/687f282e8625c6b8d11ff58211a90524be2e4317/packages/core/tools/src/index.ts#L1268)、[执行前检查](https://github.com/deepseek-ai/deepseek-harness/blob/687f282e8625c6b8d11ff58211a90524be2e4317/packages/core/tools/src/index.ts#L1527)和[返回值校验](https://github.com/deepseek-ai/deepseek-harness/blob/687f282e8625c6b8d11ff58211a90524be2e4317/packages/core/tools/src/index.ts#L1840) | 给模型可用能力及参数定义，程序独立检查权限和结果，失败时保留原因。 | 参数合法不能证明模型保留了用户的全部条件。仍需检查原文约束和证据。 |
| RAGFlow [表格字段映射](https://github.com/infiniflow/ragflow/blob/641b319647a8c9f8f2de2f448b723480d6a061d3/rag/app/table.py#L459)、[查询分派](https://github.com/infiniflow/ragflow/blob/641b319647a8c9f8f2de2f448b723480d6a061d3/api/db/services/dialog_service.py#L514)和[结构化查询](https://github.com/infiniflow/ragflow/blob/641b319647a8c9f8f2de2f448b723480d6a061d3/api/db/services/dialog_service.py#L952) | 用字段含义约束查询，再由执行器计算。 | 该路径针对知识库表格。用户在 [#16603](https://github.com/infiniflow/ragflow/issues/16603) 反馈有字段映射时普通问答也会触发 SQL。单附件场景应同时满足核算意图和表型要求，沿用限定公式，不接入模型生成的 SQL。 |

### 最小改进建议

1. 在原 Supervisor 语义理解中区分要算的指标、时间、比较、筛选、排除和输出要求，保留有业务影响的原文片段。可借鉴项目内 [SemanticPlanCandidate](../../../apps/api/app/domain/analytics/semantic_fallback.py#L17) 与 [AnalyticsPlanner](../../../apps/api/app/domain/analytics/planner.py#L292) 的候选校验分工。该实现属于另一条业务能力，不能直接把附件送到数据库规划器。
2. 服务端独立检查原问中的数字、否定、范围、单位、来源和候选是否一致。明确遗漏或无法确认会影响结果的条件时，说明缺口或澄清，禁止默算整表。经已有链路取得获准证据后复用[列名、版本和完整性检查](../../../apps/api/app/application/analysis/attachment_sales_report.py#L69)及现有公式。路由不提前读取文件。
3. 冻结候选后分开验收。只变礼貌用语和语序，核算范围、数字和来源应一致。只变金额或换版，结果和引用应随新文件变化。加排除条件、缺月或改单位，必须保留限制。普通文档摘要不应因为上传了 CSV 自动进入核算。分别检查原始模型候选、实际路由、执行证据、核算与交付，记录首次偏离。
