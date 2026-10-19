# 销售闭环首批技术验收与实施记录

日期：2026-10-19，Asia/Shanghai。执行依据：[计划](../plans/2026-10-19-sales-agent-execution-and-acceptance.md)。

结论：已执行0/9A及1/2/3/4A的离线准备，修复两处可复现缺陷，并完成8765入口与独立销售报告查看页。负责人指定真实测试账号为admin，随后明确本批只做技术验收；未执行真实admin/T03/RD验收、原始Oracle查询或模型调用。不能据此推进业务阶段门禁。

## 工作区与运行证据

- 基线HEAD：`4892149acea93d0a1b6cfef74cd51cf2b76e9a7e`，分支`feature/chat-screenshot`。开始时无已跟踪差异，未跟踪执行计划和`.aoci/`保留；AOCI暂停。
- 主代理核对运行实例及整合，三个子代理分别核对数据、路由、权限/Evidence。没有提交、切源、改授权、激活索引、修改运行配置或启动后台业务任务。
- 19个相关文件的开工摘要见[工作区基线](../../logs/sales-agent-20261019/workspace-baseline.json)。摘要代表采样时的工作区，不证明运行中Python已加载同一字节。

| 项目 | 实际证据 | 不能推断的部分 |
| --- | --- | --- |
| Electron | PID16992，2026-10-19 08:34启动，对应`logs/desktop-runtime/20261019T003403Z-16992` | 非签名生产安装/更新验收 |
| API | 5100监听PID29500，父PID35232，`app.main --no-reload`；healthz/readyz均200 | 不从readyz推出外部源/模型健康 |
| 前端 | 5173监听PID30856，仓库Vite；启动于10/17，由今天桌面复用 | 未操作真实桌面登录会话 |
| 在线查询目录 | 既有部署凭据读取`GET /api/admin/query-catalog`，200且0项 | 不证明某次自动选源选了数据库或文件 |
| 在线数据源元数据 | 2项显示configured | 不证明数据库连通、只读账号或实际数据质量 |
| 发布目录 | 在线发布列表3项，active元数据为`rel-20260721-073257` | 不等于Container固定release，也不等于各KB活跃release |
| 服务版本 | health返回`0.0.0`，源码`app/__init__.py`也是该固定值；包版本为0.5.1 | 该健康版本不能作为完整构建溯源 |
| 实际加载profile/档案hash/工具列表/worker状态 | 现有健康接口不提供这些值，本批未新增诊断端点 | 均保持未知，不能拿新进程结果替代 |

安全原始产物：[运行进程](../../logs/sales-agent-20261019/live-processes.json)、[在线元数据](../../logs/sales-agent-20261019/live-metadata.json)。未输出命令行明文、凭据、连接串或客户行。

## 首个阻塞与调用链

**当前能证实的首个运行前提阻塞是在线Query Catalog为空。** 新进程按桌面dotenv顺序读取的配置另显示`source_profile=validation_snapshot`、lookup/analytics目录均0，派生范围项未注册；其档案版本为`data-profile.sha256:3bad2e745340d7f6abb6829abfab17e2cd1b0263ccda901f9afbab6a3de6bebc`。新进程profile与运行进程profile不是同一证据。

已核对的调用链如下，属于当前源码接线；本批没有一条新的真实业务请求贯穿该链：

1. 桌面`main.mjs → start-dev.ps1 → app.main`；API接收身份、QueryEnvelope、运行快照与网络上下文。
2. `ChatModelSources/ConversationContextTool`提供既有一次主记忆，`RoutePlanService → GoalRoutingService → DeterministicResolver`确定Goal、槽位、pending续接与授权绑定。
3. `CurrentOrchestrationRuntime → MultiGoalExecutionPlanCompiler → PlanExecutor`只调用已注册能力。受管范围通过`business_order_range_lookup → CurrentGoalDatabaseQueryAccess`绑定参数、执行只读SQL，并在SQL前后重验当前权力与版本。
4. `build_goal_business_evidence → analyze_goal_business → project_goal_business`保留参数、来源/版本、字段限制与单一Citation身份，随后由原SSE与Vue消费。

注册前提包括四个直接开关、`or-ep-operational.v1`档案、恰一个`query_type=sales_order`的`sales_db`基目录，以及无未确认行列策略。当前25个相关配置开关为true仍不能创造目录项。`container.py:1023`派生目录，`:1754`所在分支注册工具，当前源状态及权限还需沿后续请求检查。

历史T03日志有73条匹配；仅保存最近4条的安全投影，均为10/15的routing拒绝，Execution/Retrieval未运行。其中包含`STRUCTURED_FILE_BINDING_UNAVAILABLE`和`MULTI_GOAL_CANDIDATE_INVALID`。43个历史span只支持对应旧请求的路由阶段定位，不能证明今天失败原因或判定重排最慢。见[历史投影](../../logs/sales-agent-20261019/historical-t03-traces.json)、[嵌套span](../../logs/sales-agent-20261019/historical-t03-spans.json)。本批真实请求的阶段耗时、Goal数、模型用途/次数及检索数量均未测量，未将嵌套耗时求和。

## 字段、粒度和配置候选

| 请求含义 | 已批准映射/状态 | 限制 |
| --- | --- | --- |
| 产品名称/牌号 | `DISSUSER.OR_ORDERPRODUCT.PRODUCTNAME` | 精确名称选择器，不是ID/编码/SKU |
| 产品ID/编码/SKU | `PRODUCTID/PRODUCTCODE/PRODUCTSKU` | 可投影，不能代替名称选择器 |
| 日期 | `DISSUSER.OR_ORDER.ORDERDATE` | 订单日期；起日包含、止日排他 |
| 头明细关联 | `OR_ORDER.ORDERID=OR_ORDERPRODUCT.ORDERID`；明细键`ORDERPRODUCTID` | 实际唯一性、孤儿、日期质量未核实 |
| 数量/销售单价 | 明细`SALECOUNT/SALEPRICE` | 单位/币种未知 |
| 订单总额 | 头表`TOTALAMOUNT` | 每订单一次，可能含其他产品；不是T03明细金额，不逐行重复求和 |
| 成交方式/采购单价/采购总额/交期 | 物理映射未确认，保留missing_fields | 不以订单类型、成本候选、应付款或订单日期冒充 |
| 更新时间 | 未确认 | 不创造数据截止时间 |

现成[admin目录片段](../../apps/api/config/order_range_admin.catalog.yaml)已有批准的admin-only及金额策略，不需重新设计。内存候选只合入该片段并派生独立完整operational配置，dry-run得到`sales_order_detail`和`sales_product_order_range_v1`两项；其他六种目录角色拒绝，SQL取101行、交付上限100、5000ms及1048576字节预算不变。没有写入或激活候选，也没有删除行列政策使它注册。

候选后续还须核对现有`sales_logistics_analytics_v1`固定LF closure，不能用全局切profile破坏它。独立完整配置经现有`V2_CONFIG_FILE`进程环境选择，保留旧完整配置作为回退；当前数据库配置只能证明enabled/complete/readonly/受支持driver，不能证明连接或真实权限。范围开关关闭应恢复范围不可用，不换RD/KB/数据库凑结果。

## 两处共享根因修复

### 受管原始订单月份续接

正式非冻结回归先在已注册operational夹具中失败：T03/A12/B88分别回复“7月份”“看7月份”，6例全部`time_scope=None`。没有给T03写特例。

修复限定在既有受管范围入口：源注册启用、`order_by_brand → sales_db`、实际范围目录就绪且无显式文件选择时，首问及续接的无年单月采用QueryEnvelope权威时间与时区的当地年。`2031-12-31T16:30Z + Asia/Shanghai`得到`2032-07-01 ≤ ORDERDATE < 2032-08-01`；产品和全部七字段保留，既有模型调用次数不增加。

变更位于`goal_routing_service.py`、`resolver.py`、`time_model.py`及原`test_semantic_task_context.py`，新增19项非冻结回归。显式年份、闰日/跨年、含糊月份、范围关闭/未注册/错源/源停用/文件选择与多Goal隔离均有覆盖；旧分析/文件裸月追年断言保留。对应三处旧说明及范围合同同步标明本次已批准例外。

修前6红与修后6绿见[routing日志](../../logs/sales-agent-20261019/routing/)。现网目录为空，本次补丁不自动开启原始范围；API使用`--no-reload`，后续获准运行验证须重启加载。回退只撤本批四文件差异及对应说明，不重置工作区。

### 消息与输入框阅读列

原浏览器断言在1440px复现右侧相差15.015625px：消息列表按滚动区扣除gutter后的宽度计算，输入框按外层宽度计算。`ChatContainer`已有inline-size容器，现改用该容器的`cqw`与共同留白定位，不增加JS测量、依赖或配置。

原1px断言保留，1440/1680/1920/2560/3840五宽度通过；整个聊天29项通过。共享调用方包括DialogueView及BusinessView；前端全量单测与构建通过。截图为合成资料，见[阅读列](../../logs/sales-agent-20261019/chat-reading-fixed/chat-chat-prose-lists-form-9b209--the-message-reading-column-chromium/chat-reading-column.png)。回退仅撤ChatContainer本次CSS差异。

四个合成bad-case经现有BadCaseStore登记为pending，见[pending队列](../../logs/sales-agent-20261019/pending-badcases.jsonl)。无审核标签、train/golden晋升或冻结样例变更。

## 权限与Evidence验收范围

| 范围 | 已运行的技术证明 | 尚未证明 |
| --- | --- | --- |
| 普通员工/无资源者 | 正式能力、sales_db授权、角色/源/会话绑定；缺项拒绝；普通admin无资源grant也不能取得资源 | 真实销售员工、主管及成本职责分配 |
| 当前撤权 | SQL前后、Evidence、续问、报告列表/预览/导出等当前权限变化拒绝 | 真实账号撤权和运行中后台接收者 |
| 原grant到期 | 当前仍有权时可读不可变历史报告，与当前撤权区分 | 已交付本地数据无法靠服务器撤权收回 |
| 旧记录partial | 缺字段/截断保留获准事实、引用和限制 | 不等于全集完整性证明 |
| 范围质量 | 100条合成明细成功；101、计数不符、坏关联/重复明细整批拒绝 | 原始Oracle SQL及真实键/日期质量 |
| 报告完整性 | 已知不完整依赖blocked且无快照，来源/版本/引用闭合 | 真实Agent/报告/BI同条件对账 |
| Replay/Delta | 不扩原scope，不保存原始行/SQL/凭据；无新增研究循环 | 真正负载、恢复、物理删除与外发许可 |

10/17 Evidence增量ADR仍为PROPOSED，未接4B合同、开关或候选索引。没有专用主管/成本授权夹具，不将admin/analyst/viewer名称当业务权力。

## 技术检查与限制

分组存在重叠，不求和冒充独立用例数量。每个成功组退出码均为0：

| 组 | 结果 | 产物 |
| --- | --- | --- |
| 数据目录/档案/范围4文件 | 53通过、1跳过 | `data-readiness-20261019-02`；跳过为Windows目录symlink不可用 |
| 运行快照/健康/trace/日志5文件 | 65通过 | `baseline-tests.txt/xml` |
| 权限/Evidence/报告边界 | 184通过，无skip/xfail | `evidence-auth/`，85+82+17三组 |
| 路由与相关调用方13文件 | 355通过、1 deselected | `routing/final-targeted.log` |
| 修后三套路由冻结门禁 | 96通过 | `routing/frozen-routing-after-fix.log` |
| Execution/Evidence冻结检查 | 6通过；案例、schema、隔离及安全检查，不是业务运行闭环 | `execution-evidence-frozen.txt` |
| 前端全量（全部改动后） | 1030通过，141文件；包含独立页7项生命周期测试 | `web-tests-final.txt` |
| 前端构建 | vue-tsc及Vite通过 | `web-build-final.txt` |
| 聊天模拟浏览器 | 修前28过1失败；修后29通过 | `chat-browser*.txt`；未放宽原断言 |
| 独立销售页模拟浏览器 | 4通过；登录、权限、空集、版本、精度、脚本隔离及刷新失败 | `sales-bi-playwright-accepted/`及执行输出 |
| 8765实际入口 | 新标签进入企业登录；原hash保留，未发报告请求 | `dateresearch-entry-browser.json` |
| 前端ESLint | 0错误、297既有警告；本批新增页定向检查0警告 | `web-lint-final.txt`；未批量格式化 |
| API Ruff check/format | 通过，1459文件已格式化 | `api-ruff-*.txt` |

沙箱首次有Temp权限和Windows asyncio self-pipe阻塞；改用独有仓库临时目录并在受控提权下运行隔离测试后通过，未删断言。路由一次早期命令的deselect路径未匹配，曾读既有本地LF验证SQLite快照；后续显式排除该1项并完成纯合成组。未连接原始Oracle、复制业务行或调用真实模型。

未跑全量后端/所有冻结套件，不提出合并或发布。未测真实桌面、真实模型及外发、负载/并发指标、备份恢复/物理清理、全量业务对账。已有scope单测不等于真实职责验收。

主要复现命令如下，以上对应成功运行退出码均为0；Windows隔离测试曾使用受控提权和独有临时目录。不要把重复运行的同一套测试相加。

仓库根，路由及其共享调用方：

```powershell
$env:TEMP = 'E:\TraeWorkStation\enterprise-rag-v2\.codex-test-tmp\sales-routing'
$env:TMP = $env:TEMP
$env:PYTHONIOENCODING = 'utf-8'
.\apps\api\.venv\Scripts\python.exe -m pytest apps/api/app/tests/test_query_router_fidelity.py apps/api/app/tests/test_short_slot_followup.py apps/api/app/tests/test_relative_time_v1.py apps/api/app/tests/test_multi_goal_slot_continuation.py apps/api/app/tests/test_multi_goal_slot_isolation.py apps/api/app/tests/test_route_model_failure_policy.py apps/api/app/tests/test_database_routing_delivery_integration.py apps/api/app/tests/test_semantic_task_context.py apps/api/app/tests/test_governed_order_range_lookup.py apps/api/app/tests/test_multi_goal_shared_time.py apps/api/app/tests/test_understanding_resolver.py apps/api/app/tests/test_compact_date_range.py apps/api/app/tests/test_goal_routing_service.py -k 'not test_validation_snapshot_executes_last_month_and_report_freezes_that_plan' -o addopts= -q -ra
.\apps\api\.venv\Scripts\python.exe -m pytest tests/evaluation/test_route_plan_frozen_eval.py tests/evaluation/test_query_understanding_v1.py tests/evaluation/test_multi_goal_routing_v1.py -o addopts= -q
.\apps\api\.venv\Scripts\python.exe -m pytest tests/evaluation/test_execution_evidence_frozen_eval.py -q
```

工作目录`apps/web`，前端与模拟浏览器：

```powershell
npm run test
npm run build
npm run lint
npx --no-install playwright test e2e/chat.spec.ts --project=chromium
npx --no-install playwright test e2e/sales-bi.spec.ts --project=chromium --workers=1
```

仓库根，实际入口检查：`node logs/sales-agent-20261019/verify-dateresearch-entry.cjs`。该脚本只核对未登录跳转，阻断报告请求及其他来源，不取得真实账号会话或业务行。

## 独立销售页的追加决定

负责人要求保留`http://127.0.0.1:8765/#dashboard`的贸易BI，新增企业销售BI页面，且确认8765只提供入口，独立页沿企业系统登录。

8765属于`E:/TraeWorkStation/DateResearch`，现有CSP与企业API的CORS不允许把企业数据直接接进该页面。本次选择普通新标签链接到`http://127.0.0.1:5173/sales-bi`，不改8765服务、原hash、代理、CORS或凭据。

首版限现有正式销售报告的只读数据视图：复用report center及带revision的HTML预览，展示服务器已生成的指标/图表/明细，不在浏览器计算新口径。无报告时显示空状态；“刷新报告列表”仅重新读取，不声称重新查询业务数据。此入口不代表计划第6项实时BI、保存筛选、自动刷新或业务对账已通过。

企业仓库只新增`SalesBiView.vue`、7项生命周期测试、4项模拟浏览器测试及`/sales-bi`路由。登录与`report.read`由原守卫控制，后端继续复核当前权限；预览绑定版本并置于空sandbox iframe中。刷新、身份或授权版本变化、失权及卸载清除旧正文并取消在途请求，迟到响应不能回填。此处没有新增后端能力、DTO、SSE、依赖或运行开关，所有既有运行配置保持原值。页面在现有Vite可访问；后端月份补丁仍需后续重启API加载。

实际修改外部文件`E:/TraeWorkStation/DateResearch/web/index.html`，只加导航链接及对应样式。原页备份见[备份](../../logs/sales-agent-20261019/dateresearch-index.before.html)，原文保留与前后SHA256见[变更记录](../../logs/sales-agent-20261019/dateresearch-entry-change.json)。没有重启8765。真实浏览器点击后原页仍为`#dashboard`，新页为企业`/login?redirect=/sales-bi`，未登录报告请求数为0，见[入口检查](../../logs/sales-agent-20261019/dateresearch-entry-browser.json)。首次检查误把redirect的URL编码当作固定格式而超时，改为校验路径与解码后的参数后通过；产品代码不需修正。

模拟销售页保留长Decimal字符串、所选revision、材料限制并阻断脚本执行；刷新503移除旧报告。[截图](../../logs/sales-agent-20261019/sales-bi-playwright-accepted/sales-bi-selected-report-r-14176-refresh-removes-old-content-chromium/sales-bi.png)仅含合成数据，不是实际业务看板。未验证真实账号下是否已有可读销售报告。

回退只撤本批路由、页面及外站链接/样式，保留报告服务与授权逻辑。外站若已有其他后续改动，只按本批片段撤销；仅当当前hash仍等于变更记录的after值时才可使用整页备份，避免覆盖他人工作。

## 追加：已有数据与免登录开发展示

负责人实际打开`/sales-bi`后反馈无数据，截图为0组、2份完整性失败。此前仅验收入口及合成数据页面，未证明实际报告可见；不能用前端测试通过代替这一步。

只读检查实际`data/app.db`得到：24份legacy `analysis_result`完整性有效，2份`sales_summary/report-snapshot.v3`读取失败，0份V4标准报告。页面原先只请求`family=sales_standard_v1`，因此不会返回现有legacy报告。`integrity_failure_count`来自全部授权报告，并非当前family的专属计数。

24份可读报告来自`LF_CESHI销售物流对账快照`，`source_profile=validation_snapshot`、`production_binding_enabled=false`，来源hash与既有本地快照一致。源日期范围2018-01-02至2020-08-17；4份标记2025期间的报告不能作为2025源数据。以每份报告自己的冻结`data_as_of`筛选完整期间，可得到17份历史候选；首选2020Q1，报告冻结截止为2020-04-02 23:59:59.999999+08:00。只检查和选择已有结果，不新算业务指标，不连接Oracle或模型。

负责人先确认展示已有销售快照，再明确开发验证阶段免登录。8765入口因此改指向`http://127.0.0.1:5173/development-sales/index.html`。这是本机显式导出的静态历史展示，企业API及原`/sales-bi`的登录与授权保持；正式交互未来仍按用户权限调用数据中台API，不将静态页作为已接入中台的证明。生成工具、页面实测及回退结果以下列最终检查为准。

另定位到两份V3的读取兼容性：原始V3、嵌套V2及6份AnswerViewV2的冻结哈希均有效。`report_summary`作为后加的可空字段，在读取旧载荷时被补为null，后续重序列化改变哈希输入。修复只在该字段原本缺省且值为None时保留旧字段形状；当前writer显式写入null的行为不变。原哈希算法、严格DTO、父子引用闭包与权限检查保留，不修改历史DB行或重签哈希。该源码补丁仍需API重启后才影响在线旧报告读取；静态开发展示使用原来已有效的legacy报告，不依赖重启。

开发预览由`scripts/reporting/export_development_sales_preview.py`显式生成，复用生产完整性读取、ReportRenderService和HtmlReportRenderer，不启动Container。只接受已确认validation来源、非生产绑定、完整期间和既有销售指标；同期间同指标集合保留最近版本，最多8份。本机17个完整候选去重后实际发布4份，约3.5MB。首屏直接复制已冻结KPI展示值，不运算；安全HTML仅保留时间维度聚合和原限制，明细行、客户/订单字段、自由正文与技术索引不发布。

输出在既有忽略目录`apps/web/.audit/development-sales/`。Vite的`development-sales-preview`插件仅在`apply:serve`时通过严格文件名允许列表提供HTML；没有新后端能力、登录例外、API开关或全局配置切换。生产构建不会复制该目录。刷新只读取已发布文件，重新导出需显式运行命令，不做后台同步。

实际状态库只读导出前后，`report_id/content_hash`元数据一致；没有据运行中SQLite文件受共享锁影响的整库摘要声称字节完全不变。隔离合成源库的字节不变由测试确认。一轮重复导出曾在替换相同报告文件时遇到Windows共享锁，随后仅对完全相同字节跳过替换，最终重复导出及页面验证通过；原index与有效报告未删除。

| 追加检查 | 实际结果 | 证据 |
| --- | --- | --- |
| 旧AnswerView形状专门回归 | 修前17项中3失败、14通过；修后同组17通过 | `evidence-auth/answer-view-compat-{red-verified,green}.*` |
| 兼容修复相关11文件 | 98通过、1既有nightly 120月容量测试跳过，exit0；包含上述17项 | `evidence-auth/answer-view-compat-regression.*` |
| 实际历史制品只读核对 | 26/26有效，两份V3可投影；原载荷和哈希不变，当前writer基线不变 | `evidence-auth/answer-view-compat-readonly-{verification,projection}.txt` |
| 静态导出合成检查 | 2通过，exit0：来源/期间/完整性筛选、明细及私有字段排除、源库只读、未知输出文件不覆盖 | `test_development_sales_preview_export.py` |
| 真实免登录浏览器 | 4份可切换、指标与来源期间可见、无密码框、0企业API/外联请求，原贸易看板hash保留 | [浏览器结果](../../logs/sales-bi-data-20261019/public-preview-browser.json) |
| 保留正式权限 | 匿名`/api/reports/center`仍401；开发路径不允许未知文件或越界文件名 | 同上浏览器检查 |
| Vite与构建 | 定向ESLint无错误/警告，启动路由3项通过，生产build通过且dist不含开发快照 | `logs/sales-bi-data-20261019/web-build.txt`及执行记录 |

主要复现命令（仓库根；Vitest/build工作目录为`apps/web`）：

```powershell
.\apps\api\.venv\Scripts\python.exe scripts/reporting/export_development_sales_preview.py
.\apps\api\.venv\Scripts\python.exe -m pytest apps/api/app/tests/test_development_sales_preview_export.py -o addopts= -q
node logs/sales-bi-data-20261019/verify-public-preview.cjs
npm run test -- src/router/startupRoute.test.ts
npm run build
```

外站本轮只替换已有企业销售入口的目标与说明，原文备份及前后摘要见[入口变更](../../logs/sales-bi-data-20261019/dateresearch-entry-change.json)。无需重启8765或API；Vite已自动加载开发配置。回退时只恢复本轮链接及撤除开发映射/生成文件，勿整页覆盖后续他人改动；源数据库、报告快照和正式API权限均保留。生成内容已被git忽略，不能随业务代码提交或发布。工作区中另有并行会话的聊天交互及内存修复，不由本批覆盖或归入本批验证结论。

## 理解验收与下一步

本批解决了空目录的真实定位、月份续接缺陷与阅读列偏差，并提供独立销售报告入口和技术证据。负责人已确认admin测试账号、技术验收范围和独立页位置；尚未确认能独立解释实现原因。

待理解点：为何开关true和admin全权限仍不能创造Query Catalog，或把缺失采购字段变成可交付事实？下一次用本批在线count=0与已批准目录候选核对。

下一批先审阅独立operational配置候选、核实源与字段/日期/真实权限，并在已授权测试身份和外发许可成立后跑T03及RD对照；阶段推进由负责人决定。
