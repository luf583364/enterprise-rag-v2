# 附件缓存审计与全量失败修复记录

日期：2026-09-11。

## 已复现的实际问题

附件分析复用入口在缓存命中时直接调用 `observability_sink.record_audit()`。`NullSink.record_audit()` 不写入记录，但正常返回，因此可以在没有新访问审计的情况下重放旧的附件正文、视图和引用。这是审计控制接线遗漏（P1），不是单纯测试夹具变化。

复现依据：原 `test_attachment_analysis_reuse.py::test_api_reuses_after_restart_refreshes_on_demand_and_rechecks_ownership` 使用 NullSink，测试中的两次成功复用实际通过；只有后续撤销附件时，新交付权限 guard 因无法记录拒绝审计返回 403，才使旧的 404 断言失败。拒绝路径已要求审计，成功缓存路径遗漏了同一要求。

## 修复

`apps/api/app/api/chat.py` 在重放前复用现有 `require_audit_sink()` 并同步记录新访问审计。空接收器或写入异常统一返回 `audit_persistence_unavailable`，不返回缓存内容，也不改走重新生成或其他来源。成功复用日志后移到审计写入成功后。

保留全部现有身份、会话所有权、授权修订、附件 manifest 指纹及重放开始时的复核。审计仍记录新 request_id，并以 query_id 指向原回答请求、source_version 指向复用键；不改变旧 AnswerView、Evidence 或 Citation ID。

新增两个故障变体：NullSink 和审计写入抛错。两者必须拒绝缓存访问，且分析调用次数、已有消息对和会话修订不增加。正常复用同时断言审计中的原请求、复用键和新请求身份。

## 同批全量失败的分类

| 失败 | 原因 | 处理 |
|---|---|---|
| 附件重启复用及撤附件测试 | fixture 仍用 NullSink，撤附件时无法保存拒绝审计；同时暴露上述成功路径遗漏 | 正常 fixture 使用 RecordingAuditSink，检查拒绝审计；新增两个真正审计失败变体 |
| nullable findings label 四例 | 旧断言期待无序 `-`，当前附件连续阅读合同已使用编号；正文、标题与引用未丢失 | 期望改为 `1.`，保留全 DTO 校验及不可变性检查；既有模板测试独立验证跨块连续 `4.` / `5.` |
| full-text ingress 兼容性测试 | SimpleNamespace 缺少附件 manifest store 和当前身份读取接口，未满足新最终访问 guard | 补齐拥有者/会话/附件引用一致的邻层 fake，执行真实 manifest resolver；继续断言不读截断预览、不走旧 ingress |

未调整授权规则，没有关闭新增 guard，也没有修改冻结评估目录。知识 Analysis 的 Goal 问句绑定不受本次修改影响。

## 验证

初次定向复现：指定 6 个失败均可复现（另 7 个 nullable summary/建议标题检查通过）。修复后运行 `test_attachment_analysis_reuse.py`（13）、`test_attachment_compatibility_text.py`（11）、`test_chat_ingress_compatibility.py`（7）、`test_attachment_delivery_access.py`（30）四个相关文件，**61 项全部通过，进程退出码 0**。上述变更文件 Ruff 检查通过。此处未重跑全量，也未访问真实模型或写入真实授权数据。
