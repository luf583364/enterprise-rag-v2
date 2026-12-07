# 原件上传按实际 OCR 需求授权

真实失败见 `evidence/dsh-comparison-integrated5-readgap-ui-ui-failure.json/png`：普通聊天页上传纯文本 DOCX，原件已保存，但页面显示“当前 OCR 接收服务不唯一”，没有提交聊天或调用模型。

首次偏离在 `DialogueView.processOriginalAttachment`：它在创建解析 job 前无条件申请 OCR grant。没有 OCR 接收服务时管理员被前端拦截；原逻辑非授权管理员反而直接进入后端。不能用文件扩展名证明是否需要 OCR，原件 DTO 也没有这种字段。

后端已有足够信号：解析器仅实际使用 OCR 才进入受控调用；该附件解析 scope 仅允许 OCR。`ChatAttachmentService` 将实际 `egress_source_denied` 转为 job 的 `ATTACHMENT_SOURCE_AUTHORIZATION_REQUIRED`。复用该错误码，不添加 DTO 或新授权分支。

本次只修改 `apps/web/src/views/DialogueView.vue`：

- 原件先创建 job、正常轮询；`pollAttachmentJob` 返回终态 job，既有忽略返回值的调用方兼容。
- 仅首次实际 failed 且错误码为上述来源授权错误、当前账号具备 `network.egress_grant.manage` 时，复用精确原件版本/hash/接收方/用途的 OCR 授权，再处理同一原件一次。每次处理动作最多两个 job，不自动重复第三次。
- 非管理员、其他错误、二次仍失败均保留原错误；取消/切会话后不继续。没有按扩展名跳过 OCR，没有扩大接收方或发布 OCR 配置。
- ready 后既有 `attachment_analysis` 授权保持不变；前端不把解析成功当成分析授权成功。

调用方是首次 original-job 上传、用户对已保存原件的重新处理；旧同步上传、旧 async job、刷新已有 job 仍复用原路径。

证据：`original-ocr-before.xml` 保存六场景中五项修前失败。`original-ocr-after.xml` 的生命周期 61 项与附件 API 11 项共 72 项通过，覆盖没有 OCR 服务的纯文 DOCX 只申请 analysis grant、实际 OCR 一次授权后成功、二次拒绝不循环、取消不继续、无管理权限与其它失败不自动授权。`vue-tsc --noEmit`、受影响文件 ESLint 通过。

已交 runtime 在下一窗口同步此单文件，并用普通员工页面继续真实上传验收。本子任务未调用真实模型、未改共享实例、未创建新的 OCR 授权。

主执行者复核发现授权等待期间仍短暂暴露“重新处理”。已在自动授权 await 前切回 processing、禁用 canReprocess 并清旧错误；catch 仍保留授权失败后人工重试。`original-ocr-pending-before.xml` 保留该状态复现；`original-ocr-pending-after.xml` 最新同两文件 72 项通过，其中延迟 grant 测试确认等待期间再点重试不创建第二个 job，授权完成才创建唯一自动重试。该记录替代前一轮同测试，不累计重复执行数量。
