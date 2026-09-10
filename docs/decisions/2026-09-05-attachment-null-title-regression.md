# 附件回答空标题回归修复（2026-09-05）

## 现场与根因

现场请求 `8dfff4e1-ddd0-4629-b02a-10e335ac0d9a` 的 API 日志显示：
`attachment_full_text_primary_runtime._compatibility_text()` 对
`block.headline` 调用 `.strip()`，触发 `AttributeError: NoneType`。
此前 Execution、Evidence、Analysis 和 Delivery 已产出结果；失败发生在最后的
兼容 Markdown 投影，不是上传、敏感词拒绝或全文截断。

`SummaryBlockV1.headline` 和 `BaseAnswerBlockV1.label` 的既有合同均允许 `None`。
全文与定点附件路径复制了相同的非空假设。旧运行时测试仅覆盖不含摘要的结果，
语义分析 Delivery 测试止于 ViewModel，没有继续调用兼容文本投影，故未拦住此回归。

## 有界修复

- 两条路径均在格式化前将可空标题规范化为空字符串，沿用已有标题优先级及默认标题。
- 行动建议列表复用已规范化标题，不再次访问可空 label。
- 不改 DTO/SSE、内容事实、引用身份、证据校验、权限、长文本分块或目标检索逻辑。
- 这是现有合同的兼容性修复，不新增能力或开关；现有 `.env` 及镜像不变。
- 回滚仅涉及两处兼容投影，不能通过关闭校验或恢复旧预览路径规避异常。

## 验证

`test_attachment_compatibility_text.py` 在修复前复现 8 个相同异常；修复后
22 个组合全部通过，覆盖缺省/null/空白标题、标题优先级、行动建议编号、
正文与 ViewModel/引用不变性。

`test_attachment_upload_answer_regression.py` 使用隔离附件存储与 SQLite，会真实执行
文本上传解析、Execution/Evidence、语义 Analysis 校验、Delivery、附件分发、
Chat/SSE 与服务器历史保存；Routing 相邻输入及外部模型响应使用固定测试数据。
断言合法的 `headline=None` 摘要仍产生正文和 AnswerView，引用留在既有 AnswerView
合同内，历史保存成功且不进入失败/旧预览分支。

附件模块、Chat/SSE、路由切换、会话记忆与相关检索评估共 293 项回归通过；前端
消息气泡与 SSE 解析共 27 项测试通过。运行中服务的合成文本上传返回 201。

## 现场验证边界

真实 `/api/chat` 要求交互式登录会话；管理 API 密钥上传成功不代表其可以发送聊天。
密钥发送聊天返回 401，未修改或绕过该安全限制，也未读取用户登录令牌。
因此用户当前登录态下的图片 OCR + 真实模型 + 页面闭环仍需重新发送分析验证。
仅本次创建的合成上传与验证会话已通过既有 API 清理，未改动用户历史或原附件。

开发服务曾记录 WatchFiles Reloading，但旧 worker 未退出；交付前须重启精确匹配的
本项目 API 进程并确认 `/readyz`，不能将监听端口或文件已修改视作新代码已生效。
