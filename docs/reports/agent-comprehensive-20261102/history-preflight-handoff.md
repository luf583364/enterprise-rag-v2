# 控制请求的历史预检修复

真实请求“先不要读取文件，不生成文件，也不要查询数据；只解释接下来怎样核对表格内容，简短说明即可。”返回 `QUERY_HISTORY_SELECTION_UNAVAILABLE`，Agent 模型调用数与工具调用数均为 0。另一个自包含的新版本导出请求也发生同样错误。

证据为 `evidence/dsh-comparison-controls-no-execute.json`、对应 state 和 `evidence/controls-no-execute-preflight-wire.json`（从独立实例 model-wire.jsonl 按该 run 精确提取）。历史预检实际发给 DeepSeek 的请求为 `max_tokens=128`，未使用 JSON 协议、未关闭 thinking。返回 `finish_reason=length`、空 content、reasoning_tokens=128。`requires_history` 因无合法分类结果而 fail closed；并非已证明用户需要读附件，也不能据此绕过来源权限。

最小修复在 `PublishedModelGenerator`：query_rewrite 用途已发布 `structured_output=True` 时，使用现有 JSON 完成协议。复用已有 DeepSeek JSON 协议禁 thinking、输出预算、完整响应与截断检查。generate/stream_generate 共用同一判定。`structured_output=None/False` 保留原文本兼容路径；没有将 query_rewrite 加入强制结构化用途集合，没有改变发布准入或原历史权限规则，也没有增加问句 regex。

受影响调用方包括同一 query_rewrite 用途的历史依赖判断、等待主体回复分类、上下文改写和 query plan；它们的 prompt 原本均请求 JSON。未修改 ChatModelSources 的来源闭包，也未扩大允许外发的历史。文档 `docs/api/model_access_v1.md` 补充可选 JSON 协议行为。

验证：`test_history_preflight_json_protocol.py` 先保存 2 个真实输入变体的受控截断失败（`history-preflight-before.xml`），再验证同样 128 token 预算下 JSON 成功、两次授权仍执行、文本兼容、截断拒绝和授权拒绝。修后该文件 5 项和 `test_model_access_generator.py` 63 项，共 68 项通过，见 `history-preflight-after.xml`。测试不访问真实模型或业务数据库。

独立实例需同步 `apps/api/app/infrastructure/llm/model_access_generator.py` 后按原授权重启其自有实例，复验只解释与自包含新版本请求；已通知主任务及 runtime_entry。真实复验结果另记录，不把受控测试当真实业务验收。

原有来源闭包回归 `test_chat_model_sources.py` 70 项通过，见 `history-preflight-sources.xml`；覆盖独立输入去除旧来源、依赖请求保留已撤销来源拒绝、当前用户预检隔离、不确定结果 fail closed、附件历史与来源绑定。此次没有为通过这些测试调整来源逻辑。
