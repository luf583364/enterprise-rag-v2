# 已核验片段交付 v1

负责人在本次会话批准按“分段核验、完成一段交付一段”更新代码，并明确普通复杂对话也要复用。该决定覆盖实现方向；共享服务启用、重启与上线另行验收。

## 问题与边界

现有 delivery-stream.v1 从完整 AnswerView 拆块，附件的分析与核验仍全部结束后才有正文。新增能力挂到同一五层主链的 Analysis → Delivery 扩展点，不新增检索、模型调用、授权或编排链。

- Analysis 的 ClaimVerifierV2 增加可选 typed section_consumer，输出 verified-analysis-section.v1（输入版本引用 + VerifiedClaimV2）。仅已核验独立事实可进入此口。全文结论、推断、建议、比较、计算和结构化表格仍走完整快照；不猜测依赖是否完成，也不把附件覆盖用的内部摘录当回答。
- Delivery 使用原 EvidenceCitationCatalogBuilderV1 与现有正文格式化器，投影 verified-section-view.v1。引用 ID/定位不重建；引用必须闭合，知识库复用实时权限和私有引用目录门禁，附件在 API 发出前重检账号、会话和文件状态。
- Request-local execution_progress 承载已声明的 typed 部分结果。只有协商且开启的正式请求启用，影子运行不交付。并行核验按完成顺序交付，最终快照仍保持原候选顺序和哈希。
- 每请求最多 128 个片段、每段最多 16,000 字/256 引用。超出后保留原完整交付，不新增模型预算或重试。普通未接入受治理核验的自由聊天保持原 token 流；不能将原始 token 冒充已核验片段。
- 部分结果是暂态，不能写入正式消息、记忆、报告或重放缓存。最终 answer_view 原子替换暂态片段；现有多目标主链在完整答案和 done 到达后替换。异常/取消清除暂态内容，保留失败状态。既无最终视图也无完整答案的片段流不能报告成功。

## 配置与回退

`FF_V2_VERIFIED_SECTION_SSE_V1` 默认 false，依赖 `FF_V2_EXECUTION_PROGRESS_SSE_V1`、`FF_V2_DELIVERY_VIEW_SSE_V1`，客户端额外协商 `verified-section-stream.v1`。未协商或关闭时不创建目录、不排片段，保留旧合同。无需迁移数据库或新增依赖。修改环境开关需重启 API；本次不代替负责人启用/重启共享服务。

## 接线

附件全文/定向 Analysis 使用同一 verifier port；知识问答 AnalysisPassiveShadow 的正式 run_primary 将当前访问门禁传入 AnalysisShadowRunner，影子路径无门禁回调因此不启用。Fixed E0 正式知识问答由容器注入同一 factory，门面通过请求局部上下文绑定当前知识库访问门禁，在发出时核对来源、文档和快照权限。

当前启用的多目标主链沿用 GoalAnalysisResultV1：analyze_goal_documents 完成一个子问题的语义核验与覆盖检查后，通知 Delivery。仅无依赖、无限制且已核验的独立事实可交付；summary/comparison 与跨目标依赖留待最终交付。Delivery 使用该 Goal 已有 Evidence 引用，按原 GoalKnowledgeScopeV1 校验请求、授权、来源、文档与实时访问状态。所有片段复用原执行进度适配器及 SSE，没有新编排链。前端只渲染 Delivery 类型，不能自行推断核验状态。

## 验收

需要证明快片段能在慢片段核验完成前到达；拒绝内容不外发；关闭/未协商结果不变；最终哈希顺序不变；权限撤销、取消、串请求和协议缺项 fail closed；最后结果及历史读取没有重复片段。真实共享环境与云模型验收单独记录，不以单元测试代替。
