# QR-11 RoutePlan 主路径兼容接缝复核整改设计

## 1. 范围

本批只整改权威 `RoutePlan` 到现有 `doc/db/hybrid/chat/business` 执行链的临时兼容接缝。
不创建 ExecutionPlan，不接入 EE 主链，不修改 SSE 合同，也不进入 QR-12 客户试点门禁。

## 2. 复核发现

1. Adapter 只校验 RoutePlan 与 Grant 的 request/trace、ref 和 Goal 子集，没有绑定本次真实
   `QueryEnvelope`。同 request ID 下错误的 actor、role、runtime profile、source binding 或
   Envelope hash 不能在 Execution 接缝被独立识别。
2. Goal 只做 `subset` 检查，无法证明本次计划完整保留 Grant 已授权的 Goal；RoutePlan 的
   scope outcome/limitation 也没有与 Grant 对齐，可能丢失 partial-scope 披露。
3. Grant 只检查过期，没有拒绝尚未生效的时间窗口；Validator/Pydantic 异常也没有统一转换
   为稳定的 fail-closed denial，可能从聊天流泄漏为未治理异常。
4. 现有自动化主要覆盖 doc 映射、Grant ID 不匹配、过期和 clarify。缺少映射全集、Envelope
   与控制面版本绑定、reject、构建失败、adapter 拒绝不回旧 Router、SSE 顺序和唯一 lineage。

## 3. 方案

- `LegacyExecutionIntentAdapter.adapt` 必须同时接收当前 `QueryEnvelope`。先重新验证
  RoutePlan，再验证 request/trace、Envelope hash、Grant ref、有效期、actor/role、三项运行时
  版本、完整 authorized Goal 集、workspace 和 scope outcome/limitations。
- 临时 `LegacyExecutionIntent` 携带 request/trace、actor/role/workspace、release/profile/source
  版本以及 RoutePlan/Grant hash，确保兼容接缝不会把控制面身份压缩成一个 route 字符串。
- RoutePlan 合同异常统一转换为稳定 `ROUTE_PLAN_INVALID`；其他不一致使用稳定 reason code。
  主路径只返回兼容拒绝事件，不回退旧 Router，也不调用 RAG、DB、business 或 report。
- Goal→legacy route 继续使用 QR-10 已收敛的唯一 allowlist；不新增 query 特判。

## 4. 验收

- 既有 10 类冻结映射全绿，并补齐所有合法 route 集与 unsupported composite。
- Envelope hash、actor、role、runtime version、Grant 时间窗、Goal 集、workspace、scope 投影任一
  不一致均在工具前拒绝。
- RoutePlan build/validate/adapter 失败返回完整终态 SSE，旧 Router 不执行。
- clarify/reject 均为零工具、零检索；main off 恢复旧路径，shadow 可独立继续。
- RoutePlan 与 legacy adapter 在同一 trace 中各记录一次；普通 Trace 不含业务载荷。
