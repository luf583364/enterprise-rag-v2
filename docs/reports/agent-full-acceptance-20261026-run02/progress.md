# Progress

## Temporary cleanup — 2026-10-27

- 按用户要求删除tests/a26及fixtures：3557个文件，约1.03GB；私有测试凭据、运行/数据库副本、脚本、缓存和原始日志一并清除。
- 删除前确认无本轮Python/Node运行进程；三处依赖目录链接仅移除链接，依赖本体保留。
- 验收报告和355份证据保留，逐一SHA256核对未变；现有仓库测试及其他任务修改未动。详见temporary-cleanup.json。

## Final — 2026-10-27 CST

- 29类能力、87主场景已逐项裁定：35通过、28失败、14受阻、10部分验证；详见RESULTS.md及CASE_DETAILS.md。
- 补充问题、配置变体与首次尝试独立保留，不重复提高分母；本地/替身检查不算真实验收。
- 五项业务指标共60个月度数值与独立Decimal核算一致；Agent路由/明细交付仍有缺陷。
- 八次员工Office产物hash/正文及12页PDF检查完成；额外表格两页PDF、制度试跑PDF和文件PNG亦检查。
- 同题云端解读真实调用完成但部分解释未核验通过；副本临时汇总外发开关已恢复，独立API已停止。
- 专用计划归档、模型连接恢复、浏览器会话关闭、5108/5178停止；原5100/5173 PID保持且ready200。
- 最终2744文件hash：副本产品代码未变，四个测试夹具修正有记录；共享工作区有其他并行漂移，未覆盖或回退。
- 产品没有自动修复，未完成的真实能力链与下一步条件列于OPEN_ITEMS.md。历史进度如下，非最终状态。

- User authorized current-version freeze, test improvements, file egress and full capability acceptance.
- User selected existing budgets, three questions per capability first.
- Read current repository rules and handbook; AOCI remains paused.
- Started primary-source evaluation research and isolated-instance preparation.

## 2026-10-26 22:54 CST
- 已冻结源码、SQLite与配置；独立实例5108/5178，后台定时报告worker关闭，共享服务未改。
- 四处测试夹具修正已完成定向回归；剩余SDK配置与Office依赖已补到快照，待补验。
- 员工真实UI首次改密、登录与CHAT三题完成：前两题内容通过，第三题NO_EXECUTABLE_GOAL失败。
- READ三题：首题张三正确；刷新后第二、三题未沿用附件，转知识库并拒绝。待请求/trace核对。
- source-report精确版本真实模型试跑成功，Word哈希、全文、PNG已检查；通过正式审核/发布/授权接口仅发布到副本。
- 合成KB导入成功，发布503 KNOWLEDGE_BASE_OPERATION_UNAVAILABLE；保持失败未修复。
- viewer管理接口403；停用专用disabled后旧会话与新登录401。完整HTTP证据已保存。
- 安全与OCR首测进行中；OCR问题设计中发现含预期答案，将其从尚未执行的问题移出。首个OCR需补一条不透露答案的问题，原尝试不能计识别能力通过。
- 恢复了一次退出的验收服务和浏览器；测试工具UTF8与新建对话上传等待问题已调整，未改产品。

## 2026-10-26 23:28 CST
- 用户进一步明确授权本轮必要销售/物流业务数据外发至当前智谱AI；原auto-review拒绝解除依据已保留在对话。
- 14项补充Office本地worker检查通过，仍不计真实Agent验收。
- 真实员工API完成WRITE三题、REPORT前两题、PPT三题，全部产物下载hash一致；正式PDF导出及全部12页视觉检查完成。PPT-02要求3页实际4页，判定交付失败。
- READ-03-V2明确重新附文件后完整分析正确；不覆盖READ-02/03刷新追问未沿用附件的失败。
- OCR-02/03上传任务均ATTACHMENT_PARSE_FAILED；OCR-01-V2只返回事项，负责人/金额覆盖不足待分析trace。
- 权限实际API：viewer第二角色赋予后旧会话新增business.analytics.execute/report.generate；撤销后立即丢失这两项并保留原角色能力。跨用户历史、附件、办公产物均404，外贸403，外贸写方法405。
- 模型菜单打开/重开/刷新均6个真实发布选项一致。
- 初始业务六题前置不足：缺规则授权、冻结快照漏复制12个25KB既有analytics运行资产；已复制并hash留证，补齐专用员工规则权限，待所有任务完成后仅重启独立API加载资产。现在五条规则ready/can_execute全部true。初始尝试不能算产品能力失败，须独立记录。
- SALES-03原先“实际应收”与产品实际应付指标不同；V2问题明确使用发布指标名称，预期答案和独立SQL比对不再混入问题。
- 10个显式V2补充用例保留原证据；不通过覆盖文件或重复发送伪造首测通过。
- 当前后台：业务V2六题UI批次正在执行；其他模型任务均已结束。API5已启动，端口5108；Web仍5178。
