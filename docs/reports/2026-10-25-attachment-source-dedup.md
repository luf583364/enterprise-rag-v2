# 附件分析来源绑定重复计数修复

日期：2026-10-25。范围：普通智能对话的附件分析来源交接；不新增办公能力、合同、配置开关或授权。

状态：代码修复、隔离回归及负责人批准的共享 API 加载完成；原文件真实分析重试尚未执行。

## 18:05–18:06 负责人确认其他任务完成后的再次重启

负责人回复“做完了。重启把”后执行。停止前确认没有活动聊天、Office 或报告任务，后端源码与上次固定快照一致；差异仍仅为两个前端诊断文件和说明文档。复用前次已验证的正常停止与启动流程，没有重做业务验收或修改代码。

18:05:46 旧 API PID48864 与启动器 PID25156 正常退出；18:05:47 新 API PID35952（启动器 PID32332）启动。18:06:17 健康/就绪均为 200；18:06:49 最终核对通过，未登录会话仍为 401，前端登录页 200，前端 PID10820 不变。配置、镜像和数据库版本保持一致，使用新的空缓存路径；没有强杀、数据库迁移或附件重试。

本次证据：`artifacts/r2-release/attachment-reload-20261025-02/` 中的 `prepared.json`、`stopped.json`、`launch.json`、`readiness.json`、`completed.json` 及启动日志。当前实际 API PID 为 **35952**，下方首次重启 PID48864 为历史记录。没有新增对话或外部模型调用，真实文件效果仍需用户重新发送分析请求确认。

## 17:54–17:56 已批准的共享加载结果

负责人在确认“真正重启共享 API，并核对补丁加载和服务就绪”后回复“可以”。已完成实际重启，不再是桌面复用。全部本轮运行证据位于 `artifacts/r2-release/attachment-reload-20261025-01/`。

- 17:54:30（UTC+08）旧 API PID18740 和启动器 PID4688 经一次 `CTRL_BREAK_EVENT` 正常退出。日志有 `Application shutdown complete` 和 `Finished server process [18740]`，5100 端口释放，无强杀或重复停止信号。证据：`stopped.json`、`stop-attempt.json`。
- 17:54:31 新 API PID48864 启动，启动器 PID25156；沿用冻结 runtime、原 `apps/api` 目录、正式 `app.main --no-reload` 入口、原受控配置及精确 Office 镜像。使用新的空 pycache 路径与 `-B`，未复用旧缓存。证据：`launch.json`、`api.stderr.log`。
- 17:55:16 首次健康与就绪观察均 200；17:56:12 最终核对仍通过。未登录会话接口为 401，前端登录页为 200。证据：`readiness.json`、`completed.json`。这些是实际观察时间，不把它们称为精确测得的中断时长。
- 正式运行环境的预启动导入检查确认 `_evidence` 字节码引用 `_unique_sources`；新进程命令、目录、启动时间、空缓存和启动前后匹配的后端源码共同证明本次加载。修复文件摘要仍为 `bdab430b4fc53b107494033430516364d6e0daec21af7e645d0a8ee306896c90`。证据：`prepared.json`、`completed.json`。
- 137 项功能开关、Office 镜像均匹配，数据库版本仍为 `20261022_0059`，模型发布与 activation revision 6 未切换。前端 PID10820 及其创建时间不变。没有执行数据库迁移、业务文件修改、技能发布或 Git 提交推送；正常启动包含既有恢复/清理及本地模型预热，不声称整个数据库零写入。

本次保留当前源码快照与旧维护包。初始快照期间发现其他任务更新诊断相关文件，停止前检查拒绝执行，服务保持在线；随后固定最终快照 `target-final/`。其中后端还包含附件失败原因与运行诊断投影等其他已在工作区的改动，不能将此次加载描述成仅热更新一个文件。已有 `logs/diagnostic-reasons-final-backend.xml` 为 80 项通过，作为对应范围的既有证据引用，不与本轮原回归拼接为一次全链路验收。

最终源码快照摘要为 `5de776b066244c6fad19728153535ef61b17787bb4a19e4830a39140a9f7ab5d`；加载后 `apps/api/` 源码投影摘要为 `36296306313ebc8d4a9d1790e2552ed67c143bd62ebcdcee0d3f0e4d0293b98e`。快照后的两个前端诊断文件及 `docs/api/operation_snapshot_v1.md` 更新已单独记录在 `completed.json/non_api_drift`，不属于本次 API 加载，未阻止其他任务继续工作。未覆盖工作区文件，未使用回退。

本轮没有新增聊天或外部模型请求，没有重新外发 `工作计划表.xlsx`。共享补丁加载已确认，但真实附件分析与最终内容正确性仍需重新发送请求验证；历史失败消息不会被重启自动改写。

## 17:33–17:35 用户重试后的复核

用户反馈已重启但仍失败。新请求 `a86bf600-d12d-4157-9e5d-582a15037de3`（17:33）和 `36b22297-16c4-44af-a6b2-ab642b0f1d27`（17:34 发起、17:35 结束）仍然失败于同一 `attachment_bindings` 61/32 上限；原始 traceback 分别位于同一 `api.stdout.log:387`、`:468`。不是本次查出的新解析缺陷。

只读进程核对确认：5100 监听者仍为 PID18740，创建时间为 2026-10-25 12:55:19，命令仍使用冻结 runtime、原 maintenance pycache prefix 和 `app.main --no-reload`。这早于本次补丁和 17:16 完成的隔离回归。

`logs/desktop-runtime/20261025T093345Z-45596/launcher.log` 在 17:33:50 明确记录 `Preserving the maintenance-managed API. Desktop startup will connect without restarting it.`，随后事件为 `maintenance_managed=true, reused=true, created=false`。这与 `start-dev.ps1:300` 的维护运行时只复用分支及 `docs/reports/2026-10-25-desktop-api-reuse.md` 一致。此次桌面重新启动没有重新加载后端业务代码。

traceback 的旧行号对应旧进程字节码，显示的源代码文本却已来自更新后的磁盘文件，两者错位；不能用错误栈显示了 `_unique_sources` 字样来证明补丁已加载。

当前需要处理的是受控加载：目标为上述 5100/PID18740 维护 API，先核对活动任务、当前工作区漂移和受控启动配置，保留回退资料，再正常停止并按原运行方式启动，核对新进程身份、创建时间、来源文件和健康状态。重启会短暂中断共享 API，并可能加载工作区中其他尚未生效的后端改动，不能描述为“仅该单文件热更新”。不以修改桌面强停规则来绕过既有维护边界。本次复核未停止服务、修改业务代码、运行测试或新增模型调用；此前“重启后重试”的说明应明确为维护 API 的实际重启，而非桌面重新连接。

## 原始问题与证据

用户在“智能对话 73”要求分析 `工作计划表.xlsx`，页面返回“附件分析未能完成”。对应 request_id 为 `67f0bb9b-d677-4b35-a18a-64d088706b58`，session_id 为 `session-c8561e3f-d54a-4880-8113-3212b5f3ac1c`。

原始日志：`artifacts/r2-release/maintenance-20261025T044236Z/api.stdout.log:323`，时间 `2026-10-25T09:01:24.385617+00:00`。`logs/query_log/queries.jsonl` 保留该请求结果。原始证据未修改。

实际调用链：`AttachmentFullTextPrimaryRuntime.run` → `model_evidence_scope` → `ChatModelSources.observe_bundle` → `_evidence` → `ModelCallSources` 校验。错误为 `attachment_bindings: Tuple should have at most 32 items after validation, not 61`，最终转为 `ATTACHMENT_PRIMARY_ANALYSIS_FAILED`。

每个附件片段都追加相同附件绑定，61 个片段成为 61 项重复绑定。原有 `_merge` 虽然会去重，但调用它之前已经构造了有数量上限的 DTO，因而先失败。这是来源交接问题，不是本次文件没有文字。日志证明在这次 Analysis 模型调用入口之前失败，不据此推断整个请求没有更早的模型调用。

## 最小修复

- `apps/api/app/application/chat_model_sources.py`：提取原 `_merge` 中按完整 DTO 内容去重的逻辑，在 `_evidence` 构造有界 `ModelCallSources` 之前复用。来源、文档血缘、附件绑定和来源授权采用同一去重规则。
- 逐片段的附件标识、源内容摘要和 manifest 摘要匹配仍先执行。不同版本不会被按文件名或附件 ID 粗略合并。
- 不删除 Evidence 内容，不截断列表，不提高 32 个独立附件来源或 1000 个输入来源的限制。不同业务来源继续保留。
- 调用方检查覆盖 observer、`for_model` 和完成记录保存；Office 的专用来源分支保留原行为，并进行兼容验证。无前端、API/SSE 字段、配置、数据库和网络许可修改。

工作区基线 HEAD：`c9bc4377146f417715803001cfd493688850e9cf`，存在其他任务未提交改动。生产文件内已有的 Office 工作表绑定校验，以及测试中已有的历史预检样例均未覆盖。本次补丁仅涉及去重函数、证据 DTO 构造及其回归。

## 回归证据

测试文件：`apps/api/app/tests/test_chat_model_sources.py`。

- `test_attachment_evidence_resolves_exact_manifest_and_never_uses_chunk_hash[1/32/33/61]`：使用真实证据装配和 observer → 模型来源选择 → 完成来源记录交接，全部片段保留，仅有一个附件绑定及“当前问题 + 附件”两个来源。
- `test_repeated_attachment_evidence_still_checks_the_last_chunk_manifest`：61 个片段中最后一个 manifest 不匹配仍拒绝，不因前面已有相同附件而跳过校验。
- `test_distinct_attachment_binding_limit_is_not_relaxed`：33 个不同绑定仍被 DTO 上限拒绝。

修复前稳定复现：1/32 片段通过，33/61 片段失败（2 通过、2 失败），错误与原请求一致。JUnit：`logs/attachment-source-20261025-red.xml`。

修复后主回归 98 项通过，0 失败、0 跳过，JUnit：`logs/attachment-source-20261025-green.xml`。按测试 node ID 计数：`test_chat_model_sources.py` 65 项、`test_network_source_service.py` 12 项、`test_model_request_runtime.py` 14 项、`test_attachment_full_text_primary_runtime.py` 7 项。包含修复前失败的 33/61 片段场景。

Office 共享来源兼容：`test_office_model_sources.py` 14 项通过，JUnit：`logs/attachment-source-20261025-office.xml`。

现有附件离线门禁：`tests/evaluation/test_attachment_targeted_retrieval_v1.py` 3 项通过，JUnit：`logs/attachment-source-20261025-evaluation.xml`；未修改既有评测材料或预期。

两份修改的 Python 文件 Ruff 检查通过，`git diff --check` 通过。隔离测试使用合成数据、测试数据库和模拟模型传输；不是员工浏览器真实任务或真实模型验收。未运行无关全仓测试或前端测试。

测试提示现有 Starlette/httpx 弃用警告，未影响结果。本次不处理该无关依赖升级。主测试执行目录为 `apps/api`，使用本地虚拟环境 `python -B -m pytest`；各次运行通过独立 `--basetemp` 指向仓库 `.t/attachment-source-20261025-*`。初次受限环境出现临时目录权限和 TestClient 卡住，后续在获准的本机隔离测试中完成；仅终止了可确认属于本次卡住测试的进程，未操作共享 API。

修复后生产文件 SHA-256：`BDAB430B4FC53B107494033430516364D6E0DAEC21AF7E645D0A8EE306896C90`（包含本轮前已有的 Office 改动，用于识别测试时磁盘版本）。

## 生效边界、回退和交接

首次代码修复阶段未重启共享服务，故当时未确认加载。后续负责人已批准实际重启，结果见本文前部 17:54–17:56 记录。不发布、不提交推送，不修改或重新外发用户原始工作表。旧失败消息不会自动变成成功结果，需要重新发起附件分析。

真实文件分析的内容正确性、模型可用性和最终交付效果尚未复验；本次只证明原来的重复绑定阻断已被修复，且相关权限检查保留。

回退仅撤销本次 `_unique_sources` 提取及 `_evidence` 构造处的去重改动，不整文件还原，避免覆盖已有 Office 修改。回退后原重复计数问题会重新出现。

负责人理解交接：关键判断是“内容片段数量不等于独立附件来源数量”和“桌面重连不等于后端重新加载”；理解尚未向负责人核验，不作为技术完成门槛。后端已加载，下一步用同一附件重试核对真实运行结果。

## 后续：同一缺陷的诊断记录与展示补齐（2026-10-25）

用户要求具体失败原因在请求诊断中可见。本次重开的是明确复现的“附件异常原因丢失、下游失败显示成拒绝”缺陷；不重开观测模块整体建设，不新增功能开关、请求/SSE 字段或后台业务能力。

### 已交付改动

1. `attachment_semantic_failures.py` 提供既有全文、定向分析和 `chat_service` 共用的原因提取。来源校验超限、结构校验失败、超时和嵌套类型化失败被保留到既有 QueryLog；未知异常明确保留内部错误码，不导出异常正文。遍历有界且防止异常链循环。
2. `operation_span_projection.py` / `operation_snapshot_service.py` 依据显式终止阶段补充 failed/rejected/clarification_required，并保留执行已调用事实。缺失时不虚构时长或成功；`operation_review_service.py` 同步避免把运行失败解释成权限拒绝。
3. `requestDiagnostics.ts` / `TracesPage.vue` 顶部展示具体原因、终止阶段、授权、执行及检索事实与原因码；`OperationStageRail.vue` 默认定位异常阶段。记录未采集细节时明确说明。附件终止路径的占位零命中不再误报成检索为空。

### 本轮验证与证据边界

- 修复前：`logs/diagnostic-reasons-red.xml`，7 项中 6 项失败、1 项通过。确认原因提取为空、快照误标 refused、终止阶段未投影。
- 修复中：`logs/diagnostic-reasons-backend.xml` 保留一次兼容回归失败；正常 proceed 旧请求的路由状态曾被错误降级。已修正实现，没有更改该既有测试预期。
- 最终后端：`logs/diagnostic-reasons-final-backend.xml`，80 个 node ID 通过。覆盖全文/定向附件、记录/快照读取、现有收口、管理员/匿名/普通角色、诊断导出、质量复核。
- 核心交接测试 `test_attachment_exception_survives_terminal_log_and_diagnostic_read`：真实合成附件 Execution/Evidence 路径，在 Analysis 来源 observer 注入与原故障同类的 ValidationError，然后走真实终止事件、JSONL 持久化、OperationSnapshotService 和管理员 GET。验证具体原因保留且私有正文未进入诊断。模型侧未执行，不是用户工作表的真实分析验收。
- 前端：`logs/diagnostic-reasons-final-frontend.xml`，27 项通过；Vue TypeScript 检查通过。覆盖实际页面 setup/渲染、异常阶段默认选择、历史缺失、许可拒绝、占位命中数。
- 浏览器：`scripts/verify_request_diagnostics.mjs` 渲染真实 TracesPage，使用合成 API 数据并拦截所有共享 API/外网。`logs/diagnostic-reasons-browser/result.json`、`failure-summary.png`、`mobile.png` 保留 4 组展示/交互检查：原因直接可见、阶段切换、不同请求不串原因、拒绝区分、手机无横向溢出和浏览器无运行错误。不是共享环境验收。
- 现有附件离线门禁：`logs/diagnostic-reasons-evaluation.xml`，3 项通过；既有冻结材料未修改。变更 Python 文件 Ruff 通过。
- 原 request 的只读 QueryLog 重投影：`logs/diagnostic-reasons-historical.json`，结果为 analysis failed、execution limited、delivery not_applicable。此证据只使用 QueryLog，不拼接其他请求/运行 Span；原日志未修改。

### 生效及限制

代码修复、隔离交接、共享 API 加载及实际页面只读复验完成。负责人已批准受控重启和历史请求只读复验；执行前发现另一条已批准维护操作已在 17:54–17:56 完成重启（见本文前部及 `artifacts/r2-release/attachment-reload-20261025-01/completed.json`），故本次没有重复重启。

- 18:00:26（UTC+08）核对实际监听实例 PID48864、创建时间 17:54:31，以及本轮 7 个后端生产文件与加载清单逐项一致；健康与就绪均 200。使用既有验证账号正常登录后，直接 API 和前端代理读取原 request 均 200，匿名读取为 401。证据：`logs/diagnostic-reasons-shared.json`。
- 同一历史 request `67f0bb9b-d677-4b35-a18a-64d088706b58` 的共享快照实际为：整体 failed，查询路由 succeeded（已有 Span），执行 limited（已调用但整层结果未记录），证据 not_recorded，分析 failed，交付 not_applicable。与仅 QueryLog 投影的路由 limited 不同，是因为共享读取包含这条请求已有的路由 Span，不是新执行或补造。
- 18:01:56 实际共享前端 `/admin/traces` 复验通过：顶部显示“分析 · 处理失败”“授权通过”、执行/检索已调用、历史原因码与细节未采集说明；五层视图默认选中分析，附件命中计数不再误报为空。证据：`logs/diagnostic-reasons-browser/shared-result.json`、`shared-history.png`。浏览器无运行错误；页面仅允许本地 GET/HEAD，未发送聊天、文件或模型请求。
- 本次复验没有业务数据修改、迁移、配置变更或提交推送；正常登录/退出及管理读取会产生既有会话和安全审计记录，不宣称数据库物理零写入。未重新发送用户工作表。

历史记录只保留概括性原因时，升级后能修正阶段和失败分类，但不会自动出现当时没有结构化采集的 61/32 数量或具体校验原因。新请求会记录本次新增的安全原因码；文件内容正确性不由诊断测试证明。

本次复用现有报告。负责人已明确“页面必须能定位原因”的验收要求；是否已能独立解释记录与投影的差别未核验，不作为交付门槛。共享历史读取及页面已实测，具体异常原因从捕获到持久化再到管理员读取由上述隔离交接测试证明；真实附件重新分析及最终内容正确性未在本轮复验。后续若出现新失败，可用请求编号核对页面原因码与同一请求的服务日志，不把历史缺失细节视作已补采。

## 后续：18:13 新请求的无数据超时（2026-10-25）

本次只修复附件证据处理导致 SSE 长时间无数据的具体回归，不恢复真实业务验收，不变更模型用途、来源许可或权限。不把此前 61/32 来源缺陷与这次失败合并成一次成功验证。

### 原始证据与原因

- 请求 `e42aa398-861e-449c-b2e5-fd8c6f54d977`，附件 `att_50359a9af1014d599d18a5b43255fdf2`。现有 manifest 有 1,232 个片段；仅读取其数量和元数据，没有重新发送文件。`logs/query_log/spans.jsonl` 显示执行工具 10:14:28 UTC 完成，流于 10:16:08 中断；10:16:13 模型调用前的安全检查拒绝来源。QueryLog 为 `STREAM_INTERRUPTED`，137,141 ms。真实调用没有拿到模型分析结果。
- 合成 1,232 片段复现的调用栈定位到 `normalizers._candidate → batch_hash/envelope_hash` 和 `EvidenceAdmissionGate._records → processing.result_hash`：每个片段重复哈希整批内容，形成平方增长。同步 Evidence 处理占用事件循环，使既有 10 秒进度心跳无法及时送达；并非启动器失效。
- 另一请求 `52356cf4-71ee-4c9f-8617-e8ec3295e036` 正常交付了拒绝说明，原因 `ATTACHMENT_SOURCE_EGRESS_DENIED`。只读核查：当前 admin 的 admin/super_admin/model_access_admin 角色未授予 `network.egress_grant.manage`，目标附件没有 egress_grants。对话的用途准入包含 attachment_analysis，但它不能替代文件来源许可。此为合法安全阻断，不自动授予权限或创建许可。

### 最小修复与范围

- `domain/evidence/normalizers.py`：七类既有 normalizer 共用单次调用的 candidate factory；完整 batch/envelope 哈希每次转换只计算一次，不跨请求缓存，逐片段身份、来源、范围校验保留。
- `domain/evidence/ingestion.py`：完整重验后的 processing 哈希只计算一次，再绑定每项决定与审计；不缓存 DTO、不改准入政策。
- `application/execution_evidence_orchestrator.py`：初始/有界 Delta 的同步 Evidence 处理和充分性判定通过既有 asyncio 线程机制执行，保留上下文和串行交接，让事件循环继续发心跳。取消后不得开始后续 Analysis；正在进行的纯证据计算可能完成，但不因此触发模型或交付。
- `application/attachment_semantic_failures.py`：已有许可拒绝提示明确“已解析不等于获准云端分析”，指明需有外发许可管理权限的管理员按文件/接收服务/附件分析用途配置。没有新增字段、依赖、开关或权限。
- 共享调用方包括全文/定向附件、受控记录查询、公共网页及既有 Evidence 准入；不修改 Office 接口。回退仅撤销本小节补丁并重载 API，禁止整文件覆盖已有其他任务改动。

### 验证与限制

证据目录：`logs/attachment-liveness-20261025/`。

- `red.xml`：三个新增 node ID 均按预期失败，32 片段重复计算整批哈希 32 次；Evidence 处理/判定期间收不到心跳。
- `green.xml` 保留一次编辑中 NameError 失败，已修正；`green-2.xml` 为随后 36 项定向通过。
- `final-backend.xml`：111 个 node ID 通过，包括正常结果/引用、逐项授权准入、完整/定向附件、SSE 协商和终态顺序、心跳及取消。以此最终批次为准，不跨批累加。
- `evaluation.xml`：原有冻结 Evidence 与定向附件 9 项通过，未修改冻结期望。
- 前端 `chat.test.ts`、`chat.execution-progress.test.ts`、`sseParser.progress.test.ts` 共 30 项通过，既有 90 秒空闲超时未放宽。
- `probe.py` 使用纯合成附件、真实 Execution/Evidence 和既有进度迭代器，Analysis 使用停止桩，无模型/外网/共享数据库调用。`baseline.json`：Evidence 70.75 秒、总计 84.625 秒、最大进度空档 71.782 秒；`after.json`：Evidence 1.797 秒、总计 15.703 秒、最大空档 3.75 秒。性能数字只代表本机本次合成复现，不等于真实云端分析耗时或内容正确性。

当前代码修复与隔离回归完成。共享 API 已在 18:40:18（Asia/Shanghai）按此前授权受控重载，旧 PID 35952 优雅退出，新 PID 16828，启动器进程 38812；源码快照 `411b5f16bba4f79f5b494cc3a8e66cd71322adc69538636e010a6d253815cf8b`，四个补丁源码与快照一致，使用空字节码目录。`/healthz` 与 `/readyz` 均 200；日志确认应用启动完成。证据位于 `artifacts/r2-release/attachment-reload-20261025-03/` 的 prepared/stopped/launch/readiness 记录。未重复安装依赖或全量扫描运行包，复用先前同一 runtime/resources 的完整校验证据。

这证明补丁已加载及服务可用，不证明真实附件已完成云端分析。真实附件云端许可仍是独立前置条件，未擅自更改角色、数据库许可或发送业务附件。负责人理解未核验；待理解点是“解析、资料外发许可、模型分析”三个不同阶段，下一步按同一个 request_id 核对，而非只看重启或 HTTP 200。
