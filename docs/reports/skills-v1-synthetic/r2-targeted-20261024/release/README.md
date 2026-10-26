# R2 完整维护包、回退候选与隔离演练

本目录只准备维护目标和隔离演练。本代理未停止、重启或阻断共享5100/5173，未取消共享任务或写共享数据库；没有技能发布、模型切换或恢复真实业务验收。当前**尚未达到提交维护申请的条件**：共享入口缺少已部署、可验证的新请求暂停措施，且没有覆盖全部普通请求/SSE的权威在途计数。少量任务状态取样为0不能代替排空。

最新状态见`shared-final-readonly.json`，外部启动过程另保留`shared-external-restart.json`/`shared-external-process.json`：共享5100由外部换为PID24460，15:34:26.845080Z启动，非本轮Office代理操作。实际health/ready正常，OpenAPI三个历史DTO现均有office_skill_run，故不能沿用旧PID10584“历史修复未加载”的结论。最后PPT准入文件晚于该启动；会议及员工goal_id等修复也没有整体进程源码证明或对应共享业务证据，仍不能声称本轮最后修复已全部在共享验证。旧只读取样保留历史，不改写。

## 包的范围与身份

此前34个Office文件摘要不是完整发布包。本轮新增的`office_maintenance_bundle.py`从当前工作区复制全部运行源码投影：API与Alembic、全部受支持config、前端/桌面源码及锁文件、shared packages、脚本、测试、部署配置、API/ADR/架构文档与skill资源；包括未提交及未跟踪的必要Office和路由文件。原件数据、共享DB、日志、临时工作区、node_modules、密钥和原始local YAML均排除。未提交tracked改动另以binary patch保留，新文件以完整源码保留。

API维护目标自带冻结Python3.12.8、标准库、独立venv、当前安装包的精确版本锁及全文件hash，不依赖当前开发`.venv`继续变化。当前批准的本地reranker、embedding和intent SVM权重另成完整资源包。正式DSH worker仍引用精确Docker资源，镜像不改标签、不自动更新既有pin。前端/桌面只附完整源码和锁，本次维护范围仍是API5100，前端现有5173不自动替换或重启。

最终目标profile已显式采用新目录候选默认资源`sha256:4a174128ca57b186f0e5d08a22c4d4776fdcfaeb0370e1a162262fdc985fde38`；回退profile显式采用3868且copy/meeting关闭，两个默认值写入各自profile身份并按实际值演练。旧任务仍按其`version.resource_hashes["dsh-image-sha256"]`选择原精确pin；启动新默认值不为旧任务自动升级PDF工具、不发布新技能。4a的转换/health证据属于本轮候选验证，尚无4a真实Agent业务发布，未来仍走原目录试跑/人工发布门禁。三个镜像只读存在性记录见`image-inventory.json`。

| 组件 | 已有预演身份 | 当前用途 |
| --- | --- | --- |
| runtime-v1 | `4325f6202023ab0afc7475ad90d91571abc17693ea6cc1fc2e83051c183d0a8a` | 冻结Python/依赖，`artifacts/r2-release/runtime-v1/runtime-manifest.json` |
| resources-v1 | `aefe001c9321fa67fc1d35733c28a84756984eb94fe2cb65a9f4f2cb9664f807` | 既有本地模型资源原样复制，无下载、新训练或模型启用 |
| candidate-v1 | 拒绝启动 | 复制期间发现路由测试修改，manifest记录漂移，不作为稳定目标 |
| candidate-v2 | `000edbac62d183c3c2b2d8dec09922251b8e6fcaf56740d6dc27b5928a05f86d` | 完整初次目标/降级启动及历史兼容预演；依赖当时宿主本地权重，仅保留历史证据 |
| candidate-v3 | `57fcc30c74e527de215935638ae66684cc9b0a9841d455349aca7dc73eab568f` | 使用完整包内权重的启动、恢复、历史、下载及正常退出预演 |

以上表格是保留的预演历史，不会被最终证据覆盖。经root协调全部运行源码稳定后，**最终包已冻结于`artifacts/r2-release/final-20261025`，2759个源码/资源文件，无复制漂移**；计划和本轮报告不在运行源码投影中，后续更新这些记录不修改最终包。

| 最终身份 | SHA-256 |
| --- | --- |
| 完整源码 | `a479edac8936b1af863fb64c99276c5f770440bff0a8899d99ccefbb59ee9f0e` |
| 目标profile：4a、当前批准开关 | `2c064b651d50c366c869ccc75ec905eadfda3b64ad4ae2b44264194ea75c040b` |
| 降级profile：3868、copy/meeting关闭 | `3dd515aadf797d31ade79a4f7f1703696480a6111d2d0b3f1e0fa8904e1f3030` |

`final-bundle.json`保存非秘密摘要；完整manifest、binary patch、配置投影和两个profile在最终包中。源码、文件集合、补丁、配置、依赖和权重在启动前以及两实例退出后均已复核，最终目录未再编辑。candidate-v3只作为预演历史，最新启动及退出证据绑定上述最终身份。

密钥只保留受控引用：现有仓库`.env`和`apps/api/config/application.local.yaml`，不复制到报告或包内。目标保存全部`FF_V2_*`非秘密白名单；启动时拒绝与冻结白名单不一致的引用环境。真实维护还需核对DB/文件存储等运行数据绑定，不能把独立合成库搬到共享。外部资料、KB索引、业务连接与原有发布版本继续由现有控制面管理，本包不复制业务数据或授予访问权。

最终包同时保存复用现有sanitize_for_commit生成的非秘密配置投影及hash，排除整个databases/llm节，避免对低熵凭据做公开摘要；这两节仍通过受控引用和现有发布治理核对。启动对资源路径重绑前的非秘密配置做一致性检查。目标/降级profile身份共同绑定全部源码、runtime、权重、精确Office镜像引用、开关白名单与非秘密配置，不仅是一个HEAD或源码hash。

本机Windows运行时有明确固定路径，venv配置引用同包冻结Python；不是任意主机或任意目录的可移植发行包。移动路径或更换操作系统后必须重新验证。共享部署的数据挂载/外部配置引用也须在维护审阅中确认；本轮没有创建指向共享库的数据挂载后运行恢复。

包准备入口是`apps/api/.venv/Scripts/python.exe scripts/release/office_maintenance_bundle.py build --destination artifacts/r2-release/<fresh-candidate> --runtime artifacts/r2-release/runtime-v1 --resources artifacts/r2-release/resources-v1 --office-image <exact-image-id> --target-office-image <4a-exact-id> --rollback-office-image <3868-exact-id>`，`--office-image`逐一列出三个依赖。已有目标目录不覆盖；稳定后使用`verify --destination <candidate>`复核全部已冻结文件、配置profile、依赖和模型资源。runtime约1.15GB/32549文件、精确安装锁117项；模型资源约2.49GB/22文件，多个候选复用同一已固定组件。

## 回退候选的含义

已检查现有逻辑release snapshot/transition、rollback脚本及Git历史：snapshot脚本记录配置/索引指纹，不保存完整已加载源码；transition仍是骨架；旧rollback脚本修改聊天开关或指回V1，不能证明当前共享进程源码可还原。HEAD `c9bc4377`是10月23日工作区checkpoint，不是共享10584启动的完整已加载版本凭证。当前没有足够来源证据还原共享进程的全部代码及依赖。

因此准备的回退候选是**同一完整、已验证兼容新历史payload的源码/依赖/资源快照**，仅覆盖两项已批准降级：`FF_V2_OFFICE_WORKBOOK_COPY_V1=false`、`FF_V2_OFFICE_STRUCTURED_MEETING_V1=false`。它保留历史DTO、权限下载和integration.v1，B新请求明确拒绝，会议回到原摘录分支。它不是旧共享代码的精确还原，也不能保证回退所有公共代码缺陷；维护审阅必须看到这个差异。最终目标与降级候选有各自配置profile hash，供负责人选择，不能将“可启动降级候选”夸大为“任意代码回滚已具备”。

## 实际隔离演练

所有库均用既有已批准合成B验收库的SQLite一致性快照；owner、任务、版本及文件不变。未运行共享库的startup recovery。仅通过现有`SqliteManagedSkillStore.create_run`各新建一条合成queued恢复记录，没有启动Agent或构造成功状态。

- 初次目标5231/回退5233：health/ready、三个历史DTO包含office_skill_run；正式合成员工登录，原run历史/双产物元数据读取200。正常lifespan将queued恢复记录变为`failed/skill_worker_interrupted`，不会重跑任务。
- 资源版目标5235/回退5237：使用冻结源码和包内reranker/embedding/SVM；两者health/ready、正式历史及两个原格式XLSX授权下载通过，下载hash与原已核验文件相同。共14个HTTP请求、2个独立启动变体、0外部模型调用、0新业务执行任务、0浏览器流程。两个正常startup各有一次既有本地reranker warmup，不归为外部模型请求。
- 资源版通过仅自有演练的stop-file触发uvicorn正常退出，记录application shutdown complete、exit0，任务数不增。stop-file不是共享维护入口，不宣称当前共享已有drain功能。初次旧预演进程在严格核对PID/命令和无活动Office记录后清理，其清理不作为正常排空证明。
- `preflight-startup.json`、`preflight-history.json`、`resourced-startup.json`及各隔离state中的恢复前记录为原始证据。资源版退出后包完整性检查通过。目标与回退均保留同一已完成任务和原文件，不重生成B任务。

**最终两profile演练已完成**，见`final-verification.json`与`final-target/rollback.stdout.txt`、`.stderr.txt`：5241目标实际默认4a/copy=true/meeting=true，5243回退实际3868/两开关false；二者health/ready、三个历史DTO、正式员工登录、同run历史/双XLSX同hash、选区PNG均通过，完整副本PDF/PNG均409。既有run在两者中仍绑定3868，证明新默认没有改写旧版本pin。共22个应用HTTP请求、2个独立启动变体、2条合成中断恢复记录、0新Agent/业务执行、0外部模型调用、0浏览器流程；不与旧预演或旧127等测试数累加。选区PNG同hash且实际视觉只见ID/Amount、001/002、12.00/7，没有未选公式列。

两个最终实例均由自有stop-file触发正常lifespan shutdown，日志有application shutdown complete/server finished，最终进程和5241/5243监听均已退出；detached launcher未保留数字exit code，该字段显式未记录，不能补为0。`final-process-observations.json`同时证明所有自有预演端口已释放，共享仍为24460/10820。初次与资源版预演的exit0只属于对应历史批次。

实际启动进程记录了`app.main.__file__`指向冻结source，以及已核验source/profile身份。它没有逐一导出所有模块内存指纹，因此不称为全模块attestation。另用同冻结runtime独立0模型进程执行`final-offline-module-proof.json`：六模块实际导入路径/hash与最终manifest一致；compact literal引用恢复正例、实际坏PPTX拒绝各通过。该证明是两个纯离线案例，不能替代原API进程逐模块证明、真实语义模型验证或员工流程。

实际启动方式为包内`runtime-v1/venv/Scripts/python.exe -B <candidate>/source/scripts/release/office_bundle_boot.py --bundle <candidate> --state <fresh-synthetic-state> --port 5235 --env-reference <controlled-.env> --config-reference <controlled-local-yaml> --stop-file <state>/stop.request`；降级候选加`--rollback`并换独立端口/库。该入口硬性拒绝共享端口和不带合成标记的库，因而不会被直接拿来启动共享5100。维护部署启动数据/配置绑定尚未授权实施，不能用演练入口解除这些限制。

正常启动可能写入：Office中断任务恢复与对应审计；派生临时文件清理；过期pending/feedback清理；启用的报告调度worker可能领取任务；身份/会话等懒加载也可能持久化。本次真实验证了queued→failed与审计，不把“无需迁移”写成“启动全过程零写入”。

## 共享状态、暂停与排空

`shared-readonly-state.json`是SQLite只读取样：当前revision与源码Alembic head均`20261022_0059`，本轮源码无新DDL；这是时间点事实，正式维护须重新读取和比对，禁止永久硬编码该结果。当前chat_sessions active_correlation_id计数0、Office记录0、report_runs0、旧report_jobs两条failed。它没有覆盖无session请求、所有SSE、所有线程/旧兼容路径；查询日志的pending/final记录及span也只能作为旁证。

可执行的维护前核对顺序已明确：

1. 核对入口拓扑。当前前端Vite直接代理5100，部署nginx配置是模板，不能假定全部流量已经经过受控代理。只改Vite或隐藏按钮不能阻止直连API、其他客户端或报告调度。
2. 维护授权后，须有能拒绝新请求而保留已接纳请求的入口控制，并取得其实际生效证据。当前仓库没有已部署的admission/drain操作。Windows端口阻断可能影响既有连接，不能以此冒充无损暂停；不在本轮自动添加全新业务控制框架。
3. 只读观察chat_sessions活动租约、Office queued/running/verifying/cancelling及cleanup_required、report_runs/report_jobs/导出状态、既有查询pending→final、服务端在途连接。普通SSE以真实终态和服务器finalizer完成为依据，TCP连接可能只是keepalive，不能只数连接；stale租约也不能直接改为空。
4. 对仍在执行的请求沿其原预算等待自然收敛；恢复/cleanup失败不算排空。未经当前维护授权，不取消共享任务。没有覆盖全部路径的可靠观测时停止切换准备结论，记录缺口。
5. 当前`start-dev.ps1 -RestartApi`使用强制停止，不能拿它替代步骤2–4。只有入口暂停与排空已证实时才可按维护许可替换已确认PID；未知进程或重新出现任务立即停止。

当前缺少步骤2和覆盖所有SSE的步骤3，因此**不提交“是否允许重启”维护问题**。完整目标、降级回退候选和绑定最终身份的独立启动/退出已经完成；入口缺口解决前，共享维护申请保持未具备条件。

## 后续维护申请应包含什么

条件具备后仅申请已冻结目标/回退身份对应的API5100维护窗口：入口暂停→自然排空→保留一致性备份/当前进程记录→正常停止→用目标及受控配置启动→检查恢复状态→核对历史OpenAPI三个字段、实际模块来源和启动前后摘要→按许可最小验收→恢复入口。没有DB迁移、模型切换、技能登记/发布或真实业务恢复的附带授权。

现有主入口的具体启动准备为：在原`apps/api`工作目录，用冻结`runtime-v1/venv/Scripts/python.exe -B -m app.main --no-reload`运行；实际执行前，原工作区全部运行源码/文件集合、原本地模型资源必须与最终完整manifest相等，开发写入已暂停，配置引用与profile已核对，任一漂移就拒绝。目标/回退的Office默认镜像及两R2开关使用维护明确批准的进程环境值，保留既有app.main、原文件存储和DB绑定，不把独立实验helper接成生产入口。若改成从独立release/source目录启动，还需明确原存储挂载；该绑定未在本轮实施。上述只为可审阅启动方案，当前没有设置共享进程环境或执行命令。

启动或加载检查失败时保持入口暂停并使用明确的降级候选；配置关闭不应删除原数据/旧镜像/发布pin。若失败涉及公共代码而降级候选同样受影响，停止维护，不声称能回到未知旧源码；该风险必须在维护审阅中保留。共享最小验收不得复制独立账号、grant或成功任务进入共享库。

当前单元验证：维护包源范围/秘密排除、运行时篡改拒绝、输出范围、并行漂移拒绝和Office固定镜像要求6项通过；Ruff F通过。与其他Office或旧127批次不累加。

未操作共享入口、数据库或发布；负责人独立掌握维护判断尚未确认。尚需区分“可启动降级候选”“旧共享源码精确还原”和“全部在途请求已排空”三种证明。
