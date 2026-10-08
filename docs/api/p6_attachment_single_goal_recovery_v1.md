# P6 附件单目的兼容恢复 v1（已批准）

状态：2026-09-30 所有者明确回复“批准单目的附件恢复（推荐）”，运行入口已按以下受限合同实现。截图中的“考勤9.png”失败源于原 P6 全附件守卫及权限误报；原图、真实模型与 OCR 尚未验收。

## 1. 已批准的入口调整

原多目的 ADR/API 的附件整体拒绝规则增加以下明确例外：**正式 V2 理解确认只有一个完整附件目的**后，仍走既有原生附件五层链。

- 使用当前授权模型控制面及唯一一次 `UnderstandingCandidateV2` 理解；只读取原用户问题和已授权附件选择元数据，不把附件内容送入目的判断。不新增记忆、模型或编排器。
- 仅一个已注册的 `knowledge.attachment_full_text_analysis` 或 `knowledge.attachment_targeted_question` Goal，原文 span/hash 完整覆盖用户问题，零 unmapped、零依赖/共享约束/非附件目的；结果不完整、未知或理解失败明确拒绝。
- 仅当前用户/会话已验证的附件选择；不得混入 KB/文档、历史分析引用、联网方法或另一个目的。仍沿用原附件个数/大小/完整性/预算上限，不凭附件数量或关键词认定单目的。
- V2 结果只用于 Query Routing 内的已验证选择。重新走原生单附件目的授权签发与原 `RoutePlan`，明确记录选择原因；不强转 V3 Grant/Route，不重复理解，不回落生成无工具答案。
- 正式模型输入是未改写原问题、空历史及服务器 `attachment_context=True` 标记；不发送附件正文、ref 或文件名。原 ContextPacket 留给原授权与计划。完整 span 只允许排除首尾 Unicode 空白，保留原 hash；执行问题始终为原问题，不使用模型改写。V2-only 的 subject/约束、报告或导出交付不能投影到原合同时明确拒绝；可表达的实体、时间、槽位仍经原解析器。已提取订单/运单/司机槽位不得被附件模型覆盖。
- lineage 只记录原 V2 候选一次，然后记录原槽位/授权/计划；原生投影不是第二次理解。模型超时与不可用保持原语义故障，候选无效按路由校验失败处理，均不伪装成权限拒绝。
- 原 `TemporaryAttachmentScopeResolver` 必须重新核当前 actor/session、全部选择 ref 与 manifest 完全对应、source/内容 hash/当前政策。原 `PlanExecutor` → 原附件 Evidence/Analysis → 原 DeliveryView 和 Citation 保持既有版本，不绕 OCR 出网授权、模型 scope、覆盖或来源截断拒绝。
- 开启 `FF_V2_MULTI_GOAL_ROUTE_ENTRY_V1` 时仅上述例外可进入已启用的原附件能力；依赖原 `FF_V2_CHAT_ATTACHMENTS_V1`、`FF_V2_CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1`，定向问题另需 `FF_V2_CHAT_ATTACHMENT_TARGETED_RETRIEVAL_V1` 及原完整前置。关闭多目的入口保留原兼容行为，不新增只有显示作用的开关。

## 2. 仍不放行的请求

附件分析加订单/报告/其它独立目标、多个独立附件目的、未确定逐目标附件归属，继续明确返回能力未就绪，不将其压成单目的，也不建议重复或分开提问就能绕过当前守卫。

这些真正复合能力需要独立的 Goal↔附件 ref↔manifest/session 绑定、实例工具、逐目标 Evidence 和 Analysis/Composite 合同；不属于这次单目的兼容补丁。成功解析 PNG/OCR 不能替代这些合同。

## 3. 定向门禁

确认单附件一个目的成功进入原链；复合需求/遗漏需求/不完整 span、模型无效/超时、跨会话附件/manifest/hash变化、权限撤销、原能力关闭均拒绝且无回落。证明一次理解、同一原执行器、原 Evidence/Citation 和旧 SSE；对多目的关闭路径仅测受影响兼容节点。合成检查不替代真实考勤截图、原认证模型与浏览器验收。

定向验证：24 项专属 QR 检查与15项相邻入口检查通过；8项提示词/原模型适配检查通过；4项正式 Chat 集成检查贯穿真实 issuer、原 PlanExecutor/附件工具、Evidence/Analysis/Delivery，覆盖成功、他人附件、混合目的及无效理解。原权限/能力分类另有后端和前端定向验证，详见[完成审计](../reports/2026-09-30-p6-completion-audit.md)。均使用合成附件或模型替身，不代表真实模型/OCR/浏览器验收。

审核依据：根 `AGENTS.md` 的路由关键补丁所有者审核，以及原多目的合同中明确的附件拒绝规则。该批准只覆盖本文件，不批准另一个[三项能力草案](p6_remaining_capabilities_v1.md)的历史读取、真实产品来源或二进制全文合同。本批不修改九个本地开关；开关关闭并重启可恢复原兼容路径。
