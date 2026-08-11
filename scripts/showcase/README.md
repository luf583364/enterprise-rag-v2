# FDE 演示工具

这些脚本只服务本机、只复用现有产品边界，不向仓库写入密码或客户数据。

## 1. 准备专用账号

在当前 PowerShell 会话中设置 `SHOWCASE_USERNAME`、`SHOWCASE_PASSWORD`，然后运行：

```powershell
python -m scripts.showcase.prepare_showcase_account
```

账号不存在时会创建管理员；已存在且凭据正确时复用；凭据不匹配时拒绝覆盖，需由所有者显式处理。

## 2. 录制前检查

```powershell
python -m scripts.showcase.preflight_showcase --stage record
```

`record` 阶段允许暂缺 FFmpeg，但 API、Web、管理员身份、功能开关、active index、质量数据、Playwright 与浏览器必须可用。准备发布最终 MP4 时运行 `--stage final`，此时 release provenance、FFmpeg 与 ffprobe 也必须通过。

脚本输出只有状态码、计数和 Git 提交信息，不输出密码、Cookie、API Key、原始业务行或模型密钥。
