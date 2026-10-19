# 输入框附件预览布局调整

日期：2026-10-17。需求是参照负责人截图 2，将图片放在上方、文字编辑放在下方，并减轻文件大小与处理状态的视觉负担。

## 依据与范围

- `DialogueComposer.vue` 是当前对话页共用输入组件，原 DOM 将 textarea 放在附件列表前；所有附件共用一张带就绪底色的横向卡片。修改这一处可同时覆盖文件选择和粘贴，保留新/历史会话共用组件。
- 只读核对 [DSH ComposerAttachments](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/client/ui-attachment/src/client/ComposerAttachments.tsx)、[AttachmentRail 样式](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/client/ui-attachment/src/AttachmentRail.module.css) 和 [FileCard](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/client/ui-attachment/src/FileCard.tsx)：图片缩略图与普通文件卡分别呈现，缩略图角上有移除按钮，普通文件的元信息与上传/失败状态分开处理。读取时 Git tree 为 `1517a4dbca0a2789ff1d41ba439600f8547d23fa`，本地参考快照在 `logs/composer-attachments-20261017/reference/`；这不是发行版本号。
- 借鉴上述展示方式，尺寸以负责人截图为准；没有引入 DSH 依赖、存储或编排机制。没有向外部发送工程或附件；浏览器验收使用合成图片与模拟 API。

## 实际改动

1. 附件列表在真实 DOM 中移到编辑器上方，顺序是附件 → 文字 → 原文件快捷操作 → 底部工具。多附件在该列表内横向阅读，列表可键盘聚焦，删除按钮始终可访问。
2. 图片显示 112px 缩略图，完整比例适配，右上角移除；名称和大小在图下使用轻量元信息。普通文档继续使用紧凑文件卡；两者不再采用整块绿色就绪背景。
3. 上传显示进度，处理显示短标签“处理中”，详细阶段保留在 title 和辅助文本；就绪说明保留给读屏，失败原因和原重新处理/刷新入口保留。上传完成不能替代处理完成。
4. 原 `readyAttachments`、`hasPendingAttachments`、`canSubmit`、附件引用与上传/处理 API 均未改。手机端底部操作区允许模型名称收缩，发送按钮保持在输入框边界内。
5. 测试中的减少动态效果切换先等待两个浏览器绘制帧，再比较静态画面，避免把媒体查询事件抵达前的一帧误当成动效未停止；没有为此修改动效实现。

## 验证与限制

- 全量 Vitest：139 文件、997 项通过，见 `logs/composer-attachments-20261017/vitest-final.log`。新增/更新用例验证图像四种状态、普通 PDF、附件与编辑器顺序、元信息、移除入口和发送约束。
- 整份聊天浏览器回归：23 项全部通过，见 `playwright-final.log`，含上传、图片粘贴、删除、提交引用、历史恢复、无权限图片、会话切换、动效、模型菜单及已有功能。此前两条截图入口用例在当前工作区也通过；本轮保留了其它任务对截图入口的修改。
- vue-tsc / Vite 构建、三文件 ESLint 和 diff 空白检查通过，无新增依赖或公共合同。桌面 1440px / 手机 390px 已核对附件位于文字上方、没有页面横向溢出、草稿保留及发送按钮边界。
- 实际浏览器截图：`browser-results/chat-screenshots-and-paste-9b186-age-after-transcript-reload/` 下的 `attachments-above-editor-1440.png`、`attachments-above-editor-390.png`、`attachment-uploading.png`。

回退以 `logs/composer-attachments-20261017/before/` 的三文件快照为增量差异依据。源码和 E2E 文件已有其它任务修改，不能整文件恢复到 HEAD 或覆盖快照。没有提交、推送、部署、索引或后端改动；未重新验收真实文档解析或模型。负责人尚未确认对状态边界的独立理解，待理解点是“上传成功与解析就绪不同，减轻状态展示也不能提前放开发送”，可沿 `canSubmit` 与四状态测试核对。
