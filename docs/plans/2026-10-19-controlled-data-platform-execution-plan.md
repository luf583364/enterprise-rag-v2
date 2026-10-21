# 企业数据中台、共享查询与销售 BI 执行方案

> 执行方式：按任务逐项实施、验证，再集成。沿用负责人已要求的子智能体协作；无需重复选择执行模式。`writing-plans` 用于本方案编排，后续执行遵循本仓库 AGENTS 与已批准合同，不依赖未安装的 superpowers 工具。

**Goal：** 在现有系统后端建设独立受控数据服务，先接现有数据库，使 Agent 与 BI 使用同一查询能力；开发阶段 admin 可查询本期全部已开放数据，前端可选择查询规则并配置权限。

**Architecture：** 同后端独立模块、同一身份与资源授权体系。自然语言与结构化筛选分别进入 Query Routing，随后沿 Execution → Evidence → Analysis → Delivery；数据库访问属于 Execution 数据能力。知识库保持既有处理路径，8765 保留贸易 BI 并提供企业数据页面入口。

**Tech Stack：** 现有 FastAPI、Pydantic、SQLAlchemy/Alembic、Oracle 只读执行器、Vue 3、TypeScript、Pinia、ECharts、pytest、Vitest、Playwright；优先复用，不新增通用 ETL、BI 搭建器或第二套权限框架。

**日期/状态：** 2026-10-19。负责人已授权执行及直接修复。首批共享查询 API、三条 LF 月度规则、规则权限管理与销售 BI 已接线，本轮复核发现的问题已修复。实际 `data/app.db` 已只读确认为 `20261019_0055`（非本轮执行迁移）；根 `.env` 两个新开关为 `true`。真实 LF 2025 年三指标只读聚合通过；真实 admin 登录后的 Agent／BI 同值验收仍未完成。下文工作包保留原分解，最终测试与运行状态以[技术实施记录](../reports/2026-10-19-controlled-data-platform-implementation.md)为准。

| 工作包 | 本批状态 | 仍需完成 |
| --- | --- | --- |
| A0 数据与 admin 基线 | admin ACTIVE、正式 protected super_admin 有效，canonical resolver 允许 LF 来源和三规则；真实三条月度聚合各 12 行，未改权限 | 真实 admin 会话及独立业务对账 |
| A1 合同 | typed 无记忆 ingress、定义 hash 绑定、source_ready、规则有效权限解释与迁移合同已同步 | 阶段门禁 |
| A2 共享查询 | 原 LF 五层复用；V2 严格单目标接线、最终规则检查、定义变化拒绝、审计和异步预检修复；最终定向 172 例通过 | 真实登录请求审计、Agent／BI 与独立结果同值 |
| A3 规则管理 | 来源／规则交集，启停、定义确认、人员／部门有效期、CAS、不可变审计和有效权限解释；34 例通过 | 真实页面与受限账号验收 |
| A4 销售 BI | 保留既有风格，定义绑定、远端撤权复核和清空；前端 1077 例、构建及浏览器模拟 API 7 例通过；8765 入口已更新 | 真实登录及 Agent／BI 同值 |
| A5 其他库收口 | 当前配置覆盖清单已补齐：旧 lookup 目录为空；LF 独立受控源可用，未扩大三指标范围 | 按已确认映射逐源发布规则；JSON／ERP／MES／OA 后置 |
| A6 启用与真实验收 | 实际状态库已为 0055；API 已重启，14:24 恢复后健康／就绪与新合同加载再次通过，匿名数据入口仍 401；最终回归见实施记录 | 真实登录业务验收与负责人阶段门禁 |

最终后端 7580 项分组完整执行：7561 通过、9 个既有测试合同／fixture 问题、10 跳过；
九项经最小测试修正后逐一复验通过，相关 85 项复验全绿，无未解决失败。原始失败与复验 XML 均保留，
不表述为一次全量零失败。15:09 本机服务、页面、新合同与匿名权限检查再次通过。详见实施记录中的证据和跳过原因。

---

## 1. 多轮对话的最终决定

| 事项 | 最终要求 | 对之前方案的处理 |
| --- | --- | --- |
| 产品目标 | 企业内部 Agent，保留工业 RAG，增加业务数据查询和分析 | 不缩减成销售报告生成器 |
| 数据中台用途 | 给 Agent 提供受控 API，同时服务直观 BI | 报告查看页、静态快照不算完成 |
| 输入位置 | 自然语言在现有 Agent；BI 使用规则与参数筛选 | 不在 BI 另建聊天系统 |
| 部署位置 | 同一后端中的独立数据模块；前端独立页面 | 当前不另建独立部署系统；将来有实际需求再拆分 |
| 本期接入 | 只接现有数据库；LF2024–2025 为已确认的第一个闭环 | 现有其他库先盘点，不自动扩大到所有表；JSON、ERP、MES、OA 专用接入后续再做 |
| 数据范围 | 以现有连接、已确认字段/指标/查询能力为准 | 历史 SQLite LF_CESHI 不冒充 LF2024–2025，也不作为失败后备源 |
| 登录与 admin | 最新决定是 LF 沿登录；开发阶段 admin 查询本期全部已开放数据 | 替代之前“本期免登录动态展示”的设想；不恢复匿名企业数据 API |
| 前端管理 | 可选查询规则、配置权限、查看规则与权限实际生效结果 | 不能只有只读目录或仅隐藏按钮 |
| 非结构化数据 | 文档继续在知识库中解析、检索和引用 | 与业务数据共用身份、证据与业务对象关联，不强迫同存储 |
| 长期扩展 | JSON API、更多关系库、ERP、MES、可能的 OA | 本期只留清晰的现有协议边界，不预建未确定的连接器 |

负责人关于 admin 全数据查询是开发验证要求，不表示允许任意 SQL、写数据库、跳过字段语义或突破已绑定数据期间。
本方案将其落为可观测的正式权限，而不是 `username == "admin"` 特判。
“全部”必须有数据源与查询规则覆盖清单：未接入的表、未定义的指标属于能力缺口，不能伪装成权限问题或宣称已全量覆盖。

## 2. 查询规则需要预设什么

需要预设**数据访问与业务语义规则**，不用把每一种自然语言问法预写成 SQL。

### 2.1 三种规则必须分开

| 规则类别 | 需要确定的内容 | 前端本期行为 |
| --- | --- | --- |
| 查询规则 | 来源、查询用途、指标/字段、关联键与粒度、状态/日期口径、允许参数和维度、结果形状、预算、版本 | 从已发布规则中选择；展示口径、参数、适用来源和就绪状态；管理员可启停受支持规则 |
| 访问规则 | 谁可用功能、哪个来源、哪条规则；有效期；已有行字段限制 | 管理员配置人员/部门授权与规则可用范围；普通用户只见可执行选项 |
| 业务解释规则 | 销售额含义、订单头与明细关系、币种/单位、指标计算、跨源映射 | 展示已确认口径；新增含义需确认并发布，不能让前端或模型自行改写 |

示例：“看 2024 年一季度销售金额”和“2024 年 1–3 月销售额”可选到同一条已发布销售金额规则，只有期间参数变化。
“按客户看利润”在未发布客户维度/利润口径时应明确不支持或要求澄清，不生成临时 SQL 猜答案。

### 2.2 首批规则集合与扩展边界

先做三个已有 LF 销售月度指标：

| 对外指标 | 现有内部查询 ID | 已有维度 |
| --- | --- | --- |
| `sales_order_count` | `sales_order_count_by_month` | `sales_month` |
| `sales_amount_total` | `sales_amount_total_by_month` | `sales_month` |
| `sales_actual_payable_total` | `sales_actual_payable_by_month` | `sales_month` |

其他现有数据库、RD 单笔订单、产品范围查询及物流查询进入同一**覆盖清单**，逐项标识：
已接入可执行 / 已有实现但配置不就绪 / 缺映射或合同 / 本期不开放。
LF 销售是首个交付切片，不等于将用户的“所有现有数据库查询”永久收窄为三个指标。
全部可执行的本期规则对 admin 开放；新增一条已确认规则后，Agent 和 BI 都从同一目录看到它。

本期规则配置不是 SQL 编辑器。管理员可选择、授权和启停已发布规则；新表/字段/指标/关联的定义仍通过现有代码目录与版本发布。
允许的行字段策略仅来自与来源/查询兼容的已发布模板。当前 LF 只有固定策略时，页面明确展示固定策略，不能展示实际不生效的任意部门行过滤编辑器。

## 3. 实施前代码事实与本期处理依据

| 能力 | 已有落点 | 本期处理 |
| --- | --- | --- |
| 受控 LF 取数 | `governed_analytics_tool_v2.py`、`lf_runtime_closure.py`、`governed_analytics_execution_v2.py` | 保留 catalog、精确来源版本、只读、预算、取消和 typed 结果，提取同一服务入口 |
| Agent 销售执行 | `governed_analytics_chat_primary.py`、`container.py` | 改为共用服务；原自然语言入口和下游事实验证保留 |
| 结构化查询入口 | 当前没有；QueryEnvelope/RoutePlan 服务仍以聊天文本为入口 | 新版 typed ingress 与请求 hash 绑定；不把 BI 筛选转成文本再次交给模型解释 |
| 查询目录页面 | `QueryCatalogPage.vue`、`GET /api/admin/query-catalog` | 当前只读且主要投影 lookup；补齐 LF analytics 的安全描述，不能把空目录当“无能力” |
| 策略页面 | `PoliciesPage.vue`、`GET /api/admin/policies` | 当前只读配置投影；不可宣称已有可编辑行字段权限 |
| 来源授权 | `DatabaseAccessPanel.vue`、`database_access.py`、`DatabaseAccessAdminService` | 复用人员/部门、有效期、撤销、revision、审计；目前粒度是 DATABASE_SOURCE，不是某个 query_id |
| 角色功能权限 | `RoleManagementPage.vue`、现有 capability 与 assignment 服务 | 复用，功能权限与数据范围分开；不创建第二套用户/角色系统 |
| admin 全范围机制 | 正式超级管理员角色与资源解析器已有全来源授权机制 | 核对真实绑定；有则复用，不以账号名称放行；无则明确授予本期所需能力/范围，不为查询额外扩大整个平台权限 |
| 销售看板 | `SalesBiView.vue` 是报告 HTML 查看器 | 改成规则/期间选择与受验证指标、趋势、表格；保留失权清空与请求取消 |
| 展示合同 | `AnswerViewModelV2` 与 Delivery blocks | 复用数值、缺失状态、图表、表格、来源及引用；不在 UI 重算金额 |

参考已完成的[执行审计](../reports/2026-10-19-data-platform-execution-audit.md)、[数据接入审计](../reports/2026-10-19-data-platform-connectors-audit.md)、[消费者审计](../reports/2026-10-19-data-platform-consumers-audit.md)。
源码存在、根 `.env=true` 不代表当前进程已加载或真实库查询已通过。

## 4. 权限方案：开发 admin 全开，正式控制机制完整

### 4.1 生效条件

实际可执行范围是以下条件共同成立：

`账号和会话有效 ∩ 功能权限 ∩ 已启用来源 ∩ 来源授权 ∩ 已发布且启用的查询规则 ∩ 规则使用权限 ∩ 行字段策略 ∩ 来源/期间/预算校验`

admin 在本期来源/规则使用范围上取全集，仍接受来源、规则和业务校验。
业务聚合的固定状态范围不是 admin 行级权限，不能为了“全数据”去掉订单状态过滤而改变指标含义。
客户端选择某条规则不会增加权限；管理员能设置权限也不自动获得目标来源的业务查询权。

### 4.2 admin 初始化/验证

1. 通过现有身份接口核对账号 `admin` 对应的稳定 user_id、有效角色绑定与真实能力；不读取或记录密码。
2. 若正式超级管理员已提供全来源授权，直接使用并在页面显示“由角色授予”；不要重复写逐源 grant。
3. 若没有，使用现有权限机制补齐本期业务功能/来源范围，保留原因、操作者、有效期与 revision；是否需要平台级超级管理员权限由已有职责决定，不随本计划自动提升。
4. 新规则资源合同明确全范围角色的派生授权方式；不能只有来源全权、规则却全部默认拒绝。admin 看到全部已开放规则并逐条验证。
5. 单独记录能力/数据缺口：来源 disabled、字段映射未定、质量校验失败或查询未发布时，在 admin 页面显示真实原因。

现有全范围授权的准确依据是有效 `builtin:super_admin` 角色分配、受保护 BUILTIN 角色状态与
`authorization.resource.query_all` 能力共同成立；资源解析器保留 `SUPER_ADMIN_ROLE` 来源。
给普通角色单加同名 capability 不能冒充超级管理员。优先复用既有测试
`test_super_admin_is_explicit_without_department_and_covers_new_resources`、
`test_super_admin_revocation_fails_closed` 和 `test_capability_key_alone_cannot_impersonate_super_admin`。

实施核对已确认现有正式权限足够，本批未执行上述授权写入。

### 4.3 前端必须交付的权限操作

- 选择数据来源、查询规则、授权对象（人员/部门），配置有效期及原因，保存、查看、撤销。
- 角色页面继续管理功能能力与成员；不新建 ROLE 类型资源 grant 来复制功能权限模型。
- 展示有效权限来源：直接授权、部门授权、正式超级管理员派生，以及有效期。撤销一条 grant 后其他有效授权仍生效，应明确说明。
- 来源权限和规则权限同时检查；有来源无规则、有规则无来源都不能执行。
- 同一数据源内至少两条规则的差异授权必须可验证；只有来源授权不能满足本期“规则权限配置”验收。
- 行字段约束展示与后端一致；若只支持固定已发布模板，明确显示可选项或固定状态，不允许保存无后端执行器支持的策略。
- 保存采用既有 expected_revision/CAS、审计；冲突读取最新数据，不能覆盖他人的授权修改。

规则级授权是**新增能力**：优先扩展既有资源授权 authority（拟新增逻辑资源类型及其规范化标识），配套 Alembic、版本和解析规则；不在前端 localStorage 或独立未关联 ACL 字典里做权限。
来源 grant 不因加入规则资源而自动授予全部新规则。迁移必须给现有使用者建立明确基线，避免后台静默扩大或突然收回既有查询权。

## 5. 页面与接口设计范围

### 5.1 页面复用

1. **数据源与权限**：在现有 DatabaseAccessPanel 上增加来源 → 查询规则 → 授权对象的操作路径；复用角色管理和有效权限说明。
2. **查询规则目录**：扩展 QueryCatalogPage，展示业务名称、版本、指标/字段、允许筛选、来源、就绪状态、启停状态；业务用户只见获准的查询选项，管理端可见被禁用项与原因。
3. **销售 BI**：`/sales-bi` 展示规则选择、期间选择、执行/刷新、指标、月度趋势、数据表、来源/截止时间/限制。没有完整报告生成这一前置步骤。
4. **Agent**：仍在智能对话中输入；规则选择由 Query Routing 在该用户的获准规则集合内完成。必要时澄清，没有规则不能临时查库。
5. **8765**：保留原贸易页面，只更新企业销售 BI 链接到登录后的新看板，实施前核对外部文件当前摘要并保留回退副本。

本期不做拖拽搭建器、任意 SQL、自由 Join、跨来源自动拼接、匿名企业查询或通用连接器市场。

### 5.2 公开 API（A1 已定稿并实现）

| 接口 | 用途 | 规则 |
| --- | --- | --- |
| `GET /api/data/query-rules` | 当前用户获准的规则及就绪状态 | 不返回 SQL/连接/内部授权；以已发布语义规则为键，不能暴露任意可执行 query_id |
| `POST /api/data/sales/query` | 结构化销售查询 | `rule_id`、`rule_version=1`、期间、月粒度；服务器确定指标与来源，额外字段拒绝 |
| 现有 `/api/admin/database-sources/.../grants` | 来源授权 | 保留现有合同与语义 |
| `/api/admin/data-query-rules` 及 `/{rule_id}/grants` | 规则目录、启停、人员／部门规则授权及撤销 | 复用正式管理能力、CAS、审计；不是 SQL/template 编辑入口 |

请求绑定已发布语义规则及版本，不能由客户端指定物理 SQL。自然语言和结构化入口均解析到同一个服务器语义选择，再映射到内部 catalog。
返回复用 `AnswerViewModelV2` 的受验证展示块，加必要的安全请求/来源元数据；未知币种不填人民币，缺失值不改成零。
BI 不创建聊天历史或伪造 session revision；新版请求合同明确无记忆的结构化消费者语义。

### 5.3 规则启停与版本

既有 catalog 没有通用运行时启停/发布生命周期，本期只为**已发布规则**增加受控启停及授权状态。
代码/不可变发布资产仍保存唯一查询模板，管理状态只能收窄已发布能力，不能把草稿来源变成就绪来源。
启停、授权修订和模板版本应进入查询前的当前状态校验及请求 lineage。既有在途查询在交付前按相同撤权规则复核。
过期客户端版本返回明确冲突并刷新目录，不能悄悄换用新的业务口径执行。

## 6. 执行工作包与依赖

以下保留工作包原始步骤；本批已实现落点以顶部状态、正式合同与实施记录为准。
现有共享文件在改动前核对当前 diff，避免覆盖并行会话修改。
正常顺序 `A0 → A1 → A2/A3 → A4 → A5 → A6`；A2/A3 仅在合同稳定后分文件并行。

### A0：现有数据库与 admin 基线

**复用/读取：**

- `apps/api/app/application/database_source_catalog.py`
- `apps/api/app/infrastructure/db/factory.py`
- `apps/api/app/domain/db/access.py`
- `apps/api/app/application/lf_runtime_closure.py`
- `apps/api/app/api/database_access.py`
- `apps/api/app/application/effective_capability_service.py`
- 既有身份/角色/资源授权 API、当前运行健康信息和非敏感配置元数据。

**步骤：**

1. 记录运行进程/端口、实际配置版本、来源注册状态，不输出连接凭据。
2. 建立现有来源 × 规则覆盖表，区分配置连接、已发布绑定、可执行目录与实际查询成功。
3. 核对 admin 有效权限；记录是否已由正式全范围角色授予及空目录原因。
4. 对 LF 首批三个指标核对 schema/profile/binding/quality gate 与已批准期间；业务查询只做批准的只读聚合。
5. 将结果写入本方案关联验收记录，不用历史 SQLite 填补缺口。

**完成标准：** 每个本期来源和规则都有明确 ready/blocked 原因；admin 权限问题与查询能力问题分开。真实会话或数据库不可用时继续离线工作包，并将真实验收保留未通过。

### A1：合同、权限资源及规则目录定稿

**已实现合同：** `docs/api/controlled_data_query_v1.md`、`docs/api/data_query_rule_access_v1.md`、`packages/shared-types/src/dataPlatform.ts`。

**复用/适配：**

- `docs/decisions/2026-10-19-enterprise-data-service-boundary-v1.md`
- `apps/api/app/domain/query_routing/query_envelope.py`
- `apps/api/app/schemas/chat_ingress.py`、`query_envelope_service.py`、`runtime_snapshot_provider.py`
- `apps/api/app/domain/db/catalog.py`、`app_config.py`
- 既有资源授权 resource type、grant DTO、capability 目录与有效权限解析。

**步骤：**

1. 固定公开规则 descriptor、严格查询请求、响应、错误、规则版本/启停及权限资源定义；旧聊天 DTO 不静默变更。
2. 固定无聊天记忆的结构化请求封装及 hash/trace/授权绑定，保持五层方向。
3. 固定来源权限与规则权限的交集、正式超级管理员派生、普通用户迁移基线和撤权语义。
4. 固定稳定错误类别：未登录、拒权、未就绪、规则停用/版本冲突、参数不支持、超时；不能泄漏无权来源详情。
5. 先加合同测试：拒绝 SQL/表名/伪造授权，规则与指标不匹配，时间范围不合法；确认旧合同 fixture 仍通过。

**完成标准：** Claude Code/合同负责人负责新跨层合同与迁移结构；负责人审阅业务口径与权限差异，Codex按已定合同做接线。现有部署和源选择已确认，不重复询问。提交的应是完整差异而非抽象“是否继续”。

### A2：统一查询服务与结构化入口

**候选新增：** `apps/api/app/application/controlled_data_query_service.py`、`apps/api/app/api/data_platform.py`、`apps/api/app/schemas/data_platform.py`。

**现有改动面：**

- `application/lf_analytics_request.py`：语义指标到 query_id 保持单一映射。
- `application/goal_routing_service.py`、`route_plan_service.py`、`analysis_directive_service.py`：接纳已验证结构化语义；自然语言继续原解析。
- `application/governed_analytics_chat_primary.py`、`governed_analytics_tool_v2.py`、`container.py`：共用数据服务，保留全部闭包校验。
- `application/governed_analytics_execution_v2.py`、既有 Evidence/Analysis/Delivery：优先不改合同。
- `apps/api/app/main.py`（按实际路由装配位置）、配置镜像及 shared-types。

**步骤：**

1. 写 Agent/结构化入口调用同一服务的行为测试及旧 Agent 回归。
2. 提取唯一服务边界，不复制 SQL、不跨模块调用私有 helper、不回环 HTTP。
3. 新入口使用可信身份与规则目录构建请求，复用授权与计划验证；不重新调用模型解释筛选参数。
4. 把语义选择传递给 AnalysisDirective 和执行编译器，消除新入口后续按原始文本重新选指标的依赖。
5. 保留只读事务、timeout/row/byte budget、取消、来源版本、审计和安全错误。
6. 测试开关关闭恢复原入口行为，新结构化端点明确不可用；失败不回落旧 BusinessService。

**测试：** 新增 `test_controlled_data_query_api.py`、`test_controlled_data_query_service.py`；复测现有 LF execution/spec/closure、QueryEnvelope/RoutePlan 与 Agent 相关门禁。

### A3：前端可用的规则目录、启停与规则权限

**复用/适配：**

- `apps/api/app/api/console.py`、`apps/api/app/application/governance_service.py`、既有 query catalog 与 analytics 目录。
- `apps/api/app/api/database_access.py`、`application/database_access_admin_service.py`、`schemas/database_access.py`。
- 既有资源授权 domain/store/有效权限说明；新增规则状态/资源约束必须有 `apps/api/alembic/versions/<revision>_data_query_rules.py`。
- `apps/web/src/modules/console/pages/QueryCatalogPage.vue`、`PoliciesPage.vue`。
- `apps/web/src/modules/console/components/DatabaseAccessPanel.vue`、`apps/web/src/api/databaseAccess.ts`。
- `RoleManagementPage.vue` 只在需要展示/分配新正式 capability 时适配，不重写角色管理。

**步骤：**

1. 目录同时覆盖实际可执行的 lookup/analytics，并过滤无权业务项；管理目录与用户可执行目录用途分开。
2. 持久化已发布规则启停和权限绑定；复用规范 resource grants，记录 revision/操作者/原因。
3. 为 admin 派生本期全规则使用权，普通用户按来源＋规则交集执行；已存在授权先生成迁移预览。
4. 页面实现规则选择、参数说明、授权保存/撤销/有效期、冲突刷新、有效权限说明。
5. 测试同源两个规则的差异授权、只有来源/只有规则时拒绝、撤销后新旧页面一致、在途结果不越权交付。
6. 规则启停只控制就绪已发布能力；验证不能从 UI 激活未知 SQL、未发布指标或 disabled 来源。

**测试：** 新增规则资源 store/service/API/迁移测试；复测 `test_database_access_api.py`、`test_enterprise_resource_authorization.py`、`test_resource_authorization_v2.py`、`DatabaseAccessPanel.test.ts`、角色测试；新增 `QueryCatalogPage.test.ts` 及规则权限浏览器场景。

**完成标准：** 管理员实际能从前端改变规则使用权限，保存后后端执行结果随之改变；不能以只读展示或源权限代替规则权限。

### A4：真实数据看板与 Agent 对齐

**候选新增：** `apps/web/src/api/dataPlatform.ts` 及对应测试；共享类型使用 A1 合同。

**修改/复用：** `SalesBiView.vue`、`SalesBiView.test.ts`、`apps/web/e2e/sales-bi.spec.ts`、router 与菜单；`components/delivery/` 的指标、表格、图表、限制与引用块。

**步骤：**

1. 规则列表来自当前用户获准目录，筛选控件来自已发布参数描述。
2. 登录后加载默认可用销售规则及明确期间；缺数据/配置就绪条件时展示具体状态，不放模拟数字。
3. 查询响应展示 KPI、月趋势、数据表、来源、期间和数据截止时间；保持 Decimal 权威值。
4. 切换规则、期间、账号、权限修订时取消旧请求，清理旧结果，防止迟到响应覆盖。
5. Agent 同问题进入相同规则/参数/服务；其对话上下文仍由原 Query Routing 管理。
6. 更新 8765 链接；确认原贸易页面和历史预览仍可访问但不误标为当前数据。

**完成标准：** 用户无需生成报告即可看数；admin 看全规则，受限账号只见并能执行获准规则；直接手工请求隐藏规则也被后端拒绝。

### A5：其他现有数据库能力收口

逐项处理 A0 覆盖表中的其他现有查询，不安装 JSON/ERP/MES/OA 连接器。
可执行且已确认的规则加入共同目录/权限/服务；缺映射、驱动治理或来源版本的条目保留 blocked，并给出具体补齐任务。
尤其 MySQL 有旧 adapter 不等于可绕过现有受控 driver 限制。不得以“admin 全放开”解除该限制。

共同服务指统一的规则目录、授权门禁和注册适配器，不要求不同查询使用同一个 sales DTO。
RD 单笔订单、产品范围 lookup 保留各自已批准的输入/ToolResult/交付合同；不得强塞销售月聚合接口。
A0/A1 冻结首批接线清单与各自合同，已有 lookup 先完成目录/权限接入核对；需要新 typed 入口的条目单列后续工作包，不能在 A5 无边界追加实现，也不能标为已完成共享接线。

**完成标准：** 本期范围每一项都有交付或明确依赖，不以三个 LF 指标通过宣称所有库都已接入。未确认的字段语义由负责人补齐，不能猜测。

### A6：技术与真实验收、启用及回退

1. 完成下方验收矩阵及受影响回归；冻结评测不修改。
2. 使用 admin 实际登录进行现有 LF 聚合查询、规则选择、权限管理和看板浏览器验收。
3. 用隔离测试身份验证规则授权与拒绝；真实普通账号如需建立，使用现有身份流程，不分享 admin 会话。
4. 实测 Agent/BI 同规则同参数同版本的值、单位、期间一致；独立对账不能让两端共用的同一错误实现自证正确。
5. 在交付记录中逐项标识源码/模拟/真实查询/浏览器验证证据，保留请求 ID，不保存凭据或无关客户明细。
6. 人工决定阶段门禁与发布；未满足真实查询条件时只报告技术结果，不切到其他源制造成功。

## 7. 验收矩阵

| 场景 | 必须观察到的结果 |
| --- | --- |
| admin＋本期全部已开放规则 | 全部规则可见且可查询；来源故障/语义未发布给真实原因 |
| 普通用户：源 A＋规则 1 | 规则 1 可执行，规则 2 拒绝；不能靠客户端改参数越权 |
| 只有来源授权 / 只有规则授权 | 均不获得缺失的另一层访问权 |
| 管理功能权，无目标业务数据权 | 可按获准管理范围操作；不能借管理接口读取无权业务数据 |
| 撤销个人授权，但部门仍授予 | 展示仍有效的授权来源，不能错误承诺完全撤权 |
| 完全撤权/账号停用/规则停用 | 新查询拒绝；在途/缓存/重读按正式合同复核，旧页面清空 |
| 未登录或伪造 admin/role/grant | 401/403，数据库调用次数为零 |
| 未知 SQL/字段/规则，版本冲突 | 拒绝或要求刷新；不改用别的来源/规则 |
| 同指标、同期间、同身份 | Agent 与 BI 共享执行服务，业务结果一致 |
| 空集、缺失值、未知币种 | 空集明确显示，null不冒充0，币种不猜测 |
| 超时、取消、规则预算超限 | 有界失败与审计；不无上限重试、不自动扩范围 |
| 重启后页面/规则/权限 | 状态持久化，权限与规则版本一致；没有仅前端状态 |
| 规则启停/权限并发更新 | CAS 冲突明确，不能覆盖他人修改 |
| 关闭新能力 | 未迁移的 Agent/RAG/报告能力保留原行为；已实施的权限收紧持续生效，必要时拒绝查询；新增端点明确不可用，不恢复更宽旧授权 |

## 8. 验证命令与实施记录要求

以下为实施时执行清单，**本次计划编制未运行这些测试**。新增测试文件以 A1 最终命名为准。

PowerShell，从仓库根：

```powershell
Push-Location apps/api
.venv/Scripts/python.exe -m pytest app/tests/test_lf_acceptance_query_catalog.py app/tests/test_lf_runtime_closure.py app/tests/test_governed_analytics_execution_v2.py app/tests/test_governed_analytics_query_spec_v2.py app/tests/test_database_access_api.py app/tests/test_enterprise_resource_authorization.py app/tests/test_resource_authorization_v2.py app/tests/test_query_envelope_service.py app/tests/test_route_plan_validator.py -q
Pop-Location
```

新增后端 service/API/规则权限/迁移测试与以上定向回归一起运行；相关冻结用例从 `tests/evaluation/` 的实际入口选取并记录命令。
无新合同变动或失败时不重复扩大测试；准备合并时仍须完成 AGENTS 要求的后端、前端和受影响评测门禁。

```powershell
Push-Location apps/web
npm run test -- src/views/SalesBiView.test.ts src/modules/console/components/DatabaseAccessPanel.test.ts src/modules/console/pages/PoliciesPage.test.ts src/modules/console/pages/RoleManagementPage.test.ts
npm run build
npx playwright test e2e/sales-bi.spec.ts
Pop-Location
```

期望：定向测试无失败、生产构建成功、真实登录浏览器场景通过；浏览器 mock API 只算 UI 技术验证。
需要本机授权凭据时沿既有会话或 `.env` 配置，不让负责人把密码发到聊天。

## 9. 开关、迁移、审计与回退

已实现开关（根 `.env` 本地意图均为 `true`，尚未重启加载；安全模板为 `false`）：

- `FF_V2_CONTROLLED_DATA_API_V1`：控制结构化入口及共享服务接线，关闭保留原 Agent 工作路径。
- `FF_V2_DATA_QUERY_RULE_ACCESS_V1`：控制新增规则资源/启停/授权；只在迁移完成后启用。新增数据 API 依赖它，避免暴露无规则授权的新入口。

每项落实 typed default false、根 `.env` 紧邻中文说明、`.env.example=false`、local/example YAML、真实运行边界与启停测试。
本地目标值在实现与依赖验收后设为 true，重启才能称实际加载；不得仅依靠代码默认或 YAML。

关闭新增 API 后不提供匿名/旧角色查询后门；新规则停用/撤权期间不得切回旧入口重新放行同一已收紧能力。
实现时明确迁移后权限收紧在旧 Agent 路径的同样执行方式，必要时回退为明确不可用，而不是绕过新授权。
新增表/约束必须 Alembic；保留旧 grants、规则模板和回滚脚本，回滚不删除授权审计。
8765 属另一个项目，链接修改独立备份/CAS校验；不改变原贸易 BI 服务。

## 10. 分工与可并行边界

- **主负责人/集成代理**：维护本方案与合同、核对调用链/配置/共享文件、集成与真实验收，最终报告未完成项。
- **合同与后端代理**：A1/A2，共享 typed 入口及执行服务；新跨层合同按仓库职责由合同负责人定稿。
- **权限代理**：A3，规则资源/迁移/有效权限与 admin 覆盖；不得同时编辑主代理的 Container/配置文件，提交接线要求统一处理。
- **前端代理**：A3 UI/A4，在共享类型稳定后实现规则选择、权限管理与 BI。
- **独立复核**：检查直接 API 越权、规则与来源交集、两端同值、回退不扩大权限。

不让多个代理同时改同一份权威合同或配置；所有交付区分实现、测试、真实业务状态。只读审计任务结束后不自动继续改生产配置。

## 11. 第一轮实施应提交的结果

1. 已核验的现有来源/规则覆盖表、admin 有效权限基线。
2. 定稿的结构化查询与规则权限合同、schema/迁移、功能开关完整配置。
3. Agent 与销售 BI 共用服务的代码与同值/拒权测试。
4. 可实际操作的前端规则选择、启停、人员/部门授权、撤销和有效权限说明。
5. 登录后的真实 LF 看板及验收记录；未就绪来源逐项列出，不用旧报告填充。

理解记录：已确认负责人希望中台减少误取风险，Agent/BI 共用受控 API，admin 开发验证全面可用且前端能管理规则和权限。
尚未确认负责人已掌握 source grant、rule grant、业务口径之间的差别；交付用“同来源两条规则，只授予其中一条”的实际操作验证这一判断。
后续 JSON/ERP/MES/OA 接入只保留在路线图，不计入本期完成条件。
