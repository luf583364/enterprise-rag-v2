# 本轮真实历史接缝修复

## 证据与首次偏离

| 真实记录 | 观察 | 首次偏离 |
|---|---|---|
| `evidence/dsh-comparison-integrated-1-state.json` | 首轮 payload 选择 `att_2787a53a1cf64dc6a496eeea0f1e8ca6`，真实 `read_attachment` 成功且 sources 有 1 项；本轮最终 `AGENT_MODEL_CALL_LIMIT` 失败 | 附件选择已授权，回答失败没有撤销用户选择 |
| `evidence/dsh-comparison-integrated-2-state.json` | 同会话下一轮要求把上面的建议转为 Excel；入口没有新 attachment refs，sources 为 0、工具调用为 0，最终 `AGENT_ATTACHMENT_OUT_OF_SCOPE` | `inherited_attachment_refs` 原来只从已完成 assistant 的 citations 恢复；连续失败尾部最终走到首轮 user 时没有可跳回的 assistant，丢弃了服务端保存的上传选择 |
| `evidence/dsh-comparison-noexecute3-state.json` 及对应 `-model-wire.json`、`-history.json` | 用户明确不读、不生成、不查询，仅说明核对方法；0 工具，但回答继续说需要重传 | 共享 `requests_requirement_explanation` 原来要求解释对象包含“需求/理解”，没有识别一般处理方案。`ChatModelSources.select_history` 的现有 user-only 来源裁剪分支因此未执行，旧助手资源可用性断言仍进入历史 |

## 最小修复与控制边界

`attachment_followup.py` 先检查已经一次读取的历史快照所属 actor/session。只沿连续、同任务的 failed user 尾部查找服务器保存在 attachments block 的引用 ID；当前请求须有上下文承接或单文件明确指代。中间换话题、不承接、跨用户/会话、无 metadata 不恢复；新显式资源选择仍优先。不恢复失败 assistant 事实，不读取旧附件字节，也不扫描任意会话附件。返回 ID 仍由原 API 当前附件解析检查 ownership、会话、版本、撤权及缺失状态。

`intent_taxonomy.py` 在既有共同判断中，识别明确禁止读取/查询/执行且仅说明方案、方法、步骤、流程等的请求；单独禁止生成/导出不当作禁止查询，引用中的否定不作为执行禁令，并列肯定执行要求不降为普通解释。`goal_routing_service` 和 `ChatModelSources` 继续消费同一判断，没有独立 prompt 补丁。前者保持普通回答，后者使用原有 user-only 历史和对应来源闭包，用户条件保留、旧助手事实及其 provenance 一并移除；明确指向前面回答的解释/改写仍走原历史来源校验，撤权时不能绕过。

附件自动继承也复用该共同判断，避免“这份文件先不要读取，只说明步骤”因文件指代而重新继承文件。这是恢复既有只解释语义与授权边界，没有新增配置或权限扩大。

## 验证与交接

- 修前证据 `history-seams-before.xml`：19 项中 11 失败，覆盖首轮失败附件继承、三种仅说明方案的 user-only 来源闭包、可用/不可用业务能力下的路由。
- 第一轮修后 `history-seams-after.xml`：3 个受影响测试文件共 143 项通过。含 failed-first 刷新后附件恢复、缺失 404、撤权 403、一次共享读取；明确解释/改写前面回答仍保留原来源并受撤权约束。
- 最后添加的共享说明判断接入附件路径，单独再检查 `test_attachment_followup.py`，36 项通过，见 `history-seams-final-attachment.xml`。它替代前次同文件 35 项记录：当前 144 个不同测试通过，不将重复执行累计成新增覆盖。

生产同步仅两文件：`apps/api/app/application/attachment_followup.py`、`apps/api/app/domain/query_routing/intent_taxonomy.py`。`ChatModelSources` 现有来源闭包分支无需新增实现。测试文件为 `test_attachment_followup.py`、`test_chat_model_sources.py`、`test_routing_intent_handoff_regression.py`。

上述测试不代替新真实三轮/只解释的用户结果验收；真实回归由 runtime 执行。本次没有调用额外真实模型，没有改共享服务或 Git 状态。
