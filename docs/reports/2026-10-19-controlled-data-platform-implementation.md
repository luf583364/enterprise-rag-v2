# 受控数据服务与销售 BI：本批技术实施记录

日期：2026-10-19（Asia/Shanghai）。依据[综合执行方案](../plans/2026-10-19-controlled-data-platform-execution-plan.md)与
[数据服务边界 ADR](../decisions/2026-10-19-enterprise-data-service-boundary-v1.md)。

## 当前结果

代码已实现同后端独立数据服务模块、三个 LF 月度查询规则、规则权限管理和销售 BI；
Agent 与 BI 复用原 LF 执行、证据、分析和交付链，不另建 SQL 或权限体系。
**当前为复核问题已修复、真实登录验收仍待完成**。修复批只读确认实际 `data/app.db` 已为
`20261019_0055`（非本次修复执行的迁移），隔离副本完整性和外键检查通过。
两个新开关在根 `.env` 中仍为 `true`。真实 LF 2025 年三项只读聚合与 schema 校验通过；
本项目 API 已重启并恢复运行，15:09 最终核对健康／就绪均通过，新合同已加载。admin 登录后的 Agent／BI 同值独立对账仍无通过证据。
最新技术验证见下节，后面的失败记录保留为修复前历史。

A0 已只读核对实际状态库：`admin` 为 ACTIVE、`is_active=1`，有效 BUILTIN admin 角色自
2026-08-25 起无到期，受保护 BUILTIN super_admin 角色有效且无到期；能力包含
`authorization.grant.manage/read`、`business.analytics.execute`、`authorization.resource.query_all`。
本批没有新增或修改该账户权限，没有读取密码 hash、secret 或 token。现有 `sales_db`／`express_db`
为启用、配置完整的只读 Oracle 源。修复批已验证 LF 销售源实际连通；8765 企业销售入口已更新为新看板。

## 2026-10-19 复核修复批

按负责人确认将主导航重分为“工作区／知识与数据／报告中心／管理控制台”：工作区保留工作台、
智能对话，知识库与销售 BI 移入知识与数据。只修改现有导航注册表及受影响的分组断言，
沿用原 AppShell 展示、图标、主题、折叠、高亮、跳转和 capability 过滤；没有改接口或新增开关。
导航／路由／外壳 21 项、ESLint 和生产构建通过；模拟 API 浏览器核对四组顺序、原路径、
销售 BI 点击高亮与手机折叠，截图及结果在 `logs/navigation-regroup/`。
本次未重跑真实取数；回退只需将两个导航项移回工作区。负责人已确认按用户任务分组，
菜单分组与底层权限继续由各自既有规则决定。

15:35 根据负责人两张截图修复背景不一致：`DialogueView.vue` 的 `.dialogue-page` 与
`SalesBiView.vue` 的 `.sales-bi` 原用 `--c-bg` 铺满，遮住 AppShell 的 `--app-canvas` 和装饰层。
只将两处背景改为透明，复用外壳现有主题，保留消息／输入框／卡片自身表面与布局。
已用模拟 API 核对两页四套主题、390px 手机尺寸、减少动画设置，截图和计算样式证据在
`logs/theme-background-fix/`；相关 Vitest 110 项及生产构建通过。ESLint 无错误，
DialogueView 既有模板格式警告未扩大修复；视觉检测的既有来源卡左边框也保留。
本次未验证真实登录取数；回退只需恢复这两处背景。负责人已明确期望沿用系统主题，
页面背景为何应交给外壳统一绘制的理解尚未确认，可通过切换配色核对这一点。

15:29 根据负责人截图补齐遗漏的主导航：此前 `/sales-bi` 路由及 8765 外部入口存在，
但 `primaryNavigationGroups` 工作区没有销售入口。现复用主导航、图表图标和同一
`business.analytics.execute` 权限，将“销售 BI”加入“工作区 → 知识库”之后。
规则管理路径仍为“平台配置 → Query Catalog”。不需要重启 API，刷新当前页面即可取得新菜单。
导航／路由／外壳定向 21 项、浏览器 7 项、构建及四文件 ESLint 通过；浏览器覆盖从工作台点击入口
及无销售权限时不显示菜单，全部使用模拟 API，未代替真实 admin 会话验收。
本次只补 UI 入口，无接口、数据口径或开关变更；回退仅移除这条导航登记与对应图标。
负责人能否独立判断菜单可见与规则可查询的权限区别尚未确认，真实登录下核对仍待完成。

本批沿原边界修复，前端保留既有设计样式与组件，不新增依赖或权限体系：

- 请求／响应加入必填 `definition_hash`；HTTP 与共享 typed service 在查询前后比较实际定义。
  不匹配返回 409，缺失／非法 hash 返回 422；前端同时拒绝不匹配的返回，旧页面需刷新。
- 新增 `source_ready` 区分来源未就绪与定义待确认。来源就绪时可“确认当前定义并启用”，仍提交最新 hash、CAS 与原因。
- BI 每 30 秒及恢复焦点／可见时仅复核权限和规则，不重复查询数据。复核超时、撤权、停用、身份／定义变化清空结果，卸载取消。
- 既有权限解释支持 `DATA_QUERY_RULE`，可针对用户查看来源／规则交集、功能权限、个人／部门／组织／受保护超级管理员依据及有效期。
- 规则检查移到确定性业务标识和最终目标裁决之后、可执行授权发放之前；无权与依赖故障分别记录 denied／unavailable。
  Routing／Primary／tool 审计区分实际调用阶段，历史报告与回退权限检查继续保留。
- 明确单个 LF 销售指标的 V2 候选经严格单目标投影进入原 LF Primary，保留原 V2 理解 artifact 和服务端上下文。
  时间槽／单目标时间约束必须与同一确定性时间解析一致；RD、知识选择、历史引用、未知条件、多目标、报告／导出不能被降级覆盖。
  投影同时要求规则访问与 LF analytics 开关开启；关闭规则访问开关停止新投影，持久化历史限制仍保留。
- 同步 Oracle 预检移入既有 worker pool，复用执行预算；四个物理探测配额在驱动结束后才释放，超时／取消不放宽只读和权限。
- 修复 HTTP 审计失败用例的真实授权 fixture，以及浏览器限制说明展开交互；没有通过跳过校验让测试变绿。

已有验证：前端全量 **144 文件／1077 tests** 通过，生产构建通过，浏览器 **7/7** 通过（模拟 API）；
权限与有效解释 **34/34** 通过；主集成 **63/63** 通过；相邻 LF／授权／合同 **221 passed、1 nightly skip**；
最后的路由提示／审计／配置定向套 **43/43** 通过，共享查询／V2 路由最终套 **172/172** 通过（`logs/data-platform-fix-shared-query-final.xml`）。
最终接线稳定后的增量复跑 **79/79** 通过（API、V2 LF、cutover、审计和配置；`logs/data-platform-fix/final-delta.xml`）。这些套件有重叠，不累加。
路由／多目标／执行证据冻结及配置门禁最终 **36/36** 通过（`logs/data-platform-fix/frozen-routing-final.xml`）；冻结数据未改。
首次配置门禁发现既有 `FF_V2_MODEL_ENVIRONMENT_SYNC_V1` 在根 `.env` 与 local YAML 缺项，现补显式 `false`，
与 typed／example 默认值一致，保持原运行行为，不启用模型元数据同步。没有新增开关或改变数据外发许可。
配置说明另补齐无日期文档／语义上下文开关的数据边界表述，不改开关值或门禁断言；相关配置门禁 **8/8** 通过。
首轮后端全量进程约 39% 时意外退出，工具句柄失效且未生成完整 XML，不作为完整门禁证据。
随后按已收集的 **664 文件／7580 项**分成三个不重叠、各有独立临时目录的分组完整执行，保留组内顺序。
分组清单为 `logs/data-platform-fix/full-partitions.json`，原始结果如下：

| 后端全量分组 | 通过 | 失败 | 跳过 | 原始证据 |
| --- | --- | --- | --- | --- |
| 1（244 文件） | 2526 | 0 | 5 | `logs/data-platform-fix/full-part-1.xml` |
| 2（186 文件） | 2528 | 0 | 2 | `logs/data-platform-fix/full-part-2.xml` |
| 3（234 文件） | 2507 | 9 | 3 | `logs/data-platform-fix/full-part-3.xml` |
| 合计 | **7561** | **9** | **10** | 7580 项均有结果，0 error |

九项失败均为既有测试与当前合同／配置不一致，只修测试，没有为通过测试更改产品逻辑：

- 清理 worker fixture 补 `app_env="test"`，保留真实启动认证校验；整文件 **3/3** 通过，见 `pending-purge-final.xml`。
- 范围查询的两处旧“还缺年份”断言同步为实际“还需要确认年份”，保留槽位、澄清及同一目标续接断言；整文件 **40/40** 通过，见 `record-range-final.xml`。
- 主体澄清的两参数用例使用业务日期未审核文档。按既有合同，单条 claim 仍 verified，但 Analysis／Delivery 应为 partial。
  测试现同时要求唯一日期限制、展示日期未审核提示，以及主体／引用／篡改拒绝；没有将主体缺失与日期限制混为一谈。
  整文件及直接 undated 套 **42/42** 通过，见 `subject-final-v2.xml`。中途失败证据仍保留。

以上三个复验 XML 均位于 `logs/data-platform-fix/`，九项原失败身份已逐一匹配到通过的复验，
汇总为 `backend-verification-summary.json`，**未解决失败 0**。这是完整分组执行后修复、复验的结果，
不是一次从头到尾零失败的全量执行；85 项复验与全量有重叠，不累加为测试总数。
十项跳过为：四项当前 Windows 账户不支持的符号链接检查、三项已有 P11 占位、一个 nightly 容量测试，
以及分别缺少 `pdfplumber`／`rapidocr_onnxruntime` 的两个可选解析集成测试。本批未新增依赖或改动这些跳过条件。

中断的首次全量还发现聊天澄清相同旧文案断言，仅同步 `test_chat_model_sources.py:582`，
保留原 slot、clarify 与 classifier 调用顺序断言，未改生产聊天代码。
五参数组 **5/5** 通过（`logs/data-platform-fix/chat-model-sources-wording-final.xml`），
随后完整分组 1 已覆盖整文件并通过。

运行证据：`logs/data-platform-fix/lf-readonly-20261019-133620.json`，2025 年三条 LF 月度聚合各返回 12 行；
未修改业务库、未发送数据到外部模型。只读重新核对 admin 为 ACTIVE、正式 super_admin 有效，具备 analytics／manage，
canonical resolver 授予 LF 销售来源及三条规则；这不是伪造登录会话，也不替代实际 HTTP 登录验收。

8765 入口现为 `http://127.0.0.1:5173/sales-bi`，描述“企业登录 · 受控销售查询”；原贸易页面保留。
修改前确认原文件 SHA-256 `fda87b0e28091ea204faf5fc88acf6da9b133fe7ce2f2dad81d31159a474cdfb`，
回退副本为 `logs/data-platform-fix/portal-index-before-20261019-133543-341740.html`；修改后 SHA-256
`dca609d202c9f09fe66e31c58e1ea33eb50f2122d215c644c5d21d43e5c23c03`。

13:59 核对 5100 监听进程、命令和项目 venv 父进程后，仅重启该 API，未停止 5173／8765。
`/health`、`/readyz` 均为 200，runtime=true；匿名 `/api/data/query-rules` 为 401，前端两入口为 200。
实际 OpenAPI 已要求请求／响应 definition hash、目录 source_ready，并支持规则有效权限解释。
8765 实际 HTTP 正文包含新链接、无旧静态销售入口。证据为 `logs/data-platform-fix/runtime-after-restart.json`，
服务日志 `logs/data-platform-fix/api-20261019-135942.{out,err}.log`。真实账号会话未代造。
测试进程中断后另发现 API 已退出，14:24 确认 5100 无监听后恢复；健康／就绪、新合同、匿名 401、5173 与 8765 全部重新核对通过。
恢复运行证据 `logs/data-platform-fix/runtime-final.json`，服务日志 `logs/data-platform-fix/api-final-20261019-142458.{out,err}.log`。
15:09 最后只读复核仍全部通过，见 `logs/data-platform-fix/runtime-final-check.json`；8765 新入口存在、旧静态销售链接已移除。

A5 已补当前配置覆盖清单，见[接入核对](2026-10-19-data-platform-connectors-audit.md)：当前配置型 lookup 目录为空，
不擅自切换 profile、发布 RD 明细模板或把物流扩入销售 BI。其他连接器仍按原计划后置。

理解交接：已按负责人要求直接实施；未确认负责人能独立解释规则定义 hash、CAS 与授权 revision 的区别。
下一步用“停用规则改定义，再确认启用；另一个已开页面如何响应”核对这一判断，并完成真实登录后的两端同值对账。

## 2026-10-19 修复前成果复核（历史问题与失败证据）

本次只审查现有实现、运行定向测试并更新本记录，未修改业务代码、迁移实际状态库或重启服务。
三个子代理分别复核共享查询、规则权限和前端调用链；下列问题按现有源码和测试事实列出。

### 需要修复的代码问题

1. **查询没有绑定客户端选中时的规则定义。** `SalesDataQueryV1.rule_version` 固定为 `"1"`，
   `api/data_platform.py:96` 只比较该版本；实际 SQL／slot／指标定义变化虽会改变 `definition_hash`，
   管理员确认新定义后，仍开着旧目录的 BI 页面可以用旧请求查询新定义，无法触发预期的 409。
   最小修复是在既有合同中绑定真实定义摘要或发布版本，并同步调用方和兼容测试。
2. **停用规则更新定义后，前端无法重新启用。** `DataQueryRuleService._response` 把来源未就绪与
   定义未确认都合并为 `ready=false`；`DataQueryRulesPanel.vue:110,203` 禁止启用所有这种停用规则。
   后端 `set_state` 本可按最新 definition hash 和 CAS 确认。需要区分来源不可用与待确认定义，
   提供管理员确认当前定义的操作，继续保留来源就绪检查。
3. **其他管理员撤权或停用规则后，已打开的 BI 不会主动清空。** `SalesBiView.vue:105` 只监听
   本地 auth store，当前页面没有远端权限变更通知或定期／页面重新聚焦时的复核。
   新请求仍有后端授权检查；这里缺的是计划要求的旧页面状态同步，不能宣称已交付。
   应复用现有 auth context 刷新和规则目录复核，检测到变化即取消请求、清空结果；这不能收回已下载的数据。

### 计划内尚未补齐的能力与优化

- **规则有效权限解释：** 既有 `effective_access_explain` schema/service 仍只支持
  `KNOWLEDGE_BASE`、`DATABASE_SOURCE`，不支持 `DATA_QUERY_RULE`。当前面板有 grant 清单与通用提示，
  缺少针对选定用户的个人／部门／正式超级管理员实际生效来源、有效期和缺失来源权限说明。
  应扩展既有解释服务，不另建 ACL。
- **Agent 按获准规则集合路由：** 当前 GoalRouting 仍按全局 LF 指标选择，规则授权在 Primary/tool
  执行边界拦截。数据控制仍生效，但“当前用户无权／规则停用／没有可用规则”的路由澄清与明确反馈未完成。
- **共享路径的同步预检：** async Primary 中直接调用 closure resolver，后者同步连接 Oracle 并
  执行 schema fingerprint 查询；慢连接可阻塞同事件循环的其他请求。这是复用路径上的优化点，
  不是本次新增的独立查询链。应使用已有受限线程执行方式，并保留超时预算和权限复核；本次未做真实负载测试。
- **实际启用：** 只读核对 `data/app.db` 仍为 `20260930_0054`，而启动检查要求 `20261019_0055`。
  新代码不能直接对旧库重启，需按下文备份／迁移／重启步骤执行；两个新 flag 的 `.env=true` 不证明运行生效。
- **统一入口与范围：** 8765 外部页面仍链接 `http://127.0.0.1:5173/development-sales/index.html`。
  尚未切到 `/sales-bi`；A5 其他现有库查询的共享目录／权限覆盖也未完成。首批只有三条 LF 月度规则，
  不等于 admin 已可查询所有数据库对象。JSON／ERP／MES／OA 按计划后置。

### 本次新增验证证据

| 检查 | 结果 | 说明 |
| --- | --- | --- |
| `test_data_platform_api.py` + `test_controlled_data_query_service.py` | **26 passed、1 failed** | `logs/data-platform-review-http.xml` |
| `e2e/sales-bi.spec.ts`，Chromium 单 worker | **4 passed、1 failed** | 匿名跳转、空／未就绪目录、功能权限限制、规则与人员／部门授权通过；查询展示场景中途停止 |

HTTP 失败是 `test_http_audit_failure_stops_query_or_withholds_result[True]`：fixture 用户没有真实
来源／规则授权，在执行查询前已经被拒绝，`calls=0` 而期望为 1。因此“查询完成后审计失败必须扣留结果”
尚未被此用例有效验证；这不是生产审计已被绕过的证据。修复 fixture 授权并增加正常成功基线后重跑。

浏览器失败在 `sales-bi.spec.ts:75`：现有 Renderer 将限制放在关闭的“查看详情”中，测试未展开便断言
“金额单位尚未确认”可见。已核对 `DeliveryNarrativeBlock.vue` 的折叠实现；不据此认定提示丢失。
应按真实交互展开后再检查，随后继续验证月份／规则变化、旧数据清理和拒绝状态。

之前的自动审批容量故障未在本次两次重跑中出现，不能再把它列为这两套测试尚未运行的当前原因。
下文实施阶段的未执行说明仅保留历史上下文，以本节最新结果为准。完整后端／前端／冻结回归与真实
admin、LF 数据、Agent／BI 同值独立对账仍未通过；不以模拟接口通过代替业务数据正确性。

## 已实现的调用链

```text
Agent 自然语言 → 既有 Query Routing ──────────────────────┐
BI 规则／期间 → HTTP → typed 无记忆 ingress → 既有授权／RoutePlan 校验 ─┤
                                                       ↓
                 共享 LF Primary → 原 Execution → Evidence → Analysis → Delivery
                                                       ↓
                    Agent 回答／BI AnswerViewModelV2 指标、图表与表格
```

`GET /api/data/query-rules` 返回当前用户获准的规则和实际就绪状态。
`POST /api/data/sales/query` 接受 `sales-data-query.v1`，字段为 `rule_id`、`rule_version=1`、
必填 `definition_hash`、`period_start`、`period_end_exclusive`、`granularity=month`；仅支持完整月和
`[2024-01-01, 2026-01-01)`。拒绝 SQL、角色、grant、物理表／来源或任意筛选字段。
规则对应 `sales_order_count`、`sales_amount_total`、`sales_actual_payable_total`。

`StructuredDataQueryEnvelopeV1` 绑定可信身份、认证会话、授权 revision、请求／trace、runtime 版本与
typed 参数 hash；`conversation_context=null`，临时 ContextPacket 无 session、历史或记忆读写。
它直接进入 `AuthorizedScopeService`、资源授权 decoration 与 `RoutePlanValidator`，
随后调用与 Agent 相同的 `GovernedAnalyticsChatPrimary.run`；没有模型重解析、假聊天或回环 HTTP。
新 envelope 使用严格独立 Artifact codec；V4／InputV2 显式接纳，旧 V3 仍拒绝新 schema。

响应 `sales-data-result.v1` 携带规则、期间、来源、请求 ID 和原 `AnswerViewModelV2`。
BI 在现有样式下选择规则和月份，直接展示已验证 blocks；不先生成报告，不自行重算金额、补零或猜币种。
身份、授权版本、规则或期间改变时清理结果、取消旧请求，拒绝不匹配的迟到返回。
页面守卫使用 `business.analytics.execute`；管理功能继续使用既有 grant read/manage 能力。

## 权限、迁移与失败边界

来源权限与新增 `DATA_QUERY_RULE` 权限取交集；人员／部门有效期、撤销、正式超级管理员派生与
effective-access 复用 canonical resource authority。管理员能管理规则不自动获得来源数据权限；
没有 `username == admin` 分支。规则启停使用 definition hash、revision/CAS，并增加不可变审计。
Primary 与 LF tool 在读源前和结果返回前检查当前权限，直接报表／工具消费者同样受约束。
主集成代理已补齐 HTTP／Primary／tool 访问审计，审计写入失败停止交付；同步审计、guard 与失败测试
曾通过 18 例。最初未能执行的 HTTP 正常授权、前后审计失败与版本冲突用例，现已纳入修复批最终通过套；真实登录审计仍待验收。

交叉复核后追加：规则 definition hash 已绑定真实 LF SQL template 与执行 database slot 的 canonical 摘要，
模板／槽位变更会使旧定义冲突，公开 DTO 不输出 SQL。相应用例已进入最终 18 例同步套。
历史 ad-hoc 销售报告复用新增当前规则 guard，从已验证 artifact 的 typed `query_specs` 确定规则，
避免撤权／停用后绕过实时查询入口复用相同数据；Primary 向 coordinator 传播 guard。
同一模式继续收口历史 Analysis read／route，以及已保存 V4 standard／scheduled／ad-hoc 报告的
list／preview／export：通过共享 typed artifact 规则 helper、`CurrentHistoricalAnalysisScopeRevalidator`
与中央 `ReportArtifactScopeAuthorizer` 在保留既有所有权／source scope 检查的同时重查当前规则。
已声明 LF 来源的历史证据若规则无法提取或指标未知则 fail closed；persisted rule history 在 flags 回退后仍挂 guard。
已保存报告的中央 guard 仅对 `data_profile_refs` 精确匹配 LF sales profile ID 的报告追加本期规则约束，
避免其他来源仅因指标同名被误拦；原来源 scope 校验仍独立保留。
中央 guard、旧 in-app／retention 与审计集成 31 例已 exit 0；精确来源隔离补丁后的最后 7 例定向回归也已通过。
最初历史规则组 17 passed、1 个 TestClient 用例明确 deselected；修复批已补跑包含 HTTP 的历史链路回归。真实登录后的权限与数据验收仍单列。

迁移文件为 `apps/api/alembic/versions/20261019_0055_data_query_rules.py`：

- 新增规则状态与审计表，扩展既有资源 grant／audit 的类型约束及规则 ID。
- 只为已存在的 ACTIVE LF 销售来源 QUERY grant 建立三条已发布规则的明确迁移基线，保留原主体与有效期并记录迁移审计。
- 不扩展其他来源、任意表或业务期间，不修改 admin 角色和凭据。
- downgrade 遇到规则状态、规则 grant 或审计历史会拒绝，防止丢失授权与审计；禁止手工删除历史后强行降级。

本地 metadata 通过 `ExactLfRuntimeClosureProvider.published_profile(query_id)` 检查同一精确
profile／binding／quality gate；该方法不连接 Oracle，也不授予查询权。
缺失／损坏时数据模块显示未就绪、保留已收紧权限，无关 RAG 可继续初始化。
真正执行仍依赖 grant、只读连接、Oracle schema fingerprint、预算、质量和证据验证。
目录 `ready` 证明配置与本地发布资产可用，不是实时数据库连通或业务对账成功的证据。

## 首轮实施的技术证据（修复前历史）

以下为各自实际运行的结果，存在重叠，不相加为总数；部分发生在访问审计最后补丁前。

| 检查 | 实际结果 | 证据 |
| --- | --- | --- |
| QueryEnvelope／AnalysisDirective／LF 编译／Artifact 同步回归 | 51 collected：50 passed、1 既有 nightly 容量测试 skipped | `logs/controlled-data-sync-regression-final.xml` |
| 新请求约束与 V3／V4 schema 隔离 | 11 passed | `logs/controlled-data-sync-contract-tests.xml` |
| 精确 metadata reader／未知规则／三类资产篡改 | 4 passed，Oracle 调用为零 | `logs/controlled-data-lf-metadata-reader-tests.xml` |
| 企业资源授权、权限解释、持久化与迁移 | 48 passed | `logs/data-platform-permission-final.xml` |
| 新 flags、规则求交／CAS／审计、当前会话和缺失 profile 启动隔离 | 8 passed | `logs/data-platform-sync-evidence.xml` |
| 访问审计／规则／配置／当前会话、启动隔离及 SQL template hash 的最终同步套 | 18 passed；HTTP 异步用例另列未验收 | `logs/data-platform-audit-final.xml` |
| 中央 V4 报告 scope guard、旧 in-app／retention 与同步审计集成 | 31 passed，72.58s；发生在最后精确来源隔离补丁前，不与审计 18 例累加 | `logs/data-platform-report-access-final.xml` |
| 精确 LF report source 隔离／缺失 profile 启动隔离 | 7 passed，19.80s；最后补丁后的定向证据 | `logs/data-platform-report-source-final.xml` |
| 历史 Analysis／ad-hoc typed 规则复核 | 17 passed、1 TestClient 用例 deselected；含 11 新增用例和 6 既有同步回归 | `logs/ad-hoc-rule-access-sync.xml` |
| 前端 API／BI／规则面板／现有组件样式与令牌／Renderer／路由与菜单 | 11 文件 95 passed | 前端子代理真实工具输出，未独立落日志 |
| 前端类型与定向 lint | `vue-tsc -b` exit 0；11 文件 ESLint 0 warning | 前端子代理真实工具输出 |
| 生产构建 | exit 0；2745 modules，8.84s | 主集成代理最终工具输出 |
| Playwright 用例发现 | `--list` 发现 5 场景 | 仅收集成功，不代表浏览器执行通过 |
| 本批拥有的后端文件 | Ruff／format 与 scoped diff check 通过 | 工具输出 |

最早的服务／原 report-config／QueryEnvelope 小套曾在提权环境完成 37 例；之后新增 tool guard、
真实 compiler→Artifact→runtime 入口与访问审计修改，不能把早期通过当作最终异步闭环通过。
最新服务 18 例中 11 个纯同步合同用例已有通过证据；其余异步用例仍需可用环境复跑。

默认 Windows 沙箱下，异步测试停在 `asyncio.run → ProactorEventLoop._make_self_pipe →
socket._fallback_socketpair → accept`，已结束挂起进程。原 LF closure 全套还遇到 fixture 原子发布的
`os.link WinError 5`；这是环境执行限制，生产发布逻辑未改。新增只读 metadata 测试直接准备序列化
fixture 文件，真实读取／hash 验证通过，未冒充原子发布测试通过。

提权测试与实际 Playwright 执行被自动审批服务以“Selected model is at capacity”拒绝执行。
这是审批服务容量故障，并非判定动作不安全；没有绕过审批或将未执行测试标为通过。
所有冻结评估集保持原样；完整后端／前端／受影响冻结评估门禁尚未完成。

## 状态库升级参考与真实验收步骤

当前实际状态库已经是 `20261019_0055`，不要重复迁移或声称本轮执行了实际升级。
以下备份／升级流程仅供仍为 0054 的环境使用；本轮在隔离副本上检查当前版本、完整性和外键，未覆盖实际库。

先停止现有 API 进程，核对根 `.env` 的 `DATABASE_URL` 确实指向本仓库 `data/app.db`。
备份使用 SQLite backup API，避免只复制存在 WAL 的主文件；以下从仓库根执行：

```powershell
New-Item -ItemType Directory -Path logs/data-platform-activation -Force | Out-Null
apps/api/.venv/Scripts/python.exe -c "import sqlite3; source=sqlite3.connect('file:data/app.db?mode=ro',uri=True); target=sqlite3.connect('logs/data-platform-activation/app-before-0055.db'); source.backup(target); target.close(); source.close()"
Push-Location apps/api
.venv/Scripts/python.exe -m alembic -c alembic.ini current
.venv/Scripts/python.exe -m alembic -c alembic.ini upgrade head
.venv/Scripts/python.exe -m alembic -c alembic.ini current
Pop-Location
```

备份目标必须是本次新文件，不覆盖已有验收备份。确认迁移结果为 `20261019_0055`、授权迁移审计可读，
再沿现有 API 启动方式重启；本地稳定启动命令从 `apps/api` 执行：

```powershell
.venv/Scripts/python.exe -m app.main --no-reload
```

新 API 需 LF analytics、QueryEnvelope、RoutePlan、ScopeGrant、Analysis、Delivery、规则权限和资源授权
`enforce`；连接必须只读，LF 发布资产必须精确可加载。检查健康状态和加载的配置，随后执行：

1. admin 实际登录，读取三条规则及有效权限来源；未就绪时核对原因，不切到历史 SQLite。
2. 三条规则分别查批准月份，记录请求 ID、来源／profile 版本、期间、单位与限制；对独立批准结果。
3. Agent 与 BI 用相同身份、指标、期间验同值；不能仅用共用实现互相证明正确。
4. 隔离受限身份验证同来源只开一条规则、只有来源／只有规则的拒绝、部门有效期、撤权及在途拒绝。
5. 检查查询开始／交付／失败、Primary／tool 权限校验及管理变更的审计完整性；审计写失败应停止交付。
6. 在真实浏览器验证规则、期间、失权清空与取消；核对 8765 链接到企业 `/sales-bi`，原贸易页不变。

## 关闭与回退

`FF_V2_CONTROLLED_DATA_API_V1=false` 并重启 API：关闭新 HTTP 查询入口。
`FF_V2_DATA_QUERY_RULE_ACCESS_V1=false` 并重启：关闭新管理入口；已有规则历史仍保持原权限收紧，
不能借旧 Agent／工具入口恢复更大范围。同步 local YAML 为审计镜像，YAML 单独修改不会启用或关闭运行能力。

当前实际状态库已升级，不对它执行降级。仅在没有历史的隔离空库验证 schema 回退时，可从 `apps/api` 执行：

```powershell
.venv/Scripts/python.exe -m alembic -c alembic.ini downgrade 20260930_0054
```

该命令只适用于没有规则状态／grant／审计历史的库；真实使用后会按设计拒绝。
存在历史时采用关闭入口与前向修复；必须恢复旧代码时，使用停止服务后保存的成对旧代码／旧库备份，
保留迁移后数据库和审计副本，先评估恢复点之后的其他状态变更，不能覆盖或删除它们。
页面回退按本批局部 diff 恢复，保留并行会话对聊天与其他模块的修改；不删除历史预览、回滚脚本或冻结数据。

## 本批边界与理解交接

解决的问题：将报告查看页改为受控销售数据消费者，使自然语言 Agent 和 BI 共用查询口径、权限与执行链。
已确认负责人能决定：中台作为受控访问边界、同后端独立模块、来源／规则可管理、admin 用正式权限覆盖本期。
尚未确认负责人已能独立解释来源 grant、规则 grant、业务状态过滤的区别。
当前仍由 AI 完成的关键工作是跨入口权限路径核对；下一步通过同来源两规则差异授权和
一次带 request ID 的真实 LF 对账验证。JSON／ERP／MES／OA、任意维度和其他库共享查询尚未实现。
