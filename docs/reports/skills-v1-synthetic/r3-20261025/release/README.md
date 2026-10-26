# 首次共享维护：现有停止机制与独立演练

**当前执行状态（2026-10-25 13:02本地复核）：负责人已回复“批准 A，必要时允许 B 回退”；A已完成，B未触发。** 旧PID12068经一次正常CTRL_BREAK退出且清理确认，新共享5100/PID18740从原位加载847f/aa2f/7d93，冻结运行时、新空缓存、原数据根、完整源码及配置前后核对通过。健康/就绪、授权直连与前端代理/历史读取、未登录拒绝通过；5173/PID10820不变。没有迁移、模型切换、技能发布或真实业务恢复。详见[本次实际执行记录](maintenance-20261025T044236Z/README.md)。下文是保留的准备、演练和申请原记录，“尚未授权/执行”只描述申请前时点；不得再当当前部署状态。

本次共享未额外运行SSE：现有生产入口只有聊天SSE，没有只读状态订阅；创建新聊天不在最小维护冒烟内。独立传输演练保持其原范围，实际HTTP历史读取不冒充SSE或员工业务流程。旧控制台缺日志的停止证据原样保留，后由同PID启动器重定向日志补证，期间未发第二次信号。

## 维护前准备记录（历史，保留原结论）

**最终准备结论（2026-10-25 11:42本地）：范围A已具备提交具体维护申请的准备条件，尚未获准执行。** 最终目标为v3/source847f、manifestaa2f、profile7d93；5255实际加载/历史/正常退出通过，03:42:07Z最后完整包与当前工作区全投影核对一致。范围B的自有副本完整文件恢复演练也已通过，但实际源码恢复、真实脏工作区保全和Vite连带影响须单独明确批准。旧a96/v2是superseded；a479采用干净重建包，不直接使用有额外pyc的旧final目录。

本轮只准备与演练，**未阻断共享请求、未停止共享进程、未取消共享任务、未写共享数据库、未发布技能**。本代理不修改旧完整包 `artifacts/r2-release/final-20261025`；source `a479edac8936b1af863fb64c99276c5f770440bff0a8899d99ccefbb59ee9f0e` 的全部2759声明文件实hash仍一致，但旧source中出现一个未声明Python字节码，当前整目录sealed-set验证拒绝，不能继续称原目录无变化。旧22次HTTP、历史读取、恢复、正常退出及当时完整性证据按原范围保留，不为补数字退出码重复旧演练。

## 已查明的部署事实

- 初始只读时共享为5100/PID24460、venv stub15752、PowerShell38428。**最新03:17:37Z只读已变为5100/PID12068，启动03:05:07.270877Z，venv stub24568、PowerShell39168**；该外部变更不是本维护线操作，旧取样保留。命令仍 `python -m app.main --no-reload`，并非重新加载器。5173/Vite PID10820仍直接代理5100，也存在直接API入口；没有证据证明已部署Nginx或统一网关。
- Windows只读 `AttachConsole/GetConsoleProcessList` 已确认原、新控制台归属；检查进程单独记录、未发信号。初始证据 `shared-process-readonly.json`、`shared-launcher-readonly.json`、`shared-console-readonly.json`；最新为 `latest-processes-readonly.json`、`latest-shared-launcher-readonly.json`、`latest-shared-console-readonly.json`。这些PID只用于该时间点溯源，执行维护前必须重新绑定PID/创建时间/命令/控制台集合。
- 当前磁盘安装Uvicorn为0.49.0，支持SIGINT/SIGTERM/Windows SIGBREAK。没有把磁盘版本冒充共享进程的完整已加载源码证明。
- 当前只读库revision为 `20261022_0059`；Office记录0、聊天活动关联0、报告run0、旧报告job两条failed、定时报表revision0、知识库ChangeJob52条succeeded。详见 `shared-readonly-lifecycle.json`。这只是数据库取样，**不能证明没有SSE、普通在途请求或线程**，维护前仍需重核revision和实际状态。

## 最小机制：首次维护不需要预装新的drain管理接口

已安装Uvicorn的正常停止本身先关闭监听socket、关闭空闲keepalive并让活动连接不再复用，然后等待ASGI请求任务、最后body和finalizer完成，之后才进入应用lifespan shutdown。一次SIGBREAK可以作为本次**停止阶段的统一准入关闭**，同时覆盖Vite代理与直接API，不必先让旧进程安装新drain接口。它不是可随时恢复接纳的在线暂停，也不保留停监听后的health/poll/cancel入口。

只新增独立传输演练脚本 `scripts/release/office_first_stop_probe.py` 和守卫测试；不接生产app.main、不新增公共API、RBAC/数据合同、功能开关或观测平台。该脚本只允许自有合成证据目录、5441/5442等5401..5499端口，且发信号前核对独占新建控制台进程集合；**不能直接拿它对共享5100执行停止**。

真实独立结果分别保存在 `first-stop-v1/`、`first-stop-shell/`：

| 观察项 | 实际结果与边界 |
| --- | --- |
| 启动 | 独立隐藏console/5441；另以与当前启动器对应的PowerShell `-NoExit -NoProfile`、venv Python、独立隐藏console/5442复验 |
| 准入关闭 | 一次CTRL_BREAK后新TCP连接拒绝；已接纳普通慢HTTP继续完成；不存在只阻断前端而放过直连的假暂停 |
| 有限SSE | response headers出现时仍在执行；停止后仍收到 `data: done`，最后body与finalizer先于lifespan关闭，未将头部发送计成完成 |
| 长期订阅 | 它确实阻止正常退出；客户端主动关闭订阅后finalizer完成，随后退出；没有发送第二次强制信号 |
| 独立后台任务 | HTTP已经结束，但detached任务仍存在；原型记录此差异并在自己的lifespan等待。**原型等待不等于生产Office shutdown等待语义** |
| 退出 | 正常application shutdown complete、server finished、端口释放；两次实际数字退出码均3，是Uvicorn结束后恢复SIGBREAK的结果，不补写为0 |
| 统计 | 两个独立传输案例，各4个HTTP工作请求；共8个HTTP请求、0模型、0业务Agent任务、0浏览器流程、0共享操作。后续端口探测是TCP检查，不加作HTTP |

PowerShell演练在API退出后额外记录 `$LASTEXITCODE` 并退出该自有测试shell；生产的 `-NoExit` shell可保留，API端口/实际进程退出另查，不能只等待父shell退出或把父shell存活当成API仍运行。

## 生产后台生命周期与不可跳过的差异

1. `ManagedSkillRunService.shutdown` 会将活任务置为cancelling、发既有OWNER_CANCELLED信号并等清理，最多30秒；清理未确认仍为cleanup_required，不能算排空。`main.py` 捕获该异常后记录，**单看application shutdown complete不证明Office容器已清理**。
2. Office受理HTTP/SSE终结与Agent后台任务终结是不同事件。保持现有run状态、cleanup确认、精确 `enterprise-rag.office.run=<run_id>` Docker label/容器身份核对，不能以HTTP结束或容器总数为0替代全部业务范围。容器观测还需按共享库的run身份与该实例派生namespace区分；本轮只读取样曾有其他独立试验的C36容器，未操作它，不能为了共享排空去停止别的实例容器。
3. `ReportScheduleWorker` 可在HTTP停止期间继续 `advance_due`，直到lifespan后段stop；`asyncio.to_thread`工作不因取消等待协程而自动停掉。维护前必须用既有具备 `report_schedule_manage` 权限的 `POST /api/report-schedules/{id}/pause`（expected_revision）暂停已识别活动计划，并确认已领取任务终态；不得直接改库。
4. 本次只读共享没有任何schedule revision，所以当前无需暂停任何计划；若维护时新出现计划或后台任务，必须重新列范围、取得相应维护许可，并按现有授权接口操作。知识库变更/附件解析/导出等也各按既有任务状态和预算等待，不强行拼成聊天快照。
5. 长期订阅如观测/日志流需要客户退出或客户端关闭；它的连接存活不意味着业务任务仍在计算，但它会阻塞默认无限等待的Uvicorn退出。没有得到终态或无法识别的连接，不能自动计作零。

## 首次维护的具体步骤（原申请内容；实际执行见页首）

1. 申请明确目标源码/profile、源码回退和功能降级身份、API5100操作与时间窗；模型切换、数据库迁移、技能发布和真实业务恢复不包含其中。核对完整manifest/运行数据绑定/revision，开发源码继续变化则停止加载。
2. 通知并停止已知客户端新增工作，关闭长期订阅；此时health/read-state/授权cancel入口**仍保留**。读取定时报表、办公/报告/知识库/解析/导出任务与状态，按许可暂停schedule；等待现任务自然终态。需要取消时先经现有带主体授权的cancel接口，确认cleanup结束；本轮不执行任何这些共享操作。
3. 对即将发生的竞争窗口作明确选择：维护许可须包含正常lifespan的既有Office取消/清理副作用；否则只能在确认所有已知任务已结束且许可方接受现有在途观测局限时执行。当前没有通用“保留所有读/取消HTTP而原子暂停全部写”的已部署能力，不宣称有。若要求这种更强语义，应另行审阅最小准入接口/合同，不通过本次脚本暗加。
4. 重查原API PID/创建时间/启动命令/独占控制台。按维护许可在该**已识别API控制台**发送一次CTRL_BREAK；不要调用 `start-dev.ps1 -RestartApi`（其Force Stop），不要端口强断、强杀、修改权限或直接改任务状态。控制台内出现未知进程、reload/多worker或启动身份变化即停止。
5. 一次信号同时关闭所有5100新请求，包括health/poll/cancel；**此后不能再依赖HTTP取消**。从独立只读进程观察原服务器日志、SQLite任务状态及精确Docker run label。原先接纳的有限HTTP/SSE在原预算内结束；长期订阅须已关闭。等待最后finalizer、lifespan、Office清理、报告/其他任务终态、server finished、原PID和5100端口退出，分别记录。
6. 任一任务持续cleanup_required、仍有run容器、出现未说明的新任务、未知活连接、超过已知预算而无收敛证据：**停止切换，不发第二次Ctrl+C、不强杀、不用修改状态伪造排空**，维持维护状态并报告具体对象。Uvicorn原停止路径不可恢复接纳，超时故障需负责人决定后续处理，不自动扩大取消/强停许可。
7. 排空和停止证明完成后，仅按批准目标启动。正常startup的中断恢复/审计/过期清理/本地资源warmup/后台schedule处理可能产生状态写入；没有DDL不等于零写入。不得从独立验收库复制账号/grant/任务到共享库。
8. 通过启动命令/实际模块来源/完整目标摘要及定向业务检查证明加载。历史office_skill_run字段已观察到存在，只验证它不能证明阅读/会议/PPT最后修复加载。失败则按事先批准的源码回退或功能降级执行，完成同样排空/身份/兼容检查；不得临时宣称能恢复未知原共享源码。

首次方案已有可独立验证的现有机制，不要求旧进程预装维护接口。共享实际信号、任务取消/计划暂停、加载、回退仍需具体维护授权；最终新目标身份与受控范围见下表。

## 完整目标范围与其他开发线

新完整目标不只含Office文件，须按实际完整源码投影审阅。Office本轮包含阅读语义响应解析/绑定、会议分类提示与既有交付说明、多页PPT生成提示、PDF正式候选验收脚本及本次独立维护原型；它们的真实成功和失败分别在各子目录报告，不能以打包成功替代业务验收。

其他窗口已完成并保留的内容包括：

- `resolver`、`intent_taxonomy`、`semantic_task_context` 的文件名身份/年份版本消歧，与 `test_document_identity_version` 对应；固定知识库问题最终仍候选校验拒绝，不能称真实知识问答成功。
- `operation_span_projection` 的routing/authorization终止层映射，管理员trial关联/旧请求GET/独立版本及证据分离按[已结项记录状态](../../../2026-10-25-recording-status.md)和 `logs/recording-followup-20261024/final-manifest.json` 保留。本轮不重新打开该任务或把其成果归为Office修复。
- 其他窗口办公入口UX：`managedSkills.ts` 不再把managed_skills_disabled的404伪装成空目录；Composer区分加载、空目录、停用、无权限/未就绪并给已有管理员入口；相关View与调用方按最终差异列出。主协调提供的独立75项前端测试通过（其中含Panel6交集），不与Office旧批次或本维护测试相加。

首个 `target-20261025-r3` 因复制期间上述API客户端/Composer测试文件变化而被封存守卫拒绝，**没有作为目标启动**，原目录与 `target-rejected-drift.json` 保留。协调后已观察对应4文件稳定窗口，新目标另用r3-v2身份；不覆盖旧candidate、不用旧摘要证明新代码。

## 最终目标和源码回退身份

| 身份 | 冻结目录与摘要 |
| --- | --- |
| 最终新目标 | `artifacts/r2-release/target-20261025-r3-v3`，2766个声明源码文件，source `847f27ce3a6bbe6b533b0604f41633d643037f3f7ccdf6c1f4912afeb6e442ca`；manifest包身份 `aa2f2c2c80d9bf0f81d95f554a0969374ff71e86401e93aff70c799804dccb0f` |
| 最终目标profile | `7d93d61f43e2ad56b30ef0c85986203036faad7ead034bc2a9bc52d384383583`，默认精确4a镜像；137项原开关白名单及既有受控配置，不自动登记/发布技能 |
| 最终同源码功能降级profile | `7b13adda8fbfc6ce8adfc83066c07679aa837f3161ee97abc4ab31f97db80ecb`，精确3868、copy/meeting关闭；不是公共代码回滚 |
| 已替代v2 | `target-20261025-r3-v2` / source a96f2e22…48df9；原包与5253启动证据保留，只作历史，不使用该摘要证明v3 |
| 干净源码回退候选 | `artifacts/r2-release/rollback-source-20261025-r3`，2759声明文件source仍a479；新manifest包身份 `6e0fc485ecdced1646bafe1ff650cf5a9770f402daf354ddda46c9c4c8a51ec5`，重建来源明确，非旧共享源码复原 |
| 冻结runtime/resources | `4325f6202023ab0afc7475ad90d91571abc17693ea6cc1fc2e83051c183d0a8a` / `aefe001c9321fa67fc1d35733c28a84756984eb94fe2cb65a9f4f2cb9664f807`，复用现有完整冻结组件，不新增依赖/模型 |

新目标和干净源码回退分别在5253、5251从包内实际启动，正式合成员工登录并读取旧run历史、三个历史DTO均含office_skill_run，正常shutdown exit0且端口释放。两者合计12个实际HTTP，16次未建立连接的readiness探测另列，0外部模型/0新业务Agent/0浏览器流程；原有本地reranker启动加载/预热不算外部模型请求。`target-startup.json`、`rollback-source-startup-reverified.json`及各实际stdout/stderr绑定目录、source、profile和实际app.main路径；不是各真实业务场景在包内重新验收，也不是全模块内存attestation。

源码回退首次运行的所有启动/历史/退出检查已通过，但最后额外查询无alembic_version的合成库导致原汇总failed；原 `rollback-source-startup.json` 原样保留。随后零HTTP/零模型核对同库、同日志和原结果，明确该fixture未做Alembic迁移，写入reverified结果；没有为改汇总重启实例。

启动后两新包的完整source/runtime/resources及全部file-set再次verify通过，**03:18:39Z取样时**工作区完整投影与a96一致，见 `final-integrity.json`。随后主协调发现外部窗口再次修改DialogueComposer.vue，该当时匹配证明不能当作永久状态；a96冻结包及已通过启动证据不修改，正式原位加载仍须新的稳定/匹配核对。相对a479新增6、修改31、无删除、无DDL变化；`final-source-delta.json`保存所有实际文件、双端hash与其他开发线范围。两个新目录最终封存后不继续编辑，报告和progress/矩阵更新不属于其运行源码投影。

协调该外部单组件变化和新增UI检查helper后，仅另建一次最终v3。v2→v3为 `DialogueComposer.vue` 一改、`scripts/verify_skill_menu_ui.mjs` 一新增，完整API/runtime/resources字节相同；helper由其他窗口提供，本线未执行、不当作Office业务证据。41项受影响Composer测试与旧75有交集。最终差异见 `final-source-delta-v3.json`：相对a479新增7、修改31、无删除、无DDL。

v3已在独立5255从实际包内启动，通过正式合成员工登录、相同run历史与三个历史DTO，正常exit0和端口释放，run数量不增；6实际HTTP、88次未建立连接的冷启动readiness探测另列，0外部模型/0Agent/0浏览器流程。该次启动使用新空pycache prefix配-B，退出后prefix仍空；`target-v3-startup.json`及实际stdout/stderr绑定847f/aa2f/7d93。v3冷启动包含完整封存校验与源码冷导入，bootstrap前有较长等待；未因此增加任何模型或任务预算。

## 正式共享启动方式：冻结内容原位加载

首次维护采用现有原位加载方式，**不新增存储配置，也不把实验rehearsal helper接成生产入口**。冻结包是完整内容基准；执行前当前工作区全部受管理source文件、集合及配置必须与最终847f目标一致，并暂停其他开发写入。只有现场全投影匹配才可零覆盖启动；任一freeze后变化就停止，不reset/clean或自动覆盖别的窗口。旧a96匹配取样不能沿用为当前前置条件。

不能直接把共享进程从 `artifact/source/apps/api` 启动后就宣称继承原存储：当前FileStore和附件存储默认根由实际`__file__`推导，目录搬迁会改变数据根，并且边界有意拒绝junction。包内独立启动显式绑定的是合成数据，**不等于物理artifact/source接共享已验证**。参数化存储根属于后续具体配置增量，本轮未实施。

下面是维护批准后才执行的正式入口命令，当前没有执行；它运行已核对等于冻结投影的原位源码，保留原数据位置和现有配置读取方式：

```powershell
Set-Location -LiteralPath 'E:/TraeWorkStation/enterprise-rag-v2/apps/api'
$env:V2_CONFIG_FILE = 'E:/TraeWorkStation/enterprise-rag-v2/apps/api/config/application.local.yaml'
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:API_HOST = '127.0.0.1'
$env:API_PORT = '5100'
$env:OFFICE_AGENT_IMAGE = 'sha256:4a174128ca57b186f0e5d08a22c4d4776fdcfaeb0370e1a162262fdc985fde38'
$maintCachePrefix = 'E:/TraeWorkStation/enterprise-rag-v2/artifacts/r2-release/pc-<approved-window-id>'
if (Test-Path -LiteralPath $maintCachePrefix) { throw 'Must use a new cache prefix' }
New-Item -ItemType Directory -Path $maintCachePrefix | Out-Null
& 'E:/TraeWorkStation/enterprise-rag-v2/artifacts/r2-release/runtime-v1/venv/Scripts/python.exe' -B -X "pycache_prefix=$maintCachePrefix" -m app.main --no-reload
```

原位Settings/应用配置继续从受控 `.env` 与上面的local YAML读取。维护前重新核对它们的冻结白名单/非秘密投影、实际共享DB与文件数据根、本地资源、当前模型发布及用途绑定；密钥只引用受控原件，不复制进包或报告。具体进程环境必须与target profile一致，不能带入测试的DATABASE_URL、合成目录或遗留PYTHONPATH。4a是维护申请中明确列出的**默认运行资源**，不改旧技能或任务的精确pin，不自动产生技能发布/升级。

`-B`与`PYTHONDONTWRITEBYTECODE`只禁止写pyc，**不禁止读取现存pyc**。上面增加一个独立、预检为空的新 `-X pycache_prefix`，让源码导入不会采用原相邻cache；配合-B保持该prefix不写入。只操作本窗口新建的cache目录，不删除他人缓存。最小独立反例/正例见 `inplace-source-restore.json`：合成源码同尺寸同mtime变化时，-B单独仍读旧缓存，-B加新空prefix正确读新源码；未接业务或模型。

加载证明组合为：启动前后完整source/profile/runtime校验、正式入口cwd/命令/新PID与创建时刻、新空cache prefix及-B的实际值、原数据位置核对，以及受影响的正式读取/状态SSE检查。历史office_skill_run存在已是已知事实，不能单独证明本轮全部修复加载；独立真实场景的源码hash须与manifest中对应模块相同，未在共享触发的业务路径继续标未验，不用健康检查替代。

同源码功能降级仍在原位正式入口，仅将本次明确列出的进程环境换成精确3868、`FF_V2_OFFICE_WORKBOOK_COPY_V1=false`、`FF_V2_OFFICE_STRUCTURED_MEETING_V1=false`并核对降级profile；它不撤销Python源码。

源码回退到a479是另一项**会写源码的维护操作**：先保全完整脏工作区和补丁（包括其他窗口改动），核对没有冻结后写入；必须获得恢复声明源码与保留新文件差异的具体授权后才能进行。不得拿`reset/clean`、整目录回滚或静默覆盖代替。独立自有源码副本已演练这类动作，详见下一节；这不等于真实原位恢复已获授权、已经执行或可零写入执行，未批准时只保留候选和功能降级办法。

## 原位源码恢复的独立文件演练

`inplace_restore_probe.py`只在新自有源码副本操作，未改真实工作区、共享数据或任何冻结包。旧 `artifacts/r2-release/inplace-source-restore-r3` 的a96/2765文件、31覆盖/6新增演练保留；为最终v3另建 `inplace-source-restore-r3-v3`，按847f的2766声明文件复制→完整保全这份副本→逐文件将**7新增**移入本演练保全区→用a479覆盖31个不同文件→全集合/hash核对得到a479→用保全副本恢复31文件并移回7新增→再次得到847f。没有递归删除或移动真实项目目录。

`inplace-source-restore-v3.json`明确给出保全847f、恢复a479、再恢复847f的精确hash；旧 `inplace-source-restore.json`不覆写。两次都加入本演练自己的未声明dirty文件，完整保全该模拟副本后拒绝继续恢复，未删除该文件；模拟备份后声明文件的新写入同样被拒绝、未覆盖。它证明具体文件恢复动作和停止守卫，不宣称复制过真实完整脏工作区。实际执行前仍须另行保全真实全部未提交/未跟踪工作及补丁、冻结开发写入并按具体权限操作；发现未保全或新写入就停止。

相同a479声明源码的干净重建包已在5251启动通过，因此这次纯文件动作不重跑启动、模型或既有业务。缓存反例/正例也在另一自有新目录执行；两项新增演练均0HTTP、0模型、0共享操作，不与两传输案例、12次独立启动HTTP或测试批次混算。

当前首次维护**机制、完整包、可启动源码回退候选与独立文件恢复演练均已准备**；03:42:07Z最后 `final-integrity-v3.json` 显示完整包sealed set通过、当前原位完整投影精确847f且无增删改差异，因此A现在可提交具体维护申请。该结论不是执行许可，也不免除实际维护前重新冻结开发写入/匹配/revision/任务检查；之后漂移则停止，不使用旧证明或再封v4。范围B有独立动作演练，真实源码恢复及其Vite连带影响仍需单独批准，并非自动附带授权或完整公共故障均可无风险回滚。

## 可直接审阅的维护申请草案（原申请，后续已获A及必要时B批准）

申请范围A：在批准后的一个**建议15分钟维护窗口**，只对当前重新核对身份的共享API5100执行原客户端停止新增工作/关闭长期订阅、必要已授权schedule暂停与任务取消、一次正常CTRL_BREAK、有限HTTP/SSE和后台清理确认、原位冻结内容加载847f/target profile7d93、配置与加载证明、现有授权读取和最小受影响冒烟；5173不停止、不替换。正常lifespan的Office取消/30秒清理以及startup中断恢复/审计/过期清理/本地资源warmup等状态写入明确包含在审阅中，不以“无DDL”表示零写入。具体任务取消/计划暂停如不获许可，则只等待其自然完成并在不能收敛时停止维护，不自动扩大授权。

窗口安排为：前3分钟重核配置/数据/任务与长订阅；正常停止和现有任务收敛使用其原预算，Office预算不超过原16次/240秒，清理沿既有30秒；剩余时间用于目标启动、完整性和最小读取/SSE检查。15分钟是建议维护窗口而非增加模型/任务预算；超窗或未知耗时不自动强停、加额度或切流。

申请范围B（单独明确选择）：若需要撤销847f相对a479的公共代码改动，允许在保全工作区并核对无新改动后，按干净a479源码回退候选恢复原位声明源码、保留/隔离新版本7个额外文件，并再次核对完整集合/配置后使用正式入口和新空cache prefix启动。该操作会撤销本轮及其他窗口在a479之后的源码修复、重新带回已列明缺陷。完整a479投影还包含其他窗口前端文件，**虽然不重启5173，Vite也会读取并热更新恢复后的文件**，因此B不只是API变更，UI连带影响必须单独同意；A原位零覆盖不含此副作用。未单独批准时不执行源码恢复，不能承诺任意公共代码故障都已有获准回滚路径。

停止条件：目标/回退包或配置漂移、PID/console出现未知进程、revision/head变化或需要迁移、仍有未知在途SSE/任务、cleanup未确认或残留run容器、任务超原预算、启动/加载/权限读取失败。保持维护状态并停止后续切换，不第二次强制信号、不强杀、不改任务状态；只有已有明确授权覆盖的功能降级/源码回退才执行。

上述申请**不包含数据库迁移、模型切换/新用途、技能登记或生产发布、复制验收账号/grant/任务进入共享、真实业务恢复**。本轮仅将目标、机制、故障覆盖及限制准备为可审阅材料，不代表已获此具体维护授权。

## 回退身份与覆盖边界

| 方式 | 能撤销 | 不能撤销/已知限制 |
| --- | --- | --- |
| 同源码切3868、关闭copy/meeting | 禁用两R2新请求、回退默认资源；保留旧任务精确pin/历史/下载 | 不能撤销公共Python代码、阅读/路由/交付/布局校验修改；不能恢复文件/DB副作用或恢复已取消任务，不是完整源码回滚 |
| 源码回退至干净重建包rollback-source-20261025-r3，包身份6e0fc485…ec5、source a479edac… | 撤销a479之后的新源码修改，回到已逐一核验的2759声明文件/固定runtime/resources/profile；重建包新5251独立启动已通过，旧22HTTP等按原范围保留 | 不是旧共享已加载版本；旧final目录有未声明pyc，不能直接当sealed回退目录。旧阅读拒绝/会议分类/多页PPT缺陷会恢复；前端文件恢复也影响Vite |

旧a479快照的数据库head0059与当前只读0059一致，本轮不新增DDL；正式执行前重核实际revision和新合同/存储兼容性。新目标若引入无法由旧源码理解的持久化格式，不能直接使用该源码回退，必须在冻结/维护审阅中单独证明或拒绝。

另以SQLite URI `mode=ro`对照11个受影响身份/会话/技能/报告表的列名、类型、可空性、主键与外键：这些定义一致；users.language/timezone及report_schedule_revisions.is_current在共享迁移库有server default、在旧create_all合成fixture没有，列顺序也可能不同。`schema-compatibility-readonly.json`分别记录，没有抹平差异或冒充全部索引/触发器/约束等价。合成库没有alembic_version，因此独立启动证明的是实际合成payload/schema兼容；共享0059与源码head及无DDL差分是另一项只读判定，**未对共享执行迁移或恢复演练**。

只读完整性复核的唯一extra为 `source/apps/api/app/application/__pycache__/attachment_semantic_entailment_verifier.cpython-312.pyc`，没有缺失或声明文件内容变化，见 `baseline-integrity-failure.json`。没有删除旧目录副产物。经主协调确认，按旧manifest逐一核对并复制全部声明文件、原patch及配置投影到新 `rollback-source-20261025-r3` 候选，排除未声明字节码；新manifest记录重建来源，生成新的包身份，源码sha仍可为a479。启动明确使用 `-B`/`PYTHONDONTWRITEBYTECODE`，启动前后完整集合核对；不将新候选冒充原共享版本或原目录完整不变。

`draft-source-delta.json` 是冻结前工作区差异，不是最终发布摘要。完整目标也包含其他已授权记录/路由/前端修复；回退到a479可能撤销这些后续源码变更，维护审阅必须看到实际最终差异，不把整包差异全部归Office，也不重新打开已结项记录任务。

本轮守卫批次10通过、0失败、0跳过：4个新独立原型共享目标/证据覆盖拒绝案例，另6个旧完整包守卫有交集，不相加估算完成度。初次混合批次在沙箱临时目录配置阶段权限错误，第二次额外未改生命周期批次未完成后停止、不计通过；改为独立短临时目录的10项守卫通过。实际业务生命周期沿用已有有效证据，不用传输原型替代Office容器清理证明。详见 `test-summary.json`、`tests-guards.xml`。

负责人独立判断能力尚未确认，仅为交接说明。关键区分是“停止新连接”“有限SSE已完成”“后台任务/容器已清理”和“目标已加载”；任何一项都不能替代其他项。
