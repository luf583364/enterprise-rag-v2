# EE-12 Execution / Evidence 能力对比工作台 UI 规格

状态：实现前冻结。业务语义与数据权限完全继承
`execution-evidence-comparison.v1`，本规格不新增指标公式或后端字段。

## 1. 目标、用户与约束

- 用户：系统 owner、管理员、审计与试点复核人员。
- 目标：在现有 `/admin/traces` 中用真实 Comparison Store 数据判断 Legacy 与 v1
  是否一致、差异出现在哪个维度、执行与 Evidence 如何流转，以及受限控制信息能否被授权审计。
- 保留现有 App Shell、二级导航、暖白画布、墨绿色动作色、Vue 3/TypeScript 和
  Console 设计 token；不引入第二套设计系统。
- 前端不计算新的业务指标、不估算 span、不补造对比记录、不读取客户原始行/SQL/全文。
- 当前 EE-13 未接入 Shadow；Store 为空必须显示“尚无真实对比运行”的空态。

## 2. 信息架构与阅读顺序

```text
线上 Trace
├── 请求诊断（保留现有页面）
└── 能力对比
    ├── 运行状态与更新时间
    ├── KPI：总请求 / 一致率 / 真 mismatch / P95 增量 / 数据控制拦截
    ├── 筛选：verdict / capability / page size
    └── 等高工作区
        ├── 左：服务端分页请求列表
        └── 右：差异摘要 / 执行 DAG / Evidence 流转 / 版本与数据控制
            └── 受限审计抽屉（显式 purpose，独立授权接口）
```

选中请求后才加载 detail 和 graph。切换页码或筛选条件必须重新请求服务端；禁止在浏览器中
对完整结果集做假分页。趋势只从当前真实页的记录生成，并明确标记“当前页分布”，不冒充历史趋势。

## 3. 布局

- `1440px`：KPI 五列允许紧凑显示；主工作区左 `320px`、右侧自适应；两栏高度
  `760px`，内部独立滚动。
- `1680px`：左 `340px`，右侧详情保持单一主阅读列，页签内容不横向挤压。
- `1920px`：左 `360px`，整体仍受现有 workspace 宽度约束，不创建全屏营销式画布。
- `< 1280px`：工作区改为上下排列，不截断信息；每个区域不再强制 760px。
- 列表与详情使用 `align-items: stretch`、同一高度变量和 `min-height: 0`，保证左右等高。

## 4. 组件与状态

- `ComparisonFilters`：原生 label、select 和每页条数；支持键盘与 focus-visible。
- `ComparisonRequestList`：button 列表、选中态、服务端分页；显示 verdict 文本和图标语义，
  不能只靠颜色。
- `ComparisonMetricRow`：使用服务端 summary；无数据时显示 `0`/`—`，不推算。
- `ComparisonDiffMatrix`：逐维显示 outcome、reason code、Legacy/v1 安全计数或状态。
- `ExecutionDagGraph`：使用真实 graph nodes/edges；同时提供可访问表格，不依赖图形识别。
- `EvidenceFlowPipeline`：按 Evidence 治理计数和 sufficiency outcome 展示；partial 状态显式说明。
- `ComparisonTrendChart`：当前页 verdict 分布；提供同数据表格替代和单位/范围说明。
- `RuntimeProvenancePanel`：仅显示 release/profile/source snapshot hash 等安全引用。
- `RestrictedReplayDrawer`：用户选择 `incident_investigation`、`audit_review` 或
  `regression_analysis` 后主动请求；展示 loading/denied/expired/unavailable/ready，关闭即清空。

页面状态必须覆盖：`loading`、`ready`、`empty`、`error`、`permission-denied`、
`feature-disabled`、`partial`、`stale`、`restricted-denied`、`snapshot-expired`。
接口失败只给重试和原因，不回退 Mock。

## 5. Token、排版与图表规则

- 仅使用 `--console-*` 与全局 `--c-*` token；不新增硬编码品牌色。
- 标题沿用 ConsolePageHeader；正文 13–14px，指标值使用 tabular numbers；ID/hash 使用
  `var(--font-mono)` 并截断显示、保留 `title`。
- verdict 必须同时有中文文本、英文 code 和状态符号。
- 图表必须有标题、范围“当前服务端页”、数量单位、图例和可访问表格；关闭动画以满足
  reduced motion。

## 6. 验收

- 真实 API：summary/list/detail/graph/restricted-view；源码不存在 comparison mock/fallback。
- 过滤和分页参数出现在网络请求中；切换请求按 ID 获取详情和 graph。
- 左右栏在 1440/1680/1920 等高，列表与详情内部滚动。
- 空 Store、禁用开关、401/403、404/410、503、部分 graph 缺失都有明确状态。
- 所有交互可用键盘完成，焦点可见；DAG/趋势具有语义表格替代；状态不只靠颜色。
- Vitest、`vue-tsc`、Vite build 和 ESLint 通过。

## 7. 明确假设

- EE-12 不新增运行开关：它消费 EE-11 的
  `FF_V2_EXECUTION_EVIDENCE_COMPARISON`，后端关闭时页面显示功能未启用。
- EE-13 前无真实 Shadow 记录属于正常空态，不代表前端失效。
- `updated_at` 超过 24 小时仅标记“数据可能陈旧”，不改变后端 verdict。
- Restricted Replay 的业务授权、TTL 与 Audit 由后端决定，前端不得缓存解密结果。
