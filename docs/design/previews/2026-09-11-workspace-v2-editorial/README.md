# 首页视觉方向 V2：编辑式资料工作台

日期：2026-09-11。仅用于用户评审，未实施、未上线；V1 文件原样保留。

[查看原图](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-workspace-v2-editorial/01-home-editorial.png)

## 本轮回应

用户反馈 V1 呆板、AI 模板感过重。依照 redesign-existing-projects 的重复组件与排版审视方法，减少等权卡片、彩色图标底座、重复欢迎文案和无操作价值的提示面板；保持原一级导航与业务入口，改用开放画布、细线分区、宽松输入区与紧凑会话列表的密度差异。知识资源用资料封面式视觉索引，属于展示示意，不代表新增文档封面能力。

## 验证范围

仅目视检查图像的主要构图、导航、上传入口与“设计预览 · 示例数据”标识。图片不是 CSS 实现，没有完成可访问性、响应式或实际交互验证。图像生成采用了比提示词更强的衬线标题风格，属于待用户确认的视觉差异，不作为精确字体规范。内容、日期、关联文件、计数均为示意，不代表真实业务结果或功能承诺。

## 生成方式与提示词

使用内置 imagegen（imagegen 技能），没有调用 CLI/API 密钥。参考输入只用于现有品牌与导航识别，不要求延续前一版的卡片构图。

Use case: ui-mockup. A brand-new, art-directed high fidelity desktop HOME interface for DHE 企业知识中枢. Input screenshot is ONLY reference for the existing copper brand seal and five navigation destinations, NOT a visual style or layout template. User rejected a previous version as generic AI-generated SaaS: green pill navigation, chunky black headings, white rounded cards everywhere, four equal modules, repetitive icons and sterile rectangular rows. Deliberately develop a significantly different visual composition.

Render ONE full-bleed flat desktop app screenshot, landscape 16:10 approx1920x1200, not poster, not slide, no laptop frame, no perspective. This must feel like a carefully designed Chinese enterprise research desk: precise editorial typography, architectural grid, quiet warm paper surfaces, organized archive, well-proportioned asymmetry. Buildable CSS visual design. Not a marketing landing page. No decorative hero, no giant slogan, no 3D, no floating UI, no glass, no gradient background, no dashboards of metrics, no stock photo, no pill-shaped chip groups, no rounded card grid, no repeated circle-icon tiles.

Palette: bone-white #F7F6F2 canvas, white #FFFFFF work surface, hairline #DCDDD5 separators, ink #27352E, restrained forest green #2F6D55 only where useful, original copper brand color used very sparsely for tiny editorial accents. Mostly neutral surfaces. Thin not muddy text. No overwhelming black sidebar. Shadows absent except a subtle small paper preview shadow. 4px and6px corner radii, not large rounded. Chinese typography: elegant contemporary Chinese sans with medium weights, 28-32px page title and 20px section titles; 15-16px body; secondary13px with accessible contrast; fine Latin/number tabular typography, not heavy bold on every row. Minimize icons; use them only for actual actions. Great optical alignment, deliberate variations in spacing and type weight.

App shell preserved functionally: fixed220px left primary navigation, warm stone tint #F0F0EA distinct from canvas, slender vertical right divider. Top copper seal + compact DHE wordmark, second line 企业知识中枢, deliberately balanced logo lockup. Nav has 首页 selected via a short dark green left vertical mark and modest text weight change, NOT a large green pill. Other nav 智能对话, 知识库, lowergroup 运行与质量, 系统治理. 40px navrow rhythm. Leftnav middle mostly quiet, bottom compact admin / IT with discreet account action. The route and permission hierarchy stay intact. Fixed52px topbar to right: 企业工作空间 at left, at right small “设计预览 · 示例数据”, bell and admin. Clean no extra top navigation duplicates.

Main workspace fills remaining width with44pxpadding. Compact header “工作台” left with a small subtitle “提问、查阅，或继续最近的分析。” right aligned date “2026.09.11” in unobtrusive small numerals and 星期五. Give header an elegant long thin horizontal rule. No huge welcome headline.

Distinct composition: dominant LEFT work column ~68%, narrower RIGHT resource index ~32%, generous32pxgutter, fine vertical rule separating them. RIGHT resource index starts lower than the page title but aligns with the first section title, does NOT use a white boxed card.

LEFT first section label “开始新分析” with a tiny short copper rule. Below ONE functional writer-like composer surface, no outer card surrounding a nested textbox. Width large, height210px, white surface, barely visible border on only bottom and sides, a precise thin green upper-left corner indicator. Inside broad whitespace with elegant 19px placeholder “输入一个具体问题…” and small secondary “也可以上传文件，围绕资料展开分析”. Bottom actionbar seamlessly part of surface: paperclip + “上传文件” on left, single deepgreen rectangular button “开始分析 ↗” on right. No thick green topbar all across. Below it only understated inline example links “企业制度查询” / “产品资料解读” / “业务数据分析” with simple typographic separators, not chips or cards.

LEFT below, about38pxspace, editorial section “最近工作” and right tiny “查看全部 ↗”. This is a borderless refined list using thin horizontal rules. One first recent task is emphasized as a CONTINUATION STRIP with very pale sage horizontal background, height90px, not a rounded card: small tiny “继续上次会话” over larger medium-weight “采购文件分析”, lighter subtitle “梳理条款、交付要求与待确认事项”, far right green text “继续 ↗” and time. No new business workflow, this is just a recent conversation. Next two rows thinner about70px, “产品技术手册解读” with file-context metadata and “订单销售记录概要”, right short timestamp and arrow. Text hierarchy expressive without oversized bold icons; no avatar/color-icon tile on each row.

RIGHT titled “知识索引”, smaller “当前账号已授权的资料”. Three vertically stacked resource entries separated by generous whitespace plus thinrules, NOT cards: each has a SMALL beautiful FLAT document-cover thumbnail about48x66px on the left, a tiny book-spine style forest-green/copper line, simple printed chapter-like geometry and small DHE letters; these look like actual technical manual covers, not big decorative illustrations. To their right:
“人力资源与行政制度” / “员工手册 · 流程 · 制度” / “6 份示例资料”
“产品与技术资料” / “规格参数 · 使用说明” / “8 份示例资料”
“市场与计量检定” / “行业资料 · 检定规范” / “5 份示例资料”
Small discreet arrow aligned on right each. Below “进入知识库 ↗” as quiet text link. No shields, no worktips fillercard, no artificial healthy status.

At bottom of main content after a light divider, a very quiet single status line “运行统计暂不可用” on left with small neutral dot, right “查看运行与质量 ↗”. Natural balanced whitespace, avoid filling screen with oversized elements. Main UI content readable and materially different from generic AI green whitecarddashboard. Exact simplified Chinese labels, no random brand. Small disclaimer clearly visible. Premium here comes from asymmetrical rhythm, typographic hierarchy, whitespace, fine rules and few purposeful controls, not excessive decoration.
