# 桌面启动误判 API 端口占用修复

2026-10-25。已修复桌面启动协调流程；没有重启 API/Web、修改数据库或重新加载业务代码。

## 18:07 启动失败的补充修复

此前只验证维护后端重启与健康，没有覆盖换目录后的桌面连接，导致用户再次遇到启动错误。`logs/desktop-runtime/20261025T100349Z-23308/launcher.log` 的 18:07:42 记录 `Port 5100 is occupied by an unidentified process; refusing to reuse it.`；实际后端为已启动并就绪的 PID35952。

根因是 `Get-ReusableReleaseApiRoots` 将缓存目录前缀限定为 `maintenance-`，而本次受控加载使用 `attachment-reload-20261025-02/empty-pycache`。运行时路径、启动参数、文件摘要和监听归属都仍正确，却因维护目录的名字被排除。

最小修复：缓存路径允许使用同一运行时父目录下的单层字母/数字/下划线/连字符运行目录，末尾仍必须为 `empty-pycache`。不限定具体任务名，不接受路径穿越或多层目录；运行时清单、可执行文件摘要、正式模块参数、监听进程树及“仅复用、不停止”的边界均保留。修改仅涉及 `start-dev.ps1` 的匹配规则及对应脚本测试。

验证：

- 先新增不同维护目录名称的回归，原代码稳定失败于 `attachment-reload-20261025-01`；修复后完整 PowerShell 帮助函数回归通过，包含两个真实 reload 目录、另一任意有效名称、路径穿越/多层目录拒绝以及已有来源和清理守卫。
- 桌面协议与状态展示测试 10 项通过。
- 18:10:28 实际调用桌面相同的 `startLauncherProcess({restartApi:true})`，经过数据库只读版本检查、API/Web 复用和健康检查，到达 `READY success`，协调进程退出码 0。记录：`logs/startup-repair-20261025-cache-label/desktop-launch-events.json`。
- 前后 API PID35952、Web PID10820 及各自创建时间相同：`before.json`、`after.json`。没有再次重启服务、执行迁移或调用外部模型。

用户当前错误窗口可点击“重新检查”，该操作会读取修改后的 PowerShell 文件。未自动操作当前 Electron 窗口，因此不将函数级完整启动验证称为已经点击用户窗口并目视确认主界面。原附件分析结果仍需独立重试；启动器就绪不能替代文件分析验收。

本次返工教训：后端就绪和桌面可连接必须分别核对，变更启动命令或运行目录后，需要通过实际桌面协调入口验证，不能只用 `/readyz` 代替。负责人理解未独立核验，不作为技术交付门槛。

## 根因

`logs/desktop-runtime/20261025T050332Z-35480/launcher.log` 记录两次 `API_START_ERROR`：5100 被判断为 unidentified process。
实际 API `/readyz` 和 Web `/login` 均 200；监听 API 为 PID18740，父进程为 PID4688。
当天已批准的维护使用 `artifacts/r2-release/runtime-v1/venv/Scripts/python.exe -B -X pycache_prefix=... -m app.main --no-reload` 启动，见既有 `skills-v1-synthetic/r3-20261025/release/maintenance-20261025T044236Z/README.md`。
旧启动器只识别 `apps/api/.venv/Scripts/python.exe -m app.main`，因此拒绝了正常运行的维护实例。

## 修改与边界

- `start-dev.ps1`：复用既有运行时清单核对固定运行环境的启动器文件摘要、实际路径、受限命令与监听进程树。维护进程单独识别、只连接，不进入强停或开发重启分支。
- 维护服务在运行且数据库落后时明确失败，不执行迁移；就绪失败保留服务。未知路径、参数、无清单、摘要不符或不相关监听仍拒绝复用。
- 调用方为桌面 `startLauncherProcess` 和直接 PowerShell 启动；无新字段、配置、依赖或业务合同。桌面传入的 `restartApi:true` 对维护运行时只复用，开发虚拟环境仍走既有逻辑。
- 只校验连接身份所需的启动器摘要，不将本次连接核对宣称为全包完整性或业务执行验收。

## 验证

- `scripts/maintenance/test_dev_startup.ps1` 通过：既有归属/清理/健康重试，加固定运行时识别、带空格路径/缓存参数、错误模块/额外参数/外部路径/摘要拒绝、清单必需、监听归属及维护进程不进入开发清理。
- 桌面 Node 测试 26 项通过，`npm run check` 通过。
- 实际调用桌面同一 `startLauncherProcess({restartApi:true})`，依次完成数据库只读版本检查、API/Web 复用与就绪，最终 READY；记录 `logs/startup-repair-20261025/desktop-launch-events.json`。
- 前后 API 监听 PID 均为18740；未重启、发布、迁移或调用模型。没有自动点击当前桌面窗口；用户点击“重新启动”会重新读取已修复的 PowerShell 脚本。

回退只撤销本次启动器识别与复用分支，不停止现有服务，也不覆盖其他工作区改动。负责人理解尚未确认：端口存在、服务就绪和进程归属是不同判断；后续可用当前启动日志与对应维护启动记录核对。
