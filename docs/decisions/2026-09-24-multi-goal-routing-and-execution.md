# ADR（草案）：通用多目标理解与逐目标执行

2026-12-16 补充。授权活动清单可按[文档标题规范化规则](../api/multi_goal_routing_v1.md#2026-12-16-文档标题规范化)将明确标注的文件主名或系列标题唯一还原为完整文档名。只在原有按授权派生文档主体的入口适用，保持歧义澄清和逐项核验。撤销时停用调用方的 `allow_title_aliases`，回到 P4h 的完整名称要求。

- 状态：**所有者已于 2026-09-24 批准本 ADR 的三项语义边界；待分阶段实施，未切流量**

2026-09-30：目录、知识事实、受限全文与受治理订单已默认关闭接聊天；新 V3/V4 Evidence/Analysis 与 V2 Analysis/Delivery 保留不可执行与未映射目标。目录 V2 的普通失败只保留无载荷终态，成功项精确绑定原执行批次及当前发布清单，不给正文借 Citation。所有者已批准独立不可变 `release-document-review.v2` 审核清单锚定核心 `manifest_hash`，不修改核心 Release 语义。受限 revision-blob 全文只读当前 ACL/活跃 Release/revision/content_hash 的 TXT/Markdown，PDF/DOCX 无完整性证明不可执行。知识片段原回执 checkpoint V2／准入 V4 补齐合同也已批准，已接原执行器/存储/Evidence/聊天；旧缺证明记录仍不可回答。通用 HTML 制品已接原报告服务/原子存储/当前权限与审计，保存成功才标报告完成。P6 整体未完成，所有开关关闭。
- 日期：2026-09-24
- 依据：`docs/plans/2026-09-24-multi-goal-routing-execution-plan.md`、五层运行 ADR、QueryEnvelope/RoutePlan 权威契约、P0 基线。
- 归属：Query Routing 产生语义目标和授权；Execution 编译、绑定、调度；Evidence 按目标核验；Analysis 只分析已核验证据；Delivery 逐目标交付。

## 问题与决策范围

现有候选、RoutePlan 的 Goal 数组和执行器 DAG 是必要基础，但当前请求级槽位投射到所有 Goal，目标类型集合映射单一 target，普通结果没有完整的 Goal 实例回链。仅扩提示词或增加 `goals[]` 无法可靠识别日常 2～3 个意图、隔离其对象和条件，也不能完成依赖与受控交付；8～10 个目的用于极端场景压力检查。本 ADR 提议**扩展现有正式合同及单一主链**；不得新建第二套编排器、第二份记忆或绕开 ScopeGrant/Release/Evidence/Citation。

用户已确认：三主题找资料＝一个目的三个对象；订单查询＋制度总结＋产品清单导出＝三个独立目的；找最新制度→旧版比较→报告＝一个总体交付下的三个语义依赖任务。目的、对象、技术工具步骤分别建模；报告的内部渲染不计额外目的。2026-09-28 进一步澄清：正常用户通常只有 2～3 个意图，准确判断是否独立、是否有依赖、对象和条件归属才是日常验收重点；8～10 是极端样本，不是要求模型日常输出的数量。32 仅为结构上限。

2026-09-29 所有者进一步批准 P6c：保留已确认的 `knowledge.question_answer` Goal 身份，为“查找资料”增加显式 `document_catalog` 输出用途，普通 `list` 不自动改作文件目录。目录只读取当前 Grant 范围内活跃 Release 的完整文档身份；Execution、Evidence、Analysis、Delivery 仍须各自遵守五层职责。当前仅扩展候选/RoutePlan 的用途类型，未发布目录工具或打开流量。

同日所有者批准发布审核逐文档主题标签。当前局部实现把标签与 reviewer/time、revision/content hash 封入待激活 Release 的不可变 `release-document-review.v2` 侧清单；该选择不修改核心 Release 语义，最终侧清单/核心合同方案仍待所有者回复。Evidence 只能按活跃 Release 精确重读后作逐目标主题归属；没有标签或错版时不能用标题或片段词面代替。目录执行/交付及普通主题逐目标证明仍未完成，两个原多目标开关和新主题开关均关闭。

## 选项与建议

1. **推荐：版本化扩展既有 Goal/Plan/Result 契约，继续单一 RoutePlan 和 PlanExecutor。** 可显式保存目标实例、原文对应、逐目标约束、目标到节点/证据/交付映射；实现成本较高，但可逐层测试和回退。
2. 仅改 Understanding 提示词并复用现有 `target_for_goal_types(set(...))`：成本低，但同类型目标、参数隔离与依赖在授权/执行时再次坍缩，不满足目标。
3. 增加旁路“多任务 agent”编排：能快速拼流程，但形成第二条授权/证据/交付链，违反五层主链与仓库治理，拒绝。

推荐先在关闭新开关的前提下实施版本化合同；通过各阶段定向门禁后，仍需所有者另行批准启用。不得把 P0 测试通过当切流许可。

## 语义与边界

- Query Routing 中每个 `Goal` 是一个可由用户核对的结果要求。一个“找 A/B/C 资料”目标的 `subjects` 有三个项；“分别给 A/B/C 各写一份总结”若完成条件独立则为同类型三个目标；“汇总成一份”是共享交付偏好，不自动增加第四个目标。
- 每目标由其原始需求片段、对象、时间/版本/标识、输出意图、语义依赖组成。模型只给候选，服务端验证原文片段、稳定 ID、注册 Goal、确定性槽位与授权。`standalone_query` 不能作为参数、来源或完整性证明。否定/取消任务须先消歧为约束或会话动作；不能仅凭“不要”生成反向执行目标。明确被取消的需求保留安全状态，不执行。
- P4f 首版只允许显式共享时间：候选提出时间原文片段、作用范围和目标 ID，服务器按 Query hash/片段/范围/目标集合复核，再调用现有确定性时间解析器。局部冲突仅使受影响 Goal 澄清；共享来源 hash 随逐实例澄清状态保留。其他条件不得因目标顺序或 `standalone_query` 自动继承。这是内部合同决策，不授予文件、版本或执行权限，也不启用聊天流量。
- P4h 所有者批准首版文档身份仅作受授权活跃 Release 中的唯一精确名称匹配；同名、多解、缺匹配或缺版本依据时澄清，不用模糊标题、创建时间或模型建议猜测。先提供默认关闭的内部投影与非授权逐 Goal 匹配结果；待实例级 Grant/RoutePlanV3 消费端和 lineage 校验完成后，才能解除现有多资源安全拒绝。
- P4i 内部实例签发复用同一 ACL 快照与请求上界 Grant，在它有效时读取受限活跃 Release 并重新验证目标局部精确匹配；每个 Goal Grant 只能缩到已授权的一个 KB、文档与同源注册项。结果独立保留正式 Goal ID、revision/Release、上界 Grant 与快照 hash，供后续 RoutePlanV3 验真。旧签发入口、多资源拒绝与聊天默认路径不变；内部结果不可直接交给旧执行器。
- P4j 把 v3 RoutePlan 形式合同加到既有 RoutePlan 家族，但把依赖理解候选和签发回执的验真器放在应用层，保持原领域 `RoutePlanValidator` 不依赖 `agent_run`。v3 验真必须收到同一请求的原文解析、Goal ID 映射、实例 Grant；含文档时还须 P4i 回执。旧验证入口和 v3 执行引用继续拒绝；当前不接线上路由、执行器或流量，也不把路由验真通过等同于可执行。
- P4k 在唯一既有 `RoutePlanService` 上增加显式内部 `compose_v3`，由逐实例解析结果和同一 GoalRegistry 生成计划，再交 P4j 验真；不造第二个路由编排器。旧 `plan()` 及聊天行为不变。缺参、未证实共享约束、未映射依赖或结构化文件来源无法闭包时不返回可继续计划；10 个同类型目标及语义依赖仍分别保留。
- P4l 复用既有 v2 PendingRouteState 表达逐 Goal `ready / needs_clarification / blocked`，并在状态模型中验证依赖就绪闭包。初次内部 `clarify` RoutePlanV3 必须绑定该状态和同次 Grant/令牌 hash；独立 ready 目标不从计划中删除，但本批不向 Execution 放行部分执行。未映射前置要求缺少安全持久化引用时先拒绝，不能假装依赖已满足；后续续接修订、多文档澄清与正式部分执行仍需独立合同和门禁。
- P4m 续接沿用同一个 RoutePlan ID 和既有 PendingRouteState 修订链：`advance_goals()` 重新授权后，内部 `compose_v3` 以受信前序状态生成下一修订。继续缺参产生 `clarify` 并绑定新状态/令牌；全部补齐产生 `proceed`，仍保留原需求 ID。前序状态、当前请求与 Grant、Release/版本、Goal 身份、依赖、未映射需求及修订 lineage 必须一致；不引入第二套编排器，不把内部 `proceed` 当作执行许可。正式路由接线和部分执行另设门禁。
- P4n 续接组装不能只收几份独立参数并假定它们来自同一次推进。内部接口必须同时接收原 `advance_goals()` 的 transition，并验证其中 Grant、pending 和逐目标状态与当前解析及 RoutePlan 一致；初次澄清仍沿用原调用方式。此补强不引入持久化、跨层 DTO 或第二套执行路径，v3 仍没有线上执行许可。

## P4o 已获所有者批准、分批实施：多文档身份缺项的逐目标澄清合同

所有者已批准本节方案；**目前仅完成 P4p 的授权顺序与非执行证明，pending/RoutePlan 接线仍未实施**。P4i 在请求上界 ACL 与活跃 Release 快照之后，若某个知识 Goal 无法唯一匹配选定文档，不能签发成功的逐实例 Grant。现有 `open_goals()` 却必须取得 `full` v3 Grant，`compose_v3` 的验真器也要求所有 Goal 具备可绑定实例范围。当前 `PendingRouteStateV2` 的 `ready` 项依赖 Grant hash，且安全提问没有目标实例 ID。因此不能直接把异常接到澄清状态：把请求级 KB/文档并集复制给未绑定 Goal 会扩大权限；把追问中的文件名套给所有缺项 Goal 会串用条件。

考虑三种处理：① 保持现有安全拒绝，最简单但无法实现已批准的“字段不足时澄清”；② 给未绑定 Goal 临时授予宽 KB/文档范围，可少改接口但违反逐目标授权，禁止；③ **推荐**只签发非执行的“授权上界＋缺身份”澄清证明，待目标身份补齐后重新签发完整逐实例 Grant。第三种比直接改 Grant 宽松语义更清晰，复用现有 ACL、活跃 Release 快照、PendingStateStore 与 RoutePlan 主链，不新增编排器。

拟议边界：授权服务先取同请求上界并完成所有 Goal 的 ACL 判定；任一权限拒绝仍整体终止。文档匹配不唯一时，输出受信但**不可转为 ScopeGrantRef/Execution 权限**的决定，只含 actor/session、请求/Trace、授权上界版本/hash、Release/快照 hash、缺项 candidate/Goal ID 及已核对的身份摘要；不存文档标题、正文或令牌明文。待澄清状态须版本化区分“上界已授权、逐目标文档未绑定”与“完整实例 Grant 已签发”，不能把前者伪装成现有 `authorization_grant_hash`。`RoutePlanV3(disposition=clarify)` 可引用该受信状态，但不得带可执行 v3 Grant ref；所有 ready Goal 仍不在这一批执行。

同一轮只针对一个稳定 `requirement_id/goal_id` 发问（按 ordinal 确定顺序），追问凭原 actor/session/令牌/TTL 和目标 ID 续接。答复只在**原请求资源上界**的当前授权活跃 Release 投影中，对这个目标作完整名称精确匹配；不从模型文本、其他目标或请求级资源并集推断。每次重新核验 ACL、授权修订、Release/配置/数据版本和文档可用性；任何权限拒绝整体终止。若所需文档不在原选择范围内，结束本次续接并要求用户重新选择资源发起新请求，不借追问扩大 scope。“最新/旧版”的 `version_basis` 仍独立澄清。成功后才签发新完整实例 Grant 并形成下一 RoutePlan 修订；其余独立 Goal 的条件和身份不变，完成结果不复用。

实施按澄清证明、目标化提问、版本化 pending/RoutePlan 验真分批进行；旧 v1/v2、P4i 成功签发、权限整体拒绝及默认聊天路径须保持。测试覆盖两个同类目标分别缺身份、10 目标、零/多匹配、跨 Goal 回答、TTL/令牌/Release/ACL 变更、请求范围扩大和关闭回退。**获批合同不等于批准启用流量。**

P4p 已在同一 ACL 注册表快照上先完成全部 Goal 的局部权限判定，再读取受限活跃文档快照；任一局部权限拒绝即返回整请求 denied，不产生文档缺项提示。缺项时只给内部调用方 `GoalDocumentClarificationProofV1`：请求/actor/session、QueryEnvelope hash、Release、非 v3 请求上界 Grant ref、快照 hash、缺项 candidate/Goal ID；它不含文档标题/正文/文档 ID，不能投影为 RoutePlanV3 或 Execution Grant。快照请求、Grant 与 KB/文档 Release 身份在生成证明前复核。下一批才处理 pending/目标化提问。

P4q 复用原澄清服务和 SQLite 存储，但以显式 `pending-route-state.v3` 区分“上界授权、文档尚未逐目标绑定”与旧 v2 完整实例 Grant。内部打开入口自身调用 P4p 授权，不接受客户端提供的证明；只给真实缺项 Goal 标 `document_identity`，并固定 ordinal 最早的一个 Goal/Requirement 作为本轮提问目标。状态只含上界 ref 与证明/快照 hash，无 v3 Grant hash；期限受上界 Grant 到期与重验证时间限制。旧 v1/v2 续接均不能消费 v3。此批不处理回复、RoutePlan 或 Execution，因而不改变已有完成结果或部分执行策略。

P4r 在同一澄清服务增加 v3 的只读凭令牌续接，复用 v2 的身份/版本/范围核对；状态及其目标不被读取操作改写。它刻意不把回答中的文档名作为身份，也不刷新旧 ACL。后续真正推进须使用当前授权与活跃 Release 对**锁定的一个目标**作严格精确匹配，并解决多个缺身份 Goal 逐轮回答时的受控身份留存/复核；在此之前 v3 不形成可执行路由或 Grant。

P4s 先将答复文本的确定性匹配限制为独立非授权函数：原始需求区间仍需验真，调用者指定单个知识目标，答复只能以完整名称在受授权投影中唯一精确命中且文档实时可用。该候选不写入 v3 待澄清状态，也不是 ACL、Grant 或执行许可；后续必须在现有授权服务中复用同一 ACL 快照与活跃 Release，逐轮保存并重验受控身份摘要。旧 v3 DTO 不暗加新字段，跨轮持久化需显式版本合同。

P4t 的内部回复预检复用同一授权核心，而不另建 ACL/目录链。只有请求上界与全部局部 ACL 通过、活跃 Release 投影的 Grant/Release 身份一致时，才允许对原本缺身份的单个 Goal 运行 P4s 匹配；命中的 KB/document/source 还必须属于该 Goal 局部授权。结果是非执行预检，不是 v3 Grant。当前 v3 待澄清状态只有旧上界 ref/hash，不能据此证明新预检授权范围没有超出旧上界，也没有受控的跨轮已确认身份；因此状态续接与流量仍不接该预检，待后续显式版本合同解决。

P4u 先实现服务器内部 `AuthorizationScopeSealV1`，把旧 `full` 请求上界 Grant 的稳定身份与授权集合压成一个整体 SHA-256，连同旧非 v3 Grant ref 使用；原始资源 ID 清单不落入封印。新的有效 `full` Grant 必须与封印**完全同范围**，任一扩张或收窄都结束本次澄清并要求新请求。这是首版保守选择，避免用只有整包 hash 的 v3 状态声称支持无法证明的子集比较；它没有改变现有 `assert_scope_not_broadened()` 的重试规则。

**P4v 合同已获所有者批准，部分实施：** 封印与逐 Goal 已确认文档身份进入新的 `pending-route-state.v4` 合同，不给 v3 静默加字段。v4 将封印与原上界 Grant ref 相互绑定，保存不含标题/正文的 Goal/Requirement→KB/document/Release/revision/content/name 身份摘要。旧 v3 只能按旧只读路径恢复，不能被自动“升级”为 v4；SQLite 按版本精确反序列化，并拒绝 v3→v4 的直接 supersede。P4w 新增显式 `open_document_identity_goals_v4()`，与旧 v3 入口共享创建校验、按目标缺项和持久化路径，授权证明则由已批准的 v2 入口生成；权限拒绝不读目录也不创建状态。P4x 新增 V4 专属只读令牌续接，复用原 actor/session、身份/运行版本、请求资源和授权上界期限校验，精确拒绝 V3；它不读取当前 ACL/目录、不复核文档身份、不推进状态。每轮当前 ACL/活跃 Release 复核、封印比较、回复 CAS、RoutePlan/聊天接线仍待后续批次，当前无流量切换。

已落地的最小字段与迁移门禁：`GoalDocumentClarificationProofV2` 在 v1 安全证明之外加入同次上界 Grant 生成的 `authorization_scope_seal`，以及同次 ACL/Release 快照中已唯一匹配 Goal 的受控身份摘要；`PendingRouteStateV4` 继承 v3 的 actor/session/版本/单目标提问字段，但要求封印 ref 与上界 ref 完全一致，且 `confirmed_document_identities` 与所有已绑定知识 Goal 按 ordinal 一一对应。每项新增摘要仅含稳定 Goal/Requirement/Candidate ID、域分隔的 KB/document/Release/revision ID hash、content hash 与名称 hash；不额外复制标题、正文、自由文本或完整 Grant。旧 v3 继承的请求资源选择字段本来含客户端选定文档 ID，本批没有删除或扩大它。目标成功后如何追加该项并 CAS supersede、如何每轮用当前授权投影唯一复核全部摘要，仍待后续；任何 ACL、Release、文档可用性或内容身份变化须终止。没有充分来源的旧 v3 不迁移，v4 的 `ready` 仍不是执行许可。

P4y 将“当前授权与已确认身份复核”做成同一授权核心的显式内部非执行分支：受信的原请求上下文必须与 v4 原始 QueryEnvelope hash、Goal/Requirement/原文片段身份一致；重新签发完整上界、检查全部局部 ACL 后先以旧封印要求完全同范围，再从该新 Grant 约束的当前活跃 Release 目录逐条复核全部已确认文档的 KB/document/Release/revision/content/name hash、局部来源权限及实时可用性。权限拒绝或封印变化均先于目录读取结束。返回的内部复核回执不含原始文档 ID、标题或正文，不是执行许可。该入口尚未消费当前追问令牌，也未把可信原请求上下文与当前追问身份在一次调用内闭合；旧状态/当前授权/回复匹配的串联、CAS、完整实例 Grant 和 RoutePlan/聊天接线仍需后续单独验证。因此上段“如何逐轮复核仍待后续”应按 P4v 当时状态阅读，P4y 只完成独立复核能力，**未完成逐轮续接闭环**。

P4z 将 P4x 令牌恢复与 P4y 复核组合为 `RouteClarificationService.preflight_document_identity_v4_with_token()` 显式内部调用：仅在精确 V4/当前 actor-session/令牌/运行版本/原资源通过且追问 request ID 与原请求不同后，使用同一存储状态、同一 `now` 进入既有授权核心；不写 CAS、解析回复、签发实例 Grant 或接入聊天。该合取仅证明**所传原请求上下文**与状态 hash/逐 Goal 身份相符，不能证明调用方数据的可信来源。现有受限重放只持有可选 QueryEnvelope/理解候选及 ContextPacket ref，缺完整 ContextPacket/ResolvedGoalsV1，且访问用途为审计；不得借用审计读能力建立未获批的在线续接。可信原上下文来源/保留期限/权限与失败语义须单独审核后才能接线，当前仍非完整逐轮闭环。

**P4aa 原上下文来源方案，待所有者审核，未实施：** 比较三条路：①从会话消息重新运行理解/解析，无法重现原记忆选择与模型候选，且可能因版本漂移改变 Goal，拒绝；②扩展受限重放的字段与读取用途，会把可选、管理审计用途的 7 日快照变成在线依赖，放大访问边界，拒绝；③推荐在现有待澄清存储旁放一份仅用于该 V4 链的短期加密原路由上下文侧记录，不新增记忆机制或第二个编排器。既有请求内 ArtifactResolver 也不跨进程重启，不能作为该侧记录。

推荐方案的写入点是 V4 原授权证明已通过、待澄清状态创建的同一 SQLite 事务；侧记录以原 request/actor/session/RoutePlan/QueryEnvelope hash/旧授权封印关联初始 V4，类型化保存最小原 QueryEnvelope、ContextPacket 必要投影、`ResolvedGoalsV1` 与正式 Goal/Requirement ID 映射，不含历史消息、文档正文、Grant 或结果。AES-GCM 密文及 AAD 绑定身份、schema、期限；服务端内部先验当前令牌/状态，再读取并核验侧记录，审计失败、缺钥、过期、密文损坏或映射不符都 fail closed。侧记录最多存活至**初始** pending 到期，后续修订不得延长；旧 V4 无侧记录不迁移也不回退到调用方原文。只由 Query Routing 内的原服务使用，授权服务仍按当前 ACL/Release 重签，返回仍非执行证明。若实现需改变字段或跨层 DTO，另行审定并版本化，不把“最小投影”假冒原完整 ContextPacket。新增能力按仓库配置标准补默认关闭开关、密钥来源、Alembic、操作指南与关闭路径测试；本批仅文档提案，不启用。

2026-09-25 所有者批准 P4aa，现已实现**显式内部**加密侧记录、同事务初始 V4 创建、令牌先验/审计读取与 P4y 当前授权复核；Alembic `20260925_0051` 已编写，旧状态无侧记录安全拒绝。物理到期清理有幂等存储操作，但部署调用尚未安排。此实现未接普通聊天、没有运行选择边界，不构成新路径启用；正式接线仍须默认关闭开关、根 `.env`、示例与两份 YAML 镜像及回滚测试。多个知识目标同时选择会话附件首版按所有者决定整体安全拒绝并提示分开提问；版本“最新/旧版”缺权威依据继续澄清，不推断。V4 回复 CAS、实例 Grant、RoutePlan/聊天接线未完成，P4 门禁仍未通过。

P4ab 新增显式内部的**非执行**回复预检：令牌/当前身份通过后，从加密侧记录获取原语义上下文，在同一次当前 ACL/活跃 Release 快照中复核旧封印及全部已确认文档，再用追问原文对锁定 Goal 做完整名称精确匹配。测试确认错误令牌不读侧记录，返回的仅是旧请求上界证明而不是可用于新请求的实例 Grant；pending 不推进。跨层待审点是新追问的 request ID 与原 Goal 原文片段、旧 Grant 的 request ID 不同。禁止直接复用旧 Grant 或把原 QueryEnvelope 改写成当前请求以规避检验；应以版本化续接身份合同明确原语义来源和当前请求身份、新旧 request lineage、重新授权和 RoutePlan 修订的绑定规则，获所有者批准后才实施 CAS/正式接线。

P4ac 所有者已批准该身份合同；上述“待审”只描述 P4ab 当时状态。新增 `goal-continuation-context.v1` 与 `route-plan.v4`，原语义快照仅是带 hash 的来源，当前追问保有自己的 QueryEnvelope/request ID。授权服务在旧语义合法性校验后，以当前请求重新签发上界与实例 Grant，旧封印和每份已确认文档在当前 ACL/活跃 Release 下再次复核；不同请求之间不复制旧 Grant。现有 RoutePlanService 复用 v3 目标/文档证据组装并产出显式旧上下文 lineage 的 v4 计划，旧执行器不能自动消费。最后一轮必须先验新计划再 CAS 关闭 pending；未命中或还有其他文档缺项只形成下一 V4 修订。此实现仍是显式内部方法，尚未完成普通聊天/Execution 接线或获得流量切换许可；含非文档缺项时继续安全拒绝，不把它抹去。
- 无注册 Goal/未装能力仍保留在不可执行 `UnmappedRequirement` 清单，含原文片段的安全引用、顺序和原因码，不进入 ScopeGrant 或正式 `GoalSpec`。理解不确定、缺参数、无能力、无权限各用不同状态；普通日志只记 ID/数量/安全码，原文仅进受限重放。
- 授权先取请求上界，再按 Goal 实例求交。`authorized_goal_types` 类型集合不足以证明同类型两个实例均被授权；新版本须增加**实例级决定**，每个节点只携带其目标被授权的资源/字段/版本子集。拒绝或无能力目标及其依赖不能执行。任何模型内容都不能生成 Grant/授权来源/真实文档 ID。
- 语义依赖是 Goal→Goal；调度依赖是节点→节点。Execution 编译器将前者投影到后者，不按目标类型去重。跨节点只允许绑定经过密封的本请求结果或已授权、版本匹配的 ArtifactRef，并校验产出目标、请求/actor、Grant、Release、类型和失效时间；**不能把自由文本 `g1` 当可执行输入地址**。当前 `ExecutionNode.inputs` 是静态字符串，不构成一般化前序结果引用；P5 要补受控绑定协议，计划校验仍在工具前。
- 一个请求总预算为上界；每 Goal 可有低于总额的子预算，未获得预算的目标进入明确未执行状态，不从理解清单删除。现有 `PlanExecutor` 保留唯一 DAG/预算/取消循环。报告等基于已核验 Analysis 的交付不应伪装成 Execution 节点，需跨 Evidence/Analysis 的阶段引用而非 Execution 工具间直连。
- 对缺参数、无能力或普通执行失败的独立目标，仅执行其他已完整授权的独立目标，并在最终结果中逐项给出失败/未执行的具体安全说明；依赖项 blocked。**权限拒绝仍使整个请求终止**，不能披露被拒资源是否存在或其内部拒绝原因。对证据不足的知识问答继续现行整体拒绝，不夹带“部分回答”。
- 逐目标澄清使用现有 PendingRouteState 的 actor/session/令牌/TTL/修订链；新版本按 Goal 实例保存缺项与状态，不按 Goal type 合并。续接重新验 Grant、版本和失效时间；已完成目标的结果若要跨请求复用，须受限 ArtifactRef 与显式重新授权，否则不重用，防止静默重复调用或扩大范围。
- Evidence 按 `goal_id` 和 `requirement_id` 入站、去重/覆盖/充分性；Analysis 只消费各目标批准的证据，不跨目标借用事实；Delivery 可把同一已验证事实用于明确共享交付，但不能创造 Claim/Citation。独立目标须有完成、待澄清、不支持、失败、受阻或拒绝的安全状态。现有 CitationItem 仍唯一身份源。

## 版本、兼容与回退

拟发布 `understanding-candidate.v2`（内部）、`route-plan.v3` / `goal-spec.v2`、`authorized-scope-grant.v3`、`goal-execution-resolution.v2`、`execution-plan.v2`、`tool-result.v2` / `execution-result-batch.v2` 和逐目标 Delivery 投影版本。新版本按既有 `ContractModel(extra=forbid)` 原则显式分发，绝不向 v1/v2 严格 DTO 静默塞字段。详细字段与 JSON 例见 [拟议合同](../api/multi_goal_routing_v1.md)。

新 RoutePlan、Grant、ExecutionPlan、Batch 均哈希封存并保存原 QueryEnvelope hash、actor、授权修订、registry/source/data profile、Release、父修订和因果 trace；受限重放只读需审计。现有 `route-plan.v2` / `authorized-scope-grant.v2` 的历史 AnalysisOutput 精确授权不可因 v3 分支而丢失；v3 消费者须显式支持其受控引用或拒绝这种组合，不能降级到 v1。旧单目标存储/消费方保持旧版本；旧消费方收到新版本必须明确拒绝或只读安全投影，不得投影为“一个成功 Goal”。在途请求固定创建时版本/开关，关闭开关只影响新请求；不能用旧编译器执行新计划。P2 需覆盖新旧持久化读取和关闭回退。

建议两个独立、默认 `false` 开关：`FF_V2_MULTI_GOAL_UNDERSTANDING_V1` 仅管新理解/逐目标解析合同；`FF_V2_MULTI_GOAL_EXECUTION_V1` 还需前者，管组合编译与逐目标交付。不复用旧 GoalRouting 总开关来暗中改变已上线语义。实施时按 AGENTS.md 同步类型配置、根 `.env`、`.env.example`、本地/示例 YAML、真实运行入口和定向开/关/依赖测试；P1 不写配置、不启用。关闭恢复当前单目标/专门组合路径，ScopeGrant 等控制面无论开关如何都不能绕过。若 Delivery/SSE 变更，按铁律同批更新五处契约/解析与定向测试。

**2026-09-25 接线决定更新：** 上述双开关是 P1 提案；实际新增的唯一 QR 接线开关为默认关闭的 `FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1`，P5 执行开关尚不存在，也未切流。v2 理解复用现有 GoalRoutingService/RoutePlanService/授权核心，文档身份缺失复用 V4 PendingStore 和现有 SSE 澄清形状，五层职责不变。运行时资源授权裁决必须作用于多目标请求上界，并只可缩小 Grant；完整授权的 v3/v4 路由计划因 P5 未接仍明确拒绝派发。其他局部缺项及版本语义尚无通用续接，不能宣称 P4 整体完成。关闭开关恢复 v1 候选和旧执行适配；已有 V4 只能安全结束，不得投影旧计划。启用前需真实 DB 0051、独立密钥及所有者质量/流量门禁。保留期清理已由开关开启时的 API 后台工作器每 60 秒调用，但开关关闭、尚无真实部署记录。

**2026-09-25 P5a 状态：** 已在现有 GoalExecutionResolver 增加显式 v3 验真后的逐实例、非执行能力候选绑定；原 v1 单 target 路径不变。该结果保留所有正式 Goal 与未映射 requirement 的身份和次序，绑定各实例 Grant hash、Release 和注册表版本，并标记候选/不可用/下游阶段。它没有节点 ScopeGrant、ExecutionPlanV2、工具结果绑定或执行入口；不构成第二编排器，也不使 P5/流量门禁通过。

**2026-09-28 P5b 决定：** 局部就绪不新增 RoutePlan 版本：使用已经验真的 `RoutePlanV3(clarify)` + 完整实例 Grant + `PendingRouteStateV2` 表达缺项与依赖，当前请求内只将独立 `ready` Goal 标记为非执行能力候选；缺项和下游阻塞保留原身份与状态，不能获得 capability。`proceed` 的全部就绪语义不变，V4 文档身份授权上界仍不可用于执行。P5 下一关须先为候选节点建立逐 Goal 授权收窄、受控同请求结果引用和总预算闭包，再由同一个 PlanExecutor 调度；本决定没有开启 P5 运行入口或流量。

**2026-09-28 P5c/P5d 决定与边界：** 节点级合同按 [多目标契约](../api/multi_goal_routing_v1.md) 落为内部 hash 封印 DTO，服务端以父 v3 Grant + 逐 Goal Grant 重算节点精确子集；同请求前序成功结果生成带 actor/Grant/Release/类型/有效期的结果引用，不能用 `ExecutionNode.inputs` 自由文本地址或把 v3 Grant 强转为旧 V1/V2 作用域。复用现有 `PlanExecutor._run_scheduler`，仅增加窄的 Goal 模式；编译器读取同一组已注册 Goal 工具适配器，不维护第二份可执行清单。`FF_V2_MULTI_GOAL_EXECUTION_V1` 已按默认关闭配置并守在真实 `execute_goals` 入口，根 `.env=false`；旧 V1/V2 方法不变。当前只用 fake 工具验证 10 Goal、依赖、拒权、取消/超时和预算。正式聊天仍显式拒绝 v3/v4 执行；P4 门禁、真实工具适配、Evidence/Analysis/Delivery 逐 Goal 闭环未完成，因此本决定不批准流量或在线能力。

为避免旧捷径在新入口下吞掉其它目的，开关开启时请求级会话附件、历史分析引用和 web-search 方法整体安全拒绝；关闭开关的既有单目标路径不变。恢复这些场景需要先审核逐 Goal 资源/方法绑定，不能用关键词判断多目标后偷偷回落。

## 最小可执行能力清单（不承诺现已就绪）

1. 查已发布资料：需要普通 QUERY 权限下的目录投影，不用管理端目录或 Top-K 片段冒充完整清单。
2. 总结指定制度：需要经授权的准确版本/全文或明确覆盖限制。
3. 比较制度版本：需要两版可靠身份、“最新”有效性定义及各版本证据；版本权威字段不足时澄清，不以上传时间擅自代替生效时间。
4. 查询订单：复用现有受控记录查询，缺编号不猜。
5. 导出产品清单：需另核实批准来源/字段/导出能力，现状标未就绪。
6. 生成报告：只能消费已核验且该报告类型支持的 Analysis；现有业务报告不自动覆盖制度报告。

能力可执行须同时具备：实现、注册、开关、请求级数据/权限绑定、组合编译与结果闭环。未具备者只能保留为未执行需求。

## 门禁与所有者审核结论

### 2026-09-29 P6 文档业务日期的局部实现选择（待所有者确认设计方案）

所有者已批准发布审核按文档 revision/content hash 录入业务生效日期、审核人和审核时间，缺日期继续拒绝事实回答；独立清单还是升级核心 Release 合同的选择尚无明确回复。当前局部补丁选用默认关闭的独立 `release-business-date-review.v1`，锚定原核心 Release manifest hash，不改变核心 Release 字段、哈希或历史快照。它只服务新 Goal Evidence 日期证明；关闭开关恢复 unknown。发布审核先校验候选、后封印清单、再激活；查询在 Execution 生成候选及 Evidence 准入前各核一次当前活跃 Release/文档版本。迁移 `0053` 和回滚保护见 API 契约。此选择需要所有者复核，不能据此启用、切流或宣称 P6 完成。

### P6a 逐目标 Evidence 接线细化（2026-09-28，Proposed）

**状态**：所有者授权开始 P6；本小节的新相邻层字段合同仍待审核，不能把启动授权解释为任意跨层 DTO 变更许可。具体字段与门禁见 [API 契约第 4 节 P6a](../api/multi_goal_routing_v1.md)。本批只完成能力审计和提案，不实施运行接线。

**背景**：P5 提供逐 Goal 的 v3 授权与执行批次，但原 Evidence 入站要求旧批次及来源/策略证明；仅有 source_versions hash 不足以补齐证明。原 Delivery v1/v2 都只消费一份已核验 Analysis 输出，直接拼接旧回答会丢失目标/授权/引用归属。

**建议决定**：先在原 EvidenceAssembler 的唯一边界添加显式 Goal 版本入站，输入保留原 v3 授权、精确节点范围、原 Goal batch v1/v2、类型化来源 pins 及原需求映射。对每 Goal 复用现有准入、去重/冲突、coverage、sufficiency、Citation 规则，输出有封印 lineage 的逐目标证据引用和状态。控制面/身份/证据验证失败整体终止；普通失败不吞掉其它目标；证据不足保持整体拒绝事实交付。仍由 CurrentOrchestrationRuntime 调用相邻层，不新增编排器或让 Execution 工具调 AnswerService。

**取舍**：新增的只是必要版本化交接，不复制检索、治理、分析和交付算法；共享父身份/授权，避免 10 个 Goal 复制 10 份上下文及总预算。代价是需要先补齐真正的来源证明，并给下游逐目标 Analysis/Delivery 明确版本，不能本批就解除最终交付保护。

**未采用**：① 强转旧 Grant/批次——省代码但丢逐目标权限与续接 lineage；② 对每个 Goal 调完整 AnswerService——重复路由/记忆/检索与预算，形成旁路；③ 新建全栈多目标引擎——重复编排与治理。推荐方案保留旧消费者和两开关回退，本批不加模型、数据库、策略或公开 SSE。

**实现顺序**：P6a 证据交接合同审核→局部实现；P6b 逐目标 Analysis/Delivery 具体合同与聊天闭环；P6c～P6g 按计划逐项适配普通查询目录、全文、比较、订单/导出与报告。能力未就绪时保留明确状态，不用名称相近的工具冒充实现；不把八到十个目标解释为承诺八到十种全新工具。

**2026-09-29 P6b 聊天接线记录：** 在原聊天编排器内把 V1 文档执行结果依次交给原 Evidence 准入/治理、逐目标 Analysis、Goal Delivery，并仅用旧 SSE 事件呈现已核验投影；不增加第二回答器。真实来源缺业务时效仍在 Evidence 拒绝，正向交付只用已知日期的合成 fixture 验证；V2 多文档和续接、普通失败的部分交付入口尚未闭合。原两个多目标开关保持默认关闭，未切流。

**2026-09-29 完整多文档接线后续决定：** 在已获准先跑通完整名称请求的范围内，原路由仅对显式选择多份文档、同一知识 Goal 多对象的初始请求选择现有 V2 逐对象授权；缺身份仍不可执行，不复用 V4 单文档续接。V2 知识工具配对过滤、membership 和 Evidence 逐候选证明已闭合，故移除旧执行入口的临时总阻断，交同一个编译器/执行器及原聊天五层链处理。未选文档的多主题不冒充文档，真实业务时效 unknown 不放行事实回答。此更新取代上段“V2 多文档尚未接线”的历史状态，不批准开关启用或流量切换。

**逐对象缺项续接决策（P6a 后续，内部第一步已实施）**。只接受新的内部 V5 PendingState 与回复来源证明，不改变 V4“一 Goal 一文档”的身份不变量。方案 A 在原 PendingStore/加密侧记录内封存逐 `(Goal, subject)` 摘要、原请求资源上界及原文/回复双来源，每轮只问一个对象、重新授权全部对象并以 CAS 推进；最多 16 轮仍受原 TTL 和授权期限约束。方案 B 要求用户补齐后完整重提新请求，改动最少但不满足已提出的跨轮澄清体验。拒绝方案 C：扩展 V4 或把多份文档合并为一个 Goal 级摘要，会丢对象到来源的对应关系。所有者以“继续”批准方案 A；首批仅落地 V5 逐对象状态、既有加密上下文同事务存储与精确版本隔离。尚无初始授权证明/状态打开、当前回复来源、CAS 或最终 RoutePlan；`PER_GOAL_DOCUMENT_SUBJECTS_UNRESOLVED` 继续不可执行，此批准不等于切流。详见[多目标契约](../api/multi_goal_routing_v1.md)。

**2026-09-29 内部第二步：** 在同一个 `AuthorizedScopeService` 上复用现有 ACL/活跃 Release 快照顺序，新增非执行的逐对象缺项证明；将原精确匹配谓词供“完整 V2 请求”和“缺项 V5 证明”共用。局部来源无权时整体拒绝，不把已匹配文档混成请求级并集。原 `RouteClarificationService` 可显式打开 V5，状态和原上下文在既有加密存储中同事务创建；正式 RoutePlan/聊天尚未调用这个入口，旧 V4 和默认流量不变。下一步必须先完成当前追问令牌、原对象/回复来源和每轮重新授权的同次复核，才允许 CAS 或最终实例 Grant。

**2026-09-29 内部第三步：** 复用原精确版本令牌校验和受审计密文读取，再在当前 ACL／活跃 Release 下逐一重核 V5 已确认对象，不将同一 Goal 的多个文档压成 V4 候选字典。返回值仍是不可执行的旧来源重新核验证明；当前回复、当前 request_id 的实例 Grant、CAS、最终 RoutePlan 和聊天均未接入，不能据此解除 `PER_GOAL_DOCUMENT_SUBJECTS_UNRESOLVED`。所有者另确认业务时效只认当前 revision／活跃 Release 显式绑定的生效日期，缺日期仍拒绝事实回答；不加静态资料例外。

**2026-09-29 内部第四步：** 先在原请求下逐项复核旧来源，再以当前 request_id 重走 ACL／活跃 Release 与原上界封印，最后只匹配锁定 subject 的当前回复；同 Goal 不得重复占用文档。非执行预检封存当前 request_id／QueryEnvelope hash、原状态 hash、回复 hash 与当前上界 ref；它不是实例 Grant，无 CAS／最终 RoutePlan／正式聊天消费者。V5 整链未完成前保持缺项拒绝和两个开关关闭。

**2026-09-29 内部第五步：** 对非最后一个对象，原 PendingStore 用状态 hash 做 CAS 并轮换令牌；新 V5 只新增回复来源 request/envelope/query hash 和逐对象文档身份摘要，原文仍由既有加密存储审计读取。缺失、歧义、重复文档或最后一项未获最终 RoutePlan 均不推进。旧 V4 与默认聊天无变化；最终逐实例 Grant、RoutePlan 和聊天消费者仍待接线。

**2026-09-29 内部第六步：** 最后一项在原来源和当前请求双重重核后，复用原 V2 逐对象签发逻辑生成当前 `AuthorizedScopeGrantV3`；受授权活跃 Release 快照临时提供逐对象显示名，和 Grant/文档身份一一核对，避免从状态中的哈希猜名称。旧 V4/V2 相邻授权定向集 41 项通过；该内部回执还没有 RoutePlan，不能交执行。

**2026-09-29 所有者已批准 V5 最终 Routing→Execution 身份合同，并完成默认关闭接线。** 新增 `route-plan.v5` 有序 `document_subject_source_hash` 与 `multi-goal-route-handoff.v2`，复用 V4 原语义/当前请求封印、V2 逐对象授权和原执行器。V5 验真核对原加密上下文、历轮回复来源哈希、当前 QueryEnvelope/实例 Grant、活跃 Release 授权名称与逐对象映射；RoutePlan 仅将显示名替换为已核验文档名，原片段不改。最终澄清先构建并验真 handoff，再 CAS 终止 PendingState。旧 V3/V4 验真和公开 SSE 不变；没有用 Grant 的文档并集替代逐对象证明，也没有重跑理解模型。两个开关继续关闭，不切流；真实文档业务时效仍缺权威来源，Evidence 保持拒绝事实回答。

**待所有者审核的部分交付合同（未实施）：** 一个独立 Goal 普通失败而另一个已核验时，现有 `goal-document-evidence-view.v1` 的整批充分门禁和 `goal-analysis-request.v1` 的整批 `ready` 门禁不能安全表达“只分析成功目标”。不得改写 V1 含义、伪造 ready、裁剪 RoutePlan/ScopeGrant，或把普通失败当作必需知识证据不足。首版仅处理**已映射、互不依赖的知识 Goal 普通执行失败**；未映射需求、待澄清及 V2 续接仍不输出部分事实。拟新增 `goal-document-evidence-view.v2`，沿用 V1 请求/Grant/Release/Route/治理 hash 与内容项，增加 `eligible_goal_ids`；只允许成功执行、独立完成准入／冲突／Coverage 的目标入视图，失败/阻断目标无内容或引用，任一成功／空结果目标证据不足仍整体拒绝。拟新增 `goal-analysis-request.v2`，保留整批状态与原目标顺序，分列 `ready_entries` 和无事实的 `terminal_goals`，只为 ready 项分配原请求预算；既有 Analysis Batch V1 仍按原 ordinal 包含失败项，Delivery Request V1 新建受检验的 V2 输入 builder，旧 DTO/接口不改。状态批次 V1 可表达 `ready+failed→not_ready`，但须由 Evidence 对 V2 View 重算闭包；任一权限、来源、Release、hash 或 Citation 不符整体终止。所有者审核前只交付无事实的逐项目标安全说明。

**2026-09-29 审核后第一步：** 所有者以“继续”批准上述受限 V2 合同。本批只在原 EvidenceAssembler 增加 `goal-document-evidence-view.v2` 及其状态重算：必须是完整映射、互不依赖的 V1 知识 Goal；同批至少一个普通失败、一个成功，且所有成功 Goal 通过原准入／去重／冲突／Coverage。完整 RoutePlan、Grant、Release 和原治理 hash 保留，失败目标不进入视图或 Citation。旧 V1 整批充分门禁不变，Analysis V2、事实性部分聊天交付尚未接入；真实来源时效 unknown 仍拒绝事实。本步不改开关或流量。

**2026-09-29 第二步：** 新增内部 `goal-analysis-request.v2`，保留整批状态、原 Goal 顺序、Route/Grant/Release 与 V2 Evidence hash，明确分离 `ready_entries` 和无事实的 `terminal_goals`。只有前者进入原知识候选／Claim 核验并分摊请求级 Analysis 预算；普通失败项留在原 `goal-analysis-batch.v1`，不持有预算、Claim、Evidence/Citation。Delivery 只增加对 V2 输入的受检验 builder，继续使用原 `goal-delivery-request.v1` 和投影器，拒绝失败项携带事实，所得 partial 引用仍来自 Evidence-owned Citation。旧 V1 路径及公开 SSE 不变；正式聊天尚未消费此 V2 输入，真实来源时效 unknown 仍不能产出事实。

**2026-09-29 第三步：** 原 `run_chat_stream` 多目标分支现消费此受限 V2 交接，但只在完整映射、互不依赖的 V1 知识 Goals 中出现普通失败、其余目标在原 Evidence 治理下已覆盖时进入。Evidence 先建局部视图并重算状态，Analysis 只处理 ready 项，原 Delivery 投影再映射现有聊天事件；聊天不直接读取未准入正文或自造引用。知识不足、时效 unknown、无证明、依赖及未映射情形仍按原安全拒绝/状态说明处理；权限或 lineage 异常整体终止。没有新 SSE 字段、第二编排器或默认切流，真实在线质量/时延尚未验收。

**后续所有者收敛指示与本批实施**：所有者担心改旧 Evidence 牵连其它模块，明确要求按新收敛方式推进。采用独立的 `EvidenceAssembler.ingest_goal_documents` 内部文档候选入口；旧 ingest/Bundle/Analysis/Delivery DTO 不变。只补充现有 GoalToolBinding 的类型化来源证明，重验原编译/Grant/结果后复用原文档内容映射与 snapshot lineage 谓词。新增输出限于 `goal-document-processing.v1` 待准入候选，不实现前述完整跨层包装、不建立第二套治理算法或任务图。V2 续接无原证明时明确拒绝，不投影 v1；正式聊天不接此半成品，现有 P6 交付阻断保留。后续只有新多目标路径需消费目标关联，旧模块不整体升级。实施详情与边界以 API 第 4 节“P6a 收敛实施”为准。

P6a 收敛续接补充：当前内部 Execution outcome 保留本次已审计取得的原 checkpoint 及真实绑定 scopes，供 Evidence 校验；终态密文删除和请求 release 不延后。Evidence 入站复用原 `restore_completed_goals` 的纯判定核对原结果与当前回执，并保留原 continuation_ref，不强转旧 Grant 或 V2 批次。未提供原证明或不具备专用当前来源证明仍拒绝。没有新增编排器、存储、运行开关或旧公共接口变化；完整治理/Analysis/Delivery 提案仍不能因这个子步骤通过而自动视为完成。具体输入和生命周期以 API 契约“P6a 第二批”为准。

### P6a 第三批：必要证明与算法复用边界

已落地的局部改动只涉及新候选保留原 limitation_codes，及旧 Coverage 计数/封印的纯函数提取；旧公共接口与合法输入的状态/原因/coverage_id 不变。重复/不闭合的 ID 分区拒绝，原对象/要求匹配继续由调用者完成，不能借计数 helper 绕过准入。

**Proposed，待审核**：API 第 4 节已将此前笼统的“完整来源证明”细化为唯一 `goal-document-admission-context.v1` 增量：共享 runtime/原 v3 授权身份，逐节点真实 policy/provenance/freshness、membership 核验收据及 requirement 关联。采用原值对象与共享纯判定，不投影旧 ScopeGrantRef、不升级旧 Bundle、不复制新一套治理器。数据分级/策略版本缺失拒绝，业务日期缺失明确 unknown；原续接来源不能恢复则不可准入，不制造历史证明。

取舍：新增一个严格的内部交接，避免依靠 source_versions 自证安全；代价是必须接可信生产者、处理旧 checkpoint 缺证明，不可能只改一个 coverage 布尔值就开放答案。拒绝的替代方案是改旧公共 DTO 牵动所有消费者，或默认填新鲜/已准入以求流程通过。所有者审核前不创建新 DTO，不解除正式聊天保护，不切流。现有纯计数测试不是完整 P6 准入通过证明。

**P6a 同一 Goal 多文档边界（2026-09-28，分步实施中；整体门禁未批准）**：现有 P4i “每 Goal 一个 KB/文档”与 P6a 单文档对象证明只能保守拒绝一个 Goal 的多个文档对象，不能靠修改 Coverage 或把对象误拆为独立 Goal 解决。按所有者连续“继续”指示，在同一主链内分步实现逐对象精确名称→授权文档身份集合、逐 `(KB, document, Release)` 授权与执行过滤、逐候选 lineage/对象证明、逐对象 Evidence 合并；旧公共合同与默认关闭开关不动。跨 KB 时不得用两个独立 ID 列表形成笛卡儿积。一般主题和业务日期仍无可信生产者，保持拒绝。具体字段/失败语义见 API 第 4 节“P6a 下一关”；本条不撤销 P4i 当前运行规则，也不授权上线。

本轮“继续”仅先执行可独立验证的纯解析子步：新增 V2 逐对象精确匹配结果，不接授权/执行/Evidence/聊天入口。原 P4i 单文档授权规则不变；旧入口不消费 V2 结果，不能将该局部补丁解读为整份跨层提案已通过上线审核。

第二次“继续”后增加仅初始请求 opt-in 的逐对象授权子步：共用原 ACL/Release 核心，权限拒绝先于目录读取；内部 V2 决定额外保留逐 `(KB, document)` 配对与封印 hash，V3 Grant 集合本身仍非执行许可。缺项不借旧 V4 单文档续接，执行和 Evidence 未消费新回执，两个开关继续关闭。旧公共合同与 V1 路径不变；整体门禁仍待后续验证和所有者决定。

所有者随后选择先打通完整文档名称请求，暂缓缺项的逐对象追问。审计确认 V4 状态强制每个已绑定 Goal 恰好一份文档，存储按 v4 精确读取且澄清上限 5 轮；不能在 v4 上静默塞入最多 16 个对象。因此本批仅使内部 v3 RoutePlan/编译/handoff 验真 V2 配对，正式聊天入口不选择 V2，执行在知识工具绑定前明确阻断 V2，防止单文档工具或 Evidence 入站误消费。等工具逐配对过滤、membership 与 Evidence 逐候选证明闭合后，再撤除此临时阻断并接正式入口；V4 另拟版本，不修改旧状态或授权规则。

后续第四小步只闭合请求内知识工具的 V2 成对绑定：逐 `(KB, document)` 对照活跃身份和当前来源，保留旧 V1 恰好单身份检查；未解除执行前保护。逐候选 Evidence 仍不认识 V2，不能仅凭工具范围正确就开启正式路由或宣称完整名称请求已可回答。

第五小步增加新 Goal 内部 V2 准入上下文，逐候选保留单个已授权对象、当前 membership 收据与完整来源/策略证明；旧 V1 上下文及公共 Evidence DTO 不变。现有准入策略继续给业务日期未知的候选 limitation。逐对象 Coverage、充分性、Analysis/Delivery 尚未接通，运行保护不撤；V2 合同通过并不等于回答可交付。

第六小步在原 Evidence 治理函数内按内部上下文版本分支：V1 保持原单文档结果；V2 把同 Goal 各对象分别送入现有 Coverage 计数，输出显式对象状态，任一未 covered 则原正式要求 unresolved／整体拒绝。不把多对象拆为独立 Goal，不以证据条数代替对象覆盖；真实业务时效 unknown 的 limitation 保持拒绝。Analysis/Delivery 尚无新 Goal 消费合同，故正式入口与执行保护继续保持关闭。

### P6b 逐目标 Analysis／Delivery 交接决策（2026-09-28，批准分批实施；未放行运行）

只给新 Goal 主链增加三个相邻层版本边界：Evidence-owned 受治理内容与 Citation 视图、Analysis-owned 逐目标已核验结果、Delivery-owned 顺序/状态投影。它们保留同一请求与各实例的 RoutePlan、ScopeGrant、Release、Evidence ID 和 hash；旧单 Bundle 的 Analysis/Delivery DTO 不接受新版本。现有知识语义候选/Claim 核验及 Delivery 内容选择规则应提取为共享逻辑，不复制第二套回答器或编排器。首版不改聊天 SSE/前端合同；必须由 Delivery 生成旧事件所需的确定性投影，无法无损表示则拒绝。权限与 lineage 错误整体终止，普通失败逐项记录，必需知识证据不足仍整体拒绝事实回答。具体字段、实施顺序和定向门禁见 [API 第 4 节 P6b](../api/multi_goal_routing_v1.md)。

第三步仅增加 RoutePlanV3 的逐知识 Goal 指令与 `goal-analysis-request.v1` 的输入封印；旧 `AnalysisInputV1` 和 Claim 核验器仍绑定单 Bundle，不能强制类型转换或把输入可构建误称为已验证回答。下一批先抽出可复用的 Claim→Evidence 核验边界，再考虑逐目标 Analysis 输出；默认流量仍关闭。

第四步只抽取旧 Claim 核验器已有的精确文档原文/Scope 规则，并让新 Goal 请求复用后返回现有 Claim 成功或拒绝对象；不复制候选生成器、不构造假旧 Bundle。语义 Claim、逐目标结果批次和 Delivery 继续保持未接状态。

第五步在知识语义组件内部使用一个只读规范化文档视图，让旧 Bundle 与新 Goal 输入共用候选提示、解析和批量 entailment 规则；每个 Goal 使用独立派生 input hash。它不增加 provider、编排器或模型策略，尚不构成 Analysis 输出批次或可交付答案。

第六步在 Analysis 层内部建立封印的 `goal-analysis-batch.v1`：一次请求预算先确定性拆成不重叠的逐 Goal 切片，exact 与 semantic 声明都先通过同一 Candidate Set 身份门禁，再复用原 Claim 核验规则形成现有 Verified/Rejected Claim。它不改旧 Bundle 接口，不产生 Delivery 内容；lineage／Scope 错误整体关闭，普通候选或核验失败只形成类型化逐项目标状态。

第七步只在 Delivery 层新增内部请求与投影合同：使用 Analysis batch 已封存的 Goal 顺序、依赖、主题和已核验 Claim，并将 Evidence ID 确定性映射到原 Evidence-owned Citation。依赖失败只阻断后继；知识拒绝按首版规则整体拒绝事实，独立成功内容在该响应中 withheld。该投影不改事实、引用身份、旧 DeliveryPlan 或聊天 SSE，尚未接入运行入口。

所有者以“继续”允许按本合同分批实施。第一步只增加新 Goal 内部受治理文档内容/Citation 视图并抽取原 Citation 映射为共享函数；旧公共 DTO 和聊天不变。不解除 `GOAL_MULTI_DOCUMENT_EXECUTION_NOT_READY`／`MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY`，不更改两个默认关闭开关，不批准流量切换；现有真实文档业务时效 `unknown` 仍不能生成事实答案。

2026-09-29 逐文档主题审核：所有者批准在发布审核记录中逐文档封存主题标签。普通 KB 主题的 Evidence 来源只接受当前活跃 Release 精确匹配的审核条目；执行产出的候选证明在 Evidence 准入前重读，按候选逐主题计算 Coverage 与实体引用。原精确文档 V2 证明和旧合同不迁移；无审核标签不能凭词面相似或别的目标的片段补齐。此增量仍受默认关闭的 `FF_V2_KB_DOCUMENT_TOPICS_V1` 控制，目录、摘要、比较、业务查询和交付能力仍须分别接入五层主链。

目录能力使用显式 `document_catalog` 用途与独立 `knowledge_catalog` 工具身份，使完整活跃 Release 清单不会伪装成 `document_excerpts.v1` 的 Top-K。授权仍从原知识角色权限及逐 Goal KB/文档子集签发，执行复用原调度器；`FF_V2_KB_DOCUMENT_CATALOG_GOAL_V1` 关时不发布工具。当前内部 Evidence 重核执行清单与活跃 Release/逐文档审核主题，Analysis 只投影已证明目录元数据，Delivery 在纯目录批次按 Goal 顺序交付且不发公开引用；混合目录和事实问答没有共同合同，仍安全拒绝。知识 `summary/comparison/export/report` 用途没有相应完整来源/已核验输入时逐项 unavailable，不让 Top-K 片段装作全文或产品清单。订单 V3 尚无 QueryCatalog 访问证明，只有完整 RD 号的逐目标槽位可澄清，不能直接调用旧 DB 工具。无可执行节点时按封印编译结果和未映射需求显示无事实状态；报告的前置目标未调度或失败即 blocked，不生成文件。

第二步仅在 Evidence 内部增加封印的逐需求状态批次：执行成功与证据覆盖、Analysis 可消费是三个不同结论；没有正式 Evidence requirement 的 P5 fake 不产生可交付身份。V2 原结果缺完整证明时不转换旧状态，拒权依旧整体终止，普通失败/依赖受阻不吞掉其它需求。此状态批次不含正文，未触发 Analysis/Delivery/聊天；详情与失败语义见 API 第 4 节。

### 2026-09-28 P4→P5 实施决议落地


所有者要求正式交接并完成 P5。现用内部 `MultiGoalRouteHandoffV1` 保留 v3/v4 原版本及同次授权证明，交给既有 `CurrentOrchestrationRuntime` / `PlanExecutor`，不是另建编排器；公开事件合同不变。容器只发布完成实例级范围适配的真实知识检索工具，编译能力集合取自同一执行器注册投影。KnowledgeSearchTool 的原多 KB 实现被提取为共同受控检索方法，Goal 适配器仅负责请求绑定、精确文档过滤、来源版本复核与结果类型化。原公开 retrieve(top_k=...) 和旧运行路径保留。

澄清终态与任务执行终态必须区分：完成澄清时删除原路由语义侧记录，但保留已保存的执行结果供本次新 Grant 读取；Routing 只传 ID。执行结束/取消或交接失败再删除同链执行记录，后续追问不复用旧 Grant。普通失败保留逐目标状态，权限/证据身份失败整体终止；报告为 Delivery-only，不允许原始工具结果直接进入报告工具。

P5 代码可以调度真实知识检索，但 P6 的目录/全文/比较/业务/导出适配与逐目标 Evidence→Analysis→Delivery 尚未完成。新聊天分支遇到缺项交付原澄清；完整执行暂返回明确的后续证据交付未就绪状态，不能把类型化工具结果当答案。两个开关保持关闭，未做真实数据库迁移、重启、模型调用或流量切换；本批只作定向功能/边界验证，不新增实验体系。

**同日 P5 补齐**：落实已批准的普通失败隔离，不修改跨层合同。原执行器在 Goal 模式将预算耗尽分类为失败而非权限拒绝，区分工具自身超时与总截止时间取消；前者只阻断依赖，后者停止请求。原运行时在异步边界重新检查取消和授权期限，失败删除请求内幂等回执，防止旧结果在绑定期间失效后仍被返回。旧执行模式保持原语义；不新增策略、开关、编排器或公开事件。

### 2026-09-28 跨轮完成结果续接合同（所有者已批准，实施中）

本次任务要求就绪目标先执行，追问补齐后不重复执行已完成目标。现有 `RequestScopedArtifactResolver` 是请求内存；`HistoricalAnalysisArtifactV1` 仅接受有完整业务分析、查询策略和交付闭包的输出。二者都不是通用跨请求 Goal 结果存储，禁止强转、全局字典或把正文塞入原路由上下文侧记录。

拟在现有 Execution 扩展点增加 `goal-continuation-checkpoint.v1`：Execution 保存本轮已完成节点的类型化结果及其原始 request／Goal／requirement／ScopeGrant／Release／来源版本／内容 hash，Evidence、Analysis、Delivery 的已核验制品仅按其原版本附关联引用，不把执行成功等同于答案已核验。Routing pending 只持有不透明 checkpoint 引用，不读取业务结果。持久层采用短期受审计加密记录，与同一澄清链的有效期绑定；总保留上限沿用当前路由续接 2 MiB，超限显式失败，不静默重跑或丢目标。新增表必须有 Alembic revision；不开新的策略开关，由现有 `FF_V2_MULTI_GOAL_EXECUTION_V1` 控制。

追问由原五层运行时加载并复核 checkpoint：当前 actor／session、原 Goal 与节点身份、当前重新签发的逐 Goal ScopeGrant、Release／来源版本及行列策略必须匹配或收窄；旧 request lineage 保留，不篡改旧结果 request_id，也不复用旧 Grant。只有复核通过的完成结果可跳过原节点，并以类型化续接引用送入同一执行器；下游仍走 Evidence 充分性、Analysis 核验与 Citation／Coverage。任何权限拒绝整体终止；失效／篡改／过期不得复用，也不自动重新执行已完成目标，逐项说明失败及依赖阻断。终态、取消、过期或新问题替换时清理短期密文。

此为任务级续接记录，不是 Query 检索缓存、第二套会话记忆或第二个编排器。不采用“只存 completed 标记而丢弃结果”的方案，因为后继任务及最终交付仍需要受控原结果。所有者已明确回复“批准该短期执行续接契约”；该批准允许按上述边界实施，不代表已完成正式聊天接线或批准流量切换。普通混合澄清修复不依赖这项批准。

- **2026-09-28 最新实施口径**：所有者要求功能先跑通，可进入本地对话逐步排错；不新增 A/B、对比实验或实验报告，不将 Gold／对比分布作为本轮功能接线前置。权限、Release、Evidence、Coverage、Citation 仍不可绕过，不扩展生产流量。通用缺项复用现有 V2 pending、加密侧表和受审计读回，内部 `goal-slot-routing-context.v1` 保存原语义／当前解析／原逐目标授权上界；RoutePlan 验证在写入之前完成。当前仅补齐普通缺项续接与确定性约束投影，未把内部执行骨架宣称为聊天闭环。
- P2 冻结前以三种已确认结构为锚点，新增同类型异条件、分别/共享输出、否定/取消、8/10 目标、32/33 上限、未知能力、模型失败、授权变更等待审核样例。确定性测试证明结构与安全，不代表真实模型能识别；真实样例小规模逐例对 Gold。
- 任何静默需求遗漏、串参数或越权为零容忍。模型效果阈值/延迟门槛须在 P7 前由所有者冻结，不事后调低。全量回归和自动切流均不在本批范围。
- **2026-09-24 所有者确认**：① 独立目标缺参数、无能力或执行失败时，其余获授权目标可以先执行，最终逐项给出具体安全说明；权限拒绝整体终止。② 同一目的多对象只在各自有独立完成条件时拆成多个 Goal。③ “最新制度”的版本依据字段不足时澄清。此审核放行 P2 定向案例/失败测试，不等于批准真实流量切换、模型质量门槛或任意未知能力执行。


### 2026-09-30 非执行拒绝与逐需求终态补齐

已有 `RoutePlanV3` 的 reject 可携带零 Goals 和全部 `unmapped_requirements`。原语义解析/确定性 resolver 先核验原片段、hash、覆盖与依赖，RoutePlanService 保留原引用、原 request/trace/envelope/packet，只生成无 Grant 的 denied reject。内部 `RoutePlanningResult.plan` 仅允许这一原生非执行 V3 例外并精确保留序列化字段；所有可执行/澄清 V3–V5 仍只走原 `multi_goal_handoff`，不能占旧 plan/grant。Chat 在旧执行适配器之前再次核对原来源/hash/覆盖/依赖并交付每个 ordinal 的安全状态；源不符不展示该投影，不调用工具或产生 Citation。

阶段拒绝、未映射目的、报告未就绪及共享预算耗尽均保留逐项状态；原始问题、答案预览和 provider 私有异常载荷不进入新增路径的普通 query 日志。报告只接受 canonical HTML 存储与成功审计后的 ready Result；无制品能力与真实依赖失败分别说明。原前端安全 inline token 仅新增严格本机 API 制品 preview / HTML export 链接，Vue 原生转义渲染，公开 SSE/DTO/Citation 身份不变。仍由现有默认关闭开关控制，不改变 Release 语义或授权。


2026-09-30 收尾补充：取消与语义未明确的未映射需求保留其原安全原因码，共享 Delivery 原因函数用于混合正文、阶段终态与无可执行状态；没有改变可执行性或生成新 Citation。原报告三个 HTTP 路由已通过原登录 Cookie、Session capability guard 和同库真实 Identity/Role/资源授权/current checker/store/outbox 的 11 项隔离验证；禁止非本人/管理员读取、旧会话/角色/资源撤销后读取，缺审计不返回 HTML。测试订单数据仍合成，ASGI TestClient 不等同部署/真实 Oracle/模型/浏览器验收；开关与公开 SSE 保持不变。


2026-09-30 浏览器核验补充：隔离 headless Edge 经原 MessageBubble / SafeMarkdown、原临时 API 登录 Cookie，实际点击 HTML 预览 / 下载；六组检查通过，下载哈希与原存储一致，未注册 PDF 503、登出 401、他人读取 404、外部请求 0。原临时 SQLite 权限与存储链是真实组件，订单来源仍合成，模型 / Oracle 调用 0；未验证真实发送问题、发布资料或部署环境，不替代 P6 剩余门禁。具体命令、证据和边界见 [完成审计](../reports/2026-09-30-p6-completion-audit.md) 最新节；九开关仍关闭。

### 2026-09-30 所有者九旗本地启用授权（当前状态）

所有者明确要求完成 P6 首版收尾并打开九个开关。本地 .env/local YAML 的多目标路由/执行、日期/主题审核、完整目录、TXT/Markdown全文、治理订单、报告章节与HTML制品现均true；代码/.env.example/example YAML继续默认false。API已重启并通过原healthz/readyz，真实库已为0054；独立续接AES密钥仅在本地.env，原dotenv loader读取且部署环境优先。

四项QueryCatalog仍无业务批准/真实SQL验收，本地用原governed_query.catalog空清单隔离，不从example回填，也不执行真实SQL。开旗不改变核心Release语义、原认证/RBAC/来源/字段政策、Evidence准入或SSE；缺日期、来源/版本拒绝与必需知识证据不足仍整体拒绝事实，普通执行失败依原合同部分交付。

已批准首版范围接线完成不等于P6真实验收完成：真实发布审核日期/主题、原会话下模型scope与真实调用、批准目录SQL及混合对话证据仍待补齐。历史比较、真实产品导出和无完整性证明格式仍不可用。回滚九旗false并重启，保留密钥/迁移和未批准候选隔离；不切生产流量、不做A/B/全量回归、不提交推送tag。详见[最新完成审计](../reports/2026-09-30-p6-completion-audit.md)。

### 2026-09-30 P6 三项缺口补齐决议（Proposed，待所有者审核）

所有者要求修复历史版本比较、真实产品导出与PDF/DOCX全文。具体新版本字段、权限/业务规则、解析支持面、完整性回执、主链接入、预算/失败/回退/验证见[三项能力合同草案](../api/p6_remaining_capabilities_v1.md)。沿用原五层/Executor与当前九旗，不改核心Release/旧全文V1/公开SSE。历史精确两版独立权限、未知日期的纯文字对照政策及产品业务来源尚需所有者明确审核；批准前不注册新运行能力，不将纯解析/diff候选算作已可执行。

### 2026-09-30 附件拒绝原因保真与恢复提案

截图暴露 P6 请求级附件的明确拒绝被聊天误投影为权限拒绝。原 `MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE` 现在归到已有 `route.capability.not_available`，Chat 按该正式 rejection key 显示能力未就绪、`routing` 阶段和 `unavailable` 授权观察结果。原 denied RouteScope 非执行合同及附件守卫保留，真实权限拒绝仍为 `authorization`；原 SSE 字段不变。

原单附件链仍在，但其旧 Routing 总将整个请求构造为一个目的，不能仅凭一个附件删守卫。已提交[附件单目的兼容恢复具体提案](../api/p6_attachment_single_goal_recovery_v1.md)：一次 V2 理解确认完整单目的后重新走原生附件授权和同一五层链，混合目的继续拒绝。此入口调整状态 Proposed，须所有者审核；未恢复运行能力。

### 2026-09-30 单目的附件恢复决议（已批准并实现）

所有者已明确回复“批准单目的附件恢复（推荐）”，上述 Proposed 状态被本节替代。仅唯一一次 V2 理解证明完整原生附件目的后，使用原授权签发、原生 RoutePlan V1 与同一 Executor→Evidence→Analysis→Delivery；模型只接原问题、空历史和服务器附件选择标记。混合目的及无法投影的子集/报告/导出要求继续拒绝，不重做理解、不使用模型改写执行、不借 V3 类型转换或第二条编排链。

原候选 lineage 只记录一次，避免 V2 与原生投影重复登记阶段导致正式 Chat 中止；当前 ownership/session/manifest/hash/撤权和原能力开关门禁保留。模型不可用、候选非法与能力缺口均用原 typed rejection 区分路由故障和真拒权；公开 SSE 结构不变。QR 专属24项、相邻入口15项、提示词/适配8项、正式 Chat4项通过；原权限与展示分类另经定向验证。合成附件及模型替身不能替代真实图片/OCR/模型验收。新批准只覆盖[受限附件合同](../api/p6_attachment_single_goal_recovery_v1.md)，三项其它能力合同仍待审核。
