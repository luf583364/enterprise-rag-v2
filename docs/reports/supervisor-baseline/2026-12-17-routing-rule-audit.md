# 2026-12-17 规则治理与泛化审计

[执行计划](../../plans/2026-12-17-routing-rule-governance.md) · [原第二阶段](../../plans/2026-12-15-supervisor-specialist-roadmap.md) · [上一批附件验证](2026-12-17-attachment-generalization.md)

**结论**　本批确认两处会改变业务结果的解析缺陷，以及两类可合并的重复判断。已修复并做隔离验证。仍有陌生表达覆盖不足的证据，尤其是无模型候选的迁移题。保留原验收门槛。

## 一、先明确要解决的问题

- 同一业务请求更换措辞后，验证目标是期间、指标、范围、证据归属和计算结论一致。Delivery 可以采用不同布局。改变月份、金额或来源后结果应相应变化。
- 模型给出任务类型和原文候选。程序验证原文、已绑定来源、可执行范围、单位、期间、结果与证据。模型说“全量”不能单独证明没有筛选。
- 模型候选错、程序误解析、资料缺失、核算拒绝和界面问题需要分别计量。专项未命中仍可能走普通回答。本批不推断普通回答是否正确。

## 二、生产代码扫描

基线为 `codex/supervisor-delivery-b` 的 `e7662586` 加已有未提交工作区。复跑命令如下。

```powershell
.\apps\api\.venv\Scripts\python.exe -B scripts/audit/routing_rule_inventory.py
```

[扫描器](../../../scripts/audit/routing_rule_inventory.py) 仅解析 apps/api/app 内 Python 的 AST，排除 tests 和 test_*.py。第一段按路径分组，第二段列出在多个文件直接用作模式参数的相同字符串的哈希与文件名。输出样本保存在本机 `.tmp/verification/s2/26269648/inventory.txt`。

| 目录，节选 | 文件数 | 改前 re 调用点 | 改后 re 调用点 | 改后直接中文比较 |
| --- | ---: | ---: | ---: | ---: |
| domain/context | 26 | 86 | 86 | 10 |
| domain/query_routing | 29 | 79 | 78 | 10 |
| application/query_routing | 16 | 37 | 37 | 1 |
| domain/agent_run | 102 | 42 | 42 | 6 |
| application/orchestration | 36 | 5 | 5 | 1 |
| application/conversation | 13 | 6 | 6 | 6 |
| domain/analytics | 30 | 30 | 30 | 33 |
| application/data_services | 25 | 15 | 14 | 0 |
| domain/retrieval | 21 | 27 | 27 | 1 |
| domain/evidence | 28 | 9 | 9 | 2 |
| application/analysis | 41 | 72 | 71 | 2 |
| application/delivery | 32 | 14 | 14 | 6 |
| 全部扫描文件 | 965 | 611 | 608 | 97 |

直接中文比较统计含中文字符串常量的 in、not in、==、!= 比较节点。模式调用包括编译、搜索、替换和分割等。跨文件重复的直接模式字面量由 21 组降至 20 组。这些指标用于定位，不能等同于语义规则数、运行次数或收益。正则变量的调用、函数别名、提示词、动态拼接和词表无法由重复字面量统计覆盖。目录不等同于五层职责。前端按实际消费点检查，未计入 Python 扫描。

重复项抽查中有空白归一、Markdown 分隔线、标识符和数字格式。外观相同并不足以证明约束应同时演进。与之相反，两条知识分支即使用不同变量名和模式也可能争夺同一次判断。后者需要沿调用关系检验。

## 三、静态核查过的调用关系

以下路径相对于 `apps/api/app/`，行号对应本批工作区。不同开关、恢复状态和入口会选择不同分支。本表说明实际连接和条件，未推断本机运行进程加载了哪一版。

| 位置 | 决策、消费者与处置 |
| --- | --- |
| 聊天入口 | `api/chat.py:952–964` 对解释请求和已解析的控制操作分流。相同的 `requests_requirement_explanation` 在 API、模型可见来源、附件追问、代理和路由共有 6 个调用点。检查对象包括原问、有效问题和是否引用前次输出。保留共享谓词和不同入口的保护 |
| Supervisor | `application/orchestration/bounded_chat_agent.py:1731` 区分已保存计划和新计划。`supervisor_task_plan.py:48,360` 校验当前绑定并获取计划。`application/conversation/chat_service.py:530,659,1295` 复用计划和上下文。未发现这里必须再增加一次模型理解的依据 |
| Query Routing | `application/query_routing/goal_routing_service.py:420,880,1975` 核对单附件、原问、资源排他、业务标识与开关。`domain/query_routing/route_plan.py:93–101` 重验保存的目标，防止操作数被改写。保留重放验证。`domain/agent_run/understanding.py:633,736` 规范双文档候选，`resolver.py:202,451,664` 检查绑定与歧义 |
| Execution、Evidence | `chat_service.py:1584,2006,2212` 执行并组装初始或补充证据。`application/orchestration/attachment_full_text_primary_runtime.py:500,570` 约束计划、授权和证据归属。保留补证后的重新检查。没有跨请求缓存 |
| Analysis | `application/analysis/goal_document_analysis.py:153,428,498,666,683` 按证据、主体、开关和完整性核对结论。`knowledge_agent_exchange.py:444` 可先判断是否已有确定性事实，进入分析仍需验证。附件专项由 `attachment_full_text_primary_runtime.py:296–313` 对照原问和表型后传入核算条件。`attachment_sales_report.py:69,82` 和 `attachment_order_calculation.py:131` 处理表型、行数据和计算 |
| Delivery 与页面 | `chat_service.py:2084,2730` 投影已验证内容。`application/delivery/goal_delivery_projection.py:330,948,1026` 保留局限和引用。`apps/web/src/components/MessageBubble.vue:187` 消费 answerView。未修改事件、引用、展示组件或前端判断 |
| 兼容入口 | `domain/workspace/intent_router.py:23,64,240` 与 `application/data_services/business_service.py:249,254,956` 共享订单模式和报告动作。原生 `domain/db/slots.py:25` 接受的编号前缀与边界不同，保留独立合同 |

## 四、故障与取舍

### 1. 错误候选可以吞掉未知筛选条件

[原文校验](../../../apps/api/app/domain/query_routing/attachment_order_question.py#L226) 原先只要引文里能找到请求词且没有击中排除表，就有机会移除整段。模拟模型把“请给我昆明”当作非业务措辞，给出 all，原文剩下月份和销售额时会生成整月核算目标。修改前 15 组选择条件与两种候选入口均复现。这个实验确认程序会接受错误范围，未证明线上模型曾给出同一错误候选。

现在先保留独立可解析的原问。需要候选时，要求每段引文在原文中唯一、边界独立、无交叠。常规解析器能读懂的请求动作留在原文，其余只允许整段由有限的非业务请求词组成。移除从末尾开始，候选顺序不影响原文位置。删除原先按地域、金额、行业词等逐个排除的黑名单和动词后猜测。未能证明安全时保留原问题，退出专项。业务条件未知时不会仅凭标注执行整表核算。

这里仍有有限词汇约束，陌生客套话可能保守退出，普通模型路径也没有因此自动获得确定性保证。不能用扩大删词范围来解决这个限制。对两种语义入口、筛选、合法措辞组合、顺序、重放与换版的验证见[附件回归](../../../apps/api/app/tests/test_attachment_order_generalization.py)。

### 2. 分项字段问答在 Analysis 又解析了一次动词

[Routing](../../../apps/api/app/domain/query_routing/intent_taxonomy.py#L64) 识别的动词比旧的长度提取器多。两种不同设施乘八种动词形式，原先 6 组在已绑定证据中无法直接提取。原测试只能证明某一种写法可用。现在同一解析函数返回类型和字段，保留旧的分类调用接口。[Analysis](../../../apps/api/app/application/analysis/document_lookup.py#L61) 只检查字段是否为可直接核对的长度、对象是否逐字存在及证据是否唯一。不放宽至任意数字、速度、预测、全文比较或实测认定。没有新增跨层持久字段。两条路径可重新调用同一纯函数，消除的是两套动词解释。

### 3. 首答与补证曾各写一份完整判断

[共用条件](../../../apps/api/app/application/conversation/chat_service.py#L1499) 在每批证据上重新判断开关、批次与逐项状态、目标类别、目录、百分点计算、综合和依赖。该轮的综合开关值也传给分析。原条件相同，属于维护风险，未确认它曾造成同题不同答。不能把界面差异直接归因于此。

### 4. 工作区与兼容业务重复定义编号和报告动作

比较 AST 确认两份模式、标志、动作顺序相同，改为引用工作区领域常量。报告名词和分析词表不同，未将一个入口的业务口径套到另一个入口。兼容业务在真正访问前的授权拒绝保持不变。

## 五、对照参考项目

- DSH 公共快照 `687f282e` 的[可见工具](https://github.com/deepseek-ai/deepseek-harness/blob/687f282e8625c6b8d11ff58211a90524be2e4317/packages/core/tools/src/index.ts#L1268)、[执行前限制](https://github.com/deepseek-ai/deepseek-harness/blob/687f282e8625c6b8d11ff58211a90524be2e4317/packages/core/tools/src/index.ts#L1527)和[输出校验](https://github.com/deepseek-ai/deepseek-harness/blob/687f282e8625c6b8d11ff58211a90524be2e4317/packages/core/tools/src/index.ts#L1840)将模型可选范围、执行约束和返回检查分开。这里复用当前语义候选，程序独立核对原问。仅验证 JSON 结构仍可能丢失限定条件。
- RAGFlow `641b3196` 的[分类组件](https://github.com/infiniflow/ragflow/blob/641b319647a8c9f8f2de2f448b723480d6a061d3/agent/component/categorize.py#L60)把类别描述和示例交给模型。[对话服务](https://github.com/infiniflow/ragflow/blob/641b319647a8c9f8f2de2f448b723480d6a061d3/api/db/services/dialog_service.py#L514)依据知识库字段映射尝试结构化查询。这里保留原先的单附件门槛和核算公式，复用已识别字段。附件不能因为像数据表就取得执行权限。
- 以上基于本地源码阅读。没有运行两个上游产品，也无法推断它们遇到本项目业务原题时的正确率。

## 六、隔离验证与复跑

**第一轮红灯。** 先加反例，后改程序。本机 `.tmp/verification/s2/31b0fa81/results.xml` 共 256 项，23 项失败，分别是 17 个附件反例和 6 个跨层字段提取反例。保留断言。随后另加两段引文排列、重叠、数量歧义、交付条件和兼容编号边界验证。

**补充实验。** 对给定的模拟候选，12 个业务限定 × 6 个请求外壳 × 3 个位置 × 2 个期间，共 432 次，错误进入整表核算 0 次。6 个无业务限定的组合措辞 × 同样位置和期间，36 次核算条件均与原问一致。位置为句首、句末、期间与指标之间。期间为 2028 年 9 月及 2034 年 2 月。含地名、仓库、行业、货品、业务组和运输条件。这是本地内存中的探索检查，未计入 pytest、盲测或模型成绩。可入库用例覆盖同类组合的最小样本。

**原有三组固定对照。** 分别运行 `scripts/evaluation/run_attachment_generalization.py` 默认集与 `--cases tests/evaluation/attachment_sales_transfer_holdout.jsonl`、`--cases tests/evaluation/attachment_sales_unseen.jsonl`。脚本先校验题集哈希，仅测无候选解析。第二组退出码 1，原因是 13 个受支持问法未得到预期条件，未改题集或成功阈值。

| 集合 | 上批匹配 | 本批匹配 | 范围外误入 | 本地目录，文件均为 holdout.json |
| --- | ---: | ---: | ---: | --- |
| 月度 | 14/14 | 14/14 | 0/8 | a9fba2ff |
| 迁移 | 3/16 | 3/16 | 0/8 | 75b54485 |
| 未见题 | 12/12 | 12/12 | 0/8 | 82b5595b |

**定向测试命令。** 从仓库根目录运行，使用项目虚拟环境和已有隔离夹具。按下列分组选文件，保留每组单独结果。示例为可重复运行的 PowerShell 写法。

```powershell
$python = (Resolve-Path '.\apps\api\.venv\Scripts\python.exe').Path
$groups = @(
    'attachment_order_calculation attachment_order_generalization semantic_understander_factory_v1 query_understanding_prompt_v1 attachment_followup attachment_sales_report goal_routing_service multi_goal_understanding_contract p6_attachment_single_goal_recovery p6_attachment_chat_recovery route_plan_validator route_plan_contract semantic_task_context attachment_full_text_primary_runtime'
    'document_lookup document_field_lookup document_point_difference multi_goal_route_entry_v1 supervisor_knowledge_chain supervisor_knowledge_supplement supervisor_task_plan supervisor_supplement_ingress knowledge_agent_materials goal_feedback_knowledge_runtime'
    'workspace_intent_router business_capability_router business_analytics_service legacy_business_authorization_interlock legacy_hybrid_authorization_boundary layer_import_boundaries'
    'attachment_order_generalization document_field_lookup document_point_difference business_capability_router workspace_intent_router'
)
$env:NO_PROXY = '*'
foreach ($group in $groups) {
    $base = Join-Path (Get-Location) ('.tmp/verification/s2/' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $base | Out-Null
    $env:TEMP = $env:TMP = $base
    $files = $group.Split(' ') | ForEach-Object { "app/tests/test_${_}.py" }
    Push-Location apps/api
    try {
        & $python -B -m pytest -p no:cacheprovider --tb=short --junitxml="$base/results.xml" --basetemp "$base/pt" -q @files
        if ($LASTEXITCODE -ne 0) { throw "测试失败 $base" }
    } finally { Pop-Location }
}
```

环境变量仅限测试进程。可在独立 PowerShell 进程中执行上面命令。无外部模型、业务数据、系统代理设置或发布动作。

**结果。** Python 3.12.8。下列编号均相对于 `.tmp/verification/s2/`，详见各目录的 results.xml。前三组文件互不重复，共 1,214 项，通过 1,214，错误、失败、跳过均为 0。

| 顺序 | 覆盖 | 记录 | 通过 |
| --- | --- | --- | ---: |
| 1 | 附件核算、路由、换版、提示入口、重放和回退 | 11b0da98 | 835 |
| 2 | 双文档字段、百分点、目标绑定、Supervisor 首答和补证、恢复、知识问答与交付 | a4dc8666 | 333 |
| 3 | 兼容入口、业务查找和授权、导入边界 | aa69f4d4 | 46 |
| 4 | 各修改点合并后的 5 个文件重跑，已包含在前三组中 | ddb5fcb3 | 289 |

第二组启动后，另两组还在完善附件引文和兼容常量。第四组对最终组合做交叉抽查。未做全库、前端、干净提交 CI 或真实模型验证。Ruff 检查本批 11 个 Python 文件，仅有 `application/conversation/chat_service.py:5153` 的 E731。已用 git show 核对 HEAD 在 `_project_business_handoff` 原有的时间 lambda，未修改这段无关逻辑。未宣称合并门禁通过。

本批工作区 SHA-256 前 16 位用于区分同一提交上的本地改动。

| 文件 | 摘要 |
| --- | --- |
| attachment_order_question.py | 203EF36A9124A7C9 |
| intent_taxonomy.py | B5E4866641803D41 |
| document_lookup.py | 304AC4A2DB89A8D9 |
| chat_service.py | 3B73EDACE2E0641F |
| intent_router.py | 5FDBBAD1611047F6 |
| business_service.py | 76B564EA4864C2C8 |
| routing_rule_inventory.py | F84D494F613C2186 |

## 七、边界、回退与恢复条件

1. 本批停止新增词表或扩充业务范围。下一次先在相同模型、输入和证据条件下分别观察原始候选、路由保留条件、实际证据、计算结果和最终引用。如果相同候选在程序中丢失条件，修校验。如果候选本身漏掉独立要求，先评审现有语义合同，不能靠给原题增加同义词提升分数。
2. 迁移题 3/16 仍是明确风险。真实验收前另由独立人员留出未用于开发的新表达和数据。测试中换对象、换日期、换数值、插入排除条件，并包含不能回答的请求。核对是否错误扩大范围、是否漏答子目标、引用是否支持每项事实。错误全量、越权或无证据交付都要阻止放行。
3. 回退以本批差异为单位。附件可通过已有 attachment_order_calculation_v1 停用确定性专项并核对普通路径。代码回退时同步恢复原引文校验，不能将新候选当成可信参数。双文档解析与调用方一起回退，首答和补证判断成对回退，工作区常量与业务引用一起回退。不得整体覆盖当前并行变更。无迁移、索引或配置变更。
4. 规则治理的隔离任务完成。恢复原阶段前由负责人确认本批差异、候选版本和实测范围，保留冻结评测，按原门槛先业务后稳定性。未重启、未消耗真实问答、未改权限、OCR、知识库发布或业务数据。
