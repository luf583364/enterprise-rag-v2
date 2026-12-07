# 第46轮后需求覆盖修复与第47轮固定诊断结果

状态（2026-11-04）：需求覆盖接线及本地回归已完成；已按本轮授权执行8个固定诊断、9次供应商调用，语义准确性未通过，两项真实覆盖诊断因服务拒绝未得到判定，因此没有进入四轮业务。测后协议修复已通过本地检查并同步到停机副本，未再次外发。没有切换模型、改发布配置、改 UI 或扩展文件操作。

## 实际完成到哪里

| 层次 | 当前结果 | 可核对证据 |
|---|---|---|
| 代码与受控贯穿 | 请求→候选→核验删减→补齐→实际交付覆盖已经接通；未知、未完成和技术失败分开 | 下方共享接缝及本地检查 |
| 真实语义对照 | 未通过：新增期间仍被支持，旧“给未来写信”仍被模型支持 | [独立逐例审查](integrated47-independent-review.md)、[原始调用与回包](../../../tests/dsh_comparison_runtime/coverage47-real/) |
| 真实需求覆盖对照 | 两例均是供应商拒绝，没有模型判定；不能记作遗漏识别或未知交付通过 | 同上 C01/C02 |
| 用户四轮任务 | 本轮没有执行；恢复条件仍未满足 | 原冻结标准不变 |
| 加载与清理 | 实测候选9987ec87；测后候选711b4105仅停机同步。全部本轮许可撤销，临时角色移除，进程退出 | [加载与数据库只读复核](evidence/request-coverage-real-loaded-cleanup-proof.json)、[进程证明](evidence/request-coverage-process-cleanup.json) |

实际配置为已发布 `deepseek-v4-pro`，`thinking=disabled`、temperature=0、max_tokens=393216；本轮没有改变配置。9次尝试中7次取得公开回答，已知 usage 合计19,775 tokens，另两次失败没有 usage，不能记零或称这是全部计费。R46用了原有一次协议修复，其余各一次；没有因语义失败重复请求。上述结论只针对当前配置和固定样本，不能推成模型所有配置均无能力。

合法改写、增加对象和明确新建议三例符合冻结判定。增加月份一例是实际假阳性：完整输入既包含“5月和6月”的候选，也包含“未记载6月”的来源，模型仍判支持。R46两次同样把“未来”判支持，正式失败只是另一单位缺引用造成的协议拒绝。当前状态例正确拒绝把历史记录扩写成持续执行，但未按预期区分 uncertain 与 unsupported。不能用最终 unsupported 或诊断 completed 掩盖这些差异。

## 已修复的共享接缝

原始失败与判定保留在 [聚焦检查](integrated46-focused-review.md)。原件“给未来写信”已作为真实反例保留；维保材料的缺失发生在候选，五个候选均已交付，不能归咎于 Delivery 丢字段。

1. 既有 AnalysisDirective 的完整请求及显式必需维度进入覆盖检查，候选的实际内容和当前准入 Evidence 一并绑定。请求片段与 Claim IDs 对应，隐藏原文前提、栏目或建议槽不代表已回答。覆盖任务使用原 attachment_analysis 模型用途单独计量；事实真假仍由原逐项核验决定。
2. 核验删除内容后重新计算覆盖。缺项进入同一个 draft review/revise 路径，允许限定来源内补充内容或修改指定的覆盖候选；需要补读仍走现有 Execution/Evidence。原表编辑不增加行、不重写旧单元格，取消与原修订次数限制保留。
3. 有依据的未知及所需资料可以形成实质交付；拒绝补齐或笼统“无法完成”保持 partial/limited，并逐项说明未完成。超时、越界和坏回包保留技术失败，不能伪造成事实不成立。修正了技术覆盖故障与相邻语义拒绝并存时错误开启修订的接缝。
4. Delivery 检查要求所绑定的全部已核验 Claim 是否实际出现在正文或表格中；仅引用或限制说明不算交付。投影丢失明确失败，不让模型改正确事实来补布局错误。正常核验删减则先回到上述内容修订路径。
5. 覆盖合同版本进入既有回答复用键，新请求不能把旧回答当作经过新检查的结果。历史对象没有新增字段时保持原序列化和 hash。

没有新增第二套规划、记忆、引用映射或语义真假核验器。内部覆盖回执及恢复字段记录在 [Analysis 合同](../../api/analysis_verification_v2.md)和[附件合同](../../api/attachment_full_text_analysis_v1.md)。必需的 registered_default/shared_available 维度若没有已解析内容，明确返回不可核验；没有新增注册模板解析能力。

## 本地验证及已知基线失败

- [覆盖合同与受控整链](evidence/request-coverage-runtime-final.xml)：29项通过。验证实际候选→Evidence→Analysis→Delivery、补齐有依据的未知、核验后缺项、拒绝补齐保持未完成、越界新增拒绝、技术失败不进入内容修订。
- [共享正文 fixture 与直接调用方](evidence/attachment-coverage-document-fixture-callers.xml)：130项通过，含历史复用、附件访问、文件事件和后续轮次。缓存键变化、鉴权审计和删除文件处理均保留。
- [修订和核验受影响复验](evidence/request-coverage-affected-final.xml)：覆盖草稿修订、原语义回执、失败分类及诊断发送限制。旧测试替身已补独立覆盖回执；未修改冻结业务预期或把技术失败改为成功。
- [边界组合检查](evidence/request-coverage-boundaries.xml)有1项既有配置基线失败：测试要求根 `.env` 的 bounded agent 开关为 false，实际已为 true。本轮未改 `.env` 或开关；其余取消、权限、非附件策略、定向读取、Delivery 等检查通过。没有用改配置或删断言把这项变绿。
- 保留[第一次受控运行失败](evidence/request-coverage-runtime-first.xml)、[组合检查首次失败](evidence/request-coverage-integration-first.xml)、[旧替身未适配导致的组合失败](evidence/request-coverage-integration-final.xml)及[缓存调用方首次失败](evidence/request-coverage-reuse.xml)。其中本次已修复的生产问题是 TimeoutError 分类和未完成状态；后续队列错位/缺端口失败通过测试替身适配修复，未放宽生产合同。
- 测后[协议及失败分类检查](evidence/request-coverage-protocol-final.xml)234项通过；[单项/批量具体修复反馈](evidence/attachment-alignment-repair-detail.xml)127项通过。检查有重叠，不累加成业务进展比例。这些检查不能证明下一次模型语义判定会改善。

这些是程序及受控内容检查，不证明模型能正确理解所有要求。实际两类行合并后的 Claim IDs 和导出单元格闭合沿既有真实导出组件验证；不冒充真实四轮用户任务。

## 固定诊断执行边界

固定输入和独立判定在 `tests/agent_acceptance/fixtures/semantic_coverage_focus46/`，原6例资产未改。另增两例覆盖对照：同一来源、请求和候选，仅第二例添加“无法确认＋需要补充记录”。输入、预期与来源文件各有 SHA，预期不进入模型。

已执行同一候选版本的6个语义任务（已知未来反例、合法改写、增加时间、增加对象、新建议、当前状态未知）和2个覆盖任务。授权上限16次，实际9次；预期没有进入模型。没有开展改前/改后对照，不能把差异归因于某次提示改动。

- 原件：`视频总结.docx`，原 SHA `c1b0fa0d50eb30675836b9af975db38a190ad032553da4a034e8f5979f3ff90b`，仅使用保存反例对应的真实来源。
- 纯合成 `synthetic_inspection.docx`：SHA `9fed9dea210a273d792e66fa0f31456fe2b35fa381422c0858f8a09dd8d74159`，单段巡检登记文字。[来源文件清单](../../../tests/agent_acceptance/fixtures/semantic_coverage_focus46/source-file-manifest.json)
- 接收方仅 DeepSeek，模型用途仅 attachment_analysis。沿用独立5128测试副本的已发布 Pro，不能自行授权、续窗或换配置。
- [诊断入口](../../../tests/agent_acceptance/semantic_focus46_execute.py)默认只离线预检；授权后在隔离副本用进程内 TestClient 走正常鉴权 chat、来源、Evidence 和模型接入。仅在正常 Analysis 接缝注入固定候选，无新增生产 API。所有非核验外发被阻断，HTTP发出前记录尝试，中断不自动重复。
- 真实调用前保存了三个零供应商调用的宿主失败：无用准备钩子、自然语言路由所需额外用途未获许可、把原DOCX哈希与解析正文哈希混比。均先停止并清理，再只修测试宿主。最终通过测试夹具注入固定的**非可信上游任务类型**，正常路由校验、鉴权、来源定位及 Evidence 准入仍执行；自然语言意图理解及完整 bounded agent 循环不属于本次诊断证明范围。正常 HTTP 尝试数因此不等于8，供应商固定诊断仍为8任务/9次尝试。原记录见 `pre-verifier-host-failure*` 及窗口旁三个 setup/block JSON。
- 固定案例的截至日期保留在断言正文，Evidence built_at 保持真实时间；没有把今天替换为问题所问日期。原始输入、回包、预期哈希和错误均保留。

## 测后已修复的协议问题，以及仍未解决的语义问题

1. 覆盖请求使用 JSON mode，但缺少显式 JSON 指令。已补入原提示，并保留原输出结构。供应商[官方 JSON mode 说明](https://api-docs.deepseek.com/guides/json_mode/)要求消息包含 JSON 指令；本次可确认请求构造不符合该要求。但错误响应正文未保存，不能确认这是两次拒绝的唯一原因。所有9次的输出上限相同，前7次成功，因此没有把输出上限当作根因。
2. `MODEL_PROVIDER_REJECTED` 原先映射成回包无效，现分别保留 `ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_REJECTED` 和 `ATTACHMENT_SEMANTIC_PROPOSAL_PROVIDER_REJECTED`；服务没有返回判定时不伪装事实不支持或覆盖不完整，也不开放内容修订权限。
3. 单项与批量核验原先丢失服务端已知的协议错误，只给一次修复请求笼统的 RESPONSE_INVALID。现只透传窄类型的服务端固定校验文本，例如正判缺少所选引用；模型任意错误文本、权限信息不随之转发。最终原因码、证据规则、语义负判及原一次修复限制不变。

这三项为测后本地修复，**没有真实复测，也没有修好已观察到的时间/对象关系语义漏判**。不添加“未来”、月份或文件专用拒绝规则，不再把加一句提示当作准确性已解决。

后续可选的最小验证是：在单独有效授权和正常配置门禁下，仅对同一固定样本改变一个主要因素，例如同一 Pro 的推理配置；或保持输入与预期不变，比较另一个经过发布的核验配置。两者本轮均未执行，不扩大到业务四轮。只有真实语义对照得到可解释结果、两项覆盖对照得到有效回执后，才恢复原四轮任务。普通对话与显式 Office 技能的能力边界沿[聚焦检查](integrated46-focused-review.md)保留，不声称任意文件操作已具备。

## 当前运行与回退

[实测前源码清单](evidence/request-coverage-source-manifest.json)记录16个源码文件和逐个回退副本，候选版本
`9987ec87beb87ab6f98048f7d53b57167deb1738fce29340480bf6c2557bec63`。
本次进程内诊断实载了其中15个模块并逐一匹配；`bounded_chat_agent.py`仅在副本中同步，没有在诊断进程导入，不能称完整 Agent 修订循环已经实测。自然语言四轮服务的最后实载仍是第46轮。

[测后源码与回退清单](evidence/request-coverage-post-diagnostic-source-manifest.json)记录4个后续变更及17个候选文件，当前停机候选版本
`711b4105491557fbbcdee5814db3d0b6389053c0f4be73a34d774478d6d48238`，没有再次启动或外发。可按清单逐文件恢复测前副本；模型发布配置未变，无配置回退操作。

本轮窗口为06:43:55—07:13:55 UTC，实际07:05:39 UTC已撤销8项许可并移除临时管理角色。[正常API清理记录](evidence/request-coverage-diagnostic-window.json)、后续只读数据库核对和进程证明一致；临时鉴权文件已删除。共享服务、业务数据、发布模型和根配置均未变。主任务仍未结项，不能以代码完成替代真实准确性和文件链验收。
