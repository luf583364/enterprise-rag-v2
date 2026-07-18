# 04 Evidence Judge、Claim 与 Verified Snapshot 门禁报告

日期：2026-07-18
范围：Evidence 充分性、最小增量计划、Claim 校验、Verified Analysis Snapshot（VAS）与 VAS-only 交付；未接入 live chat，未连接客户生产库。

## 已实现

- `EvidenceSufficiencyJudge` 确定性判定 `sufficient`、`requery`、`clarify`、`conflict` 和 `stop_with_limitations`；检查 requirement 覆盖、权限、实体、期间、时效和数值冲突。
- `DeltaReplanner` 只从缺失 requirement 对应的既有节点产生最小增量；不重跑完整计划、不增加未授权工具，并受固定 replan 次数限制。
- `ClaimVerifier` 要求每个数字精确回指 Evidence item，并校验实体、期间、`data_as_of` 和冲突；无引用数字会拒绝，因果性表述降级为 hypothesis/limitation。
- `VerifiedSnapshotBuilder` 只将 verified claims、对应 evidence refs 和受控 KPI/chart/table 投影冻结为不可变 VAS；hash 覆盖交付内容。
- `DeliveryPlanner`、Inline Presentation 与 Answer Composer 只读取 VAS。显式报告创建 VAS 报告任务；报告失败时 Bundle 可为 `partial_ready`，既有 inline 分析不丢失、不重跑 DAG。
- `ReportService.generate_from_verified_snapshot()` 不调用 `AnalyticsPlanExecutor`，只将 VAS 投影写入既有 `ReportSnapshot` 存储。

## 开关

实际 `.env`：

```text
FF_V2_EVIDENCE_JUDGE=true
FF_V2_VERIFIED_SNAPSHOT=true
FF_V2_AGENT_RUN_DELIVERY=true
```

`.env.example` 与 `application.example.yaml` 保持 `false`；`application.local.yaml` 是本机验证镜像，设为 `true`。现有用户 live path 仍未消费这些组件，原有 RAG/SSE/QueryLog 行为未改变。

## 关键限制

由于现有 `ReportJob` 存储没有 `verified_snapshot_id` 字段，VAS 报告任务暂存于 `ReportService` 进程内内存，进程重启后不可恢复。没有经过单独审查的 Alembic migration 前，禁止把它用于需跨重启可靠恢复的客户试点报告队列；VAS 直接投影为 `ReportSnapshot` 的路径不受此限制。

## 验证

```text
pytest --basetemp .pytest-04-gate \
  apps/api/app/tests/test_evidence_sufficiency.py \
  apps/api/app/tests/test_delta_replanner.py \
  apps/api/app/tests/test_claim_verifier.py \
  apps/api/app/tests/test_verified_snapshot_builder.py \
  apps/api/app/tests/test_delivery_planner.py \
  apps/api/app/tests/test_delivery_bundle.py \
  apps/api/app/tests/test_report_service.py \
  apps/api/app/tests/test_evidence_assembler.py \
  apps/api/app/tests/test_plan_executor.py \
  apps/api/app/tests/test_agent_tools.py \
  apps/api/app/tests/test_chat_memory_compatibility.py \
  apps/api/app/tests/test_chat_memory_window_api.py \
  apps/api/app/tests/test_chat_api.py

37 passed
git diff --check
```

## 回滚

设置以下开关为 `false` 并重启 API：

```text
FF_V2_EVIDENCE_JUDGE=false
FF_V2_VERIFIED_SNAPSHOT=false
FF_V2_AGENT_RUN_DELIVERY=false
```

由于 04 未接入 live chat path，回滚不影响既有会话、日志、审计或独立 ReportSnapshot 路径。
