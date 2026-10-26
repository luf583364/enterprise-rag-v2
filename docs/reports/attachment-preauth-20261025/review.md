# 附件模型企业预授权：独立复核

日期：2026-10-25。范围：本轮网络策略、真实来源解析、可用性投影、登录准备及附件许可便利路径；没有修改业务实现。共享进程未操作，业务文件未外发。

## 已核对

- 企业策略只替换适用附件的精确文件许可依据。真实身份/用途授权、会话绑定、模型发布与接收方版本、来源闭包、凭据检测、预算、审计及发送前再次校验仍执行。
- `policy.py::attachment_preauthorization` 不是单凭 `original:` 前缀放行：要求无父来源、当前可读/范围/血缘事实和 SHA256 版本。生产事实来自 `network_source_service.py::source_authorizations`，由原件目录、所属用户/会话、字节和派生 manifest 重建；会话来源入口不能提供伪造的 attachment 类型。
- 多父来源逐一检查。允许的附件不能洗白混入的数据库/知识库父来源；摘要/历史沿父来源检查。
- `_attachment_policy_hint` 只投影当前可用 cloud 方法中实际接收方与规则用途的交集；未匹配规则、空规则、默认关闭均不会产生附件批准。配置是进程加载快照，不是浏览器或热读取 `.env` 的永久许可。
- 新审计摘要与原决定处于同一数据库事务，失败不会外发。审计记录策略匹配也可能伴随最终拒绝，应同时阅读决定结果，不能将匹配记录当最终放行。
- 前端预热按身份版本/会话/绑定版本去重；退出清空，旧异步结果须通过请求序号、身份和键校验；失败不能缓存成已就绪。切换会话/绑定或显式刷新重新请求。预热从不读取文件或调用模型。
- 用途接线核对：普通附件全文 `attachment_analysis`，Office/试跑生成 `answer`，图片识别 `ocr`；历史相关上下文进入 `query_understanding/query_rewrite/question_decompose`，定向附件检索通过 PurposeEmbeddingProxy 使用 `embedding`。因此七种用途必须各自匹配真实接收方；没有增加 web_search/document_rerank/业务规划用途。

## 独立验证证据

测试文件：`apps/api/app/tests/test_attachment_preauth_acceptance.py`。

| 保存批次 | 实际结果 | 覆盖及边界 |
| --- | --- | --- |
| `independent-after.xml` | 16 个 node ID 通过 | 临时 SQLite、真实原件/派生解析、真实授权服务和 GovernedHttpClient；DNS与HTTPS连接替换为捕获假传输，无真实云端接收 |
| `independent-time.xml` | 新增 1 个 node ID 通过 | 固定时钟推进20分钟，身份仍有效、当前call预算有效、无grant时允许；同一时刻call deadline到期拒绝。没有延长实际任务预算 |
| `independent-audit.xml` | 新增 1 个 node ID 通过 | 新附件来源审计摘要写入失败，实际传输捕获为空 |

第一批独立验证包含：无 grant 管理权限员工对原件/派生附件成功；关闭策略、范围/profile/接收方/用途错配、模型权限撤销、伪造原件引用、原件篡改/撤销、范围外、明显凭据均拒绝且零捕获发送；登录准备后在DNS阶段撤销权限，第二次发送前校验仍阻止；混入数据库父来源不放行。

`independent-initial.xml` 的16个 setup errors 是初次沙箱外运行沿用不可写 TEMP 导致；不是产品语义失败。此前沙箱内 TestClient 卡在 Windows asyncio socketpair 的 accept，已定位并停止自身测试进程。改为任务专用 TEMP 后，经自动审批仅在沙箱外运行隔离测试，得到上述通过证据。纯时间测试在沙箱内通过。

## 请求和耗时证据

`independent-after.xml` 的 `synthetic_authorization_measurement` 保存原始样本。每个条件连续8次授权，非模型调用：

| 模式 | grant查询 | SQL SELECT | 来源检查 | 身份检查 | 中位耗时 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 原精确许可 | 8 | 112 | 8 | 8 | 16.105 ms |
| 企业预授权 | 0 | 104 | 8 | 8 | 16.517 ms |

可证明每次省去一次适用来源的 grant 查询，来源和身份检查没有省略；不能证明后端整体更快，本组企业策略中位数略高。前端API请求计数另见前端测试结果，不拼成一次浏览器全流程。模型耗时、文件解析耗时、上传速度均未测量。

## 保留边界及待核对项

- 本独立验证没有普通 `/dialogue` HTTP 从上传到最终产物全链路、员工浏览器完整流程、真实云模型、真实Office产物或真实业务验收证据。假的HTTPS捕获不能替代这些验收。
- 历史会话投影问题已发现并修复：原 availability 当前发布投影可能与历史会话 pinned release 接收方不同。现在有绑定会话时复用现有 `models.recipients` 收件集合摘要，与会话已披露摘要比较；不一致、非cloud或解析失败则不给预授权提示，未绑定登录准备不受影响。独立复核了最小补丁；后端保存 `backend-bound-hint-red.xml` 的真实失败复现及 `backend-bound-hint-green.xml` 四项关联回归，测试通过实际发布变更接收路径制造差异，并检查旧会话拒绝、零发送。此修复不替换历史绑定、不扩大权限、不修改旧methods投影。
- 浏览器准备结果没有服务端策略变更主动推送；提示可能过时，实际发送必须以服务器当前检查为准。改变 `.env` 后旧进程不自动加载，所有进程未更新前不能宣称新策略全面生效。
- 撤销单文件许可不撤销独立企业策略；关闭新开关也不撤销仍有效的旧精确许可。紧急阻断应使用现有接收方/连接禁用；已发送内容不能撤回。
- 本轮审查未操作共享服务、重启、发布、数据库迁移或提交。只记录局部可复核证据，不将测试数量等同真实交付正确性。

## 后续实际故障：无正文传输诊断补丁

为定位当前附件分析失败，在 `infrastructure/governed_http.py` 的现有传输错误出口增加安全日志：固定阶段 `dns/connect/send/headers/body/prepare/decode`、调用至失败耗时毫秒、已收到响应字节数、原错误码与HTTP状态。connect包含TCP/TLS，headers表示等待/检查响应头，body表示响应体读取。只在失败时记录，不打印地址、请求/响应正文、文件名、凭据、原始异常或 traceback。已有 JsonFormatter 的 request_id 字段用于关联。

`application/model_request_runtime.py` 仅在未注入客户端时创建带本次 request_id 的 GovernedHttpClient，并供三个适配器分支复用；注入客户端保持不变。原异常类型/code/http_status、总超时、字节预算、权限复核、重试和DTO不变。已核对生成/嵌入/OCR/重排/连接试跑、技能包导入和AIHOT读取调用方：它们继续消费原错误语义，非模型运行时调用无绑定request_id时日志该字段为null，不伪造相关性。

隔离证据分批保存：

- `http-diagnostics.xml`：15个新增无网络用例通过，模拟5个阶段的 TimeoutError/OSError、部分响应体后的失败、JSON/SSE解码错误、HTTP 429、SSE截断及发送前两次授权拒绝；验证唯一错误日志、固定250ms、准确响应字节数、request_id以及无私密文本。
- `http-diagnostics-compat.xml`：68个现有无网络定向用例通过。选择governed_http与model_access_generator中的假传输/地址/预算/授权/流式兼容用例，明确排除其本地socket服务器测试，未运行全仓。
- `http-diagnostics-runtime.xml`：1个合成模型发布/ASGI/临时SQLite接线用例通过；确认默认客户端携带当前request_id、注入fake未替换，模型调用次数为0。

本补丁提供失败定位证据，本身不证明当前真实云端附件任务恢复成功；真实复现及共享加载由主任务分别记录。没有修改策略、预算或配置，也没有调用外部网络、重启服务。
