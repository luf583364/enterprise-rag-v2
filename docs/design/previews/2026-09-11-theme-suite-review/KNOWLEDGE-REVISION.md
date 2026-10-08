# 知识库修正版：保留知识空间卡片

日期：2026-09-11。状态：待用户确认，应用代码未修改。

本修订仅取代上一版知识库效果图，其他五张页面保持不变。旧文件 04-knowledge.png 留存用于追溯，但不再作为知识库布局依据。

![知识空间卡片修正版](E:/TraeWorkStation/enterprise-rag-v2/docs/design/previews/2026-09-11-theme-suite-review/04-knowledge-spaces-v2.png)

## 用户要求与已核实结构

用户不希望知识库变为列表式，要求保留当前设计。只读核查 apps/web/src/views/KnowledgeView.vue 后确认：

- 管理账号未选库时，是 space-grid / space-card 知识空间卡片概览。
- 卡片包括书本图标、可见性、授权删除操作、名称、描述、文档数量、检索状态、创建时间和“打开”。
- 卡片点击或 Enter 后进入同一路由中的选中库详情状态；概览与详情互斥。
- 原有新建按钮与“创建新的知识空间”卡片调用相同创建弹窗，本轮不改变。
- **没有常驻的第二列知识库列表。** 上一版“左库列表 + 右文件表格”的方案取消。
- 文件表格、上传、切片与任务中心仍属于现有“打开空间后”的管理详情，不将这些功能移到卡片概览，也不擅自改变详情处理方式。
- 只读用户仍用既有授权卡片字段与“去提问”动作，不显示管理端创建和删除；当前图片展示管理示例态。

## 本次仅调整视觉

保留卡片布局及打开关系，统一木紫米白、字体、细边框与留白。没有卡片/列表切换开关、全局搜索或新增筛选等未经请求的功能。原始及其他两款主题仍属于四主题方案，其他页面无改版。

背景以真实现有代码为准；本次生成图仍存在背景网格覆盖侧栏、部分节点位置近似重绘等局限。不要将生成图作为实际背景资产。工作台弱动画与登录原动画仍按 DESIGN-NOTES.md 最新约束执行。

## 验收与后续

已目视检查：无常驻二级库列表、无概览文件表格、空间卡片字段和新建卡保留、显示示例数据说明、其他稿件未替换。

图中资料名称、数量和日期均为示例；“公共”是既有可见性标签，不意味着绕过资源授权。可检索状态应在实现时统一使用共享语义颜色（位图不同卡片的绿色存在轻微差异）。没有进行运行时权限、响应式、交互和动画测试。

等待用户对修正版确认，再进入代码阶段。

## 完整生成提示词

使用内置 image_gen，以首页效果图作为视觉参考，未调用 CLI 或 API 自编脚本。

```text
Use case: ui-mockup.
Render ONE corrected Chinese desktop KNOWLEDGE SPACES OVERVIEW for DHE 企业知识中枢, landscape 16:10, high fidelity flat full-screen UI, crisp Simplified Chinese. Input image1 is the current design-suite homepage STYLE/SHELL REFERENCE ONLY. Keep its full-height primary left navigation, topbar, copper logo, palette button, ivory/violet theme and subtle background decoration style. Do not alter other screens. This is a revision only of the knowledge page.
Critical user correction: preserve the EXISTING CARD-BASED knowledge-space entry page, NOT a list, NOT a file table, NOT a split-pane library manager. There must be NO secondary left library sidebar, NO file rows/table, NO huge upload drop-zone on this overview. Content begins immediately to the right of the single primary sidebar and uses the available width. Each card represents ONE KNOWLEDGE BASE, not one file. A card opens the existing separate details state, not a permanently visible pane.
Theme: main ink violet #4B4E72, warm ivory canvas #E9E5D9, warm-white surfaces #FFFEF9, neutral dark #2D2D37, secondary text #686675, fine border #C9C5C5. Keep existing copper brand emblem copper. Top-level headings Songti, body and functional labels clean sans-serif. Card radius approx 12px and quiet shadow; preserve book-outline icon (Lucide BookOpen type), do not introduce photographs, 3D book covers, thumbnails, random graphics or giant ornamental numbers.
Global sidebar exactly as reference: DHE / 企业知识中枢 at top, 首页, 智能对话, 知识库 (SELECTED with pale violet fill and slim violet left line), thin separator, 运行与质量, 系统治理; bottom demo admin profile. Topbar "企业工作空间"; right "设计预览 · 示例数据", palette icon and "配色" (CLOSED), bell, example admin avatar. Same alignment and rhythm as reference. Any grid/arcs/dots are faint and only behind the MAIN CANVAS to the right of navigation, not painted over sidebar or topbar. This is a static frame; retain the concept of existing subtle background decorations, not a new decorative system.
Overview header: small "KNOWLEDGE SPACES", large Chinese title "知识空间", subordinate sentence "把文档变成 Agent 可调用的知识现场". A small further helper "管理当前账号可管理的知识库，打开空间后查看文件与处理任务。" On the same header row at upper right use only "刷新" and purple "+ 新建知识库". The main heading should be compact, not a huge marketing billboard or thick hero card. Add quiet "管理视图 · 示例数据" below the header so permissions and fictional data are clear.
Main content: a natural responsive grid of THREE COLUMNS and TWO ROWS, approximately 20-24px gaps, cards roughly 330px wide and 280-300px high in reference-scale viewport. Five actual-looking but explicitly fictional knowledge-space cards and one existing dashed CREATE card as the last card. No enforced giant blank area, no faux spreadsheet. Keep the cards approachable and similar to an actual knowledge workspace, not a dashboard of equal KPI tiles. The user explicitly LIKES cards for this page.
Each normal card structure MUST preserve actual UI: top left 40px pale violet icon tile with thin open-book icon; top right small neutral visibility label "公共" and a discreet outline trash icon for authorized delete; title; concise 1-2 line description; two little side-by-side information cells labelled "文档" and "检索状态"; bottom thin separator with created date on left and "打开 ›" on right. Whole card is the opening affordance. The "公共" label is existing visibility metadata only, not a promise of universal access. On all cards examples are clearly named 示例.
Card 1: title "示例产品资料", description "产品手册、规格说明与相关技术资料。", 文档 "15", 检索状态 "可检索" with small semantic green dot, footer "创建于 2026/09/01".
Card 2: title "示例制度资料", description "员工手册、行政流程与制度说明。", 文档 "9", 检索状态 "可检索", footer "创建于 2026/09/03".
Card 3: title "示例技术规范", description "技术标准、检验规程与操作要求。", 文档 "13", 检索状态 "待发布" with a quiet amber dot, footer "创建于 2026/09/04".
Card 4: title "示例操作手册", description "设备使用、作业指引与维护说明。", 文档 "7", 检索状态 "可检索", footer "创建于 2026/09/06".
Card 5: title "示例培训资料", description "内部培训讲义与岗位学习资料。", 文档 "5", 检索状态 "未发布" with neutral gray dot, footer "创建于 2026/09/08".
Sixth card: restrained dashed border, centered plus icon, title "创建新的知识空间", helper "为一组文档建立独立检索范围。", small purple "点击填写信息" affordance. This is the EXISTING create-card pattern; keep it. No extra new workflows.
Design priorities: preserve the current card metaphor and click-into-space hierarchy; only harmonize theme/typography/borders and spacing with the approved-direction suite. No left knowledge list, no file list, no table, no upload control on overview, no search/filter bar that is absent from existing overview, no card/list toggle, no fabricated storage quota/KPI hero/security-score/AI bot. Keep authorized deletion as a quiet actual icon, no destructive red main buttons. All UI text readable, calm visual rhythm, an application ready for work, not a landing page.
```
