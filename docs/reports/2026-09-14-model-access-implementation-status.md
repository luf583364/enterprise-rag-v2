# 模型接入与网络模式实施记录

2026-09-14。整体仍在实施；配置管理已接入本机运行系统，网络模式与搜索尚未切换。产品范围与最新进度见[操作手册 §7](../plans/2026-09-14-model-access-network-modes.md#7-当前交付状态)。

## 已验证的配置管理边界

- 模型接入存储使用 0044 迁移：草稿 CAS、不可变发布、加密凭据、审计与目录/探针观察记录。网络控制使用 0045：许可、owned session 绑定、切换标记与无正文的准入/审计记录，不新增 transcript。
- 保存不发布。发布必须核验已保存连接及凭据版本；同值重新写入密钥也产生新凭据版本。相同协议家族的固定探针共享证明，JSON 用途仍须结构化探针；管理员提供的容量不会因连接成功被自动认定为官方参数。
- 保留密钥时不允许更换服务接收地址/目的地；更换必须重新输入。未保存连接的账户目录不持久化，已保存目录按连接版本隔离。
- 停用即时阻止正常凭据读取；恢复是显式管理动作，只读取历史密钥执行固定合成探针，全部成功后才清除停用状态。回滚对目标不可变版本重新测试，不沿用过期测试，也不复活停用连接。
- 逐次权限检查重新认证交互会话并核对授权版本。模型/搜索/外发审批权限独立；现有 admin、super_admin 均未因迁移自动获得新能力。
- HTTP 不跟随重定向或使用环境代理；DNS 的全部结果经目标校验，实际 socket 固定数值 IP，TLS 保留目标域名校验。流式与非流式共享同一边界，有总超时和体积上限。操作拒绝与探针结果均使用脱敏码。

## 本地配置与回退

本机 `FF_V2_MODEL_ACCESS_V1=true`、`FF_V2_NETWORK_MODES_V1=false`、`FF_V2_WEB_SEARCH_V1=false`；local YAML 同步。类型、`.env.example` 和 example YAML 三者仍全部默认 false。YAML 只是审计镜像。修改开关或主密钥须重启 API；配置发布本身由新请求读取。

加密主密钥在 `.env` 的 `MODEL_ACCESS_ENCRYPTION_KEY`，标识为 `model-access-key-v1`；须与数据库分开备份。示例值为空，日志和接口不可读回。不要直接替换已使用的主密钥，否则旧凭据无法解密。

本地数据库备份与迁移预演已通过，当前源码/数据库 head 为 `20260916_0049`。0049 将文档索引 embedding fingerprint 扩为 256 字符，容纳不可变发布模型指纹；迁移前备份为 `data/backups/startup/app-20260916T073435916701Z.db`。0046 保存每条向量的实际空间；0047 增加原件 uploaded 状态；0048 为后台任务增加原件引用和固定网络上下文。旧任务保持空上下文，不猜测其模式。含配置、许可、向量来源、已上传原件或任务上下文时，相关迁移拒绝丢失这些记录的破坏性降级。当前 network_modes 仍关闭，完整运行时切换尚未进行。

## 搜索调整与实测限制

用户最新偏好是本机网络与免费搜索网页，Brave 不再是首版默认。Chrome 为浏览器，搜索引擎另行选择；免费模型是否有可用搜索接口需要单独核实，不自动换模型。

本机独立 Chromium 会话查询固定公开问题：百度返回 HTTP 200 的安全验证页，结果标题数为 0；没有尝试规避验证。Bing 浏览器适配器使用临时无登录会话，重新校验公开 HTTPS 直链后成功返回 3 条结果，目标为公开站点，均明确标记 `content_fetched=false`。适配器及安全边界定向测试 **17 passed**。这只证明本机搜索结果页读取可用；正文抓取、Evidence、Analysis、Delivery 和引用闭环尚未接入，因此搜索开关继续关闭，不能宣称联网回答已经可用。

## 已接入并验证的调用路径

真实 `GET /api/model-access/v1/availability` 与 `POST /api/sessions` 网络偏好分支已接入；普通登录用户可读取可用性，不要求模型管理权限，也不调用供应商。受控创建在既有事务内写入会话和网络绑定，版本过期、重复 ID、关闭开关均不留下半成品。`GET /api/sessions` 返回 owned 会话原绑定，关闭开关或切换 data profile 不把旧 bound 会话显示成 legacy。

`/api/chat` 在现有主记忆一次读取后构造请求内模型作用域，流式与非流式均调用发布用途代理；每次迭代后释放作用域，关闭流时恢复原作用域清理。既有 message structured_result 原子保存内部 `_network_model_sources`，消息 API 不向客户端输出它。同一上下文后续调用复用原准入及父来源，不能据旧消息显示内容新增准入。聊天 HTTP、来源、主记忆与会话接口组合 **51 passed**；真实 HTTP 入口测试使用合成 provider，并替换相邻 orchestration，不冒充完整五层链验收。

受控标题现在等待首轮完成后触发，沿用原 owned 用户消息、原准入、原发布及网络绑定；模型实际发送前重新检查身份、会话、来源与撤销。不新增标题记忆或准入记录，模式切换时仍归原会话。标题运行时及原标题测试 **26 passed**，用途作用域相关 **24 passed**；前端相关 **50 passed**，类型检查通过。

Embedding 已增加发布配置适配器、请求内用途代理和工厂接线，复用原 EmbeddingProvider 与 GovernedHttpClient。候选索引绑定不可变 Model Access Embedding 快照，逐行读取并校验真实 fingerprint；快照不一致会在读取知识库源文件前拒绝，不能用声明值伪造旧向量兼容。管理端现可先调用 `/api/model-access/v1/embedding-snapshots/freeze` 冻结已探针验证的配置，再用 `/embedding-snapshots/activate` 显式提交知识库与候选索引版本；服务端逐目标复核 `knowledge.release.manage`、ready 状态、artifact、fingerprint 与 snapshot 绑定，通过后才以 CAS 切换活动版本。缺少 readiness、未授权、索引不兼容或并发冲突均保持原活动指针。快照/API/容器定向复核通过；尚未建立“按冻结快照重建真实知识库”的授权入口，也未对业务知识库执行重建或切流。

本机只读盘点共有 4 个 active、confirmed 的 release_v1 知识库，共 52 份文档；当前 `egress_grants` 为 0。其余 active 知识库处于 PENDING 或 legacy，不纳入外发候选。未读取正文、未创建许可，也未执行重建。首轮若获准，应只选一个明确知识库试点，不做全量切换。

画像生成已仅选取与当前 content manifest 的文件 revision/hash 完全匹配的正文记录，真实 generate 期间携带 typed 输入来源 scope；超限不截断 prompt。画像生成/重排/索引构建/语义查询不再吞掉 EgressPolicyDenied。相关三个画像模块的 **61 个用例均已验证通过**。但 scope 本身不授予读取或外发权，画像跨请求存储的可信来源仍待补齐。

许可管理 GET/POST/PATCH 已注册真实路由，沿用当前资源可读性与独立审批权限。审批界面与本人原件许可已接线，首次未发布知识库资料的许可与非聊天任务仍待接入。

### OCR 适配与上传校验（本轮增量）

新增 GLM 发布 OCR 适配和合成 PNG 探针，复用已有逐页 PDF 和表格解析。单页媒体合同记录原文件版本、原文件字节数、实际图片哈希/大小/宽高及完整 JSON 请求体大小；原文件限 50 MiB、请求体限 5 MiB，Base64 不冒充文本 token。`ModelRequestRuntime` 只接受一个原文件根，`PurposeOcrProxy` 与既有 OCR 工厂/解析器已接线；实际发送前仍重新检查许可和原文件 SHA，不初始化无关旧 OCR 模型或下载。Pillow 仅 OCR 分支按需加载，缺失明确返回能力不可用。

异步上传 worker 在调用 parser 前核对已保存任务的文件大小和 SHA，同长度替换也拒绝。上传服务保留模型权限拒绝为受控错误，失败不保存附件。新请求作用域、上传任务、既有附件及模型作用域测试组合通过；另一次 OCR 适配/探针/策略/真实解析器/容器回归为 **233 passed, 2 skipped**。跳过的可选依赖用例不计为通过。测试只使用合成文件和隔离传输，未执行业务资料外发。

现有附件 `AttachmentAnalysisManifest.content_hash` 是抽取文本哈希。原件已复用 blob/catalog 保存为 `uploaded`，使用稳定 `original:<attachment_ref>` 和原始 SHA；解析成功仍使用同一 attachment_ref，文本 manifest 身份不改。待许可不占 writer lease 或 worker 的 120 秒期限。raw 许可通过既有 GET/POST/PATCH 接口管理，ready 文本由服务端解析到原件父来源；撤销原件许可会阻止后续外发。原件存储/目录/0047 迁移 **32 passed**，来源与许可 HTTP 组合 **34 passed**。

任务现已持久化原件引用、网络/模型版本上下文。新 worker 从存储读取原件并验证任务哈希，未携带作用域或提供替换 bytes 均拒绝；取消或结果发布 CAS 失败只撤回结果，保留原件。实际 OCR scope 每页重查 owned 会话、任务状态、身份、runtime profile/source binding 和许可，HTTP timeout 也受任务绝对 deadline 限制。worker/原件/既有附件组合 **35 passed**；真实 SQLite/许可/原件/OCR worker（供应商传输与发布快照为合成邻层替身）及聊天来源/HTTP 回归 **37 passed**。新 0048 迁移测试已修正合成会话 fixture 的必填字段后通过；其余 SQLite 持久化 **20 passed**。这些范围重叠，不相加为发布 gate。

原件 HTTP 和共享 DTO 已注册：保存原件不执行解析、创建任务或写聊天消息；处理接口重新核对 owned 会话与固定版本。新 HTTP 与旧任务接口组合 **34 passed**，Ruff 与新增共享类型 TypeScript 检查通过；覆盖会话撤销、他人附件、原件保留、模式/开关拒绝和幂等。前端两步上传已接线：仅 ready 后写入可问答的 attachmentRef，等待许可保留 originalRef，手动重新处理不重传原件，刷新在途任务只读取旧 job；账号/会话切换丢弃旧结果，409 不自动重发。相关 Vitest **49 passed**、vue-tsc 通过。管理员许可面板已接知识库访问控制与我的附件，独立能力控制显示；三条只读选择接口复用当前可读文档与本人原件，相关后端 **43 passed**、前端 **21 passed** 和类型检查通过。知识库等非聊天后台任务仍需完整上下文，因此 OCR 发布 gate 暂不开放；不能把上传 worker 的隔离通过视为全部 OCR 调用点完成。

前端 `ensureAttachmentSession` 已直接复用当前 owned 模式 binding，绑定不匹配或模式被阻止时拒绝，避免进入旧会话创建分支；此前两个相关前端测试文件 **45 passed**。服务端另行保存原件并固定任务上下文，前端复用会话不替代这些授权检查。

## 前端实际验收

聊天输入链 `Composer → View → dialogue → business → chat HTTP` 已接通。切换成功才创建并激活新上下文，保留文字草稿，清除附件/历史分析引用；在途任务保留原会话归属，409 不自动重发。该批 **105 passed**，后续标题改动相关 **50 passed**（范围重叠，不相加）。

简化回答方式界面新增浏览器单点验收 **1 passed**：真实渲染的对话底栏只呈现上传、回答方式和发送，展开菜单显示内网问答、云端问答、联网搜索及管理员配置说明；选中方式只展示简短接收方范围。附件就绪后不再增加三个快捷按钮；加载、空列表和失败重试均有明确状态。验收使用合成网络配置，不调用真实模型或业务资料；截图为 [08-chat-answer-method-live.png](../design/previews/model-access-2026-09-14/08-chat-answer-method-live.png)。

模型中心 Playwright **2 passed**：新增/测试/保存后重测/分配用途/显式发布/刷新恢复，以及冲突保留表单与内存中的密钥、关闭抽屉后销毁密钥、Esc 焦点恢复。该浏览器测试拦截合成后端 API，不能替代真实后端端到端。已修复测试误拦截 Vite `/src/api/*.ts` 的空白页，以及抽屉关闭图标被通用按钮 padding 挤小的问题。四主题 1600×1050 截图逐张检查：
[梅染橙](../design/previews/model-access-2026-09-14/06-live-model-drawer-apricot.png)、
[原主题](../design/previews/model-access-2026-09-14/06-live-model-drawer-original.png)、
[slate 主题](../design/previews/model-access-2026-09-14/06-live-model-drawer-slate.png)、
[紫色主题](../design/previews/model-access-2026-09-14/06-live-model-drawer-violet.png)。

最新完整前端验证 **129 文件 / 756 passed**；此前 vue-tsc 通过，原件上传与许可面板已计入本次全量。首次执行发现既有 TracesPage 账号记录测试仍依赖旧表格与默认显示 request_id；仅更新测试为当前卡片的账号、问题、确切请求 ID 集合与双向搜索隔离，未修改页面。完整后端、受影响 evaluation、三种模式的真实供应商主链验收均尚未完成。

## 尚未完成

全部辅助/后台任务的可信上下文、画像来源跨请求持久化、入库前版本许可、OCR 发布与上传任务衔接、文档 Rerank 真实服务验收、Embedding 重建与发布衔接、资料许可完整端到端验收、免费搜索正式适配器与五层主链、完整发布 gate。新模式缺必要依赖时明确拒绝，不能进入旧模型路径。尚未对真实业务资料执行任何新模型或搜索调用。

已知实现限制：标准库 DNS 查询不能取消；最多四个 DNS worker，超时占用槽直到系统查询返回，饱和时拒绝新请求。流式读取有显式关闭和总 deadline；过程退出仍可能等待系统 DNS 超时。

## 2026-09-16 本机 GLM 文本配置

本机 `glm-5.1` 已导入加密配置并绑定 10 个文字用途。按[智谱 GLM-5.1 官方参数](https://docs.bigmodel.cn/cn/guide/models/text/glm-5.1)补齐 200K 上下文、128K 最大输出、流式、结构化输出和工具调用能力；使用合成输入分别完成普通回答与结构化用途真实连通探针。草稿 revision 5 已发布为激活版本，凭据仍不可读回。配置发布只表示文字模型版本可选，`FF_V2_NETWORK_MODES_V1=false` 继续阻止真实问答流量切换；Embedding 索引未准备完成前，云端知识问答仍判定不可用。

模型配置页将重复用途探针归并为普通回答与结构化输出两次，连接卡片区分“连接已就绪”和“配置已发布”，GLM 无上传 Logo 时显示本地 SVG 图标。主区仅保留一个默认文字模型，向量、OCR、重排和专项用途收进高级设置；未注册完成的搜索提供商不进入模型服务抽屉。模型配置与对话相关组件定向 **61 passed**、浏览器单点 **3 passed**；按用户要求未运行全量前端测试。


## 当前系统可见性修复与本机接入（15:15）

用户要求立即看到今日界面，并报告侧栏「模型配置」消失。根因是菜单已经改用独立 `model_access.read`，当前 admin 尚无该能力；管理开关同时被错误用于运行切换。修正 LLM、OCR、Embedding 工厂、聊天入口、附件能力和旧出口检查：仅配置管理开启不切换原模型；network_modes 或既有绑定/切换标记仍阻止不安全旧路径。回答方式菜单可展示三个服务端明确未开放选项，旧未绑定会话继续原流程，已绑定会话不能降级。

通过现有 RoleStore 创建自定义 `model_access_admin` 并仅赋予现有 admin 账号，包含 model_access.read/manage/publish 与 network.external_model.use；内置角色保持原样，未创建任何文件外发许可或网络会话绑定。管理角色建立前 SQLite 备份：`data/backups/startup/app-admin-ui-20260914T070843818663Z.db`。部署允许列表仅加入当前已使用的智谱 HTTPS 服务；既有模型凭据没有自动迁移，发布数和切换工作区数均为 0。

真实启动暴露 `_REQUIRED_ALEMBIC_REVISION` 遗留为 0045，已同步 0048 并新增与 Alembic head 一致的检查；实际迁移库经 init_db 校验通过。采用项目 `start-dev.ps1 -RestartApi -NoBrowser -LauncherMode` 重启 API，最后于 15:15 完成 READY；复用原 5173 前端，5100 health/readyz 返回 200。实际 OpenAPI 注册配置接口，Vite 返回包含模型菜单的新导航代码。使用 admin 刷新身份后入口为 `/admin/model-config`；未声称已经验证当前用户浏览器的登录后截图。

管理/运行隔离及聊天、原件接口、标题、容器组合最初 **137 passed / 1 failed**；失败是 FastAPI 延迟路由对象不具备 path 的测试假设，改为读取实际 OpenAPI 后该用例 **1 passed**。相关前端 **49 passed**、vue-tsc 和 Ruff 通过；实际配置变更后镜像/默认值/权限检查 **3 passed**，迁移 guard 新检查 **1 passed**。这些范围不相加为完整发布 gate。回退配置页：model_access_v1 设 false、同步 local YAML 并重启；既有网络限制不会随管理开关解除。可在角色管理撤销 admin 的此自定义角色。


## 文档重排发布适配与验证

新增 `jina_rerank` 专用协议，经现有 Reranker 和请求内用途代理运行；不把重排当聊天 completion。
完整输入与实际 HTTP JSON 字节一致，输出必须逐一对应所有候选，仅变更 score 和顺序，保持正文、
版本、来源与引用字段。缺预算、错协议、无对应用途探针不得发布。发送前检查当前来源/许可，
部分或畸形结果、超时直接拒绝。本地 CrossEncoder 显式 local_files_only 且禁用远程代码。
未新增真实重排目的地、密钥或调用，network_modes_v1 仍为 false。

适配、发布 gate、管理 API、快照/运行、OCR 前提与旧重排启动回归合跑 **159 passed**，Ruff 通过。
其中真实本机 socket 测试验证完整授权文本与实际发送 JSON 一致，不使用外部供应商。
独立代理验证真实 HTTP 发布、SQLite 发布/绑定/许可/audit、请求用途代理及二次权限检查 **8 passed**；
来源读取与上游响应为合成邻层替身。真实 ChatModelSources 的文档版本与缺失来源检查 **4 passed**。
最初发布测试误读嵌套响应字段，修正为读取 state 后通过；业务响应合同未改。
这些测试范围有重叠，不相加为全系统发布 gate。修改尚未要求再次重启当前正在使用的 API；
界面管理已于 15:15 接入，新增重排运行代码需下次重启载入，完整模式切换仍未开放。

## 用途完整性与授权拒绝传播

发布与网络入口现从一个纯函数计算所需用途，复用现有 FeatureFlags、AppConfig 与
PurposeId。聊天不再因只有 answer 绑定就显示可用；原有文档向量查询实际会使用 Embedding，
所以未完成索引发布接线时仍须保持不可用。独立标题、画像和 OCR 仅扩展发布需求，不把普通
聊天当上传任务。函数不读取密钥或构造提供商，不按关闭的总开关删去待发布依赖。
纯需求函数 **22 passed**；实际 API 组合、旧会话接口与配置隔离 **14 passed**，Ruff 通过。

追问改写与语义理解两处宽泛异常捕获原会吞掉 EgressPolicyDenied，已单独重抛同一个拒绝；
普通供应商超时仍保留原降级。两文件 **34 passed**。受影响检索、确定性标识符、路由及
冻结 Query Understanding/KB Release Snapshot acceptance 合跑 **136 passed**；冻结样例与
阈值未修改，后者执行其已有真实守卫。该批同样不等于完整后端或真实供应商验收。


## 用户要求简化操作与导入当前 GLM（15:49 起）

主页面默认不显示 13×2 用途表，使用默认文字模型与单模式视图，特殊用途收进高级配置。
连接抽屉突出服务、Key 与型号，地址/唯一协议自动带出，名称自动补齐；能力参数与 Logo 折叠。
保存并测试只提交一次 Key，随后用已保存凭据检查型号；保存并发布合并原分步操作，失败不发布。校验失败时保留当前抽屉内的 Key，关闭抽屉时销毁。
保留单独指定用途、其他模式及专用模型，不将通用默认模型分配给 Embedding/OCR/文档重排。

用户明确要求将当前 GLM 带入页面。通过本机维护操作，核验 admin 当前 ACTIVE 与 model_access.manage，
复用既有 SQLiteModelAccessStore 的加密/CAS/审计写入，不伪造登录会话。此前草稿为空且无发布；
以当前唯一获准智谱地址导入 glm-5.1、既有 Key 和十个文字用途草稿绑定，未知容量保持空值。
实际从存储解密核对原 Key 一致，检查公开 DTO 不含原值，active release 仍为空；不打印原 Key。
已备份 data/backups/startup/app-before-glm-import-20260914T074917Z.db。
页面保留密钥显示 ********，更换时才填写新值；星号不会作为凭据保存。

本轮按用户要求仅单点验证：模型配置与对话相关组件 61 项、浏览器流程 3 项通过。未执行全量测试。

浏览器执行模型配置两个单点场景，**2 passed**：单次 Key 保存测试、默认模型批量绑定、自动保存/校验/两类用途探针/显式发布及刷新恢复；冲突时保留表单和内存 Key，取消后恢复焦点。使用合成 API，不冒充真实提供商验收。单杏色 1600×1050 截图 07-simple-empty/drawer/configured.png 已检查。前端 Vite 热更新，无需重启 API；导入草稿从现有数据库即时读取。
