# 登录页 · 木紫与米白设计预览

日期：2026-09-11。状态：供用户审美确认；未修改实际页面、认证流程或权限逻辑。

## 目标与范围

沿用首页第三套配色与编辑式风格，让登录前后属于同一产品。使用内置 image_gen 生成位图预览，非浏览器运行截图，图中账号与密码点为虚构演示。真实品牌素材在最终实现时直接复用，不能以生成图内的标志替换它。

- 效果图：`04-login-ink-violet-ivory.png`
- 风格参考：`03-ink-violet-ivory.png`
- 已只读检查：`apps/web/src/views/LoginView.vue`、`apps/web/src/styles/tokens.css`
- 使用 agency-ui-designer、enterprise-ui-layout-governance 与 brainstorming 明确一致性及功能边界；使用 imagegen 生成预览。
- 当前只有预览文件新增，没有业务代码变更；不需要运行时开关、服务重启或认证迁移。

## 阅读顺序与布局

品牌 → 产品用途 → 登录标题及说明 → 账号 → 密码与显隐 → 进入工作台 → 管理员帮助说明。

保留现有左介绍、右表单的认证页构成，不引入登录后的全局导航。功能卡改为带细分隔线的编号索引。表单为唯一主要操作区。品牌标题宋体，正文与所有表单文字使用易读无衬线字体。

后续实现的响应式目标：1440 / 1680 / 1920px 下维持舒适两栏；宽度不足时单栏，先品牌与登录表单，长介绍移至后方或精简。320px 下不横向溢出，缩放 200% 时功能完整。表单可局部限制阅读宽度，不为其他工作区引入全局窄容器。

## 共享视觉规格建议

这是待确认的目标值，不代表生成图逐像素匹配：

| 角色 | 目标 |
| --- | --- |
| 品牌主色 | 木紫 #4B4E72 |
| 页面底色 | 米白 #E9E5D9 |
| 表单表面 | #FFFEF9 |
| 主文字 | #2D2D37 |
| 次文字 | #686675 |
| 细边框 | #C9C5C5 |
| 品牌标志 | 保留原有铜色印章素材 |
| 圆角 | 表单约 20px，输入与按钮约 10–12px |
| 表单控件 | 高约 54px，显隐按钮有效触控区域至少 44px |

主色用于操作与焦点，不把成功、警告、错误全部改成紫色。后续应复用并调整现有 tokens.css 色彩角色和共享控件，不给登录页复制另一套主题。

## 必须保留的真实交互

账号去除首尾空格后不少于 3 字；密码非空；请求中禁止重复提交。保留自动填充、回车提交、密码显隐、统一的非枚举错误提示及 role=alert。强制改密跳转和安全站内回跳完全不变。当前没有注册、找回密码、SSO、记住我入口，本设计不增加。

| 状态 | 交付要求 |
| --- | --- |
| 默认 / 空输入 | 标签持续可见；满足现有规则前禁用提交 |
| Hover / Active | 主按钮小幅加深，不位移内容 |
| Focus | 键盘可见的轮廓；不只依赖色差 |
| Loading | 保留“正在验证…”；禁用重复提交并表达忙碌状态 |
| Error / 登录拒绝 | 字段下、按钮上显示既有统一错误；文字说明，不仅颜色 |
| 密码显隐 | 有明确按钮名称，键盘可用，不改变字段值 |
| 窄屏 / 文本缩放 | 登录操作优先，帮助文案可换行 |

部分数据、导出进度、表格、图表、报告及导出样式不适用于本认证页。不要为了补齐状态而新增这些功能。

## 验收与边界

本轮已检查生成图的页面构成、文案、既有功能入口与颜色方向；未进行实际 CSS 渲染、断点、键盘、读屏或认证回归测试。后续实施应验证 WCAG AA 文本对比度、焦点、读屏、减弱动效以及已有 LoginView 测试。图像可用于确认方向，不能替代可访问性与功能验收。

整套换肤应覆盖登录、强制改密、应用外壳、首页、对话、知识库、运行与治理，以及弹窗、上传、表格和各种状态。本轮仅完成登录效果图，不表示这些页面已实施。

待用户确认：木紫与米白方案以及本登录版式是否作为后续落地基准。

## 完整生成提示词

```text
Use case: ui-mockup.
Create one polished desktop LOGIN PAGE design preview for DHE 企业知识中枢, in a 16:10 landscape viewport, flat straight-on full-screen UI, crisp legible simplified Chinese, no device frame.
Input image 1 is STYLE REFERENCE ONLY: the selected ink-violet and warm-ivory editorial homepage. Create its matching signed-out login page, NOT another dashboard. Match its copper DHE seal and brand lockup, warm paper canvas, restrained purple accents, Chinese Songti headings, fine rules and sophisticated open layout. It must immediately feel like the SAME PRODUCT and SAME DESIGN SYSTEM.
Existing app login has a brand introduction on the LEFT and account/password form on the RIGHT. Preserve this functional composition while refining editorial hierarchy. No signed-in navigation or sidebar.
Palette targets: main ivory canvas #E9E5D9, softly lighter top margin #F2EFE6, off-white form #FFFEF9, ink-violet primary #4B4E72, neutral dark text #2D2D37, readable secondary #686675, fine borders #C9C5C5. Keep original copper seal as a small brand accent. Violet is for CTA, short rules and small details, NOT a giant purple half-screen. Avoid green cast, saturated purple, gradients, neon and glassmorphism.
Composition: a slim top brand line with copper circular DHE emblem + DHE / 企业知识中枢 at upper left, small "设计预览 · 示例账号" at upper right, fine horizontal rule. Main page below has a generous editorial left area around 55% and an elegant rounded off-white login form around 40%, generous gutter, vertically balanced in viewport. Do not put the whole page inside another card.
Left: small tracked English eyebrow "ENTERPRISE INTELLIGENCE WORKSPACE", a short violet rule and excellent large dark Songti Chinese headline with deliberate three-line breaks:
"让经营数据与企业知识，"
"在同一个工作台"
"协同。"
The last line may be ink-violet. Keep the heading large but no oversized marketing-style display occupying everything. Under it, concise body text in clean sans-serif: "面向制造业的知识检索、经营分析与可信问答。"
Below, use three elegant horizontal numbered index rows separated by thin rules, NOT identical feature cards:
"01  经营分析" and "确定性查数与可视化"
"02  知识检索" and "产品资料与证据引用"
"03  受控访问" and "人员、角色与会话管理"
Give this area the feeling of a finely typeset printed knowledge index, restrained and useful, no stock illustration, no random charts, no fake metrics, no floating 3D geometry.
Right: one pleasantly rounded 20px visual-radius off-white form panel, subtle 1px border and very quiet shadow, not a bubble and not a huge empty box. Neat internal padding about 40px. Small violet short line, tiny eyebrow "ACCOUNT ACCESS", large Songti heading "登录工作台"; subtitle "请输入管理员分配的账号和密码。"
Form with exact labels "账号" and "密码". Account field has user line icon and a clearly fictitious demonstration value "示例账号". Password field has small key line icon, masked dots, and an eye toggle icon on the right. Both input controls approx 54px high, 10-12px corner radius, sufficient readable text, warm-white surface and quiet border. Field labels stay outside above inputs, not floating. Below, a full-width ink-violet button, approx 54px high, rounded 10-12px, cream/light text "进入工作台" and a small right-arrow. Show this as the filled-form design state (NOT a real credential). Then a thin separator and subdued but readable footnote "没有账号？请联系系统管理员创建人员档案。"
Keep existing semantics: only account, password, password visibility, submit, and the administrator-account help footnote. Do NOT add registration, forgot-password links, remember-me, social login, SSO, captchas, QR code, security certificates or fabricated status badges. No notification/account avatar (user is not logged in).
Overall: confident editorial restraint, plenty of considered breathing room, distinctive typography, primary task obvious, minimal chrome, rounded functional controls as in the homepage composer. Sharp realistic UI, no hand-drawn effects, no grungy textures. The reference provides style, not content to copy: omit workbench, recent work, knowledge resources and navigation from the login page. Render all visible Chinese carefully.
```
