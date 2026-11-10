# 全站刷新按钮统一

用户要求将所有刷新按钮统一为企业技能页的图标加文字、细边框、轻圆角样式。此次仅调整前端呈现，保留既有请求、权限、禁用条件和错误反馈。

## 实现与范围

- 复用 `apps/web/src/modules/console/components/ConsoleRefreshButton.vue`，不新增组件、依赖或功能开关。
- 将组件的 console 局部颜色变量换为其对应的全站 `--c-*` 变量，让非控制台页面也继承正确主题。沿用 36px 最小高度、88px 最小宽度、8px 圆角、15px 图标、7px 图文间距。
- 本次接入 52 处原先独立实现的刷新或读取重试入口，分布于 33 个 Vue 文件；加上已有入口，全站 37 个 Vue 文件共 67 处使用公共组件。
- 保留“刷新规则列表”“刷新状态”“重新获取”等具体操作文字；加载时复用转动图标、禁用及 `aria-busy`。错误面板在重新进入加载状态后仍按原逻辑切换。
- 删除被替换按钮的独立样式和无用图标引用。附件“重新处理”继续使用原操作，仅“刷新状态”接入公共组件；自动刷新暂停开关、搜索、分页、上传重试、报告生成不改成刷新按钮。
- 不修改后端、DTO、授权规则、主题定义或已存在的其他任务改动。

主要接入范围：

| 范围 | 文件（相对于 `apps/web/src/`） |
| --- | --- |
| 业务及知识页面 | `views/KnowledgeView.vue`、`SalesBiView.vue`（销售和物流共用）、`ForeignTradeView.vue`、`HomeView.vue`、`ManagedSkillsPage.vue`、`MyAttachmentsView.vue` |
| 对话与附件 | `views/DialogueView.vue`；`components/AnswerFooter.vue`；`components/dialogue/DialogueComposer.vue`、`HistoricalAnalysisPicker.vue`、`PendingTaskNotice.vue`、`SessionAttachmentDrawer.vue`、`SkillRunPanel.vue` |
| 知识库权限及报告 | `components/KnowledgeBaseAccessControl.vue`、`SourceEgressGrants.vue`、`business/ReportPreviewDrawer.vue` |
| 控制台页面 | `modules/console/pages/` 下的 `ModelConfigPage`、`ProfileCenterPage`、`ExportsPage`、`DataServicesPage`、`RoleManagementPage`、`AuthorizationOperationsPage`、`BadCasesPage`、`DataDictionaryPage`、`DatasourcesPage`、`KnowledgeBasesPage`、`OverviewPage`、`PoliciesPage`、`QueryCatalogPage`、`TracesPage` |
| 控制台局部组件 | `modules/console/components/ModelConnectionDrawer.vue`、`authorization/UserRoleAssignmentsDialog.vue`、`overview/OverviewDashboardView.vue` |
| 测试 | `components/dialogue/DialogueComposer.test.ts`、`modules/console/pages/OverviewPage.test.ts`：适配公共按钮，并验证仅允许查询附件状态时不出现重新处理操作 |

## 验证

- `npm run build`：通过，包含 Vue/TypeScript 类型检查及 Vite 构建。
- 改动文件 ESLint：0 错误、无新增警告；98 条既有格式警告保持原状。
- 定向测试：4 个文件、66 项通过（公共按钮、输入框、总览、模型配置）。
- 全量 Vitest：157 个文件通过、1 个文件失败；1395 项通过、1 项失败。失败为 `DialogueView.lifecycle.test.ts:678` 的附件授权续期用例：断言仍期待 3 个发送参数，而现有调用传递 5 个。与任务前快照对比确认，`DialogueView.vue` 的 script 除新增组件 import 外完全相同；本次没有更改发送链路，也没有修改该失败断言。
- `git diff --check -- apps/web/src`：通过。
- 真实浏览器：登录本地管理员账号，检查 20 个真实页面中的刷新按钮及页面横向溢出，按钮高度、边框、字号和间距一致。
- 模型配置、企业知识库、销售 BI：实测 Enter 键触发原 GET 请求；加载期间禁用并标记 busy，完成后恢复可用。
- 模型配置、企业知识库、企业技能、销售 BI：保存 1440px 和 1920px 桌面截图。
- 模型配置详情弹窗：原始、豆沙墨青、酪黄远山三种主题，弹窗和页面按钮最终计算样式一致。
- 人员角色弹窗：仅在浏览器中模拟一次 GET 503，核对错误重试样式；取消模拟后点击“重新读取”恢复真实角色数据。无角色写入。
- 浏览器验证没有页面运行异常，也没有执行配置保存等业务写操作；登录操作除外。

## 截图与记录

本地运行产物位于 `logs/refresh-buttons-20261023/`（不提交）：

- `model-config-1440.png`、`model-config-1920.png`
- `knowledge-1440.png`、`knowledge-1920.png`
- `managed-skills-1440.png`、`managed-skills-1920.png`
- `sales-bi-1440.png`、`sales-bi-1920.png`
- `dialog-original.png`、`dialog-rose.png`、`dialog-butter.png`、`role-dialog-error.png`
- `browser.json`、`edges.json`、`lint.json`、`targeted.log`、`vitest-final.log`、`build-final.log`
- `changes.json` 和任务前 `before/` 快照用于核对局部变更，不可整目录覆盖工作区。

## 边界与回退

数据服务页真实目录在 10 秒观察窗口内仍在加载，未验收该页刷新按钮的实际渲染；并未逐一触发全部 67 个入口。后端测试及实际模型目录外部发现请求未执行。全量测试的既有失败仍需由附件发送链路任务核对。

回退时仅撤回本次公共按钮接入及局部样式清理，保留工作区其他改动，不进行数据库或配置回退。

此次解决了各入口外观分散的问题。负责人是否能独立判断组件复用方式尚未确认；待理解点是共享按钮使用全站主题变量，而调用页面继续负责真实请求和权限。复杂状态下的样式覆盖仍需要浏览器检查：后续新增刷新入口复用此组件，再核对加载和禁用状态即可。
