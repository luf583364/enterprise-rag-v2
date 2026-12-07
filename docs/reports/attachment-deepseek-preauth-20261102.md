# DeepSeek 附件企业预授权配置

批准依据：负责人于 2026-11-02 明确要求“帮我重新调整一下附件预授权的问题，设置deepseek也可外发”。批准引用为 `owner-deepseek-attachment-egress-20261102`。

沿用现有附件预授权机制，在根 `.env` 的 `ATTACHMENT_MODEL_PREAUTH_RULES` 中增加 `attachment-deepseek-20261102`，保留原智谱规则；同步 `apps/api/config/application.local.yaml`。示例配置保持关闭、空规则，不将本地批准复制给其他环境。

- 接收方：`deepseek-official`，版本 `1`，与发布 `e3578b4a24df420c88859b92e95814ca` 的 DeepSeek 连接一致。
- workspace：`organization-default`；data profile：`data-profile.sha256:3bad2e745340d7f6abb6829abfab17e2cd1b0263ccda901f9afbab6a3de6bebc`。
- 用途：`answer / attachment_analysis / query_rewrite / query_understanding / question_decompose`。覆盖附件办公回答、分析及相关问题理解，不向 DeepSeek 扩展 OCR 或 embedding 用途。
- 开关 `FF_V2_ATTACHMENT_MODEL_PREAUTH_V1=true` 保持原值。仅当前可读且来源验证通过的对话附件适用；知识库、数据库、其他接收方的授权不变。

验证：既有 `test_attachment_model_preauthorization.py`、`test_attachment_preauth_acceptance.py` 定向回归通过。另使用实际 Settings 解析根 `.env`，核对本地 YAML 镜像一致；5 项用途均匹配 DeepSeek 政策，OCR、embedding、其他接收方、接收方版本变化及跨 profile 均不匹配。未调用真实云模型、未发送业务附件。

生效状态：后续 2026-11-02 14:20 请求 `724f82c3-3b94-4810-a818-51304c2a7163` 的审计已记录 `attachment_policy / attachment_policy_sources / attachment_policy_destination` 且结果均为 `egress_allowed`，证明运行服务已使用附件预授权；本任务未执行服务重启。该请求随后在模型结果阶段失败，不能将许可通过等同于附件分析成功，详见下述记录。

## 14:20 附件分析结果为空

同一请求的文件读取工具成功，终态为 Analysis 拒绝：`ATTACHMENT_SEMANTIC_PROPOSAL_RESPONSE_INCOMPLETE`。`PublishedModelGenerator.complete` 使用非流式 JSON 请求；这条路径将空白正文归为 `MODEL_STREAM_INCOMPLETE`。原响应正文及 finish_reason 未保留，不能断言是网络断流，也不能断言思考预算耗尽是该次请求唯一原因。

核对 [DeepSeek 官方协议](https://api-docs.deepseek.com/api/create-chat-completion/)：当前 V4 模型未指定 thinking 时默认启用；JSON 模式也可能返回空白。本地共享协议函数此前未处理 DeepSeek 的结构化请求，附件候选预算为 4096 tokens。修复为：仅 `deepseek-flash / deepseek-v4-pro` 的 JSON 模式设置 `thinking.type=disabled`，保留原预算及普通聊天行为；结构化响应先识别 `finish_reason=length`，再判断空正文，保持截断拒绝；附件公开提示区分响应不完整和输出上限。

验证：先复现 6 项参数遗漏/错误分类失败，修复后模型适配器、探针、附件失败跨层投影及语义核验定向测试共 199 项通过。未保存业务文件正文、未重发文件、未调用真实云模型。代码补丁尚待运行服务加载及原文件端到端复验，不宣称该次失败已在共享环境解决。回退仅撤销此处结构化协议分支、错误分类顺序及提示增量，不删除 DeepSeek 预授权。

回退：从 `.env` 和本地 YAML 的规则集合中仅删除 `attachment-deepseek-20261102`，重启 API；保留智谱规则及现有开关。关闭总开关会使所有接收方回到逐文件许可，不是本次增量的精确回退。
