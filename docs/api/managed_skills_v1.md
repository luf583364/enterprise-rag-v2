# 企业技能与办公任务 V1

> 2026-11-16 已从当前源码移除本入口。本文保留为历史合同；旧记录及数据库迁移不在本次删除范围。


当前执行边界见 [受控 DSH Agent ADR](../decisions/2026-10-22-managed-skills-office-agent-v1.md)。DSH 官方 `DeepSeekHarness.run` 是既有 Execution 层内的一次有界能力调用，复用主链 `Query Routing → Execution → Evidence → Analysis → Delivery`。确定性转换、重算、预览继续作为文件处理工具复用。

2026-10-23：合同、接线与合成回归已有实现；目标 Linux 镜像的实际隔离通过，真实 Agent 使用批准 GLM 完成合成 DOCX/PPTX 生成、内容门禁与授权下载。其他场景、完整生命周期和质量验收仍在验证，真实业务验收保持暂停。各项状态与证据见[执行计划](../plans/2026-10-22-enterprise-skills-v1/task_plan.md)，不以固定 Office 操作或镜像 health 代替 Agent 验收。

## 控制面

2026-10-25 增量：标准文本指令使用 `managed-skill-version.v2`、`adapter_kind=instruction`。
版本读投影 `publicationPolicy=instruction_check` 表示自动检查后可直接开放，不要求 Office trial；
发布额外提交 `modelUseScope`（默认 UI 选择 intranet_only；configured_models 需要出网授权管理权限）。
员工 `instruction_skill_selection` 与 Office 选择互斥，纯文本普通聊天沿原链路运行。
`userInvocable/modelInvocable` 来自包声明并由服务端复核。下文 Office 门槛继续适用于 office_trial。
完整来源、版本、装载与回退合同见 `docs/decisions/2026-10-25-managed-instruction-skills-v1.md`。

表格补列计划的 `columns[].output_column` 必须跨来源唯一。当前没有来源优先级合同；多个来源争写同列会在执行前以 `workbook_enrich_target_ambiguous` 拒绝，员工需分别命名或选择唯一来源。此限制不影响纵向合并的明确同列映射。

所有接口要求浏览器 auth session；管理员读取要求 `system.runtime.read`，导入/检查/试跑/发布/停用要求 `system.platform.manage`，授权变更要求 `authorization.grant.manage`。写请求保留既有 Origin 校验。请求外层 camelCase，嵌套不可变领域对象与响应记录保留 snake_case，前端不另行解释权限。

`/api/admin/managed-skills`：

- GET 根目录、GET `/{skillId}`、GET `/runs?skillId=...`：版本、检查、授权和运行记录。
- POST `/register-official`：`kind` 为首批适配器之一；记录企业 wrapper 与官方原始资源 hash，不冒充官方自带的业务语义。
- `kind=source_report`（资料报告）复用本次owned_text/owned_attachment、现有office.document.create和verified_extracts，只整理可逐行核验的资料摘录。它有独立skill_id/pin，仍需检查、真实试跑、发布和员工授权；不接受verified_analysis，不继承历史报告许可。旧verified_report与其发布版本不修改。
- POST `/import-zip`：multipart ZIP；POST `/import-github`：`repository/ref/directory`。GitHub ref 固定到 commit，逐 blob hash 检查；不执行安装或脚本。
- POST `/bind-adapter`：精确 `skillPin` 与已登记 `kind`，创建新版本；未知脚本/插件不获得执行权。
- POST `/check`：`skillPin/expectedRevision`；兼容性为 unchecked/ready/needs_adapter/unavailable/unsupported。
- POST `/trial`：`skillPin/sessionId/message/attachmentRefs/outputFormats/idempotencyKey`，报告引用为完整 `requestedAnalysisOutputRef`。V1 执行一次一个 docx/xlsx/pptx；PDF/PNG 从成功文件按需派生。服务端保留真实运行 mode，不接受客户端自称 trial。试跑复用本人当前会话、ModelRequestRuntime、来源与网络授权，不能由管理员身份绕过出网检查；报告当前按下述来源限制拒绝启动。
- POST `/publish`：`skillPin/expectedRevision/expectedStateRevision`。必须检查 ready、同 pin 的持久 succeeded 试跑与验证产物。
- POST `/{skillId}/disable`；PUT `/{skillId}/grants`：CAS `expectedRevision`；授权主体 USER、ROLE、DEPARTMENT，部门仅有效成员关系。

精确 pin：`{skill_id, revision>=1, skill_version, content_hash: SHA256}`，禁止 latest/main 代替版本。版本同时记录精确 `sha256:<64hex>` 镜像身份、SDK/runtime、profile 与资源 hash；`resource_hashes["dsh-image-sha256"]` 定位原镜像，不用当前候选 tag 重定向旧任务。发布新版本不重写历史 pin；在途旧版本仍须当前技能启用、原版本 published 与当前 grant。所有变更复用 UserActivityRow，业务与审计同事务。

## 员工入口

GET `/api/chat/managed-skills` 返回当前用户可用版本和健康原因。管理员无隐式员工执行权。原 prompt 快捷入口保持独立语义。

POST `/api/chat` 可携带 `skill_selection: {pin,output_format,title}`。选择仅作用于本次请求，不把 `/技能名` 当权限或可执行指令。报告沿用 `requested_analysis_output_ref` 和 `delivery_preference: report`。附件和分析结果必须本人有权读取，客户端历史文本不构成来源授权。

共享短期记忆仅在原入口准备一次。显式办公任务使用当前输入与选择的来源，不自动引入旧会话内容。QueryEnvelope 保留实际消息 revision（可为 0）；新的请求内 ContextPacket artifact revision 至少为 1，原消息版本仍由 QueryEnvelope hash 封闭。

## 来源、模型与执行边界

服务端将当前本人文本、本人会话附件原件与未截断解析绑定到不可变来源集合；重新读取时核对 owner/session、版本、hash 和当前访问权。Agent 的任务内工具返回及派生内容继承这组完整来源，不得混入其他任务材料、环境中的 Evidence、数据库或知识库。客户端历史文本和“verified”标签不能创建来源许可。

附件 `content_sha256` 绑定原件字节，`text_sha256` 绑定解析文本；解析 manifest 的 `content_hash` 与后者比较，原件仍由当前来源重读复核。授权范围比较附件集合，但保留用户选择和输入来源顺序，避免把制度对比的新旧文档顺序改写。

2026-10-23 修复：新任务即使携带附件，也保留当前非空消息为唯一 `owned_text` 来源，并按原消息、actor/session 与摘要复核；Worker 的 `task_instruction_source_id` 指向这一来源，不复制正文。该指针只帮助执行用户选择/排版要求，不创建授权或放宽事实验证。有附件的制度对比必须选出两份附件，不能把当前操作文字当成第二份制度。旧附件-only任务快照按原集合复核，保持历史授权下载兼容。

来源上限仍为16个，每源50万字符、合计100万字符；非空当前消息占一个来源，因此最多15份附件（若另有分析来源还需占位）。服务端在创建任务前检查数量/文本预算，超限返回 `skill_input_limit_exceeded`；不默默截断或只处理部分附件。Chat普通附件上限不因Office限制改变。

每轮宿主代理都复用当前 ModelRequestRuntime 的已发布模型、接收方、用途与来源授权。`complete_tool_turn` 将完整 messages、tool_calls、工具返回和 tools 定义一起计入输入预算，在读取凭据前与实际 GovernedHTTP 发送边界检查授权；Worker 不能覆盖模型、提供方 URL 或密钥。Worker metadata 的输出预算不超过 32768 token，并与已发布模型、绑定及单次调用预算取较小值，不能放大模型限额。GLM 仍按既有参数处理 thinking。工具调用只返回已声明函数、严格 JSON 参数与白名单完成结果；工具业务参数由注册工具校验。实际多轮调用、文件内容核验和授权下载分别保留证据，不能仅凭 SDK 成功文本放行。

当前公开工具消息合同不携带 `reasoning_content`。对 provider_key 为 `deepseek` 且模型为 `deepseek-flash` / `deepseek-v4-pro` 的非空 tools 请求，共享协议适配器显式发送 `thinking: {type: disabled}`，覆盖首次调用、工具结果续轮以及仍带 tools 的最终回答（包括 tool_choice=none）。这是对当前非推理内容工具传输的模式选择：DeepSeek thinking 工具模式要求后续回传 reasoning_content，不能依靠供应商默认值与响应字段剥离同时满足该协议。[官方 thinking 文档](https://api-docs.deepseek.com/guides/thinking_mode/)。既有 JSON 请求继续关闭 thinking；普通无工具且非 JSON 的请求保持供应商默认，未知模型及其它提供方规则不变。不新增推理字段或存储、配置或端点，不放宽参数 JSON、来源授权和调用预算，也不将 thinking 协议差异认定为已观察到的非法 JSON 的原因。

当前拒绝边界：

| 情况 | 结果 |
| --- | --- |
| 历史 AnalysisOutput 虽已验证，但尚未具备完整历史来源的模型出网许可 | `skill_analysis_egress_unavailable`（409）；不把历史数据库/文档来源重标为当前用户文本 |
| 自定义导入包尚无受治理的模型输入来源策略 | `skill_package_model_scope_unavailable`（409）；可导入和保留版本，不因绑定适配器或有模型配置而获得云端执行权 |
| 会话、网络上下文或模型/来源授权不完整 | 明确拒绝，不回退到其他模型、直接公网调用或无权限模板执行 |

首批可进入执行检查的包仅为服务端官方 wrapper 与当前精确版本的公开 DSH 参考文件，运行前再次逐字节核对。管理员发布权、员工技能授权、文件可读权、模型使用权和材料出网许可分别生效。

Worker 在无网络、非特权、只读根文件系统容器内运行官方 SDK；任务工作区、session 和 DSH_HOME 独立。模型请求经容器内 loopback 适配后由进程 stdin/stdout 送到宿主治理入口，不挂载宿主项目、用户目录、Docker socket 或密钥。profile 关闭默认用户/项目技能扫描与未批准的 Web、下载、插件安装和遥测路径。容器不可用时失败关闭，不在宿主裸跑 Agent。

Office 内部请求总预算上限为 240 秒、主链单次能力调用，最多 16 次任务内模型请求；每轮不超过 90 秒，实际取剩余时间，输出不超过已发布绑定与 32768 token 中较小者。只在 Office Execution 装配时向既有 PlanExecutor 注入这一预算类型，普通调度仍保留原 120 秒上限。候选镜像清单声明 `max_task_seconds=240`，宿主分别为 worker 与外层清理预留 5 秒/2 秒；旧清单无此字段时保持 120 秒。客户端不能提高这些限制，ScopeGrant 到期/撤权仍立即拒绝。

## 事件与持久任务

表格接线 integration.v1 已由负责人批准，详见 [工作簿合同第10节](../decisions/2026-10-23-office-workbook-transfer-contract-v1.md)。官方目录增加 `table_processing`，员工 `skill_selection.workbook_plan` 与管理员试跑 `workbook_plan` 使用同一 `office-workbook-plan.v1`：明确操作 concat/enrich/reconcile、每份附件的工作表/表头/行列选区、基准、单键/组合键、逐来源字段映射。来源必须恰好等于本次已授权附件集合；客户端不能提交服务端 binding、路径或检查结果。当前仅 `new_values` / XLSX，无规范化；`baseline_copy`、公式选区及复杂特性明确拒绝。

服务端重读所属原件，绑定原件 hash/版本与选区投影。ScopeGrant 保持原附件范围，模型出网仍使用原件授权闭包，不能将投影 hash 冒充 manifest hash。Execution 用确定性规则准备数据并由官方 Agent 制作真实 XLSX；文件复读检查形成 `office_workbook_candidate.v1`，纯 Analysis 从冻结输入独立验证操作规则。模型 sidecar 不提供表格成功证明。对账/异常记录和所有候选单元格都须通过验证；相同原件或候选的 hash 漂移拒绝。

任务 JSON 和 `office_skill_run` 事件增加可选 `workbook_summary`：`input_rows/output_rows/matched_count/changed_count/unresolved_count`，均为严格非负整数，旧记录为 null，仅 succeeded 可携带。未解决计数为问题条数，非行数；存在问题时 UI 显示“部分完成”，保留可核验的无歧义结果与异常表。摘要沿现有 JSON 任务记录持久化，无新增数据库表或迁移。旧纪要、对比及资料报告的 invocation hash 保持兼容。

`FF_V2_OFFICE_TABLE_PROCESSING_V1` 默认/示例为 false，本地验证意图为 true；依赖既有目录、办公执行、附件及模型治理。关闭后拒绝新表格任务和 CSV 聊天上传，原技能及已验证历史下载保持原授权检查。CSV 当前聊天入口仅 UTF-8（可带 BOM）、逗号；知识库不开放 CSV。选择器同时支持 GB18030/其他分隔符的内部能力不等于上传入口已支持。需重启后端加载；不自动发布、授权或切换服务。

新增 SSE `office_skill_run`，合同 `office-skill-run.v1`：`request_id/run_id/session_id/status/skill_pin/artifacts/error_code`。状态 queued → running → verifying → succeeded；另有 failed/cancelling/cancelled/timed_out。只有 succeeded 可携带产物，候选文件路径/字节永不出现在事件中。非流式 ChatResponse 使用同一 `office_skill_run` 对象。历史消息的 `message-structured-result.v1` 保留 `blocks:[]` 与此对象，刷新后重新查当前授权的 run。

GET `/api/chat/managed-skills/runs/{runId}?sessionId=...`；POST 同路径 `/cancel`。状态与 session/actor 绑定，重复提交同幂等键仅返回同一任务，修改负载冲突；新尝试须新键和独立工作区。取消/超时需停止并回收实际任务容器及其进程，恢复前必须确认旧容器已停；无法确认则保持未完成且停止该模块接纳新任务。实际隔离、容器超时、SDK启动后撤权、正式API取消及独立服务进程崩溃恢复已有合成证据；没有重启线上API。宿主在收到Worker消息、模型线程开始和返回后复查取消，拒绝迟到消息；已发送的远端请求不能撤回，不能对任意取消时序承诺零模型调用。

办公调用达到模型轮数上限时，通过既有工具错误信封保留已知预算原因，任务返回 `skill_run_budget_exceeded`；未知异常继续安全泛化，超时保持timed_out优先。此变更只增加既有error_code字符串值，不改变SSE/任务字段。

## 产物交付

GET `/api/chat/managed-skills/runs/{runId}/artifacts/{artifactId}?sessionId=...&output=original|pdf|png`。

- 原始文件需 owning run succeeded，产物 ID/hash/大小与记录一致，且当前 grant、本人会话、原材料和历史分析来源仍可读。
- PDF/PNG 仅从以上文件按需调用固定 DSH Office 操作，操作前后复核授权与原始 bytes。PDF 实际提取文本必须与已验证文件一致；PNG 验证真实图像，仅提供首页。字体缺失写入响应 `X-Office-Missing-Fonts`。
- 派生操作的容器同样纳入取消、超时及重启清理范围，不能仅回收主 Agent 容器；具体恢复接线与真实中断证据分别验收，下载响应完成不能代替实际停止确认。
- `Cache-Control:no-store`、`nosniff`、安全 Content-Disposition。下载不接受 worker 绝对路径，候选文件不可读。
- 原内容分支保持 `verified_extracts` / `verified_text_diff`；表格使用 `verified_workbook_operations`。经2026-10-23 owner review r2批准的会议增量另有 `verified_structured_meeting`：仅字段级支持的精确抽取或单事项有依据改述，不开放自由摘要。合同见 `domain/skill_runtime/meeting.py` 和对应增量ADR。
- 会议生成及独立语义核验共用原任务16轮/240秒额度、同一批准模型入口与现有授权；unknown不作为已验证事项。Execution依据核验结果生成最终文件，Evidence/Analysis核对实际抽取内容及最终hash。不能只信 candidate.json、成功文本或退出码。开关 `FF_V2_OFFICE_STRUCTURED_MEETING_V1` 默认false；关闭后新任务保留原摘录路径，不把运行中结构化任务静默降级。

共享字节检查拒绝带DOCTYPE的XML（包括UTF-16）及允许集合外的XLSX公式，不因缺少缓存结果而跳过公式检查。候选接纳、固定Office操作及历史原件下载复用该检查；既有危险文件保持拒绝，不重写历史字节。公式支持范围仍为既有简单函数/同表范围，不将此视为任意Excel公式兼容承诺。

## 扩展

2026-10-23：资料报告 source_report 已在独立合成库通过官方Agent的管理员试跑/员工执行和授权下载闭环，证据见 `docs/reports/skills-v1-synthetic/phase1-20261023-source-report-heading/verification.json`。请求 title 是任务名称；Worker只从允许的 document_heading 生成正文标题，不能将任意任务名称写成未经核验的正文。历史分析源的外发拒绝不变。

表格三操作当前仅有Execution内部未验证候选helper及合成文件实测，不属于本API已发布能力。新增表格计划、候选核验和Delivery枚举仍为[跨工作簿合同第10节](../decisions/2026-10-23-office-workbook-transfer-contract-v1.md)中的PROPOSED字段，不能提前发送给旧消费者。

目录、不可变版本、发布/授权和任务 DTO 不依赖三个业务场景。会议纪要、制度对比、已验证分析报告是初始适配器，报告仍受上述出网来源阻断。新增能力需登记具体适配器、版本化输入输出、来源许可与验证策略；当前不支持的包保持待适配或明确不可用。多目标/DAG/结构化编辑沿既有 Execution 机制扩展，原文件作为不可变输入，修改结果创建新版本。

技能、SDK/profile、工具资源更新先建立候选版本并检查、真实试跑、发布、显式授权，保留旧任务依赖及可回退镜像。离线包导入只加载精确镜像，不自动 tag、发布、授权或切换流量，见 [部署与回退操作指南](../operations/managed_skills_office_tools_v1.md)。两枚既有开关控制目录与执行，关闭不能削弱数据控制或改变普通问答合同。
