# 企业报表 Skill 能力孵化设计

## 状态

2026-08-11 经 owner 确认进入实现。本设计只建设可手工验证的 Skill 资产，不接运行时主链。

## 目标

把上游 `consulting-analysis` 从跨层单体规则改造成符合项目五层边界的能力组合，为后续当前编排器接线和 LangGraph Adapter 迁移提供框架中立的验证基础。

## 方案选择

比较三种方案：

1. 原样保留一个跨层 Skill：验证快，但会混合数据规划、分析、引用和交付责任。
2. 等 LangGraph 完成后再设计 Skill：短期改动少，但会推迟能力验证，并可能把业务规则耦合到 Graph。
3. 现在按层拆分、暂不接运行时：能够先验证能力，同时保持框架中立。

采用方案 3。

## 能力边界

```text
Query Routing
  -> goal=report_generation（未来运行时责任，本批不实现）
Execution
  -> plan-report-requirements
Evidence
  -> 现有治理合同（本批不新增 Skill）
Analysis
  -> consulting-analysis
Delivery
  -> deliver-enterprise-report
```

### plan-report-requirements

输入是已规范化且已授权的报告目标、范围、时间、指标口径引用和交付偏好。输出是有界的数据需求集合和能力需求，不执行查询、不选择数据源实现、不扩大 `ScopeGrant`。

### consulting-analysis

输入是 `GovernedEvidenceBundle`、充分性判断和分析请求。输出是可映射到 `AnalysisOutputEnvelope` 的事实、计算、比较、推论、建议、限制和交付提示。所有实质性主张必须绑定 Evidence ID；不得创建 Citation、Markdown 报告或图表文件。

### deliver-enterprise-report

输入是已验证的 Analysis 输出和 Evidence 已建立的 Citation Catalog。输出是可映射到 `DeliveryPlanResult` 的章节、表格、图表规格、限制和交付表面。不得新增事实、数字、权限、计算、实体、时间范围或 Citation。

## 失败语义

- 授权、范围或合同缺失：拒绝，不通过 Skill 推断补齐。
- P0 数据不足：返回明确的缺失项或受限结果，不补造数据。
- Evidence 冲突：保留冲突并禁止确定性结论。
- Delivery 无法表达可选图表：显式降级为表格。
- 输入不是所属层正式产物：停止并说明需要的上游 Artifact。

## 验证策略

- 使用 Skill 元数据和目录校验器验证可发现性与格式。
- 使用正向、负向和边界样例验证触发范围。
- 本批不运行后端、前端或回归套件，因为不修改运行时代码；最终需确认 Git diff 仅覆盖 Skill 与设计/计划文档。

## 后续 Gate

1. Owner 手工验证三类 Skill 的输出质量。
2. 单独批准版本化 DTO/Port 与 ADR。
3. 五层真实节点接通后，通过默认关闭 Feature Flag 接当前编排器。
4. 能力稳定后，由 LangGraph Adapter 消费同一接口。
