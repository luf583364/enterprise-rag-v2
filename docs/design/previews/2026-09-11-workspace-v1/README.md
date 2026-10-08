# DHE 企业智能工作台 · 视觉方向稿

日期：2026-09-11。状态：供用户审阅，未实施、未上线。

这组效果图使用内置图像生成工具（imagegen）渲染，不是运行中应用的截图。所有文字、统计、文件名、权限说明及引用摘录均是设计示意，不构成业务事实或功能可用性承诺。细小文字与图表几何仍可能存在生成偏差，实施时须用真实组件与已授权数据校准。

## 四张效果图

- [首页](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-workspace-v1/01-home.png)：任务输入优先，辅以继续工作、已授权资源和轻量运行摘要。
- [智能对话](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-workspace-v1/02-conversation.png)：会话列表、连续报告正文、按需展开的引用面板、固定输入区。
- [知识库](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-workspace-v1/03-knowledge.png)：资源上下文与文件表格，显式展示已解析、处理中和处理失败。
- [运行与质量](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-workspace-v1/04-operations.png)：轻量指标带、一个主趋势图、最近请求表；区分拒答与技术失败。

本批不包含系统治理独立页面。应用代码、现有导航路由、上传流程、分析逻辑、权限与数据均未改动。原图副本保存在本目录；生成时的原始图片保留在 Codex 默认输出目录。

## 设计约束与实施前检查

依据项目 agency-ui-designer 与 enterprise-ui-layout-governance，保留单一应用外壳、一级导航和二级上下文栏，采用统一墨绿与浅色中性色，正文阅读、资源管理、运行分析使用不同页面模板。沿用 tokens.css 的品牌与字体方向，不创建竞争性的设计系统。

这是一组桌面视觉概念，不是已完成的交互或响应式验收。后续实施应复用 AppShell、HomeView 与现有组件，严格保留权限、DTO/SSE、引用身份及业务行为。图中控件在实施前须与现有能力逐项核对，不因效果图新增跨层责任。

桌面 1440/1680/1920、窄屏折叠辅助栏、文本缩放、键盘焦点与读屏须实际验证；同一组件须覆盖 hover/active/focus/disabled/loading、空数据、失败、无权限与部分数据。导出如涉及，沿用既有报告快照与进度状态，不在显示层重新计算。

## 本次目视检查

- 四张稿件采用相同品牌、一级导航、顶栏与主题方向。
- 每张图显示“设计预览 · 示例数据”。
- 对话稿可见四段报告结构和上传入口；知识库稿展示三类处理状态；运行稿分别展示完成、技术失败、拒答及未知耗时。
- 已针对知识库稿修正数量及过宽权限表述；各页面示例数据并非同一真实数据快照。
- 尚未进行运行应用测试、CSS尺寸验收或可访问性测试，不能据此宣称功能已落地。

## 生成说明

使用内置 imagegen，未使用 CLI/API 密钥模式。首页以用户现有截图为品牌与导航参考；其余页面以首页效果稿作为视觉参考。完整提示词及知识库文字校正提示保存在 [PROMPTS.md](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-workspace-v1/PROMPTS.md)。
