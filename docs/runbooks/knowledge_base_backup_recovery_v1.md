# Knowledge Base Release v1 备份与恢复候选手册

> 状态：Batch 7 运维候选。RPO 24 小时、RTO 4 小时已冻结；具体备份介质、加密密钥、
> 异地位置、值班人与演练日程仍须由 Owner/运维绑定后方可宣称生产就绪。

## 1. 恢复目标与边界

- RPO：最多丢失 24 小时内已提交的数据。建议每 12 小时或更短做一次一致性备份，给调度、
  复制与告警留出余量；超过 24 小时没有成功且校验通过的备份应立即告警。
- RTO：从灾难声明到恢复受控查询流量不超过 4 小时。计时包含取回、解密、完整性检查、
  Release 复验、烟测和人工放行。
- Revision、ContentVersion、文档索引版本、TableFact 索引版本、批准画像、共享画像索引、
  Release、ActivationEvent 与私有 Citation 复现资料至少保留 360 天。`retain_until` 到期只表示
  可以进入 GC 评估，不等于自动删除。
- Batch 7 首版 GC 默认 dry-run。仓库提供 server-only collector Port，但未提供生产 collector；
  未绑定 collector 的 `--execute` 必须审计并拒绝，不能把候选标成已删除。
- 本批只完成候选评估、执行前重验、collector 授权与无删除确认协议，所有结果保持
  `physical_deletion_performed=false`。真正硬删必须经过后续独立的 GC reservation/fence Gate，
  证明活动指针/请求与外部产物删除之间的并发安全后才能启用。

## 2. 一个恢复点必须包含的集合

同一恢复点至少包含以下内容，并以一个不含密钥和业务正文的 manifest 记录各部分版本、数量与
SHA-256：

1. SQLite 控制面的一致性快照，包含当前 Alembic revision、活动 Release 指针、ChangeJob、
   ActivationEvent、Outbox 和私有 Citation Catalog。
2. 内容寻址的原始 Revision Blob。原文是重建衍生产物的依据，不得只备份向量库。
3. 版本化文档索引与 TableFact descriptor，以及 descriptor 精确引用的向量集合/事实产物。
4. 启动所需的非秘密配置版本和 feature-flag 清单。密钥只记录 key ID/版本，不进入备份 manifest。

备份必须使用 SQLite 在线备份能力或停写窗口取得一致视图；直接复制正在写入的数据库文件不能
视为已验证备份。备份应加密、限制访问并保留至少一个故障域之外的副本。

## 3. 备份完成门禁

一次备份只有在以下检查全部通过后才计入 RPO：

- SQLite `integrity_check` 通过，Alembic revision 与应用声明的版本一致；
- manifest 中的文件数量、字节数和 SHA-256 与备份介质一致；
- 每个 active Release 的 ContentVersion、两类索引、ProfileVersion、ProfileIndex 和 manifest
  Revision 都存在，且不可变 ID/hash 绑定可重新打开；
- 私有 Citation Catalog 能按 catalog/bundle identity 读取，且没有进入公开 Evidence/SSE 投影；
- 备份成功时间、备份 ID、校验结果和操作者写入独立审计，原始路径、正文和密钥不进入审计载荷。

## 4. 恢复步骤与 4 小时预算

1. **隔离（目标 15 分钟）**：停止写入和流量切换；在新的空目录/新数据库路径恢复，禁止覆盖
   当前实例。记录灾难 ID、选定恢复点和操作者。
2. **取回与校验（目标 60 分钟）**：解密恢复集合，核对 manifest/hash、SQLite 完整性和
   Alembic revision。任何缺失、篡改或时区/保留元数据异常均 fail closed。
3. **重开 lineage（目标 75 分钟）**：逐个复验 active Release 的五类引用、原始 Revision Blob、
   descriptor、向量集合/TableFact 产物和私有 Citation Catalog。不得回退 `kb_default`，不得复制
   V1 或未知来源的旧衍生索引。
4. **重建与回滚（预留 60 分钟）**：衍生产物损坏时只从已校验原始 Revision/ContentVersion
   重建新版本。需要业务回滚时，仅通过 Release CAS 服务重新激活一个当前仍可完整复验的历史
   ready Release；不要改写历史 Release。
5. **烟测与放行（目标 30 分钟）**：在隔离环境执行冻结验收与最小知识库查询，确认授权范围、
   request pinning、Citation lineage 和 feature-flag rollback。由 Owner 明确放行后再恢复流量。

任一步失败都保持隔离并恢复到上一个完整检查点；不得为了满足 RTO 跳过授权、完整性、Citation
或活动 Release 校验。若 4 小时目标可能失守，应在失守前升级告警并记录实际恢复时间与根因。

## 5. 重启与灾难回滚检查表

- 配置中的 Release pipeline 与 snapshot pinning 开关、SQLite 路径和 artifact root 与恢复环境
  一致；配置变更后必须重启 API。
- 数据库已处于应用要求的 Alembic revision，私有 Citation 表及 immutable triggers 存在。
- Outbox 未投递记录保留并可继续投递；不得通过清空 Outbox 缩短恢复时间。
- 未完成 ChangeJob 按其 lease/recovery 协议处理；GC 对存在 queued/running Job 的 KB 一律阻断。
- 关闭 snapshot pinning 时只恢复既有兼容路径，不删除 Release、候选产物或审计资料。
- GC 计划必须来自显式数据库 URL 的新 dry-run；执行必须携带 exact plan hash、actor 和 reason。
  Collector 只能接收计划中的 document/table-fact artifact ID/hash，永远不能接收 Revision、Release、
  ActivationEvent 或 Citation DB lineage。

## 6. 演练与证据

至少按备份保留策略定期在隔离临时环境做一次完整恢复演练。演练报告应记录恢复点年龄、各阶段
耗时、最终 RPO/RTO、校验/烟测结果、失败步骤和整改负责人。只有真实恢复演练同时满足 RPO 24
小时与 RTO 4 小时后，才可把本候选手册升级为生产承诺。
