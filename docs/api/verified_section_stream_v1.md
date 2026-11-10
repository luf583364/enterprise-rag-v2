# verified-section-stream.v1

新增请求字段 `verified_section_stream_version: "verified-section-stream.v1" | null`；需 `stream: true`、执行进度协商和服务开关。旧客户端事件不变。

事件 `verified_section` 携带 schema_version、request_id、trace_id、sequence（每请求从 1 连续，最多 128）和 section。section 为 `verified-section-view.v1`，含 section_id、analysis_input_ref（不可变 ID/revision/hash）、一条已核验 fact finding 与原 CitationItemV2[]。finding 的 evidence_ids/citation_ids 必须与引用集合完全闭合，不允许无来源正文。本文中的“段”是可独立核验的事实单元，不是任意 token 数截断。

顺序：start → task_progress/verified_section* → 完整答案 → answer_view? → done。progress 与片段可以交错。error 之后不允许新片段。附件及 AnswerView 主链保留最终视图；现有多目标主链保留经过完整交付校验的 answer_delta/citations/done 合同。片段之后既无最终视图、也无最后一个片段之后的正文、且无 error 的 done 属于 stream_incomplete。request/trace 不匹配、乱序、重复或未知 schema 拒绝。完整结果是唯一正式答案；其哈希仍由完整交付合同决定，不用预先承诺未知全文哈希。

前端暂存片段，最终视图替换；错误、取消或断线清空。服务端不将片段用作会话内容、短期记忆或报告证据。保留原 delivery-stream.v1；已有片段时不再对完整结果重复逐字回放。

当前对话的已核验片段按接收顺序渐进显示。每段显示完再出现其引用；显示队列追上接收进度后，只要请求仍在运行，就在正文末尾提示正在等待后续内容。减少动态效果时直接显示已收到的片段。显示队列不阻塞 SSE 处理，最终视图、错误和停止状态即时接管页面。

安全与回退见 [ADR](../decisions/2026-11-02-verified-section-delivery-v1.md)。所有生产/消费端、解析器和共享类型必须同步发布；启用期间也只对已协商客户端发送。
