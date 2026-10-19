# 企业 Agent 销售闭环优化与验收执行计划

**日期：** 2026-10-19（Asia/Shanghai）  
**状态：** 首批0/9A及离线准备已实施，两处局部缺陷已修复；负责人选择本批只做技术验收。独立销售报告查看页按追加决定实施，真实业务与后续阶段未验。  
**目标：** 先让销售人员在明确授权下，通过连续对话查询正确的数据、理解缺项、核对分析和报告，再建设同口径销售 BI。  
**架构：** 沿用 Query Routing → Execution → Evidence → Analysis → Delivery。结构化数据和知识文档分别处理，共用身份、资源授权、实体/来源绑定与版本；前端消费既有交付合同。  

**最新范围承接：** 2026-10-19 多轮讨论后，数据中台/共享 API/销售 BI 的后续实施统一见[综合执行方案](2026-10-19-controlled-data-platform-execution-plan.md)：同后端独立模块、仅现有数据库、LF2024–2025 首个闭环、沿登录、admin 全部已开放查询、前端可选规则与配置权限。本计划保留已有销售 Agent 修复及历史验收记录，不将旧报告页/免登录静态预览视为新目标完成。
**技术：** 现有 Python/FastAPI/Pydantic/SQLAlchemy、Vue/TypeScript/Pinia、Electron 开发壳与 pytest/Vitest/Playwright；本计划不要求新增依赖。  
**执行分工：** Codex 做合同内局部修复；Claude Code/合同负责人定稿 DTO、跨层接口、迁移与新模块边界；负责人确认业务语义、关键补丁及阶段门禁。计划不是新合同、新字段映射、切流或上线批准。

## 1. 依据、范围与完成定义

依据：[修订总报告](../reports/2026-10-19-enterprise-agent-capability-comparison.md)、[本地事实清单](../reports/2026-10-19-local-agent-capability-inventory.md)、[AGENTS](../../AGENTS.md)、[五层 ADR](../decisions/2026-07-26-five-layer-runtime-delivery-boundary-v1.md)。上游机制以总报告固定快照为准，不因本计划再次追逐 nightly 或移植完整框架。

本计划保持总报告第 **0–9** 项编号。每项先验证已有实现；只有复现缺陷才修改，不能把“待真实验收”改写成“尚未开发”。新增业务 BI、第二来源和跨层 Evidence 扩展另列设计门槛。

首版范围：只读资料/业务查询、解释、描述分析、报告及最小销售看板。保留闲聊、专业知识、RD 单笔订单和复杂多目标的现有行为。ERP/MES/OA 写回、审批、自动外发消息、通用电脑控制、动态插件市场、独立记忆、第二条编排链均不进入本次首版。

“完成”必须同时说明：当前实现和调用方、实际运行配置、技术检查结果、真实业务验证结果、未验证条件。实现存在、开关为 true、单测通过或浏览器使用模拟 API，均不能单独宣称业务闭环通过。

### 1.1 承接已有工作，不重复建设

| 已有依据 | 本计划如何承接 |
| --- | --- |
| [订单范围 ADR](../decisions/2026-10-17-governed-order-range-parameters-v1.md) 与 [内部合同](../api/governed_order_range_v1.md)已批准 | 验证真实接线、目录、授权和数据；不重新申请已批准差异，不从零写范围查询 |
| QueryPlan、确定性槽位、澄清续接、预算、Delta、partial 已有实现 | 第0/3/4项复测；不预先合并模型调用或重写 Router/Executor |
| [交付与认证计划](2026-10-16-internal-agent-delivery-and-auth-hardening.md)、[可用性首批计划](2026-10-16-agent-usability-batch1.md) | 第5/7项引用现有任务与测试，已有成功记录仅作历史背景；避开共享工作区其他任务修改 |
| [Evidence 完整性/阅读视图 ADR](../decisions/2026-10-17-evidence-completeness-and-reading-view-v1.md)仍为 PROPOSED | 第4A验收合同内行为；第4B只整理差异和实验，批准前不接线、不激活 |
| Web主动截图入口移除，桌面native/bridge仍在 | 第7项先验附件/交互；主动截图是否恢复单独由产品决定，不顺手开放屏幕能力 |

### 1.2 已确认业务事实与待确认部分

- 产品名称与产品 ID/编码/SKU 是不同选择器。当前范围合同只支持已确认的产品名称精确匹配，不给 T03 写特例。
- 原始源已确认 `OR_ORDER.ORDERID = OR_ORDERPRODUCT.ORDERID`；日期角色为销售订单日期 `OR_ORDER.ORDERDATE`。订单总额在头表，销售数量/单价在明细；订单总额可能含其他产品，不能当 T03 明细金额或逐行重复求和。
- 成交方式、采购单价/总额、交期仍缺已确认映射；单位、币种、源更新时间未确认。不得用订单类型、成本候选、应付款或订单日期冒充这些含义。
- 缺时间须补充；用户只说“7月份”时，沿已确认的当年规则，使用请求权威时间和时区解析，不使用文件名日期。**月份解析不创造业务日期口径**：已绑定订单范围合同使用 ORDERDATE，Excel或其他来源没有已确认口径时仍需澄清。
- “T03 原始数据7行、验收表0行”来自历史线索，不是当前查询结果、通过条件或硬编码常量。2026年7月无数据可能是正确结果，不能换年份或跨源凑答案。
- 报告的新进程探针得到 validation_snapshot、空目录、范围工具未注册。它不是运行中 API 的证明，第0项必须重新核实。

## 2. 工作顺序和依赖

| 批次 | 工作包 | 开始条件 | 可验收交付物 | 进入下一批的条件 |
| --- | --- | --- | --- | --- |
| A：先定位真实路径 | 0、9A | 当前仓库、已有测试访问方式可核对 | 工作区/运行基线、完整调用链、阻塞分类、测试清单 | 能解释请求在哪层停止；不能只凭配置文件认定生产状态 |
| B：数据和权限就绪 | 1、2；3/4A的离线复现可先做 | A基线明确；真实数据只用已授权测试范围 | 字段与粒度核对表、目录/档案候选、权限预期与验证记录 | 来源/字段/日期/授权已确认；运行准入可证，不绕过拒绝 |
| C：真实销售问答闭环 | 3、4A、7必要交互；9A持续 | B前提就绪、合同内复现已完成 | T03及变体端到端结果、缺项/空集/拒绝/故障证据、UI验证 | 查询正确，缺项清楚，引用对应，关键隔离与失败门禁通过 |
| D：分析与报告 | 5、9B | C通过；已有指标语义和充分数据 | 同口径对账、回答/导出一致、失败与撤权验证 | 指标和粒度一致，正式试用所需恢复/容量/隐私检查通过 |
| E：最小销售 BI | 6 | D业务口径成立；BI合同与范围审查完成 | 受管数据绑定、保存/刷新/过期状态及权限一致看板 | 与同口径Agent/报告对账，无旁路查询或授权扩大 |
| F：第二种来源 | 8 | 第一来源闭环稳定；具体源与对象已选定 | 一个只读业务对象接入与质量/版本验证 | 不以“能返回JSON”代替业务接入验收 |

9A贯穿所有批次；9B是扩大真实试用前门禁，不等到第8项之后才处理。4B可独立做设计，不能阻塞已获准的4A，也不能在未审查时成为5/6的隐藏依赖。

不依赖缺失条件的源码核对、合成案例和局部修复可以继续；这不代表受阻业务阶段通过。任何关键失败都留在当前批次，不靠扩大权限、换源、删断言或调整冻结标签推进。此处批次不是仓库 P0→P5 的替代门禁。

## 3. 共用执行方式

每个工作包拆成可审阅的小任务，按以下顺序推进：

1. 读取最新工作区差异、合同和实际调用方；登记问题、样本范围、已有实现及未知项。
2. 用已有 bad-case 流程登记脱敏失败及同类变体；不修改冻结评测集、不生成已审核标签。
3. 复现并保留输入/预期/实际/原因。确定性共享逻辑有缺陷时补一项真正覆盖根因的测试，确认修前失败；不能只为低风险样式变动增加镜像测试。
4. 说明最小补丁、受影响调用方和回退，然后修共享根因。已满足要求的部分只验收，不重写。
5. 跑定向检查，再跑受影响门禁；真实会话另列结果，不能用模拟替代。
6. 汇总修改、失败/跳过、业务证据和剩余风险。小批次通常单模块约300–500行；跨层必要的一致修改一起审查，不能为凑行数拆坏合同。

计划制定阶段仅生成此文档，后续已由负责人明确要求开始实施并使用子智能体。执行时保留他人修改；需要回退只回退本批明确变更，不做工作区整体 reset。提交、部署、切流、激活索引、删除数据不由此计划自动授权。

## 4. 第0项：运行基线与真实链路

**性质/责任：** 只读核对；Codex。**依赖：** 无。**对照：** L09/L13–L25/L49/L51/L74。

**现有入口：** `apps/desktop/src/main.mjs`、`start-dev.ps1`、`apps/api/app/main.py`、`apps/api/app/core/app_config.py`、`apps/api/app/application/container.py`、`runtime_snapshot_provider.py`、`chat_service.py`、`current_orchestration_runtime.py`；`apps/api/app/domain/db/catalog.py`、`order_range_catalog.py`。

**动作：**

1. 记录 HEAD、相关未提交差异和文件摘要，不把 HEAD 当整个工作区版本；列出与其他任务重叠的文件。
2. 沿桌面启动定位当前 API/前端进程、入口、版本、已加载 profile/catalog/release、工具注册与 worker 状态。优先复用已有只读诊断/trace；无法读取实际值就记未知，不新建公共配置泄露端点。
3. 对照按实际 dotenv 顺序的新进程探针；记录不一致原因。仅报安全元数据、计数、布尔值和版本，不输出连接串、凭据、客户正文。
4. 在授权测试身份和外发许可成立后，默认自动选源复测原 T03 问题及一条 RD 单笔对照。截图指向的知识库只用于结果核对，不注入选库提示或后台指定。
5. 记录每阶段起止、路由理由、Goal数、源/文档数量、候选/重排/上下文量、模型用途/次数、预算、终态和公开原因。缺失项明确未测量；E2E与嵌套span分开，不先判重排最慢。
6. 给出首个失败点及分支：缺条件、未注册、无权、源不可达、空集、数据质量拒绝、证据不足、模型/系统错误。测试访问不足时仍完成离线链路图与缺口表。

**交付：** 本计划第14节记录一个基线条目，原始安全产物沿现有日志目录保存；可解释从 Query 到 Delivery 的实际调用，不新增独立监控系统。

**完成/回退：** 全部关键未知显式标记，不能把未知写“正常”；本项无运行修改，无回退操作。若必须增加观测字段，另给合同内最小补丁；跨DTO则按共用门禁处理。

## 5. 第1项：字段、数据档案、查询目录与粒度

**性质/责任：** 既有合同内配置候选/修复；业务语义由负责人确认。**依赖：** 0；不重复确认1.2节已批准事实。

**现有落点：** `docs/api/governed_order_range_v1.md`、对应10/17 ADR；`apps/api/app/domain/db/order_range_catalog.py`、`order_range_query.py`、`order_range_result.py`、`sql_builder.py`；`apps/api/app/application/goal_database_query_access.py`、`db_service.py`；`apps/api/app/domain/analytics/product_identity.py`、`product_knowledge_binding.py`。配置候选从第0项确认的生效目录进入，不能默认某份YAML在用。

**动作：**

1. 用现有字段证据制作请求逻辑字段→物理字段→表/粒度→日期/单位/币种→授权→缺失状态的核对表；逐一覆盖牌号、产品标识、日期、成交方式、数量、销售单价/总额、采购单价/总额、交期。
2. 在已授权只读范围核对实际 schema、绑定、键唯一性、父子关联、日期完整性与样本；默认不扫全库、不把客户数据复制到普通文档。只确认仍缺的业务含义。
3. 比较 validation_snapshot 与原始源档案的目录/源/版本前提。形成具体候选和diff、验证步骤及恢复旧配置方法；不因为工具未注册而直接切全局profile或给宽权限。
4. 覆盖产品名与ID/SKU不同、单订单多产品、重复明细键、孤儿关联、缺日期、空结果以及100/101条边界。禁止把只取回的明细数当全量。
5. 有真实确定性缺陷才修改构造/编译/适配；字段缺失可保留，不用SQL新增JOIN猜出采购口径。现有 row_filters/role_fields 不被范围合同接受时明确不可用，不删除策略使其注册。

**现有测试：** `apps/api/app/tests/test_governed_order_range_lookup.py`、`test_order_range_admin_catalog.py`、`test_analytics_source_binding_registry.py`、`test_analytics_data_profile_registry.py`。

**交付/完成：** 可审阅字段/粒度表、运行目录候选及质量记录；每个字段有依据或明确缺失，不要求通过臆造实现“字段全有”。变更生效须使用已有发布/配置程序及获准范围。

**回退/停止：** 恢复本批配置版本及关联快照；数据档案、源、角色或版本不符时停止该路径。关闭范围开关恢复“范围不可用”，不是自动改查RD/其他库。

## 6. 第2项：职责权限与撤权闭环

**性质/责任：** 现有控制验收/修复；新策略语义由负责人审查。**依赖：** 0；真实查询依赖1；可先做合成身份测试。

**现有落点：** `apps/api/app/application/resource_authorization_runtime_service.py`、`authorized_scope_service.py`、`database_query_access.py`、`goal_database_query_access.py`；`apps/api/app/api/network_grants.py`、`reportExport`对应既有服务与路由、`apps/web/src/api/authorization.ts`。共享调用方覆盖聊天、业务API、详情、引用、报告、下载和后台作业。

**动作：**

1. 使用现有授权测试身份/夹具确定销售员工、销售主管、明确成本授权者、无资源权限者的预期矩阵；名称不自动代表实际权力。不在生产造账号或授予范围。
2. 对同一数据版本执行相同查询，检查源、行、字段、金额脱敏及错误提示，确认“选资源”不产生授权。
3. 在隔离夹具/可恢复测试环境模拟撤权、过期、停用；分别检查执行前/后、Evidence前/后、续问、重试、导出、缓存读取、定时任务与既有分享入口。不存在的入口标不适用，不新建分享功能。
4. 明确实际撤权保证和不可撤回边界：已经合法交付到用户本地的数据不能凭服务器撤权收回；不能据此放过后续读取。
5. 对失败策略/缺失绑定做fail-closed验证；禁止通过UI隐藏字段代替后端授权，提示也不泄漏无权来源/字段存在性。

**现有测试：** `test_api_boundary_authorization_p0.py`、`test_enterprise_resource_authorization.py`、`test_resource_authorization_runtime_cutover.py`、`test_execution_scope_binding_v1.py`、`test_delta_replan_scope_v1.py`、`test_report_access_and_preview.py`（均在 `apps/api/app/tests/`）。

**交付/完成：** 身份×路径×读写阶段矩阵与拒绝/通过证据。安全边界的任何失败阻断相应真实试用；既有冻结阈值不能为推进而降低。

**回退：** 只撤本批实现或候选配置；不回退为更宽授权、不关闭数据控制开关。无法安全保留旧路径时保持明确不可用。

## 7. 第3项：T03 连续对话与自动选源

**性质/责任：** Query/Routing合同内修复；Codex。**依赖：** 离线依赖0，真实验收依赖1/2。

**现有落点：** `apps/api/app/domain/context/agent.py`、`query_plan.py`、`rewriter.py`、`apps/api/app/domain/db/slots.py`、`order_range_query.py`；`apps/api/app/application/route_plan_service.py`、`route_clarification_service.py`、`goal_routing_service.py`、`multi_goal_execution_plan_compiler.py`、`goal_execution_resolver.py`。

**动作：**

1. 原问题不带日期→定向澄清→“看7月份”→带已确认产品和全部请求字段继续；固定请求时间验证当年范围与排他结束日期，不硬编码2026。另测跨年、完整日期、不可消解日期与不同牌号。
2. 用真实Plan证明新时间/主体覆盖对应旧值，其余适用条件保留；“这个答案不对”核对原问、“我说的是另一家公司”替换主体、“不是母公司，是子公司”无法唯一确认时澄清。
3. 默认授权选源分别验知识记录文件和原始库路径；记录实际选择依据。未绑定的Excel日期角色、资料不足、无权限、工具不可用和模型失败分别处理，不靠猜源补齐。
4. 验年份不变牌号、RD优先规则保留、pass_through不改变原意、历史尾部条件/结构化条件不丢、多Goal不串条件。有效RD与产品范围两种选择器按当前合同处理，不统一强制索取RD。
5. 逐用途记录历史依赖判断、主体回复分类、实际改写、语义理解、格式修正；本批不以耗时或名称删除必要调用。
6. 仅修复复现的共享根因，检查单/多目标、Web/桌面/API及历史恢复调用方；不增加隐式模型调用、无限重试或独立记忆。

**现有测试：** `test_query_router_fidelity.py`、`test_short_slot_followup.py`、`test_relative_time_v1.py`、`test_multi_goal_slot_continuation.py`、`test_multi_goal_slot_isolation.py`、`test_route_model_failure_policy.py`、`test_database_routing_delivery_integration.py`（`apps/api/app/tests/`）；冻结路由门禁见第12节。

**完成：** T03及跨产品/跨年份/连续两次主体切换均能恢复原目标；空集可作为正确终态，不以“必须查到7条”为通过标准。每次失败有准确原因，权限和原意不退化。

**回退：** 撤回本批局部补丁/已有开关；保留原授权和明确澄清/拒绝。不得恢复已知错误年份regex或将失败统一退回上一问题。

## 8. 第4项：Evidence 完整性和阅读负担

**4A：已有合同内验收与修复。责任：** Codex；依赖0，真实证据依赖1–3。  
**现有落点：** `apps/api/app/application/goal_business_evidence.py`、`evidence_assembler.py`、`goal_analysis_handoff.py`、`execution_evidence_orchestrator.py`；`apps/api/app/domain/evidence/goal_business_records.py`、`normalizers.py`；`apps/api/app/domain/agent_run/goal_business_analysis.py`、`goal_business_delivery.py`；`apps/api/app/domain/db/order_range_result.py`。

1. 从已有夹具形成有采购缺项、授权空集、普通载荷截断、范围超限、坏引用/版本、数据质量失败的输入，确认每一类适用合同。
2. **分路径验预期：** 允许partial的旧记录载荷保留获准事实并显示限制；当前范围合同101条溢出、计数不符或坏关联拒绝整批，不能悄悄改成partial；工具报错不得降格成普通缺字段。
3. 无缺项标记不等于完整；历史结果缺证明按合同保留unknown。AggregateMetric已有缺失原因与业务逐字段新设计分开。
4. 保留单一Evidence/Citation身份、来源/版本/权限证明；不把原始行、内部策略和凭据下发到用户DTO。依赖完整全集的报告保持阻塞，不能对截断片段算“全量总计”。
5. 复用现有Delta检查具体缺项和进展；重复有效证据无新增时停止，检查服务异常和明确不足分开。预算/次数不提高、不添加另一套研究循环。

**现有测试：** `test_goal_business_evidence_completeness.py`、`test_goal_partial_delivery_v3.py`、`test_goal_catalog_partial_delivery.py`、`test_governed_order_range_lookup.py`、`test_execution_evidence_replay_safety_v1.py`（`apps/api/app/tests/`），以及执行/证据冻结门禁。

**4B：可选、待审合同增量。责任：** 合同负责人先定稿，Codex后适配。

- 复用10/17 Evidence ADR，不另起一个重叠提案；明确集合完整性、字段原因、阅读视图三个增量各自必要性及旧版本兼容。
- 先量实际块/模型输入长度、日期/否定/变更/表头丢失风险及阶段耗时；人工验证原文跨度和版本。不得只改前端折叠就声称模型成本下降。
- 若现有结构化条件和输入预算已经足够，结束实验、不新增模块。需要自动摘录时，提交生成/核验一致消费、失败回退完整获准文本的具体设计及对比案例。
- 未获相应合同批准不增加DTO/开关、不接线、不重建或激活索引。若确需分块实验，候选索引、同样本对比与恢复旧release独立安排。

**交付/完成：** 4A形成输入→Evidence→Analysis→Delivery的状态/引用对应记录；4B只交具体差异与实验结论。回退恢复原版本及获准文本，不丢失原已知限制或核验。

## 9. 第5项：分析、报告和可核对的结果

**性质/责任：** 已有分析/交付合同内修复；新指标/合同负责人审查。**依赖：** 1–4A；不强依赖4B。

**现有落点：** `apps/api/app/domain/analytics/statistical.py`、`presentation.py`、`source_binding.py`；`apps/api/app/application/goal_document_analysis.py`、`claim_verifier_v2.py`、`goal_delivery_projection.py`、`goal_composite_delivery_projection.py`；`apps/api/app/domain/agent_run/goal_business_delivery.py`；`apps/web/src/components/delivery/AnswerViewRenderer.vue`、`DeliveryChartBlock.vue`及现有报告导出服务。

1. 先选已有、语义已确认的指标与报告，不在订单明细展示路径临时增加聚合。固定同一授权用户、日期角色、业务状态、数据版本、粒度、单位/币种作为对账基准。
2. 分别核对明细、已有KPI/趋势、回答、报告预览和支持的导出格式；null不是0，未知单位不填，订单头不重复求和，采购缺失不从销售推算。
3. 事实、获准计算、推断、建议分开；实质数字/结论可回到证据或计算ID。缺少全集证明的任务不输出伪完整汇总。
4. Goal现有确定性Markdown投影和已有AnswerView分别验收，不为了统一外观伪造Analysis DTO；实时、刷新、复制、导出保持同义且保留限制/引用。
5. 验无权限、过期快照、坏引用、导出失败及定时报表当前接收权限；不存在或未启用的格式/worker明确记录，不启动后台自动发消息。

**现有测试：** `test_analytics_statistics.py`、`test_analytics_query_builder.py`、`test_report_integrity_isolation.py`、`test_report_access_and_preview.py`、`test_report_delivery_export_v1.py`、`test_goal_report_html_artifact.py`、`test_document_narrative_delivery.py`；前端 `MessageBubble.test.ts`、`stores/chat.delivery-view.test.ts`及报告相关测试；标准/定时报告评测。

**交付/完成：** 一组可复算、经负责人确认口径的对账样本，回答/报告数字、范围、版本一致；技术通过与业务确认分别记录。

**回退：** 恢复本批投影/模板或原已发布版本；不撤事实核验、下载授权和原限制。新指标语义未定时保留查询，不强行输出分析。

## 10. 第6–9项：后续能力与贯穿门禁

### 第6项：最小销售 BI

**性质/责任/依赖：** 新能力；第5项口径成立后，由负责人选定指标、筛选和使用者，合同负责人设计，Codex按合同实现。

2026-10-19追加展示位置决定：保留`http://127.0.0.1:8765/#dashboard`现有贸易BI，只增加“企业销售BI”新标签入口；独立页位于企业系统`/sales-bi`，沿原登录与`report.read`授权。首版复用正式销售报告版本及后端HTML交付，不添加指标/查询/保存合同、不搬数据到8765；该只读查看入口不替代下列完整BI与Agent/报告同口径的阶段验收。

同日负责人进一步确认：开发验证阶段先免登录展示**已有销售快照**，明确来源与期间。8765入口改指向独立静态开发预览`http://127.0.0.1:5173/development-sales/index.html`；该页只发布已校验的LF_CESHI历史对账报告展示文件，不调用业务API、不读取实时数据库、不生成新指标，也不移除企业API的登录与授权。原`/sales-bi`仍保留受保护报告消费者。后续正式交互按“用户登录Agent平台→平台解析当前权限→Execution调用数据中台API→Evidence/Analysis/Delivery交付”实施；中台API接入与真实权限对账仍待后续合同与验收，不能把本次静态页当作已接入。

**同日最新纠正与已确认方向（优先于上面两段的产品目标）：** 负责人要求的是企业 Agent 与 BI 共用受控数据服务，不是报告查看页，也不是在 BI 内另建聊天。中台未来接入 JSON API、关系库、ERP、MES及可能的 OA；非结构化文档保留知识库路径。部署选择为**同一后端中的独立数据服务模块**；本批选择**LF2024–2025 既有受控源，沿用登录权限**，不再以免登录历史快照作为动态查询验收来源。已交付的静态页面保留其历史事实，不能记为本目标完成。复用调查及候选结构化入口合同见[企业数据服务边界](../decisions/2026-10-19-enterprise-data-service-boundary-v1.md)；共享查询 HTTP/Agent 接线和新 BI 尚未实现，仍按下列合同与验收步骤推进。

1. 从 `apps/api/app/domain/analytics/` 的既有指标/查询和 `apps/web/src/components/delivery/` 图表表格复用；工作台概览、定时报表不当作已有业务BI。
2. 首版只做一个固定销售看板，建议少量已确认KPI、一张趋势图和明细；具体指标不得先假定“销售额/利润”已有可用定义。保存筛选/布局，提供明确刷新与截止时间/失败状态；自动刷新频率待容量基线确认。
3. 在 `docs/decisions/`、`docs/api/` 定稿独立消费者/结果保存的接口、身份/指标版本/数据截止/权限绑定、存储和回退。新文件清单在这一步生成，不先凭空创建一套 dashboard 服务骨架。
4. 数据请求复用受管查询和语义服务，前端不自行写SQL、推算口径；保存或分享看板不授予底层数据权限，首版不做通用搭建器。
5. 按新能力开关/版本/迁移规则实施，验证保存→重开→刷新→撤权、过期/失败、与Agent/报告同条件对账。

**交付：** 已审最小合同、代码/迁移/测试、可运行看板。**回退：** 关闭真实运行边界并保留原查询/报告；不删已保存定义，数据库回退遵循迁移方案。

### 第7项：必要交互和失败恢复

**性质/责任/依赖：** 合同内前端修复，Codex；从第0项后可验，业务状态依赖3–5。

**文件：** `apps/web/src/components/dialogue/DialogueComposer.vue`、`MessageBubble.vue`、`ExecutionTaskProgress.vue`、`ThinkingOrb.vue`、`components/ui/AppActionMenu.vue`、`stores/chat.ts`、`stores/dialogue.ts`、`utils/sseParser.ts`；桌面相关需求才触及 `apps/desktop/src/preload.cjs`、`src/desktop/screen-capture.mjs`。

1. 验附件在上、编辑在下，上传/处理中/失败/可发送状态明确，失败不丢草稿；输入与消息区对齐，目录默认关闭。优先沿现有实现，非再次整体改版。
2. 活动请求复用原思考动效与秒计时；完成/失败/取消/澄清等待停止，历史静态。终态来自既有合同，SSE done不代表业务成功。
3. 测切换会话、断流重连、取消、迟到事件和页内队列；不串请求、不重复发送、不隐式重试。无持久后台恢复能力时如实提示。
4. PC目标分辨率1440/1920及用户高分屏、键盘、焦点、减少动效、长表滚动验收；不扩大成手机重设计或整站WCAG认证。
5. 主动截图恢复列可选项：先确认产品决定，再复用已有受限桥验证选择/取消、可信来源、预览/粘贴及许可；不加 Agent 全屏控制。

**测试/完成：** `DialogueComposer.test.ts`、`MessageBubble.test.ts`、`ExecutionTaskProgress.test.ts`、`stores/chat.delivery-view.test.ts`、`views/DialogueView.lifecycle.test.ts`及 `apps/web/e2e/chat.spec.ts`。历史截图断言失败先判断产品预期，不能直接删除让套件变绿；模拟UI和真实桌面分别记录。

**回退：** 只撤对应组件/样式/状态补丁，保留原数据控制、键盘与减少动效能力。

### 第8项：第二来源小试点

**性质/责任/依赖：** 第一个销售闭环通过后，有实际使用者和具体对象才设计；不预选ERP/MES/OA厂商或假定通用ETL必需。

1. 负责人选择一个只读对象及接收范围，确认其JSON/API/数据库接口、稳定主键、日期、更新/删除语义、限流与数据许可。
2. 核对 `apps/api/app/infrastructure/db/factory.py`、`domain/analytics/source_binding.py`、`product_identity.py`、`product_knowledge_binding.py`、`application/agent_tools.py`、`container.py` 的既有扩展点；新连接器挂一个Execution入口，不创建第二条Agent链。
3. 先用合成/脱敏样本定稿schema→逻辑字段→质量→版本→权限合同；再实现最小适配。只有快照、负载、历史或关联需求证明有必要时才增加同步/建仓；游标、去重、修正/删除与重跑策略须明确。
4. 验schema漂移、重复/乱序、源故障、撤权、截止时间、跨来源同名主体不误合并；知识增强只走已审核实体绑定。

**交付/回退：** 一个业务对象的可验收接入；禁用该连接器后原销售源仍可用，失败不静默改源。新能力合同和文件清单审查前不创建占位模块。

### 第9项：观测、运行保障与发布门禁

**9A从第0项开始，Codex复用已有控制：** `apps/api/app/infrastructure/observability/`、`application/replay_service.py`、`infrastructure/persistence/sqlite_replay_store.py`、现有trace/bad-case流程。

- 按请求保留安全的版本、阶段、数量、原因与耗时，必要正文仅进入获准受限取证；不把DSH默认日志外发复制到本系统。模型、诊断、遥测分别核对目的地和许可，API key不入日志。
- 每批记录原有失败与新失败、skip/xfail和未运行项；保证路由、安全、引用、输入恢复及相关调用方回归。关键安全用例不以总体通过率抵消。

**9B在扩大真实试用前执行，依赖可恢复的隔离环境：**

1. 复用 `apps/api/app/prepare_database.py`、`application/knowledge_base_retention_service.py`、`cli/knowledge_base_gc.py`、`infrastructure/storage/catalog_chat_attachment_store.py` 和 [KB备份恢复runbook](../runbooks/knowledge_base_backup_recovery_v1.md)。先核对象清单、介质、密钥与恢复步骤，再在隔离副本演练；不生产试删。测恢复后的权限/版本/引用和对账，RPO/RTO目标不当已达标结果。
2. 分别核过期拒读、实际物理清理、索引/缓存/日志/备份保留。collector=None、无调度或无法证明删除时标记未完成；不能新建清理任务后默认开启。
3. 复用既有调度和并发控制测排队、取消释放、超时、源/模型慢响应；请求内预算与页面队列不是全局公平保证。记录样本规模、并发档位、P50/P95、失败率及资源占用，目标待基线和负责人门禁确认；不先增建通用队列平台。
4. 对桌面开发壳、API、前端、模型配置、数据库和索引分别列回退方法；生产安装签名/自动升级是独立缺口，不以重启成功代替。若首批交付只是受控开发环境试用，标清该限制。

**测试：** `test_prepare_database.py`、`test_knowledge_base_retention.py`、`test_restricted_replay_store.py`、`test_replay_access_audit.py`、`test_network_policy.py`、`test_record_lookup_timeouts.py`、`test_analytics_performance_budget.py`（`apps/api/app/tests/`）。真实负载/恢复/出站测试另列，不冒充这些单测已覆盖。

**完成/回退：** 按预定用户和环境达成门禁才扩大试用；新增保障能力也需合同/开关审查。资料外发、物理删除、恢复激活、真实授权变更等动作不得借计划越过既有授权范围。

## 11. 验收场景与工作包对应

对应总报告的12组场景，首轮全部状态为待执行。每组至少留成功或明确不适用依据、拒绝/失败边界，以及实际运行证据。

| ID | 场景 | 主责工作包 | 判定关键点 |
| --- | --- | --- | --- |
| AT01 | T03与月份补充 | 0/1/3 | 自动选源、保留意图、年份与日期角色分别正确；允许经核对的空结果 |
| AT02 | 主体/条件连续替换 | 3 | 新值覆盖对应旧值，否定/反馈不误继承，跨Goal隔离 |
| AT03 | 职责与敏感成本 | 2 | 同资源不同身份正确行/字段范围，不泄漏被拒事实 |
| AT04 | 撤权及后台路径 | 2/5/6/9 | 后续查询、导出、缓存、刷新、任务按合同复核当前权力 |
| AT05 | 缺字段/截断/空集/质量失败 | 1/4A | partial允许路径与范围整批拒绝路径分开，无数据不冒充故障 |
| AT06 | 数量/金额/汇总 | 1/5 | 粒度、单位币种、状态、精度一致；不重复订单头 |
| AT07 | 版本/时效/冲突 | 1/4/5 | 固定来源/版本/引用，未知截止与矛盾显式保留 |
| AT08 | 模型/网络/取消/重启 | 0/3/4/7/9 | 终态正确、预算不扩大、无重复交付/隐式调用 |
| AT09 | Agent/报告/BI同口径 | 5/6 | 同权限/条件/版本数值可对账；BI未实现前该子项不能PASS |
| AT10 | 外发/日志 | 2/9 | 各通道用途/目的地可证、普通日志无正文、密钥不外泄 |
| AT11 | 保留/删除/恢复 | 9B | 过期与擦除分开、隔离恢复核对、目标与实测RPO/RTO分开 |
| AT12 | 负载及可访问性交互 | 7/9B | 并发不串权、取消释放、键盘焦点/动效/长表可用 |

**每个用例的最小记录：** 工作包/案例ID、问题与脱敏数据范围、工作区/版本、实际进程和开关、actor权限版本、source/profile/release、业务预期、实际结果、request/trace引用、检查命令与退出码、通过/失败/阻塞/未运行/不适用理由、回退结果。完整正文与原始行不复制进普通Markdown。

在本计划末尾更新批次结果索引，复用现有专项报告保存细节，不为每次操作新增日报/台账。测试通过但业务未跑时状态写“技术通过，业务未验”，不能勾选整体完成。

## 12. 检查命令与使用条件

下列命令为**执行入口**，实际选择与结果按第14节的批次记录核对。先确认解释器/依赖已存在；不为了运行计划自动安装依赖、启动客户数据写操作或调用付费模型。真实API/桌面沿现有已授权方式，凭据不写入命令/文档。

### 定向后端（工作目录：E:/TraeWorkStation/enterprise-rag-v2/apps/api）

```powershell
.\.venv\Scripts\python.exe -m pytest app/tests/test_governed_order_range_lookup.py app/tests/test_order_range_admin_catalog.py -q
.\.venv\Scripts\python.exe -m pytest app/tests/test_query_router_fidelity.py app/tests/test_short_slot_followup.py app/tests/test_multi_goal_slot_continuation.py app/tests/test_route_model_failure_policy.py -q
.\.venv\Scripts\python.exe -m pytest app/tests/test_goal_business_evidence_completeness.py app/tests/test_goal_partial_delivery_v3.py app/tests/test_execution_evidence_replay_safety_v1.py -q
.\.venv\Scripts\python.exe -m pytest app/tests/test_api_boundary_authorization_p0.py app/tests/test_resource_authorization_runtime_cutover.py app/tests/test_delta_replan_scope_v1.py app/tests/test_report_access_and_preview.py -q
```

按实际受影响包选择对应命令，再补该包列出的相关调用方测试。期望：对应行为通过且无新增失败；收集到0测试、跳过或历史用例文件存在都不算通过。复现缺陷先确认修前失败，不预设一定存在缺陷。

### 受影响冻结门禁（工作目录：E:/TraeWorkStation/enterprise-rag-v2）

```powershell
.\apps\api\.venv\Scripts\python.exe -m pytest tests/evaluation/test_route_plan_frozen_eval.py tests/evaluation/test_query_understanding_v1.py tests/evaluation/test_multi_goal_routing_v1.py tests/evaluation/test_execution_evidence_frozen_eval.py -q
.\apps\api\.venv\Scripts\python.exe -m pytest tests/evaluation/test_entity_registry_frozen_eval.py tests/evaluation/test_knowledge_base_release_snapshot_acceptance_v1.py tests/evaluation/test_attachment_targeted_retrieval_v1.py -q
.\apps\api\.venv\Scripts\python.exe -m pytest tests/evaluation/test_standard_sales_report_gate.py tests/evaluation/test_recurring_report_gate.py -q
```

冻结阈值、案例和hash沿当前合同，不重写；逐套记录行为覆盖、skip/xfail/失败。`tests/evaluation/README.md`含历史状态，运行前核当前测试代码，不能把只校验案例格式当行为门禁。源/权限/模型不可用导致未跑时如实标记阻塞。

### 前端与桌面

工作目录 `E:/TraeWorkStation/enterprise-rag-v2/apps/web`：

```powershell
npm run test -- src/components/dialogue/DialogueComposer.test.ts src/components/MessageBubble.test.ts src/components/ExecutionTaskProgress.test.ts src/stores/chat.delivery-view.test.ts
npm run test
npm run build
npx --no-install playwright test e2e/chat.spec.ts --project=chromium
```

Playwright配置可能启动本地Vite或复用5173服务，先确认实例对应当前工作区；模拟API套件不代表真实后端。需要真实桌面交互另列浏览器/OS/版本和证据。现有源码修改还需执行项目CI要求的lint，不通过时报告，不批量格式化无关文件。

仅触及桌面时，在 `E:/TraeWorkStation/enterprise-rag-v2/apps/desktop` 执行：

```powershell
npm run test
npm run check
```

### 合并前共用门禁

在 `apps/api` 运行 `.\.venv\Scripts\python.exe -m pytest`；在 `apps/web` 运行全量Vitest/构建；在仓库根运行受影响 `tests/evaluation/`，按AGENTS与现有CI完成其余必需检查。先定向、后全量；无新变化/失败/疑点不反复扩大测试。负责人决定阶段推进与发布，不把本计划写成自动提交脚本。

新DTO/SSE变更必须同步 `apps/api/app/schemas/events.py`、`packages/shared-types/`、`apps/web/src/types/events.ts`、`apps/web/src/utils/sseParser.ts`及回归，不能仅改前后端其中一侧。

新运行能力：typed默认false开关、真实启停边界、根`.env`中文说明及获准本地状态、`.env.example`安全默认false、两份application YAML镜像、开/关/故障/隔离/兼容测试和操作手册必须齐备。开关名待能力定稿时创建；关闭不绕过控制面。收尾列实际值、依赖、重启和回退步骤，秘密不提交。

## 13. 首次执行清单与退出条件

首次执行只启动 **0 + 9A**，同时准备 **1/2/3/4A的已有合同与离线夹具**：

- [x] 记录当前工作区与相关共享文件改动，核对实际桌面/API入口。
- [x] 核对运行profile/catalog/工具注册；未取得运行证据时保持未知。
- [x] 汇总已批准字段、仍缺映射及权限前提，避免再次从零设计。
- [x] 复现T03完整原问，未获准真实调用时先用合成夹具验证对应边界。
- [x] 给出首个真实阻塞和最小补丁/配置候选，而非直接切档案或扩大授权。
- [x] 按已确认根因形成可审阅修复、定向验证和回退说明；没有缺陷就只保留验证记录。

首批退出结果必须是以下一种：**真实闭环通过**；**技术通过但业务条件不足**；**定位到具体缺陷且修复仍在验证**；**需要具体业务语义/合同决定**。不得只输出“测试很多、整体可用”。

执行前不设虚构的工期、性能下降比例或准确率目标。0完成后，按实际问题数、数据条件和负责人审查依赖估算下一批，不用预排日期掩盖阻塞。

## 14. 批次结果索引与理解验收

| 批次 | 当前状态 | 实施/技术/业务证据 | 阻塞或下一步 |
| --- | --- | --- | --- |
| A：0/9A与离线准备 | 技术通过，业务未验；未推进阶段 | [首批实施记录](../reports/2026-10-19-sales-agent-batch-a.md)：在线空目录证据、字段/权限矩阵、月份续接及阅读列修复、定向与冻结门禁 | 负责人选择本批只做技术验收；独立operational配置候选未激活，真实T03/RD/外发未验 |
| 第6项追加只读入口 | 开发快照技术通过，实时业务未验 | 负责人随后确认开发阶段免登录；8765实际入口打开4份已有历史快照，指标/来源/期间可见；正式API鉴权及原受保护页保留，详见首批记录 | 不等于实时BI、中台API接入、保存筛选及Agent/报告/BI真实对账通过 |
| B–F业务阶段 | 未开始/未通过 | 只承接已有合同和必要离线证明，不以单测跨越业务前提 | 按来源/字段/日期/权限及负责人阶段门禁推进 |

本计划解决的是“能力盘点如何转为实际实施和可验证交付”；首批已形成局部修复和技术证明，仍未完成真实销售闭环或新增实时BI。已确认的负责人决定包括只读首版、统一治理、职责授权、销售闭环、必要数据服务、Agent/BI共用口径及独立查看入口；不宣称负责人已掌握实现细节。

计划制定时仅检查文档链接、列出的路径/测试文件与AT01–AT12编号；本次实施已执行的pytest、Vitest、构建与模拟浏览器结果见批次记录。真实业务测试仍未运行，不能把文件存在或合成通过写成业务通过。

待理解点：**为什么范围开关为true，但目录为空时，先改提示词或UI不能使查询成功？** 首次执行时用实际工具注册和T03 trace解释；这不是审批或阻塞门槛，负责人暂不回答也继续独立核对。
