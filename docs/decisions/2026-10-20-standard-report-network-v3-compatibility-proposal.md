# 标准报表接入网络 QueryEnvelope v3 的兼容修补

状态：**2026-10-20 负责人已批准标准报表 V3 兼容修补，进入实施；真实验收尚未通过。**

## 已复现的问题

正常网络会话已经使用 `query-envelope.v3`。2026-10-20 15:09，admin 在新建空会话中请求
“生成2025年6月销售月报”，路由成功，但创建报表任务前出现
`ValidationError: sidecar requires a QueryEnvelope schema`。

请求 `f32c3dda-bf4f-4022-b7fa-2d29504ea3fd`，pending 坏例
`fa09b121-fc03-4952-a7a0-24092939fb8c`。实际异常位于
`ReportRequestResolution.build_plan → ReportRequestPlanV2` 继承的 V1 校验器。
该校验器仅允许 v1/v2；下游 `GovernedAnalyticsExecutionInputV2` 又仅允许 v1/structured，
只修改第一处仍会在下一层失败。

证据保存在 `logs/integrated-agent-20261020/`：

- `r2-report-v3-runtime-failure.json`：实际异常位置及 pending 坏例。
- `r2-cny-first-request-diagnostics-2.json`：执行拒绝、报表任务为 0；网络审计只有正常 admission，
  `egress_decision` 为 0。没有进入业务查询、Analysis 或 Delivery。
- `r2-report-envelope-v3-before-2.xml`：4 个纯合成失败、0 error/skip，exit 1；
  销售月报、季报和物流日报均由真实 V3 builder/resolver 构建，在 sidecar 拒绝；
  另一个合法标准 report-window 输入在 Execution 白名单拒绝。网络和数据库连接被阻断。
- 首轮探针误用了 fixture 不支持的会话 ID，前三例不是产品失败；原始日志/XML保留。
  修正为既有 fixture 的 `conversation-1` 后才得到上述四个有效复现。

## 请求批准的范围

仅恢复**标准报表**对已上线网络入口 V3 的兼容，继续沿
`Query Routing → Execution → Evidence → Analysis → Delivery`。
不新增业务口径、工具、数据来源、查询范围、网络许可或生成模型用途。

运行代码仅涉及两个现有校验点：

1. `apps/api/app/domain/reporting/request_plan_v1.py`：
   在标准请求允许集合显式加入 `QUERY_ENVELOPE_V3_SCHEMA_VERSION`。
   保留 ad-hoc 的精确 `QueryEnvelopeV2 + RoutePlanV2` 条件，因此 ad-hoc V3 仍拒绝。
2. `apps/api/app/application/governed_analytics_execution_input_v2.py`：
   在 `report_window is not None` 时，允许 V3 原始引用。
   原有 v1、structured 输入不变；普通 inline V3、QueryEnvelopeV2 和 RoutePlanV2 不在本次新增范围。

已批准的核心逻辑：

```python
# ReportRequestPlan 的标准引用集合
_QUERY_ENVELOPE_SCHEMA_VERSIONS = frozenset({
    QUERY_ENVELOPE_SCHEMA_VERSION,
    QUERY_ENVELOPE_V2_SCHEMA_VERSION,
    QUERY_ENVELOPE_V3_SCHEMA_VERSION,
})

# Execution 输入的现有校验器内
allowed_envelope_schemas = {
    QUERY_ENVELOPE_SCHEMA_VERSION,
    "structured-data-query-envelope.v1",
}
if self.report_window is not None:
    allowed_envelope_schemas.add(QUERY_ENVELOPE_V3_SCHEMA_VERSION)
# 原有身份、版本、授权、查询规格、来源和 hash 校验全部继续执行。
```

必须保留原 envelope 的 schema、ID、revision 和完整 canonical hash，包括 network context。
不得把 V3 标成 V1、删除 network context，或制造另一份 envelope 来通过校验。
sidecar 本身只持引用，不能声称它单独验证了引用指向的内容；构建器和消费者共同验证完整绑定。

## 关联修改与验收

- 更新 `docs/api/report_request_plan_v1.md` 和 `docs/api/sales_report_interaction_v1.md` 的限定兼容范围；
  更新操作指南，并在综合执行方案持续记录结果。
- `packages/shared-types/src/reporting.ts` 使用通用 `VersionedArtifactRefV1`，没有另一份白名单；
  仅需同步合同注释，无 DTO/SSE 字段或 parser 变动。
- 复用既有报告、Execution、artifact codec、Evidence、Analysis、Delivery、物流及定时测试，
  增加完整 V3 resolver → sidecar → 编译 → coordinator 的合成回归，不预先注入已经构建好的 report plan。
- 验证 v1/structured 旧路径；ad-hoc V3、无 report-window 的 V3、未知 schema、
  错 ID/revision、篡改闭包/hash 继续拒绝；确认全部节点原样保留完整 V3 引用。
- 技术门禁通过后，重新核对当前开发实例及并行任务，再执行一次正常月报 API；
  对照受控 API 的相同期间、版本和单位。保留 partial/limitations，不将技术一致性称为财务业务金样验收。
- 不新增 flag、配置、迁移或依赖；沿既有标准报表开关生效，不扩大数据外发。

## 风险与回退

主要风险是兼容范围意外扩大，或某个下游仍不接受原 V3 引用；通过上述负例与全链测试约束。
标准报表直接执行 coordinator，不经过普通 inline 的 AgentRunState/QueryEnvelope codec；
其另外存在的 v1 限制不在此补丁中修改。

代码回退仅撤销这两个校验点的兼容修改，不整文件恢复、不修改另一窗口工作、不删除报告或审计。
回退后新的 V3 标准报表会重新拒绝；含 V3 引用的执行 artifact 在旧校验器下可能无法重放，
不将回退承诺为“所有新历史产物仍可由旧代码读取”。保留不可变产物，必要时重新应用已批准兼容补丁。

此方案触及两个相邻层合同。依据负责人持续执行授权第 6 条，已先提交具体范围、复现与回退说明；
负责人随后明确选择“批准标准报表 V3 兼容修补（推荐）”。该确认只覆盖本文限定范围，不扩大数据外发或其他合同。
