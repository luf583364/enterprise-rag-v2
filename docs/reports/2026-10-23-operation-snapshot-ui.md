# 五层快照布局调整

本轮仅调整快照展示，保留此前采集修复和其他会话的修改，不改后端、状态语义或全局主题。

原问题：五张阶段卡同时铺开来源、状态、耗时和原因，版本卡与来源列表进一步挤占阅读空间。

现在默认展示五阶段导航、状态、真实耗时及运行指标。点击阶段查看同页详情，原因代码可展开；版本、数据来源、审计放入独立展开区。沿用系统字体与颜色 Token，没有新增依赖。未知耗时显示破折号，不适用/失败/兼容记录保持原语义；完整版本标识换行展示，移除来源区内滚动。

修改文件：

- `apps/web/src/modules/console/components/operations/OperationSnapshotPanel.vue`
- `apps/web/src/modules/console/components/operations/OperationStageRail.vue`
- `apps/web/src/modules/console/components/operations/OperationStageRail.test.ts`

验证：15 个定向用例通过；TypeScript 检查、Vite 构建、定向 diff 检查通过。真实浏览器测试覆盖阶段切换、键盘 Enter、代码展开、版本展开、请求切换后重置和 1440/1680/1920 桌面宽度，无 pageerror。

验收时共享 API 5100 无监听，因此复用上一轮隔离数据库及实际请求记录，连接自有 5519 API 与真实 Vue 页面完成浏览器验收，结束后停止隔离服务。没有重启共享服务，没有新增模型调用。

截图与可复核的浏览器断言在 `logs/snapshot-ui-20261023/`：`snapshot-overview.png`、`snapshot-expanded.png`、`snapshot-history.png`、`browser.mjs`。修改前组件备份保存在同目录。未检查手机端与全仓库测试。

本轮解决了快照信息拥挤的问题；负责人是否认可新布局仍待实际评审，不能把测试通过视为视觉偏好确认。状态含义仍沿用前一轮合同，后续可用任一失败请求检查其异常标识和原因详情是否足够直观。
