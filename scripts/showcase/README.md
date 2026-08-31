# FDE 演示工具

这些脚本只服务本机、只复用现有产品边界，不向仓库写入密码或客户数据。

## 1. 准备稳定专用账号

演示账号不再每次追加 GUID。`run-browser-showcase.ps1` 对每个目标复用稳定账号 `showcase_preflight`、`showcase_record` 或 `showcase_tour`。所有创建、密码重置、恢复、启用和停用都由一个现有 ACTIVE 管理员通过正式 `IdentityService` 执行。

运行前只在当前 PowerShell 会话设置 operator 凭据（不要写入文件）：

```powershell
$env:SHOWCASE_OPERATOR_USERNAME = '<现有管理员账号>'
$env:SHOWCASE_OPERATOR_PASSWORD = '<现有管理员密码>'
./scripts/showcase/run-browser-showcase.ps1 -Target record
```

runner 会生成一次性目标密码，结束时停用稳定账号并撤销其会话。普通应用启动不会创建演示账号。

单独调用准备脚本时，需要显式提供目标和 operator 四个环境变量：

```powershell
$env:SHOWCASE_USERNAME = 'showcase_record'
$env:SHOWCASE_PASSWORD = '<本次目标密码>'
$env:SHOWCASE_OPERATOR_USERNAME = '<现有管理员账号>'
$env:SHOWCASE_OPERATOR_PASSWORD = '<现有管理员密码>'
python -m scripts.showcase.prepare_showcase_account
```

账号不存在时创建；已停用时重新启用；已归档时先恢复为停用再启用；每次通过正式密码重置/修改流程设置本次密码。目标与 operator 不能是同一账号。

## 2. 录制前检查

```powershell
python -m scripts.showcase.preflight_showcase --stage record
```

`record` 阶段允许暂缺 FFmpeg，但 API、Web、管理员身份、功能开关、active index、质量数据、Playwright 与浏览器必须可用。准备发布最终 MP4 时运行 `--stage final`，此时 release provenance、FFmpeg 与 ffprobe 也必须通过。

脚本输出只有状态码、计数和 Git 提交信息，不输出密码、Cookie、API Key、原始业务行或模型密钥。

## 3. 历史演示账号受控归档

历史 `showcase_*` 不会被迁移自动处理。维护工具默认只预览，且 operator 凭据只从环境读取：

```powershell
$env:ACCOUNT_MAINTENANCE_USERNAME = '<现有管理员账号>'
$env:ACCOUNT_MAINTENANCE_PASSWORD = '<现有管理员密码>'
python -m scripts.maintenance.archive_accounts --prefix showcase_ --environment '<APP_ENV>'
```

确认预览后才可追加 `--apply`。工具只归档，不提供批量永久清除；生产环境还必须显式追加 `--allow-production`。
