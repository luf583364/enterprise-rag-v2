# DHE 对话 Footer 最终改版交付记录

本记录更新于 2026-10-15，替代此前来源胶囊阶段的布局说明。以负责人提供的红框截图及“任何宽度都不得新增第二行操作区”为准。本次仅调整普通聊天回答 Footer，保留此前头像、正文、主题及其他任务修改。

## A. 本轮实际修改文件

- `apps/web/src/components/AnswerFooter.vue`（新增）：普通回答与 AnswerView 共用的单行 Footer、复制、可撤销本页反馈及既有更多菜单。
- `apps/web/src/components/delivery/citationPresentation.ts`（新增）：复用 Citation 筛选与安全展示元数据；保留原始对象，不创建 Citation 或变更身份。
- `apps/web/src/components/MessageBubble.vue`：删除原来的助手独立来源区、概念区和操作栏，改为一个 AnswerFooter；用户消息的时间与复制布局保持原状，清理失效的重新分析按钮样式。
- `apps/web/src/components/delivery/AnswerViewRenderer.vue`：仅聊天调用开启 externalSources，将来源交给共同 Footer；默认渲染行为保留，正文、状态、表格及报告操作不变。
- `apps/web/src/components/delivery/DeliveryCitationBlock.vue`：沿用共享 citation_ids 筛选；非聊天编号列表保留。
- `apps/web/src/components/CitationBadges.vue`、`RelatedConceptRow.vue`：支持容器决定默认展示数量，默认行为仍为前两项与 +N；支持展开、收起。
- `apps/web/src/components/AnswerFooter.test.ts`（新增）、`MessageBubble.test.ts`、`CitationBadges.test.ts`：覆盖共同 Footer、引用范围、流式状态、窄屏折叠及用户消息兼容性。
- `scripts/verify_source_capsules_visual.mjs`：复用原有 Playwright/Vite 合成数据验证，增加 Footer、反馈、菜单、320px 与折叠胶囊完整可见检查。
- 本记录。

`SourceCapsule.vue`、两个头像组件、ChatContainer、DialogueView、认证 Store、后端及共享 API/Event 合同未在本轮修改。

## B. 合并后的结构

```text
MessageBubble
├── 原有回答正文 / AnswerView / 表格 / 错误说明
└── AnswerFooter（唯一的助手来源与操作 Footer）
    ├── FooterLeft（仅有来源或概念时存在）
    │   ├── CitationBadges
    │   └── RelatedConceptRow
    └── FooterRight：复制 → 赞同 → 反对 → 更多
```

不是隐藏旧操作栏后再添加新栏；旧助手操作 DOM 已移除。来源及四个操作按钮始终同一行，Footer 实测高度 28px，按钮各 28×28px，图标 15px。无来源与概念时不生成左侧空容器。

左侧按实际可用空间展示最多两个来源；空间不足时减少为一个或仅 +N。展开仍为小胶囊，只在左侧横向滚动，不挤压四个按钮或产生第二行。来源和概念共存时来源优先，概念收折。展开后的收起控制保持在列表前端，键盘可访问溢出内容。

## C. 胶囊与 Tooltip

聊天 Footer 内胶囊高 28px、最大宽 150px、12px 字体、6px 间距，无默认阴影或渐变。真实名称保持原值，CSS 单行省略。相关概念使用已有主题信息色变量，不增加全局配色。

复用现有 SourceCapsule 的 Tooltip：悬停约 200ms，聚焦可读，Escape 关闭；body Teleport、优先向上、越界翻转与视口限制、减少动效设置均保留。完整文件名、实际页码及元数据不从文本猜测。文件点击沿用原始对象与现有详情事件，网页继续只允许经校验的 HTTPS URL，带 noopener noreferrer。

## D. 四类回答及数据边界

| 类型 | 支持情况 |
| --- | --- |
| 企业文档、临时附件 | PDF、Word、Excel、图片及通用文档，保留原始 Citation 和已有详情入口 |
| 互联网 | 只展示真实 public_web Citation、实际标题、校验后的 URL 与域名 |
| 业务数据 | 展示已有受控来源标签、实际指标、周期和截止时间，不显示 SQL、连接或物理表 |
| 纯常识及相关概念 | 只消费现有可选结构化概念，点击沿用下一轮提问事件；不从正文提词、不创造 Citation |

当前后端没有结构化概念输出，真实会话无此数据时不显示。AnswerView 来源严格按原有 citations block 的 citation_ids 筛选；无来源块或未匹配 ID 不额外回退到所有来源。多个来源块只合并展示已有引用，原对象与编号不变。生成中不提前显示 Footer 或未完成来源。

## E. 操作功能

- 复制：保留原文复制、成功/失败提示和恢复状态。
- 赞同/反对：负责人已明确选择“可撤销的本页标记，不提交后台”。两者互斥，再点取消；按钮 title、无障碍标签及状态提示明确此边界。不请求接口、不持久化，不增加身份状态。
- 更多：复用 AppActionMenu 的键盘、Escape、外部关闭和 body 浮层，保留查看处理详情、适用时的附件重新分析；消息时间放入菜单只读展示。
- 不新增不存在的通用重新生成或反馈后台接口。原有用户消息、头像状态、助手失败说明和来源打开事件保留。

## F. 验证结果

- 完整前端测试：133 个文件，884 项通过，0 失败。
- 类型检查及 Vite 生产构建通过。
- lint：0 错误，339 项代码风格警告；新 AnswerFooter 为 0 警告。未为清理既有警告扩大文件修改。
- 浏览器：共同 Footer、四个按钮尺寸与同一行、窄屏折叠完整可见、长名称省略、悬停延迟、焦点/Escape、Tooltip 防裁切、原始引用对象、复制、反馈互斥及撤销、更多菜单键盘操作、处理详情、附件重新分析、概念提问通过。
- 真实 SSE 解析器接收拆帧合成事件，实际历史适配器恢复合成会话；普通引用、AnswerView V1、附件、AnswerView V2 的 Footer 与编号一致。
- 1440/390/320px、四个现有配色及模拟深色容器检查通过；页面无横向溢出、无浏览器异常或非预期请求。生成中隐藏、结束后恢复共同 Footer。
- 人工检查桌面、窄屏、相关概念及深色截图。窄屏 +N 初次轻微裁切已修复并确认。
- 机械视觉检查仅命中 AnswerViewRenderer 原有报告区域的 3px 左边线；与本轮修改前副本一致，不属 Footer，依照限定范围保留。
- 相关文件 diff 空白检查通过。未运行后端 pytest，后端无修改；未触碰冻结评测集。

截图、测试及构建日志：`logs/footer-20261015/`。重点文件为 `original-1440.png`、`original-320.png`、`concepts-desktop.png`、`dark-host-390.png`、`tooltip-desktop.png`、`visual-checks.json`、`vitest.json`、`lint.json`、`build.log`、`design-check.json`。

## G. 未验证项、回退与理解点

本轮使用本地浏览器、真实前端组件及合成记录，未使用客户资料或真实后端；尚未做桌面端真实账号业务验收。深色为模拟容器兼容检查，不代表新增全局深色主题。后台反馈未实现，按已确认范围仅在本页标记。

用户明确豁免本轮完整 AOCI 读取；按源码与既有合同实施，不宣称完成完整索引认知。收尾维护的原始响应另存日志，不扩大为全库索引建设任务。

无后端、数据库、配置或运行时功能开关变更；没有提交、推送、部署或切流。回退仅撤销本轮上述文件的增量，不整文件恢复 HEAD。修改前副本位于 `logs/footer-20261015/before/`；此前来源胶囊和头像任务的修改应保留。

理解验收未确认。待理解点：本页赞同状态不等于后台反馈记录；点击成功只能证明当前组件状态改变，不能声称已提交。
