# 销售在线接续与过程展示验证

> 恢复说明（2026-11-02）：正文从本次会话的原始文件写入记录恢复，仅新增此说明，并移入正式报告目录。临时环境、源码副本、数据库、截图、Excel 和原始测试证据未恢复，正文中的原实验附件链接已失效。这是当时的验收记录，不代表重新执行测试或共享系统当前状态。

**结论：目标 A 在本轮单实例隔离候选、原任务期限及已批准销售范围内通过；目标 B 的12维差距调查完成。值得继续局部采用 create_agent，但没有取得净减少运行时维护或端到端提速的证据。没有切流或发布。**

| 用户关心的问题 | 本轮回答 |
|---|---|
| 同一请求找到原任务并回放？ | 可以。进行中/已完成均返回相同 run，输入变化409；恢复后的聊天回放只输出当前尝试，旧失败保留在完整过程日志 |
| 断线重新观察且不重新执行？ | 可以。断开 POST/SSE 后后台继续，GET events 按 cursor 续订；浏览器刷新后恢复同一运行，受控查询和导出计数不增加 |
| 主动取消与迟到结果？ | 脚本延迟模型实测取消后查询0，迟到结果不覆盖新会话。未证明远端供应商计算或计费停止 |
| 真实过程与刷新一致？ | 查询、导出、文件登记来自执行点；稳定阶段ID与序号，重复/迟到事件不新建卡片，历史依据同一持久状态；终态计时停止，无虚构百分比 |
| 杀进程后接续原任务及文件？ | 可以。真实写出、确认前暂停、实际杀隔离API、重启后 POST 原run/resume；原 checkpoint/操作不变，查询1、写出1、单有效文件、hash及12个合成值一致 |
| DSH 差距哪些必补？ | 正式采用前需要把已验证生命周期、合同、预算/trace和产物归属接入现有正式接口；多工具自主依赖、模型错误调整、长上下文尚未验证；子Agent/通用代码沙箱/浏览器当前不需要。详见矩阵 |
| create_agent 值得继续吗，减负了吗？ | 值得限于模型—工具循环继续验证。用户恢复能力已改善，但旧历史判断、内层五层查询链仍在，另加了接续桥；不能宣称已减负 |

## 边界、基线与加载版本

- 全部本轮文件在 `logs/sales-continuation-20261102/`；复用上轮 `logs/create-agent-validation-20261102/venv`、`ws` 源码副本/本地数据库/配置，不重建环境、不升级依赖。Python3.12.8，langchain1.0.0、langgraph1.0.4、core1.0.0、checkpoint-sqlite3.0.0；完整锁仍以上轮 requirements.lock 为准。
- 共享 API5100、前端5173、共享数据库及 DSH 未修改、未重启；未进行 Git 提交、分支切换或发布。实际验收是5118/5188隔离实例，不把磁盘源码当共享进程加载证据。启动加载路径由本目录 serve.py 明确指定，最终相关源码摘要见 candidate-manifest.json。
- 既有普通员工和 GLM-5.1，源 sales_lf_2024_2025、规则 sales_order_count、2024/2025月度计数。授权到2026-11-02 18:28:32中国时间；本轮测试均在有效期内，**没有续期**。管理员仅用于跨所有者拒绝测试，没有执行业务查询。
- 启动 serve.py 才加载本轮适配；`--synthetic` 明确替换模型和数据结果用于故障测试，身份、会话、HTTP、checkpoint、文件写出仍真实。本轮未新增生产 FF，也未改共享 `.env`/YAML；它不是一个已发布的独立生产能力。
- 回退：停止本轮5118/5188，后续使用原共享入口；本轮修改没有进入共享进程。再次复现实验需先核对授权有效性，在原隔离工作区启动 serve.py 及 frontend.mjs，不能自动续期或提高预算。

## 修改依据与最小接线

上轮源码和真实记录确认三个缺口：重复请求在会话层直接409、响应生命周期绑定执行导致断线中止、图恢复未连接在线任务。现有 Query Routing→Execution→Evidence→Analysis→Delivery 以及数据控制不能删除。修改只在实验入口包装原 chat，保留其依赖、网络绑定、服务端会话及受控模型传输。

| 位置 | 行为及相关调用方 |
|---|---|
| run_store.py | actor+session+client_correlation_id 稳定 run，绑定请求摘要；运行状态、有序事件、预算持久化。不同输入冲突，同会话其他活跃请求拒绝。task-local schema sales-run.v1，不改应用 DB schema |
| online.py | POST chat 在原会话 begin 之前识别同请求；独立 asyncio task 消费原响应；观察连接只读事件。GET run/list/events、POST cancel/resume 全部通过当前身份、会话归属及当前规则检查 |
| candidate.py / agent_model.py | 原 run = checkpoint thread = operation ID；模型 tool_call_id 只是关联字段。resume 使用 ainvoke(None)，复用保存查询，已有文件回读一致后确认；记录内部 query_trace_id、模型/查询/写出耗时 |
| SalesRunPanel.vue / frontend.mjs | 通过隔离 Vite 插件接现有 DialogueView、ExecutionTaskProgress 和 SSE 事件。单步稳定键、当前尝试/完整timeline、原始请求标签、停止/继续按钮；前端不推断业务数字，下载只放行本实验同源64hex路径 |
| browser/http/crash 检查 | 浏览器、实际 HTTP、实际进程终止分别取证；不是仅调用函数假装在线成功 |

`POST /api/chat` 保留原 ChatRequest 与事件 DTO，返回 `X-Sales-Run-ID`。`GET /api/experiment-runs/{run}/events?after=N` 返回持久化 `id: sequence`，完整运行日志可含不同尝试的 error/done；专用过程观察者按序消费。重复聊天 POST 仅回放当前尝试，防止原聊天解析器遇到旧 Done 提前终止。既有失败事实不被删除。

恢复重新检查会话版本、登录有效性、规则定义及授权；原会话已推进则拒绝陈旧恢复。deadline 为原租约与300秒取小，不随重连/恢复延长；候选图总模型调用最多3次、递归8，原模型 timeout/token 限制不变。此3次是候选图计数，旧历史判断另计，见性能部分。

## 真实用户主流程

原会话 `92b88a5ea7f449508b6cd5acbea5d4b1`：现有浏览器输入“查询2025年每个月的销售订单数，完整展示并生成Excel”，再在**同一会话**输入“改成2024年，其余不变”。服务端返回正确两年、月粒度、单位单、各12个月并保留Excel要求。关闭并重开后两条助手历史、两张过程卡片与两份下载均可用。

| 年份 | 原请求ID | 稳定 run/operation/checkpoint |
|---|---|---|
| 2025 | e3b4784a-f429-2609-dd52-4d3354121565 | e3b4784af4292609dd524d3354121565348924ad9e09b10fde7db5b94f199b78 |
| 2024 | e1c9db83-ee79-f520-489e-ce5db8d2f172 | e1c9db83ee79f520489ece5db8d2f172d160bbcff2fd8794025df918718faf8a |

没有只信 data_as_of：本轮12:04:32–12:04:39中国时间，在同一只读事务执行两年24次独立月度标量核算，沿用获准订单/表头去重及状态口径，仅取计数，不取明细。SQL SHA-256与数值在 [independent-truth.json](independent-truth.json)。服务返回、保存结果和浏览器实际下载的24值均匹配；之后最后一次重开下载字节hash仍一致。目录历史覆盖仍有限，没有把一次核对说成全量入库完整承诺。

证据：[verified-evidence.json](verified-evidence.json)、[原2025 wire](real-sales/wire.json)、[2024及两条历史](real-sales-followup/results.json)、[最终重开](real-final-history/results.json)、[最终截图](real-final-history/history.png)。最终可用文件：[2024 Excel](real-final-history/history-sales-orders-2024.xlsx)、[2025 Excel](real-final-history/history-sales-orders-2025.xlsx)。

## 专项验收

| 场景 | 结果与证据类型 | 证据 |
|---|---|---|
| 进行中两次相同POST/完成后重放 | 相同run、200、受控查询1、写出1；原输入变更409；服务端去重 | http-checks.json；合成模型/行，真实HTTP与授权 |
| 同会话不同请求单写 | 活跃原run存在则拒绝；原会话版本仍检查 | test_store.py、unit.xml；组件验证 |
| SSE断线/续订 | 中断观察不取消；按cursor仅发后续序号，重新观察不查询 | http-checks.json；真实HTTP |
| 刷新、重复/迟到事件、切换会话 | 页面重开原run，注入重复和旧progress后仍3个阶段，跨会话不串卡片，终态计时不变 | browser-checks.json；合成业务、真实浏览器 |
| 主动停止与晚返回 | 停止按钮/POSTcancel生效，脚本模型晚返回后查询0，取消任务resume409；新任务不被旧结果覆盖 | browser-checks.json、http-checks.json；不是远端模型取消证明 |
| 查询保存后导出失败 | partial，查询1/写0；API和页面“继续原任务”恢复原checkpoint，完成后查询1/写1/attempt2 | http-checks.json、browser-checks.json、ui-recovery.png |
| 写出后确认前真实杀进程 | 见下方完整故障链；没有手改DB造状态 | crash-before/after/process.json、crash-downloaded.xlsx |
| 恢复后再次POST原请求 | 仅当前尝试结果和一个Done，不先播旧error/done；完整历史仍保留失败 | http_checks.py断言、test_online.py |
| 当前身份拒绝 | 匿名401；已注销旧cookie的 read/events/resume/download/replay 全401；另一已认证所有者 read/events/resume/download 全404 | identity-checks.json；真实身份接口，管理员无文件所有权 |
| 普通闲聊/只解释不查询 | 各1次真实模型，query0/export0，回答正常，无文件 | real-chat-verified.json、real-explanation-verified.json及对应state |
| 原预算和终态 | 跨attempt总3次候选模型限制、过期拒绝、取消后checkpoint阻止动作 | test_online.py；组件故障验证 |

本轮最终3个单元测试通过；HTTP与浏览器按上表实际场景记录，**不累加历史测试数量**。原规则撤销后恢复/下载的专门实库变更实验未做；当前规则检查源码复用既有 require_query，真实负例覆盖匿名、注销和跨所有者。没有把全部权限变化组合都称为已验收。

进程中断必须项完整执行：合成run `c0f458ba8f1cc3cba766aa808064a6fd59c5312729fd410d24b7376e84283761`，文件真实写出6474字节，查询已保存、file确认仍空；11:59:17中国时间核对命令行后终止**本轮PID11928**。重启隔离API，GET原run显示interrupted，授权POST `/resume` 接原 checkpoint（next=tools），复用查询及已写文件。最终query_count=1、export_count=1、attempt=2、有效产物1，SHA-256 `f8ae52d803578ee5600380253bd93c565e38305c378801840c0caae460df9ea8` 不变，下载回读12个合成计数一致。计数代表候选受控查询入口/实际首次文件写出，不冒充数据库内部SQL条数。

## 耗时定位，不宣称提速

计时均为本机 perf_counter；嵌套阶段不能相加当总耗时。页面从填输入开始；fetch从实际请求开始；后台从独立run开始；candidate仅模型/工具循环；query为完整受控查询入口。日志关联见 verified-evidence.json（只保留阶段及耗时，不导出SQL或凭据）。

| 本轮真实样本 | 页面/HTTP客户端总秒 | 浏览器fetch秒 | 后台run秒 | 原chat前置秒 | 历史选择秒 | candidate秒 | 模型次数/输入与输出token |
|---|---:|---:|---:|---:|---:|---:|---|
| 2025 + Excel | 24.222 | 23.824 | 23.375 | 3.500 | <0.001 | 19.419 | 2；674 / 65 |
| 原会话改2024 | 39.155 | 37.496 | 35.660 | 7.820 | 4.808 | 21.764 | **3总计：旧历史1+候选2**；1031 / 83 |
| 只解释 | 17.079（HTTP） | 不适用 | 约16.73 | 3.521 | <0.001 | 12.704 | 1；299 / 210 |
| 一句闲聊 | 6.757（HTTP） | 不适用 | 约6.41 | 3.501 | <0.001 | 2.437 | 1；294 / 36 |

2025/2024 首个业务回答距fetch开始约22.976/36.569秒；headers约4.014/10.442秒；查询过程卡片早于最终回答出现。2024请求进入到submit还有1.440秒，2025为0.264秒；其余浏览器、鉴权、提交、输出保存/传输差额没有擅自归为模型或框架。

**解释上轮差额：** 2024页面25.909秒，候选16.114秒，而原SSE Done量到20.796秒；因此差额分为流内约4.682秒和流外/浏览器约5.113秒。源码 `chat_history_stream` 在candidate前调用select_history，本轮真实测得其4.808秒、其中一次模型HTTP3.142秒，支持它是主要流内来源，但不能把本轮数值倒填成上轮精确归因。上轮只解释HTTP10.813秒、Done6.969秒、candidate6.962秒：约3.844秒在Done计时外，仅约0.007秒在流内差额；上轮普通改写HTTP7.341/Done3.470也类似。本轮普通请求前置约3.5秒，支持优先定位原chat前置。未取得更细上轮前置span，不假称已拆到每个函数。

**复合工具不是裸Oracle：** 本轮2025工具9.089秒，query入口8.900、xlsx0.064；2024工具10.234秒，query10.043、xlsx0.058。内部 query span分别8.844/10.000秒；Execution层0.672/0.672（内含 execution.tool 0.484/0.530）、Evidence0.313/0.327、Analysis1.483/1.561、Delivery2.155/2.358秒。其余query内时间约4.221/5.082秒，包含未细分构造/检查/记录等边界成本，不能当Oracle时间。execution.tool也包含执行器工作，未新增驱动级SQL精确计时。上轮约8.3秒工具缺这些细粒度标记，以上本轮拆分解释结构，不冒称上轮精确分项。

必须保留：当前授权、规则定义及数据版本绑定、只读数据访问、Evidence/Analysis验证、文件值与hash核对、会话单写、预算和审计。值得进一步定位：旧历史依赖模型判断，以及内层Delivery完成后候选又确定性输出表格的适配成本；没有证据允许直接删除整条受控分析链。本轮没有可比成功旧路径基线，不做缓存回放对比或无意义配对测速。

## 失败记录与限制

- 最初入口包装没有被 FastAPI 已包含路由加载，合成请求暴露问题；改为标准APIRoute覆盖原签名/依赖后真实HTTP通过。原失败日志保留。
- 初次2025浏览器执行记录到了完整SSE但未取得下载收尾；没有重跑业务查询，后续重开原历史完成下载。第一次2024测试的 `.last()` 选中了旧2025链接，因此 `real-sales-followup/2024.xlsx` **不是2024验收文件**；正确的year命名历史文件已独立核对，最终脚本按run href定位。错误样本保留，不计通过。
- 初次两条非查询探针经PowerShell stdin编码变成问号；real-no-query.json/real-chat.json无效，未用来证明解释能力。改为UTF-8文件脚本后明确目的复测通过，后缀 verified 才是有效证据。
- 单元asyncio最初在Windows沙箱socketpair处阻塞；诊断到本机事件循环初始化后，在允许本机socket环境运行3项通过，未提高运行预算。一次UI夹具直接创建服务端会话却未加入前端store，修正为既有createNetworkSession后通过。
- 单进程显式在线恢复；不支持多worker分布式接管，不承诺任意崩溃点exactly-once或自动扫描恢复。会话已推进、当前权限变化、原deadline过期均不能靠新任务伪装接续。
- 同一请求的重新观察仍依赖当前身份/授权。远端模型不可合作取消、其他崩溃窗口、长对话、多个独立工具及模型自主纠错未验收。
- 产物仅本实验保存；没有把它接入正式清理/预览/配额生命周期。新接口、猴子补丁、实验启动与本地SQLite桥不可直接当生产发布。

## 后续最多三项

1. **优先决定是否将本条已验证接续能力纳入正式入口。** 若采用，复用现有会话/产物服务接入合同与功能开关，明确单实例部署和提交窗口；共享切流仍需批准与适用门禁。
2. **对已发现的旧历史判断做一次限定简化验证。** 保持年份修改与目标保留、当前授权，量同一计时边界；成功后才谈减少调用，不删除五层链。
3. **出现真实跨能力办公需求时，再验证两个既有工具的依赖衔接与可恢复错误分类。** 当前不建设子Agent、浏览器或通用执行平台，不把DSH可选插件列为开发清单。
