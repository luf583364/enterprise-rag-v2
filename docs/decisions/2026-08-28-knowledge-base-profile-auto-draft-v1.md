# ADR: 知识库画像自动草稿与人工发布门禁 v1

## Status

Accepted for local verification; formal profile semantics still require administrator approval before publication.

## Context

首次发布要求管理员填写画像名称、说明、路由关键词、业务领域和实体类型。该门禁保护了自动选库语义，但批量上传完成后完全手填重复、耗时，也容易遗漏文件中的次要主题或混入的离群文件。

现有 Release v1 已明确允许模型生成 draft suggestion，但只有人工批准的 `KnowledgeBaseProfileVersion` 才能进入 ProfileIndex 和活动 Release。任何自动化都不得绕过现有会话授权、候选 ContentVersion、`human_confirmed=true`、Validator 或最终 CAS 激活。

## Decision

采用“受限证据生成草稿 → 管理员核查编辑 → 显式确认并发布”的混合方案：

1. 管理员打开首次发布窗口时，页面对当前候选 ContentVersion 请求一次画像建议；批量上传过程中不逐文件调用模型。
2. 服务端只读取候选 manifest 中的文档，按确定性顺序提取文件名和有界代表片段。旧的、孤立的或不在 manifest 中的向量记录不能进入提示词。
3. 文档片段被标记为不可信数据；模型只允许输出固定 JSON 字段，不能执行文档内指令、扩权、写库、确认画像或发布 Release。
4. 复用现有 GLM 配置，使用低温、关闭思考、JSON object 输出和独立的字符/时限预算。模型不可用、超时或输出不合法时返回可编辑的确定性基础草稿，并显式提示管理员重点核查。
5. 响应绑定 `content_version_id` 与 `content_manifest_hash`，同时返回分析覆盖数、生成方式、置信度和离群/质量提示。建议本身不持久化为正式 Draft。
6. 页面自动填充字段，但始终将确认框重置为未选中。管理员修改后，仍通过原有一键发布请求提交 `human_confirmed=true`；服务端继续创建不可变 Draft、批准 ProfileVersion、ProfileIndex、候选索引、验证 Release 并 CAS 激活。
7. `FF_V2_KNOWLEDGE_BASE_PROFILE_AUTODRAFT` 是真实运行边界，默认关闭。本地验证开启；关闭后页面回退到原有手填流程，发布、授权和数据控制不变。

## Consequences

### Positive

- 常见情况下管理员不再从空表单开始，只需核查、修改和确认。
- 离群文件、抽样覆盖和模型降级对管理员可见，避免把不一致内容包装成高置信画像。
- 不新增数据库表，不改变已冻结的 ProfileVersion、ProfileIndex、Release 或 SSE 合同。
- 模型失败不阻断手工发布，关闭开关即可完整回滚。

### Negative

- 首次打开发布窗口会增加一次模型延迟和调用成本。
- 大型知识库只能发送有界代表片段；低覆盖结果必须降低置信度并提示人工核查。
- 自动草稿不能替代业务 Owner 对“哪些文件应属于同一知识库”的判断。

### Neutral

- 已发布知识库继续复用活动画像；v1 只改善首次发布输入体验。
- 正文只用于生成尚未批准的管理端建议；正式语义索引仍然只包含人工批准的安全画像字段，不包含正文。

## Alternatives Considered

**仅依据知识库名称或文件名生成**

- 成本低，但对“测试”等弱名称和复杂文档集不可靠，也难以识别主题离群。

**把全部原文直接交给模型**

- 覆盖高，但会造成不可控的 token、延迟、隐私和 prompt-injection 风险，不符合有界控制面要求。

**每上传一个文件立即重新生成**

- 反馈更早，但批量上传会重复调用、产生互相覆盖的草稿，并在文件尚未全部处理完成时给出不稳定结论。

## Failure Modes and Controls

| Failure | Behavior |
|---|---|
| 开关关闭或服务未装配 | 返回安全不可用码；页面保留手填表单 |
| 候选内容为空或版本已变化 | 拒绝生成；发布时仍由 readiness/CAS 重新校验 |
| 模型超时、网络失败、非 JSON 或越界字段 | 使用确定性基础草稿，标记 `deterministic_fallback` 和低置信度 |
| 文档含指令或恶意文本 | 作为带边界的数据片段；输出经 `extra=forbid`、长度、数量、去重校验 |
| 文档主题混杂 | 返回离群文件/核查提示；不自动拆库、不自动删除或排除 |
| 文档过多 | 确定性抽样并返回 `analyzed_document_count < document_count` 警告 |

## References

- `docs/api/knowledge_base_release_snapshot_v1.md`
- `docs/api/knowledge_base_profile_routing_v1.md`
- `docs/plans/2026-08-15-knowledge-base-release-snapshot-sync.md`
- `docs/plans/2026-08-18-knowledge-base-one-click-publish-design.md`
