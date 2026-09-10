# 复用边界与运行方式

## 两种输入

1. **真实业务**：现有受控报告服务校验身份、权限、版本和 Analysis/Evidence 后生成支持的快照与渲染模型。客户端 JSON、自算哈希都不是授权证明。报告指标/范围必须符合对应版本契约。
2. **本地视觉示例**：读取或生成标记 `synthetic_report_demo` 的旧版 `ReportSnapshot`，调用正式渲染组件。无真实 Analysis 校验、不生成生产 Artifact，每页带演示标记。标记仅防误用，不是授权机制。

正式 `ReportSnapshotV3` 有固定种类和指标集，不能为展示新的维度伪造 V3 快照。本包使用既有离线审计样例作种子，不改变 V3 业务链。

## 单一来源

| 责任 | 既有实现 |
| --- | --- |
| 演示种子 | `apps/api/scripts/report_skill_visual_audit.py` |
| 快照投影 | `apps/api/app/application/report_render_service.py` |
| 页组和图表 | `apps/api/app/infrastructure/reporting/html_renderer.py` |
| HTML/CSS/品牌 | `apps/api/app/infrastructure/reporting/templates/sales_analysis_v1/` |
| PDF 和外部资源拦截 | `apps/api/app/infrastructure/reporting/pdf_renderer.py` |
| 数据附件 | `apps/api/app/infrastructure/reporting/xlsx_renderer.py` |

本包只准备演示输入、调用组件、检查和写出文件。视觉调整应修改共享模板并升级模板版本，不复制模板；真实业务口径由上游负责。

## 环境与复现

使用 `apps/api/pyproject.toml` 的后端环境：Pydantic、Jinja2、图表依赖、Playwright/Chromium、PyMuPDF、openpyxl。无需模型或 API 密钥。`--html-only` 不需要启动浏览器，但不能替代 PDF 验收。

脚本根据自身位置定位仓库；只创建新输出目录。异常退出非零码，已创建目录中保留失败清单；失败文件不得宣称验收通过。输出含实际页数、模板版本、哈希及演示状态。PDF/XLSX 可能含生成元信息，不承诺字节一致。

## 注册与回退

当前 `SkillManifestV1` 限定 Execution/E0，添加此文件不能将 Delivery 渲染自动注册成在线工具。本包没有新增在线开关、权限或注册项，停止调用离线包不影响在线注册。当前内页已调整共享模板至 2.6.0；若要服务使用新模板版本，须按既有发布流程部署/重启，本次未执行。既有生成文件不覆盖。

将来在线自动调用需单独批准 Delivery 扩展点、版本化契约、受控工具绑定、超时/失败/隔离/回退测试，以及默认关闭的开关和四份配置；此前不宣称此 Skill 已在线自动调用。
