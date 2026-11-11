# Execution Loop → Evidence：多 Batch 兼容提案（已批准，本地技术门禁完成）

日期：2026-10-21，Asia/Shanghai。

**状态：负责人于 2026-10-21 明确批准“最小跨层兼容提案，继续实施”。** 批准 §4–§5 的精确来源交接、
Evidence V3 / AnalysisInputV3、既有 Snapshot/Output 的有限兼容及重复/冲突规则；不扩大权限、外发或发布。
Batch 4 技术门禁收口后按 B5-0..4 小批实施，批准本身不代表实现或业务验收完成。

最新状态：B5 合并 163 项本地检查通过，原 run_v4 handoff 另 5 项通过；证据与未完成的真实装配条件
见综合执行方案 §18.9–18.10。普通聊天动态执行、真实规划模型与真实业务验收未完成。
历史 direct 分析派生报告 Plan 的额外提案已由负责人明确暂缓，不包含在本提案完成范围内。

下文审计基线形成时本次只新增本文；未修改 Evidence、
Analysis、AgentRun reducer、配置、数据库、测试或冻结评测，未执行本提案反例，未调用模型/业务数据库。
源码位置以本机工作区为依据；下述拟新增类型不表示现有能力已经接线。

主方案：[综合执行方案 §18](../plans/2026-10-19-enterprise-agent-integrated-execution-plan.md#18-dynamic-analysis-agent-v1-2026-10-21)。
前置合同：[Execution Loop v1](../api/execution_loop_v1.md)、
[Batch 0–1 冻结边界](2026-10-21-dynamic-analysis-agent-v1.md)。

## 1. 需要解决的具体问题

Batch 4 的 Driver 返回真实 `ExecutionLoopReceiptV1`，其中每个 Step 保留自己真实的
`PlanRef`、`BatchRef`、Grant、runtime lineage、查询指纹及累计预算。不同 Step 的子计划合法地不同。

当前销售主链的 Evidence 节点却只读取最后一个 Batch，并配宏状态中的单一 Plan/Input；后续
Bundle、coverage、Analysis 输入和计算仍绑定单个执行来源。直接追加多个 Batch refs、把末次子查询
当作完整用户目标，或把所有 ToolResult 改写成 root Plan，均不能构成正确接线。

需要一个明确、可审查的多来源交接边界，保留每个来源原身份，并以**原授权分析目标**判断证据充分性。
这涉及 Execution → Evidence → Analysis 合同，超出 Batch 4 内部循环实现，必须先经负责人确认。

## 2. 真实调用链与硬约束

下表及文件清单中的 `domain/`、`application/` 路径均以 `apps/api/app/` 为前缀。

| 真实代码位置 | 当前行为 | 对动态子计划的影响 |
|---|---|---|
| `domain/agent_run/execution_loop.py:252` `ExecutionStepReceiptV1`；`:276` `ExecutionLoopReceiptV1`；`:370` `require_step_batch()` | Step/Loop 保留子 Plan、Batch、Request、Grant、lineage；复用引用原成功 Batch，不增加物理调用；逐 Step 核实际 Batch 用量增量 | 可复用；Receipt 的 completed 只表示执行结束，不是 Evidence sufficient |
| `domain/agent_run/execution_result_v2.py:720` `_batch_is_closed()` | 每个 ToolResult 必须与其 Batch 的 request/plan/grant/runtime、round/superstep 完全一致 | 不得把不同子 Plan 的 ToolResult 拼成一个 root Batch，也不能只改 Batch 外壳 |
| `domain/agent_run/state_v4.py:17–35` | V4 复用 V3 状态及 reducer 内核 | 不能把 V4 描述成已经有动态循环状态机 |
| `domain/agent_run/state_v3.py:110`、`:410`、`:539`、`:654` | `execution_batch_refs`/append 支持多个 BatchV2 refs，校验 schema、唯一性；reducer 不解析 Batch 内容 | 多 ref 容器已存在，但不证明每个子计划的执行或 Evidence 合法性 |
| `domain/agent_run/state_v3.py:682` `_assert_bounded_delta_transition()` | 只有正式 Evidence Delta 才能推进宏 Plan/Input/Control；最多一次，要求三者一起推进 | 内部 Step 不能伪装成 Delta，更不能逐 Step 替换宏 refs |
| `application/governed_analytics_five_layer_nodes_v4.py:180` `GovernedAnalyticsEvidenceNodeV4.run()` | 读取 `state.execution_batch_refs[-1]`，同时解析宏 `execution_plan_ref`、`execution_input_ref` | 其余 Step 不进入本次 Evidence；末次 child 的 Plan 常与宏 Plan 不同 |
| `application/governed_sales_evidence_pipeline.py:849` `_validate_pipeline_ingress()`，尤其 `:877`、`:905`、`:922` | Batch 必须匹配传入 Plan 的 id/revision/hash，包含该 Plan 每个节点且全部成功；freshness 必须 known 且等于绑定 Profile 水位 | 真实子计划不能套宏 Plan；partial、empty、未知水位不能靠 adapter 改成成功 |
| `domain/agent_run/evidence_v2.py:98` `_CandidateNormalizationContext.create()`；`:235` `_from_normalization_context()` | 原 Batch/Envelope/QuerySpec/semantic closure 深度重验；Candidate 绑定真实来源及成员 hash | 每个 child 可逐个复用原 normalization；不从 SafeObservation 生成 Evidence |
| `domain/agent_run/evidence_v2.py:345` `RequirementCoverageV2`；`:498` `GovernedEvidenceBundleV2` | coverage 只有一个 `source_query_ref`；Bundle 内嵌一个 Batch，所有 candidate 的 batch_ref/plan_ref 必须匹配该 Bundle | 即使每个子 Batch 单独合法，也不能直接塞进同一个 V2 Bundle |
| `domain/agent_run/analysis_input_v2.py:77`、`:154`、`:395` | 一个 Bundle/Decision/Plan 的精确闭包；`evidence_data_as_of()` 只查单个嵌入 Batch，所有被采用 Evidence 水位必须相同 | 多 Batch 需要明确解析所有原 Envelope；不能推断水位或选最新值 |
| `domain/agent_run/claims_v3.py:565` `_validate_period_sum()`，尤其 `:615`；`:783` `_validate_period_comparison()` | period_sum 需要一份完整月 coverage，输入共享同一 QuerySpec；普通 comparison 也要求同一 QuerySpec | 半年分别查询得到不同 Spec，不能仅改 Bundle 后让既有计算“自动支持” |
| `application/governed_sales_analysis.py:760` `_build_monthly_metric_view()`，尤其 `:813` | 同一指标的月份坐标必须唯一 | 全年查询再补十月查询，不能把十月重复当两个可加总事实 |

当前源码树没有名为 `_require_batch_binding()` 的函数；本提案以表中的实际校验方法为准，
不把历史讨论中的符号当作当前代码。

## 3. 可直接复用与真正缺口

可以复用：原 RequestRef/PlanRef/ScopeGrantRef/RuntimeLineageRef、BatchV2/ToolResultV2、
GovernedAnalyticsExecutionInputV2、QuerySpecV2、ArtifactResolver、EvidenceCandidateV2、
GovernedEvidenceItemV2、EvidenceSafeCitationV2、Claim/Calculation 验证和 DataView/Delivery。

不能复用为多来源聚合容器的部分是：单 Batch Bundle、单 Spec coverage、单 Bundle Analysis 输入，
以及宏状态到真实 LoopReceipt/child 输入的持久引用。仅增加一个循环函数不解决这些闭包。

另外，Candidate 的 `canonical_identity` 包含 Batch/Envelope hash（`evidence_v2.py:255`）。
两个不同 Step 返回的同一个月份有不同来源身份，不能用现有 identity 去重规则直接消掉重复月份。

## 4. 建议的最小完整批准范围

以下是同一主链的合同版本演进，不是第二套 Evidence、Analysis、Citation 或报表系统。
保留 V2 单 Batch 合同和全部原拒绝；新入口只消费受控 Loop 的明确交接对象。

### 4.1 Execution → Evidence 的引用交接

拟新增 `ExecutionLoopEvidenceInputV1`，由 Execution 生产、Evidence 消费。冻结的最小字段如下；
`child_bindings` 的成员是该合同的内嵌值对象，不额外建立一套运行制品或调度状态。

| 对象 | 字段 | 类型/约束 |
|---|---|---|
| manifest 身份 | `schema_version`、`artifact_id`、`revision` | 固定 `execution-loop-evidence-input.v1`；复用现有 versioned-ref 和 canonical hash 规则，不接受任意 schema |
| root 闭包 | `request_ref`、`plan_ref`、`execution_input_ref`、`directive_ref`、`scope_grant_ref`、`runtime_lineage_ref` | 原 RequestRef/PlanRef/AnalysisDirectiveRefV2/ScopeGrantRef/RuntimeLineageRefV1；Input ref 仅 `governed-analytics-execution-input.v2`，与 Anchor/root artifacts 精确相等 |
| 实际循环 | `loop_receipt_ref` | 仅 `execution-loop-receipt.v1`；必须解析真实 Receipt，不以 stop_reason 替代 Evidence 判断 |
| child 来源 | `child_bindings` | 1–64 个唯一 executed 来源，按实际成功 Step 顺序；不能只收集末次 Step 或略掉另一个已执行来源 |
| 每个 child binding | `step_receipt_ref`、`plan_ref`、`batch_ref`、`node_bindings` | 一个实际成功 Step 对应一个原 Plan/Batch；不假设每步只有一个节点 |
| 每个 node binding | `node_id`、`execution_input_ref`、`query_spec_ref`、`control_context_ref` | 按原 Plan 节点顺序精确对应每个 ToolResult；保留原 InputV2/QuerySpecV2/ControlV2 refs，逐个验证 Plan node.inputs 的 execution_input_id/hash，不混用首节点的期间或控制 |
| reuse 关联 | `reused_step_receipt_refs`（每个 child 内） | 原 Receipt 中所有指向该 executed Step 的 reuse refs，按 Step 顺序；不产生第二个 child、ToolResult 或物理调用 |

Receipt 中失败/取消/拒绝的 Step 仍由完整 Receipt 保留并先执行 §5 的终止规则，不能借“只收成功
child”隐去控制失败。每个成功 executed Step 必须恰好对应一个 binding；reuse 必须恰好回指原
binding；不能让 manifest 自报的顺序覆盖 Receipt 的实际 Step 次序。零成功来源只走 typed
insufficient/refusal，不构造一个可供 Analysis 的空 manifest。

同一步可以有多个已批准候选，仍只有一个真实 Plan/Batch；node_bindings 必须恰好覆盖该 Plan/Batch
的全部节点，不能仅记录首个 Input/Control。总节点数还受同一个 Anchor 的总调用上限约束。
Bundle 的 QuerySpec 顺序按 Step、Plan 节点顺序展平，不把多节点误当成多次模型决策。

sources/Step 数量最多沿用原 64 上界，实际仍不得超出 Anchor 的更小总预算；总 payload/制品容量
继续受现有 Resolver 限额约束，不能把每个 child 的预算当作一次新的完整额度。

该类型只表达来源闭包，不含新的分析结论、SQL、权限或 Evidence sufficient 声明。
Receipt/Plan/Input/Spec/Batch 均从现有 request-scoped Resolver 解析、重验和交叉核对。
不通过 next_action 的字符串、猜测 artifact_id 或全局可变字典寻找子输入。

`StepReceiptV1` 本身没有 child Input/Control ref；Batch 4 应保留实际生成的 child artifacts，
但本草案不要求在 Batch 4 擅改已冻结 StepReceipt 合同。

宏状态没有合法的 LoopReceipt slot：`execution_batch_refs` 只能放 BatchV2。
本提案明确采用 **AgentRunStateV4 / AgentRunStatePatchV4 的兼容扩展**，增加可选、
Execution-owned 的 `execution_loop_evidence_input_ref`，只接受上述 manifest schema；V3
状态仍不接受该字段或新 Evidence 版本。同一个 dispatcher 和 reducer 内核继续运行：

- 未设置 handoff ref 的 V4 保持原 V2 Bundle/Catalog/Input 白名单和拒绝；设置后才允许精确的
  V3 Bundle/Catalog/Input 组合，禁止旧/新版本混搭。reducer 只检查字段归属和封闭的 schema
  组合；实际制品、Request/Plan/Grant/lineage 闭包仍由原 Resolver 和对应节点深度校验。
- handoff ref 只能由 Execution 在本次循环结束时首次设置，之后不可覆盖；每个内部 Step 只存
  原 artifacts，不能改宏 root Plan/Input/Control，也不增加宏 round/replan 次数。
- `append_execution_batch_refs` 仍只追加唯一的原 BatchV2 refs，reuse 不重复追加；不往该槽位
  塞 manifest/Receipt，也不把子 Batch 改名为 root Batch。
- 本批不新增动态循环后的 Delta 恢复路径。若证据需要补充，保留当前
  `EVIDENCE_BOUNDED_DELTA_UNAVAILABLE` 等明确退出；不能覆盖 handoff ref 冒充恢复。
  原单 Batch 路径正式 Delta 的次数、Plan/Input/Control 同步推进及预算门禁保持原样。

这是明确请求批准的加法字段及有限版本分支，不更换宏状态版本、不放宽通用 reducer、不建立第二个
生命周期。共享内核如需识别新字段，必须按 V4 schema 限定，原 V3 及未设置 handoff 的 V4
拒绝测试必须保持原样；未批准前不改宏 reducer。

ControlContext 目前 codec 仅允许 Execution 消费。Evidence 不应为“方便检查”取得通用执行控制权；
若确需读取它的字段，只能另定义最小只读证明投影并说明必要性，不能直接放开该 codec。

### 4.2 Evidence 多来源合同

拟新增 `GovernedEvidenceBundleV3`、`RequirementCoverageV3`、`EvidenceSufficiencyDecisionV3`、
`EvidenceCitationCatalogV3` 的版本化定义；继续复用现有 Candidate/Item/安全 Citation，不另造身份体系。

- Bundle 保留 root Plan 与有序、唯一的原 child source bindings/Batches，不能把 candidate.plan_ref
  改成 root Plan。每个 Item 必须解析到它自己原始 Batch、Envelope、Spec 及 payload 成员 hash。
- Coverage 绑定原 root 需求和**精确的多个 source_query_refs**，覆盖期和所需月份从原目标确定，
  不是从末次窄查询的窗口反推。状态/单位/时区/粒度/去重键/DQ/Metric 定义继续确定性校验。
- 不同 child 仅允许时间窗口收窄；指标/维度定义、来源、绑定、Grant、行列策略、release/profile、
  时间角色、状态口径及水位必须保持获准的一致闭包。Receipt hash 不能替代这些字段核对。
- 将原 normalization 分别作用于原 child Batch，保留每份来源身份；把共享校验提取成同一个纯函数，
  不复制一套“动态专用、标准更低”的验证器。
- Citation 仍由 Evidence 产生一个完整且双射的安全 Catalog，Delivery/Vue 不自行重新映射。

以下字段使“保留全部原事实”和“每个事实只计算一次”同时可校验，不创建重写了来源的伪 Item：

| 新容器 | 最小字段/沿用字段 | 闭包 |
|---|---|---|
| `GovernedEvidenceBundleV3` root | 原 `bundle_id/revision/parent_bundle_ref`、Request/Plan/Grant/lineage/Directive、`built_at`；新增 `source_manifest_ref`、`source_manifest` | 嵌入 manifest 和 ref/hash 一致；root Plan 是用户原目标的 Plan，不等于每个 child Plan |
| Bundle 原来源 | `execution_batches`、`execution_envelope_hashes`、`query_specs` | 真实 BatchV2 与 SpecV2，按 child 顺序；ref 集合与 manifest 完全一致，不缺来源、不多来源、不合成 Batch；每个 Batch 保留自己的 Plan |
| Bundle 根期间证明 | `root_query_spec: GovernedAnalyticsQuerySpecV2` | 从 manifest 绑定的真实 root Input 取得并核对完整 ref；恢复时重验原完整期间，不能把全年 coverage 改成末次十月；不嵌入 Application Input，也不改原目标/权限 |
| Bundle 原事实 | `original_items: tuple[GovernedEvidenceItemV2, ...]` | 所有 child 的原 normalization/admission 结果，身份和成员 hash 不变；限定总量沿用现有受控 Evidence/Resolver 上界，不按 Step 重新获得额度 |
| Bundle 采用事实 | `items: tuple[GovernedEvidenceItemV2, ...]` | `original_items` 中被选择的原对象，每个语义槽位一项；按原需求顺序排列，保留原 Evidence ID/hash，不生成 root 版本的副本 |
| Bundle 选择映射 | `fact_selections`：每项为 `requirement_id`、`semantic_slot_hash`、`selected_evidence_id`、`alias_evidence_ids` | 全部 original IDs 恰好分配一次；selected 与 alias 不相交，均可解析原 Item；`items` 恰好等于 selected 原对象；顺序和同值关系重算一致 |
| `RequirementCoverageV3` | 复用原指标/粒度/去重/维度/时间角色/期间/时区/状态/单位/DQ 字段及分类 IDs；将单 `source_query_ref` 改为非空 `source_query_refs` | 精确列出本需求全部 child Spec refs，并逐个证明仅窗口收窄；`matching/qualified/limited` 只计 selected IDs，所需月份取 root 原目标；alias 不增加 coverage 数量 |
| `EvidenceSufficiencyDecisionV3` | 沿用原 Request/Plan/Grant/lineage/Directive、Bundle/hash、requirements_hash、outcome/next_action/reasons；内嵌 CoverageV3 | 只绑定 BundleV3，保持原 sufficient/limited/insufficient/refusal 语义；缺失覆盖不能改写 root 目标 |
| `EvidenceCitationCatalogV3` | 沿用 `catalog_id/revision/bundle_ref/bundle/citations`，Bundle 类型固定 V3、Citation 类型仍 V2 | 对 `bundle.items` 的 selected Evidence ID 恰好双射；alias 的原 Batch/Envelope/Spec/成员身份由 Bundle 保留，不产生第二个可加总事实或前端重映射 |

`semantic_slot_hash` 只是原 typed 语义字段的确定性摘要，不能由模型提交、替代原字段验证或新建
权限体系。其输入包括 requirement、metric/version、维度坐标、自然月、时间角色/时区、粒度和去重键、
状态策略/单位语义、DQ 和原 source/profile/binding/Grant/lineage。只排除因时间窗口收窄而不同的
Spec/Batch/Envelope 身份；必须另外证明这些原 refs 均属于同一获准来源闭包。
不同数值、null-state、freshness 或口径仍必须显式比较，不因摘要相同而归并；任何 source
limitation/warning 都必须进入 Bundle/Decision/Input 的限制闭包，alias 也不能成为丢弃限制的途径。

首版不新增 Conflict 制品：检测到同语义槽位异值或不等价来源即返回既有 typed refusal，保留原
执行制品与安全原因；不构造假 `covered`，也不把 V2 明确拒绝的 `conflicted` 塞回 V2。

### 4.3 Evidence → Analysis 的必要适配

建议明确版本化为 `AnalysisInputV3`，表达 root 请求与多来源 Bundle/Decision 的新闭包；
不把 V2 的单来源语义默默改成多来源。分析策略、Verifier、Snapshot builder、确定性计算
仍为现有实现，只增加对获准新输入版本的显式处理，不新增另一套分析服务。

- 从每个 Item 的原 Envelope 解析同一已证明水位；未知或不一致一律拒绝，不能取 min/max/current time。
- 将 period_sum/comparison 的“单 QuerySpec”断言，在新版本中替换为“同一个已验证来源等价组中的
  精确 Spec 集合”；旧 V2 分支保持同 Spec 原约束。不能仅删掉该断言。
- CalculationLineage 继续引用原 Evidence/Observation IDs、成员 hash 和确定顺序，所有数值仍由
  原计算内核得出；DataView、Findings、聊天和 ReportSnapshot 共享同一已验证 Snapshot。
- `AnalysisInputV3` 沿用 V2 的 root refs、DirectiveV2、handoff_mode、budget、limitations/conflicts
  和时间字段；只内嵌 BundleV3/DecisionV3，精确绑定其 refs。`evidence_data_as_of()` 查全部原
  Batch 的 Envelope，包括 alias，必须同一个已证明水位；不建立新的 Analysis 主链。

### 4.4 冻结的版本兼容策略：只新增来源和输入版本

**本提案选择保留现有 Snapshot/Output/Delivery/Report 版本号，明确扩展有限输入合同。** 新增
manifest、BundleV3、CoverageV3、DecisionV3、CatalogV3、AnalysisInputV3；不连锁新建
SnapshotV4、AnalysisOutputV3、DeliveryPlanV3、AnswerViewV3 或 ReportSnapshotV5。

| 现有类型/入口 | 批准后精确接受范围 | 保持的拒绝/身份 |
|---|---|---|
| `AnalysisInputV2` | 原 BundleV2 + DecisionV2 | 原字段、hash、单 Batch/单 Spec/水位/限制作法不变；拒绝内嵌 V3 |
| `AnalysisInputV3` | BundleV3 + DecisionV3 + 经校验的 manifest/source/fact-selection 闭包 | 拒绝 V2/V3 混搭、未知 schema、失配 root/child refs 或不完整原需求 |
| `VerifiedAnalysisSnapshotV3` | `analysis_input` 明确为以 `schema_version` 分派的 `AnalysisInputV2 \| AnalysisInputV3` | InputV2 只匹配 V2 Bundle/Decision refs；InputV3 只匹配 V3 refs；候选集仍 V2、verification result 仍 V3；所有 ref/hash、重新验证、Claim/Calculation/限制闭包继续执行 |
| `AnalysisOutputEnvelopeV2` | 原 SnapshotV3；`analysis_input_ref` 仅 V2 或 V3，且必须与该 Snapshot 内嵌输入精确相等 | 不接受任意 schema，不放松 Evidence IDs、verified content、数值、data_as_of、root provenance |
| `DeliveryContentInventoryV2` / `DeliveryPlanRequestV2` / `DeliveryPlanV2` | Bundle ref 只扩为 V2/V3；Catalog 明确 V2 或 V3，与 Snapshot/Input 的对应版本及嵌入内容逐项匹配 | 同一份 Snapshot、原 Claim/Calculation/DataView/安全 Citation IDs；组件选择和版式不变 |
| `AnswerViewModelV2` | 原 DeliveryPlanV2/OutputV2/SnapshotV3；构建函数接受匹配的 CatalogV2 或 V3 | AnswerView schema、blocks、citations、SSE/历史持久化结构不变；不向 Vue 暴露 source manifest/控制面/raw rows |
| `ReportSnapshotV4` 及原投影/导出/恢复 | `citation_catalog_refs` 只扩为 CatalogV2/V3；每组已解析 Output/Snapshot/Plan/Catalog 仍严格对齐 | AnalysisOutput ref 仍 V2、VerifiedSnapshot ref 仍 V3、DeliveryPlan ref 仍 V2；冻结值/限制/来源不重查、不重算；拒绝混配 Catalog |

没有发现迫使上述下游另升版本的数值或 Claim 语义障碍，但存在以下**必须修改且不能省略**的真实
硬校验。它们是本次显式兼容扩展的审查点，不能仅放宽注解或删除校验：

- `claims_v3.py:249/266/290` 内嵌类型、深度重验与固定 refs；`:906` factory 仍强制
  `AnalysisInputV2.model_validate()`；`:615/:834` 单 Spec 断言。应按精确输入版本分支，V3
  校验 coverage 的已证明 Spec 集合；V2 保持原断言。原纯计算和 V2 Claim/calculation 兼容验证继续复用。
- `analysis_verification_v3.py:122` 与 `application/structural_analysis_strategy.py:70`
  同样强制 V2 重解析。采用同一封闭的输入分派函数，始终重新验证原 DTO，不用 `model_construct`
  或自由结构对象绕过。`AnalysisCandidateSetV2` 已用 versioned 输入 ref，无需另升版本。
- `analysis_output_v2.py:355–360` 固定 InputV2 ref；改为与已深度验证 Snapshot 的 V2/V3
  输入一致，而非孤立地把允许集扩大为任意 versioned ref。
- `delivery_v2.py:132–133` 固定 BundleV2 ref，`:159` 的 Catalog 内嵌类型及其构建函数、
  `answer_view_model_v2.py:332/:429` 的 Catalog 参数必须一同支持有限 V2/V3；原内容清单、
  Citation 与 DataView 的闭包不减少。
- `domain/reporting/snapshot_v4.py:307–327` 的 Citation ref 白名单以及
  `application/report_snapshot_v4_projection.py:275` 强制 CatalogV2 重解析必须同批适配。
  Snapshot DTO 本身只存 refs，不能单凭 schema 证明组合；投影/导出恢复解析后仍要逐组核验
  Catalog Bundle 等于对应 Snapshot 的 Evidence，不可把两个合法但互不对应的制品配成报告。
- `state_v3.py:211/216/226/:627–640` 是 V4 复用的 refs 校验点；只允许 §4.1 的 V4
  handoff 分支，不扩大 V3 或未设置 handoff 的旧分支。Resolver codec 按各精确 schema 注册，
  不以通配符或“所有未来 V3”代替版本闭包。

旧制品不重写、不重新 hash。未设置新字段的旧状态及所有既有 V2 Input/Snapshot/Output/Report
样例应原样可解析；新增可选字段不得改变旧制品 hash/patch hash 的定义。若复用模型默认序列化会
改变旧 hash，必须用精确旧版本投影保持旧字段集，而不是重签旧 artifacts。此兼容测试是实施门禁。

## 5. 跨 Step 覆盖、重复和失败规则建议

以下建议属于本合同批准内容，不能由 LLM 或 Delivery 临时决定：

1. 原全年目标只得到十月：不得 sufficient；保留 missing coverage，以 typed insufficient/refusal
   收口，本批不新增动态 Delta 恢复，不把目标改成十月。
2. 两个不重叠半年、语义/水位完全一致：按原完整月份需求联合覆盖，计算只消费每个月一次。
3. 全年 + 十月重复查询：保留所有原来源追溯，采用确定性、可重验的事实选择映射；相同语义槽位的
   Decimal 值、null-state、freshness 和语义闭包完全一致时只计算一次。先验证全部来源，再按
   **首次实际成功执行的 Step 顺序**选择原 Item；同一 Step 内按原 Batch result 顺序和原
   payload observation 顺序打破平局。其他相同原事实按该顺序保留为 `alias_evidence_ids`；
   reuse 不成为新候选。不能按最新 Step/时间戳、artifact_id/hash 排序或模型偏好选择，也不能
   发现首值后停止比较后续来源。不能直接复制 Item、按批次计数或把同月相加。
   若同值来源带有更多 limitation/warning，全部限制仍需传递；该组任一原事实为 limited，则
   coverage 中被采用的 selected ID 必须按 limited 分类，不能修改 selected 原 Item 来隐去来源。
4. 相同语义槽位值冲突、水位不同、部分口径变化：首版显式拒绝/保留冲突，不自动选最新、不取平均，
   不由模型裁决。现有 V2 coverage 明确拒绝 conflicted（`evidence_v2.py:474`），必须用新版本
   明确表达拒绝，不能谎报 covered。
5. 首版只有 `stop_reason=completed` 且全部实际 executed child 校验成功，才进入多来源充分性
   判断；completed 本身仍不保证 sufficient。取消、撤权、校验/权限失败、tool_failed、
   budget_exhausted、no-progress、planner_unavailable、澄清或无可用工具，保留相应 typed
   终止/澄清结果，不因已有部分数据而生成已验证分析。empty 仍按原结果合同的缺失/拒绝处理，
   不能升级为成功。更宽的部分交付规则需另确认，不沿用标准报表特例。
6. Evidence 不调用工具。本批保留现有 typed Delta/refusal 语义及最多一次的原门禁，但不新增动态
   Loop 的 Delta 恢复；缺覆盖时明确退出，不宣称一次补查已打通。若以后另批补齐恢复，仍必须由
   原 orchestrator 调用 Execution，复用全部 Step 同一个 Controller/deadline/cancellation，
   不能重新获得预算或绕过 root Plan/Input/Control 同步推进。

## 6. 预期文件影响范围

以下为审查范围，不表示所有文件都要重写；新增类型只放在明确合同位置，不移动旧实现。

| 范围 | 当前真实文件/拟新增文件 | 必要改动 |
|---|---|---|
| 新交接合同 | 拟新增 `domain/agent_run/execution_loop_evidence.py`；`docs/api/execution_loop_v1.md` | 版本化 source bindings/receipt 闭包与 Stage 权限 |
| 新 Evidence 版本 | 拟新增 `domain/agent_run/evidence_v3.py`；复用 `evidence_v2.py` 的纯 normalization/Item/Citation | 多原 Batch、根需求 coverage、来源等价/选择映射及拒绝闭包 |
| Analysis 输入 | 拟新增 `domain/agent_run/analysis_input_v3.py`；保留 `analysis_input_v2.py` | 精确新输入、水位解析；共享原语义/限制检查 |
| 当前宏状态/派发 | `domain/agent_run/state_v3.py`、`state_v4.py`；`application/current_five_layer_runtime.py`；`governed_analytics_five_layer_nodes_v4.py` | V4-only 可选 handoff ref、封闭 V2/V3 refs 分支、旧 hash 兼容及同一 Evidence 节点分发；不得放宽 Delta/Plan/Input/Control |
| Evidence 入口/制品 | `application/governed_sales_evidence_pipeline.py`、`governed_sales_artifact_codecs.py`；拟新增窄适配器 `application/execution_loop_evidence.py` | 精确解析 child 依赖，复用原入口检查与 Resolver；注册仅需的 codec/stage |
| 唯一 Analysis/Delivery | `application/governed_sales_analysis.py`、`structural_analysis_strategy.py`；`domain/agent_run/analysis_candidates.py`、`analysis_verification_v3.py`、`claims_v3.py`、`analysis_output_v2.py`；`application/governed_sales_delivery.py` | 封闭 InputV2/V3 分派、原 SnapshotV3/OutputV2 精确 refs 分支及共享计算校验；避免重复计算 |
| 下游兼容检查 | `domain/agent_run/delivery_v2.py`、`answer_view_model_v2.py`；`domain/reporting/snapshot_v4.py`；`application/report_snapshot_v4_projection.py`、`report_snapshot_v4_export.py`、`report_render_service.py`；原报告协调器/恢复路径 | 精确 CatalogV2/V3 参数/重验及有限白名单；逐组闭包匹配；保留原版本、视觉和输出体系 |
| 合同镜像/文档 | `packages/shared-types/src/execution-loop.ts`、`index.ts`；拟新增最小交接 refs 镜像；相关 `docs/api/`、系统操作指南和综合方案 §18 | 发布实际新边界，不向 Vue 暴露 raw rows/内部控制面；不能声称当前已有完整内部 Evidence/State TS 镜像 |

不用新增 SSE event、UI 模板、模型用途/外发许可、数据库表、索引或独立功能开关。
复用 `FF_V2_DYNAMIC_ANALYSIS_EXECUTION_V1` 的现有真实边界，关闭后仍走原 V4 单查询/单 Batch 路径。

## 7. 批次、反例及最小门禁（均待实施）

| 小批 | 输入 → 输出 | 最小检查/反例 |
|---|---|---|
| B5-0 合同冻结 | 真实调用链 → 负责人确认 §4 的字段、有限版本分支和 §5 的规则 | 采用本文确定策略，不另留 Snapshot/Output 版本决策；每个字段可追溯；旧版本保持拒绝 |
| B5-1 来源交接 | Receipt + 原 child 制品 → 精确 source manifest | 缺失 child Input/Spec、错 Plan/hash、跨 Request/Grant/Profile、越原时间范围、错复用目标均拒绝；reused不再计数 |
| B5-2 Evidence 归一化 | 真实来源集合 → 一个多来源 Bundle/Decision/Catalog | H1+H2 完整；仅十月不足；全年+十月不重复；首成功选择、alias 完整且限制不丢；调换映射/伪造首成功/漏掉后续冲突拒绝；同月异值/水位异值/部分失败拒绝；不得更改ToolResult plan_ref |
| B5-3 Analysis 接线 | 新 Bundle/Decision → 原 SnapshotV3/OutputV2 | 原总额/比较算子；错误成员/漏月/错单位/重复无法进计算；InputV2+BundleV3、InputV3+DecisionV2、Snapshot refs 不匹配及未知 schema 全拒绝；V2 原单 Spec 拒绝保持 |
| B5-4 原主链兼容 | 同一 Snapshot → 原聊天/历史/ReportSnapshotV4 | CatalogV2/V3 正例及交叉错配反例；原 SSE/AnswerViewV2 不变，数值/来源/限制一致；旧状态/ref/hash 原样解析；V3 状态或无 handoff 的 V4 不能接新 Bundle；开关关闭及原单 Batch/报表拒绝仍通过；不改冻结评测 |

现有可复用测试入口：

- `test_execution_result_contract_v2.py::test_batch_rejects_mixed_request_plan_runtime_or_scope`
- `test_governed_evidence_pipeline_input_v2.py::test_input_v2_rejects_missing_requested_month`
- `test_evidence_bundle_contract_v2.py` 的完整成员、重封成员篡改、coverage语义、Citation双射和Delta限制
- `test_analysis_input_contract_v2.py::test_request_plan_scope_and_runtime_must_match_bundle_and_decision`
- `test_agent_run_state_v3.py::test_bounded_delta_advances_plan_then_bundle_and_catalog_once`
- `test_agent_run_state_v3.py::test_delta_requires_execution_plan_input_and_control_to_advance_together`
- `test_agent_run_state_v4.py` 的原 reducer/版本兼容

本草案未执行这些反例，不能将静态拒绝位置写成新的红/绿测试成绩。
新实现先复现失败，再只修批准范围；冻结评测只复验，不改阈值或样例。

## 8. 验收限度、风险与撤回

实施审计补充：`domain/reporting/snapshot_v2.py` 是现聊天 Delivery 必经的中间封装，
`domain/reporting/historical_analysis.py` 是历史分析转报告的已有存储合同。两者仍引用原版本，
本批只补精确 InputV2/CatalogV2、InputV3/CatalogV3 兼容及深度校验，不改变字段和旧 hash。
此外复现既有简答转报告缺口：adaptive Output 有 findings，但 direct 聊天 Plan 不选这些 Claim，
报告投影严格遵守 Plan 后得到空叙述并拒绝。此问题归后续既有 Batch 6 的展示决策，
本 B5 不放宽报告 `narratives >= 1`，不从完整 Inventory 静默取回未选 Claim，不改预算或版式换取通过。
测试需分别验证概览 Plan 的原报告兼容和简答转报告的未完成项。

精确来源闭包自查补充：manifest 必须保留 `root_query_spec_ref`，由 Execution factory 从实际
root Input 的原 QuerySpec 取得并核对；Bundle 的内嵌 root_query_spec 必须与此 ref 一致。
原 InputRef 仅有 hash，无法让独立 Bundle 验证器检查另一个内嵌 Spec 是否确属该 Input。
纯内存反例已证明：保持原全年 InputRef 和整个 manifest 不变，仅重封 Bundle 中的十月 Spec
及 coverage，会把原缺月结果错误标作 sufficient。运行 pipeline 原本仍读取真实 root Input，
本补齐保护序列化后相邻层独立验证；不赋予新时间范围或修改权限。
同理，AnalysisInputV3 对所有 original_items（含未选 alias）执行原 Directive 主体一致性检查，
不能只检查去重后的 selected items。两项均为既有批准来源完整性规则的闭合，不增加业务语义或新版本链。

B3 内置合成 producer 的 freshness 是 `not_applicable`，现有销售 Evidence 入口对此拒绝是正确的。
不能为了演示把它改成 wall-clock/虚构 known watermark。新来源合同/计算可用原测试 fixture 的明确
合成 Profile、水位和 typed Batch 本地验证，但这不等于真实业务数据或真实模型端到端验收。
是否增加可对用户展示的演示源准入，应单独确认；本提案不授予该能力。

主要风险是重复月份被重复计算、窄查询伪装全年覆盖、跨 Spec 口径漂移、错误根计划映射、
多个来源的水位/限制丢失，以及新 schema 只修改生产方而历史/报告仍拒绝。
新合同必须逐项保留可验证的拒绝闭包，不能以“数据相同”省略引用与权限检查。

撤回只关闭原动态执行开关并回到已验证旧路径；保留原 artifacts/审计/报告与其他窗口修改。
移除新 codec/adapter 的注册和精确本批 diff；不整库 restore/reset、不删除数据、不重建索引，
不做生产发布或回滚演练。本文无运行修改，当前无需撤回服务。

## 9. 提交一次确认的具体范围

请求负责人批准 §4–§5 所列**完整而有限的合同兼容修补**，包括：

1. 新 manifest/child bindings、BundleV3/CoverageV3/DecisionV3/CatalogV3/AnalysisInputV3，以及
   V4-only、Execution-owned、首次设置后不可覆盖的 handoff ref；不新增动态 Delta 恢复。
2. 明确的有限兼容策略：保留 SnapshotV3/AnalysisOutputV2/DeliveryPlanV2/AnswerViewV2/
   ReportSnapshotV4，原 V2 输入分支保持原样；新输入必须与新 Bundle/Decision/Catalog 匹配，
   所有匹配关系、成员 hash、权限和限制仍逐项验证，不允许未知版本或旧/新混配。
3. 以原 root 目标计算联合覆盖；同口径同值选择**首个实际成功执行**的原事实并保留所有原 alias
   refs，计算一次；限制不丢。冲突、水位不一致或控制失败首版拒绝，不按最新值裁决，不放宽部分交付。

本提案不再将 Snapshot/Output 版本策略留待开发时选择；批准即以此范围执行 B5 小批和对应
兼容门禁。若实施发现不能在这些有限合同内闭合，先报告具体反例及修改范围，不擅自增加新体系、
新版本链或扩大许可。当前批准已记录，后续实现和本地/真实验收状态统一写回综合方案，不把批准当作门禁结果。

真实业务里程碑 B 仍受真实数据来源、模型用途和输入/外发授权条件约束；本提案不扩大任何许可。
