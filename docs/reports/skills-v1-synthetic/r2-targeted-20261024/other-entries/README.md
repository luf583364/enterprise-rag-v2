# 其他已批准入口：本轮代表证据

本目录与相邻employee/reading、reading-single、multipage-source-report联合使用。每种证据只证明其实际执行范围。

| 入口 | 实际材料与检查 | 本轮结论 |
| --- | --- | --- |
| 阅读 | 新正式合成TXT，负责人张三、截止日期明确未定、预算未提供、周五只是建议；复合/单问题及修复后真实复验 | 复合问题singleton拒绝；单问题3处goal_id误判已修，真实路由/检索成功，但Analysis仍拒绝，没有业务答案/引用，不算阅读通过 |
| 字段提取 | 复用已批准structured_meeting.v1的task/owner/deadline/kind/decision_state，候选片段/版本/null reason/全scope与旧真实50字段重放 | 5正5负原证据保留；只证明会议专用字段，未开放任意字段schema。新生成4事项3通过1拒绝另列，不把旧标准答案当新生成 |
| 多页汇报 | 三份原文资料，管理员真实4页；实际XML、边界、全部4页PDF内容及视觉，员工真实Agent16轮 | XML/文字层覆盖全部资料，视觉重叠且文本框严重超界，新准入拒绝；员工无产物，未通过。旧简单PPTX原字节回归仍接受 |

`meeting-field-extraction-reuse.json`保留原实际模型响应hash、candidate/source bundle hash及每字段依据、未知原因与当前纯核验；模型0次、无新task。

`pptx-geometry-regression.json`读取了旧managed-real-agent-pptx及-downloads报告：二者是**同一**SHA256 `66fb6c…`，不算两个独立案例；当前准入接受该旧字节。新的`d9d31a…`因明确超界拒绝。原管理员试跑succeeded状态不重写，也不作为当前几何门禁通过证据。

`../multipage-source-report/admin-trial-inspection/`包含原PPTX、PDF、4页截图与verification。取证时XML文字和完整PDF文字层相等，但第2–4页实际字形重叠，不能阅读；具体Y达到5806805760而页面高度6858000。`inspect_pptx_trial.py`的取证发生于新增准入之前，当前相同脚本会在更早的实际文件检查被拒绝，不能据此覆盖已存取证。没有安装python-pptx；检查脚本使用标准库读取OOXML和既有受控原生转换，缺依赖/超界的初次检查失败均保留工具记录。

下一最小任务：阅读需在既有受控证据中保留候选claim/核验reason后定位Analysis拒绝，未记录部分继续unknown；PPT需修复官方技能使用中的坐标单位/版面和冗余工具修复步骤，再在原16/240/60预算内定点验证，不用追加轮次。通用字段schema、自由改写/自由摘要、新计算、历史外发不从R2扩大。
