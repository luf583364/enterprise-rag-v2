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

> 以下是 10 月 15 日排版改动的记录；公式渲染能力后续已于 10 月 16 日补齐，见文末追加验收。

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

### 2026-10-16 追加：思考状态对齐与公式渲染

实际问题：思考行的 18px 头像与最小高度 28px 的按钮按顶部对齐；`SafeMarkdownContent → SafeInlineText → safeMarkdown` 原先没有数学 token 或排版器，截图中的 LaTeX 直接作为文字展示。上轮参考研究不等于已实现公式功能。

- `MessageBubble` 仅对思考行改为垂直居中，并用更具体的选择器清除头像原有上边距；其余消息布局保留。
- 共用解析器识别 `$…$`、`$$…$$`、`\(…\)`、`\[…\]`；独立公式保留内部换行。行内/围栏代码不参与数学解析，常见美元金额保留原样。不完整的独立公式暂以原文显示，闭合后再排版。
- 新增 `SafeMath.vue` 是必要的本地数学排版适配组件：浏览器原生文本与现有 Markdown 实现无法排版分式、积分及矩阵。使用按需加载的 **KaTeX 0.18.4** 与本地字体，兼容仓库 Node 20 CI 的依赖要求，并避开 `<0.18.2` 的 [trust 绕过公告](https://github.com/advisories/GHSA-238p-pmpm-9mq7)。没有为此升级 CI、增加 CDN 或后端能力。
- 按 [KaTeX 选项](https://katex.org/docs/options) 关闭不可信命令权限，限制公式长度、宏展开与尺寸；每次排版使用独立宏对象。不支持或错误的表达式给出可见提示并保留原文。MathJax 的 `\require{…}` 包声明不触发加载，只有内置支持的后续命令才能成功排版；原始消息和复制内容不变。
- `DeliveryNarrativeBlock` 的摘要/发现同样复用安全行内渲染，覆盖文档式与普通式 Delivery；不改 DTO、事实、数值、引用或执行层。

最终工作区验证：Node 24.13.0，**134 个文件 / 902 项前端测试通过**，类型检查与生产构建通过。新增测试覆盖截图中的高斯公式包声明与闭合曲面积分写法、多行公式、中文公式说明、强调中的公式、原始 HTML/链接/图片命令、宏隔离和失败回退。未在本机实际运行 Node 20 CI。

浏览器验收脚本 `scripts/verify_chat_math_ui.mjs` 挂载真实 AppShell / ChatContainer / MessageBubble，使用合成消息并拦截外部请求和业务 API。1440、1920、390、320px 下，头像/文字/思考动画中心差小于 1px，页面与消息区无横向溢出；处理入口可点击，流式公式闭合后正常排版，长公式可键盘横向滚动。脚本错误及非预期请求均为 0。截图和结果：`logs/chat-math-ui-20261016/`。

样式检测只报已有的 Delivery 引文侧线，本轮未改动它。当前开发服务已仅重启 Vite 清除旧依赖缓存，实测 5173 端口返回新对齐样式和 KaTeX 0.18.4；后端没有重启。回退只需撤销上述展示文件及依赖清单差异后恢复安装，不涉及数据迁移或开关。没有提交或推送本次改动。

本轮未重新调用真实模型或验算数学结论，也未做负责人理解验收。待理解点：判断“模型已经返回 LaTeX”与“前端已将 LaTeX 排版”是两个独立结果；下一步可刷新旧高斯公式消息对照验证，无需重新提问。

### 2026-10-16 追加：统一回答内部阅读宽度

负责人截图继续指出首段很窄、下方列表很宽。根因是 `SafeMarkdownContent p` 与 `DeliveryNarrativeBlock .summary-copy` 单独限制为 `max-width: 75ch`，而列表、表格和独立公式按消息容器宽度展开。移除这两处局部限宽，统一由已有消息容器决定阅读列；消息外层、输入框及页面布局不变。

截图中的行内公式竖向滚动条来自 `SafeMath` 同时开启两个方向的自动滚动。本轮仅保留横向滚动、隐藏竖向滚动并增加上下留白；浏览器验证分式基础盒没有裁切，独立长公式仍可通过键盘横向查看。

扩展原有 `verify_chat_math_ui.mjs` 的合成消息，加入与截图同类的长介绍、长列表和行内偏导分式；1440、1920、390、320px 下所有段落/列表/独立公式与内容列右边界的测量差均为 0px，行内公式无竖向滚动且未裁切，页面无横向溢出。截图及测量位于 `logs/chat-reading-width-20261016/`。前端 134 个文件、899 项测试通过，类型检查与生产构建通过；没有新增依赖、业务规则、接口或开关，未重新核验模型回答的数学真实性。

回退范围为本次两个局部限宽删除、公式溢出样式及验收脚本增量，保留此前公式渲染能力和其他未提交改动。负责人理解验收尚未确认；复核重点是段落与列表是否由同一内容容器决定右边界，而非各自随意设置最大宽度。

### 2026-10-16 追加：真实进度、介绍正文与 Markdown 分段

负责人明确了两个展示目标：等待期间可见实际处理过程；介绍性质的单主体问题适合正文，不能把长介绍硬塞进事实核验表。跟踪到的根因是 Goal 分支未接入现有进度适配器，且单主体 V3 事实交付也统一选择三列表格。后端并非没有 SSE：原来已发送 Markdown `answer_delta`，但较大的分段让长单元格近乎同时出现。记录为本次系统性复现案例：单主体介绍／单主体事实问答，以及多主体对照的进度与交付形态。

- 复用现有进度开关与 V2 信封，Execution 和后续交付操作共用同一个请求观察器，跨线程安全通知当前真实阶段，保留节点、run、revision 和递增 sequence。开关关闭／未协商时保留无进度事件路径；成功、核验失败及取消的原数据控制与引用不变。没有新增编排链、DTO 字段、模型调用或数据访问权限。
- 单主体、单目标、非 comparison 的结果改为原核验 Claim 段落与最后的限制说明；多主体、多个问题或明确对比仍用表格。Delivery 根据既有合同决定形态，前端不按“介绍”关键词猜业务结构。
- SSE 文本帧上限调整为 64 字符，仍是原核验边界之后的无损 Markdown 交付，不伪装成核验前的模型 token 流。前端缓冲未收齐的 Markdown 表头／尾行，随完整行到达更新表格，完成时呈现最后一行。原始引用与最终文本一致。
- 等待区显示真实阶段并默认展开已有步骤，完成后收起。路由尚未交接时只给通用等待说明，不编造工具操作或模型思维。进度变高时维持底部阅读；用户向上阅读时不抢滚动。消息与用户处理详情均显示整数秒，原始诊断毫秒保留。

验证：前端全量 **134 个文件／900 项测试通过**，生产构建通过；实际 API `.venv` 的进度、聊天进度接线、Goal Runtime、主体澄清、SSE 分段五个核心后端模块通过。SSE 与 Goal／Execution-Evidence 冻结检查 **26 项通过**，报告在 `logs/chat-delivery-20261016/frozen-checks.xml`。额外扩大的 43 模块回归未完整执行，不计入通过结果；本轮没有运行完整后端套件。

`scripts/verify_chat_progress_ui.mjs` 使用真实 Vue 组件与生产 `streamChat` 客户端连接本地合成 HTTP SSE：分别在分析未完成与第一帧到达时暂停服务端，证明实际进度及正文在 `done` 前可见；完成后验证介绍无表格、对比呈现两行表格、耗时为 46 秒。桌面／手机无页面溢出、脚本异常或真实业务写入；额外验证进度展开后跟随底部、向上阅读不被拉回。截图与检查结果在 `logs/chat-progress-ui-20261016/`。这些是合成数据验收，不表示重新查询了真实企业资料。

本地 `FF_V2_EXECUTION_PROGRESS_SSE_V1=true`，依赖既有 Goal 和资料能力；用仓库启动脚本重启 API 后 `/readyz` 就绪，复用原前端，没有迁移数据库。回退只撤销本轮展示选择、分段与进度接线增量；也可仅关闭进度旗并重启以回退该事件，但正文形态与帧大小需各自撤销。不改写历史消息，没有提交或推送。

负责人已明确介绍／对照的产品区分，尚未确认能独立定位 SSE 与观察器接线。下一步验证点是用日常账号重新生成一个介绍类回答和一个多主体对照，观察阶段更新、正文／表格和来源；本轮没有执行该真实业务验收。

### 2026-10-16 SSE 可见性补验：突发到达的短回答

负责人反馈效果改善后仍像一次性输出。新增 `scripts/verify_chat_stream_burst.mjs`，经真实 DialogueView、dialogue store、business 适配器和生产 SSE 客户端接入隔离 HTTP 样本；服务端不插入等待，单批写出全部 64 字符分段及 done。修复前 185 字介绍仅约 48 毫秒的可见增量，155 字对照约 50 毫秒。此前暂停服务端、手工映射组件消息的首帧测试，没有覆盖这一真实调用方及突发交付模式，不能证明短回答有可感知的流式效果。

最小修复位于共享 `apps/web/src/api/chat.ts`：调整既有浏览器帧让出节奏，小批内容分段显示，大批内容提高每帧批量，保持原 SSE 事件、顺序、正文和 done 的含义。没有新增打字定时器、依赖、事件、配置或功能开关；隐藏页面直接继续，取消仍立即释放等待。它是已接收、已核验内容的显示节奏，不是核验前的模型 token 流。

补验后介绍和对照均约 0.5 秒的可见增量、32 个中间绘制样本；对照表在 streaming 状态先出现第一条完整行，再完成第二行，最后全文与服务端样本逐字一致。样本与结果在 `logs/chat-stream-burst-20261016/`。前端全量 134 文件／901 项测试通过，含长突发自适应批量、隐藏页、取消和连接中断回归。回退仅撤销本次客户端节奏增量，不撤销此前 Goal 进度和正文形态修复；新页面加载生效，无后端重启要求。

本轮没有新发起真实业务模型查询；真实账号效果仍需刷新页面并重新提问确认，历史消息不会重播流式过程。负责人能独立定位接收／绘制边界尚未确认，仍需借助 AI 的点是区分网络事件到达与浏览器实际绘制；下一步可按本文样本观察同一回答的中间状态与最终文本。

### 2026-10-16 阶段状态文案与重复提问稳定性

负责人确认验收标准：在资料版本、权限和问题上下文相同的条件下，核心事实与引用来源一致，允许措辞变化。这里比较来源的文件／版本／定位，不要求不同请求的 citation_id 相同；相同 correlation_id 的请求重试幂等与新发出的相同问题也不是同一合同。

实际观察：会话中请求 `ecfde02b…`、`2794d4c3…`、`66e56481…` 均为 Goal 文档回答、introduction、同一 release/runtime snapshot，检索均为 80 候选、20 重排、10 上下文，3300 tokens；用户输入的存储摘要相同，历史选择为空。只读核对对应已存消息，最终来源分别为 Word＋PDF、仅 PDF、Word＋PDF。这证明差异产生于服务端，不能用前端引用错绑解释；这些统计不能证明逐条检索内容和排序完全相同，也不能仅凭引用数量不同判定事实错误。当前 Goal 请求未保存可用的 evidence_packs，不能声称已完整离线重放三次真实 Evidence。

定位到两个确定的可重复性缺陷：当前 published-model-access 结构化调用没有显式 temperature，旧 GLM 知识适配器的 0.0 配置不控制这条路径；Goal Evidence ID 由含请求身份的 admission 哈希生成，原知识提议／单条核验／批量核验将这些变化的编号直接发给模型。

修正范围限定在现有前端消费者、Analysis 的模型输入表示、现有 published 模型适配器：

- MessageBubble 根据真实 phase 决定动效与状态文字：准备时“正在思考”，明确检索活动时“正在检索资料”，执行／证据／分析时“正在处理”，交付时“正在整理回答”。旧 retrieval activity 不覆盖后续阶段；状态使用 aria-live。未报告检索时不虚构检索活动。
- published GLM／OpenAI-compatible 结构化请求显式 temperature=0，Ollama 写入 options.temperature=0。普通自由文本回答不改；授权、凭据读取、预算、无截断和失败语义保留。它降低采样波动，不是提供商的严格确定性保证。
- Analysis 每次调用生成局部模型代号，覆盖 evidence、subject、claim 引用；正文、来源、事实、时间和权限不变。模型输出先按原 schema 解析，再恢复当前请求的真实 ID，继续现有作用域、主体、完整性和独立语义核验。未知代号继续拒绝。不缓存旧答案，不改变 Evidence-owned 身份或前端 citation 映射，也没有跨请求状态。

新增三次重复输入回归：相同问题与事实、不同 request/evidence/subject/claim ID，发往合成模型的提议与批量核验 prompt 一致，回传事实及文件来源一致，而每次结果仍只引用当次 Evidence；另测未知模型代号必须拒绝。相关原有主体澄清样本改为读模型代号，保留最终真实主体／证据断言。浏览器验证 analysis 动效为 solving 时主状态为“正在处理”，并回归原首帧、表格、移动端和历史滚动。

这属于既有能力的缺陷修复，没有新增接口、SSE 字段、依赖、数据库表或能力旗。沿用本地已启用的知识语义分析／模型访问／执行进度旗；后端代码需要重启 API，前端新页面加载生效。回退只撤销本节三个生产文件及相应测试增量，不撤销已有 SSE、Goal 进度或其他工作区改动。没有提交、推送或阶段切流。

产品验收限制：合成模型回归验证输入稳定与身份隔离，不等同于真实模型三连问验收。temperature=0 无法保证所有云模型逐次绝对确定；也未新增答案快照锁定能力。仍需日常账号在当前权限和版本下连续三次提问，比较核心事实与来源定位；如果仍漂移，应记录每次有序 Evidence 内容及模型配置，再定位检索排序／提供商变化，不能改成无权限复核地复用历史答案。负责人已确认业务验收标准，尚未确认能独立定位各阶段；下一步待理解点是区分“来源定位相同”和“请求内引用 ID 相同”。

验证结果：前端全量 134 文件／907 项测试、生产构建通过；实际 API `.venv` 的 5 个核心模块 153 项通过，10 个相关调用模块及 2 个冻结评测模块 94 项通过（合计 247 项），JUnit 在 `logs/chat-repeatability-20261016/core.xml` 与 `callers.xml`。没有修改冻结评测。浏览器进度／流式／移动／滚动验证通过，Impeccable 对 MessageBubble 扫描结果为空；本轮不计为完整后端测试或真实模型三连问通过。

### 2026-10-16 固定早上的统一阅读列修复

追踪案例 `UI-CHAT-READING-WIDTH-REGRESSION-20261016`：负责人再次反馈介绍段落窄、后续公式／列表宽，普通回答和文档回答均受影响。早上的修复已移除段落与摘要的 `75ch` 上限，但当前工作区后续排版改动重新加入 `72ch`：`SafeMarkdownContent` 对段落／列表／引用限宽，`DeliveryNarrativeBlock` 对摘要／发现／限制说明限宽。不是仅凭截图猜测：修复前真实浏览器断言失败，1440px 合成会话中的段落右边界比消息内容列缩进 392px；当前 5173 服务确认为本仓库 Vite。

本次只删除这三处局部上限，在共享组件中注明消息容器统一决定阅读宽度。保留当前字号、行高、四种主题、渐变、公式渲染、列表缩进，以及 `DialogueView` 已确认的 1080px 消息／输入框共同上限。没有修改消息结构、业务内容、引用、SSE 或后端合同，没有新增能力旗、依赖或数据库变更。

扩展既有 `scripts/verify_chat_math_ui.mjs`，覆盖 1440／1680／1920／2560／3840px × 四主题共 20 组，包含普通 Markdown、公式、受控摘要／发现／限制说明和附件展示。所有对应右边界误差为 0px，行内公式未裁切，长公式仍可键盘滚动；思考状态和未闭合公式显示回归通过。验收用合成消息，不代表真实 SSE 网络或模型回答真实性验证。

将统一阅读列断言同时加入 `apps/web/e2e/chat.spec.ts` 的既有 Playwright 套件，使用实际 AppShell → DialogueView → 历史消息适配器 → MessageBubble／AnswerViewRenderer，复用合成身份与 API 替身。五档桌面宽度下验证段落、标题、列表、公式、引用段落、受控摘要／发现，以及两类助手消息同宽、消息列与输入卡片左右对齐、消息列不超过 1080px、页面无横向溢出。该用例随现有 `ci-e2e.yml` 的普通 Playwright 命令运行，避免仅有手工截图脚本；没有修改 CI 配置或增加审批步骤。

验证：前端全量 **136 文件／946 项测试通过**，类型检查和生产构建通过；新增真实会话页 Playwright 用例通过。20 组合成组件测量与修复前失败记录、截图位于 `logs/chat-reading-width-restored-20261016/`。只读请求当前 5173 服务，确认两个组件样式已包含本次阅读列说明且不含 `72ch` 局部上限；开发环境热更新，刷新页面即可，后端无需重启。生产环境仍需正常发布新前端资源，本次未提交、推送或部署。

回退只撤销本节增量，使用同目录 `restoration.patch` 与修改前目标文件副本核对，不做整文件 Git 还原，以免覆盖本来就存在的公式、字体等工作区改动。负责人已明确要求固定同一阅读列，尚未确认能独立定位样式上限；仍依赖 AI 的一点是判断宽度来自父容器还是局部段落。下一步理解验证可在浏览器中比较段落与公式外框右边界。没有重新发起真实模型／企业资料查询，也未执行无关的后端测试或移动端设计验收。
