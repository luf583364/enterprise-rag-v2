# 聊天助手与用户头像交付记录

本轮为前端展示修改，同时交付两类头像，不修改认证、后端 API、数据库或消息持久化合同。

## 实现与接线

- `apps/web/src/components/AssistantAvatar.vue`：28px DHE 原图。default 静态；thinking 轻微呼吸；retrieving 轻微上下移动；done 单次完成动效，600ms 后恢复静态。尊重系统减少动态效果设置。
- `apps/web/src/components/UserAvatar.vue`：默认26px，可传尺寸。背景 `#547CCF`，白色13px/600字重首字，始终静态。只读取传入身份的显示名、用户名，过滤空白、邮箱及非文字首字符；无有效名称时显示“用”。
- `ChatContainer.vue` 从现有认证 Store 传递用户身份，以现有 `submitting` 运行状态绑定当前助手消息；`MessageBubble.vue` 负责头像与消息排列、状态转换。原有引用、复制、主体选择和处理详情事件保留。
- 用户行保持右对齐，两侧头像与内容间距12px。聊天入口与业务历史入口均复用共享消息组件。
- 历史消息包括恢复的 pending 消息均不自行启动动画；完成态只由本地活动请求从 streaming 转为 complete 触发。错误不播放完成动效，切换请求取消旧消息动效。
- 当前 `IdentityUser` 没有照片字段，前端也没有真实用户照片入口；本轮没有新增头像身份字段或独立身份状态。

品牌资源从 `C:/Users/19161/Desktop/PP/dhe-launcher-icon.png` 原样复制到 `apps/web/public/dhe-launcher-icon.png`，不重绘、不裁切、不改色。两文件 SHA256 均为 `2A1A2BAC689ED07A90BC66F62C08257E562F15FF02BF8E0CDA4DE917987D02A1`。

## 验证

- 完整前端 Vitest：132个文件，875项通过，0失败；包括新增11项姓名/默认字符/尺寸测试，以及更新后的助手头像状态测试。
- `npm run build`：类型检查与 Vite 生产构建通过。
- `node scripts/verify_chat_avatars_visual.mjs`：通过。使用真实 Vue 组件和认证 Store，以合成身份和消息验证中英文姓名、用户名回退、管理员/普通用户、邮件保护、四状态、历史静态、恢复 pending、失败、尺寸、颜色、右对齐与12px间距。
- 浏览器覆盖1440px与390px视口、减少动态效果、浅色与模拟深色容器；无页面或消息行横向溢出，无浏览器运行异常，无后端或外部请求。
- 视觉检查器只提示 Inter 字体通用性；本轮按用户指定字体保留。人工查看了截图；表格仍使用现有独立横向滚动。

截图和运行结果在 `logs/avatar-ui-20261015/`：`light-1440.png`、`light-390.png`、`dark-1440.png`、`dark-390.png`、`visual-checks.json`、`vitest.json`、`build.log`。

## 边界、回退与待验收

- 保留工作区已有修改，没有提交或部署。仅回退本轮头像导入、行容器、身份/活动标记传递和完成态逻辑，再移除本轮新增组件、原图副本及对应测试即可；不要整文件恢复 Git HEAD，以免覆盖其他任务修改。实施前的三个被改文件副本位于上述日志目录，便于逐段核对。
- 项目目前提供配色主题，模拟深色只证明头像在深色容器内的组件兼容性，不代表已交付完整深色主题。
- 未使用真实账号、客户资料或桌面端真实会话验收；未执行后端测试，本轮没有后端变更。
- 理解验收未确认。待理解点：历史记录的 pending 状态不能证明请求仍在运行，头像动画还需要绑定当前活动请求。

## 2026-10-15 补充：恢复原思考动效与处理秒数

负责人反馈原来的思考动效消失。核对修改前版本与当前接线：MessageBubble 原来使用现有 ThinkingOrb，头像任务接线后改成了状态文字，原组件仍存在。本次恢复该组件，保留 DHE 品牌头像、当前活动请求边界、用户头像和单行 Footer。

实际修改：`MessageBubble.vue`、`MessageBubble.test.ts`、`stores/chat.delivery-view.test.ts`、`scripts/verify_chat_avatars_visual.mjs`及本记录。ThinkingOrb 本身、后端、认证、API/Event 合同、消息持久化和路由规则未改。

- 等待回答时显示原 20px 动效，复用 working/searching/weaving/solving/composing 状态；后面显示按秒更新的本次处理时间。
- 开始输出后耗时转到消息头，完成或失败后停止。优先使用既有 traceSnapshot.latencyMs，显示两位小数的秒数；缺少服务端记录时保留本页观测时间，并用 title 区分来源。
- 计时起点复用既有 traceSnapshot.startedAt；活动请求结束或组件卸载清理计时器。SSR 不创建周期定时器。
- 没有 trace 的旧历史不根据 createdAt 推算处理用时，不新增数据库字段或历史补写。实时与历史 AnswerView 正文、引用、Footer 的 DOM 继续严格比较；测试单独断言实时记录的耗时与历史缺少耗时这一差异。

最终前端：133个文件、887项测试通过，0失败；类型检查与 Vite 构建通过；lint 0错误、342项风格警告；diff空白检查通过。浏览器使用合成消息验证原动效各阶段、秒数更新、成功及失败冻结、服务端耗时优先、历史静态、处理详情点击、减少动效设置、桌面/窄屏及深浅容器，无异常或后端请求。人工查看了思考计时与失败耗时截图。

制品：`logs/thinking-routing-20261015/`，包括 vitest.json、build.log、lint.json、visual/visual-checks.json、visual/thinking-seconds.png、visual/failed-seconds.png。本次开工副本在 before/；回退仅撤销这些文件相对副本的增量，保留之前头像和 Footer 工作。不提交、部署或重启服务。

## 同次反馈：T03 查询在路由阶段停止的事实核对

已通过本地只读日志及会话记录对应截图 2026-10-15 13:33 的请求 `11197ec4-8f57-4a8b-805e-6feebc38320d`。只输出必要的编号、状态与安全统计，未将客户正文、提示词或模型输出写入排查日志。

| 项目 | 已核实结果 |
| --- | --- |
| 请求总耗时 | 17719ms，即17.719秒 |
| 终止阶段 | routing |
| 原因码 | ROUTE_PLAN_UNAVAILABLE、MULTI_GOAL_CLARIFICATION_UNAVAILABLE |
| 处置与授权状态 | reject、unavailable；不是已确认的 denied |
| 实际执行/检索 | execution_invoked=false、retrieval_invoked=false |
| 理解候选与槽位解析投影的 Goal 计数 | 各1；`slots.resolved.count` 是 Goal 解析记录数，不能当作成功槽位数；原因码带 MULTI_GOAL 不等于本次生成多个目标 |
| 模型调用 | query_rewrite 用途4406ms；query_understanding用途13171ms，均为ok；用途名不能单独证明发生了实际改写 |
| 路由 span | chat.query_routing=13187ms，与语义理解 span 嵌套，不累加为总耗时 |
| 既有 bad-case | e1294a06-bc3a-4a82-877e-f719b24b2b9e，pending，未添加审核标签或改冻结集 |

源码中 RoutePlanService 的两个澄清分支会把内部失败归为 MULTI_GOAL_CLARIFICATION_UNAVAILABLE：文档身份澄清创建失败，或缺项澄清的构建、原目标上下文、校验及保存等步骤抛出 ValueError/RuntimeError。ChatService 收到不可用的计划后安全终止，没有进入 Executor、SQL、检索或重排。

因此目前可确定的是“生成/校验澄清计划失败，未能形成可执行路由”，不是“查不到T03数据”，也不能据此判定“用户无权限”。本地对截图原句调用当前共享 extract_slots，可识别 brand_number=T03；这仅证明当前组件识别行为，不能反推当次改写输出和候选内容。

现有记录没有保留被捕获的底层异常类型、校验位置或具体缺项，会话内也没有成功保存的 pending 状态。仅凭这些记录不能继续确定究竟是哪一个内部步骤失败；不宣称已定位或修复了全部路由根因，不把缺日期、字段权限或模型误分类当成结论。若继续修路由，先对这两个既有分支补充不含正文的异常类别与步骤诊断，并以同一身份/范围复现，再决定合同内补丁；不能绕过校验或静默扩大授权执行。

本轮路由只做历史请求只读核对，未再次向模型发送该问题，未扩大资料出网用途，未执行后端修改或重跑真实业务会话。理解验收未确认；待理解点：authorization_outcome=unavailable 表示未形成可用授权结果，不能等同于明确拒权。

最新 AGENTS.md 已暂停 AOCI；本次按源码、合同、日志和测试推进，没有调用 AOCI 工具。

## 2026-10-15 后续实施：澄清诊断与订单路由边界

负责人授权优化日志并用上述请求核对路由。本次只改 Query Routing 现有服务、合成测试、运行手册和本记录；不改 Executor、来源/字段授权、预算、模型、SSE/DTO、数据库或索引。没有提交、部署或重启；保留其他任务改动。

### 证据与最小修复

1. 当前 `extract_slots` 可识别该请求的牌号，V2 `DeterministicResolver.resolve_goals` 仍按已批准合同要求 `business.order.lookup` 在原片段中有唯一完整 RD 号。`GoalBoundDatabaseQueryAccess` 也核验同一边界；不能只移除 Router 检查，再把牌号误送到 RD 数据源。依据为 `docs/api/multi_goal_routing_v1.md` 的当前 P6b 状态及 `2026-09-24-multi-goal-routing-and-execution.md`。旧 V1 存在牌号字段查询能力，不等于 V2 已完成实例级授权适配。
2. 使用合成候选、真实本地解析/授权/计划/加密 pending 实现，修改前的当前代码对截图原句返回 `clarify`，未复现历史 `MULTI_GOAL_CLARIFICATION_UNAVAILABLE`。历史模型候选和底层异常未知，不能将新发现断言为该次请求的确切根因。
3. 故障注入复现共享缺陷：`PendingRouteStateUnavailable` 继承 `LookupError`，初始缺项澄清只捕获 ValueError/RuntimeError，遗漏该类型。`RoutePlanService` 补齐捕获后返回既有 `MULTI_GOAL_CLARIFICATION_UNAVAILABLE`，不把故障当作用户缺条件。续接、文档路径及调用方已核对：文档分支已捕获该类型，槽位续接由外层 `plan` 的既有 pending handler 处理，未统一改写它们的原因码。
4. `goal_slot_question` 复用原 `clarification_focus` 优先级；只在订单的当前焦点是 business_identifier 时说明“当前逐目标订单查询仅支持完整 RD 订单号，牌号/运单号/司机姓名不能替代”。适用于不同牌号及各共享调用方，未写 T03 特例，未新增时间条件，未把字段清单当成已确认的分析任务。原目标及授权上界仍保存在既有加密上下文，补 RD 后复用原目标，无新增理解调用。

### 新日志怎么读

沿用 `FF_V2_OBSERVABILITY` 的请求作用域和 sink：

- `routing.goal_resolution`：注册 Goal 类型、记录查询类别、Goal 数、真正成功的槽位引用数量、未满足 Goal/条件计数，以及固定的缺项布尔值；不记录槽位值。
- `routing.clarification`：slots.open / slots.capture_original / slots.validate_plan / slots.persist / slots.advance，以及当前文档身份、文档主体创建入口。失败记录 error_type、固定 reason_code、最内层 app 模块/函数及行号；不记录异常文字、校验输入、客户正文、SQL、模型输出或局部变量。意外异常也记录类别后原样抛出，不新增重试或改变结果。
- 计时来自实际调用边界；父子 span 重叠，不能相加当作端到端耗时。原请求总耗时仍使用 QueryLogRecord.latency_ms，模型用途统计保持独立。
- 普通诊断失败仍由既有 sink 容错，不改变业务结果；强制审计不在本次修改范围内。

离线 trace：`logs/router-diagnostics-20261015/offline-trace.json`。同一个合成请求的正常分支为 clarify，注入 pending 存储故障为 failed；两者各一次合成理解调用。该 trace 的时间不代表真实模型或业务性能。历史请求的安全摘要仍为 `logs/thinking-routing-20261015/routing-summary.json`。既有 bad-case `e1294a06-bc3a-4a82-877e-f719b24b2b9e` 保持 pending，没有制造审核标签、重复登记或更改冻结集。

### 验证与回退

新增定向测试 15 项通过：不同牌号及字段清单、补 RD 续接、原目标保留、澄清优先级不变、RD 正常入口、分析缺时间、无权限、校验及存储故障、意外异常原样抛出、日志隐私和可选日志故障。

受影响后端回归与完整 `tests/evaluation/` 合并运行：611 passed、31 skipped、0 failed，耗时343.15秒。其中18个相关单元测试模块453项全部通过；评测目录158项通过、31项按已有 P2/P3/P4 占位标记跳过，不能把跳过项当作业务验收通过或阶段门禁全部兑现。覆盖路由切换、V1/V2 共享入口、多目标槽位/文档澄清、原目标密文上下文、计划组合与校验、槽位隔离、历史保真、主体续接、受治理数据库访问及日志隐私。新增15项已包含在611项中，不重复计算。主体澄清合成夹具有1项 Pydantic 序列化警告，未为消除警告修改其他任务合同。

前端完整 Vitest 本轮再次运行，133 文件、887 项通过。Ruff 对三个应用文件及新增测试通过，相关文件 diff 空白检查通过；未改前端代码，未重复运行前端构建。验证记录为 `logs/router-diagnostics-20261015/{regression.xml,regression.log,targeted.xml,vitest.json,vitest.log}`。没有运行全仓全部后端测试，不提出合并或切流。

沙箱内扩大回归曾卡在 Python Windows socketpair/事件循环初始化，未得到可计入的结果，已中止本轮挂起测试。之后在沙箱外以同一现有隔离配置、合成模型与内存/临时数据库重跑，取得上述611/31结果；不修改应用事件循环或对外连接规则来绕过环境问题。

开工副本：`logs/router-diagnostics-20261015/before/`。回退只撤销三个服务相对副本的本轮增量及新增诊断测试、手册和本记录的对应增量，保留已有主体续接和其他任务修改；不整文件恢复 HEAD。没有新开关。已只读确认本地 `FF_V2_OBSERVABILITY`、`FF_V2_PENDING_ROUTE_STATE`、`FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1`、`FF_V2_MULTI_GOAL_EXECUTION_V1`、`FF_V2_MULTI_GOAL_ORDER_LOOKUP_V1` 均为 true，配置未改。新诊断需 API 下次受控重启加载，依赖原 observability/request scope；关闭 observability 可停止可选日志，但不会回退故障处理和提示文字。

### 未完成的业务能力与负责人审查项

本补丁没有启用 V2 牌号查询，也没有证明历史截图故障已经消失。真实登录会话、真实模型分类、当前字段许可及数据结果未复测，不能声称 T03 已可查询或整体可用性达标。没有减少模型调用的证据，现有调用保留。

下面的负责人补充已修正首轮对来源的判断：当前目标是本地知识库中的记录查询，不能把它直接列为新增数据库牌号能力。后续数据库接入仍需核 QueryCatalog、来源、字段及角色许可，但不是当前知识库问题的前置任务。

理解核对：负责人已指出缺条件和系统规则失败应区分；“发生在哪个阶段”不能作为区分标准，两者都可能发生在 Routing。缺项时询问具体条件；澄清流程失败时报告系统故障，不要求用户反复补信息。修正后的理解尚未再次确认；待理解点是为什么识别出牌号不等于当前执行能力已获准按牌号查询。

### 负责人补充后的来源核对与诊断修正

负责人明确：这条请求的数据目前在本地知识库，未来可能接数据库；需要准确理解实际查询目标。此前“必须补 RD”的建议把当前 V2 的数据库能力限制扩大成了业务需求限制，这个建议不成立。用户要的是按牌号 T03 筛选订单/销售记录，并返回指定字段，不能擅自改成查某一个 RD 订单。字段中出现销售总额、采购总额也不能单独证明用户要求聚合分析。

已有合同早已区分来源：`docs/api/route_plan_v1.md` 的 record-source binding 和 `GoalDefinition.required_kinds_for_source` 允许同一 `business.order.lookup` 在原授权文件来源使用 `governed_document`，数据库来源使用 `business_record`。`has_structured_file_lookup_binding` 读取真实 Grant，不从客户选择或模型猜测创建授权。现有 `test_automatic_record_source_binding.py` 已包含与截图相同的 T03 原句及 K800 变体；47项旧路径源绑定测试本轮通过，证明应优先复用现有机制，而不是新建牌号平台。它们没有开启 V2 多目标入口，不能当作当前 V2 已通过。

新增配置对照复现使用合成模型及本地临时组件：

| 条件 | 当前复现结果 |
| --- | --- |
| 原诊断夹具，自动文件绑定未开启 | clarify，缺 business_identifier |
| 开启真实本地配置也开启的 automatic_record_source_binding | 初始计划校验抛 `MultiGoalRouteCompositionUnavailable(STRUCTURED_FILE_BINDING_UNAVAILABLE)`，修复前被外层压成 MULTI_GOAL_CLARIFICATION_UNAVAILABLE |
| 同样文件绑定下改为完整 RD | 仍是 STRUCTURED_FILE_BINDING_UNAVAILABLE，补编号不能解决文件来源接线缺口 |

因此首轮离线夹具没有覆盖这个关键启用组合；此前“未复现内部失败”的结论只适用于那个夹具。新复现与历史原因码一致，仍不等于已经还原当时的模型候选或证明唯一根因。

当前共享接线缺口具体在：V2 `GoalRoutingService` 提前进入 `_prepare_multi_goal_v2`；`resolve_goals` 将订单标识限定为 RD；授权仍可能按已开启的原自动来源机制签发文件 Grant；随后 `RoutePlanService._build_v3_candidate` 显式拒绝 structured-file 实例，并固定用 `required_kinds_for_source(structured_file_lookup=False)`。不能只删除第一处编号检查或把目标强改为知识问答来掩盖后面的来源/证据不一致。

本轮合同内补丁：初始澄清校验对 `MultiGoalRouteCompositionUnavailable` 单独保留原原因码，和同一服务正常计划构建分支的既有处理一致。仍安全失败、不执行工具，不把文件能力缺口错误报告为用户信息不足或笼统澄清故障。新增 T03/RD 两个文件来源回归，验证两者都不创建待补编号的 pending、不增加模型调用。既有校验错误、存储故障和授权处理不变。修改前副本在 `logs/router-source-20261015/before/`，只回退此增量即可恢复上一轮。

下一批应审查并补齐原文件来源在 V2 中的合同对齐：保留业务记录 Goal、牌号及字段要求；先形成可追溯的确定性条件，再按实例授权来源核能力前提；文件 profile、对应执行能力及 Evidence 源/版本/字段校验须一致。表格查询须验证行与列对应、敏感采购字段权限及列表覆盖，不能将任意 Top-K 片段当作完整记录。保留原五层主链，不静默回旧路径，不扩大来源授权。

未来数据库注册支持按牌号查询时，同样允许按牌号筛选；只有具体已选能力要求 RD 且用户确实要查某个订单时才澄清编号。缺能力、缺用户条件、无权限、无答案和系统故障继续分别处理。当前 V3/V4 的文件 profile/执行及证据接线涉及既有安全拒绝边界，需给负责人审查具体变更；本轮没有删除该边界。

MCP 只读核对了知识库及文档目录，能看到活动表格文档；未读取客户行内容，未证明哪个文件覆盖 T03 的所有指定字段，也未修改发布或索引。本轮真实会话未复测，未重启、提交或部署。

本次定向验证：91 passed、0 failed、0 skipped，包括来源绑定47项、诊断17项、计划组合17项及槽位续接10项。新增2项已计入91，不与首轮单独运行的47重复累加；上一节611/31是前一补丁的验证结果，未在此次小修后重复运行全评测或前端测试。Ruff及相关差异空白检查通过。记录位于 `logs/router-source-20261015/{regression.xml,regression.log,source-profile-repro.json}`；复现 JSON 是修改前的合成失败摘要，不是客户请求正文或真实业务验收。

### 2026-10-15 真实桌面重启与自动路由复测

负责人明确要求重启复测，并指出“采购款”知识库中的 Excel 仅作为验收对照，不能注入请求、硬编码路由或用手工找到答案代替系统自动查询。

按现有 `start-dev.ps1 -RestartApi -SkipMigrations -LauncherMode -StructuredOutput -NoBrowser` 重启本项目 API；北京时间14:46:59就绪，前端5173复用。数据库只读检查为 current/head=`20260930_0054`，未迁移。桌面端重开后由负责人完成正常登录；复测使用真实 admin 会话、正常“新建业务对话”和输入框，不使用 API-key 冒充会话，不读/打印 Cookie 或令牌。临时本机调试连接只用于操作该桌面；复测后普通重开并关闭调试端口。

主验收请求 `ea5e21bf-6267-4238-bcf5-6769ebb510f2`，会话 `dd1764b6583346c3acbf48b84481ef8f`：

| 项目 | 真实结果 |
| --- | --- |
| 原问题 | 与截图中的 T03 原句完全一致，由正常 UI 提交 |
| 请求范围 | workspace_mode=auto；resource_scope_mode 未传；resource_ids=0；未传 kb_id；附件0；未手动选库或改 payload |
| 回答方式 | 当前正常 UI 的 cloud，沿原授权/用途及网络规则 |
| 传输 | HTTP200，含 start/route/retrieval/answer_delta/citations/done 事件；这不代表业务成功 |
| 业务终态 | route_guard、reject、terminal_stage=routing、authorization_outcome=unavailable |
| 原因码 | ROUTE_PLAN_UNAVAILABLE、STRUCTURED_FILE_BINDING_UNAVAILABLE |
| 实际执行/检索 | execution_invoked=false、retrieval_invoked=false；retrieval 事件不能当作真实检索 |
| 回答/引用 | 只有22字符的通用路由失败提示，引用0；未交付表格记录 |
| 端到端用时 | 服务端13985ms；从点击发送到读取完整响应观测16500ms，两者口径不同 |
| 模型及路由 | 本请求 query_understanding 1次=13844ms；chat.query_routing=13860ms，与理解嵌套，不重复累加 |
| 真实模型目标 | business.order.lookup 1个，记录类别 order_by_brand，未误拆成销售聚合分析；needs_business_identifier=true 是当前 RD 限制的输出，不代表牌号没有识别 |
| 新诊断 | slots.capture_original成功；slots.validate_plan抛 MultiGoalRouteCompositionUnavailable，位置 `_build_v3_candidate` 第1252行；新原因码已保留 |

这次真实请求已确认当前失败来自文件来源的 V2 计划接线，与合成配置对照一致。它不是无答案、明确拒权或检索/重排过慢。历史请求的完整候选仍未还原，不用这次结果补造旧 trace。

独立验收对照只读核对活动原件，未进入聊天输入：MCP确认 `xlsx` 的活动发布为 `release-db4183d042da46bcbaa015950fb1168e`，文档《7.22采购款.xlsx》，document_id=`69052861e7f844b1aa48b2343d4e4822`，91索引块，启用/active。只读原 revision blob 并校验 SHA256=`c1a33ac09e3e686469f80ffbd93d3719c3275d78bb4b8ca813adc7f872343ce1`，未重建或激活索引。

原件 Sheet1 为92行、21列，牌号列第13列有19行精确等于T03；它们的七个请求字段均非空：成交方式F、数量N、销售单价O、销售总额P、采购单价Q、采购总额R、交期S。四个价格/金额表头明确USD；数量表头未注明单位，不自行补“吨”。这只证明该原版本有可供对照的数据，不证明系统自动命中文件，也不证明当前角色的每个敏感字段已完成回答准入。诊断制品没有客户行正文或交易数值。

**验收结论：日志和异常归类补丁已在真实进程生效；T03 自动问答未通过。** 仍需按上一节的具体范围补齐现有文件 profile 在 V2 的授权、计划、执行、证据接线后，用相同自动请求再验收。未限定截图库做“成功对照”，未更改模型、功能开关、资料、权限、发布或索引；本轮未改业务代码，不重复运行已通过的自动化。

制品：`logs/t03-live-retest-20261015/` 下 restart.log、desktop-restart.json、desktop-cleanup.json、auto-query.json、auto-trace.json、excel-oracle.json。主请求摘要包含实际范围与事件计数；原件摘要只含版本、行号、字段/单位与非空计数。负责人已明确区分验收对照与运行时选库；待理解点是为什么 HTTP200及retrieval事件仍不能证明实际检索发生。

### 负责人明确的记录查询时间澄清流程（尚未实施）

负责人进一步明确：对于本例“按牌号查询一批订单/销售记录并返回字段”，意图已经明确；没有时间条件时，应先询问用户需要哪个时间的数据。用户补充后，应恢复原目标，用牌号、时间及原字段要求继续查询。这个要求不等于历史失败原因是缺日期；已记录的真实失败仍为 STRUCTURED_FILE_BINDING_UNAVAILABLE。

已只读核对：当前 `business.order.lookup.blocking_slot_types` 只有 business_identifier；`resolve_slot_reply` 已能把 time_scope/time_range 的受控解析结果合并回原 Goal，并保留稳定 Goal/requirement ID及原查询。现有槽位续接测试覆盖逐目标补时间、回复不明时保留缺项及不借用其他 Goal 日期；该组件能力不能当作 T03 业务链已通过。本轮未改代码、配置或运行状态，没有重复跑无变更测试。

实施应复用同一 pending/原目标上下文：先保存原牌号及七个请求字段，生成缺时间的澄清；仅把可可靠解析的日期/范围补回同一个 Goal，保留其他仍适用的条件和授权上界；缺项补全且来源能力就绪后，沿同一五层主链继续。不能把短日期回复当作新的知识问题、重新要求用户重复整句，或增加独立记忆/编排链。月份未写年份时按下述负责人已确认规则处理；其他不明日期仍继续有界澄清。完全未提供时间时不得补当前日期，也不从文件名“7.22”或上传时间推断条件。

负责人已回答：只补充“看7月份的”，默认当年7月1日至7月31日；正常不默认日期口径，暂定缺时间时需要用户补充。由此区分两件事：缺年份的单月可以按当前年补足；业务日期字段没有默认值，不能擅自选采购款申请、装船日期或交期。实际筛选仍存在日期字段歧义时，保留已经解析出的月份范围，仅澄清该缺项，不反复询问已经补齐的时间。该规则已确认，不再次索取同一批准。

实施时，“当年”以补充月份那一轮请求收到时、按现有请求时区计算的年份为准，并固定到该次上下文；例如本轮2026年，“7月份”是2026-07-01至2026-07-31。显式“2025年7月”优先保留2025年；不能因当年无记录而静默改查历史年份。采用请求年份是对本场景“当年”的具体落实，不更改既有业务分析按来源截止日计算的其他时间规则。

需将这一规则限定在负责人确认的记录查询场景，不能直接把全局订单 Goal 的 blocking_slot_types 增加 time_scope，导致唯一订单号查询、其他已批准入口或静态知识问答无差别要求时间。时间缺项与业务标识缺项也不能通过改全局澄清优先级来遮掩当前 RD-only 识别与文件来源缺口。

最终查询须在受审来源绑定允许的业务日期字段上真实应用时间范围；文件表格按记录行筛选，数据库按受审 QueryCatalog 参数筛选。仅在改写提示词中拼日期、按文档上传日期过滤整份Excel，均不等于业务时间条件生效。七个字段、币种、空值、来源版本、权限及引用对应继续核验；不可将指定知识库作为主验收输入。

后续验收应覆盖：无时间先澄清；完整时间直接继续；补日期仍保留牌号和七字段；裸月份使用请求当前年、显式年份优先、跨年补充按补充轮次确定年份；日期口径有歧义时仅澄清该缺项；换时间替换原时间；明确换牌号才替换主体条件；用户明确全量范围的处理待规则确认；当年无记录不得改查其他年份；无权限、来源变化及模型/服务故障分别报告。负责人已确认补时间承接原意和月份默认当前年，日期字段不设默认；不得宣称澄清链或实际数据过滤已完成。

补充只读组件核验：以 reference_date=2026-10-15 调用现有 resolve_time_expression（relative_periods及compact_same_year_ranges均开启），“看7月份的”仍返回缺 time_range；“2025年7月份”能正确解析为2025-07-01至2025-07-31；没有时间的 T03 原问仍缺 time_range。同时，当前 `_time_reference_date` 对 business 工作区使用来源截止日，只有 knowledge 使用请求时区日期。后续补丁需同时核对裸月份解析与这类记录续接的参考年，不能只加月份正则就声称满足“当年”。本轮只更新规则及差异证据，没有改运行代码、配置、服务或索引。
