# 推理配置接线跟进：源码与本地载荷验证完成

本轮没有供应商调用、资料外发、共享发布变更或5128启动。衔接现有[推理配置成果](../reasoning-selection-20261104/report.md)，不重建配置、规划或核验体系。源码与验证版本见[清单](evidence/reasoning-wiring-manifest.json)，标识 `b0128daceb49a8161ae64a0a05361785d7ca9cacbac9c52be0af93d0d7646ae2`；这是相关文件清单标识，不是Git提交或运行发布号。

## 已有接线与本次增量

现有成果已经将 `ModelEntryWriteV1.reasoning_effort` 经草稿保存、模型修订、不可变发布快照传到 `PublishedModelGenerator`。聊天请求的等级覆盖只作用于 `answer`，附件核验读取自身绑定的模型默认值。两个生成入口原来先应用旧协议默认值，再应用显式等级，实际最终载荷没有被旧 disabled 分支覆盖。本轮不把这个已有成果描述成此前参数丢失的修复。

本次具体代码增量：

1. `generator._apply_chat_protocol` 接收可选的受控 `reasoning_effort`，复用 `domain.model_access.reasoning.apply_reasoning`，统一显式等级的优先级。
2. `PublishedModelGenerator._prepare` 和 `complete_tool_turn` 都通过这个接缝传入模型等级，移除各自独立的后置覆盖调用。工具参数合并后仍再次应用受控协议，不能由工具消息改写模型设置。
3. 当前验收使用的 `dsh_comparison_verifier_binding34aux.draft_write` 原来没有投影新字段，会在备份/恢复时把显式等级丢成默认值。已增加该字段，兼容旧快照缺省/null；凭据仍为retain，服务端确认字段仍不回写。当前调用方 `coverage48_publish`、`dsh_comparison_close34` 共用这一个函数；没有执行它们的运行入口或重启旧窗口。

没有增加探针字段、缓存格式、模型配置项或UI。`None`仍保留旧默认分支：DeepSeek结构化/工具调用默认disabled，GLM-5.3原兼容low，Kimi原固定采样处理均不变。未知型号/不支持等级仍拒绝；DeepSeek启用推理时拒绝强制工具选择；私有推理仅用于受控assistant工具历史续接，原角色、大小、来源检查及普通答案/SSE隔离未改。

## 探针的准确边界

按[模型接入合同](../../api/model_access_v1.md)，当前 `ConnectionTestRequestV1` 只有连接、型号与受测用途信息。用途选择固定合成协议，基础探针不消费模型条目默认等级、发布输出上限或用途超时，指纹也不包含这些字段。它验证基础连接与固定响应能力，不是拟发布用途完整配置的重放。报告中“连接测试只验证连接”也不能理解为只要HTTP成功就放行：JSON探针必须返回布尔 `true`，字符串、数值或错误内容仍拒绝。

合同已明确基础passed不能证明所选推理等级可用或附件内容准确。本轮保留探针的既有职责，没有把基础探针伪装为启用推理的验证，也没有放宽检查。早期检查时曾考虑扩展探针参数；进一步核对合同后取消，相关三个文件与修改前基线逐字节一致。最终没有该扩展，也没有因此发起调用。

第48轮Flash实际返回 `{"ok":5}` 的失败原样保留。**本次接线不会改变该基础探针的请求或使它自动通过**；仍不能绕过正常发布门禁，也不能说该供应商失败已被修好。

## 本地贯穿与实际捕获载荷

[临时SQLite/API贯穿回归](evidence/reasoning-wiring-publication-final.xml)实际运行保存→GET→基础探针→校验→发布→读取发布快照→附件核验适配器，只有供应商HTTP传输被替换。真实网络调用为零。完整 `ModelRequestRuntime` 的权限路径另用既有回归验证，不把这一个测试说成完整聊天或四轮任务。

[安全请求载荷](evidence/reasoning-wiring-captured-payloads.json)来自该测试实际捕获值，不含请求头或凭据：

| 阶段 | thinking / effort | 输出上限 | 其他观察 |
| --- | --- | --- | --- |
| 基础结构探针 | disabled / 未传 | 64 | 固定JSON指令；字符串true拒绝、布尔true通过 |
| 已发布附件核验 | enabled / high | 97 | JSON mode；不传temperature；原提示完整；不超过请求2秒期限 |
| 已发布附件协议修复 | enabled / high | 97 | 同上；草稿已改max，实际仍读取发布high |

这里没有语义模型判断。`{"ok":true}`是传输替身的受控响应，仅用于证明参数、回执检查及配置隔离。

另外[协议/生成/工具历史回归](evidence/reasoning-wiring-protocol.xml)245项通过，含新增null、none、low、high、max在核验与修复载荷中的检查；[请求与来源隔离回归](evidence/reasoning-wiring-scope-final.xml)55项通过；[草稿投影回归](evidence/reasoning-wiring-draft-projection.xml)6项通过。分组不累加中途重复执行。第一次权限回归因Windows既有Temp目录ACL在夹具阶段失败，改用新建的仓库内临时目录后通过，原错误XML保留，没有改系统ACL或产品权限。

## 后续真实验证准备及加载边界

[配置候选及验证范围](evidence/reasoning-wiring-validation-plan.json)仅为离线准备，未获新窗口授权、未执行。候选复用原接收方及API型号 `deepseek-flash`，以low作为较低的启用档位待验证，不预称优于其他档位。模型默认值属于模型条目；现有Flash条目还用于answer，直接改它会扩大影响。因此准备使用既有机制创建独立模型条目，仅绑定attachment_analysis，保留原answer条目和其他绑定。模型写入体已通过现有DTO本地校验，ID只能来自正常保存响应。

冻结输入、原预期和语义提示不变；后续范围仍先两覆盖、六固定语义，合格后两保留案例，每例一次、不因误判重复调用。基础门禁失败停止，技术失败与内容失败分别留证；真实执行需新的明确许可，不能使用已关闭窗口。这里没有批准新的业务请求，也没有依据声称下一次基础探针会通过。

独立库只读核对仍为release `ee0117a1d5844551a7aec37b25b109d4`、activation36、draft64；旧停机候选 `a1a2ac61…` 未被同步覆盖。共享及独立服务都没有加载本次源码。未来真实执行前应按清单同步完整推理配置依赖并核对加载，不能只拷贝一个协议函数。

回退只撤本轮两个运行文件的接线增量及验收投影增量，保留并行推理功能；不整文件覆盖其他任务修改。[本轮编辑前基线](evidence/reasoning-wiring-baseline/manifest.json)供审阅，不是自动覆盖指令。当前不涉及发布回退。

尚未完成：真实推理配置可用性、语义准确性、覆盖请求的供应商接受性、原四轮文件任务。此次没有测试前端、手机布局或全仓回归；局部载荷正确不能替代这些结果。
