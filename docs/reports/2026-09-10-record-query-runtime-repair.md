# 普通聊天记录查询修复与验收

状态：**真实 T03 普通聊天请求已完整交付并通过原文件校验**。19 行、7 列、133 个单元格和 19 条行引用均核验一致。Owner 先批准[来源绑定方案](../decisions/2026-09-10-automatic-record-source-binding-repair.md)，随后另行批准[admin 单用户采购款 QUERY 授权](2026-09-10-admin-t03-access-preview.md)。该授权已通过既有受控接口执行，授权版本为 29，有效至 2026-10-10 23:59:59（北京时间）。

## 故障链

T03 并非无数据或缺少字段定义。[原文件和当前发布索引](2026-09-10-t03-published-data-trace.md)均有 19 行精确匹配和所需七列。

1. 普通聊天入口清除显式 KB/document 参数；旧文件查询分支却依赖这些参数，导致牌号查询误入未注册 `order_by_brand` 的 DB Catalog。前一轮只纠正了错误提示，未恢复文件入口。
2. 文件入口恢复后，真实请求 `c9d8e666-341d-4aef-bc9d-f0b43bd9881c` 保持 `business.order.lookup` 并进入 `doc`，但实时权限守卫硬要求 `knowledge.question_answer`，把已获双能力授权的文件查询误判为撤权。已修复该接线，同时保留实际撤权、身份、版本、行列及来源复核。
3. 同次请求只有 `policy-v2` 出现在授权发布快照中。随后以只读 SQLite 和真实 ResourceAuthorization resolver 核实：授权版本 28 的 admin 可查范围确实只有 `policy-v2`；`xlsx` 自 2026-09-01 北京时间 10:02:47 起为销售部 QUERY，admin 无正式部门成员关系、无单独 QUERY 授权。这是资源授权缺口，不能通过改为 legacy、跳过守卫或扩大检索范围来“修复”。销售部已有有效成员鲁峰（`dhe04750`）具备原有查询权限。
4. Owner 批准个人授权后，真实请求 `5bc2cd17-951d-41a3-9f41-7306e0e58b8f` 正确选择 `xlsx`，检索、重排和上下文各保留 19 行（3675 tokens），未删行；但正式 Goal 固定要求 `business_record`，文件 `knowledge_search` 的证据为 `governed_document`，Execution→Evidence 适配器因此没有可满足的需求，终止为 `ANALYSIS_PRIMARY_EVIDENCE_UNAVAILABLE`。现已按批准的来源规则，在首次 RoutePlan 中生成与原 grant 对应的证据需求；Goal Registry revision 为 `2026-09-10.1`，validator 强制校验文件与 DB 的准确对应，没有在 Evidence 层事后改证据种类。

## 已完成的独立修复

- 旧会话的澄清凭证在发送和重试前检查 `expires_at`，已过期或无效凭证从前端临时状态移除；后端拒绝失效凭证的规则保留。
- Fixed E0 从同一已核验 AnswerView 生成兼容文本，避免 SSE 有结构化答案但非流式返回及历史正文为空。
- Fixed E0 在 Snapshot 验证后接上既有 `DocumentTableDataViewProjectorV1`，复用七列表格和行引用能力。真实 T03 所用 DocumentRagPrimary 原本已有该投影器。
- 前一轮的本地 reranker 启动预热、确定性业务标识裁决及安全失败日志保留。

## 验证方法与边界

真实诊断使用 `apps/api/.venv/Scripts/python.exe`、当前配置和实际已登录账号的服务端身份，调用普通聊天 API 函数及实际服务。请求没有显式 KB/document 参数，不给模型提供额外权限。SSE、查询记录和 spans 保存于忽略目录 `logs/knowledge-runtime-diagnosis/`。

诊断进程停用聊天历史写入和 replay/bad-case 自动写入，不修改用户对话；这不是通过已登录浏览器发送的 HTTP 验收。最终须对真实交付表格与原始 Excel 逐行、逐列、逐引用核对，不能用模拟表格或直接索引命中替代。

知识问答的语义归纳策略仍是独立待办；当前原文摘录与结构化记录投影恢复，不等于通用知识问答语义能力已经补齐。

## 最终真实结果

- 请求 `0ca049a6-b211-435f-9101-d73487618e84`，使用截图原问题和 admin 当前授权；客户端资源参数为空，由服务器从 `all_authorized` 选中已发布 `xlsx`。
- Goal 保持 `business.order.lookup`，能力为 `knowledge_search`，正式证据需求为 `governed_document`；实际检索结果经过原实时 guard、发布成员核验、Evidence admission、sufficiency、Claim/Snapshot 核验和 Delivery。
- 完整事件：`start → context → route → retrieval → answer_delta → citations → answer_view → done`。没有 error 或传输 warning，`AnswerView.status=ready`，终态 `DELIVERY_PLAN_READY`。
- 一张表、19 行、7 列、19 个 Citation。独立读取原始 XLSX，对照 133 个原始值及显示值，`mismatches=[]`，19 行 source_span 对应全部正确。校验器未复用生产表格投影算法。
- 使用实际 Vue AnswerViewRenderer 渲染捕获结果；1440 和 390 宽度各检查 133 个单元格，显示值一致、无页面横向溢出、无 JS 错误。窄屏表格可横滑访问末列。该隔离渲染不调用业务 API 或外网。
- 此次请求耗时 28.812 秒，包含 Query Understanding 与本地检索/重排；这是单次诊断值，不能视为稳定性能指标。
- 交付保留了原证据时效性限制：当前无法确认数据更新时间，结果只证明当前已发布文件中这 19 行的内容，不能被解释为实时数据库库存或实时销售状态。修正了通用时效性提示把知识库来源误称“附件”的文案，未改变限制事实。

诊断文件均在忽略目录，未写用户聊天历史：

```text
logs/knowledge-runtime-diagnosis/order-0ca049a6-b211-435f-9101-d73487618e84.events.json
logs/knowledge-runtime-diagnosis/order-0ca049a6-b211-435f-9101-d73487618e84.events.acceptance.json
logs/knowledge-runtime-diagnosis/order-0ca049a6-b211-435f-9101-d73487618e84.events.visual/results.json
logs/knowledge-runtime-diagnosis/order-0ca049a6-b211-435f-9101-d73487618e84.events.visual/table-1440.png
logs/knowledge-runtime-diagnosis/order-0ca049a6-b211-435f-9101-d73487618e84.events.visual/table-390-right.png
```

## 配置与回滚

新增 `FF_V2_AUTOMATIC_RECORD_SOURCE_BINDING_V1`，类型和 example 默认 false；Owner 批准后的本地 `.env` 和 local YAML 为 true。依赖原 QueryEnvelope/GoalRouting/ScopeGrant/RoutePlan、授权资源选择、发布快照和 DocumentRagPrimary。启动配置校验会拒绝缺少前提的组合。

运行进程须重新加载配置；关闭该开关并重启恢复原 DB/显式文件分流。该开关不能关闭 RBAC、实时复核、发布版本固定或证据验证。没有数据库 schema 迁移、索引重建或远程 SQL 变更。

前端需加载更新后的资源。定向前端测试 59 项，以及 DeliveryBlocks 9 项（共 68 项）、最新 TypeScript/Vite 构建、改动文件 ESLint 已通过。来源绑定、实时守卫、证据合同和原生附件的 [27 个文件共 518 个去重节点](2026-09-10-automatic-record-source-binding-validation.md)已分组通过；Fixed E0 表格/文本另有 82 项局部回归，与前者存在交叠，不将这些后端分组数相加。

本地 API 的 WatchFiles 已重新加载源码并完成模型预热，随后 `/readyz` 返回 200。该健康检查只确认进程可用，不能代替 T03 数据交付验收。此次没有运行全量测试或执行合并发布。
