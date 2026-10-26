# 会议当前页、刷新历史与授权下载：零模型复核

两条既有真实员工任务均已完成本次复核，**没有新生成或语义模型调用**。新会议与旧部分交付分开保留，不能因页面状态 `succeeded` 推断全部事项正确。

| 实际任务 | 当前/刷新/管理历史 | 正式员工下载 | 文件范围 |
| --- | --- | --- | --- |
| 新 `3e3803eb-39ce-4ac0-bbb1-c7f668feb4dc` | 正式员工登录，原会话任务当前页、刷新同历史及管理员运行记录均显示“已核验的结果文件可下载；已交付范围及未通过事项请查看文件内说明。” | DOCX SHA `b7364f0fd07a877e73b6b9f2b34fcb8095437e0b9aae48cf25fde08be4f35a28`，与实际原候选一致 | 真实文件4项，包括李四“复审盘点差异”；负责人/日期/决定状态见原文件与root独立核验结果，不由前端计算 |
| 旧 `e1e68067-e58a-4ef4-a994-eac9cf451d3e` | 同样正式登录、原会话、当前/刷新与管理员记录通过；原 `succeeded` 没有被改写 | DOCX SHA `47be829ad1fab424ffe1578a6a7cccb5201ea4e89617a507ccd29d525624aa06`，与历史已核验文件一致 | 3项及“待核对事项0条；未通过核验事项1条”；没有把新4项文件覆写到旧任务 |

实际浏览器证据位于 `current/` 和 `partial/` 的 `verification.json`、`current-page.png`、`refreshed-page.png`、`admin-history.png`、`employee-result.docx`、`actual-docx-text.txt`。当前页/刷新页的文案来自实际 `SkillRunPanel`；管理员运行记录来自 `ManagedSkillsPage`，两者共用 `verifiedFilesNotice`。没有新DTO或推测数量；页面明确让用户查看实际文件内的交付范围及拒绝说明。

`current/verification.json`记录90个API浏览请求，`partial/verification.json`记录141个，包含登录、历史读取、轮询、下载和同名会话选择；不是模型调用数或独立业务案例数。两条既有任务各一次成功历史浏览器复核，0个新聊天/试跑提交、0个新Agent任务、0外部模型请求。新任务本次不重复原PDF/PNG拒绝矩阵。

## 独立身份与数据边界

- 使用只读原合成库的一致性副本 `artifacts/r3-meeting-browser-current` 和 `...-partial`，分别启动独立API5197/页面5198；没有连接共享库运行启动恢复或操作共享5100/5173。
- 原probe结尾撤销临时授权。本次仅在各clone中通过现有 `ManagedSkillCatalogService.replace_grants` 恢复原技能的原员工USER grant；不改owner、来源、run、候选内容或版本。原件与旧任务都保持原身份。`history-grant-restored.json`保留具体对象和授权操作，不包含凭据。
- 第一次新脚本采用硬编码合成口令的执行被自动审批拒绝，未执行。安全替代使用 `IdentityService.reset_password → login → change_password` 仅为clone内合成账户设置 `secrets` 生成的随机临时口令，再真实浏览器登录。口令只在受控内存和子进程环境中传递，不写报告、不从历史报告提取、不修改原库或共享身份。
- 初次恢复grant时，缺正式会话的AuthorizationContext被 `skill_session_required` 拒绝；改为真实管理员login得到会话后按原机制执行。失败保留于 `setup-session-rejected.json`，0模型，不绕过服务端会话要求。
- 新任务当前及刷新页可正确读取文件，历史clone的底部输入区域仍可能显示当前回答方式未准备提示。本项仅验既有历史/下载，不据此宣称当前clone能够提交新模型任务；没有为通过历史检查新增出网许可。

## 旧部分交付seed守卫修正

旧报告状态为真实枚举 `partial_meeting_delivery_verified`，而合成helper此前仅识别 `succeeded` 或 `partial_delivery_verified`。严格守卫先拒绝，见 `optional-partial-seed-refused.json`；未修改原报告状态。经root明确授权，`scripts/skills_v1_employee_server.py`仅增加这个精确允许值，仍要求history-owner、employee succeeded、synthetic_only、仓库内 `apps/api/.oa-*` 真实来源。其余失败或位置不符继续拒绝。

`test_office_employee_history_seed.py` **8 passed / 0 failed / 0 skipped**，覆盖新旧partial允许及failed、员工失败、非合成、无history-owner、错误工作区/目录拒绝；Ruff F通过。这是合成验收入口修正，不改变生产权限或五层合同。

旧库有3个同名会话，首次浏览器精确标题定位发生strict-mode冲突，保留 `partial/preflight-title-collision.json`。报告脚本修正为点击后通过实际对应run的正式GET确认选中的会话，不取第一个同名项冒充；随后当前/刷新/下载/管理记录通过，没有模型重跑。

两个API实例均在各自浏览器完成后通过自有 `uvicorn.Server.should_exit` 正常结束并join，包装进程实际exit0；前端随后通过原工具会话Ctrl-C停止。此证据仅属于自有独立实例，不证明共享已经排空或新代码已加载。源码投影在helper的8项检查完成后已告知维护线稳定，之后仅修改报告辅助脚本和证据，未再改生产源文件。

未覆盖共享实际加载、生产技能发布或真实业务恢复；没有把旧部分交付升级为四项全部通过。没有复验已经关闭的阅读任务。
