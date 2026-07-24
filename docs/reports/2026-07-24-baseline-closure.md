# 2026-07-24 基线收口报告

## 结论

自动化范围已完成，代码基线可进入人工冒烟与 Owner Gate 阶段。

- 后端、冻结评测、前端单测、类型检查和生产构建均通过。
- Alembic 0017 / 0018 已验证升级、回退与再次升级。
- 新增/修改 Python 文件静态检查通过。
- 40 个手工删除的旧测试按 owner 决定保持退役；当前代码、CI 和脚本不存在对这些文件名的有效引用。
- Query Routing 与 Execution→Evidence 的自动检查项没有失败，但都因真实样本/Owner 阈值不足保持 `INCOMPLETE`，没有被伪写成 `PASS`。
- 本轮没有切换权威 Execution→Evidence 链路，也没有把当前运行时改成 LangGraph。

## 自动门禁

| 范围 | 结果 |
| --- | --- |
| 后端 `pytest` | 1147 passed, 7 skipped |
| 冻结评测 `pytest tests/evaluation` | 50 passed, 31 skipped |
| 前端 `vitest` | 50 files, 175 tests passed |
| 前端 `vue-tsc + vite build` | PASS |
| 新增/修改 Python `ruff check` | 179 files PASS |
| 配置专项测试 | 19 passed |
| Alembic 临时 SQLite | 空库→0018、0018→0016、0016→0018 均 PASS |

Vite 仍提示主 chunk 大于 500 kB；这是后续性能拆包项，不影响本轮构建结果。
所有 skip 都是外部或真实环境条件用例，不能计作真实试点通过。

## Query Routing 门禁

自动检查结果：`INCOMPLETE`，Owner Gate：`PENDING`。

- 34 个 feature flag 在根 `.env`、`.env.example` 和两份 YAML 镜像中同步。
- typed 默认值与安全模板均为关闭，本地验证意图为开启。
- 冻结评测 hash、必需工件、中文注释和只读验证快照全部通过。
- 当前没有本地连续 RoutePlan comparison 文件。
- Owner 尚未批准最低 comparison 数量。

脚本按约定以退出码 `2` 表示“没有自动失败，但证据不完整”。

## Execution → Evidence 门禁

自动检查结果：`INCOMPLETE`，Owner Gate：`PENDING`。

- 9 条 Comparison 全部通过合同安全校验，没有重复 ID。
- 9 条均为 `rag / expected_governance_delta`。
- 未出现 `mismatch`、`incomplete` 或 `comparison_error`。
- 当前 P95 增量为 61 ms，低于 4600 ms 限制，但只代表现有 RAG 样本。
- 尚缺 `database`、`analytics`、`composite` 三类真实样本。
- Owner 尚未批准最低样本数、非生产数据档案和最终能力范围。
- 权威 Execution→Evidence 仍为 `false`，运行时仍为
  `current-service-runtime.v1`。

## 迁移与回滚

临时 SQLite 验证流程：

1. 从空库升级到 `20260722_0018`。
2. 确认 `chat_messages.structured_result_json` 存在。
3. 确认 `execution_evidence_comparisons` 存在。
4. 回退到 `20260721_0016`，确认字段和表均移除。
5. 再次升级到 `20260722_0018`，确认 head 唯一且可重建。

运行开关修改后需要重启 API。关闭
`FF_V2_EXECUTION_EVIDENCE_SHADOW` 可停止新 Shadow/Comparison 写入而不改变旧
聊天、Citation、SSE 和日志；关闭
`FF_V2_EXECUTION_EVIDENCE_COMPARISON` 可隐藏/停用普通对比能力，历史审计记录不删除。

## 留给人工配合的最后阶段

以下项目没有在本轮自动执行，也不能由自动测试代替：

1. 浏览器检查知识库批量上传、切片抽屉关闭后的布局、引用胶囊刷新恢复和宽表横向滚动。
2. 实际提问验证知识库强绑定、相对日期、总结意图、澄清和多目标 Goal。
3. 使用明确批准的非生产 profile 产生 DB、Analytics、Composite Comparison。
4. 人工核对 Citation 与原文、表格行列、Trace 阶段耗时和 Bad Case 入队原因。
5. 关闭 Shadow/Comparison 并重启 API，确认旧回答、SSE、引用、日志和数据访问次数不变。
6. Owner 填写最低样本量并签署 `APPROVED` 或 `REJECTED`。

在这些项目完成前，不进入 Evidence→Analysis 新契约阶段，不切客户流量，不标记
`gate_passed`。
