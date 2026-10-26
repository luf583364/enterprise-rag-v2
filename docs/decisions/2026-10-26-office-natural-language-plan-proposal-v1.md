# Office 自然语言计划准备：具体接线增量

状态：**APPROVED / 2026-10-26 explicit owner review**。负责人对本文件所述具体接线回复“批准该具体接线范围”。该批准关联本次修订：Query Routing整理目标、Execution在当前授权范围只读检查选区、绑定版本的候选经确认进入原链。integration.v1、copy.v1及管理员效果验收不重新申请；不扩大权限、用途或预算。

## 为什么既有接口不足

当前 SkillSelection 和管理员 trial 都必须先提交完整 OfficeWorkbookPlanV1；服务端缺计划返回 skill_workbook_plan_required。现有 WorkbookPlanEditor 只能手动填写；不能把用户整段大白话直接当成完整、已授权计划。
Query Routing 不能读取工作簿，Analysis 不能直接调用工具，前端不能自行匹配计算。新增准备动作必须使用原编排、受控 Execution，并保留来源/版本绑定；不得另建自由 Agent 聊天或让浏览器关键词代码替代语义理解。

## 精确增量

1. Query Routing 入口增加可选 `office_workbook_goal.v1` 请求分支：明确选定的 skill pin、本人会话、当前选中的附件引用、用户原始要求，以及后续针对澄清问题的回答。无客户端路径、actor、授权结果或自动成功字段。
2. 注册 `office.workbook.inspect_structure.v1` 为 Execution 的只读能力，类型输入绑定 ScopeGrant、精确附件版本/hash、明确允许检查的结构范围；返回可见工作表、表头/选区建议、歧义及限制。隐藏页、未获准区域、其他文件不进入返回或模型；不匹配或写出数据、不执行公式。预算继承原任务，不新增模型轮次/总额度。
3. 语义解释继续由既有 Query Routing provider 与已经批准、适用于该请求的模型用途绑定承担；先解释本人要求，结构信息仅在来源及模型出网授权检查通过后才能成为后续上下文。若当前用途绑定不支持该分支，返回明确未就绪，不临时改用 answer、换模型或添加用途权限。
4. 只输出候选 `office-workbook-plan-proposal.v1`：proposal_id/revision、request/trace/actor/workspace/profile/release绑定、skill pin、输入ref/version/hash、可选 OfficeWorkbookPlanV1、missing_slots/clarifications、limitations、expires_at。候选不是执行授权，不记录为已核验业务结论。
5. 客户端展示现有风格的“处理计划确认”卡；确认提交 proposal_id/revision 和完整 plan。服务端核对候选、当前原件版本与权限，重新绑定既有 invocation。任何范围/映射/来源修改使确认失效；过期或漂移返回澄清/拒绝。进入执行后继续原 Evidence/Analysis候选核验、Delivery与授权下载。
6. 计划中不能确认的业务字段保持缺失；仅问具体歧义。“合并”没有明确意思时询问上下拼接还是按键补充。结构建议不自动确认列语义或类型，不新增模糊匹配、单位换算、计算或隐式覆盖。
7. Delivery 仅呈现已有计划与限制；员工确认结果影响，管理员验收技能版本。自然语言准备的“得到计划”不能显示“文件已生成”。

## 职责与权限影响

涉及 Query Routing→Execution 的目标/只读结构能力输入输出及准备结果投影；要在现有编排保存准备/澄清状态，不新增主链或长期记忆。执行仍使用原 plan/invocation；Evidence/Analysis的表格业务语义不改。
结构检查与模型看到的范围均须服务端明确授权；新字段不授予更大文件、模型、网络或计算权限。无法用现有 ScopeGrant/用途表达时拒绝准备，不能把整本上传材料直接交给模型。

## 兼容、失败和回退

新功能独立 default-off flag，按仓库四处配置标准。关闭时保留本轮改良的显式目标/表单确认；普通聊天、检索和旧显式 Office 请求保持。未完成结构检查不创建写文件任务；取消与超时沿现有机制，未知不得转为默认 concat。审计只记录必要身份/摘要/错误，不扩大生产正文日志。

## 实施前需一并冻结的强类型字段

- goal: schema_version、skill_pin、attachment_refs、instruction_source_id、clarification_answers。
- structure tool request/result: capability_id/version、request/trace、ScopeGrant引用、输入ref/version/hash、允许结构选区、visible_sheets、suggested_ranges、ambiguities、limitations。
- proposal: 上述候选身份字段、plan|null、missing_slots（operation/baseline/sheet/range/key/columns/write_mode/output_mode）、具体clarifications；模型给出的任何引用都需服务端解析到获准集合。
- confirmation: proposal_id、expected_revision、plan；服务器重新授权，不能信任客户端“已确认权限”。

## 验收

销售4行/物流3行正常话语得到 enrich+fill_empty 草案；含糊“合并”应澄清；多个Sheet/同名文件/重复键不猜；输入漂移/撤权/过期/伪造proposal拒绝。真实批准模型＋合成材料才证明语义准备通过，固定计划或页面夹具不能代替。随后真实Agent输出4行、3匹配、1未匹配、6格修改，文件及历史一致。总预算不增加，失败停止条件提前记录。

## 本次实施约束

`office.workbook.inspect_structure.v1` 是既有 `office_skill_execute` ScopeGrant 下注册的只读工具，不另授更大的能力。检查范围来自用户已选文件、工作表、表头和数据选区；本机结构建议仍须确认，不自动检查隐藏页或整本文件。

当前最小实现只将本人本次要求交给既有 `query_understanding` 用途，模型不接收工作簿表头、数据或历史正文。模型返回名称提示，服务端只按已检查结构精确绑定；绑定失败返回澄清，不模糊匹配。准备结果通过原五层受控运行时输出，不生成业务产物。确认携带 `workbook_proposal_ref/revision`；更改目标、选区或字段会使确认失效。候选15分钟过期，存储按workspace/actor/session隔离。

同一候选的澄清沿 `previous_proposal_ref` 继承累计调用及耗时，正式执行扣除准备已用额度；不自动重试。新任务与手工明确计划仍走既有路径。原镜像较小上限仍生效，16次/240秒是总上限，不会放大旧镜像120秒限制。开关 `FF_V2_OFFICE_NATURAL_LANGUAGE_PLAN_V1` 默认关闭；共享加载和生产发布不在本批准内。
