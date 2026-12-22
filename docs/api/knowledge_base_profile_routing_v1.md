# Knowledge Base Profile Routing v1

## 目的

本合同定义知识库语义自动选库所使用的安全画像文档和只读搜索边界。画像索引只帮助 Query Routing 在调用方已经获得授权的知识库子集中排序候选，不读取知识库正文，也不产生或扩大授权。

本阶段只提供构建、不可变 artifact 和搜索能力；运行时接线、Feature Flag 和自动选库策略属于后续 Batch。

## 发布权威

`KnowledgeBaseProfileIndexBuilder -> ProfileIndexArtifactPublisher` 是唯一发布路径：

1. Builder 按请求中的 `(kb_id, profile_version_id)` 精确读取版本。
2. 只有现有 `KnowledgeBaseProfileVersion` 才代表人工批准；draft 或其他对象一律拒绝为 `PROFILE_VERSION_NOT_APPROVED`。
3. Builder 从批准版本生成安全画像文档和 canonical JSON 文本。
4. Builder 使用注入的 provider 生成 embedding，并把安全文档与向量一次性提交给 Publisher。
5. Publisher 校验文档与批准版本完全对应，写入不可变 artifact，再由 Builder 持久化 ready ProfileIndexVersion。

SemanticIndex 没有 publish 方法，不能建立第二条发布路径。历史上只包含 member/hash 的 v1 artifact 仍可供 Release 校验，但不能被当作语义索引打开。

### 首次发布的候选来源绑定（2026-10-27 修复）

已发布库重建画像索引仍从当前 active Release 解析 ProfileVersion/ContentVersion。首次发布尚无 active Release，`publish_pending_content` 在人工确认 ProfileVersion 后，将已核对的候选内容通过内部 `ProfileIndexFirstReleaseSource`（`profile-index-first-release-source.v1`）交给同一个 factory：kb/profile ID、profile hash、content ID/manifest hash、expected row version。此对象不是 HTTP 请求字段，也不能由客户端指定；只允许一个精确 member，并要求 KB head 仍为空。不得从“最新内容”或全局索引猜测来源。

factory 在构造时核对该绑定，在实际 Embedding 外发与持久化前继续核对空 head/row version、批准画像 hash、ready 内容 manifest、活跃 document/revision/hash、当前账号/登录状态、`knowledge.release.manage` 及联网时的 `network.external_model.use`、逐原件版本/目标/Embedding 用途许可。任何变化拒绝；后续文档索引、Release 校验和乐观锁激活流程不变。未传内部绑定的直接 build-profile-index 请求仍要求已有 active Release，不为任意草稿开放首发捷径。无需新增开关、API/SSE 或数据库迁移，复用现有发布流水线控制。

### 单库已批准画像更新（2026-12-16）

活动库普通重建仍要求原画像。仅当管理员在 `POST /api/admin/knowledge-base-operations/profile-indexes/build` 的 v2 请求中显式传入可选对象 `profile_update` 时，允许唯一一个 member 指定该库另一份人工批准的不可变 ProfileVersion。请求仍须包含 `model_access_snapshot_id` 与 `network_mode`。沿用原功能开关、会话、管理能力、冻结模型、构建预算和审计。

对象必含 `expected_active_release_id`、`expected_row_version`、`expected_content_version_id`、`expected_content_manifest_hash`。服务端只从活动发布读取内容，四项用于比对，漂移时拒绝构建。禁止混用首次发布绑定、多库、草稿或不带受控模型工厂的旧构建器。实际发送及写入前重新核对活动发布完整清单哈希、行版本、目标画像哈希、现行文档修订、授权与逐原件外发许可。资料删除或授权变化仍阻断发布。

构建索引不会切换活动发布。只更新画像时，调用方在 `releases/build` 中沿用原内容、文档索引和表格事实索引，绑定新画像和新画像索引，经验证后按原活动指针、行版本执行 `activate`。失败时保留原发布。已激活后的回退使用原 `rollback` 流程重新验证上一发布。停用更新时不传 `profile_update`，无需数据库迁移。

## 安全画像文档

Schema：`knowledge-base-profile-routing-document.v1`

唯一允许的逻辑字段为：

- `kb_id`
- `profile_version_id`
- `profile_hash`
- `name`
- `description`
- `routing_terms`
- `business_domains`
- `entity_types`

`schema_version` 只是合同标识。模型采用 `extra=forbid`，因此 `status/disabled`、`enabled`、`content`、ACL、prompt、sample questions、language、document types、readiness、priority、collection、backend ref、数据库 URL 和凭证等载荷均会被拒绝。

当前不新增“启用/禁用”画像状态。批准事实只来自既有 `KnowledgeBaseProfileVersion`；如果以后需要新的状态字段，必须先冻结字段语义和迁移合同。

## Canonical 文本

Canonical 文本是上述安全字段（不含 `schema_version`）按键排序、UTF-8、无多余空白的 JSON。它是普通数据序列化，不带 system/user role、指令前缀或提示词模板。即使批准后的描述本身看起来像指令，也只作为 JSON 字符串值参与 embedding。

向量维度必须一致，分量必须是有限数值。artifact 绑定 provider 的 `embedding_fingerprint`；查询 provider 指纹不一致时拒绝搜索，不跨模型比较向量。

## 不可变语义 Artifact

Schema：`knowledge-base-profile-semantic-index-artifact.v1`

Artifact 包含：

- 逻辑 `profile_index_version_id`
- `embedding_fingerprint`
- member 数量与 `(kb_id, profile_version_id, profile_hash)` 绑定
- 每个 member 对应的安全画像文档和 embedding
- 覆盖上述全部内容的 `artifact_hash`

语义 artifact 中每个 `kb_id` 必须且只能绑定一个 `profile_version_id`。Builder 和 Publisher 都会拒绝同一 KB 的重复画像成员，防止旧画像与新画像同时占用 Top 1–3；这一限制不改变历史 member-only artifact 的 inspection 兼容性。

Artifact 不包含知识库正文、ACL、prompt、物理 collection、backend ref、数据库 URL 或凭证。物理文件路径仅存在于服务端 inspection receipt 的 `backend_ref`，不进入领域 ProfileIndexVersion、匹配结果或公开 DTO。

## 搜索协议

```python
class KnowledgeBaseProfileSemanticIndex(Protocol):
    def search(
        self,
        *,
        profile_index_version_id: str,
        query: str,
        allowed_kb_ids: tuple[str, ...],
        top_k: int,
    ) -> tuple[KnowledgeBaseProfileMatch, ...]: ...
```

规则：

1. 调用方必须传入已绑定的逻辑 `profile_index_version_id`；实现不能猜测或扫描全局 active ProfileIndex。
2. `allowed_kb_ids` 是硬上限。实现打开指定 artifact 后先过滤允许集合，再生成查询 embedding 和计算相似度。
3. 空允许集合直接返回空结果，不调用 embedding provider。
4. `top_k` 只能是 1–3；返回数量不会超过允许集合中的可用 member 数。
5. 排序按 cosine similarity 降序，再按 `kb_id`、`profile_version_id` 做确定性 tie-break。
6. 返回的 `KnowledgeBaseProfileMatch` 只包含安全画像字段和 `similarity_score`；必须满足 `result.kb_ids <= allowed_kb_ids`。

### 自动选库的多牌号范围收窄（2026-12-16）

在未显式选择资源时，若精确快照候选覆盖完整授权候选集合，单次提问出现至少两个不同牌号，只有一个正分候选的人工批准词同时精确覆盖全部牌号与独立主题词，且没有其他库批准词命中，选择器可仅保留该库。语义索引及其排序规则不变。候选未覆盖全部可选库、多行目标、显式跨库、排除条件和型号边界不符时不用该规则。旧有的语义筛选和唯一批准词保留机制继续适用。该选择不会给文档增加主题证明或阅读权限。

2026-12-22 核对顺序。文件系统索引在同一次查询中校验全部授权快照及画像版本，先对照完整排序核实唯一性，再限制可选择范围。原 `top_k` 以外的命中只能否定唯一性，不能成为新的入选项。`search_snapshot` 和最终选库仍最多返回三项。仅提供截断结果的旧适配器没有全量证明时沿用普通排序。

## 稳定失败语义

- `PROFILE_SEMANTIC_QUERY_INVALID`
- `PROFILE_SEMANTIC_TOP_K_INVALID`
- `PROFILE_SEMANTIC_ALLOWLIST_INVALID`
- `PROFILE_SEMANTIC_INDEX_INCOMPATIBLE`
- `PROFILE_SEMANTIC_INDEX_UNAVAILABLE`

错误不携带 artifact 路径、provider payload、profile 内容或其他内部引用。artifact 缺失、格式漂移、历史 member-only artifact、provider 异常均 fail closed，不回退到全局 KB 扫描。
