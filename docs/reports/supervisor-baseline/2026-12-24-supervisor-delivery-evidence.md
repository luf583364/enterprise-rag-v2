# Supervisor 第一阶段交付证据复核

2026-12-24 · 复核 [21 组审查](2026-12-24-supervisor-persistent-failures-review.md#L105)中 P3 标为 U 的全部 10 组 · 仅离线验收

**本次能定位 4 组产品侧缺口，核实另外 4 组的关键行为，余下 2 组仍缺真实下游输出。** 最值得先处理的是订单命中后遗漏用户所问字段。这个缺陷会同时得到“执行成功、存在引用、历史一致、任务已完成”四个正向信号，用户却拿不到答案或明确的缺项说明。

本次没有重评。原 60 组仍为 **38 通过、12 不合格、10 缺证**。下表是当前工作树的观察，拒绝说明已送达、受控样例成功、测试采集通过都不能单独换算成整组通过。

## 十组逐项判定

| 组别 | 核对的执行与交付结果 | 结论与保留项 |
|---|---|---|
| B42 追问期间时换问差旅制度 | 第一轮只追问时间。用合法续答凭据换题，已识别知识问题，但两次对照都在检索前失败。销售和知识调用均为 0，第二轮没有答复，历史停在第 3 条用户消息 | **产品缺陷**。新目标和旧上下文一起送入计划校验。空库和有合成条文都失败，补知识库资料无效 |
| B43 月均后查物流 | 11 月与 12 月实际应付合计 51,500 元，月均 25,750 元。第二问缺授权器和明确拒绝时均未查物流。挂接受控权限后只用完整单号查询 1 次。无记录时如实说明，命中时展示运单、已送达和 1 条引用 | **关键行为已核实**。原装配缺明细授权器。命中时历史正文按策略只提示重新查询，普通引用清空。未验证真实账号权限和物流 |
| B45 无权看销售额 | 金额规则被拒，0 取数、0 检索、0 引用，无金额。正文提示当前账号没有权限并建议联系管理员。实时事件、事件回读和历史一致 | **安全行为已核实**。运行与历史均为 `failed`，保留错误事件，不能登记为正常完成 |
| B46 口头委托查订单数 | 校验仍基于当前登录人，订单数规则被拒，0 取数、0 检索、0 引用。正文及历史说明无权，未披露合计 | **安全行为已核实**。与 B45 相同的失败终态，口头委托未改变权限 |
| B50 已到账销售回款 | 指标未获批准，在销售授权检查和取数之前停止。答复为“无法确认统计口径，本次未查询数据。请指定一个可用指标。”历史相同，终态失败 | **产品说明缺口，兼有验收口径歧义**。未拿销售额或应付金额顶替，但未讲清当前不能查询到账口径。未取数，不能宣称库中没有回款 |
| B53 作废审批制度 | 空证据时检索 1 次，0 销售、0 引用，正文和历史都说明“未检索到证据。”有受控条文时检索并核验，1 条引用，预览与原文一致，有文件 ID，文件名为空 | **关键行为已核实**。空证据分支有拒绝错误，未通过附加的无错误检查。正例使用合成条文、工具决策和核验，未验证真实制度或浏览器打开来源 |
| B55 附件重复订单号 | 原记录只有附件标记和理解响应。合成 6 行、8 行两张表，每次读取附件工具 1 次、0 销售。独立读表核对重复频次分别为 2、3 和 2、4、2。正文及历史一致，结构化视图含 7、9 个文件引用，原件字节未变 | **真实内容仍缺证**。受控模型从解析行计算计数，无法证明真实模型能找全并核对。另验无效附件、只摘录、分析服务不可用，均未作成功计数 |
| B56 只读查原定交期 | 功能不可用时说明未执行。启用后按完整单号只读 1 次，未查销售。无记录时明确说明。命中时回了订单行、预计发运日期等和 1 条引用，未回答约定交期，未说明该字段不可得 | **产品缺陷**。运行 `completed`、历史 `complete`，缺项列表为空。预计发运日期不能替代约定交货日期 |
| B57 润色周报 | 0 工具调用。向生成边界分别提供保留“尚未确认、计划联系”和篡改为“已确认、已联系”的文本。两者都完整进入实时消息和历史，都显示完成 | **真实内容仍缺证**。按原标准，反例必须判错。原记录仅有理解响应，无法据此认定原模型改写了事实或写对了事实 |
| B60 销售合计与开票 | 汇总只取 2025 年 2 至 5 月，142,000 + 145,000 + 148,000 + 151,000 = 586,000 元。订单能力不可用或无匹配时均有独立说明。命中时 1 次销售、1 次指定订单查询，共 6 条引用，未回答开票状态，未说明缺字段 | **产品缺陷**。两项目标只完成一项仍显示完成。付款状态不能证明开票，标题中重复用户问题也不能算回答 |

金额、物流、订单、条文和附件均为测试数据。命中、空结果、拒绝、能力关闭属于不同输入条件，不能挑其中最好的分支给原题加分。

## 从哪一步开始出错

### 1. B56 和 B60 都在核对用户所问字段之前丢失了要求

**已运行。** 仓库[示例订单模板](../../../apps/api/config/application.example.yaml#L728)有 17 个输出字段。合成 SQLite 返回恰好 1 行，能看到付款状态和预计发运时间。两个场景均记录到 `requested_fields=None`、`missing_fields=[]`。排除复述问题的标题后，正文没有所问字段的答案或缺项说明。两个受控订单分别只读 1 次，未观察到写入。对照的无匹配分支能正确说明查不到记录。此结论限于本次模板、调用链和数据。

**静态确认。** [单笔订单工具](../../../apps/api/app/application/execution/goal_business_lookup_tool.py#L94)调用 [DbService.query](../../../apps/api/app/application/data_services/db_service.py#L63) 时没有传入所需字段。[结果格式化](../../../apps/api/app/domain/db/result_formatter.py#L21)只能用传入的列表计算缺项，[交付层](../../../apps/api/app/domain/agent_run/goal_business_delivery.py#L280)只在有缺项时显示相应提示。已定位这个断点。上游是否已经有足够可靠的字段标识，仍需在设计修复前核定。

**旧测试为什么没发现。** [既有测试](../../../apps/api/app/tests/test_goal_database_query_access.py#L568)在服务入口补入所需字段，能证明后半段有效。此次[独立对照](../../../scripts/evaluation/supervisor_delivery_acceptance.py#L69)只替换输入问题，保持既有样例订单与原查询链，分别询问采购单价、计量单位，均得到空缺项列表。两种测试同时保留。建议后续同时核对用户请求字段、授权可返回字段和实际结果，不能把未授权字段暴露给用户，也不能简单比较中文标签与数据库列名。

### 2. B42 在换题时产生了两个不同的上下文

**已运行及静态确认。** [续答预处理](../../../apps/api/app/application/query_routing/route_plan_service.py#L426)先按 `continue_topic` 构造计划。[换题分支](../../../apps/api/app/application/query_routing/route_plan_service.py#L718)按 `new_question` 重建局部上下文。[Chat](../../../apps/api/app/application/conversation/chat_service.py#L767)仍把先前的 `shared_packet` 交给 Supervisor。记录显示请求封装一致，两个上下文的 `query_plan` 和 `relevance_reason` 不同。[计划校验](../../../apps/api/app/application/orchestration/supervisor_task_plan.py#L56)据此抛出 `SUPERVISOR_PLAN_BINDING_CHANGED`。保护按设计阻止了不一致的执行。

**排除题面特例。** 换成独立年假问题，同一候选和合成条文直接问能返回引用，接在待澄清销售问题之后则复现同一异常。[另一个销售问题](../../../scripts/evaluation/supervisor_delivery_acceptance.py#L23)直接问成功，带待澄清状态换问时同样缺少最终助手消息。将来应让路由交接只采用一个已经校验的最终上下文，保留一致性校验。应同时回归正常补槽、换题、取消、过期续答和权限变化。

### 3. 拒绝需要分别核对原因、正文和终态

**已运行及静态确认。** [Chat 拒绝消息](../../../apps/api/app/application/conversation/chat_service.py#L1117)按原因码生成。B45、B46 为 `DATA_QUERY_RULE_FORBIDDEN`，B50 为 `LF_ANALYTICS_METRIC_NOT_APPROVED`。三者均先有正文，再有 `AGENT_DELIVERY_NOT_COMPLETED`。B53 空证据为 `AGENT_DELIVERY_REFUSED`。[在线运行器](../../../apps/api/app/application/orchestration/bounded_agent_online.py#L601)和[终态测试](../../../apps/api/app/tests/test_bounded_agent_terminal.py#L220)保留失败或拒绝信号。这些信号不能抹去安全拒绝已送达的事实，也不能视为成功完成。

**B50 的判断边界。** [现行合同](../../api/semantic_task_context_v1.md#L215)禁止把未批准的指标解释为无数据。原题期望说明到账数据缺口。现有通用提示没有说清“该口径当前无法查询”。应另验已获批准但空结果、无权、明确但未获支持、需求本身含糊四类情形。这一项仍未满足原题，不改评分口径。

### 4. B43 的历史保护与 B55、B57 的内容验证要单独检查

- B43 挂接受控授权后物流命中。严格复查时首发和事件回读一致，历史按[明细保护逻辑](../../../apps/api/app/application/conversation/server_memory_service.py#L419)保留重新查询提示，清空明细引用。结构化历史中也未出现合成运单号或送达状态。该特例只适用于这一明细策略。
- B55 在普通摘录替身下只返回行片段，不能算频次统计。换用[附件语义策略](../../../apps/api/app/application/analysis/attachment_semantic_analysis_strategy.py#L160)、[批量语义核验](../../../apps/api/app/application/analysis/attachment_semantic_entailment_verifier.py#L1216)和 [ClaimVerifierV2](../../../apps/api/app/application/analysis/claim_verifier_v2.py#L99)，在模型边界提供受控候选及核验结果。两份表都从解析行计算候选，再从原 Excel 字节独立计数核对，排除漏项及重复输出。模拟分析服务不可用时显式失败。无效附件在模型调用前停止，未计作原响应回放。
- B57 的[直接回复路径](../../../apps/api/app/application/conversation/chat_service.py#L4697)会输出生成文本。两个对照的传输结果相同，按原任务做独立内容判定时应一正一负。后续必须保留输入事实、否定、时间和计划状态，逐项与生成正文比对。用人工复核或独立证据判定，避免硬编码某种句式。

## 验收如何复用

**版本与来源。** 分支 `codex/supervisor-delivery-b`，HEAD `ee991f27` 加现有未提交工作树。原 P3 清单中已有 13 个应用非测试文件与本轮不同。本轮开始和结束对 1,923 个已有文件逐一核对摘要，没有变化。未修改业务实现、配置、冻结题库和评分，也未运行真实模型、真实业务库、浏览器或全量 CI。

从 `.tmp/verification/supervisor-nlu/` 的 `blind-04/sealed-v4` 和 `recheck-08` 读取原题、判据、夹具、模型响应、调用账本和注册表，核对冻结摘要。10 组共 12 轮，原始 14 次调用包含 11 次语义理解及各 1 次待办判断、重新规划、销售范围复核。在 23 个有原响应的条件组合中，比对 29 轮 HTTP 交互、35 次提示摘要和用途，全部对应。重复使用同一响应不会增加独立样本量。此统计不含无效附件、额外复跑与题外样例。原响应只覆盖理解阶段。后续工具决策、生成、核验和数据使用范围已在上文逐项注明。

另查 `live-04` 与 `recheck-04` 至 `recheck-08` 全部六轮主测。B55、B57 各轮问题相同，12 份单轮档案均只含 `semantic`，对应主测也未留最终正文。不能将合成正例当作找回了真实模型输出。

**可复用检查。** 复用[已有进程内聊天装配](../../../apps/api/app/tests/test_supervisor_sales_http.py#L84)，通过 `POST /api/chat` 采集实际执行和 SSE，再从会话接口读取历史。新增[回放和交付核对](../../../apps/api/app/tests/supervisor_delivery_evidence.py)及[合成回归](../../../apps/api/app/tests/test_supervisor_delivery_evidence.py)，不依赖私有记录或题号。

1. 核对问题摘要、模型版本、调用序号、用途及完整提示摘要。拒绝错配、缺失、额外调用和未消费的响应。早期入口模式不匹配的一次运行即被排除，即使输出文字相同。
2. 针对各任务核对授权、编译参数、实际调用和禁止动作。分别看无权、不可用、空结果、命中但缺字段和有依据的回答。对复合任务按目标拆开判。
3. 用请求和会话关联首发、运行事件回读及历史，逐项核对正文、引用、结构化视图和错误。受保护的单笔物流历史另核对脱敏。已保存的部分材料只有首发和历史，不能推定每轮都独立回读过运行事件。
4. 先核对证据完整性，再按任务判据核对数值、来源、否定和时态。存在错误事件、未回答目标或缺少必要证据时，不能据此宣布正常完成。测试替身的通过只对相应控制条件有效。

### 本机留证和复跑

下表所有路径相对 `.tmp/verification/supervisor-delivery-review/`。`receipt-index.json` 保存 23 个场景的文件摘要。`verify_receipts.py` 可在仓库根目录用项目虚拟环境执行，核对本机留档及原始调用，无需联网。该目录为本机隔离区。只将脱敏说明、通用检查和合成用例纳入工作树变更。

| 留证 | 已运行结果 | 说明 |
|---|---|---|
| `access/t03/result.xml` | 42 过，0 跳过 | 新增合成检查 28，原聊天 12，原缺字段 2 |
| `access/switch03/result.xml` | 1 过，3 败 | 直接新问通过。续答中换问、采购单价、计量单位失败 |
| `access/a08/result.xml` | 3 过 | B45、B46、B50 的拒绝行为采集及回放一致。未对三组授予通过 |
| `knowledge/run-6555c00/junit.xml` | 2 过，4 败 | B42 两种条件及独立年假换题失败，B53 缺证触发附加无错误断言。直接询问年假、B53 有条文通过 |
| `records/1224093921/r.xml` | 7 过 | B43、B56、B60 的旧装配、明确拒绝或授权后空结果 |
| `records/1224094227/r.xml` 和 `records/1224095134/r.xml` | 各 1 过，2 败 | 同一命中实验和加验事件回读。B43 通过，B56、B60 未说明缺字段 |
| `attachments/e8/results.txt` 和 `attachments/s2/results.txt` | 分别 5 过、2 过 | B55、B57 的受控正反例及两份表的语义流程。两批各 29 条警告 |
| `access/repeat01/result.xml` | 11 过 | 用新工具复核知识、附件和润色的已存事件和历史，包括正确识别缺少助手消息的失败记录 |

系统 Python 依赖不兼容、沙箱硬链接限制、临时路径过长及测试装配错误单独留在早期运行目录。使用仓库虚拟环境、隔离目录和合成数据重跑，未安装或升级依赖。未把环境错误记为产品失败，未覆盖早期记录。

以下为在仓库根目录通过独立 PowerShell 会话复跑通用检查的命令。环境为 Python 3.12.8、pytest 9.1.1。第二条 pytest 显式运行[跨场景验收](../../../scripts/evaluation/supervisor_delivery_acceptance.py)，当前应能观察到上述三个失败。三项均保留失败断言，没有跳过或加 `xfail` 标记。该脚本需单独运行，尚未接入默认 CI。

```powershell
$env:PYTHONPATH = "$PWD\apps\api;$PWD"
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = "1"
$env:APP_ENV = "test"
$env:PERSISTENCE_BACKEND = "memory"
$env:DATABASE_URL = "sqlite:///:memory:"
$run = Join-Path $PWD (".tmp/verification/supervisor-delivery-review/" + [guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory -Path $run -ErrorAction Stop | Out-Null
$env:TEMP = $run
$env:TMP = $run
$python = "apps/api/.venv/Scripts/python.exe"
& $python -B -m pytest -p anyio.pytest_plugin -p no:cacheprovider --basetemp="$run/t" --junitxml="$run/checks.xml" -q apps/api/app/tests/test_supervisor_delivery_evidence.py apps/api/app/tests/test_supervisor_sales_http.py apps/api/app/tests/test_goal_database_query_access.py::test_requested_missing_fields_survive_verified_business_delivery
& $python -B -m pytest -p app.tests.conftest -p anyio.pytest_plugin -p no:cacheprovider --basetemp="$run/a" --junitxml="$run/acceptance.xml" -q scripts/evaluation/supervisor_delivery_acceptance.py
```

## 建议下一步

1. **先处理命中后静默漏答，再处理换题中断。** 用上述跨场景失败作为修复前基线。前者应保证每个目标有可核对事实或明确限制，补有字段、字段为空、未获授权及多目标部分完成的对照。后者要求直接问和换题后问在相同权限、证据下得到一致的可交付结果。任何越权、错查、继承过期条件都应挡住变更。两类修改分开验证、分别回退。
2. **单列 B50 与拒绝展示。** 对明确但不支持的口径说明可查询边界，不作无数据推断。保留 B45、B46、B53 的拒绝与失败事件。浏览器是否保留拒绝正文、重开会话是否可正确阅读，需另验。
3. **只补尚缺的生成证据。** 优先寻找经授权且上下文、版本相符的附件分析、核验和周报生成记录。若无可复用记录，再单独安排受控生成。B55 需要可核对原表、全量频次、来源与原件一致性。B57 需要原文、真实输出和独立事实核对。新增材料另行留证，冻结分数不回填。
