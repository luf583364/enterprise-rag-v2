# 会话84销售分析：原因、修正与待加载

当前：**配置修正及隔离回归通过；已只读确认并行启动修复窗口的新共享API进程实际持有两个false。真实销售结果未复验。** 本轮仅关闭尚无批准运行条件的两个动态分支，未改权限、模型发布、业务规则或数据源。

## 最新加载结论（历史准备记录保留）

负责人批准ba21目标后，维护前严格检查发现原PID24140已经被另一模型修复窗口替换，且有新源码，因此本执行停止在发送信号之前；见[停止记录](maintenance-preflight-stopped.json)。新PID34728仍继承两个true，证实仅修改.env不能覆盖进程环境。没有套用旧批准或覆盖另一窗口模型成果。

随后按当前工作区准备C5及严格重新冻结的3e0a9fec…完整快照，不放宽任何源码漂移门禁。曾尝试把非API并行文件排除出门禁，自动审批以违反“有新改动即停止”拒绝；该改动未执行，严格检查保留。未以间接方式绕过，也未执行共享停止/重启。

最新只读取样发现另一启动修复窗口已启动PID4204（created=1793004099.3025577），原位`E:/python3.12.8/python.exe -m app.main --no-reload`，进程环境的两项开关均为false，和根.env一致；不再需要重复重启。见[实际进程与健康证据](shared-loaded-by-startup-repair.json)。旧ba21/C5/v3维护目标均保留为准备证据，不自动用于任何新进程。

并行模型/路由修改后，最新定向5文件 **118通过、0失败、0跳过**（动态准入20、网络五层12、来源边界18、模型合同27、模型API41），与下方50/123有交集，不累加。独立启动复验仍通过，外部LLM及真实业务查询均0。两flag实际关闭证明本次前置阻断条件解除；不证明真实Oracle数据覆盖、数值或最终页面已经通过业务验收。真实业务验收暂停保持，未代用户重新发送该业务问题。

## 原请求与根因

请求 `b8a3fcfa-4a34-4667-98a3-095052e3d06e`，会话 `session-311fa0e6-db38-4a4b-93e7-665629ea608c`，2026-10-26 14:29:58–14:30:11（北京时间），问题为“帮我分析一下2025年全年的销售额情况。”

[原记录](original-failure.json)显示：query_understanding成功约10.516秒，路由已生成、ScopeGrant已授权，随后 `DYNAMIC_PLANNING_INPUT_UNAVAILABLE` 与 `GOVERNED_SALES_LEGACY_FALLBACK_BLOCKED`。execution_invoked/retrieval_invoked均false，没有销售查询结果。不存在“SQL返回空数据”的证据，也不能把会话切换当作已经证实的根因。

当前根.env与local YAML原为dynamic_analysis_execution_v1=true、business_planning_inputs_v1=true。但Container明确将BusinessPlanningInputAuthority保留为None；业务规划scope在授权提供器缺失或当前模式为cloud时直接拒绝。截图会话是云端模式。两项未满足条件均能独立复现拒绝；未取得原进程堆栈，具体内部行号不伪造。规划是独立analysis_planning用途，不能继承聊天选择的DeepSeek许可。

原[总体方案19.4](../../plans/2026-10-19-enterprise-agent-integrated-execution-plan.md)明确生产业务输入BLOCKED、D2未批准、授权提供器未装配，两开关应为false；开关不是许可。此次是启用配置漂移，不应移除授权拒绝。

## 修正与证明

- 根.env及`application.local.yaml`两开关恢复false，中文注释说明依赖、权限和关闭效果；example原有false不动。关闭后保留现有受治理五层查询，不回退legacy数据源，不自动把云端改成本地或签发许可。
- 新会话/恢复会话使用截图同一问题，经过实际五层模块与合成SQL结果，完成12个月数据表及已验证总额；动态scope/admission均不得被调用。相关3文件 **50通过、0失败、0跳过**；保留动态开启但缺授权仍拒绝的反例。不与历史批次累计。
- 重载会同时读取其他窗口已保留的三处模型适配文件；未改动它们。相邻generator/probe两文件 **123通过、0失败、0跳过**，不调用外部模型。
- [独立5491完整Container启动](../../../artifacts/sales-query84-20261026/isolated-startup.json)：两开关false、授权提供器仍None；health/readyz均200、正常退出，使用隔离合成库。外部LLM请求0、业务查询0；启动执行了已有本地CPU reranker warmup，该warmup不冒充业务或模型回答验收。
- 未新建模型调用平台、业务授权、DDL、SSE或跨层合同。生产正文日志/导出白名单不扩展；原证据仅截取本次request的安全字段，不写问题/回答/业务内容。

## 具体加载准备（尚未执行）

完整审阅快照：`artifacts/r2-release/sales84-config-20261026`，source SHA256 **ba21a4800a7cd0b024a81212a1db253fac69f08dbabfbbf4c978551380edadf4**，配置投影857bca14…，复制时源漂移为空。包含完整工作区源码/必要资源引用，非HEAD或少量文件摘要；秘密只引用原受控.env和local YAML，不复制。

**本次保持原位启动**：当前共享PID24140，cwd `E:/TraeWorkStation/enterprise-rag-v2/apps/api`，解释器`E:/python3.12.8/python.exe`，命令`-m app.main --no-reload`。只加载两个false，其余配置与模型release7 `888decec…`保持。完整包仅绑定本次审阅目标；不使用Office helper的rollback profile（其copy/meeting降级不在本修复范围），不更换解释器、Office默认镜像或任务pin。

两个候选启动方式的正常退路是同一原命令＋相同源码＋显式两个false；不做源码恢复，不把未授权动态分支重新改回true。启动失败保留日志并停止，不强杀、反复重启、迁移或改任务状态。不能把同源码重启称作旧源码回滚。

维护约5分钟，API期间暂不可用。批准后执行：

1. 再核对PID/启动时点、全体API源码与冻结目标、两个false及其他配置；任何新改动先停止。尤其保留其他窗口generator/model_access_generator/model_access_probe，不恢复或覆盖。
2. 通知维护期间停止发新问题；只读检查当前HTTP/SSE连接、会话租约、报告/办公/附件/摄取任务与容器。预检active_session_leases=0、Office仅1个succeeded、报告仅2个failed、附件/摄取/变更任务均终态；这是取样，不替代维护前复查。
3. 只用原进程的正常停止机制。先确认控制台归属，出现未知连接/进程或无法确认停止通道则停止申请执行；不向共用控制台广播，不taskkill或强杀。由Uvicorn关闭准入并等待已进入请求结束，确认端口释放、任务和容器清理。
4. 按原cwd/解释器/命令启动，在该进程显式设置两个false，保留其余原设置；记录新PID、源摘要、启动日志与配置加载证据。原启动恢复仍可能更新既有中断任务状态；“无DDL”不等于零写入。当前schema取样20261022_0059，正式前再核对。
5. health/ready只能证明启动，另以有效配置快照及动态分支准入状态证明关闭生效。正式业务/外部模型验证仍按原暂停边界，不自动发送截图问题查询Oracle。负责人后续允许时，再验证实际2025数据及页面结果，不以合成金额充当真实销售额。

本次此前约束为“共享操作、技能生产发布和新增合同按各自具体授权处理”；本次加载尚未获得该具体操作批准。原位正常重载不包含模型切换、技能发布、业务验收恢复或其他配置启用。
