# 运维四页双栏对齐修复

问题：四页双栏使用 `align-items: start`，导致内容长度不同后面板底部错位；请求队列还有独立的 70vh 最大高度及 sticky 定位，无法跟随右侧详情高度。

本轮仅修改四页局部 CSS：双栏改为拉伸对齐；请求队列移除独立高度上限及 sticky，在共享行高内滚动；问题队列分页推至底部；知识库详情使用纵向 flex，使分页与左栏底部对齐。不固定整页高度，不截断右侧详情，不改 API、权限、数据和状态判定。保留四页此前未提交的实现。

文件：`apps/web/src/modules/console/pages/` 下 `OverviewPage.vue`、`TracesPage.vue`、`BadCasesPage.vue`、`KnowledgeBasesPage.vue`；`apps/web/e2e/operations-workspaces.mjs` 增加底边几何断言及展开后检查。

验收：

- 23 个定向用例、TypeScript 检查、Vite 构建通过。
- 隔离页面数据验收四页 1440/1680/1920，以及原测试附带的 390 宽度；确认上下边缘、展开详情、筛选、分页、权限状态，无页面错误。
- 正常登录共享 5173/5100 系统，只读检查真实数据。四页在 1440/1920 下左右底边差值均为 0 px，无 pageerror；请求诊断检查了用户截图中的 `3412627b-4586-401d-97ad-89cfa24ab2ba`。没有重启服务或调用模型。
- 证据：`logs/operations-alignment-20261023/live-result.json` 与 `live-*.png`；隔离完整布局截图在同目录 `browser/*-full.png`，其中数值为测试数据，不能当作运行事实。

未跑全仓测试；内容较少的一栏会留有正常空白以保持双栏等高，没有复制数据或拉大条目间距填满。视觉偏好仍需负责人评审。
