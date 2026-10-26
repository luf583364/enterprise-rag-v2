# 附件模型企业预授权执行计划

**当前状态（2026-10-26 13:44，Asia/Shanghai）：XLSX四部分展示恢复，内容准确性未全通过，整体未完整结项。** 用户明确续修后，稳定性补丁已在artifact11/source `aba9b0ed…` / API6724加载；三个相关进程开关false、根`.env`未改，新的Office功能未启用。本次仅一次新授权的正常浏览器请求已执行并用完，XLSX11结论/概况/3条发现/2项建议及刷新显示恢复，但formalpartial、1项拒绝，独立审查确认列定位和概括不准确。Word未新复验，不追加模型或任务。证据见 [本批报告](../reports/attachment-preauth-20261025/REPORT.md)，下方旧状态仅作为分阶段历史。

**Goal：** 企业部署时批准附件使用指定模型服务；员工直接上传、处理文件，无须逐文件审批、逐请求确认，也无须拥有外发审批管理权限。

**Architecture：** 复用横向网络控制面 `NetworkPolicyService → authorize_egress → GovernedHttpClient`，增加有明确范围的企业预授权依据。五层主链、来源解析、读取权限、用途绑定、接收方限制、预算和审计继续生效；云端与内网模型沿用既有接入方式。

**Tech Stack：** 现有 Python/Pydantic/FastAPI、Vue/TypeScript、pytest/Vitest/Playwright；不新增依赖、策略引擎或审批平台。

实施者按本文逐项执行，先完成必要合同增量，再做测试及代码接线。遵守仓库 AGENTS.md；本计划不授权自动提交、推送、共享服务重启、数据库变更或业务文件外发。

## 1. 本次解决的问题与边界

当前用户希望把模型当作办公工具，实际却可能因缺少精确文件许可，在上传、解析后才被拒绝。给所有员工审批管理权限，或自动给每个文件生成长期许可，都不作为解决方式。

目标体验：上传 → 本地可完成的解析/处理 → 自动检查企业政策 → 必要的模型调用 → 返回结果。只有任务本身存在业务歧义时询问用户，不增加日常人工审批等待。

范围固定为已有对话附件及其可信派生内容，覆盖普通对话、附件后台 OCR、显式办公技能和管理员试运行的相关调用。不是新增办公能力；技能未发布、未授权、依赖不就绪仍按原规则处理。

不包括：知识库资料批量放行、数据库记录外发、联网搜索授权扩大、任意 URL/工具执行、邮件发送、自动敏感分类、关键词密级判断、自动脱敏承诺、逐任务一次性许可体系、新审批队列。保留现有明显凭据检测；它与“用关键词决定文件保密等级”不是一回事。

## 2. 当前依据与已知限制

盘点基线：2026-10-25，HEAD `c9bc4377`，工作树有大量既有未提交修改。HEAD 不代表当前磁盘全部内容，更不代表共享进程加载版本。执行前重读相关差异，保护 Office、记录、启动器等任务的修改，不复制旧文件覆盖当前文件。

| 已核对位置 | 当前事实／实施意义 |
|---|---|
| `docs/api/network_policy_v1.md` §4–5 | 原件、派生来源、精确版本许可和审批管理权限已有合同；上传不等于许可 |
| `docs/decisions/2026-09-14-model-access-network-policy-v1.md` | 网络授权属于横向控制面，现有独立外发审批语义不能静默改变 |
| `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md` | 保留唯一五层主链，不另建附件编排链 |
| `apps/web/src/views/DialogueView.vue` 的 `ensureOriginalAttachmentGrants` | 无审批权时返回；有权时可创建 15 分钟许可；新模式不能继续依赖它 |
| `apps/web/src/components/SourceEgressGrants.vue` | 手动文件许可默认无期限；与企业预授权必须区分显示 |
| `apps/api/app/domain/network_policy/policy.py` 的 `authorize_egress` | 来源逐项遍历并检查版本、读取权、绑定、目的地、精确许可、预算、审计 |
| `apps/api/app/application/network_source_service.py` | 服务端从真实原件及目录解析身份，派生文本继承原件约束；优先复用 |
| `apps/api/app/application/network_policy_service.py` | 汇集可信事实、实际调用前重新检查，适合注入企业政策 |
| `apps/api/app/infrastructure/governed_http.py` | 出站前检查、地址验证、预算与传输控制已存在，不新增平行网络出口 |
| `apps/api/app/api/network_policy.py`、`attachment_model_runtime.py`、`office_trial_runtime.py` | 共享构造入口及附件后台、试运行入口必须一致；不能只修浏览器发送 |

计划初稿仅核对设计相关源码和合同，未运行验证。实施阶段结果另附在末尾与证据目录；源码事实不等于运行验收结论。

## 3. 明确的授权语义

### 3.1 部署时配置什么

采用最小的服务端部署配置，不先建设可视化规则编辑器。企业/部署负责人批准，部署人员录入；员工无需填写政策。配置变更与启用留下部署版本和批准依据，不能伪造某个管理员批准了每份文件。

每条企业预授权只需要：

- 精确 workspace 与 runtime data-profile 范围，不使用跨企业通配符。
- 指定已登记接收方 ID、版本，以及现有模型用途的有限集合；接收方仍须属于有效模型配置和当前会话绑定。
- 政策版本／可复核配置摘要及部署批准记录引用，不含凭据或正文。
- 资料范围固定为服务端证明当前可读、当前请求内的对话附件原件和可信派生来源，不提供任意 `source_kind` 放行选项。

账号仍须具备既有外部模型使用权限和原用途权限；不增加员工审批角色，不自动授予任何现有角色。文件名、正文关键词、模型自述、客户端标签都不能决定授权。

### 3.2 最小配置与合同增量

拟定一个能力开关 `FF_V2_ATTACHMENT_MODEL_PREAUTH_V1`，以及一个 typed 部署规则集合 `ATTACHMENT_MODEL_PREAUTH_RULES`。前者决定是否采用新策略，后者限定批准范围，两者不能相互代替。默认关闭且规则为空；缺失或非法规则绝不视为允许全部。

现有 Settings/FeatureFlags 作为唯一运行配置入口，沿用根 `.env`；同样在 `.env.example`、`apps/api/config/application.local.yaml`、`application.example.yaml` 添加中文说明和镜像。示例为 false/空；本机 `.env` 只补齐 false/空及中文说明，不改已有值，实际启用按后续明确部署授权填写。无需新数据库表；如实施发现确需持久化结构，先明确必要性及 Alembic 增量，不临时直改数据库。

规则只进入服务端网络政策事实，不接受客户端传入“已批准”。最小扩展：在网络政策内部合同表达可信企业政策及其版本；在既有网络可用性只读响应表达附件处理政策状态，供前端判断是否应走旧许可便利流程。同步 Python 合同、`packages/shared-types/src/networkPolicy.ts`、前端 API 类型和兼容测试；字段及版本在任务 1 明确定稿。保持 QueryEnvelope、RoutePlan 和 SSE 不变；若确需改变，必须另列具体原因并遵守五文件同步规则。

用途表必须由实际调用记录/源码核对形成，不能只允许 `attachment_analysis` 就声称全流程可用。初始核对 `ocr`、`attachment_analysis`、`answer` 及已有附件规划/验证实际用到的用途，逐项记录调用方、输入来源、接收方。只列真实所需的现有枚举，不批准所有模型用途，不扩大现有 `original_purpose_authorized` 的含义。

### 3.3 每次调用如何判定

继续先检查身份、账号能力、请求范围、来源完整性、当前读取权、文件版本、模式、用途和接收方；企业政策只替代适用附件的“必须存在精确文件许可”这一批准依据。

```text
先通过全部现有共同检查
对本次输入的每个来源及其完整父来源：
    不是适用附件 → 保持该类来源的原规则
    是适用附件且精确匹配有效企业预授权 → 该来源许可依据为企业政策
    否则 → 使用原有精确文件许可规则
所有来源均通过后，再通过凭据检测、预算、必要审计及实际传输前复核
```

不得只因 `kind == attachment` 就放行：原件必须由真实目录与服务端读取证明，系统已经知道的知识库/数据库父来源不能在包装成附件或新对话文本时被抹去。混合输入逐父来源判断；一项不允许，就拒绝该次外发，不静默移除主要证据后宣称完成。此控制不推断用户手工上传文件的历史业务出处，也不能识别用户先下载再上传所丢失的来源；部署批准附件范围时须明确接受这一内容识别边界。

### 3.4 版本、撤销与历史复用

- 员工合法上传新版本且新版本仍符合企业政策，可自动处理；无需重新找管理员。旧上下文拿旧 hash 读取已变化文件仍拒绝，必须重新解析真实来源。
- 模型接收方地址/版本改变，原政策不自动覆盖新接收方；部署人员核对并更新范围。只是同一已批准接收方内切换模型，也仍受现有发布与用途绑定限制。
- 历史附件、后续追问和派生摘要每次重新核实读取权、来源及企业政策，不把第一次允许当永久通行证。
- 企业预授权与有效精确文件许可是独立批准依据。撤销某条旧文件许可，不等于撤销企业政策；界面必须说明仍有哪些依据有效。不能声称单文件撤销后必然零外发，也不能私自把 REVOKED 重新解释为全局 deny。
- 本版不提供逐文件永久禁发例外表。如果企业有此需求，应另定明确数据标记规则，不能对用户隐瞒这一限制。
- 关闭新能力开关回到旧精确许可机制，旧 ACTIVE 许可仍可能有效；这不是紧急禁止全部外发。紧急停止使用现有接收方/连接禁用控制，停止之后的新调用；已发出的内容不能撤回。
- 配置按现有进程加载机制生效，不承诺编辑 `.env` 即时生效。多进程必须验证加载同一政策版本；在旧进程退出前不能宣称撤销或新策略已全面生效。

### 3.5 登录准备与发送前复核

登录恢复/成功后利用现有应用壳、会话加载及 dialogue store，异步准备网络可用性、模型与企业政策投影；不阻塞登录，不预先解析文件或调用模型。并发的同身份、同会话准备请求合并，进入对话复用已准备结果；退出、换账号、换会话以及显式刷新按现有生命周期失效，不持久化许可到浏览器。

这份投影只用于展示和减少许可管理 HTTP 请求，绝不替代后端当前身份/来源/服务状态复核。用户登录后被撤权、连接禁用、文件变化仍要阻止随后的真实发送。未知或准备失败可以在进入对话时重试，但不能把失败缓存为允许。

服务端复用已加载的 typed 部署规则；精确匹配预授权的附件不再读该附件的逐文件 grant 列表。来源验证、当前身份与目的地状态、审计仍保留。不要为性能增加新的长期允许缓存，不额外修改文件 hash 校验或重构 OCR/模型算法；发现既有重复大文件读取另列证据，未经验证不宣称已优化。

验收对比：①上传/发送产生的许可管理请求数；②并发登录准备与进入对话的 availability 请求数；③预授权来源的 grant 查询次数；④隔离调用的授权前置耗时。冷启动与已准备状态分开记录。完整交付耗时若未做真实模型同条件测量，应明确未测，不能由授权微基准推导回答提速比例。

## 4. 分步实施

### 任务 1：固定最小合同和来源/用途清单

文件：本计划、`docs/api/network_policy_v1.md`；最小 ADR `docs/decisions/2026-10-25-attachment-model-preauthorization-v1.md`。

1. 记录最新相关 diff、文件摘要、配置非敏感投影；基于当前工作树核对，不回退审计快照。
2. 沿普通 `/dialogue`、上传后台 OCR、技能运行、管理员试运行列出实际模型用途、父来源和共享网络入口；标题与历史记忆只做兼容核对，不扩大正文来源。
3. 把 §3 的有限规则、优先级、版本/撤销语义写成具体内部 DTO 和只读状态投影；列清受影响消费者与版本兼容方式。
4. 最小 ADR 按仓库规则审阅；不把已认可的“员工无需逐次审批”再变成人工流程选择题。字段和行为的审阅不等于批准启用共享外发。

完成证据：字段及版本明确、所有必要用途有实际入口依据、无新请求审批字段、无全来源通配、无第二条网络链。

### 任务 2：服务端正式支持企业预授权

主要文件：
- `apps/api/app/domain/network_policy/contracts.py`、`policy.py`
- `apps/api/app/application/network_policy_service.py`
- `apps/api/app/api/network_policy.py`
- `apps/api/app/core/config.py` 及 §3.2 配置镜像
- 仅在确有必要时调整 `network_source_service.py`；不削弱其真实性/读取校验

1. 先加入失败测试：普通员工有模型与附件权限、无审批权、无文件许可；匹配部署政策应被允许。
2. 在 shared service 注入 typed 政策事实，纯领域判定复用同一匹配函数；不复制一份判断到 OCR/技能分支。
3. 匹配规则通过后只认可来源许可，不提前返回整个调用成功；后续凭据检查、预算和强制审计仍执行。
4. 在现有审计中关联批准依据、政策版本、来源版本、用途、接收方与 request/call ID；不写正文、密钥，也不虚构逐文件 grant/审批人。若现有存储不能承载所需元数据，先完善最小合同方案，不另建日志平台。
5. 覆盖默认关闭、空/错误配置、开关开启、禁用回退及当前目的地紧急禁用。保留现有单文件审批接口供旧模式使用。

### 任务 3：接齐入口并精简员工流程

主要文件：`apps/api/app/api/attachment_model_runtime.py`、`office_trial_runtime.py`、`chat.py`；`apps/api/app/application/model_request_runtime.py`；`apps/web/src/views/DialogueView.vue`、`apps/web/src/api/networkPolicy.ts`、`apps/web/src/components/SourceEgressGrants.vue`。

1. 确认各入口消费同一政策服务；已正确接线的调用方只补回归，不无故改写。
2. 新模式下前端不调用创建/续期文件许可，不要求 `network.egress_grant.manage`，不等待审批、不增加逐请求确认弹窗。旧模式保留已有便利行为，支持关闭开关回退。
3. 从后端只读状态显示“企业已允许附件使用指定云端服务”；服务名称由有效配置提供。此状态不是某份文件已通过全部检查的证明。
4. 上传/发送前能确定的失败提前反馈；后台 OCR 在首个云端调用前仍执行正式授权。前置检查不替代发送时检查。
5. 区分权限不足、来源已变化、服务不可用、模型超时和分析失败；沿既有类型化错误映射，不把所有错误改成“未授权”或“解析失败”。
6. 用户合法更新文件、重发及后台处理无需重复审批。幂等、取消、预算和失败不重复执行的原规则继续保留。
7. 单文件许可管理页说明企业政策与文件许可独立；撤销操作只描述撤销了哪条依据，不承诺已收回外部数据。
8. 按 §3.5 接入登录后异步准备与同身份/会话进行中请求去重；现有显式刷新保留，失败、退出和晚到响应有回归。应用壳只发起准备，不让 auth store 反向依赖聊天编排。

### 任务 4：有针对性的独立验收

测试文件优先扩展已有：
- `apps/api/app/tests/test_network_policy.py`、`test_network_source_service.py`、`test_network_original_sources.py`
- `test_network_mode_context.py`、`test_network_policy_ocr_media.py`、`test_attachment_model_runtime.py`
- `test_governed_http.py`、`test_network_session_api.py`
- `apps/web/src/views/DialogueView.test.ts`、`apps/web/src/stores/dialogue.network.test.ts`
- `apps/web/src/components/SourceEgressGrants.test.ts`、`apps/web/src/api/networkPolicy.test.ts`

| 场景 | 必须观察的结果 |
|---|---|
| 普通员工＋可读附件＋匹配政策，无管理权限、无文件 grant | 能调用合成接收服务；无审批请求、无创建 grant、无额外角色 |
| 同一路径关闭新开关 | 恢复旧精确许可语义，不是自动允许 |
| 换账号／跨 workspace／跨 profile／伪造来源 | 拒绝，受限请求未到达接收端 |
| 无外部模型权限，或原用途权限不满足 | 企业政策不能越权放行 |
| 新文件合法上传与解析，及旧 hash 被替换 | 前者按新版本自动判断；后者拒绝陈旧上下文 |
| 混入无许可知识库、数据库父来源 | 不因存在一个允许的附件而放行整个请求 |
| 接收方变化、用途不匹配、web_search、未知来源 | 不适用企业附件政策，保持原规则 |
| 明显凭据、超预算、审计不可用 | 仍拒绝，不能被新允许分支提前跳过 |
| 处理超过 15 分钟但仍在合法任务预算内 | 不依赖聊天便利 grant 的 15 分钟有效期；不延长任务自身预算 |
| 多次模型调用、重试、取消、历史追问 | 每次真实调用复核；不增加人工确认，不绕过当前撤销/禁用 |
| 已有文件许可被撤销，但企业政策仍匹配 | 结果与 §3.4 一致，界面不能误称已全面阻止发送 |
| 正式目的地禁用后再次调用 | 后续发送被阻止；记录已经发出的部分，不能声称撤回 |
| 内网模式及内网辅助服务 | 维持相同办公流程，不自动降级到云端 |
| 登录准备与进入对话并发，退出后响应晚到 | 同身份/会话去重；旧身份响应不能污染新状态 |
| 登录时获准，发送前撤权或禁用 | 浏览器准备结果不能让后端继续发送 |
| 许可管理请求/数据库查询计数 | 匹配预授权的文件无需创建/续期 grant，后端不查其 grant 列表；其他来源旧规则仍检查 |

普通 `/dialogue` 附件分析必须单独验收，不能用显式 skill_selection 成功替代。表格合并/补列选一个已实现的技能作为兼容场景；只检查授权接线和既有结果不退化，不借此新增业务算法。

验证分层：先固定时钟与合成来源的单元/接口测试，再用隔离接收服务证明允许/拒绝及真实发送范围，最后用普通员工浏览器完成上传到结果的流程。记录同一次运行的页面、request/run/call ID、政策版本、接收端记录和结果；不要拼接不同运行或累加不同批测试数。

真实云端验证仅在模型用途、预算及材料外发已被授权时进行，优先合成材料。用户原始销售表、物流表等不因写入计划而自动获得外发授权。不必为了验证权限重复试跑大量真实模型；验收资料中区分模拟接收端、真实模型、文件内容正确性与真实业务验收。

定向命令（后续实施运行，本次未执行）：

```powershell
# 工作目录 apps/api；先跑新增用例，记录修复前稳定失败，再跑受影响模块。
.\.venv\Scripts\python.exe -m pytest app/tests/test_network_policy.py app/tests/test_network_source_service.py app/tests/test_network_original_sources.py app/tests/test_network_mode_context.py app/tests/test_network_policy_ocr_media.py app/tests/test_attachment_model_runtime.py app/tests/test_governed_http.py app/tests/test_network_session_api.py

# 工作目录 apps/web。
npm run test -- src/views/DialogueView.test.ts src/stores/dialogue.network.test.ts src/components/SourceEgressGrants.test.ts src/api/networkPolicy.test.ts
npm run build

# 工作目录 apps/api；受影响附件检索评测，保留冻结预期。
.\.venv\Scripts\python.exe -m pytest ../../tests/evaluation/test_attachment_targeted_retrieval_v1.py
```

浏览器优先复用 `scripts/verify_office_employee_flow.mjs` 和现有 Playwright 配置，补一个隔离普通对话附件场景；先核对脚本目标环境，禁止直接对共享实例运行未知写入脚本。准备合并时还需按 AGENTS.md 完成后端 pytest、前端 vitest 和受影响评测门禁；失败区分既有/新增，不改冻结预期迎合实现。

### 任务 5：部署交付与回退

更新 `docs/architecture/system_operating_guide.md`，说明企业政策、旧文件许可、云端传输和内网模式的区别；在本计划末尾补结果链接即可，不再创建多份重复台账。

新客户部署清单：配置批准的模型接收方与用途 → 配置该 workspace/profile 的附件企业政策 → 分配既有员工模型使用权限 → 以无审批权普通账号完成合成文件流程。没有人需要等待逐文件审批。

部署前核对各用途使用的全部服务，尤其 OCR/Embedding/规划/验证。不能只把 answer 模型改成内网，就宣称所有处理均在内网。

启用属于独立运维动作，待明确授权后执行；记录应用代码摘要、政策摘要、开关、进程/实例版本及生效时间。当前磁盘完成、隔离验证通过、共享加载完成、真实业务验收分别列状态，未加载不宣称用户已经可用。

回退：关闭新开关并按实际配置加载方式更新进程，回到原精确许可路径；保留原 grant、审计和数据，不 reset/clean、不覆盖他人补丁。紧急停发使用现有连接禁用，不能用关闭新开关代替。

## 5. 完成标准与进度

完成标准：无审批权的普通员工能在企业批准范围内直接使用附件模型能力；企业范围之外和原有权限失败均不能借新路径放行；普通对话、后台附件处理、技能与试运行规则一致；新旧模式、内网模式、错误显示和回退有证据。

完成：计划、ADR 与合同增量、后端正式政策、前端登录准备与免 grant 接线、独立来源/传输验证、浏览器准备及发送拒绝验证、配置镜像与操作手册。发现的历史会话接收方提示不一致已补最小修复和定向回归。

证据：[本批报告](../reports/attachment-preauth-20261025/REPORT.md)。后端 204 项单批通过、历史绑定增量 4 项通过（存在重叠）；前端 117 项通过及构建通过；独立 16/1/1 三批通过。兼容批 192 项中 2 项因超长临时路径失败，缩短路径后同文件 5 项通过，失败和重跑分别保留，不重复累计。

性能可证：8 次适用来源授权的 grant 查询 8→0，身份/来源复核次数不变；中位授权耗时 16.105→16.517 ms，未证明服务端整体加速。浏览器登录准备与进入对话共享一次可用性请求。后续已有真实模型尝试及超时记录，但未做同条件整体延迟对照或OCR测量，完整内容验收也未通过，不能据此声称回答整体提速。

启用前 `.env` 为 false/空、浏览器使用合成后端、传输使用捕获 fake；原证据完整保留。此后根 `.env` 与本地 YAML 已明确启用精确规则，示例配置仍关闭；已重载共享 API，未提交推送。source95ac / PID51252作为前次加载保留；最新保存加载为 API PID46800、parent PID52632、source `190dda0353949f6b4ebd00498977e5a54131fb4971ea9595d8a1db2aec919a9e`，模型发布和配置未变。失败历史、私有证据编码及输入去重、源顺序、处理覆盖、表达粒度、Delivery投影和概况前提等修复与各批回归见报告；57项symmetry与137项来源组联合测试是存在重叠的单独批次，不累加为独立用例总数。来源组已在artifact07加载，真实效果以下列本次结果为准，不倒写早期请求。

01:46存档复核时，`workflow-*` 为11次保存尝试、9次有效浏览器附件聊天请求；随后新增XLSX06，当前为12次保存尝试、10次有效浏览器请求，仍为2个独立原件任务。两次工具/环境失败未发有效请求，首次两次XLSX另列。真实管理员无逐文件grant即可上传并调用；最新结果仍为部分交付，普通员工真实流程和本轮文件生成下载没有通过证据。

真实Excel诊断曾被自动审批两次拒绝，随后用户明确批准一次。`logs/attachment-capture-20261026T003316Z/` 因runner未加载.env初始化失败、零聊天/模型；仅修runner后，`logs/attachment-capture-20261026T003451Z/` 的请求 `6d59fd38-5758-4b25-8c0c-b234e9274f14` 完成，登出200。捕获summary的10只统计complete入口（1proposal+9verify），原证据不改；按 `logs/query_log/spans.jsonl` 同trace的model.completion、span_id去重还包括1次query_understanding/generate，完整请求实际为11次模型调用。该ASGI诊断独立于浏览器统计，不冒充XLSX05响应。

source95ac正常浏览器XLSX06 request `a112bbba-cdc0-44c5-a074-036b5d92f7cd` 于08:48–08:50执行，实际仍未通过；同trace去重的10次模型调用为1次路由+9次附件分析（1proposal+8verify）。诊断与原件浏览器结果不拼接，不新增计划或扩大合同。

source190dda正常浏览器原件复验：XLSX07 request `5ff6f7a9-af2b-401d-bd19-694605b1d312` 为partial、5条发现；DOCX07 request `9d06c723-4a69-4c82-a8cd-f4a8bc1e18c4` 为partial、4条发现，均无结论/概况/行动，完整验收未通过。按同trace的model.completion去重span_id，分别13次（路由1+分析12）与9次（路由1+分析8，包含1次error/STEP_FAILED）；不把调用失败排除在数量外，不用时长猜测repair分配。DOCX自动审批拒绝后，用户明确允许这次再执行，拒绝本身不计调用。

09:25核对时，浏览器workflow共14次保存尝试、12次有效请求、2个原件任务；各时点旧统计保留，诊断另列。用户再次明确允许一次补充XLSX诊断，`logs/attachment-capture-20261026T012444Z/` 此时运行中；本次不填写结果、总调用数或成功结论。137项来源组联合回归和已加载状态不能代替完整浏览器内容验收，当前仍需定位其未解决的内容缺失。

09:34补充核对：上述诊断 request `9aea486a-a44c-4017-980f-2d3ce9c636c1` 已完成，logout200且会话撤销确认。原summary的11仅覆盖complete（1proposal+10verify），按同trace model.completion去重span_id另有路由generate，完整请求12次＝路由1+分析11；原summary不改。7条finding通过；conclusion、overview、第一项recommendation为NOT_ENTAILED，第二项recommendation为PREMISE_EVIDENCE_MISMATCH（两条finding前提通过，但核验后收窄的证据集合缺E27）。11候选均未选择G，摘要/受众缺实际来源，当前证据未显示本次为预算或ID错误。

现正进行Analysis内部最小修补：proposer仅显式选择G或未归组E，完整原文事实前提绑定扩展到recommendation；独立复核核对既有Analysis合同适用性，保持chunk manifest、正式DTO、全文、权限与预算，不新增用途/开关。修补未加载、完整用户验收未通过；诊断不算新的浏览器验收，不把7条发现拼为完整成功。来源结构和原始证据位置见报告，不在计划复制人员或业务正文。

负责人已认可产品方向；尚未以独立复述确认技术判断能力。后续交接只需解释一个关键判断：为什么关闭新功能并不必然停止外发。真实请求已提供政策允许证据，完整内容仍需核对独立验证和前提绑定；理解交接不阻塞产品验收，部分交付或测试通过不替代产品验收。

### 当前停点与有限请求结果（2026-10-26 12:03）

后续私有上下文不再按2000字符拆散、完整原文事实前提、源顺序、重复引用安全规范化和proposer引用边界修补已包含在 `artifacts/r2-release/attachment-workflow-20261026-09/loaded.json`：source `e3d2d329402313ef197e595b9363c6847d859de3022f1fab91e916eeaeeaa27f`，API20352、parent58268，健康/就绪正常，配置/模型发布不变。`attachment-final-context-verifier-joint.xml` 单批169项通过；不新增合同字段、用途、预算或开关。

前次XLSX08 `fddcc31e-4460-44a8-b0da-5ee90d71d065` 的partial保留；DOCX08被自动审批拒绝、未执行，不计请求。随后用户明确允许的4次请求依次为：诊断022844Z `53329fa0-e2cf-455d-9746-4d03238af236`、诊断023227Z `a12617f0-59ee-4779-bd75-c01eccfa41d2`、正常浏览器XLSX09 `f5d0d6c6-2f8a-4080-b915-e2ac464c4dfb`、DOCX09 `33c8abba-7f56-411d-b28d-b04ff5da8686`，均已执行。每条完整trace均独立去重为10次模型调用＝路由1+分析9；诊断summary9只覆盖complete，原证据不改。诊断与浏览器不能拼接为一次通过；后两者均partial，当前缺口见顶部。

截至12:03，workflow为17份result、15次有效浏览器请求、2个原件任务；4次有效ASGI诊断与1次初始化失败另列，首次共享两次超时另列。当时追加2次授权未答；用户后续明确批准并已执行，最新事实见下段。

历史概况折叠是既有呈现行为、非数据丢失。MessageBubble的partial头部误显示完成已最小修复并Vite热加载，文件SHA256 `cd62bea2dec90d272f37ad0c0130b999eadafe1bd267710158a5ec34397da9a7`；API未再重启。`history-outcome-green.xml` 74项通过，独立于169后端；`history-ui-final-05/result.json` 两条历史显示“部分交付”、概况展开可见，POST聊天阻断、0模型请求、logout200。前四次脚本定位/误拦失败保留，不视为产品回归或已完成模型调用。未完整修好、未结项，不建立下一轮任务。

追加2次最终记录：诊断041114Z `000c3356-e50f-44db-b72f-e80e75c40d86` 实际11次模型调用＝路由1+complete10，原summary10不改；9次核验的61段原文/顺序/ID范围正确，未发现新交接缺陷，但获支持结论仍有任务分类歧义，supported不代表正确。最后浏览器XLSX10 `75ea72d1-735e-434d-a413-b70f47e136e2` 为10次调用＝路由1+分析9，仍partial、结论“—”，不能拼接诊断结果冒充通过。最终workflow18保存/16有效/2原件，诊断5有效+1初始化失败另列；有限6请求全部用完，无新增API源码或重启。技术补丁已加载，整体用户收尾未通过，暂无有证据的新补丁；停止追加模型、诊断或下一任务。

12:34本地补充：verifier别名在源排序前按canonical hash分配及文件rawref导致同内容重传的非语义输入变化，已做私有稳定性最小修补（文件hash `96fa2d5abe81a8bef594596da8ec5160dd8d9cebc01ebf353c736045f07cbf4c`）。2例红测、41项绿测、184项联合回归与独立复核仅证明可信单源同内容prompt字节一致、正式ID各自回填，不证明模型语义成功；无新模型。artifact10冻结source `ca6ff78694100a91ecbceeb78781b3fb96a769871a1f343bc6c4b421d5e7591c` 含41路径变化及其他Office待审/另排共享启用内容，故未prepare/重启/加载。`not-loaded.json`、`read-only-current.json` 确认API仍20352/parent58268/sourcee3d2且ready；新补丁待协调加载，不建立新任务或扩展验收。

### 续修后的实际加载与内容审查（2026-10-26 13:44）

proposer同类rawref遗漏已补齐（strategy `9bbc033a…`）；verifier稳定性184、proposer最终170、pending-office-off兼容53、历史UI74为各批独立证据，不累加。artifact11实际加载source `aba9b0ed049ca773ea2db11970b5bf47c4ab47d646090baaa8189989d3bb1546`，API6724、parent59356、health/ready正常；正常停止旧进程一次，非runtime并行漂移明示记录，生产源码漂移仍阻断。InstructionSkills、OfficeTrialAcceptance、OfficeNaturalLanguagePlan的三个process覆盖明确false，根`.env`三项true不改，新Office功能不启用。

XLSX11初次被自动审批拒绝未执行；随后用户仅批准一次正常浏览器验收，已用完。request `d9b8c268-124e-4c22-896e-d5ebbfbafeb3`，原件19191字节/hash `ec02452d…`一致，chat1/HTTP200/grant0/mock0，完整请求10次模型调用＝路由1+分析9，formalpartial/1项NOT_ENTAILED。两个summary、3finding、2action及刷新四部分/“部分交付”保留。

`workflow-xlsx-11/semantic-review.json` 独立确认内容未全通过：错误在M45/L49、备注K45/K49为空；L29/L30/M29为公式缓存，不能认定日期；桌面/接待20小时对总80小时不支持“主要桌面”；本职/非本职AI及负荷评价需限定。原result和截图不改，非空展示或supported不等于内容正确。workflow19保存/17有效/2原件，诊断仍5有效+1初始化失败另列；Word未新复验。技术补丁已加载、展示恢复，但整体未完整结项，不追加模型、诊断或新任务。
