# Analysis Shadow 索引 Provenance 修复设计

## 目标与边界

真实 `knowledge_search` 已能返回答案、Citation 和持久化 Evidence，但
Execution/Evidence Shadow 在 `SourceProvenance.index_version` 中固定写入
`None`。默认 Evidence Provenance Policy 要求 `document_support` 必须绑定
真实索引版本，因此所有检索结果都会在 Admission 阶段被拒收，Analysis
只能得到空 Bundle。本修复只补齐既有索引版本的传播，不改变 Admission
规则、Analysis 策略、现网答案、Citation、SSE、RBAC 或 ScopeGrant。

采用“检索时一次性解析索引绑定”的方案：`RetrievalPlanner` 从组合根注入
的 resolver 得到同一次查询实际使用的 collection 与 active index ID，
查询该 collection，并把 index ID 写入请求内 `EvidencePack`。Legacy KB
没有 active version 时仍返回 `index_version=None`，继续失败关闭，禁止把
`kb_default`、`legacy`、release ID 或 collection 名伪装成索引版本。

## 数据流与失败语义

```text
IndexVersionRegistry(active row)
        ↓ one resolved binding
RetrievalPlanner(collection + index_id)
        ↓
EvidencePack.index_version
        ↓ same already-authorized result
LegacyCapabilityProjector
        ↓
CanonicalCapabilityProjection.index_version
        ↓
SourceProvenance.index_version
        ↓
Evidence Admission → Bundle → Analysis Shadow
```

活动版本与当前 embedding fingerprint 不兼容时，沿用现有
`EmbeddingFingerprintMismatch` 并在检索前失败。无 active version 时不
降级伪造 Provenance；现网 Legacy 检索仍从 `kb_default` 工作，但 Governed
Evidence 保持拒收。Shadow 仍不查询索引注册表，也不触发第二次检索。

## 验收

- active index：检索结果携带真实 `index_id`，Admission 接收文档 Evidence；
- legacy index：检索结果无版本，Admission 按既有规则拒收；
- Analysis Shadow：至少生成一个 verified Claim 和 Snapshot；
- 现网答案、Citation、SSE、数据访问次数与记忆读取次数不变；
- 先在小型 `kb1` 重建并验证，激活属于单独 Owner Gate，不在本代码补丁中执行。
