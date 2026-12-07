# B10 / RBAC-03 账号状态清理交接

2026-10-27，仅修改前端身份生命周期；未改后端权限、共享服务或模型配置。

原证据：[退出后页面文本](../agent-full-acceptance-20261026-run02/evidence/RBAC-03-after-logout.txt)及同名PNG。页头未登录，但`/admin/profile`仍展示原账号会话列表。修改前auth.ts、AppShell.vue、ProfileCenterPage.vue、router/index.ts均与原2744文件冻结清单hash一致。

首次偏离：Profile当前会话注销只调用clearSession；router守卫只在导航时触发，Shell仍挂载原页面；个人页本地状态和异步响应没有绑定身份生命周期。已有auth.identityRevision可直接复用。

修改：AppShell失去认证即移除受保护页并转登录；按identityRevision重建Shell子树，同账号内仍使用原route.path键。通知未读迟到响应不再回填，旧logout完成不再导航新账号。Profile同步清空个人字段、会话、活动、偏好及密码输入，异步响应只更新仍有效页面；旧保存/改密/注销不会重新初始化或清除新账号。无新模块、依赖、flag或合同。

文件：`apps/web/src/components/AppShell.vue`、`apps/web/src/modules/console/pages/ProfileCenterPage.vue`及新测试`AppShell.identity.test.ts`、`ProfileCenterPage.lifecycle.test.ts`。

修前Profile七项生命周期测试全部失败；修后七项加三个正向对照、四项Shell测试通过。最终7文件56项定向vitest通过（Profile、AppShell、auth、router startup、chat lifecycle），`vue-tsc --noEmit -p tsconfig.json`通过。首次类型检查误用不存在的tsconfig.app.json，后改用真实配置；两处测试Promise返回类型按实际API修正。

运行目录apps/web，测试命令：`node node_modules/vitest/vitest.mjs run src/components/AppShell.identity.test.ts src/components/AppShell.theme.test.ts src/modules/console/pages/ProfileCenterPage.lifecycle.test.ts src/modules/console/pages/ProfileCenterPage.test.ts src/stores/auth.test.ts src/router/startupRoute.test.ts src/stores/chat.lifecycle.test.ts --maxWorkers=1 --minWorkers=1`。

主执行者真实验收入口：员工个人中心→账号安全→当前会话退出，应进入/login且无旧列表；登录B后后退、刷新及直接A资源请求分别核对UI和后端。另保留非当前会话注销、当前账号资料保存正向对照。独立实例可延迟旧session/notification请求后切账号验证迟到回填。

回退仅还原上述四文件本子任务增量，不覆盖并行修改。当前源码和定向检查已完成，真实浏览器链及共享加载未在本子任务执行，由主执行者集成。
