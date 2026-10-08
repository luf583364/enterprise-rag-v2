# 数据库审计、正式查询主链与住宿标准检索复核

日期：2026-09-11。本文记录本轮子任务的已验证范围，不代表全项目全量测试通过。全部数据库故障注入使用合成业务行、显式审计测试替身或临时 SQLite；没有修改真实账号授权、业务数据、知识库发布版本或原索引。

## 数据库审计修复

- `DbService._record_audit` 将“写入审计 outbox”与“汇聚到 sink”分开。无法持久入队时抛 `AuditPersistenceError`，不返回业务行，也不悄悄改成另一种写入路径。
- 已持久入队但 sink、读取待办、失败标记或交付确认发生故障时，保留可重试记录并记录安全告警。汇聚成功前不假定已交付；进程重启后可重放。
- `NullSink.record_audit` 不再能确认强制审计成功。显式测试替身须实现实际记录；query/span 的可选遥测仍可使用空 sink。
- JSONL 的审计写入执行 `flush` 与 `fsync`。普通 query/span 写入没有被改造成强制数据交付门禁。
- outbox 失败信息只保留异常类型，避免原始连接错误、SQL 或数据出现在告警记录中。
- 全量顺序回归进一步发现 Alembic 的 `fileConfig` 默认关闭进程内已存在的应用 logger：先运行迁移再运行审计测试，会稳定复现 12 项告警日志为空；拒绝交付与 outbox 保留本身仍通过。现已明确 `disable_existing_loggers=False`，新增迁移日志回归；连续执行迁移、数据库路由、目录策略和强制审计的 7 个测试文件全部通过。未删除告警断言或放宽持久化门禁。

同类模式检查：`BusinessService._record_audit` 也存在吞掉 sink 异常的代码。本子任务未修改该服务，已提交主任务跟踪，不能据此报告业务分析审计也已完成修复。

## 单一数据库执行进入五层主链

新增 `GovernedRecordLookupPrimary`，入口接受已有 `QueryEnvelope`、`RoutePlan`、`AuthorizedScopeGrant`、`ContextPacket` 及对应 Analysis Directive/Decision。入口不重新理解用户、不读取第二份记忆、不重新选择数据源。

1. 在调用 SQL 前，校验请求与 scope 对应并编译单个 `business_lookup` 执行节点，精确绑定已授权 db slot、运行版本与上下文。预算只有一次数据调用。
2. 使用 `DatabaseQueryAccessFactory.bind` 及 `AuthorizedDatabaseQueryService`，保留执行前、SQL 后和交付前的实时授权检查。
3. 经现有 `PlanExecutor`、`CurrentOrchestrationRuntime`、`ExecutionEvidenceOrchestrator` 生成正式 ToolResult/Evidence；没有先执行再伪造 ExecutionPlan 的影子链路。
4. 复用现有 Analysis 验证与正式 Delivery 组件。新增的 `BusinessRecordDataViewProjector` 只从快照引用且哈希一致的 Evidence 复制单元格，不查询数据库。
5. 必须产生正式数据表及规定的限制说明；Evidence、Analysis、表格投影或交付授权失败均不回退到原始 SQL 行。

返回值为 `GovernedRecordLookupPrimaryResult(view_model, compatibility_text, citations)`；`citations` 直接取自同一 `AnswerViewModelV1`，没有第二份引用映射。

### 数据更新时间

复核发现原 DB ToolResult 没有权威 `data_as_of`，而全局 Evidence 规则拒绝 freshness unknown 的 business_record。这会导致 SQL 成功但正式主链无法交付。

本轮按主任务确认的边界，仅在单次数据库记录查询的 admission policy 中允许 unknown，并强制在正式交付中展示：

> 来源未提供数据更新时间；以下为本次查询返回的记录。

没有使用查询时间冒充数据更新时间，没有修改 analytics/global freshness policy。缺少该说明即拒绝交付。

### 失败语义

`classify_db_result` 同时供 BusinessLookupTool 和 LegacyCapabilityProjector 使用：无行是 empty；已按策略截断的有效结果可交付并显示截断说明；未知 warning 保守失败且不暴露原文。SQL 执行后的 `QueryPolicyError` 也经过同一分类，避免被 PlanExecutor 通用异常处理吞成无意义的错误。

关键 code 包括 `AUDIT_PERSISTENCE_UNAVAILABLE`、`GOVERNED_RECORD_LOOKUP_EMPTY`、`GOVERNED_DATABASE_ACCESS_DENIED`、`GOVERNED_RECORD_EVIDENCE_NOT_READY`、`GOVERNED_RECORD_ANALYSIS_NOT_DELIVERABLE`、`GOVERNED_RECORD_TABLE_NOT_DELIVERABLE`、`GOVERNED_RECORD_FRESHNESS_LIMITATION_MISSING`。`bind` 及最终复验拒绝保留授权异常原有 code，并写入仅含 code/阶段/是否执行的安全 span；它不是第二次 SQL 审计。

## 跨模块验证

2026-09-11 运行 15 个相关测试文件，结果 **201 passed in 18.59s**；相关修改 Ruff 检查通过。包括数据库审计、数据库授权、工具 DTO、PlanExecutor、Execution/Evidence、Analysis 适配和 Delivery 回归。

新 `test_database_routing_delivery_integration.py` 使用真实临时 SQLite IdentityStore、登录会话、正式角色能力及 ResourceAuthorizationStore，依次经过 V2 ScopeRegistry Provider、GoalRoutingService、RoutePlanService、GoalExecutionResolver 和新数据库主链。没有手工拼装允许的 grant 或 plan。

- 仅授权 sales_db、没有 KB grant 的 analyst：精确 sales_db 查询，SQL/审计各一次，表格/引用/限制说明交付。
- 显式 super_admin：即使同时授权 LF 分析源，记录查询仍绑定 sales_db，没有误接 LF 源。
- 没有资源授权、仅有 express_db 授权：路由拒绝，不执行 SQL，不改走其他源。
- 额外故障注入：审计无法持久化、SQL 后撤权、交付前撤权、过期 grant、未绑定上下文、缺失 Directive、缺失强制说明、无结果、结果截断、未声明额外列、Analysis 不交付，均有断言。

边界：当前正式角色管理要求每位用户保留内置基础角色，而所有内置基础角色都包含 `knowledge.query.execute`。因此上述“数据库专用用户”指资源仅有数据库；功能能力本身完全没有知识问答的情形另由窄测试替身覆盖，本轮未修改这一角色管理规则。

## 住宿标准问题的只读证据

复核请求：`ac28750c-ee81-41cb-a2bb-ec03438ee142`，问题“正常公司员工出差住酒店的标准是多少啊？”。来源为 policy-v2 的《出差.png》，document_id `1e399641e8214ab99ae85df7088f96e4`。

当前固定发布版本为 `release-2c88d55c170149d4b287b5b4bcaf27b6`，文档索引为 `document-index-0416c1f5c0d540518499b8dec0e7a184`。只读 SQLite 检查及发布 artifact 均确认该文档存在 **94 个已嵌入 chunk：1 个正文、93 个表格文本行**。同一发布版本的 TableFact 索引为 0 条。原图确实包含国内城市与员工级别对应的住宿标准表，不能把本次失败归因为整图未 OCR 或未建立任何表格索引。

### 已发布表格存在语义丢失

- 大标题“出差补助标准(参照最新国家规定公务员标准)”被用作所有列名，重复列追加 `#1` 至 `#4`。
- 真正的“项目 / 地区与类别 / 高级经理级及以上 / 其他级别”被当作普通数据行 `r1`。
- 标题被误识别为“塔城地区”；部分跨页行还存在位置错乱。
- 示例：北京一行保留了 650、500；海南一行保留了 500、350。但单独检索这些行时，缺少能说明两列分别对应哪个员工级别的列头。

现有表预处理采用首个非标题多值行作为列头，然后由 `table_text_renderer` 独立按行生成向量记录。发布结果说明表头在该边界没有形成正确结构；仅凭现存索引不能进一步断言损坏全部来自 OCR 提供方还是预处理，因为原始 OCR 响应未保留在本次诊断材料中。

### 复放定位

在上述固定 collection 上，只将原问题发送给既有 embedding 服务，原文仅在本地 reranker 评分，没有调用生成模型，也没有改写向量。结果保存于 `logs/knowledge-runtime-diagnosis/policy-hotel-readonly-retrieval-replay.json`。

原问题被判为 single_fact，预算为候选 15、重排 8、上下文 4。复放中两个正文的重排分数与旧请求最终引用完全一致：国外出差 0.775678，国内出差正文 0.104275。

| 记录 | 向量排序 | 重排/上下文结果 |
| --- | ---: | --- |
| 国内表海南行 r46 | 8 | 重排第 3，进入上下文；有 500/350，但缺少可解释两列的表头 |
| 国内表北京行 r2 | 31 | 未进入 15 个候选 |
| 国内表真正表头 r1 | 68 | 未进入候选，员工级别与金额的对应含义丢失 |

因此不是“所有国内表格都被裁掉”：一行已经进入检索上下文，但表头与行拆散；正常检索预算进一步使关键表头无法与它一同进入 Evidence。旧答案最终引用两个正文，输出了长期租房、海外住宿等例外条款。Analysis 对是否回答了价格与适用范围的校验不足是另一个问题，已同步给主任务负责该模块的子任务。

旧请求没有保存完整 Evidence/Analysis 比较记录，只有最终 events 与部分耗时；以上是相同固定索引及现有检索组件的只读复放结果，不冒充旧请求完整输入快照。引用预览的 2000 字截取也不能被当作模型证据截断证明。

### 已实施的表头接线修复

`preprocess_table` 现在只从表格开头识别标题，能识别 OCR 把合并标题重复到每一列的情况；正文里的稀疏单值行不再改写全表标题。依据明确的 merged_ranges 保留多行表头与层级名称，不凭业务词猜测表头或移动数据单元格。这一修复只影响后续解析和候选重建。

既有发布数据采用同一 RetrievalService → RetrievalPlanner 执行端口修复上下文：仅对所有列名均为重复标题的旧 `table_text`，在原固定 collection、文档、表内读取原始起始两行，作为独立 Evidence 交付。每个新增项保留原始 chunk ID、revision、release、source_span；不把推测的列名写回旧金额行。

补充读取受以下约束：最多 4 张入选表；同文件只读一次，`list_by_file` 使用兼容的可选 limit，最多读 513 条用于检测 512 上限；起始行与命中行一起占用既有 context_top_n 和 token 预算。同表去重；无法满足预算则返回明确 `KNOWLEDGE_BASE_TABLE_CONTEXT_BUDGET_EXCEEDED`。发布外 chunk、跨 KB/文档、版本不符、原起始行被过滤或不可用时明确失败。重排结束后、额外读取前再次校验当前权限；既有 Evidence 入口与交付权限复验继续生效。

没有新的模型调用、重试或切换数据源。`VectorStore.list_by_file` 只新增兼容可选限量参数；运行时 Evidence/SSE DTO 未变化，不另建治理链。不新增功能开关，此处修复既有 pinned retrieval 路径；未固定版本的兼容路径行为不变。

包含 SQLite/内存限量、metadata 筛选和严格 4 槽上下文用例的相关回归 **83 passed**，其中新表头测试共 **19 passed**。新增表头的全部原文参与 token 估算；测试用超过预算的长表头与能装入预算的命中行证明不会只计旧行或静默截断。扩大 SQLite 持久层检查时发现两个旧 Alembic head 断言仍为 0042，实际迁移为本轮主任务的 0043；已交主任务迁移负责人处理，与表格修复无关。相关 Ruff 检查通过。

真实请求 `801bee42` 已确认同一发布的 r1 表头、r2 北京、r46 海南完整进入 Evidence；候选未引用独立表头 ID 时，现有核验仍拒绝，未为恢复回答而放宽证据校验。最终回答与条件澄清由 Analysis 修复任务继续验收。

可审阅的结构差异保存在 [住宿标准旧表结构修复预览](2026-09-11-policy-table-header-draft.md)。它来自已发布文本的矩阵复现，不冒充重新 OCR 的产物，不可直接发布；旧 OCR 响应/合并几何和缺失 r82 未被臆造。本轮没有改写原图、旧索引、真实发布指针或住宿业务数值。跨页单元格错位仍应在原图重建候选时核对，不能通过运行时猜测移动字段。

## T03 的 Profile 候选与数据版本复核

请求 `9c17cddd-fd43-4020-9c1f-17fd099401a2` 的 Profile 语义候选为 `xlsx`、`PP`、`policy-v2`。没有 `procurement-v2` 并非漏召回：只读真实存储确认该库没有 active_release、没有 ProfileVersion、没有 Release，仍为 legacy 状态，不能进入正式已发布快照。

第一候选 `xlsx` 的显示名称正是“采购款”，其发布版本 `release-5682f7ba9aba476d820b3c95d2c42843` 绑定 Profile“外贸采购款台账”。该库与 `procurement-v2` 中《7.22采购款.xlsx》的原文件 content_hash 相同，均为 `c1a33ac09e3e686469f80ffbd93d3719c3275d78bb4b8ca813adc7f872343ce1`。正式 `xlsx` 文档为 `69052861e7f844b1aa48b2343d4e4822`，其固定 collection 内有 91 条记录，其中 T03 精确匹配 19 行。

这 19 行的表头已保留成交方式、数量、销售单价 USD、销售总额 USD、采购单价 USD、采购总额 USD、交期，不属于本次住宿表的重复 caption 缺陷。无需改 Profile、发布 legacy 库或扩大授权来找到资料。

实际阻塞点在随后 Profile 候选重排：已保存诊断明确记录既有 `glm-4-flash` 调用在 15.03 秒发生 TimeoutError。现有工厂已有独立 `knowledge_base_rerank_model` / `knowledge_base_rerank_timeout_seconds` / `knowledge_base_rerank_retry_times` 端口，但该次配置未显式指定模型，继承旧 rewrite_model；15 秒来自既有专用默认。主任务正在同一提示、同一 15 秒预算内对照模型，不能在对照结果前断言延长超时或换模型一定解决问题。

本子任务未调整模型或超时，也未新增 fallback。补齐工厂测试，验证专用模型、超时和 retry 独立于回答/改写配置，显式 retry=0 不被吞掉，并且创建重排生成器不改写原配置；相关重排与表头用例共 30 项通过。
# 组合请求补充：订单记录与相关制度（2026-09-11）

`GovernedKnowledgeRecordCompositePrimary` 复用单记录主路的 `_run_evidence` 与
`_deliver_evidence`，以一个正式 ExecutionPlan 执行一笔注册数据库查询和选中的
1～3 个已发布知识库。每个节点使用自己 Goal 的 query、goal_id、精确来源和要求，
保留同一原始父 ScopeGrant。前置绑定和最终交付分别复验数据库权限及知识快照权限。

两类结果统一进入一次 Evidence、一次 Analysis 输入、一次 ClaimVerifier、一次
VerifiedSnapshot 和一次 Delivery。结构策略只产生数据库精确标量，知识策略仅从
DocumentSupport 产生制度事实；两者共享原始输入对象及预算，不克隆或重封装输入。
不推断制度自动适用于查询的订单。交付在已有数据库表格旁呈现经过验证的制度内容，
复用 Evidence 生成的同一份引用目录。

所有必需节点均须成功并贡献已入场证据，全部 requirement 须 covered/limited，任何
admission rejected 都停止交付。缺失更新时间仍使用原有明确限制说明；全部制度候选
被核验拒绝时，不能只展示数据库查询结果。失败对象增加实际终止阶段与是否调用执行的
标记，供聊天诊断保留真实位置。

新增组合测试 16 项通过，覆盖 1/2/3 知识库、真实临时 SQLite 超级管理员授权经
GoalRouting/RoutePlan 到混合交付、单次各阶段与原始输入对象、知识库 timeout/empty/
错误发布版本、数据库空结果、前置及交付撤权、验证时数据库撤权、已成功工具的证据
入场拒绝、候选预算不足和过期快照。模型与数据库行均为合成数据，没有外部服务调用。
连同原单记录、Delivery、节点授权、路由集成与知识策略回归共 **124 项通过**。

组合配置及 Chat/Container 接线由根任务集中完成。本补丁没有修改真实授权、已发布
内容、索引或数据库业务行；下一步仍需真实会话验收。

真实 `composite-8140e172-0345-4e60-8491-4724ac5b4868` 中，路由模型已正确区分
订单与住宿报销问题，但全局实体解析合并了两个 Goal 的 `entity_mentions`，把知识
Goal 的“出差住宿费用报销标准”变成整个请求缺业务实体。现已在组合开关内修复实体
归属：同一语义候选的 DB 子问题和自身 mentions 进入确定性业务实体解析，知识名称
保留在知识子问题中。Knowledge Goal 与其 Evidence requirement 不携带业务 entity
refs，DB Goal 保留自身注册实体，禁止向父 grant 补入知识侧实体。原问题和 DB 子问题
的确定性记录标识符必须一致，未归属顶层词、未解析额外业务实体或被改写订单仍拒绝。
DB query_type 和数据源从 DB 子问题解析，知识子句的“物流”不能改绑 express_db。
额外修复显式选知识库时组合误套用单记录文件路径的问题：已启用组合仍给 DB 节点绑定
精确注册数据库，单记录显式选文件的旧语义保持不变。新增实体归属/显式选库测试
**22 项通过**，含注册实体只在 KB、只在 DB、两侧不同、未知归属、两侧缺权限、开关
关闭与单文件回滚；先前连同 GoalRouting、授权、自动
选文件、真实身份路由、确定性解析及结构策略回归 **206 项通过**。

后续真实组合请求的 SQL 与知识执行已成功；知识模块已补请求局部、绑定原
AnalysisInput 哈希的已批准知识子问题，保持原始混合输入及同一次验证，不通过伪造
或裁剪原 Evidence 修补。当前系统性实体隔离、独立 reviewer 新增 9 项、原路由及
解析器和请求局部混合 Primary 共 **153 项通过**。最后补了模型错误挪动原始业务实体
限定的防线：复用既有组合连接词与确定性标识符定位原始订单子句，其注册实体不得从
DB Goal 消失；无法确定性定位时，实体不能仅被分配给知识 Goal，需要澄清。
真实验收结果由根任务报告更新；根任务已确认 `efc6d713...` 组合真实链成功，最终全量
门禁及重复叙述去重由根任务集中执行。
