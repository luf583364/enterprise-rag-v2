# 2026-08-10 主链验收修复交接

## 验收结论

本批修复通过，可合并到 `main` 准备测试。

这次收口没有重新启用 Shadow，没有引入 LangGraph，也没有改变 API/SSE/共享 DTO。
当前仍保持五层交付边界，并把已决定直接使用的 Document RAG Primary 和授权资源路由
作为主链验收对象。

## 修复内容

### 1. 发布 Smoke 与真实鉴权一致

`scripts/maintenance/smoke_test.py` 现在执行完整客户端前置流程：

1. 检查 `/healthz`；
2. 使用 `SMOKE_USERNAME`、`SMOKE_PASSWORD` 登录；
3. 通过 CookieJar 保存并复用 HttpOnly 会话 Cookie；
4. 为 JSON Chat 和 SSE Chat 分别创建服务端会话；
5. 读取 memory capability；Primary 模式自动携带 session revision 和幂等关联 ID；
6. 检查 JSON answer/request_id、SSE start/delta/done 和 CitationItem 白名单。

密码没有命令行参数，不进入进程列表；登录错误不回显响应正文，测试也证明被拒绝的
密码不会进入异常文本。

运行方式：

```powershell
$env:SMOKE_USERNAME = "<验收账号>"
$env:SMOKE_PASSWORD = "<仅当前进程持有的密码>"
python scripts/maintenance/smoke_test.py --base-url http://127.0.0.1:5100
```

本次真实运行使用独立 SQLite 数据库和运行时随机凭据，没有读取或修改 `data/app.db`；
健康检查、登录、会话能力探测、非流式 Chat、SSE Chat、引用检查全部通过。

### 2. 授权资源路由门禁补齐

自动化覆盖三种模式、跨 actor ScopeGrant 拒绝、指定范围硬边界、全部授权资源 10 库
上限、单库失败的受控部分结果、全库失败的 fail closed，以及关闭开关后的运行时回滚。
详细矩阵见 `docs/migration/2026-07-30-authorized-resource-routing-primary-handoff.md`。

### 3. 前端质量债清零

- 一级路由页面改为路由级按需加载；
- 普通知识问答不再同步加载经营分析消息渲染器；
- ECharts 只在 ChartPanel 挂载后按官方模块入口加载，并具有加载失败状态；
- ESLint warning 从 444 降到 0；
- 入口 JS 从 876.69 kB 降到 175.64 kB，约下降 80%；
- 最大异步 JS 块为 348.75 kB，Vite build 无大包或循环依赖警告。

## 开关与回滚

本地 `.env` 验收状态：

- `FF_V2_QUERY_ENVELOPE_V1=true`
- `FF_V2_GOAL_ROUTING_V1=true`
- `FF_V2_ROUTE_PLAN_V1=true`
- `FF_V2_AUTHORIZED_SCOPE_GRANT=true`
- `FF_V2_DYNAMIC_KB_SCOPE_CATALOG=true`
- `FF_V2_AUTHORIZED_RESOURCE_ROUTING=true`
- `FF_V2_DOCUMENT_RAG_PRIMARY_V1=true`
- `FF_V2_EXECUTION_EVIDENCE_SHADOW=false`
- `FF_V2_EXECUTION_EVIDENCE_COMPARISON=false`

所有 example 配置仍保持安全默认关闭。修改 `.env` 后必须重启 API。

资源路由回滚：关闭 `FF_V2_AUTHORIZED_RESOURCE_ROUTING` 并重启，Container 不再注入该
Execution seam；旧单 KB 兼容路径保留。Document RAG Primary 独立回滚：关闭
`FF_V2_DOCUMENT_RAG_PRIMARY_V1` 并重启。任何回滚都不能绕过身份、RBAC、ScopeGrant、
来源绑定或证据校验。

## 自动化结果

- API：`1447 passed, 7 skipped`
- Evaluation：`51 passed, 31 skipped`
- Web Vitest：`63 files, 229 passed`
- 授权资源定向矩阵：`15 passed`
- 发布 Smoke 单元回归：`6 passed`
- Ruff：通过
- ESLint `--max-warnings 0`：通过
- Vue TypeScript + Vite build：通过，无 chunk warning
- 隔离、认证真实运行 Smoke：通过
- `git diff --check`：通过

EE Pilot Gate 的配置、冻结集和保护文件检查均通过；由于 Owner 明确关闭 Shadow/Comparison、
本地没有 comparison sample 且未声明样本最低值，结果保持 `automated_gate=INCOMPLETE`、
`owner_gate=PENDING`。这不是当前 Primary 主链失败，也没有被伪造成 Owner 放行。

## 边界与后续

- 当前编排运行时仍是 `current-service-runtime.v1`；本批没有安装 LangGraph。
- LangGraph-ready typed state 和五层协议继续保留，未来可替换编排器，但不得形成第二条主链。
- 页面视觉交互仍建议按授权资源交接文档执行一次人工检查；它不影响本批代码自动化验收结论。
- 运行产物、临时数据库、日志和 `apps/web/trace-redesign-check.png` 均不进入 Git。
