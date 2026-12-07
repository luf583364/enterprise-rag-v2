# P1 / P2b / P4 / P6：普通对话、正式知识回答、附件分析与产物交付

以下为**源码确认**，不是当前服务执行证明。基线 `audit-20261112-b01`；固定文件摘要见 [source-hashes](../evidence/chat-artifact-source-hashes.json)，登记见 [inventory](../evidence/chat-artifact-inventory.json)，工具声明见 [tools](../evidence/chat-artifact-tools.json)。没有发起业务请求、调用模型或运行测试。

**源码漂移单列**：最终 31 个登记文件中 29 个与 b01 字节一致；`bounded_chat_agent.py` 从基线 SHA `69a32717ae3cda13e2e0f8e487ed89b036e26b3bed22d36f54ed5c21b30add66`、171448 bytes 变为 `b2c639c6a573097bc5b72ad061280e0f80ab7e5703eb8161728a8b82aef90d92`、171540 bytes；复核时 `bounded_agent_model.py` 从基线 `74bd11466780eaaa12d96dc142d090e7ffffade0d2c7043ba5b8c5ac678c5674` 变为 `c63bb38230d58cb4f0fc2c5680008d0a5d09f95a2218c3a76de0135f73322f60`。统一 LF/CRLF 后均不能匹配基线，不能解释为仅行尾转换。本调查没有修改这些源码。卡片绑定最终摘要；运行加载版本仍待与主报告证据对应，不能把磁盘变化等同进程热加载。

## 从操作进入函数

### P1：普通对话、写作、追问

|步|上游动作 → 实际符号|输入/读取|分支、输出、写入与结束|证据|
|---|---|---|---|---|
|1|POST `/api/chat` → `chat`|ChatRequest、身份、Container、flags|流式且 bounded flag 开、无显式 Office/instruction skill、非特定附件澄清恢复时进入 submit；其余直接 `_chat`|F-CA-01|
|2|`submit` → `AgentRunStore.bind` → `execute`|actor/session/client_correlation_id、revision、请求完整绑定|同键同载荷复用；变载荷409；单会话活动任务冲突；创建后台任务与独立事件观察连接|F-CA-02|
|3|`_chat`|原话、服务器会话、runtime/source/network snapshot|先授权再 build envelope；memory.prepare 后替换 effective_request/history；model_sources 产生允许外发历史；失败不伪造匿名身份|F-CA-03|
|4|`chat_history_stream` → `create_events` 包装|候选请求与 QueryPlan|clarify/memory_read/订单牌号/部分显式修改直接原运行；其余 BoundedChatAgent；用户原话与 query_plan 有独立位置|F-CA-03、P7附录|
|5|`BoundedChatAgent.stream` → LangGraph / `BoundedAgentModel`|工具目录、当前能力、原话/必要历史；受管 answer binding|单次一个工具；无进展/参数失败有明确回执；无来源/无操作时模型自由文本不会直接成为最终答案，转回原运行|F-CA-04～05|
|6|`run_chat_stream` → route service / execution target|原 envelope、共享 packet、计划；旧入口按配置兼容|只有路由进入普通 chat 后才 `_generate_reply`；doc/db/hybrid/attachment/office 各有独立批准分支|F-CA-06|
|7|`_plain_chat_prompt` / `_generate_reply`|本轮原话、选定历史、消歧参考、固定请求时间|不查库、空 EvidencePack；直接调用 generator；无模型则显式未配置；输出增量与空 citations|F-CA-06|
|8|Delivery collector / memory.wrap_stream / query_log / `execute`|同一事件流|结构化视图、历史、日志、run journal 分别保存；任务 completed 与内容 complete 不是一个判定|F-CA-03、F-CA-19、P7/P8附录|

源码支持的结论是：**普通写作存在无需业务证据的正式分支**。外层 Agent 为无工具输出再次委派原运行，可能增加一次调度；没有该请求 trace 时，不能将用户的写作失败归因于“所有写作都被 Evidence 拒绝”，也不能称现有外层调度必然错误。

### P4：附件分析与跨文件任务

|步|动作 → 实际符号|输入/读取|分支、输出、状态与异常|证据|
|---|---|---|---|---|
|1|附件 capability / upload originals / jobs|所属 session、文件 bytes、network revision|受控网络走 original_job_v1；保存原件201不等于解析ready；jobs202后台解析|F-CA-07|
|2|`ChatAttachmentJobService.process_job` → `ChatAttachmentService.upload`|原件hash、parser、job revision/期限|queued→processing/validating/parsing/persisting→ready；取消以 failed+code 表达；超时/并发CAS禁止迟到ready|F-CA-08|
|3|`build_agent.read_manifest` → `read_attachment`|显式 attachment_refs、owner/session、manifest/原件hash|读取稳定chunk与locator；按chunk/query/顺序页择一；累加read_chunks；无新内容不是原件不存在|F-CA-09|
|4|工具提交 `submit_attachment_analysis`|候选claim、来源与已读chunk、可选sheet_name|未读先要求read；纠正ID不扩scope；Excel需record_set；提交只记候选，不算交付|F-CA-10|
|5|原 runtime 路由 → AttachmentPrimaryDispatcher|RoutePlan、grant、packet、候选|只接受 proceed+单goal；full/targeted按已选goal派发，不二次分类|F-CA-11|
|6|full-text primary → Execution/Evidence → draft strategy / analysis|附件授权、执行计划、充分性decision、原候选|每行独立绑定实际Evidence；范围不符拒绝；语义核验与请求覆盖各自决定允许内容和完成度|F-CA-11～13|
|7|draft review → `revise_attachment_analysis`|拒绝坐标、coverage gap、固定draft hash|仅允许指定段/行/单元格及同源补读；已有表旧列受保护；pending暂存不是成功；新稿重验|F-CA-14|
|8|verified view → 正文 / `verified_table_export`|仅核验通过行与原顺序|缺内容/无核验事实拒绝；部分行允许带限制交付；文件产物由export注册|F-CA-15～16|

“跨文件”有两种不同入口：普通附件主循环逐 source_ref 读后将多来源候选交独立核验；显式 Office 表格技能另有已确认 workbook plan / mapping，走 OfficeSkillChat。二者不能因最终都是 XLSX 而合并为同一个工具。普通 `revise_generated_table` 只筛已有行、追加列，不能新增基表行或覆盖原列；重建清单应走新候选，不应无限修该工具参数。

### P6：文件生成、预览、下载与修订

|产物族|生成/注册|下载/预览条件|版本与结束含义|证据|
|---|---|---|---|---|
|bounded XLSX|`write_extracted_excel` 或 verified_table_export → `export`|`owned`复查当前身份/来源/规则/KB；artifact_file 校验路径和字节hash|run内key固定、冲突拒绝；失败/取消保留已注册文件可下载，不要求run completed|F-CA-15～16|
|managed Office|显式skill pin → OfficeSkillPrimary / DshOfficeExecutor → ManagedSkillRunService|必须succeeded；owner/session、输入版本、字节/hash/类型重新校验；派生再校验|F-CA-17～18|
|goal HTML|已核验 composite → GoalReportArtifactService.create|report.read/export能力、当前scope、owner；只接受html|snapshot ID+content hash复用，render后提交前再次权限/时限校验|F-CA-20|
|报表中心导出|reports.export_report → 按V3/V4与格式分支；PDF后台任务|download_report_export检查artifact ready、report revision/hash、文件归属与hash|报告revision、render input hash、artifact hash分别存在；不能总取最新版本代替旧文件绑定|F-CA-21|

## 核心函数卡片

### F-CA-01 · chat（共同入口）

源码：[chat.py:132](../../../../apps/api/app/api/chat.py#L132)。调用方为 main 挂载的 POST `/api/chat`，非 `/api/chat/stream` 路由。输入由 ChatRequest 校验，身份依赖 resolve_role / resolve_chat_memory_principal；该函数不自行将用户输入变成身份。bounded 分支要求 flag、stream、无显式技能，且排除启用的 attachment shipment clarification resume；传原请求及 partial(_chat) 给 submit。否则直接 await `_chat`。副作用和最终事件由下游承担；此处返回 StreamingResponse 只证明通道创建。未知：当前进程启用值由主报告配置/运行证据确认。

### F-CA-02 · submit / AgentRunStore.bind / execute

源码：[online:246](../../../../apps/api/app/application/orchestration/bounded_agent_online.py#L246)、[store:184](../../../../apps/api/app/infrastructure/storage/bounded_agent_runs.py#L184)、[online:151](../../../../apps/api/app/application/orchestration/bounded_agent_online.py#L151)。调用者 F-CA-01；resume复用execute。输入必须 authenticated、stream、有效owned session；client correlation与expected revision缺失拒绝。run_id=hash(actor,session,correlation)，语义载荷hash冲突409；同会话活动run阻止第二次执行。SUBMIT_LOCK和JOBS是单进程共享状态，文件store自身RLock；不是分布式租约。

bind写state/events，初始accepted、deadline=None。execute设置CURRENT_RUN与model-call scope、running/recovering、attempt_start；消费SSE块写journal；error、task_progress failed/refused、answer_view failed/refused令failed，若done前未显式error则补error。正常EOF记completed；finally结束scope、关stream、更新memory revision、移除JOBS。取消记cancelled；异常记稳定code/deadline失败。没有发现“正常EOF必须已见done”的独立校验，记为待验证合同假设，不用静态可能性当已发生缺陷。已有测试分别覆盖显式失败、旧deadline、lease不是执行期限，尚未运行。

### F-CA-03 · _chat 与事件包装

源码：[chat.py:162](../../../../apps/api/app/api/chat.py#L162)，关键段378、524、618、818、866、897。输入原request/role/principal/settings/container。network三字段必须完整且能力开启；受信入口必须身份；附件/office/instruction/auto mode分别检查功能条件。身份服务给AuthorizationContext；runtime freeze、network resolve、QueryEnvelope build建立服务器绑定。memory.prepare取得服务器请求；恢复附件ref时同步request/prepared/envelope，防止仅一边变化。model runtime基于同一network context；safe_history替换外发历史，不把前端历史当最终权威。兼容适配失败422，权限/状态/网络异常按已列400/401/403/404/409/503返回。

装配run_chat_stream的能力来自Container，非模块全局任意工具。bounded包装的直接绕过仅限明确query-plan分支；普通路径调用build_agent。包装顺序：history → model runtime → verified section → delivery collector → memory → query log → HTTP SSE/非流缓冲。request_id及原请求用于日志，effective_request用于执行，query_plan用于消歧；因此追问必须同时留三者。副作用为turn lease、历史/审计/模型授权绑定，不能称读取入口完全无写入。完成与持久化见P7/P8，当前用户请求是否进入哪个分支仍需trace。

### F-CA-04 · BoundedChatAgent.stream / run_graph / observe_tool

源码：[bounded_chat_agent.py:291](../../../../apps/api/app/application/orchestration/bounded_chat_agent.py#L291)、1281、1495、1532、1568。build_agent注入当前权限复查、受管查询、附件读、知识交换，stream保持原message；仅明确monthly export resolution可替代query_text。模型见能力catalog不等于授予权限。工具及schema见[12项声明](../evidence/chat-artifact-tools.json)；修订时才加revise_attachment_analysis，submit_knowledge_answer取决于exchange factory。

run_graph在run目录checkpoint.sqlite，用run_id作thread_id；工具参数验证失败生成回执；middleware在每次调用前后check。observe_tool按签名+progress fingerprint判断stop/reuse，区分副作用工具；用户禁止文件、已执行原计划、修订阶段工具白名单都在handler前拦截。技术故障可保留独立成功结果，权限/取消/绑定失败继续禁止salvage。结果状态submitted/delegated不能解释为任务完成。

主模型无工具且无任何已读/操作时，代码转给原runtime；有sources时自由文本转候选并核验。delegation消费原runtime事件，done缺失产生AGENT_DELEGATION_INCOMPLETE；每一核验轮重置limited/refused，不累积已修复轮次状态。缺请求覆盖或拒绝内容生成review返同一checkpoint；progress fingerprint不增长、参数语法修复改变内容或受管预算耗尽停止修订并仅交付已核验部分。最终combine view.status、子目标status、未完成原goal判断completed/limited/refused/failed。

**控制边界**：本层recursion_limit=sys.maxsize；新run deadline=None；reserve_model只计数。检查仍有取消、无进展与具体受管模型调用预算，不能由名字bounded推定总次数/总秒硬上限。此处只是配置/设计待解释项，现有测试明确session lease不应用作任务截止。未知：目标部署的总消耗策略与业务长任务预期，不在本轮擅改。

### F-CA-05 · BoundedAgentModel._generate

源码：[bounded_agent_model.py:82](../../../../apps/api/app/infrastructure/llm/bounded_agent_model.py#L82)。调用者LangGraph模型节点，adapter_factory解析当前受管answer绑定。before_call先检查活性/权限并记录调用；metadata提供model/output/context限额，不读取或呈现密钥。消息转OpenAI格式，保留reasoning_content，移除非协议name；parallel_tool_calls=False。上下文由project_tool_context投影，折叠观察只留下可恢复引用；原checkpoint保留完整观察。

传输使用complete_tool_turn(timeout=剩余上游期限)。严格解析工具JSON，最多一个tool call。只有明确冗余尾括号可确定性移除；仅syntax repair时要求原标量字面值顺序一致，内容改变丢弃。参数/批次无效产生未执行回执供下一轮纠正，不等于已经调用工具。输出AIMessage携step_id；finally记录耗时/usage/状态。实际provider、上下文窗口、purpose配置属于model runtime固定版本，主报告需另绑定；源码不证明本轮供应商请求成功。

### F-CA-06 · run_chat_stream 的普通分支 / _generate_reply / _plain_chat_prompt

源码：[chat_service.py:304](../../../../apps/api/app/application/conversation/chat_service.py#L304)、367、422、3358、3676。路由service在有envelope+packet时先plan；普通目标最后进入本分支；遗留无service才decide_route。这里发retrieval事件时hits均0，planner为direct_answer_no_tools或p1_stub，不能据事件名认定发生检索。

_plain_chat_prompt保留用户原话为最后user；standalone_query不同则只作“消歧参考”；服务器received_at/timezone不代表业务数据新鲜度。普通生成明确不调知识/数据库/附件，EvidencePack.items为空；instruction context存在时替代普通history并前后复查其source。generator缺失输出未配置说明，支持stream_generate则异步转线程消费，否则generate后64字符块输出。没有独立事实Evidence充分性门禁；出网/模型错误仍由外层处理。结束为空citations+正常done/失败事件；是否本请求走普通分支必须由route及model trace证实。

### F-CA-07 · 附件入口与 capability

源码：[chat_attachments.py:140](../../../../apps/api/app/api/chat_attachments.py#L140)、[originals.py:103](../../../../apps/api/app/api/chat_attachment_originals.py#L103)、147。前提每个入口_require_owned_session，原件受控路径必须auth_session和network binding。capability检查retained/cutover/flag、原件store支持和job service，选择original_job_v1 / async_job_v1 / sync_v1，缺条件明确409/503，不回退绕治理。upload_original只验证/保存用户原bytes并返回uploaded及source hash；process_original要求network revision，通过create_original_job幂等后BackgroundTasks调用process_job。请求202不是解析完成，不应将uploaded附件送给分析。旧sync upload入口仍存在，具体前端选哪条见frontend inventory。

### F-CA-08 · ChatAttachmentService.upload / ChatAttachmentJobService.process_job

源码：[attachment_service.py:148](../../../../apps/api/app/application/conversation/chat_attachment_service.py#L148)、[job_service.py:111](../../../../apps/api/app/application/conversation/chat_attachment_job_service.py#L111)、246。输入actor/session/filename/type/bytes，文件类型/签名/大小由_validate_upload；已有原件record必须完全匹配这些字段。临时文件经ParserRouter.select解析；聊天XLSX明确preserve_formulas=True，知识库不因本处变化。无文本422，截断上限与manifest.source_truncated显式保留；persisting后save或complete_uploaded，成功记录才ready。

process_job受worker semaphore约束，先recover_expired，只取queued；受控job禁止传原data而必须model_scope；旧job验证bytes大小/hash。按阶段CAS更新revision/期限，ready前已有文件；取消或竞争导致CAS冲突，旧新建附件清理、原件处理abort。预期parser/外发拒绝保留安全码，未知异常ATTACHMENT_JOB_FAILED，不把空文本当成功。get_job也可能执行recover_expired写状态，需读接口诊断时记录。该链没有KB发布/索引切换。

### F-CA-09 · build_agent.read_manifest / read_attachment / bind_read_ranges

源码：[bounded_agent.py:104](../../../../apps/api/app/api/bounded_agent.py#L104)、[agent:454](../../../../apps/api/app/application/orchestration/bounded_chat_agent.py#L454)、1975。read_manifest要求ref在request.attachment_refs，store按actor/session读取manifest和原件，验ref及manifest全文content hash，返回source_version/原件hash。read_attachment再次比较先前pin；chunk_ids/query/start cursor互斥交select_attachment_read，参数错误回invalid_parameters且无读取副作用。全文摘要强制顺序页直到每个summary_ref完成，after_model可替换过早结束提案为真实read调用，记录干预元数据。

已读chunk/locator合并进run.sources，key去重、读取新量计数；reused_chunk_ids不冒充本轮读取。source_truncated则累计计数齐仍partial；“全文”仅parser文本，不证明图像/布局覆盖。bind_read_ranges只接受已读chunk：后缀唯一疑似错误返回明确纠正候选，不能自动扩范围；同源声明与chunk集合闭合，空范围拒绝。未指定范围可绑定所有已读，但合同大小限制仍生效；选择过多返回ValidationError，不能认为自动全文无限输入。

### F-CA-10 · submit_attachment_analysis / write_extracted_excel

源码：[agent:626](../../../../apps/api/app/application/orchestration/bounded_chat_agent.py#L626)、572。提交模型候选时先unread_sources再bind_read_ranges；标题与每行证据不一致仅一次提示修改；source-label任务要求所需分类；Excel必须record_set、有效31字符以内sheet_name且排除保留sheet。通过后只写delegation/analysis_draft/excel_sheet_name，返回submitted，后续独立核验为前提。

直接摘录Excel是不同工具：table.verified_rows要求每行quote在请求原话或已读来源中，若有chunks quote必须完整落一个已读chunk；值为原文摘录或null。相同run key=extracted，既有成功operation不同则冲突，避免覆盖。记录操作后按真实locator生成lineage并调用export，成功返回completed指文件注册完成，不代表其它目标也完成。临时模型说完成不取代export和下载校验。

### F-CA-11 · AttachmentPrimaryDispatcher.dispatch / AttachmentFullTextPrimaryRuntime.run

源码：[dispatcher:110](../../../../apps/api/app/application/orchestration/attachment_primary_dispatcher.py#L110)、[full_text_primary:158](../../../../apps/api/app/application/orchestration/attachment_full_text_primary_runtime.py#L158)、[chat_service:2385](../../../../apps/api/app/application/conversation/chat_service.py#L2385)。调用者原chat路由；dispatcher仅proceed且单goal，按full/targeted profile字典找实现；profile结果类型不符拒绝，不能把targeted静默落full。

full-text run验session/envelope/packet/grant/runtime闭合，编译执行计划，构建只含temporary attachment source及获准ref的context，ExecutionEvidenceOrchestrator.run按plan revision+幂等key处理。取末bundle并验证lineage，AnalysisHandoff带充分性decision/directive/budget。候选已给则AttachmentDraftStrategy绑定，不另提一份模型候选。analysis非verified/无artifact拒绝；Delivery非delivered/with_limitations、无view/plan、空compatibility text均拒绝。正常返execution/evidence/analysis/delivery refs，不返回不受限原始chunk。异常标明routing/execution/analysis/delivery首次发现位置；原因码本身不等于根因。

### F-CA-12 · AttachmentDraftStrategy.propose_document / selected_draft_evidence_ids

源码：[draft_strategy.py:18](../../../../apps/api/app/application/analysis/attachment_draft_strategy.py#L18)、63。输入已验证AnalysisInput与模型draft；source_refs必须是Evidence subject refs子集。每行chunks必须全部存在、数量匹配、实际attachment_ref覆盖所称sources，否则OUT_OF_SCOPE。document slot映射overview/finding/action；record_set逐行成独立核验单位，重复行保留不同claim ID，正文重复claim才去重。精确premise由server从Evidence绑定，不是模型提议新事实。claim数和输出token超budget拒绝；限定chunk不覆盖全部Evidence时附SELECTED_RANGE_ONLY。输出candidate/proposal，不自称verified，不读文件/DB。

### F-CA-13 · AttachmentFullTextAnalysisCoordinator.analyze / ClaimVerifierV2.verify

源码：[analysis:80](../../../../apps/api/app/application/analysis/attachment_full_text_analysis.py#L80)、[verifier:121](../../../../apps/api/app/application/analysis/claim_verifier_v2.py#L121)。先检查document_analysis、temporary_attachment requirements、subject闭合、content类型、时区/时间/有效grant。handoff无analysis_input直接not_ready/refused；候选、校验、verified snapshot、output adapter依次执行，最后artifact绑定全部hash。

verify先候选/input binding；budget_exceeded/unsupported提前终止。矩阵/计算独立验证；事实先核验，依赖premise的解释后核验，premise未验证或Evidence不一致拒绝。能按分析scope获取semantic verifier才使用；出网拒绝向上抛，其它绑定失败refused。完成顺序重排回候选顺序，避免异步改变内容/hash。require_request_coverage只对model_proposed_attachment_semantics为真；coverage必须匹配input/candidate hash，技术失败保留coverage unavailable，不伪称“无事实”。全部语义候选失败、只剩原文premise时加ANSWER_UNAVAILABLE；拒绝行/不足coverage形成limitations。verified/with_limitations/refused与request_coverage共同传下游。此卡未穷举每个semantic provider内部协议；模型误判需同request候选/原文/核验回包，不能从reason code推定。

### F-CA-14 · revise_attachment_analysis / revise_generated_table

源码：[agent:686](../../../../apps/api/app/application/orchestration/bounded_chat_agent.py#L686)、848。输入服务端review指定坐标与已读来源；request_id、draft_hash、review_hash均须与当前run一致。不允许重复或额外坐标，document slot不变，删除不带新source；additions仅coverage缺项且非编辑旧表。每行列宽、source label、已有表原列值受保护；coverage补充用cell_updates，不整行覆盖；指定row source只来自该源已读chunk，单行256上限。未完成全部拒绝坐标则存draft_revision_stage并revision_pending；完成后bind ranges写新draft/delegation，返回submitted再重验。删除不能令候选全空。

revise_generated_table输入base_ref+1-based row_numbers，apply_generated_table_edit只筛原行和追加列；required source未读先read_required，成功保存新候选和table_edit，不改旧文件。真正新文件由F-CA-16生成；重新打开原对话选择哪个manifest由model_sources/P7控制，不从文件名猜最新。

### F-CA-15 · verified_table_export / operations_status

源码：[delivery:145](../../../../apps/api/app/application/delivery/bounded_agent_delivery.py#L145)、[agent:1890](../../../../apps/api/app/application/orchestration/bounded_chat_agent.py#L1890)。输入verified view和原draft。所有record_set列必须一致；data_table列label相等、row_count等于实际rows，每cell.status=supported；按原提交行顺序逐个消费已核验行，保留重复次数与view/data_view lineage。多余行或没有accepted行拒绝，允许只通过一部分行，但调用方附limits/部分交付提示，不能冒充全量。

operations_status合并operations真实view、capability_results、未解决query失败、pending_original_goals：全failed/refused给对应状态，混合成功与失败limited；只有全部ready且无未完成原goal才completed。它不是运输连接终态；多个独立结果共享当前guard、citation ID冲突检查，不重算已验证数字。兼容旧checkpoint无view时总量问返回partial，明确不能从预览补算全量。

### F-CA-16 · export / files_event / artifact_file / download

源码：[agent:250](../../../../apps/api/app/application/orchestration/bounded_chat_agent.py#L250)、1957、[online:31](../../../../apps/api/app/application/orchestration/bounded_agent_online.py#L31)、[API:287](../../../../apps/api/app/api/bounded_agent.py#L287)。export check后再次落实禁止文件约束；写临时文件原子replace；已存在同key不覆盖，实际读取Workbook验证sheet集合、数据行、来源明细、可选限制一致才注册hash/url。重复操作内容不同明确冲突；注册files去重artifact_id。返回file不代表其它task成功。

files_event发前逐artifact hash复验。download先owned→guard：当前会话未撤销未过期、owner/session、knowledge revision/release/document、rule definition、附件原件/manifest、旧base file完成态都核对，再artifact_file要求路径直属run目录、文件存在、sha匹配。**下载不要求当前run completed**，所以已注册的部分成果可在任务失败后保留；授权撤销后仍禁止。返回固定XLSX媒体类型；预览由前端/不同family处理，不能拿Office派生能力套在本URL上。

### F-CA-17 · OfficeSkillChat.start / materialize / stream

源码：[office_skill_chat.py:133](../../../../apps/api/app/application/conversation/office_skill_chat.py#L133)、243、434。普通聊天不会自动启用Office：必须用户显式skill_selection、允许flag、QueryEnvelopeV3、同network context/runtime/source。KB混入、外发analysis_output当前不支持，返回明确错误。pin匹配已发布/授权版本，当前origin须dsh_official；table_processing需已确认workbook_plan与xlsx；baseline_copy另需flag/资源/hash与xlsx原件。

materialize按owner/session读取manifest/原件，reject source_truncated/空文本/hash不符；workbook plan按用户选择投影来源，limits限制source数量和字符。require_inputs重复重建比对整个source/binding；有旧任务兼容是否含当前message由invocation决定，不能新版本隐式增加输入。start编译office route、创建DshOfficeExecutor/OfficeSkillPrimary，冻结pin/publication及snapshot，以correlation幂等。stream只等创建任务，立刻office_skill_run + “已创建” + done；文件仍后台运行。前端应继续poll，见P8卡片。

### F-CA-18 · ManagedSkillRunService._execute / download / derive_office_artifact

源码：[managed_run:159](../../../../apps/api/app/application/skills/managed_skill_run_service.py#L159)、367、[office_delivery:124](../../../../apps/api/app/application/delivery/office_skill_delivery.py#L124)。start按actor/source owner、授权、输入snapshot建立幂等记录，最多32活跃任务；入场失败写failed。_execute重新权限/输入检查、running、实际worker；超max_elapsed_ms仅请求取消并记cancelling，shield等真实worker停止，不假称已停。on_verifying必须发生；result需delivery_ready、delivery run/request/pin/publication/source集合匹配、每artifact类型/hash/大小匹配，完成前再核权限/输入才succeeded。CAS有限重试，取消不能反跳succeeded。

download要求owned run succeeded；重查snapshot inputs、artifact metadata/hash/长度，inspect_office_bytes验证格式，读后再次owned/input。full baseline copy禁止派生预览以免计算冻结范围外公式；原件仍可下载并带未重算文件名。derive检查verified text hash，按需native转换PDF/PNG；PDF内容与原文（XLSX格序）核对，PNG验证尺寸格式；最后再读取相同授权原件确认没变。转换调用有外部进程/临时文件副作用，GET预览不等于纯读取。未实跑native环境、字体或转换，不宣称预览成功。

### F-CA-19 · execute.finalize / guard / run journal

源码：[online:214](../../../../apps/api/app/application/orchestration/bounded_agent_online.py#L214)、49、[store:52](../../../../apps/api/app/infrastructure/storage/bounded_agent_runs.py#L52)、77。finalize将run completed但execution_progress limited保持limited；非completed释放失败turn、补start/error/done，保留已完成operations，不抹旧结果；memory revision更新后移除后台job。guard是重放/恢复/下载共同权威，修改影响P1/P4/P6/P7/P8。

store.read验证manifest storage version、committed bytes/hash/count；write禁止重写已提交events，将journal追加并fsync后原子manifest提交，未提交尾字节可截断。旧单文件格式可读，不因新版本直接丢历史。summary是派生索引不是授权；list缺/旧summary时可能写refresh；summary写失败warning不推翻已经提交的run。存储仅单API进程锁，多个worker是否部署由运行基线确认；这不是已发生数据损坏证据。

### F-CA-20 · GoalReportArtifactServiceV1.create / _create / read

源码：[goal_report_artifact_service.py:98](../../../../apps/api/app/application/reporting/goal_report_artifact_service.py#L98)、126、193。只消费已批准composite，不查询数据/再分析。flag、scope checker、audit sink齐备才可用；freeze snapshot，校验actor active、report capability、grant owner、current scope；默认10秒与剩余时间取小。已有同ID必须input相等才复用；renderer输出非空且不超MAX_BYTES，提交前复验deadline、grant/current scope。返回ready/blocked/refused/failed/unavailable，audit失败不得报告成功。read仅html和允许action，store按actor读后复查current scope；HTML preview/export由reports路由消费。运行值/真实渲染未验证。

### F-CA-21 · download_report_export 与报表导出分支

源码：[reports.py:353](../../../../apps/api/app/api/reports.py#L353)、642、1513、1580、1802。export入口按snapshot版本/格式调renderer或排队后台；V4与PDF幂等、生成时间和hash分别记录，不是bounded文件store。download先require_report_export、load authorized report，再artifact所属report、绑定revision；只ready可下。snapshot内容hash、artifact.snapshot hash、文件路径须在export_dir、文件sha（已记录时）匹配，异常审计并404/409；成功审计后FileResponse。历史artifact按其snapshot revision授权，不能把最新report hash套旧文件。此卡完整跟到下载；各V3/V4格式renderer与运行环境内部未逐函数展开，已列未知，不能算全部导出格式验证完成。

## 交接合同与状态对照

|生产者 → 合同 → 消费者|转换/丢弃与错误含义|完成判断/兼容|证据|
|---|---|---|---|
|chat → ChatRequest → _chat/bind|请求完整字段另记payload_fields；恢复仅原显式fields重建，避免默认变化伪造原请求|同correlation不同binding冲突；memory revision CAS另管|F-CA-01～03|
|model → tool JSON → ToolNode|单调用、严格JSON、schema；失败回执不是工具执行；观察投影可折叠但checkpoint可恢复|syntax repair不允许改变候选值|F-CA-04～05|
|附件parser → manifest → read_attachment|原bytes hash、文本hash、parser/version、chunks/locator、truncated；不从preview推全文|job ready才可读；累计parser complete不等于全媒体覆盖|F-CA-07～09|
|draft → AnalysisCandidateSet → ClaimVerifierV2|每row独立claim；source/chunk转evidence_id，含scope闭合；正文slot保留|submitted只是候选；coverage与事实核验分开|F-CA-10～14|
|verified view → verified_table_export → XLSX|只导出supported行；保留提交顺序/重复出现/lineage；limits进说明sheet|部分文件可交付并limited；无accepted行拒绝|F-CA-15～16|
|files → AgentFilesEvent → 前端/history|只传artifact_id/filename/url/sha，不传原文；前端严格run/session/url验证|历史重开仍下载复验当前scope；不猜新旧文件|F-CA-16、P7/P8|
|Office created → office_skill_run → task card|done只结束建任务请求；artifacts初始可为空|run需要succeeded才能下载；poll/cancel另端点|F-CA-17～18|
|run journal → view → observation|view隐藏payload/source快照；ACTIVE但无JOBS显示interrupted|run completed、progress limited、DoneEvent各有不同语义|F-CA-02、19|
|report snapshot → ExportArtifact → download|绑定report revision/content/render_input/artifact hash；旧snapshot兼容分支保留|artifact ready不豁免下载scope/hash验证|F-CA-20～21|

## 共享影响、缺口与最小验证

### P2b：正式知识问答补充（与试检索分开）

试检索展示召回片段，不能证明正式回答已通过事实核验。以下补充绑定源码；运行证据仍为 0。可导航主链是：`chat/_chat`（F-CA-01/03）→ `run_chat_stream` 的 route planning → `execute_goal_handoff` → 注册的 `KnowledgeSearchTool` → `EvidenceAssembler` / goal status → `KnowledgeAgentExchange` 候选暂停与恢复 → `analyze_goal_documents` → `project_goal_delivery` → 原 SSE / history / memory 消费者（F-CA-19）。

|步|真实入口与合同|分支、状态、副作用及结束|证据|
|---|---|---|---|
|1|`search_enterprise_knowledge` / `existing_runtime` → 原请求 route/goal 执行|query/gap 为检索提示，不能替换原 requirement。已有 knowledge_material 复用；已完成工具结果禁止整单重放。goal selection 兼容分支另有原始 goal allowlist、已完成去重和预算|[bounded_chat_agent.py:944](../../../../apps/api/app/application/orchestration/bounded_chat_agent.py#L944)、F-CA-04|
|2|`run_chat_stream.execute_goals` → `goal_orchestration_runtime.execute_goal_handoff`|输入冻结 handoff；max_calls=goal 数加允许 feedback，max_elapsed_ms 受控；恢复材料时返回绑定 outcome，避免重复执行|[chat_service.py:838](../../../../apps/api/app/application/conversation/chat_service.py#L838)|
|3|`KnowledgeSearchTool.execute/_execute_multi_kb/retrieve_scoped`|授权后只读所选 KB/release/document。global strategy 逐库 `retrieve_raw` 后统一 `finalize_multi_kb`；per-resource strategy 逐库 `retrieve`。失败/partial、scope漂移、membership缺失拒绝；不是拿试检索结果直接作答|F-CA-22|
|4|执行结果 → Evidence view/status → analysis request|typed document excerpts 保留 lineage；chat 根据 schema 与 full/partial 选择 EvidenceAssembler 和 status，再按匹配版本构造 analysis request；Evidence 未ready/Analysis未装配返回显式终态|[chat_service.py:1162](../../../../apps/api/app/application/conversation/chat_service.py#L1162)、[chat_service.py:1540](../../../../apps/api/app/application/conversation/chat_service.py#L1540)|
|5|`KnowledgeAgentExchange.admit` → `submit_knowledge_answer` → restore/admit|首次在 Evidence 后、生成前保存 material/hash 抛专用暂停；候选按 requirement/subject/evidence 范围校验。恢复检查原请求、session、grant 期限，重新admit比较稳定内容；submitted不等于verified|F-CA-23|
|6|`analyze_goal_documents` → `_analyze_goal_entry_impl`|候选与请求绑定；exact excerpt 和语义核验分别处理；subject覆盖与quality覆盖检查可清空结果；局部允许限制仍须受 policy 约束|F-CA-24|
|7|`build_goal_delivery_request*` → `project_goal_delivery` / composite|按verified claims选现有citation；依赖失败blocked，整体拒绝可withheld其它已ready结果，限制使整体partial。原事件流输出正文/引文，run终态独立记录|F-CA-25、F-CA-19|

### F-CA-22 · KnowledgeSearchTool.execute / _execute_multi_kb / retrieve_scoped

源码：[agent_tools.py:573](../../../../apps/api/app/application/execution/agent_tools.py#L573)、722、757、878、984、1039。输入 ExecutionNode+ToolExecutionContext 或 KnowledgeSkillScope、effective_query、period、trace/release。前提 `assert_node_authorized`、精确 node scope、配置 rerank stage 一致、grant当前有效。单KB不支持的 document/attachment过滤拒绝；多KB把 document selection、product section/版本/source span落到metadata filter。执行线程调用读取并记录阶段耗时；global阶段在候选进入重排前再授权、合并后再查membership和 evidence_ingress授权。无items为empty envelope；有items为ok+typed excerpts+原citations，data_as_of未知不能伪作新鲜。并发异常单项展开，多项保留ExceptionGroup；跨范围、partial、membership无服务均失败。结束只证明检索合同完成，不证明答案。向量/模型读取为副作用，当前实例是否 global 以主配置证据为准。

### F-CA-23 · KnowledgeAgentExchange.restore / admit 与知识候选提交

源码：[knowledge_agent_exchange.py:24](../../../../apps/api/app/application/orchestration/knowledge_agent_exchange.py#L24)、49、95；[bounded_chat_agent.py:1023](../../../../apps/api/app/application/orchestration/bounded_chat_agent.py#L1023)。输入planning/outcome/analysis request，以及可选snapshot/proposals。check调用当前控制；restore检查schema/hash、handoff envelope等值、原raw_query/session、grant过期与batch存在。admit只取知识问答任务，保留 subject、dimension、Evidence ID与原citation；首次生成稳定hash并抛 `KnowledgeEvidenceReady`，是有意暂停，不是任务失败。提交必须当前material_ref匹配、候选任务集合完整、claim来源属于对应requirement/subject，失败返回无副作用参数回执；成功写 knowledge_drafts/delegation。二次admit比较task/evidence稳定内容，再将候选交独立Analysis；结束条件是授权候选进入核验，尚无发布权限。

### F-CA-24 · analyze_goal_documents / _analyze_goal_entry_impl

源码：[goal_document_analysis.py:74](../../../../apps/api/app/application/analysis/goal_document_analysis.py#L74)、341。输入typed request、strategy、semantic verifier、budget和开关。验证版本/flag组合，按原goal分摊预算；不能分配预算则返回failed entries。依序处理已ready goals并合并先前terminal，业务行、subject partial、普通/联合文档各走声明分支。strategy.propose_goal产物再次核对请求binding；unsupported→refused，budget或核验基础设施失败→failed。exact_excerpt确定性核验，semantic/premise解释调用 verifier.verify_goal_many；未知mode拒绝。subject覆盖不全清空verified；quality模式再assess_goal_coverage，仅allow_limited允许特定不完整降级。输出带verified/rejected claims与limitations的batch；section_consumer仅消费已核验entry。这里可能调用模型但不直接检索。底层semantic provider/prompt与各version schema全部字段未逐项深读，列unknown，不能宣布所有事实正确。

### F-CA-25 · project_goal_delivery

源码：[goal_delivery_projection.py:305](../../../../apps/api/app/application/delivery/goal_delivery_projection.py#L305)，调用方[chat_service.py:1688](../../../../apps/api/app/application/conversation/chat_service.py#L1688)。只接受声明版本并重新model_validate；输入Analysis batch、citation_catalog与冻结request，不读取外部数据。按goal依赖递归解析，ready/partial只投影verified claims，按subject原顺序展示，Evidence ID查唯一catalog生成引用。任一refused可withhold其它ready；fact模式失败也整单withhold；其它failed/blocked使总状态partial或failed；有限答案由ready降partial。只保留实际用到citations，输出request/trace/actor/release/hash齐全的projection。无存储写入；失败通过版本/schema异常或显式outcome，上游按终态转错误。composite renderer和所有历史版本适配内部未在此卡逐行覆盖。

P2b未知项：`CurrentOrchestrationRuntime.execute_goal_handoff` 的全部DAG/feedback路径、EvidenceAssembler各schema内部规则、knowledge selection兼容执行器、AnswerService旧doc/hybrid兼容分支、语义模型provider与真实文本质量尚未逐函数覆盖。已追踪具体调用入口与交接，不能将这些深层点计作已理解。它们也不是本轮另开修复的授权。

1. **共有完成语义的接缝**：bounded run完成、部分内容、Office后台完成、HTTP done分别由不同函数决定。现有明确分支是设计事实；若UI把它们混为成功才是用户可见缺陷。优先以同一run复验“部分正文+未完成目标”“Office已创建但未完成”“EOF缺done”，不能拿不同任务拼接；前端SSE调查另有独立证据。
2. **普通写作/附件/知识共享调度**：改BoundedChatAgent、受管model source投影或guard会影响多路径；没有工具输出也转原route，候选修订复用同checkpoint。当前未获普通写作故障的完整trace，故标假设。最小验证是一条普通写作及其“缩短”追问，逐步对照raw/effective/history、route、模型调用次数、最终文字和历史，不修改业务代码。
3. **产物语义与读取副作用**：bounded失败后已注册文件允许下载，managed Office必须succeeded，报告要求ready+revision；原件job读取可能回收过期状态，AgentRun列表可能刷新summary，Office派生GET会执行转换。调查读取需要先看实现，不以HTTP动词推断无写入。运行环境未知保留，不自动统一这些行为。

## 覆盖与可复验测试入口

本分工初始 17 文件/312 符号（含67个API声明）；v2为27文件/498项；补充P2b后v3为31文件/579项，其中67个API声明、12个 @tool。它是函数与API混合登记分母，**不能直接当579条业务链路，亦不可与全仓API计数相加**。详细卡片25张，明确映射80个关键符号，499项仅登记；实时调用0，执行测试0。卡片实际覆盖符号列表和未覆盖项在inventory中单列。主链关键函数仍可能含深层provider/格式实现，未知不算已理解。

未运行测试。可复验现有源码：`test_bounded_agent_online.py`（断线、尾事件、取消、显式交付失败、旧deadline/lease）、`test_bounded_agent_verified_delivery.py`（同图修订、身份/坐标、部分行导出、旧表保护）、`test_bounded_attachment_read.py`（全文页尾、跨附件、定位补读）、`test_bounded_transformation_context.py`、`test_agent_files_event.py`（历史与URL绑定）、`test_attachment_draft_strategy.py`、`test_attachment_full_text_primary_runtime.py`、`test_attachment_request_coverage_runtime.py`。测试存在只说明可用验证入口；断言条件和当前真实业务未等同。

没有修改业务源码、创建业务数据、调用真实模型或验证Office转换；实际加载版本、模型选择质量、所有导出格式及真实多轮内容仍需主报告场景证据，不能据本静态图宣布系统稳定。

## 最后一次漂移复核附录

主报告收尾发现其它写入后，仅复读影响 F-CA-10～15 的四个合同/核验文件和一个直接调用者，没有从 HEAD diff 推断“本轮改了什么”。准确最后读取 UTC、SHA-256、基线对照和读取范围记录在 [source-hashes 的 supplemental_reads](../evidence/chat-artifact-source-hashes.json)。这是对原卡片前提的补核，**不增加579项登记分母或25卡片完成数**；未展开的分支仍为未知。

|文件/核心符号|复核后的当前前提与结论|受影响卡片|
|---|---|---|
|[attachment_analysis_draft.py:206](../../../../apps/api/app/domain/agent_run/attachment_analysis_draft.py#L206) `AttachmentDraftClaimV1.chunks_for_row/_unique_sources`；317 `_expand_recommendation_items/_slots`|非空行级 chunk selection **替换**公共selection；null继承。document/record_set互斥，表格需statement_kind与独立来源性质列。预校验仅在已有数据中存在唯一正式来源标签列时补其未声明元数据；混合fact/recommendation按连续行分组并保留行来源顺序，recommendation items可展开。上限在展开后计算：总22、conclusion≤1、overview≤1、finding≤8、recommendation≤12，均无必选slot。校验不授予事实正确性。原“提交仅候选、来源闭合、修订后重验”仍有效；需要补充不能以输入claim个数直接预测最终候选坐标或预算。|10、12、14|
|[attachment_document_proposal.py:24](../../../../apps/api/app/domain/agent_run/attachment_document_proposal.py#L24) `_rectangular/claim_text`；100 `verified_attachment_record_views`|列2～8且唯一、矩形、补充建议列索引唯一/范围内/显式建议前缀；完整canonical claim≤16000字符。proposal metadata须与candidate文本相同；转view必须candidate/input hash相同、accepted claim文本相同、语义核验原因码正确且有Evidence。合并同表同subject view时每页最多32行，不去重数据行。原“逐行核验后导出保留通过行和原值”仍有效；行分页不能当业务缺行。|12、13、15|
|[attachment_document_template.py:17](../../../../apps/api/app/domain/agent_run/attachment_document_template.py#L17) `DSH_ANSWER_GUIDANCE` / `AttachmentDocumentContentV2._closed_shape`|当前output policy revision=22；slot为conclusion/overview/finding/recommendation，audience仅recommendation，且建议为单body单audience、无title/items/note。完整canonical内容含标题/audience，Delivery不能补事实。提示强调共同条件适用范围、表名/列名也须有行所选来源，不能把规定当可选建议。原“展示不创造事实”仍有效，但提示版本与输出组织会影响真实文本；未验证模型是否遵循。|10、12、13|
|[attachment_verification_alignment.py:33](../../../../apps/api/app/application/analysis/attachment_verification_alignment.py#L33) `review_units`；312 `AlignmentPayload`；347 `validate_alignment`|当前协议v5.4；标题、父级条目、单元格、audience分单位，保留原字符offset/父级关系。Q引用必须在已选Evidence组；未知引用直接scope失败，E误作Q属于协议错误且不隐式转换。每unit一次覆盖，parts原文顺序覆盖与3种关系齐全；建议recipient适用性与其中事实分开。positive仍需引用/前提（独立中性标签除外），negative需具体gap；缺失记录/频率丢失规则可否决。aggregate由所有unit/parts/relations推导，保留已通过片段只作修订上下文，不准局部单元格直接发布。原“独立核验、修订后重验、scope不扩张”仍成立。|13、14|

直接调用者 [attachment_semantic_entailment_verifier.py:611](../../../../apps/api/app/application/analysis/attachment_semantic_entailment_verifier.py#L611)、638、719、1148 已补核：单项/批量均调用同一 `validate_alignment`；单项协议修复最多2次（开关关闭则1次），沿原scope和时钟；内容拒绝不进协议修复，scope异常拒绝；只有aggregate supported且无summary才 `_supported`。这证明控制接线仍在，不能证明语义判断质量。其余provider、batch全部调度和提示内部仍未穷尽。

本次复核**没有推翻已有主链结论**，但细化了候选展开/坐标前提、表格分页、最新提示与核验协议限制。源码摘要漂移意味着早期文件版本与最终文件版本不可混作同一次运行；未调用模型、未重启、不宣称正在运行的无reload进程加载了这些变化。
