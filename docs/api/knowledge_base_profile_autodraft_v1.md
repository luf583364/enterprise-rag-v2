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

## 发布前的文档主题建议

发布窗口通过 `POST /api/admin/knowledge-base-operations/kb/{kb_id}/topic-suggestions?offset=0` 读取候选文件的主题建议。此操作复用画像草稿及文档主题开关、候选索引请求和知识库发布授权。每页最多分析 20 份已启用的文件，响应含候选内容版本、清单哈希、绑定到文档修订的 `document_topics` 和下一页 `next_offset`。只使用与候选修订精确匹配的片段，未变化的文件可取自已核验的当前索引。模型调用沿用已发布的 `knowledge_base_profile` 用途，在外发前逐份校验当前文档授权并留审计记录。

新上传或替换的修订缺少匹配的索引片段时，主题建议复用本地切片预览，从校验过的候选原件提取少量摘录。此步骤跳过 OCR 服务、向量写入与表格映射。需要 OCR 且尚无可用片段的文件可手动填写主题。

主题建议先逐份检查模型授权。缺少外发许可的文档 ID 通过可选的 `unapproved_document_ids` 返回，其摘录不进入模型请求。已获授权的文档仍按原批次生成建议，发送前继续复核实际请求及其来源许可。

建议可清空或修改，仅由管理员点击确认发布后随既有 `document_topics` 保存。候选清单变化时丢弃旧建议，识别失败时可按当前编辑结果继续发布。通过关闭画像草稿开关可关闭自动建议，已有审核主题继续随其 Release 使用。
