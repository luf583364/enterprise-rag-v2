# Model Settings and Dialogue UI Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 实现负责人确认的简单模型设置页和带供应商图标的聊天模型选择器。

**Architecture:** 复用现有模型接入控制面、用途分配和发布校验。前端只消费服务端授权的聊天候选；新增可选展示字段与受限图标读取，不改变路由、执行器、资料外发或历史归属。

**Tech Stack:** Vue 3、TypeScript、现有 Lucide、FastAPI、Pydantic、pytest、Vitest、Playwright。

---

1. 在 `network_policy/contracts.py`、`network_policy_service.py` 和共享类型中补充兼容展示字段；API 图标读取复用 availability 的身份、发布和权限检查。先补授权、禁用、未发布和数据隔离测试。不扩展 SSE。
2. 新增小型共享 ProviderIcon 与聊天模型选择器。沿用上传图标、明确 provider_key、本地内置资源、中性图标的顺序，不从模型名或地址猜测。补图标回退、键盘、搜索、单模型可见测试。
3. 调整 `DialogueComposer.vue` 底部工具行：附件与回答方式在左，模型与发送在右；保留队列、附件、外发提示和忙碌状态。所有已有调用方继续使用相同 props/events。
4. 重排 `ModelConfigPage.vue` 为单列设置；内联复用 `ModelConnectionDrawer.vue`，保留凭据清理、冲突保护、保存后测试、发布及回退。查看场景不产生修改；用途覆盖不丢失。
5. 运行受影响后端测试、前端全量测试、构建、适用回归和模拟 API 浏览器验收。记录实际实施截图；不把模拟数据验收宣称为真实供应商可用性验收。

回退：仅撤销本任务目标文件的补丁，保留工作区已有修改；新增展示字段为可选，旧客户端兼容。无数据库、索引、依赖、功能开关或部署改动。修改前目标文件快照位于忽略目录 `logs/model-ui-implementation-20261016/before/`。

## 2026-10-16 实际交付与验收边界

- 设置页已按批准的 DSH 样式落为 820px 单列：默认模型、紧凑服务列表、原连接编辑器内联、折叠高级设置。沿用保存草稿、保存后测试、验证发布和冲突保护；无修改不重复发布，专项用途覆盖保留。
- 聊天工具行左侧为附件与回答方式，右侧为模型与发送；单模型也可见，菜单向上展开，按服务分组，候选超过四个时可搜索，并支持键盘与关闭后焦点回归。忙碌时锁定切换，原多会话、队列和附件流程保留。
- 图标优先使用上传资源，其次使用明确 `provider_key` 对应的 GLM/OpenAI/Ollama 本地资源，其余显示中性服务图标。REST 候选增加三个可选展示字段，普通用户仅能读取当前授权且已发布聊天候选引用的图标；复用原控制面，不根据型号名猜品牌或补造历史归属，不改变 SSE。合同见 [Model Access v1](../api/model_access_v1.md)。
- 最终验证：前端 135 文件、911 测试通过，vue-tsc/Vite 构建通过；受影响组件 ESLint 零警告零错误，相关 Python Ruff 及 `git diff --check` 通过。后端网络会话 14 项，加模型接入/网络上下文及两组冻结评估 64 项，共 78 项通过，重跑不累计。两个受影响 Playwright spec 共 14 项通过，使用合成 API，覆盖桌面/移动端、多会话、队列、附件、冲突、管理入口与焦点；旧断言已按侧栏账号展示及缩放布局稳定性校正，未修改 AppShell。设计检测结果为 `[]`，最终审阅两项修正已解决，结论为 `ship`。
- 实施截图保存在 `logs/model-ui-implementation-20261016/browser-results/`；便于预览的三张副本位于 `C:/Users/19161/.codex/visualizations/2026/10/14/01a13836-be91-7dd3-99f7-2b7c977c4d2b/model-ui-implemented-20261016/`（`model-settings.png`、`dialogue-model-picker.png`、`mobile-model-picker.png`）。
- 既有 `FF_V2_MODEL_ACCESS_V1`、`FF_V2_NETWORK_MODES_V1`、`FF_V2_CONVERSATION_MODEL_SELECTION` 在 `.env` 中均为 `true`，本次未修改；依赖现有登录授权、已发布模型与网络策略。后端代码需重启 API 生效，本次未重启现有服务、使用真实供应商/客户数据或提交、推送、部署；未运行整体后端全库测试。回退仅撤销本任务补丁并重启，不能还原整个工作区；关闭既有开关会同时关闭其原有能力，不是仅撤销此次界面调整。
- 理解验收尚未确认负责人可独立判断。留下一个待理解点：图标由已授权配置投影，不从型号名推断，也不代表获得资料外发许可；仍依赖 AI 的判断是展示与授权是否一致，下一步用草稿/停用/跨数据域图标均不可读、当前获准候选可读的用例核对，并由负责人解释其中一个拒绝场景。

## 2026-10-16 两张轻卡片调整

- 按负责人确认的预览，仅调整 `ModelConfigPage.vue` 的模板容器与局部样式：默认模型单独成卡；服务列表、原内联编辑器、折叠高级设置和发布 footer 归入服务卡。两卡同宽 820px、间距 20px、圆角 14px；窄屏选择器与发布操作纵向排列。未改页面 script、权限、保存/探测/发布规则、API 或配置。
- 前端全量 135 文件 / 911 项通过，vue-tsc/Vite 构建、目标 ESLint、`git diff --check` 通过；模型接入 Playwright 3 项通过，覆盖原保存/发布顺序、冲突后凭据清理、焦点回归、场景切换不写入，以及新增卡片对齐、footer 归属和移动端无横向溢出断言。布局检测为 `[]`；独立视觉审阅结论为 ship。
- 本轮截图与日志位于 `logs/model-card-implementation-20261016/`，均使用合成 API；未重新验证真实供应商、客户数据、桌面端完整登录操作或全量后端。没有提交、推送或部署。回退仅撤销本轮模板/CSS及对应 E2E 补丁，修改前快照在该目录 `before/`，不得回退整个工作区。
- 布局归属的理解仍待负责人确认：把高级设置和发布 footer 放进服务卡，不等于改变其保存和发布职责；可用展开设置、切换场景不产生配置写入的浏览器用例验证。
