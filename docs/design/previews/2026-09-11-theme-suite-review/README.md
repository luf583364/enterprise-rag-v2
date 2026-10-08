# 四配色整套页面 · 待审批预览

2026-09-11。**本轮只生成预览图和设计说明，未改应用代码。**

先看登录与首页，再确认其他页面是否属于同一套视觉语言。四款是同一版布局下的配色选择，不是四套功能或四个不同界面版本。原始配色保留，新用户默认原始；本组使用木紫米白展示。

> 图像由内置 image_gen 生成，仅用于版式与色彩评审。背景装饰被图像模型近似重绘，位置、数量和覆盖范围不等同于原实现。落地必须复用现有背景层，不将这些位图用作页面背景，也不照图另画一套装饰。
>
> 用户在生成过程中补充：工作台也可加入很弱的动画。最终方案是工作台轨道低幅慢漂移、光点弱呼吸；网格、文字、卡片、表格和输入框不动。登录动画仍保留原实现。静态图片不验证动画。

## 1. 登录页

新登录版式；三个编号改为原有柱状图、书本、盾牌图标；右上角配色入口。

![登录页](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-theme-suite-review/01-login.png)

## 2. 首页与配色选择

保留最终版首页结构及圆润输入区；展开四款主题，原始仍标默认，木紫仅作为本稿选中主题。

![首页与配色选择](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-theme-suite-review/02-home-theme-picker.png)

## 3. 智能对话

会话列表、上传与输入区、报告式正文和引用入口。

![智能对话](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-theme-suite-review/03-conversation.png)

## 4. 知识库

保留现有知识空间卡片概览；点击空间后再进入原有文件管理。不增加常驻二级库列表。仅本张替换为修正版，其他页面不变。

![知识库](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-theme-suite-review/04-knowledge-spaces-v2.png)

[知识库修订说明与生成提示词](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-theme-suite-review/KNOWLEDGE-REVISION.md)

## 5. 运行与质量

真实模块结构下的运行总览、趋势、请求记录；数据全部为示例。

![运行与质量](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-theme-suite-review/05-operations.png)

## 6. 系统治理 · 人员管理

人员管理代表治理类表格模板，保留分组导航、权限提示和账号状态。

![系统治理 · 人员管理](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-theme-suite-review/06-governance-people.png)

## 评审边界

- 完成六类主要页面的概念稿，不代表治理下所有子页面、详情抽屉、弹窗和响应式状态均已逐一设计或实施。
- 图中示例文件、人员、数值和回答不是实际系统运行结果，不用来更改业务定义或 API。
- 对话稿顶部附件按钮应解释为“本会话附件”，底部“我的附件”为全局个人附件页；生成图把顶部也写成了“我的附件”，落地时必须按真实功能区分，不复制错误文案。
- 错误、警告、成功仍保留独立语义，不随主题全部变紫。
- [设计规格与动效约束](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-theme-suite-review/DESIGN-NOTES.md)
- [完整生成提示词](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-theme-suite-review/PROMPTS.md)

等待用户批准，再进行应用代码修改。
