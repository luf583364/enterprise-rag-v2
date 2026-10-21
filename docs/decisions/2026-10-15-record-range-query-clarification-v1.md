# 牌号订单明细的时间澄清与受控执行 v1

状态：负责人于 2026-10-15 在本会话接受调查建议并授权彻底修复；确认按订单/销售日期筛选，资料缺该日期字段时明确提示。本文记录既有五层边界内的合同补全，不批准发布切流。

## 决定

1. `business.order.lookup` 保持记录查询语义。完整 RD 单笔查询沿用现有标识要求；按牌号查询订单/销售明细保留确定性牌号，并要求明确时间范围。多个输出字段和“销售总额/采购总额”列名不单独构成分析 Goal。
2. 缺时间使用现有 actor/session/version 绑定的 pending 澄清；回复只补充缺项，保留原需求、牌号、字段及其它 Goal 的约束。时间 guard 只产出缺项，不改写路由。过期、越权、版本变化及含糊回复继续关闭。
3. 来源在首次授权中通过既有注册查询目录和 source binding 确定；文件和数据库不能在失败后互换。文件使用原发布快照、实时访问验证和逐 Goal scope；不得降级为无授权向量查询。
4. 时间口径为订单/销售日期，不能替换为交期、装船日期、文档日期、文件名日期或默认今天。文件缺明确订单/销售日期列，或同一行日期不可解析/冲突，返回明确缺少字段/无法筛选；不返回无时间筛选的记录冒充结果。
5. 文件记录仍是文档 Evidence，保留文件、行、发布版本和 Citation 身份；不转换成数据库 provenance。Analysis 仅从已准入 Evidence 验证行、列、单位和条件，Delivery 仅呈现其核验结果。
6. 数据库只执行已注册、已批准、只读且能表达牌号与时间条件的模板；缺目录或字段映射时返回能力不足，不编造 SQL/物理字段。
7. 范围判断复用共享 `DbSlots.is_record_range`，包括不含“订单”二字的销售明细/流水、成交记录表达；旧 `DbSlots.query_type` 保持不变。除第11条已批准的受管原始订单月份规则外，月份/季度缺年份时要求完整范围，只有年份的回复不得把原月份扩成全年；与时间解析器共用月份语法。
8. 部分时间的保存和补全由共享的 `time_scope/time_range` 缺项决定，不按 `record_query_type` 分支；订单与分析 Goal 使用同一规则。裸月份续答（如“7月份”“七月”）缺年份时，复用加密 pending 当前 Goal 的既有 `standalone_query` 补充区保存月份，明确追问年份。仅后续明确年份与该月份合并，再由同一时间解析器解析；月份更正替换上一部分，完整年月按本次回复解析。原文中自行写入的补充标记不得作为服务器保存的月份，其他 Goal 的年份不参与补全。复杂/含糊时间仍要求完整范围，不默认当前年，不扩大原澄清次数上限。没有新增 DTO/SSE 字段、存储或模型调用。
9. 正式 API 在 `ChatModelSources.select_history` 之前已具有 QueryEnvelope 与 typed continuation。
   启用本旗时复用既有 QR 预检钩子 `prepare_subject_reply`，先确认 V2 槽位 pending 的令牌、
   actor/session/身份/运行版本，再返回无历史 QueryPlan。已验证的槽位回复不再调用通用
   `requires_history` 或二次上下文改写；原目标由既有加密续接恢复。该预检不消耗/轮换令牌，
   不生成授权 Grant；正式 Route 仍完整重验并重新授权。原主体预检保持兼容，普通无续接问题仍
   使用原历史依赖策略，不降低置信度阈值、不将无效模型判断视为不依赖历史。
10. 系统性验收须覆盖不同目标类型和不同槽位，而非仅替换牌号：订单/分析的分轮时间补全、非日期
    订单号续答、历史模型不可用、其它目标条件不变、令牌/身份/版本失效及关闭回退。日期口径属于
    已确认业务规则，不能为了让样例返回结果而改动；具备路由续接不代表数据源具备实际查询能力。
11. 2026-10-19 按[销售闭环执行计划](../plans/2026-10-19-sales-agent-execution-and-acceptance.md)第1.2/7节修订：仅在原始订单范围工具已注册、源绑定和 `ORDERDATE` 日期角色成立时，无年份的单月使用该请求权威收到时间与时区对应的当地年份。首问和补充回复使用同一确定性解析；不使用文件日期或快照截止年，不覆盖用户明确年份。第8条的追年规则仍适用于未注册/关闭范围能力、分析和未确认日期口径的文件；此例外不授予来源/字段权限，不改变范围上限或澄清预算。

## 扩展点与回退

所属既有 `business.order.lookup` Goal、`knowledge_search` / `business_lookup` Execution 扩展点。复用现有超时、调用预算、取消、审计、trace、ScopeGrant、Evidence 验证与 Delivery；不引入第二条编排。新增默认关闭的 `FF_V2_RECORD_RANGE_LOOKUP_V1` 仅控制本次范围查询扩展，不能绕过数据控制。关闭后恢复开工时逐 Goal 完整 RD 的行为；配置变更需重启 API。

## 既有合同的条件扩展

- Query Routing：`UnderstandingCandidateV2` 的原片段仍为确定性解析依据。`ResolvedGoalsV1` / `RoutePlanV3` 对启用开关的牌号记录实例要求 `time_scope`；使用既有 `slot:time_scope` 指纹、原文封存和 pending V2 续接。模型 standalone 不能删掉原片段中的输出字段。完整 RD 单笔查询不增加必填日期。
- Execution：仍使用 `GoalExecutionResolutionV1`、原 DAG/调度器和 `GoalToolResultV1`。文件实例必须具有同一 Goal 的 `business_lookup` 与 `knowledge_search` 双授权、已授权 KB 和源发布绑定；不可因顶层 Grant 含有这些能力而借用其它 Goal 的权限。`GoalKnowledgeSearchTool` 接收逐 Goal 的确定性时间，不向文档元数据日期过滤器传它，检索后调用共享 `filter_record_rows` 精确筛选原行。保留原 SourceVersion、Lineage 和 membership receipt。失败只产固定 `RECORD_*` 原因码，无原始行载荷。
- Evidence：仍用文档准入上下文、准入 gate、governance 与 Evidence View。文件记录不变成数据库结果。资料的更新时间未知与行内订单日期不同：前者保留明确限制，后者缺失/非法则 Execution 已拒绝。其余权限、源、版本、行/字段政策、引用和准入检查保持强制。
- Analysis：`GoalAnalysisEntryV1` 只接受 required evidence kind 为 `governed_document` 的订单 Goal。`AnalysisDirectiveService` 必须将传入时间和 Route 的 slot 指纹闭合，再经既有 `AnalysisDirective.time_scope` 传递。Analysis 在已准入 Evidence 上重新核对原行、条件和完整列投影，每行形成一个 `VerifiedClaimV2`；不读取数据库、不再调用模型、不做未请求的统计。预算不足整体拒绝本 Goal，不截断后声称完成。
- Delivery：复用 `GoalDeliveryEntryV1` / 原 Citation catalog，展示核验过的字段、单位和值及原引用；同时明确检索覆盖有限、资料更新时间未核实。没有新增公开 SSE/DTO 字段，无前端引用重映射。

现有数据库 `GoalDatabaseQueryAccess` 仅支持已注册的完整 RD 模板，尚不能证明牌号与订单日期联合过滤。因此本次明确返回 `RECORD_DATABASE_RANGE_UNAVAILABLE`，不把该接口当作已具备范围查询能力，不回退换源。未来批准新 DB 模板须另行补齐 catalog/映射和验收，不能仅删除此守卫。

## 配置与验收

真实登录请求随后暴露 `MULTI_GOAL_CANDIDATE_INVALID`，发生于缺项解析之前。启用本旗时，复用已有的一次候选修正窗口处理该格式拒绝；反馈固定字段路径、错误类型，以及 Literal 校验器由合同生成的允许值，要求同一模型按原输入和完整合同重新输出。其它校验 context 和模型原值不进入诊断；待修正文本仍只交给同一授权模型。提示词区分顶层 `desired_output`（整体目的）与 Goal `output_intent`（列表等输出要求），不将列表/表格增加为顶层枚举，也不自动将非法值转换为可执行目的。所有替换候选仍由同一解析器、原文覆盖检查和确定性 resolver 验证，最多一次、不增设第二轮、不能修正语义不确定/权限/业务绑定失败。正常请求不增模型调用；原 `PurposeModelProxy` 每次授权和预算继续生效。`routing.candidate_validation` 在原 observability 开关内仅记录长度、形状和固定校验项，不保存正文。

`FF_V2_RECORD_RANGE_LOOKUP_V1` 在 `FeatureFlags`、`.env.example` 与 example YAML 默认 false；本地 `.env` 与 local YAML 为 true。依赖现有 multi-goal route entry/execution、pending state 和 automatic record source binding；其传递依赖、独立续接密钥和授权快照仍必须满足。模型工厂、路由、计划校验、执行适配器和 Analysis 的真实边界均读取该开关。API 重启后生效；关闭并重启恢复逐 Goal 完整 RD 的原行为，保留所有数据和密钥。

使用多个牌号/字段组合的合成回归、真实生产组件的双轮续接与 Chat/SSE 测试，区分工具执行、Evidence 准入、核验交付和真实资料验收。过程、结果与剩余限制见[实施报告](../reports/2026-10-15-record-range-query-repair.md)。不修改冻结评测或自动晋升 pending bad-case。
