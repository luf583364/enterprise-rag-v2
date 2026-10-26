# 附件企业预授权：前端实施与隔离验证

日期：2026-10-25。范围：登录后准备、对话入口的企业许可投影消费、旧文件许可兼容。未操作共享服务、数据库、真实模型或真实文件外发。

## 本次交付

- `AppShell.vue` 在身份已加载、会话 hydration 返回后发起非阻塞准备；`dialogue.ts` 以身份版本、会话、绑定 revision 为键复用准备结果并合并并发请求。显式刷新仍重新获取；失败不缓存成成功；退出清空；迟到旧身份/旧绑定响应不覆盖新状态。
- `networkPolicy.ts` 的可选 `attachment_preauthorization` 为只读 UI 投影。只有当前 ready 状态、cloud 绑定 revision 一致、可用方法的用途对应唯一接收方与投影中的 ID/revision/purpose 精确匹配时，才能跳过该用途的 grant GET/POST。缺失投影保持旧模式，未知或失效不视为允许。
- `DialogueView.vue` 复用准备结果，模型/方式绑定改变时重新准备；显示企业已允许当前附件分析服务且仍核对文件权限。普通员工不需要增加审批权限。
- `SourceEgressGrants.vue` 明确撤销单文件许可不会撤销独立企业预授权，也不能召回已发送内容。
- 此准备不是授权凭证；实际读取及模型发送仍由后端逐次检查。没有新增模型调用、TTL 缓存服务或客户端权限。

## 确定性回归

命令（工作目录 `apps/web`）：

```text
npm run test -- src/stores/dialogue.network.test.ts src/stores/sessionBootstrap.test.ts src/views/DialogueView.test.ts src/views/DialogueView.lifecycle.test.ts src/components/SourceEgressGrants.test.ts src/api/networkPolicy.test.ts --reporter=json --outputFile=../../docs/reports/attachment-preauth-20261025/frontend-final.json
```

- 最终独立执行：6 个测试文件、117 个测试通过，0 失败。以 `frontend-final.json` 的 assertionResults 为准，不跨批累计。
- `frontend-before.json`：2 文件、80 测试、6 失败。4 个新增准备测试及管理员精准预授权免 grant 测试暴露原行为；另一个旧 grant 用例已在基线失败，原因是已存在的工作区 caller 增加第六个参数而断言仍只有五个。
- `frontend-after.json`：117 中 116 通过，剩余同一既有参数断言。最终仅为该断言补齐第六个 `undefined`，保留原 grant 更新/发送检查，未改生产 caller 以迎合测试。
- `npm run build` 完成，包含 vue-tsc 与 Vite。最后的视觉改动只增加许可说明行的宽度、边距与内边距；通过以下浏览器几何断言与截图复核。

## 隔离浏览器

执行 `node docs/reports/attachment-preauth-20261025/frontend-browser.mjs`。真实 Vue AppShell、DialogueView、Pinia 与文件输入；随机本机端口。所有 API 均为合成拦截响应，非本机目标一律阻断。

- 无 `network.egress_grant.manage` 权限的合成员工，AppShell 自动准备一次；并发 prepare 和进入对话复用结果。
- 实际文件输入上传合成 TXT，处理接口返回 ready 后显示附件及“总结文件”，输入与发送按钮可用。
- 共 15 次合成 API 请求，其中 availability 两次（首次与显式刷新各一次），grant API 为零，模型调用为零。
- 退出后 availability 清空。没有执行分析请求，发送按钮可用不代表文件分析或业务验收完成。
- `frontend-browser.json` 保存实际请求、浏览器版本、源码 hash 与检查结果；`frontend-browser-ready.png` 已人工查看，许可说明与输入框同宽，文字与框内正文对齐。脚本使用同一浏览器帧测量几何差，避免侧栏动画期间逐次读取造成假失败。
- 浏览器过程曾有隔离网络权限、fixture 按钮旧名称、动画中几何读取失败，未将其计为产品通过；最后一次失败保留在 `frontend-browser-failure.json`。最终成功证据为 `frontend-browser.json`。

## 边界与交接

### 补充：准备后真实前端发送与模拟后端拒绝

独立执行 `node docs/reports/attachment-preauth-20261025/frontend-browser.mjs --send-denied`，保留前一轮文件。新证据为 `frontend-browser-send-denied.json` 与 `frontend-browser-send-denied-rejected.png`，截图已查看。

- 点击真实 DialogueView 的“发送消息”，经 Pinia、business、chat 提交一次 `/api/chat`，检查 `attachment_refs=['synthetic-attachment']`、`session_id=synthetic-session`、`expected_network_binding_revision=7`、`answer_method=cloud`、服务端会话 revision 和 correlation ID。
- 拦截后端返回合成 HTTP 403 `egress_source_denied`。UI 显示“本次消息未发送”和“资料尚未获准发送至该服务，请调整资料或回答方式”；暂存成功消息被移除，没有“回答已完成”，无自动重发，草稿及附件仍在。
- grant 请求仍为零。共 18 次合成 API 请求，其中 availability 三次（登录准备、拒绝后刷新、显式刷新）；真实模型调用为零。此运行证明前端准备不覆盖后端拒绝；不证明真实后端或云端模型处理。
- 首次该模式因测试脚本中文经 PowerShell 管道变为问号导致按钮定位超时，已改用 UTF-8 补丁修正；保留 `frontend-browser-send-denied-failure.json`，未修改业务代码。

工作区原有 Instruction Skill、布局和其他任务改动保留；本报告只描述上述预授权改动。当前进程是否加载、部署配置及企业审批内容由主任务单独核对，本浏览器证据不能证明共享环境生效。已准备投影可能在后台策略更新后暂时旧，但不能改变后端发送边界；显式刷新及服务返回策略错误会重新加载。

本次解决的是“员工不用等人工逐文件许可，并提前准备可用方式”的 UI 接线问题；没有声称减少实际解析/推理时间。负责人对机制的独立理解尚未验证；后续可用“已登录后撤销企业规则，旧投影仍在时后端是否阻止发送”解释准备与授权的差别。
