# Agent 思考粒子球

按所有者截图接入 Libraries.dev 的 Working 粒子球。现有前端为 Vue 3；安装 `thinking-orbs@0.3.2`，由 `ThinkingOrb.vue` 使用官方 `thinking-orbs/engine` 的 preset、frame 和 painter，不复制粒子算法，也不增加第二套聊天状态。npm 按官方 peer 依赖保存锁文件，客户端只导入 engine。

按所有者后续反馈，`MessageBubble` 在助手 streaming、尚无可展示答案/表格/AnswerView 时，仅显示独立的一行“助手 + 20px 粒子球”。等待阶段没有回答气泡、胶囊、计时或执行步骤卡；文字、表格或已批准 AnswerView 到达时切换为原有回答气泡。已有检索 activity 对应 searching，证据核验对应 weaving，分析对应 solving，交付对应 composing，其余对应 working。不能从动效推断事实就绪或工具成功。

等待行使用原生按钮，点击或按 Enter / 空格通过既有 `openProcessing` 事件打开本次请求的处理过程抽屉；Escape 关闭后恢复焦点。不额外添加等待文案或容器。

组件支持全部九种官方状态、64/20 两档尺寸、speed、dark、paused；当前四套配色使用原品牌 RGB。系统减少动态效果时显示静止帧；离屏或页签隐藏时停止帧循环，状态更新/卸载清理动画、可见性监听和观察器。SSR 不启动动画。

纯前端展示修改，不更改后端、SSE、授权、证据或 Delivery 数据语义，无新增 runtime capability/开关。移除该组件调用即可回滚展示；不必重启 API。

`node scripts/verify_thinking_orb.mjs` 使用独立本地页面和无登录浏览器检查无气泡等待行、20px 行内尺寸、粒子实际绘制、逐帧变化、搜索状态、配色、减少动态效果、恢复、答案到达切换、完成移除、paused 冻结及全部九种行内深色状态；不访问业务 API。截图位于 `artifacts/thinking-orb/`。完整界面验收复用 `node scripts/verify_workspace_ui.mjs`。

官方：[组件说明](https://libraries.dev/orbs)、[engine 导出](https://github.com/Jakubantalik/Libraries.dev/blob/main/packages/thinking-orbs/src/engine/index.ts)。
