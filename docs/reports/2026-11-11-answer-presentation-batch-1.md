# 第一批桌面回答呈现修复

日期：2026-11-11。按负责人要求逐批交付，本批只完成桌面前端基础。Markdown 指正文中的富内容，不是下载 .md 文件。用户明确不要求窄屏。

## 本批成果

- 同一回答内的文字、标题、列表、现有表格、流程图与基础时序图共用 `SafeMarkdownContent`。Mermaid 围栏完整闭合后才渲染；不完整围栏保持代码。非法语法、HTML、外链、回调、模型配置及超过限制的图示回退为转义文本，不伪造图示。
- 正文阅读宽度最多 50rem，沿用 16px/1.8 设计 token，修复 strong 被 inherit 抹掉的问题并调整标题间距。业务结构化表格仍沿用原组件和数据，不从自然语言重算。
- 传输中断不再追加到正文，外层异常不再覆盖已接收文本。连接状态由现有恢复区呈现，保留正文，提示先确认原任务，避免重复执行。已收到视图与明确服务端失败分别处理，不把任意 error 都称为断线。
- 普通复制保留完整 Markdown；复制部分结果加准确的未完成/待确认说明，不复制按钮文字。实时与刷新历史共用同一入口，历史数据不重写。

## 借鉴依据与实际采用部分

| 对照项目 | 本批采用的做法 | 没有据此声称的能力 |
| --- | --- | --- |
| [PI 助手正文组件](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/src/modes/interactive/components/assistant-message.ts) | 文本与图示走共享正文渲染，生成过程与正文分别呈现 | 不称全部 PI CLI 都有 P2 成果版本能力 |
| [DSH 聊天组件](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/client/ui-chat/README.md) | 回复与处理过程职责分开，复用现有组件与记录 | 不用工具成功或文件存在证明答案质量 |
| [RAGFlow Markdown 组件](https://github.com/infiniflow/ragflow/blob/main/web/src/components/markdown-content/index.tsx) | 通过共享渲染器呈现正文富内容，保持来源与显示职责 | 不把 Markdown 转 Excel 当成企业数据主链 |

详细上游调研及所查版本见 [对照记录](2026-11-11-delivery-systems-comparison.md)。本批没有照搬它们的架构，也没有增加第二条模型或分析链。

## 已确认原因与修复位置

1. `api/business.ts` 捕获传输异常后把错误说明追加到 answerParts；`MessageBubble` 又显示恢复说明。修复 adapter，不再让状态进入正文。修前定向用例确认：空超时返回异常正文；有部分回答时多出中断说明。
2. `stores/dialogue.ts` 外层异常直接替换 assistant.content。现在保留内容，错误记录在 trace。兼容 `stores/chat.ts` 使用本地 typed transportError，不修改 SSE 或共享消息协议。
3. `safeMarkdown.ts` 丢弃代码块语言，因此 Mermaid 总被当代码。保留闭合 Mermaid 的语义，沿用原 parser 与表格路径。
4. Mermaid 初次计算 SVG 范围时，节点 transform 尚未反映在测量中，产生裁切。已保留诊断观察：节点属性是 translate，而初次计算的变换矩阵仍是单位矩阵。严格渲染后的 SVG 在不可交互的隔离 ShadowRoot 中等待一帧再测量，校正 viewBox，最后作为不可交互的 SVG 图片显示。人工复查四个节点和三条箭头完整。

新增依赖为锁定版本 `mermaid@11.17.2`，按需加载，本地打包，不使用 CDN 或远程渲染。只放行基础 flowchart/graph/sequenceDiagram，最多 12,000 字符、80 条边；模型不能改变配置或注入 HTML、外链和回调。关闭/回退可还原本批 parser 和 SafeMarkdownContent 增量，重新显示原代码块；不涉及业务事实、数据范围或权限开关。

## 验证

- 前端：11 个相关文件，293 项通过。覆盖 API/SSE、两类 store、身份隔离、历史、状态、正文 parser 和 Bubble。记录在 `.tmp/verification/answer-presentation/20261111/frontend.xml`。
- 桌面浏览器：8 组检查通过，使用真实 AppShell、DialogueView、共享组件；合成接口走实际 POST → SSE parser → dialogue store → Bubble。完整回答保留表格与图示；EOF 缺 done 时仅保留部分正文且不重新 POST。实际 reload 后通过消息 API 恢复相同 Markdown。外部请求 0，未捕获页面错误 0。
- 图示安全：语法错误、配置指令、HTML 与链接回退为转义文本。流程图、基础时序图均实际显示；图示不会把正文发送给外部服务。
- `npm run build` 通过。Mermaid 为异步分块，构建仍提示存在超过 500kB 的块；未为消除提示扩展本批构建优化范围。
- 已有 RTF 防护：针对性 7 项通过。当前入口已拒绝伪装为文本的 RTF，本批未再修改附件解析。
- 扩展集合另发现 `chat.delivery-view.test.ts` 的一项耗时断言不匹配：预期“1 秒”，当前 `formatElapsedTime(1200)` 为“1.2 秒”。该次为 304 项通过、1 项失败。本批未修改该测试或计时逻辑，不能声称全前端测试通过。

浏览器命令：`node scripts/quality/verify-answer-presentation.mjs`。受限环境 Edge 启动失败后，改用获准的隔离 headless Edge；脚本封闭所有外部请求，并在退出时关闭自己的服务和浏览器。共享 5173 端口已有服务，验证实例自动选择空闲端口，未重启共享进程。

## 可查看的效果

- [桌面正文效果](answer-presentation-20261111/answer-body-desktop.png)
- [桌面整页](answer-presentation-20261111/rich-answer-1440.png)
- [完整流程图](answer-presentation-20261111/diagram-1440.png)
- [连接中断状态](answer-presentation-20261111/interrupted-desktop.png)

截图均为真实前端组件和合成内容；没有真实模型、客户资料或业务执行。没有原截图对应请求的修前浏览器截图，修前证据为保存的源码基线与失败用例，不将原型或不同请求拼成修前修后实测。

## 当前边界与下一批

本批源码及隔离验收完成，不代表共享运行实例已加载，也不代表真实模型内容质量已经验收。未修改后端生成规则、历史消息、根 .env 或权限；未运行完整前后端套件、真实月度订单/全量展示/Excel导出流程，未发布或提交 Git。

下一批重点是基于现有任务意图改进回答组织：何时直接回答、何时用正文表格或图示、总结如何避免重复并保留原文观点和限定。继续复用 Analysis 核验与 Delivery，不增加强制润色调用。涉及真实模型复验时沿现有外发与预算授权执行，不推断历史授权余额。

回退仅还原本轮增量，不能整文件覆盖后续并行工作。16 个修前文件与本批差异保存在 `.tmp/verification/answer-presentation/20261111/`；当前源码与检查指纹同处 `source-manifest.json`。
