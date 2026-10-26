# 资料阅读单问题：真实答案与引用通过

本项在2026-10-25完成并关闭：同一195字节合成材料、同一问题“这份资料的负责人是谁？”，经正式员工登录和 `/api/chat` 返回 **“这份资料的负责人是张三”**，独立语义核验通过，刷新历史仍保留答案及来源。未重跑已通过表格流程，未重开已结项记录/五层快照模块。

## 明确原因及最小修复

旧请求 `77d1b882-fc98-4a95-9123-afb142d3a426` 未保存候选，不能伪造其原始 claim。零模型代码对照及真实组合测试确认：targeted 已准入 Evidence 是 `AttachmentRetrievedChunkSupportContentV1`，但 `AttachmentSemanticEntailmentVerifier` 只接受全文 `AttachmentChunkSupportContentV1`，因此在核验模型调用前直接返回 `ATTACHMENT_SEMANTIC_VERIFICATION_EVIDENCE_UNSUPPORTED`。targeted 测试原先把核验器整个替成永远通过的端口，未覆盖真实类型组合。`pre-fix-tests.xml` 保留真实组合正负两例失败。

另一个同型边界是多附件：targeted Evidence 的 subject_refs 是授权搜索全集，而一个 claim 只可引用实际命中的附件。不能把全集当成该 claim 的支持范围。

修复只有两个既有 Analysis 实现：

- `attachment_semantic_entailment_verifier.py` 显式接受已经准入的两种附件 Evidence 类型。targeted 类型先核对搜索全集等于原 `retrieval_scope_attachment_refs`，再以实际命中文件核对 claim scope；全文类型保持原范围规则。实体、时间、data_as_of、Evidence ID 等原校验保留。不是 duck typing，也不把召回命中升级为全文覆盖。
- `attachment_targeted_analysis.py` 在原 `reason_codes` 中保留逐 claim 的现有拒绝原因，避免只剩 `ANALYSIS_VERIFICATION_REFUSED`。不增加正文日志、公共 DTO、SSE 字段或管理员导出白名单。

`old-verifier-actual-candidate-replay.json` 将本轮真实候选/真实 Evidence 输入不可变 `a479edac…` 快照中的旧校验器，0模型再次得到同一类型拒绝。它是本轮实际候选的旧代码重放，不冒充旧请求已丢失候选的恢复。冻结目录未修改。

## 实际请求与逐层绑定

| 项目 | 实际结果 |
| --- | --- |
| 请求 | `53419f9e-d829-4c65-ab96-7a4cc94735f6` |
| 员工/会话 | `26dd0a53-b435-405b-91a4-62bd70ee2ecd` / `session-a165fac3-0a62-4b75-b53b-b445a9586b9e` |
| 正式问题 | 这份资料的负责人是谁？ |
| RoutePlan | `route-plan:2b7fbc55a5581c3383ddd81f` revision1，完整hash在 actual-handoff/analysis-input |
| 目标实例 / 类型 | `goal:6d1a0dd0126e0779476b0db4` / `knowledge.attachment_targeted_question`；既有 primary ingress 验证类型和实例，Analysis消费原directive |
| 来源 | `att_e11b4f7cbf6e4e7ca1e22a6256bbf7ed`，`reading-synthetic.txt`，195字节；SHA256 `9226716b165fbf979ae560aecd997500de9eb75e8f9b6fc5a9b06751bf1a368c`，原件不变 |
| 片段/版本 | `file | chars:0-65`；原始source hash、manifest、chunk/index/universe hash、ScopeGrant均在 actual-analysis-input，未使用历史或模型自报版本 |
| 候选 | `attachment-targeted-claim-fedc6e20f2b83a3aaea7bc41`，这份资料的负责人是张三 |
| Evidence | `evidence-01df82eb63abaa972d1e1faf`，hash `7b6f6bbb252a5b979f2f91df1f8205b95848a81e6e6d9ba7afec57c24ff83f5e` |
| 核验 | `ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED`；无 rejected claim |
| Delivery | complete，AnswerViewModel ready；Citation `citation-16de421a0f0c6d53a14d9313` 精确绑定上述Evidence/附件/片段，preview与实际原文一致 |
| 限制 | 页面和历史保留“仅覆盖与问题相关的召回片段，不代表全文审查”；不以该问题证明全文阅读 |

引用位于既有正式 `structured_result.answer_view_model.citations`，与页面“查看1项依据”一致。旧兼容 `message.citations=[]` 不作为正式引用丢失，也不再增加第二次映射。实际浏览器文本、SSE、消息历史均在 `browser.json`，刷新截图 `refreshed-page.png` 已目检正确答案；原两条失败仍可见，未覆盖历史。

`actual-handoff.json → actual-analysis-input.json → actual-candidates.json → actual-verification.json → actual-disposition.json` 是本次合成任务的实际调用捕获，均由独立实例包装既有真实方法取得，没有替换结果或模型。`verification.json` 保存对应 hash、身份和统计，`actual-spans.json` / `actual-queries.json` 保存现有 Trace/记录中过滤出的同一request。生产正文日志和诊断导出未扩展。

## 运行、模型及检查范围

- 独立 API5197 / 前端5198；使用既有合成验收库的一致性副本 `artifacts/r3-reading-20261025`，未修改旧验收库、共享5100/5173或共享DB。正式身份、会话、上传来源所有权和现有授权检查保留。旧已过期外发许可未复用，以既有控制面取得同一来源/版本、`attachment_analysis`用途的精确新许可。
- 仍使用批准发布 `b208a92474084ae497554a70959c4958` activation6，GLM-5.1；没有新模型或放宽超时。实际3个成功 completion span：query_understanding 11155ms，targeted生成5016ms，独立核验4641ms。embedding实际1次、687ms。provider HTTP调用数未逐次独立插桩，保留未知，不用 span 数代替。bootstrap的 model_calls=0 仅指启动准备，不代表本任务0模型。
- 1次正式聊天提交、0个Office Agent任务、61个 `/api` 请求/53个已响应，含登录/轮询/历史；不是61个模型请求。不计为新上传全流程或表格浏览器验收。
- 使用错误的旧辅助 browser.json 的首次准备在模型前拒绝，没有 `/api/chat` 提交；实际改用已冻结 `browser-submission.json` 后仅执行上述一次。原准备失败位于 `artifacts/r3-reading-20261025/browser/`，未覆盖。
- 沙箱localhost返回WinError10013，因此初次socket“free”不作为端口证据；受控提升只核对独立进程并启动5197/5198。旧5205/5206未停止。原沙箱长测试在40项后受本地环境阻塞，停止后重新在独立临时目录运行，未把中断算通过。
- 本次最终定向批次 **54 passed / 0 failed / 0 skipped**，见 `targeted-tests-final.xml`：真实targeted校验器正/负、错误claim source、foreign Evidence、检索全集漂移，及全文Analysis/Delivery、targeted primary相邻回归。旧2条复现失败保留，不与54累计；未重跑无关全仓测试。Ruff F通过。
- 两个自有独立进程在浏览器结束后经原工具会话Ctrl-C停止；不把launcher的exit1写成业务失败或正常退出码0，不用本次停止证明共享排空。源码SHA在 verification.json；最终行为和证据对应本次工作区修复，不沿用旧冻结摘要证明新代码。

## 保留边界

复合阅读singleton限制未扩展：不得丢弃问题、走旧链或新增多目标合同来宣称通过。没有新增字段schema、自由摘要或业务计算。共享是否加载本修复、生产发布及真实业务恢复未执行，仍按各自维护许可处理。

本次解决的是精准阅读证据类型与核验器接线不一致；负责人能否独立解释原因尚未确认，不作为门槛。后续仅在相关代码变化或具体可复现回归时重开本单问题验收。
