# FDE 面试作品最终验收

日期：2026-08-11

## 结论

**面试展示：通过。正式 Release 发布：未通过。**

旗舰主片和全功能附录均由真实 Chrome 自动化从登录开始录制，账号显示名为 `admin`。旗舰链路完成经营分析、正式报告、精确合同证据、Citation 与五层 Trace；浏览器运行审计未发现 console、pageerror 或 requestfailed 问题。

正式发布仍被 `RELEASE_PROVENANCE_MISMATCH` 阻止：实现与验收资产已在提交 `025bdec` 中整理，
但活动 Release 尚未绑定本轮最终 HEAD。完成知识沉淀提交、Release 激活和 final preflight 前，
不得把本次视频标记为正式发布制品。

## 交付物

| 交付物 | 时长 | 规格 | SHA256 |
|---|---:|---|---|
| `artifacts/showcase/fde-showcase-main.zh-CN.mp4` | 271.47 秒 | H.264 High@4.1，1920×1080，30fps，yuv420p | `15798AC54D2346A265EF026EFDD367B118F22D5250256A56B9705B4A90FA55A8` |
| `artifacts/showcase/fde-showcase-full-tour.zh-CN.mp4` | 101.60 秒 | H.264 High@4.1，1920×1080，30fps，yuv420p | `F4EB0F66052882BD6160F608E19896949FB93D98ED8B85AF317BBC1D4F50673E` |
| `docs/showcase/fde-demo-narration.md` | — | 逐镜讲解稿 | 生成资产 |
| `docs/showcase/fde-interview-one-pager.md` | — | 面试一页说明与追问 | 生成资产 |
| `docs/showcase/fde-demo-feature-map.md` | — | 功能地图与真实边界 | 人工维护 |

视频内使用页面说明卡解释不直观能力；没有旁白音轨，也没有烧录与实际镜头时间不一致的外部 SRT。配套 SRT 仍保留在 `artifacts/showcase/fde-demo.zh-CN.srt`，仅作为讲解参考。

## 真实链路验收

- 登录与身份：临时 `showcase_*` 管理员按次创建，显示名 `admin`；结束后注销会话并停用账号。
- 经营分析：`2019年每月销售额趋势` 返回冻结口径结果并生成正式报告预览。
- 企业知识：指定“采购款”，精确查询合同 `HT0862603030006`；最终答案和引用包含 `T03`、`129500`、`7.22采购款.xlsx` 与 `Sheet1:r1`。
- 质量闭环：使用真实 request_id 进入请求诊断、执行链路对比和答案质量复核；历史缺字段保持“部分数据”边界。
- 全功能附录：逐路由展示知识库、运行质量、Bad Case、评测、用户权限、数据源、报告导出等页面；未接入的数据字典和模型配置明确显示规划状态。

## 本轮修复

- 授权资源合并保持精确标识符优先级，避免 reranker 分数把目标合同挤出 Top 20。
- 合同字段清单不再被误判为全表牌号枚举；含标识符问题禁止被 LLM 分解丢失锚点。
- 精确标识符命中不再依赖外部 semantic embedding；外部服务不可用时仍可走受控本地证据。
- 会话远端 ID 改为用户唯一值；读取和写入等待同一个持久化请求，不再主动制造 404/409。
- 报告预览移除 meta 中无效的 `frame-ancestors`，保留 HTTP 响应头的 CSP 控制。
- Playwright 项目级 viewport 固定为原生 1920×1080；FFmpeg 9 能力检测、原生命令捕获和 ffprobe 参数拼接已修复。
- 知识库、数据字典和模型配置页面移除误导性演示数据，改为真实加载/空态/失败态或规划边界。

## 验证证据

- 后端全量：`apps/api/app/tests` 通过。
- 前端全量：69 个测试文件、253 个用例通过。
- Showcase 契约：13/13 通过。
- 浏览器旗舰：1 passed，运行审计 0 issues。
- 浏览器全功能附录：1 passed。
- 静态检查：`vue-tsc`、Ruff、生成资产一致性、PowerShell AST、`git diff --check` 通过。
- 视频门禁：ffprobe、fast-start、完整解码、10%/50%/90% 抽帧与人工视觉复核通过。

## 正式发布前最后一步

1. 已完成：目标实现与验收资产通过审查并提交为 `025bdec`，本机连接配置和临时产物未纳入。
2. 已完成：后端 `1542 passed, 7 skipped`，前端 `69 files / 253 tests`，Evaluation
   `51 passed, 31 skipped`，其余静态与构建门禁通过。
3. 待完成：每日沉淀提交后，重建或激活绑定最终 HEAD 的 Release provenance。
4. 待完成：使用临时展示账号重新运行 `python -m scripts.showcase.preflight_showcase --stage final`；
   只有全绿后才能标记为正式发布制品。
