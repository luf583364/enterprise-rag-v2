# 候选知识库索引绑定冻结 Embedding 快照

状态：`IMPLEMENTED_AND_ACTIVATED`（Owner 于 2026-09-18 批准候选文档按本文边界外发并批准激活）

## 问题

模型配置草稿 revision 15 已冻结为快照
`a1bdf5a83214469483db5041080c558a`，其中 `embedding-3` 的向量空间指纹为
`model-access-embedding.v1:59dd0fb4298644b25c2b42d611aeee83035cf396297c7fe10af4b3f807153da7`。
普通、结构化、OCR、Embedding 和搜索探针均已通过。

2026-09-18 使用正式激活服务提交当前 5 个已发布知识库后，readiness 门禁返回
`MODEL_INDEX_INCOMPATIBLE`。激活前后活动模型版本均为
`892d5f432975458e9716373926f35cd4`，activation revision 均为 `3`，因此没有发生误切流。

当前候选索引构建器只使用启动配置中的旧指纹 `zhipu:embedding-3`。虽然构建器已经支持
冻结快照绑定、真实向量指纹核验和 artifact 记录，但容器没有注入冻结快照、快照解析器或
后台文档模型 scope。`knowledge_base_model_task_scope.py` 也明确说明，候选文档外发授权合同尚未接入。

## 建议决策

增加一个最小的“按冻结快照重建候选索引”管理路径，复用现有知识库发布流程、网络控制面、
模型运行时和 readiness 门禁，不增加第二条检索或回答链。

1. 候选索引构建请求增加服务端校验的 `model_access_snapshot_id` 和 `network_mode`。客户端不提交
   指纹、模型地址、密钥或来源 hash。
2. 服务端只接受已冻结、已通过用途探针且包含唯一 `embedding` 绑定的快照，并从快照构造
   `PublishedEmbeddingProvider`。
3. 每个候选文档调用只允许 manifest 中固定的
   `kb_id/document_id/revision_id/content_hash`。调用前重新验证：
   - 当前交互式管理员会话仍有效；
   - 具备 `knowledge.release.manage` 和 `network.external_model.use`；
   - 知识库、内容版本、manifest 和 revision 未变化；
   - 存在精确匹配 `document + source version/hash + embedding destination/revision + embedding purpose`
     的活动外发许可；
   - 冻结快照、目的地、凭据 revision 和授权 revision 未漂移。
4. 后台任务使用独立、受信任且可审计的任务上下文，不伪装成聊天会话，也不读取 active release
   来代替候选 content version。
5. 构建完成后继续使用现有 artifact、真实向量指纹和 snapshot binding 校验。任一文档失败时，
   候选版本标记失败，活动模型版本和活动知识库版本保持不变。
6. 首次切换在维护窗口执行：先为 5 个知识库构建并验证候选索引和 release；停止接收新请求后，
   切换知识库 release，再激活模型快照；任一步失败即把已切换知识库回滚到原 release，且不启动
   新流量。完成后重启服务并单点验证 T03、普通知识问答和向量检索。

## 明确不采用

- 不修改旧向量行或 artifact 的指纹来伪造兼容。
- 不用旧 GLM 环境配置代替冻结快照调用。
- 不跳过逐文档外发许可、来源版本、权限或审计检查。
- 不把候选索引任务挂到任意聊天会话以借用其网络上下文。
- 不在模型激活后继续让线上知识库指向旧向量空间。

## 最小改动面

- 知识库管理合同与服务：候选索引构建请求携带快照引用；服务端解析并固定快照。
- 网络控制面：增加候选文档后台任务上下文和精确来源授权解析。
- 容器接线：按请求构造绑定冻结快照的候选索引 builder/model scope。
- 测试：许可缺失、来源/目的地/快照漂移、artifact 真实绑定、readiness 激活、失败保持旧指针，
  以及 T03 跨模块回归。

## Owner 决策点

是否批准候选文档在满足上述“精确文档版本 + 精确 Embedding 接收方 + embedding 用途”的活动
外发许可后，由后台索引任务发送给已冻结的 `embedding-3` 服务。批准只覆盖候选索引构建，
不扩大知识库读取权、聊天范围、其他模型用途或其他接收方。

Owner 已批准该边界。实现和首次切换仍必须通过本文列出的逐文档许可、快照绑定、readiness、
失败回滚及单点回归门禁。

## 首次激活结果

2026-09-18 完成 5 个活动知识库的候选重建与切换，随后将冻结快照
`a1bdf5a83214469483db5041080c558a` 激活为 revision 4。第一次尝试因连接测试有效期届满而在模型
CAS 前失败，已自动恢复全部旧 KB 指针；激活服务补充最终探针后第二次切换成功。重启后的活动
Release、不可变 document-index artifact、Embedding 指纹与快照一致；T03 新产物保持 19 行与
19 个行引用，OCR 活动产物包含 `published_glm_ocr` 解析结果。验证只运行受影响单点测试，没有运行
全量回归。

## 2026-09-21 运行修正

复核发现首次切换只重建了 document index，既有知识库仍复用了旧 fingerprint 的 ProfileIndex；因此普通知识问答会在语义选库阶段拒绝混用两个向量空间。运行时现对语义选库不可用执行显式、可观测的已授权候选 fanout 降级，继续使用当前 document index 检索；Release 校验同时禁止 document index 与 ProfileIndex fingerprint 不一致的新版本进入 ready。禁止直接改写旧 artifact fingerprint 伪造兼容。

2026-09-21 已从冻结快照 `101ef13da0684092ac7970e078338ddd` 受控重建并激活 5 个知识库的 ProfileIndex；活动索引 `profile-index-75230824601e434ab78b8a505b0d5d66` 使用指纹 `model-access-embedding.v1:59dd0fb4298644b25c2b42d611aeee83035cf396297c7fe10af4b3f807153da7`。在线语义选库直接采用该不可变索引的余弦排名，不再把候选 Profile 发送给 `knowledge_base_rerank` 聊天模型。后者缺少独立的 Profile 来源谱系合同和精确外发许可，继续调用会在治理层以 `source_lineage_unresolved` 正确拒绝；移出主链同时减少一次外部模型等待。文档级重排仍保留在 Execution 检索能力内。
