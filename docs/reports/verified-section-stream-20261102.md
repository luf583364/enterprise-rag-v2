# 分段核验交付实施记录（2026-11-02）

用户批准更新代码：分析/核验进度实时显示，完成独立片段后立即交付，覆盖附件及普通复杂对话。代码已接线，**共享环境尚未启用、未做真实模型验收**。不修改手机端，不新增模型调用、依赖、数据库迁移或编排链。

## 改动与适用范围

- Analysis 的 ClaimVerifierV2 输出已核验独立事实；并发核验按完成顺序发布，最终结果恢复原顺序。完整输入版本、Evidence hash/requirement、引用闭合以及当前访问检查保留。
- 附件全文/定向分析和知识库正式 Analysis 共用 typed consumer factory；Fixed E0 门面绑定本请求的当前知识库访问门禁。影子分析不会交付片段。
- 当前多目标主链沿用 GoalAnalysisResult：每个独立子问题完成语义核验和覆盖检查后可交付；跨目标依赖、summary/comparison 保留最终交付。缺少实时访问检查端口时不发送片段。
- Delivery 复用 Evidence 引用和原正文格式化器；SSE 增加协商式 verified_section，前端复用 DeliveryNarrativeBlock，实时显示“已核验 N 段”。最终结果替换；错误/取消/断线清除暂态片段。已发送片段后不再重复播放原 delivery_chunk。
- 普通自由聊天未经过受治理核验时仍走原 token 流；不能把原始 token 标记成已核验。复杂报表、比较/计算及整体结论不由本版本提前承诺。

## 检查与证据

后端定向批次 A：183 项通过（终端显示 100%，退出码 0）。范围：

```text
test_verified_section_stream.py
test_goal_partial_delivery_v3.py
test_goal_catalog_dependent_delivery.py
test_goal_analysis_quality.py
test_goal_revision_analysis_handoff.py
test_execution_task_progress_sse.py
test_claim_verifier_v2.py
test_attachment_full_text_analysis.py
test_attachment_targeted_analysis.py
test_document_rag_primary_chat.py
test_knowledge_skill_selected_scope.py
```

后端交付批次 B：42 项通过，包含新增避免重复回放/错误不交付最终视图检查，以及 test_chat_delivery_view_sse_v1、test_delivery_incremental_stream_v1。两个批次有重复，不合并宣称全仓测试数。多目标首次回归发现嵌套 Pydantic 对象不能直接 JSON hash，已改用其 JSON 形状后复验通过。

核心测试使用可阻塞的语义核验器：慢片段尚未完成时，真实 `_primary_progress_events` SSE 适配器已交付快片段；拒绝片段未出现；完整结果与未开启的基线对象及哈希完全相同。另覆盖关闭/未协商、撤权、过期、Evidence 漂移、取消后的迟到回调、知识库来源绑定和配置依赖。

前端最终定向批次：185 项通过，覆盖 verifiedSections、sseParser、deliveryStream、MessageBubble 和 dialogue.network。验证即时正文、最终替换、错误清理、串请求拒绝、不同 trace ID 的合法绑定以及多目标兼容最终文本；Vue TypeScript 检查通过。新增 Python 文件 Ruff 检查通过，受影响已跟踪文件 diff whitespace 检查通过。

## 配置、加载与回退

`FF_V2_VERIFIED_SECTION_SSE_V1=false` 已写入根 `.env`、`.env.example` 和 local/example YAML 镜像，均有中文说明。现有根 `.env` 的 `FF_V2_EXECUTION_PROGRESS_SSE_V1=true`、`FF_V2_DELIVERY_VIEW_SSE_V1=true` 未改变；新功能代码默认关闭，只有新开关开启且客户端协商才排片段。

需另经维护授权启用开关、重新加载 API 并更新前端，随后用实际附件及复杂知识请求验证 SSE 时间线、撤销状态和最终保存。回退为关闭新开关并重启 API，保留既有合同和权限控制。共享服务本轮未重启；未发起额外云模型请求、未检查真实浏览器分段呈现/代理缓冲，未运行全仓回归或发布门禁。没有提交、切换分支或覆盖其他窗口的并发改动。
