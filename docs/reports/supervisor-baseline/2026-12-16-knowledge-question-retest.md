# PP 知识库原题复测

2026-12-16，基于 `e7662586` 及当前工作区改动。对照[恢复发布后的首次测试](2026-12-16-knowledge-release-recovery.md)，复测 X01 至 X04。四题各用独立会话，问题与首次保存的问题和冻结题库逐字相同。未补写文件名，未替换用户问题。

更正：回读保存请求后确认，本批脚本按预期库发送了 `resource_scope_mode=scoped` 和 `resource_ids=["PP"]`，仅证明指定范围内的表现。自动选库的独立验收见[稳定性复测](2026-12-16-knowledge-stability.md)。

## 结果

四题的核心事实与原件一致，历史回答与流式正文一致，七条引用均能关联到本次执行与活动原件。四题仍为部分交付，自动初筛为需复核。业务日期未经审核，只能引用指定资料的内容，不能确认现行事实。未填写人工结论。

| 原题 | 修复前 | 本次核对 | 来源 |
| --- | --- | --- | --- |
| X01 | 要求补全文件名 | 成立年份、总部与注册地一致 | D06 公司简介及联系信息，两条引用 |
| X02 | 取回六段仍拒答 | 两个牌号的三列指标分别对应原表，未补写 MFR 单位 | D06 第 12 段后的首张表，两条行引用 |
| X03 | 要求版本依据 | 首页日期与两项开工率一致，未将文件名尾号作为报告日期 | D07 第 1 页，一条引用 |
| X04 | 要求补全第一份文件名 | 按两份周报的原顺序复算，后者高 1.52 个百分点 | D08 和 D07 各第 1 页，各一条引用 |

## 原因与修复

1. **文档定位。** 原路径依赖完整文件名，文件名日期还会触发时效限制。路由在授权活动清单内核对完整主名、系列加数字尾号、同系列双标题。只有唯一绑定后才在日期判定中排除文件名部分。歧义仍澄清，文档外的时效条件仍有效。见 [resolver.py](../../../apps/api/app/domain/agent_run/resolver.py#L293) 和[文档路由合同](../../api/multi_goal_routing_v1.md#2026-12-16-文档标题规范化)。
2. **选库与证据准入。** 画像可帮助选库，无法单独证明某行属于用户询问的目录。原链路还会丢失审核确认的主体。修复了[主题证明的保留](../../../apps/api/app/application/evidence/goal_document_admission_context.py#L339)和[原内容的主题补录](../../../apps/api/app/application/knowledge_base/knowledge_base_operations_service.py#L1717)。中间复测 X02 已答对但仍多选一库。现仅在完整候选集内唯一批准画像精确覆盖多个牌号及独立主题词等条件下[收窄自动选库](../../../apps/api/app/application/query_routing/knowledge_base_semantic_selector.py#L164)。最终四题执行选库和引用归属均仅为 PP。
3. **同库多文档比较与引用。** 标题修复后 X04 仍被单文档筛选限制挡住。现在按授权文件分配原检索预算，重排后优先覆盖各文件。明确的双文档同指标百分点问题按提问顺序取值，使用十进制减法并绑定两个证据。缺值、冲突、预测值或同文件不能作为有效的两期输入。见[检索范围](../../../apps/api/app/application/knowledge_base/retrieval_service.py#L1030)和[核算逻辑](../../../apps/api/app/application/analysis/goal_document_analysis.py#L236)。评测通过[实际执行回执](../../../apps/api/app/application/orchestration/bounded_agent_online.py#L213)核对引用归属，未从期望库反推。四题均没有独立路由明细。

## 发布与验证边界

- 已通过正式管理流程发布 PP #5。仅对批准的 D06 原件修订和哈希补录“张家港基地目录”。对照 #4，内容版本、文档索引、表事实索引、画像及画像索引标识均未改变。没有修改业务日期、OCR、系统代理或其他库。回退时需通过受控发布流程核验旧版可用性与权限，再切换版本。仅回退代码不会撤销已发布的审核。
- 本地进程以 FastAPI TestClient 加载工作区代码，用正式登录、模型选择、聊天与历史接口，以及原基线的 `run_business_quality.execute` 调用已发布的联网模型。未重启独立服务。单次真实复测不能证明多轮稳定性，也不覆盖其他题目。
- 从活动发布清单按文件、修订和哈希读取原件，对照 DOCX 正文及表格、两份 PDF 的首页文本。逐题核对了执行片段的发布和内容哈希、执行回执与历史引用的标识、文件及定位。冻结基线指向 #3，本轮为 #5，脚本的旧版原件对照保持“未知”。另在工作簿的“原件核对”页列出核对结果。
- 隔离定向测试使用项目虚拟环境运行 `python -B -m pytest -p no:cacheprovider -o addopts= -q`，按批指定测试、临时目录及 JUnit XML。下列九批通过记录按测试类和用例名去重后为 803 项，含集成回归 243 项。分批覆盖标题解析、权限与检索、审核发布、证据、计算及引用回执。未运行全量 CI。

## 本地记录

原始回答、引用和执行标识仅保留在本地。相对 `.tmp/verification/kb-release/03c75252/`，首测为 `X01.json` 至 `X04.json`，主题发布回执为 `pp-reviewed.json`，中间两轮为 `after1/`、`after2/`。最终连续复测为 `integrated/results.jsonl` 和 `integrated/review.xlsx`。

测试记录位于 `.tmp/verification/` 下各批次的 `r.xml`。批次为 `subject/a0e80b`、`subject/233b23`、`routing/770a5a`、`routing/e3687c`、`routing/b4b67a`、`routing/9d0fbc`、`citation-receipt/f8d8b7`、`si/3c98b5`、`si/b13100`。
