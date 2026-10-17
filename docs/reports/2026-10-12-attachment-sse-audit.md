# 附件分析与 SSE 输出排查

## 用户报告与已确认事实

- 上传文件分析再次失败；用户怀疑 OCR 模型失效，同时希望实现 SSE 流式输出。
- 私有附件原件任务 `attjob_7abbc1aafd3e4e6ca553485ae0617081` 为 ready，error_code=null。原件上传成功不能证明分析阶段 OCR 成功。
- 请求 `e4d745b5-1954-4ab4-8ea0-7d599c501899` 在路由返回 `MULTI_GOAL_CANDIDATE_INVALID`，安全诊断为 `goal_candidates:extra_forbidden`；execution_invoked=false、retrieval_invoked=false，尚未调用本次 OCR。
- 现有 `CHAT_RESPONSE_MODE=auto`，前端发送 stream=true；SSE 初始 start 立即发送。多目标知识路径先完整核验再短时间内发出全部文本；部分附件分支仅发出一条完整 compatibility_text。前端已消费增量，但不能保证多分片到达且在完成前获得逐步绘制机会。

## 本次边界

两个子代理分别处理附件路由契约与 SSE 交付。保持原严格解析、需求覆盖、资料范围/许可、引用与事实验证；不修改 VPN/节点，不发送未经核验的模型候选。真实 OCR 验证优先使用新合成图片，不擅自续签私有附件许可。

## 后续验证记录

1. 附件子代理补齐共同 V2 理解提示的嵌套字段允许列表；新增安全字段路径诊断，未知字段名和模型正文仍不进入普通日志。165 项相关后端/冻结评估回归通过，不放松 parser 或变更 DTO。
2. SSE 子代理复用正文分片规则到唯一传输出口，所有附件/知识/回放均可无损拼接；关闭和取消显式关闭上游。前端跨 reader.read 累积真实正文，在至少 64 字符或完成事件前给浏览器绘制机会；没有 typing timer、随机延迟或未核验草稿。后端相关 47 项、前端相关 77 项通过，类型检查和生产构建通过。
3. 普通聊天请求 `5891db28-bbe0-4ec7-b0cc-d9fd97674e77` 成功：10 个独立实时正文增量，9 个 streaming 状态中间绘制。普通聊天模型的真实 streaming 正常。
4. 新合成图片 `ocr-sse-synthetic-20261012.png` 原件 job `attjob_51488aa4028d4f1eb563dcd1adc05b66` ready，无错误；完整分析请求 `c9bf1dc6-68c9-4a72-8753-82bd80da3839` 经 `DELIVERY_PLAN_READY` 成功，用时 34172 ms。准确识别 A=17、B=25、合计=42，正式 AnswerView 保留一条附件来源引用。证明当前图片解析/分析链可用，不能以此声称所有私有文件都已复测。
5. 首次附件观测收到 21 个正文事件，但客户端旧依赖/HMR 与逐 read 计数缺口仍使一次绘制合批；前端计数改为跨读取累计，并整页重新加载。复用已核验合成结果请求 `946f4bb6-9ef6-4944-8fb5-1045af5fbcca` 的真实观测：正文在一个 2001-byte read 中到达；前端分别在 streaming 状态绘制 67、141、177 字符，最终 complete。增量呈现已验证，未重复 OCR 云端调用。
6. `enterprise_rag_v2_readonly` MCP 调用成功，读取七个知识库及 `pdf` 的入库任务；此会话开放的工具不包含聊天临时附件或 SSE，所以连接成功不能替代流式显示验收。没有执行 MCP 写操作。

## 生效与回退

本次为既有路径的契约提示/传输/渲染修复，无新运行能力、字段或开关。API 已重启加载共同提示与分片；前端已重新加载。回退共同理解提示、SSE 分片及前端绘制适配后重启/重新加载即可，原权限、用途许可、事实核验和 Citation ID 不变。先以合成图片验证完整链路，随后按所有者明确授权复测私有附件。

## 所有者授权的私有附件复测

所有者随后明确批准“允许续签并自动复测”。核对 `att_25b05c77bbaf479dabca4a2d616a6893` 的当前版本和内容 hash 与批准对象一致，并保持原 `glm-current` 接收方及 revision=1。仅续签 `ocr`、`attachment_analysis` 两项用途至 2026-10-12 11:42:45（本地时间），不扩充其他用途。自动在原会话重发原问题，不要求用户再次手动发送。

首次续签后的操作遇到 PowerShell `System.OutOfMemoryException`，API 进程也停止。环境恢复后的请求 `42678f8a-57d7-43b8-bdd7-5062385afea2` 已进入附件分析，但许可窗口已耗尽，返回 `ATTACHMENT_SOURCE_EGRESS_DENIED`；不能将此归因为 OCR 模型失效。随后通过 Windows 桌面 shell 启动现有 `start-dev.ps1`，readyz 恢复；未更改 VPN、节点或出网安全检查。尚未证明 Windows 内存异常的根因或整体长期稳定性。

沿用同一授权范围重新签发 15 分钟许可至 12:07:04（本地时间），在同一客户端操作中立即提交原问题。请求 `75014ef5-979f-4927-88a6-4d4a2fd88a83` 完成真实私有附件分析：75172 ms、delivery_status=complete、正文 1261 字符，正式 AnswerView 保留一条附件引用。视图状态 partial，原因 `DELIVERY_ANALYSIS_LIMITATIONS_PRESENT`：`ANALYSIS_CANDIDATE_CLAIMS_REJECTED`，系统移除了缺少证据支持或不满足证据约束的候选内容。这是有明确限制的已交付结果，不能声称全部候选内容已核验或准确率达标。普通日志及本报告不包含私有考勤正文。

最终整合后端路由/附件/SSE回归：94 passed（27.03 秒）；不将与子代理的重叠测试数量相加。
