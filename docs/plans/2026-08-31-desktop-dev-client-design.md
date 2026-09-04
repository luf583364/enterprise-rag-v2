# 开发版桌面客户端设计

## 目标与边界

本模块为开发者提供一个没有浏览器地址栏的 Electron 窗口，加载现有 `http://127.0.0.1:5173` Vue 应用。FastAPI 继续通过现有 Python 虚拟环境运行，Vite 继续提供 HMR，浏览器访问方式不变。桌面壳不拥有业务编排、认证、数据访问或五层运行时职责。

## 方案比较

1. **Electron + 现有启动脚本结构化模式（采用）**：保留 `start-dev.ps1` 为环境检查、迁移、端口复用、服务启动与健康检查的单一事实源；Electron 只消费固定前缀 JSON 事件。
2. **Electron 内重写启动逻辑（拒绝）**：可以直接管理子进程，但会复制迁移、端口和健康检查逻辑，长期容易与浏览器开发入口漂移。
3. **浏览器 app-mode（拒绝）**：实现成本低，但不满足 preload 最小接口、导航白名单、窗口状态持久化和结构化故障操作等桌面壳要求。

## 组件与数据流

`apps/desktop/src/main.mjs` 创建启动窗口，调用仓库根目录 `start-dev.ps1 -LauncherMode -StructuredOutput -NoBrowser`。脚本用 `DHE_LAUNCHER_EVENT ` 前缀输出一行一个 JSON 事件；普通调用仍保持原有可读输出。主进程校验事件 schema 后通过只读 IPC 推送给 launcher renderer。状态到达 `READY` 后，窗口加载 `http://127.0.0.1:5173/login`，后续路由、Cookie、API 代理和业务行为完全由现有 Vue/Vite/FastAPI 负责。

启动状态为 `IDLE → CHECKING_ENVIRONMENT → CHECKING_DATABASE → STARTING_API → WAITING_FOR_API → STARTING_WEB → WAITING_FOR_WEB → READY`。失败使用明确错误代码，不解析自然语言日志。重新检查与重新启动都会重新执行安全、幂等的启动流程；已存在服务由脚本复用，不强制终止。

## 进程所有权与退出

Electron 只直接拥有短生命周期的 `start-dev.ps1` 启动协调进程。API 与 Web 由脚本创建为独立开发服务；关闭 Electron 默认不终止任何 API/Web 服务，避免误杀启动前已存在服务，也避免中断其他开发任务。本版本不提供批量结束 Python、Node 或 PowerShell 的能力。

## 安全设计

主窗口固定 `contextIsolation: true`、`nodeIntegration: false`、`sandbox: true`、`webSecurity: true`。preload 只暴露状态订阅、重试、打开日志、打开项目目录四类经过校验的接口。主窗口只允许 `http://127.0.0.1:5173` origin；同源路由保留在窗口内，外部 HTTP(S) 链接交给系统浏览器，其他 scheme 和任意新窗口被拒绝。开发者工具仅在开发模式通过菜单或快捷键开启。

## 启动界面

启动页复用透明 DHE 铜金色图标以及现有米白、浅绿、低饱和视觉语言。信息顺序为品牌、当前阶段、API/Web 双状态、阶段进度、错误摘要与恢复操作。所有状态同时使用文字和图形，不只依赖颜色；按钮具备键盘焦点，动画遵循 `prefers-reduced-motion`。失败时保留窗口并展示重新检查、重新启动、查看详细日志、打开项目目录。

## 窗口行为

使用系统标题栏，默认 1440×900，最小 1100×720。窗口 bounds 写入 Electron userData；恢复时必须与任一显示器工作区相交，否则回到主显示器居中。启动页先显示，避免 Vite 加载白屏；主页面加载失败时返回启动故障页。

## 测试与验收

使用 Node 内置测试覆盖结构化事件校验、状态转换、导航白名单与窗口 bounds 恢复。运行 PowerShell 语法检查、桌面 npm 测试、前端 build/lint/相关测试；真实运行 Electron 验证已存在服务复用、登录页加载、Cookie 会话、外链处理和关闭窗口不终止服务。真实运行截图通过 Electron `capturePage()` 的开发验证开关生成，不能使用设计稿替代。
