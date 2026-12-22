# Data query rule access v1

2026-10-20：负责人确认在同一目录增加 `shipment_count`、`delivery_quantity_total`，
精确绑定 `logistics_lf_2024_2025` 的既有 LF 物流 Profile/Binding/DQ Gate 及冻结 SQL/slot 摘要。
不自动复制销售规则 grants；来源与规则仍求交。新开关 `FF_V2_CONTROLLED_LOGISTICS_DATA_V1`
控制接入；关闭后若存在物流规则状态、grant 或访问审计，保留注册与历史访问约束，不能借回退绕过。
物流源配置、只读状态与发布 metadata 单独判定，销售目录不依赖物流就绪。
历史 Analysis 从对应来源的 typed query_specs 提取规则，已保存报告匹配精确物流 Profile ID；
同名指标不使其他来源获得或误套 LF 权限。细节见 [物流接入 ADR](../decisions/2026-10-20-controlled-logistics-data-v1.md)。

状态：已实现服务、canonical 授权资源与迁移；真实登录/数据库及整体接线验收由本批集成记录单独确认。

规则权限属于既有资源授权控制面。首批规则 ID 为 `sales_amount_total`、`sales_order_count`、`sales_actual_payable_total`；它们绑定已发布 LF 查询目录，不能从 UI 提交 SQL、表名或修改指标定义。

## 决策与身份

查询需要有效会话、`business.analytics.execute`、`DATABASE_SOURCE/QUERY` 与 `DATA_QUERY_RULE/QUERY` 的交集，以及已发布、启用、依赖就绪的规则。正式受保护内置 `super_admin` 角色的 `authorization.resource.query_all` 由 canonical resource resolver 派生已注册来源和规则；用户名 `admin` 本身不产生权限。用户、部门、组织授权与有效期沿用同一套 grants，撤回个人授权时部门授权仍可能有效。

管理读使用 `authorization.grant.read`，写使用 `authorization.grant.manage`。管理能力不授予业务查询能力。普通目录仅包含来源及规则均获准的项目；未知或无权规则查询返回统一拒绝，不泄露无权来源详情。

LF 月度汇总从逐目标计划执行时，先核验节点与 `AuthorizedScopeGrantV3` 中该目标的授权，再用节点范围绑定 LF 编译器所需的执行凭据。执行凭据保留父授权 hash、节点身份、有效期、行和字段策略，并以该节点唯一获准的来源绑定已发布的数据档案及来源版本。已通过授权的期间查询在 Oracle 结构预检前核对已发布档案中的业务月份范围。超出覆盖期返回 `LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE`，可随执行结果和证据状态携带 `period_coverage`。该诊断仅含请求起止月和档案覆盖起止月，均为闭区间，编码为对应月第一日。执行结果与证据状态的哈希绑定该字段。历史记录与其他错误省略该字段，保留原哈希格式。

## DTO 与服务

`DataQueryRuleResponse` 包含 `rule_id/source_id/display_name/metric_id/rule_version/definition_hash/enabled/ready/revision/can_execute/reason_code/source_version/data_as_of`。`source_version` 来自精确发布 profile，`data_as_of` 为来源截止时间；metadata 不可用时使用空版本／null 并标未就绪，不猜测。`rule_version` 是发布版本，`revision` 是可变启停版本。`definition_hash` 绑定完整服务端定义、查询版本、指标／来源绑定以及**实际 LF SQL template 与执行 database slot 的 canonical hash**；模板或执行槽位变化可使旧启停定义失效，需要管理员按新定义复核，不发送 SQL、槽位或连接信息。`ready` 表示配置与本地发布资产可用，不证明真实数据库已查询成功。

启停请求 `{enabled, expected_revision, definition_hash, reason}`；未知规则、启用未就绪规则、过期 revision 或定义 hash 拒绝。未修改的已发布规则初始启用、revision=0；每次变更原子持久化、递增 revision 和全局 authorization revision，并追加不可变 audit。

目录另含必填 `source_ready: boolean`，仅表示来源配置／本地发布资产就绪；`ready` 同时要求当前持久化定义与已发布定义一致。
因此 `source_ready=true, ready=false` 可表示定义待确认，管理页允许管理员携当前目录 hash 与 CAS 明确确认后启用。
`source_ready=false` 仍禁止启用，不能靠重新确认定义绕过来源门禁。定义确认不会改变 SQL 或指标含义。

既有 `POST /api/admin/authorization/explain` 已接纳 `DATA_QUERY_RULE`。它用同一 canonical resolver
解释目标用户的来源／规则交集、analytics 功能权限、授权有效期、规则可用状态与实际生效来源；
不会把当前管理者的查询权限当成目标用户权限。响应 `data_query_rule.source_sources` 与顶层
`resource_sources` 分别表示来源与规则的授权依据。解释是管理诊断，不能作为执行凭据。

共享接口及 Agent 工具入口/出口使用同一持久化访问审计：`record_access(rule_id, actor_id, request_id, stage, outcome, authorization_revision)`。记录保存在既有不可变规则审计表，`reason=DATA_QUERY_ACCESS`，`previous={}`，`new={request_id,stage,outcome}`；不记录 SQL 或原始行，不递增授权 revision，也不修改规则状态。actor/request 等标识为空、超长或存储失败时抛出安全的 `AuditPersistenceError`，调用方必须拒绝交付数据，不能吞错或切换到无审计路径。

规则 grants 复用来源 grant DTO，`resource_type=DATA_QUERY_RULE`、`resource_id=rule_id`。upsert 必须含 `expected_revision`：新建为 -1，更新为当前 revision；状态修改使用 grant ID、status 和 expected_revision。个人授权必须有结束时间，时间戳必须含时区；已发布但停用的规则可预设授权，执行仍受启停和来源门禁约束。

## 持久化、迁移和回退

Alembic `20261019_0055` 扩展 canonical grants/audit 的 `query_rule_id` 与精确资源 CHECK、unique 约束，新增规则状态及不可变审计。仅迁移时既有 LF 来源 ACTIVE QUERY grants 精确派生三条首批规则授权，保留主体、开始和结束窗口，并记录来源 grant ID。其他来源不迁移；未来新增来源授权不自动获得规则授权。既有 grant 与 audit 不删除，不自动晋升账户。

新入口由 `FF_V2_CONTROLLED_DATA_API_V1` 和 `FF_V2_DATA_QUERY_RULE_ACCESS_V1` 控制（集成配置由主模块管理）。已存在启停/规则授权收紧后，旧 Agent 入口同样检查规则，关闭 UI/API 开关不能扩大旧路径权限。关闭能力保留状态与审计。数据库 downgrade 在存在规则状态、grant 或 audit 时拒绝，以免丢失权限历史。

同一规则约束也覆盖数据的历史消费：历史 Analysis 读取与路由由 `CurrentHistoricalAnalysisScopeRevalidator`
复核，ad-hoc 生成器在读后、保存前和返回前检查从 verified artifact typed `query_specs` 提取的规则；
已保存 V4 standard／scheduled／ad-hoc 的列表、预览与导出经过中央 `ReportArtifactScopeAuthorizer`。
保留原所有权／来源 scope 校验；声明 LF 的历史证据若规则无法确定或指标未发布时拒绝，不能用旧结果绕过当前停用或撤权。
已保存报告按 `data_profile_refs` 中精确 LF sales profile ID 决定是否追加本期规则门禁，其他来源的同名指标不会误套 LF 规则。
存在规则历史时关闭 rollout flags 仍保留这些 guard。此追加封口已落代码，最终同步回归正在执行，
其真实 HTTP／浏览器验收尚未完成。

## 验证

`test_data_query_rule_service.py` 验证同来源差异授权、来源/规则交集、正式超级管理员、撤销、CAS、定义冲突、未就绪、重启持久化和审计不可修改；`test_data_query_rule_migration.py` 验证历史 grant/trigger 保留、LF 精确基线、外键及保护性回滚。

`test_data_query_access_audit.py` 验证访问审计持久、不可修改、授权 revision 保持不变，以及输入/连接/提交失败的闭包拒绝语义。
