# Record range query clarification implementation plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 修复查询理解、缺项澄清与原目标续接的共性断点，以订单范围查询为真实失败入口，同时验证分析目标与非日期槽位；范围查询使用受控来源执行。

**Architecture:** 复用 Query Routing → Execution → Evidence → Analysis → Delivery，以及现有 Goal、PendingRouteState、ScopeGrant、查询目录、知识检索和表格投影。保留 `business.order.lookup` 的业务含义；按牌号范围查询要求时间，完整 RD 单笔查询保持原合同。负责人在本会话确认：按订单/销售日期筛选，缺该日期字段明确提示。

**Tech Stack:** Python 3.12 / Pydantic 2 / pytest；Vue 3 / TypeScript / Vitest。

---

## 依据与边界

- 原问题已经识别为 `T03/order_by_brand`，时间解析返回缺项；当前逐 Goal 解析仅接受 RD，订单 Goal 不要求时间。
- 同一原句的真实失败分别为澄清不可用和结构化文件绑定不可用；不能据模型 span 成功宣称语义正确。
- 文件已有七列投影、引用和授权检索；现有文档日期过滤不能用作订单逐行日期过滤。
- 不增加 SQL 模板、物理字段推断或第二条记忆/编排链，不修改冻结评估。没有注册 DB 查询时不能凭空创建字段映射。后续真实请求出现 MULTI_GOAL_CANDIDATE_INVALID：复用原有一次候选修正窗口，开关启用时也处理固定格式/字段错误；正常请求不增加模型调用，错误时最多修正一次并重新严格校验，不修正授权或业务槽位。
- 工作树原有改动保留；保存本批涉及文件的开工快照，单独生成回退补丁。

## Task 1: 固定业务语义和失败回归

**Files:** `apps/api/app/domain/db/slots.py`、`apps/api/app/domain/agent_run/resolver.py`、`apps/api/app/tests/test_record_range_lookup.py`、相关澄清测试。

1. 通过现有 bad-case 存储登记原例及不同牌号/时间续答变体为 pending，不能生成标签或改冻结集。
2. 先验证缺时间的牌号明细应澄清 time_scope、保留完整原问题及字段、不能执行工具；完整 RD 不增加必填时间。
3. 在共享确定性标识判定和逐 Goal 解析接入默认关闭开关；检查所有共享调用方。
4. 覆盖同类牌号、明确时间、时间回复、更换主题、过期 token、多目标局部时间和开关关闭。
5. 真实续答暴露月份缺年份时反复泛问：在现有加密 pending 的可变 standalone_query 补充区保存未完成月份，
   后续年份只与当前 Goal 的该月份合并，仍经共享时间解析器验证；完整年月可替换。明确追问年份，
   不猜当年，不新建字段/记忆/重试预算。覆盖数字/中文月份、月份更正、明确时间替换与跨 Goal 隔离。
6. 真实模型历史依赖预检在 pending 续接之前失败：复用既有 QR 预检钩子，对带有效服务端槽位
   pending 的回复先做令牌/账号/会话/运行版本校验，返回无历史 QueryPlan；执行仍完整续接和重新授权。
   不通过修改历史判断阈值或信任客户端续接字段来放行；验证正式历史来源收集链与失败/回退路径。
7. 负责人再次要求避免日期专项修复后，跨目标复现发现部分月份保存仍被订单类型限制。
   去除共享续接中的该类型限制，以缺项种类决定合并行为；订单/分析使用相同时间解析与状态保存。
   增加订单号续答的正式历史预检故障测试；验收原目标、输出字段、其它 Goal 条件和权限保持，
   不以更换几个牌号或只修提示文案作为系统性修复证明。

## Task 2: 补齐既有来源绑定和执行闭环

**Files:** 现有 `route_plan_service.py`、`multi_goal_route_plan_validator.py`、`goal_execution_resolver.py`、`goal_knowledge_search_tool.py`、`goal_database_query_access.py`、相关 Evidence/Analysis/Delivery 适配器与合同。

1. 首次授权按现有 catalog/source binding 选择来源；保留业务 Goal，禁止失败后换源或扩大权限。
2. 文件来源复用知识检索的节点范围、已发布快照、实时权限和 Evidence membership；业务日期在行上筛选，不传入文档日期过滤器。
3. 精确牌号、明确订单/销售日期列及请求字段都必须满足；缺列、日期非法/歧义、结果预算不完整均明确说明，不能用交期、文件日期或模型推测补齐。
4. 复用已核验表格的列选择、数值、单位与 Citation 单一身份，通过现有分层交付；不把文件行伪装成 DB 行。
5. 已注册 DB 查询必须证明目录支持所请求条件；没有对应模板/字段时明确能力不足，不新增客户 SQL。

## Task 3: 配置、验收、回退

**Files:** `apps/api/app/core/config.py`、根 `.env`、`.env.example`、两个 application YAML 镜像、`docs/api/`、决策和 operating guide。

1. 新能力开关默认 false，根 .env 本地验证开启；紧邻中文注释说明依赖、访问边界和关闭效果，镜像同步。
2. 测试默认关闭、本地开启、启用/关闭、缺字段、超时、权限撤销、跨 Goal/账号、引用和续答完整性。
3. 跑相关后端、受影响 evaluation、前端及配置一致性门禁；真实会话验证先澄清、再恢复查询/明确缺少订单日期。
4. 报告产品验收与尚未验证内容；停止开关并重启为回退，不覆盖其它工作树改动。

## 已确认的关键判断

负责人明确区分了“按牌号查询明细”和“查询一个完整 RD 单据”，并确认前者缺时间必须澄清。时间使用订单/销售日期；交期只按原问题作为输出字段，不替代筛选口径。尚未确认负责人能独立核对逐 Goal 授权/执行闭包，交付时保留这个待理解点。
