# P2：试检索样板与正式问答分叉

基线 `audit-20261112-b01`；源码字节及行号见 [baseline](../baseline.json)、[Python符号及调用位置](../evidence/python-symbols.json)。以下均为**源码确认**；运行记录另见 [场景](../scenarios.json)，不能由此推定正在服务的 Python 已加载相同字节。历史报告的修前、修后结果分别保留，不能混成同一次请求。

## 从操作进入函数

|步|用户/上游动作 → 实际符号|输入/读取|分支、输出、写入与结束|证据|
|---|---|---|---|---|
|1|KnowledgeView → KnowledgeRetrievalPreview.loadIndex|页面 kbId；现有登录会话|挂载就 GET；检查 index.v1；只存组件状态。开关关闭时隐藏按钮，其它失败显示错误|F-P2-01|
|2|search → knowledgeRetrievalPreviewApi.search|trim 后原问、上次 GET release、可选 comparison.ref|POST JSON；release/method/schema/ref 不匹配不展示；请求 abort 后忽略迟到响应|F-P2-02|
|3|knowledge_bases.router.include_router → run_retrieval_preview|Pydantic 请求；session 身份；管理能力；Container|查询1–500字符、release1–256字符、comparison_ref为64位小写十六进制；extra禁止；非法请求422|F-P2-03|
|4|_scope → capture_retrieval_preview_scope|冻结 runtime/source registry，scoped 单KB|要求 query.execute、会话一致、scope full、恰好一个可检索绑定；捕获发布 snapshot，grant 30秒|F-P2-04|
|5|_index / expected_release|发布document index与绑定模型快照|release变化409；模型标签不意味着发向量；可用绑定产生comparison hash|F-P2-05|
|6|retrieve_preview → RetrievalService.retrieve_raw → planner.plan|原问；grant/snapshot；显式无vector的request context|先授权与发布制品校验，再按候选预算召回；partial/资源失败/grant过期拒绝|F-P2-06～09|
|7|rank_preview_candidates → preview_display_indices|原文候选及片段|重叠分、表格标识、唯一明示简称/直接主体；正文去重、每文件2条、最多8条|F-P2-10～12|
|8|仅混合：prepare_preview_vector → frozen provider|本次原问、发布embedding fingerprint、当前权限、deadline|只发原问，记录外发决定；返回vector_only context；再retrieve_raw|F-P2-13|
|9|compare_preview_rankings → optional rerank → select_hybrid_preview_hits|词法/向量候选与来源identity|RRF融合；可选单并发重排，预留2秒；未完成显式failed；再限额|F-P2-14～16|
|10|membership → _check_access → sink.record_audit → _citations|最终片段lineage、当前会话权限/active release|验证通过且审计成功才返回；无会话消息写入，但会写查询/外发审计|F-P2-17～18|
|11|Vue result/hits/passage|v1词法或v2混合DTO|focus优先，展开preview_text；混合对照只切已有lexical_hits；finally结束等待|F-P2-01～02|

## 函数细节卡片

### F-P2-01 · loadIndex / passage / closed

源码：[KnowledgeRetrievalPreview.vue:37](../../../../apps/web/src/components/KnowledgeRetrievalPreview.vue#L37)、`:62`、`:136`。调用方：onMounted、open、模板与dialog close。输入：props.kbId、AbortController、组件index/result；前提由KnowledgeView选择当前库保证，组件本身不是权限来源。loadIndex先中止前一次请求、清空index；GET返回只接受index.v1；disabled隐藏入口，401/403/404等保留明确消息。finally仅当pending仍是本controller才解除loading。passage取focus_text，否则preview_text；不生成新引用。closed清空结果/问题/错误并abort、复位等待、还焦点；卸载也abort。副作用限DOM、组件与网络GET；浏览器abort不是后台执行取消证明。运行缺口：实际登录页面的当前KB生命周期和DOM/API一致性需场景核对。

### F-P2-02 · search / request

源码：[组件:98](../../../../apps/web/src/components/KnowledgeRetrievalPreview.vue#L98)、[API:49](../../../../apps/web/src/api/knowledgeRetrievalPreview.ts#L49)。调用方：词法/混合按钮。输入：query、index.release_id、comparisonRef；无index/空问/正在搜索时直接返回。请求前clearResults；客户端credentials=include/cache=no-store、JSON编码；非2xx读取detail字符串或code，抛RetrievalPreviewError。成功后校验release、method、schema与comparisonRef；409或明确DENIED清空index，提示重读。正常/失败finally复位searching；abort忽略。返回JSON只是TS断言，实际运行检查是上述关键字段，未逐字段校验所有CitationItem；后端response_model承担序列化校验。空hits是合法结果，不等于业务问题已回答。

### F-P2-03 · _bounded / run_retrieval_preview 入口

源码：[API:229](../../../../apps/api/app/api/knowledge_base_retrieval_preview.py#L229)、[请求schema](../../../../apps/api/app/schemas/knowledge_base_retrieval_preview.py#L10)。挂载由knowledge_bases.py:43及main.py完成。依赖先要求现有feature flag、authenticated与session capability；并发槽2、整个等待12秒。槽满503 BUSY；权限/egress403；发布变化409；向量provider超时504；其它向量故障503；索引/审计/运行snapshot不可用503。finally释放槽，但anyio `abandon_on_cancel=True`允许工作线程在响应取消后继续；不能把HTTP504当计算已停。未列入except的异常由框架500路径处理，不能笼统称所有错误都得到领域code。成功条件是最终校验、审计和响应构造均成功。

### F-P2-04 · _scope / capture_retrieval_preview_scope

源码：[API:98](../../../../apps/api/app/api/knowledge_base_retrieval_preview.py#L98)、[应用:84](../../../../apps/api/app/application/knowledge_base/knowledge_base_retrieval_preview.py#L77)。输入：服务器principal/AuthorizationContext、kb_id、原问；身份必须auth_session，actor_id一致。冻结runtime snapshot，source binding版本必须一致，否则409。构造独立request/trace同ID，locale/timezone固定；无conversation_context，不能被当聊天历史请求。capture要求knowledge/scoped/恰好一个KB、无document或attachment；AuthorizedScopeService给knowledge.question_answer授权，再resource authorization decorate；非full/非原KB/绑定数非1拒绝。snapshots.capture产生固定发布。下游消费grant、bindings、session identity，不允许模型扩大范围。读取授权/registry/发布；内部授权实现进一步见runtime-data卡片；没有用命名替代其保证。

### F-P2-05 · _index / _check_access

源码：[API:162](../../../../apps/api/app/api/knowledge_base_retrieval_preview.py#L162)、`:220`。输入固定snapshot及当前actor。索引版本提供embedding model标签；FrozenEmbeddingSnapshotResolver只在连接/能力可用时生成比较信息；缺少/禁用模型可令comparison为空，局部捕获ModelAccess错误保留词法。比较hash绑定KB/release/index/artifact/embedding fingerprint/policy/destination，不含密钥。_check_access重新验证delivery权限并比较active release，变化409。读取发布与模型配置，不切换发布；“标签Embedding-3”只证明索引绑定信息。

### F-P2-06 · retrieve_preview

源码：[应用:133](../../../../apps/api/app/application/knowledge_base/knowledge_base_retrieval_preview.py#L130)。接收query/scope/retrieval和可选context。默认context含normalize(query)、diversify_identifier_sources=True、无query_vector；因此即使全局embedding配置存在，本次默认仍词法。直接转retrieve_raw，不调用finalize_multi_kb；require_pack_matches_snapshot验证返回，partial/failed_resource_ids/过期一律拒绝。正常返回EvidencePack；没有最终答案、Analysis或者足够回答判断。这是试检索与正式问答的关键分叉。

### F-P2-07 · RetrievalService.retrieve_raw / _plan

源码：[retrieval_service.py:352](../../../../apps/api/app/application/knowledge_base/retrieval_service.py#L352)、`:776`。调用方有试检索、正式agent_tools、兼容answer_service，调用列表见Python符号与搜索证据。输入query、kb、可选公司/期间/metadata、snapshot与授权context。先合并授权文档过滤，解析固定制品，再时间过滤、按query policy与multi_kb_profile确定recall/rerank预算，传planner。输出RawRetrievalResult保存pack、预算、固定制品与授权参数；记录候选数、策略、embedding次数和延时。_plan只在有固定制品时把index/chunk IDs/table facts/manifest整体传递，返回单文档过滤越界拒绝。装饰器产生观测记录；不保证“retrieval.raw事件存在”就代表有命中。

### F-P2-08 · _resolve_pinned_artifacts / revalidate_snapshot_access

源码：[retrieval_service.py:821](../../../../apps/api/app/application/knowledge_base/retrieval_service.py#L821)、`:919`。没有snapshot可走兼容无固定制品分支；试检索上游保证非空。kb必须一致；resolver与guard要求明确。提供任何受治理上下文或配置强制guard时，缺grant/bindings/session/identity任一即拒绝。backend_read revalidate读取固定manifest，要求每KB一个绑定，绑定document集合必须是发布允许文档子集；构造逐文档target并用guard重读当前授权。异常不伪装空数据。resolver结果snapshot必须等于请求；每次后续delivery另复核。代价：读固定制品和授权不止一次；这是当前真实成本，不自动判为冗余缺陷。

### F-P2-09 · RetrievalPlanner.plan / SqliteVectorStore.query_prepared

源码：[planner.py:76](../../../../apps/api/app/domain/retrieval/planner.py#L76)、[sqlite_store.py:198](../../../../apps/api/app/infrastructure/vector/sqlite_store.py#L198)、`:410`。context.require_query防原问与预计算vector错配。固定index/chunk IDs/facts/snapshot/manifest五项必须全有，校验KB/版本、唯一manifest与允许chunk集合。非vector_only可检测公司/表事实；精准标识命中先走query_identifiers，没命中才query_prepared。无vector则_SQL词法读授权collection+KB+metadata，BM25过滤score>0并top_k；有vector需fingerprint匹配、cosine>0并top_k。可追加业务词项候选，再身份/metadata/发布chunk检查。pack中的vector_hits是scored条数，**单看这个字段不能证明使用embedding**。输出含lineage片段，KB/文档来源不由UI重建。query_prepared无vector分支直接调用词法，底层SQL异常仍可能传播到通用500；正式故障需对应trace验证。

### F-P2-10 · lexical_scores / best_preview_passage

源码：[lexical.py:17](../../../../apps/api/app/domain/retrieval/lexical.py#L17)、`:29`、[应用:156](../../../../apps/api/app/application/knowledge_base/knowledge_base_retrieval_preview.py#L152)。去请求开头只用于评分，不替换执行原问；中文二字词项、英文/数字词，BM25语料是当前授权候选库，分数score/(1+score)。长中文问只命中一个词项时清零。passage按句边界、240字、120步长比较overlap；仅严格更高才替换best，所以同分保留先出现段落。它选择摘录，不判公司实体等价。副作用无；空语料/无词零分。历史首段偏移线索与这条规则相容，因果需历史候选重放支持。

### F-P2-11 · rank_preview_candidates / direct_preview_span

源码：[应用:178](../../../../apps/api/app/application/knowledge_base/knowledge_base_retrieval_preview.py#L172)、`:204`。先按best passage覆盖率稳定排序；表格问且含标识时按行内标识及对应字段数量排序。将评分query规范为中文主体，形状不匹配保留排名。只使用本候选中明确“以下简称”声明；多全称、空声明不擅自选择。无声明但有直接陈述可用原主体。direct_span要求句/行以全称开头且后续是已定义陈述前缀；按是否存在该span稳定优先，不创造事实。它影响试检索展示排序，不是全局实体解析。已有修改是否能应对未覆盖简称仍待验证，不硬编码原问。

### F-P2-12 · preview_display_indices

源码：[应用:229](../../../../apps/api/app/application/knowledge_base/knowledge_base_retrieval_preview.py#L225)。输入有序片段、max_hits与preferred。去空白文本相同去重、单file_id最多2条；优先插入指定索引，再按原顺序补齐，到max_hits结束；返回排序后的索引所以最终显示仍遵从候选顺序。无写入。不同来源的相同正文可能被呈现去重；不要把“同源同文”和“不同数值/版本冲突”混为一谈。调用方传max_hits=8；任意0/负max_hits不是本次API允许输入。

### F-P2-13 · prepare_preview_vector

源码：[应用:249](../../../../apps/api/app/application/knowledge_base/knowledge_base_retrieval_preview.py#L247)。输入固定模型snapshot、network scope、revalidate回调、monotonic deadline；读取policy revision，产生call_id。authorize先检查deadline/grant/current access，再比较发送文本hash及明显凭据；决策写入SQLiteNetworkPolicyStore，审计失败或deny终止。用剩余整数秒收紧purpose timeout，只embed_query一次；vector绑定原query和fingerprint，vector_only=True、embedding_call_count=1。外部发送仅本次原问；原片段留本地。记录审计是副作用，不能称完全无写入；不读取或展示密钥。

### F-P2-14 · compare_preview_rankings

源码：[应用:326](../../../../apps/api/app/application/knowledge_base/knowledge_base_retrieval_preview.py#L320)。输入词法列表与vector列表、subject。以require_lineage的evidence_identity_key合并；向量仅score>0；保存两路rank/raw score；排序为直接主体优先、RRF求和降序、词法存在优先。RRF基于rank，不混用BM25与cosine为同一概率。max_hits=None保留融合候选供重排；有值再选择。无模型/写入；缺lineage拒绝。

### F-P2-15 · rerank_within_preview_budget

源码：[应用:375](../../../../apps/api/app/application/knowledge_base/knowledge_base_retrieval_preview.py#L364)。输入闭包和总deadline。截止先减2秒，没时间或单slot忙返回None；线程池max_workers=1，copy_context传递当前上下文；future.done释放slot，超时future.cancel并返回None。已开始的原生推理可继续，slot直到真实结束才释放；它限制新增并发，不证明推理被强杀。异常submit释放slot再抛，非timeout的future异常向上抛。API将None/未applied映射rerank_status=failed，保留融合结果继续权限/引用校验。负载下质量和槽占用是待验证项，不作为已证明根因。

### F-P2-16 · select_hybrid_preview_hits

源码：[应用:352](../../../../apps/api/app/application/knowledge_base/knowledge_base_retrieval_preview.py#L346)。通常按去重/文件配额选8；若至少两项且没有向量信号，寻找非首项重复文本的第一个vector候选，把首项和该项设preferred重新挑选。它确保真实向量信号可见，不等于语义质量提高；保留首位。输出PreviewComparedItem，仍带原rank/score身份。无候选则空列表，仍须最终审计。

### F-P2-17 · run_retrieval_preview 交付与 _citations

源码：[API:303](../../../../apps/api/app/api/knowledge_base_retrieval_preview.py#L303)、`:270`。混合路径先验证re-rank输入membership，后验证lexical+final所有lineage；交付前重读active release与授权；record_audit失败拒绝响应。_citations只调用既有citation_items_from_evidence并strict zip原items。短chunk保留完整preview；有直接subject则focus原句；超过4000字才选连续窗口，focus也来自同一原文本。输出v1或v2、request_id/index、最多8hit；没有业务回答、没有写session、没有run终态。调用成功不是Evidence充分性/Analysis完成。

### F-P2-18 · get_container 装配与正式问答连接

源码：[container.py:670](../../../../apps/api/app/application/bootstrap/container.py#L670)、`:1051`、`:1077`、`:1081`、`:3270`。get_container被lru_cache缓存，配置/构造改变不自动替换已存在实例。持久化分支使用SqliteVectorStore；planner与RetrievalService由Container装配；local_retrieval_preview_reranker单独选择本地重排。正式问答的agent_tools调用retrieve_raw后再finalize_multi_kb，进入Evidence/Analysis/Delivery；兼容answer_service也是共享消费者。须区分**词法存储/授权/制品/HTTP的共享影响**与**简称优先/摘录的试检索专属影响**。真实运行类选择需进程/配置/trace绑定，源码构造不能单独作证。

## 试检索诊断必须逐层回答

原件含目标 → 发布manifest与索引含目标 → 初始候选含目标 → 排序/文件配额/去重/8条截断 → focus/preview → API与DOM。任何一步未知就保留未知，不按子公司文件名排除母公司正文。当前旧报告提供这些层的历史证据，本轮另作hash/发布核对及有界回放；历史100/100评分不是本轮结论。

对应测试源码（本轮尚未执行）：test_knowledge_base_retrieval_preview.py、test_retrieval_preview_repair.py、test_identifier_hybrid_retrieval.py、test_retrieval_operational_failures.py；前端试检索组件测试见inventory。不以测试文件存在当验证通过。
