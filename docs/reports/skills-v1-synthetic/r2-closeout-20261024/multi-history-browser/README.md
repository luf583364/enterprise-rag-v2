# 多来源：复用真实任务的员工历史与下载

2026-10-24，原成功员工任务 `1cab79a2-5444-4e09-b90e-5a348250d1c2` 的正式页面历史、部分完成说明、XLSX 下载、PNG 预览、刷新后重新选择同一历史均通过。此次没有新 Agent 任务或外部模型调用；执行证据继续引用 `../multi-downloads-v2/verification.json`，不把历史复验当作重新完成浏览器提交全链路。

独立 5193/5194 使用 `.oa-pig3zn6_` 的 SQLite 一致性快照。附件/产物同步复制，原 actor、session、run、来源及版本保持。原员工只有 fixture 占位密码，故仅在快照内经 `IdentityService.reset_password` + `change_password` 设置合成密码；源库仍为原占位密码。未移植到 B 库，也未覆盖原任务。

第一次正式登录时，下载和任务读取真实返回 `404 skill_not_available`，页面显示“任务状态待确认 / 技能已停用或当前账号无使用权限”。保留 `browser-before-grant.json` 和 `denied-page.png`，脚本等待“部分完成”因此失败，未伪造成功。随后仅在快照恢复该原员工的同一技能 USER grant，来源、模型、出网授权均未改变，未复用结束的外发许可。

恢复后 `browser.json` 记录正式历史/任务/文件读取成功。页面明确：选区输入合计 14 行、结果 6 行、匹配关系 5 条、修改 5 个单元格、未解决问题 9 条，并说明这些数量不能直接作为丢行比较。实际结果 6 行，预览可见前导零、0、重复基准行以及保留的未匹配行；异常工作表包含原因、影响和处理建议。下载 SHA-256 与原已核验产物一致，原件哈希及持久化任务 payload 不变，任务总数没有增加。

限制：旧 fixture 会话未具备当前聊天回答方式完整绑定，`model-access/v1/availability` 返回 409，页面输入框显示“回答方式暂时无法确认”；它不影响本次已核验历史及下载，本次没有为旧会话新建模型授权或提交新请求。该状态未冒充新的完整聊天流程。

证据：`verification.json`、`history-page.png`、`downloaded-result.xlsx`、`downloaded-preview.png`、前后浏览器记录及身份/授权准备记录。原只读阻塞记录 `../multi-history-readonly.json` 保留为历史，现由本报告补齐。
