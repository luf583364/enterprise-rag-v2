# 角色管理页面改造与验收

按负责人提供的最终渲染图完成真实 `/admin/roles` 页面改造。范围是角色管理前端及局部组件，
未改变导航、顶栏、全局配色、后端授权、API、数据模型或运行开关，未建立静态演示页。
开工前保存当前页面及工作区状态到本地忽略目录 `logs/role-management-20261022/`，保留其他任务改动。

## 定位与改动依据

- `modules/console/routes.ts` 将 `/admin/roles` 挂到 `RoleManagementPage.vue`。
  页面直接使用 `authorizationApi` 与 Auth Pinia，不存在独立角色 store。
- 原右侧包含“角色详情／权限能力／成员”三个页签；详情页有分散统计和说明，桌面布局被固定高度撑开。
  原能力选择器展示全量目录，不能作为“当前角色已配置权限”的只读清单。
- `/api/admin/roles/:id/capabilities` 返回当前角色完整能力定义；全量 `/api/admin/capabilities`
  继续用于配置选择器。`/:id/users` 返回完整成员和 total，当前接口没有分页。
- 全部成员读取响应 total；有效成员统计响应中 `assignment.effective=true` 的分配，
  不在浏览器根据账号状态、日期重新推断。角色目录成员数仅显示列表接口给出的 member_count。
- 原角色详情成功结果曾检查角色 ID，但错误和 finally 没有检查请求身份，A→B→A 也可能串状态。
  现在使用页面局部请求序号约束成功、错误和结束状态，卸载或清理详情时使旧请求失效。

## 文件清单

| 文件 | 用途 |
| --- | --- |
| `apps/web/src/modules/console/pages/RoleManagementPage.vue` | 左侧目录、右侧摘要、双页签、成员表格；保留原操作；请求隔离、状态反馈及深链接 |
| `apps/web/src/modules/console/components/authorization/RoleCapabilityList.vue` | 当前角色真实权限表；先过滤完整集合，再预览六项；展开、收起和完整说明 |
| `apps/web/src/modules/console/components/authorization/capabilityDisplay.ts` | 在原展示映射中补充已核实的业务、模型接入、网络模块中文名，不解析权限编码 |
| `apps/web/src/modules/console/pages/RoleManagementPage.test.ts` | 更新既有页面边界检查，移除旧固定高度和稀疏详情布局断言 |
| `apps/web/src/modules/console/pages/RoleManagementPage.superadmin.test.ts` | 保留受保护角色成员分配测试，适配新摘要和账号状态列 |
| `apps/web/src/modules/console/pages/RoleManagementPage.runtime.test.ts` | 默认选择、统计口径、同名 ID、A→B→A、失败重试、刷新移除、深链接、定义与成员权限分离 |
| `apps/web/src/modules/console/components/authorization/RoleCapabilityList.test.ts` | 六项预览、完整搜索与模块筛选、收起保留条件、空状态及缺失字段 |
| `apps/web/e2e/role-management.spec.ts` | 使用拦截接口在实际 Vue 页面验证新交互、长文本和原创建、编辑、能力配置、成员分配契约 |
| `scripts/verify_role_management_runtime.mjs` | 正常登录真实本地服务，读取接口对账、检查实际页面并截图；禁止真实角色／成员写入 |
| 本文 | 实施范围、验证证据、功能边界及回退说明 |

## 最终行为

目录按稳定角色 ID 选择，名称与类型在首行，标识与已提供的成员数在次行；同名管理员可通过标识区分。
长名称、标识可省略并完整查看，缺少成员数显示“成员数未提供”。目录和详情顶部对齐，高度由内容决定。

摘要集中显示名称、类型、启用／归档状态、保护标记、标识、版本和说明。
只有精确匹配已核实英文种子说明的内置角色才做中文展示；自定义说明保持原文，不写数据库。
长说明收为三行，可展开。菜单复用 AppActionMenu，状态复用 StatusBadge。

默认页签为权限能力，计数来自角色完整已配置能力。成员页签显示后端 total，
右侧单独表达当前有效成员。默认展示至多六条权限，搜索和模块筛选对完整角色权限集生效；
页签总数不随筛选改变，匹配数单独显示。超过六条匹配时在当前面板展开，完整清单内部滚动，
收起保留条件。换角色重置该清单，保留当前页签。缺字段明确展示缺省，不补写能力含义。

能力编辑仍使用原 CapabilityCatalogPicker 和原影响预览／版本校验，从“更多 → 配置权限能力”进入。
配置草稿不修改已保存清单的计数。原创建、编辑、启停、归档、恢复、归档删除、成员分配、撤销、
分配有效期及刷新均保留；受保护角色定义只读与 `identity.role.assign` 分开判断。
成员表保留姓名账号、后端账号状态、分配状态、有效期、原因和有权执行的操作。
成员响应没有部门字段，本次没有跨接口拼造部门或扩展后端。

原 `user_id` 用途保留；局部支持 `role_id` 和 `tab=capabilities|members`，
`tab=overview` 兼容落到摘要及默认权限页签。没有新增路由，也不改变全站 URL 策略。

## 实际验证

- 前端全量 Vitest：156 文件、1327 测试通过。
- `npm run build`：vue-tsc 和 Vite 构建通过。
- 角色页、既有归档生命周期、人员角色分配 Playwright：17 项通过。
  写操作使用测试接口拦截，包括创建、编辑、配置预览／保存、归档／恢复／删除、成员分配／撤销和有效期保护。
- 本次涉及文件 ESLint：0 errors、0 warnings；`git diff --check` 通过。
- Impeccable 检测运行一次，结果 `[]`；两轮有界视觉检查后结束。

正常登录本地 `127.0.0.1:5173`，通过实际服务读取：角色 6 个，全量能力 47 项，
所选管理员配置 37 项，全部成员 15 人，后端有效分配 1 人。这些是验收时的数据，未写入页面常量。
真实页面验证包括：默认六项、搜索尾部权限、组合筛选、展开收起、总数保持、菜单保护、成员页、
同名角色切换、页签保留和 URL 恢复；控制台无错误，角色／成员非 GET 请求为零。

1440 与 1920 下目录行高一致（约 69px），两栏顶部对齐，正常短说明摘要约 136px；
没有页面级横向溢出。较窄桌面保持布局，宽表在容器内滚动；未重新添加手机适配。
截图采用项目已有“酪黄远山”配色，亦核对原始配色，未为本页硬编码参考图色值。

真实截图和检查证据在本地忽略目录：

- `logs/role-management-20261022/preview-1440.png`
- `logs/role-management-20261022/preview-1920.png`
- `logs/role-management-20261022/expanded-1920.png`
- `logs/role-management-20261022/members-1920.png`
- `logs/role-management-20261022/checks.json`（接口数量、几何检查、错误和零写入记录）
- `logs/role-management-20261022/{frontend-final,e2e-final,build-final,lint-final}.log`

## 边界、回退与理解

未对真实角色执行创建、归档、删除或成员权限变更，未运行后端全量测试；此次没有后端改动。
长文本、缺成员数、失败重试及写入流程使用合成接口，正常目录、权限、成员和截图使用实际接口。
这不是发布或合并门禁结论，没有提交／推送，也没有把测试账号的历史成员记录清理掉。

无需新开关或 API 重启。回退本页和新增只读组件的本次 diff 可恢复原呈现，
保留 API 客户端、能力目录选择器和后端控制；不要整文件回滚覆盖开工前已有改动。

负责人明确了紧凑布局、真实数据、定义权限与成员操作权限独立的需求；未确认能独立解释全部实现。
后续理解点：以成员 total 和 effective 对照，说明为什么“全部成员较多”不等于“当前都拥有该角色权限”；
可用本次两个后端字段和只读页面复核，仍不由浏览器重新计算授权。

## 追加：固定左右面板，消除角色切换跳动

负责人查看真实页面后要求左右面板规格一致，切换时保持尺寸。此要求取代初版“面板随内容结束”的高度选择。
现在只由窗口高度决定共同面板高度，左右等高；角色内容、加载占位、空状态、失败、页签及展开均不改变外框。
目录头和搜索保留，目录内部滚动；右侧保留摘要和页签，主体内部滚动。超长完整说明在摘要内滚动。
面板不使用尺寸过渡，不增加动效；未改变原请求隔离、权限或操作。

- 改动仅为 `RoleManagementPage.vue` 局部布局、已有浏览器测试和只读验收脚本。
- 新增浏览器行为检查比较切换前后的完整边界：覆盖延迟加载、角色切换、页签切换和空成员角色，
  断言两侧等高且外框不变，不断言固定 CSS 数值。
- 相关单元测试 25 项通过；角色页和归档浏览器回归 9 项通过；构建和局部 ESLint 通过。
- 真实接口验收在 1440×1080 与 1920×1080 均记录面板高度 840px、两侧等高、无页面横向溢出；
  实际同名角色切换前后右侧外框完全一致，没有真实写操作。
- 最新截图仍在原 `preview-1440.png`、`preview-1920.png`；检查字段增加 equalHeight、panelHeight。
  本批日志为 `fixed-panels-{unit,e2e,build,lint,runtime}.log`。
