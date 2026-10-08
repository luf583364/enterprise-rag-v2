# 单目的、多目的与依赖任务路由修补执行计划

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.
> 本环境未提供上述命名空间的技能；实际执行使用已安装的 `executing-plans` 技能，找不到时按本清单逐项执行，不下载未知技能。后续已由所有者授权按本清单分批实施。

**Goal:** 准确识别一个请求中的多个用户意图：日常重点是 2～3 个意图，也要正确区分单目的多对象、多个独立目的和有依赖的任务。逐目标解析条件、授权和绑定能力，生成可核对的执行计划；8～10 个目的只用于极端输入的容量与隔离检查。

**Architecture:** 延续 `Query Routing → Execution → Evidence → Analysis → Delivery` 五层主链。扩展已有 UnderstandingCandidate、RoutePlan、授权契约与 ExecutionPlan，不新增旁路编排器。路由描述用户目的及语义依赖；Execution 选择工具、绑定前序结果、调度执行；下游按目标关联结果。

**Tech Stack:** Python / FastAPI / Pydantic / pytest；需要前端展示时使用现有 Vue / TypeScript / Vitest。模型供应商通过现有接口接入。

---

## 0. 执行约束与目标边界

- **2026-09-30 最新本地启用授权与状态（优先于下方历史记录）**：所有者明确要求“把 P6 剩下的待验收能力全部做完，然后打开 9 个开关”。三个子 agent 复核知识/目录/全文、订单、报告及部分交付主链，未发现已批准首版范围内的未接线能力。根 `.env` 九个 P6 开关及 local YAML 已设 `true`，代码、`.env.example` 和 example YAML 默认仍 `false`。真实启动发现独立续接密钥缺失；确认本地原上下文/checkpoint 表均为空后，仅在 `.env` 生成独立 AES-256 密钥（不输出值、不替换登录或模型凭据），原 Uvicorn dotenv 载入，不绕过启动守卫。原 `app.main` 入口也补上同一 dotenv 载入，部署进程环境优先。API 已重启，5100 healthz/readyz 200；5173/login 200；未登录身份/模型 availability 仍401。数据库已为0054，审核记录及报告制品各0行。
- **订单未批准候选隔离**：本地 `governed_query.catalog: []` 经原 loader 整体覆盖 example 的四项候选；九旗启用不构成 SQL/字段业务批准。原 DbService 缺目录明确拒绝，禁止回填示例，不执行真实 SQL。该隔离也使旧单目标订单/运单/司机查询暂不可用；独立 analytics 不受此清单影响。业务审核后仅加入批准项并重启。
- **当前完成口径**：已批准首版的实现与配置可供本地试用；P6 真实验收门禁仍未通过。没有真实发布审核日期/主题、经批准目录的真实 SQL、原登录会话下模型调用及混合业务对话证据，不将它们标为完成。历史比较、真实产品导出及 PDF/DOCX 全文仍按既有批准边界不可用。开关回退为 `false` 并重启 API；本地试用授权不扩大生产流量，不运行 A/B/全量回归，不提交、推送或打 tag。
- **本批定向验证**：配置/订单隔离9、报告配置5、全文/日期镜像2、路由/执行镜像与关闭4、原启动dotenv2，共22个不同小范围用例通过；不与历史子集累加。受影响十个Python文件Ruff、九旗/安全默认/中文注释/配置镜像及真实loader空目录检查通过；启动HTTP属于本地就绪证明，未调用真实模型或Oracle，详见[P6最新审计](../reports/2026-09-30-p6-completion-audit.md)。

- **2026-09-30 所有者真实验收输入确认**：所有者提供的环境快照仍描述 API 未启动 / DB0052；本轮再次只读复核实际 5100 的 health / healthz / readyz 均200、DB0054、日期审核表存在且0记录，日期与两目标开关false。真实业务日期仍没有，不得替填。四个 `sales_order_detail` / `express_order_detail` / `express_by_sales_order` / `express_by_driver` 只为配置候选，两个 Oracle 槽位虽只读 / enabled，但尚未业务审核与真实 SQL 验收，不得计为正式批准或在本轮执行 SQL。所有者不提供密码 / Cookie / APIkey / token，后续仅可定位 session_id；session_id 不是认证证明，须经原登录浏览器的会话 / 网络绑定验证，不申请凭据文件或改造无凭据旁路。

- **2026-09-30 正式本地启动推进（优先于下方 API 不可用记录）**：发现并修复 `init_db` 的 required revision 仍为 0053、Alembic head 已为 0054 的实际缺陷；既有 head 检查先失败，修复后启动 / 迁移三文件六项定向通过。空库 upgrade head 后原 `init_db` 成功，人工 stamp 的不完整 baseline 仍拒绝；新报告不可变 / 防破坏 downgrade 保留。用原 `app.prepare_database` 对本地 dev SQLite 执行备份、预演及 0052→0054；备份为 `data/backups/startup/app-20260930T043045449066Z.db`，新旧 integrity / FK 检查通过，旧表行数变化为空，两张新表均零行。原 API factory 在 5100 启动（无定时报表 worker），`/health` 和 `/readyz` 实际 200；原 Vite 在 5173 运行，`/api/auth/me` 及 model availability 未登录均 401。九个 P6 开关保持 false，未录业务日期、发布资料、执行模型 / Oracle 或切流。现需原账号登录 / 安全本地测试会话及审核日期，已请求输入；P6 仍未完成。

- **真实模型就绪进一步核实**：本机原 API 5100 当前仍不可用。子 agent 使用原 `SQLiteModelAccessStore` 与强制 SQLite `mode=ro` 核对：活跃模型 Release 已存在，已发布版本 6、激活修订 5；模型调用 0。独立探针的 scope-required 只能说明脚本缺请求授权，不代表模型配置缺失或服务不可用。下一步须沿原认证 availability、自有 Session 绑定、Chat / ModelRequestRuntime / authorize_call 获取真实请求证明；环境 / 会话与真实发布资料 / QueryCatalog 输入已向所有者请求。未改控制面或 P6 开关，具体安全投影见 [模型就绪记录](../reports/2026-09-30-p6-model-understanding-readiness.md)。

- **2026-09-30 HTTP 与未映射原因补齐（最新）**：原 `create_app` 经真实 `/api/auth/login`、HttpOnly Cookie、Session capability guard，在同一临时 SQLite 上连接真实 IdentityStore/RoleStore/资源授权/current checker/ReportStore/outbox；原 issuer 以该会话身份重新构造完整 Route/Grant/Compilation/Executor/Evidence/Analysis/Composite。新报告 HTTP 专项 **11 项通过**，覆盖三个成功入口与安全头/字节/审计、匿名/API-key 拒绝、非本人及管理员隔离、旧会话撤销而新登录仍有效、真实角色/资源撤销、原 Grant 过期后当前授权、关闭与审计缺失。补默认 fixture 兼容 **3 项通过**（其中 1 项重叠）。这是 ASGI HTTP 依赖链证据，订单仍为合成 InMemory 数据，registry/runtime 邻接仍为 fake；不是部署、真实 Oracle 或模型验收。
- **未映射原因保真**：共享 Delivery 安全原因渲染保留 `CANCELLED_BY_USER` 与 `SEMANTIC_UNCERTAIN`，不能统一称能力未就绪；混合订单 enabled/disabled 专项 **2 项通过**，五文件相邻 **27 项通过**（含该 2 项及旧用例，不能累加）。取消/不明确需求没有执行或借用 Citation。隔离 headless Edge 已通过原 MessageBubble、实际 HTTP 登录 Cookie、HTML 预览/下载及安全拒绝六组检查；下载哈希匹配 canonical HTML，外部请求 0。订单数据仍合成，模型/Oracle 调用 0，9 开关仍 false，未启动生产服务；证据与边界见完成审计的最新浏览器段落。

- **2026-09-30 终态收尾增量（最新）**：阶段失败仍说明每个原 requirement；多个报告共享 10 秒预算，耗尽后的每份报告保留明确 timeout，无制品能力而依赖已完成则说明能力未就绪。P6 普通 query 日志不保存原问题/答案预览，阶段异常不写 provider 私有 traceback。聊天已用原 Vue 安全渲染链展示严格白名单的 HTML 预览/下载链接。全未映射需求沿已有原生 V3 reject 保留原片段，不签发 Grant、不调用执行器；专项 **9 项通过**：1/2/8 目的、原生 V3 序列化、正式 Chat、关闭回退及 envelope/span/依赖篡改拒绝，SQL/业务/执行/Grant 签发均禁止调用。
- **本批定向验证**：正式 Chat/报告/容量/阶段终态/知识续接/订单访问六文件 **51 项通过**；理解/路由入口/路由组合/共享条件与目标隔离四文件 **57 项通过**；报告保存与未调度依赖两文件 **15 项通过**；前端三文件 **7 项通过**及 `vue-tsc --noEmit` 通过。受影响子集有重叠，不累加；最终专项及缺口见 [P6 完成审计](../reports/2026-09-30-p6-completion-audit.md)。该批无真实模型、真实 SQL 或浏览器通过记录；后续隔离浏览器六组已通过，详见最新记录。
- **实际入口仍缺**：核对原开发启动器使用 API 5100，本批 `http://127.0.0.1:5100/health` 只得到 `URLError`，不能只按旧 8000/8001 判断；模型探针缺原签发 scope，真实调用为 0。9 个相关 `.env` 开关均 false。未启动/重启生产服务、真实库迁移、启用、切流、提交、推送或 tag；临时测试 API 仅用于隔离浏览器，P6 不结案。

- **2026-09-30 本轮最终增量（优先于下方较早记录）**：原知识 membership 回执 checkpoint V2、Evidence 准入 V4 与正式聊天续接已接通，原检索时间保留，当前 Grant/Release/日期/主题重核，旧 V1 缺证明不补造。目录、全文、订单按当前实例 Grant 由原执行器实际重执行。所有者批准的通用 HTML 制品已接原 ReportService/Store、独立 Alembic 0054、原子保存和当前权限/审计；保存成功才标报告完成，其他目标独立交付。下载重核当前角色、资源、运行配置/字段政策与活跃 Release；仅 HTML，不造业务时点或销售模板。
- **本轮定向证据**：知识 Evidence 新 9 项、正式聊天续接 3 项、Execution/store 49 项、Evidence/runtime 35 项、报告/续接/迁移三文件 18 项、报告聊天/API 4 项、配置/旧报告/8–10 容量 17 项通过；子集有重叠，不相加。全部为合成/fake/临时 SQLite，非真实模型、真实数据库或浏览器验收。新 `FF_V2_MULTI_GOAL_REPORT_ARTIFACT_V1` 与其余相关开关均 false，部署需既有迁移流程和 API 重启，关闭开关重启回退。无真实库迁移、切流、提交、推送或 tag。
- **P6 整体门禁未通过，不宣称完成**：已批准的首版代码范围已接线；最新制度/历史比较与真实产品导出按所有者规则澄清或明确未就绪。真实日期录入、真实资料事实回答、模型小样本与浏览器仍待验收；本轮探测本机 8000/8001 无 API 服务，11434 模型探测超时，不把这些缺口伪装为通过。

- **2026-09-30 较早增量（历史，已被本轮最终增量取代）**：目录、知识事实、受限指定文档全文和受治理订单已在默认关闭的原聊天主链接线；保留完整 RoutePlan/Grant 和原序号，目录元数据无公开引用，事实只用自身 Citation。Evidence View V3/V4、Analysis Request V3/V4、Analysis Batch V2 与 Delivery Request/Projection V2 保留独立失败、不可执行和 `unmapped` 需求，不伪造 Goal ID。目录 V2 只允许普通失败部分交付，并精确绑定原执行批次；授权/来源/日期/主题准入失败仍拒绝事实。最终组合交付的四文件 **19 项通过**（包含目录混合、全文与原执行器 fresh V2、订单依赖报告聊天；受影响子集有重叠，不相加）。订单相邻五文件此前 **111 项通过**、订单单文件补测 **26 项通过**，均为 fake/SQLite，无真实模型、真实数据库或浏览器验收。**P6 未完成**：普通知识片段原证明续接正在补齐；报告当前只聚合已核验章节，尚无持久制品；8/10 真实受控专项未验收。所有相关开关保持关闭。
- **2026-09-30 新确认**：所有者批准独立不可变 `release-document-review.v2` 审核清单，锚定核心 Release 的 `manifest_hash`，逐文档封存 revision/content_hash、业务生效日期、审核人/审核时间及受审主题；不改变核心 Release 语义。该设计选择不再待审，真实库未迁移、未录入可信日期的文档仍 `DOCUMENT_BUSINESS_DATE_UNKNOWN`。
- **2026-09-30 知识续接批准**：所有者批准新 checkpoint V2 保存真实原 membership 回执及准入 V4 的原结果/回执/当前 Grant 闭包；原检索时间不改写，当前日期/主题重读，旧 V1 缺证明不迁移或补造。订单、目录和全文须在当前 Grant 下实际执行，不能借旧当前结果代替。实现正在进行，不以批准代替验证。
- **2026-09-30 全文增量批准**：所有者批准沿原五层链新增版本化 revision-blob 全文载荷/准入证明，精确绑定当前 ACL、活跃 Release、revision/content_hash；首批仅 TXT/Markdown 严格完整解码，PDF/DOCX 未具备完整性证明时明确不可执行。该批准不改变历史版本授权或核心 Release 语义，不等于批准启用。

- **2026-09-28 最新执行口径（优先于下文历史验证安排）**：先让功能在正式对话入口跑通；本轮不新增 A/B、对比试验、质量排行榜或实验报告，不等待对比实验门禁。只做排错必需的受影响模块检查和权限／证据／引用安全检查，然后小样本真实对话、逐步修复实际问题。所有者允许本地对话试用，不等于扩大生产流量或跳过安全边界。保留历史记录，不把旧实验工作重复实施。
- 历史状态（以本节顶部最新状态为准）：**P4→P5 的 v3/v4 正式代码交接已接通；P5 逐实例编译、同一执行器调度、知识检索适配及加密完成结果续接已接入默认关闭的聊天路径。P6a 的单文档候选入站、准入和保守治理已实现；“同一 Goal 多份精确文档”已落地初始请求逐对象授权、内部 V2 RoutePlan、请求内工具精确配对、逐候选 V2 Evidence 证明及逐对象 Coverage。P6b 的单文档 V1 Execution→Evidence→Analysis→Delivery→旧聊天事件接线已做定向验证，但真实候选业务时效仍为 unknown，故线上只会安全拒绝事实回答；有可信时效的成功路径仅以合成夹具验证。正式聊天尚未选择 V2 多文档模式，执行仍在工具绑定前显式阻断；V4 逐对象缺项续接后置。公司、产品及一般主题仍无可信关联，普通独立失败的部分交付入口、V2 续接的原证明尚未完成。旧 Evidence/Analysis/Delivery 公共接口不变；P6 整体及 P7 在线验证未完成。** 本文件不表示多目标完整回答已上线；下文历史记录按日期解释，不以旧状态覆盖本行。
- **2026-09-29 当前状态补充**：上行“普通独立失败的部分交付入口尚未完成”已被本日 P6b 第三步取代；受限 V1 知识 Goal 路径已接原聊天，但真实来源业务时效仍 `unknown`，默认开关关闭，尚无在线质量或性能验收。其余缺口保持不变。
- **2026-09-29 后续接线补充**：下文 P6a 完整多文档小批次已让显式选择多份文档且同一知识 Goal 有多个原文对象的请求选择 V2 逐对象授权，经原执行器、V2 Evidence 治理和原聊天交付；上行“正式聊天尚未选择 V2 多文档模式／执行仍阻断”仅为此前状态。缺项续接、未选定文档的普通多主题、真实业务时效与默认流量仍未放行。
- 用户已明确暂停安装：**本计划不安装 Laya/Jev，不下载模型，不替换当前模型，不自动切换生产流量。** 未来模型接入必须满足同一任务理解契约，不能以分类标签替代完整目标清单。
- 用户明确要求：**只做受影响模块的定向测试和少量真实模型验证，不运行全仓 pytest、全仓 Vitest 或全量业务回归。** 路由相关数据隔离、授权、回退测试属于必要的小范围验证，不得省略。
- 此次先解决理解与路由保真，不重写分析算法、不全面改版答案 UI、不重新开发调度器。
- 本计划不把“任意意图都可执行”作为承诺。完整识别与可执行能力是两个维度；尚无能力的目的必须被保留并明确说明。
- **2026-09-28 所有者语义澄清**：正常用户通常提出 2～3 个意图，产品成败先看这些请求是否准确识别、无遗漏、无误拆误并，并正确保留各自对象、条件、依赖及不能执行的需求。一个意图涉及多个对象不自动拆成多个 Goal；只有各自具备独立完成条件时才拆开。8～10 个目的属于极端输入压力样本，检查数量上升时不丢失或串用目标，不作为日常目标数量、模型应输出数量或默认性能基线。
- 保留现有 32 个候选/目标的结构上限。超限明确报错或请求分批，不静默截断；32 的字段上限不代表已经验证了 32 目标运行能力。
- 当前工作区有大量未提交改动。不得 reset、清理、覆盖、批量暂存、自动提交全部或推送。实施前记录基线。仅在明确纳入当前未提交基线的短期分支/工作区实施，不能直接从旧 HEAD 新建干净 worktree 后误认为那是当前系统。
- 本计划含跨 Query Routing、Execution 及结果契约的变更，受根目录 AGENTS.md 约束：**先完成 P1 的具体 ADR/契约草案供所有者审核；未审核不得自行修改跨层契约或切换流量。** 此处是仓库明确的边界，不是要求每个局部步骤反复确认。
- 按 P0→P1→P2…推进。新对话应检查已完成项，只接续未完成部分。

## 1. 已确认的用户语义

### 2026-09-28 当前功能接线记录

#### 2026-09-29 P6a 逐对象缺项续接审计与待审合同

- 只读核对 V4 PendingState、逐 Goal 文档证明、`RouteClarificationService`、原加密上下文、SQLite 版本分发和 RoutePlan 来源验真。V4 的已确认身份数必须等于已绑定知识 Goal 数（每 Goal 一份），最多 5 次追问；V2 逐对象授权当前缺项异常只有 candidate ID。原 V3 RoutePlan 还要求对象显示名等于原理解标签，回复补全名称后不能靠替换标签继续验真。直接复用 V4 或请求级文档并集均不安全。
- 在原 API 契约和 ADR 提交**待审核** V5 最小方案：沿用原 PendingStore、AES-GCM 原上下文、令牌/CAS/TTL 和当前请求重新授权；新状态按 `Goal+subject` 封存身份摘要，单次只问一个对象，每轮重核全部已确认对象的 ACL/活跃 Release；原文对象与当前回复分别保留可核对来源，全部对象确认后才给当前 request_id 签实例 Grant/RoutePlan。建议最多 16 轮，仍受原期限限制；旧 V1～V4 精确读取且不迁移。未经所有者批准不改跨层 DTO、运行代码或流量。
- 现有 V4 文档状态/澄清/加密原上下文相邻基线 **48 passed（136.70 秒，退出码 0）**；这只验证旧路径，不能证明拟议 V5。无运行代码、配置、数据库或 SSE 修改，两个多目标开关继续 `false`；无真实模型、在线性能/质量验收、提交、推送或 tag。P6a/P6 门禁仍未完成。

#### 2026-09-29 P6a V5 逐对象待澄清状态与加密存储（内部第一步）

- 所有者以“继续”批准前述 V5 方案。本批修改 `domain/query_routing/pending_state.py`、`infrastructure/persistence/{sqlite_pending_route_store.py,pending_original_goal_context_cipher.py}`，新增 `tests/test_multi_goal_document_state_v5.py`，同步 API 契约与 ADR。逐对象状态校验 Goal/Requirement/Candidate/subject 顺序及首个缺项，沿用 V4 域分隔身份摘要、上界封印、TTL 和现有加密原上下文；V5 创建必须同事务保存受审计密文，封印时与原候选对象身份核对。SQLite 精确版本读取，旧 V4 续接不消费 V5，跨 V4/V5 迁移拒绝。
- 验证：V4 状态、原加密上下文和 V5 新测试相邻集 **41 passed（172.21 秒，退出码 0）**；补上版本迁移拒绝与“剩余追问轮数不得少于未确认对象数”检查后，V5 单文件 **4 passed（36.36 秒，退出码 0）**。前 3 项与 41 项重叠，不相加宣称 45 个不同用例。受影响 Python Ruff 检查通过。测试中一次夹具复用同一临时会话引发 open-state 冲突，隔离夹具后 4 项全绿；这不是产品代码故障。
- 状态：**仅完成不可执行的状态/存储底座**。尚未由当前 ACL/活跃 Release 生成逐对象非执行授权证明，未从正式入口打开 V5、未进行令牌回复/CAS/来源验真或签发 RoutePlan。旧 V1～V4、聊天/SSE/前端、`.env` 和两个默认关闭开关不变；没有真实模型、在线回答或性能/质量结论，也未全量回归、提交、推送或打 tag。下一批先在现有授权服务形成原资源上界内的逐对象缺项证明，再接初始 V5 打开；不得将本批解释为缺项澄清已上线。

#### 2026-09-29 P6a V5 初始授权证明与状态打开（内部第二步）

- 修改 `domain/agent_run/resolver.py`、`application/{authorized_scope_service,route_clarification_service}.py`，新增 `tests/test_multi_goal_document_subject_open_v5.py`，同步 API 契约和 ADR。完整 V2 请求与 V5 缺项证明复用同一原文完整名称/跨度/唯一性/实时可用性谓词；旧完整请求仍返回 V2 决定。缺项时在原授权服务同一 ACL 快照先验完整上界和所有 Goal 局部权限，再读受限活跃 Release；已确认对象必须落在对应 Goal 的 KB/document/source 权限内。仅产生非执行 `goal-document-subject-clarification-proof.v1`，不产生实例 Grant。
- 显式内部 `open_document_subjects_v5()` 核对证明的请求、actor/session、授权修订、Release 和原资源选择，按首个未确认对象建立 V5 状态与现有加密原上下文同事务保存；没有聊天调用者。权限拒绝时目录零读取、状态零写入；原 V4/旧完整 V2 路径不变。缺项证明不含标题/正文，状态仍只有身份摘要和原请求已选资源字段。
- 验证：旧逐文档授权、精确匹配、V4/V5 状态和新初始入口相邻集 **63 passed（146.82 秒，退出码 0）**；补充“先缺第一对象、第二对象可确认”及完整请求继续返回 V2 的用例后，新文件单独 **5 passed（9.85 秒，退出码 0）**，与 63 项有重叠，不相加宣称不同用例数；受影响 Python Ruff 通过。均为 fake/SQLite，不代表真实模型/目录或在线时延/质量。两个多目标开关仍 `false`；不新增运行配置、SSE、前端、全量回归或流量切换，未提交/推送/tag。
- 下一步：把 V5 令牌追问与加密原上下文在同次可信调用中恢复，按当前 request_id 重新授权旧资源上界、当前 Release 和全部已确认对象，再核对锁定对象的回复来源；这些完成前不做 CAS、最终 RoutePlan 或聊天接线，`PER_GOAL_DOCUMENT_SUBJECTS_UNRESOLVED` 仍不可执行。

#### 2026-09-29 P6a V5 令牌续接与原来源重新核验（内部第三步）

- `RouteClarificationService` 已复用精确版本的令牌读取，令牌通过后从现有受审计的加密存储恢复原语义上下文；新 request_id 不得等于原请求或旧状态请求。`AuthorizedScopeService` 在当前 ACL／活跃 Release 快照下重新核验原资源上界、Goal 依赖和每一个已确认的 `(Goal, subject, KB, document, revision, content hash, name)`，仅返回不可执行的 V5 来源证明。V4 旧路径和公共接口不变。
- V4 状态／原上下文／授权复核与 V5 相邻定向集 **58 passed（256.14 秒，退出码 0）**；新增 V5 文件单独 **5 passed（10.42 秒）**，两组重叠，不相加。均为本地 fake／SQLite，不代表在线时延或模型质量。
- 所有者确认业务时效仅接受与当前文档 revision、活跃 Release 明确绑定的生效日期；缺日期继续拒绝事实回答，不引入“静态资料”例外。当前 `DocumentRevision`／活跃目录身份没有该字段，不能以上传日、检索日或文件名猜测替代。V5 仍缺当前请求 Grant、锁定回复来源、CAS、最终 RoutePlan 和正式聊天接线；P6 门禁未完成，两个开关仍为 `false`，未切流、提交、推送或打 tag。

#### 2026-09-29 P6a V5 锁定对象回复预检（内部第四步）

- 先以原请求身份重核不可执行来源，再以本轮 request_id 在原资源上界内重新走同一 ACL／活跃 Release 路径；只对状态锁定的首个缺项 subject 进行精确完整名称匹配，同 Goal 已确认文档不得重复占用。结果包含原状态 hash、本轮 request_id／完整 QueryEnvelope hash、锁定 Goal/subject、回复文本 hash、本轮非执行上界 ref 与知识快照 hash；缺失或歧义保留为未匹配，不推进状态。本轮上界不是逐实例执行 Grant，亦未生成最终 RoutePlan，不能作为执行许可。
- V5 单文件 **5 passed（9.62 秒）**；V4 文档重核与 V5 相邻集 **20 passed（69.71 秒）**，集合重叠。受影响 Python Ruff 通过。旧 V4 接口未变；未运行真实模型、在线请求或全量回归，两个开关仍 `false`，无流量切换或提交。

#### 2026-09-29 P6a V5 多轮 CAS 与回复来源（内部第五步）

- 修改 `domain/query_routing/pending_state.py`、`application/route_clarification_service.py`，扩展既有 V5 定向测试。已验证且仍有下一缺项的回复通过原 PendingStore CAS 推进；新状态只保存 subject 文档身份摘要与当前回复 request/envelope/query hash、原状态 ID 和新令牌，原文仍在原受审计加密上下文。缺失/歧义和最后一项在最终实例 Grant／RoutePlan 未接齐前不写状态；旧令牌不能续接新状态。
- `test_multi_goal_document_subject_open_v5.py` **6 passed（9.52 秒）**；相邻 V5 状态／加密原上下文／新入口 **24 passed（84.57 秒）**；补强成功轮次来源不变量后，V5 状态＋新入口 **10 passed（29.98 秒）**。各集合重叠，不相加。Ruff 通过。第一次定向验证因夹具时钟晚于测试授权有效期失败，改用同一授权有效期内的夹具时刻后通过；一次状态测试因新不变量抢在原剩余轮数错误前报错，调整校验顺序后通过。未运行在线模型、全量回归或真实流量。
- 尚未完成最后一项的当前逐实例 Grant、回复来源参与的最终 RoutePlan 验真、正式聊天入口以及真实业务生效日期与一般主题关联；P6 不勾选。两个多目标开关仍 `false`，无提交、推送或 tag。

#### 2026-09-29 P6a V5 最后一项实例授权（内部第六步）

- 修改原 `AuthorizedScopeService` 与既有 V5 定向测试：最终回复必须是唯一剩余对象且其它确定性缺项已消除；原上下文与当前 request_id 分别经 ACL/活跃 Release 复核后，复用 V2 逐对象 Grant 构造签当前 `AuthorizedScopeGrantV3`。回执携带逐对象本轮授权快照验证过的临时文档名及原状态／当前请求 hash；名称不写入 PendingState。已确认文档名称或 revision 变化、非最终回复均拒绝。修复授权核心此前变量遮蔽：旧 `identity` 授权字段映射曾被回复重复校验的赋值表达式覆盖，仅在首次走到 V5 最终 V2 Grant 构造时暴露；改为独立变量后定向测试通过。
- 新入口单文件 **6 passed（9.40 秒）**；V2/V4 授权与 V5 相邻定向集 **41 passed（44.17 秒）**，集合重叠；Ruff 通过。尚无 `route-plan.v5`／最终 handoff 验真，回执不交执行器；两个开关 `false`，无线上模型／流量／全量回归或提交。跨 Routing→Execution 的最小版本合同已写入 API/ADR，待所有者审核，不能靠新 Grant 直接执行。

#### 2026-09-29 P6a 完整多文档请求的原链接线（本批最新）

- 仅在请求显式选择两份以上文档、且同一 `knowledge.question_answer` Goal 有两个以上对象时，原 `RoutePlanService` 选择已实现的 `authorize_goal_document_subjects_v2()`；授权仍用同一 ACL/活跃 Release 快照、原文完整名称精确匹配、逐 `(KB, document)` 子集和 V2 RoutePlan 验真。缺名、同名歧义返回不可执行的 `PER_GOAL_DOCUMENT_SUBJECTS_UNRESOLVED`，不进入旧 V4 单文档续接；未选文档的普通多主题问题不借此推断文档身份。
- 原 `CurrentOrchestrationRuntime` 移除已经过时的 V2 执行总阻断，仍由原编译器、同一个 `PlanExecutor`、请求内 `GoalKnowledgeSearchTool` 的成对过滤、membership 收据和 `GoalDocumentAdmissionContextV2` 逐候选准入；原聊天分支继续做去重、冲突、逐对象 Coverage、Analysis 和 Delivery，不直接展示工具正文。真实 `unknown` 业务时效仍拒绝事实交付；合成 `known` 仅证明完整链的合同可通，不代表真实来源合格。
- 修改 `application/{route_plan_service,current_orchestration_runtime}.py`，扩充既有 `test_multi_goal_route_entry_v1.py`、`test_multi_goal_runtime_handoff.py`；未新增 DTO、开关、SSE、前端、数据库或第二编排器。路由/执行/文档授权/RoutePlan/准入相邻定向集 **80 passed（118.96 秒，退出码 0）**，受影响 Python Ruff 通过；未跑全量回归或真实模型/浏览器小样本。两个 `.env` 多目标开关仍 `false`，无重启、切流、提交、推送或 tag。P6a/P6 整体仍未完成，后续须处理可信业务时效、V2 缺项续接和一般主题。
- 上述 80 项后，将合成时效的聊天成功夹具改为从原 `RoutePlanService.plan()` 正式入口生成 handoff，再跑两份受影响入口/聊天测试文件 **36 passed（75.50 秒，退出码 0）**；Ruff 复查通过。此为同一批的后续验证，不与 80 项相加宣称不同用例数量。

#### 2026-09-29 P6b 真实文档业务时效断点审计（待所有者确认）

- 只读追踪 `documents.py` 上传校验 → `ProductKnowledgeMetadata`/chunk metadata → Retrieval `EvidenceItem` → `DocumentExcerpt` → `build_goal_document_admission_context` → Evidence freshness/Coverage。当前只有产品知识元数据要求 `event_date` 或 `effective_date`；普通文档未被要求填写。活跃 Release 的文档清单绑定 revision/content hash，但不封存业务日期；`EvidenceItem` 和 `DocumentExcerpt` 不携带业务日期。Goal 准入因此明确写入 `DOCUMENT_BUSINESS_DATE_UNKNOWN`，不是日期解析遗漏。
- 现有 `document_date_from_metadata` 的文件名日期回退仅服务检索时间过滤，不能当 Evidence 的业务时效证明；上传、检索、Release 创建时间也不是生效日期。`event_date` 表示事件发生日，不能无业务口径地等同当前有效日。现有 freshness policy 对未知文档只给带限制准入，Coverage 不计已覆盖，事实回答安全拒绝；不得为了跑通聊天而改成 `known` 或 `not_applicable`。
- 待审核的最小修复口径：仅当受信源明确提供日期语义、且该字段绑定到当前 document revision/活跃 Release 并经 Execution→Evidence 合同完整传递时，才考虑设置 `known`；没有证明的来源继续 `unknown`。须由所有者确定 `effective_date`、`event_date` 与不依赖日期的静态资料各自可否支持事实回答，以及过期/撤销判定；确认后在原 ADR/API 合同落地，不改旧 Evidence/Analysis/Delivery 公共接口。
- 验证：`test_evidence_freshness_v1.py`、`test_evidence_coverage_v1.py`、`test_goal_admission_context.py` 定向集 **29 passed（21.82 秒，退出码 0）**；本批无运行代码、配置或流量修改，无真实模型/在线耗时/质量结论。P6b/P6 门禁未通过，两个多目标开关维持关闭；未提交、推送或打 tag。

#### 2026-09-29 P6b 受限部分交付第三步：原聊天分支接线（最新）

- 修改原 `apps/api/app/application/chat_service.py` 多目标分支、`goal_delivery_projection.py` 安全原因渲染和既有 `test_multi_goal_runtime_handoff.py`，同步本计划、ADR、API 契约和操作手册。原五层顺序不变：V1 执行结果→原 Evidence 准入/治理；只有完整映射、无依赖的知识 Goal 出现普通失败且其余目标已覆盖时，才进入前两步封印的 V2 Evidence→Analysis→Delivery；其它情形保留原整体证据拒绝或无事实安全说明。V2 视图和状态仍由 Evidence 重新核对，聊天不直接拼接工具结果或 Citation。
- 原 Delivery 渲染器补齐固定安全原因：普通执行失败、取消、超时分别说明，不输出工具原始错误或正文；未另建聊天文本拼接器。
- 本地合成可信来源时效的两 Goal 聊天定向夹具已验证：失败目标无事实与引用，独立成功目标只输出已核验 Claim 和原 Evidence-owned Citation；将同一夹具改回真实 `unknown` 时效则仍在 Evidence 阶段拒绝。旧完整 V1 路径、公开 SSE 字段与两个默认关闭开关不变。本步没有真实模型/浏览器在线 Trace、耗时或质量结论，也不放行多文档 V2、跨轮续接、普通主题或更多能力。
- 定向 `test_multi_goal_runtime_handoff.py`、`test_goal_admission_context.py`、`test_chat_api.py`、`test_route_plan_cutover.py` **63 passed（87.59 秒，退出码 0）**；受影响 Python Ruff 通过。未运行全量回归、真实模型、数据库迁移、重启、切流、提交／推送／tag。
- 安全原因渲染补丁后重跑新聊天双分支及 Goal Evidence/Analysis/Delivery 相邻文件 **9 passed（21.27 秒，退出码 0）**；上行 63 项为补丁前结果，不能冒充补丁后全组重跑。
- 同一补丁后再跑旧 Delivery v1/v2 合同与 Chat API **29 passed（27.94 秒，退出码 0）**；两组相互独立。最终受影响 Python Ruff、定向空白检查通过（操作手册仅有既存 CRLF 提示），两只多目标开关实查 `false`。

#### 2026-09-29 P6b 受限部分交付第二步：Analysis／Delivery 内部交接

- 修改 `apps/api/app/domain/agent_run/goal_analysis_request.py`、`apps/api/app/application/{goal_analysis_handoff,goal_document_analysis,knowledge_semantic_analysis,goal_delivery_projection}.py`，扩展原 `test_goal_admission_context.py`；同步本计划、ADR、API 契约与操作手册。新增封印 `goal-analysis-request.v2`，不改变 V1 builder：完整状态与原序号保留，只有已覆盖 `ready` Goal 进入原知识候选／Claim 核验并取得请求预算切片；普通失败目标留在原 Analysis Batch，无预算、候选、Claim、Evidence 或 Citation。
- Delivery 只新增受检验的 V2 输入 builder，复用原 `goal-delivery-request.v1` 和投影器；失败项携带事实或身份不一致时拒绝。定向两 Goal 用例验证 `failed + verified → partial`，仅成功 Goal 发原 Evidence-owned Citation；旧 V1 builder 不接 V2。
- `test_goal_admission_context.py`、`test_knowledge_semantic_analysis.py`、`test_knowledge_semantic_completion.py`、两个旧 Delivery 合同文件和 `test_chat_api.py` 共 **81 passed（42.96 秒，退出码 0）**；受影响 Python Ruff/编译通过。仅本地 fake completion 与合成可信业务时效，尚无真实模型／在线 Trace、耗时或答案质量结论。正式聊天未接 V2 事实交付，两个开关仍 false；下一步只在既有 `run_chat_stream` 分支接入 V2，先做定向安全/功能验证，不做 A/B、全量回归、切流、提交/推送/tag。

#### 2026-09-29 P6b 受限部分交付第一步：Evidence V2 视图

- 所有者“继续”批准上一批提出的受限 V2 跨层合同：仅已映射、互不依赖的知识 Goal 普通执行失败场景；不放行未映射、待澄清、依赖、V2 续接或流量切换。本批只实施 Evidence 端，不把 V2 Analysis/Delivery 当成已完成。
- 修改 `apps/api/app/domain/evidence/goal_evidence_view.py`、`apps/api/app/application/evidence_assembler.py`、`apps/api/app/application/goal_evidence_status.py`，扩展原 `test_goal_admission_context.py`；同步本计划、ADR、API 契约和操作手册。V2 视图封印原请求/Grant/Release/Route/治理身份及 eligible Goal；Evidence 原准入与 Coverage 对成功 Goal 逐项复核，失败 Goal 无事实/引用。状态重算得 `failed + ready → not_ready`。旧 V1 整批充分路径不变，Analysis V1 仍拒绝部分事实。
- 定向夹具采用实际授权的两 Goal 检索结果改造一个普通失败，另一 Goal 只有合成的**可信来源时效**通过原准入门后才生成 V2 视图；真实候选时效仍 `unknown`，不代表线上回答可交付。未调用真实模型、未运行全量回归、未切流或提交/推送/tag。下一步是 V2 Analysis 输入、预算与 Delivery 的逐项闭包，再考虑正式聊天事实性部分交付。
- 验证：`test_goal_admission_context.py`、`test_multi_goal_runtime_handoff.py`、`test_goal_document_ingress.py` 定向集 **55 passed，退出码 0**；受影响四个 Python 文件 Ruff 通过、`git diff --check` 无空白错误（仓库其它已有 CRLF 提示）；两只多目标开关实查均为 `false`。这不构成真实模型／浏览器／性能或质量验收。

#### P5 失败隔离与结果释放补齐（本批最新）

- 复核发现此前“实现清单完成”仍遗漏运行边缘：共享预算耗尽被当作权限拒绝，工具自身超时会取消独立目标，同请求幂等回执在异步绑定期间发生取消或授权过期后仍可能返回。已在原 `PlanExecutor` 与 `CurrentOrchestrationRuntime` 内修复，不增加编排器、策略、DTO 或开关。
- Goal 模式的预算耗尽返回带安全错误码的失败；工具自身超时只影响该节点和依赖，真正共享请求截止时间耗尽仍整体取消。权限拒绝继续整体终止。旧 V1/V2 的预算和超时行为保留。
- 获得请求锁后、完成绑定后、执行完成及保存 checkpoint 后复核取消和节点授权期限；失败撤销请求内幂等回执，既有终态/取消清理仍执行。防止等待或异步工作结束后释放过期结果，不自动重跑已完成 Goal。
- 修改文件：`application/plan_executor.py`、`application/current_orchestration_runtime.py`，以及已有 `test_multi_goal_result_binding.py`、`test_multi_goal_runtime_handoff.py`；同步本计划、API 契约说明、ADR 和操作手册。没有新增测试文件或实验体系。
- 验证：新增用例先复现 4 个失败（预算错误分类、超时串扰、取消/过期仍返回回执），首轮修复后 21 项通过；进一步覆盖首次请求绑定和检索中到期。最终 `test_plan_executor.py`、`test_plan_executor_v2.py`、`test_multi_goal_runtime_handoff.py`、`test_multi_goal_result_binding.py` **51 passed（62.06 秒）**；`test_goal_continuation.py`、`test_current_orchestration_runtime.py`、`test_orchestration_runtime_protocol.py`、`test_multi_goal_execution_plan_compiler.py` **25 passed（26.78 秒）**，合计 **76 passed**，退出码均为 0。命令均使用 `python -m pytest <上述定向文件> -q -o addopts='' -p no:cacheprovider --tb=short`。受影响 4 个 Python 文件 Ruff 与定向 `git diff --check` 通过（操作手册有既存 CRLF 提示）。只验证本地 fake 相邻层/SQLite，不作在线延迟或质量声明。
- P5 的 8～10 Goal 编排不等于 8～10 种真实能力；当前真实 Goal 适配器只发布知识片段检索，不支持的依赖消费、目录/全文/比较/订单/导出与最终逐目标交付仍属于 P6。本批不改变这一边界，也不宣称完整对话可用。两个多目标开关仍 false，未迁移、重启、切流、提交或推送。

#### P4→P5 正式交接批次（最新，覆盖下面历史断点描述）

- `RoutePlanningResult.multi_goal_handoff` 是服务端内部证明，不是客户端权限；保留真实 v3/v4、当前 Grant、原语义及澄清 lineage。v4 经专门验真，不降级成旧计划。普通缺项、文档补齐和文档→年份的混合过渡均可交接；旧执行开关关闭行为保留。
- 正式聊天 → `CurrentOrchestrationRuntime.execute_goal_handoff` → 原 `MultiGoalExecutionPlanCompiler` → 原 `PlanExecutor._run_scheduler`。编译能力来自同一执行器的已注册 Goal 适配器，不按 `set(goal_types)` 选择一个 target。一次请求一个调用预算/总超时；权限或证据身份失败整体停止，普通失败保留逐目标状态。报告依赖留在 RoutePlan 中，标为 `delivery_only`，即使注册了报告工具也不把原始工具输出交给它。
- 容器发布真实 `GoalKnowledgeSearchTool`，请求内绑定逐 Goal KB/文档、当前源注册版本、活跃 Release 和文档摘要；复用既有 `KnowledgeSearchTool.retrieve_scoped`，未另写 Hybrid/rerank。文档过滤先于召回/重排，召回返回越界候选时在 CrossEncoder 前拒绝。业务/导出/目录/全文总结/比较等更具体适配属于 P6，不假装已实现。
- Routing 只查不透明 checkpoint ID。澄清最终关闭只删除路由上下文，暂保留交接所需执行密文；Execution 用当前授权/来源版本读取、复用旧完成记录，终态/取消清理。中途异常由聊天通知原 Routing 关闭待澄清状态，避免失败续接隐式重跑。没有新增策略开关、第二个编排器、检索缓存或公开 SSE 字段。
- **当前能执行，不等于能回答**：有缺项时先执行独立可用目标、保存续接结果，再发原澄清事件；完整执行后尚缺 P6 消费方，聊天明确返回 `MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY`，不显示未核验正文/引用，不退回旧单目标答案。下一批应完成 P6，而不是再做 P4/P5 空壳接线。
- 本批修改：`application/{route_plan_service,route_clarification_service,multi_goal_route_handoff,multi_goal_route_plan_validator,goal_execution_resolver,multi_goal_execution_plan_compiler,multi_goal_execution_context,current_orchestration_runtime,orchestration_runtime,plan_executor,agent_tools,goal_knowledge_search_tool,retrieval_service,container,chat_service}.py`、`api/chat.py`、对应内部 Scope/continuation/Pending DTO、SQLite 两个续接 store、检索过滤及定向用例；同步现有配置注释、契约、ADR、操作手册与计划。未清理或覆盖其他未提交改动。
- 两个现有多目标开关实查仍为 `false`；没有迁移真实 DB、重启、发真实云端问题、切流、全量回归或新增实验文件。重启前仍需 Alembic `20260928_0052`，启用还需密钥及现有路由/授权/能力解析前置。仅关闭执行开关会恢复 P4 澄清/执行阻断；恢复旧单目标入口需同时关闭入口开关并重启。P6 完成前不应启用给普通用户回答。
- 最终定向验证：`test_multi_goal_runtime_handoff`、编译/结果绑定/checkpoint、路由入口/普通混合续接/原上下文/旧聊天切换共 **93 passed（135.93 秒）**；既有多 KB 检索、`retrieve(top_k=...)` 与 KB 快照及新增文档过滤检查 **47 passed（3.27 秒）**；原 CurrentOrchestrationRuntime/协议兼容 **9 passed（2.15 秒）**，合计 **149 passed**，Ruff 通过。均为本地 fake 相邻层/内存检索/临时 SQLite，不是线上请求耗时，也不证明模型质量。新正式聊天样本确认真实知识适配器被调用、原始正文不进入 SSE；混合续接确认新 Grant 与只执行新就绪目标；报告用例确认即使发布 report 工具仍只编译 delivery_only。

#### 本轮两处问题的收敛进展（后续更新）

- **混合澄清已修复**：文档身份补齐后若仍缺年份等条件，保留原文档身份摘要及范围封印，原子转入现有普通缺项续接；年份回复不再被误当文件名，也不覆盖另一个目标。每轮依然重新授权和核对已确认的 Release/文档版本。`route_clarification_service`、`authorized_scope_service`、v3 validator、原上下文 codec/DTO/PendingStore 与既有 slot 用例受影响；相邻混合澄清／文档复核／文档授权定向集 41 项通过。
- **完成节点不重跑已接内部执行器**：所有者批准短期执行续接合同后，增加 `goal_continuation.py`、`goal_continuation_service.py`、`sqlite_goal_continuation_store.py`、迁移 0052；原 `PlanExecutor` 复用同一 scheduler，不另建编排器。原结果身份不变，新回执由 batch v2 显式关联。来源变化时明确失败并阻断依赖；新请求独立目标继续，权限拒绝仍整体终止。
- 验证：加密存储／原上下文／工作器／执行器定向组 **31 passed**；之后补齐澄清服务重新授权、取消/过期、同链总容量和无密钥清理，checkpoint 文件 8 项连同旧执行器/工作器最终 **22 passed**；SQLite 空库升级／旧库升级／head 守卫 **3 passed**。Ruff 和定向空白检查通过。均使用 fake 工具及临时 SQLite，不是在线请求或性能/质量验收。未新增 A/B 文件、实验报告，未全量回归。
- **第二处问题尚未全部解决**：正式 `RoutePlanningResult` 到现有执行器的 v3/v4 handoff、checkpoint 不透明引用与当轮来源版本读取、真实 Goal 工具适配、逐 Goal Evidence/Analysis/Delivery 及浏览器小样本仍未完成。不要把上述内部通过写成 P4/P5 全通。
- 两个现有多目标开关保持 `false`，不切流。真实库未运行迁移；重启这版代码前须执行 Alembic 至 `20260928_0052`（包含前置 0051）。回滚执行选择仍用现有执行开关；保留期清理不再随开关关闭而停止。未提交、推送或打 tag。

- 本批修改现有 `goal_routing_service`、`route_plan_service`、`route_clarification_service`、v3 验真器、原上下文 DTO／密文 codec／PendingStore；仅新增一个普通缺项排错测试文件，未新增实验脚本或报告。
- 调用变化：正式 RoutePlan 缺项 → 原 V2 PendingStore 与受审计密文 → 当前请求令牌／身份校验 → 原确定性解析器只补当前 Goal → 重新授权／原上界检查 → RoutePlan 验证 → 状态和密文原子推进。时间、编号约束现在可进入 v3 计划；不重新调用理解模型。
- 修复补年份后 `time_range` 遗留导致重复追问；新提问清理旧密文；多文档已绑定但版本依据不足时能继续明确澄清，不能将“最新”伪装成已核验版本。
- 受影响五文件定向检查 **64 passed**；最后补充版本场景及规范化补充文本后，普通续接文件 **6 passed**；Ruff 和定向空白检查通过。使用本地 fake／SQLite 排错，无真实模型、全量回归或在线完成声明。
- 仍有具体功能断点：混合文档身份与其它缺项续接、正式路由交给既有执行器、真实 Goal 工具及逐目标 Evidence／Analysis／Delivery。`FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1`、`FF_V2_MULTI_GOAL_EXECUTION_V1` 实查仍为 `false`；没有提交、推送、tag、数据库迁移或切流。下一批应修这些接线，不再扩展对比测试体系。

| 请求 | 必须保留的理解 | 不应发生 |
| --- | --- | --- |
| 找聚丙烯、碳纤维、差旅制度的资料 | 1 个查找目的，3 个主题对象 | 拆成 3 类不同业务目的；直接生成制度/产品分析 |
| 查订单、总结差旅制度、导出产品清单 | 3 个独立目的，各自有参数、完成条件和交付 | 全部合并成知识问答；因缺订单号而丢掉另外两个目的 |
| 找最新制度，与旧版比较，再生成报告 | 1 个总体交付要求下的 3 个依赖子任务：查找→比较→报告 | 未查明文件版本就比较；报告使用未经核验内容 |

“目的”和执行工具调用不是一一对应：一个目的可查询多个来源，一个子任务也可能需要多个工具。报告内部使用的技术步骤不计为额外用户目的。

其他情形的拆分标准属于 P1 草案及人工标注范围，不由实现者凭关键词擅自增加业务定义。

## 2. 当前代码事实与复用范围

下列为 2026-09-24 静态核对结果，不代表所有开关、数据绑定或模型效果均已通过实测。实施时重新核对差异。

| 位置（均相对仓库根目录） | 已有能力 | 本次缺口 |
| --- | --- | --- |
| `apps/api/app/domain/agent_run/understanding.py` | 最多 32 个 goal_candidates；每项有 ID、对象、时间、参数候选、依赖 | 顶层交付偏好；缺明确的目标原文对应、未支持需求保留方式和独立交付语义 |
| `apps/api/app/domain/context/rewriter.py` | 要求多意图生成多个目标 | 要求未注册 Goal 留空；同目的多主题、同类型多目标等边界不足 |
| `apps/api/app/domain/query_routing/route_plan.py` | GoalSpec、依赖 DAG 检查、授权引用 | 不能仅凭字段存在断言通用多目标已打通 |
| `apps/api/app/domain/agent_run/resolver.py` | 确定性实体、业务标识符、时间解析 | 主要输出请求级条件；候选时间可退到第一个有值的目标 |
| `apps/api/app/application/goal_routing_service.py` | 候选转正式目标、澄清、授权 | `_build_goals` 主要复用请求级实体/时间/槽位；存在特定组合专门处理 |
| `apps/api/app/domain/agent_run/goal_execution_resolution.py` | 目标到既有执行路径映射 | 支持有限目标组合；按类型集合判断不能代替逐目标绑定 |
| `apps/api/app/application/skill_catalog_provider.py` | 版本化内置 Skill 目录 | 当前仅声明 `knowledge.answer-policy`，不是整个系统只有一个底层工具 |
| `apps/api/app/application/fixed_e0_skill_plan_compiler.py` | 授权后的固定知识技能计划编译 | 不能承接通用目标组合 |
| `apps/api/app/application/plan_executor.py` | DAG、并发、预算、超时、取消、结果校验 | 复用；先核对现有输入引用机制，再补必要的跨目标结果绑定 |
| `apps/api/app/application/knowledge_base_operations_service.py` | `get_document_catalog` 管理端目录 | 不能直接作为普通用户聊天目录：需要查询权限、已发布版本、可见字段过滤 |
| `tests/evaluation/test_query_understanding_v1.py` | 冻结候选的确定性策略评估 | 文件明确不是模型理解能力测试；不能将其通过写成真实模型已准确理解 |

必须阅读的现有权威文档：

- 根 `AGENTS.md`。
- `docs/decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md`。
- `docs/api/query_envelope_v1.md`、`docs/api/route_plan_v1.md`。
- `docs/decisions/2026-08-13-query-understanding-brain-v1-scope.md`。
- `docs/architecture/system_operating_guide.md`。

## 3. 目标结果示意：先明确语义，再设计正式字段

以下是说明结构，**不是已经批准的新 DTO 或 API**，最终命名、版本与兼容方式在 P1 冻结。

```json
{
  "request_structure": "dependent_tasks",
  "tasks": [
    {
      "id": "g1",
      "user_requirement": "找最新制度",
      "action": "find_documents",
      "subjects": ["指定制度"],
      "constraints": {"version": "latest_effective"},
      "depends_on": [],
      "expected_output": "matched_document_versions"
    },
    {
      "id": "g2",
      "user_requirement": "与旧版比较",
      "action": "compare_documents",
      "subjects": ["g1 确定的制度及其旧版"],
      "depends_on": ["g1"],
      "expected_output": "verified_comparison"
    },
    {
      "id": "g3",
      "user_requirement": "再生成报告",
      "action": "request_report",
      "depends_on": ["g2"],
      "expected_output": "report"
    }
  ]
}
```

- 模型不得填入权威数据库字段、工具调用、授权 ID、真实文件 ID 或已验证结果引用。
- 上述 g1/g2 是本请求内的语义引用；执行输入由服务端按批准契约绑定，不能把自由文本当可执行地址或字段名。
- “最新”按发布日期、生效日期还是其他版本规则，需要目录语义支持。无法确定时澄清，不把上传时间自动解释为生效时间。
- 报告以经过 Evidence/Analysis 的结果为输入；不可在 Execution 内调用分析并绕过主链。

## 4. 分阶段执行清单

### P0：保存基线、登记失败模式与能力现状

**输出文件**：新建 `docs/reports/2026-09-24-multi-goal-routing-baseline.md`。

- [x] 记录分支、HEAD、工作区改动摘要；对本次预计修改的脏文件保存局部差异摘要与关键文件哈希，防止覆盖用户工作。
- [x] 核对上述入口及运行开关，只读取白名单配置，不打印完整 `.env` 或凭据。
- [x] 沿实际入口核对“理解→目标构建→授权→执行目标→计划编译”，记录哪些是主路径、兼容路径、关闭路径。
- [x] 分别登记目标合并、目标遗漏、参数串用、依赖遗漏、未支持目标消失等失败模式；不要只登记截图这一条。
- [x] 列出基础能力的“已实现 / 已注册 / 已启用 / 数据绑定可用 / 可进入组合计划”五种状态。报告、导出等不得仅因存在同名类就认定可执行。
- [x] 保存冻结评估集的现有哈希；后续不得修改冻结样本、哈希或降低原门槛。

**通过条件**：能够指出每类缺口的实际入口；对没有运行证据的结论标为待验证。

### P1：完成并审核任务理解与逐目标执行契约

**新增文件（建议名称，正式版本在设计中确认）**：

- `docs/decisions/2026-09-24-multi-goal-routing-and-execution.md`。
- `docs/api/multi_goal_routing_v1.md`。

**重点对照**：`understanding.py`、`route_plan.py`、`goal_registry.py`、`scope_grant.py`、`execution_plan.py`、`execution_result.py`、`delivery_v1.py` 及 `packages/shared-types/`。

- [x] 起草总体交付、语义目标、主题对象和工具步骤的区别；列出同类不同对象、分别/共享输出及否定/取消任务的拟议规则。
- [x] 草案复用现有 ID、ordinal、依赖和 Evidence requirement；不并行维护第二套正式任务图。
- [x] 草案定义逐目标条件、原文/需求对应关系、交付要求、缺失参数、能力支持状态。
- [x] 草案定义未注册需求在理解结果中保留为非执行需求及安全摘要；不生成已授权 Goal 或未知工具。
- [x] 草案定义每目标对象/时间/版本/参数独立解析，只允许明确共享条件继承。
- [x] 草案定义语义依赖与 Execution 输入绑定边界，复用受控 Artifact/Result 引用与主编排器。
- [x] 草案定义每目标预算和请求总预算，资源不足不删目的。
- [x] 已审核独立目标部分执行、依赖失败、逐目标澄清/续接；权限拒绝整体终止，不回退绕过。
- [x] 草案定义版本、哈希、持久化/重放和旧消费者行为；不静默改严格 DTO。
- [x] 提供 ADR、DTO 样例、开关位置、最小能力清单与验收样例；**所有者已确认三项语义边界，放行 P2；未批准流量切换。**

**审核后才能实施**。对已经确认的三种请求结构不重复询问；重点审核新增业务语义、跨层契约与部分执行行为。

### P2：先建立专项案例与定向失败测试

**新增**：

- `tests/evaluation/multi_goal_routing_cases_v1.jsonl`。
- `tests/evaluation/test_multi_goal_routing_v1.py`。
- `apps/api/app/tests/test_multi_goal_understanding_contract.py`。

**复用/扩展**：`test_understanding_candidate_v1.py`、`test_query_understanding_prompt_v1.py`、`test_route_plan_contract.py`。

- [x] 将用户已确认的三个结构作为验收锚点；其余样例标为 `draft_requires_owner_review`，人工确认前不进入新的 Gold。
- [x] 每个样例标明预期目标实例、对象、条件、依赖边、交付、缺参数、不可执行项及禁止行为。
- [x] 同一目标类型重复出现时按任务实例比对，禁止用目标类型 set 作为完整性评分。
- [x] 增加 8 目的、10 目的案例以及 32/33 上限契约测试；长句包含同类型不同条件。
- [x] 增加模型超时、无效 JSON、候选不完整、提示注入、无权限、未知能力等失败样例。
- [x] 区分“契约与规则测试”与“真实模型效果测试”；当前没有后者。
- [x] 新集独立版本化；与旧冻结集做 exact/normalized/Jaccard 隔离，不改旧冻结集；训练使用前仍须重新核验。

**通过条件**：新增测试能复现明确缺口，旧单目标兼容测试通过。此阶段的新功能测试允许为红，但要记录失败点。

### P3：完善多目标语义理解，保留所有需求

**修改**：

- `apps/api/app/domain/agent_run/understanding.py`。
- `apps/api/app/domain/context/rewriter.py`。
- `apps/api/app/domain/query_routing/intent_taxonomy.py`。
- `apps/api/config/goal_registry.example.yaml` 及 P0 查明的实际目录加载源。
- `apps/api/app/application/goal_routing_service.py` 中候选归一化与 `_taxonomy_candidate`。
- `apps/api/app/infrastructure/llm/factory.py` 仅在提供者契约适配确需修改时调整。

- [x] 先运行 P2 对应失败测试；仍为先前 4 个红灯，再进行 v2 候选/提示词实施。
- [x] v2 提示词与纯候选契约明确动作、对象、条件、分别/共同交付及语义依赖；禁止按逗号或“和”机械拆分。真实模型效果未验证。
- [x] v2 候选解析保留重复类型的不同目标实例；不把多标签数组当作任务清单。
- [x] v2 解析对低置信度/无效输出显式失败，对未注册需求保留非执行实例；尚未接入正式路由。
- [x] 已确认旧 `_taxonomy_candidate` 会按类型去重、向各目标复制整句并默认串接报告；v2 候选被显式禁止进入该回退。默认关闭时显式注入 v2 仍安全返回 `MULTI_GOAL_ROUTE_PLAN_UNAVAILABLE`；默认关闭的新入口开启后以一次模型候选进入逐目标解析/授权，不投影到旧 v1 目标。P5 仍未接线。
- [x] v2 适配器只消费现有 ContextPacket/模型接口，不新增第二套会话记忆。
- [x] 旧 v1 解析/提示词默认路径保持原样；v2 由默认 `false` 的 `FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1` 选择，聊天只可投影 V4 文档身份澄清，不得派发 v3/v4 到旧执行器。8/10 目标仅规则/fake 验证，真实模型效果未验证。

**通过条件**：结构化输出可完整表达三种类型及 8/10 个任务；不支持的需求仍可核对；无模型输出能直接授权或调用工具。

### P4：逐目标解析条件、授权与澄清

**修改**：`domain/agent_run/resolver.py`、`application/goal_routing_service.py`、`application/authorized_scope_service.py`、`domain/query_routing/route_plan_validator.py`；澄清实现先定位并复用当前 PendingRouteState 入口。

**新增测试**：`apps/api/app/tests/test_multi_goal_slot_isolation.py`、`test_multi_goal_clarification.py`。

- [x] `ResolvedGoalV1` 逐目标解析、`ResolvedGoalsV1` 请求级只读汇总与实例一一对应校验已实现；汇总缺项不写回其他目标。
- [x] 确定性标识符/日期只解析已验原文区间，`standalone_query` 不作为值来源；重叠需求区间仍拒绝，显式共享时间使用独立来源片段；原文“最新”即使模型漏报也保持版本依据缺项。
- [x] 显式共享时间条件的原文来源、覆盖范围与目标集合已在 v2 候选中绑定并由服务器复核；冲突只使对应 Goal 澄清，继承来源保留在待澄清状态。其他条件种类不继承。
- [x] 受授权活跃 Release 的文档投影和逐 Goal 局部原文精确匹配已接入正式授权/澄清；匹配候选本身不是执行许可，多解不猜。
- [x] 同一请求上界 Grant 与活跃 Release 下按实例收窄 KB/文档/来源，保留 Goal/revision/Release/Grant/快照 lineage，节点精确绑定由 P5 消费。
- [x] RoutePlanV3/V4 经原文需求、Goal、当前实例 Grant、Release、文档回执与续接 lineage 验真后交接；旧 v1/v2 验证器/Grant 转换仍拒绝新版本。
- [x] 现有 RoutePlanService 正式入口组装实例和语义依赖，聊天只通过新 handoff 进入同一执行器；8/10 实例结构检查不冒充在线理解效果。
- [x] v2 pending 绑定同次 Grant/令牌及依赖状态；已发布独立 ready 目标可交 P5 执行，缺参和依赖受阻状态保留。
- [x] 文档身份缺项使用非执行上界证明、一次一个目标澄清、当前重新授权与 CAS；补齐时形成当前请求 v4 或带文档封印的普通缺项 v2 续接。
- [x] 客户/年份/订单按原文目标隔离；缺权威版本继续 version_basis 澄清；文档按批准精确身份绑定，多知识目标附件按所有者选择整体拒绝。共享条件首版只支持已审核的时间来源，其它条件不擅自继承。
- [x] 每目标缺失参数独立记录，订单缺编号不会被另一目标的编号误填；请求汇总只报告受影响实例。
- [x] 同一授权注册表快照先取请求上界、再逐实例求交；P5 绑定精确节点子集，不铸造旧 Grant 引用。
- [x] 独立已授权且有适配器的目标可先执行，普通失败阻断依赖但保留独立目标；权限拒绝仍整体终止。逐目标最终答案说明由 P6 交付。
- [x] 续接只更新锁定缺项/依赖，保留其它目标及未映射需求；完成结果通过获批加密 checkpoint/batch v2 引用交给同一执行器，不通过通用 Artifact 强转。已有正式服务/临时存储定向证据，尚非浏览器验收。
- [x] v2/v4 每轮重签当前 Grant，验证版本/身份/TTL、令牌与原范围；正式入口和新旧版本隔离检查通过；开关仍关闭，启用门禁未自动放行。

**通过条件**：不同目标条件无串用、无越权；缺失信息与权限拒绝可区分；单目标兼容。

### P5：建立逐目标能力绑定与组合计划

**当前状态（2026-09-28 最新批次）：P5 编排与 P4 正式交接已实现；本轮继续修复预算/工具超时隔离及异步绑定后取消/授权期限复核遗漏，详见上方补齐记录。** 上批 149 项检查是历史结果，不替代本批验证。真实知识检索适配器已注册，聊天在现有关闭开关后接入同一执行器。P6 逐目标 Evidence/Analysis/Delivery 不属于已经完成的回答闭环；其它具体能力未发布则保留 unavailable。阶段验收与启用仍由所有者决定，不据本地 fake/SQLite 检查宣称在线可用。

**修改/复用**：

- `apps/api/app/application/goal_execution_resolver.py`。
- `apps/api/app/domain/agent_run/goal_execution_resolution.py`。
- `apps/api/app/application/skill_catalog_provider.py`。
- `apps/api/app/application/fixed_e0_skill_plan_compiler.py`。
- `apps/api/app/domain/skill_runtime/selection.py`。
- `apps/api/app/domain/agent_run/execution_plan.py` 及计划校验器。
- `apps/api/app/application/plan_executor.py` 仅在已确认能力缺口时做局部扩展。
- 现有业务、附件、联网搜索计划编译器，按 P0 证实的真实能力逐个适配。

**新增**：`apps/api/app/application/multi_goal_execution_plan_compiler.py`（仅当无法直接扩展现有编译器时创建，禁止双重主编排）；`apps/api/app/tests/test_multi_goal_execution_compilation.py`、`test_multi_goal_result_binding.py`。

- [x] 逐目标解析已授权且当前可用的能力；编译器复用同一 PlanExecutor 的 Goal 工具发布投影，容器发布受控知识检索适配，其它未适配能力显式 unavailable。
- [x] 每个计划节点可追溯到目标实例；能力去重或共享调用不能导致目标消失。
- [x] 正式多目标路径不再靠 `set(goal_types)` 选择唯一目标；类型集合仅用于能力/权限集合校验或旧兼容投影。
- [x] 编译依赖图：独立目标可并行，有依赖的等待前序指定结果；前序失败的依赖目标不调用工具（fake 验证）。
- [x] 同请求结果绑定校验目标/请求/用户/Release/Grant/节点范围/输出类型；跨请求仅通过获批加密 checkpoint 和 batch v2 原 lineage 引用，来源由请求绑定的真实知识适配器重新读取。
- [x] 报告边界已守住：编译为 delivery_only 并保留依赖，不生成报告 Execution 节点；已核验 Analysis 到报告的实际消费属于 P6，尚未实现。
- [x] 复用请求总预算、取消和超时；未新增重试，不得每目标复制一份完整总预算造成倍增。
- [x] 关闭执行开关后旧 V1/V2 方法与日志不变；未发布能力保留逐目标状态；开启后的新聊天分支不再回落旧单目标解析，P6 缺席时明确阻断交付。

**通过条件**：用 fake 相邻层验证 8/10 目标编译、并行、顺序、失败传播及预算；明确这只能证明编排，不能证明全部真实业务能力已就绪。

**P5a 验证记录（2026-09-25）：** `GoalExecutionResolver.resolve_v3_bindings` 复用既有 `MultiGoalRoutePlanValidator.validate_v3`，仅产出带 hash 的非执行 `GoalExecutionResolutionV2`；同类型 Goal 不合并，未发布能力保留为 unavailable，过期 Grant 拒绝，未映射 requirement 不消失。新增 `test_multi_goal_execution_compilation.py`，与旧目标解析契约、v3 路由组装/验真、默认关闭入口定向集共 **49 passed**。受影响 Python Ruff 和 tracked diff whitespace 检查通过。无运行开关、执行器调用、真实工具/模型、流量切换或质量声明。本批只覆盖 P5 入口候选，不满足上述 P5 通过条件。

**P0～P4 复杂度专项审查（只读，2026-09-25）：** V4 三个过渡只读预检入口 `preflight_document_identity_v4_with_token`、`preflight_document_identity_v4_from_store`、`preflight_document_identity_reply_v4_from_store` 当前仅被测试调用，正式路径使用 `advance_document_identity_v4_from_store`；对应 `AuthorizedScopeService.preflight_goal_document_reply` / `_v4` 也仅服务过渡入口。建议在单独清理批次确认无外部消费者后删去过渡入口及仅为它们服务的测试，保留实际续接、授权、审计、加密和回滚代码。按用户本次要求只给删减建议，未在审查中删除既有文件。

**P5b 接线阻断核对：** 现有 v3 Grant 故意拒绝 `to_execution_ref()`；旧 `ExecutionPlan`/`PlanExecutor` 没有节点→Goal 实例与动态前序结果输入，现有 ArtifactResolver 也没有此用途的 ToolResult codec；`RoutePlanV3` 当前不允许 `proceed` 中的 blocked Goal。故不能把 P5a 候选或 v3/v4 RoutePlan 强转给旧执行器，也不能声称独立目标部分执行已经成立。下一步须在已审核的 P1 跨层合同内先明确节点级 Grant/结果引用与 P4 部分执行的版本化边界，再按一个现有编译器和同一 PlanExecutor 分步接线；在此之前保持 P5 未完成且开关关闭。

**P5b 内部候选绑定验证（2026-09-28）：** 修改 `apps/api/app/application/goal_execution_resolver.py`、`domain/agent_run/goal_execution_resolution.py`、`tests/test_multi_goal_execution_compilation.py`，并同步 API 契约、ADR 和本计划。复用已验真的 v3 `clarify` + v2 pending：仅独立 `ready` 目标可成为非执行 candidate；自身缺项与依赖阻塞分别保留为 `needs_clarification`/`blocked` 且无 capability。缺 pending、篡改状态或过期 Grant 仍拒绝；原 `proceed` 与旧单目标解析不变。初次测试因误用另一测试文件八月固定时钟出现两例 `SCOPE_GRANT_EXPIRED`，改为九月夹具时钟后本文件 **7 passed**；与相邻 v3 路由、澄清、旧解析和同一执行器 V1/V2 定向集共 **73 passed**，Ruff 与 tracked diff whitespace 检查通过。仅 fake/SQLite 合同验证，未调用真实工具，未改 `.env`/SSE/默认流量。P4 局部就绪的最终执行与说明仍未完成；P5c 需要节点 ScopeGrant 和受控同请求结果引用，不能把这批候选绑定当作 P5 通过。

**P5c～P5e 内部执行验证（2026-09-28）：** 新增 `domain/agent_run/goal_execution_plan.py`、`goal_execution_result.py`、`application/multi_goal_execution_plan_compiler.py`、`multi_goal_execution_context.py` 与两个定向测试文件；局部扩展 `goal_execution_resolver.py`、`plan_executor.py`、`agent_tools.py`、`planning.py`、`container.py`、`core/config.py`。编译器复用 v3 验真与已注册 Goal 工具适配器，保留所有 Goal 结论，构建逐实例节点授权、同请求类型化依赖和一次总预算；同一个执行器调度 10 个同类异文档 Goal（9 并行 + 1 依赖）、失败阻断、取消、超时、跨请求/过期拒绝。运行时权限拒绝整体抛错，不返回其他成功载荷。新增 `FF_V2_MULTI_GOAL_EXECUTION_V1=false` 并同步根 `.env`、`.env.example` 和两个 YAML 镜像，关闭则新模式拒绝、旧执行器不变；前置要求路由入口及目标能力解析开关，配置改动须重启。初次超时用例用 5 ms 低于既有预算 100 ms 下限，已共享下限常量并改有效 100 ms 测试。**新编译/结果 + 旧执行器 V1/V2 定向集 48 passed；扩展相邻 Goal 解析和路由组装后 79 passed**，受影响 Ruff 与定向 diff whitespace 检查通过。仅 fake/合同验证，无真实模型、工具、全量回归或流量切换；正式聊天仍返回 `MULTI_GOAL_EXECUTION_NOT_ENABLED`。P5 第一项真实能力目录发布、正式路径接线与报告依赖 Evidence/Analysis 合同未完成，故 P5 整体门禁仍未通过。

### P6：补齐最小能力与逐目标交付，不掩盖未实现项

#### P6b 第九步：逐目标安全终态说明（2026-09-29）

- 现有 `goal-evidence-status-batch.v1` 已能在无事实视图时封印普通失败、依赖阻断、未支持和证据不足。聊天入口现在只从该已复核状态按原 ordinal 输出简短原因；未获取 Evidence admission 回执的成功工具结果仍标为未就绪，不借用兄弟目标正文或 Citation。真实业务时效 `unknown` 时逐项说明充分性／时效未通过；权限/lineage 异常仍走整体安全终止，不给逐项目标泄漏。
- 定向用例新增同请求“一个普通失败、另一个成功检索但缺治理证明”，验证输出分别解释且不出现原文/引用；同时验证两个 `unknown` 时效 Goal 的逐项证据不足。`test_multi_goal_runtime_handoff.py`、`test_goal_admission_context.py`、`test_route_plan_cutover.py` **47 passed（65.83 秒）**，API 相邻 `test_chat_api.py` **13 passed（25.64 秒）**；共 60 项不同定向用例，Ruff 和 `git diff --check` 通过。仅 fake/SQLite，相比第八步未新增真实模型、线上请求、性能/质量结论。
- **未完成的边界**：这是无事实的安全状态说明，不是“独立普通失败仍交付其余事实”的实现。现有 Evidence View 只允许整批充分，`goal-analysis-request.v1` 又硬性要求整批 `ready`；不能伪造 `ready` 或裁剪 RoutePlan/Grant 来换取部分回答。事实性部分交付需要受审的版本化 Evidence→Analysis 合同，见 ADR 待审项。两只多目标开关保持 `false`，未重启、切流、提交、推送或 tag。

#### P6b 第八步：正式聊天内部接线（2026-09-29）

- 在原 `run_chat_stream` 多目标分支内，Execution 的 V1 文档结果经过原 `EvidenceAssembler`、原准入/时效策略、逐目标治理与 Coverage，只有整体充分才构建受治理 Evidence View，随后复用现有知识候选/批量核验生成 Analysis Batch，再由 Goal Delivery 投影渲染现有 Start/Context/Route/Retrieval/AnswerDelta/Citations/Done。无新 SSE 字段、无第二编排器、无旧接口替换；API 容器复用原知识模型 completion、证据入口与 Analysis 预算。缺上下文、V2 续接或无知识分析配置时保持明确拒绝；异常整体停止且不回退旧答案。
- 定向验证：真实 `unknown` 时效的 fake 来源在 Evidence 阶段返回 `GOAL_EVIDENCE_INSUFFICIENT`，不输出原文或 Citation；仅在测试显式注入可信业务日期的合成来源时，两目标经 Analysis 核验后按原 Citation ID 出旧事件。`test_multi_goal_runtime_handoff.py`、`test_goal_admission_context.py`、`test_route_plan_cutover.py` 共 **46 passed（57.80 秒）**，API 相邻 `test_chat_api.py` **13 passed（25.44 秒）**，合计 59 项不同定向用例；Ruff 与受影响代码 `git diff --check` 通过。未运行真实模型、数据库迁移、在线聊天、全量回归、性能或质量评测；一次先选了不存在的测试路径导致 pytest 未执行，随后改用实际文件复跑成功。
- 状态：本步完成的是**默认关闭的安全接线**，不是多目标可用性验收。业务时效来源缺失仍阻止真实事实交付；普通独立失败的部分回答、V2 多文档正式入口/续接、通用主题关联及 P6c～P6g 尚未完成。两个多目标开关仍为 `false`；未重启、切流、提交、推送或 tag。
- 后续只读核对：当前 `KnowledgeBaseEvidenceLineageV1` 只含文档/索引/Release 身份，`DocumentRevision` 仅有创建时间；基线 `source_updated_at` 是源文件更新时间，不能冒充内容的业务生效日。故本批不把这些时间填入 `Freshness.data_as_of`，保留 `DOCUMENT_BUSINESS_DATE_UNKNOWN` 和现有准入拒绝。要打通真实答案，须先有受治理且与文档版本绑定的业务时效来源，另行审核其语义与失效规则。

#### P6b 第七步：确定性 Goal Delivery 投影（2026-09-29）

- 新增 `domain/agent_run/goal_delivery.py` 与 `application/goal_delivery_projection.py`；Analysis batch 补齐既有 Goal 的 standalone query、output intent、subject 顺序、依赖边及 handoff 时间。Delivery request 核对原 Analysis request hash、完整 v3 Grant 当前有效期、Release 和 Evidence/Citation 对应；投影只复制 Verified Claim 文本并选择已有 Citation ID，不读取工具结果或 Evidence 正文，不改旧 DeliveryPlan。
- 失败语义：Analysis 失败使依赖 Goal `blocked`；任一知识 Goal `refused` 时整体拒绝事实，原 ready 项改为 `withheld`，Claim 和 Citation 均不输出；普通独立失败才允许其它 ready 项形成 `partial`。同一 Goal 内按原 subject ID 顺序稳定排列，不拆 Goal。
- 定向验证：`python -m pytest apps/api/app/tests/test_analysis_directive_v1.py apps/api/app/tests/test_goal_admission_context.py apps/api/app/tests/test_multi_goal_result_binding.py apps/api/app/tests/test_claim_verifier_v2.py apps/api/app/tests/test_knowledge_semantic_analysis.py apps/api/app/tests/test_delivery_contract_v1.py apps/api/app/tests/test_delivery_planner_v1.py -q -p no:cacheprovider`，**119 passed**；受影响 Python Ruff 与定向 `git diff --check` 通过。只有本地 fake/合同检查，无真实模型、工具、浏览器或时延／质量结论，未跑全量回归。
- 状态：P6b 的 Evidence→Analysis→Delivery 内部版本链已闭合，但正式聊天仍停在原 `MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY`，未生成旧 SSE。两个多目标开关仍为 `false`；无重启、切流、A/B、提交、推送或 tag。下一批在同一个聊天编排器内接入该链并投影到现有事件，不能增加第二回答器或新 SSE 字段。

#### P6b 第六步：逐目标已核验 Analysis Batch（2026-09-29）

- 新增 `domain/agent_run/goal_analysis_result.py` 与 `application/goal_document_analysis.py`：在候选／模型调用前将单次请求的 `AnalysisBudget` 确定性拆成互不重叠的逐 Goal 切片；封印逐项 Verified/Rejected Claim、Evidence/Citation ID、候选 hash、用量上界和状态。预算不足时不调用策略，逐项明确失败。没有新增 provider、执行器、配置或第二套旧 Bundle 转换。
- exact 与 semantic Candidate Set 统一通过 `require_goal_candidate_binding`，共同核对 request/requirement/指令/预算/Evidence 身份；之后分别复用现有精确摘录核验和一次批量语义核验。lineage/Scope 错误整体关闭，普通候选或核验失败保留逐项状态。旧 Bundle、Analysis/Delivery 公共 DTO、SSE 与前端不变。
- 定向验证：`python -m pytest apps/api/app/tests/test_analysis_directive_v1.py apps/api/app/tests/test_goal_admission_context.py apps/api/app/tests/test_multi_goal_result_binding.py apps/api/app/tests/test_claim_verifier_v2.py apps/api/app/tests/test_knowledge_semantic_analysis.py -q -p no:cacheprovider`，**91 passed**；上述受影响 Python 文件 Ruff 与定向 `git diff --check` 通过。仅本地 fake/合同测试，无真实模型、工具、浏览器、多 Goal 在线质量或性能结论，未跑全量回归。
- 状态：Analysis batch 内部闭合，但尚无 Goal Delivery 投影，也未接正式聊天；两个多目标开关仍为 `false`，无重启、切流、A/B、提交、推送或 tag。下一批只实现确定性 Delivery 输入／投影并验证 Citation 与 ordinal 闭包，不能让聊天层自行拼接这些结果。

#### P6b 第五步：共享知识候选与批量语义核验（2026-09-29）

- 修改现有 `knowledge_semantic_analysis.py`：旧 Bundle/new Goal Evidence 都投影为同一内部只读文档视图；`propose_goal` 按 requirement 使用原 Goal query，并强制调用方传入不超过请求上界的剩余预算切片，以请求/requirement/指令/预算派生 input hash 后调用原 `knowledge_answer`；`verify_goal_many` 用同一预算切片复核 Candidate Set 绑定后调用原一次批量 `knowledge_verify`。没有复制提示词、provider、解析器或第二套编排器。逐 Goal Directive 同步复用已有 document-inventory facet 规则。
- 定向验证：`python -m pytest apps/api/app/tests/test_analysis_directive_v1.py apps/api/app/tests/test_goal_admission_context.py apps/api/app/tests/test_multi_goal_result_binding.py apps/api/app/tests/test_claim_verifier_v2.py apps/api/app/tests/test_knowledge_semantic_analysis.py -q -p no:cacheprovider`，90 passed；受影响 Python 文件 Ruff 通过。新用例由本地 fake completion 验证 Goal 候选→一次批量语义核验、请求 hash 不符和未知 Evidence ID 拒绝；旧知识语义路径 36 项保持通过。没有真实模型/工具/浏览器或性能结论。
- 状态：候选和 semantic decision seam 已接，但尚未转成 `goal-analysis-batch.v1` 的 VerifiedClaim/逐目标状态；跨 Goal 共享预算的实际顺序扣减仍由下一批负责，当前入口只保证预算切片不能扩大。Delivery、聊天与 SSE 不变。两个多目标开关继续为 false；不切流、不做 A/B/全量回归、不提交/推送/tag。下一批生成封印的逐目标 Analysis batch，并把 exact/semantic 两类结果统一纳入现有 Claim 引用闭包。

#### P6b 第四步：共享精确原文 Claim 核验（2026-09-29）

- 在现有 `claim_verifier_v2.py` 抽出文档 `exact_excerpt` 的文本与完整 Scope 规则，旧 Bundle 分支原样复用；`goal_analysis_handoff.py` 对一个封印请求和 requirement 复用该规则，返回现有 `VerifiedClaimV2/ClaimRejectionV2`。Goal Evidence item 补齐经治理的 entity、freshness、temporal scope；Evidence ref hash 由 item 自身 canonical hash 计算，不新增不可复算身份。未新增第二套分析器、provider 或配置。
- 定向验证：`python -m pytest apps/api/app/tests/test_analysis_directive_v1.py apps/api/app/tests/test_goal_admission_context.py apps/api/app/tests/test_multi_goal_result_binding.py apps/api/app/tests/test_claim_verifier_v2.py apps/api/app/tests/test_knowledge_semantic_analysis.py -q -p no:cacheprovider`，90 passed；受影响 Python 文件 Ruff 通过。覆盖旧核验器/知识语义分析回归、新 Goal 原文 Claim 成功、未知/跨范围 Evidence ID 和 Scope 篡改拒绝。只有本地合成夹具，无真实模型/工具/浏览器或性能结论。
- 状态：仅低风险 `exact_excerpt` Claim 的共享核验 seam 完成；候选生成、semantic entailment、`goal-analysis-batch.v1`、Delivery 与聊天未实现。两个多目标开关仍为 false；不切流、不做 A/B/全量回归、不提交/推送/tag。下一批改造现有知识语义组件，使其消费受治理的共享文档视图并维持一次请求共享预算，而不是复制或伪装旧 Bundle。

#### P6b 第三步：逐目标 Analysis 输入封印（2026-09-29）

- 修改 `application/analysis_directive_service.py`，为 RoutePlanV3 的知识问答 Goal 单独构建绑定原 `standalone_query`、requirement、对象、约束及 RoutePlan hash 的现有 AnalysisDirective/Decision；旧整请求 `build()` 不改。新增内部 `domain/agent_run/goal_analysis_request.py` 与 `application/goal_analysis_handoff.py`，封印完整 Evidence 状态和正文视图、当前 Grant/Release/Route、每 Goal 指令及共享预算。Evidence 视图补传已准入来源 `freshness/temporal_scope`，未知时效仍不准入。
- 定向验证：`python -m pytest apps/api/app/tests/test_analysis_directive_v1.py apps/api/app/tests/test_goal_admission_context.py apps/api/app/tests/test_multi_goal_result_binding.py -q -p no:cacheprovider`，37 passed；`python -m ruff check` 针对受影响 Python 文件通过。覆盖独立指令、有限证据拒绝、Evidence ID 顺序篡改、Grant hash 与过期拒绝。只用合成已知时效夹具；无真实模型/DB/浏览器验证或时延结论。
- 状态：仅 P6b 的输入合同局部完成；未调用知识候选/Claim 核验，未产出 `goal-analysis-batch.v1`、Delivery 或聊天回答。下一批需先复用旧 Claim→Evidence 核验规则，但旧核验器硬绑定单 Bundle `AnalysisInputV1`，不得强转；独立失败目标的部分交付仍未实现。旧接口、SSE/前端和两个关闭的多目标开关不变；P6b/P6 门禁未通过，不切流、不做 A/B/全量回归、不提交/推送/tag。

#### P6b 第二步：逐需求安全状态批次（2026-09-28）

- 新增 `domain/evidence/goal_evidence_status.py` 与纯投影 `application/goal_evidence_status.py`；只读取原 RoutePlan/编译/执行批次和可选 P6a 治理、P6b 第一步视图，按原 ordinal 输出每个 requirement 的封印状态与固定安全原因，不含工具正文。扩展既有 `test_goal_admission_context.py` 和 `test_multi_goal_result_binding.py`；同步 API/ADR/操作手册/计划。未改旧 Evidence/Analysis/Delivery/SSE、前端或配置。
- 复核同请求/actor/Grant/Release/编译节点、当前有效期；真实准入与治理回执必须闭合，Citation ID 仅从前批已复核视图带出。权限拒绝整体异常；知识证据不足整体 refused；普通失败与依赖受阻逐项保留。合成 V2 续接批次若要求事实治理但缺原 checkpoint 证明已定向验证为拒绝，不静默降级。现有 10 Goal fake 没有正式 Evidence requirement，状态是 unsupported、无事实/引用，不把调度成功误写为问答成功。
- 首轮定向测试 **1 failed，17 passed**：失败来自把无正式 Evidence requirement 的 P5 fake 预期为 not_ready；核查真实 RoutePlan 后修正为 unsupported。复跑受影响 Evidence 状态和 P5 执行结果集 **18 passed，退出码 0**；扩展旧 Citation/assembler 相邻集后 **26 passed，退出码 0**（与前组重叠，不相加），Ruff 通过。没有真实模型/数据库/聊天 Trace、性能或质量结论，不做 A/B/全量回归。两个开关继续 false，无流量切换、提交/推送/tag。
- 下一关：仅凭状态批次不能进入旧单 Bundle Analysis。须接版本化逐目标 Analysis 输入与共享 Claim 核验，处理真实时效 unknown 的安全拒绝；再接 Delivery 顺序投影与正式聊天。P6b/P6 门禁未通过。

#### P6b 第一步：新 Goal 内部受治理内容与 Citation 视图（2026-09-28）

- 所有者对前批 P6b 合同回复“继续”；本批只执行其中 Evidence→Analysis 前的可独立验证部分。新增 `domain/evidence/goal_evidence_view.py`，扩展 `application/evidence_assembler.py`，在原 `application/evidence_citation_catalog_v1.py` 抽出同一文档 Citation 映射函数，扩展既有 `test_goal_admission_context.py`；同步本 API/ADR/操作手册/计划。旧公共 Bundle/Catalog、Analysis/Delivery、SSE、前端、配置均未改。
- 新请求内视图先重核 route/governance/Grant/hash 和当前有效期，只携带已准入且去重保留的文档内容、原 Goal/requirement/subject 归属、真实来源与唯一 Citation ID。整体证据不足不产视图；业务时效 unknown 的真实候选仍 limited／refused，不能用合成 `accepted` 状态放行；带明确来源时间且再经原准入规则的夹具可形成视图。篡改治理、引用文件、Release 或过期 Grant 拒绝。
- 首次定向测试发现 canonical hash 直接接收 Pydantic 候选导致 `TypeError`，已改为 canonical JSON 序列化；复跑新 Evidence/Citation/旧 assembler 相邻集 **13 passed，退出码 0**，Ruff 通过。未运行全量回归、真实聊天/模型/数据库或线上 Trace；无性能、答案质量结论。两个多目标开关仍为 `false`，运行双重阻断未撤，未切流、提交/推送/tag。
- 风险/下一关：此视图仍非完整逐需求 `goal-governed-evidence-batch.v1`，尚未生成 Goal Analysis 输入或正式 Citation 交付。下一步先做逐需求安全状态封闭与 Analysis handoff；不能让聊天直接消费视图或把旧单 Bundle 强转来回答。

#### P6b 交接前只读审计与待审合同（2026-09-28）

- 只读核对 `chat_service.py`：新多目标执行后目前固定返回 `MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY`；多文档 V2 在执行工具绑定前还有 `GOAL_MULTI_DOCUMENT_EXECUTION_NOT_READY`。未撤保护。
- 核对 `goal_governance.py`、`analysis_handoff_service.py`、`execution_evidence_analysis_adapter.py`、`delivery_v2.py` 和现有知识语义分析入口：P6a 结果不是旧 Bundle；旧 Analysis handoff 与 Delivery request 均绑定单份旧版本。直接强转或聊天拼接会丢 Grant／Release／Goal／Citation 闭包。
- 已在 API 第 4 节和原 ADR 增补**待所有者审核**的最小版本化交接：Evidence 受治理内容/Citation 视图 → 逐目标 Analysis 核验结果 → Delivery 顺序/状态投影；按相同请求预算和同一五层主链分步落地。明确权限错误整体终止、知识证据不足整体拒绝事实、普通失败逐项说明、真实业务时效 unknown 继续拒绝。
- 本批仅更新契约提案和状态记录，**未修改运行代码或配置、未运行测试、无在线 Trace/时延/质量结论**。下一步须先获所有者对该跨层字段与回退合同的明确批准，再从 Evidence 内容/Citation 视图开始定向实施；P6b/P6 整体均未完成，不做 A/B、全量回归、提交/推送/tag 或切流。

#### P6a 下一关第六小步：同 Goal 逐对象 Coverage 与整体充分性（2026-09-28）

- 修改 `domain/evidence/goal_governance.py`、`application/evidence_assembler.py` 和既有 `test_goal_admission_context.py`。只在 `goal-document-admission-context.v2` 分支返回内部 `goal-document-governance.v2`：继续复用原准入、语义去重、冲突比较和 `coverage_from_admitted_ids`，但按原 Goal 的每个对象分别计数并保留状态；任一对象未 `covered`，原要求 ID 进入 unresolved，整体 `refused`。形式要求中的额外 subject refs 也逐项核对，不因对象清单漏掉而放行。V1 单文档治理结果及公共 Evidence DTO 不变。
- 定向验证：V2 两对象真实工具候选均因业务日期未知而 `limited`／整体拒绝；模拟第二份证据被准入拒绝时第二对象为 `missing`，不借第一对象证据；仅在合成的无任何 limitation 准入结果下，两对象可分别 `covered`／整体 sufficient（只证明纯治理计数，不是线上可交付结果）。新准入与旧 Coverage/去重/冲突相邻集 **28 passed，退出码 0**；新 Evidence／运行交接／RoutePlan 相邻链 **36 passed，退出码 0**（两组有重叠，不相加）；受影响 Ruff 通过。两个现有开关实查均为 `false`，无真实聊天 Trace、延迟或质量结论，未切流、全量回归、提交／推送／tag。
- 下一步仍需审核并接 Goal 专用 Analysis/Delivery 交付合同，处理业务时效 unknown 的拒绝说明；在此之前不撤 V2 运行保护、不选择正式聊天新模式。一般主题、目录完整性与 V4 缺项续接是独立后续任务；P6a.4、P6b/P6 整体门禁未勾选。

#### P6a 下一关第五小步：逐候选 V2 Evidence 入站与准入，仍不放行（2026-09-28）

- 修改 `domain/evidence/goal_admission_context.py` 新增只供新 Goal 链使用的 `goal-document-admission-context.v2`，保留 V1 原合同与单文档校验；`application/goal_document_admission_context.py` 逐候选按真实 `(KB, document)` 配对回执绑定一个 subject，并保留当前请求的 ScopeGrant、Release、membership 收据及来源版本。相邻 `goal_admission.py`、`ingestion.py`、`evidence_assembler.py`、`orchestration_runtime.py` 仅扩展内部类型接受，不改旧公共 DTO、SSE 或旧治理算法。
- 定向 `test_goal_admission_context.py` **5 passed，15.57 秒，退出码 0**，并与运行交接相邻集 **19 passed，退出码 0**（重叠，不相加）；覆盖 V2 两个真实工具候选分别绑定两个对象、篡改对象归属拒绝、现有准入判定继续给业务日期未知的 limitation；V1 旧例不回退。受影响 Ruff 通过。此步**未**实现 V2 逐对象 Coverage/冲突/充分性，也未接 Analysis/Delivery；正式 V2 请求仍在运行入口阻断，两个开关仍 false，无线上 Trace、耗时或质量结论。
- 下一步必须把已准入候选按每个对象分别累计并在缺一对象时整体拒绝，再接新 Goal 的 Analysis/Delivery；在这些门禁通过前不能撤 `GOAL_MULTI_DOCUMENT_EXECUTION_NOT_READY` 或切流。V4 缺项续接、一般主题和可信业务日期仍未解决。

#### P6a 下一关第四小步：执行工具的逐 KB/文档成对绑定（2026-09-28）

- 修改 `apps/api/app/application/goal_knowledge_search_tool.py` 与 `apps/api/app/tests/test_multi_goal_runtime_handoff.py`。请求内工具在 V2 授权决定下，以 `(KB, document)` 对取当前活跃快照身份，逐项复核 Release、修订和内容 hash，再构建逐 KB 检索来源；不得由 Grant 的 KB 列和文档列推导笛卡儿积。V1 单文档路径继续要求恰好一个当前身份，保持兼容。
- 定向测试：新 V2 成对绑定、Release 身份变化拒绝、运行时未完工保护及旧 V1 正向路径 **4 passed，13.31 秒，退出码 0**；再跑运行交接＋路由组装相邻集 **31 passed，退出码 0**（两次有重叠，不相加）；Ruff 通过。此项仅证明工具绑定范围，尚未执行 V2 检索或逐候选 Evidence 准入；正式路由不选择 V2，运行时 `GOAL_MULTI_DOCUMENT_EXECUTION_NOT_READY` 保持有效。无线上 Trace、性能或答案质量结论；两个开关仍 false，未全量回归、切流、提交／推送／tag。
- 下一步：在新 Goal 内部交接版本中封存逐候选对象/lineage 证明，并让 Coverage 按各对象分别累计；相邻失败测试通过后，才可解除执行保护并接完整名称请求入口。V4 缺项续接、一般主题与业务时效另待处理。

#### P6a 下一关第三小步：完整名称优先，内部路由证明与执行保护（2026-09-28）

- 所有者确认优先让已给全名称的多文档请求跑通，V4 逐对象缺项追问留后。只读审计发现 `PendingRouteStateV4` 的确认摘要与知识 Goal 一一对应，SQLite 按版本精确读取；现有最多 5 次澄清与单 Goal 最多 16 对象不匹配。不能原地扩展 V4 或以旧 Grant 续接多对象。旧 V4 定向检查 **24 passed，61.34 秒，退出码 0**。
- 本批改 `route_plan_service.py` 的内部 `compose_v3` 类型、`multi_goal_route_plan_validator.py`、`multi_goal_route_handoff.py`、`goal_execution_resolver.py`、`multi_goal_execution_plan_compiler.py`，使完整的 V2 授权配对可在原 v3 RoutePlan/同一编译器下通过对象 ID/文档名 hash 的一对一验真；禁止 V2 决定进入 V4/pending。`current_orchestration_runtime.py` 在任何工具绑定之前用明确错误阻断 V2 执行，因为知识工具与 Evidence 仍是 V1 单文档。正式 `_plan_multi_goal_v2` 不选择新模式，不产生半程计划。没有新增开关、第二路由器/执行器或公共 DTO/SSE。
- 定向验证：路由组成、正式入口兼容及运行交接三个文件 **41 passed，77.83 秒，退出码 0**；包含内部 V2 路由正向、缺授权回执拒绝及执行前阻断；三组结果不与旧 V4 的 24 项相加作为全量结论。无线上 Trace、Retrieval/完整回答耗时或质量变化。两个开关仍 false，未模型调用、迁移、重启、切流、全量回归、提交／推送／tag。
- 下一关必须同批补齐知识工具的 V2 精确配对过滤/活跃 Release/membership 和 Evidence 的逐候选 V2 准入，才能解除执行保护并开放正式入口；业务时效 unknown 仍不得宣称答案可交付。`P6a.4`、P6b/P6 整体未完成。

#### P6a 下一关第二小步：初始请求逐对象授权，仍非执行（2026-09-28）

- 在 `application/authorized_scope_service.py` 增加 opt-in `authorize_goal_document_subjects_v2()` 与服务端 `GoalDocumentAuthorizationDecisionV2`；复用 `_authorize_goal_instances` 的同次 ACL/上界/逐 Goal/活跃 Release 读，不修改 V1 授权方法。仅新模式强制文档绑定，即使一个 Goal 有多个对象也不回退到宽范围 Grant。每个 `(KB, document, Release)` 对照本 Goal 局部 ACL、当前快照和注册来源逐项核验，Grant 仅保存排序后的集合投影；决定另存按 Goal/subject 的精确配对与 `decision_hash`，后续消费者不得用 Grant 两列集合做笛卡儿积。
- 任一权限拒绝在读目录前整体返回 denied；任一文档身份不足只给安全候选 ID 缺项，无部分可执行绑定，也不把旧 V4 单文档 pending 当作多对象续接。旧 V1 签发、追问、知识工具、Evidence/Analysis/Delivery、SSE 和聊天入口均不变；V3 Grant 本身仍拒绝直接转执行引用。本批不是多文档端到端或业务充分性放行。
- 定向验证：原 Goal 授权、文档身份/授权、V4 文档复核/状态、运行交接六文件 **95 passed，120.71 秒，退出码 0**；新增边界断言后单独重跑 `test_multi_goal_document_authorization.py` **20 passed，2.42 秒，退出码 0**；两次有重叠，不相加。受影响 Python Ruff 通过。没有在线 Trace、性能或回答质量变化；开关仍 false，未模型调用、迁移、重启、切流、全量回归、提交／推送／tag。
- 下一门禁：V4 同 Goal 多对象澄清/续接须单独形成当前请求重新授权证明；之后才可让同一执行器消费 V2 配对回执、逐候选核 lineage 并在 Evidence 分对象累计。`P6a.4`、P6b 和 P6 整体仍未完成。

#### P6a 下一关第一小步：逐对象精确文档解析，非执行（2026-09-28）

- 按所有者本轮“继续”指示，在 `domain/agent_run/resolver.py` 新增独立 `GoalDocumentMatchV2` 与纯函数 `resolve_goal_document_subjects()`；保留 V1 匹配和澄清函数不变。每个对象都须有本 Goal 原文范围内的完整文档名称、hash 对应的精确片段，以及受授权活跃文档投影中的唯一可用身份。结果按 `subject_id` 保留 KB／Release／文档／修订／内容摘要；任一对象缺失、同名多解、片段越界或重复文档时整组无绑定并保留 `document_identity` 缺项。函数不签发 Grant，不接受跨 Goal 名称借用。
- 这是非执行的局部合同校验，**没有**将 V2 结果接入 `AuthorizedScopeService`、V4 续接、知识工具、Evidence 或正式聊天。当前 P4i 单文档 Grant 安全边界未放宽；旧入口不消费 V2 结果，不能把旧授权集合当多文档精确绑定。后续须先完成逐 `(KB, document, Release)` 授权与续接证明，再接 Execution 过滤/lineage 和逐对象 Evidence；一般主题与可信业务日期另待解决。
- 定向验证：`python -m pytest apps/api/app/tests/test_multi_goal_document_identity.py apps/api/app/tests/test_multi_goal_document_authorization.py apps/api/app/tests/test_goal_admission_context.py -q -o addopts='' -p no:cacheprovider --basetemp=.test-tmp/p6a-subject-match-final-20260928 --tb=short`：**34 passed，12.06 秒，退出码 0**；受影响 Python Ruff 通过。覆盖同一 Goal 跨 KB 两文档匹配、同名歧义、不可用文档、缺少原文片段、跨 Goal 片段借用拒绝及旧 V1 兼容。这不是跨层功能闭环、在线质量或耗时结论。配置/SSE/默认流量不变，无模型调用、迁移、重启、全量回归、提交／推送／tag。

#### P6a 下一关：同一 Goal 多对象断点审计与合同待审（2026-09-28）

- 只读审计确认 `resolver.resolve_goal_document_identities` 只接受恰好一个文档；`AuthorizedScopeService` 的每 Goal 回执/Grant 收窄为单 KB、单文档；`GoalKnowledgeSearchTool` 要求单文档身份；`GoalDocumentAdmissionContextV1` 复核单文档 lineage；`goal_governance` 要求单个候选观察全部对象。单独改计数或强拆多个 Goal 均不满足已批准语义。
- 已在原 API 契约和 ADR 写入 **Proposed、未批准** 的最小跨层方案：同一 Goal 逐对象精确文档身份集合、逐 `(KB, document, Release)` 授权和来源绑定、逐候选对象证明、逐对象 Evidence 汇集。一般主题与业务日期仍无可信生产者；当前代码继续安全澄清/拒绝，不能据此宣称原三主题问题可答。
- 现状定向验证：`python -m pytest apps/api/app/tests/test_multi_goal_document_identity.py apps/api/app/tests/test_multi_goal_document_authorization.py apps/api/app/tests/test_goal_admission_context.py -q -o addopts='' -p no:cacheprovider --basetemp=.test-tmp/p6a-multi-object-contract-20260928 --tb=short`：**31 passed，12.58 秒，退出码 0**。这只证明现有单文档及保守治理未坏，不是新合同通过。未改运行代码/配置/SSE，未调用模型、迁移、重启、切流、全量回归、提交／推送／tag；无在线 Trace、性能或答案质量变化。
- 下一门禁：所有者审核跨层合同后才可逐层实施；若不批准，保持单文档边界并继续 P6 其它独立事项。`P6a.4`、P6b 和 P6 整体均未完成。

#### P6a 第七批：精确文档对象关联，其他主题继续拒绝（2026-09-28）

- 所有者批准“只允许用户精确选定的文档身份作确定性关联，其他公司、产品、主题仍未证实”。本批仅改 `application/goal_document_admission_context.py`、`domain/evidence/{goal_admission_context,goal_admission,goal_governance}.py` 和原 `test_goal_admission_context.py`／`test_multi_goal_runtime_handoff.py`，不新建匹配器、检索器、模型或第二套 Evidence 管线。
- 生产者继续使用已授权 `GoalDocumentAuthorizationDecisionV1.document_bindings`：仅当逐 Goal Grant 恰好选中一份文档、绑定来自该 Goal 候选且 KB／Release／文档／修订与实际片段 lineage 一致时，内部准入项携带该绑定。只有 Goal 对象标签的完整 UTF-8 SHA-256 等于原文唯一精确匹配文档名 hash，且仅匹配一个对象 ID，才写入 `observed_subject_refs`；名称重复、KB 范围查询或一般业务主题不写入。来源正文、上传／检索时间不用于猜测对象或业务日期。
- Evidence 入站重核绑定和 `GoalNodeScopeBindingV1.route_plan_hash`；Goal-only 准入结果新增内部 `route_hash`，治理阶段要求与当前 RoutePlan 精确一致，防止同身份不同内容的 RoutePlan 在准入之后替换。新旧公共 Bundle、Analysis、Delivery、SSE 均不变；旧 `ingest()`/`assemble_bundle()` 不变。
- 定向验证：新证明／准入／治理测试及相邻知识工具适配器与文档入站 **46 passed，99.75 秒，退出码 0**；新证明加原去重／冲突／Coverage／充分性 **31 passed，12.00 秒，退出码 0**；两轮有交叠，不相加。受影响 6 个 Python 文件 Ruff、定向 diff whitespace 检查通过。覆盖已选文档绑定、唯一标题映射、非文档主题不映射、重复标题保守留空、文档修订／RoutePlan 证明篡改拒绝，以及现有执行器＋知识适配器（fake 相邻检索）→准入→逐 Goal Coverage 正向路径：文档对象可匹配，但 unknown 时效使其保持 limited／整体 refused。首次试跑因括号笔误在收集期 SyntaxError，修正后所有定向测试通过。无真实模型、在线 Trace、性能或答案质量结论。
- `Freshness(status="unknown")` 保持不变；精确文档身份只能证明“这条片段来自已选文档”，不能证明片段满足所有业务对象／时间要求，也不能单独放行事实回答。P6a.4 的多对象证据合并与业务充分性仍未完成。两个多目标开关仍 false，聊天 P6 阻断未解除；未迁移、重启、切流、全量回归、提交／推送／tag。

#### P6a 第六批：8／10 Goal 内部治理隔离与真实字段断点（2026-09-28）

- 只扩展 `apps/api/app/tests/test_goal_admission_context.py`：从真实两目标受控检索、入站及准入结果取一个已验证文档候选，再合成 8／10 个不同 Goal／正式要求的 Evidence 内部输入；末目标逐候选拒绝。验证新治理按实例隔离、相同正文不跨要求去重、末目标不借邻居证据、所有未知时效／未观察主题继续不 covered 且整体 refused。这是算法隔离测试，不是假装执行了 8／10 次真实工具调用。
- 字段审计：`domain/retrieval/evidence.py` 的检索项和 `domain/knowledge_base/evidence_lineage.py` 的 lineage 只提供 KB、文档、片段、Release／索引、页码等来源身份，不提供可信业务对象命中或业务生效日期。`application/goal_document_admission_context.py` 因此明确输出空 `observed_subject_refs` 和 `Freshness(status="unknown")`。原文中的 Goal subject 标签不能替代逐片段观察证明，上传／检索时间不能冒充业务日期。
- 三种接法比较：① 路由标签或文本关键词推断，快但可把不相关片段计为 covered，拒绝；② 另加模型匹配器，会增加新能力／成本及待审合同，本批不做；③ 保留已验证来源身份、未知主题／时效整体拒绝，同时先验证 8／10 隔离，本批采用。后续需所有者确定可信对象关联和业务时效的生产者及业务充分性语义，再补正式合同与实现。
- 定向 `test_goal_admission_context.py` 加旧去重、冲突、Coverage、充分性相邻集：**29 passed，7.36 秒，退出码 0**；受影响测试 Ruff 通过。无真实 8／10 请求、线上 Trace、性能或回答质量结论。P6a.4 仍未勾选；特别是“同一 Goal 多对象由不同证据分别覆盖”的判定尚未设计，当前保守规则只会拒绝，不会错误放行。
- 配置、SSE、数据库、旧公共 DTO 与聊天阻断未改；`FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1=false`、`FF_V2_MULTI_GOAL_EXECUTION_V1=false`。未重启、切流、全量回归、提交／推送／tag。

#### P6a 第五批：仅新 Goal 路径的去重、冲突、覆盖与充分性（2026-09-28）

- 修改 `apps/api/app/domain/evidence/deduplication.py`、`apps/api/app/domain/agent_run/sufficiency.py`、`apps/api/app/application/evidence_assembler.py`、`apps/api/app/tests/test_goal_admission_context.py`，新增 `apps/api/app/domain/evidence/goal_governance.py`。只提取原去重语义键及未覆盖要求 ID 规则作为共享纯函数；原冲突检测与 Coverage 计数直接复用。新 `goal-document-governance.v1` 是 Evidence 内部结果，不转换旧 Bundle，不进入旧 Analysis/Delivery 输入。
- 调用顺序：已验证的 Goal Processing + 准入结果 + 原上下文 + RoutePlan → 再核对 request/Grant/正式要求与逐项决定 → 仅已准入候选按原语义键去重、用原冲突比较器判冲突 → 按 Goal/正式要求、实际观察主题分区计 Coverage → 只在所有要求 covered 时标记 sufficient，否则整体 refused。未准入、重复或主题未证实的候选均不计覆盖；旧 `ingest()`/`assemble_bundle()` 不变。
- 真实适配器仍将 `observed_subject_refs` 留空、业务时效标为 `unknown`，因此当前两目标真实路径测试保守得到两个 admitted、零 covered、整体 refused；这是正确的安全结果，不是可交付回答。多对象证据的可信主题匹配尚未实现，不能靠 RoutePlan 标签代替观察证明。`minimum_distinct_items=1` 仅是文档要求的内部技术下界，不代表业务充分性已获审核。
- 定向验证：新真实适配路径及旧去重/冲突/Coverage/充分性相邻测试 **28 passed，6.07 秒，退出码 0**；包括拒绝准入不得计覆盖、错误请求 RoutePlan 拒绝、上下文 hash 篡改拒绝。受影响 5 个 Python 文件 Ruff 通过。没有 8～10 Goal 的本批治理专项、在线 Trace、性能或回答质量结论；不把旧批次用例数相加。
- 两个多目标开关仍保持 `false`，聊天 `MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY` 阻断不变；没有模型调用、真实 DB 迁移、重启、切流、全量回归、提交/推送/tag。下一关先补可信逐对象关联与业务时效/充分性语义，再提交 P6b 的版本化 Analysis/Delivery 投影合同；本批不构成完整 P6 放行。

#### P6a 第四批：已批准的内部准入交接证明（2026-09-28）

所有者批准仅在新 Goal 路径增加 `goal-document-admission-context.v1`，旧 Evidence/Analysis/Delivery 接口不变。本批已实现这一交接及逐候选策略判定，**尚未去重/计算目标覆盖或生成回答**。

- `domain/evidence/goal_admission_context.py`：封印 request/trace/actor/workspace、编译/batch/v3 Grant、RuntimeRef；每条候选带原节点 PolicyProof、真实 KB/文档来源、明确 unknown 时效、正式要求及 membership 收据。不复制正文、父 Grant 或可执行图；Observed subject 默认为空，未证实匹配不得计覆盖。
- `application/goal_knowledge_search_tool.py`：在现有 `KnowledgeSearchTool.retrieve_scoped` 已完成 exact membership 与访问复核后，仅在请求绑定实例上保存已验证 lineage 集合 hash/时间；执行结果成形后绑定 result hash。没有额外检索、模型、全局状态或第二个验证器。`current_orchestration_runtime.py` 把收据随原 Goal outcome 内部交接；缺正式 `governed_document` 要求的旧简化夹具不补造要求，历史 V2 checkpoint 缺原 membership 证明时不生成该上下文。
- `application/evidence_assembler.py` 新入口可选接收该内部对象并核对候选闭合、v3 Grant、逐节点实例范围、KB Release/index/doc、正式要求和收据；原 `ingest()`、`assemble_bundle()` 与旧公共 DTO 不变。注意：可信收据依赖服务端实际执行路径，单靠自洽 hash 不是 membership 事实；不接受客户端自报通过。
- `domain/evidence/{goal_admission,ingestion}.py`：同一 `EvidenceAdmissionGate` 的 Goal-only 方法调用原 `assess_provenance`、`assess_freshness`；将原 `_decide` 提为新旧共用纯函数，保持原策略快照、数据分级、过期和 limitation 判定。结果只有逐候选准入/拒绝及验证 hash，不转换为旧 Bundle，不等于需求覆盖/事实可交付。未知业务日期继续 `accepted_with_limitation`，不能作为已满足覆盖直接使用。
- 定向验证：`test_multi_goal_runtime_handoff.py` + `test_goal_document_ingress.py` **42 passed**；新 `test_goal_admission_context.py` 真实适配路径及篡改拒绝 **1 passed**；续接/旧 assembler + 新测试 **13 passed**。第一次 pytest 因默认系统 Temp 路径权限拒绝，改用仓库内独立 basetemp 后通过；Ruff 对受影响 8 个 Python 文件通过。以上轮次有交叠，**不相加为总案例数**。
- 共用准入判定补充验证：新 Goal 准入、旧 Evidence policy/data-classification **10 passed**；原 provenance/freshness/layer-isolation **11 passed**。新用例核 `unknown` 限制、策略快照不符逐候选拒绝、过期整体拒绝和收据篡改拒绝。此为 fake 相邻层的功能验证，无真实用户请求。
- 最终重跑新准入、旧 policy/data-classification、原 provenance/freshness 与续接定向集：**29 passed，20.61 秒，退出码 0**；受影响 Python 文件 Ruff 与 tracked diff whitespace 检查通过。路由实现/提示词审计未发现把 8～10 设为日常应输出数量；既有提示词规定只有独立完成条件才拆 Goal，三主题资料查询保留为单 Goal 多对象。本批不因文档口径而加入固定 2/3 上限，避免误截断真实复合请求。
- 路由理解合同与 8/10 实例执行隔离定向重跑：**29 passed，9.48 秒，退出码 0**；仍是结构/执行 fake 验证，不代表真实模型理解质量或完整 P6 回答。

风险/下一关：已复用原候选准入规则，但准入结果还没有去重/冲突/逐 Goal 覆盖/充分性，不能交付事实；V2 原 checkpoint 证明缺失仍不可进入该准入路径。没有在线 Trace、性能或回答质量结论；两个多目标开关仍 `false`，未重启、切流、提交/推送/tag。下一批应接逐 Goal 覆盖与整体证据不足拒绝，不解除聊天 `MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY`。

#### P6a 第三批：限制保留、共享覆盖计数与准入合同（历史记录）

本批原目标是接完整证据准入/覆盖。核对真实输入后确认：Goal result 只有来源/范围 hash、类型化正文和限制，没有旧 Evidence 准入所需的完整 runtime/policy/provenance/freshness 与对象观察证明。RoutePlan/QueryEnvelope 不能自动补成所有这些字段；旧 ScopeGrantRef 转换仍禁止。故按已批准收敛范围先完成两个局部代码改动，并提交确切字段合同，不强行创建“已治理结果”。

- 修改 `apps/api/app/domain/evidence/goal_documents.py`：候选保留原结果 `limitation_codes`，V1 与 V2 续接一致；限制只属于本 Goal 并参与候选输出 hash。
- 修改 `apps/api/app/domain/evidence/coverage.py`：提取 `coverage_from_admitted_ids` 供现有 Coverage 调用，保留先按 requirement/evidence_kind/subject 匹配的步骤、五种状态优先级/原因/合法输入的封印算法；拒绝重复 ID 和不闭合分区。它不是准入、语义关联或充分性判定，不接 raw candidate 冒充 admitted item；新 Goal 治理消费者尚未接入。
- 扩展原 `test_goal_document_ingress.py` 与 `test_evidence_coverage_v1.py`，没有新增测试文件或实验系统。旧 coverage 基线 **4 passed，2.23 秒**；最终 `python -m pytest apps/api/app/tests/test_evidence_coverage_v1.py apps/api/app/tests/test_evidence_assembler.py apps/api/app/tests/test_evidence_deduplication_v1.py apps/api/app/tests/test_goal_document_ingress.py -q -o addopts='' -p no:cacheprovider --tb=short`：**52 passed，67.57 秒，退出码 0**。其中 Coverage 单测构造 **8 或 10 条同证据类型、不同对象的 `EvidenceRequirementSpec`**，只给前 7 或 9 条提供已准入证据，验证最后一条仍为 `missing`；它不构造 Goal，不能证明 8/10 个 Goal 的端到端覆盖。另一个文档入站测试构造 8 或 10 个独立 Goal，验证候选的 goal/requirement/document 身份不串用，但尚未进入完整准入和充分性判定。其余测试覆盖五态/封印、重复分区、V1/V2 限制保留和原入站/续接/去重/assembler。受影响四个 Python 文件 Ruff 与定向 whitespace 检查通过。
- 原 API 第 4 节与 ADR 中提交 **Proposed `goal-document-admission-context.v1`**：复用已有 RuntimeRef/PolicyProof/SourceProvenance/Freshness/TemporalScope 值对象，加上精确结果/membership 收据与正式要求关联；共享父身份，不复制正文或图。每个字段明确可信生产者、缺项拒绝/unknown、续接及清理规则。**待所有者审核；未新增该 DTO，未宣称完整准入/coverage/sufficiency 已完成。**

实际调用变化仅为 `旧 Coverage 对象匹配 → 共享纯计数`，和 `Goal 结果限制 → 原新候选`；没有新增检索/模型/存储调用或第二套治理。完整准入前的跨层新增证明是下一检查点，不能把调用算法通过当成授权/来源准入通过。

旧 Evidence/Analysis/Delivery 公共接口、配置、SSE、数据库不变。两个多目标开关仍 false；未重启、迁移、切流、提交/推送/tag。没有在线 Trace、时延、回答质量结论。先经所有者审核最小增量，再继续完整准入与充分性，不重新扩建旧 Evidence。

#### P6a 分步骤第二批：续接证明与当前 scopes（历史记录）

本次“分步骤做完 P6”按原清单推进，不把全阶段当作一次大重写。当前顺序为：① 原续接证明交接与文档候选校验；② 完整来源/membership/策略准入及逐需求 coverage/sufficiency；③ 审核并实施 Goal 专用 Analysis/Delivery 交接，形成真实知识问答闭环；④ 目录、全文、比较、订单/产品导出、报告各自独立补齐。旧公共类型不扩散修改，真实未支持项明确保留，不以 fake 调度冒充具体能力。

**本批实现（步骤①）**：

- `application/{orchestration_runtime,current_orchestration_runtime}.py`：内部 outcome 增加已绑定 scopes 与已审计原 checkpoint，幂等重试返回新 scopes；不新增取源调用。终态删除密文不延后，内部原证明沿用既有请求 release/容量/TTL 生命周期。
- `application/goal_continuation_service.py`：新增纯回执校验，复用原 restoration 判定；分别在回执生成和当前评估时复核，精确比对原结果与引用，不仅验证当前 hash。
- `application/evidence_assembler.py`、`domain/evidence/goal_documents.py`：新文档入口显式接受带完整证明的 V2，候选保留 continuation_ref；失效结果无事实，缺证明/跨会话/改载荷/过期拒绝。非知识续接缺专用当前来源证明仍明确不支持。旧 ingest/Bundle/Analysis/Delivery/SSE 无变化。
- 扩展原 `test_goal_document_ingress.py`、`test_goal_continuation.py`、`test_multi_goal_runtime_handoff.py`，没有新增测试平台或实验文件。8/10 Goal 校验复用后不增加工具执行；真实知识适配的候选验证直接使用运行时 outcome，不再为测试再次绑定来源。

**调用链变化**：既有 runtime 绑定/读取 → 内部 outcome 保留 scopes/原证明 → 新 Evidence 入口复用纯续接校验 → 原共享文档规范化。没有让 Evidence 调存储/工具，没有复制调度或旧治理规则；正式聊天仍受 `MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY` 保护。

**验证记录**：首轮 43 passed / 6 failed（157.62 秒），6 个失败均为拒绝路径测试误按 ValueError 捕获既有 PermissionError 子类；修正异常预期、不放宽拒绝条件，并增加 8/10 Goal 校验。最终 `python -m pytest apps/api/app/tests/test_goal_document_ingress.py apps/api/app/tests/test_goal_continuation.py apps/api/app/tests/test_multi_goal_runtime_handoff.py apps/api/app/tests/test_evidence_ingress_port_v1.py apps/api/app/tests/test_evidence_assembler.py -q -o addopts='' -p no:cacheprovider --tb=short`：**61 passed，164.80 秒，退出码 0**。受影响 8 个 Python 文件 Ruff 通过，定向 diff whitespace 检查通过（操作手册既有 CRLF 提示保留）。其中 8/10 Goal 为本地类型化工具样本，不代表具体全文/订单等能力已实现。

本批没有在线 Trace、性能或回答质量结论，没有模型调用、真实 DB 迁移、重启、切流、全量回归、提交/推送/tag。两个多目标开关实查仍 false；没有新开关。完整 membership/策略准入与下游具体合同仍是后续必要工作，不能把此步骤记为 P6 全部完成。

#### P6a 收敛落地第一批（历史记录）

所有者要求旧接口不动，禁止因多目标而让旧模块全面升级。本批实施范围是**有真实类型化来源绑定的文档候选规范化**，不是新治理系统或最终回答。

| 实际文件范围 | 改动 | 对旧消费者的影响 |
| --- | --- | --- |
| `application/evidence_assembler.py` | 新增独立静态文档 Goal 入站 | 原 ingest/assemble_bundle 参数及返回类型不变 |
| `domain/evidence/goal_documents.py` | 重验已有编译、v3 Grant、结果及来源范围，输出待准入候选和节点分类 | 新多目标入口专用；不产生旧 Bundle，不进入旧 Analysis/Delivery |
| `domain/evidence/normalizers.py` | 提取原文档内容映射供两入口共用 | 字段含义和旧 normalizer 输出保持不变 |
| `domain/retrieval/snapshot_validation.py` | 提取同一 snapshot lineage 判断 | 原 pack 校验接口不变，不另写一套版本判断 |
| `application/multi_goal_execution_context.py`、`goal_knowledge_search_tool.py` | 在原请求绑定回执中返回现成 `knowledge_scopes`，默认空保持其他工具兼容 | 不读新数据，不改主调度器和旧工具接口 |
| `test_goal_document_ingress.py`、既有多目标结果测试 fixture | 真实知识适配器+fake 相邻数据、8/10 目标、串目标/版本/空/失败及旧入口拒绝 | 定向功能检查，不新增实验体系 |

已经能够核对整个 batch/节点/Goal/requirement、父及逐目标 Grant、actor/request/trace/Release、预算、当前快照有效期和片段的 KB/文档/index 归属。失败/空目标没有候选，不向邻居借事实；未执行需求仍由原 compilation 保存。新入口不读数据库、检索、模型或会话。

本批**不**声称 Evidence 准入完成：未调用准入/coverage/sufficiency/Citation，完整 membership 与策略证明仍要进入现有治理规则；跨轮 batch V2 暂显式拒绝，必须核对原结果证明后才可支持。没有接正式聊天，也没有为了演示而解除 `MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY`。旧公共 DTO、Analysis、Delivery、SSE、前端、配置均未改。

验证：首轮 6 例失败、11 例通过，失败均来自候选 hash 的嵌套模型未序列化；改为 canonical JSON 字段后，新入站＋旧入站/assembler/KB 快照 **34 passed（59.24 秒）**，多目标原执行/真实适配交接＋旧 Delivery v1/v2 **40 passed（63.43 秒）**。补上新输出分区约束后，新入站＋既有 Coverage/去重 **24 passed（58.78 秒）**，其中 17 例为复跑；共 **81 个不同定向用例通过**，退出码均为 0。均使用 `python -m pytest <上述定向文件> -q -o addopts='' -p no:cacheprovider --tb=short`。受影响 8 个 Python 文件 Ruff 和定向 diff whitespace 检查通过（操作手册有既存 CRLF 提示）。没有真实模型/数据库问答或在线延迟/质量结论。下一批就在此入口补齐真实来源/准入与续接证明，再接新多目标下游，不重新建设旧 Evidence。

#### P6a 启动批次：真实能力与首个合同断点（2026-09-28）

所有者已授权开始 P6。按本计划“先提交能力清单”完成以下代码审计；不沿用 P0 的旧接线状态，也不以工具同名推断已可执行。

| 目的/阶段 | 已证实可复用的代码 | Goal 发布/本地状态 | 本批确认的缺口 |
| --- | --- | --- | --- |
| 知识片段问答 | `goal_knowledge_search_tool.py`、`KnowledgeSearchTool.retrieve_scoped` | container 在执行开关后唯一发布的真实 Goal 工具；开关 false | 已有精确 KB/文档执行，但 Goal batch 未进入 Evidence，不能称最终问答完成 |
| 普通用户查资料目录 | `knowledge_base_operations_service.py:get_document_catalog` 的目录值对象；授权快照的已发布文档身份 | 未发布普通查询目录适配器 | 现有方法是管理授权，目录还包含 pending_activation；不能直接用于 QUERY 用户或声称全量已收录清单 |
| 指定知识库制度全文总结 | `TemporaryAttachmentFullTextTool`、已有全文 Analysis/Delivery 构件 | 未发布知识库全文 Goal 工具 | 原全文工具只允许 actor/session-owned 临时附件；不能拿知识库文件 ID 冒充附件 |
| 制度版本比较 | 已确认文档身份/版本复核、已有 Analysis 比较构件 | 未发布通用制度版本比较适配 | 活跃 Release 不等于“最新有效版”；两版全文与比较证据未接；知识工具明确拒绝消费依赖结果 |
| 订单查询 | `BusinessLookupTool`、原 DB 查询和字段映射 | 旧执行模式具备，Goal 工具集合未发布 | 必须适配逐 Goal 查询/来源/实体/行列范围，不得传请求级并集或把 v3 Grant 投影旧上下文 |
| 产品清单导出 | `ReportDeliveryExportServiceV1` 等渲染/导出构件 | 未证实产品业务 Goal→批准数据源/字段绑定 | 文件生成器不是产品数据查询能力；待核实来源、字段权限与输出类型，不硬编码业务语义 |
| 报告 | 现有已核验快照与 Delivery 报告/导出 | `delivery_only`，无报告 Execution 节点 | `ReportGenerateTool` 实际返回 REPORT_REQUIRES_VERIFIED_SNAPSHOT；通用多 Goal 已核验输入尚缺 |
| Evidence / Analysis / Delivery | `EvidenceAssembler`、准入/coverage/sufficiency/Citation、Analysis handoff、Delivery v1/v2 | 旧正式能力存在，Goal 批次不兼容 | Evidence 旧批次/授权证明、Analysis 单 bundle、Delivery 单输出不能直接承接新 Goal 身份；需显式版本合同 |

**本批输出**：已在原 `docs/api/multi_goal_routing_v1.md` 第 4 节补充 P6a 字段/来源/续接/状态/失败/预算/回退合同，在原 ADR 增加 Proposed 决议；没有新建重复方案、实验或测试文件。建议先批准 Execution→Evidence 入站，继续复用原治理算法；逐目标 Analysis/Delivery 的具体投影作为紧随其后的审核点，不擅自拼接旧答案。

**验证记录**：`python -m pytest apps/api/app/tests/test_evidence_ingress_port_v1.py apps/api/app/tests/test_multi_goal_scope_grant.py apps/api/app/tests/test_delivery_contract_v1.py apps/api/app/tests/test_delivery_contract_v2.py -q -o addopts='' -p no:cacheprovider --tb=short`：**46 passed，5.93 秒，退出码 0**。这是现有相邻合同/授权边界检查，不是 P6 新功能通过、真实模型质量或性能结论。无运行代码/DTO/配置修改、无数据库迁移/重启/切流、未提交/推送/tag。

- [x] P6a.1 核对真实能力与旧消费者，提交能力清单。
- [x] P6a.2 提交逐 Goal Evidence 最小交接合同与复用/回退方案。
- [x] P6a.3 所有者确认按“旧接口不动、共享治理算法、只扩展新多目标路径”推进；首批收敛为文档候选入口，完整提案不作自动实施许可。
- [x] P6a.4a 实现文档候选入站、逐目标绑定与共享规范化；不修改旧公共合同。
- [x] P6a.4b V2 原证明/当前来源交接、复用现有续接判定、8/10 Goal 定向校验；不等于完整准入或正式交付。
- [x] P6a.4 代码实现有类型、有来源证明的入站、审核主题归属、逐对象覆盖隔离及原回执续接；8/10 定向合成隔离已验证，真实工具专项另列验收门禁。
- [x] P6b 提交并实施逐目标 Analysis/Delivery 版本与正式聊天消费；来源/日期准入不足仍整体拒绝事实交付。
- [x] P6c～P6g 按所有者批准的首版边界接线：完整目录、TXT/Markdown 全文、受治理订单、通用 HTML 制品；历史比较/真实产品导出明确未就绪，未冒充已实现业务能力。
- [ ] P6 真实验收：真实审核日期/主题与活跃 Release、原认证会话及受控模型、已批准 QueryCatalog/真实 SQL，以及日常 2～3 与极端8/10混合对话；不以首版代码或开关启用代替。

**先提交能力清单，再实施 P1 已审核部分**：

| 目标 | 最小实现/适配 | 不允许的替代 |
| --- | --- | --- |
| 查找资料 | 复用文档目录/发布清单，按查询权限和主题筛选，返回文件版本、可见元数据、分页/覆盖范围 | 将 Top-K 正文命中说成完整目录；暴露管理端未发布/停用资料 |
| 总结指定制度 | 复用文件读取与已有分析能力，明确完整性与版本 | 只读少数片段却声称全文总结；将临时附件工具直接当作有权读任意知识库文件 |
| 比较制度版本 | 准确绑定两版文档，经 Evidence 和 Analysis 比较 | 把业务指标比较工具当作文档比较；按上传时间擅自选“最新有效版” |
| 查询订单 | 复用已有业务查询与字段映射，缺编号时澄清 | 让模型补造编号或 SQL |
| 导出产品清单 | 使用已授权的产品清单来源与现有导出边界；核对是否已具备真实执行能力 | 因存在 report/export 名称就声称产品导出已完成 |
| 生成报告 | 使用对应内容类型的已核验结果和 Delivery 报告能力 | 直接调用当前拒绝未核验输入的占位工具；套用仅支持业务分析的报告模板 |

**文件入口**：`knowledge_base_operations_service.py`、`agent_tools.py`、`tool_payload_adapters.py`、现有附件/文档分析策略、报告与导出模块、`delivery_planner_v1.py`、`domain/agent_run/answer_view_model.py`。P0/P1 中补充确切新增文件路径后再实施新能力。

- [x] 已批准首版能力分批接线；未批准或无受控来源的能力保留明确不可用。
- [x] Evidence/Analysis 逐目标关联已实现并定向核验，不借用兄弟目标事实。
- [x] 正式交付保留逐需求序号和完整终态；只用固定安全原因，不暴露内部授权细节。
- [x] 目录列表、查询结果与通用HTML报告制品已接线；真实来源与模型交付另待验收。
- [x] 已批准首版实现完成，仍不将定向fake/隔离浏览器证明称为真实业务端到端完成。
- [x] 本批公开SSE/前端DTO保持原合同；制品链接复用原安全渲染链，未新增事件字段。

**通过条件**：已实现能力有真实受控执行证据；未实现项清楚列出；所有用户目的均有最终状态。

### P7：专项验证、可观察性与受控启用

**新增**：`scripts/smoke/multi_goal_routing_v1.py`、`docs/reports/2026-09-24-multi-goal-routing-verification.md`。

- [ ] 为每请求记录需求数、候选目标数、正式目标数、逐目标状态和原因，以及目标到计划节点/结果的映射。
- [ ] 沿用现有受限重放与审计；普通日志不记录完整问题、文件内容、凭据或未经授权的语义原文。
- [ ] 独立校验“原始需求→理解目标→执行或未执行说明”的覆盖；不能只比较模型自己输出的目标数就声称无遗漏。
- [ ] 先用 fake 工具跑组合流程，再用隔离数据和现有模型跑少量真实调用；使用脱敏/合成样例，不上传未获授权的业务材料。
- [ ] 真实模型测试保存模型/提示/配置版本、逐案例差异、目标召回与误增、条件匹配、依赖边准确性及路由耗时；固定候选测试单独报告。
- [ ] 正式阈值和上线由所有者审核。建议确定性隔离/授权/兼容测试全部通过；真实样例不得有静默遗漏、串条件和越权，质量/时延门槛在 P1 约定，不事后调低。
- [ ] 增补操作手册、开关及回退说明；完成开启、关闭、超时、故障、澄清续接和依赖部分失败定向验证。
- [x] 2026-09-30所有者已明确授权打开九旗，本地已启用并重启；实际生产流量切换未授权。

## 5. Feature Flag 与兼容标准

建议两个主阶段开关，名称在 P1 核对是否已有可复用项后冻结：

- `FF_V2_MULTI_GOAL_UNDERSTANDING_V1`：新目标理解与逐目标解析契约。
- `FF_V2_MULTI_GOAL_EXECUTION_V1`：已审核目标的逐目标能力绑定和组合执行，依赖前一个开关。

新增资料查找等运行能力按仓库标准独立声明开关，禁止用大开关绕过数据控制。两个候选名本计划**尚未写入配置，也未启用**。

每个实际引入的运行开关必须同步：

1. `apps/api/app/core/config.py`：类型明确，默认 false。
2. 根 `.env`：按当前阶段意图显式配置，紧邻中文注释写清用途、依赖、数据边界、关闭效果；未审核启用前 false。
3. `.env.example`：同名、安全默认 false、中文注释，不含凭据。
4. `apps/api/config/application.local.yaml` 与 `application.example.yaml`：完整镜像；YAML 本身不能暗中启用能力。
5. 真实运行入口：关闭恢复旧行为；启用依赖不全应明确失败，不静默换供应商/绕过校验。
6. 定向测试：默认关闭、配置同步、依赖检查、启用、关闭回退、旧数据读取及在途/已保存新版本计划的兼容。

不得增加只出现在健康检查上、没有实际行为边界的开关。

## 6. 定向测试执行清单

所有命令在仓库根 `E:/TraeWorkStation/enterprise-rag-v2` 执行。下面的新测试路径是 P2～P5 的计划产物，创建前不要当作已经存在。若 conftest 对临时目录有要求，沿用当前仓库惯例，不改测试隔离规则。

### A. 开始前与理解改造后：现有相邻测试

```powershell
apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_understanding_candidate_v1.py apps/api/app/tests/test_query_understanding_prompt_v1.py apps/api/app/tests/test_goal_routing_service.py apps/api/app/tests/test_route_plan_validator.py -q
```

预期：基线结果如实记录；改造后原有受影响行为通过。发现既存失败要区分，不为变绿删除断言。

### B. 新任务理解、逐目标参数与澄清

```powershell
apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_multi_goal_understanding_contract.py apps/api/app/tests/test_multi_goal_slot_isolation.py apps/api/app/tests/test_multi_goal_clarification.py tests/evaluation/test_multi_goal_routing_v1.py -q
```

预期：目标数量/实例、对象、条件、依赖、未支持需求保留和上限规则通过。

### C. 编译执行与原有隔离边界

```powershell
apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_multi_goal_execution_compilation.py apps/api/app/tests/test_multi_goal_result_binding.py apps/api/app/tests/test_goal_execution_resolver.py apps/api/app/tests/test_execution_plan_validator.py apps/api/app/tests/test_execution_scope_binding_v1.py apps/api/app/tests/test_composite_entity_scope_isolation.py apps/api/app/tests/test_plan_executor_v2.py -q
```

预期：计划逐目标可追溯；跨目标/用户/来源/字段隔离、预算及失败传播通过。

### D. 冻结路由策略兼容与真实模型验证

```powershell
apps/api/.venv/Scripts/python.exe -m pytest tests/evaluation/test_query_understanding_v1.py -q
```

预期：原冻结文件与哈希不变，受影响兼容边界通过。此命令不调用模型，不能作为模型准确率证据。

P7 新脚本必须明确区分以下两种模式，参数为计划接口，实施时写入脚本帮助和报告：

```powershell
apps/api/.venv/Scripts/python.exe scripts/smoke/multi_goal_routing_v1.py --mode contract --cases tests/evaluation/multi_goal_routing_cases_v1.jsonl
apps/api/.venv/Scripts/python.exe scripts/smoke/multi_goal_routing_v1.py --mode model --cases tests/evaluation/multi_goal_routing_cases_v1.jsonl --limit 12
```

第二条只在批准使用的模型与数据边界下调用；小样本先覆盖日常 2～3 意图的独立、同类异对象和有依赖场景，再加入单目的多对象、8/10 目的压力样本及失败情形，不进行全库真实回放。输出不含敏感提示或原文。

如涉及 UI，只运行对应组件/解析器的 Vitest 定向文件和必要类型检查，不运行全量前端回归。新增能力的测试文件和命令在各批完成报告补充。

## 7. 验收矩阵与完成口径

| 编号 | 场景 | 判定 |
| --- | --- | --- |
| G01 | 单目的、多主题 | 一个语义目标保留全部对象；内部检索次数可大于 1 |
| G02 | 日常 2～3 个独立意图 | 按各自完成条件识别全部意图，不漏识别、不误拆误并；保留目标实例和交付要求，参数齐备后独立调度 |
| G03 | 有依赖子任务 | 前后顺序、输入引用及失败传播正确 |
| G04 | 同类型不同对象/时间 | 不按类型去重，不串客户/时期/订单/文件 |
| G05 | 极端输入：8 / 10 个目的 | 压力检查无遗漏、无虚构、无悄悄压缩；预算不足明确状态，不作为日常请求数量要求 |
| G06 | 部分缺参数 | 定位到对应目标，其他目标不被删除；按已审核部分执行策略处理 |
| G07 | 部分能力不支持 | 保留原要求；不伪装成已执行或知识问答 |
| G08 | 权限拒绝/变更 | 无越权调用；续接重新验证权限；依赖项明确受阻 |
| G09 | 模型失败/无效输出 | 明确不确定或失败，不从残缺 JSON 自动拼出可执行任务 |
| G10 | 澄清/追问 | 引用已有唯一上下文，正确更新目标，避免无故重复执行 |
| G11 | 范围、来源与版本 | 各目标绑定精确范围；最新/旧版语义不靠模型猜测 |
| G12 | 关闭开关 | 单目标旧链路、日志及必要历史数据保持可用 |
| G13 | 执行/交付一致 | 每个需求最终有交付或明确未执行状态；不把 fake 测试当真实能力 |

完成报告必须分别标明：

- 契约/规则已验证、真实模型已验证、真实工具已验证、仅 fake 验证、未实现。
- 所有开关及当前 `.env` 值、依赖、是否需要重启、回退方法。
- 测试命令、通过/失败数、真实失败案例、未解决项。
- 是否获得契约审核、质量门槛审核及启用许可。

**禁止的完成表述**：增加了 goals 数组就称“支持任意多目的”；模型输出 10 个目标就称“10 个目标执行完成”；存在 DAG 调度器就称“自然语言依赖理解已准确”。

## 8. 执行进度与下一对话交接

| 阶段 | 状态 | 产物/记录 |
| --- | --- | --- |
| P0 基线 | 已完成（静态审计＋定向测试） | [只读基线](../reports/2026-09-24-multi-goal-routing-baseline.md)；无真实模型/工具结论 |
| P1 设计及所有者审核 | 已完成；三项语义获所有者确认 | [ADR](../decisions/2026-09-24-multi-goal-routing-and-execution.md)＋[跨层契约](../api/multi_goal_routing_v1.md)；未改运行代码/开关、未切流 |
| P2 专项样例/测试 | 已完成（4 个预期红灯，其他定向检查绿） | [专项案例](../../tests/evaluation/multi_goal_routing_cases_v1.jsonl)、[案例校验](../../tests/evaluation/test_multi_goal_routing_v1.py)、[待实现契约测试](../../apps/api/app/tests/test_multi_goal_understanding_contract.py)；非冻结 Gold |
| P3 多目标理解 | 候选入口已接线并获授权本地启用；真实门禁未过 | 一次 v2 候选经逐目标确定性解析，8/10 同类实例保留；真实模型效果、通用目录投影与质量门禁未验证，不可宣称在线支持 8/10 目的 |
| P4 逐目标条件/授权/澄清 | 路由/续接及 P5 代码交接完成；本地启用 | v3/v4 真实版本交接、混合澄清、不透明 checkpoint 引用与当前授权复核；缺权威版本继续澄清，多目标附件按批准边界拒绝；非浏览器验收 |
| P5 能力绑定/组合计划 | 编排与正式接线实现完成，149 项定向检查通过；待所有者验收 | 同一执行器、真实知识适配、独立/依赖节点及跨轮完成结果复用；报告不越过 Analysis；P6首版交付已接线；真实业务验收未过，不能宣称完整多目标业务能力通过 |
| P6 最小能力/目标交付 | 已批准首版接线与定向验证；九旗已获授权本地启用；真实门禁未通过 | 日期/主题审核清单、原回执续接、逐目标来源、完整目录、TXT/Markdown 摘要、治理订单和原子 HTML 制品；未知日期拒绝，未批准订单目录本地隔离。历史比较/真实产品导出不可用；API ready，待真实发布、模型、批准 SQL 和业务对话验收 |
| P7 验证/启用审核 | 未开始 | — |

### 2026-09-29 P6a V5 最终交接批次

- 所有者已批准内部 `route-plan.v5` 有序逐对象来源封印和版本化 handoff。原 `RoutePlanService` 在显式选择多文档但有缺项时打开 V5；追问仅补锁定 subject、当前请求重新授权全部对象，最后一轮先构建 V2 当前实例 Grant、V5 RoutePlan 和 `multi-goal-route-handoff.v2`，再 CAS 关闭状态。原编译器、同一执行器、V2 知识工具及 Evidence 路径复用；V3/V4、公开 SSE 不变。
- 定向测试：V5 状态/授权/RoutePlan/编译/入口 7 passed；相邻 V3/V4 组合/原上下文/ V5 状态 37 passed。旧入口测试对“缺项直接失败”的断言改为“可澄清但不可执行”，不放宽 Grant 或 Release。完整受影响子集的最后结果以本批进度记录为准；无全量回归、真实模型/真实文档事实回答、流量切换、提交或推送。
- 待办：真实文档缺与当前 revision/活跃 Release 绑定的明确生效日期，Evidence 仍拒绝事实回答；普通主题来源归属与 P6c～P6g 能力适配未完成，不能宣布 P6 完成或默认启用。两个原开关保持 `false`；首次部署仍需现有迁移、密钥与 API 重启，关闭开关可回滚到旧路径。

### 2026-09-29 P6 业务日期发布链只读核对

- 真实发布入口是 `KnowledgeBaseOperationsService.publish_pending_content`：核对候选 `content_version_id/manifest_hash`，构建索引及待激活 Release，验证后切换活跃指针。管理页 `KnowledgeView.vue` 当前从 readiness 生成发布请求，没有逐文档业务生效日期输入。`DocumentRevision` 与内容 manifest 记录 revision/content hash，但核心 `KnowledgeBaseRelease.manifest_hash` 不含业务日期。
- 当前 `KnowledgeBaseEvidenceLineageV1` 已有 KB、Release、文档、revision、content hash，可作为精确读取键；`build_goal_document_admission_context` 仍给所有文档 `DOCUMENT_BUSINESS_DATE_UNKNOWN`。既有 membership 检查核原文件身份，不构成业务日期审核记录。上传、审核、索引、chunk 的时间或 `effective_date` 不得替代审核录入日期。
- 独立不可变发布审核清单（锚定核心 Release manifest hash）与升级核心 Release 合同两种设计尚无仓库内的最终所有者决定。确认前不修改核心 Release 语义或将日期标为 `known`；旧文档仍可发布且缺日期仍拒绝事实回答。普通主题也没有可信逐片段 subject 归属，不能以词面重合借用其它目标证据。
- P6c 目录可复用 `AuthorizedKnowledgeBaseSnapshotService.capture(..., include_document_identities=True)` 已受 Grant 约束的活跃 Release、启用文档身份；它尚不提供普通查询的目录 Goal、主题筛选、分页/覆盖范围或 Delivery 形状。管理端 `get_document_catalog` 混合工作头和待激活条目，不能直接作为普通用户结果。下一步应从前者接入原执行器，并明确目录结果的受治理交付合同，不把 Top-K 片段或管理目录伪装成完整清单。
- 本批为只读代码/合同核对与计划记录。定向复核 `test_goal_admission_context.py` 中来源封印和精确文档标题两例：**2 passed、5 deselected**；新增记录段落无尾随空白。计划文件当前是已有未跟踪文件，`git diff --check` 不覆盖它。未运行迁移、真实模型/工具、浏览器或全量回归，未切流、提交、推送或打 tag。下一批在设计选择确认后，于现有发布审核入口补版本化记录、迁移、活跃 Release 精确绑定、Evidence 准入和定向测试；P6 状态不变。

### 2026-09-29 P6 业务日期清单局部接线批次

- 以不改变核心 Release 合同的独立 `release-business-date-review.v1` 落地默认关闭的局部实现；所有者已批准日期语义，独立清单与升级核心 Release 的设计选择仍待其复核。新增 Alembic `0053`、不可变清单表和读写适配；逐文档记录日期、审核人/时间及 revision/content hash，绑定待激活 Release/content manifest，旧无日期发布兼容。发布审核请求精确核候选身份并在激活前保存；前端仅在 readiness 开关开启时显示逐文档原生日期输入。
- 新 Goal 候选只从当前活跃 Release 的清单读取；Evidence 准入前再核一次。缺记录仍 `DOCUMENT_BUSINESS_DATE_UNKNOWN`，任何篡改/错版/撤销/变更安全拒绝。不读取 chunk `effective_date` 或上传/审核时间，不改旧核心 Release hash、旧 V3/V4、旧 SSE。开关 `FF_V2_KB_BUSINESS_DATE_REVIEW_V1` 的根 `.env`、示例和两份 YAML 均为 `false`，依赖 Release 管线、迁移和 API 重启；关闭可回到 unknown。
- 定向验证：存储/配置 **2 passed**；发布审核服务 **12 passed**；Goal Evidence/聊天相邻四文件 **43 passed**（与前两组有重叠，不相加）；迁移相邻 **9 passed**；前端 `KnowledgeView.test.ts` **39 passed**，`vue-tsc --noEmit` 和受影响 Python Ruff 通过。第一次从仓库根运行 Vitest 被无权读取的既存临时目录阻断，改在 `apps/web` 目录运行后通过。没有执行真实数据库迁移、真实模型/真实资料事实回答或浏览器验收；无全量回归、切流、提交、推送、tag。P6 保持未完成；后续仍需所有者复核设计选择、真实发布/检索小样本验证、普通主题逐目标来源和 P6c～P6g。

### 2026-09-29 P6 日期复核与目录能力边界

- Evidence 前业务日期复核现检查同一节点、同一文档及 Release 的**全部**片段；任一片段失去当前活跃 Release 的可信日期即拒绝。活跃日期读取也核表事实的精确索引版本。对应 Goal 准入定向 **8 passed**、存储/配置 **2 passed**，Ruff 通过。Alembic head 空库测试已显式核新审核表和不可变触发器，迁移相邻 **9 passed**，Ruff 通过；测试使用临时库，未对实际运行库迁移。
- P6c 现有 `GoalKnowledgeSearchTool` 只返回 `document_excerpts.v1` 的 Top-K 检索证据；`AuthorizedKnowledgeBaseSnapshotService.capture(..., include_document_identities=True)` 则能读取当前 Grant 限定、活跃 Release 的完整文档身份，但当前仅用于执行绑定且无目录工具结果、主题筛选、分页/覆盖范围及 Delivery 列表合同。不能把现有片段结果称为完整目录；若以 `output_intent=list` 接目录，须先审定独立的版本化 Execution→Evidence→Delivery 合同及目标局部来源关联，再按新能力开关与定向门禁实施。P6c 仍未完成。

### 2026-09-29 P6c 显式目录用途与发布主题标签局部批次

- 所有者批准现有知识 Goal 的显式 `document_catalog` 用途，普通 `list` 保留事实列表语义；候选、RoutePlan 的共同类型及理解提示已更新，RoutePlan 不允许把普通 `list` 的来源伪造成目录。理解/RoutePlan 定向 **27 passed**，Ruff 通过。未发布目录工具或目录交付。
- 所有者批准发布审核逐文档主题标签。现有不可变审核表的 `release-document-review.v2` 可封存标签、审核人/时间及文档 revision/content hash；审核日期可同时封存，旧 v1 日期清单仍可读。发布请求和管理页加入原生标签输入，`FF_V2_KB_DOCUMENT_TOPICS_V1` 在根 `.env`、示例及两份 YAML 均 `false`；关闭拒绝新标签录入，读取仅认当前活跃 Release 的精确记录。发布/存储定向 **15 passed**，Ruff 与 `vue-tsc --noEmit` 通过。尚未把主题证明传入 Goal Evidence、目录执行及 Delivery，也未对真实资料做在线验证；P6 未完成。
- 本批新增内部 `goal-document-admission-context.v3`，普通 KB 主题只从当前活跃 Release 的逐文档审核标签精确产生 `observed_subject_refs`；证明含候选 ID、条目与清单 hash，并在 Evidence 准入前重读。逐主题 Coverage 沿用 V2 规则，Evidence 的实体引用仅取该候选实际命中的主题；独立普通失败的部分交付也接受已核验 V3。旧 V1/V2 证明及公开 SSE 不变。准入/发布相邻 **24 passed**、路由合同 **27 passed**、运行/聊天相邻 **45 passed**，Ruff 与范围内 `git diff --check` 通过；这些均为 fake/SQLite 验证，未接目录工具，真实事实仍因日期缺失拒绝，P6 未完成。
- 已接 `knowledge_catalog` 内部工具到原编译器/执行器（`FF_V2_KB_DOCUMENT_CATALOG_GOAL_V1=false`）：显式目录意图才选该能力；同次授权活跃 Release 全清单再读后输出 `document_catalog.v1`，超过 1000 条显式拒绝，不把 Top-K 当完整目录。知识全文摘要/比较/导出/报告尚无对应能力时逐目标 unavailable，不让 Top-K 冒充。执行器/解析器相邻 **42 passed**、发布/准入相邻 **24 passed**，Ruff 与范围内 `git diff --check` 通过；均为 fake/SQLite。无目录 Evidence/Analysis/Delivery 消费，故聊天不会交付目录，P6c 仍未完成。
- 所有者确认订单只以运行时启用且经审核的 QueryCatalog 为准，沿用现有 `DbResultDTO`、数据源和字段权限，缺完整 RD 订单号先澄清；示例 `sales_order_detail` 不能视作生产许可。产品清单来源/字段未定，仅可保留目标并说明能力未就绪，合成格式测试不可导出似真的空清单。“最新有效制度”无权威排序，历史版普通用户读取未获授权；未明确两版身份按 `version_basis` 澄清，身份明确但历史全文合同缺失时说明暂不可执行。后续 P6e～P6g 依此实施。

### 2026-09-29 P6c 目录交付与 P6d–P6g 安全状态增量

- 纯目录批次已接回原正式聊天链：原执行器输出完整授权活跃 Release 目录，`goal-catalog-evidence-batch.v1` 后读 Release 和逐文档审核主题并按 Goal/subject 精确筛选，`goal-catalog-analysis-batch.v1` 只保留已证明名称/版本元数据，`goal-catalog-delivery-projection.v1` 逐目标呈现；任一主题未覆盖不放目录条目。所有者批准的目录元数据公开 `CitationsEvent` 为空，事实回答仍须原文 Citation。目录与事实知识问答混合批次尚缺共同 Analysis/Delivery，仍安全拒绝；P6c 尚未完整结束。普通主题未显式选择文档时，工具现在把来源注册的文档限制与活跃 Release 求交，避免目录或检索扩大范围。两个原多目标开关以及日期、主题、目录开关均保持 `false`。
- P6d 指定 KB 文档摘要目前仅识别并标 `unavailable`；缺受治理的原文件完整读取、解析完整性、逐段 Evidence/Analysis，Top-K 不算全文。P6e “新版/两版”等明确版本信号仅保留原目标 `version_basis` 缺项，不能自行排序“最新有效”；普通用户历史全文授权合同仍缺，明确版本也不执行比较。P6f 订单只认该 Goal 原文片段中唯一完整 RD 号，残缺/超长/多号继续逐目标澄清；V3 QueryCatalog/ScopeGrant/数据源交接尚缺，已有旧 `business_lookup` 也不能被新 Goal 调用。P6g 产品导出因未批准来源/字段仍为未注册需求；被误映射的 `export` 统一 unavailable，不查询或生成文件。报告维持 Delivery-only，前置目标未调度或执行后未 ready 时 blocked，不把旧报告协调器用于当前 Goal Analysis。
- 无可执行节点时，正式聊天只从已封印编译决定和未映射需求输出按 ordinal 的无事实状态，不调用工具或凭空生成结论。本批目录/运行、编译、结果绑定、版本导出/槽位的受影响定向集已通过；订单路径另有 **72 passed**，报告编译及 Evidence 相邻 **20 passed**（子集有重叠，不相加）。受影响 Ruff 通过。验证均为 fake/SQLite，不是实际模型、真实数据库、真实工具、浏览器或阶段门禁。未做 A/B、全量回归、流量切换、提交、推送或 tag；P6 整体未完成。独立审核侧清单还是核心 Release 合同的设计选择仍待所有者回复，当前不改变核心 Release 语义。

每批结束更新本表并留下：本批修改文件、验证结果、尚未确认的语义/契约问题、下一步。不要自动提交或推送整个脏工作区。

### 2026-09-24 P0＋P1 批次验证记录

- 本批仅新增本计划旁的 P0 报告、P1 ADR/契约草案，并更新本节；未改任何现有运行代码、配置、冻结评估、SSE 或前端。
- 只读审计确认当前真实入口和五种缺口，且记载大量既有未提交改动、关键文件哈希及冻结文件 SHA-256；详见 P0 报告。配置仅读取多目标相邻开关白名单。
- 定向测试：`apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_understanding_candidate_v1.py apps/api/app/tests/test_query_understanding_prompt_v1.py apps/api/app/tests/test_goal_routing_service.py apps/api/app/tests/test_route_plan_validator.py tests/evaluation/test_query_understanding_v1.py -q -p no:cacheprovider`；退出码 0，所列测试全通过。未运行全量回归、真实模型或真实工具验证。
- 待所有者确认：独立目标部分执行规则、同类型多对象按完成条件拆分的边界、“最新制度”权威版本字段与缺失时澄清，以及版本化跨层 DTO/开关方案。下一步是所有者审阅并批准或修订 P1；未经批准不进入 P2。

### 2026-09-24 P1 审核＋P2 案例/失败测试批次验证记录

- 所有者确认：独立已授权目标可先执行并逐项说明普通失败；权限拒绝整体终止；只有完成条件独立才拆 Goal；版本依据字段不足须澄清。已同步 ADR、跨层契约与本计划。**未批准切流或把草案案例冻结为 Gold。**
- 本批新增 `tests/evaluation/multi_goal_routing_cases_v1.jsonl`、`tests/evaluation/test_multi_goal_routing_v1.py`、`apps/api/app/tests/test_multi_goal_understanding_contract.py`；未修改运行代码、配置、旧冻结集或训练集。三条结构锚点 `owner_confirmed_structure`，其余合成失败/8/10 样例为 `draft_requires_owner_review`。
- 定向测试命令：`apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_multi_goal_understanding_contract.py tests/evaluation/test_multi_goal_routing_v1.py apps/api/app/tests/test_understanding_candidate_v1.py apps/api/app/tests/test_query_understanding_prompt_v1.py -q -p no:cacheprovider`。初跑退出码 1：**4 个预期红灯**，分别为新对象/输出字段被严格旧 DTO 拒绝、未支持需求导致整个候选退为空、解析结果无 `goal_resolutions`、提示词缺新合同字段；其他所列测试通过。红灯只描述尚未实施的 P3 能力，不是模型准确率结果。
- 之后独立重跑案例校验＋旧相邻理解/提示词测试：**58 passed**，退出码 0；新增案例文件 SHA-256 `58EC846EA572E4725A065853586138C620821F3D08E6101EAE49F431B2C5B89F`。这不改变上述 4 个待修红灯。
- 新增两份测试文件的定向 Ruff 检查：`apps/api/.venv/Scripts/python.exe -m ruff check apps/api/app/tests/test_multi_goal_understanding_contract.py tests/evaluation/test_multi_goal_routing_v1.py`，通过。
- 旧冻结文件 `query_understanding_cases_v1.jsonl` SHA-256 仍为 `28B2D3BDED550800AAB668DB2B4EABE98A91CDFFE6574FD90EE640FC47164804`；旧冻结测试文件仍为 `E9DD8AD474F2C16A9040FB895442C1441C4750FE8F0A3A61DA7B75125B11F599`。新案例与旧冻结集按既有 exact/normalized/Jaccard 0.8 规则隔离；新案例不准进入提示样例或训练。
- 下一批 P3：按已审核合同实现不可执行候选保真和提示词，再逐项修绿上述红灯；保留 flag-off 单目标兼容。P4/P5 另批实现逐目标授权与执行，P6/P7 不得提前宣称完成。

### 2026-09-24 P3a 候选合同/提示词批次验证记录

- 本批改动 `apps/api/app/domain/agent_run/understanding.py`、`apps/api/app/domain/context/rewriter.py`、`apps/api/app/tests/test_multi_goal_understanding_contract.py`、本计划与操作手册。新增独立的 `understanding-candidate.v2` 严格 DTO、需求原文区间/hash 校验、需求覆盖检查、未注册需求非执行保留、8/10 与 32/33 结构边界；v1 DTO/默认提示词不加字段。v2 模型适配仅可显式构造，容器仍用 v1；没有开启、切流或另建记忆。
- 测试：先按 P2 命令复现 4 个已知红灯。修改后运行定向集 `apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_multi_goal_understanding_contract.py apps/api/app/tests/test_understanding_candidate_v1.py apps/api/app/tests/test_query_understanding_prompt_v1.py apps/api/app/tests/test_goal_routing_service.py apps/api/app/tests/test_route_plan_validator.py tests/evaluation/test_multi_goal_routing_v1.py tests/evaluation/test_query_understanding_v1.py -q -p no:cacheprovider -k 'not same_type_goals_keep_distinct_deterministic_slot_results'`：**251 passed，1 deselected**。不排除该用例时为 **1 failed、251 passed**；该红灯要求 `ResolvedUnderstanding.goal_resolutions`，明确属于 P4 逐目标解析，不能在 P3 偷换成请求级结果。
- P3a 实现时修正了候选哈希职责：模型只提议 Unicode start/end，服务端对冻结 `effective_query` 计算并封存 SHA-256；伪造哈希和未覆盖需求仍拒绝。已同步候选契约和定向测试，不改变正式 RoutePlan/Grant 字段或已审核业务语义。
- 定向 Ruff：`apps/api/.venv/Scripts/python.exe -m ruff check apps/api/app/domain/agent_run/understanding.py apps/api/app/domain/context/rewriter.py apps/api/app/tests/test_multi_goal_understanding_contract.py`，通过。无全量回归、真实模型或真实工具测试。
- 未改 `intent_taxonomy.py` 或 Goal Registry：P1 未批准新增业务 Goal 类型，本批只复用现有注册类型；模型/目录的分类回退是否丢需求尚未闭环。新能力未接入运行入口，依 AGENTS.md **尚不新增无运行边界的 Feature Flag**；后续接线批次须一次性补齐 `FeatureFlags`、根 `.env`、示例 env、两份 YAML、真实开/关行为与回滚测试，默认关闭。
- 下一步：P3b 对候选完整性与分类回退做受控归一化；P4 做逐目标确定性条件/ScopeGrant/澄清并修复余下红灯。未获完整门禁前不进入正式组合执行或切流。

### 2026-09-24 P3b／P4a 分类回退防误用与逐目标槽位批次验证记录

- 本批修改 `apps/api/app/domain/db/slots.py`、`apps/api/app/domain/agent_run/resolver.py`、`apps/api/app/application/goal_routing_service.py`、`apps/api/app/tests/test_multi_goal_understanding_contract.py`、`apps/api/app/tests/test_multi_goal_slot_isolation.py`、`apps/api/app/tests/test_goal_routing_service.py`，并更新本计划及操作手册。旧 v1 `resolve` 和正常聊天容器未切换。
- 新增非授权 `ResolvedGoalV1`/`ResolvedGoalsV1` 与显式 `resolve_goals`：先核验所有需求原文区间/hash/覆盖，再将未注册 Goal 留作非执行需求。业务编号、时间只从对应原文区间确定性解析；重叠区间含多个订单号时记歧义和缺槽，不任取首项。模型 `standalone_query`/槽位值不可覆盖原文；“最新”版本候选无权威目录依据时保留 `version_basis` 缺项。当前尚不支持显式共享条件继承。
- 旧分类回退仅服务 v1；显式 v2 候选无法进入旧整句复制、按类型去重和默认依赖路径。由于 v3 RoutePlan/逐实例 ScopeGrant 未实现，显式注入现有 `GoalRoutingService` 时安全拒绝 `MULTI_GOAL_ROUTE_PLAN_UNAVAILABLE`，不签发 Grant、不执行；这不是在线多目标功能开关。
- 先复现 P4 已知红灯 `test_same_type_goals_keep_distinct_deterministic_slot_results`：1 failed。实现后定向测试命令：`apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_multi_goal_slot_isolation.py apps/api/app/tests/test_multi_goal_understanding_contract.py apps/api/app/tests/test_understanding_candidate_v1.py apps/api/app/tests/test_query_understanding_prompt_v1.py apps/api/app/tests/test_goal_routing_service.py apps/api/app/tests/test_route_plan_validator.py tests/evaluation/test_multi_goal_routing_v1.py tests/evaluation/test_query_understanding_v1.py -q -p no:cacheprovider`，**260 passed、退出码 0**；覆盖 10 个同类实例、槽位隔离、模型伪值/区间不符、未知类型保留、旧路径兼容。受影响文件 Ruff 检查通过。仅规则/fake 验证；未调用真实模型或工具，未跑全量回归。
- 下批优先完成 P4 的请求级汇总与实例级授权收窄、缺参独立澄清/续接、权限拒绝整体终止；这些未绿前不进入 P5 正式编译，也不新增开关或切流量。专项案例仍非 owner-frozen Gold。

### 2026-09-24 P4b 请求汇总与实例级授权合同批次验证记录

- 修改 `apps/api/app/domain/agent_run/resolver.py`、`apps/api/app/domain/query_routing/scope_grant.py`、`apps/api/app/domain/query_routing/route_plan_validator.py`、`apps/api/app/tests/test_multi_goal_slot_isolation.py`，新增 `apps/api/app/tests/test_multi_goal_scope_grant.py`；同步本计划、跨层合同及操作手册。旧 v1/v2 Grant/RoutePlan 与聊天容器不切换。
- `ResolvedGoalsV1` 校验每个已注册候选恰有一个按序解析结果，并提供只读的逐目标缺项汇总。重叠需求区间在显式共享条件来源未实现前拒绝，防止同一日期/实体/编号跨目标继承；单个区间含多个订单号时仍单独报告歧义。原文“最新”即使模型漏报版本约束，也保留 `version_basis` 缺项，不猜上传时间或生效时间。
- 新增**未签发的** `authorized-scope-grant.v3` 合同：每个 Goal 实例拥有独立 `goal_id`/类型/授权结论及资源子集，请求 Grant 封存 QueryEnvelope hash、Release、Goal Registry 版本。模型校验目标 ID 唯一、类型集合一致、每个子集不超请求上界、拒绝实例无授权资源、任一拒绝不能形成可执行的混合 Grant；重试不得改变实例身份、Release 或扩大任何实例子集。旧 RoutePlan 校验器明确拒绝 v3，v3 的 RoutePlan/Execution 引用在接线前主动报不可用。**这仅是合同与规则验证，不是实例级授权签发已经完成。**
- 定向命令：`apps/api/.venv/Scripts/python.exe -m pytest apps/api/app/tests/test_multi_goal_scope_grant.py apps/api/app/tests/test_multi_goal_slot_isolation.py apps/api/app/tests/test_authorized_scope_grant.py apps/api/app/tests/test_authorized_scope_grant_v2.py apps/api/app/tests/test_route_plan_validator.py apps/api/app/tests/test_multi_goal_understanding_contract.py apps/api/app/tests/test_goal_routing_service.py apps/api/app/tests/test_route_clarification_resume.py -q -p no:cacheprovider`：**178 passed、退出码 0**。受影响 Python 文件 Ruff 检查通过；仅 fake/合同测试，未运行真实模型、真实授权工具、全量回归或切流。
- 下一批必须先用相同快照构建请求授权上界并逐实例求交/签发，核对混合知识/业务与同类型异条件；旧 `PendingRouteState` 只记录 Goal 类型，不能无迁移当实例状态使用。实例级权限拒绝整体终止、澄清续接重新授权/版本校验未闭环前，P4 不完成、P5 不启用。暂无新增运行开关，根 `.env` 不变；Gold 草案仍待所有者审核。

### 2026-09-24 P4c 同快照授权签发与澄清存储隔离批次验证记录

- 修改 `apps/api/app/application/authorized_scope_service.py`、`apps/api/app/domain/agent_run/resolver.py`、`apps/api/app/domain/query_routing/pending_state.py`、`apps/api/app/infrastructure/persistence/sqlite_pending_route_store.py`、`apps/api/app/application/route_clarification_service.py`；新增 `apps/api/app/tests/test_multi_goal_scope_issuance.py`、`apps/api/app/tests/test_multi_goal_clarification.py`；同步跨层契约、操作手册和本计划。仅内部入口，不接聊天流量。
- `authorize_goal_instances` 只读取一次现有 ACL 快照，用既有授权计算请求上界，再对每个候选实例分别求交、签发 v3 子 Grant。不同实例不能共用实体/来源并集；任一实例无权即返回所有目标均拒绝且资源为空的请求 Grant。混合知识/业务、8/10 同类型目标、来源版本不一致、候选/请求身份不一致均定向检查；授权前复用同一原文区间/hash/覆盖/重叠校验。旧 `authorize` 调用保持兼容。v3 仍不能投影到旧 RoutePlan/Execution，不能据此宣称已执行。
- 新增 `pending-route-state.v2` 逐实例安全快照，记录目标 ID/需求 ID、局部缺项/依赖、QueryEnvelope hash、Release、Goal Registry、Source Binding、Data Profile、授权修订及可选 Grant hash；不存查询正文/结果/令牌明文。沿用现有 SQLite JSON 行、actor/session、TTL 与 CAS，不加数据库迁移；存储按 schema_version 分发，旧 v1 澄清入口遇 v2 显式拒绝且不关闭它。**尚无 v2 续接服务；状态字段本身不构成重新授权。**
- 定向授权回归：`test_authorized_scope_grant.py`、`test_authorized_scope_grant_v2.py`、`test_multi_goal_scope_grant.py`、`test_multi_goal_scope_issuance.py`、`test_scope_registry_version_stability.py`、`test_versioned_scope_registry_provider.py`：**67 passed**（在补覆盖用例前）。随后 `test_multi_goal_scope_issuance.py`、`test_multi_goal_slot_isolation.py`、`test_multi_goal_clarification.py`、`test_pending_route_state_v1.py`、`test_route_clarification_resume.py`：**36 passed，退出码 0**；受影响 7 个 Python 文件 Ruff 通过。仅 fake/合同/SQLite 定向测试，无真实模型/工具、全量回归或在线性能/质量结论。
- 未新增无运行边界的 Feature Flag，根 `.env` 和 SSE 未变；旧 v1 聊天路径未切换。P4 尚需独立/依赖目标的续接与重新授权/版本失效检查、显式共享条件来源及节点级范围绑定。P5/P6/P7 不提前宣称通过；Gold 草案仍待所有者审核。

### 2026-09-24 P4d 逐实例澄清内部续接批次验证记录

- 修改 `apps/api/app/application/route_clarification_service.py`、`apps/api/app/domain/query_routing/pending_state.py`、`apps/api/app/tests/test_multi_goal_clarification.py`，同步本计划、跨层契约和操作手册。`PendingGoalStateV1` 增加稳定 `candidate_id`、ordinal 与原需求片段 hash；v2 快照还固定未注册/不可执行需求的候选 ID、ordinal、片段 hash、安全原因与依赖，防止追问时静默遗漏。状态固定 auth session、identity/role、配置/能力/业务模型版本及既有 Release/Source Binding/Data Profile/授权修订。v2 尚未进入正式路由或聊天入口。
- 复用原 `RouteClarificationService`、同一 SQLite PendingStateStore 与 `AuthorizedScopeService`，增加显式 `open_goals`、只读 `resume_goals_with_token`、`advance_goals` 内部入口。新 QueryEnvelope 的完整候选须由现有上游重新解析，不能从快照反推原文；候选实例顺序/ordinal、类型、依赖和不可执行需求集合必须与旧状态一致。续接只允许原本缺参的目标及其依赖变化，独立目标的片段 hash、缺项、槽位及状态均须保持不变；没有完成结果引用时不声称安全复用或执行。
- 每次续接使用当前 ContextPacket 调用现有实例级签发器重新授权；任一目标拒绝则 CAS 关闭整个待续接链，不输出其他目标的部分许可。actor/session/令牌、auth session/identity/role/修订、Release/配置/Goal Registry/Capability Registry/业务模型/Source Binding/Data Profile、请求资源、状态 TTL 与新 Grant 有效期逐项核对；版本或目标身份不符先拒绝，不读 ACL。仍缺参时生成不可变新修订、新令牌并保留原 TTL；全部补齐时关闭待续接状态，返回新 Grant 与目标状态，但不调用执行器。
- 首轮新增定向测试 1 失败：测试硬编码 `actor-1/session-1`，与授权 fixture 的实际 actor/session 不同；修正断言读取真实状态身份后通过。最终定向集 `test_multi_goal_clarification.py`、`test_pending_route_state_v1.py`、`test_route_clarification_resume.py`、`test_multi_goal_scope_issuance.py`、`test_multi_goal_scope_grant.py`、`test_multi_goal_slot_isolation.py`、`test_goal_routing_service.py`：**149 passed、退出码 0**。受影响文件 Ruff 通过。均为 fake/合同/SQLite 测试，无真实模型、工具、全量回归或线上效果结论。
- 剩余 P4：显式共享条件的原文来源与目标列表、客户/日期/订单/附件版本矩阵、正式 RoutePlanV3 接线和已完成结果若跨请求复用所需的受控 ArtifactRef。当前 v2 快照不存结果，不能据此称“避免重跑已完成任务”；开关与流量仍未改变，P5 不提前启动。

### 2026-09-24 P4e 请求级资源防串用与版本意图批次验证记录

- 修改 `apps/api/app/application/authorized_scope_service.py`、`apps/api/app/domain/agent_run/resolver.py`、`apps/api/app/tests/test_multi_goal_scope_issuance.py`、`apps/api/app/tests/test_multi_goal_slot_isolation.py`，同步本计划、跨层契约和操作手册。审计确认原实例级签发器对每个知识/文件查询 Goal 都复用同一个 `QueryEnvelope.requested_resources`，在多个 Goal 且选定多文件/多附件/多 KB 时不能证明目标到来源的对应关系。
- 在读取 ACL 前拒绝这种不具备逐目标受控绑定的组合，安全码为 `PER_GOAL_RESOURCE_BINDING_UNAVAILABLE`；不把请求级资源并集复制给多个知识/文件查询 Goal。一个显式 KB 可由两个知识 Goal 共用；仅一个文件目标加独立业务分析目标时，文件范围只进入文件目标，业务目标仍不获文档权限。这是安全拒绝，不是文件版本已绑定或多目标目录能力已完成。
- 现有确定性解析继续从每个目标原文区间绑定不同实体、年份和订单号。版本信号扩展到“旧版”“历史版本”“修订版”“2023版”等原文形式；无权威目录版本身份时分别保留 `version_basis` 缺项，不以模型候选或上传时间填充。显式共享条件仍未实现，不从其他 Goal 继承。
- 定向集 `test_multi_goal_scope_issuance.py`、`test_multi_goal_scope_grant.py`、`test_multi_goal_slot_isolation.py`、`test_multi_goal_clarification.py`、`test_authorized_scope_grant.py`、`test_authorized_scope_grant_v2.py`、`test_goal_routing_service.py`、`tests/evaluation/test_multi_goal_routing_v1.py`：**185 passed，退出码 0**；受影响 4 个 Python 文件 Ruff 通过。仅合同/fake 测试，不是模型、真实目录/附件、执行器或在线质量验证。未改配置、SSE、默认路径或流量；未提交、推送或打 tag。
- 下一步 P4 需先定义并审核可核对的共享条件原文来源与目标集合，以及受授权目录提供的逐目标文件/版本身份；在这些绑定前继续安全拒绝，不能靠模型建议或请求级列表补齐。P5 节点级范围与正式 RoutePlanV3 仍待实施。

### 2026-09-24 P4f 显式共享时间来源批次验证记录

- 修改 `apps/api/app/domain/agent_run/understanding.py`、`resolver.py`、`apps/api/app/domain/context/rewriter.py`、`apps/api/app/domain/query_routing/pending_state.py`、`apps/api/app/application/route_clarification_service.py`；新增 `apps/api/app/tests/test_multi_goal_shared_time.py`，同步本计划、跨层契约和操作手册。v2 候选仅新增 `kind=time` 的共享条件，要求原文时间片段、覆盖范围和目标候选 ID；解析器封存两个片段的 SHA-256，服务端复核来源位于范围内、明确共享措辞、范围完整覆盖且仅覆盖所列 Goal、不含未映射需求。来源含动作或范围/目标不一致均拒绝；不能用模型的时间值填槽。
- 逐目标解析只把现有确定性时间解析器对原文来源解析成功的同一时间范围继承给明确目标，并记录 `shared:time:<source_hash>`。局部时间与共享时间冲突时，该 Goal 保留 `SHARED_TIME_CONFLICT` 与 `time_scope` 缺项，其他独立 Goal 不受影响；歧义年份/伪造 hash 拒绝。待澄清状态另存安全来源 hash 引用，使无关目标在续接时不能悄悄换共享时间。订单、实体、文件/附件版本不共享；多 KB/文件逐目标绑定安全拒绝仍有效。
- 定向执行共享时间、逐目标澄清/状态、授权、槽位与提示词共 **119 passed，退出码 0**；受影响 6 个 Python 文件 Ruff 通过。另有更小的共享时间/槽位/理解/提示词集 **66 passed**。均为合同/fake/SQLite 检查，无真实模型、目录、执行器或在线延迟/质量结论；未跑全量回归。无新运行开关、SSE、默认路径或流量变化；未提交、推送或打 tag。
- P4 仍未通过：权威目录提供的逐目标文档/附件/版本身份、其他共享条件策略、正式 RoutePlanV3/Execution 接线及受控结果引用均未完成。下一批应先解决逐目标资源身份，并继续保持缺依据时拒绝/澄清；不得把本批解释成在线多目标执行已启用。

### 2026-09-24 P4g 逐目标资源身份只读审计（所有者已批准唯一精确名称策略）

- 本批只读核对 `QueryEnvelope.requested_resources`、`authorize_goal_instances`、知识库 Release 清单/管理目录及附件目录；未修改运行代码、配置或流量。请求资源只有请求级 KB/文档/附件 ID，没有目标实例对应关系；现有 `subject_mentions` 是语义标签而非权威文档身份。实例级签发器因此仍在多资源、多知识目标时拒绝 `PER_GOAL_RESOURCE_BINDING_UNAVAILABLE`，不得把资源并集复制到各目标。
- `KnowledgeBaseOperationsService.get_document_catalog` 经 `knowledge.kb.manage` 管理授权读取，且展示当前工作头与待激活条目，不能直接作为普通 QUERY 目录。可复用的受授权 Release 快照只覆盖 ScopeGrant 授予的 KB 和活跃 Release；它目前不提供逐 Goal 文档名称匹配或客户端选择到目标的映射。`DocumentRevision`/Release 清单有文档 ID、revision、hash、display name、创建时间，但没有“最新有效版”的生效日期/业务版本语义；附件记录有 actor/session/文件名，仍缺逐目标关系。
- 待审核的最小方向：新增受普通 QUERY 权限约束、只读的活跃 Release 文档身份投影；仅当用户原文的目标局部片段或显式逐目标选择与授权投影唯一对应时，形成 Goal→KB/document/revision/Release 绑定。多解、缺映射、版本语义不足均澄清；不做模糊标题匹配或按上传时间推断“最新”。此方向涉及受授权目录与逐目标 ScopeGrant 两个边界，依 AGENTS.md 先请所有者审核具体映射语义，再改合同与代码。
- 本批是静态审计，无代码改动，未运行测试；质量、性能和在线行为均无变化。P4 门禁维持未通过，P5 与默认流量仍未开启。

### 2026-09-24 P4h 受授权活跃文档投影与逐 Goal 精确匹配验证记录

- 所有者批准局部原文与受授权活跃目录中文档名称唯一精确匹配；多解/缺项澄清，不新增前端逐目标选择，不推断“最新有效版”。本批修改 `apps/api/app/domain/knowledge_base/snapshots.py`、`apps/api/app/application/authorized_knowledge_base_snapshot_service.py`、`apps/api/app/domain/agent_run/resolver.py`；新增 `apps/api/app/tests/test_multi_goal_document_identity.py`，同步本计划、ADR、跨层契约与操作手册。
- 既有 KB 快照在显式 `include_document_identities=True` 时，于同一次受 Grant 限制的活跃 Release 读取中投影已启用文档身份；指定文档 ID 时只取其交集，默认输出保持空。逐目标纯匹配器重验原文区间/hash，仅对各知识 Goal 自己的片段作大小写敏感、完整名称字面匹配，并要求当前文档可用。唯一命中返回不含名称的 KB/document/revision/Release/content-hash 候选；零项、同名多项或停用返回 `document_identity` 缺项。10 个目标保持 10 个独立候选，不从 `standalone_query` 或其他 Goal 借值。
- 定向执行新增匹配、活跃 KB 快照、实例级授权与澄清共 **58 passed，退出码 0**；受影响 4 个 Python 文件 Ruff 通过。仅合同/fake/SQLite 检查，未运行真实模型、目录或全量回归；没有在线性能与质量结论。无新运行开关、SSE、默认路径或流量变化，未提交、推送或打 tag。
- P4 尚未完成：匹配候选是内部非授权结果，逐实例 ScopeGrant/RoutePlanV3 与澄清入口尚未消费；现有多资源拒绝继续生效。附件身份、版本语义和绑定、结果复用亦未实现。下一批须在同一 Grant/Release 下验证并接入正式逐目标授权，不能直接把匹配结果当执行许可。

### 2026-09-24 P4i 同 Grant／Release 的文档逐实例签发验证记录

- 修改 `apps/api/app/application/authorized_scope_service.py`；新增 `apps/api/app/tests/test_multi_goal_document_authorization.py`，同步本计划、ADR、跨层契约与操作手册。旧 `authorize_goal_instances` 保持原返回类型及多资源预拒绝；新显式 `authorize_goal_document_instances` 与旧入口复用同一个私有授权核心，不另建授权链。
- 新入口在读取一次 ACL 快照并取得 `full` 的请求上界 Grant 后，用其 KB 范围与有效期从活跃 Release 快照一次读取文档身份。逐 Goal 精确匹配后再核验 KB/document 属于上界和当前 Goal、KB 的 Release 与快照相同、来源注册同时包含该 KB/文档；子 Grant 只收窄不扩大。内部返回记录正式 Goal ID、revision/content hash、上界 Grant hash 和快照 hash，不含文档名。任一权限拒绝整体 denied；身份缺失返回目标 ID 的安全澄清码；附件、无文档 ACL 的宽 KB 与快照错配继续拒绝。v3 `to_ref`/`to_execution_ref` 仍不可用。
- 新增用例覆盖两个目标分开授权、10 个目标保持独立、无精确匹配、实时停用、ACL 整体拒绝、Release 不符、文档 ID/Release/上界 Grant hash 篡改以及附件回退。相关文档身份、KB 快照、实例授权/澄清及旧 v1/v2 ScopeGrant 定向集 **97 passed，退出码 0**；本批 2 个 Python 文件 Ruff 通过。没有真实模型/在线目录、完整请求性能或质量结论；未跑全量回归。
- P4 仍未通过：新入口未接 RoutePlanV3、正式澄清入口或聊天流量；只有同时具备上界 KB 与显式文档 ACL 的场景可签发。附件、版本语义、宽 KB 文档权限、受控结果复用仍待后续合同和验证。无新运行开关、SSE、默认流量变化；未提交、推送或打 tag。

### 2026-09-24 P4j 显式 RoutePlanV3 来源验真批次记录

- 修改 `apps/api/app/domain/query_routing/route_plan.py`、`route_plan_validator.py`、`scope_grant.py`；新增应用层 `multi_goal_route_plan_validator.py` 与定向测试 `test_multi_goal_route_plan_v3.py`，同步本计划、ADR、跨层契约及操作手册。最初把来源校验放进领域验证器时触发原有依赖方向测试失败；已移至应用层，旧领域入口只增加 v3 显式拒绝。
- `RoutePlanV3` 保留单一 RoutePlan 图，新增逐需求来源与不可执行项合同。显式验真器重验 QueryEnvelope/ContextPacket、原文片段/hash/覆盖、Goal ID/数量/顺序/依赖、逐目标槽位及业务登记、v3 Grant 的 actor/授权修订/版本/Release/实例能力范围。含文档实例时必须传 P4i 的上界 Grant/KB 快照/逐 Goal 文档身份回执；KB Release 不与请求运行快照 Release 混同。旧 `to_ref()`/`to_execution_ref()`、旧路由验证器及执行器仍拒绝 v3。
- 定向集覆盖新 v3 成功/篡改/缺文档回执、旧 v1/v2 RoutePlan、Grant、P4i 文档授权、实例签发和旧 GoalExecutionResolver，共 **77 passed，退出码 0**；受影响 Python 文件 Ruff 通过。仅合同/fake 测试，无真实模型、在线目录、性能或质量结论；未运行全量回归。
- P4 未通过：当前 v3 验真仅接收完整授权的 `proceed`，未把缺参/未映射的独立目标接入正式澄清与部分执行；未证明候选 `constraint_refs` 的来源，故仍拒绝；文档签发回执未持久化，节点级实例范围、受控结果引用与 P5 执行编译仍未实施。无新运行开关、SSE、默认流量变化；未提交、推送或打 tag。

### 2026-09-24 P4k 现有路由服务 v3 组装批次记录

- 修改 `apps/api/app/application/route_plan_service.py` 与 `apps/api/app/domain/query_routing/route_plan_validator.py`；新增 `apps/api/app/tests/test_multi_goal_route_plan_composition.py`，同步本计划、ADR、跨层契约和操作手册。只在现有 RoutePlanService 加显式 `compose_v3`，不新增另一套路由服务或调用当前聊天 `plan()`；既有验证器仅增加登记表内容 hash 只读属性。
- 组装器从已解析候选逐项建立 `GoalSpecV2`，局部实体/槽位、主题对象、输出意图、原文片段及依赖不跨目标复制；使用同一 GoalRegistry 生成证据要求，保留不可执行需求而不生成伪 Goal。缺参数、冲突、未证实共享/局部约束、未映射依赖、结构化文件来源或交付意图不一致时不返回计划；完整计划由 P4j 重新验真。10 个同类型文档 Goal 与末项依赖的定向样例保持 10 个实例和独立文档授权子集。
- 本批受影响路由组装、v3 验真、旧 RoutePlan 契约/回退/切换、GoalRoutingService、逐目标澄清与 P4i 文档授权的定向集 **188 passed，退出码 0**；受影响 Python 文件 Ruff 通过。仅合同/fake/SQLite 检查，不是在线模型效果或完整请求性能测试；未跑全量回归。
- P4 仍未通过：`compose_v3` 为显式内部入口，普通聊天仍退回旧 v1/v2；缺参澄清、独立未映射目标的最终说明、部分执行、文档回执持久化和约束来源闭包尚未实现。P5 的节点级 ScopeGrant、受控依赖结果与统一执行器接线未开启。无新运行开关、SSE、默认流量变化；未提交、推送或打 tag。

### 2026-09-24 P4l 初次逐 Goal 澄清计划与依赖状态批次记录

- 修改 `apps/api/app/domain/query_routing/pending_state.py`、`apps/api/app/application/route_clarification_service.py`、`route_plan_service.py`、`multi_goal_route_plan_validator.py` 及 `test_multi_goal_clarification.py`、`test_multi_goal_route_plan_composition.py`，同步本计划、ADR、跨层契约与操作手册。未新增第二套待澄清存储或执行编排器。
- v2 状态模型强制 `ready / needs_clarification / blocked` 符合自身缺项与前置 Goal 就绪关系；依赖未映射要求因旧状态无安全前序引用而在 ACL 读取前显式拒绝。现有 `open_goals()` 的初次状态可由现有 RoutePlanService 显式组装成 `clarify` RoutePlanV3；验真器核对 PendingState 与同次 QueryEnvelope/Grant/Goal/令牌/版本及未映射需求集合。独立 ready 目标保留，下游 blocked 标明前置需求；没有执行任何就绪目标。
- 定向澄清、v3 组装/验真、旧 PendingState/RoutePlan 兼容、旧执行解析与实例 Grant 集 **117 passed**；P4i 文档授权及旧路由回退补充集 **12 passed**，均退出码 0。受影响 Python 文件 Ruff 通过。仅合同/fake/SQLite 检查，非在线模型或完整请求性能评测；未跑全量回归。
- P4 未通过：只支持初次澄清修订；后续 v2 续接到 RoutePlanV3、文档身份缺项的 P4i 澄清接线、依赖未映射要求的安全持久化表达、独立 ready 目标的正式部分执行与最终说明仍待实施。`plan()`、聊天、旧执行器、配置/SSE/流量未变；未提交、推送或打 tag。

### 2026-09-24 P4m 后续澄清修订到 RoutePlanV3 批次记录

- 修改 `apps/api/app/application/route_plan_service.py`、`multi_goal_route_plan_validator.py`、`apps/api/app/tests/test_multi_goal_route_plan_composition.py`，同步跨层契约、ADR 与操作手册。现有 `advance_goals()` 的重新授权 Grant 和前一份受信 v2 PendingRouteState 可进入现有路由服务显式 `compose_v3`：仍缺参时绑定新状态形成下一版 `clarify`，全部补齐时形成下一版 `proceed`。RoutePlan ID、Goal/Requirement ID、前序修订/状态/因果 Trace 得以保留。验真器拒绝无前序、父状态错配、跨身份/版本/资源或 Goal/依赖/未映射需求集合变化。没有新增路由服务、执行链或运行开关。
- 先运行新增定向用例得到预期红灯（3 个用例因尚无前序参数失败）；实现后组合、v3 验真、v2 澄清、旧 RoutePlan/澄清及实例授权相关定向集 **71 passed、退出码 0**，受影响 Python 文件 Ruff 通过。仅合同/fake/SQLite 测试，未测真实模型、工具、在线质量或延迟；未跑全量回归。无 SSE/前端/配置/流量变更，未提交、推送或打 tag。
- P4 仍未通过：内部 `proceed` 不等于 Execution 许可；P4i 文档身份缺项的正式澄清接线、依赖未映射要求的安全表达、独立 ready 目标的部分执行/最终说明及受控结果引用仍待完成。旧 `plan()` 和聊天未调用 `compose_v3`，P5 不提前宣称通过。

### 2026-09-24 P4n 后续澄清 transition 一致性批次记录

- 修改 `apps/api/app/application/route_plan_service.py`、`multi_goal_route_plan_validator.py` 与 `apps/api/app/tests/test_multi_goal_route_plan_composition.py`，同步契约、ADR 和操作手册。审计发现 P4m 的内部组装可分别接收前序状态、Grant、新 pending，缺少“同一次 `advance_goals()` 输出”的直接一致性门禁。现要求后续修订传入现有 `MultiGoalClarificationTransition`；Grant/pending 必须对应，逐目标状态按当前候选及旧 Requirement ID 重算并与 transition、新 pending 对照。全部补齐的内部 `proceed` 要求所有 Goal `ready`。初次 v3 组装与旧路由不变。
- 新测试先出现预期红灯（尚不接受 transition 参数）；实现后路由组装/v3 验真、v2 澄清、旧 RoutePlan/澄清与实例授权定向集 **74 passed、退出码 0**，受影响 Python Ruff 通过。仅合同/fake/SQLite 验证，无真实模型、在线质量或性能结论；未跑全量回归。无新开关、SSE、前端或流量变化；未提交、推送或打 tag。
- P4 仍未通过：这是内部接线完整性，不等于可信在线调用链或 Execution 许可。P4i 文档身份缺项澄清、未映射前序需求、安全部分执行与受控结果引用仍待独立批次；权限拒绝整体终止保持不变。

### 2026-09-24 P4o 多文档身份缺项澄清只读审计与待审合同

- 本批只读核对 P4i 的 `authorize_goal_document_instances`、`AuthorizedScopeGrantV3`、`PendingRouteStateV2`、`open_goals()` 和 `RoutePlanV3`：文档身份不唯一时 P4i 仅返回安全 candidate ID 异常，不签完整实例 Grant；旧澄清入口却要求 `full` v3 Grant，无法安全接线。多个 Goal 同缺项时，现有安全提问也没有绑定单个目标 ID。不得给未绑定目标复制请求级文档并集，也不得把追问内容填到所有目标。
- 已在 ADR 与跨层契约追加 **P4o 待所有者审核**方案：先完成全部 ACL，权限拒绝整体终止；缺文档身份时用不可执行的授权上界证明和版本化 pending，只针对一个稳定 Goal/Requirement 发问；追问在原资源上界下重新授权并按活跃 Release 精确匹配，缺范围则结束并要求新请求。完整实例 Grant 只在身份补齐后签发。具体 DTO/状态版本未经审核不改代码、不启用流量。
- 现有文档授权、精确匹配及澄清定向集 **33 passed、退出码 0**；这只证明当前安全拒绝/旧状态行为，不证明拟议澄清已实现。无运行代码、配置、SSE 或流量改动；未全量回归，未提交、推送或打 tag。P4 门禁维持未通过，等待所有者审核本合同后实施。

### 2026-09-24 P4p 获批合同第一批：ACL 前置与不可执行澄清证明

- 所有者已明确批准 P4o 合同，但没有批准流量切换。本批修改 `apps/api/app/application/authorized_scope_service.py` 与 `apps/api/app/tests/test_multi_goal_document_authorization.py`，同步 ADR、API 契约、操作手册和本计划。原 P4i 在上界 Grant 后先匹配文档，再逐 Goal 判定局部 ACL；若文档缺身份，可能先抛澄清信号而未完成另一 Goal 的权限判定。现同一注册表快照上先判定全部局部 ACL，任一拒绝整体 denied 且不读文档快照。
- 文档快照在缺项信号前核对请求、上界 Grant、KB/文档 Release 身份；身份不唯一时返回 `GoalDocumentClarificationProofV1`，仅含请求/actor/session、QueryEnvelope hash、Release、非 v3 上界 Grant ref、快照 hash 和缺项 candidate/Goal ID，不含文档标题/正文/文档 ID，也不能作执行引用。现有异常的 candidate ID 兼容字段保留；P4i 成功签发与旧路径不变。
- 新测试先出现预期导入红灯；实现后文档授权/匹配、实例 ScopeGrant、v3 RoutePlan 与逐 Goal 澄清定向集 **57 passed、退出码 0**，受影响 Python Ruff 通过。均为合同/fake/SQLite 验证，无真实模型或在线质量/延迟结论，未跑全量回归。无新开关、SSE、前端或流量变化；未提交、推送或打 tag。
- P4 仍未通过：证明尚未进入版本化 PendingRouteState 或 RoutePlan，尚无单目标追问与续接；缺身份仍安全拒绝。下一批需实现状态/目标化提问的内部合同并测试，不能把此证明当完整 ScopeGrant。

### 2026-09-24 P4q 多文档缺身份的版本化待澄清状态批次记录

- 修改 `apps/api/app/domain/query_routing/pending_state.py`、`apps/api/app/infrastructure/persistence/sqlite_pending_route_store.py`、`apps/api/app/application/route_clarification_service.py`；新增 `apps/api/app/tests/test_multi_goal_document_clarification.py`，同步 API 契约、ADR、操作手册和本计划。`pending-route-state.v3` 继承逐 Goal 安全状态，但将 `authorization_grant_hash` 固定为空，另存非 v3 请求上界 ref、证明/KB 快照 hash 及本轮唯一目标 Goal/Requirement。期限不超出上界 Grant 到期或重新验证时间；SQLite 按 schema version 精确读取，不改表。
- 新显式 `open_document_identity_goals()` 自己执行 P4p 授权，不接受外部自报证明；仅给真实缺文档身份的 Goal 增加缺项，按 ordinal 固定第一项提问，其他 Goal 不串用。旧 v2 续接入口精确拒绝 v3，v1 入口继续拒绝多目标状态。新增测试先因新安全提问入口缺失而红；实现后文档身份待澄清/授权、旧 PendingState/澄清及 v3 组装相邻定向集 **61 passed、退出码 0**，受影响 Python Ruff 通过。仅合同/fake/SQLite 测试，无真实模型、在线质量或延迟结论；未全量回归。
- P4 尚未通过：v3 状态目前只可打开、存储和确定提问，尚无目标化回复处理、RoutePlan 澄清投影或正式聊天接线；`ready` 仅表示局部条件已齐，绝无执行许可。无新运行开关、SSE、前端或流量变化；未提交、推送或打 tag。

### 2026-09-24 P4r 文档身份状态只读续接批次记录

- 修改 `apps/api/app/application/route_clarification_service.py` 与 `apps/api/app/tests/test_multi_goal_document_clarification.py`，同步 API 契约、ADR、操作手册和本计划。显式 `resume_document_identity_with_token()` 只接 v3：从原存储按 actor/session 取状态、校验令牌、授权身份/修订、Release/配置/能力/业务模型/Source Binding/Data Profile、请求资源及上界期限。v2/v3 共用这组版本范围校验，但各自仍拒绝对方状态；读取不写 CAS、不执行 ACL/目录查询、不解析用户回答。
- 新增用例先因缺少 v3 续接方法得到预期红灯；实现后 v3 文档状态、P4p 文档授权、旧 v2/v1 待澄清/续接与 v3 路由组装相邻定向集 **69 passed、退出码 0**，受影响 Python Ruff 通过。仅合同/fake/SQLite 测试，无真实模型、在线质量或延迟结论；未全量回归。无配置/开关、SSE、前端或流量变更，未提交、推送或打 tag。
- P4 仍未通过：本批只读不推进；下批须按锁定目标和当前 ACL/活跃 Release 验证回复。多目标连续缺身份时，已确认的前一文档须用受控身份摘要保留并每轮复核，不能靠追问自由文本或旧快照充当来源；RoutePlan/聊天/Execution 仍未接线。

### 2026-09-24 P4s 锁定目标答复精确匹配器批次记录

- 修改 `apps/api/app/domain/agent_run/resolver.py` 和 `apps/api/app/tests/test_multi_goal_document_identity.py`，同步跨层契约、ADR、操作手册及本计划。新增纯函数 `resolve_goal_document_reply()`：重验原始需求片段，只接受显式指定的一个知识 Goal candidate ID；答复去首尾空白后须与投影中的完整文档名严格相等，且唯一命中、实时可用。返回非授权的候选 KB/document/revision/Release/content/name hash；零项、同名多项或停用继续缺 `document_identity`。测试先因函数缺失得到预期导入红灯。
- 文档匹配、P4p 授权、v3 文档澄清及旧 v2/v1 待澄清定向集 **62 passed、退出码 0**；受影响 Python Ruff 与本批 `git diff --check` 通过（操作手册仅有既存 CRLF 提示）。仅合同/fake/SQLite 验证，未运行真实模型、在线目录或完整请求性能/质量评测；未跑全量回归。
- P4 仍未通过：本批匹配器不读取 ACL/目录、不消费 v3 令牌、不写 CAS，也不签发 ScopeGrant。下一批需在**原请求资源上界内**复用授权服务完成全部局部 ACL 与当前活跃 Release 校验，再把锁定目标的匹配结果保留为受控、版本化、每轮复核的身份摘要；旧 v3 DTO 不得静默加字段。之后才谈状态推进、RoutePlan/聊天接线。无新开关、SSE、前端或流量变更；未提交、推送或打 tag。

### 2026-09-24 P4t 同一授权核心下的文档回复预检批次记录

- 修改 `apps/api/app/application/authorized_scope_service.py` 和 `apps/api/app/tests/test_multi_goal_document_authorization.py`，同步 API 契约、ADR、操作手册及本计划。新增显式内部 `preflight_goal_document_reply()`，与旧 `authorize_goal_document_instances()` 共用请求上界、单次注册表快照、全部逐 Goal 局部 ACL、受限活跃 Release 投影与快照 lineage 检查；权限拒绝在目录读取前终止。原始目标确实缺身份且指定 target 对应知识 Goal 时才运行 P4s 完整名称匹配，命中还须落在该 Goal 的 KB/document/source 子集。返回 `GoalDocumentReplyPreflightV1`，不签 v3 Grant、不写状态。新测试先因返回类型缺失得到预期导入红灯。
- 文档授权/身份匹配/v3 文档澄清、v3 RoutePlan、实例签发与旧澄清定向集 **80 passed、退出码 0**；受影响 Python Ruff 与本批 `git diff --check` 通过（操作手册仅有既存 CRLF 提示）。只做合同/fake/SQLite 检查，无真实模型、在线目录、完整请求性能或质量结论；未运行全量回归。
- P4 仍未通过：预检要求同次受信 envelope/packet/resolved，但尚未与 P4r 的旧 pending、令牌或原请求上界做子集核对。v3 状态只有旧上界 ref/hash，缺可逐轮验证的旧授权资源和已确认文档摘要；因此当前预检结果不能推进 pending、签实例 Grant 或进入 RoutePlan/聊天/Execution。下一批应先定义并测试显式版本化受控摘要及旧上界闭包，再考虑 CAS 状态推进。无新开关、SSE、前端或流量变化；未提交、推送或打 tag。

### 2026-09-24 P4u 授权范围封印与 v4 待审合同批次记录

- 修改 `apps/api/app/domain/query_routing/scope_grant.py` 与 `apps/api/app/tests/test_multi_goal_scope_grant.py`，同步 API 契约、ADR、操作手册和本计划。新增服务器内部 `AuthorizationScopeSealV1`：从旧版完整请求上界 Grant 生成非执行 ref 与稳定身份/授权集合 SHA-256，不存资源 ID 清单；后续另一份有效完整 Grant 必须在原上界期限内、授权修订相同且**完全同范围**。扩权、缩权、角色/版本/策略变化或旧上界到期均安全失败。测试先因类型缺失得到预期导入红灯。
- 旧 ScopeGrant、v3 实例 Grant、P4t 文档预检、v3 澄清与旧 PendingState 相邻定向集 **79 passed、退出码 0**；受影响 Python Ruff 通过。仅合同/fake/SQLite 检查，无真实模型、在线目录、完整请求性能或质量结论；未运行全量回归。
- **P4v 合同当时待审；现已获所有者批准并在下一批部分实施。** ADR/API 拟议 `GoalDocumentClarificationProofV2` 与 `PendingRouteStateV4` 绑定封印及初始/逐轮已确认 Goal→文档身份摘要；旧 v3 不自动升级，所有身份每轮经当前 ACL/活跃 Release 复核。该批封印尚未入 pending，也未接 P4t、CAS、RoutePlan/聊天/Execution；P4 门禁维持未通过。无新开关、SSE、前端或流量变更，未提交、推送或打 tag。

### 2026-09-24 P4v 获批合同第一批：v2 安全证明与 v4 状态存储

- 所有者已批准 P4v 合同，但未批准流量切换。本批修改 `apps/api/app/application/authorized_scope_service.py`、`apps/api/app/domain/query_routing/pending_state.py`、`apps/api/app/infrastructure/persistence/sqlite_pending_route_store.py` 与定向测试 `test_multi_goal_document_authorization.py`；新增 `test_multi_goal_document_state_v4.py`，同步 API 契约、ADR、操作手册和本计划。新 opt-in `authorize_goal_document_clarification_v2()` 在原授权核心的全部 ACL 与活跃 Release 快照之后，对缺项目标签发 `GoalDocumentClarificationProofV2`：封印与旧请求上界 ref 一致，并带初始已唯一匹配知识 Goal 的受控摘要。旧 v1 证明与 v3 打开路径不变。
- `PendingRouteStateV4` 继承旧 v3 的非执行边界，强制封印 ref、已确认摘要和 Goal 顺序/缺项一致。发现测试 revision/Release ID 可编码原始文档/KB ID，因此新增摘要将 KB/document/Release/revision ID 全部做域分隔 hash；旧 v3 的请求资源选择字段原本已有选定文档 ID，未变。SQLite 按版本精确读取 v4，显式拒绝 v3→v4 直接 supersede。新增测试先因 DTO 缺失得到预期导入红灯；初轮发现 ID 泄漏断言失败，修正摘要后受影响授权、v3/v4 状态、ScopeGrant 与 RoutePlan 定向集 **72 passed、退出码 0**，受影响 Python Ruff 通过。仅合同/fake/SQLite 检查，无真实模型、在线目录或完整请求质量/性能结论；未跑全量回归。
- P4 仍未通过：v4 尚无澄清服务打开/续接，`GoalDocumentClarificationProofV2` 与 v4 PendingState 尚未在生产路径串联；全部已确认文档的每轮当前 ACL/活跃 Release 复核、旧范围封印比较、CAS 回复推进、完整实例 Grant、RoutePlan/聊天/Execution 仍待后续批次。无新开关、SSE、前端或流量变化；未提交、推送或打 tag。

### 2026-09-24 P4w 显式 V4 文档身份待澄清状态创建批次验证记录

- 修改 `apps/api/app/application/route_clarification_service.py` 和 `apps/api/app/tests/test_multi_goal_document_state_v4.py`，同步 API 契约、ADR、操作手册及本计划。新增 opt-in `open_document_identity_goals_v4()`，与旧 V3 入口共用请求映射、资源范围、证明上下文、期限、逐 Goal 缺项、单目标提问和 SQLite 创建流程；V4 使用已批准的 `authorize_goal_document_clarification_v2()` 证明，把同次授权生成的范围封印及已确认文档身份摘要写入 `PendingRouteStateV4`。旧 `open_document_identity_goals()` 仍创建 V3，不自动迁移。V4 提问函数只显示目标序号，不显示文档标题；旧 V3 只读续接明确拒绝 V4。
- 新测试先因 `open_document_identity_goals_v4()` 缺失得到预期红灯；实现后文档授权、V3/V4 状态、旧多目标澄清及旧续接相邻定向集 `python -m pytest apps/api/app/tests/test_multi_goal_document_clarification.py apps/api/app/tests/test_multi_goal_document_state_v4.py apps/api/app/tests/test_multi_goal_document_authorization.py apps/api/app/tests/test_multi_goal_clarification.py apps/api/app/tests/test_route_clarification_resume.py -q -p no:cacheprovider`：**58 passed、退出码 0**。其中验证 V4 创建/SQLite 往返/初始身份摘要/非执行上界、旧 V3 兼容，以及权限拒绝时不读目录、不落 pending。受影响 Python Ruff 通过；只用合同/fake/SQLite，未跑全量回归、真实模型/在线目录/完整请求质量或性能评测。
- P4 门禁仍未通过：V4 尚无专属令牌续接、每轮全部已确认摘要的当前 ACL/活跃 Release 复核及旧范围封印比较，也没有 CAS 回复推进、完整实例 Grant、RoutePlan/聊天/Execution 接线。未新增 Feature Flag，因为本批只加入显式内部方法，没有运行入口或流量选择；`.env`、SSE、前端不变。未提交、推送或打 tag。下一批应先实现 V4 只读续接与严格原请求边界检查，不能把 `ready` 当执行许可。

### 2026-09-24 P4x V4 文档身份状态专属只读续接批次验证记录

- 修改 `apps/api/app/application/route_clarification_service.py`、`apps/api/app/tests/test_multi_goal_document_state_v4.py`，同步 API 契约、ADR、操作手册、本计划进度表与记录。新增显式 `resume_document_identity_v4_with_token()`，只接精确 V4；旧 `resume_document_identity_with_token()` 仍只接 V3。二者共用原 SQLite actor/session/TTL 读取、令牌哈希、auth session/identity/role/授权修订、Release/配置/Goal Registry/能力/业务模型/Source Binding/Data Profile、原请求资源及上界到期/重验时间校验。成功仅返回原状态与锁定目标，不调用 ACL、目录、匹配器或执行器，不解析回复、不写 CAS；既有存储在 TTL 到期时可标记 expired。
- 新测试先因 V4 续接方法缺失得到预期红灯。随后文档 V3/V4、授权、旧多目标澄清与旧续接相邻定向集 `python -m pytest apps/api/app/tests/test_multi_goal_document_clarification.py apps/api/app/tests/test_multi_goal_document_state_v4.py apps/api/app/tests/test_multi_goal_document_authorization.py apps/api/app/tests/test_multi_goal_clarification.py apps/api/app/tests/test_route_clarification_resume.py -q -p no:cacheprovider`：**75 passed、退出码 0**。覆盖 V4 原状态 hash/目标不变、错令牌、actor/session、身份/授权修订、各运行版本、资源选择、过期，以及 V3/V4 双向版本隔离。受影响 Python Ruff 通过；仅合同/fake/SQLite 验证，未跑全量回归、真实模型/在线目录或完整请求质量/性能评测。
- P4 门禁仍未通过：只读续接**不证明当前 ACL、活跃 Release 或已确认文档摘要仍有效**。后续必须先用当前完整授权 Grant 与旧封印比较，并在受限活跃 Release 下逐一复核所有已确认身份；之后才能考虑 CAS 回复推进、完整实例 Grant、RoutePlan/聊天/Execution 接线。无新 Feature Flag 或 `.env`、SSE、前端、默认流量变化；未提交、推送或打 tag。

### 2026-09-24 P4y 原请求下的当前授权与已确认文档身份复核批次验证记录

- 修改 `apps/api/app/application/authorized_scope_service.py`，新增定向测试 `apps/api/app/tests/test_multi_goal_document_revalidation.py`，同步 API 契约、ADR、操作手册和本计划。新增显式 `revalidate_goal_document_state_v4()`：只接受精确 V4 及与旧 QueryEnvelope hash、Goal/Requirement/需求片段和版本身份相符的受信**原请求**上下文；复用现有授权核心取得当前注册表快照、重新签发完整请求上界并检查所有逐 Goal 局部 ACL。旧授权上界封印要求新 Grant 完全同范围且 Grant ID 不同；拒绝或封印不符都在目录读取前停止。再从新 Grant 限制的当前活跃 Release 投影逐条核对全部已确认文档的 KB/document/Release/revision/content/name hash、局部来源权限及实时可用性。只返回不含文档名/正文/原始 ID 的内部非执行 `GoalDocumentRevalidationV1`；旧授权/证明/澄清接口不变。
- 新测试先因复核方法缺失得到预期红灯；随后复核、旧文档授权、V3/V4 状态、文档澄清、ScopeGrant 和 V3 RoutePlan 相邻定向集 `python -m pytest apps/api/app/tests/test_multi_goal_document_revalidation.py apps/api/app/tests/test_multi_goal_document_authorization.py apps/api/app/tests/test_multi_goal_document_state_v4.py apps/api/app/tests/test_multi_goal_document_clarification.py apps/api/app/tests/test_multi_goal_scope_grant.py apps/api/app/tests/test_multi_goal_route_plan_v3.py -q -p no:cacheprovider`：**93 passed、退出码 0**。最后补上精确 V4/时区防护后，新复核文件单独重跑 **11 passed、退出码 0**。覆盖两个已确认 Goal 中任一身份变化、名称/停用/revision/content/实时可用性变化、权限拒绝、旧 Grant ID/封印变化以及原上下文不符；受影响 Python Ruff 通过。仅合同/fake/SQLite 验证，没有真实模型、在线目录或完整请求性能/质量结论，未跑全量回归。
- P4 门禁仍未通过：此入口使用受信原请求上下文重新授权，但**尚未从受限重放取得该上下文，也未与 P4x 当前追问令牌/身份在同一可信调用中绑定**；回执不能单独推进状态或签发完整实例 Grant。下一批应先完成原请求上下文来源与当前追问的同次校验，再讨论锁定 Goal 答复匹配、CAS 和 RoutePlan。无新 Feature Flag 或 `.env`、SSE、前端、默认流量变化；未提交、推送或打 tag。

### 2026-09-24 P4z V4 当前令牌与原上下文复核的同次内部预检

- 修改 `apps/api/app/application/route_clarification_service.py` 和 `apps/api/app/tests/test_multi_goal_document_revalidation.py`，同步 API 契约、ADR、操作手册和本计划。新增显式 `preflight_document_identity_v4_with_token()`：先按当前追问 actor/session、令牌、运行版本、原资源和期限从原存储恢复精确 V4，要求追问 request ID 与原请求不同；随后用该状态及同一时间点调用 P4y 当前 ACL、旧封印、活跃 Release 与全部已确认文档身份复核。只返回非执行回执；不解析回复、不写 CAS、不签实例 Grant、不接聊天或 Execution。旧 V3/V4 入口与默认路径不变。
- 只读审计发现现有 Restricted Replay 仅可选保存 QueryEnvelope、理解候选和 ContextPacket ref；完整 ContextPacket/ResolvedGoalsV1 未存，`restricted_replay.read` 也是受审计的管理用途。因此本批**不能声称已取得可信原请求上下文**。内部入口要求调用方提供原上下文且复核其 hash/Goal 身份，但不能自行证明来源；禁止用于在线续接。若需跨请求持久取回，须先审核来源、数据分类、保留期限、授权和失败语义，不把审计读取偷换成运行权限。
- 定向测试覆盖正确令牌/当前身份、错令牌、相同 request ID、错原请求、已确认文档的当前复核与状态不写入；复核、V4 状态、文档授权、旧 V3 澄清相邻集 `python -m pytest apps/api/app/tests/test_multi_goal_document_revalidation.py apps/api/app/tests/test_multi_goal_document_state_v4.py apps/api/app/tests/test_multi_goal_document_authorization.py apps/api/app/tests/test_multi_goal_document_clarification.py -q -p no:cacheprovider`：**67 passed、退出码 0**。受影响 Python Ruff 和本批 `git diff --check` 通过（操作手册有既存 CRLF 提示）。仅 fake/SQLite；未做真实模型、在线目录或性能/质量验收，不运行全量回归。P4 门禁仍未通过；下一批先解决受信原上下文来源合同，再考虑回复精确匹配和 CAS。无新运行开关、SSE、前端或流量变化；未提交、推送或打 tag。

### 2026-09-25 P4aa 可信原请求上下文来源只读审计与待审合同

- 只读核对 `RequestScopedArtifactResolver`、现有会话消息库、Restricted Replay、V4 PendingStore、P4y/P4z 消费字段及同事务/加密边界。ArtifactResolver 明确仅请求内存，不能跨进程续接；消息库不保存 ContextPacket/逐 Goal 解析；Restricted Replay 仅可选 Envelope/理解候选/ContextPacket ref，`restricted_replay.read` 只供受审计管理用途。三者均不能直接当受信原请求来源；重跑模型会改变记忆选择或 Goal 身份。
- 已在 API 契约和 ADR 写入 **P4aa 待所有者审核**方案：推荐在原 PendingRouteStore 边界旁，原 V4 授权通过后与初始状态同事务写一份短期 AES-GCM 加密的最小路由上下文侧记录；只由服务端内部在当前令牌/身份通过后精确读取并验证原请求、RoutePlan、Envelope hash、封印与 Goal/Requirement 映射。期限不超过初始 pending，到期/审计/密钥/密文故障 fail closed；旧 V4 无侧记录不迁移。另两案——从聊天历史重跑、扩大审计型 Replay 的在线用途——均不推荐。该合同若获批，实施还须明确字段投影与读取权限、独立密钥/默认关闭开关、Alembic 及禁回退测试；不能暗中把最小投影当完整 ContextPacket。
- 现有受影响的 ReplayAccess 与 V4 状态定向集 `python -m pytest apps/api/app/tests/test_replay_access_service.py apps/api/app/tests/test_multi_goal_document_state_v4.py -q -p no:cacheprovider`：**28 passed、退出码 0**；这只验证已有边界，不验证拟议存储。无运行代码、迁移、配置、SSE、前端或流量修改，未跑全量回归，也没有在线质量/性能结论。P4 仍部分完成，等待所有者审核可信来源合同后才进入实现；未提交、推送或打 tag。

### 2026-09-25 P4aa 获批后的最小可信侧记录实现

- 所有者批准 P4aa；并决定多个知识目标同时选择会话附件时首版整体安全拒绝并提示分开提问，版本依据不足仍澄清、不推断。此批准不等于正式聊天接线或流量切换。
- 修改 `apps/api/app/application/route_clarification_service.py`、`apps/api/app/application/authorized_scope_service.py`、`apps/api/app/infrastructure/persistence/{sqlite_pending_route_store.py,tables.py,db.py}`、`apps/api/app/tests/test_persistence_sqlite.py`；新增 `domain/query_routing/original_goal_context.py`、`infrastructure/persistence/pending_original_goal_context_cipher.py`、Alembic `20260925_0051` 及两个定向测试文件。原 V4 与最小 QueryEnvelope/ContextPacket 投影/ResolvedGoals/Goal-ID 映射的 AES-GCM 密文同事务写入；当前令牌校验后审计读取，沿用 P4y 当前 ACL/活跃 Release 复核。旧 V4 不迁移，无密钥、篡改、过期及审计故障均拒绝；到期密文有幂等物理清理接口，部署调用未安排。
- 新增侧记录 9 个测试通过；相邻文档复核、V4 状态、文档授权与旧 V3 澄清合计测试通过（本批命令在同一目标文件集合执行，退出码 0）。Alembic 空库升级/既有基线升级与版本保护 3 个定向测试通过，Ruff 检查通过。仅 fake/SQLite；未运行真实模型/工具、全量回归、真实 DB 迁移或在线质量/性能评测。
- P4 仍未通过：V4 回复 CAS、最后一个文档补齐后的完整实例 Grant、正式 RoutePlan/聊天接线、运行默认关闭开关与回滚测试均未完成。新入口仅显式内部调用，不改变 `.env`、SSE、前端或流量；真实数据库尚未迁移，不能启动依赖新表的路径。未提交、推送或打 tag。

### 2026-09-25 P4ab～P4ac 续接身份获批后的内部闭环

- 所有者批准新追问 request ID 与原语义来源分离的版本化合同。新增 `apps/api/app/domain/query_routing/{continuation_context.py,continuation_route_plan.py}`，修改 `authorized_scope_service.py`、`route_clarification_service.py`、`route_plan_service.py` 和 `test_multi_goal_original_context_store.py`。当前请求以自己的 QueryEnvelope 新签 Grant，原上下文仅供 Goal/片段解释并以 hash 和 pending lineage 验真；旧 Grant 不复用。
- 同一 V4 续接调用先验令牌和受审计密文，再用当前 ACL/活跃 Release 复核旧封印与全部已确认摘要，对锁定 Goal 完整名称精确匹配。未补齐时 CAS 到下一 V4 修订，旧令牌失效；最后一个文档补齐后，先用现有 RoutePlanService 的目标/文档证据组装并验证 `route-plan.v4`，再 CAS 关闭状态。v4 计划与旧执行器隔离，不能默默当 v1/v3 执行。
- 新增定向测试覆盖当前/原 request ID 分离、目标与要求 ID 稳定、两轮文档确认、旧令牌重放、计划失败时 pending 保持 open、最终关闭与侧记录清理。相邻授权、V4 状态、旧 V3 澄清、v3 RoutePlan 定向集正在验证；仅 fake/SQLite，无真实模型/工具、真实 DB 迁移、在线质量或性能结论。
- P4 仍未通过：正式聊天入口尚不消费 P3 v2 候选，P5 执行编译未接 v4 计划；未设置没有真实运行边界的 Feature Flag。附件首版整体拒绝、版本依据不足澄清；其他非文档缺项在这条 V4 续接内安全拒绝，不会被抹去。不能把内部通过解释为全通用 8～10 目标在线可用；无 `.env`/SSE/前端/默认流量改动，未提交、推送或打 tag。
- 本批最终定向结果：原上下文/加密存储与相邻文档复核、V4 状态、旧 V3 澄清、v3/v4 RoutePlan 共 **108 passed**；旧 GoalRouting、RoutePlan 校验、逐目标槽位、共享时间和实例签发 **141 passed**；Alembic 空库升级/既有基线升级/版本保护 **3 passed**。受影响 Python Ruff 与 tracked diff whitespace 检查通过。新文件中原上下文/续接测试 **16 个**。没有跑全量回归、真实模型、真实工具或在线延迟/质量。真实数据库未迁移，密钥/到期清理未部署；在升级数据库前不得重启依赖新 schema 的版本，也不得启用内部侧记录。

### 2026-09-25 P3 入口／P4 文档身份聊天接线（默认关闭）

- 所有者批准补齐 P3 候选入口，再接 P4 默认关闭聊天分支；未批准 P5 Execution 或流量切换。新增 `FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1=false`，同步根 `.env`、`.env.example` 和本地/示例 YAML。开启前要求 QueryEnvelope、GoalRouting、ScopeGrant、RoutePlan、Pending、授权活跃 KB 快照与独立 `ROUTE_CONTINUATION_ENCRYPTION_KEY`；开关仅在新请求选择 v2 理解合同，关闭恢复 v1。`20260925_0051` 真实库迁移尚未运行，不能启用或重启依赖该 schema 的版本。
- 修改 `core/config.py`、`application/{container,goal_routing_service,route_plan_service,route_clarification_service,chat_service,authorized_scope_service}.py`、`infrastructure/llm/factory.py` 与原上下文加密密钥启动校验；新增 `test_multi_goal_route_entry_v1.py`，扩充 `test_route_plan_cutover.py`。正式路由对 v2 候选只调用一次现有理解器，保留原文跨度和 8/10 重复 Goal 实例；不进入旧分类回退。单 KB 的多 Goal 走现有实例签发；请求级多文档歧义走既有授权活跃 Release 精确匹配/V4 澄清，按同一授权核心记录并用现有 SSE 澄清事件交付。原请求密文只在令牌与 actor/session 验证后读取；追问使用当前 request ID 重新授权，最后形成 v4 但不执行。多个知识 Goal 选择会话附件仍整体安全拒绝。
- 发现原单目标路径会调用运行时资源授权裁决；新实例授权上界现在也调用同一裁决器，且对运行时结果做只收窄验证。权限拒绝先于文档目录读取整体终止，放大 KB/文档/能力集合被拒。完整授权的 v3/v4 RoutePlan 在 P5 未获准前返回 `MULTI_GOAL_EXECUTION_NOT_ENABLED`，绝不传给旧执行器；非文档缺项目前明确返回未就绪，不伪造澄清闭环。新问题可关闭旧 V4 pending，关开关后的新请求仍走旧单目标路径。
- 定向验证：新入口/配置/运行时授权、保守资源拒绝及回滚 **11 passed**；聊天澄清不调用旧执行器 1 passed；相邻旧路由、RoutePlan、文档授权/V4 加密状态、配置/模型工厂合计 **201 passed**（补回滚/清理代码前）；随后受影响入口、授权、V4、聊天、专项 Evaluation、清理工作器子集 **78 passed**，新入口＋旧路由最终 **102 passed**。受影响 Python Ruff 通过。均为 fake/SQLite/合同验证，未跑全量回归、真实模型/工具或线上耗时/质量。P3/P4 门禁仍未通过，P5～P7 不提前宣称完成；没有提交、推送、打 tag 或切换流量。
- 遗留：真实库 Alembic 0051 升级、密钥提供、通用非文档缺项/版本语义续接、正式执行节点级 Grant 与逐目标 Evidence/Delivery、真实模型 8/10 目标小样本和 Gold 审核。为防旧单目标捷径压平复合目的，**新开关开启时**会保守拒绝请求级会话附件、历史分析引用及 web-search 方法；旧开关关闭路径不变，未来若需恢复这些场景须先补逐 Goal 绑定合同。到期密文清理已接入开关开启的 API 后台工作器，每 60 秒调用一次；新增工作器定向测试 **1 passed**。开关当前仍为 `false`，真实部署尚未运行该清理。本批不能给出在线性能或质量收益。

可复制给新对话的指令：

> 请读取并执行 `E:\TraeWorkStation\enterprise-rag-v2\docs\plans\2026-09-24-multi-goal-routing-execution-plan.md`。我的目标是通用的单目的多对象、多个独立目的以及有依赖的任务理解与执行，必须覆盖 8～10 个目的，不能只修“三主题资料查询”。先完成 P0 和 P1，将具体跨层契约设计交我审核，再按清单接续实施。复用现有五层架构与执行器，不安装 Laya/Jev，不自动切换流量。只做受影响模块的定向测试和小样本验证，不全量回归；保护当前未提交改动，不自动提交、推送或打 tag。完成每批后更新计划状态和验证记录。


### 2026-09-30 P6 续接、HTML 制品与权限最终定向

- 真实原 producer membership 进入 CheckpointV2 与加密 store；原 PlanExecutor 复用成功 indexed knowledge 的原 result/receipt，Evidence V4 重核当前实例授权/Release/日期/受审主题。正式 Chat SSE 3 项覆盖原证明成功、独立实际执行失败及当前日期 unknown 拒绝。
- 所有者本轮明确批准独立 release-document-review.v2 与通用 HTML 制品，设计不再待确认。原 ReportService/Store、0054 迁移、完整 sealed actor/runtime/compilation/batch/KnowledgeScope 与 Composite Delivery 已接：原子保存和审计成功才给 HTML 预览/下载，目录不造公共引用，报告不补业务时间。当前控制面仅查授权元数据，不查业务行；当前权限拒绝和完整性失败有明确安全状态及持久审计。
- 最终受影响报告+订单五文件 **101 passed**；报告权限+配置+旧报告+8/10 容量四文件 **39 passed**；报告正式 Chat/API 专属 **5 passed**（新增损坏 HTML 零返回及审计）。此前续接+报告+迁移三文件 **18 passed**。这些包含重叠，不相加；Ruff 和 tracked 范围 diff 通过。只为合成/fake/SQLite，不算真实工具、模型或浏览器验收。
- 模型就绪探针返回 `CURRENT_PUBLISHED_MODEL_SCOPE_REQUIRED`，真实模型调用 **0**，未绕过正式认证/网络访问入口，也未修改开关；见 [就绪记录](../reports/2026-09-30-p6-model-understanding-readiness.md)。本机 API 不可用，真实发布/可信日期及模型/资料/浏览器门禁仍未完成，P6 继续标未完成。
- 9 个 P6 开关在 .env/.env.example 均 false，YAML 是审计镜像；包含 `FF_V2_KB_DOCUMENT_TOPICS_V1` 和新增 `FF_V2_MULTI_GOAL_REPORT_ARTIFACT_V1`。新制品依赖 execution/report_delivery 及原权限/来源设置，部署需 0054 和 API 重启；关开关重启禁用入口，保留历史快照。无真实库迁移、重启、切流、全量回归、提交、推送或 tag。

- 最后边缘补齐：报告依赖未调度的知识能力时，只要求原 compilation 中实际 scheduled 的 knowledge scope，不补造 scope；真实 issuer/compiler/executor 的 [unavailable, scheduled, blocked] 单文件 **1 passed**，成功订单保留，报告不生成 Snapshot/HTML。报告旧链兼容相邻 **12 passed**；与上述集合有重叠，不相加。


2026-09-30 真实目录审核边界核实：四个候选实际由 example 深合并进入 local runtime，local YAML未单独定义；没有业务批准 API 或 typed批准记录字段，原规范是配置经所有者复核。已在完成审计补四项参数 / 角色 / 字段数 / 敏感字段 / 行数的未批准清单，供所有者审核；不以 enabled、只读、hash或QUERY Grant代替批准，不执行SQL或补造审批机制。

### 2026-09-30 三项未实现能力继续修复（当前增量）

所有者进一步要求修复历史版本比较、真实产品导出、PDF/DOCX全文，不能再将它们归为仅差真实验收。三agent实际审计确认：旧历史管理接口不授普通读权限；产品清单无批准source/field且DbResultDTO无全集证明；入库PDF/DOCX parser不提供全文覆盖、旧Literal不接受新格式。已提交[具体跨层合同](../api/p6_remaining_capabilities_v1.md)及原ADR Proposed决议。纯解析与exact diff候选可独立准备，跨层注册等待owner审核，产品真实业务合同另需提供。原九旗保持true，尚未实现新能力/新开关；本增量不宣布P6完成。

- 后续三个未注册基础模块已完成：受限binary parser19项、exact diff14项、CSV/XLSX17项，共50个独立合成检查；不等于三项已接入。导出改用局部库适配将XML写入内存，禁止临时明文及异常清理有定向证据。
- 所有者PNG附件失败截图另定位到P6入口的全部附件拒绝被误报权限不足。保持安全拒绝，修正共享typed原因投影为能力未就绪/routing/unavailable；真拒权不变。后端8项、前端5项通过，公开SSE字段不变。原单附件Routing会压平整个问题，已提交[具体恢复提案](../api/p6_attachment_single_goal_recovery_v1.md)待审核，未删除守卫/恢复附件入口。
- 当前5100 healthz与5173 login只读均200；旧本线程API句柄已结束，未杀当前未知监听进程，错误展示补丁需API重新加载。真实发布资料/日期、模型scope、批准SQL及完整对话验收仍缺；不结案P6、不推进P7。

### 2026-09-30 已批准单目的附件恢复（本批）

- 所有者明确批准[受限附件合同](../api/p6_attachment_single_goal_recovery_v1.md)。原全附件入口守卫仅对经过一次正式 V2 理解证明的完整单附件目的开放；混合资源/目的、缺覆盖及 V2-only 约束仍拒绝。理解使用原问题/空历史/服务器选择标记，原 ScopeGrant/RoutePlan V1、同一 Executor 和原附件 Evidence/Analysis/Delivery 完整复用。
- 补齐真实 V2 提示词的附件 Goal 名单，仅当前服务器附件调用生效；保持原问题与 packet 闭包。原 V2 与原生投影重复 lineage 的实际 Chat 缺陷已修复，候选登记一次；无效候选、不可用理解与能力缺口不再误报 ACL 拒绝。原权限、manifest/hash、跨会话、撤权与开关门禁保留。
- QR 专属24项+相邻入口15项、提示词/模型适配8项、正式 Chat4项通过；最终共同拒绝分类7项通过（XML `.pytest_p6_attachment_rejection_final.xml`），前端原定向5项通过。受影响10个 Python 文件 Ruff 与范围 diff 检查通过；集合有重叠，不累加成全量验收。真实模型/图片/OCR/SQL调用为0，九旗未改，不提交/推送/tag，不宣称P6完成。
- 原 `start-dev.ps1 -RestartApi -NoBrowser -StructuredOutput -LauncherMode` 已核本仓库进程及真实库0054后重启 API，原 READY 成功；独立只读探测 healthz/readyz/前端login均200。原前端进程保留，九旗及原附件三旗均true；没有执行新迁移或直接杀未知端口进程。结果见[完成审计](../reports/2026-09-30-p6-completion-audit.md)。
