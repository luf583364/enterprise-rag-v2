# FDE Interview Showcase Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task.

**Goal:** 把当前 enterprise-rag-v2 收敛为可重复运行的 FDE 面试作品，并交付真实浏览器主片、全功能附录、字幕/讲解稿、功能说明和可审计验收结果。

**Architecture:** 使用现有五层主链和真实 5100/5173 服务。TypeScript Playwright 负责预检、真实登录、逐场景断言与分章节录制；类型化场景清单同时生成字幕和文字说明；后期脚本只处理录屏产物，不进入业务运行时。

**Tech Stack:** Vue 3、TypeScript、Vite、Vitest、Playwright、FastAPI、SQLite、PowerShell、FFmpeg。

---

### Task 1: 发布功能地图与镜头合同

**Files:**
- Create: `docs/showcase/fde-demo-feature-map.md`
- Create: `docs/showcase/fde-demo-storyboard.md`
- Create: `docs/showcase/fde-demo-acceptance.md`
- Reference: `apps/web/src/navigation/registry.ts`
- Reference: `apps/web/src/router/index.ts`

**Step 1: 写功能地图**

逐项列出登录、首页、智能对话、知识库、运行与质量、系统治理和个人中心；每项记录真实 API、角色、数据前置、主片/附录归属、当前状态和禁止夸大的边界。

**Step 2: 写主片镜头表**

将主片固定为：登录 → 客户问题 → 自动路由 → 经营结果 → Evidence/Citation → 报告 → 五层 Trace → Bad Case/评测 → 权限/交付。每一镜填写页面动作、讲解、幕后能力、预期画面、备用路径和预计秒数。

**Step 3: 写完整验收矩阵**

所有路由必须得到 `pass`、`pass_after_fix`、`planned` 或 `blocked_external` 之一；禁止使用含糊的“基本可用”。

**Step 4: 校验文档**

Run:
```powershell
Get-Content -Raw -Encoding utf8 docs/showcase/fde-demo-feature-map.md
Get-Content -Raw -Encoding utf8 docs/showcase/fde-demo-storyboard.md
Get-Content -Raw -Encoding utf8 docs/showcase/fde-demo-acceptance.md
git diff --check
```

Expected: 三个文件可按 UTF-8 读取，功能数与真实导航一致，diff 无尾随空白。

### Task 2: 修正欺骗性空态与静态原型标识

**Files:**
- Modify: `apps/web/src/views/KnowledgeView.vue`
- Test: `apps/web/src/views/KnowledgeView.test.ts`
- Modify: `apps/web/src/modules/console/pages/DataDictionaryPage.vue`
- Create: `apps/web/src/modules/console/pages/DataDictionaryPage.test.ts`
- Modify: `apps/web/src/modules/console/pages/ModelConfigPage.vue`
- Create: `apps/web/src/modules/console/pages/ModelConfigPage.test.ts`

**Step 1: 写失败测试**

- 知识库 API 空列表/失败时不得注入两个貌似真实的硬编码知识空间。
- 数据字典和模型配置必须显示明确“规划中/尚未接入运行时”标记。
- 无后端行为的保存、检测、筛选按钮必须禁用或移除，不能制造成功反馈。

**Step 2: 运行 RED**

Run:
```powershell
Set-Location apps/web
npx vitest run src/views/KnowledgeView.test.ts src/modules/console/pages/DataDictionaryPage.test.ts src/modules/console/pages/ModelConfigPage.test.ts
```

Expected: 新断言因现有硬编码空态和缺少原型标识而失败。

**Step 3: 最小实现**

只改变展示诚实性和无行为控件，不新增后端 API、不更改导航、不伪造数据。

**Step 4: 运行 GREEN 与类型检查**

Run:
```powershell
npx vitest run src/views/KnowledgeView.test.ts src/modules/console/pages/DataDictionaryPage.test.ts src/modules/console/pages/ModelConfigPage.test.ts
npx vue-tsc -b
```

Expected: 全部通过。

### Task 3: 建立演示预检与安全凭据边界

**Files:**
- Create: `scripts/showcase/__init__.py`
- Create: `scripts/showcase/shared.py`
- Create: `scripts/showcase/preflight_showcase.py`
- Create: `scripts/showcase/prepare_showcase_account.py`
- Create: `scripts/showcase/showcase.env.local.example`
- Create: `scripts/showcase/README.md`
- Test: `apps/api/app/tests/test_showcase_preflight.py`
- Modify: `.gitignore`

**Step 1: 写失败测试**

覆盖：缺少凭据时 fail closed、密码不进入输出、API/Web 不健康、非管理员账号、无活动索引、关键开关关闭、旗舰数据不足，以及通过时输出安全 JSON 清单。

**Step 2: 运行 RED**

Run:
```powershell
pytest apps/api/app/tests/test_showcase_preflight.py -q -p no:cacheprovider
```

Expected: 因脚本/模块尚不存在而失败。

**Step 3: 实现账号准备**

用户名/密码只从 `SHOWCASE_USERNAME`、`SHOWCASE_PASSWORD` 读取；默认不覆盖已有账号，不打印密码，不改真实 `admin`。若账号已存在但凭据不可验证，返回明确失败并要求显式处理。

**Step 4: 实现预检**

只读检查健康、登录、角色、导航关键 API、活动索引、旗舰数据、Feature Flag、磁盘空间和录制工具；不调用外部 Embedding，不重建索引。

**Step 5: 运行 GREEN**

Run:
```powershell
pytest apps/api/app/tests/test_showcase_preflight.py -q -p no:cacheprovider
apps/api/.venv/Scripts/python.exe scripts/showcase/preflight_showcase.py
```

Expected: 测试通过；真实预检只输出脱敏结果。

### Task 4: 发布 TypeScript 场景单一事实源

**Files:**
- Modify: `apps/web/package.json`
- Modify: `apps/web/package-lock.json`
- Create: `apps/web/playwright.showcase.config.ts`
- Create: `apps/web/e2e/showcase/scenes.ts`
- Create: `apps/web/e2e/showcase/scenes.test.ts`
- Create: `apps/web/e2e/showcase/support.ts`

**Step 1: 正式声明 Playwright 依赖与 scripts**

加入固定版本 `@playwright/test`，提供 `showcase:preflight`、`showcase:record` 和 `showcase:tour`。不得依赖 `node_modules` 中的 extraneous 安装。

**Step 2: 写场景合同测试**

验证 order 唯一递增、标题/讲解/旁白非空、route 属于真实路由、主片时长预算、敏感词/绝对路径/凭据字段禁入，以及所有导航页都被主片或附录覆盖。

**Step 3: 运行 RED**

Run:
```powershell
Set-Location apps/web
npx vitest run e2e/showcase/scenes.test.ts
```

Expected: 场景清单不存在而失败。

**Step 4: 实现场景与支持函数**

场景字段至少包括 `order`、`track`、`title`、`explanation`、`narration`、`route`、`expectedText`、`minDwellMs`；支持函数负责讲解卡片、点击强调、诊断采集和安全截图名。

**Step 5: 运行 GREEN**

Run:
```powershell
npx vitest run e2e/showcase/scenes.test.ts
npx vue-tsc -b
```

Expected: 合同和类型检查通过。

### Task 5: 真实浏览器逐页走查与分章录制

**Files:**
- Create: `apps/web/e2e/showcase/auth.setup.ts`
- Create: `apps/web/e2e/showcase/flagship.spec.ts`
- Create: `apps/web/e2e/showcase/full-tour.spec.ts`
- Create: `apps/web/e2e/showcase/runtime-audit.ts`
- Runtime output: `artifacts/showcase/raw/`

**Step 1: 写真实登录 setup**

从环境读取凭据，真实填写 `/login` 表单，断言 HttpOnly session 对应管理员，并保存本地 `storageState`；失败截图必须遮蔽密码框。

**Step 2: 写主片路径**

执行固定旗舰问题，等待明确 SSE/DOM 完成状态，断言非空答案、结构化结果、Evidence/Citation、报告和新生成 request_id，再跳转到 Trace/质量闭环。

**Step 3: 写全功能附录路径**

遍历所有真实路由，断言页面标题、核心 API 状态和已规划标识。只读页面只查看；人员启停、密码重置、Bad Case 提升等写操作不在默认录制中执行。

**Step 4: 增加硬失败采集**

捕获 `pageerror`、Console Error、HTTP 5xx、失败请求、空答案和超时；发现阻断后停止当前成片，输出 trace/screenshot/diagnostics JSON。

**Step 5: 首次运行并建立 Bug 清单**

Run:
```powershell
Set-Location apps/web
npx playwright test -c playwright.showcase.config.ts --project=preflight
npx playwright test -c playwright.showcase.config.ts --project=flagship
npx playwright test -c playwright.showcase.config.ts --project=full-tour
```

Expected: 所有场景通过；若失败，进入 Task 6，禁止直接剪片。

### Task 6: 修复真实走查发现的阻断缺陷

**Files:**
- Modify/Test: 只限 Task 5 诊断明确指向的页面、API 或测试文件
- Update: `docs/showcase/fde-demo-acceptance.md`

**Step 1: 每个故障建立最小复现**

记录路由、输入、request_id、预期、实际和安全错误码；先写失败测试，不写 query 特例。

**Step 2: 做边界内最小修复**

不得扩大数据范围、绕过 RBAC/Evidence/Citation、修改客户数据或引入第二主链。涉及新运行能力时必须遵守完整 `FF_V2_*` 配置镜像标准；普通 Bug 修复不得滥加空开关。

**Step 3: 逐项回归**

先跑聚焦测试，再重跑失败的 Playwright 章节；相同失败不得原样重试三次。

**Step 4: 完成页面矩阵**

每页标记通过、修复后通过、规划中或外部依赖阻断，并附证据文件。

### Task 7: 生成字幕、讲解稿和面试说明

**Files:**
- Create: `scripts/showcase/generate_showcase_assets.ts`
- Create: `docs/showcase/fde-demo-narration.md`
- Create: `docs/showcase/fde-interview-one-pager.md`
- Runtime output: `artifacts/showcase/fde-demo.zh-CN.srt`
- Runtime output: `artifacts/showcase/scene-manifest.json`

**Step 1: 从 `scenes.ts` 生成资产**

禁止复制第二份镜头顺序；字幕、旁白 Markdown、JSON manifest 都从同一清单与实际录制时间轴生成。

**Step 2: 校验字幕**

断言时间码递增、无重叠、单屏长度可读、无敏感字段、每个主片场景均有说明。

**Step 3: 生成人页说明**

包含客户问题、五层架构、权限/证据/评测、业务价值、真实限制和 5 个高概率面试追问。

### Task 8: 合成视频与视觉复核

**Files:**
- Create: `scripts/showcase/build-showcase.ps1`
- Runtime output: `artifacts/showcase/fde-flagship-demo.mp4`
- Runtime output: `artifacts/showcase/fde-full-product-tour.mp4`
- Runtime output: `artifacts/showcase/review-frames/`

**Step 1: 检查完整 FFmpeg**

脚本必须先检查 `ffmpeg`、`ffprobe` 与 H.264/AAC 能力；缺失时明确失败，不把 Playwright 内部 recorder 冒充完整后期工具。

**Step 2: 合并与编码**

输出 1920×1080、30fps、H.264、yuv420p、AAC（有旁白时）、faststart MP4；同时嵌入可开关中文字幕，关键讲解卡片已烧录在画面中。

**Step 3: 抽帧复核**

每个场景至少抽取一帧；检查加载完成、标题正确、无错误弹窗、无密码/API Key/内部路径、无遮挡与截断。

**Step 4: 记录媒体元数据**

用 `ffprobe` 输出时长、分辨率、帧率、编码、音轨和字幕轨到验收文档。

### Task 9: 回归与最终验收

**Files:**
- Create: `docs/showcase/fde-demo-acceptance-report.md`
- Update: `docs/showcase/fde-demo-runbook.md`

**Step 1: 后端回归**

Run:
```powershell
pytest apps/api/app/tests -q -p no:cacheprovider
pytest tests/evaluation -q -p no:cacheprovider
```

Expected: 全部非显式跳过测试通过。

**Step 2: 前端回归**

Run:
```powershell
Set-Location apps/web
npm test
npm run lint
npm run build
```

Expected: Vitest、ESLint、Vue TypeScript 和 Vite production build 全部通过。

**Step 3: 端到端回归**

重新运行 preflight、flagship 与 full-tour；确认生成相同场景集合和有效 MP4。

**Step 4: 最终报告**

报告必须列出：通过项、修复项、规划中页面、外部依赖限制、未宣称能力、测试数字、媒体元数据、演示命令、重录步骤和现场备用路径。

## Execution Note

本计划位于现有短期分支 `codex/operational-control-plane-v1`，因为 Operation Snapshot、BadCase Review Link 和检索恢复改动仍在同一未提交工作树中，不能安全地把它们丢弃后另建干净 worktree。实施时只修改计划声明的演示文件或由真实 E2E 证据直接指向的最小故障文件；在现有改动归属完成审查前不做批量提交、reset 或跨分支搬运。
