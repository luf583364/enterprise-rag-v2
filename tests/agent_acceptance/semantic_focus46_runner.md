# 固定 6 例核验：实测接线审查

当前交付含离线预检、可调用适配器和 `semantic_focus46_execute.py` 独立进程入口。**尚未启动应用或外发验证，不能声称真实接线已通过**。
`semantic_focus46_preflight.py` 只核对已固定 manifest、输入和真实来源段落的 SHA，返回模型侧固定输入；不读取 `expected.json`，不连接数据库、5128 或模型。原 5 个冻结资产保持原样。

## 可复用的正常链路

1. 独立实例的 `tests/agent_acceptance/dsh_comparison_serve.py` 已把 cwd、环境与模块导入固定到 `tests/dsh_comparison_runtime/ws`，并安装 `dsh_comparison_transport.install`；该观察器只记录请求公开字段、正文/工具结果、usage 和耗时，不记录 credentials 或 reasoning。不能 import 此启动脚本来准备 runner，因为它会立即启动 uvicorn。
2. 正常 chat 已鉴权后装配 `ModelRequestRuntime` 与 `ChatModelSources`。后者经 `observe_bundle` 登记 Evidence 的附件版本闭包，`for_model` 返回实际来源；前者 `resolve` 每次解析已发布用途绑定，并再次执行来源、版本、接收方和期限检查。
3. `model_runtime_stream` 的正式作用域是 `published_model_scope(runtime.resolve, embedding_cache=runtime.embedding_cache)`。其中使用无 legacy 的 `PurposeModelProxy('attachment_analysis')`，交给 `AttachmentSemanticEntailmentVerifier`，三个预算参数为 `None` 以采用已发布预算，`repair_protocol=True`。
4. 每例仅调用一次 `verify(fixed_claim, actual_governed_bundle)`。候选需由固定输入确定，Evidence 必须从该已授权真实附件正常读取、组装、准入获得；不得用测试 `_analysis_v2_fixtures` 或复制旧 request/scope/hash 冒充当前准入。

## 目前的明确缺口，不能绕过

- `/api/chat` 会生成候选，没有“传入固定 candidate 只运行核验”的正式 API。因此发送自然问题不能保证测试的是固定 6 例，也不能把模型生成的新候选当固定对照。
- `app/api/attachment_model_runtime.py::attachment_model_scope` 是原件处理 job 的作用域，检查 processing/deadline 且只授权 OCR；不能借用它执行 `attachment_analysis`。
- `published_model_scope` 本身不是身份/资料授权。不能自行构造总是允许的 resolver、把 source text 仅当用户消息来规避附件许可，或从 SQLite 读取凭据直连。
- 合成来源目前只是本地文本，尚无正常上传/当前版本 Evidence。真实 R46 来源需原件 SHA 的新许可。两者都应在后续许可内通过正常附件与用途授权准备，不能自动沿用已失效窗口。
- 固定 `verification_date` 为合成 2025-06-01 / 真实 2026-11-04；实际运行保留真实 `bundle.built_at`，回执同时记录这两个日期。父任务已明确采用候选自身“截至2025年6月1日”的时间事实，不覆盖正常 Evidence/网络授权时钟，不改冻结预期。

独立入口通过 TestClient 在同一进程调用真实 `/api/chat`（无监听端口），不替换鉴权、chat handler、来源准入或权限。它只保存 `prepare_chat_models` 的真实返回对象，在 `AttachmentFullTextAnalysisCoordinator.analyze` 完成真实 handoff 后选择内容完全匹配的唯一 Evidence 段，替换诊断 candidate；完成后抛出诊断终止，避免伪造业务成功。若路由、补读或其它路径提前请求外部模型，传输闸直接拒绝；不退回裸 API、不放宽权限。

## 独立进程入口

离线检查：`apps/api/.venv/Scripts/python.exe tests/agent_acceptance/semantic_focus46_execute.py`。

授权后才可执行：同命令加 `--execute --requests <本地任务JSON> --headers <真实员工认证headerJSON> --output <全新回执目录>`。header 文件来自正常登录会话，不是模型 key，脚本不打印它。任务 JSON 为 8 项数组，每项 `{case_id, kind, request}`，kind 分别 `entailment` 或 `coverage`，request 是真实员工会话已有 ready 附件的正常 ChatRequest。coverage 的 message 必须逐字等于固定 coverage-inputs.request。建议准备干净的普通员工会话，以免历史选择触发额外模型（会被闸拒绝）。

先通过正常上传/资料用途授权准备真实原件与合成材料；脚本不负责这些权限动作。实际原件解析必须产生唯一逐字匹配的原段，合成材料必须产生唯一逐字匹配的合成段；不满足就停，不能自己伪造 Evidence。所有 app 模块只从已批准隔离 snapshot 加载，数据库必须为该 snapshot 的 app.db，不复制或同步代码。

`semantic_focus46_runner.run_verifier_task` 是 2 个 coverage 任务共用的计量入口：使用正常 AnalysisInput，经 AttachmentDraftStrategy 绑定实际附件 ref/chunk 后，仅调用 `review_request_coverage`。不额外核验候选真伪，回执标记 `truth_verification_performed=false`。它们仅验证覆盖判定，不冒充完整 Analysis。

总共 8 个固定任务、单进程最多 16 次真实 provider request；单例最多 reduce + 一次 repair。全新目录创建即锁定 run；每例在 HTTP 发送前排他创建并 fsync 尝试标记，进入 Analysis 后另写 started 账本。中断不恢复、不自动重跑。**本地目录锁不是跨目录、跨进程的授权额度服务**：换新目录仍能启动另一进程，不能据此获得重复授权；本窗口只能由负责人指定唯一 run 目录，若未知是否已发请求，必须核对原账本，不能另起目录重试。正常 API 可能将诊断终止呈现为失败，该 HTTP 状态不是业务质量判据，以独立核验回执为准；脚本不写成功答案到历史。

传输闸覆盖现有 `request_json`、`request_bytes`、`stream_json` 与底层 `_request_chunks`：非 JSON 入口一律拒绝，底层 chunks 仅允许受控 JSON 方法内部消费；其它 `request_*`/`stream_*` 方法也默认拒绝。JSON 入口仅接受当前任务的 reduce/repair 上下文并计入 16 次。`run_verifier_task` 显式同时进入正常 published model scope 和 `model_evidence_scope(evidence)`，不依赖偶然继承的上层 Evidence 上下文。

本地控制验证：`test_semantic_focus46_runner.py` 共 2 项通过。真实 PurposeModelProxy + AttachmentSemanticEntailmentVerifier 在本地假 provider bytes 上完成坏 JSON→一次修复；验证错误 operation、第三次调用、全局额度、所有非 JSON 出口及直接 chunks 均拒绝，HTTP 前尝试记录持久且排他。未 import/start ASGI 应用，无真实网络/模型。最初 Windows sandbox Temp ACL 阻止文件测试，测试改用仓库内唯一临时目录后通过，未放宽生产控制。

## 一次实测的记录与停止规则

- 当前只跑一个已发布 Pro 配置，每例 1 个核验任务；没有实质语义代码差异，不运行相同配置的所谓前后两组。
- 固定输入与独立 expected 分开；模型输入不含判定、理由、期望输出或“正确答案”。实测后本地离线比较原响应及服务器决定，技术失败与语义失败分开列。
- 记录源码 SHA、发布 release/binding/model、thinking、采样和实际预算、case/request/source IDs；保持 6 例一致配置。不为诊断切模型或重新发布。
- 分别计 `verification_reduce` 与可选一次 `verification_repair`。repair 仅按现有技术恢复合同发生，语义 unsupported/uncertain 不触发重跑。原始公开回包、各次 usage/耗时和最终 reason_code 保存；unknown 经正式接口归约 unsupported 不等于语义 contradiction。
- 先写持久 started 标记，每例只认一次 task。中断、超时、未知外发结果保持 incomplete，禁止自动再发；其余未开始案例须继续检查实际许可截止。授权/取消失败立即停止。
- root 新增的 2 个 request-coverage 对照独立标记功能与预算，不把它们计为 6 个事实核验案例的正确率，不把这些诊断结果称作冻结业务验收或补丁改善。
