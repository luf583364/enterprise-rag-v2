# 管理员技能导入简化：本地实现与验证

入口：`/admin/managed-skills` → 添加技能。

## 本轮范围

沿用现有导入、检查、trial、发布、授权接口。未修改后端、合同、执行策略或共享服务。保留工作区原有未提交修改；页面修改前副本在 `artifacts/managed-skill-import-before/ManagedSkillsPage.vue`，不能用 Git 全部差异代表本轮成果。

本轮文件：
- `apps/web/src/views/ManagedSkillsPage.vue`：连续添加流程、自动检查、验证状态同步、部门勾选、明确失败状态。
- `apps/web/src/api/managedSkills.ts`：为原有 grants 响应补充已有合同的 TypeScript 类型。
- `apps/web/src/utils/skillGithubSource.ts` 与同名测试：GitHub 目录链接解析。
- `scripts/verify_skill_import_ui.mjs`：实际 Vue 页面隔离浏览器检查。
- 本说明。

## 实际行为与限制

1. 内置能力、GitHub、ZIP 共用一个入口；链接解析为原接口的 repository/ref/directory，支持手动修正。含 `/` 的分支名需人工核对，不能从 URL 无歧义推定。
2. 导入持久化后自动检查兼容性；检查失败可刷新状态或重试检查，无需再次导入。
3. 外部包依现有后端登记为 unadapted，不根据名称自动绑定执行器。普通入口明确显示暂不能启用，高级适配入口保留。
4. trial 继续使用现有真实会话、资料与验证合同；没有实现原型中的自动合成资料试运行。提交前说明可能产生模型费用。运行 succeeded 仍需对应当前版本/hash、后台 trial_run_id，才能进入启用步骤。部分交付不改写为全业务成功。
5. 部门可直接勾选；人员、角色、有效期折叠。新/未启用技能按现有接口先保存范围，再发布；这是两个操作，并非事务。授权失败或并发修订停止后续发布；发布失败保留授权已保存的事实，不自动重试。启用中的技能更新沿用已有授权，不在导入流程改变其当前受众。
6. 不新增运行时能力或功能开关，不改变权限、证据门禁和数据访问范围。

## 验证

- Vitest：`skillGithubSource`、`managedSkills`、`SkillRunPanel`、`WorkbookPlanEditor`，52 项通过。
- `npm run build`：通过，包含 `vue-tsc -b`。输出：`artifacts/skill-import-ui/build.log`。
- `node scripts/verify_skill_import_ui.mjs`：通过。实际 Vue 页面、隔离 Vite、API 合成拦截；覆盖正常顺序、GitHub/ZIP、未适配、检查失败、试运行失败、旧版本成功、授权失败、并发授权修改、发布失败、已启用技能更新、身份切换停止后续请求。证据与桌面截图：`artifacts/skill-import-ui/`。
- `node scripts/verify_trial_table_upload.mjs`：通过既有 10 组检查，含三种上传模式、选区确认、会话切换、拒绝上传及未知模式。证据：`artifacts/trial-table-upload-1792923642131/`。
- `git diff --check`：通过。

未进行真实 GitHub 拉取、真实技能发布/授权修改或真实模型试跑；未重启共享服务。浏览器结果是前端接线证据，不是后台真实业务验收。

## 交接

解决的问题：管理员需要手动跳转多个技术步骤；本轮将现有步骤串联、自动执行元数据检查，并减少开放范围填写。
负责人已确认的产品偏好：采用上一版管理员导入设计。技术判断的独立掌握情况未确认。
仍需结合后台运行核对的点：外部包能否适配及真实 trial 能否通过；应使用获准包和合成资料，分别核对检查结果、试运行终态、发布状态，不以导入成功替代执行成功。

回退只撤销以上本轮增量；页面可对照修改前副本逐段撤回，不覆盖其他窗口修改。共享服务与业务验收继续按既有约束。
