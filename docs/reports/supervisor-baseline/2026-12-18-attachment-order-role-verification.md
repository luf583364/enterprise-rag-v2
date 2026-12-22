# 单附件整月核算的分段标注验证

2026-12-18 · 结论为未达标。第二轮 20 道应核算题中，5 道绑定了正确的核算条件。10 道不应整表核算的题均未进入专项。样本量有限，普通附件回答的准确性未测。

## 结果与口径

两轮使用相同的 24 道封存迁移题和 6 道合成对照。迁移题含 16 道正例和 8 道反例，对照含 4 道正例和 2 道反例。以期间、截止月、比较基准、金额单位和范围全部一致为命中。退回普通分析、拒绝和追问都不计入正例命中。反例仅检查是否错误进入整表核算。

| 验证 | 迁移正例 | 对照正例 | 反例误入 | 新外部请求 |
| --- | ---: | ---: | ---: | ---: |
| 第一轮实际响应，模型抄写分段 | 2/16 | 1/4 | 0/10 | 36 |
| 修正严格解析路径后回放第一轮 | 4/16 | 2/4 | 0/10 | 0 |
| 第二轮实际响应，服务器切分 | 4/16 | 1/4 | 0/10 | 40 |
| 最终本地代码回放第二轮 | 4/16 | 1/4 | 0/10 | 0 |

第一轮有 30 次初判和 6 次复核。第二轮有 30 次初判、7 次格式纠错、3 次复核。每题至多两次，合计 76/96 次。没有再使用余额。两轮同一已发布语义模型 `deepseek-flash`，发布标识前缀 `f0121fde`。语义路由中位耗时分别约 3.39 秒和 2.36 秒，调用组合不同，不能推断完整问答提速。两次实测使用的代码与提示有多处不同，只能描述观察结果。

第二轮 5 道命中题分别用两份本地合成 CSV 回放。10 次均核对了合计、适用的比较值与方向、区间外干扰行及交付引用。未测普通附件路径的最终答案，也未进行用户业务题、稳定性验收或全仓 CI。

## 定位

1. 第一轮迁移正例中有 6 份原始候选带空分段。第二轮同一组 16 份原始候选都给出了与分段数量一致的标签。数量一致仍可能选错来源、错标语义或不符合目标合同。
2. 第二轮 15 道未命中的正例中，6 道声称有筛选却找不到任何条件标签，4 道走向独立业务统计或比较后被拒，2 道的全量声明与片段标注无法形成有效候选，2 道在复核前因无法排除未绑定的条件而追问，1 道未通过程序的业务条件核对。3 道实际进入独立语义复核的正例全部命中。
3. 同样的无依据筛选也出现在 2 道反例中，因此禁止自动改成全量。仅在本地隔离诊断中，假设两轮都改判全量且其他标签不变，6 道正例只有 1 道能核算。其余 5 道分别卡在原文限制检查 2 道、来源片段核验 1 道、请求措辞与可能的筛选无法区分 1 道、标签绑定 1 道。未用该假设结果计分、读表或修改运行决策。
4. 以相同的合成措辞组合替身压力测试，两组分别命中 27/72 和 36/90，刻意把限制误标为请求的组合误入分别为 0/72、0/60，另有 0/32 个模糊对象误入。变体有关联，不能当作独立用户样本。程序对陌生请求措辞仍偏保守。

## 实施边界

- [分段与复核](../../../apps/api/app/domain/query_routing/attachment_order_question.py)沿用原始输入，按受支持的业务操作数边界切分，保留标点与未知修饰语。两个模型调用都只能给分段贴标签。旧候选与回放格式兼容。严格路径保留独立可证的计算。依赖语义的未决请求必须在两次独立判断中逐段一致，并通过程序核验。
- [语义提示](../../../apps/api/app/domain/query_routing/semantic_task_context.py)与[独立复核入口](../../../apps/api/app/domain/context/rewriter.py)共用标注定义，复核不接收首轮结果、历史、文件名或数据行。纠错和复核共享一次剩余机会。[路由](../../../apps/api/app/application/query_routing/goal_routing_service.py)在核对单附件授权与原问后才绑定，歧义通过[现有追问服务](../../../apps/api/app/application/query_routing/route_clarification_service.py)处理。
- 第二轮之后仅做了本地修订。先选来源、再标注片段，最后判断指定期间内是否还有行筛选。声称筛选却无法指出原文时转为追问。回放中 6 道正例和 2 道反例从普通路径变成追问，正确核算数不变。**更新后的提示尚未用真实模型验证。**
- 没有为题号、文件名或单一问法加匹配。未重启、未改系统代理、权限、知识库发布或 OCR。沿用原开关，可关闭专项。回退读者前按 [RoutePlan 合同](../../api/route_plan_v1.md#optional-order-calculation-intent)排空新计划，或从获授权原问重建，保留原始记录。

## 证据

基线 `e7662586` 加本地未提交改动。使用项目 Python，当前进程直连，原测试账号，经项目模型授权链和受控 HTTP 客户端发送合成问题及提示。路由使用合成附件环境。首轮与第二轮均为真实语义调用加本地计算验证，没有对运行中后端进行端到端测试。

- 本地证据位于 `.tmp/verification/s2/`，不发布原始响应。首轮见 `dual-1731/`，第二轮见 `roles-1218-0855/`。逐题指纹和请求数由 `verify_live.py 30` 校验。实测版 `grade.py csv` 校验请求提示哈希、路由状态和投影，结果见 `graded_csv.json`。最终版 `offline_replay.py csv` 记录提示差异并验证原投影，见 `offline_csv.json`。原始与最终文件哈希分列 `sources.json`、`local_sources.json`。
- 第二轮调用版本与最终本地版本的 SHA-256 前 12 位分别为 `attachment_order_question.py` 的 `2e87b8291225` 和 `054cf1770dc6`、`semantic_task_context.py` 的 `ae099646697d` 和 `3dac8deecfbd`、`rewriter.py` 的 `713dfad9cb74` 和 `a05ab0344689`。
- `1633bd16` 记录首次 17 项失败，`ff30243e` 记录兼容回归，`ffc12f85` 记录句尾和其他位置的未绑定筛选被误放行，`2a611664` 记录实测后新增的 7 项失败。实测前 `d3449e01/results.xml` 1,319 项通过，最终 `7429e0f0/results.xml` 1,326 项通过，均无跳过。七个 Python 文件通过 Ruff 检查。分段模块和对应测试通过 Ruff 格式检查。
- 使用 `scripts/evaluation/run_attachment_generalization.py` 的 `score` 读取三套指纹固定的无模型基线，unseen、monthly、transfer 依次为 12/12、14/14、3/16，各组误入 0/8。迁移集仍有 13 道未命中。

在 `apps/api` 下通过项目虚拟环境执行回归，临时目录指向独立验证目录。

```powershell
$cases = 'attachment_order_calculation attachment_order_generalization semantic_understander_factory_v1 query_understanding_prompt_v1 attachment_followup attachment_sales_report goal_routing_service multi_goal_understanding_contract p6_attachment_single_goal_recovery p6_attachment_chat_recovery route_plan_validator route_plan_contract semantic_task_context attachment_full_text_primary_runtime compact_date_range relative_time_v1 routing_flexible_metrics routing_intent_time_regression attachment_semantic_projection route_clarification_resume route_clarification_diagnostics minimal_clarification_v1'.Split(' ') | ForEach-Object { "app/tests/test_$_.py" }
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider --tb=short -q $cases
```

下一步优先把来源选择与期间内行筛选分开衡量，保留未见措辞和真实筛选的成对对照。现有证据不支持放宽筛选保护或进入正式业务验收。
