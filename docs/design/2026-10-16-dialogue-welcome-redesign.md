# 智能对话欢迎态精简与源码参考

日期：2026-10-16。页面模板：ConversationWorkspace；路由 `/dialogue`。

## 目标与负责人决定

企业用户进入空会话后直接提问。负责人确认保留浅色方向，参考 DSH / OpenClaw 的设计逻辑；后续明确要求在欢迎语上方放左上角同款 Logo，移除输入框下方的“使用范围”及“直接提问，或上传文件一起分析。”辅助语。最终阅读顺序：品牌 Logo → 一句欢迎语 → 输入框及工具栏。实际权限不足和服务错误继续直接显示。

## 固定版本源码证据

源码核对使用本机已有 checkout，未启动两个参考项目，不将源码推断当成它们的运行截图；本轮实现为自有 Vue/CSS，没有复制其框架或模型控制代码。

| 参考 | 源码事实 | 本项目采用方式 |
| --- | --- | --- |
| DSH `571902028a75c64c1d767f4ae5fd099485f0ddf0` | Hero 态输入区在列内居中，聊天态停靠底部；使用 flex 而非 transform，避免影响 fixed 子菜单。[布局](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-conversation/src/client/skeleton/ConversationRoot.module.css#L503) | 保留现有空会话/消息态两个分支，欢迎态 Logo 和输入区居中，不新增定位或编排机制；原聊天态布局不变。 |
| DSH | 欢迎态输入至少两行；上传等辅助操作与发送按钮在同一底部工具栏。[输入框](https://github.com/deepseek-ai/deepseek-harness/blob/571902028a75c64c1d767f4ae5fd099485f0ddf0/packages/client/ui-conversation/src/client/skeleton/InputBar.module.css#L233) | 保留原 DialogueComposer；欢迎态文字区域 64px 最小高度，上传/回答方式位于左侧，发送位于右侧。 |
| OpenClaw `45863d4332af364bd3aaad7b94595ec8b6ddbd38` | 欢迎态区分身份、输入框、次级建议；次级内容可收起，模型配置缺失有独立 alert。[组件](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/pages/chat/components/chat-welcome.ts#L195) | 采用负责人要求的 DHE 身份标识；最终移除次级使用范围/示例，保留真实错误与恢复入口。 |
| OpenClaw | 欢迎标题采用 24px/600，窄屏/短屏进一步缩小布局。[样式](https://github.com/openclaw/openclaw/blob/45863d4332af364bd3aaad7b94595ec8b6ddbd38/ui/src/styles/chat/composer.css#L3404) | 标题 24–32px/600；Logo 56px；短屏内容可滚动，不把大标题与说明卡堆在首屏。 |

DSH 欢迎态与停靠输入共用宽度上限。本次只重设计欢迎态，采用已有独立 `--chat-start-width=860px`，完整会话继续沿用原 `--chat-content-width`，没有为追求一致而扩大改动。

## 组件、样式与状态

- 按负责人最终参考图，两级侧栏边界都只保留 1px 边框线；没有独立占宽的竖条、间隙或边缘阴影。调宽手柄透明覆盖在分界线上，不参与布局，也不在悬停时新增色带；键盘焦点仍可见。
- 两级侧栏开合统一为 PanelLeftOpen/PanelLeftClose 图标。历史栏可按钮收起，或向左拖过阈值后折叠成 64px；向右拖、点击或方向键可展开，展开宽度为 196–260px。折叠状态与展开宽度分别保存在布局偏好中。
- 复用 useResizableRail 的可选折叠能力，AppShell 原调用不启用此选项；修正未保存宽度时 Number(null) 被误当成 0 的问题，采用调用方已有默认值。取消或卸载时清理拖拽监听。
- 保留 AppShell、会话栏、导航与路由；复用 `dhe-brand-seal-sidebar.png`、DialogueComposer、既有主题 token、原生 details 菜单。没有新增依赖、后端能力或开关。
- 只在空会话主区使用 `--c-surface` 平底；保留现有配色选择。正文、边框、占位、焦点颜色继续引用现有 token。
- 输入区域桌面上限 860px，主工作区保持全宽；移动端使用剩余空间，Logo、标题和工具栏自然换行。发送按钮命中区 44px。
- 移除英文眉题、授权说明卡、使用范围入口、推荐问题及不再使用的推荐请求。权限来源仍为正式 capability；保留无知识/分析授权的直接说明，消息来源和实际授权仍由原运行链决定。
- 回答方式切换被配置关闭时，工具栏显示短标签“回答方式”，具体原因放在原菜单；真实请求失败仍显示不可用与重试，加载、禁用、资料接收方说明和模型切换规则不变。
- 上传、附件处理、技能 `/` 键盘菜单、输入与排队、历史恢复、发送失败重试、引用、目录及阅读式消息保持原行为。没有新增自动发送或模型请求。
- 非报表页面，本轮不涉及表格规则、图表、Markdown、报告预览与导出。

## 修改与验证

页面/样式：`apps/web/src/views/DialogueView.vue`、`apps/web/src/components/dialogue/DialogueComposer.vue`、`apps/web/src/styles/tokens.css`；侧栏交互涉及 `AppShell.vue`、`SessionRail.vue` 和 `useResizableRail.ts`。更新相关边界、生命周期与菜单状态测试；浏览器验收脚本为 `scripts/verify_dialogue_welcome.mjs`。

浏览器验证 1440、1680、1920、390、320px：无横向溢出，输入框处于主区中间，Logo 加载成功，使用范围入口不存在；另检查短屏、输入可用、技能打开/Escape、回答方式菜单打开/Escape、错误重试和无授权提示，页面错误与写请求均为零。此前阅读式对话验收也通过同一五种宽度，表格、目录、引用、过程和错误恢复保持通过。

前端全量 134 个测试文件 / 903 项通过，TypeScript 检查与生产构建通过。Safari 原管理员会话已验证 Logo 出现、范围入口移除、输入与上传可用。

补充浏览器验收：两级侧栏与相邻内容直接相接，仅有 1px 边框线，无占位色带，仍可拖拽。历史栏按钮收起、刷新保持状态、展开恢复宽度、左拖收起、右拖展开、方向键折叠/展开均通过。新增共享工具测试覆盖默认值、旧调用兼容、偏好持久化、反向拖拽、键盘及取消/卸载清理。

本轮为界面调整，不执行后端或冻结业务评估，不把合成页面验收视为真实模型/业务数据验收。浏览器快照在 `artifacts/dialogue-welcome-20261016/`，属于本机可重建产物。

PR #2 的 CI 发现四项端到端测试失败，本机均复现：欢迎态断言仍使用旧版说明；控制台断言仍要求顶部重复用户入口；消息定位同时匹配正文与对话目录；热更新测试将源码放在 Vite 默认忽略的 `test-results` 下。同步前两项产品断言、限定消息正文定位，并将热更新夹具移入系统临时目录（规范化真实路径、测试后清理），未修改产品逻辑或放宽权限/会话隔离断言。修复后全套 13 项端到端测试及受影响测试文件 ESLint 通过。远端随后暴露跨宽度切换时的测量竞争：两次 boundingBox 读取可能跨越侧栏折叠动画；改为等待原有尺寸断言成立，仍要求小于 1px 对齐误差，相关测试本机连续三次通过。本机验收采用独立端口及已安装 Chrome，GitHub Linux/Chromium 结果以 CI 为准。

后端 CI 随后确认仅两项主体澄清配置测试失败：绕过已有 configuration_surface_path，读取未入库的 application.local.yaml。改为复用合成配置入口，默认关闭、依赖校验、开关镜像及中文注释断言保留。新增两个禁止读取真实 .env/local YAML 的回归场景，修复前均复现失败，修复后连同主体澄清相关共 44 项通过。提前执行此前被 pytest 失败阻断的 Ruff 门禁，修正一处模块导入位置，并机械格式化 59 个文件；格式化前后 1435 个 Python 文件的 AST 哈希均一致。Ruff check/format check 全部通过；全套后端与评估结果以本次完整运行及远端 CI 为准，不上传私人配置或关闭检查。配置隔离原理的独立理解尚未验收，后续可核对“本机存在文件为何仍可能在 CI 失败”。

负责人已确认浅色、品牌标识与移除次级范围的设计方向；对布局原理的独立理解未验收。后续可用“为什么配置未开放收在菜单，而真实错误直接显示”核对这一判断。
