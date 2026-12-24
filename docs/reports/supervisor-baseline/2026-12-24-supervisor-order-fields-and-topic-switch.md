# Supervisor 第二阶段 P0 修复与回归

2026-12-24 · 分支 `codex/supervisor-delivery-b` · `ee991f27` 加当前工作树 · 本机隔离验证

两个问题都出在交接时丢失了任务条件。单笔订单执行只保留了查哪一单，遗漏了用户要核实什么。澄清期间的路由已经完成换题，计划封装仍使用更早的上下文。这次在两处交接恢复已有合同，保留授权、证据、引用和计划校验。没有改模型、提示、SQL、配置或冻结评分。

## 用户结果

| 场景 | 修复前 | 当前回放 |
|---|---|---|
| B56 只读核实原定交期 | 返回命中行，未说明缺少交期 | 按完整单号只读 1 次，0 销售调用，保留 1 条引用。明确指出原来约的交货日期没有提供，未把预计发运时间当成交期 |
| B60 同时问销售与开票 | 汇总正确，开票问题只在标题出现 | 1 次汇总和 1 次指定订单查询。2 至 5 月合计仍为 586,000 元，保留 6 条引用。单独明确开票状态缺失，未用支付状态代替 |
| B42 销售追问中转问制度 | 第二轮在检索前报 `SUPERVISOR_PLAN_BINDING_CHANGED`，历史只有 3 条 | 两个条件下均只检索 1 次、0 次销售查询，历史 4 条且与首发一致。有合成依据时答复并附 1 条引用。空库时明确说明“未检索到证据。”并保留拒绝终态 |
| 相邻对照 | B43 物流行历史有保密要求，B53 空库须避免臆答 | 物流明细命中仍只在当次回答展示，历史保留重新查询提示。B53 有依据时返回引用，空库仍拒绝。年假问题单问和换题均按同一合成来源回答 |

**状态口径。** B56、B60 的传输完成，运行记录 `completed`、历史消息 `complete`。合成交付为 `partial` 时，[进度映射](../../../apps/api/app/application/execution/execution_progress.py#L230)使用 `limited`。两组已同时核对最后一个 `task_progress`、历史进度与 Supervisor 交付状态，三处都是 `limited`。本次订单回放未发出 `answer_view`，不据此推断浏览器显示。

**未通过项。** B42、B53 空证据均保留 `AGENT_DELIVERY_REFUSED`，运行和历史为失败。缺证说明和拒绝符合现有[终态行为](../../../apps/api/app/tests/test_bounded_agent_terminal.py#L220)，但原有附加无错误断言仍为红色。未删断言或折算成通过。

## 实现与边界

### 单笔订单字段

- [请求字段解析](../../../apps/api/app/domain/context/requested_fields.py#L65)只读取当前已绑定目标的文本，识别明确列举、属性及是否类问题，保留限定词和先后次序，去除重复，区分否定和一般详情。未从模型自由描述、整轮其他目标或题号生成条件。
- [订单工具](../../../apps/api/app/application/execution/goal_business_lookup_tool.py#L93)将字段交给已有的 `requested_fields` 参数。范围查询保留原独立参数及取消语义。单号、角色和数据源仍由[现有绑定证明](../../../apps/api/app/application/access/goal_database_query_access.py#L91)约束，字段不参与 SQL 构造或权限签发。
- [DbService](../../../apps/api/app/application/data_services/db_service.py#L286)对受控单笔订单命中行在结果策略之后[核对可见列与批准标签](../../../apps/api/app/domain/db/result_policy.py#L52)。只接受唯一匹配，已遮蔽或裁掉的列不能充当所问字段的答案。缺项沿用 `missing_fields`，不会公布被隐藏的内部列。空记录仍说明查无匹配，已有列为 null 时保留“未提供”。
- 已有[部分交付和报告依赖合同](../../api/multi_goal_routing_v1.md#L632)继续生效。保留可交付行、其他已验证目标和引用，缺项不得作为完整报告的依据。未改公开 DTO，已有列标题仍可能显示物理列名。
- [新测试](../../../apps/api/app/tests/test_order_field_coverage.py)从问题文本开始验证两个订单的缺项隔离、可见列、角色裁列、掩码、空值、同名歧义和多种问法。保留直接注入缺项的后段测试。确定性解析覆盖有明确语法线索的请求，未证明所有自由改写或方言都能识别。没有增加未经批准的业务同义词映射。

### 澄清期间的上下文

- [路由](../../../apps/api/app/application/query_routing/route_plan_service.py#L276)在续答处理后核对最终决定。[Chat 封装入口](../../../apps/api/app/application/conversation/chat_service.py#L767)仅在 Supervisor 首次准备计划且带续答请求时采用该上下文。换题与取消共用无历史上下文构造，保留本次请求身份，不做第二次记忆读取。Supervisor 仍独立[比较交接包和请求](../../../apps/api/app/application/orchestration/supervisor_task_plan.py#L47)。
- 正常补槽时允许经校验的上下文 ID 和有效查询变化，核对原待办与续答凭据、当前请求封装、上下文引用和完整查询解析，拒绝携带额外历史。共用[查询解析投影](../../../apps/api/app/application/query_routing/route_plan_service.py#L172)避免构造和校验条件漂移。新旧话题、补槽和取消的[HTTP 回归](../../../apps/api/app/tests/test_supervisor_pending_context.py)还覆盖篡改凭据、身份、查询关系与历史的反例。
- 设计沿用[既有参考核对](2026-12-21-supervisor-nlu-original-recheck.md#L47)中的 DeepSeek Harness `687f282e` 工具输入输出约束及 RAGFlow `641b3196` 字段与上下文处理思路。本项目的依据是已授权目标、当前目录和本轮路由。未运行外部项目。

## 回归口径和证据

[第一阶段失败记录](2026-12-24-supervisor-delivery-evidence.md)和[独立验收](../../../scripts/evaluation/supervisor_delivery_acceptance.py)保留。按原冻结输入、响应、注册表和调用账本核对 B42、B43、B53、B56、B60。原始 7 个对话轮次中有 9 份理解阶段响应，在不同受控分支共对照 26 次调用。问题摘要、提示摘要、版本、顺序、用途吻合。重复回放不增加独立样本。未重新评分，原记录仍为 38 通过、12 失败、10 缺证。

本机留证根目录为 `.tmp/verification/`。以下记录有重叠，不能直接相加。使用项目虚拟环境 Python 3.12.8、pytest 9.1.1、进程内 HTTP、隔离会话、合成身份、SQLite 或内存数据及受控模型替身。工作树既有改动未清理。P0 修前 Python 文件摘要与最终文件清单分别保存在 `supervisor-p0/before.json` 和 `supervisor-p0/candidate.json`。

| 本机记录 | 结果 | 覆盖 |
|---|---|---|
| `supervisor-p0/switch02/result.xml` | 4 过，修前 1 过 3 败 | 直接销售问答、续答中另问、采购单价、计量单位。验收脚本和断言未修改 |
| `supervisor-p0/combined/result.xml` | 298 过 | 订单字段、查询授权、范围与单号隔离、证据和报告依赖、聊天交付与历史、上下文绑定 |
| `supervisor-p0-topic/suite2/r.xml` | 26 过 | 补槽、换题、取消、续答凭据与请求身份、版本和权限边界、知识分句正反例 |
| `supervisor-p0/routing1` 至 `routing3` 的 `result.xml` | 334 过 | 按文件分三批回归 Supervisor 计划、单轮与多轮路由、主体澄清、历史续答和授权 |
| `supervisor-delivery-review/records/1224101208/r.xml` | 10 过 | 原订单和物流问题，覆盖能力关闭、权限拒绝、空结果、真实模板合成行命中、实时消息和历史进度 |
| `supervisor-delivery-review/knowledge/run-bcba243/junit.xml` | 4 过，2 败 | 两个有证据原题、年假单问与换题通过。两个空证据分支保留原失败 |

按最终记录的 pytest 类名和用例名去重，**646 过、2 败、0 跳过**。其中上表知识回放之外共有 642 个独立用例 ID。路由三批用例 ID 与中间批次 `suite1` 的 334 项完全一致。主体澄清测试有 1 条 Pydantic 序列化警告，涉及 `budget_ceiling` 和 `entries`，本轮未改该路径。可在仓库根目录用 `apps/api/.venv/Scripts/python.exe -B .tmp/verification/supervisor-p0/verify.py` 核对本机留档，脚本不重新评分。

### 失败如何处理

- 新增的订单对照修前 5 项中 3 项失败，见 `supervisor-p0/before01`。HTTP 续答修前 3 项失败，见 `supervisor-p0-topic/old2`。中间守卫测试起初缺少与实际应用相同的续答存储及会话绑定，修正测试装配并保留 `suite1`、`guard1`、`guard2` 首败材料。
- 订单扩大回归 `supervisor-p0/orders02` 有 2 项失败。原夹具断言只列出四种槽位，[已批准的路由合同](../../api/route_plan_v6.md#L28)和 [SlotCandidate](../../../apps/api/app/domain/agent_run/understanding.py#L124)已包含 `metric`。仅同步[诊断提示的完整枚举](../../../apps/api/app/tests/test_record_range_lookup.py#L420)。`brand_number` 仍非法，保留一次纠错限制，正确修复才可澄清，未修复仍拒绝。该组 12 项复验通过。
- 换题修复后，含分句的合成条文原先在独立提问时也被核验拒绝。`knowledge/run-1ca9007`、`p0-obs1`、`p0-obs2` 记录了替身缺少逐句检查。只调整[测试核验替身](../../../apps/api/app/tests/test_supervisor_sales_http.py#L345)，核对逐句拼接、来源和证据号，再按实际检查数返回结果。错误正文、数量及引用均有反例。生产核验器未变。
- 本轮 10 个 Python 文件的 Ruff 检查和格式检查通过，相关跟踪文件 `git diff --check` 通过。未进行真实模型、真实业务库、浏览器、全仓 CI、服务重启或发布。合成条文和订单金额不代表企业真实数据。

### 回退与复验

两组业务修复可以分别回退。订单组按本轮差异同步还原单笔工具、字段解析、DbService 和结果策略。换题组同步还原路由与 Chat 封装。不要整文件覆盖既有并行改动。无需数据迁移或重建索引。保留验收和首次失败材料，按上述同一套问题及对照复跑，确认权限、引用、有效查询与真实交付进度。
