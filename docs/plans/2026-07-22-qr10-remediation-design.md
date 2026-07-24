# QR-10 RoutePlan Shadow 复核整改设计

## 1. 范围

本批只整改 `FF_V2_ROUTE_PLAN_SHADOW` 对应的影子生成、比较记录和离线门禁。旧 Router 继续决定执行；QR-11 主路径、SSE、业务工具和客户数据连接不在本批变更范围内。

## 2. 复核发现

1. Shadow-only 复用了权威路径的 `RouteClarificationService`。当 QR-09 开关同时开启时，澄清样本会写入 SQLite Pending 状态；关闭 QR-09 时又无法完整生成 `clarify` RoutePlan。两种结果都不符合“Shadow 只观察”的边界。
2. Shadow 的 `_evaluation_label` 与 QR-11 adapter 各自维护一套路由映射。unsupported composite 等组合可能被 Shadow 误判为普通 doc/chat 匹配，违反单一事实源。
3. pilot gate 只检查 JSON 字段名是否属于白名单，没有按 `RoutePlanComparisonRecord` 校验必填字段和逻辑一致性；不完整记录可能被计入有效样本。
4. JSONL 将正文和换行分两次写入，进程级并发时更容易产生断行；当前测试也只检查一个 raw query，没有覆盖合同列出的敏感载荷类别。

## 3. 采用方案

- Shadow-only 为 RoutePlan 注入 `NonPersistingPendingRouteStore`。它只允许本次请求构造安全的临时澄清快照，不保存、不恢复、不关闭任何在线状态。主路径开启时仍使用 QR-09 的 SQLite store。
- 将 Goal 集到 legacy route 的 allowlist 作为唯一规范函数，由 Shadow comparator 与 adapter 共用；无法无损映射时比较结果明确为 mismatch，并保留稳定 reason code。
- `RoutePlanComparisonRecord` 校验 request/trace、goal_count、error/degraded 组合和安全元数据形状。pilot gate 对每行执行完整 Pydantic 校验，仅统计有效记录，同时输出 outcome 和 reason-code 聚合。
- JSONL 每条记录拼成一个完整字符串后单次 `write`。

## 4. 验收

- Shadow on/main off：旧 route/answer/citation/SSE 不变，比较记录可生成。
- 澄清样本可生成 comparison，但 SQLite Pending 行数保持零。
- RoutePlan 或 comparison store 故障不改变旧回答，并产生失败 lineage。
- 10 类冻结样本继续通过；unsupported composite 使用规范映射报告不兼容。
- 缺字段、额外字段、逻辑矛盾或不安全元数据的 JSONL 记录不能进入门禁统计。
- 关闭 Shadow 后不构造 comparator，旧路径保持原状。
