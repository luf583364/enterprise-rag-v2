# Integrated34：代码已加载，正常发布门禁失败，业务未执行

## 随后的限定授权与真实门禁结果

用户随后明确批准两份文档最多45分钟、最多6个业务请求，固定授权截止06:43:30 UTC、业务硬停止06:42:30 UTC。额度只包含原三轮、冻结消防样本首测及最多2个有真实失败依据且经父任务明确指令的受影响复验；不包含主动注入失败的演示。下方原准备记录中受控故障方案不属于本次执行授权，未实施。

实际在正常发布门禁阶段停止，业务请求为0/6，原R1/R2/R3和新样本均未执行，未上传新附件、未续原件许可或恢复临时角色。首个普通回答合成探针通过；结构化用途探针收到 `{"ok":;true}`，被严格JSON解析拒绝。父任务批准仅一次同参数重测，实际返回 `{"ok":using}`，再次拒绝后停止，没有第三次尝试。两次 finish_reason 均为stop，completion分别6和5 tokens，非输出截断。请求均明确要求合法JSON，实际发送response_format=json_object、thinking.disabled、max_tokens64。原失败test与原响应独立保留。

仅完成未发布草稿的正常恢复：active仍 `6b5f2255a75b473eb4c12879793a80de`、activation35；draft revision60，与变更前草稿语义严格相等。临时管理角色仍不存在，两条原件grant仍REVOKED。本轮没有成功发布，因此不需要回退活动release。代码34继续保留。只读排查未发现请求构造、捕获器响应改写或残留故障注入的证据；不能据此虚构修复理由或绕过门禁。

当前证据为 `evidence/dsh-comparison-integrated34-batch-ledger.json`、`*-probe-failed-wire.json`、`*-probe-retry-wire.json`、`*-verifier-pro-review-required-probes-failed-batch1.json`、`*-verifier-pro-review-required-probes.json`、`*-verifier-pro-review-unpublished-restored.json`。探针共3次（含唯一重测），与业务请求分别记录。

## 原加载准备记录

2026-11-03 13:56，独立 API 5128 已加载批准的两个文件，PID 11008，health HTTP200。只重启本任务 API；5198 与共享服务未修改。没有业务请求、模型探针、配置发布、角色恢复或资料许可变更。33 的原始失败、历史及清理证据保留。

## 加载与控制状态

| 文件 | 实际导入 SHA256 |
|---|---|
| application/bounded_chat_agent.py | `e21c618dfcda985bebe1ecac69a8f8e06c5f0d653468d379dbd71e425eb95f10` |
| application/attachment_semantic_entailment_verifier.py | `b13ae486b027562f4c54fadf9580a3bd92c9fd06e153fc6b99ba735ef925fed1` |

导入路径均为 `tests/dsh_comparison_runtime/ws/apps/api/app/`。同步前已核全部原实载模块对应的快照文件未漂移；33 的 review 与 draft 两个关键文件在根目录、快照、实际导入之间仍分别为 `08d715bb…`、`6b3bd6a9…`。本次只备份并复制上述两个目标文件。

模型 active 仍为 `6b5f2255a75b473eb4c12879793a80de`，activation35；draft revision58，草稿字节摘要与加载前一致。独立 `.env` 与安全模型传输记录文件摘要也完全未变。临时资料管理角色不存在，原件 answer 与 attachment_analysis 两条 exact grant 均为 REVOKED、revision2；原到期时间05:46 UTC亦已过去。本次加载不能授权任何资料外发。

初次健康检查受到本机网络访问限制，随后按允许的本地只读健康检查完成 HTTP200；没有将访问限制误记成应用故障。来源清单和实际加载证明分别为 [source-manifest](evidence/dsh-comparison-integrated34-source-manifest.json)、[loaded-proof](evidence/dsh-comparison-integrated34-loaded-proof.json)。

## 修改边界及尚未证明的结果

read_attachment 面向主模型的结果移除重复 aggregate text，保留 read_chunks 全文和已有元数据；服务器读取状态及兼容路径不变。主提示要求每条 recommendation 对应一个独立动作。核验的同一次输入增加候选列表与子项计数；它不是源文件主题计数，也不确定性改写自然语言中的数字。

父任务交接的本地检查分别为 execution 72 项、verifier 双调用方188项，不合并成独立覆盖数量；33真实输入的离线等值证明见 `evidence/integrated34-offline-input-equivalence.json`。这些证明不代表模型一定正确计数、不代表表格修订已在真实模型上触发、更不代表原三轮内容验收通过。

## 仅代码回退方案（未执行）

两个旧文件已原样备份到 `tests/dsh_comparison_runtime/code-rollback/integrated34/` 下对应仓库相对路径。按 source-manifest 的 before_sha256 核对后恢复这两个快照文件，仅重启自有5128并核实际导入哈希，即回到33代码；不改模型发布、草稿、角色、许可、其它文件或旧证据。当前保留34代码，未执行回退。

## 待授权的单次验收计划（未执行）

所有真实请求仍以每请求最多3次主调用、300秒为上限。固定资料范围、明确时限与取消守卫必须在请求前确认；不因本计划或普通本地开发授权自行恢复资料许可。当前没有准备任何新上传或新 grant。

1. **原文件三轮。** 在明确原件窗口后，用正式员工入口重新执行原R1，不复用旧答。独立检查四栏目、实际源主题、限定词、事实与补充建议的区分；只在依赖可用时发送原R2。预先按本轮实际R1已交付建议列出覆盖要求，核对本轮完整Excel。只有本轮基表可用才执行原R3，按本轮实际表预先确定全部表达/逻辑相关行，不固定旧行号或数量；逐格、原列样式、补充标准标签、下载哈希、刷新历史及真实页面三态分别留证。任一必要依赖失败即停止后续，不另开重复批次。
2. **新合成消防登记单首测。** 此项仍缺新资料外发授权，不能沿用已失效的旧条件许可。获明确授权后，按已冻结 DOCX 和自然问题各执行一次，不改样本或看结果后重试。模型输入仅原DOCX与冻结prompt；source JSON 中的 expected 路径、摘要及离线预期不能整体传模型。独立判断计划/实际差额、不同口径可比性及真正同口径冲突，保存首结果，无论成功失败。
3. **受控 record 修订机制测试。** 单独列为故障机制实验，不冒充正常三轮或新样本质量。准备可审阅的独立测试封装，在原预算内固定一次 record 候选/核验失败条件，保存注入点、原值、失败反馈、剩余预算、真实模型修订与再次核验的完整轨迹；不修改源文本、不伪造正常用户答案、不放宽核验、权限或引用范围。具体注入封装尚未实施，也未获新增资料许可；先本地证明仅影响此实验，再依批准范围执行一次。不能预先声称已真实验证。

后续若批准临时 Pro 核验用途，仍须正常必要探针、校验与显式发布，其它绑定保持不变；结束正常回退配置及草稿、撤销临时管理能力与许可，核对旧新下载及历史。探针成本与业务成本分别记录。五份聚合报告由父任务统一维护，本次没有修改它们。
