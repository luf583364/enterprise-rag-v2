# 企业 Agent 目标对照与模块衔接审查

日期：2026-09-11。性质：当前工作区代码审查、局部模拟复现和实施建议；不是新的架构批准，也不是全系统验收。

**历史审查快照：**下文保留首次只读审查时的发现与建议。Owner 随后已明确授权实施，基础问答、超级管理员、数据库授权及订单＋规则组合已修复并在本地启用；当前状态、真实请求和完整回归以[后续实施验证记录](2026-09-11-qa-authorization-hardening-verification.md)为准。不要将下文“尚未实施/未授权”的历史描述作为当前运行结论。

## 1. Owner 本轮确认的目标

- 企业内部 Agent：知识问答、数据库查询、数据分析、附件分析及未来 Skills 共用 `Query Routing → Execution → Evidence → Analysis → Delivery`。
- admin 通过明确的超级管理员角色，默认具备全部知识库和数据库业务数据查询权；仍执行审计、数据校验和执行约束。这是本轮确认的目标语义，尚未落实为真实授权或代码。
- 普通用户按人员、部门、资源及操作授权。后续由 admin 管理企业 Skills，长期记忆随后建设。
- 本轮不修改业务代码、真实权限、运行开关或数据库。已有临时 admin 采购款授权不等于已实现超级管理员。

五层应作为责任边界，而不是每个问题固定经过五次模型调用。安装 Skill 也不应生成一条独立 Agent 执行链。

## 2. 结论

当前处于新主链与旧兼容能力并存的迁移状态。控制合同已经较完整，但不同能力的授权入口、证据类型和最终交付接线尚未完全统一。昨天 T03 的失败有直接证据：入口丢失显式来源、实时权限守卫误判 Goal、文件结果与计划要求的证据类型不一致，以及账号本身无采购款 QUERY 授权。详见[昨日验收报告](2026-09-10-record-query-runtime-repair.md)。

不建议继续先堆 Skill 数量。优先完成基础问答、按能力独立授权、数据库主链接入和审计可靠性，再开放安装入口。这里的“优先”是建议排序，不是另起平台或重写现有五层。

## 3. 当前发现

### F1 / P1：通用授权装饰器把所有能力绑定到知识库查询权限

**状态：代码确认 + 局部模拟复现；未测试生产账号越权。**

- `apps/api/app/application/goal_routing_service.py:542` 对已解析的通用 Goal/ScopeGrant 调用资源授权装饰器，没有限定为知识问答。
- `apps/api/app/application/resource_authorization_runtime_service.py:101` 在 enforce 模式检查 `knowledge.query.execute`；缺少时 `_deny_knowledge_scope` 清空全部 Goal、工具、来源、实体、附件及行列策略，而不仅清理知识检索部分。
- 复现输入是已获 `business_lookup` 和 `sales-db` 范围的模拟 grant，资源授权版本保持一致。正式能力只有 `business.analytics.execute` 时，装饰结果由 `full` 变为 `denied`，原因是 `KNOWLEDGE_QUERY_CAPABILITY_DENIED`；只增加知识库查询能力，结果恢复 `full`。

**影响：**未来“允许业务操作，但不允许知识库问答”的角色会被知识库权限误伤。该实验验证的是装饰器对既有业务 grant 的处理，不证明业务分析能力本身就足以授权任意订单查询。

**最小修复方向：**按实际 Goal/工具组合核验所需功能权限，再与对应资源范围求交；复用既有授权真值和 ScopeGrant。知识库守卫只处理实际知识来源。组合请求必须预先定义部分可执行还是整单拒绝，不能用给所有人补知识库权限解决。

### F2 / P1：知识 Skill 的 Analysis 尚未补齐语义回答能力

**状态：当前实现边界确认，不是本轮新发现的模型连接故障。**

- `apps/api/app/application/fixed_e0_primary_runtime.py:114` 固定使用 `StructuralAnalysisStrategy`。
- `apps/api/app/application/structural_analysis_strategy.py:341` 的文档候选直接使用证据 `content.text`，验证方式是 `exact_excerpt`（约 379–395 行）。该策略明确不解释自然语言语义。
- `app/tests/test_structural_analysis_strategy_v1.py` 验证原文摘录、结构化比较、缺失、歧义和冲突；通过这些测试不能证明“按问题总结制度并直接回答”已实现。

**影响：**即便检索命中，也不能因此期待系统完成条件归纳、跨段组合解释和针对提问的精简回答。这解释了当前产品能力与用户期待之间的一部分差距；它并不能单独解释截图中的每一次运行失败。

**最小修复方向：**在现有 Analysis 策略入口增加受证据约束的问答候选生成和对应核验；保留原文摘录为明确的降级形态。不能去掉 Evidence/Claim 核验，也不能把附件专用策略伪装成知识问答后直接接入。

### F3 / P1：数据库查询仍存在直接交付的兼容路径

**状态：代码确认；当前工作区存在该可分派分支，未逐个连接生产数据库验收。**

- `apps/api/app/application/chat_service.py:1897` 的 `record_lookup` 调用 `_run_db_answer`。
- 同文件约 3506–3579 行：`DbService.query` 之后直接产生 Table、AnswerDelta、Citations；没有像文档分支那样调用正式 Analysis/Delivery consumer；调用时 `capability_result_observer=None`。
- 同文件约 1993 行明确将这类路径标记为 `legacy.execution.adapted`。
- `apps/api/app/application/db_service.py:47` 接口传递角色和 request ID，没有接收完整当前 actor/ScopeGrant/授权版本；该服务仍依赖既有 Query Catalog 及 SQL/结果策略。

**影响：**“已有五层架构”不能等价为“所有数据库答案已经过统一 Evidence→Analysis→Delivery”。用户级、部门级数据库权限也不能只靠扩充知识库授权表来实现。

**最小修复方向：**复用现有 SQL 执行器与参数化 Catalog，在声明的 Execution 工具入口消费受控调用范围，将结果转为正式 business-record 证据后进入既有 Analysis/Delivery。兼容路径应有明确验收和退出清单。

**边界：**现有 Catalog 的角色拒绝、只读/SQL 约束、字段脱敏和返回行数限制并未消失。本轮没有证明数据库可被任意账号访问，不将接口信息缺失直接等同于已发生数据泄露。

### F4 / P1：DB 审计失败可以静默返回业务数据

**状态：代码确认 + 两种故障模拟复现。**

- `apps/api/app/application/db_service.py:218` 的 `_record_audit` 捕获 outbox enqueue/drain 或直接 sink 写入的异常后返回 None。
- 使用现有测试 Catalog 和 `InMemorySqlExecutor`，提供一行合成订单数据。分别让 outbox enqueue 抛出 OSError、让直接 sink 抛出 OSError。
- 两次结果一致：审计尝试 1 次，业务返回 1 行，`warnings=[]`，调用方没有收到审计失败。

**影响：**不能保证敏感数据库读取有持久审计证据；这一行为与 mandatory audit 目标存在差距。这里没有声称线上已发生审计丢失。

**最小修复方向：**区分“已经可靠入队、最终汇聚暂不可用”与“根本未持久写入”。前者可走既有 outbox 重试并告警；后者应按强制审计规则阻止结果交付并返回明确失败。复用 outbox，不另建一套日志系统。

### F5 / P2：面向用户的失败解释缺少可操作信息

**状态：代码和已有截图确认。**

`apps/api/app/application/chat_service.py:826` 等分支把不同内部失败统一显示为“受治理知识问答暂时无法完成……不会回退到未受控路径”。内部有 reason codes/terminal stage，但用户看不到是缺权限、缺能力配置、检索故障还是证据不足。

**影响：**不同模块失败在用户眼里都像“系统崩了”，也导致前一次只修提示却被误认为已修复功能。

**最小修复方向：**交付层按稳定错误类别展示原因和下一步，附请求编号；admin 诊断页展示失败层、内部原因与依赖状态。保留权限过滤，不向无权用户暴露资源名称。组件健康检查不能替代实际能力就绪检查。

## 4. 与未来目标的差距（不能当作已实现功能）

| 目标 | 当前证据 | 建议 |
| --- | --- | --- |
| admin 默认查询全部业务资源 | 当前 V2 普通知识查询仅合并组织、部门和个人 QUERY grant；admin/owner 不是隐式查询授权来源 | 按本轮确认建立显式超级管理员语义，在同一授权解析器形成可审计来源，不在每条路由增加 `if admin` |
| 按个人、部门管理数据库和其他资源 | `domain/knowledge_base/access_grants.py:22` 的 ResourceType 只有 KNOWLEDGE_BASE，动作只有 QUERY；V2 provider 只改写 knowledge 类型来源 | 在现有资源授权真值上扩展数据库/实体等绑定与查询动作，保留已有行列策略；禁止第二份权限表独立裁决 |
| admin 安装通用 Skills | `api/skill_catalog.py:20` 只有固定内置目录 GET；provider 提供固定 `knowledge.answer-policy`，无安装/启用生命周期 | 复用 SkillManifest、精确版本 pin、Catalog、PlanCompiler 和 PlanExecutor；先支持审核过的企业内置包 |
| 长期记忆 | `docs/decisions/2026-09-08-long-term-memory-boundary-v1.md` 仍是 Proposed | 先实现个人偏好，再评估有来源的工作事实；在 Query Routing 并入同一 ContextPacket |

当前不安装第三方 Skill 是[已接受的首期边界](../decisions/2026-09-01-third-party-skill-marketplace-deferred-v1.md)，不是安装按钮漏做了。开发工具中的 SKILL.md 与产品中可执行 Skill 不能混用。[既有发布治理 ADR](../decisions/2026-09-01-skill-release-and-rollout-governance-v1.md)已经规定不可变版本、停用、撤销和回滚，可直接作为后续实施起点。

## 5. 已有机制应保留

- 资源授权 enforce 模式保留授权版本、自然到期复核、当前身份和发布范围检查；本轮定向测试通过。
- `report_in_app_delivery.py:306` 投递前解析接收人当前身份；约 421 行再验证 report.read 和当前 artifact scope。读取通知/打开报告复用授权检查。相关定向测试通过，不能误报为“收件人未校验”。
- `session_message_service.py:92` 与持久存储按 actor/session 读取；短期记忆有一次快照和单一 ContextPacket 的测试。未来长期记忆不应再让检索、分析各建一份记忆。
- 昨日 T03 已有 19 行、7 列、133 单元格及 19 行引用的真实源文件对照；验收边界详见昨日报告。没有在本轮重复模型调用，也不把这个单案例扩大为通用问答已恢复。

## 6. 建议的产品与实施顺序

### 第一阶段：稳定基础能力并完成权限目标

1. 用当前事故建立跨模块验收矩阵：问题类型 × 入口（普通对话/指定资源/附件）× 身份/权限 × 来源类型 × 历史状态。
2. 优先修复 F1、F4；补齐 F2 的受控知识问答能力。保留清晰错误终态，禁止用一律补权限或静默换源恢复成功率。
3. 落实超级管理员及普通用户的权限矩阵，并完成数据库资源接入和 F3 的主链接线。
4. admin 提供“查看某人的实际权限及来源”和“预览变更影响”入口，复用现有 Effective Access Explain/Access Review。每个权限变更都验证生效、撤销、到期及正在运行任务的行为。

有效访问建议表达为：当前有效身份 ∩ 功能权限 ∩ 资源/动作权限 ∩ 行列策略 ∩ 当前版本与执行约束。超级管理员对前述功能和全部 KB/DB 查询范围有显式授权；不能覆盖只读限制、来源有效性、证据校验或必需审计。未来发送消息、写数据库、删除内容等副作用应单独定义，不能由“最高查询权限”自动推导。

### 第二阶段：开放受控的 Skill 管理

用现有合同实现“登记精确版本 → 检查依赖与接口兼容 → 隔离验证 → 启用 → 分配使用权限 → 停用/回滚”。安装和授权是不同动作，Skill 不持有超出当前使用者的权限。

Skill 定义输入、输出、所需能力和预算；Tools/Adapters 提供可调用功能；Execution 负责执行。先覆盖知识查询、表格处理和报告等只读能力，新增的每类证据定义如何验证与交付。任意文件处理、内容创作与对外写操作不必都伪装成知识库事实，但其产物/来源/验证规则必须通过相应合同声明。

### 第三阶段：长期记忆与协作扩展

个人偏好、经确认的工作事实、原始业务数据分开管理。记忆记录来源、所属人员/组织范围、有效期、版本和删除状态；来源撤权或删除后是否可再用于回答需明确。历史对话可见性与“可再次送模型或作为新回答依据”是两项不同规则，当前不作已解决承诺。

继续复用定时报表已有接收人再授权和幂等记录。后续新增邮件/企业消息渠道时另行定义真实发送权限及撤销边界，不把“曾被设为收件人”当作永久数据访问权。

## 7. 验收建议

| 场景 | 应验证的结果 |
| --- | --- |
| 超级管理员查询已有/新发布 KB 与已接入数据库 | 无需逐份临时授权；仍有审计和范围解释 |
| 普通用户仅有业务能力，无知识库能力 | 已授权业务查询不被知识库装饰器误伤 |
| 同部门两人有不同个人授权 | 查询、报告打开、导出均按个人最终范围 |
| 撤权、角色停用、自然到期、用户停用 | 新请求、运行中步骤、缓存与报告读取执行相应复核 |
| 同一记录来自 DB 或已发布 Excel | 初始来源绑定、Evidence 类型、引用和 Delivery 对应一致 |
| 制度提问、跨段归纳、缺证据、矛盾证据 | 回答切题且有可核验证据；缺失不编造 |
| Skill 停用、版本不兼容、工具超时、审计不可持久化 | 明确失败/降级，权限不扩大、不静默换源 |
| 流式、非流式、历史回看、移动端 | 同一已验证结果完整呈现，正文和结构化答案一致 |

分阶段只做受影响模块及跨边界验收；最终统一做全量回归。不能把模拟单测通过、健康检查 200、检索有命中这三者当作用户任务已成功。

## 8. 本轮验证与限制

- 本地配置文件读取确认：resource authorization 为 enforce；Skill Catalog、Fixed E0 primary/chat primary、Document RAG primary、自动记录来源绑定开关为 true。这是磁盘配置，未重新验证每个现有进程已加载的值。
- 使用项目 Python 虚拟环境执行 6 个既有测试文件：DB Catalog policy、Structural Analysis、Skill Catalog provider、资源授权 cutover 共 21 项；报表站内投递与 Query Routing memory boundary 共 10 项。**合计 31 项通过。**
- 额外用合成数据复现：outbox enqueue 失败、直接 audit sink 失败各一例；业务 grant 在有/无知识查询能力时的装饰对照。未访问真实 DB 或向模型发送数据。
- 本轮为定向架构审查，未进行全量测试、全部 UI/接口渗透测试、所有数据库连通性检查或所有用户权限枚举；未证明全系统安全或全功能可用。
- 本报告记录的修复建议尚未实施。下一步应把第一阶段收敛为适合 Owner 审阅的合同/ADR 改动和小任务，而不是立即批量开启未来能力。
