# 装配、配置、P3 摄入发布与 P5 数据查询

基线 `audit-20261112-b01`。本附录只确认磁盘源码；没有导入应用、执行 SQL、上传、发布或启动任务。每张卡片的文件完整 SHA-256、函数起止行、直接语法调用见 [函数证据](../evidence/runtime-data-symbols.json)；全局声明、条件装配和配置读取点见 [后端清单](../evidence/runtime-data-inventory.json)。运行实例状态以主报告的证据为准，不能把端口存在等同本附录所有分支已运行。

## 实际装配入口

```mermaid
flowchart LR
  A[main.create_app / lifespan] -->|动态取依赖| B[get_container 缓存]
  B -->|构造调用| C[Container]
  C -->|读取| D[Settings 与 AppConfig]
  C -->|条件装配| E[SQLite 或 memory 状态仓储]
  C -->|注册| F[PlanExecutor / Goal tools]
  C -->|二次装配| G[configure_data_platform]
  G -->|绑定| H[规则访问 + ControlledDataQueryService]
  C -->|条件装配| I[ChangeService / CandidateBuilder / ReleaseService]
  A -->|后台调度| J[清理 / ReportScheduleWorker]
```

这些边都是源码调用/动态装配关系，未声称本轮全部运行。A/B/C/D 对应 F-RD-01/02；E/I 对应 F-RD-03～11；F/G/H 对应 F-RD-12～20；J 对应 F-RD-21。Container 文件开头仍写“in-memory”，但实现已有 SQLite 分支；这是注释与实现差异，不能据注释画成内存系统。

## P3 步骤表：上传不等于当前可检索

|步|操作与实际函数|输入、读取与决定条件|输出、写入、失败与结束|证据|
|---|---|---|---|---|
|1|文档上传 → `documents.upload_document`|multipart 原字节、KB、Idempotency-Key、真实principal；`table_facts`入口开关、release分支|正式分支先检查KB管理权限，拒绝旧metadata，校验大小/类型；调用ChangeService；旧分支才用IngestionJob/BackgroundTasks|F-RD-03|
|2|`KnowledgeBaseChangeService.add_document`|字节hash、请求指纹、KB当前content head；同KB进程锁|同key同请求返回既有终态；不同指纹冲突。新建queued，再begin_attempt→running；保存原件并组新content|F-RD-04|
|3|`commit_success`|running job、attempt、expected content head、manifest绑定|同事务写document/revision/content manifest、content ready、job succeeded；不更新active_release。冲突回滚|F-RD-05|
|4|发布按钮 → `publish_pending_content`|期望active release/row version/content ID/hash；模型snapshot、首版人工profile|先核readiness；首版建profile/profile index，后续复用；候选索引→release candidate→验证→activate|F-RD-06|
|5|`KnowledgeBaseCandidateIndexBuilder.build/_build_documents`|固定content manifest、revision原件hash、授权和预期状态、冻结embedding|独立collection，逐文档parse/normalize/chunk；不发布全局table facts；产物inspection和smoke后成对持久化ready|F-RD-07/08|
|6|`ReleaseService._switch → activate_release_cas`|当前会话授权、目标release、expected pointer/version|事务前校验物理制品；事务内复核身份/KB/文档/lineage并CAS指针，activation event与outbox同commit|F-RD-09/10|
|7|查询读取 → P2 snapshot/artifact resolver|请求固定发布；后续access guard重读安全状态|查询新请求使用新的active release；已固定请求仍必须过版本/权限检查，不能靠旧缓存跳过|[P2样板](retrieval-preview.md#f-p2-08--_resolve_pinned_artifacts--revalidate_snapshot_access)|
|8|旧版保留/GC → RetentionService|exact plan hash、retention与请求窗口、actor/reason|v1只生成并确认收集回执，禁止physical_deletion_performed=True；并非自动删除原件|F-RD-11|

**运行限制：** 本轮子任务没有改变任何文档或发布。目录中 active/pending_activation 与 ChangeJob 状态须由主代理取得的管理API证据解释；不能把历史 `succeeded` 当本轮重新解析成功。

## P5 步骤表：三个执行入口，共享受控数据边界

|步|入口 → 实际责任方|输入、身份、状态与分支|输出/副作用/完成与异常|证据|
|---|---|---|---|---|
|1a|对话agent `fixed_monthly_query`|rule_id、单范围或最多4段periods、excel；对原问的指标/月份/分组确定性复核|不匹配返回invalid_parameters，不执行；复用run operations结果，文件仅按原问约束生成|F-RD-12|
|1b|数据页面 `/api/data/sales/query`、`/api/data/logistics/query`|带rule_version/definition_hash的结构化请求、session principal|共同进入`data_platform._query`；审计started，冻结runtime，执行后再核规则revision和身份|F-RD-13|
|1c|BusinessView → `/api/business/analytics` → `BusinessService.analyze`|旧分析页面message/session/narrative_mode；服务端actor；Container固化的企业权限开关|开关开启时明确拒绝未绑定legacy source，不进入LF；关闭时走兼容分析、独立上下文和detail缓存。不可将此页面当SalesBiView|F-RD-22|
|2|`ControlledDataQueryService.query`|本次规则、明确起止日期、授权context；不读聊天记忆|建pass_through/no-memory packet，构造并验证RoutePlan/ScopeGrant，再调用既有LF主链|F-RD-14|
|3|LF Execution → `GovernedAnalyticsToolV2`|typed InputV2、节点、grant、runtime、profile/binding/gate和SQL目录|严格核节点/来源/实体/时间/字段/预算；只编译已注册查询；执行受控Oracle；返回带provenance/policy proof的ToolResultEnvelopeV2|F-RD-17|
|4|Evidence → `GovernedSalesAnalysisCoordinator`|已有证据、候选、verifier/snapshot builder、时间|核验引用身份；只在证据上计算；生成deliverable/limited或终止结果，不查询数据库|F-RD-18|
|5|另一路Goal订单查询 → `GoalBusinessLookupTool → DbService`|绑定node/goal/requirement和query的access；共享并发槽4|slot→同一个catalog item→权限→参数SQL→行字段结果策略→审计；空、失败、拒绝分别分类|F-RD-15/16|
|6|关联明细 → `LfDetailGoalTool → LfOrderDetailExecution`|销售买方/期间、订单、已绑定前驱结果或牌号；规则/来源实时复核|只接受注册关系与已授权键；SQL前后versions一致；超一页显式failed，不伪装完整|F-RD-19|
|7|交付/文件/恢复|已核验AnswerView或typed records进入既有Delivery|agent operation完成不是整任务/文件完成；详见P6/P7/P8，不让模型自由生成SQL或自述完成代替服务端判断|F-RD-12/13及主链附录|

三路的存在不证明每路当前可达。`configure_data_platform`在Container末尾装配；非主类内属性、后绑定访问guard和已持久化规则也会影响行为。尤其已有规则历史会使访问限制在开关关闭后仍保留，不能将flag-off理解成取消授权限制。

此外保留旧BusinessView分析端点，它没有自动重定向到上述受控数据页面。这个条件设计差异有源码证据，是否构成用户当前故障仍需该入口的真实请求和批准预期。

## 核心函数卡片

### F-RD-01 · Container.__init__ / get_container / create_app

源码：[container.py:597](../../../../apps/api/app/application/bootstrap/container.py#L597)、[get_container:3271](../../../../apps/api/app/application/bootstrap/container.py#L3271)、[main.py:78](../../../../apps/api/app/main.py#L78)。调用方：HTTP依赖、lifespan、CLI；输入隐含Settings/AppConfig、文件、数据库和环境。前提由`validate_query_routing_runtime_dependencies`检查依赖组合，失败直接阻止装配。`get_container`为进程内lru_cache；SQLite分支创建state session后装配registry/vector/session/outbox等，memory分支用内存实现。注意report_sessions在没有state session时仍可调用`make_state_session_factory`，所以memory并不证明全构造无数据库副作用。

构造会`init_db`、读取registry/analytics artifacts、初始化provider、末尾`configure_data_platform`、drain outbox；lifespan另做office恢复/derivative清理、reranker warmup、过期清理，且main的模块级app采用`start_background_workers=True`。成功输出共享Container，后续依赖取同一对象；构造异常不转换成可用空容器。运行版本未知：未导入此模块来“证明”实例。完整分支表达式已存inventory，不把所有条件实现同时画成启用。

### F-RD-02 · load_app_config / get_settings / Settings.flags

源码：[app_config.py:123](../../../../apps/api/app/core/app_config.py#L123)、[config.py:825](../../../../apps/api/app/core/config.py#L825)、[config.py:957](../../../../apps/api/app/core/config.py#L957)。调用方：Container、API依赖和工厂。输入是安全example YAML、可选显式path，否则进程`V2_CONFIG_FILE`再否则local；`_deep_merge`递归合并字典，其它类型整体覆盖。随后`${NAME}`由root dotenv值加`os.environ`覆盖后替换，缺失变量变空串；最后AppConfig校验。YAML顶层非mapping拒绝，非法类型由模型拒绝。

Settings/FeatureFlags使用Pydantic BaseSettings，文件明确配置root `.env`，flags前缀`FF_V2_`；此处没有自定义sources顺序。库默认来源顺序仍属依赖契约，不把经验当本轮已实测优先级。`get_settings/get_app_config`均缓存，`Settings.flags`每次构造FeatureFlags；Container里大量服务与布尔值已在构造时固定。副作用仅读取配置，但消费者可能接着初始化服务。成功是模型构建，不表示正在服务实例重新装配；本轮不读取密钥值、不执行缓存清除或重启。当前运行生效值无法由磁盘值单独保证。

### F-RD-03 · upload_document / _successful_change_projection / _start_ingest

源码：[documents.py:85](../../../../apps/api/app/api/documents.py#L85)、[:533](../../../../apps/api/app/api/documents.py#L533)、[:640](../../../../apps/api/app/api/documents.py#L640)。调用方上传HTTP；入参file、KB、可空legacy metadata、async_mode默认false、可空Idempotency-Key。正式release路径先`_authorize_release_kb`，再生成/验证key，拒绝不受支持metadata，最多读MAX_UPLOAD_BYTES+1并校验文件，向change service传原字节/文件名/media type。

正式分支不运行ingest，也不将async_mode解释为发布；仅job succeeded且result_content_version_id非空时允许成功投影，投影状态为pending_activation。旧分支按content hash去重、保存原件、创建IngestionJob；`_start_ingest`决定同步或BackgroundTasks，回调持久化阶段。错误映射区分404/409/503，文件校验保持自身status/code。正常返回只证明对应分支动作结束，正式文档仍需发布；本轮无上传运行证据。变更此共享入口会影响replace/rename/enable/delete兼容投影，不能只看上传按钮。

### F-RD-04 · add_document / _run_attempt / _prepare_add

源码：[change_service.py:110](../../../../apps/api/app/application/knowledge_base/knowledge_base_change_service.py#L110)、[:542](../../../../apps/api/app/application/knowledge_base/knowledge_base_change_service.py#L542)、[:563](../../../../apps/api/app/application/knowledge_base/knowledge_base_change_service.py#L563)。调用方documents API；输入原字节、KB、key、名称、类型，max_attempts默认3，retention默认360天。前提：上传安全由API保证；此函数重算hash、请求指纹、KB head和重复内容，不把客户端hash当事实。同KB进程锁内查key，既有不同指纹拒绝，既有终态直接返回；新任务queued并绑定指纹；begin_attempt变running。

prepare保存内容寻址revision blob，检查hash/byte_size绑定与文档数上限；构造document/revision/manifest/content candidate。commit成功才返回succeeded；任何prepare/commit异常经allowlisted safe error写失败attempt，不输出原始异常载荷。文件写在DB commit前，因此失败可留孤立blob供既有保留/清理机制处理，不宣称跨文件和DB原子。成功是新content版本已提交，没有解析、embedding或active指针切换；自动重试不是无界循环，终态重放仍由key语义决定。

### F-RD-05 · SqliteKnowledgeBaseChangeStore.commit_success

源码：[change_store.py:629](../../../../apps/api/app/infrastructure/persistence/sqlite_knowledge_base_change_store.py#L629)。调用方F-RD-04；输入不可变commit envelope，含expected_attempt/head和新版本。`BEGIN IMMEDIATE`内重读KB active/emergency状态、job running/attempt、commit与原job一致、最新ready content head、重复hash和legacy baseline；任一失配回滚。新版本须max(version)+1。

一个事务插入document/revision/content manifest，content从building到ready，必要时标tombstone，再job succeeded/result_content_version/completed_at并清lease。唯一约束异常转换ChangeConflict，操作失败由装饰器转换；无新重试。它不读模型，不改active_release，也不把单独文件存在当成功。调用方须等commit返回后再向用户投影成功。并发多进程由DB约束/CAS补充进程锁；本轮没有并发运行验证。

### F-RD-06 · publish_pending_content

源码：[operations_service.py:1245](../../../../apps/api/app/application/knowledge_base/knowledge_base_operations_service.py#L1245)；调用方[release API:371](../../../../apps/api/app/api/knowledge_base_releases.py#L371)。输入expected active/row/content/hash、model snapshot/network mode、可选首版profile/日期/主题审核、actor/session。readiness与再次读取content双重比较以识别提交前漂移；空内容/up_to_date拒绝；审核项须属于此revision/hash；active model snapshot必须仍允许发布。

无active release要求human_confirmed profile，依次建/发布profile和profile index；已有release则禁止first_release_profile并复用对应profile版本。随后建候选文档/表事实索引、release、可选审核记录，validate valid才switch。副作用是多个持久化阶段和模型/文件操作，不是单一事务；前阶段成功不保证后续CAS成功，失败可保留候选。输出KnowledgeBasePublishResult必须包含activation_event；没有隐式回滚至另一个知识库。后续可见性仍取决于查询捕获正确release；本轮未运行发布。

### F-RD-07 · CandidateIndexBuilder.build / _build_documents

源码：[index_rebuild_service.py:693](../../../../apps/api/app/application/ingestion/index_rebuild_service.py#L693)、[:902](../../../../apps/api/app/application/ingestion/index_rebuild_service.py#L902)。输入KB/content ID/hash、workflow authorization、expected state；前提由operations服务授权，但builder仍核content存在/ready/同KB/完整manifest hash且二次读取不变。生成候选index IDs与独立collection、检查冻结embedding准备状态，再逐enabled文档读revision blob并重算hash；临时目录存原件副本，设置IngestionArtifactBindingV1后调用ingest(publish_facts=False)。

任何needs_ocr、decode失败、XLSX边界需审核、无chunk或非ready/pending_activation都使候选失败。读取collection inspection并逐文档smoke，校验所有权/指纹/manifest，写文档及表事实artifact；检查aware时间、总build时限和retention，再由store单事务成对保存ready索引。异常记录failed版本并保留稳定code；artifact写成功但最后DB提交失败可能留孤立产物。成功仍是候选ready，不切流、不复制旧派生索引。原件内容、解析器行为与真实embedding结果本轮未重跑。

### F-RD-08 · IngestionService.ingest

源码：[ingestion_service.py:144](../../../../apps/api/app/application/ingestion/ingestion_service.py#L144)。调用方候选builder与legacy `_start_ingest`。输入job/path、可空collection/publish_facts/artifact binding/on_stage；parser_router按content_type/filename选解析器，解析后确定性normalize，再evidence builder按结构与embedding输入预算切片、映射表事实。OCR页没有对应可检索片段拒绝；无records直接failed。

publish_facts未显式给出时比较目标collection与query collection；候选显式False跳过live查询collection对比。publisher写向量与可选事实，job indexed后retrieval verifier实际核查该collection；仅确实发表事实且verified collection为query collection才ready，否则pending_activation。NeedsOcr变needs_ocr；其它异常若已有publication则rollback，回滚失败追加明确原因，再failed。输出IngestionResult含数量、警告、artifact_identity与未发布facts；状态由on_stage调用方持久化。数量非零不替代索引/发布校验；解析器和块策略的逐个内部算法未在本卡片穷举，已在清单保留。

### F-RD-09 · KnowledgeBaseReleaseService._switch

源码：[release_service.py:91](../../../../apps/api/app/application/knowledge_base/knowledge_base_release_service.py#L91)。调用方operations.switch_release、activate/rollback。输入target release、actor/session、expected active/row、reason、event ID；授权器必须返回正确类型且actor/action/credential/session全相等，任何意外授权异常拒绝。rollback必须已有active；目标release存在并经validator重新打开物理制品验证。

构造retain_until至少360天的activation event，传store.activate_release_cas；唯一指针变化在store。正常返回event不是在本函数内写文件；权限、制品错误直接传播到operations错误映射。运行中状态变化留给下游事务重读，不能用事务外validator证明之后所有可变状态一直不变。本轮未执行activate或rollback。

### F-RD-10 · activate_release_cas

源码：[version_store.py:1115](../../../../apps/api/app/infrastructure/persistence/sqlite_knowledge_base_version_store.py#L1115)。输入event和authorization必须同KB/previous pointer，retention不短于360天。写事务内重核KB/紧急停用、当前授权、active pointer/row version、migration_state，加载目标release并校验lineage；rollback还须查到目标曾激活过的事件。

只有上述全部成功才写active_release_id、migration_state、row_version、updated_at，并同事务插入activation_event及release_op outbox后commit。冲突/校验/权限/完整性/操作异常各自rollback后按合同抛出。完成是原子pointer+event+outbox提交，审计实际派送可稍后drain；不是所有消费者缓存已刷新的证明。查询端snapshot和delivery复核负责后续一致性。

### F-RD-11 · KnowledgeBaseRetentionService.inspect / execute

源码：[retention_service.py:217](../../../../apps/api/app/application/knowledge_base/knowledge_base_retention_service.py#L217)、[:228](../../../../apps/api/app/application/knowledge_base/knowledge_base_retention_service.py#L228)。调用方GC CLI；inspect只读指定KB/release和当前aware时间，要求合法ID；execute另要求64位hex plan hash、actor和非空有界reason。store.authorize_collection重核计划、保留期、请求窗口及collector可用性；refused/already_acknowledged直接返回。

collector只能处理授权中的exact artifact_targets，返回plan hash与targets必须相等且physical_deletion_performed为False；异常记录failed，成功记录collector_acknowledged。该版本不会hard-delete，不能据“GC执行成功”判断磁盘空间已释放。运行未执行；store内部所有引用保留规则列为进一步阅读边界。

### F-RD-12 · fixed_monthly_query / query_period / build_agent.query

源码：[bounded_chat_agent.py:342](../../../../apps/api/app/application/orchestration/bounded_chat_agent.py#L342)、[:421](../../../../apps/api/app/application/orchestration/bounded_chat_agent.py#L421)、[bounded_agent.py:70](../../../../apps/api/app/api/bounded_agent.py#L70)。调用方agent的已注册`@tool`；输入rule_id、ISO期间、可选最多4段periods及excel。`self.check()`取当前可执行规则；模型提供rule不在其中则unavailable。存在query envelope时重新从原问解析指标、期间、月粒度、分组/否定要求，与工具参数完全对照；不一致invalid_parameters，无查询副作用。

query_period按不含excel的参数digest查run.operations；未完成才调用受控查询，验证AnswerView并保留完整值/行序/来源，已完成直接复用。技术ConnectionError/TimeoutError/RuntimeError成为failed工具回执，AGENT前缀安全错误继续抛出；权限/版本/审计HTTP错误不降级。需要文件且未被原话禁止才export。多期间串行查询、列必须相同、完整行去重排序；任一技术失败返回failed。build_agent.query再次取当前规则，将rule版本/hash与月份传data_platform._query；只把verified count Decimal投影为int，不计算业务数。完成表示query operation已保存；整体任务/因果解释/文件交付仍由其它边界判断。缓存复用如何与规则变更交互须结合run guard，不能只看digest。

### F-RD-13 · data_platform._query

源码：[data_platform.py:180](../../../../apps/api/app/api/data_platform.py#L180)。调用方sales/logistics页面API和agent闭包。输入schema已验证请求、服务端actor/principal、Container；service/audit缺失503。先写started审计，require_query并比较rule_id/version/hash，冻结runtime snapshot；在观测scope中调用ControlledDataQueryService。执行后重新resolve身份、要求原规则revision和定义一致，authorization_revision变动拒绝。

成功返回带request/trace与AnswerView的响应，finally写delivered审计；任何审计写失败503，即便查询已做完。异常日志只留类型/安全code/堆栈位置，HTTPException保持，其他经_error映射。读业务数据、写管理审计/观测；没有修改业务库。状态delivered是此API合同完成，不是agent整体完成或文件可下载。本轮未调用此业务接口。

### F-RD-14 · ControlledDataQueryService.query

源码：[controlled_data_query_service.py:90](../../../../apps/api/app/application/query_routing/controlled_data_query_service.py#L90)。输入Sales/Logistics request、principal、AuthorizationContext、runtime snapshot与服务器request ID；重新校验schema，用户必须ACTIVE，规则定义复核。构建专用QueryEnvelope，ContextPacket无session、history_scope=none、pass_through；时间由[start,end-exclusive)转换为闭区间供既有路由，不向模型重新猜日期。

按rule取允许source/metric，AuthorizedScopeService+resource authorization必须full且包含指定source/goal；构造唯一business.descriptive_analysis Goal/aggregate_metric requirement，validator验证后调用共享GovernedAnalyticsChatPrimary.run。返回前再次核规则定义，输出结构化Response包裹已有AnswerView。没有自行SQL或额外记忆库；出错传播API映射。成功仅表示LF链返回视图，视图自身limitations仍有效。

### F-RD-15 · GoalBusinessLookupTool.bind_request / execute_goal

源码：[goal_business_lookup_tool.py:43](../../../../apps/api/app/application/execution/goal_business_lookup_tool.py#L43)、[:67](../../../../apps/api/app/application/execution/goal_business_lookup_tool.py#L67)。调用方PlanExecutor goal分支；bind新建请求局部tool，为每个匹配node由GoalDatabaseQueryAccessFactory固定query/access/source versions，避免跨请求共享权限。execute要求node/scope/query/goal/requirement完全匹配，否则ExecutionScopeViolation；不支持dependency；已取消或并发槽占满返回failed。

在工作线程内调用共享DbService.query，绑定role/request/access；范围查询才传range/cancellation。audit失败→failed，QueryPolicyError→denied；permit在工作完成/未启动时释放。分类器将DTO变ok/empty/failed/denied；成功前再次取消检查与access.revalidate。range payload校验失败拒绝；普通非空行投影BusinessRecords并带source timestamp未知限制。`abandon_on_cancel=True`不保证普通SQL底层立即终止；不能以协程终止等同SQL停止。共享槽来自Container的4个名额。

### F-RD-16 · DbService.query / _record_audit / classify_db_result

源码：[db_service.py:59](../../../../apps/api/app/application/data_services/db_service.py#L59)、[:303](../../../../apps/api/app/application/data_services/db_service.py#L303)、[result_status.py:79](../../../../apps/api/app/domain/db/result_status.py#L79)。调用方GoalBusinessLookup、BusinessLookupTool及兼容primary。输入自然语言、可选fields/role/request/access/range；extract_slots→一次catalog.match→针对同一item编译参数SQL，避免二次匹配不同目录。range须完整proof且query_hash等于原问。无槽、未注册、禁用司机查询返回带明确warning的DTO并审计，不执行SQL。

权限在SQL前由policy或access.require_current核；执行异常包装为安全warning且error审计；成功后再次require_current，随后format_result/apply_result_policy控制字段与行，再写ok审计。_record_audit有outbox时先durable enqueue再尝试drain，派送失败保留outbox；无outbox必须有audit sink，写失败抛AuditPersistenceError。classify_db_result将denial、技术失败、未知warning明确分开；仅no_rows/result_truncated非致命，no_rows同时有行则status conflict。错误DTO外形与empty相似，但正式adapter不只检查rows；不能据empty list推断错误被吞。本轮未跑数据库；旧直接消费者是否逐一正确分类仍按清单未知项保留。

### F-RD-17 · GovernedAnalyticsToolV2.execute_v2 / _preflight / _compile

源码：[governed_analytics_tool_v2.py:135](../../../../apps/api/app/application/execution/governed_analytics_tool_v2.py#L135)、[:279](../../../../apps/api/app/application/execution/governed_analytics_tool_v2.py#L279)、[:342](../../../../apps/api/app/application/execution/governed_analytics_tool_v2.py#L342)。调用方LF PlanExecutor；必须精确InputV2类型，再dump/validate，访问guard和runtime lineage一致；节点/tool/capability、request/trace、grant、source/entity、row/field policy、期间全部对齐。读取ExactLfRuntimeClosureProvider，profile/binding/DQ/schema fingerprint须与输入相等。

_compile只接受批准目录query，动态目录恰好一个选定项；指标/维度/time-role/status policy/grain/dedupe/template hash/预算/result aliases均核对，然后编译参数SQL。执行前取消检查，工作线程执行受控SQL并传cancel token；执行异常→稳定EXECUTION_FAILED，结果复核guard、月度行/Decimal/上限，映射含provenance和policy proof的ToolResultEnvelopeV2。结果不合格→RESULT_REJECTED；本函数不生成叙述，不把unknown单位当已确认货币。无工具内无限重试；上层预算/取消需一并生效。模型catalog选择与真实Oracle返回没有本轮运行证明。

交接到[EvidenceNodeV4.run:378](../../../../apps/api/app/application/orchestration/governed_analytics_five_layer_nodes_v4.py#L378)：先从execution_ready标为evidence_processing；按是否有execution_loop_evidence_input_ref分静态batch与动态loop manifest，按artifact schema/ref解析。调用对应证据pipeline后仅sufficient/stop_with_limitations可继续；其他结果终止为EVIDENCE_BOUNDED_DELTA_UNAVAILABLE。analysis_input不可空，存bundle/catalog/input后逐ref核对，输出evidence_ready或evidence_ready_limited和下一动作。此node不直接SQL，也不会根据“tool ok”跳过充分性。

### F-RD-18 · GovernedSalesAnalysisCoordinator.analyze

源码：[governed_sales_analysis.py:90](../../../../apps/api/app/application/analysis/governed_sales_analysis.py#L90)。调用方LF AnalysisNode；输入已治理AnalysisInput、produced_at和monthly/adaptive开关。时间必须aware、不早于handoff、在grant有效期；strategy产生候选→verifier→snapshot builder，三种ref与输入/候选一致。非built走typed terminal输出，built缺snapshot或任何ref不符抛错。

报告window与legacy证据不得混用，只接受一个核心metric；先加证据绑定的期间和，再按有批准窗口/确认单位决定比较。非标准report分支支持P0月表、双月、日历半年与总和，半年需adaptive Delivery。最终生成VerifiedDataViews/CalculationLineage、limitations和deliverable_with_limitations或deliverable。只消费证据，不读SQL；Decimal及证据IDs保留，事实、计算与限制不能被下游改写。此卡确认协调器分支；各公式与zero-baseline边界的完整数学核对仍在专门测试/函数中，本轮未重测。

### F-RD-19 · LfOrderDetailExecution / LfDetailGoalTool

源码：[lf_order_detail_execution.py:34](../../../../apps/api/app/application/execution/lf_order_detail_execution.py#L34)、[:53](../../../../apps/api/app/application/execution/lf_order_detail_execution.py#L53)、[:180](../../../../apps/api/app/application/execution/lf_order_detail_execution.py#L180)。调用方Goal plan；bind保存context/handoff/node及current source versions，execute必须等于同一invocation。current_versions要求route/grant未换、规则对应唯一允许source及精确row/field policy、Goal类型，实时访问与closure source version有效。

取requirement span时原query与effective_query该范围必须相同。销售明细要求买方/日期/实体一致且无dependency；牌号查询只允许一个已解析订单，只有指定引用规则读取已有recent_window；趋势仅月粒度，牌号来自明示槽或受控前驱；运单来自批准结果关系或原问订单集合且有批量上限。SQL传取消token，结果page/列宽/质量须有效；前后所有相关source/authority versions必须相等。next_key存在即RESULT_LIMIT失败，空页empty；逐行校订单/牌号不越界后返回BusinessRecords。支持的依赖、重试TOOL_TIMEOUT策略只是声明，上层是否执行恢复见PlanExecutor；本轮未证明真实订单数据或关联成功。

### F-RD-20 · build_sql_executor / OracleSqlExecutor.execute / configure_data_platform

源码：[factory.py:26](../../../../apps/api/app/infrastructure/db/factory.py#L26)、[oracle_executor.py:175](../../../../apps/api/app/infrastructure/db/oracle_executor.py#L175)、[data_platform_runtime.py:215](../../../../apps/api/app/application/data_services/data_platform_runtime.py#L215)。工厂输入Settings+AppConfig+目录；test环境选InMemory，正式按enabled/complete slots选provider；企业权限开关开启且driver不满足治理能力时选UnavailableGovernedSqlExecutor。`supports_governed_database_execution`只接受Oracle，因此有MySQL实现不表示治理链允许它。Oracle必须readonly，执行核catalog编译证明、预算和SELECT，转bind，设置driver call_timeout和`SET TRANSACTION READ ONLY`，核返回字段并有界fetch行/字节；取消调用driver.cancel，finally注销回调，技术异常安全分类。

configure_data_platform无SQLite state且相关开关开启直接失败；否则读规则历史，生成来源/规则定义，并注入source_ready。source_ready须source已启用、profile存在、slot完整只读受支持、LF primary存在；这不等于每次实际连接成功。规则查询还要求当前actor active、business.analytics.execute、source与rule授权交集，受保护detail只接受super admin来源。规则历史存在时仍附加routing/tool/history/report guards；controlled_data_api才构造结构化查询service。动态绑定是跨入口共因，关闭API开关不能合法消除既有访问限制。未测试网络或查询。

### F-RD-21 · ReportScheduleWorker.run / startup cleanup

源码：[report_schedule_worker.py:28](../../../../apps/api/app/application/reporting/report_schedule_worker.py#L28)、[main.py:59](../../../../apps/api/app/main.py#L59)。调用方main lifespan且start_background_workers为真并实际worker非None。输入组织ID、coordinator，interval默认60秒且只能(0,3600]；循环to_thread advance_due，异常记录后下周期继续，CancelledError重抛；stop设Event，lifespan另cancel/gather。计划持久化与去重在coordinator/store，不在这个timer中，不能把定时循环存在称为某份报告已送达。

独立purge任务每60秒清理pending original context/feedback，错误各自记录后继续；是否启用与聊天执行开关不完全同义，关闭执行不意味着取消已保留密文的到期清理。lifespan的office recovery和derivative cleanup也是独立副作用。后台任务清单23处为语法调度点，不等于23个常驻worker；本轮无调度运行证据。

### F-RD-22 · business_analytics / BusinessService.analyze（旧BusinessView）

源码：[chat.py:1062](../../../../apps/api/app/api/chat.py#L1062)、[business_service.py:485](../../../../apps/api/app/application/data_services/business_service.py#L485)。调用方BusinessView的analytics store → api/analytics.ts；HTTP依赖require_business_analytics，_business_service只返回Container.business_service。输入message/session/narrative mode及服务器actor；_resolve_business_access禁止同时给actor与role，从授权策略得legacy role，不能使用用户消息充当身份。

若Container构造时enterprise_resource_authorization_enabled为真，先写兼容拒绝审计，直接返回BusinessAnalyticsResponse：plan=None、未绑定legacy source原因、warnings=[access_denied]，不是HTTP层自动转到LF。该字段的当前磁盘true不等于既有实例值已证明。若为false，planner先判因果边界/缺槽，再从(actor,session,role,source_version)独立上下文恢复，缺计划返回澄清；产品未绑定也明确停止检索。可执行计划经角色字段限制、查询/行预算、参数SQL、analyze_rows与结构化结果策略，再生成template/model narrative、可选知识补充、登记detail；成功更新上下文并审计。

预算/访问/执行错误分别返回明确warnings和安全narrative；成功返回result/detail/trace。副作用包括兼容数据库读取、审计、进程内conversation/detail状态，启用narrative或enrichment时还可能模型/检索；不是no-memory的ControlledDataQueryService。独立旧路径与现有五层契约的关系属于兼容/条件设计差异，不能凭目录或模块名判根因。当前BusinessView真实调用结果、旧路径可达范围及所有legacy helper未重新实跑；如当前批准目标要求此页面仍提供正式分析，应先做这一个入口的范围确认/运行核对，禁止直接取消授权拒绝。

## 状态、版本与完成条件横向对照

|对象|创建/更新者|读取者|失效、保留或完成|
|---|---|---|---|
|ChangeJob|ChangeService/create_bound/begin_attempt/commit_success/record_attempt_failure|管理API/目录投影/重试管理|queued→running→succeeded/failed，另cancel/recover/lease；succeeded只是content结果|
|Document/revision/content manifest|ChangeStore同事务；blob先写|候选builder、目录、全文读|不可变版本+hash；删除是tombstone；默认revision保留360天|
|IngestionJob|ingest阶段+调用方on_stage|旧上传进度与candidate builder|parsing/chunked/indexed→ready/pending_activation或needs_ocr/failed|
|Candidate index pair|CandidateBuilder + VersionStore|ReleaseBuilder/validator/artifact resolver|成对ready或failed，独立collection；孤立产物不自动清空|
|Release / active pointer|ReleaseBuilder；ReleaseService+activate_release_cas|snapshot捕获、retrieval、管理API|不可变manifest；CAS更换指针；旧版保留，不原地覆写|
|Snapshot/grant|Routing/authorized snapshot service|Execution/Evidence/交付复核|固定release/profile/hash且有时效；安全状态改变后拒绝|
|Data query rule|安全默认定义+规则store状态/授权管理|数据页面、agent、路由、tool、历史与report|definition_hash/revision变化冲突；历史约束在开关关闭后保留|
|DB结果|DbService/AnalyticsTool/LF detail|adapter、Evidence、Analysis|ok/empty/denied/failed分开；只读业务库但写审计|
|Agent operation缓存|query_period将已核验结果写run.operations|同run重复查询、export、最终view|key绑定参数；权限/版本另由guard核，非永久免授权缓存|
|Analysis snapshot|候选+verifier+snapshot builder|Delivery/Report|deliverable与limited区分；有图/有行不代表满足全部目标|
|Outbox|查询/发布事务|drain|enqueue提交是持久化完成，派送失败保留重试；不等同通知已经到达|
|计划任务|schedule coordinator/store|ReportScheduleWorker|timer只是触发；实际run及交付终态需coordinator证据|

“工具完成”“候选索引ready”“发布已切换”“答案可交付”“文件可下载”“前端结束等待”分别属于不同判断点。上传和检索没有经过完整Analysis不是自动缺陷：上传是管理动作，试检索返回的是原文候选；它们都仍受数据控制和版本校验。

## 关键配置与共享影响

|配置来源/对象|优先级和刷新|主要影响/局限|
|---|---|---|
|AppConfig YAML|example深合并显式path或V2_CONFIG_FILE或local；dotenv展开时进程environment覆盖dotenv；get_app_config缓存|业务目录、数据库slot、retrieval预算、模型工厂。local存在不保证服务已加载|
|Settings|BaseSettings配置root dotenv，get_settings缓存|持久化、端口、session窗口、模型与export基础配置；依赖默认优先级未做运行覆盖实验|
|FeatureFlags|Settings.flags重新实例化；Container对象多为构造时固化|HTTP门禁与实际装配可能具有不同刷新时点；本轮仅列风险，无当前失配trace|
|模型已发布快照|模型store的snapshot/policy/destination；候选索引固定embedding fingerprint|不是只靠.env模型名；请求和索引空间必须一致|
|data query rule|定义+持久状态+source/rule交集+current actor+source_ready|一个规则变更同时影响数据页、agent、历史和report下载；符合共同授权边界|
|SQL预算|catalog编译进query.timeout_ms/result_limit/byte_budget；Oracle执行复核|不能用全局连接超时替代每查询预算；MySQL当前不满足治理执行资格|
|候选索引|固定manifest、builder期限、retention、embedding snapshot|publish由多个阶段组成，失败可能留候选；不得为调查切换release|

全局清单中的273个类型化配置与152个YAML叶项是**登记分母**；字段同名不代表独立能力，也不应合并计成运行已验证。对没有定位到精确消费者的叶项，inventory保留unknown，没有把“找到默认值”算成完全理解。

[当前磁盘安全投影](../evidence/runtime-data-config-projection.json)另登记root `.env`、example及两个YAML镜像共1,297个声明行，其中858个通过白名单的布尔/模式/数值/安全描述值；敏感字段仅保留名称和声明存在，不解码、输出或保存其值。273个类型字段均有默认/来源/刷新/运行状态记录，210个找到词法读取点、63个读取点仍未知；152个YAML叶项的消费者未逐一核实。**运行实际配置值确认0项**，不把这份磁盘快照冒充进程配置。

## 覆盖与仍未知

- 后端独立清单 v4：935 项。分母变动保留 `753 → 905 → 923 → 935`；新增来自嵌套配置、工具声明及Container外部扩展赋值。0个AST解析失败。该分母与主入口清单有交集，主报告不应直接相加。
- 22组核心函数卡片已给输入、前提、关键分支、输出、副作用、权限/预算/异常和完成条件；卡片不是每个被调用函数都已深读的证明。初始46项符号边界与后续P5新增符号一同保存在symbols文件，准确分子/分母和未深读边界见[独立覆盖记录](../evidence/runtime-data-coverage.json)。
- 数据生命周期表映射12类对象，95个ORM表全已登记，但未逐表穷尽全部读写者/清理规则。178个registry/task/store声明和23个调度点仍有外围未知项；不能报为全仓运行映射完成。
- 本附录执行业务请求0次、测试0次。上传/发布/数据库/定时任务的端到端运行状态由主报告场景表单独记，不以静态确认冒充运行确认。
- 未逐一深读的外部边界：解析器全部格式、Oracle驱动内部、每个策略/报表/GC store方法、全部非核心管理CRUD、所有分析公式边界。没有证明这些边界存在故障。

相关现有测试入口（仅引用，未运行）：`test_app_config.py`、`test_knowledge_base_change_service.py`、`test_knowledge_base_candidate_index_builder.py`、`test_knowledge_base_release_workflow.py`、`test_knowledge_base_release_activation.py`、`test_knowledge_base_release_concurrency.py`、`test_governed_analytics_execution_v2.py`、`test_lf_order_detail.py`。可从inventory导航到文件；测试存在不等于当前真实环境通过。

本附录没有定位到一个新的、具有本轮运行因果证据的业务缺陷。最有判别力的后续核对是：同一真实请求绑定规则/授权revision→固定source/release→实际执行结果→verified view→任务/文件终态，避免将不同时间的记录拼接为一次成功。
