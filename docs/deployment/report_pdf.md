# Business Report PDF 部署与健康检查

R4 使用 Playwright Chromium 将冻结的 `ReportRenderModel` HTML/CSS 渲染为正式 PDF。
应用启动过程不会安装 Python 依赖，也不会下载 Chromium；浏览器必须由部署步骤显式准备。

## 安装

在 `apps/api` 下执行：

```powershell
.venv/Scripts/python.exe -m pip install -e .
.venv/Scripts/python.exe -m playwright install chromium
```

离线环境应在制品构建阶段准备与 `playwright` Python 包版本匹配的 Chromium 缓存，并随部署制品分发；不要在生产进程启动钩子中下载浏览器。

## 启用

默认关闭。确认健康检查成功后，在运行环境中设置：

```dotenv
FF_V2_REPORT_PDF=true
REPORT_PDF_TIMEOUT_SECONDS=45
REPORT_PDF_MAX_CONCURRENCY=2
REPORT_PDF_MAX_DETAIL_ROWS=10000
REPORT_PDF_MAX_FILE_SIZE_BYTES=26214400
```

## 健康检查

命令行检查会实际启动并关闭一次 Chromium，但不会下载任何内容：

```powershell
.venv/Scripts/python.exe scripts/check_report_pdf.py
```

成功输出 `{"code":"ready", ...}` 并返回 0。依赖缺失或浏览器缺失分别返回 `playwright_missing`、`chromium_missing` 和非零退出码。

登录后也可请求 `GET /api/reports/pdf/health`。只有功能开关已启用且 Chromium 可启动时，`ready` 才为 `true`。

## 安全与故障边界

- 渲染上下文阻断全部网络请求，禁止脚本、外部资源、事件处理器和本地文件 URL。
- 每次任务使用独立临时目录；验证 PDF 结构、页数、关键文本与文件大小后才原子移动到导出目录。
- 任务状态持久化为 `queued/running/ready/failed`，服务重启后仍可查询已经完成的 Artifact。
- PDF 失败只更新该 Artifact，不影响 HTML 预览、CSV 或 XLSX 导出。
- 前端只获得 Artifact ID、状态和受控错误信息，不暴露服务器文件路径或浏览器异常堆栈。
