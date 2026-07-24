# QR-12 客户试点前冻结门复核整改设计

## 1. 边界

本批只加固离线冻结门、配置依赖验证和可重复回归，不连接客户数据库，不改变
QueryEnvelope/RoutePlan/SSE 合同，也不替 owner 批准 Goal、数据绑定、策略或客户流量。

## 2. 复核发现

1. 原 pilot gate 只核对三个配置镜像，根 `.env` 只检查六个 QR 名称；集合比较还会吞掉重复开关。
2. 配置值、typed 默认值和 YAML 中文注释没有形成自动门禁。
3. 冻结评测只校验条目结构，没有固定内容 hash，内容被替换后仍可能通过。
4. 任意一条安全 comparison 就可能令自动门禁 PASS，没有 owner 指定样本量这一独立条件。
5. 被 Git 忽略的本地经营分析验证快照缺失时，全量后端会产生一组同根失败，但门禁没有预检。
6. RoutePlan/Pending/Shadow 的依赖检查位于部分 provider 初始化之后，也没有覆盖每个关闭组合的纯函数测试。

## 3. 方案

- 对 `.env`、`.env.example` 和两个 YAML 做完整 `FeatureFlags` 名称、严格布尔值、重复项和本地/模板意图审计。
- QR 开关注释必须同时包含中文、依赖、数据/客户边界和关闭/回滚语义。
- 对标准化换行后的冻结 JSONL 固定 SHA-256；变更必须显式更新测试和门禁常量并由 owner 审查。
- comparison 合同安全校验与样本量门分离；未传 owner 批准的正整数最小样本量时始终 `INCOMPLETE`。
- 本地 SQLite 验证快照只以 `mode=ro` 读取表名和计数；不读业务行，不运行会连接 Oracle 的 seed 脚本。
- 把 Query Routing 运行依赖抽成启动前纯验证函数；缺 QueryEnvelope、Goal、Grant、Context、Pending、Observability 或 SQLite 时在 provider 构建前失败。

## 4. 状态定义

- `PASS`：自动证据完整且没有失败；仍不等于 Owner Gate 通过。
- `INCOMPLETE`（exit 2）：证据安全但缺 comparison、样本量、真实性能或人工演练等必要项。
- `FAIL`（exit 1）：配置、冻结 hash、合同、依赖或本地验证资产损坏。
- `owner_gate` 始终由人工填写；代码不得自动改成 `PASS`。

## 5. 当前验收

- Backend：1050 collected，1042 passed，8 skipped，0 failed。
- Frontend：40 files / 138 tests passed；生产构建通过，保留 847.81 kB chunk warning。
- QR-12 定向故障/安全基线：145 passed。
- Pilot/frozen gate：24 passed；当前因没有 comparison 文件和 owner 最小样本量为 `INCOMPLETE`/exit 2。
- 尚待 owner/真实 Smoke：comparison 样本量与阈值、真实 LLM 分阶段 p50/p95、逐步重启回滚、环境连接审计和最终签字。
