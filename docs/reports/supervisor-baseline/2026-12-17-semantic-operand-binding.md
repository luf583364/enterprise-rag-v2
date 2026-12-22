# 2026-12-17 模型选择核算对象，程序核对原文与证据

[上批审计](2026-12-17-routing-rule-audit.md) · [RoutePlan 核算条件](../../api/route_plan_v1.md) · [回归用例](../../../apps/api/app/tests/test_attachment_order_generalization.py#L529)

本批处理单份人民币逐单 CSV 的既有计算。目标是让同一指标与期间在语序改变后保持一致，让基期和本期颠倒时结果随之改变或退出专项。延续上一批 DSH 对执行边界的检查和 RAGFlow 对已知字段的复用思路，沿用现有五层主链。本次没有新工具、新权限、新模型调用或协议字段。

## 故障证据

- 已复现。基准放在句首时，原程序先取第一个完整月份，把它删去，再辨认比较关系。模型正确标出目标月份也可能无效。两套语义入口、三种期间组合的初始测试均失败。
- 已复现。以较晚月份为基准询问较早月份，原程序可能把后者解析成基期。该方向超出现有同比、环比公式。原测试中“与 2037 年 7 月相比，2037 年 6 月”的反例意外生成了计算条件。没有证据表明线上某个特定用户已收到这样的错误结果。
- 已复现。明确年份的季度简称及半年度已有日历解析器支持，附件入口没有使用。模型提取出有效的时间片段仍无法进入核算。另有同一原问因指标引文包含“合计”而失去已识别的期间。
- 首轮 `.tmp/verification/s2/eb657c37/results.xml` 共 399 项，12 项失败。其中 11 项暴露上述时间问题，另 1 项为测试预期错误。显式连续月份合计即使遇到错误比较候选，也应按原文执行合计。已改为核对原起止月、没有比较和错误提议被丢弃，保留该反例。

## 修改后的判断顺序

1. 两套提示共享 [ORDER_INTENT_GUIDANCE](../../../apps/api/app/domain/query_routing/attachment_order_question.py#L37)。模型从完整原问逐字选取本期或合计区间、指标，提出操作、比较口径、范围和未处理条件。原问保留，旧提示的总调用预算不变。
2. [Routing](../../../apps/api/app/domain/query_routing/attachment_order_question.py#L294) 先在原问题里定位明确基期。首个完整日期属于基期，或有两个明确基期时，模型标出的目标必须逐字唯一、完整落在基期之外，且范围明确为全部。程序独立计算月份距离，1 个月对应环比，12 个月对应同比。重复、未来、错误基期、比较方向不符和未解决筛选都不能据此执行。
3. 超出原有期间文法的明确整季度或半年引文，需要模型标注完整期间，复用 [共享日历解析](../../../apps/api/app/domain/analytics/time_model.py#L499)，不补年份。指标引文可带一个已支持的合计动作，原文仍要独立通过全部业务条件检查。销售额、实际应付、其他指标和筛选没有相互替代。
4. 已能独立确定的条件继续优先。换版不接受模型重写，恢复已存目标时重新验证。关闭专项时沿用普通附件问答。不能确定条件时，退出确定性核算，保留原问。这不保证普通生成路径一定答对。
5. 保持 [Analysis 逐月核对](../../../apps/api/app/application/analysis/attachment_order_calculation.py#L26)、基期金额、方向、缺月、证据和引用规则。两个基期分别计算。Delivery 消费原有分析结果。

## 如何理解测试结果

**同一程序版本下对比有无正确候选。** 这是候选的作用实验。合成输入固定本期、基期和指标，只改变提及顺序。模型由测试替身提供正确候选。未测外部模型的提取成功率，不能将结果作为生产准确率或改版前后提升幅度。

| 本地组合实验 | 结果 |
| --- | ---: |
| 无语义候选，目标、比较口径等条件与对照一致 | 72/216 |
| 正确语义候选，目标、比较口径等条件与对照一致 | 216/216 |
| 增加未支持的业务限定，错误进入整表核算 | 0/1080 |
| 未来基准，错误进入同比或环比 | 0/216 |
| 复跑上批客套话检查，未知选择条件误入 | 0/432 |
| 复跑上批无业务限定的请求，条件一致 | 36/36 |

组合覆盖 2024、2027、2036 年各 12 个月，上一自然月与去年同月，三种语序。限定变体分别加入门店、零售、退款、毛利和美元。颠倒时间的反例分别传入空候选、旧候选、交换本期的候选。这些是开发中构造的检查，未计入冻结评测或 pytest。复跑核心实验可从仓库根目录执行以下 PowerShell 命令。

```powershell
$py = '.\apps\api\.venv\Scripts\python.exe'
$OutputEncoding = [Text.UTF8Encoding]::new($false)
$env:PYTHONPATH="apps/api"
@'
from datetime import date,timedelta
from app.domain.query_routing.attachment_order_question import attachment_order_question as parse,OrderIntentProposal
from collections import Counter
c=Counter()
def label(month):
 return f"{month.year}年{month.month}月"
for year in (2024,2027,2036):
 for index in range(1,13):
  target=date(year,index,1);period=label(target)
  for baseline,basis in [((target-timedelta(days=1)).replace(day=1),"环比"),(target.replace(year=year-1),"同比")]:
   ref=label(baseline)
   hint=OrderIntentProposal(period=period,metric='销售金额',operation='compare',comparisons=(basis,),row_scope='all')
   control=parse(period+"销售金额"+basis).calculation_terms()
   for q in (f"与{ref}相比，{period}销售金额变化多少", f"销售金额，相比{ref}，{period}差额", f"{period}销售金额跟{ref}比较，差额"):
    actual=parse(q,proposal=hint)
    c["same_terms"]+=int(actual is not None and actual.calculation_terms()==control)
    c["no_hint"]+=int(parse(q) is not None)
    c["supported"]+=1
    for extra in ['，按门店','，仅限零售','，不含退款','，另算毛利','，单位美元']:
     c["false_accept"]+=int(parse(q+extra,proposal=hint) is not None)
     c["negative"]+=1
   reversed_query=f"与{period}相比，{ref}销售金额变化多少"
   for candidate in (None,hint,hint.model_copy(update={"period":ref})):
    c["future_accepted"]+=int(parse(reversed_query,proposal=candidate) is not None)
    c["future"]+=1
print(dict(c))
assert c["supported"]==c["same_terms"] and not c["false_accept"] and not c["future_accepted"]
'@ | & $py -B -
```

**合成聊天链路。** 固定上月 5 万元、去年同月 1 万元，只改变本期为 2 万或 11 万元。分别验证环比减少 3 万或增加 6 万、同比增加 1 万或 10 万，排除区间外 88 万元，核对附件引用。半年合计检查完整 6 万元和缺一个月只给 5 万元小计，验证缺月提示。

**固定题集。** 沿用 [受哈希保护的脚本](../../../scripts/evaluation/run_attachment_generalization.py)，未查阅迁移题的题面。三组均无模型候选，正例依次为 14/14、3/16、12/12，反例均为 0/8 误入。第二组退出码仍为 1。记录位于 `.tmp/verification/s2/` 下的 259964cb、d1b5848e、2b21b5c5。原先未覆盖的措辞依然需要独立验证。模型提议和无候选回退应分开计量。

## 验证范围与回退

工作区为 `codex/supervisor-delivery-b`，HEAD 为 `e7662586`，含此前未提交变更。Python 3.12.8，本批实际工作文件 SHA-256 前 16 位如下。

| 文件 | 摘要 |
| --- | --- |
| attachment_order_question.py | 8B67CD4F0DFD20C6 |
| time_model.py | 9E392F0152330565 |
| test_attachment_order_generalization.py | 913B4265685016DA |
| route_plan_v1.md | 74BA6BBEC0299C42 |

最终运行 18 个文件，1,002 项通过，失败、错误和跳过均为 0，其中附件泛化文件 267 项。记录见 `.tmp/verification/s2/d1959c0a/results.xml`。三个修改过的 Python 文件通过 Ruff 检查。未运行全仓 CI。

从仓库根目录使用项目隔离夹具复跑。测试中使用合成数据和模型替身。

```powershell
$base = Join-Path (Get-Location) ('.tmp/verification/s2/' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $base | Out-Null
$env:TEMP = $env:TMP = $base
$env:NO_PROXY = '*'
$names = 'attachment_order_calculation attachment_order_generalization semantic_understander_factory_v1 query_understanding_prompt_v1 attachment_followup attachment_sales_report goal_routing_service multi_goal_understanding_contract p6_attachment_single_goal_recovery p6_attachment_chat_recovery route_plan_validator route_plan_contract semantic_task_context attachment_full_text_primary_runtime compact_date_range relative_time_v1 routing_flexible_metrics routing_intent_time_regression'
$files = $names.Split(' ') | ForEach-Object { "app/tests/test_${_}.py" }
Push-Location apps/api
try {
    & .\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider --tb=short --junitxml="$base/results.xml" --basetemp "$base/pt" -q @files
} finally { Pop-Location }
```

关闭 `attachment_order_calculation_v1` 可停用专项，仍须按原配置和发布流程操作。代码回退应同步核对两套共享提示、期间角色校验、日历辅助函数和测试，保留既有并行修改。旧数据无迁移。对旧逻辑曾经颠倒主次月份的历史目标，重放可能因不一致被拒绝，不可原样信任其结果。

没有改动真实服务、模型配置、OCR、代理、权限、数据库或冻结评测。尚未测真实模型的语义提取、生产耗时、知识库其他问法或全系统稳定性。下一轮要在实际语义入口对照模型原始候选与程序解析第一处偏差。原 30 次业务、40 次稳定性仍保留原阶段门槛。
