# Report Delivery Snapshot v1

状态：D6 已实现；受治理报表叙事已通过可回滚开关接入验证环境。

## 目的

`ReportDeliverySnapshotProjectorV1` 是 Delivery 报告出口的纯投影边界：

```text
AnswerViewModelV1
  -> ReportSnapshot
  -> one ReportRenderModel
  -> HTML / PDF / XLSX / CSV
```

它只读取已经通过 Analysis 验证、Delivery 绑定并按当前回答权限完成脱敏的
`AnswerViewModelV1`。它不能读取数据库、向量库、Artifact 内容、会话记忆或工具，
也不能重新计算指标、扩展授权范围或生成新的 Citation。

## 输入与输出

输入：

- 完整且 hash 有效的 `AnswerViewModelV1`；
- 当前认证主体的 `created_by`、`created_by_role`；
- 可选 `release_id`。

输出：

- 现有持久化合同 `ReportSnapshot`；
- `source_snapshot.answer_view_model_hash` 绑定来源 View Model；
- `content_hash` 绑定 metrics/charts/tables/narrative 与治理元数据；
- `created_by`、`created_by_role` 供现有 `ReportAccessPolicy` 执行 ownership-first
  访问控制。

只允许 `ready` 或 `partial` View Model。若任一 `DataTableBlockV1` 仅含预览行，
投影必须失败；本层不会为补齐表格再次查询 Artifact 或数据源。

## 数据与脱敏规则

- 表格单元格只使用 Answer View 的 `formatted_value`；
- `masked` 固定投影为“已脱敏”，不会保留或恢复原始值；
- `missing` 与 `conflicted` 分别投影为“缺失”和“存在冲突”；
- 列单位写入稳定列标题，指标单位保留为独立字段；
- Citation 只保存 Evidence 层已经发布的安全 locator；
- Answer View 没有独立统计周期时，报告起止日期使用 `data_as_of` 日期，并在
  `period_semantics` 中明确记录，不推断业务周期。

## 四格式一致性

`ReportDeliveryExportServiceV1.render_all()` 每次调用：

1. 只调用一次 snapshot projector；
2. 只构建一次 `ReportRenderModel`；
3. HTML、PDF、XLSX、CSV 都消费该模型；
4. 每个导出结果都携带相同 `snapshot_content_hash` 和 `render_input_hash`。

格式约束：

- HTML/PDF：正式导出不截断冻结表格；打印 CSS 重复表头并避免拆分单行；
- XLSX：冻结表头、数值格式、来源/限制说明、Snapshot Hash 与 Render Input Hash；
- CSV：稳定中文七列、UTF-8 BOM、中文标题与单位；
- PDF：只消费同一次 HTML 正式渲染，不重新查询或重建报告。

## 运行时和回滚

`FF_V2_GOVERNED_REPORT_NARRATIVES_V1=true` 时，投影器把 Answer View 中已经
闭合的 Summary/Key Finding 复制为 `ReportNarrativeSnapshotV1[]`。每一项必须保留
Claim、Citation、Evidence ID 与 Claim-text hash；维度页叙事还必须绑定唯一 Data View。正文不在
Delivery 或 renderer 中重写。该开关依赖 `FF_V2_DELIVERY_VIEW_MODEL_V1`，不依赖
PDF 开关，因为 HTML/XLSX 也消费相同快照。关闭并重启后恢复原单段 narrative
投影；历史 typed 快照仍可读取。

当 Analysis Directive 的 `analysis_kind=report` 或 `requested_output_shapes` 含
`report` 时，既有 Delivery observer 使用 artifact surface 生成 Answer View；聊天入口
随后调用 `ReportService.save_from_answer_view()` 持久化快照。普通问答继续使用 chat
surface，不会因为开关开启而自动生成报表。

持久化字段为 `report_snapshots.narratives_snapshot_json`，由 Alembic revision
`20260812_0022` 增加。内容参与治理 hash，四格式继续共享同一 snapshot/render hash。

## 先前 D6 边界说明

D6 添加的是可注入的应用层端口与纯导出服务，没有把新路径接到真实用户主链，
因此本批不新增 Feature Flag。现有报告 API、权限策略和 Legacy 输出保持不变。

后续若把 `AnswerViewModelV1 -> ReportSnapshot` 接入主链，必须另行：

- 增加默认关闭的 `FF_V2_*` 开关及四处配置镜像；
- 从已认证请求传入 actor，不接受客户端伪造 owner；
- 使用现有 `ReportAccessPolicy` 校验预览、导出状态与下载；
- 覆盖 enabled/disabled、ownership、审计、回滚和隔离测试。

关闭未来运行时接线时，本文件定义的纯投影与历史报告读取仍可保留，不需要迁移
或重算已有快照。
