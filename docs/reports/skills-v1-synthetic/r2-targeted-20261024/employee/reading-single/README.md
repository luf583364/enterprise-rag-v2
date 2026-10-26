# 单问题阅读：绑定缺陷已修，业务回答仍未通过

标准问题为“这份资料的负责人是谁？”，标准答案为 **张三**。实际输入是本目录 verification.json 所绑定的 195 字节合成 TXT，包含明确负责人、未定日期、未提供预算和未形成决定的讨论建议。旧 verification.json 的 expected_business_answer 因记录脚本编码错误显示为 `??`；不覆盖原证据，正确标准答案已在本文件及 reverification/verification.json 用 UTF-8 / Unicode 转义记录。

原请求 `9ffa3e69-7b72-400c-8849-34dbc40dba7f` 在目标指令校验被拒绝。真实 AnalysisDirectiveService 使用 goal_id；三个目标阅读消费者错误地与 goal_type 比较，测试却手写了相同错误的字段值。离线复现见 directive-offline-reproduction.json。

修复遵守原五层合同：primary ingress 检查唯一 targeted goal_type、当前 goal_id、directive hash、RoutePlan 版本及 subject；下游读取已绑定 handoff，检查 grounded_answer 和唯一 goal_ref，保留原 Evidence 类型、ScopeGrant、requested-universe 与版本绑定。下游不凭实例 ID 推断任务类型，没有新增路由字段、优先级、权限或 SSE 事件。真实 builder 正例、foreign ID/type、handoff hash/plan 反例及 full-text 邻接共 29 项通过。测试和源码 SHA256 见 reverification/。

仅授权重启独立 5205 后，在同员工、同会话、同附件上进行一次受补丁影响复验；原精确许可过期，按既有机制新建同对象、同 attachment_analysis 用途许可，没有借用旧许可或 Office answer 许可。原请求失败无重新分析按钮，因此新复验是在真实登录浏览器中提交正式 `/api/chat` 请求，并读取、刷新真实页面历史；**不计为第二条新上传浏览器流程**。

新请求 `77d1b882-fc98-4a95-9123-afb142d3a426` 于 2026-10-24 16:01:20Z 开始，18.265 秒后受控拒绝。真实路由及附件检索已越过原缺陷：query_understanding 9.859 秒，检索 1.796 秒，attachment_analysis 5.953 秒；embedding trace 明确记录 1 次 provider call、733ms。两个 model.completion span 是调用观测，不等于独立插桩的 HTTP 次数，后者未记录。

最终原因是 `ATTACHMENT_TARGETED_PRIMARY_ANALYSIS_NOT_DELIVERABLE / ANALYSIS_VERIFICATION_REFUSED`。目前证据未保留内部 rejected claim 的具体依据，原因 **unknown**，不能猜测为负责人错误、超时、授权不足或语义模型误拒。下一步最小检查是复用正式 Analysis 失败记录通道保留候选与逐 claim 拒绝原因，再决定是否需要新的受影响请求；本轮不增加模型调用。

实际答案为受控拒绝，无负责人业务回答、无引用、无交付产物；原文件 hash 未变，旧失败请求保留，新拒绝在刷新历史后仍一致。单问题阅读业务验收仍未通过，复合字段问题的 MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE 也未解决。

复验准备脚本首次误读 network_binding.binding_revision，正式 API 409 network_context_required 在模型前拒绝；已保留 preflight-network-field-error.json，修正为既有 revision 并增加整数检查。之后仅提交上述一次模型请求。新复验采集 57 个 `/api/` 请求、50 个响应，含登录和历史；不能将这些请求数或审计数当模型次数。Office Agent 任务数为 0。

实际进程：5205 PID 25128，启动 15:56:30.613949Z，加载本补丁后完成新请求；5206 PID 11468。共享 5173 仍 PID 10820；共享 5100 当前 PID 24460、启动 15:34:26.845080Z，已不同于早先快照，本代理未重启它，不能声称其加载了本补丁。各进程证据见 reverification/runtime-processes.json。

没有修改共享数据库、发布技能、切换流量或恢复真实业务验收。生产源码与本次验收脚本已冻结，不再修改。负责人对本缺陷的独立判断能力未确认；交接重点是区分任务类型与任务实例 ID，并用真实指令构造器的输出验证绑定。
