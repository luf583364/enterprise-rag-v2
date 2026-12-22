# 知识库首测诊断与复测步骤

> 后续核查见[同类故障根因和复发预防](2026-12-16-knowledge-root-causes.md)。已确认制度库在排序前被排除。先核对发布清单及画像，再安排有依赖的复测。

2026-12-16 · `codex/supervisor-delivery-b` · 基线 `e7662586` 及本地工作区改动

**本批没有通过验收。** 截图中的三次 `intranet` 尝试停在模型可用性检查，均未发题。另一次 `cloud` 开发测试的原始记录位于本机 `.tmp/verification/business-quality/20261216-094227-26c547/`，包括 `results.jsonl` 和 `review.xlsx`。本次只读取既有结果，未重发提问或修改原成绩。

17 道题共 19 步，K02 包含同会话追问和新会话对照。首测 0 步初筛符合，10 步运行异常，9 步需复核。异常中 8 步是证据不足拒绝交付，另外 2 步分别是工具调用历史错误及澄清被记为失败。需复核的 9 步包括 2 步部分回答和 7 步澄清。上述数字不能当作事实准确率。

## 逐题处理

| 首测步骤 | 已保存的现象 | 本轮处理和复测判据 |
|---|---|---|
| K01 | 已检索，提交答案时参数不合法，下一轮工具历史配对失败 | [工具适配器](../../../apps/api/app/infrastructure/llm/bounded_agent_model.py#L233)在诊断中保留原调用标识，避免框架为未执行的提案生成孤立工具结果。合成回归覆盖纠正后复用检索结果。真实复测还需核验日期、股权关系和引文。 |
| K02、R01 | 有正文，分别含 2、5 条引用，业务日期未核验，交付为 partial | 保留限制，按原件复核陈述和引用，不能将历史描述当作当前状态。 |
| K02.2、K02.3 | 同会话要求重述任务，新会话先检索其他库，随后澄清被记为任务失败 | [上下文解析](../../../apps/api/app/domain/context/resolver.py#L310)对上轮明确的单一公司承接追问，空会话先问主体。[聊天交付](../../../apps/api/app/application/conversation/chat_service.py#L1578)区分有效澄清和执行失败。离线代入原问题和上轮回答，同会话重写到原公司，新会话返回主体澄清。 |
| K03、K04、R05、X01 | 指定文件身份未确认，主体核验失败 | 已保存候选可先要求补全文件名，再按权限和发布版本确认。X01 还修复了标题年份误识别。K04 全量清单仍需时效证据。澄清本身不算已答对。 |
| K05 | 主体未核验，不能证明截至今天的实际运营总数 | 保留“截至今天”及业务时效要求。仍需核验能否向用户清楚解释资料不足。技术拒绝不算符合预期。 |
| R03、X06 | 工龄和病假时长触发时间追问或被解释为年份，且授权库偏离预期 | 修复时长识别，改进授权内选库。复测需同时确认制度版本、证据页和边界条件。 |
| R04、X08 | 两份资料均缺完整文件名 | 按现有合同继续请求完整名称。用独立全名对照题检查两份来源和跨库引用。 |
| X02、X05 | 目标库应为 PP、policy-v2，实际片段来自 pdf、xlsx | X02 需核验目录及牌号对应的已发布原文和路由词。X05 需验证候选排名、制度主体及手续原文。 |
| X03、X04、X07 | 读取报告被识别为生成报告，要求补充报告范围 | 离线重放已排除该误判。复测核验首页日期、百分点比较、两类市场的变化及引文。 |

[选库与引用来源核对](2026-12-16-authorized-kb-selection.md)显示，12 步返回片段，5 步的片段库偏离题目预期。新筛选逻辑只能保留已授权、版本匹配、进入语义前三且正分、唯一命中批准词的候选。历史记录缺少完整排名，无法确认当时是否具备这些条件。没有改动已发布的资料、路由词或审核日期。

[报告意图、时间与文件核验](2026-12-16-knowledge-query-routing.md)说明了适用范围及反例。原题不补后缀，测试预期库不替代服务端授权。脚本分别记录预期、可观测的实际选库和引用来源。缺少证据时要求复核，原件目录映射只作离线线索。

## 本机验证

修复前定向复现 3 项失败，1 项通过。修复后工具、对话、交付及进度相关的 10 个文件共 367 项通过，随后收窄公司承接条件，定向复验 139 项通过。另有选库 113 项、路由及文档 387 项、评测脚本 25 项通过。批次有重叠，不相加。部分既有夹具出现 Pydantic 序列化警告。离线核对全名对照题 17 道，原题预览仍为 17 轮 19 步。

本机测试记录在 `.tmp/verification/si/` 下的 `9ddd51`、`4df334`、`244b83`、`685879`，另见两份专题记录。最后一次组合检查 `c92059` 为 356 项通过、1 项因临时画像文件不可读失败。相同测试在沙箱外独立复跑 `b1a7dd` 通过，未改断言。使用 API 虚拟环境执行，以下命令从仓库根目录开始。

```powershell
.\apps\api\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -o addopts= -q tests/evaluation/test_business_quality_runner.py
Set-Location apps/api
$dest = Join-Path '../../.tmp/verification/si' ([guid]::NewGuid().ToString('N').Substring(0,6))
New-Item -ItemType Directory -Path $dest | Out-Null
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -o addopts= -q --basetemp (Join-Path $dest 't') --junitxml (Join-Path $dest 'r.xml') --tb=short app/tests/test_conversation_agent.py app/tests/test_context_referent_rewrite.py app/tests/test_goal_routing_service.py app/tests/test_subject_clarification.py::test_chat_emits_resumable_clarification_instead_of_failure app/tests/test_knowledge_agent_materials.py::test_real_agent_graph_owns_candidate_and_reuses_native_results[invalid_arguments] app/tests/test_report_interaction_intent.py app/tests/test_semantic_task_context.py app/tests/test_knowledge_base_semantic_selector.py app/tests/test_multi_goal_semantic_kb_selection.py app/tests/test_knowledge_content_topic_match.py app/tests/test_multi_goal_route_entry_v1.py
```

## 真实复测待办

先确认后端已加载本轮代码，并记录账号权限、发布版本和模型是否与首测相同。下列命令均从仓库根目录运行。第一条只展示对照题。第二条会创建测试会话并使用云端模型，限已获准的测试环境。脚本直连本机 API，默认仍选内网，不修改系统代理，也不控制后端到模型的连接。

```powershell
.\apps\api\.venv\Scripts\python.exe -B scripts/evaluation/run_business_quality.py --named-source-controls all
.\apps\api\.venv\Scripts\python.exe -B scripts/evaluation/run_business_quality.py --suite knowledge --method cloud --run
```

新结果单独保存在 `.tmp/verification/business-quality/<批次>/`。先按步骤比较异常和澄清，再核对出处、事实、完整性与历史一致性。文件全名对照只用于定位差异，不能覆盖原题。没有进行真实复测、重启或发布，业务验收仍待完成。
