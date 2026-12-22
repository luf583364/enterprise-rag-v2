# 文档事实问答的自适应交付验证

在 `e7662586` 及工作区现有变更上，检查文档定点查询和逐主体事实问答的交付。代码路径见[分析核验](../../../apps/api/app/application/analysis/document_lookup.py)、[主体呈现](../../../apps/api/app/application/delivery/goal_delivery_projection.py)和[表格分组](../../../apps/api/app/application/delivery/knowledge_answer_blocks.py)。

## 修前问题与修复边界

修前 12 个新增合成用例失败，26 个通过。不同文件的同名表头可被合并，明确要求文字时仍然返回表格，多主体问答把多段内容压进单元格，定点查询还可能接受冲突的行标识、表标题或重复指标。对完整单元格的复核另有一个防护用例，特意用 12 去匹配 120。此前复核使用子串判断，未发现真实运行把 120 改为 12 的证据。

本批在原有 Analysis 和 Delivery 内调整。没有新增模型、跨层字段或第二条编排链。复合请求保留签名正文及哈希，展示时从已核验结论生成阅读副本。相同输入下，文字与结构化表格使用相同的分组决定。规则见[交付合同](../../api/answer_view_model_v1.md)。

## 保存结果的离线重排

使用[原稳定性测试](2026-12-16-knowledge-stability.md)中 39 份已保存正文和另一次测试中的 1 份公司关系回答。由正文、引用顺序和可用的文件及表标识重建测试投影，使用替代的内部 ID。复合表格中压平的标题按可见标题还原为段落，表格逐行还原。原始 Analysis 请求与签名投影未用于这次回放。

| 内容 | 份数 | 核对结果 |
| --- | ---: | --- |
| X01 公司简介 | 9 | 简答保留原文，成立年份、总部和注册地均在 |
| X02 参数对照 | 10 | 同一张表两行，列与原文顺序不变，两行分别绑定对应引用 |
| X03 周报指标 | 10 | 日期和两个指标按原顺序分三点，各自保留依据 |
| X04 开工率差值 | 10 | 计算结论与两处引用不变，“百分点”没有触发分点指令 |
| K01 公司关系 | 1 | 两个主体分节，共同时效说明出现一次，保留双方表述和依据 |

40 份均检查引用编号顺序、原文或表格值、时效说明和 AnswerView 序列化往返。X01 至 X04 每题各只有一种重排正文。K01 仅有一份，不能据此判断重复提问的稳定性。原测试有一次模型拒绝未形成回答，仍保留在原测试记录中。

## 复查方法与未验证项

最终分三组执行后端及跨模块定向测试，分别通过 129、107、98 项，共 334 项。多主体测试里用字典构造篡改样本时出现一条 Pydantic 序列化警告。早先在 Windows 沙箱默认长路径写临时状态文件时有 16 项失败，改用独立短目录后该文件 25 项全部通过，最终组合也已覆盖。前端用 Vitest 检查 AnswerViewRenderer、DeliveryBlocks 和 blockRegistry，61 项通过。涉及的八个 Python 文件通过 Ruff 检查。未跑全量 CI。

在 `apps/api` 下执行以下隔离测试可复查核心行为。Windows 临时目录过长时使用工作区下独立短目录。测试使用合成夹具，不需要真实账号或模型。

```powershell
$base = Join-Path (Get-Location) ('../../.tmp/verification/adapt/' + [guid]::NewGuid().ToString('N').Substring(0,8))
New-Item -ItemType Directory -Path $base | Out-Null
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider --basetemp "$base/pt" app/tests/test_document_lookup.py app/tests/test_knowledge_answer_blocks.py app/tests/test_subject_clarification.py::test_fact_partial_multiple_goals_share_admission_and_fail_closed
```

验证范围不含真实模型重新生成、知识库重新发布、OCR 或服务重启。不同主体对同一事实的近义表述分别保留，跨主体语义去重需要额外证明事实、范围、条件与引用等价。旧引用同时缺少文件和表定位时只能沿用原有结构条件，无法确认是否同一原表。
