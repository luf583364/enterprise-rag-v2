# 办公已验证报告的来源与外发边界

- 日期：2026-10-23
- 状态：**PROPOSED — 待负责人审查；不是实施/外发授权**
- 归属：现有 Execution 办公执行器及不可绕过的模型出网控制面；五层主链不变。
- 关联：[办公 Agent ADR](2026-10-22-managed-skills-office-agent-v1.md)、[月度解读 ADR](2026-10-20-monthly-chat-explanation.md)、[出网合同](../api/network_policy_v1.md)。

## 问题与已核对依据

`OfficeSkillChat.materialize` 已能通过 `HistoricalAnalysisAccessService.require_exact` 读取当前仍有权访问的精确历史 Analysis，并由 `verified_report_text` 提取已验证 claim、数据视图、限制和 Evidence-owned citation DTO。读取授权不等于外发许可。

当前有三处明确拒绝：`OfficeSkillChat.start` 的 `requested_analysis_output_ref`；`ChatModelSources.__init__` 的历史分析请求；`ChatModelSources.require_office_inputs` 的 `verified_analysis` 来源。它们返回 `skill_analysis_egress_unavailable`，阻止将数据库派生内容冒充用户文本进入办公 Agent。

不能删除上述拒绝后复用 `analytics_summary`：

1. 月度解读 ADR 明确记录原单次授权已结束，后续请求不得继承。现有合同/开关存在不产生新的授权。
2. `analytics_summary_scope` 只支持单个销售月度指标和封闭投影字段；`verified_report_text` 包含 findings、数据视图、限制、引用，范围不同。
3. `AnalyticsSummaryInputV1` 固定单指标/单来源、快照/授权/lineage/当前 QueryEnvelope/prompt 哈希和过期时间。`ChatModelSources.for_model` 校验当前 request、actor、release、authorization revision；旧快照不能冒充当前请求生成物。
4. `authorize_egress` 将许可绑定 cloud/answer、精确目的地和实际请求正文哈希。DSH 多轮工具结果/候选内容会改变请求正文，原一次性 prompt 许可不能成为任意后续轮次的通行证。
5. `database_record` 当前仍禁止外发；普通 grant 不能覆盖这条拒绝。上传一个由数据库导出的文件也不会自动消除其来源和授权边界。

## 两个可选择范围

### 选项 A：一期报告先限定当前授权上传资料

复用现有 `owned_attachment` / `owned_text` 输入、原件与解析内容的来源闭包、当前上传资料外发许可、固定模型目的地、Agent 执行、实际内容验证及下载。界面明确为“根据本次资料整理报告”；不声称已接通历史受控分析。`requested_analysis_output_ref` 继续受阻。

优点：不扩大现有资料/接收方授权，可先验证文件交付。限制：不能完成用户从历史已验证分析选择报告的完整验收；上传内容也不能伪装成已由历史 Analysis 核验的经营事实。材料需保留其真实来源，不能为了试跑而复制真实数据库结果到无来源文本。

该选项是否纳入一期验收范围由负责人确认；本 ADR 不自动替换原始交付要求。

### 选项 B：另行审查历史分析的任务级来源许可合同

在既有历史读取授权和模型治理之间增加明确的服务端许可投影，默认仍拒绝真实资料；先用全合成 Analysis、临时身份/存储及隔离目的地替身验证合同。独立许可必须经负责人审查后才能实施/发布，真实资料外发需另有明确许可；不得复活旧 `analytics_summary` 的授权。

此选项维护责任属于当前出网控制面与 Office 接入模块。不开第二条编排链，不复刻 Agent，不新增业务记忆。未批准或关闭相应执行能力时，历史输入仍返回明确拒绝，现有上传资料路径继续工作。

## 可复用的接口与类型

| 现有接口/类型 | 复用职责 | 不能推出的授权 |
| --- | --- | --- |
| `AnalysisOutputArtifactRefV2` | 精确选择历史 analysis id/revision/hash | 不等于模型外发批准 |
| `HistoricalAnalysisAccessService.require_exact` + `CurrentHistoricalAnalysisScopeRevalidator` | 当前 actor、report capability、冻结来源与当前范围交集、查询规则检查 | 不授予新接收方或新用途 |
| `HistoricalAnalysisArtifactV1` / `VerifiedAnalysisSnapshotV3` / citation catalog | 已验证内容、冻结 scope、源版本、原 request/lineage、引用身份 | 不把旧 request/grant 伪装为当前授权 |
| `OfficeSourceV1` / `OfficeSkillInvocationV1` | 已有 verified_analysis 类型、源版本、原内容和投影文本哈希、精确技能 pin | 不以 source_kind 标签代替许可 |
| `ManagedSkillRunService` 输入快照和任务历史 | 请求/actor/session/pin/内容的持久绑定、当前输入再授权、取消/恢复/下载 | 旧任务状态 succeeded 不等于当前可外发/可下载 |
| `ModelRequestRuntime` / `ResolvedNetworkContextV1` / `PurposeDestinationBindingV1` | 当前批准模型、目的地、逐次网络授权及审计 | 不增开模型或改变业务出网策略 |
| `ModelCallSources` / `SourceAuthorizationV1` | 来源闭包、当前可读性与精确版本事实 | 不能把原始父来源丢掉后重标为 conversation_turn |

## 选项 B 所需的新合同内容（提案，不是已实现字段）

应另建服务端“历史 Analysis 办公投影许可”，不放宽 `AnalyticsSummaryInputV1`。命名和最终 schema 待审查。至少需绑定：

- 原始精确 `AnalysisOutputArtifactRefV2`、历史 artifact hash、verified snapshot hash、冻结授权范围/运行 lineage 的版本摘要。
- 新任务 request_id、run_id、actor/workspace/session、当前 authorization revision、当前 QueryEnvelope hash、当前源绑定版本、精确技能 pin 与模型网络 binding。
- 经批准的投影 schema/version/hash，以及可外发的 claim/calculation/data-view/citation ID 集合；不得包含完整 Evidence bundle、执行对象、原始数据行或 SQL。现有 `verified_report_text` 不能未经审查就当作外发白名单。
- 许可 ID、批准依据、用途、精确接收方、有效期、撤销版本和每轮 actual prompt hash。许可 ID 是当前服务端受控决策，不由客户端布尔字段或模型声明生成。
- 上传资料/用户指令/历史投影混合时，任务持久快照保存全部原始来源引用及版本摘要；以原始全量来源的当前授权闭包逐轮复核。单轮只读部分材料、候选文件或工具摘要不能缩小父来源闭包以绕过撤销。
- 工具结果/候选文件只能继承同一任务闭包；不能引入其他任务文件。多轮文本仍需有明确受控投影和派生规则，不将“来源集合未变”当成所有生成正文都已获许可的证明。

可在现有 Office invocation 和 Evidence/Analysis 输出类型不变的前提下，先设计这一控制面合同；当前不宣称必须改两层 DTO。若设计需要新增跨层字段（例如 Execution 工具结果携带投影/许可 ref，Evidence bundle 新增派生文件来源或 Analysis 验证票据），须明确相邻层输入输出、版本兼容和回滚，并遵守五层 ADR 的“两层合同变更需 ADR + 负责人明确审查”门禁。不得用无类型 parameters dict 暗藏新的跨层权限合同。

## 合成验证路径与解除条件

现有 `test_office_skill_chat.test_real_historical_analysis_materialization_preserves_values_units_and_citation_dtos` 可证明精确历史读取与撤权失败；`test_office_model_sources.test_office_analysis_is_not_reclassified_as_user_text` 是必须保留的拒绝基线；`test_analytics_summary_egress` 可复用其测试方法验证 request/prompt/purpose/destination 漂移，但不复用旧许可为办公授权。

选项 B 审查通过后，先用合成数据完成：当前授权正例；跨 actor/session/workspace、历史 ref/hash 被替换、源/接收方/查询权限撤销、过期、旧许可重放、工具结果来源漂移、未声明字段/资料、审计失败等拒绝例；两轮以上实际 SDK 请求不得只测首轮。再验证候选实际文件与批准投影中的事实/数字/引用对应，下载必须重新验源与权限。全合成通关不代表真实业务外发获得批准。

在新合同批准前，可继续选项 A 的隔离合成文件任务和其他独立模块工作。真实历史报告仍标记“来源外发许可未实现/未批准”，不得固定模板、Office API 或 Mock 成功替代真实 Agent 验收。
