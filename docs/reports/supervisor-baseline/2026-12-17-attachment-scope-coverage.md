# 2026-12-17 单附件销售额核算的完整条件复核

**泛化验收未通过。** 原有固定迁移集 16 个正例中，3 个进入正确的确定性核算，12 个保留普通附件分析，1 个来源不符。8 个反例无误入。用旧首轮记录回放，新增 3 次可复核机会，未观察到新增核算。复核预算是上限，不能把多一次调用当作用户收益。普通分析的回答正确率、真实新提示表现和延迟均未知。

## 反复修不好的原因

[上批](2026-12-17-attachment-framing-review.md)的独立客套分句测试能通过，固定迁移集却没有题能进入该分支。之前把“客套话识别成功”当作“整项业务请求可以处理”的证据，漏测了入口可达性。根据[旧首轮记录](2026-12-17-attachment-semantic-live.md)逐层回放，原来有 11 个正例和 1 个反例都在未识别文字检查处退出。直接跳过检查也会绕开限定条件。即使两次模型都认为全量，仍可能把地点、对象或新的统计口径当作普通表达。

| 同一批 16 个正例的去向 | 数量 | 判定依据 |
| --- | ---: | --- |
| 原路径已经能够核算 | 3 | 核对期间、单位、比较和计算输入 |
| 没有可用的全量候选 | 2 | 1 个选错来源，1 个范围不确定 |
| 有候选，但复核前仍有风险 | 8 | 3 个有残余风险标记，3 个独立分句无法核清，2 个附加条件无法核销 |
| 能申请完整复核 | 3 | 旧记录没有第二次回复。用本地程序标注原文并复制首轮业务判断的模拟复核中，3 个仍有无法验证的请求片段 |

最后一行的模拟用于找阻断点，未模拟真实模型的独立判断。只看汇总和程序退出位置，未按失败题加词或更改冻结集。保留“没有复核回复”与“模拟回复仍未通过”两组记录，二者不能相加。

## 变更与边界

- [原路由入口](../../../apps/api/app/application/query_routing/goal_routing_service.py#L1097)在单份临时附件授权通过后才允许消耗一次剩余语义机会。沿用原开关、普通附件分析和现有资源控制。首次已用过格式修复、换版、已核算、开关关闭、授权拒绝时不追加请求。
- [复核提示](../../../apps/api/app/domain/context/rewriter.py#L1054)只带原问及固定任务与结构。支持全量复核、旧独立客套分句复核、受限和不确定。复核看不到首轮结论、文件和历史。两次判断可能同错。
- [条件复核](../../../apps/api/app/domain/query_routing/attachment_order_question.py#L294)要求原文能够逐字拼回，按期间、指标、比较、单位、来源和请求措辞区分。程序再次核对原始问句上的业务条件、未决限制、区间长度和比较顺序。仅有引文覆盖无法证明语义正确。对可能是筛选对象的陌生片段保守退出，仍有文字识别依赖。
- [重放](../../../apps/api/app/domain/query_routing/route_plan.py#L94)验证摘要、分段边界并本地重算投影。只向核算传递已核实的条件。旧摘要兼容，未增加跨层事件或新的编排链。见 [RoutePlan 合同](../../api/route_plan_v1.md#optional-order-calculation-intent)。
- 参考了 [DSH 工具执行前检查](https://github.com/deepseek-ai/deepseek-harness/blob/687f282e8625c6b8d11ff58211a90524be2e4317/packages/core/tools/src/index.ts#L1527)、[RAGFlow 语义分类](https://github.com/infiniflow/ragflow/blob/641b319647a8c9f8f2de2f448b723480d6a061d3/agent/component/categorize.py#L60)及 [LangExtract 原文对齐](https://github.com/google/langextract/blob/main/langextract/resolver.py#L186)。本项目金额核算只接受精确引文，未采用模糊匹配。仅对照源码，未实跑参考产品。

## 反向试验和代价

全部为本地替身。每一组内存在同一个模板的组合变体，不能合并估算真实准确率。误入指将带有限定条件的请求送入整表核算。

| 组别 | 正例成功 | 反例误入 | 本机脚本 |
| --- | ---: | ---: | --- |
| 旧版独立分句复核回归 | 16/16 | 0/128 | dual_scope.py |
| 上批开发及迁移表达 | 15/30、21/36 | 0/60、0/72 | shiftcheck.py、review_transfer.py |
| 新版整项复核开发组合 | 3/72 | 0/90 | merged_review.py |
| 第二组表达 | 12/90 | 0/60 | alternate_review.py |
| 动词后附加对象 | 未设正例 | 0/32 | opaque.py |
| 修改措辞保护后新编组合 | 12/72 | 0/72 | fresh_scope.py |

第一轮反例有 18/90 误入，合并到相邻提问后仍有 5/90 误入。另将对象放到请求动词后面，首次有 16/32 误入。修复后这几组均未再观察到误入，同时拒绝了大量正常措辞。保留“我想弄明白”“我想弄清楚”这两个保守退出样本。早期替身漏填显式空条件时整组拒绝，表中为补正测试输入后的结果。最终不能据此声称全量筛选安全或达到 90% 泛化目标。

[可入库测试](../../../apps/api/app/tests/test_attachment_order_generalization.py#L1153)包含两套语义入口、原文缺失或调换、重复标注、比较顺序、分段篡改、受限和超时回退。通过临时 CSV 跑两组完整本地流程，基期同为 6 万元，目标月分别 9 万元与 3 万元，环比核对为 +50.00% 和 -50.00%，核对排除区间外金额、正文、附件引用及复核输入隔离。

## 复核与回退

基于 `codex/supervisor-delivery-b` 的 `e7662586` 加本机已有改动。最终核算路由、RoutePlan、语义适配、泛化测试文件的 SHA-256 前缀依次为 `137AAA00666F7E`、`39B452B1E87137`、`FAE55A2C2DA637`、`356D0BB925D05E`。本机记录根目录为 `.tmp/verification/s2/`。

- `semantic-1533/` 保存上述临时脚本和上批旧提示的真实首轮记录。`previous_candidates.py` 按查询哈希核对后走路由，在第二次请求时模拟不可用。`stub_audit4.py` 用程序生成分段，模拟第二次确认。两者均未外发。旧提示与现有首轮提示不同。
- `715b28e4/` 是无模型基线。用 `scripts/evaluation/run_attachment_generalization.py --cases` 依次复跑 monthly_sales_holdout、sales_transfer_holdout 和 sales_unseen 三组附件评测。正例分别为 14/14、3/16、12/12，各组反例均为 0/8 误入。迁移集退出码仍为 1，该脚本不调用复核模型。
- `05e94112/results.xml` 是新复核样例最初失败记录。`3b3c86ec/results.xml` 记录合并分句和区间月数的问题。`cd1ca2da/results.xml` 为重复标注和双比较错序的 5 项失败，`24aa44f9/results.xml` 对应修后定向通过。
- 最终 `589f8296/results.xml` 共 1,208 项通过，含 470 项附件泛化用例，失败、错误、跳过均为 0。4 个 Python 文件的 Ruff 检查通过，核算路由和泛化测试两个文件的格式检查通过。下列命令在 apps/api 下使用项目虚拟环境和隔离的临时目录执行。

```powershell
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider --tb=short -q app/tests/test_attachment_order_calculation.py `
    app/tests/test_attachment_order_generalization.py `
    app/tests/test_semantic_understander_factory_v1.py `
    app/tests/test_query_understanding_prompt_v1.py `
    app/tests/test_attachment_followup.py `
    app/tests/test_attachment_sales_report.py `
    app/tests/test_goal_routing_service.py `
    app/tests/test_multi_goal_understanding_contract.py `
    app/tests/test_p6_attachment_single_goal_recovery.py `
    app/tests/test_p6_attachment_chat_recovery.py `
    app/tests/test_route_plan_validator.py `
    app/tests/test_route_plan_contract.py `
    app/tests/test_semantic_task_context.py `
    app/tests/test_attachment_full_text_primary_runtime.py `
    app/tests/test_compact_date_range.py `
    app/tests/test_relative_time_v1.py `
    app/tests/test_routing_flexible_metrics.py `
    app/tests/test_routing_intent_time_regression.py `
    app/tests/test_attachment_semantic_projection.py
```

本轮未重启服务、调用云端模型、改动权限、代理、数据、知识库发布或 OCR。未做全仓 CI 或正式 30+40 验收。回退可沿用 `attachment_order_calculation_v1` 停用整项核算。单独撤回本次变更前需先处理含分段信息的在途计划，按原授权重新规划，保留已有工作区成果和原始数据。

**下一次判断升级是否有效时**，先记录首轮条件是否正确、复核是否可达、是否取得可校验的分段、最终计算和交付结果。对信息完全相同却既可能表示业务对象又可能只是客套话的输入，应优先考虑向用户澄清，不能用追加同义词或默认整表计算消除拒绝。该交互涉及现有普通附件回退行为，本轮未改。
