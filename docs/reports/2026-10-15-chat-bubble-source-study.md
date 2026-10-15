# DeepSeek Harness / OpenClaw 对话气泡源码溯源

日期：2026-10-15。目标：找到可用于当前 Vue 对话气泡的真实设计实现；不继续意图路由研究，不修改业务代码、配置、DTO 或 SSE。

## 安装确认与调查方法

已安装 `reverse-engineer-anything`（REA skill，metadata version 42）：

- 本机：`/Users/shuker/.codex/skills/reverse-engineer-anything/SKILL.md`，附带 6 个参考文档。
- 安装源：`morluto/rea` 的 `b3b5c8b1334cae6b5c0644e4c5750a1e075646cd`，路径 `.agents/skills/reverse-engineer-anything`。
- SKILL.md SHA-256：`976e400f028618926c0b658ee50df79996f5f32402d33b49a23bfdbc232b45e6`，安装后与源文件逐字节核对一致。
- [技能原文](https://github.com/morluto/rea/blob/b3b5c8b1334cae6b5c0644e4c5750a1e075646cd/.agents/skills/reverse-engineer-anything/SKILL.md) 要求完整源码研究直接使用仓库工具，因此本次不安装 REA MCP 或原生反编译器。

固定源码版本，避免分支后续变化导致证据漂移：

| 项目 | 版本 | 本机源码 |
| --- | --- | --- |
| DeepSeek Harness 官方 Web UI | `571902028a75c64c1d767f4ae5fd099485f0ddf0` | `/Users/shuker/.codex/research/2026-10-15-agent-routing/deepseek-harness` |
| OpenClaw 官方 Web Control UI | `45863d4332af364bd3aaad7b94595ec8b6ddbd38` | `/Users/shuker/.codex/research/2026-10-15-agent-routing/openclaw` |

以下“事实”来自组件、CSS 和配置分支；没有运行两套 UI，不把源码推断描述成像素验收。此前对话中的 AI 效果图是设计概念，不能作为这两个软件的原图。

## 共同结论

两个项目所查版本的普通对话都采用“用户浅色气泡、助手开放式正文、执行过程独立呈现”。当前项目的普通助手回复继承白底、边框、阴影与内边距，并有 560px 的最小宽度；它与这两个参考实现的默认助手呈现不同。

可借鉴的是角色层级、自然高度、元信息位置和过程折叠，不需要引入它们的框架、会话模型或整套插件体系。

## DeepSeek Harness：适合作为主体排版参考

| 源码事实 | 固定版本证据 |
| --- | --- |
| 自有 React + CSS Modules 实现；Markdown 样式注释说明基线来自 deepsuite `@deepseek/md`，主题注释说明来自 `theme/global.css`。这是源码自述来源，不等于已证明与公开 DeepSeek 聊天网页完全一致。 | [Markdown 来源](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-primitives/src/markdown/MarkdownText.module.css#L1)、[主题来源](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-theme/src/styles/base.css#L1) |
| 用户消息右对齐；气泡 padding `10px 16px`，默认字/行高 `14px/22px`；宽度上限为 `min(正文宽度 × 0.702, 82%)`。 | [MessageItem.module.css](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-chat/src/client/chat/MessageItem.module.css#L3) |
| 圆角 token 为 20px；浅色气泡底色来自主题 token，当前对应 `rgb(237,243,254)`，不是组件写死的蓝色。 | [圆角](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-theme/src/styles/base.css#L18)、[颜色](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-theme/src/styles/design-platform.css#L267) |
| 助手正文没有气泡背景、边框或阴影；默认 `14px/24px`，正文块间距 16px；动作栏与正文分开。 | [AssistantMarkdown.module.css](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-chat/src/client/chat/AssistantMarkdown.module.css#L9) |
| 正文阅读宽度默认随列宽在 680–920px 自适应，还可被宽度偏好覆盖；四列及以上表格可借用正文两侧空间，窄屏保留列内滚动。 | [阅读宽度](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-conversation/src/client/skeleton/ConversationRoot.module.css#L381)、[宽表](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-chat/src/client/chat/AssistantMarkdown.module.css#L23) |
| 历史消息动作栏通过 opacity 在 hover/focus 时显现，保留空间；无 hover 设备常显。最新完成回答动作常显。默认动作按钮 28px，不能直接作为本项目触屏命中区规格。 | [动作可见性](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-chat/src/client/chat/MessageIconActions.module.css#L39)、[最新回答](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-chat/src/client/chat/TurnTailNodeView.tsx#L58) |
| 完成/失败/停止与耗时进入处理过程折叠头，正文和工具过程使用不同渲染节点。 | [TurnProcessNodeView.tsx](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-chat/src/client/chat/TurnProcessNodeView.tsx#L18)、[AssistantMarkdown.tsx](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-chat/src/client/chat/AssistantMarkdown.tsx#L67) |
| Markdown 流式与完成态共享渲染策略；代码块有独立语言/复制栏；部分已完成块在流式期间保持稳定。 | [MarkdownText.tsx](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-primitives/src/markdown/MarkdownText.tsx#L1)、[CodeBlock](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-primitives/src/markdown/CodeBlock.module.css#L24) |

设计稿来源边界：CSS 注释提到 Figma 的 `525/748` 比例和 `43:32997` 节点；本次检索未找到可访问的 `figma.com` 文件链接，不能据此声称拿到了原始设计稿。

## OpenClaw：适合作为消息分组与过程呈现参考

| 源码事实 | 固定版本证据 |
| --- | --- |
| 气泡由仓库自有 `.chat-*` CSS 和 Solid JSX 组件实现，并有 Lit 互操作；并非可直接复制到 Vue 的现成聊天组件。 | [组件](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/pages/chat/components/chat-message-bubble-view.tsx#L1) |
| 默认用户内容列上限 `min(900px,68%)`，右对齐；用户气泡 padding 16px。 | [用户列布局](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/styles/chat/startup-layout.css#L232)、[气泡与助手正文](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/styles/chat/startup-layout.css#L306) |
| 默认助手正文 padding `4px 0`，无背景、边框、阴影；一对一模式还会移除头像及其占位。 | [默认助手](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/styles/chat/startup-layout.css#L322)、[一对一头像](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/styles/chat/startup-layout.css#L338) |
| 用户底色采用主题淡强调色；浅色模式使用约 15% 强调色混入背景。 | [主题化气泡](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/styles/chat/grouped.css#L1313) |
| 时间、角色、操作在消息外的 footer；固定行高，hover/focus 显示，发送恢复状态始终显示；流式期间预留位置。 | [footer 样式](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/styles/chat/grouped.css#L133)、[渲染分支](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/pages/chat/components/chat-message-group-view.tsx#L435) |
| 工具过程合并为可展开工作摘要，结论保持独立，减少逐条工具消息占据阅读空间。 | [工作摘要](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/pages/chat/components/chat-message-stream-view.tsx#L353) |
| 另有可选双侧气泡皮肤：桌面宽度上限88%，18px圆角，首条朝头像角4px，助手padding14px 18px。它有lab开关门槛，不是默认展示。 | [可选气泡CSS](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/styles/chat/grouped.css#L1950)、[启用条件](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/pages/chat/chat-bubble-mode.ts#L20) |

本次 README、ui、docs 的 Markdown 检索未找到原始设计稿地址；源码中的默认态、可选皮肤及主题变化不能混为同一种固定外观。

## 对话目录的补充来源

两者都存在紧凑位置轨道，和当前项目展开式文字目录不同：

- DeepSeek Harness 按轮次导航，原始问题与回答生成短预览，当前轮强调；窄容器隐藏轨道。[TurnNavigator](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-chat/src/client/chat/TurnNavigator.tsx#L52)、[样式](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-chat/src/client/chat/TurnNavigator.module.css#L21)。
- OpenClaw 在内容溢出时显示消息位置轨道，提供原文预览、当前位置和跳转。[轨道可见性](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/styles/chat/message-layout.css#L7)、[轨道组件](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/pages/chat/components/chat-position-rail-view.tsx#L121)。

建议当前阶段保留文字目录，借鉴其按需显示、原文预览和当前项定位；不为气泡调整新增刻度轨道、虚拟化或导航存储。

## 适配本项目的最小方案（建议，尚未实施）

1. 以 DeepSeek Harness 的角色层级为基础：用户保留浅暖色紧凑气泡，普通助手回答使用开放正文；DHE 品牌与现有主题 token 保留。
2. 在 `MessageBubble.vue` 的普通助手样式解除白卡装饰与固定最小宽度。保留用户、业务表格、报告、附件、错误和澄清选项的独立状态；不能把业务输出一律改成纯 Markdown。
3. 继续使用现有 `AnswerFooter.vue` 管理引用、复制、反馈和更多操作；借鉴显隐时保留占位的做法，不复制第二套操作栏，也不把本页反馈标记描述成后台已收集反馈。
4. 继续使用已有 `ExecutionTaskProgress` 与处理详情入口，仅折叠既有安全过程摘要；失败、中断、授权限制与最终结论保持可见，不展示隐藏推理或内部提示词。
5. 正文只在阅读区控制行宽，表格按已有 Delivery 规则展宽；保留 `SafeMarkdownContent` 和 `AnswerViewRenderer`，不为视觉调整新增 Markdown 依赖或修改 Citation 映射。

相关现有实现：

- [消息渲染分支](/Users/shuker/AI/Agent-001/enterprise-rag-v2/apps/web/src/components/MessageBubble.vue:148)：头像、状态、进度、Delivery View、业务结果及安全Markdown。
- [气泡样式](/Users/shuker/AI/Agent-001/enterprise-rag-v2/apps/web/src/components/MessageBubble.vue:313)：共同白卡样式和普通助手最小宽度。
- [操作与引用](/Users/shuker/AI/Agent-001/enterprise-rag-v2/apps/web/src/components/AnswerFooter.vue:76)：复用现有来源与操作职责。
- [目录](/Users/shuker/AI/Agent-001/enterprise-rag-v2/apps/web/src/components/ChatContainer.vue:172)：保留现有问题定位机制。

这些是界面呈现建议，不改变五层主链、请求路由、权限、事实、数据字段和 SSE；没有新增运行时能力或功能开关。

## 验证与未知项

- 已核对两个源码 checkout 的 commit、相关组件/CSS与条件分支，安装技能文件校验一致。
- 未安装两个目标项目的依赖、启动页面或运行其测试；未找到可直接确认当前气泡效果的官方截图，因此不宣称已视觉复现。
- 未修改本项目气泡代码，未调用模型或访问客户业务数据。后续实施需按 1440/1680/1920 宽度以及移动端验证长文本、宽表、流式、中断、引用和键盘操作。
- 两仓库根许可证均为 MIT；如直接移植代码，应随代码保留相应版权和许可声明。[DeepSeek许可](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/LICENSE)、[OpenClaw许可](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/LICENSE)。
- 负责人对“气泡容器、正文渲染、过程信息、操作栏分别负责什么”的独立判断尚未核对；仍需AI协助将所选细节适配为现有Vue样式，下一步以浏览器真实渲染验证，而非概念图验收。

## 补充：最终输出的展示规则与本项目差距

本节回应负责人进一步要求：比较结果内容如何显示，而不只比较气泡外壳。仍使用上文固定版本。

### 先区分四种规则

1. **内容写作**：模型根据提示词决定说什么、是否写标题或表格；提示词指导不等于前端强制，也不证明每次模型都遵守。
2. **内容分流**：事件/DTO 区分答案、过程、工具结果、图片、附件、错误；这些类型决定选用哪个组件。
3. **排版渲染**：组件决定标题、列表、代码、表格、链接等支持范围，以及宽度、换行、复制和折叠。
4. **完成与阅读状态**：流式内容如何变成最终结果，停止/失败如何标记，来源和操作何时出现，读旧消息时如何保持滚动位置。

### 规则对照

| 项目 | DeepSeek Harness | OpenClaw Web Control UI | 本项目当前实现及差异 |
| --- | --- | --- | --- |
| 结果如何组织 | text/reasoning/image/tool-call 等按类型分流，正文按模型给出的 Markdown 呈现 | 先归一化消息，再按正文/JSON/工具/媒体/终态分流 | `MessageBubble` 优先 AnswerView，其次完成的业务结果，再用 SafeMarkdown；另有独立 table。具备结构化分流，不是单一文本气泡 |
| 是否固定“结论—依据—建议” | 本次检查的 Web/prompt/Markdown 链未发现统一强制模板；部署与插件可加规则 | 本次检查的 Web 与主 prompt 链未发现统一强制章节模板；工作区/provider 可加规则 | 证据问答 prompt 已要求“结论：”开头；结构化交付按 Delivery 的 section/order 显示。不同路径有不同内容规则，不能把某个 prompt 当所有聊天的总规范 |
| 标题与列表 | h1–h6、嵌套列表、任务列表、强调等 | Markdown 标题、列表、换行、删除线等 | 普通路径仅识别 # 至 ###，# 与 ## 都变 h2，#### 保留字面；单独一行粗体自动变标题；列表使用有限缩进而非完整嵌套树 |
| 代码 | 围栏代码、语言标识、语法高亮、复制独立组件 | 助手代码支持交互、复制、换行、折叠与 JSON 树等 | 普通 SafeMarkdown 只有行内 code，无代码围栏 block；多行代码会落入普通段落，缺代码块级复制和高亮 |
| 公式与图示 | 完成态可解析 TeX/KaTeX，流式过程暂用源码 | 该 Markdown 管线明确不渲染数学；完整 Mermaid 另有增强 | 普通 SafeMarkdown 无公式和 Mermaid 渲染；数学不是两个参考项目共同具备的标准，按实际需求决定优先级 |
| 链接与图片 | 放行规定协议的链接/图片；本地资源经 resolver | 链接与媒体有专门策略；普通聊天的远程 Markdown 图片默认不自动加载 | 普通 Markdown 只放行特定报告预览/HTML导出路径，其余链接保留字面；Markdown 图片不作为 img 渲染。这不等于附件上传或引用预览不可用 |
| HTML | 原始 HTML 作为文本 | 原始 HTML 转义，details/br 等由专门规则处理，再经过清洗 | Vue 文本插值，不执行模型 HTML。参考实现也不是任意 HTML 执行器 |
| 表格 | 模型输出 Markdown 表格后再按列数排版；≥4列等条件可扩展阅读宽度 | 表格独立 viewport、复制/展开等交互 | 既能解析普通 Markdown 表，也能按 DTO 显示业务/Delivery 表。≤3列使用文档布局，其余使用数据布局；结构化单元格保留缺失、脱敏、冲突等状态 |
| 流式完成 | 稳定块保留，尾部增量解析；最终消息校准正文，公式/引用完成后补全 | 稳定前缀与未完成尾部拆开，维护 DOM 身份；最终按完整内容解析 | delta 追加到 content；SafeMarkdown 的 computed 对最新全文重解析。Vue仍会patch已有DOM，不能据此声称整个DOM每次重建；复杂内容是否跳动/卡顿尚需浏览器实测 |
| 过程与答案 | 不同节点；多数模式完成后折叠过程，verbose 可保留展开 | 工作摘要可展开；thinking受显示设置控制；主答案不能藏在details里 | 已有 ExecutionTaskProgress 与处理详情入口，结果、错误和引用也有独立组件；可统一层级，不必重建事件体系 |
| 失败和中断 | 已输出正文保留并标停止；重试、超限、错误有状态行 | 显式 final_answer/终态选择；错误/中断与正文分离，必要时恢复历史 | 已有 error 状态、部分交付/拒绝/失败提示、处理详情和引用隐藏/显示规则；应保留这些状态语义，避免只仿正常成功态 |
| 来源引用 | 最终正文可带来源链接和脚注，工具卡也展示web来源；未在所查链找到本项目式Evidence Citation合同 | 有来源预览结构，由同run成功web结果与答案链接匹配生成 | 采用 Evidence-owned Citation 与 Delivery绑定，引用有独立组件。来源胶囊的视觉可以改，身份映射与验证不能退化成解析自由链接 |

### 关键原始源码

**DeepSeek Harness**：

- [内容类型与顺序](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-chat/src/client/conversation-nodes/event-projection.ts#L100)、[最终渲染分流](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-chat/src/client/chat/AssistantMarkdown.tsx#L76)。
- [Markdown支持节点与HTML规则](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-primitives/src/markdown/render.tsx#L273)、[表格列数规则](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-primitives/src/markdown/render.tsx#L475)。
- [流式/完成态语法](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-primitives/src/markdown/parse.ts#L21)、[最终持久消息校准](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-chat/src/client/conversation-nodes/assistant.ts#L164)。
- [过程折叠策略](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-chat/src/client/presentation-policy.ts#L23)、[工具视图注册](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-tool/src/client/apply.ts#L34)。
- [真实文件交付写作指导](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-deliverables/src/index.ts#L16)、[web来源写作指导](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/web/tool-web/src/search.ts#L315)。

**OpenClaw**：

- [消息归一化](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/lib/chat/message-normalizer.ts#L439)、[正文/JSON分流](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/pages/chat/components/chat-message-bubble-view.tsx#L283)。
- [Markdown解析配置](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/components/markdown-parser.ts#L129)、[清洗与降级](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/components/markdown.ts#L556)。
- [表格交互](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/components/markdown-tables.ts#L27)、[代码块交互](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/components/markdown-code-blocks.ts#L198)。
- [不渲染数学的明确边界](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/components/markdown-streaming.ts#L416)、[稳定前缀与尾部](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/components/markdown.ts#L650)。
- [最终答案选择](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/pages/chat/chat-assistant-reply.ts#L11)、[来源预览生成](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/lib/chat/source-previews.ts#L237)。
- [模型写作规则：主答案留在折叠外](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/src/agents/system-prompt.ts#L919)。

**本项目**：

- [普通Markdown解析范围](/Users/shuker/AI/Agent-001/enterprise-rag-v2/apps/web/src/utils/safeMarkdown.ts:12)、[普通正文渲染](/Users/shuker/AI/Agent-001/enterprise-rag-v2/apps/web/src/components/chat-home/SafeMarkdownContent.vue:9)。
- [多展示路径的优先级](/Users/shuker/AI/Agent-001/enterprise-rag-v2/apps/web/src/components/MessageBubble.vue:176)、[结构化block注册](/Users/shuker/AI/Agent-001/enterprise-rag-v2/apps/web/src/components/delivery/blockRegistry.ts:11)。
- [结构化顺序与附件布局](/Users/shuker/AI/Agent-001/enterprise-rag-v2/apps/web/src/components/delivery/AnswerViewRenderer.vue:47)、[单元格状态](/Users/shuker/AI/Agent-001/enterprise-rag-v2/apps/web/src/components/delivery/DeliveryTableBlock.vue:28)。
- [证据问答的写作指导](/Users/shuker/AI/Agent-001/enterprise-rag-v2/apps/api/app/domain/generation/grounded_prompt.py:17)。这只是该路径的prompt，不能扩大为所有普通聊天都强制结论模板。

### 本机定向探针：相同输入实际会怎样被解析

通过项目已有 Vite SSR 加载真实 `safeMarkdown.ts` 与 `SafeMarkdownContent.vue`，使用合成输入，没有调用模型、客户库或远程链接。结果：

| 合成输入 | 当前解析/SSR结果 |
| --- | --- |
| python代码围栏，内部为 `print("T03")` | 普通 paragraph，无 pre 代码块；原换行合为空格 |
| `总额为 $q \\times p$。` | 公式源码文字，无KaTeX |
| `[来源](https://example.com)` | 字面文字，无外部a链接 |
| `![图片](https://example.com/a.png)` | 字面文字，无img，也没有发起图片请求 |
| #、##、###、#### 各一条标题 | 依次为h2、h2、h3、普通paragraph |
| `第一行`、`第二行`之间单换行 | 同段内合为`第一行 第二行` |

这些证明当前解析/SSR行为，不等于已测量浏览器画面、帧率或滚动抖动。相关既有定向测试 `safeMarkdown`、`SafeMarkdownContent`、`AnswerViewRenderer` 共28项通过；没有为本次只读研究新增生产代码或测试文件。

### 值得优先处理的展示差距（建议，未实施）

1. **先对齐已有路径的排版节奏。** SafeMarkdown、普通业务文字、Delivery叙述块目前有不同的标题/正文规则；统一字体、段落间距和层级，但保留各自合同及业务状态。最先改变的是长回答的阅读感。
2. **补有真实输入需求的内容形式。** 代码围栏已经有确定的可复现缺口；安全外链、图片、公式各有不同资源与交互边界，应分别确认需要的范围，不能通过直接执行HTML来补。
3. **对复杂流式内容做实际验收。** 使用同一段标题、表格、代码、链接及中断样本，观察发送中、完成后、刷新恢复后的结构和滚动；参考稳定前缀/尾部策略前，先确认本项目的实际问题。
4. **按任务表达结果，避免固定栏目空转。** 记录查询优先展示已确认范围、数据表和来源/限制；澄清只保留原目标摘要与待补信息；分析按现有Delivery输出展示结论、指标或图表。这里是产品呈现建议，不代表参考项目有统一同名模板，更不改变当前业务语义。
5. **保留已有证据与异常表达。** 数值、脱敏、冲突、引用身份、未覆盖范围和失败状态继续来自后端；只优化可读性和交互，不让Markdown猜测替代受治理结构。

本次已完成源码规则和本机解析行为对照；负责人对不同输出路径职责的理解尚未核对。尚需AI协助的一个点是复杂回复的实际浏览器表现，下一步用统一样例在现有页面检查，而不是据静态源码断言像素差距。

## 已实施：阅读式对话界面

负责人已选定独立效果稿中的“阅读式”，并要求落实代码。页面继续属于 `ConversationWorkspace`，沿用现有 AppShell、全局导航、会话侧栏、调色板与底部输入区。本轮只修改前端展示，没有新增五层运行时能力、功能开关、接口或依赖。

### 改动范围

| 位置 | 本轮修改 |
| --- | --- |
| `MessageBubble.vue` | 用户消息采用紧凑暖色气泡，时间和复制位于气泡外；助手开放正文，移除白卡及560px最小宽度，保留品牌标识、角色标签和失败恢复入口 |
| `AppShell.vue` | 移除覆盖消息内边距、阴影、正文标题的旧 deep 规则；导航和应用壳结构不变，样式由消息组件统一负责 |
| `AnswerFooter.vue` | 来源与操作分成两行；复用原 Citation 选择、预览与打开事件；时间右对齐，触屏命中区44px，窄屏可换行 |
| `ExecutionTaskProgress.vue` | 安全进度标题与步骤入口合并为轻量折叠头；核验、资料局限、失败、中断等既有状态含义不变 |
| `ChatContainer.vue` | 问题目录改为轻量层级；仅前一助手路由为clarify，且当前服务端Context明确继承上一轮、act为clarify/follow_up时，将本轮作为“补充条件”；保留每条原消息及独立跳转 |
| `DynamicResultTable.vue` | 统一表头、等宽数字及横向滚动；新增格式化TSV复制、原生dialog展开、带32px重叠的连续列导航，保留键盘滚动和完整单元格内容 |
| `SafeMarkdownContent.vue` / `DeliveryNarrativeBlock.vue` | 统一正文和标题阅读节奏，移除标题粗色条；不改变解析范围、Delivery区块顺序、数值或引用身份 |
| `DialogueComposer.vue` / `DialogueView.vue` | 输入框改为14px圆角、取消常态阴影和底部装饰分隔，处理手机控件换行与上传图标；对话主区使用已有背景token。排队、模型选择、上传及错误逻辑不变 |

其中 `DialogueComposer.vue` 及其测试原本已有负责人未提交的回答方式状态修改，本轮保留；其他已有管理页、启动工具和运行指南改动未纳入本轮实现。共享消息和表格也服务业务问答、业务查询及Delivery，已在这些调用方上做回归。

### 验证证据

- Node **24.21.0**：前端全量 **133个文件、894项测试通过**。新增目录用例区分服务端确认的澄清、follow_up、新问题和无trace历史；更新旧样式断言与实时/历史DOM对照中的耗时入口。
- `vue-tsc -b` 与 Vite生产构建通过；`git diff --check`通过。
- 新增可重复运行的 `scripts/verify_chat_reading_ui.mjs`，复用既有隔离AppShell/DialogueView验收环境。只拦截合成API响应，禁止远程请求，不调用模型、业务查询或上传服务。
- 实际Vue页面检查 **1440、1680、1920、390、320px**：页面和消息区没有横向溢出；宽表可连续到达末列并返回首列；输入控件不超出所在区域。
- 验证表格复制、原生展开对话框、Esc关闭和焦点恢复、来源/操作分区、处理步骤折叠、流式隐藏最终操作及失败恢复入口。浏览器脚本错误为0，API写请求为0。
- 截图与检查结果位于本地 `artifacts/chat-reading-ui-20261015/`，是实际组件的合成数据验收，不是真实业务查询的截图。
- 当前Mac从不同目录启动命令会选中不同Node：apps/web下直接npm可能使用Homebrew **25.8.2**。该版本下6项登录态测试出现localStorage.removeItem错误；用隔离HEAD源码在同一Node25环境复现相同6项失败，Node24基线和本轮全量均通过。本轮没有为测试环境差异修改认证代码。

### 限制、回退与后续验收

- 本轮没有改变Markdown能力范围；代码块、公式、外链策略等不因视觉模板而自动扩展。真实查询的事实、字段、时间语义、脱敏与引用继续来自现有合同。
- 历史DTO未携带路由/Context trace时目录逐条展示，避免根据“上个月”等文字猜测归属；本轮不新增持久化字段。
- 为保持表格组件独立，展开使用原生dialog；这是较预览稿“收起目录展宽”的有意适配。相同数据被放大查看，不重新查询或计算。
- Vite开发环境可通过HMR或刷新看到修改；已构建部署需按原流程重新构建。无需后端重启或开关切换。
- 回退时仅撤销本轮消息、页脚、目录、表格和样式差异；`DialogueComposer.vue`及其测试已有其他改动，不应整文件git restore。没有数据库迁移或后台回退步骤。
- 未运行后台pytest，也未执行真实模型/数据库查询；真实SSE的滚动稳定性、刷新恢复与业务数据仍需在有授权的环境验收。本轮不代表发布或业务切流批准。
- 负责人本次已明确确认“目录归属应依据服务端澄清与继承标记”，未据此宣称已掌握全部展示链路。仍需AI协助核对的一点是线上真实请求是否发出对应标记；下一步用“T03原问题 → 补充时间 → 结果 → 刷新”逐步检查，而不在前端补猜测逻辑。

### 2026-10-16 GitHub 提交验证

仅提交本轮阅读式界面、相关测试、验收脚本及本报告；此前管理页、启动工具、运行指南和输入框回答方式逻辑仍留在本地。将暂存树导出到隔离目录后，以 Node 24.21.0 验证：133个测试文件、**891项测试通过**，类型检查和生产构建通过。这里的891项对应上传代码；上文894项对应同时含其他本地改动的完整工作区，二者不混用。上传沿用现有 `codex/record-range-query-20261015` 分支，不执行main合并或发布。
