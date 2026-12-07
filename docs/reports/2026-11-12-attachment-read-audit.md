# 聊天附件按需读取与定向补读接线核对

## 结论与范围

当前源码已接通“受控附件引用 → 分段读取 → 提交候选 → 核验反馈 → 原 Agent 循环补读或修订 → 再核验与交付”。并非只有上传后一次性总结，也不需要另建执行流程。

但这里的按需读取是**从已保存的解析清单选择文本**，不是按任务重新解析原件指定页。首次解析漏字、图内信息未识别，以及清单被截断的正文，不能靠当前 read_attachment 自动恢复。

本次检查基于 HEAD `266cb23b` 加当前工作区修改；不是该提交的干净快照。未修改业务代码、配置、正式索引或共享服务。此前知识库候选索引的解析实验，不能替代本条普通聊天附件链路的验收。

## 实际调用链

1. `apps/api/app/application/bootstrap/container.py:701` 装配 ChatAttachmentService，复用 `infrastructure/ocr/factory.py:116` 的解析器路由。上传后先解析，保存原件、提取文本和带原文定位的 analysis manifest；不是每次 Agent 请求一个段落才首次解析。
2. `apps/api/app/application/conversation/chat_attachment_service.py:195` 选择解析器，234–259 保存文本与清单。PDF 可以使用现有 OCR 提供方；这属于解析阶段，不等于运行中已有“缺页重识别”工具。
3. `apps/api/app/api/chat.py:140` 普通流式请求进入 bounded Agent。技能选择、特定澄清续接等有现存分支，不能概括为所有聊天入口都无条件经过它。
4. `apps/api/app/api/bounded_agent.py:100` 按本次 attachment_refs、当前用户与会话取清单和原件，校验内容身份。原件字节用于版本/来源绑定；此处没有重新解析或 OCR。
5. `apps/api/app/application/orchestration/bounded_chat_agent.py:454` 暴露 read_attachment；`apps/api/app/domain/agent_run/attachment_read.py:49` 从清单选取 chunk IDs、精确原文子串或续读游标。返回正文、定位、已读范围、未读数量、下一游标和限制。工具回传已去掉一份重复正文。
6. 提交候选后沿既有 Execution / Evidence / Analysis / Delivery 路径处理。`attachment_full_text_primary_runtime.py:354` 将 `attachment_draft_review.py:28` 生成的类型化回执交回编排器。
7. `bounded_chat_agent.py:1682` 之后将需求缺项、候选文段/表格坐标、已读证据及技术失败送回同一个 create_agent / LangGraph 循环。修订不是新建一套 Agent。

## 已接通的行为

| 行为 | 当前实现与边界 |
| --- | --- |
| 按需读取 | 支持按片段、原文子串、游标读取；整篇总结有顺序覆盖约束，不能用只读开头冒充全文总结。 |
| 已读但漏答 | 回执提供缺项及候选位置；可使用已读证据补答、修订，不要求重复读取。 |
| 证据不足后补读 | 修订阶段要求原授权来源、明确 selector 和 gap；gap 说明缺什么、影响、目标和停止条件。工具中间件在 1325–1347 行执行限制，不只是提示词建议。 |
| 修订后复核 | 仅允许修改当前回执授权的位置；保留其他候选及仍有效的核验结果，修订通过后再进入交付。 |
| 范围与版本 | 每次动作检查运行状态与权限；来源清单/原件身份变化不能静默沿用。 |
| 无进展与中断 | 使用既有上下文恢复、进展指纹、预算与取消控制；换调用 ID 不代表新进展。 |

## 尚未补齐及不能扩大解释的部分

1. **原件定向恢复尚未接通。** read_attachment 的候选全部来自 manifest，没有页面图像、裁区或重新 OCR 的读取入口。清单覆盖完整也仅表示解析文本读完，工具明确提示“未检查页面渲染或视觉效果”。
2. **长附件存在硬边界。** ChatAttachmentService 的 `MAX_EXTRACTED_CHARS=200_000` 同时用于文本和清单。`domain/context/attachment_analysis.py:155` 会截断清单；标记 source_truncated，但当前读取工具不能越过该清单去取被截掉的尾部。原件仍保存，不等于尾部已进入可读范围。
3. **定位查询是精确子串。** query 不做同义词/语义检索。查询未命中会提示改用片段或顺序读取，不能据此断言全文不存在内容。不要把知识库混合检索开关当成此工具的语义搜索能力。
4. **模型判断质量仍需独立验收。** 回执能返回，不保证核验一定发现每个错误，也不保证模型每次选择正确补读位置。历史 2026-11-10 真模型样本证明过一次修订进入正文，同时记录了 A01 首轮误放行；后续本机修复及连续修订回放不能自动证明所有真实附件已通过。

## 本轮验证记录

使用已有合成附件、模型替身和隔离测试目录 `.tmp/verification/attachment-read-audit-20261112/`，没有云端请求。

- `delivery.xml`：4 项通过，覆盖实际 Graph、Evidence、Analysis、Delivery 和 Excel；包含连续修订、中断恢复以及无法继续时的受限交付。
- `focused.xml`：读取、反馈与上下文定向回归 118 项通过、零失败、零错误，耗时 52.962 秒。覆盖清单续读、精确子串未命中提示、已读漏答、同来源定向补读、保护已通过单元格、回执恢复及技术失败分类。结合上述独立整链用例，共 122 项通过；模型均为替身。
- 首次扩展回归在 `test_productive_graph_crosses_256_messages_and_recovers_after_resume` 长会话压力用例上运行超过两分钟后停止；`regression.log` 保留采样堆栈。此项不判通过或业务失败，重跑时明确排除，记录为本轮未完成检查。
- 首轮受限环境在 Python 创建 asyncio 事件循环的本机 socketpair 阶段停住；`probe.log` 保存堆栈。停止该进程后，在允许本机连接的环境重跑，不将该环境问题记作附件业务失败。

磁盘 `.env` 中 bounded_chat_agent_v1、chat_attachments_v1、chat_attachment_full_text_analysis_v1、attachment_analysis_reuse_v1、chat_attachment_targeted_retrieval_v1 均为 true。本轮未核对共享进程加载的代码哈希，也没有通过真实浏览器向真实模型提交附件，故不声称当前页面已完成端到端验收。

## 最小后续方向

继续复用当前 read_attachment、manifest、来源定位和核验反馈协议。先分别验收“已读漏答”“清单内未读”“清单外缺页或截断”三种情况。前两种优先检验实际模型选择及接线；第三种才需要让现有读取能力受控委托现有解析/OCR能力，保留来源版本、授权和预算，恢复后回到原循环。不要通过取消截断、重读全文或新增一套流程掩盖缺项。
