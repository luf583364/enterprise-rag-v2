# ADR: Release 模式下的版本化文档检索开关

- 日期：2026-08-20
- 状态：Accepted
- 影响范围：Knowledge Base ChangeJob、ContentVersion、管理 API 与知识库页面
- 复用开关：`FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE`

## 背景

旧版 `/api/admin/files/{file_id}/enable` 会原地修改 FileStore、向量与任务状态。Release Pipeline
开启后，该写法会绕过不可变 ContentVersion 和原子发布边界，因此曾被统一返回 409。与此同时，
`ContentVersionManifestItem.enabled`、候选索引过滤、Release 校验和运行时证据成员判断已经完整支持
`enabled=false`，只是缺少受治理的管理写入口。

## 决策

保留原管理 URL 和前端开关交互，但在 Release Pipeline 开启时将其适配为
`set_document_enabled` ChangeJob：

1. 请求必须绑定明确的 `kb_id + document_id`，并使用 Idempotency-Key。
2. ChangeJob 基于当前 ContentVersion head 做 CAS，复制原 manifest，仅修改目标项的 `enabled`。
3. 不创建新 Revision，不修改或删除原始文件、旧索引和历史 Release。
4. 成功只产生候选 ContentVersion；当前在线检索范围在新 Release 构建、验证并激活后才改变。
5. Pipeline 关闭时继续执行旧的即时 FileStore/vector 启停路径，作为完整回滚行为。

## 取舍

- 采用版本化变更，而不是重新放开旧原地写：保留发布一致性、审计和回滚能力。
- 不把开关解释为删除：关闭可逆，文档身份、Revision 和历史引用继续存在。
- 不自动发布：避免一次 UI 点击隐式触发索引构建和流量切换；页面通过待发布状态明确提示后续动作。

## 失败与回滚

- 作用域错误、幂等冲突、head CAS 冲突和依赖异常沿用 ChangeJob 的净化错误与失败关闭规则。
- 关闭 `FF_V2_KNOWLEDGE_BASE_RELEASE_PIPELINE` 并重启 API 后，原 URL 恢复旧即时启停行为。
- 回滚到此前 Release 可恢复该 Release manifest 中记录的启停状态。

