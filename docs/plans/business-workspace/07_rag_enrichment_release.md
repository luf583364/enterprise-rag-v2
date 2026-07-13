# Batch 7：Optional RAG Enrichment + Release

> 依赖：Batch 1-6 全部完成。
> 本批是本计划范围内的最后一批。
> 总纲见 [`00_master_plan.md`](00_master_plan.md) §3、§4、§28。

## 1. 任务目标

为 Business Workspace 的分析/报表结果**可选地**补充 Knowledge Workspace 的知识背景（例如"本月
某产品销量下降"分析结果旁，补充知识库里该产品的相关制度/说明文档引用），严格分区"数据事实"
（来自 Analytics，确定性计算）与"知识事实"（来自 RAG，带 Citation），不得混淆、不得让知识背景
反过来影响数值结论或暗示因果。随后做全量 Smoke 回归并准备发布。

## 2. 背景

业主原文明确"未来能力"（Analytics + RAG Fusion）不在本次范围，但本批允许一个受限版本：**只做
知识背景补充，不做因果判断**。这是本计划唯一涉及"融合"的批次，且必须是可选、可关闭的
（feature flag 门控，参照 `answer_strategy.map_reduce_enabled` 的既有模式：默认关闭）。

## 3. 当前代码位置

- Knowledge Workspace 检索链路（只读复用，不改动）：`chat_service.py` 的 `_run_doc_answer`
- Citation 契约（FROZEN，只复用不改）：[`schemas/events.py:38-51`](../../../apps/api/app/schemas/events.py)
  `CitationItem`
- Analytics 结果（Batch 3 产出）：`apps/api/app/domain/analytics/`
- Feature flag 既有模式参考：`answer_strategy.map_reduce_enabled`
  （[`domain/generation/strategy.py:96`](../../../apps/api/app/domain/generation/strategy.py)
  `_map_reduce_enabled()`）

## 4. 冻结契约

```python
class EnrichmentConfig(BaseModel):
    enabled: bool = False        # 默认关闭，与 map_reduce_enabled 同款门控模式
    max_citations: int = 3
    trigger_dimensions: list[str] = []   # 只在特定维度出现时触发检索，不是每次分析都触发

class KnowledgeEnrichment(BaseModel):
    citations: list[CitationItem]        # 复用现有 CitationItem，不新建平行结构
    disclaimer: str              # 固定话术，声明这是知识背景，非数据结论的因果解释
```

`StructuredAnalysisResult`（Batch 3 定义）新增可选字段 `knowledge_enrichment:
KnowledgeEnrichment | None = None`，**不改变**该模型任何已有字段的含义。

## 5. 允许修改文件

- `apps/api/app/domain/analytics/enrichment.py`（新文件）
- `apps/api/app/domain/analytics/planner.py`（Batch 3 产出，新增可选调用 enrichment，不改变
  无 enrichment 时的行为）
- `apps/api/config/application.example.yaml`（新增 `analytics.enrichment.*` 配置块，默认
  `enabled: false`）
- `apps/web/src/components/business/AnalysisMessageCard.vue`（Batch 4 产出，新增可选渲染
  `knowledge_enrichment` 区块，字段不存在时不渲染）
- Smoke 回归脚本/文档：`apps/api/scripts/business_workspace_smoke.py`（新文件，串起 Batch 2-6
  全部黄金问题 + 报告生成 + 导出的端到端回归）
- `docs/reports/business-workspace/`（发布前的最终报告）
- 对应测试文件

## 6. 禁止修改文件

- `schemas/events.py` 的 `CitationItem`（只复用，不改字段）
- Batch 3 `StructuredAnalysisResult` 的既有字段（只能新增可选字段）
- Knowledge Workspace 的检索/排序/prompt 组装逻辑（`domain/retrieval/`、
  `domain/generation/grounded_prompt.py`）——本批只是"调用"现有检索能力获取 Citation，不得改动
  其内部行为或复用路径上的参数默认值

## 7. 实现要求

1. **默认关闭**：`enrichment.enabled=false` 时，`descriptive_analytics` 行为与 Batch 3 完全一致，
   零改动（比对方式同 Batch 1 的 `workspace_mode` 默认值验证）。
2. **触发条件受限**：只在配置声明的 `trigger_dimensions`（例如 `product`）出现具体值时才触发一次
   知识库检索，不是每次分析结果都触发，避免无谓的延迟和成本。
3. **严格分区**：`knowledge_enrichment` 字段与 `kpis`/`charts`/`tables`/`narrative_facts`
   完全独立，Narrative Generator（Batch 3）组织语言时，`knowledge_enrichment` 部分必须带独立的
   `disclaimer`（"以下为知识库背景信息，非本次数据分析的因果解释"一类固定话术），不得被模板拼接
   进核心数据结论段落。
4. **Citation 不重新发明**：直接复用 Knowledge Workspace 现有检索出的 `CitationItem`，字段含义
   不变。
5. **全量 Smoke**：`business_workspace_smoke.py` 串联 Batch 2 黄金问题 → Batch 3 分析 → Batch 5
   报告生成 → Batch 6 导出 → （若 enrichment 开启）知识背景展示，一键跑通，作为发布前的最终
   验收脚本。

## 8. 测试要求

- `test_enrichment_flag_off.py`：`enabled=false` 时行为与 Batch 3 基线逐字段一致（回归对比）。
- `test_enrichment_flag_on.py`：`enabled=true` + 触发维度命中时，`knowledge_enrichment` 正确
  填充，`disclaimer` 存在；触发维度未命中时不触发检索（性能验证：无额外检索调用）。
- `test_enrichment_no_causal_leak.py`：narrative 主体文本里不出现知识背景内容被误拼接进核心
  结论的情况（结构化断言 `knowledge_enrichment` 与 `narrative_facts` 互不包含）。
- 全量 `pytest -q`（后端）+ 全量前端检查，0 failed/error。
- 运行 `business_workspace_smoke.py`，全部黄金问题通过。

## 9. 手工验证

1. `enabled=false`（默认）下跑一遍 Batch 2 黄金问题，确认与 Batch 3 验收时的记录完全一致。
2. `enabled=true` 下针对一个命中 `trigger_dimensions` 的产品类问题，确认知识背景正确出现且带
   disclaimer，且不影响 KPI/图表/表格数值。
3. 跑完整的 `business_workspace_smoke.py`，产出最终验收报告。
4. 对 Knowledge Workspace（`/qa`/`/dialogue`/`/knowledge`）做一次完整手工回归，确认六个批次
   叠加下来仍然零回归。

## 10. Gate

- [ ] enrichment 默认关闭时零回归
- [ ] enrichment 开启时严格分区、无因果暗示
- [ ] 全量 Smoke 脚本通过
- [ ] Knowledge Workspace 完整回归通过
- [ ] 全部前序批次（1-6）Gate 项仍然保持绿色（回归确认，不是假设）

## 11. 阶段报告格式

`docs/reports/business-workspace/batch7_report.md`：Smoke 脚本完整运行日志、enrichment
开/关两种模式的对比记录、Knowledge Workspace 最终回归结果、发布准备清单（是否满足打
`v0.2.0-business-alpha` 标签的条件，参照主计划 §28）。

## 12. 提交纪律

同前序批次：Codex 不提交，完成后停止等待 Claude 复核。本批验收通过后，由 Claude 与业主确认是否
打版本标签，标签动作本身仍需业主明确授权（打 tag/push 属于对外可见操作，遵循"显式许可"规则）。

## 13. Codex 执行提示词

> 业主把下方代码块整段复制给 Codex 即可开工。前置条件：Batch 1-6 已由 Claude 复核并提交。

```text
# Codex 任务书：Business Workspace Batch 7 — Optional RAG Enrichment + Release

你是 enterprise-rag-v2 仓库的实施工程师。本次只做 Batch 7（本计划最后一批），做完即停，
等 Claude 复核。

## 第一步（必做，动手前）
1. 通读 docs/plans/business-workspace/00_master_plan.md（重点 §3、§4、§28）。
2. 通读 docs/plans/business-workspace/07_rag_enrichment_release.md——本批唯一实施依据。
3. 复读 answer_strategy.map_reduce_enabled 的 flag 门控模式
   （domain/generation/strategy.py 的 _map_reduce_enabled），enrichment 照此模式实现。
4. 运行 git status，把输出原样记进阶段报告开头；无关的未提交改动不得覆盖、不得 stage。

## 硬性纪律（违反任一条 = 本批直接判失败）
- 只改工单 §5 允许清单内的文件；§6 禁止清单绝对不碰。
- 禁止 git add / git commit / git push；打 tag 更是绝对禁止（那是业主授权后的动作）。
- 后端测试一律用 apps/api/.venv/Scripts/python.exe -m pytest。
- enrichment 默认 enabled=false；关闭态下 descriptive_analytics 行为与 Batch 3 基线逐字段
  一致（回归对比测试必须存在）。
- 复用 CitationItem，不改其任何字段；不新建平行的引用结构。
- 知识背景与数据事实严格分区：knowledge_enrichment 独立字段 + 固定 disclaimer 话术；不得被
  拼接进核心数据结论段落；不得产生任何因果暗示。
- 只在配置的 trigger_dimensions 命中时触发一次检索；未命中不得有额外检索调用（要有断言）。
- 不改 Knowledge Workspace 检索/排序/prompt 组装的内部实现（domain/retrieval/、
  grounded_prompt.py），只调用。
- StructuredAnalysisResult 只允许新增可选字段 knowledge_enrichment，既有字段一个不动。
- 交付 apps/api/scripts/business_workspace_smoke.py：串联黄金问题 → 分析 → 报告生成 → 导出
  →（开启时）enrichment 的端到端脚本，一键跑通。
- 卡壳规则：3 次未过 → 写 docs/reports/BLOCKERS.md → 停下等 Claude。

## Gate（全绿才算完成，自检结果逐项写进报告）
- cd apps/api && .venv/Scripts/python -m pytest 全绿
- ruff format --check . && ruff check . 零告警
- cd apps/web && npx vue-tsc --noEmit && npx eslint . --ext .ts,.vue && npx vitest run
  && npm run build 全绿
- git diff --check 无空白错误
- business_workspace_smoke.py 全量跑通，日志附进报告
- enrichment 开/关两种模式对比记录完整；Knowledge Workspace 完整手工回归通过
- 工单 §9 手工验证 4 项完成并留证，§10 清单逐项勾选

## 交付物
1. 代码 + 测试 + smoke 脚本（工单 §7/§8）。
2. docs/reports/business-workspace/batch7_report.md（含 smoke 完整日志、发布准备清单）。
3. 停止，等待 Claude 复核。
```
