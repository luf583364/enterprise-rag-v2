# EE-12 前端能力对比工作台复核交接

## 交付范围

EE-12 只增加管理可视化，不接 Shadow、不切换权威链、不查询客户数据源。入口为现有
`/admin/traces` 的“能力对比”视图；原“请求诊断”保持原布局和数据链。

## 真实数据链

```text
Comparison Store
→ EE-11 admin summary/list/detail/graph/restricted-view
→ console API client（无 comparison mock）
→ 左侧服务端分页列表
→ 右侧差异 / DAG / Evidence / Provenance
→ 显式授权的 Restricted Replay 抽屉
```

当前 EE-13 未接入被动 Shadow，因此 Store 为空时页面会明确说明“尚无真实对比运行”，
不会生成演示记录。

## 重点复核

1. `packages/shared-types/src/execution-evidence-comparison.ts` 是否忠实镜像 EE-11 API，未加入原始 rows/SQL/全文。
2. verdict、capability、page/page_size 是否由浏览器提交服务端，而不是加载全部结果后假分页。
3. DAG 是否只使用后端 nodes/edges/critical_path，Graph 缺失时是否拒绝估算。
4. 左右容器是否等高、内部滚动；1440/1680/1920 是否保持现有 Console 密度。
5. loading/empty/error/permission/disabled/partial/stale/restricted denied/expired 状态是否明确。
6. Restricted Replay 是否只有主动选择 purpose 后读取，关闭抽屉后是否清空。
7. 状态是否同时有文本/符号，DAG 和当前页分布是否有表格替代。

## 配置与回滚

EE-12 不新增开关，复用：

```env
FF_V2_EXECUTION_EVIDENCE_COMPARISON=true
```

关闭并重启 API 后，能力对比页显示功能未启用；请求诊断、聊天、Execution、Evidence、
Trace 和既有日志不受影响。

## 验证记录

- EE-12 定向 Vitest：`5 passed`。
- Web 全量 Vitest：`143 passed`（43 files）。
- `vue-tsc` + Vite production build：通过。
- EE-12 触及文件 ESLint：0 error / 0 warning；Web 全量 ESLint 退出码 0，仍有既有 `ProfileCenterPage.vue` 缩进 warnings。
- EE-11 后端管理 API 回归：`25 passed`。

Production build 仍提示既有主 chunk 大于 500 kB；本批没有引入新的框架或 ECharts 实例，
该 warning 不影响构建退出码，后续应作为独立性能包处理，不能在 EE-12 顺手改路由分包。
