# B02 / B04 附件续问与历史引用交接

更新：2026-10-27。子任务只改附件来源恢复、展示及定向回归；独立实例真实流程由主执行者整合。

## 原始证据与首次偏离

- 同轮 `READ-01.json` 首问成功；`READ-02.json` 刷新续问发送 `attachment_refs: []`，但服务端历史第一条用户消息仍保存原 att 引用。回答转向 KB 并返回 `KNOWLEDGE_BASE_ELIGIBILITY_EMPTY`；`READ-03.json` 同源失败，重新上传的 `READ-03-V2.json` 不能算原续问通过。
- `api/chat.py` 先构造无附件 QueryEnvelope，再 `ServerMemoryService.prepare` 读取唯一可信历史。没有把已选文件恢复到资源选择，`ChatModelSources` 因 envelope 无 refs 也没有附件绑定。首次偏离是服务器入口未接回可信资源，而非文件本身失效。
- `READ-03-V2.json` 流式 AnswerView、history 和 after_reload 均保留 4 条 citation 及相同 content_hash。刷新前逐条按钮存在，刷新后只有按文件聚合的 footer。`DeliveryNarrativeBlock.vue` 把逐条按钮限制为 `reportMode`，流式草稿传此模式，恢复后的附件渲染则传 `documentMode`，故逐条关系在展示时消失。
- 冻结 manifest 比较：`server_memory_service.py`、`query_envelope_service.py`、`dialogue.ts`、`messageStructuredResult.ts`、`AnswerViewRenderer.vue` 当前与冻结一致；本次编辑的 `api/chat.py` 和 `DeliveryNarrativeBlock.vue` 原 HEAD 与冻结一致，Git diff 仅为本次补丁。

## 修改

- `application/attachment_followup.py`：在 `PreparedServerMemory.history_messages` 上读取最近完成的附件答案引用，只恢复引用 ID，不获取正文、不开第二份记忆。依据文件指代、明确文件名或现有 `resolve_context` 的续问判定。只向前看最近主题，遇到无附件的最近答案不回找旧文件。显式 KB/document/source 选择、business/web/skill 路径、明确新话题/不使用附件指令均不覆盖；多文件的单数指代不擅自选一个。
- `api/chat.py`：在唯一 prepare 之后同步恢复 effective request 和 QueryEnvelope，启用原有 native attachment 路径。沿用 `AttachmentDeliveryAccess` 立即检查身份、授权版本、会话与原件 manifest；拒绝时释放已经开始的 turn lease。后续 model source 和外发检查不变；原请求摘要仍按客户端真实输入绑定幂等，不伪造历史消息。
- `DeliveryNarrativeBlock.vue`：documentMode 同样使用原 block/item citation_ids 展示逐条依据。保留 footer 按文件分组，不复制或重造 CitationItem。
- `docs/api/chat_attachments_v1.md`：说明当前 primary 恢复与旧 compatibility 路径边界、逐条引用恢复要求。

没有新开关、数据库列、第二个 model 调用、原始历史外发或前端自动重新附文件。复用现有 primary memory/full-text attachment 开关；加载需独立 API 实例使用新源码、前端刷新。共享服务未重启。

## 本地验证

- `AnswerViewRenderer.test.ts` + `DeliveryBlocks.test.ts`：42 项通过；新 SSR 回归恢复同文件不同 citation_id 的逐条按钮，保留全部 blocks/citations。
- 前端 vue-tsc 通过。
- `test_attachment_followup.py` + `test_attachment_analysis_reuse.py` 首批通过。SQLite reopen 的正式 API 函数集成验证不传 refs 的续问恢复同一附件；删除原件则 404、授权版本变化则 403，不执行生成并清理本轮 lease；每轮 begin_turn 只调用一次。
- `test_attachment_followup.py`、`test_attachment_analysis_reuse.py`、`test_server_memory_primary.py`、`test_chat_model_sources.py`、`test_attachment_delivery_access.py` 五文件相邻回归全部通过（exit 0）；覆盖历史不重复外发、外发源版本与权限，以及缓存/身份重新检查。最后补充 auto 模式和多文件分支后，`test_attachment_followup.py` **26 项通过**。仅有既有 Starlette TestClient 弃用提示。
- `git diff --check` 通过。

后端命令（cwd `apps/api`；Windows 临时目录沿用本轮独立 basetemp，自动审批已允许本地测试）：

```powershell
.venv/Scripts/python.exe -m pytest app/tests/test_attachment_followup.py app/tests/test_attachment_analysis_reuse.py app/tests/test_server_memory_primary.py app/tests/test_chat_model_sources.py app/tests/test_attachment_delivery_access.py -q --basetemp E:/TraeWorkStation/enterprise-rag-v2/tests/ca27/followup-unit-02 --tb=short
.venv/Scripts/python.exe -m pytest app/tests/test_attachment_followup.py -q -o addopts='' --basetemp E:/TraeWorkStation/enterprise-rag-v2/tests/ca27/followup-unit-03 --tb=short
```

## 真实验收仍待整合

- [ ] 新会话上传一次 → READ-01 → 刷新 → READ-02 → READ-03 → 修改要求，续问不能重新上传/重新选择文件。
- [ ] 新话题走其实际来源；明确 KB/document 选择不被上轮附件覆盖。多文件有歧义应保持澄清。
- [ ] READ-03 的每个发现打开原 citation_id/source_span；刷新前后正文、逐条按钮、打开的引用一致，无额外模型调用。
- [ ] 真实撤权/原件失效负例与历史接口身份隔离。

本地替身、SQLite/API 集成和 SSR 不等于真实模型/员工浏览器验收。未把 B02/B04 标为真实验收完成。回退仅撤销此处列出的恢复接线、helper 和展示补丁；保留其他任务成果。
