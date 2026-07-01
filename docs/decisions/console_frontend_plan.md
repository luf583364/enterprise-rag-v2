# AI 数据中台控制台 — 前端框架 + Codex 交接

> 视觉事实来源 = owner 提供的 6 张渲染参考图。本文档记录审计、已搭框架、以及
> Codex 本轮要实现的两个核心页面契约。分工:Claude 搭框架(壳/token/导航/路由/
> 占位/共享组件/核心页骨架),**Codex 实现核心页与真实数据**。不破坏现有聊天/知识库。

## 阶段 A 审计（已完成）

| 项 | 现状 |
|---|---|
| 前端栈 | Vue 3 + TS + vue-router + Pinia。**无 UI 组件库**(手写)、**无图表库** |
| **图表库** | ❌ 未安装 → 分析页需 **`echarts` + `vue-echarts`**(依赖 gap,见下)。ChartPanel/图表当前为 dashed stub |
| 现有页面 | `/`(chat)`/knowledge` `/console`(旧观测),**不可破坏** |
| 后端可用 | `/api/observability/{queries,audit,badcases}`、`/api/admin/*`、飞轮脚本;实验/Release/Dataset/Catalog 等**无后端**(P6+),前端保留占位 |

## 阶段 B 框架（已搭，本仓 `apps/web/src/modules/console/`）

- `styles/console.css` — `--console-*` 设计 token(深蓝 rail #0f1e3d、主蓝 #2563eb、卡片 10px 圆角、rail 232 / topbar 60 / padding 24 / gap 16),作用域 `.ai-console`,不污染聊天。
- `layout/`:`ConsoleLayout`(壳:侧栏+顶栏+内容+Mock banner)、`ConsoleSidebar`(深蓝、4 组 18 项、高亮、折叠)、`ConsoleTopbar`(环境选择/搜索/通知/帮助/用户)。
- `components/`:`ConsoleIcon`(内联 SVG,无图标库依赖)、`ConsolePageHeader`、`MetricCard`(5 语义色)、`StatusBadge`、`PlaceholderPage`(统一占位文案)。
- `nav.ts` / `routes.ts`:`/admin/*` 全导航路由;`ready` 页真实、其余 → PlaceholderPage。
- `pages/`:`OverviewPage`(5 KPI + 行动模块占位)、`ModelExperimentsPage` / `RetrievalAnalysisPage`(**结构骨架**,区块布局按参考图,内容待 Codex)。

参考图 → 路由:`总览→/admin/overview`、`线上Trace→/admin/traces`、`BadCase→/admin/bad-cases`、`文档与版本→/admin/documents`、`模型参数实验→/admin/model-experiments`、`检索效果分析→/admin/retrieval-analysis`。

## Codex 本轮任务(阶段 C/D，两个核心页）

严格按 owner 的详细规范(对话中"0.4/0.5")实现,**在我搭的框架内**:

1. **依赖**:`npm i echarts vue-echarts`;新建 `components/ChartPanel.vue` 封装 ECharts(浅色、清晰网格、统一配色、可读 tooltip、明确单位/时间范围)。
2. **`/admin/model-experiments`**(填 `ModelExperimentsPage` 骨架):左配置(5 折叠组,默认关键字段,高级收起)/中实验列表/右详情/底 指标对比(Route Acc·Recall@5·10·MRR·nDCG·Citation·Unsupported·P95,趋势色规则)+ 趋势图 + 失败样本(Top5 + 证据抽屉)。唯一主按钮"运行实验",不改线上 Release。
3. **`/admin/retrieval-analysis`**(填 `RetrievalAnalysisPage` 骨架):顶筛选(改动不自动请求,仅"生成分析"触发)+ 6 KPI + 配置对比图 + **准确率-延迟散点(可点→配置抽屉)** + Top配置/Query Cluster + 质量漏斗 + 失败案例(证据抽屉)。
4. **状态**:两页都要 loading/empty/error/permission-denied。
5. **Mock 红线**:Mock 仅 `src/modules/console/api/mock/`,开关 `VITE_AI_CONSOLE_MOCK`(生产默认 false),开时顶部已有"演示数据"横幅;**禁止**把 Mock 写进页面/伪装成 API/生产回退。
6. **验收**:1440×900 截图对照参考图逐项调;`vue-tsc`+`eslint`+`npm run build` 绿;不破坏 7+ 现有测试。

## Backend Gap（前端已保留占位，后端需补，owner 拍板优先级）

| 能力 | 状态 | 归属 |
|---|---|---|
| 实验 Run（frozen dataset+config→metrics）、Dataset Registry | 无后端 | P10 |
| Release 管理（list/diff/activate/rollback）、manifest | 无后端 | P6/P10 |
| 检索分析聚合(KPI/漏斗/cluster/散点) | 无后端 | P6-P7 观测扩展 |
| Trace span 明细、Bad-case 归因/ split/weight | 部分(P4-A 精简) | P6-P7 |
| Query Catalog / Policy / DataSource UI | catalog/policy 后端已有,注册中心无 | P9 |

> 前端保留键位(导航+占位页),后端一点点补齐;**契约以本文档 + 参考图为准,后端对齐前端**。
