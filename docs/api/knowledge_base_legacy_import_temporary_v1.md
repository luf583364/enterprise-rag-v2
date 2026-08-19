# 知识库历史文件临时导入 v1

这是一个可删除的管理端迁移入口，用于把旧版摄取任务已经验证过的原始文件导入 Release v1 的不可变内容版本。它不会构建索引、创建画像、生成 Release 或激活知识库。

## 接口

- `GET /api/admin/knowledge-base-operations/kb/{kb_id}/legacy-import/preview`
  - 只读预检。
  - 返回可导入文件数量、总字节数和服务端计划哈希。
  - 不返回原始路径、存储引用或物理索引信息。
- `POST /api/admin/knowledge-base-operations/kb/{kb_id}/legacy-import`
  - 请求体仅包含预检返回的 `expected_plan_hash`。
  - 写入前重新执行同一套预检；计划发生漂移则拒绝。

两个接口复用知识库管理操作的认证和 KB 级授权。生产接线仅在现有 Release pipeline 与 SQLite 持久化可用时存在。

## 完整性边界

预检和导入要求：

1. 知识库仍处于 legacy 状态，没有 active Release 或部分新版 lineage。
2. 每个旧任务均为 ready 且 enabled。
3. 每个任务都有合法 SHA-256，并且对应原始文件存在且内容哈希一致。
4. 原始目录不存在未登记文件、同 stem 歧义或集合漂移。
5. 导入前后再次核对计划哈希；数据库内容基线使用原子 CAS 写入。

导入成功后，页面会显示待发布文件。用户仍需在正式发布流程中确认画像、构建索引、验证 Release 并激活。

## 完成迁移后的删除清单

删除以下集中入口即可移除临时功能，不影响正常上传与发布：

1. `knowledge_base_releases.py` 中两个 `legacy-import` 路由。
2. `KnowledgeBaseOperationsService` 中 preview/import DTO、Protocol 和两个方法。
3. Container 中 `knowledge_base_legacy_import_service` 接线。
4. Web publishing API/types 与 `KnowledgeView` 中 `legacyImport*` 状态、按钮和交互。
5. 本文档及对应测试。

保留 `KnowledgeBaseBaselineService` 和 CLI；它们仍是离线恢复/迁移能力，不属于这个临时 UI 入口。
