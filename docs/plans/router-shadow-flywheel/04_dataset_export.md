# Batch 4：V1 兼容数据集导出

> 依赖：Batch 2（持久化 schema）；验收依赖 Batch 3 产出的真实人工标注（开发可与 Batch 3
> 部分并行，见主计划 §8）。
> 阻塞下游：Batch 5 的"晋升后重训"闭环叙事（导出文件是业主在 LLaMA-Factory 侧重训的直接输入）。
> 总纲见 [`00_master_plan.md`](00_master_plan.md) §2.2、§4.2、§9、§12（第 7 项）。

## 1. 任务目标

把 V2 `router_comparisons` 中**已人工标注**的样本，按 V1 权威 IO 契约
（`router_model_io_contract_v1.md`，三字段输出 + "格式 B" prompt）渲染成 LLaMA-Factory
alpaca JSONL，业主拿到文件即可直接进入现有训练流程，零转换。导出必须幂等、可复现（固定排序 +
双 checksum）、带完整导出元数据，且**绝对排除 eval/holdout 分区与无效样本**。

## 2. 背景（两个历史坑，本批设计的直接动因）

1. V1 曾出现**三套互不兼容的输出 schema**，最终由 `router_model_io_contract_v1.md` 终结漂移
   ——本批**只导出该契约的三字段格式**（`route/need_clarification/clarification_question`），
   **不是** V1 `router_flywheel.py:build_train_record()` 的五字段旧格式（含 `query_type/
   entities`）：主计划 §4.3 已实测确认 `shuker_router_4` 实际吃的就是三字段格式，且 V2 的
   gold 标注只有 `gold_route`，没有人工 `query_type/entities`，导五字段格式必然造假。
2. V1 曾发生**训练集污染冻结 eval（18/28 行重叠）**并被隔离——本批把隔离检查做成导出脚本的
   内建阻断步骤，不是事后人工检查。

## 3. 当前代码位置

- 数据源（Batch 2 产出）：`router_comparisons` 表 /
  `apps/api/app/infrastructure/persistence/sqlite_router_comparison.py`
- 脱敏与哈希：`domain/observability/models.py:28-32 sanitize_answer_preview`、
  `RouterComparisonRecord.query_hash`
- V1 格式参照（**只读参照，不 import V1 代码**）：
  `E:\TraeWorkStation\AICustomerService\demo\docs\router_model_io_contract_v1.md`、
  `saves/.../predict_eval_v4/generated_predictions.jsonl` 的 prompt 原文（主计划 §4.2/§4.3）
- 隔离校验思路参照（V2 已有等价实现）：`domain/observability/badcase.py:121-138
  assert_isolated`（精确/归一化 + 字符 3-gram Jaccard≥0.8）

## 4. 冻结契约

**训练行格式（逐字符固定，与 `shuker_router_4` 实际训练格式一致）**：

```json
{
  "instruction": "你是企业智能客服系统的意图路由器。请根据用户问题判断 route 与 need_clarification，并只输出 JSON。可选 route：doc, db, chat, hybrid, clarify。",
  "input": "用户问题：{query}\n可选 route：doc, db, chat, hybrid, clarify",
  "output": "{\"route\": \"...\", \"need_clarification\": false, \"clarification_question\": \"\"}"
}
```

不变式（导出前逐行校验，违反即该行不导出并记入排除报告）：
`need_clarification == (route == "clarify")`；`route=="clarify"` 时
`clarification_question` 非空，否则为空串。

**入选条件**：`review_status=="reviewed"` 且 `gold_route` 非空 且 `split=="train"`。
**排除条件**（每类计数进导出元数据）：`review_status=="invalid_sample"`；`split` 为
`eval`/`holdout`；`gold_route=="clarify"` 但 `clarification_question` 为空；查询重复
（归一化 query + gold_route 去重，保留最早标注）。

**导出元数据**（`{export_name}.meta.json`，同目录）：`export_version`、`created_at`、
`total_exported`、`route_distribution`、`excluded{reason: count}`、
`source_adapter_versions`、`main_router_versions`、`file_sha256`、`content_sha256`
（canonical 序列化后哈希，双 checksum 模式对齐 V1 `router_policy_v1.1.md` §2.1）。

## 5. 允许修改文件

- `apps/api/app/domain/observability/router_dataset.py`（新文件：纯函数——训练行渲染、
  不变式校验、归一化去重、隔离检查、元数据构建；所有格式常量集中于此）
- `apps/api/scripts/export_router_train_dataset.py`（新文件：CLI 入口，读库 → 渲染 → 校验 →
  写 `data/exports/router/{export_name}.jsonl` + `.meta.json`；`--dry-run` 支持）
- `apps/api/app/api/router_comparisons.py`（纯增量：`GET /api/router-comparisons/export/train`
  鉴权下载接口，内部复用同一套纯函数，与脚本产出逐字节一致）
- `apps/web` 侧仅接线 Batch 3 预留的导出按钮（换 handler，不动布局）
- `.gitignore`（新增 `data/exports/`——导出产物是数据不是代码，不入库）
- 对应测试文件

## 6. 禁止修改文件

- Batch 2 的 `RouterComparisonRecord` 契约与指标函数、Batch 3 的工作台交互
- `domain/observability/badcase.py`（隔离思路可参照，代码独立实现或抽公共函数——若抽公共
  函数，只许新增不许改既有签名）
- 任何 V1 仓库文件（`E:\TraeWorkStation\AICustomerService\demo` 全程只读，V2 代码不得
  import 或路径依赖 V1 仓库）

## 7. 实现要求

1. **幂等可复现**：固定排序（`created_at, comparison_id`）+ 确定性序列化
   （`ensure_ascii=False, sort_keys` 按 V1 canonical 模式）→ 同一数据两次导出 checksum
   完全一致（专项测试）。
2. **隔离检查内建阻断**：导出的每一行 query 与（a）本库 `split in {eval,holdout}` 的已标注
   query、（b）`apps/api/tests/fixtures/router_eval/` 下的冻结 eval fixture（Batch 5 落地；
   本批检测到该目录不存在时打 warning 并继续，存在则强制检查）做精确/归一化/3-gram Jaccard
   三重比对，任一命中即**整次导出失败**（不是剔除该行——污染意味着流程有问题，必须人工介入，
   对齐 V1 `check_eval_train_isolation.py` 的阻断哲学）。
3. **原文来源**：训练行需要完整 query 原文，而 `router_comparisons` 只存脱敏预览+hash
   （主计划 §10）——导出时经 `request_id` 关联现有 QueryLog/Evidence 存储取回
   `standalone_query` 原文；取不回原文的行记入排除报告（`excluded.missing_source_query`），
   不得用脱敏预览凑数。**该设计权衡（对比记录脱敏 vs 导出需要原文）在报告中说明留痕。**
4. **CLI 与 API 同源**：两个入口调用同一套 `router_dataset.py` 纯函数，产出逐字节一致
   （测试断言）。
5. 导出目录 `data/exports/router/` 进 `.gitignore`；报告附样例行与元数据全文，不提交数据
   文件本身。

## 8. 测试要求

- `test_router_dataset_render.py`：格式逐字符匹配（instruction/input/output 三段）、
  clarify 不变式、去重保留最早、排除计数正确。
- `test_router_dataset_isolation.py`：构造 eval/holdout 重叠样本 → 整次导出抛异常；
  fixture 目录缺失 → warning 且不阻断。
- `test_router_dataset_idempotent.py`：同一数据两次导出 `file_sha256`/`content_sha256`
  一致。
- `test_router_export_api.py`：鉴权、下载内容与脚本产出一致。
- 全量 `pytest -q` 0 failed/error，ruff 全绿；前端四件套全绿（含导出按钮接线）。

## 9. 手工验证

1. 用 Batch 3 标注的真实数据跑一次导出，人工核对样例行与
   `predict_eval_v4/generated_predictions.jsonl` 的 prompt 形状逐字符一致。
2. 重跑导出确认 checksum 不变；改一条标注后重跑确认 checksum 变化且 meta 计数更新。
3. 故意把一条已标注记录改成 `split="holdout"` 后将同 query 标进 train，验证导出被阻断。
4. 前端导出按钮全流程走通（点击 → 下载 → 文件可被 `json.loads` 逐行解析）。

## 10. Gate

- [ ] 训练行格式与 `shuker_router_4` 实测训练格式逐字符一致
- [ ] clarify 不变式、去重、排除报告、缺原文处理全部有测试
- [ ] 隔离检查阻断行为验证通过
- [ ] 幂等 checksum 测试通过；CLI 与 API 产出一致
- [ ] 全量测试 + lint（前后端）全绿

## 11. 阶段报告格式

`docs/reports/router-shadow-flywheel/batch4_report.md`：导出样例行、meta.json 全文、
隔离阻断演示记录、幂等验证记录、脱敏/原文权衡说明。

## 12. 提交纪律

同前序批次：Codex 不提交，完成后停止等待 Claude 复核。

## 13. Codex 执行提示词

> 业主把下方代码块整段复制给 Codex 即可开工。前置条件：Batch 2 已提交；Batch 3 已产出
> 真实标注（或至少测试环境有可用标注数据）。

```text
# Codex 任务书：Router Shadow Batch 4 — V1 兼容数据集导出

你是 enterprise-rag-v2 仓库的实施工程师。本次只做 Batch 4，做完即停，等 Claude 复核。

## 第一步（必做，动手前）
1. 通读 docs/plans/router-shadow-flywheel/00_master_plan.md（重点 §2.2、§4.2、§4.3、§12
   第 7 项——训练行格式是实测核实过的，照工单 §4 逐字符实现，不要参考 V1 router_flywheel.py
   里的五字段旧格式，那是被 IO 契约 v1 明令废弃的历史格式）。
2. 通读 docs/plans/router-shadow-flywheel/04_dataset_export.md——本批唯一实施依据。
3. 运行 git status，把输出原样记进阶段报告开头；无关的未提交改动不得覆盖、不得 stage。

## 硬性纪律（违反任一条 = 本批直接判失败）
- 只改工单 §5 允许清单内的文件；§6 禁止清单绝对不碰；V1 仓库只读，V2 代码不得 import 或
  路径依赖它。
- 禁止 git add / git commit / git push；导出产物目录进 .gitignore，数据文件绝不入库。
- 输出格式：三字段 {route, need_clarification, clarification_question}，不含 query_type/
  entities；need_clarification==(route=="clarify")；clarify 必须有非空 question 否则该行
  排除并计数。
- split ∈ {eval, holdout} 与 invalid_sample 绝对不进训练导出；隔离检查命中 → 整次导出失败，
  不是剔除单行。
- 幂等：固定排序 + canonical 序列化 + 双 checksum；两次导出必须逐字节一致。
- 训练行 query 用经 request_id 取回的原文，取不回就排除计数，绝不用脱敏预览凑数。
- 后端测试用 apps/api/.venv/Scripts/python.exe -m pytest；前端四件套照常。
- 卡壳规则：3 次未过 → 写 docs/reports/BLOCKERS.md → 停下等 Claude。

## Gate（全绿才算完成，自检结果逐项写进报告）
- 后端全量 pytest 全绿；ruff 全绿；前端四件套全绿；git diff --check 无输出
- 工单 §9 手工验证 4 项完成并留证，§10 清单逐项勾选

## 交付物
1. 代码 + 测试（工单 §7/§8）。
2. docs/reports/router-shadow-flywheel/batch4_report.md（格式按工单 §11）。
3. 停止，等待 Claude 复核。
```
