# 知识问答路由与指定文件核验

2026-12-16 · `codex/supervisor-delivery-b` · `e7662586` 加当前工作区

**结论**　已修复把资料中的报告当成交付请求、把工龄和资料标题当成业务年份的问题。部分明确指定资料但未写全文件名的问法会先请求补全。尚未重新请求真实服务，首轮业务题成绩保持原记录。

## 诊断和隔离复核

核对本机业务批次 `20261216-094227-26c547` 的结果、关联运行状态及只读数据库中的待澄清状态、发布清单和审核记录。只在本地代入已保存的问题或语义候选，未复制原始状态和授权信息。

| 题目 | 原因及复核结果 |
| --- | --- |
| X03、X04、X07 | 原记录均要求 `report_scope`。[报告识别](../../../apps/api/app/domain/query_routing/lf_metric_intent.py#L154) 区分标题、报告日期、报告中的内容和生成指令。代入原问题后三题均未请求报告。真实报告和经营会交付仍有正例。 |
| R03、X06、X01、K05 | R03 将累计工龄和休假时长标为时间条件，X06 将工龄解析为 2010 年，X01 从标题提取 2024 年。[条件解析](../../../apps/api/app/domain/agent_run/resolver.py#L610) 复核原文后，前三题的时间范围和缺项均为空。以当日为基准启用相对日期解析时，K05 保留“截至今天”，不采用标题中的年份。R03、K05 原候选仍要求业务时效证明。 |
| K03、K04、R05、X01 | 上述四个已保存候选命中[明确文件来源条件](../../../apps/api/app/domain/agent_run/resolver.py#L538)，复用[逐主体授权](../../../apps/api/app/application/access/authorized_scope_service.py#L115)及 V5 澄清。[合成回归](../../../apps/api/app/tests/test_multi_goal_route_entry_v1.py#L429) 验证首问没有执行授权，补全文件名后只绑定一份获准文档，保留原问题和交付意图。普通作品与制度名称不单独触发。 |
| R04、X08 | 两题都缺完整文件名，既有澄清符合[精确名称合同](../../api/multi_goal_routing_v1.md#L71)。本批清单中的文件名均带后缀，不凭去后缀后的唯一结果签发授权。 |
| X02、X05 | 首批实际分别选择 pdf、xlsx，预期为 PP、policy-v2。[普通聊天](../../../apps/api/app/application/query_routing/query_envelope_service.py#L217) 不把客户端指定的库当作授权。预期发布清单未见对应主题审核，文件名也未逐字包含这两个主体。需在正确的库复核原文或已有审核依据，当前不能认定主体已获证明。 |

[完整文件名控制组](../../../apps/api/app/tests/test_knowledge_content_topic_match.py#L158) 使用合成资料。单份 XLSX 的型号问答和两份 DOCX 的属性问答都经授权节选检索，证据充分。未审核业务日期的全量规格清单仍被阻止。测试覆盖授权、检索和证据判定，不证明真实文档的召回、数值或最终答案正确。此次未改精确名称匹配、时效准入、代理或配置。

## 复验

本地 `.tmp/verification/routing/` 下，初始 `569562` 有 9 项失败，修复后 `7cde9d` 的八个测试文件共 336 项通过。另两个文件 `9ebc83` 共 51 项通过，有一处既有合成夹具序列化警告。调整标题处理后，`75d49f` 复跑其中 15 项均通过。七个涉及的 Python 文件通过 Ruff `E9,F` 和 `git diff --check`。从仓库根目录可仅用合成夹具复验。

```powershell
Set-Location apps/api
$dest = Join-Path "../../.tmp/verification/routing" ([guid]::NewGuid().ToString("N").Substring(0,6))
New-Item -ItemType Directory -Path $dest | Out-Null
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -o addopts= -q --basetemp (Join-Path $dest "t") --junitxml (Join-Path $dest "r.xml") --tb=short app/tests/test_report_interaction_intent.py app/tests/test_semantic_task_context.py app/tests/test_understanding_resolver.py app/tests/test_goal_routing_service.py app/tests/test_report_period_selection_v2.py app/tests/test_governed_reporting_config.py app/tests/test_multi_goal_document_identity.py app/tests/test_multi_goal_document_authorization.py app/tests/test_multi_goal_route_entry_v1.py app/tests/test_knowledge_content_topic_match.py
```
