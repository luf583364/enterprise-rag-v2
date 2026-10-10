# Chat Skill Shortcuts — 2026-10-08 验收记录

完成范围：原两个 DialogueComposer 接入 `/` 菜单；当前会话只读列表接口、版本化
Python/TS DTO、开关镜像、接口与运行文档。只填入提问示例，不增加精确 Skill 选择合同。
原 ChatRequest、SSE、路由优先级、ScopeGrant、编译/执行和五层职责保持原合同。
既有大量未提交改动保留；本批未提交、推送、切流或启用 AIHOT。

## 验证

| 检查 | 结果 |
| --- | --- |
| 后端：`test_chat_skill_shortcuts_api.py` + `test_skill_catalog_api.py` + `test_readable_knowledge_base_api.py` | 15 passed；私人配置隔离，资源来源用相邻层 fake |
| 前端：`chatSkillShortcuts.test.ts` + `DialogueComposer.test.ts` + `DialogueView.test.ts` | 27 passed |
| `npx vue-tsc -b` | 通过 |
| 本批六个 Python 文件 Ruff check / format check | 通过 |
| 本批四个 TS/Vue 文件 ESLint | 0 errors；DialogueView 原 Teleport 块 31 个缩进 warnings，未扩大修改 |
| `node scripts/verify_chat_skill_shortcuts.mjs` | 6 组真实 Vue / headless Edge 检查通过；7 次列表请求；page errors / writes / model calls / tool calls 均 0 |

浏览器检查：打开与 Enter 仅填入、名称搜索/无匹配/Escape/普通 URL、上下键跳过禁用项、
输入法 Enter 保留与鼠标选择、禁用项不可选择、空列表/失败/重试、390px 浮层无横向溢出。
桌面 1366×768 与手机浮层截图及原结果 JSON：
`artifacts/chat-skill-shortcuts-20261008/`。此目录使用合成账号、消息和 GET 接口；
拦截非 GET 与外部来源，不读取真实用户会话、不连接业务数据。
本地 Node 24.13.0 / Edge；不替代 CI Node 20、真实登录发送问题或正式模型验收。
既有手机页面整体布局不属于本批验收，检查范围为技能浮层和新增提示。

可重跑命令（后端在 `apps/api`，前端在 `apps/web`；使用新的临时目录名）：

```powershell
.venv/Scripts/python.exe -m pytest app/tests/test_chat_skill_shortcuts_api.py app/tests/test_skill_catalog_api.py app/tests/test_readable_knowledge_base_api.py -q --tb=short --override-ini addopts= --basetemp .test-tmp/skill-slash-recheck
npm test -- src/api/chatSkillShortcuts.test.ts src/components/dialogue/DialogueComposer.test.ts src/views/DialogueView.test.ts
npx vue-tsc -b
```

根目录：`node scripts/verify_chat_skill_shortcuts.mjs`。
没有运行 A/B、全量回归、真实模型、Oracle、AIHOT 服务或上线验收。

## 当前开关与使用前提

- `FF_V2_CHAT_SKILL_SHORTCUTS_V1=true`：根 `.env`，local YAML 同步 true；默认/示例 false。
- `FF_V2_SKILL_PACKAGE_INGRESS_V1=false`、`FF_V2_AIHOT_READ_V1=false`：保持此前状态。
- 知识入口需原 Skill 聊天路径、chat API、ScopeGrant、enforce 授权、当前功能权限及含文档的授权活跃知识库。
- 新接口上线需重启 API、刷新前端；本批没有自动重启正在使用的服务。
- 回滚：新开关设 false 并重启；列表明确提示未开放，原聊天提交仍按既有配置运行。

模型在线、资料日期可信、证据充分和请求实际执行仍由原控制面及五层链检查。
菜单可选择不保证事实回答成功。AIHOT 未部署/未接入普通聊天，不制造假可用条目。
