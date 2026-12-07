# Integrated37：受影响 R2 失败，未执行 R3，已撤销许可并停止独立 API

新授权窗口仅限原文件、最多两个业务请求，固定截止北京时间 15:11:30，业务硬停止 15:10:30。本轮复用 35 已验收首答，在既有会话保留全部历史，采用与 36 相同的自然回指澄清请求；不是从头三轮或原 R2 原话的同版本验收。仅实际发送 R2 一次（1/2），未启动 R3，没有新文件。模型配置沿用已发布的临时 Pro 配置，本轮没有探针或发布。

自有 API 实际加载 PID 为 43440，health 为 200，resolver、bounded_chat_agent、verifier 的实际导入路径与批准快照 hash 一致。R2 用时 25.209 秒，三个主调用、零核验调用，共 29,504 tokens（输入 28,629，输出 875，reasoning 0）。实际依次读取附件、两次尝试修改旧 35 R2 表；参数校验失败后达到 `AGENT_MODEL_CALL_LIMIT`。没有 analysis draft、实际工作簿或下载，不能用候选行或旧表作为本轮交付。

实际模型输入已出现 Transformation 上下文，服务器保留历史为 5 个消息，而 36 为 39 个；本轮没有 query_rewrite HTTP 调用。但旧 35 R2 的两行基表仍被选择，且没有走到结构化分析提交，因此这只证明回指识别路径已改变，不能证明完整文件链修复成功。完整输入、SSE、状态、模型安全传输、成本和历史均保留在 `evidence/dsh-comparison-integrated37-2-*`；具体 run 为 `8963e788dfcb1fea484ab491abef16874852f4f08657f5ba55075bb0cfabb56c`。

清理结果：本轮两个原件许可已 REVOKED，旧四个许可仍 REVOKED，临时资料管理角色 absent；历史读取为 200，11 个既有下载的 hash 均一致，旧 19 文件 mtime 不变，没有 pending run。已停止且确认 PID 43440 不存在；5198 和共享服务未变。活动模型配置仍为 `ee0117a1d5844551a7aec37b25b109d4`、activation36，原语义草稿 revision62 保留，原 Flash 正常回退仍待处理。本次授权明确要求失败后停止独立实例，不再重试旧探针。

证据：[实载证明](evidence/dsh-comparison-integrated37-loaded-proof.json)、[业务额度记录](evidence/dsh-comparison-integrated37-batch-ledger.json)、[清理与下载证明](evidence/dsh-comparison-integrated37-final-cleanup-proof.json)。本批次结束，原任务未整体完成；没有自动追加请求或恢复服务。

## 失败后的本地工具反馈修复（未实载、未外发复测）

真实首次参数错误只报告新列类型数量，模型随后只修数量，仍用编辑工具重建完整清单。为使原剩余主调用能根据操作目的选取合法工具，仅在 `bounded_chat_agent.py` 的 `observe_tool` 补充参数失败上下文：复用已声明的编辑工具 description；合法编辑可修参继续，新建或重建清单应提交独立核验候选。原 Pydantic 诊断全文保留；自有 `invalid_parameters` JSON 仍可完整解析，原 `status/error/side_effects` 不变，只增 `tool_contract/next_action`。原消息 ID、tool_call_id、status 和其它协议字段通过仅更新 content 保留。候选修订专用模式不追加相反指令；权限、版本、取消和期限异常没有新增捕获或恢复。未自动修 JSON 或参数，未增加主调用、时间或来源范围。

此项反馈补丁完成时唯一生产文件 SHA256 为 `0d9792514b8a42dfba40c373054836c88c35e89c842c8aca77c7633e1f80e3d3`。最初离线测试使用 37 两组实际坏参数和实际基表，证明原错误仍拒绝、基表与输入不变；替身按反馈选择第三次提交，只证明原图可达，不证明真实模型会选对或产物质量。另覆盖合法编辑继续同工具、原生 checkpoint 恢复、JSON 回包兼容及非参数失败边界。该版本相关四测试文件共 100 项通过、0 失败/错误/跳过；1 项已知根环境开关断言未选择。以 [该版 XML](evidence/generated-tool-feedback-37-json-final.xml) 为准，不与早期重叠批次累加；早期环境收集错误和测试观察时机修正记录保留。

移交时，`test_generated_table_tool_feedback.py` 已改为独立合成夹具：两行四列的基表、请求五行、五个类型对应四个新列，以及仅修数量后仍重复旧列的形状；没有用户原文、实际附件标识或 reports 文件依赖。它是同类失败形状回归，不是与原参数逐值等价。该九用例通过记录为 [匿名夹具 XML](evidence/generated-tool-feedback-37-portable.xml)。真实参数与基表的只读回放另保留在 [原值回放证明](evidence/generated-tool-feedback-37-original-replay.json)，包含原证据 hash、拒绝诊断和输入/基表不变证明；原始模型传输及状态未修改。此次可移交性收尾没有修改生产文件，父任务后续生产整合版本另行记录。

独立实例仍停止，快照仍是 37 实载版本；没有加载此本地补丁。若需要回退本地补丁，仅撤销本次 observe_tool 的附加上下文段，不改变原参数校验、工具实现或数据控制。整体文件任务尚未通过真实验收。

## 授权前的停机准备记录（原样保留）

本次仅备份并同步 `apps/api/app/domain/context/resolver.py` 到独立快照，离线 Python 导入路径确认位于 `tests/dsh_comparison_runtime/ws`，SHA256 为 `83de40ed764029ad1844ee3eba11c69f2e4f51f13512aaf52cad072889185942`。这不是服务实载证明；自有5128仍停止，原PID40892在操作前后均不存在，未启动、重启或联网。

同步前逐一核对原实载清单对应快照文件，未见漂移。根目录与快照的 bounded_chat_agent 仍为 `c764d163…`，verifier仍为 `908ac74d…`；只复制了批准的resolver文件。

控制状态完全保持：活动模型配置仍为 `ee0117a1d5844551a7aec37b25b109d4`、activation36，因原正常回退门禁失败而待回退；草稿为已恢复原语义的revision62。四条本轮资料许可均REVOKED，临时管理角色不存在，`.env`、草稿及安全模型传输记录摘要前后相同。没有模型、探针、发布、角色或许可操作，5198和共享服务不变。

代码回退仅需把 `tests/dsh_comparison_runtime/code-rollback/integrated37/apps/api/app/domain/context/resolver.py` 恢复至快照同路径并核对source-manifest中的before_sha256；继续保持API停止，不改变活动配置或权限。尚未执行该代码回退。

父任务提供的本地验证为closure18项通过（含真实36问法与35上下文、rewriter spy=0）及相邻100项通过，另有1项已知根环境断言未改；不累加为独立覆盖，也不当作真实文件交付成功。后续拟在新的明确授权和固定时限内，仅复用35已验收首答进行原件R2/R3至多各一次，明确回指对象及跨版本复用；不再执行合成首测。当前没有新资料许可，未执行该计划。

证据：[单文件清单与回退](evidence/dsh-comparison-integrated37-source-manifest.json)、[停机与离线导入证明](evidence/dsh-comparison-integrated37-stopped-proof.json)。原任务尚未整体完成，真实文件链仍待合法复测。
