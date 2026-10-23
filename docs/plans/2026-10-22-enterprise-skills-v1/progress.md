# 执行与验证记录

## 2026-10-23 办公能力与缺口对齐

- 根据负责人关于常见办公场景及 Excel 跨文件填表的要求，核对现有合同、输入物化、Agent 输入、内容验证、五层适配、下载和界面，形成[14 类能力矩阵](capability_gap_matrix.md)。
- 将原件物化、任务规则、单元格/编辑范围核验列为共同前提，建议首条合成验收为 A.xlsx→B.xlsx；后续复用到清洗、模板填充、批量和多步骤。仅记录建议，未批准新增跨层合同或推进发布。
- 本次只新增盘点文档并更新现有计划/发现记录；未修改运行代码、开关、模型配置、业务库或生产流量，未追加真实 Agent 调用，也未重跑测试。历史成功、失败和仅实现部分分别列出，不将上游能力宣称为企业已可用。

## 2026-10-22 启动

- 已完整读取用户任务书、仓库约束、五层 ADR；启用 planning-with-files，将阶段记录集中在本目录。
- 已定位现有技能目录/编译合同与聊天 slash 入口，正在追踪后端实际请求路径。
- 未新增运行能力、未安装依赖、未改真实账号/授权/模型配置、未提交或发布。
- 后续：核对 DSH PyPI 实际发行及项目目录/执行合同，形成最小纵向接入决定后实现。

## 阶段 0 首轮核对

- 已证实现有 slash 为 prompt-only、固定目录只读；不可将历史 E0 能力宣称为完整技能平台。
- 官方包版本已确认 0.2.1rc2，Windows x64 wheel 可用；开始隔离安装核对。

## 2026-10-22 最新方向与手动交接

- 负责人确认采用受控 DSH Agent：复用官方 Agent 执行与办公技能，作为既有 Execution 的执行器；替代此前仅直接 Office API 的方向。
- 已更新 task_plan.md：职责边界、真实 Agent 纵向流程、任务隔离与模型代理、授权/验证/取消、版本升级回退及交付门禁。
- 负责人指定承接聊天为【BUG修复-025】，并允许无法发送时提供提示词手动转交。本会话未找到可用聊天发送工具；计划保存在共享仓库，提供复制提示词，不宣称消息已发送。
- 本次只修改计划记录，未恢复安装、部署、模型调用或真实数据库操作。原真实业务验收暂停保持有效。

## 2026-10-22 网络与更新边界补充

- 将后续讨论正式补入 task_plan.md：独立更新通道、离线包、运行时不自动下载、云模型经代理仍属于外发、逐轮来源/接收方授权、升级不得扩权。
- 阶段 1/5 增加实际出网阻断、代理允许/拒绝路径、离线包更新及回退证据；完全不出公网作为需另行确认并验证的部署目标，不自动更换现有模型。
- 本次仍仅更新文档，未执行网络隔离/出网测试，未代发给其他聊天。承接者需读取计划中的“技能更新、网络访问与数据安全”补充节。

## 2026-10-22 按新计划继续实现

- 重新读取全部最新计划，保留“更新、模型与Agent网络分开治理”要求；没有恢复旧确定性生成方案。
- 目录/授权/不可变版本、ScopeGrant/五层适配、员工显式聊天、管理员真实会话试跑、任务CAS/幂等/取消恢复、历史事件和授权下载已接线。生产执行不再构造宿主 Office Python；官方 SDK worker 仅在固定镜像中运行。
- 模型逐轮复用既有 ModelRequestRuntime 和 GovernedHTTP；完整工具声明、调用/返回、派生内容绑定当前文本/附件闭包。原件附件授权、接收方变更和运行中撤权均有合成拒绝回归。Worker metadata/单轮输出新增 32768 上限，且不放大已发布绑定限额。
- 修复早期取消可能迟到创建的竞态：先 docker create 完成，再 start/attach；任务数据在创建确认后发送。派生容器带部署范围摘要，启动/关闭校验标签、身份和名字后回收；当前单API协调器，不承诺多进程租约调度。
- 已补当前 Agent ADR、API合同、操作指南与系统运行指南；离线包CLI只加载验证过的精确镜像，不自动激活、发布、授权或切流。
- 验证：宿主/模型预算/旧模型生成器/派生交付一组合计 **108 passed**；聊天/记忆/模型/配置回归命令完成（145个用例，输出无失败）；Backend成员报告 Office/managed **49 passed + 1 skipped**、相关普通聊天 **94 passed**；前端相关 **245 passed**、vue-tsc/ESLint通过、9个隔离浏览器流程无pageerror；离线包 **40 passed**；官方worker **14 passed**。这些组合存在交集，不汇总成唯一测试数量。
- Alembic 0059只做隔离库测试，未迁移live库；两枚flag的本地配置true，安全示例false。没有自动重启服务、发布实际技能、变更live账号/模型/授权、提交或推送。
- Docker旧IPC错误曾阻塞，已保留数据并停止扩大修复。负责人随后通知环境正常；已实测Linux engine 29.7.2。正式镜像开始构建，首轮Docker Hub鉴权端点超时；正在核对本地官方缓存与可信源，不放宽运行隔离。
- 真实 Agent、批准模型多轮、真实容器中断/恢复、直接联网拒绝和离线转入回退仍待实跑。历史 Analysis 与自定义技能包尚缺合适的受治理模型出网来源策略，分别明确拒绝，不宣称三个场景均完成。

## Docker 恢复后的真实验证

- 已使用核对过官方 RepoDigest 的本地 Python 基础镜像和仅三文件的构建上下文，构建 SDK/runtime 0.2.1rc2；资源下载器创建的私有目录导致 UID10001 首次 health 拒绝，已将镜像内公共资源统一为 a+rX,a-w。
- 镜像 `sha256:f3c3061319b3f98ed40635726f140eab5ee1a5a5f319c4261a4256bda7f2b72a` 的 hardened health 通过，19 项资源摘要和 8 份官方技能文件已取得。外网/宿主地址访问实际返回网络不可达；宿主 DNS 失败；系统目录写入只读拒绝；两次任务启动时 /task 均为空。运行 UID10001、CapEff0、NoNewPrivs1、2GiB/128进程/2CPU 已实查。
- 生命周期实跑暴露 ls→inspect 期间自动删除容器的竞态；宿主清理现对 inspect/rm 失败再次精确列举，只有成功确认不存在才视为完成。断连或仍存活保持失败关闭。宿主回归 **16 passed**。
- 随后真正调用 DeepSeekHarness.initialize 暴露原生绑定初始化失败：`node-addon-require-builtin-linux-x64-gnu`。未到首轮模型调用，正在检查共享库/临时挂载。静态 health 成功不代表 Agent 运行通过。
- 离线包解析与经典/OCI归档回归 **56 passed**；真实 Python 镜像 save/load 保持原身份和标签，但完整 DSH 离线包 CLI 仍在验证中。

- 已证实官方 runtime 的两处原生库分别解包至 `/tmp` 与 `$HOME/.cache/pkg`，Docker 默认 tmpfs noexec 使共享库无法映射。仅给两处独立限额 tmpfs 显式 exec；继续保留 nosuid/nodev、只读系统目录、UID10001、无能力、无网络、无宿主挂载。无需修改上游源码或重建资源，官方 SDK.run 已实际发出14种受控工具的首轮模型请求。
- 最新参数下网络/文件系统隔离重测通过；实际 SDK 启动后的取消、超时、恢复清理均结束容器并精确确认不存在（2.219/2.078/1.844秒）。这些停止实验未转发模型，和完整模型任务验收分开计。
- 完整 DSH 镜像生产离线 CLI export/import 已成功：660190208字节，SHA256 `e1e52c9d6076a7b6a229f01b5809a6a2158cae361be524fe199285f618a9fb57`，原镜像身份、标签与SDK/profile保持不变，activated=false。Docker29 OCI/BuildKit兼容修复后离线回归 **66 passed**；没有断开宿主业务网络或自动切换已发布版本。
- 宿主隔离/模型代理/旧模型生成器/派生交付/官方worker/离线包最终合并回归 **195 passed**。此前一次命令因测试文件名写错未执行任何测试，纠正为 test_office_skill_delivery.py 后完成。
- 批准 GLM 首轮已真实经现有出网治理放行，但响应DTO拒绝使试跑失败，尚未发布/授予实际技能。正在记录无正文的字段路径/类型诊断并修适配，不能按 egress_allowed 宣称文件闭环通过。

## 真实模型驱动的适配修复

- 已定位 GLM 非流式 tool_calls 附带 index：宿主适配器只在序号为严格整数且对应实际列表位置时移除此字段；不扩宽工具DTO，不丢失参数或身份。模型相关 **100 passed**。
- 真实 Agent 完成9轮获准模型调用后触及原115秒worker截止（模型耗时累计110.328秒），未产出可验证文件。依据实测在授权范围内准备240秒办公候选，最多16轮、每轮取既有模型绑定/90秒/剩余时间较小者；不改变300秒ScopeGrant或来源权限。
- 普通 PlanExecutor 原 AgentExecutionBudget 保持120秒；只有Office装配注入单次能力调用/240秒预算类型。首次扩大Office值暴露共享预算构造仍使用120秒，已通过注入解决；预算类留在application，避免低层office DTO导入planning造成循环。办公/取消/路由/预算 **88 passed**，共享调度普通/V2/循环/冻结回归 **114 passed**。
- 新候选 `sha256:30e679e1824dcbe4e4359258c236d3698d901d839a66794cb6e2dd83b2da263c` 在旧f3c官方资源上离线构建，只变worker与image摘要，旧tag保持。新清单max_task_seconds=240；旧清单无此字段仍120秒。新候选隔离及4项实际生命周期通过。
- 新候选生产离线CLI转入通过，660235264字节，SHA256 `68e04b2d8d8a1b589dd777cbd732b831e82d2aec84160fe8c1c1b600299ec284`；新旧标签、镜像身份及SDK标记均保持，activated=false。没有断开业务宿主网络或自动激活。
- 固定容器的DOCX/PPTX→PDF/PNG、XLSX SUM重算实际通过；PPTX Arial/XLSX Calibri字体警告保留，返回仍unverified_operation，不因此授予事实验收或下载。
- 新预算首轮实际试跑因既有发布模型绑定60秒的提供方超时失败，没有放宽该绑定。新隔离任务重试中。另修正worker硬截止退出124应映射TOOL_TIMEOUT而非通用失败，并在容器创建后、写入材料前再次核验当前权限；宿主 **23 passed**。

## DOCX 生成后的内容核验

- 一次实际任务完成16轮模型调用后触及模型调用数上限；未增加轮数。收紧任务提示，只加载目标格式官方技能、先完成文件和来源索引再做可选预览。
- 随后官方 DeepSeekHarness.run 正常结束，16轮批准 GLM 请求累计180.313秒，任务191.455秒，产出真实DOCX并到达verifying。Evidence拒绝 `OFFICE_SOURCE_VERSION_MISMATCH`；未发布、未开放下载，未将候选产物当作交付成功。
- 来源引用现由宿主在再次授权后物化 `/task/work/skills/inputs/sources.json`，只含source_id/text_sha256/locator，供生成脚本程序化复制。完整原文仍走原受治理prompt，不把大文本追加到受256KiB单文件限制的技能资源通道。公开技能包先按pin核验，新增输入文件不能来自导入包；Evidence继续对照原始封闭输入核验。
- 引用物化、来源权限与执行合同相关 **46 passed**。此前Office/目录/模型/离线/迁移合并回归 **307 passed, 1 skipped**；skip为旧opt-in真实Office fixture，不能计作真实Agent通过。各轮测试有交集，不累计为唯一数量。
- 已启动新的独立DOCX任务，依次验证管理员试跑、隔离库发布授权、员工执行和原件/PDF/PNG下载；真实业务库仍只读，门禁不变。

## 2026-10-23 原文物化与独立候选

- 元数据文件使13轮真实GLM任务产出的4条来源标识/hash/locator前缀全部通过；随后原始整行引用检查拒绝 `OFFICE_SOURCE_QUOTE_MISMATCH`。原输入为单行四句话，模型自行拆句；保持原始合成材料与整行核验，不用改成多行规避问题。
- 改为在授权后物化完整authoring JSON，128KiB字节分片；生成脚本按文件名拼接、UTF-8解码、读取源text再splitlines。任务文字、原文、来源摘要与制度差异来自同一个服务端输入；既有Evidence/Analysis仍独立读实际产物。模型不再需要手抄原文/哈希/差异对象。
- 原worker总文件2MiB小于1M字符输入的最坏UTF-8大小。独立候选 `sha256:641e4ac7070712beb15617b8230dddc17fc56511ed94ea4c095f0f4b10d16939` 的任务总文件额度8MiB，64文件/256KiB单文件/240秒及其他隔离不变；公开导入包检查额度不变。候选FROM精确30e离线仅COPY worker，旧f3c/30e标签保留。旧镜像缺少新额度字段仍2MiB，过大输入保留原inline prompt行为，不强行发送新额度。
- 宿主/来源/执行合同 **50 passed**，包括百万字符中文/Unicode完整重组与旧镜像容量回退；worker **19 passed**，包括8MiB边界、单文件/数量上限和清单错配拒绝。新候选实际health/隔离已通过，正在复测真实Agent纵向流程。
- 官方load_workspace_dependencies确定性工具探针及同镜像bundled Python实跑确认docx/openpyxl/pptx/lxml可直接使用；中文DOCX和简单XLSX/PPTX保存重读通过，无安装/下载/外部模型。此证据仅证明创作环境，不替代Agent验收。

- `641e`候选首次真实Agent管理员试跑 **succeeded**，通过Evidence/Analysis。13轮批准GLM调用中，上游自行修复IndexError和命令错误后正常完成；随后隔离库的真实发布/用户授权成功。员工第4轮遭遇现有60秒模型绑定超时，未开放下载。原记录：`docs/reports/skills-v1-synthetic/managed-real-agent-docx-exact-source/verification.json`。继续复用已验收pin和合成库、新员工任务重试，不重复管理员试跑或伪造成功标记。
- `641e`生产离线CLI导出/导入通过：660269568字节，SHA256 `06106e67069b6d537ecff72cab93a6a4871a0e774bf210e4415bd6647d3ac377`；三版标签、精确ID/RepoDigest/SDK标记保持，activated=false。8MiB真实任务文件落盘摘要一致并实际启动SDK首轮请求后清理通过；该探针未调用外部模型。证据见 `.dsh-validation/offline-dsh-641e4ac7-result.json` 和 `material-8m-641e4ac7.json`。

## 合成 DOCX 真实纵向闭环通过

- 员工重试使用已验证管理员试跑和已发布精确pin、全新会话/任务工作区，8次批准GLM调用全部成功（105.454秒），完整流程138.26秒。官方DSH生成36862字节DOCX，主链Evidence/Analysis通过，原件/PDF/PNG的真实HTTP下载均200，中文文本与PNG解码检查通过。重开SQLite engine/store后运行历史一致；原件跨会话、跨账号、撤销技能授权下载均404。
- 证据：`docs/reports/skills-v1-synthetic/managed-real-agent-docx-employee-resume/verification.json`，包含原管理员试跑证据路径；同目录保留真实DOCX/PDF/PNG。所有发布、授权和任务写入仅在`.oa-*`合成验收库，live模型库只读。
- 人工查看PNG：中文可见，但有空“会议结论/行动项”，并在原文含负责人时仍显示“负责人：待确认”。V1当前只验证整行摘录/定位与产物一致性，不等于会议语义完整性或排版质量通过。已明确提示词表不是必填清单、避免空分区及把已知字段标未知；该提示改善仍待真实复测，未改变Evidence门禁。真实业务验收继续暂停。
- 最新Worker/host/模型broker/派生交付联合回归 **114 passed**。继续XLSX/PPTX与制度对比实际验证，历史Analysis完整来源出网许可仍受阻。

- PPTX真实员工任务14轮模型均成功（218.971秒），Primary达到delivery_ready；后续验收脚本因宿主无python-pptx中断，未将其误判为Agent生成失败。检查脚本改用项目已有OOXML提取，通过同一成功任务零模型复核原件/PDF/PNG下载200、中文内容/PNG解码，3种产物形态×跨会话/跨账号/撤权9项均404，store重开一致。证据为`managed-real-agent-pptx/verification.json`和`managed-real-agent-pptx-downloads/verification.json`。真实PNG是一页标题+原文摘录，无空分区或未知负责人；仍不代表语义总结质量验收。
- DOCX同样补齐零模型3×3下载拒绝矩阵，证据`managed-real-agent-docx-downloads/verification.json`。XLSX首次新任务遭遇60秒提供方超时，无候选；保持绑定不变，以简短循环读取材料的提示新建任务重试。
- `apps/api/.gitignore`仅排除本任务本地SDK/资源缓存、镜像构建/离线包、`.oa-*`合成库与`.mst-*`测试目录，防止大型运行资产和本地数据库被误提交；未删除这些回退/验收资料。摘要和合成输出证据仍在docs/reports下。

## 双附件真实路径与运行中撤权

- 制度对比最初在模型发送前分别被 `source_not_readable` 和 `egress_source_denied` 拒绝。验收脚本改为复用真实附件 catalog 的 reserve/publish 和正式 NetworkSourceService 出网 grant；四份合成原件各自绑定 owner、hash、version、既有批准接收方和 answer 用途。授权仅写隔离库，授予所需最小临时角色后立即撤回，不修改生产来源门禁或 live 配置。
- 正式双附件路径随后暴露顺序缺陷：ScopeGrant 的附件集合按字典序规范化，Route 保留用户选择顺序，OfficePrimary 直接比较二者，逆序时误拒 `OFFICE_ATTACHMENT_SCOPE_MISMATCH`。修复只排序比较，不重排 sources 或制度新旧关系。另外核对发现 manifest.content_hash 是解析文本摘要，应比较 source.text_sha256；原件 source.content_sha256 仍由 require_authorized_inputs 重读复核。TXT 原件与解析相同，这一指纹缺陷不是该次 TXT 失败原因，但影响 DOCX 等输入。
- 新回归覆盖逆序双附件、原件/解析摘要不同、篡改原件或文本、缺少/新增/重复选择拒绝。先复现失败，再最小两处修复；Office 路由/运行、普通 ScopeGrant 与附件 resolver **65 passed**，Ruff F 通过。未改合同字段、授权范围或普通路由。
- 实际 SDK 启动后，在第一次模型转发前经正式 catalog 撤销员工技能 grant，原模型 factory 返回 `skill_not_available`。持久任务 failed、artifacts 为空、实际容器清理确认通过、模型请求数 0；证据 `managed-real-agent-running-revocation/verification.json` 标记 `control_verified`，没有标成业务成功。
- XLSX第二次真实尝试在12轮成功后剩余任务时间不足，第13轮触及总预算；没有工具错误，主要时间耗在多次write（合计约141秒）。改进提示要求同一短脚本、同一blocks集合同时生成文件与sidecar，再以新任务验证；不提高60秒模型绑定、16轮或240秒上限。

- 双附件修复后的真实制度对比全链通过，证据 `managed-real-agent-policy-source-order/verification.json`：管理员13轮/140.422秒、员工10轮/103.592秒，实际批准GLM共23轮；正式试跑/发布/USER授权、Evidence/Analysis、重开历史与原件/PDF/PNG下载均通过，9项下载越权拒绝均404，两个worker清理确认。人工查看PNG，100元改为200元、5日期限保留，制度一/二和修改前/后顺序正确，无空分区。
- 正式聊天/来源/模型入口回归 **21 passed, 1 skipped**（旧可选固定Office fixture）；精确拒绝原因回归 **18 passed**，证明篡改原件仍在当前来源授权处被拒绝。测试有重叠，不累计唯一数量。
- 早期 `managed-real-agent-policy-catalog` 的诊断将进入模型函数误记为invoked_provider=true；实际在 `_prepare` 的来源授权处即拒绝，无HTTP发送。探针已修正NetworkPolicyError的计数，保留旧证据不覆盖，旧失败不计为真实模型调用；成功制度对比23轮均有真实usage响应。

- 最后一次 XLSX 改进提示后的实际尝试仍超时，停止继续重试。证据 `managed-real-agent-xlsx-single-script/verification.json`：14轮成功，第15轮触及剩余20.531秒预算，模型总耗时224.093秒；三次write分别46.078/44.984/39.719秒，一次IndexError被上游正常修复。无回传候选、无可下载产物，worker清理确认。固定Office XLSX重算和单测通过不能替代此真实Agent失败，既有60秒调用/240秒总预算及验证门禁保持。

## 实际代理拒绝与取消等待边界

- `scripts/skills_v1_proxy_boundary_probe.py` 复用正式 ModelRequestRuntime/NetworkPolicyService、批准模型只读快照及真实SDK首轮/工具后续请求，在HTTP之前设置断路器，外部模型调用0。14项检查中，模型/URL替换、接收方摘要变化、actor/session/hash不符、其他未授权来源DTO、解析后的来源集合漂移共11项在HTTP前拒绝；合法首轮/后续轮通过授权后由断路器停止。正式拒绝审计已保存。
- 两个真实641e隔离容器同时存在，A可重读自己的canary，B通过官方read读取同一路径返回not found；两个容器均已清理。直接在宿主测试代码中改工具字符串、仍保留原来源集合的故障注入不会被语义识别，已由HTTP前断路器拦住外发。这证明固定来源集合不是逐字符串语义DLP，不代表B实际能读A文件。详见 `docs/reports/2026-10-22-dsh-agent-isolation.md` 追加节及 `.dsh-validation/proxy-boundaries-641e4ac7/result.json`。
- 首次真实API取消返回200，running→cancelling→cancelled、无产物、历史重开一致且容器清理确认，但探针因要求0模型而失败（存在一轮7.578秒真实请求）。检查发现host在await stdout后和模型返回后缺少取消重查；修复这两处并在线程实际开始前重查，防止迟到消息继续转发或落盘。先复现6项失败，再通过宿主/正式任务服务/五层运行 **79 passed**；原120秒与新240秒均覆盖。已发出的远端请求不能撤回，后续实测记录实际发送与取消时序，不将0外发当任意取消时机的承诺。

- 最新会议 DOCX 提示改善复测 `managed-real-agent-docx-presentation-review/verification.json`：14轮批准GLM均成功（151.639秒），返回36826字节候选；三条支持的source/hash/locator/整行quote通过，但Analysis以 `OFFICE_FACT_NOT_VERIFIABLE` 拒绝。该门禁要求每条fact恰好一个支持、fact.text与原始整行quote一致；引用正确不等于正文事实通过。任务未交付产物、容器确认清理，不能据此宣称新版提示的空分区/未知字段问题已修复。停止无新增依据的反复DOCX重试，真实业务稳定性门禁不推进。

## 正式服务异常重启恢复实测

- 独立脚本 `scripts/skills_v1_process_recovery_probe.py` 复用原真实probe的fixture/批准模型只读快照与trial路径，不伪造运行记录或复制成功标记。专用子进程创建正式任务和真实SDK容器，到首轮模型请求后停在转发前，模型/外部HTTP调用0。Windows虚拟环境启动跳板曾导致PID不符，安全中止并清理；改用实际解释器和既有依赖，父子PID握手核对通过。
- 自然异常退出场景 `managed-process-recovery-641e4ac7-v2/verification.json`：父进程只终止自己启动的子进程；DB仍running，容器随后因stdin关闭自行退出，新独立服务进程恢复持久任务。此轮不冒称证明了主动终止残留容器。
- 强故障场景 `managed-process-recovery-641e4ac7-orphan/verification.json` 明确标记 `paused_worker_then_host_crash`：只冻结该已核对run标签的容器，再终止自有子进程。全新服务进程的正式recover前容器仍存在；recover后实际容器消失，任务持久failed/skill_worker_interrupted、无产物、下载404，二次recover为0。同一合成库新trial再次到达真实SDK模型边界，证明恢复后可接纳；转发仍关闭，该新trial按预期失败，无业务生成成功声明。
- 两个任务容器finally均确认不存在；live库未写入，现有API未重启。该结果是实际进程恢复控制验收，不是完整线上部署重启、云模型恢复或业务语义验收。

- 修复后的正式API取消复测 `managed-real-agent-api-cancellation-verified/verification.json` 为 `control_verified`：SDK确实started/running，POST200，取消信号后约0.74秒持久cancelled，无产物、容器require_stopped确认、store重开一致。本次转发发生在取消前/后均0；只陈述此次时序，不泛化在途远端请求。此前一次健康预检失败但未保存具体reason，独立prepare重查health_reasons为空，不认定镜像损坏；保留失败证据。最终只读Docker查询无任何办公验收容器残留。

## 本轮交付与剩余门禁

- **真实运行通过的范围**：官方DeepSeekHarness.run与既有批准GLM的DOCX/PPTX、制度对比成功样本；合成管理员试跑/发布授权/员工执行、实际文件内容门禁、原件/PDF/PNG授权下载、重开历史和9项下载拒绝；真实隔离/代理拒绝、运行中撤权、API取消、超时与独立服务崩溃恢复；精确镜像生产离线CLI转入。所有写入均为合成验收库，未上线。
- **仅实现或回归覆盖的范围**：目录/GitHub与ZIP导入检查、精确版本与旧pin兼容、普通聊天/任务幂等与并发、前端slash/管理/历史界面及开关回退。前端曾通过245项测试、类型/静态检查及9项隔离浏览器检查；相关后端合并回归曾为307通过1跳过。本轮增量65、21通过1跳过、79通过有交集，不求和；未跑全仓回归。
- **受阻/未通过**：XLSX真实Agent最后仍超时；最新会议DOCX改善复测被事实合同拒绝，生成稳定性/语义质量未过；历史已验证分析与私有导入包缺完整模型出网来源策略，保持失败关闭；任意自由改写不在V1验证能力内；业务环境整体断网更新/失败回退、线上部署与真实业务验收未做。不得把已成功样本和固定Office检查升级为完整业务验收。
- 两枚开关 `FF_V2_MANAGED_SKILLS_V1` / `FF_V2_OFFICE_SKILL_EXECUTION_V1` 本地`.env`均true、代码及example默认false、YAML镜像一致。依赖0059迁移、当前身份/会话/来源/模型治理和精确镜像；本次未迁移live库，未设`.env`镜像覆盖，旧默认tag保留。部署前需人工选定候选并协调API重启；回退执行开关false并重启，必要时关闭目录，保留历史、产物、审计和旧依赖。未commit/push、发布生产技能、新启模型或切流。
- 已解决的实际问题是受控Office真实调用/来源物化/双附件授权误拒和取消等待竞态，并补齐真实交付及恢复证据。负责人独立判断能力尚未确认；仍依赖AI解释来源许可与任务撤权边界，可用“SDK已启动但撤权后首轮模型被拒绝”的真实记录复核。理解确认不代替产品门禁，也不增加开发审批。
- 最终probe/聊天fixture收口：`test_office_skill_chat.py` **9 passed, 1 skipped**，py_compile及Ruff F通过；独立代理边界/进程恢复脚本也已完成各自真实assert检查及Ruff/语法检查。所有代理停止额外模型调用，办公验收容器无残留。
