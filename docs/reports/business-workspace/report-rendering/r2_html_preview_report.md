# Business Report Rendering R2 阶段报告

日期：2026-07-16
Batch：R2 — HTML/CSS + 静态图表 + 前端预览
状态：实现完成，等待 Claude 独立复核

## 1. 开始状态

- HEAD：`375206b4eae90ee4974c04f2b104ebb032638264`
- Branch：`main`
- 工作区：进入 R2 前已有大量未提交修改与未跟踪文件，归属此前 Batch、登录/路由/前端治理等工作。
- R2 只对下列文件做增量修改；未执行 `git add`、`git commit`、`git push`，未回退或格式化无关修改。
- R1 全仓 Ruff format 基线已有 29 个文件不符合当前 formatter；业主已确认在该基线上继续 R2，本批没有批量格式化这些文件。

## 2. 实际修改文件

后端：

- `apps/api/pyproject.toml`
- `apps/api/app/api/reports.py`
- `apps/api/app/application/container.py`
- `apps/api/app/application/report_render_model_builder.py`
- `apps/api/app/domain/reporting/export_renderer.py`
- `apps/api/app/infrastructure/reporting/template_loader.py`
- `apps/api/app/infrastructure/reporting/chart_renderer.py`
- `apps/api/app/infrastructure/reporting/html_renderer.py`
- `apps/api/app/infrastructure/reporting/templates/sales_analysis_v1/report.html.j2`
- `apps/api/app/infrastructure/reporting/templates/sales_analysis_v1/report.css`
- `apps/api/app/infrastructure/reporting/templates/sales_analysis_v1/report_print.css`
- `apps/api/app/tests/test_report_html_preview.py`

前端：

- `apps/web/src/api/reportExport.ts`
- `apps/web/src/api/reportExport.test.ts`
- `apps/web/src/components/business/AnalysisMessageCard.vue`
- `apps/web/src/components/business/ReportPreviewDrawer.vue`
- `apps/web/src/components/business/ReportPreviewDrawer.test.ts`

报告：

- `docs/reports/business-workspace/report-rendering/r2_html_preview_report.md`

## 3. 实现摘要

### 3.1 受控模板与正式 HTML

- 显式声明 `Jinja2>=3.1` 与 `matplotlib>=3.8`，没有新增 Playwright、Chromium 或 PDF 依赖。
- 第一版模板固定为 `sales_analysis_v1 / 1.0.0`，模板 ID 与文件名均为服务端白名单，不接受用户路径。
- 使用 `importlib.resources` 加载 package data；Jinja 开启 `autoescape=True`、`StrictUndefined`，关闭自动重载。
- 没有使用 Jinja `|safe` 插入用户内容。唯一 Markup 对象是服务端随包发布的固定 CSS，不包含快照或请求数据。
- HTML 已由 JSON `<pre>` 调试结构改为正式报告结构：报告头、核心指标、静态图表、分析摘要、业务表、冻结明细预览、限制说明与 Hash 追溯。
- 模板不包含公网字体、图片、脚本或 CDN；响应和文档均配置阻断外部资源的 CSP。

### 3.2 静态图表

- 图表只读取 `NormalizedChartSpec`，不读取数据库，不调用 SQL Executor、Analytics Executor、LLM 或 RAG。
- 支持离线 SVG 与 PNG；HTML 使用经过校验、Base64 内嵌的 SVG data URI。
- Decimal 只在 Matplotlib 显示副本中转为 float，不写回 Snapshot 或 RenderModel。
- 时间趋势使用 line，排名/对比使用 bar，分布使用 pie；pie 分类超过 8 类确定性降级为 bar。
- 无法绘制时降级为冻结数据表，并显示固定提示；不会把异常堆栈或底层错误暴露给用户。
- Matplotlib 固定 Agg 后端、固定 SVG hash salt，并选择当前系统实际存在的中文字体。
- 移除 Matplotlib 生成的外部 DTD；解析并校验 SVG，拒绝脚本、事件属性、外部 href/src/url 等资源。重新序列化时清除包含原始标签的 SVG 注释。

### 3.3 Preview 与 HTML Export

- 新增 `GET /api/reports/{report_id}/preview.html`。
- Preview HTML 必须认证并经过既有 `ReportAccessPolicy`，访问成功与拒绝均进入 Audit/Outbox。
- Preview 只从 `ReportSnapshot -> ReportRenderModel` 渲染，冻结明细硬限制为 20 行。
- 响应包含 `Content-Security-Policy`、`Cache-Control: no-store`、`X-Content-Type-Options: nosniff` 与 `Referrer-Policy: no-referrer`。
- 现有 HTML export API 复用同一正式 HtmlReportRenderer；Artifact 继续持久化，并保留 R1 provenance 与文件完整性校验。
- API 响应不返回服务端 `file_path`；请求体伪造的 `created_by` 不影响真实 `artifact_requested_by`。
- Markdown、CSV、XLSX、PDF 行为未在 R2 重写；PDF 仍按原契约明确不支持。

### 3.4 前端预览闭环

- `AnalysisMessageCard` 新增“预览正式报告”，与 XLSX 导出共用同一冻结报告，避免重复固化。
- 同时读取安全 Preview JSON（只用于标题、周期、data_as_of 等元信息）和正式 HTML；不从 HTML 解析或重新计算业务数字。
- `ReportPreviewDrawer` 提供 loading / ready / failed / retry 状态。
- HTML 置于无任何能力白名单的 `sandbox=""` iframe，使用 `srcdoc`，并设置 `referrerpolicy="no-referrer"`。
- 明确提示“冻结快照生成、预览明细最多 20 行”；没有增加 PDF 下载按钮。
- 前端组件沿用现有品牌色、边框、圆角和按钮语义，布局保持克制，不另造业务图表计算逻辑。

## 4. 安全边界核对

- [x] Snapshot 是唯一事实来源。
- [x] Preview/Export 不重新查询数据库。
- [x] 不调用 SQL Executor / AnalyticsPlanExecutor / LLM / RAG。
- [x] 不修改 Snapshot 与 `snapshot_content_hash` 语义。
- [x] Jinja 自动转义与 StrictUndefined。
- [x] 无用户模板路径、无网络模板、无 `|safe` 用户内容。
- [x] SVG 注入与外链资源校验。
- [x] CSP 阻断脚本、连接、表单、字体与外部图片。
- [x] Preview HTML 明细最多 20 行。
- [x] iframe sandbox，不授予脚本、同源、弹窗或下载权限。
- [x] 未实现 PDF、Playwright 或正式 XLSX。

## 5. 专项测试

后端：

```text
.venv/Scripts/python.exe -m pytest -q app/tests/test_report_html_preview.py
8 passed
```

覆盖：

1. 正式 HTML 不含 JSON path 和 `<pre>`；
2. Snapshot 文本 HTML escaping；
3. SVG data URI 与离线资源；
4. SVG 标签注入、外链和 DTD 清理；
5. PNG 离线渲染；
6. 图表失败降级冻结表；
7. pie > 8 降级 bar；
8. Preview 权限、Audit、CSP、20 行上限；
9. HTML Artifact 创建、持久化与下载字节一致；
10. 服务端身份覆盖客户端伪造身份。

报告域回归：

```text
31 passed
```

前端专项：

```text
3 test files passed
8 tests passed
npx vue-tsc --noEmit: passed
R2 files eslint: 0 errors, 0 warnings
```

## 6. 打包验证

执行：

```text
.venv/Scripts/python.exe -m pip wheel . --no-deps --no-build-isolation
```

Wheel 中确认存在：

```text
app/infrastructure/reporting/templates/sales_analysis_v1/report.css
app/infrastructure/reporting/templates/sales_analysis_v1/report.html.j2
app/infrastructure/reporting/templates/sales_analysis_v1/report_print.css
```

构建产生的本地 `build/` 与 `*.egg-info` 临时目录已在确认绝对路径位于 `apps/api` 后清理，没有作为交付物保留。

## 7. 全量 Gate

### 后端

- `pytest --collect-only`：729 tests collected。
- `.venv/Scripts/python.exe -m pytest -q`：0 failed / 0 error，721 passed / 8 skipped。
- `.venv/Scripts/python.exe -m ruff check .`：PASS，0 告警。
- R2 修改文件 `ruff format --check`：PASS，8 files already formatted。
- 全仓 `ruff format --check .`：未全绿；仍为进入 R2 前已经记录并由业主接受的 29 个非 R2 文件 formatter 基线。本批未擅自格式化这些文件。

### 前端

- `npx vue-tsc --noEmit`：PASS。
- `npx vitest run`：36 files / 118 tests passed。
- `npm run build`：PASS。
- `npx eslint . --ext .ts,.vue`：exit 0、0 errors；存在 195 条既有 warning，全部集中在非 R2 文件 `ProfileCenterPage.vue` 的模板缩进。本批文件为 0 errors / 0 warnings，未覆盖该无关修改。
- Vite 报告既有主 chunk 超过 500 kB 的性能提示，不影响构建成功，R2 未做计划外拆包。

### 仓库

- `git diff --check`：PASS；仅输出既有 CRLF/LF 提示，无 whitespace error。
- 未执行 git add / commit / push。

## 8. 手工/契约验证证据

1. Owner 获取 Preview HTML：HTTP 200、`text/html`、CSP 与 no-store 正确。
2. 同角色其他用户获取同一 Preview：HTTP 403；Outbox 顺序包含 `report.preview`、`report.access_denied`。
3. 25 条冻结明细样本：页面包含 `order-019`，不包含 `order-020`，证明上限为 20。
4. HTML export 后下载：下载字节与落盘 Artifact 逐字节一致，包含冻结 KPI `33775.89`，不含 `<pre>`。
5. 恶意 Narrative：`script`/`img onerror` 只作为转义文本出现，不形成可执行节点。
6. 恶意图表标签：不形成 script/image 节点，不保留攻击者 URL，PNG 文件头有效。
7. 前端 SSR 验证 loading/ready/failed，ready iframe 为 `sandbox=""`。
8. 本轮没有浏览器人工截图；视觉状态通过组件结构、SSR 和生产构建验证，建议 Claude 复核时在真实登录会话中补一次桌面/窄屏人工浏览。

## 9. 已知基线与未决问题

1. 全仓 Ruff format 的 29 文件基线未清理；它们不属于 R2。
2. 全仓 ESLint 的 195 条 warning 位于未纳入 R2 的 `ProfileCenterPage.vue`。
3. 主前端 bundle 仍有 Vite 体积提示；不是 R2 的报告渲染功能缺陷。
4. Matplotlib 中文字体依赖运行环境实际字体。本机选择 `Microsoft YaHei` 正常；Linux 私有化部署需在交付镜像中显式提供批准的中文字体，这应在进入 PDF/R4 前形成部署 Gate。
5. HTML 预览和 HTML Artifact 当前都限制冻结明细为 20 行；完整明细继续走既有权限分页 API，正式完整业务明细导出等待 R3 XLSX。

## 10. 结论

R2 计划内能力已实现：受控模板、正式 HTML/CSS、离线 SVG/PNG、图表降级、安全 Preview HTML、前端预览抽屉与冻结报告复用均具备专项和全量回归证据。

代码层面具备提交给 Claude 独立复核的条件。由于全仓存在业主已接受的 formatter/ESLint 脏基线，本报告不把它伪装为“全仓零告警”；复核时应精确 stage R2 文件，并继续保持无关工作区不变。

本批到此停止，不进入 R3。
