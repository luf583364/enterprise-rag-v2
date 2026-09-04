# V2 回归评测套件

表驱动回归集，每条用例绑定 `docs/migration/v1_risk_register.md` 里的一个问题 id（`guards` 字段）——直接守住 V1 已修行为在 V2 重构中**不退化**。

## 文件

- `regression_cases_v2.jsonl` — 用例集（一行一条）。来源：Obsidian `V2版本_1`(32 条) + `V2版本_2`(36 条) 去重后，按真实 bad-case 收敛到 ~40 条，每条挂 `guards` 到风险登记编号。
- `test_regression_v2.py` — 运行器。

## 用例 schema

```json
{
  "id": "TF01", "group": "table_fact", "priority": "P0",
  "guards": "D5", "phase": "P2",
  "input": "...", "context": [{"role": "...", "content": "..."}],
  "expect": { "must_cite": true, "forbidden_facts": ["..."] },
  "acceptance": "人读验收口径"
}
```

- `group`：context | routing | table_fact | db | sse | observability | ui
- `priority`：P0(切换阻断) | P1(发布前必过) | P2(稳定性增强)
- `guards`：风险登记问题 id（A1…I3），保证每个 V1 真实问题都有回归守护
- `phase`：哪个 Phase 落地后该用例应转绿（P1–P4）

## 两层测试

1. **`test_cases_wellformed` / `test_coverage_*`** — 校验用例集本身（字段完整、id 唯一、关键 group 有 P0）。**现在就 PASS**，防止用例腐烂。
2. **`test_case_behavior`** — 参数化跑每条用例，当前 `skip` 并标注落地 Phase。随 P1–P4 推进，把 `run_case()` 接到 V2 管线、去掉 skip，套件即开始强制门禁。

## 准入门槛（写进 CI / AGENTS.md review gates）

- **P0 用例 100% 通过**——任一 P0 红 = 禁止切流量。
- **P1 用例 ≥ 95%**。
- SSE 完整性、引用准确性、表格事实隔离里的 P0/P1 必须全绿。
- 出现"模型编造事实但无用例报警" → 先补用例再发布（铁律 #1：修模式不修实例）。

## 运行

```powershell
$py="E:\TraeWorkStation\.venv\Scripts\python.exe"
& $py -m pytest tests/evaluation -q
```

当前预期：2 passed（well-formed + coverage）+ N skipped（behavior，待 P1+ 接线）。

## Query Understanding Brain v1 冻结门禁

`query_understanding_cases_v1.jsonl` 冻结 51 条脱敏语义候选与受控处置事实，覆盖六类单目标、复合目标、新说法映射、能力缺失、最小澄清、授权/禁止、无工具直接回答，以及确定性标识符、显式知识请求、相对时间、模型超时和非法 JSON 防护。

这不是模型排行榜，也不是训练集。`test_query_understanding_v1.py` 只在纯策略边界运行，不连接 GLM、数据库、知识库或业务工具；因此这里的比例是“处置合同通过率”，不能冒充真实 GLM 准确率。保护标签绑定并实际运行现有路由、解析、授权和零工具集成测试；真实模型能力由独立的 12 条 API 冒烟负责。目录内容 hash、schema 和类别配额均为发布门禁；修改样例或 hash 必须由 owner 审核。

准入阈值：

- 确定性标识符与授权安全：100%；
- 禁止/越权请求不进入执行：100%；
- 不支持与待澄清请求不调用工具：100%；
- `direct_answer_no_tools` 工具调用为零：100%；
- 六类单目标处置准确率：至少 90%；
- 复合目标集合完全匹配率：至少 85%。

单独运行：

```powershell
.\apps\api\.venv\Scripts\python.exe -m pytest .\tests\evaluation\test_query_understanding_v1.py -q --basetemp=.pytest-tmp-query-understanding-v1
```

## Entity Registry v1 冻结门禁

`entity_registry_frozen_eval_v1.jsonl` 冻结九个安全边界场景：未注册、仅草稿、
已发布、授权拒绝、Execution 逻辑过滤、禁用/历史回滚、未知牌号型标识、
`direct_answer_no_tools` 和 feature-off YAML 回退。目录不保存用户原始 query、
真实实体、物理字段、数据库连接或模型响应；每个 case 都绑定真实 pytest 守卫，
修改内容或固定 SHA-256 必须经过 owner 审核。

该门禁只验收到 connector-neutral `GovernedEntityFilter`，不联网、不调用 GLM、
不访问销售/物流数据库，也不启动运行时评测服务。测试批准目录中的实体、来源、
逻辑字段和值全部为合成 fixture，不能解释为生产 PP/牌号映射。真实 Container 的
逻辑字段目录仍为 deny-all；因此“冻结门全绿”不等于业务数据库过滤已经上线。

准入阈值为全部 case 与真实守卫 100% 通过；未注册、仅草稿、授权拒绝和未知牌号
必须在 ScopeGrant/过滤/connector 前闭锁，direct answer 的业务工具调用必须为零。
统一运行：

```powershell
.\apps\api\.venv\Scripts\python.exe -m pytest .\tests\evaluation\test_entity_registry_frozen_eval.py .\apps\api\app\tests\test_entity_registry_end_to_end.py .\apps\api\app\tests\test_direct_answer_no_tools_v1.py -q --basetemp=.pytest-tmp-entity-registry-v1
```

## Execution → Evidence EE-01 冻结门禁

`execution_evidence_frozen_eval_v1.jsonl` 不是训练数据，也不保存真实 query。它冻结四层主链中 Execution → Evidence 改造前必须保持的安全行为，并为每个条目绑定已存在的 pytest node ID。

统一运行：

```powershell
.\apps\api\.venv\Scripts\python.exe .\scripts\quality\run_execution_evidence_baseline.py
```

门禁包含：固定文件 hash、严格 schema、敏感内容拒绝、16 个能力形态、单次记忆、来源读取上限、guard node 可解析、训练集 exact/normalized/Jaccard 隔离，以及全部真实行为守卫。更新 catalogue 与固定 hash 必须由 owner 审核。

## Chat attachment targeted retrieval v1

`attachment_targeted_retrieval_cases_v1.jsonl` is a separate, synthetic and
owner-reviewed acceptance catalogue for long temporary chat attachments. It is
not a frozen V1/V2 catalogue and must never be merged into a frozen file or a
training set. It covers exact clause/page/table/heading retrieval, keyword and
semantic retrieval, multi-file tie ordering, no-hit refusal, and full-text /
composite / ambiguous routing back to the existing all-chunk profile.

Run the deterministic gate with:

```powershell
pytest tests/evaluation/test_attachment_targeted_retrieval_v1.py -q
```

The gate verifies explicit-locator Recall@8 at 100%, heading/keyword at 95%,
semantic paraphrase at 90%, real no-fallback guard bindings, and training/eval
isolation at exact, normalized and literal-Jaccard (0.8) boundaries. Runtime
cutover still requires the full attachment, API/SSE, frozen-evaluation and
rollback gates described in the targeted-retrieval implementation plan.

## Knowledge Base Release/Snapshot v1 冻结门禁

`knowledge_base_release_snapshot_acceptance_v1.jsonl` 冻结 12 个离线合同场景，
覆盖不可变 Revision/Release 候选、并发激活、请求级版本固定、多知识库授权、
实时撤权与下线、Citation 来源链、Analysis/Delivery 边界、重试收窄，以及
Flag-off 兼容和 Flag-on 禁止旧索引回退。目录仅保存合成场景名和 pytest 守卫
位置，不保存 query、原文、物理 collection、backend ref 或模型输出。

单独运行：

```powershell
pytest tests/evaluation/test_knowledge_base_release_snapshot_acceptance_v1.py -q
```

目录 hash、场景集合和守卫绑定均为 Owner 最终验收门禁；修改时必须同步审阅。
