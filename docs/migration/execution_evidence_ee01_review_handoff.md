# EE-01 重新审计交接

日期：2026-07-22
状态：EE-01 补齐完成，等待 owner / Claude 复核；本轮未修改 EE-02～EE-04。

## 回审发现的原缺口

原 EE-01 只有两条结构测试：能证明 JSONL 可读、case ID 唯一和部分敏感 key 不存在，但不能证明：

1. 文件内容不会被无意修改；
2. 每个基线条目确实由当前可执行测试保护；
3. catalogue 字段、枚举和能力覆盖严格稳定；
4. train/eval 使用铁律规定的 exact、normalized 与 Jaccard `0.8` 隔离；
5. 离线 promotion 能读取不含原始 query 的安全 `query_shape`。

## 本次补齐

1. 16 个基线 case 全部升级为 `execution-evidence-frozen-eval.v1` 严格结构，冻结 route、capabilities、result state、Citation、`memory_reads`、`source_reads` 和强制控制项。
2. 每个 case 增加 `guard_nodeids`，覆盖知识问答、多文档/无结果 RAG、订单、司机运单、任意/相对时间、DB+RAG、Analytics+RAG、Analytics+Report、权限、空结果、安全失败、脱敏、追问和 Citation 单一来源。
3. 固定 catalogue 规范化内容 SHA-256 为 `d1a39a76f43b00e252d6a6f68f9e658bc6c884b641d187628de6a93b04513746`；换行统一为 LF 后计算，跨 Windows/Linux 稳定，内容漂移直接失败。
4. 安全检查扩展为严格 key、全 ASCII 安全语义、订单号/运单号、手机号、身份证、绝对路径、连接串和 SQL 形态拒绝。
5. 训练隔离直接复用 `app.domain.observability.badcase.assert_isolated`，确认阈值固定为 `0.8`；扫描约定 training roots 的 JSON/JSONL candidate 字段。
6. 修复 `promote_train_cases.py`：冻结清单没有 `input` 时读取安全 `query_shape`，不再静默得到空隔离集。
7. 新增唯一执行入口 `scripts/quality/run_execution_evidence_baseline.py`，自动读取 guard node IDs 并运行，不需要人工复制测试列表。

## 数据控制

- catalogue 不含原始 query、真实订单/运单、司机姓名、客户行、文档全文、SQL、会话历史、凭据或连接信息。
- runner 只运行现有本地测试，不访问客户生产库，不创建运行能力，不修改业务数据。
- 本轮没有新增记忆读取、数据库查询链、Trace payload 或外部持久化。
- promotion 仍是离线人工流程；在线路径不读取冻结评估文件。

## 配置与回滚

- 没有新增 `.env` 开关：EE-01 是离线质量门禁，不是可启停的运行时能力。
- 不需要重启前后端。
- 回滚仅涉及 catalogue、测试、离线 promotion loader、质量 runner 和文档；不会改变当前聊天权威链。

## 验证

```powershell
.\apps\api\.venv\Scripts\python.exe .\scripts\quality\run_execution_evidence_baseline.py
.\apps\api\.venv\Scripts\python.exe -m ruff check tests\evaluation\test_execution_evidence_frozen_eval.py scripts\maintenance\promote_train_cases.py scripts\quality\run_execution_evidence_baseline.py
```

结果：

- EE-01 catalogue + 所有行为守卫：`38 passed`。
- 隔离实现联合回归（EE-01 + observability）：`12 passed`。
- Ruff：`All checks passed`。
- 全量后端仍为 1117 条：`1098 passed, 8 skipped, 11 failed`。失败集合与 EE-05 前后完全一致：10 条缺失 `apps/api/data/lf_ceshi_analytics.db`，1 条为既有 report background job 状态失败；没有 EE-01 新增失败。
- pytest cache 目录仍有既有权限 warning，不影响执行。

## 复核重点

1. 16 个 query shape 是否完整代表 owner 认可的现有产品能力，而不是未来能力；
2. `source_reads` 上限是否符合“同一次执行、不重复访问数据源”；
3. 每个 `guard_nodeids` 是否确实保护相应旧链行为；
4. 固定 hash 的变更是否必须进入人工 Gate；
5. 后续如出现真实训练目录，扫描字段是否还需要增加项目特有键名。

## 停止点

本轮严格停在 EE-01。EE-02 合同重新审计尚未开始。
