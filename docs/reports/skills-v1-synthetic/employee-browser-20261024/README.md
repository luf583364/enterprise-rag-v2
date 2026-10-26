# 正式员工页面合成闭环：CSV 基准 + XLSX 来源补列

2026-10-24。代表性员工流程通过，一期仍未整体完成。仅使用合成资料与独立验收实例；本报告不扩大为多来源补列、纵向合并、对账、完整副本或会议业务验收。

## 实际任务与结果

- 正式密码登录 `synthetic-employee` → 浏览器上传 `base.csv`、`source.xlsx` → 正式原件解析任务均 ready → `/` 选择“处理表格”及明确选区、匹配键和字段映射 → 正式 `/api/chat`。
- run `0fb81311-ebae-483e-add4-82fbd33b8372`，trace `35e97763-97e1-4c57-965a-efba9ae4c471`，固定技能 `office.table-processing` / revision 1 / 1.0.0。12:33:02Z running → 12:34:24Z verifying → 12:34:26Z succeeded。
- 使用生产 Container、既有批准 GLM-5.1、受控 DSH Worker 固定 C36 镜像与正式 Agent 执行路径，未替换聊天处理器、身份或模型结果。实际任务预算未扩展。
- 基准原始/选区均 3 行，来源 2 行，输出 3 行；2 匹配、1 未匹配、0 冲突、0 无效键，修改 2 行/2 单元格。输入合计 5 行包含两份文件，不表示基准丢行。
- 实际 XLSX 为 `001/0/Alpha`、`002/7/Beta`、`003/9/空值`；CSV 原值以字符串保留。异常工作表保留内部 `unmatched_key`，并展示中文原因、影响及处理建议。两个正式上传原件哈希均未改变。
- 员工页面显示“部分完成”，明确未解决 1 条；通过页面按钮下载 XLSX 与首页 PNG，随后刷新并从历史重新选择同一会话，恢复任务、统计和下载入口。PNG 已目视核查，表头及三条数据无裁切。
- 下载结果 SHA-256：`70c9e3f7ac6d9d292a33958d9002cbcebd2c05f42a43b3e55fe19a33425c8454`，与运行记录中的已验证 artifact 完全一致。恢复/下载未再次生成文件或请求模型。

## 发现并修复的真实缺陷

历史消息已保存 `office_skill_run`，但后端 `MessageStructuredResultV1DTO` 未声明该字段。重新读取 `/api/sessions/<session>/messages` 返回 500 / `extra_forbidden`；仅检查数据库存储的旧单测未覆盖 HTTP DTO 投影。

修复在既有历史 v1/v2 DTO 复用 `OfficeSkillRunEventV1`，新增历史投影回归；前端已有任务历史恢复逻辑，将可选字段显式兼容 null。shared-types/chat、events、后端 events 与 SSE parser 均已有相同事件，本次没有新增/改变 SSE 事件。普通消息仍无任务语义，缺失任务字段序列化为 null。修复后同一真实已存任务的历史接口 200，无需重跑 Agent。

验收脚本此前将 Playwright `waitForFunction` 的 options 错当第二个参数，导致 30 秒关闭浏览器，已修正。这是验收脚本问题，未把关闭后的“执行中”误报为 Agent 失败。历史登录会新建空会话，刷新检查明确通过列表重新选择既有会话，不声称自动回到当前会话。

## 隔离与授权

- API 5191、前端 5192、`artifacts/employee-full-flow-20261024` 下独立 SQLite/附件/Office 根。
- 复用既有成功合成验收库的 SQLite backup 快照和固定技能 pin；没有复制共享业务数据库。新员工真实身份与技能授权独立建立。
- 新上传两份原件分别创建新的精确来源/版本/哈希/接收方/用途授权，旧已结束许可未复用；临时授权管理角色完成后撤回。批准模型发布只读复用，必需审计写入本次独立数据库。
- 独立路由加密密钥为进程内随机值，未额外读取宿主 `.env` 凭据。恢复已有办公任务不依赖待澄清路由状态。
- 仅重启过独立 5191 加载历史 DTO 修复，未操作共享服务、共享数据库或生产技能。

## 证据与复现

定向回归：后端 `test_office_chat_ingress.py`、`test_server_memory_primary.py`、`test_answer_view_sse_v2.py`、`test_office_skill_events.py` 全部通过；前端 `dialogue.business.test.ts`、`SkillRunPanel.test.ts`、`managedSkills.test.ts` 共 84 项通过。未重跑无关全仓测试。第一次后端兼容回归检出两个旧快照未包含新增可空字段，更新为显式 null 后全部通过；沙箱临时目录权限失败/挂起不计为通过。

- [verification.json](verification.json)：固定 pin、实际 run、输入/输出计数、原件哈希、最终产物哈希及限制。
- [browser-submission.json](browser-submission.json)：真实登录、正式原件上传/解析、员工选参及 `/api/chat` 请求。
- [browser-restored.json](browser-restored.json)：修复后同一任务历史、部分完成说明、授权下载和刷新恢复的实际响应。
- [preview.png](preview.png)：通过正式预览下载取得的首页图片。
- 脚本：`scripts/skills_v1_employee_server.py`、`scripts/skills_v1_employee_frontend.mjs`、`scripts/verify_office_employee_flow.mjs`。`--resume` 仅验证保留任务；不触发模型。

本轮不以当前成功证据覆盖早先失败。原始失败、各次浏览器脚本运行 JSON 与截图留在独立 artifacts 根。合成浏览器会话凭据未复制到本报告。

## 共享服务实际状态

本轮末只读观察：共享 API 5100 / PID 10584，`python -m app.main --no-reload`，启动 2026-10-24 12:41:22Z；共享 Vite 5173 / PID 10820，启动 12:41:46Z。本代理没有操作这些启动。历史 DTO 修复在独立 API 的 12:43:53Z 启动后验证；共享 API 是否包含其他本轮修改不能由代码存在推断。生产切换与真实业务验收继续暂停。

理解交接：真实问题是“后台成功而刷新历史失败”；关键判断是同时检查持久化记录与 API 强类型投影。尚未确认负责人已能独立判断；下一步可用本报告的 500→200 与同一 run/hash 说明为什么不需要重新调用模型。
