# C4 · 合成订单逐笔对账复验

2026-12-16 · 分支 `codex/supervisor-delivery-b` · `e7662586` 加当前工作区 · 对应[计划书 C4 和 F05](../../plans/2026-12-15-supervisor-specialist-roadmap.md#flows)及[双源评审草案](2026-12-15-specialist-acceptance.md)

**两边都是 210 万元，仍有 4 个订单键需要核对。** 已用合成数据验证五种结果、双向覆盖、失效停止和重算。未接入生产工具，F05 正式登记仍为待接入。

## 样本与独立判据

[测试夹具](../../../apps/api/app/tests/test_order_reconciliation.py#L17)将授权范围固定为 2026 年 7 月，附件和模拟系统均按同一订单号逐笔比较。下表使用万元，计算使用人民币整数分。系统侧为合成逐单投影，没有访问企业数据库。

| 订单键 | 附件 | 模拟系统 | 独立预期 |
|---|---:|---:|---|
| S07 | 50 | 50 | 一致，差额 0 |
| S08 | 51 | 50 | 金额不同，附件比系统多 1 |
| S09 | 无 | 110 | 仅系统 |
| S10 | 100 | 无 | 仅附件 |
| S11 | 4、5 | 无 | 重复键，保留两行，不能唯一匹配 |

附件 5 行，系统 3 行。各自按原行加总，用于复核收到的数据。重复键的两笔金额均计入原始控制总额，不认定为两笔有效销售，也不做去重。差异数量按订单键计算。单边、歧义行的差额留空。只有两个来源均出具完整覆盖依据且控制行数和金额一致时，才能判定某个订单只在单边出现。确认覆盖的空集仍保留覆盖依据。

## 代码范围与安全边界

- [输入](../../../apps/api/app/domain/analytics/order_reconciliation.py#L27)沿用 [SalesSelection](../../../apps/api/app/domain/analytics/sales_provider.py#L41) 的来源、版本、期间及金额定义。订单键逐字匹配，拒绝空白及控制字符。合成口径为含税、冲销带符号、金额已确定到分。不同币种、汇率转换、未确定舍入或行项目向订单头汇总均不支持。
- [核对函数](../../../apps/api/app/domain/analytics/order_reconciliation.py#L145)在 Analysis 域内消费两个已准入的逐单投影和独立传入的当前授权投影。主体、会话、请求、运行配置、来源版本、可见范围、联合授权均须匹配，撤权或合并行数超过预算时拒绝输出。按半开期间检查每行，证据 ID 需与双方其他行和覆盖依据互异。只合并相同订单键，重复键优先判歧义。
- [重算](../../../apps/api/app/domain/analytics/order_reconciliation.py#L175)对原始授权投影重新核对，并比较完整结果哈希。顺序变化不影响结果，原行依据、范围或金额变化阻止复用。明细含订单号，不能直接传给知识模型或简报读者。
- [原销售接口](../../api/business_sales_provider_v1.md)只提供月度聚合，不能充当订单明细。现有工作区没有为这项试验新增网络、权限或运行时入口。输入中的授权、联合使用证明、版本和行级覆盖由合成夹具模拟。函数不校验外部签名，不能凭客户端自报的授权标记、摘要或总数准入。真实接入需负责人审核订单字段、唯一键、金额口径及双源使用合同，由受管执行与证据流程提供当前授权、版本、行列策略和独立覆盖回执。
- 核对函数未接入聊天。撤销候选时一并撤销引用它的隔离测试、调查候选与演示脚本，保留既有配置和原数据。下述路由修复可独立保留。

## 单附件误接双源请求

**修复前的缺陷。** 在本地用合成销售 CSV 和模型替身复现[开发题](2026-12-15-business-quality-cases.jsonl) F05、P05。模型报告还有未覆盖需求或返回畸形数据时，既有路径会拒绝。一旦模型把整段文字标成单一附件目标，两题都执行了一次附件读取，各有 8 条附件引用。回复状态为 `partial`，没有宣称完成对账，但只说明数据截至时间未知，漏报了系统订单未核对等核心限制。完整文本跨度不能证明一个来源足够。原生附件直达分支也接受了两题。原始探针批次为 `c4/8cf85d` 和 `c4/f834a3`，首批入库回归 `c4/0253c0` 有 11 项失败、14 项通过。

**修复后。** [Query Routing](../../../apps/api/app/application/query_routing/goal_routing_service.py#L2176) 在原生附件和 V2 候选分支之前检查用户原问题。单附件请求在同一分句明确要求将附件订单与正式系统核对时，沿用 `MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE`。合成 CSV 复跑 `c4/7d034f` 中，两道题各预置三种模型返回，均在调用路由模型前停止，工具执行 0 次，引用为空，聊天显示“当前请求所需的能力尚未就绪，本次未执行。”该回复没有细分缺哪个来源。撤销路由判断将恢复原来的漏报风险。

**覆盖边界。** [路由回归](../../../apps/api/app/tests/test_p6_attachment_single_goal_recovery.py#L189) 包括关闭多目标入口、调换来源顺序、只比附件两列、否定外查、系统导出文件、需求解释和已核明的附件子任务。[聊天回归](../../../apps/api/app/tests/test_p6_attachment_chat_recovery.py#L339) 验证拒绝后没有附件结果或引用，另有原附件加物流组合回归。判断只覆盖明确的双源订单比较，不推断跨句指代、隐含系统来源或任意多目标需求。例如计划书的 P05 短句只说核对销售变化和上传明细，不能由此断言已拦住该短句。未测真实模型、服务或数据，F05 和 P05 均仍待正式接入。

## 运行记录

首轮 C4 的 33 项通过。新增未校验副本的反例后，批次 `c4/276f44` 未阻止篡改币种。原因是 Pydantic 的 `model_copy(update=...)` 可绕过原构造校验。现已在处理恢复的投影时严格复核原输入，覆盖币种和浮点金额。追加一致订单及更改原行依据的回归后，批次 `c4/9bc0ad` 共 58 项通过，0 跳过，其中 C4 35 项、同期 C5 23 项。两个 C4 文件 Ruff 检查与格式均通过。

单附件路由及相邻回归批次 `c4/fceeb4` 共 242 项通过，0 跳过。涉及的三个 Python 文件通过 Ruff `E9,F` 和 `git diff --check`。批次编号对应本机 `.tmp/verification/c4/` 下的运行目录。复验时从仓库根目录执行，只使用合成输入及本地测试配置。

```powershell
Set-Location apps/api
$dest = Join-Path "../../.tmp/verification/c4" ([guid]::NewGuid().ToString("N").Substring(0,6))
New-Item -ItemType Directory -Path $dest | Out-Null
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -o addopts= -q --basetemp (Join-Path $dest "t") --junitxml (Join-Path $dest "r.xml") --tb=short app/tests/test_order_reconciliation.py app/tests/test_sales_investigation.py
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -o addopts= -q --basetemp (Join-Path $dest "rt") --junitxml (Join-Path $dest "routing.xml") --tb=short app/tests/test_p6_attachment_single_goal_recovery.py app/tests/test_p6_attachment_chat_recovery.py app/tests/test_attachment_sales_report.py app/tests/test_goal_routing_service.py app/tests/test_attachment_full_text_primary_runtime.py app/tests/test_attachment_primary_dispatcher.py app/tests/test_attachment_targeted_primary_runtime.py
```
