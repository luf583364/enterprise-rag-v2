# P6 多目的报告制品首版合同草案

状态：**所有者已批准通用 HTML 首版；已默认关闭实现与定向验证，未启用，不代表 P6 整体完成。**

本草案只申请在现有 Delivery / ReportService / ReportStore 内增加一个 HTML 制品入口。依据 `AGENTS.md`、五层 ADR、`multi_goal_routing_v1.md` 和 P6 执行计划；所有者已批准的知识、目录、订单来源和引用规则继续适用。审批此草案不等于批准切流或产品清单数据源。

## 1. 范围与现状

此前 `GoalCompositeDeliveryProjectionV1` 只复用已核验章节；本次已改为持久制品 ready 后才标完成。首版增加 `GoalReportSnapshotV1`，在同一五层主链的 Delivery 边界消费封印结果；不新增编排器、检索、SQL、模型调用或事实计算。

不能把混合结果强制转换为旧业务报告：

- `ReportSnapshotV3` 限定固定业务月报及完整月份。
- `ReportSnapshotV4` 要求业务周期、指标、维度及固定 Analysis / Citation / Delivery schema；其展示合同要求非空 KPI、引用，纯目录无法满足。
- `ReportDeliverySnapshotProjectorV1` 用 `view.data_as_of or view.created_at` 补日期；首版不使用该投影。
- 现有 `analysis_result/ad_hoc` 选择销售模板；首版注册独立的通用章节模板。

## 2. 唯一入口与版本化输入

能力 ID：`goal_report_html_artifact`；所属层：Delivery；接口版本：v1。

拟在 ReportService 增加显式方法：

```python
create_goal_report_html(request: GoalReportArtifactRequestV1, actor: AuthorizationContext, *, remaining_duration_seconds: float = 10) -> GoalReportArtifactResultV1
```

`GoalReportArtifactRequestV1`（`goal-report-artifact-request.v1`）字段：

| 字段 | 类型与约束 |
| --- | --- |
| `composite` | 精确 `GoalCompositeDeliveryProjectionV1`，重新验证完整封印及各原 provider 投影 |
| `report_goal_id` | 原 RoutePlan 中精确且唯一匹配的 `delivery.report_request` Goal ID；多份报告按各自 ID 分别生成，保留各自依赖及状态 |
| `actor_context`, `runtime_snapshot` | 原 QueryEnvelope 的 typed 身份及完整运行快照，仅内部保存；当前会话/授权与原配置重核，不造 Envelope 或 Grant |
| `compilation`, `execution_batch` | 原完整 Compilation 与 Batch V1/V2，hash/Goal/node/scope/result 与原 status 封印一致，不切批次 |
| `knowledge_scopes` | 仅本报告原知识/目录依赖中实际 scheduled 节点的既有 GoalKnowledgeScopeV1，保存原 Release/content/index/profile 引用并精确绑定原 compilation/node/result |
| `requested_at` | 服务端带时区时间；在原 Grant 有效期内，不早于 composite.projected_at |
| `content_hash` | canonical SHA-256，包含上述完整输入 |

首版仅接受该 Goal 的 `output_intent=report`、原状态 `execution_disposition=delivery_only`、非空原 `depends_on_goal_ids`，依赖恰为已支持的知识、目录或订单目标。不能从其他 Goal 的成功结果补足依赖，不能隐式加入目标、传递依赖或合并另一请求。完整 route、Grant、ordinal、requirement 与执行批次封印不切片、不重签；原依赖集合不改写，章节按原 ordinal 排列。

独立目标失败可以使 composite 为 `partial`；只要报告的全部原依赖已核验、且整个请求没有授权/证据拒绝，报告仍可生成。任一报告依赖 `failed/blocked/unsupported/refused` 或证据不足，返回 `blocked/refused`，没有快照或文件。无报告目标、重复 ID、身份/封印不一致属于输入拒绝。

## 3. 快照与章节合同

`GoalReportSnapshotV1`（`goal-report-snapshot.v1`）是独立、不可变的报告快照，不继承旧业务 Snapshot。

| 字段 | 内容 |
| --- | --- |
| `report_snapshot_id`, `revision` | 服务端确定的 ID；首版 `revision=1`，同输入重试只恢复原制品 |
| `input` | 完整 `GoalReportArtifactRequestV1`，仅内部持久，不公开内部 Grant / 策略 / lineage |
| `source_goal_ids` | 精确等于原报告 Goal 的依赖 tuple |
| `sections` | 下述 tagged union，1–32 项，依原 ordinal 排序；每个原依赖恰一项 |
| `citation_catalog` | 原 composite 中本报告实际使用的 `CitationCatalogItemV1 / CitationProjection` 对象有序子集，保留精确原类型、ID、字段和相对顺序；不靠宽松 union 强转 |
| `data_as_of` | 首版固定为 `None`，无可证明的报告级统一业务时点 |
| `frozen_at` | 服务端生成时间，带时区；明确标注“报告生成时间” |
| `template_id`, `template_version` | `goal_report_sections_v1` / `1.0.0`，服务端选择 |
| `content_hash` | canonical SHA-256，覆盖输入、章节、引用、日期状态和模板版本 |

章节采用现有 typed Analysis entry 的精确副本，不解析 Markdown 来恢复业务结构：

| `kind` | `entry` | 准入与展示 |
| --- | --- | --- |
| `knowledge_facts` | `GoalAnalysisResultV2` | 仅 `verified`；按原 verified_claims 展示，不展示 rejected_claims 或预算等内部字段 |
| `document_metadata` | `GoalCatalogAnalysisEntryV2` | 仅 `ready/empty`；文档名、Release/revision 与内部 Evidence ID 不改；公开 Citation 为空 |
| `order_records` | `GoalBusinessAnalysisEntryV1` | 仅 `ready/empty`；完整复制批准 columns/records、原 Evidence/Citation 对应与原 limitations |

各章节另有 `source_date_state: Literal["unknown"]`。**首版不新增业务日期推断或新的日期准入合同**：目前这些 Analysis entry 不完整携带可封印的逐来源业务时点，报告显示“来源业务时点未在报告合同中提供”。目录说明其身份来自授权活跃 Release，不声称业务生效时间。该展示状态不撤销上游知识 Evidence 已执行的日期准入，也不修改原已核验 Claim 中的日期事实。

生成、上传、审核、执行完成时间和技术 revision 序号均不能填充业务 `data_as_of`，不造统一 period、指标或币种。将来展示结构化已知来源日期须另行提出版本化来源日期投影及原 Evidence 封印规则；本首版不预埋未经验证的 known 日期入口。

引用仅选择原对象；知识和订单引用仍使用同一 Evidence-owned Citation 身份。HTML 延续原 composite 的引用编号，对未选入报告的 Citation 可以保留编号间隔；不重新生成 Citation ID、不改 locator，不把目录 metadata 映射成 chunk。章节只展示批准字段，内部预算、候选、Grant、策略哈希和完整输入不进入 HTML。

## 4. 输出、原子持久与幂等

`GoalReportArtifactResultV1`（`goal-report-artifact-result.v1`）：

| 字段 | 约束 |
| --- | --- |
| `request_id`, `trace_id`, `report_goal_id` | 与完整输入一致 |
| `outcome` | `ready / blocked / refused / failed / unavailable` |
| `reason_code` | 固定安全原因；禁止原后端异常、SQL或内部授权详情 |
| `artifact` | 仅 ready 非空，类型 `GoalReportHtmlArtifactRefV1`；其余结果必须为空 |

`GoalReportHtmlArtifactRefV1` 包含快照 ID/revision/hash、`format=html`、HTML SHA-256、字节数、`media_type=text/html; charset=utf-8`、固定 renderer/template 版本。内部文件位置不公开；ReportService 提供受鉴权的报告 ID 下载路径。

同 actor、完整输入 hash、模板版本、renderer 版本组成幂等键。重试先校验同键快照和 HTML 哈希；相同输入复用，不产生第二份制品。只恢复封印结果，不重跑来源或 Analysis。

增加显式 `save_goal_report_html` / `read_goal_report_html` typed store 入口，复用现有报告服务的生命周期、审计与下载路径。现有 V4 row 绑定业务周期，不能填假周期复用；拟用独立 `goal_report_artifact_records` row，并以 Alembic 新 revision 创建：快照 ID/revision、actor/request/trace/reportGoal、schema、input/hash、snapshot JSON/hash、canonical HTML/sha256、byte_size、模板/renderer、幂等键、created_at。唯一键约束快照身份和幂等键。

快照、canonical HTML、哈希及请求归属在**同一事务**写入。生成与提交前仍核对原 Grant 最早有效期和当前生成权限。HTML 完整转义、无脚本/外部资源，使用现有严格 preview CSP。只有事务成功、恢复校验与审计成功，才返回 ready 或将聊天报告 Artifact 标 ready。渲染或持久失败不标记完成，不发布可用下载地址；事务失败没有半份报告。

同请求的报告渲染与持久共享总预算首版 10 秒，每份 HTML 最大 10 MiB；原订单行数、字段上限继续有效。多份报告按原 ordinal 在剩余预算内处理，不能每份重新取得总预算。超时/超限返回安全失败；不隐式截断。框架可恢复同键事务状态，但不启动后台隐藏来源查询或无界重试。

## 5. 下载鉴权与格式

读取/预览要求 `report.read`；下载 HTML 要求 `report.export`；生成要求 `report.generate` 和原报告 Goal 权限。复用现有 RBAC、身份状态、报告访问策略、完整性审计、CSP 与文件发送设施，并增加新快照类型的精确 dispatch。

每次预览/下载由当前授权服务按冻结完整 Grant / runtime 绑定核对当前 actor、角色/权限修订、workspace、data profile/source binding，以及每个报告依赖的 source/entity/row/field 权限和文档身份授权。旧 Grant、creator 关系或报告 ID 单独不构成准入。权限撤销、实例范围变更、profile 不匹配、当前准入不可验证时拒绝，不泄漏章节/文件。知识 Release 改变时，首版没有普通用户历史全文准入合同，不能自动授权旧文档报告。

新 `GoalReportArtifactScopeRevalidatorV1` 协议消费 `actor + GoalReportSnapshotV1 + action`，仅返回当前准入结果；由现有授权 reader 注入，不复用只认识 V4 业务报告的具体 revalidator。该重验是交付控制面的授权读取，不重新查询事实来源。仅复制已核验订单列不等于可跳过下载时的字段/行策略重验。报告查询 API 仅返回快照摘要与制品状态，不返回内部完整 input / Grant / Analysis 元数据。

首版只注册 HTML：`available_formats=("html",)`。PDF/CSV/XLSX 请求返回 `GOAL_REPORT_FORMAT_UNAVAILABLE`，不走销售模板、不生成空文件，不因现有 renderer 存在就声明可用。产品清单未批准真实来源及字段，不能通过报告制品入口导出。

## 6. 聊天接线与兼容

优先复用既有 `ArtifactDescriptorV1` / `ArtifactBlockV1` 的报告 ID、通用 snapshot ref、`version=goal-report-snapshot.v1`、ready/failed 状态与 HTML 格式字段。当前 composite 的报告章节只表示布局，不能代替持久成功结果；报告目标只有收到上述 ready 结果才宣布“报告已生成”。其他已核验目标仍可独立交付。

不能强转旧 `AnswerViewModelV1/V2`，也不能伪造旧 `DeliveryPlanV2` / `AnalysisOutputEnvelopeV2` 封印。实施时先检查现有 transport 能否独立承载原 Artifact descriptor/block；若原封印入口不允许，则保持旧 SSE，仅通过原报告查询/下载 API 消费新结果，聊天给普通状态文本，不宣称 Artifact UI 已完成。

若必须新增 typed Goal AnswerView 才能满足聊天 Artifact UI，需所有者另行批准新版本及真实 projector；同批同步 `schemas/events.py`、`packages/shared-types/`、前端 `types/events.ts`、`utils/sseParser.ts` 与回归用例。未经批准不新增公开事件/字段或将新 view 冒充旧版本。本 HTML 草案不批准新公开 SSE。

## 7. 失败语义与配置

| 条件 | 结果与事实边界 |
| --- | --- |
| 未开启/未注入新 store、renderer、当前 scope authorizer | unavailable；无制品 |
| 依赖失败、blocked、unsupported或未完成 | blocked；无制品，其他目标沿原交付结果 |
| 原全局拒绝、证据不足、越权、身份/封印/引用不符 | refused；无制品，不把拒绝降成部分报告 |
| 渲染/事务失败、10 秒超时、10 MiB 超限 | failed；无 ready/下载地址，安全原因并审计 |
| 文件或快照 hash 不符 | refused；完整性审计，拒绝预览/下载 |
| 未注册格式 | unavailable；不产生假文件 |

拟新增 `FF_V2_MULTI_GOAL_REPORT_ARTIFACT_V1`，typed 默认 false。依赖 `FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1`、`FF_V2_MULTI_GOAL_EXECUTION_V1`、`FF_V2_MULTI_GOAL_REPORT_DELIVERY_V1`；知识/目录/订单依赖仍各自受既有开关和准入约束。缺依赖启动校验失败，不借开关绕过治理。

批准实现后按 AGENTS 同步根 `.env`、`.env.example` 及两个 application YAML，开关上方中文说明用途、依赖、范围与回滚；按当前所有者要求全部保持 false。真实边界由新 ReportService 入口、读取/下载新类型的入口守卫。需要服务重启。关闭新开关恢复已有聊天章节交付，不创建或提供新 HTML 制品；既有旧业务报告路径保持原行为，已持久新记录保留用于审计，关闭时不删除。

## 8. 定向验收与审批边界

实施批次只跑受影响定向测试，不做 A/B、全量回归、真实模型验收或自动切流：

1. 三种原 typed entry 混合/纯目录/授权零订单结果可渲染；章节顺序、依赖集合、行列与原事实逐项相等。
2. 不相关目标普通失败且全部报告依赖成功可生成；报告依赖失败/unsupported、全局 denied/证据不足均无制品。
3. 跨 Goal/请求/actor/Grant/Release/profile/batch Evidence 或 Citation 偷用、切片重签、未授权字段和篡改 ordinal 均拒绝。
4. 目录无公开 Citation；知识/订单 ID、locator 和原引用顺序不变。unknown 来源时间与生成时间分栏；生成时间不成为 as-of。
5. HTML 注入字符被转义，无外部资源；报告使用新通用模板；PDF/CSV/XLSX 明确 unavailable。
6. 渲染失败、超时/超限、事务回滚、同键并发和重试证明不存在 ready 半制品；落盘恢复/hash 验真。
7. 撤权、角色/源/entity/row/field/profile 变化、知识 Release 变化时下载拒绝，且不调用事实查询或模型。
8. 默认 off、依赖缺失、开关镜像一致、enabled、disabled 回滚；旧报告/SSE 合同定向兼容；Alembic 升降级与非空数据保留门禁。

本次审批对象为上述**新 Delivery 内部合同、HTML 制品/存储/下载授权入口及独立迁移**，不修改 Evidence 日期准入、核心 Release 语义或旧业务 Snapshot，不授予未批准产品清单来源，不包含新公开 SSE 或自动启用。获批后仍须补 ADR、跨层合同及操作手册接线记录；实际完成状态以定向证据与所有者门禁为准。


## 8. 已实现入口与回退

- 原 ReportService / SqliteReportStore 精确 dispatch，独立不可变 0054 row；只有 canonical HTML 原子保存、当前授权重核及审计成功，才返回 ready。审计失败无 ready/link，可能保留完整私有快照；同键重试须再次核验和审计，不删除已提交快照。
- `GET /api/reports/goal-artifacts/{id}` 只返回制品引用；`/preview` 返回严格 CSP HTML；`/export?format=html` 需 report.export。非所有者或当前权限拒绝统一 404 并审计，未注册格式明确不可用。公开 SSE 不变，AnswerDelta 仅原预览/下载链接。
- 当前控制面重查完整角色/资源/运行版本、字段与行政策及活跃 Release；原 Grant 仅来源上界，不能单独授权过期制品。只读授权元数据，不查业务行或重新分析。
- `FF_V2_MULTI_GOAL_REPORT_ARTIFACT_V1` 在 FeatureFlags、.env、.env.example、两份 YAML 均 false，依赖执行与报告交付开关。部署先按原迁移流程准备 0054，配置变更需重启 API；关闭新开关并重启撤销生成/读取入口，保留已存快照。
- 报告聊天/API 专属 4 项、报告/续接/迁移三文件 18 项、配置/旧报告/8–10 容量 17 项通过；子集有重叠，全部合成/fake/临时 SQLite，不是模型/真实工具/浏览器验收。


最终定向追加：报告/订单五文件 101 项、权限/配置/旧报告/容量四文件 39 项、报告 Chat/API 5 项（含损坏制品显式拒绝及审计）通过；子集不相加。真实服务/模型 scope 尚不具备，真实验收未过。


未调度知识依赖不要求伪造 KnowledgeScope；按原 compilation 实际 scheduled 节点闭合 scope 集合，再由原依赖检查返回 blocked。新增真实 issuer/compiler/executor 边缘用例 1 项通过，成功独立订单保留，报告无 Snapshot/制品。
