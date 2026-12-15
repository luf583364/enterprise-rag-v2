# Chat Skill Shortcuts V1

> 2026-11-16 已从当前源码移除本入口。本文保留为历史合同；旧记录及数据库迁移不在本次删除范围。


2026-10-08：前端 `/` 技能提问快捷入口。选中只填入服务器发布的提问示例，
用户补充后显式发送原 `ChatRequest.message`。不承诺精确 pin 执行，不增加路由优先级、
ScopeGrant、模型调用、记忆或五层合同；事实回答继续走原五层链和当前权限/证据校验。

## 接口

`GET /api/chat/skills`，仅当前有效登录会话，`Cache-Control: no-store`。
代码合同：`schemas/skill_catalog.py` / `packages/shared-types/src/chatSkillShortcuts.ts`。

```json
{
  "contractVersion": "chat-skill-shortcuts.v1",
  "entries": [{
    "skillId": "knowledge.answer-policy",
    "displayName": "授权知识问答",
    "safeDescription": "在已授权的知识范围内检索并回答问题。",
    "prompt": "请根据我有权限访问的知识库回答：",
    "available": true,
    "reasonCode": null
  }]
}
```

首版只注册现有内置知识聊天适配器的快捷入口。功能权限不足时不展示条目；
必须同时具备 `knowledge.query.execute` / `knowledge.kb.read`。
原 Skill 聊天开关、chat API、ScopeGrant 或 enforce 授权未开放时条目禁用，
原 `ReadableKnowledgeBaseService` 查不到含文档的授权活跃 Release 时同样禁用。
授权/Release 服务失败返回 503，不提供静态兜底；API Key 不得使用此会话入口。
可用是提问入口的当前预检，不证明模型在线、资料充分或请求执行必定成功。

不暴露底层工具、物理地址、文档身份、审核工件、权限全集或其他用户数据。
管理目录、包导入成功、审核清单和可执行入口彼此独立；未部署/未接入聊天的 AIHOT 不列入。
后续技能必须先完成已批准适配器及聊天路径，再注册对应受控提问入口。

## 前端

- 仅输入框开头 `/` + 单个搜索词触发；普通 URL、路径 `/api/example` 和正文中的斜杠不触发。
- 按名称、技能 ID、安全描述搜索；上下键选择可用项，Enter 仅填入，Esc 关闭，输入法组合不截获。
- 加载/失败/空列表/不可用条目明确显示；命令搜索未结束不误发为聊天或附件分析请求。
- 每次打开重新读取；切换会话、账号、卸载时中止并清空，不采纳旧请求；不持久化列表。
- 选择后显示普通可编辑问题，发送时仍由原 Routing 理解，允许澄清或拒绝。

## 配置及回滚

`FF_V2_CHAT_SKILL_SHORTCUTS_V1` 类型默认 false，安全模板 false；
本地 `.env` / local YAML 为 true。修改 `.env` 后重启 API，刷新前端。
关闭此开关只禁用列表接口；原聊天提交、Skill 执行、SSE 与授权保持原配置。
无需 Alembic 迁移、外部服务或新前端依赖。

验收记录：`docs/reports/2026-10-08-chat-skill-shortcuts-acceptance.md`。
