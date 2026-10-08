# 普通聊天记录查询的自动来源绑定修复

状态：Owner 已接受（2026-09-10），授权实施与真实 T03 验证。范围：修复普通聊天无法进入已有结构化文件查询能力的接线冲突。

实施验收：真实普通聊天请求 `0ca049a6-b211-435f-9101-d73487618e84` 已交付 19 行 / 7 列 / 19 引用；独立原文件 133 格比对与 19/19 行引用覆盖通过，桌面/手机真实 Vue 检查通过。局部去重 518 项通过，未执行全量回归。完整证据与测试清单见[修复验证记录](../reports/2026-09-10-automatic-record-source-binding-validation.md)。

## 已证实的原因

T03 原问题要求的字段已存在于知识库“采购款”的已发布《7.22采购款.xlsx》。原文件与当前发布索引均有 19 行精确牌号匹配；字段与历史行引用已经存在，本次不重新定义金额、币种、交期或其他业务口径。

2026-08-25 的接线约定只让显式选库的 `business.order.lookup` 进入结构化文件查询；未显式选库则走 DB。后续普通聊天合同改为服务端清除显式 KB/document 参数、使用 `all_authorized`，使这一文件查询入口无法从普通页面到达。当前 DB Catalog 不含 `order_by_brand`，于是有数据仍无法回答。

## 建议采用的最小规则

保持语义 Goal 为 `business.order.lookup`，不伪装为闲聊或另一种用户意图。只在第一次授权和执行绑定时选择来源，不在 SQL/检索失败后换数据源。

1. 当前 Catalog 已注册该确定性查询类型：保持现有 DB 路径及全部只读、字段、行级控制。
2. 当前 Catalog 未注册该类型，用户选择为自动/全部授权范围，且角色本来有记录查询和知识检索能力：允许在该账号可读、已发布的结构化文件资源中通过现有选择器选源，然后复用已有文件查询、Evidence、Analysis、Delivery。
3. 显式资源范围继续是硬边界；无权限、无已发布候选、过期快照、检索失败或证据不足时明确拒绝。模型不能更改来源绑定、业务标识或权限。
4. 不增加 SQL，不扩大用户权限，不新建第二条问答主链，不硬编码 T03、文件名或知识库 ID，不在后台替用户修改“知识/业务”偏好。

来源选择必须有单一依据：授权阶段决定可用来源并封存在原 ScopeGrant/请求版本中；后续 resolver、资源选择与入口分支读取同一已授权绑定，不再各自判断“客户端有没有传 KB”。任何不能由当前版本合同表达的部分应先补充明确的版本化约定，不临时改写已签发的 grant 或 envelope。

实现沿用 `AuthorizedScopeGrant` 已有 Goal、capability、source、KB/document 集合及其 hash，不增加传输字段。Container 从当前 `QueryCatalog` 提取不可变的已注册类型集合；Query Routing 使用同一个服务端 `ContextPacket.effective_query` 的确定性槽位结果，原始模型输出不能选择来源。Catalog 内容属于现有 `RuntimeSnapshot.configuration_version` 配置指纹。

初始 grant 只表达逻辑授权上限。已发布版本的可用性仍由原 Execution 的 `EligibleKnowledgeBaseResolver`、snapshot capture 与资源选择器确认：无发布候选明确返回 `RESOURCE_ROUTING_NO_CANDIDATE`，异常或版本变化关闭本次执行，不能改为 DB 或改写 grant。后端读取、Evidence 入口和 Delivery 的同一个实时访问 guard 读取该文件绑定，复验当前记录查询与知识检索双能力以及原 identity/session/source/KB/document/row/field/紧急停用约束；撤销任一权限仍拒绝。

## 配置与验证

Owner 已接受的来源绑定合同在实施中补全为 Goal Registry revision `2026-09-10.1`，不增加层间 DTO 字段或变更 RoutePlan/ScopeGrant/SSE schema。配置可选项 `structured_file_evidence_kinds` 仅允许 `business.order.lookup` 声明 `[governed_document]`，其数据库默认要求仍为 `[business_record]`。第一次正式 RoutePlan 生成前，Query Routing 读取原 grant 生成来源对应的需求；validator 在生产的计划生成与执行解析两个调用点都接收该原 grant，检查 ref/hash 并强制 exact kind。文件/数据库种类不能互换或混用，澄清/拒绝状态也不能伪造文件来源。既有 Evidence adapter 不再承担改种类职责，原 grant/hash 不变，原生附件继续为 `temporary_attachment`。

这是已接受方案“首次 grant 选择文件，复用既有 Evidence/Analysis/Delivery”的合同补全。实际缺口证据为请求 `5bc2cd17-951d-41a3-9f41-7306e0e58b8f`：选中授权资料并检索 19 条后，原计划仍要求 `business_record`，而知识检索的 Evidence adapter 只接受 `governed_document`，产生 `ANALYSIS_PRIMARY_EVIDENCE_UNAVAILABLE`。修复落在首次计划与正式注册表，不能在 Evidence 阶段静默篡改需求。

独立默认关闭开关 `FF_V2_AUTOMATIC_RECORD_SOURCE_BINDING_V1`。开启依赖原 QueryEnvelope/RoutePlan、授权资源选择、已发布版本固定、记录查询与知识检索能力、现有文件查询主路径；根 `.env` 为运行权威，examples 与 YAML 镜像按仓库规则同步。关闭恢复本轮开工时的 DB/显式文件分流。

验收先覆盖：普通请求去除显式资源参数后仍能在授权范围内选文件；已注册 DB 查询不改变；无权限/无候选/无字段/超时不得换源；确定性标识、快照、引用身份不丢；关闭回滚；跨账号与多库隔离。

最后使用 admin 原问题走普通聊天的完整 SSE 链，核对精确 T03 记录、请求字段、引用文件/行及历史恢复。诊断记录保持隔离，不能以内部显式选库测试代替普通聊天验收。通过此例后再验证同类牌号、订单号以及知识问答，暂不运行全量测试。

## 本次一起修复但不依赖此决策的缺陷

- 页面保留并检查澄清凭证 `expires_at`，避免旧凭证阻塞新问题；后端继续拒绝失效凭证。
- Fixed E0 复用同一已核验 AnswerView 的确定性交付文本，让非流式、文本摘要和历史内容不再为空；不增加新事实。

当前知识问答的语义归纳策略仍需单独审查；此来源绑定修复不声称自动补齐该能力。
