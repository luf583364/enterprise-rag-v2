# 第二阶段实施计划：产品实体与 RAG 证据联动（技术收口版）

日期：2026-07-15
前置：`2026-07-15-stage-1-trusted-descriptive-analytics.zh-CN.md` Gate 已完成自动化部分
目标：在阶段一 T0 描述性事实不变的前提下，叠加产品实体约束的 T1 知识背景，并形成可供目标客户填充产品映射与资料的可部署闭环。

## 1. 冻结边界

本阶段只实现以下累积链路：

```text
阶段一受治理计划与确定性事实
  -> 已启用产品主数据绑定
  -> 同一产品、同一知识库、同一元数据范围内检索一次
  -> CitationItem[] + 固定免责声明
  -> 同一分析卡片、同一不可变报告快照、同一导出链路
```

不实现原因分析、因果结论、预测、外部互联网检索、通用 NL2SQL、生产 Oracle 实时绑定或未经业主确认的产品映射。LF_CESHI 当前产品字段为空，本阶段不得为它伪造产品数据。

## 2. 契约与不变量

1. `StructuredAnalysisResult` 既有字段不变，只保留/扩展可选的 `knowledge_enrichment` 与 `analysis_trace`。
2. enrichment 默认关闭；关闭时阶段一 T0 响应逐字段兼容。
3. 产品只能通过 `product_master_id` 连接销售源和知识文档；只允许精确标准名、精确别名或精确源产品 ID，禁止模糊匹配自动生效。
4. 只有 `status=enabled` 的产品绑定可触发检索；draft/owner_confirmed 只用于治理查看。
5. 每个分析请求最多触发一次知识检索，并同时限定 `kb_id`、`product_master_id`、文档有效状态。
6. 引用继续复用冻结的 `CitationItem`，不得创建平行引用 DTO。
7. 知识文字不得进入 KPI、图表、确定性摘要或 `narrative_facts`；固定免责声明为：
   “以下为与产品/时期相关的知识背景，用于形成待验证假设，不构成因果证明。”
8. enrichment 失败或无证据时只降级为 T0，不得令描述性分析失败。
9. 分析轨迹只展示阶段、输入/输出摘要、来源数量和限制，不展示模型思维链。
10. 报告与导出只读冻结快照；知识库后续变化不得改写旧报告。

## 3. 实施任务

### S2.1 产品主数据桥梁

- 新建 `domain/analytics/product_identity.py`：`ProductIdentity`、精确解析、歧义/未绑定结果。
- 新建 `domain/analytics/product_knowledge_binding.py`：YAML 注册表加载、状态门控、知识库绑定。
- 新建安全示例配置 `config/product_knowledge_bindings.example.yaml`，不含真实客户语义。
- `AnalyticsQueryPlan` 增加可选 `product_master_id` 与内部 `source_product_ids`；查询构建器只按绑定后的源 ID 过滤。

### S2.2 产品知识元数据

- 新增 `ProductKnowledgeMetadata`：产品主 ID、文档类型、事件/生效日期、版本、来源部门、有效状态、保密等级。
- 上传、替换、重处理均保留该元数据；产品文档缺少必填元数据时拒绝。
- chunk metadata schema 升级，并将产品元数据写入每个派生记录。
- ingestion job 增加持久化 JSON 列及 Alembic 迁移，历史数据回填 `{}`。

### S2.3 实体约束检索与 enrichment

- RetrievalService/Planner 增加可选精确 metadata filter，过滤发生在向量相似度之前。
- BusinessService 在受治理计划后解析已启用产品绑定；未绑定时返回结构化 warning/轨迹，禁止全库模糊检索。
- KnowledgeEnricher 使用绑定后的 `kb_id + product_master_id` 检索一次，并校验返回证据仍属于绑定范围。

### S2.4 可审计轨迹与前端

- 新建 `analysis_trace.py`，输出 T0/T1 可信等级和公开处理步骤。
- 共享类型逐字段镜像。
- 新建 `AnalysisEvidenceTrace.vue`；现有分析卡片组合展示，不改写 KPI、图表和主表组件。
- 未绑定、无证据、检索降级与成功状态使用克制文案。

### S2.5 综合快照、测试与验收

- `freeze_analysis()` 将 `knowledge_enrichment` 和 `analysis_trace` 固化进治理快照并纳入 content hash。
- 导出渲染知识证据章节；每条知识陈述必须来自 `CitationItem`。
- 新增阶段二验收脚本、独立报告和阶段一/二联合回测清单。

## 4. Gate

1. 受控产品 fixture：标准名、别名、源 ID解析正确；歧义、draft、未绑定拒绝自动关联。
2. 产品文档元数据完整性、持久化、重处理和 chunk 透传测试通过。
3. 检索严格限定 `kb_id + product_master_id + active`，命中时恰好一次；未命中零次。
4. flag 关闭时阶段一基线逐字段一致。
5. T0 数字、图表、表格、叙事不受知识文字污染；禁用因果措辞测试通过。
6. 报告快照包含证据和轨迹，知识库更新后旧 hash 与旧内容不变。
7. 后端 pytest、Ruff check、阶段触及文件 format check、前端 typecheck/lint/vitest/build、`git diff --check` 通过；若全仓 format 仅剩阶段一报告记载的历史文件，继续如实记录，不机械覆盖无关改动。

## 5. 业务验收外部依赖

代码收口不等于客户业务 Gate。正式启用前仍需业主或客户提供并确认：

- 10–20 个产品的主数据 ID、源系统 ID、标准名与别名；
- 每个产品对应知识库及文档元数据；
- 产品字段在业务数据源中的可信映射；
- 文档保密等级与角色访问规则；
- 10–20 个真实产品问题及引用真值。

上述内容缺失时系统必须保持 T0 或返回“产品知识未绑定”，不得猜测。
