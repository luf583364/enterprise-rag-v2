# 附件固定模板、逐条建议核验与幂等复用验证

日期：2026-09-10。范围：本次附件总结功能修改；没有运行全量回归。

## 已完成

- `BC-ATTACHMENT-REC-GROUP-001`：修复 HR 多条建议共用一个核验结果、所有同 Evidence finding 自动成为前提而连带删除的模式。现在每条建议单独核验、单独绑定实际事实前提；拒绝一条不连带删除其他通过条目。
- 固定 `attachment-document.v2` typed 内容模板：结论、文件概览、核心发现、行动建议；主题编号、嵌套条目、独立备注、原位材料表、受众建议分组；提示/限制/状态置后。模型提案不满足模板时使用既有有界 schema repair/显式失败，不静默回到旧自由排版。
- 同一已核验 artifact 在不同观察时间再次 Delivery，view ID/hash/完整 JSON 和文本相同；观察时刻仍检查 grant 有效期。
- 复用现有 SQLite 已完成会话消息保存结果和私有复用键，无数据库结构改动。相同请求复用后不调用模型、不新增消息对；重开数据库仍能复用。当前授权、附件所有权/存在性/manifest 版本、运行配置/模型、模板版本参与身份隔离。
- 底部“重新分析”走 `attachment_analysis_refresh=true`；完整原问题和附件列表随历史保存。同 correlation 的已完成刷新请求重试继续返回原结果，避免网络重试再次计费/生成。删除附件、跨用户/会话、权限版本变更不能误复用；瞬时失败不进入缓存。
- 复用携带原 Citation IDs 和 request lineage；当前请求单独审计。API 历史响应剔除内部复用键。

## 本地验证

后端 9 个受影响文件共 **108 项**定向测试通过；最后补充嵌套条目、原请求范围检查与瞬时失败缓存检查后，又复跑模板/复用相关 **22 项**，全部通过。

```powershell
# 工作目录 apps/api；仅上述模块
.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider -o addopts='' app/tests/test_attachment_analysis_reuse.py app/tests/test_attachment_document_template.py app/tests/test_attachment_semantic_analysis_strategy.py app/tests/test_attachment_full_text_analysis.py app/tests/test_attachment_semantic_entailment_verifier.py app/tests/test_delivery_planner_v1.py app/tests/test_answer_view_projector_v1.py app/tests/test_attachment_full_text_delivery.py app/tests/test_server_memory_primary.py
```

前端 6 个受影响文件共 **83 项**通过，含固定分组 SSR、refresh 参数传递、复用后的会话去重同步、原多附件请求重载与既有发送生命周期检查：

```powershell
# 工作目录 apps/web
npx vitest run src/components/delivery/AnswerViewRenderer.test.ts src/components/delivery/DeliveryBlocks.test.ts src/components/MessageBubble.test.ts src/stores/dialogue.business.test.ts src/api/business.test.ts src/views/DialogueView.lifecycle.test.ts
npx vue-tsc -b --pretty false
```

目标 Python 文件 Ruff、目标前端 ESLint、TypeScript 和目标 diff 空白检查通过。测试输出包含现有 FastAPI/Starlette httpx 弃用提示，不影响本次结果。

页面验证使用实际组件和合成五行表 fixture，运行 1440/1680/1920/390 四个宽度 × ready/partial 共 **8 场景**。四章节顺序、文本保留、表格不溢出、引用键盘焦点、提示后置均通过，无浏览器错误；并人工查看桌面截图。该样例含明确“测试假别/证明材料”标识，不是真实附件回答。

- 合成视图：`logs/attachment-fixed-template-20260910/synthetic-answer-view.json`
- 页面结果：`logs/attachment-fixed-template-20260910/visual-result.json`
- 截图：`logs/attachment-fixed-template-20260910/visual/ready-1440.png` 与 `ready-390.png`

## 真实模型复验：未通过

依照用户已有授权，使用 `考勤4.png` 的原 743 字解析文本，调用配置中的 GLM / glm-5.1。保持隔离 Evidence 元数据，不写生产聊天记录。

两次 proposal_map 请求均在约 **60.093 秒**超时，返回 `ATTACHMENT_SEMANTIC_PROPOSAL_PROVIDER_UNAVAILABLE`，没有获得模型提案，也没有进入建议核验。第二次诊断扩大总预算至 90 秒，提供商单次请求仍受配置中的 60 秒上限约束；扩大预算无帮助，生产路径已恢复原 60 秒预算。没有通过调大重试次数、跳过验证、换用未授权服务或填充硬编码内容伪造成功。

记录：`logs/attachment-fixed-template-20260910/summary.json`、`probe.py`。因此本报告只确认代码与本地受影响功能检查通过，**不声称真实 GLM 端到端验收已通过，也不承诺主动重新生成逐字相同**。

## 使用与回滚

本地 `.env`：`FF_V2_ATTACHMENT_DOCUMENT_TEMPLATE_V1=true`、`FF_V2_ATTACHMENT_ANALYSIS_REUSE_V1=true`。依赖现有附件全文分析、GLM、Delivery 及 primary 服务端会话模式；两份 YAML 和 `.env.example` 已同步，代码/示例安全默认 false。重启 API、刷新前端使装配和开关生效。旧历史无复用键，需要首次正常生成后才能进入复用；代码不会批量改写旧回答。

关闭 `FF_V2_ATTACHMENT_ANALYSIS_REUSE_V1` 恢复每次分析；关闭 `FF_V2_ATTACHMENT_DOCUMENT_TEMPLATE_V1` 恢复旧提案结构，重启 API 即生效，现有会话记录保留。

未提交/合并代码、未执行数据库迁移、未进行全量回归或阶段切换。规则与契约见 `docs/decisions/2026-09-10-attachment-fixed-template-and-reuse-v2.md`、`docs/api/attachment_document_template_v2.md`。
