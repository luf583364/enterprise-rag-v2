# 对话表格可读性修复

用户截图 bad case：附件回答的两列表格显示 category / requirement，首列长类别多次折行，重复“表格结果 / 行数”标题占据空间。相同问题同时影响受治理文档表格与历史 Markdown 表格。

根因：DeliveryTableBlock 对所有窄文档表格使用第一列 20% 的深层 CSS 覆盖；DynamicResultTable 的通用查询卡片标题用于文档正文。表头按服务端文本原样显示，现有展示标签映射未覆盖 category / requirement。

修复边界为前端展示：共用 DynamicResultTable 的 document 布局，删除父组件深层覆盖；两列采用 32% / 68%，保留完整换行，14px 字号、1.75 行高及现有主题色、间距与圆角 token。隐藏文档表格的重复卡片标题，用语义 caption 和 scope=col 保留可访问名称。沿用现有展示标签函数将 category / requirement 显示为“类别 / 要求”；不更改输入数据、列 ID、行值或引用。历史 Markdown 表格使用相同布局。

桌面表格随消息宽度展开；窄容器保留 520px 可读表宽，仅表格内部横向滚动，并显示滑动提示。焦点可见，空结果及渐进展示沿用现有行为，减少动画偏好继续生效。此次是渲染缺陷修复，没有新增运行时能力、API/SSE 契约或 feature flag。

验证：Vitest 131 个文件、833 项通过；vue-tsc + Vite 生产构建通过。扩充既有 verify_attachment_document_visual.mjs，以真实 Vue 组件渲染合成的短要求、长段落、长类别和多行单元格；1440/1680/1920/390px 的正常/部分交付共八场景检查页面无横向溢出、单元格内容未裁剪、首列比例、表格内部滚动及键盘焦点。另覆盖加载/空/错误状态。截图在 logs/attachment-document-visual；这是隔离组件验证，未调用真实模型或改动用户会话。
