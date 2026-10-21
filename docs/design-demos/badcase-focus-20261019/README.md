# 问题闭环：聚焦复核预览

这是布局预览，不是正式页面的替换。沿用 Vue 项目的业务语义；不连接 API、不落库、不修改路由、权限、样本隔离或五层架构。上一版保留，回退不涉及业务代码。

## 设计依据

实际任务：内部管理员从问题样本队列选出一条请求，阅读原文及请求终态，填写根因和正确结果，再保存或申请提升。

本次用到的产品材料：DHE 名称与现有印章、现有应用导航、61 条待复核/0 条候选的截图、两份具体 DOCX 名称、原始文档比较问题、碳纤维归纳问题、上下文追问、路由终态及原因码、正确结果的必填约束、离线隔离提升流程。这些都是截图和既有页面提供的上下文，不是新增运行结果。

页面信息顺序与依据：

- 先选问题：短标题、原文摘要、分类与时间；依据是同一队列中的五个样本。
- 再读原始任务：保留完整问题，不把问题当作占满数行的大标题。
- 再看请求结果并复核：显示截图提供的终态、授权结果和检索/执行状态，表单紧随其后。
- 需要追溯时展开请求证据：完整 ID、元数据与原因码放在抽屉，不常驻占据第三栏。

design-taste-frontend 抽取方向：`quiet-instrument` / The quiet instrument；seed `1891466856`。另外两个候选为 dense-tiles 和 one-motif。选择理由是本页的核心是持续复核单条样本，不需要卡片拼盘或视觉装饰。没有重新抽取。沿用现有系统字体与紫灰主题，采用色面区分区域。

概念：把本系统“确认正确结果后才可申请进入训练候选”的真实动作，组织成一张聚焦当前样本的复核工作页。交互是切换样本保留本次预览草稿、填写正确结果后改变申请按钮状态，以及按需打开请求证据。预览的按钮不会执行真实提升；正式隔离与授权检查不在本预览中模拟。

## 技能适用范围

用户明确指定该技能，但技能原本面向展示网站，并注明不面向应用屏幕。本次采用构图、内容层级、对齐及浏览器审查方法。按用户既有要求只考虑 PC，保留后台正文 14px、原始问题 16px。

检查中明确排除 `body-size`、`few-pictures`、`no-footage`、`focal-point`、`still-page`：应用不适合强制 16–20px 全站正文、四张宣传图、背景视频、营销大标题和至少八个入场动画。`measure` 的西文估算以半个字号为字符宽度；中文原文实际限制为 `64ic`，在受支持的 PC 浏览器中约 64 个全角汉字，不能按其西文估算数值直接缩成一条窄列。未给整个应用套 `data-ui` 来逃避检查。

没有使用外部照片、视频、生成图片或新依赖。使用现有 DHE 品牌图。列表短标题及摘要是为此预览人工压缩的展示文案，不冒充服务端已保存的会话标题。除首条以外，截图未提供完整证据，因此不展示或复制首条元数据给其他样本。

## 截图复核

上一版：三个并列区域竞争注意力，长问题与元数据同时占据首屏，选择一条样本后还需横向往返阅读。

ROUND 1

Seen in one second: 当前待复核的文档比较问题。
Idea (one sentence): 围绕当前样本集中阅读、判断与标注，证据按需打开。
Live thing: 样本切换保留预览草稿、正确结果影响申请状态、证据抽屉。
Layout words by section: queue=compact list / review=single work area / evidence=drawer。
Scores: design 7.0 · usability 7.5 · creativity 6.5 · content 8.0 → overall 7.1。
Caps applied: 这是应用界面自评，未套用营销网站的照片/视频及手机端评分，也不代表独立设计师评价。
Top three problems:
1. 1440 截图中底部说明占独立一行，减少表单可见高度；取消强制换行。
2. 短问题在列表中标题和摘要重复；删除重复摘要。
3. 抽屉中 requires_human_review 等长键名挤到值；允许键名换行。

ROUND 2

Seen in one second: 当前样本与人工复核入口。
Idea (one sentence): 同上，主工作区保持集中。
Live thing: 同上，真实浏览器已检查。
Layout words by section: queue=compact list / review=single work area / evidence=drawer。
Scores: design 7.5 · usability 8.0 · creativity 6.5 · content 8.0 → overall 7.5。
Caps applied: 同上，应用界面自评，不宣称获得 Awwwards 或真实用户评分。
Remaining limits: 4K 截图中工作区仍被拉得过高、居中后离导航太远；第三轮修正为从导航旁对齐、工作区最高 900px。900px 高度的窗口可在表单内滚动到选填备注；完整证据打开时会覆盖右侧部分表单。

ROUND 3

Seen in one second: 左侧问题选择与其相邻的复核工作页。
Idea (one sentence): 同上，超宽屏也保持相同的阅读起点，不拉长空白面板。
Live thing: 同上，补充检查选填备注可访问且底部操作位置不变。
Layout words by section: queue=compact list / review=single work area / evidence=drawer。
Scores: design 7.5 · usability 8.0 · creativity 6.5 · content 8.0 → overall 7.5。
Caps applied: 同上，应用界面自评。
Remaining limits: 真实复核效率尚未由负责人确认；900px 高度窗口的选填备注需要在表单内滚动。此处停止视觉迭代，不据自动检查宣称已被用户接受。

## 验证

验证脚本与独立截图位于 `logs/badcase-redesign-20261019/`。覆盖 1440×900、1920×1080、3840×2126、区域上下对齐、底部操作可见、筛选与空状态、键盘切换、切换样本保留草稿、抽屉 Escape 与焦点返回、无浏览器异常和无外部/业务请求。也通过本地 file 路径打开验证。

未改动正式页面，未执行真实样本提升，未做手机验收。负责人对“当前选中的问题应是主要阅读焦点”的理解尚未单独确认；实际节奏是否合适仍需在预览中体验。
