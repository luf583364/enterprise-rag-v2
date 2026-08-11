# FDE 面试演示功能地图

> 目的：把当前前端能够展示的真实能力、数据边界和未接入能力一次说清，避免把静态界面误讲成生产功能。
>
> 演示结构：8–12 分钟主片展示端到端业务闭环；附录短片和文字索引覆盖剩余菜单。

## 1. 演示口径

### 1.1 状态标签

| 标签 | 含义 | 演示规则 |
| --- | --- | --- |
| `真实主链` | 页面连接真实 API，结果来自当前运行环境 | 可以进入主片，但必须说明数据源和版本 |
| `真实只读` | 页面连接真实 API，只展示治理或运行投影 | 可进入主片或附录，不执行修改操作 |
| `条件可用` | 代码和 API 已存在，但依赖开关、历史记录、索引或外部运行时 | 预检通过后展示，否则从主片移除 |
| `规划中` | 页面明确说明尚未接入运行时，不展示虚构数据或无行为控件 | 可在附录中证明边界意识，不能作为已完成功能宣讲 |
| `旧入口` | 已被统一工作区替代或没有导航入口 | 不进入正式演示 |

### 1.2 当前数据事实

- 经营分析读取 `validation_snapshot`：这是来自真实测试表的只读本地快照，不是构造 Smoke 数据，也不是 Oracle 实时直连。
- 当前活动知识索引是 **xlsx-only active index**。只有已进入 `xlsx-v2` 活动索引的内容可以作为演示检索事实；PDF 即使已上传，也不能声称当前可检索，除非录制前完成 PDF 重建、激活和回归验证。
- 对话、路由、检索、经营分析、Trace、Bad Case、评测、权限和报告页面必须读取真实后端；正式演示禁用任何前端 Mock 数据。
- 执行链路对比与答案质量复核属于质量控制面。它们用于旁路比较和人工验收，不是替换用户答案的第二条服务链。
- 主片只使用专用演示账号和脱敏数据，不出现密码、API Key、未脱敏主机、客户敏感字段或内部网络细节。

### 1.3 录制期间的写操作边界

正式录制采用“业务查询可写审计、管理配置只读”的原则：

- 允许：登录、创建普通对话会话、发送查询、产生 QueryLog/Trace、打开已存在的报告快照、下载已生成制品。
- 不执行：创建或删除知识库、上传或删除文件、启停文件检索、重新处理文件。
- 不执行：创建、编辑、停用用户或重置他人密码。
- 不执行：保存 Bad Case 人工标注、捕获候选、提升或驳回样本。
- 不执行：现场运行模型实验、重新生成检索分析、修改模型或策略配置。
- 不执行：修改个人密码、注销其他会话、修改权限和数据源。
- 报告主片优先读取预先固化的快照并下载已验证的 XLSX；PDF 仅在 Chromium 预检通过时放入附录。

不可执行操作用画面标注解释能力，不点击按钮。需要证明写链路时，使用单独可复位的演示环境和独立补充视频。

## 2. 导航拓扑

```text
登录 /login
├─ 首次登录改密 /change-password
└─ 工作台
   ├─ 首页 /
   ├─ 工作区
   │  ├─ 智能对话 /dialogue
   │  └─ 知识库 /knowledge
   ├─ 管理（admin）
   │  ├─ 运行与质量
   │  │  ├─ 运行总览 /admin/overview
   │  │  ├─ 请求诊断 /admin/traces
   │  │  │  ├─ 请求诊断
   │  │  │  ├─ 执行链路对比
   │  │  │  └─ 答案质量复核
   │  │  ├─ 问题闭环 /admin/bad-cases
   │  │  └─ 评测中心 /admin/evaluations
   │  │     ├─ 检索质量
   │  │     └─ 模型实验
   │  └─ 系统治理
   │     ├─ 数据源 /admin/datasources
   │     ├─ 知识库运行状态 /admin/knowledge-bases
   │     ├─ 数据字典 /admin/dictionaries
   │     ├─ Query Catalog /admin/query-catalog
   │     ├─ 人员管理 /admin/users
   │     ├─ 权限策略 /admin/policies
   │     ├─ 模型配置 /admin/model-config
   │     └─ 报告导出 /admin/exports
   └─ 个人中心 /admin/profile
```

## 3. 登录与一级菜单

| 功能 | 路由与实现 | 主要 API | 权限与数据依赖 | 状态 | 成片位置 |
| --- | --- | --- | --- | --- | --- |
| 登录 | `/login`；`LoginView.vue` | `POST /api/auth/login`、`GET /api/auth/me` | 已创建且未锁定的演示账号；主片使用 `admin` | 真实主链 | 主片开场 |
| 首次改密 | `/change-password`；`ChangePasswordView.vue` | `POST /api/auth/change-password` | `must_change_password=true` | 真实主链 | 文字附录，不现场改密 |
| 首页 | `/`；`HomeView.vue` | `GET /api/admin/overview`；会话列表由 App Shell 装配 | admin 才显示完整运行指标；需要 Overview 真实数据 | 真实主链 | 主片 |
| 智能对话 | `/dialogue`；`DialogueView.vue`、`dialogue.ts` | `/api/workspace/route`、`/api/chat`、`/api/business/analytics`、`/api/business/analytics/capabilities`、`/api/knowledge-bases`、`/api/sessions*` | 任意已登录角色；受 ScopeGrant、Query Catalog、行列策略和资源授权约束 | 真实主链 | 主片核心 |
| 知识库 | `/knowledge`；`KnowledgeView.vue` | `/api/admin/kb*`、`/api/admin/files*`、`/api/knowledge-bases/{kb_id}/documents`、`/api/documents/{job_id}` | 当前 UI 需要 admin；需要真实 KB、文件和活动索引 | 条件可用 | 主片只读浏览；写操作不执行 |
| 个人中心 | `/admin/profile`；`ProfileCenterPage.vue` | `/api/auth/me*`、偏好、活动、登录会话 API | 任意登录角色；默认知识库选项还依赖 KB 列表 | 真实主链 | 附录 |

### 3.1 智能对话可展示能力

| 能力 | 屏幕上如何证明 | 文字说明 |
| --- | --- | --- |
| 查询方式路由 | 左侧选择“自动判断”，提交经营或知识问题 | Router 先决定经营数据、企业知识或澄清，不让用户记忆底层库位置 |
| 授权资源路由 | 展示“自动选择 / 指定业务范围 / 全部授权资源” | 只在当前账号已授权资源内筛选；全部授权仍有检索预算，不做无界扫描 |
| 精确业务查询 | 使用预先验证的演示订单号 | 确定性业务槽位优先于模型输出，查询只允许命中受管 Query Catalog |
| 描述性分析 | 点击后端推荐问题，展示指标、趋势和明细 | 数据来自 `validation_snapshot`，页面同时显示数据截止时间与限制 |
| 知识检索 | 提交与活动 XLSX 索引内容对应的问题 | 只使用 xlsx-only 活动索引；回答引用必须能打开来源与检索过程 |
| 结构化交付 | 展示表格、指标、图表、限制和引用 | Analysis/Delivery 只消费已治理 Evidence，不直接访问数据库或向量库 |
| 多轮记忆 | 在同一会话中追问一个明确维度 | 记忆用于当前会话上下文，不扩大授权数据范围 |
| 报告 | 打开预先固化的报告快照和 HTML 预览 | 预览与导出来自同一 ReportSnapshot，不在前端重新计算 |

关键实现文件：

- `apps/web/src/views/DialogueView.vue`
- `apps/web/src/components/dialogue/DialogueWorkspaceSettings.vue`
- `apps/web/src/stores/dialogue.ts`
- `apps/web/src/api/business.ts`
- `apps/web/src/components/business/AnalysisMessageCard.vue`
- `apps/web/src/components/chat-home/ChatEvidencePanel.vue`

## 4. 运行与质量二级菜单

| 页面 | 路由与实现 | API 与真实依赖 | 状态 | 成片位置 | 不可执行动作/注意事项 |
| --- | --- | --- | --- | --- | --- |
| 运行总览 | `/admin/overview`；`OverviewPage.vue` | `GET /api/admin/overview`；QueryLog、Bad Case、KB Runtime | 真实只读 | 主片短镜头 | 不把空指标讲成已有运营规模 |
| 请求诊断 | `/admin/traces`；`TracesPage.vue` | `GET /api/observability/queries`、`GET /api/observability/queries/{request_id}`、`GET /api/admin/operations/requests/{request_id}` | 真实只读、条件可用 | 主片重点 | 必须选择录制前新生成、五层快照完整的请求；旧请求可能只有 Legacy/部分数据 |
| 执行链路对比 | `TracesPage` 内嵌 `ExecutionEvidenceComparisonPage.vue` | `/api/admin/execution-evidence-comparisons/summary`、`coverage`、列表、详情、DAG、受限回放 | 条件可用 | 主片或附录 | 需要真实比较 Store 和开关；受限回放只说明，不在主片申请读取 |
| 答案质量复核 | `TracesPage` 内嵌 `AnalysisShadowComparisonPage.vue` | `/api/admin/analysis-shadow-comparisons*`、`/api/admin/analysis-shadow-evaluations*` | 条件可用 | 主片或附录 | 只查看已有自动评价；不保存人工复核 |
| 问题闭环 | `/admin/bad-cases`；`BadCasesPage.vue` | `/api/observability/badcases*`、`/api/observability/bad-candidates*` | 真实主链 | 主片 | 展示已有候选/队列，不捕获、不保存、不提升、不驳回 |
| 检索质量 | `/admin/evaluations?view=retrieval`；`RetrievalAnalysisPage.vue` | `GET/POST /api/admin/retrieval-analysis*` | 条件可用 | 主片或附录 | 读取预先生成结果，不点击“生成分析” |
| 模型实验 | `/admin/evaluations?view=model`；`ModelExperimentsPage.vue` | `GET/POST /api/admin/model-experiments*` | 条件可用 | 附录 | 读取既有实验，不点击运行；实验结果不修改线上 Release |

主片中的五层说明固定为：

1. Query Routing：理解问题、读取一次会话上下文、解析槽位和授权范围。
2. Execution：选择并执行已注册能力，控制预算、超时和失败。
3. Evidence：统一证据、去重、保留来源和判断充分性。
4. Analysis：基于证据形成可验证 Claim、计算、解释和限制。
5. Delivery：把已验证结果组织成答案、表格、图表、引用和报告制品。

## 5. 系统治理二级菜单

| 页面 | 路由与实现 | API 与真实依赖 | 状态 | 成片位置 | 演示边界 |
| --- | --- | --- | --- | --- | --- |
| 数据源 | `/admin/datasources`；`DatasourcesPage.vue` | `GET /api/admin/datasources` | 真实只读 | 附录 | 只显示脱敏主机、方言和状态；不展示凭据 |
| 知识库运行状态 | `/admin/knowledge-bases`；`KnowledgeBasesPage.vue` | `GET /api/admin/knowledge-bases/runtime` | 真实只读、条件可用 | 主片短镜头 | 展示真实索引和 Chunk；“检索测试/变更记录”当前为空态，不作为已完成能力 |
| 数据字典 | `/admin/dictionaries`；`DataDictionaryPage.vue` | 无 API；页面只展示接入条件，不提供假数据或写控件 | 规划中 | 文字/附录标注 | 明确“未连接字典 API”，不宣称已有运行数据 |
| Query Catalog | `/admin/query-catalog`；`QueryCatalogPage.vue` | `GET /api/admin/query-catalog` | 真实只读 | 主片或附录 | 说明白名单、必填槽位、允许角色和数据源；无页面写入能力 |
| 人员管理 | `/admin/users`；`UserManagementPage.vue` | `/api/admin/users*` | 真实主链 | 附录 | 只查看列表；不创建、编辑、启停或重置密码 |
| 权限策略 | `/admin/policies`；`PoliciesPage.vue` | `GET /api/admin/policies` | 真实只读 | 主片 | 展示角色、Query、行级过滤、字段限制和脱敏规则 |
| 模型配置 | `/admin/model-config`；`ModelConfigPage.vue` | 无 API；页面只展示接入条件，不显示假模型、假健康度或假密钥 | 规划中 | 文字/附录标注 | 明确“不影响当前模型调用”，不宣称已有配置能力 |
| 报告导出 | `/admin/exports`；`ExportsPage.vue` | `GET /api/reports`、`POST /api/reports/{id}/export`、状态和下载端点 | 真实主链、条件可用 | 主片 | 优先预先验证的 XLSX；PDF 依赖 Chromium，预检失败则只在文字中说明 |

## 6. 旧入口与不进入演示的页面

| 入口 | 当前行为 | 处理 |
| --- | --- | --- |
| `/business` | 旧业务分析页，导航中隐藏；其中导出仍提示“即将支持” | 不展示，统一使用 `/dialogue` |
| `ChatView.vue` | 已无正式路由注册 | 不展示 |
| `/qa` | 重定向 `/dialogue` | 不单独说明 |
| `/console`、`/observability` | 重定向 `/admin/overview` | 不单独说明 |
| 旧 admin 路由 | 重定向问题闭环、评测中心、知识库或总览 | 只保留兼容，不进入镜头 |

## 7. 当前已知静态风险

1. `KnowledgeView.vue` 已移除 `demoSpaces` 回退，加载、真实空数据和 API 失败会显示不同状态；录制仍需确认真实 KB 已加载。
2. `DataDictionaryPage.vue` 和 `ModelConfigPage.vue` 已改成明确的“规划中/尚未接入运行时”边界页；只能用于说明产品路线，不能作为已完成功能。
3. Trace 五层快照依赖当前 Operation Snapshot 实现和真实 Store；不能用 Legacy 推导时长证明五层实际耗时。
4. 执行对比、答案复核和评测中心在没有预生成记录时会进入真实空态；空态不是前端故障，但不能成为主片素材。
5. 知识库运行页的“检索测试”和“变更记录”尚无真实数据；不要点击后继续宣称已完成。
6. PDF 生成依赖独立 Chromium 环境；XLSX 是当前主片的稳定导出格式。

## 8. 主要代码索引

- 路由：`apps/web/src/router/index.ts`
- 一级/二级菜单：`apps/web/src/navigation/registry.ts`
- 应用壳：`apps/web/src/components/AppShell.vue`
- 管理控制台壳：`apps/web/src/modules/console/layout/ConsoleLayout.vue`
- 控制台 API：`apps/web/src/modules/console/api/index.ts`
- 登录与身份：`apps/web/src/stores/auth.ts`、`apps/web/src/api/identity.ts`
- 智能对话：`apps/web/src/views/DialogueView.vue`、`apps/web/src/stores/dialogue.ts`
- 知识库管理：`apps/web/src/views/KnowledgeView.vue`、`apps/web/src/stores/admin.ts`
- Trace：`apps/web/src/modules/console/pages/TracesPage.vue`
- 问题闭环：`apps/web/src/modules/console/pages/BadCasesPage.vue`
- 评测中心：`apps/web/src/modules/console/pages/EvaluationCenterPage.vue`
- 报告导出：`apps/web/src/modules/console/pages/ExportsPage.vue`
