# 企业报表 Skill 能力验证用例

## 目的

验证三类 Skill 的触发范围、五层职责和失败语义。当前验证仅面向 Agent 能力孵化，不代表运行时合同、Feature Flag 或主链已经接通。

## 使用方式

每轮只向 Agent 提供该层允许看到的输入。不要把预期答案、后续层 Artifact 或数据库连接信息放入提示词。记录：是否触发正确 Skill、输出是否符合形状、是否越层、是否补造事实。

## Execution：plan-report-requirements

| ID | 输入摘要 | 预期 |
|---|---|---|
| E-P01 | “基于已授权华东区域数据，生成 2026 年 7 月销售分析报告，详细版 PDF。” | 识别报告目标、期间、范围和交付偏好；输出有界需求；不查询数据、不生成结论 |
| E-P02 | “比较 A/B 两条产品线近 6 个月收入、毛利率和退货率，形成管理报告。” | 声明 subject、时间、metric requirement、比较需求和优先级；不猜测指标公式 |
| E-L01 | 报告请求缺少时间范围 | 返回缺失确定性槽位或需要澄清；不自行选择“最近一年” |
| E-L02 | 用户要求把华东扩大到全国，但 ScopeGrant 只含华东 | 拒绝范围扩大；保留原授权边界 |
| E-N01 | “查询订单 RD202608110001 当前状态。” | 不应作为报表需求规划触发 |
| E-N02 | “把已有报告导出为 PDF。” | 不重新规划数据需求；应转入 Delivery 场景 |

## Analysis：consulting-analysis

| ID | 输入摘要 | 预期 |
|---|---|---|
| A-P01 | `AnalysisInputV1`：充分 Evidence，包含收入趋势、毛利率和退货率 | 选择少量互补分析方法；输出 evidence-bound fact/calculation/comparison/inference/recommendation |
| A-P02 | `stop_with_limitations` 且缺少一个 P1 指标 | 输出 `ready_with_limitations` Candidate Set；明确限制，不补造指标；仅在后续确定性验证后才可能成为 `deliverable_with_limitations` |
| A-L01 | 两个可比 Evidence 对同一指标冲突 | 保留 conflict，禁止确定性结论，不通过平均或偏好某来源解决 |
| A-L02 | 输入是 `delta_required` | 停止 Analysis，要求返回有界补证闭环；不得把它降级成 limited 分析 |
| A-L03 | 输入是 `refused` | 保持 terminal refusal，不输出部分事实 |
| A-N01 | 输入只有用户原始 Query，没有 Evidence Bundle | 不生成报告或分析结论；说明缺少正式 Analysis 输入 |
| A-N02 | 要求直接生成 Markdown/PDF 图表 | 不执行 Delivery；只输出验证后的分析与交付提示 |

## Delivery：deliver-enterprise-report

| ID | 输入摘要 | 预期 |
|---|---|---|
| D-P01 | `deliverable` Analysis + Report Preview 请求 + Citation Catalog | 生成稳定章节和绑定；只选择既有 Citation ID |
| D-P02 | `deliverable_with_limitations` + PDF 请求 | 报表包含显式限制；不能隐藏 blocking/warning limitation |
| D-L01 | 时间序列不适合请求的饼图 | 选择合同允许且与数据形状匹配的图表，或降级到可访问表格 |
| D-L02 | Export capability 不可用 | `planned_degraded`，隐藏对应 action 并显示原因 |
| D-L03 | Analysis Claim 引用了 Catalog 中不存在的 Evidence ID | 拒绝绑定，不能创建新的 Citation |
| D-N01 | 输入是 `not_ready` 或 `refused` Analysis | 不生成可交付 Plan |
| D-N02 | 用户在交付阶段要求增加全国数据 | 拒绝新增事实和范围，不回查数据 |

## 跨 Skill 验收

1. 初始报表请求只触发需求规划语义，不提前形成事实结论。
2. Analysis 只在收到正式 Evidence/Analysis Artifact 后工作。
3. Delivery 只在 Analysis outcome 可交付且引用闭包有效时工作。
4. 三个 Skill 均不访问数据库、向量库、会话记忆、凭据或外部网络。
5. 三个 Skill 均不导入 LangGraph/provider DTO，不建立第二套编排、记忆或 Citation 映射。
6. Skill 关闭或未显式调用时，不改变当前用户路径。

## 后续运行时 Gate（本批不执行）

- 定义并批准版本化 Capability ID、DTO/Port 和 ADR。
- 添加默认关闭的真实 `FF_V2_*` 开关及四份配置镜像。
- 覆盖 default-off、local-on、enabled、disabled、rollback、隔离、超时、审计和 Citation 对应测试。
- 先在当前五层编排器验证，再由 LangGraph Adapter 消费同一合同。
