# Office 表格计划准备与试运行验收

> 2026-11-16 已从当前源码移除本入口。本文保留为历史合同；旧记录及数据库迁移不在本次删除范围。


批准来源：2026-10-26 [自然语言具体接线 ADR](../decisions/2026-10-26-office-natural-language-plan-proposal-v1.md)，负责人回复“批准该具体接线范围”；[管理员效果验收 ADR](../decisions/2026-10-26-office-trial-business-acceptance-v1.md)。实现合同位于 `domain/skill_runtime/workbook_preparation.py`、`managed.py`、`schemas/managed_skills.py`、`schemas/chat.py` 与 `packages/shared-types/src/{chat,managed-skills}.ts`。

## 准备请求

POST `/api/admin/managed-skills/prepare-workbook`（platform.manage）或 `/api/chat/managed-skills/prepare-workbook`（已授权精确技能版本）。均须真实登录、本人会话及现有模型/出网准入。

请求 camelCase：`skillPin`、`sessionId`、`message`、`selections: OfficeWorkbookInputV1[]`、可选 `previousProposalRef`。不接受 actor、文件路径、授权结果、模型ID、任意工具或客户端预算。选区至少2、至多15个，沿原 XLSX/CSV 处理限制；同一来源不得重复。工作表、表头、行列必须明确。

Query Routing仅将本次要求交给原 `query_understanding` 用途；不发工作簿正文、表头或会话历史。Execution 工具 `office.workbook.inspect_structure.v1` 在原 `office_skill_execute` grant 内只读检查所选区域，不求值、不匹配或写文件。工具结果 `office_workbook_structure.v1` 绑定 source/version/hash/selection/columns；Evidence核对完整输入集合和精确选区，Analysis只检查目标提示与已检查结构的确定性绑定，Delivery输出候选。

响应 snake_case `office-workbook-plan-proposal.v1` 包含 `proposal_id/revision`、request/trace、actor/workspace/session、release/profile、skill pin、instruction hash、structures、plan|null、missing_slots/clarifications、累计elapsed_ms/model_calls_used、expires_at。proposal_id为完整候选（除自身ID外）的canonical SHA256；按本人workspace/session保存不可变blob，15分钟过期。

含糊“合并”返回plan=null，不默认拼接。文件重名、列名无法精确对应、覆盖规则缺失或仍有语义问题时返回澄清；不自动相似匹配。只支持已有 integration/copy 合同，未声明含义不靠样例特判填入。

2026-10-27 修复：模型的 keys/columns/clarifications 必须为数组，缺失时为空数组；普通同类纵向拼接不创建虚假的来源映射。完整单 JSON 对象允许一个可选 Markdown 围栏；多对象、额外正文、重复键、非有限值和无效 DTO 仍拒绝，不做宽松抽取或自动补字段。结构检查与数据运算分离，表头检查不因数据行中的公式失败；执行前仍按 [copy 适用范围](../decisions/2026-10-23-office-copy-and-semantic-verification-increments.md) 检查公式是否仅原样保留，不允许公式充当未经核验的匹配/写入值。

## 确认与预算

员工现有 `skill_selection` 加可选 `workbook_proposal_ref/revision`，管理员现有 trial 加可选 `workbookProposalRef/Revision`，同时保留完整已确认的 workbook_plan。服务端要求候选身份、技能pin、计划、当前要求hash、模型release、data profile、实际来源版本/hash均一致；再次执行原授权检查。不接受客户端“已经核验”。

更改要求/文件/范围/映射使原确认失效。显式手工计划沿旧合同；不自动把失效候选降级成手工计划。候选澄清携带previousProposalRef继承累计消耗；正式Agent扣减准备已用的调用和耗时。原16次/240秒及现有60秒绑定不增加；更窄的固定镜像预算仍有效，无自动重试。

准备只回执“尚未执行文件处理”，不产生成功文件/Office运行事件。取消、版本漂移、准备失败不得冒充零事项或业务成功。无新增SSE事件。

## 管理员验收

POST `/api/admin/managed-skills/review-trial` 请求：skillPin/runId/sessionId/expectedStateRevision/caseId/expectedResult/decision/checks；accepted要求 succeeded、真实文件可读且勾选goal/values/exceptions/readability四项。服务端确定case_kind、reviewer/time、冻结plan/payload及产物hash；不能验收他人会话或客户端伪造hash。记录追加在原版本JSON，无新增DDL，CAS与既有审计不变。

`ManagedSkillVersionRead` 新增 `acceptanceRequired`、`requiredAcceptanceCases`；state.trial_reviews默认空，兼容旧记录。表格分别要求concat:new_values、enrich:new_values、reconcile:new_values、enrich:baseline_copy；其他Office要求document，instruction保留原策略。每分支最新记录为准，拒绝撤销该分支旧接受。发布再次复核来源/产物与已验收版本，事务内核对记录，不因UI按钮启用而放行。

两开关 `FF_V2_OFFICE_NATURAL_LANGUAGE_PLAN_V1`、`FF_V2_OFFICE_TRIAL_ACCEPTANCE_V1` 默认false；根.env为本地目标true，example false及两份YAML镜像齐备。关闭分别恢复显式手工计划和旧发布规则，不删除候选/验收历史；恢复旧发布政策应按既有维护授权。共享服务加载、生产技能发布与真实业务恢复独立验收。
