# EE-08 审查交接

日期：2026-07-22
状态：实现完成，等待 owner / Claude 复核；未进入 EE-09。

## 本批完成

1. 新增版本化 `EvidenceRequirementSpec`、`EvidenceDuplicateGroup`、`EvidenceConflict`、`RequirementCoverage` 与 `GovernedEvidenceBundle` 合同。
2. 新增纯函数 deduplication：完全重复投递只留一个 representative，全部输入 ID 必须被 retained/duplicate 精确核销；不同 requirement、Scope、Runtime Data Profile 或 provenance 不合并。
3. 新增类型化 comparability/conflict：DB 行、指标、文档 locator、Context Packet 分别使用自己的 comparison key；只在确实可比且值不一致时产生冲突。
4. 新增精确 Requirement Coverage：同时验证 requirement ID、evidence kind、subject 和 distinct item 阈值；输出 covered/limited/insufficient/conflicted/missing。
5. `EvidenceAssembler.assemble_bundle()` 只消费完整 `EvidenceAdmissionResult v1` 和中立 requirements，生成 frozen Bundle revision；父 revision 通过 ID/revision/hash 引用，旧对象不变。
6. 更新 API 合同、ADR、系统操作手册和兼容台账。

## Gate 结果

- 重复证据不重复计数；要求 2 条时，两次相同投递仍为 insufficient。
- 相同值但 provenance 不同保留为独立佐证，不丢来源。
- 不同 unit 不误判冲突；相同 metric/unit/subject/period/query scope 的不同值形成 conflict。
- conflict、unknown document freshness limitation、missing requirement、subject mismatch 均不产生 covered。
- revision 2 精确引用 revision 1 hash；revision 1 dump/hash 不变，合同 frozen。

## 明确没有提前实现

- 没有 Sufficiency Decision、NextAction、Delta Requirement 或 replan（EE-09）。
- 没有真实 Trace/Restricted Replay 写入（EE-10）。
- 没有 Shadow 对比、前端可视化或权威切换（EE-11～12）。
- 没有 LangGraph 安装、客户生产库连接或第二次记忆读取。
- 没有新增 `.env` 开关：EE-08 仍是未接入权威主链的领域 seam，不存在可打开的新流量路径。真实 rollout 开关仍由 EE-11 按 `.env`、`.env.example`、local/example YAML 四份镜像标准实施。

## 复核重点

1. Dedup key 是否足够严格，尤其是否保留不同 source/version/snapshot 的独立 provenance。
2. 不可比条件是否保守，DB/metric/document/context 是否都未跨类型或跨时间误判。
3. Coverage 是否只使用 admitted、deduplicated、无 conflict/limitation 且精确绑定的 item。
4. Bundle 是否只保存治理合同、是否无 Executor/Tool/DB/vector/LLM/Memory/LangGraph 依赖。
5. 新 revision 是否从不修改旧 revision，lineage 是否可由 parent hash 校验。
6. 当前 metric v1 没有独立 granularity/aggregation-definition version；本批是否正确选择不发明业务语义，而把合同扩展留给 owner 审核。

## 验证命令与结果

```powershell
cd apps/api
.\.venv\Scripts\python.exe -m pytest app\tests\test_evidence_deduplication_v1.py app\tests\test_evidence_conflicts_v1.py app\tests\test_evidence_coverage_v1.py app\tests\test_evidence_bundle_revision_v1.py -q -p no:cacheprovider
```

- EE-08 focused：`12 passed`。
- EE-06～08 Evidence 联合：`47 passed`。
- Execution/Evidence 相关联合与冻结 eval：`101 passed`。
- EE-01 冻结 catalogue 与真实行为守卫：`38 passed`。
- EE-08 相关 Ruff：`All checks passed`。
- 最近一次完整后端运行：`1109 collected`，运行到 100%，仍为 `11 failed`；10 条依赖缺失的 `apps/api/data/lf_ceshi_analytics.db`，1 条为未触及的 report background job 状态失败。随后本批新增 1 条已通过的不同来源不可比测试，同时共享工作区又出现其他测试变动，当前重新收集为 `1114 tests`；因此不把动态收集量伪装成同一基线。EE-08 专项/联合没有新增失败。

## 已知工作区事实

当前工作区仍存在 EE-08 无关的既有改动，以及 EE-07 已报告的 39 个后端测试文件删除。EE-08 没有删除、恢复或改写这些文件，因此全量测试收集量仍不能与 EE-06 的 1181 条直接比较；需由 owner/并行工作负责人确认删除是否有意。

## 停止点

本次严格停止在 EE-08。EE-09（Sufficiency、NextAction 与 Delta Replan）未实施，等待复核确认。
