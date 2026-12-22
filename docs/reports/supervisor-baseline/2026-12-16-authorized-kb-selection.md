# 授权选库与证据拒绝复核

> [后续只读回放](2026-12-16-knowledge-root-causes.md)推翻了下文对本批制度库“可能进入前三”的假设。R03、X05、X06 在排序前就已排除制度库，X02 在可参与的三个库中也没有唯一批准词命中。下文保留首次诊断的证据和筛选对照，不能据此宣称这四题已修复。

2026-12-16 · `codex/supervisor-delivery-b` · `e7662586` 加工作区改动 · 本地批次 `20261216-094227-26c547`

**19 步中，12 步有可核验的工具返回片段，其中 5 步与题目预设库不一致。** 8 步出现 `AGENT_DELIVERY_REFUSED`，7 步提示主体未核验，X06 提示业务日期未审核。X01、X02、X05、X06 在入证之前就已返回其他库的片段。调整 Evidence 准入条件无法补回目标原文。

## 只读复核

使用本机 `.tmp/verification/business-quality/20261216-094227-26c547/results.jsonl` 的 `run_id` 对应 `data/bounded-chat-runs/<run_id>/state.json`，并按请求核对 `chat_messages`。以 SQLite `mode=ro` 和 `PRAGMA query_only=ON` 读取当批发布对应的已审批画像与清单，未读取留出题，未发送真实请求。下表中“授权目标”取自 `state.supervisor_plan.planning.multi_goal_handoff.grant.knowledge_base_ids`，“返回来源”取自 `state.supervisor_goal_execution.results[*].typed_payload.excerpts[*].knowledge_base_lineage.kb_id`。一个库没有返回片段，不能据此证明未尝试读取。

| 步骤 | 测试预设 | 授权目标 | 返回来源 |
|---|---|---|---|
| K01、K02、K03、K05、R01、R05 | pdf | pdf | pdf |
| K04 | pdf | PP、pdf | pdf |
| K02.3 | pdf | xlsx | xlsx |
| X01、X02 | PP | pdf | pdf |
| X05 | policy-v2 | xlsx | xlsx |
| X06 | policy-v2 | pdf | pdf |
| R03 | policy-v2 | xlsx | 无片段记录 |
| K02.2、R04、X07 | pdf | 无此交接 | 无片段记录 |
| X03、X04 | PP | 无此交接 | 无片段记录 |
| X08 | pdf、PP | 无此交接 | 无片段记录 |

批次中的客户端范围不能证明正式执行时绑定了该库。以上 8 步拒绝记录中，服务端信封的 `requested_resources.knowledge_base_ids` 均为空，最终目标由服务端授权和选库决定。K03、K04 可见所问型号的表格片段，K05、R05 的返回中可见其他文件。K03、K04、K05、R05、X01 的主体含书名号，交接中未产生文档身份决定。指定文档匹配、代词承接、时间约束和主体核验需要分别处理，不能把以上偏差都归因于选库排序。

## 已验证的筛选缺口与修复

[授权范围收窄](../../../apps/api/app/application/query_routing/goal_routing_service.py#L1141)请求冻结画像索引的余弦前 3 名。[语义筛选器](../../../apps/api/app/application/query_routing/knowledge_base_semantic_selector.py#L164)原先直接保留首位，其余默认要求分数至少 0.35 且与首位相差不超过 0.15。一个批准路由词即使完整出现在问题中，所属库仍可能在第二步被滤掉。原批次没有保存这一轮的完整候选分数，无法区分目标库未进前三和进入前三后被滤掉。

本轮保持[安全画像及余弦排序合同](../../api/knowledge_base_profile_routing_v1.md#搜索协议)，不改 ProfileIndex、上限、查询向量和授权。只在成功的精确快照搜索中，对已经通过库与版本校验的返回集合，额外保留[唯一命中已批准路由词](../../../apps/api/app/application/query_routing/knowledge_base_semantic_selector.py#L14)且余弦为正的候选。保留原分数、相对顺序和第一名。无额外索引调用、正文扫描或新的失败回退。单字符、型号前后缀、多个库命中、书名号和部分显式排除措辞不触发额外保留。词面命中不能证明用户意图或文档身份，排除措辞也非完整语义识别。现有授权、版本、证据准入和引用验证继续生效。

[多目标对照](../../../apps/api/app/tests/test_multi_goal_semantic_kb_selection.py#L202)中有 4 个可见库，模拟索引依次返回 C、A、B，分数为 0.88、0.25、0.20。知识问题只命中 B 的批准词。原结果只留 C，改后保留 C 和 B，授权及逐目标子集均不含 A、D。另一业务问题中的词不能为 A 提供匹配。另测[筛选边界](../../../apps/api/app/tests/test_knowledge_base_semantic_selector.py#L427)和[过期、越权、非正分等反例](../../../apps/api/app/tests/test_knowledge_base_semantic_selector.py#L446)。

**对本批次的意义**　X05 的“OA申请”、X06 和 R03 的“年休假”仅出现在当批 policy-v2 的批准路由词中。若该库实际在语义前 3 名内且为正分，新增条件可保留它。真实入围与交付改善尚未复测。X02 的 PP 画像集中在市场与计量，缺少产品目录、涉问牌号。该发布 15 个启用文件名中，“张家港基地目录”和两个牌号均无字面匹配。不能仅凭目录或牌号推断该库并赋权。建议负责人先核对目录所对应的有效原文，再在 PP 的 `routing_terms` 中评审目录名称与牌号系列，按既有发布流程验证新画像。此次未变更画像或发布。

## 验证记录

- Python 3.12.8，Ruff 0.15.22。首批隔离对照由 4 失败、7 通过变为 11 通过。新增边界用例后，7 模块共 **113 项通过，0 失败，0 跳过**，27.13 秒。三份相关代码通过 Ruff 检查、格式检查及差异空白检查。
- 本机证据均在 `.tmp/verification/re/`，初始对照 `18cbfc/r.xml`、修后 `f8c642/r.xml`。第一次联跑 `5f2877/r.xml` 为 103 通过、10 项画像构建或读取失败，发生在创建临时不可变画像的测试路径。允许本机临时制品硬链接后，原命令重跑 `dee612/r.xml` 全部通过，未调整断言。
- 回退只移除本轮新增的词项保留条件与辅助函数，保留原有余弦筛选。无需迁移或重建索引。真实复验需对照同一授权、同一发布和同一问题的候选名次、筛选后库、返回片段及最终引用。

```powershell
Set-Location apps/api
$dest = Join-Path '../../.tmp/verification/re' ([guid]::NewGuid().ToString('N').Substring(0,6))
New-Item -ItemType Directory -Path $dest | Out-Null
$cases = @(
    'app/tests/test_knowledge_base_semantic_selector.py'
    'app/tests/test_multi_goal_semantic_kb_selection.py'
    'app/tests/test_knowledge_base_profile_semantic_index.py'
    'app/tests/test_knowledge_base_semantic_mainline.py'
    'app/tests/test_authorized_resource_routing_service.py'
    'app/tests/test_authorized_resource_selector_v1.py'
    'app/tests/test_authorized_knowledge_base_snapshot.py'
)
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -o addopts= -q --basetemp (Join-Path $dest 't') --junitxml (Join-Path $dest 'r.xml') --tb=short @cases
```
