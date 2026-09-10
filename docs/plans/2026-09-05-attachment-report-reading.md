# Attachment Report Reading Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 按用户给出的第二版示例恢复附件回答的连贯报告阅读感，改善空泛概览和过度压缩，不撤销上传修复或证据校验。

**Architecture:** 仍采用五层主链，前端只读取 Delivery AnswerView 的已验证内容。Analysis 候选生成可在既有预算/合同内改进主题覆盖；Delivery 只选择既有 claim，不生成概览事实或数值。

**Tech Stack:** Python/Pydantic、Vue 3/TypeScript、既有设计 tokens、pytest/vitest。

## 设计与方案选择

- 只改 UI 可以去掉标签/留白，但不能改善内容；只改模型提示也不会修复当前面板式外观。
- 采用两个独立的有界改动：附件文档阅读样式 + 既有语义分析/交付规则的内容完整性修正。
- 不退回任意旧 Markdown，不引入第二套分析路径，不用 UI 解析自由文本来推断表格、业务分组或引用。
- 用户第二版是风格/层次基准，不是当前附件的事实来源。不得把合同示例移植为考勤附件结论。

## UI 规格与验收

1. 保留 ConversationWorkspace、App Shell、会话栏、输入框、消息本身宽度。
2. 附件使用既有 AnswerViewRenderer 与 Narrative/Table/Citation block；以类型化 temporary_attachment 来源识别文档阅读模式，其他业务视图不变。
3. 阅读顺序尊重后端 block.order。成功时去掉“已验证交付”、重复 eyebrow、项目计数；失败/拒绝/部分证据告警与日期仍可见。
4. 标题约 18px、正文约 15px/1.78，复用现有色彩/间距 token；取消叠加的大段空白，不使用等高卡片。
5. 粗体/行内代码复用安全行内组件；HTML 必须转义。仅展示后端已有章节和表格，不推断新业务结构。
6. 保留可定位来源、键盘焦点、表格内部滚动；验证 1440/1680/1920px 和窄屏。加载、空、错误、拒绝、partial 状态不消失。
7. 此改动不涉及独立 HTML/PDF/XLSX/CSV 导出模板。

## Task 1: 附件阅读样式

**Files:** `apps/web/src/components/delivery/AnswerViewRenderer.vue`、`DeliveryNarrativeBlock.vue`、对应测试，必要时 `MessageBubble.vue`/测试。

1. 新增测试区分临时附件与普通业务视图，覆盖元标签去除、正文/引用/限制保留、恶意 HTML 转义。
2. 在既有组件内添加文档呈现样式，不读取历史 message.content 替代 AnswerView。
3. 运行相关 vitest、构建与响应式视觉验证。

## Task 2: 内容层次与概览

**Files:** 审计 `attachment_semantic_analysis_strategy.py`、`delivery_planner_v1.py`、`answer_view_projector_v1.py` 及其现有测试后，限于问题实际所属模块修改。

1. 查明角色覆盖、候选预算、验证剔除、Delivery 选择规则，先记录可复现坏例。
2. 当前合同内改善具体概览、不同主题发现、可验证建议的生成/保留。没有已验证概览或建议时不得编造内容凑满四段。
3. 不改变五层/SSE/DTO；如要求真正多层分组或计算表格超出现有合同，本批不擅自新增跨层字段。
4. 运行附件语义生成/校验/Delivery/全文/定点/空标题/上传回答历史的相关回归。

## Task 3: 集成与交付

1. 独立审查 UI 和后端 diff，保留本工作区前一轮 Oracle 与空标题修复。
2. 记录测试/视觉验证边界，重载后端并确认 ready；不伪造真实登录态验证。
3. 历史已存事实不重写；新样式可用于旧视图，新内容需重新分析。
4. 无新运行时能力或旗标；现有旗标、数据范围、权限与验证保持不变。

## 明确限制

示例里的分组、法律判断、公式和案例数字只有在原附件证据与既有合同可表达时才能出现。
若业务要求扩展层次化 finding/table 合同，另提合同方案供 owner 审核，不在视觉修复中暗改。

## 实施审计与范围澄清

审计发现现有 overview 角色已约定为 inference/结论，并没有独立文件简介。
因此 Task 2 不将同一条解释重复包装成两节：删除固定套话概览与随机事实结论回填，
改善 map/reduce 提示，但保留原角色、字数、预算及全部事实前提验证规则。
已向用户说明本批不能承诺达到长合同示例的内容详尽程度。后续合同能力不得伪装成排版修复。

UI 与后端补丁已实施；专项测试与四个宽度组件截图通过，完整记录见
`docs/decisions/2026-09-05-attachment-document-reading.md`。
