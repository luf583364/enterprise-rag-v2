# 企业 Agent、受控数据服务与 BI 的边界 v1

日期：2026-10-19（Asia/Shanghai）。

## 决策状态

负责人已确认的产品方向与部署选择：

- 企业内部 Agent 保留工业级 RAG 目标，并逐步增加业务查询和数据分析。
- 结构化/半结构化业务数据通过数据中台接入；未来来源包含 JSON 接口、关系库、ERP、MES，以及可能的 OA。
- 非结构化文档保留知识库处理路径；数据中台自身提供 BI 页面，Agent 与 BI 使用同一套受控数据能力。
- 首期采用**同一后端、独立数据服务模块**，不另建部署系统，不把数据库访问放到看板前端。
- 首批使用现有 **LF 2024–2025 受控源并沿用登录权限**。这项最新决定取代此前对本批动态查询使用历史快照、免登录的设想。

以上为 `OWNER_CONFIRMED_DIRECTION`。负责人随后授权按综合方案实施；本日已完成首批代码接线与部分技术验证，
正式合同见 [controlled_data_query_v1](../api/controlled_data_query_v1.md) 与
[data_query_rule_access_v1](../api/data_query_rule_access_v1.md)。同日复核修复已补齐定义绑定、有效权限解释、
旧页面撤权清理和严格单目标 Agent 接线。实际状态库已只读确认为 `20261019_0055`，不是本次修复执行的迁移；
真实 LF 只读聚合通过，实际登录后的 Agent／BI 同值对账仍待完成。服务加载与最终门禁以实施记录为准。
本文不是新数据源、生产切流、业务字段映射或任意 SQL 的批准。

同日追加：负责人要求本期只接现有数据库，开发阶段 admin 可查询本期全部开放数据，前端必须能选查询规则、配置权限。
完整工作包、规则/来源权限区分、admin 基线与验收以[综合执行方案](../plans/2026-10-19-controlled-data-platform-execution-plan.md)为准。
LF 三个销售指标是首个纵向切片；其他现有库的已发布规则按覆盖清单纳入，不自动等于全部表已开放。

## 1. 要解决的实际问题

现有销售 BI 实际消费保存的报告 HTML，不能作为数据查询看板。旧
`/api/business/analytics` 是自然语言兼容接口，在企业资源授权开启时拒绝未绑定的旧来源。
新销售执行能力已有严格查询目录和授权闭包，但入口依赖聊天的 QueryEnvelope/RoutePlan。
因此，不能仅通过换前端图表或给旧服务增加 URL 实现“Agent 与 BI 共用受控数据 API”。

最初审计未连接客户数据库或调用外部模型。同日修复批通过现有 LF 三条只读 SQL 模板验证了 2025 年聚合，
仍未调用外部模型或替代真实登录验收；源码、开关值与离线测试均不等于当前业务查询成功。原始审计见：

- [执行与工具审计](../reports/2026-10-19-data-platform-execution-audit.md)
- [数据接入审计](../reports/2026-10-19-data-platform-connectors-audit.md)
- [知识与 BI 消费者审计](../reports/2026-10-19-data-platform-consumers-audit.md)

## 2. 产品边界与部署边界

```text
企业 Agent：自然语言、上下文、澄清
               │
               ▼
       Query Routing（自然语言入口 / 结构化查询入口） ◀── BI 期间与指标筛选
               │
               ▼
       Execution ── 受控数据服务接口
               │         ├── 首批：LF 固定查询适配器
               │         └── 后续：关系库 / JSON API / ERP / MES / OA 适配器
               │
               ├── 知识检索能力 ── 知识库解析、索引与发布
               ▼
       Evidence → Analysis → Delivery
               │
               └── Agent 回答 / BI 图表、指标、表格

贯穿两类入口：身份、资源授权、行字段策略、来源版本、预算、审计
```

数据服务是 Execution 的数据能力边界，**不构成第六层，不另起 Agent 编排**。
接口服务负责受控访问和带来源的数据结果；经过 Evidence/Analysis/Delivery 的结果才能成为展示事实。
BI 不读取数据库、不解释物理字段、不自行合计金额，也不拥有一套单独的指标口径。

首期同进程部署，Agent 通过类型化内部接口调用，BI 通过 HTTP 适配器调用。
“共用 API”要求同一输入语义、权限校验、执行服务和结果来源，不要求同进程 Agent 回环 HTTP。
未来确需独立运行数据服务时，替换传输适配器；不能依赖 Agent 进程内的角色字符串作为外部服务授权。
独立部署应有实际独立消费者、运维责任、负载或隔离需求后再做。

JSON 是格式，ERP/MES/OA 是来源系统，不是互斥的连接器种类。每个来源可能有：

- 业务记录：进入受控数据接入与查询；
- 附件/说明书/制度：进入知识库；
- 来源 ID、业务对象 ID、版本与权限：用于关联两条路径。

这不要求把两类数据装进同一种存储或索引，也不允许在未确认订单/客户/物料映射时自动跨源关联。

## 3. 首批范围与可复用实现

仅开放已有 LF 销售查询目录：

| 业务指标 | 内部查询 ID | 维度 |
| --- | --- | --- |
| 销售订单数 | `sales_order_count_by_month` | `sales_month` |
| 销售金额 | `sales_amount_total_by_month` | `sales_month` |
| 销售实际应付 | `sales_actual_payable_by_month` | `sales_month` |

准确指标语义、状态口径、字段映射和单位继续以现有 metric registry、source binding、catalog 为准。
不把销售金额改名为收入或利润；币种未确认时不自动显示人民币符号。
物流查询已有实现，但本批销售页面不顺手扩大到物流；产品/客户筛选不在已核实的月度目录内。

复用链路：

1. 当前身份/资源授权读取器建立当前身份与可访问来源，不接受浏览器传入角色、grant 或 policy。
2. `compile_governed_lf_analytics_execution_v2` 编译既有类型化 Execution 输入和计划。
3. `ExactLfRuntimeClosureProvider` 校验精确 profile、binding、quality gate、策略及 schema。
4. `GovernedAnalyticsToolV2` 的校验、只读 catalog SQL、预算、取消及结果封装保留为唯一实现。
5. 继续使用既有 Evidence/Analysis/Delivery；BI 优先消费 `AnswerViewModelV2` 已支持的指标、表格、图表与限制块。

禁止恢复 `BusinessService` 的旧角色授权路径作为新接口后门；禁止把历史 SQLite 数据伪装成 LF2024–2025。

## 4. 已实现的结构化入口合同

原聊天 ingress 保持不变；新增 `QueryEnvelopeService.build_data_query` 和
`StructuredDataQueryEnvelopeV1`，其 `conversation_context=null`，无聊天记忆读写。
结构化参数由独立 `ControlledDataQueryService` 转换为现有授权与 RoutePlan 校验输入，
再进入 Agent 共用的 `GovernedAnalyticsChatPrimary` 和原五层运行时。
typed 请求直接选择已发布语义指标，不把筛选参数拼成自然语言或再次交给模型解释。

首批 HTTP 入口已实现：`GET /api/data/query-rules`、`POST /api/data/sales/query`。请求：

```json
{
  "schema_version": "sales-data-query.v1",
  "rule_id": "sales_amount_total",
  "rule_version": "1",
  "definition_hash": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "period_start": "2024-01-01",
  "period_end_exclusive": "2024-04-01",
  "granularity": "month"
}
```

约束：

- `rule_id` 只取上述销售注册指标，`rule_version=1`；`definition_hash` 必须取当前目录值，示例中的值仅展示格式；当前一个指标一次请求。
- 期间使用月边界、左闭右开和既有时区/数据范围限制；不修改当前源允许期间。
- 拒绝额外字段，尤其 SQL、表名、连接串、source/path、角色、grant、policy 和任意 filters。
- 来源由服务器为当前获准首批能力绑定；未来多来源需显式版本化选源合同，不能把请求 source 当授权。
- 查询未授权、数据绑定缺失、越界、超时分别给稳定错误；不切换数据源、不回落旧查询、不拿旧报告代替当前查询。

Routing 增量必须版本化：使结构化请求本身进入 QueryEnvelope 或受验证的版本化请求引用，
其 hash 逐级绑定 RoutePlan、ScopeGrant 和 Execution 输入。不能只在 HTTP handler 的临时变量里带参数，
也不能把筛选项拼成自然语言再声称是确定性 API。

由服务器将已验证请求转换为现有 Goal/时间槽位/指标引用，复用授权与 RoutePlan 验证。
该入口不建立聊天记忆；Agent 的自然语言仍使用原有 Query Routing 与唯一服务端记忆。
不能伪造聊天 session/revision 以绕过当前 QueryEnvelope 的会话约束。

响应 `sales-data-result.v1` 复用 `AnswerViewModelV2` 已验证展示块，并保留请求期间、来源、
版本、截止时间和限制；不公开内部执行 grant、物理字段、原始 SQL 或未授权明细。
Primary 与 LF 工具在查询前和结果交付前复核当前来源／规则权限；HTTP／Primary／tool 访问审计已接线，
HTTP、共享服务与路由定向套已通过，真实登录请求审计仍待验收。
规则 definition hash 绑定实际 SQL template／执行槽位摘要；历史 ad-hoc 销售报告按 artifact query_specs
重查当前规则，历史 Analysis read／route 和已保存 V4 standard／scheduled／ad-hoc 报告的列表、
预览、导出通过现有中央 scope authorizer 追加同一校验；保留原 scope 检查且无法确定 LF 规则时拒绝。
历史规则与来源隔离回归已通过，不得从历史复用放宽已收紧权限。
规则启停、人员／部门授权、有效期、CAS 与不可变授权审计复用 canonical resource authority，新增资源类型为 `DATA_QUERY_RULE`。

## 5. 分批实施与验收

### 2026-10-19 复核修复补充

修复仍落在原 Query Routing／Execution 与不可绕过控制面，不增加新工具链：

- 查询请求和响应必须绑定目录中的 `definition_hash`，前后校验；旧 hash 返回 409，缺失或非法 hash 返回 422。
- 目录区分 `source_ready` 与当前定义 `ready`，管理员可显式确认新定义并启用；有效权限解释扩展既有 explain 服务。
- Agent 对明确单个 LF 销售指标的 V2 理解结果，复用既有原生单目标投影方式进入同一 LF 链，保留原 V2 理解 artifact。
  只允许严格完整的单指标候选；RD 确定性业务标识、知识选择、历史分析、其他目标与未解析条件不能被投影覆盖。
  多目标分析不因此新增执行能力，也不把多个任务偷偷降成一个任务。
- 该兼容接线同时要求 `FF_V2_DATA_QUERY_RULE_ACCESS_V1` 与既有 LF analytics 开关开启；关闭时恢复原 V2 路由，已有历史权限 guard 继续保留。
- 最终选定的 LF 规则在确定性槽位裁决后、发放可执行 grant 前检查；Routing、Primary、tool 各自记录真实审计阶段。
- Oracle 同步 schema 预检进入既有 worker pool，沿原执行预算，物理探测并发上限为四；超时／取消不能提前释放实际连接配额。
- BI 按 30 秒及恢复焦点复核权限和目录，10 秒超时，不重查业务数据；所有变更和失败都清除无效旧展示。

### A. 共享销售查询闭环

工作顺序：

1. 定稿结构化 ingress 及授权/lineage 绑定差异；更新 `docs/api/`、shared-types 与 ADR。
2. 在原有 Execution 边界提取共享数据访问服务，现有 Agent adapter 继续消费原合同；先证明 Agent 无退化。
3. 新 HTTP adapter 只接受小请求，服务器构建可信上下文，调用同一服务和交付路径。
4. `/sales-bi` 改为指标、期间筛选和结构化结果展示；沿登录，权限改为真实数据查询能力，不能沿用 `report.read`。
5. 更新 8765 入口到正式销售看板；历史静态预览保留为明确历史文件，不冒充共享服务结果。

技术验收：同身份、同指标、同期间、同源版本，Agent 与 BI 进入同一服务并具有一致结果；
未知字段/SQL/指标拒绝；无权、撤权、过期、版本漂移在读源前/结果交付前按现有保证拒绝；
超时、取消、空集、缺失值、Decimal、预算与回退不退化；页面迟到响应和身份切换不串数据。

真实业务验收：在已登录获准身份下，对 LF 2024–2025 查询记录请求 ID 和来源版本，
核对 Agent/BI 与批准的独立对账结果。模拟或离线测试通过不能代替此步骤。

新能力使用 default-off 的 `FF_V2_CONTROLLED_DATA_API_V1` 与 `FF_V2_DATA_QUERY_RULE_ACCESS_V1`，
typed 配置、根 `.env` 中文说明、`.env.example=false`、local/example YAML 镜像已补齐。
本地 `.env` 两项为 `true`，服务加载情况以实施记录的运行证据为准。关闭 API 开关拒绝新入口；规则历史存在时，
权限收紧仍挂到 LF Primary／tool，关闭管理开关不能恢复旧的更宽查询权限。

### B. 第二种数据接入

优先选一个实际 JSON API 或 ERP 只读接口验证可扩展性，不同时搭建所有连接器。
逐源确认凭据管理、分页、限流、重试、增量游标、版本/刷新时间、字段类型、单位、枚举、业务主键与错误语义。
现有查询运行框架可复用，具体源映射和一致性契约不能靠通用插件自动获得。

### C. 多来源业务与 BI

按实际问题增加维度/筛选/钻取和跨来源业务对象映射；物化、缓存、同步和刷新策略应有性能/一致性证据。
看板保存和分享必须重验读取权限；不把“在页面上隐藏”当作后端授权。

### D. 企业可用性验收

将知识检索质量、数据对账、权限隔离与撤权、任务失败恢复、负载延迟、可观测性、备份恢复
分别设为可运行的验收集。未明确业务问题/接口和阈值前，不用一个百分比或工具数量衡量“工业级完成度”。
写回 ERP/MES/OA、审批和设备控制是另一个授权范围，不纳入当前只读数据服务。

## 6. 本轮交付与未完成项

本轮已实现首批共享查询入口、三条 LF 月度规则、规则资源及权限管理、现有样式下的销售 BI。
本地配置已更新；实际状态库已为 `20261019_0055`，8765 已链接正式销售看板，保留贸易页面。
共享查询／路由定向 172 例、权限解释 34 例、前端全量 1077 例、浏览器模拟 API 7 例及生产构建通过。
真实 LF 2025 年三条只读聚合各返回 12 行；admin 登录、两端同值独立对账和真实访问审计闭环仍未验收。
后端全量、服务加载与阶段门禁结果以实施记录最新证据为准，不以模拟接口通过代替实际业务验收。
部署、回退与证据详见 [本批技术实施记录](../reports/2026-10-19-controlled-data-platform-implementation.md)。

已确认负责人能决定的内容：中台负责受控数据访问，Agent 与 BI 是共同消费者；
同后端独立模块；首批 LF2024–2025 加登录。未确认负责人已掌握具体授权或执行实现。
下一关键判断：给 BI 加接口时，为什么筛选参数也必须绑定授权与请求版本；以拒绝参数替换/越权的测试验收。
