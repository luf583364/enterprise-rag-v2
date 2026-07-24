# EE-14 总验收与 Owner Gate 报告

## 当前结论

截至 2026-07-24，本轮自动门禁为 **INCOMPLETE**，Owner Gate 为 **PENDING**。

原因不是代码门禁失败。本机应用控制库已有 9 条有效且无 payload 的
`execution_evidence_comparisons`，但它们全部属于 RAG，尚未覆盖
DB、Analytics 和 Composite；Owner 也尚未给出最低样本量。因此四类能力的真实覆盖和人工回滚现象仍不能被自动证明。系统保持被动 Shadow，不切换权威链路。

```text
Execution → Evidence = shadow_running
authoritative Execution/Evidence V1 = false / unavailable
orchestration runtime = current-service-runtime.v1
customer database accessed by EE-14 = false
restricted replay accessed by EE-14 = false
```

## 自动门禁结果

执行命令：

```powershell
.\apps\api\.venv\Scripts\python.exe .\scripts\smoke\execution_evidence_pilot_gate.py
```

结果：

- 配置四处同步：PASS（34/34，无重复，严格布尔）。
- Shadow/Comparison typed default false、example default false：PASS。
- 本地 Shadow/Comparison 及数据控制依赖：PASS。
- 权威链关闭、当前运行时固定为 current：PASS。
- 非生产 DB Shadow 白名单为空：PASS。
- EE-01～EE-13 必需合同、实现和前端工件：PASS（16/16）。
- 必需安全测试文件：PASS（11/11）。
- 冻结评测 SHA-256：PASS。
- Comparison 合同安全：PASS（9/9 有效、无重复）。
- Comparison 能力覆盖：SKIP（仅 `rag`，缺 `database`、`analytics`、`composite`）。
- Comparison 判定：9 条 `expected_governance_delta`，无 `mismatch`、`incomplete` 或 `comparison_error`。
- P95 增量：PASS（61 ms，限制 4600 ms；仅代表现有 RAG 样本）。
- Owner 最低样本量：SKIP（未提供）。
- 综合自动门禁：INCOMPLETE。

机器可读和 Markdown 输出：

- `.tmp/execution_evidence_pilot/execution_evidence_pilot_gate.json`
- `.tmp/execution_evidence_pilot/execution_evidence_pilot_gate.md`

## 本批实现验证

| 命令 | 结果 |
|---|---|
| `pytest`（`apps/api`） | 1147 passed, 7 skipped |
| `pytest tests/evaluation` | 50 passed, 31 skipped |
| `npm --prefix apps/web run test -- --run` | 50 files / 175 tests passed |
| `npm --prefix apps/web run build` | PASS；Vite 提示现有主 chunk 大于 500 kB |
| `ruff check`（全部新增/修改 Python） | 179 files PASS |
| Alembic 临时 SQLite：空库升级 head → 回退 0016 → 再升级 head | PASS；0017 字段和 0018 表均正确增删 |

31 个 evaluation skip 与 7 个后端 skip 是外部或真实环境条件用例；本报告不把
skip 计作真实试点通过。前端构建的大包体积提示是性能优化项，不是本轮编译失败。

## 数据访问与存储声明

EE-14 脚本只读取：

1. 仓库配置与代码/文档文件是否存在；
2. 冻结评测文件的规范化 SHA-256；
3. 本地应用控制 SQLite 中 `execution_evidence_comparisons` 的 payload-free `record_json / graph_json / hash`。

SQLite 使用 `mode=ro` 和 `PRAGMA query_only=ON`。脚本不读取业务数据表，不调用 RAG/DB/Analytics 工具，不连接客户库，不解密 Restricted Replay，不写主数据库；唯一写入是 `.tmp` 下的门禁报告。

## 配置、重启与回滚

当前根 `.env`：

```env
FF_V2_EXECUTION_EVIDENCE_COMPARISON=true
FF_V2_EXECUTION_EVIDENCE_SHADOW=true
EXECUTION_EVIDENCE_SHADOW_CAPABILITIES=business_lookup,knowledge_search,descriptive_analytics
EXECUTION_EVIDENCE_SHADOW_SAFE_DB_SLOTS=
```

依赖：可信 QueryEnvelope、RoutePlan V1、ScopeGrant、SQLite、Observability、Trace Lineage、非生产 runtime profile 和已注册 Adapter。修改配置后必须重启 API。

回滚：设置 `FF_V2_EXECUTION_EVIDENCE_SHADOW=false` 并重启 API。关闭后不构造旁路 Shadow、不新增 Comparison；旧聊天、RAG、DB、Analytics、短期记忆、Citation、SSE 和原日志不变。Comparison 页面可再通过 `FF_V2_EXECUTION_EVIDENCE_COMPARISON=false` 单独关闭，但历史审计记录不删除。

## Owner 尚需提供/确认

1. 最低 Comparison 样本总数及各能力最低样本数。
2. 允许产生 DB Comparison 的非生产验证 SQLite/profile；当前 DB 槽位白名单为空，所以不能生成 DB 样本。
3. 按清单完成真实 RAG、Analytics、Single、Composite、Partial、Delta、Isolation、Trace、Frontend、Rollback 观察。
4. 查看所有 mismatch/expected governance delta 和数据控制拦截原因。
5. 签署 `APPROVED / REJECTED`。未签署前不能写 `gate_passed`。

完整人工步骤见 [execution_evidence_pilot_checklist.md](../../migration/execution_evidence_pilot_checklist.md)。
