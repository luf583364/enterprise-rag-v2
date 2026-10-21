# 数据中台接入与共享销售查询能力核对（2026-10-19）

## 结论与本批边界

负责人已确认：企业 Agent 保留自然语言、工业 RAG 和分析入口；结构化数据经独立逻辑模块提供的受控 API 查询，BI 使用同一数据服务；非结构化文档仍由独立知识库管理。本批采用同一后端部署、LF 2024–2025 既有受管来源和现有登录授权，不扩大到匿名查询、任意 SQL 或通用 ETL。

现有代码已经具备受控 Oracle 查询、销售指标语义、版本化来源和五层交付的主要构件；还不能称为接通 JSON、关系库、ERP、MES、OA 的通用数据中台。先复用这些构件完成 Agent/BI 的同源同口径查询，再按真实业务系统增加连接器，成本与风险都低于先另建完整系统。

本记录复用 [本地能力事实清单](2026-10-19-local-agent-capability-inventory.md) 的 L01–L11、L28–L35、L47–L58，并重新核对下列关键源码。仅检查当前共享工作区源码、既有配置片段及已落地 artifact 元数据；未构造 Container、访问真实业务库、调用外部模型、运行发布脚本或修改配置。其他任务正在实施的代码不作为本记录已验收能力。没有用百分比表示完成程度。

状态含义：**已接线待验**＝有当前调用链，但本次无真实业务成功证据；**有限可复用**＝有实现但受来源、协议或启用条件约束；**未实现**＝在下述检索范围未发现完整实现，不代表外部系统或其他仓库不存在。

## 连接器与结构化数据接入

| 能力 | 状态 | 本次源码核对与实际限制 |
|---|---|---|
| Oracle 受控查询 | 已接线待验 | `infrastructure/db/factory.py::build_sql_executor` → `RoutingSqlExecutor` → `OracleSqlExecutor`。执行器验证 catalog 编译标记、SELECT、结果字段和预算，设置只读事务；真实连接、账号权限、当前 schema 仍待验。 |
| MySQL 执行适配 | 有限可复用 | 有 `mysql_executor.py`，但 `domain/db/access.py::supports_governed_database_execution` 当前仅允许 `oracle+oracledb`。开启企业资源授权时，factory 对不支持的 driver 安装 `UnavailableGovernedSqlExecutor`。不能将旧清单中的“有 MySQL executor”理解成与 Oracle 同等的受控在线能力。 |
| SQLite 历史销售快照 | 有限可复用 | 旧 `BusinessService` 可读固定本地快照，来源 hash、参数化查询、统计和预算可复用；企业资源授权开启时该兼容入口明确拒绝。它不是本批 LF 2024–2025 来源。 |
| 通用业务 JSON 接入 | 未实现 | API DTO、模型结构化输出和特定 JSON 解码不等于业务采集。未找到可发布任意 JSON 数据源、schema 映射、分页/游标、更新删除语义、质量门禁和版本切换的端到端服务。 |
| 特定外部 JSON 阅读 | 有限可复用 | `AIHotReadTool` 有固定输入、网络授权、严格 JSON 解码和特定新闻格式投影；不能直接作为 ERP/MES/OA 连接器。本记录不重新核定其运行开关。 |
| ERP/MES/OA 专用接入 | 未实现 | 未发现这些系统的专用身份适配、业务对象读取、版本/增量游标和运行注册。数据库里的数据可能来自 ERP，这不等于已有 ERP API 连接器。 |
| Webhook、CDC、工业协议 | 未实现 | 在 `api/application/infrastructure` 的 Python 源码中，针对 webhook、CDC、MQTT、OPC-UA、Modbus 和同步游标的检索未找到相应接入链。日志/证据里的 watermark 表示来源截止时间，不是同步游标实现。 |

关键证据：

- [执行器工厂](../../apps/api/app/infrastructure/db/factory.py) 实际路径为 `apps/api/app/infrastructure/db/factory.py`，`:47` 起按数据源启用/完整性/受控 driver 能力决定注册；`:103` 起 Oracle 强制 readonly。
- `apps/api/app/domain/db/access.py:6`：受控 driver 白名单只有 Oracle。
- `apps/api/app/infrastructure/db/oracle_executor.py:177`：`execute`；`:206` 设置 `SET TRANSACTION READ ONLY`；`:467` 有界读取。
- `apps/api/app/application/database_source_catalog.py:22`：来源注册同时要求 enabled、完整连接、readonly、受支持 driver；目录存在不能自动授予权限。
- `apps/api/app/application/aihot_read_tool.py:64`、`:321`：专用工具与 JSON 解码边界。

## 指标语义、质量与发布

| 能力 | 状态 | 本次源码核对与实际限制 |
|---|---|---|
| 指标/维度/状态/时间口径 | 已接线待验 | `metric_registry.py`、`dimension_registry.py` 和 `sales_model.py` 有版本化定义；`GovernedAnalyticsQuerySpecV2` 将其与来源、grant、参数、质量 gate 绑定。定义必须按来源使用，不由前端或模型重命名推断同义。 |
| LF 月度销售查询 | 已接线待验 | 固定 catalog 支持销售订单数、销售金额、实际应付金额；另两项为物流数量与票数。本批销售 BI 不因存在物流定义自动增加物流查询范围。`GovernedAnalyticsToolV2` 只执行精确批准集合。 |
| Profile、来源字段绑定、质量门禁 | 已接线待验 | 文件型 registries 与 `ExactLfRuntimeClosureProvider` 已由 Container 装配；要求 artifact hash、版本、来源关系、row/field policy 及实时 schema 指纹匹配。不能用历史 SQLite 或 OR operational 替代 LF 来源。 |
| 不可变 artifact 发布 | 有限可复用 | 三个文件型 registry 提供 `publish/load`、hash 校验、已存在内容冲突拒绝、大小/链接约束。属于构件发布，不是通用数据中台发布审批 UI 或全量生命周期管理。 |
| LF 数据观察与发布脚本 | 有限可复用 | `publish_lf_acceptance_sources.py` 固定物理源与字段，以聚合只读观察生成 profile/binding/gate 并探测固定查询。脚本写的是本地 artifacts；不得误读“无数据库 mutation mode”为完全不写文件。 |
| 通用增量同步与故障续传 | 未实现 | 未找到结构化数据集的 checkpoint、上游更新/删除捕获、幂等 upsert、回补和持续调度闭环。现有定时报告仅重复生成报告，不承担数据接入同步。 |
| 数据修复脚本 | 有限可复用 | `reconcile_lu_lf_test_tables.py` 有显式 apply 与源表写入路径，属于专用对账维护工具，不能注册为 Agent/中台查询能力，也不应当作无副作用增量连接器运行。本次仅阅读。 |

关键证据：

- `apps/api/app/domain/analytics/source_binding.py:271`：draft template 发布到绑定 profile 的 `SourceBindingV2`。
- `apps/api/app/domain/analytics/data_profile.py:193` 与 `data_quality.py:212`：版本化 profile/gate 及内容 hash。
- `apps/api/app/application/analytics_data_profile_registry.py:66`、`analytics_source_binding_registry.py:64`、`analytics_data_quality_gate_registry.py:68`：不可变发布入口。
- `apps/api/app/application/lf_runtime_closure.py:408`：精确 runtime closure；`:484` 起验证当前 grant；`container.py:1512` 起装配 LF 主链。
- `scripts/publish_lf_acceptance_sources.py:510`：固定 LF 发布；`scripts/reconcile_lu_lf_test_tables.py:626`：专用源表修复边界。

## 权限、审计与知识库边界

| 能力 | 状态 | 本次源码核对与实际限制 |
|---|---|---|
| 登录、能力、来源授权 | 已接线待验 | `main.py` 注册 identity、roles、resource authorization、database access 路由；数据库来源 grant API 使用 session capability，服务端授权决定来源集合。不能信任客户端自报 admin、source scope 或 policy。 |
| 请求级授权及变更复核 | 已接线待验 | `AuthorizedScopeService` 与 `ResourceAuthorizationRuntimeService.decorate` 保留 actor/revision/资源范围；LF closure 再校验有效期、来源、goal/capability 和 policy。真实撤权时序尚未验证。 |
| 通用动态行字段策略 | 有限可复用 | 固定 catalog 与 LF 精确 policy 有消费路径；不能据此承诺任意 ERP 部门行规则已自动生效。未解析策略必须拒绝，不能回落旧 role-only 查询。 |
| 审计与来源追踪 | 已接线待验 | `DbService._record_audit` 使用 durable outbox/必需 sink，失败有显式拒绝；typed tool result 含请求、grant、release、来源与执行状态。共享新 API 必须沿用实际调用链并验证审计，不能仅在 DTO 中加 trace_id。 |
| 非结构化知识库 | 已接线待验 | 文件 ChangeJob、候选内容版本、索引和 Release 激活/回滚已有独立入口；`KnowledgeBaseReleaseService` 使用 CAS 激活。该路径适合继续管理文档，不能拿 KB chunk/table-fact 替代中台结构化查询。 |
| 结构化数据与知识结合 | 有限可复用 | 既有产品身份/知识绑定及五层 Evidence/Analysis 可连接已授权结果；同名字符串不是跨源 join 的授权或业务键。 |

关键证据：`apps/api/app/api/database_access.py:57`、`:99`；`application/resource_authorization_runtime_service.py:48`；`application/db_service.py:303`；`application/knowledge_base_change_service.py:110`；`application/knowledge_base_release_service.py:81`、`:142`。

## 本批 LF 共享受控 API 的最小验收条件

1. **一套查询边界。** Agent 的 Execution 适配和 BI HTTP 请求调用同一个类型化查询服务，复用既有 catalog/compiler/closure/executor；通过 spy 或行为测试证明请求落在同一服务。BI 不把日期筛选拼成自然语言调用 chat，Agent 不新增直接连库分支。
2. **明确的外部输入。** 只接收已开放指标、完整起止期间及批准的时间维度/粒度。拒绝未知字段、SQL、物理表/字段、连接信息、任意来源、客户端 grant/policy；权威身份、来源和授权由服务器提供。内部 `GovernedAnalyticsQuerySpecV2` 不直接充当客户端可填写权限的请求 DTO。
3. **按当前身份授权。** 未登录 401；缺能力/来源 grant 拒绝；授权服务不可用、revision 变化、到期、row/field policy 不闭合时失败关闭。Agent 与 BI 使用相同账号、指标和期间应得到一致的授权结果。
4. **同源同口径。** 同一账号经 Agent 与 BI 请求同一个已批准指标、期间时，返回的 Decimal 数值、月份、单位、指标定义版本、来源 profile/binding、数据截止时间及限制一致。UI 格式差异不应改变事实。空结果明确为空，不能补零冒充观察值。
5. **保留数据控制。** 参数化固定 catalog、Oracle 只读事务、超时/行数/字节预算、取消及安全错误继续有效；SQL 和原始敏感记录不出接口。服务失败不得回落旧 BusinessService 或历史 SQLite。
6. **沿既有五层交付。** 查询结果经现有 Evidence、Analysis、Delivery 处理后由 Agent/BI 消费；共享数据服务属于 Execution 数据能力，不承担新一套聊天记忆或叙述生成。对外展示复用受核验指标/图表结构。
7. **开关和回退完整。** 如新增 runtime 能力，typed default-off、根 `.env` 中文注释、example false、两份 YAML 镜像、真实运行边界和 on/off 测试一起完成。关闭新入口后旧聊天及报告鉴权不变；不删除现有回滚脚本、不修改源数据。
8. **分开技术与真实业务验收。** 首先用 fake 执行器验证 Agent/HTTP 共用、权限/错误/预算和 DTO；再在授权条件具备时，用 LF 2024–2025 已批准来源进行只读聚合对照及浏览器登录操作。登录源、网络、运行配置或只读账号未验证时，只能称技术验收通过。

建议优先回归现有 `test_lf_runtime_closure.py`、`test_governed_analytics_execution_v2.py`、`test_governed_analytics_query_spec_v2.py`、`test_governed_analytics_policy.py`、`test_authorized_scope_grant.py`、`test_sales_logistics_analytics_config.py`，并增加共享 HTTP/Agent 一致性及拒权用例。测试文件存在不等于本次运行通过。

## 后续扩展顺序

### 本日修复批 A5 配置覆盖复核

按当前 `get_app_config()`、`build_query_catalog()` 和 Container 同样的 `with_order_range_catalog()`
条件重新核对，两个物理连接槽均为启用、完整配置、只读 Oracle；未输出连接信息或改动 profile。

| 当前来源／能力 | 现有消费与本批覆盖 | 未做的扩展 |
| --- | --- | --- |
| `sales_db` → LF 销售 | 三条已发布月度规则；Agent 明确单目标与 BI 共用 LF 链。真实 2025 年三条只读聚合各返回 12 个月，schema 校验通过 | 自由客户／产品维度、任意表及任意 SQL |
| `express_db` → LF 物流 | 既有 LF 物流能力保留原来源授权及原合同，本批不套销售指标同名规则 | 新销售 BI 未公开物流规则，不能称已接入新共享 HTTP |
| 配置型业务 lookup／RD 明细 | 当前配置 `analytics.source_profile=validation_snapshot`，按实际构建条件得到的 lookup catalog 为空；注册映射也为空。既有源代码支持不等于当前可调用 | 不擅自切换为另一来源 profile 或编造字段／明细查询；启用需沿已有绑定及发布流程逐项验证 |
| SQLite 历史快照 | 继续与 LF 正式查询隔离 | 不用旧快照补充空规则目录或真实源故障 |

此处完成的是覆盖清单和实际来源只读核对，不宣称所有现有库都已共享接线。
真实登录后的 Agent／BI 同值对账与明细来源启用仍分别验收；JSON／ERP／MES／OA 按原计划后置。

先交付 LF 的登录查询和销售看板。以后每接一个真实 JSON/ERP/MES/OA 来源，先确认业务对象、主键/去重粒度、时间/状态/单位、权限与更新删除语义，再增加一个受控连接器及对应发布/质量合同；不要先建立覆盖未知系统的通用 ETL 框架。只有出现独立扩容、不同发布节奏或多个应用共享部署的实际需要时，再将数据模块拆成独立进程/系统。

本次确认了负责人的产品边界：Agent 问答与 BI 直看共享数据 API，知识库独立。未验证负责人能独立诊断当前 closure/policy 失败；后续可用“为什么连接成功仍可能禁止查询”的实际拒权例子核对理解。

本次没有执行真实查询、重新跑测试或刷新来源 artifacts；旧清单的运行探针结果属于此前证据，不能代表本次运行中 API 的状态。
