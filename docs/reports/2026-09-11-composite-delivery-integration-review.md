# 组合查询终态与前端衔接独立复核

范围：本轮订单＋知识规则能力，重点复核执行前权限、交付前复验、SSE 拒绝到前端状态与消息的衔接。没有运行外部模型、改真实授权或进行全量测试。

## 发现并修复

1. **授权拒绝被前端分类为无数据或成功。** 实际张三请求 `3e5c55d1-05b2-43d5-b471-e3dfa25c9274` 的服务端输出为 `RouteEvent.flags.route_plan_disposition=reject`、`terminal_stage=authorization`，明确跳过执行与检索，返回“当前授权范围无法完成该请求。”后结束流。它没有 `ErrorEvent`。此前 `api/business.ts` 只考虑 ErrorEvent/Warning，导致含订单号的相同拒绝被标为 `no_data`，不含订单号的拒绝被标为 `success`。现在以最新 RouteEvent 的明确拒绝决定业务终态：授权阶段为 `permission_denied`，其他阶段为 `failed`。保留服务端正文；不依赖关键词推测权限结果。已有过程面板本身能够识别 canonical reject，因此该修复补齐的是业务结果状态。
2. **兼容 chat store 丢失仅 ErrorEvent 的用户说明。** `stores/chat.ts` 只把 message 写入 trace，空回答气泡显示“暂无可展示文本”。现在只在正文为空时显示服务端安全 message，错误 code 仍保留在诊断中，已显示正文不会被覆盖，Done 不把失败改回成功。canonical reject＋Done 也保持错误状态。当前主页面的 dialogue 适配器本来就保留 ErrorEvent.message，不能将此兼容路径遗漏当作所有主页面故障的原因。
3. **正式表格已经交付，却因没有旧 TableEvent 被判定无数据。** 真实组合 `04991827-abea-4168-8005-fb8cc0ef3621` 和 T03 `6bfdcd17-7ec7-476b-9675-6fa9a5b67184` 均使用 AnswerView 内的 data_table，分别为 partial 和 ready；没有 legacy TableEvent。此前含订单号的正式成功输出会被 business_lookup 分类判为 no_data。现在只认可 ready/partial 视图中的非空 data_table 为已交付记录，空表或无表的记录查询仍为 no_data；refused/failed 视图不能变成成功，canonical 授权拒绝优先。不产生第二份表格映射，继续由既有 AnswerViewRenderer 渲染。
4. **权限拒绝仍进入成功消息历史。** 主 dialogue store 原先仅将 business.status=failed 封存为 error，因此 permission_denied 会封存为 complete，并进入 completedChatHistory。现在权限拒绝也封存为 error，保留说明和业务拒绝状态，不写成功 assistant 镜像，也不进入下一轮成功历史。

## 边界结论

- Query Routing 的两个明确 Goal 进入 `knowledge_record`，Execution 通过唯一 PlanExecutor 调用已注册 business_lookup 与 knowledge_search；没有新增绕过五层的查询链。
- 组合编译检查父 grant、请求、角色、原始问题、已发布 scope；节点调用缩小到各自来源与独立问题。数据库访问工厂复验节点、计划、查询和当前真实权限。
- 任一必需节点失败、空证据、证据拒绝或没有可交付知识规则均终止，不能以数据库表单独交付成功。
- 组合结果进入 outbound consumer 前先复验知识库发布/授权状态和数据库当前授权。现有跨层测试覆盖数据库撤权发生于知识核验期间、知识库交付阶段撤权、审计持久化失败与伪造节点/运行版本，均不返回结果。
- 本次有界独立复核未发现新的 P1 越权读取路径；这不是对所有未来能力或任意动态组合的证明。后续报表等能力仍须接入已声明的统一扩展点。

## 验证

新建 `apps/web/src/stores/chat.error-delivery.test.ts`，先复现 3 个错误正文丢失失败以及 4 个 canonical reject 状态失败，再修复。新增 10 项覆盖：数据库/知识库拒绝、通用安全错误说明、已有正文保留、Done 后失败状态、主 dialogue 适配器、含/不含订单号的明确拒绝、不同终止阶段、历史拒绝文本恢复。

相关 6 个测试文件共 **52 项通过**，`vue-tsc -b` 通过。完整前端回归由主任务统一执行；本报告不替代全量结果。

正向复核另新增 `apps/web/src/api/business.answer-view-status.test.ts` 的 **14 项状态矩阵**，修前复现 5 个失败，覆盖 ready/partial 的非空表、空表与无表、没有正式视图的真实无数据、refused/failed 视图和授权拒绝优先；在 `chat.lifecycle.test.ts` 新增 **1 项权限拒绝历史隔离**。此次相关 4 文件 **56 项通过**，再次通过 `vue-tsc -b`。52 与 56 的覆盖有重叠，不能相加为独立测试数。真实捕获到实际浏览器的回放由主任务另一协作 agent 单独核验。
