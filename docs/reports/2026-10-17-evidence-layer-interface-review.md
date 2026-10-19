# Evidence 层与相邻接口优化审查

日期：2026-10-17。范围：Execution → Evidence → Analysis 的源码、合同、公开参考实现与隔离测试。
本轮不修改运行时代码、配置、数据库或索引，不部署，不把本地开关和自动化结果当作真实请求验收。
工作区存在其他任务的未提交修改；以下按本次读取时点描述，不能据此认定已发布。

## 结论

优先补齐“成功返回了什么、还缺什么、是否完整、分析实际读什么”的语义，复用现有治理链。
不新增 Evidence Agent、路由模型、记忆系统或第二条工具循环。
负责人已正确判断：T03 销售记录返回、采购字段缺失，应保留部分证据并标明缺项。
进一步需要区分来源未提供、映射未确认、值为空、无权限、工具故障和结果截断；这些情况不能统一重试。

## 已核实的当前实现

主聊天相关路径：`chat_service.finish_goal_delivery` 接收 Goal 执行结果，进行文档准入、治理与充分性判断，
按版本生成 Evidence view 和 Analysis request。文档、目录、全文、记录等使用各自适配；
受治理分析另有 `ExecutionResultBatch → GovernedEvidenceBundleV2 → AnalysisInputV2`。
它们是同一五层架构的不同适配，不能因某个通用 DTO 存在就宣称所有 Goal 已接通。

| 核对点 | 当前事实 | 解释与剩余问题 |
| --- | --- | --- |
| 执行结果身份 | `GoalToolResultV1` 保留 request/trace/actor/release、Goal/requirement/node、Grant/scope hash、来源版本、状态、耗时和内容 hash；另有相邻准入证明 | 不需要另造一套工具结果封装；必须连同证明核对，不能只看 payload |
| 业务字段缺项 | `BusinessRecordsPayload` 有 columns/records/missing_fields，校验列和值一致 | 通用记录载荷缺少逐字段缺失原因；“返回列存在但值为 null”与“字段没返回”是不同情况 |
| 新订单范围载荷 | 当前工作区的 `OrderRangeRecordsPayloadV1` 已分 headers/items，包含参数与 catalog hash，并验证日期、产品和主明细关系 | 复用在途实现；保留订单与明细两个粒度，不能把订单总额重复相加。读取时范围查询开关为 false，不能当作在线能力 |
| 通用覆盖率 | `domain/evidence/coverage.py` 按 requirement、kind、subject、有效条目数判定；`minimum_distinct_items` 是核心数量要求 | covered 不等于用户要求的所有字段和维度均已回答。计数器本身不是语义核验器 |
| 部分交付 | 最新工具链审查记录及本地代码已经将 missing_fields 延续到交付展示 | 不再把“增加缺项展示”列为从零开发 |
| Analysis 完整性 | 最新质量检查已有确定性维度、已核验 Claim 的覆盖判断、strict/allow_limited 和有界调用 | Evidence 应输出可用性事实，Analysis 判断答案完整性；不能再引入重复的模型完整性检查 |
| 模型阅读材料 | `_build_goal_document_evidence_view` 保留获准 candidate.content；`_document_payload` 将其 text 放入分析输入 | 该路径未见相关句阅读投影；这是已有检索块，不代表每次发送完整原文档。需要测 token 后评估 |
| 冲突比较 | 通用 conflict key 包含主体、时间、profile、来源及版本；文本还包含定位身份 | 当前主要比较同范围内容差异；跨来源未比较不等于事实一致。不能简单移除来源键 |
| 补证 | 现有 Delta 有次数、预算、授权、重复调用与无进展限制 | 通用 Delta 只能重选父计划节点并保持原输入；不能声称成功检索后已经支持改写检索补证。各 Goal 接线需分别验收 |
| 观测 | 已有 validation/normalization/dedup/conflict/coverage/sufficiency 阶段和数量诊断 | 优先补齐当前 Goal 路径观测覆盖，不新建日志平台；没有实时 trace，不能断言主要瓶颈 |

本次配置读取只是本地意图：多目标路由/执行、知识语义分析、分析质量等开关为 true，
`governed_order_range_lookup_v1` 为 false。未核实运行进程是否载入同一配置。

## DSH / OpenClaw 对照

本次比较的是 GitHub 默认分支固定快照，不宣称最新 release：

- DSH：`deepseek-ai/deepseek-harness`，master，`1600d8a1e140dcde43a1a0941940a0480712c011`，提交时间 2026-10-16 UTC。项目 README 标注 developer preview。
- OpenClaw：`openclaw/openclaw`，main，`bbb775bd011b435f51a0d0ee2df2b51285f16761`，提交时间 2026-10-17 UTC。

| 源码机制 | 可借鉴之处 | 本项目适配边界 |
| --- | --- | --- |
| DSH `output-retention` | 区分已知/未知遗漏数量；truncated 表示因预算省略可用内容 | 区分源结果不完整与模型阅读被压缩；只有完整遍历过的结果才能报精确遗漏数量 |
| DSH tool-result pruner | 压缩以新的替代事件记录，保留 callId、sourceEventSeqs 等原始结果关系 | 沿用原始证据 ID/hash/version/span；不用它的新事件体系替换本项目合同 |
| OpenClaw `tool-result-facts` | 展示转换不能抹去执行失败 | 工具失败、权限拒绝、准入失败、部分可用分别传播，不能把“有文字”变成成功 |
| OpenClaw context guard | 控制模型读取载荷、保留省略说明、记录无法容纳的内容 | 适配现有 Analysis budget；不得裁掉企业证据的授权和版本引用 |
| OpenClaw external-content | 外部结果标为不可信数据，处理伪造边界标记 | 本项目已有数据/指令隔离要求，优先补故障测试；标记不是完整安全证明 |

固定来源链接：

- [DSH 输出保留实现](https://github.com/deepseek-ai/deepseek-harness/blob/1600d8a1e140dcde43a1a0941940a0480712c011/packages/util/output-retention/src/index.ts)
- [DSH 工具结果压缩](https://github.com/deepseek-ai/deepseek-harness/blob/1600d8a1e140dcde43a1a0941940a0480712c011/packages/compaction/compaction-tool-result-pruner/src/index.ts)
- [OpenClaw 失败事实保留](https://github.com/openclaw/openclaw/blob/bbb775bd011b435f51a0d0ee2df2b51285f16761/src/agents/harness/tool-result-facts.ts)
- [OpenClaw 上下文载荷控制](https://github.com/openclaw/openclaw/blob/bbb775bd011b435f51a0d0ee2df2b51285f16761/src/agents/embedded-agent-runner/tool-result-context-guard.ts)
- [OpenClaw 外部内容边界](https://github.com/openclaw/openclaw/blob/bbb775bd011b435f51a0d0ee2df2b51285f16761/src/security/external-content.ts)

不照搬通用 head/tail 裁剪：企业证据中间的否定、变更日期和单位可能正是关键事实。
也不让 Analysis 为读取溢出文件自行执行工具。读取原始材料仍经既有授权入口。

## 两侧接口建议

以下为语义对齐清单，不是已获批的新 schema；已有字段继续复用，缺口需先最小合同差异评审。

### Execution → Evidence

| 信息 | 应由执行端说明 | Evidence 的工作 |
| --- | --- | --- |
| 身份与授权 | 原请求/Goal/步骤、Grant/scope、来源版本和准入凭据 | 校验一致性；不从模型文字创造授权 |
| 实际查询范围 | 已确认产品、日期区间、业务日期角色、实际应用参数及 query/catalog 版本 | 核对结果是否符合原 Goal；执行时间不当作订单日期 |
| 数据及字段 | 类型化原值、列/记录键、已返回与缺失字段、已确定的缺失原因 | 规范化并保留可用性；未经确认的字段映射仍未知 |
| 粒度与口径 | 订单头/订单明细、单位/币种、已有汇总的范围和规则 | 防止订单总额冒充 T03 明细总额、不同单位混算 |
| 集合完整性 | 返回数量、分页/限额/截断事实、总数是否已知 | 判断能支持“列举部分记录”还是“全部记录/汇总”；不额外执行 COUNT 来装作知道总量 |
| 执行终态 | empty/denied/failed/timeout 等及安全原因码 | 与内容缺项分开；故障不能变成“没查到” |

### Evidence → Analysis

| 信息 | 最小要求 |
| --- | --- |
| 获准证据 | 当前已有 evidence/citation ID、来源版本、授权约束、内容 hash 不丢失 |
| 按目标可用性 | 保留 Goal/主体对应的已支持维度、缺项和冲突；不给模型仅一个含混的 complete 布尔值 |
| 阅读视图 | 有需要时提供相关句/相关行与原文定位；原始获准证据保留，视图不是新事实来源 |
| 结果范围 | 明确当前是 TopK、局部页、部分字段或完整授权结果；unknown 不等于 complete |
| 限制及分析约束 | 继续已有 strict/allow_limited、预算和分析指令；限制不能在生成时消失 |
| 缺项后续动作 | 通过既有 typed outcome 回到编排器；Analysis 不获得数据库、向量库或任意读取接口 |

内部缺失原因也需经过安全投影：不得用“无权限字段”提示泄露用户无权获知的字段存在性或来源结构。
数据范围完整与回答够用是两回事：不完整结果可能足够回答一项事实，但不一定足够做统计。

## 建议实施顺序

| 顺序 | 最小范围与交付 | 验收 | 边界与回退 |
| --- | --- | --- | --- |
| 0 | 对齐当前在途订单范围、目录依赖、分析完整性改动；建立各入口 producer/consumer 表 | 明确代码、开关、真实 trace 三者分别是什么状态 | 只读基线，无运行变更 |
| 1 / P0 | 复用 requested fields、columns、missing_fields、Goal directive；补齐已存在信息的传播与安全缺项原因 | 部分销售可用、采购未映射、null、权限拒绝、工具故障各有正确结果 | 合同内丢字段修复可局部处理；新增原因/覆盖结构需合同评审；回退适配补丁 |
| 2 / P0 | 查询结果完整性声明及订单/明细粒度接线；先覆盖记录路径 | 分页/TopK 不称全部；跨订单总额不重复累加；未确认币种单位不推断 | 新跨层字段需 ADR/负责人审查；保留旧版本适配 |
| 3 / P1 | 量化现有分析输入 token，离线比较完整块与相关句/行视图 | 相同主体/来源版本下事实、否定、变更时间、引用一致；实际输入减少可测 | 可选实验，未验收不接线；新阅读视图合同需审查；回退完整获准块 |
| 4 / P1 | 按缺项原因核对现有 Delta：能否在原授权和预算内补齐；已有无进展停止复用 | 同证据不反复检索；服务故障不伪装成不足；无权或未映射不靠扩大范围补齐 | 不增加次数，不新增工具循环；改变成功检索后的补证能力需单独决定 |
| 5 / P2 | 明确冲突比较覆盖范围；先区分未比较与已比较未发现冲突 | 不同来源/日期/profile 不自动判一致或取最新；同事实可比性需获批定义 | 合同/业务语义决定，不能作为局部清理混入；不改现有保守比较键 |

每批沿用现有 trace：记录状态、原因码、输入/获准/保留数量、模型阅读 token、缺项数和各阶段耗时。
不记录客户正文、订单金额、原始行、密钥或权限内部细节；端到端时间不与嵌套 span 相加。

## 验收矩阵与本次限制

建议同一授权、主体、来源版本下覆盖：法人精确问答、否定/变更日期、T03 部分字段、完整订单查询、
TopK/分页截断、两张订单多条明细、空值/未映射/无权限、工具超时、来源冲突、长文本阅读和提示注入。
分别比较字段可用性、最终回答、引用定位、错误原因、候选/获准/阅读量、模型调用次数及分阶段耗时。
冻结评测集不改，不自动生成已审核业务标签。

本轮隔离自动化：覆盖率、冲突、去重、充分性和分析交接五个文件，共 33 项通过，
结果在 `logs/evidence-review-20261017/core.xml`。运行时使用空配置、内存持久化与项目日志目录下的隔离临时目录。
首次启动在测试收集前遇到系统临时目录权限问题，随后改用隔离目录。
扩展到 `test_goal_analysis_quality.py` 与 `test_goal_catalog_dependent_delivery.py` 的组合运行，
在 33 项输出后数分钟未完成，已中断；未获得完整报告，不能宣称扩展套件通过，也未定位停滞原因。
之后单独运行上述五个核心文件成功，不把扩展套件未完成算作产品断言失败。
没有运行全量 pytest、前端或发布门禁：本轮只新增本审查文档，没有运行时代码修改。

尚未对正在运行的桌面/API 发起上述完整真实会话，
没有可支持性能目标或整体正确率的在线样本，也未证明能删除模型调用。
负责人已确认部分证据应保留；待理解点是“返回数据不完整”为什么仍可能足够回答某一事实，却不足以统计全部销售额。

## 2026-10-17 首批实施与验收

负责人随后授权按本计划开始实施。本节覆盖本地实施事实，上述只读边界及 33 项记录是前次审查状态。

### 复现与最小修复

新回归覆盖两组缺字段、截断、缺字段与截断共存、完整结果及多订单。修复前完整场景通过，
四个不完整场景均把合成结果错误标为 ready；结果见 `logs/evidence-implementation-20261017/before.xml`。
根因不是 Evidence 丢掉 missing_fields：它已正确传递；合成交付把所有可用业务条目直接计入 completed，
报告依赖也没有排除已知不完整条目。

- `domain/agent_run/goal_business_analysis.py`：增加非序列化 `has_known_gaps` 派生属性，复用现有
  missing_fields/RESULT_TRUNCATED。该判断不证明无标记结果就是全集，不添加缺失原因推断。
- `application/goal_composite_delivery_projection.py`：已知缺项业务条目计入 limited，保留记录与原 Citation，
  使总体为 partial；完整场景仍 ready，工具批次仍 ok。来源更新时间未知不单独触发 partial。
- `domain/reporting/goal_report_artifact.py`：完整报告的 provider 选择排除业务已知缺项/截断和知识
  KNOWLEDGE_ANSWER_INCOMPLETE；使用既有 blocked，不创建快照/工件，不执行后续读取。
- `domain/agent_run/goal_business_delivery.py`：截断说明补全“不代表全部记录，不能据此计算全量汇总”。

共享消费方已核对：原 Chat 合成交付、原业务 v1/v2、独立/依赖目标、报告冻结/回读、目录/知识组合。
新订单范围接口及其双粒度证明直接复用，没有调整 Executor、SQL、数据源绑定、授权或字段映射。
没有新 DTO 字段、SSE、依赖、模型调用、运行能力或开关；此次不是新的能力切流。

### Bad-case、自动化与实验

使用既有 BadCaseStore.capture_pending 生成 4 条合成问题及变体，以原 BadCaseRecord JSONL 保留在
`logs/evidence-implementation-20261017/badcases-pending.jsonl`。均为 pending、label 为空，
没有写入在线审核库、训练集或冻结评测集，没有制造人工已审核标签。

本批后端定向测试共 **216 项通过**，无失败/跳过：

| 范围 | 数量 | 报告 |
| --- | --- | --- |
| 缺项/截断交接、原单笔订单、受管范围查询与授权/版本/双粒度 | 64 | `logs/evidence-implementation-20261017/records.xml` |
| 报告生成/回读、依赖阻塞、多目标与容量 | 30 | `logs/evidence-implementation-20261017/reports.xml` |
| 上轮未完成的分析质量与目录依赖（含知识不完整不能满足完整报告） | 40 | `logs/evidence-implementation-20261017/analysis.xml` |
| 证据覆盖/冲突/去重/准入/充分性、Delta 无进展、状态/trace 与冻结评测隔离 | 82 | `logs/evidence-implementation-20261017/evidence.xml` |

分析/目录套件完整运行约 120 秒，持续完成测试；此前加的 35/50 秒进程上限不足以完成它。
本次没有复现无限等待，不据此推断所有环境中的停滞都已解决。
测试使用空配置、假模型、假数据、隔离 SQLite 与临时目录，不调用真实模型/销售库。
前端 Vitest **140 文件 / 1009 项通过**；本批未修改前端。
相关 Python 文件 Ruff check 和差异空白检查通过；新增回归已格式化。
未运行全量后端、浏览器端到端、前端构建或发布门禁，不建议据此合并或发布整个共享工作区。

阅读量探针：通过现有 `_validated_documents → _document_payload → estimate_tokens` 测量一段
3207 字符合成获准证据，当前证据载荷估算 867 token；人工选择保留主体、日期、否定与变更的
原文跨度后估算 116 token，原 Evidence hash/ID 不变。记录在
`logs/evidence-implementation-20261017/reading-probe.json`。
这是手工跨度的体积验证，**不是自动摘录器、语义质量 A/B、真实 token usage 或真实延迟提升**；
没有把该阅读视图接入运行时，也没有新增模型调用。

### 后续合同边界、回退与未验证

原 Delta 的一次有界补证、禁止重复成功/空/拒绝调用和无进展停止已通过相邻回归，不新增模块或放宽次数。
冲突比较继续保守按来源/版本/profile 隔离，跨来源未比较不改写为一致；相关既有用例通过。
逐字段原因、统一结果集完整性声明、相关句阅读视图及跨来源语义可比性仍未实现。
这些跨层缺口的具体责任、输入输出和验收已写入
[待审合同差异](../decisions/2026-10-17-evidence-completeness-and-reading-view-v1.md)，
遵守 AGENTS 的“the change requires an ADR and explicit owner review”，不将计划授权写成新 schema 已批准。

本批无开关/配置改动；后端重启后才会消费新判断，本轮未重启、部署、切流、提交或推送。
回退只撤销上述四个运行文件中的本轮差异块；不要整文件 checkout，以免覆盖既有范围查询与分析任务修改。
既有已签名复合投影若曾把缺项结果封为 ready，重新验真会拒绝其不一致状态；没有改写或迁移历史工件，
如实际存在此类工件，应另行核对兼容处理，不能静默重算 hash。
原始销售库/桌面真实 T03、请求延迟、无权限真实账户及新范围能力的运行配置未在本轮验收。

负责人已明确解释：正确记录被行数上限截断后，结果仍不完整，不能称完整查询结果。
仍待进一步理解的是“没有截断标记”为什么也不能自动证明结果是全集；下一步用 TopK 与分页的实际证明核对。
