# 聊天技能菜单：空目录定位与前端说明修复

2026-10-25。用户在共享页面输入 `/`，只看到授权知识问答，无法开始表格技能验收。

状态：菜单空目录/服务未开放的说明已修复；共享表格能力尚未开通。本记录不将提示修复写成办公任务可执行。

## 根因与实际核对

- 当前 `.env` 指向 `data/app.db`。使用 SQLite `mode=ro`、`query_only=ON` 读取：managed_skills、managed_skill_versions、managed_skill_package_files、managed_skill_grants、managed_skill_runs 均为 0。
- 共享 5100 health 正常，实际 OpenAPI 包含管理员及员工 managed-skills 接口；5173 实际提供的 DialogueView 已调用 availableManagedSkills。并非前端遗漏已返回的表格条目。没有读取用户会话凭据或伪造登录。
- 菜单把提问示例与办公技能合并后，仅在整个列表为空时提示；知识问答示例掩盖了办公目录为空。接口辅助函数还把明确 managed_skills_disabled 的 404 静默转换为空数组。
- 默认 `enterprise-rag-dsh:0.2.1rc2` 的实际镜像仍为 `sha256:f3c3061319b3f98ed40635726f140eab5ee1a5a5f319c4261a4256bda7f2b72a`，不把磁盘开关 true 视为新候选已加载。

## 局部修改

- `apps/web/src/api/managedSkills.ts`：保留禁用目录的原错误，不再静默返回空数组；空成功结果仍为空，不虚构技能。
- `apps/web/src/views/DialogueView.vue`：分别保留办公目录错误与提问示例错误；一侧失败不影响另一侧可用内容；重试成功清除错误。按既有 system.runtime.read 权限提供管理入口。
- `apps/web/src/components/dialogue/DialogueComposer.vue`：即使有知识问答示例，也说明当前账号暂无办公技能；员工提示联系管理员，管理者可查看企业技能。加载中、错误、已授权但依赖不足分别显示。
- 上述三个文件的既有测试文件补充行为验证；不新增 API、权限、开关或后台职责。

## 验证

- `npm test -- src/api/managedSkills.test.ts src/components/dialogue/DialogueComposer.test.ts src/views/DialogueView.lifecycle.test.ts src/views/DialogueView.test.ts`：4 文件、131 测试通过。
- `npx vue-tsc --noEmit` 通过；相关文件 `git diff --check` 通过。
- 5173 实际转换后模块响应确认包含具体错误处理、管理入口与空目录组件；不是只核对磁盘。未执行当前用户浏览器业务任务，不将模块响应当端到端业务验收。
- 工作区原有大量未提交改动全部保留；上述文件的完整 git diff 不全部归属本次修改。

## 真正开通的边界

共享目录尚无任何技能，不能只靠前端补丁显示一个可执行的“处理表格”。已有具体候选材料见 [R3 PDF 候选](skills-v1-synthetic/r3-20261025/pdf/README.md)：隔离目录 office.table-processing 1.0.1/rev2，内容 hash 4ecaa7216a28c9e8e7f3e518aa96707298108b675c3751c4f26a9588e41b6e70，固定镜像 4a174128ca57b186f0e5d08a22c4d4776fdcfaeb0370e1a162262fdc985fde38，真实 trial bdfb5bfd-804e-4a99-8333-964fd9dfdfd4；不复制隔离 run/actor/目录版本到共享库。

共享加载、正式登记/试跑、具体生产 pin 发布及授权须沿既有维护与发布门禁。建议首次仅处理表格并限定当前验收账号，不开放其他办公技能或真实业务数据。本次未重启服务、修改共享数据库/配置/镜像标签、发布或授权技能，也未调用模型。回退仅撤销本次菜单/错误展示增量，不覆盖其他任务对同文件的修改。

负责人尚未确认独立理解；本次关键判断是“目录为空、无权限、依赖不可用、前端未显示”四种状态不能混为一谈。后续可用正式目录返回与对应发布版本核对，理解交接不作为额外完成门槛。

## 同日技能菜单 UI 优化

按用户提供的 Codex 紧凑菜单截图调整实际 `DialogueComposer.vue`，保留已有主题。图标、名称、用途、类型/状态分列对齐；可用项行高 44px，未就绪原因单独展开。版本退到悬停说明，键盘提示移至底部，空办公目录提示位于提问示例之后。窄屏用途换行；长列表使用方向键时仅滚动菜单。部分目录失败时，仍存在的列表保留完整 combobox 关联。

本次仅修改已有菜单组件，实际调用方仍为 `DialogueView.vue`；无新运行字段、配置、依赖、管理权限或技能条目。新增 `scripts/verify_skill_menu_ui.mjs` 复用仓库的隔离 Vite + Playwright 检查方式，所有目录内容均为合成父组件输入，拦截业务 API 与外部请求。

- 定向 Vitest：DialogueComposer 41、DialogueView.lifecycle 54、DialogueView 8，共 103 项通过（独立于上节批次，不累加）。`vue-tsc --noEmit` 与局部 `git diff --check` 通过。
- 浏览器证据：`artifacts/skill-menu-ui-1792898594776/result.json`，桌面、空目录、390px 窄屏截图同目录。验证列对齐、行高、搜索选中不发送、不可用项点击无效、长列表键盘滚动、Esc、空目录管理入口、部分错误下无障碍关联、加载及窄屏无横向溢出。浏览器错误与被阻止的请求均为零。
- 首次本机隔离页面因环境网络限制无法打开；自动批准本机浏览器验证后执行成功。中间一次检查脚本在 Esc 后重复填入相同 `/` 未触发重新打开，已改为清空再输入；未为测试修改产品的 Esc 行为。
- 此次截图不证明共享账号已获技能授权，也不证明 Office 执行通过；未重启、发布或开通能力。回退只需撤销本节对应菜单布局/滚动/无障碍增量，保留上节可用性说明及其他任务改动。

本次解决展示过大与信息列不齐；负责人理解尚未确认。仍需按实际目录返回区分“显示正常”与“技能已开通”，现有用户入口可在刷新后输入 `/` 核对。

## 同日管理员表格试运行：直接上传与范围确认

### 问题与交付

用户在“企业技能 → 处理表格 → 试运行”必须先跳转对话上传，再手填工作表与五项范围参数；截图中测试说明还是会议样例。本次只改前端操作链，不增加办公能力、跨层字段、模型用途、授权或发布动作。

- `ManagedSkillsPage.vue` 接入 `TrialTableUpload.vue`：所选会话内直接多选 XLSX / CSV，使用服务端已有 capability 选择 sync、job 或 original/job 上传路径，等待就绪后自动选中附件。未知模式、CSV 未开放、会话绑定缺失或不匹配均明确停止，不切换到另一上传路径。表格默认说明改为合成表格任务。
- `workbookStructure.ts` 在浏览器本地读取 XLSX ZIP/XML 或 UTF-8 逗号 CSV，识别实际非空单元格、表头与范围；不执行公式、不请求外部工作簿链接、不调用模型。复用既有 `OfficeWorkbookPlanV1`，建议不成为权限或后端验证依据。前端原无 ZIP 读取依赖，新增固定 `fflate@0.8.3`，未引入整套表格编辑器。
- `WorkbookPlanEditor.vue` 用可选建议与确认模式支持管理入口；员工对话的原手填调用保持默认行为。单工作表可预填，多表必须选择一个，表头和范围摘要可核对，手动编辑保留。确认前不向父组件交付可运行计划，文件、选区或对应关系改变后失效；等价父组件重绘不清除确认。
- 本地识别限定 8 MiB 文件、16 MiB 展开内容、1024 个 ZIP 项和 32 张工作表；建议范围沿用 10000 行 / 128 列 / 10 万非空单元格预算。重复或缺失表头、空行分区、常见汇总行、隐藏内容、合并格、公式、结构化表格等不自动确定选区，保留手动核对。此为结构启发式建议，不保证发现所有业务汇总行或歧义。
- 切换会话 / 关闭组件会终止本地上传请求和轮询，不将迟到结果带到新会话。已经保存的原件及已提交的服务端解析任务不被静默删除或宣称取消。选择原有会话附件仍可手动填写范围；本地识别只针对本页新选文件。

### 验证及边界

- 定向 Vitest 本批独立 125 项通过：`workbookStructure.test.ts` 13、`WorkbookPlanEditor.test.ts` 9、`DialogueComposer.test.ts` 41、`DialogueView.test.ts` 8、`DialogueView.lifecycle.test.ts` 54。覆盖 CSV 引号/换行/0/false、歧义提示、范围上限、伪造 ZIP 大小后的解压预算、明确确认与失效，以及既有对话调用兼容；不与以前批次累加。
- `vue-tsc --noEmit` 和局部 `git diff --check` 通过。首个类型检查命令误用了仓库不存在的 tsconfig.app.json，随后按现有 tsconfig.json 完成检查。
- `scripts/verify_trial_table_upload.mjs` 使用真实管理页与浏览器解析器，所有 API 为合成拦截；最终证据在 `artifacts/trial-table-upload-1792907050114/results.json`，同目录含 desktop-upload、desktop-confirm、mobile 截图。三种上传方式均检查“上传/就绪 → 识别 → 确认 → 修改失效 → 既有 trial 请求”，并核对请求引用、选区和 XLSX 格式。检查多表选择、隐藏行/合并格/公式手动确认、原有 Openpyxl 合成 XLSX、390px 无横向溢出、会话切换、上传拒绝、未知模式和错误会话绑定。无未预期网络请求、浏览器错误、发布或授权请求。
- 初次隔离浏览器访问被本机网络边界拦截，获准后运行。第一次真实组件检查发现父组件重绘重建 files 数组导致确认立即失效，已改为按请求内容变化失效，并加入等价重绘回归；保留中间与最终检查目录，不挑选真实模型结果（本批无模型调用）。
- 只读检查当前 `http://127.0.0.1:5173` 的 `ManagedSkillsPage.vue`、`TrialTableUpload.vue` 与 `workbookStructure.ts` 返回 200，实际页面模块已接入上传和识别；不代表用户现有浏览器已刷新。未重启共享服务、改后端/数据库/运行配置、发布技能或自动授权。
- 无新增运行开关：本次是既有上传及明确范围合同的前端辅助，后台原有能力开关、来源及模型授权、预算和验证继续生效。未进行真实 Office 任务、文件生成、模型或生产验收；兼容检查和试运行成功仍是发布前提。

回退只撤销本节前端增量与专用依赖（确认无其他新增调用后），保留此前菜单和其他并行任务修改。解决的是上传与填范围的操作负担；负责人独立理解尚未确认。后续亲自体验时需核对“识别建议 → 用户确认 → 实际提交范围”一致，不能把自动识别当作业务内容验证。
