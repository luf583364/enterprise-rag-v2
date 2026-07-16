# 产品知识元数据与绑定迁移指南

日期：2026-07-15
适用范围：第二阶段“产品实体与 RAG 证据联动”

## 1. 安全默认值

- `answer_strategy.enrichment.enabled` 默认必须为 `false`。
- `apps/api/config/product_knowledge_bindings.example.yaml` 保持空注册表，不附带任何客户产品语义。
- 未配置、未启用、歧义或无法精确命中的产品，不进行全知识库兜底检索。
- 当前 LF_CESHI 验证快照的产品字段为空，不能用它验收真实产品联动。

## 2. 数据库迁移

Alembic `20260715_0006` 为 `ingestion_jobs` 增加非空 JSON 列
`knowledge_metadata_json`，历史任务默认回填 `{}`。对于只包含聊天表、没有
`ingestion_jobs` 的极简旧库，迁移安全跳过该列，不创建伪造的摄取表。

在 `apps/api` 执行：

```powershell
.venv/Scripts/python.exe -m alembic upgrade head
```

## 3. 产品绑定注册表

从示例复制一个客户专属、不会提交密钥的 YAML 文件：

```yaml
products:
  - product_master_id: product-resin-a
    source_product_ids: [P300]
    canonical_name: Resin A
    aliases: [树脂A]
    product_series: resin
    kb_id: kb-products
    status: enabled
    version: owner-approved-v1
```

只有业主确认后才能把状态改为 `enabled`。标准名、别名和源 ID 在不同产品间不能碰撞。
应用配置通过 `analytics.product_knowledge_bindings_path` 指向该文件。

## 4. 产品文档上传元数据

上传或替换产品文档时，表单字段 `knowledge_metadata_json` 传入 JSON：

```json
{
  "product_master_id": "product-resin-a",
  "document_type": "product_manual",
  "effective_date": "2026-01-01",
  "document_version": "v1.0",
  "source_department": "产品管理部",
  "document_validity_status": "active",
  "confidentiality_level": "internal"
}
```

`event_date` 与 `effective_date` 至少有一个。替换时未显式传新元数据则保留原值；重处理也必须透传原元数据。每个派生 chunk 都携带相同的产品主 ID、有效状态和保密等级。

## 5. 启用顺序

1. 确认业务数据源中的产品字段及源 ID。
2. 由业主确认产品主 ID、别名、知识库、版本和状态。
3. 上传带完整元数据的产品资料并重建派生索引。
4. 用检索测试确认只命中同一 `product_master_id` 且文档为 `active`。
5. 运行 `scripts/stage2_acceptance.py`。
6. 在客户隔离环境开启 enrichment flag，再做真实产品题库验收。

任一步未通过时保持关闭态；不得通过模糊匹配、取消 metadata filter 或拼接知识文字到核心数据结论来绕过。
