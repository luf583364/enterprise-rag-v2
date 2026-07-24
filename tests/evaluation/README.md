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

## Execution → Evidence EE-01 冻结门禁

`execution_evidence_frozen_eval_v1.jsonl` 不是训练数据，也不保存真实 query。它冻结四层主链中 Execution → Evidence 改造前必须保持的安全行为，并为每个条目绑定已存在的 pytest node ID。

统一运行：

```powershell
.\apps\api\.venv\Scripts\python.exe .\scripts\quality\run_execution_evidence_baseline.py
```

门禁包含：固定文件 hash、严格 schema、敏感内容拒绝、16 个能力形态、单次记忆、来源读取上限、guard node 可解析、训练集 exact/normalized/Jaccard 隔离，以及全部真实行为守卫。更新 catalogue 与固定 hash 必须由 owner 审核。
