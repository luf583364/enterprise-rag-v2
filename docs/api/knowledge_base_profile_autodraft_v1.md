# Knowledge Base Profile Auto-draft v1

## Endpoint

`GET /api/admin/knowledge-base-operations/kb/{kb_id}/profile-suggestion`

该管理端只读操作复用当前认证身份和知识库操作授权。它只为尚无活动 Release、且存在非空候选 ContentVersion 的知识库生成可编辑建议，不创建 Draft/ProfileVersion，不构建索引，不激活 Release。

## Response

Schema：`knowledge-base-profile-suggestion.v1`

- `kb_id`
- `content_version_id`
- `content_manifest_hash`
- `name`
- `description`
- `routing_terms`
- `business_domains`
- `entity_types`
- `generation_method`: `model | deterministic_fallback`
- `confidence`: `high | medium | low`
- `document_count`
- `analyzed_document_count`
- `evidence_documents`: 参与模型片段分析的 manifest 文档名称
- `warnings`: 面向管理员的有界核查提示
- `outlier_documents`: 模型识别的疑似离群 manifest 文档名称；只作提示，不改变候选内容

数组字段均排序去重并有数量/单项长度上限。响应不含正文、物理路径、collection、backend ref、向量、凭证、ACL 或模型原始载荷。

## Trust and publication boundary

- 文档文本是不可信输入，不能改变提示词目标或触发工具/操作。
- 模型只输出建议，不能把 `human_confirmed` 设为真。
- 页面每次应用新建议都必须清除已有人工确认。
- 正式发布仍使用 `POST .../publish` 的既有 `first_release_profile.human_confirmed=true`、服务端授权、Validator 和 CAS 门禁。
- 建议绑定候选 content/manifest；页面只有在建议的 `content_version_id + content_manifest_hash` 与最新 readiness 的 `candidate_content_version_id + candidate_content_manifest_hash` 完全一致时才允许继续核查。
- `POST .../publish` 必须回传 readiness 给出的 `expected_content_version_id + expected_content_manifest_hash`。服务端在创建任何索引/Profile/Release 产物前重读候选，并在进入构建前再次校验；任一漂移返回 workflow conflict，不能发布“看过旧文件、实际发新文件”的画像。

## Rollback

设置 `FF_V2_KNOWLEDGE_BASE_PROFILE_AUTODRAFT=false` 并重启 API。页面会显示原有空白手填表单；已发布画像、Release、检索和授权不受影响。
